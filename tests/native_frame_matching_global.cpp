#include "unit_frame_matching.h"
#include "ordered_pairs.h"
#include <cassert>
#include <functional>
#include <iostream>
#include <random>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;

static Value frame(const char* source,const char* label,double stamp,
                   std::initializer_list<const char*> markers) {
    Object profile;for(const auto* marker:markers)profile[marker]=Object{};
    return Object{{"trace_path_id",source},{"function_name",label},
        {"kernel_time",stamp},{"_operation_offset_us",stamp},
        {"thread_id",100},{"function_cost",10.},{"_behavior_profile",std::move(profile)}};
}

int main() {
    // Exhaustive small-population oracle: count dominates total score even
    // for negative gains, missing edges and crossed high-scoring candidates.
    std::mt19937 random(117);
    for(int trial=0;trial<400;++trial) {
        const std::size_t n=1+random()%5,m=1+random()%5;
        using Score=std::array<double,2>;
        std::vector<std::optional<Score>> edges(n*m);
        for(auto& edge:edges)if(random()%4)edge=Score{1.,double(int(random()%13)-6)};
        std::function<Score(std::size_t,std::size_t)> exhaustive=[&](auto i,auto j)->Score {
            if(i==n||j==m)return {};
            auto best=std::max(exhaustive(i+1,j),exhaustive(i,j+1));
            if(edges[i*m+j]) {
                auto next=exhaustive(i+1,j+1);
                for(std::size_t k=0;k<2;++k)next[k]+=(*edges[i*m+j])[k];
                best=std::max(best,next);
            }
            return best;
        };
        const auto actual=perfsage::ordered_pairs<2>(n,m,[&](auto i,auto j){return edges[i*m+j];},[]{});
        Score total{};
        for(std::size_t p=0;p<actual.size();++p) {
            const auto [i,j]=actual[p];assert(edges[i*m+j]);
            if(p){assert(actual[p-1].first<i);assert(actual[p-1].second<j);}
            for(std::size_t k=0;k<2;++k)total[k]+=(*edges[i*m+j])[k];
        }
        assert(total==exhaustive(0,0));
    }
    using perfsage::unit::operation_analysis::match_frame_population;
    const auto target=Array{
        frame("target","first",1000000.,{"AlphaWork","BetaWork"}),
        frame("target","second",1050000.,{"BetaWork","GammaWork"})};
    const auto baseline=Array{
        frame("baseline","left",1000000.,{"AlphaWork","OtherWork"}),
        frame("baseline","middle",1050000.,{"AlphaWork","BetaWork","GammaWork"}),
        frame("baseline","right",1100000.,{"UnrelatedWork"})};
    const auto result=match_frame_population(target,baseline,
        Array{"target::first","target::second"},Object{},{});
    const auto& pairs=result.at("matches").items();
    assert(pairs.size()==2);
    assert(pairs[0].at("baseline_frame_key").text()=="baseline::left");
    assert(pairs[1].at("baseline_frame_key").text()=="baseline::middle");
    const auto& x=pairs[0].at("similarity_components").at("identity_score");
    const auto& y=pairs[1].at("similarity_components").at("identity_score");
    assert(std::get<double>(x.data)+std::get<double>(y.data)>1.);
    // Two weak ordered pairs outrank one perfect crossed pair.
    const auto crossed=match_frame_population(
        Array{frame("t","first",1000000.,{"AlphaWork"}),frame("t","second",1050000.,{"BetaWork"})},
        Array{frame("b","left",1000000.,{"BetaWork"}),frame("b","right",1050000.,{"AlphaWork"})},
        Array{"t::first","t::second"},Object{},{});
    assert(crossed.at("matches").items().size()==2);
    std::cout<<"global frame assignment: maximum ordered count, then total priority quality\n";
}
