from copy import deepcopy

import pytest

from perfsage.analysis.rules import analyze_observation, exclusive_function_load

MS = 1_000_000


def function(identity, name, start, end, parent=None):
    return dict(id=identity, name=name, parent_id=parent, start_ns=start*MS, end_ns=end*MS)


def raw_fixture():
    return dict(states={'10':[[0,20*MS,'sleep',1,2,0],[20*MS,80*MS,'running',2,3,0]],
                        '20':[[0,50*MS,'sleep',4,5,1],[50*MS,80*MS,'running',5,6,1]],
                        '30':[[0,80*MS,'running',7,8,2]],
                        '40':[[0,80*MS,'running',9,10,3]]},
        functions={'10':[function(1,'a',0,20),function(2,'doFrame 7',20,80),
                         function(3,'mainWork',20,80,2)],
                   '20':[function(1,'DrawFrames 7',0,80),function(2,'b',0,50,1),
                         function(3,'renderWork',50,80,1)],
                   '30':[function(1,'upstreamWork',0,80)],
                   '40':[function(1,'otherWork',0,80)]},
        thread_names={'10':'example.app','20':'RenderThread','30':'worker','40':'other'},
        thread_process_ids={'10':10,'20':10,'30':30,'40':40},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=40,exited_state='sleep')],
               '20':[dict(wait_start_ns=0,timestamp_ns=50*MS,waker_tid=30,exited_state='sleep')]},
        priorities={},cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],
        blocked_reasons={},binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},
        io_intervals=[],filemap_events=[],interrupt_intervals=[],thread_lifecycles={},quality=[],last_ns=80*MS)












def test_call_trees_and_running_coverage_are_thread_local():
    functions=[dict(function(1,'parent',0,50),thread_id=10,complete=True,states_ns={'running':50*MS}),
        dict(function(2,'child',0,20,1),thread_id=10,complete=True,states_ns={'running':20*MS}),
        dict(function(3,'render',0,50),thread_id=20,complete=True,states_ns={'running':10*MS}),
        dict(function(4,'child',0,20,3),thread_id=20,complete=True,states_ns={'running':0})]
    running=[dict(start_ns=0,end_ns=50*MS,thread_id=10),
             dict(start_ns=40*MS,end_ns=50*MS,thread_id=20)]
    loads={row['name']:row for row in exclusive_function_load(functions,running)}
    assert loads['parent']['running_ns']==30*MS
    assert loads['render']['running_ns']==10*MS  # main's Running must not subtract 20ms
    assert loads['child']['running_ns']==20*MS
    assert loads['child']['calls']==2








def test_package_suffix_cut_at_dot_is_an_application_not_worker():
    from perfsage.aosp_frame_identity import application_frame_thread_name
    assert application_frame_thread_name('.ugc.aweme.lite')
    assert not application_frame_thread_name('..ugc.aweme.lite')
    assert not application_frame_thread_name('Lynx_TASM')
    assert not application_frame_thread_name('Animator-Render')
    assert not application_frame_thread_name('android.anim')


