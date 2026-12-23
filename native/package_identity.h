#pragma once
#include <string_view>
#include <charconv>
#include <cstdint>
#include <string>
#include <map>

namespace perfsage::facts {
inline constexpr std::size_t package_comm_length=15;

inline bool package_label(std::string_view name) {
    return name!="<...>"&&name.find('.')!=std::string_view::npos;
}

// A private process has its own drawing identity. A package may witness
// the part before ':' but never substitutes for the complete process.
inline bool private_comm(std::string_view name) {
    return name.size()==package_comm_length&&name.find(':')!=name.npos;
}
inline bool process_label(std::string_view name) {
    const auto colon=name.find(':');
    const auto host=name.substr(0,colon);
    if(!package_label(host)||host.front()=='.'||host.back()=='.'||host.find("..")!=host.npos||
       host.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")!=host.npos)return false;
    if(colon==name.npos)return true;
    const auto child=name.substr(colon+1);
    return !child.empty()&&child.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")==child.npos;
}

inline bool matches_package_comm_suffix(std::string_view comm,std::string_view package) {
    return comm.size()==package_comm_length&&package.size()>package_comm_length&&
        (package.find(':')==package.npos||(private_comm(comm)&&process_label(package)))&&
        package.substr(package.size()-package_comm_length)==comm;
}

inline bool same_application(std::string_view a,std::string_view b) {
    return a==b||matches_package_comm_suffix(a,b)||matches_package_comm_suffix(b,a);
}

// Only a declaration can cover a child. Comparing two drawing producers
// always uses same_application, preserving the private process segment.
inline bool declared_owner(std::string_view declared,std::string_view producer) {
    return same_application(declared,producer)||
        (producer.size()>declared.size()+1&&producer[declared.size()]==':'&&
         producer.substr(0,declared.size())==declared&&process_label(producer));
}

inline std::string_view launch_package(std::string_view s) {
    const bool process=s.substr(0,13)=="startProcess:";
    if(process)s.remove_prefix(13);
    else if(s.substr(0,10)=="launching:")s.remove_prefix(10);
    else return {};
    const auto start=s.find_first_not_of(" \t");
    if(start==s.npos)return {};
    s.remove_prefix(start);
    const auto name=s.substr(0,s.find_first_of(" \t"));
    return (process||name.find(':')==name.npos)&&process_label(name)?name:std::string_view{};
}

// AOSP's broadcast title identifies the caller, not the emitting service.
// Retain only the checked process token, never the broadcast contents.
inline std::string_view broadcast_process(std::string_view s,std::int64_t& subject) {
    constexpr std::string_view queued="Broadcast in queue from ",sent="Broadcast dispatched from ";
    if(s.substr(0,queued.size())==queued)s.remove_prefix(queued.size());
    else if(s.substr(0,sent.size())==sent)s.remove_prefix(sent.size());
    else return {};
    const auto open=s.find(" (");
    if(open==s.npos)return {};
    const auto host=s.substr(0,open);
    s.remove_prefix(open+2);
    const auto colon=s.find(':');
    if(!colon||colon==s.npos)return {};
    std::int64_t pid=0;
    const auto parsed=std::from_chars(s.data(),s.data()+colon,pid);
    if(parsed.ec!=std::errc{}||parsed.ptr!=s.data()+colon||pid<=0)return {};
    s.remove_prefix(colon+1);
    const auto slash=s.find('/');
    if(slash==s.npos||s.find(')',slash)==s.npos||s.find(')',slash)==slash+1)return {};
    const auto name=s.substr(0,slash);
    if(name.find(':')!=host.size()||name.substr(0,host.size())!=host||!process_label(name))return {};
    subject=pid;
    return name;
}

inline std::string_view icon_package(std::string_view marker) {
    constexpr std::string_view prefix="H:[Window]startSceneFromIcon bundleName:";
    if(marker.substr(0,prefix.size())!=prefix)return {};
    marker.remove_prefix(prefix.size());
    const auto start=marker.find_first_not_of(" \t");
    if(start==marker.npos)return {};
    marker.remove_prefix(start);
    const auto name=marker.substr(0,marker.find_first_of(" \t,|"));
    return name.find(':')==name.npos&&process_label(name)?name:std::string_view{};
}

// One evidence window and platform at a time. A collision is sticky, including
// when a complete 15-byte package is itself another package's comm.
struct PackageIndex {
    std::map<std::string,std::string,std::less<>> suffixes;
    void add(std::string_view package) {
        if(package.size()<package_comm_length||!process_label(package))return;
        if(package.find(':')!=package.npos&&!private_comm(package.substr(package.size()-package_comm_length)))return;
        auto [it,ok]=suffixes.try_emplace(std::string(package.substr(package.size()-package_comm_length)),package);
        if(!ok&&it->second!=package)it->second.clear();
    }
    // Only the current operation/platform may supply a host. Require a
    // visible namespace and verify the entire comm, including the child.
    void witness(std::string_view comm,std::string_view name) {
        if(!private_comm(comm)){add(name);return;}
        if(name.empty()||name==comm||!process_label(name))return;
        if(name.find(':')!=name.npos){
            if(matches_package_comm_suffix(comm,name))add(name);
            return;
        }
        const auto colon=comm.find(':');
        const auto tail=comm.substr(0,colon);
        if(tail.find('.')==tail.npos||tail.back()=='.'||name.size()<=tail.size()||
           name.substr(name.size()-tail.size())!=tail)return;
        add(std::string(name)+std::string(comm.substr(colon)));
    }
    // Empty means ambiguous. An unmatched name stays verbatim.
    std::string resolve(const std::string& name) const {
        if(name.size()!=package_comm_length)return name;
        auto it=suffixes.find(name);
        return it==suffixes.end()?name:it->second;
    }
};
}
