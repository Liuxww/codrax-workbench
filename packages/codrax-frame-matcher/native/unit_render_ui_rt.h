#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Borrow only completed investigation results. No Store, query port, source
// parser or independent classifier is available to this projection.
struct RenderUiRtProjection {
    Value evidence=Value::object();
    EvidenceMemoryReservation reservation;
};
RenderUiRtProjection project_render_ui_rt_evidence(const Value& findings,
    const Value& unit_identity,const EvidenceMemoryReservation& prepaid,
    const ControlView&);
}
