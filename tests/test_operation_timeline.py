"""Operation timelines use the production native catalogue and comparison ports."""
import json

import pytest

from perfsage.vnext.operation_timeline import compare_timelines, drawing_lanes, read_timeline


T = 1_000_000_000


def scan(tmp_path, marks, *, side='single', platform='guest', owners=None,
         drawing=None, origin=T, operation='open', application='org.sample', preceding_work=False):
    path = tmp_path / (side+'.ftrace')
    rows = []
    for us, tid, pid, name in marks:
        for stamp, body in [(us, f'B|{pid}|{name}'), (us+1, f'E|{pid}')]:
            rows.append(f' app-{tid} ( {tid}) [000] .... 1.{stamp:06d}: tracing_mark_write: {body}\n')
    path.write_text(''.join(rows), encoding='utf8')
    return read_timeline(dict(path=str(path), format='text_ftrace', source_id=side, platform=platform), {},
                         side=side, application=application, operation=operation, execution_id='A',
                         marker_pids=owners or {'guest': 20, 'host': 10}, drawing_tid=100,
                         origin_ns=origin, operation_end_ns=T+100000, observation_ns=(T,T+100000),
                         drawing=drawing,preceding_work=preceding_work)


@pytest.mark.parametrize('platform,callback,method',[
    ('android','Choreographer#doFrame ','Reader#open'),
    ('guest','Choreographer#doFrame ','Reader#open'),
    ('harmony','H:ReceiveVsync ','H:Reader::Open')])
def test_work_between_callbacks_is_owner_only(tmp_path,platform,callback,method):
    result=scan(tmp_path,[(1,100,20,callback+'1'),(4,100,20,method),
        (6,100,30,'Other#owner'),(8,110,20,'Other#thread'),(10,100,20,'url https://secret'),
        (12,100,20,method),(14,100,20,callback+'2'),(16,100,20,'Later#work')],
        platform=platform,owners={platform:20},preceding_work=True)
    assert result['preceding_work']==[[1,2,14,[['method',method.removeprefix('H:'),4,3,2,2]]]]


@pytest.mark.parametrize('platform', ['harmony','android','guest'])
def test_scoped_package_witnesses(tmp_path,platform):
    tail='example.package'
    def launch(package):
        return ('H:[Window]startSceneFromIcon bundleName:' if platform=='harmony' else 'launching: ')+package
    def resolve(*names):
        return scan(tmp_path,[(5+i*3,30,30,name) for i,name in enumerate(names)],
                    application=tail,platform=platform,owners={platform:20})['resolved_application']
    a,b='org.'+tail,'com.'+tail
    assert resolve(launch(a),launch(a))==a
    assert resolve(launch(a),launch(b))==''
    assert resolve(launch(a+':worker'),'performResume:'+a+'.Activity')==tail
    if platform=='guest':
        assert resolve('H:[Window]startSceneFromIcon bundleName:'+a)==tail


def test_guest_namespace_callback_clock_and_privacy(tmp_path):
    result = scan(tmp_path, [
        (1,100,20,'bindApplication'),
        (4,210,30,'H:RSJankStats::ReportEventFirstFrame app pid 10'),
        (7,100,20,'performResume:org.sample.Main'),
        (9,100,20,'Choreographer#doFrame 32'),
        (11,100,20,'DrawFrames setSurfaceName secret'),
        (13,100,20,'DrawFrames 32'),
        (15,110,20,'onFrameAvailable - VRI[private]'),
        (17,10,10,'H:INTERACTION_APP_JANK: sceneId =OPEN, startTime=31(ms),maxFrameTime=23(ms), jankCount=[1,0,2]'),
        (19,10,10,'H:OnImageLoadSuccess [7-3-8-9]-[file://media/secret]'),
        (21,10,10,'H:FrameNode[Image][id:7][parentId:3]::RenderTask'),
        (100000,100,20,'performStop:org.sample.Main'),
    ], origin=T+7000)
    events = result['events']
    assert events[0]['offset_ns'] == -6000
    assert events[1]['scope']=='subject' and events[1]['marker_pid']==30
    assert events[1]['params']['subject_pid']==10 and events[1]['layer']=='host'
    assert events[3]['marker_pid']==20 and events[3]['thread_id']==100
    assert [e['kind'] for e in events[4:7]]==['render_surface','render_frame','buffer_available']
    assert events[7]['params']['buckets']==[1,0,2]
    assert events[9]['params']['preceding_load_ref']==8
    assert len(events)==10 and len(result['frames'])==1
    assert result['frames'][0]['behavior_index']==0
    assert result['coverage']['host_guest_frame_link']=='unknown'
    assert 'secret' not in json.dumps(result) and 'private' not in json.dumps(result)


def test_harmony_contacts_by_pointer_cancellation_and_missing_down(tmp_path):
    marks = [(i*10,100,100,f'H:DispatchTouchEvent id:{pointer}, pointX=1.5 pointY=2 type={action}')
             for i,(pointer,action) in enumerate([(1,0),(2,0),(1,2),(2,3),(1,1),(3,1)],1)]
    result = scan(tmp_path, marks, platform='harmony', owners={'harmony':100})
    assert [(g['state'],g['event_ids']) for g in result['gestures']]==[
        ('complete',[0,2,4]),('cancelled',[1,3])]
    assert result['events'][0]['params']['x']==1.5
    assert result['coverage']['orphan_contacts']==1
    assert [a['event_id'] for a in result['anchors']]==[4]


def test_android_no_finger_and_missing_evidence(tmp_path):
    result = scan(tmp_path, [(1,100,100,'deliverInputEvent'),(4,100,100,'RV Scroll')],
                  platform='android', owners={'android':100})
    assert result['coverage']['touch_coordinates']=='not_observed'
    assert not result['gestures'] and not result['drawing_stages']
    assert result['coverage']['counts']=={'input_delivery':1, 'scroll':1}


def test_paired_ranges_preserve_partial_stage_and_native_frame_time(tmp_path):
    lane = dict(operation_duration_us=[100,100],missing=[dict(side='baseline',start_us=71,end_us=90)])
    for side in ('target','baseline'):
        lane.update({side+'_source':side,side+'_tid':100,side+'_origin_ns':T,
                     side+'_points':'20,11,1;50,2;',side:[[0,50,1,1,False],[50,90,1,1,False]]})
    lanes = drawing_lanes([lane])
    marks = [(3,100,20,'bindApplication'), (11,100,20,'performResume:org.sample.Main'),
             (20,100,20,'Choreographer#doFrame 32'),(50,100,20,'Choreographer#doFrame 33')]
    t,b = [scan(tmp_path,marks,side=s,drawing=lanes[s]) for s in ('target','baseline')]
    paired = compare_timelines(t,b)
    assert [f['stage_index'] for f in t['frames']]==[0,1]
    assert t['frames'][0]['jank'] and t['frames'][0]['duration_us']==11
    assert paired['drawing_ranges'][0]['baseline']==[T+20000,T+71000]
    assert paired['behavior_ranges'][0]['target_ns']==[T+3000,T+11000]
    assert len(t['drawing_stages'])==2
    other = scan(tmp_path,marks,side='baseline',drawing=lanes['baseline'],operation='close')
    assert not compare_timelines(t,other)['drawing_ranges']
    repeated = scan(tmp_path,marks+[(55,100,20,'performResume:org.sample.Main')],side='baseline')
    conflict = compare_timelines(t,repeated)
    assert conflict['event_pairs'][-1]['reason']=='repeated' and conflict['unpaired']
    assert not conflict['behavior_ranges'] and not conflict['drawing_ranges']
