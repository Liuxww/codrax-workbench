#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Project existing compact source/frame inventories; never query Trace facts.
Value project_source_summary(const SourceEntry&,const ScopePlan&,std::size_t,
    const std::string& detection_mode,Value descriptor);
}
