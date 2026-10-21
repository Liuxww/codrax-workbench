"""Window membership is a native contract, not a report-time root decision."""
from copy import deepcopy
from contextlib import nullcontext
import hashlib

import pytest

from perfsage.vnext.root_category_projection import (
    project_categories, attach_window_categories, WINDOW_COUNT_BASIS)
from test_root_category_projection import saved


def packet():
    result, frames = saved()
    finding = result['findings'][0]
    finding['scope_identity'] = dict(source_id='source-A', observation=dict(window=dict(row=2)))
    row = dict(window_id='native-window-A', window_source_id='source-A',
        window=dict(row=2, application_name='app-A'), details=[finding],
        observations=[dict(source_id='source-A', observation_id='obs', scope_identity=deepcopy(finding['scope_identity']))],
        category_scope_refs=[dict(source_id='source-A', observation_id='obs',
            scope_identity_id='native-scope-key', admission='selected_long_frame')])
    directory = result['root_cause_categories']
    directory.update(observation_domain='fence_window', unclassified_window_refs=[])
    for category in directory['categories']:
        category['count_basis'] = WINDOW_COUNT_BASIS
        category['members'][0].update(window_ref=dict(window_id=row['window_id'], source_id='source-A', input_row=2),
            finding_ref=dict(field='details', index=0, scope_identity_id='native-scope-key'))
    result.update(windows=[row], findings=[])  # No ordinary-frame fallback allowed.
    frames[0]['frame_key'] = 'window-2'
    return result, {('source-A', row['window_id']): frames[0]}


def test_two_roots_reuse_original_scope_refs_and_window_card_without_mutation():
    result, frames = packet(); before = deepcopy((result, frames))
    view = project_categories(result, {}, window_frames=frames)
    assert len(view['cases']) == 2
    assert all(case['observation_unit'] == 'window' and case['member_count'] == 1 for case in view['cases'])
    samples = [view['samples'][case['sample_ids'][0]] for case in view['cases']]
    assert all(sample['frame_key'] == 'window-2' and len(sample['causes']) == 1 for sample in samples)
    assert samples[0]['causes'][0]['title'] == 'SavedFunction高负载'
    assert samples[1]['causes'][0]['title'] == 'SavedLock等待'
    assert all(sample['window_ref']['window_id'] == 'native-window-A' for sample in samples)
    assert (result, frames) == before
    assert project_categories(result, {}, window_frames=frames) == view
    assert project_categories(result, {}) is None  # Ordinary route cannot consume window refs.


@pytest.mark.parametrize('change', ['source', 'window', 'row', 'detail', 'scope', 'ambiguous', 'admission', 'cause'])
def test_window_reference_conflict_never_rebinds_by_row_name_or_time(change):
    result, frames = packet(); window = result['windows'][0]
    member = result['root_cause_categories']['categories'][0]['members'][0]
    if change == 'source': member['window_ref']['source_id'] = 'source-B'
    elif change == 'window': member['window_ref']['window_id'] = 'another-window'
    elif change == 'row': member['window_ref']['input_row'] = 3
    elif change == 'detail': member['finding_ref']['index'] = 1
    elif change == 'scope': window['observations'][0]['scope_identity'] = dict(other=True)
    elif change == 'ambiguous': result['windows'].append(deepcopy(window))
    elif change == 'admission': window['category_scope_refs'] = []
    else:
        window['category_scope_refs'][0].update(admission='supported_gap_primary',
            cause_ref=dict(field='hypotheses', index=1, id='lock', signature_key=['wrong']))
    case = project_categories(result, {}, window_frames=frames)['cases'][0]
    assert case['binding_incomplete'] and case['sample_ids'] == []
    assert case['member_count'] == 1  # Never recalculate native counts from available samples.


def test_same_row_other_source_keeps_explicit_window_identity():
    result, frames = packet(); other = deepcopy(result['windows'][0])
    other.update(window_id='native-window-B', window_source_id='source-B')
    other['details'][0]['source_id'] = 'source-B'
    result['windows'].append(other)
    case = project_categories(result, {}, window_frames=frames)['cases'][0]
    assert not case['binding_incomplete']
    assert case['sample_ids'] and case['member_count'] == 1


def test_zero_scope_keeps_explicit_saved_window_observation_without_fabricating_root():
    result, frames = packet(); row = result['windows'][0]
    row.update(details=[], observations=[], category_scope_refs=[],
        native_window_conclusion=dict(mechanism='window_presentation', status='supported',
            source='window_observation', summary='已观察到独立提交', causal_claim=False))
    directory = result['root_cause_categories']; directory['categories'] = []
    directory['unclassified_window_refs'] = [dict(window_ref=dict(window_id=row['window_id'], source_id='source-A', input_row=2),
        conclusion_ref=dict(field='native_window_conclusion'), causal_claim=False)]
    report = dict(root_cause_evidence=dict(cases=[], samples={'window-2': dict(frame_key='window-2',
        source_id='old-display-path', causes=[dict(title='旧逐窗结果')], objects=[dict(name='unrelated')])}))
    before = deepcopy(result)
    attach_window_categories(report, result, frames)
    view = report['root_cause_evidence']; case = view['cases'][0]
    assert case['native_window_outcome'] and case['causal_claim'] is False
    assert case['member_count'] == 1 and case['observation_unit'] == 'window'
    sample = view['samples'][case['sample_ids'][0]]
    assert sample['source_id'] == 'source-A' and sample['objects'] == []
    assert sample['causes'][0]['title'] == '已观察到独立提交'
    assert sample['causes'][0]['impact_duration_ns'] is None
    assert len(sample['causes']) == 1 and 'doFrame' not in str(sample)
    assert result == before
    attach_window_categories(report, result, frames)
    assert len(report['root_cause_evidence']['cases']) == 1


def test_unknown_or_missing_native_directory_keeps_old_window_report_untouched():
    result, frames = packet(); report = dict(root_cause_evidence=dict(cases=[dict(id='old')], samples={}))
    for directory in (None, dict(schema='future', observation_domain='fence_window')):
        result['root_cause_categories'] = directory
        before = deepcopy(report)
        attach_window_categories(report, result, frames)
        assert report == before


@pytest.mark.parametrize('bounds',[(1060,1160),(1060.0,1160.0)])
def test_actual_native_fence_execute_receipt_reduce_mode_and_shared_report(tmp_path,bounds):
    """Run only against the matching newly built native source; never a fallback."""
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.native_checkpoints import _save_outcome
    from perfsage.vnext.native_result_projection import mode_result
    from perfsage.vnext.window_report import build_fence_window_payload
    from test_native_parallel_1_sources_scopes import _config, _source
    from test_native_fence_window_boundaries import trace
    path = trace(tmp_path/'window.ftrace')
    source = _source('bracket', path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='bracket', kind='fence-gap', start_ms=bounds[0], end_ms=bounds[1],
               platform='guest', thread_id=100, refresh_hz=60, application_name='com.example.app')
    config = _config(); identity = native_unit.implementation_identity()
    manifest = dict(run_id='window-category-abi', config=config, sources=[source], metrics=[],
                    local_scopes=[], window_rows=[row])
    request = _request(manifest, 'window-category-unit', 'window-category-fp', identity, kind='fence-gap', rows=[row])
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path/'facts'))]
    outcome = native_unit.execute(request)
    original_scopes = deepcopy(outcome['analysis']['scope_findings'])
    reference = _save_outcome(tmp_path/'receipts', request, outcome, nullcontext, lambda:False)
    analysis = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=manifest, analysis_fingerprint='window-category-fp', implementation=identity, kind='fence-gap')))
    directory = analysis['root_cause_categories']
    assert directory['observation_domain'] == 'fence_window' and directory['original_groups_preserved']
    assert analysis['scope_findings'] == original_scopes
    window = analysis['window_calculations'][0]
    assert window['category_scope_refs'] and window['window_id'] and window['window_source_id'] == 'bracket'
    assert directory['categories'], 'The controlled long-frame fixture has real supported function work'
    assert all(category['count_basis'] == WINDOW_COUNT_BASIS and category['observation_count'] == 1
               for category in directory['categories'])
    for category in directory['categories']:
        for member in category['members']:
            detail = window['details'][member['finding_ref']['index']]
            assert detail['observation_id'] == member['observation_id']
            cause = detail[member['cause_ref']['field']][member['cause_ref']['index']]
            assert cause['id'] == member['cause_ref']['id']
    result = mode_result(analysis, manifest, 'fence-gap'); result['trace_count'] = 1
    payload = build_fence_window_payload(result)
    cases = payload['root_cause_evidence']['cases']
    assert cases and all(case['observation_unit'] == 'window' for case in cases)
    assert not any(case.get('binding_incomplete') for case in cases)
    assert all(sample.get('frame_key') == 'window-2' for key,sample in payload['root_cause_evidence']['samples'].items()
               if key.startswith('category-'))
    assert payload['root_cause_evidence']['summary']['analyzed_window_count'] == 1
