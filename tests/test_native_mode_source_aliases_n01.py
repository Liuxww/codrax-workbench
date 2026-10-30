"""N01 input assembly, with real acquisition/scan/evidence freezing.

The explicit stop at _execute_jobs is a test boundary, not native acceptance.
Startup stops at the agent handoff instead. Only HTTP transport and native availability/identity are faked; no analysis is
generated. Independent A16 tests exercise the actual native modes separately.
"""
from copy import deepcopy
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import mode_execution as execution, window_inputs


class AtNativeBoundary(Exception):
    pass


def trace_bytes(label='first'):
    return (f'# {label}\n'
            'synthetic-123 (123) [000] .... 1.000000: print: B|123|Choreographer#doFrame 7\n'
            'synthetic-123 (123) [000] .... 1.043000: print: E\n').encode('utf8')


def row(location, number=1):
    return dict(row=number, trace=location, application_name='synthetic',
                start_ms=1000, end_ms=1043, operation_name='test-operation', side='baseline')


def context(label):
    return dict(optimization_evidence=dict(schema='optimization-evidence/1', label=label))


@pytest.fixture
def assembled(monkeypatch):
    captured = []
    monkeypatch.setattr(native_unit, 'available_library', lambda: Path('explicit-not-loaded-test-double'))
    monkeypatch.setattr(native_unit, 'implementation_identity',
                        lambda: dict(abi=1, artifact_sha256='a' * 64))
    def stop(run, jobs, config, workers, guard, cancelled, **kwargs):
        captured.append(dict(run=run, jobs=jobs, config=config, workers=workers, kwargs=kwargs))
        raise AtNativeBoundary()
    monkeypatch.setattr(execution, '_execute_jobs', stop)
    from perfsage.vnext import startup_agent
    def stop_startup(manifest,run,**kwargs):
        jobs=[dict(request=dict(manifest=dict(sources=[source]))) for source in manifest['sources']]
        return stop(run,jobs,manifest['config'],kwargs['workers'],None,None)
    monkeypatch.setattr(startup_agent,'analyze',stop_startup)
    return captured


def assemble(rows, run, contexts=None, *, kind='fence-gap'):
    config = dict(budgets=dict(max_trace_bytes=1024 * 1024))
    if contexts is not None:
        config['source_contexts'] = contexts
    with pytest.raises(AtNativeBoundary):
        execution.run_rows(rows, run, kind=kind, configuration=config, workers=2)
    return json.loads((run / 'native-mode-import.json').read_text(encoding='utf8'))


def sources(captured):
    return [job['request']['manifest']['sources'][0] for job in captured[-1]['jobs']]


def frozen(source):
    asset = source['optimization_evidence_asset']
    data = Path(asset['path']).read_bytes()
    assert sha256(data).hexdigest() == asset['sha256']
    assert len(data) == asset['bytes']
    value = json.loads(data)
    assert value['binding'] == dict(source_id=source['source_id'], trace_sha256=source['sha256'])
    return value['context']


def transport(monkeypatch, locations):
    calls = []
    class Response(BytesIO):
        headers = Message()
    def download(request, **kwargs):
        calls.append(request.full_url)
        return Response(locations[request.full_url])
    monkeypatch.setattr(window_inputs, 'urlopen', download)
    return calls


@pytest.mark.parametrize('kind', ['fence-gap', 'startup'])
def test_local_original_alias_and_rows_reach_real_freezer(tmp_path, monkeypatch, assembled, kind):
    path = tmp_path / 'trace.ftrace'; path.write_bytes(trace_bytes())
    monkeypatch.chdir(tmp_path)
    original = row('trace.ftrace')
    saved = assemble([original], tmp_path / 'run', {'trace.ftrace': context('local')}, kind=kind)
    source = sources(assembled)[0]
    assert frozen(source)['label'] == 'local'
    prepared = saved['manifest']['window_rows'][0]
    assert 'trace' not in prepared
    assert prepared['local_trace'] == str(path.resolve())
    assert prepared['trace_key'] == sha256(b'trace.ftrace').hexdigest()[:16]
    assert prepared['source_id'] == source['source_id']
    assert prepared['side'] == 'baseline'
    assert (prepared['start_ms'], prepared['end_ms'], prepared['row']) == (1000, 1043, 1)
    assert saved['input_rows'][0]['trace'] == 'trace.ftrace'
    assert original == row('trace.ftrace')


@pytest.mark.parametrize('kind', ['fence-gap', 'startup'])
def test_url_alias_preserved_without_credentials_in_logs(tmp_path, monkeypatch, caplog, assembled, kind):
    url = 'https://trace.invalid/trace.ftrace?token=private-alias-test-secret'
    calls = transport(monkeypatch, {url: trace_bytes()})
    run = tmp_path / 'run'
    assemble([row(url)], run, {url: context('download')}, kind=kind)
    source = sources(assembled)[0]
    assert frozen(source)['label'] == 'download'
    assert calls == [url]
    assert Path(source['path']).parent == run / 'trace-downloads'
    assert 'private-alias-test-secret' not in caplog.text
    assert url not in caplog.text
    assert 'private-alias-test-secret' not in (run / 'trace-downloads' / 'download-index.json').read_text()


def test_many_rows_same_source_freeze_once_and_resume_is_stable(tmp_path, monkeypatch, assembled):
    path = tmp_path / 'trace.ftrace'; path.write_bytes(trace_bytes())
    rows = [row(str(path), number) for number in (5, 2, 9)]
    rows[1]['start_ms'] = 1001
    run = tmp_path / 'run'
    first = assemble(rows, run, {str(path): context('repeated')})
    source = sources(assembled)[0]; asset = Path(source['optimization_evidence_asset']['path'])
    before = asset.read_bytes(), asset.stat().st_mtime_ns
    assert len(assembled[-1]['jobs']) == 1
    assert [entry['row'] for entry in first['manifest']['window_rows']] == [5, 2, 9]
    second = assemble(rows, run, {str(path): context('repeated')})
    assert first == second
    assert (asset.read_bytes(), asset.stat().st_mtime_ns) == before
    assert len(list((run / 'optimization-evidence').glob('*.json'))) == 1


def test_multiple_sources_with_same_basename_keep_exact_aliases(tmp_path, assembled):
    paths = [tmp_path / name / 'trace.ftrace' for name in ('one', 'two')]
    for path in paths:
        path.parent.mkdir(); path.write_bytes(trace_bytes(path.parent.name))
    contexts = {str(path): context(path.parent.name) for path in paths}
    assemble([row(str(paths[1]), 7), row(str(paths[0]), 3)], tmp_path / 'run', contexts)
    actual = sources(assembled)
    assert len(actual) == 2
    assert {source['path']: frozen(source)['label'] for source in actual} == {
        str(path): path.parent.name for path in paths}
    assert len({source['source_id'] for source in actual}) == 2


@pytest.mark.parametrize('conflict', [False, True])
def test_two_urls_one_content_asset_keep_all_explicit_contexts(tmp_path, monkeypatch, assembled, conflict):
    urls = ['https://trace.invalid/one.ftrace', 'https://trace.invalid/two.ftrace']
    calls = transport(monkeypatch, {url: trace_bytes() for url in urls})
    contexts = {urls[1]: context('second-alias')}
    if conflict:
        contexts[urls[0]] = context('conflicting-first')
    assemble([row(urls[0]), row(urls[1], 2)], tmp_path / 'run', contexts)
    assert len(calls) == 2 and len(assembled[-1]['jobs']) == 1
    source = sources(assembled)[0]
    if conflict:
        assert source['optimization_evidence_intake']['status'] == 'unavailable'
        assert source['optimization_evidence_intake']['reason'] == 'evidence_source_context_ambiguous'
        assert 'optimization_evidence_asset' not in source
    else:
        assert frozen(source)['label'] == 'second-alias'


@pytest.mark.parametrize('failure', ['missing', 'duplicate', 'unknown_row', 'missing_key', 'wrong_key', 'split_source'])
def test_invalid_acquisition_mapping_rejects_before_execution_without_secret(tmp_path, monkeypatch, assembled, caplog, failure):
    url = 'https://trace.invalid/one.ftrace?token=not-for-logs'
    transport(monkeypatch, {url: trace_bytes()})
    acquire = window_inputs.acquire_traces
    def altered(*args, **kwargs):
        result = acquire(*args, **kwargs)
        if failure == 'missing':
            result.pop()
        elif failure == 'duplicate':
            result.append(deepcopy(result[0]))
        elif failure == 'unknown_row':
            result[0]['row'] = 999
        elif failure == 'missing_key':
            result[0].pop('trace_key')
        elif failure == 'wrong_key':
            result[0]['trace_key'] = '0' * 16
        else:
            result[1]['local_trace'] = str(tmp_path / 'unrelated.ftrace')
        return result
    monkeypatch.setattr(window_inputs, 'acquire_traces', altered)
    with pytest.raises(native_unit.NativeUnitRejected, match='source mapping is missing or ambiguous') as error:
        execution.run_rows([row(url), row(url, 2)], tmp_path / 'run', kind='fence-gap',
                           configuration=dict(budgets=dict(max_trace_bytes=1024 * 1024)), workers=1)
    assert not assembled
    assert 'not-for-logs' not in str(error.value) + caplog.text
    assert not (tmp_path / 'run' / 'native-mode-import.json').exists()


def test_no_evidence_keeps_existing_fingerprint_shape(tmp_path, assembled):
    from perfsage.vnext.contracts import stable_id
    from perfsage.vnext.native_checkpoints import _sources_identity
    path = tmp_path / 'trace.ftrace'; path.write_bytes(trace_bytes())
    saved = assemble([row(str(path))], tmp_path / 'run')
    manifest = saved['manifest']
    assert saved['analysis_fingerprint'] == stable_id('native-window-input', dict(
        rows=saved['input_rows'], kind='fence-gap', configuration=manifest['config'],
        sources=_sources_identity(manifest['sources'])))
    assert not any('optimization_evidence_intake' in source for source in manifest['sources'])
