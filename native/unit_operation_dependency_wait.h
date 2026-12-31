#pragma once

#include "trace_time.h"
#include "marker_objects.h"
#include "analysis_unit_contract.h"
#include "interval_sets.h"
#include "unit_lifecycle_facts.h"

#include <numeric>

namespace perfsage::unit {
namespace operation_dependency_wait {
using facts::Array;
using facts::Object;

inline I duration(const std::vector<Span>& spans) {
    I total=0;
    for(const auto& [start,end]:spans)total+=end-start;
    return total;
}

struct Account {
    using Groups=std::map<std::string,std::vector<Span>>;
    std::array<std::vector<std::vector<Span>>,2> scopes;
    Value receipt;
};

inline bool complete(const Value& window) {
    if(window.null())return false;
    const I width=window.at("end_ns").integer()-window.at("start_ns").integer();
    const auto& integrity=window.at("trace_integrity");
    return width>0&&window.at("operation_scheduler").at("covered_ns").integer()==width&&
           (integrity.null()||integrity.at("status").text()!="loss_observed");
}

inline const Value& field(const Value& value,const char* name) {
    static const Value missing;
    return std::holds_alternative<Object>(value.data)?value.at(name):missing;
}

// Keep dependency admission independent of display evidence. In particular,
// a marker such as transact[1/1] still has no interface/code identity. A
// syntactically valid object alone is also insufficient to identify a server:
// the existing synchronous edge, reply and coverage checks below still apply.
inline bool transaction_point(const std::string& name) {
    return !transaction_object(name).empty();
}

inline Value server_work(const facts::Store& store,I tid,I start,I end) {
    const auto& states=store.state_rows(tid);
    auto state=std::lower_bound(states.begin(),states.end(),start,
        [](const auto& row,I stamp){return row.end()<=stamp;});
    std::vector<Span> running;
    std::array<I,5> totals{};
    Array blocked;
    const auto thread_reasons=store.blocked_rows(tid);
    const auto& wakes=store.wake_rows(tid);
    I cursor=start;
    for(;state!=states.end()&&state->start()<end;++state) {
        const I lo=std::max(start,state->start()),hi=std::min(end,state->end());
        if(lo>=hi)continue;
        if(lo!=cursor)return {};
        cursor=hi;
        if(state->kind>=1&&state->kind<=5)totals[std::size_t(state->kind-1)]+=hi-lo;
        if(state->kind==1)running.emplace_back(lo,hi);
        if((state->kind!=4&&state->kind!=5)||lo!=state->start()||hi!=state->end())continue;
        const auto wake=std::lower_bound(wakes.begin(),wakes.end(),hi,
            [](const auto& row,I stamp){return row.stamp<stamp;});
        const auto exact=wake!=wakes.end()&&wake->stamp==hi&&wake->wait_start==lo;
        const auto* name=exact?store.thread_name(wake->waker()):nullptr;
        Object episode{{"start_ns",lo},{"end_ns",hi},{"state_source_line",state->line()}};
        if(name) {
            episode["waker"]=*name;
            episode["wake_source_line"]=wake->line();
            const auto& upstream=store.wake_rows(wake->waker());
            auto prior=std::upper_bound(upstream.begin(),upstream.end(),hi,
                [](I stamp,const auto& row){return stamp<row.stamp;});
            if(prior!=upstream.begin()) {
                --prior;
                if((prior->state==4||prior->state==5)&&lo<=prior->stamp&&prior->stamp<hi) {
                    if(const auto* upstream_name=store.thread_name(prior->waker())) {
                        episode["waker_recent_block"]=Object{{"waker",*upstream_name},
                            {"start_ns",prior->wait_start},{"end_ns",prior->stamp},{"wake_source_line",prior->line()}};
                    }
                }
            }
        }
        if(!thread_reasons.empty()) {
            for(const auto reason:thread_reasons) {
                const I stamp=reason.at("timestamp_ns").integer();
                if(stamp>hi&&stamp-hi>1000000)break;
                if((reason.at("wait_start_ns").integer(-1)!=lo||
                    reason.at("wait_end_ns").integer(-1)!=hi)&&
                    !(exact&&hi<=stamp&&reason.at("source_line").integer()==wake->line()+1))continue;
                episode["caller"]=reason.at("caller");
                episode["reason_source_line"]=reason.at("source_line");
                break;
            }
        }
        blocked.emplace_back(std::move(episode));
    }
    if(std::accumulate(totals.begin(),totals.end(),I(0))!=end-start)return {};
    Array points;
    const auto& functions=store.function_rows(tid);
    auto fn=std::lower_bound(functions.begin(),functions.end(),start,
        [](const auto& row,I stamp){return row.start()<stamp;});
    for(;fn!=functions.end()&&fn->start()<end;++fn) {
        if(fn->asynchronous||!fn->closed||fn->end()>end||fn->end()<=fn->start())continue;
        I cpu=0;
        for(const auto& [lo,hi]:running)
            cpu+=std::max<I>(0,std::min(hi,fn->end())-std::max(lo,fn->start()));
        points.emplace_back(Object{{"name",fn->name()},{"start_ns",fn->start()},{"end_ns",fn->end()},
            {"running_ns",cpu},{"start_line",fn->line},{"end_line",fn->end_line}});
    }
    return Object{{"running_ns",totals[0]},{"runnable_ns",totals[1]},
        {"sleep_ns",totals[2]},{"blocked_ns",totals[3]+totals[4]},
        {"points",std::move(points)},{"blocked",std::move(blocked)}};
}

inline bool server_waited(const Value& work) {
    return work.at("sleep_ns").integer()||work.at("blocked_ns").integer();
}

inline Value server_downstream(const facts::Store& store,const LifecycleFactsSource& lifecycle,
                               I tid,I start,I end,const ControlView& control) {
    // Reuse the source's Binder endpoint index. Only count waits wholly
    // inside the service window whose reply worker actually wakes this server.
    const auto downstream=lifecycle.query(tid,{{tid,start,end}},control);
    const auto& wakes=store.wake_rows(tid);
    Array episodes;
    std::vector<Span> waits;
    for(const auto& record:downstream.at("records").items()) {
        if(field(record,"lifecycle_contract").text()!="public-lifecycle/1"||
           field(record,"family").text()!="ipc")continue;
        const I sent=record.at("sent_ns").integer(),receive=record.at("received_ns").integer(),
            reply=record.at("end_ns").integer(),done=record.at("reply_received_ns").integer(),
            worker=record.at("worker_tid").integer();
        const auto& refs=record.at("source_positions").items();
        const auto& intervals=record.at("relationship").at("intervals").items();
        if(sent<start||sent>receive||receive>reply||reply>done||done>=end||refs.size()!=4||
           intervals.empty())continue;
        const I a=intervals.back().at("start_ns").integer(),b=intervals.back().at("end_ns").integer();
        if(a<sent||a>=b||b<reply||b>done)continue;
        auto wake=std::lower_bound(wakes.begin(),wakes.end(),b,
            [](const auto& item,I stamp){return item.stamp<stamp;});
        if(wake==wakes.end()||wake->stamp!=b||wake->waker()!=worker||wake->wait_start!=a||
           (std::next(wake)!=wakes.end()&&std::next(wake)->stamp==b))continue;
        waits.emplace_back(a,b);
        const auto* pid=store.process_id(worker);
        const auto* service=pid?store.thread_name(*pid):nullptr;
        episodes.emplace_back(Object{{"worker_tid",worker},{"service",service?*service:std::string{}},
            {"start_ns",a},{"end_ns",b},{"source_positions",record.at("source_positions")},
            {"wake_source_line",wake->line()}});
    }
    if(episodes.empty())return {};
    return Object{
        {"observed_wait_ns",duration(interval_union(std::move(waits)))},{"episodes",std::move(episodes)}};
}

inline Value compare_server_work(const Value& left,const Value& right) {
    const auto process=left.at("worker_process_name").text();
    const auto& target=left.at("server_work");
    const auto& baseline=right.at("server_work");
    if(process.empty()||process!=right.at("worker_process_name").text()||target.null()||baseline.null())return {};
    const auto unique_points=[](const Value& work) {
        std::map<std::string,const Value*> points;
        for(const auto& point:work.at("points").items()) {
            if(!points.emplace(point.at("name").text(),&point).second)
                points[point.at("name").text()]=nullptr;
        }
        return points;
    };
    auto target_points=unique_points(target),baseline_points=unique_points(baseline);
    Object points;
    for(const auto& [name,local]:target_points) {
        const auto peer=baseline_points.find(name);
        if(!local||peer==baseline_points.end()||!peer->second)continue;
        points.emplace(name,Array{local->at("running_ns"),peer->second->at("running_ns")});
    }
    const auto dispatch=target_points.find("dispatchPendingEvents1");
    Object states;
    for(const char* name:{"running_ns","runnable_ns","sleep_ns","blocked_ns"}) {
        if(!target.at(name).null()&&!baseline.at(name).null())
            states.emplace(name,Array{target.at(name),baseline.at(name)});
    }
    return Object{{"service",process},{"points",std::move(points)},
        {"states",std::move(states)},{"target_nested_ipc",target.at("nested_ipc")},
        {"baseline_nested_ipc",baseline.at("nested_ipc")},
        {"dispatch_running_ns",dispatch!=target_points.end()&&dispatch->second?
            dispatch->second->at("running_ns"):Value()},
        {"blocked",baseline.at("blocked").items().empty()?target.at("blocked"):Value(Array{})},
        {"target_blocked",target.at("blocked")},{"baseline_blocked",baseline.at("blocked")},
        {"client_wait_ns",Array{left.at("client_wait_ns"),right.at("client_wait_ns")}}};
}

// A transaction ID identifies one request within a capture. Across versions
// only a caller's enclosing interface/code point provides a stable role.
inline void attach_ipc_lifecycles(Value& window,const facts::Store& store,const LifecycleFactsSource& lifecycle,
                                  I tid,I stage_start,
                                  const ControlView& control,bool auto_downstream=true) {
    auto& records=window["dependency_records"].items();
    const I start=window.at("start_ns").integer(),end=window.at("end_ns").integer();
    const auto& calls=store.function_rows(tid);
    auto first=std::lower_bound(calls.begin(),calls.end(),stage_start,
        [](const auto& call,I stamp){return call.start()<stamp;});
    std::vector<const facts::Function*> markers;
    for(auto call=first;call!=calls.end()&&call->start()<end;++call) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation IPC lifecycle cancelled");
        if(call->asynchronous||!call->closed||call->start()>=call->end())continue;
        if(call->end()>start&&transaction_point(call->name()))markers.push_back(&*call);
    }
    const auto& wakes=store.wake_rows(tid);
    const auto& scheduler=store.state_rows(tid);
    for(auto& record:records) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation IPC lifecycle cancelled");
        if(field(record,"lifecycle_contract").text()!="public-lifecycle/1"||field(record,"family").text()!="ipc")continue;
        const auto& relationship=field(record,"relationship");
        if(field(relationship,"waiting_thread_id").integer(-1)!=tid)continue;
        const I request=field(record,"sent_ns").integer(-1),receive=field(record,"received_ns").integer(-1),
            reply=field(record,"end_ns").integer(-1),delivered=field(record,"reply_received_ns").integer(-1),
            worker=field(record,"worker_tid").integer(-1);
        if(request<start||request>receive||receive>reply||reply>delivered||delivered>=end||worker<=0)continue;
        const facts::Function* anchor=nullptr;
        for(const auto* marker:markers) {
            if(marker->start()>request)break;
            if(marker->start()<start||marker->end()> end||marker->end()<delivered)continue;
            if(anchor){anchor=nullptr;break;}  // Nested markers make the call site ambiguous.
            anchor=marker;
        }
        if(!anchor)continue;
        const auto* waits=std::get_if<Array>(&field(relationship,"intervals").data);
        const auto* positions=std::get_if<Array>(&field(record,"source_positions").data);
        if(!waits||waits->empty()||!positions||positions->size()!=4)continue;
        const facts::Wake* wake=nullptr;
        bool ambiguous_wake=false;
        for(const auto& wait:*waits) {
            const I wait_end=field(wait,"end_ns").integer(-1);
            if(wait_end<reply||wait_end>delivered)continue;
            auto match=std::lower_bound(wakes.begin(),wakes.end(),wait_end,
                [](const auto& item,I stamp){return item.stamp<stamp;});
            if(match==wakes.end()||match->stamp!=wait_end||match->waker()!=worker||
               match->wait_start!=field(wait,"start_ns").integer(-1))continue;
            const auto duplicate=std::next(match);
            if(wake||(duplicate!=wakes.end()&&duplicate->stamp==match->stamp)) {
                ambiguous_wake=true;
                break;
            }
            wake=&*match;
        }
        if(ambiguous_wake||!wake||wake->stamp!=field(waits->back(),"end_ns").integer(-1))continue;
        auto state=std::upper_bound(scheduler.begin(),scheduler.end(),wake->stamp,
            [](I stamp,const auto& item){return stamp<item.end();});
        I cursor=wake->stamp,resume=-1,resume_line=-1;
        bool delivered_running=false;
        // IRQ or scheduler preemption can interrupt the caller between its
        // first resume and reply receipt. A new sleep or unknown interval
        // would break this particular reply-to-resume chain.
        for(;state!=scheduler.end()&&cursor<=delivered&&state->start()==cursor&&
             (state->kind==1||state->kind==2);++state) {
            if(state->kind==1&&resume<0) {
                resume=state->start();resume_line=state->line();
            }
            if(delivered<state->end()) {
                delivered_running=state->kind==1;
                break;
            }
            cursor=state->end();
        }
        if(!delivered_running)continue;
        std::vector<Span> blocked;
        for(const auto& interval:*waits) {
            const I a=field(interval,"start_ns").integer(-1),b=field(interval,"end_ns").integer(-1);
            if(request<=a&&a<b&&b<=wake->stamp)blocked.emplace_back(a,b);
        }
        if(blocked.size()!=waits->size())continue;
        blocked=interval_union(std::move(blocked));
        const auto* worker_name=store.thread_name(worker);
        const auto* worker_process=store.process_id(worker);
        const auto* service=worker_process?store.thread_name(*worker_process):nullptr;
        const auto parent=anchor->parent;
        const auto site=parent>=0&&std::size_t(parent)<calls.size()?calls[std::size_t(parent)].name():std::string{};
        record["operation_lifecycle"]=Object{{"identity",anchor->name()},{"call_site",site},{"request_ns",request},
            {"receive_ns",receive},{"reply_send_ns",reply},{"reply_receive_ns",delivered},
            {"wake_ns",wake->stamp},{"resume_ns",resume},{"worker_tid",worker},
            {"worker_name",worker_name?Value(*worker_name):Value()},
            {"worker_process_name",service?Value(*service):Value()},
            {"client_wait_ns",duration(blocked)},{"wait_intervals",*waits},
            {"anchor_start_ns",anchor->start()},{"anchor_end_ns",anchor->end()},
            {"point_source_lines",Array{anchor->line,anchor->end_line}},
            {"source_positions",*positions},{"wake_source_line",wake->line()},
            {"resume_source_line",resume_line},{"line_basis","measurement_input"}};
        auto work=server_work(store,worker,receive,reply);
        if(!work.null()) {
            if(auto_downstream&&server_waited(work)) {
                auto downstream=server_downstream(store,lifecycle,worker,receive,reply,control);
                if(!downstream.null())work["nested_ipc"]=std::move(downstream);
            }
            record["operation_lifecycle"]["server_work"]=std::move(work);
        }
    }
}

inline Value query_binder_downstream(const facts::Store& store,const Array& requests,
                                     const Value& policy,const ControlView& control) {
    const auto& configured=policy.at("explanation_policy");
    LifecycleFactsSource lifecycle(store,configured.null()?Value::object():configured,control);
    std::map<std::tuple<I,I,I>,Value> windows;
    Array rows;
    for(const auto& request:requests) {
        const I caller=request.at("caller_tid").integer(),start=request.at("start_ns").integer(),
            end=request.at("end_ns").integer(),sent=request.at("request_ns").integer();
        const auto [window,inserted]=windows.try_emplace({caller,start,end});
        if(inserted) {
            const auto packet=lifecycle.query(caller,{{caller,start,end}},control);
            window->second=Object{{"start_ns",start},{"end_ns",end},{"dependency_records",packet.at("records")}};
            attach_ipc_lifecycles(window->second,store,lifecycle,caller,start,control,false);
        }
        Value row=Object{{"id",request.at("id")},{"status","outer_call_unverified"}};
        const Value* match=nullptr;
        for(const auto& record:window->second.at("dependency_records").items()) {
            const auto& outer=record.at("operation_lifecycle");
            if(outer.null()||outer.at("request_ns").integer()!=sent)continue;
            if(match){match=nullptr;break;}
            match=&outer;
        }
        if(match) {
            const auto& work=match->at("server_work");
            if(work.null())row["status"]="server_scheduler_unavailable";
            else if(!server_waited(work))row["status"]="no_server_wait";
            else {
                auto nested=server_downstream(store,lifecycle,match->at("worker_tid").integer(),
                    match->at("receive_ns").integer(),match->at("reply_send_ns").integer(),control);
                row["status"]=nested.null()?"downstream_unverified":"measured";
                if(!nested.null())row["nested_ipc"]=std::move(nested);
            }
        }
        rows.emplace_back(std::move(row));
    }
    return Object{{"schema","native-operation-binder-downstream/1"},{"rows",std::move(rows)}};
}

// A scoped absence is admissible only with both scheduler coverage and
// positive evidence that the same caller point is recorded in this capture.
inline bool recorded_absence(const Value& window,const std::string& identity) {
    if(!complete(window))return false;
    const auto* points=std::get_if<Array>(&field(window,"capture_points").data);
    const auto* observed=std::get_if<Array>(&field(window,"window_points").data);
    const auto contains=[&](const Array& values){
        return std::any_of(values.begin(),values.end(),[&](const auto& point){return point.text()==identity;});
    };
    return points&&observed&&contains(*points)&&!contains(*observed);
}

inline Array compare_lifecycles(const std::vector<const Value*>& frames,const ControlView& control) {
    using Episodes=std::vector<const Value*>;
    Array output;
    for(const auto* phase:{"before_frame","in_frame"}) {
        std::vector<std::map<std::string,Episodes>> per_side(frames.size());
        std::set<std::string> identities;
        for(std::size_t index=0;index<frames.size();++index) {
            const auto& window=field(*frames[index],phase);
            const auto* records=std::get_if<Array>(&field(window,"dependency_records").data);
            const auto& integrity=field(window,"trace_integrity");
            if(!records||field(integrity,"status").text()=="loss_observed")continue;
            const auto* audits=std::get_if<Array>(&field(window,"dependency_query_audit").data);
            if(audits&&std::any_of(audits->begin(),audits->end(),[](const auto& item){
                return field(item,"reason").text()=="public_ipc_record_budget";
            }))continue;
            for(const auto& record:*records) {
                const auto& chain=field(record,"operation_lifecycle");
                const auto identity=field(chain,"identity").text();
                if(identity.empty())continue;
                per_side[index][identity].push_back(&chain);
                identities.insert(identity);
            }
        }
        for(const auto& identity:identities) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation IPC comparison cancelled");
            const auto describe=[&](std::size_t index)->Value {
                const auto& window=field(*frames[index],phase);
                const auto position=per_side[index].find(identity);
                if(position==per_side[index].end())return recorded_absence(window,identity)?
                    Value(Object{{"status","not_observed_in_window"},{"episodes",Array{}}}):Value();
                auto episodes=position->second;
                std::sort(episodes.begin(),episodes.end(),[](const auto* a,const auto* b){
                    return a->at("request_ns").integer()<b->at("request_ns").integer();
                });
                // Do not equate one measured invocation with a window whose
                // other same-role invocations were not closed.
                const I calls=field(window,"operation_closed_calls").null()?0:
                    window.at("operation_closed_calls").at(identity).integer();
                if(calls!=I(episodes.size()))return Value();
                I previous_end=-1;
                Array sequences;
                for(const auto* chain:episodes) {
                    if(chain->at("anchor_start_ns").integer()<previous_end)return Value();
                    previous_end=chain->at("anchor_end_ns").integer();
                    sequences.push_back(*chain);
                }
                return Object{{"status","measured"},{"episodes",std::move(sequences)}};
            };
            auto focal=describe(0);
            Array candidates;
            for(std::size_t index=1;index<frames.size();++index)candidates.push_back(describe(index));
            const bool comparable=!focal.null()&&std::none_of(candidates.begin(),candidates.end(),
                [](const auto& item){return item.null();});
            Value receipt=Object{{"phase",phase},{"family","ipc"},{"identity",identity},
                {"status",comparable?"measured":"insufficient"},{"focal",focal},{"candidates",candidates}};
            if(comparable) {
                constexpr std::array<const char*,7> names{"calls","delivery_ns","service_ns","wake_after_reply_ns",
                    "resume_after_wake_ns","reply_receive_after_resume_ns","client_wait_ns"};
                const auto measure=[](const Value& side) {
                    std::array<I,7> stats{};
                    for(const auto& row:side.at("episodes").items()) {
                        const auto stamp=[&](const char* key){return row.at(key).integer();};
                        ++stats[0];stats[1]+=stamp("receive_ns")-stamp("request_ns");
                        stats[2]+=stamp("reply_send_ns")-stamp("receive_ns");
                        stats[3]+=stamp("wake_ns")-stamp("reply_send_ns");
                        stats[4]+=stamp("resume_ns")-stamp("wake_ns");
                        stats[5]+=stamp("reply_receive_ns")-stamp("resume_ns");
                        stats[6]+=stamp("client_wait_ns");
                    }
                    return stats;
                };
                const auto local=measure(focal);
                auto low=measure(candidates.front()),high=low;
                for(const auto& side:candidates) {
                    const auto values=measure(side);
                    for(std::size_t i=0;i<names.size();++i) {
                        low[i]=std::min(low[i],values[i]);high[i]=std::max(high[i],values[i]);
                    }
                }
                Object metrics;
                for(std::size_t i=0;i<names.size();++i)metrics.emplace(names[i],
                    Object{{"focal_ns",local[i]},{"min_ns",low[i]},{"max_ns",high[i]},
                        {"delta_ns",local[i]-high[i]}});
                const auto services=[](const Value& side) {
                    std::set<std::string> names;
                    for(const auto& episode:side.at("episodes").items()) {
                        auto name=episode.at("worker_process_name").text();
                        if(!name.empty())names.insert(std::move(name));
                    }
                    return names;
                };
                const auto local_services=services(focal);
                const bool known_service=local_services.size()==1&&std::all_of(candidates.begin(),candidates.end(),
                    [&](const auto& peer){return services(peer).size()==1;});
                if(known_service)
                    receipt["worker_process_comparison"]=std::all_of(candidates.begin(),candidates.end(),
                        [&](const auto& peer){return services(peer)!=local_services;})?"different":
                        std::all_of(candidates.begin(),candidates.end(),[&](const auto& peer){return services(peer)==local_services;})?
                            "same":"mixed";
                receipt["metrics"]=std::move(metrics);
                receipt["new_in_window"]=local[0]>0&&high[0]==0;
                const auto& episodes=focal.at("episodes").items();
                Array server_pairs;
                for(std::size_t index=0;index<candidates.size();++index) {
                    const auto& peers=candidates[index].at("episodes").items();
                    if(episodes.size()==1&&peers.size()==1) {
                        auto detail=compare_server_work(episodes.front(),peers.front());
                        if(detail.null())continue;
                        if(candidates.size()==1)receipt["server_comparison"]=detail;
                        server_pairs.emplace_back(Object{{"candidate_index",I(index)},{"call_site",episodes.front().at("call_site")},
                            {"comparison",std::move(detail)}});
                        continue;
                    }
                    std::map<std::string,const Value*> sites;
                    std::map<std::string,I> counts;
                    for(const auto& peer:peers) {
                        const auto key=peer.at("call_site").text();
                        if(!sites.emplace(key,&peer).second)sites[key]=nullptr;
                    }
                    for(const auto& episode:episodes)++counts[episode.at("call_site").text()];
                    for(const auto& episode:episodes) {
                        const auto site=episode.at("call_site").text();
                        const auto match=sites.find(site);
                        if(site.empty()||counts[site]!=1||match==sites.end()||!match->second)continue;
                        auto detail=compare_server_work(episode,*match->second);
                        if(detail.null())continue;
                        server_pairs.emplace_back(Object{{"candidate_index",I(index)},{"call_site",site},
                            {"comparison",std::move(detail)}});
                    }
                }
                if(!server_pairs.empty())receipt["server_pairings"]=std::move(server_pairs);
            }
            output.push_back(std::move(receipt));
        }
    }
    return output;
}

inline Array compare_worker_dependencies(const std::vector<const Value*>& frames,const ControlView& control) {
    Array output;
    for(const auto* phase:{"before_frame","in_frame"}) {
        using Key=std::pair<std::string,std::string>;
        std::vector<std::map<Key,Array>> roles(frames.size());
        for(std::size_t i=0;i<frames.size();++i) {
            const auto& window=field(*frames[i],phase);
            if(!complete(window))continue;
            const auto* records=std::get_if<Array>(&field(window,"dependency_records").data);
            if(!records)continue;
            for(const auto& record:*records) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation worker comparison cancelled");
                const auto family=field(record,"family").text();
                const auto* observation=std::get_if<bool>(&field(record,"observation_only").data);
                if((family!="lock"&&family!="task")||(observation&&*observation))continue;
                auto name=field(record,"task_name").text();
                auto point=field(field(record,"marker"),"name").text();
                if(family=="lock") {
                    constexpr std::string_view prefix="Lock contention on ";
                    const auto boundary=point.find(" (owner tid: ");
                    if(point.rfind(prefix,0)!=0||boundary==std::string::npos)continue;
                    name=point.substr(prefix.size(),boundary-prefix.size());
                }
                const auto worker=field(record,"worker_thread_name").text();
                const auto* intervals=std::get_if<Array>(&field(field(record,"relationship"),"intervals").data);
                const auto* results=std::get_if<Array>(&field(record,"worker_results").data);
                if(name.empty()||worker.empty()||!intervals||intervals->size()!=1||
                   !results||results->size()!=1)continue;
                const auto& interval=intervals->front();
                const auto& measured=results->front();
                const I start=interval.at("start_ns").integer(),end=interval.at("end_ns").integer();
                if(start<window.at("start_ns").integer()||end>window.at("end_ns").integer()||start>=end||
                   start!=measured.at("start_ns").integer()||end!=measured.at("end_ns").integer()||
                   measured.at("unknown_ns").integer(-1)!=0)continue;
                roles[i][{family,name}].emplace_back(Object{{"worker",worker},{"worker_tid",record.at("worker_tid")},
                    {"start_ns",start},{"end_ns",end},{"point",point},{"record_id",record.at("id")},
                    {"states_ns",measured.at("states_ns")}});
            }
        }
        for(const auto& [key,local]:roles.front()) {
            if(local.size()!=1)continue;
            Array candidates;
            for(std::size_t i=1;i<roles.size();++i) {
                const auto peer=roles[i].find(key);
                candidates.push_back(peer!=roles[i].end()&&peer->second.size()==1?peer->second.front():Value());
            }
            const bool comparable=std::none_of(candidates.begin(),candidates.end(),[](const auto& value){return value.null();});
            output.emplace_back(Object{{"family",key.first},{"identity",key.second},{"phase",phase},
                {"status",comparable?"measured":"insufficient"},{"focal",local.front()},
                {"candidates",std::move(candidates)}});
        }
    }
    return output;
}

inline Account measure(const Value& pair,const ControlView& control) {
    Account result;
    const auto* tids=std::get_if<Array>(&pair.at("candidate_thread_ids").data);
    if(!tids)return result;  // Older receipts have no explicit frame-thread identity.
    const auto& candidates=pair.at("candidates").items();
    std::vector<const Value*> frames{&pair.at("focal")};
    for(const auto& item:candidates)frames.push_back(&item);
    if(tids->size()!=candidates.size()||candidates.empty())return result;
    const auto count=frames.size();
    std::vector<std::vector<Span>> merged(count);
    std::vector<I> raw(count);
    std::set<std::string> families;
    bool gap=false;
    std::size_t phase_index=0;
    for(const auto* phase:{"before_frame","in_frame"}) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation dependency wait comparison cancelled");
        auto& phase_scopes=result.scopes[phase_index++];
        phase_scopes.resize(count);
        std::vector<Account::Groups> groups(count);
        std::set<std::string> seen;
        for(std::size_t index=0;index<count;++index) {
            const I tid=index?(*tids)[index-1].integer(-1):pair.at("focal_thread_id").integer(-1);
            const auto& window=frames[index]->at(phase);
            if(tid<=0||window.null())continue;
            const auto* records=std::get_if<Array>(&window.at("dependency_records").data);
            if(!records)continue;
            std::vector<Span> waiting;
            const auto& states=window.at("operation_scheduler_intervals");
            if(!states.null())for(const auto* name:{"sleep_ns","blocked_ns"}) {
                if(const auto* rows=std::get_if<Array>(&states.at(name).data))for(const auto& span:*rows)
                    waiting.emplace_back(span.items()[0].integer(),span.items()[1].integer());
            }
            waiting=interval_union(std::move(waiting));
            for(const auto& record:*records) {
                const auto* observation=std::get_if<bool>(&record.at("observation_only").data);
                const auto& edge=record.at("relationship");
                const auto family=record.at("family").text();
                if((observation&&*observation)||edge.null()||family.empty()||edge.at("waiting_thread_id").integer(-1)!=tid)
                    continue;
                const auto* intervals=std::get_if<Array>(&edge.at("intervals").data);
                if(!intervals||intervals->empty())continue;
                seen.insert(family);
                if(!complete(window))continue;
                for(const auto& interval:*intervals) {
                    const I start=std::max(window.at("start_ns").integer(),interval.at("start_ns").integer(-1));
                    const I end=std::min(window.at("end_ns").integer(),interval.at("end_ns").integer(-1));
                    for(const auto& [left,right]:waiting) {
                        const I a=std::max(start,left),b=std::min(end,right);
                        if(a<b)groups[index][family].emplace_back(a,b);
                    }
                }
            }
        }
        for(const auto& family:seen) {
            if(!std::all_of(groups.begin(),groups.end(),[&](const auto& group){return group.count(family)>0;})) {
                gap=true;
                continue;
            }
            families.insert(family);
            for(std::size_t index=0;index<count;++index) {
                const auto& intervals=groups[index].at(family);
                raw[index]+=duration(intervals);
                phase_scopes[index].insert(phase_scopes[index].end(),intervals.begin(),intervals.end());
            }
        }
        for(std::size_t index=0;index<count;++index) {
            phase_scopes[index]=interval_union(std::move(phase_scopes[index]));
            merged[index].insert(merged[index].end(),phase_scopes[index].begin(),phase_scopes[index].end());
        }
    }
    auto lifecycles=compare_lifecycles(frames,control);
    auto workers=compare_worker_dependencies(frames,control);
    if(families.empty()) {
        result.receipt=Object{{"status",gap?"insufficient":"unobserved"}};
        if(!lifecycles.empty())result.receipt["comparisons"]=std::move(lifecycles);
        if(!workers.empty())result.receipt["worker_dependencies"]=std::move(workers);
        return result;
    }
    I control_max=0,total=0;
    Array sides;
    for(std::size_t index=0;index<count;++index) {
        merged[index]=interval_union(std::move(merged[index]));
        const I ns=duration(merged[index]);
        if(index){control_max=std::max(control_max,ns);total+=ns;}
        Array intervals;
        for(const auto& [lo,hi]:merged[index])intervals.emplace_back(Array{lo,hi});
        sides.emplace_back(Object{{"wait_ns",ns},{"overlap_removed_ns",raw[index]-ns},
            {"intervals",std::move(intervals)}});
    }
    const I focal=sides.front().at("wait_ns").integer();
    result.receipt=Object{{"status",gap?"partial":"measured"},{"focal_ns",focal},
        {"mean_ns",perfsage::microsecond_ns(total/I(candidates.size()))},{"max_ns",control_max},
        {"families",Array(families.begin(),families.end())},{"sides",std::move(sides)}};
    if(!lifecycles.empty())result.receipt["comparisons"]=std::move(lifecycles);
    if(!workers.empty())result.receipt["worker_dependencies"]=std::move(workers);
    return result;
}

// A comparison of two disjoint work remainders needs both sides' real
// intervals. A scalar alone gives no safe way to subtract a covered wait.
inline Value remainder(const Value* slices,const char* state,const std::vector<Span>& covered) {
    if(!slices)return I(0);
    const I value=slices->at(state).integer();
    if(!value||covered.empty())return value;
    const auto& all=slices->at("intervals");
    const auto* intervals=all.null()?nullptr:std::get_if<Array>(&all.at(state).data);
    if(!intervals||intervals->empty())return {};
    I ns=0,raw=0;
    for(const auto& span:*intervals) {
        const I start=span.items()[0].integer(),end=span.items()[1].integer();
        raw+=end-start;ns+=end-start;
        for(const auto& [left,right]:covered)
            ns-=std::max<I>(0,std::min(right,end)-std::max(left,start));
    }
    return raw==value?Value(ns):Value();
}
}
}
