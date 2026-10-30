#pragma once
#include <charconv>
#include <cstdint>
#include <string_view>
#include "hitrace_name.h"
namespace perfsage {
enum class FfrtMarker {none,submission,execution,wake,block_site};
// Transport candidates include malformed legacy markers so existing timestamp
// and completeness validation still runs. This is not an identity verdict.
inline bool ffrt_transport_candidate(std::string_view name) {
    name=hitrace_name(name);
    return name.compare(0,4,"FFRT")==0||name.compare(0,5,"FFWK|")==0||
        name.compare(0,4,"FFBK")==0||name.compare(0,2,"P ")==0||name.compare(0,5,"P[sq_")==0;
}
// Stable display codes, not wait states. Reviewed producer callsites are pinned
// in public_mechanism_baseline.json; unknown tags retain only their raw slice.
inline int ffrt_block_site(std::string_view name) {
    name=hitrace_name(name);
    if(name.compare(0,4,"FFBK")!=0)return 0;
    const auto split=name.find('|');if(split==std::string_view::npos)return 0;
    const auto tag=name.substr(4,split-4);
    constexpr std::string_view tags[]={"dep","chd","dat","fd","mtx","smx","slp","yld","cnd","cnt"};
    for(int i=0;i<10;++i)if(tag==tags[i])return i+1;
    return 0;
}
inline bool ffrt_number(std::string_view text,uint64_t& value) {
    if(text.empty()||text.front()<'0'||text.front()>'9')return false;
    const auto result=std::from_chars(text.data(),text.data()+text.size(),value);
    return result.ec==std::errc{}&&result.ptr==text.data()+text.size();
}
inline FfrtMarker ffrt_marker(std::string_view name,uint64_t& gid) {
    name=hitrace_name(name);
    if(name.compare(0,5,"FFWK|")==0)
        return ffrt_number(name.substr(5),gid)?FfrtMarker::wake:FfrtMarker::none;
    if(ffrt_block_site(name))
        return ffrt_number(name.substr(name.find('|')+1),gid)?FfrtMarker::block_site:FfrtMarker::none;
    if(name.compare(0,2,"P ")==0)return ffrt_number(name.substr(2),gid)?FfrtMarker::submission:FfrtMarker::none;
    if(name.compare(0,5,"P[sq_")==0) {
        const auto close=name.find("]|");uint64_t queue=0;
        if(close==std::string_view::npos||!ffrt_number(name.substr(5,close-5),queue))return FfrtMarker::none;
        return ffrt_number(name.substr(close+2),gid)?FfrtMarker::submission:FfrtMarker::none;
    }
    if(name.compare(0,4,"FFRT")==0) {
        const auto split=name.rfind('|');
        if(split!=std::string_view::npos&&split>4&&ffrt_number(name.substr(split+1),gid))return FfrtMarker::execution;
    }
    return FfrtMarker::none;
}
}
