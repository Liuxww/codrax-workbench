"""Prefix pruning must retain the detector's original matching semantics."""
import pytest

from test_native_frame_report_parity import execute
from test_native_parallel_1_sources_scopes import FACT_TRACE, _source


@pytest.mark.parametrize('prefix,count', [
    ('jank_event_sync:', 1), ('JANK_EVENT_SYNC:', 1), ('jAnK_eVeNt_SyNc:', 1),
    (' jank_event_sync:', 0), ('Xjank_event_sync:', 0),
])
def test_guest_jank_detector_preserves_case_and_anchor_rules(tmp_path, prefix, count):
    trace = tmp_path / 'guest.ftrace'
    trace.write_text(FACT_TRACE.read_text(encoding='utf-8').replace('jank_event_sync:', prefix), encoding='utf-8')
    analysis = execute(tmp_path, [_source('guest-prefix', trace, platform='all')], 'guest', 'jank_event_sync')
    assert len(analysis['metrics']) == count


@pytest.mark.parametrize('prefix,count', [
    ('H:JANK_FRAME_UNFILTERED:', 1), ('JANK_FRAME_UNFILTERED:', 1),
    ('h:JANK_FRAME_UNFILTERED:', 0), ('H:jank_frame_unfiltered:', 0),
])
def test_harmony_radar_preserves_optional_wrapper_and_case(tmp_path, prefix, count):
    trace = tmp_path / 'harmony.ftrace'
    trace.write_text(FACT_TRACE.read_text(encoding='utf-8').replace('H:JANK_FRAME_UNFILTERED:', prefix), encoding='utf-8')
    analysis = execute(tmp_path, [_source('harmony-prefix', trace, platform='all')], 'harmony', 'jank_event_sync')
    assert len(analysis['metrics']) == count
