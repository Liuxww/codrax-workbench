"""Buffer generation, bounded work and code/Fence contract through actual ABI."""
import hashlib,re
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _source,_config
from test_native_buffer_backpressure import trace as base_trace,QUEUE,packet
from test_native_optimization_evidence import context as base_context,findings


def trace(path,*,acquire=True,seq='7',early_release=False,async_work=False,reacquire=False,render=False,startup=False):
    base_trace(path,render=render)
    lines=path.read_text(encoding='utf8').splitlines(keepends=True)
    if startup:lines=[line for line in lines if '0.800000000:' not in line and '0.805000000:' not in line]
    def event(t,body):lines.append(f'CompThread_0-300 (200) [002] .... {t:.9f}: {body}\n')
    def call(a,b,name):event(a,'print: B|200|'+name);event(b,'print: E|200')
    if startup:
        for t,tid,pid,name,body in [
            (.930,2,2,'launcher','print: B|2|publishMotionEvent(inputChannel=com.launcher/home, action=1)'),
            (.931,2,2,'launcher','print: E'),(.935,1,1,'system_server','print: B|1|startActivityInner'),
            (.936,1,1,'system_server','print: E'),(.940,1,1,'system_server','print: C|1|Start proc: com.example.app'),
            (.950,100,100,'com.example.app','print: B|100|bindApplication'),(.955,100,100,'com.example.app','print: E'),
            (.960,100,100,'com.example.app','print: B|100|activityStart'),(.965,100,100,'com.example.app','print: E'),
            (.975,100,100,'com.example.app','print: B|100|activityResume'),(.980,100,100,'com.example.app','print: E')]:
            lines.append(f'{name}-{tid} ({pid}) [003] .... {t:.9f}: {body}\n')
    if acquire:
        call(.995,1.0,f'H:AcquireBuffer name: appSurface queueId: {QUEUE}')
        call(.996,.999,f'H:acquire buffer sequence: {seq} desiredPresentTimestamp: 0 isAotuTimestamp: 1')
    if reacquire:
        call(.985,.989,f'H:AcquireBuffer name: appSurface queueId: {QUEUE}')
        call(.986,.988,f'H:acquire buffer sequence: {seq} desiredPresentTimestamp: 0 isAotuTimestamp: 1')
    call(1.040,1.055,'ConsumerSubmit')
    if async_work:
        event(1.060,'print: S|200|RecordStats|2');event(1.125,'print: F|200|RecordStats|2')
    else:call(1.060,1.125,'RecordStats')
    if early_release:call(1.130,1.132,f'H:ReleaseBuffer name: appSurface queueId: {QUEUE} seq: 7')
    lines.sort(key=lambda x:float(re.search(r' (\d+\.\d+): ',x)[1]));path.write_text(''.join(lines),encoding='utf8')
    return path


def mark(path,start,end,name):
    lines=path.read_text(encoding='utf8').splitlines()
    a=next(i+1 for i,s in enumerate(lines) if f'{start:.9f}:' in s and name in s)
    b=next(i+1 for i,s in enumerate(lines) if f'{end:.9f}:' in s and 'CompThread_0-300' in s and 'print: E' in s)
    return dict(thread_id=300,start_ns=round(start*1e9),end_ns=round(end*1e9),name=name,source_lines=[a,b])


def execute(root,*,kind='trace',mutate=None,context_enabled=True,**options):
    root.mkdir(parents=True,exist_ok=True);path=trace(root/'buffer.ftrace',startup=kind=='startup',**options)
    source=_source('buffer',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    context=base_context(root,source)
    context['scope']['thread_id']=101 if options.get('render') else 100
    context['build']['components']=[dict(component='graphic_surface',
        repository='https://github.com/openharmony/graphic_graphic_surface',
        commit='173b05e1bd01657f1743e97bf24427a3855e7e15',mapping_evidence='synthetic-device-build',
        capture=dict(format='atrace',namespace='host'))]
    code=root/'consumer.cpp';code.write_text('void consume() {\nSubmitRead(buffer, releaseFence);\nRecordStats();\nconsumer->ReleaseBuffer(buffer, releaseFence);\n}\n',encoding='utf8')
    context['change_site']=dict(context.pop('enablement_site'),path='src/consumer.cpp',snapshot_path=str(code),
        sha256=hashlib.sha256(code.read_bytes()).hexdigest(),symbol='consume',line=2)
    contract=dict(schema='buffer-release-contract/1',queue_id=QUEUE,buffer_sequence='7',evidence_ref='synthetic-reviewed-resource-effects',
        release=mark(path,1.135,1.145,f'H:ReleaseBuffer name: appSurface queueId: {QUEUE} seq: 7'),
        acquire=mark(path,.995,1.,f'H:AcquireBuffer name: appSurface queueId: {QUEUE}') if options.get('acquire',True) else {},
        last_use=dict(name='ConsumerSubmit',start_ns=1_040_000_000,end_ns=1_055_000_000),
        independent_work=dict(name='RecordStats',start_ns=1_060_000_000,end_ns=1_125_000_000),
        last_use_semantics='submission_complete_no_later_cpu_access',fence_protocol='forward_covering_release_fence',
        work_effects='no_buffer_fence_or_ordering_dependencies',error_contract='release_once_same_fence_on_all_paths',
        buffer_expression='buffer',fence_expression='releaseFence',submit_function='SubmitRead',work_function='RecordStats')
    context['buffer_release']=contract
    if mutate:mutate(context)
    if context_enabled:source['optimization_evidence']=context
    config=_config('frame_duration');config['frame_platform']='guest'
    if kind=='startup':
        config['_native_startup_execution']=dict(application='com.example.app',synthetic=False,stop_at_first_frame=True)
    rows=[dict(row=2,source_id='buffer',kind='fence-gap',platform='guest',application_name='com.example.app',
        start_ns=1_000_000_000,end_ns=1_161_000_000,threshold_ms=33.3)] if kind=='fence-gap' else []
    manifest=dict(run_id='buffer-solution',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'buffer-solution','buffer-solution',native_unit.implementation_identity(),kind=kind,rows=rows)
    request['input_assets']=[dict(source,cache_directory=str(root/'facts'))]
    return native_unit.execute(request)['analysis']


def proposal(analysis):
    return next(p for row in findings(analysis) for p in row.get('native_optimization_proposals',[]) if p['recipe_id']=='buffer_release')


@pytest.mark.parametrize('kind',['trace','fence-gap'])
@pytest.mark.parametrize('render',[False,True])
def test_real_abi_binds_generation_work_and_same_pending_fence(tmp_path,kind,render):
    a=execute(tmp_path,kind=kind,render=render);p=proposal(a)
    assert p['research_level']==2 and p['readiness']=='ready_for_implementation'
    change=p['code_changes'][0]
    assert change['before'].splitlines()[2]==change['after'].splitlines()[1]
    assert change['before'].splitlines()[0]==change['after'].splitlines()[0]
    assert change['observed_work_wait_overlap_ns']==65_000_000
    assert change['fence_signal_required_before_release'] is False
    assert p['root_cause_id']=='bufferqueue_wait' and p['expected_effect']['estimated_gain_ns'] is None
    assert p['code_change_approved'] is False
    row,old=packet(a);assert old['delay_owner_claim'] is False
    assert row['primary_conclusion']==row['hypotheses'][0]


def test_startup_uses_same_buffer_release_admission(tmp_path):
    assert proposal(execute(tmp_path,kind='startup',render=True))['research_level']==2


@pytest.mark.parametrize('options',[dict(acquire=False),dict(seq='8'),dict(early_release=True),dict(async_work=True),dict(reacquire=True)])
def test_incomplete_conflicting_reused_or_async_facts_cannot_promote(tmp_path,options):
    p=proposal(execute(tmp_path,**options))
    assert p['research_level']==1 and p['unresolved_gaps']


@pytest.mark.parametrize('mutate',[
    lambda c:c['buffer_release'].update(fence_protocol='invalid_fence'),
    lambda c:c['buffer_release'].update(work_effects='uses_buffer'),
    lambda c:c['buffer_release'].update(last_use_semantics='last_use_unknown'),
    lambda c:c['buffer_release'].update(error_contract='may_release_twice'),
    lambda c:c['buffer_release'].update(queue_id='4'),
    lambda c:c['buffer_release'].update(buffer_sequence='9'),
    lambda c:c['buffer_release']['independent_work'].update(start_ns=1_059_000_000),
    lambda c:c['change_site'].update(sha256='0'*64),
    lambda c:c['build']['components'][0].update(commit='0'*40),
])
def test_resource_and_source_contract_is_required(tmp_path,mutate):
    assert proposal(execute(tmp_path,mutate=mutate))['research_level']==1


def test_code_cannot_replace_the_release_fence(tmp_path):
    def mutate(c):
        site=c['change_site'];path=Path(site['snapshot_path'])
        path.write_text(path.read_text(encoding='utf8').replace('ReleaseBuffer(buffer, releaseFence)','ReleaseBuffer(buffer, invalidFence)'),encoding='utf8')
        site['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    p=proposal(execute(tmp_path,mutate=mutate))
    assert p['research_level']==1 and p['solution_evidence_reason']=='buffer_change_block_not_reviewed'


def test_no_source_contract_keeps_native_generation_but_not_a_final_solution(tmp_path):
    a=execute(tmp_path,context_enabled=False);p=proposal(a)
    assert p['research_level']==1
    facts=p['evidence_refs'][0]['release_facts']
    assert facts['status']=='generation_observed' and facts['last_cpu_use']=='unknown'
    assert facts['release_fence_coverage']=='unknown'


def test_added_facts_and_advice_do_not_change_primary_hypotheses_or_statistics(tmp_path):
    before=execute(tmp_path,context_enabled=False);after=execute(tmp_path)
    x,_=packet(before);y,_=packet(after)
    assert x['primary_conclusion']==y['primary_conclusion'] and x['hypotheses']==y['hypotheses']
    for k in ['metrics','groups','formal_groups','ledgers','jank_detection','frame_inventory']:
        assert before.get(k)==after.get(k)
