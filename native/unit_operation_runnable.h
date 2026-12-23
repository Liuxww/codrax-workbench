#pragma once

#include "trace_time.h"
#include "interval_sets.h"
#include "unit_constraint_facts.h"
#include <memory>

namespace perfsage::unit::operation_resources {

inline constexpr I long_runnable_ns=2000000;

class RunnableEvidence {
    const facts::Store& store_;
    std::unique_ptr<ConstraintFactsSource> occupancy_;
    std::map<I,facts::MetadataRow> switches_;
    std::map<I,std::vector<const facts::Function*>> lock_points_;

    const facts::Function* lock_at(I tid, I start, I end) {
        auto [found, inserted]=lock_points_.try_emplace(tid);
        auto& locks=found->second;
        if(inserted) {
            for(const auto& point:store_.function_rows(tid))
                if(point.end()>point.start() && point.name().rfind("Lock contention on ",0)==0)
                    locks.push_back(&point);
        }
        auto after=std::upper_bound(locks.begin(),locks.end(),start,
            [](I stamp,const auto* point){return stamp<point->start();});
        for(auto it=std::make_reverse_iterator(after);it!=locks.rend();++it)
            if((*it)->end()>=end)return *it;
        return nullptr;
    }
public:
    explicit RunnableEvidence(const facts::Store& store):store_(store){}

    Value frame(I tid,I start,I end,const ControlView& control) {
        using facts::Array;using facts::Object;
        const auto& states=store_.state_rows(tid);
        auto state=std::lower_bound(states.begin(),states.end(),start,
            [](const auto& row,I stamp){return row.end()<=stamp;});
        Array episodes;
        struct Measure { I count=0,ns=0; void add(I time){++count;ns+=time;} };
        struct WakeGroup {
            Measure total;
            I first_wakeup_line=-1,last_resume_line=-1,point_line=-1;
        };
        Measure wake_wait,switch_wait,unknown_wait;
        std::map<std::pair<I,std::string>,WakeGroup> wakers;
        const auto& wakes=store_.wake_rows(tid);
        I short_count=0,short_ns=0,long_ns=0;
        for(;state!=states.end()&&state->start()<end;++state) {
            if(state->kind!=2)continue;
            const I first=std::max(start,state->start()),last=std::min(end,state->end());
            const I duration=last-first;
            if(duration<long_runnable_ns) {
                ++short_count;
                short_ns+=duration;
                const auto after=std::next(state);
                if(first!=state->start() || last!=state->end() || after==states.end() ||
                   after->kind!=1 || after->start()!=last) {
                    unknown_wait.add(duration);
                    continue;
                }
                const auto before=state==states.begin()?states.end():std::prev(state);
                if(before!=states.end() && before->kind==1 && before->end()==first &&
                   state->line()>=0 && before->end_line()==state->line()) {
                    switch_wait.add(duration);
                    continue;
                }
                auto wake=std::lower_bound(wakes.begin(),wakes.end(),first,
                    [](const auto& event,I stamp){return event.stamp<stamp;});
                while(wake!=wakes.end() && wake->stamp==first && wake->line()!=state->line())++wake;
                if(wake==wakes.end() || wake->stamp!=first || wake->line()<0) {
                    unknown_wait.add(duration);
                    continue;
                }
                wake_wait.add(duration);
                if(wake->waker()<=0)continue;
                const auto* point=lock_at(tid,first,last);
                auto& group=wakers[{wake->waker(),point?point->name():std::string()}];
                if(!group.total.count) {
                    group.first_wakeup_line=wake->line();
                    if(point)group.point_line=point->line;
                }
                group.total.add(duration);
                group.last_resume_line=state->end_line();
                continue;
            }
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation Runnable query cancelled");
            long_ns+=duration;
            if(!occupancy_) {
                occupancy_=std::make_unique<ConstraintFactsSource>(store_,control);
                for(const auto row:store_.event_rows("operation_preemption_switches"))
                    switches_.emplace(row.at("source_line").integer(),row);
            }
            const auto before=state==states.begin()?states.end():std::prev(state);
            const auto after=std::next(state);
            const I prior_cpu=before!=states.end()&&before->kind==1&&before->end()==state->start()?before->cpu():-1;
            const I resume_cpu=after!=states.end()&&after->kind==1&&after->start()==state->end()?after->cpu():-1;
            const auto preemption=switches_.find(state->line());
            std::set<I> cpus;
            // A matching switch is a stronger reference than a CPU attached
            // to a wakeup or an inferred placement.
            Value direct;
            if(preemption!=switches_.end()&&preemption->second.at("prev_tid").integer()==tid&&
                    preemption->second.at("timestamp_ns").integer()==state->start()&&first==state->start()) {
                const auto row=preemption->second;
                const I cpu=row.at("cpu").integer(-1),other=row.at("next_tid").integer();
                if(cpu>=0) {
                    direct=row.project();
                    if(direct.at("next_comm").text().empty())
                        if(const auto* name=store_.thread_name(other))direct["next_comm"]=*name;
                    cpus.insert(cpu);
                    const auto& running=occupancy_->running_on(cpu);
                    for(auto item=std::lower_bound(running.begin(),running.end(),first,
                            [](const auto& entry,I stamp){return entry.state->start()<stamp;});
                        item!=running.end()&&item->state->start()==first;++item) {
                        if(item->tid!=other||item->state->line()!=state->line())continue;
                        direct["first_run_overlap_ns"]=std::min(last,item->state->end())-first;
                        if(item->state->end_line()>=0) {
                            direct["first_run_ns"]=item->state->end()-first;
                            direct["run_end_line"]=item->state->end_line();
                        }
                        break;
                    }
                }
            }
            if(prior_cpu>=0)cpus.insert(prior_cpu);
            if(resume_cpu>=0)cpus.insert(resume_cpu);
            auto mask=occupancy_->bracketed_cpu_mask(tid,state->start(),state->end());
            if(!mask.null()) {
                std::set<I> allowed;
                for(const auto& cpu:mask.at("allowed_cpus").items())allowed.insert(cpu.integer());
                if(std::includes(allowed.begin(),allowed.end(),cpus.begin(),cpus.end()))cpus=std::move(allowed);
                else mask=Value();
            }
            std::map<std::pair<I,I>,std::vector<Span>> occupants;
            std::vector<Span> all_busy{{first,last}},any_idle;
            for(const I cpu:cpus) {
                const auto& rows=occupancy_->running_on(cpu);
                auto running=std::upper_bound(rows.begin(),rows.end(),first,
                    [](I stamp,const auto& item){return stamp<item.state->start();});
                if(running!=rows.begin())--running;
                std::vector<Span> busy;
                for(;running!=rows.end()&&running->state->start()<last;++running) {
                    const I a=std::max(first,running->state->start()),b=std::min(last,running->state->end());
                    if(b<=a||running->tid<=0||running->tid==tid)continue;
                    occupants[{cpu,running->tid}].emplace_back(a,b);
                    busy.emplace_back(a,b);
                }
                if(mask.null())continue;
                const auto merged=interval_union(std::move(busy));
                std::vector<Span> shared;
                std::size_t a=0,b=0;
                while(a<all_busy.size()&&b<merged.size()) {
                    const I left=std::max(all_busy[a].first,merged[b].first);
                    const I right=std::min(all_busy[a].second,merged[b].second);
                    if(right>left)shared.emplace_back(left,right);
                    if(all_busy[a].second<merged[b].second)++a;else ++b;
                }
                all_busy=std::move(shared);
                const auto& idle=occupancy_->scheduler_idle_on(cpu);
                auto item=std::upper_bound(idle.begin(),idle.end(),first,
                    [](I stamp,const auto& row){return stamp<row.at("start_ns").integer();});
                if(item!=idle.begin())--item;
                for(;item!=idle.end()&&item->at("start_ns").integer()<last;++item) {
                    const I a=std::max(first,item->at("start_ns").integer()),b=std::min(last,item->at("end_ns").integer());
                    if(b>a)any_idle.emplace_back(a,b);
                }
            }
            Array running,observed_cpus;
            for(const I cpu:cpus)observed_cpus.emplace_back(cpu);
            for(auto& [key,ranges]:occupants) {
                I ns=0;
                for(const auto& span:interval_union(std::move(ranges)))ns+=span.second-span.first;
                const auto* name=store_.thread_name(key.second);
                running.emplace_back(Object{{"cpu",key.first},{"thread_id",key.second},
                    {"thread_name",name?*name:std::string()},{"duration_ns",ns}});
            }
            std::sort(running.begin(),running.end(),[](const auto& a,const auto& b){
                return std::make_tuple(-a.at("duration_ns").integer(),a.at("cpu").integer(),a.at("thread_id").integer())<
                    std::make_tuple(-b.at("duration_ns").integer(),b.at("cpu").integer(),b.at("thread_id").integer());
            });
            Value episode=Object{{"start_ns",first},{"end_ns",last},{"wait_ns",duration},
                {"start_line",state->line()},{"end_line",state->end_line()},{"direct",std::move(direct)},
                {"cpu_mask",mask},{"observed_cpus",std::move(observed_cpus)},{"occupants",std::move(running)}};
            if(!mask.null()) {
                I busy_ns=0,idle_ns=0;
                for(const auto& span:all_busy)busy_ns+=span.second-span.first;
                for(const auto& span:interval_union(std::move(any_idle)))idle_ns+=span.second-span.first;
                if(busy_ns+idle_ns<=duration) {
                    episode["all_busy_ns"]=busy_ns;episode["any_idle_ns"]=idle_ns;
                    episode["uncovered_ns"]=duration-busy_ns-idle_ns;
                }
            }
            episodes.emplace_back(std::move(episode));
        }
        const auto measure=[](const Measure& value) {
            return Object{{"count",value.count},{"duration_ns",value.ns}};
        };
        Value short_evidence=Object{{"wakeup",measure(wake_wait)},
            {"switch_out_ready",measure(switch_wait)},{"unverified",measure(unknown_wait)}};
        if(!wakers.empty()) {
            const auto& [key, group]=*std::max_element(wakers.begin(),wakers.end(),[](const auto& a,const auto& b){
                return std::tie(a.second.total.count,a.second.total.ns)<std::tie(b.second.total.count,b.second.total.ns);
            });
            const auto* name=store_.thread_name(key.first);
            const auto* main_process=store_.process_id(tid);
            const auto* waker_process=store_.process_id(key.first);
            auto example=measure(group.total);
            example.emplace("thread_name",name?*name:std::string());
            example.emplace("thread_id",key.first);
            example.emplace("same_process",main_process&&waker_process&&*main_process==*waker_process);
            example.emplace("point",key.second);
            example.emplace("point_line",group.point_line);
            example.emplace("wakeup_line",group.first_wakeup_line);
            example.emplace("resume_line",group.last_resume_line);
            short_evidence["representative_waker"]=std::move(example);
        }
        return Object{{"threshold_ns",long_runnable_ns},{"short_count",short_count},
            {"short_ns",short_ns},{"long_ns",long_ns},{"episodes",std::move(episodes)},
            {"short_evidence",std::move(short_evidence)}};
    }
};

inline Value compare_runnable(const Value& pairs,const ControlView& control) {
    using facts::Array;using facts::Object;
    Array result;
    for(const auto& pair:pairs.items()) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation Runnable comparison cancelled");
        const auto& controls=pair.at("control_waits_ns").items();
        if(controls.empty())continue;
        I sum=0,max_wait=0;
        for(const auto& control:controls) {
            const I wait=control.integer();
            sum+=wait;max_wait=std::max(max_wait,wait);
        }
        const I observed=pair.at("focal_wait_ns").integer();
        Value row=Object{{"side",pair.at("side")},{"observation_id",pair.at("observation_id")},
            {"focal_wait_ns",observed},{"control_mean_wait_ns",perfsage::microsecond_ns(sum/I(controls.size()))},
            {"control_max_wait_ns",max_wait},{"excess_wait_ns",std::max<I>(0,observed-max_wait)}};
        const auto* short_controls=std::get_if<Array>(&pair.at("control_short").data);
        if(short_controls&&short_controls->size()==controls.size()) {
            const auto& focal=pair.at("focal_short");
            I count_sum=0,count_max=0,ns_sum=0,ns_max=0;
            for(const auto& sample:*short_controls) {
                const I count=sample.at("count").integer(),ns=sample.at("ns").integer();
                count_sum+=count;ns_sum+=ns;
                count_max=std::max(count,count_max);ns_max=std::max(ns,ns_max);
            }
            const I number=I(short_controls->size()),count=focal.at("count").integer(),ns=focal.at("ns").integer();
            row["short"]=Object{{"focal_count",count},{"focal_ns",ns},
                {"control_sample_count",number},{"control_mean_count",double(count_sum)/number},
                {"control_mean_ns",perfsage::microsecond_ns(ns_sum/number)},{"control_max_count",count_max},{"control_max_ns",ns_max},
                {"delta_count",count-count_max},{"delta_ns",ns-ns_max}};
        }
        result.emplace_back(std::move(row));
    }
    return Object{{"schema","native-operation-runnable-comparison/1"},{"pairs",std::move(result)}};
}
}
