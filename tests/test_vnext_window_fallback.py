from perfsage.vnext import window_fallback,llm_runner
import json


def _row(number):
    return dict(window=dict(row=number,start_ms=100,end_ms=120,
        local_trace='capture.ftrace',application_name='播放器'),
        status='analyzed',findings=[],frame_decision=dict(kind='long_frame',representative=dict(
            name='Choreographer#doFrame 7',thread_id=12,start_ns=100_000_000,
            end_ns=120_000_000)),details=[])


def test_multiple_llm_endpoints_share_queue_and_codrax_checks_unproven_candidates(monkeypatch,tmp_path):
    rows=[_row(2),_row(3),_row(4)]
    monkeypatch.setenv('TEST_LLM_KEY_1','secret')
    monkeypatch.setenv('TEST_LLM_KEY_2','secret')
    visited=[]
    def ask(endpoint,row,timeout):
        visited.append((endpoint['id'],row['window']['row']))
        if row['window']['row']==3:return None
        return dict(conclusion='measure高负载',evidence_status='candidate',source='llm',
            endpoint_id=endpoint['id'])
    monkeypatch.setattr(window_fallback,'_ask_llm',ask)
    monkeypatch.setattr(window_fallback,'validate_codrax',lambda value:dict(
        enabled=True,max_tasks_per_run=10,timeout_seconds=5,
        executables=[dict(id='codrax-1')]))
    codrax_rows=[]
    def fake_execute(endpoint,task_dir,request,timeout):
        codrax_rows.append(request['observation_id'])
        return dict(result=dict(conclusions=[dict(causal_qualifier='proven',summary='线程锁竞争',
            cause='线程锁竞争',evidence=['lock'],impact_ms=10)]))
    monkeypatch.setattr(window_fallback,'execute_codrax',fake_execute)
    config=dict(window_llm=dict(enabled=True,max_tasks_per_run=10,timeout_seconds=5,
        endpoints=[dict(id='llm-1',url='https://example.com/v1/chat/completions',
            model='x',api_key_env='TEST_LLM_KEY_1'),dict(id='llm-2',
            url='https://example.com/v1/chat/completions',model='y',
            api_key_env='TEST_LLM_KEY_2')]),codrax={},budgets=dict(max_trace_bytes=1000000))
    window_fallback.apply_fallbacks(rows,config,tmp_path)
    assert len(visited)==3
    assert codrax_rows==['window-2','window-3','window-4']
    assert rows[0]['fallback']['source']=='codrax'
    assert rows[1]['fallback']['source']=='codrax'


def test_unresolved_fence_window_is_not_presented_as_proven_cause():
    from perfsage.vnext.window_report import _window_finding
    row=_row(2);row['conclusion']='送显间隔仍待定位'
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['hypotheses'][0]['summary']=='长帧原因待确认'


def test_long_frame_without_buffer_still_receives_fallback(monkeypatch,tmp_path):
    from perfsage.vnext.window_report import _window_finding
    row=_row(2)
    row['renderthread_submission']=dict(attribution='same_process',thread_ids=[13],markers=[])
    row['details']=[dict(frame=row['frame_decision']['representative'],evidence_status='insufficient',
                        hypothesis=dict(status='insufficient',reason='阻塞线程现有事实无法进入确定性根因分支'),result={})]
    window_fallback.apply_fallbacks([row],{},tmp_path)
    assert row['conclusion']=='长帧原因待确认'
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['hypotheses'][0]['reason']=='阻塞线程现有事实无法进入确定性根因分支'
    seen=[]
    monkeypatch.setattr(window_fallback,'_llm_config',lambda _:dict(enabled=True,
        endpoints=[dict(id='test')],max_tasks_per_run=1,timeout_seconds=5))
    def ask(endpoint,current,timeout):
        seen.append(current['window']['row'])
        return dict(conclusion='线程锁竞争',evidence_status='supported',source='llm')
    monkeypatch.setattr(window_fallback,'_ask_llm',ask)
    window_fallback.apply_fallbacks([row],{},tmp_path)
    assert seen==[2]
    assert _window_finding(row)[0]['hypotheses'][0]['summary']=='线程锁竞争'


def test_unconfirmed_blocker_explains_missing_branch_and_fact_coverage():
    from perfsage.vnext.investigation import analyze_observation
    blocker=dict(states_ns=dict(runnable=8_000_000,sleep=2_000_000),
                 unknown_ns=1_000_000,functions=[],resource_context={})
    fact=dict(states_ns=dict(sleep=10_000_000),functions=[],sleep_investigation=dict(
        top_blocker=dict(thread_id=13,thread_name='worker',contribution_ns=10_000_000,
            result=blocker,representative_segment=dict(blocked_function='postAndWait'))))
    observation=dict(observation_id='long',thread_id=12,start_ns=0,end_ns=10_000_000)
    hypotheses,_,_=analyze_observation(observation,fact)
    hypothesis=hypotheses[0]
    assert hypothesis['status']=='insufficient'
    assert '未观察到可比较的并发 Running 线程' in hypothesis['reason']
    assert '完整函数 0/0' in hypothesis['reason']
    assert '未知时长 1.00 ms' in hypothesis['reason']
    assert '自身 Sleep 2.00 ms 已排除' in hypothesis['reason']
    assert hypothesis['sleep_detail']['analysis_diagnostic']['states_ns']['runnable']==8_000_000


def test_llm_cannot_turn_uncited_claim_into_window_cause(monkeypatch):
    monkeypatch.setenv('TEST_LLM_KEY_1','secret')
    row=_row(2)
    row['details']=[dict(frame=dict(thread_id=12),states_ms={'running':10.0},result={})]
    endpoint=dict(id='llm-1',url='https://example.com/v1/chat/completions',
                  model='test',api_key_env='TEST_LLM_KEY_1')
    class Reply:
        def __init__(self,value):self.value=value
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self):return json.dumps({'choices':[{'message':{'content':json.dumps(
            self.value)}}]}).encode()
    monkeypatch.setattr(llm_runner,'urlopen',lambda *args,**kwargs:Reply(dict(
        status='explained',cause='未观察到的文件 IO 阻塞',evidence_ids=['unknown'])))
    assert window_fallback._ask_llm(endpoint,row,5) is None
