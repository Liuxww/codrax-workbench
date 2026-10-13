#include "kernel_api.h"
#include <algorithm>
#include <new>
#include <utility>
#include <vector>

namespace {
struct LastPointIndex {
    std::vector<std::pair<std::int64_t,std::int64_t>> points;
    explicit LastPointIndex(const std::int64_t* stamps,std::size_t count) {
        points.reserve(count);
        for (std::size_t i=0;i<count;++i) points.emplace_back(stamps[i],static_cast<std::int64_t>(i));
        std::sort(points.begin(),points.end());
        for (std::size_t i=1;i<count;++i) points[i].second=std::max(points[i].second,points[i-1].second);
    }
};
}
PERFSAGE_KERNEL int perfsage_last_point_create(const std::int64_t* stamps,std::size_t count,void** output) {
    if (!output || (count && !stamps)) return 2;
    *output=nullptr;
    try {*output=new LastPointIndex(stamps,count);return 0;} catch (const std::bad_alloc&) {return 4;}
}
PERFSAGE_KERNEL void perfsage_last_point_free(void* handle) { delete static_cast<LastPointIndex*>(handle); }
PERFSAGE_KERNEL std::int64_t perfsage_last_point_query(const void* handle,std::int64_t stamp) {
    if (!handle) return -1;
    const auto& points=static_cast<const LastPointIndex*>(handle)->points;
    const auto right=std::upper_bound(points.begin(),points.end(),stamp,
        [](std::int64_t value,const auto& row) {return value<row.first;});
    return right==points.begin() ? -1:(right-1)->second;
}
