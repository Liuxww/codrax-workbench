import json
import gzip
import zipfile
import sys
import pytest
import pandas as pd
from pathlib import Path

from perfsage.synthetic_trace import write_trace
from perfsage.vnext.engine import (create_run, revise_run, analyze_run, continue_investigation,
    render_run, attach_comparisons,derive_observations,run_status,compare_results,probe_inputs,
    request_cancel,AnalysisCancelled,_parse_version,fact_capabilities)
from perfsage import native_trace,trace_adapters,trace_pipeline_vnext
from perfsage.vnext.benchmark import benchmark_run
from perfsage.vnext.importer import scan
from perfsage.vnext.trace_converter import validate_config as validate_trace_conversion_config
from perfsage.vnext.importer import read_metric_bundle
from perfsage.vnext.metrics import present_fence_metrics, comparison_contract, ledgers, mechanism_ledger
from perfsage.vnext.contracts import validate_metric
from perfsage.vnext.anomaly import select,plan_unlabelled_fragments
from perfsage.vnext.catalog import Catalog
from perfsage.vnext.legacy_report_adapter import adapt as adapt_report, _overall as report_overall
from perfsage.vnext.legacy_report_adapter import (_frame_vsync, _hypothesis_title,
    _hypothesis_detail, _other_running_functions)
from perfsage.vnext.investigation import normalize_thread_name


def _forbid_python_solver(monkeypatch):
    from perfsage.vnext import engine
    def reject(*args, **kwargs):
        raise AssertionError('Production analysis must use the complete native unit')
    for name in ('query_snapshot','snapshot','plan_frame_matches','analyze_observation',
                 '_analyze_run_oracle_context'):
        if hasattr(engine,name):monkeypatch.setattr(engine,name,reject)


def _native_checkpoint_references(run):
    order=json.loads((run/'native-unit-order.json').read_text(encoding='utf-8'))
    references=order['receipts']
    assert references
    for reference in references:
        assert Path(reference['path']).is_file()
        assert reference['implementation']['abi']==1
        assert len(reference['implementation']['artifact_sha256'])==64
        assert reference['source_identities']
    return references


def _forbid_native_recompute(monkeypatch):
    from perfsage import native_unit
    def reject(*args, **kwargs):
        raise AssertionError('Explicit completed-task resume must reuse its saved result')
    monkeypatch.setattr(native_unit,'execute',reject)
    monkeypatch.setattr(native_unit,'reduce',reject)


@pytest.mark.parametrize('raw,expected',[
    ('binder:37722_6','binder'),('HwBinder:352_1','HwBinder'),
    ('OS_IPC_14_45174','OS_IPC'),('OS_FFRT_2_1097','OS_FFRT'),
    ('CompThread_0','CompThread'),('DDGRTask__1','DDGRTask'),
    ('dh-irq-bind-12','dh-irq-bind'),('udk-irq-12','udk-irq'),
    ('#tp-default-437','#tp-default'),('ledThreadPool-2','ledThreadPool'),
    ('kworker/12:0','kworker/12:0'),('composer@2.1-service','composer@2.1-service'),
    ('wk:0/0/1/14','wk:0/0/1/14')])
def test_thread_instance_name_normalization(raw,expected):
    assert normalize_thread_name(raw)==expected


def _metric(path):
    payload = {"records": [
        {"record_id": "target-1", "metric_kind": "jank",
         "metric_definition_id": "internal-jank", "definition_revision": "r1",
         "side": "target", "count": 2, "sample_id": "sample-1",
         "scope": {"application": "reader", "test_case": "open-list", "operation": "scroll"},
         "locations": [{"trace_id": "target.trace", "thread_id": 10,
                         "unit": "us", "start": 1000001, "end": 1000095}]},
        {"record_id": "baseline-1", "metric_kind": "jank",
         "metric_definition_id": "internal-jank", "definition_revision": "r1",
         "side": "baseline", "count": 1, "sample_id": "sample-1",
         "scope": {"application": "reader", "test_case": "open-list", "operation": "scroll"},
         "locations": [{"trace_id": "baseline.trace", "thread_id": 10,
                         "unit": "us", "start": 1000001, "end": 1000080}]}
    ]}
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class _VNextExternalJankProvider:
    def __init__(self,trace_name='provider.trace',frame_id='100'):
        self.trace_name=trace_name;self.frame_id=frame_id;self.calls=[]
        self.operations=pd.DataFrame([dict(test_case_name='case',test_case_execution_id='one',
            operation_id='op',operation_name='open',operation_index=1,operation_type='click',
            operation_start_time_us=0,operation_duration_s=2)])
    def list_operations(self):return {'target':self.operations}
    def load_jank_frames(self,**kwargs):
        self.calls.append('load_jank_frames')
        return pd.DataFrame([dict(trace_id=self.trace_name,frame_id=self.frame_id,application_name='reader',
            test_case_name='case',test_case_execution_id='one',operation_id='op',process_name='reader',
            thread_id=10,frame_start_time_us=1000001,frame_duration_ms=120)])
    def load_events(self,**kwargs):
        self.calls.append('load_events')
        return pd.DataFrame(columns=['test_case_name','test_case_execution_id','operation_id',
            'thread_name','thread_id','event_type','event_start_time_us'])
    def load_frames(self,**kwargs):
        raise AssertionError('vNext provider mode must not load full frame tables')


def test_provider_is_external_jank_authority_while_vnext_resolves_trace_frame(tmp_path):
    trace=tmp_path/'provider.trace'
    trace.write_text(
        'main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
        'main-10 ( 100) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
        'main-10 ( 100) [000] .... 1.120001: tracing_mark_write: E\n',encoding='utf-8')
    provider=_VNextExternalJankProvider(trace.name)
    run=create_run([trace],tmp_path/'workspace',provider=provider,jank_mode='external',workers=1)
    imported=json.loads((run/'import.json').read_text(encoding='utf-8'))
    assert imported['provider_jank_count']==1
    assert imported['metrics'][0]['metric_definition_id']=='provider_jank_frame'
    assert provider.calls==['load_events','load_jank_frames']
    result=analyze_run(run,workers=1)
    metric=next(row for row in result['metrics'] if row['metric_definition_id']=='provider_jank_frame')
    assert metric['locations'][0]['resolved_by']=='perfsage_trace_frame_index'
    assert metric['locations'][0]['start']==1000001000
    assert result['findings'] and result['findings'][0]['scope']['test_case_name']=='case'
    frame=next(row for row in adapt_report(result)['frame']['items']
               if row['frame_key']==result['findings'][0]['observation_id'])
    # The marker resolves the provider's frame even if this tiny Trace lacks
    # enough complete scheduler evidence for a supported causal conclusion.
    assert result['findings'][0]['result']['frame_trace_window']['duration_ms']>0
    assert any(track['kind']=='slice' for track in
               result['findings'][0]['result']['frame_trace_window']['tracks'])
    if frame['target']['root_cause']=='原因待确认':
        # The observed marker preview remains useful for an unknown cause;
        # displaying it must not turn missing scheduler coverage into support.
        assert frame['trace_evidence']['target']['duration_ms']==120.0
        assert result['findings'][0]['primary_conclusion']['status']!='supported'


def test_provider_and_metric_file_cannot_both_define_external_jank(tmp_path):
    trace=tmp_path/'provider.trace';write_trace(trace,1,'running','target')
    provider=_VNextExternalJankProvider(trace.name)
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[{
        'record_id':'other','metric_kind':'jank','metric_definition_id':'other-jank',
        'definition_revision':'1','side':'target','count':1,
        'locations':[{'trace_id':trace.name,'unit':'us','start':1000001,'end':1000010}]}]}),encoding='utf-8')
    with pytest.raises(ValueError,match='authority is ambiguous'):
        create_run([trace],tmp_path/'workspace',provider=provider,metrics=metrics,
                   jank_mode='external',workers=1)


def test_provider_missing_frame_number_uses_bounded_trace_time_fallback(tmp_path):
    trace=tmp_path/'provider.trace'
    trace.write_text(
        'main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
        'main-10 ( 100) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
        'main-10 ( 100) [000] .... 1.120001: tracing_mark_write: E\n',encoding='utf-8')
    provider=_VNextExternalJankProvider(trace.name,frame_id=-1)
    result=analyze_run(create_run([trace],tmp_path/'workspace',provider=provider,
        jank_mode='external',workers=1),workers=1)
    metric=next(row for row in result['metrics'] if row['metric_definition_id']=='provider_jank_frame')
    assert metric['locations'][0]['resolved_by']=='provider_time_nearest_within_1s'
    assert metric['locations'][0]['start']==1000001000


def test_directory_run_generates_report_and_reuses_parse_cache(tmp_path,monkeypatch):
    _forbid_python_solver(monkeypatch)
    source = tmp_path / "source"
    target = source / "target.trace"
    baseline = source / "baseline.trace"
    write_trace(target, 2, "running", "target")
    write_trace(baseline, 2, "running", "baseline")
    metrics = _metric(tmp_path / "metrics.json")
    run = create_run([target], tmp_path / "workspace", baseline=[baseline],
                     metrics=metrics, workers=2)
    first = analyze_run(run, workers=2)
    references=_native_checkpoint_references(run)
    assert {row['side'] for reference in references for row in reference['source_identities']}=={'target','baseline'}
    _forbid_native_recompute(monkeypatch)
    second = analyze_run(run, workers=2, resume=True)
    assert first["status"] == "succeeded"
    assert first["ledgers"]["overall"] == {
        "target": 2, "baseline": 1, "delta": 1, "unit": "source_count"
    }
    assert first["comparison_contract"]["method"] == "paired"
    paired = [f for f in first["findings"] if f["side"] == "target"]
    assert paired and paired[0]["comparison"]["status"] == "paired"
    assert "state_delta_ns" in paired[0]["comparison"]
    assert paired[0]['query_profile']=='all'
    assert paired[0]['analysis_depth']=='deep'
    assert {'scheduler_states','function_calls','running_intervals'} <= set(
        paired[0]['investigation_plan']['fact_families'])
    assert paired[0]['query_coverage']['complete'] is True
    assert paired[0]['result']['states_ns']['running']>0
    assert paired[0]['result']['wakeup_source_graph']['status']=='no_observed_wakeup_source'
    assert second['analysis_fingerprint']==first['analysis_fingerprint']
    events=[json.loads(line) for line in (run/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    assert any(row['stage']=='resume' and row['status']=='reused' for row in events)
    report = render_run(run)
    assert report.is_file()
    report_text=report.read_text(encoding="utf-8")
    assert "codrax分析报告" in report_text
    assert all(label in report_text for label in ('总览','根因分析','应用分析','用例分析','操作分析','帧分析'))
    assert 'file:///' in report_text
    assert second['constraint_revision']['id'].startswith('constraints-')
    # The synthetic trace has no CPU frequency/limit evidence. Running must
    # fail closed instead of inventing a function-load optimization.
    assert second['optimizations']==[]
    assert adapt_report(second)['progressive_diagnosis']['issue_cases'][0]['action']==''
    assert first['coverage']['deep_observations']==2
    assert first['coverage']['shallow_only_observations']==1
    assert first['coverage']['normal_control_observations']==1
    assert {'plan_fragments','shallow_scan','select_anomalies','deep_investigation'} <= {
        node['kind'] for node in first['task_graph']['nodes']}
    assert any(node['kind']=='fact_query_branch' and node.get('profile')=='all'
               for node in first['task_graph']['nodes'])
    assert (run/'reconciliation.json').is_file()
    reconciliation_node=next(node for node in second['task_graph']['nodes']
                             if node['kind']=='export_reconciliation')
    assert reconciliation_node['status']=='succeeded'
    assert reconciliation_node['artifact']==str(run/'reconciliation.json')
    grouping_node=next(node for node in second['task_graph']['nodes']
                       if node['kind']=='validate_groups')
    assert grouping_node['status']=='succeeded'


@pytest.mark.skipif(native_trace.discover_trace_lexer_library() is None,
                    reason='native library unavailable')
def test_cold_compact_shallow_and_normal_controls_share_one_query(tmp_path,monkeypatch):
    _forbid_python_solver(monkeypatch)
    target=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(target,2,'running','target');write_trace(baseline,2,'running','baseline')
    metrics=_metric(tmp_path/'metrics.json')
    config=tmp_path/'windowed.json'
    config.write_text(json.dumps({'budgets':{'compact_direct_max_bytes':0}}),encoding='utf-8')
    run=create_run([target],tmp_path/'workspace',baseline=[baseline],metrics=metrics,
                   backend='cpp',workers=1,config_path=config)
    result=analyze_run(run,workers=1)
    assert result['coverage']['normal_control_observations']==1
    references=_native_checkpoint_references(run)
    assert len(references)==1
    assert {row['side'] for row in references[0]['source_identities']}=={'target','baseline'}
    assert result['coverage']['analyzed']==2
    assert result['coverage']['matched_metrics']==2
    controls=[row for row in result['findings'] if row['metric_kind']=='jank_control']
    assert len(controls)==1 and controls[0]['count']==0
    assert controls[0]['query_coverage']['complete'] is True


def test_unrelated_metric_revision_does_not_invalidate_every_source_shallow_cache(tmp_path,monkeypatch):
    _forbid_python_solver(monkeypatch)
    first_trace=tmp_path/'first.trace';second_trace=tmp_path/'second.trace'
    write_trace(first_trace,2,'running','target');write_trace(second_trace,2,'runnable','target')
    metrics_path=tmp_path/'metrics.json'
    def write_metrics(second_count):
        rows=[]
        for name,count in (('first',1),('second',second_count)):
            rows.append({'record_id':name,'metric_kind':'jank','metric_definition_id':'jank',
                'definition_revision':'1','side':'target','count':count,
                'locations':[{'trace_id':name+'.trace','thread_id':10,'unit':'us',
                              'start':1000001,'end':1000095}]})
        metrics_path.write_text(json.dumps({'records':rows}),encoding='utf-8')
    workspace=tmp_path/'workspace';write_metrics(1)
    first=analyze_run(create_run([first_trace,second_trace],workspace,metrics=metrics_path,workers=1),workers=1)
    write_metrics(2)
    updated_run=create_run([first_trace,second_trace],workspace,metrics=metrics_path,workers=1)
    updated=analyze_run(updated_run,workers=1)
    assert first['analysis_fingerprint']!=updated['analysis_fingerprint']
    assert [(row['source_id'],row['sha256']) for row in first['sources']]==[
        (row['source_id'],row['sha256']) for row in updated['sources']]
    assert {row['record_id']:row['count'] for row in updated['metrics']}=={'first':1,'second':2}
    first_id=next(row['source_id'] for row in first['sources'] if row['path']==str(first_trace.resolve()))
    before=next(row for row in first['findings'] if row['source_id']==first_id)
    after=next(row for row in updated['findings'] if row['source_id']==first_id)
    assert before['scope']==after['scope']
    assert before['result']['states_ns']==after['result']['states_ns']
    assert [(row['mechanism'],row['status'],row.get('function')) for row in before['hypotheses']]==[
        (row['mechanism'],row['status'],row.get('function')) for row in after['hypotheses']]
    references=_native_checkpoint_references(updated_run)
    assert {row['source_id'] for reference in references for row in reference['source_identities']}=={
        row['source_id'] for row in updated['sources']}
    # Completed tasks clean parser state. A new metric revision performs a new
    # native analysis rather than inventing reuse of a global shallow cache.
    assert updated['stage_metrics'] and not any(row['cache_hit'] for row in updated['stage_metrics'])


def test_report_pages_follow_available_dimensions_without_changing_style(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    run=create_run([trace],tmp_path/'workspace',workers=1)
    result=analyze_run(run,workers=1)
    html=(run/'report.html').read_text(encoding='utf-8')
    assert result['metrics']==[]
    assert result['coverage']['deep_observations']==0
    assert result['coverage']['shallow_only_observations']>=1
    assert 'data-page-target="overview"' in html
    assert 'data-page-target="root-cause"' in html
    assert '<button class="tab" type="button" data-page-target="application"' in html
    assert '<button class="tab" type="button" data-page-target="test-case"' not in html
    assert '<button class="tab" type="button" data-page-target="operation"' not in html
    assert '<button class="tab" type="button" data-page-target="frame"' not in html
    assert '<div id="versionPriorityFrontier"' not in html
    assert '<div id="applicationChart"' in html
    assert 'class="app-shell"' in html and 'class="top-nav"' in html


def test_unlabelled_batch_recognizes_qualified_android_frame_marker(tmp_path):
    trace=tmp_path/'qualified.trace';write_trace(trace,1,'running','target')
    trace.write_text(trace.read_text(encoding='utf-8').replace('B|100|DrawFrame',
        'B|100|android.view.Choreographer#doFrame 42'),encoding='utf-8')
    result=analyze_run(create_run([trace],tmp_path/'workspace',workers=1),workers=1)
    assert result['findings']
    assert result['findings'][0]['scope']['frame_phase']=='frame_schedule'
    assert result['findings'][0]['scope']['frame_role']=='ui'


def test_report_pages_follow_input_dimensions_even_without_selected_findings():
    result={
        'metrics':[{
            'metric_kind':'jank','side':'target','count':1,
            'scope':{'application':'reader','test_case':'open-list','operation':'scroll'},
        }],
        'findings':[], 'groups':[], 'optimizations':[],
        'ledgers':{'overall':{'target':1,'baseline':0},'by_metric_kind':{}},
        'scope_views':[],
    }
    adapted=adapt_report(result)
    assert adapted['report_layout']['pages']==[
        'overview','root-cause','application','test-case','operation','frame']


def test_continue_investigation_resumes_saved_frontier_and_rebuilds_report(tmp_path):
    trace=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(trace,1,'sleep','target');write_trace(baseline,1,'running','baseline')
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[
        {'record_id':'target-1','metric_kind':'jank','metric_definition_id':'internal-jank',
         'definition_revision':'r1','side':'target','count':1,'sample_id':'sample-1',
         'scope':{'application':'reader'},
         'locations':[{'trace_id':trace.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]},
        {'record_id':'baseline-1','metric_kind':'jank','metric_definition_id':'internal-jank',
         'definition_revision':'r1','side':'baseline','count':0,'sample_id':'sample-1',
         'scope':{'application':'reader'},
         'locations':[{'trace_id':baseline.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]}
    ]}),encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps(
        {'budgets':{'max_investigation_nodes':1},'thresholds':{'sleep_wakeup_min_duration_us':0}}),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',baseline=[baseline],metrics=metrics,config_path=config,workers=1)
    first=analyze_run(run,workers=1)
    finding=next(row for row in first['findings'] if row['side']=='target')
    graph=finding['result']['wakeup_source_graph']
    assert graph['status']=='budget_exhausted' and len(graph['nodes'])==1 and graph['frontier']
    protocol=finding['result']['continuation']
    assert protocol['schema']=='perfsage-vnext-continuation/1'
    assert protocol['continuation_token']
    assert protocol['partial_reasons'][0]['code']=='wakeup_node_budget_exhausted'
    assert protocol['completed_coverage']['wakeup_frontier_count']==1
    assert protocol['source_snapshot']['sha256']
    second=continue_investigation(run,additional_nodes=4)
    updated=next(row for row in second['findings'] if row['observation_id']==finding['observation_id'])
    resumed=updated['result']['wakeup_source_graph']
    assert second['analysis_generation']==2
    assert len(resumed['nodes'])==2 and resumed['status']=='observed_sources' and not resumed['frontier']
    assert updated['result']['continuation']['generation']==2
    assert updated['result']['continuation']['continuation_token'] is None
    assert updated['result']['continuation']['stop_reason']=='completed'
    assert second['continuations'][-1]['observations'][0]['prior_nodes']==1
    assert (run/'report.html').is_file()


def test_resume_does_not_reuse_analysis_when_imported_trace_changed(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    run=create_run([trace],tmp_path/'workspace',workers=1)
    first=analyze_run(run,workers=1)
    assert first['status']=='succeeded'
    trace.write_text(trace.read_text(encoding='utf-8')+'\n# changed after import\n',encoding='utf-8')
    resumed=analyze_run(run,workers=1,resume=True)
    assert resumed['status']=='failed'
    assert resumed['coverage']['failed']==1
    assert 'content changed' in resumed['sources'][0]['error']


def test_continuation_rejects_changed_source_snapshot(tmp_path):
    trace=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(trace,1,'sleep','target');write_trace(baseline,1,'running','baseline')
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[
        {'record_id':'target-1','metric_kind':'jank','metric_definition_id':'j','definition_revision':'1',
         'side':'target','count':1,'sample_id':'same','locations':[{
             'trace_id':trace.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]},
        {'record_id':'baseline-1','metric_kind':'jank','metric_definition_id':'j','definition_revision':'1',
         'side':'baseline','count':0,'sample_id':'same','locations':[{
             'trace_id':baseline.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]}
    ]}),encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps(
        {'budgets':{'max_investigation_nodes':1},'thresholds':{'sleep_wakeup_min_duration_us':0}}),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',baseline=[baseline],metrics=metrics,
                   config_path=config,workers=1)
    result=analyze_run(run,workers=1)
    assert any(row.get('result',{}).get('wakeup_source_graph',{}).get('frontier')
               for row in result['findings'])
    trace.write_text(trace.read_text(encoding='utf-8')+'\n# changed after analysis\n',encoding='utf-8')
    with pytest.raises(ValueError,match='source snapshot changed'):
        continue_investigation(run,additional_nodes=4)


def test_continuation_protocol_keeps_budget_and_source_gaps_separate():
    from perfsage.vnext.engine import _continuation_protocol
    observation={'observation_id':'o','metric_id':'m','sample_id':'s',
                 'investigation_plan':{'fact_families':['wakeup']}}
    source={'source_id':'trace','sha256':'abc'}
    query={'thread_id':10,'start_time_us':1,'end_time_us':9,
           'investigation_profile':'sleep','max_wakeup_nodes':1,'max_wakeup_depth':8}
    result={'quality':[{'line':7,'reason':'malformed_sched_switch'}],
            'unknown_ns':2000,'wakeup_source_graph':{
                'status':'budget_exhausted','nodes':[{'thread_id':10}],
                'edges':[],'frontier':[{'thread_id':20,'start_ns':1000,'end_ns':9000,'depth':1}]}}
    protocol=_continuation_protocol(observation,source,query,result)
    assert [row['code'] for row in protocol['partial_reasons']]==[
        'wakeup_node_budget_exhausted','source_quality_gap','source_quality_gap']
    assert {row['code'] for row in protocol['quality_gaps']}=={
        'malformed_sched_switch','scheduler_coverage_incomplete'}
    assert protocol['completed_coverage']['event_families_complete'] is False


def test_continuation_rejects_tampered_token(tmp_path):
    trace=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(trace,1,'sleep','target');write_trace(baseline,1,'running','baseline')
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[
        {'record_id':'t','metric_kind':'jank','metric_definition_id':'j','definition_revision':'1',
         'side':'target','count':1,'sample_id':'s','locations':[{
             'trace_id':trace.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]},
        {'record_id':'b','metric_kind':'jank','metric_definition_id':'j','definition_revision':'1',
         'side':'baseline','count':0,'sample_id':'s','locations':[{
             'trace_id':baseline.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]}
    ]}),encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps(
        {'budgets':{'max_investigation_nodes':1},'thresholds':{'sleep_wakeup_min_duration_us':0}}),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',baseline=[baseline],metrics=metrics,
                   config_path=config,workers=1)
    result=analyze_run(run,workers=1)
    finding=next(row for row in result['findings']
                 if row.get('result',{}).get('wakeup_source_graph',{}).get('frontier'))
    finding['result']['continuation']['continuation_token']='tampered'
    (run/'analysis.json').write_text(json.dumps(result),encoding='utf-8')
    with pytest.raises(ValueError,match='token integrity'):
        continue_investigation(run,additional_nodes=4)


def test_startup_report_uses_adaptive_pages_and_startup_semantics(tmp_path):
    target=tmp_path/'startup-target.trace';baseline=tmp_path/'startup-baseline.trace'
    write_trace(target,2,'running','target');write_trace(baseline,2,'running','baseline')
    payload={'records':[
        {'record_id':'st','metric_kind':'startup','metric_definition_id':'launch','definition_revision':'1',
         'side':'target','measurement':{'value':900,'unit':'ms'},'scope':{'application':'reader'},
         'locations':[{'trace_id':target.name,'thread_id':10,'unit':'us','start':1000001,'end':1000095}]},
        {'record_id':'sb','metric_kind':'startup','metric_definition_id':'launch','definition_revision':'1',
         'side':'baseline','measurement':{'value':700,'unit':'ms'},'scope':{'application':'reader'},
         'locations':[{'trace_id':baseline.name,'thread_id':10,'unit':'us','start':1000001,'end':1000080}]}
    ]}
    metrics=tmp_path/'startup.json';metrics.write_text(json.dumps(payload),encoding='utf-8')
    run=create_run([target],tmp_path/'workspace',baseline=[baseline],metrics=metrics,workers=1)
    result=analyze_run(run,workers=1);html=(run/'report.html').read_text(encoding='utf-8')
    adapted=adapt_report(result)
    assert result['ledgers']['overall']['delta']==200
    assert '应用启动性能分析' in html
    assert '目标启动耗时中位数' in html
    assert '<button class="tab" type="button" data-page-target="application"' in html
    assert '<button class="tab" type="button" data-page-target="test-case"' not in html
    assert '<button class="tab" type="button" data-page-target="operation"' not in html
    assert '<button class="tab" type="button" data-page-target="frame"' not in html
    assert adapted['frame']['items']==[]
    assert adapted['report_layout']['impact_unit']=='次启动'
    assert adapted['overview']['application_distribution']==[
        {'app_name':'reader','target_count':1,'baseline_count':1}]


def test_resume_reuses_only_successful_matching_analysis(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    run=create_run([trace],tmp_path/'workspace',workers=1)
    first=analyze_run(run,workers=1)
    before=(run/'analysis.json').read_bytes()
    resumed=analyze_run(run,workers=1,resume=True)
    assert resumed['analysis_fingerprint']==first['analysis_fingerprint']
    assert (run/'analysis.json').read_bytes()==before
    events=[json.loads(line) for line in (run/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    assert events[-1]['stage']=='resume' and events[-1]['status']=='reused'


def test_durable_cancel_request_stops_and_explicit_resume_clears_it(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    run=create_run([trace],tmp_path/'workspace',workers=1)
    requested=request_cancel(run,'operator_requested')
    assert requested['schema']=='perfsage-vnext-cancel/1'
    assert run_status(run)['cancellation']['requested'] is True
    with pytest.raises(AnalysisCancelled,match='operator_requested'):
        analyze_run(run,workers=1)
    cancelled=[row for row in run_status(run)['stages'] if row['stage']=='analyze'][-1]
    assert cancelled['status']=='cancelled'
    resumed=analyze_run(run,workers=1,resume=True)
    assert resumed['status']=='succeeded'
    assert run_status(run)['cancellation']=={'requested':False,'request':None}
    events=[json.loads(line) for line in (run/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    assert any(row['stage']=='resume' and row['status']=='cancel_request_cleared' for row in events)


def test_status_explains_cache_and_benchmark_reports_declared_warm_mode(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    run=create_run([trace],tmp_path/'workspace',workers=1);analyze_run(run,workers=1)
    status=run_status(run)
    assert status['cache']['by_stage'] and 'failed stages never count as success' in status['cache']['reuse_rule']
    assert all(item['reasons'] for item in status['cache']['by_stage'].values())
    assert any('computed_after_missing_checkpoint' in item['reasons']
               for item in status['cache']['by_stage'].values())
    assert status['execution_backend']['interval']=='cpp'
    assert sum(status['execution_backend']['trace_extractors'].values())==1
    assert sum(status['execution_backend']['scheduler_semantics'].values())==1
    assert sum(status['execution_backend']['marker_semantics'].values())==1
    benchmark=benchmark_run(run,repeat=2)
    assert benchmark['mode']=='fresh_analysis_warm_filesystem' and benchmark['repeat']==2
    assert benchmark['wall_ms']['median']>=0 and benchmark['input_bytes']>0


def test_parse_cache_identity_uses_explicit_component_semantic_versions():
    version=_parse_version({'lexer_backend':'python'})
    assert version==[trace_pipeline_vnext.TRACE_FACT_VERSION,
        native_trace.TRACE_PARSER_VERSION,trace_adapters.TRACE_ADAPTER_VERSION,'python',None,
        'trace-converter/1','unconfigured',
        trace_pipeline_vnext.validate_function_candidate_policy()]
    assert all(not (isinstance(value,str) and len(value)==64 and
                   all(char in '0123456789abcdef' for char in value)) for value in version)


def test_same_content_is_not_dropped_across_sides(tmp_path,monkeypatch):
    _forbid_python_solver(monkeypatch)
    trace = tmp_path / "same.trace"
    write_trace(trace, 1, "running", "target")
    rows = scan([trace, trace], {str(trace.resolve()): "target"})
    # Exact duplicate input is deduplicated.
    assert len(rows) == 1
    copied = tmp_path / "baseline.trace"
    copied.write_bytes(trace.read_bytes())
    rows = scan([trace, copied], {str(trace.resolve()): "target",
                                  str(copied.resolve()): "baseline"})
    assert [(x.side, x.sha256) for x in rows] == [("target", rows[0].sha256),
                                                  ("baseline", rows[0].sha256)]
    run=create_run([trace],tmp_path/'workspace',baseline=[copied],workers=2)
    result=analyze_run(run,workers=2)
    assert result['coverage']['analyzed']==2
    assert len(result['sources'])==2
    assert {row['side'] for row in result['sources']}=={'target','baseline'}
    assert len({row['source_id'] for row in result['sources']})==2
    assert len({row['sha256'] for row in result['sources']})==1
    identities={(row['source_id'],row['side'],row['sha256'])
        for reference in _native_checkpoint_references(run) for row in reference['source_identities']}
    assert identities=={(row['source_id'],row['side'],row['sha256']) for row in result['sources']}


def test_directory_scan_ignores_non_trace_extensions(tmp_path):
    trace = tmp_path / "ok.trace"
    write_trace(trace, 1, "running", "target")
    (tmp_path / "bad.bin").write_bytes(b"\x00\x01\x02")
    assert [item.path for item in scan([tmp_path])] == [str(trace.resolve())]
    named=tmp_path/'looks-like-trace.txt'
    named.write_bytes(trace.read_bytes())
    assert [item.path for item in scan([tmp_path])] == [str(trace.resolve())]
    explicit,=scan([named])
    assert explicit.status=='unsupported' and explicit.format=='unsupported_extension'
    run = create_run([tmp_path], tmp_path / "workspace", workers=1)
    result = analyze_run(run, workers=1)
    assert result["status"] == "succeeded"
    assert result["coverage"]["analyzed"] == 1
    assert result["coverage"]["unsupported"] == 0


def test_gzip_text_ftrace_is_detected_and_analyzed_without_temp_extraction(tmp_path):
    plain=tmp_path/'plain.trace';write_trace(plain,1,'running','target')
    compressed=tmp_path/'plain.trace.gz'
    with gzip.open(str(compressed),'wb') as stream:stream.write(plain.read_bytes())
    plain.unlink()
    source,=scan([compressed])
    assert source.format=='gzip_text_ftrace' and source.status=='observed'
    result=analyze_run(create_run([compressed],tmp_path/'workspace',workers=1),workers=1)
    assert result['coverage']['analyzed']==1


def test_configured_binary_trace_converter_creates_validated_cached_text_artifact(tmp_path,monkeypatch):
    _forbid_python_solver(monkeypatch)
    from perfsage.vnext import trace_converter
    conversion_artifacts=[]
    original_conversion=trace_converter.convert
    def observe_conversion(*args,**kwargs):
        artifact=original_conversion(*args,**kwargs)
        path=Path(artifact['path'])
        assert path.is_file() and 'B|10|Frame' in path.read_text(encoding='utf-8')
        conversion_artifacts.append(path)
        return artifact
    monkeypatch.setattr(trace_converter,'convert',observe_conversion)
    binary=tmp_path/'capture.pftrace';binary.write_bytes(b'\x00perfetto-binary-fixture')
    calls=tmp_path/'calls.txt';script=tmp_path/'convert.py'
    script.write_text(
        "import pathlib,sys\n"
        "out=pathlib.Path(sys.argv[sys.argv.index('--output')+1])\n"
        "calls=pathlib.Path(sys.argv[sys.argv.index('--calls')+1])\n"
        "calls.write_text((calls.read_text() if calls.exists() else '')+'1')\n"
        "out.write_text('main-10 ( 10) [000] .... 1.000000: tracing_mark_write: B|10|Frame\\n'"
        "+'main-10 ( 10) [000] .... 1.020000: tracing_mark_write: E|10\\n')\n",
        encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps({'trace_conversion':{
        'enabled':True,'semantic_version':'fake/1','executable':sys.executable,
        'args':[str(script),'--input','{input_path}','--output','{output_path}','--calls',str(calls)],
        'extensions':['.pftrace']}}),encoding='utf-8')
    run=create_run([binary],tmp_path/'workspace',workers=1,config_path=config)
    imported=json.loads((run/'import.json').read_text(encoding='utf-8'))
    assert imported['sources'][0]['format']=='external_binary'
    first=analyze_run(run,workers=1)
    assert first['coverage']['analyzed']==1
    assert conversion_artifacts and calls.read_text()=='1'
    for path in conversion_artifacts:
        path.relative_to(run/'converted-traces')
        assert not path.exists()  # Completed-task cleanup keeps reports, not parser inputs.
    assert first['sources'][0]['conversion']['semantic_version']=='fake/1'
    assert binary.read_bytes()==b'\x00perfetto-binary-fixture'
    _native_checkpoint_references(run)
    _forbid_native_recompute(monkeypatch)
    resumed=analyze_run(run,workers=1,resume=True)
    assert resumed['analysis_fingerprint']==first['analysis_fingerprint']
    assert calls.read_text()=='1'


def test_binary_trace_is_not_guessed_without_explicit_converter(tmp_path):
    binary=tmp_path/'capture.pftrace';binary.write_bytes(b'\x00perfetto-binary-fixture')
    source,=scan([binary])
    assert source.format=='binary_unsupported' and source.status=='unsupported'
    with pytest.raises(ValueError,match='semantic_version'):
        validate_trace_conversion_config({'enabled':True,'executable':sys.executable,
            'args':['{input_path}','{output_path}'],'extensions':['.pftrace']})


def test_configured_converter_accepts_explicit_binary_hitrace_zip_container(tmp_path):
    archive=tmp_path/'capture.sys.zip'
    with zipfile.ZipFile(str(archive),'w',zipfile.ZIP_DEFLATED) as output:
        output.writestr('capture.sys',b'\x00binary-hitrace')
    script=tmp_path/'convert.py';script.write_text(
        "import pathlib,sys\n"
        "pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_text("
        "'main-10 ( 10) [000] .... 1.000000: cpu_frequency: state=1000000 cpu_id=0\\n')\n",
        encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps({'trace_conversion':{
        'enabled':True,'semantic_version':'fake-zip/1','executable':sys.executable,
        'args':[str(script),'--input','{input_path}','--output','{output_path}'],
        'extensions':['.sys.zip']}}),encoding='utf-8')
    run=create_run([archive],tmp_path/'workspace',workers=1,config_path=config)
    imported=json.loads((run/'import.json').read_text(encoding='utf-8'))
    assert imported['sources'][0]['format']=='external_binary'
    result=analyze_run(run,workers=1)
    assert result['coverage']['analyzed']==1
    assert result['sources'][0]['conversion']['semantic_version']=='fake-zip/1'


def test_binary_converter_never_runs_above_declared_input_budget(tmp_path):
    binary=tmp_path/'capture.pftrace';binary.write_bytes(b'\x00too-large')
    marker=tmp_path/'converter-was-called';script=tmp_path/'convert.py'
    script.write_text("import pathlib,sys\npathlib.Path(%r).write_text('called')\n" % str(marker),encoding='utf-8')
    config=tmp_path/'config.json';config.write_text(json.dumps({
        'budgets':{'max_trace_bytes':4},'trace_conversion':{
        'enabled':True,'semantic_version':'budget/1','executable':sys.executable,
        'args':[str(script),'{input_path}','{output_path}'],'extensions':['.pftrace']}}),encoding='utf-8')
    result=analyze_run(create_run([binary],tmp_path/'workspace',workers=1,config_path=config),workers=1)
    assert result['coverage']['failed']==1
    assert 'exceeds max_trace_bytes' in result['sources'][0]['error']
    assert not marker.exists()


def test_text_trace_with_resource_events_only_is_recognized(tmp_path):
    trace=tmp_path/'resource-only.trace'
    trace.write_text(
        'worker-20 ( 20) [000] .... 1.000000: block_rq_issue: dev=8,0 sector=42 nr_sector=8\n'
        'worker-20 ( 20) [000] .... 1.010000: block_rq_complete: dev=8,0 sector=42 nr_sector=8\n',
        encoding='utf-8')
    source,=scan([trace])
    assert source.format=='text_ftrace' and source.status=='observed'
    result=analyze_run(create_run([trace],tmp_path/'workspace',workers=1),workers=1)
    assert result['coverage']['analyzed']==1


def test_systrace_html_is_detected_and_analyzed_without_temp_extraction(tmp_path):
    plain=tmp_path/'plain.trace';write_trace(plain,1,'running','target')
    html=tmp_path/'trace.html'
    html.write_bytes(b'<!doctype html><script class="trace-data" type="application/text">\n'+
                     plain.read_bytes()+b'</script>')
    plain.unlink()
    source,=scan([html])
    assert source.format=='html_systrace' and source.status=='observed'
    result=analyze_run(create_run([html],tmp_path/'workspace',workers=1),workers=1)
    assert result['coverage']['analyzed']==1
    parsed=result['sources'][0]
    assert parsed['adapter_caveats']==['evidence_line_numbers_reference_extracted_trace_payload']


def test_zip_text_ftrace_is_detected_and_analyzed_without_extraction(tmp_path):
    plain=tmp_path/'plain.trace';write_trace(plain,1,'running','target')
    archive=tmp_path/'trace.zip'
    with zipfile.ZipFile(str(archive),'w',zipfile.ZIP_DEFLATED) as output:
        output.writestr('../must-not-be-extracted.trace',plain.read_bytes())
        output.writestr('README.txt','diagnostic bundle')
    plain.unlink()
    source,=scan([archive])
    assert source.format=='zip_text_ftrace' and source.status=='observed'
    result=analyze_run(create_run([archive],tmp_path/'workspace',workers=1),workers=1)
    assert result['coverage']['analyzed']==1
    assert result['sources'][0]['format']=='zip_text_ftrace'
    assert result['sources'][0]['archive_member']=='../must-not-be-extracted.trace'
    assert result['sources'][0]['adapter_caveats']==[
        'evidence_line_numbers_reference_extracted_trace_payload']
    assert not (tmp_path.parent/'must-not-be-extracted.trace').exists()


def test_zip_systrace_html_is_detected_and_analyzed(tmp_path):
    plain=tmp_path/'plain.trace';write_trace(plain,1,'running','target')
    html=b'<!doctype html><script class="trace-data">\n'+plain.read_bytes()+b'</script>'
    archive=tmp_path/'trace-html.zip'
    with zipfile.ZipFile(str(archive),'w',zipfile.ZIP_DEFLATED) as output:
        output.writestr('capture.html',html)
    source,=scan([archive])
    assert source.format=='zip_html_systrace' and source.status=='observed'
    result=analyze_run(create_run([archive],tmp_path/'workspace-html',workers=1),workers=1)
    assert result['coverage']['analyzed']==1


def test_zip_with_multiple_trace_payloads_is_explicitly_ambiguous(tmp_path):
    plain=tmp_path/'plain.trace';write_trace(plain,1,'running','target')
    archive=tmp_path/'ambiguous.zip'
    with zipfile.ZipFile(str(archive),'w') as output:
        output.writestr('one.trace',plain.read_bytes())
        output.writestr('two.trace',plain.read_bytes())
    source,=scan([archive])
    assert source.format=='zip_ambiguous' and source.status=='unsupported'


def test_zip_with_no_trace_payload_is_explicitly_unsupported(tmp_path):
    archive=tmp_path/'documents.zip'
    with zipfile.ZipFile(str(archive),'w') as output:output.writestr('README.txt','hello')
    source,=scan([archive])
    assert source.format=='zip_unsupported_payload' and source.status=='unsupported'


def test_html_without_explicit_trace_data_stays_unsupported(tmp_path):
    html=tmp_path/'page.html'
    html.write_text('<!doctype html><script>const sample="sched_switch:";</script>',encoding='utf-8')
    source,=scan([html])
    assert source.format=='html_unsupported' and source.status=='unsupported'


def test_text_probe_accepts_long_headers_and_sched_waking_only(tmp_path):
    trace=tmp_path/'long-header.trace'
    trace.write_text(('# trace option header\n'*600)+
        'waker-20 ( 20) [000] .... 1.000000: sched_waking: comm=main pid=10 prio=120 target_cpu=001\n',
        encoding='utf-8')
    source,=scan([trace])
    assert source.format=='text_ftrace' and source.status=='observed'


def test_parse_budget_exhaustion_is_not_reported_as_generic_failure(tmp_path):
    trace=tmp_path/'large.trace';write_trace(trace,4,'running','target')
    override=tmp_path/'config.json'
    override.write_text(json.dumps({'budgets':{'max_trace_bytes':trace.stat().st_size+1,'max_events_per_trace':1}}),encoding='utf-8')
    result=analyze_run(create_run([trace],tmp_path/'workspace',config_path=override,workers=1),workers=1)
    assert result['sources'][0]['status']=='budget_exhausted'
    assert result['status']=='failed'


def test_present_fence_metric_never_guesses_without_refresh_period():
    presents = [
        {"event_id": "a", "fence_kind": "present", "signal_ns": 0},
        {"event_id": "b", "fence_kind": "present", "signal_ns": 33_333_334},
    ]
    assert present_fence_metrics(presents, "trace", "target")[1]["status"] == "unsupported"
    rows, quality = present_fence_metrics(presents, "trace", "target", refresh_hz=60)
    assert quality["missed_present_opportunities"] == 1
    assert rows[0]["count"] == 1


def test_present_fence_exact_slots_do_not_require_refresh_and_never_cross_sequences():
    presents=[
        {'event_id':'a','fence_kind':'present','signal_ns':0,'sequence_id':'one','slot_index':10},
        {'event_id':'b','fence_kind':'present','signal_ns':50000000,'sequence_id':'one','slot_index':13},
        {'event_id':'c','fence_kind':'present','signal_ns':60000000,'sequence_id':'two','slot_index':40},
        {'event_id':'d','fence_kind':'present','signal_ns':70000000,'sequence_id':'two','slot_index':41},
    ]
    rows,quality=present_fence_metrics(presents,'trace','target')
    assert len(rows)==1 and rows[0]['count']==2 and rows[0]['estimate'] is False
    assert rows[0]['scope']['sequence']=='one'
    assert quality['exact_intervals']==2 and quality['estimated_intervals']==0


def test_present_fence_virtual_display_is_a_separate_scope():
    presents=[
        {'event_id':'a','fence_kind':'present','signal_ns':0,'sequence_id':'one','slot_index':1,'virtual_display':False},
        {'event_id':'b','fence_kind':'present','signal_ns':1,'sequence_id':'one','slot_index':3,'virtual_display':False},
        {'event_id':'c','fence_kind':'present','signal_ns':0,'sequence_id':'one','slot_index':1,'virtual_display':True},
        {'event_id':'d','fence_kind':'present','signal_ns':1,'sequence_id':'one','slot_index':4,'virtual_display':True},
    ]
    rows,_=present_fence_metrics(presents,'trace','target')
    assert sorted((row['scope']['display_type'],row['count']) for row in rows)==[('physical',1),('virtual',2)]


@pytest.mark.parametrize('refresh_hz',[30,60,90,120])
def test_present_fence_stable_period_estimate_supports_declared_rates(refresh_hz):
    period=1_000_000_000/refresh_hz
    presents=[
        {'event_id':'a','fence_kind':'present','signal_ns':0,'sequence_id':'active'},
        {'event_id':'b','fence_kind':'present','signal_ns':round(period*2),'sequence_id':'active'},
    ]
    rows,quality=present_fence_metrics(presents,'trace','target',refresh_hz=refresh_hz)
    assert len(rows)==1 and rows[0]['count']==1 and rows[0]['estimate'] is True
    assert quality['estimated_intervals']==1


def test_present_fence_quality_reports_duplicates_unknown_ranges_and_unmappable_gaps():
    duplicate=[
        {'event_id':'a','fence_kind':'present','signal_ns':0,'sequence_id':'active','slot_index':1},
        {'event_id':'a2','fence_kind':'present','signal_ns':0,'sequence_id':'active','slot_index':1},
        {'event_id':'b','fence_kind':'present','signal_ns':100,'sequence_id':'active','slot_index':3},
    ]
    rows,quality=present_fence_metrics(duplicate,'trace','target')
    assert rows[0]['count']==1 and quality['duplicate_signals']==1
    unknown=[
        {'event_id':'u1','fence_kind':'present','signal_ns':0,'sequence_id':None,'active_range_known':False},
        {'event_id':'u2','fence_kind':'present','signal_ns':100,'sequence_id':None,'active_range_known':False},
    ]
    assert present_fence_metrics(unknown,'trace','target',refresh_hz=60)[1]['reason']=='active_sequence_missing'
    wrong=[{'event_id':'x','fence_kind':'release','signal_ns':0,'sequence_id':'active'}]
    assert present_fence_metrics(wrong,'trace','target',refresh_hz=60)[1]['reason']=='present_signal_missing'


def test_present_fence_refresh_switch_does_not_bridge_rate_groups():
    presents=[
        {'event_id':'a','fence_kind':'present','signal_ns':0,'sequence_id':'active','refresh_hz':60},
        {'event_id':'b','fence_kind':'present','signal_ns':33333333,'sequence_id':'active','refresh_hz':60},
        {'event_id':'c','fence_kind':'present','signal_ns':40000000,'sequence_id':'active','refresh_hz':120},
        {'event_id':'d','fence_kind':'present','signal_ns':56666667,'sequence_id':'active','refresh_hz':120},
    ]
    rows,quality=present_fence_metrics(presents,'trace','target')
    assert sorted(row['scope']['refresh_hz'] for row in rows)==[60,120]
    assert sum(row['count'] for row in rows)==2 and quality['resolved_intervals']==2


def test_present_fence_bundle_is_not_mixed_into_external_jank_mode(tmp_path):
    trace=tmp_path/'target.trace'
    write_trace(trace,1,'running','target')
    bundle={"records":[],"present_fences":[
        {"trace_id":"target.trace","side":"target","fence_kind":"present","signal_ns":0},
        {"trace_id":"target.trace","side":"target","fence_kind":"present","signal_ns":33333334}
    ]}
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps(bundle),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',metrics=metrics,refresh_hz=60,workers=1)
    result=analyze_run(run,workers=1)
    assert 'jank' not in result['ledgers']['by_metric_kind']
    assert result['present_fence_quality']==[]
    assert not result['metrics']


def test_present_fence_bundle_never_changes_selected_external_mode(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    payload={'records':[],'present_fences':[
        {'trace_id':'target.trace','side':'target','fence_kind':'present','signal_ns':0},
        {'trace_id':'target.trace','side':'target','fence_kind':'present','signal_ns':33333334}]}
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps(payload),encoding='utf-8')
    result=analyze_run(create_run([trace],tmp_path/'workspace',metrics=metrics,workers=1),workers=1)
    assert result['status']=='succeeded'
    assert result['present_fence_quality']==[]
    assert 'jank' not in result['ledgers']['by_metric_kind']


def test_trace_adapter_present_fences_are_facts_not_an_implicit_jank_definition(tmp_path):
    trace=tmp_path/'target.trace'
    trace.write_text(
        'main-10 ( 100) [000] .... 1.001000: display_present_signal: display_id=internal layer_id=app active_sequence=a slot_index=1 virtual_display=0\n'
        'main-10 ( 100) [000] .... 1.034000: display_present_signal: display_id=internal layer_id=app active_sequence=a slot_index=3 virtual_display=0\n',encoding='utf-8')
    override=tmp_path/'config.json'
    override.write_text(json.dumps({'jank_detection':{'mode':'external'},'present_fence':{'adapter':{
        'event_names':['display_present_signal']}}}),encoding='utf-8')
    result=analyze_run(create_run([trace],tmp_path/'workspace',config_path=override,workers=1),workers=1)
    fence=[row for row in result['metrics'] if row['metric_definition_id']=='present_fence_gap']
    assert fence==[]
    assert result['present_fence_quality']==[]


def test_probe_uses_same_explicit_present_adapter_as_import(tmp_path):
    trace=tmp_path/'target.trace'
    trace.write_text(
        'main-10 ( 100) [000] .... 1.001000: display_present_signal: active_sequence=a slot_index=1\n',
        encoding='utf-8')
    override=tmp_path/'config.json'
    override.write_text(json.dumps({'present_fence':{'adapter':{
        'event_names':['display_present_signal']}}}),encoding='utf-8')
    result=probe_inputs([trace],config_path=override)
    assert result['summary']['supported']==1
    assert result['sources'][0]['capabilities']==['explicit_present_signals']


def test_probe_reports_clock_identity_quality_timing_and_metric_association(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,2,'running','target')
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[
        {'record_id':'j-1','metric_kind':'jank','metric_definition_id':'internal-jank',
         'definition_revision':'r1','side':'target','count':1,
         'locations':[{'trace_id':trace.name,'unit':'us','start':1000001,'end':1000040}]}
    ]}),encoding='utf-8')
    result=probe_inputs([trace],metrics=metrics)
    source=result['sources'][0]
    assert source['clock']['domain']=='trace-local'
    assert source['identity']['thread_count']>=1
    assert source['quality']['status'] in ('observed','partial')
    assert source['elapsed_ms']>=0
    assert result['metric_probe']['records']==1
    assert result['metric_probe']['matched']==1
    assert [row['stage'] for row in result['stage_metrics']]==['scan','parse_probe']


def test_external_metric_source_never_falls_back_to_trace_present_fences(tmp_path):
    trace=tmp_path/'target.trace'
    trace.write_text(
        'main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
        'main-10 ( 100) [000] .... 1.001000: display_present_signal: active_sequence=a slot_index=1\n'
        'main-10 ( 100) [000] .... 1.034000: display_present_signal: active_sequence=a slot_index=3\n',encoding='utf-8')
    override=tmp_path/'config.json'
    override.write_text(json.dumps({'metric_source':'external','present_fence':{'adapter':{
        'event_names':['display_present_signal']}}}),encoding='utf-8')
    result=analyze_run(create_run([trace],tmp_path/'workspace',config_path=override,workers=1),workers=1)
    assert not any(row['metric_definition_id']=='present_fence_gap' for row in result['metrics'])
    assert result['present_fence_quality']==[]


def test_metric_import_is_idempotent_and_rejects_same_identity_conflicts(tmp_path):
    base={'record_id':'jank-1','metric_kind':'jank','metric_definition_id':'internal-jank',
          'definition_revision':'r1','side':'target','source_id':'exporter','snapshot_id':'snap-1','count':2}
    path=tmp_path/'metrics.json'
    path.write_text(json.dumps({'records':[base,dict(base)]}),encoding='utf-8')
    assert len(read_metric_bundle(path)['records'])==1
    changed=dict(base,count=3)
    path.write_text(json.dumps({'records':[base,changed]}),encoding='utf-8')
    with pytest.raises(ValueError,match='identity .* conflicts'):
        read_metric_bundle(path)


def test_metric_bundle_preserves_explicit_comparison_universe_and_exposure(tmp_path):
    records=[]
    for side,count in (('target',40),('baseline',20)):
        records.append({'record_id':side,'metric_kind':'jank','metric_definition_id':'internal-jank',
            'definition_revision':'r1','side':side,'count':count})
    context={'schema':'perfsage-comparison-context/1','method':'stratified_normalized',
        'requested_universe':{'target':['t-1','t-2'],'baseline':['b-1']},
        'exposure':{'target':{'execution_count':20,'coverage_status':'complete'},
                    'baseline':{'execution_count':10,'coverage_status':'complete'}},
        'conditions':{'comparable':True},'matching_rule_version':'operation-v1'}
    path=tmp_path/'metrics.json';path.write_text(json.dumps(
        {'records':records,'comparison_context':context}),encoding='utf-8')
    bundle=read_metric_bundle(path)
    contract=comparison_contract(bundle['records'],bundle['comparison_context'])
    books=ledgers(bundle['records'],contract)
    assert contract['method']=='stratified_normalized'
    assert contract['requested_universe']['target']==['t-1','t-2']
    assert contract['exposure_basis']=='execution_count'
    assert books['overall']['delta']==20
    assert books['normalized']=={'basis':'execution_count','target':2.0,'baseline':2.0,
                                 'delta':0.0,'eligible':True}
    report=adapt_report({'metrics':bundle['records'],'findings':[],'groups':[],
        'comparison_contract':contract,'ledgers':books,'coverage':{},'scope_views':[]})
    audit=report['comparison_audit']
    assert audit['method_label']=='分层规范化'
    assert audit['target']['execution_count']==20
    assert audit['baseline']['execution_count']==10
    assert audit['normalized']['delta']==0.0


def test_comparison_context_revision_recomputes_analysis_but_reuses_trace_parse(tmp_path,monkeypatch):
    _forbid_python_solver(monkeypatch)
    target=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(target,1,'running','target');write_trace(baseline,1,'running','baseline')
    records=[]
    for side,path,count in (('target',target,2),('baseline',baseline,1)):
        records.append({'record_id':side,'metric_kind':'jank','metric_definition_id':'j',
            'definition_revision':'1','side':side,'sample_id':'same','count':count,
            'locations':[{'trace_id':path.name,'thread_id':10,'unit':'us',
                          'start':1000001,'end':1000095}]})
    first_metrics=tmp_path/'first.json';first_metrics.write_text(json.dumps({
        'records':records,'comparison_context':{'method':'paired','matched_pairs':[
            {'target_sample_id':'same','baseline_sample_id':'same'}]}}),encoding='utf-8')
    second_metrics=tmp_path/'second.json';second_metrics.write_text(json.dumps({
        'records':records,'comparison_context':{'method':'raw_counts_only'}}),encoding='utf-8')
    workspace=tmp_path/'workspace'
    first=analyze_run(create_run([target],workspace,baseline=[baseline],metrics=first_metrics,workers=1),workers=1)
    second_run=create_run([target],workspace,baseline=[baseline],metrics=second_metrics,workers=1)
    second=analyze_run(second_run,workers=1)
    assert first['analysis_fingerprint']!=second['analysis_fingerprint']
    assert first['comparison_contract']['method']=='paired'
    assert second['comparison_contract']['method']=='raw_counts_only'
    assert [(row['source_id'],row['sha256'],row['side']) for row in first['sources']]==[
        (row['source_id'],row['sha256'],row['side']) for row in second['sources']]
    assert first['coverage']['analyzed']==second['coverage']['analyzed']==2
    assert next(row for row in first['findings'] if row['side']=='target')['comparison']['status']=='paired'
    assert next(row for row in second['findings'] if row['side']=='target')['comparison']['status']=='unpaired'
    assert {row['source_id'] for reference in _native_checkpoint_references(second_run)
        for row in reference['source_identities']}=={row['source_id'] for row in second['sources']}
    assert second['stage_metrics'] and not any(row['cache_hit'] for row in second['stage_metrics'])


def test_explicit_pairing_supports_different_side_sample_ids():
    rows=[]
    for record_id,side,sample,count in (('t','target','target-launch',3),('b','baseline','base-launch',1)):
        rows.append(validate_metric({'record_id':record_id,'metric_kind':'jank',
            'metric_definition_id':'internal-jank','definition_revision':'r1','side':side,
            'sample_id':sample,'count':count}))
    context={'method':'paired','matching_rule_version':'declared-v1',
             'matched_pairs':[{'target_sample_id':'target-launch','baseline_sample_id':'base-launch'}]}
    from perfsage.vnext.contracts import validate_comparison_context
    contract=comparison_contract(rows,validate_comparison_context(context))
    books=ledgers(rows,contract)
    assert contract['method']=='paired'
    assert books['transitions']['positive_change']==2
    assert books['transitions']['W'][0]['identity']=={
        'target_sample_id':'target-launch','baseline_sample_id':'base-launch'}


def test_explicit_cross_side_pair_drives_observation_evidence_comparison():
    rows=[]
    for record_id,side,sample,count in (('t','target','target-launch',3),('b','baseline','base-launch',1)):
        rows.append(validate_metric({'record_id':record_id,'metric_kind':'jank',
            'metric_definition_id':'internal-jank','definition_revision':'r1','side':side,
            'sample_id':sample,'count':count}))
    from perfsage.vnext.contracts import validate_comparison_context
    contract=comparison_contract(rows,validate_comparison_context({'method':'paired',
        'matching_rule_version':'declared-v1','matched_pairs':[
            {'target_sample_id':'target-launch','baseline_sample_id':'base-launch'}]}))
    observations=[]
    for metric,duration in zip(rows,(300,100)):
        observations.append({'observation_id':metric['side'],'side':metric['side'],
            'metric_id':metric['metric_id'],'metric_kind':'jank','metric_definition_id':'internal-jank',
            'sample_id':metric['sample_id'],'thread_id':10,'start_ns':0,'end_ns':duration,
            'count':metric['count'],'scope':{},'result':{'states_ns':{'running':duration},'functions':[]}})
    attach_comparisons(observations,contract)
    assert observations[0]['comparison']['baseline_observation_id']=='baseline'
    assert observations[0]['comparison']['duration_delta_ns']==200


def test_mechanism_ledger_preserves_transition_category_and_union_coverage():
    rows=[]
    for record_id,side,sample,count in (('t','target','same',2),('b','baseline','same',0)):
        rows.append(validate_metric({'record_id':record_id,'metric_kind':'jank',
            'metric_definition_id':'internal-jank','definition_revision':'r1','side':side,
            'sample_id':sample,'count':count}))
    books=ledgers(rows,comparison_contract(rows))
    findings=[{'observation_id':'o1','metric_id':rows[0]['metric_id'],'sample_id':'same',
        'side':'target','source_id':'s','trace_id':'t','thread_id':10,'start_ns':1,'end_ns':2,
        'evidence_refs':['trace'], 'hypotheses':[
            {'mechanism':'cpu_supply','status':'supported'},
            {'mechanism':'priority','status':'supported'}]}]
    entries,coverage=mechanism_ledger(findings,books['transitions'])
    assert {row['transition_category'] for row in entries}=={'W'}
    assert coverage=={'status':'observed','evidence_level':'supported','numerator':1,
                      'denominator':1,'ratio':1.0}


def test_normalized_comparison_requires_complete_exposure_and_declared_comparability():
    rows=[validate_metric({'record_id':side,'metric_kind':'jank','metric_definition_id':'j',
        'definition_revision':'1','side':side,'count':1}) for side in ('target','baseline')]
    from perfsage.vnext.contracts import validate_comparison_context
    context=validate_comparison_context({'method':'stratified_normalized',
        'exposure':{'target':{'execution_count':2,'coverage_status':'partial'},
                    'baseline':{'execution_count':2,'coverage_status':'complete'}},
        'conditions':{'comparable':True}})
    contract=comparison_contract(rows,context)
    assert contract['method']=='not_comparable'
    assert 'normalization_eligibility_missing' in contract['reasons']


def test_mixed_metric_contract_uses_per_kind_pairing_without_cross_kind_conflicts():
    rows=[]
    for record_id,kind,side,sample in (
            ('jt','jank','target','jt'),('jb','jank','baseline','jb'),
            ('st','startup','target','st'),('sb','startup','baseline','sb')):
        raw={'record_id':record_id,'metric_kind':kind,'metric_definition_id':kind,
             'definition_revision':'1','side':side,'sample_id':sample}
        if kind=='startup':raw['measurement']={'value':100 if side=='target' else 80,'unit':'ms'}
        else:raw['count']=2 if side=='target' else 1
        rows.append(validate_metric(raw))
    from perfsage.vnext.contracts import validate_comparison_context
    context=validate_comparison_context({'by_metric_kind':{
        'jank':{'method':'paired','matched_pairs':[{'target_sample_id':'jt','baseline_sample_id':'jb'}]},
        'startup':{'method':'paired','matched_pairs':[{'target_sample_id':'st','baseline_sample_id':'sb'}]}}})
    contract=comparison_contract(rows,context)
    assert contract['method']=='multiple_metric_kinds'
    assert contract['by_metric_kind']['jank']['method']=='paired'
    assert contract['by_metric_kind']['startup']['method']=='paired'


def test_mixed_metric_ledgers_keep_per_kind_normalization_and_transitions():
    rows=[]
    for record_id,kind,side,sample,value in (
            ('jt','jank','target','jt',4),('jb','jank','baseline','jb',2),
            ('st','startup','target','st',120),('sb','startup','baseline','sb',100)):
        raw={'record_id':record_id,'metric_kind':kind,'metric_definition_id':kind,
             'definition_revision':'1','side':side,'sample_id':sample}
        if kind=='startup':raw['measurement']={'value':value,'unit':'ms'}
        else:raw['count']=value
        rows.append(validate_metric(raw))
    from perfsage.vnext.contracts import validate_comparison_context
    context=validate_comparison_context({'by_metric_kind':{
        'jank':{'method':'stratified_normalized',
                'exposure':{'target':{'execution_count':2,'coverage_status':'complete'},
                            'baseline':{'execution_count':2,'coverage_status':'complete'}},
                'conditions':{'comparable':True}},
        'startup':{'method':'paired','matched_pairs':[
            {'target_sample_id':'st','baseline_sample_id':'sb'}]}}})
    contract=comparison_contract(rows,context)
    books=ledgers(rows,contract)
    assert books['normalized'] is None
    assert books['normalized_by_metric_kind']['jank']['delta']==1.0
    assert books['transitions_by_metric_kind']['startup']['W'][0]['positive']==20
    report=adapt_report({'metrics':rows,'findings':[],'groups':[],
        'comparison_contract':contract,'ledgers':books,'coverage':{},'scope_views':[]})
    assert report['comparison_audit']['method']=='stratified_normalized'
    assert report['comparison_audit']['normalized']['delta']==1.0


def test_comparison_quality_extracts_status_from_structured_payload():
    rows=[validate_metric({'record_id':side,'metric_kind':'jank','metric_definition_id':'j',
        'definition_revision':'1','side':side,'sample_id':'same','count':1,
        'quality':{'status':'observed','details':['complete']}}) for side in ('target','baseline')]
    contract=comparison_contract(rows)
    assert contract['quality']=={'target':['observed'],'baseline':['observed']}


def test_present_signal_import_is_idempotent_and_rejects_event_conflicts(tmp_path):
    signal={'event_id':'present-1','trace_id':'trace','side':'target','fence_kind':'present',
            'signal_ns':100,'sequence_id':'active'}
    path=tmp_path/'signals.json'
    path.write_text(json.dumps({'records':[],'present_fences':[signal,dict(signal)]}),encoding='utf-8')
    assert len(read_metric_bundle(path)['present_fences'])==1
    changed=dict(signal,signal_ns=200)
    path.write_text(json.dumps({'records':[],'present_fences':[signal,changed]}),encoding='utf-8')
    with pytest.raises(ValueError,match='identity present-1 conflicts'):
        read_metric_bundle(path)


def test_mixed_startup_and_jank_keep_separate_comparison_contracts():
    rows=[
        validate_metric({"record_id":"j","metric_kind":"jank","metric_definition_id":"jank","definition_revision":"1","side":"target","count":1}),
        validate_metric({"record_id":"s","metric_kind":"startup","metric_definition_id":"launch","definition_revision":"1","side":"target","measurement":{"value":100,"unit":"ms"}})
    ]
    contract=comparison_contract(rows)
    assert contract['method']=='multiple_metric_kinds'
    assert set(contract['by_metric_kind'])=={'jank','startup'}
    books=ledgers(rows,contract)
    assert report_overall({'ledgers':books},'jank')==(1,0)
    assert report_overall({'ledgers':books},'startup')==(100,0)


def test_unlabelled_anomaly_selection_uses_robust_reference_not_all_rows():
    def row(side, duration):
        return {"side": side, "start_ns": 0, "end_ns": duration,
                "metric_id": None, "result": {"functions": [
                    {"name": "prepare source 300", "start_ns": 0, "end_ns": duration}
                ]}}
    observations = [row("baseline", x) for x in (100_000, 101_000, 99_000)]
    observations += [row("target", 102_000), row("target", 180_000)]
    select(observations)
    target = [x for x in observations if x["side"] == "target"]
    assert [x["selection"]["selected"] for x in target] == [False, True]
    assert all(x["normalized_function"] == "prepare source {n}" for x in observations)


def test_unlabelled_fragment_plan_is_bounded_deterministic_and_auditable():
    rows=[]
    for index,duration in enumerate((100_000,101_000,99_000,100_500)):
        rows.append({'source_id':'baseline','side':'baseline','key':'1:%d' % index,
                     'name':'DrawFrame 1','duration_ns':duration})
    for index,duration in enumerate((100_000,180_000,190_000,200_000)):
        rows.append({'source_id':'target','side':'target','key':'1:%d' % index,
                     'name':'DrawFrame 2','duration_ns':duration})
    first=plan_unlabelled_fragments(rows,max_observations=3)
    second=plan_unlabelled_fragments(list(reversed(rows)),max_observations=3)
    assert first==second
    inventory=first['inventory']
    assert inventory['candidate_fragments']==8
    assert inventory['materialized_fragments']==3
    assert inventory['selected_anomaly_fragments']==3
    assert inventory['omitted_anomaly_fragments']==0
    assert inventory['status']=='budget_exhausted'


def test_fragment_plan_preserves_aggregate_hint_without_promoting_it_to_cause():
    signal={'dominant_state':'runnable','pressure_time_ms':12.5,
            'scope':'whole_trace_non_causal_hint'}
    rows=[{'source_id':'target','side':'target','key':'1:1','name':'DrawFrame',
           'duration_ns':100_000,'aggregate_signal':signal}]
    plan=plan_unlabelled_fragments(rows,max_observations=1)['by_source']['target']['1:1']
    assert plan['aggregate_signal']==signal
    assert 'cause' not in plan['aggregate_signal']


def test_compact_aggregate_counts_remain_visible_before_window_hydration():
    raw={'states':{},'functions':{},'wakes':{},'priorities':{},'cpu_frequencies':{},
         'cpu_frequency_limits':{},'blocked_reasons':{},'binder_pairs':{'pairs':[]},
         'io_intervals':[],'interrupt_intervals':[],'cpu_idle_intervals':[],
         'present_signals':[],'compact_index':{'states':9,'functions':4,'wakes':3},
         'aggregate_facts':{'thread_states':[{'interval_count':9}],
                            'resource_event_counts':{'cpu_frequency':7,
                                                     'sched_blocked_reason':2}}}
    capabilities=fact_capabilities(raw)
    assert capabilities['scheduler_intervals']=={'status':'observed','count':9}
    assert capabilities['function_intervals']=={'status':'observed','count':4}
    assert capabilities['wakeup_events']=={'status':'observed','count':3}
    assert capabilities['cpu_frequency_events']=={'status':'observed','count':7}
    assert capabilities['blocked_reason_events']=={'status':'observed','count':2}


def test_unlabelled_directory_materializes_bounded_candidates_without_hiding_population(tmp_path):
    target=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(target,30,'running','target');write_trace(baseline,30,'running','baseline')
    config=tmp_path/'config.json'
    config.write_text(json.dumps({'budgets':{'max_unlabelled_observations':5}}),encoding='utf-8')
    run=create_run([target],tmp_path/'workspace',baseline=[baseline],workers=1,config_path=config)
    result=analyze_run(run,workers=1)
    inventory=result['fragment_inventory']
    assert inventory['candidate_fragments']==60
    assert inventory['selected_anomaly_fragments']==30
    assert inventory['materialized_fragments']==5
    assert inventory['summarized_only_fragments']==55
    assert inventory['omitted_anomaly_fragments']==25
    assert result['coverage']['observations']==5
    assert result['coverage']['fragment_candidates']==60
    assert result['coverage']['omitted_fragments']==55
    assert result['coverage']['budget_omitted_fragments']==26
    assert 'unlabelled_fragment_materialization_budget_exhausted' in result['limitations']


def test_unlocalized_thread_metric_uses_bounded_top_coverage_threads():
    raw={'states':{str(tid):[[0,100+tid,'running',1,2]] for tid in range(1,6)},'functions':{},
         'thread_names':{},'priorities':{},'cpu_frequencies':{},'blocked_reasons':{},'binder_events':[],
         'binder_pairs':{},'io_intervals':[],'wakes':{},'quality':[]}
    metric=validate_metric({'record_id':'x','metric_kind':'jank','metric_definition_id':'x','definition_revision':'1',
        'side':'target','locations':[{'trace_id':'x.trace','unit':'ns','start':0,'end':1000}]})
    source={'source_id':'s','path':'x.trace','side':'target'}
    rows=derive_observations(source,raw,[metric],'python',max_threads=2)
    assert len(rows)==2
    assert rows[0]['thread_selection']=={'total':5,'selected':2,'truncated':True,'reason':'top_observed_coverage'}


def test_startup_phase_locations_create_distinct_observations(tmp_path):
    trace=tmp_path/'launch.trace';write_trace(trace,2,'running','target')
    from perfsage.trace_pipeline_vnext import snapshot,file_digest
    raw=snapshot(trace,file_digest(trace))
    metric=validate_metric({'record_id':'launch','metric_kind':'startup','metric_definition_id':'launch',
        'definition_revision':'1','side':'target','startup_type':'cold','measurement':{'value':900,'unit':'ms'},
        'scope':{'application':'reader'},'locations':[
            {'trace_id':trace.name,'thread_id':10,'unit':'us','start':1000001,'end':1000040,'phase':'response'},
            {'trace_id':trace.name,'thread_id':10,'unit':'us','start':1000040,'end':1000095,'phase':'first_frame'}]})
    source={'source_id':'source','path':str(trace),'side':'target'}
    rows=derive_observations(source,raw,[metric],'python')
    assert len(rows)==2 and len({row['observation_id'] for row in rows})==2
    assert [row['startup_phase'] for row in rows]==['response','first_frame']
    assert all(row['startup_type']=='cold' for row in rows)
    assert {row['scope']['startup_phase'] for row in rows}=={'response','first_frame'}


def test_startup_ledger_uses_measurement_median_not_record_count():
    rows=[]
    for index,(side,value) in enumerate((("target", 850), ("target", 900),
                                         ("baseline", 700), ("baseline", 720))):
        rows.append(validate_metric({"record_id": str(index), "metric_kind": "startup",
            "metric_definition_id": "launch", "definition_revision": "r1", "side": side,
            "measurement": {"value": value, "unit": "ms"}, "locations": []}))
    books=ledgers(rows,comparison_contract(rows))
    assert books["overall"]["target"] == 875
    assert books["overall"]["baseline"] == 710
    assert books["overall"]["delta"] == 165
    assert books["overall"]["statistic"] == "median"
    assert comparison_contract(rows)['method']=='raw_counts_only'


def test_unpaired_startup_samples_use_labeled_cohort_medians_not_fake_pairs():
    rows=[]
    for index,(side,running) in enumerate((('target',30),('target',50),('baseline',10),('baseline',20))):
        rows.append({'observation_id':str(index),'side':side,'metric_kind':'startup','metric_definition_id':'launch',
                     'scope':{'app':'x'},'start_ns':0,'end_ns':100+running,'result':{'states_ns':{'running':running},'functions':[]}})
    attach_comparisons(rows)
    targets=[row for row in rows if row['side']=='target']
    assert all(row['comparison']['status']=='cohort' for row in targets)
    assert all(row['comparison']['basis']=='median_unpaired_startup_samples' for row in targets)
    assert targets[0]['comparison']['state_delta_ns']['running']==25
    assert 'baseline_observation_id' not in targets[0]['comparison']


def test_state_first_planner_uses_positive_delta_and_stops_when_pair_has_no_growth():
    from perfsage.vnext.investigation import plan_evidence_query
    observation={'thread_id':10,'result':{'states_ns':{'running':10,'runnable':20,'sleep':30,'d':0}},
                 'comparison':{'status':'paired','state_delta_ns':{
                     'running':-5,'runnable':15,'sleep':2,'d':0}}}
    plan=plan_evidence_query(observation)
    assert plan['profile']=='all' and plan['trigger_state']=='runnable'
    assert plan['profiles']==['runnable','sleep']
    assert plan['fact_families']==['scheduler_priority','competing_threads','cpu_frequency','cpu_frequency_limits','cpu_idle','wakeup_sources','binder_endpoints']
    observation['comparison']['state_delta_ns']={'running':-1,'runnable':0,'sleep':-2,'d':0}
    assert plan_evidence_query(observation)['profile']=='none'


def _running_fact(frequency,maximum,leaf_running=8_000_000,parent_running=10_000_000):
    return {'result':{'states_ns':{'running':10_000_000,'runnable':0,'sleep':0,'d':0},
        'unknown_ns':0,'thread_identity':{'status':'single_incarnation'},
        'functions':[
            {'id':'parent','parent_id':None,'name':'Choreographer#doFrame','start_ns':0,'end_ns':10_000_000,
             'states_ns':{'running':parent_running},'complete':True,'scheduler_coverage_complete':True},
            {'id':'leaf','parent_id':'parent','name':'App#leafWork','start_ns':1_000_000,'end_ns':9_000_000,
             'states_ns':{'running':leaf_running},'complete':True,'scheduler_coverage_complete':True}],
        'resource_context':{'target_running_intervals':[{'cpu':0,'start_ns':0,'end_ns':10_000_000}],
            'cpu_frequency_intervals':[{'cpu':0,'start_ns':0,'end_ns':10_000_000,'frequency':frequency}],
            'max_observed_cpu_frequency':maximum,
            'cpu_frequency_limit_intervals':[{'cpu':0,'start_ns':0,'end_ns':10_000_000,
                                               'max_frequency':maximum}],
            'interrupt_totals_ns':{}}}}


@pytest.mark.parametrize('frequency,expected',[(599,'cpu_supply'),(600,'function_load'),(1000,'function_load')])
def test_sleep_blocker_supply_uses_strict_ratio_threshold(frequency,expected):
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'sleep-ratio','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'},'start_ns':0,'end_ns':200_000_000}
    facts={'result':{'states_ns':{'sleep':200_000_000},'unknown_ns':0,
        'sleep_investigation':{'top_blocker':{'thread_id':20,'thread_name':'worker',
            'contribution_ns':10_000_000,'result':_running_fact(frequency,1000)['result']}}}}
    hypothesis=analyze_observation(observation,facts,policy={
        'supply_threshold_ms':100,'sleep_supply_ratio_threshold':0.6})[0][0]
    nested=hypothesis['sleep_detail']['root_cause']
    assert nested['mechanism']==expected
    assert nested['supply_counterfactual']['judgment_basis']=='sleep_blocker_supply_ratio'


def test_full_supply_below_frame_threshold_is_not_insufficient():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'full','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    hypothesis=analyze_observation(observation,_running_fact(1000,1000),
        policy={'supply_threshold_ms':100})[0][0]
    assert hypothesis['mechanism']=='function_load'


def test_running_checks_cpu_supply_before_function_load():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'o','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    hypotheses,_,optimization=analyze_observation(
        observation,_running_fact(500,1000),policy={'supply_threshold_ms':8})
    assert hypotheses[0]['mechanism']=='cpu_supply'
    assert hypotheses[0]['status']=='supported'
    assert hypotheses[0]['function'] is None
    assert hypotheses[0]['supply_counterfactual']['supply_ratio']==0.5
    assert hypotheses[0]['supply_counterfactual']['impact_duration_ns']==5_000_000
    assert _hypothesis_title(hypotheses[0])=='供给不足'
    assert _hypothesis_detail(hypotheses[0])=='供给 50.0%，影响时长 5.00 ms'
    assert optimization is None


def test_supply_impact_is_original_frame_duration_minus_full_supply_duration():
    from perfsage.analysis.core import analyze_running_scope
    resources={
        'target_running_intervals':[{'cpu':0,'start_ns':0,'end_ns':20_000_000}],
        'cpu_frequency_intervals':[{'cpu':0,'start_ns':0,'end_ns':20_000_000,'frequency':500}],
        'max_observed_cpu_frequency':1000,
    }
    supply=analyze_running_scope(dict(start_ns=0,end_ns=100_000_000),
        dict(states_ns={'running':20_000_000},resource_context=resources),{},20_000_000,
        {'supply_threshold_ms':95}).supply
    assert supply['estimated_full_supply_duration_ns']==90_000_000
    assert supply['impact_duration_ns']==10_000_000
    assert supply['status']=='insufficient'


def test_analysis_thresholds_are_loaded_only_from_config(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    config=tmp_path/'thresholds.json'
    config.write_text(json.dumps({'thresholds':{
        'frame_duration_ms':20,'frame_interval_ms':25,'supply_threshold_ms':110,
        'low_priority_threshold':126,'low_priority_min_duration_ms':2,
        'low_priority_min_runnable_ratio':0.6,'function_load_min_duration_ms':3,
        'function_load_min_running_ratio':0.2}}),encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',config_path=config,workers=1)
    imported=json.loads((run/'import.json').read_text(encoding='utf-8'))
    assert imported['config']['thresholds']['supply_threshold_ms']==110
    assert imported['config']['jank_detection']['frame_duration_ms']==20
    assert imported['config']['analysis_policy']['low_priority_threshold']==126
    assert imported['config']['analysis_policy']['function_load_min_running_ratio']==0.2


def test_runnable_low_priority_reports_priority_duration_and_cpu_occupiers():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'o','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    facts={'result':{
        'states_ns':{'running':1_000_000,'runnable':10_000_000,'sleep':0,'d':0},
        'unknown_ns':0,'thread_identity':{'status':'single_incarnation'},
        'resource_context':{
            'priority_semantics':'linux_sched_lower_number_is_higher',
            'target_runnable_priority_durations':[
                {'scheduler_priority':130,'duration_ns':8_000_000},
                {'scheduler_priority':120,'duration_ns':2_000_000}],
            'runnable_running_threads':[
                {'thread_id':20,'thread_name':'RenderWorker','scheduler_priority':135,
                 'running_ns':6_000_000},
                {'thread_id':21,'thread_name':'Background','scheduler_priority':130,
                 'running_ns':2_000_000}]}}}
    hypotheses,_,_=analyze_observation(observation,facts,policy={'low_priority_threshold':125})
    hypothesis=hypotheses[0]
    assert hypothesis['mechanism']=='priority_insufficiency'
    assert hypothesis['status']=='supported'
    assert _hypothesis_title(hypothesis)=='优先级不足'
    assert _hypothesis_detail(hypothesis)==('优先级 130：8.00 ms；优先级 120：2.00 ms')
    assert hypothesis['priority_detail']['competitors'][0]['thread_name']=='RenderWorker'


def test_running_uses_leaf_running_not_longest_parent_wall_time():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'o','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    hypotheses,_,optimization=analyze_observation(
        observation,_running_fact(900,1000),policy={'supply_threshold_ms':8})
    assert hypotheses[0]['mechanism']=='function_load'
    assert hypotheses[0]['status']=='supported'
    assert hypotheses[0]['function']=='App#leafWork'
    assert 'Running' in hypotheses[0]['reason']
    assert hypotheses[0]['other_function_details']==[
        {'name':'Choreographer#doFrame','calls':1,'exclusive_running_ns':2_000_000}]
    assert _other_running_functions(hypotheses[0])==[
        {'function_name':'App#leafWork','running_time':8.0,'cnt':1},
        {'function_name':'Choreographer#doFrame','running_time':2.0,'cnt':1}]
    assert optimization['object']['function']=='App#leafWork'


def test_running_rejects_leaf_that_explains_too_little():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'o','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    hypotheses,_,optimization=analyze_observation(
        observation,_running_fact(900,1000,leaf_running=500_000,parent_running=500_000),
        policy={'supply_threshold_ms':8})
    assert hypotheses[0]['mechanism']=='unknown'
    assert hypotheses[0]['status']=='insufficient'
    assert hypotheses[0]['function'] is None
    clue=hypotheses[0]['running_clue']
    assert clue['observed_running_ns']==10_000_000
    assert clue['covered_running_ns']==500_000
    assert clue['unexplained_running_ns']==9_500_000
    assert clue['coverage_ratio']==pytest.approx(.05)
    assert clue['status']=='candidate' and clue['causal_claim'] is False
    assert optimization is None


def test_running_without_user_supply_threshold_enters_leaf_load_analysis():
    from perfsage.vnext.investigation import analyze_observation
    facts=_running_fact(900,1000)
    context=facts['result']['resource_context']
    context['target_running_intervals'][0]['cpu']=7
    context['cpu_frequency_intervals'][0]['cpu']=7
    observation={'observation_id':'o','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    hypotheses,_,_=analyze_observation(observation,facts)
    assert hypotheses[0]['mechanism']=='function_load'
    assert hypotheses[0]['function']=='App#leafWork'


def test_running_keeps_parent_exclusive_work_after_removing_child_coverage():
    from perfsage.vnext.investigation import analyze_observation
    facts=_running_fact(900,1000,leaf_running=2_000_000,parent_running=10_000_000)
    facts['result']['functions'][1]['end_ns']=3_000_000
    observation={'observation_id':'o','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    hypotheses,_,_=analyze_observation(
        observation,facts,policy={'supply_threshold_ms':8})
    assert hypotheses[0]['mechanism']=='function_load'
    assert hypotheses[0]['function']=='Choreographer#doFrame'
    assert 'Running 8.00 ms' in hypotheses[0]['reason']


def test_function_load_report_uses_short_root_cause_and_numeric_detail():
    hypothesis={'status':'supported','mechanism':'function_load','function':'measure','reason':'旧的长句不应作为标题',
        'function_detail':{'name':'measure','calls':2,'exclusive_running_ns':18_045_000,
                           'inclusive_running_ns':27_033_000}}
    assert _hypothesis_title(hypothesis)=='measure高负载'
    assert _hypothesis_detail(hypothesis)==(
        'measure：Running 18.05 ms，调用 2 次，影响时长 18.05 ms')


def test_d_state_uses_longest_caller_without_reading_io_files():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'d','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    facts={'result':{'states_ns':{'d':12_000_000,'io':0},'unknown_ns':0,
        'thread_identity':{'status':'single_incarnation'},
        'kernel_wait_context':{'blocked_reasons':[
            {'caller':'short_lock','io_wait':0,'resolved_wait_state':'d',
             'wait_start_ns':0,'wait_end_ns':3_000_000},
            {'caller':'mutex_lock+0x20/0x80','io_wait':0,'resolved_wait_state':'d',
             'wait_start_ns':3_000_000,'wait_end_ns':12_000_000},
            {'caller':'must_not_be_used','io_wait':1,'resolved_wait_state':'io',
             'wait_start_ns':0,'wait_end_ns':20_000_000}],
            'io_requests':[{'conversion':{'status':'mapped','mapped':{'display_name':'wrong.db'}}}]}}}
    hypothesis=analyze_observation(observation,facts)[0][0]
    assert hypothesis['mechanism']=='lock_contention' and hypothesis['status']=='supported'
    assert _hypothesis_title(hypothesis)=='mutex_lock锁竞争'
    assert _hypothesis_detail(hypothesis)==(
        'mutex_lock：caller时长 9.00 ms，影响时长 9.00 ms')


def test_io_state_uses_filemap_event_count_and_allocates_io_interval_once():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'io','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    def request(file_name,left,right):
        return {'io_request_overlap_ns':right-left,
            'io_state_intervals':[{'start_ns':left,'end_ns':right}],
            'conversion':{'status':'mapped','mapped':{'display_name':file_name}}}
    facts={'result':{'states_ns':{'d':0,'io':10_000_000},'unknown_ns':0,
        'thread_identity':{'status':'single_incarnation'},
        'kernel_wait_context':{'blocked_reasons':[
            {'caller':'must_not_be_used','io_wait':0,'resolved_wait_state':'d',
             'wait_start_ns':0,'wait_end_ns':99_000_000}],
            'io_requests':[request('/data/cache.db',0,10_000_000),
                           request('/data/cache.db',0,10_000_000),
                           request('/data/once.db',0,10_000_000)]}}}
    hypothesis=analyze_observation(observation,facts)[0][0]
    assert hypothesis['mechanism']=='io_blocking' and hypothesis['status']=='supported'
    assert _hypothesis_title(hypothesis)=='线程10IO阻塞'
    assert _hypothesis_detail(hypothesis)==(
        'IO文件：/data/cache.db 2次，影响时长 6.67 ms')
    assert hypothesis['io_detail']['estimated'] is True
    assert hypothesis['io_detail']['estimation_method']=='io_interval_equal_share_by_filemap_event'
    assert hypothesis['io_detail']['other_files'][0]['file']=='/data/once.db'
    assert hypothesis['io_detail']['other_files'][0]['count']==1
    assert hypothesis['io_detail']['other_files'][0]['impact_duration_ns']==3_333_334


def test_io_state_weights_shared_interval_by_folio_page_count_without_double_counting():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'io-weight','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    def request(file_name,page_count):
        return {'page_count':page_count,'io_state_intervals':[{'start_ns':0,'end_ns':12_000_000}],
            'conversion':{'status':'mapped','mapped':{'display_name':file_name}}}
    facts={'result':{'states_ns':{'d':0,'io':12_000_000},'unknown_ns':0,
        'thread_identity':{'status':'single_incarnation'},
        'kernel_wait_context':{'blocked_reasons':[],'io_requests':[
            request('/data/large.db',2),request('/data/small.db',1)]}}}
    hypotheses=analyze_observation(observation,facts)[0]
    details={row['io_detail']['file']:row['io_detail'] for row in hypotheses
             if row.get('io_detail')}
    # The selected TOP file receives 2/3 of the single 12 ms IO interval.
    detail=details['/data/large.db']
    assert detail['impact_duration_ns']==8_000_000
    assert detail['estimation_method']=='io_interval_weighted_by_folio_pages'


def test_io_state_uses_raw_dev_ino_when_converter_is_unavailable():
    from perfsage.vnext.investigation import analyze_observation
    observation={'observation_id':'raw-io','thread_id':10,'evidence_refs':[],
                 'comparison':{'status':'single_dataset'}}
    facts={'result':{'states_ns':{'d':0,'io':8_000_000},'unknown_ns':0,
        'thread_identity':{'status':'single_incarnation'},
        'kernel_wait_context':{'blocked_reasons':[],'io_requests':[
            {'dev':'260:132','ino':int('259ff',16),
             'io_state_intervals':[{'start_ns':0,'end_ns':8_000_000}]}]}}}
    hypothesis=analyze_observation(observation,facts)[0][0]
    assert hypothesis['mechanism']=='io_blocking' and hypothesis['status']=='supported'
    assert hypothesis['io_detail']['file']=='dev 260:132 ino 0x259ff'
    assert hypothesis['io_detail']['file_identity_kind']=='raw_dev_ino'
    assert _hypothesis_detail(hypothesis)==(
        'IO文件：dev 260:132 ino 0x259ff 1次，影响时长 8.00 ms')


def test_frame_report_id_uses_trace_vsync():
    finding={'observation_id':'observation-internal-id',
             'top_function':'Choreographer#doFrame 641508',
             'scope':{'do_frame_vsync_id':641508}}
    assert _frame_vsync(finding)==641508
    assert _frame_vsync({'scope':{},'vsync_id':'42'})=='42'
    assert _frame_vsync({'scope':{}}) is None


def test_unresolved_internal_reason_never_becomes_report_conclusion():
    hypothesis={'mechanism':'synchronous_wait','status':'insufficient',
                'reason':'主线程函数被worker阻塞，但阻塞线程现有事实仍无法进入确定性根因分支'}
    assert _hypothesis_title(hypothesis)=='原因待确认'
    assert _hypothesis_detail(hypothesis)==''


def test_startup_selector_does_not_report_target_samples_faster_than_baseline():
    def row(identity,side,value):
        return {'observation_id':identity,'side':side,'metric_id':identity,'metric_kind':'startup',
                'metric_definition_id':'launch','scope':{'app':'x'},'start_ns':0,'end_ns':100,
                'measurement':{'value':value,'unit':'ms'},'count':1,
                'result':{'states_ns':{'running':100},'functions':[]}}
    rows=[row('t','target',600),row('b','baseline',700)]
    attach_comparisons(rows);select(rows)
    assert rows[0]['comparison']['metric_delta']==-100
    assert rows[0]['selection']['selected'] is False


def test_history_is_explicitly_selected_not_implicitly_all_prior_runs(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite')
    old={'id':'g','mechanism':'m','function':'f','status':'supported','affected_metric_count':2}
    catalog.save_groups('old',[old])
    unrelated={'id':'g','mechanism':'m','function':'f','status':'supported','affected_metric_count':1}
    catalog.annotate_history('new',[unrelated])
    assert unrelated['history']['status']=='not_requested'
    selected=dict(unrelated,id='g')
    catalog.annotate_history('new',[selected],['old'])
    # A display name and function do not prove a durable historical identity.
    assert selected['history']['status']=='insufficient'
    assert selected['history']['selected_runs']==['old']
    assert selected['history']['previous_runs']==[]
    assert selected['history']['candidates'][0]['status']=='insufficient'
    identity=dict(platform='aosp',application='app',metric_definition={'id':'jank','revision':'1'},
                  object='f',rule_version='rule/1')
    proven=dict(old,id='proven',history_identity=identity)
    catalog.save_groups('proven-old',[proven])
    current=dict(proven)
    catalog.annotate_history('new',[current],['proven-old'])
    assert current['history']['status']=='known'
    assert current['history']['previous_runs']==['proven-old']


def test_constraint_revision_is_immutable_and_reuses_fact_stages(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    metrics=tmp_path/'metrics.json';metrics.write_text(json.dumps({'records':[
        {'record_id':'target','metric_kind':'jank','metric_definition_id':'jank','definition_revision':'1',
         'side':'target','count':1,'locations':[{'trace_id':trace.name,'thread_id':10,
         'unit':'us','start':1000001,'end':1000095}]}
    ]}),encoding='utf-8')
    parent= create_run([trace],tmp_path/'workspace',metrics=metrics,workers=1)
    original=analyze_run(parent,workers=1);original_bytes=(parent/'analysis.json').read_bytes()
    revised=revise_run(parent,{'exclude_mechanisms':['unknown']},workers=1)
    result=analyze_run(revised,workers=1)
    assert (parent/'analysis.json').read_bytes()==original_bytes
    revised_manifest=json.loads((revised/'import.json').read_text(encoding='utf-8'))
    assert revised_manifest['parent_run_id']==original['run_id']
    assert revised_manifest['revision_kind']=='constraint_revision'
    assert result['constraint_revision']['values']=={'exclude_mechanisms':['unknown']}
    target=next(row for row in result['findings'] if row['side']=='target')
    assert target['hypotheses'][0]['status']=='insufficient'
    assert any(row['action']=='apply_mechanism_constraint' and row['outcome']=='stop'
               for row in result['decisions'])
    constraint_node=next(row for row in result['task_graph']['nodes'] if row['kind']=='constraint_revision')
    assert constraint_node['values']=={'exclude_mechanisms':['unknown']}
    status=run_status(revised)
    assert status['lineage']['parent_run_id']==original['run_id']
    assert status['lineage']['revision_kind']=='constraint_revision'
    # Completed runs may release parser/fact caches. A constraint revision
    # must execute its own native decision unit instead of reusing old verdicts;
    # the retired Python parse/shallow/deep stage topology is not its contract.
    assert result['run_id']!=original['run_id']
    assert result['analysis_fingerprint']!=original['analysis_fingerprint']
    assert result['constraint_revision']['id']!=original['constraint_revision']['id']
    units=[row for row in result['stage_metrics'] if row['stage']=='native_unit']
    assert units and all(not row['cache_hit'] for row in units)
    assert all(row['cache_reason']=='computed_after_missing_checkpoint' for row in units)


def test_compare_accepts_run_directories_and_reports_group_changes(tmp_path):
    def payload(status,impact):
        return {'status':'succeeded','coverage':{},'findings':[],
                'ledgers':{'overall':{}},'groups':[{'id':'g','status':status,'affected_metric_count':impact}]}
    left=tmp_path/'left';right=tmp_path/'right';left.mkdir();right.mkdir()
    (left/'analysis.json').write_text(json.dumps(payload('candidate',1)),encoding='utf-8')
    (right/'analysis.json').write_text(json.dumps(payload('supported',2)),encoding='utf-8')
    result=compare_results(left,right)
    assert result['group_changes']==[{'group_id':'g','left_status':'candidate','right_status':'supported',
                                      'left_impact':1,'right_impact':2}]


def test_worker_limit_rejects_zero_instead_of_silently_using_default(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    with pytest.raises(ValueError,match='workers must be between'):
        create_run([trace],tmp_path/'workspace',workers=0)


def test_analysis_failure_is_durable_and_not_reported_as_running(tmp_path):
    trace=tmp_path/'target.trace';write_trace(trace,1,'running','target')
    run=create_run([trace],tmp_path/'workspace',workers=1)
    with pytest.raises(ValueError,match='workers must be between'):
        analyze_run(run,workers=0)
    status=run_status(run)
    failed=[row for row in status['stages'] if row['stage']=='analyze']
    assert failed[-1]['status']=='failed' and 'ValueError' in failed[-1]['error']


def test_paired_observations_compare_resource_facts_not_only_frame_duration():
    def row(side,frequency,competitor,io_end):
        return {'observation_id':side,'side':side,'metric_kind':'jank','metric_definition_id':'jank',
            'sample_id':'same','scope':{'operation':'scroll'},'start_ns':0,'end_ns':20_000_000,
            'result':{'states_ns':{'runnable':5_000_000},'functions':[],
                'resource_context':{'cpu_frequency_points':[{'frequency':frequency}],
                    'top_running_threads':[{'thread_name':'RenderWorker','thread_id':8,'running_ns':competitor}],
                    'interrupt_totals_ns':{}},
                'kernel_wait_context':{'io_requests':[{'start_ns':0,'end_ns':io_end}],
                    'blocked_reasons':[]},'binder_context':{'pairs':[]}}}
    rows=[row('target',1000,8_000_000,4_000_000),row('baseline',1500,2_000_000,1_000_000)]
    attach_comparisons(rows)
    delta=rows[0]['comparison']['resource_delta']
    assert delta['median_cpu_frequency_delta']==-500
    assert delta['competing_running_delta_ns']['RenderWorker']==6_000_000
    assert delta['io_duration_delta_ns']==3_000_000


def test_workspace_history_marks_repeated_group(tmp_path):
    target=tmp_path/'target.trace';baseline=tmp_path/'baseline.trace'
    write_trace(target,1,'running','target');write_trace(baseline,1,'running','baseline')
    metrics=_metric(tmp_path/'metrics.json');workspace=tmp_path/'workspace'
    first=analyze_run(create_run([target],workspace,baseline=[baseline],metrics=metrics,workers=1),workers=1)
    second=analyze_run(create_run([target],workspace,baseline=[baseline],metrics=metrics,workers=1,
                                  history_runs=[first['run_id']]),workers=1)
    assert first['groups'] and first['groups'][0]['history']['status']=='not_requested'
    # This fixture has no platform/application identity. Repeating its names
    # cannot turn an incomplete native history review into a known problem.
    assert second['groups'][0]['history']['status']=='insufficient'
    assert second['groups'][0]['history']['selected_runs']==[first['run_id']]
    assert second['groups'][0]['history']['previous_runs']==[]
    assert second['history_reviews']['reviews']
    assert all(row['status']=='insufficient' for row in second['history_reviews']['reviews'])
