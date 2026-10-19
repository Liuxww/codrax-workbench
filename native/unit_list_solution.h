#pragma once
#include "unit_optimization_evidence.h"
namespace perfsage::unit {
// context is the entire sources[].optimization_evidence object. This prepares
// the strategy only; OptimizationEvidence performs final source verification.
SolutionEvidence prepare_list_change(const Value& finding, I tid,
                                     const Value& context, const ControlView&);
}
