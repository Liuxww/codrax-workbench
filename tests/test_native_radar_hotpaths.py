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


def test_custom_marker_is_not_filtered_by_radar_prefix(tmp_path):
    import hashlib
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config

    trace=tmp_path/'custom.ftrace'
    trace.write_text(
        'com.example.app-100 (100) [000] .... 1.000000000: print: B|100|BusinessWork\n'
        'com.example.app-100 (100) [000] .... 1.080000000: print: E\n',encoding='utf8')
    source=_source('custom-marker',trace,sha256=hashlib.sha256(trace.read_bytes()).hexdigest())
    config=_config('trace_marker')
    config['jank_detection']['marker']=dict(name='BusinessWork',match='exact',rule='occurrence')
    manifest=dict(run_id='custom-marker',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'custom-marker','custom-marker',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    metric,=native_unit.execute(request)['analysis']['metrics']
    assert metric['scope']['detector']=='trace_marker'
    assert metric['scope']['marker_name']=='BusinessWork'
    assert metric['duration_ns']==80_000_000
