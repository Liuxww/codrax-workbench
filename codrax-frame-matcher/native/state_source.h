#pragma once
#include "kernel_api.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <memory>
#include <vector>

namespace perfsage {
struct StateAxis {
    std::vector<std::int64_t> starts,ends,prefix{0};
    std::int64_t before(std::int64_t t) const {
        const auto it=std::upper_bound(starts.begin(),starts.end(),t);
        if (it==starts.begin()) return 0;
        const auto i=static_cast<std::size_t>(it-starts.begin()-1);
        return prefix[i]+(std::min(t,ends[i])-starts[i]);
    }
    std::int64_t measure(std::int64_t a,std::int64_t b) const {return before(b)-before(a);}
};
using StateAxes=std::array<StateAxis,5>;
struct StateSource {
    std::vector<std::int64_t> tids;
    std::vector<std::shared_ptr<const StateAxes>> axes;
    bool narrow=true;
};
using StateSourceHandle=std::shared_ptr<const StateSource>;
}
PERFSAGE_KERNEL int perfsage_state_source_abi();
PERFSAGE_KERNEL int perfsage_state_source_update(const void*,const std::int64_t*,const std::int64_t* const*,
    const std::size_t*,const std::int64_t*,std::size_t,void**);
PERFSAGE_KERNEL void perfsage_state_source_free(void*);
