#pragma once
#include <regex>
#include <string>

namespace perfsage {
inline bool non_stack_marker(const std::string& name,bool asynchronous){
    if(asynchronous)return true;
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
