#include "kernel_api.h"
#include <algorithm>
#include <new>
#include <utility>
#include <vector>

namespace {
struct LastPointIndex {
    std::vector<std::pair<std::int64_t,std::int64_t>> points;
    std::vector<std::int64_t> maximum;
    explicit LastPointIndex(const std::int64_t* stamps,std::size_t count) {
        points.reserve(count);
        for (std::size_t i=0;i<count;++i) points.emplace_back(stamps[i],static_cast<std::int64_t>(i));
        std::sort(points.begin(),points.end());
        maximum.reserve(count);
        for (const auto& row:points)
            maximum.push_back(maximum.empty()?row.second:std::max(row.second,maximum.back()));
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
    const auto& index=*static_cast<const LastPointIndex*>(handle);
    const auto& points=index.points;
    const auto right=std::upper_bound(points.begin(),points.end(),stamp,
        [](std::int64_t value,const auto& row) {return value<row.first;});
    return right==points.begin() ? -1:index.maximum[static_cast<std::size_t>(right-points.begin()-1)];
}
// Range selection and carry-forward share one immutable timestamp registration.
// Return original row positions, not timestamp order; duplicate points survive.
PERFSAGE_KERNEL int perfsage_point_range_query(const void* handle,std::int64_t start,
    std::int64_t end,std::int64_t* output,std::size_t capacity,std::size_t* count) {
    if (!handle || !count || (capacity && !output)) return 2;
    const auto& points=static_cast<const LastPointIndex*>(handle)->points;
    const auto compare=[](const auto& row,std::int64_t value){return row.first<value;};
    const auto left=std::lower_bound(points.begin(),points.end(),start,compare);
    const auto right=std::lower_bound(points.begin(),points.end(),end,compare);
    *count=start<end?static_cast<std::size_t>(right-left):0;
    if (*count>capacity) return 2;
    if (!*count) return 0;
    std::size_t position=0;
    for (auto row=left;row!=right;++row) output[position++]=row->second;
    std::sort(output,output+*count);
    return 0;
}
