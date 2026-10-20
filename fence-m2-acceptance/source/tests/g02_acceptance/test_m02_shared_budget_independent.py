"""A16 independent M02/shared-budget acceptance; explicit NEW candidate only.

Synthetic input emitters and semantic expectations are owned by this reviewer.
No author test helper, parser/matcher oracle or replacement native result is used.
Preparing/collecting this file is not evidence that a candidate executed it.
"""
from contextlib import nullcontext
import copy
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_checkpoints import _load_outcome, _save_outcome, _saved
from perfsage.vnext.native_execution import _request

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'outputs/sprint-20261018-a16/m02-shared-budget'
RUN = OUT / ('attempt-' + os.environ.get('A16_M02_ATTEMPT', 'unassigned'))
OLD_F086 = 'f0867e7691bcea46873857a82b8a576d50d5d49396329484c23cab952e0eba3e'
AUDIT_REVISION = 'frame-matching-audit/1'
OPTIONAL_ROW_FIELDS = {
    'target_frame_key', 'baseline_frame_key', 'target_frame_ref', 'baseline_frame_ref',
    'similarity_components', 'event_segment', 'segment_basis', 'position_evidence',
    'position_conflict_baseline_frame_key', 'anchor_evidence', 'sequence_coverage',
    'match_audit_group_id', 'ambiguous', 'near_candidate_count', 'near_candidates_omitted',
    'near_candidates_truncated', 'near_candidate_frame_keys', 'audit_evidence_status', 'sub_reason',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(name, value):
    RUN.mkdir(parents=True, exist_ok=True)
    (RUN / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


@pytest.fixture(scope='module', autouse=True)
def exact_candidate():
    supplied = os.environ.get('A16_M02_BINDING')
    assert supplied, 'A00/A01 must supply a NEW exact candidate binding; no default or f086 acceptance'
    binding = json.loads(Path(supplied).read_text(encoding='utf8'))
    assert binding['schema'] == 'a16-m02-budget-candidate-binding/1'
    assert binding['artifact_sha256'] != OLD_F086
    candidate = Path(binding['candidate']).resolve()
    assert Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve() == candidate
    assert sha(candidate) == binding['artifact_sha256']
    sidecar = candidate.with_suffix(candidate.suffix + '.build.json')
    assert sha(sidecar) == binding['build_sha256']
    build = json.loads(sidecar.read_text(encoding='utf8'))
    assert build['artifact_sha256'] == binding['artifact_sha256']
    assert {'unit_frame_matching.cpp', 'unit_work_evidence.cpp', 'unit_comparison.cpp',
            'unit_population.cpp', 'analysis_unit.cpp'} <= {Path(p).name for p in build['sources']}
    expected = dict(build['sources'])
    expected.update(binding['python_sources'])
    assert binding['combined_source_count'] == len(binding['combined_sources']) == 429
    expected.update(binding['combined_sources'])
    assert {'workbench_benchmark.py', 'reviewed_research_intake.json'} <= {Path(p).name for p in expected}
    assert expected and all(sha(path) == digest for path, digest in expected.items())
    assert native_unit.implementation_identity() == dict(abi=1, artifact_sha256=binding['artifact_sha256'])
    write('source-before.json', expected)
    yield binding
    actual = {path: sha(path) for path in expected}
    write('source-after.json', actual)
    assert actual == expected and sha(candidate) == binding['artifact_sha256']


@pytest.fixture(autouse=True)
def observe_calls(monkeypatch, request, tmp_path):
    """Transport observer delegates to the REAL native function unchanged."""
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    calls = []
    for method in ('execute', 'reduce'):
        original = getattr(native_unit, method)
        def observe(value, _original=original, _method=method, **kwargs):
            index = len(calls)
            write(request.node.name + '.%d.%s.request.json' % (index, _method), value)
            start = time.perf_counter()
            try:
                result = _original(value, **kwargs)
            except BaseException as exc:
                calls.append(dict(method=_method, seconds=time.perf_counter()-start,
                                  error=type(exc).__name__, message=str(exc)))
                raise
            write(request.node.name + '.%d.%s.outcome.json' % (index, _method), result)
            calls.append(dict(method=_method, seconds=time.perf_counter()-start, schema=result.get('schema')))
            return result
        monkeypatch.setattr(native_unit, method, observe)
    yield calls
    write(request.node.name + '.native.json', calls)


def configuration():
    value = load_configuration()
    value.update(workers=1, frame_platform='aosp')
    value['jank_detection'].update(mode='frame_duration', frame_duration_ms=33.3)
    for name in ('codrax', 'llm', 'trace_streamer', 'trace_conversion', 'io_conversion'):
        value[name] = {'enabled': False}
    return value


def emit(path, frames, *, render=False, oh=False):
    """Integer nanosecond emitter; independent noncustomer source, process 215."""
    events = []
    def add(stamp, tid, comm, body):
        second, fraction = divmod(stamp, 1_000_000_000)
        events.append((stamp, '%s-%d (215) [000] .... %d.%09d: %s\n' %
                       (comm, tid, second, fraction, body)))
    add(2_900_000_000, 215, 'latency.study',
        'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=latency.study next_pid=215 next_prio=120')
    for number, start_ms, duration_ms, name in frames:
        begin, end = start_ms * 1_000_000, (start_ms+duration_ms) * 1_000_000
        label = 'H:ReceiveVsync %d' % number if oh else 'Choreographer#doFrame %d' % number
        add(begin, 215, 'latency.study', 'print: B|215|' + label)
        add(begin+100_000, 215, 'latency.study', 'print: B|215|' + name)
        add(end-100_000, 215, 'latency.study', 'print: E')
        add(end, 215, 'latency.study', 'print: E')
        if render:
            add(begin+200_000, 216, 'RenderThread', 'print: B|215|DrawFrame %d' % number)
            add(begin+300_000, 216, 'RenderThread', 'print: B|215|RenderSharedPaint')
            add(end+300_000, 216, 'RenderThread', 'print: E')
            add(end+400_000, 216, 'RenderThread', 'print: E')
    finish = max(stamp for stamp, _ in events) + 50_000_000
    add(finish, 215, 'latency.study',
        'sched_switch: prev_comm=latency.study prev_pid=215 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf8')


def prepare(directory, populations=None, *, operations=None, render=False, missing=False, overrides=None, oh_sources=()):
    if populations is None:
        populations = [('t', 'target', [(801, 3000, 92, 'ApplyCatalogState')]),
                       ('b', 'baseline', [(909, 3000, 12, 'ApplyCatalogState')])]
    sources, scopes = [], []
    for source_id, side, frames in populations:
        path = directory / (source_id + '.ftrace')
        emit(path, frames, render=render, oh=source_id in oh_sources)
        sources.append(dict(source_id=source_id, path=str(path), sha256=sha(path),
                            side=side, status='observed', format='text_ftrace',
                            platform='harmony' if source_id in oh_sources else 'aosp',
                            test_case_name='catalog-screen', test_case_execution_id='execution-independent'))
        if operations:
            scopes.append(dict(source_id=source_id, side=side, application_name='latency.study',
                               test_case_name='catalog-screen', test_case_execution_id='execution-independent',
                               operation_index=3, operation_name='apply' if operations != 'wrong' or side == 'target' else 'dismiss',
                               start_us=2_900_000, end_us=30_000_000, time_domain='trace'))
    if missing:
        sources.append(dict(source_id='missing-b', path=str(directory/'missing.ftrace'), sha256='absent',
                            side='baseline', status='unavailable', format='text_ftrace', platform='aosp'))
    config = configuration()
    config.update(overrides or {})
    manifest = dict(run_id='independent-m02', config=config, sources=sources, metrics=[],
                    local_scopes=scopes, comparison_context={})
    request = _request(manifest, 'unit-'+directory.name, 'independent-m02-fingerprint', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(directory/'facts'/source['source_id']))
                               for source in sources if source['status'] == 'observed']
    return manifest, request


def execute(directory, *args, save=False, **kwargs):
    manifest, request = prepare(directory, *args, **kwargs)
    outcome = native_unit.execute(request)
    if save:
        reference = _save_outcome(directory/'checkpoints', request, outcome, nullcontext, lambda: False)
        assert _saved(directory/'checkpoints', request, resume=True) == reference
        assert _load_outcome(reference) == outcome
        return manifest, request, outcome, reference
    return manifest, request, outcome


def matching(outcome):
    document = outcome['analysis']['comparison_contract']['frame_matching']
    audit = document['matching_audit']
    assert audit['revision'] == AUDIT_REVISION
    assert audit['mechanism_check_complete'] is None and audit['causal_claim'] is False
    assert 0 < audit['reserved_derived_bytes'] <= 512*1024
    assert 0 < audit['reserved_string_bytes'] <= 64*1024
    return document


def shared(outcome):
    if outcome.get('schema') == 'native-analysis-unit-result/1':
        analysis = outcome['analysis']
    else:
        assert outcome['analysis_execution_contract'] == 'native-complete-unit/1'
        analysis = outcome
    audit = analysis['comparison_contract']['frame_matching']['matching_audit']
    work = analysis['work_evidence_summary']
    assert work['additional_queries'] == 0
    assert work['shared_prepaid_derived_bytes'] == audit['reserved_derived_bytes']
    assert work['shared_prepaid_string_bytes'] == audit['reserved_string_bytes']
    assert work['shared_total_reserved_bytes'] == work['own_projection_reserved_bytes'] + work['shared_prepaid_derived_bytes']
    assert work['shared_total_string_reserved_bytes'] == work['own_string_reserved_bytes'] + work['shared_prepaid_string_bytes']
    assert work['shared_total_reserved_bytes'] <= 8*1024*1024
    assert work['shared_total_string_reserved_bytes'] <= 256*1024
    return work


def reduce(manifest, references):
    return native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=references,
        frozen_input=dict(manifest=manifest, kind='trace', analysis_fingerprint='independent-m02-fingerprint',
                          implementation=native_unit.implementation_identity())))


def test_normal_control_and_single_authoritative_audit(tmp_path):
    _, _, result, reference = execute(tmp_path/'ordinary', save=True)
    doc = matching(result)
    assert doc['target_jank_frames'] == 1 and doc['counts']['baseline_normal'] == 1
    row, = doc['rows']
    assert row['target_frame_ref']['source_id'] == 't' and row['baseline_frame_ref']['source_id'] == 'b'
    assert row['target_frame_ref']['start_ns'] == 3_000_000_000
    assert row['baseline_frame_ref']['end_ns'] == 3_012_000_000
    assert row['score'] > 0 and row['similarity_components']
    assert doc['matching_audit']['score_semantics'] == 'uncalibrated_similarity_not_accuracy'
    baseline, = doc['baseline_references']
    assert baseline['is_anomalous'] is False and baseline['count'] == 0
    for finding in result['analysis']['findings']:
        business = finding.get('comparison', {}).get('frame_match', {})
        assert OPTIONAL_ROW_FIELDS.isdisjoint(business)
    for pair in result['analysis']['comparison_contract'].get('frame_matches', []):
        assert OPTIONAL_ROW_FIELDS.isdisjoint(pair)
    assert result['receipt']['payload']['work_evidence_summary'] == result['analysis']['work_evidence_summary']
    shared(result)
    assert sha(reference['path']) == reference['sha256']


def test_complete_improvement_keeps_measured_baseline_anomalies(tmp_path):
    _, _, result = execute(tmp_path/'improved', [
        ('t', 'target', [(11, 3000, 9, 'ApplyCatalogState')]),
        ('b', 'baseline', [(98, 3000, 86, 'ApplyCatalogState')])], operations=True)
    doc = matching(result)
    assert doc['rows'] == [] and doc['target_jank_frames'] == 0
    audit = doc['matching_audit']
    assert audit['empty_correspondence_reason'] == 'no_target_jank_frames'
    inventory = {r['source_id']: r for r in audit['population']['sources']}
    assert inventory['t']['normal_frames'] == 1 and inventory['b']['anomaly_frames'] == 1
    assert audit['population']['complete'] is None
    assert all(r['mechanism_examined'] is None for r in inventory.values())


@pytest.mark.parametrize('variation', ['insert', 'missing', 'wrong_operation', 'unavailable'])
def test_pairing_exceptions_do_not_invent_normal_or_reuse_pairs(tmp_path, variation):
    target = [(801, 3000, 92, 'ApplyCatalogState')]
    baseline = [(909, 3000, 12, 'ApplyCatalogState')]
    if variation == 'insert':
        target.insert(0, (800, 2960, 5, 'AnimationTick'))
    if variation == 'missing':
        target.append((802, 3500, 90, 'ApplyCatalogState'))
    populations = [('t', 'target', target)]
    if variation != 'unavailable':
        populations.append(('b', 'baseline', baseline))
    _, _, result = execute(tmp_path/variation, populations,
        operations='wrong' if variation == 'wrong_operation' else True, missing=variation == 'unavailable')
    doc = matching(result)
    paired = [row for row in doc['rows'] if row['status'] != 'unmatched']
    assert len({row['baseline_observation_id'] for row in paired}) == len(paired)
    if variation == 'insert':
        assert doc['target_jank_frames'] == 1 and len(paired) == 1
    elif variation == 'missing':
        assert doc['target_jank_frames'] == 2 and len(paired) == 1 and doc['counts']['unmatched'] == 1
    else:
        assert not paired and doc['counts']['unmatched'] == 1
        assert not doc['baseline_references']
    if variation == 'unavailable':
        entry = next(r for r in doc['matching_audit']['population']['sources'] if r['source_id'] == 'missing-b')
        assert entry['inventory_status'] == 'unknown'
        assert all(entry[k] is None for k in ('frame_count', 'normal_frames', 'anomaly_frames', 'unknown_frames'))


def nine_admitted_populations():
    # A contrast frame keeps the existing ubiquitous-marker IDF above zero.
    # Independent sources preserve the same preceding context; 1ms offsets
    # distinguish time tie-breaks without inventing physical cross-capture links.
    populations = [('t', 'target', [(799, 2950, 3, 'UnrelatedContext'),
                                     (801, 3000, 92, 'ApplyCatalogState')])]
    for index in range(9):
        populations.append(('b%d'%index, 'baseline', [(899, 2950, 3, 'UnrelatedContext'),
                                                     (909, 3000+index, 2, 'ApplyCatalogState')]))
    return populations


def test_main_thread_ambiguity_is_low_without_legacy_render_list(tmp_path):
    _, _, result = execute(tmp_path/'main-ambiguity', [
        ('t', 'target', [(801, 3000, 92, 'ApplyCatalogState')]),
        ('b', 'baseline', [(909+i, 3000+500*i, 12, 'ApplyCatalogState') for i in range(9)])])
    # Keep the initial zero-IDF input as its actual unmatched negative.
    negative = matching(result)
    assert negative['rows'][0]['status'] == 'unmatched'
    assert negative['rows'][0]['sub_reason'] == 'no_compatible_candidates'
    assert negative['matching_audit']['unmatched_evidence'][0]['candidate_count'] == 0
    _, _, admitted = execute(tmp_path/'admitted-main', nine_admitted_populations(), operations=True)
    row, = matching(admitted)['rows']
    assert row['quality'] == 'low' and row['ambiguous'] is True
    assert row['equivalent_baseline_frame_keys'] == []
    assert row['near_candidate_count'] == 9 and len(row['near_candidate_frame_keys']) == 5
    assert row['near_candidates_omitted'] == 4 and row['near_candidates_truncated'] is True
    assert len(matching(admitted)['baseline_references']) == 1


def test_nine_legacy_render_alternatives_are_never_truncated(tmp_path):
    _, _, result = execute(tmp_path/'render-ambiguity', [
        ('t', 'target', [(801, 3000, 92, 'ApplyCatalogState')]),
        ('b', 'baseline', [(909+i, 3000+500*i, 12, 'ApplyCatalogState') for i in range(9)])], render=True)
    negative = matching(result)
    assert negative['rows'][0]['status'] == 'unmatched'
    assert negative['rows'][0]['sub_reason'] == 'no_compatible_candidates'
    _, _, admitted = execute(tmp_path/'admitted-render', nine_admitted_populations(), operations=True, render=True)
    doc = matching(admitted)
    row, = doc['rows']
    assert row['near_candidate_count'] == 9 and len(row['near_candidate_frame_keys']) == 5
    assert row['near_candidates_omitted'] == 4 and row['near_candidates_truncated'] is True
    assert len(row['equivalent_baseline_frame_keys']) == 9
    assert len(set(row['equivalent_baseline_frame_keys'])) == 9
    assert any('存在近似绘制候选' in reason for reason in row['reasons'])
    assert len(doc['baseline_references']) == 1 and row['quality'] == 'low'


def test_identical_operation_across_four_sources_retains_source_identity(tmp_path):
    populations = [('t-one', 'target', [(51, 3000, 85, 'CollectCatalog')]),
                   ('t-two', 'target', [(51, 4000, 97, 'CommitCatalog')]),
                   ('b-one', 'baseline', [(51, 3000, 8, 'CollectCatalog')]),
                   ('b-two', 'baseline', [(51, 4000, 11, 'CommitCatalog')])]
    _, _, a = execute(tmp_path/'forward', populations, operations=True)
    _, _, b = execute(tmp_path/'backward', list(reversed(populations)), operations=True)
    def identities(outcome):
        return {(row['target_frame_ref']['source_id'], row['baseline_frame_ref']['source_id'], row['score'])
                for row in matching(outcome)['rows']}
    assert identities(a) == identities(b)
    assert {(x,y) for x,y,_ in identities(a)} == {('t-one','b-one'), ('t-two','b-two')}
    assert matching(a)['counts']['baseline_normal'] == 2


def test_platform_filtered_frames_do_not_reenter_matching_population(tmp_path):
    populations = [('ta', 'target', [(51, 3000, 85, 'CommitCatalog')]),
                   ('ba', 'baseline', [(51, 3000, 11, 'CommitCatalog')]),
                   ('to', 'target', [(71, 3000, 90, 'CommitCatalog')]),
                   ('bo', 'baseline', [(71, 3000, 12, 'CommitCatalog')])]
    _, _, result = execute(tmp_path/'mixed-platform', populations, operations=True, oh_sources={'to','bo'})
    doc = matching(result)
    assert doc['target_jank_frames'] == 1 and doc['counts']['baseline_normal'] == 1
    row, = doc['rows']
    assert row['target_frame_ref']['source_id'] == 'ta' and row['baseline_frame_ref']['source_id'] == 'ba'
    assert doc['matching_audit']['population']['platform'] == 'aosp'
    assert all(f.get('scope', {}).get('platform') != 'harmony'
               for f in result['analysis']['findings'] if f.get('metric_kind') == 'jank')


def test_global_refs_are_real_assets_reverse_duplicate_and_raw_deleted(tmp_path):
    references, sources = [], []
    for index in range(2):
        manifest, _, outcome, ref = execute(tmp_path/('unit%d'%index), [
            ('t%d'%index, 'target', [(51, 3000, 85, 'Catalog%d'%index)]),
            ('b%d'%index, 'baseline', [(99, 3000, 8, 'Catalog%d'%index)])], save=True)
        references.append(ref); sources.extend(manifest['sources']); shared(outcome)
    global_manifest = dict(manifest, sources=sources)
    forward = reduce(global_manifest, references)
    backward = reduce(global_manifest, list(reversed(references)) + [references[0]])
    doc = forward['comparison_contract']['frame_matching']
    other = backward['comparison_contract']['frame_matching']
    assert doc['counts'] == other['counts'] and doc['counts']['baseline_normal'] == 2
    audit = doc['matching_audit']
    assert audit['scope'] == 'unit_asset_references' and audit['full_unit_audits_inline'] is False
    assert audit['eligible_units'] == 2 and len(audit['unit_refs']) == 2
    assert audit['omitted_units'] == audit['unavailable_units'] == 0
    assert 'groups' not in audit and 'population' not in audit
    for entry in audit['unit_refs']:
        assert entry['section'] == '/analysis/comparison_contract/frame_matching'
        asset = entry['asset_ref']
        assert sha(asset['path']) == asset['sha256']
        saved = json.loads(Path(asset['path']).read_text(encoding='utf8'))
        assert saved['analysis']['comparison_contract']['frame_matching']['matching_audit']['unit_ref'] == entry['unit_ref']
    assert all(OPTIONAL_ROW_FIELDS.isdisjoint(row) for row in doc['rows'])
    shared(forward)
    for source in sources:
        Path(source['path']).unlink()
    replay = reduce(global_manifest, references)
    assert replay['comparison_contract']['frame_matching'] == doc
    assert replay['work_evidence_summary'] == forward['work_evidence_summary']


def test_formal_facade_completed_cleanup_keeps_saved_audit_assets(tmp_path):
    from perfsage.vnext import tasks
    from perfsage.result_retention import clean_completed_run
    workspace = RUN/'retention-facade'
    assert not workspace.exists(), 'Each attempt owns a new synthetic workspace'
    target, baseline = tmp_path/'published-target.ftrace', tmp_path/'published-baseline.ftrace'
    emit(target, [(61, 3000, 89, 'PublishedCatalogApply')])
    emit(baseline, [(71, 3000, 10, 'PublishedCatalogApply')])
    bindings = {str(path.resolve()): dict(source_id=sid, side=side, sha256=sha(path))
                for path,sid,side in ((target,'source-published-t','target'),(baseline,'source-published-b','baseline'))}
    task = tasks.submit_trace_task(workspace, 'independent-retention', [str(target)], baseline=[str(baseline)],
                                   configuration=configuration(), source_bindings=bindings)
    state = tasks.execute_task(workspace, task['run_id'], defer_retention=True)
    assert state['status'] == 'completed'
    status = tasks.task_status(workspace, task['run_id'])
    path = Path(status['artifacts']['analysis.json'])
    run = path.parent
    report = Path(status['artifacts']['report.html'])
    before = path.read_bytes()
    before_report = report.read_bytes()
    analysis = json.loads(before)
    audit = analysis['comparison_contract']['frame_matching']['matching_audit']
    assert audit['unit_refs'] and audit['unavailable_units'] == audit['omitted_units'] == 0
    disposable = run/'tmp'/'synthetic-disposable.bin'
    disposable.parent.mkdir(parents=True, exist_ok=True)
    disposable.write_bytes(b'independently owned temporary fixture')
    cleanup = clean_completed_run(run, 'completed')
    assert cleanup and cleanup['status'] == 'completed' and not disposable.exists()
    proofs = []
    for entry in audit['unit_refs']:
        asset = entry['asset_ref']
        assert entry['status'] == 'available'
        assert entry['section'] == '/analysis/comparison_contract/frame_matching'
        asset_path = Path(asset['path'])
        assert asset_path.is_relative_to(run) and asset_path.parent.name == 'native-unit-checkpoints'
        assert sha(asset_path) == asset['sha256']
        reference = json.loads(asset_path.with_suffix('.reference.json').read_text(encoding='utf8'))
        assert all(reference[key] == value for key,value in asset.items())
        saved = _load_outcome(reference)
        assert saved['analysis']['comparison_contract']['frame_matching']['matching_audit']['unit_ref'] == entry['unit_ref']
        proofs.append(dict(unit=entry['unit_ref'], path=str(asset_path), sha256=sha(asset_path), bytes=asset_path.stat().st_size))
    assert path.read_bytes() == before and report.read_bytes() == before_report
    assert target.is_file() and baseline.is_file()
    write('retention-published-assets.json', dict(cleanup=cleanup, audit_assets=proofs,
        original_primary=[row.get('primary_conclusion') for row in analysis['findings']],
        analysis_sha256=sha(path), report_sha256=sha(report), asset_count=len(proofs)))


def test_saved_reservation_numbers_do_not_grant_global_capacity(tmp_path):
    manifest, request, outcome, ref = execute(tmp_path/'genuine', save=True)
    original = reduce(manifest, [ref])
    forged = copy.deepcopy(outcome)
    for container in (forged['analysis'], forged['receipt']['payload']):
        work = container['work_evidence_summary']
        for key in ('shared_prepaid_derived_bytes', 'shared_prepaid_string_bytes',
                    'shared_total_reserved_bytes', 'shared_total_string_reserved_bytes'):
            work[key] = 2**53-1
    fake_ref = _save_outcome(tmp_path/'synthetic-forged-metadata', request, forged, nullcontext, lambda: False)
    recomputed = reduce(manifest, [fake_ref])
    shared(recomputed)
    assert recomputed['findings'] == original['findings']
    assert recomputed['work_evidence_summary']['shared_prepaid_derived_bytes'] < 512*1024


def test_legacy_optional_fields_missing_remain_unrecorded(tmp_path):
    manifest, request, outcome, _ = execute(tmp_path/'before-legacy', save=True)
    legacy = copy.deepcopy(outcome)
    for container in (legacy['analysis'], legacy['receipt']['payload']):
        container.pop('analysis_depth_summary', None)
        container.pop('work_evidence_summary', None)
        document = container.get('comparison_contract', {}).get('frame_matching', {})
        document.pop('matching_audit', None)
        document.pop('empty_correspondence_reason', None)
        for row in document.get('rows', []):
            for field in OPTIONAL_ROW_FIELDS:
                row.pop(field, None)
    reference = _save_outcome(tmp_path/'legacy-codec', request, legacy, nullcontext, lambda: False)
    result = reduce(manifest, [reference])
    depth = result['analysis_depth_summary']
    assert depth['complete'] is False and depth['counts'] is None
    assert depth['unrecorded_units'] == 1
    assert depth['unit_summaries'][0]['status'] == 'not_recorded'
    assert result['findings'] == outcome['analysis']['findings']


def test_embedded_receipt_cannot_invent_downloadable_audit_asset(tmp_path):
    manifest, _, outcome = execute(tmp_path/'embedded')
    # The retained explicit embedded-receipt codec is a negative storage case;
    # business analysis is real, but no immutable file was registered.
    embedded = dict(outcome['receipt'], analysis=outcome['analysis'])
    result = reduce(manifest, [embedded])
    audit = result['comparison_contract']['frame_matching']['matching_audit']
    assert audit['eligible_units'] == 1 and audit['unavailable_units'] == 1
    assert audit['unit_refs'] == [] and audit['full_unit_audits_inline'] is False
    assert audit['mechanism_check_complete'] is None and audit['truncated'] is True


def test_audit_capacity_does_not_truncate_original_anomalous_population(tmp_path):
    target = [(1000+i, 3000+150*i, 83, 'LargeUniqueStage%03d_'%i+'X'*160) for i in range(96)]
    baseline = [(2000+i, 3000+150*i, 11, 'LargeUniqueStage%03d_'%i+'X'*160) for i in range(96)]
    _, _, outcome = execute(tmp_path/'capacity', [('t', 'target', target), ('b', 'baseline', baseline)])
    doc = matching(outcome)
    assert doc['target_jank_frames'] == 96 and len(doc['rows']) == 96
    assert sum(doc['counts'].values()) == 96
    assert doc['matching_audit']['truncated'] is True
    findings = [row for row in outcome['analysis']['findings'] if row.get('metric_kind') == 'jank'
                and row.get('scope_identity', {}).get('side') != 'baseline']
    assert len(findings) == 96
    assert all(isinstance(row.get('primary_conclusion'), dict) for row in findings)
    shared(outcome)


def test_checkpoint_integrity_and_parse_budget_never_become_success(tmp_path):
    manifest, request, outcome, ref = execute(tmp_path/'corruption', save=True)
    Path(ref['path']).write_bytes(Path(ref['path']).read_bytes()+b' ')
    with pytest.raises(native_unit.NativeUnitRejected):
        reduce(manifest, [ref])
    _, request = prepare(tmp_path/'budget')
    request['manifest']['config']['budgets']['max_events_per_trace'] = 2
    outcome = native_unit.execute(request)
    source = outcome['analysis']['sources'][0]
    assert source['status'] == 'budget_exhausted'
    assert outcome['analysis']['findings'] == []


def test_real_c_abi_precancel_returns_five_and_frees_owner(tmp_path):
    _, request = prepare(tmp_path/'cancel')
    encoded = json.dumps(request, ensure_ascii=False).encode('utf8')
    result, stop = native_unit._Result(), ctypes.c_uint32(1)
    library = native_unit.available_library()
    call = library.perfsage_execute_analysis_unit
    call.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(native_unit._Result))
    call.restype = ctypes.c_int
    try:
        code = call(encoded, len(encoded), ctypes.byref(stop), ctypes.byref(result))
        assert code == 5
        write('c-abi-cancel.json', dict(code=code, owner_present=bool(result.owner), in_flight=False))
    finally:
        if result.owner:
            free = library.perfsage_analysis_unit_result_free
            free.argtypes = (ctypes.c_void_p,); free.restype = None
            free(result.owner)


def benchmark_module():
    spec = importlib.util.spec_from_file_location('a16_independent_v01', ROOT/'scripts/workbench_benchmark.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def test_v01_exact_exception_leaves_do_not_hide_unknown_or_business_changes():
    module = benchmark_module()
    rows = [dict(path='/findings/0/source_status/diagnostics/recovery_status', before='saved', after='reused'),
            dict(path='/findings/0/source_status/diagnostics/recovery_status', before='saved', after='failed'),
            dict(path='/findings/0/primary_conclusion/name', before='old', after='new'),
            dict(path='/unrelated/source_status/diagnostics/recovery_status', before='saved', after='reused'),
            dict(path='/frame_inventory/source_fact_inventory/0/source_diagnostics/recovery_status', before='saved', after='reused')]
    classified = module.classify_native_differences('fact_restore', rows)
    assert [row['classification'] for row in classified] == [
        'cache_metadata_change', 'business_or_unclassified_change', 'business_or_unclassified_change',
        'business_or_unclassified_change', 'cache_metadata_change']
    assert len(classified) == len(rows)
    assert all(row['classification'] == 'business_or_unclassified_change'
               for row in module.classify_native_differences('checkpoint_restore', rows))
    missing = module.summarize_uss([])
    assert missing['sampled_peak_uss_bytes'] is None and missing['all_observed_samples_complete'] is None


def test_v01_new_candidate_four_actual_cache_paths_and_saved_measurements(tmp_path, exact_candidate):
    module = benchmark_module()
    result = module.run_native_benchmark(tmp_path/'fresh-benchmark', RUN/'independent-v01.json',
        native_library=exact_candidate['candidate'], sizes=(3,), trace_files=2, repeats=2,
        timeout_seconds=120, source=True)
    assert result['status'] == 'passed'
    assert len(result['measurements']) == 2 and result['candidate']['artifact_sha256'] == exact_candidate['artifact_sha256']
    for measured in result['measurements']:
        assert measured['child_exit_code'] == 0
        phases = {row['phase']: row for row in measured['trial']['phases']}
        assert set(phases) == {'cold_parse', 'fact_restore', 'checkpoint_restore', 'result_reuse'}
        assert all(row['cache_path_proven'] is True for row in phases.values())
        assert phases['cold_parse']['recovery_statuses'] == ['saved', 'saved']
        assert phases['fact_restore']['recovery_statuses'] == ['reused', 'reused']
        assert phases['checkpoint_restore']['stages']['native_execute']['calls'] == 0
        assert phases['checkpoint_restore']['stages']['global_reduce']['calls'] == 1
        assert phases['result_reuse']['stages']['native_execute']['calls'] == 0
        assert phases['result_reuse']['stages']['global_reduce']['calls'] == 0
        assert measured['trial']['native_output_differences']['checkpoint_restore'] == []
        differences = measured['trial']['native_difference_classification']['fact_restore']
        assert measured['trial']['native_output_equal'] is False
        proof = measured['trial']['native_asset_relocation_validation']['fact_restore']
        assert proof['status'] == 'verified' and len(proof['units']) == 2
        assert differences and all(row['classification'] in ('cache_metadata_change', 'asset_relocation_metadata')
                                   for row in differences)
        assert any(row['classification'] == 'asset_relocation_metadata' for row in differences)
        assert all(row['path'] in proof['allowed_paths'] for row in differences
                   if row['classification'] == 'asset_relocation_metadata')
        # Independently re-read every actual registry/object; do not trust only
        # a benchmark status string or the author's read-helper implementation.
        registry = measured['trial']['registered_references']
        for old, restored in zip(registry['cold_parse'], registry['fact_restore']):
            assert old['unit_identity'] == restored['unit_identity']
            assert old['request_identity'] == restored['request_identity']
            assert old['source_identities'] == restored['source_identities']
            pair = []
            for reference in (old, restored):
                asset_path = Path(reference['path'])
                assert asset_path.is_relative_to(tmp_path/'fresh-benchmark')
                assert sha(asset_path) == reference['sha256']
                assert json.loads(asset_path.with_suffix('.reference.json').read_text(encoding='utf8')) == reference
                saved = _load_outcome(reference)
                details = saved['analysis']['comparison_contract']['frame_matching']['matching_audit']
                assert details['unit_ref'] == reference['unit_identity']
                pair.append(saved['analysis'])
            assert [row.get('primary_conclusion') for row in pair[0]['findings']] == [
                row.get('primary_conclusion') for row in pair[1]['findings']]
            assert pair[0]['comparison_contract']['frame_matching']['counts'] == pair[1]['comparison_contract']['frame_matching']['counts']
        for row in phases.values():
            assert row['observed_metrics'] == 6 and row['sources'] == 2
            assert row['stages']['matching']['elapsed_seconds'] is None
            for call in row['call_records']:
                if 'result_path' in call:
                    assert sha(call['result_path']) == call['result_sha256']
        samples = json.loads(Path(measured['sample_path']).read_text(encoding='utf8'))
        assert module.summarize_uss(samples) == measured['worker_subtree_uss']
        assert measured['worker_subtree_uss']['sample_count'] > 0


def test_independent_budget_primitives_use_exact_new_production_objects(exact_candidate):
    primitive = exact_candidate['independent_primitives']
    assert sha(primitive['manifest']) == primitive['sha256']
    manifest = json.loads(Path(primitive['manifest']).read_text(encoding='utf8'))
    assert manifest['candidate_sha256'] == exact_candidate['artifact_sha256']
    assert manifest['candidate_build_sha256'] == exact_candidate['build_sha256']
    assert sha(primitive['executable']) == manifest['executable_sha256']
    assert sha(OUT/'shared_budget_independent.cpp') == manifest['test_source_sha256']
    assert manifest['production_objects'] and manifest['production_object_units']
    assert all(sha(path) == digest for path, digest in manifest['production_objects'].items())
    assert all(sha(path) == digest for path, digest in manifest['object_sources'].items())
    signature = manifest['test_compile_signature']
    assert '-UNDEBUG' in signature['flags'] and '-O2' in signature['flags']
    compiler = signature['tool']
    assert sha(compiler['path']) == compiler['sha256']
    dependencies = dict(signature['dependencies'])
    sources = set()
    for obj, unit in manifest['production_object_units'].items():
        assert obj in manifest['production_objects'] and obj in manifest['link_command']
        assert sha(unit['cache_manifest']) == unit['cache_manifest_sha256']
        cache = json.loads(Path(unit['cache_manifest']).read_text(encoding='utf8'))
        assert cache['object_sha256'] == manifest['production_objects'][obj]
        assert '-O3' in cache['signature']['flags']
        assert cache['signature']['flags'] == unit['compile_flags']
        assert cache['signature']['tool']['sha256'] == unit['compiler_sha256'] == compiler['sha256']
        assert sha(unit['source']) == unit['source_sha256']
        sources.add(Path(unit['source']).name)
        dependencies.update(cache['signature']['dependencies'])
    assert {'unit_work_evidence.cpp', 'unit_frame_matching.cpp', 'unit_population.cpp', 'analysis_unit.cpp'} <= sources
    assert all(sha(path) == digest for path, digest in dependencies.items())
    write('primitive-binding-verified.json', dict(production_objects=len(manifest['production_objects']),
        dependencies=len(dependencies), compiler_sha256=compiler['sha256'], native_opt='O3', test_opt='O2'))
    process = subprocess.run([primitive['executable']], capture_output=True, text=True, encoding='utf8', timeout=60)
    write('primitive-run.json', dict(exit_code=process.returncode, stdout=process.stdout, stderr=process.stderr))
    assert process.returncode == 0
    proof = json.loads(process.stdout)
    assert proof == dict(independent_budget_groups_passed=8, root_cause_cases=0, additional_queries=0)
