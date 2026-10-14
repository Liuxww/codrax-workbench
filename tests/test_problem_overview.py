from copy import deepcopy
import pytest
from perfsage.vnext.problem_overview import cause_summary,aggregate
from perfsage.analysis.problem_statistics import impacts,totals


def finding(identity='one',**extra):
    return dict(observation_id=identity,source_id='trace',trace_id='trace',thread_id=10,
        start_ns=0,end_ns=100_000_000,scope=dict(application='app',test_case='case',operation='op'),**extra)


def frame(row,shader_title='Shader 编译主线程',shader_id='shader_compile'):
    primary=dict(status='supported',mechanism='function_load',function='SmallWork',candidate_impact_ns=3_000_000)
    target=dict(root_cause='SmallWork高负载',analysis_results=[
        dict(root_cause='SmallWork高负载',root_cause_id='function_load',rank=1),
        dict(root_cause=shader_title,root_cause_id=shader_id,source='trace_mechanism',rank=2,
            impact_duration_ms=40,trace_markers=[dict(name='compileShader',start_ns=10_000_000,end_ns=50_000_000)])])
    target['problem_causes']=cause_summary(row,target,primary)
    return dict(frame_key=row['observation_id'],target=target)


def test_larger_supplement_is_ranked_first_without_changing_original_frame():
    row=finding();item=frame(row);original=deepcopy(item)
    core,distribution=aggregate([item],{row['observation_id']:row},1)
    assert core[0]['root_cause']=='Shader 编译' and core[0]['measured_impact_ms']==40
    assert distribution==[dict(root_cause='Shader 编译',affected_frames=1,total_frame_ratio=100,
        aggregation_basis='largest_measured_mechanism')]
    assert item==original
    assert item['target']['analysis_results'][0]['root_cause']=='SmallWork高负载'


def test_shader_aliases_and_thread_titles_share_a_problem_but_wait_is_distinct():
    a=finding('a');b=dict(finding('b'),source_id='other')
    items=[frame(a),frame(b,'shader编译','shader_compilation')]
    core,distribution=aggregate(items,{'a':a,'b':b},2)
    assert core[0]['root_cause']=='Shader 编译'
    assert core[0]['affected_frames']==2 and core[0]['measured_impact_ms']==80
    target=dict(root_cause='unknown',analysis_results=[dict(status='supported',root_cause_id='shader_compile_wait',
        root_cause='等待 Shader 编译完成',impact_duration_ms=30)])
    causes=cause_summary(a,target,dict(status='insufficient',mechanism='unknown'))
    assert causes[0]['key']!='shader_compile'


def test_alias_import_does_not_double_count_impact_or_distribution():
    a=finding('a');b=finding('b')
    core,distribution=aggregate([frame(a),frame(b)],{'a':a,'b':b},1)
    assert core[0]['affected_frames']==1 and core[0]['measured_impact_ms']==40
    assert sum(row['affected_frames'] for row in distribution)==1


def test_unknown_is_not_zero_and_llm_or_association_only_is_not_confirmed():
    row=finding();target=dict(root_cause='UnknownImpact',analysis_results=[
        dict(root_cause='LLM Shader',root_cause_id='shader_compile',source='llm',status='supported',impact_duration_ms=90),
        dict(root_cause='Related Shader',root_cause_id='shader_compile',source='associated_thread',status='supported',impact_duration_ms=80)])
    target['problem_causes']=cause_summary(row,target,dict(status='supported',mechanism='function_load',function='UnknownImpact'))
    core,distribution=aggregate([dict(frame_key='one',target=target)],{'one':row},1)
    assert len(core)==1 and core[0]['measured_impact_ms'] is None
    assert core[0]['unknown_impact_frames']==1 and not distribution


def test_cpp_unions_exact_segments_and_keeps_partial_measurement_conservative():
    values,_=impacts([(0,0,0,40,40,1),(0,1,20,60,40,1)],1,100)
    assert list(values[0])==[60,1,1]
    values,_=impacts([(0,0,0,40,20,0),(0,1,20,60,40,1)],1,100)
    assert list(values[0])==[40,0,1]
    values,_=impacts([(0,0,0,0,-1,0)],1,100)
    assert list(values[0])==[-1,0,0]


def test_cpp_dominant_distribution_is_exclusive_across_duplicate_observations():
    values,_=totals([(0,0,10,1),(1,0,50,1),(0,0,60,1),(1,1,-1,0)],2,exclusive=True)
    assert list(values[:,1])==[1,0]


def test_compact_report_summaries_keep_problem_measurements():
    from perfsage.vnext.external_report import _frame_summary
    row=finding();item=frame(row)
    assert aggregate([_frame_summary(item)],{'one':row},1)==aggregate([item],{'one':row},1)


def test_normalized_extra_keeps_primary_and_original_evidence():
    from perfsage.vnext.problem_overview import normalize_supplementary
    results=[dict(root_cause_id='function_load',root_cause='OriginalPaint高负载',rank=1),
        dict(root_cause_id='shader_compilation',root_cause='shader编译主线程',rank=2,
            evidence='compileShader',thread_id=10)]
    original=deepcopy(results);normalized=normalize_supplementary(results)
    assert normalized[0]==results[0]
    assert normalized[1]['root_cause']=='Shader 编译'
    assert normalized[1]['original_root_cause']=='shader编译主线程'
    assert normalized[1]['thread_id']==10 and normalized[1]['evidence']=='compileShader'
    assert results==original


def test_new_report_version_activates_overview_and_old_results_stay_compatible():
    from test_report_cause_identity import _result
    from perfsage.vnext.legacy_report_adapter import adapt
    result=_result();legacy=adapt(result)
    result['problem_aggregation_version']='supported-mechanism-overview/1'
    for row in result['findings']:
        row['thread_id']=10
        row['end_ns']=row['start_ns']+100_000_000
        row['hypotheses']=[dict(status='supported',mechanism='function_load',function='SmallWork',candidate_impact_ns=3_000_000)]
    result['groups']=[dict(id='load',status='supported',mechanism='function_load',
        members=[row['observation_id'] for row in result['findings']],affected_metric_count=2)]
    def explanations(rows,**kw):
        return {row['observation_id']:[dict(root_cause_id='shader_compile',root_cause='shader编译主线程',
            source='trace_mechanism',impact_duration_ms=40,trace_markers=[dict(name='glCompileShader',thread_id=row['thread_id'],start_ns=row['start_ns'],
                end_ns=row['start_ns']+40_000_000)])] for row in rows}
    original=deepcopy(result);report=adapt(result,explanation_source=explanations)
    assert report['overview']['problem_aggregation_version']=='supported-mechanism-overview/1'
    assert report['overview']['core_issues'][0]['root_cause']=='Shader 编译'
    assert report['overview']['primary_root_cause_distribution'][0]['root_cause']=='SmallWork高负载'
    target=report['frame']['items'][0]['target']
    assert target['analysis_results'][0]['root_cause']=='SmallWork高负载'
    assert target['analysis_results'][1]['root_cause']=='Shader 编译'
    assert result==original and 'problem_aggregation_version' not in legacy['overview']
