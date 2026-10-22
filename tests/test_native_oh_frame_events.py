"""OH markers must reach production frame correspondence and saved events."""
import hashlib
import re
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import _config, _source


def execute(tmp_path, markers, *, baseline_markers=None):
    sources=[]
    operations=[]
    for side,duration,events in [('target',.08,markers),
                                 ('baseline',.01,markers if baseline_markers is None else baseline_markers)]:
        path=tmp_path/(side+'.ftrace')
        _trace(path,[(41,1.,duration,('BusinessPaint',))])
        lines=path.read_text('utf8').replace('Choreographer#doFrame 41',
            'H:OnVsyncEvent now:1000000000 vsyncId:41').splitlines(True)
        for stamp,label,*identity in events:
            tid=identity[0] if identity else 100
            comm='com.example.app' if tid==100 else 'foreign'
            for at,payload in [(stamp,'B|%d|%s'%(tid,label)),(stamp+.000001,'E')]:
                lines.append('%s-%d (%d) [000] .... %.9f: print: %s\n'%(comm,tid,tid,at,payload))
        lines.sort(key=lambda line:float(re.search(r' (\d+\.\d+):',line)[1]))
        path.write_text(''.join(lines),'utf8')
        sources.append(_source(side,path,side=side,platform='openharmony',
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        operations.append(dict(source_id=side,side=side,application_name='com.example.app',
            test_case_name='case',test_case_execution_id='1',operation_index=1,
            operation_name='open',start_us=900000,end_us=1200000,time_domain='trace'))
    config=_config('frame_duration');config['frame_platform']='harmony'
    manifest=dict(run_id='oh-events',config=config,sources=sources,metrics=[],local_scopes=operations)
    request=_request(manifest,'oh-events','oh-events',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/source['source_id'])) for source in sources]
    return native_unit.execute(request),request


@pytest.mark.parametrize('label,kind',[
    ('H:JsUIAbility::OnStart','start'),
    ('JsUIAbility::OnForeground','resume'),
    ('H:void OHOS::AbilityRuntime::JsUIAbility::OnBackground()','pause'),
    ('H:JsUIAbility::OnStop()','stop')])
def test_oh_lifecycle_reaches_frame_matching_and_timeline(tmp_path,label,kind):
    result,request=execute(tmp_path,[(.99,label)])
    analysis=result['analysis']
    events=analysis['operation_frame_observations']['events']
    assert {(r['side'],r['event_type']) for r in events}=={('target',kind),('baseline',kind)}
    row,=analysis['comparison_contract']['frame_matching']['rows']
    assert row['status']=='baseline_normal'
    assert row['similarity_components']['lifecycle']==1
    assert row['target_frame_ref']['thread_id']==100
    request['input_assets']=result['continuation']['assets']
    recovered=native_unit.execute(request)
    assert recovered['analysis']['operation_frame_observations']['events']==events
    assert recovered['analysis']['comparison_contract']['frame_matching']['rows']==analysis['comparison_contract']['frame_matching']['rows']


@pytest.mark.parametrize('sequence,kind',[
    (['H:DispatchTouchEvent id:0, pointX=1 pointY=2 type=0',
      'H:DispatchTouchEvent id:0, pointX=1 pointY=2 type=1'],'click'),
    (['DispatchTouchEvent type:0','DispatchTouchEvent type:2','DispatchTouchEvent type:1'],'swipe'),
    (['DispatchTouchEvent type=0','DispatchTouchEvent type=3','DispatchTouchEvent type=1'],None),
    (['DispatchTouchEvent id:0, type=0','DispatchTouchEvent id:1, type=1'],None),
    (['DispatchTouchEvent type=1'],None),
    (['DispatchTouchEvent type=0','DispatchTouchEvent type=10'],None),
    (['PostEventDispatchTouchEvent type=0','PostEventDispatchTouchEvent type=1'],None),
    (['DispatchTouchEvent type=0','NotDispatchTouchEvent type=1'],None),
])
def test_oh_touch_sequence_is_used_by_correspondence(tmp_path,sequence,kind):
    result,_=execute(tmp_path,[(.98+i*.002,label) for i,label in enumerate(sequence)])
    events=result['analysis']['operation_frame_observations']['events']
    assert {e['event_type'] for e in events}==({kind} if kind else set())
    row,=result['analysis']['comparison_contract']['frame_matching']['rows']
    assert row['status']=='baseline_normal'
    assert ('interaction' in row['similarity_components'])==bool(kind)


def test_oh_foreign_thread_and_lifecycle_lookalikes_do_not_anchor_frames(tmp_path):
    result,_=execute(tmp_path,[(.97,'H:JsUIAbility::OnForeground',200),
        (.98,'H:DispatchTouchEvent type=0',200),(.99,'H:DispatchTouchEvent type=1',200),
        (.995,'JsUIAbility::OnForegroundExtra')])
    assert not result['analysis']['operation_frame_observations']['events']
    row,=result['analysis']['comparison_contract']['frame_matching']['rows']
    assert 'lifecycle' not in row['similarity_components']
    assert 'interaction' not in row['similarity_components']


def test_oh_different_lifecycle_phases_cannot_force_correspondence(tmp_path):
    result,_=execute(tmp_path,[(.99,'H:JsUIAbility::OnForeground')],
        baseline_markers=[(.99,'H:JsUIAbility::OnBackground')])
    document=result['analysis']['comparison_contract']['frame_matching']
    row,=document['rows']
    assert row['status']=='unmatched'
    assert not document['baseline_references']


def window_result(tmp_path,markers):
    from test_native_window_direct import request,window
    data=request(tmp_path,rows=[dict(window(),platform='harmony')])
    path=Path(data['manifest']['sources'][0]['path'])
    lines=path.read_text('utf8').replace('Choreographer#doFrame 42',
        'H:OnVsyncEvent now:1001000000 vsyncId:42').splitlines(True)
    for start,end,tid,marker in markers:
        lines+=['com.demo.app-%d (%d) [000] .... %.9f: print: %s\n'%(tid,tid,stamp,payload)
            for stamp,payload in [(start,'B|%d|%s'%(tid,marker)),(end,'E')]]
    lines.sort(key=lambda line:float(re.search(r' (\d+\.\d+):',line)[1]))
    path.write_text(''.join(lines),'utf8')
    for source in data['manifest']['sources']+data['input_assets']:
        source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        source['platform']='openharmony'
    row,=native_unit.execute(data)['analysis']['window_calculations']
    return row


@pytest.mark.parametrize('marker,expected',[
    ('H:JsUIAbility::OnForeground','first_frame_after_event'),
    ('H:void OHOS::AbilityRuntime::JsUIAbility::OnBackground()','first_frame_after_event'),
    ('H:DispatchTouchEvent id:0, type=1','first_frame_after_event'),
    ('H:DispatchTouchEvent type=10','visibility_unverified'),
    ('PostEventDispatchTouchEvent type=1','visibility_unverified'),
    ('JsUIAbility::OnForegroundExtra','visibility_unverified')])
def test_oh_window_event_first_frame_uses_native_context(tmp_path,marker,expected):
    row=window_result(tmp_path,[(.998,.999,10,marker)])
    assert row['experience_impact']['code']==expected
    if expected=='first_frame_after_event':
        assert 'JsUIAbility::' in row['experience_impact']['conclusion'] or 'DispatchTouchEvent UP' in row['experience_impact']['conclusion']
    assert row['details'][0]['primary_conclusion']['mechanism']=='function_load'


@pytest.mark.parametrize('marks',[
    [(.998,.999,20,'H:JsUIAbility::OnForeground')],
    [(.400,.401,10,'H:DispatchTouchEvent type=1')],
    [(.990,.991,10,'H:DispatchTouchEvent type=1'),
     (.995,.996,10,'H:OnVsyncEvent now:995000000 vsyncId:40')]])
def test_oh_first_frame_rejects_foreign_old_and_intervening_events(tmp_path,marks):
    assert window_result(tmp_path,marks)['experience_impact']['code']=='visibility_unverified'


@pytest.mark.parametrize('tail,expected',[
    ([], 'click_first_frame'),
    ([(.996,.997,10,'H:DispatchTouchEvent id:0, type=3')],'visibility_unverified')])
def test_oh_initial_touch_moves_respect_cancel(tmp_path,tail,expected):
    marks=[(.990,.991,10,'H:DispatchTouchEvent id:0, type=0'),
           (.995,.9955,10,'H:DispatchTouchEvent id:0, type=2')]+tail
    row=window_result(tmp_path,marks)
    assert row['experience_impact']['code']==expected
    if expected=='click_first_frame':assert 'DispatchTouchEvent DOWN' in row['experience_impact']['evidence']
