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


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'android'])
@pytest.mark.parametrize('comparison', [True, False])
def test_target_trace_links_sort_and_keep_captures_without_findings(platform, comparison):
    def source(sid, start, side='target'):
        return dict(source_id=sid, path=f'/inputs/Case_A/hitrace/{sid}.sys', platform=platform,
                    trace_start_ns=start, trace_end_ns=start+5000, side=side)
    sources = [source('last', 10000), source('current', 5000), source('first', 0),
               source('next-operation', 15000)]
    if comparison:
        sources.extend([source('base2', 5000, 'baseline'), source('base1', 0, 'baseline')])
    scope = dict(test_case_name='Case', test_case_execution_id='A', operation_name='scroll')
    scopes = [dict(scope, side=side, start_us=0, end_us=15) for side in ('target', 'baseline')]
    save_source_operations(sources, dict(sources=sources, local_scopes=scopes))
    links = BaselineTraceLinks(dict(sources=sources))
    row = dict(source_id='current', side='target', scope=scope)
    links.add(links.key(row), 'current')
    card = dict(target={}, baseline=None)
    projected = links.project(card, row)
    assert [t['source_id'] for t in projected['target_traces']] == ['first','current','last']
    assert projected['target']['source_id'] == 'current' and card['target'] == {}
    assert [t['source_id'] for t in projected.get('baseline_traces', [])] == (
        ['base1','base2'] if comparison else [])


def test_target_links_use_aligned_capture_time_across_clock_resets():
    key=('case','1','scroll')
    sources=[dict(source_id=sid, side='target', path=f'/{sid}.sys', report_operations=[key],
                  trace_start_ns=start, trace_end_ns=start+10,
                  clock_alignment=dict(status='aligned',offset_ns=offset))
             for sid,start,offset in [('new',100,1000),('old',800,100)]]
    links=BaselineTraceLinks(dict(sources=sources))
    row=dict(source_id='new',scope=dict(test_case_name='case',test_case_execution_id='1',operation_name='scroll'))
    assert [t['source_id'] for t in links.project(dict(target={}),row)['target_traces']]==['old','new']
