#pragma once

#include "fact_store.h"
#include "interval_sets.h"

namespace perfsage::unit {

class FrameMechanismIndex {
public:
    FrameMechanismIndex(const facts::Store&, const std::uint32_t* cancelled);
    facts::Value tags(const facts::Store&, const facts::Value& finding) const;

private:
    using Spans = std::vector<Span>;
    std::map<std::int64_t, Spans> jit_by_process_, shader_, gc_, gc_wait_, accessibility_calls_;
    std::map<std::int64_t, std::vector<std::int64_t>> accessibility_points_;
    std::set<std::int64_t> accessibility_processes_;
    std::vector<std::int64_t> reply_ends_;
};

}
