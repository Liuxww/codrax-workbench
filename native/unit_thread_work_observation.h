#pragma once
#include "fact_store.h"
#include <algorithm>
#include <cstdint>
#include <string>

namespace perfsage::unit {
inline bool sparse_running_eligible(std::int64_t running,std::int64_t covered) {
    return running>0&&covered>=0&&covered<=running&&covered<running-covered;
}
inline const char* thread_running_rejection(bool specific_supported,bool excluded,
        bool work_calls_present,bool running_intervals_available) {
    if(specific_supported)return "absolute_specific_cause_has_priority";
    if(excluded)return "specific_work_mechanism_excluded";
    if(work_calls_present)return "work_call_evidence_present";
    if(!running_intervals_available)return "running_intervals_unavailable";
    return nullptr;
}
// Shared JSON observation for uninstrumented, observed Running.
// Eligibility remains with the existing scope/constraint/state-selection gates.
inline facts::Value thread_running_observation(const std::string& label,std::int64_t running_ns) {
    return facts::Object{{"mechanism","thread_high_load"},{"root_cause_id","thread_high_load"},
        {"status","supported"},{"title",label+"高负载"},{"function",facts::Value()},
        {"function_detail",facts::Value()},{"observed_work_ns",running_ns},
        {"evidence_kind","observed_thread_running_without_work_calls"}};
}

inline bool thread_running_evidence(const std::string& kind) {
    return kind=="observed_thread_running_without_work_calls"||
        kind=="observed_thread_running_without_specific_cause";
}

inline bool blocking_thread_scope(const std::string& purpose) {
    return purpose=="wait_dependency_blocker"||purpose=="lock_owner_dependency";
}

// Blocking scopes already establish the dependency and its exact ranges.
// Calls/coverage cannot veto known Running when no specific verdict applies.
inline facts::Value blocking_running_fallback(const std::string& label,std::int64_t running_ns,
        std::int64_t minimum_ns,bool specific_supported,bool excluded,bool running_observed) {
    if(specific_supported||excluded||!running_observed||running_ns<=0||running_ns<minimum_ns)return {};
    auto result=thread_running_observation(label,running_ns);
    result["title"]=label+(label.size()>=6&&label.substr(label.size()-6)=="线程"?"":"线程")+"高负载";
    result["evidence_kind"]="observed_thread_running_without_specific_cause";
    result["state"]="running";result["scheduler_state"]="running";
    result["observed_ns"]=running_ns;result["impact_duration_ns"]=running_ns;
    result["candidate_impact_ns"]=running_ns;result["causal_claim"]=false;
    result["reason"]="native_observed_blocker_running_without_specific_cause";
    return result;
}

inline void bind_blocking_running_fallback(facts::Value& hypothesis,facts::Value& detail) {
    const auto& root=detail.at("root_cause");
    if(!std::holds_alternative<facts::Object>(root.data))return;
    if(root.at("mechanism").text()!="thread_high_load"||root.at("status").text()!="supported"||
            root.at("evidence_kind").text()!="observed_thread_running_without_specific_cause")return;
    const auto measured=std::min(detail.at("contribution_ns").integer(
        detail.at("observed_dependency_contribution_ns").integer()),root.at("impact_duration_ns").integer());
    if(measured<=0||measured<hypothesis.at("impact_threshold_ns").integer())return;
    hypothesis["mechanism"]="sleep_dependency";hypothesis["root_cause_id"]="sleep_dependency";
    hypothesis["status"]="supported";hypothesis["outcome"]="supported";
    hypothesis["reason"]="native_blocker_thread_running_fallback";
    hypothesis["impact_admission"]="scope_impact_threshold";
    hypothesis["impact_duration_ns"]=measured;detail["contribution_ns"]=measured;
    if(std::holds_alternative<facts::Object>(hypothesis.at("decision_audit").data)) {
        hypothesis["decision_audit"]["outcome"]="supported";
        hypothesis["decision_audit"]["reason"]="native_blocker_thread_running_fallback";
    }
}

// A coverage observation, never a specific cause or a regression duration.
inline facts::Value sparse_running_observation(std::int64_t running_ns,std::int64_t covered_ns) {
    return facts::Object{{"mechanism","unknown_cpu_execution"},{"root_cause_id","unknown_cpu_execution"},
        {"status","supported"},{"title","未知CPU执行耗时(函数覆盖不足)"},{"function",facts::Value()},
        {"function_detail",facts::Value()},{"observed_work_ns",running_ns},
        {"covered_running_ns",covered_ns},{"unexplained_running_ns",running_ns-covered_ns},
        {"coverage_ratio",double(covered_ns)/double(running_ns)},
        {"evidence_kind","observed_running_with_insufficient_function_coverage"}};
}
}
