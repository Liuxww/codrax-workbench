#include "mechanism_investigation.h"
#include "interval_sets.h"
#include <array>
#include <map>
#include <memory>
#include <numeric>
#include <stdexcept>
#include <limits>
namespace {
using perfsage::Span;
using Spans=std::vector<Span>;
struct Result {std::array<std::vector<int64_t>,9> columns;};
Spans overlap(Spans a,Spans b) {
    a=perfsage::interval_union(std::move(a));b=perfsage::interval_union(std::move(b));
    Spans out;size_t i=0,j=0;
    while (i<a.size() && j<b.size()) {
        const auto left=std::max(a[i].first,b[j].first),right=std::min(a[i].second,b[j].second);
        if (right>left) out.emplace_back(left,right);
        if (a[i].second<=b[j].second) ++i;else ++j;
    }
    return out;
}
int64_t duration(const Spans& spans) {
    int64_t total=0;
    for (auto [a,b]:spans) {
        if (b-a>9007199254740991LL-total) throw std::overflow_error("scope duration");
        total+=b-a;
    }
    return total;
}
void gc(const PerfsageMechanismScope& s,Result& out) {
    const auto f=s.gc_functions;Spans waits,executing,cached;
    for (size_t i=0;i<s.running_count;++i) cached.emplace_back(s.running[i*2],s.running[i*2+1]);
    std::map<int64_t,Spans> sleeping,running,segments;
    for (size_t i=0;i<s.gc_state_count;++i) {
        const auto r=s.gc_states+i*4;
        (r[1]==0?sleeping:running)[r[0]].emplace_back(r[2],r[3]);
    }
    for (size_t i=0;i<s.gc_segment_count;++i) {
        const auto r=s.gc_segments+i*3;segments[r[0]].emplace_back(r[1],r[2]);
    }
    std::vector<int64_t> collections;
    for (size_t i=0;i<s.gc_count;++i) {
        const auto r=f+i*6;
        if (r[0]!=0) continue;
        Spans bounds{{std::max(s.start,r[3]),std::min(s.end,r[4])}};
        if (r[1]==0) {
            auto exact=overlap(bounds,sleeping[i].empty()?segments[r[2]]:sleeping[i]);
            out.columns[1].insert(out.columns[1].end(),{0,0,static_cast<int64_t>(i)});
            waits.insert(waits.end(),exact.begin(),exact.end());
            if (exact.empty()) out.columns[4].push_back(static_cast<int64_t>(i));
        } else if (r[1]==1) {
            collections.push_back(static_cast<int64_t>(i));
            out.columns[1].insert(out.columns[1].end(),{1,0,static_cast<int64_t>(i)});
            auto exact=overlap(bounds,running[i].empty()?cached:running[i]);
            executing.insert(executing.end(),exact.begin(),exact.end());
        }
    }
    waits=perfsage::interval_union(std::move(waits));executing=perfsage::interval_union(std::move(executing));
    for (auto [a,b]:waits) out.columns[0].insert(out.columns[0].end(),{0,a,b});
    if (waits.empty()) {
        for (auto [a,b]:executing) out.columns[0].insert(out.columns[0].end(),{1,a,b});
        if (!collections.empty() && executing.empty()) out.columns[4].push_back(-1);
        return;
    }
    const auto wait_ns=duration(waits);
    for (size_t w=0;w<s.gc_worker_count;++w) {
        const auto group=s.gc_workers[w*2],contribution=s.gc_workers[w*2+1];
        if (contribution<=0) continue;
        std::vector<int64_t> selected,phases;
        for (size_t i=0;i<s.gc_count;++i) {
            const auto r=f+i*6;
            if (r[0]==group && r[1]==1 && !overlap(waits,{{r[3],r[4]}}).empty()) selected.push_back(static_cast<int64_t>(i));
        }
        if (selected.empty()) continue;
        for (size_t i=0;i<s.gc_count;++i) {
            const auto r=f+i*6;
            if (r[0]!=group || r[1]!=2) continue;
            if (std::any_of(selected.begin(),selected.end(),[&](int64_t index){
                    const auto c=f+index*6;return c[3]<=r[3] && r[3]<r[4] && r[4]<=c[4];})) phases.push_back(static_cast<int64_t>(i));
        }
        std::stable_sort(phases.begin(),phases.end(),[&](auto a,auto b){return f[a*6+5]>f[b*6+5];});
        if (phases.size()>3) phases.resize(3);
        out.columns[2].insert(out.columns[2].end(),{group,selected[0],std::min(wait_ns,contribution)});
        for (auto index:selected) out.columns[1].insert(out.columns[1].end(),{2,group,index});
        for (auto index:phases) out.columns[1].insert(out.columns[1].end(),{3,group,index});
    }
}
struct Cause {int64_t kind,source,index,impact;bool merged=false;Spans spans;std::vector<int64_t> markers;};
void network(const PerfsageMechanismScope& s,Result& out) {
    std::vector<Cause> causes,functions;
    std::map<int64_t,Spans> dependencies,states;
    std::map<int64_t,std::map<int64_t,Spans>> phases;
    for (size_t i=0;i<s.link_count;++i) {
        const auto r=s.links+i*3;dependencies[r[0]].emplace_back(r[1],r[2]);
    }
    for (size_t i=0;i<s.phase_count;++i) {
        const auto r=s.phases+i*4;phases[r[0]][r[1]].emplace_back(r[2],r[3]);
    }
    for (size_t i=0;i<s.network_state_count;++i) {
        const auto r=s.network_states+i*3;states[r[0]].emplace_back(r[1],r[2]);
    }
    auto diagnostic=[&](int64_t reason,int64_t type,size_t index){out.columns[8].insert(out.columns[8].end(),{reason,type,static_cast<int64_t>(index)});};
    for (size_t i=0;i<s.request_count;++i) {
        const auto r=s.requests+i*6;
        if (!r[0]) {diagnostic(6,0,i);continue;}
        if (!r[1] || !r[2]) {diagnostic(0,0,i);continue;}
        if (r[1]==1 && !r[3]) {diagnostic(1,0,i);continue;}
        auto links=overlap(dependencies[i],{{std::max(s.network_start,r[4]),std::min(s.network_end,r[5])}});
        if (links.empty()) {diagnostic(2,0,i);continue;}
        Spans selected;int64_t amount=0,kind=6;
        for (const auto& entry:phases[i]) {
            auto exact=overlap(links,entry.second);const auto value=duration(exact);
            if (value>amount || (value==amount && entry.first>kind)) {amount=value;kind=entry.first;selected=std::move(exact);}
        }
        if (amount<s.network_minimum) {
            kind=6;selected=links;amount=duration(links);
            if (phases[i].empty()) diagnostic(3,0,i);
        }
        if (amount>=s.network_minimum) causes.push_back({kind,0,static_cast<int64_t>(i),amount,false,std::move(selected),{}});
    }
    for (size_t i=0;i<s.network_function_count;++i) {
        const auto r=s.network_functions+i*9;
        if (r[0]<0) {if (r[1]) diagnostic(0,2,i);continue;}
        if (r[2]) {diagnostic(0,2,i);continue;}
        if (r[3]) {diagnostic(4,1,i);continue;}
        if (!r[4]) continue;
        if (!r[5]) {diagnostic(5,1,i);continue;}
        const auto a=std::max(s.network_start,r[6]),b=std::min(s.network_end,r[7]);
        if (b<=a) continue;
        const auto measured=std::min(b-a,r[8]);
        if (measured<s.network_minimum) continue;
        auto exact=overlap({{a,b}},states[i]);const auto amount=exact.empty()?measured:duration(exact);
        if (amount>=s.network_minimum) functions.push_back({r[0],1,static_cast<int64_t>(i),amount,false,std::move(exact),{static_cast<int64_t>(i)}});
    }
    std::map<int64_t,std::vector<size_t>> groups;std::vector<int64_t> order;
    for (size_t i=0;i<functions.size();++i) {
        if (!groups.count(functions[i].kind)) order.push_back(functions[i].kind);
        groups[functions[i].kind].push_back(i);
    }
    for (auto kind:order) {
        const auto& items=groups.at(kind);size_t best=items[0];bool exact=true;Spans spans;
        std::vector<int64_t> markers;
        for (auto i:items) {
            if (functions[i].impact>functions[best].impact) best=i;
            exact&=!functions[i].spans.empty();
            spans.insert(spans.end(),functions[i].spans.begin(),functions[i].spans.end());
            markers.insert(markers.end(),functions[i].markers.begin(),functions[i].markers.end());
        }
        auto item=functions[best];item.markers=std::move(markers);
        if (exact) {item.spans=perfsage::interval_union(std::move(spans));item.impact=duration(item.spans);item.merged=true;}
        causes.push_back(std::move(item));
    }
    std::stable_sort(causes.begin(),causes.end(),[](const auto& a,const auto& b){return a.impact!=b.impact?a.impact>b.impact:a.kind<b.kind;});
    for (size_t i=0;i<causes.size();++i) {
        const auto& c=causes[i];out.columns[5].insert(out.columns[5].end(),{c.kind,c.source,c.index,c.impact,c.merged});
        for (auto [a,b]:c.spans) out.columns[6].insert(out.columns[6].end(),{static_cast<int64_t>(i),a,b});
        for (auto marker:c.markers) out.columns[7].insert(out.columns[7].end(),{static_cast<int64_t>(i),marker});
    }
}
}
PERFSAGE_KERNEL int perfsage_analyze_frame_mechanisms(const PerfsageMechanismScope* scope,void** output) try {
    if (!output) return 2;
    *output=nullptr;
    if (!scope || scope->abi_version!=1 || scope->end<=scope->start) return 2;
    const std::array<std::pair<const int64_t*,size_t>,10> inputs{{
        {scope->gc_functions,scope->gc_count},{scope->gc_states,scope->gc_state_count},
        {scope->gc_segments,scope->gc_segment_count},{scope->gc_workers,scope->gc_worker_count},
        {scope->running,scope->running_count},{scope->requests,scope->request_count},
        {scope->phases,scope->phase_count},{scope->links,scope->link_count},
        {scope->network_functions,scope->network_function_count},{scope->network_states,scope->network_state_count}}};
    const std::array<size_t,10> widths{{6,4,3,2,2,6,4,3,9,3}};
    for (size_t i=0;i<inputs.size();++i) {
        const auto& input=inputs[i];
        if ((input.second&&!input.first) || input.second>std::numeric_limits<size_t>::max()/widths[i]) return 2;
        for (size_t j=0;j<input.second*widths[i];++j)
            if (input.first[j]<-9007199254740991LL || input.first[j]>9007199254740991LL) return 2;
    }
    for (size_t i=0;i<scope->gc_count;++i) {
        const auto* r=scope->gc_functions+i*6;
        if (r[0]<0 || r[1]<0 || r[1]>2 || r[2]<0 || r[5]<0) return 2;
    }
    for (size_t i=0;i<scope->gc_state_count;++i) {
        const auto* r=scope->gc_states+i*4;
        if (r[0]<0 || static_cast<size_t>(r[0])>=scope->gc_count || r[1]<0 || r[1]>1) return 2;
    }
    for (size_t i=0;i<scope->phase_count;++i) {
        const auto* r=scope->phases+i*4;
        if (r[0]<0 || static_cast<size_t>(r[0])>=scope->request_count || r[1]<0 || r[1]>6) return 2;
    }
    for (size_t i=0;i<scope->link_count;++i) {
        const auto id=scope->links[i*3];if (id<0 || static_cast<size_t>(id)>=scope->request_count) return 2;
    }
    for (size_t i=0;i<scope->network_function_count;++i) {
        const auto kind=scope->network_functions[i*9];if (kind<-1 || kind>6) return 2;
    }
    for (size_t i=0;i<scope->network_state_count;++i) {
        const auto id=scope->network_states[i*3];if (id<0 || static_cast<size_t>(id)>=scope->network_function_count) return 2;
    }
    for (const auto value:{scope->start,scope->end,scope->network_start,scope->network_end,scope->network_minimum})
        if (value<-9007199254740991LL || value>9007199254740991LL) return 2;
    *output=nullptr;auto result=std::make_unique<Result>();gc(*scope,*result);network(*scope,*result);
    *output=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_mechanism_result_view(const void* handle,int64_t column,const int64_t** data,size_t* size) {
    if (!handle || !data || !size || column<0 || column>=9) return 2;
    const auto& values=static_cast<const Result*>(handle)->columns[static_cast<size_t>(column)];
    *data=values.data();*size=values.size();return 0;
}
PERFSAGE_KERNEL void perfsage_mechanism_result_free(void* handle) {delete static_cast<Result*>(handle);}
PERFSAGE_KERNEL int perfsage_mechanism_result_columns(const void* handle,const int64_t** data,size_t* sizes) {
    if (!handle || !data || !sizes) return 2;
    const auto& columns=static_cast<const Result*>(handle)->columns;
    for (size_t i=0;i<columns.size();++i) {data[i]=columns[i].data();sizes[i]=columns[i].size();}
    return 0;
}
