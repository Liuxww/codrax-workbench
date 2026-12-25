#include "unit_render_ui_rt.h"
#include "public_mechanisms.h"
#include <cassert>
#include <iostream>
#include <chrono>
using namespace perfsage::unit;
using perfsage::facts::Array;using perfsage::facts::Object;
Value finding() {
    Array witnesses;
    for(const auto* id:{"aosp_render_sync_wait","aosp_render_state_sync","oh_ui_layout_execution","oh_ui_render_task_execution"})
        witnesses.emplace_back(Object{{"mechanism",id},{"impact_ns",I(20000)},
            {"evidence_kind","stage_measurement"},{"baseline_digest",perfsage_public_mechanisms_baseline()}});
    return Object{{"thread_id",I(100)},{"start_ns",I(0)},{"end_ns",I(100000)},
        {"scope_identity",Object{{"source_index",I(0)}}},{"observation_id","o"},
        {"query_coverage",Object{{"complete",true},{"unknown_ns",I(0)}}},
        {"evidence",Object{{"public_mechanisms",witnesses}}},
        {"native_frame_work_facts",Object{}},
        {"primary_conclusion",Object{{"title","unchanged"},{"rank",I(1)}}}};
}
Value project(const Value& f) {
    return project_render_ui_rt_evidence(Array{f},"unit",{},{}).evidence;
}
const Value& stage(const Value& result,std::size_t index) {
    return result.at("records").items().at(0).at("stages").items().at(index);
}
Value function(const char* name,I a,I b) {
    return Object{{"name",name},{"id",I(7)},{"thread_id",I(100)},
        {"start_ns",a},{"end_ns",b},{"states_ns",Object{{"running",b-a}}},
        {"scheduler_coverage_complete",true},{"unknown_ns",I(0)},{"marker_complete",true}};
}
int main() {
    auto f=finding();const auto before=f.json();auto r=project(f);
    assert(f.json()==before);assert(stage(r,0).at("impact_duration_ns").null());
    assert(stage(r,1).at("impact_duration_ns").integer()==20000);
    assert(stage(r,2).at("impact_duration_ns").integer()==20000);
    assert(stage(r,3).at("impact_duration_ns").integer()==20000);
    assert(!std::get<bool>(r.at("mechanisms_fully_checked").data));
    f["frame_responsibility"]=Object{{"status","linked"},{"accounting","responsibility_path"}};
    r=project(f);assert(stage(r,0).at("status").text()=="replaced_by_render_responsibility");
    assert(stage(r,0).at("impact_duration_ns").null());
    f["query_coverage"]["complete"]=false;r=project(f);
    assert(stage(r,2).at("impact_duration_ns").null());
    f=finding();f["thread_identity"]=Object{{"status","multiple_incarnations"}};
    assert(stage(project(f),2).at("impact_duration_ns").null());
    f=finding();f["evidence"]["public_mechanisms"]=Array{};r=project(f);
    assert(stage(r,1).at("status").text()=="not_observed");
    assert(stage(r,1).at("local_duration_ns").null());
    f=finding();f["evidence"]["public_mechanisms"].items()[2]["baseline_digest"]="wrong";
    assert(stage(project(f),2).at("impact_duration_ns").null());
    // The shared frame policy is ceil(5% of the scope): 5 us here.
    f=finding();f["evidence"]["public_mechanisms"].items()[2]["impact_ns"]=I(4000);
    assert(stage(project(f),2).at("impact_duration_ns").null());
    f["evidence"]["public_mechanisms"].items()[2]["impact_ns"]=I(5000);
    assert(stage(project(f),2).at("impact_duration_ns").integer()==5000);
    f=finding();auto duplicate=f.at("evidence").at("public_mechanisms").items()[2];
    f["evidence"]["public_mechanisms"].push(duplicate);
    assert(stage(project(f),2).at("status").text()=="conflicting_witnesses");
    f=finding();f["native_frame_work_facts"]["functions"]=Array{
        function("CustomNodeUpdate name:X,id:1",0,20000),function("SkipMeasure [X][self:1]",20000,30000),
        function("CreateTaskMeasure[X][self:1]",30000,40000),function("RenderTask",100000,110000),
        function("MeasureFake",40000,50000),function("FlushRenderTask 3",40000,50000)};
    auto local=project(f).at("records").items()[0].at("local_work");
    assert(local.at("rows").items().size()==4);
    assert(local.at("rows").items()[0].items()[7].integer()==1);
    for(const auto& row:local.at("rows").items()) {
        assert(row.items()[11].null()&&row.items()[12].null()&&row.items()[13].null());
    }
    f["native_frame_work_facts"]["functions"].items()[0]["scheduler_coverage_complete"]=false;
    local=project(f).at("records").items()[0].at("local_work");
    assert(!local.at("rows").items()[0].items()[5].null());
    f=finding();Array many(20,f);auto bounded=project_render_ui_rt_evidence(many,"unit",{},{});
    assert(bounded.evidence.at("eligible").integer()==20);
    assert(bounded.evidence.at("omitted").integer()>0);
    assert(bounded.reservation.derived_bytes<=512*1024);
    assert(bounded.reservation.string_bytes<=64*1024);
    auto exhausted=project_render_ui_rt_evidence(Array{f},"unit",{8*1024*1024,0},{});
    assert(std::get<Object>(exhausted.evidence.data).empty());
    assert(exhausted.reservation.derived_bytes==0);
    std::uint32_t cancelled=1;bool stopped=false;
    try {project_render_ui_rt_evidence(Array{f},"unit",{},ControlView{&cancelled,1});}
    catch(const std::runtime_error&) {stopped=true;}assert(stopped);
    f["end_ns"]=I(0);bool invalid=false;
    try {project(f);}catch(const std::invalid_argument&) {invalid=true;}assert(invalid);
    const Value measured_findings=Array{finding()};
    const auto clock_start=std::chrono::steady_clock::now();
    for(int repetition=0;repetition<1000;++repetition) {
        const auto sample=project_render_ui_rt_evidence(measured_findings,"unit",{},{});
        assert(sample.evidence.json().size()<=sample.reservation.derived_bytes);
    }
    const auto elapsed=std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now()-clock_start).count();
    std::cout<<"R12-UIRT typed projection checks passed; 1000 scope projections us="<<elapsed<<"\n";
}
