"""M01 audit: what the production frame-matching document actually carries.

Each test drives the real production chain (run admission -> jank detection ->
native unit -> persistence) through `create_run`/`analyze_run` and reads the
persisted `analysis.json`. Assertions pin today's observable result per matched
category so M02 can change them deliberately instead of guessing.

Two harness seams are environmental, not product behaviour:
* HTML report rendering is skipped because this Python environment ships
  jinja2 2.11 without `pass_eval_context`; matching runs before rendering.
* `tempfile.mkdtemp` is re-created with inherited permissions because this
  workspace's sandbox cannot write inside the mode-0700 directories Windows
  creates for it.

Independent, labelled matching samples remain the verification owner's (G02);
these fixtures only exercise the documented categories and their negatives.
"""
import json
import hashlib
import os
import tempfile
from pathlib import Path

import pytest

from test_native_frame_matching_parity import _trace

BASELINE_CAPTURE = 1000000, 1200000


@pytest.fixture(autouse=True)
def harness(tmp_path, monkeypatch):
    """Isolated marker history and the two documented environment seams."""
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'frame-marker.sqlite'))
    import perfsage.vnext.engine as engine_module
    import perfsage.vnext.run_publication as publication
    monkeypatch.setattr(publication, 'render_run', lambda run: None)
    monkeypatch.setattr(engine_module, 'render_run', lambda run: None)
    original = tempfile.mkdtemp

    def mkdtemp(suffix=None, prefix=None, dir=None):
        suffix = suffix or ''
        prefix = prefix or 'tmp'
        directory = dir or tempfile.gettempdir()
        for _ in range(200):
            candidate = os.path.join(directory, prefix + next(tempfile._get_candidate_names()) + suffix)
            try:
                os.mkdir(candidate)
            except FileExistsError:
                continue
            return candidate
        raise FileExistsError('no usable temporary directory name found')

    monkeypatch.setattr(tempfile, 'mkdtemp', mkdtemp)
    yield
    monkeypatch.setattr(tempfile, 'mkdtemp', original)


def _operation_scope(target_name='open', baseline_name='open', *, thread_application='com.demo.app'):
    def build(manifest):
        rows = []
        for row in manifest['sources']:
            name = target_name if row['side'] == 'target' else baseline_name
            rows.append(dict(side=row['side'], source_id=row['source_id'],
                             application_name=thread_application, test_case_name='case',
                             test_case_execution_id='A', operation_name=name, operation_index=1,
                             start_us=BASELINE_CAPTURE[0], end_us=BASELINE_CAPTURE[1],
                             time_domain='trace'))
        return rows
    return build


def analyze(tmp_path, target_frames, baseline_frames, *, local_scopes=None, run_id='m01'):
    """Run the production engine and return the persisted analysis document."""
    from perfsage.vnext.engine import create_run, analyze_run
    root = tmp_path / run_id
    root.mkdir(parents=True, exist_ok=True)
    target, baseline = root / 'target.ftrace', root / 'baseline.ftrace'
    _trace(target, target_frames)
    _trace(baseline, baseline_frames)
    run = create_run([target], root / 'work', run_id=run_id, baseline=[baseline],
                     jank_mode='frame_duration', backend='cpp', workers=1,
                     tool_dir=root / 'no-tools')
    if local_scopes is not None:
        path = run / 'import.json'
        manifest = json.loads(path.read_text(encoding='utf-8'))
        manifest['local_scopes'] = local_scopes(manifest)
        path.write_text(json.dumps(manifest), encoding='utf-8')
    analyze_run(run, workers=1)
    return json.loads((run / 'analysis.json').read_text(encoding='utf-8'))


def matching(analysis):
    return (analysis.get('comparison_contract') or {}).get('frame_matching') or {}


def authoritative_matching(analysis):
    refs = matching(analysis)['matching_audit']['unit_refs']
    documents = []
    for item in refs:
        ref = item['asset_ref']
        raw = Path(ref['path']).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == ref['sha256']
        assert item['section'] == '/analysis/comparison_contract/frame_matching'
        documents.append(json.loads(raw)['analysis']['comparison_contract']['frame_matching'])
    assert len(documents) == 1, 'this single-unit fixture must resolve its authoritative saved result'
    return documents[0]


def rows_by_status(analysis):
    grouped = {}
    for row in matching(analysis).get('rows') or []:
        grouped.setdefault(row.get('status'), []).append(row)
    return grouped


def reference_by_id(analysis, observation_id):
    for row in matching(analysis).get('baseline_references') or []:
        if row.get('observation_id') == observation_id:
            return row
    return None


# --------------------------------------------------------------------------
# Event anchors and behavior sequences
# --------------------------------------------------------------------------


def test_shared_event_anchor_matches_and_publishes_the_reviewable_fields(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',))])
    document = matching(analysis)
    assert document['schema'] == 'perfsage-vnext-frame-matching/1'
    assert document['counts'] == {'baseline_jank': 0, 'baseline_normal': 1, 'unmatched': 0}
    assert document['target_jank_frames'] == 1 and document['aligned_groups'] == 1
    matched = rows_by_status(analysis)['baseline_normal'][0]
    # Behavior identity carried by a shared anchor pair; the reason is text, the
    # machine-readable basis is the match_basis enum.
    assert matched['match_basis'] in ('behavior', 'position', 'position_and_behavior',
                                      'operation_anchors')
    assert matched['quality'] in ('low', 'medium')
    assert matched['score'] > 0
    assert any('BusinessPaint' in reason for reason in matched['reasons'])
    assert matched['reason_summary']
    assert matched['pair_difference']['main']['status'] == 'observed'
    # A normal baseline frame is measured as a normal control, never as jank.
    reference = reference_by_id(analysis, matched['baseline_observation_id'])
    assert reference is not None
    assert reference['count'] == 0 and reference['is_anomalous'] is False
    assert reference['analysis_depth'] == 'shallow'
    finding = next(row for row in analysis['findings']
                   if row.get('observation_id') == matched['target_observation_id'])
    assert finding['comparison']['status'] == 'paired'
    assert finding['comparison']['paired_frames'] is True
    assert finding['comparison']['causal_claim'] is False


def test_absent_shared_anchor_yields_unmatched_without_fabricated_pairing(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .08, ('TargetOnly',))],
                       [(901, 1., .01, ('BaselineOnly',))])
    document = matching(analysis)
    assert document['counts']['unmatched'] == 1
    assert document['baseline_references'] == []
    assert (analysis.get('comparison_contract') or {}).get('frame_matches') == []
    unmatched = rows_by_status(analysis)['unmatched'][0]
    assert unmatched['reason'] == 'frame_matcher_no_reliable_pair'
    finding = next(row for row in analysis['findings']
                   if row.get('observation_id') == unmatched['target_observation_id'])
    assert finding['comparison']['status'] == 'unpaired'
    assert finding['comparison']['frame_match']['status'] == 'unmatched'
    assert finding['comparison']['paired_frames'] is False


# --------------------------------------------------------------------------
# Insertion, missing frames and order-preserving cardinality
# --------------------------------------------------------------------------


def test_inserted_target_frame_keeps_pairing_and_lowers_identity_score(tmp_path):
    plain = analyze(tmp_path, [(41, 1., .08, ('BusinessPaint',))],
                    [(901, 1., .01, ('BusinessPaint',))], run_id='plain')
    inserted = analyze(tmp_path, [(40, .98, .006, ('ShortWork',)), (41, 1.1, .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',))], run_id='inserted')
    plain_score = rows_by_status(plain)['baseline_normal'][0]['score']
    inserted_row = rows_by_status(inserted)['baseline_normal'][0]
    assert inserted_row['baseline_observation_id']
    # The inserted short frame is a normal frame: only the jank target is a
    # correspondence candidate, and the extra frame costs behavior identity.
    assert matching(inserted)['target_jank_frames'] == 1
    assert inserted_row['score'] < plain_score
    assert inserted['comparison_contract']['frame_matching']['counts']['unmatched'] == 0


def test_extra_target_jank_that_cannot_be_paired_stays_unmatched(tmp_path):
    analysis = analyze(tmp_path,
                       [(41, 1., .08, ('BusinessPaint',)), (42, 1.4, .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',))])
    document = matching(analysis)
    assert document['target_jank_frames'] == 2
    assert document['counts']['baseline_normal'] == 1
    assert document['counts']['unmatched'] == 1
    matched = rows_by_status(analysis)['baseline_normal']
    unmatched = rows_by_status(analysis)['unmatched']
    # Order-preserving pairing: one baseline frame is consumed at most once.
    assert len(matched) == 1 and len(unmatched) == 1
    assert len({row['baseline_observation_id'] for row in matched}) == 1


def test_pairing_cardinality_never_exceeds_the_baseline_population(tmp_path):
    analysis = analyze(tmp_path,
                       [(41, 1., .08, ('BusinessPaint',)), (42, 1.4, .08, ('BusinessPaint',)),
                        (43, 1.8, .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',))])
    document = matching(analysis)
    matched = rows_by_status(analysis).get('baseline_normal', [])
    assert len(matched) <= document['counts']['baseline_normal'] + document['counts']['baseline_jank']
    assert len(matched) <= document['target_jank_frames']
    assert len({row['baseline_observation_id'] for row in matched}) == len(matched)


# --------------------------------------------------------------------------
# Cross-Trace same operation
# --------------------------------------------------------------------------


def test_same_operation_across_two_captures_pairs_by_business_identity(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .06, ('BusinessPaint',))],
                       [(901, 1., .05, ('BusinessPaint',))],
                       local_scopes=_operation_scope('open', 'open'))
    document = matching(analysis)
    inventory = analysis['operation_frame_inventory']
    observations = analysis['operation_frame_observations']
    assert inventory['operation_count'] == 2
    assert observations['unscoped'] == 0
    assert document['aligned_groups'] == 1
    row = document['rows'][0]
    assert row['status'] in ('baseline_jank', 'baseline_normal')
    assert row['match_basis'] and row['score'] > 0
    reference = reference_by_id(analysis, row['baseline_observation_id'])
    assert reference is not None
    baseline_source = next(source for source in analysis['sources']
                           if source.get('side') == 'baseline')
    assert reference['source_id'] == baseline_source['source_id']


def test_different_operation_identity_never_pairs_across_captures(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .06, ('BusinessPaint',))],
                       [(901, 1., .05, ('BusinessPaint',))],
                       local_scopes=_operation_scope('open', 'close'))
    document = matching(analysis)
    assert document['aligned_groups'] == 0
    assert document['baseline_references'] == []
    assert document['counts']['unmatched'] == 1
    unmatched = rows_by_status(analysis)['unmatched'][0]
    # The reason states no reliable pair; it does not claim the operations match.
    assert unmatched['reason'] == 'frame_matcher_no_reliable_pair'


# --------------------------------------------------------------------------
# Normal baseline and improvement (target without jank)
# --------------------------------------------------------------------------


def test_normal_target_has_no_correspondence_rows_even_with_a_jank_baseline(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .01, ('BusinessPaint',))],
                       [(901, 1., .08, ('BusinessPaint',)), (902, 1.4, .01, ('BusinessPaint',))],
                       local_scopes=_operation_scope('open', 'open'))
    document = matching(analysis)
    # Only target jank frames are correspondence candidates, so an improved
    # target produces an empty document. The two frame populations are still
    # inventoried, which is what an improvement claim has to consume.
    assert document['target_jank_frames'] == 0
    assert document['rows'] == [] and document['baseline_references'] == []
    assert document['aligned_groups'] == 0
    audit = authoritative_matching(analysis)['matching_audit']
    assert audit['empty_correspondence_reason'] == 'no_target_jank_frames'
    assert audit['population']['complete'] is None and audit['mechanism_check_complete'] is None
    inventory = analysis['operation_frame_inventory']
    assert inventory['normal_frames'] >= 1 and inventory['anomaly_frames'] >= 1
    assert not any(row.get('metric_kind') == 'jank' and row.get('side') == 'baseline'
               for row in analysis['findings'])


def test_repeated_marker_outside_near_threshold_stays_medium(tmp_path):
    """Original M01 fixture has one admitted near candidate, not two."""
    analysis = analyze(tmp_path, [(41, 1., .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',)), (902, 1.5, .01, ('BusinessPaint',))])
    document = authoritative_matching(analysis)
    assert document['counts'] == {'baseline_jank': 0, 'baseline_normal': 1, 'unmatched': 0}
    row = document['rows'][0]
    assert row['equivalent_baseline_frame_keys'] == []
    assert len(row['near_candidate_frame_keys']) == 1
    assert row['quality'] == 'medium' and row['ambiguous'] is False
    assert row['near_candidate_count'] == 1 and row['near_candidates_omitted'] == 0
    assert not any('近似' in reason for reason in row['reasons'])


# --------------------------------------------------------------------------
# Score semantics and the current field-loss inventory
# --------------------------------------------------------------------------


def test_score_is_a_similarity_not_an_accuracy_claim(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',))])
    document = matching(analysis)
    assert 'score' not in document and 'accuracy' not in document and 'precision' not in document
    row = document['rows'][0]
    assert any('非准确率' in reason for reason in row['reasons'])
    assert set(row) == {'target_observation_id', 'baseline_observation_id', 'status', 'score',
                        'quality', 'reasons', 'reason_summary', 'pair_difference', 'match_basis',
                        'equivalent_baseline_frame_keys'}


def test_document_retains_m02_matching_fields_at_their_declared_scope(tmp_path):
    """Per-group model details and per-row evidence are additive M02 fields."""
    analysis = analyze(tmp_path, [(41, 1., .08, ('BusinessPaint',))],
                       [(901, 1., .01, ('BusinessPaint',))])
    document = authoritative_matching(analysis)
    assert set(document) == {'schema', 'algorithm', 'rows', 'counts', 'target_jank_frames',
                             'aligned_groups', 'all_target_janks_attempted', 'limitations',
                             'baseline_references', 'marker_profiles', 'matching_audit'}
    for dropped in ('unmatched_evidence', 'candidates', 'algorithm_detail', 'event_segments',
                    'time_sigma_us', 'minimum_similarity'):
        assert dropped not in document
    row = document['rows'][0]
    for dropped in ('target_frame_key', 'baseline_frame_key', 'similarity_components',
                    'event_segment', 'position_evidence', 'position_conflict_baseline_frame_key'):
        assert dropped in row
    audit = document['matching_audit']
    assert audit['revision'] == 'frame-matching-audit/1'
    assert audit['groups'][0]['algorithm_detail']['minimum_similarity'] > 0
    assert row['sequence_coverage']['target']['coverage'] >= 0
    assert row['target_frame_ref']['source_id'] is not None
    # marker_profiles keep only marker names; sequence tokens and the
    # truncation/coverage diagnostics computed per frame are not published.
    profile = document['marker_profiles'][0]
    assert set(profile) == {'app', 'role', 'frames', 'digest'}
    assert set(profile['frames'][0]) == {'trace_path_id', 'thread_id', '_vnext_start_ns',
                                         'kernel_time', 'names'}


def test_unmatched_rows_reference_retained_m02_candidate_evidence(tmp_path):
    analysis = analyze(tmp_path, [(41, 1., .08, ('TargetOnly',))],
                       [(901, 1., .01, ('BaselineOnly',))])
    unit_document = authoritative_matching(analysis)
    unmatched, = unit_document['rows']
    assert set(unmatched) == {'target_observation_id', 'status', 'reason', 'sub_reason'}
    assert unmatched['reason'] == 'frame_matcher_no_reliable_pair'
    assert unmatched['sub_reason'] == 'insufficient_identity_or_position_evidence'
    detail, = unit_document['matching_audit']['unmatched_evidence']
    assert detail['target_observation_id'] == unmatched['target_observation_id']
    assert detail['candidate_count'] == 1 and len(detail['candidates']) == 1
    assert detail['candidates'][0]['admitted'] is False
    assert detail['candidates'][0]['components']['identity_score'] == 0
    assert detail['truncated'] is False


# --------------------------------------------------------------------------
# Order-preserving pairing cardinality (the formal correspondence base)
# --------------------------------------------------------------------------


def _ordered_pairs(scores, n, m, minimum=0.0, secondary=None):
    import ctypes
    from perfsage.interval_ops import native_library
    library = native_library()
    function = library.perfsage_ordered_pairs
    double = ctypes.POINTER(ctypes.c_double)
    integer = ctypes.POINTER(ctypes.c_int64)
    function.argtypes = [double, double, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_double,
                         integer, ctypes.POINTER(ctypes.c_size_t)]
    function.restype = ctypes.c_int
    values = (ctypes.c_double * len(scores))(*scores)
    extra = None
    if secondary is not None:
        extra = (ctypes.c_double * len(secondary))(*secondary)
    output = (ctypes.c_int64 * (n * m * 2))()
    written = ctypes.c_size_t()
    status = function(values, extra, n, m, minimum, output, ctypes.byref(written))
    assert status == 0
    return [(output[index * 2], output[index * 2 + 1]) for index in range(written.value)]


def test_ordered_pair_kernel_is_one_to_one_monotone_and_gated():
    # Perfect diagonal correspondence.
    assert _ordered_pairs([1., 0., 0., 1.], 2, 2) == [(0, 0), (1, 1)]
    # A crossing assignment scores higher for each row alone, yet the kernel must
    # keep the order-preserving subset instead of creating a crossed pair.
    crossed = _ordered_pairs([0., 1., 1., 0.], 2, 2)
    # A crossed assignment would take both rows; the kernel keeps one pair.
    assert len(crossed) == 1
    for left, right in zip(crossed, crossed[1:]):
        assert left[0] < right[0] and left[1] < right[1]
    # One baseline frame is consumed at most once even when three targets match it.
    reused = _ordered_pairs([1., 1., 1.], 3, 1)
    assert len(reused) == 1
    assert len({baseline for _, baseline in reused}) == len(reused)
    # The minimum gate rejects weak candidates; unavailable candidates are -inf.
    assert _ordered_pairs([0.2, 0.3], 1, 2, minimum=0.5) == []
    assert _ordered_pairs([float('-inf'), 0.9], 1, 2) == [(0, 1)]
    # Secondary values break ties the same way the production caller expects.
    tie = _ordered_pairs([1., 1.], 1, 2, secondary=[0., 1.])
    assert tie == [(0, 1)]



def test_actual_close_candidates_lower_quality_without_changing_formal_cardinality(tmp_path):
    target = [(30, 1., .001, ('OtherBusiness',)), (40, 1.002, .001, ('BusinessPaint',)),
              (41, 1.004, .08, ('BusinessPaint',))]
    baseline = [(800, 1., .001, ('OtherBusiness',))] + [
        (901 + index, 1.002 + index * .002, .001, ('BusinessPaint',)) for index in range(4)]
    analysis = analyze(tmp_path, target, baseline)
    document = authoritative_matching(analysis)
    assert document['counts'] == {'baseline_jank': 0, 'baseline_normal': 1, 'unmatched': 0}
    row, = document['rows']
    assert row['quality'] == 'low' and row['ambiguous'] is True
    assert row['near_candidate_count'] == 2 and len(row['near_candidate_frame_keys']) == 2
    assert row['equivalent_baseline_frame_keys'] == []
    assert len(document['baseline_references']) == 1
