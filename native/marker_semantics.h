#pragma once
#include <regex>
#include <string>
#include <string_view>
#include <locale>

namespace perfsage {
inline constexpr char shader_compile_pattern[] =
    "(?:^|[.#: ])(?:glCompileShader|compileShader|shader_compile|Shader\\."
    "CreateGPUProgram|CompileShader|compileProgram|createGraphicsPipeline|"
    "vkCreateGraphicsPipelines|compilePipeline)(?:\\b|[ (])";

inline bool art_jit_execution(std::string_view text) {
    constexpr std::string_view prefix="JIT compiling ";
    if(text.compare(0,prefix.size(),prefix)!=0)return false;
    const auto kind=text.find(" (kind=",prefix.size());
    if(kind==std::string_view::npos||kind==prefix.size())return false;
    const auto location=text.find(") from ",kind+7);
    return location!=std::string_view::npos&&location>kind+7&&location+7<text.size();
}

inline bool ark_jit_execution(std::string_view text) {
    // Jit::Compile can post or wait for a task. The task bodies identify execution.
    return text=="JIT::Compiler frontend"||text=="JIT::Compiler backend";
}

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
namespace marker_detail {
inline bool possible_wrapper(const std::string& name,bool binder) {
    const auto space=[](unsigned char c){return c==' '||(c>='\t'&&c<='\r');};
    std::size_t offset=0;
    while(offset<name.size()&&space(static_cast<unsigned char>(name[offset])))++offset;
    if(offset<name.size()&&static_cast<unsigned char>(name[offset])>=128)return true;
    if(offset+1<name.size()&&(name[offset]=='H'||(binder&&name[offset]=='h'))&&name[offset+1]==':') {
        offset+=2;
        while(offset<name.size()&&space(static_cast<unsigned char>(name[offset])))++offset;
    }
    if(offset==name.size())return false;
    const auto first=static_cast<unsigned char>(name[offset]);
    if(first>=128)return true;
    return binder?(first=='b'||first=='B'):(first=='C'||first=='d'||first=='D'||first=='s');
}
}
inline bool binder_transport_wrapper(const std::string& name){
    static const std::regex pattern(R"(^\s*(?:H:\s*)?binder[ _]+transaction(?:$|[\s_(]))",std::regex::icase);
    static const bool classic=pattern.getloc()==std::locale::classic();
    if(classic&&!marker_detail::possible_wrapper(name,true))return false;
    return std::regex_search(name,pattern);
}
// Frame envelopes are accounting scopes, not concrete CPU work. Retain their
// graph nodes and scheduler facts, but never select their residual as a cause.
inline bool frame_envelope_wrapper(const std::string& name){
    static const std::regex pattern(R"(^\s*(?:H:\s*)?(?:Choreographer[.#]doFrame|doFrame|DrawFrames?|syncAndDrawFrame)(?:$|\s+[0-9]+\s*$|\s*\([^)]*\)\s*$))");
    static const bool classic=pattern.getloc()==std::locale::classic();
    if(classic&&!marker_detail::possible_wrapper(name,false))return false;
    return std::regex_match(name,pattern);
}
}
