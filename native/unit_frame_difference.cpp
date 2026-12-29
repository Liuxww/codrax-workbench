#include "unit_frame_difference.h"

#include "conclusion_impact.h"
#include "interval_sets.h"
#include "function_load_identity.h"
#include "unit_grouping.h"
#include "marker_semantics.h"
#include "priority_rank.h"
#include "priority_semantics.h"
#include <algorithm>
#include <array>
#include <map>
#include <numeric>
#include <set>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
const Value& f(const Value& v,const char* key){static const Value missing;const auto* o=std::get_if<Object>(&v.data);if(!o)return missing;const auto i=o->find(key);return i==o->end()?missing:i->second;}
bool yes(const Value& v){const auto* b=std::get_if<bool>(&v.data);return b&&*b;}
const Array& rows(const Value& v){static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;}
I number(const Value& v,const char* key){return f(v,key).integer();}
constexpr std::array<const char*,5> states{{"running","runnable","sleep","d","io"}};
const Value& branch(const Value& v,const char* state){
    for(const auto& row:rows(f(f(v,"native_scheduler_selection"),"branches")))
        if(f(row,"state").text()==state)return row;
    static const Value empty;return empty;
}
bool excluded(const Value& v,const std::string& mechanism){
    const auto& policy=f(v,"analysis_policy");
    const auto& constraints=f(policy,"_constraints").null()?f(policy,"constraints"):f(policy,"_constraints");
    for(const auto& name:rows(f(constraints,"exclude_mechanisms")))if(name.text()==mechanism)return true;
    return false;
}
Value cause(const Value& raw,const char* state,const char* mechanism,I target,I baseline,I delta){
    Value result=raw;
    if(!std::holds_alternative<Object>(result.data))result=Object{};
    auto& fields=std::get<Object>(result.data);
    for(const auto* key:{"signature_key","root_cause_display","root_cause","id"})fields.erase(key);
    if(std::string(mechanism)!="function_load") {
        result["function"]=Value();result["function_detail"]=Value();
        result["other_function_details"]=Array{};
    }
    if(std::string(state)!="runnable")result["priority_detail"]=Value();
    result["mechanism"]=mechanism;result["root_cause_id"]=mechanism;
    result["state"]=state;result["scheduler_state"]=state;
    result["status"]="supported";result["causal_claim"]=true;
    result["target_contribution_ns"]=target;result["baseline_contribution_ns"]=baseline;
    result["contribution_delta_ns"]=target-baseline;
    result["impact_duration_ns"]=std::min(delta,target-baseline);
    result["impact_threshold_ns"]=1000;result["impact_admission"]="admitted";
    result["conclusion_impact_policy"]="paired-positive-difference/1";
    result["baseline_absence_policy"]="missing_observation_is_zero";
    result["reason"]="基于两帧同类观测的正向调度状态差异";
    return result;
}
// Identity is semantic across captures. Thread IDs and per-capture call IDs
// cannot identify the same observation in two different Trace files.
std::string identity(const Value& v,const char* key){
    const auto text=f(v,key).text();
    return std::string(key)=="thread_name"?grouping::canonical_thread(text):text;
}
const Value* largest_difference(const Array& target,const Array& baseline,
        const char* key,const char* amount,I& base,I& increase){
    std::map<std::string,I> totals;
    for(const auto& row:baseline){const auto id=identity(row,key);if(!id.empty())totals[id]+=number(row,amount);}
    const Value* selected=nullptr;increase=0;base=0;
    for(const auto& row:target){
        const auto id=identity(row,key);if(id.empty())continue;
        const I b=totals[id],d=number(row,amount)-b;
        if(d>increase){selected=&row;increase=d;base=b;}
    }
    return selected;
}
Array function_work_groups(const Array& functions,bool eligible_only) {
    Array grouped;std::map<std::string,std::size_t> positions;
    for(const auto& fn:functions) {
        const auto raw=f(fn,"name").text();
        if(eligible_only&&(!yes(f(fn,"measurement_complete"))||number(fn,"eligible_calls")<=0||
            perfsage::frame_envelope_wrapper(raw)||perfsage::binder_transport_wrapper(raw)))continue;
        const auto key=perfsage::analysis::function_load_key(raw);
        const auto [at,inserted]=positions.emplace(key,grouped.size());
        if(inserted) {
            grouped.push_back(fn);auto& group=grouped.back();group["name"]=key;
            if(key!=raw){group["grouping"]=perfsage::analysis::function_load_grouping(key);group["raw_function_names"]=Array{raw};group["raw_function_name_count"]=I(1);}
            continue;
        }
        auto& group=grouped[at->second];
        for(const auto* field:{"calls","eligible_calls","exclusive_running_ns","exclusive_wall_ns",
                              "equivalent_exclusive_running_ns","uncovered_exclusive_running_ns",
                              "inclusive_running_ns","inclusive_wall_ns","running_ns","wall_ns"}) {
            const I n=number(fn,field),previous=number(group,field);
            if(n<0||previous<0||n>9007199254740991LL-previous)throw std::overflow_error("paired grouped function load outside exact range");
            group[field]=previous+n;
        }
        if(f(group,"raw_function_names").null())group["raw_function_names"]=Array{};
        group["raw_function_name_count"]=std::max<I>(1,number(group,"raw_function_name_count"))+1;
        if(group["raw_function_names"].items().size()<16)group["raw_function_names"].push(raw);
        if(f(group,"source_call_ids").null())group["source_call_ids"]=Array{};
        for(const auto& id:rows(f(fn,"source_call_ids")))
            if(group["source_call_ids"].items().size()<16)group["source_call_ids"].push(id);
    }
    return grouped;
}
Value sleep_witness(const Value& v){
    for(const auto& row:rows(f(v,"hypotheses")))
        if(number(f(row,"sleep_detail"),"contribution_ns")>0)return row;
    return f(v,"primary_conclusion");
}
struct BlockerGroup {
    struct Side {
        I total=0,segments=0;
        std::vector<const Value*> members;
    } target,baseline;
    std::string process,family,problem;
};
std::string blocker_problem(const Value& root) {
    if(f(root,"status").text()!="supported")return {};
    const auto key=grouping::concrete_signature(root);
    return key.null()?f(root,"mechanism").text():key.json();
}
BlockerGroup largest_blocker_difference(const Array& target,const Array& baseline) {
    // Compare process names across captures, but require one process instance
    // per side. The ranking already has one contribution per physical thread.
    using Family=std::pair<std::string,std::string>;
    std::map<std::pair<Family,std::string>,std::size_t> index;
    std::set<Family> ambiguous,unknown_baseline;
    std::set<std::string> unresolved;
    std::vector<BlockerGroup> groups;
    auto collect=[&](const Array& blockers,bool reference) {
        std::map<Family,I> owners;
        for(const auto& row:blockers) {
            const auto name=f(row,"thread_name").text();
            if(name.empty())continue;
            const auto process=f(row,"process_name").text();
            const auto family=grouping::blocker_thread(name);
            // An unidentified peer on either side could belong to any process
            // in this family. Its absence from one process is not observed.
            if(process.empty()){unresolved.insert(family);continue;}
            const Family peer{process,family};
            const auto pid=number(row,"process_id");
            const auto [owner,first]=owners.emplace(peer,pid);
            if(!first&&(family=="binder"||family=="HwBinder"||family=="OS_IPC"||family=="OS_FFRT"||
                pid<=0||owner->second!=pid))ambiguous.insert(peer);
            const auto problem=blocker_problem(f(f(row,"result"),"primary_conclusion"));
            if(reference&&problem.empty())unknown_baseline.insert(peer);
            const auto [it,inserted]=index.emplace(std::make_pair(peer,problem),groups.size());
            if(inserted)groups.push_back({{},{},process,family,problem});
            auto& group=groups[it->second];
            auto& side=reference?group.baseline:group.target;
            side.total+=number(row,"contribution_ns");
            side.segments+=I(rows(f(row,"segment_contributions")).size());
            side.members.push_back(&row);
        }
    };
    collect(target,false);collect(baseline,true);
    BlockerGroup best;
    for(auto& group:groups) {
        const Family peer{group.process,group.family};
        if(ambiguous.count(peer)||unresolved.count(group.family))continue;
        // An unclassified wait cannot prove that a particular cause was absent.
        if(!group.problem.empty()&&unknown_baseline.count(peer))continue;
        if(group.target.total-group.baseline.total>best.target.total-best.baseline.total)
            best=std::move(group);
    }
    return best;
}
Array blocker_members(const BlockerGroup::Side& side) {
    Array members;
    for(const auto* row:side.members) {
        auto& member=members.emplace_back(Object{});
        for(const auto* key:{"thread_id","thread_name","process_id","process_name","contribution_ns"})
            if(!f(*row,key).null())member[key]=f(*row,key);
        member["sleep_segment_count"]=I(rows(f(*row,"segment_contributions")).size());
    }
    return members;
}
}

// Measure the main timeline before any Sleep delegation. Parallel render work
// can explain a wait, but cannot extend the wall clock a second time.
Value measure_difference_window(const facts::Store& store,const ScopeDescriptor& scope,
        const ScopeEvidence& evidence,const ControlView& control) {
    const FrameLink* callback=nullptr;
    for(const auto& link:scope.frame_links) {
        if(link.tid!=scope.tid||(link.role!="main"&&link.role!="exact_frame_identity"))continue;
        if(callback){callback=nullptr;break;}
        if(scope.start_ns<=link.start_ns&&link.start_ns<link.end_ns&&link.end_ns<=scope.end_ns)
            callback=&link;
    }
    std::vector<perfsage::Span> spans;
    for(std::size_t i=0;i<evidence.calls.size/9;++i) {
        if((i&4095u)==0&&control.cancelled&&*control.cancelled)throw std::runtime_error("frame difference cancelled");
        const auto* call=evidence.calls.data+i*9;
        if(!call[8]||!call[7])continue;
        const auto& name=evidence.names.data[call[6]];
        if(perfsage::frame_envelope_wrapper(name)||name.find("ReceiveVsync")!=std::string::npos)continue;
        spans.emplace_back(call[0],call[1]);
    }
    const auto marked=perfsage::interval_union(std::move(spans));
    const auto& timeline=store.state_rows(scope.tid);
    auto it=std::lower_bound(timeline.begin(),timeline.end(),scope.start_ns,
        [](const facts::State& s,I t){return s.end()<=t;});
    std::size_t marker=0,poll=0;
    Value result=Object{{"tid",scope.tid},{"phases",Array{}}};
    const auto measure=[&](I a,I b) {
        Value phase=Object{{"start_ns",a},{"end_ns",b},{"states_ns",Object{}}};
        std::array<I,5> elapsed{};I covered=0;
        while(it!=timeline.end()&&it->start()<b) {
            if((poll++&4095u)==0&&control.cancelled&&*control.cancelled)throw std::runtime_error("frame difference cancelled");
            const I start=std::max(a,it->start()),end=std::min(b,it->end());
            if(it->kind>=1&&it->kind<=5)elapsed[it->kind-1]+=end-start;
            if(it->kind==1) {
                while(marker<marked.size()&&marked[marker].second<=start)++marker;
                for(auto j=marker;j<marked.size()&&marked[j].first<end;++j)
                    covered+=std::min(end,marked[j].second)-std::max(start,marked[j].first);
            }
            if(it->end()>b)break;
            ++it;
        }
        for(std::size_t i=0;i<states.size();++i)phase["states_ns"][states[i]]=elapsed[i];
        phase["unknown_ns"]=b-a-std::accumulate(elapsed.begin(),elapsed.end(),I(0));
        phase["unmarked_running_ns"]=elapsed[0]-covered;
        result["phases"].push(std::move(phase));
    };
    if(callback) {
        measure(scope.start_ns,callback->start_ns);
        measure(callback->start_ns,callback->end_ns);
        measure(callback->end_ns,scope.end_ns);
    } else measure(scope.start_ns,scope.end_ns);
    return result;
}

namespace {
Value whole_window(const Array& parts) {
    Value total=Object{{"start_ns",f(parts.front(),"start_ns")},{"end_ns",f(parts.back(),"end_ns")},{"states_ns",Object{}}};
    for(const auto& p:parts) {
        for(const auto* key:{"unknown_ns","unmarked_running_ns"})total[key]=number(total,key)+number(p,key);
        for(const auto* state:states)total["states_ns"][state]=number(f(total,"states_ns"),state)+number(f(p,"states_ns"),state);
    }
    return total;
}

void attribute_difference(Value& result,const Value& target,const Value& baseline) {
    const auto& t=f(target,"difference_window");const auto& b=f(baseline,"difference_window");
    const auto& left=rows(f(t,"phases"));const auto& right=rows(f(b,"phases"));
    result["causes"]=Array{};
    result["status"]="unexplained";
    if(left.empty()||right.empty())return;
    const Value a=whole_window(left),z=whole_window(right);
    const auto duration=[](const Value& p){return number(p,"end_ns")-number(p,"start_ns");};
    const I wall=duration(a)-duration(z);
    const I minimum=perfsage::conclusion_impact_threshold(number(a,"start_ns"),number(a,"end_ns"));
    result["minimum_difference_ns"]=minimum;
    const bool split=left.size()==3&&right.size()==3;
    Value out=Object{{"schema","frame-delta-attribution/2"},{"wall_delta_ns",wall},
        {"target_ns",duration(a)},{"baseline_ns",duration(z)},{"target_tid",f(t,"tid")},{"baseline_tid",f(b,"tid")},
        {"target_unknown_ns",f(a,"unknown_ns")},{"baseline_unknown_ns",f(z,"unknown_ns")},
        {"phases",Array{}},{"main_state_deltas_ns",Object{}},{"primary",Value()}};
    for(const auto* state:states)out["main_state_deltas_ns"][state]=number(f(a,"states_ns"),state)-number(f(z,"states_ns"),state);
    constexpr const char* names[]={"before_callback","callback","after_callback"};
    I largest=0,positive_cells=0;
    std::size_t primary_index=0;
    for(std::size_t i=0;i<(split?3u:1u);++i) {
        const auto& x=split?left[i]:a;const auto& y=split?right[i]:z;
        const I delta=duration(x)-duration(y);
        const char* phase=split?names[i]:"whole_frame";
        Value part=Object{{"phase",phase},{"target",x},{"baseline",y},{"delta_ns",delta},{"state_deltas_ns",Object{}}};
        I peak=0;const char* key=nullptr;
        constexpr const char* labels[]={"CPU 执行增加","调度等待增加","休眠等待增加","不可中断等待增加","IO 等待增加"};
        std::size_t dominant=0;
        for(std::size_t j=0;j<states.size();++j) {
            const auto* state=states[j];
            const I d=number(f(x,"states_ns"),state)-number(f(y,"states_ns"),state);
            part["state_deltas_ns"][state]=d;
            if(d>0)++positive_cells;
            if(d>peak){peak=d;key=state;dominant=j;}
        }
        if(wall>0&&delta>largest) {
            largest=delta;primary_index=i;
            Value primary=Object{{"phase",phase},{"phase_delta_ns",delta},{"thread_role","main"},{"causal_claim",false}};
            if(key&&number(x,"unknown_ns")==0&&number(y,"unknown_ns")==0) {
                primary["state"]=key;primary["delta_ns"]=peak;
                primary["target_ns"]=f(f(x,"states_ns"),key);primary["baseline_ns"]=f(f(y,"states_ns"),key);
                primary["kind"]="state_increase";
                if(std::string(key)=="running"&&!excluded(target,"unknown_cpu_execution")) {
                    const I missing=number(x,"unmarked_running_ns")-number(y,"unmarked_running_ns");
                    primary["unmarked_delta_ns"]=missing;
                    if(missing>0&&missing>=peak-missing)primary["kind"]="unknown_cpu_execution";
                }
            }else primary["kind"]="scheduler_gap";
            constexpr const char* periods[]={"回调前","回调内","回调后"};
            primary["label"]=std::string(split?periods[i]:"整窗")+"主线程"+
                (f(primary,"state").null()?"调度记录不完整":labels[dominant]);
            out["primary"]=std::move(primary);
        }
        out["phases"].push(std::move(part));
    }
    // Only admit a bilateral measurement of the dominant main-thread change.
    // Independent estimates and parallel render work never settle this clock.
    if(wall<=0)result["status"]="no_regression";
    else if(number(a,"unknown_ns")||number(z,"unknown_ns"))result["status"]="incomplete";
    else {
        const auto& primary=f(out,"primary");
        const I peak=number(primary,"delta_ns");
        const auto& part=rows(f(out,"phases"))[primary_index];
        const auto state=f(primary,"state").text();
        const bool cpu=state=="running";
        const char* mechanism=cpu?"function_load":"lock_contention";
        // Select within the dominant phase. A larger target-only point or an
        // observation in another phase must not hide a measurable bilateral delta.
        if((cpu||state=="sleep")&&!excluded(target,mechanism)&&
           f(primary,"kind").text()!="unknown_cpu_execution") {
            const char* table=cpu?"functions":"java_locks";
            const char* key=cpu?"name":"caller";
            const char* amount=cpu?"exclusive_running_ns":"impact_ns";
            const auto eligible=[&](const Value& row,const Value& phase) {
                const auto id=f(row,key).text();
                if(id.empty()||number(row,"start_ns")<number(phase,"start_ns")||
                   number(row,"end_ns")<=number(row,"start_ns")||number(row,"end_ns")>number(phase,"end_ns"))return false;
                if(!cpu)return f(row,"lock_kind").text()=="java_monitor";
                return yes(f(row,"measurement_complete"))&&number(row,"eligible_calls")>0&&
                    !perfsage::frame_envelope_wrapper(id)&&!perfsage::binder_transport_wrapper(id)&&
                    perfsage::analysis::function_load_key(id)==id;
            };
            std::map<std::string,const Value*> refs;
            for(const auto& row:rows(f(baseline,table)))
                if(eligible(row,f(part,"baseline")))refs.emplace(f(row,key).text(),&row);
            const I threshold=std::max({peak,largest,wall})/2+1;
            const Value* winner=nullptr;const Value* witness=nullptr;
            I best=threshold-1;
            for(const auto& row:rows(f(target,table))) {
                if(!eligible(row,f(part,"target")))continue;
                const auto ref=refs.find(f(row,key).text());
                if(ref==refs.end())continue;
                const auto& other=*ref->second;
                const I increase=number(row,amount)-number(other,amount);
                if(increase<best||increase<threshold)continue;
                if(cpu&&number(row,"equivalent_exclusive_running_ns")<=number(other,"equivalent_exclusive_running_ns"))continue;
                if(increase==best){winner=nullptr;continue;}
                winner=&row;witness=&other;best=increase;
            }
            // Impact is capped by the state increase, even when the function grew more.
            if(winner&&std::min(best,peak)>=minimum) {
                const I current=number(*winner,amount),base=number(*witness,amount);
                Value c=cause(Value(),cpu?"running":"sleep",mechanism,current,base,peak);
                c["measurement_basis"]=amount;
                c["baseline_absence_policy"]="bilateral_measurement_required";
                c["conclusion_impact_policy"]="dominant-main-phase/2";
                c["impact_threshold_ns"]=std::max(threshold,minimum);
                c["reason"]="主增量所在阶段双侧同名观测实测";
                if(cpu) {
                    c["function"]=f(*winner,key);
                    c["function_detail"]=*winner;
                    auto& detail=c["function_detail"];
                    detail["baseline_calls"]=f(*witness,"calls");
                    detail["baseline_eligible_calls"]=f(*witness,"eligible_calls");
                    detail["baseline_exclusive_running_ns"]=base;
                    detail["exclusive_running_delta_ns"]=best;
                    detail["baseline_equivalent_exclusive_running_ns"]=f(*witness,"equivalent_exclusive_running_ns");
                    detail["baseline_uncovered_exclusive_running_ns"]=f(*witness,"uncovered_exclusive_running_ns");
                    detail["equivalent_exclusive_running_delta_ns"]=number(*winner,"equivalent_exclusive_running_ns")-
                        number(*witness,"equivalent_exclusive_running_ns");
                } else c["wait_detail"]=*winner;
                c["baseline_start_ns"]=f(*witness,"start_ns");
                c["baseline_end_ns"]=f(*witness,"end_ns");
                const auto signature=grouping::concrete_signature(c);
                // A mechanism alone is a category. Require its concrete function or lock caller.
                if(rows(signature).size()>=2) {
                    c["signature_key"]=signature;
                    grouping::project_cause_display(c);
                    c["root_cause"]=f(f(c,"root_cause_display"),"title");
                    c["rank"]=1;out["matched_rank"]=1;
                    result["status"]=positive_cells==1&&best==peak?"explained":"partial";
                    result["causes"].push(std::move(c));
                }
            }
        }
    }
    // Describe only this confirmed pair's dominant increase. Neither a named
    // phase nor a target-only observation establishes a bilateral mechanism.
    if(wall>0) {
        const auto& primary=f(out,"primary");
        Value explanation=Object{{"level",f(primary,"state").null()?1:2}};
        if(!f(out,"matched_rank").null()) {
            const auto& chosen=rows(f(result,"causes")).front();
            const auto& fn=f(chosen,"function_detail");
            explanation["level"]=4;
            explanation["mechanism"]=f(chosen,"mechanism");
            explanation["object"]=fn.null()?f(f(chosen,"wait_detail"),"caller"):f(chosen,"function");
            if(!fn.null()) {
                const I count=number(fn,"calls"),before=number(fn,"baseline_calls");
                explanation["calls"]=count;
                explanation["baseline_calls"]=before;
                // More invocations explain the measured exclusive CPU growth
                // when even mean CPU per call did not rise. This says nothing
                // about why the application issued them or whether they are avoidable.
                if(count>before&&before>0&&count==number(fn,"eligible_calls")&&
                   before==number(fn,"baseline_eligible_calls")&&
                   static_cast<long double>(number(fn,"exclusive_running_ns"))*before<=
                   static_cast<long double>(number(fn,"baseline_exclusive_running_ns"))*count) {
                    explanation["level"]=5;
                    explanation["driver"]="increased_calls_without_mean_increase";
                }
            }
        }
        out["explanation"]=std::move(explanation);
    }
    result["attribution"]=std::move(out);
}
}

static Value local_frame_difference(const Value& target,const Value& baseline,const ControlView& control){
    Value result=Object{{"schema","native-frame-difference/1"},{"status","unexplained"},
        {"causes",Array{}},{"state_deltas_ns",Object{}},{"state_order",Array{}},
        {"minimum_difference_ns",1},{"baseline_absence_policy","missing_observation_is_zero"}};
    if(yes(f(target,"guarded"))||yes(f(baseline,"guarded"))){
        result["status"]="identity_or_constraint_guard";return result;
    }
    std::array<I,5> deltas{},order{{0,1,2,3,4}};
    for(std::size_t i=0;i<5;++i){
        deltas[i]=number(f(target,"states_ns"),states[i])-number(f(baseline,"states_ns"),states[i]);
        result["state_deltas_ns"][states[i]]=deltas[i];
    }
    std::stable_sort(order.begin(),order.end(),[&](I a,I b){return deltas[std::size_t(a)]>deltas[std::size_t(b)];});
    for(const I index:order){
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame difference cancelled");
        const auto state=states[std::size_t(index)];const I delta=deltas[std::size_t(index)];
        if(delta<=0)continue;
        result["state_order"].push(state);
        Value selected;const auto& raw=branch(target,state);
        if(index==0){
            const auto& supply=f(target,"supply_counterfactual");
            if(number(supply,"branch")==1&&!excluded(target,"cpu_supply")){
                // Full target-frame counterfactual, including non-Running time.
                // The baseline's missing frequency point cannot veto it.
                selected=cause(raw,state,"cpu_supply",number(supply,"impact_duration_ns"),0,delta);
                selected["supply_counterfactual"]=supply;
            }else if(!excluded(target,"function_load")){
                const auto work=function_work_groups(rows(f(target,"functions")),true);
                const auto reference=function_work_groups(rows(f(baseline,"functions")),false);
                I base=0,increase=0;
                const auto* fn=largest_difference(work,reference,"name","equivalent_exclusive_running_ns",base,increase);
                if(fn){
                    selected=cause(Value(),state,"function_load",number(*fn,"equivalent_exclusive_running_ns"),base,delta);
                    selected["function"]=f(*fn,"name");selected["function_detail"]=*fn;
                    auto& detail=selected["function_detail"];
                    I raw_base=0,uncovered=0;
                    for(const auto& ref:reference)if(f(ref,"name").text()==f(*fn,"name").text()) {
                        raw_base=number(ref,"exclusive_running_ns");
                        uncovered=number(ref,"uncovered_exclusive_running_ns");
                    }
                    detail["baseline_exclusive_running_ns"]=raw_base;
                    detail["exclusive_running_delta_ns"]=number(*fn,"exclusive_running_ns")-raw_base;
                    detail["baseline_equivalent_exclusive_running_ns"]=base;
                    detail["baseline_uncovered_exclusive_running_ns"]=uncovered;
                    detail["equivalent_exclusive_running_delta_ns"]=increase;
                }
            }
        }else if(index==1){
            const auto& priority=f(raw,"priority_detail");
            const auto& base_priority=f(branch(baseline,state),"priority_detail");
            const auto& p=f(priority,"selected_priority");const auto& b=f(base_priority,"selected_priority");
            const auto rank=analysis::priority_rank(analysis::priority_direction(f(priority,"semantics").text()),p.integer(-1));
            const auto base_rank=analysis::priority_rank(analysis::priority_direction(f(base_priority,"semantics").text()),b.integer(-1));
            if(base_rank>=0&&rank>base_rank&&!excluded(target,"priority_insufficiency")){
                selected=cause(raw,state,"priority_insufficiency",number(f(target,"states_ns"),state),number(f(baseline,"states_ns"),state),delta);
                selected["priority_detail"]["baseline_selected_priority"]=b;
                selected["priority_detail"]["baseline_semantics"]=f(base_priority,"semantics");
                selected["priority_detail"]["selected_priority_rank"]=rank;
                selected["priority_detail"]["baseline_priority_rank"]=base_rank;
                selected["priority_detail"]["priority_changed"]=true;
            }else if(!excluded(target,"cpu_scheduling_delay")){
                I base=0,increase=0;
                const auto* thread=largest_difference(rows(f(f(target,"resource_context"),"runnable_running_threads")),
                    rows(f(f(baseline,"resource_context"),"runnable_running_threads")),"thread_name","running_ns",base,increase);
                if(thread){
                    selected=cause(raw,state,"cpu_scheduling_delay",number(*thread,"running_ns"),base,delta);
                    selected["priority_detail"]["competitors"]=Array{*thread};
                    selected["priority_detail"]["competitors"].items().front()["baseline_running_ns"]=base;
                    selected["priority_detail"]["competitors"].items().front()["running_delta_ns"]=increase;
                }
            }
        }else if(index==2){
            Array locks=rows(f(target,"java_locks")),base_locks=rows(f(baseline,"java_locks"));
            if(locks.empty()&&!f(f(target,"evidence"),"java_lock").null())locks.push_back(f(f(target,"evidence"),"java_lock"));
            if(base_locks.empty()&&!f(f(baseline,"evidence"),"java_lock").null())base_locks.push_back(f(f(baseline,"evidence"),"java_lock"));
            I base=0,increase=0;
            const auto* lock=largest_difference(locks,base_locks,"caller","impact_ns",base,increase);
            if(lock&&!excluded(target,"lock_contention")){
                selected=cause(raw,state,"lock_contention",number(*lock,"impact_ns"),base,delta);
                selected["wait_detail"]=*lock;
            }else{
                const auto& blockers=rows(f(target,"blockers"));
                const auto& references=rows(f(baseline,"blockers"));
                const auto group=largest_blocker_difference(blockers,references);
                auto witness=sleep_witness(target);const auto& detail=f(witness,"sleep_detail");
                if(!group.target.members.empty()&&!excluded(target,"sleep_dependency")){
                    const auto& blocker=*group.target.members.front();
                    // A single member's nested cause cannot explain a whole pool.
                    const Value empty;
                    const auto& nested=group.target.members.size()==1?f(blocker,"result"):empty;
                    const auto& root=f(nested,"primary_conclusion");
                    const auto mechanism=f(root,"status").text()=="supported"?"sleep_dependency":"synchronous_wait";
                    if(!excluded(target,mechanism)) {
                        selected=cause(raw,state,mechanism,group.target.total,group.baseline.total,delta);
                        selected["sleep_detail"]=Object{{"blocker_thread_id",f(blocker,"thread_id")},
                            {"blocker_thread_name",f(blocker,"thread_name")},{"root_cause",root},
                            {"blocked_function",f(detail,"blocked_function")},{"sleep_segment_count",group.target.segments},
                            {"contribution_ns",group.target.total},{"baseline_contribution_ns",group.baseline.total},
                            {"blocker_state_observation",f(nested,"blocker_state_observation")}};
                        auto& sleep=selected["sleep_detail"];
                        sleep["worker_key"]=group.family;
                        sleep["members"]=blocker_members(group.target);
                        sleep["baseline_members"]=blocker_members(group.baseline);
                    }
                }else if(blockers.empty()&&references.empty()&&!excluded(target,"sleep_dependency")){
                    // A measured non-increase must not fall back to a single witness.
                    const auto base_witness=sleep_witness(baseline);const auto& bd=f(base_witness,"sleep_detail");
                    const auto name=grouping::blocker_thread(f(detail,"blocker_thread_name").text());
                    const bool peer=name==grouping::blocker_thread(f(bd,"blocker_thread_name").text());
                    const auto prior=blocker_problem(f(bd,"root_cause"));
                    if(peer&&prior.empty()&&number(bd,"contribution_ns"))continue;
                    const I b=peer&&prior==blocker_problem(f(detail,"root_cause"))?number(bd,"contribution_ns"):0;
                    if(number(detail,"contribution_ns")>b&&!name.empty()&&f(f(detail,"root_cause"),"status").text()=="supported"){
                        selected=cause(raw,state,"sleep_dependency",number(detail,"contribution_ns"),b,delta);
                        selected["sleep_detail"]=detail;
                        selected["sleep_detail"]["baseline_contribution_ns"]=b;
                    }
                }
            }
        }else{
            const bool io=index==4;const char* mechanism=io?"io_blocking":"lock_contention";
            if(!excluded(target,mechanism)){
                const auto field=io?"io_files":"d_waits";I base=0,increase=0;
                const auto* item=largest_difference(rows(f(f(target,"evidence"),field)),rows(f(f(baseline,"evidence"),field)),
                    io?"file":"caller","impact_ns",base,increase);
                if(item){
                    selected=cause(raw,state,mechanism,number(*item,"impact_ns"),base,delta);
                    selected[io?"io_detail":"wait_detail"]=*item;
                    selected[io?"io_detail":"wait_detail"]["baseline_impact_ns"]=base;
                }
            }
        }
        if(selected.null())continue;
        const auto signature=grouping::concrete_signature(selected);
        if(!signature.null())selected["signature_key"]=signature;
        grouping::project_cause_display(selected);
        selected["root_cause"]=f(f(selected,"root_cause_display"),"title");
        selected["rank"]=I(result["causes"].items().size()+1);
        result["causes"].push(std::move(selected));
    }
    if(!result["causes"].items().empty())result["status"]="explained";
    return result;
}

Value frame_difference(const Value& target,const Value& baseline,const ControlView& control){
    auto result=local_frame_difference(target,baseline,control);
    if(yes(f(target,"guarded"))||yes(f(baseline,"guarded")))return result;

    std::map<std::string,Value> selected;
    for(const auto& row:rows(f(result,"causes")))selected[f(row,"state").text()]=row;
    attribute_difference(result,target,baseline);
    for(const auto& component:rows(f(target,"components"))) {
        const Value* reference=nullptr;bool ambiguous=false;
        for(const auto& candidate:rows(f(baseline,"components")))
            if(f(candidate,"thread_role").json()==f(component,"thread_role").json()&&
                grouping::canonical_thread(f(candidate,"thread_name").text())==grouping::canonical_thread(f(component,"thread_name").text())){
                if(reference){ambiguous=true;break;}reference=&candidate;
            }
        if(ambiguous)continue;
        const Value zero=Object{};
        auto compared=local_frame_difference(component,reference?*reference:zero,control);
        for(const auto state:states)result["state_deltas_ns"][state]=
            number(result.at("state_deltas_ns"),state)+number(compared.at("state_deltas_ns"),state);
        for(auto row:rows(compared.at("causes"))) {
            const auto key=f(row,"state").text();auto found=selected.find(key);
            const bool priority=f(row,"mechanism").text()=="priority_insufficiency";
            const bool previous_priority=found!=selected.end()&&f(found->second,"mechanism").text()=="priority_insufficiency";
            if(found==selected.end()||(priority&&!previous_priority)||
                (priority==previous_priority&&number(row,"contribution_delta_ns")>number(found->second,"contribution_delta_ns"))) {
                row["thread_id"]=f(component,"thread_id");row["thread_role"]=f(component,"thread_role");
                selected[key]=std::move(row);
            }
        }
    }
    std::array<I,5> order{{0,1,2,3,4}};
    std::stable_sort(order.begin(),order.end(),[&](I a,I b){return number(result.at("state_deltas_ns"),states[std::size_t(a)])>
        number(result.at("state_deltas_ns"),states[std::size_t(b)]);});
    result["local_observations"]=Array{};result["state_order"]=Array{};
    for(const auto index:order){const auto state=states[std::size_t(index)];
        if(number(result.at("state_deltas_ns"),state)<=0)continue;
        result["state_order"].push(state);
        const auto found=selected.find(state);if(found==selected.end())continue;
        auto& row=found->second;
        if(!rows(f(result,"causes")).empty()&&f(row,"thread_role").text()!="render"&&
                f(row,"state").text()==f(rows(f(result,"causes")).front(),"state").text())continue;
        row["status"]="observation";row["causal_claim"]=false;row["impact_admission"]="not_admitted";
        row["reason"]="局部量测，不作为主要差异归因";
        result["local_observations"].push(std::move(row));
    }
    auto& ordered=result["local_observations"].items();
    std::stable_sort(ordered.begin(),ordered.end(),[](const Value& a,const Value& b){
        return number(a,"impact_duration_ns")>number(b,"impact_duration_ns");
    });
    for(std::size_t i=0;i<ordered.size();++i)ordered[i]["rank"]=I(i+1);
    return result;
}
}
