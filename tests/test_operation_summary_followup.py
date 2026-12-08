from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest

from perfsage.vnext import operation_radar_work, operation_summary_followup
from perfsage.vnext.summary_editor import fact_html


def test_followup_model_connection_failure_uses_optional_failure_contract(monkeypatch):
    from openai import APIConnectionError
    failure = APIConnectionError(request=httpx.Request('POST', 'http://127.0.0.1/'))

    async def disconnected(*args, **kwargs):
        raise failure

    monkeypatch.setattr(operation_summary_followup, 'request_report_json', disconnected)
    with pytest.raises(RuntimeError, match='APIConnectionError') as error:
        operation_summary_followup.choose_requests({}, '', [{'ref': 'q1'}], lambda: None)
    assert error.value.__cause__ is failure


def test_model_selection_cannot_exceed_the_investigation_budget(monkeypatch):
    async def select(settings,prompt,payload,check,*,validate,**kwargs):
        return validate({'requests':['q1','q1','q2']})

    monkeypatch.setattr(operation_summary_followup,'request_report_json',select)
    facts=[{'ref':'q1'},{'ref':'q2'}]
    assert operation_summary_followup.choose_requests({},'',facts,lambda:None,limit=2)==['q1','q2']
    with pytest.raises(ValueError,match='request budget'):
        operation_summary_followup.choose_requests({},'',facts,lambda:None,limit=1)


def test_all_reviewed_frames_reach_native_work_and_resources_without_model_selection(monkeypatch,tmp_path):
    from perfsage.vnext import operation_agent_summary, operation_frame_work, operation_ledger, operation_resources

    frames={f'f{i}':dict(start_ns=0,end_ns=(8+i)*1_000_000) for i in range(4)}
    frames['sub-ms']=dict(start_ns=0,end_ns=5_400_000)
    reviews=[dict(observation_id=identity, side='target', frame_id=i, execution_id='same',
                  admitted=[dict(start_ns=0,end_ns=5_000_000,state=0)])
             for i,identity in enumerate(frames)]
    plan=SimpleNamespace(directory=tmp_path,rows=frames,source_inputs=None)
    calls=[]

    def choose(*args,**kwargs):
        pytest.fail('model must not select fourth- or fifth-step evidence')

    def frame_work(plan,check,*,frame_reviews):
        calls.append(('work',len(frame_reviews)))
        rows=[dict(row,candidates=row['admitted'],comparison=dict(
            before_frame=dict(scheduler={}),in_frame=dict(scheduler={'runnable_ns':{'delta_ns':4_000_000}})))
              for row in frame_reviews]
        return dict(rows=rows,focus_windows=[],source_windows={})

    def resources(inputs,plan,flow,work,check,*,background,on_demand):
        calls.append(('resources',len(work['rows'])))
        return None

    monkeypatch.setattr(operation_summary_followup,'choose_requests',choose)
    monkeypatch.setattr(operation_frame_work,'build_frame_work_comparison',frame_work)
    monkeypatch.setattr(operation_ledger,'frame_step_evidence',lambda *args:([],[]))
    monkeypatch.setattr(operation_ledger,'comparison_ledger',lambda *args,**kwargs:{})
    monkeypatch.setattr(operation_ledger,'step_evidence',lambda *args,**kwargs:([],[]))
    monkeypatch.setattr(operation_ledger,'supplement_render_waits',lambda *args:None)
    monkeypatch.setattr(operation_ledger,'handoff_dependency_resources',lambda *args:None)
    monkeypatch.setattr(operation_radar_work,'collect',lambda *args,**kwargs:[])
    monkeypatch.setattr(operation_resources,'collect_targeted',resources)
    monkeypatch.setattr(operation_resources,'targeted_resource_artifact',lambda _: {})
    for renderer in ('render_file_io','render_runnable','render_resource_assessments'):
        monkeypatch.setattr(operation_resources,renderer,lambda _: '')

    operation_agent_summary._measure_operation_comparison(
        tmp_path,plan,dict(operation_id='op'),{},None,dict(rows=reviews),lambda:None)
    assert calls==[('work',5),('resources',5)]


def _radar(identifier, frame, start, wait, mechanism=None, point=None):
    end = start+wait
    dependency = dict(kind='scoped_sleep',name='ransmitThread',start_ns=start,end_ns=end,
        wait_ns=wait,mechanism=mechanism,point=point,function_ns=15_272_000 if point else None)
    wake = dict(start_ns=start,end_ns=end,waker_name='ransmitThread',waker_tid=7,
                operation_sleep_investigation=dict(status='blocker_verified' if not mechanism else 'root_verified'))
    return dict(observation_id=identifier,frame_id=frame,side='target',execution_id='a',decision='retain',
                references=[],focal=dict(status='measured',scheduler={},dependencies=[dependency],wakeups=[wake]))


def test_pre_frame_waits_merge_by_owner_and_keep_distinct_root_evidence():
    a = _radar('a',4452,0,135_094_000,'cpu_supply')
    b = _radar('b',4519,0,115_661_000,'function_load','lcom')
    witness = _radar('w',4195,0,4_895_000)
    witness['focal']['dependencies']=[]
    ledger=dict(transitions=dict(target_only_jank=[]),radar_before_frame=[a,b,witness])
    *_, problems = operation_radar_work.problems(ledger)
    item, = problems
    assert item.target_count==2 and item.frames=={'a','b'}
    assert item.html.count('主线程在绘帧前等待')==1 and item.html.count('4195')==1
    assert all(text in item.html for text in ('4452','135.094','4519','115.661','lcom','15.272'))


def test_model_followup_reuses_verified_worker_window_and_never_rewrites_old_receipt(monkeypatch,tmp_path):
    old = _radar('f',4519,10_000_000,20_000_000)
    outside = _radar('out',4195,90_000_000,10_000_000)
    evidence = dict(execution_flow=dict(stages=[dict(execution_id='a',windows={'s':[0,60_000_000]})]),
       comparison_ledger=dict(frames=[dict(identity=id,source_id='s') for id in ('f','out')],
           transitions=dict(target_only_jank=[]),radar_before_frame=[old,outside]))
    wait = operation_radar_work.problems(evidence['comparison_ledger'])[-1][0]
    evidence['summary_html'] = '<p>17 vs 10</p>'+fact_html(wait.html,wait.source,wait.target_count,wait.delta_ns)
    async def select(settings,prompt,payload,check,*,validate,**kwargs):
        assert payload==[dict(ref='q1',frames=1,wait_ms=20)]
        return validate({'requests':['q1','q1']})
    def native(plan,requests,check):
        assert requests==[('s',7,dict(start_ns=10_000_000,end_ns=30_000_000,worker_scope=True))]
        return {('s',7,10_000_000,30_000_000):dict(status='root_verified',
            name='worker',wait_ns=12_000_000,mechanism='cpu_supply')}
    monkeypatch.setattr(operation_summary_followup,'request_report_json',select)
    monkeypatch.setattr(operation_summary_followup.operation_sleep,'investigate',native)
    (tmp_path/'operation-summaries').mkdir()
    context=SimpleNamespace(run=tmp_path,publication_guard=nullcontext,
        manifest=dict(sources=[dict(source_id='s')],config={}))
    operation=dict(operation_id='operation-x',app_name='微信',test_scene_name='聊天/列表',atom_scene_operation='打开:会话')
    out=operation_summary_followup.supplement(context,operation,evidence,{},None,lambda:None)
    assert out['followup_receipt']==dict(status='verified',requested=1,verified=1)
    assert 'worker' in out['summary_html'] and '12.000' in out['summary_html']
    assert out['summary_html'].startswith('<p>17 vs 10</p>')
    assert 'downstream_wait' not in old['focal']['wakeups'][0]
    assert out['comparison_ledger_path']=='operation-summaries/operation-微信-聊天_列表-打开_会话-x-followup.json'
    assert (tmp_path/out['comparison_ledger_path']).is_file()



def test_single_version_followup_queries_only_selected_unmeasured_sample(monkeypatch,tmp_path):
    import json
    from perfsage.vnext import single_version_summary as single

    key=('app','case','op')
    first=dict(id='i1',frames=2,sample=dict(source_id='capture',thread_id=4,frame_id=8,
        start_ns=100,end_ns=200,impact_ns=50,kind='function_load'))
    second=dict(id='i2',frames=1,sample=dict(first['sample'],frame_id=9,trace_observations={'point':'existing'}))
    directory=tmp_path/'version-summary'
    directory.mkdir()
    path=directory/'single-version-evidence.json'
    packet=dict(operation=list(key),findings=[first,second])
    path.write_text(json.dumps(dict(version=dict(findings=[first]),operations=[packet])),encoding='utf8')

    def select(settings,prompt,payload,check):
        assert payload==[dict(ref='q1',kind='function_load',frames=2,impact_ns=50)]
        return ['q1']
    def collect(context,packets,frames,check,*,selected_only):
        assert selected_only
        inspected, = packets[key]['findings']
        assert inspected['id']=='i1'
        inspected['sample']['trace_observations']={'point':'measured'}
    monkeypatch.setattr(operation_summary_followup,'choose_requests',select)
    monkeypatch.setattr(single,'_trace_samples',collect)
    monkeypatch.setattr(single,'_render',lambda packet,**_:repr(packet))
    context=SimpleNamespace(run=tmp_path,publication_guard=nullcontext)
    operation=dict(app_name='app',test_scene_name='case',atom_scene_operation='op',
                   operation_evidence={'summary_html':'first'})
    result=dict(overview=dict(operation_comparison=dict(rows=[operation]),agent_version_summary={'html':'version'}))
    revised=single._supplement_unmeasured_samples(context,result,{},lambda:None)['overview']
    assert 'measured' in revised['agent_version_summary']['html']
    assert 'existing' in revised['operation_comparison']['rows'][0]['operation_evidence']['summary_html']
    assert operation['operation_evidence']['summary_html']=='first'
