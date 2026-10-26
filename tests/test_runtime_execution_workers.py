"""Deployment grants control execution without rewriting frozen configuration."""
import json

import pytest

from perfsage.vnext import tasks
from perfsage.vnext import window_tasks


@pytest.mark.parametrize('kind',['trace','fence-gap','startup-rows','startup-whole'])
@pytest.mark.parametrize('report_name',['report.html','codrax-report.html'])
def test_all_task_families_use_execution_grant_and_keep_snapshot(tmp_path,monkeypatch,kind,report_name):
    trace=tmp_path/'sample.ftrace';trace.write_text('# synthetic',encoding='utf8')
    from perfsage.vnext.configuration import load_configuration
    workspace=tmp_path/'engine';config=load_configuration();config['workers']=12
    for name in ('codrax','llm','window_llm'):config[name]=dict(config.get(name) or {},enabled=False)
    rows=[dict(trace=str(trace),application_name='com.demo.app',start_ms=1,end_ms=2)]
    seen=[]
    def write(run):
        run.mkdir(parents=True,exist_ok=True)
        for name in ('analysis.json','result.json'):(run/name).write_text('{"status":"completed"}',encoding='utf8')
        (run/report_name).write_text('report',encoding='utf8')
    if kind=='trace':
        from perfsage.vnext import engine
        def create(inputs,root,**options):
            seen.append(('create',options));run=root/options['run_id'];write(run)
            (run/'import.json').write_text(json.dumps(dict(config=options['analysis_config'])),encoding='utf8')
        def analyze(run,**options):seen.append(('analyze',options));return dict(status='completed')
        monkeypatch.setattr(engine,'create_run',create);monkeypatch.setattr(engine,'analyze_run',analyze)
        frozen=tasks.submit_trace_task(workspace,'request',[str(trace)],configuration=config)
    elif kind=='startup-whole':
        from perfsage.vnext import mode_execution as startup
        def execute(inputs,run,**options):seen.append(('startup',options));write(run);return dict(status='completed')
        monkeypatch.setattr(startup,'run_startup_inputs',execute)
        frozen=tasks.submit_startup_task(workspace,'request',[str(trace)],configuration=config)
    else:
        from perfsage.vnext import mode_execution as entry
        def execute(rows,run,**options):seen.append(('windows',options));write(run);return dict(status='completed')
        monkeypatch.setattr(entry,'run_rows',execute)
        frozen=tasks.submit_window_task(workspace,'request',rows,kind='fence-gap' if kind=='fence-gap' else 'startup',configuration=config)
    result=tasks.execute_task(workspace,frozen['run_id'],execution_workers=2,defer_retention=True)
    assert result['status']=='completed'
    from pathlib import Path
    assert Path(result['artifacts']['report.html']).name==report_name
    public=tasks.task_status(workspace,frozen['run_id'],artifact_base_url='https://example.test/reports')
    assert public['artifacts']['report.html'].endswith('/'+report_name)
    if kind=='trace':
        assert seen[0][1]['runtime_workers']==2 and seen[1][1]['workers']==2
        assert seen[0][1]['analysis_config']==config
    else:
        assert seen[0][1]['configuration']==config
        assert seen[0][1]['workers']==2
    with window_tasks._catalog(workspace).db(write=False) as db:
        payload=json.loads(db.execute('SELECT payload FROM window_task WHERE run_id=?',(frozen['run_id'],)).fetchone()[0])
    assert payload['configuration']==config


@pytest.mark.parametrize('workers',[True,0,-1,65,2.5])
def test_invalid_execution_grant_rejected_before_task_io(tmp_path,workers):
    with pytest.raises(ValueError,match='execution_workers'):
        tasks.execute_task(tmp_path/'absent','missing',execution_workers=workers)
    assert not (tmp_path/'absent').exists()
