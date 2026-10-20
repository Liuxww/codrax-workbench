"""Host and Linux cgroup headroom for a service-wide analysis USS budget."""
from pathlib import Path


def available_memory(*, host_available=None, cgroup_root=Path('/sys/fs/cgroup'), membership=Path('/proc/self/cgroup')):
    if host_available is None:
        import psutil
        host_available=psutil.virtual_memory().available
    available=int(host_available)
    try:members=membership.read_text().splitlines()
    except OSError:members=[]
    for member in members:
        parts=member.split(':',2)
        if len(parts)!=3:continue
        hierarchy,controllers,relative=parts
        if hierarchy=='0' and not controllers:
            root=Path(cgroup_root);limit_name='memory.max';usage_name='memory.current'
        elif 'memory' in controllers.split(','):
            root=Path(cgroup_root)/'memory';limit_name='memory.limit_in_bytes';usage_name='memory.usage_in_bytes'
        else:continue
        # Include parent limits; a child may be unlimited within a limited slice.
        current=root/relative.lstrip('/')
        if '..' in Path(relative).parts:continue
        while True:
            try:
                limit=int((current/limit_name).read_text().strip())
                usage=int((current/usage_name).read_text().strip())
                if 0<limit<2**60 and usage>=0:available=min(available,max(1,limit-usage))
            except (OSError,ValueError):pass # "max" and v1 unlimited sentinels
            if current==root:break
            current=current.parent
    return max(1,available)


def default_memory_budget():
    """Use 90% of available headroom, leaving 10% outside the worker budget."""
    return max(1,available_memory()*9//10)
