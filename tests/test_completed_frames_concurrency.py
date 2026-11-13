"""SQLite bootstrap must obey the same publication exclusion as row writes."""
from concurrent.futures import ProcessPoolExecutor,ThreadPoolExecutor,TimeoutError
from contextlib import closing
from multiprocessing import get_context
from threading import Barrier,Event
import sqlite3

import pytest

from perfsage.native_unit import NativeUnitCancelled
from perfsage.vnext import completed_frames as frames
from perfsage.vnext.task_publication import PublicationGate


def case(index):
    request=dict(unit_identity=f'unit-{index}',analysis_fingerprint='fingerprint',implementation={})
    outcome=dict(schema='native-analysis-unit-result/1',unit_identity=request['unit_identity'],
        analysis_fingerprint=request['analysis_fingerprint'],analysis=dict(status='succeeded',
            frame_result_schema='completed-frame-results/1',findings=[dict(
                observation_id=f'frame-{index}-{part}',frame_result_complete=True,
                conclusion=f'kept-{index}-{part}') for part in range(2)]),
        receipt=dict(source_identities=[]))
    return request,outcome


@pytest.mark.parametrize('cancel',[False,True])
def test_initialization_waits_for_unit_writer_and_checks_cancellation(tmp_path,monkeypatch,cancel):
    request,outcome=case(0);path=frames.database_path(tmp_path,request)
    path.parent.mkdir();gate=PublicationGate(tmp_path,'completed-frames',filename=path.stem+'.lock')
    publication=PublicationGate(tmp_path,'run')
    connected=Event();cancelled=Event();connect=sqlite3.connect
    with closing(connect(path)) as reader:
        reader.execute('CREATE TABLE existing(value)');reader.commit()
        reader.execute('BEGIN');reader.execute('SELECT * FROM existing').fetchall()
        def observed(*args,**kwargs):
            # Make an out-of-gate SQLite access fail immediately instead of
            # hiding it behind the production connection's busy timeout.
            kwargs['timeout']=0
            db=connect(*args,**kwargs);connected.set();return db
        monkeypatch.setattr(frames.sqlite3,'connect',observed)
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                with gate.hold():
                    future=pool.submit(frames.save,tmp_path,request,outcome,publication.hold,cancelled.is_set)
                    # Initialization cannot even open SQLite before taking its
                    # own unit writer gate; unrelated units use other gates.
                    with pytest.raises(TimeoutError):future.result(timeout=.2)
                    assert not connected.is_set()
                    if cancel:cancelled.set()
                    reader.rollback()
            finally:reader.rollback()
            if cancel:
                with pytest.raises(NativeUnitCancelled):future.result(timeout=5)
            else:
                assert future.result(timeout=5)['reusable']
        if cancel:
            assert reader.execute("SELECT name FROM sqlite_master WHERE name='completed_unit'").fetchone() is None
        else:assert frames.load(tmp_path,request)[0]==outcome


def test_32_writers_initialize_safely_and_replay_every_unit(tmp_path):
    gate=PublicationGate(tmp_path,'run');start=Barrier(32);cases=[case(index) for index in range(32)]
    def save(pair):
        start.wait(timeout=10)
        return frames.save(tmp_path,*pair,gate.hold,lambda:False)
    with ThreadPoolExecutor(max_workers=32) as pool:references=list(pool.map(save,cases))
    assert len(references)==32 and all(ref['reusable'] for ref in references)
    assert len(list((tmp_path/'completed-frames').glob('*.sqlite')))==32
    for ref in references:
        with closing(sqlite3.connect(ref['path'])) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
            assert db.execute('PRAGMA journal_mode').fetchone()==('wal',)
            assert db.execute('SELECT COUNT(*) FROM completed_unit').fetchone()==(1,)
            assert db.execute('SELECT COUNT(*) FROM frame_result').fetchone()==(2,)
    for request,outcome in cases:
        saved,rows=frames.load(tmp_path,request)
        assert saved==outcome and rows==outcome['analysis']['findings']


def test_saved_wal_reader_can_remain_open_during_other_unit_writes(tmp_path):
    gate=PublicationGate(tmp_path,'run');first=case(0)
    frames.save(tmp_path,*first,gate.hold,lambda:False)
    with closing(sqlite3.connect(frames.database_path(tmp_path,first[0]))) as reader:
        reader.execute('BEGIN');before=reader.execute('SELECT data,digest FROM frame_result ORDER BY ordinal').fetchall()
        with ThreadPoolExecutor(max_workers=8) as pool:
            references=list(pool.map(lambda index:frames.save(tmp_path,*case(index),gate.hold,lambda:False),range(1,9)))
        assert len(references)==8
        assert reader.execute('SELECT data,digest FROM frame_result ORDER BY ordinal').fetchall()==before
    assert frames.load(tmp_path,first[0])[0]==first[1]


def _save_process_batch(run,first):
    gate=PublicationGate(run,'run')
    return [frames.save(run,*case(index),gate.hold,lambda:False) for index in range(first,first+8)]


def test_processes_share_publication_exclusion_and_preserve_all_units(tmp_path):
    with ProcessPoolExecutor(max_workers=4,mp_context=get_context('spawn')) as pool:
        futures=[pool.submit(_save_process_batch,tmp_path,index) for index in range(0,32,8)]
        references=[ref for future in futures for ref in future.result(timeout=30)]
    assert len(references)==32
    for index in range(32):
        request,outcome=case(index)
        assert frames.load(tmp_path,request)[0]==outcome
    for ref in references:
        with closing(sqlite3.connect(ref['path'])) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
