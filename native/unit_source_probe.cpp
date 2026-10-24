#include "unit_source_probe.h"
#include <algorithm>
#include <limits>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using O=facts::Object;using A=facts::Array;
void check(const ControlView& control){if(control.cancelled&&*control.cancelled)throw std::runtime_error("source probe cancelled");}
const Value& field(const Value& value,const char* key){
    static const Value none;const auto* map=std::get_if<O>(&value.data);
    if(!map)return none;const auto found=map->find(key);return found==map->end()?none:found->second;
}
const A& rows(const Value& value){static const A empty;const auto* result=std::get_if<A>(&value.data);return result?*result:empty;}
I count(std::uint64_t value){return I((std::min)(value,std::uint64_t((std::numeric_limits<I>::max)())));}
bool known(const Value& family){const auto status=field(family,"status").text();return status=="available"||status=="available_empty"||status=="partial";}
bool complete(const Value& family){const auto* value=std::get_if<bool>(&field(family,"complete").data);return value&&*value;}
Value evidence_capabilities(const SourceEntry& entry,const Value& coverage){
    const auto& families=field(coverage,"families");A result;
    struct Mapping{const char* name;const char* family;const char* semantics;};
    const Mapping mappings[]{
        {"scheduler","scheduler","thread_state_intervals"},{"wakeup","wakeup","wakeup_relationship"},
        {"blocked_reason","blocked_reasons","kernel_blocked_reason"},{"frequency","cpu_frequency","frequency_points"},
        {"frequency_limit","cpu_frequency_limits","explicit_cpu_limit_points"},{"function","functions","function_intervals"},
        {"binder_endpoint","binder","transaction_endpoint_only"},{"binder_delivery","","delivery_only_not_service_owner"}};
    for(const auto& mapping:mappings){
        const auto& family=field(families,mapping.family);const bool available=entry.store&&known(family);
        const auto value=available?field(family,"row_count"):Value();
        const auto status=!available?"unavailable":value.integer()>0?
            (field(family,"status").text()=="partial"?"partial":"observed"):
            complete(family)?"unobserved":"unknown";
        result.emplace_back(O{{"family",mapping.name},{"event_count",value},{"evidence_status",status},
            {"missing_reason",value.integer()>0?Value():!available?
                (field(family,"reason").null()?Value("coverage_not_recorded"):field(family,"reason")):
                complete(family)?Value("events_not_observed"):field(family,"reason")},
            {"coverage_status",field(family,"status")},
            {"complete",available?field(family,"complete"):Value(false)},
            {"semantics",mapping.semantics},{"judgment_status","requires_scoped_evidence"},{"device_validation","not_verified"}});
    }
    return O{{"schema","evidence-capabilities/1"},{"source_id",field(entry.descriptor,"source_id")},
        {"format",field(entry.descriptor,"format")},{"adapter_version",entry.store?"cpp_fact_store":"unknown"},
        {"clock_domain","trace-local"},{"unit","ns"},
        {"start_ns",entry.store&&entry.store->first>=0?Value(entry.store->first):Value()},
        {"end_ns",entry.store&&entry.store->first>=0?Value(entry.store->last):Value()},
        {"read_status",entry.store?(entry.store->quality_count?Value("partial"):Value("read")):field(entry.descriptor,"status")},
        {"families",std::move(result)}};
}
Value source_row(const SourceEntry& entry,const ControlView& control){
    Value row=entry.descriptor;const auto& coverage=field(entry.diagnostics,"fact_family_coverage");
    row["fact_family_coverage"]=coverage;row["evidence_capabilities"]=evidence_capabilities(entry,coverage);
    row["elapsed_ms"]=field(entry.diagnostics,"elapsed_ms").null()?Value(0):field(entry.diagnostics,"elapsed_ms");
    row["diagnostics"]=entry.diagnostics;
    A capabilities,unavailable;
    const std::pair<const char*,const char*> mapping[]{
        {"scheduler_intervals","scheduler"},{"synchronous_markers","functions"},{"asynchronous_markers","async_markers"},
        {"wakeup_sources","wakeup"},{"binder_endpoints_partial","binder"},{"typed_block_io_pairs","io_intervals"},
        {"kernel_blocked_reasons","blocked_reasons"},{"cpu_frequency_points","cpu_frequency"},
        {"cpu_idle_intervals","cpu_idle"},{"explicit_present_signals","present_signals"}};
    for(const auto& item:mapping){const auto& family=field(field(coverage,"families"),item.second);
        (entry.store&&known(family)&&field(family,"row_count").integer()>0?capabilities:unavailable).emplace_back(item.first);}
    row["capabilities"]=std::move(capabilities);row["unavailable_capabilities"]=std::move(unavailable);
    if(!entry.store)return row;
    const auto& store=*entry.store;A issues,anomalies;
    // Only the bounded diagnostics cross JSON; no event/fact tables are dumped.
    for(const auto& issue:store.event_rows("quality")){check(control);const auto reason=issue.at("reason").text();
        if(issues.size()<20)issues.push_back(issue.project());
        if(reason.find("lifecycle")!=std::string::npos&&anomalies.size()<20)anomalies.push_back(issue.project());}
    I lifecycle_count=0,open=0;
    const auto* lifecycle=store.metadata_family("thread_lifecycles");
    if(lifecycle)if(const auto* mapping=std::get_if<O>(&lifecycle->data))for(const auto& thread:*mapping)
        for(const auto& life:rows(thread.second)){check(control);++lifecycle_count;if(field(life,"end_ns").null())++open;}
    const auto& lifecycle_coverage=field(field(coverage,"families"),"thread_lifecycle");
    const bool lifecycle_known=known(lifecycle_coverage);
    row["identity"]=O{{"thread_count",I(store.thread_names().size())},
        {"lifecycle_count",lifecycle_known?Value(lifecycle_count):Value()},
        {"open_lifecycles",lifecycle_known?Value(open):Value()},{"anomalies",std::move(anomalies)},
        {"lifecycle_coverage",lifecycle_coverage}};
    row["event_count"]=count(store.event_count);row["quality_issue_count"]=count(store.quality_count);
    row["quality"]=O{{"status",store.quality_count?"partial":"observed"},{"issues",std::move(issues)},
        {"issue_count",count(store.quality_count)},{"open_markers",count(store.open_markers)}};
    row["clock"]=O{{"domain","trace-local"},{"unit","ns"},
        {"first_ns",store.first<0?Value():Value(store.first)},{"last_ns",store.first<0?Value():Value(store.last)},
        {"duration_ns",store.first<0?Value():Value(store.last-store.first)},
        {"per_cpu_monotonic",Value()},{"cross_cpu_total_order","not_proven"}};
    for(const char* key:{"extractor_backend","scheduler_backend","marker_backend"})row[key]="cpp_fact_store";
    return row;
}
}
Value source_probe(const SourceSet& sources,const Value& input,const ControlView& control){
    A result;for(const auto& source:sources.loaded()){check(control);result.push_back(source_row(source,control));}
    SourceSet catalogue;
    catalogue.residency=sources.residency;
    for(const auto& descriptor:rows(field(input,"probe_source_catalogue"))){
        SourceEntry entry;entry.descriptor=descriptor;catalogue.entries.push_back(std::move(entry));
    }
    if(catalogue.entries.empty())catalogue=sources;
    else for(auto& entry:catalogue.entries)for(const auto& source:sources.loaded())
        if(field(entry.descriptor,"source_id").text()==field(source.descriptor,"source_id").text())entry=source;
    return O{{"schema","native-source-probe/1"},{"sources",std::move(result)},
        {"metric_associations",locate_probe_metrics(catalogue,field(input,"metrics"),control)}};
}
}
