#pragma once
#include "fact_store.h"

// Scheduler gaps are measurements, never analysis eligibility. Keep the raw
// coverage receipt unchanged; only validate its identity/accounting here.
namespace perfsage::unit {
inline bool observed_scheduler_scope(const facts::Value& coverage) {
    if(!std::holds_alternative<facts::Object>(coverage.data))return false;
    const auto& integrity=coverage.at("trace_integrity");
    if(std::holds_alternative<facts::Object>(integrity.data)&&
            integrity.at("status").text()=="loss_observed")return false;
    // Older typed witnesses may carry only the explicit complete flag.
    if(const auto* complete=std::get_if<bool>(&coverage.at("complete").data);complete&&*complete)return true;
    const auto requested=coverage.at("requested_ns").integer(-1);
    const auto known=coverage.at("known_ns").integer(-1);
    const auto unknown=coverage.at("unknown_ns").integer(-1);
    if(requested<0||known<0||unknown<0||known>requested||unknown!=requested-known)return false;
    return true;
}
}
