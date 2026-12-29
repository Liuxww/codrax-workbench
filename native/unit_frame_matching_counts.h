#pragma once
#include "unit_operations.h"

namespace perfsage::unit::operation_analysis {
// Count retained target rows once, both in a single unit and after unit reduction.
// An excluded frame remains addressable in the report, outside the matching rate.
inline void summarize_frame_routes(V& document) {
    O routes{{"aligned",0},{"unmatched",0}},exclusions;
    I excluded=0;
    const auto& rows=document.at("rows").items();
    for(const auto& row:rows) {
        if(const auto reason=str(row,"comparison_exclusion");!reason.empty()) {
            auto& count=exclusions[reason];
            count=count.integer()+1;
            ++excluded;
            continue;
        }
        const auto route=str(row,"status")=="unmatched"?"unmatched":str(row,"matching_route");
        const auto found=routes.find(route);
        if(found!=routes.end())found->second=found->second.integer()+1;
    }
    if(excluded) {
        document["counts"]["unmatched"]=routes.at("unmatched");
        document["counts"]["excluded"]=excluded;
        document["comparison_exclusions"]=std::move(exclusions);
        document["excluded_frame_count"]=excluded;
        document["comparable_frame_count"]=I(rows.size())-excluded;
    }
    document["route_counts"]=std::move(routes);
}
}
