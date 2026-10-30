#pragma once
#include "kernel_api.h"
// Rows (20): target/base start,end, two coverage extents (-1 uses duration), two unknown durations,
// excluded/ambiguous flags, target states[5], baseline states[5].
// Plans (21): status,count,order[5],selected[5],threshold_ns,duration delta,
// state deltas[5],target/base durations. All outputs published after validation.
PERFSAGE_KERNEL int perfsage_pair_admission_abi();
PERFSAGE_KERNEL int perfsage_plan_pairs(const int64_t*,size_t,double,double,int64_t*);
// Raw measured rows: target calls/Running/wall/exclusive Running, baseline
// same four axes. Ranges are independent function groups (start,count).
// Output differences and stable descending max(Running,wall) row order.
PERFSAGE_KERNEL int perfsage_pair_measurement_deltas(const int64_t*,size_t,
    const int64_t*,size_t,int64_t*,int64_t*);
// Rows: slot,operation(sum=0,max=1),three values,lexical rank,order kind
// (plain=0,priority=1,competitor=2). Publish three totals and grouped order.
PERFSAGE_KERNEL int perfsage_merge_fact_numbers(const int64_t*,size_t,size_t,int64_t*,int64_t*);
