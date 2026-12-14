import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import frame_followup as follow
from perfsage.vnext.finding_evidence import evidence_id
from perfsage.vnext.operation_graph import investigate as run_graph


def sample(state='running', identity='f', platform='android'):
    source=dict(side='target', test_case_name='case', test_case_execution_id='1', format='text_ftrace')
    frame=dict(side='target', observation_id=identity, source_id='s', thread_id=42, test_case='case',
               start_ns=100, end_ns=200, frame_metrics=dict(vsync_id=77),
               scope=dict(platform=platform, test_case_execution_id='1'),
               comparison=dict(codrax_context=dict(basis='original_traces', baseline_frame_confirmed=False,
                   frame_correspondence='not_established',target=dict(start_ns=1,end_ns=300))))
    attr=dict(target_tid=42, primary=dict(state=state,phase='before_callback',kind='state_increase',
              target_ns=40,delta_ns=30), phases=[dict(phase='before_callback',target=dict(start_ns=100,end_ns=160))])
    return frame,source,True,dict(status='partial',attribution=attr)


@pytest.mark.parametrize('platform',['openharmony','android','guest'])
def test_target_only_without_operation_window(monkeypatch,tmp_path,platform):
    frame,source,complete,inv=sample(platform=platform)
    if platform=='guest':
        frame['scope'].update(application_environment='guest',platform='android')
    book={}
    follow.record_question(book,frame,source,complete,inv)
    queries=[]
    def execute(request,*,cancelled):
        queries.append(request)
        return dict(operation_scheduler=dict(covered_ns=60,running_ns=40),
                    operation_state_slices=[dict(name='layout',running_ns=10)])
    inputs=SimpleNamespace(run=tmp_path,configuration={},compute_admission=None,
        borrow=lambda ids,check:nullcontext({'s':source}),execute_uncached=execute)
    monkeypatch.setattr(follow,'export_frame_window',lambda *a,**kw:dict(complete=True))
    result=follow.investigate(book,'op',inputs,lambda:None,has_flow=False,has_endpoint=True,limit=3,application='app')
    assert result['route']=='no_operation_window' and result['reads']==1
    query,=queries
    assert (query['thread_id'],query['start_ns'],query['end_ns'])==(42,100,160)
    item,=result['questions']
    fact=item['fact']
    assert fact['scope']=='single_side' and fact['side']=='target' and fact['layer']==platform
    assert fact['point']=='layout' and fact['point_ns']==10 and item['status']=='partial'
    assert item['evidence_id']==evidence_id('op',fact) and 'baseline' not in fact
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('issue',['incomplete','lost','wrong_thread','wrong_execution','overrun','explained'])
def test_blocked_or_already_explained_never_reads(issue):
    frame,source,complete,inv=sample()
    if issue=='lost':source['trace_integrity']=dict(status='loss_observed')
    if issue=='wrong_thread':frame['thread_id']=99
    if issue=='wrong_execution':source['test_case_execution_id']='another'
    if issue=='overrun':frame['start_ns']=101
    if issue=='explained':inv['status']='explained'
    book={}
    follow.record_question(book,frame,source,issue!='incomplete',inv)
    result=follow.investigate(book,'op',object(),lambda:None,has_flow=False,has_endpoint=False,limit=2,application='app')
    assert not result['reads'] and not result['questions']


def test_distinct_questions_same_operation_and_budget(monkeypatch):
    book={}
    for state,name in [('sleep','a'),('running','b'),('running','c'),('d','d')]:
        follow.record_question(book,*sample(state,name))
    monkeypatch.setattr(follow,'_inspect',lambda *a:dict(reason='incomplete_scheduler'))
    result=follow.investigate(book,'op',object(),lambda:None,has_flow=False,has_endpoint=False,limit=2,application='app')
    assert [q['observation_id'] for q in result['questions']]==['a','b','d']
    assert [q['status'] for q in result['questions']]==['blocked','blocked','deferred']
    assert result['reads']==2
    assert result['not_sampled']==1 and result['questions'][1]['group_size']==2


def test_group_replacement_and_scoped_tool_receipt():
    book={}
    for name,delta in [('a',10),('b',30),('c',20)]:
        frame,source,complete,inv=sample('running',name)
        inv['attribution']['primary']['delta_ns']=delta
        if name=='c':
            inv['attribution']['primary']['kind']='unknown_cpu_execution'
        follow.record_question(book,frame,source,complete,inv)
    result=follow.investigate(book,'op',object(),lambda:None,has_flow=True,has_endpoint=True,limit=2,application='app')
    assert result['not_sampled']==1
    assert [q['observation_id'] for q in result['questions']]==['b','c']
    fact=dict(kind='measurement',source_id='s',side='target',thread_id=42,start_ns=100,end_ns=200,
              family='frequency_thermal',observation_id='b',durations={'running':'1 ms'})
    revision=dict(input_id='rev',supplemental_evidence={'T1':fact,'T2':dict(fact,observation_id='c',thread_id=43)})
    row=dict(operation_evidence=dict(frame_followup=result,operation_summary=revision))
    first,second=follow.review_results(row,'op')['questions']
    assert first['status']=='partial' and first['evidence_id']==evidence_id('op',fact)
    assert second['status']=='open' and 'evidence_id' not in second


def test_cancel_not_downgraded_to_missing_evidence(monkeypatch):
    book={}
    follow.record_question(book,*sample())
    def cancel(*args):
        raise native_unit.NativeUnitCancelled('stop')
    monkeypatch.setattr(follow,'_inspect',cancel)
    with pytest.raises(native_unit.NativeUnitCancelled):
        follow.investigate(book,'op',object(),lambda:None,has_flow=False,has_endpoint=True,limit=1,application='app')


@pytest.mark.parametrize('observed',[False,True])
def test_review_can_collect_missing_witness_once_in_same_graph(observed):
    book={}
    follow.record_question(book,*sample('sleep'))
    result=follow.investigate(book,'op',object(),lambda:None,has_flow=True,has_endpoint=True,limit=2,application='app')
    assert not result['reads']
    calls=[]
    turns=[]
    async def scan(args):
        calls.append(args)
        return dict(window='T1',results=[]) if observed else dict(status='unavailable')
    async def invoke(model,messages):
        turns.append(messages)
        if len(turns)==1:
            response='{"items":[{"finding":"tentative","refs":[]}]}' if observed else '{"items":[]}'
        else:
            assert 'T1' in messages[-1].content
            response='{"withdraw":[0],"items":[]}'
        return SimpleNamespace(content=response,tool_calls=[],response_metadata={})
    model=SimpleNamespace(bind_tools=lambda tools:'tools',bind=lambda **kw:'write')
    evidence=dict(facts={},frame_followup=result,evidence_lookup=dict(followup_targets=['f']))
    answer=asyncio.run(run_graph(model,[],{'inspect_frame_window':SimpleNamespace(ainvoke=scan)},
                                 evidence,invoke,None,lambda:None))
    assert calls==[dict(observation_id='f',family='lock',offset=0)]
    assert len(turns)==1+observed
    assert answer['items']==[]
    assert not follow.review_calls(result['questions'],[],[],1)
    assert not follow.review_calls(result['questions'],['f'],[],0)


@pytest.mark.parametrize('lock_start,overlap',[(140,0),(139,1)])
def test_sleep_requires_independent_lock_interval(monkeypatch,tmp_path,lock_start,overlap):
    frame,source,complete,inv=sample('sleep')
    frame['scope']['application_environment']='guest'
    book={}
    follow.record_question(book,frame,source,complete,inv)
    calls=[]
    def execute(request,*,cancelled):
        calls.append(request)
        assert request['source']['platform']=='guest'
        if 'operation_resource_windows' in request:
            return dict(windows=[dict(frames=[dict(lock_observations=[
                dict(intervals=[dict(start_ns=lock_start,end_ns=149)])])])])
        return dict(operation_scheduler=dict(covered_ns=60,sleep_ns=40),operation_state_slices=[],
                    operation_longest_observed_wait=dict(start_ns=100,end_ns=140,state=3,
                        waker_tid=20,waker_name='peer',waker_scheduler={'running_ns':40}))
    inputs=SimpleNamespace(run=tmp_path,configuration={},compute_admission=None,
        borrow=lambda ids,check:nullcontext({'s':source}),execute_uncached=execute)
    monkeypatch.setattr(follow,'export_frame_window',lambda *a,**kw:dict(complete=True))
    result=follow.investigate(book,'op',inputs,lambda:None,has_flow=False,has_endpoint=True,limit=3,application='app')
    assert len(calls)==result['reads']==2
    item,=result['questions']
    assert item['status']=='partial' and item['reason']=='dependency_unverified'
    assert item['fact']['lock_check']['overlapping']==overlap
    assert item['lock_verdict']==('overlap_only' if overlap else 'observed_locks_excluded')
    assert 'waker_scheduler' not in item['fact']['wait']
    assert ('不重叠' in follow.describe(item['fact']))==(not overlap)
