"""Report limits, saved object identities, wait impact and Fence context."""
from copy import deepcopy
import hashlib,json,os
from pathlib import Path

import pytest

from perfsage.vnext.report_conclusions import finalize_conclusions
from perfsage.analysis.results import wait_evidence_text
from perfsage.vnext.legacy_report_adapter import _hypothesis_detail,adapt
from perfsage.vnext.native_result_projection import trace_result
from test_native_parallel_1_sources_scopes import _source,_execute,_config


def test_final_cap_applies_after_sort_and_unknowns_merge_without_false_rank():
    rows=[dict(root_cause='原因未明确',root_cause_id='unknown',rank=i+1,
               evidence='stage '+str(i)) for i in range(3)]
    rows+=[dict(root_cause='work '+str(i),root_cause_id='function_load',rank=i+4,
               impact_duration_ms=i+1) for i in range(8)]
    before=deepcopy(rows)
    selected,rank,omitted=finalize_conclusions(rows,impact_order=True)
    # Unresolved rows are details, so only the three hidden concrete rows count.
    assert len(selected)==5 and omitted==3 and rank==0
    assert all('stage '+str(i) in selected[0]['evidence_details'] for i in range(3))
    assert [r['impact_duration_ms'] for r in selected]==[8,7,6,5,4]
    assert [r['rank'] for r in selected]==[1,2,3,4,5]
    unknown,rank,_=finalize_conclusions(rows[:3])
    assert len(unknown)==1 and rank==1
    assert unknown[0]['unresolved_details']==['stage 0','stage 1','stage 2']
    assert rows==before


def test_bufferqueue_summary_is_short_and_preserves_full_investigation():
    full='队列调查；'*150
    row=dict(root_cause='BufferQueue 等待阻塞提交',root_cause_id='bufferqueue_wait',rank=1,
             impact_duration_ns=24000000,evidence=full,investigation_detail={'episodes':[]})
    selected,_,_=finalize_conclusions([row])
    assert len(selected[0]['evidence'])<100
    assert '24.00 ms' in selected[0]['evidence']
    assert selected[0]['evidence_details']==full and row['evidence']==full


@pytest.mark.parametrize('detail,expected',[
    ({'caller':'Reader.java:42','impact_ns':12000000},'12.00 ms'),
    ({'caller':'Reader.java:42'},'未量化')])
def test_lock_old_alias_and_absent_measurement_are_not_reported_as_zero(detail,expected):
    h=dict(mechanism='lock_contention',status='supported',wait_detail=detail)
    assert expected in wait_evidence_text(h)
    assert expected in _hypothesis_detail(h)
    assert '影响时长 0.00 ms' not in wait_evidence_text(h)


def test_nested_and_merged_io_identities_survive_unknown_outer_detail():
    row=dict(root_cause='IO阻塞',root_cause_id='io_blocking',rank=1,io_detail={'file':None},
        state_hypothesis=dict(sleep_detail=dict(root_cause=dict(io_detail=dict(
            dev='8:0',ino_text='0xffffffffffffffff',count=2,impact_duration_ns=8000000)))),
        merged_explanations=[dict(io_detail=dict(file='/data/config.db',count=1))])
    before=deepcopy(row)
    selected,_,_=finalize_conclusions([row])
    assert [r['file'] for r in selected[0]['io_objects']]==[
        'dev 8:0 ino 0xffffffffffffffff','/data/config.db']
    assert row==before


def wait_trace(path,kind):
    events=[]
    def event(stamp,body):events.append((stamp,'com.example.app-100 (100) [000] .... %.9f: %s\n'%(stamp,body)))
    event(.99,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    event(1,'print: B|100|Choreographer#doFrame 1')
    event(1.001,'print: B|100|'+('monitor contention at Reader.java:42' if kind=='java' else 'ReadData'))
    if kind=='io':event(1.005,'mm_filemap_add_to_page_cache: dev=8:0 ino=0x2a order=0')
    event(1.01,'sched_switch: prev_pid=100 prev_prio=120 prev_state=%s ==> next_pid=0 next_prio=120'%('S' if kind=='java' else 'D'))
    if kind=='io':event(1.011,'sched_blocked_reason: pid=100 iowait=1 caller=io_schedule+0x10')
    event(1.09,'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
    event(1.091,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    event(1.099,'print: E');event(1.1,'print: E')
    event(1.11,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    path.write_text(''.join(line for _,line in sorted(events)),encoding='utf8')
    return path


@pytest.mark.parametrize('kind',['java','io'])
def test_real_native_wait_evidence_reaches_report(tmp_path,kind):
    library=Path(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    build=json.loads(library.with_suffix('.dll.build.json').read_text('utf8'))
    assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest()==v for k,v in build['sources'].items())
    path=wait_trace(tmp_path/(kind+'.ftrace'),kind)
    source=_source('wait',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    analysis=_execute(tmp_path,[source])['analysis']
    primary=analysis['findings'][0]['primary_conclusion']
    detail=primary['wait_detail' if kind=='java' else 'io_detail']
    assert detail['impact_duration_ns']>0
    payload=adapt(trace_result(analysis,dict(run_id='quality',sources=[source],config=_config())))
    rows=payload['frame']['items'][0]['target']['analysis_results']
    if kind=='java':
        assert primary['mechanism']=='lock_contention'
        assert detail['impact_duration_ns']==detail['impact_ns']
        assert detail['impact_duration_ns']==80000000
        assert any('80.00 ms' in row.get('evidence','') for row in rows)
        assert not any('影响时长 0.00 ms' in row.get('evidence','') for row in rows)
    else:
        assert primary['mechanism']=='io_blocking'
        assert 'dev 8:0 ino ' in detail['file']
        assert any(any('dev 8:0 ino ' in obj['file'] for obj in row.get('io_objects') or []) for row in rows)


def test_saved_multi_stage_unknowns_and_many_causes_use_one_bounded_list(tmp_path,monkeypatch):
    from test_native_fence_rs_pipeline import harmony_trace,execute
    from perfsage import native_unit
    from perfsage.vnext.window_report import build_fence_window_payload
    analysis,window=execute(tmp_path,harmony_trace(tmp_path/'stages.ftrace'),'harmony',1045,1066)
    unknown=dict(mechanism='unknown',root_cause_id='unknown',status='insufficient',reason='scope incomplete')
    window['native_window_conclusion']=unknown
    for detail in window['details']:
        detail['primary_conclusion']=dict(unknown)
        detail['hypotheses']=[dict(unknown)]
        detail['native_frame_explanations']=[]
    before=deepcopy(window)
    def forbidden(*a,**k):raise AssertionError('report must not reanalyse')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    assert len(payload['frame']['items'][0]['target']['analysis_results'])==1
    identities=['json_parse','data_serialize','compression','crypto','data_sort',
        'object_allocation','runtime_pause','memory_page_fault','memory_direct_reclaim']
    many=dict(window,explanations=[dict(root_cause='work '+str(i),root_cause_id=identity,
        status='supported',impact_duration_ms=i+1,evidence='saved evidence') for i,identity in enumerate(identities)])
    payload=build_fence_window_payload(dict(analysis,windows=[many],trace_count=1))
    target=payload['frame']['items'][0]['target']
    assert len(target['analysis_results'])==5
    assert [r['impact_duration_ms'] for r in target['analysis_results']]==[9,8,7,6,5]
    assert payload['frame']['overview']['target_frame_count']==1
    assert window==before
