from copy import deepcopy

import pytest

from perfsage.vnext.supply_preview_projection import project_supply_bands


def sample():
    intervals=[]
    for a,b,cpu,ratio in [(0,200000,0,.8),(200000,1000000,0,.2),
                         (1000000,1200000,1,.6),(1200000,2000000,1,.4),(3000000,4000000,1,1.)]:
        intervals.append(dict(start_ns=a,end_ns=b,cpu=cpu,frequency=ratio*2000000,
            reference_frequency=2000000,compute_scale=1.,compute_ratio=ratio))
    finding=dict(source_id='A',thread_id=10,start_ns=0,end_ns=5000000,
        native_frame_work_facts=dict(resource_context=dict(frequency_supply=dict(
            schema='cpu-frequency-supply/1',intervals=intervals))))
    chart=dict(source_id='A',start_ns=0,duration_ms=5,tracks=[dict(thread_key='10',kind='state',events=[
        dict(name='Running',start_ms=0,end_ms=2),dict(name='Sleep',start_ms=2,end_ms=3),
        dict(name='Running',start_ms=3,end_ms=5)])])
    causes=[dict(root_cause_id='cpu_supply',status='supported',rank=1,impact_duration_ns=1240000)]
    return chart,finding,causes


def test_short_frequency_changes_merge_without_crossing_cpu_or_wait():
    chart,finding,causes=sample();before=deepcopy((chart,finding,causes))
    result=project_supply_bands(chart,finding,causes);band=result['supply_bands'][0]
    assert [(s['start_ms'],s['end_ms'],s['cpu']) for s in band['segments']]==[(0,1,0),(1,2,1),(3,4,1)]
    assert [s['samples'] for s in band['segments']]==[2,2,1]
    assert [s['compute_ratio'] for s in band['segments']]==pytest.approx([.32,.44,1])
    assert sum(s['estimated_impact_ms'] for s in band['segments'])==pytest.approx(1.24)
    assert band['segments'][0]['min_frequency']==400000
    assert band['segments'][0]['max_frequency']==1600000
    assert band['unknown']==[dict(start_ms=4,end_ms=5)]
    assert (chart,finding,causes)==before
    assert project_supply_bands(result,finding,causes)==result


@pytest.mark.parametrize('change',['source','no_cause','candidate','legacy','overlap'])
def test_no_unproved_or_ambiguous_band(change):
    chart,finding,causes=sample()
    if change=='source':chart['source_id']='B'
    if change=='no_cause':causes=[]
    if change=='candidate':causes[0]['status']='candidate'
    if change=='legacy':finding['native_frame_work_facts']={}
    if change=='overlap':finding['native_frame_work_facts']['resource_context']['frequency_supply']['intervals'][1]['start_ns']=1
    assert project_supply_bands(chart,finding,causes) is chart


def test_submillisecond_cpu_change_is_preserved_and_unknown_is_not_zero():
    chart,finding,causes=sample();rows=finding['native_frame_work_facts']['resource_context']['frequency_supply']['intervals']
    rows[1]['cpu']=2
    rows[3]['compute_ratio']=float('nan')
    band=project_supply_bands(chart,finding,causes)['supply_bands'][0]
    assert [(s['cpu'],s['samples']) for s in band['segments']][:2]==[(0,1),(2,1)]
    assert dict(start_ms=1.2,end_ms=2) in band['unknown']
    assert all(s['compute_ratio']>0 for s in band['segments'])


def test_long_chart_uses_pixel_resolution_and_keeps_root_total():
    chart,finding,causes=sample();chart['duration_ms']=2000
    band=project_supply_bands(chart,finding,causes)['supply_bands'][0]
    assert band['aggregation_ms']>=2000/920
    assert band['total_impact_ms']==1.24


def test_clipped_chart_does_not_shift_supply_to_wrong_time():
    chart,finding,causes=sample();chart.update(start_ns=250000,duration_ms=.5)
    band=project_supply_bands(chart,finding,causes)['supply_bands'][0]
    assert len(band['segments'])==1
    assert band['segments'][0]['start_ms']==0 and band['segments'][0]['end_ms']==.5
    assert band['segments'][0]['frequency']==400000
