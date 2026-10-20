#pragma once
#include "unit_optimization_evidence.h"
namespace perfsage::unit {
// Pure admission over already bounded native cycles plus caller-reviewed
// resource/effect contracts. Source bytes are checked by OptimizationEvidence.
SolutionEvidence prepare_buffer_release_change(const Value& witnesses,const Value& context,const ControlView&);
}
