#include "unit_operations_detail.h"
#include "unit_json.h"
#include "unit_business.h"

#include <cassert>
#include <fstream>
#include <iterator>
#include <string>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;
using namespace perfsage::unit;
using namespace perfsage::unit::operation_analysis;

namespace {
Value read_json(const char* path) {
    std::ifstream input(path,std::ios::binary);
    assert(input.good());
    const std::string bytes((std::istreambuf_iterator<char>(input)),std::istreambuf_iterator<char>());
    return parse_json(bytes);
}

void add_source(SourceSet& sources,const std::string& id,const std::string& side,
        const std::string& execution) {
    sources.entries.emplace_back();
    sources.entries.back().descriptor=Object{{"source_id",id},{"side",side},
        {"test_case_name","checkout"},{"test_case_execution_id",execution}};
}

Value metric(const std::string& id,const std::string& metric_id,const std::string& side) {
    return Object{{"observation_id",id},{"metric_id",metric_id},{"metric_kind","jank"},
        {"metric_definition_id","jank-v1"},{"side",side},{"count",1},
        {"selection",Object{{"selected",true}}},
        {"scope",Object{{"platform","android"},{"application","demo"},
            {"test_case_name","checkout"},{"operation_name","Purchase"},{"operation_index",0}}}};
}

Value changed_resource(Value resource,const std::string& side) {
    auto& summary=resource["summary"];
    if(side=="baseline") {
        summary["median_cpu_frequency"]=1400.0;
        summary["median_cpu_max_limit"]=1800.0;
        summary["competing_running_ns"]["render"]=200;
        summary["cpu_idle_ns"]["cpu0"]=30;
        summary["io_duration_ns"]=10;
        summary["blocked_callers"]["render"]=10;
        summary["binder_pair_count"]=0;
    }
    return resource;
}

Value window_unit(const std::string& unit,const std::string& source,const std::string& observation,
        const Value& window) {
    const Value source_identity=Object{{"source_id",source},{"sha256",std::string(64,'a')},{"side","target"}};
    const Value contribution=Object{{"frame_start_ns",100},{"frame_end_ns",200},
        {"gap_start_ns",120},{"gap_end_ns",190},{"unclipped_impact_ns",60},
        {"supported",true},{"participant_count",1},{"endpoint_interval",false}};
    const Value contribution_receipt=Object{{"row",7},{"source_id",source},
        {"observation_id",observation},{"coverage_status","complete"},
        {"gap_duration_ns",70},{"contributions",Array{contribution}}};
    const Value coverage_inputs=Object{
        {"expected_scopes",Array{Object{{"source_id",source},{"observation_id",observation}}}},
        {"receipts",Array{contribution_receipt}}};
    const Value calculation=Object{{"row",7},{"window",window},{"status","analyzed"},
        {"conclusion","原因待确认"},{"frame_count",1},{"frame_decision",Value()},
        {"explanation_coverage",Object{{"basis","anomalous_fence_gap_union"},
            {"status","measured"},{"total_ns",70},{"explained_ns",30},
            {"unexplained_ns",40},{"ratio",30.0/70.0}}},
        {"details",Array{}},{"findings",Array{}},
        {"observations",Array{Object{{"source_id",source},{"observation_id",observation},
            {"frame_links",Array{Object{{"source_id",source},{"thread_id",17},
                {"frame_identity",22},{"start_ns",100},{"end_ns",200}}}}}}},
        {"fence_markers",Array{}},{"resolution_statuses",Array{}},
        {"_native_explanation_coverage_inputs",coverage_inputs}};
    const Value payload=Object{{"schema","native-analysis-unit-population-receipt/1"},
        {"analysis_status","complete"},{"complete",true},
        {"population_discovery",Object{{"schema","population-discovery/1"},
            {"target_population",0},{"candidates",Array{}},{"investigate_observation_ids",Array{}},
            {"deferred_observation_ids",Array{}}}},
        {"representative_plan",Object{{"schema","representative-selection/1"},
            {"groups",Array{}},{"representative_observation_ids",Array{}}}},
        {"deep_investigation_plan",Object{{"schema","deep-investigation-plan/1"},
            {"selected_history",Array{}},{"selected_history_query_budget",0}}},
        {"hypothesis_validation",Object{{"schema","hypothesis-validation/1"},
            {"hypotheses",Array{}},{"matrix",Array{}},{"normal_control_matrix",Array{}}}},
        {"impact_attribution",Object{{"schema","impact-attribution/2"},{"problems",Array{}}}},
        {"pattern_impact_attribution",Object{{"schema","cross-frame-pattern-impact/1"},{"patterns",Array{}}}},
        {"cross_frame_patterns",Array{}},{"groups",Array{}},{"formal_groups",Array{}},
        {"scope_views",Array{}},{"coverage",Object{}},{"grouping_coverage",Object{}},
        {"operation_frame_inventory",Object{{"schema","operation-frame-inventory/1"},
            {"operations",Array{}},{"unassigned_frame_observations",Array{}},
            {"operation_count",0},{"frame_count",0}}},
        {"operation_frame_observations",Object{{"schema","operation-frame-observations/1"},
            {"rows",Array{}},{"coverage",Array{}},{"alignment",Array{}},
            {"omitted",0},{"unscoped",0}}},
        {"operation_comparisons",Array{}},{"history_reviews",Object{
            {"version","selected-history-review/1"},{"status","not_requested"},
            {"selected_runs",Array{}},{"reviews",Array{}},{"persistence_requests",Array{}},
            {"queries",0},{"max_queries",0}}},
        {"target_observation_ids",Array{}},{"target_observation_durations",Array{}},
        {"query_request_ledger",Array{}}};
    const Value receipt=Object{{"schema","native-analysis-unit-receipt/1"},
        {"unit_identity",unit},{"analysis_fingerprint","window-fingerprint"},
        {"kind","fence-gap"},{"source_identities",Array{source_identity}},
        {"budget_receipt",Object{}},{"payload",payload}};
    const Value analysis=Object{{"schema","perfsage-vnext-analysis/1"},{"status","succeeded"},
        {"run_id","window-run"},{"analysis_fingerprint","window-fingerprint"},
        {"sources",Array{source_identity}},{"metrics",Array{}},{"metric_associations",Array{}},
        {"findings",Array{}},{"decisions",Array{}},{"optimizations",Array{}},
        {"comparison_contract",Object{}},{"ledgers",Object{}},
        {"window_calculations",Array{calculation}}};
    return Object{{"schema","native-analysis-unit-receipt/1"},{"receipt",receipt},{"analysis",analysis}};
}

std::shared_ptr<const ScopeEvidence> measured_scope(const ScopeDescriptor& descriptor,Value resources) {
    auto evidence=std::make_shared<ScopeEvidence>();
    evidence->scope=descriptor;evidence->unknown_ns=0;
    evidence->metadata=Object{{"coverage",Object{{"complete",true}}},
        {"resource_measurements",std::move(resources)}};
    return evidence;
}

class EmptyQueryPort final:public ScopeQueryPort {
public:
    std::shared_ptr<const ScopeEvidence> query(const ScopeRequest&) override {return nullptr;}
};

void resource_measurement_comparison_keeps_incomplete_fields_unknown(const char* fixture_path) {
    const auto fixture=read_json(fixture_path);
    const auto resource=fixture.at("resource_measurements");
    SourceSet sources;add_source(sources,"target-source","target","exec-target");
    add_source(sources,"baseline-source","baseline","exec-baseline");
    ScopePlan scopes;
    ScopeDescriptor target;target.ordinal=0;target.source_index=0;target.start_ns=100;target.end_ns=200;
    target.observation=metric("target-observation","metric-target","target");
    ScopeDescriptor baseline;baseline.ordinal=1;baseline.source_index=1;baseline.start_ns=100;baseline.end_ns=200;
    baseline.observation=metric("baseline-observation","metric-baseline","baseline");
    scopes.scopes={target,baseline};
    EvidenceSet evidence;evidence.scopes={measured_scope(target,changed_resource(resource,"target")),
        measured_scope(baseline,changed_resource(resource,"baseline"))};
    Value comparison_input=Object{{"comparison_context",Object{{"matched_pairs",Array{
        Object{{"target_metric_id","metric-target"},{"baseline_metric_id","metric-baseline"}}}}}}};
    Value budget=Object{};
    auto comparison=plan_comparisons(sources,scopes,evidence,comparison_input,Value::object(),budget,ControlView{});
    assert(comparison.items.size()==1);
    const auto& resource_delta=comparison.items.front().comparison.at("resource_delta");
    assert(resource_delta.at("median_cpu_frequency_delta").json()=="400.0");
    assert(resource_delta.at("competing_running_delta_ns").at("render").integer()==200);

    auto partial_target=changed_resource(resource,"target");
    partial_target["coverage"]["median_cpu_frequency"]["status"]="unavailable";
    partial_target["coverage"]["median_cpu_frequency"]["known_ns"]=0;
    partial_target["coverage"]["median_cpu_frequency"]["unknown_ns"]=100;
    partial_target["coverage"]["median_cpu_frequency"]["complete"]=false;
    evidence.scopes[0]=measured_scope(target,std::move(partial_target));
    budget=Object{};
    comparison=plan_comparisons(sources,scopes,evidence,comparison_input,Value::object(),budget,ControlView{});
    const auto& unknown= comparison.items.front().comparison.at("resource_delta");
    assert(unknown.at("median_cpu_frequency_delta").null());
    const auto* complete=std::get_if<bool>(
        &comparison.items.front().comparison.at("resource_delta_coverage")
            .at("median_cpu_frequency").at("complete").data);
    assert(complete&&!*complete);
}

void operation_inventory_keeps_normal_anomalous_and_unmeasured_frames() {
    SourceSet sources;add_source(sources,"target-a","target","exec-a");
    add_source(sources,"target-b","target","exec-b");
    ScopePlan scopes;auto frames=std::make_shared<FrameDirectory>();
    const std::int64_t states_a[]={0,1,-1};
    const std::int64_t states_b[]={0,1};
    for(std::size_t source=0;source<2;++source) {
        const std::size_t count=source==0?3U:2U;
        for(std::size_t i=0;i<count;++i) {
            const auto state=source==0?states_a[i]:states_b[i];
            frames->rows.push_back(FrameDirectoryRow{source,17,
                static_cast<std::int64_t>(source*10+i),static_cast<std::int64_t>(i),
                static_cast<std::int64_t>(i*20),static_cast<std::int64_t>(i*20+10),0,state});
        }
    }
    scopes.frames=std::move(frames);
    Array operations;
    for(const auto& row:Array{Value(Object{{"source_id","target-a"},{"side","target"},
                {"start_us",0},{"end_us",100},{"scope",Object{{"application","demo"},
                    {"test_case_name","checkout"},{"test_case_execution_id","exec-a"},
                    {"operation_name","Purchase"},{"operation_index",0}}}}),
            Value(Object{{"source_id","target-b"},{"side","target"},
                {"start_us",0},{"end_us",100},{"scope",Object{{"application","demo"},
                    {"test_case_name","checkout"},{"test_case_execution_id","exec-b"},
                    {"operation_name","Purchase"},{"operation_index",0}}}})})operations.push_back(row);
    const Value input=Object{{"operations",std::move(operations)}};
    const auto inventory=build_operation_inventory(sources,scopes,EvidenceSet{},input,ControlView{});
    const auto& document=inventory.document;
    assert(document.at("operation_count").integer()==2);
    assert(document.at("frame_count").integer()==5);
    assert(document.at("normal_frames").integer()==2);
    assert(document.at("anomaly_frames").integer()==2);
    assert(document.at("unknown_frames").integer()==1);
    const auto& operation_rows=document.at("operations").items();
    assert(operation_rows.size()==2);
    assert(operation_rows[0].at("source_id").text()=="target-a");
    assert(operation_rows[0].at("unmeasured_frames").integer()==1);
    const auto& observations=document.at("operation_frame_observations").at("rows").items();
    assert(observations.size()==5);
    assert(observations[0].at("source_id").text()=="target-a");
    assert(observations[2].at("detection_state").integer()==-1);
    assert(observations[3].at("source_id").text()=="target-b");
}

void startup_phase_statistics_preserve_target_baseline_coverage() {
    ScopePlan scopes;
    const auto startup=[](std::int64_t duration,const std::string& side) {
        return Value(Object{{"application_name","demo"},{"startup_platform","aosp"},{"side",side},
            {"start_ns",100},{"end_ns",100+duration},
            {"startup_flow",Array{Value(Object{{"start_boundary","application_start"},
                {"end_boundary","first_frame"},{"duration_ns",duration}})}}});
    };
    ScopeDescriptor target;target.ordinal=0;target.source_index=0;target.start_ns=100;target.end_ns=200;
    target.purpose="startup";target.observation=startup(100,"target");
    ScopeDescriptor baseline;baseline.ordinal=1;baseline.source_index=1;baseline.start_ns=100;baseline.end_ns=180;
    baseline.purpose="startup";baseline.observation=startup(80,"baseline");
    scopes.scopes={target,baseline};
    ComparisonPlan comparisons;
    comparisons.operation_bindings=Array{
        Value(Object{{"scope_index",0},{"source_id","target-source"},{"side","target"}}),
        Value(Object{{"scope_index",1},{"source_id","baseline-source"},{"side","baseline"}})};
    ComparisonItem pair;pair.target_scope=0;pair.baseline_scopes={1};
    pair.comparison=Object{{"status","cohort"},{"basis","population_cohort"}};
    comparisons.items.push_back(pair);
    const Value window=Object{{"row",9},{"application_name","demo"},
        {"start_ms",0.0},{"end_ms",1000.0}};
    scopes.external_frame_resolution.push(Object{{"row",9},{"window",window},
        {"status","automatic_guest_startup_uniquely_associated"}});
    InvestigationResults investigation;investigation.diagnostics=Object{{"status","complete"}};
    EmptyQueryPort query;Value budget=Object{};
    const auto output=validate_population(scopes,EvidenceSet{},comparisons,investigation,query,
        Value::object(),budget,ControlView{});
    const auto& calculations=output.analysis_fields.at("startup_calculations");
    assert(calculations.at("status").text()=="PASS");
    assert(calculations.at("execution_summary").at("startup_count").integer()==2);
    assert(calculations.at("stage_statistics").items().size()==1);
    const auto& stage=calculations.at("stage_statistics").items().front();
    assert(stage.at("target_median_duration_ns").integer()==100);
    assert(stage.at("baseline_median_duration_ns").integer()==80);
    assert(stage.at("duration_delta_ns").integer()==20);
    const auto* causal_claim=std::get_if<bool>(&stage.at("causal_claim").data);
    assert(causal_claim&&!*causal_claim);
    assert(calculations.at("windows").items().size()==1);
    assert(calculations.at("windows").items().front().at("status").text()=="matched");
    assert(calculations.at("execution_summary").at("cache_hits_status").text()=="unavailable");
}

void fence_window_projection_keeps_scoped_coverage_unknown() {
    ScopePlan scopes;ScopeDescriptor descriptor;descriptor.ordinal=0;descriptor.source_index=0;
    descriptor.tid=17;descriptor.start_ns=100;descriptor.end_ns=200;descriptor.purpose="fence_window";
    descriptor.observation=Object{{"row",7},{"observation_id","frame-a"},
        {"start_ns",100},{"end_ns",200},{"application","demo"},
        {"frame_decision",Object{{"kind","fence_frame"}}}};
    descriptor.frame_links.push_back(FrameLink{17,22,100,200,"application"});
    scopes.scopes.push_back(descriptor);
    ComparisonPlan comparisons;comparisons.operation_bindings=Array{
        Value(Object{{"scope_index",0},{"source_id","source-a"},{"side","target"}})};
    InvestigationResults investigation;
    investigation.display_evidence=Object{{"fence_window_contributions",Array{
        Value(Object{{"row",7},{"source_id","source-a"},{"observation_id","frame-a"},
            {"coverage_status","complete"},{"gap_duration_ns",70},{"contributions",Array{
                Value(Object{{"frame_start_ns",100},{"frame_end_ns",200},
                    {"gap_start_ns",120},{"gap_end_ns",190},{"unclipped_impact_ns",60},
                    {"supported",true},{"participant_count",1},{"endpoint_interval",false}})}}})}}};
    EmptyQueryPort query;Value budget=Object{};
    const auto output=validate_population(scopes,EvidenceSet{},comparisons,investigation,query,
        Value::object(),budget,ControlView{});
    const auto& rows=output.analysis_fields.at("window_calculations").items();
    assert(rows.size()==1);
    assert(rows.front().at("row").integer()==7);
    assert(rows.front().at("frame_count").integer()==1);
    assert(rows.front().at("status").text()=="analyzed");
    assert(rows.front().at("explanation_coverage").at("status").text()=="measured");
    assert(rows.front().at("explanation_coverage").at("explained_ns").integer()==30);
    assert(rows.front().at("frame_decision").at("explanation_coverage").at("unexplained_ns").integer()==40);

    investigation.display_evidence=Object{};
    const auto incomplete=validate_population(scopes,EvidenceSet{},comparisons,investigation,query,
        Value::object(),budget,ControlView{});
    assert(incomplete.analysis_fields.at("window_calculations").items().front()
        .at("explanation_coverage").at("status").text()=="insufficient");
}

void fence_coverage_is_recomputed_from_raw_rows_after_unit_merge() {
    const Value window=Object{{"row",7},{"start_ms",1.0},{"end_ms",2.0}};
    const Value frozen=Object{{"kind","fence-gap"},{"analysis_fingerprint","window-fingerprint"},
        {"manifest",Object{{"run_id","window-run"},{"config",Object{}},{"sources",Array{
            Object{{"source_id","source-a"},{"sha256",std::string(64,'a')},{"side","target"}},
            Object{{"source_id","source-b"},{"sha256",std::string(64,'a')},{"side","target"}}}},
            {"metrics",Array{}},{"window_rows",Array{window}}}}};
    const auto merged=reduce_receipts(Array{
        window_unit("unit-a","source-a","frame-a",window),
        window_unit("unit-b","source-b","frame-b",window)},frozen,ControlView{});
    const auto& rows=merged.at("window_calculations").items();
    assert(rows.size()==1);
    const auto& coverage=rows.front().at("explanation_coverage");
    assert(coverage.at("status").text()=="measured");
    assert(coverage.at("total_ns").integer()==70);
    assert(coverage.at("explained_ns").integer()==30);
    assert(coverage.at("unexplained_ns").integer()==40);
    const auto* calculation_fields=std::get_if<Object>(&rows.front().data);
    assert(calculation_fields&&!calculation_fields->count("_native_explanation_coverage_inputs"));
}

void empty_reduction_keeps_frozen_fence_and_startup_rows_failed() {
    const Value fence_window=Object{{"row",3},{"start_ms",1.0},{"end_ms",2.0}};
    const Value fence_input=Object{{"kind","fence-gap"},{"analysis_fingerprint","empty-fence"},
        {"manifest",Object{{"run_id","fence-run"},{"sources",Array{}},{"window_rows",Array{fence_window}}}}};
    const auto fence=reduce_receipts(Array{},fence_input,ControlView{});
    assert(fence.at("status").text()=="failed");
    assert(fence.at("window_calculations").items().size()==1);
    assert(fence.at("window_calculations").items().front().at("status").text()=="failed");
    assert(fence.at("window_calculations").items().front().at("explanation_coverage").at("status").text()=="insufficient");

    const Value startup_window=Object{{"row",4},{"application_name","demo"},
        {"start_ms",1.0},{"end_ms",2.0}};
    const Value startup_input=Object{{"kind","startup"},{"analysis_fingerprint","empty-startup"},
        {"manifest",Object{{"run_id","startup-run"},{"sources",Array{}},
            {"window_rows",Array{startup_window}}}}};
    const auto startup=reduce_receipts(Array{},startup_input,ControlView{});
    assert(startup.at("status").text()=="failed");
    assert(startup.at("startup_calculations").at("status").text()=="FAIL");
    assert(startup.at("startup_calculations").at("windows").items().size()==1);
    assert(startup.at("startup_calculations").at("windows").items().front().at("status").text()=="failed");
}
}

void application_lenses_keep_availability_and_leaf_running_facts() {
    const auto finding=[](const char* side,std::int64_t running){
        Array functions{
            Object{{"id",1},{"parent_id",Value()},{"name","parent"},{"states_ns",Object{{"running",9000000}}}},
            Object{{"id",2},{"parent_id",1},{"name","work 12"},{"states_ns",Object{{"running",running}}}}};
        Value hypothesis=Object{{"mechanism","function_load"},{"supply_counterfactual",Object{{"supply_ratio",0.5}}}};
        return Value(Object{{"side",side},{"metric_kind","jank"},{"scope",Object{{"application","com.example.app"}}},
            {"result",Object{{"functions",std::move(functions)}}},{"hypotheses",Array{hypothesis}}});
    };
    Value analysis=Object{{"sources",Array{}},{"metrics",Array{}},{"findings",Array{finding("target",4000000),finding("baseline",2000000)}},
        {"metric_associations",Array{}},{"present_fence_quality",Array{}}};
    project_business_result(analysis,Object{{"config",Object{}},{"sources",Array{}}});
    const auto& lenses=analysis.at("application_resource_lenses").items();assert(lenses.size()==2);
    assert(lenses[0].at("lens").text()=="compute_supply");
    assert(lenses[0].at("target_coverage").at("available_count").integer()==1);
    const auto& function=lenses[1].at("comparison_rows").items().front();
    assert(function.at("item").text()=="work {n}");
    assert(std::get<double>(function.at("target_value").data)==4.0);
    assert(std::get<double>(function.at("baseline_value").data)==2.0);
    assert(std::get<double>(function.at("delta").data)==2.0);
}

int main(int argc,char** argv) {
    assert(argc==2);
    resource_measurement_comparison_keeps_incomplete_fields_unknown(argv[1]);
    operation_inventory_keeps_normal_anomalous_and_unmeasured_frames();
    startup_phase_statistics_preserve_target_baseline_coverage();
    fence_window_projection_keeps_scoped_coverage_unknown();
    fence_coverage_is_recomputed_from_raw_rows_after_unit_merge();
    empty_reduction_keeps_frozen_fence_and_startup_rows_failed();
    application_lenses_keep_availability_and_leaf_running_facts();
}
