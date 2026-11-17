#include "unit_frame_matching.h"
#include <cassert>
#include <iostream>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;

static Value frame(const char* source,bool render) {
    Value result=Object{{"trace_path_id",source},{"function_name","frame"},
        {"kernel_time",1000000.},{"_operation_offset_us",1000000.},
        {"thread_id",100},{"function_cost",10.},
        {"_behavior_profile",Object{{"PaintWork",Object{}}}}};
    if(render)result["_render_behavior_profile"]=Object{{"RenderWork",Object{}}};
    return result;
}

static Value context_frame(const char* source,const char* label,double stamp) {
    auto result=frame(source,false);
    result["function_name"]=label;result["kernel_time"]=stamp;
    result["_operation_offset_us"]=stamp;
    result["_behavior_profile"]=Object{{label,Object{}}};
    result["_behavior_anchors"]=Array{Array{Value(label),Value(0.)}};
    return result;
}

int main() {
    using perfsage::unit::operation_analysis::match_frame_population;
    const Value target=Array{frame("target",true)};
    const Value baseline=Array{frame("sparse",false),frame("complete",true)};
    const auto result=match_frame_population(target,baseline,Array{"target::frame"},Object{},{});
    const auto& selected=result.at("matches").items().at(0);
    assert(selected.at("baseline_frame_key").text()=="complete::frame");
    const auto& evidence=selected.at("similarity_components");
    const auto observed=std::get<double>(evidence.at("observed_similarity").data);
    const auto coverage=std::get<double>(evidence.at("feature_coverage").data);
    assert(observed>.99 && coverage>.99 && coverage<=1);
    const auto& candidates=result.at("candidates").items().at(0).at("candidates").items();
    double sparse=0,complete=0;
    for(const auto& candidate:candidates) {
        const auto score=std::get<double>(candidate.at("components").at("identity_score").data);
        if(candidate.at("baseline_frame_key").text()=="sparse::frame")sparse=score;
        else complete=score;
    }
    assert(complete>sparse && sparse>0);
    // Missing channels stay absent; they are not recorded as measured zeros.
    for(const auto& candidate:candidates)
        if(candidate.at("baseline_frame_key").text()=="sparse::frame")
            assert(!std::get<Object>(candidate.at("components").data).count("render"));
    // Position proposals compare behavior channels, not uncomputed sequence
    // or event features. Keep their declared comparison space independent.
    const auto bracketed=match_frame_population(
        Array{context_frame("target","BeforeWork",1000000.),
              context_frame("target","TargetWork",1050000.),
              context_frame("target","AfterWork",1100000.)},
        Array{context_frame("baseline","BeforeWork",1000000.),
              context_frame("baseline","BaselineWork",1050000.),
              context_frame("baseline","AfterWork",1100000.)},
        Array{"target::TargetWork"},Object{},{});
    const auto& located=bracketed.at("matches").items().at(0);
    assert(located.at("baseline_frame_key").text()=="baseline::BaselineWork");
    assert(located.at("match_basis").text()=="position");
    std::cout<<"frame score: sparse evidence cannot inflate similarity; coverage remains explicit\n";
}
