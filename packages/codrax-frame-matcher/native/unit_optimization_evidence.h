#pragma once
#include "analysis_unit_contract.h"
#include "unit_source_verification.h"
#include <map>

namespace perfsage::unit {
struct SolutionEvidence {
    bool ready=false;
    std::string reason="solution_evidence_missing";
    Value location=Value::object(),change=Value::object(),refs=Value::array();
    std::string digest;
};
// Optional, caller-attested build/run facts, validated against the actual native
// observation and an immutable source snapshot. No new Trace query or execution.
class OptimizationEvidence {
public:
    explicit OptimizationEvidence(const Value& sources):sources_(sources){}
    SolutionEvidence resolve(const std::string& recipe,const Value& finding,
                             I tid,const Value& witnesses,const ControlView&);
    // Valid only until the next method call. This performs existing frozen
    // asset/source/scope/thread-lifetime admission, NOT causal/build/source-code
    // proof. Consumers must preserve caller-attested status and cannot mutate it.
    const Value* observation_context(const Value& finding,I tid,
                                    std::string& reason,const ControlView&);

private:
    SolutionEvidence resolve_checked(const std::string&,const Value&,I,const Value&,const ControlView&);
    const Value& sources_;
    SourceSnapshotVerifier source_verifier_;
    std::map<std::string,Value> imported_contexts_;
    std::size_t imported_context_bytes_=0;
    bool sources_indexed_=false;
    std::map<std::string,const Value*> source_index_;
};
}
