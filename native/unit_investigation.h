#pragma once

#include "analysis_unit_contract.h"

// The concrete definitions are declared by analysis_unit_contract.h. This
// header is the narrow module entry included by the production unit composer.

namespace perfsage::unit {
// Compose newly investigated work; only an authorized successful promotion may
// replace existing findings and their exact-key main/joined-thread receipts.
void merge_investigation(InvestigationResults&,InvestigationResults,
    const std::vector<ScopeRequest>& authorized_requests);
// Measurement-only view of the existing joint-frame responsibility planner.
// Retains column owners; no root investigation or population admission occurs.
struct ComparisonFrameWork {
    bool attempted=false,ready=false;
    std::string status="not_attempted";
    Value responsibility=Value::object();
    struct Component {
        I thread_id=0;
        std::vector<I> frame_identities;
        ScopeDescriptor scope;
        std::shared_ptr<const ScopeEvidence> evidence;
    };
    std::vector<Component> components;
    std::shared_ptr<const ScopeEvidence> main_evidence,render_evidence;
};
// Source-owned marker index budget, program fixed and shared by all live M03
// contexts in this unit. Not restored or granted from client/saved JSON.
struct ComparisonFrameWorkIndexBudget {
    static constexpr std::size_t limit_bytes=32*1024*1024;
    std::size_t live_bytes=0,peak_bytes=0;
};
class ComparisonFrameWorkIndex;
std::shared_ptr<const ComparisonFrameWorkIndex> make_comparison_frame_work_index(
    const SourceEntry&,ComparisonFrameWorkIndexBudget&,const ControlView&);
Value comparison_frame_work_index_diagnostics(const ComparisonFrameWorkIndex&);
// Caller supplies an already-authorized exact frame and compatible measurement;
// all added owner queries pass through its dedicated comparison-basic budget port.
ComparisonFrameWork query_comparison_frame_work(const SourceEntry&,const ScopeDescriptor&,
    const ScopeEvidence& original,ScopeQueryPort&,const ControlView&,
    const ComparisonFrameWorkIndex&);
// Refresh only the projection of current findings/receipts after an authorized
// root promotion. Does not select frames, query facts or evaluate a mechanism.
// Independent display facts of the requested window, never an analysis scope.
void append_window_raw_previews(const SourceSet&,ScopePlan&,ScopeQueryPort&,
    const InvestigationResults&,const ControlView&);
void refresh_fence_window_contributions(InvestigationResults&,const ScopePlan&);
// Display-only: bind published startup/sparse blocker paths to original facts.
void refresh_published_previews(const SourceSet&,Value& findings,const ControlView&);
// Frozen integration port; implementation belongs to parallel task 2.
// Only newly requested scopes are investigated; existing root work is reused.
InvestigationResults investigate_requested_scopes(
    const SourceSet&,const ScopePlan& original_plan,const EvidenceSet&,
    const ComparisonPlan&,ScopeQueryPort&,const Value& resolved_policy,
    Value& budget_state,const std::vector<ScopeRequest>& new_requests,
    const ControlView&);
}
