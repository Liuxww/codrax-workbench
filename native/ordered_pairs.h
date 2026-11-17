#pragma once
#include <algorithm>
#include <cstdint>
#include <array>
#include <limits>
#include <optional>
#include <stdexcept>
#include <utility>
#include <vector>

namespace perfsage {
// Shared weighted-LCS recurrence. Callers define the lexicographic objective;
// only rolling score rows and one backtracking byte per cell are retained.
template<std::size_t N,class Gain,class Check>
std::vector<std::pair<std::size_t,std::size_t>> ordered_pairs(
        std::size_t n,std::size_t m,Gain gain,Check check) {
    using Score=std::array<double,N>;
    if(m==SIZE_MAX||n>SIZE_MAX/(m+1))throw std::length_error("ordered matching population too large");
    std::vector<Score> previous(m+1),current(m+1);
    std::vector<unsigned char> steps(n*(m+1));
    for(std::size_t i=0;i<n;++i) {
        check();current[0]={};
        for(std::size_t j=1;j<=m;++j) {
            // Preserve the existing equal-option order: left, up, diagonal.
            auto best=current[j-1];unsigned char move=1;
            if(previous[j]>best){best=previous[j];move=0;}
            if(const auto value=gain(i,j-1)) {
                auto candidate=previous[j-1];
                for(std::size_t k=0;k<N;++k)candidate[k]+=(*value)[k];
                if(candidate>best){best=candidate;move=2;}
            }
            current[j]=best;steps[i*(m+1)+j]=move;
        }
        previous.swap(current);
    }
    std::vector<std::pair<std::size_t,std::size_t>> pairs;
    auto i=n,j=m;
    while(i&&j) {
        check();const auto step=steps[(i-1)*(m+1)+j];
        if(step==2){pairs.emplace_back(--i,--j);}
        else if(step==1)--j;
        else --i;
    }
    std::reverse(pairs.begin(),pairs.end());return pairs;
}
}
