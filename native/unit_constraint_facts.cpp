#include "unit_constraint_facts.h"
#include <algorithm>
#include <regex>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using facts::Object;using facts::Array;
const Value& field(const Value& value,const std::string& key){static const Value absent;
    return std::holds_alternative<Object>(value.data)?value.at(key):absent;}
const Array& rows(const Value& value){static const Array empty;const auto* array=std::get_if<Array>(&value.data);return array?*array:empty;}
void poll(const ControlView& control){if(control.cancelled&&*control.cancelled)throw std::runtime_error("native analysis cancelled");}
Value snapshot(const std::string& raw){
    std::vector<std::string> parts;std::size_t begin=0;
    while(true){const auto comma=raw.find(',',begin);parts.push_back(raw.substr(begin,comma==std::string::npos?comma:comma-begin));if(comma==std::string::npos)break;begin=comma+1;}
    static const std::regex mask_pattern(R"((?:0x)?[0-9a-fA-F]{1,16})"),number_pattern(R"([0-9]{1,7})");
    if(parts.size()<5||parts.size()>7||parts.back().empty()||!std::regex_match(parts[0],mask_pattern))return {};
    std::vector<I> values;for(std::size_t i=1;i<std::min(parts.size(),std::size_t(6));++i){if(!std::regex_match(parts[i],number_pattern))return {};values.push_back(std::stoll(parts[i]));}
    const auto mask=std::stoull(parts[0],nullptr,16);
    if(!mask||values[0]>1024||values[1]>3||values[2]>1||values[3]>4||(values.size()==5&&values[4]>15))return {};
    Array cpus;for(unsigned cpu=0;cpu<64;++cpu)if(mask&(std::uint64_t(1)<<cpu))cpus.emplace_back(I(cpu));
    return Object{{"raw",raw},{"format",parts.size()==7?"harmony_next_info_7":"harmony_next_info_5_6"},{"allowed_cpus",std::move(cpus)},
        {"load",values[0]},{"sched_group",values[1]},{"ices_boost",bool(values[2])},{"smt_expel",values[3]},
        {"cgroup_id",values.size()==5?Value(values[4]):Value()}};
}
}
ConstraintFactsSource::ConstraintFactsSource(const facts::Store& store,const ControlView& control):store_(&store){
    std::size_t count=0;for(const auto& thread:store.state_threads())for(const auto& state:thread.second){
        if((count++&4095u)==0u)poll(control);if(state.kind==1&&state.cpu>=0)running_[state.cpu].push_back({&state,thread.first});}
    for(auto& cpu:running_){poll(control);std::stable_sort(cpu.second.begin(),cpu.second.end(),[](const auto& a,const auto& b){
        if(a.state->start!=b.state->start)return a.state->start<b.state->start;
        if(a.state->end!=b.state->end)return a.state->end<b.state->end;return a.tid<b.tid;});}
    int source=0;
    for(const auto* family:{"cpu_idle_intervals","scheduler_idle_intervals"}){
        for(const auto row:store.event_rows(family)){
            if((count++&4095u)==0u)poll(control);idle_[{row.at("cpu").integer(-1),source}].push_back(row);}
        ++source;
    }
    for(auto& cpu:idle_)std::stable_sort(cpu.second.begin(),cpu.second.end(),[](const auto& a,const auto& b){return a.at("start_ns").integer()<b.at("start_ns").integer();});
}
Value ConstraintFactsSource::query(I tid,const std::vector<ThreadRange>& spans,const ControlView& control) const{
    const auto* family=store_->metadata_family("next_info");if(!family)return Object{};
    const auto& points=rows(field(*family,std::to_string(tid)));if(points.empty())return Object{};
    const bool from_raw_supplement=store_->metadata_family("raw_metadata_supplement")!=nullptr;
    const auto* topology=store_->metadata_family("cpu_capacity_topology");
    const bool ordered_clusters=store_->metadata.at("cpu_capacity_cluster_order").text()=="ascending_cpu_id";
    Array epochs,occupancy,waits,idles,placements;
    const auto stamp=[](const Value& point){return rows(point).empty()?I(-1):rows(point)[0].integer(-1);};
    const auto by_stamp=[&](const auto& point,I time){return stamp(point)<time;};
    if(topology||ordered_clusters) {
        const auto& states=store_->state_rows(tid);
        for(const auto& span:spans) {
            auto state=std::lower_bound(states.begin(),states.end(),span.start_ns,[](const auto& row,I time){return row.end<=time;});
            std::size_t scanned=0;
            for(;state!=states.end()&&state->start<span.end_ns;++state) {
                if((scanned++&4095u)==0u)poll(control);
                if(state->kind!=1||state->cpu<0)continue;
                const auto point=std::lower_bound(points.begin(),points.end(),state->start,by_stamp);
                if(point==points.end()||stamp(*point)!=state->start||rows(*point).size()<3)continue;
                const auto next=std::next(point);
                if(next!=points.end()&&stamp(*next)==state->start)continue;
                const auto mask=snapshot(rows(*point)[1].text());
                if(mask.null())continue;
                const auto start=std::max(span.start_ns,state->start),end=std::min(span.end_ns,state->end);
                if(end<=start)continue;
                placements.emplace_back(Object{{"cpu",state->cpu},{"start_ns",start},{"end_ns",end},
                    {"switch_in_ns",state->start},{"scheduler_reference",state->line},
                    {"scheduler_reference_kind",store_->metadata.at("source_ref_kind").text()},
                    {"next_info_source_line",rows(*point)[2]},{"next_info",mask}});
            }
        }
    }
    for(const auto& span:spans){poll(control);
        auto first=std::upper_bound(points.begin(),points.end(),span.start_ns,[&](I t,const auto& point){return t<stamp(point);});if(first!=points.begin())--first;
        auto stop=std::lower_bound(points.begin(),points.end(),span.end_ns,[&](const auto& point,I t){return stamp(point)<t;});if(stop!=points.end())++stop;
        for(auto left=first;left!=stop;){auto right=std::next(left);if(right==stop)break;
            const auto& a=rows(*left);const auto& b=rows(*right);
            if(a.size()>=3&&b.size()>=3&&stamp(*left)<span.end_ns&&stamp(*right)>span.start_ns){
                auto parsed=snapshot(a[1].text());
                const bool changed=a[1].text()!=b[1].text();
                if(!parsed.null()&&changed){
                    const auto end_snapshot=snapshot(b[1].text());
                    if(end_snapshot.null()||parsed.at("format").text()!=end_snapshot.at("format").text()||
                        parsed.at("allowed_cpus").json()!=end_snapshot.at("allowed_cpus").json())parsed={};
                    else parsed["end_snapshot"]=end_snapshot;
                }
                const I start=std::max(span.start_ns,stamp(*left)),end=std::min(span.end_ns,stamp(*right));
                if(!parsed.null()&&end>start){
                    parsed["start_ns"]=start;parsed["end_ns"]=end;parsed["source_lines"]=Array{a[2],b[2]};
                    if(from_raw_supplement)parsed["source_ref_kind"]="source_line";
                    epochs.push_back(std::move(parsed));}}
            left=right;
        }
    }
    Object context;
    if(!epochs.empty()&&!topology&&!ordered_clusters)
        context["running_capacity_evidence_status"]="cpu_capacity_topology_not_recorded";
    if(!placements.empty()) {
        if(topology)context["cpu_capacity_topology"]=*topology;
        context["constraint_running_placements"]=std::move(placements);
    }
    if(epochs.empty())return context;
    for(const auto& span:spans){poll(control);
        for(const auto& cpu:running_){const auto& states=cpu.second;
            auto first=std::upper_bound(states.begin(),states.end(),span.start_ns,[](I t,const auto& row){return t<row.state->start;});if(first!=states.begin())--first;
            for(;first!=states.end()&&first->state->start<span.end_ns;++first)if(first->state->end>span.start_ns)
                occupancy.emplace_back(Object{{"cpu",cpu.first},{"thread_id",first->tid},{"start_ns",std::max(span.start_ns,first->state->start)},{"end_ns",std::min(span.end_ns,first->state->end)}});
        }
        const auto& states=store_->state_rows(tid);auto first=std::lower_bound(states.begin(),states.end(),span.start_ns,[](const auto& row,I t){return row.end<=t;});
        for(;first!=states.end()&&first->start<span.end_ns;++first)if(first->kind==2)
            waits.emplace_back(Object{{"start_ns",std::max(span.start_ns,first->start)},{"end_ns",std::min(span.end_ns,first->end)}});
        for(const auto& cpu:idle_){const auto& idle=cpu.second;
            auto first=std::upper_bound(idle.begin(),idle.end(),span.start_ns,[](I t,const auto& row){return t<row.at("start_ns").integer();});if(first!=idle.begin())--first;
            for(;first!=idle.end();++first){const auto& row=*first;const I start=row.at("start_ns").integer(),end=row.at("end_ns").integer();if(start>=span.end_ns)break;
                if(end>span.start_ns){auto clipped=row.project();clipped["start_ns"]=std::max(span.start_ns,start);clipped["end_ns"]=std::min(span.end_ns,end);idles.push_back(std::move(clipped));}}}
    }
    context["next_info_epochs"]=std::move(epochs);
    context["constraint_cpu_running"]=std::move(occupancy);
    context["constraint_runnable_intervals"]=std::move(waits);
    context["constraint_cpu_idle"]=std::move(idles);
    return context;
}
}
