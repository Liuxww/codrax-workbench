from perfsage.startup_harmony import locate_startups
from perfsage.startup_analysis import describe_startup,analyze_startups
from perfsage.startup_report import render_startup_report


def _facts(submit=True):
    specs=[(42,100,160,'MainThread::HandleLaunchApplication'),
           (42,170,200,'JsAbilityStage::LoadModule'),
           (42,200,220,'JsAbilityStage::OnCreate'),
           (42,230,250,'JsUIAbility::OnStart'),
           (42,250,320,'JsUIAbility::OnForeground'),
           (42,260,280,'JsUIAbility::OnSceneCreated'),
           (42,330,400,'PageRouterManager::RunPage'),
           (42,340,360,'JsiDeclarativeEngine::LoadPageSource'),
           (99,120,130,'MarshRSTransactionData'),
           (99,410,430,'SwapBuffers')]
    if submit:specs.append((42,420,440,'MarshRSTransactionData'))
    return dict(start_us=50_000,end_us=1_000_000,
        thread_names={42:'org.example.app',99:'render_service'},thread_process_ids={42:42,99:99},
        slices=[dict(id=str(i),thread_id=t,thread_name='org.example.app' if t==42 else 'render_service',
            name=n,start_us=a*1000,end_us=b*1000,depth=0,parent_id=None,path=[n])
            for i,(t,a,b,n) in enumerate(specs)],
        states=[dict(thread_id=42,start_us=50_000,end_us=1_000_000,state='Running')])


def test_harmony_observed_stages_and_submission_not_global_rs():
    facts=_facts();records=locate_startups(facts,'app.sys')
    assert len(records)==1
    record=records[0]
    assert record['start_us']==100_000 and record['first_frame_us']==440_000
    assert record['complete_us'] is None
    row=describe_startup(record,facts)
    assert row['startup_type']=='cold'
    labels=[s['stage'] for s in row['flow_analysis']['stages']]
    assert '窗口创建' in labels and 'ABC 字节码加载' in labels
    assert not row['flow_analysis']['completion_observed']
    html=render_startup_report(analyze_startups([row]))
    assert '鸿蒙应用启动分析' in html and 'Activity 启动' not in html
    assert '首帧提交' in html
    assert '响应</td><td>未观测' in html


def test_harmony_no_submission_is_observation_not_completion():
    facts=_facts(False);record=locate_startups(facts,'app.sys')[0]
    assert record['first_frame_us'] is None
    row=describe_startup(record,facts)
    assert not row['flow_analysis']['completion_observed']


def test_harmony_ordinary_frames_not_a_launch():
    facts=_facts();facts['slices']=[s for s in facts['slices'] if 'JsUIAbility' not in s['name']]
    assert locate_startups(facts,'app.sys')==[]


def test_harmony_app_filter():
    assert locate_startups(_facts(),'app.sys',application='other')==[]


def test_shell_assistant_is_not_a_startup_target():
    facts=_facts()
    facts['thread_names'][42]='shell_assistant'
    assert locate_startups(facts,'app.sys')==[]
    facts['thread_names'][42]='unknown'
    facts['slices'].append(dict(thread_id=42,name='HandleLaunchAbility ##com.huawei.shell_assistant',
                              start_us=165_000,end_us=225_000))
    assert locate_startups(facts,'app.sys')==[]


def test_harmony_comparison_does_not_invent_zero_input_response():
    facts=_facts()
    target=describe_startup(locate_startups(facts,'target.sys')[0],facts)
    baseline=describe_startup(locate_startups(facts,'base.sys',side='baseline')[0],facts)
    result=analyze_startups([target,baseline])
    assert 'response' not in result['applications'][0]['metrics']


def test_launcher_bundle_up_and_desktop_submission_boundary():
    facts=_facts()
    facts['thread_names'][7]='SceneBoard'
    facts['thread_process_ids'][7]=7
    specs=[(7,70,95,'DispatchTouchEvent id:0 type=1'),
           (7,75,90,'startSceneFromIcon bundleName:org.example.app'),
           (7,96,99,'SwapBuffers'),
           (42,165,225,'HandleLaunchAbility ##org.example.app')]
    facts['slices'] += [dict(id='extra'+str(i),thread_id=t,thread_name=facts['thread_names'][t],
        name=n,start_us=a*1000,end_us=b*1000,path=[n],depth=0,parent_id=None)
        for i,(t,a,b,n) in enumerate(specs)]
    row=locate_startups(facts,'app.sys')[0]
    assert row['start_us']==70_000 and row['response_us'] is None
    assert row['desktop_submission_us']==99_000
    assert row['milestone_evidence']['response']=='desktop_presentation_not_observed'
    facts['slices']=[s for s in facts['slices'] if s['name']!='SwapBuffers']
    row=describe_startup(locate_startups(facts,'app.sys')[0],facts)
    assert 'response' not in row['durations_ms']
    assert 'present' not in row['durations_ms']


def test_old_swap_proxy_cannot_become_response_latency():
    facts=_facts();record=locate_startups(facts,'app.sys')[0]
    record['response_us']=120_000
    record['milestone_evidence']['start']='launcher_input_up'
    record['milestone_evidence']['response']='launcher_swapBuffers'
    row=describe_startup(record,facts)
    assert row['response_us'] is None
    assert 'response' not in row['durations_ms']
    assert 'present' not in row['durations_ms']
    assert all(s['phase']=='startup_work' for s in row['time_budget'])


def test_explicit_presentation_boundary_is_preserved():
    facts=_facts();record=locate_startups(facts,'app.sys')[0]
    record['response_us']=120_000
    record['milestone_evidence']['start']='launcher_input_up'
    record['milestone_evidence']['response']='launcher_correlated_present_fence'
    row=describe_startup(record,facts)
    assert row['durations_ms']['response']==20
    assert row['durations_ms']['present']==320
