#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Compare fresh, call-local shared-kernel witnesses, never published conclusions.
Value frame_difference(const Value& target,const Value& baseline,const ControlView&);
void append_frame_differences(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    ComparisonPlan&,ScopeQueryPort&,const Value&,Value& budget,const ControlView&,
    InvestigationResults&);
}
