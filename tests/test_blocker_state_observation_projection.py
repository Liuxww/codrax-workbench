from copy import deepcopy
from perfsage.analysis.results import _hypothesis_title,wait_evidence_text
from perfsage.analysis.result_formatting import blocker_state_text,saved_io_objects


def observation():
    return dict(schema='native-blocker-state-observation/1',thread_id=514,start_ns=1_000_000_000,end_ns=1_047_621_879,
        scheduler_selection_ref='native_scheduler_selection',selected_states=['io','running'],
        summary='IO等待、CPU执行',causal_claim=False,coverage=dict(requested_ns=47_621_879,known_ns=47_592_712,unknown_ns=29_167,complete=False),
        components=[dict(state='io',label='IO等待',observed_ns=21_918_747,status='observed',causal_claim=False,
                        io_detail=dict(dev='8:0',ino_text='0x2a')),
                    dict(state='running',label='CPU执行',observed_ns=20_403_655,status='observed',causal_claim=False)])


def test_unresolved_dependency_displays_native_summary_without_promoting_status():
    row=dict(mechanism='synchronous_wait',status='insufficient',observed_ns=30_000_000,sleep_detail=dict(
        blocked_function='postAndWait',blocker_thread_name='wk:0/-20/0/12',contribution_ns=23_000_000,
        blocker_state_observation=observation(),root_cause=dict(mechanism='unknown',status='insufficient')))
    before=deepcopy(row)
    assert _hypothesis_title(row)=='postAndWait被wk:0/-20/0/12阻塞，IO等待、CPU执行'
    text=wait_evidence_text(row)
    assert all(value in text for value in ('IO等待 21.919 ms','CPU执行 20.404 ms','dev 8:0 ino 0x2a'))
    assert '未知' not in text
    assert row==before and row['status']=='insufficient'
    assert row['sleep_detail']['contribution_ns']==23_000_000


def test_precise_root_remains_first_and_selected_io_object_survives():
    row=dict(mechanism='sleep_dependency',status='supported',sleep_detail=dict(blocked_function='wait',
        blocker_thread_name='wk',contribution_ns=8_000_000,blocker_state_observation=observation(),
        root_cause=dict(mechanism='cpu_scheduling_delay',status='supported')))
    assert _hypothesis_title(row)=='wait被wk阻塞，CPU调度延迟'
    objects=saved_io_objects(row)
    assert len(objects)==1 and objects[0]['file']=='dev 8:0 ino 0x2a'
    row['sleep_detail']['blocker_state_observation']['components'][0]['io_detail']['file_path']='/data/cache.db'
    assert saved_io_objects(row)[0]['file']=='/data/cache.db'


def test_d_is_not_renamed_lock_without_a_native_lock_conclusion():
    value=observation();value.update(summary='不可中断阻塞等待',selected_states=['d'],
        components=[dict(state='d',label='不可中断阻塞等待',observed_ns=21_000_000,status='observed',causal_claim=False)])
    text=blocker_state_text(value)
    assert '不可中断阻塞等待' in text and '锁竞争' not in text


def test_native_thread_high_load_has_no_invented_function_or_parent_impact():
    row=dict(mechanism='thread_high_load',root_cause_id='thread_high_load',status='supported',title='wk高负载',
        evidence_kind='observed_thread_running_without_work_calls',observed_work_ns=88_000_000,
        function=None,function_detail=None,causal_claim=False,impact_duration_ns=None)
    before=deepcopy(row)
    assert _hypothesis_title(row)=='wk高负载'
    assert wait_evidence_text(row)=='已观测线程 Running 88.000 ms'
    assert row==before


def test_multiple_saved_observations_keep_each_io_identity_and_ignore_bad_optional_fields():
    first=observation();second=deepcopy(first)
    second['components'][0]['io_detail']=dict(dev='8:0',ino_text='0x2b')
    row=dict(merged_explanations=[dict(blocker_state_observation=first),dict(blocker_state_observation=second)])
    assert [item['file'] for item in saved_io_objects(row)]==['dev 8:0 ino 0x2a','dev 8:0 ino 0x2b']
    assert blocker_state_text(None)==''
    assert blocker_state_text(dict(schema='native-blocker-state-observation/1',components=['bad',None]))==''
