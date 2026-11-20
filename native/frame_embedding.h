#pragma once

#include "jacobi_pd.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <numeric>
#include <random>
#include <vector>

namespace perfsage::unit::operation_analysis {

using FrameDocument = std::vector<std::size_t>;
using FrameEmbedding = std::array<double,32>;

// Fit TF-IDF and a bounded approximation of the leading right singular
// vectors to baseline windows only. Project both sides with the same basis.
class FrameEmbeddingModel {
    static constexpr std::size_t sketch_size=40;
    using Sketch=std::array<double,sketch_size>;
    std::vector<double> idf_;
    std::vector<FrameEmbedding> basis_;

public:
    FrameEmbeddingModel(const std::vector<FrameDocument>& baseline,std::size_t dimensions) {
        if(baseline.size()<8||dimensions<2)return;
        std::vector<double> idf(dimensions);
        std::size_t observed=0;
        for(const auto& document:baseline)if(!document.empty()) {
            ++observed;
            for(const auto token:document)++idf[token];
        }
        if(observed<8)return;
        for(auto& weight:idf)weight=1.+std::log((1.+observed)/(1.+weight));

        // Randomized range finder on X^T. The small Gram matrix below is
        // formed from XQ, rather than forming the full vocabulary covariance.
        const auto width=std::min({sketch_size,dimensions,observed});
        std::vector<Sketch> q(dimensions);
        std::mt19937 random(6301);
        for(const auto& document:baseline)if(!document.empty()) {
            Sketch sample{};
            for(std::size_t i=0;i<width;++i)sample[i]=(random()&1u)?1.:-1.;
            for(const auto token:document)
                for(std::size_t i=0;i<width;++i)q[token][i]+=idf[token]*sample[i];
        }
        std::size_t rank=0;
        for(std::size_t column=0;column<width;++column) {
            for(int pass=0;pass<2;++pass)for(std::size_t previous=0;previous<rank;++previous) {
                double dot=0.;
                for(const auto& row:q)dot+=row[column]*row[previous];
                for(auto& row:q)row[column]-=dot*row[previous];
            }
            double squared=0.;
            for(const auto& row:q)squared+=row[column]*row[column];
            const auto norm=std::sqrt(squared);
            if(norm<=1e-8)continue;
            for(auto& row:q)row[rank]=row[column]/norm;
            ++rank;
        }
        if(rank<2)return;
        std::array<Sketch,sketch_size> gram{},vectors{};
        for(const auto& document:baseline)if(!document.empty()) {
            Sketch projected{};
            for(const auto token:document)
                for(std::size_t i=0;i<rank;++i)projected[i]+=idf[token]*q[token][i];
            for(std::size_t i=0;i<rank;++i)for(std::size_t j=i;j<rank;++j)
                gram[i][j]+=projected[i]*projected[j];
        }
        Sketch eigenvalues{};
        jacobi_pd::Jacobi<double, double*, Sketch*, const Sketch*> solver(static_cast<int>(rank));
        if(solver.Diagonalize(gram.data(),eigenvalues.data(),vectors.data())<=0)return;
        basis_.resize(dimensions);
        for(std::size_t token=0;token<dimensions;++token)
            for(std::size_t i=0;i<std::min(FrameEmbedding{}.size(),rank);++i)
                if(eigenvalues[i]>1e-10*eigenvalues[0])
                    for(std::size_t j=0;j<rank;++j)basis_[token][i]+=q[token][j]*vectors[i][j];
        idf_=std::move(idf);
    }

    FrameEmbedding project(const FrameDocument& document) const {
        FrameEmbedding result{};
        if(basis_.empty())return result;
        for(const auto token:document)
            for(std::size_t i=0;i<result.size();++i)result[i]+=idf_[token]*basis_[token][i];
        const auto norm=std::sqrt(std::inner_product(result.begin(),result.end(),result.begin(),0.));
        if(norm>1e-9)for(auto& value:result)value/=norm;
        else result.fill(0.);
        return result;
    }
};

}
