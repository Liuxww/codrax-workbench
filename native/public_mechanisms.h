#pragma once
#include "kernel_api.h"

struct PublicFunction {
    std::int64_t start,end,tid,complete;
    const char* name;
    const std::int64_t* states;std::size_t state_count; // state,start,end
};
PERFSAGE_KERNEL int perfsage_public_mechanisms_needs_states(const char*);
PERFSAGE_KERNEL const char* perfsage_public_mechanisms_baseline();
PERFSAGE_KERNEL int perfsage_public_mechanisms(const PublicFunction*,std::size_t,
    std::int64_t,std::int64_t,std::int64_t,std::int64_t,std::int64_t,std::int64_t,std::int64_t,
    std::int64_t*,std::size_t,std::size_t*);
