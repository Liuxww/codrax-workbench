"""Frame-end admission across windows through the production native ABI."""
import hashlib

import pytest

from test_native_fence_window_boundaries import trace
from test_native_parallel_1_sources_scopes import _execute, _source


def row(number, start, end, source='trace'):
    return dict(row=number, source_id=source, kind='fence-gap', start_ms=start,
                end_ms=end, platform='guest', thread_id=100, refresh_hz=60,
                application_name='com.example.app')


def sources(tmp_path, names=('trace',)):
    path=trace(tmp_path/'guest.ftrace')
    return [_source(name,path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            for name in names]


@pytest.mark.parametrize('start,end,excluded',[
    (1060,1106,True),   # End 1105 lies inside a prior window.
    (1060,1105,False),  # Half-open right boundary remains admissible.
    (1105,1106,True),   # Half-open left boundary is excluded.
    (1106,1110,False),  # Do not fill a gap before the prior window.
])
@pytest.mark.parametrize('reverse',[False,True])
def test_frame_end_in_prior_window_is_excluded_before_analysis(tmp_path,start,end,excluded,reverse):
    rows=[row(2,start,end),row(3,1110,1160)]
    if reverse:rows.reverse()
    result=_execute(tmp_path,sources(tmp_path),kind='fence-gap',rows=rows)
    windows=result['analysis']['window_calculations']
    # The existing native projection orders these records by workbook row.
    assert [w['row'] for w in windows]==[2,3]
    current=next(w for w in windows if w['row']==3)
    frames=current['frame_decision']['candidate_frames']
    assert any(f['end_ns']==1105000000 for f in frames) is not excluded
    if excluded:
        assert not frames
        assert not any(d['thread_id']==100 and d['end_ns']==1105000000 for d in current['details'])
    recovered=_execute(tmp_path,sources(tmp_path),kind='fence-gap',rows=rows,input_assets=result['continuation']['assets'])
    assert [w['frame_decision'] for w in recovered['analysis']['window_calculations']]==[w['frame_decision'] for w in windows]


def test_prior_windows_do_not_cross_trace_identity(tmp_path):
    rows=[row(2,1060,1110,'other'),row(3,1110,1160)]
    result=_execute(tmp_path,sources(tmp_path,('trace','other')),kind='fence-gap',rows=rows)
    assert any(f['end_ns']==1105000000 for f in result['analysis']['window_calculations'][1]['frame_decision']['candidate_frames'])


def test_all_prior_ranges_apply_including_nested_and_identical_windows(tmp_path):
    rows=[row(2,1060,1110),row(3,1070,1080),row(4,1110,1160),row(5,1110,1160)]
    result=_execute(tmp_path,sources(tmp_path),kind='fence-gap',rows=rows)
    windows=result['analysis']['window_calculations']
    assert windows[0]['frame_decision']['candidate_frames']
    assert all(not w['frame_decision']['candidate_frames'] for w in windows[1:])


@pytest.mark.parametrize('explicit_thread',[False,True])
def test_batch_admission_keeps_first_window_and_empty_later_windows(tmp_path,explicit_thread):
    rows=[row(n,1060,1160) for n in range(2,34)]
    if not explicit_thread:
        for value in rows:value.pop('thread_id')
    result=_execute(tmp_path,sources(tmp_path),kind='fence-gap',rows=rows)
    windows=result['analysis']['window_calculations']
    assert len(windows)==32
    assert windows[0]['frame_decision']['candidate_frames']
    assert all(not w['frame_decision']['candidate_frames'] for w in windows[1:])


def test_prior_range_uses_resolved_trace_time(tmp_path):
    from test_window_time_basis import _case
    source=_case(tmp_path)
    prior=dict(row(2,60,106,'time'),time_basis='trace-relative')
    current=row(3,1110,1160,'time')
    result=_execute(tmp_path,[source],kind='fence-gap',rows=[current,prior])
    windows=result['analysis']['window_calculations']
    assert windows[0]['frame_decision']['candidate_frames']
    assert windows[1]['frame_decision']['candidate_frames']==[]


def test_harmony_frame_end_uses_same_previous_window_limit(tmp_path):
    path=trace(tmp_path/'harmony.ftrace',harmony=True)
    source=_source('trace',path,platform='harmony',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    rows=[dict(row(2,1060,1106),platform='harmony'),dict(row(3,1110,1160),platform='harmony')]
    result=_execute(tmp_path,[source],kind='fence-gap',rows=rows)
    windows=result['analysis']['window_calculations']
    assert windows[0]['frame_decision']['candidate_frames']
    assert windows[1]['frame_decision']['candidate_frames']==[]
