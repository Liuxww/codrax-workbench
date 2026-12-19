#pragma once
#include <cmath>
#include <cstdint>
#include <limits>

namespace perfsage {
// Restore a decimal microsecond boundary lost to binary multiplication (e.g. 1.001 ms).
inline std::int64_t milliseconds_ns(double ms) noexcept {
    return static_cast<std::int64_t>(std::nextafter(ms*1000, std::numeric_limits<double>::infinity()))*1000;
}

// Keep ns wire units and negative sentinels. Truncate endpoints before subtraction.
template<class T> constexpr T microsecond_ns(T ns) noexcept {
    return ns < 0 ? ns : ns / 1000 * 1000;
}
}
