#pragma once
#include "analysis_unit_contract.h"
#include <set>
namespace perfsage::unit {
// Narrow feature projection of the shared master marker/association rules.
Value trace_frame_jank_features(const SourceSet&,const Value& detection,const ControlView&,
    const std::set<std::pair<std::size_t,I>>* selected_threads=nullptr);
}
