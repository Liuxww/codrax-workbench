#pragma once
#include "analysis_unit_contract.h"
#include <map>
#include <string_view>

namespace perfsage::unit {
// Display only. Both build explanations supply their own admitted call set.
struct OhBuildWork {
    std::map<std::string,I> components;
    I unnamed=0, other=0;
    void add(std::string_view marker,I self_running);
    std::pair<std::string,std::string> describe() const;
};

// Bounded explanation of an already selected function, never a new verdict.
std::string oh_function_object_evidence(const ScopeEvidence&,const Value& function_detail);
}
