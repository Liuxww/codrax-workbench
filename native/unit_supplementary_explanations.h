#pragma once
#include "analysis_unit_contract.h"
namespace perfsage::unit {
// Scope-bounded facts only. Produces appended causes, never changes a primary.
Value merge_frame_explanations(const Value &existing, const Value &causes,
                               const Value &context, const ControlView &);
Value supplementary_frame_explanations(const Value &findings,
                                       const Value &policy,
                                       const ControlView &);
} // namespace perfsage::unit
