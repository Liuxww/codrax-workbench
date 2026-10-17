import argparse
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage.vnext import configuration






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




