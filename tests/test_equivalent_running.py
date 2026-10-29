"""Capacity normalization uses the native supply integration, not raw Running."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_cpu_frequency_domains import _trace
from test_native_parallel_1_sources_scopes import _config,_source


@pytest.mark.parametrize('missing_frequency',[False,True])
def test_native_equivalent_time_for_consumed_runnable_competitor(tmp_path,missing_frequency):
    path=tmp_path/'normalized.ftrace';_trace(path,rise=False,cap=1000000)
    text=path.read_text(encoding='utf-8').replace('prev_state=S ==> next_comm=worker','prev_state=R ==> next_comm=worker')
    if missing_frequency:text=''.join(line for line in text.splitlines(True) if 'cpu_frequency:' not in line)
    path.write_text(text,encoding='utf-8')
    source=_source('normalized',path,platform='aosp',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='normalized',config=_config(),sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'normalized','normalized',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    finding=native_unit.execute(request)['analysis']['findings'][0]
    context=finding['native_frame_work_facts']['resource_context']
    assert 'top_running_threads' not in context
    assert 'max_observed_cpu_frequency' not in context
    for key in ('runnable_running_threads',):
        worker=next(row for row in context[key] if row['thread_id']==200)
        assert worker['running_ns']==50000000
        if missing_frequency:
            assert worker['equivalent_running_ns'] is None
            assert worker['equivalent_running_status']=='unavailable'
        else:
            assert worker['equivalent_running_ns']==pytest.approx(11111667,abs=2)
            assert worker['equivalent_running_status']=='complete'


def test_report_projects_only_saved_equivalent_measurements():
    from perfsage.vnext.legacy_report_adapter import _runnable_high_load_threads
    rows=[dict(thread_id=1,thread_name='worker',running_ns=10000000,equivalent_running_ns=2000000),
          dict(thread_id=2,thread_name='unknown',running_ns=9000000),
          dict(thread_id=3,thread_name='invalid',running_ns=8000000,equivalent_running_ns=float('nan'))]
    projected=_runnable_high_load_threads(dict(priority_detail=dict(competitors=rows)))
    assert projected[0]['running_time']==10 and projected[0]['cpu_load']==2
    assert 'cpu_load' not in projected[1] and 'cpu_load' not in projected[2]
