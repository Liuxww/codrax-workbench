import argparse
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage.vnext import cli,configuration
from perfsage.vnext.commands import COMMAND_HANDLERS,CommandContext,execute_command


def test_every_cli_command_has_a_handler_and_aliases_share_implementation():
    parser=cli.build_parser()
    commands=next(action for action in parser._actions if isinstance(action,argparse._SubParsersAction))
    assert set(commands.choices)==set(COMMAND_HANDLERS)
    assert COMMAND_HANDLERS['run'] is COMMAND_HANDLERS['import']
    assert COMMAND_HANDLERS['resume'] is COMMAND_HANDLERS['analyze']


def test_unknown_command_does_not_fall_through_to_stress():
    with pytest.raises(ValueError,match='unsupported command'):
        execute_command(SimpleNamespace(command='typo'),None)


def test_configuration_is_fresh_and_has_no_engine_dependency(tmp_path):
    module=tmp_path/'src/perfsage/vnext/configuration.py';module.parent.mkdir(parents=True)
    module.with_name('default_config.json').write_text('{"budgets":{"max_events":12}}',encoding='utf-8')
    first=configuration.load_configuration(module_path=module)
    first['budgets']['max_events']=99
    assert configuration.load_configuration(module_path=module)['budgets']['max_events']==12
    tree=ast.parse(Path(configuration.__file__).read_text(encoding='utf-8'))
    assert not any(isinstance(node,ast.ImportFrom) and node.module=='engine' for node in ast.walk(tree))


def test_adapters_do_not_import_private_configuration_from_engine():
    source_root=Path(__file__).resolve().parents[1]/'src/perfsage'
    violations=[]
    for path in source_root.rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            if isinstance(node,ast.ImportFrom) and (node.module or '').endswith('engine'):
                if any(alias.name=='_configuration' for alias in node.names):violations.append(str(path))
    assert violations==[]


def test_entry_preparation_and_checks_reuse_one_configuration(tmp_path,monkeypatch):
    adapter=tmp_path/'adapter.py';adapter.write_text('def create_provider(): return None',encoding='utf-8')
    calls=[];snapshots=[]
    def load(*args,**kwargs):calls.append(args);return {'input':{'provider':str(adapter)},'workers':3}
    monkeypatch.setattr(configuration,'load_configuration',load)
    def check(*args,**kwargs):snapshots.append(kwargs['config']);return {}
    monkeypatch.setattr(cli,'preflight',check)
    monkeypatch.setattr(cli,'effective_configuration',check)
    monkeypatch.setattr(cli,'create_run',lambda *a,**kw:tmp_path/'run')
    monkeypatch.setattr(cli,'analyze_run',lambda *a,**kw:{'status':'succeeded'})
    assert cli.main(['run',str(tmp_path)])==0
    assert len(calls)==1 and len(snapshots)==2
    assert snapshots[0] is snapshots[1]


def test_handler_can_be_tested_without_parser_or_real_analysis():
    calls=[]
    def analyze(path,**options):calls.append((path,options));return {'status':'succeeded'}
    context=CommandContext(operations={'analyze_run':analyze},error=None,
        prepare_inputs=None,prepare_windows=None,configuration={})
    args=SimpleNamespace(command='resume',run_dir='saved-run',workers=2,backend='python')
    result=execute_command(args,context)
    assert calls==[('saved-run',{'workers':2,'backend':'python','resume':True})]
    assert result['status']=='succeeded' and result['report'].endswith('report.html')
