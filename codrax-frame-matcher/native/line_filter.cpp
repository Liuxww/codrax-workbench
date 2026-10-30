#include "kernel_api.h"
#include <algorithm>
#include <array>
#include <vector>
#include <queue>
#include <limits>
#include <new>
#include <utility>

namespace {
struct Node {
    std::array<int,256> next;
    int fail=0;
    bool matches=false;
    Node() {next.fill(-1);}
};
struct LineFilter {std::vector<Node> nodes{Node()};};
}

// A generic byte-pattern sieve: never interprets Trace markers or decisions.
// The handle owns only a compiled trie; input blocks are synchronously borrowed.
PERFSAGE_KERNEL int perfsage_line_filter_create(const char* const* patterns,
    const std::size_t* lengths,std::size_t count,void** output) {
    if (!output || (count && (!patterns || !lengths))) return 2;
    *output=nullptr;
    try {
        LineFilter filter;
        for (std::size_t p=0;p<count;++p) {
            if (lengths[p] && !patterns[p]) return 2;
            int current=0;
            for (std::size_t j=0;j<lengths[p];++j) {
                const auto byte=static_cast<unsigned char>(patterns[p][j]);
                auto next=filter.nodes[current].next[byte];
                if (next==-1) {
                    if (filter.nodes.size()>=static_cast<std::size_t>(std::numeric_limits<int>::max())) return 2;
                    next=static_cast<int>(filter.nodes.size());
                    filter.nodes[current].next[byte]=next;filter.nodes.emplace_back();
                }
                current=next;
            }
            filter.nodes[current].matches=true;
        }
        std::queue<int> pending;
        for (int byte=0;byte<256;++byte) {
            auto& next=filter.nodes[0].next[byte];
            if (next==-1) next=0;
            else pending.push(next);
        }
        while (!pending.empty()) {
            const auto current=pending.front();pending.pop();
            auto& node=filter.nodes[current];
            node.matches=node.matches || filter.nodes[node.fail].matches;
            for (int byte=0;byte<256;++byte) {
                auto& next=node.next[byte];
                if (next==-1) next=filter.nodes[node.fail].next[byte];
                else {filter.nodes[next].fail=filter.nodes[node.fail].next[byte];pending.push(next);}
            }
        }
        *output=new LineFilter(std::move(filter));return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

PERFSAGE_KERNEL int perfsage_line_filter_query(const void* handle,const char* data,
    std::size_t bytes,std::int64_t** output,std::size_t* count) {
    if (!handle || !output || !count || (bytes && !data) ||
        bytes>static_cast<std::size_t>(std::numeric_limits<std::int64_t>::max())) return 2;
    *output=nullptr;*count=0;
    try {
        const auto& nodes=static_cast<const LineFilter*>(handle)->nodes;
        std::vector<std::int64_t> spans;std::size_t start=0;int state=0;
        bool selected=nodes[0].matches;
        for (std::size_t i=0;i<bytes;++i) {
            state=nodes[state].next[static_cast<unsigned char>(data[i])];
            selected=selected || nodes[state].matches;
            if (data[i]=='\n') {
                if (selected) {spans.push_back(static_cast<std::int64_t>(start));spans.push_back(static_cast<std::int64_t>(i+1));}
                start=i+1;state=0;selected=nodes[0].matches;
            }
        }
        if (start<bytes && selected) {spans.push_back(static_cast<std::int64_t>(start));spans.push_back(static_cast<std::int64_t>(bytes));}
        if (!spans.empty()) {
            auto* result=new std::int64_t[spans.size()];
            std::copy(spans.begin(),spans.end(),result);*output=result;
        }
        *count=spans.size()/2;return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

PERFSAGE_KERNEL void perfsage_line_filter_free(void* handle) {delete static_cast<LineFilter*>(handle);}
PERFSAGE_KERNEL void perfsage_line_filter_result_free(std::int64_t* result) {delete[] result;}
