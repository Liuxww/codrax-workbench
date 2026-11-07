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
    facts::Array decisions,receipts;
};
FrameWorkAnalysis analyze_frame_work(const ScopeDescriptor&,
    const std::vector<FrameWorkParticipant>&,const ControlView&);
}
