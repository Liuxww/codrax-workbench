#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Borrowed measured facts. No participant publishes an independently admitted
// root. The frame owns admission, ordering and supply-source decomposition.
struct FrameWorkParticipant {
    I tid=0;
    std::string role;
    const ScopeEvidence* evidence=nullptr;
    const Value* measurement=nullptr;
};
struct FrameWorkAnalysis {
    Value metadata=Value::object();
    Value work_observation;
    facts::Array decisions,receipts;
};
// Exclusive measured work coverage; no priority or publication decisions.
const char* measured_running_coverage(const ScopeEvidence&,I& covered);
// Re-evaluate retained observations after final, evidence-complete admission.
void finalize_frame_work_observation(Value&,const char* priority_reason="published_specific_explanation_has_priority");
FrameWorkAnalysis analyze_frame_work(const ScopeDescriptor&,
    const std::vector<FrameWorkParticipant>&,const ControlView&,bool allow_work_observation=false);
}
