#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Existing CPU and blocking supplementary roots only; no OH context products.
Value oh_frame_execution_explanations(const Value& finding,const ControlView&);
}
