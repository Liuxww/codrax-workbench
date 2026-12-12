import pytest

from perfsage.vnext.baseline_trace_links import BaselineTraceLinks, save_source_operations


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'android'])
def test_unmatched_frame_links_each_capture_of_same_execution_and_operation(platform):
    def source(sid, execution, start, end):
        return dict(source_id=sid, path=f'/inputs/Case_{execution}/hitrace/{sid}.sys',
                    side='baseline', platform=platform, trace_start_ns=start, trace_end_ns=end)

    sources = [source('one', 'A', 0, 5000), source('two', 'A', 5000, 9000),
               source('later', 'A', 9000, 12000), source('other', 'B', 0, 5000)]
    sources[1].update(path='/cache/two.sys', test_case_name='Case', test_case_execution_id='A')
    scopes = [dict(side='baseline', test_case_name='Case', test_case_execution_id=execution,
                   operation_name='scroll', start_us=1, end_us=9) for execution in ('A', 'B')]
    scopes.append(dict(scopes[0], operation_name='launch', start_us=9, end_us=12))
    save_source_operations(sources, dict(sources=sources, local_scopes=scopes))
    links = BaselineTraceLinks(dict(sources=sources))
    row = dict(scope=dict(test_case_name='Case', test_case_execution_id='A', operation_name='scroll'))
    card = dict(baseline=None, baseline_match=dict(matched=False))
    links.add(links.key(row), 'one')
    projected = links.project(card, row)
    assert [item['source_id'] for item in projected['baseline_traces']] == ['one', 'two']
    assert [item['trace_url'].rsplit('/', 1)[1] for item in projected['baseline_traces']] == ['one.sys', 'two.sys']
    assert projected['baseline'] is None and not projected['baseline_match']['matched']
    assert links.project(card, dict(scope=dict(row['scope'], test_case_execution_id=''))) == card
