#pragma once
#include "analysis_unit_contract.h"
#include <memory>

namespace perfsage::unit {
struct FramePipelineWork {
    I duration_ns=0;
    unsigned stages=1; // main=1, renderer=2, composition=4, RS main=8, RS render=16, request=32
    std::vector<ThreadRange> ranges;
};
// Borrow immutable facts for one source. Only compact rendering indexes are
// owned here; repeated windows never rescan the whole Trace or copy functions.
class WindowSubmissionIndex {
public:
    explicit WindowSubmissionIndex(const facts::Store&,const ControlView&);
    Value project(const Value& application_frames,I start_ns,I end_ns,const ControlView&) const;
    // Whole completed tasks, independent of a Fence wakeup edge. Concurrent
    // stage wall ranges are unioned, never added twice.
    FramePipelineWork pipeline_work(const Value& frame,const Value& content_paths,const ControlView&) const;
    // At most four completed neighbouring frames on either side, same main
    // thread and within one second. No facts or queries cross this boundary.
    std::vector<Value> neighbours(const Value& frame,const ControlView&) const;
    // Inspect the bounded preceding main-thread interval before long-frame
    // selection. All observed work joins one frame scope; gaps remain unknown.
    Value pre_frame_scope(const Value& frame,const ControlView&) const;
private:
    struct Data;
    std::shared_ptr<const Data> data_;
};
}
