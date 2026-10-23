"""OS resource observation shared by runtime monitoring and parser admission."""
import psutil


def empty_sample():
    return dict(uss_bytes=0,rss_bytes=0,cpu_seconds=0,process_count=0,
                unmeasured_processes=0,memory_sample_complete=True,memory_metric='uss')


def sample_tree(pid,*,include_cpu=True,known=(),on_process=None):
    """Sum private resident bytes; unreadable USS is explicit, never RSS fallback."""
    result=empty_sample()
    processes=[]
    try:
        root=psutil.Process(pid) if pid is not None else None
        if root is None:raise psutil.NoSuchProcess(-1)
        try:processes=[root]+root.children(recursive=True)
        except psutil.AccessDenied:
            processes=[root];result['memory_sample_complete']=False
        except psutil.NoSuchProcess:processes=[]
    except psutil.NoSuchProcess:pass
    except psutil.AccessDenied:
        result.update(process_count=1,unmeasured_processes=1,memory_sample_complete=False)
    processes.extend(known)
    seen=set()
    for process in processes:
        if process.pid in seen:continue
        seen.add(process.pid)
        try:
            if not process.is_running():continue
        except psutil.NoSuchProcess:continue
        except psutil.AccessDenied:pass
        if on_process is not None:on_process(process)
        result['process_count']+=1
        try:
            memory=process.memory_full_info()
            result['uss_bytes']+=memory.uss
            result['rss_bytes']+=memory.rss
        except psutil.NoSuchProcess:
            result['process_count']-=1
            continue
        except (psutil.AccessDenied,AttributeError,NotImplementedError):
            result['unmeasured_processes']+=1
            result['memory_sample_complete']=False
        if include_cpu:
            try:
                times=process.cpu_times()
                result['cpu_seconds']+=times.user+times.system
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    return result
