#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Read-only catalogue query. No recovery assets, root investigation or publication.
Value scan_summary_frames(const Value&,const ControlView&);
std::vector<facts::Array> startup_bind_evidence(const SourceSet&,const ScopePlan&,
    const std::vector<ScopeRequest>&,const ControlView&);
Value compare_operation_evidence(const Value&,const ControlView&);
Value operation_harmony_render_receipts(const facts::Store&,const std::vector<const FrameDirectoryRow*>&,
    const ControlView&);
}
