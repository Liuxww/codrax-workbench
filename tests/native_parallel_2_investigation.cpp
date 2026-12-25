#include "unit_scope_identity.h"
#include "analysis_evidence.h"
#include "unit_investigation.h"
#include "frame_work_analysis.h"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>

using namespace perfsage;
using namespace perfsage::unit;
using I=std::int64_t;
using facts::Array;
using facts::Object;
using facts::Value;

namespace {
void require(bool condition,const char* message) {
    if(!condition)throw std::runtime_error(message);
}
void family_coverage(facts::Store& store,const char* name,const char* status,bool complete) {
    auto& coverage=store.metadata["fact_family_coverage"];
    if(coverage.null())coverage=Object{};
    if(coverage["families"].null())coverage["families"]=Object{};
    store.metadata["fact_family_coverage"]["families"][name]=Object{
        {"status",status},{"row_count",I(1)},{"complete",complete}};
}
Value policy(Value constraints=Value::object()) {
    Value result=Object{{"function_load_min_duration_ms",0.1},
        {"function_load_min_running_ratio",0.05},{"mechanism_min_impact_ms",0.1},
        {"mechanism_min_impact_ratio",0.05},{"explanation_minimum_ms",0.1},
        {"explanation_min_duration_ms",0.1},{"network_min_duration_ms",0.1},
        {"supply_threshold_ms",0.1},{"sleep_supply_ratio_threshold",0.6},
        {"low_priority_min_duration_ms",0.1},{"low_priority_min_runnable_ratio",0.5},
        {"_constraints",std::move(constraints)},
        {"_query_budget",Object{{"max_investigation_nodes",I(0)},
            {"max_wakeup_depth",I(0)},{"sleep_wakeup_min_duration_us",0.0}}},
        {"_native_execution",Object{{"unit_identity","synthetic-unit"},
            {"analysis_fingerprint","synthetic-analysis"},{"continuation",Object{}},
            {"continuation_request",Value()}}}};
    return result;
}
SourceEntry source_entry(const std::shared_ptr<facts::Store>& store,const char* id,const char* side) {
    SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=Object{{"source_id",id},{"sha256",std::string(64,'a')},
        {"side",side},{"role",side},{"status","available"},{"platform","aosp"},
        {"trace_id",std::string("trace-")+id}};
    return source;
}
std::shared_ptr<facts::Store> function_store(I tid,I start,I end,I call_start,I call_end,
        const std::string& function_name) {
    auto store=std::make_shared<facts::Store>();
    store->names[tid]="app.main";store->processes[tid]=100;
    store->states[tid]={{start,end,1,1,0,1}};
    store->functions[tid]={facts::Function{call_start,call_end,2,2,tid,0,100,-1,
        function_name,{},false,true}};
    return store;
}
ScopeDescriptor simple_scope(std::size_t ordinal,std::size_t source_index,I tid,
        I start,I end,const char* id) {
    ScopeDescriptor scope;scope.ordinal=ordinal;scope.source_index=source_index;
    scope.tid=tid;scope.start_ns=start;scope.end_ns=end;
    scope.observation=Object{{"observation_id",id},{"id",id},{"trace_id","synthetic"},
        {"metric",Object{{"metric_kind","jank"},{"count",I(1)}}}};
    scope.purpose="jank";return scope;
}
void assert_scheduler_snapshot_constraints() {
    for(const auto* platform:{"guest","all","aosp"})for(const auto* info:{"1,100,1,0,0","1,100,1,0"}) {
        auto store=function_store(10,990000000,1150000000,1001000000,1121000000,"Work");
        store->next_info.append("10",990000000,info,1);
        store->next_info.append("10",1130000000,info,4);
        require(store->next_info.texts.size()==1,"scheduler payload shared across snapshots");
        SourceSet sources;sources.entries.push_back(source_entry(store,"snapshots","target"));
        sources.entries[0].descriptor["analysis_platform"]=platform;
        ControlView control{};Value budget=Value::object();
        auto query=make_scope_queries(sources,Value::object(),budget,control);
        ScopeRequest request;request.source_index=0;request.tid=10;request.profile="all";
        request.ranges={{10,1001000000,1121000000}};
        request.identity=make_scope_identity(simple_scope(0,0,10,1001000000,1121000000,"snapshot"));
        const auto evidence=query->query(request);
        const auto& context=evidence->metadata.at("constraint_context");
        const bool expected=std::string(platform)!="aosp"&&std::string(info)=="1,100,1,0,0";
        if(expected) {
            const Value epochs=Array{Object{{"raw",info},{"format","harmony_next_info_5_6"},
                {"allowed_cpus",Array{I(0)}},{"load",I(100)},{"sched_group",I(1)},
                {"ices_boost",false},{"smt_expel",I(0)},{"cgroup_id",Value()},
                {"start_ns",I(1001000000)},{"end_ns",I(1121000000)},{"source_lines",Array{I(1),I(4)}}}};
            require(context.at("next_info_epochs").json()==epochs.json(),"snapshots clip to the requested bracket");
            const Value running=Array{Object{{"cpu",I(0)},{"thread_id",I(10)},
                {"start_ns",I(1001000000)},{"end_ns",I(1121000000)}}};
            require(context.at("constraint_cpu_running").json()==running.json(),"snapshot occupancy uses the same scope");
            require(context.at("constraint_runnable_intervals").items().empty(),"Running is not Runnable");
        } else require(context.null()||context.at("next_info_epochs").null(),"platform and malformed snapshots are not guessed");
        for(const auto& span:std::vector<ThreadRange>{{10,980000000,989000000},{10,1131000000,1140000000}}) {
            request.ranges={span};
            request.identity=make_scope_identity(simple_scope(0,0,10,span.start_ns,span.end_ns,"outside-snapshot"));
            const auto outside=query->query(request);
            const auto& outside_context=outside->metadata.at("constraint_context");
            require(outside_context.null()||outside_context.at("next_info_epochs").null()||
                outside_context.at("next_info_epochs").items().empty(),
                "snapshots never extrapolate beyond two matching witnesses");
        }
    }
}
void assert_fence_scope_identity_fingerprint() {
    ScopeDescriptor scope;scope.ordinal=4;scope.source_index=2;scope.tid=100;
    scope.start_ns=100;scope.end_ns=200;
    const Value decision=Object{{"kind","long_frame"},{"candidate_frames",Array{
        Object{{"frame_identity","first"},{"start_ns",I(100)},{"end_ns",I(200)}}}}};
    scope.observation=Object{{"window",Object{{"kind","fence-gap"},{"row",I(12)}}},
        {"source_id","S"},{"observation_id","observation-S-12"},
        {"metric",Object{{"metric_kind","jank"},{"count",I(2)}}},
        {"pipeline_parent_frame",Object{{"source_call_index",I(7)}}},
        {"pipeline_stage",Object{{"role","render"}}},
        {"future_metadata",Object{{"incarnation",I(3)}}}};
    const auto fingerprint=fingerprint_frame_decision(decision);
    assign_scope_frame_decision(scope,fingerprint);
    auto legacy=make_scope_identity(scope);
    legacy["observation"]=scope.observation;legacy["observation"]["frame_decision"]=decision;
    const auto compact=make_scope_identity(scope);
    require(compact.at("observation").at("frame_decision").null(),"identity omits only heavy Fence decision");
    require(scope.observation.at("frame_decision").null()&&planned_frame_decision(scope).json()==decision.json(),"native business scope borrows complete immutable decision");
    require(compact.at("observation").at("frame_decision_ref").text()=="fence-planned-decision/1/sha256:"+sha256_bytes(decision.json()),
        "ref fingerprints exact canonical planned decision");
    require(same_scope_identity(legacy,compact),"legacy full and compact identities authorize the same exact scope");
    auto consistent=legacy;consistent["observation"]["frame_decision_ref"]=compact.at("observation").at("frame_decision_ref");
    require(same_scope_identity(consistent,compact),"consistent legacy full plus ref remains compatible");
    auto substituted=compact;substituted["observation"]["frame_decision_ref"]="fence-planned-decision/1/sha256:"+std::string(64,'a');
    require(!same_scope_identity(substituted,compact),"well-formed substituted fingerprint cannot authorize the original decision");
    auto other=scope.observation;std::get<Object>(other.data).erase("frame_decision");
    auto retained=compact.at("observation");std::get<Object>(retained.data).erase("frame_decision_ref");
    require(other.json()==retained.json(),"all non-decision observation fields preserved without whitelist");
    auto changed=legacy;changed["observation"]["frame_decision"]["candidate_frames"].items()[0]["end_ns"]=I(201);
    require(!same_scope_identity(changed,compact),"different planned decision cannot authorize identical other scope fields");
    auto row=compact;row["observation"]["window"]["row"]=I(13);
    require(!same_scope_identity(row,compact),"different Excel row remains a different identity");
    auto source=compact;source["observation"]["source_id"]="other";
    require(!same_scope_identity(source,compact),"different source remains a different identity");
    const auto rejects=[](const Value& input) {
        try {canonical_scope_identity(input);return false;}catch(const std::invalid_argument&){return true;}
    };
    auto conflict=changed;conflict["observation"]["frame_decision_ref"]=compact.at("observation").at("frame_decision_ref");
    require(rejects(conflict),"full snapshot and conflicting compact ref rejected");
    for(const Value& forged:{Value(),Value(I(1)),Value(Array{}),Value(Object{}),Value("other/1/sha256:"+std::string(64,'a')),
            Value("fence-planned-decision/1/sha256:"+std::string(64,'Z'))}) {
        auto bad=compact;bad["observation"]["frame_decision_ref"]=forged;
        require(rejects(bad),"malformed or unknown compact reference rejected");
    }
    for(const Value& bad:{Value(),Value(Array{}),Value(I(1)),Value("scope")}) {
        require(rejects(bad),"non-object scope input safely rejected");
        auto wrong=compact;wrong["observation"]=bad;
        require(rejects(wrong),"non-object observation safely rejected");
        bool rejected=false;try{canonical_request_identity(bad);}catch(const std::invalid_argument&){rejected=true;}
        require(rejected,"non-object request identity safely rejected");
    }
    // Legal window rows do not have to repeat the task kind or scope purpose.
    auto no_kind=legacy;std::get<Object>(no_kind["observation"]["window"].data).erase("kind");
    auto no_kind_scope=scope;std::get<Object>(no_kind_scope.observation["window"].data).erase("kind");
    require(same_scope_identity(no_kind,make_scope_identity(no_kind_scope)),"known compact peer normalizes legacy row without kind");
    require(same_scope_observation(no_kind.at("observation"),no_kind_scope),"trusted native Fence context normalizes old observation without kind");
    const Value old_key=Object{{"purpose","fence_application_frame"},{"original_scope_identity",no_kind},
        {"original_observation",no_kind.at("observation")}};
    const auto compact_no_kind=make_scope_identity(no_kind_scope);
    const Value new_key=Object{{"purpose","fence_application_frame"},{"original_scope_identity",compact_no_kind},
        {"original_observation",compact_no_kind.at("observation")}};
    require(canonical_request_identity(old_key).json()==canonical_request_identity(new_key).json(),
        "explicit Fence request purpose closes standalone old/new request fingerprints");
    auto mutated=scope;mutated.observation["frame_decision"]=decision;mutated.observation["frame_decision"]["kind"]="tampered";
    bool mutation_rejected=false;try{make_scope_identity(mutated);}catch(const std::invalid_argument&){mutation_rejected=true;}
    require(mutation_rejected,"mutated legacy full cannot reuse stale trusted reference");
    auto clone=scope;clone.observation["purpose"]="pre_frame";
    require(clone.frame_decision_identity==scope.frame_decision_identity,"native clone shares plan-lifetime immutable fingerprint");
    std::vector<ScopeDescriptor> clones(128,scope);
    for(const auto& copy:clones)require(&planned_frame_decision(copy)==&planned_frame_decision(scope)&&
        copy.observation.at("frame_decision").null(),"all scope clones share one immutable full decision");
    auto replacement=decision;replacement["kind"]="short_frames";
    assign_scope_frame_decision(clone,fingerprint_frame_decision(replacement));
    require(!same_scope_identity(make_scope_identity(clone),compact),"replan refreshes the native cached fingerprint");
    require(planned_frame_decision(scope).json()==decision.json(),"replan does not mutate sibling snapshot");
    const Value old_request=Object{{"original_scope_identity",legacy},{"original_observation",legacy.at("observation")},{"purpose","fence"}};
    const Value new_request=Object{{"original_scope_identity",compact},{"original_observation",scope_observation_identity(scope)},{"purpose","fence"}};
    require(same_request_identity(old_request,new_request),"promotion/restore old full request matches compact request");
    auto wrong=old_request;wrong["original_observation"]["frame_decision"]["kind"]="other";
    require(!same_request_identity(wrong,new_request),"promotion cannot bypass changed decision via observation wrapper");
    ScopeDescriptor ordinary;ordinary.observation=Object{{"metric",Object{{"metric_kind","jank"}}},{"frame_decision",decision}};
    require(make_scope_identity(ordinary).at("observation").json()==ordinary.observation.json(),"non-Fence scopes retain legacy identity bytes");
}

void assert_resource_contract() {
    constexpr I us=1000;
    facts::Store store;store.names[10]="app.main";store.processes[10]=100;
    store.states[10]={{0,1000*us,1,1,0,1}};store.names[20]="RenderThread";
    store.processes[20]=100;store.states[20]={{0,400*us,2,2,0,1}};
    store.timelines["cpu_frequencies"][0]={{0,1200000,0,1,0}};
    store.timelines["cpu_frequency_limits"][0]={{0,300000,1800000,1,0}};
    store.metadata["interrupt_intervals"]=Array{Object{{"start_ns",I(100*us)},
        {"end_ns",I(200*us)},{"cpu",I(0)},{"family","hwirq"},{"vector",I(44)}}};
    store.metadata["cpu_idle_intervals"]=Array{Object{{"start_ns",I(800*us)},
        {"end_ns",I(900*us)},{"cpu",I(0)}}};
    store.metadata["io_intervals"]=Array{Object{{"issuer_tid",I(10)},
        {"start_ns",I(400*us)},{"end_ns",I(500*us)}}};
    store.metadata["blocked_reasons"]=Object{{"10",Array{Object{{"timestamp_ns",I(650*us)},
        {"wait_start_ns",I(600*us)},{"wait_end_ns",I(700*us)},{"caller","Mutex::wait"}}}}};
    store.metadata["binder_pairs"]=Object{{"status","observed"},{"pairs",Array{Object{
        {"sender_tid",I(10)},{"receiver_tid",I(20)},{"start_ns",I(710*us)},{"end_ns",I(760*us)}}}}};
    for(const auto* family:{"scheduler","cpu_frequency","cpu_frequency_limits","interrupts",
            "cpu_idle","io_intervals","blocked_reasons","binder"})
        family_coverage(store,family,"available",true);
    family_coverage(store,"file_io","unavailable",false);
    family_coverage(store,"bio_latency","unavailable",false);

    const auto value=analysis::resource_measurements(store,10,{{0,1000*us}});
    require(value.at("schema").text()=="native-resource-measurements/1","resource schema");
    const auto& summary=value.at("summary");const auto& coverage=value.at("coverage");
    for(const auto* key:{"median_cpu_frequency","median_cpu_max_limit","competing_running_ns",
            "interrupt_ns","cpu_idle_ns","io_duration_ns","blocked_callers","binder_pair_count"}) {
        require(!summary.at(key).null(),"resource summary key missing");
        require(coverage.at(key).at("requested_ns").integer()==1000*us,"resource requested coverage");
        require(coverage.at(key).at("known_ns").integer()==1000*us,"resource known coverage");
        require(coverage.at(key).at("unknown_ns").integer()==0,"resource unknown coverage");
        require(std::get<bool>(coverage.at(key).at("complete").data),"resource coverage completeness");
    }
    require(summary.at("median_cpu_frequency").data.index()==6,"frequency should be numeric");
    require(summary.at("competing_running_ns").at("RenderThread").integer()==400*us,"competing Running");
    require(summary.at("interrupt_ns").at("hwirq:44").integer()==100*us,"interrupt attribution");
    require(summary.at("cpu_idle_ns").at("cpu:0").integer()==100*us,"CPU idle attribution");
    require(summary.at("io_duration_ns").integer()==100*us,"I/O duration");
    require(summary.at("blocked_callers").at("Mutex::wait").integer()==1,"blocked caller");
    require(summary.at("binder_pair_count").integer()==1,"Binder pair count");

    facts::Store missing;missing.states[10]={{0,1000*us,1,1,0,1}};
    const auto unavailable=analysis::resource_measurements(missing,10,{{0,1000*us}});
    require(unavailable.at("summary").at("median_cpu_frequency").null(),"missing frequency must stay null");
    require(unavailable.at("coverage").at("median_cpu_frequency").at("known_ns").integer()==0,
        "missing frequency must not claim known coverage");
    require(unavailable.at("coverage").at("median_cpu_frequency").at("unknown_ns").integer()==1000*us,
        "missing frequency must remain unknown");
}
void assert_constraints_and_complete_finding() {
    auto store=function_store(10,0,100000000,10000000,50000000,"SkCodec::getPixels");
    SourceSet sources;sources.entries.push_back(source_entry(store,"function-trace","target"));
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value query_policy=Value::object();
    Value budget=Value::object();auto query=make_scope_queries(sources,query_policy,budget,control);
    ScopePlan plan;plan.scopes.push_back(simple_scope(0,0,10,0,100000000,"target:0"));
    auto measured=measure_scopes(plan,*query,control);ComparisonPlan comparison;
    auto result=investigate_scopes(sources,plan,measured,comparison,*query,policy(),budget,control);
    require(result.findings.items().size()==1,"one full finding");
    const auto& finding=result.findings.items()[0];
    for(const auto* field:{"functions","resource_context","frame_timeline","frame_trace_window",
            "decision_ids","selection","investigation_plan","analysis_depth",
            "validation_hypotheses","source_status"})
        require(!finding.at(field).null(),field);
    require(!finding.at("sleep_investigation").null()||finding.at("states_ns").at("sleep").integer()==0,
        "Sleep evidence needs an investigation; pure Running has no wait chain");
    require(!result.decisions.items().empty(),"separate global decisions");
    require(!result.explanation_receipts.items().empty(),"mechanism receipts");
    for(const auto& receipt:result.explanation_receipts.items()) {
        require(!receipt.at("mechanism").text().empty(),"receipt mechanism");
        require(std::holds_alternative<Array>(receipt.at("checked_fact_families").data),"receipt fact families");
        require(std::holds_alternative<Object>(receipt.at("coverage").data),"receipt coverage");
        require(std::holds_alternative<Object>(receipt.at("budget").data),"receipt budget");
        require(std::holds_alternative<Array>(receipt.at("gaps").data),"receipt gaps");
    }

    auto excluded_policy=policy(Object{{"allowed_thread_ids",Array{I(10)}},
        {"exclude_mechanisms",Array{"function_load"}}});
    auto excluded=investigate_scopes(sources,plan,measured,comparison,*query,
        excluded_policy,budget,control);
    require(excluded.findings.items()[0].at("primary_conclusion").at("status").text()!="supported",
        "excluded mechanism cannot support primary");
    bool exact_exclusion=false;
    for(const auto& receipt:excluded.explanation_receipts.items())
        if(receipt.at("mechanism").text()=="function_load")
            exact_exclusion=receipt.at("status").text()=="not_checked"&&
                receipt.at("gaps").items()[0].text()=="mechanism_excluded_by_constraint";
    require(exact_exclusion,"excluded mechanism receipt");

    auto thread_policy=policy(Object{{"allowed_thread_ids",Array{I(99)}},
        {"exclude_mechanisms",Array{}}});
    auto disallowed=investigate_scopes(sources,plan,measured,comparison,*query,
        thread_policy,budget,control);
    require(disallowed.findings.items()[0].at("primary_conclusion").at("status").text()=="insufficient",
        "disallowed thread is unassessed");
    for(const auto& receipt:disallowed.explanation_receipts.items())
        require(receipt.at("status").text()=="not_checked","disallowed thread receipts");
}
void assert_candidate_facts_are_emitted_when_model_is_disabled() {
    auto store=function_store(10,0,100000000,10000000,20000000,"SkCodec::getPixels");
    SourceSet sources;sources.entries.push_back(source_entry(store,"candidate-trace","target"));
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    ScopePlan plan;auto scope=simple_scope(0,0,10,0,100000000,"candidate-observation");
    scope.observation["metric"]["metric_id"]="candidate-metric";
    scope.observation["metric"]["scope"]=Object{{"threshold_ms",16.0}};
    plan.scopes.push_back(std::move(scope));
    const auto evidence=measure_scopes(plan,*query,control);ComparisonPlan comparison;
    auto analysis_policy=policy();analysis_policy["_model_candidate_policy"]=Object{
        {"enabled",false},{"max_deterministic_explained_ratio",0.30},
        {"min_residual_duration_ms",5.0}};
    const auto result=investigate_scopes(sources,plan,evidence,comparison,*query,
        analysis_policy,budget,control);
    const auto& candidates=result.model_candidates;
    require(candidates.at("schema").text()=="codrax-candidate-facts/1","candidate facts schema");
    require(candidates.at("status").text()=="complete","candidate facts complete status");
    require(candidates.at("policy_version").text()=="single-frame-delegation-eligibility/1",
        "candidate policy version");
    require(candidates.at("source_readiness").text()=="requires_source_validation",
        "candidate source readiness");
    require(candidates.at("policy").at("max_deterministic_explained_ratio").data.index()==6&&
        candidates.at("policy").at("min_residual_duration_ms").data.index()==6,
        "candidate policy values are projected");
    require(candidates.at("records").items().size()==1,
        "disabled model policy still emits deterministic candidate audit");
    const auto& record=candidates.at("records").items()[0];
    require(record.at("observation_id").text()=="candidate-observation"&&
        record.at("source_id").text()=="candidate-trace"&&
        record.at("metric_id").text()=="candidate-metric","candidate source identity");
    const auto& audit=record.at("audit");
    require(audit.at("reason").text().size()>0,"candidate eligibility reason");
    require(audit.at("required_explanation_ns").integer()==84000000,
        "candidate residual uses the existing jank threshold rule");
    require(!audit.at("local_coverage_gap").null()||
        std::get<bool>(audit.at("local_evidence_complete").data),
        "candidate audit preserves local coverage completeness or gap");
}
void assert_budget_is_not_defaulted() {
    auto store=std::make_shared<facts::Store>();
    store->names[10]="app.main";store->processes[10]=100;
    store->states[10]={{0,100000000,1,1,0,3}};
    SourceSet sources;sources.entries.push_back(source_entry(store,"budget-trace","target"));
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    ScopePlan plan;plan.scopes.push_back(simple_scope(0,0,10,0,100000000,"budget-observation"));
    const auto evidence=measure_scopes(plan,*query,control);ComparisonPlan comparison;
    auto missing_budget_policy=policy();missing_budget_policy["_query_budget"]=Object{};
    const auto result=investigate_scopes(sources,plan,evidence,comparison,*query,
        missing_budget_policy,budget,control);
    require(result.findings.items().size()==1,"sleep frame remains visible without dependency budget");
    bool explicit_gap=false;
    for(const auto& diagnostic:result.diagnostics.at("items").items())
        explicit_gap|=diagnostic.at("reason").text()=="resolved_dependency_query_budget_unavailable";
    require(explicit_gap,"missing query budget is reported explicitly");
    bool sleep_not_checked=false;
    for(const auto& receipt:result.explanation_receipts.items())
        if(receipt.at("mechanism").text()=="sleep_dependency"||receipt.at("mechanism").text()=="synchronous_wait")
            sleep_not_checked|=receipt.at("status").text()=="not_checked"&&
                receipt.at("budget").at("status").text()=="unavailable";
    require(sleep_not_checked,"sleep dependency does not receive an implicit budget");
}
void assert_absolute_and_relative_results_are_independent() {
    auto target=function_store(10,0,100000000,5000000,95000000,"SkCodec::getPixels");
    auto baseline=function_store(20,0,100000000,5000000,95000000,"SkCodec::getPixels");
    SourceSet sources;sources.entries.push_back(source_entry(target,"absolute-target","target"));
    sources.entries.push_back(source_entry(baseline,"absolute-baseline-source","baseline"));
    ScopePlan plan;plan.scopes.push_back(simple_scope(0,0,10,0,100000000,"absolute-target"));
    plan.scopes.push_back(simple_scope(1,1,20,0,100000000,"absolute-baseline"));
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    const auto evidence=measure_scopes(plan,*query,control);
    ComparisonPlan comparisons;ComparisonItem item;item.target_scope=0;item.baseline_scopes={1};
    item.comparison=Object{{"status","paired"},{"measurement_status","measured"},
        {"measurement_coverage","complete"},{"function_delta_status","measured"},
        {"baseline_observation_ids",Array{"absolute-baseline"}},
        {"state_delta_ns",Object{{"running",I(0)},{"runnable",I(0)},
            {"sleep",I(0)},{"d",I(0)},{"io",I(0)}}}};
    item.function_deltas.push_back({"SkCodec::getPixels",I(0),I(0)});
    comparisons.items.push_back(item);
    const auto result=investigate_scopes(sources,plan,evidence,comparisons,*query,
        policy(),budget,control);
    const auto& finding=result.findings.items()[0];
    require(finding.at("primary_conclusion").at("root_cause_id").text()=="unknown",
        "relative zero-delta result stays unknown");
    bool absolute_function_support=false,relative_function_support=false;
    for(const auto& row:finding.at("validation_hypotheses").items())
        absolute_function_support|=row.at("root_cause_id").text()=="function_load"&&
            row.at("status").text()=="supported";
    for(const auto& row:finding.at("hypotheses").items())
        relative_function_support|=row.at("root_cause_id").text()=="function_load"&&
            row.at("status").text()=="supported";
    require(absolute_function_support,"absolute validation recomputes function evidence");
    require(!relative_function_support,"relative finding does not inherit absolute support");
    const auto& local=finding.at("frame_local_conclusion");
    require(std::get<bool>(local.at("eligible").data),"absolute work explicitly authorized for frame-local display");
    require(local.at("domain").text()=="frame_local_absolute","work display domain explicit");
    require(local.at("conclusion").at("function").text()=="SkCodec::getPixels","actual leaf preserved");
    require(!std::get<bool>(local.at("causal_claim").data),"frame-local work is not regression causality");

    sources.entries[0]=source_entry(function_store(10,0,100000000,5000000,45000000,"SkCodec::getPixels"),
        "absolute-target","target");
    auto worse_query=make_scope_queries(sources,Value::object(),budget,control);
    const auto worse_evidence=measure_scopes(plan,*worse_query,control);
    comparisons.items[0].function_deltas[0].equivalent_exclusive_running_delta_ns=-50000000;
    const auto worse=investigate_scopes(sources,plan,worse_evidence,comparisons,*worse_query,policy(),budget,control);
    const auto& worse_finding=worse.findings.items()[0];
    require(worse_finding.at("primary_conclusion").at("root_cause_id").text()=="unknown","worse baseline does not imply target regression");
    require(worse_finding.at("frame_local_conclusion").at("conclusion").at("observed_work_ns").integer()==40000000,
        "frame-local amount is actual target work, not negative/zero pair delta");
}
void assert_frame_local_running_without_work_calls() {
    const auto run=[](std::shared_ptr<facts::Store> store,Value resolved=policy()) {
        SourceSet sources;sources.entries.push_back(source_entry(store,"thread-load-source","target"));
        ScopePlan plan;plan.scopes.push_back(simple_scope(0,0,10,0,100000000,"thread-load-observation"));
        std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
        auto query=make_scope_queries(sources,Value::object(),budget,control);
        const auto evidence=measure_scopes(plan,*query,control);ComparisonPlan comparison;
        return investigate_scopes(sources,plan,evidence,comparison,*query,resolved,budget,control).findings.items()[0];
    };
    auto no_calls=function_store(10,0,100000000,5000000,95000000,"work");
    no_calls->functions[10].clear();
    const auto missing=run(no_calls);const auto& local=missing.at("frame_local_conclusion");
    require(missing.at("primary_conclusion").at("root_cause_id").text()=="unknown","original unknown root unchanged");
    require(std::get<bool>(local.at("eligible").data),"complete Running without function calls is observable thread work");
    require(local.at("conclusion").at("root_cause_id").text()=="thread_high_load","explicit thread fallback identity");
    require(local.at("conclusion").at("function").null(),"fallback must not invent a function");
    require(local.at("regression_impact_ns").null(),"absolute occupancy is not regression impact");

    auto main_no_calls=function_store(10,0,100000000,5000000,95000000,"work");
    main_no_calls->functions[10].clear();main_no_calls->processes[10]=10;
    const auto main=run(main_no_calls);const auto& unknown=main.at("frame_local_conclusion").at("conclusion");
    require(unknown.at("root_cause_id").text()=="unknown_cpu_execution","unresolved main zero-call classification");
    require(unknown.at("covered_running_ns").integer()==0,"zero calls have zero coverage");
    require(unknown.at("unexplained_running_ns").integer()==100000000,"all observed Running remains unexplained");
    require(main.at("primary_conclusion").at("root_cause_id").text()=="unknown","original main root unchanged");

    auto multi=function_store(10,0,100000000,5000000,95000000,"work");
    multi->functions[10].clear();multi->processes[10]=10;
    multi->states[10]={{0,55000000,1,1,0,1},{55000000,100000000,1,1,0,3}};
    const auto mixed=run(multi);
    require(mixed.at("frame_local_conclusion").at("conclusion").at("root_cause_id").text()=="unknown_cpu_execution",
        "Running selected with another unresolved state remains classifiable");
    require(mixed.at("frame_local_conclusion").at("conclusion").at("observed_work_ns").integer()==55000000,
        "multi-state observation includes only measured Running");
    require(mixed.at("primary_conclusion").at("root_cause_id").text()=="unknown","multi-state original root unchanged");

    auto leaf=function_store(10,0,100000000,5000000,95000000,"measure");
    const auto actual=run(leaf);
    require(actual.at("primary_conclusion").at("function").text()=="measure","real supported leaf retains priority");
    require(!std::get<bool>(actual.at("frame_local_conclusion").at("eligible").data),"confirmed original cause is not replaced");

    auto runnable=function_store(10,0,100000000,5000000,95000000,"work");
    runnable->functions[10].clear();runnable->states[10]={{0,100000000,1,1,0,2}};
    require(!std::get<bool>(run(runnable).at("frame_local_conclusion").at("eligible").data),"Runnable is not CPU work");

    auto partial=function_store(10,0,100000000,5000000,95000000,"work");
    partial->functions[10].clear();partial->states[10]={{0,50000000,1,1,0,1}};
    const auto partial_result=run(partial);
    const auto& partial_local=partial_result.at("frame_local_conclusion");
    require(std::get<bool>(partial_local.at("eligible").data),"known Running remains eligible");
    require(partial_local.at("observed_running_ns").integer()==50000000,"unknown half is not filled as Running");
    require(partial_local.at("coverage").at("unknown_ns").integer()==50000000,"unknown accounting is retained");
    require(!std::get<bool>(run(no_calls,policy(Object{{"allowed_thread_ids",Array{I(20)}}})).at("frame_local_conclusion").at("eligible").data),
        "thread constraint cannot be bypassed by local display");
    require(!std::get<bool>(run(no_calls,policy(Object{{"exclude_mechanisms",Array{"function_load"}}})).at("frame_local_conclusion").at("eligible").data),
        "work exclusion cannot be bypassed by thread fallback");
    auto ambiguous=function_store(10,0,100000000,5000000,95000000,"work");ambiguous->functions[10].clear();
    ambiguous->metadata["thread_lifecycles"]=Object{{"10",Array{
        Object{{"start_ns",I(0)},{"end_ns",I(100000000)}},Object{{"start_ns",I(0)},{"end_ns",I(100000000)}}}}};
    require(!std::get<bool>(run(ambiguous).at("frame_local_conclusion").at("eligible").data),"ambiguous incarnations cannot be merged");
}
void assert_multiple_mechanisms_keep_separate_support() {
    auto store=function_store(10,0,100000000,10000000,40000000,"sqlite3_step");
    // Storage-sync attribution requires observed wait/IO, not merely a
    // function named fsync consuming CPU. Keep the legacy evidence boundary.
    store->states[10]={{0,60000000,1,1,0,1},{60000000,90000000,2,2,0,5},
        {90000000,100000000,3,3,0,1}};
    store->functions[10].push_back(facts::Function{60000000,90000000,3,3,10,0,100,-1,
        "fsync",{},false,true});
    SourceSet sources;sources.entries.push_back(source_entry(store,"mechanism-trace","target"));
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    ScopePlan plan;plan.scopes.push_back(simple_scope(0,0,10,0,100000000,"mechanism-observation"));
    const auto evidence=measure_scopes(plan,*query,control);ComparisonPlan comparison;
    const auto result=investigate_scopes(sources,plan,evidence,comparison,*query,
        policy(),budget,control);
    bool database_supported=false,storage_supported=false;
    Value database_signature,storage_signature;
    for(const auto& decision:result.decisions.items()) {
        const auto root=decision.at("root_cause_id").text();
        if(root=="database_query") {
            database_supported=decision.at("status").text()=="supported";
            database_signature=decision.at("signature_key");
        } else if(root=="storage_sync") {
            storage_supported=decision.at("status").text()=="supported";
            storage_signature=decision.at("signature_key");
        }
    }
    require(database_supported&&storage_supported,"independent supported mechanisms are retained");
    require(!database_signature.null()&&!storage_signature.null()&&
        database_signature.json()!=storage_signature.json(),"mechanisms retain precise distinct signatures");
}
void assert_startup_and_fence_scopes_share_the_frame_rules() {
    auto store=std::make_shared<facts::Store>();store->names[10]="app.main";store->processes[10]=100;
    store->states[10]={{0,200000000,1,1,0,1}};
    store->functions[10]={facts::Function{10000000,45000000,2,2,10,0,100,-1,
            "SkCodec::getPixels",{},false,true},
        facts::Function{110000000,145000000,3,3,10,0,100,-1,
            "SkCodec::getPixels",{},false,true}};
    SourceSet sources;sources.entries.push_back(source_entry(store,"segment-trace","target"));
    ScopePlan plan;auto fence=simple_scope(0,0,10,0,100000000,"fence-segment");
    fence.purpose="fence_window";fence.observation["window"]=Object{{"start_ns",I(0)},
        {"end_ns",I(100000000)},{"row",I(7)}};
    fence.observation["source_id"]="segment-trace";
    fence.observation["frame_decision"]=Object{{"present_fence_gap",Object{
        {"start_ns",I(0)},{"end_ns",I(100000000)},{"duration_ns",I(100000000)}}}};
    auto startup=simple_scope(1,0,10,100000000,200000000,"startup-segment");
    startup.purpose="startup";startup.observation["startup_phase"]="launch";
    plan.scopes={fence,startup};
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    const auto evidence=measure_scopes(plan,*query,control);ComparisonPlan comparison;
    const auto result=investigate_scopes(sources,plan,evidence,comparison,*query,
        policy(),budget,control);
    require(result.findings.items().size()==2,"both special-mode scopes use common frame rules");
    const auto& first=result.findings.items()[0];const auto& second=result.findings.items()[1];
    require(first.at("selection").at("purpose").text()=="fence_window"&&
        first.at("frame_timeline").at("start_ns").integer()==0&&
        first.at("frame_timeline").at("end_ns").integer()==100000000,
        "Fence segment purpose and boundaries are retained");
    require(second.at("selection").at("purpose").text()=="startup"&&
        second.at("frame_timeline").at("start_ns").integer()==100000000&&
        second.at("frame_timeline").at("end_ns").integer()==200000000,
        "startup segment purpose and boundaries are retained");
    require(!first.at("primary_conclusion").null()&&!second.at("primary_conclusion").null(),
        "Fence and startup segments receive deterministic conclusions");
    const auto& receipts=result.display_evidence.at("fence_window_contributions").items();
    require(receipts.size()==1&&receipts[0].at("row").integer()==7&&
        receipts[0].at("gap_duration_ns").integer()==100000000,
        "Fence reducer receives original row and exact gap budget");
    require(receipts[0].at("contributions").items().size()==1&&
        receipts[0].at("contributions").items()[0].at("unclipped_impact_ns").integer()==35000000,
        "Fence contribution uses measured Running impact rather than frame wall duration");
}
void assert_incremental_profiles_and_identity() {
    auto store=function_store(10,0,100000000,10000000,50000000,"SkCodec::getPixels");
    SourceSet sources;sources.entries.push_back(source_entry(store,"incremental-trace","target"));
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    ScopePlan roots;roots.scopes.push_back(simple_scope(0,0,10,0,100000000,"root-observation"));
    auto root_evidence=measure_scopes(roots,*query,control);ComparisonPlan comparison;

    ScopeRequest shallow;shallow.source_index=0;shallow.tid=10;shallow.profile="shallow";
    shallow.ranges={{10,100000000,200000000}};
    shallow.identity=Object{{"observation_id","control:shallow"},{"purpose","normal_control"},
        {"side","target"},{"metric_kind","jank_control"},{"thread_id",I(10)},
        {"start_ns",I(100000000)},{"end_ns",I(200000000)}};
    EvidenceSet all_evidence=root_evidence;
    all_evidence.additional.push_back({shallow,query->query(shallow)});
    const auto shallow_result=investigate_requested_scopes(sources,roots,all_evidence,comparison,*query,
        policy(),budget,{shallow},control);
    require(shallow_result.findings.items().size()==1,"one shallow control finding");
    const auto& shallow_finding=shallow_result.findings.items()[0];
    require(shallow_finding.at("analysis_status").text()!="unassessed","scheduler Unknown does not veto shallow facts");
    require(shallow_finding.at("analysis_depth").text()=="shallow","query depth remains shallow");
    require(shallow_finding.at("unknown_ns").integer()==100000000,"unknown scope remains explicit");
    require(shallow_finding.at("analysis_purpose").text()=="normal_control","control purpose preserved");
    require(shallow_finding.at("target_jank_frame").data.index()==1&&
        !std::get<bool>(shallow_finding.at("target_jank_frame").data),"normal control is not jank");
    require(shallow_finding.at("confirmed_impact_ns").null(),"control has no confirmed impact");
    for(const auto& receipt:shallow_result.explanation_receipts.items())
        require(receipt.at("status").text()!="refuted","shallow facts cannot certify a negative mechanism check");

    // Shallow is not synonymous with no evidence. Retain measured positive
    // work through the same rules while withholding complete negative checks.
    ScopeRequest shallow_positive=shallow;
    shallow_positive.ranges={{10,0,100000000}};
    shallow_positive.identity["observation_id"]="control:shallow-positive";
    shallow_positive.identity["start_ns"]=I(0);
    shallow_positive.identity["end_ns"]=I(100000000);
    all_evidence.additional.push_back({shallow_positive,query->query(shallow_positive)});
    const auto positive=investigate_requested_scopes(sources,roots,all_evidence,comparison,*query,
        policy(),budget,{shallow_positive},control);
    const auto& positive_finding=positive.findings.items().at(0);
    require(positive_finding.at("analysis_depth").text()=="shallow","positive shallow depth retained");
    require(positive_finding.at("top_function").text()=="SkCodec::getPixels","shallow measured function retained");
    require(positive_finding.at("confirmed_impact_ns").null(),"shallow control has no confirmed target impact");
    require(!std::get<bool>(positive_finding.at("selection").at("selected").data),"shallow control is not selected jank");
    for(const auto& receipt:positive.explanation_receipts.items())
        require(receipt.at("status").text()!="refuted","shallow profile cannot certify negative mechanism checks");

    ScopeRequest full_control;full_control.source_index=0;full_control.tid=10;full_control.profile="all";
    full_control.ranges={{10,0,100000000}};
    full_control.identity=Object{{"observation_id","control:full"},{"purpose","normal_control"},
        {"side","target"},{"metric_kind","normal_control"},{"thread_id",I(10)},
        {"start_ns",I(0)},{"end_ns",I(100000000)}};
    all_evidence.additional.push_back({full_control,query->query(full_control)});
    const auto full_result=investigate_requested_scopes(sources,roots,all_evidence,comparison,*query,
        policy(),budget,{full_control},control);
    require(full_result.findings.items().size()==1,"one deep control finding");
    const auto& full_finding=full_result.findings.items()[0];
    require(full_finding.at("analysis_depth").text()=="deep","full profile is deep");
    require(full_finding.at("analysis_purpose").text()=="normal_control","deep control purpose preserved");
    require(full_finding.at("target_jank_frame").data.index()==1&&
        !std::get<bool>(full_finding.at("target_jank_frame").data),"deep control is not target jank");
    require(full_finding.at("confirmed_impact_ns").null(),"deep control has no confirmed impact");
    require(full_finding.at("primary_conclusion").at("candidate_impact_ns").integer()==0,
        "deep control has no candidate target impact");
    require(full_result.optimizations.items().empty(),"deep control creates no target optimization");
    for(const auto& decision:full_result.decisions.items())
        require(decision.at("impact_ns").null()&&decision.at("candidate_impact_ns").integer()==0,
            "deep control decision has no impact");

    ScopeRequest duplicate;duplicate.source_index=0;duplicate.tid=10;duplicate.profile="all";
    duplicate.ranges={{10,0,100000000}};
    duplicate.identity=Object{{"observation_id","root-observation"},{"purpose","jank"},
        {"side","target"},{"metric_kind","jank"}};
    const auto reused=investigate_requested_scopes(sources,roots,all_evidence,comparison,*query,
        policy(),budget,{duplicate},control);
    require(reused.findings.items().empty(),"existing roots are not repeated");
    require(reused.diagnostics.at("items").items()[0].at("reason").text()=="existing_root_reused",
        "root reuse is explicit");
}
struct JointFixture {
    std::shared_ptr<facts::Store> store;
    ScopeDescriptor scope;
};
JointFixture joint_fixture(std::size_t ordinal,std::size_t source_index,const char* id,
        const char* side,I render_work_end) {
    auto store=std::make_shared<facts::Store>();
    store->names[10]="app.main";store->names[11]="RenderThread";
    store->processes[10]=200;store->processes[11]=200;
    store->states[10]={{100000,150000,1,1,0,1},{150000,220000,2,2,0,3},{220000,300000,3,3,0,1}};
    store->states[11]={{100000,300000,4,4,0,1}};
    store->functions[10]={facts::Function{100000,300000,1,1,10,0,200,-1,
            "Choreographer#doFrame 7",{},false,true},
        facts::Function{150000,220000,2,2,10,0,200,0,"postAndWait",{},false,true}};
    store->functions[11]={facts::Function{100000,300000,3,3,11,0,200,-1,
            "syncAndDrawFrame 7",{},false,true},
        facts::Function{155000,render_work_end,4,4,11,0,200,0,"RenderWork",{},false,true}};
    ScopeDescriptor scope=simple_scope(ordinal,source_index,10,100000,300000,id);
    scope.frame_links.push_back({10,7,100000,300000,"observed_frame"});
    scope.observation["side"]=side;
    return {store,scope};
}
void assert_joint_cohort_is_recomputed() {
    SourceSet sources;ScopePlan plan;
    auto target=joint_fixture(0,0,"target-joint","target",210000);
    auto baseline_one=joint_fixture(1,1,"baseline-joint-1","baseline",205000);
    auto baseline_two=joint_fixture(2,2,"baseline-joint-2","baseline",180000);
    sources.entries.push_back(source_entry(target.store,"target-joint-source","target"));
    sources.entries.push_back(source_entry(baseline_one.store,"baseline-one-source","baseline"));
    sources.entries.push_back(source_entry(baseline_two.store,"baseline-two-source","baseline"));
    plan.scopes={target.scope,baseline_one.scope,baseline_two.scope};
    std::uint32_t cancelled=0;ControlView control{&cancelled};Value budget=Value::object();
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    const auto evidence=measure_scopes(plan,*query,control);
    ComparisonPlan comparisons;ComparisonItem item;item.target_scope=0;item.baseline_scopes={1,2};
    item.comparison=Object{{"status","cohort"},{"measurement_status","measured"},
        {"measurement_coverage","complete"},{"function_delta_status","measured"},
        {"baseline_observation_ids",Array{"baseline-joint-1","baseline-joint-2"}},
        {"state_delta_ns",Object{{"running",I(0)},{"runnable",I(0)},{"sleep",I(0)},
            {"d",I(0)},{"io",I(0)}}}};
    item.function_deltas.push_back({"RenderWork",I(10000000),I(0)});
    comparisons.items.push_back(item);
    const auto result=investigate_scopes(sources,plan,evidence,comparisons,*query,
        policy(),budget,control);
    require(result.findings.items().size()==3,"target and cohort scopes investigated");
    const auto& target_finding=result.findings.items()[0];
    require(target_finding.at("frame_responsibility_status").text()=="linked",
        "target responsibility linked");
    const auto& responsibility=target_finding.at("frame_responsibility");
    require(responsibility.at("total_owned_ns").integer()==200000,
        "main wait is replaced by render work rather than added twice");
    require(responsibility.at("main_owned_ns").integer()+
        responsibility.at("render_owned_ns").integer()==responsibility.at("total_owned_ns").integer(),
        "joint ownership is an exact responsibility partition");
    require(target_finding.at("analysis_states_ns").at("sleep").integer()==0,
        "postAndWait sleep is removed from main-owned scheduler totals");
    for(const auto& diagnostic:result.diagnostics.at("items").items())
        require(diagnostic.at("reason").text()!="comparison_joint_responsibility_measurement_unavailable",
            "paired joint data was recomputed for cohort baselines");
}
// Preserve every output field and ordering; remove only query CPU stopwatches.
void clear_query_stopwatch(Value& value) {
    if(auto* object=std::get_if<Object>(&value.data)) {
        auto found=object->find("runnable_contention");
        if(found!=object->end())if(auto* timer=std::get_if<Object>(&found->second.data))timer->erase("elapsed_ns");
        for(auto& field:*object)clear_query_stopwatch(field.second);
    } else if(auto* array=std::get_if<Array>(&value.data))for(auto& row:*array)clear_query_stopwatch(row);
}
Value investigation_value(const InvestigationResults& result) {
    Value value=Object{{"findings",result.findings},{"decisions",result.decisions},
        {"optimizations",result.optimizations},{"explanation_receipts",result.explanation_receipts},
        {"display_evidence",result.display_evidence},{"diagnostics",result.diagnostics},
        {"analysis_fields",result.analysis_fields},{"continuation",result.continuation},
        {"model_candidates",result.model_candidates}};
    clear_query_stopwatch(value);return value;
}
void assert_source_parallel_investigation_preserves_order_and_budget() {
    SourceSet sources;ScopePlan plan;
    for(std::size_t index=0;index<20;++index) {
        auto store=function_store(10,0,100000000,0,100000000,"work");
        store->first=0;store->last=100000000;
        if(index%2) {
            store->states[10][0].kind=3;
            store->functions.clear();
        }
        const auto id="parallel-source-"+std::to_string(index);
        sources.entries.push_back(source_entry(store,id.c_str(),index%3?"target":"baseline"));
    }
    // Deliberately interleave scopes: merging whole source arrays is incorrect.
    for(std::size_t round=0;round<2;++round)for(std::size_t index=0;index<20;++index) {
        const auto id="parallel-scope-"+std::to_string(round)+":"+std::to_string(index);
        plan.scopes.push_back(simple_scope(plan.scopes.size(),index,10,
            0,100000000,id.c_str()));
    }
    for(const I nodes:{I(0),I(2)}) {
        Value expected,expected_budget,expected_next,expected_next_budget;
        for(const std::size_t slots:{1u,4u,8u,16u}) {
            std::uint32_t cancelled=0;ControlView control{&cancelled};control.workers=slots;
            Value budget=Object{{"unrelated",Object{{"retained",true}}}};
            auto query=make_scope_queries(sources,Value::object(),budget,control);
            auto resolved=policy();resolved["_query_budget"]["max_investigation_nodes"]=nodes;
            resolved["_query_budget"]["max_wakeup_depth"]=I(2);
            auto evidence=measure_scopes(plan,*query,control);
            ComparisonPlan comparison;
            const auto result=investigate_scopes(sources,plan,evidence,comparison,*query,resolved,budget,control);
            auto actual=investigation_value(result);auto actual_budget=budget;clear_query_stopwatch(actual_budget);
            require(!budget.at("native_dependency_continuation").at("queries").null(),"dependency ledger exercised");
            if(slots==1){expected=actual;expected_budget=actual_budget;}
            else {
                require(actual.json()==expected.json(),"parallel full results and interleaved scope order match serial");
                require(actual_budget.json()==expected_budget.json(),"parallel budgets and query ledgers match serial");
            }
            auto next_plan=plan;
            for(auto& scope:next_plan.scopes) {
                const auto id=scope.observation.at("id").text()+"-next";
                scope.observation["id"]=id;scope.observation["observation_id"]=id;
            }
            const auto next_evidence=measure_scopes(next_plan,*query,control);
            const auto next=investigation_value(investigate_scopes(sources,next_plan,next_evidence,
                comparison,*query,resolved,budget,control));
            auto next_budget=budget;clear_query_stopwatch(next_budget);
            if(slots==1){expected_next=next;expected_next_budget=next_budget;}
            else {
                require(next.json()==expected_next.json(),"existing source query ledger preserves subsequent results");
                require(next_budget.json()==expected_next_budget.json(),"existing ledger is retained without duplicating grants");
            }
            cancelled=1;bool stopped=false;
            try{measure_scopes(plan,*query,control);}catch(const std::runtime_error&){stopped=true;}
            require(stopped,"source queries observe cancellation");cancelled=0;
            const auto retry=measure_scopes(plan,*query,control);
            Value retry_budget=Object{{"unrelated",Object{{"retained",true}}}};
            require(investigation_value(investigate_scopes(sources,plan,retry,comparison,*query,
                resolved,retry_budget,control)).json()==expected.json(),"cancelled query resources permit retry");
        }
    }
}

}

static void assert_final_work_observation_priority() {
    Value local=Object{{"closed_scope",true},
        {"constraints_applied",true},{"impact_threshold_ns",I(5000000)},
        {"conclusion",Object{{"status","supported"},{"mechanism","unknown_cpu_execution"}}}};
    Value finding=Object{{"start_ns",I(0)},{"end_ns",I(100000000)},
        {"hypotheses",Array{}},{"frame_local_conclusion",std::move(local)}};
    const auto eligible=[&](){return std::get<bool>(finding.at("frame_local_conclusion").at("eligible").data);};
    finalize_frame_work_observation(finding);require(eligible(),"no final cause retains work observation");
    finding["hypotheses"]=Array{Object{{"mechanism","sleep_dependency"},{"status","supported"},
        {"impact_duration_ns",I(35000000)}}};
    finalize_frame_work_observation(finding);require(eligible(),"incomplete wait cannot block CPU observation");
    require(finding.at("hypotheses").items()[0].at("status").text()=="insufficient","incomplete wait retained as evidence");
    finding["hypotheses"]=Array{Object{{"mechanism","function_load"},{"function","measure"},
        {"status","supported"},{"impact_duration_ns",I(20000000)}}};
    finalize_frame_work_observation(finding);require(!eligible(),"specific final root retains priority");
    finding["hypotheses"].items()[0]["impact_duration_ns"]=20000000.0;
    finalize_frame_work_observation(finding);require(!eligible(),"floating numeric impacts keep existing root priority");
    finding["hypotheses"].items()[0]["status"]="insufficient";
    finalize_frame_work_observation(finding);require(eligible(),"rejected final root restores retained CPU observation");
    finding["native_frame_explanations"]=Array{Object{{"root_cause_id","shader_compile"},
        {"status","supported"},{"impact_admission","admitted"},{"impact_duration_ms",20.0}}};
    finalize_frame_work_observation(finding);require(!eligible(),"final supplementary root retains priority");
    finding["native_frame_explanations"]=Array{};
    finalize_frame_work_observation(finding);require(eligible(),"removed supplementary root restores observation");
}
int main(int argc,char** argv) {
    try {
        assert_scheduler_snapshot_constraints();
        if(argc==2&&std::string(argv[1])=="--scheduler-snapshots")return 0;
        assert_final_work_observation_priority();
        assert_fence_scope_identity_fingerprint();
        std::cerr<<"case: assert_resource_contract\n";
        assert_resource_contract();
        std::cerr<<"case: assert_constraints_and_complete_finding\n";
        assert_constraints_and_complete_finding();
        std::cerr<<"case: assert_candidate_facts_are_emitted_when_model_is_disabled\n";
        assert_candidate_facts_are_emitted_when_model_is_disabled();
        std::cerr<<"case: assert_budget_is_not_defaulted\n";
        assert_budget_is_not_defaulted();
        std::cerr<<"case: assert_absolute_and_relative_results_are_independent\n";
        assert_absolute_and_relative_results_are_independent();
        std::cerr<<"case: assert_frame_local_running_without_work_calls\n";
        assert_frame_local_running_without_work_calls();
        std::cerr<<"case: assert_multiple_mechanisms_keep_separate_support\n";
        assert_multiple_mechanisms_keep_separate_support();
        std::cerr<<"case: assert_startup_and_fence_scopes_share_the_frame_rules\n";
        assert_startup_and_fence_scopes_share_the_frame_rules();
        std::cerr<<"case: assert_incremental_profiles_and_identity\n";
        assert_incremental_profiles_and_identity();
        std::cerr<<"case: assert_joint_cohort_is_recomputed\n";
        assert_joint_cohort_is_recomputed();
        assert_source_parallel_investigation_preserves_order_and_budget();
        std::cout<<"native parallel task 2 investigation tests passed\n";
        return 0;
    } catch(const std::exception& error) {
        std::cerr<<"native parallel task 2 investigation failure: "<<error.what()<<"\n";
        return 1;
    }
}
