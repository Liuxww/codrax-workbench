#include "unit_source_projection.h"
#include "unit_business.h"

namespace perfsage::unit {
namespace {
using O=facts::Object;
using A=facts::Array;
const Value& field(const Value& value,const char* key) {
    static const Value empty;
    const auto* fields=std::get_if<O>(&value.data);
    if(!fields)return empty;
    const auto found=fields->find(key);return found==fields->end()?empty:found->second;
}
const A& rows(const Value& value) {
    static const A empty;const auto* result=std::get_if<A>(&value.data);return result?*result:empty;
}
Value capabilities(const Value& coverage) {
    const auto& families=field(coverage,"families");O result;
    const std::pair<const char*,const char*> mappings[]{
        {"scheduler_intervals","scheduler"},{"function_intervals","functions"},
        {"wakeup_events","wakeup"},{"priority_events","priorities"},
        {"cpu_frequency_events","cpu_frequency"},{"cpu_frequency_limit_events","cpu_frequency_limits"},
        {"blocked_reason_events","blocked_reasons"},{"block_io_intervals","io_intervals"},
        {"interrupt_intervals","interrupts"},{"cpu_idle_intervals","cpu_idle"},
        {"present_signal_events","present_signals"},{"binder_endpoint_events","binder"},
        {"filemap_events","filemap"}};
    for(const auto& mapping:mappings) {
        const auto& family=field(families,mapping.second);
        const auto& count=field(family,"row_count");const auto status=field(family,"status").text();
        // A row count witnesses presence, not complete evidence. Keep the
        // actual family coverage separately instead of upgrading partial data.
        result[mapping.first]=O{{"count",count},{"status",count.null()?"unknown":
            count.integer()>0?"observed":status=="available_empty"?"unavailable":status.empty()?"unknown":status},
            {"coverage_status",status.empty()?Value("unknown"):Value(status)},
            {"complete",field(family,"complete")},{"reason",field(family,"reason")}};
    }
    // These are different units from the fact-family inventory. Endpoint rows
    // must not be reported as completed Binder pairs or raw block/IRQ events.
    for(const auto* name:{"binder_endpoint_pairs","block_io_events","interrupt_events","cpu_idle_events"})
        result[name]=O{{"status","unknown"},{"count",Value()},
            {"reason","not_recorded_in_compact_source_inventory"}};
    return result;
}
}

Value project_source_summary(const SourceEntry& source,const ScopePlan& plan,
        std::size_t index,const std::string& mode,Value descriptor) {
    descriptor["physical_execution_identity"]=physical_execution_identity(descriptor,descriptor);
    if(!source.store)return descriptor;
    const Value* inventory=nullptr;
    for(const auto& row:rows(field(plan.fragment_inventory,"sources")))
        if(field(field(row,"identity"),"source_id").text()==field(descriptor,"source_id").text()){
            inventory=&row;break;
        }
    if(inventory) {
        const auto& coverage=field(*inventory,"fact_family_coverage");
        descriptor["fact_capabilities"]=capabilities(coverage);
        descriptor["fact_family_coverage"]=coverage;
    }
    A applications;
    // This compact summary was built from the unified directory once. Do not
    // rescan every frame once per source in a large version batch.
    for(const auto& row:rows(field(plan.frame_inventory,"source_counts")))
        if(field(row,"source_id").text()==field(descriptor,"source_id").text()||
           (field(row,"source_id").null()&&field(row,"source_index").integer(-1)==I(index))) {
            applications=rows(field(row,"applications"));break;
        }
    descriptor["frame_applications"]=std::move(applications);
    descriptor["extractor_backend"]="cpp_fact_store";
    descriptor["scheduler_backend"]="cpp_fact_store";
    descriptor["marker_backend"]="cpp_fact_store";
    if(field(descriptor,"archive_member").null())descriptor["archive_member"]=Value();
    if(field(descriptor,"adapter_caveats").null())descriptor["adapter_caveats"]=A{};
    if(!mode.empty()&&mode!="external"&&field(descriptor,"side").text()=="baseline")
        descriptor["analysis_role"]="baseline_support";
    // Retain the legacy marker for public consumers. This means root work was
    // skipped; the explicit replacement field documents retained frame facts.
    if(field(descriptor,"root_cause_analysis_skipped").text()=="target_no_jank")
        descriptor["analysis_skipped"]="target_no_jank";
    const auto& detection=field(descriptor,"jank_detection");
    if(std::holds_alternative<O>(detection.data)&&field(detection,"detected_frames").integer()==0&&
       (mode=="jank_event_sync"||mode=="jank_event_async"))
        descriptor["jank_detection"]["reason"]="no_matching_jank_events";
    return descriptor;
}
}
