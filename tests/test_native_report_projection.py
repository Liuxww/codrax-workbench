"""Differential checks against retained independent Python compatibility paths."""
from copy import deepcopy
from collections import Counter
import hashlib
import json
import random

import pytest

from perfsage.analysis import report_kernel
from perfsage.analysis.explanations import append_explanations as oracle_append
from perfsage.analysis.conclusion_merge import (identify_conclusions as oracle_identify,
                                              merge_conclusions as oracle_merge)
from perfsage.frame_marker_statistics import FrameMarkerStatistics, population


def cause(identity='gc_pause', **fields):
    return dict(root_cause_id=identity, root_cause=identity, source='deterministic_explanation',
                trace_markers=[dict(thread_id=7, name='WaitForGcToComplete',
                                    start_ns=0, end_ns=4_000_000)], **fields)


CONTEXT = dict(thread_id=7, result=dict(android_frame_scope=dict(main_thread_id=7, render_thread_id=8),
                                     causal_dependency_functions=[dict(thread_id=9)]))


@pytest.mark.parametrize('preserve', [False, True])
@pytest.mark.parametrize('context', [None, {}, CONTEXT])
def test_append_matches_retained_oracle_for_mixed_saved_conclusions(preserve, context):
    rng = random.Random(2601114)
    for _ in range(24):
        rows = [cause(rng.choice(['gc_pause', 'runtime_pause', 'function_load', 'unknown',
                                 'scheduler_state_sleep', 'json_parse']),
                      impact_duration_ms=rng.choice([None, 0, .2, 1, 4, 12]),
                      status=rng.choice(['supported', 'insufficient', 'candidate']),
                      rank=i+1, evidence='证据%d' % i,
                      state_hypothesis=dict(mechanism='gc_pause') if i % 3 == 0 else {})
                for i in range(rng.randrange(1, 8))]
        boundary = rng.randrange(len(rows)+1)
        before = deepcopy(rows)
        expected = oracle_append(rows[:boundary], rows[boundary:], preserve_primary=preserve, context=context)
        assert report_kernel.append_explanations(rows[:boundary], rows[boundary:],
                                                 preserve_primary=preserve, context=context) == expected
        assert rows == before


@pytest.mark.parametrize('normalize', [False, True])
@pytest.mark.parametrize('context', [None, {}, CONTEXT, dict(unrelated=True)])
def test_native_identity_and_merge_keep_saved_contract(normalize, context):
    rows = [cause('paired_sleep', state_hypothesis=dict(mechanism='gc_pause'), thread_id=8),
            cause('runtime_pause', thread_id=9, analysis_context='pre_frame'),
            cause('sleep_dependency', state_hypothesis=dict(mechanism='sleep_dependency',
                  sleep_detail=dict(blocker_thread_id=9, root_cause=dict(mechanism='gc_pause'))))]
    assert report_kernel.identify_conclusions(rows, context, normalize=normalize) == oracle_identify(rows, context, normalize=normalize)
    assert report_kernel.merge_conclusions(rows, context) == oracle_merge(rows, context)


def test_missing_root_identity_and_invalid_scope_keep_input_contract():
    rows = [dict(root_cause='legacy', evidence='saved')]
    assert report_kernel.identify_conclusions(rows) == oracle_identify(rows)
    with pytest.raises(ValueError, match='root_cause_scope'):
        report_kernel.identify_conclusions([dict(rows[0], root_cause_scope='invalid')])


@pytest.mark.parametrize('preserve', [False, True])
def test_saved_lock_groups_do_not_remeasure_or_change_parent_impact(preserve):
    rows = [cause('android_monitor_wait', impact_duration_ms=8, trace_markers_override=True)]
    rows[0].pop('trace_markers_override')
    rows[0]['trace_markers'] = [dict(thread_id=7, name=name, start_ns=i*4_000_000, end_ns=(i+1)*4_000_000)
        for i, name in enumerate(['monitor contention with owner A (8) at a.A.run(A.java:1)',
                                  'monitor contention with owner B (9) at b.B.run(B.java:2)'])]
    assert report_kernel.append_explanations(rows, [], preserve_primary=preserve, context=CONTEXT) == oracle_append(rows, [], preserve_primary=preserve, context=CONTEXT)


def oracle_statistics(frames):
    result = []
    for (app, role), grouped in population(frames).items():
        values = sorted(grouped.values())
        digest = hashlib.sha256(json.dumps([app, role, values], ensure_ascii=False).encode()).hexdigest()
        counts = Counter(name for names in values for name in names)
        counts[''] = len(values)
        result.append((digest, app, role, counts))
    return result


def test_marker_learning_preserves_duplicate_frames_order_unicode_and_batch_identity():
    rng = random.Random(2601114)
    frames = [dict(app_name=rng.choice(['应用\n甲', 'app', '🧪']), trace_path_id='trace%d' % (i % 3),
                   thread_id=i % 2, kernel_time=i % 17,
                   _behavior_profile={name: dict(count=100) for name in rng.sample(['绘制', 'a', 'b', '', '\t'], rng.randrange(5))},
                   _render_behavior_profile={'DrawFrame': {}}) for i in range(120)]
    frames += [dict(frames[0], _behavior_profile={'last': {}})]
    before = deepcopy(frames)
    assert FrameMarkerStatistics.prepare(frames) == oracle_statistics(frames)
    assert frames == before
    assert FrameMarkerStatistics.prepare([]) == []


def test_marker_numeric_identity_and_json_escaping_match_existing_batches():
    frames = [dict(app_name='应用\b\f\r\t"\\🧪', trace_path_id='trace', thread_id=1,
                   kernel_time=1, _behavior_profile={'old': {}}),
              dict(app_name='应用\b\f\r\t"\\🧪', trace_path_id='trace', thread_id=True,
                   kernel_time=1.0, _behavior_profile={'引号"': {}, '斜杠\\': {}, '\x01': {}})]
    actual = FrameMarkerStatistics.prepare(frames)
    assert actual == oracle_statistics(frames)
    assert isinstance(actual[0][3], Counter)


def test_saved_report_boundary_is_safe_for_concurrent_batches():
    from concurrent.futures import ThreadPoolExecutor
    rows = [cause(impact_duration_ms=4, rank=1), cause('runtime_pause', impact_duration_ms=8)]
    expected = oracle_append(rows[:1], rows[1:], context=CONTEXT)
    with ThreadPoolExecutor(max_workers=8) as pool:
        actual = list(pool.map(lambda _: report_kernel.append_explanations(rows[:1], rows[1:], context=CONTEXT), range(64)))
    assert all(value == expected for value in actual)


def test_saved_report_requires_new_native_capability(monkeypatch):
    from perfsage.native_unit import NativeUnitUnavailable
    monkeypatch.setattr(report_kernel, 'available_library', lambda: object())
    with pytest.raises(NativeUnitUnavailable, match=r'C\+\+'):
        report_kernel.identify_conclusions([cause()])


def test_production_marker_profiles_keep_each_original_batch_boundary(tmp_path, monkeypatch):
    from perfsage.vnext.history_snapshots import prepare_marker_profiles
    frames = [dict(trace_path_id='t', thread_id=7, kernel_time=i, names=['draw', 'draw', 'work']) for i in range(12)]
    profiles = [dict(app='应用', role='main', frames=frames),
                dict(app='应用', role='main', frames=frames[:4]),
                dict(app='应用', role='render', frames=frames),
                dict(app='应用', role='render', frames=[])]
    expected = []
    for p in profiles:
        expected.extend(oracle_statistics([dict(f, app_name=p['app'], **{
            '_behavior_profile' if p['role']=='main' else '_render_behavior_profile': dict.fromkeys(f['names'])}) for f in p['frames']]))
    monkeypatch.setattr(FrameMarkerStatistics, 'prepare', lambda *a: pytest.fail('Python statistics used'))
    actual = prepare_marker_profiles(dict(comparison_contract=dict(frame_matching=dict(marker_profiles=profiles))))
    assert actual == expected
    left = FrameMarkerStatistics(tmp_path/'before.sqlite')
    right = FrameMarkerStatistics(tmp_path/'after.sqlite')
    left.observe_prepared(expected)
    right.observe_prepared(actual)
    right.observe_prepared(actual)
    assert left.snapshot_for_matching() == right.snapshot_for_matching()


def test_empty_paired_causes_skip_native_merge(monkeypatch):
    from perfsage.vnext.paired_frame_report import project_causes
    monkeypatch.setattr(report_kernel, 'merge_conclusions', lambda *a: pytest.fail('empty merge'))
    assert project_causes({}, {}) == []
    target = dict(comparison=dict(investigation=dict(causes=[cause()])))
    assert project_causes(target, {}, []) == []


def test_production_report_imports_bypass_compatibility_rules(monkeypatch):
    from perfsage.vnext import paired_frame_report, native_supplementary_projection
    import perfsage.analysis.conclusion_merge as compatibility
    monkeypatch.setattr(compatibility, 'merge_conclusions', lambda *a, **k: pytest.fail('Python merge used'))
    monkeypatch.setattr(compatibility, 'identify_conclusions', lambda *a, **k: pytest.fail('Python identity used'))
    row = cause(impact_duration_ms=4, rank=1)
    assert paired_frame_report.project_causes(dict(start_ns=0), {}, [row])
    finding = dict(hypotheses=[{}, dict(mechanism='gc_pause', supplementary=True, status='supported', impact_duration_ns=4_000_000)])
    assert native_supplementary_projection.append_native_supplementary([row], finding)
