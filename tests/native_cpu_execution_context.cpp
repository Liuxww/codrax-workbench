#include "unit_business.h"
#include "unit_supplementary_explanations.h"
#include <cassert>
#include <iostream>
using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;

int main() {
    const Value context=Object{{"root_cause_id","presentation_render"},{"root_cause","阶段上下文"},
        {"context_only",true},{"stage_elapsed_ns",I(80000000)}};
    const Value root=Object{{"root_cause_id","presentation_render"},{"root_cause","函数CPU执行"},
        {"impact_duration_ms",10.0},{"impact_duration_ns",I(10000000)}};
    auto merged=merge_frame_explanations(Array{context},Array{root},Object{},{});
    assert(merged.items().size()==2);
    assert(merged.items()[0].at("impact_duration_ns").integer()==10000000);
    assert(merged.items()[1].at("context_only").json()=="true");
    Value finding=Object{{"observation_id","stage-context"},{"side","target"},
        {"metric_kind","jank"},{"thread_id",I(10)},{"start_ns",I(0)},{"end_ns",I(100000000)},
        {"scope",Object{{"frame_id",I(42)}}},
        {"native_frame_work_facts",Object{{"functions",Array{}},
            {"scenario_evidence",Object{{"records",Array{Object{
                {"family","presentation"},{"id",I(7)},{"frame_id",I(42)},{"fence_id",I(11)},
                {"association","submission_fence_identity"},{"evidence_refs",Array{I(1)}},
                {"relationship",Object{{"kind","frame_submission"},{"waiting_thread_id",I(10)},
                    {"identity",I(7)},{"intervals",Array{Object{{"start_ns",I(10000000)},{"end_ns",I(90000000)}}}}}},
                {"stages",Array{Object{{"kind","render"},{"start_ns",I(10000000)},{"end_ns",I(90000000)}}}}
            }}}}}}}};
    Value analysis=Object{{"findings",Array{finding}}};
    project_native_frame_explanations(analysis,Object{},ControlView{}, {},false);
    const auto& saved=analysis.at("findings").items()[0];
    for(const auto& cause:saved.at("native_frame_explanations").items())
        assert(cause.at("root_cause_id").text()!="presentation_render");
    bool retained=false;
    for(const auto& row:saved.at("native_frame_explanation_evidence").items())
        if(row.at("root_cause_id").text()=="presentation_render") {
            retained=true;
            assert(row.at("impact_admission").text()=="context_only");
            assert(row.at("stage_elapsed_ns").integer()==80000000);
            assert(row.at("impact_duration_ns").null());
        }
    if(!retained) {
        std::cerr<<"input="<<finding.json()<<"\nproduced="
            <<supplementary_frame_explanations(Array{finding},Object{},{}).json()
            <<"\nfinal="<<analysis.json()<<std::endl;
    }
    assert(retained);
    auto parent=finding;
    auto worker=finding.at("native_frame_work_facts");
    worker["scenario_evidence"]["records"].items()[0]["relationship"]["waiting_thread_id"]=I(20);
    parent["native_frame_work_facts"]["scenario_evidence"]=Object{};
    parent["native_frame_work_facts"]["sleep_investigation"]=Object{{"blocker_ranking",Array{
        Object{{"thread_id",I(20)},{"contribution_ns",I(60000000)},{"result",worker}}}}};
    Value dependencies=Object{{"findings",Array{parent}}};
    project_native_frame_explanations(dependencies,Object{},ControlView{}, {},false);
    const auto& worker_context=dependencies.at("findings").items()[0].at("native_frame_explanation_evidence").items();
    assert(worker_context.size()==1);
    assert(worker_context[0].at("stage_elapsed_ns").integer()==80000000);
    assert(worker_context[0].at("impact_duration_ms").null());
    assert(worker_context[0].at("investigation_parent").at("worker_tid").integer()==20);
    std::cout<<"CPU stage context excluded from merge and final admission; retained for inspection\n";
}
