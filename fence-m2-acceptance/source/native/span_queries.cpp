#include "kernel_api.h"
#include <algorithm>
#include <limits>
#include <new>
#include <vector>

namespace {
template<class T> struct Span { T start,end;std::int64_t position; };
template<class T> struct SpanIndex {
    std::vector<Span<T>> rows;
    std::vector<T> maximum;
    std::size_t size=1;
    explicit SpanIndex(const T* input,std::size_t count) {
        rows.reserve(count);
        for (std::size_t i=0;i<count;++i) rows.push_back({input[3*i],input[3*i+1],static_cast<std::int64_t>(input[3*i+2])});
        std::stable_sort(rows.begin(),rows.end(),[](const Span<T>& a,const Span<T>& b) {
            return a.start<b.start || (a.start==b.start && a.position<b.position);
        });
        const auto blocks=(count+31)/32;
        while (size<blocks) size*=2;
        maximum.assign(2*size,std::numeric_limits<T>::lowest());
        for (std::size_t i=0;i<count;++i) maximum[size+i/32]=std::max(maximum[size+i/32],rows[i].end);
        for (std::size_t i=size-1;i>0;--i) maximum[i]=std::max(maximum[i*2],maximum[i*2+1]);
    }
    void select(std::size_t node,std::size_t left,std::size_t stop,std::size_t right,
                T start,bool inclusive,std::vector<std::int64_t>& found) const {
        if (left*32>=right || (inclusive ? maximum[node]<start:maximum[node]<=start)) return;
        if (stop-left==1) {
            for (auto i=left*32;i<std::min(right,stop*32);++i)
                if (inclusive ? rows[i].end>=start:rows[i].end>start) found.push_back(rows[i].position);
            return;
        }
        const auto middle=(left+stop)/2;
        select(node*2,left,middle,right,start,inclusive,found);
        select(node*2+1,middle,stop,right,start,inclusive,found);
    }
};
template<class T> int create(const T* rows,std::size_t count,void** output) {
    if (!output || (count && !rows)) return 2;
    *output=nullptr;
    try {*output=new SpanIndex<T>(rows,count);return 0;} catch (const std::bad_alloc&) {return 4;}
}

template<class T> int query(const void* handle,T start,T end,
    int include_end,std::int64_t** output,std::size_t* count) {
    if (!handle || !output || !count) return 2;
    *output=nullptr;*count=0;
    try {
        const auto& index=*static_cast<const SpanIndex<T>*>(handle);
        const auto right=static_cast<std::size_t>(std::lower_bound(index.rows.begin(),index.rows.end(),end,
            [](const Span<T>& row,T bound) {return row.start<bound;})-index.rows.begin());
        std::vector<std::int64_t> found;
        if (right) index.select(1,0,index.size,right,start,include_end!=0,found);
        std::sort(found.begin(),found.end());
        if (!found.empty()) {
            auto* result=new std::int64_t[found.size()];
            std::copy(found.begin(),found.end(),result);*output=result;*count=found.size();
        }
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}
}

PERFSAGE_KERNEL int perfsage_span_index_create(const std::int64_t* rows,std::size_t count,void** output) {
    return create(rows,count,output);
}
PERFSAGE_KERNEL int perfsage_span_index_create_f64(const double* rows,std::size_t count,void** output) {
    return create(rows,count,output);
}
PERFSAGE_KERNEL void perfsage_span_index_free(void* handle) { delete static_cast<SpanIndex<std::int64_t>*>(handle); }
PERFSAGE_KERNEL void perfsage_span_index_free_f64(void* handle) { delete static_cast<SpanIndex<double>*>(handle); }
PERFSAGE_KERNEL int perfsage_span_index_query(const void* handle,std::int64_t start,std::int64_t end,
    int include_end,std::int64_t** output,std::size_t* count) {
    return query(handle,start,end,include_end,output,count);
}
PERFSAGE_KERNEL int perfsage_span_index_query_f64(const void* handle,double start,double end,
    int include_end,std::int64_t** output,std::size_t* count) {
    return query(handle,start,end,include_end,output,count);
}

PERFSAGE_KERNEL void perfsage_span_result_free(std::int64_t* rows) { delete[] rows; }
