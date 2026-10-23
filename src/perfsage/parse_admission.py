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
    observed=memory_observation(root_pid)
    return observed['uss_bytes'],observed['available_bytes']


def memory_observation(root_pid=None):
    from .process_resources import sample_tree
    observed=sample_tree(root_pid or os.getpid(),include_cpu=False)
    observed['available_bytes']=psutil.virtual_memory().available
    return observed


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

    Observed USS and host available memory enforce the configured budget.
    Trace-size predictions do not reserve a second hidden concurrency budget.
    """
    slots=policy.get('slots',max(1,os.cpu_count() or 1));budget=policy.get('memory_bytes')
    if isinstance(slots,bool) or not isinstance(slots,int) or slots<1:
        raise ValueError('parse admission slots must be positive')
    if budget is not None and (isinstance(budget,bool) or not isinstance(budget,int) or budget<1):
        raise ValueError('parse admission memory budget must be positive')
    # Slot capacity is authoritative. Do not turn file-size estimates into
    # extra worker ceilings or fail valid traces before their parser starts.
    Path(source).stat()  # Preserve input existence/error validation, not a size budget.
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
                    active=0;free=None
                    for index in range(slots):
                        path=directory/('%d.lock'%index)
                        candidate=_lock(path)
                        if candidate is not None:
                            if free is None:free=candidate
                            else:candidate.close()
                        else:
                            active+=1
                    try:
                        complete=True
                        if sample is memory_sample:
                            observed=memory_observation(policy.get('root_pid'))
                            uss,available=observed['uss_bytes'],observed['available_bytes']
                            complete=observed['memory_sample_complete']
                        else:uss,available=sample(policy.get('root_pid'))
                        headroom=(complete or budget is None) and available>0
                        if budget is not None:
                            headroom=headroom and uss<budget
                        status=dict(active=active,uss=uss,
                                    reason='memory_unknown' if not complete else 'parser_slots' if free is None else 'memory_headroom')
                        if free is not None and headroom:
                            free.seek(1);free.truncate()
                            free.write(json.dumps(dict(pid=os.getpid())).encode('utf8'))
                            free.flush();permit=free;free=None
                    finally:
                        if free is not None:free.close()
                finally:coordinator.close()
            if permit is None:
                now=time.monotonic()
                if now-last_log>=10:
                    LOG.warning('stage=parse_admission status=waiting current_file=%s slots=%d elapsed_s=%.1f reason=%s active=%s uss_bytes=%s',
                                Path(source).name,slots,now-started,status.get('reason','admission_lock'),
                                status.get('active'),status.get('uss'))
                    last_log=now
                time.sleep(.2)
        LOG.warning('stage=parse_admission status=admitted current_file=%s slots=%d wait_s=%.1f',
                    Path(source).name,slots,time.monotonic()-started)
        yield
    finally:
        if permit is not None:permit.close()
