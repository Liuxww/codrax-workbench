from test_native_cleanup_matching_sync import execute, frame
import pytest


def aligned_case(tmp_path, platform, variant, transition=None):
    lane = 'harmony' if platform == 'harmony' else 'aosp'
    marker = ('H:JsUIAbility::OnForeground()' if lane == 'harmony'
              else 'performResume:com.example.shop.Detail')
    def sequence(tid, base):
        rows = [frame(base+i, 1.1+i*.1, .055 if i==22 and tid==100 else .005,
                      tid=tid, platform=lane, name='com.example.shop') for i in range(51)]
        t = 3.15 if tid==100 else 3.45
        event = transition or marker
        calls = [(tid,event,t,t+.001)]
        if tid!=100:
            if variant=='repeat':
                calls.append((tid,event,4.55,4.551))
            elif variant=='missing':
                calls=[]
            elif variant=='opposite':
                calls = [(tid, 'onWindowFocusChanged:false', t, t+.001)]
        if transition == 'MSG_WINDOW_FOCUS_CHANGED':
            component = 'Other' if tid == 300 and variant == 'different' else 'Detail'
            calls.insert(0, (tid, 'performResume:com.example.shop.' + component, 1.02, 1.021))
        return rows,calls
    a,left=sequence(100,1000)
    b,right=sequence(300,2000)
    return execute(tmp_path,a,b,target_calls=left,baseline_calls=right,selected_platform=platform,
                   application_name='com.example.shop',operation_windows=[(1,1000000,6300000)],frame_cards=True)


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
@pytest.mark.parametrize('variant',['unique','repeat','missing'])
def test_lifecycle_drawing_boundaries(tmp_path,platform,variant):
    result=aligned_case(tmp_path,platform,variant)
    doc=result['analysis']['comparison_contract']['frame_matching']
    assert doc['rows']
    edges=[(x['target'][0][0],x['baseline'][0][0]) for x in doc['drawing_stages'] if x.get('lifecycle_boundary')]
    assert edges==([(2150000,2450000)] if variant=='unique' else [])
    if variant=='unique':
        last=doc['drawing_stages'][-1]
        assert last['target'][0][3]==last['baseline'][0][3]>0


@pytest.mark.parametrize('platform,event,identity', [
    ('aosp', 'onWindowFocusChanged:true', 'focus_change:gain'),
    ('guest', 'MSG_WINDOW_FOCUS_CHANGED', 'focus_change:after:com.example.shop.Detail'),
    ('harmony', 'H:onPageShow', 'page_show'),
    ('guest', 'View visibilityChanged oldVisibility=8 newVisibility=0', 'visibility:8:0'),
])
@pytest.mark.parametrize('variant', ['unique', 'repeat', 'missing'])
def test_window_boundaries_shared_across_consumers(tmp_path, platform, event, identity, variant):
    data = aligned_case(tmp_path, platform, variant, event)['analysis']
    matching = data['comparison_contract']['frame_matching']
    pair, = matching['operation_alignment']
    boundaries = [span['lifecycle_boundary'] for span in matching['drawing_stages']
                  if 'lifecycle_boundary' in span]
    assert boundaries == ([identity] if variant == 'unique' else [])
    from perfsage.vnext.operation_behavior_report import drawing_observations
    observation, = drawing_observations([pair])
    assert ('双侧对齐的行为边界' in observation) == (variant == 'unique')
    if variant == 'unique':
        assert '2.150 s' in observation and '2.450 s' in observation
    assert len(data['user_operation_replays']) == 2
    for replay in data['user_operation_replays']:
        side = replay['side']
        track = pair[side]
        assert replay['stage_basis'] == 'operation_alignment'
        assert replay['stages'] == [stage[:5] for stage in track['stages']]
        assert replay['missing'] == track['missing']
        if variant == 'unique':
            at = 2150000 if side == 'target' else 2450000
            assert replay['behavior_boundaries'] == track['behavior_boundaries'] == [[at, identity]]


@pytest.mark.parametrize('variant,event', [('opposite', 'onWindowFocusChanged:true'),
                                           ('different', 'MSG_WINDOW_FOCUS_CHANGED')])
def test_conflicting_focus_evidence_does_not_create_shared_boundary(tmp_path, variant, event):
    data = aligned_case(tmp_path, 'aosp', variant, event)['analysis']
    stages = data['comparison_contract']['frame_matching']['drawing_stages']
    assert stages and all('lifecycle_boundary' not in span for span in stages)
