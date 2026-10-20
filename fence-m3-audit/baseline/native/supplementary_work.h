#pragma once
#include "kernel_api.h"
struct PerfsageSupplementaryScope {
    uint64_t abi_version;
    int64_t start,end,minimum;
    const int64_t* functions;size_t function_count; // source index,start,end,rule mask,eligible,IPC eligible
    const int64_t* states;size_t state_count; // packet position,state,start,end
    const int64_t* rules;size_t rule_count; // scheduler state bitmask
    const int64_t* endpoints;size_t endpoint_count; // pair start,end
};
PERFSAGE_KERNEL int perfsage_supplementary_work_abi();
PERFSAGE_KERNEL int perfsage_analyze_supplementary_work(const PerfsageSupplementaryScope*,void**);
PERFSAGE_KERNEL int perfsage_supplementary_columns(const void*,const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_supplementary_free(void*);
