#pragma once
#include "kernel_api.h"
struct PerfsageBinderEvent {
    int64_t time,tid,pid,incarnation,reply,flags,dest_tid,dest_pid;
    uint64_t transaction;
    int64_t receive,ordinal;
};
struct PerfsageLifecycleFunction {
    int64_t start,end,tid,pid,process_incarnation,complete;
    const char* name;
};
// ABI 1. Actor incarnation is host-decoded observed TID lifetime, never a name.
// Source-local output IDs identify observations, not globally unique tasks.
PERFSAGE_KERNEL int perfsage_public_lifecycle_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_create(const PerfsageBinderEvent*,size_t,
    const PerfsageLifecycleFunction*,size_t,const int64_t*,size_t,const int64_t*,size_t,void**);
PERFSAGE_KERNEL int perfsage_public_lifecycle_query(void*,int64_t,int64_t,int64_t,
    const int64_t*,size_t,size_t,void**);
PERFSAGE_KERNEL int perfsage_public_lifecycle_columns(void*,const int64_t**,size_t*);
// Additive context ABI 1: run index, previous run index (-1 absent), unique wake
// index (-1 absent/ambiguous), wake count, PID, process incarnation. No ready,
// dependency or completion claim. The original four output columns are unchanged.
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_context_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_context_columns(void*,const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_public_lifecycle_result_free(void*);
PERFSAGE_KERNEL void perfsage_public_lifecycle_free(void*);
