from perfsage.startup_platform import select_startup_platform
from perfsage.startup_presentation import resolve_startup_presentation, HarmonyPresentationIndex
from perfsage.workbench.assistant import requested_frame_platform
from perfsage.vnext.platform_scope import select_platform_metrics


def test_guest_selection_keeps_aosp_rules_and_composes_desktop():
    rows=[dict(platform='harmony'),dict(platform='aosp')]
    selected=select_startup_platform(rows,'guest')
    assert len(selected)==1 and selected[0]['platform']=='aosp'
    assert selected[0]['desktop_platform']=='harmony'
    assert selected[0]['application_environment']=='guest'
    assert 'desktop_platform' not in rows[1]
    assert requested_frame_platform('分析卓易通内安卓应用启动')=='guest'
    metrics=[dict(metric_kind='jank',source_id='s',scope=dict(platform=p)) for p in ('aosp','openharmony')]
    assert select_platform_metrics(metrics,'guest')[0]==metrics[:1]


def test_guest_reuses_harmony_response_and_aosp_draw_fallback(monkeypatch):
    calls=[]
    monkeypatch.setattr(HarmonyPresentationIndex,'first',lambda self,pid,a,b:None)
    def desktop(self,pid,a,b):
        calls.append(pid)
        return dict(presentation_us=110,application_vsync_id='2629',vsync_id='3711')
    monkeypatch.setattr(HarmonyPresentationIndex,'desktop_first',desktop)
    row=dict(platform='aosp',desktop_platform='harmony',thread_id=99,application_process_id=99,
        desktop_application_process_id=42,start_us=0,activation_us=90,response_us=None,
        first_frame_us=None,complete_us=200,milestone_evidence=dict(first_frame='not_observed'))
    data=dict(end_us=200,thread_process_ids={99:99,100:99,42:42},thread_names={100:'RenderThread'},
        slices=[dict(id='main',thread_id=99,name='Choreographer#doFrame 7',start_us=110,end_us=125),
                dict(id='draw',thread_id=100,name='DrawFrame 7',start_us=120,end_us=150)])
    result=resolve_startup_presentation(row,data)
    assert calls==[42] and result['response_us']==110 and result['first_frame_us']==150
    assert result['milestone_evidence']['first_frame']=='application_draw_completed_fallback'
    monkeypatch.setattr(HarmonyPresentationIndex,'desktop_first',lambda *args:None)
    data['slices'].append(dict(id='swap',thread_id=42,name='eglSwapBuffers',start_us=1,end_us=10))
    result=resolve_startup_presentation(row,data)
    assert result['response_us'] is None # never substitute AOSP desktop fallback
