#pragma once
#include "hitrace_name.h"
#include <cctype>
#include <string_view>

namespace perfsage::unit {
// Conservative rejection only. The original regex remains the authority for
// envelopes, whitespace, word boundaries, numbers and incomplete markers.
inline bool maybe_marker_prefix(std::string_view name,std::string_view prefix) {
    while(!name.empty()&&std::isspace(static_cast<unsigned char>(name.front())))name.remove_prefix(1);
    if(name.size()>=2&&(name[0]=='H'||name[0]=='h')&&name[1]==':')name.remove_prefix(2);
    for(std::size_t i=0;i<prefix.size();++i) {
        if(i>=name.size())return false;
        const auto byte=static_cast<unsigned char>(name[i]);
        // Leave locale-specific non-ASCII folding to the existing regex.
        if(byte>=128)return true;
        const auto folded=byte>='A'&&byte<='Z'?byte+('a'-'A'):byte;
        if(folded!=static_cast<unsigned char>(prefix[i]))return false;
    }
    return true;
}
inline bool maybe_frame_marker(std::string_view raw,std::string_view prefix) {
    return maybe_marker_prefix(perfsage::hitrace_name(raw),prefix);
}
inline bool maybe_raw_aosp_frame(std::string_view name) {
    return maybe_marker_prefix(name,"doframe")||maybe_marker_prefix(name,"choreographer#doframe")||
        maybe_marker_prefix(name,"choreographer.doframe");
}
inline bool maybe_aosp_frame(std::string_view name) {
    return maybe_frame_marker(name,"doframe")||maybe_frame_marker(name,"choreographer#doframe")||
        maybe_frame_marker(name,"choreographer.doframe");
}
}
