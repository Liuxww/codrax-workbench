import pytest

from perfsage.vnext import window_analysis


@pytest.mark.parametrize('threshold_ns,expected',[
    (33_333_334, ['fence-3']), (16_666_666, ['fence-3']), (40_000_000, []),
])
def test_chart_marks_only_fences_after_long_completion_gaps(monkeypatch,threshold_ns,expected):
    # The first fence is outside the visible window. Display 1 interleaves
    # with display 0 and must not change display 0's completion intervals.
    markers=[dict(thread_id=555,name=name,start_ns=start*1_000_000,end_ns=end*1_000_000)
             for name,start,end in [
                 ('H:Waiting for PresentFence_0 1',0,1),
                 ('H:Waiting for PresentFence_0 2',10,11),
                 ('H:Waiting for PresentFence_1 1',29,30),
                 ('H:Waiting for PresentFence_0 3',50,51),
                 ('H:Waiting for PresentFence_1 2',39,40),
                 ('H:Waiting for PresentFence_0 4',60,61)]]
    raw=dict(functions={'555':markers})
    events=[dict(id='fence-'+str(index),name=marker['name'],
                 start_ms=marker['start_ns']/1e6-10,end_ms=marker['end_ns']/1e6-10)
            for index,marker in enumerate(markers) if marker['end_ns']>10_000_000]
    def query(raw,queries,backend):
        assert queries[0]['frame_start_ns']==10_000_000
        return [dict(frame_trace_window=dict(tracks=[dict(
            thread_key='555',kind='slice',events=events)]))]
    monkeypatch.setattr(window_analysis,'query_snapshot',query)
    chart=window_analysis._interval_trace_chart(raw,[],{},markers,10_000_000,70_000_000,
                                               200_000_000,'python',threshold_ns=threshold_ns)
    assert [item['id'] for item in chart['evidence_events']]==expected
    assert len(chart['tracks'][0]['events'])==5  # normal fences remain visible


def test_first_fence_is_not_highlighted_by_its_wait_duration(monkeypatch):
    marker=dict(thread_id=555,name='Waiting for PresentFence',start_ns=0,end_ns=100_000_000)
    raw=dict(functions={'555':[marker]})
    monkeypatch.setattr(window_analysis,'query_snapshot',lambda *args: [dict(
        frame_trace_window=dict(tracks=[dict(thread_key='555',kind='slice',events=[
            dict(id='only',name=marker['name'],start_ms=0,end_ms=100)])]))])
    chart=window_analysis._interval_trace_chart(raw,[],{},[marker],0,110_000_000,
                                               200_000_000,'python')
    assert chart['evidence_events']==[]
