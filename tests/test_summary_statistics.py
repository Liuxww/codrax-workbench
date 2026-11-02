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
    assert result['target_frames']==2 and result['target_ns'] is None


def test_root_duration_total_deduplicates_refs_and_marks_missing_roots():
    row=frame('target',0);missing=frame('other',0,impact=None,function='missing')['conclusions'][0]
    row['conclusions'].append(missing);saved=stats.SavedStatistics();saved.add(row)
    refs=[cause['root_cause_ref'] for cause in row['conclusions']]
    result=saved.statistics(refs+refs[:1])
    assert result['target_ns']==20_000_000 and result['target_frames']==1 and result['unquantified_roots']==1
    assert stats.impact_label(result)=='影响 1 帧（影响 20 ms，另 1 项根因时长未量化）'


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
        return value,{}
    monkeypatch.setattr(llm,'_request',request)
    report=llm.invoke_summary(settings(),tmp_path,packet,30,lambda:False,task_name='operation')
    assert 'merge' in phases
    issue=report['display_answer']['issues'][0]
    assert 'evidence_refs' not in issue and 'root_cause_refs' not in issue and 'ref' not in issue['statistics']['roots'][0]
    assert report['answer']['issues'][0]['root_cause_refs']==[root]
    assert issue['statistics']['target_frames']==12 and issue['statistics']['target_ns']==12_000_000
    for key in ('html_path','markdown_path'):
        text=Path(report[key]).read_text('utf-8')
        assert '影响 12 帧（影响 12 ms）' in text and 'Vsync ID 9007199254740993' in text
        assert 'Vsync ID 9007199254741003' in text
        assert '1 ms' in text
        assert '滑动列表：目标 12 帧，基线 1 帧，增量 11 帧；匹配 0 帧，未匹配 0 帧' in text
        assert '另有 12 帧匹配状态未提供' in text
        assert 'PRIVATE-FRAME-' not in text and root not in text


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
