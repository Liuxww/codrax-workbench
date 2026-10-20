"""Experimental dependency-addressed cache; never reads production caches."""
from dataclasses import dataclass
import gzip
import hashlib
import json
import logging
import os
import socket
import uuid
from itertools import islice
from pathlib import Path
from time import perf_counter,time,sleep

from .analysis_state import AnalysisState, fingerprint, encode

LOG=logging.getLogger('perfsage.pipeline')


def _native_path(path):
    """Preserve full cache identities while allowing Windows long artifact paths."""
    value=str(Path(path).absolute())
    if os.name!='nt' or value.startswith('\\\\?\\'):return value
    return '\\\\?\\UNC\\'+value[2:] if value.startswith('\\\\') else '\\\\?\\'+value


@dataclass
class StageResult:
    key: str
    value: object
    cache_hit: bool
    elapsed_ms: float
    cache_reason: str = 'unknown'


class StageCache:
    def __init__(self, path, inline_bytes=1024*1024, lease_wait_seconds=300, lease_stale_seconds=900,
                 *, compute_many=None, value_validator=None):
        self.state=AnalysisState(path,'perfsage-vnext-stages/1')
        self.inline_bytes=int(inline_bytes)
        if self.inline_bytes<0:raise ValueError('inline_bytes must be nonnegative')
        self.artifact_dir=Path(str(self.state.path)+'.artifacts')
        self.lease_dir=Path(str(self.state.path)+'.leases')
        self.lease_wait_seconds=float(lease_wait_seconds);self.lease_stale_seconds=float(lease_stale_seconds)
        if self.lease_wait_seconds<=0 or self.lease_stale_seconds<=0:
            raise ValueError('lease timeouts must be positive')
        self.metrics=[]
        self.compute_many=compute_many
        self.value_validator=value_validator

    def _artifact_path(self,key):return self.artifact_dir/(key+'.json.gz')
    # Keep the transient lease name short enough for legacy Windows MAX_PATH.
    # The complete dependency key remains the authoritative SQLite key.  This
    # file only serializes concurrent writers, so a 128-bit locator is ample.
    def _lease_path(self,key):return self.lease_dir/(key[:32]+'.lease')

    @staticmethod
    def _process_alive(pid):
        try:
            pid=int(pid)
            if pid<=0:return False
            if os.name=='nt':
                # Windows signal 0 is CTRL_C_EVENT, not POSIX's read-only
                # existence probe. Never send a signal to a lease holder.
                import ctypes
                from ctypes import wintypes
                if pid>0xffffffff:return False
                kernel=ctypes.WinDLL('kernel32',use_last_error=True)
                kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
                kernel.OpenProcess.restype=wintypes.HANDLE
                kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
                kernel.CloseHandle.argtypes=[wintypes.HANDLE]
                handle=kernel.OpenProcess(0x1000,False,pid)
                if not handle:return ctypes.get_last_error()!=87  # access denied is not dead
                try:
                    code=wintypes.DWORD()
                    if not kernel.GetExitCodeProcess(handle,ctypes.byref(code)):return True
                    return code.value==259  # STILL_ACTIVE
                finally:kernel.CloseHandle(handle)
            os.kill(pid,0);return True
        except (OSError,ValueError,TypeError):return False

    def _reclaimable(self,path):
        try:
            payload=json.loads(path.read_text(encoding='utf-8'));age=time()-float(payload.get('created',0))
        except (OSError,ValueError,TypeError,json.JSONDecodeError):
            try:age=time()-path.stat().st_mtime
            except OSError:return False
            return age>=self.lease_stale_seconds
        if payload.get('host')==socket.gethostname() and not self._process_alive(payload.get('pid')):return True
        return age>=self.lease_stale_seconds

    def _acquire(self,key):
        self.lease_dir.mkdir(parents=True,exist_ok=True);path=self._lease_path(key)
        token=uuid.uuid4().hex;payload=dict(token=token,pid=os.getpid(),host=socket.gethostname(),created=time())
        deadline=time()+self.lease_wait_seconds
        started=perf_counter();last_log=started-10
        while True:
            try:
                descriptor=os.open(str(path),os.O_CREAT|os.O_EXCL|os.O_WRONLY)
                try:os.write(descriptor,json.dumps(payload,separators=(',',':')).encode('utf-8'))
                finally:os.close(descriptor)
                return path,token
            except FileExistsError:
                # Reclaim/replacement races share the same deadline as a live
                # holder; otherwise their continue branch could spin forever.
                if time()>=deadline:raise TimeoutError('stage cache lease wait timed out for '+key)
                if self._reclaimable(path):
                    try:path.unlink()
                    except FileNotFoundError:pass
                    continue
                now=perf_counter()
                if now-last_log>=10:
                    try:owner=json.loads(path.read_text(encoding='utf-8')).get('pid')
                    except (OSError,ValueError,AttributeError):owner=None
                    LOG.warning('stage=stage_cache_lease status=waiting worker_pid=%d owner_pid=%s cache_key=%s elapsed_s=%.1f',
                                os.getpid(),owner,key[:16],now-started)
                    last_log=now
                sleep(0.05)

    @staticmethod
    def _release(path,token):
        try:payload=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,json.JSONDecodeError):return
        if payload.get('token')==token:
            try:path.unlink()
            except FileNotFoundError:pass

    def _load(self,key,cached):
        if not isinstance(cached,dict):return None
        if 'value' in cached:
            return cached['value'] if cached.get('checksum')==self._value_checksum(cached['value']) else None
        artifact=cached.get('artifact')
        if not artifact or cached.get('format')!='gzip-json/1':return None
        path=self._artifact_path(key)
        try:
            with gzip.open(_native_path(path),'rt',encoding='utf-8') as stream:value=json.load(stream)
        except (OSError,EOFError,json.JSONDecodeError):return None
        return value if cached.get('checksum')==self._value_checksum(value) else None

    @staticmethod
    def _canonical_fragments(value):
        from .canonical_json import fragments
        return fragments(value)

    @classmethod
    def _canonical_bytes(cls,value):
        """Batch encoder tokens without changing canonical bytes or cache IDs."""
        fragments=iter(cls._canonical_fragments(value))
        while True:
            chunks=tuple(islice(fragments,128))
            if not chunks:return
            yield ''.join(chunks).encode('utf-8')

    @classmethod
    def _value_checksum(cls,value):
        digest=hashlib.sha256();buffer=bytearray()
        for chunk in cls._canonical_bytes(value):
            buffer.extend(chunk)
            if len(buffer)>=1024*1024:digest.update(buffer);buffer.clear()
        digest.update(buffer)
        return digest.hexdigest()

    def _lookup_key(self,key):
        try:cached=self.state.get(key)
        except json.JSONDecodeError:return None,'invalid_cache_metadata'
        if cached is None:return None,'cache_entry_absent'
        value=self._load(key,cached)
        if value is not None and self.value_validator is not None and not self.value_validator(value):
            return None,'invalid_cached_dependency'
        return ((value,'verified_cache_hit') if value is not None else
                (None,'invalid_cached_artifact'))

    def _store(self,key,value):
        self.state.put(key,self._prepare_store(key,value))

    @staticmethod
    def identity(stage, version, inputs, dependencies=()):
        return fingerprint(['stage/1', stage, version, inputs, list(dependencies)])

    def stored_identity(self, stage, version, inputs, dependencies=()):
        """Locator for a result already verified by run/lookup, without reloading it."""
        key = self.identity(stage, version, inputs, dependencies)
        try:
            metadata = self.state.get(key)
        except json.JSONDecodeError:
            return None
        checksum = metadata.get('checksum') if isinstance(metadata, dict) else None
        if not isinstance(checksum, str) or len(checksum) != 64:
            return None
        return key, checksum

    def _prepare_store(self,key,value):
        # Match analysis_state.encode byte for byte without retaining a full
        # JSON string and a second UTF-8 copy alongside the Trace facts.
        digest=hashlib.sha256();buffer=bytearray();size=0;stream=None
        path=self._artifact_path(key);temporary=path.with_suffix(path.suffix+'.tmp')
        try:
            for data in self._canonical_bytes(value):
                size+=len(data)
                buffer.extend(data)
                if stream is None and size>self.inline_bytes:
                    Path(_native_path(self.artifact_dir)).mkdir(parents=True,exist_ok=True)
                    stream=gzip.open(_native_path(temporary),'wb',compresslevel=1)
                if stream is not None and len(buffer)>=1024*1024:
                    digest.update(buffer);stream.write(buffer);buffer.clear()
            digest.update(buffer)
            checksum=digest.hexdigest()
            if stream is None:return dict(value=value,checksum=checksum)
            stream.write(buffer);stream.close();stream=None
            os.replace(_native_path(temporary),_native_path(path))
            return dict(artifact=path.name,format='gzip-json/1',checksum=checksum,
                        uncompressed_bytes=size)
        finally:
            if stream is not None:stream.close()
            native_temporary=Path(_native_path(temporary))
            if native_temporary.exists():native_temporary.unlink()

    def lookup(self, stage, version, inputs, dependencies=()):
        """Return a verified hit without running compute, or None."""
        started=perf_counter()
        key=self.identity(stage,version,inputs,dependencies)
        value,reason=self._lookup_key(key)
        if value is None:return None
        return StageResult(key,value,True,(perf_counter()-started)*1000,reason)

    def lookup_many(self,stage,version,inputs_rows,dependencies=()):
        """Bulk verified lookup aligned to ``inputs_rows``; misses are None."""
        inputs_rows=list(inputs_rows)
        if not inputs_rows:return []
        started=perf_counter()
        keys=[self.identity(stage,version,inputs,dependencies) for inputs in inputs_rows]
        cached=self.state.get_many(keys);elapsed=(perf_counter()-started)*1000/max(1,len(keys))
        output=[]
        for key in keys:
            value=self._load(key,cached.get(key))
            output.append(StageResult(key,value,True,elapsed,'verified_cache_hit') if value is not None else None)
        return output

    def run(self, stage, version, inputs, compute, dependencies=()):
        """Failures are not cached. Dependency keys invalidate downstream stages."""
        started=perf_counter()
        key=self.identity(stage,version,inputs,dependencies)
        value,reason=self._lookup_key(key);hit=value is not None
        if not hit:
            lease,token=self._acquire(key)
            try:
                # A different process may have committed while this process
                # waited for the lease.  Recheck before doing expensive work.
                refreshed,_=self._lookup_key(key)
                if refreshed is not None:
                    value=refreshed;hit=True;reason='coalesced_after_lease_wait'
                else:
                    value=compute()
                    self._store(key,value)
                    reason='computed_after_'+reason
            finally:self._release(lease,token)
        elapsed=(perf_counter()-started)*1000
        self.metrics.append(dict(stage=stage,cache_hit=hit,cache_reason=reason,
                                 elapsed_ms=round(elapsed,3)))
        return StageResult(key,value,hit,elapsed,reason)

    def run_many(self,stage,version,jobs,dependencies=()):
        """Run independent small cache items with one SQLite read and write batch.

        Jobs are ``(inputs, compute)`` pairs. Duplicate semantic keys are
        coalesced. Cross-process leases are acquired in sorted key order to
        avoid batch deadlocks; a failed compute publishes none of the misses.
        """
        jobs=list(jobs)
        if not jobs:return []
        started=perf_counter();keys=[];by_key={}
        for index,(inputs,compute) in enumerate(jobs):
            key=self.identity(stage,version,inputs,dependencies)
            keys.append(key);by_key.setdefault(key,[]).append((index,compute))
        cached=self.state.get_many(by_key)
        values={};hits={};reasons={}
        for key,payload in cached.items():
            value=self._load(key,payload)
            if value is not None:values[key]=value;hits[key]=True;reasons[key]='verified_cache_hit'
            else:reasons[key]='invalid_cached_artifact'
        for key in set(by_key)-set(cached):reasons[key]='cache_entry_absent'
        missing=sorted(set(by_key)-set(values));leases=[]
        try:
            for key in missing:
                lease,token=self._acquire(key);leases.append((lease,token))
            # A competing batch may have committed while leases were pending.
            refreshed=self.state.get_many(missing)
            still_missing=[]
            for key in missing:
                value=self._load(key,refreshed.get(key))
                if value is not None:
                    values[key]=value;hits[key]=True;reasons[key]='coalesced_after_lease_wait'
                else:still_missing.append(key)
            prepared={}
            computes=[by_key[key][0][1] for key in still_missing]
            computed=iter(self.compute_many(computes) if self.compute_many is not None
                          else (compute() for compute in computes))
            # One bounded publisher overlaps gzip/file IO with the next
            # calculation. It does not acquire SQLite locks, allocate another
            # whole serialized value, or publish metadata before all computes
            # succeed. Small batches retain the lower-overhead serial path.
            from concurrent.futures import ThreadPoolExecutor
            from contextlib import ExitStack
            from collections import deque
            with ExitStack() as stack:
                publisher=(stack.enter_context(ThreadPoolExecutor(max_workers=1))
                           if len(still_missing)>=4 else None)
                pending=deque()
                def drain_one():
                    key,future=pending.popleft()
                    prepared[key]=future.result()
                for key in still_missing:
                    try:value=next(computed)
                    except StopIteration:raise ValueError('batch compute result count mismatch')
                    values[key]=value;hits[key]=False
                    reasons[key]='computed_after_'+reasons.get(key,'cache_entry_absent')
                    if publisher is None:
                        prepared[key]=self._prepare_store(key,value)
                    else:
                        pending.append((key,publisher.submit(self._prepare_store,key,value)))
                        if len(pending)>=2:drain_one()
                try:next(computed)
                except StopIteration:pass
                else:raise ValueError('batch compute result count mismatch')
                while pending:drain_one()
            self.state.put_many(prepared)
        finally:
            for lease,token in reversed(leases):self._release(lease,token)
        elapsed=(perf_counter()-started)*1000;share=elapsed/max(1,len(by_key))
        results=[StageResult(key,values[key],hits[key],share,reasons[key]) for key in keys]
        self.metrics.extend(dict(stage=stage,cache_hit=row.cache_hit,cache_reason=row.cache_reason,
                                 elapsed_ms=round(share,3))
                            for row in results)
        return results
