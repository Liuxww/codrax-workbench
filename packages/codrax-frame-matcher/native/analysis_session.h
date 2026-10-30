#pragma once
#include "kernel_api.h"

// Single computation boundary. All strings/buffers are borrowed for execute;
// the result owns its UTF-8 conclusion document until result_free. There are
// no intermediate fact callbacks or Python-driven phases.
struct PerfsageAnalysisSource {
    const char* path;
    const char* identity;
    const char* dataset_identity;
    const char* execution_identity;
    std::int64_t side; // 0 target, 1 baseline; role is input, pairing is native.
    std::uint64_t max_bytes,max_events,max_record_bytes;
    std::int64_t platform; // Explicit request: 0 unknown/all, 1 AOSP, 2 Harmony, 3 guest; never inferred from calls.
};
struct PerfsageAnalysisWindow {
    std::size_t source;
    std::int64_t tid,start_ns,end_ns;
};
struct PerfsageAnalysisPolicy {
    std::uint64_t version;
    double function_minimum_ms,function_minimum_ratio;
    std::uint64_t wake_depth,wake_nodes;
    std::int64_t wake_minimum_ns;
    std::int64_t low_priority_known[3]; // Linux, AOSP, Harmony; guest uses Harmony.
    double low_priority_threshold[3];
    double low_priority_minimum_ms,low_priority_minimum_ratio,network_minimum_ms;
    std::int64_t supply_threshold_known;
    double supply_threshold_ms,sleep_supply_ratio;
    double explanation_minimum_ms,mechanism_minimum_ms,mechanism_minimum_ratio;
};
struct PerfsageAnalysisRequest {
    std::uint64_t abi_version;
    const PerfsageAnalysisSource* sources;std::size_t source_count;
    const PerfsageAnalysisWindow* windows;std::size_t window_count;
    const PerfsageAnalysisPolicy* policy;
    const char* unit_identity; // Coarse work/recovery identity, never a frame ID.
    // Caller cancellation flag only, never a computation callback.
    const std::uint32_t* cancelled;
};
struct PerfsageAnalysisResult {
    const char* data;std::size_t size;
    void* owner;
};
PERFSAGE_KERNEL int perfsage_analysis_session_abi();
PERFSAGE_KERNEL int perfsage_execute_analysis(const PerfsageAnalysisRequest*,PerfsageAnalysisResult*);
PERFSAGE_KERNEL void perfsage_analysis_result_free(void*);
