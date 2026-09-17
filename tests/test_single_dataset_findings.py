from types import SimpleNamespace
from examples.function_change_fixture import call_record
from examples.wait_change_fixture import record
from perfsage.single_dataset_findings import enrich_single_dataset


def test_single_group_uses_actual_wait_states_without_baseline_claim():
    cache={('target','a','frame_wakeup_tree'):record([('running',8)]),
           ('target','b','frame_wakeup_tree'):record([('runnable',8)])}
    problem=dict(problem_id='p',evidence=[dict(frame_key=k,signature=['wait','main','RenderWorker'],value_us=8000) for k in ('a','b')])
    output=enrich_single_dataset([problem],SimpleNamespace(_cache=cache))
    assert len(output)==2 and len({p['action'] for p in output})==2
    assert all(p['impact']['affected_frames']==1 and p['impact']['expected_benefit_frames'] is None for p in output)
    assert all('增加' not in p['title'] and '新增' not in p['title'] for p in output)


def test_repeated_call_is_check_not_confirmed_redundancy():
    reader=SimpleNamespace(_cache={('target','a','frame_call_tree'):call_record(4,2)})
    output=enrich_single_dataset([dict(problem_id='p',evidence=[dict(frame_key='a',signature=['call','main',['doFrame','UI_Measure']],value_us=8000)])],reader)
    assert '检查' in output[0]['action']
    assert output[0]['root_causes']==[]
    assert output[0]['single_dataset_evidence']['examples'][0]['profile']['count']==4
