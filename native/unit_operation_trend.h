#pragma once

#include "analysis_unit_contract.h"
#include "analysis_evidence.h"
#include "interval_sets.h"
#include "resource_measurement_index.h"
#include <chrono>
#include <unordered_map>

namespace perfsage::unit::operation_resources {

// All lanes share the same half-open grid. Do not invoke stage or frame diagnosis per bin.
inline Value resource_trend(const facts::Store& store,analysis::ResourceMeasurementIndex& index,
                            const Value& window,I app_pid,const ControlView& control) {
    using facts::Array;
    using facts::Object;
    const auto begin=std::chrono::steady_clock::now();
    constexpr I width=100000000;
    const I lo=window.at("start_ns").integer(),hi=window.at("end_ns").integer();
    const I main=window.at("trend_thread_id").integer();
    if(lo<store.first||hi>store.last||store.metadata.at("trace_integrity").at("status").text()=="loss_observed")
        return Object{{"status","incomplete_trace"}};
    if(main<=0||app_pid!=main)
        return Object{{"status","unverified_main_thread"}};
    const auto count=std::size_t((hi-lo+width-1)/width);
    const auto check=[&] {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation resource trend cancelled");
    };
    struct Bin {
        I main_known=0,main_cpu=0,ready=0,io=0,workers=0,worker_ready=0;
        I temperature=0,temp_time=0,reclaim=0,gc=0,gc_wait=0,requests=0,read=0,write=0,unknown=0,device=0;
        std::unordered_map<I,I> other;
    };
    struct Cpu {I busy=0,observed=0,app=0,main=0,hz_ns=0,hz_time=0,cap_ns=0,cap_time=0;};
    std::vector<Bin> bins(count);
    std::map<I,std::vector<Cpu>> cpus;
    std::map<I,std::vector<Span>> busy,idle;
    std::map<I,I> processes;
    auto distribute=[&](I a,I b,auto add) {
        a=std::max(a,lo);b=std::min(b,hi);
        while(a<b) {
            const auto pos=(a-lo)/width;
            const auto end=std::min(b,lo+(pos+1)*width);
            add(std::size_t(pos),end-a);
            a=end;
        }
    };
    for(const auto& entry:store.state_threads()) {
        check();
        const auto tid=entry.first;
        const auto& rows=entry.second;
        if(tid<=0)continue;
        const auto* id=store.process_id(tid);
        const I pid=id?*id:-1;
        const bool app=tid==main||pid==main;
        auto it=std::lower_bound(rows.begin(),rows.end(),lo,[](const auto& s,I t){return s.end()<=t;});
        for(;it!=rows.end()&&it->start()<hi;++it) {
            const I a=std::max(lo,it->start()),b=std::min(hi,it->end());
            if(a>=b||it->kind<=0)continue;
            if(it->kind==1&&it->cpu()>=0) {
                busy[it->cpu()].emplace_back(a,b);
                if(!app&&pid>0)processes[pid]+=b-a;
            }
            if(!app&&it->kind!=1)continue;
            distribute(a,b,[&](std::size_t n,I dt){
                auto& bin=bins[n];
                if(!app) {
                    if(pid>0)bin.other[pid]+=dt;
                    return;
                }
                if(tid==main) {
                    bin.main_known+=dt;
                    if(it->kind==1)bin.main_cpu+=dt;
                    if(it->kind==2)bin.ready+=dt;
                    if(it->kind==5)bin.io+=dt;
                } else if(it->kind==1)bin.workers+=dt;
                else if(it->kind==2)bin.worker_ready+=dt;
                if(it->kind==1&&it->cpu()>=0) {
                    auto& cpu=cpus.try_emplace(it->cpu(),count).first->second[n];
                    cpu.app+=dt;
                    if(tid==main)cpu.main+=dt;
                }
            });
        }
    }
    std::size_t idle_count=0;
    for(const auto row:store.event_rows("scheduler_idle_intervals")) {
        if((idle_count++&4095u)==0)check();
        const I a=std::max(lo,row.at("start_ns").integer()),b=std::min(hi,row.at("end_ns").integer());
        if(a<b)idle[row.at("cpu").integer()].emplace_back(a,b);
    }
    for(const auto& row:idle)busy.try_emplace(row.first);
    for(auto& entry:busy) {
        check();
        const auto cpu=entry.first;
        auto& cells=cpus.try_emplace(cpu,count).first->second;
        auto spans=interval_union(std::move(entry.second));
        for(const auto& span:spans)distribute(span.first,span.second,[&](std::size_t n,I dt){cells[n].busy+=dt;});
        spans.insert(spans.end(),idle[cpu].begin(),idle[cpu].end());
        for(const auto& span:interval_union(std::move(spans)))
            distribute(span.first,span.second,[&](std::size_t n,I dt){cells[n].observed+=dt;});
    }
    for(const auto* family:{"cpu_frequencies","cpu_frequency_limits"}) {
        auto stream=store.point_families().find(family);
        if(stream==store.point_families().end())continue;
        const bool cap=std::string_view(family)=="cpu_frequency_limits";
        for(const auto& entry:stream->second) {
            check();
            const auto& rows=entry.second;
            auto& cells=cpus.try_emplace(entry.first,count).first->second;
            auto it=std::upper_bound(rows.begin(),rows.end(),lo,[](I t,const auto& p){return t<p.stamp;});
            if(it!=rows.begin())--it;
            for(;it!=rows.end()&&it->stamp<hi;++it) {
                const I value=cap?it->b():it->a();
                if(value<=0)continue;
                distribute(it->stamp,std::next(it)==rows.end()?hi:std::next(it)->stamp,[&](std::size_t n,I dt){
                    if(cap){cells[n].cap_ns+=value*dt;cells[n].cap_time+=dt;}
                    else {cells[n].hz_ns+=value*dt;cells[n].hz_time+=dt;}
                });
            }
        }
    }
    const auto temp=store.point_families().find("cpu_limit_temperatures");
    if(temp!=store.point_families().end()&&temp->second.count(0)) {
        const auto& points=temp->second.at(0);
        for(auto it=points.begin();it!=points.end()&&it->stamp<hi;++it)
            distribute(it->stamp,std::next(it)==points.end()?hi:std::next(it)->stamp,[&](std::size_t n,I dt){
                bins[n].temperature+=it->a()*dt;bins[n].temp_time+=dt;
            });
    }
    const auto blocks=store.event_rows("block_requests");
    const std::vector<Span> completion_range{{std::max<I>(0,lo-1),hi}};
    for(const auto pos:index.select(analysis::ResourceMeasurementIndex::block_requests,completion_range,control.cancelled)) {
        const auto row=blocks[pos];
        const auto a=row.at("start_ns").integer(-1),b=row.at("end_ns").integer(-1);
        if(a<0||b<a)continue;
        distribute(a,b,[&](std::size_t n,I dt){bins[n].device+=dt;});
        if(b<lo||b>=hi)continue;
        auto& cell=bins[std::size_t((b-lo)/width)];
        ++cell.requests;
        const auto bytes=row.at("length_bytes").integer(-1),direction=row.at("direction").integer(-1);
        if(bytes<0||(direction!=0&&direction!=1))++cell.unknown;
        else if(direction==0)cell.read+=bytes;
        else if(direction==1)cell.write+=bytes;
    }
    bool markers=false;
    std::unordered_map<std::string_view,int> kinds;
    for(const auto& entry:store.function_threads()) {
        const auto* pid=store.process_id(entry.first);
        if(entry.first!=main&&(!pid||*pid!=main))continue;
        check();
        const auto& calls=entry.second;
        std::array<std::vector<Span>,3> intervals;
        for(const auto pos:index.select_functions(entry.first,lo,hi,control.cancelled)) {
            const auto& call=calls[pos];
            markers=true;
            auto memo=kinds.try_emplace(call.name(),-1);
            if(memo.second) {
                const int gc=analysis::gc_marker_kind(call.name());
                memo.first->second=call.name()=="mm_vmscan_direct_reclaim"||call.name()=="mm_compaction"?0:
                    gc==0?2:gc>0?1:-1;
            }
            if(memo.first->second>=0)intervals[memo.first->second].emplace_back(call.start(),call.end());
        }
        for(std::size_t i=0;i<intervals.size();++i)
            for(const auto& span:interval_union(std::move(intervals[i])))
                distribute(span.first,span.second,[&](std::size_t n,I dt){
                    if(i==0)bins[n].reclaim+=dt;
                    else if(i==1)bins[n].gc+=dt;
                    else bins[n].gc_wait+=dt;
                });
    }
    Array cores,samples,top;
    const auto* topology=store.metadata_family("cpu_capacity_topology");
    for(const auto& entry:cpus) {
        Array cells;
        for(const auto& c:entry.second)
            cells.emplace_back(Array{c.busy,c.observed,c.app,c.main,c.hz_ns,c.hz_time,c.cap_ns,c.cap_time});
        Value capacity;
        if(topology) {
            const auto& row=topology->at(std::to_string(entry.first));
            if(!row.null())capacity=row.at("capacity");
        }
        cores.emplace_back(Object{{"cpu",entry.first},{"capacity",capacity},{"bins",std::move(cells)}});
    }
    std::vector<std::pair<I,I>> ranked(processes.begin(),processes.end());
    std::partial_sort(ranked.begin(),ranked.begin()+std::min<std::size_t>(5,ranked.size()),ranked.end(),
        [](auto a,auto b){return a.second>b.second||(a.second==b.second&&a.first<b.first);});
    ranked.resize(std::min<std::size_t>(5,ranked.size()));
    for(const auto& p:ranked) {
        const auto* name=store.thread_name(p.first);
        top.emplace_back(Object{{"pid",p.first},{"name",name?*name:"?"},{"running_ns",p.second}});
    }
    for(const auto& b:bins) {
        Array others;
        for(const auto& p:ranked) {
            const auto found=b.other.find(p.first);
            others.emplace_back(found==b.other.end()?I(0):found->second);
        }
        samples.emplace_back(Array{b.main_known,b.main_cpu,b.ready,b.io,b.workers,b.worker_ready,b.reclaim,b.gc,b.gc_wait,
            b.requests,b.read,b.write,b.unknown,b.device,b.temperature,b.temp_time,std::move(others)});
    }
    return Object{{"status","observed"},{"step_ns",width},{"cores",std::move(cores)},{"bins",std::move(samples)},
        {"processes",std::move(top)},{"app_markers",markers},{"native_us",I(std::chrono::duration_cast<std::chrono::microseconds>(
            std::chrono::steady_clock::now()-begin).count())}};
}

} // namespace perfsage::unit::operation_resources
