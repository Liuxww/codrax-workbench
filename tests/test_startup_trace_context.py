from perfsage.startup_trace_view import _context_threads,startup_trace_view,_layout_slices


def test_desktop_and_rs_are_context_not_inferred_app_owners():
    facts=dict(thread_names={1:'SceneBoard',2:'render_service',3:'RSUniRender',4:'Other'},
               thread_process_ids={1:1,2:2,3:2,4:4},slices=[
        dict(thread_id=1,start_us=10,end_us=20,name='startSceneFromIcon bundleName:com.app'),
        dict(thread_id=1,start_us=5,end_us=25,name='DispatchTouchEvent type=1'),
        dict(thread_id=2,start_us=15,end_us=30,name='RSMainThread::DoComposition'),
        dict(thread_id=3,start_us=20,end_us=35,name='PresentFence'),
        dict(thread_id=4,start_us=10,end_us=30,name='SwapBuffers')])
    desktop,rs=_context_threads(dict(application_name='com.app'),facts,0,40)
    assert desktop==[1] and rs==[2,3]
    assert 4 not in rs


def test_chart_keeps_app_first_without_fixed_post_first_frame_tail():
    row=dict(start_us=10,first_frame_us=40,complete_us=None,evidence_end_us=100,
             thread_id=5,application_name='com.app',trace_path='missing.sys',
             flow_analysis=dict(stages=[]),execution_tracks=[],slices=[],
             milestone_evidence=dict(start='launcher_DispatchTouchEvent_UP_bundle_link',
                response='desktop_presentation_not_observed'),response_us=20)
    specs=[(5,20,40,'app work'),(1,10,30,'startSceneFromIcon bundleName:com.app'),
           (2,50,90,'PresentFence'),(2,15,95,'unrelated composition'),
           (1,20,80,'unrelated desktop work')]
    facts=dict(thread_names={5:'com.app',1:'SceneBoard',2:'render_service'},
        thread_process_ids={5:5,1:1,2:2},states=[],slices=[dict(id=str(i),thread_id=t,
            thread_name=str(t),start_us=a,end_us=b,name=n,depth=0,path=[n])
            for i,(t,a,b,n) in enumerate(specs)])
    view=startup_trace_view(row,facts)
    assert view['thread_order'][0]=='5'
    assert view['duration_ms']==.03
    assert view['context_thread_ids']==dict(desktop=[1],rs=[2])
    assert not view['relations']
    assert any(m['label']=='点击抬手' for m in view['milestones'])
    assert not any(m['label']=='响应' for m in view['milestones'])
    assert [p['label'] for p in view['phase_status']]==['响应','首帧','完成']
    assert all(p['duration_ms'] is None for p in view['phase_status'])
    assert not any('unrelated' in e['name'] for t in view['tracks'] for e in t['events'])
    assert not any(e['name']=='PresentFence' for t in view['tracks'] for e in t['events'])


def test_crossing_async_marker_is_not_a_child_of_short_parent():
    events=[dict(id=i,kind='slice',thread_key='1',ts_us=a,dur_us=b-a,
                 parent_event_id=p,depth=1)
            for i,a,b,p in [('parent',0,20,None),('drawnCompleted',10,50,'parent'),
                            ('next',20,40,None),('child',25,30,'next')]]
    rows=_layout_slices(events)
    assert rows[1]['parent_event_id'] is None
    assert rows[1]['ts_us']==10 and rows[1]['dur_us']==40
    for left in rows:
        for right in rows:
            if left is right or left['depth']!=right['depth']:continue
            assert min(left['ts_us']+left['dur_us'],right['ts_us']+right['dur_us'])<=max(left['ts_us'],right['ts_us'])


def test_first_desktop_frame_and_owned_rs_only_and_independent_report_track():
    row=dict(start_us=10,first_frame_us=60,complete_us=100,evidence_end_us=100,
             thread_id=5,application_name='com.app',trace_path='missing.sys',
             flow_analysis=dict(stages=[]),execution_tracks=[],slices=[],milestone_evidence={})
    specs=[(5,20,80,'H:drawnCompleted reportTime:123'),
           (1,10,15,'startSceneFromIcon bundleName:com.app'),
           (1,16,25,'ReceiveVsync'),(1,18,22,'desktop layout'),
           (1,30,40,'ReceiveVsync'),(1,32,35,'later layout'),
           (2,26,29,'RSMainThread::DoComposition'),
           (2,27,28,'QuickPrepare pid[1] nodeId[99]'),
           (2,62,69,'RSMainThread::DoComposition'),
           (2,63,64,'QuickPrepare pid[5] nodeId[88]'),
           (2,70,79,'RSMainThread::DoComposition'),
           (2,71,72,'QuickPrepare pid[5] nodeId[88]')]
    facts=dict(thread_names={5:'com.app',1:'SceneBoard',2:'render_service'},
        thread_process_ids={5:5,1:1,2:2},states=[],slices=[dict(id=str(i),thread_id=t,
            thread_name=str(t),start_us=a,end_us=b,name=n,depth=0,path=[n],async_marker='drawnCompleted' in n)
            for i,(t,a,b,n) in enumerate(specs)])
    view=startup_trace_view(row,facts)
    assert view['thread_order'][0]=='5'
    assert not any(t['thread_key']=='async:5:drawnCompleted' for t in view['tracks'])
    events=[e for t in view['tracks'] for e in t['events']]
    assert any(e['name']=='desktop layout' for e in events)
    assert not any(e['name']=='later layout' for e in events)
    assert len([e for e in events if e['name']=='RSMainThread::DoComposition'])==2
    assert all(not s['presentation_confirmed'] for s in view['rs_frame_selection'])


def test_three_phases_use_presentation_not_submission():
    row=dict(start_us=10,response_us=20,first_frame_us=60,complete_us=100,evidence_end_us=100,
             thread_id=5,application_name='com.app',trace_path='missing.sys',
             flow_analysis=dict(stages=[]),execution_tracks=[],slices=[],
             milestone_evidence=dict(start='launcher_input_up',response='launcher_correlated_present_fence',
                 first_frame='application_correlated_present_fence',complete='external_Excel_interval_end'))
    facts=dict(thread_names={5:'com.app'},thread_process_ids={5:5},states=[],slices=[])
    view=startup_trace_view(row,facts)
    assert [p['duration_ms'] for p in view['phase_status']]==[.01,.04,.04]
    row['milestone_evidence']['first_frame']='application_RS_transaction_not_present_fence'
    view=startup_trace_view(row,facts)
    assert [p['duration_ms'] for p in view['phase_status']]==[.01,None,None]
