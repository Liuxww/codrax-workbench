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


def _trace(path, frames):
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
        event(start, 'print: B|100|Choreographer#doFrame %d' % identity)
        for index, marker in enumerate(markers):
            left = start + .0001 * (index + 1)
            right = min(end - .00001, left + .00005)
            event(left, 'print: B|100|' + marker)
            event(right, 'print: E')
            functions.append(dict(id=len(functions), parent_id=root_id, name=marker,
                                  start_ns=round(left * 1e9), end_ns=round(right * 1e9)))
        event(end, 'print: E')
    event(max(t for t, _ in events) + .01,
          'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf-8')
    return dict(functions={'100': functions}, thread_names={'100': 'com.example.app'},
                thread_process_ids={'100': 100})


def _oracle(target_raw, baseline_raw, target_frames, tmp_path, monkeypatch, *, events=None):
    from perfsage.vnext.legacy_frame_matching import plan
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'oracle-history.sqlite'))
    observation = []
    for identity, start, duration, _ in target_frames:
        if duration <= .033333334:
            continue
        observation.append(dict(observation_id='target-%d' % identity, source_id='target', side='target',
            metric_kind='jank', thread_id=100, start_ns=round(start * 1e9),
            end_ns=round((start + duration) * 1e9),
            scope=dict(application='com.example.app', do_frame_vsync_id=identity)))
    sources = {side: dict(source_id=side, path=str(tmp_path / (side + '.ftrace')), side=side)
               for side in ('target', 'baseline')}
    return plan(observation, dict(target=target_raw, baseline=baseline_raw), sources,
                dict(frame_source_pairs=[dict(target_source_id='target', baseline_source_id='baseline',
                     basis='explicit_target_baseline_sources', scope='frame_only')]),
                events_by_source=events)


def _native(tmp_path, target, baseline, *, config_overrides=None, raw=False, **metadata):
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
    outcome = native_unit.execute(request)
    return outcome if raw else trace_result(outcome['analysis'], manifest)


def test_normal_baseline_is_measured_as_frame_reference(tmp_path, monkeypatch):
    target = [(41, 1., .08, ('BusinessPaint',))]
    baseline = [(901, 1., .01, ('BusinessPaint',))]
    tr = _trace(tmp_path / 'target.ftrace', target)
    br = _trace(tmp_path / 'baseline.ftrace', baseline)
    expected = _oracle(tr, br, target, tmp_path, monkeypatch)
    assert expected['counts']['baseline_normal'] == 1
    analysis = _native(tmp_path, tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace')
    actual = analysis['comparison_contract']['frame_matching']
    assert actual['counts'] == expected['counts']
    assert actual['all_target_janks_attempted'] is True
    # Compare explanations as well as admission: a successful model/native
    # call, or an equal number of matches, is not output parity.
    fields = ('status', 'score', 'quality', 'reasons', 'reason_summary',
              'pair_difference', 'match_basis', 'equivalent_baseline_frame_keys')
    assert {name: actual['rows'][0].get(name) for name in fields} == {
        name: expected['rows'][0].get(name) for name in fields}
    controls = [f for f in analysis['findings'] if f.get('metric_kind') == 'jank_reference']
    assert len(controls) == 1 and controls[0]['side'] == 'baseline'
    assert controls[0]['count'] == 0 and not controls[0].get('is_anomalous', False)
    assert controls[0]['query_profile'] == 'all'
    assert controls[0]['operation_alignment']['status'] == 'unmatched'


def test_no_identity_evidence_remains_unmatched(tmp_path, monkeypatch):
    # A common frame boundary is a locator; no business work is shared.
    target = [(41, 1., .08, ('TargetOnly',))]
    baseline = [(901, 1., .01, ('UnrelatedWork',))]
    tr = _trace(tmp_path / 'target.ftrace', target)
    br = _trace(tmp_path / 'baseline.ftrace', baseline)
    expected = _oracle(tr, br, target, tmp_path, monkeypatch)
    assert expected['counts']['unmatched'] == 1
    actual = _native(tmp_path, tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace')['comparison_contract']['frame_matching']
    assert actual['counts'] == expected['counts']
    assert all(row['status'] == 'unmatched' for row in actual['rows'])


def test_inserted_frame_is_not_paired_by_ordinal(tmp_path, monkeypatch):
    target = [(41, 1., .005, ('Intro',)), (42, 1.02, .004, ('InsertedOnly',)),
              (43, 1.04, .08, ('BusinessPaint',)), (44, 1.14, .005, ('Finish',))]
    baseline = [(901, 1., .005, ('Intro',)), (902, 1.04, .01, ('BusinessPaint',)),
                (903, 1.14, .005, ('Finish',))]
    tr = _trace(tmp_path / 'target.ftrace', target)
    br = _trace(tmp_path / 'baseline.ftrace', baseline)
    expected = _oracle(tr, br, target, tmp_path, monkeypatch)
    assert expected['counts']['baseline_normal'] == 1
    actual = _native(tmp_path, tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace')['comparison_contract']['frame_matching']
    assert actual['counts'] == expected['counts']
    reference = actual['baseline_references'][0]
    assert reference['start_ns'] == 1_040_000_000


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


@pytest.mark.parametrize('mixed_business_scope', [False, True])
def test_explicit_source_fallback_uses_global_business_scope_gate(tmp_path,monkeypatch,mixed_business_scope):
    from perfsage.vnext.frame_comparison_scope import explicit_source_pairs
    from perfsage.vnext.legacy_frame_matching import plan
    target,baseline=tmp_path/'target.ftrace',tmp_path/'baseline.ftrace'
    target_raw=_trace(target,[(41,1.,.08,('BusinessPaint',))])
    baseline_raw=_trace(baseline,[(901,1.,.01,('BusinessPaint',))])
    metrics=[]
    for side,end in [('target',1_080_000),('baseline',1_010_000)]:
        metrics.append(dict(source_id='external',snapshot_id='global-business-gate',side=side,
            record_id=side,metric_id='metric-'+side,metric_kind='jank',
            metric_definition_id='provider-jank',definition_revision='1',count=1,
            sample_id='independent-'+side,quality_status='observed',
            scope=dict(application='com.example.app'),locations=[dict(trace_id=side,
                thread_id=100,unit='us',start=1_000_000,end=end)]))
    if mixed_business_scope:
        scoped=dict(metrics[0],record_id='scoped-target',metric_id='metric-scoped-target',
            sample_id='independent-scoped-target',scope=dict(application='com.example.app',
                test_case_name='business-case'))
        metrics.insert(0,scoped)
    sources=[dict(source_id=side,side=side) for side in ('target','baseline')]
    expected_pairs=explicit_source_pairs(sources,[row['scope'] for row in metrics])
    assert bool(expected_pairs) is (not mixed_business_scope)
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'fallback-oracle.sqlite'))
    observations=[dict(observation_id=row['metric_id'],metric_id=row['metric_id'],
        metric_kind='jank',source_id=row['side'],side=row['side'],thread_id=100,
        count=row['count'],scope=row['scope'],start_ns=1_000_000_000,
        end_ns=int(row['locations'][0]['end']*1000)) for row in metrics]
    expected=plan(observations,dict(target=target_raw,baseline=baseline_raw),
        {side:dict(source_id=side,side=side,path=str(path)) for side,path in
            [('target',target),('baseline',baseline)]},dict(frame_source_pairs=expected_pairs))
    result=_native(tmp_path,target,baseline,metrics=metrics,
        config_overrides={'jank_detection':{'mode':'external'}})
    matching=result['comparison_contract']['frame_matching']
    assert matching['counts']==expected['counts']
    if mixed_business_scope:
        assert matching['counts']['unmatched']==2
        assert matching['counts']['baseline_jank']==matching['counts']['baseline_normal']==0
        assert matching['baseline_references']==[]
    else:
        assert matching['counts']['baseline_jank']==1
        assert matching['counts']['unmatched']==0


@pytest.mark.parametrize('history_count,expected_status', [
    (31, 'baseline_normal'), (32, 'unmatched'), (64, 'unmatched')])
def test_existing_marker_history_matches_oracle_threshold(
        tmp_path, monkeypatch, history_count, expected_status):
    from perfsage.frame_marker_statistics import FrameMarkerStatistics
    target = [(41, 1., .08, ('BusinessPaint',))]
    baseline = [(901, 1., .01, ('BusinessPaint',))]
    target_path, baseline_path = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    tr, br = _trace(target_path, target), _trace(baseline_path, baseline)
    # Persist existing counts through the same storage contract as the oracle;
    # native code receives only the frozen snapshot, never a database service.
    history = {'com.example.app': {'main': {'': history_count, 'BusinessPaint': history_count}}}
    with FrameMarkerStatistics(tmp_path / 'oracle-history.sqlite').connect() as db:
        db.executemany('INSERT INTO counts VALUES (?,?,?,?)', [
            ('com.example.app', 'main', '', history_count),
            ('com.example.app', 'main', 'BusinessPaint', history_count)])
    expected = _oracle(tr, br, target, tmp_path, monkeypatch)
    assert expected['rows'][0]['status'] == expected_status
    actual = _native(tmp_path, target_path, baseline_path, frame_marker_history=history,
                     frame_marker_batches=[])['comparison_contract']['frame_matching']
    assert actual['counts'] == expected['counts']
    assert actual['rows'][0]['status'] == expected_status
    if expected_status == 'unmatched':
        assert not actual['baseline_references']


@pytest.mark.parametrize('same_page', [True, False])
def test_semantic_resume_anchor_can_locate_changed_work_but_not_another_page(
        tmp_path, monkeypatch, same_page):
    target = [(41, 1., .08, ('NewTargetWork',))]
    baseline = [(901, 1., .01, ('OldBaselineWork',))]
    target_path, baseline_path = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    tr, br = _trace(target_path, target), _trace(baseline_path, baseline)
    events = {side: [dict(event_type='resume', event_start_time_us=990000,
        thread_name='com.example.app', thread_id=100,
        semantic_identity='ReaderPage' if same_page or side == 'target' else 'SettingsPage')]
        for side in ('target', 'baseline')}
    expected = _oracle(tr, br, target, tmp_path, monkeypatch, events=events)
    assert expected['rows'][0]['status'] == ('baseline_normal' if same_page else 'unmatched')
    actual = _native(tmp_path, target_path, baseline_path,
        events_by_source=events)['comparison_contract']['frame_matching']
    assert actual['counts'] == expected['counts']
    assert actual['rows'][0]['status'] == expected['rows'][0]['status']
    if same_page:
        for field in ('match_basis', 'score', 'quality', 'reasons', 'reason_summary'):
            assert actual['rows'][0][field] == expected['rows'][0][field]
        assert actual['rows'][0]['match_basis'] == 'position'


@pytest.mark.parametrize('limit,expected_queries', [(0, 0), (1, 1), (2, 2)])
def test_candidate_budget_never_queries_unadmitted_normal_references(
        tmp_path, limit, expected_queries):
    target = [(41, 1., .08, ('FirstWork',)), (42, 1.3, .08, ('SecondWork',))]
    baseline = [(901, 1., .01, ('FirstWork',)), (902, 1.3, .01, ('SecondWork',))]
    target_path, baseline_path = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    _trace(target_path, target)
    _trace(baseline_path, baseline)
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
    if limit==2:
        assert len(requests)==3
        assert sorted(profiles.values())==[['all'],['shallow','all']]
    else:
        assert len(requests)==expected_queries


def test_no_target_jank_keeps_complete_empty_contract_without_profile_or_reference_queries(
        tmp_path, monkeypatch):
    target = [(41, 1., .005, ('TargetNormalWork',)),
              (42, 1.03, .006, ('MoreNormalWork',))]
    baseline = [(901, 1., .005, ('BaselineNormalWork',)),
                (902, 1.03, .006, ('OtherNormalWork',))]
    target_path, baseline_path = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    tr, br = _trace(target_path, target), _trace(baseline_path, baseline)
    expected = _oracle(tr, br, target, tmp_path, monkeypatch)
    outcome = _native(tmp_path, target_path, baseline_path, raw=True)
    actual = outcome['analysis']['comparison_contract']['frame_matching']
    assert actual['counts'] == expected['counts'] == {
        'baseline_jank': 0, 'baseline_normal': 0, 'unmatched': 0}
    assert actual['rows'] == expected['rows'] == []
    assert actual['baseline_references'] == expected['baseline_references'] == []
    assert actual['target_jank_frames'] == 0
    assert actual['all_target_janks_attempted'] is True
    assert actual['aligned_groups'] == 0
    assert actual['schema'] == 'perfsage-vnext-frame-matching/1'
    assert actual['algorithm'] == 'exact_operation_frame_correspondence/3'
    assert actual['marker_profiles'] == []
    assert actual['limitations'] == ['candidate_population_is_exact_operation_or_explicit_source_pair']
    assert outcome['diagnostics']['additional_scope_request_counts'].get(
        'baseline_frame_reference', 0) == 0
    assert not [f for f in outcome['analysis']['findings']
                if f.get('metric_kind') == 'jank_reference']
