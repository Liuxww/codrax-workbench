"""Cross-process parser admission, independent of facts and analysis workers."""
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import time
import psutil

LOG=logging.getLogger('perfsage.pipeline')


def _lock(path):
    stream=path.open('a+b')
    if path.stat().st_size==0:stream.write(b'0');stream.flush()
    stream.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return stream
    except (OSError,IOError):
        stream.close()
        return None


def memory_sample(root_pid=None):
    rss=0
    try:
        root=psutil.Process(root_pid or os.getpid())
        for process in [root]+root.children(recursive=True):
            try:rss+=process.memory_info().rss
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    except psutil.NoSuchProcess:pass
    return rss,psutil.virtual_memory().available


def settings(directory,config=None,*,workers=None):
    explicit=(config or {}).get('_parse_admission')
    if explicit is not None:return explicit
    environment=os.environ.get('PERFSAGE_PARSE_ADMISSION')
    if environment:return json.loads(environment)
    return dict(directory=str(Path(directory)/'parse-admission'),
                slots=workers if workers is not None else max(1,os.cpu_count() or 1))


@contextmanager
def admit(source,policy,*,sample=memory_sample,check=lambda:None):
    """OS-owned slots survive neither crashes nor PID reuse; never unlink locks.

    Reservations deliberately supplement observed RSS: a newly launched tool
    has not reached its peak yet. This is conservative admission, not an RSS
    guarantee; the service retains its existing hard memory enforcement.
    """
    slots=policy.get('slots',max(1,os.cpu_count() or 1));budget=policy.get('memory_bytes')
    if isinstance(slots,bool) or not isinstance(slots,int) or slots<1:
        raise ValueError('parse admission slots must be positive')
    if budget is not None and (isinstance(budget,bool) or not isinstance(budget,int) or budget<1):
        raise ValueError('parse admission memory budget must be positive')
    reserve=max(1024**3,Path(source).stat().st_size*16)
    if budget is not None and reserve>budget:
        raise ValueError('estimated parser memory exceeds deployment budget')
    directory=Path(policy['directory']);directory.mkdir(parents=True,exist_ok=True)
    permit=None;started=time.monotonic();last_log=started-10
    status={}
    try:
        while permit is None:
            check()
            if policy.get('cancel_path') and Path(policy['cancel_path']).exists():
                raise RuntimeError('parse admission cancelled')
            coordinator=_lock(directory/'coordinator.lock')
            if coordinator is not None:
                try:
                    reserved=0;active=0;free=None
                    for index in range(slots):
                        path=directory/('%d.lock'%index)
                        candidate=_lock(path)
                        if candidate is not None:
                            if free is None:free=candidate
                            else:candidate.close()
                        else:
                            active+=1
                            try:
                                with path.open('rb') as metadata:
                                    metadata.seek(1)
                                    value=json.loads(metadata.read().decode('utf8'))
                                reserved+=int(value['reserve'])
                            except (OSError,ValueError,KeyError):reserved+=reserve
                    try:
                        rss,available=sample(policy.get('root_pid'))
                        headroom=available>=reserve
                        if budget is not None:
                            ceiling=budget if active==0 else budget*9//10
                            headroom=headroom and rss+reserved+reserve<=ceiling
                        status=dict(active=active,rss=rss,reserved=reserved,
                                    reason='parser_slots' if free is None else 'memory_headroom')
                        if free is not None and headroom:
                            free.seek(1);free.truncate()
                            free.write(json.dumps(dict(pid=os.getpid(),reserve=reserve)).encode('utf8'))
                            free.flush();permit=free;free=None
                    finally:
                        if free is not None:free.close()
                finally:coordinator.close()
            if permit is None:
                now=time.monotonic()
                if now-last_log>=10:
                    LOG.warning('stage=parse_admission status=waiting current_file=%s slots=%d elapsed_s=%.1f reason=%s active=%s rss_bytes=%s reserved_bytes=%s',
                                Path(source).name,slots,now-started,status.get('reason','admission_lock'),
                                status.get('active'),status.get('rss'),status.get('reserved'))
                    last_log=now
                time.sleep(.2)
        LOG.warning('stage=parse_admission status=admitted current_file=%s slots=%d wait_s=%.1f reserved_bytes=%d',
                    Path(source).name,slots,time.monotonic()-started,reserve)
        yield
    finally:
        if permit is not None:permit.close()
