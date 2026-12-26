"""A frame card keeps its physical source while the chart spans the operation."""
from hashlib import sha256

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.native_execution import _request
from test_frame_matching_cross_trace import _config, _source, _trace
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history


def _overlapping_operation(tmp_path, platform, target_overlap, baseline_overlap, *, jank=40):
    sources, scopes = [], []
    expected = {}
    gesture = ('ACTION_DOWN', 'ACTION_MOVE', 'ACTION_UP')
    for side, overlap in [('target', target_overlap), ('baseline', baseline_overlap)]:
        prefix = [(i, 1 + i * .025, .008, gesture if i == 0 else ('Work',)) for i in range(80)]
        suffix = []
        for i in range(80):
            start = 6 + i * .025 + (.075 if i > jank else 0)
            cost = .075 if side == 'target' and i == jank else .008
            suffix.append((80 + i, start, cost, gesture if i == 0 else ('Work' + str(i % 7),)))
        if overlap == 'distinct':
            # Different vsync, 4 ms before the next callback, running past its start.
            prefix.append((405, 5.996, .008, ('Other',)))
        else:
            prefix.extend(suffix[:overlap])
        expected[side] = sorted({round(t * 1e6) - 900_000 for _, t, _, _ in prefix + suffix})
        for part, frames in enumerate((prefix, suffix)):
            sid = side + str(part)
            path = tmp_path / (sid + '.ftrace')
            _trace(path, frames)
            if platform == 'harmony':
                path.write_text(path.read_text().replace(
                    'Choreographer#doFrame ', 'H:ReceiveVsync name:WM_app vsyncId:'))
            sources.append(_source(sid, path, side=side, platform=platform,
                                   sha256=sha256(path.read_bytes()).hexdigest()))
            scopes.append(dict(source_id=sid, side=side, application_name='com.example.app',
                               test_case_name='case', test_case_execution_id='A', operation_index=1,
                               operation_name='swipe', start_us=900_000, end_us=9_000_000,
                               time_domain='trace'))
    return (*_project_operation(tmp_path, platform, sources, scopes), expected)


def _project_operation(tmp_path, platform, sources, scopes):
    config = _config('frame_duration')
    config['frame_platform'] = platform
    manifest = dict(run_id='overlap', config=config, sources=sources, metrics=[],
                    local_scopes=scopes, comparison_context={})
    request = _request(manifest, 'overlap', 'overlap', native_unit.implementation_identity())
    request.update(output_profile='report', final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(s, cache_directory=str(tmp_path / 'facts' / s['source_id']))
                                 for s in sources])
    result = native_unit.execute(request)
    matching = result['analysis']['comparison_contract']['frame_matching']
    analysis = prepare(result, manifest)['analysis']
    cards = [f['frame_card'] for f in analysis['findings'] if f['side'] == 'target' and f.get('frame_card')]
    return matching, analysis['drawing_series'], cards


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('target_overlap,baseline_overlap', [
    (0, 0), (1, 0), (0, 1), (1, 1), (5, 5), ('distinct', 'distinct'),
])
def test_overlap_keeps_both_normal_prefixes(tmp_path, platform, target_overlap, baseline_overlap):
    matching, series, cards, expected = _overlapping_operation(
        tmp_path, platform, target_overlap, baseline_overlap)
    # The normal-only target prefix belongs to the chart, not the search population.
    scope = matching['matching_audit']['population']['matching_feature_scope']
    prefix_count = 81 if target_overlap == 'distinct' else 80 + target_overlap
    assert scope['directory_frames'] - scope['candidate_frames'] == prefix_count
    card, = cards
    binding = card['drawing_timeline']
    lane = series[binding['series_id']]
    row, = matching['rows']
    head, = [s for s in matching['drawing_stages'] if 'target_points' in s]
    assert len(binding['positions']) == 2
    for side, at in zip(('target', 'baseline'), binding['positions']):
        ref = row[side + '_frame_ref']
        assert ref['source_id'] == side + '1'
        assert at == ref['start_ns'] // 1000 - 900_000
        assert lane[side] == head[side + '_points']
        stamps = [int(p.split(',')[0]) for p in lane[side].split(';') if p]
        assert stamps == expected[side]
        assert [p['source_id'] for p in lane['captures'][side]] == [side + '0', side + '1']
        assert [t for t, kind, *_ in lane['events'][side] if kind == 'gesture'] == [100_300, 5_100_300]
        bands = [span for interval in lane['intervals'] for span in interval[side]]
        assert all(sum(start <= t < end for start, end, *_ in bands) == 1 for t in stamps)


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_duplicate_jank_keeps_both_source_cards(tmp_path, platform):
    matching, series, cards, expected = _overlapping_operation(tmp_path, platform, 6, 6, jank=4)
    rows = {row['target_observation_id']: row for row in matching['rows']}
    assert len(cards) == 2
    assert {rows[c['frame_key']]['target_frame_ref']['source_id'] for c in cards} == {'target0', 'target1'}
    for card in cards:
        row = rows[card['frame_key']]
        binding = card['drawing_timeline']
        assert binding['positions'] == [row[side + '_frame_ref']['start_ns'] // 1000 - 900_000
                                        for side in ('target', 'baseline')]
        lane = series[binding['series_id']]
        assert [int(p.split(',')[0]) for p in lane['baseline'].split(';') if p] == expected['baseline']
        points = [p.split(',') for p in lane['target'].split(';') if p]
        assert [int(p[0]) for p in points] == expected['target']
        assert [int(p[0]) for p in points if p[2:] == ['1']] == [5_200_000]


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('declaration', ['com.example.app', 'main'])
def test_both_captures_with_jank_share_one_full_operation(tmp_path, platform, declaration):
    """Synthetic doFrame times and baseline IDs. Only the first Trace identifies the full package."""
    sources, scopes = [], []
    expected = {'target': [], 'baseline': []}
    positions = {}
    for side, counts, boundary in [('target', (774, 103), 10), ('baseline', (832, 32), 12)]:
        for part, count in enumerate(counts):
            sid = side + str(part)
            events = (11,) if part else (143, 303)
            first_id = (258500, 259943)[part] if side == 'target' else (300000, 301000)[part]
            offset = 100_000 + (boundary * 1_000_000 if part else 0)
            frames = []
            for i in range(count):
                markers = ['Tail' if part else 'Prefix']
                if not part and i == 0:
                    markers.append('notifyContentCapture(START) for {org.com.example.app/org.shared.Page}')
                if i + 1 in events:
                    markers.extend(('ACTION_DOWN', 'ACTION_MOVE', 'ACTION_UP'))
                if i in events:
                    markers.append('EndPaint' if part else 'FirstPaint' if i == 143 else 'SecondPaint')
                duration = .075 if side == 'target' and i in events else .008
                frames.append((first_id + i, .9 + offset / 1e6, duration, markers))
                positions[first_id + i] = offset
                expected[side].append(offset)
                offset += (16_000 if part else 12_500) + (75_000 if i in events else 0)
            path = tmp_path / (sid + '.ftrace')
            _trace(path, frames)
            if part:
                path.write_text(path.read_text().replace('0.900000000: sched_switch',
                                                        f'{boundary}.900000000: sched_switch'))
            sources.append(_source(sid, path, side=side, platform=platform,
                                   sha256=sha256(path.read_bytes()).hexdigest()))
            scopes.append(dict(source_id=sid, side=side, application_name=declaration,
                               test_case_name='case', test_case_execution_id='A', operation_index=1,
                               operation_name='swipe', start_us=900_000, time_domain='trace',
                               end_us=12_900_000 if side == 'target' else 13_900_000))
    matching, series, cards = _project_operation(tmp_path, platform, sources, scopes)
    rows = {row['target_observation_id']: row for row in matching['rows']}
    owners = {entry[side]['source_id']: entry[side]['application']
              for entry in matching['operation_alignment']
              for side in ('target', 'baseline') if entry.get(side)}
    for side in ('target', 'baseline'):
        assert owners[side + '0'] == ('' if declaration == 'main' else 'org.com.example.app')
        assert owners[side + '1'] == ('' if declaration == 'main' else 'com.example.app')
    pairs = {258643: (0, 300144), 258803: (0, 300304), 259954: (1, 301012)}
    assert len(cards) == 3
    assert {c['target']['vsync_id'] for c in cards} == set(pairs)
    for card in cards:
        row = rows[card['frame_key']]
        target_id = card['target']['vsync_id']
        part, baseline_id = pairs[target_id]
        assert row['target_thread_identity']['source_id'] == 'target' + str(part)
        assert row['baseline_thread_identity']['source_id'] == 'baseline' + str(part)
        assert card['baseline']['vsync_id'] == baseline_id
        assert card['drawing_timeline']['positions'] == [positions[target_id], positions[baseline_id]]
    series_id = cards[0]['drawing_timeline']['series_id']
    assert {card['drawing_timeline']['series_id'] for card in cards} == {series_id}
    lane = series[series_id]
    marked = [int(p.split(',')[0]) for p in lane['target'].split(';') if p.endswith(',1')]
    assert marked == [positions[frame_id] for frame_id in pairs]
    head, = [s for s in matching['drawing_stages'] if 'target_points' in s]
    for side, total in [('target', 877), ('baseline', 864)]:
        assert lane[side] == head[side + '_points']
        stamps = [int(p.split(',')[0]) for p in lane[side].split(';') if p]
        assert len(stamps) == total
        assert stamps == expected[side]
        assert [p['source_id'] for p in lane['captures'][side]] == [side + '0', side + '1']
