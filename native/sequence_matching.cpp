#include "kernel_api.h"
#include <algorithm>
#include <vector>
#include <utility>
#include <new>

PERFSAGE_KERNEL int perfsage_weighted_lcs(const std::int64_t* left,std::size_t n,
    const std::int64_t* right,std::size_t m,const double* weights,double* result) {
    try {
        std::vector<double> previous(m+1,0),current(m+1,0);
        for (std::size_t i=0;i<n;++i) {
            current[0]=0;
            for (std::size_t j=0;j<m;++j)
                current[j+1]=std::max({previous[j+1],current[j],
                    left[i]==right[j] ? previous[j]+weights[left[i]]:0.0});
            previous.swap(current);
        }
        *result=previous[m];return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

PERFSAGE_KERNEL int perfsage_ordered_pairs(const double* scores,const double* secondary,
    std::size_t n,std::size_t m,double minimum,std::int64_t* output,std::size_t* written) {
    try {
        using Score=std::pair<double,double>;
        std::vector<Score> previous(m+1,{0,0}),current(m+1,{0,0});
        std::vector<unsigned char> steps(n*(m+1),0);
        for (std::size_t i=0;i<n;++i) {
            current[0]={0,0};
            for (std::size_t j=1;j<=m;++j) {
                // Python max retains first equal option: left, up, diagonal.
                auto best=current[j-1];unsigned char move=1;
                if (previous[j]>best) {best=previous[j];move=0;}
                const auto value=scores[i*m+j-1];
                if (value>=minimum) {
                    const Score gain={previous[j-1].first+value-minimum,
                        previous[j-1].second+(secondary ? secondary[i*m+j-1]:0)};
                    if (gain>best) {best=gain;move=2;}
                }
                current[j]=best;steps[i*(m+1)+j]=move;
            }
            previous.swap(current);
        }
        auto i=n,j=m;std::vector<std::pair<std::size_t,std::size_t>> pairs;
        while (i && j) {
            const auto step=steps[(i-1)*(m+1)+j];
            if (step==2) {pairs.emplace_back(i-1,j-1);--i;--j;}
            else if (step==1) --j;
            else --i;
        }
        *written=pairs.size();
        for (std::size_t k=0;k<pairs.size();++k) {
            const auto& pair=pairs[pairs.size()-1-k];
            output[k*2]=static_cast<std::int64_t>(pair.first);
            output[k*2+1]=static_cast<std::int64_t>(pair.second);
        }
        return 0;
    } catch (const std::bad_alloc&) {return 4;}
}
