"""Startup exercises the shared native work and scheduler investigation."""
import hashlib,json
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import mode_result
from perfsage.startup_report import render_startup_report,_causal_detail_markup
from test_native_parallel_1_sources_scopes import _config,_source,_execute
from test_native_startup_impact_policy import workload
from test_native_startup_report_contract import saved_result
from copy import deepcopy

FIXTURES=Path(__file__).parent/'fixtures/donghu_root_cause_branches'


@pytest.mark.parametrize('parent_ns',[66_181_000,500_000_000])
def test_native_startup_retains_leaf_work_and_recorded_ancestry(tmp_path,parent_ns):
    path=workload(tmp_path/'nested.ftrace',675_139_000,parent_ns)
    text=path.read_text(encoding='utf-8')
    text+='com.example.app-100 (100) [000] .... 1.011000000: print: B|100|InitPhase\n'
    text+='com.example.app-100 (100) [000] .... 1.015000000: print: B|100|BusinessLeaf\n'
    text+='com.example.app-100 (100) [000] .... 1.065000000: print: E\n'
    text+='com.example.app-100 (100) [000] .... 1.075000000: print: E\n'
    lines=text.splitlines(True);lines.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    path.write_text(''.join(lines),encoding='utf-8')
    outcome=_execute(tmp_path,[_source('nested',path)],kind='startup')
    finding=outcome['analysis']['startup_calculations']['findings'][0]
    primary=finding['primary_conclusion']
    assert primary['status']=='supported'
    work=primary['function_detail']['workload_details']
    leaf=next(item for item in work if item['name']=='BusinessLeaf')
    assert leaf['exclusive_running_ns']==50_000_000
    assert leaf['work_kind']=='recorded_leaf'
    assert leaf['path']==['makeApplication','InitPhase','BusinessLeaf']
    assert leaf['path_complete'] is True
    assert len(leaf['source_call_ids'])==1
    assert len(work)<=5
    if parent_ns<100_000_000:assert primary['function']=='BusinessLeaf'
    else:
        assert primary['function']=='makeApplication'
        own=next(item for item in work if item['name']=='makeApplication')
        assert own['work_kind']=='residual_self'
        assert own['exclusive_running_ns']==parent_ns-64_000_000
    html=render_startup_report(mode_result(outcome['analysis'],{},'startup'))
    assert '调用下钻与独占负载' in html and 'BusinessLeaf' in html


def branch(tmp_path,name):
    manifest=json.loads((FIXTURES/'manifest.json').read_text(encoding='utf-8'))
    row=next(item for item in manifest['records'] if item['name']==name)
    path=tmp_path/row['path']
    fixture=(FIXTURES/row['path']).read_bytes()
    header,separator,events=fixture.partition(b'\n')
    # Keep the frozen fixture's provenance and event line numbers.
    if header.startswith(b'# PerfSage branch fixture derived from ') and separator:
        fixture=b'# tracer: nop\n'+events
    path.write_bytes(fixture)
    source=_source(name,path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['analysis_policy'].update(manifest['analysis_policy'])
    config['analysis_policy']['aosp_low_priority_threshold']=100
    scope=dict(source_id=name,kind='startup',thread_id=row['thread_id'],
        start_ns=row['start_time_us']*1000,end_ns=row['end_time_us']*1000,
        first_frame_us=row['end_time_us'],application_name='app-main')
    request=_request(dict(run_id='deep-startup',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={}),
        'deep-startup','deep-startup',native_unit.implementation_identity(),kind='startup',rows=[scope])
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return native_unit.execute(request),row


@pytest.mark.parametrize('name',['runnable_priority','d_lock','io_file','sleep_direct_high_load',
    'sleep_indirect_exclusive','sleep_io','sleep_lock','sleep_priority'])
def test_startup_uses_full_shared_scheduler_and_blocker_investigation(tmp_path,name):
    outcome,expected=branch(tmp_path,name)
    finding=outcome['analysis']['startup_calculations']['findings'][0]
    primary=finding['primary_conclusion']
    assert primary['status']=='supported'
    assert primary['mechanism']==expected['expected_mechanism']
    assert finding['query_profile']=='all' and finding['analysis_depth']=='deep'
    current=primary
    while (current.get('sleep_detail') or {}).get('root_cause'):
        detail=current['sleep_detail']
        assert detail['blocker_thread_id']>0 and detail['contribution_ns']>0
        current=detail['root_cause']
    markup=_causal_detail_markup(primary)
    if name=='sleep_priority':
        # The frozen branch records the worker's own diagnosis. The parent
        # additionally compares the two scheduler priorities on this wait.
        assert current['mechanism']=='priority_inversion' and current['status']=='supported'
        relation=current['priority_relation']
        assert relation['applied'] and relation['blocker_lower_priority']
        assert (relation['waiting_priority'],relation['blocker_priority'])==(80,130)
        assert relation['impact_ns']==primary['impact_duration_ns']==108_900_000
        assert '优先级反转' in markup and '阻塞线程自身优先级不足' in markup
        assert '等待线程优先级 80' in markup and '阻塞线程优先级 130' in markup
        assert markup.count('cpu-hog')==1
        current=current['local_root_cause']
        assert current['impact_duration_ns']==108_900_000
        assert current['priority_detail']['competitors'][0]['thread_id']==45003
    if expected['expected_nested_mechanism']:
        assert current['mechanism']==expected['expected_nested_mechanism']
        assert current['status']=='supported'
    if current['mechanism']=='function_load':
        assert current['function_detail']['workload_details']
        assert '调用下钻与独占负载' in markup
    if current['mechanism'] in ('priority_insufficiency','cpu_scheduling_delay'):
        assert current['priority_detail']['competitors']
        assert 'Runnable 优先级与 CPU 调度' in markup
    if current['mechanism']=='lock_contention':
        assert current['wait_detail']['caller']
        assert '锁／D 状态证据' in markup
    if current['mechanism']=='io_blocking':
        assert current['io_detail']
        assert 'IO 对象与等待' in markup


def test_async_span_cannot_be_promoted_to_leaf_cpu_work(tmp_path):
    path=workload(tmp_path/'async.ftrace',675_139_000,66_181_000)
    text=path.read_text(encoding='utf-8')
    text+='com.example.app-100 (100) [000] .... 1.015000000: print: S|100|AsyncLeaf|9\n'
    text+='com.example.app-100 (100) [000] .... 1.065000000: print: F|100|AsyncLeaf|9\n'
    lines=text.splitlines(True);lines.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    path.write_text(''.join(lines),encoding='utf-8')
    finding=_execute(tmp_path,[_source('async',path)],kind='startup')['analysis']['startup_calculations']['findings'][0]
    assert finding['primary_conclusion']['function']=='makeApplication'
    assert all(item['name']!='AsyncLeaf' for item in finding['primary_conclusion']['function_detail']['workload_details'])


def test_saved_details_are_escaped_read_only_and_preserve_primary(monkeypatch):
    result=saved_result();primary=result['findings'][0]['primary_conclusion']
    primary['function_detail']['workload_details']=[dict(name='<script>',path=['measure','<script>'],
        work_kind='recorded_leaf',exclusive_running_ns=20_000_000,inclusive_running_ns=20_000_000,calls=1)]
    before=deepcopy(result)
    monkeypatch.setattr(native_unit,'execute',lambda *a,**k:pytest.fail('saved report must not investigate'))
    html=render_startup_report(result)
    assert 'measure高负载' in html and '调用下钻与独占负载' in html
    assert '&lt;script&gt;' in html
    assert result==before
