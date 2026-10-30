#include "kernel_api.h"
#include <algorithm>
#include <limits>
#include <new>
#include <vector>

PERFSAGE_KERNEL int perfsage_function_paths(const std::int64_t* parents,const std::int64_t* identities,
    std::size_t count,std::int64_t* offsets,std::int64_t** output,std::size_t* size) {
    if (!offsets || !output || !size || (count && (!parents || !identities))) return 2;
    *output=nullptr;*size=0;
    for (std::size_t i=0;i<count;++i)
        if (parents[i]<-1 || parents[i]>=static_cast<std::int64_t>(count) || identities[i]<0 ||
                identities[i]>=static_cast<std::int64_t>(count)) return 2;
    try {
        std::vector<std::size_t> seen(count,0);
        std::vector<std::int64_t> nodes,path;offsets[0]=0;
        for (std::size_t i=0;i<count;++i) {
            path.clear();auto current=static_cast<std::int64_t>(i);
            while (current>=0 && seen[identities[current]]!=i+1) {
                seen[identities[current]]=i+1;path.push_back(current);current=parents[current];
            }
            if (path.size()>static_cast<std::size_t>(std::numeric_limits<std::int64_t>::max())-nodes.size()) return 4;
            nodes.insert(nodes.end(),path.rbegin(),path.rend());
            offsets[i+1]=static_cast<std::int64_t>(nodes.size());
        }
        if (!nodes.empty()) {
            auto* result=new std::int64_t[nodes.size()];
            std::copy(nodes.begin(),nodes.end(),result);*output=result;*size=nodes.size();
        }
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}
PERFSAGE_KERNEL void perfsage_function_paths_free(std::int64_t* rows) { delete[] rows; }
