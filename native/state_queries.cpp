#include "kernel_api.h"
#include "state_queries.h"
#include <algorithm>
#include <limits>
#include <new>
#include <memory>
#include <vector>
#include <unordered_map>

PERFSAGE_KERNEL int perfsage_state_totals(const std::int64_t*,const std::int64_t*,
    const std::int64_t*,const std::int64_t*,std::size_t,std::size_t,
    const std::int64_t*,std::size_t,std::int64_t*);

// Optional capability for the thin adapter's small batches. Delegate the same
// calculation rather than creating a second state interpretation.
PERFSAGE_KERNEL int perfsage_small_state_totals(
    const std::int64_t* starts,const std::int64_t* ends,const std::int64_t* codes,
    const std::int64_t* prefix,std::size_t n,std::size_t states,
    const std::int64_t* queries,std::size_t count,std::int64_t* output) {
    return perfsage_state_totals(starts,ends,codes,prefix,n,states,queries,count,output);
}

PERFSAGE_KERNEL int perfsage_validate_state_rows(const std::int64_t* rows,std::size_t n) {
    // Preserve the reference's validation precedence: all durations before
    // ordering, including lifecycle rows omitted from later accumulation.
    for (std::size_t i=0;i<n;++i) if (rows[3*i+1]<=rows[3*i]) return 2;
    for (std::size_t i=1;i<n;++i) if (rows[3*i]<rows[3*i-2]) return 3;
    return 0;
}

PERFSAGE_KERNEL int perfsage_state_prefix(
    const std::int64_t* starts,const std::int64_t* ends,const std::int64_t* codes,
    std::size_t n,std::size_t states,std::int64_t* prefix) {
    for (std::size_t s=0;s<states;++s) {
        auto* row=prefix+s*(n+1);row[0]=0;
        for (std::size_t i=0;i<n;++i) {
            if (codes[i]<0 || static_cast<std::size_t>(codes[i])>=states || ends[i]<=starts[i]) return 2;
            row[i+1]=row[i]+(static_cast<std::size_t>(codes[i])==s ? ends[i]-starts[i]:0);
        }
    }
    return 0;
}

PERFSAGE_KERNEL int perfsage_selected_state_totals(
    const std::int64_t* starts, const std::int64_t* ends,
    const std::int64_t* prefix, std::size_t n,
    const std::int64_t* queries, std::size_t count, std::int64_t* output) {
    for (std::size_t q=0;q<count;++q) {
        const auto a=queries[q*2],b=queries[q*2+1];
        if (a<0 || b<a) return 2;
        if (a==b || !n) { output[q]=0;continue; }
        const auto lo=static_cast<std::size_t>(std::upper_bound(ends,ends+n,a)-ends);
        const auto hi=static_cast<std::size_t>(std::lower_bound(starts,starts+n,b)-starts);
        auto total=hi>lo ? prefix[hi]-prefix[lo]:0;
        if (hi>lo) {
            total-=std::max<std::int64_t>(0,a-starts[lo]);
            total-=std::max<std::int64_t>(0,ends[hi-1]-b);
        }
        output[q]=total;
    }
    return 0;
}

namespace {
struct RunningAxis {
    const std::int64_t *starts,*ends,*prefix;std::size_t count;
};
struct RunningSource {std::vector<RunningAxis> axes;};
}
// The application owns immutable numeric axes for the source lifetime. Native
// registration retains headers, not another copy of Trace facts.
PERFSAGE_KERNEL int perfsage_running_source_create(
    const std::int64_t* const* starts,const std::int64_t* const* ends,
    const std::int64_t* const* prefixes,const std::size_t* lengths,std::size_t threads,void** handle) try {
    if (!handle || (threads&&(!starts||!ends||!prefixes||!lengths))) return 2;
    *handle=nullptr;auto source=std::make_unique<RunningSource>();source->axes.reserve(threads);
    for (std::size_t i=0;i<threads;++i) {
        if (!prefixes[i] || (lengths[i]&&(!starts[i]||!ends[i]))) return 2;
        source->axes.push_back({starts[i],ends[i],prefixes[i],lengths[i]});
    }
    *handle=source.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_running_source_free(void* handle) {delete static_cast<RunningSource*>(handle);}

// Query: start,end,local,kind (0 whole scope / 1 Runnable subinterval).
// Output: original thread position,kind,local,positive Running amount.
int perfsage::running_scope_rows(const void* handle,std::int64_t excluded,
    const std::int64_t* queries,std::size_t count,std::vector<std::int64_t>& result) try {
    if (!handle || (count&&!queries)) return 2;
    std::vector<std::int64_t> owners;std::unordered_map<std::int64_t,std::size_t> positions;
    for (std::size_t q=0;q<count;++q) {
        const auto* query=queries+q*4;
        if (query[0]<0 || query[1]<query[0] || query[2]<0 || query[3]<0 || query[3]>1) return 2;
        if (query[3] && positions.find(query[2])==positions.end()) {
            positions[query[2]]=owners.size();owners.push_back(query[2]);
        }
    }
    const auto& axes=static_cast<const RunningSource*>(handle)->axes;
    for (std::size_t i=0;i<axes.size();++i) {
        if (static_cast<std::int64_t>(i)==excluded) continue;
        const auto& axis=axes[i];std::vector<std::int64_t> totals(owners.size(),0);
        for (std::size_t q=0;q<count;++q) {
            const auto* query=queries+q*4;std::int64_t amount=0;
            const auto code=perfsage_selected_state_totals(axis.starts,axis.ends,axis.prefix,
                axis.count,query,1,&amount);
            if (code) return code;
            if (query[3]) {
                auto& total=totals[positions.at(query[2])];
                if (amount>std::numeric_limits<std::int64_t>::max()-total) return 3;
                total+=amount;
            }
            else if (amount>0) result.insert(result.end(),{static_cast<std::int64_t>(i),0,query[2],amount});
        }
        for (std::size_t owner=0;owner<owners.size();++owner) if (totals[owner]>0)
            result.insert(result.end(),{static_cast<std::int64_t>(i),1,owners[owner],totals[owner]});
    }
    return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_running_source_query(const void* handle,std::int64_t excluded,
    const std::int64_t* queries,std::size_t count,const std::int64_t** output,
    std::size_t* rows,void** result_handle) try {
    if (!output || !rows || !result_handle) return 2;
    *output=nullptr;*rows=0;*result_handle=nullptr;
    auto result=std::make_unique<std::vector<std::int64_t>>();
    const auto code=perfsage::running_scope_rows(handle,excluded,queries,count,*result);
    if (code) return code;
    *output=result->data();*rows=result->size()/4;*result_handle=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_running_rows_free(void* handle) {
    delete static_cast<std::vector<std::int64_t>*>(handle);
}

PERFSAGE_KERNEL int perfsage_selected_state_index(const std::int64_t* rows,std::size_t n,
    std::int64_t state,std::int64_t** output,std::size_t* count) {
    if (!output || !count || (n && !rows)) return 2;
    *output=nullptr;*count=0;
    try {
        for (std::size_t i=0;i<n;++i) if (rows[i*3+2]==state) ++*count;
        if (*count>(std::numeric_limits<std::size_t>::max()/sizeof(std::int64_t)-1)/3) return 2;
        auto* result=new std::int64_t[*count*3+1];
        auto* starts=result;auto* ends=result+*count;auto* prefix=result+*count*2;
        prefix[0]=0;std::size_t position=0;
        for (std::size_t i=0;i<n;++i) if (rows[i*3+2]==state) {
            starts[position]=rows[i*3];ends[position]=rows[i*3+1];
            prefix[position+1]=prefix[position]+ends[position]-starts[position];++position;
        }
        *output=result;return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

PERFSAGE_KERNEL void perfsage_selected_state_index_free(std::int64_t* rows) {delete[] rows;}
