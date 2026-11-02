#pragma once
#include "analysis_core.h"
#include <algorithm>
#include <map>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace perfsage::analysis {
// Statistical identity only. Raw Trace names, node/parent IDs and call trees
// remain authoritative evidence; a numeric variant is not a repeated node.
inline std::string function_load_key(std::string_view name) {
    const auto starts_with_ascii_casefold=[&](std::string_view prefix) {
        if(name.size()<prefix.size())return false;
        for(std::size_t i=0;i<prefix.size();++i) {
            const char c=name[i]>='A'&&name[i]<='Z'?char(name[i]-'A'+'a'):name[i];
            if(c!=prefix[i])return false;
        }
        return true;
    };
    if(starts_with_ascii_casefold("lcom/"))return "lcom";
    if(starts_with_ascii_casefold("lx/"))return "lx";
    const auto digit=[](char c){return c>='0'&&c<='9';};
    const auto hex=[&](char c){return digit(c)||(c>='a'&&c<='f')||(c>='A'&&c<='F');};
    std::string key;key.reserve(name.size());
    for(std::size_t i=0;i<name.size();) {
        const auto start=i;
        if((name[i]=='-'||name[i]=='+')&&i+1<name.size()&&digit(name[i+1]))++i;
        if(!digit(name[i])){key.append(name.substr(start,i-start+1));++i;continue;}
        if(name[i]=='0'&&i+2<name.size()&&(name[i+1]=='x'||name[i+1]=='X')&&hex(name[i+2])) {
            i+=2;while(i<name.size()&&hex(name[i]))++i;
        } else {
            while(i<name.size()&&digit(name[i]))++i;
            if(i+1<name.size()&&name[i]=='.'&&digit(name[i+1])) {
                ++i;while(i<name.size()&&digit(name[i]))++i;
            }
            if(i+1<name.size()&&(name[i]=='e'||name[i]=='E')) {
                auto end=i+1;if(name[end]=='+'||name[end]=='-')++end;
                if(end<name.size()&&digit(name[end])) {
                    i=end+1;while(i<name.size()&&digit(name[i]))++i;
                }
            }
        }
        key+="<number>";
    }
    return key;
}

inline const char* function_load_grouping(std::string_view key) {
    return key=="lcom"||key=="lx"?"case-insensitive-prefix/1":"ignore-numeric-values/1";
}

// Borrow this scratch for the whole decision call (including dependency
// traversal). Only statistical name codes change; ancestry and scheduler axes
// are passed unchanged to the existing exclusive-work kernel.
struct FunctionLoadGroups {
    std::vector<int64_t> calls,loads;
    std::vector<double> deltas;
    void apply(PerfsageFunctionScope& scope,const std::vector<std::string>& names) {
        if(names.size()!=scope.name_count)throw std::invalid_argument("function grouping name count mismatch");
        std::map<std::string,int64_t> first;
        std::vector<int64_t> aliases;aliases.reserve(names.size());bool changed=false;
        for(std::size_t i=0;i<names.size();++i) {
            const auto [at,inserted]=first.emplace(function_load_key(names[i]),int64_t(i));
            aliases.push_back(at->second);changed|=!inserted;
        }
        if(!changed)return;
        if(scope.call_count)calls.assign(scope.calls,scope.calls+scope.call_count*9);
        for(std::size_t i=6;i<calls.size();i+=9) {
            if(calls[i]<0||std::size_t(calls[i])>=aliases.size())throw std::invalid_argument("invalid function grouping name code");
            calls[i]=aliases[std::size_t(calls[i])];
        }
        deltas.assign(names.size()*2,0.);
        if(scope.abi_version==3)loads.assign(names.size()*6,0);
        for(std::size_t i=0;i<names.size();++i) {
            const auto target=std::size_t(aliases[i]);
            for(std::size_t j=0;j<2;++j)deltas[target*2+j]+=scope.deltas[i*2+j];
            if(scope.abi_version==3)for(std::size_t j=0;j<6;++j) {
                const auto n=scope.measured_loads[i*6+j];
                if(n<0||n>9007199254740991LL-loads[target*6+j])throw std::overflow_error("function grouping load outside exact range");
                loads[target*6+j]+=n;
            }
        }
        scope.calls=calls.empty()?nullptr:calls.data();scope.deltas=deltas.data();
        if(scope.abi_version==3)scope.measured_loads=loads.data();
    }
};
}
