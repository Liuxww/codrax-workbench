#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Read-only catalogue query. No recovery assets, root investigation or publication.
Value scan_summary_frames(const Value&,const ControlView&);
}
