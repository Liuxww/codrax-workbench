from perfsage.frame_marker_statistics import FrameMarkerStatistics, rarity_weights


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
