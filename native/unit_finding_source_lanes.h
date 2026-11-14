#pragma once
#include "analysis_unit_contract.h"
#include "unit_source_lanes.h"
#include <algorithm>
#include <map>
#include <stdexcept>

namespace perfsage::unit {
// Scheduling only. Rows keep their positions; no evidence copies or spill
// files. One lane owns each source and futures drain before owners can die.
template<class SourceKey,class Work>
void for_finding_sources(std::size_t count,const ControlView& control,SourceKey source_key,Work work) {
    const auto check=[&] {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("completed frame work cancelled");
    };
    if(control.workers<=1) {
        for(std::size_t i=0;i<count;++i){check();work(i);}
        return;
    }
    std::map<std::string,std::size_t> positions;
    std::vector<std::vector<std::size_t>> lanes;
    for(std::size_t i=0;i<count;++i) {
        check();const auto found=positions.emplace(source_key(i),lanes.size());
        if(found.second)lanes.emplace_back();
        lanes[found.first->second].push_back(i);
    }
    struct Resource {std::string read,write;std::uintmax_t bytes=0;bool independent=true;};
    const auto workers=std::max(std::size_t(1),std::min({control.workers,lanes.size(),std::size_t(8)}));
    load_source_lanes(lanes.size(),workers,0,
        [](std::size_t lane){return Resource{std::to_string(lane),{},0,true};},
        [&](std::size_t lane){for(const auto i:lanes[lane]){check();work(i);}return true;},
        [](std::size_t,bool){},check,lanes.size());
}
}
