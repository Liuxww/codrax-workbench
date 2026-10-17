from perfsage.analysis.explanations import investigate
from test_deterministic_explanations import fixture,finding,MS,linked
from copy import deepcopy
from pathlib import Path
import runpy
import pytest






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








