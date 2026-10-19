#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
bool buffer_dependency_candidate(const ScopeEvidence&);
// Borrows immutable source facts. Only indexes resource markers, never owns a
// second Trace or runs another dependency traversal/query budget.
class BufferDependencyIndex {
public:
    BufferDependencyIndex(const facts::Store&,const ControlView&);
    Value investigate(const ScopeDescriptor&,const ScopeEvidence&,
        const Value& sleep_investigation,const Value& constraints,const ControlView&) const;
    // Additive facts only: acquire/release generation and bounded pre-release
    // calls. Does not reinterpret or modify the existing waiting verdict.
    Value release_facts(const Value& packet,const ScopeDescriptor&,const ControlView&) const;
private:
    struct Data;
    std::shared_ptr<const Data> data_;
};
// Existing frame/Fence/startup supplementary composition and root ID registry.
// Does not modify a primary or add worker elapsed time to producer waiting.
Value buffer_dependency_explanations(const Value& finding,const ControlView&);
}
