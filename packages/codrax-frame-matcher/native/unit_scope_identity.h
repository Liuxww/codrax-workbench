#pragma once
#include "analysis_unit_contract.h"
#include "unit_json.h"
#include <algorithm>
#include <stdexcept>

namespace perfsage::unit {
namespace scope_identity_detail {
inline const Value* field(const Value& value,const char* key) {
    const auto* fields=std::get_if<facts::Object>(&value.data);
    if(!fields)return nullptr;
    const auto found=fields->find(key);return found==fields->end()?nullptr:&found->second;
}
inline const facts::Object& object(const Value& value,const char* message) {
    const auto* result=std::get_if<facts::Object>(&value.data);
    if(!result)throw std::invalid_argument(message);
    return *result;
}
inline bool fence_observation(const Value& value) {
    const auto* window=field(value,"window");const auto* kind=window?field(*window,"kind"):nullptr;
    if(kind&&(kind->text()=="fence-gap"||kind->text()=="fence-window"))return true;
    const auto* purpose=field(value,"purpose");
    return purpose&&purpose->text().rfind("fence_",0)==0;
}
inline std::string decision_reference(const Value& decision) {
    object(decision,"Fence frame decision identity requires an object");
    // Value::json is the existing native canonical serializer. This is computed
    // once when a planned window is frozen; legacy external full snapshots are
    // normalized only at their authorization boundary.
    return "fence-planned-decision/1/sha256:"+sha256_bytes(decision.json());
}
inline const std::string& validate_reference(const Value& value) {
    static const std::string prefix="fence-planned-decision/1/sha256:";
    const auto* ref=std::get_if<std::string>(&value.data);
    if(!ref||ref->size()!=prefix.size()+64||ref->compare(0,prefix.size(),prefix)!=0||
       !std::all_of(ref->begin()+prefix.size(),ref->end(),[](char c){
           return (c>='0'&&c<='9')||(c>='a'&&c<='f');}))
        throw std::invalid_argument("invalid Fence frame decision identity reference");
    return *ref;
}
}

inline std::shared_ptr<const FrozenPlannedDecision> fingerprint_frame_decision(const Value& decision) {
    auto reference=scope_identity_detail::decision_reference(decision);
    return std::make_shared<const FrozenPlannedDecision>(decision,std::move(reference));
}
inline void assign_scope_frame_decision(ScopeDescriptor& scope,
        std::shared_ptr<const FrozenPlannedDecision> decision) {
    if(!decision)throw std::invalid_argument("Fence decision assignment requires native identity");
    auto* fields=std::get_if<facts::Object>(&scope.observation.data);
    if(!fields)throw std::invalid_argument("scope observation identity must be an object");
    auto& observation=*fields;
    // No per-scope full decision copy. The immutable owner travels with native
    // clones, never with externally supplied JSON or independently loaded scopes.
    observation.erase("frame_decision");
    observation.erase("frame_decision_ref");
    scope.frame_decision_identity=std::move(decision);
}
inline const Value& planned_frame_decision(const ScopeDescriptor& scope) {
    if(scope.frame_decision_identity)return scope.frame_decision_identity->full;
    const auto* legacy=scope_identity_detail::field(scope.observation,"frame_decision");
    static const Value empty;
    return legacy?*legacy:empty;
}

// Retain every other observation field. Full legacy snapshots normalize to the
// same reference; a supplied full/ref pair must agree before it can authorize.
inline Value scope_observation_identity(const Value& observation,
        const FrozenPlannedDecision* native_identity=nullptr,bool fence_context=false) {
    const auto& fields=scope_identity_detail::object(observation,"scope observation identity must be an object");
    const auto* decision=scope_identity_detail::field(observation,"frame_decision");
    const auto* supplied=scope_identity_detail::field(observation,"frame_decision_ref");
    if(!native_identity&&!fence_context&&!scope_identity_detail::fence_observation(observation)&&!supplied)return observation;
    if(!decision&&!supplied&&!native_identity)return observation;
    std::string ref;
    if(native_identity)ref=native_identity->reference;
    if(decision) {
        auto actual=scope_identity_detail::decision_reference(*decision);
        if(!ref.empty()&&ref!=actual)
            throw std::invalid_argument("native Fence scope contains a changed planned decision");
        ref=std::move(actual);
    }
    if(supplied) {
        const auto& actual=scope_identity_detail::validate_reference(*supplied);
        if(!ref.empty()&&ref!=actual)
            throw std::invalid_argument("Fence frame decision snapshot and identity reference conflict");
        ref=actual;
    }
    if(ref.empty())return observation;
    facts::Object result;
    for(const auto& item:fields)
        if(item.first!="frame_decision"&&item.first!="frame_decision_ref")result.emplace(item);
    result.emplace("frame_decision_ref",std::move(ref));return result;
}
inline Value scope_observation_identity(const ScopeDescriptor& scope) {
    return scope_observation_identity(scope.observation,scope.frame_decision_identity.get());
}
inline Value make_scope_identity(const ScopeDescriptor& scope) {
    return facts::Object{{"ordinal",I(scope.ordinal)},{"source_index",I(scope.source_index)},
        {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"observation",scope_observation_identity(scope)}};
}
inline Value canonical_scope_identity(const Value& identity,bool fence_context=false) {
    const auto& fields=scope_identity_detail::object(identity,"scope identity must be an object");
    const auto* observation=scope_identity_detail::field(identity,"observation");
    if(!observation)return identity;
    facts::Object result;
    for(const auto& item:fields)
        result.emplace(item.first,item.first=="observation"?scope_observation_identity(item.second,nullptr,fence_context):item.second);
    return result;
}
inline bool identity_has_fence_reference(const Value& identity) {
    if(scope_identity_detail::field(identity,"frame_decision_ref"))return true;
    for(const auto* key:{"observation","original_observation"})
        if(const auto* observation=scope_identity_detail::field(identity,key))
            if(scope_identity_detail::field(*observation,"frame_decision_ref"))return true;
    if(const auto* scope=scope_identity_detail::field(identity,"original_scope_identity"))
        if(const auto* observation=scope_identity_detail::field(*scope,"observation"))
            if(scope_identity_detail::field(*observation,"frame_decision_ref"))return true;
    return false;
}
inline bool same_scope_identity(const Value& left,const Value& right) {
    const bool fence=identity_has_fence_reference(left)||identity_has_fence_reference(right);
    return canonical_scope_identity(left,fence).json()==canonical_scope_identity(right,fence).json();
}
inline bool same_scope_observation(const Value& supplied,const ScopeDescriptor& expected) {
    return scope_observation_identity(supplied,nullptr,bool(expected.frame_decision_identity)).json()==
        scope_observation_identity(expected).json();
}
// Only known identity wrappers normalize: never traverse arbitrary business
// facts or remove the canonical per-window frame_decision from its result.
inline Value canonical_request_identity(const Value& identity,bool fence_context=false) {
    // Request purpose is explicit Fence context even when a legal window row
    // does not repeat kind; fingerprints and paired authorization must agree.
    fence_context=fence_context||scope_identity_detail::fence_observation(identity);
    const auto& fields=scope_identity_detail::object(identity,"request identity must be an object");
    facts::Object result;
    for(const auto& item:fields) {
        if(item.first=="original_scope_identity")result.emplace(item.first,canonical_scope_identity(item.second,fence_context));
        else if(item.first=="observation"||item.first=="original_observation")
            result.emplace(item.first,scope_observation_identity(item.second,nullptr,fence_context));
        else result.emplace(item);
    }
    return result;
}
inline bool same_request_identity(const Value& left,const Value& right) {
    const bool fence=identity_has_fence_reference(left)||identity_has_fence_reference(right);
    return canonical_request_identity(left,fence).json()==canonical_request_identity(right,fence).json();
}
}
