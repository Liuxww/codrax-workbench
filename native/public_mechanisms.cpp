#include "kernel_api.h"
#include "interval_sets.h"
#include "transaction_identity.h"
#include "ffrt_markers.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <limits>
#include <map>
#include <string_view>
#include <vector>

// Reviewed source baseline: AOSP android-16.0.0_r1 (peeled commit
// 99b01a65cc4c104933788b3143285ab6bae65827), OpenHarmony 6.0 component commits
// recorded in knowledge/public_mechanism_baseline.json. These are measured
// stage facts, not claims that a vendor build equals upstream or that GPU is slow.
struct PublicFunction {
    int64_t start,end,tid,complete;
    const char* name;
    const int64_t* states;size_t state_count; // state,start,end; same five-state contract
};
namespace {
constexpr int64_t bound=9007199254740991LL;
bool valid(int64_t v) {return v>=-bound && v<=bound;}
bool named(std::string_view value,std::string_view name) {
    const auto text=value.compare(0,2,"H:")==0?value.substr(2):value;
    return text==name || (text.compare(0,name.size(),name)==0 && text.size()>name.size() &&
        (text[name.size()]==' ' || text[name.size()]=='|' || text[name.size()]=='(' || text[name.size()]=='['));
}
bool ffrt_executor(std::string_view text) {
    uint64_t gid=0;
    return perfsage::ffrt_marker(text,gid)==perfsage::FfrtMarker::execution;
}
}
PERFSAGE_KERNEL int perfsage_public_mechanisms_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_public_mechanisms_needs_states(const char* name) {
    if(!name)return 0;
    const std::string_view raw(name),clean=raw.compare(0,2,"H:")==0?raw.substr(2):raw;
    if(ffrt_executor(raw))return 1;
    if(clean.compare(0,18,"CommitLayers rate:")==0)return 1;
    for(const auto* symbol:{"postAndWait","syncFrameState","FlushLayoutTask","FlushRenderTask","RSMainThread::ProcessCommandUni","CommitLayers rate:"})
        if(named(name,symbol))return 1;
    return 0;
}
PERFSAGE_KERNEL int perfsage_transaction_identities(const char* const* names,size_t count,
        uint64_t* output,size_t capacity,size_t* written) try {
    if((count&&!names)||!output||!written)return 2;
    std::vector<uint64_t> packed;
    for(size_t i=0;i<count;++i){
        if(!names[i])return 2;
        std::vector<perfsage::TransactionIdentity> rows;
        const auto valid=perfsage::transaction_identities(names[i],rows);
        packed.push_back(valid?1:0);packed.push_back(valid?rows.size():0);
        if(valid)for(const auto& row:rows){packed.push_back(row.first);packed.push_back(row.second);}
    }
    *written=packed.size();if(capacity<packed.size())return 3;
    std::copy(packed.begin(),packed.end(),output);return 0;
} catch(const std::bad_alloc&){return 4;} catch(...){return 2;}
PERFSAGE_KERNEL const char* perfsage_public_mechanisms_baseline() {
    return "48b2bd978cef95c77903642a58870f96bfb30c00dcad7baf82486019d3cf048d";
}
PERFSAGE_KERNEL int perfsage_public_mechanisms(const PublicFunction* functions,size_t count,
    int64_t start,int64_t end,int64_t minimum,int64_t frame_id,int64_t main_tid,int64_t render_tid,int64_t analysis_tid,
    int64_t* output,size_t capacity,size_t* written) try {
    if (!written || !output || !valid(start) || !valid(end) || end<=start || minimum<1 || !valid(minimum)
        || (count&&!functions) || count>static_cast<size_t>(std::numeric_limits<int64_t>::max()))return 2;
    *written=0;
    std::map<int64_t,std::vector<perfsage::Span>> ui_contexts;
    for (size_t i=0;i<count;++i) {
        const auto& f=functions[i];
        if (!f.name || !valid(f.start) || !valid(f.end) || f.end<f.start || (f.state_count&&!f.states)
            || f.state_count>std::numeric_limits<size_t>::max()/3)return 2;
        for (size_t j=0;j<f.state_count;++j) {
            const auto* state=f.states+j*3;
            if(state[0]<0 || state[0]>4 || !valid(state[1]) || !valid(state[2]) || state[2]<state[1])return 2;
        }
        if(f.complete && named(f.name,"UITaskScheduler::FlushTask"))ui_contexts[f.tid].emplace_back(f.start,f.end);
    }
    for(auto& entry:ui_contexts) {
        auto& ranges=entry.second;std::sort(ranges.begin(),ranges.end());
        for(size_t i=1;i<ranges.size();++i)ranges[i].second=std::max(ranges[i].second,ranges[i-1].second);
    }
    std::array<std::vector<perfsage::Span>,7> spans;
    std::array<std::vector<int64_t>,7> markers;
    for (size_t i=0;i<count;++i) {
        const auto& f=functions[i];if(!f.complete)continue;
        const std::string_view name(f.name);int rule=-1;
        const bool linked=frame_id>=0 && main_tid>=0 && render_tid>=0 && main_tid!=render_tid;
        if(linked && f.tid==main_tid && named(name,"postAndWait"))rule=0;
        else if(linked && f.tid==render_tid && named(name,"syncFrameState"))rule=1;
        else if(named(name,"FlushLayoutTask") || named(name,"FlushRenderTask")) {
            const auto entry=ui_contexts.find(f.tid);
            if(entry!=ui_contexts.end()) {
                const auto& ranges=entry->second;
                auto parent=std::upper_bound(ranges.begin(),ranges.end(),f.start,
                    [](int64_t time,const perfsage::Span& span){return time<span.first;});
                if(parent!=ranges.begin() && std::prev(parent)->second>=f.end)
                    rule=named(name,"FlushLayoutTask")?2:3;
            }
        }
        if(named(name,"RSMainThread::ProcessCommandUni"))rule=4;
        const auto clean=name.compare(0,2,"H:")==0?name.substr(2):name;
        if(clean.compare(0,18,"CommitLayers rate:")==0)rule=5;
        if(analysis_tid>=0 && f.tid==analysis_tid && ffrt_executor(name))rule=6;
        if(rule<0)continue;
        bool found=false;
        for(size_t j=0;j<f.state_count;++j) {
            const auto* state=f.states+j*3;
            if((rule==0 && state[0]!=2) || (rule!=0 && state[0]!=0))continue;
            const auto a=std::max({start,f.start,state[1]}),b=std::min({end,f.end,state[2]});
            if(b>a){spans[rule].emplace_back(a,b);found=true;}
        }
        if(found)markers[rule].push_back(static_cast<int64_t>(i));
    }
    std::vector<int64_t> packed(1,0);
    for(size_t rule=0;rule<spans.size();++rule) {
        int64_t amount=0;
        for(const auto& span:perfsage::interval_union(std::move(spans[rule]))) {
            if(span.second-span.first>bound-amount)return 2;
            amount+=span.second-span.first;
        }
        if(amount<minimum)continue;
        std::stable_sort(markers[rule].begin(),markers[rule].end(),[&](int64_t x,int64_t y) {
            const auto& a=functions[x];const auto& b=functions[y];
            if(a.tid!=b.tid)return a.tid<b.tid;if(a.start!=b.start)return a.start<b.start;
            if(a.end!=b.end)return a.end<b.end;return std::string_view(a.name)<std::string_view(b.name);
        });
        ++packed[0];packed.insert(packed.end(),{static_cast<int64_t>(rule),amount,static_cast<int64_t>(markers[rule].size())});
        packed.insert(packed.end(),markers[rule].begin(),markers[rule].end());
    }
    *written=packed.size();if(capacity<packed.size())return 3;
    std::copy(packed.begin(),packed.end(),output);return 0;
} catch(const std::bad_alloc&) {return 4;} catch(...) {return 2;}
