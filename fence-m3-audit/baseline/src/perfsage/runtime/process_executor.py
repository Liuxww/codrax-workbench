"""Owned child execution. Descriptors and receipts contain references, not Trace."""
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import shutil
from threading import Event,Lock
import time
import uuid

from .contracts import ObjectRef,StopReceipt,encode,content_digest
from .repository import StaleLease


class ChildExecutionError(RuntimeError):pass


class _Execution:
    def __init__(self):
        self.guard=Lock();self.cancelled=Event();self.owner=None;self.directory=None
        self.receipt=None


class ProcessWorkExecutor:
    def __init__(self,root,owner_factory,command_for,*,timeout_seconds,release_storage=None):
        if not math.isfinite(timeout_seconds) or timeout_seconds<=0:raise ValueError('child timeout must be finite and positive')
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.owner_factory=owner_factory;self.command_for=command_for;self.timeout_seconds=timeout_seconds
        self.release_storage=release_storage
        self.guard=Lock();self.executions={}

    def _entry(self,lease):
        with self.guard:
            return self.executions.setdefault(lease.grant_ref,_Execution())

    def execute(self,unit,lease):
        entry=self._entry(lease)
        with entry.guard:
            if entry.cancelled.is_set():raise StaleLease('child cancelled before launch')
            if entry.owner is not None:raise ChildExecutionError('lease already has an executor')
            directory=self.root/hashlib.sha256(lease.grant_ref.encode()).hexdigest()[:24]
            directory.mkdir() # Never adopt a directory created by another attempt.
            entry.directory=directory
            descriptor=directory/'unit.json';transport=asdict(unit)
            descriptor_digest=None
            if unit.stage=='result-assembly':
                descriptor_digest=content_digest(transport)
                transport['dependencies']=[] # large DAG edge set travels by reference
            payload=encode(transport)
            if len(payload.encode('utf8'))>65536:raise ValueError('child descriptor exceeds 64 KiB')
            value=dict(unit=transport,execution_workers=lease.workers)
            if descriptor_digest:value['unit_descriptor_digest']=descriptor_digest
            envelope=encode(value)
            if len(envelope.encode('utf8'))>65536:raise ValueError('child envelope exceeds 64 KiB')
            descriptor.write_text(envelope,encoding='utf8')
            token=uuid.uuid4().hex
            command=self.command_for(unit,lease,descriptor,token)
            entry.owner=self.owner_factory(command,log_path=directory/'execution.log')
            entry.owner.release(token)
            owner=entry.owner
        deadline=time.monotonic()+self.timeout_seconds
        try:
            while owner.process.poll() is None:
                if entry.cancelled.wait(.05):raise StaleLease('child cancelled during execution')
                if time.monotonic()>=deadline:raise TimeoutError('analysis child exceeded its execution deadline')
            if owner.process.returncode!=0:raise ChildExecutionError('analysis child exited unsuccessfully')
            with entry.guard:
                if entry.cancelled.is_set():raise StaleLease('child cancelled before result delivery')
                with (directory/'completion.json').open('rb') as stream:raw=stream.read(65537)
                if len(raw)>65536:raise ValueError('child receipt exceeds 64 KiB')
                value=json.loads(raw)
                if not isinstance(value,list) or not value:raise ValueError('child receipt requires artifacts')
                refs=tuple(ObjectRef(**item) for item in value)
                if any(ref.access_domain!=unit.input_refs[0].access_domain for ref in refs):
                    raise PermissionError('child result access domain differs from work unit')
                return refs
        finally:
            # WorkerActivity records the proof and releases axes separately.
            self.cancel(lease)

    def cancel(self,lease):
        entry=self._entry(lease);entry.cancelled.set()
        with entry.guard:
            if entry.receipt is not None and all((entry.receipt.compute_stopped,
                    entry.receipt.memory_released,entry.receipt.storage_released)):return entry.receipt
            stopped=entry.receipt is not None and entry.receipt.compute_stopped
            if entry.owner is None:stopped=True
            elif not stopped:
                if not entry.owner.stopped():entry.owner.terminate()
                deadline=time.monotonic()+10
                while not entry.owner.stopped() and time.monotonic()<deadline:time.sleep(.02)
                stopped=entry.owner.stopped()
                if stopped:
                    entry.owner.close();entry.owner=None
            cleaned=entry.directory is None
            if stopped and entry.directory is not None:
                path=entry.directory
                if path.is_symlink() or path.resolve()!=path.absolute() or path.resolve().parent!=self.root:
                    raise ValueError('executor scratch identity changed; not removed')
                # Reject descendants that could make recursive cleanup escape.
                if any(candidate.is_symlink() or candidate.resolve()!=candidate.absolute() for candidate in path.rglob('*')):
                    raise ValueError('executor scratch contains a link; not removed')
                # Windows can report Job ActiveProcesses=0 just before inherited
                # file handles finish closing. Retry only sharing violations,
                # after the owned tree is proven stopped; never claim release
                # while those bytes are still present.
                deadline=time.monotonic()+1
                while path.exists():
                    try:shutil.rmtree(path)
                    except OSError as exc:
                        if getattr(exc,'winerror',None)!=32:raise
                        if time.monotonic()>=deadline:break
                        time.sleep(.025)
                cleaned=not path.exists()
            # Persistent engine workspaces need their own retention proof;
            # deleting the small launcher scratch does not release those bytes.
            storage=False
            if cleaned and self.release_storage is not None:
                storage=self.release_storage(lease)
                if type(storage) is not bool:raise ValueError('storage release requires explicit proof')
            entry.receipt=StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,stopped,stopped,storage)
            return entry.receipt
