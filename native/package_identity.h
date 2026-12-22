#pragma once
#include <string_view>
#include <string>
#include <map>

namespace perfsage::facts {
inline constexpr std::size_t package_comm_length=15;

inline bool package_label(std::string_view name) {
    return name!="<...>"&&name.find('.')!=std::string_view::npos;
}

inline bool matches_package_comm_suffix(std::string_view comm,std::string_view package) {
    return comm.size()==package_comm_length&&package.size()>package_comm_length&&
        package.find(':')==package.npos&&
        package.substr(package.size()-package_comm_length)==comm;
}

inline bool same_application(std::string_view a,std::string_view b) {
    return a==b||matches_package_comm_suffix(a,b)||matches_package_comm_suffix(b,a);
}

inline std::string_view launch_package(std::string_view s) {
    if(s.substr(0,13)=="startProcess:")s.remove_prefix(13);
    else if(s.substr(0,10)=="launching:")s.remove_prefix(10);
    else return {};
    const auto start=s.find_first_not_of(" \t");
    if(start==s.npos)return {};
    s.remove_prefix(start);
    const auto name=s.substr(0,s.find_first_of(" \t"));
    return package_label(name)&&name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")==name.npos?name:std::string_view{};
}

// One evidence window and platform at a time. A collision is sticky, including
// when a complete 15-byte package is itself another package's comm.
struct PackageIndex {
    std::map<std::string,std::string,std::less<>> suffixes;
    void add(std::string_view package) {
        if(package.size()<package_comm_length||!package_label(package)||
           package.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")!=package.npos||
           package.front()=='.'||package.back()=='.'||package.find("..")!=package.npos)return;
        auto [it,ok]=suffixes.try_emplace(std::string(package.substr(package.size()-package_comm_length)),package);
        if(!ok&&it->second!=package)it->second.clear();
    }
    // Empty means ambiguous. An unmatched name stays verbatim.
    std::string resolve(const std::string& name) const {
        if(name.size()!=package_comm_length)return name;
        auto it=suffixes.find(name);
        return it==suffixes.end()?name:it->second;
    }
};
}
