#pragma once

#include "analysis_unit_contract.h"
#include <algorithm>
#include <cmath>
#include <initializer_list>
#include <limits>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>

// Private helpers shared by operation comparison and population modules.
// They deliberately treat absent/malformed fields as absent; callers decide
// whether the missing field makes a particular calculation unavailable.
namespace perfsage::unit::operation_analysis {
using V=facts::Value;
using O=facts::Object;
using A=facts::Array;

inline const V* get(const V& value,const std::string& key) noexcept {
    const auto* object=std::get_if<O>(&value.data);
    if(!object)return nullptr;
    const auto found=object->find(key);
    return found==object->end()?nullptr:&found->second;
}
inline V* get(V& value,const std::string& key) noexcept {
    auto* object=std::get_if<O>(&value.data);
    if(!object)return nullptr;
    const auto found=object->find(key);
    return found==object->end()?nullptr:&found->second;
}
inline const A* array(const V* value) noexcept {
    return value?std::get_if<A>(&value->data):nullptr;
}
inline const O* object(const V* value) noexcept {
    return value?std::get_if<O>(&value->data):nullptr;
}
inline std::string string(const V* value) {
    if(!value)return {};
    if(const auto* text=std::get_if<std::string>(&value->data))return *text;
    if(const auto* number=std::get_if<std::int64_t>(&value->data))return std::to_string(*number);
    if(const auto* number=std::get_if<double>(&value->data)) {
        if(!std::isfinite(*number))return {};
        return std::to_string(*number);
    }
    if(const auto* boolean=std::get_if<bool>(&value->data))return *boolean?"true":"false";
    return {};
}
inline std::optional<std::int64_t> integer(const V* value) {
    if(!value)return std::nullopt;
    if(const auto* number=std::get_if<std::int64_t>(&value->data))return *number;
    if(const auto* number=std::get_if<double>(&value->data)) {
        if(!std::isfinite(*number)||std::trunc(*number)!=*number||
           *number<static_cast<double>(std::numeric_limits<std::int64_t>::min())||
           *number>static_cast<double>(std::numeric_limits<std::int64_t>::max()))return std::nullopt;
        return static_cast<std::int64_t>(*number);
    }
    return std::nullopt;
}
inline std::optional<double> number(const V* value) {
    if(!value)return std::nullopt;
    if(const auto* n=std::get_if<std::int64_t>(&value->data))return static_cast<double>(*n);
    if(const auto* n=std::get_if<double>(&value->data))
        return std::isfinite(*n)?std::optional<double>(*n):std::nullopt;
    return std::nullopt;
}
inline bool boolean(const V* value,bool fallback=false) {
    if(!value)return fallback;
    if(const auto* result=std::get_if<bool>(&value->data))return *result;
    return fallback;
}
inline bool truthy(const V* value) {
    if(!value)return false;
    if(const auto* result=std::get_if<bool>(&value->data))return *result;
    if(const auto* result=std::get_if<std::int64_t>(&value->data))return *result!=0;
    if(const auto* result=std::get_if<double>(&value->data))return *result!=0&&std::isfinite(*result);
    if(const auto* result=std::get_if<std::string>(&value->data))return !result->empty();
    if(const auto* result=std::get_if<A>(&value->data))return !result->empty();
    if(const auto* result=std::get_if<O>(&value->data))return !result->empty();
    return false;
}
inline V copy(const V* value) {return value?*value:V();}
inline std::string str(const V& value,const std::string& key) {return string(get(value,key));}
inline std::optional<std::int64_t> int_at(const V& value,const std::string& key) {
    return integer(get(value,key));
}
inline std::optional<double> num_at(const V& value,const std::string& key) {
    return number(get(value,key));
}
inline bool has(const V& value,const std::string& key) {return get(value,key)!=nullptr;}
inline bool valid_range(std::int64_t start,std::int64_t end) noexcept {return end>start;}
inline bool cancelled(const ControlView& control) noexcept {
    return control.cancelled&&*control.cancelled!=0;
}
inline void check_cancelled(const ControlView& control) {
    if(cancelled(control))throw std::runtime_error("analysis cancelled");
}
inline std::string scalar_key(const V* value) {
    if(!value||value->null())return {};
    if(std::holds_alternative<O>(value->data)||std::holds_alternative<A>(value->data))return {};
    return string(value);
}
inline std::string first_string(const V& row,std::initializer_list<const char*> keys) {
    for(const auto* key:keys) {
        const auto value=scalar_key(get(row,key));
        if(!value.empty())return value;
    }
    return {};
}
inline std::string value_key(const V& value) {return value.json();}

// ScopePlan keeps caller observations wrapped so it can preserve the exact
// input record and location. Read through that wrapper without mutating it.
inline const V& metric_payload(const V& observation) {
    const auto* metric=get(observation,"metric");
    return metric&&object(metric)?*metric:observation;
}
inline const V* observation_scope(const V& observation) {
    const auto& payload=metric_payload(observation);
    const auto* scope=get(payload,"scope");
    if(scope&&object(scope))return scope;
    scope=get(observation,"scope");
    return scope&&object(scope)?scope:&observation;
}
inline std::string observation_side(const V& observation) {
    const auto& payload=metric_payload(observation);
    return first_string(payload,{"side","population_side"});
}
inline std::string observation_id(const V& observation) {
    if(const auto id=first_string(observation,{"observation_id","id"});!id.empty())return id;
    const auto& payload=metric_payload(observation);
    const auto base=first_string(payload,{"observation_id","metric_id","record_id"});
    const auto source=first_string(payload,{"source_id","trace_id"});
    const auto location=integer(get(observation,"location_index"));
    if(base.empty())return {};
    // A manifest metric ID can be reused on target and baseline inputs. Keep
    // it distinct from both the source identity and the per-location identity.
    const auto qualified=source.empty()?base:"source:"+source+"|metric:"+base;
    return location?qualified+"#location:"+std::to_string(*location):qualified;
}
inline std::string observation_source_id(const V& observation) {
    const auto& payload=metric_payload(observation);
    return first_string(payload,{"source_id","trace_id"});
}
inline std::string observation_metric_kind(const V& observation,const std::string& fallback={}) {
    const auto& payload=metric_payload(observation);
    auto kind=first_string(payload,{"metric_kind","kind"});
    return kind.empty()?fallback:kind;
}
inline bool observation_selected(const V& observation) {
    const auto* selection=get(observation,"selection");
    if(selection&&get(*selection,"selected"))return truthy(get(*selection,"selected"));
    const auto& payload=metric_payload(observation);
    if(const auto* selection=get(payload,"selection");selection&&get(*selection,"selected"))
        return truthy(get(*selection,"selected"));
    const auto count=num_at(payload,"count");
    const auto authority=first_string(payload,{"detection_authority"});
    return observation_metric_kind(observation)=="jank"&&
        (authority.rfind("native_",0)==0||(count&&*count>0)||
         (!first_string(payload,{"metric_id"}).empty()&&authority.empty()));
}

inline std::string mechanism_key(const V& hypothesis) {
    auto mechanism=str(hypothesis,"mechanism");
    if(mechanism.empty())return {};
    auto signature=copy(get(hypothesis,"signature_key"));
    if(signature.null())signature=copy(get(hypothesis,"signature"));
    if(signature.null()) {
        O identity{{"mechanism",mechanism}};
        for(const auto* field:{"function","function_name","cause","caller","file","thread_name"})
            if(has(hypothesis,field))identity[field]=copy(get(hypothesis,field));
        signature=V(std::move(identity));
    }
    return mechanism+"|"+signature.json();
}
inline V identity_fields(const V& row) {
    static const std::set<std::string> volatile_fields={
        "do_frame_vsync_id","vsync_id","frame_vsync_id","frame_number",
        "declared_jank_frames","severity_window_ns","detector_window_start_ns",
        "detector_window_end_ns","do_frame_start_ns","do_frame_end_ns","detector",
        "threshold_ms","refresh_hz","missed_refresh_opportunities",
        "equivalent_refresh_periods","analysis_window_basis","startup_phase"};
    O result;
    const auto* input=std::get_if<O>(&row.data);
    if(!input)return V(std::move(result));
    for(const auto& [key,value]:*input)
        if(!volatile_fields.count(key)&&!value.null()&&scalar_key(&value)!="")result[key]=value;
    return V(std::move(result));
}
inline std::vector<std::string> unique_strings(const V* value) {
    std::vector<std::string> result;
    const auto* rows=array(value);if(!rows)return result;
    std::set<std::string> seen;
    for(const auto& row:*rows) {
        auto item=scalar_key(&row);
        if(!item.empty()&&seen.insert(item).second)result.push_back(std::move(item));
    }
    return result;
}
inline std::int64_t clamp_nonnegative(std::int64_t value) noexcept {return std::max<std::int64_t>(0,value);}
inline std::optional<std::int64_t> checked_us_to_ns(double us) {
    if(!std::isfinite(us))return std::nullopt;
    const long double ns=static_cast<long double>(us)*1000.0L;
    if(ns<static_cast<long double>(std::numeric_limits<std::int64_t>::min())||
       ns>static_cast<long double>(std::numeric_limits<std::int64_t>::max()))return std::nullopt;
    return static_cast<std::int64_t>(std::llround(ns));
}

} // namespace perfsage::unit::operation_analysis
