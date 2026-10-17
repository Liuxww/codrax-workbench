"""Sleep of an attributed blocker remains part of the shared root investigation."""
from copy import deepcopy

import pytest

from perfsage.analysis.rules import analyze_observation
from perfsage.analysis.results import _hypothesis_title

MS=1_000_000


def raw_chain():
    # Missing exited_state must not make a Sleep blocker a terminal unknown.
    return dict(states={'10':[[0,50*MS,'sleep',1,2,0]],
                        '20':[[0,50*MS,'sleep',3,4,0]],
                        '30':[[0,50*MS,'running',5,6,0]]},
        functions={str(tid):[dict(id=tid,parent_id=None,name=name,start_ns=0,end_ns=50*MS)]
                   for tid,name in ((10,'draw'),(20,'waitForWorker'),(30,'decode'))},
        thread_names={'10':'app.main','20':'RenderThread','30':'worker'},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=50*MS,waker_tid=20)],
               '20':[dict(wait_start_ns=0,timestamp_ns=50*MS,waker_tid=30)]},
        priorities={},cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],
        blocked_reasons={},binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},
        io_intervals=[],filemap_events=[],interrupt_intervals=[],thread_lifecycles={},
        quality=[],first_ns=0,last_ns=50*MS)












def test_cyclic_payload_is_bounded_without_mutating_facts():
    a=dict(states_ns={'sleep':50*MS});b=dict(states_ns={'sleep':50*MS})
    def top(tid,name,result):
        return dict(thread_id=tid,thread_name=name,contribution_ns=50*MS,result=result)
    a['sleep_investigation']={'top_blocker':top(20,'worker',b)}
    b['sleep_investigation']={'top_blocker':top(10,'main',a)}
    root=analyze_observation(dict(observation_id='cycle',thread_id=10),a)[0][0]
    assert root['status']=='insufficient' and '线程循环' in root['reason']
    assert a['states_ns']['sleep']==50*MS and b['states_ns']['sleep']==50*MS






