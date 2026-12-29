#include "unit_frame_difference.h"
#include <cassert>
#include <iostream>
using namespace perfsage::unit;
using perfsage::facts::Value;using perfsage::facts::Array;using perfsage::facts::Object;
namespace {
Value facts(I running=0,I runnable=0,I sleep=0,I d=0,I io=0){
    return Object{{"states_ns",Object{{"running",running},{"runnable",runnable},{"sleep",sleep},{"d",d},{"io",io}}},
        {"functions",Array{}},{"evidence",Object{}},{"guarded",false},{"analysis_policy",Object{}},
        {"native_scheduler_selection",Object{{"branches",Array{}}}},{"hypotheses",Array{}}};
}
Value function(const char* name,I amount){return Object{{"name",name},{"exclusive_running_ns",amount},
    {"equivalent_exclusive_running_ns",amount},{"uncovered_exclusive_running_ns",amount},
    {"measurement_complete",true},{"eligible_calls",1},{"calls",1}};}
const Value& first(const Value& v){
    // Local-only measurements must remain visible, without claiming a main cause.
    assert(v.at("causes").items().empty());
    const auto& observations=v.at("local_observations").items();
    assert(observations.size()==1&&observations.front().at("status").text()=="observation");
    assert(observations.front().at("impact_admission").text()=="not_admitted");
    return observations.front();
}
}
int main(){
    ControlView control{};
    // Positive control: both phases contain the same measured function.
    auto measured=[](I duration,I running){
        auto side=facts(duration);
        side["difference_window"]=Object{{"phases",Array{Object{{"start_ns",0},{"end_ns",duration},
            {"states_ns",side.at("states_ns")},{"unknown_ns",0},{"unmarked_running_ns",0}}}}};
        auto fn=function("child",running);
        fn["start_ns"]=0;fn["end_ns"]=running;
        side["functions"]=Array{fn};
        return side;
    };
    auto below=frame_difference(measured(20,15),measured(15,10),control);
    assert(below.at("minimum_difference_ns").integer()==1000&&below.at("causes").items().empty());
    auto paired=frame_difference(measured(20000,15000),measured(15000,10000),control);
    assert(paired.at("causes").items().size()==1);
    const auto& cause=paired.at("causes").items().front();
    assert(cause.at("function").text()=="child"&&cause.at("impact_duration_ns").integer()==5000);
    assert(cause.at("baseline_contribution_ns").integer()==10000);
    auto absent=measured(15000,10000);absent["functions"]=Array{};
    assert(frame_difference(measured(20000,15000),absent,control).at("causes").items().empty());
    auto target=facts(1000),base=facts(995);
    target["functions"]=Array{function("Choreographer#doFrame 41",1000),function("large_common",900),function("added",5)};
    base["functions"]=Array{function("large_common",900)};
    auto result=frame_difference(target,base,control);
    assert(first(result).at("function").text()=="added");
    assert(first(result).at("baseline_contribution_ns").integer()==0);
    assert(first(result).at("impact_duration_ns").integer()==5); // below 10%, and below 1 ms
    target["functions"]=Array{function("parent",100),function("child",20)};
    base["functions"]=Array{function("parent",100),function("child",10)};
    result=frame_difference(target,base,control);assert(first(result).at("function").text()=="child");
    target["supply_counterfactual"]=Object{{"branch",1},{"impact_duration_ns",100}};
    result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="cpu_supply");
    target=facts(0,10);base=facts(0,9);
    target["native_scheduler_selection"]["branches"]=Array{Object{{"state","runnable"},{"priority_detail",Object{
        {"selected_priority",130},{"semantics","linux_sched_lower_number_is_higher"}}}}};
    base["native_scheduler_selection"]["branches"]=Array{Object{{"state","runnable"},{"priority_detail",Object{
        {"selected_priority",120},{"semantics","linux_sched_lower_number_is_higher"}}}}};
    target["resource_context"]=Object{{"runnable_running_threads",Array{Object{{"thread_name","worker"},{"running_ns",10}}}}};
    result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="priority_insufficiency");
    // Harmony host 20 corresponds to Linux 120. Matching or higher target
    // priority cannot explain an increase in Runnable time.
    base["native_scheduler_selection"]["branches"]=Array{Object{{"state","runnable"},{"priority_detail",Object{
        {"selected_priority",20},{"semantics","higher_number_is_higher"}}}}};
    result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="priority_insufficiency");
    assert(first(result).at("priority_detail").at("baseline_priority_rank").integer()==120);
    for(const I priority:{120,110}){
        target["native_scheduler_selection"]["branches"]=Array{Object{{"state","runnable"},{"priority_detail",Object{
            {"selected_priority",priority},{"semantics","linux_sched_lower_number_is_higher"}}}}};
        result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="cpu_scheduling_delay");
    }
    base["native_scheduler_selection"]=target.at("native_scheduler_selection");
    result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="cpu_scheduling_delay");
    assert(first(result).at("priority_detail").at("competitors").items().front().at("thread_name").text()=="worker");
    target=facts(0,0,0,0,10);base=facts(0,0,0,0,9);
    target["evidence"]=Object{{"io_files",Array{Object{{"file","common"},{"impact_ns",9}},Object{{"file","added"},{"impact_ns",1}}}}};
    base["evidence"]=Object{{"io_files",Array{Object{{"file","common"},{"impact_ns",9}}}}};
    result=frame_difference(target,base,control);assert(first(result).at("io_detail").at("file").text()=="added");
    target=facts(0,0,0,10);base=facts(0,0,0,9);
    target["evidence"]=Object{{"d_waits",Array{Object{{"caller","mutex_lock"},{"impact_ns",10}}}}};
    result=frame_difference(target,base,control);assert(first(result).at("wait_detail").at("caller").text()=="mutex_lock");
    target=facts(0,0,10);base=facts(0,0,9);
    target["evidence"]=Object{{"java_lock",Object{{"caller","monitor"},{"impact_ns",2}}}};
    result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="lock_contention");
    target["evidence"]=Object{};
    target["hypotheses"]=Array{Object{{"sleep_detail",Object{{"blocker_thread_name","render"},{"contribution_ns",2},
        {"root_cause",Object{{"status","supported"},{"mechanism","function_load"},{"function","draw"}}}}}}};
    result=frame_difference(target,base,control);assert(first(result).at("mechanism").text()=="sleep_dependency");
    assert(first(result).at("baseline_contribution_ns").integer()==0);
    assert(frame_difference(base,target,control).at("causes").items().empty());
    target["guarded"]=true;assert(frame_difference(target,base,control).at("causes").items().empty());
    std::cout<<"native frame difference smoke passed\n";
}
