import json
from pathlib import Path
import runpy
from zipfile import ZipFile
import pytest
from perfsage.vnext.cli import main
from perfsage.vnext.window_inputs import read_windows, read_window_kind


def workbook(path,kind=None):
    builder=runpy.run_path(str(Path(__file__).with_name('test_vnext_window_inputs.py')))['_workbook']
    builder(path,trace='sample.ftrace')
    (path.parent/'sample.ftrace').write_text('sample Trace',encoding='utf-8')
    if kind:
        with ZipFile(path) as archive:files={name:archive.read(name) for name in archive.namelist()}
        name='xl/worksheets/sheet1.xml';sheet=files[name].decode('utf-8')
        sheet=sheet.replace('</row>', '<c r="H1" t="inlineStr"><is><t>分析类型</t></is></c></row>',1)
        offset=sheet.index('<row r="2">')
        sheet=sheet[:offset]+sheet[offset:].replace('</row>','<c r="H2" t="inlineStr"><is><t>'+kind+'</t></is></c></row>',1)
        files[name]=sheet.encode('utf-8')
        with ZipFile(path,'w') as archive:
            for name,data in files.items():archive.writestr(name,data)


@pytest.mark.parametrize('kind',['fence-gap','startup'])
def test_commands_share_execution_and_summary(kind,tmp_path,monkeypatch,capsys):
    path=tmp_path/'windows.xlsx';workbook(path,kind);calls=[]
    (tmp_path/'result.json').write_text(json.dumps({'windows':[],'startups':[]}),encoding='utf-8')
    def execute(*args,**kwargs):calls.append((args,kwargs));return tmp_path/'report.html'
    monkeypatch.setattr('perfsage.vnext.window_analysis.run_window_workbook',execute)
    assert main(['run','--windows',str(path)])==0
    unified=json.loads(capsys.readouterr().out)
    assert main(['run-windows',str(path)])==0
    assert unified==json.loads(capsys.readouterr().out) and calls[0]==calls[1]


@pytest.mark.parametrize('overrides',[[],['--workers','3','--backend','python',
    '--download-workers','2','--frame-platform','aosp','--app-name','explicit-app']])
def test_both_commands_use_config_and_explicit_overrides(tmp_path,monkeypatch,overrides):
    path=tmp_path/'windows.xlsx';workbook(path)
    config=tmp_path/'config.json'
    config.write_text(json.dumps({'workers':5,'backend':'numpy','window_analysis':{
        'kind':'startup','download_workers':6,'frame_platform':'harmony','app_name':'configured-app'}}),encoding='utf-8')
    calls=[]
    (tmp_path/'result.json').write_text('{"windows":[],"startups":[]}',encoding='utf-8')
    def execute(*args,**kwargs):calls.append((args,kwargs));return tmp_path/'report.html'
    monkeypatch.setattr('perfsage.vnext.window_analysis.run_window_workbook',execute)
    for command in [['run','--windows',str(path)],['run-windows',str(path)]]:
        assert main(command+['--config',str(config)]+overrides)==0
    assert calls[0]==calls[1]
    settings=calls[0][1]
    assert settings['kind']=='startup'
    assert settings['trace_workers']==(3 if overrides else 5)
    assert settings['backend']==('python' if overrides else 'numpy')
    assert settings['download_workers']==(2 if overrides else 6)
    assert settings['frame_platform']==('aosp' if overrides else 'harmony')
    assert settings['app_name']==('explicit-app' if overrides else 'configured-app')


@pytest.mark.parametrize('command',['run','run-windows'])
def test_invalid_window_configuration_fails_before_analysis(tmp_path,command):
    path=tmp_path/'windows.xlsx';workbook(path,'startup')
    config=tmp_path/'config.json'
    config.write_text('{"workers":0}',encoding='utf-8')
    args=[command]+(['--windows'] if command=='run' else [])+[str(path),'--config',str(config)]
    with pytest.raises(SystemExit) as exc:main(args)
    assert exc.value.code==2


def test_directory_resolves_trace_paths(tmp_path,monkeypatch):
    path=tmp_path/'windows.xlsx';workbook(path);root=tmp_path/'data';root.mkdir();calls=[]
    (root/'sample.ftrace').write_text('sample Trace',encoding='utf-8')
    (tmp_path/'result.json').write_text('{"windows":[]}',encoding='utf-8')
    def execute(*args,**kwargs):calls.append(kwargs);return tmp_path/'report.html'
    monkeypatch.setattr('perfsage.vnext.window_analysis.run_window_workbook',execute)
    assert main(['run',str(root),'--windows',str(path),'--kind','fence-gap'])==0
    assert calls[0]['trace_root']==root.resolve()
    assert read_windows(path,trace_root=root)[0]['trace']==str(root/'sample.ftrace')
    assert read_windows(path)[0]['trace']==str(tmp_path/'sample.ftrace')


def test_unknown_type_requires_explicit_selection(tmp_path):
    path=tmp_path/'windows.xlsx';workbook(path)
    assert read_window_kind(path) is None
    with pytest.raises(SystemExit) as exc:main(['run','--windows',str(path)])
    assert exc.value.code==2


def test_conflicting_type_and_baseline_are_rejected(tmp_path):
    path=tmp_path/'windows.xlsx';workbook(path,'startup')
    for flags in [['--kind','fence-gap'],['--baseline','baseline']]:
        with pytest.raises(SystemExit) as exc:main(['run','--windows',str(path)]+flags)
        assert exc.value.code==2


def test_missing_inputs_and_window_flags_without_windows_are_rejected():
    for args in [['run'],['run','traces','--kind','startup']]:
        with pytest.raises(SystemExit) as exc:main(args)
        assert exc.value.code==2
