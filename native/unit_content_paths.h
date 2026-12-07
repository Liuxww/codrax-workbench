#pragma once
#include "analysis_unit_contract.h"
#include <map>
#include <set>

namespace perfsage::unit {
// Borrow source facts once. Neither a thread name nor a queue callback is a
// presentation witness. These associations select work for the common engine.
// NativeWindow is admitted by Fence only with an acquired queue/sequence and
// synchronous service chain. EGL observations require a real enclosing swap;
// a preceding onDrawFrame never supplies an inferred task or framework identity.
struct ContentProducer {
    I tid=0,pid=0,start_ns=0,end_ns=0;
    I application_tid=0,application_start_ns=0,application_end_ns=0;
    Value evidence=Value::object();
};
class ContentPathIndex {
public:
    // A positive application_pid collects application submission facts only;
    // RS/Fence indices and downstream batch association are not constructed.
    explicit ContentPathIndex(const facts::Store&,const ControlView&,I application_pid=-1,bool collect_drops=false);
    // Optional bounded receipt of failed association gates, never an absence
    // or presentation verdict. Missing evidence remains unresolved.
    std::vector<ContentProducer> reverse_fence(I start_ns,I end_ns,I lookback_ns,
        const std::string& application,const ControlView&,Value* diagnostics=nullptr,
        const std::set<I>& confirmed_application_pids={}) const;
    Value observe(I pid,I start_ns,I end_ns,const ControlView&,I presentation_end_ns=-1) const;
    // Ordinary application frames request host evidence only after observing
    // independent submissions. Bounded host indices and Binder facts are reused.
    Value observe_presented(I pid,I start_ns,I end_ns,const ControlView&) const;
    // Complete Shader cache work inside the RS render cycle that consumed an
    // application frame's exact transaction.
    Value rs_shader_cache_work(const facts::Array& transaction_associations,const ControlView&) const;
    // Exact selected PresentFence batch, independent of application Buffer
    // linkage. RS tasks require the same process and unique vsync cycle.
    Value fence_stages(I start_ns,I end_ns,I lookback_ns,bool harmony,const ControlView&) const;
    // Request scheduling witnesses only: exact application/render frame plus
    // complete IPC services or a continuous observed wakeup chain, not display.
    Value request_vsync_paths(I start_ns,I end_ns,const ControlView&) const;
    // Fence starts bracket observation; exact frame tasks bound investigation.
    // Proven request -> next RS cycle wins over first composition after draw.
    Value match_fence_window(const Value& application_frames,I start_ns,I end_ns,
        bool harmony,const ControlView&) const;
    // Independent observed work for a raw window, never a Fence association.
    // Reuses semantic start/prefix-end indexes, bounded before copying rows.
    void window_preview_seeds(I application_tid,const Value& frame_decision,
        I start_ns,I end_ns,std::size_t per_thread_limit,WindowPreviewSeeds&,
        const ControlView&) const;
    // Read-only BufferQueue generations (flush/acquire) inside [start,end).
    // Borrows the already parsed rows: no second parser, no presentation claim.
    Value queue_generations(I start_ns,I end_ns,std::size_t limit,const ControlView&) const;
    // Exact flush observation set for one queue+sequence in [start,end). The
    // exact count is source-wide, so a window cannot make a submit candidate
    // look unique; at most `limit` earliest rows are returned. Never display.
    Value flush_candidates(I queue,I sequence,I start_ns,I end_ns,std::size_t limit,
        const ControlView&) const;
    bool application_buffer_dropped(I tid,I start_ns,I end_ns,const ControlView&) const;
    // Read-only commit layer facts from the already collected CommitLayers
    // markers. Parsed names/size are candidates, never stable layer identity and
    // never proof that a layer did not change; no presentation claim.
    Value commit_facts(I start_ns,I end_ns,std::size_t limit,const ControlView&) const;
    // Adjacent wait pairs of one display stream inside the window: a multi-period
    // window is many pairs, never one bracket-wide interval.
    Value fence_wait_pairs(I start_ns,I end_ns,std::size_t limit,const ControlView&) const;
private:
    struct Data;
    ContentPathIndex(const facts::Store&,const ControlView&,I application_pid,
        I lower_ns,I upper_ns,const ContentPathIndex* shared_services,bool collect_drops=false);
    // Backward chain for one observed PresentFence wait. The Fence-window entry
    // and in-window submission association share it, so both apply the same
    // Binder/queue/sequence/cycle/batch gates.
    std::vector<ContentProducer> link_wait(const facts::Function& wait,I lower_ns,I end_ns,
        const std::string& application,const std::set<I>& confirmed_application_pids,
        std::map<std::string,I>& rejected,const ControlView&,std::string* failure) const;
    std::shared_ptr<const Data> data_;
};
// Collect only native saved call references in the containing source; no name/time lookup.
Value collect_content_preview_seeds(const facts::Store&,const Value& native_paths,
    const std::string& source_id,I start_ns,I end_ns,std::size_t per_thread_limit,
    WindowPreviewSeeds&,const ControlView&,I display_lower_ns=-1);
// Rebase source-owned raw call identities after a selected-window Store is
// materialized. Match the recorded source line and original bounds exactly.
void rebind_content_references(Value&,const facts::Store&,const std::string& source_id,const ControlView&);
// Shared hard lower bound for proven preview prefix seeds; analysis range is unchanged.
I bounded_window_preview_limit(I refresh_period_ns) noexcept;
I bounded_window_preview_lower(const facts::Store&,I start_ns,I refresh_period_ns) noexcept;
// Aggregate native submission witnesses in [start,end), not displayed frames
// or jank counts. A Fence batch association alone cannot establish no drops.
Value summarize_content_submissions(const Value& paths,I start_ns,I end_ns,const ControlView&);
// A shared classification identity, separate from the original anomaly/root.
inline constexpr const char* content_presented_id="target_content_presented";
// These are native evidence witnesses, not flags accepted from a report or
// client request. Missing target/producer/presentation adapters keep them false.
struct TargetSupplyEvidence {
    bool target_resolved=false,update_required=false,producer_coverage_complete=false;
    I observed_start_ns=-1,observed_end_ns=-1,deadline_ns=-1;
    I target_submissions_before_deadline=-1; // -1 unknown, not observed zero.
};
bool application_supply_missing(const TargetSupplyEvidence&) noexcept;
}
