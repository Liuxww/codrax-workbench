#pragma once

// Complete-unit boundary, 2026-10-16. ABI presence is not behavioral acceptance.
// Ownership and responsibilities: docs/native-analysis-completion-plan.md.
// Actual controller IO: docs/agent-tasks/native-completion-integration-io.md.
#include "fact_store.h"
#include "kernel_api.h"
#include "unit_source_residency.h"
#include <array>
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <map>
#include <string>
#include <vector>
#include <stdexcept>
#include <utility>

// Optional observational extension. The callback is synchronous, serialized on
// the invoking native thread, and must not throw or retain the borrowed phase.
using PerfsageReduceProgressCallback=void (*)(void*,const char*,std::uint64_t,
    std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t) noexcept;

namespace perfsage::unit {

class ExecutionProgress;

using facts::Value;
using I=std::int64_t;

struct ReductionProgress {
    PerfsageReduceProgressCallback callback=nullptr;
    void* context=nullptr;
    std::uint64_t verified_units=0,reduced_units=0,total_units=0;
    std::uint64_t verified_bytes=0,input_bytes=0;
    const char* phase="receipt_validation";
    void notify() const noexcept {
        if(callback)callback(context,phase,verified_units,reduced_units,total_units,verified_bytes,input_bytes);
    }
    void enter(const char* value){phase=value;notify();}
};

struct ControlView {
    const std::uint32_t* cancelled=nullptr;
    std::size_t workers=1; // Already leased from the configured shared worker capacity.
    ReductionProgress* progress=nullptr; // Optional, caller-owned and never used by receipt reader threads.
    ExecutionProgress* execution_progress=nullptr; // Borrowed diagnostic state; never serialized.
};

// Neither descriptors nor diagnostic documents contain the Trace event set.
// An unavailable source has no owner/store and retains its explicit status.
struct SourceEntry {
    Value descriptor=Value::object();
    Value diagnostics=Value::object();
    std::shared_ptr<void> owner;
    const facts::Store* store=nullptr;
    Value recovery_asset=Value::object(); // Stable native fact asset, never a raw working-copy pointer.
    std::size_t residency_index=std::size_t(-1); // Internal cache slot, never serialized.
};
struct SourceLease {
    const SourceEntry* entry;
    const Value& descriptor;
    const Value& diagnostics;
    const std::shared_ptr<void>& owner;
    const facts::Store* store;
    const Value& recovery_asset;
    std::shared_ptr<void> lease;
    static const SourceEntry& empty(){static const SourceEntry value;return value;}
    SourceLease():SourceLease(empty(),{}){}
    SourceLease(const SourceEntry& source,std::shared_ptr<void> pin):entry(&source),
        descriptor(source.descriptor),diagnostics(source.diagnostics),owner(source.owner),
        store(source.store),recovery_asset(source.recovery_asset),lease(std::move(pin)){}
    operator const SourceEntry&()const{return *entry;}
};
struct SourceSet {
    std::vector<SourceEntry> entries; // Original request order, including failures.
    std::shared_ptr<SourceResidency> residency;
    SourceLease acquire(std::size_t index) const {
        const auto& entry=entries.at(index);
        auto pin=residency&&entry.residency_index!=std::size_t(-1)?
            residency->pin(entry.residency_index):std::shared_ptr<void>();
        return SourceLease(entry,std::move(pin));
    }
    struct Range {
        const SourceSet* source;
        struct Iterator {
            const SourceSet* source;std::size_t index;
            SourceLease operator*()const{return source->acquire(index);}
            Iterator& operator++(){++index;return *this;}
            bool operator!=(const Iterator& other)const{return index!=other.index;}
        };
        Iterator begin()const{return {source,0};}
        Iterator end()const{return {source,source->entries.size()};}
    };
    Range loaded()const{return {this};}
};

struct ThreadRange {I tid=0,start_ns=0,end_ns=0;};
struct FrameLink {
    I tid=0,frame_identity=-1,start_ns=0,end_ns=0;
    std::string role; // Existing platform role, not inferred root cause.
};
struct FrozenPlannedDecision {
    const Value full;
    const std::string reference;
    FrozenPlannedDecision(Value decision,std::string ref)
        :full(std::move(decision)),reference(std::move(ref)) {}
};
struct ScopeDescriptor {
    std::size_t ordinal=0,source_index=0;
    I tid=0,start_ns=0,end_ns=0; // Actual evidence bounds; half-open ns.
    Value observation=Value::object(); // Preserve original observed-window bounds/ID.
    std::vector<FrameLink> frame_links;
    std::string purpose; // Existing observation/control/startup purpose.
    // One immutable finalized decision per Fence window, borrowed by its scopes
    // and clones. The compact reference is cached once; never accepted as a
    // native owner from external JSON. Canonical window results keep full facts.
    std::shared_ptr<const FrozenPlannedDecision> frame_decision_identity;
};
struct FrameDirectoryRow {
    std::size_t source_index=0;
    I tid=0,frame_identity=-1,source_call=-1;
    I start_ns=0,end_ns=0;
    I application_code=-1;
    I detection_state=-1; // -1 unmeasured/unknown, 0 normal, 1 observed anomaly.
    std::uint8_t frame_platform=0; // Actual directory row: 0 unknown, 1 AOSP, 2 Harmony.
};
struct FrameDirectory {
    std::vector<FrameDirectoryRow> rows; // All required frames, not just problem operations.
    std::vector<std::string> applications;
    Value diagnostics=Value::object();
};
// Display-only seeds borrow proven Store call positions. They are not frame
// matches, investigation scopes or durable copies of source facts.
struct WindowPreviewSeeds {
    std::vector<FrameDirectoryRow> application_frames;
    std::map<I,std::vector<I>> calls_by_thread;
    std::map<I,std::string> roles_by_thread;
    std::map<I,bool> calls_truncated;
    bool frames_truncated=false;
    bool threads_truncated=false;
};
struct ScopePlan {
    std::vector<ScopeDescriptor> scopes;
    std::shared_ptr<const FrameDirectory> frames; // Compact full inventory for operations.
    // Host-derived demand only; counts remain in the immutable FrameDirectory.
    std::vector<std::uint8_t> comparison_count_only_frames;
    std::vector<std::uint8_t> comparison_count_only_sources;
    std::vector<std::string> comparison_count_only_operations; // Sorted exact identities.
    std::map<std::pair<std::size_t,I>,std::vector<std::pair<I,I>>> comparison_count_only_ranges;
    bool comparison_detail_required(std::size_t index) const {
        return comparison_count_only_frames.empty()||!comparison_count_only_frames.at(index);
    }
    bool comparison_count_only(std::size_t source,I tid,I start,I end) const {
        const auto found=comparison_count_only_ranges.find({source,tid});
        if(found==comparison_count_only_ranges.end())return false;
        const auto& ranges=found->second;
        const auto it=std::upper_bound(ranges.begin(),ranges.end(),start,
            [](I time,const auto& range){return time<range.first;});
        return it!=ranges.begin()&&std::prev(it)->second>=end&&end>start;
    }
    std::map<std::pair<std::size_t,I>,WindowPreviewSeeds> window_preview_seeds;
    Value metrics=Value::array();
    Value frame_inventory=Value::object(); // Inventory summary/coverage, not raw frame JSON.
    Value metric_associations=Value::array();
    Value fence_quality=Value::array();
    Value presentation_ledgers=Value::array(); // M2 diagnose-only facts, one row per source+window.
    std::string presentation_ledger_mode="off"; // Validated once at the native planning entry.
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
// Trusted host-generated PREPAID optional evidence allocations, never a client
// quota or counters restored from saved JSON. Source/loader residency is excluded.
// Shared limits remain 8MiB derived / 256KiB new strings. Memory never grants
// queries: D13 derives its separate basic allowance from authorized frames.
struct EvidenceMemoryReservation {
    std::size_t derived_bytes=0,string_bytes=0;
};
// Only host-produced prepaid allocations are combined here. These limits are
// the existing optional metadata envelope, never a user query/memory grant.
inline EvidenceMemoryReservation combine_evidence_reservations(
        const EvidenceMemoryReservation& a,const EvidenceMemoryReservation& b) {
    constexpr std::size_t bytes=8*1024*1024,strings=256*1024;
    if(a.derived_bytes>bytes||b.derived_bytes>bytes-a.derived_bytes||
            a.string_bytes>strings||b.string_bytes>strings-a.string_bytes)
        throw std::invalid_argument("native optional evidence reservations exceed shared envelope");
    return {a.derived_bytes+b.derived_bytes,a.string_bytes+b.string_bytes};
}
// Immutable views borrowed from verified unit results, never whole-document clones.
struct ComparisonMeasurementUnitView {
    const Value* measurements=nullptr;
    const Value* unit_asset_reference=nullptr;
};
enum class ComparisonPopulationProof {unverified,source_disjoint_units_verified};
Value reduce_comparison_measurements(const std::vector<ComparisonMeasurementUnitView>&,
    EvidenceMemoryReservation& measurement_reservation,
    const EvidenceMemoryReservation& prior_reservation,const ControlView&,
    ComparisonPopulationProof proof=ComparisonPopulationProof::unverified);
struct ComparisonPlan {
    EvidenceMemoryReservation audit_reservation; // M02 only; preserve original diagnostic binding.
    EvidenceMemoryReservation measurement_reservation; // M03 only; combined by composer before U02.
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

struct WorkIdentityView {
    struct Source {
        // Descriptor is borrowed from the composer's SourceSet, which must
        // outlive all view consumers. The view must not escape execute_unit.
        // lifetime owns underlying facts only, NOT the descriptor object.
        const Value* descriptor=nullptr;
        std::shared_ptr<const void> lifetime;
    };
    std::vector<Source> sources;
    EvidenceMemoryReservation prior_reservation; // Already-live M02+M03 optional projections.
    bool identity_table_limited=false; // Composer prepays all simultaneous reference copies.
    Value unit_ref=Value::object(); // unit_identity, analysis_fingerprint, kind, parser_revision only.
    struct PopulationCoverage {
        enum class Status {not_recorded,incomplete,complete};
        Status status=Status::not_recorded;
        // These are INPUT scope/window counts, never frame denominators.
        I requested=-1,enumerated=-1,not_examined=-1;
        const char* unit="not_recorded";
        const char* reason="population_enumeration_not_recorded";
    } population_coverage;
};
struct WorkEvidenceView {
    struct Scope {
        std::size_t source_index=0,ordinal=0;
        I tid=0,start_ns=0,end_ns=0;
        const Value* observation=nullptr;
        const Value* finding=nullptr;
        std::shared_ptr<const ScopeEvidence> evidence;
        std::size_t first_work=0,work_count=0,omitted_work=0;
        bool control=false;
    };
    WorkIdentityView identities;
    std::vector<Scope> scopes;
    // Tight index columns borrow the immutable nine/six/two-width query rows.
    std::vector<std::uint32_t> scope_index;
    std::vector<std::size_t> call_index;
    struct Relation {std::uint32_t scope_index=0;const Value* evidence=nullptr;};
    std::vector<Relation> wakeup_sources; // Borrowed original wake edges: causal_claim stays false.
    std::vector<std::size_t> relation_offsets; // CSR, scopes.size()+1.
    Value normal_population=Value::object(); // Existing frozen inventory counters, not a rescan.
    std::size_t omitted_scopes=0;
    std::size_t unavailable_sources=0;
    std::size_t derived_bytes=0;
    bool capacity_limited=false;
};
WorkEvidenceView collect_work_evidence(const ScopePlan&,const EvidenceSet&,
    const InvestigationResults&,const WorkIdentityView&,const ControlView&);
WorkIdentityView::PopulationCoverage work_population_coverage(const ScopePlan&,
    const Value& frozen_rows,const Value& native_window_rows,const Value& source_summaries,
    const std::string& kind,const ControlView&);
// Returns exactly analysis_depth_summary and work_evidence_summary.
Value project_work_evidence(const WorkEvidenceView&,const ControlView&);
// Summary references borrow original receipt fields. No whole-analysis copies.
struct WorkEvidenceSummaryRef {
    const Value* unit_ref=nullptr;
    const Value* depth=nullptr;
    const Value* work=nullptr;
};
Value reduce_work_evidence(const std::vector<WorkEvidenceSummaryRef>&,
    const Value& frozen_population_ref,const ControlView&,
    const EvidenceMemoryReservation& prior_reservation={});
// project/reduce may return an empty Object if an invalid/exhausted host prepaid
// reservation leaves no room for the fixed optional header. Consumers skip absent
// fields: legacy absence means not_recorded/unknown, never normal or checked.

// Agent 1. Parser/range policies are the applicable frozen config sections.
SourceSet load_sources(const Value& descriptors,const Value& input_assets,
    const Value& parser_policy,const ControlView&);
ScopePlan plan_scopes(const SourceSet&,const Value& range_input,
    const Value& range_policy,const ControlView&);

// Agent 2 owns the concrete query session and the legacy conclusion projection.
// SourceSet, policy, budget_state and cancellation storage outlive the port.
// A query port never escapes its native execution unit or enters a receipt.
std::unique_ptr<ScopeQueryPort> make_scope_queries(const SourceSet&,
    const Value& query_policy,Value& budget_state,const ControlView&,
    const std::vector<std::uint8_t>* count_only_sources=nullptr);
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
// Frozen saved-summary population only: no fact queries or live history IO.
Value frozen_history_population(const Value& history_summary_input,const ControlView&);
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
PERFSAGE_KERNEL int perfsage_analysis_unit_tool_pipeline_abi();
PERFSAGE_KERNEL int perfsage_analysis_unit_io_mapping_abi();
PERFSAGE_KERNEL int perfsage_execute_analysis_unit(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*);
PERFSAGE_KERNEL int perfsage_reduce_analysis_units(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*);
PERFSAGE_KERNEL int perfsage_reduce_analysis_units_observed(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*,PerfsageReduceProgressCallback,void*);
PERFSAGE_KERNEL void perfsage_analysis_unit_result_free(void*);
