"""Crash-safe cross-process endpoint slots for a workbench service."""
from contextlib import contextmanager
import hashlib
import logging
import os
from pathlib import Path
import tempfile
import time

from .codrax_runtime import ENDPOINT_CONCURRENCY


SUMMARY_ENDPOINT_CONCURRENCY=1


def endpoint_pool_capacity(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY):
    """Count configured slots using the same physical identities as admission."""
    if type(capacity) is not int or capacity<1:raise ValueError('Codrax capacity must be a positive integer')
    return len({endpoint_key(endpoint) for endpoint in endpoints})*capacity


@contextmanager
def endpoint_pool_slot(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY,cancel_check=None,*,directory=None,blocking=True):
    """Reserve the least occupied program using live cross-process slot locks."""
    endpoints=tuple(endpoints)
    if not endpoints:raise ValueError('Codrax endpoint pool is empty')
    if type(capacity) is not int or capacity<1:raise ValueError('Codrax capacity must be a positive integer')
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
                loads=[];failure=invalid;paused=False
                for key,endpoint in entries:
                    _check_cancel(cancel_check)
                    try:
                        if endpoint_dispatch_paused(root,key):
                            paused=True
                            continue
                        free=0;occupied=0
                        # A caller with a lower limit still observes shared slots.
                        for index in range(max(capacity,ENDPOINT_CONCURRENCY)):
                            probe=_open_slot(root,key,index)
                            if probe is not None:
                                if index<capacity:free+=1
                                _release_slot(probe)
                            else:occupied+=1
                        loads.append((occupied,free,key,endpoint))
                    except (OSError,ValueError,AttributeError) as error:
                        if failure is None:failure=error
                if not loads and not paused and failure is not None:raise failure
                # Stable ties retain the caller's order; foreground dispatch
                # supplies its existing rotation without overriding load.
                for occupied,free,key,endpoint in sorted(loads,key=lambda item:item[0]):
                    if not free:continue
                    _check_cancel(cancel_check)
                    for index in range(capacity):
                        held=_open_slot(root,key,index)
                        if held is None:continue
                        if endpoint_dispatch_paused(root,key):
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
        logging.getLogger(__name__).info('stage=codrax_pool_admission endpoint=%s observed_occupied=%d capacity=%d',
            chosen.get('id') or endpoint_key(chosen)[:12],occupied,capacity)
        yield chosen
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
