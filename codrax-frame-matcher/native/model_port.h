#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace perfsage::investigation {
// Native-only extension point. The public analysis call never invokes a
// Python callback and never accepts model-generated executable code or SQL.
struct EvidenceRef {std::string source,family,identity;std::int64_t start,end;};
struct RegisteredTool {std::string id;std::vector<std::string> fact_families;};
struct DecisionInput {
    std::vector<EvidenceRef> evidence;
    std::vector<std::string> gaps,constraints;
    std::vector<RegisteredTool> tools;
    std::uint64_t remaining_calls,remaining_rows;
    std::int64_t deadline_ns;
};
enum class ActionKind {stop,query_registered_tool,explanation_candidate};
struct Action {
    ActionKind kind=ActionKind::stop;
    std::string tool,source,family,reason;
    std::int64_t start=0,end=0;
    std::uint64_t rows=0;
};
enum class ModelStatus {ok,unavailable,failed,budget_exhausted,cancelled,invalid_action};
struct ModelReply {ModelStatus status=ModelStatus::unavailable;Action action;};
class ModelPort {
public:
    virtual ~ModelPort()=default;
    virtual ModelReply decide(const DecisionInput&)=0;
};
// Validation is separate from transport success. A supported evidence reference
// does not establish a causal conclusion or authorize another source/scope.
inline bool allowed(const DecisionInput& input,const Action& action){
    if(action.kind==ActionKind::stop)return true;
    if(action.kind==ActionKind::explanation_candidate)return !action.reason.empty();
    if(action.kind!=ActionKind::query_registered_tool)return false;
    if(!input.remaining_calls||!action.rows||action.rows>input.remaining_rows||action.start<0||action.end<=action.start)return false;
    bool registered=false;
    for(const auto& tool:input.tools)if(tool.id==action.tool)
        for(const auto& family:tool.fact_families)if(family==action.family)registered=true;
    if(!registered)return false;
    for(const auto& ref:input.evidence)if(ref.source==action.source&&ref.family==action.family&&
        ref.start<=action.start&&action.end<=ref.end)return true;
    return false;
}
}
