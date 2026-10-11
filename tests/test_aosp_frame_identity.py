from perfsage.aosp_frame_identity import same_frame
from perfsage.startup_first_draw import linked_render_draws
from perfsage.vnext.window_analysis import _renderthread_swaps


def test_numbered_identity_not_nearest_time():
    assert same_frame('Choreographer#doFrame 123','DrawFrames 123')
    assert same_frame('doFrame 123','syncAndDrawFrame 123')
    assert not same_frame('Choreographer#doFrame 123','DrawFrames 124')
    assert not same_frame('Choreographer#doFrame 123','DrawFrame')


def test_startup_unknown_name_and_wrong_id_and_other_process():
    facts=dict(thread_names={2:'<...>',3:'RenderThread'},thread_process_ids={1:10,2:10,3:20},slices=[
        dict(id='m',thread_id=1,name='Choreographer#doFrame 123',start_us=1,end_us=10),
        dict(id='wrong',thread_id=2,name='DrawFrames 124',start_us=2,end_us=9),
        dict(id='foreign',thread_id=3,name='DrawFrames 123',start_us=3,end_us=11),
        dict(id='correct',thread_id=2,name='DrawFrames 123',start_us=4,end_us=12)])
    linked=linked_render_draws(dict(thread_id=1,application_process_id=10),facts,0,20)
    assert [r['id'] for r in linked]==['correct']


def test_window_unknown_render_name_uses_exact_frame_id():
    raw=dict(thread_names={'1':'app','2':'<...>'},thread_process_ids={'1':10,'2':10},functions={'2':[
        dict(name='DrawFrames 124',start_ns=2,end_ns=7),
        dict(name='eglSwapBuffers',start_ns=3,end_ns=4),
        dict(name='DrawFrames 123',start_ns=8,end_ns=15),
        dict(name='eglSwapBuffers',start_ns=9,end_ns=10)]})
    frame=dict(thread_id=1,do_frame_vsync_id=123,start_ns=1,end_ns=5,process_id=10)
    result=_renderthread_swaps(raw,0,20,[1],[frame])
    assert result['association']=='frame_vsync_id'
    assert [r['start_ns'] for r in result['markers']]==[9]
