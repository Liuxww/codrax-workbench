#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
Value measure_difference_window(const facts::Store&,const ScopeDescriptor&,const ScopeEvidence&,const ControlView&);
// Compare fresh, call-local shared-kernel witnesses, never published conclusions.
Value frame_difference(const Value& target,const Value& baseline,const ControlView&);
void append_frame_differences(const ScopePlan&,ComparisonPlan&,const ControlView&,InvestigationResults&);
}
