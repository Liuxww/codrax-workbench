"""Task suffix + explicit saved VSYNC must work for a multi-frame Trace."""
from copy import deepcopy
import hashlib
import json

import pytest

from perfsage.vnext.result_store import read_result, write_result
from perfsage.workbench.report_index import backfill
from test_codrax_inquiry import investigation
from test_workbench_app import service


def test_eight_digit_vsync_is_not_another_task_suffix():
    from perfsage.workbench.agent_frame_scope import requested_vsync, without_vsync_ids, select_report
    job='job-'+'a'*24+'12ab56ef'
    other='job-'+'b'*24+'87654321'
    message='请用codrax agent深入分析任务12ab56ef，原始vsync id为87654321的这一帧，解释他的问题，不要创建或者重跑任务'
    assert requested_vsync(message)==87654321
    assert select_report(without_vsync_ids(message),dict(jobs=[dict(id=job),dict(id=other)]))['job_id']==job


@pytest.mark.parametrize('missing', ['digest', 'thread_id', 'end_ns', 'conflict', 'recoverable'])
def test_suffix_frame_requires_verified_saved_scope(investigation,missing,caplog):
    case=investigation
    value=read_result(case['analysis'])
    source=value['sources'][0]
    frame=value['findings'][0]
    if missing in ('digest','recoverable'):
        digest=source.pop('sha256')
        if missing=='recoverable':
            frame.update(frame_result_complete=True,completion_source_sha256=digest)
    elif missing=='conflict':
        frame.update(frame_result_complete=True,completion_source_sha256=source['sha256'])
        value['sources'].append(dict(source,sha256='0'*64))
    else:
        frame.pop(missing)
    write_result(case['analysis'],value)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(),case['job']))
    backfill(case['store'],case['job'])
    message=f"请用 codrax agent 深入分析报告 {case['job'][-8:]} 的 VSYNC 500"
    response=case['client'].post('/api/workbench/v1/chat?stream=false',headers=case['headers'],json=dict(message=message))
    assert response.status_code==200,response.text
    if missing=='recoverable':
        assert case['record'].exists(),response.text
        call=json.loads(case['record'].read_text('utf-8').splitlines()[0])
        handoff=json.loads(call['prompt'].rsplit('\n',1)[1])
        assert handoff['trace']['identity']==dict(kind='content_sha256',key=digest)
        assert handoff['frame']['vsync_id']==500
    else:
        assert not case['record'].exists()
        reply=response.json()['reply']
        assert f"stage=frame_binding status=insufficient job_suffix={case['job'][-8:]} vsync_id=500" in caplog.text
        assert '500' in reply
        assert ('线程' in reply)==(missing=='thread_id')
        assert ('时间窗' in reply)==(missing=='end_ns')
        assert ('Trace 身份' in reply)==(missing in ('digest','conflict'))


def compact_frames(case):
    value=read_result(case['analysis'])
    first=value['findings'][0]
    rows=[]
    for number in (500,501):
        row={key:first[key] for key in ('source_id','thread_id','side','metric_kind')}
        row.update(observation_id=f'observation-{number}',start_ns=1000000000+(number-500)*40000000,
                   end_ns=1040000000+(number-500)*40000000,scope=dict(application='synthetic',platform='harmony'))
        row['frame_card']=dict(frame_key=row['observation_id'],app_name='synthetic',target=dict(
            vsync_id=number,frame_display_name=f'ReceiveVsync {number}',platform='harmony',scheduler_states=[]))
        rows.append(row)
    value['findings']=rows
    write_result(case['analysis'],value)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(),case['job']))


def test_final_report_card_id_reaches_cli_without_analysis(investigation):
    from perfsage.workbench.report_query_session import ReportQuerySession
    case=investigation
    compact_frames(case)
    backfill(case['store'],case['job'])
    query=ReportQuerySession(case['store'],lambda *args:None)
    try:
        result=query.read(case['job'],'原始vsync id为500',filters=dict(vsync_id=500))
        assert [row['vsync_id'] for row in result.get('observations',[])]==[500]
    finally:query.close()
    originals={p:p.read_bytes() for p in (case['analysis'],case['report'],case['trace'])}
    message=f"请用codrax agent深入分析任务{case['job'][-8:]}，原始vsync id为500的这一帧，解释他的问题，不要创建或者重跑任务"
    response=case['client'].post('/api/workbench/v1/chat?stream=false',headers=case['headers'],json=dict(message=message))
    assert response.status_code==200,response.text
    call=json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff=json.loads(call['prompt'].rsplit('\n',1)[1])
    assert handoff['report']['job_id']==case['job'] and handoff['frame']['vsync_id']==500
    assert handoff['frame']['thread_id']==123
    assert handoff['frame_window_seconds']==dict(time_start=1.0,time_end=1.04)
    assert (handoff['frame']['start_ns'],handoff['frame']['end_ns'])==(1000000000,1040000000)
    assert originals=={p:p.read_bytes() for p in originals}


def test_legacy_index_upgrades_without_initialization_or_trace_reads(investigation,monkeypatch,capsys):
    from pathlib import Path
    from perfsage.vnext import frame_card_records
    from perfsage.workbench import report_index
    from perfsage.workbench.report_query_session import ReportQuerySession
    from perfsage.workbench.cli import main
    case=investigation
    compact_frames(case)
    with monkeypatch.context() as patch:
        patch.setattr(frame_card_records,'display_row',lambda value:value['completed_result_payload'])
        patch.setattr(report_index,'FRAME_CARD_IDENTITY','legacy-without-final-card-ids')
        backfill(case['store'],case['job'])
    query=ReportQuerySession(case['store'],lambda *args:None)
    try:
        assert query.read(case['job'],'原始vsync id为500',filters=dict(vsync_id=500))['status']=='index_upgrade_required'
    finally:query.close()
    originals={p:p.read_bytes() for p in (case['analysis'],case['report'],case['trace'])}
    with case['store'].db() as db:jobs=[tuple(row) for row in db.execute('SELECT * FROM jobs')]
    original_open=Path.open
    def no_trace(self,*args,**kwargs):
        if self==case['trace']:pytest.fail('query index upgrade read raw Trace')
        return original_open(self,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(type(case['store']),'initialize',lambda *args,**kwargs:pytest.fail('offline index upgrade initialized/recovered tasks'))
        patch.setattr(Path,'open',no_trace)
        main(['--workspace',str(case['store'].root),'reindex-report','--job-id',case['job'][-8:]])
    result=json.loads(capsys.readouterr().out)
    assert result['job_id']==case['job'] and result['analysis_rerun'] is False
    query=ReportQuerySession(case['store'],lambda *args:None)
    try:assert query.read(case['job'],'帧500',filters=dict(vsync_id=500))['observations'][0]['vsync_id']==500
    finally:query.close()
    message=f"请用codrax agent深入分析任务{case['job'][-8:]}，原始vsync id为500的这一帧，解释他的问题，不要创建或者重跑任务"
    response=case['client'].post('/api/workbench/v1/chat?stream=false',headers=case['headers'],json=dict(message=message))
    assert response.status_code==200 and case['record'].exists(),response.text
    assert originals=={p:p.read_bytes() for p in originals}
    with case['store'].db() as db:assert jobs==[tuple(row) for row in db.execute('SELECT * FROM jobs')]


@pytest.mark.parametrize('scenario',['running','unknown'])
def test_index_maintenance_rejects_invalid_task_without_changes(investigation,monkeypatch,scenario):
    from perfsage.workbench import report_index
    from perfsage.workbench.cli import main
    case=investigation
    if scenario=='running':
        with case['store'].db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(case['job'],))
    def forbidden(*args,**kwargs):pytest.fail('invalid task reached index writer')
    monkeypatch.setattr(report_index,'backfill',forbidden)
    monkeypatch.setattr(type(case['store']),'initialize',forbidden)
    with pytest.raises(SystemExit):
        main(['--workspace',str(case['store'].root),'reindex-report','--job-id',case['job'] if scenario=='running' else 'ffffffff'])


@pytest.mark.parametrize('vsync,scenario', [(500,'present'),(999,'absent'),(500,'missing_saved_id'),(500,'duplicate')])
def test_user_sentence_resolves_suffix_and_reports_missing_frame(investigation, vsync, scenario, caplog):
    case=investigation
    value=read_result(case['analysis'])
    other=deepcopy(value['findings'][0])
    other.update(observation_id='observation-501',start_ns=1040000000,end_ns=1080000000)
    other['scope']['vsync_id']=501
    if scenario=='missing_saved_id':value['findings'][0]['scope']['vsync_id']=None
    if scenario=='duplicate':other['scope']['vsync_id']=500
    value['findings'].append(other)
    write_result(case['analysis'],value)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(),case['job']))
    backfill(case['store'],case['job'])
    originals={p:p.read_bytes() for p in (case['analysis'],case['report'],case['trace'])}
    with case['store'].db() as db:
        jobs=[tuple(r) for r in db.execute('SELECT * FROM jobs')]
        artifacts=[tuple(r) for r in db.execute('SELECT * FROM artifacts')]
    message=f"请用codrax agent深入分析任务{case['job'][-8:]}，原始vsync id为{vsync}的这一帧，解释他的问题，不要创建或者重跑任务"
    response=case['client'].post('/api/workbench/v1/chat?stream=false',headers=case['headers'],
                                json=dict(message=message))
    assert response.status_code==200,response.text
    if scenario=='present':
        call=json.loads(case['record'].read_text('utf-8').splitlines()[0])
        handoff=json.loads(call['prompt'].rsplit('\n',1)[1])
        assert handoff['report']['job_id']==case['job']
        assert handoff['frame']['vsync_id']==500
        assert (handoff['frame']['start_ns'],handoff['frame']['end_ns'])==(1000000000,1040000000)
    elif scenario=='duplicate':
        assert not case['record'].exists()
        assert '匹配到多条' in response.json()['reply']
    else:
        assert not case['record'].exists()
        assert f'已识别原始 vsync ID {vsync}' in response.json()['reply']
        assert '没有匹配' in response.json()['reply']
        assert case['job'][-8:] in response.json()['reply']
        assert 'stage=frame_lookup status=not_found' in caplog.text
    assert originals=={p:p.read_bytes() for p in originals}
    with case['store'].db() as db:
        assert jobs==[tuple(r) for r in db.execute('SELECT * FROM jobs')]
        assert artifacts==[tuple(r) for r in db.execute('SELECT * FROM artifacts')]
