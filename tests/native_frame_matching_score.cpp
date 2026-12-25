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
    // Duplicate anchors use their last distance. Exact ties retain input
    // order even if their source IDs would sort in the opposite order.
    auto repeated=context_frame("t","Alpha",1000000.);
    repeated["_behavior_anchors"]=Array{Value(Array{"Alpha",42000.}),Value(Array{"Alpha",0.})};
    auto collision=context_frame("collision","Zulu",1000000.);
    // Sorted IDs Alpha=0, Zulu=64 collide in the disjointness mask.
    // Zulu2=65 has no bit in common. Both sequence scores must be present.
    for(int i=0;i<63;++i)collision["_behavior_profile"]["Middle"+std::to_string(i)]=Object{};
    const auto tied=match_frame_population(Array{repeated},Array{
        context_frame("second","Alpha",1000000.),collision,
        context_frame("first","Alpha",1000000.),context_frame("other","Zulu2",1000000.)},
        Array{"t::Alpha"},Object{},{});
    const auto& ranked=tied.at("candidates").items().at(0).at("candidates").items();
    assert(ranked.size()==4);
    assert(ranked[0].at("baseline_frame_key").text()=="second::Alpha");
    assert(ranked[1].at("baseline_frame_key").text()=="first::Alpha");
    for(std::size_t i=0;i<ranked.size();++i) {
        const auto& parts=ranked[i].at("components");
        assert(std::get<double>(parts.at("sequence").data)==(i<2?1.:0.));
        if(i<2)assert(std::get<double>(parts.at("position").data)==1.);
        else assert(!std::get<Object>(parts.data).count("position"));
    }
    // The ordered sequence and occurrence signature have different duplicate
    // rules. Compare repeated main/render anchors against their last-distance
    // form, including equal-weight ties at the per-role 48-token boundary.
    const auto populated=[](const char* source,bool duplicate) {
        auto row=frame(source,true);
        for(const auto* prefix:{"","_render"}) {
            auto& profile=row[std::string(prefix)+"_behavior_profile"];
            Array anchors;
            for(int i=0;i<52;++i) {
                const auto name="Point"+std::to_string(i);
                profile[name]=Object{};
                if(duplicate)anchors.emplace_back(Array{name,80000.+i});
                anchors.emplace_back(Array{name,0.});
            }
            row[std::string(prefix)+"_behavior_anchors"]=std::move(anchors);
        }
        return row;
    };
    const auto score=[&](bool duplicate) {
        return match_frame_population(Array{populated("left",duplicate)},Array{populated("right",false)},
            Array{"left::frame"},Object{},{});
    };
    const auto reference=score(false);
    assert(reference.at("matches").items().size()==1);
    assert(score(true).json()==reference.json());
    const auto& channels=reference.at("matches").items().front().at("similarity_components");
    assert(std::get<double>(channels.at("position").data)==1.);
    const double sequence=std::get<double>(channels.at("sequence").data);
    assert(sequence>1.-1e-12&&sequence<1.+1e-12);
    std::cout<<"frame score: sparse evidence cannot inflate similarity; coverage remains explicit\n";
}
