#pragma once
#include <string_view>

namespace perfsage {
// Only the interface/code form identifies a transaction. The code is not a
// method name, and the interface does not identify the serving process.
inline std::string_view transaction_object(std::string_view name) {
    const auto code=name.rfind(':');
    if(name.substr(0,9)!="transact["||name.back()!=']'||code==name.npos||
       code<=9||code+2>=name.size())return {};
    for(auto c:name.substr(code+1,name.size()-code-2))if(c<'0'||c>'9')return {};
    return name.substr(9,name.size()-10);
}
inline std::string_view animation_driver(std::string_view name) {
    constexpr std::string_view prefix="animation#action:";
    if(name.substr(0,prefix.size())!=prefix)return {};
    name.remove_prefix(prefix.size());
    return name.substr(0,name.find('@'));
}
}
