from perfsage.vnext.legacy_frame_matching import plan


def _raw(prefix):
    return {'functions': {'10': [
        {'id': 1, 'parent_id': None, 'name': 'Choreographer#doFrame 101',
         'start_ns': 1_000_000, 'end_ns': 2_000_000},
        {'id': 2, 'parent_id': None, 'name': 'Choreographer#doFrame 102',
         'start_ns': 3_000_000, 'end_ns': 4_000_000},
    ]}, 'thread_names': {'10': prefix}}


def _observation(identity, side, metric, source, left, right):
    return {'observation_id': identity, 'side': side, 'metric_id': metric,
        'metric_kind': 'jank', 'metric_definition_id': 'jank', 'sample_id': identity,
        'source_id': source, 'thread_id': 10, 'start_ns': left, 'end_ns': right,
        'scope': {'application': 'reader', 'test_case': 'browse', 'execution_id': '1',
                  'operation_ordinal': 1}, 'count': 1, 'result': {'states_ns': {}, 'functions': []}}


def test_vnext_adapter_calls_established_matcher_and_keeps_three_state_contract(monkeypatch):
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    # The baseline jank is the second frame.  Matching the first baseline frame
    # must therefore be reported as baseline_normal.
    baseline = _observation('baseline-jank', 'baseline', 'bm', 'baseline-source', 3_000_000, 4_000_000)
    called = {'count': 0}

    def existing(self, target_frames, baseline_frames, target_events=(), baseline_events=()):
        called['count'] += 1
        assert len(target_frames) == len(baseline_frames) == 2
        return [{'operation_key': ['reader', 'browse', '1', '1'], 'alignment': {
            'matches': [{'target_frame_key': 'target-source::Choreographer#doFrame 101',
                         'baseline_frame_key': 'baseline-source::Choreographer#doFrame 101',
                         'score': 3.0, 'quality': 'high', 'reasons': ['旧匹配器']}]}}]

    monkeypatch.setattr('perfsage.vnext.legacy_frame_matching.InteractionFrameMatcher.align_operations', existing)
    contract = {'method': 'paired', 'matched_pairs': [
        {'target_metric_id': 'tm', 'baseline_metric_id': 'bm'}]}
    sources = {
        'target-source': {'source_id': 'target-source', 'path': 'target.trace'},
        'baseline-source': {'source_id': 'baseline-source', 'path': 'baseline.trace'},
    }
    result = plan([target, baseline], {'target-source': _raw('reader'),
        'baseline-source': _raw('reader')}, sources, contract)
    assert called['count'] == 1
    assert result['algorithm'] == 'frame_level_matching/1'
    assert result['counts'] == {'baseline_jank': 0, 'baseline_normal': 1, 'unmatched': 0}
    assert result['rows'][0]['reasons'] == ['旧匹配器']
    assert len(result['baseline_references']) == 1
    assert result['baseline_references'][0]['count'] == 0


def test_vnext_adapter_does_not_invent_an_execution_pair():
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    result = plan([target], {'target-source': _raw('reader')},
                  {'target-source': {'source_id': 'target-source', 'path': 'target.trace'}},
                  {'method': 'raw_counts_only', 'matched_pairs': []})
    assert result['counts'] == {'baseline_jank': 0, 'baseline_normal': 0, 'unmatched': 1}
    assert result['rows'][0]['reason'] == 'trusted_execution_pair_unavailable'


def test_trace_marker_names_are_not_used_as_click_events():
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    baseline = _observation('baseline-jank', 'baseline', 'bm', 'baseline-source', 3_000_000, 4_000_000)
    target_raw=_raw('reader');baseline_raw=_raw('reader')
    target_raw['functions']['10'].append({'id': 3, 'parent_id': None,
        'name': 'InputDispatcher click ACTION_UP', 'start_ns': 500_000, 'end_ns': 510_000})
    baseline_raw['functions']['10'].append({'id': 3, 'parent_id': None,
        'name': 'InputDispatcher click ACTION_UP', 'start_ns': 400_000, 'end_ns': 410_000})
    contract={'method':'paired','matched_pairs':[{'target_metric_id':'tm','baseline_metric_id':'bm'}]}
    sources={'target-source':{'source_id':'target-source','path':'target.trace'},
             'baseline-source':{'source_id':'baseline-source','path':'baseline.trace'}}
    result=plan([target,baseline],{'target-source':target_raw,'baseline-source':baseline_raw},sources,contract)
    assert result['counts']['baseline_normal']==1
    assert not any('同类型同序号交互' in reason for reason in result['rows'][0]['reasons'])


def test_provider_click_events_are_forwarded_to_frame_matcher():
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    baseline = _observation('baseline-jank', 'baseline', 'bm', 'baseline-source', 3_000_000, 4_000_000)
    contract={'method':'paired','matched_pairs':[{'target_metric_id':'tm','baseline_metric_id':'bm'}]}
    sources={'target-source':{'source_id':'target-source','path':'target.trace'},
             'baseline-source':{'source_id':'baseline-source','path':'baseline.trace'}}
    events={
        'target-source':[{'event_type':'click','event_start_time_us':500,
                          'thread_name':'reader','thread_id':10}],
        'baseline-source':[{'event_type':'click','event_start_time_us':400,
                            'thread_name':'reader','thread_id':10}],
    }
    result=plan([target,baseline],{'target-source':_raw('reader'),
        'baseline-source':_raw('reader')},sources,contract,events_by_source=events)
    assert result['counts']['baseline_normal']==1
    assert any('同类型同序号交互' in reason for reason in result['rows'][0]['reasons'])


def test_formal_provider_event_catalog_is_selected_by_business_scope():
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    baseline = _observation('baseline-jank', 'baseline', 'bm', 'baseline-source', 3_000_000, 4_000_000)
    contract={'method':'paired','matched_pairs':[{'target_metric_id':'tm','baseline_metric_id':'bm'}]}
    sources={'target-source':{'source_id':'target-source','path':'target.trace'},
             'baseline-source':{'source_id':'baseline-source','path':'baseline.trace'}}
    events=[
        {'side':'target','test_case_name':'browse','test_case_execution_id':'1',
         'operation_index':1,'event_type':'click','event_start_time_us':500,
         'thread_name':'reader','thread_id':10},
        {'side':'baseline','test_case_name':'browse','test_case_execution_id':'1',
         'operation_index':1,'event_type':'click','event_start_time_us':400,
         'thread_name':'reader','thread_id':10},
        {'side':'target','test_case_name':'other','test_case_execution_id':'1',
         'operation_index':1,'event_type':'swipe','event_start_time_us':450,
         'thread_name':'reader','thread_id':10},
    ]
    result=plan([target,baseline],{'target-source':_raw('reader'),
        'baseline-source':_raw('reader')},sources,contract,provider_events=events)
    assert result['counts']['baseline_normal']==1
    assert any('同类型同序号交互' in reason for reason in result['rows'][0]['reasons'])
    assert 'interaction_and_lifecycle_events_require_provider_data' not in result['limitations']


def test_provider_lifecycle_events_anchor_frames_without_trace_name_guessing():
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    baseline = _observation('baseline-jank', 'baseline', 'bm', 'baseline-source', 3_000_000, 4_000_000)
    contract={'method':'paired','matched_pairs':[{'target_metric_id':'tm','baseline_metric_id':'bm'}]}
    sources={'target-source':{'source_id':'target-source','path':'target.trace'},
             'baseline-source':{'source_id':'baseline-source','path':'baseline.trace'}}
    events={
        'target-source':[{'event_type':'resume','event_start_time_us':500,
                          'thread_name':'reader','thread_id':10}],
        'baseline-source':[{'event_type':'resume','event_start_time_us':400,
                            'thread_name':'reader','thread_id':10}],
    }
    result=plan([target,baseline],{'target-source':_raw('reader'),
        'baseline-source':_raw('reader')},sources,contract,events_by_source=events)
    assert result['counts']['baseline_normal']==1
    assert any('生命周期阶段及顺序一致' in reason for reason in result['rows'][0]['reasons'])


def test_frame_stack_profile_is_derived_from_trace_leaf_functions(monkeypatch):
    target = _observation('target-jank', 'target', 'tm', 'target-source', 1_000_000, 2_000_000)
    baseline = _observation('baseline-jank', 'baseline', 'bm', 'baseline-source', 3_000_000, 4_000_000)
    target_raw = _raw('reader')
    baseline_raw = _raw('reader')
    for raw in (target_raw, baseline_raw):
        raw['functions']['10'].extend([
            {'id': 11, 'parent_id': 1, 'name': 'performTraversals',
             'start_ns': 1_100_000, 'end_ns': 1_900_000},
            {'id': 12, 'parent_id': 11, 'name': 'measure item 1234',
             'start_ns': 1_200_000, 'end_ns': 1_800_000},
        ])
    observed = {}

    def capture(self, target_frames, baseline_frames, target_events=(), baseline_events=()):
        observed['target'] = target_frames[0]['_alignment_stack_profile']
        observed['baseline'] = baseline_frames[0]['_alignment_stack_profile']
        return []

    monkeypatch.setattr(
        'perfsage.vnext.legacy_frame_matching.InteractionFrameMatcher.align_operations', capture)
    contract={'method':'paired','matched_pairs':[{'target_metric_id':'tm','baseline_metric_id':'bm'}]}
    sources={'target-source':{'source_id':'target-source','path':'target.trace'},
             'baseline-source':{'source_id':'baseline-source','path':'baseline.trace'}}
    plan([target,baseline],{'target-source':target_raw,'baseline-source':baseline_raw},sources,contract)
    assert observed['target'] == observed['baseline']
    assert observed['target'] == (('measure item <number>', 1),)
