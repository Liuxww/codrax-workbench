#pragma once
#include "analysis_unit_contract.h"
#include <set>
namespace perfsage::unit {
inline const char* aosp_frame_window_basis(AospFrameWindowBasis basis) {
    switch(basis) {
    case AospFrameWindowBasis::jank_counter:return "severity_fixed_periods_ending_at_do_frame_end";
    case AospFrameWindowBasis::jank_and_actual_frame:return "jank_counter_or_actual_start_to_frame_end";
    case AospFrameWindowBasis::on_vsync:return "on_vsync_to_do_frame_end";
    default:return "previous_do_frame_end_to_do_frame_end";
    }
}
// Narrow feature projection of the shared master marker/association rules.
Value trace_frame_jank_features(const SourceSet&,const Value& detection,const ControlView&,
    const std::set<std::pair<std::size_t,I>>* selected_threads=nullptr);
}
