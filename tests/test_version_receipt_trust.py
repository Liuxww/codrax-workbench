"""Published version Trace receipts replace repeated content reads."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_workbench_inputs import environment
from test_version_trace_receipts import selection
from test_native_unit_sources_production import TRACE
from perfsage.workbench import version_transfer
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from perfsage.vnext import importer, source_snapshot, case_working_set


def test_verified_download_scan_reuses_digest_and_still_selects_parser(tmp_path,monkeypatch):
    path=tmp_path/'received.ftrace';path.write_text(TRACE,encoding='utf-8')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    def forbidden(*args):raise AssertionError('download scan reread full contents')
    monkeypatch.setattr(importer,'digest',forbidden)
    owner=SimpleNamespace(request={'configuration':{}})
    source=VersionSourceLifecycle._scan(owner,path,'target',verified_sha256=digest)
    assert source['sha256']==digest and source['format']=='text_ftrace' and source['status']=='observed'
    with pytest.raises(AssertionError,match='reread'):
        importer.scan([path])


def test_cached_analysis_download_does_not_hash_or_reject_modified_file(environment,monkeypatch):
    store,job,request=selection(environment)
    data=TRACE.encode();calls=[]
    def transfer(message,sink,cancelled):calls.append(True);sink.write(data)
    provider=SimpleNamespace(settings={},transfer=transfer)
    group=dict(selection_id='selection',side='target',snapshot_id='snapshot',version_id='v')
    item=dict(id='trusted',name='trace.ftrace',kind='trace',size=len(data),revision='r',sha256=hashlib.sha256(data).hexdigest())
    def acquire(analysis=True):
        return version_transfer.acquire_item(store,job,dict(id='version',creator='user'),request,
            provider,group,item,'context','trace',lambda:False,version_trace=analysis)
    asset=acquire();Path(asset['storage_path']).write_bytes(data+b'changed')
    def forbidden(*args):raise AssertionError('cached download rehashed')
    monkeypatch.setattr(version_transfer,'_hash',forbidden)
    assert acquire()['id']==asset['id'] and len(calls)==1
    with pytest.raises(AssertionError,match='rehashed'):
        # Legacy mutable/non-analysis intake keeps its original content checks.
        Path(asset['storage_path']).write_bytes(data)
        acquire(False)


def test_published_trace_copy_skips_revalidation_and_content_hash(tmp_path,monkeypatch):
    original=tmp_path/'received.ftrace';original.write_bytes(b'received bytes')
    digest=hashlib.sha256(original.read_bytes()).hexdigest()
    source=dict(source_id='s',path=str(original),status='observed',format='text_ftrace',sha256=digest,acquired_ref='published')
    original.write_bytes(b'changed after publication')
    assert source_snapshot._source_snapshot_error(source) is None
    ordinary=dict(source);ordinary.pop('acquired_ref')
    assert source_snapshot._source_snapshot_error(ordinary) is not None
    def forbidden(*args):raise AssertionError('published bytes were checked again')
    sha=hashlib.sha256
    def metadata_only(*args,**kwargs):
        if not args:raise AssertionError('copy allocated a content hasher')
        return sha(*args,**kwargs)
    monkeypatch.setattr(hashlib,'sha256',metadata_only)
    run=tmp_path/'run';run.mkdir()
    copied=case_working_set.stage_sources(run,'unit',[source],forbidden,lambda:None)[0]
    assert copied['status']=='observed' and Path(copied['path']).read_bytes()==b'changed after publication'
    assert copied['sha256']==digest


def test_missing_published_trace_still_reports_copy_failure(tmp_path):
    run=tmp_path/'run';run.mkdir()
    source=dict(source_id='s',path=str(tmp_path/'missing.sys'),status='observed',acquired_ref='published')
    row=case_working_set.stage_sources(run,'unit',[source],lambda source:None,lambda:None)[0]
    assert row['status']=='failed'
    assert not list(run.rglob('*.copying'))


def test_200_verified_trace_descriptors_never_call_full_file_digest(tmp_path,monkeypatch):
    payload=TRACE.encode();digest=hashlib.sha256(payload).hexdigest();paths=[]
    for i in range(200):
        path=tmp_path/f'{i}.ftrace';path.write_bytes(payload);paths.append(str(path))
    def forbidden(*args):raise AssertionError('verified file was fully hashed')
    monkeypatch.setattr(importer,'digest',forbidden)
    rows=importer.scan(paths,workers=8,verified_sha256=dict.fromkeys(paths,digest))
    assert len(rows)==200 and all(row.sha256==digest and row.status=='observed' for row in rows)


@pytest.mark.parametrize('unit_download',[False,True])
def test_real_native_trusted_copy_matches_previous_hashed_copy(tmp_path,unit_download):
    import shutil
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.source_preparation import prepare_sources
    from test_sys_native_facts import capture, events
    path=capture(tmp_path/'trace.sys',events())
    source=dict(source_id='s',path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                status='observed',side='target',format='openharmony_sys')
    config=load_configuration();config['trace_streamer']={'enabled':False}
    request=_request(dict(run_id='run',config=config,sources=[source],metrics=[],local_scopes=[]),
                     'unit','fp',native_unit.implementation_identity())
    run=tmp_path/'run';run.mkdir()
    def analyze(row):
        assets,_=prepare_sources(run,'unit',[row],max_trace_bytes=1024*1024,event_names=[],
            trace_conversion=None,trace_streamer=None,cancelled=lambda:False)
        return native_unit.execute(dict(request,input_assets=assets))['analysis']
    baseline=analyze(source)
    assert baseline['sources'][0]['status']=='observed'
    case_working_set.remove_owned(run,run/'case-inputs/unit')
    cache=run/'native-facts';cache.resolve().relative_to(tmp_path.resolve())
    if cache.exists():shutil.rmtree(cache)
    assert analyze(dict(source,acquired_ref='published-receipt',unit_download=unit_download))==baseline
    assert bool(list(run.rglob('case-inputs/*')))==(not unit_download)
