#pragma once
#include "analysis_unit_contract.h"
#include "function_compute.h"
#include <map>
#include <string_view>

namespace perfsage::unit {
// Reuse the same frequency slices as function_load, on the measured thread only.
FunctionCompute oh_function_compute(const Value& supply);
struct OhCallWork {
    I running=0,equivalent=0,uncovered=0;
    OhCallWork()=default;
    explicit OhCallWork(const Value& call);
};
struct BuildItems {
    struct Item { I running=0,load=0,calls=0,uncovered=0; };
    std::map<std::string,Item> components;
    facts::Array top() const;
};
// Each producer supplies its own measured calls before the marker display cap.
struct OhLoad {
    BuildItems builds;
    I calls=0,running=0,equivalent=0,uncovered=0;
    std::map<std::pair<std::string,std::string>,I> parts;
    void add(std::string_view marker,const OhCallWork& work);
    std::pair<std::string,std::string> describe(const std::string& subject) const;
};

// Bounded explanation of an already selected function, never a new verdict.
std::string oh_function_object_evidence(const ScopeEvidence&,const Value& function_detail,
                                        std::string* subject=nullptr);
}
