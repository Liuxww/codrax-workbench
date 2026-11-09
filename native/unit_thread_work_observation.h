#pragma once
#include "fact_store.h"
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
