#pragma once
#include "fact_store.h"
#include <string_view>

namespace perfsage::analysis {
// Collect only compact identity pairs while existing readers scan the source.
// Payload owner IDs never become emitter self-reports.
void observe_lock_namespace(facts::Store&,std::int64_t host_tid,std::int64_t host_pid,
    std::string_view marker);
struct LockOwnerResolution {
    std::int64_t thread_id=0,raw_thread_id=0,wake_line=0;
    std::string source="unresolved",reason="owner_and_closing_wakeup_unresolved";
};
LockOwnerResolution resolve_lock_owner(const facts::Store&,std::int64_t waiter,
    std::int64_t namespace_pid,std::int64_t owner,std::string_view owner_name,
    std::int64_t start,std::int64_t end);
}
