#include "pair_admission.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <numeric>
#include <vector>

PERFSAGE_KERNEL int perfsage_pair_measurement_deltas(const int64_t* rows,size_t count,
        const int64_t* ranges,size_t range_count,int64_t* differences,int64_t* order) try {
    if ((count&&(!rows||!differences||!order)) || (range_count&&!ranges) ||
        count>SIZE_MAX/8 || range_count>SIZE_MAX/2) return 2;
    const auto low=std::numeric_limits<int64_t>::min(),high=std::numeric_limits<int64_t>::max();
    std::vector<int64_t> values(count*4),indices(count);
    std::iota(indices.begin(),indices.end(),int64_t(0));
    for(size_t i=0;i<count;++i) for(size_t axis=0;axis<4;++axis) {
        const auto a=rows[i*8+axis],b=rows[i*8+4+axis];
        if ((b>0&&a<low+b)||(b<0&&a>high+b)) return 2;
        values[i*4+axis]=a-b;
    }
    size_t previous=0;
    for(size_t i=0;i<range_count;++i) {
        const auto start=ranges[i*2],size=ranges[i*2+1];
        if(start<0||size<0||static_cast<uint64_t>(start)>count ||
            static_cast<uint64_t>(size)>count-static_cast<size_t>(start) ||
            static_cast<size_t>(start)<previous) return 2;
        previous=static_cast<size_t>(start)+static_cast<size_t>(size);
        auto first=indices.begin()+start,last=first+size;
        std::stable_sort(first,last,[&](int64_t a,int64_t b) {
            return std::max(values[a*4+1],values[a*4+2])>
                   std::max(values[b*4+1],values[b*4+2]);
        });
    }
    if(count) {
        std::copy(values.begin(),values.end(),differences);
        std::copy(indices.begin(),indices.end(),order);
    }
    return 0;
} catch (...) {return 4;}

// Input rows contain only frame headers, never function/resource facts:
// durations, coverage extents, unknown durations, identity flags, two state axes.
// Output is the existing pair plan followed by its impact threshold.
PERFSAGE_KERNEL int perfsage_plan_pairs(const int64_t* rows,size_t count,
        double minimum_ms,double minimum_ratio,int64_t* output) try {
    constexpr int64_t limit=9007199254740991LL;
    if ((count&&(!rows||!output)) || count>SIZE_MAX/18 || count>SIZE_MAX/13 ||
            !std::isfinite(minimum_ms) || !std::isfinite(minimum_ratio)) return 2;
    const double floor=minimum_ms*1e6;
    if (!std::isfinite(floor) || std::abs(floor)>limit) return 2;
    // Validate every sibling before publishing any plan.
    for (size_t k=0;k<count;++k) {
        const auto* row=rows+k*18;
        for (size_t i=0;i<18;++i) if (row[i]<0 || row[i]>limit) return 2;
        int64_t known[2]={0,0};
        for (size_t side=0;side<2;++side) for (size_t i=0;i<5;++i) {
            if (row[8+side*5+i]>limit-known[side]) return 2;
            known[side]+=row[8+side*5+i];
        }
        const double proportional=static_cast<double>(std::max<int64_t>(0,row[0]-row[1]))*minimum_ratio;
        if (!std::isfinite(proportional) || std::abs(proportional)>limit) return 2;
    }
    for (size_t k=0;k<count;++k) {
        const auto* row=rows+k*18;auto* out=output+k*13;
        const auto delta=row[0]-row[1];
        const auto threshold=std::max({int64_t(1),static_cast<int64_t>(floor),
            static_cast<int64_t>(static_cast<double>(std::max<int64_t>(0,delta))*minimum_ratio)});
        std::array<int64_t,5> increases{},order{{0,1,2,3,4}};
        int64_t known[2]={0,0};
        for (size_t i=0;i<5;++i) {
            increases[i]=row[8+i]-row[13+i];
            known[0]+=row[8+i];known[1]+=row[13+i];
        }
        std::stable_sort(order.begin(),order.end(),[&](int64_t a,int64_t b){
            return increases[static_cast<size_t>(a)]>increases[static_cast<size_t>(b)];});
        const auto covered=[&](size_t side) {
            return row[2+side]>0 && known[side]>=static_cast<double>(row[2+side])*.95 &&
                row[4+side]<=static_cast<double>(row[2+side])*.05;
        };
        std::fill(out,out+13,int64_t(-1));
        out[0]=row[6]?1:row[7]?2:delta<threshold?(delta<=0?3:4):
            (!covered(0)||!covered(1))?5:0;
        out[1]=0;out[12]=threshold;
        std::copy(order.begin(),order.end(),out+2);
        for (auto state:order) if (increases[static_cast<size_t>(state)]>=threshold)
            out[7+out[1]++]=state;
    }
    return 0;
} catch (...) {return 4;}
