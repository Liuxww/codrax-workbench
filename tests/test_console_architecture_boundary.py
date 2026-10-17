"""Supported entry points, retained evolution and input-only policy ownership."""
import builtins
import importlib.util
from pathlib import Path
import symtable

import pytest

from perfsage.vnext import engine
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.function_candidate_policy import validate_function_candidate_policy
from perfsage.vnext.fence_input_policy import validate_present_fence_adapter


@pytest.mark.parametrize('module', [
    'perfsage.cli', 'perfsage.provider_v2', 'perfsage.diagnosis_orchestrator',
    'perfsage.solution_mining', 'perfsage.vnext.cli', 'perfsage.vnext.window_analysis',
    'perfsage.trace_pipeline_vnext', 'perfsage.analysis.pipeline',
    'perfsage.frame_behavior_context', 'perfsage.frame_function_index',
    'perfsage.progressive_facts', 'perfsage.vnext.cohort_identity',
    'perfsage.vnext.operation_display',
])
def test_retired_analysis_entry_is_absent(module):
    assert importlib.util.find_spec(module) is None


def test_console_run_validates_both_input_policies_without_a_retired_parser(tmp_path):
    path = tmp_path / 'input.ftrace'
    path.write_text('app-100 (100) [000] .... 1.000000: print: B|100|work\n'
                    'app-100 (100) [000] .... 1.010000: print: E\n', encoding='utf-8')
    config = load_configuration()
    run = engine.create_run([path], tmp_path / 'workspace', analysis_config=config)
    import json
    saved = json.loads((run / 'import.json').read_text(encoding='utf-8'))['config']
    assert saved['function_candidate_policy'] == validate_function_candidate_policy(
        config.get('function_candidate_policy'))
    assert saved['present_fence']['adapter'] == validate_present_fence_adapter(
        (config.get('present_fence') or {}).get('adapter'))


@pytest.mark.parametrize('module', [
    'perfsage.evolution.cli', 'perfsage.evolution.source_workspace',
    'perfsage.evolution.pipeline', 'perfsage.evolution.packages',
    'perfsage.evolution.runtime', 'perfsage.runtime.workflow',
])
def test_latest_architecture_ports_are_retained(module):
    assert importlib.util.find_spec(module) is not None


def test_production_functions_have_no_dangling_global_names():
    root = Path(engine.__file__).resolve().parents[1]
    missing = []
    for path in root.rglob('*.py'):
        table = symtable.symtable(path.read_text(encoding='utf-8-sig'), str(path), 'exec')
        known = {symbol.get_name() for symbol in table.get_symbols()
                 if symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace()} | set(dir(builtins)) | {
            '__file__', '__name__', '__package__', '__spec__', '__builtins__'}
        def visit(scope):
            for symbol in scope.get_symbols():
                if symbol.is_global() and symbol.is_referenced() and symbol.get_name() not in known:
                    missing.append((str(path.relative_to(root)), scope.get_name(), symbol.get_name()))
            for child in scope.get_children():
                visit(child)
        visit(table)
    assert missing == []
