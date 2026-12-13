#pragma once
#include "analysis_unit_contract.h"
#include "unit_supplementary_explanations.h"
#include <map>

namespace perfsage { struct FunctionCompute; }
namespace perfsage::unit {
// Shared marker identity policy. Case/semantic API numbers stay significant.
std::string frame_marker_template(std::string);
std::string frame_marker_profile_digest(const Value& profile);
// Exactly the same compact batch accounting is used between correspondence
// groups during frame matching; persisted batches are ignored.
Value effective_frame_marker_history(Value history,const Value& batches,
    const Value& profiles);
// Scope-bounded facts only. Numeric exclusive accounting and aggregation are
// delegated to the same kernel used by the retained Python oracle.
// by_call retains call identity for semantic mechanisms; the default grouped
// output and its ordering remain unchanged.
Value exclusive_frame_work(const Value& functions,const Value& target_running_intervals,
    const ControlView&,bool by_call=false,FunctionCompute* compute=nullptr);
}
