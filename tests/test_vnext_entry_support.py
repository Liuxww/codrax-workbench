import json
from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest
from perfsage.vnext import cli
from perfsage.vnext.entry_support import completion_summary,latest_run,preflight


def test_direct_workbook_routes_to_window_analyzer(tmp_path,monkeypatch,capsys):
    builder=runpy.run_path(str(Path(__file__).with_name('test_vnext_unified_run.py')))['workbook']
    path=tmp_path/'window.xlsx';builder(path,'startup')
    (tmp_path/'result.json').write_text('{"windows":[],"startups":[]}',encoding='utf-8')
    calls=[]
    def execute(*a,**kw):calls.append((a,kw));return tmp_path/'report.html'
    monkeypatch.setattr('perfsage.vnext.window_analysis.run_window_workbook',execute)
    assert cli.main(['run',str(path)])==0
    assert calls[0][0][0]==str(path) and calls[0][1]['kind']=='startup'
    captured=capsys.readouterr()
    assert '生效配置' in captured.err and '运行前检查' in captured.err
    assert json.loads(captured.out)['summary']['unit']=='startup_windows'


def test_invalid_input_stops_before_run_creation(tmp_path,monkeypatch):
    def fail(*a,**kw):pytest.fail('must not create a run before preflight passes')
    monkeypatch.setattr(cli,'create_run',fail)
    with pytest.raises(SystemExit) as exc:cli.main(['run',str(tmp_path/'missing')])
    assert exc.value.code==2


def test_external_mode_warns_without_changing_mode(tmp_path):
    (tmp_path/'data.trace').write_text('nonempty',encoding='utf-8')
    args=SimpleNamespace(config=None,inputs=[str(tmp_path)],baseline=[],metrics=None,provider=None,
        provider_module=None,tool_dir=tmp_path/'tools',jank_mode='external',backend=None,workers=None)
    checks=preflight(args)
    assert checks['trace_files']==1 and any('external' in message for message in checks['messages'])
    assert args.jank_mode=='external'


def test_summary_keeps_unknown_primary_and_explains_empty_detection():
    data={'sources':[{'status':'observed','jank_detection':{'reason':'no_external_jank_records'}}]}
    summary=completion_summary(data)
    assert summary['anomalies']==0 and summary['note']
    assert summary['reasons']=={'no_external_jank_records':1}
    data.update(metrics=[{'metric_kind':'jank','side':'target','count':1}],findings=[{
        'metric_kind':'jank','side':'target','hypotheses':[{'status':'insufficient','mechanism':'unknown'},
            {'status':'supported','mechanism':'json_parse','supplementary':True}]}])
    assert completion_summary(data)['explained']==0


def full_run(root,name,created):
    path=root/name;path.mkdir()
    (path/'import.json').write_text(json.dumps({'schema':'perfsage-vnext-import/1','created':created}),encoding='utf-8')
    return path


def test_latest_uses_creation_time_and_resume_excludes_windows(tmp_path):
    older=full_run(tmp_path,'z-name',1);newer=full_run(tmp_path,'a-name',2)
    (tmp_path/'junk').mkdir();(tmp_path/'junk/import.json').write_text('invalid',encoding='utf-8')
    assert latest_run(tmp_path)==newer
    (tmp_path/'result.json').write_text('{"windows":[]}',encoding='utf-8')
    assert latest_run(tmp_path)==tmp_path
    assert latest_run(tmp_path,resumable=True)==newer


def test_latest_status_and_resume_dispatch_correct_run(tmp_path,monkeypatch,capsys):
    path=full_run(tmp_path,'latest-run',2)
    monkeypatch.setattr(cli,'run_status',lambda p:{'run_dir':p})
    assert cli.main(['status','--latest','--workspace',str(tmp_path)])==0
    assert json.loads(capsys.readouterr().out)['run_dir']==str(path)
    calls=[]
    def resume(p,**kw):calls.append((p,kw));return {'status':'succeeded'}
    monkeypatch.setattr(cli,'analyze_run',resume)
    assert cli.main(['resume','--latest','--workspace',str(tmp_path)])==0
    assert calls[0][0]==str(path) and calls[0][1]['resume'] is True
    with pytest.raises(SystemExit):cli.main(['status',str(path),'--latest'])
    with pytest.raises(ValueError):latest_run(tmp_path/'empty')
