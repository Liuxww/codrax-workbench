from perfsage.startup_presentation import HarmonyPresentationIndex
from perfsage.startup_presentation import resolve_startup_presentation


def test_desktop_response_requires_post_click_transaction_not_earlier_surface():
    data=facts()
    # The existing surface/fence at 60 is earlier than the clicked desktop callback.
    def span(id,tid,a,b,name,parent=None):
        return dict(id=id,thread_id=tid,process_id=tid,start_us=a,end_us=b,name=name,parent_id=parent)
    data['slices'] += [
        span('callback',42,70,80,'H:ReceiveVsync name:WM_42 vsyncId:2629'),
        span('tx',42,75,76,'H:MarshRSTransactionData transactionFlag:[42,951]','callback'),
        span('rs-callback',1,81,90,'H:ReceiveVsync name:rs vsyncId:3711'),
        span('cmd',1,82,83,'H:RSMainThread::ProcessCommandUni [42,951]','rs-callback'),
        span('render-new',2,91,98,'H:Render vsyncId:3711'),
        span('draw-new',2,92,95,'H:RSSurfaceRenderNodeDrawable::OnDraw[desktop], id:123','render-new'),
        span('commit-new',3,99,105,'H:CommitLayers vsyncId:3711'),
        span('fence-new',3,100,101,'H:PresentFence_0 1163','commit-new'),
        span('wait-new',4,102,110,'H:Waiting for PresentFence_0 1163')]
    index=HarmonyPresentationIndex(data)
    assert index.first(42,0,120)['presentation_us']==60
    response=index.desktop_first(42,0,120)
    assert response['presentation_us']==110
    assert response['application_vsync_id']=='2629' and response['vsync_id']=='3711'
    assert response['fence_serial']=='1163'
    data['slices']=[s for s in data['slices'] if s['id']!='cmd']
    assert HarmonyPresentationIndex(data).desktop_first(42,0,120) is None


def test_aosp_first_completed_owned_draw_without_presentation():
    from perfsage.startup_milestones import startup_phase_data, first_frame_label
    row=dict(platform='aosp',thread_id=42,application_process_id=42,start_us=0,
             activation_us=20,response_us=10,first_frame_us=None,complete_us=100,
             milestone_evidence=dict(first_frame='not_observed'))
    data=dict(end_us=100,thread_process_ids={42:42,44:42,99:99},
              thread_names={44:'RenderThread',99:'RenderThread'},slices=[
        dict(id='other',thread_id=99,start_us=21,end_us=25,name='DrawFrame'),
        dict(id='ui',thread_id=42,start_us=30,end_us=40,name='draw'),
        dict(id='main',thread_id=42,start_us=29,end_us=40,name='Choreographer#doFrame 7'),
        dict(id='rt',thread_id=44,start_us=35,end_us=50,name='DrawFrame 7'),
        dict(id='open',thread_id=44,start_us=22,end_us=28,name='DrawFrame',incomplete=True)])
    result=resolve_startup_presentation(row,data)
    assert result['first_frame_us']==50
    assert result['first_frame_evidence']['event_id']=='rt'
    assert result['render_thread_ids']==[44]
    assert first_frame_label(result)=='首帧绘制完成'
    phases=startup_phase_data(result)['phase_status']
    assert phases[1]['duration_ms']==.04 and phases[1]['status']=='observed'
    assert '绘制完成' in phases[1]['definition']
    data['slices']=[s for s in data['slices'] if s['id']!='rt']
    assert resolve_startup_presentation(row,data)['first_frame_us']==40
    data['slices']=[dict(id='empty',thread_id=42,start_us=30,end_us=40,name='Choreographer#doFrame 1')]
    assert resolve_startup_presentation(row,data)['first_frame_us'] is None


def test_aosp_draw_fallback_preserves_presentation_and_rejects_invalid_draws():
    row=dict(platform='aosp',thread_id=42,render_thread_ids=[44,99],application_process_id=42,
             start_us=0,activation_us=20,response_us=10,first_frame_us=70,complete_us=100,
             milestone_evidence=dict(first_frame='application_QueuedBuffer_not_present_fence'))
    data=dict(end_us=100,thread_process_ids={42:42,44:42,99:99},slices=[
        dict(id='async',thread_id=44,start_us=21,end_us=25,name='DrawFrame',async_marker=True),
        dict(id='counter',thread_id=44,start_us=21,end_us=25,name='DrawFrame',marker_type='C'),
        dict(id='other',thread_id=99,start_us=22,end_us=30,name='DrawFrame'),
        dict(id='old',thread_id=44,start_us=10,end_us=19,name='DrawFrame'),
        dict(id='late',thread_id=44,start_us=90,end_us=110,name='DrawFrame'),
        dict(id='main',thread_id=42,start_us=29,end_us=40,name='Choreographer#doFrame 7'),
        dict(id='draw',thread_id=44,start_us=30,end_us=60,name='DrawFrame 7')])
    assert resolve_startup_presentation(row,data)['first_frame_us']==60
    data['slices'].append(dict(id='swap',thread_id=44,start_us=40,end_us=50,name='eglSwapBuffers'))
    result=resolve_startup_presentation(row,data)
    assert result['first_frame_us']==50
    assert result['milestone_evidence']['first_frame']=='application_swapBuffers_fallback'
    data['slices'].pop()
    row['milestone_evidence']['first_frame']='externally_observed_presentation'
    assert resolve_startup_presentation(row,data)['first_frame_us']==70


def test_aosp_window_desktop_fallback_requires_unique_owned_launcher():
    row=dict(platform='aosp',thread_id=42,render_thread_ids=[44],start_us=10,
        response_us=None,response_anchor_us=20,first_frame_us=60,complete_us=100,
        milestone_evidence=dict(start='external_Excel_interval_start',
            response='desktop_presentation_not_observed',first_frame='application_QueuedBuffer_not_present_fence'))
    data=dict(end_us=100,thread_names={20:'system_server',66:'com.android.launcher3',67:'RenderThread',42:'app',44:'RenderThread'},
        thread_process_ids={20:20,66:66,67:66,42:42,44:42},slices=[
            dict(id='input-swap',thread_id=20,start_us=11,end_us=12,name='eglSwapBuffers'),
            dict(id='desktop-swap',thread_id=67,start_us=15,end_us=18,name='eglSwapBuffers'),
            dict(id='app-swap',thread_id=44,start_us=50,end_us=60,name='eglSwapBuffers')])
    result=resolve_startup_presentation(row,data)
    assert result['response_us']==18 and result['first_frame_us']==60
    assert result['response_evidence']['event_id']=='desktop-swap'
    assert result['milestone_evidence']['response']=='desktop_owned_swapBuffers_fallback'
    data['thread_names'][70]='com.other.launcher';data['thread_process_ids'][70]=70
    assert resolve_startup_presentation(row,data)['response_us'] is None
    data['thread_names'].pop(70);data['thread_process_ids'].pop(70)
    data['slices']=[s for s in data['slices'] if s['id']!='desktop-swap']
    assert resolve_startup_presentation(row,data)['response_us'] is None


def facts():
    def s(id,tid,a,b,name,parent=None):
        return dict(id=id,thread_id=tid,start_us=a,end_us=b,name=name,parent_id=parent)
    return dict(slices=[
        s('owner',1,10,11,'H:RSUniRender::QuickPrepare:[photos0] nodeId[123] pid[42]'),
        s('render',2,20,40,'H:Render vsyncId:3750'),
        s('draw',2,25,30,'H:RSSurfaceRenderNodeDrawable::OnDraw[photos0](0,0), id:123','render'),
        s('commit',3,42,50,'H:CommitLayers rate:60,vsyncId:3750,size:3'),
        s('repaint',3,43,49,'H:Repaint','commit'),
        s('fence',3,44,45,'H:PresentFence_0 1202','repaint'),
        s('wait',4,45,60,'H:Waiting for PresentFence_0 1202'),
        s('unrelated',4,40,46,'H:Waiting for PresentFence_0 1201')])


def test_identifier_chain_not_nearest_fence():
    link=HarmonyPresentationIndex(facts()).first(42,0,100)
    assert link['presentation_us']==60
    assert link['fence_serial']=='1202' and link['vsync_id']=='3750'
    assert link['timestamp_source']=='present_fence_wait_end'
    assert HarmonyPresentationIndex(facts()).first(99,0,100) is None


def test_same_composition_surface_selection_is_independent_of_set_order():
    data=facts()
    data['slices'] += [dict(id='owner2',thread_id=1,start_us=10,end_us=11,
                           name='QuickPrepare: nodeId[456] pid[42]'),
                      dict(id='draw2',thread_id=2,start_us=24,end_us=29,
                           name='RSSurfaceRenderNodeDrawable::OnDraw[other] id:456',parent_id='render')]
    index=HarmonyPresentationIndex(data)
    index.nodes[42]=['123','456']
    first=index.first(42,0,100)
    index.nodes[42]=['456','123']
    second=index.first(42,0,100)
    assert first==second
    assert first['presentation_us']==60 and first['draw']['id']=='draw2'


def test_desktop_owner_overrides_dispatcher_but_missing_fence_stays_unknown():
    from perfsage.startup_presentation import resolve_startup_presentation
    data=facts()
    data.update(end_us=100,thread_names={},thread_process_ids={42:42,9:999})
    row=dict(thread_id=99,application_process_id=99,platform='aosp',start_us=0,
             first_frame_us=80,response_us=None,desktop_click_thread_id=9,
             desktop_application_process_id=42,milestone_evidence={})
    resolved=resolve_startup_presentation(row,data)
    assert resolved['response_us']==60
    assert resolved['boundary_diagnostics']['desktop_process_id']==42
    data['slices']=[s for s in data['slices'] if s['id']!='wait']
    data.pop('_startup_presentation_index')
    assert resolve_startup_presentation(row,data)['response_us'] is None


def test_android_dispatcher_process_is_not_used_as_desktop_owner():
    from perfsage.startup_presentation import resolve_startup_presentation
    data=facts()
    data.update(end_us=100,thread_names={},thread_process_ids={99:99,9:42})
    row=dict(thread_id=99,application_process_id=99,platform='aosp',start_us=0,
             first_frame_us=80,response_us=None,desktop_click_thread_id=9,
             milestone_evidence={'start':'launcher_publishMotionEvent_ACTION_UP'})
    resolved=resolve_startup_presentation(row,data)
    assert resolved['response_us'] is None
    assert resolved['boundary_diagnostics']['desktop_process_id'] is None


def test_no_cross_vsync_or_missing_wait_promotion():
    data=facts();data['slices'][3]['name']='H:CommitLayers vsyncId:3751'
    assert HarmonyPresentationIndex(data).first(42,0,100) is None
    data=facts();data['slices']=[s for s in data['slices'] if s['id']!='wait']
    assert HarmonyPresentationIndex(data).first(42,0,100) is None


def test_invalid_parent_and_window_end_are_not_correlated():
    data=facts();data['slices'][1]['end_us']=24
    assert HarmonyPresentationIndex(data).first(42,0,100) is None
    assert HarmonyPresentationIndex(facts()).first(42,0,55) is None


def test_startup_locator_uses_both_fence_boundaries():
    from perfsage.startup_harmony import locate_startups
    from perfsage.startup_milestones import response_observed
    data=facts()
    data.update(start_us=0,end_us=100,thread_names={42:'org.example.app',7:'SceneBoard'},
                thread_process_ids={42:42,7:7})
    for item in data['slices']:
        item.update(thread_name='RS',depth=0,path=[item['name']])
    specs=[('launch',42,15,16,'MainThread::HandleLaunchApplication',None),
           ('seed',42,17,18,'JsUIAbility::OnStart',None),
           ('bundle',42,15,18,'HandleLaunchAbility ##org.example.app',None),
           ('up',7,1,5,'DispatchTouchEvent type=1',None),
               ('icon',7,2,4,'startSceneFromIcon bundleName:org.example.app','up'),
               ('desktop_callback',7,5,6,'H:ReceiveVsync name:WM_7 vsyncId:2629',None),
               ('desktop_transaction',7,5.2,5.3,'H:MarshRSTransactionData transactionFlag:[7,951]','desktop_callback'),
               ('desktop_rs_callback',1,5.4,6,'H:ReceiveVsync name:rs vsyncId:3749',None),
               ('desktop_command',1,5.5,5.6,'H:RSMainThread::ProcessCommandUni [7,951]','desktop_rs_callback'),
           ('desktop_owner',1,5,6,'QuickPrepare:[desktop] nodeId[456] pid[7]',None),
           ('desktop_render',2,6,9,'H:Render vsyncId:3749',None),
           ('desktop_draw',2,7,8,'RSSurfaceRenderNodeDrawable::OnDraw[desktop](0,0), id:456','desktop_render'),
           ('desktop_commit',3,9,12,'CommitLayers vsyncId:3749',None),
           ('desktop_fence',3,10,11,'H:PresentFence_0 1201','desktop_commit'),
           ('desktop_wait',4,11,14,'Waiting for PresentFence_0 1201',None)]
    data['slices'] += [dict(id=id,thread_id=tid,start_us=a,end_us=b,name=name,parent_id=parent,
                           thread_name='test',depth=0,path=[name])
                       for id,tid,a,b,name,parent in specs]
    row=locate_startups(data,'example.sys')[0]
    assert row['start_us']==1 and row['response_us']==14 and row['first_frame_us']==60
    assert response_observed(row)
    assert row['complete_us'] is None


def test_shared_guest_and_excel_presentation_boundaries():
    from perfsage.startup_presentation import resolve_startup_presentation
    data=facts()
    desktop=[]
    for span in data['slices']:
        if span['id']=='unrelated':continue
        s=dict(span,id='desktop_'+span['id'],start_us=span['start_us']/5,end_us=span['end_us']/5,
               name=span['name'].replace('pid[42]','pid[7]').replace('123','456')
                    .replace('3750','3749').replace('1202','1201'),
               parent_id='desktop_'+span['parent_id'] if span.get('parent_id') else None)
        desktop.append(s)
    data['slices']+=desktop
    data.update(end_us=100,thread_process_ids={42:42,7:7})
    row=dict(thread_id=42,application_process_id=42,platform='aosp',start_us=1,
             activation_us=17,first_frame_us=50,complete_us=100,desktop_click_thread_id=7,
             milestone_evidence=dict(start='external_Excel_interval_start',
                 response='desktop_presentation_not_observed',
                 first_frame='application_QueuedBuffer_not_present_fence',complete='external_Excel_interval_end'))
    resolved=resolve_startup_presentation(row,data)
    assert resolved['response_us']==12 and resolved['first_frame_us']==60
    assert resolved['complete_us']==100
    assert resolved['presentation_links']['application']['fence_serial']=='1202'
    # Without application RS ownership, do not borrow the desktop fence.
    data['slices']=[s for s in data['slices'] if s['id']!='owner']
    data.pop('_startup_presentation_index',None)
    data['thread_process_ids'][44]=42
    data['slices'].extend([dict(id='main',thread_id=42,start_us=21,end_us=30,name='Choreographer#doFrame 7'),
                          dict(id='rt',thread_id=44,start_us=25,end_us=36,name='DrawFrame 7'),
                          dict(id='swap',thread_id=44,start_us=26,end_us=35,name='eglSwapBuffers')])
    resolved=resolve_startup_presentation(row,data)
    assert resolved['response_us']==12 and resolved['first_frame_us']==35
    assert resolved['milestone_evidence']['first_frame']=='application_swapBuffers_fallback'
    assert resolved['presentation_links'].get('application') is None
    row['complete_us']=None
    assert resolve_startup_presentation(row,data)['complete_us'] is None
