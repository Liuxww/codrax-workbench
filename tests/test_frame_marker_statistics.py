from perfsage.frame_marker_statistics import FrameMarkerStatistics, rarity_weights
from perfsage.frame_behavior_context import enrich_frames
from perfsage.interaction_alignment import InteractionFrameMatcher


def rows(n=40):
    return [dict(app_name='app', process_name='app', trace_path_id='trace', thread_id=1,
                 kernel_time=i*20000, _behavior_profile={'draw': {}, **({'translationX': {}} if i==2 else {})}) for i in range(n)]


def test_presence_not_invocations_and_retry_deduplication(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    frames=rows()
    frames[0]['_behavior_profile']['draw']={'count':100}
    store.observe(frames)
    before=store.snapshot(frames)
    store.observe(frames)
    assert store.snapshot(frames)==before
    assert before[('app','main')]['draw']==40
    assert before[('app','main')]['translationX']==1
    weights=rarity_weights(frames,before)[('app','main')]
    assert weights['draw']==0 and weights['translationX']>.5


def test_history_suppresses_common_marker_in_small_new_population(tmp_path):
    store=FrameMarkerStatistics(tmp_path/'stats.sqlite')
    store.observe(rows())
    assert rarity_weights(rows(2),store.snapshot(rows(2)))[('app','main')]['draw']==0


def test_translation_is_eligible_but_distant_marker_is_not():
    frame=dict(thread_id=1,kernel_time=300000,_vnext_start_ns=300000000,
               _vnext_end_ns=310000000,_vnext_row_id=1)
    enrich_frames([frame],{'1':[dict(id=2,name='animator:translationX',start_ns=301000000,end_ns=302000000),
                               dict(id=3,name='distant',start_ns=1000000,end_ns=2000000)]})
    assert ('animator:translationX',-1000) in frame['_behavior_anchors']
    assert not any(n=='distant' for n,_ in frame['_behavior_anchors'])


def test_single_sided_point_is_not_used_as_anchor(tmp_path):
    from test_frame_behavior_matching import frame
    a=frame('target',100000);b=frame('baseline',100000)
    a['_behavior_anchors']=(('translationX',0),)
    matcher=InteractionFrameMatcher(marker_statistics=FrameMarkerStatistics(tmp_path/'stats.sqlite'))
    output=matcher.match_target_frames([a],[b],{'t::target'})
    reasons=[r for c in output[0]['alignment']['candidates'] for item in c['candidates'] for r in item['reasons']]
    assert not any('translationX' in r for r in reasons)
