#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Bounded explanation of an already selected function, never a new verdict.
std::string oh_function_object_evidence(const ScopeEvidence&,const Value& function_detail);
}
