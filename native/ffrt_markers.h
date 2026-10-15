#pragma once
#include <charconv>
#include <cstdint>
#include <string_view>
namespace perfsage {
enum class FfrtMarker {none,submission,execution,wake};
inline bool ffrt_number(std::string_view text,uint64_t& value) {
    if(text.empty()||text.front()<'0'||text.front()>'9')return false;
    const auto result=std::from_chars(text.data(),text.data()+text.size(),value);
    return result.ec==std::errc{}&&result.ptr==text.data()+text.size();
}
inline FfrtMarker ffrt_marker(std::string_view name,uint64_t& gid) {
    if(name.compare(0,2,"H:")==0)name.remove_prefix(2);
    if(name.compare(0,5,"FFWK|")==0)
        return ffrt_number(name.substr(5),gid)?FfrtMarker::wake:FfrtMarker::none;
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
