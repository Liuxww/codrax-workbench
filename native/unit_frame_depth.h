#pragma once
#include "trace_time.h"
#include "unit_operation_dependency_wait.h"
#include "unit_operation_file_io.h"
#include "unit_operation_runnable.h"
#include "marker_semantics.h"
#include "unit_cause_identity.h"
#include "frame_marker_prefix.h"
#include "harmony_frame_marker.h"
#include <cmath>

namespace perfsage::unit::frame_depth {
using facts::Array;
using facts::Object;
using operation_dependency_wait::duration;
using operation_dependency_wait::field;

inline void poll(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame evidence query cancelled");
}

// The same event sweep as the named-point scan assigns each Running slice once.
// Keep exact paths. A clipped call contributes to coverage, never to unit cost.
struct Work {
    struct Row { I calls=0,ns=0,line=-1; bool clipped=false; std::array<I,3> wall{}; };
    using Path=std::vector<std::string>;
    std::map<Path,Row> rows;
    std::map<std::size_t,Row*> active;
    I marked=0;
    // The leaf sweep is chronological. Keep just disjoint named ranges until
    // the scheduler pass, then account gaps including the first and last one.
    std::vector<Span> named;
    std::size_t cursor=0;
    std::array<I,3> phases{};
    I peak=0,peak_start=0,peak_cpu=0,peak_line=0;
    static void split(std::array<I,3>& parts,I a,I b,I begin,I end) {
        parts[0]+=std::max<I>(0,std::min(b,begin)-a);
        parts[1]+=std::max<I>(0,std::min(b,end)-std::max(a,begin));
        parts[2]+=std::max<I>(0,b-std::max(a,end));
    }
    void running(const facts::State& state,I lo,I hi,I begin,I end) {
        const auto gap=[&](I a,I b) {
            if(b<=a)return;
            split(phases,a,b,begin,end);
            if(b-a>peak) {
                peak=b-a;peak_start=a;peak_cpu=state.cpu();peak_line=state.line();
            }
        };
        while(cursor<named.size()&&named[cursor].first<hi) {
            const auto [a,b]=named[cursor];
            gap(lo,a);
            lo=std::max(lo,b);
            if(b>hi)break;
            ++cursor;
        }
        gap(lo,hi);
    }
    // Frame envelopes carry volatile timestamps and vsync IDs. Their own
    // Running is unresolved, and they cannot identify a business caller.
    static bool envelope(const std::string& name) {
        return perfsage::frame_envelope_wrapper(name)||
            name.rfind("Choreographer#doFrame - resynced to ",0)==0||
            (maybe_marker_prefix(name,"receivevsync")&&std::regex_search(name,harmony_receive_frame(true)))||
            (maybe_marker_prefix(name,"onvsyncevent")&&std::regex_search(name,harmony_frame_timestamp()))||
            (maybe_marker_prefix(name,"onvsynccallback ")&&name.find_first_of("0123456789")!=std::string::npos);
    }
    void open(const std::vector<facts::Function>& calls,std::size_t pos,I first,I last,I begin,I end) {
        const auto& call=calls[pos];
        if(envelope(call.name))return;
        Path path{call.name};
        for(I p=call.parent;p>=0;p=calls[p].parent)
            if(!envelope(calls[p].name))path.push_back(calls[p].name);
        std::reverse(path.begin(),path.end());
        auto& row=rows[path];
        if(!row.calls)row.line=call.line;
        ++row.calls;
        split(row.wall,std::max(first,call.start()),std::min(last,call.end()),begin,end);
        row.clipped|=call.start()<first||call.end()>last;
        active[pos]=&row;
    }
    Value result(bool complete,const Value& anchor) const {
        using Entry=std::map<Path,Row>::value_type;
        std::vector<const Entry*> rank;
        for(const auto& item:rows)if(item.second.ns)rank.push_back(&item);
        const auto count=std::min<std::size_t>(12,rank.size());
        std::partial_sort(rank.begin(),rank.begin()+count,rank.end(),[](auto a,auto b) {
            return a->second.ns!=b->second.ns?a->second.ns>b->second.ns:a->first<b->first;
        });
        Array points;
        I shown=0;
        for(std::size_t n=0;n<count;++n) {
            const auto& [path,row]=*rank[n];
            shown+=row.ns;
            points.emplace_back(Object{{"path",Array(path.begin(),path.end())},{"source_line",row.line},
                {"observed_calls",row.calls},{"exclusive_running_ns",row.ns},{"clipped",row.clipped},
                {"per_call_ns",complete&&!row.clipped?Value(double(perfsage::microsecond_ns(row.ns/row.calls))):Value()}});
            if(!anchor.null())points.back()["call_wall_by_anchor"]=Object{
                {"before_ns",row.wall[0]},{"inside_ns",row.wall[1]},{"after_ns",row.wall[2]}};
        }
        Object result{{"marked_ns",marked},{"other_marked_ns",marked-shown},{"paths",std::move(points)}};
        if(peak)result.emplace("longest_unmarked_run",Object{{"start_ns",peak_start},{"end_ns",peak_start+peak},
            {"cpu",peak_cpu},{"state_line",peak_line}});
        if(!anchor.null())result.emplace("unmarked_by_anchor",Object{{"anchor",anchor},
            {"before_ns",phases[0]},{"inside_ns",phases[1]},{"after_ns",phases[2]}});
        return result;
    }
};

inline Value competition(Value detail) {
    auto& episodes=detail["episodes"].items();
    I busy=0,idle=0,direct=0;
    for(auto& episode:episodes) {
        busy+=episode.at("all_busy_ns").integer();
        idle+=episode.at("any_idle_ns").integer();
        direct+=field(episode.at("direct"),"first_run_overlap_ns").integer();
        auto& occupants=episode["occupants"].items();
        if(occupants.size()>3)occupants.resize(3);
    }
    std::stable_sort(episodes.begin(),episodes.end(),[](const auto& a,const auto& b){
        return a.at("wait_ns").integer()>b.at("wait_ns").integer();
    });
    detail["long_count"]=I(episodes.size());
    if(episodes.size()>3)episodes.resize(3);
    detail["allowed_all_busy_ns"]=busy;
    detail["allowed_any_idle_ns"]=idle;
    detail["direct_switch_overlap_ns"]=direct;
    // The direct switch can overlap all-busy time. Never sum them.
    detail["unknown_capacity_ns"]=detail.at("long_ns").integer()+detail.at("short_ns").integer()-busy-idle;
    return detail;
}

inline Value peer_work(const Value& work) {
    if(work.null())return {};
    Object result;
    for(auto key:{"running_ns","runnable_ns","sleep_ns","blocked_ns"})result.emplace(key,work.at(key));
    const auto& points=work.at("points").items();
    if(!points.empty())result.emplace("largest_inclusive_point",*std::max_element(points.begin(),points.end(),
        [](const auto& a,const auto& b){return a.at("running_ns").integer()<b.at("running_ns").integer();}));
    if(!work.at("blocked").items().empty())result.emplace("blocked_example",work.at("blocked").items().front());
    if(const auto& nested=work.at("nested_ipc");!nested.null()) {
        result.emplace("downstream_wait_ns",nested.at("observed_wait_ns"));
        result.emplace("downstream_example",nested.at("episodes").items().front());
    }
    return result;
}

inline Span wait_span(const Value& edge) {
    const auto& wait=edge.at("intervals").items().front();
    return {wait.at("start_ns").integer(),wait.at("end_ns").integer()};
}

// Follow only marker-resolved owners, inside the parent wait. A closing
// wakeup without ownership is useful evidence but cannot extend the chain.
inline Value owner_chain(const facts::Store& store,const LifecycleFactsSource& index,
                         Value edge,bool guest,const ControlView& control) {
    Array hops;
    std::set<I> seen{edge.at("waiting_thread_id").integer()};
    std::string stop;
    while(true) {
        poll(control);
        const auto [lo,hi]=wait_span(edge);
        const I owner=edge.at("thread_id").integer();
        hops.emplace_back(Object{{"waiting_tid",edge.at("waiting_thread_id")},{"lock",edge.at("lock_group")},
            {"start_ns",lo},{"end_ns",hi},{"peer_tid",edge.at("thread_id")},{"peer",edge.at("thread_name")},
            {"source",edge.at("owner_source")},{"wake_line",edge.at("wake_source_line")}});
        if(guest) {stop="guest_peer_not_bound";break;}
        if(owner<=0) {stop="owner_unknown";break;}
        if(edge.at("owner_source").text()=="wakeup_edge") {stop="waker_only";break;}
        if(!seen.insert(owner).second) {stop="repeated_thread";break;}
        auto work=operation_dependency_wait::server_work(store,owner,lo,hi);
        if(work.null()) {stop="incomplete_scheduler";break;}
        hops.back()["sampled_owner_work"]=peer_work(work);
        if(!operation_dependency_wait::server_waited(work)) {stop="no_nested_wait";break;}
        const auto downstream=index.query(owner,{{owner,lo,hi}},control);
        const auto& candidates=downstream.at("lock_owner_observations").items();
        if(candidates.empty()) {stop="unlinked_wait";break;}
        const auto next=std::max_element(candidates.begin(),candidates.end(),[](const auto& a,const auto& b){
            const auto x=wait_span(a),y=wait_span(b);
            return x.second-x.first<y.second-y.first;
        });
        const auto chosen=wait_span(*next);
        if(std::any_of(candidates.begin(),candidates.end(),[&](const auto& other){
            auto [c,d]=wait_span(other);
            return c<chosen.second&&chosen.first<d&&other.at("thread_id").integer()!=next->at("thread_id").integer();
        })) {stop="ambiguous_owner";break;}
        edge=*next;
    }
    return Object{{"hops",std::move(hops)},{"stop",stop}};
}

inline Value dependencies(const facts::Store& store,const LifecycleFactsSource& index,
                          I tid,I start,I end,bool guest,bool trace_ipc,std::vector<Span>& waits,const ControlView& control) {
    auto evidence=index.query(tid,{{tid,start,end}},control);
    const auto& edges=evidence.at("lock_owner_observations").items();
    Value longest;
    I peak=0;
    std::vector<Span> locks,ipc;
    for(const auto& edge:edges) {
        const auto [a,b]=wait_span(edge);
        if(b-a>peak) {peak=b-a;longest=edge;}
        if(!guest&&edge.at("thread_id").integer()>0&&edge.at("owner_source").text()!="wakeup_edge")
            locks.emplace_back(a,b);
    }
    Object result{{"lock_edges",I(edges.size())},{"peer_scope",guest?"guest_peer_not_bound":"native"}};
    if(peak)result.emplace("longest_lock_chain",owner_chain(store,index,std::move(longest),guest,control));
    // Binder endpoints and scheduler TIDs belong to this source. An ART
    // marker's owner number may belong to a different namespace.
    if(trace_ipc) {
        Value window=Object{{"start_ns",start},{"end_ns",end},{"dependency_records",std::move(evidence["records"])}};
        operation_dependency_wait::attach_ipc_lifecycles(window,store,index,tid,start,control);
        I queue=0,service=0,delivery=0,count=0,largest=0;
        Value sample;
        for(const auto& row:window.at("dependency_records").items()) {
            const auto& tx=row.at("operation_lifecycle");
            if(tx.null())continue;
            ++count;
            const I q=tx.at("receive_ns").integer()-tx.at("request_ns").integer();
            const I s=tx.at("reply_send_ns").integer()-tx.at("receive_ns").integer();
            const I d=tx.at("reply_receive_ns").integer()-tx.at("reply_send_ns").integer();
            queue+=q;service+=s;delivery+=d;
            for(const auto& w:tx.at("wait_intervals").items())
                ipc.emplace_back(w.at("start_ns").integer(),w.at("end_ns").integer());
            const I delay=tx.at("client_wait_ns").integer();
            if(delay>largest) {
                largest=delay;
                sample=Object{{"identity",tx.at("identity")},{"caller",tx.at("call_site")},
                    {"worker_tid",tx.at("worker_tid")},{"service",guest?Value():tx.at("worker_process_name")},
                    {"wake_ns",tx.at("wake_ns")},{"resume_ns",tx.at("resume_ns")},
                    {"queue_ns",q},{"service_ns",s},{"reply_ns",d},{"client_wait_ns",delay},
                    {"request_ns",tx.at("request_ns")},{"reply_receive_ns",tx.at("reply_receive_ns")},
                    {"wake_line",tx.at("wake_source_line")},{"source_positions",tx.at("source_positions")},
                    {"server_work",peer_work(tx.at("server_work"))}};
            }
        }
        result.emplace("ipc",Object{{"scope",guest?"same_trace":"native"},
            {"linked_calls",count},{"queue_ns",queue},{"service_ns",service},
            {"reply_ns",delivery},{"largest_wait",std::move(sample)}});
    }
    result.emplace("lock_linked_ns",duration(interval_union(locks)));
    result.emplace("ipc_linked_ns",duration(interval_union(ipc)));
    waits.insert(waits.end(),locks.begin(),locks.end());
    waits.insert(waits.end(),ipc.begin(),ipc.end());
    return result;
}

inline Value storage(const facts::Store& store,analysis::ResourceMeasurementIndex& index,
                     I tid,I start,I end,std::vector<Span>& waits,const ControlView& control) {
    auto measured=operation_resources::storage_frame(store,index,tid,start,end,control);
    I bytes=0,peak=0,count=0;
    Value sample;
    for(const auto& file:measured.at("files").items()) {
        bytes+=file.at("request_bytes").integer();
        for(const auto& episode:file.at("episodes").items()) {
            const I a=episode.at("start_ns").integer(),b=episode.at("end_ns").integer();
            waits.emplace_back(a,b);
            const auto& requests=episode.at("requests").items();
            count+=I(requests.size());
            if(b-a<=peak)continue;
            peak=b-a;
            sample=Object{{"device",file.at("dev")},{"inode",file.at("ino_text")},{"start_ns",a},{"end_ns",b},
                {"switch_line",episode.at("switch_line")},{"wake_line",episode.at("wake_line")},
                {"completion_to_wake_ns",episode.at("completion_to_wake_ns")},
                {"request_count",I(requests.size())},{"request_example",requests.front()}};
        }
    }
    return Object{{"request_bytes",bytes},{"linked_requests",count},{"longest_linked_wait",std::move(sample)},
        {"unassigned_wait_ns",measured.at("unassigned_wait_ns")},
        {"page_capture",measured.at("page_capture")},{"block_capture",measured.at("block_capture")}};
}

// A scheduler wake is an observed edge, not a verified owner or service.
// Describe only complete waits not already linked to a stronger mechanism.
inline Value wait_context(const facts::Store& store,analysis::ResourceMeasurementIndex& index,
                          I tid,I start,I end,const std::vector<Span>& linked,const ControlView& control) {
    const auto& states=store.state_rows(tid);
    const auto& wakes=store.wake_rows(tid);
    auto state=std::lower_bound(states.begin(),states.end(),start,
        [](const auto& row,I t){return row.end()<=t;});
    auto bound=linked.begin();
    I total=0,count=0,peak=0;
    Value longest;
    for(;state!=states.end()&&state->start()<end;++state) {
        if(state->kind<3||state->kind>5||state->start()<start||state->end()>end)continue;
        poll(control);
        const I a=state->start(),b=state->end();
        while(bound!=linked.end()&&bound->second<=a)++bound;
        if(bound!=linked.end()&&bound->first<b)continue;
        auto event=std::lower_bound(wakes.begin(),wakes.end(),b,
            [](const auto& row,I t){return row.stamp<t;});
        while(event!=wakes.end()&&event->stamp==b&&event->line()!=state->end_line())++event;
        if(event==wakes.end()||event->stamp!=b||event->line()!=state->end_line()||
           event->wait_start!=a||event->waker()<=0)continue;
        ++count;total+=b-a;
        if(b-a<=peak)continue;
        peak=b-a;
        longest=Object{{"start_ns",a},{"end_ns",b},{"state",state->kind==3?"sleep":state->kind==4?"blocked":"io_wait"},
            {"state_line",state->line()},{"wake_line",event->line()},{"waker_tid",event->waker()}};
    }
    if(peak) {
        const I a=longest.at("start_ns").integer(),b=longest.at("end_ns").integer();
        const auto& calls=store.function_rows(tid);
        const facts::Function* leaf=nullptr;
        for(auto pos:index.select_functions(tid,a,b,control.cancelled)) {
            const auto& f=calls[pos];
            if(f.start()<=a&&b<=f.end()&&!Work::envelope(f.name)&&(!leaf||leaf->start()<=f.start()))leaf=&f;
        }
        if(leaf) {
            longest["waiting_function"]=leaf->name;
            longest["function_line"]=leaf->line;
        }
    }
    return Object{{"observed_wake_ns",total},{"observed_wakes",count},{"longest",std::move(longest)}};
}

// Follow the longest complete wake edge inside each parent's wait. The
// waker's timeline is context only. It is never added to linked_wait_ns.
inline Value wake_chain(const facts::Store& store,analysis::ResourceMeasurementIndex& index,
                        operation_resources::RunnableEvidence& runnable,const LifecycleFactsSource& lifecycle,
                        I tid,I end,Value edge,const ControlView& control) {
    Array chain;
    std::set<I> seen{tid};
    std::string stop;
    while(true) {
        poll(control);
        const I a=edge.at("start_ns").integer(),b=edge.at("end_ns").integer();
        const I actor=edge.at("waker_tid").integer();
        if(!seen.insert(actor).second) {stop="repeated_thread";break;}
        edge["waiting_tid"]=tid;
        auto work=operation_dependency_wait::server_work(store,actor,a,b);
        chain.push_back(std::move(edge));
        auto& hop=chain.back();
        if(work.null()) {stop="incomplete_scheduler";break;}
        hop["work"]=peer_work(work);
        if(work.at("runnable_ns").integer()>0)
            hop["competition"]=competition(runnable.frame(actor,a,b,control));
        // Keep the marker boundaries as witnesses, without inferring
        // ownership or a suspension from temporal proximity.
        const auto& calls=store.function_rows(actor);
        for(auto pos:index.select_functions(actor,a,b,control.cancelled)) {
            const auto& f=calls[pos];
            if(f.name=="FullSuspendCheck"&&f.start()<=b&&b<=f.end()) {
                hop["suspend_check"]=Object{{"start_ns",f.start()},{"line",f.line}};
                break;
            }
        }
        if(!hop.at("suspend_check").null()) {
            const auto& caller=store.function_rows(tid);
            auto next=std::lower_bound(caller.begin(),caller.end(),b,
                [](const auto& f,I t){return f.start()<t;});
            if(next!=caller.end()&&next->start()<end&&next->name.rfind("SuspendThreadByThreadId",0)==0)
                hop["caller_suspend_marker"]=Object{{"start_ns",next->start()},{"line",next->line}};
        }
        if(!operation_dependency_wait::server_waited(work)) {stop="no_nested_wait";break;}
        auto ipc=operation_dependency_wait::server_downstream(store,lifecycle,actor,a,b,control);
        if(!ipc.null()) {
            hop["downstream_wait_ns"]=ipc.at("observed_wait_ns");
            hop["downstream_example"]=ipc.at("episodes").items().front();
        }
        auto context=wait_context(store,index,actor,a,b,{},control);
        edge=std::move(context["longest"]);
        if(edge.null()) {stop="no_complete_wake";break;}
        tid=actor;
        end=b;
    }
    return Object{{"hops",std::move(chain)},{"stop",stop}};
}

inline Value io_caller(const facts::Store& store,I tid,I start,I end,const ControlView& control) {
    auto callers=operation_resources::io_wait_callers(store,tid,start,end,control);
    Value caller;
    if(!callers.items().empty()) {
        caller=*std::max_element(callers.items().begin(),callers.items().end(),[](const auto& a,const auto& b){
            return a.at("duration_ns").integer()<b.at("duration_ns").integer();});
        caller["evidence"].items().resize(1);
    }
    return caller;
}

inline void enrich(Value& frame,const facts::Store& store,analysis::ResourceMeasurementIndex& index,
                   operation_resources::RunnableEvidence& runnable,std::unique_ptr<LifecycleFactsSource>& lifecycle,
                   const Value& configuration,const std::string& platform,const ControlView& control) {
    const I tid=frame.at("thread_id").integer(),start=frame.at("start_ns").integer(),end=frame.at("end_ns").integer();
    const auto& times=frame.at("scheduler");
    const I covered=times.at("covered_ns").integer(),ready=times.at("runnable_ns").integer();
    const I running=times.at("running_ns").integer(),io=times.at("io_wait_ns").integer();
    const I off=times.at("sleep_ns").integer()+times.at("blocked_ns").integer()+io;
    const bool peers=platform=="android"||platform=="aosp"||platform=="harmony"||platform=="openharmony";
    const bool local=peers||platform=="guest"||platform=="host";
    Value result=Object{{"platform",platform},{"scope",peers?"native":local?"same_trace":"thread_only"},
        {"observation_id",frame.at("observation_id")},{"thread_id",tid},{"start_ns",start},{"end_ns",end},
        {"work",std::move(frame["work"])}};
    const I marked=result.at("work").at("marked_ns").integer();
    I busy=0;
    if(ready&&local) {
        auto detail=competition(runnable.frame(tid,start,end,control));
        busy=detail.at("allowed_all_busy_ns").integer();
        result["competition"]=std::move(detail);
    }
    std::vector<Span> waits;
    if(off) {
        if(!lifecycle)lifecycle=std::make_unique<LifecycleFactsSource>(store,configuration.at("explanation_policy"),control);
        result["dependencies"]=dependencies(store,*lifecycle,tid,start,end,!peers,local,waits,control);
    }
    if(io) {
        auto caller=io_caller(store,tid,start,end,control);
        if(peers) {
            result["io"]=storage(store,index,tid,start,end,waits,control);
            result["io"]["blocked_caller"]=std::move(caller);
        } else {
            if(!caller.null())result["thread_io_caller"]=std::move(caller);
            if(local) {
                // Device identity cannot cross host/guest boundaries. Only
                // expose the request evidence observed in this same Trace.
                std::vector<Span> observed;
                auto io_context=storage(store,index,tid,start,end,observed,control);
                result["trace_io"]=std::move(io_context);
            }
        }
    }
    // One timeline, three disjoint classes. Attribute linked waits by union,
    // never by the sum of overlapping peer intervals or counterfactual estimates.
    const auto bound=interval_union(std::move(waits));
    const I linked=duration(bound);
    if(off>linked) {
        auto context=wait_context(store,index,tid,start,end,bound,control);
        if(local&&!context.at("longest").null())
            context["wake_chain"]=wake_chain(store,index,runnable,*lifecycle,tid,end,context.at("longest"),control);
        result["wait_context"]=std::move(context);
    }
    const bool consistent=covered<=end-start&&marked<=running&&linked<=off&&busy<=ready;
    const bool intact=store.metadata.at("trace_integrity").at("status").text()!="loss_observed";
    if(consistent) {
        result["account"]=Object{{"duration_ns",end-start},{"marked_running_ns",marked},{"all_busy_ns",busy},
            {"linked_wait_ns",linked},{"unmarked_running_ns",running-marked},{"unresolved_ready_ns",ready-busy},
            {"unlinked_wait_ns",off-linked},{"missing_state_ns",end-start-covered},
            {"unexplained_ns",end-start-marked-busy-linked}};
    }
    result["status"]=!consistent?"conflict":!intact||!covered?"unavailable":covered!=end-start?"partial":"measured";
    frame["depth"]=std::move(result);
}

// Only called for a confirmed pair. The baseline unit cost is the reference.
// The signed contributions must add back to the measured exclusive delta.
inline Value compare(const Array& pairs,const ControlView& control) {
    Object results;
    for(const auto& pair:pairs) {
        poll(control);
        const auto& t=pair.at("target");
        const auto& b=pair.at("baseline");
        const auto id=t.at("observation_id").text();
        if(id.empty()||b.at("observation_id").text().empty()||results.count(id))
            throw std::invalid_argument("frame depth comparison requires distinct target identities");
        Value entry=Object{{"baseline_id",b.at("observation_id")},{"status","insufficient"}};
        if(t.at("status").text()=="measured"&&b.at("status").text()=="measured"&&
           !t.at("platform").text().empty()&&t.at("platform").text()==b.at("platform").text()) {
            Object delta;
            for(auto key:{"duration_ns","marked_running_ns","all_busy_ns","linked_wait_ns","unmarked_running_ns",
                          "unresolved_ready_ns","unlinked_wait_ns","missing_state_ns","unexplained_ns"})
                delta.emplace(key,t.at("account").at(key).integer()-b.at("account").at(key).integer());
            Array functions;
            // Keep the raw paths in both receipts. Compare only unambiguous
            // paths after removing declared timestamp, vsync and instance tags.
            auto index=[](const Value& side) {
                std::map<Work::Path,const Value*> paths;
                for(const auto& row:side.at("work").at("paths").items()) {
                    Work::Path path;
                    for(const auto& name:row.at("path").items())
                        path.push_back(cause_identity::function_name(name.text()));
                    auto [it,unique]=paths.emplace(std::move(path),&row);
                    if(!unique||row.at("per_call_ns").null())it->second=nullptr;
                }
                return paths;
            };
            const auto target=index(t),baseline=index(b);
            I shared=0;
            for(const auto& [path,current]:target) {
                const auto found=baseline.find(path);
                if(!current||found==baseline.end()||!found->second)continue;
                const auto& row=*current;
                const auto& prior=*found->second;
                const I tc=row.at("observed_calls").integer(),bc=prior.at("observed_calls").integer();
                const I tn=row.at("exclusive_running_ns").integer(),bn=prior.at("exclusive_running_ns").integer();
                if(tc<=0||bc<=0)throw std::invalid_argument("missing frame path call count");
                const I count_effect=(tc-bc)*perfsage::microsecond_ns(bn/bc);
                shared+=tn-bn;
                functions.emplace_back(Object{{"path",Array(path.begin(),path.end())},{"target_calls",tc},{"baseline_calls",bc},
                    {"target_per_call_ns",double(perfsage::microsecond_ns(tn/tc))},{"baseline_per_call_ns",double(perfsage::microsecond_ns(bn/bc))},
                    {"delta_ns",tn-bn},{"count_effect_ns",count_effect},{"unit_cost_effect_ns",tn-bn-count_effect}});
            }
            std::stable_sort(functions.begin(),functions.end(),[](const auto& a,const auto& b) {
                return std::abs(a.at("delta_ns").integer())>std::abs(b.at("delta_ns").integer());
            });
            const I unmatched=delta.at("marked_running_ns").integer()-shared;
            entry["status"]="measured";
            entry["delta"]=std::move(delta);
            entry["functions"]=std::move(functions);
            entry["unmatched_marked_delta_ns"]=unmatched;
        }
        results.emplace(id,std::move(entry));
    }
    return Object{{"schema","frame-depth-comparisons/1"},{"results",std::move(results)}};
}
}
