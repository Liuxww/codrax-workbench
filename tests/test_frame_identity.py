from perfsage.frame_identity import match_jank_frames


def frame(time, number=1, trace='t', thread=1):
    return dict(trace_id=trace,frame_id=number,thread_id=thread,frame_start_time_us=time)


def test_time_tolerance_inclusive_and_thread_not_required():
    assert match_jank_frames([frame(0)], [frame(1_000_000,thread=9)])=={0:0}
    assert match_jank_frames([frame(0)], [frame(1_000_001)])=={}


def test_trace_and_number_must_match():
    assert match_jank_frames([frame(0)], [frame(0,number=2),frame(0,trace='other')])=={}


def test_closest_edges_first_and_one_to_one_for_missing_numbers():
    full=[frame(0,-1),frame(100,-1)]
    jank=[frame(80,-1),frame(10,-1),frame(90,-1)]
    assert match_jank_frames(full,jank)=={1:0,2:1}
