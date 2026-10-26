"""Window resource cards consume saved selected-frame measurements only."""
from copy import deepcopy
import pytest

from perfsage.vnext.window_report import _window_resource_previews,build_fence_window_payload
from test_window_report_profile import window


def sample():
    frame=dict(thread_id=7,start_ns=100,end_ns=200,name='doFrame')
    resource=dict(schema='native-resource-measurements/1',units=dict(median_cpu_frequency='kHz'),
        coverage=dict(median_cpu_frequency=dict(complete=True,status='complete')),
        summary=dict(median_cpu_frequency=558000))
    detail=dict(frame,source_id='source',observation_id='sample',
        resource_context=dict(resource_measurements=resource))
    return dict(window=dict(application_name='app'),status='analyzed',
        frame_decision=dict(kind='long_frame',representative=frame),details=[detail])


def test_selected_frame_resources_do_not_require_operation_or_baseline():
    row=sample();before=deepcopy(row)
    html=_window_resource_previews([row,row])['app']
    assert '0.558' in html and 'GHz' in html and '帧内 CPU 频率中位数' in html
    assert '1/1 · 0/0' in html and '不可比较' in html
    assert '已选帧保存测量区间' in html
    assert row==before


@pytest.mark.parametrize('mutation',['short','failed','foreign_frame','missing_resource'])
def test_unselected_or_missing_measurement_never_reuses_other_details(mutation):
    row=sample()
    if mutation=='short':row['frame_decision']['kind']='short_frames'
    if mutation=='failed':row['status']='failed'
    if mutation=='foreign_frame':row['details'][0]['thread_id']=8
    if mutation=='missing_resource':row['details'][0].pop('resource_context')
    html=_window_resource_previews([row])['app']
    assert '当前窗口未保存' in html and '0.558' not in html


def test_partial_frequency_remains_unknown():
    row=sample();row['details'][0]['resource_context']['resource_measurements']['coverage'][
        'median_cpu_frequency']=dict(complete=False,status='partial')
    html=_window_resource_previews([row])['app']
    assert '覆盖不完整' in html and '0.558' not in html


def test_window_payload_explains_absent_samples():
    result=dict(kind='fence-gap',schema='native-analysis-unit-analysis/1',trace_count=1,windows=[window(2)])
    view=build_fence_window_payload(result)
    assert '当前窗口未保存' in view['application_resource_previews']['app']
