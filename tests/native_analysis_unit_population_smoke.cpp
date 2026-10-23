#include "analysis_unit_contract.h"
#include "unit_operations_detail.h"
#include "unit_json.h"
#include "native_result_transport.h"

#include <cassert>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <cstring>

using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;
using I=std::int64_t;

namespace {
Value metric_observation(const std::string& id,const std::string& source,const std::string& side,
        const std::string& execution,I count) {
    Value scope=Object{{"application_name","demo"},{"test_case_name","checkout"},
        {"test_case_execution_id",execution},{"operation_name","Purchase"},{"operation_index",0}};
    Value metric=Object{{"metric_kind","jank"},{"metric_id",id},{"metric_definition_id","jank-v1"},
        {"source_id",source},{"side",side},{"count",count},{"scope",scope}};
    return Object{{"metric",metric},{"location_index",0}};
}
ScopeDescriptor descriptor(std::size_t index,const Value& observation) {
    ScopeDescriptor scope;scope.ordinal=index;scope.source_index=index;
    scope.tid=17;scope.start_ns=1000000;scope.end_ns=1100000;
    scope.observation=observation;scope.purpose="jank";return scope;
}
Value identity(const ScopeDescriptor& scope) {
    return Object{{"ordinal",static_cast<I>(scope.ordinal)},
        {"source_index",static_cast<I>(scope.source_index)},
        {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"observation",scope.observation}};
}
void source(SourceSet& sources,const std::string& id,const std::string& side,const std::string& execution) {
    SourceEntry entry;entry.descriptor=Object{{"source_id",id},{"side",side},
        {"test_case_name","checkout"},{"test_case_execution_id",execution}};
    sources.entries.push_back(std::move(entry));
}
struct EmptyQuery final:ScopeQueryPort {
    std::shared_ptr<const ScopeEvidence> query(const ScopeRequest&) override {return {};}
};
Value unit_receipt(const std::string& unit,const std::string& fingerprint,Value payload) {
    return Object{{"schema","native-analysis-unit-receipt/1"},{"unit_identity",unit},
        {"analysis_fingerprint",fingerprint},{"kind","trace"},{"source_identities",Array{}},
        {"budget_receipt",Object{}},{"payload",std::move(payload)}};
}
Value shard_candidate(const std::string& unit,const std::vector<std::pair<std::string,I>>& members) {
    Array ids,observations,durations;
    for(const auto& [id,duration]:members) {
        ids.emplace_back(id);observations.emplace_back(Object{{"observation_id",id},
            {"duration_ns",duration},{"paired_delta_ns",Value()}});
        durations.emplace_back(Object{{"observation_id",id},{"duration_ns",duration}});
    }
    Value candidate=Object{{"id","candidate:checkout:running:render"},
        {"candidate_key","checkout|execution-group|running|render"},
        {"analysis_purpose","cross_frame_anomaly_discovery"},
        {"scope",Object{{"test_case_name","checkout"}}},
        {"clue",Object{{"branch","running"},{"leaf_function","render"}}},
        {"member_observation_ids",ids},{"member_observations",observations},
        {"affected_frames",static_cast<I>(members.size())},{"prevalence",1.0},
        {"median_duration_ns",I(0)},{"score",0.5},{"status","investigate"},
        {"reasons",Array{"explicit_target_jank"}}};
    Value population=Object{{"schema","population-discovery/1"},
        {"target_population",static_cast<I>(members.size())},{"candidates",Array{candidate}},
        {"investigate_observation_ids",ids},{"deferred_observation_ids",Array{}},
        {"investigation_frames",static_cast<I>(members.size())},{"deferred_frames",0}};
    Value group=Object{{"id","h:shared"},{"name","render load"},
        {"mechanism","function_load"},{"signature_key","shared"},
        {"affected_observation_ids",ids},{"affected_frames",static_cast<I>(members.size())},
        {"validation_complete",true},{"status","supported"}};
    Value hypothesis=Object{{"id","h:shared"},{"signature_key","shared"},
        {"mechanism","function_load"},{"validation_complete",true},
        {"baseline_validation_complete",true},{"target_supported_observation_ids",ids},
        {"baseline_supported_observation_ids",Array{}}};
    Array matrix;
    for(const auto& [id,duration]:members) {
        (void)duration;matrix.emplace_back(Object{{"hypothesis_key","function_load|shared"},
            {"hypothesis_id","h:shared"},{"observation_id",id},{"side","target"},
            {"status","supported"},{"impact_duration_ns",50}});
    }
    Value validation=Object{{"schema","hypothesis-validation/1"},
        {"hypotheses",Array{hypothesis}},{"matrix",matrix}};
    Value payload=Object{{"schema","native-analysis-unit-population-receipt/1"},
        {"population_discovery",population},{"operation_frame_inventory",Object{
            {"schema","operation-frame-inventory/1"},{"operations",Array{}},
            {"unassigned_frame_observations",Array{}},{"operation_count",0},{"frame_count",0}}},
        {"groups",Array{group}},{"formal_groups",Array{group}},
        {"hypothesis_validation",validation},{"scope_views",Array{}},
        {"operation_comparisons",Array{}},{"target_observation_ids",ids},
        {"target_observation_durations",durations},{"analysis_status","partial"},{"complete",true}};
    (void)unit;
    return payload;
}
}

int main() {
    std::uint32_t cancelled=0;const ControlView control{&cancelled};
    const auto verified_path=std::filesystem::temp_directory_path()/"perfsage-unit-outcome-smoke.json";
    const std::string verified_bytes="{\"ok\":true}";
    {
        std::ofstream output(verified_path,std::ios::binary|std::ios::trunc);
        output.write(verified_bytes.data(),static_cast<std::streamsize>(verified_bytes.size()));
        assert(output.good());
    }
    const auto verified=read_verified_receipt(Object{{"path",verified_path.u8string()},
        {"sha256","4062edaf750fb8074e7e83e0c9028c94e32468a8b6f1614774328ef045150f93"},
        {"bytes",static_cast<I>(verified_bytes.size())}});
    assert(std::get<bool>(verified.at("ok").data));
    bool checksum_rejected=false;
    try {(void)read_verified_receipt(Object{{"path",verified_path.u8string()},
        {"sha256","0000000000000000000000000000000000000000000000000000000000000000"},
        {"bytes",static_cast<I>(verified_bytes.size())}});}
    catch(const std::invalid_argument&) {checksum_rejected=true;}
    assert(checksum_rejected);

    // Exercise the production outcome-file reference route end to end. The
    // digest is over these exact bytes, as required by read_verified_receipt.
    const std::string outcome_bytes=R"json({"schema":"native-analysis-unit-result/1","unit_identity":"unit-verified","analysis_fingerprint":"fp-verified","receipt":{"schema":"native-analysis-unit-receipt/1","unit_identity":"unit-verified","analysis_fingerprint":"fp-verified","kind":"trace","source_identities":[{"source_id":"target-verified","side":"target"}],"budget_receipt":{},"payload":{"schema":"native-analysis-unit-population-receipt/1","analysis_status":"complete","complete":true}},"analysis":{"schema":"perfsage-vnext-analysis/1","run_id":"run-verified","analysis_fingerprint":"fp-verified","status":"complete","sources":[{"source_id":"target-verified","side":"target"}],"metrics":[],"findings":[],"decisions":[],"optimizations":[],"comparison_contract":{}}})json";
    {
        std::ofstream output(verified_path,std::ios::binary|std::ios::trunc);
        output.write(outcome_bytes.data(),static_cast<std::streamsize>(outcome_bytes.size()));
        assert(output.good());
    }
    const Value source_identity=Object{{"source_id","target-verified"},{"side","target"}};
    const Value implementation=Object{{"abi",1},{"artifact_sha256","verified-artifact"}};
    const Value reference=Object{{"schema","native-analysis-unit-reference/1"},
        {"path",verified_path.u8string()},
        {"sha256","cdaa85901311f2553b9fbac1a6d6cd38c799a257b6b055079834d87eaebf397b"},
        {"bytes",static_cast<I>(outcome_bytes.size())},{"unit_identity","unit-verified"},
        {"analysis_fingerprint","fp-verified"},{"implementation",implementation},
        {"source_identities",Array{source_identity}}};
    const Value frozen_input=Object{{"kind","trace"},{"analysis_fingerprint","fp-verified"},
        {"implementation",implementation},{"manifest",Object{{"run_id","run-verified"},
            {"sources",Array{source_identity}}}}};
    const auto verified_reduction=reduce_receipts(Array{reference},frozen_input,control);
    assert(verified_reduction.at("schema").text()=="perfsage-vnext-analysis/1");
    assert(verified_reduction.at("run_id").text()=="run-verified");
    assert(verified_reduction.at("analysis_fingerprint").text()=="fp-verified");
    assert(verified_reduction.at("sources").items().size()==1);
    std::filesystem::remove(verified_path);

    SourceSet sources;source(sources,"target-a","target","exec-a");
    source(sources,"target-b","target","exec-b");source(sources,"base-a","baseline","exec-a");
    source(sources,"base-b","baseline","exec-b");

    ScopePlan operation_plan;auto directory=std::make_shared<FrameDirectory>();
    directory->rows={{0,17,1,10,10000,20000,0,0},{0,17,2,11,20000,30000,0,-1},
        {0,17,3,12,30000,40000,0,1}};operation_plan.frames=directory;
    Value local_operations=Array{
        Object{{"source_id","target-a"},{"side","target"},{"test_case_name","checkout"},
            {"test_case_execution_id","exec-a"},{"operation_name","Purchase"},{"operation_index",0},
            {"start_us",10.0},{"end_us",30.0},{"time_domain","trace"}}};
    auto inventory=perfsage::unit::operation_analysis::build_operation_inventory(
        sources,operation_plan,Object{{"local_scopes",local_operations}},control);
    assert(inventory.document.at("frame_count").integer()==3);
    assert(inventory.document.at("assigned_frames").integer()==2);
    assert(inventory.document.at("unassigned_frames").integer()==1);
    const auto& operation=inventory.document.at("operations").items().front();
    assert(operation.at("normal_frames").integer()==1);
    assert(operation.at("unmeasured_frames").integer()==1);
    assert(inventory.document.at("unassigned_frame_observations").items().front().at("start_ns").integer()==30000);

    ScopePlan plan;
    plan.scopes.push_back(descriptor(0,metric_observation("metric-a","target-a","target","exec-a",2)));
    auto second_target=metric_observation("metric-b","target-b","target","exec-b",3);
    second_target["metric"]["scope"]["operation_name"]="Refund";
    plan.scopes.push_back(descriptor(1,second_target));
    plan.scopes.push_back(descriptor(2,metric_observation("metric-base-a","base-a","baseline","exec-a",1)));
    auto second_baseline=metric_observation("metric-base-b","base-b","baseline","exec-b",1);
    second_baseline["metric"]["scope"]["operation_name"]="Refund";
    plan.scopes.push_back(descriptor(3,second_baseline));
    EvidenceSet evidence;
    for(std::size_t i=0;i<plan.scopes.size();++i) {
        auto row=std::make_shared<ScopeEvidence>();row->scope=plan.scopes[i];
        row->states_ns={{i==0?190:i==1?220:100,20,0,0,0}};
        row->unknown_ns=0;evidence.scopes.push_back(row);
    }
    Value context=Object{{"matched_pairs",Array{
        Object{{"target_metric_id","metric-a"},{"baseline_metric_id","metric-base-a"}},
        Object{{"target_metric_id","metric-b"},{"baseline_metric_id","metric-base-b"}}}}};
    Value comparison_input=Object{{"comparison_context",context}};
    Value policy=Object{{"max_comparison_candidates",10},{"iterative_analysis",Object{
        {"max_representatives_per_group",3},{"max_normal_control_frames_per_source",0},
        {"max_rounds",3},{"max_residual_representatives_per_branch",1}}}};
    Value budget=Object{};
    auto comparisons=plan_comparisons(sources,plan,evidence,comparison_input,policy,budget,control);
    assert(comparisons.items.size()==2);
    assert(comparisons.items[0].baseline_scopes.size()==1&&comparisons.items[0].baseline_scopes[0]==2);
    assert(comparisons.items[1].baseline_scopes.size()==1&&comparisons.items[1].baseline_scopes[0]==3);
    assert(comparisons.items[0].comparison.at("metric_delta").integer()==1);
    assert(comparisons.items[1].comparison.at("metric_delta").integer()==2);
    assert(comparisons.items[0].comparison.at("measurement_coverage").text()=="partial");
    assert(comparisons.items[0].comparison.at("state_delta_ns").null()); // Missing completeness never means zero.

    std::array<std::string,1> function_names{{"render"}};
    std::array<std::array<I,6>,4> function_loads{{
        {2,40,30,15,20,1},{3,60,50,25,30,1},{1,20,10,5,10,1},{1,30,20,10,15,1}}};
    for(std::size_t i=0;i<evidence.scopes.size();++i) {
        auto& row=*std::const_pointer_cast<ScopeEvidence>(evidence.scopes[i]);
        row.names={function_names.data(),function_names.size()};
        row.function_loads={function_loads[i].data(),function_loads[i].size()};
        row.metadata=Object{{"coverage",Object{{"complete",true}}}};
    }
    comparisons=plan_comparisons(sources,plan,evidence,comparison_input,policy,budget,control);
    assert(comparisons.items[0].comparison.at("measurement_coverage").text()=="complete");
    assert(comparisons.items[0].comparison.at("state_delta_ns").at("running").integer()==90);
    assert(comparisons.items[0].comparison.at("function_deltas").items().front().at("running_delta_ns").integer()==20);
    assert(comparisons.items[0].comparison.at("function_deltas").items().front().at("call_delta").integer()==1);
    assert(comparisons.items[0].comparison.at("resource_delta_status").text()=="unavailable");
    assert(comparisons.items[0].comparison.at("resource_delta").at("io_duration_delta_ns").null());
    assert(comparisons.items[0].comparison.at("resource_delta").at("median_cpu_frequency_delta").null());
    assert(!std::get<bool>(comparisons.items[0].comparison.at("resource_delta_coverage").at("io_duration_ns").at("complete").data));

    InvestigationResults investigation;
    const Value function_hypothesis=Object{{"mechanism","function_load"},{"title","same display name"},
        {"signature_key","render-load:leaf"},{"status","supported"},{"candidate_impact_ns",20}};
    const Value shared_mechanism=Object{{"mechanism","lock_contention"},{"title","same display name"},
        {"signature_key","mutex:owner-chain"},{"status","supported"},{"candidate_impact_ns",10}};
    investigation.findings=Array{
        Object{{"scope_identity",identity(plan.scopes[0])},
            {"hypotheses",Array{function_hypothesis,shared_mechanism}}},
        Object{{"scope_identity",identity(plan.scopes[1])},
            {"analysis_depth","deep"},{"result",Object{{"unknown_ns",0},
                {"states_ns",Object{{"running",220},{"runnable",20},{"sleep",0},{"d",0},{"io",0}}},
                {"continuation",Object{{"completed_coverage",Object{{"time_range_complete",true},
                    {"thread_scope_complete",true},{"event_families_complete",true}}}}}}},
            {"hypotheses",Array{shared_mechanism}}}};
    investigation.explanation_receipts=Array{
        Object{{"scope",identity(plan.scopes[1])},{"id","function_load"},{"status","refuted"},
            {"mechanism","function_load"},{"signature_key","render-load:leaf"},
            {"coverage",Object{{"complete",true}}}},
        Object{{"scope",identity(plan.scopes[1])},{"id","function_load"},{"status","refuted"},
            {"coverage",Object{{"complete",true}}}}};
    Value validation_policy=policy;validation_policy["_native_execution"]=Object{{"round",2},{"last_round",true}};
    EmptyQuery query;
    // The last extraction round still produces requests for the controller to
    // execute. Only its subsequent finalize-only pass publishes terminal state.
    const auto last_round_population=validate_population(plan,evidence,comparisons,
        investigation,query,validation_policy,budget,control);
    assert(!last_round_population.complete);
    assert(!last_round_population.next_requests.empty());
    validation_policy["_native_execution"]["finalize_only"]=true;
    // A signature-specific negative receipt alone is not proof that its trace,
    // thread and event families were completely checked.
    for(const auto* missing:{"time_range_complete","thread_scope_complete","event_families_complete"}) {
        auto incomplete_investigation=investigation;
        auto& proof=incomplete_investigation.findings.items()[1]["result"]["continuation"]["completed_coverage"];
        std::get<Object>(proof.data).erase(missing);
        const auto incomplete_population=validate_population(plan,evidence,comparisons,
            incomplete_investigation,query,validation_policy,budget,control);
        bool missing_coverage_insufficient=false;
        for(const auto& row:incomplete_population.analysis_fields.at("hypothesis_validation").at("matrix").items())
            if(row.at("observation_id").text()=="source:target-b|metric:metric-b#location:0"&&
               row.at("hypothesis_key").text().find("render-load:leaf")!=std::string::npos) {
                assert(row.at("status").text()=="insufficient");
                missing_coverage_insufficient=true;
            }
        assert(missing_coverage_insufficient);
    }
    auto population=validate_population(plan,evidence,comparisons,
        investigation,query,validation_policy,budget,control);
    assert(population.complete);
    assert(population.next_requests.empty());
    const auto& validation=population.analysis_fields.at("hypothesis_validation");
    assert(validation.at("hypotheses").items().size()==2); // Same display name, distinct mechanisms.
    bool supported=false,refuted=false,unassessed=false,unkeyed=false;
    for(const auto& row:validation.at("matrix").items()) {
        if(row.at("status").text()=="supported"&&row.at("observation_id").text().find("metric-a")!=std::string::npos)supported=true;
        if(row.at("status").text()=="refuted"&&row.at("observation_id").text()=="source:target-b|metric:metric-b#location:0")refuted=true;
        if(row.at("status").text()=="unassessed"&&row.at("side").text()=="baseline")unassessed=true;
    }
    for(const auto& row:validation.at("unkeyed_receipts").items())
        if(row.at("reason").text()=="candidate_signature_missing"&&row.at("status").text()=="insufficient")unkeyed=true;
    assert(supported&&refuted&&unassessed&&unkeyed);
    assert(population.analysis_fields.at("groups").items().size()==2);
    bool shared_mechanism_across_operations=false;
    for(const auto& hypothesis:validation.at("hypotheses").items())
        if(hypothesis.at("signature_key").text()=="mutex:owner-chain")
            shared_mechanism_across_operations=
                hypothesis.at("target_supported_observation_ids").items().size()==2;
    assert(shared_mechanism_across_operations);
    const auto& representative_plan=population.analysis_fields.at("representative_plan");
    for(const auto& group:representative_plan.at("groups").items())
        assert(group.at("representatives").items().size()<=3);

    ScopePlan fence_plan;
    auto ordinary=metric_observation("metric-ordinary","target-a","target","exec-a",1);
    auto unlinked_positive=metric_observation("metric-fence-positive","target-b","target","exec-b",1);
    auto unlinked_refutation=metric_observation("metric-fence-refutation","target-c","target","exec-c",1);
    auto linked=metric_observation("metric-fence-linked","target-d","target","exec-d",1);
    for(auto* observation:{&unlinked_positive,&unlinked_refutation,&linked})
        (*observation)["metric"]["scope"]["detector"]="present_fence";
    const auto linked_id=perfsage::unit::operation_analysis::observation_id(linked);
    linked["metric"]["scope"]["application_frame_link"]=Object{
        {"complete",true},{"method","buffer_identity"},{"observation_id",linked_id},
        {"source_id","target-d"},{"evidence_refs",Array{"fence-buffer-link:1"}}};
    fence_plan.scopes={descriptor(0,ordinary),descriptor(1,unlinked_positive),
        descriptor(2,unlinked_refutation),descriptor(3,linked)};
    ComparisonPlan fence_comparisons;
    Array fence_representatives;
    for(const auto& scope:fence_plan.scopes)
        fence_representatives.emplace_back(perfsage::unit::operation_analysis::observation_id(scope.observation));
    fence_comparisons.representative_plan=Object{{"representative_observation_ids",fence_representatives}};
    InvestigationResults fence_investigation;
    fence_investigation.findings=Array{
        Object{{"scope_identity",identity(fence_plan.scopes[0])},{"hypotheses",Array{function_hypothesis}}},
        Object{{"scope_identity",identity(fence_plan.scopes[1])},{"hypotheses",Array{function_hypothesis}}},
        Object{{"scope_identity",identity(fence_plan.scopes[2])},{"hypotheses",Array{function_hypothesis}}},
        Object{{"scope_identity",identity(fence_plan.scopes[3])},{"hypotheses",Array{function_hypothesis}}}};
    fence_investigation.explanation_receipts=Array{
        Object{{"scope",identity(fence_plan.scopes[2])},{"mechanism","function_load"},
            {"signature_key","render-load:leaf"},{"status","refuted"},{"coverage",Object{{"complete",true}}}}};
    EvidenceSet fence_evidence;
    auto fence_population=validate_population(fence_plan,fence_evidence,fence_comparisons,
        fence_investigation,query,validation_policy,budget,control);
    const auto& fence_validation=fence_population.analysis_fields.at("hypothesis_validation");
    assert(fence_validation.at("hypotheses").items().size()==1);
    const auto& fence_hypothesis=fence_validation.at("hypotheses").items().front();
    assert(fence_hypothesis.at("origin_observation_ids").items().size()==2);
    bool ordinary_supported=false,unlinked_positive_insufficient=false;
    bool unlinked_refutation_insufficient=false,linked_supported=false;
    for(const auto& row:fence_validation.at("matrix").items()) {
        const auto& id=row.at("observation_id").text();
        if(id.find("metric-ordinary")!=std::string::npos&&row.at("status").text()=="supported")
            ordinary_supported=true;
        if(id.find("metric-fence-positive")!=std::string::npos&&row.at("status").text()=="insufficient"&&
           row.at("reason").text()=="application_frame_association_unproven")unlinked_positive_insufficient=true;
        if(id.find("metric-fence-refutation")!=std::string::npos&&row.at("status").text()=="insufficient"&&
           row.at("reason").text()=="application_frame_association_unproven")unlinked_refutation_insufficient=true;
        if(id.find("metric-fence-linked")!=std::string::npos&&row.at("status").text()=="supported")
            linked_supported=true;
    }
    assert(ordinary_supported&&unlinked_positive_insufficient&&
        unlinked_refutation_insufficient&&linked_supported);

    const auto first_payload=shard_candidate("unit-1",{{"frame-1",100},{"frame-2",300}});
    const auto second_payload=shard_candidate("unit-2",{{"frame-3",1000}});
    auto first=unit_receipt("unit-1","fingerprint-1",first_payload);
    auto second=unit_receipt("unit-2","fingerprint-2",second_payload);
    bool derived_receipt_rejected=false;
    try {(void)reduce_receipts(Array{Object{{"schema","native-derived-receipt-reference/1"},
        {"codec","case-checkpoint-receipt/1"}}},Object{},control);}
    catch(const std::invalid_argument&) {derived_receipt_rejected=true;}
    assert(derived_receipt_rejected);
    Value deduped=reduce_receipts(Array{first,first},Object{},control);
    assert(deduped.at("unit_count").integer()==1);
    Value reduced=reduce_receipts(Array{first,second},Object{},control);
    assert(reduced.at("unit_count").integer()==2);
    assert(reduced.at("population_discovery").at("target_population").integer()==3);
    const auto& reduced_candidate=reduced.at("population_discovery").at("candidates").items().front();
    assert(reduced_candidate.at("affected_frames").integer()==3);
    assert(reduced_candidate.at("median_duration_ns").integer()==300); // Merge raw sample values, not shard medians.
    assert(reduced.at("groups").items().size()==1);
    assert(reduced.at("groups").items().front().at("affected_frames").integer()==3);
    assert(reduced.at("formal_groups").items().size()==1);
    assert(reduced.at("grouping_coverage").at("grouped_frames").integer()==3);
    auto first_report=first;first_report["analysis"]=Object{{"run_id","run-a"}};
    auto conflicting_report=first_report;conflicting_report["analysis"]["run_id"]="run-b";
    bool report_conflict=false;
    try {(void)reduce_receipts(Array{first_report,conflicting_report},Object{},control);}
    catch(const std::runtime_error&) {report_conflict=true;}
    assert(report_conflict); // Same statistical receipt cannot mask different business output.
    bool conflict=false;
    try {
        auto changed=first;changed["payload"]["target_observation_ids"].push("extra-id");
        (void)reduce_receipts(Array{first,changed},Object{},control);
    } catch(const std::runtime_error&) {conflict=true;}
    assert(conflict);

    Value source_b_payload=shard_candidate("unit-b",{{"frame-b",20}});
    Value operation_row=Object{{"operation_id","operation-b"},{"source_id","source-b"},
        {"source_index",0},{"side","target"},{"scope",Object{{"application","demo"},
            {"test_case_name","checkout"},{"test_case_execution_id","exec-b"},
            {"operation_name","Purchase"},{"operation_index",0}}},{"start_ns",0},{"end_ns",100},
        {"frames",Array{Object{{"thread_id",17},{"frame_identity",8},{"source_call",2},
            {"start_ns",10},{"end_ns",20},{"detection_state",0},{"source_index",0}}}}};
    source_b_payload["operation_frame_inventory"]=Object{
        {"schema","operation-frame-inventory/1"},{"operations",Array{operation_row}},
        {"unassigned_frame_observations",Array{Object{{"source_id","source-b"},
            {"source_index",0},{"thread_id",17},{"frame_identity",9},{"source_call",3},
            {"start_ns",20},{"end_ns",30},{"detection_state",-1}}}}};
    source_b_payload["scope_views"]=Array{Object{{"source_id","source-b"},
        {"observation_id","observation-b"},{"scope_index",0},{"source_index",0}}};
    auto source_b_receipt=unit_receipt("unit-b","fingerprint-b",source_b_payload);
    source_b_receipt["source_identities"]=Array{Object{{"source_id","source-b"},{"side","target"}}};
    Value operation_a=Object{{"operation_id","operation-a"},{"source_id","source-a"},
        {"source_index",0},{"side","target"},{"scope",Object{{"application","demo"},
            {"test_case_name","checkout"},{"test_case_execution_id","exec-a"},
            {"operation_name","Purchase"},{"operation_index",0}}},{"start_ns",0},{"end_ns",100},
        {"frame_count",1},{"normal_frames",1},{"anomaly_frames",0},{"unmeasured_frames",0},
        {"frames",Array{Object{{"thread_id",17},{"frame_identity",7},{"source_call",1},
            {"start_ns",10},{"end_ns",20},{"detection_state",0},{"source_index",0}}}}};
    Value source_a_payload=shard_candidate("unit-a",{{"frame-a",10}});
    source_a_payload["operation_frame_inventory"]=Object{{"schema","operation-frame-inventory/1"},
        {"operations",Array{operation_a}},{"unassigned_frame_observations",Array{}}};
    auto source_a_receipt=unit_receipt("unit-a","fingerprint-a",source_a_payload);
    source_a_receipt["source_identities"]=Array{Object{{"source_id","source-a"},{"side","target"}}};
    const Value two_source_manifest=Object{{"sources",Array{
        Object{{"source_id","source-a"},{"side","target"}},
        Object{{"source_id","source-b"},{"side","target"}}}}};
    // Normal operations are intentionally omitted under target_fault_operations.
    // Verify that contract separately before testing indices of retained rows.
    const auto normal_only=reduce_receipts(Array{source_a_receipt,source_b_receipt},
        Object{{"manifest",two_source_manifest}},control);
    assert(normal_only.at("operation_frame_inventory").at("operations").items().empty());
    assert(normal_only.at("operation_frame_inventory").at("retention").text()=="target_fault_operations");
    for(auto* receipt:{&source_a_receipt,&source_b_receipt}) {
        auto& operation=(*receipt)["payload"]["operation_frame_inventory"]["operations"].items().front();
        operation["frames"].items().front()["detection_state"]=1;
        operation["normal_frames"]=0;operation["anomaly_frames"]=1;
    }
    const auto rebased=reduce_receipts(Array{source_a_receipt,source_b_receipt},
        Object{{"manifest",two_source_manifest}},control);
    const auto& rebased_inventory=rebased.at("operation_frame_inventory");
    bool source_b_rebased=false;
    for(const auto& row:rebased_inventory.at("operations").items())if(row.at("source_id").text()=="source-b") {
        source_b_rebased=row.at("source_index").integer()==1&&
            row.at("frames").items().front().at("source_index").integer()==1;
    }
    assert(source_b_rebased);
    assert(rebased_inventory.at("unassigned_frame_observations").items().front()
        .at("source_index").integer()==1);
    assert(rebased.at("scope_views").items().front().at("source_index").integer()==1);
    assert(rebased_inventory.at("cross_execution_views").items().size()==1);
    assert(rebased_inventory.at("cross_execution_views").items().front()
        .at("target_execution_count").integer()==2);
    assert(rebased_inventory.at("cross_execution_views").items().front()
        .at("target_frame_count").integer()==2);
    // Actual ABI reduce publication, cancellation at output_encoding, then recovery.
    const auto abi_request=Value(Object{{"schema","native-analysis-unit-reduce/1"},
        {"receipts",Array{first,second}},{"frozen_input",Object{}}}).json();
    PerfsageAnalysisUnitResult abi_result{};
    assert(perfsage_reduce_analysis_units(abi_request.data(),abi_request.size(),&cancelled,&abi_result)==0);
    assert(abi_result.owner&&abi_result.data&&abi_result.size>0);
    const std::string abi_text(abi_result.data,abi_result.size);
    perfsage_analysis_unit_result_free(abi_result.owner);abi_result={nullptr,0,nullptr};
    assert(parse_json(abi_text).at("unit_count").integer()==2);
    struct EncodingCancellation {std::uint32_t* flag;bool encoding=false,completed=false;};
    EncodingCancellation encoding{&cancelled};
    const auto observer=[](void* context,const char* phase,std::uint64_t,std::uint64_t,
            std::uint64_t,std::uint64_t,std::uint64_t) noexcept {
        auto& event=*static_cast<EncodingCancellation*>(context);
        if(std::strcmp(phase,"output_encoding")==0){event.encoding=true;*event.flag=1;}
        if(std::strcmp(phase,"native_completed")==0)event.completed=true;
    };
    assert(perfsage_reduce_analysis_units_observed(abi_request.data(),abi_request.size(),&cancelled,
        &abi_result,observer,&encoding)==5);
    assert(encoding.encoding&&!encoding.completed);
    assert(abi_result.owner&&parse_json(std::string(abi_result.data,abi_result.size))
        .at("error_code").text()=="cancelled");
    perfsage_analysis_unit_result_free(abi_result.owner);abi_result={nullptr,0,nullptr};
    cancelled=0;
    EncodingCancellation overflow{&cancelled};
    // Same actual boundary and reducer, smaller cap only through this C++ seam.
    assert(bounded_analysis_unit_boundary(abi_request.data(),abi_request.size(),&cancelled,
        &abi_result,true,1,observer,&overflow)==5); // callback cancellation wins.
    assert(overflow.encoding&&!overflow.completed);
    assert(abi_result.owner&&parse_json(std::string(abi_result.data,abi_result.size))
        .at("error_code").text()=="cancelled");
    perfsage_analysis_unit_result_free(abi_result.owner);abi_result={nullptr,0,nullptr};
    cancelled=0;
    const auto status_observer=[](void* context,const char* phase,std::uint64_t,std::uint64_t,
            std::uint64_t,std::uint64_t,std::uint64_t) noexcept {
        auto& event=*static_cast<EncodingCancellation*>(context);
        if(std::strcmp(phase,"output_encoding")==0)event.encoding=true;
        if(std::strcmp(phase,"native_completed")==0)event.completed=true;
    };
    EncodingCancellation rejected{&cancelled};
    assert(bounded_analysis_unit_boundary(abi_request.data(),abi_request.size(),&cancelled,
        &abi_result,true,1,status_observer,&rejected)==2);
    assert(rejected.encoding&&!rejected.completed);
    assert(abi_result.owner&&abi_result.size<1024);
    const auto too_large=parse_json(std::string(abi_result.data,abi_result.size));
    assert(too_large.at("error_code").text()=="native_result_too_large");
    assert(too_large.at("limit_bytes").integer()==1);
    perfsage_analysis_unit_result_free(abi_result.owner);abi_result={nullptr,0,nullptr};
    assert(bounded_analysis_unit_boundary(abi_request.data(),abi_request.size(),&cancelled,
        &abi_result,true,1)==2); // ordinary reduce uses the same bounded publisher.
    assert(abi_result.owner&&parse_json(std::string(abi_result.data,abi_result.size))
        .at("error_code").text()=="native_result_too_large");
    perfsage_analysis_unit_result_free(abi_result.owner);abi_result={nullptr,0,nullptr};
    assert(bounded_analysis_unit_boundary(abi_request.data(),abi_request.size(),&cancelled,
        &abi_result,true,abi_text.size())==0);
    assert(std::string(abi_result.data,abi_result.size)==abi_text);
    perfsage_analysis_unit_result_free(abi_result.owner);abi_result={nullptr,0,nullptr};
    assert(perfsage_reduce_analysis_units(abi_request.data(),abi_request.size(),&cancelled,&abi_result)==0);
    assert(std::string(abi_result.data,abi_result.size)==abi_text);
    perfsage_analysis_unit_result_free(abi_result.owner);
    std::cout<<"native operation-comparison-population smoke tests passed\n";
}
