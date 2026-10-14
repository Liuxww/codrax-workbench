from copy import deepcopy

from perfsage.startup_report import latency_comparison_html


def comparison(delta=152):
    return dict(delta_ms=delta,entries=[dict(label=name,phase='present',
        target_ms=max(value,0),baseline_ms=max(-value,0),delta_ms=value)
        for name,value in [('small',3),('third',21),('second',33),
                           ('largest',103),('offset',-66),('fourth',20),('tiny',1)]])


def test_focus_keeps_major_increases_and_offset_without_mutating_analysis():
    data=comparison();before=deepcopy(data)
    html=latency_comparison_html('first',data)
    focus,details=html.split('<details class="startup-latency-details">')
    assert focus.index('largest')<focus.index('second')<focus.index('third')<focus.index('offset')
    assert 'fourth' not in focus and 'small' not in focus
    assert 'fourth' in details and 'small' in details and 'tiny' not in html
    assert data==before


def test_improvement_focus_reverses_direction_and_retains_large_regression():
    data=comparison(-152)
    for entry in data['entries']:
        entry['delta_ms']=-entry['delta_ms']
    focus=latency_comparison_html('first',data).split('<details')[0]
    assert all(name in focus for name in ('largest','second','third','offset'))
    assert 'fourth' not in focus


def test_small_changes_do_not_expand_to_fill_three_slots():
    data=comparison(1000)
    focus=latency_comparison_html('first',data).split('<details')[0]
    assert 'largest' in focus and 'second' not in focus and 'offset' not in focus


def test_near_cancelling_changes_and_empty_tables():
    assert 'largest' in latency_comparison_html('first',comparison(0))
    assert latency_comparison_html('first',dict(delta_ms=1,entries=[]))==''
