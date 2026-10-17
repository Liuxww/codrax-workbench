#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Bounded raw facts for the shared frame explanation projection. No root-cause
// choice, source-wide serialization, or independent scheduler measurement.
Value frame_work_facts(const facts::Store&,const ScopeDescriptor&,
    const ScopeEvidence&,const ControlView&);
}
