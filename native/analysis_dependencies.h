#pragma once

#include "analysis_evidence.h"
#include "frame_engine.h"
#include "trace_engine.h"

#include <array>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace perfsage::analysis {

// Facts for one exact, disjoint interval requested by SleepExecution. The
// native result owner and query index are borrowed only while the analyzer
// callback runs; callers must not retain either pointer.
struct DependencyScopeFact {
    std::int64_t start_ns=0,end_ns=0;
    const void* query_result=nullptr;
    std::size_t query_index=0;
    std::int64_t profile=5; // SleepExecution ABI 2: states 0..4, or all=5
};

struct DependencyNodeFacts {
    std::int64_t plan_node=-1,thread_id=0,start_ns=0,end_ns=0;
    std::int64_t status=0,child_plan_node=-1,dominant_state=-1;
    std::int64_t skipped_short_sleep_count=0;
    // False means no root-cause projection is allowed; preserve the result as unknown.
    bool evidence_available=false;
    std::int64_t unknown_ns=0;
    std::array<std::int64_t,5> states_ns{};
    // Sleep is already attributed to the parent dependency edge. Child frame
    // analysis consumes this copy, which deliberately has Sleep zeroed.
    std::array<std::int64_t,5> frame_states_ns{};
    std::vector<DependencyScopeFact> scopes;
    facts::Value sleep_evidence=facts::Value::object();
};

// The adapter builds only the evidence packet for an existing native frame
// kernel. It must use the selected query scopes and frame_states_ns; it must
// not infer a missing state/function as zero evidence. The returned frame's
// pointer members remain valid through lifetime. `project` translates the
// already-computed PerfsageFrameOutput to the same native conclusion value used
// by AnalysisSession; it does not run a second decision policy.
struct PreparedDependencyFrame {
    PerfsageFrameNode node{};
    PerfsageFrameOutput output{};
    DependencyNodeFacts facts; // Root projection context; child facts come from SleepExecution.
    std::shared_ptr<void> lifetime;
    // Bind borrowed child evidence only after all packets have stable owners;
    // this prepares columns for the common priority kernel, never a verdict.
    std::function<void(const DependencyNodeFacts&,const PerfsageFrameAux*)> bind_blocker;
    std::function<facts::Value(const DependencyNodeFacts&,const PerfsageFrameOutput&)> project;
};

struct DependencyBudget {
    std::int64_t max_depth=8;
    std::int64_t max_nodes=256;
    std::int64_t minimum_sleep_ns=100000;
    std::int64_t graph_depth=8;
    std::int64_t graph_nodes=256;
    // Optional caller-owned budget for a multi-scope native session. Updated
    // only after the complete analysis succeeds; the caller serializes access.
    std::int64_t* remaining_nodes=nullptr;
};

// Inside the analyzer these columns stay typed. They are flattened to the
// frozen JSON receipt only at the unit adapter boundary.
struct DependencyWaitGraphState {
    std::int64_t thread_id=0,start_ns=0,end_ns=0;
    std::vector<std::int64_t> nodes;       // width 9
    std::vector<std::int64_t> edges;       // width 6; source index included
    std::vector<std::int64_t> frontier;    // width 4
    std::vector<std::int64_t> ranking;     // width 8
    std::vector<std::int64_t> contribution_spans; // width 3
    std::int64_t truncated=0;
};

struct DependencyRequest {
    std::int64_t conclusion_minimum_ns=-1; // native objective floor; -1 preserves frame policy
    std::int64_t thread_id=0,start_ns=0,end_ns=0;
    const std::int64_t* scopes=nullptr;std::size_t scope_count=0; // start,end pairs
    const std::int64_t* ancestry=nullptr;std::size_t ancestry_count=0;
    std::uint32_t* cancelled=nullptr;
    bool joint_frame_scope=false;
    bool d_wait_root=false;
    std::int64_t wait_admission_minimum_ns=-1; // Final scope floor; independent of candidate measurement.
};

enum class DependencyStatus { ready, unresolved, cancelled };
struct DependencyResult {
    DependencyStatus status=DependencyStatus::unresolved;
    std::int64_t remaining_nodes=0;
    facts::Value investigation=facts::Value::object();
    facts::Value primary_conclusion;
    std::string detail;
    std::vector<DependencyWaitGraphState> wait_graph_states;
    std::vector<facts::Value> quality_gaps;
    std::int64_t investigated_nodes=0;
};

using DependencyFrameBuilder=std::function<PreparedDependencyFrame(const DependencyNodeFacts&)>;

// Performs source registration, wait graph and Sleep source construction,
// bounded recursive fact queries, frame-kernel chain evaluation, and nested
// sub-conclusion linkage in one synchronous C++ call. No Trace facts or query
// results are copied through Python. Root evidence is prepared by the caller;
// every blocker frame uses the same frame builder/projector as the root path.
// Immutable source indexes are registered once per Trace generation. The Store
// must outlive this source and all synchronous analyses using it.
using DependencyThreadLookup=std::function<void*(std::int64_t)>;
class DependencySource {
public:
    // Optional native index lookup borrows handles from the same Store owner;
    // it cannot cross the public ABI or invoke Python. Owners outlive this source.
    // Scheduler handles are an optional pair from that same immutable generation,
    // in Store::state_threads order. They remain borrowed until source destruction.
    explicit DependencySource(const facts::Store&,DependencyThreadLookup={},
        const void* state_source=nullptr,const void* running_source=nullptr);
    ~DependencySource();
    DependencySource(const DependencySource&)=delete;
    DependencySource& operator=(const DependencySource&)=delete;
private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
    friend DependencyResult analyze_dependencies(DependencySource&,const DependencyRequest&,
        const DependencyBudget&,PreparedDependencyFrame,const DependencyFrameBuilder&);
    friend DependencyResult analyze_dependencies_with_resume(DependencySource&,const DependencyRequest&,
        const DependencyBudget&,PreparedDependencyFrame,const DependencyFrameBuilder&,
        const std::vector<DependencyWaitGraphState>*,std::int64_t);
    friend DependencyResult continue_dependencies(DependencySource&,const DependencyRequest&,
        const DependencyBudget&,PreparedDependencyFrame,const DependencyFrameBuilder&,
        const std::vector<DependencyWaitGraphState>&,std::int64_t);
};
DependencyResult analyze_dependencies(DependencySource&,const DependencyRequest&,
    const DependencyBudget&,PreparedDependencyFrame root,const DependencyFrameBuilder&);
DependencyResult analyze_dependencies_with_resume(DependencySource&,const DependencyRequest&,
    const DependencyBudget&,PreparedDependencyFrame root,const DependencyFrameBuilder&,
    const std::vector<DependencyWaitGraphState>*,std::int64_t additional_graph_nodes);

// The replay allowance includes the previously visited plan nodes. The graph
// allowance applies only to new nodes returned from saved frontiers.
DependencyResult continue_dependencies(DependencySource&,const DependencyRequest&,
    const DependencyBudget&,PreparedDependencyFrame root,const DependencyFrameBuilder&,
    const std::vector<DependencyWaitGraphState>&,std::int64_t additional_graph_nodes);

DependencyResult analyze_dependencies(const facts::Store&,const DependencyRequest&,
    const DependencyBudget&,PreparedDependencyFrame root,const DependencyFrameBuilder&);

enum class FramePlatform { android, harmony, unknown };
struct FrameResponsibilityInterval {std::int64_t owner_tid=0,start_ns=0,end_ns=0;};
struct FrameResponsibilityPlan {
    std::string status="unavailable";
    std::string accounting="responsibility_path";
    std::int64_t main_tid=0,render_tid=0,start_ns=0,end_ns=0;
    std::int64_t main_owned_ns=0,render_owned_ns=0;
    std::vector<FrameResponsibilityInterval> intervals;
    facts::Value project() const;
};

struct RenderThreadAssociation {
    std::string status="unavailable";
    std::int64_t thread_id=0;
    std::int64_t start_ns=0,end_ns=0;
    // Complete task endpoints for supplementary evidence; the responsibility
    // partition above still uses only start_ns/end_ns inside the caller window.
    std::int64_t task_start_ns=0,task_end_ns=0;
    // Counted Android frames keep the exact serial draws, excluding idle gaps.
    std::vector<FrameResponsibilityInterval> draws{};
};
FrameResponsibilityPlan plan_marker_handoff(const facts::Store&,std::int64_t main_tid,
    std::int64_t start,std::int64_t end,std::int64_t identity,const RenderThreadAssociation&);

// The Harmony radar has already resolved a unique same-process VSync cycle.
FrameResponsibilityPlan plan_rs_handoff(const facts::Store&,std::int64_t main_tid,
    std::int64_t callback_start,std::int64_t callback_end,const RenderThreadAssociation&);
// Reuse the existing application identity grammar; resync diagnostics are not frames.
std::int64_t application_frame_identity(const std::string&);
// Ordinary windows require one callback. Marker windows can own serial draws on one thread.
RenderThreadAssociation find_render_thread(const facts::Store&,std::int64_t main_tid,
    std::int64_t frame_identity,std::int64_t start_ns,std::int64_t end_ns,bool marker_window=false);

// Borrowed overlap candidates. Producers preserve original (tid,row) order and
// duplicate rows; the shared resolver still owns all process/identity decisions.
struct FrameFunctionRef {std::int64_t thread_id=0;const facts::Function* function=nullptr;};
// Candidates are ordered and keyed by physical process and exact frame ID.
RenderThreadAssociation marker_draws(const facts::Store&,std::int64_t main_tid,
    std::int64_t callback_start,const std::vector<FrameFunctionRef>&);
std::int64_t render_frame_identity(const std::string&);
RenderThreadAssociation find_render_thread(const facts::Store&,std::int64_t main_tid,
    std::int64_t frame_identity,std::int64_t start_ns,std::int64_t end_ns,
    const std::vector<FrameFunctionRef>&);
FrameResponsibilityPlan plan_post_and_wait(const facts::Store&,std::int64_t main_tid,
    std::int64_t render_tid,std::int64_t start_ns,std::int64_t end_ns,
    std::int64_t frame_identity,FramePlatform,
    const std::vector<const facts::Function*>& main_candidates,
    const std::vector<const facts::Function*>& render_candidates);

// Match exactly one complete same-process AOSP frame on each thread, then use
// the existing native postAndWait partition kernel. Returned half-open slices
// are disjoint and sum to the frame window; only the intersection of a complete
// postAndWait and the exact renderer callback belongs to the renderer. The rest
// remains main-thread work, including Sleep dependency investigation.
// No caller adds thread durations.
FrameResponsibilityPlan plan_post_and_wait(const facts::Store&,std::int64_t main_tid,
    std::int64_t render_tid,std::int64_t start_ns,std::int64_t end_ns,
    std::int64_t frame_identity,FramePlatform);

}
