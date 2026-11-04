#pragma once
#include "analysis_unit_contract.h"
#include "conclusion_impact.h"

namespace perfsage::unit {
inline const Value& impact_member(const Value& value,const char* name) {
    static const Value missing;
    const auto* object=std::get_if<facts::Object>(&value.data);
    if(!object)return missing;
    const auto found=object->find(name);return found==object->end()?missing:found->second;
}
inline bool startup_impact_observation(const Value& observation) {
    return impact_member(observation,"kind").text()=="startup"||
        impact_member(observation,"metric_kind").text()=="startup"||
        !impact_member(observation,"startup_platform").null();
}
inline bool startup_impact(const ScopeDescriptor& scope) {
    return scope.purpose=="startup"||startup_impact_observation(scope.observation);
}
inline bool startup_impact(const Value& finding) {
    const auto policy=impact_member(finding,"conclusion_impact_policy").text();
    if(!policy.empty())return policy=="startup-absolute-impact/1";
    return impact_member(finding,"analysis_purpose").text()=="startup"||
        startup_impact_observation(impact_member(impact_member(finding,"scope_identity"),"observation"));
}
inline constexpr I startup_impact_minimum_ns=10000000;
inline const char* impact_policy_name(bool startup) {
    return startup?"startup-absolute-impact/1":"frame-scope-ratio/2";
}
inline I scoped_impact_threshold(I start,I end,bool startup) {
    const auto frame=perfsage::conclusion_impact_threshold(start,end); // shared range validation
    return startup?startup_impact_minimum_ns:frame;
}
inline I scoped_impact_threshold(const ScopeDescriptor& scope) {
    return scoped_impact_threshold(scope.start_ns,scope.end_ns,startup_impact(scope));
}
inline I scoped_impact_threshold(const Value& finding) {
    return scoped_impact_threshold(impact_member(finding,"start_ns").integer(),
        impact_member(finding,"end_ns").integer(),startup_impact(finding));
}
}
