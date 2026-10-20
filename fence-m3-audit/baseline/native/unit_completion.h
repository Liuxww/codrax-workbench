#pragma once
#include "fact_store.h"
#include <set>

namespace perfsage::unit {
// Run completion and causal explanation coverage have different meanings.
// This is the pre-migration _assess_run_status contract; an unexplained frame
// does not itself mean IO preparation or execution failed.
inline void assess_run_completion(facts::Value& analysis) {
    using facts::Value;using facts::Array;using facts::Object;
    static const Array empty;
    const auto rows=[&](const char* key)->const Array& {
        const auto* values=std::get_if<Array>(&analysis.at(key).data);return values?*values:empty;
    };
    const auto truth=[](const Value& value){const auto* flag=std::get_if<bool>(&value.data);return flag&&*flag;};
    const auto field=[](const Value& value,const char* key)->const Value& {
        static const Value absent;
        if(!std::holds_alternative<Object>(value.data))return absent;
        return value.at(key);
    };
    std::size_t observed=0,active=0;bool input_gap=false;
    for(const auto& source:rows("sources")) {
        const bool measured=source.at("status").text()=="observed";observed+=measured;
        if(!truth(source.at("skipped_invalid"))&&!truth(source.at("analysis_skipped"))) {
            ++active;input_gap|=!measured;
        }
    }
    std::size_t unresolved_metrics=0,unresolved_fences=0;
    const std::set<std::string> localized{"matched","exact_identity_or_exact_interval",
        "scope_only_unassociated","range_split_by_observed_application_threads",
        "native_frame_duration","interval_scope_without_exact_directory_frame_identity",
        "superseded_by_configured_jank_detection"};
    // These native receipts describe resolved input ranges, not a causal or
    // application-to-Fence proof. Preserve their stricter association details.
    for(const auto& row:rows("metric_associations"))
        unresolved_metrics+=localized.count(row.at("status").text())==0;
    for(const auto& row:rows("present_fence_quality"))unresolved_fences+=row.at("status").text()!="observed";
    const auto& conversion=analysis.at("io_conversion");
    const bool io_gap=truth(field(conversion,"enabled"))&&field(conversion,"requested").integer()>0&&
        field(conversion,"status").text()!="succeeded";
    analysis["status"]=active&&observed==0?"failed":input_gap||unresolved_metrics||unresolved_fences||io_gap?"partial":"succeeded";
    const auto& contract=analysis.at("comparison_contract");
    const std::set<std::string> comparable{"single_dataset","paired","stratified_normalized","raw_counts_only"};
    bool compatible=comparable.count(contract.at("method").text())>0;
    if(const auto* kinds=std::get_if<Object>(&contract.at("by_metric_kind").data))
        for(const auto& row:*kinds)compatible&=row.second.at("method").text()!="not_comparable";
    analysis["acceptance_status"]=!rows("metrics").empty()&&!unresolved_metrics&&compatible?"analysis_reconciled":
        !rows("sources").empty()&&observed==rows("sources").size()?"probe_passed":
        rows("sources").empty()?"synthetic_only":"unverified_input";
}
}
