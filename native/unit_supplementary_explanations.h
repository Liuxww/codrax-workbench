#pragma once
#include "analysis_unit_contract.h"
#include <functional>
#include "unit_finding_rows.h"
namespace perfsage::unit {
std::string lock_key(const std::string& kind,const std::string& name,
                     const std::string& location,const std::string& caller);
std::string lock_title(const std::string& kind,const std::string& key);
struct FrameWorkTag {
    std::string id,title;
    bool wait=false;
};
enum class FrameHint { none, traversal, trigger, callback, app, flush, dirty, layout, animation_count,
                       animation, rs_main, buffer, readback, copy_surface, fence, sync, render_frame, transaction };
FrameHint frame_hint(std::string_view raw,bool harmony,bool rs);
Value linked_frame_stages(const Value& finding);
FrameWorkTag frame_work_tag(std::string_view raw,bool harmony,bool render);
// Saved-result boundary: no Trace IO or fresh causal/measurement decisions.
Value project_saved_report_conclusions(const Value&, const ControlView&);
Value prepare_frame_marker_statistics(const Value&, const ControlView&);
Value prepare_frame_marker_profiles(const Value&, const ControlView&);
// Synchronous ownership transfer. Repeated IDs replace earlier rows, exactly
// as in the materialized population; a sink must not retain borrowed inputs.
using FrameExplanationSink=std::function<void(const std::string&,Value)>;
// Ordinary metrics and raw Fence/startup scopes share one admission contract.
bool frame_explanation_target(const Value &finding);
// Attach existing dependency results after all supplementary producers merge.
void project_blocking_evidence(Value &causes, Value &finding,
                               const ControlView &);
// Bind public lock aliases by source-call identity after impact admission.
// Original kernel verdicts stay intact; renderers consume this saved plan.
void project_lock_conclusions(Value &finding, const ControlView &);
// Scope-bounded facts only. Produces appended causes, never changes a primary.
Value merge_frame_explanations(const Value &existing, const Value &causes,
                               const Value &context, const ControlView &);
// A proven single-call CustomNode build may also be emitted by the OH CPU
// producer. Keep the specific explanation only when exact evidence agrees.
void coalesce_oh_build_explanations(Value&,const Value& finding,const ControlView&);
Value frame_supply_observations(const Value&,const Value& policy);
Value supplementary_frame_explanations(const Value &findings,
                                       const Value &policy,
                                       const ControlView &);
void supplementary_frame_explanations_to(const Value &findings,const Value &policy,
    const ControlView &,const FrameExplanationSink &);
void supplementary_frame_explanations_to(const FindingRowReader&,const Value &policy,
    const ControlView &,const FrameExplanationSink &,std::string_view workspace={});
} // namespace perfsage::unit
