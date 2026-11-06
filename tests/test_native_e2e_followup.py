"""Regression witnesses from the complete-unit production E2E audit."""
import json
import hashlib
from pathlib import Path

from perfsage.vnext import local_tools, tasks
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.contracts import stable_id
from test_startup_agent_handoff import agent_config


def test_prepared_scopes_accept_current_ids_but_reject_foreign_ids(tmp_path):
    folder=tmp_path/'case_002';folder.mkdir()
    root=str(folder.resolve())
    sources=[dict(source_id='current',path=str(folder/'x.ftrace'),side='target',
                  data_directory=root,test_case_name='case',test_case_execution_id='002',
                  business_identity_required=True,status='observed')]
    scope=dict(source_id='current',side='target',data_directory=root,test_case_name='case',
               test_case_execution_id='002',operation_name='open',operation_index=1,
               start_us=1000,end_us=2000,time_domain='trace')
    prepared=dict(scopes=[scope,dict(scope,source_id='foreign')],coverage=[dict(side='target',data_directory=root)])
    result=local_tools.collect(tmp_path/'run',sources,'frame_duration',tmp_path/'no-tools',prepared=prepared)
    assert len(result['scopes'])==1
    assert result['scopes'][0]['source_id']=='current'
    assert not result['scopes'][0].get('_unresolved_source')


def test_automatic_startup_runs_native_and_recovers_without_reanalysis(tmp_path,monkeypatch,agent_config):
    from perfsage import native_unit
    config=load_configuration()
    for key in ('llm','codrax','trace_streamer','io_conversion','trace_conversion'):config[key]['enabled']=False
    config['codrax']=agent_config[0]['codrax']
    config['analysis_intensity']='high'
    trace=Path(__file__).parent/'fixtures/native_parallel/1/startup-aosp.ftrace'
    submitted=tasks.submit_startup_task(tmp_path,'startup',[str(trace.resolve())],configuration=config)
    first=tasks.execute_task(tmp_path,submitted['run_id'],execution_workers=1,defer_retention=True)
    assert first['status'] in ('completed','partial')
    def forbidden(*args,**kwargs):raise AssertionError('completed startup recomputed native work')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    restored=tasks.execute_task(tmp_path,submitted['run_id'],resume=True,execution_workers=1,defer_retention=True)
    assert restored['status']==first['status']
    result=json.loads(Path(first['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert result['execution_summary']['startup_count']==1
    # This verifies native bounds and report transport, not model root accuracy.
    assert result['schema_version']=='startup-agent-report/1'
    assert result['root_analysis_executed'] is False
    assert result['startups'][0]['preanalysis']
    report=Path(first['artifacts']['report.html']).read_text(encoding='utf8')
    assert 'AGENT_REPORT_ONLY' in report and 'sandbox="allow-scripts"' in report
    assert agent_config[1].read_text()=='1'



def test_two_target_two_baseline_groups_keep_all_execution_operations(tmp_path):
    config=load_configuration();config['jank_detection']['mode']='frame_duration'
    config['workers']=1
    for key in ('llm','codrax','trace_streamer','io_conversion','trace_conversion'):config[key]['enabled']=False
    targets=[];baselines=[];contexts={};scopes=[];coverage=[]
    trace_text='''com.demo.app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 1
com.demo.app-10 ( 10) [000] .... 1.002000000: print: B|10|measure
com.demo.app-10 ( 10) [000] .... 1.090000000: print: E
com.demo.app-10 ( 10) [000] .... 1.100000000: print: E
com.demo.app-10 ( 10) [000] .... 1.200000000: print: B|10|Choreographer#doFrame 2
com.demo.app-10 ( 10) [000] .... 1.210000000: print: E
com.demo.app-10 ( 10) [000] .... 1.300000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
'''
    for side in ('target','baseline'):
        for group in ('A','B'):
            for execution in ('001','002'):
                folder=tmp_path/'inputs'/(side+group)/('launch_'+execution);folder.mkdir(parents=True)
                path=folder/'same.ftrace';path.write_text(trace_text,encoding='utf-8')
                location=str(path.resolve());root=str(folder.resolve())
                identity=stable_id('source',[hashlib.sha256(path.read_bytes()).hexdigest(),side,location])
                contexts[location]=dict(data_directory=root,case_directory=root,business_identity_required=True,
                    test_case_name='launch',test_case_execution_id=execution)
                for ordinal,name,start,end in ((1,'open',1000000,1150000),(2,'scroll',1150000,1400000)):
                    scopes.append(dict(source_id=identity,side=side,data_directory=root,test_case_name='launch',
                        test_case_execution_id=execution,operation_name=name,operation_index=ordinal,
                        start_us=start,end_us=end,time_domain='trace'))
                coverage.append(dict(side=side,data_directory=root))
                (targets if side=='target' else baselines).append(location)
    task=tasks.submit_trace_task(tmp_path,'four groups',targets,baseline=baselines,configuration=config,
        acquisition_metadata=dict(source_contexts=contexts,prepared_local_tools=dict(scopes=scopes,coverage=coverage)))
    result=tasks.execute_task(tmp_path,task['run_id'],execution_workers=1,defer_retention=True)
    assert result['status']=='completed'
    analysis=json.loads(Path(result['artifacts']['analysis.json']).read_text(encoding='utf-8'))
    inventory=analysis['operation_frame_inventory']
    assert inventory['frame_count']==16
    assert inventory['assigned_frames']==16
    assert inventory['unassigned_frames']==0
    assert analysis['frame_inventory']['frame_count']==16
    assert analysis['frame_inventory']['measured_normal_frame_count']==8
    assert analysis['frame_inventory']['observed_anomaly_frame_count']==8
    rows=analysis['operation_frame_observations']['rows']
    assert {r['scope']['test_case_execution_id'] for r in rows}=={'001','002'}
    assert {r['scope']['operation_name'] for r in rows}=={'open','scroll'}
    assert len({r['source_id'] for r in rows})==8
    assert sum(problem['primary_frames'] for problem in analysis['impact_attribution']['problems'])==analysis['impact_attribution']['explained_union_frames']



def test_legacy_window_snapshot_binds_exact_source_without_recomputing_or_accepting_changed_input(tmp_path,monkeypatch,agent_config):
    import pytest
    from perfsage import native_unit
    from perfsage.vnext import mode_execution as native_execution
    config=load_configuration()
    for key in ('llm','codrax','trace_streamer','io_conversion','trace_conversion'):config[key]['enabled']=False
    config['codrax']=agent_config[0]['codrax']
    config['analysis_intensity']='high'
    trace=Path(__file__).parent/'fixtures/native_parallel/1/startup-aosp.ftrace'
    rows=[dict(trace=str(trace.resolve()),application_name='显示名称',start_ms=1900,end_ms=2600)]
    first=native_execution.run_rows(rows,tmp_path/'window',kind='startup',configuration=config,workers=1)
    assert first['startups'] and first['agent_reports'] and first['root_analysis_executed'] is False
    frozen_path=tmp_path/'window'/'native-mode-import.json'
    original=json.loads(frozen_path.read_text(encoding='utf8'))
    legacy=json.loads(json.dumps(original))
    for row in legacy['manifest']['window_rows']:row.pop('source_id')
    frozen_path.write_text(json.dumps(legacy),encoding='utf8')
    def forbidden(*args,**kwargs):raise AssertionError('valid completed native unit was recomputed')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    restored=native_execution.run_rows(rows,tmp_path/'window',kind='startup',configuration=config,workers=1)
    assert restored['startups']==first['startups']
    assert json.loads(frozen_path.read_text(encoding='utf8'))==original
    legacy['input_rows'][0]['end_ms']+=1
    frozen_path.write_text(json.dumps(legacy),encoding='utf8')
    with pytest.raises(native_unit.NativeUnitRejected,match='different frozen inputs'):
        native_execution.run_rows(rows,tmp_path/'window',kind='startup',configuration=config,workers=1)
