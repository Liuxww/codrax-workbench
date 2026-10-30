#pragma once
#include "kernel_api.h"
struct PerfsageScenarioScope {
    uint64_t abi_version;
    int64_t start,end,minimum;
    const int64_t* records;size_t record_count; // ABI 2: family,valid,coverage, five times,reply identity,raw IPC flags (-1 unknown)
    const int64_t* links;size_t link_count; // record,start,end
    const int64_t* states;size_t state_count; // record,state,start,end
    const double* priorities; // six per record: waiting known,value,blocker known,value,same semantics,direction
};
PERFSAGE_KERNEL int perfsage_analyze_scenarios(const PerfsageScenarioScope*,void**);
PERFSAGE_KERNEL int perfsage_scenarios_abi();
PERFSAGE_KERNEL int perfsage_scenario_columns(const void*,const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_scenario_free(void*);
