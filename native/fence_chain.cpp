#include "kernel_api.h"
#include <algorithm>
#include <array>
#include <cstring>
#include <regex>
#include <string>
#include <unordered_map>
#include <vector>

// Borrowed, trace-local marker catalogue. No facts, queries or root rules here.
struct FenceMarker {
    int64_t start,end,tid,pid,id,parent;
    const char *name,*thread;
};
namespace {
struct Marker {
    int64_t vsync=-1,frame=-1,flag_pid=-1,flag_seq=-1;
    std::string fence_key;
    std::vector<std::pair<int64_t,int64_t>> flags;
    bool comp=false,render=false,rs=false,app=false,draw=false,sf=false,swap=false,transaction=false,command=false,wait=false;
};
int64_t number(const std::string& s,const std::regex& pattern) {
    std::smatch match;
    return std::regex_search(s,match,pattern)?std::stoll(match[1].str()):-1;
}
}
PERFSAGE_KERNEL int perfsage_fence_chain_abi() {return 2;}
// Output: comp,render,rs,app,draw,sf,fence,scope-start,scope-end,status,
// followed by six disjoint stage bounds: app,draw,SF,RS-main,RS-render,composition.
// status 0 complete; 1 RS link missing; 2 application link missing/ambiguous.
PERFSAGE_KERNEL int perfsage_reverse_fence_chains(const FenceMarker* input,size_t count,
        int64_t start,int64_t end,int64_t platform,int64_t* output,size_t capacity,size_t* amount) {
    if(!amount || (count && !input) || (capacity && !output) || end<=start || platform<0 || platform>2)return 2;
    *amount=0;
    try {
        const std::regex vsync("vsyncId[:=]([0-9]+)",std::regex::icase);
        const std::regex frame("(?:doFrame|DrawFrames?|drawFrame)[ (]+([0-9]+)",std::regex::icase);
        const std::regex flag("(?:transactionFlag:)?\\[([0-9]+),([0-9]+)\\]");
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
            std::string name(x.name),thread(x.thread);auto& p=parsed[i];
            p.vsync=number(name,vsync);p.frame=number(name,frame);
            p.comp=thread.find("CompThread_")==0 && name.find("CommitLayers")!=std::string::npos;
            p.render=thread.find("RSUniRenderThre")==0 && name.find("Render vsyncId:")!=std::string::npos;
            p.rs=name.find("ReceiveVsync name:rs")!=std::string::npos;
            p.app=name.find("ReceiveVsync name:WM_")!=std::string::npos || name.find("doFrame")!=std::string::npos;
            p.draw=thread.find("RenderThread")==0 && p.frame>=0 && name.find("doFrame")==std::string::npos;
            p.sf=(thread.find("surfaceflinger")!=std::string::npos || thread.find("SurfaceFlinger")!=std::string::npos) &&
                (name.find("present")!=std::string::npos || name.find("Present")!=std::string::npos ||
                 name.find("commit")!=std::string::npos || name.find("onMessageRefresh")!=std::string::npos || name.find("postComposition")!=std::string::npos);
            p.swap=name.find("swapBuffers")!=std::string::npos || name.find("SwapBuffers")!=std::string::npos;
            p.wait=name.find("Waiting for PresentFence_")!=std::string::npos;
            std::smatch key;if(std::regex_search(name,key,fence_key))p.fence_key=key[1].str()+":"+key[2].str();
            p.transaction=name.find("MarshRSTransactionData")!=std::string::npos;
            p.command=name.find("RSMainThread::ProcessCommand")!=std::string::npos;
            std::smatch m;if((p.transaction || p.command) && std::regex_search(name,m,flag)) {
                p.flag_pid=std::stoll(m[1].str());p.flag_seq=std::stoll(m[2].str());
            }
            if(p.command)for(auto it=std::sregex_iterator(name.begin(),name.end(),flag);it!=std::sregex_iterator();++it)
                p.flags.emplace_back(std::stoll((*it)[1].str()),std::stoll((*it)[2].str()));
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
            if(p.transaction)transactions[std::to_string(p.flag_pid)+":"+std::to_string(p.flag_seq)].push_back(i);
        }
        auto ancestor=[&](size_t child,size_t parent) {
            size_t cursor=child;
            for(size_t depth=0;depth<64;++depth) {
                auto found=ids.find(input[cursor].parent);
                if(found==ids.end() || found->second==cursor)break;
                cursor=found->second;if(cursor==parent)return true;
            }
            return false;
        };
        auto within=[&](size_t child,size_t parent) {
            return input[child].tid==input[parent].tid && input[child].start>=input[parent].start && input[child].end<=input[parent].end;
        };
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
            for(auto i:fence_markers)if(ancestor(i,comp) || within(i,comp)) {
                int64_t selected=-1;
                for(auto wait:waits[parsed[i].fence_key])if(input[wait].start>=input[i].start && input[wait].end>=input[comp].end &&
                    input[wait].pid==input[comp].pid && (selected<0 || input[wait].start<input[selected].start))selected=static_cast<int64_t>(wait);
                if(selected>=0){fence=selected;endpoint=input[selected].end;}
            }
            // Composition coverage, never application-frame or wait-end coverage.
            // Upstream application work may precede the user's entire window;
            // its correlated fence can complete after that window as well.
            if(*amount>=capacity)return 2;
            int64_t row[22];std::fill(row,row+22,-1);
            row[0]=static_cast<int64_t>(comp);row[6]=fence;row[8]=endpoint;row[9]=1;
            auto v=parsed[comp].vsync;
            if(v>=0 && input[comp].pid>=0) {
                row[1]=unique(renders[v],input[comp].pid,input[comp].start);
                if(row[1]>=0)row[2]=unique(mains[v],input[comp].pid,input[row[1]].start);
            }
            if(row[2]>=0) {
                row[9]=2;
                // Harmony uses the exact application transaction consumed by this RS callback.
                if(platform!=1) {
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
                    auto sf=std::upper_bound(sfs.begin(),sfs.end(),input[row[2]].start,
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
            std::copy(row,row+22,output+22*(*amount));++*amount;
        }
        std::vector<std::array<int64_t,22>> ordered(*amount);
        for(size_t i=0;i<*amount;++i)std::copy(output+22*i,output+22*(i+1),ordered[i].begin());
        // A recorded AOSP presentation may be retained across several RS
        // callbacks. It is not a fresh application frame for every callback.
        std::stable_sort(ordered.begin(),ordered.end(),[&](const auto& a,const auto& b){
            return (a[2]>=0?input[a[2]].start:a[8])<(b[2]>=0?input[b[2]].start:b[8]);});
        std::unordered_map<int64_t,int64_t> consumed_draw,consumed_sf;
        for(auto& row:ordered)if(row[9]==0 && row[4]>=0) {
            auto rs_id=parsed[row[2]].vsync;
            auto d=consumed_draw.find(row[4]),s=consumed_sf.find(row[5]);
            if((d!=consumed_draw.end() && d->second!=rs_id) || (s!=consumed_sf.end() && s->second!=rs_id))row[9]=4;
            else {consumed_draw[row[4]]=rs_id;consumed_sf[row[5]]=rs_id;}
        }
        std::stable_sort(ordered.begin(),ordered.end(),[](const auto& a,const auto& b){return a[8]>b[8];});
        *amount=0;
        for(const auto& row:ordered) {
            auto comp=static_cast<size_t>(row[0]);
            if(input[comp].end<=start || input[comp].start>=end)continue;
            std::copy(row.begin(),row.end(),output+22*(*amount));++*amount;
        }
        return 0;
    } catch(const std::bad_alloc&) {return 4;} catch(...) {return 2;}
}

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
