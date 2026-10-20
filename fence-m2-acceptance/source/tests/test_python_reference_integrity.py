"""Fail before task admission when a cleanup leaves a lazy reference dangling."""
import ast
import importlib
import importlib.util
from pathlib import Path
import types

import pytest

from perfsage.vnext import engine
from python_reference_audit import imported_references, undefined_globals


ROOT = Path(engine.__file__).resolve().parents[1]
MODULES = {}
for path in ROOT.rglob('*.py'):
    parts = list(path.relative_to(ROOT.parent).with_suffix('').parts)
    if parts[-1] == '__init__':
        parts.pop()
    MODULES['.'.join(parts)] = path

# These are optional deployment adapters, not console dependencies. Do not
# inject fake SDK modules: installing cluster extras must exercise real imports.
OPTIONAL = {'perfsage.runtime.temporal_activities': 'temporalio',
            'perfsage.runtime.temporal_workflow': 'temporalio'}


@pytest.mark.parametrize('name', sorted(MODULES))
def test_current_module_and_lazy_references(name):
    dependency = OPTIONAL.get(name)
    if dependency and importlib.util.find_spec(dependency) is None:
        pytest.skip('optional cluster SDK is not installed: ' + dependency)
    module = importlib.import_module(name)
    assert Path(module.__file__).resolve() == MODULES[name].resolve()
    source = MODULES[name].read_text(encoding='utf-8-sig')
    assert undefined_globals(source, str(MODULES[name])) == []
    package = name if MODULES[name].name == '__init__.py' else name.rpartition('.')[0]
    assert imported_references(source, package, MODULES) == []


def test_guard_catches_deleted_parser_names_in_lazy_branches():
    assert undefined_globals('def create():\n return trace_pipeline_module.validate()\n', 'engine.py')
    assert undefined_globals('result = retired_parser.parse()\n', 'engine.py')
    assert undefined_globals('def create():\n from .policy import validate\n return validate()\n', 'engine.py') == []


def test_guard_catches_lazy_imports_and_removed_module_members():
    package = types.ModuleType('perfsage')
    module = types.ModuleType('perfsage.engine')
    package.engine = module
    loaded = {'perfsage': package, 'perfsage.engine': module}
    source = ('from . import engine\n'
              'def resume():\n engine._snapshot_source()\n'
              'def report():\n from .engine import retired_report\n'
              'def parse():\n import perfsage.trace_pipeline_vnext\n')
    issues = imported_references(source, 'perfsage', loaded, loaded.__getitem__)
    assert {row[1:] for row in issues} == {
        ('missing module attribute', 'perfsage.engine._snapshot_source'),
        ('missing symbol', 'perfsage.engine.retired_report'),
        ('missing module', 'perfsage.trace_pipeline_vnext')}


def test_guard_does_not_treat_local_parameter_as_imported_module():
    package = types.ModuleType('perfsage')
    module = types.ModuleType('perfsage.engine')
    package.engine = module
    loaded = {'perfsage': package, 'perfsage.engine': module}
    assert imported_references('from . import engine\ndef f(engine):\n return engine.value\n',
                               'perfsage', loaded, loaded.__getitem__) == []


def test_literal_subprocess_module_entries_exist():
    # Child entry points and python -c import checks are strings, so ordinary
    # Python import analysis cannot see them.
    root = ROOT.parents[1]
    paths = list(ROOT.rglob('*.py')) + list((root / 'deploy' / 'workbench-linux').glob('*.py'))
    for path in paths:
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.List, ast.Tuple)):
                continue
            values = node.elts
            for index, value in enumerate(values[:-1]):
                if isinstance(value, ast.Constant) and value.value == '-m':
                    target = values[index + 1]
                    if isinstance(target, ast.Constant) and isinstance(target.value, str) and target.value.startswith('perfsage.'):
                        assert target.value in MODULES, (path, node.lineno, target.value)
