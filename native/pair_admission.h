#pragma once
#include "kernel_api.h"
// Rows (18): two wall durations, two coverage extents, two unknown durations,
// excluded/ambiguous flags, target states[5], baseline states[5].
// Plans (13): status,count,order[5],selected[5],threshold_ns.
PERFSAGE_KERNEL int perfsage_plan_pairs(const int64_t*,size_t,double,double,int64_t*);
