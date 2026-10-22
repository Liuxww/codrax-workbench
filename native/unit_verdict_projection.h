#pragma once

#include "analysis_unit_contract.h"
#include "analysis_evidence.h"
#include "frame_engine.h"

namespace perfsage::unit {

// Projects already-computed native kernel columns. This layer does not choose
// a cause or infer evidence that the kernel did not measure.
struct ProjectedFrame {
    Value finding=Value::object();
    Value decisions=Value::array();
    Value receipts=Value::array();
};

ProjectedFrame project_frame(const ScopeDescriptor&,const ScopeEvidence&,
    const perfsage::analysis::EvidencePacket&,const PerfsageFrameOutput&,
    const PerfsageFrameNode&,const PerfsageRunningResult*,
    const Value& query_metadata,const Value& policy,
    const std::vector<FunctionDelta>* function_deltas=nullptr,
    I impact_minimum=-1);

} // namespace perfsage::unit
