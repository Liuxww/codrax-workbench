#include "unit_startup_handoff.h"
#include "fact_store.h"
#include <stdexcept>
#include <limits>

namespace perfsage::unit {
Value startup_range_handoff(const Value& request,const SourceSet& sources,
        const Value& input,const Value& config,const ControlView& control) {
    auto plan=plan_scopes(sources,input,config,control);
    facts::Array ranges,descriptors;
    for(const auto& source:sources.entries)descriptors.push_back(source.descriptor);
    for(const auto& scope:plan.scopes) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("startup discovery cancelled");
        if(scope.purpose!="startup"||scope.end_ns<=scope.start_ns)continue;
        const auto lease=sources.acquire(scope.source_index);
        const auto& source=lease.descriptor;
        const auto* store=lease.store;
        Value range=facts::Object{{"source_id",source.at("source_id")},{"side",source.at("side")},
            {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
            {"context_start_ns",scope.start_ns<500000000?I(0):scope.start_ns-500000000},
            {"context_end_ns",scope.end_ns>(std::numeric_limits<I>::max)()-500000000?
                (std::numeric_limits<I>::max)():scope.end_ns+500000000},
            {"thread_name",Value()},{"process_id",Value()},{"process_name",Value()},
            {"preanalysis",scope.observation},{"clock_domain","trace_monotonic_ns"}};
        if(store) {
            if(const auto* name=store->thread_name(scope.tid))range["thread_name"]=*name;
            if(const auto* pid=store->process_id(scope.tid)) {
                range["process_id"]=*pid;
                if(const auto* name=store->thread_name(*pid))range["process_name"]=*name;
            }
        }
        ranges.push_back(std::move(range));
    }
    Value analysis=facts::Object{{"schema","native-startup-ranges/1"},{"kind","startup"},
        {"status","succeeded"},{"sources",std::move(descriptors)},
        {"startup_ranges",std::move(ranges)},
        {"discovery_diagnostics",facts::Object{{"diagnostics",plan.diagnostics},
            {"boundary_evidence",plan.external_frame_resolution},{"observed_metrics",plan.metrics}}},
        {"root_analysis_executed",false}};
    return facts::Object{{"schema","native-analysis-unit-result/1"},
        {"unit_identity",request.at("unit_identity")},
        {"analysis_fingerprint",request.at("analysis_fingerprint")},{"attempt",request.at("attempt")},
        {"analysis",std::move(analysis)},
        {"receipt",facts::Object{{"schema","native-startup-handoff-receipt/1"}}},
        {"continuation",Value::object()},
        {"diagnostics",facts::Object{{"planning_mode","startup_ranges"},{"query_sessions",0}}}};
}
}
