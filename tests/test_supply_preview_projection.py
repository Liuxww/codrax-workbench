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


def test_blocker_supply_uses_owning_wait_rank():
    chart,finding,_=sample()
    resource=deepcopy(finding['native_frame_work_facts']['resource_context'])
    root=dict(mechanism='cpu_supply',status='supported',impact_duration_ns=250_000)
    worker=dict(thread_id=20,start_ns=0,end_ns=5_000_000,primary_conclusion=root,resource_context=resource)
    finding['sleep_investigation']=dict(top_blocker=dict(thread_id=20,result=worker),
        blocker_ranking=[dict(thread_id=20,contribution_ns=4_000_000)])
    causes=[dict(rank=3,state_hypothesis=dict(mechanism='sleep_dependency',
        sleep_detail=dict(blocker_thread_id=20,root_cause=root)))]
    band=project_supply_bands(chart,finding,causes)['supply_bands'][0]
    assert band['thread_id']==20 and band['rank']==3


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


def test_other_thread_cause_cannot_label_main_thread_supply():
    chart,finding,causes=sample()
    causes[0]['state_hypothesis']=dict(thread_id=20)
    assert project_supply_bands(chart,finding,causes) is chart


def test_joint_verdict_thread_overrides_owning_main_scope_identity():
    chart,finding,causes=sample()
    causes[0]['state_hypothesis']=dict(thread_id=20,scope_identity=dict(thread_id=10))
    assert project_supply_bands(chart,finding,causes) is chart


def test_foreign_saved_supply_cause_cannot_bind_same_numbered_thread():
    chart,finding,causes=sample()
    causes[0]['state_hypothesis']=dict(thread_id=10,source_id='B')
    assert project_supply_bands(chart,finding,causes) is chart


def test_main_render_and_confirmed_blocker_use_their_saved_frequency_witnesses():
    chart,finding,causes=sample()
    component=deepcopy(finding);component['thread_id']=20
    finding['frame_components']=[dict(thread_id=20,finding=component)]
    causes.append(dict(causes[0],thread_id=20,rank=2,impact_duration_ns=500_000))
    root=dict(mechanism='cpu_supply',status='supported',impact_duration_ns=250_000)
    blocker=dict(thread_id=30,start_ns=0,end_ns=5_000_000,primary_conclusion=root,
        resource_context=deepcopy(finding['native_frame_work_facts']['resource_context']))
    finding['sleep_investigation']=dict(blocker_ranking=[dict(thread_id=30,contribution_ns=4_000_000,result=blocker),
        dict(thread_id=40,contribution_ns=0,result=dict(blocker,thread_id=40)),
        dict(thread_id=50,contribution_ns=4_000_000,result=dict(blocker,thread_id=50,primary_conclusion=dict(root,status='insufficient')))])
    before=deepcopy((chart,finding,causes))
    bands=project_supply_bands(chart,finding,causes)['supply_bands']
    assert [(b['thread_id'],b['total_impact_ms']) for b in bands]==[(10,1.24),(20,.5),(30,.25)]
    assert bands[-1]['impact_scope']=='dependency'
    assert (chart,finding,causes)==before


def test_saved_frequency_cap_is_marked_separately_from_render_supply():
    chart,finding,causes=sample()
    row=dict(start_ns=0,end_ns=1_000_000,cpu=0,frequency=1_000_000,reference_frequency=2_000_000,
        compute_scale=.5,compute_ratio=.25,saved_ns=250_000)
    finding['native_frame_explanations']=[dict(root_cause_id='resource_frequency_cap',status='supported',
        thread_id=10,rank=3,investigation_detail=dict(saved_ns=250_000,intervals=[row]))]
    bands=project_supply_bands(chart,finding,causes)['supply_bands']
    assert len(bands)==2
    cap=bands[-1]
    assert cap['label']=='限频' and cap['thread_id']==10 and cap['total_impact_ms']==.25
    assert cap['segments'][0]['estimated_impact_ms']==pytest.approx(.25)
    assert cap['unknown']==[]


@pytest.mark.parametrize('kind,label',[('resource_frequency_cap','限频'),('frequency_ramp_delay','提频慢')])
def test_dependency_frequency_marks_only_saved_worker_interval(kind,label):
    chart,finding,_=sample()
    supply=deepcopy(finding['native_frame_work_facts']['resource_context'])
    finding['native_frame_work_facts']['sleep_investigation']=dict(blocker_ranking=[
        dict(thread_id=20,contribution_ns=2_000_000,result=dict(thread_id=20,resource_context=supply))])
    row=dict(start_ns=200_000,end_ns=1_000_000,cpu=0,frequency=400_000,
             reference_frequency=2_000_000,compute_scale=1,saved_ns=640_000)
    finding['dependency_supply_evidence']=[dict(root_cause_id=kind,status='supported',thread_id=20,
        start_ns=0,end_ns=2_000_000,rank=2,investigation_parent=dict(worker_tid=20),
        investigation_detail=dict(saved_ns=640_000,intervals=[row]))]
    before=deepcopy(finding)
    bands=project_supply_bands(chart,finding,[])['supply_bands']
    assert all(band['thread_id']==20 for band in bands)
    mark=next(band for band in bands if band.get('label')==label)
    assert mark['rank']==2
    assert [(s['start_ms'],s['end_ms']) for s in mark['segments']]==[(.2,1)]
    assert mark['total_impact_ms']==.64
    assert finding==before
    chart['preview_selection']=dict(authoritative=True,fixed_thread_ids=[10],causal_thread_ids=[])
    assert project_supply_bands(chart,finding,[]) is chart
