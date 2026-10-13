#include "kernel_api.h"
#include <algorithm>
#include <limits>
#include <new>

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

PERFSAGE_KERNEL int perfsage_selected_state_totals_many(
    const std::int64_t* const* starts,const std::int64_t* const* ends,
    const std::int64_t* const* prefixes,const std::size_t* lengths,std::size_t threads,
    const std::int64_t* queries,std::size_t count,std::int64_t* output) {
    for (std::size_t i=0;i<threads;++i) {
        const auto code=perfsage_selected_state_totals(starts[i],ends[i],prefixes[i],lengths[i],
            queries,count,output+i*count);
        if (code) return code;
    }
    return 0;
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
