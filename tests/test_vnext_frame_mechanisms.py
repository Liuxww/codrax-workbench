from perfsage.vnext.frame_mechanisms import (
    build_frame_mechanism_context, frame_mechanism_hypotheses)
from perfsage.vnext.legacy_report_adapter import adapt


def _finding(platform, functions, identity='frame-1'):
    return dict(observation_id=identity, metric_id='metric-'+identity, metric_kind='jank',
        side='target', count=1, start_ns=0, end_ns=70_000_000,
        scope={'platform':platform,'application':'sample'},
        result={'states_ns':{'running':60_000_000},'functions':functions},
        hypotheses=[dict(status='supported',mechanism='function_load',function='measure',
            function_detail={'name':'measure','calls':1,'exclusive_running_ns':50_000_000})])


def _function(name,start,end,**extras):
    return dict(name=name,start_ns=start,end_ns=end,
        complete=extras.pop('complete',True),
        marker_complete=extras.pop('marker_complete',True),**extras)


def _result(finding):
    return dict(analysis_mode='single_dataset',metrics=[dict(metric_id=finding['metric_id'],
        metric_kind='jank',side='target',count=1)],findings=[finding],
        groups=[dict(id='group-1',status='supported',members=[finding['observation_id']],
                     affected_metric_count=1)],
        ledgers={'overall':{'target':1,'baseline':0},
                 'by_metric_kind':{'jank':{'target':1,'baseline':0}}})


def test_dirty_update_plus_long_layout_uses_existing_three_root_slots():
    finding=_finding('openharmony',[
        _function('H:FlushDirtyNodeUpdate',100_000,500_000),
        _function('H:CustomNodeUpdate name:IndexPage,id:4',150_000,350_000),
        _function('H:FlushLayoutTask',1_000_000,57_000_000),
        _function('H:TextLayoutAlgorithm::MeasureContent[id:1]',2_000_000,8_000_000),
        _function('H:TextLayoutAlgorithm::MeasureContent[id:2]',8_000_000,10_000_000),
        _function('H:drawnCompleted reportTime:123',0,70_000_000)])
    frame=adapt(_result(finding))['frame']['items'][0]
    roots=frame['target']['analysis_results']
    assert roots[0]['root_cause']=='measure高负载'
    assert roots[1]['root_cause']=='IndexPage 脏节点刷新触发长时间布局'
    assert roots[1]['impact_duration_ms']==56
    assert len(roots)==2  # Nested text measurements are not another root.
    assert 'mechanism_observations' not in frame


def test_shader_compilation_and_gc_pause_fill_only_two_supplementary_slots():
    finding=_finding('android',[
        _function('glCompileShader',1_000_000,21_000_000),
        _function('WaitForGcToComplete',22_000_000,35_000_000),
        _function('BitmapFactory.decodeFile',36_000_000,48_000_000)])
    roots=adapt(_result(finding))['frame']['items'][0]['target']['analysis_results']
    assert len(roots)==3
    assert [row['root_cause_id'] for row in roots[1:]]==['shader_compile','gc_pause']
    assert [row['rank'] for row in roots]==[1,2,3]


def test_image_decoder_source_is_named_only_when_overlapping_real_decode():
    finding=_finding('android',[
        _function('ImageDecoder#decodeBitmap',1_000_000,23_000_000),
        _function('ID#w=900;h=600;src=/images/cover.webp',2_000_000,22_000_000)])
    roots=frame_mechanism_hypotheses(finding)
    assert roots[0]['root_cause_id']=='image_decode'
    assert roots[0]['root_cause']=='图片解码'
    assert 'cover.webp' in roots[0]['evidence']
    assert roots[0]['impact_duration_ms']==22
    finding['result']['functions']=[_function('ID#w=900;h=600;src=/images/cover.webp',
                                             2_000_000,22_000_000)]
    assert frame_mechanism_hypotheses(finding)==[]


def test_codec_title_is_stable_when_counts_files_and_durations_change():
    one=_finding('android',[_function('decodeBitmap image1.jpg',1_000_000,9_000_000)])
    many=_finding('android',[_function('decodeBitmap image2.jpg',1_000_000,7_000_000),
                             _function('decodeBitmap image3.jpg',8_000_000,15_000_000)])
    first=frame_mechanism_hypotheses(one)[0]
    second=frame_mechanism_hypotheses(many)[0]
    assert first['root_cause']==second['root_cause']=='图片解码'
    assert not any(char.isdigit() for char in first['root_cause']+second['root_cause'])
    assert '1 次' in first['evidence'] and '2 次' in second['evidence']
    assert first['impact_duration_ms']!=second['impact_duration_ms']


def test_explicit_image_encode_marker_can_form_supplementary_cause():
    finding=_finding('android',[
        _function('Bitmap.compress',1_000_000,15_000_000),
        _function('save /images/thumb.png',2_000_000,14_000_000)])
    root=frame_mechanism_hypotheses(finding)[0]
    assert root['root_cause_id']=='image_encode'
    assert root['root_cause']=='图片编码'
    assert 'thumb.png' in root['evidence']


def test_generic_measure_and_incomplete_markers_do_not_become_causes():
    finding=_finding('android',[
        _function('GC',20_000_000,30_000_000,complete=False),
        _function('measure',30_000_000,40_000_000),
        _function('drawnCompleted',0,70_000_000)])
    assert frame_mechanism_hypotheses(finding)==[]


def test_repeated_traversal_is_measured_by_union_not_sum():
    finding=_finding('android',[
        _function('performTraversals',0,10_000_000),
        _function('performTraversals',8_000_000,15_000_000)])
    roots=frame_mechanism_hypotheses(finding)
    assert roots[0]['root_cause_id']=='android_repeated_traversal'
    assert roots[0]['impact_duration_ms']==15


def test_synchronous_binder_requires_explicit_wait_and_no_generic_ipc_guess():
    finding=_finding('android',[
        _function('BinderProxy.transact',1_000_000,12_000_000,
                  states_ns={'sleep':8_000_000}),
        _function('binder transaction',15_000_000,25_000_000)])
    roots=frame_mechanism_hypotheses(finding)
    assert [row['root_cause_id'] for row in roots]==['binder_wait']
    assert roots[0]['impact_duration_ms']==8


def test_android_monitor_requires_wait_not_just_marker():
    finding=_finding('android',[
        _function('monitor contention with owner tid 42',2_000_000,17_000_000,
                  states_ns={'sleep':11_000_000}),
        _function('Lock contention',19_000_000,29_000_000,
                  states_ns={'running':10_000_000})])
    roots=frame_mechanism_hypotheses(finding)
    assert [row['root_cause_id'] for row in roots]==['android_monitor_wait']
    assert roots[0]['impact_duration_ms']==11


def test_harmony_ffrt_and_ipc_wait_require_explicit_wait():
    finding=_finding('openharmony',[
        _function('H:ffrt::wait',1_000_000,17_000_000,
                  states_ns={'sleep':12_000_000}),
        _function('H:IPCObjectProxy::SendRequest',20_000_000,38_000_000,
                  states_ns={'sleep':9_000_000}),
        _function('H:IPCObjectProxy::SendRequest',40_000_000,50_000_000,
                  states_ns={'running':10_000_000})])
    roots=frame_mechanism_hypotheses(finding)
    assert [row['root_cause_id'] for row in roots]==['harmony_ffrt_wait','harmony_ipc_wait']
    assert [row['impact_duration_ms'] for row in roots]==[12,9]


def test_harmony_service_proxy_requires_typed_ipc_pair_and_same_thread_wait():
    finding=_finding('openharmony',[
        _function('BundleMgrProxy::GetBundleInfoForSelf',1_000_000,18_000_000,
                  states_ns={'sleep':12_000_000})])
    finding['thread_id']=7
    finding['result']['binder_context']={'pairs':[dict(sender_tid=7,
        receiver_tid=22,start_ns=2_000_000,end_ns=3_000_000)]}
    roots=frame_mechanism_hypotheses(finding)
    assert roots[0]['root_cause_id']=='harmony_ipc_wait'
    assert roots[0]['root_cause']=='BundleMgrProxy::GetBundleInfoForSelf IPC 请求等待阻塞关键帧'
    finding['result']['binder_context']['pairs'][0]['sender_tid']=8
    assert frame_mechanism_hypotheses(finding)==[]


def test_irq_requires_same_cpu_residency_overlap_from_trace_engine():
    finding=_finding('android',[_function('Choreographer#doFrame',0,70_000_000)])
    finding['result']['resource_context']={'interrupt_intervals':[
        dict(family='irq',vector='123',start_ns=4_000_000,end_ns=11_000_000,
             target_running_overlap_ns=5_000_000),
        dict(family='irq',vector='456',start_ns=12_000_000,end_ns=30_000_000,
             target_running_overlap_ns=0)]}
    assert frame_mechanism_hypotheses(finding)==[]  # 5ms/70ms is too small.
    roots=frame_mechanism_hypotheses(finding,policy={'mechanism_min_impact_ratio':.05})
    assert [row['root_cause_id'] for row in roots]==['kernel_irq_123']
    assert roots[0]['impact_duration_ms']==5


def test_android_list_work_is_specific_not_generic_layout():
    finding=_finding('android',[
        _function('RV OnBindView',1_000_000,14_000_000),
        _function('RV CreateView',20_000_000,31_000_000),
        _function('Layout',40_000_000,60_000_000)])
    roots=frame_mechanism_hypotheses(finding)
    assert [row['root_cause_id'] for row in roots]==['android_rv_bind','android_rv_create']


def test_harmony_page_load_is_not_generic_js_execution():
    finding=_finding('openharmony',[
        _function('H:PageRouterManager::LoadPage',1_000_000,13_000_000),
        _function('H:ExecuteJS',20_000_000,50_000_000)])
    roots=frame_mechanism_hypotheses(finding)
    assert [row['root_cause_id'] for row in roots]==['harmony_page_load']


def test_generic_rs_composition_is_not_a_root_cause():
    finding=_finding('openharmony',[
        _function('H:RSMainThread::DoComposition',1_000_000,31_000_000),
        _function('H:Redraw',4_000_000,24_000_000)])
    assert frame_mechanism_hypotheses(finding)==[]


def test_rs_fence_wait_requires_explicit_wait_state():
    finding=_finding('openharmony',[
        _function('H:RSMainThread::DoComposition',1_000_000,31_000_000),
        _function('H:WaitFence',5_000_000,16_000_000,
                  states_ns={'sleep':9_000_000})])
    assert frame_mechanism_hypotheses(finding)[0]['root_cause_id']=='harmony_buffer_wait'


def test_dirty_recurrence_counts_only_analyzed_target_jank_frames():
    functions=[_function('H:FlushDirtyNodeUpdate',100_000,500_000),
               _function('H:CustomNodeUpdate name:IndexPage,id:4',150_000,350_000),
               _function('H:FlushLayoutTask',1_000_000,35_000_000)]
    first=_finding('openharmony',functions)
    second=_finding('openharmony',functions,'frame-2')
    context=build_frame_mechanism_context([first,second])
    roots=frame_mechanism_hypotheses(first,context=context)
    assert '2/2 帧' in roots[0]['evidence']


def test_unknown_platform_does_not_guess_mechanisms():
    assert frame_mechanism_hypotheses(_finding('',[
        _function('H:FlushLayoutTask',0,20_000_000)]))==[]


def test_empty_dirty_flush_does_not_claim_dirty_node_cause():
    finding=_finding('openharmony',[
        _function('H:FlushDirtyNodeUpdate',100_000,500_000),
        _function('H:FlushLayoutTask',1_000_000,35_000_000)])
    assert frame_mechanism_hypotheses(finding)==[]


def test_aosp_do_frame_scope_selects_android_rules_without_explicit_platform():
    finding=_finding('',[
        _function('glCompileShader',1_000_000,11_000_000)])
    finding['scope']['do_frame_vsync_id']=641508
    assert frame_mechanism_hypotheses(finding)[0]['root_cause_id']=='shader_compile'


def test_same_process_render_thread_shader_is_a_supplementary_cause():
    finding=_finding('android',[_function('Choreographer#doFrame',0,70_000_000)])
    finding['result']['associated_render_functions']=[
        _function('glCompileShader',10_000_000,27_000_000,
                  association='vsync_linked_render_thread')]
    assert frame_mechanism_hypotheses(finding)[0]['root_cause_id']=='shader_compile'


def test_unassociated_compositor_shader_is_not_attributed_to_app_frame():
    finding=_finding('android',[_function('Choreographer#doFrame',0,70_000_000)])
    finding['result']['associated_render_functions']=[
        _function('glCompileShader',10_000_000,27_000_000,
                  association='nearby_compositor')]
    assert frame_mechanism_hypotheses(finding)==[]


def test_explicit_blocker_mechanism_uses_wakeup_chain_contribution():
    finding=_finding('android',[_function('Choreographer#doFrame',0,70_000_000)])
    finding['result']['sleep_investigation']={'top_blocker':{
        'thread_id':42,'thread_name':'RenderThread','contribution_ns':15_000_000,
        'result':{'functions':[_function('glCompileShader',5_000_000,25_000_000,
                                       thread_id=42)]}}}
    roots=frame_mechanism_hypotheses(finding)
    assert roots[0]['root_cause_id']=='blocker_shader_compile'
    assert roots[0]['root_cause']=='RenderThread 线程的Shader 编译延迟主线程唤醒'
    assert roots[0]['impact_duration_ms']==15


def test_unlinked_thread_function_does_not_become_blocker_cause():
    finding=_finding('android',[_function('Choreographer#doFrame',0,70_000_000)])
    finding['result']['sleep_investigation']={'top_blocker':{
        'thread_id':42,'thread_name':'RenderThread','contribution_ns':15_000_000}}
    assert frame_mechanism_hypotheses(finding)==[]


def test_multiple_causal_blockers_still_use_at_most_two_supplementary_slots():
    finding=_finding('android',[_function('Choreographer#doFrame',0,70_000_000)])
    finding['result']['causal_dependency_functions']=[
        {'thread_id':42,'thread_name':'RenderThread','contribution_ns':20_000_000,
         'functions':[_function('glCompileShader',5_000_000,25_000_000,thread_id=42)]},
        {'thread_id':43,'thread_name':'Worker','contribution_ns':13_000_000,
         'functions':[_function('BitmapFactory.decodeFile',25_000_000,38_000_000,
                                thread_id=43)]},
        {'thread_id':44,'thread_name':'Binder:44','contribution_ns':10_000_000,
         'functions':[_function('JitCompile',38_000_000,48_000_000,thread_id=44)]}]
    roots=frame_mechanism_hypotheses(finding)
    assert len(roots)==2
    assert [row['root_cause_id'] for row in roots]==[
        'blocker_shader_compile','blocker_image_decode']


def test_perfetto_view_marks_each_displayed_mechanism_at_its_real_slice():
    functions=[_function('H:FlushDirtyNodeUpdate',100_000,500_000),
               _function('H:CustomNodeUpdate name:IndexPage,id:4',150_000,350_000),
               _function('H:FlushLayoutTask',1_000_000,57_000_000)]
    finding=_finding('openharmony',functions)
    finding['thread_id']=7
    finding['result']['frame_trace_window']={'duration_ms':70,'tracks':[
        {'thread_key':'7','thread_name':'main','kind':'slice','events':[
            dict(id='function:1',name=row['name'],start_ms=row['start_ns']/1e6,
                 end_ms=row['end_ns']/1e6,depth=0)
            for row in functions]}], 'main_thread_key':'7'}
    frame=adapt(_result(finding))['frame']['items'][0]
    window=frame['trace_evidence']['target']
    assert window['evidence_causes']==[
        {'rank':2,'title':'IndexPage 脏节点刷新触发长时间布局'}]
    labels=[row['label'] for row in window['evidence_events']]
    assert any('FlushDirtyNodeUpdate' in label for label in labels)
    assert any('CustomNodeUpdate' in label for label in labels)
    assert any('FlushLayoutTask' in label for label in labels)
