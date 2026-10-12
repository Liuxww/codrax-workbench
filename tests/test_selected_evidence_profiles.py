import pytest
from perfsage.fact_query import EvidencePolicy
from perfsage import trace_pipeline_vnext as pipeline
from perfsage.analysis.pipeline import plan_evidence_query
from test_fact_query_contracts import facts, requests


def test_profile_union_does_not_expand_to_unrelated_evidence():
    query=dict(investigation_profile='all',investigation_profiles=['running','runnable'])
    policy=EvidencePolicy.for_query(query)
    assert policy.need_supply and policy.need_priority and policy.need_idle and policy.need_interrupts
    assert not any((policy.need_wakeup,policy.need_binder,policy.need_kernel,policy.need_filemap))
    sleep=EvidencePolicy.for_query(dict(query,investigation_profiles=['sleep','d']))
    assert sleep.need_wakeup and sleep.need_kernel and sleep.need_priority
    assert not sleep.need_supply and not sleep.need_idle
    assert not EvidencePolicy.for_query(dict(query,analysis_depth='shallow')).need_supply


@pytest.mark.parametrize('profiles',[[],['unknown'],'running'])
def test_invalid_explicit_profiles_fail(profiles):
    with pytest.raises(ValueError,match='invalid investigation profiles'):
        EvidencePolicy.for_query(dict(investigation_profiles=profiles))


def test_selected_query_keeps_functions_and_scheduler_facts_across_backends():
    query=requests()[0]
    full=pipeline.query_snapshot(facts(),[query],'numpy')[0]
    selected=dict(query,investigation_profiles=['running','runnable'])
    output=pipeline.query_snapshot(facts(),[selected],'numpy')[0]
    assert output==pipeline.query_snapshot(facts(),[selected],'python')[0]
    for key in ('states_ns','unknown_ns','functions','thread_identity'):
        assert output[key]==full[key]
    assert output['sleep_investigation']['status'].startswith('not_requested')
    assert not output['sleep_investigation']['segments']
    assert not any(output['kernel_wait_context'].values())


def test_pair_plan_keeps_all_positive_delta_states():
    row=dict(start_ns=0,end_ns=100_000_000,result=dict(states_ns={'running':95_000_000,'sleep':5_000_000}),
             comparison=dict(status='paired',state_delta_ns={'running':90_000_000,'sleep':2_000_000}))
    assert 'sleep' in plan_evidence_query(row)['profiles']
