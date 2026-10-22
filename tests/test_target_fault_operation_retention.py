"""Target faults admit operation cohorts before operation-specific statistics."""
from copy import deepcopy
import pytest

from perfsage.analysis.resource_sample_statistics import target_fault_groups
from perfsage.vnext.report_operation_statistics import project
from test_saved_report_wiring import fixture


def test_native_admission_rejects_normal_unknown_and_baseline_only_faults():
    rows=[(0,0,0,0,1,1,0,0,0,10),(0,1,1,1,1,0,1,0,0,20),
          (1,0,2,2,1,0,0,1,0,10),(2,0,3,3,1,0,1,0,0,10),
          (2,1,4,4,1,1,0,0,0,20)]
    assert target_fault_groups(rows,4)==[False,False,True,False]
    with pytest.raises(ValueError):target_fault_groups([(4,*rows[0][1:])],4)


def test_saved_report_statistics_only_compute_admitted_executions(monkeypatch):
    import perfsage.vnext.report_operation_statistics as projection
    result=fixture();operations=result['operation_frame_inventory']['operations']
    # App2 has a baseline fault but no target fault. App1 execution02 has the
    # same business operation as execution01, but its own target is normal.
    for row in operations:
        if row['source_id']=='target-app2':row.update(normal_frames=3,anomaly_frames=0)
    for row in list(operations[:2]):
        extra=deepcopy(row);extra['scope']['test_case_execution_id']='02'
        extra.update(normal_frames=3,anomaly_frames=0)
        operations.append(extra)
    before=deepcopy(result);original=projection.operation_statistics;seen=[]
    def statistics(rows,groups):
        seen.extend(rows);assert groups==1
        return original(rows,groups)
    monkeypatch.setattr(projection,'operation_statistics',statistics)
    output=project(result)
    assert len(output)==1 and output[0]['business_identity']['application_name']=='app1'
    assert {row['test_case_execution_id'] for row in output[0]['executions']}=={'01'}
    assert len(seen)==2 and result==before


def test_normal_only_operation_skips_operation_specific_evidence_computation(monkeypatch):
    from test_operation_target_jank_filter import saved_result,append_execution
    from perfsage.vnext.operation_report import previews
    import perfsage.vnext.application_function_projection as functions
    import perfsage.vnext.operation_saved_evidence as evidence
    import perfsage.vnext.application_trace_projection as scenes
    def forbidden(*args,**kwargs):raise AssertionError('normal-only operation must not compute operation evidence')
    monkeypatch.setattr(functions,'project',forbidden)
    monkeypatch.setattr(evidence,'project',forbidden)
    monkeypatch.setattr(scenes,'special_jank',forbidden)
    result=saved_result();append_execution(result,target=False,baseline=True)
    assert previews(result) is None


def test_bound_normal_frame_of_excluded_execution_skips_function_medians(monkeypatch):
    import perfsage.vnext.application_function_projection as functions
    ref=dict(side='target',source_id='s',thread_id=1,start_ns=1,end_ns=2)
    scope=dict(application='app',test_case_name='case',test_case_execution_id='02',operation_index=1,operation_name='tap')
    measurement=dict(status='complete',frame_ref=ref,
        report_scope_binding=dict(ref,schema='saved-frame-scope-binding/1',scope=scope),
        work=[dict(name='excluded',thread_role='main',exclusive_running_ns=100)])
    def forbidden(*args,**kwargs):raise AssertionError('excluded execution must not compute function medians')
    monkeypatch.setattr(functions,'medians',forbidden)
    assert functions.project(dict(comparison_work_measurements=dict(measurements=[measurement])),{},
        by_operation=True,operation_executions={('app','case',1,'tap'):{'01'}})=={}


def test_empty_authoritative_inventory_does_not_restore_legacy_operation_rows(monkeypatch):
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.report import _render_projected
    from test_operation_target_jank_filter import saved_result
    monkeypatch.setattr(ReportRenderer,'chunks',lambda *args,**kwargs:iter(['rendered']))
    result=saved_result();result['operation_frame_inventory']=dict(operations=[])
    data=dict(overview=dict(operation_distribution=[dict(operation_name='normal',target_count=0)]),frame=dict(items=[]))
    assert list(_render_projected(data,result,None))==['rendered']
    assert data['overview']['operation_distribution']==[]
    assert '<article' not in data['unified_scope_previews']['pages']['operation']


def test_native_reduce_keeps_cross_shard_baseline_and_normal_context_only_for_target_fault(tmp_path):
    import hashlib
    from pathlib import Path
    from contextlib import nullcontext
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.native_checkpoints import _save_outcome
    from test_native_operation_binding import source,operation
    from test_native_parallel_1_sources_scopes import _config
    from perfsage.vnext.operation_report import previews
    config=_config();config['frame_platform']='guest'
    identity=native_unit.implementation_identity();sources=[];operations=[];receipts=[]
    scenarios=[('fault','target','run1','tap',60),('context','target','run1','tap',8),
        ('control','baseline','run1','tap',8),('normal-run','target','run2','tap',8),
        ('baseline-fault','baseline','run2','tap',60),('normal-op','target','run1','normal',8),
        ('normal-control','baseline','run1','normal',8),('orphan','baseline','run1','orphan',60),
        ('foreign-app','baseline','run1','tap',60)]
    for number,(key,side,execution,name,duration) in enumerate(scenarios):
        desc,stamp=source(tmp_path,key,side=side,execution=execution)
        path=Path(desc['path'])
        text=''.join([
            'swapper-0 (0) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120\n',
            'com.example.app-100 (100) [000] .... 0.996000000: print: B|100|ActivityResume\n',
            'com.example.app-100 (100) [000] .... 0.996001000: print: E\n',
            'com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 42\n',
            'com.example.app-100 (100) [000] .... %.9f: print: E\n'%(1+duration/1000),
            'com.example.app-100 (100) [000] .... 1.100000000: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n'])
        if key=='foreign-app':text=text.replace('com.example.app','com.foreign.app')
        path.write_text(text,encoding='utf-8')
        desc['sha256']=hashlib.sha256(path.read_bytes()).hexdigest();sources.append(desc)
        op=operation(desc,stamp,name=name,source_id=key);operations.append(op)
        manifest=dict(run_id='fault-operations',config=config,sources=[desc],metrics=[],local_scopes=[op])
        request=_request(manifest,'retention-%d'%number,'fault-operations',identity)
        request['input_assets']=[dict(desc,cache_directory=str(tmp_path/'facts'/key))]
        outcome=native_unit.execute(request)
        receipts.append(_save_outcome(tmp_path/'receipts',request,outcome,nullcontext,lambda:False))
    manifest=dict(run_id='fault-operations',config=config,sources=sources,metrics=[],local_scopes=operations)
    result=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=receipts,
        frozen_input=dict(manifest=manifest,analysis_fingerprint='fault-operations',implementation=identity,kind='trace')))
    inventory=result['operation_frame_inventory'];observations=result['operation_frame_observations']
    kept={'fault','context','control'}
    assert {row['source_id'] for row in inventory['operations']}==kept,[(row['source_id'],row.get('scope'),row.get('anomaly_frames')) for row in inventory['operations']]
    assert inventory['operation_count']==3 and inventory['retention']=='target_fault_operations'
    assert {row['source_id'] for row in observations['rows']}==kept
    assert {row['source_id'] for row in observations['coverage']}==kept
    assert {row['source_id'] for row in observations['events']}==kept
    assert len(result['operation_execution_comparisons'])==1
    counts=result['operation_execution_comparisons'][0]
    assert counts['target_anomaly_frames']==1 and counts['target_normal_frames']==1
    assert counts['baseline_normal_frames']==1 and counts['baseline_anomaly_frames']==0
    assert 'normal</td>' not in previews(result)['pages']['operation']
    # The complete source inventory remains available for other analysis pages.
    assert len(result['sources'])==len(sources)
    # Baseline root evidence survives the independent operation-detail filter.
    baseline_janks=[row for row in result['findings']
                    if row.get('side')=='baseline' and row.get('metric_kind')=='jank']
    assert {row['source_id'] for row in baseline_janks}=={'baseline-fault','orphan','foreign-app'}
    assert all(row['analysis_depth']=='deep' for row in baseline_janks)


def test_count_only_baseline_display_survives_fault_in_another_shard(tmp_path):
    from contextlib import nullcontext
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.native_checkpoints import _save_outcome
    from test_native_operation_binding import source, operation
    from test_native_parallel_1_sources_scopes import _config
    config=_config();config['frame_platform']='guest'
    identity=native_unit.implementation_identity();sources=[];operations=[];receipts=[]
    for shard, members in enumerate((('normal-target','baseline'),('fault-target',))):
        local_sources=[];local_operations=[]
        for key in members:
            desc,stamp=source(tmp_path,key,side='baseline' if key=='baseline' else 'target')
            if key!='fault-target':
                # Keep the same frame identity, shorten its outer frame to normal.
                from pathlib import Path
                import hashlib
                path=Path(desc['path'])
                path.write_text(''.join([
                    'swapper-0 (0) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120\n',
                    'com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 42\n',
                    'com.example.app-100 (100) [000] .... 1.008000000: print: E\n']),encoding='utf-8')
                desc['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
            local_sources.append(desc);local_operations.append(operation(desc,stamp,source_id=key))
        manifest=dict(run_id='display-shards',config=config,sources=local_sources,metrics=[],local_scopes=local_operations)
        request=_request(manifest,'display-%d'%shard,'display-shards',identity)
        request['input_assets']=[dict(desc,cache_directory=str(tmp_path/'facts'/desc['source_id'])) for desc in local_sources]
        outcome=native_unit.execute(request)
        if shard==0:
            assert outcome['diagnostics']['scope_plan']['operation_detail_demand']['count_only_frames']==2
            assert not outcome['receipt']['payload']['query_request_ledger']
        receipts.append(_save_outcome(tmp_path/'receipts',request,outcome,nullcontext,lambda:False))
        sources.extend(local_sources);operations.extend(local_operations)
    manifest=dict(run_id='display-shards',config=config,sources=sources,metrics=[],local_scopes=operations)
    result=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=receipts,
        frozen_input=dict(manifest=manifest,analysis_fingerprint='display-shards',implementation=identity,kind='trace')))
    rows=result['operation_frame_observations']['rows']
    baseline=[row for row in rows if row['side']=='baseline']
    assert len(baseline)==1 and baseline[0]['is_jank'] is False
    from perfsage.vnext.operation_report import previews
    html=previews(result)['pages']['operation']
    assert '基线 展示 1 帧' in html
    assert '无帧数据' not in html
