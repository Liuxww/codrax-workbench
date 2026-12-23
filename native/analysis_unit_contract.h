#pragma once
#include <mutex>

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
#include <optional>
#include <string>
#include <vector>
#include <stdexcept>
#include <utility>

// Optional observational extension. The callback is synchronous, serialized on
// the invoking native thread, and must not throw or retain the borrowed phase.
using PerfsageReduceProgressCallback=void (*)(void*,const char*,std::uint64_t,
    std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t) noexcept;

namespace perfsage { class OpenTraceFile; class MappedInput; }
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

class SummaryFactCache;
struct WindowSourceIndex;
struct ControlView {
    const std::uint32_t* cancelled=nullptr;
    std::size_t workers=1; // Already leased from the configured shared worker capacity.
    ReductionProgress* progress=nullptr; // Optional, caller-owned and never used by receipt reader threads.
    ExecutionProgress* execution_progress=nullptr; // Borrowed diagnostic state; never serialized.
    SummaryFactCache* summary_facts=nullptr; // Only the summary query boundary supplies this owner.
    std::vector<WindowSourceIndex>* window_indexes=nullptr; // Per-unit raw parse indexes, in manifest order.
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
    std::shared_ptr<void> summary_query_lease;
};
class SummaryFactCache {
    std::mutex input_mutex_,store_mutex_;
    struct Saved {
        SourceEntry entry;
        Value decode_statistics;
        std::string path;
        std::uintmax_t bytes=0;
        SourceEntry resident;
        std::uintmax_t resident_bytes=0;
        std::size_t last_used=0;
    };
    struct TextIndex {
        std::mutex mutex;
        std::string path;
        bool ready=false;
    };
    std::string directory_;
    std::map<std::string,Saved> entries_;
    std::map<std::string,std::timed_mutex> query_locks_;
    std::map<std::string,std::shared_ptr<const OpenTraceFile>> raw_inputs_;
    std::map<std::string,std::shared_ptr<TextIndex>> text_indexes_;
    std::uintmax_t index_bytes_=0;
    std::uintmax_t bytes_=0;
    std::size_t next_=0;
    std::size_t access_=0;
    std::uintmax_t resident_bytes_=0;
    void retain(const std::string&,const SourceEntry&);
public:
    explicit SummaryFactCache(std::string directory):directory_(std::move(directory)) {}
    std::shared_ptr<const OpenTraceFile> open_input(const std::string& path,const Value& identity);
    std::string text_index(const std::string& path,const Value& identity,
        const MappedInput&,const std::uint32_t* cancelled);
    std::shared_ptr<void> lock_query(const std::string&,const ControlView&);
    bool restore(const std::string&,SourceEntry&,const ControlView&,bool resident);
    void save(const std::string&,const SourceEntry&,const ControlView&,bool resident);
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
struct RadarOperationFrame {
    I start_ns;
    std::optional<std::size_t> directory_row;
};
struct ScopeDescriptor {
    std::size_t ordinal=0,source_index=0;
    I tid=0,start_ns=0,end_ns=0; // Actual evidence bounds; half-open ns.
    Value observation=Value::object(); // Preserve original observed-window bounds/ID.
    std::vector<FrameLink> frame_links;
    std::string purpose; // Existing observation/control/startup purpose.
    std::vector<I> dependency_ancestry; // Native-only lock seed; shared Sleep cycle checks.
    // One immutable finalized decision per Fence window, borrowed by its scopes
    // and clones. The compact reference is cached once; never accepted as a
    // native owner from external JSON. Canonical window results keep full facts.
    std::shared_ptr<const FrozenPlannedDecision> frame_decision_identity;
    std::optional<RadarOperationFrame> radar_operation_frame;
};
struct FrameDirectoryRow {
    std::size_t source_index=0;
    I tid=0,frame_identity=-1,source_call=-1;
    I start_ns=0,end_ns=0;
    I application_code=-1;
    I detection_state=-1; // -1 unmeasured/unknown, 0 normal, 1 observed anomaly.
    std::uint8_t frame_platform=0; // Actual directory row: 0 unknown, 1 AOSP, 2 Harmony.
    bool application_main=false,linked_render=false;
    bool radar_observed=false; // Valid report attributed to this callback, independent of severity.
};
struct FrameThresholdSample {
    FrameDirectoryRow frame;
    I value=0,threshold=0; // Detector-native measurement in nanoseconds.
};
enum class AospFrameWindowBasis : std::uint8_t {jank_marker_render_end,on_vsync,previous_do_frame_end,jank_marker_do_frame_end};
struct AospFrameWindow {
    I start_ns=-1,jank_frames=-1;
    AospFrameWindowBasis basis=AospFrameWindowBasis::previous_do_frame_end;
    I end_ns=-1; // Original analysis window; raw doFrame identity stays unchanged.
    I common_end_ns=-1; // Independently retained end for previous-doFrame comparisons.
};
struct FrameDirectory {
    std::vector<FrameDirectoryRow> rows; // All required frames, not just problem operations.
    // Raw directory bounds stay unchanged; sparse exact AOSP callback links.
    std::map<std::size_t,AospFrameWindow> aosp_windows;
    // Per source, keyed by (callback TID, source call), including subthreshold reports.
    struct HarmonyRadarWindow {
        I reported_ns=0,end_ns=0,render_tid=-1,render_start_ns=-1,render_end_ns=-1;
    };
    std::vector<std::map<std::pair<I,I>,HarmonyRadarWindow>> harmony_windows;
    // Duration-mode RS callbacks, including normal baseline references, by directory row.
    struct RsCycle {
        I tid,start_ns,end_ns;
        Value metadata(I identity) const {
            return facts::Object{{"thread_id",tid},{"frame_identity",identity},{"start_ns",start_ns},{"end_ns",end_ns}};
        }
    };
    std::map<std::size_t,RsCycle> rs_cycles;
    // Sparse application-side input receipts, separated by source, frame family and TID.
    using InputTimes=std::map<std::pair<std::uint8_t,I>,std::vector<I>>;
    std::vector<InputTimes> input_times;
    // Sparse same-source framework witnesses, only for captures with private comms.
    struct ProcessLaunch {std::uint8_t platform;I subject;std::string name;};
    using ProcessLaunches=std::multimap<I,ProcessLaunch>;
    std::vector<ProcessLaunches> process_launches;
    // Source-local changes, not per-frame copies. Client identity and
    // foreground observations are independent. A surface cannot grant either.
    struct WindowClaim {I stamp;std::string package;bool confirmed;};
    struct FocusReceipt {I stamp,tid;std::string package;}; // Android channel or RS owner
    struct WindowOwners {
        std::map<I,std::vector<WindowClaim>> clients;
        std::vector<FocusReceipt> focus;
    };
    std::vector<WindowOwners> window_owners;
    // One entry per observed UI or RS interval. Report locations are source-local,
    // and a completed animation need not have a jank report.
    struct HarmonyAnimation {
        std::string scene,bundle,page,type;
        I uid=-1,pid=0,tid=0,start=0,end=0;
        bool rs=false;
        I report_tid=0,report_call=-1,reported_ms=0;
    };
    struct HarmonyAnimations {
        std::vector<HarmonyAnimation> intervals;
        I missing_ui_id=0,missing_interval=0;
    };
    std::vector<HarmonyAnimations> harmony_animations; // indexed by source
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
    std::vector<FrameThresholdSample> threshold_samples;
    std::optional<I> frame_duration_threshold_ns;
    std::shared_ptr<const FrameDirectory> frames; // Compact full inventory for operations.
    // Host-derived demand only; counts remain in the immutable FrameDirectory.
    std::vector<std::uint8_t> comparison_count_only_frames;
    std::vector<std::uint8_t> comparison_count_only_sources;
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
struct OhObjectBindings;
struct ScopeEvidence {
    ScopeDescriptor scope;
    // Retains query-column/name buffers until every native consumer finishes.
    // No borrowed pointer or shared_ptr is serialized into a durable receipt.
    std::shared_ptr<const void> lifetime;
    std::array<I,5> states_ns{}; // Running, Runnable, Sleep, D, IO.
    I unknown_ns=0;
    // Nine source-query columns; column 8 is marker closure for computation.
    // Raw scheduler coverage remains separately available in call_states.
    ColumnView<I> calls;
    ColumnView<I> call_states; // Six measured state/coverage columns per call.
    ColumnView<I> source_calls; // query index, original source-call identity.
    ColumnView<I> running; // query index, start, end.
    ColumnView<I> function_loads; // Six measured columns per name; never a verdict.
    ColumnView<I> decision_loads; // Eligible groups with equivalent exclusive Running in column 1.
    ColumnView<I> uncovered_work; // Unscaled exclusive Running per raw name.
    ColumnView<std::string> names;
    // Transient, exact-call object ownership; never projected or serialized.
    std::shared_ptr<const OhObjectBindings> oh_objects;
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
    I equivalent_exclusive_running_delta_ns=0,call_delta=0;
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
