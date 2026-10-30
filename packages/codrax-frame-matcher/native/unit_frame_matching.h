#pragma once
#include "unit_operations_detail.h"

namespace perfsage::unit::operation_analysis {
// Workbook-selected anomalies; same directory, operation binder and matcher.
V execute_standalone_frame_matching(const V&,const ControlView&);
// Frame correspondence owns no facts. References borrow source indices and
// request ordinary shallow measurements through the controller's query port.
struct FrameMatchPlan {
    V document=V::object();
    EvidenceMemoryReservation audit_reservation; // Program-prepaid optional metadata only.
    std::vector<ScopeRequest> references;
    std::map<std::size_t,V> by_target_scope;
};
// A local catalogue can freeze correspondence before fact hydration. Reuse
// those value references while measuring quantitative comparisons on full facts.
ComparisonPlan plan_comparisons(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    const V& comparison_input,const V& comparison_policy,V& budget_state,
    const ControlView&,std::optional<FrameMatchPlan>* reusable_frame_matches);
// Narrow numerical/business contract, also used by synthetic parity tests.
// Inputs are compact enriched frames, never serialized Trace event sets.
V match_frame_population(const V& target,const V& baseline,const V& selected,
    const V& marker_history,const ControlView&);
FrameMatchPlan plan_frame_matches(const SourceSet&,const ScopePlan&,
    const OperationBindings&,const V& comparison_input,const ControlView&);
// Called after the controller has measured references. Unknown/partial facts
// remain partial; normal baseline controls are not fabricated zero rows.
void complete_frame_comparisons(ComparisonPlan&,const EvidenceSet&,const ControlView&);
// D13 basic measurement is independent of root/deep investigation budgets.
void measure_comparison_population(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    ComparisonPlan&,ScopeQueryPort&,const Value& frozen_selection,
    const Value& measurement_binding,Value& budget_state,const ControlView&);
}
