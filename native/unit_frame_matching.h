#pragma once
#include "unit_operations_detail.h"

namespace perfsage::unit::operation_analysis {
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
    const ControlView&,std::optional<FrameMatchPlan>* reusable_frame_matches,
    const OperationBindings* reusable_operations=nullptr,V* operation_profiles=nullptr);
// Narrow numerical/business contract, also used by synthetic parity tests.
// Inputs are compact enriched frames, never serialized Trace event sets.
V match_frame_population(const V& target,const V& baseline,const V& selected,
    const V& marker_history,const ControlView&);
FrameMatchPlan plan_frame_matches(const SourceSet&,const ScopePlan&,
    const OperationBindings&,const V& comparison_input,const ControlView&);
V operation_landmarks(const facts::Store&,const std::string& application,std::int64_t start_ns,std::int64_t end_ns);
V compare_operation_landmarks(const A&,const ControlView&);
V operation_behavior(const facts::Store&,const std::string& platform,std::int64_t start_ns,
                     std::int64_t end_ns,const ControlView&);
V compare_operation_behavior(A,const std::string& application,const ControlView&);
A single_drawing_stages(const A& callbacks,I duration_us,const ControlView&);
A drawing_windows(const V& lane,const std::string& application,std::size_t columns=7);
// Called after the controller has measured references. Unknown/partial facts
// remain partial; normal baseline controls are not fabricated zero rows.
void complete_frame_comparisons(ComparisonPlan&,const EvidenceSet&,const ControlView&);
// D13 basic measurement is independent of root/deep investigation budgets.
void measure_comparison_population(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    ComparisonPlan&,ScopeQueryPort&,const Value& frozen_selection,
    const Value& measurement_binding,Value& budget_state,const ControlView&);
}
