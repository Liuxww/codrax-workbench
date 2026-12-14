#include "unit_constraint_facts.h"
#include "cpu_frequency_domains.h"
#include <algorithm>
#include <cmath>
#include <regex>
#include <set>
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
const std::vector<ConstraintFactsSource::Running>& ConstraintFactsSource::running_on(I cpu) const {
    static const std::vector<Running> empty;
    const auto found=running_.find(cpu);
    return found==running_.end()?empty:found->second;
}

const std::vector<facts::MetadataRow>& ConstraintFactsSource::scheduler_idle_on(I cpu) const {
    static const std::vector<facts::MetadataRow> empty;
    const auto found=idle_.find({cpu,1});
    return found==idle_.end()?empty:found->second;
}

Value ConstraintFactsSource::bracketed_cpu_mask(I tid,I start,I end) const {
    const auto* family=store_->metadata_family("next_info");
    if(!family)return {};
    const auto& points=rows(field(*family,std::to_string(tid)));
    const auto after=std::upper_bound(points.begin(),points.end(),start,
        [](I stamp,const auto& point){return stamp<rows(point)[0].integer();});
    if(after==points.begin()||after==points.end()||rows(*after)[0].integer()!=end)return {};
    const auto& before=rows(*std::prev(after));
    const auto& resume=rows(*after);
    auto initial=snapshot(before[1].text());
    const auto last=snapshot(resume[1].text());
    if(initial.null()||last.null()||initial.at("format").text()!=last.at("format").text()||
       initial.at("allowed_cpus").json()!=last.at("allowed_cpus").json())return {};
    initial["source_lines"]=Array{before[2],resume[2]};
    return initial;
}

Value ConstraintFactsSource::query(I tid,const std::vector<ThreadRange>& spans,I frame_start_ns,
                                 const Value& frequency_supply,const ControlView& control,bool frame_cards_only) const{
    const auto* family=store_->metadata_family("next_info");if(!family)return Object{};
    const auto& points=rows(field(*family,std::to_string(tid)));if(points.empty())return Object{};
    const bool from_raw_supplement=store_->metadata_family("raw_metadata_supplement")!=nullptr;
    const auto* topology=store_->metadata_family("cpu_capacity_topology");
    const auto& ranked_topology=field(frequency_supply,"cpu_capacity_topology");
    Object estimated_topology;
    if(!topology&&ranked_topology.null()) {
        I rank=0,previous_max=0;
        // The existing supply model orders these clusters by observed max, then min.
        for(const auto& cluster:rows(field(frequency_supply,"compute_clusters"))) {
            const I maximum=field(cluster,"observed_max_frequency").integer();
            if(maximum!=previous_max)++rank;
            previous_max=maximum;
            for(const auto& cpu:rows(field(cluster,"cpus")))
                estimated_topology.emplace(std::to_string(cpu.integer()),Object{{"cpu",cpu},{"capacity_rank",rank},
                    {"observed_min_frequency",field(cluster,"observed_min_frequency")},
                    {"observed_max_frequency",field(cluster,"observed_max_frequency")}});
        }
    }
    const Value estimated=estimated_topology.empty()?Value():Value(std::move(estimated_topology));
    const auto& capacity_topology=topology?*topology:ranked_topology.null()?estimated:ranked_topology;
    const auto* capacity_field=topology?"capacity":"capacity_rank";
    // A shared policy rules out a higher tier within it. Separate policies
    // alone are not evidence of a capacity difference.
    std::map<I,const Value*> policies;
    for(const auto& domain:rows(store_->metadata.at("cpu_frequency_domains")))
        for(const auto& cpu:rows(field(domain,"related_cpus")))
            policies.emplace(cpu.integer(),&domain);
    const auto reference_kind=store_->metadata.at("source_ref_kind").text();
    Array epochs,occupancy,waits,idles,placements;
    struct Observation {
        std::vector<std::pair<I,I>> intervals;
        Array witnesses;
        bool truncated=false;
        double saved_ns=0;
    };
    Observation idle_higher,busy_higher;
    std::map<I,std::map<I,I>> occupied_ns;
    const I migration_start=frame_start_ns+20'000'000;
    struct CpuCursor {
        using RunningIterator=std::vector<Running>::const_iterator;
        using IdleIterator=std::vector<facts::MetadataRow>::const_iterator;
        RunningIterator running,running_end;
        IdleIterator idle,idle_end;
    };
    const auto stamp=[](const Value& point){return rows(point).empty()?I(-1):rows(point)[0].integer(-1);};
    const auto by_stamp=[&](const auto& point,I time){return stamp(point)<time;};
    if(!capacity_topology.null()) {
        const auto& states=store_->state_rows(tid);
        for(const auto& span:spans) {
            std::map<I,CpuCursor> cursors;
            const auto cpu_cursor=[&](I cpu,I start) -> CpuCursor& {
                const auto found=cursors.find(cpu);
                if(found!=cursors.end())return found->second;
                static const std::vector<Running> no_running;
                static const std::vector<facts::MetadataRow> no_idle;
                const auto running=running_.find(cpu);
                const auto idle=idle_.find({cpu,1});
                const auto& running_rows=running==running_.end()?no_running:running->second;
                const auto& idle_rows=idle==idle_.end()?no_idle:idle->second;
                auto r=std::upper_bound(running_rows.begin(),running_rows.end(),start,
                    [](I time,const auto& row){return time<row.state->start;});
                auto i=std::upper_bound(idle_rows.begin(),idle_rows.end(),start,
                    [](I time,const auto& row){return time<row.at("start_ns").integer();});
                if(r!=running_rows.begin())--r;
                if(i!=idle_rows.begin())--i;
                return cursors.emplace(cpu,CpuCursor{r,running_rows.end(),i,idle_rows.end()}).first->second;
            };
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
                    {"scheduler_reference_kind",reference_kind},
                    {"next_info_source_line",rows(*point)[2]},{"next_info",mask}});
                const auto& actual=field(capacity_topology,std::to_string(state->cpu));
                const I capacity=field(actual,capacity_field).integer();
                if(capacity<=0)continue;
                const auto policy=policies.find(state->cpu);
                const I actual_rank=field(field(ranked_topology,std::to_string(state->cpu)),"capacity_rank").integer();
                I best_capacity=0;
                bool actual_allowed=false,complete=true;
                struct Candidate { I cpu,capacity; CpuCursor* cursor; };
                std::vector<Candidate> candidates;
                for(const auto& id:rows(mask.at("allowed_cpus"))) {
                    const I cpu=id.integer();
                    if(cpu==state->cpu){actual_allowed=true;continue;}
                    const auto other=policies.find(cpu);
                    if(policy!=policies.end()&&other!=policies.end()&&policy->second==other->second)continue;
                    const I rank=field(field(ranked_topology,std::to_string(cpu)),"capacity_rank").integer();
                    if(actual_rank>0&&rank==actual_rank)continue;
                    const auto& candidate=field(capacity_topology,std::to_string(cpu));
                    const I candidate_capacity=field(candidate,capacity_field).integer();
                    if(candidate_capacity<=0){complete=false;break;}
                    if(candidate_capacity<=capacity)continue;
                    if(!estimated.null()) {
                        // A single instantaneous clock or a shared frequency
                        // boundary cannot establish two distinct compute tiers.
                        const I low=field(actual,"observed_min_frequency").integer();
                        const I next_low=field(candidate,"observed_min_frequency").integer();
                        if(low>=field(actual,"observed_max_frequency").integer()||
                           next_low>=field(candidate,"observed_max_frequency").integer()||
                           next_low<=low){complete=false;break;}
                    }
                    best_capacity=std::max(best_capacity,candidate_capacity);
                    candidates.push_back({cpu,candidate_capacity,&cpu_cursor(cpu,start)});
                }
                if(!complete||!actual_allowed||candidates.empty())continue;

                Array allowed_higher;
                for(const auto& candidate:candidates)allowed_higher.emplace_back(candidate.cpu);
                for(I left=start;left<end;) {
                    if((scanned++&4095u)==0u)poll(control);
                    I right=end;
                    bool all_busy=true;
                    const facts::MetadataRow* idle_witness=nullptr;
                    I idle_capacity=0;
                    for(const auto& candidate:candidates) {
                        auto& [r,rend,i,iend]=*candidate.cursor;
                        while(r!=rend&&r->state->end<=left)++r;
                        while(i!=iend&&i->at("end_ns").integer()<=left)++i;
                        const bool running=r!=rend&&r->state->start<=left;
                        const bool idle=i!=iend&&i->at("start_ns").integer()<=left;
                        if(r!=rend)right=std::min(right,running?r->state->end:r->state->start);
                        if(i!=iend)right=std::min(right,i->at(idle?"end_ns":"start_ns").integer());
                        if(idle&&!running&&candidate.capacity>idle_capacity) {
                            idle_witness=&*i;
                            idle_capacity=candidate.capacity;
                        }
                        all_busy=all_busy&&running&&!idle&&r->tid>0&&r->tid!=tid;
                    }
                    // Only the migration opportunity has a frame warm-up. Occupancy is measured independently.
                    const I begin=idle_witness?std::max(left,migration_start):left;
                    if((idle_witness||all_busy)&&begin<right) {
                        // Integrate every disjoint segment once, before limiting the displayed witnesses.
                        const I destination=idle_witness?idle_capacity:best_capacity;
                        const double ratio=topology?double(capacity)/destination:
                            analysis::cluster_compute_scale(destination-capacity);
                        auto& observation=idle_witness?idle_higher:busy_higher;
                        observation.saved_ns+=double(right-begin)*(1.-ratio);
                        if(!idle_witness) {
                            for(const auto& candidate:candidates)
                                occupied_ns[candidate.cpu][candidate.cursor->running->tid]+=right-begin;
                        }
                        auto& intervals=observation.intervals;
                        if(!intervals.empty()&&intervals.back().second>=begin)
                            intervals.back().second=std::max(intervals.back().second,right);
                        else intervals.emplace_back(begin,right);
                        if(observation.witnesses.size()<16) {
                            Value witness=placements.back();
                            witness["start_ns"]=begin;
                            witness["end_ns"]=right;
                            witness["allowed_higher_capacity_cpus"]=allowed_higher;
                            witness["relative_compute"]=ratio;
                            if(idle_witness) {
                                auto idle=idle_witness->project();
                                idle["source_ref_kind"]=from_raw_supplement?"source_line":reference_kind;
                                witness["idle_cpu"]=std::move(idle);
                            } else {
                                Array occupied;
                                for(const auto& candidate:candidates) {
                                    const auto& running=*candidate.cursor->running;
                                    Object occupant{{"cpu",candidate.cpu},{"thread_id",running.tid},
                                        {"start_ns",running.state->start},{"end_ns",running.state->end},
                                        {"scheduler_reference",running.state->line},{"scheduler_reference_kind",reference_kind}};
                                    if(const auto* name=store_->thread_name(running.tid))
                                        occupant["thread_name"]=*name;
                                    occupied.emplace_back(std::move(occupant));
                                }
                                witness["occupied_cpus"]=std::move(occupied);
                            }
                            observation.witnesses.push_back(std::move(witness));
                        } else observation.truncated=true;
                    }
                    left=right;
                }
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
    if(!epochs.empty()&&capacity_topology.null())
        context["running_capacity_evidence_status"]="cpu_capacity_topology_not_recorded";
    if(!placements.empty()) {
        if(topology)context["cpu_capacity_topology"]=*topology;
        context["constraint_running_placements"]=std::move(placements);
    }
    Object higher_capacity;
    for(auto [kind,observation]:{std::pair{"idle",&idle_higher},std::pair{"occupied",&busy_higher}}) {
        if(observation->intervals.empty())continue;
        Array intervals;
        for(const auto& [start,end]:observation->intervals)
            intervals.emplace_back(Object{{"start_ns",start},{"end_ns",end}});
        higher_capacity[kind]=Object{{"intervals",std::move(intervals)},
            {"witnesses",std::move(observation->witnesses)},{"witnesses_truncated",observation->truncated}};
        higher_capacity[kind]["estimated_saved_ns"]=I(std::llround(observation->saved_ns));
        if(const auto* name=store_->thread_name(tid))higher_capacity[kind]["thread_name"]=*name;
        if(observation==&idle_higher) {
            higher_capacity[kind]["migration_start_ns"]=migration_start;
        } else {
            Array ranking;
            for(const auto& [cpu,totals]:occupied_ns) {
                std::vector<std::pair<I,I>> top(totals.begin(),totals.end());
                auto count=std::min<std::size_t>(3,top.size());
                std::partial_sort(top.begin(),top.begin()+count,top.end(),[](auto a,auto b){
                    return a.second==b.second?a.first<b.first:a.second>b.second;
                });
                Array threads;
                for(std::size_t i=0;i<count;++i) {
                    auto [tid,ns]=top[i];
                    Object thread{{"thread_id",tid},{"occupied_ns",ns}};
                    if(const auto* name=store_->thread_name(tid))thread["thread_name"]=*name;
                    threads.emplace_back(std::move(thread));
                }
                ranking.emplace_back(Object{{"cpu",cpu},{"threads",std::move(threads)}});
            }
            higher_capacity[kind]["top_occupants_by_cpu"]=std::move(ranking);
        }
    }
    if(!higher_capacity.empty()) {
        context["constraint_higher_capacity"]=std::move(higher_capacity);
        if(!estimated.null())context["constraint_estimated_capacity_topology"]=estimated;
    }
    if(epochs.empty())return context;
    std::set<I> observed;
    for(const auto& entry:running_)observed.insert(entry.first);
    for(const auto& entry:idle_)if(entry.first.first>=0)observed.insert(entry.first.first);
    // Frame cards consume these rows only through affinity_causes. Capacity
    // placement above has its own witnesses, including when every CPU is allowed.
    if(frame_cards_only&&std::none_of(epochs.begin(),epochs.end(),[&](const Value& epoch){
        const auto& allowed=rows(epoch.at("allowed_cpus"));
        return std::any_of(observed.begin(),observed.end(),[&](I cpu){
            return std::none_of(allowed.begin(),allowed.end(),[&](const Value& id){return id.integer()==cpu;});
        });
    }))return context;
    Array observed_cpus;
    for(I cpu:observed)observed_cpus.emplace_back(cpu);
    context["constraint_observed_cpus"]=std::move(observed_cpus);
    for(const auto& span:spans){poll(control);
        const auto base=waits.size();
        const auto& target=store_->state_rows(tid);
        auto state=std::lower_bound(target.begin(),target.end(),span.start_ns,[](const auto& row,I t){return row.end<=t;});
        for(;state!=target.end()&&state->start<span.end_ns;++state)if(state->kind==2)
            waits.emplace_back(Object{{"start_ns",std::max(span.start_ns,state->start)},{"end_ns",std::min(span.end_ns,state->end)}});
        if(frame_cards_only&&waits.size()==base)continue;
        // Keep the original span-clipped witness once, even if it crosses
        // several Runnable intervals. Boundary-only contact is not overlap.
        const auto needed=[&](I start,I end){
            if(!frame_cards_only)return true;
            const auto wait=std::lower_bound(waits.begin()+base,waits.end(),start,
                [](const Value& row,I t){return row.at("end_ns").integer()<=t;});
            return wait!=waits.end()&&wait->at("start_ns").integer()<end;
        };
        for(const auto& cpu:running_){const auto& states=cpu.second;
            auto first=std::upper_bound(states.begin(),states.end(),span.start_ns,[](I t,const auto& row){return t<row.state->start;});if(first!=states.begin())--first;
            for(;first!=states.end()&&first->state->start<span.end_ns;++first)
                if(first->state->end>span.start_ns&&(!frame_cards_only||first->tid!=tid)&&needed(first->state->start,first->state->end))
                occupancy.emplace_back(Object{{"cpu",cpu.first},{"thread_id",first->tid},{"start_ns",std::max(span.start_ns,first->state->start)},{"end_ns",std::min(span.end_ns,first->state->end)}});
        }
        for(const auto& cpu:idle_){const auto& idle=cpu.second;
            auto first=std::upper_bound(idle.begin(),idle.end(),span.start_ns,[](I t,const auto& row){return t<row.at("start_ns").integer();});if(first!=idle.begin())--first;
            for(;first!=idle.end();++first){const auto& row=*first;const I start=row.at("start_ns").integer(),end=row.at("end_ns").integer();if(start>=span.end_ns)break;
                if(end>span.start_ns&&needed(start,end)){auto clipped=row.project();clipped["start_ns"]=std::max(span.start_ns,start);clipped["end_ns"]=std::min(span.end_ns,end);idles.push_back(std::move(clipped));}}}
    }
    context["next_info_epochs"]=std::move(epochs);
    context["constraint_cpu_running"]=std::move(occupancy);
    context["constraint_runnable_intervals"]=std::move(waits);
    context["constraint_cpu_idle"]=std::move(idles);
    return context;
}
}
