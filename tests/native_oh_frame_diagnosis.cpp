#include "unit_oh_frame_diagnosis.h"
#include <cassert>
#include <iostream>
using namespace perfsage::unit;
using perfsage::facts::Array;using perfsage::facts::Object;
constexpr I us=1000; // Test intervals use microseconds, facts are encoded in ns.
Value call(I id,I parent,const char* name,I a,I b) {
    return Object{{"id",id},{"parent_id",parent},{"name",name},{"thread_id",I(300)},
        {"start_ns",a},{"end_ns",b},{"marker_complete",true},{"is_async",false},
        {"states_ns",Object{{"running",b-a},{"runnable",I(0)},{"sleep",I(0)},{"d",I(0)},{"io",I(0)}}},
        {"unknown_ns",I(0)},
        {"source_lines",Array{id+1,id+2}}};
}
void sync_states(Value& f) {
    const char* const names[]={"running","runnable","sleep","d","io"};
    const auto& schedule=f.at("native_frame_work_facts").at("target_state_intervals_ns").items();
    for(auto& c:f["native_frame_work_facts"]["functions"].items()) {
        for(auto name:names)c["states_ns"][name]=I(0);
        I known=0;
        for(std::size_t i=0;i<schedule.size();i+=3) {
            const I a=std::max(c.at("start_ns").integer(),schedule[i].integer());
            const I b=std::min(c.at("end_ns").integer(),schedule[i+1].integer());
            if(b<=a)continue;const auto* name=names[std::size_t(schedule[i+2].integer())];
            c["states_ns"][name]=c.at("states_ns").at(name).integer()+b-a;known+=b-a;
        }
        c["unknown_ns"]=c.at("end_ns").integer()-c.at("start_ns").integer()-known;
    }
}
Value finding(bool rs,Array calls) {
    Value scope=Object{{"platform","openharmony"}};
    if(rs) {
        scope["frame_domain"]="rs";
        scope["application_association"]=Object{{"applications",Array{
            Object{{"process_id",I(100)},{"application_name","first"}},
            Object{{"process_id",I(200)},{"application_name","second"}}}}};
    }
    return Object{{"scope",scope},{"thread_id",I(300)},{"start_ns",I(0)},{"end_ns",I(100*us)},
        {"source_id","test"},{"observation_id","frame"},
        {"query_coverage",Object{{"complete",true}}},
        {"primary_conclusion",Object{{"id","frozen"},{"cause","frozen title"},{"impact_duration_ns",I(70*us)}}},
        {"native_frame_work_facts",Object{{"functions",calls},
            {"target_state_intervals_ns",Array{I(0),I(100*us),I(0)}}}}};
}
int main() {
    auto f=finding(false,Array{call(0,-1,"H:FlushDirtyNodeUpdate",10*us,90*us),
        call(1,0,"BusinessChild",11*us,81*us)});
    const auto before=f.json();auto roots=oh_frame_execution_explanations(f,{});
    assert(f.json()==before&&roots.items().size()==1);
    const auto& root=roots.items()[0];assert(root.at("impact_duration_ns").integer()==10*us);
    assert(root.at("measurement_basis").text()=="exclusive_running");
    assert(root.at("root_cause").text()=="UI状态更新高负载");
    assert(root.at("measurement_context").null());
    auto scaled=finding(false,Array{call(0,-1,"H:FlushAnimation",0,10000000)});
    scaled["end_ns"]=I(10000000);
    auto& facts=scaled["native_frame_work_facts"];
    facts["target_state_intervals_ns"]=Array{0,10000000,0};
    facts["resource_context"]=Object{{"frequency_supply",Object{{"intervals",Array{
        Object{{"start_ns",0},{"end_ns",10000000},{"cpu",0},{"compute_ratio",0.5}}}}}}};
    auto scaled_roots=oh_frame_execution_explanations(scaled,{});
    assert(scaled_roots.items().size()==1);
    const auto& animation=scaled_roots.items()[0];
    assert(animation.at("impact_duration_ns").integer()==10000000);
    assert(animation.at("evidence").text()=="排他 Running 10.00 ms，等效大核 5.00 ms，调用 1 次，影响时长 10.00 ms");
    f["native_frame_work_facts"]["functions"].items()[1]["start_ns"]=I(12*us);
    f["native_frame_work_facts"]["functions"].items()[1]["end_ns"]=I(88*us);sync_states(f);
    assert(oh_frame_execution_explanations(f,{}).items().empty());
    f=finding(true,Array{call(0,-1,"RenderFrame",0,100*us),call(1,0,"Sync",0,60*us),
        call(2,0,"Render vsyncId: 7",60*us,100*us)});
    f["native_frame_work_facts"]["target_state_intervals_ns"]=Array{0,20*us,0,20*us,50*us,2,50*us,100*us,0};sync_states(f);
    roots=oh_frame_execution_explanations(f,{});bool wait=false;
    for(const auto& cause:roots.items())if(cause.at("scheduler_state").text()=="running") {
        assert(cause.at("root_cause").text().find("高负载")!=std::string::npos);
        assert(cause.at("evidence").text().find("影响时长")!=std::string::npos);
    }
    for(const auto& cause:roots.items())if(cause.at("root_cause_id").text()=="oh_rs_sync_execution_wait") {
        wait=true;assert(cause.at("impact_duration_ns").integer()==30*us);
        assert(cause.at("root_cause").text()=="RS参数同步阻塞等待");
        assert(cause.at("evidence").text().find("影响时长")!=std::string::npos);
    }
    assert(wait);
    f["constraints"]=Object{{"allowed_thread_ids",Array{I(999)}}};
    assert(oh_frame_execution_explanations(f,{}).items().empty());
    f["constraints"]=Object{};f["query_coverage"]["complete"]=false;
    assert(oh_frame_execution_explanations(f,{}).items().empty());
    std::uint32_t stop=1;ControlView c;c.cancelled=&stop;
    try{oh_frame_execution_explanations(f,c);assert(false);}catch(const std::runtime_error&){}
    std::cout<<"OH self-Running, wait ownership, constraints and cancellation passed; no context product\n";
}
