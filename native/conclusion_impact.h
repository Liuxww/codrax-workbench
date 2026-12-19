#pragma once
#include <cstdint>
#include <stdexcept>

namespace perfsage {
// Microsecond ceiling of 5% of the half-open analysis scope. No millisecond floor.
inline std::int64_t conclusion_impact_threshold(std::int64_t start, std::int64_t end) {
    constexpr std::int64_t maximum = 9007199254740991LL;
    if (start < 0 || end <= start || end > maximum)
        throw std::invalid_argument("invalid conclusion impact scope");
    const auto duration = end - start;
    return (duration / 20000 + (duration % 20000 != 0)) * 1000;
}
}
