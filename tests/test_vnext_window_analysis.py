from perfsage.vnext.engine import _configuration
from perfsage.vnext import window_analysis
from perfsage.vnext.window_analysis import _analyze_one_trace, _candidate_frames
from perfsage.vnext.window_report import _window_finding, build_fence_window_payload
from perfsage.vnext.window_fallback import apply_fallbacks
from perfsage.vnext.experience_impact import classify_experience
from perfsage.reporting import ReportRenderer
import json
import pytest
from test_sys_trace import write_sys
from test_vnext_window_inputs import _workbook


def test_hm_frame_window_uses_ui_callback_not_nested_work_or_summary():
    raw=dict(thread_names={'3166':'app'},functions={'3166':[
        dict(name='H:OnVsyncEvent now:123|I39',start_ns=100,end_ns=300),
        dict(name='H:UITaskScheduler::FlushTask|I39',start_ns=120,end_ns=280),
        dict(name='H:UIVsyncTask[timestamp:123][vsyncID:1]|M0539',start_ns=290,end_ns=295)]})
    frames,truncated=_candidate_frames(raw,150,250)
    assert not truncated
    assert len(frames)==1 and frames[0]['thread_id']==3166
    assert (frames[0]['start_ns'],frames[0]['end_ns'])==(100,300)
    assert window_analysis._window_frame_ids([dict(frames[0],relation='overlap')],None)==['now:123']


def test_hm_window_uses_receive_vsync_id_when_trace_links_it():
    raw=dict(thread_names={'3166':'app'},thread_process_ids={'3166':3000},
        functions={'3166':[
            dict(name='H:ReceiveVsync now:123 vsyncId:77',start_ns=80,end_ns=90),
            dict(name='H:OnVsyncEvent now:123|I39',start_ns=100,end_ns=300)]})
    frames,_=_candidate_frames(raw,150,250)
    assert window_analysis._window_frame_ids([dict(frames[0],relation='overlap')],None)==['77']


def test_multi_frame_window_lists_each_observed_frame_id():
    raw=dict(thread_names={'1':'main'},functions={'1':[
        dict(name='Choreographer#doFrame 17',start_ns=10,end_ns=20),
        dict(name='Choreographer#doFrame 18',start_ns=25,end_ns=35)]})
    frames,_=_candidate_frames(raw,0,40)
    assert window_analysis._window_frame_ids(
        [dict(frame,relation='overlap') for frame in frames],None)==['17','18']


def test_frame_platform_filter_defaults_to_both():
    raw=dict(thread_names={'1':'main'},functions={'1':[
        dict(name='Choreographer#doFrame 1',start_ns=10,end_ns=20),
        dict(name='H:OnVsyncEvent now:123',start_ns=30,end_ns=40)]})
    assert len(_candidate_frames(raw,0,50)[0])==2
    assert [row['name'] for row in _candidate_frames(raw,0,50,frame_platform='aosp')[0]]==[
        'Choreographer#doFrame 1']
    assert [row['name'] for row in _candidate_frames(raw,0,50,frame_platform='harmony')[0]]==[
        'H:OnVsyncEvent now:123']


def test_window_long_frame_requires_strictly_more_than_two_periods_and_checks_prior():
    period=16_666_667
    prior=dict(thread_id=1,start_ns=0,end_ns=period,relation='prior',overlap_ns=0)
    next_frame=dict(thread_id=1,start_ns=2*period,end_ns=3*period,
                    relation='prior',overlap_ns=0)
    decision=window_analysis._window_frame_decision([prior,next_frame],3*period,4*period,60)
    assert decision['kind']=='short_frames'
    next_frame['start_ns']+=1
    decision=window_analysis._window_frame_decision([prior,next_frame],3*period,4*period,60)
    assert decision['kind']=='short_frames'
    assert decision['basis']=='frame_interval'
    assert decision['representative'] is None
    assert decision['interval']['interval_ns']==2*period+1
    # A complete long doFrame is a separate route into per-frame analysis.
    duration=window_analysis._window_frame_decision([dict(prior,end_ns=10*period)],
        3*period,4*period,60)
    assert duration['kind']=='long_frame' and duration['basis']=='frame_duration'
    assert window_analysis._window_frame_decision([
        dict(prior,end_ns=10*period,marker_complete=False)],
        3*period,4*period,60)['kind']=='short_frames'


def test_short_frames_after_missing_vsyncs_do_not_enter_single_frame_analysis(tmp_path,monkeypatch):
    path=tmp_path/'short_after_gap.ftrace'
    path.write_text('\n'.join([
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.014000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|Choreographer#doFrame 6',
        'app-main-123 ( 123) [000] .... 100.103000: print: E|123',
    ])+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    def forbidden(*args,**kwargs):
        raise AssertionError('a frame-start gap must not invoke single-frame analysis')
    monkeypatch.setattr(window_analysis,'analyze_observation',forbidden)
    row,=_analyze_one_trace(path,[_row(path,100090,100110)],'fence-gap',config,'python')
    assert row['frame_decision']['kind']=='short_frames'
    assert row['preceding_frame_count']==0  # older frame exceeds the three-period bound
    assert row['details']==[] and row['findings']==[]


def test_short_frame_fence_cohort_without_buffers_reports_not_presented(tmp_path,monkeypatch):
    path=tmp_path/'short_fence_no_buffers.ftrace'
    events=[]
    for frame_id,stamp in enumerate((100.010,100.030,100.050),1):
        events.extend([(123,'app-main',stamp,'Choreographer#doFrame %d' % frame_id,.004),
                       (123,'app-main',stamp+.001,'postAndWait',.002),
                       (124,'RenderThread',stamp+.001,'DrawFrames %d' % frame_id,.004)])
    events.append((555,'surfaceflinger',100.055,'Waiting for PresentFence',.070))
    lines=[]
    for tid,name,stamp,marker,duration in events:
        pid=123 if tid in (123,124) else tid
        lines.extend(['%s-%d ( %d) [000] .... %.6f: print: B|%d|%s' %
                      (name,tid,pid,stamp,pid,marker),
                      '%s-%d ( %d) [000] .... %.6f: print: E|%d' %
                      (name,tid,pid,stamp+duration,pid)])
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    def forbidden(*args,**kwargs):
        raise AssertionError('short fence-associated frames must use cohort analysis')
    monkeypatch.setattr(window_analysis,'analyze_observation',forbidden)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100020,100120)],'fence-gap',config,'python')
    assert row['frame_decision']['kind']=='fence_frame'
    assert row['details']==[] and row['findings']==[]
    assert row['conclusion']=='应用未送显'
    assert len(row['renderthread_submission']['frame_submissions'])==3
    assert all(item['submission_count']==0 for item in row['renderthread_submission']['frame_submissions'])
    # Old saved frame/fallback causes must not reappear in regenerated reports.
    row['details']=[dict(frame=row['frame_decision']['representative'],evidence_status='supported',
                         hypothesis=dict(status='supported',mechanism='cpu_supply'),result={})]
    row['fallback']=dict(evidence_status='supported',source='old',conclusion='postAndWait被worker阻塞')
    apply_fallbacks([row],config,tmp_path)
    target=build_fence_window_payload(dict(trace_count=1,windows=[row]))['frame']['items'][0]['target']
    assert target['root_cause']=='应用未送显'
    assert [item['root_cause'] for item in target['analysis_results']]==['应用未送显']


@pytest.mark.parametrize('submitted',[False,True])
def test_fence_interval_finds_image_decode_between_earlier_frames(tmp_path,monkeypatch,submitted):
    path=tmp_path/'interframe-image.trace'
    events=[(123,'app-main',100.000,'encodeImage old.png',.010),
            (123,'app-main',100.026,'decodeBitmap ddd.jpg',.012),
            (555,'surfaceflinger',100.065,'Waiting for PresentFence',.070)]
    for identity,stamp in [(1,100.020),(2,100.040),(3,100.060)]:
        events.extend([(123,'app-main',stamp,'Choreographer#doFrame %d' % identity,.004),
                       (124,'RenderThread',stamp+.004,'DrawFrames %d' % identity,.003)])
        if submitted:events.append((124,'RenderThread',stamp+.005,'eglSwapBuffers',.001))
    lines=[]
    for tid,name,stamp,marker,duration in events:
        pid=123 if tid in (123,124) else tid
        lines.extend([(stamp,'%s-%d ( %d) [000] .... %.6f: print: B|%d|%s' % (name,tid,pid,stamp,pid,marker)),
                      (stamp+duration,'%s-%d ( %d) [000] .... %.6f: print: E|%d' % (name,tid,pid,stamp+duration,pid))])
    path.write_text('\n'.join(line for _,line in sorted(lines))+'\n',encoding='utf-8')
    def forbidden(*args,**kwargs):raise AssertionError('must not use short-frame scheduler inference')
    monkeypatch.setattr(window_analysis,'analyze_observation',forbidden)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100075,100120)],'fence-gap',config,'python')
    assert row['details']==[]
    assert [item['root_cause_id'] for item in row['interval_work']]==['image_decode']
    assert row['conclusion']=='图片解码'
    assert 'ddd.jpg' in row['interval_work'][0]['evidence']
    assert row['interval_work'][0]['impact_duration_ms']==12
    assert row['interval_work'][0]['start_ns']==100_075_000_000-3*row['frame_decision']['refresh_period_ns']
    chart=row['interval_trace_evidence']['target']
    names=[event['name'] for track in chart['tracks'] for event in track['events']]
    assert 'decodeBitmap ddd.jpg' in names and 'encodeImage old.png' not in names
    apply_fallbacks([row],config,tmp_path)
    item=build_fence_window_payload(dict(trace_count=1,windows=[row]))['frame']['items'][0]
    target=item['target']
    assert target['root_cause']==row['conclusion'] and '原因未明确' not in target['root_cause']
    report_chart=item['trace_evidence']['target']
    codec_ids={event['id'] for track in report_chart['tracks'] for event in track['events']
               if event['name']=='decodeBitmap ddd.jpg'}
    marks=[mark for mark in report_chart['evidence_events'] if mark['id'] in codec_ids]
    assert marks and all('图片解码' in mark['label'] for mark in marks)
    assert all(mark['rank']==1 for mark in marks)
    assert not any(mark['id'] in codec_ids for mark in chart['evidence_events'])  # keep raw chart immutable


def test_operation_first_frame_context_is_not_a_conclusion():
    first=dict(thread_id=1,start_ns=20_000_000,end_ns=25_000_000)
    raw=dict(functions={'1':[dict(name='ACTION_UP',start_ns=10_000_000,end_ns=11_000_000),
        dict(name='Choreographer#doFrame 1',start_ns=20_000_000,end_ns=25_000_000)]})
    note=classify_experience(raw,20_000_000,30_000_000,frames=[first],operation_name='点击播放')
    assert note['code']!='first_frame_after_operation'
    assert note['code']=='first_frame_after_event'
    assert note['conclusion']=='ACTION_UP点击事件后的第一帧'
    assert '点击播放' not in note['conclusion']
    raw['functions']['1'].insert(1,dict(name='Choreographer#doFrame 0',
        start_ns=15_000_000,end_ns=18_000_000))
    note=classify_experience(raw,20_000_000,30_000_000,frames=[first],operation_name='点击播放')
    assert note['code']!='first_frame_after_event'


@pytest.mark.parametrize('event',['ActivityStart','ActivityResume','ActivityPause','ActivityStop'])
def test_lifecycle_first_frame_uses_trace_event_without_operation(event):
    first=dict(thread_id=1,start_ns=20_000_000,end_ns=25_000_000)
    raw=dict(functions={'1':[dict(name=event,start_ns=10_000_000,end_ns=11_000_000)]})
    note=classify_experience(raw,20_000_000,30_000_000,frames=[first],operation_name='136')
    assert note['code']=='first_frame_after_event'
    assert note['conclusion']==event+'生命周期后的第一帧'
    assert '136' not in note['conclusion']


@pytest.mark.parametrize('supported',[False,True])
@pytest.mark.parametrize('sparse',[False,True])
def test_short_frame_before_long_fence_wait_is_analyzed_and_reports_click_first_frame(
        tmp_path,monkeypatch,supported,sparse):
    path=tmp_path/'short_touch_frame_long_fence.ftrace'
    events=[(123,'app-main',100.010,'Choreographer#doFrame 1',.004),
            (123,'app-main',100.020,'ACTION_DOWN',.001),
            (123,'app-main',100.025,'Choreographer#doFrame 2',.004),
            (123,'app-main',100.030,'ACTION_MOVE',.001),
            (123,'app-main',100.039,'ACTION_MOVE',.001),
            (123,'app-main',100.040,'Choreographer#doFrame 3',.004),
            (124,'RenderThread',100.042,'eglSwapBuffers',.001),
            (555,'surfaceflinger',100.045,'Waiting for PresentFence',.070),
            (123,'app-main',100.150,'tail',.001)]
    lines=[]
    for tid,name,stamp,marker,duration in events:
        pid=123 if tid in (123,124) else tid
        lines.extend(['%s-%d ( %d) [000] .... %.6f: print: B|%d|%s' %
                      (name,tid,pid,stamp,pid,marker),
                      '%s-%d ( %d) [000] .... %.6f: print: E|%d' %
                      (name,tid,pid,stamp+duration,pid)])
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    if sparse:
        parse=window_analysis._parse_source
        query=window_analysis.query_snapshot
        full={}
        def sparse_parse(payload):
            source,raw,status=parse(payload)
            full['facts']=dict(raw,functions={tid:list(spans)
                for tid,spans in raw['functions'].items()})
            raw['functions']={tid:[span for span in spans if 'ACTION_' not in span['name']]
                              for tid,spans in raw['functions'].items()}
            return source,raw,status
        def hydrated_query(raw,queries,backend):
            facts=query(raw,queries,backend)
            if any(item.get('investigation_profile')=='none' and
                   item['start_time_us']<99_900_000 for item in queries):
                raw['_query_hydration']=dict(facts=full['facts'])
            return facts
        monkeypatch.setattr(window_analysis,'_parse_source',sparse_parse)
        monkeypatch.setattr(window_analysis,'query_snapshot',hydrated_query)
    seen=[]
    def investigate(observation,fact,**kwargs):
        seen.append((observation['thread_id'],observation['start_ns'],observation['end_ns']))
        if supported and observation['thread_id']==123:
            return ([dict(status='supported',mechanism='function_load',function='TouchWork',
                          candidate_impact_ns=2_000_000)],[],None)
        return ([dict(status='insufficient')],[],None)
    monkeypatch.setattr(window_analysis,'analyze_observation',investigate)
    row,=_analyze_one_trace(path,[_row(path,100050,100110)],'fence-gap',config,'python')
    decision=row['frame_decision']
    assert decision['kind']=='fence_frame'
    assert decision['representative']['do_frame_vsync_id']==3
    assert decision['interval']['interval_ns']==4_000_000
    assert decision['present_fence_gap']['duration_ns']==70_000_000
    assert seen==[]
    assert row['details']==[] and row['experience_impact']['code']=='click_first_frame'
    assert '前2次 ACTION_MOVE' in row['experience_impact']['evidence']
    apply_fallbacks([row],config,tmp_path)
    assert row['conclusion']==row['experience_impact']['conclusion']
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    item=payload['frame']['items'][0]['target']
    assert item['root_cause']==row['conclusion']
    assert 'experience_note' not in item
    experience_results=[result for result in item['analysis_results']
                        if result['root_cause']==row['experience_impact']['conclusion']]
    assert len(experience_results)==1
    assert item['duration_label']=='观测区间'
    finding,status=_window_finding(row)
    assert finding['analysis_depth']=='window'
    assert status=='insufficient'
    # Validate the formal command's diagnostics and saved HTML, not just the adapter.
    monkeypatch.setattr(window_analysis,'read_windows',lambda *_,**__:[
        dict(row=2,trace=str(path),application_name='阅读器',start_ms=100050,end_ms=100110)])
    output=tmp_path/'formal'
    report=window_analysis.run_window_workbook('internal.xlsx',output,
        kind='fence-gap',download_workers=1,trace_workers=1,backend='python')
    saved=json.loads((output/'result.json').read_text(encoding='utf-8'))['windows'][0]
    assert saved['diagnostic_reason']=='fence_frame_context_observed'
    assert json.dumps('点击首帧')[1:-1] in report.read_text(encoding='utf-8')


def test_long_present_completion_gap_uses_nearest_frame_before_current_wait():
    frames=[dict(thread_id=123,start_ns=start,end_ns=start+1_000_000,
                 relation='overlap',marker_complete=True) for start in
            (20_000_000,35_000_000,48_000_000,55_000_000)]
    raw=dict(functions={'555':[
        dict(name='H:Waiting for PresentFence_0 1',start_ns=10_000_000,end_ns=11_000_000),
        dict(name='H:Waiting for PresentFence_0 2',start_ns=50_000_000,end_ns=51_000_000)]})
    short=window_analysis._window_frame_decision(frames,20_000_000,60_000_000,60)
    assert short['kind']=='short_frames'
    decision=window_analysis._fence_frame_decision(raw,frames,20_000_000,60_000_000,
                                                 200_000_000,short)
    assert decision['kind']=='fence_frame'
    assert decision['representative']['start_ns']==48_000_000
    assert decision['present_fence_gap']['source']=='present_fence_wait_returns'
    assert decision['present_fence_gap']['timestamp_semantics']=='wait_return_upper_bound'
    assert decision['present_fence_gap']['duration_ns']==40_000_000
    raw['functions']['555'][1]['name']='H:Waiting for PresentFence_0 3'
    raw.pop('_window_fence_catalog',None)
    assert window_analysis._fence_frame_decision(raw,frames,20_000_000,60_000_000,
        200_000_000,short)['kind']=='short_frames'  # missing fence ID is not an observed interval
    raw['functions']['555'][1]['name']='H:Waiting for PresentFence_1 2'
    raw.pop('_window_fence_catalog',None)
    assert window_analysis._fence_frame_decision(raw,frames,20_000_000,60_000_000,
        200_000_000,short)['kind']=='short_frames'  # do not pair distinct displays


def test_fence_frame_requires_strict_threshold_and_preceding_completed_frame():
    frame=dict(thread_id=123,start_ns=0,end_ns=1_000_000,relation='prior')
    short=window_analysis._window_frame_decision([frame],10_000_000,50_000_000,60)
    wait=dict(name='Waiting for PresentFence',start_ns=10_000_000,
              end_ns=10_000_000+short['threshold_ns'])
    raw=dict(functions={'555':[wait]})
    choose=lambda frames:window_analysis._fence_frame_decision(
        raw,frames,10_000_000,50_000_000,200_000_000,short)
    assert choose([frame])['kind']=='short_frames'
    wait['end_ns']+=1
    raw.pop('_window_fence_catalog',None)
    assert choose([frame])['kind']=='fence_frame'
    assert choose([dict(frame,marker_complete=False)])['kind']=='short_frames'
    assert choose([dict(frame,start_ns=11_000_000,end_ns=12_000_000)])['kind']=='short_frames'
    wait['marker_complete']=False
    raw.pop('_window_fence_catalog',None)
    assert choose([frame])['kind']=='short_frames'


def test_narrow_window_links_next_fence_and_keeps_two_prior_candidates():
    frames=[dict(thread_id=123,start_ns=start*1_000_000,end_ns=(start+2)*1_000_000,
                 relation='prior' if start<40 else 'overlap',marker_complete=True)
            for start in (10,20,42)]
    raw=dict(functions={'555':[
        dict(name='Waiting for PresentFence',start_ns=0,end_ns=1_000_000),
        dict(name='Waiting for PresentFence',start_ns=50_000_000,end_ns=52_000_000)]})
    short=window_analysis._window_frame_decision(frames,40_000_000,45_000_000,60)
    decision=window_analysis._fence_frame_decision(raw,frames,40_000_000,45_000_000,
                                                 200_000_000,short)
    assert decision['kind']=='fence_frame'
    assert decision['association']=='next_present_fence_after_application_frame'
    assert decision['association_status']=='temporal_default'
    assert decision['representative']['start_ns']==42_000_000
    assert [frame['start_ns']//1_000_000 for frame in decision['candidate_frames']]==[42,10,20]
    assert decision['present_fence_gap']['end_ns']==52_000_000


def test_prior_frame_mapped_to_an_earlier_fence_is_not_a_candidate():
    frames=[dict(thread_id=123,start_ns=start*1_000_000,end_ns=(start+2)*1_000_000,
                 relation='prior',marker_complete=True) for start in (10,20)]
    raw=dict(functions={'555':[
        dict(name='Waiting for PresentFence',start_ns=15_000_000,end_ns=16_000_000),
        dict(name='Waiting for PresentFence',start_ns=50_000_000,end_ns=52_000_000)]})
    short=window_analysis._window_frame_decision(frames,40_000_000,45_000_000,60)
    decision=window_analysis._fence_frame_decision(raw,frames,40_000_000,45_000_000,
                                                 200_000_000,short)
    assert [frame['start_ns']//1_000_000 for frame in decision['candidate_frames']]==[20]


def test_narrow_window_analyzes_prior_candidates_in_their_own_intervals(tmp_path,monkeypatch):
    path=tmp_path/'narrow_fence.trace'
    events=[(123,'app-main',100.010,'Choreographer#doFrame 1',.002),
            (123,'app-main',100.020,'Choreographer#doFrame 2',.002),
            (123,'app-main',100.042,'Choreographer#doFrame 3',.002),
            (555,'display',100.000,'Waiting for PresentFence',.001),
            (555,'display',100.050,'Waiting for PresentFence',.002),
            (123,'app-main',100.100,'tail',.001)]
    lines=[]
    for tid,name,stamp,marker,duration in events:
        lines.extend(['%s-%d ( %d) [000] .... %.6f: print: B|%d|%s' %
            (name,tid,tid,stamp,tid,marker),
            '%s-%d ( %d) [000] .... %.6f: print: E|%d' % (name,tid,tid,stamp+duration,tid)])
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    seen=[]
    def investigate(observation,fact,**kwargs):
        seen.append((observation['start_ns'],observation['end_ns']))
        if observation['start_ns']==100_020_000_000:
            return ([dict(status='supported',mechanism='function_load',function='PriorWork',
                          candidate_impact_ns=1_000_000)],[],None)
        return ([dict(status='insufficient')],[],None)
    monkeypatch.setattr(window_analysis,'analyze_observation',investigate)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100040,100045)],'fence-gap',config,'python')
    assert seen==[]
    assert row['conclusion']=='多帧已绘制，提交状态待确认'
    assert row['frame_decision']['representative']['do_frame_vsync_id']==3
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['start_ns']==100_040_000_000
    assert finding['end_ns']==100_045_000_000
    assert finding['window_evidence']['interval_label']=='100040～100045 ms'


def _trace(tmp_path):
    path = tmp_path / 'two_frames.ftrace'
    path.write_text('\n'.join([
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.030000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.040000: print: B|123|Choreographer#doFrame 2',
        'app-main-123 ( 123) [000] .... 100.060000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|trace-tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ]) + '\n', encoding='utf-8')
    return path


def _row(path, start, end):
    return dict(row=2, local_trace=str(path), application_name='阅读器',
                start_ms=start, end_ms=end)


def test_single_complete_70ms_frame_enters_deep_frame_analysis(tmp_path):
    path=tmp_path/'one_long_frame.ftrace'
    path.write_text('\n'.join([
        'app-main-123 ( 123) [000] .... 100.009000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app-main next_pid=123 next_prio=120',
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 17',
        'app-main-123 ( 123) [000] .... 100.080000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.081000: sched_switch: prev_comm=app-main prev_pid=123 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ])+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100090)],'fence-gap',config,'python')
    assert row['frame_count']==1
    assert row['frame_decision']['kind']=='long_frame'
    assert row['frame_decision']['basis']=='frame_duration'
    assert len(row['details'])>=1
    assert str(row['details'][0]['frame']['do_frame_vsync_id'])=='17'
    assert row['details'][0]['frame']['end_ns']-row['details'][0]['frame']['start_ns']==70_000_000
    assert row['details'][0]['result']['states_ns'].get('running',0)>0


def test_four_frames_with_one_70ms_span_selects_long_frame():
    # The following frame may start even later than the 70 ms doFrame ends.
    # Analyze the 70 ms frame, not that following short frame.
    spans=[(0,5),(10,80),(85,90),(95,100)]
    frames=[dict(thread_id=1,start_ns=start*1_000_000,end_ns=end*1_000_000,
        relation='overlap',overlap_ns=(end-start)*1_000_000,
        marker_complete=True,do_frame_vsync_id=str(index))
        for index,(start,end) in enumerate(spans)]
    decision=window_analysis._window_frame_decision(frames,0,110_000_000,60)
    assert decision['kind']=='long_frame'
    assert decision['basis']=='frame_duration'
    assert decision['representative']['do_frame_vsync_id']=='1'


def test_old_gap_outside_three_preceding_frames_does_not_mask_short_cohort():
    starts=[0,80,100,120,140,160]
    frames=[dict(thread_id=1,start_ns=start*1_000_000,
        end_ns=(start+5)*1_000_000,
        relation='prior' if start<160 else 'overlap',marker_complete=True)
        for start in starts]
    decision=window_analysis._window_frame_decision(frames,160_000_000,180_000_000,60)
    assert decision['kind']=='short_frames'


def test_first_five_frames_without_swap_before_sixth_are_reported(tmp_path):
    path=tmp_path/'six_frames.ftrace'
    lines=[]
    for number in range(1,7):
        start=100+number*0.010
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: B|123|Choreographer#doFrame %d' % (start,number))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: E|123' % (start+0.005))
        if number<6:
            lines.append('RenderThread-124 ( 123) [001] .... %.6f: print: B|123|DrawFrames %d' %
                         (start+.001,number))
            lines.append('RenderThread-124 ( 123) [001] .... %.6f: print: E|123' % (start+.004))
    lines.extend([
        'RenderThread-124 ( 123) [001] .... 100.065500: print: B|123|DrawFrames 6',
        'RenderThread-124 ( 123) [001] .... 100.066000: print: B|123|eglSwapBuffersWithDamageKHR',
        'RenderThread-124 ( 123) [001] .... 100.067000: print: E|123',
        'RenderThread-124 ( 123) [001] .... 100.067500: print: E|123',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ])
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100080)],'fence-gap',config,'python')
    assert row['frame_decision']['kind']=='short_frames'
    assert row['submission_sequence']['count']==5
    assert row['submission_sequence']['frame_ids']==['1','2','3','4','5']
    assert row['conclusion']=='前序帧未送显'
    apply_fallbacks([row],config,tmp_path)
    assert row['conclusion']=='前序帧未送显'
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['target']['root_cause']=='前序帧未送显'


@pytest.mark.parametrize('submit_candidate',[False,True])
def test_five_candidate_frame_ids_exclude_nineteen_other_frame_submissions(tmp_path,submit_candidate):
    path=tmp_path/'five_candidates_nineteen_other_submissions.ftrace'
    events=[]
    def span(tid,pid,name,stamp,duration):
        events.extend([(stamp,'%s-%d ( %d) [000] .... %.6f: print: B|%d|%s' % (
            'RenderThread' if tid!=pid else 'app-main',tid,pid,stamp,pid,name)),
            (stamp+duration,'%s-%d ( %d) [000] .... %.6f: print: E|%d' % (
                'RenderThread' if tid!=pid else 'app-main',tid,pid,stamp+duration,pid))])
    for frame_id in range(1,6):
        stamp=100+frame_id*.010
        span(123,123,'Choreographer#doFrame %d'%frame_id,stamp,.002)
        span(124,123,'DrawFrames %d'%frame_id,stamp+.003,.002)
        if submit_candidate and frame_id==3:
            span(124,123,'eglSwapBuffers',stamp+.0035,.0005)
    for frame_id in range(100,119):
        stamp=100.060+(frame_id-100)*.002
        span(124,123,'DrawFrames %d'%frame_id,stamp,.0015)
        span(124,123,'eglSwapBuffers',stamp+.0005,.0005)
    # Matching ID on another application's RenderThread is also unrelated.
    span(224,223,'DrawFrames 1',100.014,.001)
    span(224,223,'eglSwapBuffers',100.0142,.0005)
    span(123,123,'tail',100.150,.001)
    path.write_text('\n'.join(line for _,line in sorted(events))+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100100)],'fence-gap',config,'python')
    assert row['frame_count']==5
    submission=row['renderthread_submission']
    assert submission['association']=='frame_vsync_id'
    assert len(submission['window_markers'])==19+int(submit_candidate)
    assert len(submission['markers'])==int(submit_candidate)
    assert [item['frame_id'] for item in submission['frame_submissions']]==['1','2','3','4','5']
    assert [item['submission_count'] for item in submission['frame_submissions']]==[
        0,0,int(submit_candidate),0,0]
    assert row['conclusion']==('前序帧未送显' if submit_candidate else '应用未送显')
    if submit_candidate:
        assert row['submission_sequence']['frame_ids']==['1','2']
        assert row['submission_sequence']['association']=='same_process_renderthread_frame_vsync_id'
    apply_fallbacks([row],config,tmp_path)
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['target']['root_cause']==row['conclusion']


def test_numberless_render_submissions_do_not_prove_candidate_frame_submission(tmp_path):
    path=_short_frames_trace(tmp_path,swap=True)
    text=path.read_text(encoding='utf-8').replace('DrawFrames 1','DrawFrames').replace('DrawFrames 2','DrawFrames')
    path.write_text(text,encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    submission=row['renderthread_submission']
    assert len(submission['window_markers'])==1 and submission['markers']==[]
    assert row['submission_sequence'] is None and row['draw_sequence'] is None
    assert row['conclusion']=='候选帧提交状态待确认（RenderThread缺少帧号）'
    apply_fallbacks([row],config,tmp_path)
    finding,status=_window_finding(row)
    assert finding['hypotheses'][0]['summary']==row['conclusion']
    assert status=='insufficient'


@pytest.mark.parametrize('compact',[False,True])
def test_render_submission_follows_frame_id_even_after_the_next_main_frame(monkeypatch,compact):
    spans=[dict(name='DrawFrames 17',start_ns=15,end_ns=20),
           dict(name='eglSwapBuffers',start_ns=17,end_ns=18),
           dict(name='DrawFrames 18',start_ns=25,end_ns=30),
           dict(name='eglSwapBuffers',start_ns=31,end_ns=32)]
    raw=dict(thread_names={'1':'main','2':'RenderThread'},thread_process_ids={'1':1,'2':1},
             functions={'2':spans})
    if compact:
        class Index:
            def __init__(self,*args):pass
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def function_catalog(self):
                return [dict(name=span['name'],name_offset=i) for i,span in enumerate(spans)]
            def select_functions(self,offsets):
                assert 0 in offsets and 2 in offsets  # numbered render stages must be discovered
                return [dict(owner_tid=2,function_name=spans[i]['name'],
                             start_ns=spans[i]['start_ns'],end_ns=spans[i]['end_ns']) for i in offsets]
        monkeypatch.setattr(window_analysis,'CompactTraceIndex',Index)
        raw.update(_compact_index_path='index',functions={})
    frames=[dict(thread_id=1,start_ns=0,end_ns=2,do_frame_vsync_id=17,relation='overlap'),
            dict(thread_id=1,start_ns=10,end_ns=12,do_frame_vsync_id=18,relation='overlap')]
    submission=window_analysis._renderthread_swaps(raw,0,40,
        application_thread_ids=[1],application_frames=frames)
    assert [item['submission_count'] for item in submission['frame_submissions']]==[1,0]
    assert [marker['frame_id'] for marker in submission['markers']]==['17']
    assert len(submission['window_markers'])==2  # bare swap after DrawFrames 18 is unlinked
    assert window_analysis._preceding_unsubmitted_frames(frames,submission,0,40) is None


def test_submission_gap_cause_does_not_hide_preceding_unsubmitted_frames(tmp_path,monkeypatch):
    path=_short_frames_trace(tmp_path,swap=True)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    def gap_cause(*args,**kwargs):
        return dict(gap=dict(start_ns=100_010_000_000,end_ns=100_037_000_000,
                             duration_ns=27_000_000),details=[dict(
            thread_id=123,thread_name='app-main',conclusion='函数高负载',
            impact_ms=10.0,hypothesis=dict(mechanism='function_load',
                status='supported',reason='函数高负载'))])
    monkeypatch.setattr(window_analysis,'_investigate_submission_gap',gap_cause)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['submission_sequence']['count']==1
    assert row['submission_gap_analysis'] is None
    assert row['findings']==[]
    assert row['conclusion']=='前序帧未送显'
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['target']['root_cause']=='前序帧未送显'


def test_empty_doframes_before_first_render_draw_are_not_drawn(tmp_path):
    path=tmp_path/'empty_doframes.ftrace'
    lines=[]
    for number in range(1,5):
        start=100+number*0.010
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: B|123|Choreographer#doFrame %d' % (start,number))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: B|123|Choreographer#setMetaDataFps 0' % (start+0.001))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: E|123' % (start+0.002))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: B|123|animation#action:android.animation.AnimationHandler' % (start+0.0021))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: E|123' % (start+0.0022))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: B|123|Choreographer#scheduleVsyncLocked' % (start+0.003))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: E|123' % (start+0.004))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: E|123' % (start+0.005))
    lines.extend([
        'RenderThread-124 ( 123) [001] .... 100.043000: print: B|123|DrawFrames 4',
        'RenderThread-124 ( 123) [001] .... 100.044000: print: E|123',
        'RenderThread-124 ( 123) [001] .... 100.045000: print: B|123|eglSwapBuffers',
        'RenderThread-124 ( 123) [001] .... 100.046000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ])
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['draw_sequence']['count']==3
    assert row['conclusion']=='应用未绘制'
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['target']['root_cause']=='应用未绘制'


def test_empty_doframe_detection_uses_hydrated_window_not_sparse_discovery(tmp_path,monkeypatch):
    path=_short_frames_trace(tmp_path,swap=True)
    path.write_text(path.read_text(encoding='utf-8').replace(
        'RenderThread-124 ( 123) [001] .... 100.012000: print: B|123|DrawFrames 1\n'
        'RenderThread-124 ( 123) [001] .... 100.014000: print: E|123\n',''),encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    original_chart=window_analysis._interval_trace_chart
    def hydrate_for_chart(raw,frames,swaps,fences,start,end,lookback,backend,**kwargs):
        chart=original_chart(raw,frames,swaps,fences,start,end,lookback,backend,**kwargs)
        facts=dict(raw,functions={key:list(value) for key,value in raw['functions'].items()})
        facts['functions']['123'].append(dict(name='performTraversals',
            start_ns=100_012_000_000,end_ns=100_014_000_000,marker_complete=True))
        raw['_query_hydration']=dict(facts=facts,windows=[(start,end)])
        return chart
    monkeypatch.setattr(window_analysis,'_interval_trace_chart',hydrate_for_chart)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['draw_sequence'] is None  # hydrated work prevents an empty-frame claim
    assert row['submission_sequence']['count']==1
    assert row['conclusion']=='前序帧未送显'


def test_initial_touch_moves_note_reaches_frame_report(tmp_path):
    path=_short_frames_trace(tmp_path,swap=True)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    row['experience_impact']=dict(code='initial_touch_moves',status='likely_low',
                                  conclusion='刚按下后的前2次滑动，体验影响较小')
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    target=payload['frame']['items'][0]['target']
    assert 'experience_note' not in target
    assert target['root_cause']=='点击首帧（ACTION_DOWN 后初始滑动）'
    assert [result['root_cause'] for result in target['analysis_results']]==[
        '点击首帧（ACTION_DOWN 后初始滑动）']
    assert '前2次滑动' in target['analysis_results'][0]['evidence']


def _short_frames_trace(tmp_path, *, swap):
    lines=[
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.015000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.030000: print: B|123|Choreographer#doFrame 2',
        'app-main-123 ( 123) [000] .... 100.035000: print: E|123',
        'RenderThread-124 ( 123) [001] .... 100.012000: print: B|123|DrawFrames 1',
        'RenderThread-124 ( 123) [001] .... 100.014000: print: E|123',
    ]
    if swap:
        lines.extend([
            'RenderThread-124 ( 123) [001] .... 100.033000: print: B|123|DrawFrames 2',
            'RenderThread-124 ( 123) [001] .... 100.036000: print: B|123|eglSwapBuffersWithDamageKHR',
            'RenderThread-124 ( 123) [001] .... 100.037000: print: E|123',
            'RenderThread-124 ( 123) [001] .... 100.038000: print: E|123',
        ])
    else:
        lines.extend([
            'RenderThread-124 ( 123) [001] .... 100.079000: print: B|123|DrawFrames 2',
            'RenderThread-124 ( 123) [001] .... 100.080000: print: B|123|eglSwapBuffersWithDamageKHR',
            'RenderThread-124 ( 123) [001] .... 100.081000: print: E|123',
            'RenderThread-124 ( 123) [001] .... 100.082000: print: E|123',
        ])
    lines.extend([
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|trace-tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ])
    path=tmp_path/'short_frames.ftrace'
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return path


def test_multiple_short_frames_use_renderthread_submission_not_scheduler_fallback(tmp_path):
    path=_short_frames_trace(tmp_path,swap=True)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['frame_decision']['kind']=='short_frames'
    assert row['frame_count']==2
    assert row['details']==[]
    assert len(row['renderthread_submission']['markers'])==1
    assert row['conclusion']=='前序帧未送显'
    assert row['submission_sequence']['frame_ids']==['1']
    chart=row['interval_trace_evidence']['target']
    assert chart['source_kind']=='fence_window_cohort'
    assert chart['main_thread_key']=='123'
    assert chart['focus']['start_ms']==0  # Trace itself begins at the window start
    assert {track['thread_key'] for track in chart['tracks']}>={'123','124'}
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['trace_evidence']['target']['source_kind']=='fence_window_cohort'


def test_multi_frame_chart_includes_presentfence_thread_and_prior_context(tmp_path):
    path=_short_frames_trace(tmp_path,swap=True)
    text=path.read_text(encoding='utf-8')
    text+=('surfaceflinger-555 ( 555) [002] .... 100.020000: print: B|555|Waiting for PresentFence\n'
           'surfaceflinger-555 ( 555) [002] .... 100.027000: print: E|555\n')
    path.write_text(text,encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100030,100060)],'fence-gap',config,'python')
    chart=row['interval_trace_evidence']['target']
    assert {track['thread_key'] for track in chart['tracks']}>={'123','124','555'}
    assert chart['interval_regions'][0]['label']=='前序区间'
    assert chart['interval_regions'][1]['label']=='观测区间'
    assert any(event['name']=='Waiting for PresentFence' for track in chart['tracks']
               for event in track['events'])


def test_interval_chart_prior_context_is_bounded_by_three_frames_and_window_duration(tmp_path):
    path=tmp_path/'many_prior_frames.ftrace'
    lines=[]
    for number in range(1,7):
        stamp=100+number*.010
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: B|123|Choreographer#doFrame %d' % (stamp,number))
        lines.append('app-main-123 ( 123) [000] .... %.6f: print: E|123' % (stamp+.005))
    lines.extend([
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123'])
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100055,100075)],'fence-gap',config,'python')
    chart=row['interval_trace_evidence']['target']
    assert 0<=chart['focus']['start_ms']<=3*row['frame_decision']['refresh_period_ns']/1e6
    assert chart['interval_regions'][0]['end_ms']<=3*row['frame_decision']['refresh_period_ns']/1e6


def test_submission_uses_only_same_process_renderthread(tmp_path):
    path=_short_frames_trace(tmp_path,swap=True)
    text=path.read_text(encoding='utf-8')
    other=('RenderThread-224 ( 223) [001] .... 100.038000: print: B|223|eglSwapBuffers\n'
           'RenderThread-224 ( 223) [001] .... 100.039000: print: E|223\n')
    text=text.replace('app-main-123 ( 123) [000] .... 100.100000:',
                      other+'app-main-123 ( 123) [000] .... 100.100000:')
    path.write_text(text,encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    submission=row['renderthread_submission']
    assert submission['application_pid']==123
    assert submission['thread_ids']==[124]
    assert [marker['thread_id'] for marker in submission['markers']]==[124]
    assert submission['attribution']=='same_process'


def test_single_renderthread_is_not_assumed_to_belong_to_application():
    raw=dict(thread_names={'1':'main','2':'RenderThread'},functions={},thread_process_ids={'1':1,'2':20})
    submission=window_analysis._renderthread_swaps(raw,0,100,application_thread_ids=[1])
    assert submission['status']=='no_matching_render_thread'
    assert submission['markers']==[] and submission['thread_ids']==[]


def test_frame_and_swap_marker_pid_recovers_missing_global_thread_pid():
    raw=dict(thread_names={'1':'main','2':'RenderThread'},thread_process_ids={},
             functions={'2':[dict(name='eglSwapBuffers',start_ns=10,end_ns=20,
                                  process_id=100,marker_complete=True)]})
    frame=dict(thread_id=1,process_id=100)
    submission=window_analysis._renderthread_swaps(raw,0,30,
        application_thread_ids=[1],application_frames=[frame])
    assert submission['attribution']=='same_process'
    assert submission['application_pid']==100
    assert submission['thread_ids']==[2]
    assert len(submission['markers'])==1


def test_frame_marker_pid_survives_conflicting_global_thread_identity(tmp_path):
    from perfsage.trace_pipeline_vnext import snapshot, file_digest
    path=tmp_path/'reused-tid.ftrace'
    path.write_text(
        'main-10 (-----) [000] .... 1.000000: print: B|200|previous process\n'
        'main-10 (-----) [000] .... 1.001000: print: E|200\n'
        'main-10 (-----) [000] .... 1.010000: print: B|100|Choreographer#doFrame 1\n'
        'main-10 (-----) [000] .... 1.020000: print: E|100\n'
        'RenderThread-20 (-----) [001] .... 1.018000: print: B|100|eglSwapBuffers\n'
        'RenderThread-20 (-----) [001] .... 1.019000: print: E|100\n',encoding='utf-8')
    raw=snapshot(path,file_digest(path),{'lexer_backend':'python'})
    assert '10' not in raw['thread_process_ids']
    frames,_=_candidate_frames(raw,1_010_000_000,1_021_000_000)
    assert len(frames)==1 and frames[0]['process_id']==100
    submission=window_analysis._renderthread_swaps(raw,1_010_000_000,1_021_000_000,
        application_thread_ids=[10],application_frames=frames)
    assert submission['attribution']=='same_process'
    assert submission['thread_ids']==[20]


def test_multiple_short_frames_without_swap_do_not_claim_actual_present(tmp_path):
    path=_short_frames_trace(tmp_path,swap=False)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['renderthread_submission']['marker_available'] is True
    assert row['renderthread_submission']['markers']==[]
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert len(payload['frame']['items'])==1
    assert payload['frame']['items'][0]['target']['vsync_id']=='1、2'
    assert payload['frame']['items'][0]['interval_label']=='100010～100060 ms'
    assert payload['frame']['items'][0]['target']['root_cause']=='应用未送显'
    assert payload['overview']['core_issues']
    assert payload['report_layout']['pages']==['overview','root-cause','application','frame']


def test_known_renderthread_without_any_swap_is_unsubmitted(tmp_path):
    path=_short_frames_trace(tmp_path,swap=False)
    text=path.read_text(encoding='utf-8').replace('eglSwapBuffersWithDamageKHR','DrawFrame')
    path.write_text(text,encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['renderthread_submission']['attribution']=='same_process'
    assert not row['renderthread_submission']['marker_available']
    assert row['renderthread_submission']['markers']==[]
    assert '应用未送显' in row['conclusion']
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['target']['root_cause']=='应用未送显'


def test_fence_window_covers_partial_and_multiple_frames_without_counting_it_as_jank(tmp_path):
    path = _trace(tmp_path)
    config = _configuration(None)
    config['_workspace'] = str(tmp_path)
    config['jank_detection']['refresh_hz']=120
    rows = [_row(path, 100020, 100050), _row(path, 100011, 100029),
            _row(path, 100031, 100039)]
    result = _analyze_one_trace(path, rows, 'fence-gap', config, 'python')
    assert [item['frame_count'] for item in result] == [2, 1, 0]
    assert result[0]['application_attribution'] == 'unverified'
    assert result[0]['details'][0]['frame']['overlap_ns'] == 10_000_000
    assert result[2]['frame_decision']['kind']=='long_frame'
    assert result[2]['frame_decision']['basis']=='frame_duration'


def test_excel_window_keeps_frame_identity_for_mechanism_slots():
    row=dict(window=dict(row=2,local_trace='sample.ftrace',application_name='app',
                         start_ms=1,end_ms=30),status='analyzed',frame_count=1,
             frame_decision=dict(representative=dict(thread_id=4,start_ns=1_000_000,
                 end_ns=30_000_000,name='Choreographer#doFrame 17',
                 platform='android',do_frame_vsync_id=17)),
             details=[dict(evidence_status='supported',hypothesis=dict(status='supported',
                 mechanism='function_load',function='work'),result=dict(functions=[]))])
    finding,_=_window_finding(row)
    assert finding['scope']['platform']=='android'
    assert finding['scope']['do_frame_vsync_id']==17


def test_excel_scope_and_original_url_flow_to_report():
    url='https://example.invalid/trace.sys?token=sample'
    row=dict(window=dict(row=2,local_trace='sample.sys',trace_url=url,
        application_name='应用',test_case_name='启动用例',operation_name='点击图标',
        start_ms=1,end_ms=30),status='analyzed',frame_count=2,frame_ids=['17','18'],
        frame_decision=dict(representative=None),details=[],
        experience_impact=dict(code='first_frame_after_operation',conclusion='点击图标后的第一帧'))
    finding,_=_window_finding(row)
    assert finding['scope']['test_case']=='启动用例'
    assert finding['scope']['operation']=='点击图标'
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['report_layout']['pages']==[
        'overview','root-cause','application','test-case','operation','frame']
    assert payload['frame']['items'][0]['target']['trace_url']==url
    assert payload['frame']['items'][0]['interval_label']=='1～30 ms'
    assert payload['frame']['items'][0]['target']['vsync_id']=='17、18'
    target=payload['frame']['items'][0]['target']
    assert 'experience_note' not in target
    assert not any(result['root_cause']=='点击图标后的第一帧'
                   for result in target['analysis_results'])
    html=ReportRenderer().render(payload)
    assert url in html
    assert json.dumps('点击图标后的第一帧',ensure_ascii=True)[1:-1] not in html
    row['experience_impact']=dict(code='first_frame_after_event',status='contextual',
        conclusion='ActivityResume生命周期后的第一帧',evidence='同线程 ActivityResume')
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert any(item['root_cause']=='ActivityResume生命周期后的第一帧'
               for item in payload['frame']['items'][0]['target']['analysis_results'])


@pytest.mark.parametrize('with_fallback',[False,True])
def test_short_frame_report_rejects_old_gap_and_single_frame_causes(with_fallback):
    result={'functions':[dict(name='H:ffrt::wait',start_ns=5_000_000,
        end_ns=19_000_000,complete=True,marker_complete=True,
        states_ns={'sleep':11_000_000})]}
    row=dict(window=dict(row=3,local_trace='sample.sys',application_name='app',
                         start_ms=5,end_ms=20),status='analyzed',frame_count=3,
             frame_decision=dict(kind='short_frames',representative=None),details=[],
             submission_gap_analysis=dict(gap=dict(start_ns=5_000_000,end_ns=20_000_000),
                 details=[dict(thread_id=7,thread_name='app',platform='openharmony',
                    impact_ms=11,conclusion='FFRT 等待',result=result,
                    hypothesis=dict(status='supported',mechanism='scheduler_wait'))]))
    if with_fallback:
        row['fallback']=dict(source='llm',evidence_status='supported',conclusion='函数高负载')
    finding,status=_window_finding(row)
    assert finding['thread_id']==0
    assert finding['result']=={}  # no selected long frame: no per-frame scheduler card
    assert finding['hypotheses'][0]['summary']=='原因未明确'
    assert status=='insufficient'
    assert finding['scope']['platform'] is None
    assert finding['start_ns']==5_000_000


def test_short_frame_windows_do_not_call_external_single_frame_analysis(tmp_path,monkeypatch):
    row=dict(status='analyzed',window=dict(row=2),findings=[],
        frame_decision=dict(kind='short_frames'),conclusion='函数高负载',
        fallback=dict(source='llm',evidence_status='supported',conclusion='函数高负载'))
    def unexpected(*args,**kwargs):
        pytest.fail('short-frame windows must not invoke single-frame fallback')
    monkeypatch.setattr('perfsage.vnext.window_fallback._parallel_jobs',unexpected)
    monkeypatch.setattr('perfsage.vnext.window_fallback._llm_config',
                        lambda config: dict(enabled=True,endpoints=[{}],max_tasks_per_run=1,timeout_seconds=1))
    monkeypatch.setattr('perfsage.vnext.window_fallback.validate_codrax',
                        lambda config: dict(enabled=True))
    apply_fallbacks([row],_configuration(None),tmp_path)
    assert row['conclusion']=='原因未明确'
    assert 'fallback' not in row


def test_long_frame_schedule_comes_from_selected_frame_not_render_cause():
    selected=dict(thread_id=123,start_ns=10_000_000,end_ns=80_000_000,
        name='Choreographer#doFrame 17',platform='android')
    main_fact=dict(states_ns={'running':30_000_000})
    render_fact=dict(states_ns={'sleep':60_000_000})
    row=dict(window=dict(row=2,local_trace='sample.ftrace',application_name='app',
        start_ms=10,end_ms=80),status='analyzed',frame_count=1,
        frame_decision=dict(kind='long_frame',basis='frame_duration',representative=selected,
            interval=dict(start_ns=10_000_000,end_ns=80_000_000)),
        details=[dict(frame=dict(thread_id=124,start_ns=10_000_000,role='render_thread'),
            evidence_status='supported',hypothesis=dict(status='supported',
                mechanism='function_load',function='RenderWork'),result=render_fact),
            dict(frame=selected,evidence_status='insufficient',hypothesis={},result=main_fact)])
    finding,_=_window_finding(row)
    assert finding['hypotheses'][0]['function']=='RenderWork'
    assert finding['thread_id']==123
    assert finding['result'] is main_fact


def test_short_frames_preserve_multi_frame_observation_without_scheduler(tmp_path):
    path=_short_frames_trace(tmp_path,swap=True)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=_analyze_one_trace(path,[_row(path,100010,100060)],'fence-gap',config,'python')
    assert row['frame_decision']['kind']=='short_frames'
    assert row['conclusion']=='前序帧未送显'
    finding,_=_window_finding(row)
    assert finding['hypotheses'][0]['summary']=='前序帧未送显'
    assert finding['result']=={}


def test_short_frames_with_confirmed_submissions_keep_counts_only_in_evidence(tmp_path):
    row=dict(window=dict(row=4,local_trace='sample.ftrace',application_name='app',
        start_ms=10,end_ms=40),status='analyzed',frame_count=3,
        frame_decision=dict(kind='short_frames',representative=None),details=[],
        conclusion='应用已提交Buffer 2次',
        multi_frame_analysis=dict(conclusion='应用已提交Buffer 2次',
                                  evidence_kind='same_process_buffer_submission'),
        renderthread_submission=dict(attribution='same_process',thread_ids=[124],
            markers=[dict(thread_id=124,name='swapBuffers',start_ns=20_000_000,
                          end_ns=21_000_000),
                     dict(thread_id=124,name='swapBuffers',start_ns=30_000_000,
                          end_ns=31_000_000)]))
    finding,status=_window_finding(row)
    assert finding['hypotheses'][0]['summary']=='原因未明确'
    assert 'swapBuffers 2 次' in finding['hypotheses'][0]['reason']
    assert status=='insufficient'  # submission alone does not prove the fence-gap cause
    assert finding['result']=={}
    apply_fallbacks([row],{},tmp_path)
    assert row['conclusion']=='原因未明确'
    payload=build_fence_window_payload(dict(trace_count=1,windows=[row]))
    assert payload['frame']['items'][0]['target']['root_cause']=='原因未明确'


def test_startup_uses_same_trace_windows_without_jank_count(tmp_path):
    path = _trace(tmp_path)
    config = _configuration(None)
    config['_workspace'] = str(tmp_path)
    result = _analyze_one_trace(path, [_row(path, 100010, 100060)],
                                'startup', config, 'python')
    assert result[0]['status'] == 'analyzed'
    assert result[0]['frame_count'] == 2
    assert 'jank_count' not in result[0]


def test_fence_window_investigates_complete_frames_before_observed_gap(tmp_path,monkeypatch):
    path=_trace(tmp_path)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['jank_detection']['refresh_hz']=120
    real_query=window_analysis.query_snapshot
    requested=[]
    def query(raw,queries,backend):
        requested.extend(queries)
        return real_query(raw,queries,backend)
    monkeypatch.setattr(window_analysis,'query_snapshot',query)
    row,=_analyze_one_trace(path,[_row(path,100070,100090)],'fence-gap',config,'python')
    assert row['frame_count']==0
    assert row['preceding_frame_count']==1
    assert [detail['frame']['relation'] for detail in row['details']]==['prior']
    assert [(query['start_time_us'],query['end_time_us']) for query in requested]==[
        (100040000,100060000), (100030000,100040000), (100030000,100060000)]
    # Keep the frame cause, investigate its missing pre-frame gap separately,
    # and obtain a continuous chart through the current frame's end.
    assert row['frame_decision']['basis']=='frame_duration'
    assert row['frame_decision']['interval']['interval_ns']==20_000_000
    assert any(item['title']=='应用未绘帧（待核实）' for item in row['observations'])


def test_long_frame_includes_work_between_previous_and_current_doframe(tmp_path,monkeypatch):
    from perfsage.vnext.window_fallback import _codrax_request
    path=_trace(tmp_path)
    text=path.read_text(encoding='utf-8')
    text+='\n'.join([
        'app-main-123 ( 123) [000] .... 100.032000: print: B|123|BetweenFrameWork',
        'app-main-123 ( 123) [000] .... 100.038000: print: E|123',
    ])+'\n'
    path.write_text(text,encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['jank_detection']['refresh_hz']=120
    captured=[]
    def analyze(observation,fact,**kwargs):
        captured.append((observation,fact))
        return ([dict(status='supported',mechanism='function_load',function='BetweenFrameWork')],[],None)
    monkeypatch.setattr(window_analysis,'analyze_observation',analyze)
    row,=_analyze_one_trace(path,[_row(path,100040,100060)],'fence-gap',config,'python')
    decision=row['frame_decision']
    assert decision['interval']['interval_ns']==20_000_000
    assert decision['analysis_interval']['start_ns']==100_030_000_000
    observation,fact=captured[0]
    assert observation['start_ns']==100_030_000_000
    assert any(item['name']=='BetweenFrameWork' for item in fact['functions'])
    chart=row['details'][0]['trace_evidence']['target']
    assert any(event['name']=='BetweenFrameWork' for track in chart['tracks'] for event in track['events'])
    finding,_=_window_finding(row)
    assert finding['start_ns']==100_040_000_000 and finding['end_ns']==100_060_000_000
    assert _codrax_request(row,path)['frame']['start_time_us']==100030000


def test_long_frame_interval_uses_two_period_supply_limit_and_both_threads(tmp_path,monkeypatch):
    path=tmp_path/'post_wait.ftrace'
    path.write_text('\n'.join([
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.012000: print: B|123|postAndWait',
        'app-main-123 ( 123) [000] .... 100.044000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.045000: print: E|123',
        'RenderThread-124 ( 123) [001] .... 100.015000: print: B|123|eglSwapBuffersWithDamageKHR',
        'RenderThread-124 ( 123) [001] .... 100.042000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.050000: print: B|123|Choreographer#doFrame 2',
        'app-main-123 ( 123) [000] .... 100.055000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|trace-tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ])+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['thresholds']['supply_threshold_ms']=100
    seen=[]
    def analyze(observation,fact,policy=None,**kwargs):
        seen.append((observation['thread_id'],policy['supply_threshold_ms']))
        return ([dict(status='supported',mechanism='function_load',
                      function='RenderWork' if observation['thread_id']==124 else 'postAndWait',
                      candidate_impact_ns=(25_000_000 if observation['thread_id']==124
                                           else 5_000_000))],[],None)
    monkeypatch.setattr(window_analysis,'analyze_observation',analyze)
    row,=_analyze_one_trace(path,[_row(path,100020,100060)],'fence-gap',config,'python')
    assert row['frame_decision']['kind']=='long_frame'
    assert row['frame_decision']['basis']=='frame_duration'
    assert row['frame_decision']['interval']['interval_ns']==35_000_000
    assert {tid for tid,_ in seen}=={123,124}
    assert all(abs(threshold-2*1000/60)<.001 for _,threshold in seen)
    assert row['details'][0]['frame']['thread_id']==124
    assert row['details'][0]['post_and_wait_observed'] is True
    chart=row['details'][0]['trace_evidence']['target']
    assert chart['main_thread_key']=='123'
    assert {track['thread_key'] for track in chart['tracks']}>={'123','124'}


def test_present_signal_gap_is_candidate_not_confirmed_application_cause(tmp_path,monkeypatch):
    path=_trace(tmp_path)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['jank_detection']['refresh_hz']=120
    real_parse=window_analysis._parse_source
    def with_present(payload):
        source,raw,status=real_parse(payload)
        raw['present_signals']=[dict(signal_ns=100_025_000_000)]
        return source,raw,status
    monkeypatch.setattr(window_analysis,'_parse_source',with_present)
    row,=_analyze_one_trace(path,[_row(path,100070,100090)],'fence-gap',config,'python')
    assert any(item['title']=='区间无 PresentFence 信号' and item['status']=='candidate'
               for item in row['observations'])


def test_supported_frame_cause_reuses_existing_trace_evidence_renderer(tmp_path,monkeypatch):
    path=_trace(tmp_path)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['jank_detection']['refresh_hz']=120
    def supported(*args,**kwargs):
        return ([dict(mechanism='function_load',status='supported',
                      function='Choreographer#doFrame 1',
                      function_detail=dict(exclusive_running_ns=5_000_000))],[],[])
    monkeypatch.setattr(window_analysis,'analyze_observation',supported)
    row,=_analyze_one_trace(path,[_row(path,100020,100050)],'fence-gap',config,'python')
    assert row['findings'][0]['conclusion']=='Choreographer#doFrame 1高负载'
    assert row['details'][0]['trace_evidence']['target']['tracks']
    html=window_analysis._html(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert 'PerfSageFrameTraceEvidence.render' in html
    assert 'window-chart-2-0' in html


def test_explicit_first_draw_has_separate_experience_note(tmp_path, monkeypatch):
    path = _trace(tmp_path)
    config = _configuration(None)
    config['_workspace'] = str(tmp_path)
    original = window_analysis._parse_source
    def with_first_draw(payload):
        source, raw, status = original(payload)
        raw['functions']['123'].append(dict(name='FIRST_DRAW_FRAME',
                                             start_ns=100_020_000_000,
                                             end_ns=100_021_000_000))
        return source, raw, status
    monkeypatch.setattr(window_analysis, '_parse_source', with_first_draw)
    row, = _analyze_one_trace(path, [_row(path, 100020, 100050)],
                              'fence-gap', config, 'python')
    assert row['experience_impact']['code'] == 'first_window_draw'
    html = window_analysis._html(dict(kind='fence-gap', trace_count=1, windows=[row]))
    assert '窗口首绘帧延迟' in html


def test_window_command_pipeline_writes_report_without_exposing_trace_url(tmp_path, monkeypatch):
    path = _trace(tmp_path)
    monkeypatch.setattr(window_analysis, 'read_windows', lambda *_, **__: [
        dict(row=2, trace=str(path), application_name='阅读器',
             start_ms=100020, end_ms=100050)])
    output = tmp_path / 'report-output'
    report = window_analysis.run_window_workbook('internal.xlsx', output,
        kind='fence-gap', download_workers=2, trace_workers=1, backend='python')
    assert report.is_file()
    result = json.loads((output / 'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['frame_count'] == 2
    assert result['windows'][0]['diagnostic_reason'] in (
        'application_renderthread_unmatched','buffer_submitted_fence_cause_unlinked',
        'frame_sequence_observed','no_buffer_submission_observed','supported_cause')
    assert result['windows'][0]['window']['application_name'] == '阅读器'
    html=report.read_text(encoding='utf-8')
    assert 'codrax分析报告' in html
    assert all('id="page-'+page+'"' in html for page in
               ('overview','root-cause','application','frame'))


def test_startup_and_frame_windows_accept_identical_excel_columns(tmp_path):
    trace=_trace(tmp_path)
    workbook=tmp_path/'same-columns.xlsx'
    _workbook(workbook,trace=trace.as_uri(),start=100020.125,end=100050.875,
              include_scope=True)
    results=[]
    for kind in ('fence-gap','startup'):
        output=tmp_path/kind
        window_analysis.run_window_workbook(workbook,output,kind=kind,
            download_workers=1,trace_workers=1,backend='python')
        row=json.loads((output/'result.json').read_text(encoding='utf-8'))['windows'][0]['window']
        results.append({field:row[field] for field in
            ('application_name','test_case_name','operation_name','start_ms','end_ms','trace_url')})
    assert results[0]==results[1]
    assert results[0]['start_ms']==100020.125
    assert results[0]['test_case_name']=='播放用例'


def test_formal_window_entry_keeps_deterministic_submission_conclusion(tmp_path,monkeypatch):
    path=_short_frames_trace(tmp_path,swap=False)
    monkeypatch.setattr(window_analysis,'read_windows',lambda *_,**__:[
        dict(row=2,trace=str(path),application_name='阅读器',
             start_ms=100010,end_ms=100060)])
    output=tmp_path/'formal-window'
    report=window_analysis.run_window_workbook('internal.xlsx',output,
        kind='fence-gap',download_workers=1,trace_workers=1,backend='python')
    result=json.loads((output/'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['conclusion']=='应用未送显'
    assert result['windows'][0]['diagnostic_reason']=='no_buffer_submission_observed'
    html=report.read_text(encoding='utf-8')
    assert '\\u5e94\\u7528\\u672a\\u9001\\u663e' in html
    assert '未提供该版本的调度状态，无法比较' not in html


def test_binary_sys_uses_native_trace_reader_without_converter(tmp_path):
    path = write_sys(tmp_path / 'capture.sys')
    config = _configuration(None)
    config['trace_streamer']={'enabled':False}  # Explicit reference-reader fixture.
    config['_workspace'] = str(tmp_path)
    result = _analyze_one_trace(path, [_row(path, 1000, 1000.001)],
                                'fence-gap', config, 'python')
    assert result[0]['status'] == 'analyzed'
    assert result[0]['frame_count'] == 0
    assert not (tmp_path / 'converted-traces').exists()


def test_binary_sys_window_uses_physical_event_bounds_when_decoded_bounds_are_narrow(tmp_path,monkeypatch):
    path=write_sys(tmp_path/'capture.sys')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['trace_streamer']={'enabled':False}
    original=window_analysis._parse_source
    def narrow_decoded_bounds(payload):
        source,raw,status=original(payload)
        raw['first_ns']=1_100_000_000;raw['last_ns']=1_200_000_000
        return source,raw,status
    monkeypatch.setattr(window_analysis,'_parse_source',narrow_decoded_bounds)
    result=_analyze_one_trace(path,[_row(path,1000,1000.001)],
                              'fence-gap',config,'python')
    assert result[0]['status']=='analyzed'


def test_outside_binary_sys_window_reports_both_clock_ranges(tmp_path,caplog):
    path=write_sys(tmp_path/'capture.sys')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    config['trace_streamer']={'enabled':False}
    result=_analyze_one_trace(path,[_row(path,2000,2000.001)],
                              'fence-gap',config,'python')
    assert result[0]['status']=='outside_trace'
    assert result[0]['trace_bounds_ms']==(1000.00001,1000.00003)
    assert 'input_ms=2000..2000.001' in caplog.text
    assert 'trace_ms=1000.00001..1000.00003' in caplog.text


def test_resynced_doframe_diagnostic_is_not_a_second_frame():
    raw = dict(thread_names={'10': 'main'}, functions={'10': [
        dict(name='Choreographer#doFrame 641508', start_ns=10, end_ns=100),
        dict(name='Choreographer#doFrame - resynced to 641518 in 20.3ms',
             start_ns=20, end_ns=90)]})
    frames, truncated = _candidate_frames(raw, 0, 110)
    assert not truncated
    assert [row['name'] for row in frames] == ['Choreographer#doFrame 641508']
