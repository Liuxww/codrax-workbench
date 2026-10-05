import json
from pathlib import Path

import pytest

from perfsage.vnext import cli


def test_run_help_shows_daily_inputs_and_advanced_help_is_available(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(['run','--help'])
    assert exc.value.code==0
    help_text=capsys.readouterr().out
    assert '--config' in help_text and '--provider' in help_text
    assert '--help-all' in help_text
    assert '--workers' not in help_text and '--provider-root' not in help_text
    with pytest.raises(SystemExit):cli.main(['run','--help-all'])
    advanced=capsys.readouterr().out
    assert '--workers' in advanced and '--provider-root' in advanced


def capture_run(monkeypatch):
    calls=[]
    monkeypatch.setattr(cli,'create_run',lambda *a,**kw:calls.append((a,kw)) or Path('run'))
    monkeypatch.setattr(cli,'analyze_run',lambda *a,**kw:{'status':'succeeded'})
    monkeypatch.setattr(cli,'preflight',lambda *a,**kw:{'messages':[]})
    return calls


def test_configured_adapter_and_tools_resolve_relative_to_config(tmp_path,monkeypatch):
    adapter=tmp_path/'adapter.py'
    adapter.write_text('def create_provider(): return {"source": "config"}',encoding='utf-8')
    config=tmp_path/'settings.json'
    config.write_text(json.dumps({'input':{'provider':'adapter.py','tool_dir':'tools'},
                                 'workers':3,'jank_detection':{'mode':'frame_duration'}}),encoding='utf-8')
    calls=capture_run(monkeypatch)
    assert cli.main(['run','traces','--config',str(config)])==0
    kwargs=calls[0][1]
    assert kwargs['provider']=={'source':'config'}
    assert kwargs['tool_dir']==tmp_path/'tools'
    assert kwargs['config_path']==str(config)
    assert kwargs['workers'] is None and kwargs['jank_mode'] is None


def test_existing_run_flags_still_override_configuration(tmp_path,monkeypatch):
    config=tmp_path/'settings.json'
    config.write_text(json.dumps({'input':{'provider':'missing.py','tool_dir':'old-tools'}}),encoding='utf-8')
    adapter=tmp_path/'explicit.py'
    adapter.write_text('def create_provider(): return {"source": "explicit"}',encoding='utf-8')
    calls=capture_run(monkeypatch)
    assert cli.main(['run','traces','--config',str(config),'--provider',str(adapter),
        '--tool-dir',str(tmp_path/'new-tools'),'--workers','2','--backend','python',
        '--jank-mode','frame_duration','--run-id','existing-id','--metrics','metrics.json',
        '--history-run','old-run'])==0
    kwargs=calls[0][1]
    assert kwargs['provider']=={'source':'explicit'}
    assert kwargs['tool_dir']==tmp_path/'new-tools'
    assert kwargs['workers']==2 and kwargs['backend']=='python'
    assert kwargs['jank_mode']=='frame_duration' and kwargs['run_id']=='existing-id'
    assert kwargs['metrics']=='metrics.json' and kwargs['history_runs']==['old-run']
