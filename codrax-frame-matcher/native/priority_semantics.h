#pragma once
#include <cstdint>
#include <stdexcept>
#include <string_view>

namespace perfsage::analysis {
// Scheduler provenance belongs to a source/request, not to an application call.
// Keep this context separate from the immutable, reusable physical fact Store.
struct PrioritySemantics {
    std::int64_t direction=0; // 0 unknown, 1 smaller is higher, 2 larger is higher.
    const char* authority="unresolved";
    bool platform_conflict=false;
};
inline std::int64_t priority_direction(std::string_view value) {
    if(value.empty()||value=="unknown")return 0;
    if(value=="linux_sched_lower_number_is_higher"||value=="lower_number_is_higher"||
       value=="aosp_sched_lower_number_is_higher"||value=="harmony_sched_lower_number_is_higher")return 1;
    if(value=="higher_number_is_higher"||value=="harmony_sched_higher_number_is_higher")return 2;
    throw std::invalid_argument("unsupported explicit scheduler priority semantics");
}
inline const char* priority_semantics_name(std::int64_t direction) {
    return direction==1?"linux_sched_lower_number_is_higher":
           direction==2?"higher_number_is_higher":"unknown";
}
inline std::int64_t platform_priority_direction(std::string_view platform) {
    if(platform=="aosp"||platform=="android")return 1;
    if(platform=="harmony"||platform=="ohos"||platform=="openharmony"||platform=="guest")return 2;
    return 0;
}
inline PrioritySemantics resolve_priority_semantics(std::string_view explicit_value,
        std::string_view source_format,std::string_view platform) {
    const auto selected=platform_priority_direction(platform);
    const auto source=source_format=="openharmony_sys"||source_format=="openharmony_sys_export"?2:0;
    if(!explicit_value.empty()) {
        const auto direction=priority_direction(explicit_value);
        return {direction,"explicit_source",(source&&direction&&source!=direction)||
            (selected&&direction&&selected!=direction)};
    }
    if(source)return {source,"source_format",selected&&selected!=source};
    if(selected)return {selected,"analysis_platform",false};
    return {};
}
}
