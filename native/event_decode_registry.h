#pragma once
#include <string_view>
#include <initializer_list>

namespace perfsage::facts {
// Single registration point for raw event payloads consumed by analysis.
// New consumers must register their events here, including supplemental needs.
// Unregistered records still contribute validated headers, identities and clocks.
enum EventUse : unsigned {analysis_payload=1,export_supplement=2,marker_payload=4,text_body_payload=8,fence_query=16};
struct EventSpec {std::string_view name;unsigned uses;};
inline constexpr EventSpec analysis_events[]={
    {"sched_switch",analysis_payload},
    {"sched_wakeup",analysis_payload},{"sched_wakeup_new",analysis_payload},{"sched_waking",analysis_payload},
    {"sched_blocked_reason",analysis_payload|text_body_payload},{"sched_pi_setprio",analysis_payload},
    {"cpu_frequency",analysis_payload},{"cpu_frequency_limits",analysis_payload},
    {"cpu_idle",analysis_payload|export_supplement},
    {"sched_process_fork",analysis_payload|export_supplement},
    {"sched_process_exit",analysis_payload|export_supplement},
    {"sched_process_free",analysis_payload|export_supplement},{"task_newtask",analysis_payload},
    {"binder_transaction",analysis_payload},{"binder_transaction_received",analysis_payload},
    {"block_rq_issue",analysis_payload|export_supplement},
    {"block_rq_insert",analysis_payload|export_supplement},
    {"block_rq_complete",analysis_payload|export_supplement},
    {"block_rq_error",analysis_payload|export_supplement},
    {"mm_filemap_add_to_page_cache",analysis_payload|export_supplement|text_body_payload},
    {"irq_handler_entry",analysis_payload|export_supplement},{"irq_handler_exit",analysis_payload|export_supplement},
    {"softirq_entry",analysis_payload|export_supplement},{"softirq_exit",analysis_payload|export_supplement},
    {"ipi_entry",analysis_payload|export_supplement|text_body_payload},
    {"ipi_exit",analysis_payload|export_supplement|text_body_payload},
    {"trace_event_clock_sync",analysis_payload|export_supplement|text_body_payload},
    {"print",analysis_payload|export_supplement|marker_payload},
    {"trace_marker",analysis_payload|export_supplement|marker_payload},
    {"tracing_mark_write",analysis_payload|export_supplement|marker_payload},
    {"tracing_mark_write_xacct",analysis_payload|export_supplement|marker_payload},
    {"xacct_tracing_mark_write",analysis_payload|export_supplement|marker_payload},
    {"dma_fence_init",fence_query},{"dma_fence_enable_signal",fence_query},
    {"dma_fence_signaled",fence_query},{"dma_fence_destroy",fence_query},
    {"dma_fence_wait_start",fence_query},{"dma_fence_wait_end",fence_query},
};
inline constexpr unsigned event_uses(std::string_view name) noexcept {
    for(const auto& spec:analysis_events)if(spec.name==name)return spec.uses;
    return 0;
}
// Legacy supplemental scans observe these headers even for an event without a
// payload consumer. Keep that observation; do not infer new facts from it.
inline constexpr bool supplemental_header(std::string_view name) noexcept {
    for(const auto prefix:{"sched_process_","irq_handler_","softirq_","ipi_","block_"})
        if(name.substr(0,std::string_view(prefix).size())==prefix)return true;
    return false;
}
// Payload coverage grew with the block_rq_error completion observation; the
// number is a per-build diagnostic, never a durable fact/cache identity.
inline constexpr const char* event_registry_version="analysis-event-payloads/2";
}
