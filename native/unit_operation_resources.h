#pragma once

#include "trace_time.h"
#include "analysis_unit_contract.h"
#include "analysis_evidence.h"
#include "cpu_frequency_tracepoints.h"
#include "interval_sets.h"
#include "function_load_identity.h"
#include "package_identity.h"
#include "resource_measurement_index.h"
#include "unit_content_paths.h"
#include "unit_operation_file_io.h"
#include "unit_lifecycle_facts.h"
#include "unit_operation_runnable.h"
#include "unit_frame_depth.h"
#include "unit_operation_trend.h"
#include "unit_presentation.h"

#include <array>
#include <limits>
#include <set>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit::operation_resources {
using facts::Array;
using facts::Object;

inline constexpr std::array<const char*,8> dimensions{
    "system_cpu","application_cpu","frequency_thermal","storage_io","memory","interrupts","ipc","display"};

// These durations are measured observations of the critical thread or its CPU.
// Missing measurements never count as zero. The excess over the largest
// control is a scalar difference, without an inferred causal interval.
inline Value compare_local(const Value& pairs,const ControlView& control) {
    using Key=std::array<std::string,3>;
    Array comparisons,assessments;
    for(const auto& pair:pairs.items()) {
        if(control.cancelled&&*control.cancelled)
            throw std::runtime_error("operation local resource comparison cancelled");
        const auto& candidates=pair.at("candidates").items();
        if(candidates.empty())continue;
        std::vector<std::map<Key,I>> controls;
        controls.reserve(candidates.size());
        for(const auto& candidate:candidates) {
            auto& index=controls.emplace_back();
            for(const auto& row:candidate.items())
                index.emplace(Key{row.at("family").text(),row.at("relation").text(),row.at("object").text()},
                              row.at("duration_ns").integer());
        }
        const bool assessment=pair.at("assessment").integer()==1;
        Array differences,measured;
        for(const auto& focal:pair.at("focal").items()) {
            const Key key{focal.at("family").text(),focal.at("relation").text(),focal.at("object").text()};
            const I observed=focal.at("duration_ns").integer();
            I minimum=std::numeric_limits<I>::max(),maximum=0;
            long double sum=0;
            std::size_t observed_controls=0;
            for(const auto& index:controls) {
                const auto previous=index.find(key);
                if(previous==index.end())break;
                minimum=std::min(minimum,previous->second);
                maximum=std::max(maximum,previous->second);
                sum+=previous->second;
                ++observed_controls;
            }
            if(observed_controls!=controls.size())continue;
            Value row=Object{{"family",key[0]},{"relation",key[1]},{"object",key[2]},
                {"focal_ns",observed},{"control_min_ns",minimum},{"control_max_ns",maximum},
                {"control_mean_ns",perfsage::microsecond_ns(I(sum/controls.size()))},{"delta_ns",observed-maximum}};
            if(assessment) {
                row["delta_upper_ns"]=observed-minimum;
                measured.emplace_back(std::move(row));
            } else if(observed>maximum)differences.emplace_back(std::move(row));
        }
        if(!differences.empty())comparisons.emplace_back(Object{{"id",pair.at("id")},
            {"differences",std::move(differences)}});
        if(assessment)assessments.emplace_back(Object{{"id",pair.at("id")},{"metrics",std::move(measured)}});
    }
    return Object{{"schema","native-operation-local-resource-comparison/1"},{"pairs",std::move(comparisons)},
        {"assessments",std::move(assessments)}};
}

// Only summaries of already collected endpoint/state facts are emitted here.
// Present spans and clock/cap residency are references, not causal wall time.
inline Value scope_metrics(const facts::Store& store,const Value& frame) {
    Array metrics;
    const auto add=[&](const char* family,const char* relation,const std::string& object,I ns) {
        metrics.emplace_back(Object{{"family",family},{"relation",relation},{"object",object},{"duration_ns",ns}});
    };
    const auto& scheduler=frame.at("scheduler");
    if(scheduler.at("covered_ns").integer()==frame.at("end_ns").integer()-frame.at("start_ns").integer()) {
        for(const auto* state:{"running_ns","runnable_ns"})
            add("application_cpu",state,"critical_thread",scheduler.at(state).integer());
        add("storage_io","thread_io_wait","I/O wait",scheduler.at("io_wait_ns").integer());
    }
    if(const auto& detail=frame.at("runnable_detail");!detail.null()) {
        const auto& episodes=detail.at("episodes").items();
        I busy=0;
        bool known=!episodes.empty();
        std::map<std::pair<I,std::string>,I> named;
        for(const auto& episode:episodes) {
            if(episode.at("all_busy_ns").null()||episode.at("uncovered_ns").integer(-1)!=0)known=false;
            else busy+=episode.at("all_busy_ns").integer();
            const auto& direct=episode.at("direct");
            if(direct.null()||direct.at("first_run_overlap_ns").null()||direct.at("run_end_line").null())continue;
            const auto name=direct.at("next_comm").text();
            if(!name.empty())named[{direct.at("cpu").integer(),name}]+=direct.at("first_run_overlap_ns").integer();
        }
        if(known)add("system_cpu","eligible_cpus_busy","long_runnable",busy);
        for(const auto& [key,ns]:named)add("system_cpu","direct_run_overlap",
            "CPU "+std::to_string(key.first)+" / "+key.second,ns);
    }
    const auto& families=frame.at("families");
    std::map<std::pair<std::string,std::string>,std::vector<Span>> residences;
    for(const auto& item:families.at("frequency_thermal").items()) {
        const auto cpu=item.at("cpu").integer(-1);
        if(cpu<0)continue;
        auto& intervals=residences[{item.at("relation").text(),
            "CPU "+std::to_string(cpu)+" / "+item.at("object").text()}];
        intervals.emplace_back(item.at("start_ns").integer(),item.at("end_ns").integer());
    }
    for(auto& [key,intervals]:residences) {
        I ns=0;
        for(const auto& [left,right]:interval_union(std::move(intervals)))ns+=right-left;
        add("frequency_thermal",key.first.c_str(),key.second,ns);
    }
    if(const auto found=store.point_families().find("cpu_limit_temperatures");found!=store.point_families().end()) {
        const auto sensor=found->second.find(0); // shell_frame_temp is the only known unit contract.
        if(sensor!=found->second.end()) {
            const I start=frame.at("start_ns").integer(),end=frame.at("end_ns").integer();
            const auto& points=sensor->second;
            auto point=std::upper_bound(points.begin(),points.end(),start,
                [](I stamp,const auto& row){return stamp<row.stamp;});
            if(point!=points.begin())--point;
            std::map<I,I> total;
            for(;point!=points.end()&&point->stamp<end;++point) {
                const auto next=std::next(point);
                const I left=std::max(start,point->stamp),right=std::min(end,next==points.end()?store.last:next->stamp);
                if(left<right)total[point->a()]+=right-left;
            }
            for(const auto& [millidegree,ns]:total)add("frequency_thermal","shell_temperature_residence",
                "shell_frame_temp / "+std::to_string(millidegree)+" m°C",ns);
        }
    }
    for(const auto* family:{"application_cpu","memory","interrupts"})
        for(const auto& item:frame.at("totals").at(family).items())
            add(family,item.at("relation").text().c_str(),item.at("object").text(),item.at("duration_ns").integer());
    std::map<std::pair<std::string,std::string>,std::vector<I>> presentation;
    if(const auto& native=frame.at("presentation");!native.null()) {
        for(const auto& layer:native.at("layers").items()) {
            const auto* claim=std::get_if<bool>(&layer.at("presentation_claim").data);
            if(!claim||!*claim)continue;
            const I ready=layer.at("app_ready_ns").integer(-1),present=layer.at("present_ns").integer(-1);
            const auto name=layer.at("layer_name").text();
            if(ready>=0&&present>=ready&&!name.empty())
                presentation[{"surface_ready_to_present",name}].push_back(present-ready);
        }
    }
    for(const auto& path:frame.at("content_paths").items()) {
        const auto* claim=std::get_if<bool>(&path.at("presentation_claim").data);
        if(!claim||!*claim)continue;
        const auto& present=path.at("presentation");
        const I flush=present.at("flush_timestamp_ns").integer(-1),stamp=present.at("presented_ns").integer(-1);
        const auto name=path.at("surface_name").text();
        if(flush>=0&&stamp>=flush&&!name.empty())
            presentation[{"buffer_flush_to_present",name}].push_back(stamp-flush);
    }
    for(const auto& [key,values]:presentation)
        if(values.size()==1)add("display",key.first.c_str(),key.second,values.front());
    return Value(std::move(metrics));
}

// Explain the observed thread budget only. Neither an overlap nor the time
// spent executing a function is a measurement of avoidable frame delay.
inline Value frame_bottleneck(const Value& frame,const Value& workloads) {
    const auto& s=frame.at("scheduler");
    const I duration=frame.at("end_ns").integer()-frame.at("start_ns").integer();
    Object result{{"duration_ns",duration},{"covered_ns",s.at("covered_ns")},{"kind","incomplete"}};
    if(s.at("covered_ns").integer()!=duration)return result;
    result["kind"]="mixed";
    for(const auto* key:{"running_ns","runnable_ns","io_wait_ns","blocked_ns","sleep_ns"}) {
        const I ns=s.at(key).integer();
        result[key]=ns;
        if(ns>duration/2)result["kind"]=key;
    }
    const I running=s.at("running_ns").integer();
    for(const auto& item:workloads.items()) {
        const I ns=item.at("impact_ns").integer();
        if(item.at("cause_tid").integer()!=frame.at("thread_id").integer()||
           item.at("frame_id").integer()!=frame.at("frame_id").integer()||
           item.at("start_ns").integer()!=frame.at("start_ns").integer()||
           item.at("end_ns").integer()!=frame.at("end_ns").integer()||
           ns<=running/2||ns>running||item.at("function").text().empty())continue;
        result["exclusive"]=Object{{"function",item.at("function")},{"running_ns",ns},
            {"share_permille",I(1000.0*ns/running+0.5)}};
        break;
    }
    // Preserve the strongest overlap per relation. The intervals can overlap
    // each other and are never added to the scheduler state totals.
    Object context;
    for(const auto& metric:frame.at("resource_scope_metrics").items()) {
        const auto key=metric.at("relation").text();
        if(key=="running_ns"||key=="runnable_ns"||key=="thread_io_wait"||key=="running_at_frequency")continue;
        const auto found=context.find(key);
        const I previous=found==context.end()?0:found->second.at("duration_ns").integer();
        if(metric.at("duration_ns").integer()>previous)context[key]=metric;
    }
    result["context"]=std::move(context);
    return result;
}

// Each row retains the native Trace interval and its relation to the saved frame.
// Endpoint-only and same-thread facts are kept distinct from causal attribution.
inline Value frame_evidence(const facts::Store& store,analysis::ResourceMeasurementIndex& index,
                            std::unique_ptr<FramePresentationIndex>& presentation,
                            std::map<I,std::unique_ptr<ContentPathIndex>>& submissions,
                            RunnableEvidence& runnable,const Value& frame,I lo,I hi,const ControlView& control) {
    const I start=frame.at("start_ns").integer(-1),end=frame.at("end_ns").integer(-1);
    const I tid=frame.at("thread_id").integer(-1);
    if(tid<=0||start<lo||end>hi||end<=start||frame.at("observation_id").text().empty())
        throw std::invalid_argument("operation resource frame must identify a thread and be contained in its stage");
    const bool depth=frame.at("frame_depth").integer()==1;
    const bool scheduler_only=depth||frame.at("scheduler_only").integer()==1;
    const auto& anchor=frame.at("depth_anchor");
    const I begin=anchor.null()?start:anchor.at("start_ns").integer();
    const I finish=anchor.null()?end:anchor.at("end_ns").integer();
    frame_depth::Work work;
    if(const auto* points=std::get_if<Array>(&frame.at("scan_functions").data);points||depth) {
        if(points&&(depth||points->empty()||points->size()>8))throw std::invalid_argument("scan one to eight named markers separately");
        // Paired root follow-up requests the same statistical identity as preanalysis.
        // Ordinary marker scans retain exact names, including numeric variants.
        const bool grouped=frame.at("function_load_groups").integer()==1;
        std::map<std::string,std::pair<I,I>> totals;
        if(points)for(const auto& point:*points) {
            if(point.text().empty())throw std::invalid_argument("scan marker name is empty");
            totals.emplace(grouped?analysis::function_load_key(point.text()):point.text(),std::pair<I,I>{});
        }
        const auto& calls=store.function_rows(tid);
        struct Edge { I time; std::size_t pos; bool begin; };
        std::vector<Edge> edges;
        std::map<std::size_t,std::string> keys;
        auto identity=[&](std::size_t pos)->const std::string& {
            return grouped?keys.at(pos):calls[pos].name();
        };
        bool thread_seen=false;
        for(const auto position:index.select_functions(tid,start,end,control.cancelled)) {
            const auto& call=calls[position];
            thread_seen=true;
            edges.push_back({std::max(start,call.start()),position,true});
            edges.push_back({std::min(end,call.end()),position,false});
            if(grouped)keys.emplace(position,analysis::function_load_key(call.name()));
            if(auto hit=totals.find(identity(position));hit!=totals.end()) {
                ++hit->second.first;
                hit->second.second+=std::min(end,call.end())-std::max(start,call.start());
            }
        }
        // Count recorded, closed synchronous slices. Unrelated open markers elsewhere
        // in a capture do not invalidate this exact-name scan on the selected thread.
        const bool covered=thread_seen&&start>=store.first&&end<=store.last&&
            store.metadata.at("trace_integrity").at("status").text()!="loss_observed";
        std::set<std::string> incomplete;
        if(store.open_markers) {
            auto it=std::lower_bound(calls.begin(),calls.end(),start,
                [](const auto& call,I time){return call.start()<time;});
            for(;it!=calls.end()&&it->start()<end;++it)
                if(!it->closed&&!it->asynchronous) {
                    const auto& name=grouped?analysis::function_load_key(it->name()):it->name();
                    if(totals.count(name))incomplete.insert(name);
                }
        }
        Object measured;
        std::sort(edges.begin(),edges.end(),[](const Edge& a,const Edge& b){
            return std::tie(a.time,a.begin,a.pos)<std::tie(b.time,b.begin,b.pos);
        });
        const auto& states=store.state_rows(tid);
        auto state=std::lower_bound(states.begin(),states.end(),start,
            [](const auto& s,I time){return s.end()<=time;});
        std::set<std::size_t> stack;
        std::map<std::string,I> running;
        const bool issue_scan=frame.at("issue_scan").integer()==1;
        std::map<std::string,std::array<I,6>> point_states;
        std::map<std::string,std::map<std::string,std::pair<I,I>>> children;
        std::map<std::string,int> roots;
        std::set<std::string> gaps,load_gaps;
        const auto& off_cpu=store.point_rows("off_cpu_unknown",tid);
        I previous=start;
        for(const auto& edge:edges) {
            if(previous<edge.time&&(!roots.empty()||(depth&&!stack.empty()))) {
                I known=0,cpu=0;
                while(state!=states.end()&&state->end()<=previous)++state;
                for(auto s=state;s!=states.end()&&s->start()<edge.time;++s) {
                    const I duration=std::min(s->end(),edge.time)-std::max(s->start(),previous);
                    if(s->kind>0)known+=duration;
                    if(s->kind==1)cpu+=duration;
                    if(issue_scan&&s->kind>0&&s->kind<=5)
                        for(const auto& root:roots)point_states[root.first][s->kind]+=duration;
                }
                I accounted=known;
                if(known!=edge.time-previous) {
                    auto it=std::lower_bound(off_cpu.begin(),off_cpu.end(),previous,
                        [](const auto& span,I time){return span.stamp<time;});
                    if(it!=off_cpu.begin())--it;
                    for(;it!=off_cpu.end()&&it->stamp<edge.time;++it)
                        if(it->a()>previous)accounted+=std::min(it->a(),edge.time)-std::max(it->stamp,previous);
                }
                const auto& leaf=identity(*stack.rbegin());
                if(depth) {
                    if(auto point=work.active.find(*stack.rbegin());point!=work.active.end()) {
                        point->second->ns+=cpu;
                        work.marked+=cpu;
                        if(cpu)work.named.emplace_back(previous,edge.time);
                    }
                } else running[leaf]+=cpu;
                for(const auto& root:roots) {
                    if(known!=edge.time-previous)gaps.insert(root.first);
                    if(accounted!=edge.time-previous)load_gaps.insert(root.first);
                    if(root.first!=leaf)children[root.first][leaf].second+=cpu;
                }
            }
            const auto& name=identity(edge.pos);
            if(edge.begin) {
                if(depth)work.open(calls,edge.pos,start,end,begin,finish);
                for(const auto& root:roots)if(root.first!=name)++children[root.first][name].first;
                stack.insert(edge.pos);
                if(totals.count(name))++roots[name];
            } else {
                stack.erase(edge.pos);
                if(depth)work.active.erase(edge.pos);
                if(totals.count(name)&&!--roots[name])roots.erase(name);
            }
            previous=edge.time;
        }
        for(const auto& [name,total]:totals)
        {
            Object point{{"observed_calls",total.first},{"summed_wall_ns",total.second},
                {"scan_complete",covered&&!incomplete.count(name)}};
            if(covered&&!incomplete.count(name)&&!load_gaps.count(name)) {
                point.emplace("exclusive_running_ns",running[name]);
                if(issue_scan&&!gaps.count(name)) {
                    const auto& times=point_states[name];
                    point.emplace("runnable_ns",times[2]);
                    point.emplace("sleep_ns",times[3]);
                    point.emplace("io_wait_ns",times[5]);
                }
                Object nested;
                for(const auto& [child,values]:children[name])
                    nested.emplace(child,Object{{"calls",values.first},{"exclusive_running_ns",values.second}});
                if(!issue_scan)point.emplace("nested_load",std::move(nested));
            }
            measured.emplace(name,std::move(point));
        }
        if(grouped&&points) {
            Object requested;
            for(const auto& point:*points)
                requested.emplace(point.text(),measured.at(analysis::function_load_key(point.text())));
            measured=std::move(requested);
        }
        if(points)return Object{{"observation_id",frame.at("observation_id")},{"points",std::move(measured)}};
    }
    Object families;
    for(const auto name:dimensions)families.emplace(name,Array{});
    const auto record=[&](const char* family,const char* relation,const std::string& object,I first,I last,
                          I first_line,I last_line,I cpu=-1) {
        if(first>=last)return;
        families.at(family).push(Object{{"relation",relation},{"object",object},{"start_ns",first},{"end_ns",last},
            {"first_source_line",first_line},{"last_source_line",last_line},{"cpu",cpu}});
    };
    const auto& states=store.state_rows(tid);
    const std::vector<Span> scope{{start,end}};
    const auto first_state=std::lower_bound(states.begin(),states.end(),start,
        [](const auto& state,I stamp){return state.end()<=stamp;});
    const auto last_state=std::lower_bound(first_state,states.end(),end,
        [](const auto& state,I stamp){return state.start()<stamp;});
    constexpr std::array<const char*,6> state_names{
        "unknown","running","runnable","sleep","blocked","io_wait"};
    std::array<I,state_names.size()> durations{};
    Array state_intervals;
    if(!anchor.null()&&(begin<0||finish<=begin||anchor.at("tid").integer()!=tid))
        throw std::invalid_argument("frame depth anchor requires the selected thread and a positive interval");
    for(auto it=first_state;it!=last_state;++it) {
        const auto& state=*it;
        const I left=std::max(start,state.start()),right=std::min(end,state.end());
        if(right>left&&state.kind>0&&std::size_t(state.kind)<state_names.size()) {
            durations[std::size_t(state.kind)]+=right-left;
            if(depth&&state.kind==1)work.running(state,left,right,begin,finish);
            if(!depth)state_intervals.emplace_back(Object{{"state",state_names[std::size_t(state.kind)]},
                {"start_ns",left},{"end_ns",right},{"cpu",state.cpu()},
                {"first_source_line",state.line()},{"last_source_line",state.end_line()}});
        }
        if(scheduler_only)continue;
        if(state.kind==2)
            record("system_cpu","runnable_without_competitor","Runnable",left,right,state.line(),state.end_line(),state.cpu());
        if(state.kind==5)
            record("storage_io","thread_io_wait","I/O wait",left,right,state.line(),state.end_line(),state.cpu());
        if(state.kind!=1||state.cpu()<0)continue;
        for(const auto& [family,limit]:{std::pair{"cpu_frequencies",false},std::pair{"cpu_frequency_limits",true}}) {
            const auto group=store.point_families().find(family);
            if(group==store.point_families().end())continue;
            const auto stream=group->second.find(state.cpu());
            if(stream==group->second.end())continue;
            const auto& points=stream->second;
            auto point=std::upper_bound(points.begin(),points.end(),left,
                [](I stamp,const auto& row){return stamp<row.stamp;});
            if(point!=points.begin())--point;
            for(;point!=points.end()&&point->stamp<right;++point) {
                const auto next=std::next(point);
                const I value=limit?point->b():point->a();
                if(value>0)record("frequency_thermal",limit?"running_at_cap":"running_at_frequency",
                    std::to_string(value)+" kHz",std::max(left,point->stamp),
                    std::min(right,next==points.end()?store.last:next->stamp),point->line(),state.line(),state.cpu());
            }
        }
    }
    auto scheduler=[&]() {
        Object result{{"intervals",std::move(state_intervals)}};
        I covered=0;
        for(std::size_t i=1;i<state_names.size();++i) {
            result.emplace(std::string(state_names[i])+"_ns",durations[i]);
            covered+=durations[i];
        }
        result.emplace("covered_ns",covered);
        return result;
    };
    if(depth) {
        auto times=scheduler();
        return Object{{"observation_id",frame.at("observation_id")},{"thread_id",tid},{"start_ns",start},
            {"end_ns",end},{"work",work.result(times.at("covered_ns").integer()==end-start,anchor)},{"scheduler",std::move(times)}};
    }
    if(scheduler_only)
        return Object{{"observation_id",frame.at("observation_id")},{"thread_id",tid},{"start_ns",start},
            {"end_ns",end},{"scheduler",scheduler()},{"families",std::move(families)}};
    // Project only named workload already identified by the native frame finding.
    // Use the intersection with Running and merge nested calls before publication.
    const auto& functions=store.function_rows(tid);
    for(const auto position:index.select_functions(tid,start,end,control.cancelled)) {
        const auto& row=functions[position];
        if(row.name()=="mm_vmscan_direct_reclaim"||row.name()=="mm_compaction")
            record("memory","thread_reclaim_or_compaction",row.name(),std::max(start,row.start()),
                std::min(end,row.end()),row.line,row.end_line);
        else if(analysis::gc_marker_kind(row.name())==0)
            record("memory","thread_gc_completion_wait",row.name(),std::max(start,row.start()),
                std::min(end,row.end()),row.line,row.end_line);
        if(row.name()!=frame.at("workload").text())continue;
        for(auto it=first_state;it!=last_state;++it)if(it->kind==1)
            record("application_cpu","function_running",row.name(),std::max({start,row.start(),it->start()}),
                std::min({end,row.end(),it->end()}),row.line,row.end_line,it->cpu());
    }
    for(const auto& [family,table]:{
        std::pair{analysis::ResourceMeasurementIndex::io,"io_intervals"},
        std::pair{analysis::ResourceMeasurementIndex::binder,"binder_pairs"},
        std::pair{analysis::ResourceMeasurementIndex::interrupts,"interrupt_intervals"}}) {
        const auto rows=store.event_rows(table);
        for(const auto position:index.select(family,scope,control.cancelled)) {
            const auto row=rows[position];
            const I left=std::max(start,row.at("start_ns").integer()),right=std::min(end,row.at("end_ns").integer());
            if(family==analysis::ResourceMeasurementIndex::interrupts) {
                const I cpu=row.at("cpu").integer(-1);
                if(cpu<0)continue;
                for(auto it=first_state;it!=last_state;++it)if(it->kind==1&&it->cpu()==cpu)
                    record("interrupts","same_cpu_running_overlap",row.at("family").text(),std::max(left,it->start()),
                        std::min(right,it->end()),row.at("entry_line").integer(-1),row.at("exit_line").integer(-1),cpu);
            } else if(family==analysis::ResourceMeasurementIndex::io&&row.at("issuer_tid").integer(-1)==tid) {
                for(auto it=first_state;it!=last_state;++it)if(it->kind==5)
                    record("storage_io","issuer_wait_overlap",row.at("dev").text(),std::max(left,it->start()),
                        std::min(right,it->end()),row.at("source_line").integer(-1),it->line());
            } else if(family==analysis::ResourceMeasurementIndex::binder&&
                      (row.at("sender_tid").integer(-1)==tid||row.at("receiver_tid").integer(-1)==tid)) {
                const auto lines=row.at("evidence_lines");
                const auto* refs=std::get_if<Array>(&lines.data);
                const auto label=(row.at("reply").integer(-1)==1?"Binder reply ":"Binder ")+
                    std::to_string(row.at("sender_tid").integer())+" → "+
                    std::to_string(row.at("receiver_tid").integer());
                record("ipc","thread_binder_endpoint",label,left,right,
                    refs&&!refs->empty()?refs->front().integer(-1):-1,refs&&refs->size()>1?refs->back().integer(-1):-1);
            }
        }
    }
    for(const auto position:index.select(analysis::ResourceMeasurementIndex::file_io,scope,control.cancelled)) {
        const auto& event=store.file_io_rows()[position];
        if(event.tid!=tid)continue;
        const auto* path=store.resource_path(event.path_id);
        for(auto it=first_state;it!=last_state;++it)if(it->kind==5)
            record("storage_io","file_operation_wait_overlap",path?*path:"",std::max({start,event.start,it->start()}),
                std::min({end,event.end,it->end()}),event.line,event.path_source_line);
    }
    Value display;
    const auto* pid=store.process_id(tid);
    const I token=frame.at("frame_id").integer(-1);
    const bool dependency=frame.at("query_kind").text()=="dependency";
    if(!dependency&&pid&&token>=0&&frame.at("frame_platform").text()=="aosp") {
        if(!presentation)presentation=std::make_unique<FramePresentationIndex>(store,control);
        display=presentation->validate(*pid,token,start,end,control);
    }
    Array content_paths;
    if(!dependency&&pid&&*pid>0) {
        auto& paths=submissions[*pid];
        if(!paths)paths=std::make_unique<ContentPathIndex>(store,control,*pid);
        const auto observed=paths->observe_presented(*pid,start,end,control);
        for(const auto& path:observed.at("paths").items()) {
            const auto& app=path.at("application_frame");
            if(!app.null()&&app.at("thread_id").integer()==tid&&
               app.at("start_ns").integer()==start&&app.at("end_ns").integer()==end)
                content_paths.push_back(path);
        }
    }
    Object totals;
    for(const auto& [name,evidence]:families) {
        std::map<std::pair<std::string,std::string>,std::vector<Span>> by_relation;
        for(const auto& row:evidence.items())
            by_relation[{row.at("relation").text(),row.at("object").text()}].emplace_back(
                row.at("start_ns").integer(),row.at("end_ns").integer());
        Array measured;
        for(auto& [key,spans]:by_relation) {
            I duration=0;
            for(const auto& [first,last]:interval_union(std::move(spans)))duration+=last-first;
            measured.emplace_back(Object{{"relation",key.first},{"object",key.second},{"duration_ns",duration}});
        }
        totals.emplace(name,std::move(measured));
    }
    Value result=Object{{"observation_id",frame.at("observation_id")},{"thread_id",tid},{"start_ns",start},{"end_ns",end},
        {"workload",frame.at("workload")},{"frame_id",frame.at("frame_id")},{"scheduler",scheduler()},
        {"trace_process_id",pid?Value(*pid):Value()},
        {"families",std::move(families)},{"totals",std::move(totals)},{"presentation",std::move(display)},
        {"content_paths",std::move(content_paths)}};
    if(frame.at("file_storage").integer()==1) {
        result["file_storage"]=storage_frame(store,index,tid,start,end,control);
        result["io_wait_callers"]=io_wait_callers(store,tid,start,end,control);
    }
    if(frame.at("runnable_detail").integer()==1)result["runnable_detail"]=runnable.frame(tid,start,end,control);
    const auto& workloads=frame.at("bottleneck_workloads");
    if(frame.at("resource_assessment").integer()==1||!workloads.null())
        result["resource_scope_metrics"]=scope_metrics(store,result);
    if(!workloads.null())result["bottleneck"]=frame_bottleneck(result,workloads);
    return result;
}

struct Total {
    I value=0, first_line=-1, last_line=-1;
    void add(I amount,I line) {
        value+=amount;
        if(line<0)return;
        if(first_line<0||line<first_line)first_line=line;
        last_line=std::max(last_line,line);
    }
};

inline Value measure(const facts::Store& store,const Value& configuration,const Value& source,
                     const Value& requests,const ControlView& control) {
    const auto check=[&] {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation resource query cancelled");
    };
    const auto application=configuration.at("application").text();
    auto platform=source.at("platform").text();
    if(platform.empty())platform=source.at("analysis_platform").text();
    const auto layer=platform=="guest"?"host_or_guest_unresolved":"native";
    facts::PackageIndex packages;
    packages.add(application);
    std::set<I> application_pids;
    for(const auto& [tid,name]:store.thread_names()) {
        const auto* pid=store.process_id(tid);
        if(!pid||*pid!=tid)continue;
        if(name.size()>facts::package_comm_length)packages.add(name);
        if(facts::same_application(name,application))application_pids.insert(tid);
    }
    I app_pid=application_pids.size()==1?*application_pids.begin():-1;
    if(app_pid>0) {
        const auto resolved=packages.resolve(application);
        if(resolved.empty()||packages.resolve(store.thread_names().at(app_pid))!=resolved)app_pid=-1;
    }
    analysis::ResourceMeasurementIndex index(store);
    RunnableEvidence runnable(store);
    std::unique_ptr<LifecycleFactsSource> locks;
    std::unique_ptr<FramePresentationIndex> presentation;
    std::map<I,std::unique_ptr<ContentPathIndex>> submissions;
    const auto& captures=store.metadata.at("fact_family_coverage");
    const auto& integrity=store.metadata.at("trace_integrity");
    Array windows;
    for(const auto& window:requests.items()) {
        check();
        const I lo=window.at("start_ns").integer(),hi=window.at("end_ns").integer();
        if(!window.at("trend_thread_id").null()) {
            windows.emplace_back(Object{{"id",window.at("id")},{"start_ns",lo},{"end_ns",hi},
                {"trend",resource_trend(store,index,window,app_pid,control)}});
            continue;
        }
        Array frames;
        if(const auto* requested=std::get_if<Array>(&window.at("frames").data))for(const auto& frame:*requested) {
            check();
            frames.emplace_back(frame_evidence(store,index,presentation,submissions,runnable,frame,lo,hi,control));
            if(frame.at("frame_depth").integer()==1) {
                frame_depth::enrich(frames.back(),store,index,runnable,locks,configuration,platform,control);
                continue;
            }
            const bool lock_scan=frame.at("lock_scan").integer()==1;
            if(lock_scan||frame.at("lock_detail").integer()==1) {
                if(!locks)locks=std::make_unique<LifecycleFactsSource>(store,configuration.at("explanation_policy"),control);
                const I waiter=frame.at("thread_id").integer(),start=frame.at("start_ns").integer(),end=frame.at("end_ns").integer();
                auto lifecycle=locks->query(waiter,{{waiter,start,end}},control);
                if(lock_scan) {
                    // Query normalized lock identities once per window. No peer or downstream investigation.
                    auto& result=frames.back();
                    const auto& calls=store.function_rows(waiter);
                    bool observed=false, incomplete=false;
                    auto it=std::lower_bound(calls.begin(),calls.end(),start,
                        [](const auto& call,I time){return call.start()<time;});
                    for(;it!=calls.end()&&it->start()<end;++it) {
                        if(it->asynchronous)continue;
                        observed|=it->closed;
                        if(!it->closed&&it->name().find("contention")!=std::string::npos)incomplete=true;
                    }
                    result["lock_scan_complete"]=observed&&!incomplete&&start>=store.first&&end<=store.last&&
                        integrity.at("status").text()!="loss_observed"&&
                        result.at("scheduler").at("covered_ns").integer()==end-start;
                    // A short baseline wait may not have qualified as a frame root.
                    // Apply the frame policy per marker, then union its blocking intervals by lock.
                    const auto& threshold=frame.at("lock_wait_min_ns");
                    using Lock=std::pair<std::string,std::string>;
                    std::map<std::tuple<Lock,I,I>,std::vector<Span>> markers;
                    Array hits;
                    for(const auto& edge:lifecycle.at("lock_owner_observations").items()) {
                        const auto& interval=edge.at("intervals").items().front();
                        if(!threshold.null()) {
                            const auto& group=edge.at("lock_group").items();
                            markers[{Lock{group[0].text(),group[1].text()},edge.at("start_ns").integer(),
                                     edge.at("end_ns").integer()}].emplace_back(
                                interval.at("start_ns").integer(),interval.at("end_ns").integer());
                        }
                        hits.emplace_back(Object{{"group",edge.at("lock_group")},{"start_ns",interval.at("start_ns")},
                            {"end_ns",interval.at("end_ns")},{"thread_id",edge.at("thread_id")},
                            {"owner_source",edge.at("owner_source")},{"thread_name",edge.at("thread_name")}});
                    }
                    result["lock_hits"]=std::move(hits);
                    if(!threshold.null()) {
                        const auto minimum=threshold.integer();
                        if(minimum<0)throw std::invalid_argument("negative minimum lock wait");
                        std::map<Lock,std::vector<Span>> groups;
                        for(auto& [key,spans]:markers) {
                            auto merged=interval_union(std::move(spans));
                            I duration=0;
                            for(const auto& [a,b]:merged)duration+=b-a;
                            if(duration<minimum)continue;
                            auto& waits=groups[std::get<0>(key)];
                            waits.insert(waits.end(),merged.begin(),merged.end());
                        }
                        Array totals;
                        for(auto& [lock,spans]:groups) {
                            I duration=0;
                            for(const auto& [a,b]:interval_union(std::move(spans)))duration+=b-a;
                            totals.emplace_back(Object{{"group",Array{lock.first,lock.second}},{"wait_ns",duration}});
                        }
                        result["lock_wait_groups"]=std::move(totals);
                    }
                    result["scheduler"]["intervals"]=Array{};
                    continue;
                }
                Array observations;
                for(auto edge:lifecycle.at("lock_owner_observations").items()) {
                    check();
                    const I tid=edge.at("thread_id").integer();
                    const auto& interval=edge.at("intervals").items().front();
                    const I a=interval.at("start_ns").integer(),b=interval.at("end_ns").integer();
                    edge["wait_ns"]=b-a;
                    // A wakeup identifies the peer only. Never use a guest TID as a host scheduler identity.
                    if(tid>0&&platform!="guest") {
                        const Value worker=Object{{"query_kind","dependency"},{"observation_id",frame.at("observation_id")},
                            {"thread_id",tid},{"start_ns",a},{"end_ns",b}};
                        const auto sample=frame_evidence(store,index,presentation,submissions,runnable,worker,a,b,control);
                        Object states;
                        for(const auto* key:{"covered_ns","running_ns","runnable_ns","sleep_ns","blocked_ns","io_wait_ns"})
                            states.emplace(key,sample.at("scheduler").at(key));
                        edge["peer_scheduler"]=std::move(states);
                        edge["peer_frequency"]=sample.at("totals").at("frequency_thermal");
                        Array priority;
                        const auto& points=store.point_rows("priorities",tid);
                        auto it=std::lower_bound(points.begin(),points.end(),start,
                            [](const auto& p,I stamp){return p.stamp<stamp;});
                        for(;it!=points.end()&&it->stamp<end;++it) {
                            check();
                            const auto phase=it->stamp<a?"before":it->stamp<b?"during":"after";
                            const auto origin=store.metadata.at("source_ref_kind").text()=="sqlite_row_id"?
                                "sched_slice":it->kind==0?"sched_switch":"sched_pi_setprio";
                            if(!priority.empty()&&priority.back().at("phase").text()==phase&&
                               priority.back().at("source").text()==origin&&priority.back().at("priority").integer()==it->a())continue;
                            priority.emplace_back(Object{{"phase",phase},{"stamp_ns",it->stamp},{"priority",it->a()},
                                {"source",origin},{"source_ref",it->line()}});
                        }
                        edge["peer_priority_observations"]=std::move(priority);
                        if(sample.at("scheduler").at("sleep_ns").integer()>0) {
                            auto downstream=locks->query(tid,{{tid,a,b}},control);
                            edge["downstream_locks"]=downstream.at("lock_owner_observations");
                        }
                    } else if(platform=="guest")edge["scheduler_scope"]="host_guest_identity_unverified";
                    observations.push_back(std::move(edge));
                }
                frames.back()["lock_observations"]=std::move(observations);
            }
        }
        if(window.at("evidence_only").integer()==1) {
            windows.emplace_back(Object{{"id",window.at("id")},{"start_ns",lo},{"end_ns",hi},
                {"families",Object{}},{"frames",std::move(frames)}});
            continue;
        }
        const auto duration=hi-lo;
        using Key=std::tuple<std::string,std::string,std::string,std::string>;
        std::map<Key,Total> totals;
        const auto add=[&](const std::string& family,const std::string& metric,
                           const std::string& object,const char* unit,I value,I line) {
            totals[{family,metric,object,unit}].add(value,line);
        };
        const auto overlap=[&](I start,I end){return std::max<I>(0,std::min(hi,end)-std::max(lo,start));};
        std::map<I,std::vector<Span>> busy,idle;
        std::map<I,Total> thread_time;
        std::map<I,I> cpu_line;
        // Store contains only known scheduler intervals. A missing state is
        // measurable as zero only when the whole main-thread window is covered.
        I main_until=lo,first_line=-1,last_line=-1,classified=0;
        bool continuous=true;
        for(const auto& [tid,rows]:store.state_threads()) {
            check();
            if(tid<=0)continue;
            const auto* pid=store.process_id(tid);
            const bool app=app_pid>0&&pid&&*pid==app_pid;
            for(auto it=std::lower_bound(rows.begin(),rows.end(),lo,[](const auto& row,I stamp){return row.end()<=stamp;});
                it!=rows.end()&&it->start()<hi;++it) {
                const auto& state=*it;
                const auto n=overlap(state.start(),state.end());
                if(!n)continue;
                if(state.kind==1&&state.cpu()>=0) {
                    busy[state.cpu()].emplace_back(std::max(lo,state.start()),std::min(hi,state.end()));
                    cpu_line.try_emplace(state.cpu(),state.line());
                    thread_time[tid].add(n,state.line());
                    if(app)add("application_cpu","running_cpu_ns",std::to_string(state.cpu()),"ns",n,state.line());
                }
                if(!app)continue;
                if(tid==app_pid) {
                    classified+=n;
                    continuous&=std::max(lo,state.start())==main_until;
                    if(main_until==lo)first_line=state.line();
                    main_until=std::min(hi,state.end());
                    last_line=state.end_line();
                }
                const auto role=tid==app_pid?"main":"worker";
                if(state.kind==1)add("application_cpu","running_ns",role,"ns",n,state.line());
                else if(state.kind==2)add("application_cpu","runnable_ns",role,"ns",n,state.line());
                else if(state.kind==5)add("storage_io","app_io_wait_ns",role,"ns",n,state.line());
            }
        }
        const bool main_complete=continuous&&main_until==hi&&integrity.at("status").text()!="loss_observed";
        // A switch-bounded gap is off CPU but it cannot classify Runnable.
        I off_cpu=0;
        if(!main_complete&&app_pid>0&&integrity.at("status").text()!="loss_observed") {
            const auto& gaps=store.point_rows("off_cpu_unknown",app_pid);
            auto gap=std::lower_bound(gaps.begin(),gaps.end(),lo,
                [](const auto& span,I time){return span.stamp<time;});
            if(gap!=gaps.begin())--gap;
            for(;gap!=gaps.end()&&gap->stamp<hi;++gap)off_cpu+=overlap(gap->stamp,gap->a());
        }
        const bool running_only=off_cpu>0&&classified==duration-off_cpu&&classified>0;
        if(running_only)
            totals.try_emplace(Key{"application_cpu","running_ns","main","ns"},Total{0,first_line,last_line});
        if(main_complete) {
            for(const auto metric:{"running_ns","runnable_ns"})
                totals.try_emplace(Key{"application_cpu",metric,"main","ns"},Total{0,first_line,last_line});
        }
        for(const auto row:store.event_rows("scheduler_idle_intervals")) {
            const auto start=row.at("start_ns").integer(),end=row.at("end_ns").integer();
            if(overlap(start,end)) {
                const auto cpu=row.at("cpu").integer();
                idle[cpu].emplace_back(std::max(lo,start),std::min(hi,end));
                cpu_line.try_emplace(cpu,row.at("entry_line").integer(-1));
            }
        }
        const auto length=[](std::vector<Span> spans) {
            I result=0;
            for(const auto& [first,last]:interval_union(std::move(spans)))result+=last-first;
            return result;
        };
        for(const auto& [cpu,line]:cpu_line) {
            auto coverage=busy[cpu];
            coverage.insert(coverage.end(),idle[cpu].begin(),idle[cpu].end());
            const auto object=std::to_string(cpu);
            add("system_cpu","busy_ns",object,"ns",length(std::move(busy[cpu])),line);
            add("system_cpu","idle_ns",object,"ns",length(std::move(idle[cpu])),line);
            add("system_cpu","observed_ns",object,"ns",length(std::move(coverage)),line);
        }
        std::vector<std::pair<I,Total>> ranked(thread_time.begin(),thread_time.end());
        const auto top=std::min<std::size_t>(10,ranked.size());
        std::partial_sort(ranked.begin(),ranked.begin()+top,ranked.end(),[](const auto& a,const auto& b) {
            return a.second.value!=b.second.value?a.second.value>b.second.value:a.first<b.first;
        });
        for(std::size_t j=0;j<top;++j) {
            const auto& [tid,total]=ranked[j];
            const auto* name=store.thread_name(tid);
            // Trace-local TIDs are retained and are not cross-Trace identities.
            add("system_cpu","thread_running_ns",(name?*name:"?")+" (TID "+std::to_string(tid)+")",
                "ns",total.value,total.first_line);
        }

        for(const auto& family:{"cpu_frequencies","cpu_frequency_limits","cpu_limit_temperatures"}) {
            const auto found=store.point_families().find(family);
            if(found==store.point_families().end())continue;
            const bool temperature=std::string_view(family)=="cpu_limit_temperatures";
            const bool cap=std::string_view(family)=="cpu_frequency_limits";
            for(const auto& [sensor,points]:found->second) {
                check();
                if(temperature&&sensor!=0)continue; // Only shell_frame_temp has this unit contract.
                auto it=std::upper_bound(points.begin(),points.end(),lo,[](I stamp,const auto& point){return stamp<point.stamp;});
                if(it!=points.begin())--it;
                for(;it!=points.end()&&it->stamp<hi;++it) {
                    const auto next=std::next(it);
                    const auto n=overlap(it->stamp,next==points.end()?store.last:next->stamp);
                    if(!n)continue;
                    const auto value=cap?it->b():it->a();
                    const auto object=temperature?"shell_frame_temp":std::to_string(sensor);
                    add("frequency_thermal",temperature?"shell_temperature_residence_ns":cap?"cap_residence_ns":"frequency_residence_ns",
                        object+" / "+std::to_string(value)+(temperature?" m°C":" kHz"),"ns",n,it->line());
                }
            }
        }

        const std::vector<Span> range{{lo,hi}};
        for(const auto& [family,table,name,time,count]:{
            std::tuple{analysis::ResourceMeasurementIndex::io,"io_intervals","storage_io","device_service_ns","device_completions"},
            std::tuple{analysis::ResourceMeasurementIndex::binder,"binder_pairs","ipc","delivery_ns","delivered_transactions"},
            std::tuple{analysis::ResourceMeasurementIndex::interrupts,"interrupt_intervals","interrupts","cpu_handler_ns","handler_starts"}}) {
            const auto rows=store.event_rows(table);
            std::map<std::string,std::vector<Span>> interrupt_ranges;
            std::map<std::string,I> interrupt_lines;
            for(const auto position:index.select(family,range,control.cancelled)) {
                const auto row=rows[position];
                const auto start=row.at("start_ns").integer(),end=row.at("end_ns").integer();
                auto line=row.at(family==analysis::ResourceMeasurementIndex::interrupts?"entry_line":"source_line").integer(-1);
                if(family==analysis::ResourceMeasurementIndex::binder) {
                    const auto lines=row.at("evidence_lines");
                    if(const auto* refs=std::get_if<Array>(&lines.data);refs&&!refs->empty())line=refs->front().integer(-1);
                }
                const auto cpu=std::to_string(row.at("cpu").integer());
                const auto object=family==analysis::ResourceMeasurementIndex::io?row.at("dev").text():
                    family==analysis::ResourceMeasurementIndex::interrupts?row.at("family").text()+" / CPU "+cpu:"";
                if(family==analysis::ResourceMeasurementIndex::interrupts) {
                    interrupt_ranges[object].emplace_back(std::max(start,lo),std::min(end,hi));
                    interrupt_lines.try_emplace(object,line);
                } else if(family==analysis::ResourceMeasurementIndex::io|| (lo<=start&&end<hi)) {
                    add(name,time,object,"ns",overlap(start,end),line);
                }
                const bool starts=family==analysis::ResourceMeasurementIndex::interrupts;
                if((starts&&lo<=start&&start<hi)||(!starts&&lo<=end&&end<hi))add(name,count,object,"count",1,line);
            }
            for(auto& [object,spans]:interrupt_ranges)add(name,time,object,"ns",length(std::move(spans)),interrupt_lines.at(object));
        }
        for(const auto row:store.event_rows("present_signals")) {
            const auto stamp=row.at("timestamp_ns").integer(-1);
            if(stamp>=lo&&stamp<hi)add("display","present_signals","observed","count",1,row.at("source_line").integer(-1));
        }
        for(const auto& [tid,rows]:store.function_threads()) {
            check();
            const auto* pid=store.process_id(tid);
            if(app_pid<0||!pid||*pid!=app_pid)continue;
            for(const auto& row:rows) {
                if(row.start()>=hi)break;
                if(!row.closed||row.asynchronous||row.end()<=lo)continue;
                // Only explicit captured kernel span names qualify. Do not promote
                // runtime GC or a wake from a reclaim worker to direct reclaim.
                if(row.name()=="mm_vmscan_direct_reclaim"||row.name()=="mm_compaction")
                    add("memory","explicit_application_span_ns",row.name(),"ns",overlap(row.start(),row.end()),row.line);
            }
        }
        Object families;
        for(const auto name:dimensions)
            families.emplace(name,Object{{"status","unavailable"},{"metrics",Array{}}});
        families.at("application_cpu")["main_scheduler_coverage"]=main_complete?"complete":"incomplete";
        if(running_only)families.at("application_cpu")["main_running_coverage"]="complete";
        for(const auto& [key,total]:totals) {
            const auto& [family,metric,object,unit]=key;
            auto& entry=families.at(family);
            entry["status"]="observed";
            entry["metrics"].push(Object{{"metric",metric},{"object",object},{"unit",unit},{"value",total.value},
                {"per_second",double(total.value)*1e9/double(duration)},
                {"first_source_line",total.first_line},{"last_source_line",total.last_line}});
        }
        windows.emplace_back(Object{{"id",window.at("id")},{"start_ns",lo},{"end_ns",hi},
            {"families",std::move(families)},{"frames",std::move(frames)}});
    }
    Object result{{"schema","native-operation-resource-windows/1"},{"source_id",source.at("source_id")},
        {"platform",platform},{"layer",layer},{"application_pid",app_pid<0?Value():Value(app_pid)},
        {"capture_coverage",captures},{"trace_integrity",integrity},{"windows",std::move(windows)}};
    if(app_pid>0&&store.thread_names().at(app_pid)!=application)
        result["application_comm"]=store.thread_names().at(app_pid);
    return result;
}

inline Value compare(const Value& request,const ControlView& control) {
    Array windows;
    for(const auto& window:request.items()) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation resource comparison cancelled");
        const auto& a=window.at("target");
        const auto& b=window.at("baseline");
        Object families;
        for(const auto name:dimensions) {
            const auto target=a.null()?Value():a.at("families").at(name);
            const auto baseline=b.null()?Value():b.at("families").at(name);
            Array deltas;
            const bool full=window.at("compatible_layer").integer()!=0;
            const bool guest_main=window.at("guest_main_pair").integer()!=0;
            if(!target.null()&&!baseline.null()&&(full||guest_main)) {
                using Key=std::tuple<std::string,std::string,std::string>;
                const auto key=[](const auto& row)->Key {
                    return {row.at("metric").text(),row.at("object").text(),row.at("unit").text()};
                };
                std::map<Key,const Value*> candidates;
                for(const auto& row:baseline.at("metrics").items())candidates.emplace(key(row),&row);
                for(const auto& row:target.at("metrics").items()) {
                    const auto& [metric,object,unit]=key(row);
                    if(metric=="thread_running_ns")continue;
                    const bool main_cpu=object=="main"&&(metric=="running_ns"||metric=="runnable_ns");
                    if(!full&&!main_cpu)continue;
                    const auto covered=[running=metric=="running_ns"](const Value& family) {
                        return family.at("main_scheduler_coverage").text()=="complete"||
                            (running&&family.at("main_running_coverage").text()=="complete");
                    };
                    if(main_cpu&&(!covered(target)||!covered(baseline)))continue;
                    const auto found=candidates.find({metric,object,unit});
                    if(found==candidates.end())continue;
                    const auto& ref=*found->second;
                    deltas.emplace_back(Object{{"metric",metric},{"object",object},{"unit",unit},
                        {"delta",row.at("value").integer()-ref.at("value").integer()},
                        {"target",row.at("value")},{"baseline",ref.at("value")}});
                }
            }
            families.emplace(name,Object{{"target",target},{"baseline",baseline},{"shared_metrics",std::move(deltas)}});
        }
        windows.emplace_back(Object{{"execution_id",window.at("execution_id")},{"index",window.at("index")},
            {"windows",window.at("windows")},{"families",std::move(families)},
            {"frames",Object{{"target",a.null()?Value():a.at("frames")},
                             {"baseline",b.null()?Value():b.at("frames")}}}});
    }
    return Object{{"schema","native-operation-resource-comparison/1"},{"stages",std::move(windows)}};
}
}
