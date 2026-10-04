from perfsage.startup_presentation import HarmonyPresentationIndex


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
