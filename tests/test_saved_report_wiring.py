from copy import deepcopy
import hashlib
import json
from pathlib import Path
import uuid

import pytest

from perfsage.vnext.saved_report_inputs import _unit_measurements,frame_scopes,enrich_measurements
from perfsage.vnext.report_operation_statistics import project
from perfsage.vnext.application_function_projection import project as functions
from perfsage.vnext.report_scope_projection import prepare


def fixture():
    sources=[dict(source_id=side+'-'+app,side=side,physical_execution_identity=app+'-01',frame_applications=[app]) for side in ('target','baseline') for app in ('app1','app2')]
    operations=[]
    for source in sources:
        operations.append(dict(source_id=source['source_id'],side=source['side'],status='observed',
            frame_count=4,normal_frames=1,anomaly_frames=2,unmeasured_frames=1,start_ns=0,end_ns=10000000,
            scope=dict(test_case_name='case',test_case_execution_id='01',operation_index=1,operation_name='scroll'),
            frames=[dict(thread_id=1,start_ns=1,end_ns=2)]))
    return dict(sources=sources,findings=[],operation_frame_inventory=dict(operations=operations))


def test_native_operation_statistics_separate_apps_and_deduplicate_intervals():
    result=fixture();result['operation_frame_inventory']['operations'].append(deepcopy(result['operation_frame_inventory']['operations'][0]))
    before=deepcopy(result);rows=project(result)
    assert len(rows)==2
    assert {row['business_identity']['application_name'] for row in rows}=={'app1','app2'}
    for row in rows:
        assert row['target_execution_count']==1 and row['target_frame_count']==4
        assert row['target_anomaly_rate']==pytest.approx(2/3)
        assert row['target_median_duration_ns']==10000000 and row['median_duration_delta_ns']==0
        assert len(row['executions'])==2
    assert result==before


def test_physical_normal_frame_measurement_binds_without_observation_id():
    result=fixture()
    row=dict(status='observed',unknown_ns=0,frame_ref=dict(side='target',source_id='target-app1',thread_id=1,start_ns=1,end_ns=2),
             work=[dict(name='own',thread_role='main',exclusive_running_ns=7)])
    scope=frame_scopes(result,[row]);row['report_scope_binding']=next(iter(scope.values()))
    report=dict(comparison_work_measurements=dict(measurements=[row]))
    assert functions(report,result)['app1']['rows'][0]['target_ns']==7
    assert ('app1','case',1,'scroll') in functions(report,result,by_operation=True)


def test_explicit_native_frame_scene_enum_uses_exact_frame_and_source_app():
    result=fixture();result['findings']=[dict(source_id='target-app1',thread_id=1,start_ns=1,end_ns=2,
        window_evidence=dict(experience_impact=dict(code='click_first_frame')))]
    result['operation_frame_observations']=dict(rows=[dict(source_id='target-app1',side='target',thread_id=1,start_ns=1,end_ns=2,is_jank=True,scope={})])
    before=deepcopy(result);row=prepare(result)['operation_frame_observations']['rows'][0]
    assert row['scope']['application']=='app1'
    assert row['scope']['frame_types']==['first_frame','click_frame']
    assert result==before


def test_saved_count_only_baselines_project_without_trace_queries_and_duplicates():
    result=fixture();operations=result['operation_frame_inventory']['operations']
    for operation in operations:
        operation['scope'].update(operation_start_us=0,operation_end_us=10000)
        operation['frames']=[dict(thread_id=1,frame_identity=i,source_call=i,
            start_ns=i*20000,end_ns=i*20000+10000,detection_state=1 if i<2 else 0)
            for i in range(100)]
    first=operations[0]
    result['operation_frame_observations']=dict(rows=[dict(first['frames'][0],
        source_id=first['source_id'],side=first['side'],scope=first['scope'],is_jank=True,name='saved')])
    before=deepcopy(result);projected=prepare(result)
    rows=projected['operation_frame_observations']['rows']
    assert len(rows)==400 and rows[0]['name']=='saved'
    assert sum(row['is_jank'] is False for row in rows)==392
    assert sum(row['is_jank'] is True for row in rows)==8
    assert len(prepare(projected)['operation_frame_observations']['rows'])==400
    assert result==before


def test_operation_aggregate_binds_sources_omitted_from_timeline():
    from perfsage.vnext.operation_report import previews
    result=fixture();target=result['operation_frame_inventory']['operations'][0]
    scope=dict(target['scope'],application='app1',operation_start_us=0,operation_end_us=10000)
    result['operation_frame_observations']=dict(rows=[dict(source_id=target['source_id'],
        side='target',thread_id=1,frame_identity=1,start_ns=1,end_ns=2,
        is_jank=True,name='saved',scope=scope)],coverage=[],unscoped=0,omitted=0)
    result['_report_operation_comparisons']=project(result)
    html=previews(result)['pages']['operation']
    assert '<td>scroll</td><td>2</td><td>2</td><td>1 / 1</td>' in html


def test_failed_baseline_source_does_not_become_a_zero_measurement():
    from perfsage.vnext.operation_report import _coverage,_operation_count
    result=fixture()
    baseline=next(source for source in result['sources'] if source['source_id']=='baseline-app1')
    baseline['status']='failed'
    row=next(row for row in project(result) if row['business_identity']['application_name']=='app1')
    assert row['target_anomaly_frames']==2
    assert row['baseline_execution_count']==0 and _operation_count(row,'baseline') is None
    known,limits=_coverage([dict(source_id='baseline-app1',side='baseline',status='observed',matched=0,omitted=0)],
                           {'baseline-app1':baseline})
    assert known==[] and limits==['Trace 来源解析失败或不可用']
    baseline['status']='partial'
    row=next(row for row in project(result) if row['business_identity']['application_name']=='app1')
    assert row['baseline_execution_count']==1 and row['baseline_anomaly_frames']==2


def test_saved_asset_hash_and_identity_are_verified_before_projecting():
    directory=Path('outputs/report-wiring-test-assets')/uuid.uuid4().hex;directory.mkdir(parents=True)
    path=directory/'unit.json'
    value=dict(schema='native-analysis-unit-result/1',unit_identity='u',analysis=dict(comparison_contract=dict(comparison_measurements=dict(schema='comparison-measurements/1',causal_claim=False,measurements=[]))))
    path.write_text(json.dumps(value),'utf-8')
    ref=dict(path=str(path),unit_identity='u',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert _unit_measurements(ref)['schema']=='comparison-measurements/1'
    with pytest.raises(ValueError,match='identity'): _unit_measurements(dict(ref,unit_identity='other'))
    with pytest.raises(ValueError,match='digest'): _unit_measurements(dict(ref,sha256='0'*64))


def test_online_redaction_does_not_merge_different_files_with_same_basename():
    from perfsage.vnext.report_scope_projection import private_object_identities
    from perfsage.vnext.operation_saved_evidence import project as evidence
    from perfsage.workbench.artifacts import _project
    findings=[]
    for index,path in enumerate(('/one/shared.db','/two/shared.db')):
        findings.append(dict(source_id='s',observation_id=str(index),side='target',
            scope=dict(application='app',test_case_name='case',operation_index=1,operation_name='read'),
            hypotheses=[dict(status='supported',mechanism='io_blocking',io_detail=dict(file=path,impact_duration_ns=1000000))]))
    clean=_project(private_object_identities(dict(findings=findings)))
    rows=evidence(clean)[('app','case',1,'read')]['IO文件']
    assert len(rows)==2 and rows[0]['name']!=rows[1]['name']
    assert all('/one/' not in row['name'] and '/two/' not in row['name'] for row in rows)


@pytest.mark.parametrize('branch', ['io_objects','blocker_state_observation','state_hypothesis','merged_explanations'])
@pytest.mark.parametrize('depth', [0, 16])
def test_shared_operation_io_branches_preserve_private_object_identity(branch, depth):
    from perfsage.vnext.report_scope_projection import private_object_identities
    from perfsage.vnext.operation_saved_evidence import project as evidence
    from perfsage.workbench.artifacts import _project
    findings=[]
    for index,path in enumerate(('/one/shared.db','/two/shared.db')):
        detail=dict(file=path,impact_duration_ns=1000000)
        child=dict(io_detail=detail)
        cause=dict(status='supported',mechanism='sleep_dependency')
        if branch=='io_objects':cause[branch]=[detail]
        elif branch=='blocker_state_observation':cause[branch]=dict(schema='native-blocker-state-observation/1',components=[child])
        elif branch=='state_hypothesis':cause[branch]=child
        else:cause[branch]=[child]
        # state_hypothesis and merged_explanations already consume one cause
        # level; sleep/root_cause wrappers must preserve the reader's limit.
        for _ in range(depth - (depth>0 and branch in ('state_hypothesis','merged_explanations'))):
            cause=dict(status='supported',mechanism='sleep_dependency',sleep_detail=dict(root_cause=cause))
        findings.append(dict(side='target',source_id='s',observation_id=str(index),
            scope=dict(application='app',test_case_name='case',operation_index=1,operation_name='tap'),hypotheses=[cause]))
    result=dict(findings=findings);before=deepcopy(result)
    clean=_project(private_object_identities(result))
    rows=evidence(clean)[('app','case',1,'tap')]['IO文件']
    assert len(rows)==2 and rows[0]['name']!=rows[1]['name']
    assert all('/one/' not in row['name'] and '/two/' not in row['name'] for row in rows)
    assert result==before


def test_native_counts_preserve_physical_execution_identity_and_unknown_rates():
    from perfsage.analysis.resource_sample_statistics import operation_statistics
    from math import isnan
    # Two captures from one physical execution; exact interval duplicate ignored.
    rows=[(0,0,1,1,4,2,1,1,0,10),(0,0,1,2,4,2,1,1,0,30),
          (0,0,1,2,4,2,1,1,0,30),(0,1,2,3,0,0,0,0,-1,-1)]
    out=operation_statistics(rows,1)[0]
    assert out[:10]==(1,1,8,0,4,0,2,0,2,0)
    assert out[10]==20 and out[13]==pytest.approx(1/3)
    assert isnan(out[11]) and isnan(out[14]) and isnan(out[15])
    with pytest.raises(ValueError):operation_statistics([(0,0,1,1,3,2,2,0,0,10)],1)
