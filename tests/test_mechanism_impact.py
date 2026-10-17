import pytest
from perfsage.analysis.mechanisms import frame_mechanism_hypotheses,interval_image_work_hypotheses
from perfsage.analysis.explanations import investigate
from test_vnext_frame_mechanisms import _finding,_function
from test_deterministic_explanations import fixture,finding,MS


@pytest.mark.parametrize('name',['decodeBitmap a.jpg','JitCompile','compileShader'])
def test_small_mechanism_does_not_fill_frame_root_slot(name):
    row=_finding('android',[_function(name,MS,5*MS)])
    before=list(row['hypotheses'])
    assert frame_mechanism_hypotheses(row)==[]
    assert row['hypotheses']==before


def test_interval_decode_requires_absolute_and_relative_impact():
    row=_finding('android',[_function('decodeBitmap a.jpg',0,4*MS)])
    row['thread_id']=10
    assert interval_image_work_hypotheses(row)==[]
    row['result']['functions'][0]['end_ns']=7*MS
    assert interval_image_work_hypotheses(row)[0]['root_cause']=='图片解码'
    row['end_ns']=100*MS
    assert interval_image_work_hypotheses(row)==[]
    assert interval_image_work_hypotheses(row,{'mechanism_min_impact_ratio':.05})==[]  # Unified 10% admission cannot be weakened per producer.
    row['end_ns']=10*MS;row['result']['functions'][0]['end_ns']=2*MS
    assert interval_image_work_hypotheses(row)==[]  # codec's existing 3ms floor


def test_shared_investigation_filters_small_mechanism_and_keeps_audit():
    _,_,raw=fixture('JSON.parse','running')
    raw['functions']['10'][0]['end_ns']=MS
    output=investigate(finding(raw))
    assert not any(row['root_cause_id']=='json_parse' for row in output['causes'])
    audit=next(row for row in output['diagnostics'] if row.get('root_cause_id')=='json_parse')
    assert audit['impact_duration_ms']==1 and audit['required_impact_ms']==2
