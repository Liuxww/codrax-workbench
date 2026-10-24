#pragma once
#include "analysis_unit_contract.h"
#include "unit_reduction_inputs.h"

namespace perfsage::unit {
// Separate population: never inserts RS work into the application FrameDirectory.
// Only anomalous stages need root queries; normal cycles remain compact counts.
struct OhRsFramePlan {
    ScopePlan work;
    Value inventory=Value::object();
    Value frames=Value::array();
};
// Descriptor-only admission; never pins or reopens a fact source.
bool has_oh_rs_frame_sources(const SourceSet&,const Value& configuration);
OhRsFramePlan plan_oh_rs_frames(const SourceSet&,const Value& configuration,const ControlView&);
Value complete_oh_rs_frames(OhRsFramePlan&&,InvestigationResults&&,const ControlView&);
Value reduce_oh_rs_frames(const ReductionAnalyses&,const ControlView&);
}
