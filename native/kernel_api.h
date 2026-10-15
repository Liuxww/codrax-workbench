#pragma once
#include <cstddef>
#include <cstdint>
#ifdef _WIN32
#define PERFSAGE_KERNEL extern "C" __declspec(dllexport)
#else
#define PERFSAGE_KERNEL extern "C" __attribute__((visibility("default")))
#endif
// Calls borrow contiguous int64/float64 or byte buffers synchronously. Kernels never
// retain Python pointers. Decision modules use explicit policy inputs; they do
// not query Trace or own business scheduling. 0=success, 2=invalid, 4=memory.
// Index constructors own numeric copies only; their matching free functions
// release handles. Immutable handles may be queried by concurrent readers.
// Operation correspondence: 12-column candidate facts, five-column decisions.
// Scope/labels stay upstream; required native policy, no silent Python fallback.
PERFSAGE_KERNEL int perfsage_operation_candidates(const double*,size_t,double*);
PERFSAGE_KERNEL int perfsage_operation_marker_weights(const double*,const int64_t*,size_t,double*);
PERFSAGE_KERNEL int perfsage_select_sparse_blocker_work(const int64_t*,size_t,
    int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t*);
PERFSAGE_KERNEL int perfsage_select_phase_work(const int64_t*,size_t,int64_t,int64_t,int64_t*);
// Complete exact-frame postAndWait responsibility partition. Rows are
// start,end,complete,exact-main-frame; output owner,start,end. Status 3 means
// insufficient output capacity; no borrowed pointers survive the call.
PERFSAGE_KERNEL int perfsage_frame_handoff(const int64_t*,const char* const*,
    const size_t*,size_t,int64_t,int64_t,int64_t*,size_t,size_t*);
