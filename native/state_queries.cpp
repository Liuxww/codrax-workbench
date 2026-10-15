#include "kernel_api.h"
#include "state_queries.h"
#include "state_source.h"
#include <algorithm>
#include <limits>
#include <new>
#include <memory>
#include <vector>
#include <unordered_map>
#include <map>

// FileSystem rows sorted by (start, id): process, type, fd, direct path ID,
// success, start, end. Opens publish only on completion; successful closes
// invalidate on entry. The result is a row index, never a guessed filename.
PERFSAGE_KERNEL int perfsage_file_descriptor_paths(const int64_t* rows,size_t count,int64_t* output) try {
    if(count && (!rows || !output)) return 2;
    std::map<std::pair<int64_t,int64_t>,int64_t> opened;
    std::vector<size_t> order(count);
    for(size_t i=0;i<count;++i) {
        order[i]=i;
        const auto* row=rows+i*7;
        if(row[5]<0 || row[6]<=row[5]) return 2;
        output[i]=row[3]>=0?static_cast<int64_t>(i):-1;
    }
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b) {
        const auto* x=rows+a*7;const auto* y=rows+b*7;
        return (x[1]==0?x[6]:x[5])<(y[1]==0?y[6]:y[5]);
    });
    for(const auto i:order) {
        const auto* row=rows+i*7;
        const auto key=std::make_pair(row[0],row[2]);
        if(row[0]<0 || row[2]<0 || row[1]<0 || row[1]>3) continue;
        if(row[1]==0) {
            if(row[4]) {
                // A successful open reuses the descriptor even without a path.
                opened.erase(key);
                if(row[3]>=0) opened[key]=static_cast<int64_t>(i);
            }
        } else {
            const auto prior=opened.find(key);
            if(output[i]<0 && prior!=opened.end()) output[i]=prior->second;
            if(row[1]==1 && row[4]) opened.erase(key);
        }
    }
    return 0;
} catch (...) {return 4;}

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

PERFSAGE_KERNEL int perfsage_prepare_state_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_prepare_state_axes(const std::int64_t* const* rows,const std::size_t* lengths,
        std::size_t count,PerfsagePreparedState* output) try {
    if (count&&(!output||!rows||!lengths)) return 2;
    for (std::size_t i=0;i<count;++i) output[i]={0,nullptr,0,nullptr};
    std::vector<std::unique_ptr<std::vector<std::int64_t>>> packed(count);
    std::vector<std::int64_t> statuses(count,0);
    for (std::size_t axis=0;axis<count;++axis) {
        const auto n=lengths[axis];const auto* values=rows[axis];
        if ((n&&!values) || n>std::numeric_limits<std::size_t>::max()/3) return 2;
        for (std::size_t i=0;i<n;++i) if (values[i*3+2]<-2 || values[i*3+2]>=5) return 2;
        // Public conversion errors precede interval errors, in input order.
        // -1 is lifecycle exit, -2 an undeclared state reported on demand.
        for (std::size_t i=0;i<n;++i) {
            const auto* row=values+i*3;
            if (row[0]<0 || row[1]<0) {statuses[axis]=1;break;}
            if (row[2]==-2) {statuses[axis]=4;break;}
        }
        if (statuses[axis]) continue;
        const auto status=perfsage_validate_state_rows(values,n);
        if (status) {statuses[axis]=status;continue;}
        auto data=std::make_unique<std::vector<std::int64_t>>();data->reserve(n*3);
        for (std::size_t i=0;i<n;++i) if (values[i*3+2]>=0)
            data->insert(data->end(),values+i*3,values+(i+1)*3);
        packed[axis]=std::move(data);
    }
    // Independent per-axis ownership: retaining one small thread cannot pin
    // every state in the source, or all earlier expanded generations.
    for (std::size_t i=0;i<count;++i) {
        auto* data=packed[i].release();
        output[i]={statuses[i],data?data->data():nullptr,data?data->size():0,data};
    }
    return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_prepared_state_free(void* owner) {
    delete static_cast<std::vector<std::int64_t>*>(owner);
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
struct RunningSource {
    std::vector<RunningAxis> axes;
    std::vector<std::vector<std::int64_t>> storage;
    perfsage::StateSourceHandle source;
};
struct WindowHash {
    std::size_t operator()(const std::pair<std::int64_t,std::int64_t>& window) const noexcept {
        const auto left=std::hash<std::int64_t>{}(window.first),right=std::hash<std::int64_t>{}(window.second);
        return left^(right+std::size_t(0x9e3779b9)+(left<<6)+(left>>2));
    }
};
struct RunningQuery {std::size_t window,owner;std::int64_t local,kind;};
}
// Borrow packed states synchronously; retain only owned selected-state axes.
PERFSAGE_KERNEL int perfsage_running_source_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_running_source_packed(
    const std::int64_t* const* states,const std::size_t* lengths,
    const std::int64_t* codes,std::size_t threads,void** handle) try {
    if (!handle) return 2;
    *handle=nullptr;
    if (threads&&(!states||!lengths||!codes)) return 2;
    auto source=std::make_unique<RunningSource>();source->axes.reserve(threads);
    source->storage.resize(threads);
    for (std::size_t i=0;i<threads;++i) {
        if (codes[i]<0 || (lengths[i]&&!states[i]) || lengths[i]>std::numeric_limits<std::size_t>::max()/3) return 2;
        std::size_t count=0;
        for (std::size_t row=0;row<lengths[i];++row) {
            const auto* value=states[i]+row*3;
            if (value[0]<0 || value[1]<=value[0] || value[2]<0 ||
                (row&&value[0]<states[i][row*3-2])) return 2;
            if (value[2]==codes[i]) ++count;
        }
        if (count>(std::numeric_limits<std::size_t>::max()-1)/3) return 2;
        auto& data=source->storage[i];data.resize(count*3+1);
        std::size_t position=0;data[count*2]=0;
        for (std::size_t row=0;row<lengths[i];++row) {
            const auto* value=states[i]+row*3;
            if (value[2]!=codes[i]) continue;
            data[position]=value[0];data[count+position]=value[1];
            data[count*2+position+1]=data[count*2+position]+(value[1]-value[0]);++position;
        }
        source->axes.push_back({data.data(),data.data()+count,data.data()+count*2,count});
    }
    *handle=source.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_running_source_free(void* handle) {delete static_cast<RunningSource*>(handle);}
PERFSAGE_KERNEL int perfsage_running_source_from_states(const void* handle,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!handle) return 2;
    const auto& owned=*static_cast<const perfsage::StateSourceHandle*>(handle);
    if (!owned) return 2;
    auto source=std::make_unique<RunningSource>();source->source=owned;
    source->axes.reserve(owned->axes.size());
    for (const auto& states:owned->axes) {
        const auto& axis=(*states)[0];
        source->axes.push_back({axis.starts.data(),axis.ends.data(),axis.prefix.data(),axis.starts.size()});
    }
    *output=source.release();return 0;
} catch (...) {return 4;}

// Query: start,end,local,kind (0 whole scope / 1 Runnable subinterval).
// Output: original thread position,kind,local,positive Running amount.
int perfsage::running_scope_rows(const void* handle,std::int64_t excluded,
    const std::int64_t* queries,std::size_t count,std::vector<std::int64_t>& result) try {
    if (!handle || (count&&!queries)) return 2;
    std::vector<std::int64_t> owners;std::unordered_map<std::int64_t,std::size_t> positions;
    std::vector<RunningQuery> plan;plan.reserve(count);
    std::vector<std::int64_t> windows;
    std::unordered_map<std::pair<std::int64_t,std::int64_t>,std::size_t,WindowHash> window_positions;
    for (std::size_t q=0;q<count;++q) {
        const auto* query=queries+q*4;
        if (query[0]<0 || query[1]<query[0] || query[2]<0 || query[3]<0 || query[3]>1) return 2;
        if (query[3] && positions.find(query[2])==positions.end()) {
            positions[query[2]]=owners.size();owners.push_back(query[2]);
        }
        const auto position=window_positions.emplace(std::make_pair(query[0],query[1]),windows.size()/2);
        if (position.second) windows.insert(windows.end(),{query[0],query[1]});
        plan.push_back({position.first->second,query[3]?positions.at(query[2]):std::size_t(0),query[2],query[3]});
    }
    const auto& axes=static_cast<const RunningSource*>(handle)->axes;
    std::vector<std::int64_t> amounts(windows.size()/2);
    for (std::size_t i=0;i<axes.size();++i) {
        if (static_cast<std::int64_t>(i)==excluded) continue;
        const auto& axis=axes[i];std::vector<std::int64_t> totals(owners.size(),0);
        if (!axis.count) continue;
        const auto code=perfsage_selected_state_totals(axis.starts,axis.ends,axis.prefix,
            axis.count,windows.data(),amounts.size(),amounts.data());
        if (code) return code;
        for (const auto& query:plan) {
            const auto amount=amounts[query.window];
            if (query.kind) {
                auto& total=totals[query.owner];
                if (amount>std::numeric_limits<std::int64_t>::max()-total) return 3;
                total+=amount;
            }
            else if (amount>0) result.insert(result.end(),{static_cast<std::int64_t>(i),0,query.local,amount});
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
