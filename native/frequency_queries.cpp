#include "kernel_api.h"
#include <algorithm>
#include <vector>
#include <unordered_map>
#include <limits>
#include <new>

namespace {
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
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

// Clip lazily: no state-by-window matrix and no replicated Trace rows. Sorted
// candidates are restored to original window order before floating summation.
PERFSAGE_KERNEL int perfsage_competitor_supply(
    const std::int64_t* runs,const std::int64_t* run_cpu,std::size_t n,
    const std::int64_t* windows,std::size_t w,const std::int64_t* frequencies,
    const std::int64_t* cpu,const double* values,std::size_t m,double reference,
    double* optimized,std::int64_t* covered) {
    try {
        FrequencyIndex index(frequencies,cpu,values,m,reference);
        std::vector<std::size_t> ordered(w),selected;std::vector<std::int64_t> ends(w);
        for (std::size_t j=0;j<w;++j) ordered[j]=j;
        std::stable_sort(ordered.begin(),ordered.end(),[&](auto a,auto b){return windows[a*2]<windows[b*2];});
        for (std::size_t j=0;j<w;++j)
            ends[j]=j?std::max(ends[j-1],windows[ordered[j]*2+1]):windows[ordered[j]*2+1];
        *optimized=0;*covered=0;
        for (std::size_t i=0;i<n;++i) {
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
                const auto code=index.accumulate(left,right,run_cpu[i],*optimized,*covered);
                if (code) return code;
            }
        }
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}
