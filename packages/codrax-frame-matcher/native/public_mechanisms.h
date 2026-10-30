#pragma once
#include "kernel_api.h"

struct PublicFunction {
    std::int64_t start,end,tid,complete;
    const char* name;
    const std::int64_t* states;std::size_t state_count; // state,start,end
};
PERFSAGE_KERNEL int perfsage_public_mechanisms_needs_states(const char*);
// 1: broad pipeline/executor stage measurement, 0: concrete work witness.
// Stage occupancy alone is never a root-cause verdict.
PERFSAGE_KERNEL int perfsage_public_mechanism_role(const char*);
PERFSAGE_KERNEL int perfsage_conclusion_impact_threshold(std::int64_t,std::int64_t,std::int64_t*);
PERFSAGE_KERNEL const char* perfsage_public_mechanisms_baseline();
PERFSAGE_KERNEL int perfsage_public_mechanisms(const PublicFunction*,std::size_t,
    std::int64_t,std::int64_t,std::int64_t,std::int64_t,std::int64_t,std::int64_t,std::int64_t,
    std::int64_t*,std::size_t,std::size_t*);
