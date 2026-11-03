"""Saved baseline facts reach operation statistics without new root decisions."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.vnext import operation_agent_summary as ops,summary_llm as llm,version_summary
from perfsage.vnext.operation_count_projection import operation_comparison
from perfsage.vnext.summary_statistics import SavedStatistics,baseline_impact_label,frame_delta_label
from test_operation_agent_summary import setup
from test_summary_statistics import frame
from test_direct_report_summary import settings,answer


KINDS=['function_load','gc_pause','gc_execution','lock_contention','io_wait',
       'priority_inversion','shader_compile','cpu_supply']


def saved_row(side,index,kind):
    row=frame(side+'-'+str(index),index,side=side,function='layout')
    cause=row.pop('conclusions')[0];cause.update(root_cause_id=kind,root_cause='layout高负载' if kind=='function_load' else kind)
    row.update(scope=dict(application='App',test_case_name='Case',operation_name='Op0'),
        frame_card=dict(frame_key=row['observation_id'],target=dict(analysis_results=[cause],
            vsync_id=str(100+index),function_name='doFrame '+str(index)),baseline_match=dict(matched=False)))
    return row


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('paired',[False,True])
def test_complete_baseline_roots_survive_operation_input_and_report(tmp_path,monkeypatch,kind,paired):
    context,result=setup(tmp_path,[1])
    targets=[saved_row('target',i,kind) for i in range(4)]
    baselines=[saved_row('baseline',i,kind) for i in range(3)]
    for target,baseline in zip(targets,baselines):
        cause=baseline['frame_card']['target']['analysis_results'][0]
        cause['function_detail']=dict(name=cause.pop('function'))
        if paired:
            target['frame_card'].update(baseline_match=dict(matched=True),baseline=dict(
                {key:baseline[key] for key in ('observation_id','source_id','thread_id','start_ns','end_ns','count')},
                frame_status='jank',vsync_id=baseline['frame_card']['target']['vsync_id'],trace_name='baseline.ftrace',analysis_results=[deepcopy(cause)]))
            baseline['frame_card']['target']['analysis_results']=[]
    result['findings'].rows=targets+baselines
    result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,4,3)
    selected=ops.select(result['overview'])
    path,count=next(iter(ops._prepare(context,result,selected,lambda:None).values()))
    records=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    first=next(row for row in records if row.get('side')=='target')
    root=first['conclusions'][0]['root_cause_ref']
    packet=dict(analysis_task='operation_degradation_comparison',run_id='baseline-facts',
        operation=selected[0],evidence_path=str(path),input_bytes=path.stat().st_size,
        input_record_count=count,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    async def request(*args):
        value=answer(first['observation_id']);value['issues'][0]['root_cause_refs']=[root]
        return value,{}
    monkeypatch.setattr(llm,'_request',request)
    report=llm.invoke_summary(settings(),tmp_path,packet,30,lambda:False,task_name='operation')
    issue=report['display_answer']['issues'][0]
    assert issue['statistics']['baseline_comparison']==dict(
        target_frames=3,target_ns=60_000_000,unquantified_roots=0,frame_delta=1)
    assert baseline_impact_label(issue['statistics'])=='影响 3 帧（影响 60 ms）'
    assert len([label for label in issue['evidence_labels'] if label.startswith('基线')])==3
    assert '影响 3 帧（影响 60 ms）' in Path(report['html_path']).read_text('utf-8')


@pytest.mark.parametrize('missing',['roots','paired_identity','function_identity'])
def test_missing_baseline_facts_never_claim_no_same_problem(missing):
    saved=SavedStatistics();saved.set_baseline_scope(dict(baseline_count=3))
    target=saved_row('target',0,'function_load')
    if missing=='paired_identity':
        target['frame_card'].update(baseline_match=dict(matched=True),baseline=dict(
            frame_status='jank',analysis_results=[dict(root_cause_id='function_load',root_cause='layout高负载',function='layout')]))
    value=version_summary._frame(target);saved.add(value)
    for index in range(3):
        baseline=saved_row('baseline',index,'function_load')
        if missing=='function_identity':baseline['frame_card']['target']['analysis_results'][0].pop('function')
        else:baseline['frame_card']['target']['analysis_results']=[]
        saved.add(version_summary._frame(baseline))
    statistics=saved.display_group([value['conclusions'][0]['root_cause_ref']])
    assert baseline_impact_label(statistics)=='基线根因事实不完整，无法判断同类问题是否存在'
    assert frame_delta_label(statistics)=='未提供'


def test_baseline_primary_preserves_native_function_identity():
    from test_paired_frame_report import _finding
    from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions
    row=_finding(10,100_000_000)
    row['hypotheses']=[dict(status='supported',mechanism='function_load',
        function_detail=dict(name='layout',calls=1,exclusive_running_ns=90_000_000))]
    causes=_saved_frame_conclusions(row)
    assert causes[0]['primary_function']=='layout'


def test_scope_gap_and_unmatched_normal_reference_are_not_counted_as_baseline_jank():
    target=saved_row('target',0,'gc_pause');value=version_summary._frame(target)
    value.update(comparison=dict(matched=True),baseline=dict(frame_status='normal',
        observation_id='normal',source_id='baseline',thread_id=1,start_ns=0,end_ns=10,
        analysis_results=[dict(root_cause_id='gc_pause',root_cause='GC')],count=0))
    saved=SavedStatistics();saved.set_baseline_scope(dict(baseline_count=3));saved.add(value)
    stat=saved.display_group([value['conclusions'][0]['root_cause_ref']])
    assert saved.baseline_coverage()['observed_frames']==0
    assert stat['baseline_comparison']['root_facts_complete'] is False


def test_native_frame_publication_preserves_paired_baseline_identity_and_own_roots(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.frame_card_records import prepare
    from test_completed_batch_reports import case
    request=case(tmp_path/'case','baseline-facts')
    request.update(final_frame_results=True,frame_cards_only=True)
    result=prepare(native_unit.execute(request),request['manifest'])['analysis']
    rows={row['observation_id']:row for row in result['findings']}
    paired=[row for row in rows.values() if row['side']=='target' and row['frame_card']['baseline_match'].get('matched')]
    assert paired
    for row in paired:
        baseline=row['frame_card']['baseline'];original=rows[baseline['observation_id']]
        for key in ('source_id','thread_id','start_ns','end_ns','count'):assert baseline[key]==original[key]
        assert original['frame_card']['target']['analysis_results']
        projected=version_summary._frame(row)['baseline']
        assert projected['observation_id']==original['observation_id']


@pytest.mark.parametrize('kind',KINDS)
def test_baseline_card_keeps_shared_projection_supplementary_roots(kind):
    from test_paired_frame_report import _finding
    from perfsage.vnext.frame_card_records import _baseline_page
    from perfsage.vnext.legacy_report_adapter import _report_profile
    row=_finding(10,100_000_000)
    row.update(observation_id='baseline',source_id='source',side='baseline',metric_kind='jank',count=1,
        scope=dict(application='app',platform='aosp',do_frame_vsync_id=10),
        window_evidence=dict(interval_work=[dict(root_cause_id=kind,root_cause='saved '+kind,
            function='layout',status='supported',evidence='already saved interval root',impact_duration_ns=1_000_000)]))
    profile=_report_profile(dict(analysis_mode='single_dataset',jank_detection={}),[row])
    page=_baseline_page(row,profile,{},{})
    assert any(cause['root_cause_id']==kind and cause['evidence']=='already saved interval root'
        for cause in page['target']['analysis_results'])


def test_partial_baseline_keeps_known_same_type_counts_without_claiming_exact_delta():
    saved=SavedStatistics();saved.set_baseline_scope(dict(baseline_count=3))
    target=version_summary._frame(saved_row('target',0,'gc_pause'));saved.add(target)
    for index in range(3):
        baseline=saved_row('baseline',index,'gc_pause')
        if index==2:baseline['frame_card']['target']['analysis_results']=[]
        saved.add(version_summary._frame(baseline))
    value=saved.display_group([target['conclusions'][0]['root_cause_ref']])
    assert value['baseline_comparison']['target_frames']==2
    assert '影响 2 帧' in baseline_impact_label(value) and '部分基线根因缺失' in baseline_impact_label(value)
    assert frame_delta_label(value)=='未提供'


def test_other_operation_baseline_is_not_silently_reassigned(tmp_path):
    context,result=setup(tmp_path,[1])
    targets=[saved_row('target',i,'gc_pause') for i in range(4)]
    baselines=[saved_row('baseline',i,'gc_pause') for i in range(3)]
    for baseline in baselines:baseline['scope']['operation_name']='Other'
    result['findings'].rows=targets+baselines
    result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,4,3)
    path,_=next(iter(ops._prepare(context,result,ops.select(result['overview']),lambda:None).values()))
    records=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    assert records[0]['operation']['baseline_count']==0
    assert all(row['side']=='target' for row in records[1:])
