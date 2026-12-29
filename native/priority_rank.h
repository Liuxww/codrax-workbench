#pragma once
#include <cstdint>

namespace perfsage::analysis {
// Compare positions in the two recorded scheduler scales. Linux 99/100
// corresponds to the Harmony host's 41/40 boundary. Smaller ranks win.
inline std::int64_t priority_rank(std::int64_t direction,double priority) {
    if(direction==1&&priority>=0&&priority<=139)return static_cast<std::int64_t>(priority);
    if(direction==2&&priority>=1&&priority<=139)return 140-static_cast<std::int64_t>(priority);
    return -1;
}
}
