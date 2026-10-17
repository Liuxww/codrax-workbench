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
