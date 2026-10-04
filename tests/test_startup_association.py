from perfsage.startup_association import associate_desktop_clicks,desktop_clicks
from perfsage.startup_guest import locate_guest_startups
from perfsage.startup_auto import scan_startups
from test_startup_auto import _line


def launch(app='com.app',time=200):
    return dict(application_name=app,start_us=50,activation_us=time,first_frame_us=300,
                milestone_evidence=dict(start='application_lifecycle_start_not_input_up'))


def click(time=100,**kw):
    return dict(time_us=time,thread_id=1,process_id=1,source='harmony_desktop_UP',**kw)


def test_unique_and_prewarmed_bind_uses_desktop_click():
    row=associate_desktop_clicks([launch()],[click()])[0]
    assert row['start_us']==100
    assert row['desktop_association']['method']=='unique_temporal_candidate'


def test_two_apps_one_click_is_ambiguous_even_when_filtering_later():
    rows=associate_desktop_clicks([launch('a'),launch('b')],[click()])
    assert all(r['desktop_association']['status']=='ambiguous' and r['start_us']==50 for r in rows)


def test_two_clicks_one_app_is_ambiguous():
    row=associate_desktop_clicks([launch()],[click(100),click(120)])[0]
    assert row['desktop_association']['status']=='ambiguous'


def test_explicit_package_disambiguates_and_forwarded_up_is_ignored():
    clicks=[click(package='a'),dict(time_us=110,source='android_launcher_UP')]
    rows=associate_desktop_clicks([launch('a'),launch('b')],clicks)
    assert rows[0]['desktop_association']['method']=='explicit_package'
    assert rows[1]['desktop_association']['status']=='unmatched'


def test_configured_delay_and_unrelated_touch():
    assert associate_desktop_clicks([launch(time=2000)],[click()],dict(max_click_to_launch_ms=1))[0]['desktop_association']['status']=='unmatched'
    facts=dict(thread_names={7:'com.app'},slices=[dict(id='x',thread_id=7,
        start_us=100,end_us=200,name='DispatchTouchEvent type=1')])
    assert desktop_clicks(facts)==[]


def test_guest_in_binary_facts_uses_harmony_up_and_aosp_flow():
    specs=[(1,100,120,'DispatchTouchEvent type=1'),
           (1,105,110,'startSceneFromIcon bundleName:container'),
           (42,50,70,'bindApplication'),(42,200,220,'activityStart'),
           (42,230,240,'activityResume'),(44,260,280,'eglSwapBuffers')]
    facts=dict(start_us=0,end_us=1000,thread_names={1:'SceneBoard',42:'com.app',44:'RenderThread'},
        thread_process_ids={1:1,42:42,44:42},slices=[dict(id=str(i),thread_id=t,
            name=n,start_us=a,end_us=b) for i,(t,a,b,n) in enumerate(specs)])
    row=locate_guest_startups(facts,'capture.sys')[0]
    assert row['start_us']==100 and row['platform']=='aosp'
    assert row['render_thread_ids']==[44] and row['first_frame_us']==280
    assert row['response_us'] is None


def test_guest_focus_thread_can_differ_from_process_leader():
    facts=dict(start_us=0,end_us=1000,
        thread_names={1:'SceneBoard',42:'com.app',77:'com.app',44:'RenderThread'},
        thread_process_ids={1:1,42:77,77:77,44:77},slices=[
            dict(id='up',thread_id=1,start_us=100,end_us=120,name='DispatchTouchEvent type=1'),
            dict(id='focus',thread_id=42,start_us=200,end_us=220,name='MSG_WINDOW_FOCUS_CHANGED hasFocus=true'),
            dict(id='swap',thread_id=44,start_us=260,end_us=280,name='eglSwapBuffers')])
    row=locate_guest_startups(facts,'capture.sys')[0]
    assert row['thread_id']==42 and row['application_process_id']==77
    assert row['render_thread_ids']==[44] and row['start_us']==100
    assert row['main_thread_evidence']['event_id']=='focus'
    facts['slices']=facts['slices'][1:]
    assert locate_guest_startups(facts,'capture.sys')==[]


def test_guest_desktop_binder_and_focus_loss_are_not_startup_targets():
    facts=dict(start_us=0,end_us=1000,thread_names={1:'SceneBoard',42:'com.android.launcher3'},
        thread_process_ids={1:1,42:99},slices=[
            dict(id='up',thread_id=1,start_us=100,end_us=120,name='DispatchTouchEvent type=1'),
            dict(id='focus',thread_id=42,start_us=200,end_us=220,name='MSG_WINDOW_FOCUS_CHANGED')])
    assert locate_guest_startups(facts,'capture.sys')==[]
    facts['thread_names'][42]='Binder:99_2'
    assert locate_guest_startups(facts,'capture.sys')==[]
    facts['thread_names'][42]='guest.home'
    config=dict(max_click_to_launch_ms=5000,guest_desktop_names=['guest.home'])
    assert locate_guest_startups(facts,'capture.sys',association_config=config)==[]
    facts['thread_names'][42]='com.app'
    facts['slices'][1]['name']='MSG_WINDOW_FOCUS_CHANGED hasFocus=false'
    assert locate_guest_startups(facts,'capture.sys')==[]


def test_text_harmony_desktop_without_android_up(tmp_path):
    path=tmp_path/'capture.ftrace'
    path.write_text(''.join([
        _line(1,1,1.,'B','DispatchTouchEvent type=1'),
        _line(1,1,1.01,'B','startSceneFromIcon bundleName:container'),
        _line(42,42,.9,'B','bindApplication'),
        _line(42,42,1.2,'B','activityStart'),
        _line(42,42,1.3,'B','activityResume'),
        _line(44,42,1.4,'C','QueuedBuffer - com.app/Main#0|1')]),encoding='utf-8')
    row=scan_startups(path)[0]
    assert row['start_us']==1_000_000 and row['response_anchor_us']>=row['start_us']
    assert row['milestone_evidence']['start']=='harmony_desktop_UP_to_AOSP_launch'
