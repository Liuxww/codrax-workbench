"""Dependency facts reach the common frame kernel inside the one native call."""
from test_sys_native_facts import capture,sw




def events():
    return [(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|Choreographer#doFrame 42')),
        (2,'print',1,dict(buf='B|1|waitingWork')),(10,'sched_switch',1,sw(1,2,'S')),
        (11,'print',2,dict(buf='B|1|workerCompute')),(90,'print',2,dict(buf='E')),
        (91,'sched_wakeup',2,dict(pid=1,success=1)),(92,'sched_switch',2,sw(2,1,'S')),
        (99,'print',1,dict(buf='E')),(100,'print',1,dict(buf='E')),(101,'sched_switch',1,sw(1,0))]








