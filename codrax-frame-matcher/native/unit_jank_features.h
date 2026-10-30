#pragma once
#include "analysis_unit_contract.h"
namespace perfsage::unit {
// Narrow feature projection of the shared master marker/association rules.
Value trace_target_jank_features(const SourceSet&,const Value& detection,const ControlView&);
}
