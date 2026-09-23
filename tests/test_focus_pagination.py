from copy import deepcopy
from perfsage.finding_links import measured_impact_duration, presentation_sort_key
from perfsage.scoped_preview import problem_focus


def test_duration_tie_break_is_measured_deduplicated_and_unknown_last():
    def finding(name, duration):
        return dict(problem_id=name,title=name,result_type='root_cause',impact={'affected_frames':1},
                    evidence=[] if duration is None else [dict(frame_key=name,value_us=duration*1000)])
    rows=[finding('unknown',None),finding('short',10),finding('long',30),finding('zero',0)]
    rows[1]['evidence']*=5
    assert measured_impact_duration(rows[1])==10
    original=deepcopy(rows)
    ordered=sorted(rows,key=presentation_sort_key)
    assert [p['title'] for p in ordered]==['long','short','zero','unknown']
    html=problem_focus(rows)
    assert html.index('>long</a>')<html.index('>short</a>')<html.index('>zero</a>')<html.index('>unknown</a>')
    assert '第 1 / 2 页 · 共 4 条' in html
    assert 'data-focus-page="1" hidden' in html
    assert rows==original


def test_measured_difference_precedes_absolute_time_when_pair_available():
    item=dict(evidence=[dict(frame_key='a',value_us=100000,
        explanation={'target':{'total_ms':100},'baseline':{'total_ms':95}})])
    assert measured_impact_duration(item)==5
