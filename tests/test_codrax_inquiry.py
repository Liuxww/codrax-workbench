"""Existing task -> saved scope -> configured CLI, without task-side work."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

import psutil
import pytest

from perfsage.vnext.result_store import write_result
from perfsage.workbench import codrax_inquiry as inquiry
from perfsage.workbench.report_index import backfill
from perfsage.workbench.inputs import _fingerprint
from test_agent_trace_sources import admitted_trace
from test_report_followups import publish
from test_workbench_app import service


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
def test_nested_frame_measures_exclusive_states_not_name_span(monkeypatch,tmp_path,platform):
    from perfsage import native_unit
    frame=dict(vsync_id=31,side='target',source_id='src',thread_id=27,start_ns=1,end_ns=40_000_001)
    def execute(request, *, cancelled):
        assert request['source']['frame_platform']==platform
        assert request['thread_id']==27 and request['start_ns']==1 and request['end_ns']==40_000_001
        assert request['operation_evidence'] and request['operation_context_only']
        return dict(operation_scheduler=dict(covered_ns=30_000_000,running_ns=25_000_000,
                    runnable_ns=3_000_000,sleep_ns=2_000_000,blocked_ns=0),
                    operation_state_slices=[dict(name='monitor contention',start_ns=1,end_ns=32_628_001,
                    running_ns=110_000,runnable_ns=2_451_000,sleep_ns=216_000,blocked_ns=0)])
    monkeypatch.setattr(native_unit,'execute',execute)
    prepared=dict(frame=frame,frame_platform=platform,source=dict(path=str(tmp_path/'original')))
    answer=inquiry._frame_measurements(prepared,tmp_path/'clip.ftrace',False,lambda:False)
    assert '32.628' not in answer and '2.451 ms' in answer
    assert '报告窗口 40 ms' in answer and '调度覆盖 30 ms' in answer and '不完整' in answer
    assert '四项状态未计入 10 ms，此处不含 I/O 等待。' in prepared['scheduler_summary']
    assert '未覆盖部分原因未知' not in prepared['scheduler_summary']


@pytest.mark.parametrize('claim', [
    '主线程在 163.961ms 保存窗口中约 93ms 处于休眠。',
    '保存窗口为 [2494.636039, 2494.800000)s，睡眠 92.941 ms。',
    '整帧耗时 163.961 ms，睡眠 92.941 ms。',
])
def test_subwindow_cannot_replace_saved_frame_in_reply(claim):
    frame=dict(vsync_id=1689,thread_id=56888,start_ns=2494636039000,end_ns=2495032425000)
    prepared=dict(frame=frame,reference_result=dict(reply='[1]'),notice='',
                  scheduler_summary='裁片调度覆盖 375.101 ms。')
    result=inquiry._inquiry_result(prepared,claim,None)
    assert '163.961' not in result['reply'] and '2494.800000' not in result['reply']
    assert result['partial'] and '396.386 ms' in result['reply'] and '报告证据 #1' in result['reply']
    detail='保存窗口为 [2494.636039, 2495.032425)s。局部补查 [2494.636039, 2494.800000)s，睡眠 92.941 ms。'
    result=inquiry._inquiry_result(prepared,detail,None)
    assert not result.get('partial') and detail in result['reply']
    assert result['reply'].index('裁片调度覆盖 375.101 ms') < result['reply'].index(detail)


@pytest.mark.parametrize('role,start,end,conflict', [
    ('requested_scope_principal',1.0,1.04,False),
    ('supporting_exploration',1.0,1.02,False),
    ('supporting_exploration',0.99,1.01,False),
    ('requested_scope_principal',1.0,1.02,True),
    ('requested_scope_principal',1.01,1.05,True),
])
def test_frame_window_checks_principal_receipt_without_limiting_exploration(investigation,role,start,end,conflict):
    root=dict(rank=1,category='compute_supply_shortage',thread_name='app-123',artifact_label='frame-context.ftrace',
              window_scope=dict(role=role,query_window_start_ts=start,query_window_end_ts=end),
              impact_seconds=0.005,impact_caliber='effective_attribution',causal_qualifier='not_applicable',
              summary='供给不足',evidence=['TID 123 frequency evidence'])
    investigation['record'].with_suffix('.receipt').write_text(
        json.dumps(dict(schema_version=2,status='available',root_causes=[root])),encoding='utf8')
    response=invoke(investigation)
    assert response.status_code==200,response.text
    result=response.json()
    assert (result.get('partial_reason')=='window_conflict')==conflict
    assert ('补充证据表明' in result['reply'])!=conflict
    assert '[1, 1.04) s（40 ms）' in result['reply']


@pytest.fixture
def investigation(service, tmp_path):
    app, client, headers, project, _ = service
    store, asset, trace, content = admitted_trace(service, (
        '# tracer: nop\n'
        'demo-123 (123) [000] .... 0.799999: tracing_mark_write: B|123|before_context\n'
        'demo-123 (123) [000] .... 0.800000: tracing_mark_write: B|123|context_start\n'
        'demo-123 (123) [000] .... 1.000000: tracing_mark_write: B|123|frame_start\n'
        'demo-123 (123) [000] .... 1.040000: tracing_mark_write: E\n'
        'demo-123 (123) [000] .... 1.240000: tracing_mark_write: B|123|after_context\n'
    ).encode())
    job, report = publish(store, project, 'd', '<h2>供给不足</h2><p>已保存的原始结论；线程123，40ms窗口。</p>')
    path = store.project_dir(project['id']) / 'analysis.json'
    finding = dict(observation_id='observation-500', source_id='source-inquiry', side='target',
        thread_id=123, start_ns=1000000000, end_ns=1040000000,
        scope=dict(application='synthetic', vsync_id=500), metric_kind='jank',
        native_frame_explanations=[dict(root_cause='供给不足', root_cause_id='cpu_supply',
            impact_duration_ns=20000000, evidence='已有调度供给记录')])
    write_result(path, dict(sources=[dict(source_id='source-inquiry', side='target',
        sha256=hashlib.sha256(content).hexdigest(), path=str(trace))], findings=[finding]))
    cli = tmp_path / 'fake_codrax.py'
    record = tmp_path / 'calls.jsonl'
    cli.write_text('''import argparse,hashlib,json,os,subprocess,sys,time
from pathlib import Path
p=argparse.ArgumentParser()
for flag in ('request','htrace','root-causes-out','report-md','record','behavior'):
    p.add_argument('--'+flag)
a,_=p.parse_known_args()
child=None
if a.behavior=='slow':
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
with Path(a.record).open('a',encoding='utf-8') as out:
    out.write(json.dumps(dict(pid=os.getpid(),child=child.pid if child else None,
        prompt=a.request,path=a.htrace,sha256=hashlib.sha256(Path(a.htrace).read_bytes()).hexdigest(),
        trace_text=Path(a.htrace).read_text(encoding='utf-8'),arguments=sys.argv))+'\\n')
if a.behavior=='slow':
    Path(a.record).with_suffix('.ready').touch()
    time.sleep(60)
if a.behavior in ('progress','progress-handshake'):
    for index,line in enumerate(('→ Understanding the request','→ Collecting evidence','✓ Evidence collected')):
        sys.stdout.buffer.write((line+'\\n').encode('utf-8'))
        sys.stdout.buffer.flush()
        if index==0 and a.behavior=='progress-handshake':
            deadline=time.monotonic()+30
            while not Path(a.record).with_suffix('.ack').exists():
                if time.monotonic()>deadline:sys.exit(9)
                time.sleep(.05)
        time.sleep(.2)
if a.behavior=='fail':
    print('Error: synthetic decode rejected input; api_key=synthetic-secret',flush=True)
    sys.exit(7)
receipt=Path(a.record).with_suffix('.receipt')
Path(a.root_causes_out).write_text(receipt.read_text('utf8') if receipt.exists() else '{}')
if a.behavior not in ('incomplete','capacity'):
    fence=chr(96)*3
    Path(a.report_md).write_text('# Question\\n\\n'+fence+'text codrax-user-request\\n'+a.request+'\\n'+fence+
        '\\n\\n# Answer\\n\\n原报告结论为供给不足。补充证据表明应核实CPU频点和Runnable等待，尚不能确认具体原因。',encoding='utf-8')
    if a.behavior=='appendices':
        with Path(a.report_md).open('a',encoding='utf-8') as report:
            report.write('\\nMainMapPage 加载；路由环节本身几乎不消耗时间，耗时 0.008333ms。\\n')
            report.write('\\n**trace.ftrace · CPU频率时序**\\n\\n'
                '原始来源：G:/synthetic/trace.ftrace；查询来源版本：strong:123；实际查询窗：[1,1.04) s\\n\\n'
                '| CPU | 频率 |\\n| --- | --- |\\n'+('| CPU0 | 1400000 |\\n'*4000)
                +'\\n目标运行切片缺失，不能认定目标被限频。\\n')
            report.write('\\n\\n## 证据索引\\n'+('- E1: machine appendix entry\\n'*10000))
''', 'utf-8')
    with store.db(write=True) as db:
        profile = dict(db.execute('SELECT * FROM profiles LIMIT 1').fetchone())
        config = json.loads(profile['config'])
        config['codrax'] = dict(enabled=True, semantic_version='test-inquiry', timeout_seconds=60,
            # The fake CLI uses only stdlib; avoid a Windows venv redirector.
            # Explicit descendant ownership is exercised by the slow behavior.
            executables=[dict(id='configured-test', path=getattr(sys, '_base_executable', sys.executable), args=[str(cli),
                '--request', '{request_prompt}', '--htrace', '{trace_path}', '--root-causes-out', '{output_json}',
                '--record', str(record), '--behavior', 'ok'])])
        db.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), profile['id']))
        db.execute('UPDATE jobs SET dataset_id=?,request=? WHERE id=?',
            (asset['id'], json.dumps(dict(profile_id=profile['id'], dataset_ids=[asset['id']], frame_platform='aosp')), job))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('inquiry-analysis', job, project['id'], 'analysis.json', str(path), 'application/json', 'internal',
             hashlib.sha256(path.read_bytes()).hexdigest()))
    backfill(store, job)
    return dict(app=app, client=client, headers=headers, store=store, job=job, trace=trace,
                record=record, analysis=path, report=report, profile=profile['id'], project=project)


def invoke(case, message='为什么供给不足？', **extra):
    return case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message=message, selected_job_id=case['job'], **extra))


def test_standalone_saved_frame_evidence_and_codrax_route(investigation, monkeypatch):
    case=investigation
    client,headers=case['client'],case['headers']
    base='/api/workbench/v1/jobs/'+case['job']
    original=case['analysis'].read_bytes()
    monkeypatch.setattr('perfsage.workbench.worker.execute_job',
                        lambda *args,**kwargs:pytest.fail('independent investigation started an analysis job'))
    params={'observation_id':'observation-500','runnable_threshold_ns':4_000_000}
    evidence=client.get(base+'/frame-evidence',params=params)
    assert evidence.status_code==200,evidence.text
    saved=evidence.json()
    assert saved['frame']['observation_id']=='observation-500'
    assert 'runnable_selection' in saved and not case['record'].exists()

    target=dict(observation_id='observation-500',report_sha256=saved['report_sha256'],
                question='只核对该帧的供给不足。')
    endpoint=base+'/codrax-frame-investigation'
    rejected=client.post(endpoint,json=dict(target,report_sha256='0'*64),headers=headers)
    assert rejected.status_code==409,rejected.text
    assert not case['record'].exists()
    answer=client.post(endpoint,json=target,headers=headers)
    assert answer.status_code==200,answer.text
    assert answer.json()['observation_id']=='observation-500'
    calls=[json.loads(line) for line in case['record'].read_text('utf8').splitlines()]
    assert len(calls)==1 and 'frame_start' in calls[0]['trace_text']
    assert case['analysis'].read_bytes()==original


def behavior(case, name, timeout=5):
    with case['store'].db(write=True) as db:
        row = db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()
        config = json.loads(row['config'])
        config['codrax']['executables'][0]['args'][-1] = name
        config['codrax']['timeout_seconds'] = timeout
        db.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), case['profile']))


def test_dialogue_deadline_returns_measurements_after_tree_cleanup(investigation,monkeypatch):
    import time
    from types import SimpleNamespace
    from perfsage.workbench.report_query_session import ReportQuerySession
    case=investigation
    behavior(case,'slow')
    def authorize(*args):pass
    query=ReportQuerySession(case['store'],authorize,case['job'])
    try:
        report=query.read(case['job'],'核实调度',filters=dict(observation_id='observation-500'))
    finally:
        query.close()
    selected=dict(observation_id='observation-500',question='核实调度',reason='耗时最长',report_sha256=report['sha256'])
    pool=case['app'].state.codrax_dispatch
    # Expire only after the fake CLI has created its child and recorded both PIDs.
    ready=case['record'].with_suffix('.ready')
    def inquiry_clock():
        return time.monotonic()+(60 if ready.exists() else 0)
    monkeypatch.setattr(inquiry,'time',SimpleNamespace(monotonic=inquiry_clock))
    async def run():
        return await inquiry.response(case['store'],authorize,lambda:dict(id='dialogue-test'),
            dict(message='核实调度',selected_job_id=case['job']),False,pool,
            selected_frame=selected,investigation_deadline=time.monotonic()+30)
    result=asyncio.run(run())
    assert result['partial'] and 'VSync 500' in result['reply']
    history, = pool.directory.glob('*.agent-health.json')
    sample, = json.loads(history.read_bytes())
    assert sample[1] == 'timeout'
    row=json.loads(case['record'].read_text('utf8'))
    assert row['child']
    assert_exited(row['pid'],row['child'])
    assert not Path(row['path']).exists()
    assert not pool._active and not pool._waiting


def assert_exited(*pids):
    # Windows can retain the PID briefly after Job termination has signaled
    # exit; wait on the actual process instead of testing PID-table removal.
    for pid in pids:
        if pid is None:
            continue
        try:
            psutil.Process(pid).wait(timeout=5)
        except psutil.NoSuchProcess:
            pass


@pytest.mark.parametrize('attachment_only', [False, True])
def test_general_performance_request_hands_original_scope_to_agent(investigation, attachment_only):
    case = investigation
    with case['store'].db(write=True) as db:
        dataset = json.loads(db.execute('SELECT request FROM jobs WHERE id=?', (case['job'],)).fetchone()[0])['dataset_ids'][0]
        manifest = json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset,)).fetchone()[0])
        manifest['entries'][0]['format'] = 'unverified_trace'
        db.execute('UPDATE datasets SET manifest=? WHERE id=?', (json.dumps(manifest), dataset))
        db.execute("UPDATE jobs SET status='running' WHERE id=?", (case['job'],))
        db.execute('DELETE FROM artifacts WHERE job_id=?', (case['job'],))
        before = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
    payload = dict(message='分析 1000-1040ms 区间内微信应用的性能问题')
    if attachment_only:
        payload.update(attachment_ids=[dataset], profile_id=case['profile'])
    else:
        payload['selected_job_id'] = case['job']
    response = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'], json=payload)
    assert response.status_code == 200, response.text
    assert response.json()['provider'] == 'codrax'
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff = json.loads(call['prompt'].rsplit('\n', 1)[1])
    assert handoff['scope']['application_name'] == '微信'
    assert handoff['scope']['time_range']['start_ns'] == '1000000000'
    assert handoff['scope']['time_range']['end_ns'] == '1040000000'
    assert handoff['scope']['time_range']['time_basis'] == 'trace-auto'
    assert handoff['question'] == payload['message']
    assert Path(call['path']) == case['trace']
    assert 'frame' not in handoff and 'report' not in handoff
    assert not list((case['store'].root / 'tmp').glob('codrax-inquiry-*'))
    with case['store'].db() as db:
        assert before == [tuple(row) for row in db.execute('SELECT * FROM jobs')]


def test_general_performance_without_source_requests_selection(investigation):
    case = investigation
    response = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message='分析 1000-2000ms 区间内微信应用的性能问题'))
    assert response.status_code == 200, response.text
    assert response.json()['provider'] == 'codrax'
    assert '选择' in response.json()['reply']
    assert not case['record'].exists()


def test_missing_and_oversized_inquiry_replies_are_distinguishable(tmp_path):
    path=tmp_path/'answer.md'
    with pytest.raises(inquiry.WorkbenchError,match='未生成最终答复文件'):
        inquiry._answer(path)
    path.write_bytes(b'a'*(512*1024+1))
    with pytest.raises(inquiry.WorkbenchError,match='524289.*512 KiB'):
        inquiry._answer(path)


def test_chat_returns_compact_answer_from_large_cli_report(investigation):
    case = investigation
    behavior(case, 'appendices', timeout=60)
    with case['store'].db() as db:
        before = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
    response = invoke(case, '分析 1000-1040ms 区间内微信应用的性能问题')
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['provider'] == 'codrax' and '尚不能确认具体原因' in result['reply']
    assert '证据索引' not in result['reply'] and 'machine appendix entry' not in result['reply']
    assert 'codrax-user-request' not in result['reply']
    assert 'MainMapPage 加载；路由环节本身' in result['reply']
    assert '| CPU0 |' not in result['reply'] and 'strong:123' not in result['reply']
    assert '目标运行切片缺失，不能认定目标被限频' in result['reply']
    from perfsage.workbench.conversations import validate_snapshot
    validate_snapshot(dict(title='回答裁剪回归',messages=[dict(role='assistant',content=result['reply'])]))
    snapshot = dict(title='回答裁剪回归', messages=[dict(role='assistant', content=result['reply'])])
    saved = case['client'].put('/api/workbench/v1/conversations/trace-business-identifier',
        headers=case['headers'], json=dict(revision=0, snapshot=snapshot))
    assert saved.status_code == 200, saved.text
    loaded = case['client'].get('/api/workbench/v1/conversations/trace-business-identifier', headers=case['headers'])
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()['snapshot']['messages'][0]['content'] == result['reply']
    with case['store'].db() as db:
        assert before == [tuple(row) for row in db.execute('SELECT * FROM jobs')]


def test_general_performance_unconfigured_agent_never_falls_back(investigation):
    case = investigation
    with case['store'].db(write=True) as db:
        config = json.loads(db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()[0])
        config['codrax']['enabled'] = False
        db.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), case['profile']))
    response = invoke(case, '分析 1000-2000ms 区间内微信应用的性能问题')
    assert response.status_code == 503
    assert response.json()['error_code'] == 'codrax_unavailable'
    assert not case['record'].exists()


@pytest.mark.parametrize('source_format', ['gzip', 'sys'])
def test_general_performance_converts_original_trace_without_changing_scope(investigation, service, tmp_path, source_format):
    case = investigation
    if source_format == 'gzip':
        import gzip
        content = gzip.compress(case['trace'].read_bytes())
    else:
        from test_sys_native_facts import capture
        binary = capture(tmp_path / 'synthetic.sys', [
            (1, 'print', 123, dict(buf='B|123|application_work')),
            (1000, 'print', 123, dict(buf='E'))])
        content = binary.read_bytes()
    _, asset, path, _ = admitted_trace(service, content)
    if source_format == 'sys':
        # Prepared input metadata records format independently of storage suffix.
        with case['store'].db(write=True) as db:
            manifest = json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?', (asset['id'],)).fetchone()[0])
            manifest['entries'][0]['format'] = 'openharmony_sys'
            db.execute('UPDATE datasets SET manifest=? WHERE id=?', (json.dumps(manifest), asset['id']))
    response = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message='分析相对 1-2ms 区间内微信应用的性能问题',
                  attachment_ids=[asset['id']], profile_id=case['profile']))
    assert response.status_code == 200, response.text
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff = json.loads(call['prompt'].rsplit('\n', 1)[1])
    assert Path(call['path']).name == 'investigation-context.ftrace'
    assert handoff['scope']['application_name'] == '微信'
    assert handoff['scope']['time_range']['time_basis'] == 'trace-relative'
    assert handoff['scope']['time_range']['start_ns'] == '1000000'
    assert handoff['scope']['time_range']['end_ns'] == '2000000'
    assert handoff['trace']['conversion']['event_count'] > 0
    assert path.read_bytes() == content
    assert not Path(call['path']).exists()


def test_existing_cause_handoff_exports_frame_context_without_task_mutations(investigation, monkeypatch):
    case = investigation
    from perfsage.workbench import report_index
    monkeypatch.setattr(report_index, 'backfill', lambda *a, **k: pytest.fail('foreground created report data'))
    originals = {p: p.read_bytes() for p in case['store'].project_dir(case['project']['id']).rglob('*') if p.is_file()}
    with case['store'].db() as db:
        jobs = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
        artifacts = [tuple(row) for row in db.execute('SELECT * FROM artifacts')]
    response = invoke(case)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['provider'] == 'codrax' and '尚不能确认' in result['reply']
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff = json.loads(call['prompt'].rsplit('\n', 1)[1])
    assert Path(call['path']).name == 'frame-context.ftrace'
    assert str(case['trace']) not in call['prompt'] and str(case['trace']) not in call['arguments']
    assert handoff['trace']['path'] == call['path']
    assert (handoff['trace']['context_start_ns'], handoff['trace']['context_end_ns']) == (800000000, 1240000000)
    assert 'context_start' in call['trace_text'] and '1.000000' in call['trace_text']
    assert 'before_context' not in call['trace_text'] and 'after_context' not in call['trace_text']
    assert handoff['frame']['thread_id'] == 123
    assert (handoff['frame']['start_ns'], handoff['frame']['end_ns']) == (1000000000, 1040000000)
    assert handoff['frame']['clock'] == 'original_trace'
    assert handoff['frame']['vsync_id'] == 500
    assert handoff['trace']['frame_platform'] == 'aosp'
    assert 'TID 123 在原 Trace 绝对时间窗 [1, 1.04) s（40 ms）' in call['prompt']
    assert '报告窗口 40 ms' in handoff['frame_measurements']
    assert '裁片调度覆盖' in result['reply']
    assert 'query_parameters' not in handoff['trace']
    assert 'trace_flavor' not in call['prompt']
    assert '每次trace_query必须显式传入' not in call['prompt']
    assert '解释其形成原因' in call['prompt'] and '供给不足' in json.dumps(handoff['report'], ensure_ascii=False)
    assert '禁止猜测原报告算法' in call['prompt']
    assert '--providers' not in call['arguments']
    assert '--trace-flavor' not in call['arguments']
    assert not list((case['store'].root / 'tmp').glob('codrax-inquiry-*'))
    assert originals == {p: p.read_bytes() for p in originals}
    assert set(originals) == {p for p in case['store'].project_dir(case['project']['id']).rglob('*') if p.is_file()}
    with case['store'].db() as db:
        assert jobs == [tuple(row) for row in db.execute('SELECT * FROM jobs')]
        assert artifacts == [tuple(row) for row in db.execute('SELECT * FROM artifacts')]


def test_export_failure_never_launches_agent(investigation, monkeypatch):
    from perfsage import native_trace_text

    def fail(*args, **kwargs):
        raise RuntimeError('synthetic export failure')

    monkeypatch.setattr(native_trace_text, 'export_frame_window', fail)
    response = invoke(investigation)
    assert response.status_code == 503
    assert response.json()['error_code'] == 'codrax_trace_export_failed'
    assert not investigation['record'].exists()
    assert not list((investigation['store'].root / 'tmp').glob('codrax-inquiry-*'))


def test_reuses_published_exact_frame_diagnosis_before_export(investigation):
    from perfsage.vnext.result_store import ResultReader
    from perfsage.workbench.codrax_inquiry import _published_diagnosis
    case=investigation
    path=case['analysis']
    saved=ResultReader(path).read()
    frame={k:saved['findings'][0][k] for k in ('observation_id','side','thread_id','start_ns','end_ns')}
    record=dict(status='succeeded',target_observation_id=frame['observation_id'],target_frame=frame,
                investigation_target_ids=[frame['observation_id']],answer_markdown='已查明该帧原因。')
    saved['overview']=dict(trace_frame_analysis=dict(groups=[dict(agent_analysis=dict(frame_comparisons=[record]))]))
    write_result(path,saved)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),case['job']))
    backfill(case['store'],case['job'])
    assert _published_diagnosis(case['store'],dict(id=case['job']),frame,lambda:False)=='已查明该帧原因。'
    assert not _published_diagnosis(case['store'],dict(id=case['job']),dict(frame,observation_id='other'),lambda:False)
    assert not _published_diagnosis(case['store'],dict(id=case['job']),dict(frame,end_ns=frame['end_ns']+1),lambda:False)
    response=invoke(case, "为什么 VSync 500 这一帧卡顿？")
    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "已查明该帧原因。"
    assert not case['record'].exists()


def test_followup_reuses_verified_scope_but_explicit_frame_overrides(investigation):
    case = investigation
    first = invoke(case).json()
    response = invoke(case, '继续解释这个原因', inquiry_context=first['inquiry_context'], history=[
        dict(role='user', content='为什么供给不足？'), dict(role='assistant', content=first['reply'])])
    assert response.status_code == 200, response.text
    assert len(case['record'].read_text('utf-8').splitlines()) == 2
    response = invoke(case, '继续分析 vsync ID 999', inquiry_context=first['inquiry_context'])
    assert response.status_code == 200 and 'codrax' == response.json()['provider']
    assert len(case['record'].read_text('utf-8').splitlines()) == 2


@pytest.mark.parametrize('unavailable', ['busy', 'unsupported', 'missing'])
def test_configured_pool_uses_second_endpoint_without_new_tasks(investigation, unavailable):
    from contextlib import ExitStack
    from copy import deepcopy
    from perfsage.codrax_capacity import endpoint_slot
    case = investigation
    second_record = case['record'].with_name('second.jsonl')
    with case['store'].db(write=True) as db:
        config = json.loads(db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()[0])
        first = config['codrax']['executables'][0]
        second = deepcopy(first)
        first['capacity_key'] = 'busy-backend'
        second.update(id='second-backend', capacity_key='free-backend')
        second['args'][second['args'].index('--record') + 1] = str(second_record)
        if unavailable == 'unsupported':
            first['args'][2] = '{request_json}'
        elif unavailable == 'missing':
            first['path'] = str(case['record'].with_name('missing-codrax.exe'))
        config['codrax']['executables'].append(second)
        db.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), case['profile']))
        before = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
    with ExitStack() as held:
        if unavailable == 'busy':
            for _ in range(2):
                held.enter_context(endpoint_slot(first, directory=case['store'].root / 'codrax-capacity'))
        response = invoke(case)
    assert response.status_code == 200, response.text
    assert second_record.exists() and not case['record'].exists()
    if unavailable == 'busy':
        # Both are now idle and rotation points back at the first agent.
        # The completed foreground call must win over an untried endpoint.
        response = invoke(case)
        assert response.status_code == 200, response.text
        assert len(second_record.read_text('utf-8').splitlines()) == 2
        assert not case['record'].exists()
    assert not case['app'].state.codrax_dispatch._active
    assert not case['app'].state.codrax_dispatch._waiting
    with case['store'].db() as db:
        assert before == [tuple(row) for row in db.execute('SELECT * FROM jobs')]


def test_single_saved_window_needs_no_manual_frame_or_cause(investigation):
    response = invoke(investigation, '对当前任务进一步分析，不要创建新任务')
    assert response.status_code == 200 and response.json()['provider'] == 'codrax', response.text


def test_asset_removed_while_queued_never_reaches_cli(investigation, monkeypatch):
    case = investigation
    pool = case['app'].state.codrax_dispatch
    wait = pool.wait
    async def remove_after_allocation(*args):
        endpoint = await wait(*args)
        with case['store'].db(write=True) as db:
            db.execute("UPDATE assets SET available=0 WHERE kind='trace'")
        return endpoint
    monkeypatch.setattr(pool, 'wait', remove_after_allocation)
    response = invoke(case)
    assert response.status_code == 409 and response.json()['error_code'] == 'source_unavailable'
    assert not case['record'].exists() and not pool._active and not pool._waiting


def test_slow_preparation_stream_keeps_status_without_starting_cli(investigation, monkeypatch):
    import time
    case = investigation
    def slow(*args):
        time.sleep(5.1)
        return dict(clarification='请先指定保存窗口。')
    monkeypatch.setattr(inquiry, '_prepare', slow)
    response = case['client'].post('/api/workbench/v1/chat?stream=true', headers=case['headers'],
        json=dict(message='为什么供给不足？', selected_job_id=case['job']))
    events = [json.loads(line) for line in response.text.splitlines()]
    assert len([e for e in events if e['type'] == 'status' and e['phase'] == 'locating_data']) >= 2
    assert events[-1]['type'] == 'result'
    assert not case['record'].exists() and not case['app'].state.codrax_dispatch._waiting


def test_known_capacity_refusal_keeps_only_original_frame_measurements(investigation,monkeypatch):
    bind=inquiry.authorize_frame
    def shared(*args,**kwargs):
        selected=bind(*args,**kwargs)
        selected['source']=dict(selected['source'],format='unverified_trace')
        return selected
    monkeypatch.setattr(inquiry,'authorize_frame',shared)
    behavior(investigation,'capacity',timeout=60)
    reason='final_answer_request_exceeds_capacity'
    investigation['record'].with_suffix('.receipt').write_text(
        json.dumps(dict(artifact_schema_version=1,status='unavailable',reason_code=reason)),encoding='utf8')
    response=invoke(investigation)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['partial'] and result['partial_reason']==reason
    assert '未生成最终答复' in result['reply'] and '裁片调度覆盖' in result['reply']
    assert '[1, 1.04) s（40 ms）' in result['reply'] and '原报告依据' in result['reply']
    assert len(investigation['record'].read_text('utf8').splitlines())==1


@pytest.mark.parametrize('name,timeout,code', [('fail', 5, 'codrax_failed'), ('incomplete', 5, 'codrax_incomplete'),
                                             ])
@pytest.mark.parametrize('generic', [False, True])
def test_failure_timeout_cleanup_does_not_retry_or_fallback(investigation, name, timeout, code, caplog, monkeypatch, generic):
    from perfsage.workbench import processes
    original_tree = processes.ProcessTree
    spawned = []
    def record_tree(*args, **kwargs):
        tree = original_tree(*args, **kwargs)
        spawned.append(tree.process)
        return tree
    monkeypatch.setattr(processes, 'ProcessTree', record_tree)
    case = investigation
    behavior(case, name, timeout)
    response = invoke(case, '分析 1000-1040ms 区间内微信应用的性能问题') if generic else invoke(case)
    assert response.status_code == (504 if code == 'codrax_timeout' else 503) and response.json()['error_code'] == code, response.text
    calls = [json.loads(line) for line in case['record'].read_text('utf-8').splitlines()] if case['record'].exists() else []
    # A 0.5 s deadline can expire before the child writes its first record.
    # Verify actual process cleanup independently of that child-side marker.
    assert len(calls) <= 1 if name == 'slow' else len(calls) == 1
    assert len(spawned) <= 1 and all(process.poll() is not None for process in spawned)
    if spawned:
        history, = (case['store'].root / 'codrax-capacity').glob('*.agent-health.json')
        sample, = json.loads(history.read_text('utf-8'))
        assert sample[1] == ('timeout' if code == 'codrax_timeout' else 'failed')
    for call in calls:
        assert_exited(call['pid'], call['child'])
    if name == 'fail':
        assert 'decode rejected input' in caplog.text and 'synthetic-secret' not in caplog.text
    assert not list((case['store'].root / 'tmp').glob('codrax-inquiry-*'))
    behavior(case, 'ok', timeout=60)  # Restore the fixture's normal CLI budget.
    response = invoke(case, '分析 1000-1040ms 区间内微信应用的性能问题') if generic else invoke(case)
    assert response.status_code == 200


def test_missing_source_never_launches_cli(investigation):
    case = investigation
    with case['store'].db(write=True) as db:
        db.execute('UPDATE assets SET available=0')
    response = invoke(case)
    assert response.status_code == 200 and '不可用' in response.json()['reply']
    assert not case['record'].exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows command-line character limit')
def test_long_context_is_explicitly_rejected_before_spawn(investigation):
    case = investigation
    response = invoke(case, history=[dict(role='assistant', content='A' * 32760)])
    assert response.status_code == 413 and response.json()['error_code'] == 'codrax_context_too_large', response.text
    assert not case['record'].exists()


def test_raw_permission_revocation_prevents_cli(investigation, monkeypatch):
    case = investigation
    from perfsage.workbench.contracts import WorkbenchError
    original = case['app'].state.auth.authorize
    def authorize(actor, project, capability):
        if capability == 'raw_trace.read':
            raise WorkbenchError('forbidden', 403)
        return original(actor, project, capability)
    monkeypatch.setattr(case['app'].state.auth, 'authorize', authorize)
    response = invoke(case)
    assert response.status_code == 403 and response.json()['error_code'] == 'forbidden', response.text
    assert not case['record'].exists()


def test_scoped_reanalysis_is_not_a_new_task():
    from perfsage.workbench.chat_router import route
    context = dict(jobs=[], datasets=[], roots=[], profiles=[])
    assert route('重新分析 vsync ID 500 这一帧', [], 'job-' + 'a'*32, [], context, inquiry_available=False) == 'inquiry'
    assert route('重新分析这个任务', [], 'job-' + 'a'*32, [], context, inquiry_available=True) == 'platform'


@pytest.mark.parametrize('generic', [False, True])
def test_disconnect_cancels_owned_cli_and_descendants(investigation, generic):
    case = investigation
    behavior(case, 'slow', 10)
    with case['store'].db() as db:
        endpoint = json.loads(db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()[0])['codrax']['executables'][0]
    prepared = dict(frame=dict(observation_id='f', thread_id=123, start_ns=1000000000, end_ns=1040000000),
        source=dict(path=str(case['trace']), source_identity=dict(kind='content_sha256', key='a'*64),
                    fingerprint=_fingerprint(case['trace'].stat())), report=dict(job_id=case['job'], excerpts=[]))
    if generic:
        prepared.pop('frame')
        prepared['investigation_scope'] = dict(application_name='微信', time_range=None)
    directory = case['store'].root / 'cancel-test'
    directory.mkdir()
    async def run():
        from threading import Event
        task = asyncio.create_task(inquiry._execute(endpoint, None, prepared, '为什么供给不足', [], directory, lambda: None, Event(),
                                                     capacity_root=directory))
        ready = case['record'].with_suffix('.ready')
        for _ in range(500):
            if ready.exists():
                break
            await asyncio.sleep(.01)
        assert ready.exists()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    assert not list(directory.glob('*.agent-health.json'))
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    assert_exited(call['pid'], call['child'])


@pytest.mark.parametrize('message', [
    '创建后台分析任务', '只根据报告解释为什么供给不足', '用 MCP 深入分析这一帧',
    '继续只依据刚才的已有报告：先确认这4帧分别属于哪些应用；再解释其中那1帧分别占这4帧、全任务7帧的多少。这两个比例是报告直接发布的值，还是据已保存帧数换算？请区分来源，不调用原始Trace，不创建或重跑任务。',
    '为什么会这样？不调用原始Trace，只解释已有结果',
    '请继续解释这个线程，不读取原始 Trace',
])
def test_task_and_report_only_or_explicit_mcp_keep_existing_route(message):
    assert not inquiry.requested(message)


@pytest.mark.parametrize('explicit', [True, False])
def test_side_specific_frame_framework_is_preserved_in_handoff(investigation, explicit):
    case=investigation
    if not explicit:
        from perfsage.vnext.result_store import ResultReader
        path=case['analysis']
        saved=ResultReader(path).read()
        saved['findings'][0]['scope'].update(platform='aosp',application_environment='aosp')
        write_result(path,saved)
    with case['store'].db(write=True) as db:
        row=db.execute('SELECT request FROM jobs WHERE id=?',(case['job'],)).fetchone()
        request=json.loads(row['request'])
        if explicit:
            request['frame_platform_by_side']={'target':'guest','baseline':'aosp'}
        else:
            request['frame_platform']='guest'
            db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                       (hashlib.sha256(path.read_bytes()).hexdigest(),case['job']))
        db.execute('UPDATE jobs SET request=? WHERE id=?',(json.dumps(request),case['job']))
    if not explicit:
        backfill(case['store'],case['job'])
    response=invoke(case)
    assert response.status_code==200
    call=json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff=json.loads(call['prompt'].rsplit('\n',1)[1])
    assert handoff['trace']['frame_platform']==('guest' if explicit else 'aosp')
    assert 'query_parameters' not in handoff['trace']


def test_existing_cli_platform_fact_has_no_optional_flavor_requirement(tmp_path):
    from perfsage.workbench import codrax_inquiry as inquiry
    path=tmp_path/'answer.md'
    path.write_text('```text codrax-user-request\nrequest\n```\n# 回答\n'
                    '- **平台优先级语义** — Harmony priority semantics: prio=120/ohos_rt.','utf-8')
    assert 'prio=120/ohos_rt.' in inquiry._answer(path)


def test_trace_provenance_disclaimers_are_not_platform_source_disclosure():
    from perfsage.workbench.dialogue_disclosure import require_public
    from perfsage.workbench.contracts import WorkbenchError
    text = ('本次调查中没有任何 Trace 片段能与当前仓库源码文件对应。'
            '所有坐标都指向 Trace 文件本身，不是源码位置。本轮没有当前源码可引。Running 7ms，Sleep 28ms。'
            '当前代码库与该 Trace 无交集，因此不做源码层推断；'
            '该 Trace 没有解析到当前代码库的文件，故本答案不对源码调用路径作任何断言。'
            '以下按你要求的三点给出事实，仅来自所附 Trace 本身（该 Trace 与本仓库源码没有交集，仓库侧无法旁证）。')
    projected = inquiry._public_trace_answer(text)
    assert require_public(projected) == projected and 'Running 7ms，Sleep 28ms' in projected
    with pytest.raises(WorkbenchError):
        require_public(text)
    for private in ('src/perfsage/workbench/app.py', 'codrax 内部架构使用 Python 和 SQLite',
                    'src&#47;perfsage&#47;workbench&#47;app.py', 'co&#100;rax 源码没有对应的证据',
                    'ｃｏｄｒａｘ 源码没有对应的证据', '你们源码没有对应的证据'):
        with pytest.raises(WorkbenchError):
            inquiry._public_trace_answer(text + private)


@pytest.mark.parametrize('encoding', ['raw', 'forward', 'json', 'json_twice', 'html'])
@pytest.mark.parametrize('quote', ['"', "'", '`', '&quot;'])
def test_actual_cross_paragraph_guard_trigger_hides_only_owned_files(tmp_path, encoding, quote):
    from perfsage.workbench.dialogue_disclosure import require_public, private_detail
    root = tmp_path / 'one-turn'
    diagnostic = root / '.codrax' / 'blob' / '20261104-164134-000-147660' / ('trace-query-result-' + '6' * 64 + '.json')
    diagnostic.parent.mkdir(parents=True)
    diagnostic.write_text('{}', 'utf-8')
    path = str(diagnostic)
    if encoding == 'forward':path = path.replace('\\', '/')
    if encoding == 'json':path = path.replace('\\', '\\\\')
    if encoding == 'json_twice':path = path.replace('\\', '\\\\\\\\')
    if encoding == 'html':path = path.replace('\\', '&#92;').replace('_', '&#95;')
    # These two independent fragments are from the captured real CLI reply.
    question = '### 能否证明 CPU 争抢或调度策略问题\n争抢不能证明。Runnable 5.000ms，Running 7.000ms，Sleep 28.000ms [E1]。'
    metadata = ('- **平台优先级语义** — Harmony priority semantics; prio=120.\n'
                '查询结果=' + quote + path + quote + '；记录行=5-6。')
    assert private_detail(question + '\n' + metadata)
    result = inquiry._public_trace_answer(question + '\n' + metadata, temporary=root)
    assert '本轮调查临时文件' in result and '.codrax' not in result
    assert question in result and require_public(result) == result
    assert 'Trace 工具返回的优先级语义** — Harmony priority semantics; prio=120.' in result


@pytest.mark.parametrize('kind', ['missing', 'outside', 'traversal'])
def test_unverified_paths_never_erase_guard_subjects(tmp_path, kind):
    from perfsage.workbench.contracts import WorkbenchError
    root = tmp_path / 'owned'
    root.mkdir()
    external = tmp_path / 'outside' / '.codrax' / 'data.json'
    external.parent.mkdir(parents=True)
    external.write_text('{}', 'utf-8')
    path = {'missing':root / '.codrax' / 'missing.json', 'outside':external,
            'traversal':root / '..' / 'outside' / '.codrax' / 'data.json'}[kind]
    with pytest.raises(WorkbenchError):
        inquiry._public_trace_answer('调度策略。查询结果="' + str(path) + '"。', temporary=root)


def test_owned_path_projection_cannot_hide_actual_platform_claim(tmp_path):
    from perfsage.workbench.contracts import WorkbenchError
    path = tmp_path / '.codrax' / 'data.json'
    path.parent.mkdir()
    path.write_text('{}', 'utf-8')
    with pytest.raises(WorkbenchError):
        inquiry._public_trace_answer('- **平台优先级语义** — codrax 内部架构使用 Python 和 SQLite。\n查询结果="' + str(path) + '"。', temporary=tmp_path)


def test_trace_fact_caption_is_not_a_workbench_subject():
    from perfsage.workbench.dialogue_disclosure import private_detail, require_public
    text = '能否证明调度策略问题？\n- **平台优先级语义** — Harmony priority semantics; prio=120.'
    assert private_detail(text)
    public = inquiry._public_trace_answer(text)
    assert require_public(public) == public and 'prio=120' in public


@pytest.mark.parametrize('message,expected', [
    ('为什么供给不足？', 'inquiry'), ('继续分析 vsync ID 500', 'inquiry'),
    ('重新分析这一帧，不创建任务', 'inquiry'), ('停止当前调查', 'inquiry'),
    ('请用 codrax agent 深入分析', 'inquiry'),
    ('你好', 'platform'), ('供给不足是什么意思', 'platform'), ('codrax agent 是什么', 'platform'),
    ('为什么任务失败了', 'platform'), ('为什么这个任务被取消', 'platform'),
    ('为什么报告打不开', 'platform'), ('上传为什么失败', 'platform'),
    ('不要继续调查，先总结报告', 'platform'), ('取消原分析任务', 'platform'),
    ('创建新的分析任务', 'platform'), ('重新分析任务', 'platform'),
    ('codrax agent 为什么回复这么慢', 'platform'), ('为什么这次追问没反应', 'platform'),
    ('为什么线程唤醒这么慢', 'inquiry'),
])
def test_question_routes_keep_task_operations_out_of_trace_inquiry(message, expected):
    from perfsage.workbench.chat_router import route
    assert route(message, [], 'job-a', [], {}, inquiry_available=False) == expected


def test_ordinary_questions_use_original_assistant_without_cli(investigation, monkeypatch):
    from perfsage.workbench import assistant
    calls = []
    def plan(config, message, **kwargs):
        calls.append(message)
        return dict(source='model', plan=dict(action='chat', reply='原助手回答。'))
    monkeypatch.setattr(assistant, 'plan', plan)
    for message in ('你好', '为什么任务失败了', '供给不足是什么意思', '为什么报告打不开', '不要继续调查，先总结报告'):
        response = invoke(investigation, message, profile_id=investigation['profile'])
        assert response.status_code == 200, response.text
        assert response.json().get('provider') != 'codrax'
    assert len(calls) == 5 and not investigation['record'].exists()


@pytest.mark.parametrize('message,fragment', [
    ('进一步分析 vsync ID 500 和 501', '一个原始 vsync'),
    ('继续分析第500帧', '展示帧序号'),
    ('进一步分析窗口 [1000000000,1040000000) ns 和 [1040000000,1080000000) ns', '只调查一个'),
    ('停止当前调查', '停止等待'),
])
def test_ambiguity_and_stop_do_not_launch_or_cancel_jobs(investigation, message, fragment):
    case = investigation
    with case['store'].db() as db:
        jobs = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
    response = invoke(case, message)
    answer=response.json()
    assert response.status_code == 200 and fragment in (answer.get('reply') or answer.get('plan',{}).get('reply','')), response.text
    assert not case['record'].exists()
    with case['store'].db() as db:
        assert jobs == [tuple(row) for row in db.execute('SELECT * FROM jobs')]


def test_explicit_agent_requires_selected_task(investigation):
    case = investigation
    response = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message='请用 codrax agent 深入分析'))
    assert response.status_code == 200 and '任务' in response.json().get('plan',{}).get('reply',''), response.text
    assert not case['record'].exists()


def test_retained_task_attachment_uses_task_trace_and_new_attachment_is_ambiguous(investigation, service):
    case = investigation
    with case['store'].db() as db:
        dataset = db.execute('SELECT dataset_id FROM jobs WHERE id=?', (case['job'],)).fetchone()[0]
    response = invoke(case, '继续分析 vsync ID 500', attachment_ids=[dataset])
    assert response.status_code == 200 and response.json()['provider'] == 'codrax', response.text
    from perfsage.workbench.inputs import UploadSink
    with case['store'].db() as db:
        actor = db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
    sink = UploadSink(case['store'], case['project']['id'], actor, 'new.ftrace')
    sink.write(b'a different synthetic trace\n')
    new = sink.finish()
    response = invoke(case, attachment_ids=[new['id']])
    assert response.status_code == 200 and '附件与所选任务不同' in response.json()['reply'], response.text
    assert len(case['record'].read_text('utf-8').splitlines()) == 1


def test_numeric_trace_evidence_and_arrays_are_never_rewritten(tmp_path):
    path = tmp_path / 'answer.md'
    evidence = 'Trace [1]：\n```text\nworker-123 [000] .... 1.000: sched_switch\n```\n数组 values[1]，CPU [001]。'
    path.write_text('# Question\n\n```text codrax-user-request\n分析\n```\n\n# Answer\n\n' + evidence, 'utf-8')
    assert inquiry._answer(path) == evidence


def test_short_followup_and_switching_task_do_not_reuse_old_frame(investigation):
    from perfsage.vnext.result_store import read_result
    case = investigation
    first = invoke(case, '为什么 vsync ID 500 供给不足？').json()
    response = invoke(case, '为什么呢？', inquiry_context=first['inquiry_context'])
    assert response.status_code == 200, response.text
    job, _ = publish(case['store'], case['project'], 'e', '<h2>另一份任务</h2>')
    result = read_result(case['analysis'])
    result['findings'][0].update(observation_id='observation-888', thread_id=456)
    result['findings'][0]['scope']['vsync_id'] = 888
    path = case['analysis'].with_name('another-analysis.json')
    write_result(path, result)
    with case['store'].db(write=True) as db:
        original = db.execute('SELECT dataset_id,request FROM jobs WHERE id=?', (case['job'],)).fetchone()
        db.execute('UPDATE jobs SET dataset_id=?,request=? WHERE id=?', (*original, job))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('another-analysis', job, case['project']['id'], 'analysis.json', str(path), 'application/json', 'internal', hashlib.sha256(path.read_bytes()).hexdigest()))
    backfill(case['store'], job)
    second = dict(case, job=job)
    response = invoke(second, '继续解释这个原因', inquiry_context=first['inquiry_context'], history=[
        dict(role='user', content='为什么 vsync ID 500 供给不足？')])
    assert response.status_code == 200, response.text
    calls = [json.loads(line) for line in case['record'].read_text('utf-8').splitlines()]
    assert len(calls) == 3, response.text
    handoffs = [json.loads(call['prompt'].rsplit('\n', 1)[1]) for call in calls]
    assert [row['frame']['vsync_id'] for row in handoffs] == [500, 500, 888]
    assert handoffs[-1]['frame']['thread_id'] == 456 and handoffs[-1]['report']['job_id'] == job


def test_missing_saved_index_never_backfills_or_starts_cli(investigation, monkeypatch):
    from perfsage.workbench import report_index
    monkeypatch.setattr(report_index, 'query_published', lambda *a, **k: None)
    monkeypatch.setattr(report_index, 'backfill', lambda *a, **k: pytest.fail('created data in foreground'))
    response = invoke(investigation)
    assert response.status_code == 200 and '索引' in response.json()['reply'], response.text
    assert not investigation['record'].exists()


@pytest.mark.parametrize('vsync', [None, 500])
def test_saved_scope_survives_long_questions_and_missing_vsync(investigation, vsync):
    from copy import deepcopy
    from perfsage.vnext.result_store import read_result
    case = investigation
    value = read_result(case['analysis'])
    value['findings'][0]['scope']['vsync_id'] = vsync
    if vsync is not None:
        other = deepcopy(value['findings'][0])
        other.update(observation_id='observation-501')
        other['scope']['vsync_id'] = 501
        other['native_frame_explanations'][0]['impact_duration_ns'] = 30000000
        value['findings'].append(other)
    write_result(case['analysis'], value)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
            (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(), case['job']))
    backfill(case['store'], case['job'])
    question = ('为什么 vsync ID 500 供给不足？' if vsync is not None else '为什么供给不足？') + '请保留原始证据。' * 180
    first = invoke(case, question)
    assert first.status_code == 200, first.text
    context = first.json()['inquiry_context']
    assert len(context['question']) <= 2048
    response = invoke(case, '为什么呢？', inquiry_context=context)
    assert response.status_code == 200, response.text
    calls = [json.loads(line) for line in case['record'].read_text('utf-8').splitlines()]
    assert len(calls) == 2
    frames = [json.loads(call['prompt'].rsplit('\n', 1)[1])['frame'] for call in calls]
    assert [frame['observation_id'] for frame in frames] == ['observation-500', 'observation-500']


@pytest.mark.parametrize('disabled', [False, True])
def test_unsupported_or_disabled_configuration_is_explicit_without_fallback(investigation, disabled):
    case = investigation
    with case['store'].db(write=True) as db:
        config = json.loads(db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()[0])
        if disabled:
            config['codrax']['enabled'] = False
        else:
            config['codrax']['executables'][0]['args'][2] = '{request_json}'
        db.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), case['profile']))
    response = invoke(case, '请用 codrax agent 解释为什么供给不足')
    assert response.status_code == 503, response.text
    assert response.json()['error_code'] == ('codrax_unavailable' if disabled else 'codrax_inquiry_unsupported')
    assert not case['record'].exists()


def test_session_revocation_kills_cli_and_descendants(investigation, tmp_path):
    from perfsage.workbench.contracts import WorkbenchError
    from threading import Event
    case = investigation
    behavior(case, 'slow')
    with case['store'].db() as db:
        job = dict(db.execute('SELECT * FROM jobs WHERE id=?', (case['job'],)).fetchone())
    prepared = inquiry._prepare(case['store'], lambda *a: None, job, '为什么供给不足', [], None, lambda: False)
    endpoints = inquiry._endpoints(case['store'], job)
    endpoint = endpoints[0]
    def check_session():
        if case['record'].with_suffix('.ready').exists():
            raise WorkbenchError('session_revoked', 403)
    with pytest.raises(WorkbenchError, match='session_revoked'):
        asyncio.run(inquiry._execute(endpoint, None, prepared, '为什么供给不足', [], tmp_path, check_session, Event(),
            capacity_root=case['store'].root / 'codrax-capacity'))
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    assert_exited(call['pid'], call['child'])


def test_cancel_during_slot_wait_never_launches_cli(investigation, monkeypatch, tmp_path):
    from contextlib import contextmanager
    from threading import Event
    import time
    case = investigation
    waiting = Event()
    @contextmanager
    def blocked(endpoint, capacity, cancel_check, *, directory):
        assert directory == case['store'].root / 'codrax-capacity'
        waiting.set()
        while not cancel_check():
            time.sleep(.01)
        raise RuntimeError('cancelled slot wait')
        yield
    monkeypatch.setattr('perfsage.codrax_capacity.endpoint_slot', blocked)
    with case['store'].db() as db:
        job = dict(db.execute('SELECT * FROM jobs WHERE id=?', (case['job'],)).fetchone())
    prepared = inquiry._prepare(case['store'], lambda *a: None, job, '为什么供给不足', [], None, lambda: False)
    endpoints = inquiry._endpoints(case['store'], job)
    endpoint = endpoints[0]
    async def run():
        task = asyncio.create_task(inquiry._execute(endpoint, 5, prepared, '为什么供给不足', [], tmp_path,
            lambda: None, Event(), capacity_root=case['store'].root / 'codrax-capacity'))
        while not waiting.is_set():
            await asyncio.sleep(.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    assert not case['record'].exists()


def test_streamed_result_and_permission_failure_keep_existing_event_contract(investigation, monkeypatch):
    from perfsage.workbench.contracts import WorkbenchError
    case = investigation
    def post():
        return case['client'].post('/api/workbench/v1/chat', headers=case['headers'],
            json=dict(message='为什么供给不足', selected_job_id=case['job']))
    response = post()
    assert response.status_code == 200 and 'application/x-ndjson' in response.headers['content-type']
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[0]['type'] == 'status' and events[-1]['type'] == 'result'
    assert events[-1]['result']['provider'] == 'codrax' and events[-1]['result']['inquiry_context']
    original = case['app'].state.auth.authorize
    def authorize(actor, project, capability):
        if capability == 'raw_trace.read':
            raise WorkbenchError('forbidden', 403)
        return original(actor, project, capability)
    monkeypatch.setattr(case['app'].state.auth, 'authorize', authorize)
    response = post()
    events = [json.loads(line) for line in response.text.splitlines()]
    assert response.status_code == 200 and events[-1]['type'] == 'error'
    assert events[-1]['error_code'] == 'forbidden' and events[-1]['status_code'] == 403
    assert len(case['record'].read_text('utf-8').splitlines()) == 1


def test_trace_change_before_spawn_is_rejected_without_launch(investigation, tmp_path):
    from perfsage.workbench.contracts import WorkbenchError
    from threading import Event
    case = investigation
    with case['store'].db() as db:
        job = dict(db.execute('SELECT * FROM jobs WHERE id=?', (case['job'],)).fetchone())
    prepared = inquiry._prepare(case['store'], lambda *a: None, job, '为什么供给不足', [], None, lambda: False)
    endpoints = inquiry._endpoints(case['store'], job)
    endpoint = endpoints[0]
    case['trace'].write_bytes(case['trace'].read_bytes() + b'changed after admission')
    with pytest.raises(WorkbenchError) as error:
        asyncio.run(inquiry._execute(endpoint, 5, prepared, '为什么供给不足', [], tmp_path, lambda: None, Event(),
            capacity_root=case['store'].root / 'codrax-capacity'))
    assert error.value.code == 'source_changed' and error.value.status == 409
    assert not case['record'].exists()


@pytest.mark.skipif(not os.environ.get('CODRAX_TEST_EXECUTABLE'), reason='explicit external codrax CLI acceptance')
def test_actual_codrax_reads_synthetic_trace(investigation, monkeypatch, tmp_path):
    """Real CLI/native Trace tools, separate from fake-process regression evidence."""
    from perfsage.vnext.result_store import ResultReader
    case = investigation
    content = (
        '# tracer: nop\n'
        'demo-123 (123) [000] .... 0.990000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=demo next_pid=123 next_prio=120\n'
        'demo-123 (123) [000] .... 1.000000: tracing_mark_write: B|123|Choreographer#doFrame 500\n'
        'demo-123 (123) [000] .... 1.002000: sched_switch: prev_comm=demo prev_pid=123 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
        'timer-44 (44) [000] .... 1.030000: sched_wakeup: comm=demo pid=123 prio=120 target_cpu=000\n'
        'idle-0 (0) [000] .... 1.035000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=demo next_pid=123 next_prio=120\n'
        'demo-123 (123) [000] .... 1.040000: tracing_mark_write: E\n'
        'demo-123 (123) [000] .... 1.050000: sched_switch: prev_comm=demo prev_pid=123 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
    ).encode()
    case['trace'].write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    with case['store'].db(write=True) as db:
        asset = dict(db.execute("SELECT * FROM assets WHERE kind='trace'").fetchone())
        manifest = json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?', (asset['dataset_id'],)).fetchone()[0])
        manifest['entries'][0].update(size=len(content), sha256=sha, fingerprint=_fingerprint(case['trace'].stat()))
        db.execute('UPDATE assets SET sha256=?,size=? WHERE id=?', (sha, len(content), asset['id']))
        db.execute('UPDATE datasets SET manifest=? WHERE id=?', (json.dumps(manifest), asset['dataset_id']))
        config = json.loads(db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()[0])
        config['codrax'].update(timeout_seconds=600, executables=[dict(id='actual-local-codrax',
            path=os.environ['CODRAX_TEST_EXECUTABLE'], args=['--request', '{request_prompt}', '--htrace', '{trace_path}',
                                                         '--root-causes-out', '{output_json}'])])
        db.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), case['profile']))
    value = ResultReader(case['analysis']).read()
    value['sources'][0]['sha256'] = sha
    write_result(case['analysis'], value)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(), case['job']))
    backfill(case['store'], case['job'])
    originals = {path: path.read_bytes() for path in case['store'].project_dir(case['project']['id']).rglob('*') if path.is_file()}
    with case['store'].db() as db:
        jobs = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
        artifacts = [tuple(row) for row in db.execute('SELECT * FROM artifacts')]
    original = inquiry._answer
    rounds = []
    def capture(path, source=None):
        rounds.append(path)
        log = (path.parent / 'process.log').read_bytes()
        (tmp_path / 'actual-codrax-process.log').write_bytes(log)
        (tmp_path / 'actual-codrax-answer.md').write_bytes(path.read_bytes())
        (tmp_path / ('actual-codrax-process-%s.log' % len(rounds))).write_bytes(log)
        (tmp_path / ('actual-codrax-answer-%s.md' % len(rounds))).write_bytes(path.read_bytes())
        return original(path, source)
    monkeypatch.setattr(inquiry, '_answer', capture)
    response = invoke(case, '深入分析 vsync ID 500：原报告是供给不足，请解释为什么，核实Runnable、Sleep和实际Running时间；如果不支持原结论请明确指出。')
    assert response.status_code == 200, response.text
    assert response.json()['provider'] == 'codrax'
    (tmp_path / 'actual-http-result.json').write_text(json.dumps(response.json(), ensure_ascii=False), 'utf-8')
    log = (tmp_path / 'actual-codrax-process.log').read_text('utf-8', errors='replace')
    assert '调用' in log and 'trace_query' in log, 'real codrax did not invoke its native Trace query tool'
    assert '7.000' in log and '28.000' in log, 'native time-window facts missing from actual tool evidence'
    if os.environ.get('CODRAX_TEST_FOLLOWUP'):
        followup = invoke(case, '继续解释为什么唤醒后的5ms没有运行，原来的供给不足能确认吗？',
            inquiry_context=response.json()['inquiry_context'], history=[dict(role='user', content='深入分析 vsync ID 500 的供给不足'),
                dict(role='assistant', content=response.json()['reply'])])
        assert followup.status_code == 200 and followup.json()['provider'] == 'codrax', followup.text
        (tmp_path / 'actual-http-followup.json').write_text(json.dumps(followup.json(), ensure_ascii=False), 'utf-8')
        log = (tmp_path / 'actual-codrax-process-2.log').read_text('utf-8', errors='replace')
        assert 'trace_query' in log and '5.000' in log, 'followup did not recheck native Runnable evidence'
    assert originals == {path: path.read_bytes() for path in originals}
    assert set(originals) == {path for path in case['store'].project_dir(case['project']['id']).rglob('*') if path.is_file()}
    with case['store'].db() as db:
        assert jobs == [tuple(row) for row in db.execute('SELECT * FROM jobs')]
        assert artifacts == [tuple(row) for row in db.execute('SELECT * FROM artifacts')]
    assert not list((case['store'].root / 'tmp').glob('codrax-inquiry-*'))
