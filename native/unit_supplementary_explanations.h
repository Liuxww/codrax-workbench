#pragma once
#include "analysis_unit_contract.h"
namespace perfsage::unit {
// Ordinary metrics and raw Fence/startup scopes share one admission contract.
bool frame_explanation_target(const Value &finding);
// Attach existing dependency results after all supplementary producers merge.
void project_blocking_evidence(Value &causes, const Value &finding,
                               const ControlView &);
// Scope-bounded facts only. Produces appended causes, never changes a primary.
Value merge_frame_explanations(const Value &existing, const Value &causes,
                               const Value &context, const ControlView &);
Value supplementary_frame_explanations(const Value &findings,
                                       const Value &policy,
                                       const ControlView &);
} // namespace perfsage::unit
