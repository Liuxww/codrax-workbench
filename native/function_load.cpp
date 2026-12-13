#include "kernel_api.h"
#include "function_compute.h"
#include "interval_sets.h"
#include <algorithm>
#include <vector>
#include <utility>
#include <new>

using perfsage::Span;
using perfsage::interval_union;

// CSR children preserve Python's resolved identity graph, including incomplete
// children. Numeric accounting alone belongs here; eligibility and names do not.
int perfsage::exclusive_load(
    const std::int64_t* bounds,const std::int64_t* running,std::size_t count,
    const std::int64_t* offsets,const std::int64_t* children,
    const std::int64_t* child_running,const std::int64_t* scheduler,
    std::size_t scheduler_count,std::int64_t* output,
    const std::int64_t* identities,FunctionCompute* compute) {
    try {
        std::vector<Span> sched;
        for (std::size_t i=0;i<scheduler_count;++i)
            sched.emplace_back(scheduler[i*2],scheduler[i*2+1]);
        sched=interval_union(std::move(sched));
        std::vector<std::int64_t> starts,ends,prefix(1,0);
        for (const auto& span:sched) {
            starts.push_back(span.first);ends.push_back(span.second);
            prefix.push_back(prefix.back()+span.second-span.first);
        }
        auto before=[&](std::int64_t t) {
            auto pos=std::upper_bound(starts.begin(),starts.end(),t)-starts.begin();
            if (!pos) return std::int64_t(0);
            --pos;return prefix[pos]+std::min(t,ends[pos])-starts[pos];
        };
        std::vector<Span> clipped;
        for (std::size_t i=0;i<count;++i) {
            const auto a=bounds[i*2],b=bounds[i*2+1];
            clipped.clear();std::int64_t fallback=0;
            for (auto j=offsets[i];j<offsets[i+1];++j) {
                clipped.emplace_back(std::max(a,children[j*2]),std::min(b,children[j*2+1]));
                // Adapter rejects sums outside int64 before calling this ABI.
                fallback+=child_running[j];
            }
            const auto merged=interval_union(clipped);
            std::int64_t wall=0,child_run=0,cursor=a;
            for (const auto& span:merged) {
                if(compute)compute->add(identities[i*2],cursor,span.first);
                cursor=span.second;
                wall+=span.second-span.first;
                if (scheduler_count) child_run+=before(span.second)-before(span.first);
            }
            if(compute)compute->add(identities[i*2],cursor,b);
            if (!scheduler_count) child_run=std::min(running[i],fallback);
            output[i*2]=std::max<std::int64_t>(0,running[i]-child_run);
            output[i*2+1]=std::max<std::int64_t>(0,std::max<std::int64_t>(0,b-a)-wall);
        }
        return 0;
    } catch (const std::bad_alloc&) { return 4; }
}

PERFSAGE_KERNEL int perfsage_exclusive_load(
    const std::int64_t* bounds,const std::int64_t* running,std::size_t count,
    const std::int64_t* offsets,const std::int64_t* children,
    const std::int64_t* child_running,const std::int64_t* scheduler,
    std::size_t scheduler_count,std::int64_t* output) {
    return perfsage::exclusive_load(bounds,running,count,offsets,children,child_running,
        scheduler,scheduler_count,output,nullptr,nullptr);
}
