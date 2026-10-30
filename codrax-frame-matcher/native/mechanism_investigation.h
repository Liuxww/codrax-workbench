#pragma once
#include "kernel_api.h"
// One prepared frame's mechanism facts. Strings and source references remain
// application-side; all interval attribution, precedence and grouping are native.
struct PerfsageMechanismScope {
    uint64_t abi_version;
    int64_t start,end,network_start,network_end,network_minimum;
    const int64_t* gc_functions;size_t gc_count; // group,kind,name,start,end,running
    const int64_t* gc_states;size_t gc_state_count; // function,state,start,end
    const int64_t* gc_segments;size_t gc_segment_count; // name,start,end
    const int64_t* gc_workers;size_t gc_worker_count; // group,contribution
    const int64_t* running;size_t running_count; // start,end
    const int64_t* requests;size_t request_count; // valid,relation,waiter match,thread match,start,end
    const int64_t* phases;size_t phase_count; // request,mechanism,start,end
    const int64_t* links;size_t link_count; // request,start,end
    const int64_t* network_functions;size_t network_function_count; // kind,async,nonstack,incomplete,threadmatch,complete,start,end,measured
    const int64_t* network_states;size_t network_state_count; // function,start,end
};
PERFSAGE_KERNEL int perfsage_analyze_frame_mechanisms(const PerfsageMechanismScope*,void**);
PERFSAGE_KERNEL int perfsage_mechanism_result_view(const void*,int64_t,const int64_t**,size_t*);
PERFSAGE_KERNEL int perfsage_mechanism_result_columns(const void*,const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_mechanism_result_free(void*);
