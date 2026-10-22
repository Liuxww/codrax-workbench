"""Saved markers retain source, application, execution and real time coordinates."""
from copy import deepcopy

from perfsage.vnext.operation_report import previews
from test_operation_target_jank_filter import saved_result,append_execution


def test_operation_markers_use_each_side_origin_without_changing_windows():
    result=saved_result();append_execution(result,target=True,baseline=False)
    payload=result['operation_frame_observations'];scope=payload['rows'][0]['scope']
    plain=previews(result)['pages']['operation']
    payload['events']=[dict(source_id=side,side=side,scope=deepcopy(scope),thread_name='app-A',
        event_type=kind,event_start_time_us=stamp,semantic_identity='<Activity>')
        for side,kind,stamp in [('target','resume',920000),('target','click',980000),('baseline','click',960000)]]
    before=deepcopy(result);page=previews(result)['pages']['operation']
    assert 'data-event-kind="resume"' in page and 'data-event-kind="click"' in page
    assert '点击 · 80.00 ms' in page and '点击 · 60.00 ms' in page
    assert '生命周期 Resume · 20.00 ms' in page and '&lt;Activity&gt;' in page
    assert '<Activity>' not in page and result==before
    assert plain.count('class="difference-window"')==page.count('class="difference-window"')


def test_foreign_events_and_exclusive_right_boundary_are_not_displayed():
    result=saved_result();append_execution(result,target=True)
    scope=result['operation_frame_observations']['rows'][0]['scope']
    event=dict(source_id='target',side='target',scope=deepcopy(scope),thread_name='app-A',
        event_type='click',event_start_time_us=950000)
    foreign=[]
    for changes in [dict(source_id='foreign'),dict(side='baseline'),dict(thread_name='other'),
                    dict(event_start_time_us=1200000),dict(event_start_time_us=float('nan')),
                    dict(scope=dict(scope,test_case_execution_id='02'))]:
        foreign.append(dict(event,**changes))
    result['operation_frame_observations']['events']=foreign
    page=previews(result)['pages']['operation']
    assert 'class="timeline-event"' not in page and '暂无生命周期或输入事件标记' in page


def test_saved_event_limit_is_visible_and_dense_marks_are_grouped():
    result=saved_result();append_execution(result,target=True)
    scope=result['operation_frame_observations']['rows'][0]['scope']
    result['operation_frame_observations']['events']=[dict(source_id='target',side='target',scope=scope,
        thread_name='app-A',event_type='click',event_start_time_us=950000+i) for i in range(256)]
    result['operation_frame_observations']['events'].append(dict(source_id='target',side='target',scope=scope,
        thread_name='app-A',omitted=17))
    page=previews(result)['pages']['operation']
    assert '省略 17 个' in page and '256 个事件' in page
    assert page.count('class="timeline-event"')<20


def test_native_execute_reduce_preserves_observed_operation_markers(tmp_path):
    import hashlib
    from contextlib import nullcontext
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.native_checkpoints import _save_outcome
    from test_native_operation_binding import source,operation
    from test_native_parallel_1_sources_scopes import _config
    sources=[];operations=[]
    for side in ('target','baseline'):
        desc,stamp=source(tmp_path,side,side=side)
        from pathlib import Path
        path=Path(desc['path'])
        extra=[]
        for at,name in [(0.996,'ActivityResume'),(0.997,'ACTION_DOWN'),(0.998,'ACTION_UP'),
                        (1.190,'ActivityStop')]:
            extra.extend(['com.example.app-100 (100) [000] .... %.9f: print: B|100|%s\n'%(at,name),
                          'com.example.app-100 (100) [000] .... %.9f: print: E\n'%(at+.000001)])
        # Parsing owns sorting; foreign process markers must stay foreign.
        extra.extend(['foreign-200 (200) [000] .... 0.999000000: print: B|200|ActivityPause\n',
                      'foreign-200 (200) [000] .... 0.999001000: print: E\n'])
        lines=path.read_text(encoding='utf-8').splitlines(keepends=True)+extra
        import re
        lines.sort(key=lambda line:float(re.search(r'(\d+\.\d+):',line).group(1)))
        path.write_text(''.join(lines),encoding='utf-8')
        desc['sha256']=hashlib.sha256(path.read_bytes()).hexdigest();sources.append(desc)
        operations.append(operation(desc,stamp,source_id=side,application_name='com.example.app'))
    config=_config();config['frame_platform']='guest'
    manifest=dict(run_id='operation-markers',config=config,sources=sources,metrics=[],local_scopes=operations)
    identity=native_unit.implementation_identity()
    request=_request(manifest,'operation-markers','operation-markers',identity)
    request['input_assets']=[dict(desc,cache_directory=str(tmp_path/'facts'/desc['source_id'])) for desc in sources]
    outcome=native_unit.execute(request)
    events=outcome['analysis']['operation_frame_observations']['events']
    assert {(row['side'],row['event_type']) for row in events}=={
        ('target','resume'),('target','click'),('baseline','resume'),('baseline','click')}
    assert all(995000<=row['event_start_time_us']<1190000 for row in events)
    reference=_save_outcome(tmp_path/'receipts',request,outcome,nullcontext,lambda:False)
    reduced=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[reference],
        frozen_input=dict(manifest=manifest,analysis_fingerprint='operation-markers',implementation=identity,kind='trace')))
    assert sorted(reduced['operation_frame_observations']['events'],key=str)==sorted(events,key=str)
    page=previews(reduced)['pages']['operation']
    assert 'data-event-kind="resume"' in page and 'data-event-kind="click"' in page
