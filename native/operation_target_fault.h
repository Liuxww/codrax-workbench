#pragma once
#include <cstdint>

namespace perfsage::operation_projection {
// Admission uses the saved detector state/count; no new duration threshold.
inline bool target_fault(int side,std::int64_t anomaly_count) noexcept {
    return side==0&&anomaly_count>0;
}
}
