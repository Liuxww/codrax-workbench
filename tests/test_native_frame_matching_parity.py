"""Production native correspondence checked against the retained Python oracle.

Synthetic fixtures deliberately include a normal baseline. A Trace with no
jank cannot establish correspondence parity by succeeding with an empty list.
"""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import trace_result
from test_native_parallel_1_sources_scopes import _config, _source


def _trace(path, frames, *, marker_duration=.00005, render=False, first_on_vsync=False):
    events = []
    def event(t, body):
        events.append((t, 'com.example.app-100 (100) [000] .... %.9f: %s\n' % (t, body)))
    event(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    functions = []
    for identity, start, duration, markers in frames:
        end = start + duration
        root_id = len(functions)
        functions.append(dict(id=root_id, parent_id=None, name='Choreographer#doFrame %d' % identity,
                              start_ns=round(start * 1e9), end_ns=round(end * 1e9)))
        if first_on_vsync and root_id == 0:
            event(start-.002, 'print: B|100|Choreographer#onVsync %d' % identity)
            event(start-.001, 'print: E')
        event(start, 'print: B|100|Choreographer#doFrame %d' % identity)
        for index, marker in enumerate(markers):
            left = start + .0001 * (index + 1)
            right = min(end - .00001, left + marker_duration)
            event(left, 'print: B|100|' + marker)
            event(right, 'print: E')
            functions.append(dict(id=len(functions), parent_id=root_id, name=marker,
                                  start_ns=round(left * 1e9), end_ns=round(right * 1e9)))
        event(end, 'print: E')
        if render:
            for at, payload in ((end-.000005, f'B|100|DrawFrames {identity}'), (end, 'E')):
                events.append((at, f'RenderThread-200 (100) [001] .... {at:.9f}: print: {payload}\n'))
    event(max(t for t, _ in events) + .01,
          'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf-8')
    return dict(functions={'100': functions}, thread_names={'100': 'com.example.app'},
                thread_process_ids={'100': 100})




def _native(tmp_path, target, baseline, *, config_overrides=None, raw=False, frame_cards=False, **metadata):
    sources = [_source('target', target), _source('baseline', baseline, side='baseline')]
    for source in sources:
        source['sha256'] = hashlib.sha256(
            (target if source['side'] == 'target' else baseline).read_bytes()).hexdigest()
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config.update(config_overrides or {})
    supplied_metrics = metadata.pop('metrics', [])
    comparison_context = metadata.pop('comparison_context', {})
    manifest = dict(run_id='frame-matching-parity', config=config, sources=sources,
                    metrics=supplied_metrics, local_scopes=[], comparison_context=comparison_context, **metadata)
    request = _request(manifest, 'frame-matching-parity', 'frame-matching-parity',
                       native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(
        tmp_path / 'facts' / source['source_id'])) for source in sources]
    if frame_cards:
        request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    outcome = native_unit.execute(request)
    if frame_cards:
        from perfsage.vnext.frame_card_records import prepare
        return prepare(outcome, manifest)
    return outcome if raw else trace_result(outcome['analysis'], manifest)








@pytest.mark.parametrize('declared', [False, True])
def test_metric_pairing_survives_unlocated_drawing_frame(tmp_path, declared):
    target, baseline = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    _trace(target, [(41, 1., .08, ('BusinessPaint',))])
    _trace(baseline, [(901, 1., .01, ('BusinessPaint',))])
    metrics = []
    for side, count, end in [('target', 2, 910_095), ('baseline', 1, 910_080)]:
        metrics.append(dict(source_id='external', snapshot_id='metric-fixture', side=side,
            record_id=side + '-metric', metric_id='metric-' + side, metric_kind='jank',
            metric_definition_id='internal-jank', definition_revision='r1', count=count,
            sample_id='sample-1', quality_status='observed',
            scope=dict(application='com.example.app', test_case='case', operation='tap'),
            locations=[dict(trace_id=side, thread_id=100, unit='us', start=910_001, end=end)]))
    context = dict(method='paired', matched_pairs=[dict(target_sample_id='sample-1',
        baseline_sample_id='sample-1')]) if declared else {}
    # A supplied metric localizes a measured scope before the first drawing frame.
    # Equality of sample IDs pairs measurements without proving frame identity.
    analysis = _native(tmp_path, target, baseline, metrics=metrics,
        comparison_context=context, config_overrides={'jank_detection': {'mode': 'external'}})
    finding = next(row for row in analysis['findings'] if row['metric_id'] == 'metric-target')
    comparison = finding['comparison']
    assert comparison['status'] == 'paired'
    assert comparison['metric_delta'] == 1
    assert comparison['frame_match']['status'] == 'unmatched'
    assert comparison['frame_match']['reason'] == 'target_frame_not_located'
    assert comparison['paired_frames'] is False
    assert comparison['causal_claim'] is False
    assert not analysis['comparison_contract']['frame_matching']['baseline_references']








@pytest.mark.parametrize('limit,expected_queries', [(0, 0), (1, 1), (2, 2)])
def test_candidate_budget_never_queries_unadmitted_normal_references(
        tmp_path, limit, expected_queries):
    target = [(41, 1., .08, ('FirstWork',)), (42, 1.3, .08, ('SecondWork',))]
    baseline = [(901, 1., .01, ('FirstWork',)), (902, 1.3, .01, ('SecondWork',))]
    target_path, baseline_path = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    _trace(target_path, target)
    _trace(baseline_path, baseline, first_on_vsync=True)
    outcome = _native(tmp_path, target_path, baseline_path, raw=True,
                      config_overrides={'max_comparison_candidates': limit})
    matching = outcome['analysis']['comparison_contract']['frame_matching']
    # The independent correspondence inventory can describe both candidates;
    # only admitted comparisons may materialize evidence or publish controls.
    assert matching['target_jank_frames'] == 2
    assert matching['counts']['baseline_normal'] == 2
    measured = outcome['diagnostics']['additional_scope_request_counts']
    controls = [f for f in outcome['analysis']['findings']
                if f.get('metric_kind') == 'jank_reference']
    assert len(controls) == expected_queries
    assert all(f['side'] == 'baseline' and f['count'] == 0 for f in controls)
    reference_ids={row['observation_id'] for row in matching['baseline_references']}
    requests=[row for row in outcome['receipt']['payload']['query_request_ledger']
              if row['observation_id'] in reference_ids]
    profiles={}
    for request in requests:
        profiles.setdefault(request['observation_id'],[]).append(request['profile'])
        assert request['status']=='measured'
    # The candidate budget counts unique admitted references. A later explicit
    # deep request is a real second extraction stage for the same candidate;
    # reporting only unique IDs as query count would hide that work.
    assert len(profiles)==expected_queries<=limit
    assert set(profiles)=={row['observation_id'] for row in controls}
    authorized={identity for finding in outcome['analysis']['findings']
                if finding.get('side')=='target' and finding.get('metric_kind')=='jank'
                for identity in (finding.get('comparison') or {}).get('baseline_observation_ids',[])}
    assert set(profiles)<=authorized
    assert measured.get('baseline_frame_reference',0)==len(requests)
    # Both eligible baseline windows support a direct full measurement.
    assert len(requests)==expected_queries
    assert list(profiles.values())==[['all'] for _ in range(expected_queries)]


