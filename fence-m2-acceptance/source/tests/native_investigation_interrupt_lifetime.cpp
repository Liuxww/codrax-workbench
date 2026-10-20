// Synthetic native regression: nonempty interrupt metadata previously exposed
// a dangling Value-array reference inside investigate_scopes.
#include "unit_investigation.h"

#include <cstdint>
#include <iostream>
#include <memory>
#include <stdexcept>

using namespace perfsage;
using namespace perfsage::unit;
using facts::Array;
using facts::Object;
using facts::Value;
using I=std::int64_t;

void require(bool condition,const char* message) {
    if(!condition)throw std::runtime_error(message);
}

void investigate_interrupts(int count,bool present) {
    auto store=std::make_shared<facts::Store>();
    store->names[10]="app.main";store->processes[10]=100;
    store->states[10]={{0,100000000,1,1,0,1}};
    store->functions[10]={facts::Function{0,100000000,2,2,10,0,100,-1,"work",{},false,true}};
    if(present) {
        Array interrupts;
        for(int i=0;i<count;++i)interrupts.emplace_back(Object{
            {"start_ns",I(i)*200000},{"end_ns",I(i)*200000+100000},
            {"cpu",I(0)},{"family","hwirq"},{"vector",I(44)}});
        store->metadata["interrupt_intervals"]=std::move(interrupts);
    }
    const auto original_metadata=store->metadata.json();
    SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=Object{{"source_id","interrupt-source"},{"trace_id","interrupt-trace"},
        {"sha256",std::string(64,'a')},{"side","target"},{"status","observed"},{"platform","aosp"}};
    SourceSet sources;sources.entries.push_back(source);
    ScopeDescriptor scope;scope.ordinal=0;scope.source_index=0;scope.tid=10;
    scope.start_ns=0;scope.end_ns=100000000;scope.purpose="jank";
    scope.observation=Object{{"observation_id","interrupt:0"},{"id","interrupt:0"},
        {"trace_id","interrupt-trace"},{"metric",Object{{"metric_kind","jank"},{"count",I(1)}}}};
    ScopePlan plan;plan.scopes.push_back(scope);
    std::uint32_t cancelled=0;ControlView control{&cancelled};
    Value budget=Object{};
    auto query=make_scope_queries(sources,Value::object(),budget,control);
    auto measured=measure_scopes(plan,*query,control);
    Value policy=Object{{"function_load_min_duration_ms",0.1},
        {"function_load_min_running_ratio",0.05},{"mechanism_min_impact_ms",0.1},
        {"mechanism_min_impact_ratio",0.05},{"explanation_minimum_ms",0.1},
        {"explanation_min_duration_ms",0.1},{"network_min_duration_ms",0.1},
        {"supply_threshold_ms",0.1},{"sleep_supply_ratio_threshold",0.6},
        {"low_priority_min_duration_ms",0.1},{"low_priority_min_runnable_ratio",0.5},
        {"_constraints",Object{}},
        {"_query_budget",Object{{"max_investigation_nodes",I(0)},
            {"max_wakeup_depth",I(0)},{"sleep_wakeup_min_duration_us",0.0}}},
        {"_native_execution",Object{{"unit_identity","interrupt-unit"},
            {"analysis_fingerprint","interrupt-analysis"},{"continuation",Object{}},
            {"continuation_request",Value()}}}};
    ComparisonPlan comparison;
    for(int repeat=0;repeat<3;++repeat) {
        const auto result=investigate_scopes(sources,plan,measured,comparison,*query,policy,budget,control);
        require(result.findings.items().size()==1,"one finding must survive interrupt investigation");
        const auto& resource=result.findings.items()[0].at("resource_context").at("resource_measurements");
        if(count>0)require(resource.at("summary").at("interrupt_ns").at("hwirq:44").integer()==I(count)*100000,
            "interrupt duration must retain exact measured totals");
        else require(resource.at("summary").at("interrupt_ns").null(),
            "missing interrupt evidence must not become measured zero");
        require(!result.decisions.items().empty(),"native decisions must still be projected");
        require(store->metadata.json()==original_metadata,"investigation must not mutate source metadata");
    }
}

int main() {
    try {
        investigate_interrupts(0,false);
        investigate_interrupts(0,true);
        investigate_interrupts(1,true);
        investigate_interrupts(256,true);
        std::cout<<"native interrupt investigation lifetime tests passed\n";
        return 0;
    } catch(const std::exception& error) {
        std::cerr<<"native interrupt investigation lifetime failure: "<<error.what()<<'\n';
        return 1;
    }
}
