"""Raw frame-window inputs are ready before their compute lease."""
from contextlib import nullcontext
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import case_working_set, native_execution, source_preparation


def test_snapshot_storage_tracks_compressed_and_raw_blocks():
    import io
    import random
    size=2*1024*1024
    raw=random.Random(17).getrandbits(size*8).to_bytes(size,'little')
    packed=native_unit.Snapshot(io.BytesIO(bytes(len(raw))),len(raw),lambda:None)
    plain=native_unit.Snapshot(io.BytesIO(raw),len(raw),lambda:None)
    assert 256*1024 < packed.storage_bytes < len(packed)
    assert plain.storage_bytes >= len(plain)==len(raw)


@pytest.mark.parametrize('kind',['sys','text'])
def test_full_analysis_uses_private_bytes_and_committed_results(tmp_path,monkeypatch,kind):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    if kind=='sys':
        from test_native_window_facts import request
        job=request(tmp_path,True)
    else:
        from test_native_text_window_facts import request
        job=request(tmp_path,True,False)
    sources=job['manifest']['sources']
    manifest=job['manifest']
    manifest['config'].update(source_contexts={'other':{}},prepared_local_tools={'coverage':[]})
    manifest['local_tool_status']={'scope_catalog':{}}
    for source in sources:
        source['size_bytes']=Path(source['path']).stat().st_size
    config=dict(job['manifest']['config'],codrax={'enabled':False},
                io_conversion={'enabled':False},trace_streamer={'enabled':False})
    config.pop('frame_fact_window_ms',None)
    run=tmp_path/'results'
    run.mkdir()
    def unexpected_copy(*args,**kwargs):
        pytest.fail('buffered raw inputs must not create staging files')
    monkeypatch.setattr(case_working_set,'_stage_source',unexpected_copy)
    execute=native_unit.execute
    calls=[]
    def compute(request,**kwargs):
        supplied=request['manifest']
        assert 'source_contexts' not in supplied['config'] and 'prepared_local_tools' not in supplied['config']
        assert 'local_tool_status' not in supplied and supplied['local_scopes'] is manifest['local_scopes']
        assert manifest['config']['source_contexts']=={'other':{}} and 'local_tool_status' in manifest
        assert all('cache_directory' not in a for a in request['input_assets'])
        assert [len(b) for b in kwargs['window_inputs']]==[s['size_bytes'] for s in sources]
        raw=execute(request,**kwargs)
        outcome=native_unit.decode_frame_cards(raw,kwargs['cancelled']) if isinstance(raw,bytes) else raw
        assert outcome['analysis']['status']=='succeeded'
        # Identical detection counts can mask catalogue-only SYS decoding.
        # Compare the full evidence against an ordinary mapped source.
        mapped=execute(request,cancelled=kwargs['cancelled'])
        for result in (outcome,mapped):
            for finding in result['analysis']['findings']:
                for record in (finding,finding.get('result',{})):
                    metrics=record.get('resource_context',{}).get('resource_measurements',{})
                    metrics.get('runnable_contention',{}).pop('elapsed_ns',None)
        assert mapped['analysis']==outcome['analysis']
        calls.append(request['unit_identity'])
        return raw
    monkeypatch.setattr(native_unit,'execute',compute)
    for resume in (False,True):
        refs=native_execution._execute_jobs(run,[dict(request=job,batch=dict(sources=sources))],
            config,1,nullcontext,lambda:False,resume=resume)
        assert len(refs)==1
    assert calls==[job['unit_identity']]
    assert not list(run.rglob('*.psfacts'))


@pytest.mark.parametrize('workers,expected',[(2,1),(1,2)])
def test_shared_inventory_reuses_only_a_complete_admitted_wave(tmp_path,monkeypatch,workers,expected):
    from perfsage.source_identity import immutable_identity,fingerprint
    from perfsage.vnext import tasks
    from perfsage.vnext.configuration import load_configuration
    from test_native_text_window_facts import request
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    config=load_configuration()
    config.update(frame_platform='aosp',analysis_intensity='low',report_summary_scope='version',
                  jank_detection={'mode':'external'},workers=workers,frame_fact_window_ms=200)
    for key in ('llm','codrax','trace_streamer','io_conversion','trace_conversion'):
        config[key]['enabled']=False
    contexts={};digests={};reads=[]
    for row in request(tmp_path,True,False)['manifest']['sources']:
        path=Path(row['path'])
        identity=immutable_identity(path,'shared',fingerprint(path.stat()))
        digests[str(path)]=identity['key']
        contexts[str(path)]=dict(file_identity=identity,data_directory=str(tmp_path),
            test_case_name='Case',test_case_execution_id='1',business_identity_required=True)
    config['source_contexts']=contexts
    original=case_working_set.WorkingSetPrefetch.read_buffers
    def count(self,job,**kwargs):
        reads.extend(source['path'] for source in job['batch']['sources'])
        return original(self,job,**kwargs)
    monkeypatch.setattr(case_working_set.WorkingSetPrefetch,'read_buffers',count)
    target,baseline=contexts
    root=tmp_path/'run'
    submitted=tasks.submit_trace_task(root,'external',[target],baseline=[baseline],configuration=config,
        registered_digests=digests,acquisition_metadata=dict(source_contexts=contexts,
            prepared_local_tools=dict(source_kind='version',scopes=[],coverage=[])))
    result=tasks.execute_task(root,submitted['run_id'],execution_workers=workers,defer_retention=True)
    assert result['status']=='completed' and Path(result['artifacts']['report.html']).is_file()
    assert sorted(reads)==sorted([target,baseline]*expected)


@pytest.mark.parametrize('kind',['sys','text'])
def test_window_maps_readonly_input_without_python_preread(tmp_path,monkeypatch,kind):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    if kind=='sys':
        from test_native_window_facts import request
        job=request(tmp_path,True)
    else:
        from test_native_text_window_facts import request
        job=request(tmp_path,True,False)
        def unexpected_exporter(*args):
            pytest.fail('text inputs must not resolve the SYS exporter')
        monkeypatch.setattr('perfsage.trace_streamer.executable',unexpected_exporter)
    sources=job['manifest']['sources']
    paths=[Path(s['path']) for s in sources]
    original=[path.read_bytes() for path in paths]
    config=dict(job['manifest']['config'],frame_fact_window_ms=200,
                codrax={'enabled':False},io_conversion={'enabled':False},trace_streamer={'enabled':False})
    results=[];events=[]
    execute=native_unit.execute
    def unexpected_read(*args,**kwargs):
        pytest.fail('mapped inputs must go directly to native')
    def admit():
        events.append('admit')
        return True
    def compute(request,**kwargs):
        assets=request['input_assets']
        if results:
            assert [Path(a['path']) for a in assets]==paths
            assert all('local_copy_identity' not in a for a in assets)
        else:
            assert all(a['local_copy_identity'] for a in assets)
        raw=execute(request,**kwargs)
        outcome=native_unit.decode_frame_cards(raw,kwargs['cancelled']) if isinstance(raw,bytes) else raw
        results.append(outcome['analysis'])
        return raw
    monkeypatch.setattr(source_preparation,'open',unexpected_read,raising=False)
    monkeypatch.setattr(native_unit,'execute',compute)
    try:
        for name in ('private','borrowed'):
            run=tmp_path/name
            run.mkdir()
            if name=='borrowed':
                for path in paths:path.chmod(0o444)
            events.clear()
            refs=native_execution._execute_jobs(run,[dict(request=job,batch=dict(sources=sources))],
                config,1,nullcontext,lambda:False,resume=False,can_admit=admit)
            assert len(refs)==1
            assert events==['admit']
            assert [path.read_bytes() for path in paths]==original
    finally:
        for path in paths:path.chmod(0o600)
    for result in results:
        assert result['status']=='succeeded'
        for finding in result['findings']:
            for record in (finding,finding.get('result',{})):
                measurements=record.get('resource_context',{}).get('resource_measurements',{})
                measurements.get('runnable_contention',{}).pop('elapsed_ns',None)
    assert results[0]==results[1]


def test_published_input_keeps_lease_and_release_owner(tmp_path):
    path=tmp_path/'published.ftrace'
    path.write_bytes(b'raw')
    planned=dict(source_id='s',acquisition_ref='receipt',format='unverified_trace',
                 status='discovered',path=str(path),sha256='a'*64)
    published=dict(planned,acquired_ref='receipt',format='text_ftrace',status='observed')
    del published['acquisition_ref']
    released=[]
    class Owner:
        def acquire(self,rows,check):
            assert rows==[planned]
            return [published]
        def release(self,rows):
            released.extend(rows)
    owner=Owner()
    assets,acquired=source_preparation.prepare_sources(tmp_path,'unit',[planned],max_trace_bytes=1024,
        event_names=[],trace_conversion={},trace_streamer={},cancelled=lambda:False,
        lifecycle=owner,borrow_local=True)
    assert assets[0]['path']==str(path) and 'local_copy_identity' not in assets[0]
    assert not list(tmp_path.rglob('case-inputs/*'))
    assert not released
    source_preparation.release_sources(tmp_path,dict(unit_id='unit',manifest={},sources=acquired,
        committed=True,release_safe=True),owner)
    assert released==[published] and path.read_bytes()==b'raw'


def test_buffered_read_is_bounded_and_cancellable(tmp_path,monkeypatch):
    path=tmp_path/'large.sys'
    path.write_bytes(b'a'*(9*1024**2))
    asset=dict(path=str(path),status='observed',source_id='target')
    reads=[]
    class Reader:
        def __enter__(self):
            self.stream=path.open('rb',buffering=0)
            return self
        def __exit__(self,*args):self.stream.close()
        def fileno(self):return self.stream.fileno()
        def readinto(self,block):
            reads.append(len(block))
            return self.stream.readinto(block)
    monkeypatch.setattr(source_preparation,'open',lambda *args,**kw:Reader(),raising=False)
    with pytest.raises(native_unit.NativeUnitCancelled):
        source_preparation.read_window_inputs([asset],[asset],reservation=10*1024**2,
            max_trace_bytes=10*1024**2,cancelled=lambda:bool(reads))
    assert reads==[8*1024**2] and asset['status']=='observed'


def test_incomplete_buffered_read_marks_only_the_failed_source(tmp_path,monkeypatch):
    short=tmp_path/'short.sys'
    short.write_bytes(b'123')
    other=tmp_path/'good.sys'
    other.write_bytes(b'456')
    assets=[dict(path=str(p),source_id=p.name,status='observed') for p in (short,other)]
    def opened(path,*args,**kwargs):
        stream=open(path,*args,**kwargs)
        if Path(path).name==short.name:
            stream.seek(0,2)
        return stream
    monkeypatch.setattr(source_preparation,'open',opened,raising=False)
    buffers=source_preparation.read_window_inputs(assets,assets,reservation=16,max_trace_bytes=16,cancelled=lambda:False)
    assert buffers[0] is None and bytes(buffers[1])==b'456'
    assert assets[0]['status']=='failed' and 'short' in assets[0]['error']
    assert assets[1]['status']=='observed'


def test_registered_share_still_has_private_copy(tmp_path):
    from perfsage.source_identity import immutable_identity, fingerprint
    path=tmp_path/'shared.sys'
    path.write_bytes(b'shared')
    row=dict(source_id='s',path=str(path),status='observed',format='openharmony_sys',
             file_identity=immutable_identity(path,'shared',fingerprint(path.stat())))
    path.chmod(0o444)
    try:
        asset,=case_working_set.stage_sources(tmp_path,'unit',[row],lambda _:None,lambda:None,
                                             borrow_local=True)
        assert Path(asset['path'])!=path
        case_working_set.release_batch(tmp_path,'unit',[row],{})
        assert path.read_bytes()==b'shared'
    finally:path.chmod(0o600)


@pytest.mark.parametrize('mode',['mapped','buffered','no_headroom','partial'])
def test_shared_copy_skips_redundant_warm_read_before_compute(tmp_path,monkeypatch,mode):
    import json
    from test_shared_working_prefetch import jobs
    from test_native_execution_n01 import _outcome

    run=tmp_path/'run'
    run.mkdir()
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    planned=jobs(tmp_path/'shared',1,files=2 if mode=='partial' else 1)
    if mode=='partial':
        del planned[0]['batch']['sources'][1]['size_bytes']
    planned[0]['request']['final_frame_results']=True
    config=dict(budgets=dict(max_trace_bytes=1024**2),frame_fact_window_ms=200)
    if mode=='mapped':
        (run/'import.json').write_text(json.dumps(dict(_runtime_storage=dict(window_input_mode=mode))),encoding='utf8')
    else:
        available=0 if mode=='no_headroom' else 4*1024**2
        monkeypatch.setattr(native_execution,'admission_memory_status',
            lambda *_:dict(available_bytes=available,budget_bytes=None))
    copies=[]
    def execute(request,**kwargs):
        paths=[Path(asset['path']) for asset in request['input_assets']]
        if mode=='buffered':
            # A fully admitted same-device shared input is privately buffered
            # without materialising an intermediate file.
            source=Path(planned[0]['batch']['sources'][0]['path'])
            assert paths==[source] and not request['input_assets'][0].get('local_copy_identity')
            assert bytes(kwargs['window_inputs'][0])==source.read_bytes()
        else:
            assert all(asset['local_copy_identity'] for asset in request['input_assets'])
            assert all(path.is_file() for path in paths)
            copies.extend(paths)
        if mode in ('buffered','partial'):
            assert kwargs['window_inputs'][0] is not None
            if mode=='partial':assert kwargs['window_inputs'][1] is None
        else:
            assert 'window_inputs' not in kwargs
        outcome=_outcome(request)
        outcome['analysis'].update(findings=[],frame_result_schema='completed-frame-results/1')
        return outcome
    monkeypatch.setattr(native_unit,'execute',execute)
    for resume in (False,True):
        refs=native_execution._execute_jobs(run,planned,config,1,nullcontext,lambda:False,resume=resume)
        assert refs[0]['frames']==0
    assert len(copies)=={'buffered':0,'partial':2,'mapped':1,'no_headroom':1}[mode]
    assert all(not path.exists() for path in copies)
    assert Path(planned[0]['batch']['sources'][0]['path']).is_file()
