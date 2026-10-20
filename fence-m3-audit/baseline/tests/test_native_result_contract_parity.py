"""Candidate diagnostics and formal population proof through the real ABI."""
from copy import deepcopy

import pytest

from test_native_parallel_4_population_history import _hypothesis, _receipt, _reduce


def _partial():
    hypothesis=_hypothesis("h:load","function_load",["a","b"])
    receipt=_receipt("unit","s",[{"observation_id":"a","duration_ns":100},
                                 {"observation_id":"b","duration_ns":200}],hypotheses=[hypothesis])
    receipt["payload"]["hypothesis_validation"]["matrix"][1].update(
        status="insufficient",reason="time_range_complete_unproven")
    return receipt


@pytest.mark.parametrize("duplicate",[False,True])
def test_partial_candidate_support_never_enters_formal_coverage_or_impact(duplicate):
    receipt=_partial()
    result=_reduce([receipt,deepcopy(receipt)] if duplicate else [receipt])
    validation=result["hypothesis_validation"]
    assert validation["candidate_explained_target_frames"]==1
    assert validation["candidate_unexplained_target_observation_ids"]==["b"]
    assert validation["explained_target_frames"]==0
    assert validation["unexplained_target_observation_ids"]==["a","b"]
    assert validation["coverage_ratio"]==0
    assert len(validation["matrix"])==2
    assert {row["status"] for row in validation["matrix"]}=={"supported","insufficient"}
    assert validation["hypotheses"][0]["validation_complete"] is False
    assert result["impact_attribution"]["explained_union_frames"]==0
    assert result["impact_attribution"]["problems"]==[]


def test_complete_other_mechanism_keeps_its_independent_formal_support():
    receipt=_partial()
    second=_hypothesis("h:io","io_blocking",["b"])
    receipt["payload"]["hypothesis_validation"]["hypotheses"].append(second)
    receipt["payload"]["hypothesis_validation"]["matrix"].extend([
        dict(hypothesis_id=second["id"],hypothesis_key=second["mechanism"]+"|"+second["signature_key"],
             observation_id=identity,side="target",status=status,reason="required_state_absent" if status=="not_applicable" else "matching_positive_evidence",impact_duration_ns=10)
        for identity,status in [("a","not_applicable"),("b","supported")]])
    result=_reduce([receipt]);validation=result["hypothesis_validation"]
    assert validation["candidate_explained_target_frames"]==2
    assert validation["explained_target_frames"]==1
    assert validation["unexplained_target_observation_ids"]==["a"]
    assert result["impact_attribution"]["explained_union_frames"]==1
    assert [row["mechanism"] for row in result["impact_attribution"]["problems"]]==["io_blocking"]


def test_unknown_is_preserved_in_candidate_and_formal_accounting():
    receipt=_partial()
    for row in receipt["payload"]["hypothesis_validation"]["matrix"]:
        row.update(status="insufficient",reason="event_families_complete_unproven")
    result=_reduce([receipt]);validation=result["hypothesis_validation"]
    assert validation["candidate_explained_target_frames"]==validation["explained_target_frames"]==0
    assert validation["candidate_unexplained_target_observation_ids"]==["a","b"]
    assert all(row["status"]=="insufficient" for row in validation["matrix"])
    assert result["impact_attribution"]["unexplained_frames"]==2


def test_actual_round_records_are_preserved_not_reconstructed_from_final_state():
    receipt=_partial()
    plan=receipt["payload"]["deep_investigation_plan"]
    plan.update(materialized_fact_ids=["a"],supported_representative_ids=["a"],validation_target_ids=["a","b"],
        rounds=[dict(round=1,supported_profiles=["running"],supported_observation_ids=["a"],
                     validation_target_ids=["a","b"],residual_seed_ids=[],requested_fact_ids=["b"])])
    result=_reduce([receipt])["deep_investigation_plan"]
    assert result["materialized_fact_ids"]==["a"]
    assert result["supported_representative_ids"]==["a"]
    assert result["validation_target_ids"]==["a","b"]
    assert result["rounds"]==plan["rounds"]


def test_nonempty_operation_population_and_source_pair_catalogue():
    scope=dict(application="demo",test_case_name="checkout",test_case_execution_id="run-1",
               operation_index=1,operation_name="Tap")
    receipts=[]
    for side in ["target","baseline"]:
        source="source-"+side
        op=dict(operation_id="tap",source_id=source,side=side,scope=scope,
                start_ns=1_000_000,end_ns=2_000_000,frames=[],frame_count=0,
                normal_frames=0,anomaly_frames=0,unmeasured_frames=0,status="observed")
        receipt=_receipt("unit-"+side,source,[],operations=[op])
        receipt["source_identities"][0]["side"]=side
        receipt["analysis"]["sources"][0].update(side=side,status="observed")
        if side=="target":
            receipt["analysis"]["findings"]=[dict(observation_id="target-frame",source_id=source,
                side=side,metric_kind="jank",scope=scope,start_ns=1_000_000,end_ns=2_000_000,
                thread_id=100,hypotheses=[],selection=dict(selected=False))]
        receipts.append(receipt)
    result=_reduce(receipts)
    contract=result["comparison_contract"]
    populations=contract["frame_operation_populations"]
    assert len(populations)==2
    assert {row["side"] for row in populations}=={"target","baseline"}
    assert all(row["operation_identity"]==["checkout","run-1","1","Tap"] for row in populations)
    assert all(row["scope"]["operation_start_us"]==1000 and row["scope"]["operation_end_us"]==2000 for row in populations)
    pairs=[row for row in contract["frame_source_pairs"] if row["basis"]=="exact_case_execution_operation"]
    assert len(pairs)==1
    assert pairs[0]["target_source_id"]=="source-target"
    assert pairs[0]["baseline_source_id"]=="source-baseline"
    assert pairs[0]["operation_identity"]==["checkout","run-1","1","Tap"]


def test_multiunit_rounds_preserve_local_order_and_source_provenance():
    receipts=[]
    for unit,source in [("u-a","a"),("u-b","b")]:
        receipt=_receipt(unit,source,[])
        receipt["payload"]["deep_investigation_plan"]["rounds"]=[
            dict(round=i,requested_fact_ids=[source+str(i)]) for i in [1,2]]
        receipts.append(receipt)
    rounds=_reduce(receipts)["deep_investigation_plan"]["rounds"]
    assert len(rounds)==4
    assert [(row["unit_identity"],row["round"]) for row in rounds]==[("u-a",1),("u-a",2),("u-b",1),("u-b",2)]
    assert [row["source_ids"] for row in rounds]==[["a"],["a"],["b"],["b"]]


def test_actual_round_expands_supported_branch_and_bounded_residual_then_finalizes(tmp_path):
    import hashlib
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config, _source
    path=tmp_path/"rounds.ftrace"
    events=[];records=[]
    def event(stamp,name,payload,tid=100):
        events.append((stamp,"demo-%d ( %d) [000] .... %d.%09d: %s: %s\n" %
            (tid,tid,stamp//1_000_000_000,stamp%1_000_000_000,name,payload)))
    for i in range(8):
        start=1_000_000_000+i*40_000_000;end=start+30_000_000
        runnable=i%2==0
        if runnable:
            event(start-1_000_000,"sched_switch","prev_comm=demo prev_pid=100 prev_prio=120 prev_state=R ==> next_comm=worker next_pid=200 next_prio=120")
            event(start+25_000_000,"sched_switch","prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=demo next_pid=100 next_prio=120")
        else:
            event(start-1_000_000,"sched_switch","prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=demo next_pid=100 next_prio=120")
        # The running-only population deliberately has no named expensive
        # function: a 30ms doFrame there would itself prove function_load and
        # correctly expand that profile instead of exercising residual sampling.
        if runnable:
            event(start,"print","B|100|Choreographer#doFrame %d" % i)
            event(end,"print","E")
        event(end+1_000_000,"sched_switch","prev_comm=demo prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=worker next_pid=200 next_prio=120")
        records.append(dict(source_id="external",metric_id="frame-%d"%i,record_id="frame-%d"%i,
            metric_kind="jank",metric_definition_id="external",definition_revision="1",side="target",count=1,
            scope=dict(application="demo"),locations=[dict(trace_id=path.name,thread_id=100,unit="ns",start=start,end=end)]))
    path.write_text("".join(line for _,line in sorted(events,key=lambda item:item[0])),encoding="utf-8")
    source=_source("target",path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config("external")
    config["iterative_analysis"].update(max_rounds=1,max_representatives_per_group=1,
        max_residual_representatives_per_branch=2)
    manifest=dict(run_id="round-proof",sources=[source],metrics=records,local_scopes=[],config=config,comparison_context={})
    request=_request(manifest,"round-proof","round-proof",native_unit.implementation_identity())
    request["input_assets"]=[dict(source,cache_directory=str(tmp_path/"facts"))]
    outcome=native_unit.execute(request)
    result=outcome["analysis"]
    findings=[row for row in result["findings"] if row.get("metric_kind")=="jank" and row.get("side")=="target"]
    assert len(findings)==len({row["observation_id"] for row in findings})==8
    by_metric={row["metric_id"]:row["observation_id"] for row in findings}
    runnable_ids={by_metric["frame-%d"%i] for i in range(0,8,2)}
    running_ids=set(by_metric.values())-runnable_ids
    plan=result["deep_investigation_plan"]
    assert len(plan["rounds"])==1
    round_=plan["rounds"][0]
    assert round_["supported_profiles"]==["runnable"]
    assert set(round_["validation_target_ids"])==runnable_ids
    assert len(round_["residual_seed_ids"])==2
    assert set(round_["residual_seed_ids"])<=running_ids
    materialized=set(plan["materialized_fact_ids"])
    assert runnable_ids<=materialized
    assert len(materialized & running_ids)==3
    assert set(plan["deferred_target_ids"])==running_ids-materialized
    assert len(set(round_["requested_fact_ids"]) & set(by_metric.values()))==5
    candidates=outcome["receipt"]["payload"]["candidate_facts"]["records"]
    assert len(candidates)==len({row["observation_id"] for row in candidates})==8


@pytest.mark.parametrize("duplicate",[False,True])
def test_global_catalogue_recovers_only_missing_measured_positive_candidates(duplicate):
    receipts=[]
    known=[]
    for label in ("A","B"):
        hypothesis=_hypothesis("h:"+label,"function_load",[])
        hypothesis.update(signature_key="function_load:"+label,signature=["function_load",label])
        known.append(hypothesis)
    for unit,selected in [("one",0),("two",1)]:
        ids=[unit+"-A",unit+"-B"]
        hypothesis=deepcopy(known[selected]);hypothesis["target_supported_observation_ids"]=[ids[selected]]
        receipt=_receipt(unit,"source-"+unit,[dict(observation_id=i,duration_ns=100) for i in ids],hypotheses=[hypothesis])
        other=ids[1-selected]
        receipt["payload"]["hypothesis_validation"]["matrix"].append(dict(
            hypothesis_id=hypothesis["id"],hypothesis_key=hypothesis["mechanism"]+"|"+hypothesis["signature_key"],
            observation_id=other,side="target",status="insufficient",reason="no_complete_signature_check",impact_duration_ns=None))
        receipt["analysis"]["findings"]=[dict(observation_id=identity,source_id="source-"+unit,
            side="target",metric_kind="jank",start_ns=0,end_ns=100,thread_id=100,
            scope=dict(application="demo"),hypotheses=[dict(known[index],status="supported",candidate_impact_ns=10)])
            for index,identity in enumerate(ids)]
        receipts.append(receipt)
    result=_reduce(receipts+[deepcopy(receipts[0])] if duplicate else receipts)
    validation=result["hypothesis_validation"]
    assert validation["candidate_explained_target_frames"]==4
    assert validation["candidate_unexplained_target_observation_ids"]==[]
    assert validation["explained_target_frames"]==0
    assert set(validation["unexplained_target_observation_ids"])=={"one-A","one-B","two-A","two-B"}
    assert len(validation["matrix"])==6
    assert sum(row["status"]=="supported" for row in validation["matrix"])==4
    assert sum(row["status"]=="insufficient" for row in validation["matrix"])==2
    assert all(not row["validation_complete"] for row in validation["hypotheses"])
    assert result["impact_attribution"]["explained_union_frames"]==0
    assert result["impact_attribution"]["problems"]==[]


def test_missing_global_signature_check_never_becomes_complete():
    hypothesis=_hypothesis("h:load","function_load",["a"])
    first=_receipt("one","source-one",[dict(observation_id="a",duration_ns=100)],hypotheses=[hypothesis])
    second=_receipt("two","source-two",[dict(observation_id="unknown",duration_ns=100)])
    result=_reduce([first,second]);validation=result["hypothesis_validation"]
    assert validation["candidate_explained_target_frames"]==1
    assert validation["candidate_unexplained_target_observation_ids"]==["unknown"]
    assert validation["hypotheses"][0]["target_unassessed_observation_ids"]==["unknown"]
    assert validation["hypotheses"][0]["validation_complete"] is False
    assert validation["explained_target_frames"]==0
    assert result["impact_attribution"]["problems"]==[]


def test_case_comparison_contracts_preserve_actual_unit_order_and_deduplicate():
    receipts=[_receipt("unit-"+name,"source-"+name,[]) for name in ("second","first")]
    contracts=[dict(method="single_dataset",case_label=name,frame_matching=dict(rows=[])) for name in ("second","first")]
    for receipt,contract in zip(receipts,contracts):receipt["analysis"]["comparison_contract"]=contract
    result=_reduce([receipts[0],deepcopy(receipts[0]),receipts[1]])
    assert result["case_comparison_contracts"]==contracts
    assert result["unit_count"]==2
