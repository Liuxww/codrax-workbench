import pytest

from perfsage.vnext.baseline_trace_links import BaselineTraceLinks, save_source_operations


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'android'])
def test_unmatched_native_operation_context_supplies_trace_without_baseline_findings(platform):
    sources = [dict(source_id=sid, side=side, path=f'/{sid}.sys', platform=platform)
               for sid, side in [('t', 'target'), ('b', 'baseline')]]
    links = BaselineTraceLinks(dict(sources=sources))
    row = dict(source_id='t', scope=dict(test_case_name='case', test_case_execution_id='1', operation_name='op'))
    context = dict(basis='same_execution_operation', execution_id='1', operation_key='key',
                   target=dict(source_id='t'), baseline=dict(source_id='b'), baseline_frame_confirmed=False)
    card = dict(baseline_match=dict(matched=False, codrax_context=context))
    projected = links.project(card, row)
    assert [t['source_id'] for t in projected['baseline_traces']] == ['b']
    assert projected['baseline_match'] == card['baseline_match']
    context.update(execution_id='2')
    assert 'baseline_traces' not in links.project(card, row)
    context.update(execution_id='1', basis='original_traces', source_pair_basis='explicit_source_pair')
    assert 'baseline_traces' not in links.project(card, row)


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'android'])
def test_unmatched_cards_share_verified_sources_before_render_and_refresh(platform):
    from perfsage.vnext.frame_card_report import FrameReportScan
    from test_report_baseline_view import data

    result = dict(data(), sources=[dict(source_id=s, side=side, platform=platform, path=f'/{s}.sys')
        for s, side in [('t', 'target'), ('b1', 'baseline'), ('b2', 'baseline')]])
    scan = FrameReportScan(result, index_rows=True)
    scope = dict(test_case_name='case', test_case_execution_id='1', operation_name='op')
    row = dict(source_id='t', side='target', scope=scope, observation_id='first',
               frame_card=dict(baseline_match=dict(matched=False)))
    scan.add(0, row)
    for index, sid in enumerate(('b1','b2'), 1):
        context = dict(basis='same_execution_operation', execution_id='1', operation_key='key',
                       target=dict(source_id='t'), baseline=dict(source_id=sid))
        scan.add(index, dict(row, observation_id=sid,
            frame_card=dict(baseline_match=dict(matched=False, codrax_context=context))))
    refreshed = FrameReportScan(result)
    refreshed.refresh(scan.publication_index(), None, lambda: None)
    for view in (scan, refreshed):
        projected = view.baseline_links.project(row['frame_card'], row)
        assert [t['source_id'] for t in projected.get('baseline_traces', [])] == ['b1','b2']
        assert projected['baseline_match'] == dict(matched=False)
        other = dict(row, scope=dict(scope, test_case_execution_id='2'))
        assert 'baseline_traces' not in view.baseline_links.project(row['frame_card'], other)


def test_saved_catalog_and_frame_link_use_same_operation_suffix_rule():
    links = BaselineTraceLinks(dict(sources=[dict(source_id='b', side='baseline', path='/b.sys',
                                                report_operations=[['case','1','op\r\n']])]))
    row = dict(scope=dict(test_case_name='case', test_case_execution_id='1', operation_name='op \t'))
    assert links.project({}, row)['baseline_traces'][0]['source_id'] == 'b'


def test_saved_operation_aliases_and_card_fields_do_not_link_unknown_operations():
    links = BaselineTraceLinks(dict(sources=[dict(source_id='b', side='baseline', path='/b.sys')]))
    links.add(links.key(dict(scope=dict(test_case_execution_id='1', test_scene_name='case', operation='op'))), 'b')
    card = dict(test_scene_name='case', atom_scene_operation='op')
    row = dict(scope=dict(test_case_execution_id='1'), frame_card=card)
    assert links.project(card, row)['baseline_traces'][0]['source_id'] == 'b'
    card['atom_scene_operation'] = '未提供操作'
    assert not links.key(row)[2]


def test_redraw_recovers_missing_segment_with_partial_saved_membership(tmp_path):
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.frame_card_report import render_chunks
    from perfsage.vnext.result_store import write_result
    from test_report_baseline_view import card, data, payload

    sources = [dict(source_id=sid, side=side, path=f'/{sid}.sys')
               for sid, side in [('t', 'target'), ('b1', 'baseline'), ('b2', 'baseline')]]
    for source in sources[:2]:
        source['report_operations'] = [('case', '1', 'op')]
    scope = dict(test_case_name='case', test_case_execution_id='1', operation_name='op')
    write_result(tmp_path/'import.json', dict(sources=sources, local_scopes=[
        dict(scope, side='baseline', source_id='b2', start_us=1, end_us=5)]))
    view = data()
    row = dict(observation_id='target', source_id='t', side='target', metric_kind='jank', scope=scope,
               frame_card=dict(card('target'), baseline_match=dict(matched=False)))
    path = tmp_path/'analysis.json'
    write_result(path, dict(frame_card_schema=SCHEMA, report_layout=view['report_layout'],
        overview=view['overview'], frame_page_overview=view['frame']['overview'], sources=sources, findings=[row]))
    item = payload(''.join(render_chunks(path)))['frame']['items'][0]
    assert [t['source_id'] for t in item['baseline_traces']] == ['b1', 'b2']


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


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'android'])
def test_absent_baseline_trace_requires_known_coverage(platform):
    source = dict(source_id='b', side='baseline', platform=platform,
                  test_case_name='case', test_case_execution_id='1')
    row = dict(scope=dict(test_case_name='case', test_case_execution_id='1', operation_name='op'))
    card = dict(baseline_match=dict(matched=False))

    def project(**fields):
        return BaselineTraceLinks(dict(sources=[dict(source, **fields)])).project(card, row)

    assert project(test_case_execution_id='2')['baseline_trace_missing']
    assert project(report_operations=[('case','1','another')])['baseline_trace_missing']
    assert project(report_operations=[('case','1','op')]) == card  # Known capture without URL.
    assert project() == card  # Same execution, unknown operation coverage.
    assert project(test_case_execution_id=None) == card


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_reverse_trace_absence_and_aligned_control(platform):
    row=dict(source_id='b',side='baseline',scope=dict(test_case_name='case',test_case_execution_id='1',operation_name='op'))
    card=dict(comparison_direction='baseline_to_target',baseline_match=dict(matched=False))
    source=dict(source_id='t',side='target',platform=platform,path='/target.ftrace',
                test_case_name='case',test_case_execution_id='1')
    links=BaselineTraceLinks(dict(sources=[source]))
    assert links.project(card,row)==card
    other=BaselineTraceLinks(dict(sources=[dict(source,test_case_execution_id='2')]))
    assert other.project(card,row)['baseline_trace_missing']
    card['baseline_match']['codrax_context']=dict(basis='same_execution_operation',operation_key='key',
        execution_id='1',target=dict(source_id='b'),baseline=dict(source_id='t'))
    trace,=links.project(card,row)['baseline_traces']
    assert trace['source_id']=='t'
