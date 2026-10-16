"""Deterministic deployment verification for the complete vNext workflow."""
import json
import re
from pathlib import Path
import sys
import zipfile

from perfsage.synthetic_trace import write_trace

from .doctor import diagnose
from .engine import (analyze_run, continue_investigation, create_run, revise_run, run_status,
                     request_cancel,AnalysisCancelled)


def _write_verification_trace(path,cycles,scenario,side):
    """Use millisecond-scale work, without changing the parser ground truth corpus."""
    write_trace(path,cycles,scenario,side)
    text=path.read_text(encoding='utf-8').replace('worker-10','com.verify.app-10')
    text=re.sub(r' (\d+)\.(\d{6}):',lambda match:' %.6f:' %
        (1+(int(match[1])*1000000+int(match[2])-1000000)/1000),text)
    path.write_text(text,encoding='utf-8')


def verify(workspace="outputs/vnext-verification", workers=2):
    """Run jank, startup, reporting, cache and revision smoke checks.

    The fixture is synthetic on purpose: this verifies that an installation is
    operational.  It does not claim compatibility with a vendor's real trace.
    """
    workspace = Path(workspace).resolve()
    inputs = workspace / "fixture"
    inputs.mkdir(parents=True, exist_ok=True)
    deployment = diagnose(workspace)
    target = inputs / "target.trace"
    baseline = inputs / "baseline.trace"
    _write_verification_trace(target, 1, "running", "target")
    _write_verification_trace(baseline, 1, "running", "baseline")
    verification_config=inputs/'verification-config.json'
    verification_config.write_text(json.dumps({'budgets':{'max_unlabelled_observations':1}}),encoding='utf-8')

    metrics = inputs / "metrics.json"
    metrics.write_text(json.dumps({"records": [
        {"record_id": "target-jank", "side": "target", "metric_kind": "jank",
         "metric_definition_id": "verification-jank", "definition_revision": "1",
         "sample_id": "sample-1", "count": 2,
         "scope": {"application": "com.verify.app", "test_case": "open-list", "operation": "scroll"},
         "locations": [{"trace_id": "target.trace", "thread_id": 10, "unit": "us",
                        "start": 1001000, "end": 1095000}]},
        {"record_id": "baseline-jank", "side": "baseline", "metric_kind": "jank",
         "metric_definition_id": "verification-jank", "definition_revision": "1",
         "sample_id": "sample-1", "count": 1,
         "scope": {"application": "com.verify.app", "test_case": "open-list", "operation": "scroll"},
         "locations": [{"trace_id": "baseline.trace", "thread_id": 10, "unit": "us",
                        "start": 1001000, "end": 1080000}]}
    ]}, ensure_ascii=False, indent=2), encoding="utf-8")
    run = create_run([target], workspace, baseline=[baseline], metrics=metrics,
                     config_path=verification_config,workers=workers)
    result = analyze_run(run, workers=workers)
    checks = {
        "deployment": deployment["ok"],
        "status": result["status"] == "succeeded",
        "paired": result["comparison_contract"]["method"] == "paired",
        "report": (run / "report.html").is_file(),
        "analysis": (run / "analysis.json").is_file(),
        "task_graph": bool(result["task_graph"]["nodes"]),
        "decisions": bool(result["decisions"]),
    }
    transition=result.get('ledgers',{}).get('transitions',{})
    mechanism_coverage=result.get('ledgers',{}).get('mechanism_coverage_on_worsened',{})
    checks['paired_transition_ledger']=(
        transition.get('status')=='observed'
        and len(transition.get('W',[]))==1
        and transition.get('positive_change')==1
        and not transition.get('unmatched'))
    checks['mechanism_union_ledger']=(
        bool(result.get('ledgers',{}).get('mechanisms'))
        and mechanism_coverage.get('status')=='observed'
        and mechanism_coverage.get('denominator')==1
        and mechanism_coverage.get('numerator')==1
        and mechanism_coverage.get('ratio')==1.0)
    checks['state_first_query_plan']=all(
        isinstance(row.get('selected_query_plan'),dict)
        and row['selected_query_plan'].get('fact_families')
        and row.get('stop_reason')
        for row in result['decisions']
        if row.get('action')=='select_state_branch')
    report_text = (run / "report.html").read_text(encoding="utf-8")
    visible_markup=re.sub(r'<(script|style)\b[^>]*>.*?</\1>', '', report_text,flags=re.DOTALL|re.IGNORECASE)
    checks['overview_omits_comparison_audit']=(
        'comparison-audit-panel' not in visible_markup
        and '比较口径' not in visible_markup)
    checks["adaptive_six_page"] = all(
        'data-page-target="%s"' % page in report_text
        for page in ("overview", "root-cause", "application", "test-case", "operation", "frame")
    )
    status_snapshot=run_status(run)
    checks['cache_reason_audit']=any(
        any(reason.startswith('computed_after_') for reason in row.get('reasons',{}))
        for row in status_snapshot.get('cache',{}).get('by_stage',{}).values())
    cancel_run=create_run([target],workspace,workers=1)
    request_cancel(cancel_run,'verification_requested')
    cancelled=False
    try:analyze_run(cancel_run,workers=1)
    except AnalysisCancelled:cancelled=True
    cancel_status=run_status(cancel_run)
    cancel_resumed=analyze_run(cancel_run,workers=1,resume=True)
    checks['cancellation_resume']=(
        cancelled
        and any(row.get('stage')=='analyze' and row.get('status')=='cancelled'
                for row in cancel_status.get('stages',[]))
        and cancel_resumed.get('status')=='succeeded'
        and not run_status(cancel_run).get('cancellation',{}).get('requested'))
    zip_target=inputs/'target-trace.zip'
    with zipfile.ZipFile(str(zip_target),'w',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('capture/target.trace',target.read_bytes())
    zip_run=create_run([zip_target],workspace,workers=workers)
    zip_result=analyze_run(zip_run,workers=workers)
    checks['zip_trace_adapter']=(
        zip_result.get('coverage',{}).get('analyzed')==1
        and zip_result.get('sources',[{}])[0].get('format')=='zip_text_ftrace'
        and zip_result.get('sources',[{}])[0].get('adapter_caveats')==[
            'evidence_line_numbers_reference_extracted_trace_payload'])
    binary_target=inputs/'target.pftrace';binary_target.write_bytes(b'\x00verification-binary-trace')
    fake_trace_converter=inputs/'fake-trace-converter.py'
    fake_trace_converter.write_text(
        'import argparse,pathlib\n'
        'p=argparse.ArgumentParser();p.add_argument("--input");p.add_argument("--output");a=p.parse_args()\n'
        'pathlib.Path(a.output).write_text('
        '"main-10 ( 10) [000] .... 1.000000: tracing_mark_write: B|10|ConvertedFrame\\n"+'
        '"main-10 ( 10) [000] .... 1.020000: tracing_mark_write: E|10\\n",encoding="utf-8")\n',
        encoding='utf-8')
    trace_conversion_config=inputs/'trace-conversion-config.json'
    trace_conversion_config.write_text(json.dumps({'trace_conversion':{
        'enabled':True,'semantic_version':'verification/1','timeout_seconds':30,
        'executable':sys.executable,'args':[str(fake_trace_converter),'--input','{input_path}',
                                            '--output','{output_path}'],
        'extensions':['.pftrace']}}),encoding='utf-8')
    conversion_run=create_run([binary_target],workspace,config_path=trace_conversion_config,workers=workers)
    conversion_result=analyze_run(conversion_run,workers=workers)
    conversion_source=conversion_result.get('sources',[{}])[0]
    checks['binary_trace_conversion']=(
        conversion_result.get('coverage',{}).get('analyzed')==1
        and conversion_source.get('format')=='external_binary'
        and conversion_source.get('conversion',{}).get('semantic_version')=='verification/1'
        and conversion_source.get('conversion',{}).get('adapter')=='trace-converter/1')
    reconciliation_path=run/'reconciliation.json'
    reconciliation_payload=json.loads(reconciliation_path.read_text(encoding='utf-8'))
    reconciliation_text=reconciliation_path.read_text(encoding='utf-8')
    checks['reconciliation_package']=(
        reconciliation_path.is_file()
        and
        reconciliation_payload['run_id']==result['run_id']
        and len(reconciliation_payload['sources'])==2
        and len(reconciliation_payload['external_inputs'])==2
        and all(row['association_status']=='matched' for row in reconciliation_payload['external_inputs'])
        and 'fact_intervals' in reconciliation_payload
        and 'unknown_ranges' in reconciliation_payload
        and reconciliation_payload.get('comparison_contract',{}).get('id')==
            result.get('comparison_contract',{}).get('id')
        and reconciliation_payload.get('ledgers',{}).get('mechanism_coverage_on_worsened')==
            mechanism_coverage
    )
    checks['reconciliation_task']=any(
        node.get('kind')=='export_reconciliation' and node.get('status')=='succeeded'
        for node in result['task_graph']['nodes'])
    checks['reconciliation_privacy']=(
        str(inputs.resolve()) not in reconciliation_text
        and str(inputs.resolve()).replace('\\','/') not in reconciliation_text
        and '[redacted-local-path]' not in reconciliation_text)

    startup_metrics = inputs / "startup-metrics.json"
    startup_metrics.write_text(json.dumps({"records": [
        {"record_id": "target-startup", "side": "target", "metric_kind": "startup",
         "metric_definition_id": "verification-startup", "definition_revision": "1",
         "measurement": {"value": 900, "unit": "ms"}, "scope": {"application": "com.verify.app"},
         "locations": [{"trace_id": "target.trace", "thread_id": 10, "unit": "us",
                        "start": 1001000, "end": 1095000, "phase": "first_frame"}]},
        {"record_id": "baseline-startup", "side": "baseline", "metric_kind": "startup",
         "metric_definition_id": "verification-startup", "definition_revision": "1",
         "measurement": {"value": 700, "unit": "ms"}, "scope": {"application": "com.verify.app"},
         "locations": [{"trace_id": "baseline.trace", "thread_id": 10, "unit": "us",
                        "start": 1001000, "end": 1080000, "phase": "first_frame"}]}
    ]}, ensure_ascii=False, indent=2), encoding="utf-8")
    startup_run = create_run([target], workspace, baseline=[baseline], metrics=startup_metrics,
                             workers=workers)
    startup_result = analyze_run(startup_run, workers=workers)
    startup_html = (startup_run / "report.html").read_text(encoding="utf-8")
    checks["startup_comparison"] = startup_result["ledgers"]["overall"]["delta"] == 200
    checks["startup_adaptive_pages"] = (
        "应用启动性能分析" in startup_html
        and 'data-page-target="application"' in startup_html
        and '<button class="tab" type="button" data-page-target="frame"' not in startup_html
    )

    # Exercise the deployed Codrax boundary as a real subprocess and a real
    # on-disk result artifact.  stdout is deliberately populated with a
    # conflicting JSON object: accepting it would violate the Codrax CLI
    # delivery contract and make a successful verify misleading.
    codrax_target=inputs/'codrax-target.trace'
    codrax_target.write_text(
        'mystery-10  (   10) [000] ...1 1.000000: tracing_mark_write: B|10|MysteryFrame\n'
        'mystery-10  (   10) [000] ...1 1.040000: tracing_mark_write: E|10\n',
        encoding='utf-8')
    fake_codrax=inputs/'fake-codrax.py'
    fake_codrax.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--root-causes-out");a,_=p.parse_known_args()\n'
        'print(json.dumps({"status":"explained","conclusions":[{"cause":"stdout-must-not-win"}]}))\n'
        'json.dump({"artifact_schema_version":1,"status":"available","trace_root_causes":'
        '{"schema_version":2,"root_causes":[{"rank":1,"category":"compute_supply_shortage",'
        '"impact_seconds":0.001,"impact_caliber":"effective_attribution",'
        '"causal_qualifier":"proven","summary":"verification conclusion",'
        '"description":"verified on-disk Codrax conclusion","evidence":["verified disk evidence"]},'
        '{"rank":2,"category":"phase_high_load","phase_name":"startup-phase","impact_seconds":0.002,'
        '"impact_caliber":"window_projection","causal_qualifier":"frame_unproven",'
        '"summary":"window-only observation","description":"window-only Codrax observation",'
        '"evidence":["window-only evidence"]}]}},'
        'open(a.root_causes_out,"w",encoding="utf-8"))\n',encoding='utf-8')
    codrax_metrics=inputs/'codrax-metrics.json'
    codrax_metrics.write_text(json.dumps({'records':[{
        'record_id':'codrax-target','metric_kind':'jank',
        'metric_definition_id':'verification-codrax','definition_revision':'1',
        'side':'target','count':1,'sample_id':'codrax-sample','locations':[{
            'trace_id':codrax_target.name,'thread_id':10,'unit':'us',
            'start':1000000,'end':1040000}]}]},ensure_ascii=False),encoding='utf-8')
    codrax_config=inputs/'codrax-config.json'
    codrax_config.write_text(json.dumps({'codrax':{
        'enabled':True,'semantic_version':'verification/1','timeout_seconds':30,
        'max_tasks_per_run':1,'executables':[{'id':'verification-codrax',
            'path':sys.executable,'args':[str(fake_codrax),'--root-causes-out','{output_json}']}]
    }}),encoding='utf-8')
    codrax_run=create_run([codrax_target],workspace,metrics=codrax_metrics,
        config_path=codrax_config,workers=workers)
    codrax_result=analyze_run(codrax_run,workers=workers)
    codrax_findings=[row for row in codrax_result.get('findings',[])
        if any(item.get('source')=='codrax' for item in row.get('hypotheses',[]))]
    codrax_reconciliation_text=(codrax_run/'reconciliation.json').read_text(encoding='utf-8')
    checks['codrax_disk_artifact']=(
        codrax_result.get('codrax',{}).get('succeeded')==1
        and len(codrax_findings)==1
        and codrax_findings[0]['hypotheses'][0].get('source')!='codrax'
        and codrax_findings[0]['primary_conclusion']==codrax_findings[0]['hypotheses'][0]
        and [row.get('reason') for row in codrax_findings[0]['model_candidates']]==[
            'verified on-disk Codrax conclusion','window-only Codrax observation']
        and all(row.get('status')=='candidate' and row.get('causal_claim') is False
                for row in codrax_findings[0]['model_candidates'])
        and codrax_findings[0]['model_candidates'][1].get('impact_caliber')=='window_projection'
        and codrax_result['codrax']['supported']==0
        # The accepted text differs from stdout; it proves the disk boundary.
        # Successful result-only retention subsequently removes the tool file.
        and not (codrax_run/'codrax').exists()
        and str(inputs.resolve()) not in codrax_reconciliation_text
        and str(inputs.resolve()).replace('\\','/') not in codrax_reconciliation_text)

    io_target=inputs/'io-target.trace'
    def trace_line(stamp,event,body,tid=10):
        return 'main-%d ( 100) [000] .... %s: %s: %s\n' % (tid,stamp,event,body)
    io_target.write_text(
        trace_line('0.999000','sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)+
        trace_line('1.000000','tracing_mark_write','B|10|IOFrame')+
        trace_line('1.001000','sched_switch','prev_pid=10 prev_state=D ==> next_pid=20')+
        trace_line('1.001100','sched_blocked_reason','pid=10 io_wait=1 caller=io_schedule_timeout',20)+
        trace_line('1.001200','mm_filemap_add_to_page_cache','dev 8:0 ino 42 page=abc pfn=1 ofs=0')+
        trace_line('1.002000','block_rq_issue','dev=8,0 sector=42 nr_sector=8')+
        trace_line('1.020000','block_rq_complete','dev=8,0 sector=42 nr_sector=8',30)+
        trace_line('1.021000','sched_wakeup','pid=10 success=1',20)+
        trace_line('1.022000','sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)+
        trace_line('1.030000','tracing_mark_write','E|10')+
        trace_line('1.031000','sched_switch','prev_pid=10 prev_state=R ==> next_pid=20'),encoding='utf-8')
    fake_io=inputs/'fake-io-converter.py'
    fake_io.write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\n'
        'q=json.load(open(a.request_json,encoding="utf-8"))\n'
        'json.dump({"schema":"perfsage-io-conversion-result/1","records":['
        '{"conversion_id":q["records"][0]["conversion_id"],"status":"mapped",'
        '"mapped":{"normalized_key":"verification/cache","display_name":"verification.db"}}]},'
        'open(a.result_json,"w",encoding="utf-8"))\n',encoding='utf-8')
    io_metrics=inputs/'io-metrics.json'
    io_metrics.write_text(json.dumps({'records':[{
        'record_id':'io-target','metric_kind':'jank','metric_definition_id':'verification-io',
        'definition_revision':'1','side':'target','count':1,'locations':[{
            'trace_id':io_target.name,'thread_id':10,'unit':'us','start':1000000,'end':1030000}]
    }]}),encoding='utf-8')
    io_config=inputs/'io-config.json'
    io_config.write_text(json.dumps({'io_conversion':{
        'enabled':True,'semantic_version':'verification/1','timeout_seconds':30,
        'executable':sys.executable,'args':[str(fake_io),'--request-json','{request_json}',
                                            '--result-json','{output_json}']}}),encoding='utf-8')
    io_run=create_run([io_target],workspace,metrics=io_metrics,config_path=io_config,workers=workers)
    io_result=analyze_run(io_run,workers=workers)
    checks['io_conversion_disk_artifact']=(
        io_result.get('io_conversion',{}).get('mapped')==1
        and any(row.get('conversion',{}).get('mapped',{}).get('display_name')=='verification.db'
                for finding in io_result.get('findings',[])
                for row in finding.get('kernel_wait_context',{}).get('io_requests',[]))
        and not (io_run/'io-conversion').exists())

    continuation_target=inputs/'continuation-target.trace'
    continuation_baseline=inputs/'continuation-baseline.trace'
    _write_verification_trace(continuation_target,1,'sleep','target')
    _write_verification_trace(continuation_baseline,1,'running','baseline')
    continuation_metrics=inputs/'continuation-metrics.json'
    continuation_metrics.write_text(json.dumps({'records':[
        {'record_id':'continuation-target','metric_kind':'jank',
         'metric_definition_id':'verification-continuation','definition_revision':'1',
         'side':'target','count':1,'sample_id':'continuation-sample','locations':[{
             'trace_id':continuation_target.name,'thread_id':10,'unit':'us',
             'start':1001000,'end':1095000}]},
        {'record_id':'continuation-baseline','metric_kind':'jank',
         'metric_definition_id':'verification-continuation','definition_revision':'1',
         'side':'baseline','count':0,'sample_id':'continuation-sample','locations':[{
             'trace_id':continuation_baseline.name,'thread_id':10,'unit':'us',
             'start':1001000,'end':1095000}]}
    ]},ensure_ascii=False),encoding='utf-8')
    continuation_config=inputs/'continuation-config.json'
    continuation_config.write_text(json.dumps({'budgets':{'max_investigation_nodes':1,'max_unlabelled_observations':1}}),encoding='utf-8')
    continuation_run=create_run([continuation_target],workspace,baseline=[continuation_baseline],
        metrics=continuation_metrics,config_path=continuation_config,workers=workers)
    continuation_first=analyze_run(continuation_run,workers=workers)
    resumable=next((row for row in continuation_first.get('findings',[])
        if row.get('result',{}).get('wakeup_source_graph',{}).get('frontier')),None)
    checks['continuation_protocol']=bool(
        resumable is not None
        and resumable.get('result',{}).get('continuation',{}).get('continuation_token')
        and resumable['result']['continuation'].get('partial_reasons'))
    continuation_second=(continue_investigation(continuation_run,additional_nodes=4)
                         if resumable is not None else {})
    continued=(next((row for row in continuation_second.get('findings',[])
        if row.get('observation_id')==resumable.get('observation_id')),None)
        if resumable is not None else None)
    checks['continuation_resume']=(
        continuation_second.get('analysis_generation')==2 and continued is not None
        and not continued.get('result',{}).get('wakeup_source_graph',{}).get('frontier')
        and continued.get('result',{}).get('continuation',{}).get('continuation_token') is None)

    revision_run = revise_run(run, {"exclude_mechanisms": ["function_load"]}, workers=workers)
    revision_result = analyze_run(revision_run, workers=workers)
    stage_rows = revision_result.get("stage_metrics", [])
    checks["constraint_revision"] = (
        revision_result["constraint_revision"]["values"] ==
        {"exclude_mechanisms": ["function_load"]}
        and revision_result['status']=='succeeded'
        and len(revision_result['sources'])==len(result['sources'])
        and any(row.get("cache_hit") is False and row.get('cache_reason') in (
                    'computed_after_missing_checkpoint','computed_after_incomplete_checkpoint')
                for row in stage_rows if row.get("stage") == "native_unit")
    )
    return {
        "ok": all(checks.values()), "checks": checks,
        "run_dir": str(run), "report": str(run / "report.html"),
        "reconciliation": str(reconciliation_path),
        "startup_run_dir": str(startup_run),
        "startup_report": str(startup_run / "report.html"),
        "zip_run_dir": str(zip_run),
        "zip_report": str(zip_run / "report.html"),
        "trace_conversion_run_dir": str(conversion_run),
        "trace_conversion_report": str(conversion_run / "report.html"),
        "codrax_run_dir": str(codrax_run),
        "codrax_report": str(codrax_run / "report.html"),
        "io_conversion_run_dir": str(io_run),
        "io_conversion_report": str(io_run / "report.html"),
        "continuation_run_dir": str(continuation_run),
        "continuation_report": str(continuation_run / "report.html"),
        "revision_run_dir": str(revision_run),
        "revision_report": str(revision_run / "report.html"),
    }
