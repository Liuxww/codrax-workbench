import json
from pathlib import Path
import pytest

from perfsage.vnext import cli,importer
from perfsage.vnext.engine import analyze_run

TRACE=('main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
       'main-10 ( 100) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
       'main-10 ( 100) [000] .... 1.120001: tracing_mark_write: E\n')


def setup_inputs(tmp_path):
    roots=[]
    for side in ('target','baseline'):
        root=tmp_path/side;root.mkdir();(root/'same.ftrace').write_text(TRACE)
        (root/'notes.txt').write_text('unrelated')
        roots.append(root)
    config=tmp_path/'settings.json'
    config.write_text(json.dumps(dict(workers=1,backend='python',codrax=dict(enabled=False),
                                     llm=dict(enabled=False),jank_detection=dict(mode='frame_duration'))))
    return roots,config


def test_real_cli_import_then_analyze_resume_and_warm_cache(tmp_path,monkeypatch,capsys):
    (target,baseline),config=setup_inputs(tmp_path)
    workspace=tmp_path/'workspace'
    paths={(target/'same.ftrace').resolve(),(baseline/'same.ftrace').resolve()}
    original_open=Path.open
    def no_trace_open(path,*args,**kwargs):
        if path in paths:pytest.fail('CLI import opened Trace content')
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',no_trace_open)
    monkeypatch.setattr(importer,'digest',lambda *args:pytest.fail('CLI hashed Trace'))
    args=['import',str(target),'--baseline',str(baseline),'--workspace',str(workspace),'--config',str(config)]
    assert cli.main(args+['--run-id','first'])==0
    manifest=json.loads((workspace/'first'/'import.json').read_text(encoding='utf-8'))
    sources=manifest['sources']
    assert [s['side'] for s in sources]==['target','baseline']
    assert all(s['status']=='discovered' and s['format']=='unverified_trace' for s in sources)
    assert all(s['file_identity']['kind']=='immutable_local/1' for s in sources)
    assert sources[0]['sha256']!=sources[1]['sha256']
    assert '路径登记 2份（待格式验证）' in capsys.readouterr().err
    monkeypatch.setattr(Path,'open',original_open)
    first=analyze_run(workspace/'first',workers=1)
    assert all(s['status']=='observed' for s in first['sources'])
    assert analyze_run(workspace/'first',workers=1,resume=True)['status']==first['status']
    assert cli.main(args+['--run-id','second'])==0
    second=analyze_run(workspace/'second',workers=1)
    parse=[s for s in second['stage_metrics'] if s['stage']=='parse']
    assert parse and all(s['cache_hit'] for s in parse)
    (target/'same.ftrace').write_text(TRACE+'changed')
    changed=analyze_run(workspace/'first',workers=1,resume=True)
    assert changed['sources'][0]['status']=='failed'


def test_run_command_validates_each_file_and_keeps_valid_members(tmp_path,monkeypatch):
    (target,_),config=setup_inputs(tmp_path)
    (target/'bad.sys').write_bytes(b'not a HiTrace container')
    monkeypatch.setattr(importer,'digest',lambda *args:pytest.fail('CLI hashed Trace'))
    workspace=tmp_path/'workspace'
    assert cli.main(['run',str(target),'--workspace',str(workspace),'--config',str(config),'--run-id','run'])==0
    result=json.loads((workspace/'run'/'analysis.json').read_text(encoding='utf-8'))
    assert {Path(s['path']).name:s['status'] for s in result['sources']}=={'bad.sys':'unsupported','same.ftrace':'observed'}
    assert result['coverage']['analyzed']==1 and result['coverage']['unsupported']==1


def test_scandir_prunes_ignored_dirs_and_skips_unrelated_path_checks(tmp_path,monkeypatch):
    root=tmp_path/'traces';nested=root/'case';nested.mkdir(parents=True)
    ignored=root/'outputs';ignored.mkdir();(ignored/'ignored.ftrace').write_text(TRACE)
    (nested/'a.SYSTRACE').write_text(TRACE);(nested/'notes.txt').write_text('notes')
    original=Path.stat
    def checked(path,*args,**kwargs):
        if path.name=='notes.txt':pytest.fail('unrelated Path.stat')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',checked)
    rows=importer.scan([root,root],immutable_local=True)
    assert len(rows)==1 and Path(rows[0].path).name=='a.SYSTRACE'
    assert rows[0].status=='discovered'
