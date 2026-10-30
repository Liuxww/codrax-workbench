#pragma once
#include "fact_store.h"

namespace perfsage::unit {
// Same filename/first-event contract as trace_clock.source_clock_alignment.
// Only small clock metadata is consumed; Trace timestamps are never rewritten.
facts::Value source_clock_alignment(const facts::Value& descriptor,const facts::Store& store);
}
