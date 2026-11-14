#pragma once
#include <regex>
#include <string>

namespace perfsage {
inline bool non_stack_marker(const std::string& name,bool asynchronous){
    if(asynchronous)return true;
    // These patterns are anchored. Reject ordinary function names before
    // invoking regex, leaving candidate syntax/boundaries to the regex.
    // Non-ASCII bytes fall through to preserve regex locale classification.
    const auto whitespace=[](unsigned char c){return c==' '||(c>='\t'&&c<='\r');};
    std::size_t offset=0;
    while(offset<name.size()&&whitespace(static_cast<unsigned char>(name[offset])))++offset;
    if(name.compare(offset,2,"H:")==0) {
        offset+=2;
        while(offset<name.size()&&whitespace(static_cast<unsigned char>(name[offset])))++offset;
    }
    if(offset==name.size())return false;
    const auto first=static_cast<unsigned char>(name[offset]);
    if(first<128&&name.compare(offset,5,"print")!=0) {
        if(first!='C'&&first!='S'&&first!='F')return false;
        ++offset;
        while(offset<name.size()&&whitespace(static_cast<unsigned char>(name[offset])))++offset;
        if(offset==name.size())return false;
        if(static_cast<unsigned char>(name[offset])<128&&name[offset]!='|')return false;
    }
    static const std::regex counters(R"(^\s*(?:H:\s*)?(?:print\s*:?\s*C\b|C\s*\|))");
    static const std::regex endpoints(R"(^\s*(?:H:\s*)?(?:print\s*:?\s*[SF]\b|[SF]\s*\|))");
    return std::regex_search(name,counters)||std::regex_search(name,endpoints);
}
inline bool binder_transport_wrapper(const std::string& name){
    static const std::regex pattern(R"(^\s*(?:H:\s*)?binder[ _]+transaction(?:$|[\s_(]))",std::regex::icase);
    return std::regex_search(name,pattern);
}
// Frame envelopes are accounting scopes, not concrete CPU work. Retain their
// graph nodes and scheduler facts, but never select their residual as a cause.
inline bool frame_envelope_wrapper(const std::string& name){
    static const std::regex pattern(R"(^\s*(?:H:\s*)?(?:Choreographer[.#]doFrame|doFrame|DrawFrames?|syncAndDrawFrame)(?:$|\s+[0-9]+\s*$|\s*\([^)]*\)\s*$))");
    return std::regex_match(name,pattern);
}
}
