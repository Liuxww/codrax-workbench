#include "frame_attribution.h"
#include "frame_work_analysis.h"
#include "frame_execution_envelope.h"
#include "marker_semantics.h"
#include "observed_scheduler.h"
#include "unit_thread_work_observation.h"
#include "analysis_core.h"
#include "analysis_dependencies.h"
#include "priority_semantics.h"
#include "priority_rank.h"
#include "interval_sets.h"
#include "function_compute.h"
#include "unit_conclusion_impact.h"
#include "unit_grouping.h"
#include "unit_supplementary_explanations.h"
#include "frame_image_evidence.h"
#include "marker_objects.h"
#include "ffrt_markers.h"
#include "unit_operation_timeline.h"
#include "unit_oh_frame_diagnosis.h"
#include "function_load_identity.h"
#include "art_load.h"
#include "unit_frame_mechanism_tags.h"
#include "running_api_family.h"
#include "hitrace_name.h"
#include "oh_trace_semantics.h"
#include "oh_object_evidence.h"
#include <charconv>
#include <cctype>
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <limits>
#include <set>
#include <sstream>

namespace perfsage::unit {
namespace {
using facts::Array;
using facts::Object;
using Amounts=std::map<std::string,I>;
const Value& get(const Value& v,const char* key) {
    static const Value missing;
    return std::holds_alternative<Object>(v.data)?v.at(key):missing;
}
const Array& rows(const Value& v) {
    static const Array empty;
    return std::holds_alternative<Array>(v.data)?v.items():empty;
}
bool flag(const Value& v) {
    const auto* p=std::get_if<bool>(&v.data);
    return p&&*p;
}
Value amounts(const Amounts& values) {
    Object out;
    for(const auto& [key,t]:values)if(t)out[key]=t;
    return out;
}
struct InversionEvidence {
    std::map<std::pair<I,I>,I> durations;
    Array rows(I main_tid,I worker_tid) const {
        Array result;
        for(const auto& [pair,us]:durations)if(us>0)
            result.emplace_back(Object{{"main_tid",main_tid},{"blocker_tid",worker_tid},
                {"main_priority",pair.first<0?Value():Value(pair.first)},
                {"blocker_priority",pair.second},{"duration_us",us}});
        return result;
    }
};
// Relationship identity only. Never use function coverage, load or the
// eventual blocking mechanism to decide which workers belong together.
struct WorkerBusiness {
    std::string id,title;
    I local=0;
    bool grouped=false;
    enum Kind { Role, Numbered, Exact } kind=Role;
};
WorkerBusiness worker_business(const std::string& name) {
    // A dedicated business role takes precedence over a numbered worker pool.
    auto end=name.find_last_not_of("0123456789");
    if(end==std::string::npos)return {};
    if(end+1<name.size()&&(name[end]=='-'||name[end]=='_'||name[end]=='#'||name[end]==' '))--end;
    const std::string_view role(name.data(),end+1);
    if(role=="TTNet-Fg-W"||role=="TTNet-Bg-W"||role=="OkHttp"||role=="OkHttp Dispatcher"||
       role=="NetworkWorker"||role=="NetworkThread"||role=="network-worker"||
       role=="network-thread"||role=="HttpWorker"||role=="HttpClient"||
       name.rfind("OkHttp https://",0)==0||name.rfind("OkHttp http://",0)==0)return {"network","网络线程"};
    if(name.rfind("Dns_",0)==0) {
        const auto sep=name.find('_',4);
        if(sep!=std::string::npos&&sep>4&&sep+1<name.size()&&name.find_first_not_of("0123456789",4)==sep&&
           name.find_first_not_of("0123456789",sep+1)==std::string::npos)return {"dns/"+name,"DNS解析线程"};
    }
    if(role=="image-loader"||role=="ImageLoader"||role=="ImageLoadThread"||role=="ImageLoaderThread"||
       role=="glide-source-thread"||role=="glide-source-unlimited-thread")return {"image","图片处理线程"};
    if(role=="ImageDecoder"||role=="ImageDecodeWorker"||role=="ImageDecodeThread"||role=="image-decoder")
        return {"image_decode","图片解码线程"};
    if(role=="ImageDownLoader"||role=="ImageDownloader"||role=="ImageDownloadThread")return {"image_download","图片下载线程"};
    if(role=="ShaderCompiler"||role=="ShaderCompile"||role=="ShaderCompileWorker"||role=="ShaderCompileThread"||
       role=="shader-compiler"||role=="OS_BiShengGPU"||role=="bisheng_backend_compilation"||
       role=="bisheng_cakend_compilation")return {"shader","图形编译线程"};
    if(role=="hwuiTask")return {"hwui","渲染工作线程"};
    if(role=="RSSubThread")return {"rs_sub","渲染子线程"};
    if(role=="RSUnmarshalThread"||role=="RSUnmarshalThreadParallel")return {"rs_unmarshal","渲染事务线程"};
    if(role=="CompositorTileWorker")return {"raster","网页栅格化线程"};
    if(role=="LottieWorker"||role=="LottieWorkThread")return {"lottie","Lottie动画线程"};
    if(role=="HeapTaskDaemon"||role=="GCWorker"||role=="GCThread"||role=="GC Worker")return {"gc","GC线程"};
    if(role=="Jit thread pool"||role=="JitThreadPool")return {"jit","JIT编译线程"};
    if(role=="Compiler driver thread pool")return {"dex","Dex编译线程"};
    if(role=="package-parsing-thread")return {"package_parse","包解析线程"};
    if(role=="SharedPreferences"||role=="SharedPreferenc")return {"preferences","偏好存储线程"};
    if(role=="glide-disk-cache-thread")return {"image_cache","图片缓存线程"};
    const auto family=grouping::blocker_thread(name);
    if(family.empty()||family=="binder"||family=="HwBinder"||family=="OS_IPC"||family=="OS_FFRT")
        return {};
    return {family,{},0,false,family==name?WorkerBusiness::Exact:WorkerBusiness::Numbered};
}
using ReadyThreads=std::map<std::string,Array>;
struct Worker {
    ReadyThreads ready_threads;
    WorkerBusiness business;
    struct WakePath {I start,end;std::vector<const Value*> edges;};
    std::vector<WakePath> wake_paths;
    InversionEvidence inversion;
    I depth=0;
    std::vector<Span> running,exclusive,responsibility,delegated;
    Amounts states,contexts;
    // Observed enclosing calls only. They never enter the wait/worker key.
    std::map<std::string,std::set<I>> wait_objects;
    std::set<I> episodes;
    Amounts parts;
};
struct IO {
    I longest=0,count=0,small=0,small_count=0,long_us=0,unknown=0;
    std::set<std::pair<I,I>> seen;
    void add(I tid,const facts::State& state,I us) {
        const bool first=seen.emplace(tid,state.line()).second;
        if(first)++count;
        if(state.end_line()<=0){unknown+=us;return;}
        const I duration_us=state.end()/1000-state.start()/1000;
        longest=std::max(longest,duration_us);
        if(duration_us>=1000)long_us+=us;
        else {small+=us;if(first)++small_count;}
    }
    bool frequent(I frame_us)const {return small_count>=3&&small*20>=frame_us;}
    void finish(Amounts& parts,I frame_us,bool classify)const {
        if(!classify){parts["io_wait"]+=long_us+small+unknown;return;}
        parts["long_io"]+=long_us;
        parts[frequent(frame_us)?"frequent_small_io":"other_short_io"]+=small;
        parts["unknown_length_io"]+=unknown;
    }
};
using Instance=std::pair<I,I>;
using Branch=std::tuple<std::string,Instance,I>;
I incarnation(const facts::Store& store,I tid,I stamp) {
    const auto& lives=get(store.metadata,"thread_lifecycles");
    for(const auto& row:rows(get(lives,std::to_string(tid).c_str())))
        if(row.at("start_ns").integer()<=stamp&&(row.at("end_ns").null()||row.at("end_ns").integer()>stamp))
            return row.at("incarnation").integer();
    return 0;
}
Value thread_identity(const facts::Store& store,I tid,I stamp) {
    Object row{{"thread_id",tid},{"incarnation",incarnation(store,tid,stamp)}};
    if(const auto* name=store.thread_name(tid))row["thread_name"]=*name;
    if(const auto* pid=store.process_id(tid)) {
        row["process_id"]=*pid;
        if(const auto* name=store.thread_name(*pid))row["process_name"]=*name;
    }
    return row;
}
using LockKey=std::tuple<I,std::string,std::string>;
struct LockAccount {
    I duration=0;
    Array intervals;
    struct Contribution {
        ReadyThreads ready_threads;
        InversionEvidence inversion;
        Amounts parts;
        std::vector<Span> running;
        I io=0;
    };
    std::map<Instance,Contribution> workers;
};
struct Ledger {
    const facts::Store& store;
    I direction;
    const ControlView& control;
    std::map<std::string,Amounts> groups;
    std::map<Branch,Worker> workers;
    std::map<LockKey,LockAccount> locks;
    std::map<Branch,IO> io;
    std::map<std::tuple<std::string,I,I>,std::pair<I,I>> switches;
    I truncated=0,crossing=0,skipped=0;
    Array scheduler,waits;
    ReadyThreads supply_threads;
    Array trace_ranges;
    std::map<I,const Value*> observations;
    I main_tid;
    Ledger(const facts::Store& source,I dir,const ControlView& ctl,I main)
        :store(source),direction(dir),control(ctl),main_tid(main){}
    void poll()const {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame attribution cancelled");
    }
    const ConstraintFactsSource* constraints=nullptr;
    bool use_masks=false;
    std::map<I,const Value*> scenarios;
    std::map<std::string,std::map<std::string,std::vector<Span>>> wait_context;
    // Sweep half-open boundaries once. Occupancy on several CPUs is evidence
    // for a single wait, never additive thread time.
    void charge_ready(Amounts& parts,Value& record,I tid,const facts::State& state,I start,I end,
                      I direct,const std::string& reason,ReadyThreads& evidence,I priority) const {
        const I first=start/1000,last=end/1000;
        if(reason=="unknown_priority") {
            parts[reason]+=last-first;
            return;
        }
        const bool low=reason=="priority_insufficient"||reason=="priority_inversion";
        struct Event {I busy=0,idle=0,outside=0,quota=0;};
        std::map<I,Event> events;
        events[first];events[last];events[first+direct];
        const auto add=[&](I l,I r,I Event::*field) {
            l=std::max(l/1000,first);r=std::min(r/1000,last);
            if(l<r){++(events[l].*field);--(events[r].*field);}
        };
        if(auto scene=scenarios.find(tid);!low&&scene!=scenarios.end())
            for(const auto& item:rows(get(*scene->second,"records"))) {
                const auto& link=get(item,"relationship");
                if(get(item,"family").text()!="resource_limit"||get(item,"kind").text()!="cpu_quota"||
                   get(item,"evidence_kind").text()!="cgroup_cpu_throttled"||get(link,"kind").text()!="resource_limit"||
                   get(link,"waiting_thread_id").integer()!=tid||get(item,"id").null()||
                   get(item,"id").json()!=get(link,"identity").json()||rows(get(item,"evidence_refs")).empty())continue;
                for(const auto& span:rows(get(link,"intervals")))
                    add(std::max(get(item,"start_ns").integer(),get(span,"start_ns").integer()),
                        std::min(get(item,"end_ns").integer(),get(span,"end_ns").integer()),&Event::quota);
            }
        std::set<I> allowed;
        std::vector<ConstraintFactsSource::Running> runs_in_scope;
        if(constraints) {
            const auto mask=use_masks?constraints->bracketed_cpu_mask(tid,state.start(),state.end()):Value{};
            for(const auto& cpu:rows(get(mask,"allowed_cpus")))allowed.insert(cpu.integer());
            for(const char* key:{"switch_cpu","resume_cpu"})
                if(!get(record,key).null()&&!allowed.count(record.at(key).integer()))allowed.clear();
            if(!allowed.empty())record["allowed_cpus"]=mask.at("allowed_cpus");
            // Without a mask only the last observed CPU is evidence. Never
            // include this fallback in the all-busy or affinity decision.
            auto observed=allowed;
            const auto last_cpu=get(record,"last_cpu").integer(-1);
            if(observed.empty()&&last_cpu>=0)observed.insert(last_cpu);
            if(!observed.empty()) {
                std::map<I,I> peers;
                for(I cpu:observed) {
                    const auto& runs=constraints->running_on(cpu);
                    auto it=std::upper_bound(runs.begin(),runs.end(),start,[](I t,const auto& r){return t<r.state->start();});
                    if(it!=runs.begin())--it;
                    for(;it!=runs.end()&&it->state->start()<end;++it) {
                        if(it->tid<=0||it->tid==tid)continue;
                        const I a=std::max(start,it->state->start()),b=std::min(end,it->state->end());
                        if(b/1000<=a/1000)continue;
                        runs_in_scope.push_back(*it);
                        if(low||allowed.empty())continue;
                        add(a,b,&Event::busy);
                        peers[it->tid]+=b/1000-a/1000;
                    }
                }
                Array occupants;
                for(auto [id,t]:peers) {
                    auto peer=thread_identity(store,id,start);
                    peer["overlap_us"]=t;occupants.push_back(std::move(peer));
                }
                std::stable_sort(occupants.begin(),occupants.end(),[](const auto& a,const auto& b){
                    return a.at("overlap_us").integer()>b.at("overlap_us").integer();
                });
                if(occupants.size()>3)occupants.resize(3);
                if(!occupants.empty())record["cpu_occupants"]=std::move(occupants);
                if(!low&&!allowed.empty())for(I cpu:constraints->scheduler_idle_cpus()) {
                    const auto& idle=constraints->scheduler_idle_on(cpu);
                    auto it=std::upper_bound(idle.begin(),idle.end(),start,[](I t,const auto& r){return t<r.at("start_ns").integer();});
                    if(it!=idle.begin())--it;
                    for(;it!=idle.end()&&it->at("start_ns").integer()<end;++it)
                        add(it->at("start_ns").integer(),it->at("end_ns").integer(),
                            allowed.count(cpu)?&Event::idle:&Event::outside);
                }
            }
        }
        // Bind witnesses to the exact charged part before compacting scheduler
        // rows. A change of priority may divide one switch across several parts.
        const auto collect=[&](const std::string& key,I a,I b) {
            Value episode=Object{{"thread_id",tid},{"priority",priority},{"source_line",state.line()},
                {"start_us",a},{"end_us",b},{"scope",!allowed.empty()?"allowed":
                    get(record,"last_cpu").null()?"unknown":"last_cpu"}};
            if(direct&&a<first+direct) {
                auto peer=record.at("successor");
                peer["priority"]=record.at("successor_priority");
                peer["cpu"]=record.at("successor_cpu");
                peer["start_us"]=a;peer["end_us"]=std::min(b,first+direct);
                peer["source_line"]=state.line();
                episode["direct"]=std::move(peer);
            }
            Array competitors;
            for(const auto& run:runs_in_scope) {
                const auto& s=*run.state;
                const I l=std::max({a,s.start()/1000,first+direct}),r=std::min(b,s.end()/1000);
                if(l>=r)continue;
                auto peer=thread_identity(store,run.tid,s.start());
                peer["cpu"]=s.cpu();peer["source_line"]=s.line();
                peer["start_us"]=l;peer["end_us"]=r;
                const auto& points=store.point_rows("priorities",run.tid);
                auto p=std::lower_bound(points.begin(),points.end(),s.start(),[](const auto& x,I t){return x.stamp<t;});
                for(;p!=points.end()&&p->stamp==s.start();++p)
                    if(!p->kind&&p->line()==s.line())peer["priority"]=p->a();
                competitors.push_back(std::move(peer));
            }
            if(!competitors.empty())episode["competitors"]=std::move(competitors);
            evidence[key].push_back(std::move(episode));
        };
        if(low) {
            parts[reason]+=last-first;
            collect(reason,first,last);
            return;
        }
        Event active;
        Amounts measured;
        Array segments;
        for(auto it=events.begin();std::next(it)!=events.end();++it) {
            const auto& change=it->second;
            active.busy+=change.busy;active.idle+=change.idle;active.outside+=change.outside;active.quota+=change.quota;
            const bool all_busy=!allowed.empty()&&active.busy==I(allowed.size());
            const char* key=active.quota?"cpu_quota":all_busy&&active.outside&&!active.idle?"affinity_wait":
                it->first<first+direct?"cpu_competition":active.idle&&!all_busy?"idle_wait":
                all_busy&&!active.idle?"cpu_competition":"ready_unknown";
            measured[key]+=std::next(it)->first-it->first;
            if(!segments.empty()&&segments.back().items()[0].text()==key)segments.back().items()[2]=std::next(it)->first;
            else segments.emplace_back(Array{key,it->first,std::next(it)->first});
        }
        for(auto& [key,t]:measured)parts[key]+=t;
        for(const auto& segment:segments)if(segment.items()[0].text()=="cpu_competition")
            collect("cpu_competition",segment.items()[1].integer(),segment.items()[2].integer());
        record["parts_us"]=amounts(measured);
        if(measured.size()>1)record["parts_intervals_us"]=std::move(segments);
    }
    void ready(const std::string& entry,Amounts& parts,I tid,const facts::State& state,I a,I b,
               ReadyThreads& evidence,InversionEvidence* inversion=nullptr);
};
void Ledger::ready(const std::string& entry,Amounts& parts,I tid,const facts::State& state,I a,I b,
                   ReadyThreads& evidence,InversionEvidence* inversion) {
    const auto& priorities=store.point_rows("priorities",tid);
    const auto& wakes=store.wake_rows(tid);
    auto wake=std::lower_bound(wakes.begin(),wakes.end(),state.start(),[](const auto& w,I t){return w.stamp<t;});
    const bool woke=wake!=wakes.end()&&wake->stamp==state.start()&&wake->line()==state.line();
    const auto& wp=store.point_rows("wake_priority",tid);
    auto w=std::lower_bound(wp.begin(),wp.end(),state.start(),[](const auto& p,I t){return p.stamp<t;});
    I priority=-1,next=0;
    if(woke&&w!=wp.end()&&w->stamp==state.start()&&w->line()==state.line())priority=w->a();
    auto it=std::lower_bound(priorities.begin(),priorities.end(),state.start(),
        [](const auto& p,I t){return p.stamp<t;});
    auto charge_part=[&](I end,I waiting) {
        const I us=end/1000-a/1000;
        if(us<=0)return;
        const I rank=analysis::priority_rank(direction,priority);
        const I waiting_rank=analysis::priority_rank(direction,waiting);
        const bool known=rank>=0&&(!inversion||waiting_rank>=0);
        const bool low=known&&(inversion?rank>waiting_rank:rank>=100);
        const std::string reason=!known?"unknown_priority":low?(inversion?"priority_inversion":"priority_insufficient"):
            next>0?"preempted":woke?"wake_queue":"other_ready";
        // The switch reason stays on the evidence; only disjoint cause intervals are charged.
        const auto& states=store.state_rows(tid);
        const auto* current=&state;
        const auto* prior=current!=states.data()?current-1:nullptr;
        const auto* resume=current+1!=states.data()+states.size()?current+1:nullptr;
        const auto priority_on=[&](I id,I stamp,I line) {
            const auto& points=store.point_rows("priorities",id);
            auto pos=std::lower_bound(points.begin(),points.end(),stamp,[](const auto& p,I t){return p.stamp<t;});
            for(;pos!=points.end()&&pos->stamp==stamp;++pos)if(pos->line()==line&&!pos->kind)return Value(pos->a());
            return Value();
        };
        Value record=thread_identity(store,tid,a);
        record["entry"]=entry;record["reason"]=reason;record["source_line"]=state.line();
        record["ready_start_us"]=state.start()/1000;record["start_us"]=a/1000;record["end_us"]=end/1000;
        record["priority"]=priority>=0?Value(priority):Value();
        if(inversion&&low)inversion->durations[{waiting,priority}]+=us;
        if(prior&&prior->kind==1&&prior->end()==state.start())record["switch_cpu"]=prior->cpu();
        // A wakeup runs on the waker's CPU. Only use the waiting thread's
        // own contiguous Running -> blocked -> ready history for its last CPU.
        const auto* last_run=prior;
        if(woke&&prior&&prior!=states.data()&&(prior->kind==3||prior->kind==4)&&
           prior->end()==state.start()&&(prior-1)->end()==prior->start())last_run=prior-1;
        if(last_run&&last_run->kind==1&&prior->end()==state.start()&&last_run->cpu()>=0)
            record["last_cpu"]=last_run->cpu();
        if(resume&&resume->kind==1&&resume->start()==state.end()) {
            record["resume_cpu"]=resume->cpu();record["resume_us"]=resume->start()/1000;
            record["resume_priority"]=priority_on(tid,state.end(),resume->line());
            if(end==state.end()&&!record.at("resume_priority").null()&&priority>=0&&
               record.at("resume_priority").integer()!=priority)record["change_time_unknown"]=true;
        }
        if(woke)record["waker_tid"]=wake->waker();
        if(next>0) {
            const auto& running=store.state_rows(next);
            auto s=std::lower_bound(running.begin(),running.end(),state.start(),[](const auto& r,I t){return r.start()<t;});
            const I direct=s!=running.end()&&s->kind==1&&s->line()==state.line()?
                std::max<I>(0,std::min(end,s->end())/1000-a/1000):0;
            if(reason=="preempted") {
                auto& amount=switches[{entry,tid,next}];
                amount.first+=us;
                amount.second+=direct;
            }
            if(direct)record["successor_cpu"]=s->cpu();
            record["successor"]=thread_identity(store,next,state.start());
            record["successor_priority"]=priority_on(next,state.start(),state.line());
            record["direct_overlap_us"]=direct;record["subsequent_wait_us"]=us-direct;
        }
        charge_ready(parts,record,tid,state,a,end,get(record,"direct_overlap_us").integer(),reason,evidence,priority);
        if(known&&!low&&observations.count(tid)) {
            const auto& episodes=rows(get(*observations.at(tid),"episodes"));
            auto e=std::lower_bound(episodes.begin(),episodes.end(),a,[](const auto& x,I t){return x.at("end_ns").integer()<=t;});
            std::map<I,I> occupancy;
            for(;e!=episodes.end()&&e->at("start_ns").integer()<end;++e)
                for(const auto& row:rows(e->at("same_cpu_running"))) {
                    const I overlap=std::min(end,row.at("end_ns").integer())-std::max(a,row.at("start_ns").integer());
                    if(overlap>=1000)occupancy[row.at("thread_id").integer()]+=overlap/1000;
                }
            Array peers;
            for(auto [id,t]:occupancy) {
                auto peer=thread_identity(store,id,a);
                peer["overlap_us"]=t;peers.push_back(std::move(peer));
            }
            std::stable_sort(peers.begin(),peers.end(),[](const auto& l,const auto& r){
                return l.at("overlap_us").integer()>r.at("overlap_us").integer();
            });
            if(!peers.empty())record["observed_peers"]=std::move(peers);
        }
        scheduler.push_back(std::move(record));
    };
    auto charge=[&](I end) {
        if(!inversion){charge_part(end,-1);return;}
        // A PI change while the waiter sleeps can start or end an
        // inversion. Charge only the overlap with a lower-ranked blocker.
        const auto& points=store.point_rows("priorities",main_tid);
        auto pos=std::upper_bound(points.begin(),points.end(),a,[](I t,const auto& p){return t<p.stamp;});
        I waiting=-1;
        if(pos!=points.begin()&&incarnation(store,main_tid,(pos-1)->stamp)==incarnation(store,main_tid,a))
            waiting=(pos-1)->a();
        for(;pos!=points.end()&&pos->stamp<end;++pos) {
            if(pos->a()==waiting)continue;
            charge_part(pos->stamp,waiting);
            a=pos->stamp;
            waiting=pos->a();
        }
        charge_part(end,waiting);
    };
    for(;it!=priorities.end()&&it->stamp<b;++it) {
        if(it->kind==0&&it->line()!=state.line())continue;
        if(it->stamp>a){charge(it->stamp);a=it->stamp;}
        priority=it->a();
        if(it->kind==0)next=it->b();
    }
    charge(b);
    if(b==state.end()&&priority>=0&&direction&&it!=priorities.end()&&it->stamp==b&&
       ((direction==1?priority>=100:priority<41)!=(direction==1?it->a()>=100:it->a()<41)))
        crossing+=b/1000-a/1000;
}

// A participant borrows the exact measurements already admitted by the query planner.
struct Participant {
    I tid;
    const ScopeEvidence& evidence;
    const Value& finding;
    struct Lock {
        I start,end,owner;
        std::string marker,kind,key;
    };
    std::vector<Lock> markers;
    struct LockSpan { I start,end; std::size_t marker; };
    std::vector<LockSpan> locks;
    std::vector<const Value*> segments;
    struct Context {I start,end;std::string name;};
    std::vector<Context> contexts,wait_objects;
    std::vector<Span> running;
    std::map<I,FrameWorkTag> tags;
    std::set<I> frame_entries;
    std::vector<Context> wait_tags;
    std::set<I> wait_phases;
    Array linked;
    void record_context(Ledger& book,const std::string& entry,I a,I b)const {
        for(const auto& tag:wait_tags)if(tag.start<b&&a<tag.end)
            book.wait_context[entry][tag.name].emplace_back(std::max(a,tag.start),std::min(b,tag.end));
    }
    std::map<I,FrameWorkTag> invocation;
    std::map<std::string,std::string> titles,proof;
    // Reuse lifecycle receipts only for an admitted worker and its own interval.
    Array lifecycle(I worker,const std::vector<Span>& exclusive,bool lock)const {
        Array result;
        if(exclusive.empty())return result;
        for(const auto& rec:rows(get(get(evidence.metadata,"scenario_evidence"),"records"))) {
            const auto& rel=get(rec,"relationship");
            if(get(rec,"family").text()!=(lock?"lock":"task")||get(rec,"worker_tid").integer()!=worker||
               get(rel,"kind").text()!=(lock?"lock_owner_wakeup":"await_result")||
               get(rel,"waiting_thread_id").integer()!=tid||get(rec,"id").null()||
               get(rel,"identity").json()!=get(rec,"id").json()||rows(get(rec,"evidence_refs")).empty())continue;
            std::vector<Span> covered;
            for(const auto& link:rows(get(rel,"intervals")))for(auto [l,r]:exclusive){
                const auto a=std::max({l,get(link,"start_ns").integer(),get(rec,"start_ns").integer()});
                const auto b=std::min({r,get(link,"end_ns").integer(),get(rec,"end_ns").integer()});
                if(b>a)covered.emplace_back(a,b);
            }
            I us=0;
            for(auto [l,r]:interval_union(std::move(covered)))us+=r/1000-l/1000;
            if(us)result.emplace_back(Object{{"family",rec.at("family")},{"id",rec.at("id")},
                {"worker_tid",worker},{"overlap_us",us},{"evidence_refs",rec.at("evidence_refs")}});
        }
        return result;
    }
    // An identical marker may have different parents in a single frame.
    void resolve(bool harmony,bool render,bool rs,const Value& meta,const facts::Store& store) {
        using H=FrameHint;
        const auto& ev=evidence;
        std::map<H,std::vector<I>> hits;
        std::map<I,H> hints;
        const auto call=[&](I i){return ev.calls.data+9*i;};
        const auto name=[&](I i){return perfsage::hitrace_name(ev.names.data[call(i)[6]]);};
        for(I i=0;i<I(ev.calls.size/9);++i) {
            const auto* c=call(i);
            if(!c[7]||!c[8])continue;
            auto [it,first]=hints.try_emplace(c[6]);
            if(first)it->second=frame_hint(name(i),harmony,rs);
            if(it->second!=H::none)hits[it->second].push_back(i);
        }
        const auto inside=[&](I child,I parent){
            return call(parent)[0]<=call(child)[0]&&call(child)[1]<=call(parent)[1];
        };
        const auto wait_for=[&](I i,const std::string& id,const std::string& title){
            wait_tags.push_back({call(i)[0],call(i)[1],id});
            titles[id]=title;
        };
        for(const auto* id:{"image_decode","image_encode"}) {
            std::vector<Span> calls;
            for(I i=0;i<I(ev.calls.size/9);++i){
                const auto* c=call(i);
                if(c[7]&&c[8]&&tags.at(c[6]).id==id)calls.emplace_back(c[0],c[1]);
            }
            if(calls.empty())continue;
            const auto spans=interval_union(std::move(calls));
            std::set<std::string> images;
            for(I i=0;i<I(ev.calls.size/9);++i) {
                const auto* c=call(i);
                if(!c[7]||!c[8]||name(i).find('.')==std::string_view::npos)continue;
                const auto it=std::lower_bound(spans.begin(),spans.end(),c[0],
                    [](const Span& span,I t){return span.second<=t;});
                if(it==spans.end()||it->first>=c[1])continue;
                if(auto image=frame_image_name(name(i));!image.empty())images.insert(std::move(image));
            }
            if(!images.empty()){
                auto& note=proof[id];
                note="已识别图片 "+std::to_string(images.size())+" 个：";
                int count=0;
                for(const auto& image:images){if(count==5)break;if(count++)note+="、";note+=image;}
            }
        }
        const auto& scene=get(ev.metadata,"scenario_evidence");
        if(!rows(get(scene,"records")).empty()){
            const Value local=Object{{"start_ns",ev.scope.start_ns},{"end_ns",ev.scope.end_ns},
                {"thread_id",tid},{"scope",meta},{"result",Object{{"scenario_evidence",scene}}}};
            const auto stages=linked_frame_stages(local);
            for(const auto& stage:rows(stages)) {
                if(flag(get(stage,"context_only")))continue;
                const auto id=stage.at("root_cause_id").text();
                const auto& detail=stage.at("investigation_detail");
                for(const auto& interval:rows(get(detail,"intervals")))
                    wait_tags.push_back({interval.at("start_ns").integer(),interval.at("end_ns").integer(),id});
                titles[id]=stage.at("root_cause").text();
                linked.push_back(Object{{"id",id},{"thread_id",tid},{"detail",detail}});
            }
        }
        if(!harmony) {
            for(I i:hits[H::readback])wait_for(i,"graphics_readback_wait","图形读回同步等待");
            for(I i:hits[H::fence])for(I parent:hits[H::copy_surface])if(inside(i,parent)) {
                wait_for(i,"graphics_readback_fence_wait","图形读回等待源 Buffer");break;
            }
            if(render)return;
            const auto& traversal=hits[H::traversal];
            if(!hits[H::trigger].empty()||traversal.size()>1)
                for(I i:traversal)invocation[i]={"android_repeated_traversal",traversal.size()>1?
                    "布局请求触发重复遍历":"布局请求引发长时间遍历"};
            std::map<I,std::vector<I>> callbacks;
            for(I i:hits[H::callback]) {
                I owner=-1;
                for(I parent:hits[H::app])if(inside(i,parent)){
                    if(owner>=0){owner=-1;break;}
                    owner=parent;
                }
                if(owner>=0)callbacks[owner].push_back(i);
            }
            for(auto& [owner,items]:callbacks) {
                std::sort(items.begin(),items.end(),[&](I a,I b){
                    return call(a)[0]!=call(b)[0]?call(a)[0]<call(b)[0]:call(a)[1]>call(b)[1];});
                std::vector<I> passes;
                for(I i:items)if(passes.empty()||call(i)[0]>=call(passes.back())[1])passes.push_back(i);
                if(passes.size()>1)for(I i:passes)invocation[i]={"android_repeated_traversal","重复遍历占用关键帧"};
            }
            if(!invocation.empty())proof["android_repeated_traversal"]="布局触发 "+std::to_string(hits[H::trigger].size())+
                " 次，遍历类点位 "+std::to_string(traversal.size())+" 次";
        } else if(rs) {
            if(!hits[H::rs_main].empty())for(I i:hits[H::buffer])
                wait_for(i,"harmony_buffer_wait","Buffer/Fence 等待阻塞合成");
            for(I i:hits[H::sync])for(I parent:hits[H::render_frame])if(inside(i,parent)){
                invocation[i]={"oh_rs_sync_execution","RS参数同步"};
                wait_for(i,"oh_rs_sync_execution_wait","RS参数同步阻塞等待");break;
            }
            for(I i:hits[H::transaction]) {
                I parent=-1;
                for(I j:hits[H::rs_main])if(inside(i,j)&&tags.at(call(j)[6]).id=="oh_rs_command_execution"&&
                    (parent<0||inside(j,parent)))parent=j;
                if(parent>=0&&selected_rs_transaction(name(parent),name(i),get(meta,"application_association"),store))
                    invocation[i]={"oh_rs_transaction_handling","RS事务处理"};
                else invocation[i]={}; // Never inherit the command through an unverified identity.
            }
        } else {
            if(!hits[H::flush].empty())for(I i:hits[H::layout])for(I mark:hits[H::dirty])
                if(call(mark)[0]<=call(i)[0]) {
                    invocation[i]={"harmony_dirty_layout","脏节点刷新后的布局"};
                    proof["harmony_dirty_layout"]="FlushDirtyNodeUpdate，更新或标脏 "+std::to_string(hits[H::dirty].size())+
                        " 次，"+std::string(name(mark));break;
                }
            if(!hits[H::animation_count].empty())for(I i:hits[H::animation]){
                invocation[i]={"harmony_animation","UI动画计算"};
                proof["harmony_animation"]=std::string(name(hits[H::animation_count].front()));
            }
        }
    }
    Participant(I id,const ScopeEvidence& ev,const Value& f,bool harmony,bool render,bool rs):tid(id),evidence(ev),finding(f) {
        for(std::size_t j=0;j+8<ev.calls.size;j+=9) {
            const auto* call=ev.calls.data+j;
            if(!call[7]||!call[8])continue;
            const auto& name=ev.names.data[call[6]];
            auto [tag,fresh]=tags.try_emplace(call[6]);
            if(fresh) {
                if(frame_execution_envelope(name)) {
                    frame_entries.insert(call[6]);
                    continue;
                }
                tag->second=frame_work_tag(name,harmony,render);
                if(harmony&&tag->second.id.empty()) {
                    const auto phase=oh_execution_phase(name,rs);
                    if(phase.id&&std::string_view(phase.id)!="oh_rs_sync_execution") {
                        tag->second={phase.id,phase.title};
                        if(phase.has_wait)wait_phases.insert(call[6]);
                    }
                }
            }
            if(tag->second.wait)wait_tags.push_back({call[0],call[1],tag->second.id});
            else if(wait_phases.count(call[6]))wait_tags.push_back({call[0],call[1],tag->second.id+"_wait"});
            const auto point=hitrace_name(name);
            if(!transaction_object(point).empty()||point.substr(0,7)=="C##SYNC"||
               point.substr(0,12)=="Waiting for "||point.substr(0,12)=="queueBuffer "||
               point.substr(0,14)=="dequeueBuffer "||point.substr(0,13)=="RequestBuffer"||
               point.substr(0,11)=="WaitForGcTo"||point.substr(0,4)=="FFBK")
                wait_objects.push_back({call[0],call[1],name});
            if(name.find("Binder")!=name.npos||name.find("binder transaction")!=name.npos||
               name.find("IPCThreadState")!=name.npos||name.find("Fence")!=name.npos||
               name.find("WaitGCFinished")!=name.npos||name.find("nanosleep")!=name.npos||
               name.find("Thread.sleep")!=name.npos||name.find("WaitForGc")!=name.npos)
                contexts.push_back({call[0],call[1],name});
            if(name.find("contention")==std::string::npos&&name.find("Contention")==std::string::npos)continue;
            const char* ptr=name.data();auto size=name.size();I decoded[14]{};
            if(!perfsage_lock_markers(&ptr,&size,1,decoded)&&decoded[0]) {
                const auto field=[&](int i){return name.substr(decoded[i],decoded[i+1]);};
                const auto kind=decoded[0]==1?"art_runtime_lock":"java_monitor";
                markers.push_back({call[0],call[1],decoded[1],name,kind,
                    lock_key(kind,field(2),field(10),field(12))});
            }
        }
        const auto& observed=get(f,"evidence");
        for(const auto& gc:rows(get(observed,"gc")))if(get(gc,"kind").text()=="gc_completion_wait")
            contexts.push_back({get(gc,"start_ns").integer(),get(gc,"end_ns").integer(),"gc_completion_wait"});
        for(const auto& net:rows(get(observed,"network")))
            for(const auto& marker:rows(get(net,"markers")))
                contexts.push_back({get(marker,"start_ns").integer(),get(marker,"end_ns").integer(),get(net,"mechanism").text()});
        // Charge nested lock markers once, restoring the outer marker on exit.
        std::stable_sort(markers.begin(),markers.end(),[](const Lock& a,const Lock& b){
            return a.start!=b.start?a.start<b.start:a.end>b.end;
        });
        std::vector<std::tuple<I,bool,std::size_t>> cuts;
        for(std::size_t i=0;i<markers.size();++i){
            cuts.emplace_back(markers[i].start,true,i);
            cuts.emplace_back(markers[i].end,false,i);
        }
        std::sort(cuts.begin(),cuts.end());
        std::set<std::size_t> active;
        I previous=0;
        for(auto [stamp,begin,index]:cuts){
            if(stamp>previous&&!active.empty())locks.push_back({previous,stamp,*active.rbegin()});
            if(begin)active.insert(index);else active.erase(index);
            previous=stamp;
        }
        for(const char* field:{"sleep_investigation","d_wakeup_investigation"})
            for(const auto& segment:rows(get(get(f,field),"segments")))segments.push_back(&segment);
        std::sort(segments.begin(),segments.end(),[](auto a,auto b){return a->at("start_ns").integer()<b->at("start_ns").integer();});
    }
};

template<class Visitor>
void visit_states(const facts::Store& store,I tid,I start,I end,Visitor visit) {
    const auto& states=store.state_rows(tid);
    auto row=std::lower_bound(states.begin(),states.end(),start,[](const auto& s,I a){return s.end()<=a;});
    I cursor=start;
    for(;row!=states.end()&&row->start()<end;++row) {
        const I a=std::max(cursor,row->start()),b=std::min(end,row->end());
        if(b<=a)continue;
        if(cursor<a)visit(nullptr,cursor,a);
        visit(&*row,a,b);cursor=b;
    }
    if(cursor<end)visit(nullptr,cursor,end);
}

struct Contribution {
    I a,b,tid;
    const Value* edge;
};
void wait(Ledger& book,const Participant& p,I a,I b,const Participant::Lock* locked,
          bool uninterruptible) {
    const std::string entry=locked?"lock":uninterruptible?"d":"sleep";
    p.record_context(book,entry,a,b);
    // Classify only the residual of a wait. Measured dependencies own their
    // intervals even if the whole call is a named fence, IPC or runtime wait.
    auto residual=[&](I l,I r,const char* why){
        auto& parts=book.groups[entry];
        if(locked||p.wait_tags.empty()){
            parts[why]+=r/1000-l/1000;
            if(!locked)book.trace_ranges.emplace_back(Array{entry,why,p.tid,l/1000,r/1000});
            return;
        }
        std::vector<I> cuts{l,r};
        for(const auto& tag:p.wait_tags)if(tag.start<r&&l<tag.end) {
            cuts.push_back(std::max(l,tag.start));cuts.push_back(std::min(r,tag.end));
        }
        std::sort(cuts.begin(),cuts.end());
        for(std::size_t i=1;i<cuts.size();++i) {
            const I us=cuts[i]/1000-cuts[i-1]/1000;if(!us)continue;
            const Participant::Context* best=nullptr;
            for(const auto& tag:p.wait_tags)
                if(tag.start<=cuts[i-1]&&tag.end>=cuts[i]&&(!best||tag.end-tag.start<best->end-best->start))best=&tag;
            const auto part=best?"wait_"+best->name:std::string(why);
            parts[part]+=us;
            book.trace_ranges.emplace_back(Array{entry,part,p.tid,cuts[i-1]/1000,cuts[i]/1000});
        }
    };
    auto* account=locked?&book.locks[{p.tid,locked->kind,locked->key}]:nullptr;
    if(account){
        account->duration+=b/1000-a/1000;
        account->intervals.emplace_back(Array{a/1000,b/1000});
    }
    auto& amounts=book.groups[entry];
    auto segment=std::lower_bound(p.segments.begin(),p.segments.end(),a,
        [](const Value* s,I t){return s->at("end_ns").integer()<=t;});
    const I end=b;
    for(I cursor=a;cursor<end;) {
        a=cursor;
        while(segment!=p.segments.end()&&(*segment)->at("end_ns").integer()<=a)++segment;
        if(segment==p.segments.end()||(*segment)->at("start_ns").integer()>a) {
            cursor=segment==p.segments.end()?end:std::min(end,(*segment)->at("start_ns").integer());
            ++book.skipped;
            residual(a,cursor,"unexpanded");
            continue;
        }
        cursor=b=std::min(end,(*segment)->at("end_ns").integer());
        const auto& graph=(*segment)->at("wakeup_source_graph");
        const bool truncated=flag(get(graph,"truncated"));
        if(truncated)++book.truncated;
        Value receipt=Object{{"entry",entry},{"thread_id",p.tid},{"start_us",a/1000},{"end_us",b/1000},
            {"source_lines",get(**segment,"source_lines")},{"truncated",truncated},{"causal_claim",false}};
        if(locked) {
            receipt["lock"]=locked->marker;
            receipt["lock_group"]=Array{locked->kind,locked->key};
            if(locked->owner>0)receipt["reported_owner_tid"]=locked->owner;
        }
        std::string context=get(receipt,"lock").text();
        if(!locked) {
            I narrowest=0;
            for(const auto& c:p.contexts)if(c.start<=a&&c.end>=b&&(!narrowest||c.end-c.start<narrowest)){
                context=c.name;narrowest=c.end-c.start;
            }
        }
        const Participant::Context* enclosing=nullptr;
        for(const auto& marker:p.wait_objects)
            if(marker.start<=a&&marker.end>=b&&(!enclosing||marker.end-marker.start<enclosing->end-enclosing->start))
                enclosing=&marker;
        if(!context.empty())receipt["context"]=context;
        book.waits.push_back(std::move(receipt));
        // Use only admitted graph edges. D and IO wakeups are evidence, not a second payer.
        std::map<I,std::vector<Contribution>> children;
        for(const auto& edge:rows(get(graph,"edges"))) {
            const auto state=edge.at("wait_state").text();
            if((state!="sleep"&&state!="d")||edge.at("waker_tid").integer()<=0)continue;
            if(edge.at("wakee_tid").integer()==p.tid&&(state=="d")!=uninterruptible)continue;
            I lo=std::max(a,edge.at("start_ns").integer()),hi=std::min(b,edge.at("end_ns").integer());
            if(lo<hi)children[edge.at("wakee_tid").integer()].push_back({lo,hi,edge.at("waker_tid").integer(),&edge});
        }
        std::vector<I> path;
        std::vector<const Value*> hops;
        const auto traverse=[&](auto&& self,I tid,I l,I u)->void {
            book.poll();
            path.push_back(tid);
            const Branch branch{entry,{tid,incarnation(book.store,tid,l)},p.tid};
            if(tid!=p.tid) {
                auto& worker=book.workers[branch];
                worker.responsibility.emplace_back(l,u);
                worker.episodes.insert((*segment)->at("start_ns").integer());
                const I depth=I(path.size()-1);
                worker.depth=worker.depth?std::min(worker.depth,depth):depth;
            }
            const auto& edges=children[tid];
            std::vector<I> cuts{l,u};
            for(const auto& e:edges)if(e.a<u&&e.b>l) {
                cuts.push_back(std::max(e.a,l));cuts.push_back(std::min(e.b,u));
            }
            std::sort(cuts.begin(),cuts.end());
            for(std::size_t i=1;i<cuts.size();++i) {
                I x=cuts[i-1],y=cuts[i],us=y/1000-x/1000;
                if(!us)continue;
                I next=0;const Value* hop=nullptr;
                for(const auto& e:edges)if(e.a<=x&&e.b>=y) {
                    if(next&&next!=e.tid){next=-1;break;}
                    next=e.tid;hop=e.edge;
                }
                const bool conflict=next<0||std::find(path.begin(),path.end(),next)!=path.end();
                if(tid!=p.tid&&next&&!conflict)book.workers[branch].delegated.emplace_back(x,y);
                if(conflict)amounts[next<0?"ambiguous":"cycle"]+=us;
                // The same-frame overlap was already delegated before entering wait().
                // A participant can still be a real blocker outside that interval.
                else if(next) {
                    hops.push_back(hop);
                    self(self,next,x,y);
                    hops.pop_back();
                }
                else if(tid==p.tid)residual(x,y,truncated?"truncated":"unresolved");
                else {
                    auto& worker=book.workers[branch];
                    worker.exclusive.emplace_back(x,y);
                    // Save the same unambiguous route that paid this interval.
                    // Graph records belong to the participant until projection.
                    worker.wake_paths.push_back({x/1000,y/1000,hops});
                    if(!context.empty())worker.contexts[context]+=us;
                    if(enclosing&&us>0)worker.wait_objects[enclosing->name].insert(enclosing->start);
                    visit_states(book.store,tid,x,y,[&](const facts::State* s,I left,I right){
                        I t=right/1000-left/1000;
                        auto* local=account?&account->workers[std::get<1>(branch)]:nullptr;
                        auto& parts=local?local->parts:worker.parts;
                        static const char* states[]={"unknown","running","ready","sleep","d","io"};
                        worker.states[s?states[s->kind]:"unknown"]+=t;
                        // A depth limit can hide an upstream task even on an untruncated graph.
                        // Only classify measured, exclusive Sleep. Missing switches are not Sleep.
                        bool active_sleep=false;
                        if(s&&s->kind==3&&!local&&!truncated&&t) {
                            const auto& wakes=book.store.wake_rows(tid);
                            auto wake=std::lower_bound(wakes.begin(),wakes.end(),s->end(),
                                [](const auto& w,I stamp){return w.stamp<stamp;});
                            while(wake!=wakes.end()&&wake->stamp==s->end()&&wake->waker()==0)++wake;
                            active_sleep=wake==wakes.end()||wake->stamp!=s->end();
                        }
                        if(s&&s->kind!=2&&t)book.trace_ranges.emplace_back(Array{entry,active_sleep?"active_sleep":states[s->kind],tid,left/1000,right/1000,p.tid});
                        if(!s) {
                            // The parent Sleep and the edge to this worker are measured.
                            // A switch pair without a wake proves only time off CPU.
                            if(entry=="sleep"&&!truncated&&t) {
                                const auto& gaps=book.store.point_rows("off_cpu_unknown",tid);
                                auto gap=std::lower_bound(gaps.begin(),gaps.end(),left,
                                    [](const auto& row,I stamp){return row.a()<=stamp;});
                                if(gap!=gaps.end()&&gap->stamp<=left&&gap->a()>=right) {
                                    parts["wakeup_unobserved"]+=t;
                                    book.trace_ranges.emplace_back(Array{entry,"wakeup_unobserved",tid,left/1000,right/1000,p.tid});
                                    return;
                                }
                            }
                            if(entry=="sleep"&&t)book.trace_ranges.emplace_back(Array{entry,"relation_only",tid,left/1000,right/1000,p.tid});
                            parts["unresolved"]+=t;
                        }
                        else if(s->kind==1)(local?local->running:worker.running).emplace_back(left,right);
                        else if(s->kind==2)book.ready(entry,parts,tid,*s,left,right,
                            local?local->ready_threads:worker.ready_threads,
                            local?&local->inversion:&worker.inversion);
                        else if(s->kind==5){
                            book.io[branch].add(tid,*s,t);
                            if(local)local->io+=t;
                        }
                        else if(active_sleep)parts["active_sleep"]+=t;
                        else parts[s->kind==4?"d":truncated?"truncated":"unexpanded"]+=t;
                    });
                }
            }
            path.pop_back();
        };
        traverse(traverse,p.tid,a,b);
    }
}

I total(const Amounts& parts) {
    I sum=0;for(const auto& kv:parts)sum+=kv.second;
    return sum;
}
double numeric(const Value& v){
    if(const auto* x=std::get_if<double>(&v.data))return *x;
    return double(v.integer());
}
std::string semantic_name(const std::string& name) {
    // A class descriptor is an object identity, not a numerical variant of a marker.
    return name.size()>2&&name.front()=='L'&&name.find('/')!=name.npos?name:analysis::function_load_key(name);
}
std::string stage_name(std::string_view name) {
    static const std::pair<const char*,const char*> stages[]={
        {"Measure","measure"},{"measure","measure"},{"Layout","layout"},{"layout","layout"},
        {"Build","build"},{"build","build"},{"Upload","upload"},{"upload","upload"},
        {"Record","record"},{"record","record"},{"Command","command"},{"Composite","composition"},
        {"Compose","composition"},{"Commit","submit"},{"Submit","submit"},{"Flush","submit"},
        {"SwapBuffers","submit"},{"queueBuffer","submit"},{"Draw","draw"},{"draw","draw"}};
    for(const auto& [token,stage]:stages)if(name.find(token)!=name.npos)return stage;
    return {};
}

void cluster_detail(const Value& context,const Value& supply,I frame_start,I tid,const std::string& role,
        I cluster,Amounts& cluster_parts,Array& occupants,Array& ranges,Array* processors=nullptr) {
    const char* group=role=="blocker"?"worker_supply":"supply";
    const auto& capacity=get(context,"constraint_higher_capacity");
    const auto& idle=rows(get(get(capacity,"idle"),"intervals"));
    const auto& busy=rows(get(get(capacity,"occupied"),"intervals"));
    std::size_t ii=0,bi=0;
    auto overlap=[&](const Array& list,std::size_t& pos,I l,I u,const char* part,double loss) {
        while(pos<list.size()&&list[pos].at("end_ns").integer()<=l)++pos;
        I sum=0;
        for(auto j=pos;j<list.size()&&list[j].at("start_ns").integer()<u;++j){
            const I a=std::max(l,list[j].at("start_ns").integer()),b=std::min(u,list[j].at("end_ns").integer());
            sum+=std::max<I>(0,b-a);
            if(loss>0&&b/1000>a/1000)ranges.emplace_back(Array{group,part,tid,a/1000,b/1000});
        }
        return sum;
    };
    struct Cpu {I elapsed=0;double loss=0;const Value* reference=nullptr;};
    std::map<I,Cpu> cpus;
    double opportunity=0,occupied=0,restricted=0;
    const auto& placed=rows(get(context,"constraint_running_placements"));
    const auto& captured=get(context,"cpu_capacity_topology");
    const auto& topology=captured.null()?get(supply,"cpu_capacity_topology"):captured;
    const auto* field=captured.null()?"capacity_rank":"capacity";
    const auto* cores=std::get_if<Object>(&topology.data);
    I peak=0;
    if(cores)for(const auto& [id,core]:*cores)peak=std::max(peak,get(core,field).integer());
    std::size_t placement=0;
    for(const auto& slice:rows(get(supply,"intervals"))) {
        const I l=slice.at("start_ns").integer(),r=slice.at("end_ns").integer();
        const double ratio=numeric(slice.at("compute_ratio"));
        const double loss=numeric(slice.at("ratio"))-ratio;
        if(processors) {
            auto& cpu=cpus[slice.at("cpu").integer()];
            cpu.reference=&slice;cpu.elapsed+=r-l;cpu.loss+=(r-l)*loss;
        }
        opportunity+=overlap(idle,ii,std::max(l,frame_start+20000000),r,"migration_opportunity",loss)*loss;
        occupied+=overlap(busy,bi,l,r,"higher_capacity_busy",loss)*loss;
        if(loss>0)ranges.emplace_back(Array{group,"cluster",tid,l/1000,r/1000});
        while(placement<placed.size()&&placed[placement].at("end_ns").integer()<=l)++placement;
        if(loss<=0||!peak||placement==placed.size())continue;
        const auto& run=placed[placement];
        const I actual=slice.at("cpu").integer();
        if(run.at("cpu").integer()!=actual||run.at("start_ns").integer()>l||run.at("end_ns").integer()<r)continue;
        const I capacity=get(get(topology,std::to_string(actual).c_str()),field).integer();
        if(capacity<=0||capacity>=peak)continue;
        bool seen=false,restricted_to_tier=true;
        for(const auto& id:rows(get(run.at("next_info"),"allowed_cpus"))) {
            const I other=get(get(topology,std::to_string(id.integer()).c_str()),field).integer();
            if(!other||other>capacity){restricted_to_tier=false;break;}
            seen|=id.integer()==actual;
        }
        if(seen&&restricted_to_tier){
            restricted+=(r-l)*loss;
            ranges.emplace_back(Array{group,"affinity_capacity",tid,l/1000,r/1000});
        }
    }
    const I migration=std::min(cluster,I(opportunity/1000));
    const I contention=std::min(cluster-migration,I(occupied/1000));
    cluster_parts["migration_opportunity"]+=migration;
    cluster_parts["higher_capacity_busy"]+=contention;
    const auto& ranking=get(get(capacity,"occupied"),"top_occupants_by_cpu");
    if(contention>0&&!rows(ranking).empty())
        occupants.emplace_back(Object{{"role",role},{"thread_id",tid},{"loss_us",contention},
            {"top_occupants_by_cpu",ranking}});
    const I affinity=std::min(cluster-migration-contention,I(restricted/1000));
    cluster_parts["affinity_capacity"]+=affinity;
    cluster_parts["lower_capacity"]+=cluster-migration-contention-affinity;
    for(const auto& [cpu,c]:cpus) {
        const auto& ref=*c.reference;
        processors->emplace_back(Object{{"role",role},{"cpu",cpu},{"running_us",c.elapsed/1000},
            {"cluster_loss_us",I(c.loss/1000)},{"scale",ref.at("compute_scale")},
            {"reference_frequency",ref.at("reference_frequency")},{"reference_kind",ref.at("reference_kind")},
            {"domain",ref.at("domain_id")}});
    }
}

// Exclusive CPU evidence within the already attributed Running intervals. The
// high word is OpenHarmony ExtractPid(nodeId), not the RS emitting process.
struct SurfaceDraws {
    struct Draw {I us=0,node=0,line=0,peak=0;std::string surface;};
    std::map<I,Draw> by_pid;
    void add(const facts::Function& f,I us) {
        constexpr std::string_view prefix="RSSurfaceRenderNodeDrawable::OnDraw[";
        auto n=hitrace_name(f.name());
        if(us<=0||n.substr(0,prefix.size())!=prefix)return;
        const auto end=n.find("](",prefix.size());
        if(end==n.npos)return;
        const auto pos=n.find("), id:",end);
        if(pos==n.npos)return; // occlusion skip and filterCache skip return early
        std::uint64_t id=0;
        auto parsed=std::from_chars(n.data()+pos+6,n.data()+n.size(),id);
        if(parsed.ec!=std::errc{}||!id||parsed.ptr==n.data()+n.size()||*parsed.ptr!=',')return;
        const I pid=id>>32;
        if(!pid)return;
        auto& d=by_pid[pid];
        d.us+=us;
        if(us>d.peak) {
            d.peak=us;d.line=f.line;d.node=id;
            d.surface=n.substr(prefix.size(),end-prefix.size());
        }
    }
    Array rows(const facts::Store& store) const {
        Array out;
        for(const auto& [pid,d]:by_pid) {
            Object row{{"pid",pid},{"surface",d.surface},{"node_id",std::to_string(d.node)},
                {"source_line",d.line},{"running_us",d.us}};
            if(const auto* name=store.thread_name(pid))row["process_name"]=*name;
            out.emplace_back(std::move(row));
        }
        std::stable_sort(out.begin(),out.end(),[](const Value& a,const Value& b){
            return a.at("running_us").integer()>b.at("running_us").integer();
        });
        return out;
    }
};

// Include the synchronous ancestor already active at the first running
// fragment. Nested draws own their own CPU time, never their parent's too.
template<class Calls>
auto first_worker_call(const Calls& calls,I start) {
    auto first=std::lower_bound(calls.begin(),calls.end(),start,
        [](const auto& f,I t){return f.start()<t;});
    auto begin=first;
    while(begin!=calls.begin()&&std::prev(begin)->asynchronous)--begin;
    if(begin!=calls.begin()) {
        I index=begin-calls.begin()-1;
        for(;index>=0;index=calls[index].parent)
            if(calls[index].end()>start)first=calls.begin()+index;
    }
    return first;
}

Array worker_draws(const facts::Store& store,I tid,const std::vector<Span>& running,const ControlView& control) {
    const auto& calls=store.function_rows(tid);
    const auto spans=interval_union(running);
    if(spans.empty())return {};
    const auto first=first_worker_call(calls,spans.front().first);
    SurfaceDraws result;
    std::vector<const facts::Function*> stack;
    auto span=spans.begin();
    I cursor=spans.front().first;
    const auto charge=[&](I end){
        if(end<=cursor)return;
        I us=0;
        while(span!=spans.end()&&span->first<end) {
            us+=std::max<I>(0,std::min(end,span->second)/1000-std::max(cursor,span->first)/1000);
            if(span->second>end)break;
            ++span;
        }
        if(!stack.empty())result.add(*stack.back(),us);
        cursor=end;
    };
    for(auto it=first;it!=calls.end()&&it->start()<spans.back().second;++it) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("RS draw evidence cancelled");
        if(!it->closed||it->asynchronous||it->end()<=cursor||
           hitrace_name(it->name()).find("RSSurfaceRenderNodeDrawable::OnDraw")!=0)continue;
        while(!stack.empty()&&stack.back()->end()<=it->start()){
            charge(stack.back()->end());stack.pop_back();
        }
        charge(it->start());stack.push_back(&*it);
    }
    while(!stack.empty()){
        charge(std::min(stack.back()->end(),spans.back().second));stack.pop_back();
    }
    return result.rows(store);
}

// Keep producer spelling. Remove per-invocation arguments, never translate a
// collection of different markers into a made-up business operation.
std::string execution_point(std::string_view raw) {
    auto n=hitrace_name(raw);
    if(n.empty())n=raw;
    for(auto sep:{" nodeId["," id:"," vsyncId:"," name:"," pid["," dataCount:",", ",";","#","[","("}) {
        const auto pos=n.find(sep);
        if(pos!=0)n=n.substr(0,pos);
    }
    const auto eq=n.find('=');
    if(eq!=n.npos&&n.rfind(' ',eq)!=n.npos)n=n.substr(0,n.rfind(' ',eq));
    const auto arg=n.find_first_of(" =");
    if(arg!=n.npos&&arg+1<n.size()&&(std::isdigit(static_cast<unsigned char>(n[arg+1]))||n[arg]=='='))n=n.substr(0,arg);
    while(!n.empty()&&(n.back()==':'||n.back()==' '))n.remove_suffix(1);
    return std::string(n.empty()?raw:n);
}

// Describes only an already charged invocation. No lookup by overlapping
// time, class name or neighbouring thread, and no input to WorkKey.
std::string load_object(const std::string& raw,bool android,const ArtLoad& art,
                        std::string_view family) {
    const auto n=hitrace_name(raw);
    if(n.empty())return {};
    const auto starts=[&](std::string_view prefix){return n.substr(0,prefix.size())==prefix;};
    if(android&&raw.compare(0,2,"H:")!=0) {
        if(const auto tx=transaction_object(n);!tx.empty())return "接口 / 事务码 "+std::string(tx);
        if(art.descriptor) {
            std::string type(n.substr(1,n.size()-2));
            std::replace(type.begin(),type.end(),'/','.');
            return "类 "+type;
        }
        if(art.family&&starts("VerifyClass "))return "类 "+std::string(n.substr(12));
        if(art_jit_execution(n)) {
            const auto end=n.find(") from ",n.find(" (kind="));
            return "方法 "+std::string(n.substr(14,end-13));
        }
        if(const auto driver=animation_driver(n);!driver.empty())return "动画回调 "+std::string(driver);
        if(family=="android_rv_create"||family=="android_rv_bind"||starts("inflate ")) {
            // Only an explicit argument is a layout/holder witness. An ART
            // descriptor underneath an inflate call is not an item binding.
            const auto open=n.find_first_of("[(");
            const auto arg=open!=n.npos&&((n[open]=='('&&n.back()==')')||(n[open]=='['&&n.back()==']'))
                ?n.substr(open+1,n.size()-open-2):n.substr(n.rfind(' ')+1);
            const auto file=arg.substr(arg.find_last_of("/\\")+1);
            if(file.size()>4&&file.substr(file.size()-4)==".xml")return "布局 "+std::string(file);
            if(arg.size()>=10&&arg.substr(arg.size()-10)=="ViewHolder"&&
               arg.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$")==arg.npos)
                return "列表项 "+std::string(arg);
        }
        if(starts("dequeueBuffer - ")||starts("queueBuffer - "))
            return "Surface "+std::string(n.substr(n.find(" - ")+3));
        if(starts("AllocateBuffer: width: "))return std::string(n.substr(16,n.find(", usage:")-16));
    }
    if(starts("load page: ")||starts("Router Main Page: ")||starts("Navigation Main Page: ")||
       starts("Router Page from ")||starts("NavDestination Page from ")) {
        timeline::Point point{};
        point.layer="harmony";
        if((!android||raw.compare(0,2,"H:")==0)&&timeline::replay_page(point,n,false)&&point.params.count("component"))
            return "页面 "+point.params.at("component").text();
    }
    if(family=="texture_upload"||family=="image_decode"||starts("StartDecoding imageInfo: ")||
       starts("Decoding ")||family=="image_encode"||family=="media_codec"||family=="graphics_buffer_work") {
        std::string object;
        if(family=="image_decode"||family=="image_encode"||starts("StartDecoding imageInfo: ")) {
            const auto open=n.find_first_of("([");
            object=frame_image_name(open==n.npos?n:n.substr(open+1));
        }
        if(family=="media_codec") {
            // Keep the explicitly named implementation, never infer hardware
            // acceleration from MediaCodec or from the neighbouring thread.
            static const std::regex codec(R"((?:^|[ =(,])((?:c2|OMX)\.[A-Za-z0-9_.-]+)(?:$|[ ),]))");
            std::match_results<std::string_view::const_iterator> match;
            if(std::regex_search(n.begin(),n.end(),match,codec))object=match[1].str();
        }
        static const std::regex dimensions(R"((?:^|[^\w])([1-9][0-9]*)\s*(?:x|X|×)\s*([1-9][0-9]*)(?!\w))");
        static const std::regex pixelmap(R"(_w([1-9][0-9]*)_h([1-9][0-9]*)_rowStride)");
        std::match_results<std::string_view::const_iterator> match;
        if(std::regex_search(n.begin(),n.end(),match,dimensions)||
           (starts("StartDecoding imageInfo: ")&&std::regex_search(n.begin(),n.end(),match,pixelmap))) {
            if(!object.empty())object+=" · ";
            object+=match[1].str()+" × "+match[2].str();
        }
        if(!object.empty())return object;
    }
    if(!android||raw.compare(0,2,"H:")==0) {
        if(starts("CustomNode")||starts("CreateTask")||starts("Measure[")||starts("Layout[")||starts("FrameNode[")) {
            OhObjectIdentity node;
            if(decode_oh_object(n,node)==OhParseStatus::object)
                return node.component+" · 节点 "+std::to_string(node.node_id);
        }
        if(starts("C##SYNC handle=")||starts("S##SYNC handle=")) {
            const auto code=n.find(",code="),desc=n.find(",desc=");
            if(code!=n.npos&&desc!=n.npos&&desc>code+6&&desc+6<n.size()&&
               n.find_first_not_of("0123456789",code+6)==desc)
                return std::string(n.front()=='C'?"请求 ":"处理 ")+std::string(n.substr(desc+6))+":"+std::string(n.substr(code+6,desc-code-6));
        }
        if(starts("RequestBuffer name: ")||starts("ReleaseBuffer name: ")) {
            const auto id=n.find(" queueId: ");
            if(id!=n.npos&&id>20) {
                const auto end=n.find_first_not_of("0123456789",id+10);
                if(end>id+10&&(end==n.npos||n[end]==' '))return "队列 "+std::string(n.substr(20,end-20));
            }
        }
        if(starts("ReuseBuffer config width: "))return std::string(n.substr(19,n.find(" id: ")-19));
        if(starts("Waiting for Acquire Fence ")||starts("Waiting for PresentFence_"))
            return std::string(n.substr(12));
        if(starts("TextLayoutAlgorithm::MeasureContent[id:")) {
            const auto end=n.find(']');
            if(end>39&&n.find_first_not_of("0123456789",39)==end&&end!=n.npos)
                return "文本节点 "+std::string(n.substr(39,end-39));
        }
        if(starts("Builder:BuildLazyItem [")&&n.back()==']')
            return "列表项 "+std::string(n.substr(22));
        uint64_t gid=0;
        const auto kind=ffrt_marker(n,gid);
        if(kind==FfrtMarker::block_site)return "FFRT 阻塞点 "+std::string(n.substr(4,n.find('|')-4))+" · GID "+std::to_string(gid);
        if(kind==FfrtMarker::execution)
            return "任务 "+std::string(n.substr(4,n.rfind('|')-4))+" · GID "+std::to_string(gid);
    }
    if(family=="shader_compile"||family=="shader_cache_cpu"||family=="shader_cache_miss"||
       family=="gc_execution"||family=="jit_compile")return std::string(n);
    return {};
}

// One identity per name code, reused across all invocations and scheduler cuts.
struct LoadIdentity {
    std::string key,family,title,component;
    ArtLoad art;
    bool shader_step=false;
    std::string argument_point;
    std::optional<std::string> object;
    LoadIdentity(const std::string& raw,bool android):key(analysis::function_load_key(raw)) {
        if(android)art=art_load(raw);
        if(art.family)return;
        if((key=="lcom"||key=="lx")&&raw.find('/')!=raw.npos) {family=title=key;return;}
        // A descriptor ends in ';'. Paths like Load/Item101 are numeric variants.
        if(raw.size()>2&&raw.front()=='L'&&raw.back()==';'&&raw.find('/')!=raw.npos){key=raw;return;}
        if(raw=="GLES2"||raw=="GLES3"){key=raw;return;}
        const auto name=hitrace_name(raw);
        shader_step=name=="cache_hit"||name=="cache_miss"||name=="driver_compile_shader"||
                    name=="driver_link_program"||name=="glLinkProgram";
        switch(analysis::running_api_family(name)) {
            case 1:family="media_codec";title="音视频编解码";break;
            case 2:family="graphics_api_work";title="图形接口";break;
            case 3:family="graphics_buffer_work";title="图形缓冲区处理";break;
            case 4:family="image_decode";title="图片解码";break;
            case 5:family="audio_processing";title="音频处理";break;
            case 7:family="texture_upload";title="纹理上传";break;
        }
        // For ordinary calls only strip the argument list immediately
        // following the point. Keep event, descriptor and component identities.
        if(family.empty()&&name.find_first_of("([")!=name.npos&&name.rfind("Et:",0)!=0) {
            const auto point=execution_point(raw);
            if(name.size()>point.size()&&name.substr(0,point.size())==point&&
               (name[point.size()]=='('||name[point.size()]=='['))
                argument_point=point;
        }
        if(name.rfind("CustomNode:BuildItem",0)==0) {
            OhObjectIdentity object;
            if(decode_oh_object(raw,object)==OhParseStatus::object)component=object.component;
        }
    }
};

// API names and arguments are evidence for a single business category.
bool api_load_family(std::string_view family) {
    return family=="media_codec"||family=="graphics_api_work"||family=="graphics_buffer_work"||
           family=="audio_processing"||family=="image_decode"||family=="texture_upload";
}

void rank_load_members(Value& row,const Value& target,const Value& baseline,I threshold,bool paired) {
    const auto family=row.at("load_family").text();
    if(api_load_family(family)||family=="shader_compile"||family=="shader_cache_cpu"||family.rfind("art_",0)==0) {
        row["load_label"]=row.at("family_title");
        return;
    }
    if(family.empty()||family=="lcom"||family=="lx")return;
    // Rank the producer point before thresholding, retaining all raw member
    // keys so a part selects exactly its own calls on each side.
    struct Amount {
        I us=0,calls=0,running=0,missing=0;
        void add(const Amount& other) {
            us+=other.us;calls+=other.calls;running+=other.running;missing+=other.missing;
        }
    };
    struct Point {Amount current,prior;std::set<std::string> names;};
    std::map<std::string,Point> points;
    for(auto side:{&target,&baseline})for(const auto& member:rows(get(*side,"load_members"))) {
        auto& point=points[member.at("label").text()];
        point.names.insert(member.at("name").text());
        auto& value=side==&target?point.current:point.prior;
        value.add({member.at("load_us").integer(),member.at("calls").integer(),
                   member.at("running_us").integer(),get(member,"unscaled_running_us").integer()});
    }
    if(points.size()==1) {
        row["load_label"]=points.begin()->first;
        return;
    }
    if(points.empty()||threshold<=0)return;
    row["load_label"]=row.at("family_title");
    Array parts,rest;
    const bool worker=row.at("role").text()=="blocker";
    const auto append=[&](const std::string& name,const Value& label,const Amount& current,const Amount& previous) {
        const auto& [a,calls,running,missing]=current;
        const auto& [z,prior,baseline_running,baseline_missing]=previous;
        Value part=Object{{"name",name},{"load_label",label}};
        if(paired) {
            part["target_us"]=a;part["baseline_us"]=z;part["delta_us"]=a-z;
            part["target_calls"]=calls;part["baseline_calls"]=prior;
            if(worker) {
                part["target_running_us"]=running;part["baseline_running_us"]=baseline_running;
                if(missing)part["target_unscaled_running_us"]=missing;
                if(baseline_missing)part["baseline_unscaled_running_us"]=baseline_missing;
            }
        } else {
            part["load_us"]=a;part["running_us"]=running;part["calls"]=calls;
            if(missing)part["unscaled_running_us"]=missing;
        }
        parts.push_back(std::move(part));
    };
    Amount current,previous;
    for(const auto& [label,point]:points) {
        const auto& [x,y,names]=point;
        if(x.us-y.us<threshold) {
            current.add(x);previous.add(y);
            rest.insert(rest.end(),names.begin(),names.end());
            continue;
        }
        append(names.size()==1||label==family?*names.begin():label,label,x,y);
        if(names.size()>1)parts.back()["remaining_members"]=Array(names.begin(),names.end());
    }
    if(parts.empty())return;
    if(!rest.empty()) {
        append(family,"其他"+row.at("family_title").text(),current,previous);
        parts.back()["remaining_members"]=std::move(rest);
    }
    row["load_parts"]=std::move(parts);
}

// Coverage is measured in Running ns. The residual is always in the same
// equivalent-load units as the parent, never the raw uncovered duration.
struct LoadBalance {
    I running=0,covered=0,assigned=0,wrappers=0;
    Value remainder(I total) const {
        const bool sparse=total>assigned-wrappers&&sparse_running_eligible(running,covered);
        Value row=sparse?sparse_running_observation(running,covered):Value(Object{});
        row["total_us"]=total;
        row["load_us"]=total-assigned+(sparse?wrappers:0);
        return row;
    }
};

// All cuts come from the authorized call columns. Prefix differences preserve
// the same rounding as the frame integration even for very short invocations.
void execution_detail(const facts::Store& store,const Participant& p,const std::string& role,bool android,
        const FunctionCompute& work,I expected,I threshold,Array& functions,Amounts& stages,
        Amounts& unexpanded_load,const ControlView& control,LoadBalance& balance) {
    const auto& ev=p.evidence;
    if(!expected)return;
    // Frequency samples measure compute loss only. Integrate the actual
    // Running spans as well when the samples cover only part of the frame.
    auto& running=balance.running;
    for(auto [l,r]:p.running)running+=r-l;
    FunctionCompute spans(0);
    if(work.total.covered<running)
        for(auto [l,r]:p.running)spans.append(l,r,1.);
    const auto& source=store.function_rows(p.tid);
    struct Cut {I stamp,index;bool begin;};
    std::vector<Cut> cuts;
    // A worker can resume inside the same invocation. Keep one invocation
    // for contextual tags, but never extend its marks across delegated gaps.
    if(role=="blocker")for(const auto& [a,b]:p.running) {
        cuts.push_back({a,-1,false});cuts.push_back({b,-1,false});
    }
    const auto index=[&](I i){return ev.source_calls.data[2*i+1];};
    // A bare call can precede a parameterized call to the same point.
    // Discover these identities before charging the first Running slice.
    std::map<I,LoadIdentity> identities;
    std::set<std::string_view> argument_points;
    for(I i=0;i<I(ev.calls.size/9)&&i<I(ev.source_calls.size/2);++i) {
        const auto* c=ev.calls.data+9*i;
        if(!c[7]||!c[8]||c[1]<=c[0])continue;
        const auto [it,added]=identities.try_emplace(c[6],source.at(index(i)).name(),android);
        if(added&&!it->second.argument_point.empty())argument_points.insert(it->second.argument_point);
        cuts.push_back({c[0],i,true});cuts.push_back({c[1],i,false});
    }
    const auto by_start=[&](I i,I j){
        const auto *a=ev.calls.data+9*i,*b=ev.calls.data+9*j;
        return std::make_tuple(a[0],-a[1],index(i),i)<std::make_tuple(b[0],-b[1],index(j),j);
    };
    std::sort(cuts.begin(),cuts.end(),[](const Cut& a,const Cut& b){return std::tie(a.stamp,a.begin)<std::tie(b.stamp,b.begin);});
    std::set<I,decltype(by_start)> active(by_start);
    struct Call {I running=0,load=0;};
    struct Member {
        I us=0,raw=0,count=0,unscaled=0;
        std::string label,object,parent;
        std::map<I,Call> calls;
    };
    struct Group {
        I us=0,raw=0,count=0,partial=0,wall=0,line=0,unscaled=0;
        bool wrapper=false,entry=false,variants=false;
        std::string original,example_path,family,title;
        FrameWorkTag tag;
        Amounts leaves,points,stage_load;
        std::map<std::string,Member> members,objects;
        std::set<std::string> transactions;
        SurfaceDraws draws;
        BuildItems builds;
        Array ranges,call_indices,member_names;
    };
    std::map<std::tuple<std::string,std::string,std::string>,Group> groups;
    std::set<I> counted;
    I cursor=0;
    auto& assigned=balance.assigned;
    for(const auto& cut:cuts) {
        if(cut.stamp>cursor&&!active.empty()) {
            const auto left=work.before(cursor),right=work.before(cut.stamp);
            const I raw=spans.slices.empty()?right.covered-left.covered:
                spans.before(cut.stamp).covered-spans.before(cursor).covered;
            if(raw>0) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("execution attribution cancelled");
                const I us=raw/1000-(I(right.saved/1000)-I(left.saved/1000));
                // The deepest active call owns this Running fragment. Apply
                // specialty and family grouping only to that call's own work.
                const I owner=*active.rbegin();
                const auto id=index(owner);
                const auto& fn=source.at(id);
                auto& identity=identities.at(ev.calls.data[9*owner+6]);
                const FrameWorkTag* tag=nullptr;
                // Cache/driver steps are shader work only inside a shader scope.
                // Keep the actual leaf's call index, exclusive time and source.
                for(auto it=active.rbegin();it!=active.rend();++it) {
                    const auto specific=p.invocation.find(*it);
                    const auto& marker=specific!=p.invocation.end()?specific->second:p.tags.at(ev.calls.data[9*(*it)+6]);
                    if(!marker.id.empty()) {
                        if(!marker.wait&&(*it==owner||marker.id=="shader_compile"||marker.id=="shader_cache_cpu"))
                            tag=&marker;
                        break;
                    }
                    if(!identity.shader_step||specific!=p.invocation.end())break;
                }
                const bool art=identity.art.family&&identity.art.matches(fn,source);
                if(art||(tag&&tag->id=="art_app_image_update_cpu"))tag=nullptr;
                // The work kernel excludes frame and transport wrappers (kind 2).
                // Preserve their paths for paired comparisons and named specialties.
                const bool wrapper=!tag&&ev.calls.data[9*owner+7]==2;
                if(wrapper)balance.wrappers+=us;
                else balance.covered+=raw;
                std::string stage,path;
                for(const I i:active) {
                    const auto& node=source.at(index(i));
                    if(index(i)==id)break;
                    const auto label=stage_name(node.name());
                    if(!label.empty())stage=label;
                    if(!path.empty())path+=" / ";
                    path+=semantic_name(node.name());
                }
                const auto leaf=stage_name(fn.name());
                if(!leaf.empty())stage=leaf;
                if(stage.empty())stage="other";
                if(tag)stage=tag->id;
                stages[stage]+=us;
                std::string family,title,member=fn.name(),label;
                if(art&&!wrapper) {
                    family=identity.art.family;title=identity.art.title;
                } else if(!tag&&!wrapper) {
                    family=identity.family;title=identity.title;
                } else if(tag) {
                    const auto& id=tag->id;
                    if(id=="shader_compile"||id=="shader_cache_cpu"){
                        family=id;title=id=="shader_compile"?"Shader编译":tag->title;
                    } else if(id=="texture_upload"||id=="image_decode"){
                        family=id;title=id=="texture_upload"?"纹理上传":"图片解码";
                    } else if(id=="oh_ui_build_execution"||id=="harmony_custom_build"||
                            (id=="harmony_lazy_build"&&hitrace_name(fn.name()).rfind("Builder:BuildLazyItem",0)==0)){
                        family="oh_ui_build_execution";title="UI组件构建";
                        if(!identity.component.empty())label=member="构建"+identity.component+"组件";
                        else member=execution_point(fn.name());
                    } else if(id=="oh_ui_layout_execution"||id=="harmony_dirty_layout"){
                        family="oh_ui_layout_execution";title="UI布局任务";member=execution_point(fn.name());
                    } else if(id=="oh_ui_animation_execution"||id=="harmony_animation"){
                        family="oh_ui_animation_execution";title="UI动画";member=execution_point(fn.name());
                    } else if(id=="memory_page_fault"||id=="memory_direct_reclaim"||id=="memory_reclaim"){
                        family="memory_reclaim";title="内存回收与缺页处理";member=id;label=tag->title;
                    }
                }
                const bool ordinary=!tag&&!wrapper&&family.empty();
                const auto& key=!family.empty()?family:tag?tag->id:
                    ordinary&&!identity.argument_point.empty()?identity.argument_point:identity.key;
                const bool arguments=ordinary&&argument_points.count(key);
                auto& g=groups[{family.empty()?(tag||wrapper?stage:"function"):family,key,""}];
                g.stage_load[stage]+=us;
                const bool first=counted.insert(id).second;
                // Describe the actual leaf, after all attribution and grouping decisions.
                // A collapsed point can own several different observed objects.
                if(!identity.object)identity.object=load_object(fn.name(),android,art?identity.art:ArtLoad{},
                    family.empty()&&tag?tag->id:family);
                const auto& object=*identity.object;
                const auto charge=[&](Member& part,bool details) {
                    part.us+=us;part.raw+=raw/1000;part.count+=first;
                    part.unscaled+=raw-(right.covered-left.covered);
                    if(details) {
                        auto& call=part.calls[id];
                        call.running+=raw/1000;call.load+=us;
                    }
                };
                const bool listed=!family.empty()||arguments;
                if(listed) {
                    g.family=family;g.title=title;
                    auto& part=g.members[member];
                    if(!part.count) {
                        part.label=label.empty()?execution_point(member):label;
                        if(member==fn.name())part.object=object;
                    }
                    charge(part,arguments||api_load_family(family));
                }
                // Some emitters name only the operation. Retain their rows
                // without claiming that an XML, class or page was observed.
                const bool raw_only=!listed&&tag&&(tag->id=="android_rv_create"||tag->id=="android_rv_bind"||
                    tag->id=="harmony_page_load"||tag->id=="text_layout"||tag->id=="harmony_text_measure");
                if(raw_only||(!object.empty()&&(!listed||member!=fn.name()))) {
                    auto& detail=g.objects[fn.name()];
                    if(!detail.count) {
                        detail.object=object;
                        detail.label=execution_point(fn.name());
                        if(listed)detail.parent=member;
                    }
                    charge(detail,true);
                }
                if(us>0){
                    // Adjacent invocations may share a semantic name but own distinct slices.
                    if(!g.ranges.empty()&&g.call_indices.back().integer()==id&&g.ranges.back().items()[1].integer()==cursor/1000)
                        g.ranges.back().items()[1]=cut.stamp/1000;
                    else {
                        g.ranges.emplace_back(Array{cursor/1000,cut.stamp/1000});
                        g.call_indices.emplace_back(id);
                        if(!family.empty()&&!art&&family!="lcom"&&family!="lx")g.member_names.emplace_back(member);
                    }
                }
                g.wrapper=wrapper;
                if(!g.line&&!tag)g.entry=p.frame_entries.count(ev.calls.data[9*owner+6])!=0;
                if(!g.line){g.line=fn.line;g.original=fn.name();g.example_path=path;if(tag)g.tag=*tag;}
                else if(g.original!=fn.name())g.variants=true;
                if(tag)g.leaves[semantic_name(fn.name())]+=us;
                if(tag&&tag->id=="oh_rs_draw_execution")g.draws.add(fn,raw/1000);
                if(tag||!family.empty())g.points[execution_point(fn.name())]+=us;
                if(tag&&tag->id=="oh_rs_transaction_handling")g.transactions.insert(std::string(hitrace_name(fn.name())));
                if(tag&&tag->id=="harmony_custom_build"&&!identity.component.empty()) {
                        auto& item=g.builds.components[identity.component];
                        item.running+=raw;
                        item.load+=us*1000;
                        item.calls+=first;
                }
                if(first) {
                    ++g.count;g.wall+=(fn.end()-fn.start())/1000;
                    const auto* c=ev.calls.data+9*owner;
                    if(fn.start()<c[0]||fn.end()>c[1]||(role=="blocker"&&c[2]<c[1]-c[0]))++g.partial;
                }
                g.unscaled+=raw-(right.covered-left.covered);
                g.us+=us;g.raw+=raw/1000;assigned+=us;
            }
        }
        cursor=cut.stamp;
        if(cut.index>=0) {
            if(cut.begin)active.insert(cut.index);else active.erase(cut.index);
        }
    }
    for(auto& [key,g]:groups) {
        const auto& [stage,name,path]=key;
        functions.emplace_back(Object{{"role",role},{"stage",g.stage_load.size()==1?g.stage_load.begin()->first:stage},{"name",name},{"path",path},{"example_path",g.example_path},
            {"raw_name",g.original},{"source_line",g.line},{"load_us",g.us},{"running_us",g.raw},
            {"calls",g.count},{"clipped_calls",g.partial},{"inclusive_wall_us",g.wall}});
        functions.back()["thread_id"]=p.tid;
        if(role=="blocker"&&g.unscaled)functions.back()["unscaled_running_us"]=g.unscaled/1000;
        functions.back()["execution_windows_us"]=std::move(g.ranges);
        functions.back()["execution_call_indices"]=std::move(g.call_indices);
        if(!g.tag.id.empty()) {
            auto& result=functions.back();
            if(auto proof=p.proof.find(g.tag.id);proof!=p.proof.end())result["condition_evidence"]=proof->second;
            if(!g.transactions.empty()){
                std::string note="命令批次已选中";
                std::size_t n=0;
                for(const auto& label:g.transactions){if(++n>5)break;note+=" "+label;
                    I pid=0;
                    const auto start=label.data()+5;
                    std::from_chars(start,label.data()+label.size(),pid);
                    if(const auto* process=store.thread_name(pid))note+=" "+*process;}
                result["condition_evidence"]=note;
            }
            result["specialty"]=g.tag.id;result["display_title"]=g.tag.title;
            result["exclusive_leaves_us"]=amounts(g.leaves);
            result["trace_points_us"]=amounts(g.points);
            if(!g.draws.by_pid.empty())result["surface_draws"]=g.draws.rows(store);
        }
        auto& result=functions.back();
        if(g.stage_load.size()>1)result["stage_load_us"]=amounts(g.stage_load);
        if(g.variants&&g.tag.id.empty()&&!g.wrapper&&g.family.empty()&&name.find("<number>")!=name.npos)
            result["load_label"]=name;
        if(!g.family.empty()) {
            result["load_family"]=g.family;result["family_title"]=g.title;
            if(!g.builds.components.empty())result["build_items"]=g.builds.top();
            if(g.stage_load.size()>1||g.tag.id.empty()) {
                result["specialty"]=g.family;result["display_title"]=g.title;
            }
            result["trace_points_us"]=amounts(g.points);
        } else if(g.tag.id.empty())result["trace_points_us"]=Object{{execution_point(g.original),g.us}};
        const auto project_members=[&](const auto& entries,const char* field) {
            if(entries.empty())return;
            Array members;
            for(const auto& [key,m]:entries) {
                members.emplace_back(Object{{"name",key},{"label",m.label},{"calls",m.count},{"load_us",m.us},{"running_us",m.raw}});
                if(!m.object.empty())members.back()["evidence_object"]=m.object;
                if(!m.parent.empty())members.back()["parent_member"]=m.parent;
                if(role=="blocker"&&m.unscaled)members.back()["unscaled_running_us"]=m.unscaled/1000;
                if(!m.calls.empty()) {
                    Array calls;
                    for(const auto& [id,call]:m.calls)
                        calls.emplace_back(Array{source.at(id).start()/1000,p.tid,call.running,call.load});
                    members.back()["call_details"]=std::move(calls);
                }
            }
            result[field]=std::move(members);
        };
        project_members(g.members,"load_members");
        project_members(g.objects,"object_members");
        if(!g.family.empty()) {
            const bool prefix=g.family=="lcom"||g.family=="lx";
            result["load_label"]=prefix||g.members.size()>1?g.title:g.members.begin()->second.label;
            rank_load_members(result,result,Value(),threshold,false);
            if(g.members.size()>1&&!g.member_names.empty())result["execution_member_names"]=std::move(g.member_names);
        }
        if(g.wrapper)functions.back()["work_wrapper"]=true;
        if(g.entry)functions.back()["frame_entry"]=true;
    }
    if(ev.calls.size)stages["unmarked"]+=expected-assigned;
    else {
        stages["unexpanded"]+=expected;
        unexpanded_load[role]+=expected;
    }
}

// Build the same call view as a frame participant, bounded by this worker's
// exclusive Running. Disconnected fragments keep the original call identity.
Array worker_functions(const facts::Store& store,I tid,const std::vector<Span>& running,
        const FunctionCompute& work,I load,I threshold,std::string_view platform,bool rs,const ControlView& control,LoadBalance& balance) {
    const auto& source=store.function_rows(tid);
    if(!load)return {};
    if(source.empty()) {
        for(auto [a,b]:running)balance.running+=b-a;
        return {};
    }
    auto spans=interval_union(running);
    std::vector<I> calls,refs;
    std::map<std::string_view,I> codes;
    std::vector<std::string> names;
    auto span=spans.begin();
    for(auto it=first_worker_call(source,span->first);it!=source.end()&&it->start()<spans.back().second;++it) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("worker attribution cancelled");
        while(span->second<=it->start())++span;
        if(!it->closed||it->end()<=span->first||non_stack_marker(it->name(),it->asynchronous))continue;
        const auto [pos,fresh]=codes.emplace(it->name(),I(names.size()));
        if(fresh)names.push_back(it->name());
        const I id=it-source.begin();
        const I kind=binder_transport_wrapper(it->name())||frame_execution_envelope(it->name())?2:1;
        const I a=std::max(it->start(),span->first),b=std::min(it->end(),spans.back().second);
        I raw=0;
        for(auto s=span;s!=spans.end()&&s->first<b;++s)raw+=std::min(b,s->second)-std::max(a,s->first);
        refs.insert(refs.end(),{0,id});
        calls.insert(calls.end(),{a,b,raw,id+1,it->parent+1,id,pos->second,kind,1});
    }
    ScopeEvidence ev;
    ev.calls={calls.data(),calls.size()};ev.source_calls={refs.data(),refs.size()};
    ev.names={names.data(),names.size()};
    const auto* name=store.thread_name(tid);
    const bool render=name&&(*name=="RenderThread"||name->find("RSUniRender")==0);
    const Value absent;
    const bool harmony=harmony_frame_platform(platform);
    Participant p(tid,ev,absent,harmony,render,rs);
    p.running=std::move(spans);
    p.resolve(harmony,render,rs,absent,store);
    Array functions;
    Amounts stages,unexpanded;
    execution_detail(store,p,"blocker",android_frame_platform(platform),work,load,threshold,functions,stages,unexpanded,control,balance);
    return functions;
}

using WorkKey=std::tuple<std::string,std::string,std::string,std::string>;
WorkKey work_key(const Value& row) {
    const auto& family=row.at("load_family");
    const bool ordinary=get(row,"specialty").null()&&!flag(get(row,"work_wrapper"))&&!flag(get(row,"frame_entry"));
    return {row.at("role").text(),ordinary?"function":family.null()?row.at("stage").text():family.text(),
        row.at("name").text(),row.at("path").text()};
}

// Keep individual calls on members of an admitted relationship group,
// where source indices and execution intervals still identify one thread.
void pool_work(Value& pool,I threshold) {
    LoadBalance balance;
    for(const auto& worker:rows(pool.at("members"))) {
        balance.running+=worker.at("work_running_ns").integer();
        balance.covered+=worker.at("work_covered_ns").integer();
    }
    std::map<WorkKey,Value> totals;
    std::map<WorkKey,std::map<std::string,Value>> members;
    for(const auto& worker:rows(pool.at("members")))for(const auto& fn:rows(worker.at("functions"))) {
        const auto key=work_key(fn);
        auto& group=totals[key];
        if(group.null()) {
            group=Object{};
            for(auto field:{"role","stage","name","path","raw_name","specialty","display_title","load_label",
                            "load_family","family_title","frame_entry","work_wrapper"})
                if(!get(fn,field).null())group[field]=fn.at(field);
        }
        for(auto field:{"load_us","running_us","calls","clipped_calls","unscaled_running_us"})
            group[field]=get(group,field).integer()+get(fn,field).integer();
        if(const auto& extra=rows(get(fn,"object_members"));!extra.empty()) {
            if(get(group,"object_members").null())group["object_members"]=Array{};
            auto& objects=group["object_members"].items();
            objects.insert(objects.end(),extra.begin(),extra.end());
        }
        for(const auto& part:rows(get(fn,"load_members"))) {
            auto& sum=members[key][part.at("name").text()];
            if(sum.null())sum=part;
            else {
                for(auto field:{"load_us","running_us","calls","unscaled_running_us"})
                    sum[field]=get(sum,field).integer()+get(part,field).integer();
                for(const auto& call:rows(get(part,"call_details")))sum["call_details"].push(call);
            }
        }
    }
    Array functions;
    for(auto& [key,group]:totals) {
        balance.assigned+=group.at("load_us").integer();
        if(flag(get(group,"work_wrapper")))balance.wrappers+=group.at("load_us").integer();
        if(auto it=members.find(key);it!=members.end()){
            Array parts;
            for(auto& [name,part]:it->second)parts.push_back(std::move(part));
            group["load_members"]=std::move(parts);
            rank_load_members(group,group,Value(),threshold,false);
        }
        functions.push_back(std::move(group));
    }
    pool["functions"]=std::move(functions);
    pool["load_remainders"]=Object{{"blocker",balance.remainder(pool.at("impact_us").integer())}};
    pool["work_running_ns"]=balance.running;
    pool["work_covered_ns"]=balance.covered;
}

// Reuse each issue's share for both the member list and the business
// representative. The relationship total is not a function contribution.
void worker_issue_details(Value& row,const Value* target,const Value* baseline,bool paired) {
    const bool business=target&&(flag(get(*target,"business_grouped"))||
                                   (baseline&&flag(get(*baseline,"business_grouped"))));
    const bool pooled=row.at("part").text()=="blocker_load"&&
        (!get(row,"members").null()||!get(row,"baseline_members").null());
    if(!business&&!pooled)return;
    if(business)row["business_grouped"]=true;
    const auto workers=[](const Value* side) {
        std::vector<const Value*> result;
        if(!side)return result;
        for(const auto& m:rows(get(*side,"members")))result.push_back(&m);
        if(result.empty())result.push_back(side);
        return result;
    };
    const auto functions=paired?"function_changes":"functions";
    std::map<WorkKey,Value*> groups;
    std::map<std::pair<WorkKey,std::string>,Value*> parts;
    if(!get(row,functions).null())for(auto& fn:row[functions].items()) {
        const auto key=work_key(fn);
        groups[key]=&fn;
        if(get(fn,"load_parts").null())continue;
        for(auto& part:fn["load_parts"].items()) {
            if(get(part,"remaining_members").null())parts[{key,part.at("name").text()}]=&part;
            else for(const auto& id:part.at("remaining_members").items())parts[{key,id.text()}]=&part;
        }
    }
    // Attribute only the selected component, including the part of the
    // group balance that belongs to a member with no recorded calls.
    const auto shares=[&](const Value& worker,const char* field) {
        std::map<Value*,I> values;
        I rest=worker.at("impact_us").integer();
        values[&row]=rest;
        const auto& balance=get(get(row,"load_remainders"),"blocker");
        for(const auto& fn:rows(get(worker,"functions"))) {
            if(!paired&&flag(get(fn,"work_wrapper"))&&!get(balance,"root_cause_id").null())continue;
            auto key=work_key(fn);
            auto pos=groups.find(key);
            if(pos==groups.end())continue;
            const I amount=fn.at("load_us").integer();
            rest-=amount;
            values[pos->second]+=amount;
            if(!parts.empty())for(const auto& member:rows(get(fn,"load_members"))) {
                auto dest=parts.find({key,member.at("name").text()});
                if(dest!=parts.end())values[dest->second]+=member.at("load_us").integer();
            }
        }
        if(!balance.null())values[&row["load_remainders"]["blocker"]]=rest;
        if(pooled)for(const auto& [dest,amount]:values) {
            if(dest==&row||amount<=0)continue;
            auto& members=(*dest)[field];
            if(members.null())members=Array{};
            members.push(Object{{"thread_id",worker.at("thread_id")},{"thread_name",worker.at("thread_name")},
                                {"incarnation",worker.at("incarnation")},{"impact_us",amount}});
        }
        return values;
    };
    // Compare individual representatives only when both sides have unique,
    // identical names. Always retain every member's own contribution.
    const auto current=workers(target);
    std::map<std::string,std::map<Value*,I>> prior;
    bool aligned=business&&baseline;
    for(const auto* m:workers(baseline)) {
        auto values=shares(*m,"baseline_member_contributions");
        if(aligned&&!prior.emplace(m->at("thread_name").text(),std::move(values)).second)aligned=false;
    }
    aligned=aligned&&current.size()==prior.size();
    std::set<std::string> names;
    if(aligned)for(const auto* m:current) {
        const auto name=m->at("thread_name").text();
        if(!names.insert(name).second||!prior.count(name))aligned=false;
    }
    struct Choice {const Value* worker=nullptr;I amount=0,delta=0;};
    std::map<Value*,Choice> choices;
    for(const auto* worker:current) {
        const auto values=shares(*worker,"member_contributions");
        if(!business)continue;
        auto* base=aligned?&prior.at(worker->at("thread_name").text()):nullptr;
        for(const auto& [dest,amount]:values) {
            if(amount<=0)continue;
            const I delta=base?std::max<I>(0,amount-(*base)[dest]):0;
            auto& best=choices[dest];
            if(!best.worker||std::tie(delta,amount)>std::tie(best.delta,best.amount)||
               (delta==best.delta&&amount==best.amount&&worker->at("first_contribution_ns").integer()<
                   best.worker->at("first_contribution_ns").integer()))
                best={worker,amount,delta};
        }
    }
    for(const auto& [dest,choice]:choices) {
        const auto& m=*choice.worker;
        (*dest)["display_thread_name"]=row.at("worker_business").text()+"（"+m.at("thread_name").text()+"）";
        (*dest)["representative_tid"]=m.at("thread_id");
        (*dest)["representative_us"]=choice.delta?choice.delta:choice.amount;
        (*dest)["representative_basis"]=choice.delta?"increase":paired?"target":"single";
        if(dest==&row && &m!=dest)for(auto field:{"thread_name","thread_id","incarnation"})
            row[field]=m.at(field);
    }
}

// TOP is a projection of the complete worker ledger. Paired details use
// identical keys on both sides, selected by signed increase, then decrease.
void worker_details(Value& row,bool paired) {
    const auto metric=paired?"delta_us":"load_us";
    auto& functions=row[paired?"function_changes":"functions"].items();
    std::vector<std::pair<const Value*,const Value*>> ranked;
    for(const auto& fn:functions) {
        if(flag(get(fn,"frame_entry"))||flag(get(fn,"work_wrapper")))continue;
        const auto& parts=rows(get(fn,"load_parts"));
        if(parts.empty())ranked.emplace_back(&fn,&fn);
        else for(const auto& part:parts)ranked.emplace_back(&fn,&part);
    }
    std::stable_sort(ranked.begin(),ranked.end(),[&](const auto& a,const auto& b){
        const I l=a.second->at(metric).integer(),r=b.second->at(metric).integer();
        if(l>0||r>0)return l>r;
        return l<r;
    });
    Array target,baseline;
    for(const auto& candidate:ranked) {
        const auto* group=candidate.first;
        const auto& fn=*candidate.second;
        const auto specialty=get(*group,"specialty").text();
        auto label=get(fn,"load_label").text();
        if(label.empty())label=specialty.empty()?fn.at("raw_name").text():fn.at("display_title").text();
        const auto detail=[&](const std::string& prefix){
            const I raw=fn.at(prefix+"running_us").integer(),missing=get(fn,(prefix+"unscaled_running_us").c_str()).integer();
            Object item{{"function_name",label},{"cnt",fn.at(prefix+"calls")},{"running_time",double(raw)/1000},
                        {"group_name",group->at("name")}};
            if(!missing||missing<raw)item["cpu_load"]=double(fn.at(paired?prefix+"us":"load_us").integer())/1000;
            if(missing)item["equivalent_running_status"]=missing<raw?"partial":"unavailable";
            return Value(std::move(item));
        };
        target.push_back(detail(paired?"target_":""));
        if(paired)baseline.push_back(detail("baseline_"));
        if(target.size()==5)break;
    }
    if(!target.empty())row[paired?"target_other_functions":"other_functions"]=std::move(target);
    if(!baseline.empty())row["baseline_other_functions"]=std::move(baseline);
}

Value split_running(const analysis::CpuFrequencyDomains* domains,const ControlView& control,
        const std::vector<Span>& ranges,I tid,const std::string& role,Amounts& load,Amounts& supply,
        Amounts& unscaled,Array& marks,FunctionCompute& work,const Value* scenario=nullptr) {
    const char* group=role=="load"?"worker_supply":"supply";
    if(ranges.empty())return {};
    I duration=0,running_ns=0;
    for(auto [a,b]:ranges){duration+=b/1000-a/1000;running_ns+=b-a;}
    auto evidence=domains?domains->supply(tid,ranges,control.cancelled):Value{};
    // A missing sample contributes one unit of load per unit of Running.
    // Record coverage separately, never as another share of frame time.
    const I missing=(running_ns-get(evidence,"covered_running_ns").integer())/1000;
    if(missing>0)unscaled[role=="load"?"blocker":role]+=missing;
    I remaining=duration;
    auto take=[&](const char* key,I us){
        const I value=std::clamp<I>(us,0,remaining);
        supply[key]+=value;remaining-=value;
    };
    const auto time=[&](const char* field){return get(evidence,field).integer()/1000;};
    // Split distance to reference at the observed ceiling. A missing cap
    // sample cannot establish that a low clock was freely selectable.
    std::map<std::string,double> loss;
    for(const auto& row:rows(get(evidence,"intervals"))) {
        work.append(row.at("start_ns").integer(),row.at("end_ns").integer(),numeric(row.at("compute_ratio")));
        const double ref=numeric(get(row,"reference_frequency")),hz=numeric(get(row,"frequency"));
        if(hz>=ref)continue;
        const auto l=row.at("start_ns").integer(),r=row.at("end_ns").integer();
        const double cap=numeric(get(row,"frequency_cap"));
        if(cap<=0) {
            marks.emplace_back(Array{group,"frequency_unknown",tid,l/1000,r/1000});
            loss["frequency_unknown"]+=(r-l)*(1-hz/ref);
            continue;
        }
        const double ceiling=std::clamp(cap,hz,ref);
        auto origin=get(row,"limit_origin").text();
        if(origin.empty()&&ceiling<ref&&scenario) {
            for(const auto& rec:rows(get(*scenario,"records"))) {
                const auto& rel=get(rec,"relationship");
                if(get(rec,"family").text()!="resource_limit"||get(rec,"kind").text()!="power_cap"||
                   get(rec,"evidence_kind").text()!="power_frequency_limit"||get(rel,"kind").text()!="resource_limit"||
                   get(rel,"waiting_thread_id").integer()!=tid||get(rec,"id").null()||
                   get(rec,"id").json()!=get(rel,"identity").json()||rows(get(rec,"evidence_refs")).empty()||
                   get(rec,"start_ns").integer()>l||get(rec,"end_ns").integer()<r||
                   numeric(get(rec,"frequency_cap"))!=cap)continue;
                const auto& cpus=rows(get(rec,"cpus"));
                const auto& links=rows(get(rel,"intervals"));
                if(std::any_of(cpus.begin(),cpus.end(),[&](const auto& id){return id.integer()==row.at("cpu").integer();})&&
                   std::any_of(links.begin(),links.end(),[&](const auto& span){
                       return span.at("start_ns").integer()<=l&&span.at("end_ns").integer()>=r;}))origin="power";
            }
        }
        const char* key=origin=="ipa"?"ipa_limit":origin=="thermal"?"thermal_limit":origin=="power"?"power_limit":"other_limit";
        loss[key]+=(r-l)*(1-ceiling/ref);
        if(ceiling<ref)marks.emplace_back(Array{group,key,tid,l/1000,r/1000});
        if(ceiling>hz)marks.emplace_back(Array{group,"frequency_ramp",tid,l/1000,r/1000});
        loss["frequency_ramp"]+=(r-l)*(ceiling-hz)/ref;
    }
    // Round cumulative endpoints, keeping the original frequency budget exact.
    const I budget=time("saved_ns");
    double cumulative=0;
    I assigned=0;
    for(const char* key:{"ipa_limit","thermal_limit","power_limit","other_limit","frequency_ramp","frequency_unknown"}) {
        if(loss[key]<=0)continue;
        cumulative+=loss[key];
        const I next=std::min(budget,I(std::llround(cumulative/1000)));
        take(key,next-assigned);assigned=next;
    }
    take("frequency_unknown",budget-assigned);
    take("cluster",time("cluster_saved_ns"));
    load[role]+=remaining;
    return evidence;
}
} // namespace

Value frame_attribution(const SourceEntry& source,const ScopeDescriptor& scope,const ScopeEvidence& evidence,
        const ComparisonFrameWork& selected,const Value& finding,const analysis::CpuFrequencyDomains* domains,
        const ControlView& control,const ConstraintFactsSource* constraints,bool allow_work_observation) {
    const auto& store=*source.store;
    const auto& direct=get(scope.observation,"scope");
    const auto& meta=direct.null()?get(get(scope.observation,"metric"),"scope"):direct;
    // Duration selection owns the original callback. The observed renderer is
    // a wall-clock substitute only, never a new investigation or verdict.
    const auto& observed=get(meta,"rs_attribution_cycle");
    ComparisonFrameWork handoff;
    if(!selected.ready&&!observed.null()) {
        const I id=observed.at("thread_id").integer(),l=observed.at("start_ns").integer(),
                r=observed.at("end_ns").integer();
        const auto plan=analysis::plan_rs_handoff(store,scope.tid,scope.start_ns,scope.end_ns,
            {"linked",id,l,r,l,r});
        if(plan.status=="linked"||plan.status=="no_complete_post_and_wait") {
            auto ev=std::make_shared<ScopeEvidence>();
            ev->metadata["ranges"]=Array{observed};
            handoff.components.emplace_back();
            auto& render=handoff.components.back();
            render.thread_id=id;render.evidence=std::move(ev);
            Array intervals;
            for(const auto& range:plan.intervals)if(range.owner_tid==id)
                intervals.emplace_back(Object{{"thread_id",id},{"start_ns",range.start_ns},{"end_ns",range.end_ns}});
            handoff.responsibility=Object{{"ownership_intervals",std::move(intervals)},{"frame_association","rs_render_vsync"}};
            handoff.ready=true;
        }
    }
    const auto& joint=handoff.ready?handoff:selected;
    const auto& provenance=get(source.descriptor,"priority_semantics_provenance");
    const I direction=flag(get(provenance,"platform_conflict"))?0:
        analysis::priority_direction(source.descriptor.at("priority_semantics").text());
    Ledger book(store,direction,control,scope.tid);
    book.constraints=constraints;
    std::map<I,Participant> owners;
    const auto platform=get(source.descriptor,"analysis_platform").text();
    book.use_masks=platform!="aosp"&&platform!="android";
    const bool harmony=platform=="harmony"||platform=="openharmony"||platform=="ohos";
    const bool rs=get(joint.responsibility,"frame_association").text()=="rs_render_vsync"||
        get(meta,"frame_association").text()=="rs_render_vsync"||
        (store.thread_name(scope.tid)&&*store.thread_name(scope.tid)=="render_service");
    owners.try_emplace(scope.tid,scope.tid,evidence,finding,harmony,false,rs);
    if(joint.ready)for(const auto& c:joint.components) {
        const Value* child=nullptr;
        for(const auto& row:rows(get(finding,"frame_components")))
            if(get(row,"thread_id").integer()==c.thread_id)child=&get(row,"finding");
        for(const auto& row:rows(get(finding,"components")))
            if(get(row,"thread_id").integer()==c.thread_id)child=&row;
        static const Value absent;
        owners.try_emplace(c.thread_id,c.thread_id,*c.evidence,child?*child:absent,harmony,true,rs);
    }
    for(auto& [tid,p]:owners) {
        p.resolve(harmony,tid!=scope.tid,rs,meta,store);
        book.observations[tid]=&get(p.evidence.metadata,"runnable_observations");
        book.scenarios[tid]=&get(p.evidence.metadata,"scenario_evidence");
    }
    const auto own=[&](Participant& owner,const facts::State* state,I a,I b){
        const I us=b/1000-a/1000;
        if(!us)return;
        if(!state){
            book.groups["unresolved"]["missing"]+=us;
            book.trace_ranges.emplace_back(Array{"unresolved","missing",owner.tid,a/1000,b/1000});
        }
        else if(state->kind==1)owner.running.emplace_back(a,b);
        else if(state->kind==2)book.ready("supply",book.groups["supply"],owner.tid,*state,a,b,book.supply_threads);
        else if(state->kind==5) {
            book.trace_ranges.emplace_back(Array{"io","io",owner.tid,a/1000,b/1000});
            book.io[{"io",{owner.tid,0},owner.tid}].add(owner.tid,*state,us);
            owner.record_context(book,"io",a,b);
        }
        else if(state->kind==3||state->kind==4) {
            auto it=std::lower_bound(owner.locks.begin(),owner.locks.end(),a,
                [](const auto& span,I t){return span.end<=t;});
            for(;it!=owner.locks.end()&&it->start<b;++it) {
                const auto [l,r,index]=*it;
                if(a<l)wait(book,owner,a,l,nullptr,state->kind==4);
                wait(book,owner,std::max(a,l),std::min(b,r),&owner.markers[index],state->kind==4);
                a=std::min(b,r);
            }
            if(a<b)wait(book,owner,a,b,nullptr,state->kind==4);
        } else {
            book.groups["unresolved"]["unknown"]+=us;
            book.trace_ranges.emplace_back(Array{"unresolved","unknown",owner.tid,a/1000,b/1000});
        }
    };
    auto& main=owners.at(scope.tid);
    // Only the source extent bounds the observed part. A thread or a detail
    // window may have shorter coverage even when the capture is complete.
    I start=scope.start_ns,end=scope.end_ns;
    const I first=store.first,last=store.last;
    const I limit=last<=std::numeric_limits<I>::max()-1000?last+1000:last;
    if(first>=0&&last>=first) {
        start=std::clamp(first,scope.start_ns,scope.end_ns);
        end=std::clamp(limit,scope.start_ns,scope.end_ns);
    }
    visit_states(store,scope.tid,start,end,[&](const facts::State* state,I a,I b){
        book.poll();
        if(!joint.ready||!state||state->kind!=3){own(main,state,a,b);return;}
        const auto delegate=[&](I tid,I l,I r){
            if(tid==scope.tid||!owners.count(tid)||l>=r)return;
            if(a<l)own(main,state,a,l);
            visit_states(store,tid,l,r,[&](const facts::State* s,I x,I y){own(owners.at(tid),s,x,y);});
            a=r;
        };
        for(const auto& row:rows(get(joint.responsibility,"ownership_intervals")))
            delegate(get(row,"thread_id").integer(),std::max(a,get(row,"start_ns").integer()),
                std::min(b,get(row,"end_ns").integer()));
        const auto& wakes=store.wake_rows(scope.tid);
        auto w=std::lower_bound(wakes.begin(),wakes.end(),state->end(),[](const auto& x,I t){return x.stamp<t;});
        if(a<b&&w!=wakes.end()&&w->stamp==state->end()&&w->wait_line()==state->line())
            for(const auto& c:joint.components)if(c.thread_id==w->waker())
                for(const auto& r:rows(get(c.evidence->metadata,"ranges")))
                    delegate(c.thread_id,std::max(a,get(r,"start_ns").integer()),std::min(b,get(r,"end_ns").integer()));
        if(a<b)own(main,state,a,b);
    });
    const I threshold=start<end?scoped_impact_threshold(start,end,startup_impact(scope))/1000:0;
    Array functions,processors,occupants;
    Object sparse_work,load_remainders;
    Amounts stages,clusters,unexpanded_load,unscaled;
    for(auto& [tid,p]:owners) {
        const std::string role=tid==scope.tid?"main":"render";
        for(auto [a,b]:p.running)book.trace_ranges.emplace_back(Array{"load",role,tid,a/1000,b/1000});
        const auto initial=book.groups["load"][role];
        FunctionCompute work(0);
        const auto supply=split_running(domains,control,p.running,tid,role,
            book.groups["load"],book.groups["supply"],unscaled,book.trace_ranges,work,book.scenarios.at(tid));
        cluster_detail(get(p.evidence.metadata,"constraint_context"),supply,scope.start_ns,tid,role,
            get(supply,"cluster_saved_ns").integer()/1000,clusters,occupants,book.trace_ranges,&processors);
        LoadBalance balance;
        const I total=book.groups["load"][role]-initial;
        execution_detail(store,p,role,android_frame_platform(platform),work,total,threshold,functions,stages,unexpanded_load,control,balance);
        // A renderer may run beyond its handoff. Only the clipped sweep
        // measures coverage there, just as for a worker on a wake path.
        const auto& ev=p.evidence;
        I covered=0;
        if(!allow_work_observation||!observed_scheduler_scope(get(ev.metadata,"coverage"))||
           get(get(ev.metadata,"fact_family_status"),"function_calls").text()!="queried"||
           measured_running_coverage(ev,covered))balance.covered=-1;
        else if(balance.running==ev.states_ns[0])balance.covered=covered;
        auto& remainder=load_remainders[role];
        remainder=balance.remainder(total);
        if(!get(remainder,"root_cause_id").null()) {
            remainder["thread_id"]=tid;
            sparse_work[role]=remainder;
        }
    }
    std::stable_sort(functions.begin(),functions.end(),[](const Value& a,const Value& b){
        return a.at("load_us").integer()>b.at("load_us").integer();
    });
    const I frame_us=scope.end_ns/1000-scope.start_ns/1000;

    const bool classify_io=!rs&&!(store.thread_name(scope.tid)&&*store.thread_name(scope.tid)=="surfaceflinger");
    for(const auto& [key,io]:book.io)
        io.finish(std::get<0>(key)=="io"?book.groups["io"]:book.workers.at(key).parts,frame_us,classify_io);
    Array workers,switches,io_details,io_objects;
    for(const auto& owner:owners) {
        const auto id=owner.first;
        const auto at=book.io.find({"io",{id,0},id});
        if(at==book.io.end())continue;
        const auto& io=at->second;
        Value detail=Object{{"thread_id",id},{"role",id==scope.tid?"main":"render"},{"waits",io.count},
            {"longest_complete_us",io.longest}};
        if(classify_io) {
            detail["small_waits"]=io.small_count;
            detail["small_us"]=io.small;
            detail["frequent_small_io"]=io.frequent(frame_us);
        }
        io_details.push_back(std::move(detail));
        // Retain every measured file for the peer lookup, without copying
        // the interval lists or admitting unrelated file accesses.
        for(const auto& file:rows(get(get(owner.second.finding,"evidence"),"io_files")))
            io_objects.emplace_back(Object{{"thread_id",id},{"file",file.at("file")},
                {"file_identity_kind",file.at("file_identity_kind")},{"count",file.at("count")},
                {"impact_duration_ns",file.at("impact_duration_ns")},{"estimated",true}});
    }
    std::map<Instance,Worker> combined;
    Object entry_ranking;
    Array linked;
    Object context_us,interrupt_us;
    for(auto& [entry,values]:book.wait_context){
        Amounts coverage;
        for(auto& [id,ranges]:values)
            for(auto [l,r]:interval_union(std::move(ranges)))coverage[id]+=r/1000-l/1000;
        context_us[entry]=amounts(coverage);
    }
    for(const auto& [tid,p]:owners){
        linked.insert(linked.end(),p.linked.begin(),p.linked.end());
        const auto& summary=get(get(p.evidence.metadata,"resource_measurements"),"summary");
        if(const auto* irq=std::get_if<Object>(&get(summary,"interrupt_ns").data)){
            for(const auto& [vector,overlap]:*irq)if(overlap.integer()>=1000)
                interrupt_us[std::to_string(tid)+"/"+vector]=overlap.integer()/1000;
        }
    }
    Object wait_rows{{"sleep",Array{}},{"d",Array{}}},wait_titles;
    for(const auto& [tid,p]:owners)for(const auto& [id,title]:p.titles)wait_titles[id]=title;
    for(const auto& [owner,p]:owners)for(const auto& [index,tag]:p.tags) {
        if(tag.wait)wait_titles[tag.id]=tag.title;
        else if(p.wait_phases.count(index))wait_titles[tag.id+"_wait"]=tag.title+"阻塞等待";
    }
    std::map<Instance,Amounts> entries;
    const auto name=[&](I tid){const auto* n=store.thread_name(tid);return n?Value(*n):Value();};
    const auto blocker_reason=[](const std::string& worker,const std::string& thread,const std::string& part){
        Value reason=Object{{"status","supported"}};
        if(part=="load") {
            reason["mechanism"]="thread_high_load";
            reason["evidence_kind"]="observed_thread_running_without_specific_cause";
            reason["title"]=thread+"高负载";
        } else if(part=="active_sleep"||part=="wakeup_unobserved"||part=="priority_inversion")reason["mechanism"]=part;
        else if(part=="cpu_competition"||part=="idle_wait"||part=="affinity_wait"||part=="cpu_quota"||part=="ready_unknown")reason["mechanism"]="cpu_scheduling_delay";
        else if(part=="higher_capacity_busy")reason["mechanism"]="cpu_higher_capacity_occupied";
        else if(part=="migration_opportunity")reason["mechanism"]="cpu_not_migrated_to_higher_capacity";
        else if(part=="affinity_capacity")reason["mechanism"]="cpu_affinity_capacity_limit";
        else if(part=="lower_capacity")reason["mechanism"]="cpu_cluster_unresolved";
        else if(part=="frequency_ramp"||part=="frequency_unknown"||part=="power_limit"||
                part=="ipa_limit"||part=="thermal_limit"||part=="other_limit")reason["mechanism"]="cpu_supply";
        else if(part=="io_wait"||part=="long_io"||part=="other_short_io"||part=="frequent_small_io"||part=="unknown_length_io") {
            reason["mechanism"]="io_blocking";
            reason["io_detail"]=Object{{"thread_name",worker}};
        }
        return reason;
    };
    // Reuse the admitted exclusive Running fragments. Never expand the wait tree here.
    const auto split_worker=[&](I tid,const std::vector<Span>& running,Amounts& parts,Array& occupied,LoadBalance& balance)->Array {
        if(running.empty())return {};
        FunctionCompute work(0);
        const auto supply=split_running(domains,control,running,tid,"load",parts,parts,unscaled,book.trace_ranges,work);
        auto functions=worker_functions(store,tid,running,work,parts.at("load"),threshold,platform,rs,control,balance);
        const auto cluster=parts.extract("cluster");
        if(!cluster||!cluster.mapped())return functions;
        if(!book.use_masks||!constraints||store.next_info.rows(tid).empty()) {
            parts["lower_capacity"]+=cluster.mapped();
            return functions;
        }
        std::vector<ThreadRange> spans;
        spans.reserve(running.size());
        for(auto [l,r]:running)spans.push_back({tid,l,r});
        const auto context=constraints->query(tid,spans,scope.start_ns,supply,control,true);
        cluster_detail(context,supply,scope.start_ns,tid,"blocker",cluster.mapped(),parts,occupied,book.trace_ranges);
        return functions;
    };
    Array lock_groups;
    for(auto& [identity,account]:book.locks) {
        if(!account.duration)continue;
        const auto& [waiter,kind,key]=identity;
        Amounts parts;
        Value leader;
        I highest=0;
        Array lock_occupants;
        for(auto& [instance,w]:account.workers) {
            LoadBalance balance;
            auto work=split_worker(instance.first,w.running,w.parts,lock_occupants,balance);
            auto& combined_parts=book.workers.at({"lock",instance,waiter}).parts;
            for(const auto& [part,t]:w.parts)combined_parts[part]+=t;
            // The entry-wide IO classifier already charged the worker above.
            if(w.io)w.parts["io_wait"]=w.io;
            I peak=0;
            std::string mechanism;
            for(const auto& [part,t]:w.parts) {
                parts[part]+=t;
                if(t>peak&&part!="unexpanded"&&part!="unresolved"&&part!="truncated"){
                    peak=t;
                    mechanism=part;
                }
            }
            const I contribution=total(w.parts);
            if(contribution<=highest)continue;
            highest=contribution;
            const auto worker=grouping::canonical_thread(name(instance.first).text());
            const auto thread=worker+(worker.size()>=6&&worker.substr(worker.size()-6)=="线程"?"":"线程");
            const auto cause=grouping::display_title(blocker_reason(worker,thread,mechanism));
            leader=Object{{"thread_id",instance.first},{"incarnation",instance.second},
                {"thread_name",name(instance.first)},{"contribution_us",contribution},
                {"mechanism",mechanism},{"mechanism_us",peak}};
            if(!work.empty()) {
                leader["process_name"]=thread_identity(store,instance.first,w.running.front().first).at("process_name");
                leader["functions"]=std::move(work);
                leader["load_remainders"]=Object{{"blocker",balance.remainder(w.parts.at("load"))}};
                worker_details(leader,false);
            }
            if(mechanism=="priority_inversion")
                leader["priority_pairs"]=w.inversion.rows(scope.tid,instance.first);
            if(auto it=w.ready_threads.find(mechanism);it!=w.ready_threads.end())leader["ready_threads"]=it->second;
            if(!worker.empty()&&cause!="原因待确认")
                leader["title"]=(mechanism=="load"||mechanism=="io_wait")?cause:grouping::conclusion_display_text(thread+cause,mechanism);
        }
        const auto residual=account.duration-total(parts);
        if(residual)parts["unexpanded"]+=residual;
        lock_groups.emplace_back(Object{{"lock_group",Array{kind,key}},{"title",grouping::conclusion_display_text(lock_title(kind,key),"lock")},
            {"thread_id",waiter},{"role",waiter==scope.tid?"main":"render"},
            {"duration_us",account.duration},{"parts_us",amounts(parts)},{"leader",std::move(leader)},
            {"intervals_us",std::move(account.intervals)}});
        if(!lock_occupants.empty())lock_groups.back()["occupant_groups"]=std::move(lock_occupants);
    }
    // Establish membership while the ledger still contains only wake
    // relationships. One group can have different members for each cause.
    std::map<std::tuple<std::string,I,I,I,bool,std::string>,Worker*> businesses;
    for(auto& [key,w]:book.workers) {
        const auto& [entry,instance,waiter]=key;
        if(entry=="lock"||w.exclusive.empty())continue;
        const auto* pid=store.process_id(instance.first);
        if(!pid||*pid<=0)continue;
        auto& business=w.business;
        business=worker_business(name(instance.first).text());
        if(business.id.empty())continue;
        const auto life=incarnation(store,*pid,w.responsibility.front().first);
        auto [it,first]=businesses.emplace(std::make_tuple(entry,waiter,*pid,life,
            business.kind==WorkerBusiness::Role,business.id),&w);
        if(first)business.local=I(businesses.size());
        else {
            auto& peer=it->second->business;
            business.local=peer.local;
            business.grouped=peer.grouped=true;
        }
    }
    std::map<std::tuple<std::string,I,I,std::string,std::string>,std::size_t> pool_rows;
    for(auto& [key,w]:book.workers) {
        const auto& [entry,instance,waiter]=key;
        const I tid=instance.first;
        Array worker_occupants;
        LoadBalance balance;
        auto work=split_worker(tid,w.running,w.parts,worker_occupants,balance);
        for(const auto& [part,t]:w.parts)book.groups[entry]["blocker_"+part]+=t;
        const I stamp=w.responsibility.front().first;
        I responsibility=0,delegated=0,exclusive=0;
        const auto intervals=[](std::vector<Span>& input,I& sum) {
            Array result;
            for(auto [l,r]:interval_union(std::move(input))) {
                sum+=r/1000-l/1000;
                result.emplace_back(Array{l/1000,r/1000});
            }
            return result;
        };
        const auto links=owners.at(waiter).lifecycle(tid,w.exclusive,entry=="lock");
        auto spans=intervals(w.exclusive,exclusive);
        auto obligation=intervals(w.responsibility,responsibility);
        auto transfers=intervals(w.delegated,delegated);
        I peak=0;std::string mechanism;
        for(const auto& [k,t]:w.parts)
            if(k!="unexpanded"&&k!="unresolved"&&k!="truncated"&&t>peak){peak=t;mechanism=k;}
        if(entry_ranking[entry].null())entry_ranking[entry]=Array{};
        entry_ranking[entry].items().emplace_back(Object{{"waiting_thread_id",waiter},{"thread_id",tid},{"thread_name",name(tid)},
            {"incarnation",instance.second},{"exclusive_us",total(w.parts)},{"depth",w.depth},
            {"identity",thread_identity(store,tid,stamp)},{"responsibility_us",responsibility},
            {"delegated_us",delegated},{"unassigned_us",responsibility-delegated-exclusive},
            {"responsibility_intervals_us",std::move(obligation)},{"delegated_intervals_us",std::move(transfers)},
            {"contexts_us",amounts(w.contexts)},{"states_us",amounts(w.states)},{"parts_us",amounts(w.parts)},{"mechanism",mechanism},
            {"intervals_us",std::move(spans)},{"episodes",I(w.episodes.size())}});
        if(!links.empty())entry_ranking[entry].items().back()["lifecycle"]=links;
        if(entry!="lock") {
            auto& blocker=entry_ranking[entry].items().back();
            const auto worker=name(tid).text(),subject=name(waiter).text();
            const auto family=grouping::canonical_thread(worker);
            std::string pool;
            if(family=="binder"||family=="HwBinder") {
                const auto* pid=store.process_id(tid);
                if(pid&&*pid>0)pool=(family=="binder"?"Binder PID":"HwBinder PID")+std::to_string(*pid);
            } else if(family=="OS_IPC")pool="OS_IPC TID"+std::to_string(tid);
            const auto& business=w.business;
            const auto display_worker=business.kind==WorkerBusiness::Numbered?business.id:business.local?worker:
                pool.empty()?grouping::conclusion_display_text(family,"sleep_dependency"):pool;
            // Ordinary names acquire a pool only when another instance shares the same waiter and process.
            if(business.local&&(business.kind!=WorkerBusiness::Exact||business.grouped))
                pool=business.kind==WorkerBusiness::Role?"business:"+business.id:business.id;
            const auto display_waiter=grouping::conclusion_display_text(grouping::canonical_thread(subject),"sleep_dependency");
            if(display_worker!=worker)blocker["display_thread_name"]=display_worker;
            if(display_waiter!=subject)blocker["display_waiter"]=display_waiter;
            Amounts mechanisms;
            for(const auto& [part,t]:w.parts) {
                const bool io=part=="long_io"||part=="other_short_io"||part=="frequent_small_io"||part=="unknown_length_io";
                // Only exclusive intervals reached via an unambiguous wake path enter w.parts.
                // The worker's own cause may be missing even when the parent's wait is measured.
                const bool relation=entry=="sleep"&&(part=="unresolved"||part=="unexpanded"||part=="truncated"||part=="d");
                mechanisms[relation?"relation_only":io?"io_wait":part]+=t;
            }
            for(const auto& [part,t]:mechanisms)if(t) {
                auto row=thread_identity(store,tid,stamp);
                row["role"]=waiter==scope.tid?"main":"render";
                row["waiting_thread_id"]=waiter;
                row["waiter"]=name(waiter);
                if(business.local&&business.kind==WorkerBusiness::Role) {
                    row["worker_business"]=business.title;
                    row["first_contribution_ns"]=stamp;
                    if(business.grouped)row["business_grouped"]=true;
                }
                if(display_worker!=worker)row["display_thread_name"]=display_worker;
                if(display_waiter!=subject)row["display_waiter"]=display_waiter;
                if(entry=="sleep"&&(pool.empty()||(business.local&&!business.grouped))&&(part=="relation_only"||part=="wakeup_unobserved"||part=="active_sleep")) {
                    // Keep the original uniquely bound call, never a frame wrapper or another worker's subject.
                    for(const auto& cause:rows(get(owners.at(waiter).finding,"hypotheses"))) {
                        const auto& detail=get(cause,"sleep_detail");
                        const auto& bound=get(detail,"blocked_subject");
                        if(get(detail,"blocker_thread_id").integer()!=tid||get(bound,"thread_id").integer()!=waiter||
                           get(bound,"binding_status").text()!="observed_unique")continue;
                        const auto call=get(bound,"name").text();
                        if(!frame_execution_envelope(call))row["display_waiter"]=call;
                        break;
                    }
                }
                row["part"]="blocker_"+part;
                Array enclosing_calls;
                for(const auto& [marker,starts]:w.wait_objects) {
                    const auto object=load_object(marker,android_frame_platform(platform),{},{});
                    if(!object.empty()||hitrace_name(marker).substr(0,11)=="WaitForGcTo")
                        enclosing_calls.emplace_back(Object{{"name",marker},{"evidence_object",object},{"calls",I(starts.size())}});
                }
                if(!enclosing_calls.empty())row["wait_objects"]=std::move(enclosing_calls);
                if(rs&&harmony&&part=="load"&&name(tid).text().find("RSUniRender")==0) {
                    auto draws=worker_draws(store,tid,w.running,control);
                    if(!draws.empty())row["surface_draws"]=std::move(draws);
                }
                if(part=="priority_inversion")row["priority_pairs"]=w.inversion.rows(scope.tid,tid);
                if(auto it=w.ready_threads.find(part);it!=w.ready_threads.end())row["ready_threads"]=it->second;
                if(part=="higher_capacity_busy"&&!worker_occupants.empty())
                    row["occupant_groups"]=std::move(worker_occupants);
                row["impact_us"]=t;
                row["exclusive_us"]=exclusive;
                row["episodes"]=I(w.episodes.size());
                row["responsibility_us"]=responsibility;
                if(!links.empty())row["lifecycle"]=links;
                row["delegated_us"]=delegated;
                if(part=="load") {
                    row["functions"]=std::move(work);
                    row["load_remainders"]=Object{{"blocker",balance.remainder(t)}};
                    if(!pool.empty()) {
                        row["work_running_ns"]=balance.running;
                        row["work_covered_ns"]=balance.covered;
                    }
                }
                if(part=="io_wait") {
                    const auto& owner=owners.at(waiter).finding;
                    const auto& investigation=get(owner,entry=="d"?"d_wakeup_investigation":"sleep_investigation");
                    const auto& top=get(investigation,"top_blocker");
                    const Value* saved=nullptr;
                    if(get(top,"thread_id").integer()==tid)saved=&get(top,"result");
                    else for(const auto& candidate:rows(get(investigation,"blocker_ranking")))
                        if(get(candidate,"thread_id").integer()==tid){saved=&get(candidate,"result");break;}
                    if(saved&&!saved->null()&&get(*saved,"thread_id").integer()==tid&&
                       incarnation(store,tid,get(*saved,"start_ns").integer())==instance.second) {
                        const auto& files=get(get(*saved,"evidence"),"io_files");
                        if(!rows(files).empty()) {
                            row["io_objects"]=files;
                            // Both sides of a worker comparison live on the same frame card.
                            for(auto& file:row["io_objects"].items())file["source_id"]=get(source.descriptor,"source_id");
                        }
                    }
                }
                auto& records=wait_rows[entry].items();
                if(!pool.empty()) {
                    row["worker_key"]=pool;
                    const auto [pos,first]=pool_rows.emplace(std::make_tuple(entry,waiter,business.local,pool,part),records.size());
                    if(!first) {
                        auto& sum=records[pos->second];
                        if(get(sum,"members").null()) {
                            Value member=sum;
                            sum["members"]=Array{std::move(member)};
                        }
                        for(auto field:{"impact_us","exclusive_us","episodes","responsibility_us","delegated_us"})
                            sum[field]=sum.at(field).integer()+row.at(field).integer();
                        for(auto field:{"io_objects","occupant_groups","priority_pairs","surface_draws","lifecycle","ready_threads","wait_objects"}) {
                            const auto& extra=rows(get(row,field));
                            if(extra.empty())continue;
                            if(get(sum,field).null())sum[field]=Array{};
                            auto& all=sum[field].items();
                            all.insert(all.end(),extra.begin(),extra.end());
                        }
                        sum["members"].items().push_back(std::move(row));
                        continue;
                    }
                    if(business.kind==WorkerBusiness::Numbered)row["members"]=Array{row};
                }
                records.push_back(std::move(row));
            }
        }
        if(!exclusive)continue;
        auto& combined_worker=combined[instance];
        combined_worker.depth=combined_worker.depth?std::min(combined_worker.depth,w.depth):w.depth;
        combined_worker.episodes.insert(w.episodes.begin(),w.episodes.end());
        for(const auto& [part,t]:w.parts)combined_worker.parts[part]+=t;
        entries[instance][entry]+=total(w.parts);
    }
    for(const auto& [instance,w]:combined) {
        const I tid=instance.first;
        workers.emplace_back(Object{{"entries_us",amounts(entries.at(instance))},{"incarnation",instance.second},{"thread_id",tid},{"thread_name",name(tid)},
            {"exclusive_us",total(w.parts)},{"depth",w.depth},{"episodes",I(w.episodes.size())},{"parts_us",amounts(w.parts)}});
    }
    const auto rank=[](const Value& a,const Value& b){
        for(const auto* key:{"exclusive_us","depth","thread_id"}) {
            const I x=a.at(key).integer(),y=b.at(key).integer();
            if(x!=y)return key==std::string("exclusive_us")?x>y:x<y;
        }
        return false;
    };
    std::stable_sort(workers.begin(),workers.end(),rank);
    for(auto& item:entry_ranking)std::stable_sort(item.second.items().begin(),item.second.items().end(),rank);
    for(const auto& [key,t]:book.switches) {
        const auto& [entry,tid,next]=key;
        switches.emplace_back(Object{{"entry",entry},{"thread_id",tid},{"successor_tid",next},
            {"successor_name",name(next)},{"subsequent_wait_us",t.first-t.second},{"ready_us",t.first},{"direct_overlap_us",t.second}});
    }
    Object totals,parts;
    for(const auto* group:{"load","supply","sleep","lock","d","io","unresolved"}) {
        totals[group]=total(book.groups[group]);parts[group]=amounts(book.groups[group]);
    }
    Array reference;
    const auto& source_supply=get(evidence.metadata,"frequency_supply");
    for(const auto& domain:rows(get(source_supply,"domains"))) {
        const auto& ids=rows(get(domain,"cpus"));
        double scale=1;
        if(!ids.empty())for(const auto& cluster:rows(get(source_supply,"compute_clusters")))
            for(const auto& cpu:rows(get(cluster,"cpus")))if(cpu.integer()==ids.front().integer())
                scale=numeric(get(cluster,"compute_scale"));
        reference.emplace_back(Object{{"frequency",get(domain,"reference_frequency")},
            {"kind",get(domain,"reference_kind")},{"scale",scale}});
    }
    const auto& investigation=get(finding,"sleep_investigation");
    // Preserve the paths for eligible single-frame rows, including individual
    // members of pooled workers. The report selects the final displayed ranks.
    // Distinct relationships can have the same visible name. Disambiguate
    // only those collisions in the single-frame and new-frame summaries.
    // A trace-local TID must never become a comparison identity.
    for(auto& [entry,records]:wait_rows) {
        using Key=std::tuple<std::string,std::string,std::string,std::string>;
        std::map<Key,Value*> first;
        for(auto& row:records.items()) {
            const auto id=get(row,"worker_key").null()?get(row,"thread_name").text():row.at("worker_key").text();
            const Key key{row.at("role").text(),get(row,"process_name").text(),id,row.at("part").text()};
            auto [it,unique]=first.emplace(key,&row);
            if(unique)continue;
            for(auto* peer:{it->second,&row})
                (*peer)["single_worker_key"]=id+"@"+std::to_string(peer->at("thread_id").integer())+
                    "/"+std::to_string(peer->at("incarnation").integer());
        }
    }
    std::set<Branch> preview_workers;
    for(auto& group:wait_rows)for(auto& row:group.second.items()) {
        if(!get(row,"functions").null()) {
            if(!get(row,"members").null())pool_work(row,threshold);
            worker_details(row,false);
        }
        worker_issue_details(row,&row,nullptr,false);
        if(row.at("impact_us").integer()<threshold)continue;
        const auto add=[&](const Value& peer) {
            preview_workers.emplace(group.first,Instance{peer.at("thread_id").integer(),peer.at("incarnation").integer()},
                peer.at("waiting_thread_id").integer());
        };
        const auto& members=rows(get(row,"members"));
        if(members.empty())add(row);else for(const auto& peer:members)add(peer);
    }
    for(const auto& lock:lock_groups) {
        const auto& leader=lock.at("leader");
        if(!leader.null()&&lock.at("duration_us").integer()>=threshold)
            preview_workers.emplace("lock",Instance{leader.at("thread_id").integer(),leader.at("incarnation").integer()},
                lock.at("thread_id").integer());
    }
    for(auto& [entry,ranked]:entry_ranking)for(auto& peer:ranked.items()) {
        const Branch key{entry,{peer.at("thread_id").integer(),peer.at("incarnation").integer()},
            peer.at("waiting_thread_id").integer()};
        if(!preview_workers.count(key))continue;
        Array paths;
        for(const auto& route:book.workers.at(key).wake_paths) {
            Array path{route.start,route.end};
            for(const auto* edge:route.edges) {
                const auto& lines=edge->at("source_lines").items();
                path.emplace_back(Array{edge->at("wakee_tid"),edge->at("waker_tid"),lines[0],lines[1]});
            }
            paths.emplace_back(std::move(path));
        }
        peer["wake_paths"]=std::move(paths);
    }
    Array admitted;
    for(const auto& h:rows(get(finding,"hypotheses"))) {
        const auto mechanism=get(h,"mechanism").text();
        const std::string root=mechanism=="function_load"||mechanism=="thread_high_load"?"load":
            mechanism=="lock_contention"?"lock":mechanism=="io_blocking"?"io":
            mechanism=="sleep_dependency"||mechanism=="priority_inversion"||mechanism=="gc_completion_wait"?"sleep":
            mechanism=="cpu_supply"||mechanism=="priority_insufficiency"||mechanism=="cpu_scheduling_delay"||
            mechanism=="interrupt_pressure"?"supply":"";
        if(!root.empty())admitted.emplace_back(Object{{"group",root},{"mechanism",mechanism},
            {"function",get(h,"function")},{"root_cause_id",get(h,"root_cause_id")}});
    }
    // Use the same display projection as the original verdicts. Only the
    // displayed leaders need names; the accounting keys stay language neutral.
    Object titles;
    int displayed=0;
    for(auto& fn:functions) {
        if(flag(get(fn,"frame_entry")))continue;
        if(fn.at("load_us").integer()<=0)break;
        if(get(fn,"specialty").null())fn["display_title"]=grouping::display_title(Object{{"mechanism","function_load"},{"function",fn.at("raw_name")}});
        if(!displayed)titles["load"]=fn.at("display_title");
        if(++displayed==5)break;
    }
    if(io_details.size()==1) {
        const auto tid=io_details.front().at("thread_id").integer();
        titles["io"]=grouping::display_title(Object{{"mechanism","io_blocking"},
            {"io_detail",Object{{"thread_id",tid},{"thread_name",name(tid)}}}});
    }
    for(const auto& [entry,ranked]:entry_ranking) {
        const auto& first=ranked.items().front();
        if(!first.at("exclusive_us").integer())continue;
        const auto worker=entry=="lock"?grouping::canonical_thread(first.at("thread_name").text()):
            grouping::blocker_thread(first.at("thread_name").text());
        if(worker.empty())continue;
        const auto thread=worker+(worker.size()>=6&&worker.substr(worker.size()-6)=="线程"?"":"线程");
        auto reason=blocker_reason(worker,thread,first.at("mechanism").text());
        const auto& contexts=std::get<Object>(first.at("contexts_us").data);
        const auto context=contexts.size()==1?contexts.begin()->first:std::string();
        if(entry=="lock") {
            std::string title="锁竞争";
            auto cause=grouping::display_title(reason);
            const auto& part=first.at("mechanism").text();
            if(cause!="原因待确认")title+="，"+((part=="load"||part=="io_wait"||part.find("_io")!=std::string::npos)?cause:thread+cause);
            titles[entry]=std::move(title);
        } else {
            Object subject{{"kind","function"},{"name",context}};
            if(context.empty()&&owners.size()==1)subject=Object{{"kind","thread"},{"name",name(scope.tid)}};
            titles[entry]=grouping::display_title(Object{{"mechanism","sleep_dependency"},
                {"sleep_detail",Object{{"blocked_subject",std::move(subject)},{"blocker_thread_name",worker},
                    {"root_cause",std::move(reason)}}}});
        }
    }
    const I pending=book.groups["d"]["unexpanded"]+book.groups["sleep"]["unexpanded"]+book.groups["lock"]["unexpanded"];
    Value ledger=Object{{"schema","frame-attribution/1"},{"revision",5},{"observation_id",get(scope.observation,"observation_id")},{"domain",rs?"rs":"ui"},
        {"impact_threshold_us",threshold},{"admitted",std::move(admitted)},{"display_titles",std::move(titles)},
        {"source_id",get(source.descriptor,"source_id")},{"platform",get(source.descriptor,"analysis_platform")},
        {"window_basis",get(meta,"analysis_window_basis")},{"compute_reference",std::move(reference)},
        {"priority_direction",book.direction},{"priority_source",provenance},{"functions",std::move(functions)},{"stages_us",amounts(stages)},
        {"cluster_us",amounts(clusters)},{"processors",std::move(processors)},{"occupant_groups",std::move(occupants)},
        {"sparse_work",std::move(sparse_work)},{"load_remainders",std::move(load_remainders)},
        {"lock_groups",std::move(lock_groups)},
        {"wait_rows",std::move(wait_rows)},{"wait_titles",std::move(wait_titles)},
        {"linked_stages",std::move(linked)},{"wait_context_us",std::move(context_us)},{"interrupt_overlap_us",std::move(interrupt_us)},
        {"entry_blockers",std::move(entry_ranking)},{"waits",std::move(book.waits)},
        {"trace_ranges_us",std::move(book.trace_ranges)},
        {"scheduler",std::move(book.scheduler)},{"unexpanded_us",pending},{"unexpanded_segments",book.skipped},
        {"main_short_sleep_count",get(investigation,"skipped_short_sleep_count")},
        {"dependency_status",get(investigation,"status")},{"remaining_nodes",get(finding,"dependency_remaining_nodes")},{"duration_us",frame_us},
        {"totals_us",std::move(totals)},{"breakdown_us",std::move(parts)},{"blockers",std::move(workers)},
        {"io_details",std::move(io_details)},{"preemptors",std::move(switches)},{"priority_boundary_uncertain_us",book.crossing},
        {"truncated_segments",book.truncated},{"joint",joint.ready},{"observed_renderer",observed}};
    Object ready_threads;
    for(auto& [part,episodes]:book.supply_threads)ready_threads.emplace(part,std::move(episodes));
    if(!ready_threads.empty())ledger["ready_threads"]=std::move(ready_threads);
    if(!io_objects.empty())ledger["io_objects"]=std::move(io_objects);
    if(start!=scope.start_ns||end!=scope.end_ns) {
        const I before=start-scope.start_ns,after=scope.end_ns-end;
        const I head_us=start/1000-scope.start_ns/1000,tail_us=scope.end_ns/1000-end/1000;
        std::ostringstream detail;
        detail<<std::fixed<<std::setprecision(3);
        auto& ranges=ledger["trace_ranges_us"].items();
        if(before) {
            detail<<"帧头缺失 "<<before/1e6<<" ms";
            ranges.emplace_back(Array{"trace_truncated","missing",scope.tid,scope.start_ns/1000,start/1000});
        }
        if(after) {
            detail<<(before?"，":"")<<"帧尾缺失 "<<after/1e6<<" ms";
            ranges.emplace_back(Array{"trace_truncated","missing",scope.tid,end/1000,scope.end_ns/1000});
        }
        detail<<"。缺失时段无法归因，其余结论仅依据采集到的记录。";
        ledger["totals_us"]["trace_truncated"]=head_us+tail_us;
        ledger["breakdown_us"]["trace_truncated"]=Object{{"before",head_us},{"after",tail_us}};
        ledger["trace_truncation"]=Object{{"trace_start_ns",first},{"trace_end_ns",limit},
            {"missing_before_ns",before},{"missing_after_ns",after},{"impact_duration_ns",before+after},
            {"root_cause","Trace 截断"},{"root_cause_id","trace_truncated"},
            {"status","insufficient"},{"causal_claim",false},{"evidence",detail.str()}};
    }
    if(!unexpanded_load.empty())ledger["unexpanded_load_us"]=amounts(unexpanded_load);
    if(!unscaled.empty())ledger["unscaled_running_us"]=amounts(unscaled);
    return ledger;
}

namespace {
bool missing_schedule(const Value& side) {
    return get(get(side.at("breakdown_us"),"unresolved"),"missing").integer()!=0;
}
Array compare_work(const Value& target,const Value& baseline,I threshold,Object& remainders) {
    std::map<WorkKey,std::pair<const Value*,const Value*>> by_path;
    const auto balance=[](const Value& side,const std::string& role)->const Value& {
        return get(get(side,"load_remainders"),role.c_str());
    };
    // Start from both absolute totals. Subtract only comparable work, even
    // when improvements offset increases or the net parent delta is zero.
    for(const auto* side:{&target,&baseline}) {
        const auto* roles=std::get_if<Object>(&get(*side,"load_remainders").data);
        if(!roles)continue;
        for(const auto& [role,item]:*roles) {
            auto& change=remainders[role];
            if(change.null())change=Object{{"target_us",I(0)},{"baseline_us",I(0)}};
            change[side==&target?"target_us":"baseline_us"]=item.at("total_us");
        }
    }
    for(const auto* frame:{&target,&baseline})for(const auto& row:rows(get(*frame,"functions"))) {
        auto& pair=by_path[work_key(row)];
        (frame==&target?pair.first:pair.second)=&row;
    }
    // Only a wholly one-sided wait carries a zero accounting operand.
    // A measured peer with no calls is missing evidence, not a zero cost.
    // Older ledgers know only the whole-frame unexpanded time.
    const auto covered=[](const Value& side,const std::string& role){
        if(role=="blocker")return side.null()||!rows(get(side,"functions")).empty();
        const auto& by_role=get(side,"unexpanded_load_us");
        const auto& missing=by_role.null()?get(side.at("stages_us"),"unexpanded"):get(by_role,role.c_str());
        return !missing_schedule(side)&&!missing.integer();
    };
    Array result;
    for(const auto& [key,pair]:by_path) {
        const auto [row,ref]=pair;
        const auto& [role,stage,name,path]=key;
        if((!ref&&!covered(baseline,role))||(!row&&!covered(target,role)))continue;
        const I x=row?row->at("load_us").integer():0,y=ref?ref->at("load_us").integer():0;
        if(auto pos=remainders.find(role);pos!=remainders.end()) {
            auto& rest=pos->second;
            rest["target_us"]=rest.at("target_us").integer()-x;
            rest["baseline_us"]=rest.at("baseline_us").integer()-y;
        }
        const I n=row?row->at("calls").integer():0,m=ref?ref->at("calls").integer():0;
        Value diff=Object{{"role",role},{"stage",stage},{"name",name},{"path",path},
            {"target_us",x},{"baseline_us",y},{"delta_us",x-y},{"target_calls",n},{"baseline_calls",m}};
        const auto& exemplar=row?*row:*ref;
        if(flag(get(exemplar,"work_wrapper")))diff["work_wrapper"]=true;
        if(role=="blocker") {
            diff["raw_name"]=exemplar.at("raw_name");
            for(const char* field:{"running_us","unscaled_running_us"}) {
                diff[std::string("target_")+field]=row?get(*row,field).integer():0;
                diff[std::string("baseline_")+field]=ref?get(*ref,field).integer():0;
            }
        }
        if(!get(exemplar,"load_label").null())diff["load_label"]=exemplar.at("load_label");
        if(flag(get(exemplar,"frame_entry")))diff["frame_entry"]=true;
        for(const char* field:{"trace_points_us","surface_draws","condition_evidence","build_items","load_members","object_members","stage_load_us"}) {
            if(row&&!get(*row,field).null())diff[std::string("target_")+field]=row->at(field);
            if(ref&&!get(*ref,field).null())diff[std::string("baseline_")+field]=ref->at(field);
        }
        if(!get(exemplar,"specialty").null()) {
            diff["specialty"]=exemplar.at("specialty");
            diff["display_title"]=exemplar.at("display_title");
        }
        if(!get(exemplar,"load_family").null()) {
            for(const auto* field:{"load_family","family_title"})diff[field]=exemplar.at(field);
            const Value absent;
            rank_load_members(diff,row?*row:absent,ref?*ref:absent,threshold,true);
        }
        if(!row||!ref)diff["observed_side"]=row?"target":"baseline";
        else if(n&&m&&!row->at("clipped_calls").integer()&&!ref->at("clipped_calls").integer()) {
            const I count=std::llround((n-m)*.5*(double(x)/n+double(y)/m));
            diff["count_delta_us"]=count;diff["mean_delta_us"]=x-y-count;
        } else diff["clipped"]=true;
        result.push_back(std::move(diff));
    }
    std::stable_sort(result.begin(),result.end(),[](const auto& x,const auto& y){
        return std::abs(x.at("delta_us").integer())>std::abs(y.at("delta_us").integer());
    });
    for(auto& [role,rest]:remainders) {
        const auto& observed=balance(target,role);
        const I current=rest.at("target_us").integer(),prior=rest.at("baseline_us").integer();
        rest["delta_us"]=current-prior;
        // Unpaired named calls stay in the accounting balance. They are
        // not evidence that unmarked execution increased.
        if(!get(observed,"root_cause_id").null()&&current==observed.at("load_us").integer()&&
           prior==get(balance(baseline,role),"load_us").integer()) {
            rest["root_cause_id"]=observed.at("root_cause_id");
            rest["title"]=observed.at("title");
        }
    }
    int increases=0,decreases=0;
    for(auto& change:result) {
        if(flag(get(change,"frame_entry")))continue;
        const I delta=change.at("delta_us").integer();
        if(!delta)break;
        auto& count=delta>0?increases:decreases;
        if(count>=5)continue;
        ++count;
        const auto& pair=by_path.at({change.at("role").text(),change.at("stage").text(),change.at("name").text(),change.at("path").text()});
        const auto* raw=pair.first?pair.first:pair.second;
        if(get(change,"specialty").null())change["display_title"]=grouping::display_title(Object{{"mechanism","function_load"},{"function",get(*raw,"raw_name")}});
        if(increases==5&&decreases==5)break;
    }
    return result;
}
bool comparable_compute(const Value& target,const Value& baseline) {
    // Each side already normalized its load against its own reference frequency.
    const auto compute_basis=[](const Value& side) {
        std::set<std::pair<std::string,double>> result;
        for(const auto& row:rows(get(side,"compute_reference")))
            result.emplace(row.at("kind").text(),numeric(row.at("scale")));
        return result;
    };
    const auto complete=[](const Value& side) {
        const auto& unknown=get(side.at("breakdown_us"),"unresolved");
        return !get(unknown,"running_unscaled").integer();
    };
    return complete(target)&&complete(baseline)&&compute_basis(target)==compute_basis(baseline);
}
bool incomplete_wait(const Value& side,const char* group) {
    const auto& parts=side.at("breakdown_us").at(group);
    for(const char* key:{"unexpanded","truncated","unresolved","cycle","ambiguous","blocker_unexpanded",
            "blocker_truncated","blocker_unresolved","blocker_wakeup_unobserved","blocker_running_unscaled"})
        if(get(parts,key).integer())return true;
    return false;
}
// Match external threads only when the process, role and observed task context
// identify a unique candidate on both sides. Never join on a trace-local TID.
Array compare_blockers(const Value& target,const Value& baseline) {
    using Key=std::tuple<std::string,std::string,std::string>;
    const auto index=[](const Value& side,const char* group) {
        std::map<Key,const Value*> result;
        for(const auto& w:rows(get(get(side,"entry_blockers"),group))) {
            const auto process=get(get(w,"identity"),"process_name").text();
            const auto name=get(w,"thread_name").text();
            const auto& contexts=std::get<Object>(w.at("contexts_us").data);
            if(process.empty()||name.empty()||contexts.size()!=1)continue;
            const auto& marker=contexts.begin()->first;
            const Key key{process,name,semantic_name(marker)};
            if(!result.emplace(key,&w).second)result[key]=nullptr;
        }
        return result;
    };
    Array changes;
    for(const char* group:{"sleep","lock","d"}) {
        if(incomplete_wait(target,group)||incomplete_wait(baseline,group))continue;
        const auto t=index(target,group),b=index(baseline,group);
        for(const auto& [key,r]:t) {
            const auto it=b.find(key);if(!r||it==b.end()||!it->second)continue;
            changes.emplace_back(Object{{"group",group},{"thread_name",std::get<1>(key)},{"context",std::get<2>(key)},
                {"target_us",r->at("exclusive_us")},{"baseline_us",it->second->at("exclusive_us")},
                {"target_tid",r->at("thread_id")},{"baseline_tid",it->second->at("thread_id")},
                {"delta_us",r->at("exclusive_us").integer()-it->second->at("exclusive_us").integer()}});
        }
    }
    return changes;
}

// Compare observed role aggregates only. IDs identify evidence within one trace.
Array compare_preemptors(const Value& target,const Value& baseline) {
    using Key=std::tuple<std::string,std::string,std::string,std::string,std::string>;
    struct Observed {
        I direct=0,ready=0;
        const Value* first=nullptr;
        bool ambiguous=false;
    };
    const auto index=[](const Value& frame) {
        std::map<Key,Observed> result;
        for(const auto& row:rows(get(frame,"scheduler"))) {
            if(get(row,"reason").text()!="preempted")continue;
            const auto& next=get(row,"successor");
            if(next.null())continue;
            auto process=get(row,"process_name").text(),name=get(row,"thread_name").text();
            auto peer=get(next,"process_name").text(),role=get(next,"thread_name").text();
            if(process.empty()||name.empty()||peer.empty()||role.empty())continue;
            auto& item=result[{row.at("entry").text(),process,name,peer,role}];
            if(!item.first)item.first=&row;
            for(const auto* field:{"thread_id","incarnation"})
                if(row.at(field).integer()!=item.first->at(field).integer()||
                   next.at(field).integer()!=item.first->at("successor").at(field).integer())item.ambiguous=true;
            item.direct+=row.at("direct_overlap_us").integer();
            item.ready+=row.at("end_us").integer()-row.at("start_us").integer();
        }
        return result;
    };
    const auto t=index(target),b=index(baseline);
    Array changes;
    for(const auto& [key,x]:t) {
        const auto it=b.find(key);
        if(x.ambiguous||it==b.end()||it->second.ambiguous)continue;
        const auto& y=it->second;
        const auto& [entry,process,name,peer,role]=key;
        changes.emplace_back(Object{{"entry",entry},{"process_name",process},{"thread_name",name},
            {"target",x.first->at("successor")},{"baseline",y.first->at("successor")},
            {"target_us",x.direct},{"baseline_us",y.direct},{"delta_us",x.direct-y.direct},
            {"target_ready_us",x.ready},{"baseline_ready_us",y.ready}});
    }
    return changes;
}

Array compare_io(const Value& target,const Value& baseline) {
    Array changes;
    for(const auto& t:rows(get(target,"io_details"))) {
        const Value* matched=nullptr;
        const auto& group=t.at("role").text();
        for(const auto& b:rows(get(baseline,"io_details")))if(b.at("role").text()==group) {
            if(matched){matched=nullptr;break;}
            matched=&b;
        }
        if(!matched||get(t,"small_us").null()||get(*matched,"small_us").null())continue;
        const auto& b=*matched;
        changes.emplace_back(Object{{"role",group},{"target",t},{"baseline",b},
            {"count_change",t.at("waits").integer()-b.at("waits").integer()},
            {"small_delta_us",t.at("small_us").integer()-b.at("small_us").integer()},
            {"reclassified",flag(t.at("frequent_small_io"))!=flag(b.at("frequent_small_io"))}});
    }
    return changes;
}
} // namespace

Value attribution_difference(const Value& target,const Value& baseline) {
    const auto same=[&](const char* field){
        const auto a=get(target,field).text(),b=get(baseline,field).text();
        return a.empty()||b.empty()||a==b;
    };
    if(!same("domain"))
        return Object{{"schema","frame-attribution-difference/1"},{"status","incompatible_frame_scope"}};
    const bool comparable=comparable_compute(target,baseline);
    const I work_threshold=(target.at("duration_us").integer()+19)/20;
    const bool same_owner=flag(get(target,"joint"))==flag(get(baseline,"joint"));
    Object totals,parts;
    Array ranking,rolled;
    I increase=0,decrease=0;
    using Sides=std::pair<I,I>;
    std::map<std::string,std::map<std::string,Sides>> common;
    const auto add=[&](const Value& frame,bool current) {
        for(const auto* group:{"load","supply","sleep","lock","d","io","unresolved"}) {
            const std::string g=group;
            const auto& a=target.at("breakdown_us").at(group);
            const auto& b=baseline.at("breakdown_us").at(group);
            const bool wait=g=="sleep"||g=="d"||g=="lock";
            const bool target_partial=wait&&incomplete_wait(target,group);
            const bool baseline_partial=wait&&incomplete_wait(baseline,group);
            const bool parent=(wait&&(!comparable||target_partial||baseline_partial))||
                (g=="load"&&!same_owner)||(g=="io"&&(get(a,"unknown_length_io").integer()||get(b,"unknown_length_io").integer()));
            const bool ready=g=="supply"&&(get(a,"unknown_priority").integer()||get(b,"unknown_priority").integer());
            if(current) {
                if(parent&&(comparable||g!="load"))rolled.emplace_back(group);
                if(ready)rolled.emplace_back("ready");
                if(comparable||g!="load")common[g];
            }
            // A concrete wait tag owns an exclusive interval. Roll up only
            // the unresolved remainder, never the measured tag along with it.
            const bool split_wait=parent&&(g=="sleep"||g=="d")&&comparable&&same_owner&&same("platform")&&
                !missing_schedule(target)&&!missing_schedule(baseline);
            for(const auto& [key,t]:std::get<Object>(frame.at("breakdown_us").at(group).data)) {
                const bool tagged=split_wait&&key.rfind("wait_",0)==0&&
                    (!target_partial||get(a,key.c_str()).integer())&&
                    (!baseline_partial||get(b,key.c_str()).integer());
                std::string category=g,part=parent&&!tagged?"common_parent":key;
                if(!comparable&&(g=="load"||((g=="supply"||g=="unresolved")&&
                    (key=="ipa_limit"||key=="thermal_limit"||key=="other_limit"||key=="frequency_ramp"||
                     key=="sustained_low"||key=="other_frequency"||key=="power_limit"||key=="frequency_unknown"||key=="cluster"||key=="running_unscaled")))) {
                    category="running";part="common_parent";
                } else if(ready&&(key=="priority_insufficient"||key=="unknown_priority"||key=="other_ready"||
                    key=="preempted"||key=="wake_queue"||key=="cpu_competition"||key=="idle_wait"||
                    key=="affinity_wait"||key=="cpu_quota"||key=="ready_unknown"))part="ready";
                auto& pair=common[category][part];
                (current?pair.first:pair.second)+=t.integer();
            }
        }
    };
    add(target,true);add(baseline,false);
    if(!comparable)rolled.emplace_back("running");
    for(const auto& [group,entries]:common) {
        Amounts delta;
        for(const auto& [part,pair]:entries) {
            const auto [x,y]=pair;
            const I t=x-y;
            delta[part]=t;
            if(!t)continue;
            if(t>0)increase+=t;else decrease-=t;
            ranking.emplace_back(Object{{"group",group},{"part",part},{"target_us",x},{"baseline_us",y},{"delta_us",t}});
        }
        totals[group]=total(delta);
        parts[group]=amounts(delta);
    }
    // A matched role can change TID across traces. Compare the lock itself,
    // never the owner/waker, which may change even within one frame.
    Array lock_changes;
    if(same_owner&&same("platform")&&!get(target,"lock_groups").null()&&!get(baseline,"lock_groups").null()){
        using Identity=std::tuple<std::string,std::string,std::string>;
        std::map<Identity,std::pair<const Value*,const Value*>> pairs;
        for(auto* side:{&target,&baseline})for(const auto& row:rows(side->at("lock_groups"))){
            const auto& key=row.at("lock_group").items();
            auto& pair=pairs[{row.at("role").text(),key[0].text(),key[1].text()}];
            (side==&target?pair.first:pair.second)=&row;
        }
        for(const auto& [id,pair]:pairs){
            const auto [x,y]=pair;
            const auto& row=x?*x:*y;
            const I t=x?x->at("duration_us").integer():0,b=y?y->at("duration_us").integer():0;
            if(t==b)continue;
            lock_changes.emplace_back(Object{{"lock_group",row.at("lock_group")},{"title",row.at("title")},
                {"role",row.at("role")},{"thread_id",row.at("thread_id")},
                {"target_us",t},{"baseline_us",b},{"delta_us",t-b}});
            if(!y&&!missing_schedule(baseline)&&!std::get<2>(id).empty()&&
               !(std::get<1>(id)=="java_monitor"&&std::get<2>(id)=="Monitor"))
                lock_changes.back()["observed_side"]="target";
            if(x&&!get(*x,"occupant_groups").null())lock_changes.back()["target_occupant_groups"]=x->at("occupant_groups");
            if(y&&!get(*y,"occupant_groups").null())lock_changes.back()["baseline_occupant_groups"]=y->at("occupant_groups");
            if(x&&!get(x->at("leader"),"ready_threads").null())
                lock_changes.back()["target_ready_threads"]=x->at("leader").at("ready_threads");
            if(y&&!get(y->at("leader"),"ready_threads").null())
                lock_changes.back()["baseline_ready_threads"]=y->at("leader").at("ready_threads");
            if(x&&!get(x->at("leader"),"priority_pairs").null())
                lock_changes.back()["target_priority_pairs"]=x->at("leader").at("priority_pairs");
            if(y&&!get(y->at("leader"),"priority_pairs").null())
                lock_changes.back()["baseline_priority_pairs"]=y->at("leader").at("priority_pairs");
            if(comparable&&x&&y) {
                const auto& worker=x->at("leader");
                const auto& prior=y->at("leader");
                const auto name=get(worker,"thread_name").text();
                const auto process=get(worker,"process_name").text();
                if(!name.empty()&&name==get(prior,"thread_name").text()&&!process.empty()&&
                   process==get(prior,"process_name").text()&&!get(worker,"functions").null()&&
                   !get(prior,"functions").null()) {
                    auto& change=lock_changes.back();
                    Object balances;
                    change["function_changes"]=compare_work(worker,prior,work_threshold,balances);
                    change["load_remainders"]=std::move(balances);
                    worker_details(change,true);
                }
            }
        }
    }
    const I net=target.at("duration_us").integer()-baseline.at("duration_us").integer();
    std::stable_sort(ranking.begin(),ranking.end(),[&](const Value& a,const Value& b){
        const I x=a.at("delta_us").integer(),y=b.at("delta_us").integer();
        return x>y;
    });
    for(auto& row:ranking) {
        const I value=row.at("delta_us").integer();
        row["direction_share"]=double(std::abs(value))/(value>0?increase:decrease);
    }
    const auto leader=[](const Value& side) {
        const auto& ranked=rows(side.at("blockers"));
        return ranked.empty()?Value():ranked.front();
    };
    Amounts cluster_delta;
    if(comparable&&same_owner&&same("platform")&&!get(target,"cluster_us").null()&&!get(baseline,"cluster_us").null()) {
        for(const auto& [k,v]:std::get<Object>(target.at("cluster_us").data))cluster_delta[k]+=v.integer();
        for(const auto& [k,v]:std::get<Object>(baseline.at("cluster_us").data))cluster_delta[k]-=v.integer();
    }
    Amounts stage_delta;
    if(comparable&&same_owner&&same("platform")&&!get(target,"stages_us").null()&&!get(baseline,"stages_us").null()) {
        for(const auto& [k,v]:std::get<Object>(target.at("stages_us").data))stage_delta[k]+=v.integer();
        for(const auto& [k,v]:std::get<Object>(baseline.at("stages_us").data))stage_delta[k]-=v.integer();
        if(get(target.at("stages_us"),"unexpanded").integer()||get(baseline.at("stages_us"),"unexpanded").integer())
            stage_delta.clear();
    }
    // Collapse only unambiguous identities across captures. An ambiguous
    // join retains the common mechanism totals instead of inventing a pair.
    Object wait_rows;
    if(same_owner&&same("platform")&&comparable)for(const char* group:{"sleep","d"}) {
        // A pruned branch rolls the accounting up to the parent, but does not
        // invalidate the observed workers on other branches. Compare those
        // as evidence, without adding them to the signed group a second time.
        using Key=std::tuple<std::string,std::string,std::string,std::string>;
        std::map<Key,std::pair<const Value*,const Value*>> pairs;
        std::set<Key> ambiguous;
        std::set<Key> unknown_process;
        const auto worker_identity=[](const Value& item) {
            return get(item,"worker_business").null()?grouping::blocker_thread(item.at("thread_name").text()):item.at("worker_key").text();
        };
        if(get(get(target,"wait_rows"),group).null()||get(get(baseline,"wait_rows"),group).null())continue;
        for(const auto* frame:{&target,&baseline}){
            const auto& saved=get(get(*frame,"wait_rows"),group);
            for(const auto& item:rows(saved)) {
                const auto worker=get(item,"thread_name").text(),process=get(item,"process_name").text();
                if(worker.empty())continue;
                const Key key{item.at("role").text(),process,worker_identity(item),item.at("part").text()};
                if(process.empty()){unknown_process.insert(key);continue;}
                auto& pair=pairs[key];
                auto& slot=frame==&target?pair.first:pair.second;
                if(slot){ambiguous.insert(key);continue;}
                slot=&item;
            }
        }
        Array changes;
        for(const auto& [key,pair]:pairs) {
            // A peer with unknown ownership cannot establish a zero on either side.
            if(ambiguous.count(key)||unknown_process.count({std::get<0>(key),"",std::get<2>(key),std::get<3>(key)}))continue;
            const auto [x,y]=pair;
            if(!x||!y) {
                const auto& [role,process,worker,part]=key;
                if(part=="blocker_wakeup_unobserved")continue;
                if(part=="blocker_relation_only") {
                    // A worker observed under another mechanism is not an absent relationship.
                    const auto& peer=x?baseline:target;
                    if(incomplete_wait(peer,group)||get(peer.at("totals_us"),"unresolved").integer())continue;
                    bool absent=true;
                    for(const auto& item:rows(peer.at("wait_rows").at(group))) {
                        const auto owner=get(item,"process_name").text();
                        if(item.at("role").text()!=role||(!owner.empty()&&owner!=process))continue;
                        if(get(item,"thread_name").text().empty()||worker_identity(item)==worker) {
                            absent=false;
                            break;
                        }
                    }
                    if(!absent)continue;
                }
            }
            const I a=x?x->at("impact_us").integer():0,b=y?y->at("impact_us").integer():0;
            // Zero deltas still count on both sides of an operation comparison.
            auto row=x?*x:*y;
            if(get(row,"worker_key").null())row["worker_key"]=std::get<2>(key);
            if(!x)std::get<Object>(row.data).erase("members");
            if(y&&!get(*y,"members").null())row["baseline_members"]=y->at("members");
            // A singleton opposite a pool still has its own TID and call indices.
            if(x&&y) {
                if(get(*x,"members").null()&&!get(*y,"members").null())row["members"]=Array{*x};
                if(get(*y,"members").null()&&!get(*x,"members").null())row["baseline_members"]=Array{*y};
            }
            if(y)row["baseline_thread_id"]=y->at("thread_id");
            if(y)row["baseline_thread_name"]=y->at("thread_name");
            for(const char* field:{"other_functions","io_objects","occupant_groups","priority_pairs","surface_draws","lifecycle","ready_threads","wait_objects"}) {
                auto& fields=std::get<Object>(row.data);
                fields.erase(field);
                if(x&&!get(*x,field).null())row[std::string("target_")+field]=x->at(field);
                if(y&&!get(*y,field).null())row[std::string("baseline_")+field]=y->at(field);
            }
            row["target_us"]=a;row["baseline_us"]=b;row["impact_us"]=a-b;
            if(!get(row,"functions").null()) {
                auto& fields=std::get<Object>(row.data);
                for(auto field:{"functions","work_specialty","work_label","work_running_ns","work_covered_ns",
                                "target_other_functions","baseline_other_functions"})fields.erase(field);
                Object balances;
                const Value absent;
                row["function_changes"]=compare_work(x?*x:absent,y?*y:absent,work_threshold,balances);
                if(!balances.empty())row["load_remainders"]=std::move(balances);
                if(!x||!y)row["observed_side"]=x?"target":"baseline";
                worker_details(row,true);
            }
            worker_issue_details(row,x,y,true);
            changes.push_back(std::move(row));
        }
        wait_rows[group]=std::move(changes);
    }
    Value wait_titles=Object{};
    for(const auto* side:{&baseline,&target})
        if(const auto* titles=std::get_if<Object>(&get(*side,"wait_titles").data))
            for(const auto& [id,title]:*titles)wait_titles[id]=title;
    Object balances;
    auto work_changes=comparable&&same_owner&&same("platform")?compare_work(target,baseline,work_threshold,balances):Array{};
    return Object{{"schema","frame-attribution-difference/1"},{"revision",5},{"basis","target_minus_baseline"},
        {"window_basis_changed",!same("window_basis")},
        {"target_window_basis",get(target,"window_basis")},{"baseline_window_basis",get(baseline,"window_basis")},
        {"target_observation_id",get(target,"observation_id")},{"baseline_observation_id",get(baseline,"observation_id")},
        {"target_duration_us",target.at("duration_us")},{"baseline_duration_us",baseline.at("duration_us")},
        {"target_wait_context_us",get(target,"wait_context_us")},{"baseline_wait_context_us",get(baseline,"wait_context_us")},
        {"target_linked_stages",get(target,"linked_stages")},{"baseline_linked_stages",get(baseline,"linked_stages")},
        {"target_interrupt_overlap_us",get(target,"interrupt_overlap_us")},{"baseline_interrupt_overlap_us",get(baseline,"interrupt_overlap_us")},
        {"target_top_blocker",leader(target)},{"baseline_top_blocker",leader(baseline)},
        {"status","measured"},{"causal_claim",false},{"comparable_compute",comparable},
        {"stages_us",amounts(stage_delta)},{"blocker_changes",same("platform")?compare_blockers(target,baseline):Array{}},
        {"preemptor_changes",same_owner&&same("platform")?compare_preemptors(target,baseline):Array{}},
        {"wait_rows",std::move(wait_rows)},{"wait_titles",std::move(wait_titles)},
        {"lock_changes",std::move(lock_changes)},{"cluster_us",amounts(cluster_delta)},
        {"io_changes",same_owner&&get(target,"domain").text()=="ui"&&same("platform")?compare_io(target,baseline):Array{}},
        {"function_changes",std::move(work_changes)},{"load_remainders",std::move(balances)},
        {"rolled_up",std::move(rolled)},{"increase_us",increase},{"decrease_us",decrease},
        {"ranking",std::move(ranking)},{"duration_us",net},
        {"totals_us",std::move(totals)},{"breakdown_us",std::move(parts)}};
}
} // namespace perfsage::unit
