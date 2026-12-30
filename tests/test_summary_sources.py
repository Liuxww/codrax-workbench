from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Event

import pytest

from perfsage import native_unit
from perfsage.vnext.summary_sources import SummarySourceInputs


def inputs(tmp_path, lifecycle=None):
    sources=[]
    for side in ('target','baseline'):
        path=tmp_path/(side+'.ftrace');path.write_text('saved '+side)
        sources.append(dict(source_id=side,side=side,path=str(path),format='text_ftrace',status='observed'))
    return SummarySourceInputs(tmp_path/'run',dict(sources=sources,
        config=dict(budgets=dict(max_trace_bytes=1024))),lifecycle)


def test_summary_borrow_raw_inputs_are_not_copied_or_adapted(tmp_path,monkeypatch):
    owner=inputs(tmp_path)
    def forbidden(*args,**kwargs):raise AssertionError('raw frame export must not prepare/copy full Trace')
    monkeypatch.setattr('perfsage.vnext.summary_sources.prepare_sources',forbidden)
    with pytest.raises(RuntimeError,match='export failed'):
        with owner.borrow(['target','baseline','target'],lambda:None) as sources:
            paths=[Path(row['path']) for row in sources.values()]
            assert set(sources)=={'target','baseline'}
            assert all(path.is_file() and owner.run not in path.parents for path in paths)
            raise RuntimeError('export failed')
    assert all(path.is_file() for path in paths)
    assert not (owner.run/'summary-inputs').exists()
    assert all(Path(row['path']).is_file() for row in owner.sources.values())


def test_summary_borrow_uses_existing_acquisition_owner_and_cleans_partial_failure(tmp_path,monkeypatch):
    class Lifecycle:
        def acquire(self,sources,check):
            self.requested=sources;check()
            return [dict(source,path=str(tmp_path/(source['source_id']+'.ftrace')),
                acquisition_ref=None,acquired_ref=source['source_id']) for source in sources]
        def release(self,sources):self.released=sources
    lifecycle=Lifecycle();owner=inputs(tmp_path,lifecycle)
    for source in owner.sources.values():
        source.update(path='missing planned path',acquisition_ref=source['source_id'])
    with owner.borrow(['target'],lambda:None) as sources:
        assert Path(sources['target']['path']).read_text()=='saved target'
    assert [row['source_id'] for row in lifecycle.requested]==['target']
    assert lifecycle.released==lifecycle.requested
    owner.sources['baseline']['format']='zip_text_ftrace'
    def failure(*args,**kwargs):raise RuntimeError('preparation failed')
    monkeypatch.setattr('perfsage.vnext.summary_sources.prepare_sources',failure)
    with pytest.raises(RuntimeError,match='preparation failed'):
        with owner.borrow(['baseline'],lambda:None):pass
    assert [row['source_id'] for row in lifecycle.released]==['baseline']


def test_summary_borrow_wait_is_cancellable_and_other_export_retains_inputs(tmp_path):
    owner=inputs(tmp_path);waiting=Event();cancel=Event()
    def check():
        waiting.set()
        if cancel.is_set():raise native_unit.NativeUnitCancelled('cancelled while waiting')
    def blocked():
        with owner.borrow(['baseline'],check):raise AssertionError('must not enter')
    with ThreadPoolExecutor(max_workers=1) as pool:
        with owner.borrow(['target'],lambda:None) as sources:
            future=pool.submit(blocked)
            assert waiting.wait(2)
            cancel.set()
            with pytest.raises(native_unit.NativeUnitCancelled,match='waiting'):future.result(2)
            assert Path(sources['target']['path']).is_file()
    with owner.borrow(['baseline'],lambda:None) as sources:
        assert Path(sources['baseline']['path']).is_file()


def test_summary_borrow_adapts_container_in_isolated_root_and_cleans_it(tmp_path):
    from zipfile import ZipFile
    from release_probe import ACCEPTANCE_TRACE
    owner=inputs(tmp_path)
    archive=tmp_path/'input.zip'
    with ZipFile(archive,'w') as bundle:
        bundle.writestr('trace.ftrace',ACCEPTANCE_TRACE)
    owner.sources['target'].update(path=str(archive),format='zip_text_ftrace')
    with owner.borrow(['target','baseline'],lambda:None) as sources:
        assert list(sources)==['target','baseline']
        path=Path(sources['target']['path'])
        assert path.read_bytes()==ACCEPTANCE_TRACE
        assert owner.run in path.parents and sources['target']['format']=='text_ftrace'
    assert not path.exists() and archive.is_file()
    assert not list((owner.run/'summary-inputs').iterdir())


@pytest.mark.parametrize('identities',[[],['target','baseline','third'],['unknown']])
def test_summary_borrow_rejects_unbounded_or_unknown_sources(tmp_path,identities):
    owner=inputs(tmp_path)
    with pytest.raises(ValueError):
        with owner.borrow(identities,lambda:None):pass


@pytest.mark.parametrize('page', ['harmony', 'guest', None])
@pytest.mark.parametrize('cached', [False, True])
@pytest.mark.parametrize('android', ['target', 'baseline'])
def test_auto_operation_reads_use_android_source_on_both_report_pages(tmp_path, monkeypatch, page, cached, android):
    from types import SimpleNamespace
    from perfsage.vnext import operation_agent_summary, summary_framewise
    from perfsage.vnext.platform_scope import source_platform
    from perfsage.vnext.summary_sources import load_frame_catalogues

    raw = inputs(tmp_path).sources
    peer = 'target' if android == 'baseline' else 'baseline'
    sources = [raw[peer], raw[android], dict(raw[android], source_id='other')]
    selection = 'auto' if page else 'guest'
    config = dict(frame_platform=selection, summary_architecture=summary_framewise.ARCHITECTURE)
    context = SimpleNamespace(manifest=dict(config=config, sources=sources), report_platform=page, run=tmp_path)
    page = page or 'guest'
    receipts = [dict(source_id=peer, analysis_platform='all'),
                dict(source_id=android, analysis_platform='aosp'),
                dict(source_id='other', analysis_platform='all',
                     application_platform_detection=dict(android_application_environment='guest'))]
    requests = []

    def scan(request, cancelled):
        requests.append((request['source']['source_id'], request['configuration']['frame_platform'],
                         request['source'].get('platform')))
        return {}

    def investigate(*args, source_inputs, **kwargs):
        assert [source_platform(source_inputs.configuration, row) for row in source_inputs.sources.values()] == [
            page, 'aosp', page]
        load_frame_catalogues(source_inputs, 'app', [(sid, 1, 3) for sid in source_inputs.sources], {}, lambda: None)
        return True

    monkeypatch.setenv('PERFSAGE_SUMMARY_FACT_REUSE', '1' if cached else '0')
    monkeypatch.setattr(native_unit, 'execute', scan)
    monkeypatch.setattr(native_unit, 'summary_fact_cache', lambda directory: nullcontext(scan))
    monkeypatch.setattr(operation_agent_summary, '_add_summaries', investigate)
    assert operation_agent_summary.add_summaries(context, dict(overview={}, sources=receipts)) is True
    assert requests == [(peer, page, 'guest' if page == 'guest' else None),
                        (android, 'aosp', 'aosp'), ('other', page, 'guest' if page == 'guest' else None)]
    assert config['frame_platform'] == selection and all('frame_platform' not in row for row in sources)


@pytest.mark.parametrize('side', ['target', 'baseline'])
def test_auto_harmony_page_scans_android_source_in_native_catalogue(tmp_path, side):
    from zipfile import ZipFile
    from perfsage.vnext.summary_sources import load_frame_catalogues
    from test_native_parallel_1_sources_scopes import _config

    owner = inputs(tmp_path)
    owner.configuration = dict(_config(), frame_platform='auto')
    archive = tmp_path / (side + '.zip')
    with ZipFile(archive, 'w') as bundle:
        bundle.writestr('trace.ftrace',
            'com.app-100 (100) [000] .... 1.000000: tracing_mark_write: B|100|Choreographer#doFrame 39\n'
            'com.app-100 (100) [000] .... 1.001000: tracing_mark_write: E|100\n')
    owner.sources[side].update(path=str(archive), format='zip_text_ftrace')
    owner.bind_report_platform('harmony', [dict(source_id=side,
        application_platform_detection=dict(android_application_environment='aosp'))])
    bounds = (side, 990_000_000, 1_010_000_000)
    catalogues = {}
    load_frame_catalogues(owner, 'com.app', [bounds], catalogues, lambda: None)
    sequence, = catalogues[bounds]['sequences']
    assert sequence['thread_id'] == 100
    assert [(frame[0], frame[6]) for frame in sequence['frames']] == [(39, 1)]
