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
    if((parts.size()!=5&&parts.size()!=6)||!std::regex_match(parts[0],mask_pattern))return {};
    std::vector<I> values;for(std::size_t i=1;i<parts.size();++i){if(!std::regex_match(parts[i],number_pattern))return {};values.push_back(std::stoll(parts[i]));}
    const auto mask=std::stoull(parts[0],nullptr,16);
    if(!mask||values[0]>1024||values[1]>3||values[2]>1||values[3]>4||(values.size()==5&&values[4]>15))return {};
    Array cpus;for(unsigned cpu=0;cpu<64;++cpu)if(mask&(std::uint64_t(1)<<cpu))cpus.emplace_back(I(cpu));
    return Object{{"raw",raw},{"format","harmony_next_info_5_6"},{"allowed_cpus",std::move(cpus)},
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
    for(const auto row:store.event_rows("cpu_idle_intervals")){
        if((count++&4095u)==0u)poll(control);idle_[row.at("cpu").integer(-1)].push_back(row);}
    for(auto& cpu:idle_)std::stable_sort(cpu.second.begin(),cpu.second.end(),[](const auto& a,const auto& b){return a.at("start_ns").integer()<b.at("start_ns").integer();});
}
Value ConstraintFactsSource::query(I tid,const std::vector<ThreadRange>& spans,const ControlView& control) const{
    const auto* family=store_->metadata_family("next_info");if(!family)return Object{};
    const auto& points=rows(field(*family,std::to_string(tid)));if(points.empty())return Object{};
    Array epochs,occupancy,waits,idles;
    const auto stamp=[](const Value& point){return rows(point).empty()?I(-1):rows(point)[0].integer(-1);};
    for(const auto& span:spans){poll(control);
        auto first=std::upper_bound(points.begin(),points.end(),span.start_ns,[&](I t,const auto& point){return t<stamp(point);});if(first!=points.begin())--first;
        auto stop=std::lower_bound(points.begin(),points.end(),span.end_ns,[&](const auto& point,I t){return stamp(point)<t;});if(stop!=points.end())++stop;
        for(auto left=first;left!=stop;){auto right=std::next(left);if(right==stop)break;
            const auto& a=rows(*left);const auto& b=rows(*right);
            if(a.size()>=3&&b.size()>=3&&stamp(*left)<span.end_ns&&stamp(*right)>span.start_ns&&a[1].text()==b[1].text()){
                auto parsed=snapshot(a[1].text());const I start=std::max(span.start_ns,stamp(*left)),end=std::min(span.end_ns,stamp(*right));
                if(!parsed.null()&&end>start){parsed["start_ns"]=start;parsed["end_ns"]=end;parsed["source_lines"]=Array{a[2],b[2]};epochs.push_back(std::move(parsed));}}
            left=right;
        }
    }
    if(epochs.empty())return Object{};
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
    return Object{{"next_info_epochs",std::move(epochs)},{"constraint_cpu_running",std::move(occupancy)},
        {"constraint_runnable_intervals",std::move(waits)},{"constraint_cpu_idle",std::move(idles)}};
}
}
