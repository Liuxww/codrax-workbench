#pragma once

#include "fact_store.h"
#include "interval_sets.h"

namespace perfsage::unit {

struct ScopePlan;
struct ScopeDescriptor;
struct SourceSet;
struct ControlView;
bool frame_context_tags_enabled(const facts::Value& config);
facts::Value background_frame_evidence(const ScopePlan&,const SourceSet&,const ControlView&);
bool context_tag_frame(const ScopeDescriptor&);
bool android_frame_platform(std::string_view platform);
std::string mechanism_frame_platform(const ScopeDescriptor&,const facts::Value& descriptor);
bool explicitly_dropped_frame(const facts::Store&,const ScopeDescriptor&,const facts::Value& finding);

class FrameMechanismIndex {
public:
    FrameMechanismIndex(const facts::Store&, const std::uint32_t* cancelled,bool android_runtime,bool context_tags);
    facts::Value tags(const facts::Store&, const ScopeDescriptor&, const facts::Value& finding,
        bool android_runtime,bool context_tags) const;

private:
    using Spans = std::vector<Span>;
    std::map<std::int64_t, Spans> jit_by_process_, shader_, gc_, gc_wait_, accessibility_calls_;
    std::map<std::int64_t, std::vector<std::int64_t>> accessibility_points_;
    std::map<std::int64_t, Spans> test_calls_;
    std::map<std::int64_t, std::vector<std::int64_t>> test_points_;
    std::map<std::int64_t, std::vector<Span>> first_draw_points_; // (timestamp, VSync ID or -1)
    std::set<std::int64_t> test_threads_;
    std::set<std::int64_t> accessibility_processes_;
    std::vector<std::int64_t> reply_ends_;
};

}
