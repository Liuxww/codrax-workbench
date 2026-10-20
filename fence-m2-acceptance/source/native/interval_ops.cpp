// Validated arrays are owned by Python for the entire synchronous call.
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <unordered_set>
#include <vector>

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

EXPORT int perfsage_interval_abi() { return 1; }


EXPORT int perfsage_state_totals(
    const std::int64_t* starts, const std::int64_t* ends,
    const std::int64_t* codes, const std::int64_t* prefix,
    std::size_t n, std::size_t states, const std::int64_t* queries,
    std::size_t count, std::int64_t* output) {
    // Sorting, bounds and code validation happen once in StateDurationOperator.
    if (!states) return 1;
    for (std::size_t q=0; q<count; ++q) {
        const auto a=queries[q*2], b=queries[q*2+1];
        if (a<0 || b<=a) return 2;
        const auto lo=n ? static_cast<std::size_t>(std::upper_bound(ends,ends+n,a)-ends) : 0;
        const auto hi=n ? static_cast<std::size_t>(std::lower_bound(starts,starts+n,b)-starts) : 0;
        auto* row=output+q*(states+1);
        for (std::size_t s=0; s<states; ++s)
            row[s]=hi>lo ? prefix[s*(n+1)+hi]-prefix[s*(n+1)+lo] : 0;
        if (hi>lo) {
            row[codes[lo]]-=std::max<std::int64_t>(0,a-starts[lo]);
            row[codes[hi-1]]-=std::max<std::int64_t>(0,ends[hi-1]-b);
        }
        auto unknown=b-a;
        for (std::size_t s=0; s<states; ++s) unknown-=row[s];
        row[states]=unknown;
    }
    return 0;
}

struct IntervalEvent {
    std::int64_t time;
    std::size_t id;
    std::uint8_t start;
    std::uint8_t kind; // 0=function, 1=query
};

EXPORT int perfsage_interval_pairs(
    const std::int64_t* function_intervals, std::size_t function_count,
    const std::int64_t* query_intervals, std::size_t query_count,
    std::int64_t* output, std::size_t capacity, std::size_t* required) {
    if (!required) return 1;
    std::vector<IntervalEvent> events;
    events.reserve((function_count+query_count)*2);
    auto append=[&events](const std::int64_t* rows,std::size_t count,std::uint8_t kind) {
        for (std::size_t i=0;i<count;++i) {
            const auto a=rows[i*2],b=rows[i*2+1];
            if (a<0 || b<=a) return false;
            events.push_back({a,i,1,kind});events.push_back({b,i,0,kind});
        }
        return true;
    };
    if (!append(function_intervals,function_count,0) || !append(query_intervals,query_count,1)) return 2;
    std::sort(events.begin(),events.end(),[](const IntervalEvent& a,const IntervalEvent& b) {
        if (a.time!=b.time) return a.time<b.time;
        if (a.start!=b.start) return a.start<b.start; // end before start: half-open intervals
        if (a.kind!=b.kind) return a.kind<b.kind;
        return a.id<b.id;
    });
    std::unordered_set<std::size_t> active[2];std::size_t count=0;
    for (const auto& event:events) {
        if (!event.start) { active[event.kind].erase(event.id);continue; }
        for (const auto other:active[1-event.kind]) {
            if (count<capacity && output) {
                const auto query=event.kind==0 ? other:event.id;
                const auto function=event.kind==0 ? event.id:other;
                output[count*2]=static_cast<std::int64_t>(query);
                output[count*2+1]=static_cast<std::int64_t>(function);
            }
            ++count;
        }
        active[event.kind].insert(event.id);
    }
    *required=count;
    return count>capacity ? 3:0;
}

// Ownership-explicit single-pass variant for Python.  The caller must release
// non-null output with perfsage_free.  Keeping allocation behind the C ABI
// avoids sorting the complete event stream once to count and again to fill.
EXPORT int perfsage_interval_pairs_alloc(
    const std::int64_t* function_intervals, std::size_t function_count,
    const std::int64_t* query_intervals, std::size_t query_count,
    std::int64_t** output, std::size_t* required) {
    if (!output || !required) return 1;
    *output=nullptr;*required=0;
    std::vector<IntervalEvent> events;
    events.reserve((function_count+query_count)*2);
    auto append=[&events](const std::int64_t* rows,std::size_t count,std::uint8_t kind) {
        for (std::size_t i=0;i<count;++i) {
            const auto a=rows[i*2],b=rows[i*2+1];
            if (a<0 || b<=a) return false;
            events.push_back({a,i,1,kind});events.push_back({b,i,0,kind});
        }
        return true;
    };
    if (!append(function_intervals,function_count,0) || !append(query_intervals,query_count,1)) return 2;
    std::sort(events.begin(),events.end(),[](const IntervalEvent& a,const IntervalEvent& b) {
        if (a.time!=b.time) return a.time<b.time;
        if (a.start!=b.start) return a.start<b.start;
        if (a.kind!=b.kind) return a.kind<b.kind;
        return a.id<b.id;
    });
    std::unordered_set<std::size_t> active[2];std::vector<std::int64_t> pairs;
    for (const auto& event:events) {
        if (!event.start) { active[event.kind].erase(event.id);continue; }
        for (const auto other:active[1-event.kind]) {
            const auto query=event.kind==0 ? other:event.id;
            const auto function=event.kind==0 ? event.id:other;
            pairs.push_back(static_cast<std::int64_t>(query));
            pairs.push_back(static_cast<std::int64_t>(function));
        }
        active[event.kind].insert(event.id);
    }
    *required=pairs.size()/2;
    if (pairs.empty()) return 0;
    const auto bytes=pairs.size()*sizeof(std::int64_t);
    auto* memory=static_cast<std::int64_t*>(std::malloc(bytes));
    if (!memory) return 4;
    std::memcpy(memory,pairs.data(),bytes);*output=memory;return 0;
}

EXPORT void perfsage_free(void* pointer) { std::free(pointer); }
