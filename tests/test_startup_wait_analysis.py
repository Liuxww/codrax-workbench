from copy import deepcopy
import pytest



def fixture():
    raw=dict(states={'10':[[0,20_000_000,'sleep',1,2,0]],
                     '20':[[0,20_000_000,'running',3,4,0]]},
        functions={'10':[dict(id=0,parent_id=None,name='postAndWait',start_ns=0,end_ns=20_000_000)],
                   '20':[dict(id=0,parent_id=None,name='decodeImage',start_ns=0,end_ns=20_000_000)]},
        thread_names={'10':'app','20':'RenderThread'},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=20_000_000,waker_tid=20,exited_state='sleep')]},
        priorities={},cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],
        blocked_reasons={},binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},
        io_intervals=[],filemap_events=[],interrupt_intervals=[],thread_lifecycles={},quality=[],last_ns=20_000_000)
    cost=dict(state='Sleep',duration_ms=20.,intervals_us=[[0.,20_000.]],thread_name='主线程',
              function_name='postAndWait',path=['postAndWait'],count=1,title='postAndWait等待')
    row=dict(thread_id=10,execution_tracks=[],flow_analysis={'stages':[dict(causes=[cost])]},
             time_budget=[dict(cost,start_us=0.,end_us=20_000.,dependency=False)])
    facts=dict(_trace_snapshot=raw,_startup_wait_config=dict(backend='python',thresholds={}))
    return row,facts






























