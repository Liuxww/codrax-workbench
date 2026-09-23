from perfsage.operation_timeline import timeline, trace_links
from test_operation_timeline import frame


def test_links_are_deduplicated_and_isolated_by_trial_and_side():
    target = [dict(frame(100, 120, True), trace_id='one', trace_url='https://viewer/one?a=1&b=2'),
              dict(frame(200), trace_id='one'),
              dict(frame(300), trace_id='two', trace_url='https://viewer/two'),
              dict(frame(100, trial='2'), trace_id='other', trace_url='https://viewer/other')]
    baseline = [dict(frame(100), trace_id='one', trace_url='https://baseline/one')]
    html = timeline(dict(target=target, baseline=baseline))
    first, second = html.split('<section class="timeline-trial trial-block">')[1:]
    assert first.count('href="https://viewer/one?a=1&amp;b=2"') == 1
    assert 'href="https://viewer/two"' in first and 'href="https://baseline/one"' in first
    assert 'https://viewer/other' not in first and 'https://viewer/other' in second
    assert 'https://baseline/one' not in second
    assert 'target="_blank" rel="noopener noreferrer"' in first


def test_missing_and_unsafe_links_remain_non_clickable_and_names_are_escaped():
    html = trace_links({'target': [dict(trace_id='<bad>', trace_url='javascript:alert(1)'),
                                   dict(trace_id='missing'), dict(trace_id='file', trace_url='file:///private')]})
    assert '<a ' not in html and 'javascript:' not in html and 'file:///' not in html
    assert '&lt;bad&gt;' in html and html.count('未提供链接') == 3
    html = trace_links({'target': [dict(trace_id='one'), dict(trace_id='one', trace_url='https://viewer/one')]})
    assert html.count('<a ') == 1 and '未提供链接' not in html


def test_saved_report_reuses_jank_only_links_on_the_matching_trace(tmp_path):
    import json
    from examples.full_analysis_provider import FullAnalysisProvider
    from perfsage.scoped_preview import generate_scope_previews
    provider = FullAnalysisProvider()
    raw = {side: {key: df.to_dict('records') for key, df in tables.items()}
           for side, tables in provider.tables.items()}
    for side, tables in raw.items():
        for row in tables['frames']:
            row.pop('trace_url', None)
        for row in tables['jank']:
            row['trace_url'] = 'https://viewer/'+side+'/'+str(row['trace_id'])
    generate_scope_previews(tmp_path, raw_tables=raw, analysis_results=[])
    page = json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']['operation']
    assert 'href="https://viewer/target/' in page
    assert 'href="https://viewer/baseline/' in page
