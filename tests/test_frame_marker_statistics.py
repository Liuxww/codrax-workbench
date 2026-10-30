from perfsage.frame_marker_statistics import FrameMarkerStatistics, rarity_weights
import sqlite3
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from threading import Barrier

import pytest


def rows(n=40):
    return [dict(app_name='app', process_name='app', trace_path_id='trace', thread_id=1,
                 kernel_time=i*20000, _behavior_profile={'draw': {}, **({'translationX': {}} if i==2 else {})}) for i in range(n)]


def test_presence_not_invocations_and_retry_deduplication(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    frames=rows()
    frames[0]['_behavior_profile']['draw']={'count':100}
    store.observe(frames)
    before=store.snapshot(frames)
    store.observe(frames)
    assert store.snapshot(frames)==before
    assert before[('app','main')]['draw']==40
    assert before[('app','main')]['translationX']==1
    weights=rarity_weights(frames,before)[('app','main')]
    assert weights['draw']==0 and weights['translationX']>.5


def test_history_suppresses_common_marker_in_small_new_population(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    store.observe(rows())
    assert rarity_weights(rows(2),store.snapshot(rows(2)))[('app','main')]['draw']==0


def test_snapshots_close_connections(tmp_path, monkeypatch):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    store.observe(rows())
    original=sqlite3.connect
    connections=[]
    def connect(*args, **kwargs):
        con=original(*args, **kwargs)
        connections.append(con)
        return con
    monkeypatch.setattr(sqlite3,'connect',connect)
    store.snapshot(rows())
    store.snapshot_applications(['app'])
    store.snapshot_for_matching()
    for con in connections:
        with pytest.raises(sqlite3.ProgrammingError,match='closed'):
            con.execute('SELECT 1')


def test_observe_does_not_wait_for_reader(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    store.observe(rows())
    reader=sqlite3.connect(str(store.path))
    try:
        reader.execute('BEGIN')
        reader.execute('SELECT * FROM counts').fetchall()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(store.observe,rows(41))
            future.result(timeout=3)
        # The reader still owns the old consistent snapshot.
        assert dict(reader.execute("SELECT name,n FROM counts WHERE app='app' AND role='main'"))['']==40
    finally:
        reader.close()
    assert store.snapshot(rows())[('app','main')]['']==81


def test_43_concurrent_writers_preserve_counts_and_retry_deduplication(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    barrier=Barrier(43)
    def observe(index):
        frames=rows(index+1)
        barrier.wait(timeout=10)
        store.observe(frames)
        store.observe(frames)
    with ThreadPoolExecutor(max_workers=43) as pool:
        list(pool.map(observe,range(43)))
    history=store.snapshot(rows())[('app','main')]
    assert history['']==history['draw']==sum(range(1,44))
    assert history['translationX']==41


def _process_observe(arguments):
    path, index=arguments
    store=FrameMarkerStatistics(path)
    for count in range(index*10+1,index*10+11):
        store.observe(rows(count))
        store.observe(rows(count))


def test_multiple_worker_processes(tmp_path):
    path=tmp_path/'stats.sqlite'
    with ProcessPoolExecutor(max_workers=4) as pool:
        list(pool.map(_process_observe,[(path,index) for index in range(4)]))
    assert FrameMarkerStatistics(path).snapshot(rows())[('app','main')]['']==sum(range(1,41))


def test_failed_batch_rolls_back_receipt_and_counts(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    con=store.connect()
    try:
        con.execute("CREATE TRIGGER reject_counts BEFORE INSERT ON counts BEGIN SELECT RAISE(ABORT,'test write failure'); END")
        con.commit()
    finally:
        con.close()
    with pytest.raises(sqlite3.IntegrityError,match='test write failure'):
        store.observe(rows())
    con=store.connect()
    try:
        assert con.execute('SELECT COUNT(*) FROM batches').fetchone()[0]==0
        assert con.execute('SELECT COUNT(*) FROM counts').fetchone()[0]==0
        con.execute('DROP TRIGGER reject_counts')
        con.commit()
    finally:
        con.close()
    store.observe(rows())
    assert store.snapshot(rows())[('app','main')]['']==40


def test_compact_task_flush_preserves_per_unit_counts_and_deduplication(tmp_path):
    sequential=FrameMarkerStatistics(tmp_path/'sequential.sqlite')
    batched=FrameMarkerStatistics(tmp_path/'batched.sqlite')
    pending={}
    for frames in (rows(12),rows(40),rows(12)):
        sequential.observe(frames)
        for prepared in batched.prepare(frames):pending[prepared[0]]=prepared
    assert not batched.path.exists()
    batched.observe_prepared(list(pending.values()))
    assert sequential.snapshot_for_matching()==batched.snapshot_for_matching()
