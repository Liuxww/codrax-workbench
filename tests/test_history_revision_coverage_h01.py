"""H01 revision-directory IO and actual native coverage decisions.

H01_REVISION_COVERAGE_STAGED explicitly selects unapplied IO modules for local
review; this never substitutes a staged Python implementation for native work.
The native tests require a newly built, source-matched production candidate.
"""
import copy
from contextlib import nullcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit


def _module(name):
    stage = os.environ.get('H01_REVISION_COVERAGE_STAGED')
    if not stage:
        return __import__('perfsage.vnext.' + name, fromlist=[name])
    path = Path(stage) / 'src/perfsage/vnext' / (name + '.py')
    spec = importlib.util.spec_from_file_location('perfsage.vnext._h01_staged_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def api():
    return _module('catalog'), _module('history_snapshots')


def _catalog(api, tmp_path, names=('saved',), *, status='succeeded'):
    catalog = api[0].Catalog(tmp_path / 'catalog.sqlite')
    for name in names:
        catalog.create(name, {}, '{}')
        catalog.stage(name, 'analyze', status, 'registered-analysis')
        catalog.stage(name, 'complete', status, 'registered-report')
    return catalog


def _freeze(api, root, catalog, selected, **extra):
    run = root / 'current'
    run.mkdir(exist_ok=True)
    api[1].freeze_history(run, 'fp', selected, catalog.selected_problem_revisions,
        nullcontext, read_revision_catalog=catalog.selected_problem_revision_snapshot,
        result_refs={name: None for name in selected}, **extra)
    return run, api[1].frozen_history_catalog(run)


def test_real_empty_directory_has_recorded_run_and_publication(api, tmp_path):
    catalog = _catalog(api, tmp_path)
    snapshot = catalog.selected_problem_revision_snapshot(['saved'])
    assert snapshot['revisions'] == []
    row = snapshot['runs'][0]
    assert row['run_record']['status'] == 'succeeded'
    assert row['analysis_stage']['artifact'] == 'registered-analysis'
    assert row['publication_stage']['artifact'] == 'registered-report'
    assert row['revision_ids'] == row['revision_records'] == []
    assert catalog.selected_problem_revisions(['saved']) == snapshot['revisions']


def test_missing_or_wrong_layout_catalog_does_not_look_like_published_empty(api, tmp_path):
    correct = _catalog(api, tmp_path / 'e')
    wrong = api[0].Catalog(tmp_path / 'catalog.sqlite')
    snapshot = wrong.selected_problem_revision_snapshot(['saved'])
    assert snapshot['revisions'] == correct.selected_problem_revisions(['saved']) == []
    row = snapshot['runs'][0]
    assert row['run_record'] is row['analysis_stage'] is row['publication_stage'] is None
    assert snapshot['catalog_id'] != correct.selected_problem_revision_snapshot(['saved'])['catalog_id']


def test_two_selected_runs_preserve_only_one_catalog_record(api, tmp_path):
    catalog = _catalog(api, tmp_path)
    _, frozen = _freeze(api, tmp_path, catalog, ['saved', 'absent'])
    assert frozen['selected_runs'] == ['saved', 'absent']
    assert frozen['runs'][0]['run_record'] is not None
    assert frozen['runs'][1]['run_record'] is None
    # Python does not manufacture a native completeness decision.
    assert 'complete' not in frozen


def test_snapshot_uses_one_explicit_read_transaction(api, tmp_path, monkeypatch):
    from contextlib import contextmanager
    catalog = _catalog(api, tmp_path)
    original = catalog.db
    statements = []
    @contextmanager
    def observed(write=True):
        with original(write=write) as db:
            db.set_trace_callback(statements.append)
            yield db
    monkeypatch.setattr(catalog, 'db', observed)
    catalog.selected_problem_revision_snapshot(['saved'])
    begin = next(i for i, value in enumerate(statements) if value == 'BEGIN')
    selections = [i for i, value in enumerate(statements)
                  if i > begin and value.startswith('SELECT') and ('FROM problem_revision r' in value or
                      'FROM run WHERE' in value or 'FROM stage WHERE' in value)]
    assert len(selections) == 3 and min(selections) > begin
    assert not any(value.startswith(('INSERT', 'UPDATE', 'CREATE')) for value in statements[begin:])


def test_frozen_catalog_resume_never_reads_live_or_fills_missing_run(api, tmp_path):
    catalog = _catalog(api, tmp_path)
    run, before = _freeze(api, tmp_path, catalog, ['saved', 'absent'])
    content = (run / 'native-history-input.json').read_bytes()
    catalog.create('absent', {}, '{}')
    catalog.stage('absent', 'analyze', 'succeeded', 'now-present')
    catalog.stage('absent', 'complete', 'succeeded', 'now-present')
    def forbidden(*args):
        raise AssertionError('resume consulted live catalog')
    api[1].freeze_history(run, 'fp', ['saved', 'absent'], forbidden, nullcontext,
        require_existing=True, read_revision_catalog=forbidden)
    assert api[1].frozen_history_catalog(run) == before
    assert (run / 'native-history-input.json').read_bytes() == content


def test_old_snapshot_is_not_recorded_and_never_backfilled(api, tmp_path):
    from perfsage.vnext.contracts import stable_id
    run = tmp_path / 'current'; run.mkdir()
    value = dict(schema='native-history-input/1', analysis_fingerprint='fp',
                 selected_runs=['old'], revisions=[])
    value['identity'] = stable_id('native-history-input', ['fp', ['old'], []])
    path = run / 'native-history-input.json'
    path.write_text(json.dumps(value), encoding='utf8')
    before = path.read_bytes()
    def forbidden(*args):
        raise AssertionError('old snapshot was upgraded from current history')
    api[1].freeze_history(run, 'fp', ['old'], forbidden, nullcontext,
                         require_existing=True, read_revision_catalog=forbidden)
    assert api[1].frozen_history_catalog(run)['status'] == 'not_recorded'
    assert path.read_bytes() == before


@pytest.mark.parametrize('mutation', ['catalog', 'identity', 'removed_catalog', 'removed_identity'])
def test_frozen_catalog_tampering_is_rejected(api, tmp_path, mutation):
    catalog = _catalog(api, tmp_path)
    run, _ = _freeze(api, tmp_path, catalog, ['saved'])
    path = run / 'native-history-input.json'
    value = json.loads(path.read_text(encoding='utf8'))
    if mutation == 'catalog': value['revision_catalog']['runs'][0]['run_record'] = None
    elif mutation == 'identity': value['revision_catalog_identity'] = 'tampered'
    elif mutation == 'removed_catalog': del value['revision_catalog']
    else: del value['revision_catalog_identity']
    path.write_text(json.dumps(value), encoding='utf8')
    with pytest.raises(native_unit.NativeUnitRejected, match='revision catalog'):
        api[1].frozen_history_catalog(run)


def test_order_binds_catalog_identity_even_if_both_new_fields_are_removed(api, tmp_path):
    catalog = _catalog(api, tmp_path)
    run, frozen = _freeze(api, tmp_path, catalog, ['saved'])
    order = dict(history_revision_catalog_identity=frozen['snapshot_identity'])
    assert api[1].history_catalog_input(run, ['saved'], order)['selected_history_catalog'] == frozen
    path = run / 'native-history-input.json'
    value = json.loads(path.read_text(encoding='utf8'))
    del value['revision_catalog']; del value['revision_catalog_identity']
    path.write_text(json.dumps(value), encoding='utf8')
    with pytest.raises(native_unit.NativeUnitRejected, match='snapshot changed'):
        api[1].history_catalog_input(run, ['saved'], order)


@pytest.mark.parametrize('error', [native_unit.NativeUnitCancelled('cancelled'), TimeoutError('budget')])
def test_control_exception_does_not_commit_partial_frozen_catalog(api, tmp_path, error):
    run = tmp_path / 'current'; run.mkdir()
    def fail(ids): raise error
    with pytest.raises(type(error)):
        api[1].freeze_history(run, 'fp', ['saved'], lambda ids: [], nullcontext,
                             read_revision_catalog=fail)
    assert not (run / 'native-history-input.json').exists()


def test_new_revision_keeps_real_creation_watermark_for_native_rejection(api, tmp_path):
    catalog = _catalog(api, tmp_path)
    old = catalog.selected_problem_revision_snapshot(['saved'])['runs'][0]
    group = dict(id='g', mechanism='function_load', status='supported', members=['o'],
                 function='ShaderCompile', revision='r', affected_metric_count=1)
    catalog.save_groups('saved', [group])
    snapshot = catalog.selected_problem_revision_snapshot(['saved'])
    row = snapshot['runs'][0]
    assert row['revision_records'][0]['created'] > old['analysis_stage']['updated']
    assert row['publication_stage'] == old['publication_stage']
    assert row['revision_ids'] == [snapshot['revisions'][0]['revision_id']]


@pytest.fixture
def native_candidate():
    supplied = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert supplied, 'Explicit newly built candidate required; no default/old DLL acceptance'
    path = Path(supplied)
    build = json.loads(path.with_suffix(path.suffix + '.build.json').read_text(encoding='utf8'))
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    assert sha(path) == build['artifact_sha256']
    assert all(sha(name) == digest for name, digest in build['sources'].items())
    yield
    assert sha(path) == build['artifact_sha256']
    assert all(sha(name) == digest for name, digest in build['sources'].items())


_MISSING_RULE = object()


def _actual_native(tmp_path, selected, catalog=None, *, cancel=False, configure=None, revisions=(), rule_version=_MISSING_RULE):
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.native_checkpoints import _save_outcome
    from test_native_unit_sources_production import TRACE
    tmp_path.mkdir(parents=True, exist_ok=True)
    trace = tmp_path / 'actual.ftrace'
    trace.write_text(TRACE, encoding='utf8')
    config = load_configuration()
    config['jank_detection']['mode'] = 'frame_duration'
    config['history_runs'] = selected
    for key in ('llm', 'codrax', 'io_conversion', 'trace_streamer'): config[key]['enabled'] = False
    if configure: configure(config)
    source = dict(source_id='actual', path=str(trace), format='text_ftrace',
        sha256=hashlib.sha256(trace.read_bytes()).hexdigest(), side='target', status='observed')
    metrics = []
    if rule_version is not _MISSING_RULE:
        # A known-history fixture needs a frozen rule-semantic revision. The
        # automatic frame detector intentionally does not invent this field.
        config['jank_detection']['mode'] = 'external'
        metrics = [dict(metric_id='h01-metric', record_id='h01-record', source_id='actual',
            side='target', metric_kind='jank', metric_definition_id='h01-external',
            definition_revision='1', rule_version=rule_version, count=1,
            count_unit='affected_frames', duration_ns=120000000, quality_status='observed',
            scope=dict(platform='aosp', application='com.demo.app'),
            locations=[dict(trace_id='actual', thread_id=10, start=1001000000,
                end=1121000000, unit='ns', clock_domain='trace-local', phase='do_frame')])]
    manifest = dict(run_id='current', config=config, sources=[source], metrics=metrics,
                    local_scopes=[], selected_history=list(revisions))
    if catalog is not None: manifest['selected_history_catalog'] = catalog
    identity = native_unit.implementation_identity()
    request = _request(manifest, 'actual-unit', 'fp', identity)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    outcome = native_unit.execute(request, cancelled=lambda: cancel)
    reference = _save_outcome(tmp_path / 'receipts', request, outcome, nullcontext, lambda: False)
    result = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=manifest, analysis_fingerprint='fp', kind='trace', implementation=identity)))
    return outcome, result


@pytest.mark.parametrize('kind, expected', [('valid_empty', 'checked'), ('wrong_layout', 'unknown'),
                                        ('partial_coverage', 'unknown'), ('legacy', 'unknown')])
def test_native_raw_trace_empty_catalog_coverage(api, tmp_path, native_candidate, kind, expected):
    selected = ['saved', 'absent'] if kind == 'partial_coverage' else ['saved']
    catalog = _catalog(api, tmp_path, names=() if kind == 'wrong_layout' else ('saved',))
    _, frozen = _freeze(api, tmp_path, catalog, selected)
    outcome, result = _actual_native(tmp_path, selected, None if kind == 'legacy' else frozen)
    assert outcome['analysis']['history_reviews']['status'] == expected
    assert result['history_reviews']['status'] == expected
    assert result['findings'] and result['groups'], 'Raw fixture must actually produce analyzed findings/groups'
    assert all(group['history']['status'] == ('new' if expected == 'checked' else 'unknown')
               for group in result['groups'])
    assert result['history_reviews']['catalog_coverage']['complete'] is (expected == 'checked')
    assert result['history_reviews']['status_scope'] == 'catalog_coverage_and_review_attempts'
    assert result['history_reviews']['absence_is_not_resolution'] is True


def test_native_cancel_keeps_existing_control_exception(tmp_path, native_candidate):
    with pytest.raises(native_unit.NativeUnitCancelled):
        _actual_native(tmp_path, ['saved'], cancel=True)


def test_native_stale_complete_stage_cannot_cover_new_revision(api, tmp_path, native_candidate):
    catalog = _catalog(api, tmp_path)
    group = dict(id='g', mechanism='function_load', status='supported', members=['o'],
        function='ShaderCompile', revision='r', affected_metric_count=1)
    catalog.save_groups('saved', [group])
    run, frozen = _freeze(api, tmp_path, catalog, ['saved'])
    revisions = json.loads((run / 'native-history-input.json').read_text(encoding='utf8'))['revisions']
    _, result = _actual_native(tmp_path, ['saved'], frozen, revisions=revisions)
    assert result['history_reviews']['status'] != 'checked'
    coverage = result['history_reviews']['catalog_coverage']
    assert coverage['complete'] is False
    assert coverage['reasons'][0]['reason'] == 'revision_outside_publication_watermark'
    assert all(group['history']['status'] not in ('new', 'incompatible') for group in result['groups'])


def test_native_known_positive_survives_another_missing_directory(api, tmp_path, native_candidate):
    rule_version = 'h01-synthetic-mechanism-rule/1'
    first_outcome, original = _actual_native(tmp_path / 'first', [], rule_version=rule_version)
    assert original['groups']
    catalog = _catalog(api, tmp_path)
    historical = copy.deepcopy(original['groups'])
    assert all(group['history_identity']['rule_version'] == rule_version for group in historical)
    catalog.save_groups('saved', historical)
    catalog.stage('saved', 'analyze', 'succeeded', 'registered-analysis')
    catalog.stage('saved', 'complete', 'succeeded', 'registered-report')
    run, frozen = _freeze(api, tmp_path, catalog, ['saved', 'absent'])
    revisions = json.loads((run / 'native-history-input.json').read_text(encoding='utf8'))['revisions']
    review_outcome, result = _actual_native(tmp_path / 'second', ['saved', 'absent'], frozen,
                                           revisions=revisions, rule_version=rule_version)
    assert result['history_reviews']['catalog_coverage']['complete'] is False
    assert any(group['history']['status'] == 'known' for group in result['groups'])
    assert not any(group['history']['status'] == 'new' for group in result['groups'])
    assert [row['primary_conclusion'] for row in result['findings']] == [
        row['primary_conclusion'] for row in original['findings']]
    root_ids = {row['observation_id'] for row in original['findings']}
    reviews = [row for row in review_outcome['analysis']['validation_findings']
               if row.get('analysis_purpose') == 'history_review']
    assert reviews and all(row['observation_id'] not in root_ids for row in reviews)
    assert all(row['request_identity']['history_original_observation_id'] in root_ids for row in reviews)
    assert all(row['selection']['selected'] is False and row['causal_claim'] is False for row in reviews)
    assert all(row['request_identity']['original_scope_identity'] ==
               first_outcome['analysis']['findings'][0]['scope_identity'] for row in reviews)
    assert review_outcome['analysis']['work_evidence_summary']['segments'] == first_outcome['analysis']['work_evidence_summary']['segments']
    assert review_outcome['analysis']['analysis_depth_summary']['counts']['eligible'] == first_outcome['analysis']['analysis_depth_summary']['counts']['eligible']


def test_native_missing_rule_version_stays_insufficient_history(api, tmp_path, native_candidate):
    _, original = _actual_native(tmp_path / 'first', [])
    assert original['groups']
    assert all(group['history_identity']['rule_version'] is None for group in original['groups'])
    catalog = _catalog(api, tmp_path)
    catalog.save_groups('saved', copy.deepcopy(original['groups']))
    catalog.stage('saved', 'analyze', 'succeeded', 'registered-analysis')
    catalog.stage('saved', 'complete', 'succeeded', 'registered-report')
    run, frozen = _freeze(api, tmp_path, catalog, ['saved', 'absent'])
    revisions = json.loads((run / 'native-history-input.json').read_text(encoding='utf8'))['revisions']
    _, result = _actual_native(tmp_path / 'second', ['saved', 'absent'], frozen, revisions=revisions)
    assert result['groups']
    assert all(group['history']['status'] == 'insufficient' for group in result['groups'])
    assert all(review['status'] == 'insufficient' for review in result['history_reviews']['reviews'])
    assert not any(review['payload']['mechanism_check']['complete']
                   for review in result['history_reviews']['reviews'])


@pytest.mark.parametrize('explicit_unknown', [None, 'unknown'])
def test_native_explicit_unknown_rule_is_not_filled_from_group_version(api, tmp_path, native_candidate, explicit_unknown):
    _, original = _actual_native(tmp_path / 'first', [], rule_version=explicit_unknown)
    assert original['groups']
    assert all(group['history_identity']['rule_version'] is None for group in original['groups'])
    catalog = _catalog(api, tmp_path)
    catalog.save_groups('saved', copy.deepcopy(original['groups']))
    catalog.stage('saved', 'analyze', 'succeeded', 'registered-analysis')
    catalog.stage('saved', 'complete', 'succeeded', 'registered-report')
    run, frozen = _freeze(api, tmp_path, catalog, ['saved', 'absent'])
    revisions = json.loads((run / 'native-history-input.json').read_text(encoding='utf8'))['revisions']
    _, result = _actual_native(tmp_path / 'second', ['saved', 'absent'], frozen,
        revisions=revisions, rule_version=explicit_unknown)
    assert result['groups']
    assert all(group['history']['status'] == 'insufficient' for group in result['groups'])
    assert all(review['status'] == 'insufficient' for review in result['history_reviews']['reviews'])


def test_native_no_history_does_not_add_coverage_or_claim_checked(tmp_path, native_candidate):
    outcome, result = _actual_native(tmp_path, [])
    for analysis in (outcome['analysis'], result):
        assert analysis['history_reviews']['status'] == 'not_requested'
        assert 'catalog_coverage' not in analysis['history_reviews']
    assert all(group['history']['status'] == 'not_requested' and
               'catalog_coverage' not in group['history'] for group in result['groups'])


@pytest.mark.parametrize('mutation', ['selection', 'revision_ids', 'duplicate_run'])
def test_native_catalog_selection_and_revision_sets_are_validated(api, tmp_path, native_candidate, mutation):
    catalog = _catalog(api, tmp_path)
    _, frozen = _freeze(api, tmp_path, catalog, ['saved'])
    if mutation == 'selection': frozen['selected_runs'] = ['unselected']
    elif mutation == 'revision_ids': frozen['runs'][0]['revision_ids'] = ['unregistered']
    else: frozen['runs'].append(copy.deepcopy(frozen['runs'][0]))
    with pytest.raises(native_unit.NativeUnitRejected, match='revision catalog'):
        _actual_native(tmp_path, ['saved'], frozen)
