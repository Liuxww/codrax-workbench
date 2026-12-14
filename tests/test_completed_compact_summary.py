"""Committed summaries drive inventory and grouping without loading evidence graphs."""
from contextlib import closing, nullcontext
import sqlite3

import pytest

from perfsage.native_unit import NativeUnitCancelled, NativeUnitRejected
from perfsage.vnext import completed_frames, frame_card_report
from perfsage.vnext.completed_reports import CompletedReportSource
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.frame_problem_index import problem_record
from perfsage.vnext.inode_paths import InodePaths


def sample(tmp_path, deferred=False):
    sources=[dict(source_id='s',io_map_deferred=deferred,io_map_file=str(tmp_path/'map.json'))]
    req=dict(unit_identity='unit',analysis_fingerprint='fp',implementation={},
             manifest=dict(sources=sources),frame_cards_only=True)
    rows=[]
    for number,(side,metric) in enumerate([('target','jank'),('baseline','jank'),('baseline','jank_reference')]):
        cause=dict(root_cause_id='function_load',thread_id=9,root_cause_scope='frame_thread',
                   status='supported',impact_duration_ns=15123456,root_cause='layout',
                   function_detail=dict(name='layout',exclusive_running_ns=15123456))
        page=dict(frame_key='f'+str(number),target=dict(analysis_results=[cause]),
                  trace_evidence=dict(target=dict(tracks=[dict(name='track',events=['detail']*32768)])))
        rows.append(dict(observation_id=page['frame_key'],side=side,metric_kind=metric,count=1,
                         source_id='s',thread_id=9,frame_result_complete=True,frame_card=page))
    value=dict(analysis_fingerprint='fp',unit_identity='unit',receipt=dict(source_identities=[]),
               analysis=dict(status='succeeded',frame_card_schema=SCHEMA,
                             frame_result_schema='completed-frame-results/1',findings=rows))
    return req,value


@pytest.mark.parametrize('deferred',[False,True])
def test_compact_aggregate_never_selects_full_records(tmp_path,deferred):
    req,out=sample(tmp_path,deferred)
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    rows=out['analysis']['findings']
    with CompletedReportSource([ref],lambda:False) as source:
        db,_,_=source._read_header(0)
        plan=list(db.execute('EXPLAIN QUERY PLAN SELECT observation,data,digest FROM frame_result '
                             'WHERE identity=? ORDER BY ordinal',(ref['request_identity'],)))
        assert any('frame_result_order' in row[3] for row in plan)
        assert not any('TEMP B-TREE' in row[3] for row in plan)
        def authorize(action,table,*args):
            return sqlite3.SQLITE_DENY if table=='frame_result' else sqlite3.SQLITE_OK
        db.set_authorizer(authorize)
        if deferred:
            assert not source.needs_inode_scan(0)
            source.io_paths=InodePaths(req['manifest']['sources'],lambda:False)
        indexed=frame_card_report._project_case(source,0)
        assert [r['_problem_record'] for r in indexed[1] if '_problem_record' in r]==[
            problem_record(row) for row in rows[:2]]
        assert list(indexed[2])==['f1']
        db.set_authorizer(None)
        assert list(source.iter_records(0))==rows
    assert completed_frames.reference(tmp_path,req,out)==ref
    with closing(sqlite3.connect(ref['path'])) as db,db:
        db.execute('DROP TABLE case_summary_v1')
    with CompletedReportSource([ref],lambda:False) as source:
        if deferred:
            assert source.needs_inode_scan(0)
            source.io_paths=InodePaths(req['manifest']['sources'],lambda:False)
        assert frame_card_report._project_case(source,0)==indexed


@pytest.mark.parametrize('vsync,metrics',[(37,{}),(None,{}),(12,{'vsync_id':9})])
def test_agent_dispatch_matches_full_cards_without_reading_graphs(tmp_path,vsync,metrics):
    from perfsage.vnext.trace_frame_analysis import frame_groups
    req,out=sample(tmp_path)
    rows=out['analysis']['findings']
    rows[0].update(scope=dict(report_platform='guest',vsync_id=99,application='app',operation_name='op'),
                   frame_metrics=metrics)
    if vsync is not None:rows[0]['frame_card']['target']['vsync_id']=vsync
    expected=frame_groups(dict(findings=rows))
    assert expected[0]['target_frames']['f0']['vsync_id']==metrics.get('vsync_id',vsync)
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with CompletedReportSource([ref],lambda:False) as source:
        db,_,_=source._read_header(0)
        db.set_authorizer(lambda action,table,*args:sqlite3.SQLITE_DENY if table=='frame_result' else sqlite3.SQLITE_OK)
        records=frame_card_report.CardRecords(source)
        assert frame_groups(dict(findings=records))==expected
        assert frame_groups(dict(findings=frame_card_report.PlatformFindings(records,'guest')))==expected
        assert frame_groups(dict(findings=frame_card_report.PlatformFindings(records,'harmony')))==[]
        assert 'vsync_id' not in frame_card_report._project_case(source,0)[1][0]['frame_card']['target']


def test_deferred_chart_identity_keeps_live_projection(tmp_path):
    req,out=sample(tmp_path,True)
    chart=out['analysis']['findings'][0]['frame_card']['trace_evidence']['target']
    chart['evidence_events']=[dict(label='dev 8:1 ino 22')]
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with CompletedReportSource([ref],lambda:False) as source:
        assert source.needs_inode_scan(0)
        paths=InodePaths(req['manifest']['sources'],lambda:False)
        for row in source.iter_records(0,summary=True,io_marks=True):paths.collect_row(row)
        assert paths.wanted[str(tmp_path/'map.json')]=={('8:1','22')}


@pytest.mark.parametrize('maps',[False,True])
def test_summary_projects_blockers_without_traversing_unused_details(tmp_path,monkeypatch,maps,caplog):
    from perfsage.vnext.completed_reports import case_summary
    req,out=sample(tmp_path,True)
    sources=req['manifest']['sources']
    if not maps:
        del sources[0]['io_map_file']
        sources[0]['io_map_files']=[]
    rows=out['analysis']['findings']
    page=rows[0]['frame_card']
    page['target']['frame_analysis']=dict(events=[dict(value='target')])
    page['baseline']=dict(frame_analysis=dict(events=[dict(value='baseline')]))
    page['target']['analysis_results'][0]['blocking_chain']=[
        dict(thread_id=42,thread_name='worker',root_cause=dict(status='supported',
             io_detail=dict(file='/data/blocker',dev='8:1',ino=23)))]
    paths=InodePaths(sources,lambda:False)
    expected=[case_summary(paths.project(row)) for row in rows]
    assert expected[0]['frame_card']['target']['analysis_results'][0]['io_objects'][0]['thread_id']==42
    project=InodePaths.project
    def check_view(self,row):
        view=row['frame_card']
        assert 'trace_evidence' not in view
        assert all('frame_analysis' not in (view.get(side) or {}) for side in ('target','baseline'))
        return project(self,row)
    with monkeypatch.context() as patch:
        if not maps:
            patch.setattr(InodePaths,'collect_row',lambda *args:pytest.fail('no map inventory to collect'))
        patch.setattr(InodePaths,'project',check_view)
        ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with CompletedReportSource([ref],lambda:False) as source:
        assert not source.needs_inode_scan(0)
        assert list(source.iter_records(0))==rows
        source.io_paths=paths
        _,saved=source.read_case(0,['status'])
        assert list(saved)==expected
    assert page['target']['frame_analysis']['events'] and page['trace_evidence']['target']
    message=next(r.getMessage() for r in caplog.records if r.getMessage().startswith('stage=completed_frames_projection '))
    fields=dict(part.split('=',1) for part in message.split())
    assert fields['has_maps']==str(maps)
    for stage in ('raw_encode','collect','project','summary','pack'):
        assert float(fields[stage+'_s'])>=0 and float(fields[stage+'_thread_cpu_s'])>=0
    if not maps:assert float(fields['collect_s'])==0


def test_summary_integrity_and_cancel(tmp_path):
    req,out=sample(tmp_path)
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    stop=False
    with CompletedReportSource([ref],lambda:stop) as source:
        _,rows=source.read_case(0,['status'])
        assert next(rows)['observation_id']=='f0'
        stop=True
        with pytest.raises(NativeUnitCancelled):next(rows)
    with closing(sqlite3.connect(ref['path'])) as db,db:
        db.execute("UPDATE case_summary_v1 SET data=x'00'")
    with CompletedReportSource([ref],lambda:False) as source:
        with pytest.raises(NativeUnitRejected,match='summary checksum mismatch'):
            frame_card_report._project_case(source,0)
        assert list(source.iter_records(0))==out['analysis']['findings']


def test_replacement_cancellation_invalidates_old_summary(tmp_path,monkeypatch):
    req,out=sample(tmp_path)
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    monkeypatch.setattr(completed_frames,'_BATCH_ROWS',1)
    insert=completed_frames._commit_rows
    stop=False
    def insert_first_batch(*args):
        nonlocal stop
        times=insert(*args)
        stop=True
        return times
    monkeypatch.setattr(completed_frames,'_commit_rows',insert_first_batch)
    first=out['analysis']['findings'][0]
    first['thread_id']=21
    with pytest.raises(NativeUnitCancelled):
        completed_frames.save(tmp_path,req,out,nullcontext,lambda:stop)
    with CompletedReportSource([ref],lambda:False) as source:
        _,records=source.read_case(0,['status'])
        assert next(records)['_problem_record']==problem_record(first)
