#pragma once
#include "unit_optimization_evidence.h"
namespace perfsage::unit {
// Compatibility composition point for list, IO and image strategies. Each
// strategy borrows bounded findings; no parser, query or root decision here.
SolutionEvidence prepare_resource_change(const std::string& recipe,const Value& finding,
                                        I tid,const Value& context,const ControlView&);
}
