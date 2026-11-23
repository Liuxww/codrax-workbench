"""Execution boundaries, publication-before-cleanup and external input safety."""
from pathlib import Path
import re
import pytest

from perfsage.vnext import engine, native_execution
from perfsage import native_unit
from perfsage.vnext.case_working_set import stage_sources, release_batch












def test_copy_preserves_import_identity_and_detects_missing_local_copy(tmp_path):
    from perfsage.source_identity import immutable_identity,fingerprint
    original=tmp_path/'external'/'case_123'/'hitrace'/'one.ftrace'
    original.parent.mkdir(parents=True);original.write_bytes(b'original')
    identity=immutable_identity(original,'version',fingerprint(original.stat()))
    source=dict(path=str(original),source_id='one',sha256=identity['key'],file_identity=identity,
        status='discovered',side='target')
    run=tmp_path/'run';run.mkdir()
    staged=stage_sources(run,'batch',[source],engine._source_snapshot_error,lambda:None)[0]
    assert staged['sha256']==source['sha256'] and staged['case_directory']==str(original.parent.parent)
    assert engine._source_snapshot_error(staged) is None
    Path(staged['path']).unlink()
    assert engine._source_snapshot_error(staged)
    release_batch(run,'batch',[source],{'cache_scope':'run'})
    assert original.read_bytes()==b'original'


@pytest.mark.parametrize('readable',[True,False])
def test_shared_copy_opens_original_once(tmp_path,monkeypatch,readable):
    from perfsage.source_identity import immutable_identity,fingerprint
    from perfsage.stage_cache_vnext import _native_path
    original=tmp_path/'source.ftrace'
    original.write_bytes(b'registered')
    identity=immutable_identity(original,'shared',fingerprint(original.stat()))
    original.write_bytes(b'updated shared trace')
    source=dict(path=str(original),source_id='one',sha256=identity['key'],file_identity=identity,status='observed')
    run=tmp_path/'run'
    run.mkdir()
    opens=[]
    path_open=Path.open

    def observe(path,mode='r',*args,**kwargs):
        if path in (original,Path(_native_path(original))):
            opens.append(mode)
            if not readable:raise PermissionError('copy input denied')
        return path_open(path,mode,*args,**kwargs)

    monkeypatch.setattr(Path,'open',observe)
    row=stage_sources(run,'batch',[source],engine._source_snapshot_error,lambda:None)[0]
    assert opens==['rb']
    assert row['sha256']==identity['key']
    if readable:
        assert Path(row['path']).read_bytes()==b'updated shared trace'
    else:
        assert row['status']=='failed' and 'copy input denied' in row['error']
        assert not list(run.rglob('*.copying'))


def test_batch_copy_checks_only_owned_subtree_and_ancestry(tmp_path,monkeypatch):
    import hashlib
    from perfsage.vnext import case_working_set
    original=tmp_path/'external';original.mkdir()
    run=tmp_path/'run';run.mkdir()
    existing=run/'case-inputs'/'older';existing.mkdir(parents=True)
    (existing/'prior.ftrace').write_bytes(b'prior')
    sources=[]
    for i in range(24):
        path=original/('%d.ftrace'%i);path.write_bytes(b'original')
        sources.append(dict(path=str(path),source_id=str(i),status='observed',
                            sha256=hashlib.sha256(b'original').hexdigest()))
    checks=[];owned=case_working_set._owned_files
    def check(root,target):
        paths=owned(root,target);checks.append((target,len(paths)));return paths
    monkeypatch.setattr(case_working_set,'_owned_files',check)
    copied=stage_sources(run,'batch',sources,lambda source:None,lambda:None)
    from perfsage.stage_cache_vnext import _native_path
    assert checks[0][0]==Path(_native_path(run/'case-inputs'/'batch'))
    assert [target for target,_ in checks[1:]]==[Path(_native_path(run/'case-inputs'/'batch'/str(i))) for i in range(24)]
    assert sum(size for _,size in checks[1:])==24
    assert all(Path(row['path']).read_bytes()==b'original' for row in copied)
    assert all(row['sha256']==sources[i]['sha256'] for i,row in enumerate(copied))
    release_batch(run,'batch',copied,{'cache_scope':'run'})
    assert all(Path(row['path']).read_bytes()==b'original' for row in sources)
    assert (existing/'prior.ftrace').read_bytes()==b'prior'


@pytest.mark.parametrize('link_location',['older','batch/current'])
def test_copy_preflight_rejects_external_links_before_writing(tmp_path,link_location):
    external=tmp_path/'external';external.mkdir()
    original=external/'original.ftrace';original.write_bytes(b'original')
    run=tmp_path/'run';run.mkdir()
    link=run/'case-inputs'/link_location;link.parent.mkdir(parents=True)
    try:link.symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('directory symlinks unavailable')
    source=dict(path=str(original),source_id='current',status='observed')
    with pytest.raises(ValueError,match='external link'):
        stage_sources(run,'batch',[source],lambda source:None,lambda:None)
    assert original.read_bytes()==b'original'
    assert not (external/'original.ftrace.copying').exists()




def test_same_basename_cannot_admit_other_execution_metrics(tmp_path):
    from perfsage.vnext.case_batches import batch_metrics
    source=dict(source_id='one',side='target',path=str(tmp_path/'case_1'/'hitrace'/'capture.ftrace'))
    records=[dict(metric_id=str(i),side='target',scope=dict(test_case_name='case',test_case_execution_id=str(i)),
                  locations=[dict(trace_id='capture.ftrace')]) for i in (1,2)]
    assert batch_metrics(records,[source])==records[:1]


def test_shared_metric_index_preserves_occurrences_identity_and_exact_scope(tmp_path,monkeypatch):
    from perfsage.vnext import metric_locations
    from perfsage.vnext.case_batches import batch_metrics
    source=dict(source_id='one',side='target',path=str(tmp_path/'case_1'/'hitrace'/'capture.ftrace'))
    record=dict(metric_id='one',side='target',scope=dict(test_case_name='case',test_case_execution_id='1'),
                locations=[dict(trace_id='capture.ftrace')])
    other=dict(metric_id='other',side='target',scope=dict(test_case_name='case',test_case_execution_id='2'),
               locations=[dict(trace_id='capture.ftrace')])
    records=[record,other,record]
    expected=batch_metrics(records,[source])
    index=metric_locations.MetricLocationIndex(records)
    def unexpected(*args):raise AssertionError('reconstructed shared metric index')
    monkeypatch.setattr(metric_locations,'MetricLocationIndex',unexpected)
    actual=batch_metrics(records,[source],index=index)
    assert actual==expected==[record,record]
    assert actual[0] is record and actual[1] is record










