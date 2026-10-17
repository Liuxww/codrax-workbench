"""Selected-scope assembly parity; this is not full migration acceptance."""
import hashlib

import pytest

from perfsage.analysis.rules import analyze_observation
from test_sys_native_facts import capture,sw

BASE=1_000_000_000


def source(tmp_path,kind):
    names={'java':'monitor contention at Reader.java:42','gc':'WaitForGC',
           'network':'getaddrinfo','d':'work','io':'work','runnable':'work','running':'work'}
    rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,{'buf':'B|1|'+names[kind]})]
    if kind=='io':rows.append((5,'mm_filemap_add_to_page_cache',1,dict(dev='8:0',ino=42,order=2)))
    if kind!='running':
        state='D' if kind in ('d','io') else 'R' if kind=='runnable' else 'S'
        rows.append((10,'sched_switch',1,sw(1,0,state)))
        if kind in ('d','io'):
            rows.append((11,'sched_blocked_reason',1,dict(pid=1,caller='wait_for_lock+0x10',io_wait=int(kind=='io'))))
        if kind!='runnable':rows.append((90,'sched_wakeup',2,dict(pid=1,success=1)))
        rows.append((91,'sched_switch',1,sw(0,1)))
    rows.extend([(99,'print',1,dict(buf='E')),(100,'sched_switch',1,sw(1,0))])
    return capture(tmp_path/(kind+'.sys'),[(t*1_000_000,k,tid,f) for t,k,tid,f in rows])




















