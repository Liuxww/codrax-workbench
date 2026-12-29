#pragma once
#include <string>
#include <string_view>
#include <utility>

namespace perfsage::unit::operation_analysis {
// Match str.rstrip() for UTF-8 catalogue labels. Preserve leading and
// embedded whitespace, including line breaks within a multi-step label.
inline std::string normalized_operation_name(std::string name) {
    constexpr std::string_view spaces=u8"\u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005"
        u8"\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000";
    while(!name.empty()) {
        const auto end=name.find_last_not_of(" \t\n\r\f\v\x1c\x1d\x1e\x1f");
        name.resize(end+1);
        if(name.empty()||static_cast<unsigned char>(name.back())<128)break;
        auto start=end;
        while(start&&(name[start]&0xc0)==0x80)--start;
        if(spaces.find(std::string_view(name).substr(start))==std::string_view::npos)break;
        name.resize(start);
    }
    return name;
}

// Keep catalogue labels intact. Only a leading step number followed by
// the enumeration comma is presentation metadata in an action comparison.
inline std::string operation_action_name(std::string name) {
    name=normalized_operation_name(std::move(name));
    constexpr std::string_view separator=u8"、";
    const auto n=name.find_first_not_of("0123456789");
    if(n&&n!=name.npos&&name.compare(n,separator.size(),separator)==0) {
        const auto action=name.find_first_not_of(" \t",n+separator.size());
        if(action!=name.npos)name.erase(0,action);
    }
    return name;
}
}
