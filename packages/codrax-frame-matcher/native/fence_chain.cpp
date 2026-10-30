#include "kernel_api.h"
#include "transaction_identity.h"
#include <algorithm>
#include <array>
#include <cstring>
#include <regex>
#include <set>
#include <map>
#include <memory>
#include <string>
#include <tuple>
#include <unordered_map>
#include <vector>

// Borrowed, trace-local marker catalogue. No facts, queries or root rules here.
struct FenceMarker {
    int64_t start,end,tid,pid,id,parent;
    const char *name,*thread;
};
namespace {
struct Marker {
    int64_t vsync=-1,frame=-1,flag_pid=-1,fence_display=-1,fence_sequence=-1;
    uint64_t flag_seq=0;
    std::string fence_key;
    std::vector<perfsage::TransactionIdentity> flags;
    bool comp=false,render=false,rs=false,app=false,draw=false,sf=false,swap=false,transaction=false,command=false,wait=false;
};
int64_t number(const std::string& s,const std::regex& pattern) {
    std::smatch match;
    if(!std::regex_search(s,match,pattern))return -1;
    const auto token=match[1].str();int64_t value=-1;
    const auto parsed=std::from_chars(token.data(),token.data()+token.size(),value);
    return parsed.ec==std::errc{}&&parsed.ptr==token.data()+token.size()?value:-1;
}
// One rule set for marker roles. Both fence kernels classify through here so a
// naming rule cannot drift between the reverse chain and application-range paths.
Marker classify_marker(const FenceMarker& x,const std::regex& vsync,const std::regex& frame,
        const std::regex& fence_key) {
    Marker p;std::string name(perfsage::hitrace_name(x.name)),thread(x.thread);
    p.vsync=number(name,vsync);p.frame=number(name,frame);
    // Refresh rate is optional descriptive metadata, not composition identity.
    // Older/device emitters can retain only CommitLayers + exact vsyncId.
    // Dropping those rows loses predecessor fences and old-buffer reuse history.
    static const std::regex commit(R"((?:^|H:)CommitLayers\s+(?:rate|vsyncId)\s*:)",std::regex::icase);
    p.comp=thread.find("CompThread_")==0 && p.vsync>=0 && std::regex_search(name,commit);
    p.render=thread.find("RSUniRenderThre")==0 && name.find("Render vsyncId:")!=std::string::npos;
    p.rs=name.find("ReceiveVsync name:rs")!=std::string::npos;
    p.app=name.find("ReceiveVsync name:WM_")!=std::string::npos || name.find("doFrame")!=std::string::npos;
    p.draw=thread.find("RenderThread")==0 && p.frame>=0 && name.find("doFrame")==std::string::npos;
    p.sf=(thread.find("surfaceflinger")!=std::string::npos || thread.find("SurfaceFlinger")!=std::string::npos) &&
        (name.find("present")!=std::string::npos || name.find("Present")!=std::string::npos ||
         name.find("commit")!=std::string::npos || name.find("onMessageRefresh")!=std::string::npos || name.find("postComposition")!=std::string::npos);
    p.swap=name.find("swapBuffers")!=std::string::npos || name.find("SwapBuffers")!=std::string::npos;
    p.wait=name.find("Waiting for PresentFence_")!=std::string::npos;
    std::smatch key;if(std::regex_search(name,key,fence_key)) {
        static const std::regex display("PresentFence_([0-9]+)"),serial("PresentFence_[0-9]+ +([0-9]+)");
        p.fence_display=number(name,display);p.fence_sequence=number(name,serial);
        if(p.fence_display>=0&&p.fence_sequence>=0)p.fence_key=key[1].str()+":"+key[2].str();
    }
    p.transaction=name.find("MarshRSTransactionData")!=std::string::npos;
    perfsage::RsTransactionSelection selection;
    p.command=perfsage::rs_transaction_selection(name,selection);
    if(p.command)p.flags=std::move(selection.selected);
    if(p.transaction) {
        if(!perfsage::transaction_identities(name,p.flags))p.flags.clear();
        if(p.transaction && p.flags.size()==1){p.flag_pid=p.flags[0].first;p.flag_seq=p.flags[0].second;}
    }
    return p;
}
bool marker_ancestor(const FenceMarker* input,const std::unordered_map<int64_t,size_t>& ids,
        size_t child,size_t parent) {
    size_t cursor=child;
    for(int depth=0;depth<64;++depth) {
        auto found=ids.find(input[cursor].parent);
        if(found==ids.end() || found->second==cursor)break;
        cursor=found->second;if(cursor==parent)return true;
    }
    return false;
}
bool marker_within(const FenceMarker* input,size_t child,size_t parent) {
    return input[child].tid==input[parent].tid && input[child].start>=input[parent].start &&
        input[child].end<=input[parent].end;
}
struct PresentFenceLink {int64_t fence,endpoint;};
// Async fence markers and waits can live on different threads. Only an exact
// display/serial key nested in this composition is usable; the returned endpoint
// is the fence wait return when one links, the composition end otherwise.
PresentFenceLink link_present_fence(const FenceMarker* input,const std::vector<Marker>& parsed,
        const std::unordered_map<int64_t,size_t>& ids,size_t comp,
        const std::vector<size_t>& fence_markers,
        const std::unordered_map<std::string,std::vector<size_t>>& waits) {
    PresentFenceLink link{static_cast<int64_t>(comp),input[comp].end};
    for(auto i:fence_markers)if(marker_ancestor(input,ids,i,comp) || marker_within(input,i,comp)) {
        int64_t selected=-1;
        auto found=waits.find(parsed[i].fence_key);
        if(found!=waits.end())for(auto wait:found->second)
            if(input[wait].start>=input[i].start && input[wait].end>=input[comp].end &&
               input[wait].pid==input[comp].pid && (selected<0 || input[wait].start<input[selected].start))
                selected=static_cast<int64_t>(wait);
        if(selected>=0){link.fence=selected;link.endpoint=input[selected].end;}
    }
    return link;
}
}
PERFSAGE_KERNEL int perfsage_fence_chain_abi() {return 6;}

// Delivery opportunities, not a fixed slice duration. Rows: application start/end,
// renderer readiness, composition start/end, previous/current present, nominal
// period, exact association, composition pid. Output: selected frame, then
// observed clock kind,missed,stage-mask,period,first RS VSync,chain readiness.
// Only observed Harmony RS signals count; never synthesize ticks from a rate.
PERFSAGE_KERNEL int perfsage_delivery_cycle_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_delivery_cycles(const int64_t* rows,const char* const* names,
        size_t n,const FenceMarker* markers,size_t m,int64_t* output) try {
    if(!output||(n&&(!rows||!names))||(m&&!markers))return 2;
    std::vector<int64_t> result(1+n*6,0);result[0]=-1;int64_t best=-1;
    static const std::regex rate(R"(\bcommitlayers\s+rate\s*:\s*([0-9]+))",std::regex::icase);
    static const std::regex vsync(R"(vsyncId\s*[:=]\s*([0-9]+))",std::regex::icase);
    static const std::regex now(R"(\bnow\s*:\s*([0-9]+))",std::regex::icase);
    struct Tick {int64_t id,time;bool timestamp;};
    using Stream=std::pair<int64_t,int64_t>;
    std::map<Stream,std::map<int64_t,Tick>> streams;std::set<Stream> conflicting;
    for(size_t i=0;i<m;++i){const auto& marker=markers[i];
        if(!marker.name||!marker.thread||marker.end<marker.start)return 2;
        const std::string name(perfsage::hitrace_name(marker.name));
        if(name.find("ReceiveVsync name:rs")==std::string::npos)continue;
        auto id=number(name,vsync),stamp=number(name,now);
        if(id<0||stamp>marker.start)continue; // missing identity or mismatched time domain
        const Stream stream{marker.pid,marker.tid};auto& ticks=streams[stream];
        Tick tick{id,stamp>=0?stamp:marker.start,stamp>=0};auto inserted=ticks.emplace(id,tick);
        if(!inserted.second){auto& previous=inserted.first->second;
            if(previous.timestamp&&tick.timestamp&&previous.time!=tick.time)conflicting.insert(stream);
            else if(tick.timestamp&&!previous.timestamp)previous=tick;
            else if(!tick.timestamp&&!previous.timestamp)previous.time=std::min(previous.time,tick.time);
        }
    }
    for(size_t i=0;i<n;++i){const auto r=rows+10*i;
        if(!names[i]||r[0]<0||r[1]<r[0]||r[7]<=0||r[8]<0||r[8]>1)return 2;
        auto out=result.data()+1+6*i;int64_t period=r[7];std::cmatch match;
        const std::string semantic(perfsage::hitrace_name(names[i]));
        if(std::regex_search(semantic.c_str(),match,rate)){
            const auto hz=number(semantic,rate);if(hz>0&&hz<=1000)period=1000000000/hz;
        }
        out[3]=period;
        if(!r[8]||r[9]<0||r[5]<0||r[6]<=r[5]||r[3]<0||r[4]<r[3]||r[4]<std::max(r[1],r[2])||
            r[4]>r[6]||r[1]>r[6]||r[2]>r[6])continue;
        const auto id=number(semantic,vsync);
        const std::map<int64_t,Tick>* chosen=nullptr;bool ambiguous=false;
        for(const auto& stream:streams)if(stream.first.first==r[9])
            if(stream.second.count(id)&&id>=0){
                if(chosen&&chosen!=&stream.second)ambiguous=true;
                chosen=&stream.second;if(conflicting.count(stream.first))ambiguous=true;
            }
        if(!chosen||ambiguous)continue;
        std::set<int64_t> opportunities;bool timestamps=true;
        for(const auto& item:*chosen){const auto& tick=item.second;if(tick.time>r[5]&&tick.time<r[6]){
            opportunities.insert(tick.time);timestamps=timestamps&&tick.timestamp;}
        }
        if(opportunities.empty())continue;
        const auto first=*opportunities.begin();auto next=opportunities.begin();++next;
        const auto second=next==opportunities.end()?INT64_MAX:*next;
        const auto producer=std::max(r[1],r[2]),ready=std::max(producer,r[4]);
        const auto missed=std::distance(opportunities.begin(),opportunities.lower_bound(ready));
        int64_t mask=0;
        if(r[0]<=first&&r[1]>second)mask|=1;
        if(r[0]<=first&&producer>second&&producer>r[1])mask|=2;
        if(r[3]<=first&&r[4]>second)mask|=4;
        if(r[0]>=r[5]&&r[0]<=first&&ready>second)mask|=8;
        out[0]=timestamps?1:2;out[1]=missed;out[2]=mask;out[4]=first;out[5]=ready;
        if(missed>=2&&mask&&ready>best){best=ready;result[0]=static_cast<int64_t>(i);}
    }
    std::copy(result.begin(),result.end(),output);return 0;
}catch(...){return 4;}
// Output: comp,render,rs,app,draw,sf,fence,scope-start,scope-end,status,
// followed by six thread bounds: app,draw,SF,RS-main,RS-render,composition.
// status 0 linked segments; 1 RS missing; 2 app missing; 3 order invalid;
// 4 retained presentation; 5 complete per-thread endpoint intervals.
PERFSAGE_KERNEL int perfsage_reverse_fence_chains(const FenceMarker* input,size_t count,
        int64_t start,int64_t end,int64_t platform,int64_t* output,size_t capacity,size_t* amount) {
    if(!amount || (count && !input) || (capacity && !output) || end<=start || platform<0 || platform>3)return 2;
    *amount=0;
    try {
        const std::regex vsync("vsyncId[:=]([0-9]+)",std::regex::icase);
        const std::regex frame("(?:doFrame|DrawFrames?|drawFrame)[ (]+([0-9]+)",std::regex::icase);
        const std::regex fence_key("PresentFence_([0-9]+) +([0-9]+)");
        std::vector<Marker> parsed(count);
        std::unordered_map<int64_t,size_t> ids;
        std::unordered_map<int64_t,std::vector<size_t>> renders,mains,apps,draws;
        std::unordered_map<std::string,std::vector<size_t>> transactions;
        std::vector<size_t> compositions,sfs,swaps,commands,fence_markers;
        std::unordered_map<std::string,std::vector<size_t>> waits;
        for(size_t i=0;i<count;++i) {
            const auto& x=input[i]; if(!x.name || !x.thread || x.end<x.start)return 2;
            if(x.id>=0)ids.emplace(x.id,i);
            auto& p=(parsed[i]=classify_marker(x,vsync,frame,fence_key));
            if(p.comp)compositions.push_back(i);
            if(p.render)renders[p.vsync].push_back(i);
            if(p.rs)mains[p.vsync].push_back(i);
            if(p.app)apps[p.frame].push_back(i);
            if(p.draw)draws[p.frame].push_back(i);
            if(p.sf)sfs.push_back(i);
            if(p.swap)swaps.push_back(i);
            if(p.wait)waits[p.fence_key].push_back(i);
            else if(!p.fence_key.empty())fence_markers.push_back(i);
            if(p.command)commands.push_back(i);
            if(p.transaction && p.flag_pid>0)transactions[std::to_string(p.flag_pid)+":"+std::to_string(p.flag_seq)].push_back(i);
        }
        auto ancestor=[&](size_t child,size_t parent) {return marker_ancestor(input,ids,child,parent);};
        auto within=[&](size_t child,size_t parent) {return marker_within(input,child,parent);};
        auto unique=[&](const std::vector<size_t>& rows,int64_t pid,int64_t before)->int64_t {
            int64_t best=-1;
            for(auto i:rows)if(input[i].pid==pid && input[i].start<=before) {
                if(best<0 || input[i].start>input[best].start)best=static_cast<int64_t>(i);
                else if(input[i].start==input[best].start && input[i].tid!=input[best].tid)return -1;
            }
            return best;
        };
        auto by_end=[&](size_t a,size_t b){return input[a].end<input[b].end || (input[a].end==input[b].end && a<b);};
        std::sort(sfs.begin(),sfs.end(),by_end);std::sort(swaps.begin(),swaps.end(),by_end);
        std::sort(compositions.begin(),compositions.end(),[&](size_t a,size_t b){return by_end(b,a);});
        for(auto comp:compositions) {
            int64_t fence=static_cast<int64_t>(comp),endpoint=input[comp].end;
            // Async fence markers and waits can live on different threads.
            // Only an exact display/serial key from this CommitLayers is usable.
            auto link=link_present_fence(input,parsed,ids,comp,fence_markers,waits);
            fence=link.fence;endpoint=link.endpoint;
            // Composition coverage, never application-frame or wait-end coverage.
            // Upstream application work may precede the user's entire window;
            // its correlated fence can complete after that window as well.
            if(*amount>=capacity)return 2;
            int64_t row[24];std::fill(row,row+24,-1);
            row[0]=static_cast<int64_t>(comp);row[6]=fence;row[8]=endpoint;row[9]=1;
            auto v=parsed[comp].vsync;
            if(platform!=3 && v>=0 && input[comp].pid>=0) {
                row[1]=unique(renders[v],input[comp].pid,input[comp].start);
                if(row[1]>=0)row[2]=unique(mains[v],input[comp].pid,input[row[1]].start);
            }
            if(row[2]>=0 || platform==3) {
                row[9]=2;
                // Harmony uses the exact application transaction consumed by this RS callback.
                if(platform!=1 && platform!=3) {
                    std::vector<size_t> linked;
                    for(auto command:commands)if(ancestor(command,static_cast<size_t>(row[2])) || within(command,static_cast<size_t>(row[2]))) {
                        auto& p=parsed[command];
                        for(auto key:p.flags)for(auto tx:transactions[std::to_string(key.first)+":"+std::to_string(key.second)]) {
                            if(input[tx].end>input[command].start)continue;
                            for(auto app:apps[-1])if(parsed[app].vsync>=0 && input[app].pid==key.first &&
                                    (ancestor(tx,app) || within(tx,app)))linked.push_back(app);
                        }
                    }
                    std::sort(linked.begin(),linked.end());linked.erase(std::unique(linked.begin(),linked.end()),linked.end());
                    if(linked.size()==1)row[3]=static_cast<int64_t>(linked[0]);
                }
                if(row[3]<0 && platform!=0) {
                    auto sf=std::upper_bound(sfs.begin(),sfs.end(),platform==3?input[comp].start:input[row[2]].start,
                        [&](int64_t t,size_t i){return t<input[i].end;});
                    if(sf!=sfs.begin()) {
                        row[5]=static_cast<int64_t>(*--sf);
                        auto sw=std::upper_bound(swaps.begin(),swaps.end(),input[row[5]].end,
                            [&](int64_t t,size_t i){return t<input[i].end;});
                        if(sw!=swaps.begin()) {
                            auto submit=*--sw;std::vector<size_t> linked_draws;
                            for(auto& group:draws)for(auto draw:group.second)if(ancestor(submit,draw) || within(submit,draw))linked_draws.push_back(draw);
                            if(linked_draws.size()==1) {
                                row[4]=static_cast<int64_t>(linked_draws[0]);
                                row[3]=unique(apps[parsed[row[4]].frame],input[row[4]].pid,input[row[4]].end);
                            }
                        }
                    }
                }
                if(row[3]>=0 && (row[4]<0 || input[row[3]].start<=input[row[4]].start)) {row[7]=input[row[3]].start;row[9]=0;}
            }
            if(row[9]==0) {
                const int positions[6]={3,4,5,2,1,0};
                int64_t previous=row[7];
                for(int stage=0;stage<6;++stage) {
                    if(row[positions[stage]]<0)continue;
                    auto a=input[row[positions[stage]]].start;
                    int next=stage+1;while(next<6 && row[positions[next]]<0)++next;
                    auto b=next<6?input[row[positions[next]]].start:row[8];
                    if(a<previous || b<a || b>row[8]){row[9]=3;break;}
                    row[10+stage*2]=a;row[11+stage*2]=b;previous=b;
                }
                // Android's main and exact-ID renderer remain one joint scope.
                // Their existing dependency reducer removes only proven waits;
                // cutting the main at renderer start would lose parallel work.
                if(row[9]==0 && row[4]>=0) {
                    row[11]=row[14];row[12]=row[13]=input[row[4]].start;
                }
            }
            std::copy(row,row+24,output+24*(*amount));++*amount;
        }
        std::vector<std::array<int64_t,24>> ordered(*amount);
        for(size_t i=0;i<*amount;++i)std::copy(output+24*i,output+24*(i+1),ordered[i].begin());
        // A recorded AOSP presentation may be retained across several RS
        // callbacks. It is not a fresh application frame for every callback.
        std::stable_sort(ordered.begin(),ordered.end(),[&](const auto& a,const auto& b){
            return (a[2]>=0?input[a[2]].start:a[8])<(b[2]>=0?input[b[2]].start:b[8]);});
        std::unordered_map<int64_t,int64_t> consumed_draw,consumed_sf;
        for(auto& row:ordered)if(row[9]==0 && row[4]>=0) {
            auto rs_id=parsed[row[2]>=0?row[2]:row[0]].vsync;
            auto d=consumed_draw.find(row[4]),s=consumed_sf.find(row[5]);
            if((d!=consumed_draw.end() && d->second!=rs_id) || (s!=consumed_sf.end() && s->second!=rs_id))row[9]=4;
            else {consumed_draw[row[4]]=rs_id;consumed_sf[row[5]]=rs_id;}
        }
        std::stable_sort(ordered.begin(),ordered.end(),[](const auto& a,const auto& b){return a[8]>b[8];});
        // Inventory by composition completion; predecessor fences may lie outside
        // the observation window. Keep unresolved rows in the presentation ledger.
        std::stable_sort(ordered.begin(),ordered.end(),[&](const auto& a,const auto& b){
            return input[a[0]].end<input[b[0]].end;});
        std::unordered_map<int64_t,std::array<int64_t,3>> previous_fence;
        std::unordered_map<int64_t,std::array<int64_t,24>> previous_chain;
        for(auto& row:ordered) {
            auto tid=input[row[0]].tid;auto found=previous_fence.find(tid);
            const auto& current=parsed[row[6]];
            if(found!=previous_fence.end() && row[8]>found->second[0]) {
                const auto& prior=found->second;
                if(current.fence_sequence<0 || prior[2]<0 ||
                   (prior[2]<INT64_MAX&&current.fence_display==prior[1] && current.fence_sequence==prior[2]+1))row[22]=prior[0];
            }
            row[23]=row[8];previous_fence[tid]={row[8],current.fence_display,current.fence_sequence};
            auto prior=previous_chain.find(tid);
            // Each physical thread has its own endpoint interval. Upstream
            // intervals may precede both fence endpoints and are not clipped
            // to the user's observation window. Keep raw marker identities.
            if(row[9]==0 && prior!=previous_chain.end() &&
                    (prior->second[9]==0 || prior->second[9]==4 || prior->second[9]==5)) {
                const int positions[6]={3,4,5,2,1,0};
                bool complete=true;
                for(int stage=0;stage<6;++stage) {
                    auto c=row[positions[stage]],p=prior->second[positions[stage]];
                    if(c<0)continue;
                    if(p<0||input[c].tid!=input[p].tid){complete=false;continue;}
                    auto a=input[p].end,b=input[c].end;
                    if(b<=a){complete=false;continue;}
                    row[10+stage*2]=a;row[11+stage*2]=b;
                    row[7]=std::min(row[7],a);
                }
                if(complete)row[9]=5;
            }
            previous_chain[tid]=row;
        }
        std::stable_sort(ordered.begin(),ordered.end(),[](const auto& a,const auto& b){return a[8]>b[8];});
        *amount=0;
        for(const auto& row:ordered) {
            auto comp=static_cast<size_t>(row[0]);
            if(input[comp].end<start || input[comp].end>=end)continue;
            std::copy(row.begin(),row.end(),output+24*(*amount));++*amount;
        }
        return 0;
    } catch(const std::bad_alloc&) {return 4;} catch(...) {return 2;}
}

// The analysis time window is the gap between two consecutive PresentFence
// endpoints on one CompThread. Anchors are located by fence start time, the
// composition behind each anchor is the reverse link, and the analysis frame
// range comes from the AOSP frame preceding that composition. Python supplies
// pre-identified application frames; native owns measurement only.
// Output: status, frame-a, frame-b, range start, range end, anchor-a fence,
// anchor-b fence, anchor-a composition, anchor-b composition, gap start,
// gap end, two-predecessor fence (or -1 when unavailable).
// Status: 0 resolved, 1 no qualifying gap, 2 no anchor point before the window
// endpoint, 3 no preceding application frame, 4 ambiguous anchor, 5 every
// over-threshold gap breaks serial continuity, 6 no composition markers.
PERFSAGE_KERNEL int perfsage_fence_application_range_abi(){return 2;}
PERFSAGE_KERNEL int perfsage_fence_application_range(const FenceMarker* input,size_t count,
        const int64_t* appframes,size_t appcount,int64_t start,int64_t end,int64_t threshold,
        int64_t* output,size_t capacity) try {
    if((count&&!input)||(appcount&&!appframes)||!output||capacity<12||end<=start||threshold<=0)return 2;
    std::fill(output,output+12,int64_t(-1));
    const std::regex vsync("vsyncId[:=]([0-9]+)",std::regex::icase);
    const std::regex frame("(?:doFrame|DrawFrames?|drawFrame)[ (]+([0-9]+)",std::regex::icase);
    const std::regex fence_key("PresentFence_([0-9]+) +([0-9]+)");
    std::vector<Marker> parsed(count);
    std::unordered_map<int64_t,size_t> ids;
    std::unordered_map<std::string,std::vector<size_t>> waits;
    std::vector<size_t> comps,fence_markers;
    for(size_t i=0;i<count;++i) {
        const auto& x=input[i];if(!x.name||!x.thread||x.end<x.start)return 2;
        if(x.id>=0)ids.emplace(x.id,i);
        const auto& p=(parsed[i]=classify_marker(x,vsync,frame,fence_key));
        if(p.comp)comps.push_back(i);
        if(p.wait)waits[p.fence_key].push_back(i);
        else if(!p.fence_key.empty())fence_markers.push_back(i);
    }
    if(comps.empty()){output[0]=6;return 0;}
    struct Endpoint {int64_t endpoint,fence,comp,start;};
    std::map<int64_t,std::vector<Endpoint>> streams;
    for(auto comp:comps) {
        auto link=link_present_fence(input,parsed,ids,comp,fence_markers,waits);
        streams[input[comp].tid].push_back(Endpoint{link.endpoint,link.fence,
            static_cast<int64_t>(comp),input[link.fence].start});
    }
    int64_t best_overlap=-1,best_duration=-1,best_end=-1;
    const std::vector<Endpoint>* chosen=nullptr;size_t chosen_prev=0,chosen_cur=0;
    bool broken_continuity=false;
    for(auto& entry:streams) {
        auto& rows=entry.second;
        std::stable_sort(rows.begin(),rows.end(),[](const Endpoint& a,const Endpoint& b){
            return std::make_pair(a.endpoint,a.comp)<std::make_pair(b.endpoint,b.comp);});
        for(size_t j=1;j<rows.size();++j) {
            const auto& previous=rows[j-1];const auto& current=rows[j];
            auto gap=current.endpoint-previous.endpoint;
            if(gap<=threshold)continue;
            auto overlap=std::max(int64_t(0),std::min(current.endpoint,end)-
                std::max(previous.endpoint,start));
            if(overlap<=0)continue;
            const auto& cf=parsed[current.fence];const auto& pf=parsed[previous.fence];
            if(cf.fence_sequence>=0 && cf.fence_sequence!=pf.fence_sequence+1) {
                broken_continuity=true;continue;
            }
            if(std::make_tuple(overlap,gap,current.endpoint)>
               std::make_tuple(best_overlap,best_duration,best_end)) {
                best_overlap=overlap;best_duration=gap;best_end=current.endpoint;
                chosen=&rows;chosen_prev=j-1;chosen_cur=j;
            }
        }
    }
    if(chosen==nullptr){output[0]=broken_continuity?5:1;return 0;}
    // Anchors are located by fence start time, not by endpoint order.
    auto anchor=[&](const std::vector<Endpoint>& rows,int64_t limit,int64_t* fence,int64_t* comp) {
        int64_t best_start=-1,best_fence=-1;size_t best=0;bool ambiguous=false;
        for(size_t j=0;j<rows.size();++j) {
            if(rows[j].start>=limit)continue;
            if(rows[j].start>best_start) {
                best_start=rows[j].start;best=j;best_fence=rows[j].fence;ambiguous=false;
            } else if(rows[j].start==best_start && rows[j].fence!=best_fence) ambiguous=true;
        }
        if(best_start<0)return 2;
        if(ambiguous)return 4;
        *fence=rows[best].fence;*comp=rows[best].comp;
        return 0;
    };
    int64_t fence_a=-1,comp_a=-1,fence_b=-1,comp_b=-1;
    const auto& rows=*chosen;
    int status=anchor(rows,start,&fence_a,&comp_a);
    if(status==2)status=anchor(rows,rows[chosen_prev].endpoint,&fence_a,&comp_a);
    if(!status){status=anchor(rows,end,&fence_b,&comp_b);
        if(status==2)status=anchor(rows,rows[chosen_cur].endpoint,&fence_b,&comp_b);}
    if(status){output[0]=status;return 0;}
    // The latest application start preceding the composition's signal time.
    // Callback execution may overlap drawing; completion must still precede
    // the associated presentation return. Do not use the delayed callback as
    // a replacement for a valid, earlier signal timestamp.
    size_t anchor_position=0;
    for(size_t i=0;i<rows.size();++i)if(rows[i].fence==fence_a){anchor_position=i;break;}
    // Bound producer discovery by two real predecessor presentations. Missing
    // history never invents a fence or a nominal-rate timestamp.
    int64_t boundary=anchor_position>=2?rows[anchor_position-2].endpoint:0;
    int64_t boundary_fence=anchor_position>=2?rows[anchor_position-2].fence:-1;
    const std::regex signal_time(R"(\bnow\s*:\s*([0-9]+))",std::regex::icase);
    auto preceding=[&](int64_t comp,int64_t fence,int64_t tid)->int64_t {
        auto stamp=number(std::string(input[comp].name),signal_time);
        auto before=stamp>=0&&stamp<=input[comp].start?stamp:input[comp].start;
        int64_t selected=-1;
        for(size_t i=0;i<appcount;++i) {
            const auto* r=appframes+4*i;
            if(r[2]<r[1])return -2;
            if(!r[3]||r[1]>=before||r[2]>input[fence].end||r[1]<boundary||(tid>=0&&r[0]!=tid))continue;
            if(selected<0 || std::make_pair(r[1],r[2])>
               std::make_pair(appframes[4*selected+1],appframes[4*selected+2]))
                selected=static_cast<int64_t>(i);
        }
        return selected;
    };
    int64_t frame_b=preceding(comp_b,fence_b,-1);
    if(frame_b==-2){output[0]=-1;return 2;}
    if(frame_b<0){output[0]=3;return 0;}
    int64_t frame_a=preceding(comp_a,fence_a,appframes[4*frame_b]);
    if(frame_a==-2){output[0]=-1;return 2;}
    if(frame_a<0&&boundary_fence<0){output[0]=3;return 0;}
    output[0]=0;output[1]=frame_a;output[2]=frame_b;
    output[3]=frame_a<0?boundary:std::min(appframes[4*frame_a+1],appframes[4*frame_b+1]);
    output[4]=appframes[4*frame_b+2];
    output[5]=fence_a;output[6]=fence_b;output[7]=comp_a;output[8]=comp_b;
    output[9]=rows[chosen_prev].endpoint;output[10]=rows[chosen_cur].endpoint;
    output[11]=boundary_fence;
    return 0;
} catch(const std::bad_alloc&) {return 4;} catch(...) {return 2;}

// Busy-gap admission is shared by ordinary and fence-derived frame scopes.
// Bounds: previous end, drawing start/end, threshold, already-long, lower bound.
// Active state durations and complete clipped function evidence are borrowed.
// Output: promote, analysis start, active duration, blocking evidence.
PERFSAGE_KERNEL int perfsage_busy_frame_scope(const int64_t* bounds,const int64_t* states,size_t n,
        const FenceMarker* functions,size_t m,int64_t* out) try {
    if(!bounds||!out||(n&&!states)||(m&&!functions))return 2;
    auto a=std::max(bounds[0],bounds[5]),b=bounds[1],end=bounds[2];
    if(bounds[0]<0||b<0||end<b||bounds[3]<=0||bounds[4]<0||bounds[4]>1||bounds[5]<0)return 2;
    int64_t active=0;bool blocked=false;
    for(size_t i=0;i<n;++i){if(states[i]<0||states[i]>INT64_MAX-active)return 2;active+=states[i];}
    static const std::regex waiting("lock contention|binder transaction|wait for completion|futex|monitor contention",std::regex::icase);
    for(size_t i=0;i<m;++i){const auto& f=functions[i];if(!f.name||f.end<f.start)return 2;
        if(std::min(b,f.end)-std::max(a,f.start)>=1000000&&std::regex_search(f.name,waiting))blocked=true;
    }
    const bool promote=b>a&&(bounds[4]||end-a>bounds[3])&&(active>=1000000||blocked);
    out[0]=promote;out[1]=promote?a:b;out[2]=active;out[3]=blocked;return 0;
} catch(...){return 4;}

// Submission states: 0 unknown, 1 no submission observed, 2 submitted,
// 3 ambiguous. Results: 0 unknown, 1 application not submitted, 2 predecessor
// frames not submitted while the terminal frame is submitted, 3 submitted.
PERFSAGE_KERNEL int perfsage_window_submissions(const int64_t* states,size_t n,int same_process,
        int no_renderer,int markers,int long_frame,int64_t* out) try {
    if(!out||(n&&!states))return 2;
    for(auto flag:{same_process,no_renderer,markers,long_frame})if(flag<0||flag>1)return 2;
    for(size_t i=0;i<n;++i)if(states[i]<0||states[i]>3)return 2;
    int64_t result=0;
    if(!long_frame&&n){
        bool unknown=false,submitted=false,preceding_missing=false;
        for(size_t i=0;i<n;++i){unknown=unknown||states[i]==0||states[i]==3;
            submitted=submitted||states[i]==2;preceding_missing=preceding_missing||(i+1<n&&states[i]==1);}
        if(!unknown&&states[n-1]==2&&preceding_missing)result=2;
        else if(!unknown&&!submitted&&!markers&&(same_process||no_renderer))result=1;
        else if(submitted)result=3;
    }
    *out=result;return 0;
} catch(...){return 4;}

// Projection ordering is numeric too: supported roots first, decreasing
// clipped critical-path impact, stable source order. No rule names cross ABI.
PERFSAGE_KERNEL int perfsage_rank_fence_impacts(const int64_t* rows,size_t count,int64_t* clipped,int64_t* order) {
    if(count && (!rows || !clipped || !order))return 2;
    try {
        for(size_t i=0;i<count;++i) {
            if(rows[4*i+1]<rows[4*i] || rows[4*i+2]<0)return 2;
            clipped[i]=std::min(rows[4*i+2],rows[4*i+1]-rows[4*i]);order[i]=static_cast<int64_t>(i);
        }
        std::stable_sort(order,order+count,[&](int64_t a,int64_t b){
            if(rows[4*a+3]!=rows[4*b+3])return rows[4*a+3]>rows[4*b+3];
            return clipped[a]>clipped[b];
        });return 0;
    } catch(const std::bad_alloc&) {return 4;}
}

// Rows: inventory index, complete chain index (-1 unresolved), gap bounds,
// real frame slice bounds. Python supplies facts; native owns measurement.
PERFSAGE_KERNEL int perfsage_select_fence_window(const int64_t* rows,size_t n,
        int64_t threshold,int64_t* output,size_t inventory_count) try {
    if((n&&!rows)||!output||threshold<=0)return 2;
    std::fill(output,output+4+inventory_count,int64_t(0));output[0]=-1;
    std::vector<std::pair<int64_t,int64_t>> gaps;std::unordered_map<int64_t,bool> counted;
    for(size_t i=0;i<n;++i) {
        const auto* r=rows+6*i;
        if(r[0]<0 || static_cast<size_t>(r[0])>=inventory_count || r[3]<0 || r[5]<r[4])return 2;
        if(r[2]<0 || r[3]-r[2]<=threshold)continue;
        if(!counted[r[0]]){gaps.emplace_back(r[2],r[3]);++output[1];counted[r[0]]=true;}
        if(r[1]>=0) {
            output[4+r[0]]=1;
        }
    }
    std::sort(gaps.begin(),gaps.end());int64_t a=-1,b=-1;
    for(auto span:gaps) {
        if(a<0){a=span.first;b=span.second;}
        else if(span.first<=b)b=std::max(b,span.second);
        else {output[2]+=b-a;a=span.first;b=span.second;}
    }
    if(a>=0)output[2]+=b-a;
    // Gap inventory does not decide a long frame from a fixed slice length.
    // perfsage_delivery_cycles is the sole delivery-deadline admission rule.
    output[0]=-1;output[3]=output[1]?2:0;
    for(size_t i=0;i<n;++i) {
        const auto* r=rows+6*i;
        if(!output[1])output[4+r[0]]=0;
    }
    return 0;
} catch(...) {return 4;}

PERFSAGE_KERNEL int perfsage_rank_window_fence_impacts(const int64_t* rows,size_t n,
        int64_t* clipped,int64_t* order) try {
    if(n&&(!rows||!clipped||!order))return 2;
    std::vector<int64_t> bounded;bounded.reserve(n*4);
    for(size_t i=0;i<n;++i) {
        const auto* r=rows+i*8;auto a=r[0],b=r[1];
        if(b<a || r[4]<0 || r[6]<=0)return 2;
        if(r[2]<0)a=b;
        else if(r[7]){a=r[2];b=a+std::min(r[1]-r[0],std::max(int64_t(0),r[3]-a));}
        else {a=std::max(a,r[2]);b=std::max(a,std::min(b,r[3]));}
        auto outside=(r[1]-r[0])-(b-a);
        auto lost=r[7]?0:outside>INT64_MAX/r[6]?INT64_MAX:outside*r[6];
        bounded.insert(bounded.end(),{a,b,std::max(int64_t(0),r[4]-lost),r[5]});
    }
    return perfsage_rank_fence_impacts(bounded.data(),n,clipped,order);
} catch(...) {return 4;}

namespace {
using FrameIdentity=std::tuple<int64_t,int64_t,int64_t>;
using FrameIdentities=std::map<FrameIdentity,int64_t>;
int index_frames(const int64_t* frames,size_t n,FrameIdentities& identities) {
    for(size_t i=0;i<n;++i){auto r=frames+3*i;if(r[2]<=r[1])return 2;
        auto key=std::make_tuple(r[0],r[1],r[2]);
        auto inserted=identities.emplace(key,static_cast<int64_t>(i));
        if(!inserted.second)inserted.first->second=-1;
    }
    return 0;
}
struct FrameCompositions {std::map<FrameIdentity,std::array<int64_t,3>> scopes;};
}
// Match optional chains to already selected application frames. Never admit a
// different frame by nearest time, name, or matching numeric ID on another tid.
PERFSAGE_KERNEL int perfsage_match_application_frames(const int64_t* frames,size_t n,
        const int64_t* apps,size_t m,int64_t* owners) try {
    if((n&&!frames)||(m&&(!apps||!owners)))return 2;
    FrameIdentities identities;
    if(index_frames(frames,n,identities))return 2;
    for(size_t i=0;i<m;++i) {
        auto r=apps+3*i;if(r[2]<=r[1])return 2;
        auto found=identities.find(std::make_tuple(r[0],r[1],r[2]));
        owners[i]=found==identities.end()?-1:found->second;
    }
    return 0;
} catch(...) {return 4;}

// Optional participants of an already selected application frame. Reuse the
// reverse-chain rules and exact identity matcher; an ambiguous composition is
// not a participant. Rows returned per frame: marker position,start,end.
PERFSAGE_KERNEL int perfsage_frame_composition_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_frame_composition_create(const FenceMarker* input,size_t count,
        int64_t platform,void** output) try {
    if(!output)return 2;
    *output=nullptr;
    if((count&&!input)||platform<0||platform>3)return 2;
    auto index=std::make_unique<FrameCompositions>();
    std::vector<int64_t> chains(count*24);
    int64_t start=INT64_MAX,end=INT64_MIN;
    for(size_t i=0;i<count;++i){start=std::min(start,input[i].start);end=std::max(end,input[i].end);}
    if(!count){*output=index.release();return 0;}
    if(end<=start||end==INT64_MAX)return 2;
    ++end; // inventory completion belongs to a half-open interval
    size_t amount=0;
    auto code=perfsage_reverse_fence_chains(input,count,start,end,platform,chains.data(),count,&amount);
    if(code)return code;
    for(size_t i=0;i<amount;++i){auto r=chains.data()+i*24;
        if(r[9]!=0&&r[9]!=5)continue;
        const auto& app=input[r[3]];
        auto comp=r[0];const auto& marker=input[comp];
        auto found=index->scopes.emplace(std::make_tuple(app.tid,app.start,app.end),
            std::array<int64_t,3>{comp,marker.start,marker.end});
        if(!found.second&&found.first->second[0]!=comp)found.first->second={-1,-1,-1};
    }
    *output=index.release();return 0;
} catch(...) {return 4;}
PERFSAGE_KERNEL void perfsage_frame_composition_free(void* index) {delete static_cast<FrameCompositions*>(index);}
PERFSAGE_KERNEL int perfsage_frame_composition_query(const void* handle,const int64_t* frames,
        size_t n,int64_t* output) try {
    if(!handle||(n&&(!frames||!output)))return 2;
    FrameIdentities identities;
    if(index_frames(frames,n,identities))return 2;
    const auto& source=*static_cast<const FrameCompositions*>(handle);
    std::vector<int64_t> result(n*3,-1);
    for(const auto& entry:identities)if(entry.second>=0){
        auto found=source.scopes.find(entry.first);
        if(found!=source.scopes.end())std::copy(found->second.begin(),found->second.end(),result.begin()+entry.second*3);
    }
    if(n)std::copy(result.begin(),result.end(),output);
    return 0;
} catch(...) {return 4;}

// Established application-marker long/multi selection.
// Historic app-side Fence admission. Frame rows tid,start,end,complete;
// endpoint rows tid,display,serial,start,end,signal,valid,refresh identity.
PERFSAGE_KERNEL int perfsage_select_legacy_fence(const int64_t* frames,size_t n,
        const int64_t* endpoints,size_t m,int64_t start,int64_t end,int64_t threshold,int64_t* out) try {
    if((n&&!frames)||(m&&!endpoints)||!out||end<=start||threshold<=0)return 2;
    std::fill(out,out+8,int64_t(-1));
    struct Gap {int64_t a,b,anchor,kind,tid;const std::vector<int64_t>* starts;};
    std::map<std::tuple<int64_t,int64_t,int64_t>,std::vector<size_t>> streams;
    std::vector<std::tuple<int64_t,int64_t,int64_t>> stream_order;
    std::map<std::tuple<int64_t,int64_t,int64_t>,std::vector<int64_t>> stream_starts;
    for(size_t i=0;i<m;++i){auto r=endpoints+i*8;auto key=std::make_tuple(r[5],r[0],r[1]);
        if(streams.find(key)==streams.end())stream_order.push_back(key);streams[key].push_back(i);}
    std::vector<Gap> gaps;
    auto overlap=[&](int64_t a,int64_t b){return std::max(int64_t(0),std::min(b,end)-std::max(a,start));};
    auto add=[&](int64_t a,int64_t b,int64_t anchor,int64_t kind,int64_t tid,const std::vector<int64_t>& stamps){
        if(b-a>threshold&&overlap(a,b)>0)gaps.push_back({a,b,anchor,kind,tid,&stamps});};
    for(const auto& key:stream_order) {
        auto& ids=streams[key];
        std::stable_sort(ids.begin(),ids.end(),[&](size_t a,size_t b){return endpoints[a*8+4]<endpoints[b*8+4];});
        auto& stamps=stream_starts[key];
        for(auto i:ids){auto r=endpoints+i*8;stamps.push_back(r[5]?r[4]:r[3]);}
        std::sort(stamps.begin(),stamps.end());stamps.erase(std::unique(stamps.begin(),stamps.end()),stamps.end());
        for(size_t j=1;j<ids.size();++j) {
            auto p=endpoints+ids[j-1]*8,c=endpoints+ids[j]*8;
            if(c[2]>=0&&c[2]!=p[2]+1)continue;
            if(c[5]&&(!p[6]||!c[6]||p[7]!=c[7]))continue;
            add(p[4],c[4],c[5]?c[4]:c[3],c[5]?2:0,c[0],stamps);
        }
        for(auto i:ids){auto r=endpoints+i*8;if(!r[5])add(r[3],r[4],r[3],1,r[0],stamps);}
    }
    Gap fallback{};
    if(!gaps.empty())fallback=*std::max_element(gaps.begin(),gaps.end(),[](const Gap& a,const Gap& b){return a.b-a.a<b.b-b.a;});
    std::stable_sort(gaps.begin(),gaps.end(),[&](const Gap& a,const Gap& b){
        return std::make_tuple(overlap(a.a,a.b),a.b-a.a,a.b)>std::make_tuple(overlap(b.a,b.b),b.b-b.a,b.b);});
    auto publish=[&](const Gap& gap){out[1]=gap.a;out[2]=gap.b;out[3]=gap.anchor;out[4]=gap.kind;out[5]=gap.tid;};
    for(const auto& gap:gaps) {
        int64_t selected=-1;std::vector<size_t> preceding;
        for(size_t i=0;i<n;++i) {
            auto r=frames+i*4;if(!r[3]||r[2]>gap.anchor)continue;
            auto next=std::lower_bound(gap.starts->begin(),gap.starts->end(),r[2]);
            if(next==gap.starts->end()||*next!=gap.anchor)continue;
            preceding.push_back(i);
            if(selected<0||std::make_pair(r[2],r[1])>std::make_pair(frames[selected*4+2],frames[selected*4+1]))selected=i;
        }
        if(selected<0)continue;
        bool ambiguous=false;
        for(auto i:preceding)if(frames[i*4+2]==frames[selected*4+2]&&frames[i*4]!=frames[selected*4])ambiguous=true;
        if(ambiguous)continue;
        publish(gap);out[0]=selected;
        std::vector<size_t> prior;
        for(auto i:preceding)if(frames[i*4]==frames[selected*4]&&frames[i*4+2]<=start)prior.push_back(i);
        std::stable_sort(prior.begin(),prior.end(),[&](size_t a,size_t b){return frames[a*4+1]<frames[b*4+1];});
        size_t used=0;
        for(size_t j=prior.size()>2?prior.size()-2:0;j<prior.size();++j)
            if(static_cast<int64_t>(prior[j])!=selected&&used<2)out[6+used++]=prior[j];
        return 0;
    }
    if(!gaps.empty())publish(fallback);
    return 0;
} catch(...) {return 4;}

// Established application-marker long/multi selection.
// Rows: tid,start,end,prior,complete,observation overlap.
PERFSAGE_KERNEL int perfsage_select_application_window(const int64_t* rows,size_t n,
        int64_t start,int64_t end,int64_t threshold,int64_t* out) try {
    if((n&&!rows)||!out||end<=start||threshold<=0)return 2;
    std::fill(out,out+4,int64_t(-1));
    std::map<int64_t,std::vector<size_t>> threads;
    for(size_t i=0;i<n;++i)threads[rows[i*6]].push_back(i);
    int64_t best_overlap=-1,best_gap=-1,best_end=-1;
    std::vector<size_t> relevant;
    for(auto& entry:threads) {
        auto& ids=entry.second;
        std::stable_sort(ids.begin(),ids.end(),[&](size_t a,size_t b){
            return std::make_pair(rows[a*6+1],rows[a*6+2])<std::make_pair(rows[b*6+1],rows[b*6+2]);});
        std::vector<size_t> prior,active;
        for(auto i:ids)(rows[i*6+3]?prior:active).push_back(i);
        if(prior.size()>3)prior.erase(prior.begin(),prior.end()-3);
        active.insert(active.end(),prior.begin(),prior.end());
        std::stable_sort(active.begin(),active.end(),[&](size_t a,size_t b){return rows[a*6+1]<rows[b*6+1];});
        relevant.insert(relevant.end(),active.begin(),active.end());
        for(size_t j=1;j<active.size();++j) {
            auto p=active[j-1],c=active[j];auto a=rows[p*6+1],b=rows[c*6+1],gap=b-a;
            auto overlap=std::max(int64_t(0),std::min(b,end)-std::max(a,start));
            if(gap>threshold && std::make_tuple(overlap,gap,b)>std::make_tuple(best_overlap,best_gap,best_end)) {
                best_overlap=overlap;best_gap=gap;best_end=b;out[1]=p;out[2]=c;
            }
        }
    }
    for(auto i:relevant) {
        auto r=rows+i*6;if(!r[4]||r[2]-r[1]<=threshold)continue;
        auto key=std::make_tuple(!r[3],r[5],r[2]-r[1],r[2]);
        if(out[0]<0)out[0]=i;
        else {auto q=rows+out[0]*6;if(key>std::make_tuple(!q[3],q[5],q[2]-q[1],q[2]))out[0]=i;}
    }
    if(out[0]>=0)for(size_t i=0;i<n;++i) {
        auto r=rows+i*6,q=rows+out[0]*6;
        if(r[0]!=q[0]||!r[4]||r[2]>q[1])continue;
        if(out[3]<0||std::make_pair(r[1],r[2])>std::make_pair(rows[out[3]*6+1],rows[out[3]*6+2]))out[3]=i;
    }
    return 0;
} catch(...) {return 4;}

// Supported, bounded stage contributions. Overlapping scopes never count twice;
// unknown scopes and unresolved links leave their gap budget unexplained.
PERFSAGE_KERNEL int perfsage_fence_explanation_coverage(const int64_t* rows,size_t n,
        int64_t budget,int64_t* output) try {
    if((n&&!rows)||!output||budget<0)return 2;
    int64_t explained=0;std::map<int64_t,int64_t> seen;
    for(size_t i=0;i<n;++i) {
        const auto* r=rows+8*i;
        if(r[1]<r[0] || r[4]<0 || r[6]<=0)return 2;
        if(!r[5] || r[4]==0 || r[2]<0)continue;
        auto a=r[7]?r[2]:std::max(r[0],r[2]);
        auto b=r[7]?a+std::min(r[1]-r[0],std::max(int64_t(0),r[3]-a)):std::max(a,std::min(r[1],r[3]));int64_t duplicate=0;
        auto outside=(r[1]-r[0])-(b-a);
        auto lost=r[7]?0:outside>INT64_MAX/r[6]?INT64_MAX:outside*r[6];
        auto contribution=std::max(int64_t(0),r[4]-lost);
        auto it=seen.lower_bound(a);
        if(it!=seen.begin()){auto prior=std::prev(it);if(prior->second>=a)it=prior;}
        auto merged_a=a,merged_b=b;
        while(it!=seen.end() && it->first<=b) {
            auto left=std::max(a,it->first),right=std::min(b,it->second);
            if(right>left)duplicate+=right-left;
            merged_a=std::min(merged_a,it->first);merged_b=std::max(merged_b,it->second);
            it=seen.erase(it);
        }
        explained+=std::min({contribution,std::max(int64_t(0),b-a-duplicate),budget-explained});
        seen.emplace(merged_a,merged_b);
    }
    output[0]=explained;output[1]=budget-explained;
    return 0;
} catch(...) {return 4;}
