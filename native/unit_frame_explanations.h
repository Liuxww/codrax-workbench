#pragma once
#include "analysis_unit_contract.h"
#include "unit_supplementary_explanations.h"
#include <map>

namespace perfsage::unit {
// Shared marker identity policy. Case/semantic API numbers stay significant.
std::string frame_marker_template(std::string);
std::string frame_marker_profile_digest(const Value& profile);
// Exactly the same compact batch accounting is used between correspondence
// groups and before final report explanations; persisted batches are ignored.
Value effective_frame_marker_history(Value history,const Value& batches,
    const Value& profiles);
// Scope-bounded facts only. Numeric exclusive accounting and aggregation are
// delegated to the same kernel used by the retained Python oracle.
Value exclusive_frame_work(const Value& functions,const Value& target_running_intervals,
    const ControlView&);
// Full analyzed cohort is required for normal-frame phase references. Returns
// only the old pipeline's final rare-work then phase-work additions; callers
// compose these after the common supplementary producers, never before primary.
std::map<std::string,Value> frame_work_explanations(const Value& findings,
    const Value& frozen_marker_history,const Value& policy,const ControlView&,
    Value* audit=nullptr);
void frame_work_explanations_to(const Value& findings,const Value& frozen_marker_history,
    const Value& policy,const ControlView&,const FrameExplanationSink& causes,
    const FrameExplanationSink& audit={});
void frame_work_explanations_to(const FindingRowReader& findings,const Value& frozen_marker_history,
    const Value& policy,const ControlView&,const FrameExplanationSink& causes,
    const FrameExplanationSink& audit={});
}
