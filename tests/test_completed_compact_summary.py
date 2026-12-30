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


def test_terminal_card_reuse_preserves_order_paths_and_overflow(tmp_path,monkeypatch):
    from perfsage.vnext.result_store import ResultReader,write_result
    req,out=sample(tmp_path,True)
    frame=out['analysis']['findings'][0]['frame_card']['target']
    frame['blocking_chain']=[dict(thread_name='worker',thread_id=7,
        root_cause=dict(status='supported',io_detail=dict(file='cached.db',ino=23,dev='8:1')))]
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with CompletedReportSource([ref],lambda:False) as source:
        source.io_paths=InodePaths(req['manifest']['sources'],lambda:False)
        db,_,_=source._read_header(0)
        size=db.execute('SELECT length(data) FROM frame_result ORDER BY ordinal LIMIT 1').fetchone()[0]
        monkeypatch.setattr(frame_card_report,'_RENDER_CARD_BYTES',size+256)
        packed={}
        rows=frame_card_report.CardRecords(source).publication_rows(packed)
        path=tmp_path/'analysis.json'
        write_result(path,dict(out['analysis'],findings=rows))
        assert list(packed)==[0]
        reader=ResultReader(path)
        positions=[2,0,1,0]
        expected=list(frame_card_report.SavedFrameCards(reader,positions=positions))
        calls=[]
        read=reader.finding_at
        def fetch(position):
            calls.append(position)
            return read(position)
        monkeypatch.setattr(reader,'finding_at',fetch)
        actual=list(frame_card_report.SavedFrameCards(reader,positions=positions,packed=packed))
        assert actual==expected
        assert calls==[2,1]


@pytest.mark.parametrize('blocker',[False,True])
def test_summary_without_names_only_projects_blocking_chains(tmp_path,monkeypatch,blocker):
    req,out=sample(tmp_path,True)
    frame=out['analysis']['findings'][0]['frame_card']['target']
    frame['frame_analysis']={'source':'original'}
    if blocker:
        frame['blocking_chain']=[dict(thread_name='worker',thread_id=7,
            root_cause=dict(status='supported',io_detail=dict(file='cached.db',ino=23,dev='8:1')))]
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with CompletedReportSource([ref],lambda:False) as source:
        paths=source.io_paths=InodePaths(req['manifest']['sources'],lambda:False)
        project=paths.project_for_summary
        visited=[]
        def traced(row):
            visited.append(row['observation_id'])
            return project(row)
        monkeypatch.setattr(paths,'project_for_summary',traced)
        rows=list(source.iter_records(0,summary=True))
    assert visited==(['f0'] if blocker else [])
    page=rows[0]['frame_card']
    assert 'trace_evidence' not in page
    assert page['target']['frame_analysis']==frame['frame_analysis']
    if blocker:
        obj,=page['target']['io_objects']
        assert (obj['file'],obj['thread_id'])==('cached.db',7)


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
            assert source.collect_inode_requests(0)==({},0)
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
            assert source.collect_inode_requests(0)==({},len(rows))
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


def test_deferred_chart_identity_keeps_live_projection(tmp_path,monkeypatch):
    req,out=sample(tmp_path,True)
    chart=out['analysis']['findings'][0]['frame_card']['trace_evidence']['target']
    chart['evidence_events']=[dict(label='dev 8:1 ino 22')]
    out['analysis']['findings'][-1]['io_path_requests']=[
        dict(source_id='s',raw_identity=dict(dev='8:1',ino=23))]
    visited=[]
    collect=InodePaths.collect_row
    def track(paths,row):
        visited.append(row['observation_id'])
        return collect(paths,row)
    monkeypatch.setattr(InodePaths,'collect_row',track)
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    assert visited==['f0','f2']
    with CompletedReportSource([ref],lambda:False) as source:
        db,_,_=source._read_header(0)
        db.set_authorizer(lambda action,table,*args:sqlite3.SQLITE_DENY if table=='frame_result' else sqlite3.SQLITE_OK)
        requests,count=source.collect_inode_requests(0)
        assert count==0
        paths=InodePaths(req['manifest']['sources'],lambda:False)
        paths.merge_requests(requests)
        assert paths.wanted[str(tmp_path/'map.json')]=={('8:1','22'),('8:1','23')}
    with closing(sqlite3.connect(ref['path'])) as db,db:
        db.execute("UPDATE case_summary_v1 SET data=x'00'")
    with CompletedReportSource([ref],lambda:False) as source:
        with pytest.raises(NativeUnitRejected,match='checksum mismatch'):source.collect_inode_requests(0)
    with closing(sqlite3.connect(ref['path'])) as db,db:
        db.execute('DROP TABLE case_summary_v1')
    with CompletedReportSource([ref],lambda:False) as source:
        legacy,count=source.collect_inode_requests(0)
        assert count==3 and legacy['s']==set(requests['s'])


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
        assert source.collect_inode_requests(0)==({},0)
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


def test_mixed_compressed_and_legacy_cards_keep_digest_and_projections(tmp_path):
    req,out=sample(tmp_path)
    rows=out['analysis']['findings']
    rows[0]['frame_card']['target']['frame_analysis']={'source':'原始证据'}
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with closing(sqlite3.connect(ref['path'])) as db:
        packed,digest=db.execute('SELECT data,digest FROM frame_result WHERE ordinal=0').fetchone()
        raw=completed_frames._encode(rows[0])
        assert isinstance(packed,bytes) and len(packed)<len(raw.encode('utf8'))//2
        assert completed_frames._digest(raw)==digest
        db.execute('UPDATE frame_result SET data=? WHERE ordinal=1',(completed_frames._encode(rows[1]),))
        db.commit()
    assert completed_frames.load(tmp_path,req,tokens='none')[0]==out
    with CompletedReportSource([ref],lambda:False) as source:
        assert source.read(0,['findings'])['findings']==rows
        assert list(source.iter_records(0))==rows
        summary=list(source.iter_records(0,summary=True))
        assert all('trace_evidence' not in row['frame_card'] for row in summary)
        assert summary[0]['frame_card']['target']['frame_analysis']=={'source':'原始证据'}


@pytest.mark.parametrize('bad', ['truncated','replaced'])
def test_bad_compressed_card_rejected_on_resume_and_publication(tmp_path,bad):
    req,out=sample(tmp_path)
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with closing(sqlite3.connect(ref['path'])) as db:
        first,second=[row[0] for row in db.execute('SELECT data FROM frame_result ORDER BY ordinal LIMIT 2')]
        db.execute('UPDATE frame_result SET data=? WHERE ordinal=0',(first[:-1] if bad=='truncated' else second,))
        db.commit()
    error='corrupt compressed' if bad=='truncated' else 'checksum mismatch'
    with pytest.raises(NativeUnitRejected,match=error):
        completed_frames.load(tmp_path,req)
    with CompletedReportSource([ref],lambda:False) as source:
        with pytest.raises(NativeUnitRejected,match=error):
            next(source.iter_records(0,summary=True))


def test_inode_index_restores_each_side_against_its_own_map(tmp_path):
    req,out=sample(tmp_path,True)
    sources=req['manifest']['sources']
    sources.append(dict(source_id='other',io_map_file=str(tmp_path/'other.json'),io_map_prepared=True))
    for name in ('map','other'):
        (tmp_path/(name+'.json')).write_text('{"8:1":{"42":"/data/'+name+'"}}')
    page=out['analysis']['findings'][0]['frame_card']
    page['baseline']=dict(source_id='other')
    for side in ('target','baseline'):
        page['trace_evidence'].setdefault(side,{})['evidence_events']=[dict(label='dev 8:1 ino 42')]
    ref=completed_frames.save(tmp_path,req,out,nullcontext,lambda:False)
    with CompletedReportSource([ref],lambda:False) as source:
        requests,count=source.collect_inode_requests(0)
        assert not count and set(requests)=={'s','other'}
        paths=InodePaths(sources,lambda:False)
        paths.merge_requests(requests)
        paths.load()
        source.io_paths=paths
        evidence=next(source.iter_records(0))['frame_card']['trace_evidence']
        assert evidence['target']['evidence_events'][0]['label']=='/data/map'
        assert evidence['baseline']['evidence_events'][0]['label']=='/data/other'
    assert completed_frames.load(tmp_path,req,tokens='none')[0]==out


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
