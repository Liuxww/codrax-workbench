"""Public native timeline, frame-preserving replay and provider-free handoff."""
import pytest

from test_operation_timeline import scan
from test_replay_page_evidence import replay_pair


@pytest.mark.parametrize('platform', ['android', 'guest'])
def test_public_page_grammar_and_worker_roles(tmp_path, platform):
    rows = [(1, 100, 20, 'performResume:org.sample/.Main'),
            (4, 111, 20, 'org.sample.ReaderTabLayout'),
            (6, 100, 20, 'Lorg/sample/LoadComponent$onPageSelectedOrStateChange$1;'),
            (8, 100, 20, 'ViewPager2#onPageSelected(2)'),
            (10, 100, 20, 'TabLayout#onTabSelected:3'),
            (12, 100, 20, 'org.sample.BookFragment#onResume'),
            (14, 100, 20, 'BookFragment#onHiddenChanged(true)'),
            (16, 100, 20, 'BookFragment#setUserVisibleHint:false'),
            (18, 100, 20, 'NavController#onDestinationChanged:Reader'),
            (20, 100, 20, 'FragmentTransaction#replace:BooksFragment'),
            (22, 100, 20, 'ViewPager#setCurrentItem:4'),
            (24, 111, 20, 'BookComponent#preload'),
            (26, 111, 90, 'org.foreign.OtherLayout'),
            (28, 100, 20, 'JIT ViewPager#onPageSelected:1'),
            (30, 100, 20, 'ViewPager#onPageSelected:2garbage'),
            (32, 100, 20, 'H:Router Main Page: pages/HostOnly'),
            (34, 100, 20, 'draw-VRI[private title]'),
            (36, 111, 20, 'MediaCodec::renderOutputBufferAndRelease#native')]
    result = scan(tmp_path, rows, platform=platform, owners={platform: 20})
    points = result['page_observations']
    assert [p[1] for p in points] == [
        'performResume', 'component_type', 'class_descriptor', 'page_selected', 'tab_selected',
        'fragment_onResume', 'fragment_hidden_changed', 'fragment_visible_hint', 'destination_changed',
        'fragment_request', 'selection_request', 'preload_call', 'draw']
    assert points[0][2] == 'org.sample.Main'
    assert points[1][:6] == [4000, 'component_type', 'ReaderTabLayout', 3, platform, 20]
    assert points[1][7:10] == [111, 'other', 5000]
    assert points[2][8] == 'drawing' and '$onPageSelected' in points[2][2]
    assert points[3][10]['position'] == 2 and points[6][10]['state'] == 'true'
    assert 'private title' not in str(result)
    assert result['media_tracks'][0][:2] == ['video_render', 111]
    assert not any(a['kind'] in ('class_descriptor', 'selection_request', 'component_type')
                   for a in result['anchors'])


@pytest.mark.parametrize('layer', ['harmony', 'host'])
def test_navigation_is_scoped_and_independent_of_replay_switch(tmp_path, layer):
    names = ['Router Page from NA to pages/Home?secret=1', 'onWindowStageCreate',
             'CallObjectMethod:onWindowStageCreate',
             'Navigation Main Page: pages/Root', 'NavDestination Page from Root to pages/Book',
             'NavDestinationOnShown:Book', 'onPageShow', 'onPageHide', 'NavDestinationOnHidden:Book',
             'loadContent:pages/Reader?secret=2', 'Router Page from NA to |M1',
             'CustomNodeUpdate name:Cover,id:17', 'FrameNode[Text][id:17][parentId:1]::RenderTask']
    marks = [(1+3*i, 100, 10, 'H:'+n) for i,n in enumerate(names)]
    if layer == 'host':
        marks.extend([(44, 100, 20, 'performResume:org.sample.Main'),
                      (46, 100, 20, 'H:Router Main Page: pages/ConflictingPid')])
    result = scan(tmp_path, marks, platform='guest' if layer=='host' else layer,
                  owners={layer:10, 'guest':20})
    points = [p for p in result['page_observations'] if p[4] == layer]
    assert [p[1] for p in points] == [
        'router_page','onWindowStageCreate','onWindowStageCreate','navigation_main','nav_destination',
        'destination_shown','page_show','page_hide','destination_hidden','content_request',
        'unnamed_route','node_update','render_task']
    assert points[1][3] != points[2][3]
    assert points[4][10]['from'] == 'Root'
    assert points[-1][10]['node_id'] == 17
    assert 'secret' not in str(result) and 'ConflictingPid' not in str(result)
    if layer == 'host':
        assert result['page_observations'][-1][4] == 'guest'


@pytest.mark.parametrize('platform', ['guest', 'aosp', 'harmony'])
@pytest.mark.parametrize('windowed', [False, True])
def test_new_observations_keep_routes_and_all_frames(tmp_path, platform, windowed):
    oh = platform == 'harmony'
    route = 'H:Router Main Page: pages/Home' if oh else 'performResume:org.reader.Home'
    new = 'H:NavDestinationOnShown:Shelf' if oh else 'Lorg/reader/Shelf$onPageSelected$1;'
    marks = [(100,route,.94,.95)]
    target, baseline = replay_pair(tmp_path, platform, marks+[(100,new,1.21,1.211)], marks, windowed=windowed)
    page = target['page_evidence']
    assert page['routes'] == baseline['page_evidence']['routes']
    assert not target['page_comparison']['target_only']
    assert target['analysis_frames'] == baseline['analysis_frames']
    assert target['analysis_frames']
