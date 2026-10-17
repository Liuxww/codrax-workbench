#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// A bounded diagnostic projection of already acquired facts, never a cause.
Value source_probe(const SourceSet&,const Value& range_input,const ControlView&);
// Implemented beside the common source/range locator in unit_scopes.cpp.
Value locate_probe_metrics(const SourceSet& catalogue,const Value& metrics,const ControlView&);
}
