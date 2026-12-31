"""Workbench scopes the review from published measurements and saved finding offsets."""
from contextlib import closing
from copy import deepcopy
import hashlib
import sqlite3
from pathlib import Path
from unittest.mock import patch

from perfsage.vnext.result_store import ResultReader, write_result
from perfsage.workbench import inputs
from perfsage.workbench.report_index import NAME,backfill
from perfsage.workbench.report_query_session import ReportQuerySession
from test_agent_trace_sources import admitted_trace
from test_report_followups import reports
from test_workbench_app import service


def test_seed_and_two_distinct_peers_are_selected_from_same_operation(reports,service,monkeypatch):
    app,_,_,project,job,_,report_path=reports
    store=app.state.store
    rows=[]
    def frame(name,number,lo,runnable,running,*,platform='aosp',side='target',app='app',tid=7,op=1,
              raw=True,wide=False):
        # Real displayed values cover a wider analysis window for some cards.
        scale=1_000_000
        start=lo*scale
        span=20*scale
        scope=dict(application=app,operation_name='scroll',operation_index=op,
            operation_start_us=0,operation_end_us=2_000_000,platform=platform,vsync_id=number)
        marker='receive_vsync' if platform=='harmony' else 'do_frame'
        scope[marker+'_start_ns']=start+(5*scale if wide else 0)
        scope[marker+'_end_ns']=start+span
        values=dict(runnable=runnable*scale,running=running*scale,d=0,io=0,sleep=(20-running-runnable)*scale)
        row=dict(observation_id=name,source_id='src',thread_id=tid,side=side,start_ns=start,end_ns=start+span,
            scope=scope,metric_kind='jank')
        if raw:
            row['workbench_main_states']=dict(target=dict(main_states_ns=values,main_unknown_ns=0))
        else:
            row['frame_card']=dict(target=dict(vsync_id=number,scheduler_accounting='main_thread_time',scheduler_threads=[
                dict(role='main',thread_id=tid,available=True,metrics=[dict(name=k,value=v/scale,unit='ms') for k,v in values.items()])]))
        rows.append(row)
        return row
    seed=frame('seed',1,0,7,9)
    same=deepcopy(seed);same['observation_id']='seed-alias';rows.append(same)
    frame('similar',2,100,5,6)
    frame('contrast',3,200,1,17)
    frame('display-only',4,400,3,14,raw=False,wide=True)
    frame('other-app',5,500,6,5,app='other')
    frame('other-side',6,600,12,5,side='baseline')
    frame('other-thread',7,700,6,5,tid=55)
    frame('other-operation',8,800,6,5,op=2)
    for platform in ('harmony','guest'):
        frame(platform,9,900,6,5,platform=platform)
        frame(platform+'-contrast',10,950,1,12,platform=platform)
    no_hint=frame('no-hint',11,1000,0,3)
    del no_hint['workbench_main_states']
    unbound=frame('other-source',12,1100,15,3)
    unbound['source_id']='unbound'
    unknown=frame('missing-integrity',13,1200,16,2)
    unknown['source_id']='no-integrity'

    path=store.project_dir(project['id'])/'analysis.json'
    _,accepted,_,content=admitted_trace(service)
    digest=hashlib.sha256(content).hexdigest()
    sources=[dict(source_id=name,side=side,sha256=sha,path='private.ftrace',
                  trace_integrity=dict(status='not_reported',issues=[]))
             for name,side,sha in [('src','target',digest),('src','baseline',digest),('unbound','target','b'*64)]]
    sources.append(dict(source_id='no-integrity',side='target',sha256=digest,path='private.ftrace'))
    write_result(path,dict(sources=sources,findings=rows))
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('replay-analysis',job,project['id'],'analysis.json',str(path),'application/json','internal',hashlib.sha256(path.read_bytes()).hexdigest()))
    published=backfill(store,job)
    with closing(sqlite3.connect(published.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as index:
        assert not index.execute("SELECT name FROM sqlite_master WHERE name IN ('frame_callbacks','replay_hints','replay_seed_hint')").fetchall()
        assert not index.execute("SELECT name FROM metadata WHERE name IN ('replay_hints','frame_callbacks')").fetchall()
    def no_scan(*args,**kwargs):raise AssertionError('foreground selection scanned findings')
    monkeypatch.setattr(ResultReader,'iter_findings',no_scan)
    checks=[]
    with closing(ReportQuerySession(store,lambda *args:checks.append(args))) as query:
        assert not query.read(job,'任务没有可用来源',filters=dict(replay_threshold_ns=4_000_000))['observations']
        with store.db(write=True) as db:
            db.execute('UPDATE jobs SET dataset_id=? WHERE id=?',(accepted['id'],job))
        with patch.object(store,'runtime_storage',wraps=store.runtime_storage) as storage, \
             patch.object(inputs,'resolve_relative',wraps=inputs.resolve_relative) as checked:
            result=query.read(job,'调度等待',filters=dict(replay_threshold_ns=4_000_000))
        # One resolver request opens a connection and delegates the settings read to it.
        request, read = storage.call_args_list
        assert request.kwargs == {'db': None}
        assert isinstance(read.kwargs['db'], sqlite3.Connection)
        assert {Path(call.args[1]).name for call in checked.call_args_list}=={report_path.name,path.name,NAME}
        assert (project['id'],'raw_trace.read') in checks
        assert [f['observation_id'] for f in result['observations']]==['seed']
        selection=result['replay_selection']
        assert selection['source_integrity_status']=='not_reported'
        assert selection['seed_measured_ns']==7_000_000 and selection['seed_evidence_ref'].endswith('/runnable')
        assert [(r['role'],r['frame_id'],r['measured_ns']) for r in selection['frames']]==[
            ('similar',2,5_000_000),('contrast',3,1_000_000)]
        filtered=query.read(job,'限定范围',filters=dict(observation_id='seed',replay_threshold_ns=4_000_000,
            start_ns=405_000_000,end_ns=420_000_000))['replay_selection']['frames']
        assert len(filtered)==1
        hint=filtered[0]
        assert hint['rank_runnable_ns']==3_000_000 and hint['measured_ns'] is None and hint['evidence_ref'] is None
        assert hint['start_ns']!=hint['rank_start_ns']
        for platform in ('harmony','guest'):
            peers=query.read(job,'同平台候选',filters=dict(observation_id=platform,replay_threshold_ns=4_000_000))
            assert [(f['observation_id'],f['role']) for f in peers['replay_selection']['frames']]==[
                (platform+'-contrast','contrast')]
        missing=query.read(job,'缺少线索',filters=dict(observation_id='seed',replay_threshold_ns=4_000_000,
            start_ns=1_000_000_000,end_ns=1_030_000_000))['replay_selection']
        assert missing['frames']==[] and missing['reason']
        assert not query.read(job,'阈值更高',filters=dict(replay_threshold_ns=8_000_000))['observations']
