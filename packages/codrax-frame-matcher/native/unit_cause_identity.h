#pragma once
#include "fact_store.h"
#include <array>
#include <algorithm>
#include <cctype>
#include <regex>

namespace perfsage::unit::cause_identity {
using V=facts::Value;
inline const V& member(const V& value,const char* key) {
    static const V empty;const auto* object=std::get_if<facts::Object>(&value.data);
    if(!object)return empty;const auto at=object->find(key);return at==object->end()?empty:at->second;
}
inline std::string mechanism(const V& value) {
    auto name=member(value,"mechanism").text();
    return name.empty()?member(value,"root_cause_id").text():name;
}
// Only declared volatile marker metadata is removed. Semantic digits in
// names such as HTTP2, L2 and different real functions remain identities.
inline std::string function_name(const std::string& raw) {
    static const std::regex metadata(R"(\[(?:timestamp|vsyncID|instanceID):[^\]\r\n]*\])",std::regex::icase);
    auto name=std::regex_replace(raw,metadata,"");
    const auto first=name.find_first_not_of(" \t\r\n"),last=name.find_last_not_of(" \t\r\n");
    return first==std::string::npos?std::string():name.substr(first,last-first+1);
}
inline std::string function_key(const std::string& raw) {
    auto name=function_name(raw);
    std::transform(name.begin(),name.end(),name.begin(),[](unsigned char c){return char(std::tolower(c));});
    return name;
}
inline std::string subject_name(const V& detail) {
    const auto& subject=member(detail,"blocked_subject");
    const auto kind=member(subject,"kind").text();
    if((kind=="function"||kind=="thread")&&!member(subject,"name").text().empty())
        return kind=="function"?function_name(member(subject,"name").text()):member(subject,"name").text();
    return function_name(member(detail,"blocked_function").text());
}
struct RootPath {
    std::array<const V*,9> nodes{};std::size_t size=0;
    const V* root=nullptr;const char* gap="supported_nested_root_unavailable";
};
inline RootPath supported_root(const V& cause) {
    RootPath result;const V* current=&cause;
    for(std::size_t depth=0;depth<result.nodes.size();++depth) {
        if(member(*current,"status").text()!="supported")return result;
        const auto source=member(*current,"source").text();
        if(source=="codrax"||source=="model"||source.find("llm")!=std::string::npos)return result;
        result.nodes[result.size++]=current;
        if(mechanism(*current)!="sleep_dependency") {
            result.root=current;result.gap=nullptr;return result;
        }
        current=&member(member(*current,"sleep_detail"),"root_cause");
    }
    result.gap="dependency_identity_depth_exceeded";return result;
}
} // namespace perfsage::unit::cause_identity
