"""Crash-safe cross-process endpoint slots for a workbench service."""
from contextlib import contextmanager
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import tempfile
import time

from .codrax_runtime import ENDPOINT_CONCURRENCY


SUMMARY_ENDPOINT_CONCURRENCY=1
_HEALTH_WINDOW_SECONDS=6*3600
_HEALTH_SAMPLE_LIMIT=32
_TIMEOUT_COOLDOWN_SECONDS=15*60
LOG=logging.getLogger(__name__)


class CodraxCircuitOpen(RuntimeError):
    """Every available deep executable is in its timeout cooldown."""


def _recent_outcomes(path, now):
    try:
        rows=json.loads(path.read_bytes())
        return [[stamp,outcome,elapsed] for stamp,outcome,elapsed in rows
                if now-_HEALTH_WINDOW_SECONDS <= stamp <= now and outcome in ('succeeded','failed','timeout')
                and type(elapsed) in (int,float) and elapsed>=0 and math.isfinite(elapsed)]
    except FileNotFoundError:
        return []
    except (OSError,ValueError,TypeError,IndexError):
        LOG.warning('stage=codrax_deep_health status=unreadable endpoint=%s',path.stem)
        return []


def _record_outcome(path, outcome, elapsed):
    from .report_recovery import atomic_json
    now=time.time()
    rows=_recent_outcomes(path,now)
    rows.append([now,outcome,elapsed])
    try:
        atomic_json(path,rows[-_HEALTH_SAMPLE_LIMIT:],ensure_ascii=False,allow_nan=False)
    except OSError:
        LOG.warning('stage=codrax_deep_health status=write_failed endpoint=%s',path.stem,exc_info=True)


def _deep_health(rows, now):
    if not rows:
        return False,(0,0,0)
    timeouts=sum(row[1]=='timeout' for row in rows)
    failures=sum(row[1]=='failed' for row in rows)
    durations=sorted(row[2] for row in rows if row[1]=='succeeded')
    p95=durations[math.ceil(.95*len(durations))-1] if durations else 0
    timeout_rate=timeouts/len(rows)
    opened=(timeouts>=3 and timeout_rate>=.5 and rows[-1][1]=='timeout'
            and now-rows[-1][0]<_TIMEOUT_COOLDOWN_SECONDS)
    return opened,(timeout_rate,failures/len(rows),p95)


def endpoint_pool_capacity(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY):
    """Count configured slots using the same physical identities as admission."""
    if type(capacity) is not int or capacity<1:raise ValueError('Codrax capacity must be a positive integer')
    return len({endpoint_key(endpoint) for endpoint in endpoints})*capacity


@contextmanager
def endpoint_pool_slot(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY,cancel_check=None,*,directory=None,
                       blocking=True,deep=False):
    """Reserve the least occupied program using live cross-process slot locks."""
    endpoints=tuple(endpoints)
    if not endpoints:raise ValueError('Codrax endpoint pool is empty')
    if type(capacity) is not int or capacity<1:raise ValueError('Codrax capacity must be a positive integer')
    if deep and capacity!=SUMMARY_ENDPOINT_CONCURRENCY:
        raise ValueError('Deep Codrax health requires the exclusive investigation slot')
    _check_cancel(cancel_check)
    root=directory or os.environ.get('PERFSAGE_CODRAX_CAPACITY_DIR')
    if not root:
        root=Path(tempfile.gettempdir())/('perfsage-codrax-pool-'+str(getattr(os,'getuid',lambda:0)()))
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    entries=[];seen=set();invalid=None
    for endpoint in endpoints:
        try:key=endpoint_key(endpoint)
        except (OSError,ValueError,AttributeError) as error:
            if invalid is None:invalid=error
            continue
        if key not in seen:entries.append((key,endpoint));seen.add(key)
    if not entries:
        if invalid is not None:raise invalid
        raise ValueError('Codrax endpoint pool has no usable programs')
    held=None;chosen=None
    try:
        while held is None:
            _check_cancel(cancel_check)
            # Only admission probes serialize. Never hold this guard while a
            # program prepares materials or runs. Direct endpoint_slot users
            # remain visible through the same slot files.
            with endpoint_slot(dict(capacity_key='codrax-pool-selection'),1,cancel_check,
                               directory=root/'selection',blocking=blocking) as admitted:
                if not blocking and not admitted:
                    yield None
                    return
                loads=[];failure=invalid;paused=False;open_count=0
                now=time.time() if deep else None
                for key,endpoint in entries:
                    _check_cancel(cancel_check)
                    try:
                        if endpoint_dispatch_paused(root,key):
                            paused=True
                            continue
                        health=()
                        if deep:
                            opened,health=_deep_health(_recent_outcomes(root/(key+'.deep-health.json'),now),now)
                            if opened:
                                open_count+=1
                                continue
                        free=0;occupied=0
                        # A caller with a lower limit still observes shared slots.
                        for index in range(max(capacity,ENDPOINT_CONCURRENCY)):
                            probe=_open_slot(root,key,index)
                            if probe is not None:
                                if index<capacity:free+=1
                                _release_slot(probe)
                            else:occupied+=1
                        loads.append((occupied,free,key,endpoint,health))
                    except (OSError,ValueError,AttributeError) as error:
                        if failure is None:failure=error
                if not loads and open_count:
                    if not blocking:
                        yield None
                        return
                    raise CodraxCircuitOpen('All available Codrax deep investigation endpoints are cooling down after timeouts')
                if not loads and not paused and failure is not None:raise failure
                # Stable ties retain the caller's order; foreground dispatch
                # supplies its existing rotation without overriding load.
                for occupied,free,key,endpoint,health in sorted(loads,key=lambda item:(*item[4],item[0])):
                    if not free:continue
                    _check_cancel(cancel_check)
                    for index in range(capacity):
                        held=_open_slot(root,key,index)
                        if held is None:continue
                        if endpoint_dispatch_paused(root,key):
                            _release_slot(held);held=None
                            break
                        if deep:
                            now=time.time()
                            opened,health=_deep_health(_recent_outcomes(root/(key+'.deep-health.json'),now),now)
                            if opened:
                                _release_slot(held);held=None
                                break
                        chosen=endpoint
                        break
                    if held is not None:break
            if held is None:
                if not blocking:
                    yield None
                    return
                time.sleep(.1)
        _check_cancel(cancel_check)
        LOG.info('stage=codrax_pool_admission endpoint=%s observed_occupied=%d capacity=%d health=%s',
                 chosen.get('id') or key[:12],occupied,capacity,health)
        if not deep:
            yield chosen
        else:
            from subprocess import TimeoutExpired
            from .native_unit import NativeUnitCancelled
            from .vnext.codrax_runner import CodraxCancelled
            path=root/(key+'.deep-health.json')
            started=time.monotonic()
            try:
                yield chosen
            except (NativeUnitCancelled,CodraxCancelled):
                raise
            except Exception as error:
                outcome='timeout' if isinstance(error,(TimeoutError,TimeoutExpired)) else 'failed'
                _record_outcome(path,outcome,time.monotonic()-started)
                raise
            else:
                _record_outcome(path,'succeeded',time.monotonic()-started)
    finally:
        if held is not None:_release_slot(held)


def _check_cancel(cancel_check):
    if cancel_check and cancel_check():
        from .vnext.codrax_runner import CodraxCancelled
        raise CodraxCancelled('cancelled while waiting for Codrax capacity')


def endpoint_key(endpoint):
    identity=endpoint.get('capacity_key')
    if identity is None:identity=os.path.normcase(os.path.abspath(endpoint['path']))
    return hashlib.sha256(identity.encode()).hexdigest()


def endpoint_dispatch_paused(directory,key):
    return (Path(directory)/(key+'.paused')).exists()


def set_endpoint_dispatch(directory,key,enabled):
    directory=Path(directory)
    marker=directory/(key+'.paused')
    if enabled:
        marker.unlink(missing_ok=True)
    else:
        directory.mkdir(parents=True,exist_ok=True)
        marker.touch()


def _open_slot(directory,key,index):
    stream=(directory/(key+'-'+str(index)+'.lock')).open('a+b')
    try:
        if not _try_lock(stream):stream.close();return None
        # Initialize only after locking; never write another owner's byte.
        if stream.seek(0,2)==0:stream.write(b'0');stream.flush()
        return stream
    except BaseException:
        stream.close()
        raise


def _release_slot(stream):
    try:
        if os.name=='nt':
            import msvcrt
            stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
    finally:stream.close()


def _try_lock(stream):
    try:
        if os.name=='nt':
            import msvcrt
            stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        return True
    except OSError:return False


@contextmanager
def endpoint_slot(endpoint,capacity=2,cancel_check=None,*,directory=None,blocking=True):
    root=directory or os.environ.get('PERFSAGE_CODRAX_CAPACITY_DIR')
    if not root:
        yield None if blocking else True
        return
    directory=Path(root);directory.mkdir(parents=True,exist_ok=True)
    key=endpoint_key(endpoint)
    held=None
    try:
        while held is None:
            _check_cancel(cancel_check)
            if not endpoint_dispatch_paused(directory,key):
                for index in range(capacity):
                    held=_open_slot(directory,key,index)
                    if held is None:continue
                    if endpoint_dispatch_paused(directory,key):
                        _release_slot(held);held=None
                    break
            if held is None:
                if not blocking:
                    yield False
                    return
                time.sleep(.1)
        yield None if blocking else True
    finally:
        if held is not None:_release_slot(held)
