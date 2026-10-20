"""Official marker boundaries remain exact when recognition avoids allocations."""
import pytest
from perfsage.platform_knowledge import OPENHARMONY_FRAME_MARKERS, frame_marker_meaning


@pytest.mark.parametrize('meaning', OPENHARMONY_FRAME_MARKERS)
@pytest.mark.parametrize('suffix,recognized', [('', True), (' arg', True), ('[arg]', True),
                                             ('Extra', False), ('\targ', False), (']', False)])
def test_marker_argument_boundaries(meaning, suffix, recognized):
    assert frame_marker_meaning('  '+meaning.marker+suffix+'  ') == (meaning if recognized else None)


@pytest.mark.parametrize('name', [None, False, 0, [], {}, 'unrelated', 'FrameNode::Render'])
def test_absent_or_unrelated_marker(name):
    assert frame_marker_meaning(name) is None
