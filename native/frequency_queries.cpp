#include "kernel_api.h"
#include <algorithm>
#include <vector>
#include <unordered_map>
#include <limits>
#include <new>
#include <cmath>
#include <numeric>
#include <array>
#include <memory>

namespace {
struct FrequencyTimeline {
    std::vector<std::int64_t> times;
    std::vector<std::array<std::int64_t,3>> axes;
};
struct FrequencyTimelineResult {
    std::vector<std::int64_t> points,intervals;
};
}
PERFSAGE_KERNEL int perfsage_frequency_timeline_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_frequency_timeline_create(const std::int64_t* times,std::size_t count,
    const std::int64_t* axes,std::size_t axis_count,void** output) try {
    if (!output) return 2;*output=nullptr;
    if ((count&&!times) || (axis_count&&!axes) || axis_count>std::numeric_limits<std::size_t>::max()/3) return 2;
    constexpr std::int64_t limit=9007199254740991LL;
    for (std::size_t i=0;i<count;++i) if (times[i]<-limit || times[i]>limit) return 2;
    auto context=std::make_unique<FrequencyTimeline>();
    if (count) context->times.assign(times,times+count);
    for (std::size_t i=0;i<axis_count;++i) {
        const auto* row=axes+i*3;
        if (row[0]<0 || row[1]<0 || row[2]<0 || row[2]>1 ||
            static_cast<std::uint64_t>(row[0])>count ||
            static_cast<std::uint64_t>(row[1])>count-static_cast<std::size_t>(row[0])) return 2;
        if (row[1] && !std::is_sorted(times+row[0],times+row[0]+row[1])) return 2;
        context->axes.push_back({row[0],row[1],row[2]});
    }
    *output=context.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_frequency_timeline_query(const void* handle,const std::int64_t* windows,
    std::size_t count,void** output) try {
    if (!output) return 2;*output=nullptr;
    if (!handle || (count&&!windows) || count>std::numeric_limits<std::size_t>::max()/2) return 2;
    constexpr std::int64_t limit=9007199254740991LL;
    for (std::size_t i=0;i<count;++i)
        if (windows[i*2]<-limit || windows[i*2+1]>limit || windows[i*2+1]<windows[i*2]) return 2;
    const auto& context=*static_cast<const FrequencyTimeline*>(handle);
    auto result=std::make_unique<FrequencyTimelineResult>();
    for (std::size_t local=0;local<count;++local) {
        const auto a=windows[local*2],b=windows[local*2+1];
        if (b<=a) continue;
        for (std::size_t axis=0;axis<context.axes.size();++axis) {
            const auto& row=context.axes[axis];if (!row[1]) continue;
            const auto first=context.times.begin()+row[0],last=first+row[1];
            const auto lo=std::lower_bound(first,last,a),hi=std::lower_bound(first,last,b);
            if (!row[2]) for (auto point=lo;point!=hi;++point)
                result->points.insert(result->points.end(),{static_cast<std::int64_t>(local),
                    static_cast<std::int64_t>(axis),static_cast<std::int64_t>(point-first)});
            const auto after=std::upper_bound(first,last,a);
            auto point=after==first?after:after-1;
            for (;point<hi;++point) {
                const auto left=std::max(a,*point),right=point+1<hi?*(point+1):b;
                if (right>left) result->intervals.insert(result->intervals.end(),{
                    static_cast<std::int64_t>(local),static_cast<std::int64_t>(axis),
                    static_cast<std::int64_t>(point-first),left,right,*point<a?1:0});
            }
        }
    }
    *output=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_frequency_timeline_view(const void* handle,std::int64_t kind,
    const std::int64_t** data,std::size_t* count) {
    if (!handle || !data || !count || kind<0 || kind>1) return 2;
    const auto& result=*static_cast<const FrequencyTimelineResult*>(handle);
    const auto& rows=kind?result.intervals:result.points;*data=rows.data();*count=rows.size();return 0;
}
PERFSAGE_KERNEL void perfsage_frequency_timeline_free(void* handle) {delete static_cast<FrequencyTimeline*>(handle);}
PERFSAGE_KERNEL void perfsage_frequency_timeline_result_free(void* handle) {delete static_cast<FrequencyTimelineResult*>(handle);}

PERFSAGE_KERNEL int perfsage_frequency_summary_abi() {return 1;}
// Axes: original offset, count, weighted (0 ordinary / 1 duration-weighted).
// Return original indices, not converted values, so labels and scalar types
// remain owned by the application. Validate the complete batch before output.
PERFSAGE_KERNEL int perfsage_frequency_summaries(const double* values,const std::int64_t* weights,
    std::size_t value_count,const std::int64_t* axes,std::size_t axis_count,std::int64_t* output) try {
    constexpr std::int64_t limit=9007199254740991LL;
    if ((value_count && (!values || !weights)) || (axis_count && (!axes || !output)) ||
        axis_count>std::numeric_limits<std::size_t>::max()/3) return 2;
    for (std::size_t i=0;i<value_count;++i)
        if (!std::isfinite(values[i]) || weights[i]<0 || weights[i]>limit) return 2;
    std::vector<std::int64_t> totals(axis_count,0);
    for (std::size_t i=0;i<axis_count;++i) {
        const auto* row=axes+i*3;
        if (row[0]<0 || row[1]<0 || row[2]<0 || row[2]>1 ||
            static_cast<std::uint64_t>(row[0])>value_count ||
            static_cast<std::uint64_t>(row[1])>value_count-static_cast<std::size_t>(row[0])) return 2;
        if (row[2]) for (std::size_t j=0;j<static_cast<std::size_t>(row[1]);++j) {
            const auto weight=weights[static_cast<std::size_t>(row[0])+j];
            if (weight>limit-totals[i]) return 2;
            totals[i]+=weight;
        }
    }
    std::vector<std::int64_t> indices(axis_count*2,-1);
    std::vector<std::size_t> order;
    for (std::size_t i=0;i<axis_count;++i) {
        const auto* row=axes+i*3;const auto count=static_cast<std::size_t>(row[1]);
        if (!count || (row[2] && !totals[i])) continue;
        order.resize(count);std::iota(order.begin(),order.end(),static_cast<std::size_t>(row[0]));
        const auto less=[&](auto a,auto b) {
            if (values[a]!=values[b]) return values[a]<values[b];
            if (row[2] && weights[a]!=weights[b]) return weights[a]<weights[b];
            return a<b;
        };
        if (!row[2]) {
            const auto mid=count/2;
            std::nth_element(order.begin(),order.begin()+mid,order.end(),less);
            indices[i*2+1]=static_cast<std::int64_t>(order[mid]);
            indices[i*2]=count%2?indices[i*2+1]:static_cast<std::int64_t>(
                *std::max_element(order.begin(),order.begin()+mid,less));
        } else {
            // Selection plus partition weight sums: expected linear work,
            // without constructing or fully sorting frequency-duration rows.
            auto target=(totals[i]+1)/2;std::size_t lo=0,hi=count;
            while (lo<hi) {
                const auto mid=lo+(hi-lo)/2;
                std::nth_element(order.begin()+lo,order.begin()+mid,order.begin()+hi,less);
                std::int64_t before=0;
                for (std::size_t j=lo;j<mid;++j) before+=weights[order[j]];
                if (before>=target) hi=mid;
                else if (before+weights[order[mid]]>=target) {
                    indices[i*2]=indices[i*2+1]=static_cast<std::int64_t>(order[mid]);break;
                } else {target-=before+weights[order[mid]];lo=mid+1;}
            }
        }
    }
    if (axis_count) std::copy(indices.begin(),indices.end(),output);
    return 0;
} catch (...) {return 4;}

namespace {
// The saving is the estimated quantity. Keep the remainder in the
// optimized duration so that the two add up to the measured coverage.
double optimized_ns(std::int64_t covered,double estimate) {
    return covered-std::trunc((covered-estimate)/1000)*1000;
}
struct FrequencyGroup {std::vector<std::size_t> original,sorted;bool indexed=false;};
class FrequencyIndex {
    const std::int64_t* bounds_;const double* values_;double reference_;
    std::unordered_map<std::int64_t,FrequencyGroup> groups_;
    std::vector<std::size_t> selected_;
public:
    FrequencyIndex(const std::int64_t* bounds,const std::int64_t* cpu,const double* values,
                   std::size_t count,double reference):bounds_(bounds),values_(values),reference_(reference) {
        for (std::size_t j=0;j<count;++j) groups_[cpu[j]].original.push_back(j);
        for (auto& item:groups_) {
            auto& group=item.second;group.sorted=group.original;
            std::stable_sort(group.sorted.begin(),group.sorted.end(),[&](auto a,auto b){return bounds_[a*2]<bounds_[b*2];});
            group.indexed=group.sorted.size()>=8;
            for (std::size_t j=1;j<group.sorted.size();++j)
                if (bounds_[group.sorted[j-1]*2+1]>bounds_[group.sorted[j]*2]) group.indexed=false;
        }
    }
    int accumulate(std::int64_t a,std::int64_t b,std::int64_t cpu,double& optimized,std::int64_t& covered) {
        const auto found=groups_.find(cpu);if (found==groups_.end()) return 0;
        const auto& group=found->second;selected_.clear();
        if (group.indexed) {
            const auto lo=std::upper_bound(group.sorted.begin(),group.sorted.end(),a,
                [&](auto stamp,auto index){return stamp<bounds_[index*2+1];});
            const auto hi=std::lower_bound(group.sorted.begin(),group.sorted.end(),b,
                [&](auto index,auto stamp){return bounds_[index*2]<stamp;});
            if (lo<hi) selected_.assign(lo,hi);
            std::sort(selected_.begin(),selected_.end());
        } else selected_=group.original;
        for (const auto j:selected_) {
            const auto duration=std::max<std::int64_t>(0,std::min(b,bounds_[j*2+1])-std::max(a,bounds_[j*2]));
            if (!duration) continue;
            if (duration>std::numeric_limits<std::int64_t>::max()-covered) return 2;
            covered+=duration;
            optimized+=duration*std::min(std::max(values_[j]/reference_,0.0),1.0);
        }
        return 0;
    }
};
}

PERFSAGE_KERNEL int perfsage_running_supply(
    const std::int64_t* runs,const std::int64_t* run_cpu,std::size_t n,
    const std::int64_t* frequencies,const std::int64_t* cpu,const double* values,
    std::size_t m,double reference,double* optimized,std::int64_t* covered) {
    try {
        FrequencyIndex index(frequencies,cpu,values,m,reference);
        *optimized=0;*covered=0;
        for (std::size_t i=0;i<n;++i) {
            const auto code=index.accumulate(runs[i*2],runs[i*2+1],run_cpu[i],*optimized,*covered);
            if (code) return code;
        }
        *optimized=optimized_ns(*covered,*optimized);
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

// Clip lazily: no state-by-window matrix and no replicated Trace rows. Sorted
// candidates are restored to original window order before floating summation.
PERFSAGE_KERNEL int perfsage_competitor_supply_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_competitor_supplies(
    const std::int64_t* runs,const std::int64_t* run_cpu,std::size_t n,
    const std::int64_t* axes,std::size_t axis_count,
    const std::int64_t* windows,std::size_t w,const std::int64_t* frequencies,
    const std::int64_t* cpu,const double* values,std::size_t m,double reference,
    double* optimized,std::int64_t* covered,int* statuses) {
    try {
        constexpr std::int64_t limit=std::numeric_limits<std::int64_t>::max();
        if ((n&&(!runs||!run_cpu)) || (w&&!windows) || (m&&(!frequencies||!cpu||!values)) ||
            (axis_count&&(!axes||!optimized||!covered||!statuses)) ||
            n>std::numeric_limits<std::size_t>::max()/2 || w>std::numeric_limits<std::size_t>::max()/2 ||
            m>std::numeric_limits<std::size_t>::max()/2 || axis_count>std::numeric_limits<std::size_t>::max()/2 ||
            !std::isfinite(reference) || reference<=0) return 2;
        for (std::size_t i=0;i<n;++i)
            if (runs[i*2]<0 || runs[i*2+1]<=runs[i*2] || runs[i*2+1]>limit) return 2;
        for (std::size_t i=0;i<w;++i)
            if (windows[i*2]<0 || windows[i*2+1]<windows[i*2] || windows[i*2+1]>limit) return 2;
        for (std::size_t i=0;i<m;++i)
            if (frequencies[i*2]<0 || frequencies[i*2+1]<=frequencies[i*2] ||
                frequencies[i*2+1]>limit || !std::isfinite(values[i])) return 2;
        for (std::size_t i=0;i<axis_count;++i)
            if (axes[i*2]<0 || axes[i*2+1]<0 || static_cast<std::uint64_t>(axes[i*2])>n ||
                static_cast<std::uint64_t>(axes[i*2+1])>n-static_cast<std::size_t>(axes[i*2])) return 2;
        FrequencyIndex index(frequencies,cpu,values,m,reference);
        std::vector<std::size_t> ordered(w),selected;std::vector<std::int64_t> ends(w);
        for (std::size_t j=0;j<w;++j) ordered[j]=j;
        std::stable_sort(ordered.begin(),ordered.end(),[&](auto a,auto b){return windows[a*2]<windows[b*2];});
        for (std::size_t j=0;j<w;++j)
            ends[j]=j?std::max(ends[j-1],windows[ordered[j]*2+1]):windows[ordered[j]*2+1];
        std::vector<double> amounts(axis_count,0);
        std::vector<std::int64_t> coverage(axis_count,0);
        std::vector<int> codes(axis_count,0);
        for (std::size_t axis=0;axis<axis_count;++axis) {
        const auto offset=static_cast<std::size_t>(axes[axis*2]);
        const auto stop=offset+static_cast<std::size_t>(axes[axis*2+1]);
        for (std::size_t i=offset;i<stop;++i) {
            const auto a=runs[i*2],b=runs[i*2+1];
            const auto lo=std::upper_bound(ends.begin(),ends.end(),a)-ends.begin();
            const auto hi=std::lower_bound(ordered.begin(),ordered.end(),b,
                [&](auto j,auto stamp){return windows[j*2]<stamp;})-ordered.begin();
            selected.clear();
            for (auto j=lo;j<hi;++j) if (windows[ordered[j]*2+1]>a) selected.push_back(ordered[j]);
            std::sort(selected.begin(),selected.end());
            for (const auto j:selected) {
                const auto left=std::max(a,windows[j*2]),right=std::min(b,windows[j*2+1]);
                if (right<=left) continue;
                const auto code=index.accumulate(left,right,run_cpu[i],amounts[axis],coverage[axis]);
                if (code) {codes[axis]=code;break;}
            }
            if (codes[axis]) break;
        }
        }
        if (axis_count) {
            for(std::size_t i=0;i<axis_count;++i)optimized[i]=optimized_ns(coverage[i],amounts[i]);
            std::copy(coverage.begin(),coverage.end(),covered);
            std::copy(codes.begin(),codes.end(),statuses);
        }
        return 0;
    } catch (...) {return 4;}
}
