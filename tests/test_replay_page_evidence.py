"""Page observations use the production ftrace -> native report call chain."""
import pytest

from test_native_cleanup_matching_sync import execute
from test_operation_frame_owner import producer


def replay_pair(tmp_path, platform, target, baseline, **options):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    frames = producer('org.reader', platform=family)
    result = execute(tmp_path, frames, frames, selected_platform=platform, application_name='org.reader',
                     frame_cards=True, target_calls=target, baseline_calls=baseline, **options)
    rows = {r['side']: r for r in result['analysis']['user_operation_replays']}
    return rows['target'], rows['baseline']


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('windowed', [False, True])
def test_route_progress_keeps_local_clocks_and_source_lines(tmp_path, platform, windowed):
    harmony = platform == 'harmony'
    route = 'H:Router Page from NA to pages/Reader?private=1' if harmony else 'performResume:org.reader.Reader'
    name = 'Reader' if harmony else 'org.reader.Reader'
    extra = 'H:CustomNodeUpdate name:Cover id:13' if harmony else 'draw-VRI[Reader]'
    target, baseline = replay_pair(
        tmp_path, platform, [(100, route, .96, .97), (100, extra, 1.04, 1.05)],
        [(100, route, .91, .92)], windowed=windowed)
    a, b = target['page_evidence'], baseline['page_evidence']
    assert [e[2] for e in a['routes']] == [name] == [e[2] for e in b['routes']]
    assert 'private' not in str(a)
    assert a['routes'][0][3] > 0
    assert any(event[5] == a['routes'][0][3] and event[0] == 160000 for event in target['events'])
    diff = target['page_comparison']
    assert diff['status'] == 'same_route'
    assert diff['progress'] == dict(index=0, target_us=160000, baseline_us=110000)
    assert diff['peer'] == {k: baseline[k] for k in ('source_id','thread_id','start_ns','end_ns')}
    assert [a['features'][i][1] for i in diff['target_only']] == ['node_update' if harmony else 'draw']
    assert diff['baseline_only'] == []
    verdict = diff['comparability']
    assert verdict['level'] == 'partial' and verdict['reason'] == 'feature'
    assert verdict['first'] == {'target': ['features', 0]}
    assert verdict['frames']['target'][0]['relation'] == 'before'
    assert 'baseline' not in verdict['frames']
    assert 'page_comparison' not in baseline


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('case, expected', [
    ('diverged', 'different_route'), ('prefix', 'incomplete'), ('missing', 'unknown')])
def test_replay_only_compares_observed_routes(tmp_path, platform, case, expected):
    prefix = 'H:NavDestination Page from NA to pages/' if platform == 'harmony' else 'performResume:org.reader.'
    before = [(100, prefix+'Previous', .75, .76)]
    common = [] if case == 'missing' else [(100, prefix+'Home', .95, .96)]
    a = before + common
    b = before + common
    if case != 'missing':
        a.append((100, prefix+'Reader', 1.04, 1.05))
    if case == 'diverged':
        b.append((100, prefix+'Login', 1.04, 1.05))
    if platform == 'guest':
        a.append((100, 'H:Router Page from NA to pages/HostOnly', 1.07, 1.08))
    target, baseline = replay_pair(tmp_path, platform, a, b)
    for row in (target, baseline):
        evidence = row['page_evidence']
        assert 'Previous' not in str(evidence) and 'HostOnly' not in str(evidence)
    diff = target['page_comparison']
    assert diff['status'] == expected
    assert diff['comparability']['level'] == ('partial' if case == 'diverged' else 'unknown')
    assert diff.get('divergence_index') == (1 if case == 'diverged' else None)
    assert 'progress' not in diff
    assert not diff['target_only'] and not diff['baseline_only']


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_first_route_mismatch_has_no_shared_stage(tmp_path, platform):
    prefix = 'H:NavDestination Page from NA to pages/' if platform == 'harmony' else 'performResume:org.reader.'
    target, _ = replay_pair(tmp_path, platform, [(100,prefix+'News',1.21,1.22)],
                            [(100,prefix+'Detail',1.31,1.32)])
    verdict = target['page_comparison']['comparability']
    assert verdict['level'] == 'incomparable' and not verdict['stages']
    assert verdict['first'] == {side:['routes', 0] for side in ('target','baseline')}
    assert verdict['frames']['target'][0]['relation'] == 'inside'
    assert verdict['frames']['baseline'][0]['relation'] == 'after'


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_extra_resume_uses_pause_even_if_resume_is_after_jank(tmp_path, platform):
    marks = [(100,'performResume:org.reader.Home',.96,.97),
             (100,'performPause:org.reader.Home',1.215,1.22),
             (100,'performResume:org.reader.Home',1.32,1.33)]
    target, _ = replay_pair(tmp_path, platform, marks, marks[:1])
    verdict = target['page_comparison']['comparability']
    assert verdict['level'] == 'partial' and verdict['reason'] == 'resume'
    assert verdict['first'] == {'target':['lifecycle', 1]}
    assert verdict['frames']['target'][0]['relation'] == 'inside'
    assert verdict['stages'] == ['首次恢复']


def test_unpaired_operations_do_not_borrow_a_page(tmp_path):
    target, baseline = replay_pair(tmp_path, 'aosp', [(100, 'performResume:org.reader.Home', .95, .96)],
                                   [], baseline_operation='other operation')
    assert target['page_evidence']['routes']
    assert not baseline['page_evidence']['routes']
    assert 'page_comparison' not in target


def test_compare_within_the_same_route_and_common_duration(tmp_path):
    # The second capture ends earlier. A late common node must not produce
    # an unmatched finding on either side. Keep the longer tail for inspection.
    def node(name, at):
        return 100, 'H:CustomNodeUpdate name:'+name+' id:17', at, at+.001

    home = (100, 'H:Router Main Page: pages/Home', .93, .94)
    reader = (100, 'H:Router Page from Home to pages/Reader', 1.09, 1.10)
    a = [home, node('Badge', .97), reader, node('Badge', 1.13),
         node('Badge', 1.14), node('Panel', 1.51), node('Tail', 1.53)]
    b = [home, node('Badge', .98), reader, node('Panel', 1.31)]
    windows = {'target': [(1,800000,1700000)], 'baseline': [(1,800000,1500000)]}
    target, baseline = replay_pair(tmp_path, 'harmony', a, b, operation_windows=windows)
    diff = target['page_comparison']
    assert diff['status'] == 'same_route'
    assert diff['progress']['index'] == 1
    assert [r[2] for r in target['page_evidence']['features']] == ['Badge', 'Badge', 'Panel', 'Tail']
    assert [r[2] for r in baseline['page_evidence']['features']] == ['Badge', 'Panel']
    assert diff['target_outside'] == [2, 3]
    assert diff['baseline_outside'] == []
    assert diff['target_only'] == [1]
    assert diff['baseline_only'] == []


def test_load_request_does_not_confirm_a_route(tmp_path):
    load = [(100, 'H:load page: pages/Reader', .93, .94)]
    target, _ = replay_pair(tmp_path, 'harmony', load, load)
    assert not target['page_evidence']['routes']
    assert target['page_evidence']['features'][0][1:3] == ['route_load', 'Reader']
    assert target['page_comparison']['status'] == 'unknown'


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_activity_path_keeps_late_stop_and_collapses_wrapper(tmp_path, platform):
    marks = [
        (100, 'activityResume:org.reader.Home', .91, .94),
        (100, 'performResume:org.reader.Home', .92, .93),
        (100, 'performPause:org.reader.Home', .95, .96),
        (100, 'performCreate:org.reader.Reader', .97, .98),
        (100, 'performStart:org.reader.Reader', .99, 1.),
        (100, 'performResume:org.reader.Reader', 1.01, 1.02),
        (100, 'performStop:org.reader.Home', 1.03, 1.04),
        (100, 'draw-VRI[Reader]', 1.05, 1.06),
        (100, 'performPause:org.reader.Reader', 1.07, 1.08),
        (100, 'performRestart:org.reader.Home', 1.09, 1.10),
        (100, 'performResume:org.reader.Home', 1.11, 1.12)]
    target, _ = replay_pair(tmp_path, platform, marks, marks)
    page = target['page_evidence']
    assert [r[2] for r in page['routes']] == ['org.reader.Home', 'org.reader.Reader', 'org.reader.Home']
    assert [r['kind'] for r in page['transitions']] == ['first', 'switch', 'revisit']
    _, switch, again = page['transitions']
    assert (switch['from'], switch['basis'], switch['activation']) == ('org.reader.Home', 'pause', 'create')
    assert page['lifecycle'][switch['draw']][1] == 'draw'
    assert [e[1] for e in page['lifecycle'] if e[3] == switch['from_line']] == ['performPause']
    assert again['activation'] == 'restart' and again['from'] == 'org.reader.Reader'
    assert target['page_comparison']['status'] == 'same_route'


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('next_page', ['Login', 'Reader'])
def test_resume_does_not_shift_first_different_page(tmp_path, platform, next_page):
    shared = [(100,'performResume:org.reader.Home',.91,.92)]
    left = shared + [(100,'performPause:org.reader.Home',.93,.94),
                     (100,'activityResume:org.reader.Home',.95,.96),
                     (100,'performResume:org.reader.Home',.97,.98),
                     (100,'performResume:org.reader.Reader',1.01,1.02)]
    target, _ = replay_pair(tmp_path, platform, left, shared + [(100,'performResume:org.reader.'+next_page,1.03,1.04)])
    assert [e['kind'] for e in target['page_evidence']['transitions']] == ['first','resume','repeat','switch']
    diff = target['page_comparison']
    if next_page == 'Login':
        assert diff['status'] == 'different_route' and diff['divergence_kind'] == 'destination'
        assert (diff['divergence_index'],diff['baseline_divergence_index']) == (3,1)
    else:
        assert diff['status'] == 'same_route' and diff['progress']['baseline_index'] == 1


def test_recreate_same_class_keeps_creation_evidence(tmp_path):
    marks = [(100,'performResume:org.reader.Home',.91,.92),
             (100,'performPause:org.reader.Home',.93,.94),
             (100,'performDestroy:org.reader.Home',.95,.96),
             (100,'performCreate:org.reader.Home',.97,.98),
             (100,'performResume:org.reader.Home',1.01,1.02)]
    target, _ = replay_pair(tmp_path, 'guest', marks, marks[:1])
    last = target['page_evidence']['transitions'][-1]
    assert last['kind'] == 'recreate' and last['activation'] == 'create'
    assert target['page_comparison']['status'] == 'same_route'


@pytest.mark.parametrize('source,dest,expected', [
    ('Shop','books/Detail','origin'), ('Home','store/Detail','destination'), ('Home','books/Detail',None)])
def test_harmony_explicit_edge_and_private_route_identity(tmp_path, source, dest, expected):
    common = [(100,'H:Router Main Page: pages/Home',.91,.92),
              (100,'H:Navigation Main Page: pages/Root',.93,.94)]
    def path(origin, page, arg):
        return common + [(100,f'H:NavDestination Page from {origin} to {page}?token={arg}',.97,.98)]
    target, baseline = replay_pair(tmp_path, 'harmony', path('Home','books/Detail','secret'),path(source,dest,'other'))
    page = target['page_evidence']
    assert [r[2] for r in page['routes']] == ['Home','Detail']
    assert page['transitions'][1]['from'] == 'Home' and page['transitions'][1]['basis'] == 'explicit'
    assert 'secret' not in str(page) and 'books/' not in str(page)
    assert baseline['page_evidence']['transitions'][1]['from'] == source
    diff = target['page_comparison']
    assert diff['status'] == ('different_route' if expected else 'same_route')
    assert diff.get('divergence_kind') == expected
    assert diff['comparability']['reason'] == (expected or 'same')
    assert diff['comparability']['level'] == ('partial' if expected else 'candidate')
    assert diff.get('divergence_index') == (1 if expected else None)


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_component_comparison_uses_inflation_not_class_names(tmp_path, platform):
    common = [(100, 'performResume:org.reader.Reader', .95, .96),
              (100, 'org.reader.OutsideView', 1.03, 1.04),
              (100, 'inflate', 1.05, 1.16),
              (100, 'org.reader.SharedView', 1.06, 1.07)]
    target, baseline = replay_pair(
        tmp_path, platform,
        common + [(100, 'org.reader.VideoContainer', 1.08, 1.09)],
        common + [(100, 'org.reader.ImageView', 1.08, 1.09)])
    diff = target['page_comparison']
    assert diff['status'] == 'same_route'
    for side, row, label in [('target', target, 'VideoContainer'), ('baseline', baseline, 'ImageView')]:
        features = row['page_evidence']['features']
        assert [point[2] for point in features] == ['SharedView', label]
        assert diff[side+'_only'] == [1]
        assert features[1][3] > 0
