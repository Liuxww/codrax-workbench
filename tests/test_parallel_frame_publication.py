"""Bounded final-card readers preserve business results and resource ownership."""
import copy
import shutil
from contextlib import nullcontext
from threading import Barrier,Event,Lock,Thread
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import completed_frames,frame_card_report as report
from perfsage.vnext.frame_card_records import prepare
from test_completed_batch_reports import case
from test_native_frame_matching_m02 import actual_m02_candidate


@pytest.fixture
def saved(tmp_path):
    requests=[case(tmp_path/name,name) for name in ('first','second','third','fourth')]
    refs=[]
    for request in requests:
        request.update(final_frame_results=True,frame_cards_only=True)
        outcome=prepare(native_unit.execute(request),request['manifest'])
        refs.append(completed_frames.save(tmp_path,request,outcome,nullcontext,lambda:False))
    manifest=copy.deepcopy(requests[0]['manifest'])
    manifest['sources']=[source for request in requests for source in request['manifest']['sources']]
    return manifest,refs,requests[0]['implementation']


def materialize(saved,workers):
    manifest,refs,implementation=saved
    value=report.compose(manifest,refs,'batch-fingerprint',implementation,cancelled=lambda:False,workers=workers)
    rows=value.pop('findings')
    try:value['findings']=list(rows)
    finally:rows.close()
    return value


def test_parallel_completed_cards_keep_every_field_and_statistic(saved):
    expected=materialize(saved,1)
    assert expected['frame_problem_index']['observations'] == sum(
        1 for row in expected['findings']
        if row.get('frame_card') and row['metric_kind']=='jank' and row.get('count',1)>0)
    assert all('_problem_record' not in row for row in expected['findings'])
    assert materialize(saved,4)==expected
    assert materialize(saved,32)==expected


def test_legacy_inode_collection_overlaps_and_closes_readers(saved,monkeypatch):
    manifest,refs,_=saved
    for item in manifest['sources']:item['io_map_deferred']=True
    expected=materialize(saved,1)
    gate=Barrier(2)
    readers=[]
    collect=report.CompletedReportSource.collect_inode_requests
    def overlap(self,index,progress):
        readers.append(self)
        if index<2:gate.wait(timeout=10)
        keys,count=collect(self,index,progress)
        assert count==refs[index]['frames']
        return keys,count
    monkeypatch.setattr(report.CompletedReportSource,'collect_inode_requests',overlap)
    actual=materialize(saved,2)
    for result in (actual,expected):result['inode_path_extraction'].pop('elapsed_ms')
    assert actual==expected
    assert len(set(readers))==2 and all(not reader.connections for reader in readers)


def test_version_inventory_projected_from_all_completed_cards(saved):
    saved[0]['config']['workbench_agent_policy']='version-goal/10'
    result=materialize(saved,4)
    directory=result['overview']['version_problem_groups']
    assert directory['assigned']+directory['unassigned']==result['frame_problem_index']['observations']>0
    assert materialize(saved,1)['overview']['version_problem_groups']==directory


def test_readers_overlap_with_bounded_pending_results_and_ordered_release(monkeypatch):
    gate=Barrier(2);lock=Lock();started=[];readers=[];validated=[]
    class Reader:
        def __init__(self,*args,**kwargs):self.closed=False;readers.append(self)
        def __exit__(self,*args):self.closed=True
    def project(source,index):
        with lock:started.append(index)
        if index<2:gate.wait(timeout=5)
        return index,[]
    monkeypatch.setattr(report,'CompletedReportSource',Reader)
    monkeypatch.setattr(report,'_project_case',project)
    with report._case_projections(SimpleNamespace(io_paths=None),list(range(8)),2,lambda:False,validated.append) as values:
        first=next(values)
        assert first==(0,[])
        assert validated==[0,1] and set(started)<={0,1}
        assert [first]+list(values)==[(index,[]) for index in range(8)]
    assert readers and all(reader.closed for reader in readers)


def test_later_validation_error_cannot_replace_earlier_checksum_failure(monkeypatch):
    readers=[]
    class Reader:
        def __init__(self,*args,**kwargs):self.closed=False;readers.append(self)
        def __exit__(self,*args):self.closed=True
    def project(source,index):raise native_unit.NativeUnitRejected('earlier checksum')
    def validate(index):
        if index==1:raise ValueError('later invalid reference')
    monkeypatch.setattr(report,'CompletedReportSource',Reader)
    monkeypatch.setattr(report,'_project_case',project)
    with pytest.raises(native_unit.NativeUnitRejected,match='earlier checksum'):
        with report._case_projections(SimpleNamespace(io_paths=None),[0,1],2,lambda:False,validate) as values:list(values)
    assert all(reader.closed for reader in readers)


def test_parallel_read_failure_closes_every_database(saved,monkeypatch):
    readers=[];read=report.CompletedReportSource.read_case
    def fail(self,index,fields):
        readers.append(self)
        read(self,index,fields)
        raise native_unit.NativeUnitCancelled('cancelled after database open')
    monkeypatch.setattr(report.CompletedReportSource,'read_case',fail)
    with pytest.raises(native_unit.NativeUnitCancelled,match='database open'):materialize(saved,4)
    assert readers and all(not reader.connections for reader in readers)


def test_cancellation_stops_active_readers_and_drains_before_close(monkeypatch):
    started=Event();cancelled=Event();readers=[]
    class Reader:
        def __init__(self,refs,stopped,**kwargs):self.stopped=stopped;self.active=False;self.closed=False;readers.append(self)
        def __exit__(self,*args):
            assert not self.active
            self.closed=True
    def project(source,index):
        source.active=True;started.set()
        try:
            assert cancelled.wait(5)
            if source.stopped():raise native_unit.NativeUnitCancelled('active read cancelled')
            return index,[]
        finally:source.active=False
    def cancel():
        if started.wait(5):cancelled.set()
    monkeypatch.setattr(report,'CompletedReportSource',Reader)
    monkeypatch.setattr(report,'_project_case',project)
    controller=Thread(target=cancel);controller.start()
    try:
        with pytest.raises(native_unit.NativeUnitCancelled):
            with report._case_projections(SimpleNamespace(io_paths=None),list(range(20)),2,cancelled.is_set,lambda ref:None) as values:list(values)
    finally:cancelled.set();controller.join(6)
    assert not controller.is_alive() and readers and all(reader.closed for reader in readers)


def test_private_reader_does_not_retain_previous_database_shards(saved,tmp_path):
    _,refs,_=saved
    refs=copy.deepcopy(refs)
    for index,ref in enumerate(refs):
        destination=tmp_path/f'card-shard-{index}.sqlite'
        shutil.copyfile(ref['path'],destination)
        ref['path']=str(destination)
    with report.CompletedReportSource(refs,lambda:False,max_connections=1) as source:
        for index,ref in enumerate(refs):
            assert list(source.iter_records(index,summary=True))
            assert list(source.connections)==[str(tmp_path.joinpath(ref['path']).resolve())]
    assert not source.connections


@pytest.mark.parametrize('workers',[0,-1,True,1.5])
def test_invalid_publication_allocation_is_rejected(workers):
    with pytest.raises(ValueError,match='positive integer'):
        with report._case_projections(None,[],workers,lambda:False,lambda ref:None):pass
