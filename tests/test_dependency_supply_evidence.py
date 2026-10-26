"""Dependency frequency witnesses explain waits and mark the worker supply."""
from test_native_frame_report_parity import joint_trace, execute
from test_native_parallel_1_sources_scopes import _source
from perfsage.vnext.supply_preview_projection import project_supply_bands
import pytest


@pytest.mark.parametrize('rise',[False,True])
def test_dependency_cap_is_saved_as_wait_evidence(tmp_path, monkeypatch,rise):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    path = joint_trace(tmp_path / 'dependency.ftrace', render_name='worker', render_identity=99)
    text = path.read_text('utf8').replace('shader_compile', 'workerWork')
    text = (
        'worker-101 (100) [000] .... 0.500000000: cpu_frequency: state=3000000 cpu_id=0\n'
        'worker-101 (100) [000] .... 0.600000000: cpu_frequency: state=1000000 cpu_id=0\n'
        'worker-101 (100) [000] .... 0.700000000: cpu_frequency_limits: min=300000 max=1000000 cpu_id=0\n'
        + text +
        'worker-101 (100) [000] .... 1.300000000: cpu_frequency: state=3000000 cpu_id=0\n')
    if rise:
        text += 'worker-101 (100) [000] .... 1.050000000: cpu_frequency_limits: min=300000 max=3000000 cpu_id=0\n'
        text += 'worker-101 (100) [000] .... 1.070000000: cpu_frequency: state=3000000 cpu_id=0\n'
    path.write_text(''.join(sorted(text.splitlines(keepends=True),
        key=lambda line:float(line.split('.... ')[1].split(':')[0]))),encoding='utf8')
    finding = execute(tmp_path, [_source('dependency', path)], 'aosp')['findings'][0]
    assert not any(row.get('root_cause') == '依赖线程限频' or
                   (row['root_cause_id'].endswith('resource_frequency_cap') and row.get('investigation_parent'))
                   for row in finding['native_frame_explanations'])
    evidence = finding['dependency_supply_evidence']
    cap = next(row for row in evidence if row['thread_id'] == 101 and
               row['root_cause_id'] == 'resource_frequency_cap')
    assert cap['investigation_detail']['intervals']
    assert all(1_011_000_000 <= row['start_ns'] < row['end_ns'] <= 1_090_000_000
               for row in cap['investigation_detail']['intervals'])
    chart = dict(source_id=finding['source_id'], start_ns=1_000_000_000,
                 duration_ms=100, tracks=[])
    bands = project_supply_bands(chart, finding, [])['supply_bands']
    worker = [row for row in bands if row['thread_id'] == 101]
    assert any(row.get('label') == '限频' for row in worker)
    assert any(row.get('label') in ('阻塞链算力供给','阻塞链供给不足') for row in worker)
    cap_band = next(row for row in worker if row.get('label') == '限频')
    assert all(11 <= row['start_ms'] < row['end_ms'] <= 90
               for row in cap_band['segments'])
    assert cap_band['rank'] == 1
    if rise:
        ramp=next(row for row in worker if row.get('label')=='提频慢')
        assert ramp['rank']==1
        assert all(50<=row['start_ms']<row['end_ms']<=70 for row in ramp['segments'])
    assert finding['primary_conclusion']['dependency_supply_evidence']
    assert finding['hypotheses'][0] == finding['primary_conclusion']
    from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
    assert '限频' in _hypothesis_detail(finding['primary_conclusion'])
