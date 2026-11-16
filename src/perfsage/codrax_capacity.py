"""Crash-safe cross-process endpoint slots for a workbench service."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import time


SUMMARY_ENDPOINT_CONCURRENCY=3


@contextmanager
def endpoint_pool_slot(endpoints,capacity=SUMMARY_ENDPOINT_CONCURRENCY,cancel_check=None):
    """Choose any available configured program using the existing process locks."""
    if not endpoints:raise ValueError('Codrax endpoint pool is empty')
    while True:
        for endpoint in endpoints:
            with endpoint_slot(endpoint,capacity,cancel_check,blocking=False) as acquired:
                if acquired:
                    yield endpoint
                    return
        time.sleep(.1)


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
    identity=endpoint.get('capacity_key')
    if identity is None:identity=os.path.normcase(os.path.abspath(endpoint['path']))
    key=hashlib.sha256(identity.encode()).hexdigest()
    held=None
    try:
        while held is None:
            if cancel_check and cancel_check():
                from .vnext.codrax_runner import CodraxCancelled
                raise CodraxCancelled('cancelled while waiting for Codrax capacity')
            for index in range(capacity):
                stream=(directory/(key+'-'+str(index)+'.lock')).open('a+b')
                if _try_lock(stream):
                    held=stream
                    # Windows permits locking past EOF. Initialize only after
                    # admission so a concurrent creator cannot write our byte.
                    if stream.seek(0,2)==0:stream.write(b'0');stream.flush()
                    break
                stream.close()
            if held is None:
                if not blocking:
                    yield False
                    return
                time.sleep(.1)
        yield None if blocking else True
    finally:
        if held is not None:
            if os.name=='nt':
                import msvcrt
                held.seek(0);msvcrt.locking(held.fileno(),msvcrt.LK_UNLCK,1)
            held.close()
