"""Compare guest and native Android drawing threads through the production ABI."""
from contextlib import nullcontext

import pytest

import test_native_cleanup_matching_sync as sync
from perfsage.vnext import completed_frames
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.frame_card_report import compose
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history
from test_operation_frame_owner import producer


PROCESS = 'org.example.viewer:canvas'
COMM = PROCESS[-15:]
PACKAGE = 'org.longname.application.viewer'


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('windowed', [False, True])
def test_guest_choice_resolves_both_scheduler_domains_and_reference(tmp_path, reverse, windowed):
    host = producer(PROCESS) + producer('org.test.local', 200, platform='harmony')
    android = producer(PROCESS, 300)
    target, baseline = (android, host) if reverse else (host, android)
    out = sync.execute(tmp_path, target, baseline, selected_platform='guest', application_name='',
                       frame_cards=True, windowed=windowed)
    domains = dict(target='aosp', baseline='guest') if reverse else dict(target='guest', baseline='aosp')
    for source in out['analysis']['sources']:
        domain = domains[source['side']]
        assert source['frame_platform'] == source['analysis_platform'] == domain
        assert source['priority_semantics'] == ('higher_number_is_higher' if domain=='guest'
                                                else 'linux_sched_lower_number_is_higher')
    _, match, ref = sync.match_for(out, 301 if reverse else 101)
    assert match['correspondence_use'] == 'matched'
    assert ref['scope']['application_environment'] == domains['baseline']
    assert {p['side']:p['platform'] for p in out['analysis']['operation_frame_profiles']} == domains


def compare(tmp_path, monkeypatch, target, baseline, *, declared=False, baseline_index=19, **events):
    request = sync._request

    def mixed_request(manifest, *args):
        manifest['config']['frame_platform_by_side'] = dict(target='guest', baseline='aosp')
        for op in manifest['local_scopes']:
            frames, index = (target, 19) if op['side'] == 'target' else (baseline, baseline_index)
            op.update(operation_index=index, operation_name=f'{index}、点击暂停',
                      application_name=frames[0][1] if declared else '')
        return request(manifest, *args)

    monkeypatch.setattr(sync, '_request', mixed_request)
    return sync.execute(tmp_path, target, baseline, frame_cards=True, **events)


@pytest.mark.parametrize('declared', [False, True])
@pytest.mark.parametrize('target,baseline,confirmed', [
    (COMM, COMM, None), (COMM, PROCESS, None), (PROCESS, COMM, None),
    (COMM, COMM, 'target'), (COMM, COMM, 'baseline'),
    (PACKAGE[-15:], PACKAGE, None), (PACKAGE, PACKAGE[-15:], None),
])
def test_guest_android_unique_process_pair(tmp_path, monkeypatch, declared, target, baseline, confirmed):
    markers = {}
    if confirmed:
        tid = 100 if confirmed == 'target' else 300
        markers[confirmed + '_calls'] = [(tid, 'startProcess:' + PROCESS, .91, .92)]
    out = compare(tmp_path, monkeypatch, producer(target), producer(baseline, 300),
                  declared=declared, **markers)
    matching, row, ref = sync.match_for(out, 101)
    assert row['correspondence_use'] == 'matched'
    assert (ref['thread_id'], ref['frame_identity']) == (300, 301)
    reverse, = matching['reverse_by_observation'].values()
    assert reverse['baseline_observation_id'] == row['target_observation_id']
    profiles = {p['side']: p for p in out['analysis']['operation_frame_profiles']}
    for side, recorded in [('target', target), ('baseline', baseline)]:
        assert profiles[side]['observed_application'] == recorded
        assert profiles[side].get('resolved_process') == (PROCESS if confirmed == side else None)


def test_guest_android_renumbered_action_keeps_unique_process_pair(tmp_path, monkeypatch):
    out = compare(tmp_path, monkeypatch, producer(COMM), producer(PROCESS, 300), baseline_index=20)
    assert sync.match_for(out, 101)[1]['correspondence_use'] == 'matched'


@pytest.mark.parametrize('reverse', [False, True])
def test_mixed_host_excludes_only_business_step_from_frame_matching(tmp_path, monkeypatch, reverse):
    request = sync._request

    def declared_platform(manifest, *args):
        for source in manifest['sources']:
            if source['side'] == ('target' if reverse else 'baseline'):
                source['trace_platform'] = 'android'
        return request(manifest, *args)

    monkeypatch.setattr(sync, '_request', declared_platform)
    host = producer('org.test.local', 200, platform='harmony') + producer(COMM)
    android = producer('org.test.local', 400) + producer(PROCESS, 300)
    target, baseline = (android, host) if reverse else (host, android)
    out = sync.execute(tmp_path, target, baseline, selected_platform='auto',
                       application_name='', frame_cards=True)
    matching, row, ref = sync.match_for(out, 301 if reverse else 101)
    assert row['correspondence_use'] == 'matched'
    assert ref['thread_id'] == (100 if reverse else 300)
    assert matching['comparable_frame_count'] == matching['excluded_frame_count'] == 1
    assert matching['comparison_exclusions'] == {'business_step_only': 1}
    assert matching['counts']['unmatched'] == matching['route_counts']['unmatched'] == 0
    assert matching['counts']['baseline_jank'] == matching['counts']['excluded'] == 1
    for finding in out['analysis']['findings']:
        if finding['thread_id'] in (300, 400) and finding.get('comparison', {}).get('frame_match'):
            assert finding['scope']['application_environment'] == 'aosp'
        if finding['thread_id'] in (200, 400):
            assert finding['comparison']['frame_match']['comparison_exclusion'] == 'business_step_only'
            assert (finding.get('frame_attribution_difference') or {}).get('status') != 'new_frame'


@pytest.mark.parametrize('case', ['target', 'baseline', 'conflict'])
def test_guest_android_ambiguous_process_stays_unmatched(tmp_path, monkeypatch, case):
    frames = dict(target=producer(COMM), baseline=producer(COMM, 300))
    if case == 'conflict':
        frames['target_calls'] = [(100, 'startProcess:' + PROCESS, .91, .92)]
        frames['baseline_calls'] = [(300, 'startProcess:net.example.viewer:canvas', .91, .92)]
    else:
        frames[case] += producer(COMM, 200, input_event=False, slow=False)
    out = compare(tmp_path, monkeypatch, **frames)
    matching, row, ref = sync.match_for(out, 101)
    reverse, = matching['reverse_by_observation'].values()
    assert row['status'] == reverse['status'] == 'unmatched'
    assert ref is None


def test_numbered_business_action_keeps_both_original_steps_without_frame_pair(tmp_path, monkeypatch):
    request = sync._request
    saved = {}

    def numbered(manifest, *args):
        for op in manifest['local_scopes']:
            index = 19 if op['side'] == 'target' else 20
            op.update(operation_index=index, operation_name=f'{index}、点击暂停')
        saved.update(request(manifest, *args))
        return saved

    monkeypatch.setattr(sync, '_request', numbered)
    app = 'org.test.local'
    out = sync.execute(tmp_path, producer(app, 200, platform='harmony'), producer(app, 400),
                       selected_platform='auto', application_name=app, frame_cards=True)
    manifest = saved['manifest']
    ref = completed_frames.save(tmp_path, saved, prepare(out, manifest), nullcontext, lambda: False)
    report = compose(manifest, [ref], 'matching-sync', saved['implementation'], cancelled=lambda: False)
    try:
        page = report if 'business_step_pairs' in report['overview'] else report['platform_reports']['harmony']
        overview = page['overview']
        pair, = overview['business_step_pairs']
        assert (pair['operation_index'], pair['atom_scene_operation']) == ('19', '19、点击暂停')
        assert (pair['peer_operation_index'], pair['peer_atom_scene_operation']) == ('20', '20、点击暂停')
        row, = overview['operation_comparison']['rows']
        assert (row['target_count'], row['baseline_count']) == (1, 1)
        assert page['frame_page_overview']['comparison_exclusions'] == {'business_step_only': 1}
        assert page['frame_page_overview']['match_ratio'] is None
    finally:
        report['findings'].close()
