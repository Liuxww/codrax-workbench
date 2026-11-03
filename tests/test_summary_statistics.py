"""Real native aggregation of saved frame/root facts and human Vsync evidence."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.vnext import summary_statistics as stats,summary_llm as llm
from test_direct_report_summary import settings,answer


def frame(identity,index,*,side='target',impact=20_000_000,function='load'):
    cause=dict(root_cause_id='function_load',root_cause='函数执行',function=function,status='supported',
        impact_duration_ns=impact,impact_caliber='window_projection',causal_qualifier='frame_unproven')
    cause['root_cause_ref']=stats.cause_ref(cause)
    return dict(record_kind='frame',observation_id=identity,source_id='source-'+side,side=side,
        thread_id=1,start_ns=index*100,end_ns=index*100+99,metric_kind='jank',count=1,
        trace_name=side+'.ftrace',frame_metrics=dict(vsync_id=str(9007199254740993+index)),conclusions=[cause])


def test_native_counts_deduplicate_baseline_references_and_keep_duration_caliber():
    saved=stats.SavedStatistics();rows=[frame('target-a',0),frame('target-b',1,impact=65_000_000),
        frame('baseline-a',0,side='baseline',impact=50_000_000)]
    duplicate=copy.deepcopy(rows[-1]);duplicate.update(observation_id='reference-a',metric_kind='jank_reference')
    before=copy.deepcopy(rows)
    for row in rows+[duplicate]:saved.add(row)
    result=saved.statistics([rows[0]['conclusions'][0]['root_cause_ref']])
    assert result['target_frames']==2 and result['baseline_frames']==1
    assert result['target_ns']==85_000_000
    assert result['roots'][0]['baseline_ns']==50_000_000 and result['roots'][0]['delta_ns']==35_000_000
    assert stats.impact_label(result)=='影响 2 帧（影响 85 ms）' and rows==before


def test_root_durations_sum_while_frame_counts_remain_union():
    row=frame('target',0);second=frame('other',0,function='other')['conclusions'][0]
    row['conclusions'].append(second);saved=stats.SavedStatistics();saved.add(row)
    refs=[cause['root_cause_ref'] for cause in row['conclusions']]
    result=saved.statistics(refs)
    assert result['target_frames']==1 and result['target_ns']==40_000_000 and len(result['roots'])==2
    assert result['baseline_frames'] is None and result['roots'][0]['baseline_ns'] is None
    assert stats.impact_label(result)=='影响 1 帧（影响 40 ms）'
    saved.add(frame('missing',1,impact=None));result=saved.statistics(refs[:1])
    assert result['target_frames']==2 and result['target_ns']==20_000_000
    assert '部分记录时长未量化' in stats.impact_label(result)


def test_root_duration_total_deduplicates_refs_and_marks_missing_roots():
    row=frame('target',0);missing=frame('other',0,impact=None,function='missing')['conclusions'][0]
    row['conclusions'].append(missing);saved=stats.SavedStatistics();saved.add(row)
    refs=[cause['root_cause_ref'] for cause in row['conclusions']]
    result=saved.statistics(refs+refs[:1])
    assert result['target_ns']==20_000_000 and result['target_frames']==1 and result['unquantified_roots']==1
    assert stats.impact_label(result)=='影响 1 帧（已知影响 20 ms，部分记录时长未量化）'


def test_vsync_identity_does_not_fall_back_to_internal_id():
    row=frame('PRIVATE-INTERNAL-ID',0);scope=stats.evidence_scope(row)
    assert '9007199254740993' in stats.evidence_label(scope)
    row['frame_metrics']['vsync_id']=-1
    assert stats.evidence_label(stats.evidence_scope(row))=='目标 Vsync ID 未提供 · Trace target.ftrace'
    assert 'PRIVATE' not in stats.evidence_label(stats.evidence_scope(row))


def test_native_projection_unavailable_is_explicit(monkeypatch):
    saved=stats.SavedStatistics();row=frame('target',0);saved.add(row)
    monkeypatch.setattr(stats,'project_counts',lambda *args:None)
    with pytest.raises(RuntimeError,match='native integer projection unavailable'):
        saved.statistics([row['conclusions'][0]['root_cause_ref']])


def test_full_operation_counts_survive_batches_and_only_vsync_ids_are_rendered(tmp_path,monkeypatch):
    monkeypatch.setattr(llm,'monotonic',lambda:0)
    rows=[dict(record_kind='header',operation=dict(target_count=12,baseline_count=1,frame_count_delta=11))]
    rows += [dict(frame('PRIVATE-FRAME-%d'%i,i,impact=1_000_000),padding='X'*3500) for i in range(12)]
    baseline=frame('PRIVATE-BASELINE',0,side='baseline',impact=2_000_000)
    baseline['conclusions'][0]['status']='observed'
    rows.append(baseline)
    path=tmp_path/'input.jsonl';path.write_text(''.join(llm._json(row)+'\n' for row in rows),'utf-8')
    packet=dict(analysis_task='operation_degradation_comparison',evidence_path=str(path),input_bytes=path.stat().st_size,
        input_record_count=len(rows),input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        operation=dict(atom_scene_operation='滑动列表',target_count=12,baseline_count=1,frame_count_delta=11))
    root=rows[1]['conclusions'][0]['root_cause_ref'];phases=[]
    monkeypatch.setattr(llm,'INPUT_BYTES',18000)
    async def request(endpoint,messages,*args):
        payload=json.loads(messages[1]['content']);phases.append(payload['stage'])
        ref=next((row['observation_id'] for row in payload['records'] if row.get('observation_id')),'PRIVATE-FRAME-0')
        value=answer(ref);value['summary']='问题见 '+ref
        value['issues'][0]['detail']='例帧PRIVATE-FRAME-10，记录为1 ms'
        value['issues'][0]['root_cause_refs']=[root]
        value['issues'][0]['priority']='P1'
        value['issues'][0]['recommendation']='模型建议：结合保存证据验证异步处理的适用前提。'
        value['issues'][0]['statistics']=dict(target_frames=999,baseline_comparison=dict(target_frames=888))
        return value,{}
    monkeypatch.setattr(llm,'_request',request)
    report=llm.invoke_summary(settings(),tmp_path,packet,30,lambda:False,task_name='operation')
    assert 'merge' in phases
    issue=report['display_answer']['issues'][0]
    assert 'evidence_refs' not in issue and 'root_cause_refs' not in issue and 'ref' not in issue['statistics']['roots'][0]
    assert report['answer']['issues'][0]['root_cause_refs']==[root]
    assert issue['statistics']['target_frames']==12 and issue['statistics']['target_ns']==12_000_000
    assert issue['priority']=='P1'
    assert issue['recommendation']=='模型建议：结合保存证据验证异步处理的适用前提。'
    assert issue['statistics']['baseline_comparison']['target_frames']==1
    for key in ('html_path','markdown_path'):
        text=Path(report[key]).read_text('utf-8')
        assert '影响 12 帧（影响 12 ms）' in text and 'Vsync ID 9007199254740993' in text
        assert '基线同类：' not in text
        if key=='html_path':
            assert '<th>目标影响</th><th>基线影响</th><th>问题帧数差</th>' in text
            assert '<td>影响 1 帧（影响 2 ms）</td><td>+11 帧</td>' in text
        else:
            assert '| 问题 | 目标影响 | 基线影响 | 问题帧数差 |' in text
            assert '| 函数执行 | 影响 12 帧（影响 12 ms） | 影响 1 帧（影响 2 ms） | +11 帧 |' in text
        assert '基线 Vsync ID 9007199254740993 · Trace baseline.ftrace' in text
        assert 'Vsync ID 9007199254741003' in text
        assert '1 ms' in text
        assert '滑动列表：丢帧 12 帧，增量 11 帧；匹配 0 帧，未匹配 0 帧' in text
        assert '另有 12 帧匹配状态未提供' in text
        assert 'PRIVATE-FRAME-' not in text and root not in text
        assert '时长口径' not in text and '证据状态' not in text
    assert report['display_answer']['issues'][0]['title']=='函数执行'
    assert '锁等待' not in report['display_answer']['summary']
    from perfsage.vnext import version_summary
    result=dict(overview=dict(operation_comparison=dict(rows=[dict(app_name='App',test_scene_name='Case',
        atom_scene_operation='滑动列表',target_count=12,baseline_count=1,frame_count_delta=11,
        agent_analysis=dict(status='succeeded',issues=report['display_answer']['issues']))])))
    composed=version_summary._operation_summary(result,lambda:False)['overview']['agent_version_summary']['html']
    assert '<td>影响 1 帧（影响 2 ms）</td><td>+11 帧</td>' in composed
    assert '基线同类：' not in composed


def test_unknown_model_root_binding_is_rejected():
    saved=stats.SavedStatistics();row=frame('target',0);saved.add(row)
    value=answer('target');value['issues'][0]['root_cause_refs']=['invented-root']
    with pytest.raises(ValueError,match='unavailable root cause'):
        llm._validate(value,{'target':{}},10,saved)


def test_fragments_retain_real_vsync_and_root_routing_context():
    row=frame('target',0);row['large_evidence']='证据'*20000
    fragments=list(llm._fragments(row,10000,lambda:False))
    root=row['conclusions'][0]['root_cause_ref']
    assert len(fragments)>1
    assert all(fragment['source_record']['root_cause_refs']==[root] for fragment in fragments)
    assert all(fragment['source_record']['frame_metrics']['vsync_id']=='9007199254740993' for fragment in fragments)


def test_root_must_belong_to_example_frame():
    saved=stats.SavedStatistics();first=frame('first',0);second=frame('second',1,function='different')
    saved.add(first);saved.add(second)
    value=answer('first');value['issues'][0]['root_cause_refs']=[second['conclusions'][0]['root_cause_ref']]
    with pytest.raises(ValueError,match='does not belong'):
        llm._validate(value,{'first':{},'second':{}},10,saved)


@pytest.mark.parametrize('cached',[False,True])
@pytest.mark.parametrize('fault,error',[
    ('baseline_only','summary issue has no target root facts'),
    ('invalid_evidence','summary issue cites an unavailable fact'),
    ('invalid_root','summary issue cites an unavailable root cause'),
    ('mixed_types','summary issue mixes different saved root types'),
])
def test_invalid_operation_answer_logs_response_and_root_binding(tmp_path,monkeypatch,caplog,cached,fault,error):
    rows=[dict(record_kind='header'),frame('target',0),frame('baseline',1,side='baseline',function='baseline-only')]
    path=tmp_path/'input.jsonl';path.write_text(''.join(llm._json(row)+'\n' for row in rows),encoding='utf-8')
    packet=dict(evidence_path=str(path),input_bytes=path.stat().st_size,input_record_count=len(rows),
        input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),run_id='diagnostic-run',
        analysis_task='operation_degradation_comparison',operation=dict(operation_id='operation-1',
            app_name='app',test_scene_name='case',atom_scene_operation='滑动'))
    invalid=answer('baseline');invalid['issues'][0]['root_cause_refs']=[rows[2]['conclusions'][0]['root_cause_ref']]
    if fault=='invalid_evidence':invalid['issues'][0]['evidence_refs']=None
    elif fault=='invalid_root':invalid['issues'][0]['root_cause_refs']=['invented']
    elif fault=='mixed_types':invalid['issues'][0]['root_cause_refs'].append(rows[1]['conclusions'][0]['root_cause_ref'])
    invalid['issues'][0]['detail']='模型问题原文'*2000
    valid=answer('target');valid['issues'][0]['root_cause_refs']=[rows[1]['conclusions'][0]['root_cause_ref']]
    calls=[]
    async def request(*args):
        calls.append(True)
        return (valid if cached else invalid),{}
    monkeypatch.setattr(llm,'_request',request)
    if cached:
        llm.invoke_summary(settings(),tmp_path,packet,30,lambda:False,task_name='operation')
        receipt=next(tmp_path.glob('p-*.json'));saved=json.loads(receipt.read_text('utf-8'))
        saved.update(answer=invalid,answer_sha256=hashlib.sha256(llm._json(invalid).encode('utf-8')).hexdigest())
        receipt.write_text(llm._json(saved),encoding='utf-8');caplog.clear()
    with pytest.raises(ValueError,match=error):
        llm.invoke_summary(settings(),tmp_path,packet,30,lambda:False,task_name='operation')
    diagnostics=[json.loads(record.getMessage().split('diagnostic=',1)[1])
        for record in caplog.records if 'status=validation_failed diagnostic=' in record.getMessage()]
    assert diagnostics, 'validation failure must print diagnostics directly in the runtime log'
    failure=next(row for row in diagnostics if row['kind']=='validation')
    assert failure['run_id']=='diagnostic-run' and failure['operation']['atom_scene_operation']=='滑动'
    assert failure['answer_source']==('cache' if cached else 'model') and failure['phase']=='facts'
    issue=failure['issues'][0]
    assert issue['index']==0 and issue['error']==error
    if fault=='baseline_only':
        assert issue['roots'][0]['member_sides']==['baseline']
        assert issue['roots'][0]['group_member_sides']==['baseline']
        assert issue['roots'][0]['cited_evidence_refs']==['baseline']
        assert issue['evidence'][0]['side']=='baseline'
    chunks=[row for row in diagnostics if row['kind']=='response_chunk']
    assert len(chunks)>1 and [row['chunk_index'] for row in chunks]==list(range(len(chunks)))
    assert json.loads(''.join(row['text'] for row in chunks))==invalid
    assert all(row['call_id']==failure['call_id'] for row in chunks)
    assert 'PRIVATE_KEY' not in caplog.text and 'https://model.invalid' not in caplog.text
    assert len(calls)==1


def test_missing_caliber_does_not_claim_comparable_difference():
    saved=stats.SavedStatistics()
    for side in ('target','baseline'):
        row=frame(side,0,side=side);row['conclusions'][0].pop('impact_caliber');saved.add(row)
    result=saved.statistics([stats.cause_ref(row['conclusions'][0])])
    assert result['target_ns']==20_000_000 and result['roots'][0]['delta_ns'] is None


def test_cancellation_interrupts_projection():
    from perfsage import native_unit
    def cancelled():raise native_unit.NativeUnitCancelled('cancelled')
    saved=stats.SavedStatistics(cancelled);row=frame('target',0);saved.add(row)
    with pytest.raises(native_unit.NativeUnitCancelled):saved.statistics([stats.cause_ref(row['conclusions'][0])])


def test_matching_counts_use_saved_flags_and_deduplicate_frames():
    saved=stats.SavedStatistics()
    for index,matched in enumerate((True,False,None)):
        row=frame(str(index),index);row['comparison']=dict(matched=matched);saved.add(row)
        duplicate=dict(row,observation_id='duplicate-'+str(index));saved.add(duplicate)
    assert saved.matching()==dict(matched_frames=1,unmatched_frames=1,unknown_frames=1)


@pytest.mark.parametrize('field,value',[('impact_kind','estimated'),('impact_kind','upper_bound'),('impact_admission','frequency_source_model')])
def test_estimates_are_not_accumulated_as_measured_impact(field,value):
    row=frame('target',0);row['conclusions'][0][field]=value
    saved=stats.SavedStatistics();saved.add(row)
    assert saved.statistics([stats.cause_ref(row['conclusions'][0])])['target_ns'] is None


def test_same_type_spans_all_frames_including_secondary_roots():
    saved=stats.SavedStatistics();refs=[]
    for i,status in enumerate(('supported',None)):
        row=frame('frame-%d'%i,i,function='different-primary-%d'%i)
        row['conclusions'][0]['rank']=1
        gc=dict(root_cause_id='gc_pause',root_cause='等待GC完成',rank=2,status=status,impact_duration_ms=10.125+i)
        row['conclusions'].append(gc);refs.append(stats.cause_ref(gc));saved.add(row)
    expanded=saved.group_refs(refs[:1])
    assert set(expanded)==set(refs)
    value=saved.statistics(expanded)
    assert value['target_frames']==2 and value['target_ns']==21_250_000
    assert saved.group_title(refs[:1])=='等待GC完成'
    visible=saved.display_group(refs[:1])
    assert len(visible['roots'])==1 and visible['roots'][0]['target_frames']==2
    assert saved.group_evidence(refs[:1])==['frame-0','frame-1']


def test_same_frame_different_types_cannot_be_merged():
    row=frame('frame',0,function='ProcessMarkStack')
    gc=dict(root_cause_id='gc_execution',root_cause='依赖线程GC执行耗时',rank=2,impact_duration_ms=12)
    row['conclusions'].append(gc);saved=stats.SavedStatistics();saved.add(row)
    value=answer('frame');value['issues'][0]['root_cause_refs']=[stats.cause_ref(cause) for cause in row['conclusions']]
    with pytest.raises(ValueError,match='different saved root types'):
        llm._validate(value,{'frame':{}},10,saved)


def test_issue_compares_baseline_same_type_with_different_status_and_deduplicates_references():
    saved=stats.SavedStatistics();target=frame('target',0)
    baseline=frame('baseline',0,side='baseline',impact=30_000_000)
    baseline['conclusions'][0]['status']='observed'
    duplicate=dict(baseline,observation_id='reference',metric_kind='jank_reference')
    unrelated=frame('other-function',1,side='baseline',function='other')
    for row in (target,baseline,duplicate,unrelated):saved.add(row)
    ref=stats.cause_ref(target['conclusions'][0])
    value=saved.display_group([ref])
    assert value['target_frames']==1 and value['target_ns']==20_000_000
    assert value['baseline_comparison']==dict(target_frames=1,target_ns=30_000_000,
        unquantified_roots=0,frame_delta=0)
    assert saved.group_evidence([ref],side='baseline')==['baseline']
    assert stats.baseline_impact_label(value)=='影响 1 帧（影响 30 ms）'
    assert stats.frame_delta_label(value)=='+0 帧'


@pytest.mark.parametrize('observed',[True,False])
def test_issue_baseline_absence_retains_observation_boundary(observed):
    saved=stats.SavedStatistics();target=frame('target',0);saved.add(target)
    if observed:saved.add(frame('other',0,side='baseline',function='other'))
    value=saved.display_group([stats.cause_ref(target['conclusions'][0])])
    assert stats.baseline_impact_label(value)==('已保存范围未观测到同类问题' if observed else '数据未提供')
    assert stats.frame_delta_label(value)==('+1 帧' if observed else '未提供')


def test_issue_baseline_partial_duration_and_normal_reference():
    saved=stats.SavedStatistics();target=frame('target',0);saved.add(target)
    for i,impact in enumerate((10_000_000,None)):
        saved.add(frame('baseline-'+str(i),i,side='baseline',impact=impact))
    normal=frame('normal',3,side='baseline');normal.update(count=0,metric_kind='jank_reference');saved.add(normal)
    value=saved.display_group([stats.cause_ref(target['conclusions'][0])])
    assert value['baseline_comparison']==dict(target_frames=2,target_ns=10_000_000,
        unquantified_roots=1,frame_delta=-1)
    assert '部分记录时长未量化' in stats.baseline_impact_label(value)


def test_duplicate_model_rows_for_one_type_become_one_original_named_issue():
    row=frame('frame',0);saved=stats.SavedStatistics();saved.add(row);ref=stats.cause_ref(row['conclusions'][0])
    first=answer('frame')['issues'][0];first.update(priority='P2',root_cause_refs=[ref])
    second=dict(first,priority='P1')
    grouped=llm._group_issues([first,second],saved)
    assert len(grouped)==1 and grouped[0]['priority']=='P1'
    assert saved.group_title(grouped[0]['root_cause_refs'])=='函数执行'


@pytest.mark.parametrize('typed',[True,False])
def test_different_function_loads_remain_separate(typed):
    saved=stats.SavedStatistics();one=frame('one',0,function='measure');two=frame('two',1,function='layout')
    if not typed:
        one['conclusions'][0].pop('root_cause_id');two['conclusions'][0].pop('root_cause_id')
    saved.add(one);saved.add(two)
    with pytest.raises(ValueError,match='different saved root types'):
        saved.group_refs([stats.cause_ref(one['conclusions'][0]),stats.cause_ref(two['conclusions'][0])])
