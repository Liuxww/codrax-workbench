#include "cpu_frequency_domains.h"
#include "function_compute.h"
#include "cpu_frequency_tracepoints.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <tuple>

namespace perfsage::analysis {
double cluster_compute_scale(std::size_t levels_below) {
    return std::round(std::pow(2./3.,double(levels_below))*10000.)/10000.;
}

namespace {
using I=std::int64_t;
using facts::Value;using facts::Object;using facts::Array;using facts::Point;
const Value& get(const Value& v,const char* key) {
    static const Value missing;
    return std::holds_alternative<Object>(v.data)?v.at(key):missing;
}
const Array& rows(const Value& v) {static const Array empty;const auto* p=std::get_if<Array>(&v.data);return p?*p:empty;}
void poll(const std::uint32_t* cancelled) {
    if(cancelled&&*cancelled)throw std::runtime_error("native frequency domain analysis cancelled");
}
double real(const Value& v) {
    if(const auto* p=std::get_if<double>(&v.data))return *p;
    return double(v.integer());
}
I saved_time_ns(double x) {return I(x/1000)*1000;}
constexpr I sync_tolerance_ns=500000;
bool synchronized(const std::vector<Point>& a,const std::vector<Point>& b) {
    if(a.size()<3||a.size()!=b.size())return false;
    bool changes=false;
    for(std::size_t i=0;i<a.size();++i) {
        if(a[i].a()<=0||a[i].a()!=b[i].a()||std::abs(a[i].stamp-b[i].stamp)>sync_tolerance_ns)return false;
        if(i&&a[i].a()!=a[0].a())changes=true;
    }
    return changes;
}
bool synchronized_limits(const std::vector<Point>& first,const std::vector<Point>& second) {
    if(first.empty()||first.size()!=second.size())return false;
    for(std::size_t i=0;i<first.size();++i)
        if(first[i].a()!=second[i].a()||first[i].b()!=second[i].b()||
           std::abs(first[i].stamp-second[i].stamp)>sync_tolerance_ns)return false;
    return true;
}
std::uint64_t signature(const std::vector<Point>& rows) {
    std::uint64_t h=1469598103934665603ULL;
    for(const auto& p:rows){h^=std::uint64_t(p.a());h*=1099511628211ULL;}
    return h;
}
constexpr I response_delay_ns=1000000;
constexpr I max_runnable_gap_ns=150000;

// One CPU and stable upper limit. Keep only the current response window
// and use the already emitted intervals as the source of evidence records.
struct FrequencyResponse {
    struct Step {
        I start,end,hz,gaps,peak;
        bool binding;
    };
    std::vector<Step> steps;
    std::vector<std::size_t> higher;
    Array ramps;
    I cap=0,persistent_running=0;
    double ceiling=0,ramp_saved=0,persistent_saved=0;

    void finish(Array& intervals,const std::uint32_t* cancelled) {
        if(steps.empty())return;
        const auto base=intervals.size()-steps.size(),first_ramp=ramps.size();
        auto low_start=steps.size();
        I low_running=0;
        higher.clear();
        // A monotone stack gives the first later rise. Bound its target by
        // the peak in the Running slice that actually witnessed the rise.
        for(auto i=steps.size();i-- > 0;) {
            if((i&4095u)==0)poll(cancelled);
            auto& s=steps[i];
            const auto* next=i+1<steps.size()?&steps[i+1]:nullptr;
            if(next&&next->start==s.end)s.peak=std::max(s.hz,next->peak);
            while(!higher.empty()&&steps[higher.back()].hz<=s.hz)higher.pop_back();
            if(!s.binding&&!higher.empty()) {
                const auto& rise=steps[higher.back()];
                const I gap=rise.gaps-s.gaps,delay=rise.start-s.start-gap;
                const double target=std::min(ceiling,double(rise.peak));
                if(delay>=response_delay_ns&&target>s.hz) {
                    const double amount=double(s.end-s.start)*(1-double(s.hz)/target);
                    auto record=intervals[base+i];
                    record["saved_ns"]=saved_time_ns(amount);
                    record["rise_time_ns"]=rise.start;
                    record["response_running_ns"]=delay;
                    record["runnable_gap_ns"]=gap;
                    record["target_frequency"]=target;
                    record["target_basis"]="observed_running_peak";
                    ramps.push_back(std::move(record));
                    ramp_saved+=amount;
                }
            }
            higher.push_back(i);
            // Only the terminal unbound, non-increasing low-frequency
            // stretch is persistent. A quick rise does not qualify.
            if(low_start==i+1&&!s.binding&&s.hz<ceiling&&(!next||s.hz>=next->hz)) {
                low_start=i;
                low_running+=s.end-s.start;
            }
        }
        if(low_running>=response_delay_ns) {
            persistent_running+=low_running;
            for(auto i=low_start;i<steps.size();++i) {
                auto& row=intervals[base+i];
                row["sustained_low"]=true;
                persistent_saved+=double(steps[i].end-steps[i].start)*(1-real(get(row,"ratio")));
            }
        }
        std::reverse(ramps.begin()+first_ramp,ramps.end());
        steps.clear();
    }
};
}
struct CpuFrequencyDomains::Data {
    struct Domain {I id,representative;std::vector<I> cpus;double reference=0;std::string association,reference_kind;};
    const facts::Store& store;
    std::vector<Domain> domains;
    std::map<I,std::size_t> membership;
    struct ComputeCluster {I minimum,maximum;double scale;std::vector<I> cpus;};
    std::vector<ComputeCluster> compute_clusters;
    std::map<I,std::size_t> compute_membership;
    Value capacity_topology;
    explicit Data(const facts::Store& source):store(source){}
};
CpuFrequencyDomains::CpuFrequencyDomains(const facts::Store& store,const std::uint32_t* cancelled)
    :data_(std::make_unique<Data>(store)) {
    poll(cancelled);
    auto& d=*data_;std::set<I> cpus;
    const bool capacity_order=store.metadata.at("cpu_capacity_cluster_order").text()=="ascending_cpu_id";
    std::vector<std::pair<std::vector<I>,std::string>> capacity_groups;
    const auto& families=store.point_families();
    std::size_t checked=0;
    for(const char* family:{"cpu_frequencies","cpu_frequency_limits"}) {
        auto found=families.find(family);if(found==families.end())continue;
        for(const auto& cpu:found->second) {
            if(cpu.first<0)continue;
            cpus.insert(cpu.first);I previous=-1;
            for(const auto& p:cpu.second) {
                if((checked++&4095u)==0)poll(cancelled);
                if(p.stamp<0||p.stamp>9007199254740991LL||p.stamp<previous)throw std::invalid_argument("unordered or out-of-range CPU frequency timeline");
                previous=p.stamp;
            }
        }
    }
    const auto add=[&](std::vector<I> members,I representative,std::string association,double reference,std::string kind) {
        if(members.empty())throw std::invalid_argument("empty CPU frequency domain");
        std::sort(members.begin(),members.end());
        if(std::adjacent_find(members.begin(),members.end())!=members.end()||members.front()<0||
           !std::binary_search(members.begin(),members.end(),representative))
            throw std::invalid_argument("invalid CPU frequency domain members or representative");
        if(!std::isfinite(reference)||reference<0)throw std::invalid_argument("invalid CPU domain reference frequency");
        const auto index=d.domains.size();
        for(I cpu:members)if(d.membership.count(cpu))throw std::invalid_argument("overlapping CPU frequency domains");
        if(reference>0&&kind!="hardware_max"&&kind!="normal_uncapped_max")
            throw std::invalid_argument("CPU frequency domain reference lacks normal maximum provenance");
        if(reference==0) {
            for(I cpu:members)for(const auto& p:store.point_rows("cpu_frequencies",cpu))reference=std::max(reference,double(p.a()));
            kind="trace_observed_max";
        }
        for(I cpu:members){d.membership.emplace(cpu,index);cpus.insert(cpu);}
        d.domains.push_back({members.front(),representative,std::move(members),reference,std::move(association),std::move(kind)});
    };
    // Explicit source facts only, not a global configuration or a guessed CPU
    // number boundary. related_cpus is the policy membership, including offline CPUs.
    const auto& explicit_domains=get(store.metadata,"cpu_frequency_domains");
    if(!explicit_domains.null()&&!std::holds_alternative<Array>(explicit_domains.data))
        throw std::invalid_argument("cpu_frequency_domains must be an array");
    for(const auto& row:rows(explicit_domains)) {
        poll(cancelled);std::vector<I> members;
        const auto& declared=get(row,"related_cpus").null()?get(row,"cpus"):get(row,"related_cpus");
        for(const auto& cpu:rows(declared)) {
            if(!std::holds_alternative<I>(cpu.data))throw std::invalid_argument("CPU domain member must be an integer");
            members.push_back(cpu.integer());
        }
        I representative=get(row,"representative_cpu").integer(members.empty()?-1:members.front());
        if(get(row,"representative_cpu").null()) {
            I candidate=-1;bool ambiguous=false;
            for(I cpu:members)if(!store.point_rows("cpu_frequency_limits",cpu).empty()) {
                if(candidate>=0)ambiguous=true;else candidate=cpu;
            }
            if(candidate>=0&&!ambiguous)representative=candidate;
        }
        if(capacity_order)capacity_groups.emplace_back(members,"captured_policy_membership");
        add(std::move(members),representative,"explicit_policy_membership",real(get(row,"reference_frequency")),get(row,"reference_kind").text());
    }
    // Hash only the value sequence. Verify every timestamp and value before
    // merging, and require one unambiguous limit representative in the group.
    std::map<std::pair<std::size_t,std::uint64_t>,std::vector<I>> buckets;
    for(I cpu:cpus)if(!d.membership.count(cpu)) {
        const auto& points=store.point_rows("cpu_frequencies",cpu);
        buckets[{points.size(),signature(points)}].push_back(cpu);
    }
    for(const auto& bucket:buckets) {
        std::set<I> remaining(bucket.second.begin(),bucket.second.end());
        while(!remaining.empty()) {
            poll(cancelled);const I leader=*remaining.begin();std::vector<I> group;
            for(I cpu:remaining)if(cpu==leader||synchronized(store.point_rows("cpu_frequencies",leader),store.point_rows("cpu_frequencies",cpu)))group.push_back(cpu);
            std::vector<I> anchors;
            for(I cpu:group)if(!store.point_rows("cpu_frequency_limits",cpu).empty())anchors.push_back(cpu);
            bool common_clock=true;
            if(group.size()>1)for(std::size_t i=0;i<store.point_rows("cpu_frequencies",leader).size();++i) {
                I low=std::numeric_limits<I>::max(),high=0;
                for(I cpu:group){const auto t=store.point_rows("cpu_frequencies",cpu)[i].stamp;low=std::min(low,t);high=std::max(high,t);}
                if(high-low>sync_tolerance_ns){common_clock=false;break;}
                if((checked++&4095u)==0)poll(cancelled);
            }
            if(capacity_order&&common_clock&&!anchors.empty()) {
                const auto& frequencies=store.point_rows("cpu_frequencies",leader);
                const auto& limits=store.point_rows("cpu_frequency_limits",anchors.front());
                if(frequencies.size()>=3&&std::any_of(std::next(frequencies.begin()),frequencies.end(),
                    [&](const auto& point){return point.a()!=frequencies.front().a();})&&
                    std::all_of(std::next(anchors.begin()),anchors.end(),[&](I cpu){
                        return synchronized_limits(limits,store.point_rows("cpu_frequency_limits",cpu));})) {
                    capacity_groups.emplace_back(group,"synchronized_frequency_and_policy_limits");
                }
            }
            if(group.size()>1&&anchors.size()==1&&common_clock)add(group,anchors.front(),"synchronized_frequency_and_unique_limit_representative",0,{});
            else for(I cpu:group)add({cpu},cpu,"cpu_local_membership_unknown",0,{});
            for(I cpu:group)remaining.erase(cpu);
        }
    }
    std::sort(d.domains.begin(),d.domains.end(),[](const auto& a,const auto& b){return a.id<b.id;});
    d.membership.clear();
    for(std::size_t i=0;i<d.domains.size();++i)for(I cpu:d.domains[i].cpus)d.membership.emplace(cpu,i);
    // This heuristic describes relative compute, never cpufreq membership.
    std::map<std::pair<I,I>,std::vector<I>> clusters;
    for(I cpu:cpus) {
        I low=std::numeric_limits<I>::max(),high=0;
        for(const auto& point:store.point_rows("cpu_frequencies",cpu)) {
            if((checked++&4095u)==0)poll(cancelled);
            if(point.a()>0){low=std::min(low,point.a());high=std::max(high,point.a());}
        }
        if(high>0)clusters[{low,high}].push_back(cpu);
    }
    for(const auto& cluster:clusters)
        d.compute_clusters.push_back({cluster.first.first,cluster.first.second,1.,cluster.second});
    std::sort(d.compute_clusters.begin(),d.compute_clusters.end(),[](const auto& a,const auto& b){
        return std::tie(a.maximum,a.minimum)<std::tie(b.maximum,b.minimum);
    });
    for(std::size_t i=0;i<d.compute_clusters.size();++i) {
        auto& cluster=d.compute_clusters[i];
        cluster.scale=cluster_compute_scale(d.compute_clusters.size()-1-i);
        for(I cpu:cluster.cpus)d.compute_membership.emplace(cpu,i);
    }
    for(auto& group:capacity_groups)std::sort(group.first.begin(),group.first.end());
    std::sort(capacity_groups.begin(),capacity_groups.end());
    Object topology;
    I previous=-1,rank=0;
    for(const auto& [members,basis]:capacity_groups) {
        if(members.empty()||members.front()<=previous){topology.clear();break;}
        previous=members.back();
        ++rank;
        Array ids;for(I cpu:members)ids.emplace_back(cpu);
        for(I cpu:members)if(cpu>=0&&cpu<64)
            topology.emplace(std::to_string(cpu),Object{{"cpu",cpu},{"capacity_rank",rank},
                {"cluster_cpus",ids},{"cluster_evidence",basis},{"ordering","source_approved_ascending_cpu_id"}});
    }
    if(!topology.empty())d.capacity_topology=std::move(topology);
}
CpuFrequencyDomains::~CpuFrequencyDomains()=default;
Value CpuFrequencyDomains::describe()const {
    Array result;
    for(const auto& domain:data_->domains) {
        Array cpus;for(I cpu:domain.cpus)cpus.emplace_back(cpu);
        result.emplace_back(Object{{"domain_id",domain.id},{"cpus",std::move(cpus)},
            {"representative_cpu",domain.representative},{"association",domain.association},
            {"confidence",domain.association=="explicit_policy_membership"?"confirmed":domain.cpus.size()>1?"inferred":"unknown"},
            {"reference_frequency",domain.reference>0?Value(domain.reference):Value()},
            {"reference_kind",domain.reference_kind},{"synchronization_tolerance_ns",sync_tolerance_ns}});
    }
    return result;
}
Value CpuFrequencyDomains::supply(I tid,const std::vector<std::pair<I,I>>& ranges,const std::uint32_t* cancelled,FunctionCompute* work)const {
    return integrate(tid,ranges,cancelled,true,work);
}
Value CpuFrequencyDomains::equivalent_running(I tid,const std::vector<std::pair<I,I>>& ranges,const std::uint32_t* cancelled,FunctionCompute* work)const {
    return integrate(tid,ranges,cancelled,false,work);
}
static void stamp_limit_origin(Value& record,const Point& cap,const facts::Store& store) {
    const auto& limit_origins=store.point_rows("cpu_frequency_limit_origins",0);
    if(limit_origins.empty())return;
    auto source=std::lower_bound(limit_origins.begin(),limit_origins.end(),cap.stamp,
        [](const auto& row,I time){return row.stamp<time;});
    const Point* matched=nullptr;
    for(;source!=limit_origins.end()&&source->stamp==cap.stamp;++source)if(source->a()==cap.line()) {
        if(!matched||source->kind==ipa_limit_origin)matched=&*source;
    }
    if(matched) {
        record["limit_origin"]=matched->kind==ipa_limit_origin?"ipa":"thermal";
        record["limit_origin_source_line"]=matched->line();
    }
}

Value frequency_caps_at(const facts::Store& store,I stamp) {
    Array caps;
    const auto family=store.timelines.find("cpu_frequency_limits");
    if(family!=store.timelines.end())for(const auto& [cpu,rows]:family->second) {
        const auto next=std::upper_bound(rows.begin(),rows.end(),stamp,
            [](I time,const Point& p){return time<p.stamp;});
        if(next==rows.begin())continue;
        const auto& cap=*std::prev(next);
        if(cap.b()<=0)continue;
        Value row=Object{{"policy_cpu",cpu},{"frequency_cap",cap.b()},{"effective_from_ns",cap.stamp},
            {"limit_source_line",cap.line()}};
        if(next!=rows.end())row["effective_until_ns"]=next->stamp;
        stamp_limit_origin(row,cap,store);
        caps.push_back(std::move(row));
    }
    return Object{{"at_ns",stamp},{"policies",std::move(caps)}};
}

Value CpuFrequencyDomains::integrate(I tid,const std::vector<std::pair<I,I>>& ranges,const std::uint32_t* cancelled,bool detailed,FunctionCompute* work)const {
    poll(cancelled);
    const auto& d=*data_;Array intervals,limited,active_limits;I total=0,covered=0,limit_overlap=0;double saved=0,cap_saved=0,compute_saved=0;
    FrequencyResponse response;

    I previous_end=-1;std::size_t visited=0;
    for(std::size_t range_index=0;range_index<ranges.size();++range_index) {
        auto range=ranges[range_index];
        if(range.first<0||range.second<=range.first||range.first<previous_end)throw std::invalid_argument("invalid frequency supply ranges");
        // Touching half-open scopes have no evidence gap. Keep a continuous
        // Running episode intact so a caller's partition cannot erase its rise
        // witness. Gaps remain separate; overlapping scopes are still rejected.
        while(range_index+1<ranges.size()&&ranges[range_index+1].first==range.second) {
            if((range_index&4095u)==0)poll(cancelled);
            const auto& next=ranges[++range_index];
            if(next.second<=next.first)throw std::invalid_argument("invalid frequency supply ranges");
            range.second=next.second;
        }
        previous_end=range.second;
        const auto& states=d.store.state_rows(tid);
        auto state=std::lower_bound(states.begin(),states.end(),range.first,[](const auto& row,I t){return row.end()<=t;});
        for(;state!=states.end()&&state->start()<range.second;++state) {
            if((visited++&4095u)==0)poll(cancelled);
            if(state->kind!=1)continue;
            const I a=std::max(range.first,state->start()),b=std::min(range.second,state->end());
            if(b<=a)continue;
            if(b-a>9007199254740991LL-total)throw std::invalid_argument("frequency Running duration exceeds exact range");
            total+=b-a;
            auto member=d.membership.find(state->cpu());if(member==d.membership.end())continue;
            const auto& domain=d.domains[member->second];if(domain.reference<=0)continue;
            I frequency_cpu=state->cpu();
            if(d.store.point_rows("cpu_frequencies",frequency_cpu).empty()&&domain.association=="explicit_policy_membership")frequency_cpu=domain.representative;
            const auto& points=d.store.point_rows("cpu_frequencies",frequency_cpu);
            const auto& caps=d.store.point_rows("cpu_frequency_limits",domain.representative);
            const bool resume=detailed&&state-states.begin()>=2&&state[-1].kind==2&&
                state[-1].end()==a&&state[-1].start()==state[-2].end()&&state[-2].kind==1&&
                state[-2].cpu()==state->cpu()&&a-state[-1].start()<=max_runnable_gap_ns;
            auto observation=std::upper_bound(caps.begin(),caps.end(),a,[](I t,const auto& row){return t<row.stamp;});
            if(observation!=caps.begin())--observation;
            for(;detailed&&observation!=caps.end()&&observation->stamp<b;++observation) {
                if((visited++&4095u)==0)poll(cancelled);
                if(observation->b()<=0||observation->b()>=domain.reference)continue;
                const auto after=std::next(observation);
                const I left=std::max(a,observation->stamp),right=std::min(b,after==caps.end()?b:after->stamp);
                if(right<=left)continue;
                limit_overlap+=right-left;
                active_limits.emplace_back(Object{{"start_ns",left},{"end_ns",right},{"cpu",state->cpu()},
                    {"domain_id",domain.id},{"frequency_cap",observation->b()},
                    {"reference_frequency",domain.reference},{"reference_kind",domain.reference_kind},
                    {"limit_source_line",observation->line()}});
                stamp_limit_origin(active_limits.back(),*observation,d.store);
            }
            auto point=std::upper_bound(points.begin(),points.end(),a,[](I t,const auto& row){return t<row.stamp;});
            if(point!=points.begin())--point;
            for(;point!=points.end()&&point->stamp<b;++point) {
                if((visited++&4095u)==0)poll(cancelled);
                if(point->a()<=0)continue;
                const auto next=std::next(point);I left=std::max(a,point->stamp);
                const I right=std::min(b,next==points.end()?b:next->stamp);
                auto cap=std::upper_bound(caps.begin(),caps.end(),left,[](I t,const auto& row){return t<row.stamp;});
                while(left<right) {
                    const Point* active=cap==caps.begin()?nullptr:&*std::prev(cap);
                    const I end=cap==caps.end()?right:std::min(right,cap->stamp);
                    if(end<=left){++cap;continue;}
                    const double ratio=std::min(1.,double(point->a())/domain.reference);
                    const double loss=double(end-left)*(1-ratio);covered+=end-left;saved+=loss;
                    const auto compute_member=d.compute_membership.find(frequency_cpu);
                    const double scale=compute_member==d.compute_membership.end()?1.:
                        d.compute_clusters[compute_member->second].scale;
                    const double compute_ratio=ratio*scale;
                    if(work)work->append(left,end,compute_ratio);
                    compute_saved+=double(end-left)*(1-compute_ratio);
                    if(!detailed) {
                        left=end;if(cap!=caps.end()&&cap->stamp<=left)++cap;
                        continue;
                    }
                    const double ceiling=active&&active->b()>0?std::min(domain.reference,double(active->b())):domain.reference;
                    const I upper=active?active->b():0;
                    if(!response.steps.empty()) {
                        const auto last=response.steps.back().end;
                        const bool joined=resume&&left==a&&last==state[-1].start()&&point->stamp<last&&
                            (!active||active->stamp<last);
                        if(((left==a||left!=last)&&!joined)||response.cap!=upper)response.finish(intervals,cancelled);
                    }
                    response.cap=upper;
                    response.ceiling=ceiling;
                    const I gaps=response.steps.empty()?0:response.steps.back().gaps+(left-response.steps.back().end);
                    Value record=Object{{"start_ns",left},{"end_ns",end},{"cpu",state->cpu()},
                        {"domain_id",domain.id},{"frequency",point->a()},{"reference_frequency",domain.reference},
                        {"reference_kind",domain.reference_kind},{"ratio",ratio},{"source_line",point->line()},
                        {"compute_scale",scale},{"compute_ratio",compute_ratio},
                        {"frequency_cap",active&&active->b()>0?Value(active->b()):Value()},
                        {"limit_source_line",active?Value(active->line()):Value()},{"saved_ns",saved_time_ns(loss)}};
                    const bool capped=active&&active->b()>0&&active->b()<domain.reference;
                    const bool binding=capped&&point->a()>=double(active->b())*.98&&point->a()<=double(active->b())*1.02&&loss>0;
                    if(capped&&loss>0)stamp_limit_origin(record,*active,d.store);
                    response.steps.push_back({left,end,point->a(),gaps,point->a(),binding});
                    intervals.push_back(std::move(record));
                    if(binding) {
                        limited.push_back(intervals.back());
                        // Interval already carries the same limit origin.
                        cap_saved+=loss;
                    }
                    left=end;if(cap!=caps.end()&&cap->stamp<=left)++cap;
                }
            }
        }
        response.finish(intervals,cancelled);
    }
    if(!detailed)return Object{
        {"equivalent_running_ns",covered||!total?Value(total-saved_time_ns(compute_saved)):Value()},
        {"equivalent_known_running_ns",covered-saved_time_ns(compute_saved)},
        {"equivalent_unknown_running_ns",total-covered},
        {"equivalent_running_status",covered==total?"complete":covered?"partial":"unavailable"},
        {"equivalent_running_basis","perf-mcp-trace-cluster-scale/1"},
        {"unknown_running_policy","uncovered_running_not_shortened"}};
    Object limit_context;
    if(!active_limits.empty()) {
        const auto collect=[&](const char* family,const auto& names,const char* output) {
            Array observations;
            for(std::size_t index=0;index<names.size();++index) {
                const auto& points=d.store.point_rows(family,I(index));
                if(points.empty())continue;
                for(auto range=ranges.rbegin();range!=ranges.rend();++range) {
                    const auto upper=std::lower_bound(points.begin(),points.end(),range->second,
                        [](const auto& row,I time){return row.stamp<time;});
                    if(upper!=points.begin()&&std::prev(upper)->stamp>=range->first) {
                        const auto& point=*std::prev(upper);
                        observations.emplace_back(Object{{"name",std::string(names[index])},{"raw_value",point.a()},
                            {"timestamp_ns",point.stamp},{"source_line",point.line()}});
                        break;
                    }
                }
            }
            if(!observations.empty())limit_context[output]=std::move(observations);
        };
        collect("cpu_limit_temperatures",cpu_limit_temperature_names,"temperatures");
        collect("cpu_limit_requests",cpu_limit_request_names,"requests");
    }
    const I total_saved=saved_time_ns(saved),limit_saved=std::min(total_saved,saved_time_ns(cap_saved)),
        rise_saved=std::min(total_saved-limit_saved,saved_time_ns(response.ramp_saved));
    Array compute_clusters;
    for(const auto& cluster:d.compute_clusters) {
        Array cpus;for(I cpu:cluster.cpus)cpus.emplace_back(cpu);
        compute_clusters.emplace_back(Object{{"cpus",std::move(cpus)},
            {"observed_min_frequency",cluster.minimum},{"observed_max_frequency",cluster.maximum},
            {"compute_scale",cluster.scale}});
    }
    Object result{{"schema","cpu-frequency-supply/1"},{"domains",describe()},
        {"compute_policy","perf-mcp-trace-cluster-scale/1"},{"compute_scale_basis","heuristic_not_measured"},
        {"compute_clusters",std::move(compute_clusters)},{"compute_saved_ns",saved_time_ns(compute_saved)},
        {"cluster_saved_ns",std::max<I>(0,saved_time_ns(compute_saved)-total_saved)},
        {"total_running_ns",total},{"covered_running_ns",covered},{"coverage_ratio",total?double(covered)/total:0.},
        {"saved_ns",total_saved},{"limit_saved_ns",limit_saved},{"ramp_saved_ns",rise_saved},
        {"unexplained_saved_ns",total_saved-limit_saved-rise_saved},{"active_limit_overlap_ns",limit_overlap},
        {"sustained_low_saved_ns",std::min(total_saved-limit_saved-rise_saved,saved_time_ns(response.persistent_saved))},
        {"sustained_low_running_ns",response.persistent_running},
        {"intervals",std::move(intervals)},{"limit_intervals",std::move(limited)},{"ramp_intervals",std::move(response.ramps)},
        {"active_limit_intervals",std::move(active_limits)},
        {"model","linear_frequency_scaling"},{"minimum_response_delay_ns",response_delay_ns},
        {"max_runnable_gap_ns",max_runnable_gap_ns},
        {"attribution","disjoint_running_intervals_sources_included_in_total_not_additive"}};
    if(!d.capacity_topology.null())result["cpu_capacity_topology"]=d.capacity_topology;
    if(!limit_context.empty())result["limit_context"]=std::move(limit_context);
    return result;
}
void normalized_frequency_columns(const Value& supply,std::vector<I>& bounds,std::vector<I>& cpus,std::vector<double>& values) {
    bounds.clear();cpus.clear();values.clear();
    for(const auto& row:rows(get(supply,"intervals"))) {
        bounds.insert(bounds.end(),{get(row,"start_ns").integer(),get(row,"end_ns").integer()});
        cpus.push_back(get(row,"cpu").integer());
        values.push_back(real(get(row,"compute_ratio").null()?get(row,"ratio"):get(row,"compute_ratio")));
    }
}
}
