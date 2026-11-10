"""Dependency frequency witnesses explain waits and mark the worker supply."""
import hashlib
import re
from test_native_frame_report_parity import joint_trace
from test_native_parallel_1_sources_scopes import _source,_config
from test_sys_native_facts import capture
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.supply_preview_projection import project_supply_bands
import pytest


@pytest.mark.parametrize('rise',[False,True])
@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
def test_dependency_cap_is_saved_as_wait_evidence(tmp_path, monkeypatch,rise,format,window):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    path = joint_trace(tmp_path / 'dependency.ftrace', render_name='worker', render_identity=99)
    text = path.read_text('utf8').replace('shader_compile', 'workerWork')
    text = (
        'worker-101 (100) [000] .... 0.500000000: cpu_frequency: state=3000000 cpu_id=0\n'
        'worker-101 (100) [000] .... 0.600000000: cpu_frequency: state=1000000 cpu_id=0\n'
        'worker-101 (100) [000] .... 0.700000000: cpu_frequency_limits: min=300000 max=1000000 cpu_id=0\n'
        'com.example.app-100 (100) [000] .... 0.998000000: print: B|100|Choreographer#doFrame 41\n'
        'com.example.app-100 (100) [000] .... 0.999000000: print: E\n'
        + text +
        'worker-101 (100) [000] .... 1.300000000: cpu_frequency: state=3000000 cpu_id=0\n')
    if rise:
        text += 'worker-101 (100) [000] .... 1.050000000: cpu_frequency_limits: min=300000 max=3000000 cpu_id=0\n'
        text += 'worker-101 (100) [000] .... 1.070000000: cpu_frequency: state=3000000 cpu_id=0\n'
    path.write_text(''.join(sorted(text.splitlines(keepends=True),
        key=lambda line:float(line.split('.... ')[1].split(':')[0]))),encoding='utf8')
    if format=='openharmony_sys':
        events=[]
        for line in path.read_text(encoding='utf8').splitlines():
            tid,stamp,kind,body=re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)',line).groups()
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            events.append((round(float(stamp)*1e9),kind,int(tid),fields))
        path=capture(tmp_path/'dependency.sys',events,names={100:'com.example.app',101:'worker'},processes={100:100,101:100})
    source=_source('dependency',path,format=format,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='aosp'
    manifest=dict(run_id='dependency',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'dependency','dependency',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    outcome=native_unit.execute(request)
    finding=next(f for f in outcome['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    assert not any(row.get('root_cause') == '依赖线程限频' or
                   (row['root_cause_id'].endswith('resource_frequency_cap') and row.get('investigation_parent'))
                   for row in finding['native_frame_explanations'])
    evidence = finding['dependency_supply_evidence']
    cap = next(row for row in evidence if row['thread_id'] == 101 and
               row['root_cause_id'] == 'resource_frequency_cap')
    assert cap['investigation_detail']['intervals']
    # The SYS fixture's page base is part of its native clock domain.
    origin=2_000_000_000 if format=='openharmony_sys' else 1_000_000_000
    assert all(origin+11_000_000 <= row['start_ns'] < row['end_ns'] <= origin+90_000_000
               for row in cap['investigation_detail']['intervals']),cap['investigation_detail']['intervals']
    chart = dict(source_id=finding['source_id'], start_ns=origin,
                 duration_ms=100, tracks=[])
    assert project_supply_bands(chart, finding, []) is chart
    bands = project_supply_bands(chart, finding,
        [dict(rank=1,state_hypothesis=finding['primary_conclusion'])])['supply_bands']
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
    card=next(f['frame_card'] for f in prepare(outcome,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    assert any(b.get('label')=='限频' for b in card['trace_evidence']['target'].get('supply_bands',[]))
    from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
    assert '限频' in _hypothesis_detail(finding['primary_conclusion'])
