#include "kernel_api.h"
#include <string_view>
#include <string>
#include <unordered_map>
#include <new>

// Last valid scheduler comm per requested exact PID token. Return byte offsets
// into the borrowed block, never names copied across the ABI or retained state.
PERFSAGE_KERNEL int perfsage_thread_names(const char* data,std::size_t bytes,
    const char* const* tokens,std::size_t count,std::int64_t* output) {
    try {
        std::unordered_map<std::string,std::size_t> remaining;
        for (std::size_t i=0;i<count;++i) {remaining.emplace(tokens[i],i);output[i*2]=-1;output[i*2+1]=-1;}
        std::string_view block(data,bytes);std::size_t cursor=bytes;
        while (cursor && !remaining.empty()) {
            const auto p=block.rfind("_pid=",cursor-1);
            if (p==std::string_view::npos) break;
            cursor=p;
            if (p<4) continue;
            const auto role=block.substr(p-4,4);
            if (role!="prev" && role!="next") continue;
            auto end=p+5;
            if (end<bytes && block[end]=='-') ++end;
            while (end<bytes && block[end]>='0' && block[end]<='9') ++end;
            const auto found=remaining.find(std::string(block.substr(p+5,end-p-5)));
            if (found==remaining.end()) continue;
            const auto newline=block.rfind('\n',p-4);
            const auto line=newline==std::string_view::npos ? 0:newline+1;
            const auto marker=role=="prev" ? "prev_comm=":"next_comm=";
            const auto comm=block.rfind(marker,p-4);
            if (comm==std::string_view::npos || comm<line) continue;
            auto a=comm+10,b=p-4;
            auto space=[](char c){return c==' ' || c=='\t' || c=='\r' || c=='\n' || c=='\f' || c=='\v';};
            while (a<b && space(block[a])) ++a;
            while (b>a && space(block[b-1])) --b;
            if (a==b || block.substr(a,b-a)=="<...>") continue;
            output[found->second*2]=static_cast<std::int64_t>(a);
            output[found->second*2+1]=static_cast<std::int64_t>(b);
            remaining.erase(found);
        }
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}
