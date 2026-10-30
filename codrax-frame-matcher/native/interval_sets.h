#pragma once
#include <algorithm>
#include <cstdint>
#include <utility>
#include <vector>

namespace perfsage {
using Span=std::pair<std::int64_t,std::int64_t>;
inline std::vector<Span> interval_union(std::vector<Span> spans) {
    std::sort(spans.begin(),spans.end());
    std::vector<Span> out;out.reserve(spans.size());
    for (const auto& span:spans) {
        if (span.second<=span.first) continue;
        if (!out.empty() && span.first<=out.back().second)
            out.back().second=std::max(out.back().second,span.second);
        else out.push_back(span);
    }
    return out;
}
}
