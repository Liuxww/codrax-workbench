"""Completed results survive cancellation without dependency continuations."""
from contextlib import contextmanager, nullcontext
import json
import sqlite3
import pytest

from perfsage.native_unit import NativeUnitCancelled, NativeUnitRejected
from perfsage.vnext import completed_frames


def request():
    return dict(unit_identity='unit',analysis_fingerprint='analysis-v1',attempt='attempt',
                implementation={'artifact_sha256':'native-v1'},manifest={'sources':[],'config':{}},
                final_frame_results=True)


def outcome():
    return dict(schema='native-analysis-unit-result/1',unit_identity='unit',analysis_fingerprint='analysis-v1',analysis=dict(
        frame_result_schema='completed-frame-results/1',execution_status='succeeded',
        findings=[dict(observation_id='frame-'+str(i),frame_result_complete=True,
                       primary_conclusion={'mechanism':'unknown','status':'insufficient'}) for i in range(3)]),
        receipt={'source_identities':[]},continuation={})


def test_complete_results_replay_in_original_order(tmp_path):
    value=outcome()
    ref=completed_frames.save(tmp_path,request(),value,nullcontext,lambda:False)
    loaded,frames=completed_frames.load(tmp_path,request())
    assert loaded==value
    assert frames==value['analysis']['findings']
    assert ref['frames']==3 and ref['reusable']
    assert not (tmp_path/'native-unit-checkpoints').exists()


def test_completed_unit_replay_skips_acquisition_and_native_analysis(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution
    config={'budgets':{'max_trace_bytes':1024}}
    req=dict(request(),kind='trace',continuation={})
    req['manifest']=dict(req['manifest'],run_id='completed-replay',config=config)
    value=outcome()
    completed_frames.save(tmp_path,req,value,nullcontext,lambda:False)
    def forbidden(*args,**kwargs):
        raise AssertionError('completed unit must not acquire sources or analyze again')
    monkeypatch.setattr(native_execution,'prepare_sources',forbidden)
    monkeypatch.setattr(native_execution.native_unit,'execute',forbidden)
    replayed=[]
    refs=native_execution._execute_jobs(tmp_path,[dict(batch={'sources':[]},request=req)],
        config,1,nullcontext,lambda:False,resume=True,parallel=False,
        on_unit=lambda job,result:replayed.append(result))
    assert replayed==[value]
    assert len(refs)==1 and refs[0]['schema']=='completed-frame-result-reference/1'
    assert not (tmp_path/'native-unit-checkpoints').exists()


def test_cancellation_preserves_only_committed_frames(tmp_path,monkeypatch):
    monkeypatch.setattr(completed_frames,'_BATCH_ROWS',1)
    committed=[];commit=completed_frames._commit_rows
    def observed(*args):
        value=commit(*args);committed.append(True);return value
    monkeypatch.setattr(completed_frames,'_commit_rows',observed)
    with pytest.raises(NativeUnitCancelled):
        completed_frames.save(tmp_path,request(),outcome(),nullcontext,lambda:bool(committed))
    loaded,frames=completed_frames.load(tmp_path,request())
    assert loaded is None
    assert [row['observation_id'] for row in frames]==['frame-0']
    completed_frames.save(tmp_path,request(),outcome(),nullcontext,lambda:False)
    assert completed_frames.load(tmp_path,request())[0]==outcome()


def test_rule_identity_change_does_not_reuse_old_conclusions(tmp_path):
    completed_frames.save(tmp_path,request(),outcome(),nullcontext,lambda:False)
    changed=dict(request(),implementation={'artifact_sha256':'native-v2'})
    assert completed_frames.load(tmp_path,changed)==(None,[])


def test_corrupt_conclusion_cannot_be_reused(tmp_path):
    completed_frames.save(tmp_path,request(),outcome(),nullcontext,lambda:False)
    with sqlite3.connect(completed_frames.database_path(tmp_path,request())) as db:
        db.execute("UPDATE frame_result SET data='{}' WHERE observation='frame-0'")
    with pytest.raises(NativeUnitRejected,match='checksum'):
        completed_frames.load(tmp_path,request())


def test_unfinished_frame_is_not_marked_complete_by_a_partial_conclusion(tmp_path):
    value=outcome();value['analysis']['findings'][1]['frame_result_complete']=False
    ref=completed_frames.save(tmp_path,request(),value,nullcontext,lambda:False)
    loaded,frames=completed_frames.load(tmp_path,request())
    assert loaded is None and not ref['reusable']
    assert [row['observation_id'] for row in frames]==['frame-0','frame-2']


def test_report_can_display_unfinished_frame_without_reusing_it(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from perfsage.vnext import completed_reports
    CompletedReportSource=completed_reports.CompletedReportSource
    value=outcome();value['unit_identity']='unit'
    value['analysis']['findings'][1]['frame_result_complete']=False
    completed_frames.save(tmp_path,request(),value,nullcontext,lambda:False)
    ref=completed_frames.committed_reference(tmp_path,request())
    with CompletedReportSource([ref],lambda:False) as source:
        assert source.read(0,['findings'])['findings']==value['analysis']['findings']
        parsed_headers=[]
        def parse(data):
            row=json.loads(data)
            if 'frame_order' in row:parsed_headers.append(row['frame_order'])
            return row
        monkeypatch.setattr(completed_reports,'json',SimpleNamespace(loads=parse))
        meta,rows=source.read_case(0,['execution_status'])
        assert meta=={'execution_status':'succeeded'}
        assert list(rows)==value['analysis']['findings']
        assert len(parsed_headers)==1
        with sqlite3.connect(completed_frames.database_path(tmp_path,request())) as db:
            db.execute("UPDATE frame_result SET data='{}' WHERE observation='frame-0'")
    with CompletedReportSource([ref],lambda:False) as source,pytest.raises(NativeUnitRejected,match='checksum'):
        _,rows=source.read_case(0,['status'])
        list(rows)


def test_report_reader_cancellation_closes_connections(tmp_path):
    from perfsage.vnext.completed_reports import CompletedReportSource
    value=outcome();value['unit_identity']='unit'
    ref=completed_frames.save(tmp_path,request(),value,nullcontext,lambda:False)
    stopped=[False]
    reader=CompletedReportSource([ref],lambda:stopped[0])
    with pytest.raises(NativeUnitCancelled),reader:
        reader.read(0,['findings']);stopped[0]=True
        reader.read(0,['findings'])
    assert not reader.connections


@pytest.mark.parametrize('long_path',[False,True])
@pytest.mark.parametrize('corrupt',[None,'frame','header'])
def test_completed_readers_keep_checksums_and_readonly_contract_on_long_paths(tmp_path,long_path,corrupt):
    from pathlib import Path
    from contextlib import closing
    from perfsage.vnext.completed_reports import CompletedReportSource
    from perfsage.stage_cache_vnext import _native_path
    run=tmp_path/'目录 % #'
    if long_path:
        while len(str(completed_frames.database_path(run,request())))<285:
            run=run/('nested-'+'x'*24)
    ref=completed_frames.save(run,request(),outcome(),nullcontext,lambda:False)
    path=Path(ref['path'])
    assert completed_frames.load(run,request())[0]==outcome()
    assert completed_frames.committed_reference(run,request())['header_sha256']==ref['header_sha256']
    with CompletedReportSource([ref],lambda:False) as source:
        assert source.read(0,['findings'])['findings']==outcome()['analysis']['findings']
        assert list(source.iter_records(0))==outcome()['analysis']['findings']
    assert not source.connections
    # The URI must keep its read-only option, including encoded %/# characters.
    with closing(sqlite3.connect(completed_frames._read_uri(path),uri=True)) as db:
        with pytest.raises(sqlite3.OperationalError,match='readonly'):
            db.execute('DELETE FROM completed_unit')
    if corrupt:
        with closing(sqlite3.connect(_native_path(path))) as db, db:
            table='frame_result' if corrupt=='frame' else 'completed_unit'
            db.execute('UPDATE '+table+" SET data='{}'")
        with pytest.raises(NativeUnitRejected,match='checksum'):
            completed_frames.load(run,request())
        with CompletedReportSource([ref],lambda:False) as source:
            with pytest.raises(NativeUnitRejected,match='checksum'):
                source.read(0,['findings'])
        assert not source.connections
    renamed=path.with_suffix('.released')
    Path(_native_path(path)).rename(_native_path(renamed))
    Path(_native_path(renamed)).rename(_native_path(path))
    assert not list(run.rglob('*.tmp'))
