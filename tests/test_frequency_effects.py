from perfsage.analysis.frequency_effects import estimate_savings,ramp_effect
from perfsage.analysis.explanations import investigate
from test_deterministic_explanations import fixture,finding,MS,linked
from copy import deepcopy
from pathlib import Path
import runpy
import pytest


def test_cap_savings_100_ms_at_half_ceiling_is_50_ms():
    runs=[dict(cpu=0,start_ns=0,end_ns=100*MS)]
    points=[dict(cpu=0,start_ns=0,end_ns=100*MS,frequency=1000)]
    estimate=estimate_savings(runs,points,2000,binding_cap=1000)
    assert estimate['saved_ns']==50*MS
    assert estimate['covered_running_ns']==100*MS


def test_missing_frequency_and_nonbinding_cap_do_not_invent_benefits():
    runs=[dict(cpu=0,start_ns=0,end_ns=100*MS)]
    assert estimate_savings(runs,[],2000)['saved_ns'] is None
    assert estimate_savings(runs,[dict(cpu=1,start_ns=0,end_ns=100*MS,frequency=1000)],2000)['saved_ns'] is None
    assert estimate_savings(runs,[dict(cpu=0,start_ns=0,end_ns=100*MS,frequency=500)],2000,binding_cap=1000)['saved_ns'] is None


def test_query_to_supplement_cap_names_and_estimated_impact():
    _,_,raw=fixture('work','running')
    raw['cpu_frequencies']={'0':[[0,1000,1]]}
    raw['scenario_records']=[linked('resource_limit',kind='frequency_cap',
        evidence_kind='cpu_frequency_limits',start_ns=2*MS,end_ns=12*MS,
        cpus=[0],frequency_cap=1000,reference_frequency=2000)]
    cause=next(c for c in investigate(finding(raw))['causes'] if c['root_cause_id']=='resource_frequency_cap')
    assert cause['root_cause']=='限频'
    assert cause['impact_duration_ms']==5
    assert cause['investigation_detail']['active_limit_overlap_ms']==10
    assert cause['investigation_detail']['optimization_benefit_ms']==5
    assert '估算' in cause['evidence']


def test_ramp_delay_uses_only_low_frequency_running():
    _,_,raw=fixture('work','running')
    raw['cpu_frequencies']={'0':[[0,500,1],[8*MS,2000,2]]}
    cause=next(c for c in investigate(finding(raw))['causes'] if c['root_cause_id']=='frequency_ramp_delay')
    assert cause['root_cause']=='提频慢'
    assert cause['impact_duration_ms']==6
    assert cause['investigation_detail']['reference_kind']=='trace_observed_max'
    assert '未验证硬件大核最高频' in cause['evidence']
    raw['states']['10']=[[0,8*MS,'sleep',1,2,0],[8*MS,20*MS,'running',2,3,0]]
    assert not any(c['root_cause_id']=='frequency_ramp_delay' for c in investigate(finding(raw))['causes'])


def test_capped_low_period_not_counted_as_ramp_delay():
    context=dict(max_observed_cpu_frequency=2000,
        target_running_intervals=[dict(cpu=0,start_ns=0,end_ns=20*MS)],
        cpu_frequency_intervals=[dict(cpu=0,start_ns=0,end_ns=8*MS,frequency=1000),
                                dict(cpu=0,start_ns=8*MS,end_ns=20*MS,frequency=2000)],
        cpu_frequency_limit_intervals=[dict(cpu=0,start_ns=0,end_ns=8*MS,max_frequency=1000)])
    assert ramp_effect(context,0,20*MS) is None
    context['cpu_frequency_limit_intervals']=[]
    assert ramp_effect(context,0,20*MS)['saved_ns']==4*MS
    context['cpu_frequency_intervals']=context['cpu_frequency_intervals'][:1]
    assert ramp_effect(context,0,20*MS) is None


def test_immediate_max_estimate_covers_running_after_partial_frequency_rise():
    _,_,raw=fixture('work','running')
    raw['cpu_frequencies']={'0':[[0,500,1],[8*MS,1000,2]]}
    from perfsage.analysis.pipeline import frame_mechanism_results
    f=finding(raw);f['frequency_policy']={'big_core_max_frequency':2000}
    cause=next(c for c in frame_mechanism_results([f])['explain'] if c['root_cause_id']=='frequency_ramp_delay')
    assert cause['impact_duration_ms']==12  # 8*.75 + 12*.5
    assert cause['investigation_detail']['reference_kind']=='configured_big_core_max'


def test_invalid_reference_frequency_does_not_estimate():
    for reference in ('2000',float('nan'),-1,True):
        assert estimate_savings([],[],reference)['saved_ns'] is None


@pytest.mark.parametrize('kind,expected,impact',[
    ('cap','限频',5),('ramp','提频慢',6)])
def test_report_retains_primary_and_appends_frequency_impact(kind,expected,impact):
    from perfsage.analysis.pipeline import analyze_observation
    from perfsage.vnext.legacy_report_adapter import adapt
    _,_,raw=fixture('work','running')
    if kind=='cap':
        raw['cpu_frequencies']={'0':[[0,1000,1]]}
        raw['scenario_records']=[linked('resource_limit',kind='frequency_cap',
            evidence_kind='cpu_frequency_limits',start_ns=2*MS,end_ns=12*MS,
            cpus=[0],frequency_cap=1000,reference_frequency=2000)]
    else:
        raw['cpu_frequencies']={'0':[[0,500,1],[8*MS,2000,2]]}
    f=finding(raw);f['hypotheses']=analyze_observation(f,f['result'])[0]
    before=deepcopy(f['hypotheses'])
    wrapper=runpy.run_path(str(Path(__file__).with_name('test_vnext_frame_mechanisms.py')))['_result']
    rows=adapt(wrapper(f))['frame']['items'][0]['target']['analysis_results']
    assert f['hypotheses']==before
    cause=next(c for c in rows[1:] if c['root_cause']==expected)
    assert '%.2f ms'%impact in cause['evidence']
