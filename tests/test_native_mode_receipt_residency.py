"""Native streamed mode reductions preserve the verified-file contract."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, FACT_TRACE
from test_r13_startup_evidence import raw as startup_trace


def mode_inputs(tmp_path, kind):
    references, embedded, sources, all_rows = [], [], [], []
    config = _config(startup=dict(application='com.example.app', stop_at_first_frame=True, synthetic=False))
    implementation = native_unit.implementation_identity()
    for number in range(2):
        directory = tmp_path / str(number)
        directory.mkdir()
        path = startup_trace(directory / 'startup.ftrace') if kind == 'startup' else FACT_TRACE
        source = _source('mode-source-%d' % number, path,
                         sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        sources.append(source)
        rows = [dict(source_id=source['source_id'], kind='fence-gap',
                     start_ns=1040000000, end_ns=1080000000, row=number + 1)] if kind == 'fence-gap' else []
        all_rows.extend(rows)
        manifest = dict(run_id='mode-run', config=config, sources=[source], metrics=[],
                        local_scopes=[], comparison_context={})
        request = _request(manifest, 'mode-unit-%d' % number, 'mode-fingerprint', implementation,
                           kind=kind, rows=rows)
        request['input_assets'] = [dict(source, cache_directory=str(directory / 'facts'))]
        outcome = native_unit.execute(request)
        references.append(_save_outcome(directory / 'saved', request, outcome, nullcontext, lambda: False))
        embedded.append(dict(schema='native-analysis-unit-receipt/1', receipt=outcome['receipt'],
                             analysis=outcome['analysis']))
    frozen = dict(kind=kind, rows=all_rows, analysis_fingerprint='mode-fingerprint', implementation=implementation,
                  manifest=dict(run_id='mode-run', config=config, sources=sources, metrics=[],
                                local_scopes=[], comparison_context={}, window_rows=all_rows))
    return dict(schema='native-analysis-unit-reduce/1', frozen_input=frozen, receipts=references), embedded


@pytest.mark.parametrize('kind', ['fence-gap', 'startup'])
@pytest.mark.parametrize('workers', [1, 2])
def test_file_modes_preserve_all_business_fields_and_optional_budgets(tmp_path, kind, workers):
    request, _ = mode_inputs(tmp_path, kind)
    request['execution_slots'] = workers
    expected = native_unit.reduce(request)
    original = deepcopy(request)
    actual = native_unit.reduce_streamed(request, workspace=tmp_path)
    assert actual == expected
    assert request == original
    assert actual['unit_count'] == 2
    if kind == 'startup':
        assert actual['startup_calculations']['startup_evidence_summary']['retained'] == 2


@pytest.mark.parametrize('kind', ['fence-gap', 'startup'])
def test_file_mode_duplicate_conflicts_are_not_hidden_by_spilling(tmp_path, kind):
    from pathlib import Path
    import json
    request, _ = mode_inputs(tmp_path, kind)
    duplicate = deepcopy(request['receipts'][0])
    outcome = json.loads(Path(duplicate['path']).read_text(encoding='utf8'))
    outcome['analysis']['extra_consumer_field'] = {'proof': 'changed'}
    raw = json.dumps(outcome, ensure_ascii=False).encode('utf8')
    path = tmp_path / 'conflict.json'
    path.write_bytes(raw)
    duplicate.update(path=str(path.resolve()), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    request['receipts'].append(duplicate)
    with pytest.raises(native_unit.NativeUnitRejected, match='conflicting duplicate'):
        native_unit.reduce(request)
