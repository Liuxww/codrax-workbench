#pragma once
#include "unit_operations.h"

namespace perfsage::unit::operation_analysis {
// Scheduling metadata derived only from already aligned compact annotations.
// The consumer adds context padding and intersects with each source's bounds.
// Missing operation bounds may use explicitly authorized original-source fallback.
// Missing Trace bounds never imply permission to scan or guess a whole Trace.
V aligned_trace_context(const V& target,const V* baseline=nullptr);
}
