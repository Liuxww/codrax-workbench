#pragma once

// Complete-unit boundary, 2026-10-16. ABI presence is not behavioral acceptance.
// Ownership and responsibilities: docs/native-analysis-completion-plan.md.
// Actual controller IO: docs/agent-tasks/native-completion-integration-io.md.
#include "fact_store.h"
#include "kernel_api.h"
#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace perfsage::unit {

using facts::Value;
using I=std::int64_t;

struct ControlView {
    const std::uint32_t* cancelled=nullptr;
    std::size_t workers=1; // Already leased from the configured shared worker capacity.
};

// Neither descriptors nor diagnostic documents contain the Trace event set.
// An unavailable source has no owner/store and retains its explicit status.
struct SourceEntry {
    Value descriptor=Value::object();
    Value diagnostics=Value::object();
    std::shared_ptr<void> owner;
    const facts::Store* store=nullptr;
    Value recovery_asset=Value::object(); // Stable native fact asset, never a raw working-copy pointer.
};
struct SourceSet {
    std::vector<SourceEntry> entries; // Original request order, including failures.
};

struct ThreadRange {I tid=0,start_ns=0,end_ns=0;};
struct FrameLink {
    I tid=0,frame_identity=-1,start_ns=0,end_ns=0;
    std::string role; // Existing platform role, not inferred root cause.
};
struct ScopeDescriptor {
    std::size_t ordinal=0,source_index=0;
    I tid=0,start_ns=0,end_ns=0; // Actual evidence bounds; half-open ns.
    Value observation=Value::object(); // Preserve original observed-window bounds/ID.
    std::vector<FrameLink> frame_links;
    std::string purpose; // Existing observation/control/startup purpose.
};
struct FrameDirectoryRow {
    std::size_t source_index=0;
    I tid=0,frame_identity=-1,source_call=-1;
    I start_ns=0,end_ns=0;
    I application_code=-1;
    I detection_state=-1; // -1 unmeasured/unknown, 0 normal, 1 observed anomaly.
};
struct FrameDirectory {
    std::vector<FrameDirectoryRow> rows; // All required frames, not just problem operations.
    std::vector<std::string> applications;
    Value diagnostics=Value::object();
};
struct ScopePlan {
    std::vector<ScopeDescriptor> scopes;
    std::shared_ptr<const FrameDirectory> frames; // Compact full inventory for operations.
    Value metrics=Value::array();
    Value frame_inventory=Value::object(); // Inventory summary/coverage, not raw frame JSON.
    Value metric_associations=Value::array();
    Value fence_quality=Value::array();
    Value external_frame_resolution=Value::array();
    Value fragment_inventory=Value::object();
    Value diagnostics=Value::object();
};

template<class T> struct ColumnView {
    const T* data=nullptr;
    std::size_t size=0; // Scalar elements, not rows; widths below are fixed.
};
struct ScopeEvidence {
    ScopeDescriptor scope;
    // Retains query-column/name buffers until every native consumer finishes.
    // No borrowed pointer or shared_ptr is serialized into a durable receipt.
    std::shared_ptr<const void> lifetime;
    std::array<I,5> states_ns{}; // Running, Runnable, Sleep, D, IO.
    I unknown_ns=0;
    ColumnView<I> calls; // Existing source-query call layout, nine columns.
    ColumnView<I> call_states; // Six measured state/coverage columns per call.
    ColumnView<I> source_calls; // query index, original source-call identity.
    ColumnView<I> running; // query index, start, end.
    ColumnView<I> function_loads; // Six measured columns per name; never a verdict.
    ColumnView<std::string> names;
    Value metadata=Value::object(); // Bounded query context/quality, no raw event dump.
};
struct ScopeRequest {
    std::size_t source_index=0;
    I tid=0;
    std::vector<ThreadRange> ranges; // Exact disjoint contribution intervals.
    std::string profile; // Existing query profile/fact-family contract.
    Value identity=Value::object();
};
class ScopeQueryPort {
public:
    virtual ~ScopeQueryPort()=default;
    virtual std::shared_ptr<const ScopeEvidence> query(const ScopeRequest&)=0;
};
struct EvidenceSet {
    // Align with ScopePlan.scopes; absence is explicit, never a fabricated zero.
    std::vector<std::shared_ptr<const ScopeEvidence>> scopes;
    Value diagnostics=Value::object();
    struct Additional {
        ScopeRequest request;
        std::shared_ptr<const ScopeEvidence> evidence; // Null means unavailable, never measured zero.
    };
    std::vector<Additional> additional;
};

struct FunctionDelta {
    std::string name;
    I running_delta_ns=0,call_delta=0;
};
struct ComparisonItem {
    std::size_t target_scope=0;
    std::vector<std::size_t> baseline_scopes;
    Value comparison=Value::object(); // Original paired/cohort/uncomparable fields.
    std::vector<FunctionDelta> function_deltas;
};
struct ComparisonPlan {
    std::vector<ComparisonItem> items;
    Value contract=Value::object();
    Value operation_bindings=Value::array();
    Value operation_inventory=Value::object();
    Value population_discovery=Value::object();
    Value representative_plan=Value::object();
    Value deep_investigation_plan=Value::object();
    std::vector<ScopeRequest> evidence_requests;
};
struct InvestigationResults {
    Value findings=Value::array();
    Value decisions=Value::array();
    Value optimizations=Value::array();
    Value explanation_receipts=Value::array();
    Value display_evidence=Value::object(); // Existing bounded report evidence only.
    Value diagnostics=Value::object();
    Value analysis_fields=Value::object(); // Mode-specific business fields, disjoint from population fields.
    Value continuation=Value::object(); // Includes eligible_observation_ids for coarse continuation routing.
    Value model_candidates=Value::object(); // Optional bounded Codrax candidate audit; no model call.
};
struct PopulationOutput {
    Value analysis_fields=Value::object(); // Original groups/validation/impact/etc.
    Value receipt=Value::object();
    std::vector<ScopeRequest> next_requests;
    bool complete=false; // Controller must not publish an unfinished round as complete.
    Value continuation=Value::object();
};

// Agent 1. Parser/range policies are the applicable frozen config sections.
SourceSet load_sources(const Value& descriptors,const Value& input_assets,
    const Value& parser_policy,const ControlView&);
ScopePlan plan_scopes(const SourceSet&,const Value& range_input,
    const Value& range_policy,const ControlView&);

// Agent 2 owns the concrete query session and the legacy conclusion projection.
// SourceSet, policy, budget_state and cancellation storage outlive the port.
// A query port never escapes its native execution unit or enters a receipt.
std::unique_ptr<ScopeQueryPort> make_scope_queries(const SourceSet&,
    const Value& query_policy,Value& budget_state,const ControlView&);
EvidenceSet measure_scopes(const ScopePlan&,ScopeQueryPort&,const ControlView&);
InvestigationResults investigate_scopes(const SourceSet&,const ScopePlan&,
    const EvidenceSet&,const ComparisonPlan&,ScopeQueryPort&,
    const Value& analysis_policy,Value& budget_state,const ControlView&);

// Agent 3. A comparison never mutates the source evidence or chooses a root.
ComparisonPlan plan_comparisons(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    const Value& comparison_input,const Value& comparison_policy,
    Value& budget_state,const ControlView&);
PopulationOutput validate_population(const ScopePlan&,const EvidenceSet&,
    const ComparisonPlan&,const InvestigationResults&,ScopeQueryPort&,
    const Value& validation_policy,Value& budget_state,const ControlView&);
Value reduce_receipts(const Value& ordered_receipt_refs,const Value& frozen_input,
    const ControlView&);

// Main agent: boundary validation, module composition and completed output only.
Value execute_unit(const Value& frozen_request,const ControlView&);

} // namespace perfsage::unit

// New ABI family: never reinterpret the explicit-window session ABI 2.
struct PerfsageAnalysisUnitResult {
    const char* data;
    std::size_t size;
    void* owner;
};
PERFSAGE_KERNEL int perfsage_analysis_unit_abi();
PERFSAGE_KERNEL int perfsage_execute_analysis_unit(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*);
PERFSAGE_KERNEL int perfsage_reduce_analysis_units(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*);
PERFSAGE_KERNEL void perfsage_analysis_unit_result_free(void*);
