import json
import gzip
import zipfile
import sys
import pytest
import pandas as pd
from pathlib import Path

from perfsage.vnext.engine import create_run, revise_run, analyze_run, continue_investigation, render_run, run_status, compare_results, probe_inputs, request_cancel, AnalysisCancelled, _parse_version, fact_capabilities
from perfsage import trace_adapters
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






















def test_function_load_report_uses_short_root_cause_and_numeric_detail():
    hypothesis={'status':'supported','mechanism':'function_load','function':'measure','reason':'旧的长句不应作为标题',
        'function_detail':{'name':'measure','calls':2,'exclusive_running_ns':18_045_000,
                           'inclusive_running_ns':27_033_000}}
    assert _hypothesis_title(hypothesis)=='measure高负载'
    assert _hypothesis_detail(hypothesis)==(
        'measure：Running 18.05 ms，调用 2 次，影响时长 18.05 ms')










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








