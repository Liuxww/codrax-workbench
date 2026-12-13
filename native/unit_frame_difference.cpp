#include "unit_frame_difference.h"
#include "function_load_identity.h"
#include "unit_grouping.h"
#include "marker_semantics.h"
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
    result["impact_threshold_ns"]=1;result["impact_admission"]="admitted";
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
            const bool changed=!p.null()&&!b.null()&&p.json()!=b.json()&&
                f(priority,"semantics").text()!="unknown"&&
                !f(priority,"semantics").text().empty()&&f(priority,"semantics").json()==f(base_priority,"semantics").json();
            if(changed&&!excluded(target,"priority_insufficiency")){
                selected=cause(raw,state,"priority_insufficiency",number(f(target,"states_ns"),state),number(f(baseline,"states_ns"),state),delta);
                selected["priority_detail"]["baseline_selected_priority"]=b;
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
                I blocker_base=0,blocker_increase=0;
                const auto* blocker=largest_difference(rows(f(target,"blockers")),rows(f(baseline,"blockers")),
                    "thread_name","contribution_ns",blocker_base,blocker_increase);
                auto witness=sleep_witness(target);const auto& detail=f(witness,"sleep_detail");
                const auto base_witness=sleep_witness(baseline);const auto& bd=f(base_witness,"sleep_detail");
                const auto name=grouping::canonical_thread(f(detail,"blocker_thread_name").text());
                const I b=!name.empty()&&name==grouping::canonical_thread(f(bd,"blocker_thread_name").text())?number(bd,"contribution_ns"):0;
                if(blocker&&!excluded(target,"sleep_dependency")){
                    const auto& root=f(f(*blocker,"result"),"primary_conclusion");
                    const auto mechanism=f(root,"status").text()=="supported"?"sleep_dependency":"synchronous_wait";
                    if(!excluded(target,mechanism)) {
                        selected=cause(raw,state,mechanism,number(*blocker,"contribution_ns"),blocker_base,delta);
                        selected["sleep_detail"]=Object{{"blocker_thread_id",f(*blocker,"thread_id")},
                            {"blocker_thread_name",f(*blocker,"thread_name")},{"root_cause",root},
                            {"blocked_function",f(detail,"blocked_function")},{"sleep_segment_count",I(rows(f(*blocker,"segment_contributions")).size())},
                            {"contribution_ns",f(*blocker,"contribution_ns")},{"baseline_contribution_ns",blocker_base},
                            {"blocker_state_observation",f(f(*blocker,"result"),"blocker_state_observation")}};
                    }
                }else if(number(detail,"contribution_ns")>b&&!excluded(target,"sleep_dependency")&&
                    !name.empty()&&f(f(detail,"root_cause"),"status").text()=="supported"){
                    selected=cause(raw,state,"sleep_dependency",number(detail,"contribution_ns"),b,delta);
                    selected["sleep_detail"]=detail;
                    selected["sleep_detail"]["baseline_contribution_ns"]=b;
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
    result["causes"]=Array{};result["state_order"]=Array{};
    for(const auto index:order){const auto state=states[std::size_t(index)];
        if(number(result.at("state_deltas_ns"),state)<=0)continue;
        result["state_order"].push(state);
        const auto found=selected.find(state);if(found==selected.end())continue;
        found->second["rank"]=I(result["causes"].items().size()+1);result["causes"].push(std::move(found->second));
    }
    result["status"]=result["causes"].items().empty()?"unexplained":"explained";
    return result;
}
}
