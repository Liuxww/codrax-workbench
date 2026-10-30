#include "trace_engine.h"
#include "interval_sets.h"
#include "state_queries.h"
#include "state_source.h"
#include <algorithm>
#include <array>
#include <memory>
#include <numeric>
#include <vector>
#include <unordered_map>
#include <deque>
#include <set>
#include <tuple>
#include <limits>
#include <cstring>
#include <iterator>
#include <functional>
#include <stdexcept>
#include <map>

namespace {
constexpr int64_t limit=9007199254740991LL;
struct Thread {
    std::vector<std::array<int64_t,8>> calls;
    std::vector<size_t> order;
    std::vector<int64_t> starts,maxima;
    std::shared_ptr<const perfsage::StateAxes> axes;
    size_t tree_size=1;
    void select(size_t node,size_t lo,size_t hi,size_t stop,int64_t a,
                std::vector<size_t>& selected) const {
        if (lo>=stop || maxima[node]<=a) return;
        if (node>=tree_size) {
            const auto end=std::min(stop,hi);
            for (size_t i=lo;i<end;++i) if (calls[order[i]][1]>a &&
                    calls[order[i]][1]>calls[order[i]][0]) selected.push_back(order[i]);
            return;
        }
        const auto mid=(lo+hi)/2;
        select(node*2,lo,mid,stop,a,selected);
        select(node*2+1,mid,hi,stop,a,selected);
    }
    std::array<int64_t,6> measure(int64_t a,int64_t b) const {
        std::array<int64_t,6> value{};
        value[5]=b-a;
        for (size_t s=0;s<5;++s) {value[s]=(*axes)[s].measure(a,b);value[5]-=value[s];}
        return value;
    }
};
struct Result {std::array<std::vector<int64_t>,7> columns;};
struct ThreadHandle {std::shared_ptr<const Thread> thread;};
struct QuerySession {
    std::vector<ThreadHandle> threads;
    std::vector<int64_t> tids;
    std::function<void*(int64_t)> lookup;
    ThreadHandle resolve(size_t position) const {
        if(!lookup)return threads.at(position);
        const auto* handle=static_cast<const ThreadHandle*>(lookup(tids.at(position)));
        if(!handle||!handle->thread)throw std::runtime_error("lazy thread query index unavailable");
        return *handle;
    }
};
template<size_t Width> struct SpanIndex {
    std::vector<std::array<int64_t,Width>> rows;
    std::vector<int64_t> maxima;
    size_t tree_size=1;
    void build() {
        std::stable_sort(rows.begin(),rows.end(),[](const auto& a,const auto& b){return a[1]<b[1];});
        while (tree_size<(rows.size()+63)/64) tree_size*=2;
        maxima.assign(tree_size*2,0);
        for (size_t i=0;i<rows.size();++i)
            maxima[tree_size+i/64]=std::max(maxima[tree_size+i/64],rows[i][2]);
        for (size_t i=tree_size-1;i>0;--i) maxima[i]=std::max(maxima[i*2],maxima[i*2+1]);
    }
    void select(size_t node,size_t lo,size_t hi,size_t stop,int64_t a,
                std::vector<const std::array<int64_t,Width>*>& selected) const {
        if (lo>=stop || maxima[node]<=a) return;
        if (node>=tree_size) {
            for (size_t i=lo;i<std::min(stop,hi);++i) if (rows[i][2]>a) selected.push_back(&rows[i]);
            return;
        }
        const auto mid=(lo+hi)/2;
        select(node*2,lo,mid,stop,a,selected);
        select(node*2+1,mid,hi,stop,a,selected);
    }
};
using WakeIndex=SpanIndex<6>;
struct Graph {
    std::unordered_map<int64_t,std::shared_ptr<const Thread>> threads;
    std::unordered_map<int64_t,WakeIndex> wakes;
};
struct SleepSource {
    const Graph* graph;
    std::unordered_map<int64_t,SpanIndex<3>> episodes;
    std::vector<int64_t> flags;
};
struct InvestigationSource {
    const SleepSource* sleep;
    QuerySession query;
    const void* running;
    std::unordered_map<int64_t,std::pair<int64_t,int64_t>> threads;
};
struct SleepNode {
    Result extras;
    std::unique_ptr<Result> aggregate;
    std::vector<std::unique_ptr<Result>> graphs,ranks;
};
struct SleepPlan {
    Result metadata;std::vector<SleepNode> nodes;
    std::vector<std::unique_ptr<Result>> facts;
};
int register_states(perfsage::StateAxes& axes,const int64_t* states,size_t count,int64_t maximum) {
    if ((count&&!states) || count>std::numeric_limits<size_t>::max()/3) return 2;
    std::array<size_t,5> counts{};
    for (size_t i=0;i<count;++i) {
        const auto* row=states+i*3;
        if (row[0]<0 || row[1]<=row[0] || row[1]>maximum || row[2]<0 || row[2]>=5 ||
                (i&&row[0]<states[i*3-2])) return 2;
        ++counts[static_cast<size_t>(row[2])];
    }
    for (size_t state=0;state<5;++state) {
        auto& axis=axes[state];
        axis.starts.reserve(counts[state]);axis.ends.reserve(counts[state]);axis.prefix.reserve(counts[state]+1);
    }
    for (size_t i=0;i<count;++i) {
        const auto* row=states+i*3;
        auto& axis=axes[static_cast<size_t>(row[2])];
        axis.starts.push_back(row[0]);axis.ends.push_back(row[1]);
        axis.prefix.push_back(axis.prefix.back()+(row[1]-row[0]));
    }
    return 0;
}
}

static int register_thread(const int64_t* calls,size_t n,
        std::shared_ptr<const perfsage::StateAxes> axes,void** output) {
    if (!output || (n&&!calls) || n>std::numeric_limits<size_t>::max()/8) return 2;
    *output=nullptr;
    auto thread=std::make_shared<Thread>();
    thread->calls.resize(n);thread->order.resize(n);
    for (size_t i=0;i<n;++i) {
        auto& row=thread->calls[i];std::copy(calls+i*8,calls+(i+1)*8,row.begin());
        for (auto value:row) if (value<0 || value>limit) return 2;
        if (row[1]<row[0] || row[6]>2 || row[7]>1) return 2;
    }
    std::iota(thread->order.begin(),thread->order.end(),size_t(0));
    std::stable_sort(thread->order.begin(),thread->order.end(),[&](size_t a,size_t b){
        return thread->calls[a][0]<thread->calls[b][0];});
    for (auto i:thread->order) thread->starts.push_back(thread->calls[i][0]);
    const auto blocks=(n+31)/32;
    while (thread->tree_size<blocks) thread->tree_size*=2;
    thread->maxima.assign(thread->tree_size*2,0);
    for (size_t i=0;i<n;++i) {
        auto& maximum=thread->maxima[thread->tree_size+i/32];
        maximum=std::max(maximum,thread->calls[thread->order[i]][1]);
    }
    for (size_t i=thread->tree_size;i-->1;)
        thread->maxima[i]=std::max(thread->maxima[i*2],thread->maxima[i*2+1]);
    thread->axes=std::move(axes);
    *output=new ThreadHandle{thread};return 0;
}
PERFSAGE_KERNEL int perfsage_trace_thread_register(const int64_t* calls,size_t n,
        const int64_t* states,size_t m,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    auto axes=std::make_shared<perfsage::StateAxes>();
    if (register_states(*axes,states,m,limit)) return 2;
    return register_thread(calls,n,std::move(axes),output);
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_trace_thread_from_source(const int64_t* calls,size_t n,
        const void* source,size_t position,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!source) return 2;
    const auto& owned=*static_cast<const perfsage::StateSourceHandle*>(source);
    if (!owned || !owned->narrow || position>=owned->axes.size()) return 2;
    return register_thread(calls,n,owned->axes[position],output);
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_state_source_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_state_source_update(const void* previous,const int64_t* tids,const int64_t* const* states,
        const size_t* lengths,const int64_t* positions,size_t count,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (count&&(!tids||!states||!lengths||!positions)) return 2;
    perfsage::StateSourceHandle prior;
    if (previous) prior=*static_cast<const perfsage::StateSourceHandle*>(previous);
    auto source=std::make_shared<perfsage::StateSource>();
    source->tids.reserve(count);source->axes.reserve(count);
    for (size_t i=0;i<count;++i) {
        std::shared_ptr<const perfsage::StateAxes> axes;
        if (positions[i]>=0) {
            const auto position=static_cast<size_t>(positions[i]);
            if (!prior || position>=prior->axes.size() || prior->tids[position]!=tids[i] || states[i] || lengths[i]) return 2;
            axes=prior->axes[position];
        } else {
            if (positions[i]!=-1) return 2;
            auto fresh=std::make_shared<perfsage::StateAxes>();
            if (register_states(*fresh,states[i],lengths[i],std::numeric_limits<int64_t>::max())) return 2;
            axes=std::move(fresh);
        }
        for (const auto& axis:*axes) if (!axis.ends.empty() && axis.ends.back()>limit) source->narrow=false;
        source->tids.push_back(tids[i]);source->axes.push_back(std::move(axes));
    }
    *output=new perfsage::StateSourceHandle(std::move(source));return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_state_source_free(void* source) {
    delete static_cast<perfsage::StateSourceHandle*>(source);
}

PERFSAGE_KERNEL void perfsage_trace_thread_free(void* handle) {delete static_cast<ThreadHandle*>(handle);}
PERFSAGE_KERNEL int perfsage_trace_context_abi() {return 3;}

PERFSAGE_KERNEL int perfsage_compact_metadata_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_compact_metadata(const void* buffer,size_t count,size_t stride,
        size_t tid_offset,size_t stamp_offset,size_t line_offset,size_t kind_offset,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!stride || (count&&!buffer) || count>std::numeric_limits<size_t>::max()/stride ||
        stride<8 || tid_offset>stride-8 || stamp_offset>stride-8 || line_offset>stride-4 ||
        (kind_offset!=stride && kind_offset>stride-8)) return 2;
    std::unordered_map<int64_t,std::pair<int64_t,int64_t>> observed;
    std::unordered_map<int64_t,int64_t> kinds;
    const auto* source=static_cast<const unsigned char*>(buffer);
    for (size_t i=0;i<count;++i) {
        const auto* row=source+i*stride;
        int64_t tid,stamp;uint32_t line;
        std::memcpy(&tid,row+tid_offset,8);std::memcpy(&stamp,row+stamp_offset,8);
        std::memcpy(&line,row+line_offset,4);
        if (tid) {
            const auto value=std::make_pair(stamp,static_cast<int64_t>(line));
            const auto inserted=observed.emplace(tid,value);
            if (!inserted.second && value<inserted.first->second) inserted.first->second=value;
        }
        if (kind_offset!=stride) {
            uint64_t kind;std::memcpy(&kind,row+kind_offset,8);
            if (kind>static_cast<uint64_t>(std::numeric_limits<int64_t>::max())) return 2;
            kinds.emplace(static_cast<int64_t>(kind),static_cast<int64_t>(i));
        }
    }
    auto result=std::make_unique<Result>();
    std::vector<int64_t> order;order.reserve(observed.size());
    for (const auto& item:observed) order.push_back(item.first);
    std::sort(order.begin(),order.end());
    for (const auto tid:order) {
        const auto& value=observed.at(tid);
        result->columns[0].insert(result->columns[0].end(),{tid,value.first,value.second});
    }
    order.clear();order.reserve(kinds.size());
    for (const auto& item:kinds) order.push_back(item.first);
    std::sort(order.begin(),order.end());
    for (const auto kind:order) result->columns[1].insert(result->columns[1].end(),{kind,kinds.at(kind)});
    *output=result.release();return 0;
} catch (...) {return 4;}

static int query_thread(const void* handle,const int64_t* windows,
        size_t count,void** output) try {
    if (!handle || !output || (count&&!windows)) return 2;
    *output=nullptr;const auto& thread=*static_cast<const ThreadHandle*>(handle)->thread;
    auto result=std::make_unique<Result>();
    for (size_t q=0;q<count;++q) {
        const auto a=windows[q*2],b=windows[q*2+1];
        if (a<0 || b<a || b>limit) return 2;
        const auto total=thread.measure(a,b);
        result->columns[0].insert(result->columns[0].end(),total.begin(),total.end());
        if (b==a) continue;
        const auto stop=static_cast<size_t>(std::lower_bound(thread.starts.begin(),thread.starts.end(),b)-thread.starts.begin());
        std::vector<size_t> selected;
        thread.select(1,0,thread.tree_size*32,stop,a,selected);
        std::sort(selected.begin(),selected.end());
        std::unordered_map<int64_t,int64_t> names;
        for (auto f:selected) {
            const auto& row=thread.calls[f];const auto x=std::max(a,row[0]),y=std::min(b,row[1]);
            const auto states=thread.measure(x,y);
            auto& keys=result->columns[1];keys.insert(keys.end(),{static_cast<int64_t>(q),static_cast<int64_t>(f)});
            auto& calls=result->columns[2];
            const auto inserted=names.emplace(row[5],static_cast<int64_t>(names.size()));
            if (inserted.second) result->columns[5].insert(result->columns[5].end(),{static_cast<int64_t>(q),row[5]});
            calls.insert(calls.end(),{x,y,states[0],row[2],row[3],row[4],inserted.first->second,row[6],states[5]==0?int64_t(1):int64_t(0)});
            result->columns[3].insert(result->columns[3].end(),states.begin(),states.end());
        }
        const auto& running=(*thread.axes)[0];
        auto lo=static_cast<size_t>(std::upper_bound(running.ends.begin(),running.ends.end(),a)-running.ends.begin());
        for (;lo<running.starts.size() && running.starts[lo]<b;++lo)
            result->columns[4].insert(result->columns[4].end(),{static_cast<int64_t>(q),
                std::max(a,running.starts[lo]),std::min(b,running.ends[lo])});
    }
    *output=result.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_source_scope_query(const void* handle,const void* source,
        int64_t excluded,const int64_t* scopes,size_t count,void** output) try {
    if (!handle || !output || (count&&!scopes)) return 2;
    *output=nullptr;std::vector<int64_t> windows,competing;
    const auto& thread=*static_cast<const ThreadHandle*>(handle)->thread;
    const auto& runnable=(*thread.axes)[1];
    for (size_t q=0;q<count;++q) {
        const auto a=scopes[q*3],b=scopes[q*3+1],deep=scopes[q*3+2];
        if (a<0 || b<a || b>limit || deep<0 || deep>1) return 2;
        windows.insert(windows.end(),{a,b});
        if (!source || !deep) continue;
        competing.insert(competing.end(),{a,b,static_cast<int64_t>(q),0});
        auto position=static_cast<size_t>(std::upper_bound(runnable.ends.begin(),runnable.ends.end(),a)-runnable.ends.begin());
        for (;position<runnable.starts.size() && runnable.starts[position]<b;++position) {
            const auto left=std::max(a,runnable.starts[position]),right=std::min(b,runnable.ends[position]);
            if (right>left) competing.insert(competing.end(),{left,right,static_cast<int64_t>(q),1});
        }
    }
    void* raw=nullptr;const auto code=query_thread(handle,windows.data(),count,&raw);
    if (code) return code;
    auto result=std::unique_ptr<Result>(static_cast<Result*>(raw));
    if (source && !competing.empty()) {
        const auto status=perfsage::running_scope_rows(source,excluded,competing.data(),competing.size()/4,result->columns[6]);
        if (status) return status;
    }
    *output=result.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_trace_result_view(const void* handle,int64_t column,
        const int64_t** output,size_t* count) {
    if (!handle || !output || !count || column<0 || column>=7) return 2;
    const auto& rows=static_cast<const Result*>(handle)->columns[static_cast<size_t>(column)];
    *output=rows.data();*count=rows.size();return 0;
}
PERFSAGE_KERNEL void perfsage_trace_result_free(void* handle) {delete static_cast<Result*>(handle);}

PERFSAGE_KERNEL int perfsage_query_session_abi() {return 1;}
void* perfsage::trace_query_session_lazy(const std::vector<int64_t>& tids,
        std::function<void*(int64_t)> lookup) {
    if(!lookup)throw std::invalid_argument("lazy query session requires a native thread lookup");
    auto session=std::make_unique<QuerySession>();
    session->threads.resize(tids.size());session->tids=tids;session->lookup=std::move(lookup);
    return session.release();
}
PERFSAGE_KERNEL int perfsage_query_session_open(const void* const* handles,size_t count,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (count&&!handles) return 2;
    auto session=std::make_unique<QuerySession>();
    session->threads.reserve(count);
    for (size_t i=0;i<count;++i) {
        if (!handles[i]) return 2;
        session->threads.push_back(*static_cast<const ThreadHandle*>(handles[i]));
    }
    *output=session.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_query_session_free(void* handle) {delete static_cast<QuerySession*>(handle);}
PERFSAGE_KERNEL int perfsage_query_session_execute(const void* handle,
        const PerfsageSourceQuery* requests,size_t count,void** output) try {
    if ((count&&!output)) return 2;
    for (size_t i=0;i<count;++i) output[i]=nullptr;
    if (!handle || (count&&!requests)) return 2;
    const auto& session=*static_cast<const QuerySession*>(handle);
    std::vector<std::unique_ptr<Result>> results;
    results.reserve(count);
    for (size_t i=0;i<count;++i) {
        const auto& request=requests[i];
        if (request.thread>=session.threads.size()) return 2;
        void* result=nullptr;
        const auto thread=session.resolve(request.thread);
        const auto code=perfsage_source_scope_query(&thread,
            request.running_source,request.excluded,request.scopes,request.count,&result);
        if (code) return code;
        results.emplace_back(static_cast<Result*>(result));
    }
    for (size_t i=0;i<count;++i) output[i]=results[i].release();
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_sleep_aggregate(const int64_t* segments,size_t n,
        const int64_t* ranks,size_t m,const int64_t* spans,size_t k,void** output) try {
    if (!output || (n&&!segments) || (m&&!ranks) || (k&&!spans)) return 2;
    *output=nullptr;auto result=std::make_unique<Result>();std::vector<size_t> order(n);
    std::iota(order.begin(),order.end(),size_t(0));
    std::stable_sort(order.begin(),order.end(),[&](auto a,auto b){
        const auto da=segments[a*2+1]-segments[a*2],db=segments[b*2+1]-segments[b*2];
        return da!=db?da>db:segments[a*2]<segments[b*2];});
    struct Group {int64_t tid,depth,direct=0,responsibility=0,delegated=0,contribution=0,representative=-1;std::vector<int64_t> members;std::vector<perfsage::Span> spans;};
    std::unordered_map<int64_t,size_t> codes;std::vector<Group> groups;
    std::unordered_map<int64_t,std::vector<perfsage::Span>> intervals;
    for (size_t i=0;i<k;++i) {
        if (spans[i*3]<0 || static_cast<size_t>(spans[i*3])>=m) return 2;
        intervals[spans[i*3]].emplace_back(spans[i*3+1],spans[i*3+2]);
    }
    std::vector<std::vector<size_t>> by_segment(n);
    for (size_t i=0;i<m;++i) {
        if (ranks[i*7]<0 || static_cast<size_t>(ranks[i*7])>=n) return 2;
        by_segment[static_cast<size_t>(ranks[i*7])].push_back(i);
    }
    for (auto segment:order) {
        result->columns[3].push_back(static_cast<int64_t>(segment));
        for (auto index:by_segment[segment]) {
            const auto row=ranks+index*7;size_t code;
            auto found=codes.find(row[1]);
            if (found==codes.end()) {code=groups.size();codes[row[1]]=code;groups.push_back({row[1],row[2],0,0,0,0,-1,{},{}});}
            else code=found->second;
            auto& group=groups[code];group.depth=std::min(group.depth,row[2]);group.direct|=row[3];
            for (const auto value:{row[4],row[5]}) if (value<0 || value>limit) return 2;
            if (row[4]>limit-group.responsibility || row[5]>limit-group.delegated) return 2;
            group.responsibility+=row[4];group.delegated+=row[5];group.members.push_back(static_cast<int64_t>(index));
            const auto& source=intervals[index];group.spans.insert(group.spans.end(),source.begin(),source.end());
            const auto previous=group.representative;
            if (previous<0 || std::make_pair(row[6],segments[segment*2+1])>
                std::make_pair(ranks[previous*7+6],segments[ranks[previous*7]*2+1])) group.representative=static_cast<int64_t>(index);
        }
    }
    for (auto& group:groups) {
        group.spans=perfsage::interval_union(std::move(group.spans));
        for (auto [a,b]:group.spans) {if (b-a>limit-group.contribution) return 2;group.contribution+=b-a;}
    }
    std::stable_sort(groups.begin(),groups.end(),[](const auto& a,const auto& b){
        return std::make_tuple(-a.contribution,a.depth,a.tid)<std::make_tuple(-b.contribution,b.depth,b.tid);});
    for (size_t i=0;i<groups.size();++i) {
        const auto& group=groups[i];result->columns[0].insert(result->columns[0].end(),
            {group.tid,group.depth,group.direct,group.responsibility,group.delegated,group.contribution,group.representative});
        for (auto [a,b]:group.spans) result->columns[1].insert(result->columns[1].end(),{static_cast<int64_t>(i),a,b});
        for (auto member:group.members) result->columns[2].insert(result->columns[2].end(),{static_cast<int64_t>(i),member});
    }
    *output=result.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_wait_graph_source_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_wait_graph_from_source(const void* source,const int64_t* wakes,size_t n,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!source || (n&&!wakes) ||
        n>std::numeric_limits<size_t>::max()/6) return 2;
    const auto& owned=*static_cast<const perfsage::StateSourceHandle*>(source);
    if (!owned || !owned->narrow) return 2;
    auto graph=std::make_unique<Graph>();
    for (size_t i=0;i<owned->axes.size();++i) {
        auto thread=std::make_shared<Thread>();
        thread->axes=owned->axes[i];
        graph->threads[owned->tids[i]]=std::move(thread);
    }
    for (size_t i=0;i<n;++i) {
        std::array<int64_t,6> row{};std::copy(wakes+i*6,wakes+(i+1)*6,row.begin());
        if (row[1]<0 || row[2]<row[1] || row[2]>limit) return 2;
        graph->wakes[row[0]].rows.push_back(row);
    }
    // Preserve source-order ties and original edge order after range selection.
    for (auto& item:graph->wakes) item.second.build();
    *output=graph.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_wait_graph_free(void* handle) {delete static_cast<Graph*>(handle);}

PERFSAGE_KERNEL int perfsage_wait_graph_query(const void* handle,const int64_t* frontier,size_t count,
        const int64_t* prior,size_t seen_count,size_t prior_nodes,int64_t max_depth,int64_t max_nodes,
        int64_t latest,void** output) try {
    if (!handle || !output || (count&&!frontier) || (seen_count&&!prior) || max_depth<0 || max_nodes<0) return 2;
    *output=nullptr;const auto& graph=*static_cast<const Graph*>(handle);
    std::deque<std::array<int64_t,4>> queue;
    std::set<std::tuple<int64_t,int64_t,int64_t>> seen;
    for (size_t i=0;i<seen_count;++i) seen.emplace(prior[i*3],prior[i*3+1],prior[i*3+2]);
    for (size_t i=0;i<count;++i) {
        std::array<int64_t,4> row{};std::copy(frontier+i*4,frontier+(i+1)*4,row.begin());
        if (row[1]<0 || row[2]<row[1] || row[2]>limit || row[3]<0) return 2;
        queue.push_back(row);
    }
    auto result=std::make_unique<Result>();size_t nodes=prior_nodes;bool truncated=false;
    while (!queue.empty()) {
        const auto row=queue.front();queue.pop_front();
        const auto tid=row[0],a=row[1],b=row[2],depth=row[3];
        const auto identity=std::make_tuple(tid,a,b);
        if (seen.count(identity)) continue;
        if (nodes>=static_cast<size_t>(max_nodes)) {queue.push_front(row);truncated=true;break;}
        seen.insert(identity);++nodes;
        auto& node=result->columns[0];node.insert(node.end(),row.begin(),row.end());
        std::array<int64_t,6> totals{};
        const auto thread=graph.threads.find(tid);
        if (thread!=graph.threads.end()) totals=thread->second->measure(a,b);
        node.insert(node.end(),totals.begin(),totals.begin()+5);
        if (depth>=max_depth) continue;
        const auto found=graph.wakes.find(tid);
        if (found==graph.wakes.end()) continue;
        const auto& index=found->second;
        const auto& wakes=index.rows;
        const auto stop=std::lower_bound(wakes.begin(),wakes.end(),b,
            [](const auto& wake,int64_t value){return wake[1]<value;});
        std::vector<const std::array<int64_t,6>*> selected;
        index.select(1,0,index.tree_size*64,static_cast<size_t>(stop-wakes.begin()),a,selected);
        std::sort(selected.begin(),selected.end(),[](const auto* x,const auto* y){return (*x)[5]<(*y)[5];});
        if (latest && depth==0 && !selected.empty()) {
            const auto last=*std::max_element(selected.begin(),selected.end(),[](const auto* x,const auto* y){
                return std::make_pair((*x)[2],(*x)[4])<std::make_pair((*y)[2],(*y)[4]);});
            selected={last};
        }
        for (const auto* event:selected) {
            const auto left=std::max(a,(*event)[1]),right=std::min(b,(*event)[2]);
            const auto waker=(*event)[3];
            result->columns[1].insert(result->columns[1].end(),{(*event)[5],tid,waker,left,right,depth+1});
            queue.push_back({waker,left,right,depth+1});
        }
    }
    for (const auto& row:queue) result->columns[2].insert(result->columns[2].end(),row.begin(),row.end());
    result->columns[3].push_back(truncated?1:0);
    *output=result.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_wait_rank(const int64_t* edges,size_t count,int64_t root,void** output) try {
    if (!output || (count&&!edges)) return 2;*output=nullptr;
    struct Group {int64_t tid=0,depth=0,direct=0;std::vector<perfsage::Span> spans,exclusive;int64_t responsibility=0,contribution=0,a=0,b=0;};
    std::unordered_map<int64_t,Group> groups;
    std::unordered_map<int64_t,std::vector<perfsage::Span>> delegated;
    for (size_t i=0;i<count;++i) {
        const auto* row=edges+i*6;const auto tid=row[0],wakee=row[1],a=row[2],b=row[3],depth=row[4];
        if (tid==root) continue;
        if (a<0 || b<a || b>limit) return 2;
        auto inserted=groups.emplace(tid,Group{});auto& group=inserted.first->second;
        if (inserted.second) {group.tid=tid;group.depth=depth;}
        group.depth=std::min(group.depth,depth);group.direct=group.direct||wakee==root;
        group.spans.emplace_back(a,b);
        if (wakee!=root && row[5]) delegated[wakee].emplace_back(a,b);
    }
    std::vector<Group> ranked;
    for (auto& item:groups) {
        auto& group=item.second;auto spans=perfsage::interval_union(std::move(group.spans));
        auto cuts=perfsage::interval_union(std::move(delegated[group.tid]));
        size_t first=0;
        for (const auto& span:spans) {
            group.responsibility+=span.second-span.first;auto cursor=span.first;
            while (first<cuts.size() && cuts[first].second<=cursor) ++first;
            for (size_t i=first;i<cuts.size() && cuts[i].first<span.second;++i) {
                if (cuts[i].first>cursor) group.exclusive.emplace_back(cursor,std::min(cuts[i].first,span.second));
                cursor=std::max(cursor,cuts[i].second);if (cursor>=span.second) break;
            }
            if (cursor<span.second) group.exclusive.emplace_back(cursor,span.second);
        }
        for (const auto& span:group.exclusive) {
            group.contribution+=span.second-span.first;
            if (std::make_pair(span.second-span.first,span.second)>std::make_pair(group.b-group.a,group.b)) {
                group.a=span.first;group.b=span.second;
            }
        }
        if (group.contribution) ranked.push_back(std::move(group));
    }
    std::sort(ranked.begin(),ranked.end(),[](const auto& a,const auto& b){
        return std::make_tuple(-a.contribution,a.depth,a.tid)<std::make_tuple(-b.contribution,b.depth,b.tid);});
    auto result=std::make_unique<Result>();
    for (size_t i=0;i<ranked.size();++i) {
        const auto& group=ranked[i];
        result->columns[0].insert(result->columns[0].end(),{group.tid,group.depth,group.direct,group.responsibility,
            group.responsibility-group.contribution,group.contribution,group.a,group.b});
        for (const auto& span:group.exclusive) result->columns[1].insert(result->columns[1].end(),{static_cast<int64_t>(i),span.first,span.second});
    }
    *output=result.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_sleep_source_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_sleep_source_create(const void* graph,const int64_t* episodes,size_t n,
        const int64_t* flags,size_t m,void** output) try {
    if (!output) return 2;*output=nullptr;
    if (!graph || (n&&!episodes) || (m&&!flags) || n>SIZE_MAX/4 || m>SIZE_MAX/2) return 2;
    auto source=std::make_unique<SleepSource>();source->graph=static_cast<const Graph*>(graph);
    for (size_t i=0;i<n;++i) {
        const auto* row=episodes+i*4;
        if (row[1]<0 || row[2]<0 || row[3]<row[2] || row[3]>limit) return 2;
        source->episodes[row[0]].rows.push_back({row[1],row[2],row[3]});
    }
    for (auto& entry:source->episodes) entry.second.build();
    source->flags.assign(m,-1);
    for (size_t i=0;i<m;++i) {
        if (flags[i*2]<0 || static_cast<size_t>(flags[i*2])>=m || flags[i*2+1]<0 || flags[i*2+1]>1 ||
                source->flags[static_cast<size_t>(flags[i*2])]!=-1) return 2;
        source->flags[static_cast<size_t>(flags[i*2])]=flags[i*2+1];
    }
    *output=source.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_sleep_source_free(void* handle) {delete static_cast<SleepSource*>(handle);}

namespace {
int restore_or_continue_graph(const void* graph,const PerfsageWaitGraphState& saved,
        int64_t graph_depth,int64_t latest,int64_t& remaining,Result& output,size_t& added_nodes) {
    if(saved.tid<=0||saved.start<0||saved.end<=saved.start||saved.end>limit||
            (saved.node_count&&!saved.nodes)||(saved.edge_count&&!saved.edges)||
            (saved.frontier_count&&!saved.frontier)||(saved.ranking_count&&!saved.ranking)||
            (saved.contribution_span_count&&!saved.contribution_spans)||
            saved.node_count>SIZE_MAX/9||saved.edge_count>SIZE_MAX/6||
            saved.frontier_count>SIZE_MAX/4||saved.ranking_count>SIZE_MAX/8||
            saved.contribution_span_count>SIZE_MAX/3||saved.truncated<0||saved.truncated>1)return 2;
    std::vector<int64_t> seen;seen.reserve(saved.node_count*3);
    output.columns[0].reserve(saved.node_count*9);
    output.columns[1].reserve(saved.edge_count*6);
    if(saved.node_count)std::copy(saved.nodes,saved.nodes+saved.node_count*9,
        std::back_inserter(output.columns[0]));
    if(saved.edge_count)std::copy(saved.edges,saved.edges+saved.edge_count*6,
        std::back_inserter(output.columns[1]));
    std::set<std::tuple<int64_t,int64_t,int64_t>> unique_nodes;
    for(size_t i=0;i<saved.node_count;++i) {
        const auto* row=saved.nodes+i*9;
        if(row[0]<=0||row[1]<0||row[2]<row[1]||row[2]>limit||row[3]<0||
                (i==0&&(row[0]!=saved.tid||row[1]!=saved.start||row[2]!=saved.end||row[3]!=0)))return 2;
        if(!unique_nodes.emplace(row[0],row[1],row[2]).second)return 2;
        seen.insert(seen.end(),{row[0],row[1],row[2]});
    }
    for(size_t i=0;i<saved.frontier_count;++i) {
        const auto* row=saved.frontier+i*4;
        if(row[0]<=0||row[1]<0||row[2]<row[1]||row[2]>limit||row[3]<0)return 2;
    }
    if((saved.frontier_count!=0)!=(saved.truncated!=0))return 2;
    if(saved.node_count==0&&saved.frontier_count) {
        const auto* row=saved.frontier;
        if(row[0]!=saved.tid||row[1]!=saved.start||row[2]!=saved.end||row[3]!=0)return 2;
    }
    if(saved.frontier_count==0) {
        output.columns[3].push_back(0);return 0;
    }
    if(remaining<0)return 2;
    if(remaining==0) {
        output.columns[2].assign(saved.frontier,saved.frontier+saved.frontier_count*4);
        output.columns[3].push_back(1);return 0;
    }
    if(saved.node_count>static_cast<size_t>(std::numeric_limits<int64_t>::max()-remaining))return 2;
    void* handle=nullptr;
    const auto max_nodes=static_cast<int64_t>(saved.node_count)+remaining;
    const auto code=perfsage_wait_graph_query(graph,saved.frontier,saved.frontier_count,
        seen.data(),seen.size()/3,saved.node_count,graph_depth,max_nodes,latest,&handle);
    if(code)return code;
    std::unique_ptr<Result> delta(static_cast<Result*>(handle));
    if(!delta||delta->columns[0].size()%9||delta->columns[1].size()%6||delta->columns[2].size()%4||
            delta->columns[3].size()!=1)return 4;
    added_nodes=delta->columns[0].size()/9;
    if(added_nodes>static_cast<size_t>(remaining))return 2;
    remaining-=static_cast<int64_t>(added_nodes);
    output.columns[0].insert(output.columns[0].end(),delta->columns[0].begin(),delta->columns[0].end());
    output.columns[1].insert(output.columns[1].end(),delta->columns[1].begin(),delta->columns[1].end());
    output.columns[2]=std::move(delta->columns[2]);
    output.columns[3].push_back(delta->columns[3][0]);
    return 0;
}
}

static int sleep_source_plan_impl(const void* handle,int64_t tid,int64_t start,int64_t end,
        const int64_t* scopes,size_t count,const int64_t* ancestry,size_t ancestors,
        int64_t depth,int64_t budget,int64_t minimum,int64_t graph_depth,int64_t graph_nodes,
        const PerfsageWaitGraphState* graph_states,size_t graph_state_count,
        int64_t* additional_graph_nodes,void** output) try {
    if (!output) return 2;*output=nullptr;
    if (!handle || start<0 || end<=start || end>limit || depth<0 || graph_depth<0 || graph_nodes<0 ||
            minimum<-limit || minimum>limit || (count&&!scopes) || (ancestors&&!ancestry) || count>SIZE_MAX/2) return 2;
    for (size_t i=0;i<count;++i)
        if (scopes[i*2]<0 || scopes[i*2+1]<=scopes[i*2] || scopes[i*2+1]>limit) return 2;
    const auto& source=*static_cast<const SleepSource*>(handle);
    std::map<std::tuple<int64_t,int64_t,int64_t>,const PerfsageWaitGraphState*> graph_state_index;
    if(additional_graph_nodes)for(size_t i=0;i<graph_state_count;++i) {
        const auto& state=graph_states[i];
        if(state.tid<=0||state.start<0||state.end<=state.start||state.end>limit||
                !graph_state_index.emplace(std::make_tuple(state.tid,state.start,state.end),&state).second)
            return 2;
    }
    auto plan=std::make_unique<SleepPlan>();std::vector<int64_t> path,selected;
    if (ancestors) path.assign(ancestry,ancestry+ancestors);
    if (count) selected.assign(scopes,scopes+count*2);else selected={start,end};
    int64_t parent=-1;
    for (;;) {
        const auto id=static_cast<int64_t>(plan->nodes.size());
        const int64_t stop=std::find(path.begin(),path.end(),tid)!=path.end()?1:
            path.size()>=static_cast<size_t>(depth)?2:budget<=0?3:0;
        plan->metadata.columns[0].insert(plan->metadata.columns[0].end(),{id,tid,start,end,stop,-1});
        const auto request_start=static_cast<int64_t>(plan->metadata.columns[2].size()/5);
        plan->metadata.columns[3].insert(plan->metadata.columns[3].end(),{request_start,0});
        if (parent>=0) plan->metadata.columns[0][static_cast<size_t>(parent)*6+5]=id;
        plan->nodes.emplace_back();auto& node=plan->nodes.back();
        node.extras.columns[3].push_back(-1);
        if (stop) break;
        --budget;int64_t skipped=0;
        std::vector<int64_t> bounds,aggregate_ranks,aggregate_spans;
        const auto found=source.episodes.find(tid);
        std::vector<const std::array<int64_t,3>*> episodes;
        if (found!=source.episodes.end()) {
            const auto& index=found->second;
            const auto stop=std::lower_bound(index.rows.begin(),index.rows.end(),end,
                [](const auto& row,int64_t value){return row[1]<value;});
            index.select(1,0,index.tree_size*64,static_cast<size_t>(stop-index.rows.begin()),start,episodes);
            std::sort(episodes.begin(),episodes.end(),[](const auto* a,const auto* b){return (*a)[0]<(*b)[0];});
        }
        for (const auto* episode:episodes) {
            const auto& row=*episode;
            for (size_t i=0;i<selected.size();i+=2) {
                if (row[1]>=selected[i+1] || row[2]<=selected[i]) continue;
                const auto a=std::max({start,row[1],selected[i]}),b=std::min({end,row[2],selected[i+1]});
                if (b-a<minimum) {++skipped;continue;}
                if (b<a) return 2;
                const auto segment=static_cast<int64_t>(node.graphs.size());
                node.extras.columns[2].insert(node.extras.columns[2].end(),{row[0],a,b});
                bounds.insert(bounds.end(),{a,b});
                const int64_t frontier[]={tid,a,b,0};void* value=nullptr;
                const auto saved_state=graph_state_index.find(std::make_tuple(tid,a,b));
                const auto* saved=saved_state==graph_state_index.end()?nullptr:saved_state->second;
                Result* graph_result=nullptr;size_t newly_visited=0;bool can_reuse_rank=false;
                int code=0;
                if(saved) {
                    auto resumed=std::make_unique<Result>();
                    code=restore_or_continue_graph(source.graph,*saved,graph_depth,1,
                        *additional_graph_nodes,*resumed,newly_visited);
                    if(code)return code;
                    graph_result=resumed.release();can_reuse_rank=(newly_visited==0);
                } else if(additional_graph_nodes) {
                    code=perfsage_wait_graph_query(source.graph,frontier,1,nullptr,0,0,
                        graph_depth,*additional_graph_nodes,1,&value);
                    if(code)return code;
                    auto resumed=std::unique_ptr<Result>(static_cast<Result*>(value));
                    newly_visited=resumed->columns[0].size()/9;
                    if(newly_visited>size_t(*additional_graph_nodes))return 2;
                    *additional_graph_nodes-=static_cast<int64_t>(newly_visited);
                    graph_result=resumed.release();
                } else {
                    code=perfsage_wait_graph_query(source.graph,frontier,1,nullptr,0,0,
                        graph_depth,graph_nodes,1,&value);
                    if(code)return code;
                    graph_result=static_cast<Result*>(value);
                }
                std::unique_ptr<Result> graph(graph_result);
                if(!graph)return 2;
                std::vector<int64_t> edges;
                for (size_t j=0;j<graph->columns[1].size();j+=6) {
                    const auto* edge=graph->columns[1].data()+j;
                    if (edge[0]<0 || static_cast<size_t>(edge[0])>=source.flags.size()) return 2;
                    edges.insert(edges.end(),{edge[2],edge[1],edge[3],edge[4],edge[5],source.flags[static_cast<size_t>(edge[0])]});
                }
                std::unique_ptr<Result> rank;
                if(can_reuse_rank&&saved) {
                    rank=std::make_unique<Result>();
                    if(saved->ranking_count)rank->columns[0].assign(saved->ranking,
                        saved->ranking+saved->ranking_count*8);
                    if(saved->contribution_span_count)rank->columns[1].assign(saved->contribution_spans,
                        saved->contribution_spans+saved->contribution_span_count*3);
                } else {
                    code=perfsage_wait_rank(edges.data(),edges.size()/6,tid,&value);
                    if(code)return code;
                    rank.reset(static_cast<Result*>(value));
                }
                const auto rank_offset=static_cast<int64_t>(aggregate_ranks.size()/7);
                for (size_t j=0;j<rank->columns[0].size();j+=8) {
                    const auto* item=rank->columns[0].data()+j;
                    aggregate_ranks.insert(aggregate_ranks.end(),{segment,item[0],item[1],item[2],item[3],item[4],item[5]});
                }
                for (size_t j=0;j<rank->columns[1].size();j+=3) {
                    const auto* item=rank->columns[1].data()+j;
                    aggregate_spans.insert(aggregate_spans.end(),{rank_offset+item[0],item[1],item[2]});
                }
                node.graphs.push_back(std::move(graph));node.ranks.push_back(std::move(rank));
            }
        }
        node.extras.columns[0].push_back(skipped);void* value=nullptr;
        const auto code=perfsage_sleep_aggregate(bounds.data(),bounds.size()/2,aggregate_ranks.data(),
            aggregate_ranks.size()/7,aggregate_spans.data(),aggregate_spans.size()/3,&value);
        if (code) return code;
        node.aggregate.reset(static_cast<Result*>(value));
        if (node.aggregate->columns[0].empty()) break;
        const auto next_tid=node.aggregate->columns[0][0];std::array<int64_t,5> totals{};
        std::vector<int64_t> intervals;
        const auto thread=source.graph->threads.find(next_tid);
        for (size_t i=0;i<node.aggregate->columns[1].size();i+=3) {
            const auto* row=node.aggregate->columns[1].data()+i;
            if (row[0]!=0) continue;
            intervals.insert(intervals.end(),{row[1],row[2]});
            if (thread!=source.graph->threads.end()) {
                const auto measured=thread->second->measure(row[1],row[2]);
                for (size_t state=0;state<5;++state) {
                    if (measured[state]>limit-totals[state]) return 2;
                    totals[state]+=measured[state];
                }
            }
        }
        node.extras.columns[1].assign(totals.begin(),totals.end());
        // Investigation selection belongs to the source plan. Stable state
        // order resolves ties; any Sleep requires the complete upstream facts.
        const auto dominant=std::max_element(totals.begin(),totals.end());
        if (*dominant>0) {
            node.extras.columns[3][0]=std::distance(totals.begin(),dominant);
            const int64_t profile=totals[2]>0?5:node.extras.columns[3][0];
            for (size_t i=0;i<intervals.size();i+=2)
                plan->metadata.columns[2].insert(plan->metadata.columns[2].end(),
                    {id,next_tid,intervals[i],intervals[i+1],profile});
            plan->metadata.columns[3][static_cast<size_t>(id)*2+1]=
                static_cast<int64_t>(intervals.size()/2);
        }
        if (totals[2]<=0 || intervals.empty()) break;
        path.push_back(tid);tid=next_tid;selected=std::move(intervals);
        start=selected.front();end=selected.back();parent=id;
    }
    plan->metadata.columns[1].push_back(budget);*output=plan.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_sleep_source_plan(const void* handle,int64_t tid,int64_t start,int64_t end,
        const int64_t* scopes,size_t count,const int64_t* ancestry,size_t ancestors,
        int64_t depth,int64_t budget,int64_t minimum,int64_t graph_depth,int64_t graph_nodes,void** output) {
    return sleep_source_plan_impl(handle,tid,start,end,scopes,count,ancestry,ancestors,depth,budget,minimum,
        graph_depth,graph_nodes,nullptr,0,nullptr,output);
}

PERFSAGE_KERNEL int perfsage_sleep_source_view(const void* handle,int64_t node,int64_t segment,int64_t kind,
        int64_t column,const int64_t** values,size_t* count) {
    if (!handle || !values || !count || kind<0 || kind>1 || node<-1 || segment<-1) return 2;
    const auto& plan=*static_cast<const SleepPlan*>(handle);const Result* result=nullptr;
    if (node==-1) result=&plan.metadata;
    else {
        if (static_cast<size_t>(node)>=plan.nodes.size()) return 2;
        const auto& selected=plan.nodes[static_cast<size_t>(node)];
        if (segment==-1) result=kind?&selected.extras:selected.aggregate.get();
        else {
            if (static_cast<size_t>(segment)>=selected.graphs.size()) return 2;
            result=kind?selected.ranks[static_cast<size_t>(segment)].get():selected.graphs[static_cast<size_t>(segment)].get();
        }
    }
    return perfsage_trace_result_view(result,column,values,count);
}
PERFSAGE_KERNEL void perfsage_sleep_source_plan_free(void* handle) {delete static_cast<SleepPlan*>(handle);}

PERFSAGE_KERNEL int perfsage_investigation_source_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_investigation_source_open(const void* sleep,const void* query,
        const void* running,const int64_t* mapping,size_t count,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!sleep || !query || (count&&!mapping) || count>SIZE_MAX/3) return 2;
    auto source=std::make_unique<InvestigationSource>();
    source->sleep=static_cast<const SleepSource*>(sleep);
    source->query=*static_cast<const QuerySession*>(query);
    source->running=running;source->threads.reserve(count);
    for (size_t i=0;i<count;++i) {
        const auto* row=mapping+i*3;
        if (row[1]<-1 || (row[1]>=0 && static_cast<uint64_t>(row[1])>=source->query.threads.size()) ||
                row[2]<-1 || !source->threads.emplace(row[0],std::make_pair(row[1],row[2])).second) return 2;
    }
    *output=source.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_investigation_source_free(void* handle) {
    delete static_cast<InvestigationSource*>(handle);
}
PERFSAGE_KERNEL int perfsage_sleep_execution_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_sleep_continuation_abi() {return 1;}

static int sleep_source_execute_impl(const PerfsageSleepExecution* input,
        const PerfsageWaitGraphState* graph_states,size_t graph_state_count,
        int64_t additional_graph_nodes,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!input || !input->source_session) return 2;
    if ((graph_state_count&&!graph_states)||graph_state_count>SIZE_MAX/sizeof(PerfsageWaitGraphState)||
            additional_graph_nodes<-1)return 2;
    const auto& registered=*static_cast<const InvestigationSource*>(input->source_session);
    const auto& session=registered.query;
    const auto& source=*registered.sleep;
    const auto& threads=registered.threads;
    void* handle=nullptr;
    int code=0;
    if(additional_graph_nodes>=0) {
        auto remaining=additional_graph_nodes;
        code=sleep_source_plan_impl(registered.sleep,input->tid,input->start,input->end,
            input->scopes,input->scope_count,input->ancestry,input->ancestry_count,
            input->depth,input->budget,input->minimum,input->graph_depth,input->graph_nodes,
            graph_states,graph_state_count,&remaining,&handle);
    } else {
        code=perfsage_sleep_source_plan(registered.sleep,input->tid,input->start,input->end,
            input->scopes,input->scope_count,input->ancestry,input->ancestry_count,
            input->depth,input->budget,input->minimum,input->graph_depth,input->graph_nodes,&handle);
    }
    if (code) return code;
    auto plan=std::unique_ptr<SleepPlan>(static_cast<SleepPlan*>(handle));
    std::unordered_map<int64_t,size_t> groups;
    std::vector<std::vector<int64_t>> windows;
    const auto& requests=plan->metadata.columns[2];
    for (size_t i=0;i<requests.size();i+=5) {
        const auto tid=requests[i+1];
        const auto found=threads.find(tid);
        if (found==threads.end()) return 2;
        auto inserted=groups.emplace(tid,groups.size());
        if (inserted.second) {
            windows.emplace_back();
            plan->metadata.columns[4].insert(plan->metadata.columns[4].end(),{tid,found->second.first});
        }
        auto& selected=windows[inserted.first->second];
        plan->metadata.columns[5].insert(plan->metadata.columns[5].end(),{
            static_cast<int64_t>(inserted.first->second),static_cast<int64_t>(selected.size()/3)});
        selected.insert(selected.end(),{requests[i+2],requests[i+3],
            int64_t(requests[i+4]==1 || requests[i+4]==5)});
    }
    for (size_t group=0;group<windows.size();++group) {
        const auto tid=plan->metadata.columns[4][group*2];
        const auto spec=threads.at(tid);ThreadHandle state_only;
        const ThreadHandle* context=nullptr;
        if (spec.first>=0) {state_only=session.resolve(static_cast<size_t>(spec.first));context=&state_only;}
        else {
            const auto found=source.graph->threads.find(tid);
            if (found==source.graph->threads.end()) return 2;
            state_only.thread=found->second;context=&state_only;
        }
        void* facts=nullptr;
        const auto status=perfsage_source_scope_query(context,registered.running,spec.second,
            windows[group].data(),windows[group].size()/3,&facts);
        if (status) return status;
        plan->facts.emplace_back(static_cast<Result*>(facts));
    }
    *output=plan.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_sleep_source_execute(const PerfsageSleepExecution* input,void** output) {
    return sleep_source_execute_impl(input,nullptr,0,-1,output);
}

PERFSAGE_KERNEL int perfsage_sleep_source_continue(const PerfsageSleepExecution* input,
        const PerfsageWaitGraphState* graph_states,size_t graph_state_count,
        int64_t additional_graph_nodes,void** output) {
    if(!output)return 2;
    *output=nullptr;
    if(additional_graph_nodes<0)return 2;
    return sleep_source_execute_impl(input,graph_states,graph_state_count,additional_graph_nodes,output);
}
PERFSAGE_KERNEL int perfsage_sleep_source_take_fact(void* handle,size_t group,void** output) {
    if (!output) return 2;
    *output=nullptr;
    if (!handle) return 2;
    auto& plan=*static_cast<SleepPlan*>(handle);
    if (group>=plan.facts.size() || !plan.facts[group]) return 2;
    *output=plan.facts[group].release();return 0;
}

PERFSAGE_KERNEL int perfsage_d_wait_scope(const int64_t* rows,size_t count,const int64_t* lexical,
        size_t names,void** output) try {
    if (!output || (count&&!rows) || (names&&!lexical)) return 2;*output=nullptr;
    struct Caller {int64_t name=0,total=0;std::vector<perfsage::Span> intervals;};
    std::unordered_map<int64_t,Caller> groups;
    for (size_t i=0;i<count;++i) {
        const auto* row=rows+i*7;
        if (row[0]<0 || row[5] || row[6]) continue;
        if (static_cast<size_t>(row[0])>=names) return 2;
        auto& caller=groups[row[0]];caller.name=row[0];
        if (row[4] && row[2]>row[1]) caller.intervals.emplace_back(row[1],row[2]);
        else {
            if ((row[3]>0 && caller.total>std::numeric_limits<int64_t>::max()-row[3]) ||
                (row[3]<0 && caller.total<std::numeric_limits<int64_t>::min()-row[3])) return 2;
            caller.total+=row[3];
        }
    }
    std::vector<Caller> ranked;
    for (auto& item:groups) {
        auto& caller=item.second;caller.intervals=perfsage::interval_union(std::move(caller.intervals));
        for (const auto& span:caller.intervals) {
            const auto amount=span.second-span.first;
            if (caller.total>std::numeric_limits<int64_t>::max()-amount) return 2;
            caller.total+=amount;
        }
        ranked.push_back(std::move(caller));
    }
    std::sort(ranked.begin(),ranked.end(),[&](const auto& a,const auto& b){
        return a.total!=b.total?a.total>b.total:lexical[static_cast<size_t>(a.name)]<lexical[static_cast<size_t>(b.name)];});
    auto result=std::make_unique<Result>();
    for (size_t i=0;i<ranked.size();++i) {
        const auto& caller=ranked[i];result->columns[0].insert(result->columns[0].end(),{caller.name,caller.total});
        for (const auto& span:caller.intervals) result->columns[1].insert(result->columns[1].end(),{static_cast<int64_t>(i),span.first,span.second});
    }
    *output=result.release();return 0;
} catch (...) {return 4;}

namespace perfsage {
std::vector<int64_t> trace_preview_calls(const void* handle,int64_t start,int64_t end,
        size_t cap,const uint32_t* cancelled) {
    const auto poll=[&] {if(cancelled&&*cancelled)throw std::runtime_error("native analysis cancelled");};
    poll();if(!handle||start<0||end<=start||!cap)return {};
    const auto& thread=*static_cast<const ThreadHandle*>(handle)->thread;
    const auto stop=size_t(std::lower_bound(thread.starts.begin(),thread.starts.end(),end)-thread.starts.begin());
    std::vector<int64_t> selected;selected.reserve(cap);size_t visits=0;
    std::function<void(size_t,size_t,size_t)> visit=[&](size_t node,size_t lo,size_t hi) {
        if((visits++&255u)==0u)poll();
        if(selected.size()>=cap||lo>=stop||thread.maxima[node]<=start)return;
        if(node>=thread.tree_size) {
            for(size_t i=lo;i<std::min(stop,hi)&&selected.size()<cap;++i) {
                const auto index=thread.order[i];const auto& call=thread.calls[index];
                if(call[6]&&call[1]>start&&call[1]>call[0])selected.push_back(int64_t(index));
            }
            return;
        }
        const auto mid=(lo+hi)/2;visit(node*2,lo,mid);visit(node*2+1,mid,hi);
    };
    visit(1,0,thread.tree_size*32);poll();return selected;
}
}
