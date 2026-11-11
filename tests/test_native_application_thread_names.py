"""Application thread admission through the production native unit."""
import pytest

from test_native_unit_sources_production import TRACE, execute


@pytest.mark.parametrize('name,expected', [
    ('.ugc.aweme.lite', True),
    ('Lynx_TASM', False),
    ('Animator-Render', False),
    ('android.anim', False),
])
def test_package_suffix_and_worker_admission(tmp_path, name, expected):
    analysis = execute(tmp_path, TRACE.replace('com.demo.app', name))['analysis']
    assert analysis['status'] == 'succeeded'
    frames = [row for row in analysis['metrics']
              if row['scope'].get('detector') == 'frame_duration']
    assert bool(frames) is expected
