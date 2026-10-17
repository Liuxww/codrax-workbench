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


















