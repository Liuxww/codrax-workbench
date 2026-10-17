#pragma once

#include "analysis_unit_contract.h"

// The concrete definitions are declared by analysis_unit_contract.h. This
// header is the narrow module entry included by the production unit composer.

namespace perfsage::unit {
// Refresh only the projection of current findings/receipts after an authorized
// root promotion. Does not select frames, query facts or evaluate a mechanism.
void refresh_fence_window_contributions(InvestigationResults&,const ScopePlan&);
// Frozen integration port; implementation belongs to parallel task 2.
// Only newly requested scopes are investigated; existing root work is reused.
InvestigationResults investigate_requested_scopes(
    const SourceSet&,const ScopePlan& original_plan,const EvidenceSet&,
    const ComparisonPlan&,ScopeQueryPort&,const Value& resolved_policy,
    Value& budget_state,const std::vector<ScopeRequest>& new_requests,
    const ControlView&);
}
