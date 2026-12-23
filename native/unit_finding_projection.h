#pragma once

#include "analysis_unit_contract.h"
#include "unit_business.h"
#include <initializer_list>
#include <stdexcept>

namespace perfsage::unit {
namespace finding_projection {
// The private page transport can remove equal mirrors as each row is
// completed. Ordinary analysis and recovery callers keep the full envelope.
void compact_completed_rows(Value& analysis,const ControlView& control,Value* page_aliases,
                            const Value* page_columns=nullptr);
void project_page_scheduler(Value& finding,const ControlView& control);

inline const Value& member(const Value& value,const char* key) {
    static const Value absent;
    const auto* fields=std::get_if<facts::Object>(&value.data);
    if(!fields)return absent;
    const auto found=fields->find(key);return found==fields->end()?absent:found->second;
}
inline void copy_present(Value& target,const Value& source,const char* key) {
    if(!member(source,key).null())target[key]=member(source,key);
}
// Population validation reads envelope states and falls back to the finding's
// continuation. Direct cards never publish continuation fields. Their primary
// conclusion is frozen immediately before supplementary explanations run.
template<class Publish>
inline void publish_frame_evidence(const Value& result,Publish publish) {
    for(const auto* key:{"frame_components","d_wakeup_investigation","wakeup_source_graph",
            "functions","resource_context","frame_timeline","validation_hypotheses","source_status"})
        publish(key);
    if(member(result,"frame_trace_window").null())publish("frame_trace_window");
}
inline void project_frame_evidence(Value& result,Value& finding,std::initializer_list<const char*> extras) {
    const auto& work=member(finding,"native_frame_work_facts");
    if(member(work,"_sleep_from_finding").null())copy_present(result,finding,"sleep_investigation");
    if(member(work,"_defer_card_evidence").null()) {
        publish_frame_evidence(result,[&](const char* key){copy_present(result,finding,key);});
        copy_present(result,finding,"primary_conclusion");
        copy_present(result,finding,"dependency_continuation");
        copy_present(result,finding,"continuation");
        for(const auto* key:extras)copy_present(result,finding,key);
    } else {
        // Keep each envelope's original field set. A baseline reference may
        // acquire attribution later, during the difference pass.
        facts::Array keys;
        for(const auto* key:extras)if(!member(finding,key).null())keys.emplace_back(key);
        finding["native_frame_work_facts"]["_defer_card_evidence"]=std::move(keys);
    }
}
}

// Publish the identity and already-computed conclusion under the established
// finding envelope. This projection cannot query facts, select a frame, run a
// root rule, or upgrade an unknown result. Native-only context remains intact
// for the population validator and future continuation.
inline void project_finding_envelopes(InvestigationResults& investigation,
        const ScopePlan& plan,const SourceSet& sources,const ComparisonPlan& comparisons) {
    using namespace finding_projection;
    // Promotions can project a single row against the original plan.
    std::vector<const Value*> paired;
    if(investigation.findings.items().size()>1&&!comparisons.items.empty()) {
        paired.resize(plan.scopes.size());
        for(const auto& item:comparisons.items)
            if(!paired.at(item.target_scope))paired[item.target_scope]=&item.comparison;
    }
    for(auto& finding:investigation.findings.items()) {
        if(const auto* done=std::get_if<bool>(&member(finding,"frame_result_complete").data);done&&*done)continue;
        const auto& identity=member(finding,"scope_identity");
        const auto* ordinal=std::get_if<I>(&member(identity,"ordinal").data);
        if(!ordinal||*ordinal<0||std::size_t(*ordinal)>=plan.scopes.size())
            throw std::runtime_error("native finding has no matching planned scope");
        const auto& scope=plan.scopes[std::size_t(*ordinal)];
        if(scope.source_index>=sources.entries.size())throw std::runtime_error("native finding source is unavailable");
        const auto& source=sources.acquire(scope.source_index).descriptor;
        const auto& observation=scope.observation;
        const auto& wrapped=member(observation,"metric");
        const auto& metric=std::holds_alternative<facts::Object>(wrapped.data)?wrapped:observation;
        for(const auto* key:{"observation_id","source_id","trace_id","side"})copy_present(finding,observation,key);
        if(member(finding,"source_id").null())finding["source_id"]=member(source,"source_id");
        if(member(finding,"side").null())finding["side"]=member(source,"side");
        if(member(finding,"trace_id").null())finding["trace_id"]=member(source,"trace_id");
        for(const auto* key:{"metric_id","metric_kind","count","sample_id","metric_definition_id",
                "definition_revision","startup_type","measurement"})finding[key]=member(metric,key);
        Value business_scope=member(metric,"scope");
        if(!std::holds_alternative<facts::Object>(business_scope.data))business_scope=Value::object();
        const auto& location=member(observation,"location");
        const auto& phase=member(location,"phase");
        if(!phase.null()){business_scope["startup_phase"]=phase;finding["startup_phase"]=phase;}
        finding["scope"]=std::move(business_scope);
        finding["physical_execution_identity"]=physical_execution_identity(source,finding["scope"]);
        copy_present(finding,observation,"operation_alignment");
        finding["duration_ns"]=scope.end_ns-scope.start_ns;
        // Complete fact measurement does not authorize a deep investigation.
        // Preserve the kernel's actual execution depth through publication.
        if(member(finding,"analysis_depth").null())finding["analysis_depth"]="shallow";
        facts::Array refs;
        const auto& original=member(source,"original_path");
        refs.push_back(original.null()?member(source,"path"):original);
        if(!location.null())refs.push_back(location);
        finding["evidence_refs"]=std::move(refs);
        Value result=Value::object();
        result["thread_id"]=scope.tid;result["start_time_us"]=scope.start_ns/1000;
        result["end_time_us"]=scope.end_ns/1000;
        result["frame_start_ns"]=scope.start_ns;result["frame_end_ns"]=scope.end_ns;
        result["analysis_depth"]=finding["analysis_depth"];
        for(const auto* key:{"thread_name","process_name"}) {
            copy_present(finding,observation,key);copy_present(result,observation,key);
        }
        project_frame_evidence(result,finding,{"content_paths","content_path_validation",
            "presentation_validation","content_submission_summaries"});
        for(const auto* key:{"states_ns","unknown_ns","query_coverage","evidence",
                "dependency_remaining_nodes","dependency_diagnostic","thread_identity",
                "frame_responsibility","frame_responsibility_status","render_thread_ids",
                "android_frame_scope","joint_frame_scope","frame_display_states_ns","frame_display_unknown_ns",
                "kernel_wait_context",
                "decision_ids","selection","investigation_plan","query_profile","analysis_depth",
                "analysis_purpose","metric_kind",
                "metric_id","count","scope","physical_execution_identity"})
            copy_present(result,finding,key);
        finding["result"]=std::move(result);
        finding["comparison_contract_id"]=member(comparisons.contract,"id");
        if(!paired.empty()) {
            if(const auto* comparison=paired[std::size_t(*ordinal)])finding["comparison"]=*comparison;
        } else for(const auto& item:comparisons.items)if(item.target_scope==std::size_t(*ordinal)) {
            finding["comparison"]=item.comparison;break;
        }
        // Never sort the hypotheses here: their first element is the original
        // deterministic conclusion. Supplementary explanations stay appended.
        // Relative hypotheses and absolute validation must have been computed
        // independently by the native investigation. A missing validation set
        // remains explicit; this projector never duplicates one into the other.
        // top_function was selected from measured exclusive Running by the
        // native function kernel; causal_function follows the first root.
        // A CPU/IO root must not erase the independently measured top function.
    }
}
}
