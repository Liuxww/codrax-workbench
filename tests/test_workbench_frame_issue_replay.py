import hashlib
import json
import sqlite3
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_issue_receipt import KIND, validate_receipt
from perfsage.vnext.result_store import ResultReader, write_result
from perfsage.workbench import codrax_inquiry, frame_issue_replay
from perfsage.workbench.report_index import backfill
from test_codrax_inquiry import investigation, invoke
from test_workbench_app import service


def test_auto_replay_chooses_seed_similar_and_control_from_report(investigation,monkeypatch):
    case=investigation
    path=case['analysis']
    content=ResultReader(path).read()
    template=content['findings'].pop()
    content['sources'][0]['trace_integrity']=dict(status='not_reported')
    for offset,wait in enumerate((5_000_000,4_000_000,500_000)):
        row=deepcopy(template)
        start=1_001_000_000+offset*40_000_000
        row.update(observation_id=f'observation-{500+offset}',start_ns=start,end_ns=start+30_000_000)
        row['scope'].update(platform='aosp',operation_start_us=800000,operation_end_us=1240000,vsync_id=500+offset,
            do_frame_start_ns=start,do_frame_end_ns=row['end_ns'])
        row['workbench_main_states']=dict(target=dict(main_unknown_ns=0,main_states_ns=dict(
            running=30_000_000-wait,runnable=wait,sleep=0,io=0,d=0)))
        content['findings'].append(row)
    write_result(path,content)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
            (hashlib.sha256(path.read_bytes()).hexdigest(),case['job']))
    backfill(case['store'],case['job'])
    calls=[]
    native_execute=native_unit.execute
    def scan(request,*,cancelled):
        assert 'path' not in request['source'] and 'frame_issue_replay' not in request
        assert request['frame_issue_sample']['evidence_input']=='saved_callback_measurement'
        calls.append(request['frame_issue_sample']['frames'][0]['frame_id'])
        return native_execute(request,cancelled=cancelled)
    monkeypatch.setattr(codrax_inquiry,'_execute',lambda *a,**kw:pytest.fail('report replay launched Codrax'))
    monkeypatch.setattr(codrax_inquiry,'_export_trace',lambda *a,**kw:pytest.fail('report replay exported a clip'))
    monkeypatch.setattr(native_unit,'execute',scan)
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',lambda *args:pytest.fail('replay called model routing'))
    result=invoke(case,'自动复查调度等待')
    assert result.status_code==200,result.text
    payload=result.json()
    assert '确认达到阈值 1 帧，低于阈值 1 帧，证据不足 0 帧' in payload['reply']
    evidence=payload['replay_evidence']
    assert 'replay_id' not in payload and str(case['trace']) not in json.dumps(evidence)
    assert [f['role'] for f in evidence['batch']['frames']]==['similar','contrast']
    assert evidence['receipt']['seed']['frame_id']==500 and evidence['receipt']['measured_ns']==5_000_000
    assert 'report_sha256=' in evidence['receipt']['evidence_ref'] and 'observation-500#' in evidence['receipt']['evidence_ref']
    assert calls==[500,501,502]
    with case['store'].db() as db:
        assert not frame_issue_replay.has_replay_history(db)
    missing=case['client'].get(f"/api/workbench/v1/jobs/{case['job']}/frame-issue-replays/replay-missing")
    assert missing.status_code==404


def test_report_measurement_and_read_only_legacy_replay():
    target=dict(frame=dict(frame_id=9,tid=7,start_ns=10,end_ns=100),source_id='s',source_version='v',platform='aosp')
    request=dict(target=target,replay_rule=dict(kind=KIND,threshold_ns=40))
    selection=dict(source_integrity_status='complete',seed_measured_ns=40,seed_evidence_ref='obs#metric',frames=[],reason='无样本')
    source=dict(source_identity=dict(kind='content_sha256',key='v'),asset_id='asset1',dataset_id='set1',fingerprint=[1]*5)
    prepared=dict(replay_request=request,replay_selection=selection,frame=dict(side='target',observation_id='obs'),
                  source=source,report=dict(sha256='sha1'))
    receipt=frame_issue_replay.report_seed_receipt(prepared,lambda:False)
    assert receipt['status']=='confirmed' and receipt['evidence_ref']=='s@v#report_sha256=sha1,fact=obs#metric'
    for changes,status in [(dict(seed_measured_ns=39),'excluded'),(dict(seed_measured_ns=None),'insufficient'),
                           (dict(source_integrity_status='loss_observed'),'insufficient')]:
        changed=dict(prepared,replay_selection=dict(selection,**changes))
        assert frame_issue_replay.report_seed_receipt(changed,lambda:False)['status']==status
    batch=dict(schema='workbench-frame-sample/1',selection_reason='无样本',frames=[],confirmed=0,excluded=0,insufficient=0)
    data=dict(asset_id='asset1',source_identity=source['source_identity'],batch=batch)
    db=sqlite3.connect(':memory:')
    try:
        db.row_factory=sqlite3.Row
        store=SimpleNamespace(db=lambda:db)
        assert frame_issue_replay.saved_receipt(store,'u','j',prepared)==(None,None,None)
        db.execute('CREATE TABLE assets(id,project_id,available)')
        db.execute("INSERT INTO assets VALUES('asset1','p',1)")
        db.execute('CREATE TABLE frame_issue_replays(id,owner,job_id,observation_id,report_sha256,receipt,result)')
        db.execute('INSERT INTO frame_issue_replays VALUES(?,?,?,?,?,?,?)',('old','u','j','obs','sha1',json.dumps(receipt),json.dumps(data)))
        db.execute('CREATE TABLE datasets(id,manifest)')
        entry=dict(asset_id='asset1',sha256='v',fingerprint=source['fingerprint'])
        db.execute('INSERT INTO datasets VALUES(?,?)',('set1',json.dumps(dict(entries=[entry]))))
        db.execute('PRAGMA query_only=ON')
        assert frame_issue_replay.saved_receipt(store,'u','j',prepared)==(receipt,batch,'old')
        assert frame_issue_replay.saved_receipt(store,'other','j',prepared)==(None,None,None)
        stale=dict(prepared,source=dict(source,fingerprint=[2]*5))
        assert frame_issue_replay.saved_receipt(store,'u','j',stale)==(None,None,None)
        from perfsage.source_identity import fingerprint
        source=dict(source,path=__file__,fingerprint=fingerprint(Path(__file__).stat()))
        candidates=[]
        for number,wait,role in [(10,40,'similar'),(11,1,'contrast')]:
            candidates.append(dict(frame_id=number,thread_id=7,start_ns=100*number,end_ns=100*number+90,
                observation_id=f'obs-{number}',side='target',platform='aosp',source_id='s',source_integrity_status='complete',
                role=role,selection_reason='按调度等待选帧',rank_runnable_ns=wait,measured_ns=wait,evidence_ref=f'obs-{number}#metric'))
        prepared=dict(prepared,source=source,replay_selection=dict(selection,frames=candidates),sample_clips={})
        grants=[]
        result=frame_issue_replay.scan_and_reply(store,lambda:{'id':'u'},lambda project,cap:grants.append(cap),
            dict(project_id='p',request='{}'),prepared,receipt,lambda:False)
        assert set(result)=={'reply','replay_evidence'}
        batch=result['replay_evidence']['batch']
        assert (batch['confirmed'],batch['excluded'],batch['insufficient'])==(1,1,0)
        assert 'runnable_intervals_ns' not in batch['frames'][0] and 'raw_trace.read' in grants
        assert db.execute('SELECT COUNT(*) FROM frame_issue_replays').fetchone()[0]==1
    finally:
        db.close()


def test_only_missing_candidate_gets_a_bounded_clip_plan():
    start,end=13_770_791_709_000,13_770_912_707_000
    frame=dict(frame_id=900001,thread_id=17267,start_ns=start,end_ns=end,source_id='s',side='target',
        platform='guest',role='similar',selection_reason='报告调度等待',rank_runnable_ns=1_000_000,
        source_integrity_status='complete',observation_id='obs1',measured_ns=None)
    selection=dict(reason='',frames=[frame])
    prepared=dict(replay_selection=selection,replay_request=dict(target=dict(frame=dict(start_ns=start-1,end_ns=end-1))))
    receipt=dict(kind=KIND,threshold_ns=1_000_000,seed=dict(platform='guest',source_version='v'))
    assert frame_issue_replay.needs_candidate_clip(frame)
    for change in (dict(measured_ns=0),dict(previous_measurement={'status':'excluded'}),
                   dict(source_integrity_status='loss_observed'),dict(end_ns=start+700_000_000)):
        assert not frame_issue_replay.needs_candidate_clip(dict(frame,**change))
    directory=Path('unused-in-memory')
    seed_window,=frame_issue_replay.clip_plan(prepared,directory,True)
    assert prepared['sample_clips']['obs1']==seed_window and seed_window[0].name=='frame-context.ftrace'
    prepared['sample_clips']={}
    candidate,=frame_issue_replay.clip_plan(prepared,directory,False)
    assert candidate[0].name=='candidate-0.ftrace' and candidate[2]-candidate[1]<=1_000_000_000
    assert not frame_issue_replay.clip_plan(prepared,directory,False)
    assert frame_issue_replay.review_samples(prepared,receipt,lambda:False)['insufficient']==1


def test_insufficient_anchor_does_not_dispatch(investigation,monkeypatch):
    monkeypatch.setattr(codrax_inquiry,'_execute',lambda *a,**kw:pytest.fail('no callback was saved'))
    reply=invoke(investigation,'复判调度等待 4 ms，vsync ID 500')
    assert reply.status_code == 200 and 'replay_id' not in reply.json()
    assert '种子' in reply.json()['reply']


def test_offline_evidence_must_match_callback_and_fit_within_it():
    frame=dict(tid=7,frame_id=9,start_ns=10,end_ns=100)
    handoff=dict(target=dict(frame=frame,source_id='s',source_version='v',platform='aosp'),
                 replay_rule=dict(kind=KIND,threshold_ns=40))
    seed=dict(thread_id=7,frame_id=9,start_ns=10,end_ns=100,source_id='s',source_version='v',platform='aosp')
    receipt=dict(schema='frame-issue-replay/1',seed=seed,kind=KIND,threshold_ns=40,status='confirmed',
                 measured_ns=40,evidence_ref='s@v#frame_id=9,tid=7,window_ns=10-100,main.runnable')
    assert validate_receipt(receipt,handoff)==receipt
    for changed in (dict(measured_ns=91),dict(seed=dict(seed,end_ns=99)),dict(evidence_ref='private-path')):
        with pytest.raises(ValueError):
            validate_receipt(dict(receipt,**changed),handoff)
