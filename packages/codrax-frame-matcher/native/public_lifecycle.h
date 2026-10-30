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
// kind=0: name is the exact raw S/F print payload, cookie is unused.
// kind=1: materialized official DB span, name/cookie are observed stored values.
// Text storage is borrowed for the source lifetime, like function names.
struct PerfsageAsyncObservation {
    int64_t start,end,tid,pid,incarnation,kind;
    const char* name;
    const char* cookie;
};
// ABI 1. Actor incarnation is host-decoded observed TID lifetime, never a name.
// Source-local output IDs identify observations, not globally unique tasks.
PERFSAGE_KERNEL int perfsage_public_lifecycle_abi();
// Additive ABI: one transport-candidate byte (0/1) per input name, not a valid
// task/identity verdict. Validate all pointers before writing; count=0 is a no-op.
PERFSAGE_KERNEL int perfsage_public_lifecycle_function_mask(const char* const*,size_t,std::uint8_t*);
PERFSAGE_KERNEL int perfsage_public_lifecycle_create(const PerfsageBinderEvent*,size_t,
    const PerfsageLifecycleFunction*,size_t,const int64_t*,size_t,const int64_t*,size_t,void**);
PERFSAGE_KERNEL int perfsage_public_lifecycle_async_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_create_observed(const PerfsageBinderEvent*,size_t,
    const PerfsageLifecycleFunction*,size_t,const int64_t*,size_t,const int64_t*,size_t,
    const PerfsageAsyncObservation*,size_t,int64_t,void**);
// Rows: source ordinal, kind, phase(1=S,2=F,0=span), PID, incarnation,
// cookie parse status(1=exact signed int64,0=invalid), value, start, end.
PERFSAGE_KERNEL int perfsage_public_lifecycle_async_columns(void*,const int64_t**,size_t*);
// field=0 exact observed name, field=1 raw cookie text; borrowed until result_free.
PERFSAGE_KERNEL const char* perfsage_public_lifecycle_async_text(void*,size_t,int);
PERFSAGE_KERNEL int perfsage_public_lifecycle_async_retention(void*);
// Lock ABI 1: actor rows tid,pid,incarnation,start,end; wake rows waiter,
// waker,wait_start,wake_time,source ordinal; states retain the existing width 5.
// A sampled owner alone never authorizes an attributed wait edge.
PERFSAGE_KERNEL int perfsage_public_lifecycle_locks_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_add_locks(void*,const PerfsageLifecycleFunction*,size_t,
    const int64_t*,size_t,const int64_t*,size_t,const int64_t*,size_t);
// Separately admitted Bionic PI owner marker. Reuses the same wait/wake/lifetime
// proof and output contract; generic pthread/futex waits supply no owner.
PERFSAGE_KERNEL int perfsage_public_lifecycle_pthread_locks_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_add_pthread_locks(void*,const PerfsageLifecycleFunction*,size_t,
    const int64_t*,size_t,const int64_t*,size_t,const int64_t*,size_t);
// id,waiter,owner,start,end,source function,wake ordinal,owner incarnation.
PERFSAGE_KERNEL int perfsage_public_lifecycle_lock_columns(void*,const int64_t**,size_t*);
PERFSAGE_KERNEL int perfsage_public_lifecycle_query(void*,int64_t,int64_t,int64_t,
    const int64_t*,size_t,size_t,void**);
PERFSAGE_KERNEL int perfsage_public_lifecycle_columns(void*,const int64_t**,size_t*);
// Additive context ABI 1: run index, previous run index (-1 absent), unique wake
// index (-1 absent/ambiguous), wake count, PID, process incarnation. No ready,
// dependency or completion claim. The original four output columns are unchanged.
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_context_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_context_columns(void*,const int64_t**,size_t*);
// Block-site observation ABI 1: task observation ID, source function index,
// reviewed tag code, PID, process incarnation. No wait interval/owner/ready claim.
PERFSAGE_KERNEL int perfsage_public_lifecycle_block_sites_abi();
// Additive lock-context ABI 1, explicit version-gated enable during construction
// before any concurrent query. Returns:
// run, block, wake, tag, previous_end, resume_start, observed_gap,
// before_wake_path, after_wake_path, previous_run. These are observed execution
// intervals, NOT lock ownership, pure blocking, readiness or queue delay.
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_lock_context_abi();
PERFSAGE_KERNEL int perfsage_public_lifecycle_enable_task_lock_context(void*);
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_lock_context_columns(void*,const int64_t**,size_t*);
PERFSAGE_KERNEL int perfsage_public_lifecycle_block_site_columns(void*,const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_public_lifecycle_result_free(void*);
PERFSAGE_KERNEL void perfsage_public_lifecycle_free(void*);
