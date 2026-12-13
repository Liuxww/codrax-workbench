"""Real complete-unit ABI checks for admitted and failed source inputs."""
from pathlib import Path
from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.native_execution import _request


TRACE='''com.demo.app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.001000000: tracing_mark_write: B|10|Choreographer#doFrame 42
com.demo.app-10 ( 10) [000] .... 1.002000000: tracing_mark_write: B|10|ShaderCompile
com.demo.app-10 ( 10) [000] .... 1.101000000: tracing_mark_write: E
com.demo.app-10 ( 10) [000] .... 1.121000000: tracing_mark_write: E
com.demo.app-10 ( 10) [000] .... 1.122000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
idle-0 ( 0) [000] .... 1.200000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=11 next_prio=120
'''


def execute(tmp_path,text=TRACE,metrics=None,configure=None,**options):
    trace=tmp_path/'actual.ftrace';trace.write_text(text,encoding='utf-8')
    config=load_configuration();config['jank_detection']['mode']='external' if metrics else 'frame_duration'
    config['trace_streamer']={'enabled':False};config['llm']={'enabled':False};config['codrax']={'enabled':False}
    if configure:configure(config)
    source=dict(source_id='s',path=str(trace),format='text_ftrace',sha256='frozen',side='target',status='observed')
    manifest=dict(run_id='test',config=config,sources=[source],metrics=metrics or [],local_scopes=[])
    request=_request(manifest,'unit','fp',native_unit.implementation_identity())
    request.update(options)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'native-facts'))]
    return native_unit.execute(request)


def test_run_budget_is_not_replaced_by_the_direct_parser_default(tmp_path):
    def configure(config):
        config['max_events']=1
        config['budgets']['max_events_per_trace']=100
    assert execute(tmp_path,configure=configure)['analysis']['status']=='succeeded'
    def exhausted(config):config['budgets']['max_events_per_trace']=1
    failed=execute(tmp_path,configure=exhausted)['analysis']
    assert failed['status']=='failed'
    assert 'budget' in failed['sources'][0]['error']


def test_trace_findings_preserve_original_work_evidence(tmp_path):
    outcome = execute(tmp_path)
    analysis = outcome['analysis']
    finding = analysis['findings'][0]
    assert finding['primary_conclusion']['function'] == 'ShaderCompile'
    assert finding['functions']
    records = analysis['analysis_depth_summary']['scope_records']
    assert records and finding['decision_ids']
    assert any(row['diagnosis_refs'] == finding['decision_ids'][:32] for row in records)
    payload = outcome['receipt']['payload']
    for key in ('analysis_depth_summary', 'work_evidence_summary'):
        assert analysis[key] == payload[key]


def test_function_columns_and_unselected_state_do_not_change_primary_groups(tmp_path):
    text='''com.demo.app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42
com.demo.app-10 ( 10) [000] .... 1.002000000: print: B|10|measure
com.demo.app-10 ( 10) [000] .... 1.030000000: print: B|10|child
com.demo.app-10 ( 10) [000] .... 1.040000000: print: E
com.demo.app-10 ( 10) [000] .... 1.101000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=D ==> next_pid=20 next_prio=120
worker-20 ( 20) [000] .... 1.101100000: sched_blocked_reason: pid=10 io_wait=1 caller=io_schedule
worker-20 ( 20) [000] .... 1.111000000: sched_wakeup: pid=10 prio=120 success=1 target_cpu=000
worker-20 ( 20) [000] .... 1.111000000: sched_switch: prev_pid=20 prev_prio=120 prev_state=S ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.120000000: print: E
com.demo.app-10 ( 10) [000] .... 1.121000000: print: E
com.demo.app-10 ( 10) [000] .... 1.122000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
'''
    result=execute(tmp_path,text)['analysis']
    primary=result['findings'][0]['primary_conclusion']
    assert primary['mechanism']=='function_load'
    assert primary['function']=='measure'
    assert primary['function_detail']['exclusive_running_ns']==98000000
    assert primary['function_detail']['inclusive_running_ns']==108000000
    assert primary['function_detail']['exclusive_wall_ns']==108000000
    assert primary['function_detail']['inclusive_wall_ns']==118000000
    functions={row['name']:row for row in result['findings'][0]['functions']}
    assert functions['measure']['running_ns']==108000000
    assert functions['measure']['wall_ns']==118000000
    assert functions['measure']['inclusive_running_ns']==108000000
    assert functions['measure']['inclusive_wall_ns']==118000000
    assert functions['measure']['exclusive_running_ns']==98000000
    assert functions['measure']['exclusive_wall_ns']==108000000
    assert functions['measure']['measurement_complete'] is True
    assert functions['measure']['eligible_calls']==1
    assert {g['mechanism'] for g in result['groups']}=={'function_load'}
    assert result['groups'][0]['name']=='measure高负载'
    owners=result['impact_attribution']['primary_assignment']
    assert isinstance(owners,dict) and owners
    assert set(owners)<=set(row['observation_id'] for row in result['findings'])
    assert set(owners.values())<=set(row['hypothesis_id'] for row in result['impact_attribution']['problems'])


def test_external_metric_resolves_location_filename_on_the_source_side(tmp_path):
    metric=dict(source_id='external',metric_id='external-metric',record_id='external-record',side='target',metric_kind='jank',
        metric_definition_id='external',definition_revision='1',count=1,scope={},
        locations=[dict(trace_id='actual.ftrace',unit='ns',start=1001000000,end=1121000000,thread_id=10)])
    result=execute(tmp_path,metrics=[metric])['analysis']
    assert any(row.get('metric_id')=='external-metric' for row in result['findings'])
    assert not any(row['status']=='source_identity_missing_or_ambiguous' for row in result['metric_associations'])


def test_real_sched_switch_separator_does_not_drop_entire_source(tmp_path):
    result=execute(tmp_path)
    assert result['analysis']['sources'][0]['status']=='observed'
    assert result['diagnostics']['scopes']>=1
    assert result['analysis']['findings']
    assert any(row['states_ns']['running']==120000000 for row in result['analysis']['findings'])
    assert result['continuation']['assets']


def test_source_parse_failure_cannot_be_an_observed_success(tmp_path):
    result=execute(tmp_path,'bad-10 [000] .... 1.000000: sched_wakeup: pid="unterminated\n')
    source=result['analysis']['sources'][0]
    assert source['status']=='failed' and source['error']
    assert result['analysis']['status']=='failed'
    diagnostic=result['diagnostics']['source_diagnostics'][0]
    assert diagnostic['source_id']=='s' and diagnostic['diagnostics']['status']=='failed'


def test_task_completion_is_not_explanation_coverage(tmp_path):
    result=execute(tmp_path,TRACE.replace('sched_switch:','unrecognized_event:'))
    assert result['analysis']['sources'][0]['status']=='observed'
    assert result['analysis']['status']=='succeeded'
    assert result['analysis']['findings'][0]['primary_conclusion']['status'] in ('unknown','insufficient')
    assert result['analysis']['coverage']['unexplained_target_frames']>=1
    assert result['analysis']['findings'][0]['functions']
    assert all(row['measurement_complete'] is False
               for row in result['analysis']['findings'][0]['functions'])


def test_native_finding_retains_metric_location_identity_and_root_order(tmp_path):
    outcome=execute(tmp_path)
    analysis=outcome['analysis']
    finding=analysis['findings'][0]
    metric=analysis['metrics'][0]
    assert finding['observation_id']==stable_id('observation',[
        metric['metric_id'],'s',0,finding['start_ns'],finding['end_ns'],finding['thread_id']])
    assert finding['source_id']=='s' and finding['side']=='target'
    assert finding['metric_id']==metric['metric_id']
    assert finding['result']['states_ns']==finding['states_ns']
    assert finding['result']['primary_conclusion']==finding['primary_conclusion']
    # Validation retains the absolute native verdict; the public hypothesis
    # adds workflow identity/audit fields after the same decision is computed.
    assert len(finding['validation_hypotheses']) == len(finding['hypotheses'])
    assert finding['validation_hypotheses'] == [
        {key: public[key] for key in absolute}
        for absolute, public in zip(finding['validation_hypotheses'], finding['hypotheses'])]
    assert all(public['decision_audit']['outcome'] == public['status']
               for public in finding['hypotheses'])
    assert finding['hypotheses'][0]==finding['primary_conclusion']
    assert finding['evidence_refs'][0]==str(tmp_path/'actual.ftrace')
