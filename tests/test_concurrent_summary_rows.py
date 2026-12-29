"""Readers shared by platform summaries and publication retain their own rows."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import nullcontext
import json
from threading import Event

import pytest

from perfsage.vnext import completed_frames
from perfsage.vnext.completed_reports import CompletedReportSource
from perfsage.vnext.external_rows import JsonRows
from perfsage.vnext.frame_card_report import CardRecords, PlatformFindings
from test_completed_frames_concurrency import case


@pytest.mark.parametrize('read',['summary_records','frame_group_records','__iter__'])
def test_platform_scan_keeps_live_cursor_during_shard_eviction(tmp_path,read):
    refs=[]
    for i,platform in enumerate(('harmony','guest')):
        request,outcome=case(i)
        for row in outcome['analysis']['findings']:
            row.update(scope=dict(report_platform=platform),frame_card=dict(target={}))
        refs.append(completed_frames.save(tmp_path,request,outcome,nullcontext,lambda:False))
    started=Event()
    with CompletedReportSource(refs,lambda:False,max_connections=1) as source:
        cards=CardRecords(source)
        cards.platform_units={'harmony':[0],'guest':[1]}
        def guest():
            started.set()
            return list(PlatformFindings(cards,'guest').summary_records())
        with ThreadPoolExecutor(max_workers=1) as pool:
            rows=getattr(PlatformFindings(cards,'harmony'),read)()
            first=next(rows)
            future=pool.submit(guest)
            assert started.wait(5)
            # Allow the second shard to evict an unprotected first cursor.
            wait([future],timeout=.2)
            assert [r['observation_id'] for r in (first,*rows)]==['frame-0-0','frame-0-1']
            assert [r['observation_id'] for r in future.result(timeout=5)]==['frame-1-0','frame-1-1']
            assert len(source.connections)==1
    assert not source.connections


@pytest.mark.parametrize('encoded',[False,True])
def test_resume_row_seek_and_read_share_one_position(tmp_path,monkeypatch,encoded):
    first_read=Event()
    release=Event()
    started=Event()
    with JsonRows(directory=tmp_path) as rows:
        rows.append_row({'id':0})
        rows.append_row({'id':1})
        read=rows._file.read
        def pause(size):
            if not first_read.is_set():
                first_read.set()
                assert release.wait(5)
            return read(size)
        monkeypatch.setattr(rows._file,'read',pause)
        def second():
            started.set()
            return rows[1]
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(lambda: json.loads(next(rows.iter_encoded())) if encoded else rows[0])
            try:
                assert first_read.wait(5)
                other=pool.submit(second)
                assert started.wait(5)
                wait([other],timeout=.2)
            finally:
                release.set()
            assert first.result(timeout=5)=={'id':0}
            assert other.result(timeout=5)=={'id':1}


def test_sealed_resume_keeps_pooled_evidence_during_concurrent_first_scan(tmp_path):
    from perfsage.vnext.result_store import PreviewRows, ResultReader
    from perfsage.vnext.result_writer import write_frame_preview
    from test_result_store import fixture
    path=tmp_path/'analysis.json'
    result=fixture()
    for i,row in enumerate(result['findings']):
        row['scope']=dict(report_platform='guest' if i else 'harmony')
    write_frame_preview(path,result)
    preview=ResultReader(path)
    preview.verify_frame_payload()
    rows=PreviewRows(preview)
    indexing=Event()
    release=Event()
    started=Event()
    class Paths(list):
        def __iter__(self):
            if not indexing.is_set():
                indexing.set()
                assert release.wait(5)
            return super().__iter__()
    index=rows.reader._record_index()
    index['paths']=Paths(index['paths'])
    def read_guest():
        started.set()
        return list(PlatformFindings(rows,'guest').summary_records())
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(list,PlatformFindings(rows,'harmony').summary_records())
        try:
            assert indexing.wait(5)
            other=pool.submit(read_guest)
            assert started.wait(5)
            wait([other],timeout=.2)
        finally:
            release.set()
        assert first.result(timeout=5)==result['findings'][:1]
        assert other.result(timeout=5)==result['findings'][1:]
    rows.close()
