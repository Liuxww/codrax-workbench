#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
bool buffer_dependency_candidate(const ScopeEvidence&);
// Borrows immutable source facts. Only indexes resource markers, never owns a
// second Trace or runs another dependency traversal/query budget.
class BufferDependencyIndex {
public:
    // source_namespace is the analysis Source identity. It qualifies derived
    // fact identities (resource/submission) so two sources never collide; it
    // never changes the borrowed facts or the existing wait verdict.
    BufferDependencyIndex(const facts::Store&,const ControlView&,std::string source_namespace={});
    Value investigate(const ScopeDescriptor&,const ScopeEvidence&,
        const Value& sleep_investigation,const Value& constraints,const ControlView&) const;
    // Additive facts only: acquire/release generation and bounded pre-release
    // calls. Does not reinterpret or modify the existing waiting verdict.
    Value release_facts(const Value& packet,const ScopeDescriptor&,const ControlView&) const;
    // Read-only window query over the already indexed acquire/release facts.
    // Anchor rows are source-stable; release is resource return, not display.
    Value buffer_lifecycle(I start_ns,I end_ns,std::size_t limit,const ControlView&) const;
private:
    struct Data;
    std::shared_ptr<const Data> data_;
};
// Existing frame/Fence/startup supplementary composition and root ID registry.
// Does not modify a primary or add worker elapsed time to producer waiting.
Value buffer_dependency_explanations(const Value& finding,const ControlView&);
}
