#include "kernel_api.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <map>
#include <set>
#include <unordered_set>
#include <vector>
#include <string>
#include "operation_target_fault.h"

// Ten-column saved operation inventory; return target-fault group admission
// before callers allocate/compute medians for the retained operation groups.
PERFSAGE_KERNEL int perfsage_operation_target_fault_mask(const int64_t* rows,size_t n,
    size_t groups,std::uint8_t* output) try {
    if((!rows&&n)||(!output&&groups))return 2;
    if(groups)std::fill(output,output+groups,0);
    for(size_t i=0;i<n;++i) {
        const auto* row=rows+i*10;
        if(row[0]<0||static_cast<size_t>(row[0])>=groups||(row[1]!=0&&row[1]!=1)||row[6]<0)return 2;
        if(perfsage::operation_projection::target_fault(int(row[1]),row[6]))output[row[0]]=1;
    }
    return 0;
} catch (...) {return 4;}

// Compact saved-sample statistics. Rows: metric group, side (0/1), value.
// Empty populations stay NaN; no missing sample is replaced with zero.
PERFSAGE_KERNEL int perfsage_resource_sample_medians(const double* rows, size_t n,
    size_t groups, double* output) try {
    if ((!rows && n) || (!output && groups)) return 2;
    std::vector<std::array<std::vector<double>,2>> values(groups);
    for (size_t i=0;i<n;++i) {
        const auto* row=rows+i*3;
        if (!std::isfinite(row[0]) || row[0]<0 || std::floor(row[0])!=row[0] ||
            row[0]>=static_cast<double>(groups) || (row[1]!=0 && row[1]!=1) ||
            !std::isfinite(row[2])) return 2;
        values[static_cast<size_t>(row[0])][static_cast<size_t>(row[1])].push_back(row[2]);
    }
    for (size_t group=0;group<groups;++group) {
        for (size_t side=0;side<2;++side) {
            auto& samples=values[group][side];
            output[group*5+3+side]=static_cast<double>(samples.size());
            double value=std::numeric_limits<double>::quiet_NaN();
            if (!samples.empty()) {
                auto middle=samples.begin()+static_cast<std::ptrdiff_t>(samples.size()/2);
                std::nth_element(samples.begin(),middle,samples.end());value=*middle;
                if (samples.size()%2==0) value=*std::max_element(samples.begin(),middle)/2.0+value/2.0;
            }
            output[group*5+side]=value;
        }
        output[group*5+2]=output[group*5]-output[group*5+1];
    }
    return 0;
} catch (...) {return 4;}

// Saved per-execution inventory: group, side, physical identity, interval identity,
// total/normal/anomaly/unknown frame counts, operation start/end (or both -1).
PERFSAGE_KERNEL int perfsage_saved_operation_statistics(const int64_t* rows,size_t n,
    size_t groups,double* output) try {
    if((!rows&&n)||(!output&&groups))return 2;
    struct Side {std::set<int64_t> executions,intervals;std::array<int64_t,4> counts{};std::vector<double> durations;};
    std::vector<std::array<Side,2>> values(groups);
    for(size_t i=0;i<n;++i) {
        const auto* row=rows+i*10;
        if(row[0]<0||static_cast<size_t>(row[0])>=groups||(row[1]!=0&&row[1]!=1)||row[2]<0||row[3]<0)return 2;
        for(size_t j=4;j<8;++j)if(row[j]<0||row[j]>9007199254740991LL)return 2;
        if(row[5]>row[4]||row[6]>row[4]-row[5]||row[7]!=row[4]-row[5]-row[6])return 2;
        if(!((row[8]==-1&&row[9]==-1)||(row[8]>=0&&row[9]>=row[8])))return 2;
        auto& side=values[static_cast<size_t>(row[0])][static_cast<size_t>(row[1])];
        if(!side.intervals.insert(row[3]).second)continue;
        side.executions.insert(row[2]);
        for(size_t j=0;j<4;++j) {
            if(side.counts[j]>9007199254740991LL-row[4+j])return 2;
            side.counts[j]+=row[4+j];
        }
        if(row[8]>=0)side.durations.push_back(static_cast<double>(row[9]-row[8]));
    }
    for(size_t group=0;group<groups;++group) {
        auto* out=output+group*16;
        std::fill(out,out+16,std::numeric_limits<double>::quiet_NaN());
        for(size_t s=0;s<2;++s) {
            auto& side=values[group][s];out[s]=static_cast<double>(side.executions.size());
            for(size_t j=0;j<4;++j)out[2+j*2+s]=static_cast<double>(side.counts[j]);
            if(!side.durations.empty()) {
                auto middle=side.durations.begin()+static_cast<std::ptrdiff_t>(side.durations.size()/2);
                std::nth_element(side.durations.begin(),middle,side.durations.end());
                out[10+s]=*middle;
                if(side.durations.size()%2==0)out[10+s]=*std::max_element(side.durations.begin(),middle)/2.0+*middle/2.0;
            }
            const auto measured=side.counts[1]+side.counts[2];
            if(measured)out[13+s]=static_cast<double>(side.counts[2])/static_cast<double>(measured);
        }
        out[12]=out[10]-out[11];out[15]=out[13]-out[14];
    }
    return 0;
} catch (...) {return 4;}

namespace {
bool unresolved_conclusion_title(const std::string& title) {
    static const std::set<std::string> labels{"原因未明确","原因未明","根因未明确","原因待确认",
        "长帧原因待确认","帧间隔原因待确认","Fence关联帧原因待确认"};
    return labels.count(title)!=0;
}
std::string conclusion_mechanism(const char* name) {
    std::string value(name);
    for(;;){
        if(value.compare(0,8,"blocker_")==0)value.erase(0,8);
        else if(value.compare(0,10,"pre_frame:")==0)value.erase(0,10);
        else break;
    }
    if(value=="runtime_gc_pause"||value=="runtime_pause"||value=="gc_completion_wait")return "gc_pause";
    if(value=="shader_compilation")return "shader_compile";
    if(value.compare(0,11,"phase_work_")==0)return "phase_function_load";
    if(value.compare(0,22,"sparse_blocker_running_")==0)return "function_load";
    if(value.compare(0,10,"rare_work_")==0)return "rare_function_load";
    if(value=="android_monitor_wait"||value.compare(0,10,"java_lock_")==0)return "java_monitor";
    return value;
}
}
// Public root IDs have one registry. Scope 0 is unresolved, 1 frame participant,
// 2 upstream dependency. A known participant wins over legacy blocker prefixes.
PERFSAGE_KERNEL int perfsage_conclusion_identity(const char* name,const char* kind,
        int participant,int dependency,int declared,char* out,size_t capacity,int* scope) try {
    if(!name||!kind||!scope||participant<0||participant>1||dependency<0||dependency>1||declared<0||declared>2)return -2;
    auto identity=conclusion_mechanism(name);
    if(identity=="lock_contention"||identity=="java_monitor"||identity.compare(0,19,"scheduler_repeated_")==0){
        const std::string lock(kind);
        if(lock=="java_monitor"||lock=="art_runtime_lock"||lock=="mixed_java_locks")identity=lock;
    }
    if(capacity<identity.size()+1||!out)return static_cast<int>(identity.size()+1);
    std::copy(identity.begin(),identity.end(),out);out[identity.size()]=0;
    *scope=participant?1:dependency?2:declared?declared:
        (std::string(name).compare(0,8,"blocker_")==0||std::string(name).compare(0,22,"sparse_blocker_running_")==0?2:0);
    return 0;
} catch(...) {return -4;}
// One owner per public conclusion ID in this frame. Scope and causal identities
// describe evidence provenance; they do not partition public conclusions.
// Rows: causal identity, title identity,
// generic function, coarse explanation, eligible, complete marker evidence, scope.
// Markers: conclusion,thread identity,function identity,start,end. Strings and
// integer identities are borrowed only for this call. Actions: 1 merge,2 suppress.
// Sources identify the input supplying each surviving group's canonical root ID.
PERFSAGE_KERNEL int perfsage_conclusion_merge_abi() {return 4;}
PERFSAGE_KERNEL int perfsage_conclusion_placeholder(const char* title) try {
    return title?(unresolved_conclusion_title(title)?1:0):-2;
} catch(...) {return -4;}
PERFSAGE_KERNEL int perfsage_merge_conclusions(const char* const* names,const char* const* titles,const int64_t* rows,size_t n,
        const int64_t* markers,size_t m,const int64_t* identities,size_t k,int64_t* owners,int64_t* actions,int64_t* sources) try {
    if((n&&(!names||!titles||!rows||!owners||!actions||!sources))||(m&&!markers)||(k&&!identities))return 2;
    using Marker=std::array<int64_t,4>;
    std::vector<std::set<Marker>> evidence(n);
    std::vector<std::map<int64_t,int64_t>> causal(n);
    std::vector<std::string> mechanisms;mechanisms.reserve(n);
    for(size_t i=0;i<n;++i){auto r=rows+i*7;
        if(!names[i]||!titles[i]||r[0]<-1||r[1]<0)return 2;
        for(size_t j=2;j<6;++j)if(r[j]<0||r[j]>1)return 2;
        if(r[6]<0||r[6]>2)return 2;
        mechanisms.push_back(conclusion_mechanism(names[i]));
    }
    for(size_t i=0;i<m;++i){auto r=markers+i*5;
        if(r[0]<0||static_cast<uint64_t>(r[0])>=n||r[1]<0||r[2]<0||r[4]<=r[3])return 2;
        evidence[r[0]].insert({r[1],r[2],r[3],r[4]});
    }
    for(size_t i=0;i<k;++i){auto r=identities+i*3;
        if(r[0]<0||static_cast<uint64_t>(r[0])>=n||r[1]<0||r[2]<0)return 2;
        auto inserted=causal[r[0]].emplace(r[1],r[2]);
        if(!inserted.second&&inserted.first->second!=r[2])return 2;
    }
    std::vector<int64_t> selected(n),decisions(n,0),canonical(n);
    for(size_t i=0;i<n;++i){selected[i]=canonical[i]=static_cast<int64_t>(i);auto current=rows+i*7;
        if(!current[4]||unresolved_conclusion_title(titles[i]))continue;
        for(size_t j=0;j<i;++j){if(selected[j]!=static_cast<int64_t>(j))continue;
            auto previous=rows+j*7;
            if(!previous[4]||unresolved_conclusion_title(titles[j]))continue;
            const bool scoped=current[6]!=0;
            bool conflict=false;
            for(const auto& identity:causal[i]){auto found=causal[j].find(identity.first);
                if(found!=causal[j].end()&&found->second!=identity.second){conflict=true;break;}}
            const auto& a=evidence[j];const auto& b=evidence[i];
            bool same=mechanisms[i]==mechanisms[j]&&!mechanisms[i].empty();
            bool coarse=current[6]==previous[6]&&(!conflict||scoped)&&
                previous[2]&&current[3]&&current[5]&&previous[5]&&!b.empty()&&
                std::includes(a.begin(),a.end(),b.begin(),b.end());
            if(!same&&!coarse)continue;
            selected[i]=static_cast<int64_t>(j);decisions[i]=same?1:2;
            if(coarse&&!same&&mechanisms[j]=="function_load"&&!mechanisms[i].empty()){
                // Rarity describes these calls' investigation priority, not a
                // new mechanism. Keep the original root and its accounting.
                if(mechanisms[i]!="rare_function_load"){
                    mechanisms[j]=mechanisms[i];canonical[j]=static_cast<int64_t>(i);
                }
                decisions[i]=1;
            }
            if(same){evidence[j].insert(b.begin(),b.end());causal[j].insert(causal[i].begin(),causal[i].end());}
            break;
        }
    }
    // A generic root can acquire a concrete ID after another root with that ID
    // survived. Close those groups and flatten owners before publishing the plan.
    std::map<std::string,int64_t> first;
    for(size_t i=0;i<n;++i){
        if(selected[i]!=static_cast<int64_t>(i)||!rows[i*7+4]||mechanisms[i].empty()||unresolved_conclusion_title(titles[i]))continue;
        auto inserted=first.emplace(mechanisms[i],static_cast<int64_t>(i));
        if(!inserted.second){selected[i]=inserted.first->second;decisions[i]=1;}
    }
    for(size_t i=0;i<n;++i){
        auto owner=selected[i];
        while(selected[owner]!=owner)owner=selected[owner];
        selected[i]=owner;
    }
    if(n){std::copy(selected.begin(),selected.end(),owners);std::copy(decisions.begin(),decisions.end(),actions);
        std::copy(canonical.begin(),canonical.end(),sources);}
    return 0;
} catch(...) {return 4;}

// Exact-frame association is established by the caller. Partition the frame's
// responsibility path, replacing main-thread postAndWait by renderer time.
// Input rows: start,end,marker complete,exact main frame. Output rows: owner (0 main/1 render),
// start,end. Empty output means no complete handoff, retaining the old scope.
PERFSAGE_KERNEL int perfsage_frame_handoff(const int64_t* rows,
        const char* const* names,const size_t* sizes,size_t n,int64_t a,int64_t b,
        int64_t* out,size_t capacity,size_t* count) try {
    if(!count||a<0||b<=a||(n&&(!rows||!names||!sizes))||!out)return 2;
    *count=0;std::vector<std::pair<int64_t,int64_t>> waits,frames;
    for(size_t i=0;i<n;++i) {
        const auto r=rows+i*4;
        if(r[0]<0||r[1]<r[0]||r[2]<0||r[2]>1||r[3]<0||r[3]>1)return 2;
        if(r[2]&&r[3])frames.emplace_back(r[0],r[1]);
    }
    if(frames.size()!=1)return 0;
    for(size_t i=0;i<n;++i) {
        const auto r=rows+i*4;
        if(r[0]<0||r[1]<r[0]||(!names[i]&&sizes[i]))return 2;
        const std::string name(names[i]?names[i]:"",sizes[i]);
        // Accept the traced method and its qualified spelling, not arbitrary
        // functions whose name merely contains the token.
        const auto p=name.find("postAndWait");
        if(p==std::string::npos||!r[2])continue;
        if(r[0]<frames[0].first||r[1]>frames[0].second)continue;
        const auto word=[](char c){return (c>='a'&&c<='z')||(c>='A'&&c<='Z')||
            (c>='0'&&c<='9')||c=='_';};
        if((p&&word(name[p-1]))||(p+11<name.size()&&word(name[p+11])))continue;
        const auto x=std::max(a,r[0]),y=std::min(b,r[1]);
        if(y>x)waits.emplace_back(x,y);
    }
    if(waits.empty())return 0;
    std::sort(waits.begin(),waits.end());
    std::vector<std::pair<int64_t,int64_t>> joined;
    for(auto s:waits) {
        if(!joined.empty()&&s.first<=joined.back().second)
            joined.back().second=std::max(joined.back().second,s.second);
        else joined.push_back(s);
    }
    std::vector<std::array<int64_t,3>> plan;int64_t cursor=a;
    for(auto s:joined) {
        if(cursor<s.first)plan.push_back({0,cursor,s.first});
        plan.push_back({1,s.first,s.second});cursor=s.second;
    }
    if(cursor<b)plan.push_back({0,cursor,b});
    if(plan.size()>capacity)return 3;
    for(size_t i=0;i<plan.size();++i)std::copy(plan[i].begin(),plan[i].end(),out+i*3);
    *count=plan.size();return 0;
} catch(...) {return 1;}

extern "C" int perfsage_exclusive_load(const int64_t*,const int64_t*,size_t,
    const int64_t*,const int64_t*,const int64_t*,const int64_t*,size_t,int64_t*);

// Report-only mechanism impact. Rows: problem,cause,span-start,span-end,
// measured contribution (-1 unknown), exact attribution flag. No root decisions.
PERFSAGE_KERNEL int perfsage_problem_impacts(const int64_t* rows,size_t n,size_t p,
        int64_t budget,int64_t* out) try {
    if((n&&!rows)||!out||budget<0)return 2;
    struct Cause {int64_t problem=-1,impact=-1;bool exact=true;std::vector<std::pair<int64_t,int64_t>> spans;};
    std::map<int64_t,Cause> causes;
    for(size_t i=0;i<n;++i) {
        auto r=rows+i*6;if(r[0]<0||static_cast<size_t>(r[0])>=p||r[1]<0||r[2]<0||r[3]<r[2]||r[4]<-1)return 2;
        auto& c=causes[r[1]];
        if(c.problem>=0&&(c.problem!=r[0]||c.impact!=r[4]))return 2;
        c.problem=r[0];c.impact=r[4];c.exact=c.exact&&r[5]==1;
        if(r[3]>r[2])c.spans.emplace_back(r[2],r[3]);
    }
    auto duration=[](std::vector<std::pair<int64_t,int64_t>> spans){
        std::sort(spans.begin(),spans.end());int64_t total=0,a=0,b=0;bool first=true;
        for(auto s:spans) {if(first){a=s.first;b=s.second;first=false;}
            else if(s.first<=b)b=std::max(b,s.second);else {total+=b-a;a=s.first;b=s.second;}}
        return total+(first?0:b-a);
    };
    std::vector<int64_t> maximum(p,-1);std::vector<bool> exact(p,true),known(p,false);
    std::vector<std::vector<std::pair<int64_t,int64_t>>> spans(p);
    for(auto& entry:causes) {
        auto& c=entry.second;auto i=static_cast<size_t>(c.problem);
        if(c.impact<0){exact[i]=false;continue;}
        known[i]=true;maximum[i]=std::max(maximum[i],c.impact);
        exact[i]=exact[i]&&c.exact&&duration(c.spans)==c.impact;
        spans[i].insert(spans[i].end(),c.spans.begin(),c.spans.end());
    }
    int64_t dominant=-1,best=-1;
    for(size_t i=0;i<p;++i) {
        auto impact=known[i]?std::min(budget,exact[i]?duration(spans[i]):maximum[i]):-1;
        out[3*i]=impact;out[3*i+1]=known[i]&&exact[i];out[3*i+2]=known[i];
        if(impact>best){best=impact;dominant=static_cast<int64_t>(i);}
    }
    out[3*p]=dominant;return 0;
} catch(...) {return 4;}

// Deduplicate actual observations per mechanism and rank the portfolio by
// measured time, then affected observations. Unknown contributions stay unknown.
PERFSAGE_KERNEL int perfsage_problem_totals(const int64_t* rows,size_t n,size_t p,int exclusive,
        int64_t* out,int64_t* order) try {
    if((n&&!rows)||(p&&(!out||!order)))return 2;
    std::map<std::pair<int64_t,int64_t>,std::pair<int64_t,bool>> members;
    for(size_t i=0;i<n;++i) {
        auto r=rows+4*i;if(r[0]<0||static_cast<size_t>(r[0])>=p||r[1]<0||r[2]<-1)return 2;
        auto key=std::make_pair(r[0],r[1]);auto found=members.find(key);
        if(found==members.end())members.emplace(key,std::make_pair(r[2],r[3]==1));
        else {found->second.first=std::max(found->second.first,r[2]);found->second.second=found->second.second&&r[3]==1;}
    }
    if(exclusive) {
        std::map<int64_t,std::pair<std::pair<int64_t,int64_t>,std::pair<int64_t,bool>>> winners;
        for(const auto& member:members) {
            if(member.second.first<=0)continue;
            auto observation=member.first.second;auto found=winners.find(observation);
            if(found==winners.end()||member.second.first>found->second.second.first)winners[observation]=member;
        }
        members.clear();for(const auto& winner:winners)members.insert(winner.second);
    }
    std::fill(out,out+4*p,int64_t(0));for(size_t i=0;i<p;++i){out[4*i+3]=1;order[i]=i;}
    for(auto& member:members) {
        auto i=member.first.first;auto value=member.second.first;++out[4*i+1];
        if(value<0){++out[4*i+2];out[4*i+3]=0;}
        else {if(value>std::numeric_limits<int64_t>::max()-out[4*i])return 2;out[4*i]+=value;
            if(!member.second.second)out[4*i+3]=0;}
    }
    std::stable_sort(order,order+p,[&](int64_t a,int64_t b){
        if(out[4*a]!=out[4*b])return out[4*a]>out[4*b];return out[4*a+1]>out[4*b+1];});
    return 0;
} catch(...) {return 4;}

// Sparse blocker rows: recognized mechanism, exclusive Running, calls,
// Unicode name rank, non-common-stage flag. Output: promote thread, point index.
PERFSAGE_KERNEL int perfsage_select_sparse_blocker_work(const int64_t* rows,size_t n,
    int64_t contribution,int64_t running,int64_t known,int64_t unknown,int64_t interrupt,
    int64_t minimum,int64_t supply_insufficient,int64_t already_supported,int64_t identity_valid,
    int64_t* output) {
    if ((!rows && n) || !output) return 2;
    for(auto value:{contribution,running,known,unknown,interrupt,minimum})
        if(value<0 || value>9007199254740991LL)return 2;
    output[0]=0;output[1]=-1;int64_t covered=0;
    for(size_t i=0;i<n;++i) {
        const auto* row=rows+i*5;
        for(size_t j=0;j<5;++j)if(row[j]<0 || row[j]>9007199254740991LL)return 2;
        covered+=std::min(row[1],running-covered);
    }
    if(!contribution || known*100<contribution*95 || known*100>contribution*105 ||
       unknown*100>contribution*5 || running*10<contribution*6 || running<minimum ||
       covered*10>=running || supply_insufficient || already_supported || !identity_valid ||
       interrupt>std::max(running/2,int64_t(1000000)))return 0;
    output[0]=1;double best=-1;int64_t recognized=-1,rank=-1;
    for(size_t i=0;i<n;++i) {
        const auto* row=rows+i*5;
        if(!row[1] || !row[4])continue;
        double score=double(row[1])*(1+std::log1p(double(row[2])));
        if(row[0]>recognized || (row[0]==recognized && (score>best || (score==best && row[3]>rank)))) {
            recognized=row[0];best=score;rank=row[3];output[1]=int64_t(i);
        }
    }
    return 0;
}

// Phase rows: exclusive Running, calls, reference Running/call sums, name rank.
// Population means and weighted deviation ranking belong to this kernel.
PERFSAGE_KERNEL int perfsage_select_phase_work(const int64_t* rows,size_t n,
    int64_t reference_frames,int64_t minimum,int64_t* output) {
    if((!rows && n) || !output || reference_frames<0 || minimum<0)return 2;
    output[0]=-1;double best=-1;int64_t best_running=-1,best_rank=-1;
    for(size_t i=0;i<n;++i) {
        const auto* row=rows+i*5;
        for(size_t j=0;j<5;++j)if(row[j]<0 || row[j]>9007199254740991LL)return 2;
        if(reference_frames<3 || row[0]<minimum || !row[1])continue;
        double time=double(row[2])/double(reference_frames),calls=double(row[3])/double(reference_frames);
        double dt=std::max(0.0,double(row[0])-time)/std::max({double(row[0]),time,1.0});
        double dc=std::max(0.0,double(row[1])-calls)/std::max({double(row[1]),calls,1.0});
        double score=double(row[0])*(dt+dc)/2;
        if(score<=0)continue;
        if(score>best || (score==best && (row[0]>best_running || (row[0]==best_running && row[4]>best_rank)))) {
            best=score;best_running=row[0];best_rank=row[4];output[0]=int64_t(i);
        }
    }
    return 0;
}

// Policy codes are private ABI values. Presentation and evidence remain callers'
// responsibility; all order ties use caller-provided Unicode lexical ranks.
PERFSAGE_KERNEL int perfsage_select_states(const int64_t* states, int64_t duration,
                                         int64_t* selected, int64_t* count) try {
    if (!states || !selected || !count || duration < 0 || duration > 90071992547409LL) return 2;
    std::vector<int64_t> order;
    for (int64_t i=0;i<5;++i) {
        if (states[i]<0 || states[i]>90071992547409LL) return 2;
        if (states[i]>0) order.push_back(i);
    }
    std::stable_sort(order.begin(),order.end(),[&](auto a,auto b){return states[a]>states[b];});
    size_t n=3;
    if (!order.empty() && states[order[0]]*100>duration*60) n=1;
    else if (!order.empty() && (states[order[0]]+(order.size()>1?states[order[1]]:0))*100>duration*80) n=2;
    *count=static_cast<int64_t>(std::min(n,order.size()));
    for (int64_t i=0;i<*count;++i) selected[i]=order[static_cast<size_t>(i)];
    return 0;
} catch (...) {return 4;}

// Running precedence: supply, CPU-local interrupts, exclusive function work.
// A dominant but unexplained Running state must not hide substantial waits.
// Also used before querying facts, so fallback never depends on missing IO facts.
PERFSAGE_KERNEL int perfsage_running_fallback_states(const int64_t* states,int64_t duration,
    int64_t* selected,int64_t* count) try {
    if (perfsage_select_states(states,duration,selected,count)) return 2;
    std::vector<int64_t> order;
    for(int64_t i=0;i<5;++i) if(states[i]>0 && states[i]*10>=duration) order.push_back(i);
    std::stable_sort(order.begin(),order.end(),[&](auto a,auto b){return states[a]>states[b];});
    for(const auto state:order) {
        if(*count>=3) break;
        if(std::find(selected,selected+*count,state)==selected+*count) selected[(*count)++]=state;
    }
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_running_branch(int64_t supply_insufficient, int64_t paired,
    int64_t duration, int64_t interrupt_ns, int64_t interrupt_delta, int64_t* branch) {
    if (!branch || duration<0) return 2;
    *branch=supply_insufficient?1:(interrupt_ns>std::max(duration/2,int64_t(1000000)) &&
                                  (!paired || interrupt_delta>0)?2:3);
    return 0;
}

// rows: Running, delta, call delta, call count, Unicode name rank.
// outputs: selected index (-1 absent), supported, up to five detail indices.
PERFSAGE_KERNEL int perfsage_select_function(const double* rows, size_t n, int64_t paired,
    int64_t minimum, int64_t* output) try {
    if ((!rows && n) || !output) return 2;
    std::vector<size_t> candidates, details;
    for (size_t i=0;i<n;++i) {
        details.push_back(i);
        if (!paired || rows[i*5+1]>0 || rows[i*5+2]>0) candidates.push_back(i);
    }
    auto less=[&](size_t a,size_t b){
        if (paired && rows[a*5+1]!=rows[b*5+1]) return rows[a*5+1]>rows[b*5+1];
        if (rows[a*5]!=rows[b*5]) return rows[a*5]>rows[b*5];
        return rows[a*5+4]<rows[b*5+4];
    };
    // Absolute mode preserves the already-accounted Running/wall/name order.
    if (paired) std::stable_sort(candidates.begin(),candidates.end(),less);
    std::fill(output,output+8,int64_t(-1));
    if (candidates.empty()) return 0;
    const size_t top=candidates[0]; output[0]=static_cast<int64_t>(top);
    // A positive paired Running delta is itself measured CPU execution; in
    // absolute mode explanatory is the measured exclusive Running amount.
    // Never promote elapsed API wall time or a count-only increase.
    const auto explanatory=rows[top*5+(paired?1:0)];
    output[1]=(explanatory>0 && explanatory>=static_cast<double>(minimum))?1:0;
    std::stable_sort(details.begin(),details.end(),[&](size_t a,size_t b){
        if (rows[a*5]!=rows[b*5]) return rows[a*5]>rows[b*5];
        if (rows[a*5+3]!=rows[b*5+3]) return rows[a*5+3]>rows[b*5+3];
        return rows[a*5+4]<rows[b*5+4];
    });
    size_t used=0;
    for (size_t i:details) if (i!=top && rows[i*5]>0 && used<5) output[3+used++]=static_cast<int64_t>(i);
    output[2]=static_cast<int64_t>(used);
    return 0;
} catch (...) {return 4;}

// rows: group, canonical call identity, four durations, leaf; group order is
// first appearance. Identity dedup changes counts only, never time accounting.
PERFSAGE_KERNEL int perfsage_project_loads(const int64_t* rows, size_t n, size_t groups,
                                         int64_t* output) {
    if ((!rows && n) || (!output && groups)) return 2;
    try {
        std::vector<std::unordered_set<int64_t>> seen(groups);
        std::fill(output,output+groups*6,int64_t(0));
        for (size_t i=0;i<n;++i) {
            const int64_t* row=rows+i*7;
            if (row[0]<0 || static_cast<size_t>(row[0])>=groups) return 2;
            auto* dest=output+static_cast<size_t>(row[0])*6;
            if (seen[static_cast<size_t>(row[0])].insert(row[1]).second) ++dest[0];
            for (size_t j=0;j<4;++j) {
                if (row[2+j]<0 || dest[1+j]>std::numeric_limits<int64_t>::max()-row[2+j]) return 2;
                dest[1+j]+=row[2+j];
            }
            dest[5]+=row[6]?1:0;
        }
    } catch (...) {return 4;}
    return 0;
}

// Reuse exclusive accounting, but keep its per-call numeric result in C++.
// Python supplies only canonical identities; no numeric roundtrip/repacking.
PERFSAGE_KERNEL int perfsage_exclusive_projection(const int64_t* bounds,const int64_t* running,size_t n,
    const int64_t* offsets,const int64_t* children,const int64_t* child_running,
    const int64_t* scheduler,size_t scheduler_count,const int64_t* identities,size_t groups,int64_t* output) try {
    if ((!identities && n) || (!output && groups)) return 2;
    std::vector<int64_t> numeric(n*2), rows(n*7);
    const int status=perfsage_exclusive_load(bounds,running,n,offsets,children,child_running,scheduler,scheduler_count,numeric.data());
    if (status) return status;
    for (size_t i=0;i<n;++i) {
        auto* row=rows.data()+i*7;
        row[0]=identities[i*2];row[1]=identities[i*2+1];
        row[2]=numeric[i*2];row[3]=numeric[i*2+1];row[4]=running[i];
        row[5]=std::max(int64_t(0),bounds[i*2+1]-bounds[i*2]);
        row[6]=offsets[i]==offsets[i+1]?1:0;
    }
    return perfsage_project_loads(rows.data(),n,groups,output);
} catch (...) {return 4;}

// Evidence selectors: Java marker before upstream wait; explicit long/low
// priority before frequency-cap delta, frequency delta, ordinary scheduler wait.
PERFSAGE_KERNEL int perfsage_wait_branch(int64_t java_lock, int64_t nested,
    int64_t segments, int64_t* output) {
    if (!output) return 2;
    *output=java_lock?1:nested?2:segments?3:4;
    return 0;
}
PERFSAGE_KERNEL int perfsage_runnable_branch(int64_t low_duration, int64_t minimum,
    const double* facts, int64_t* output) {
    if (!facts || !output) return 2;
    *output=(facts[0] && facts[1]>facts[2] && low_duration>=minimum)?1:
            (facts[3] && facts[4]<0)?2:(facts[5] && facts[6]<0)?3:4;
    return 0;
}

// impact rows: measured impact ms (-1 unknown), lock-upper-bound ms (-1 absent).
// Primary is intentionally not filtered or rewritten. Unknown impact stays
// unknown and sorts after known values; ties preserve input order.
PERFSAGE_KERNEL int perfsage_prioritize_impacts(const double* rows, size_t n,
    int64_t preserve_primary, int64_t* output) {
    if ((!rows && n) || !output) return 2;
    try {
        std::vector<size_t> selected;
        const size_t first=(preserve_primary && n)?1:0;
        for (size_t i=first;i<n;++i) {
            const double impact=rows[i*2], bound=rows[i*2+1];
            if (impact>=0 ? impact>=1.0 : (bound<0 || bound>=1.0)) selected.push_back(i);
        }
        std::stable_sort(selected.begin(),selected.end(),[&](size_t a,size_t b){return rows[a*2]>rows[b*2];});
        output[0]=static_cast<int64_t>(selected.size()+first);
        size_t offset=1;
        if (first) output[offset++]=0;
        for (size_t i:selected) output[offset++]=static_cast<int64_t>(i);
    } catch (...) {return 4;}
    return 0;
}

// rows: group, identity, three integer counts. Dedup scope: 0 none, 1 global,
// 2 within group. First occurrence owns evidence; output also returns the
// retained source positions, allowing presentation to reuse original rows.
PERFSAGE_KERNEL int perfsage_project_counts(const int64_t* rows, size_t n,
    size_t groups, int64_t dedup_scope, int64_t* output) {
    if ((!rows && n) || !output || dedup_scope<0 || dedup_scope>2) return 2;
    try {
        std::unordered_set<int64_t> global_seen;
        std::vector<std::unordered_set<int64_t>> group_seen(dedup_scope==2?groups:0);
        std::fill(output,output+groups*3+n+1,int64_t(0));
        size_t retained=0;
        for (size_t i=0;i<n;++i) {
            const auto* row=rows+i*5;
            if (row[0]<0 || static_cast<size_t>(row[0])>=groups) return 2;
            if (dedup_scope==1 && !global_seen.insert(row[1]).second) continue;
            if (dedup_scope==2 && !group_seen[static_cast<size_t>(row[0])].insert(row[1]).second) continue;
            auto* dest=output+static_cast<size_t>(row[0])*3;
            for (size_t j=0;j<3;++j) {
                const auto value=row[j+2];
                if ((value>0 && dest[j]>std::numeric_limits<int64_t>::max()-value) ||
                    (value<0 && dest[j]<std::numeric_limits<int64_t>::min()-value)) return 2;
                dest[j]+=value;
            }
            output[groups*3+1+retained++]=static_cast<int64_t>(i);
        }
        output[groups*3]=static_cast<int64_t>(retained);
    } catch (...) {return 4;}
    return 0;
}

// IO rows: interval id, request source order, positive page weight, interval
// duration. Allocate each interval once; the final member owns integer residue.
PERFSAGE_KERNEL int perfsage_allocate_io_ordered(const int64_t* rows, size_t n,
                                        int64_t* output) try {
    if ((!rows && n) || (!output && n)) return 2;
    std::vector<size_t> order(n);
    for (size_t i=0;i<n;++i) {
        order[i]=i;
        if (rows[i*4+2]<=0 || rows[i*4+3]<0) return 2;
    }
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b){
        return rows[a*4]!=rows[b*4]?rows[a*4]<rows[b*4]:rows[a*4+1]<rows[b*4+1];
    });
    for (size_t i=0;i<n;++i) output[n+i]=static_cast<int64_t>(order[i]);
    size_t start=0;
    while (start<n) {
        size_t end=start; int64_t weight=0;
        while (end<n && rows[order[end]*4]==rows[order[start]*4]) {
            const auto value=rows[order[end]*4+2];
            if (weight>std::numeric_limits<int64_t>::max()-value) return 2;
            weight+=value; ++end;
        }
        int64_t remaining=rows[order[start]*4+3];
        for (size_t i=start;i<end;++i) {
            const auto index=order[i], page_weight=static_cast<size_t>(rows[index*4+2]);
            if (remaining && page_weight>static_cast<size_t>(std::numeric_limits<int64_t>::max()/remaining)) return 2;
            const auto share=i+1==end?remaining:(remaining*static_cast<int64_t>(page_weight))/weight;
            output[index]=share; remaining-=share; weight-=static_cast<int64_t>(page_weight);
        }
        start=end;
    }
    return 0;
} catch (...) {return 4;}

// State-transition statistics use original input order. Only contiguous equal
// states coalesce; overlaps and unknown gaps must not fabricate switches.
PERFSAGE_KERNEL int perfsage_scheduler_patterns(const int64_t* rows, size_t n,
    size_t states, int64_t start, int64_t end, int64_t* output) try {
    if ((!rows && n) || !output || states>256 || start<0 || end<0) return 2;
    std::fill(output,output+3+states*states,int64_t(0));
    bool previous=false; int64_t a0=0,b0=0,state0=0;
    auto finish=[&](){++output[1]; if (b0-a0<=1000000) ++output[2];};
    for (size_t i=0;i<n;++i) {
        const auto a=std::max(start,rows[i*3]), b=std::min(end,rows[i*3+1]), state=rows[i*3+2];
        if (state<0 || static_cast<size_t>(state)>=states) return 2;
        if (b<=a) continue;
        if (previous && state0==state && b0==a) {b0=b;continue;}
        if (previous) {
            finish();
            if (b0==a && state0!=state) {
                ++output[0]; ++output[3+static_cast<size_t>(state0)*states+static_cast<size_t>(state)];
            }
        }
        previous=true;a0=a;b0=b;state0=state;
    }
    if (previous) finish();
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_rank_integer_rows(const int64_t* rows, size_t n,
    size_t columns, int64_t* output) try {
    if ((!rows && n) || (!output && n) || !columns) return 2;
    std::vector<size_t> order(n);
    for (size_t i=0;i<n;++i) order[i]=i;
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b){
        for (size_t j=0;j<columns;++j) {
            if (rows[a*columns+j]!=rows[b*columns+j]) return rows[a*columns+j]<rows[b*columns+j];
        }
        return false;
    });
    for (size_t i=0;i<n;++i) output[i]=static_cast<int64_t>(order[i]);
    return 0;
} catch (...) {return 4;}

// Primary investigation scope: positive paired state deltas first, otherwise
// observed dominance. Input order is semantic when maximum values tie.
PERFSAGE_KERNEL int perfsage_choose_state(const int64_t* rows, size_t state_count,
    size_t delta_count, int64_t paired, int64_t forced, int64_t* output) {
    if (!rows || !state_count || !output) return 2;
    int64_t dominant=rows[0], duration=rows[1];
    for (size_t i=1;i<state_count;++i) if (rows[i*2+1]>duration) {
        dominant=rows[i*2]; duration=rows[i*2+1];
    }
    bool positive=false; int64_t delta_state=0, delta_duration=0;
    for (size_t i=state_count;i<state_count+delta_count;++i) if (rows[i*2+1]>delta_duration) {
        positive=true;delta_state=rows[i*2];delta_duration=rows[i*2+1];
    }
    const bool no_positive=paired && !positive, delta_basis=paired || positive;
    if (positive) {dominant=delta_state;duration=delta_duration;}
    else if (no_positive) duration=0;
    if (forced>=0) {
        dominant=forced; duration=0;
        const size_t begin=delta_basis?state_count:0, end=delta_basis?state_count+delta_count:state_count;
        for (size_t i=begin;i<end;++i) if (rows[i*2]==forced) {
            duration=delta_basis?std::max(int64_t(0),rows[i*2+1]):rows[i*2+1];break;
        }
    }
    output[0]=dominant;output[1]=duration;output[2]=delta_basis?1:0;output[3]=no_positive?1:0;
    return 0;
}

PERFSAGE_KERNEL int perfsage_pair_state_plan(const int64_t* increases, size_t n,
    int64_t threshold, int64_t* output) try {
    if ((!increases && n) || !output) return 2;
    std::vector<size_t> order(n);
    for (size_t i=0;i<n;++i) order[i]=i;
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b){return increases[a]>increases[b];});
    size_t selected=0;
    for (size_t i=0;i<n;++i) {
        output[i]=static_cast<int64_t>(order[i]);
        if (increases[order[i]]>=threshold) output[n+1+selected++]=static_cast<int64_t>(order[i]);
    }
    output[n]=static_cast<int64_t>(selected);
    return 0;
} catch (...) {return 4;}

// One scheduler-state budget cannot claim overlapping witnesses twice. Select
// the strongest concrete witness, then cap by state increment/remaining delta.
PERFSAGE_KERNEL int perfsage_pair_witness(const int64_t* amounts, size_t n,
    int64_t threshold, int64_t increase, int64_t remaining, int64_t* output) {
    if ((!amounts && n) || !output) return 2;
    output[0]=-1;output[1]=0;output[2]=0;
    for (size_t i=0;i<n;++i) if (amounts[i]>=threshold &&
        (output[0]<0 || amounts[i]>amounts[static_cast<size_t>(output[0])])) output[0]=static_cast<int64_t>(i);
    if (output[0]>=0) {
        output[1]=std::min({amounts[static_cast<size_t>(output[0])],increase,std::max(int64_t(0),remaining)});
        output[2]=output[1]>=threshold?1:0;
    }
    return 0;
}
