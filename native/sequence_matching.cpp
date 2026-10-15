#include "kernel_api.h"
#include <algorithm>
#include <vector>
#include <utility>
#include <new>
#include <cmath>
#include <limits>

PERFSAGE_KERNEL int perfsage_operation_marker_weights(const double* weights,
    const int64_t* frame_entries,std::size_t count,double* output) {
    if(count&&(!weights||!frame_entries||!output)) return 2;
    for(std::size_t i=0;i<count;++i)
        if(!std::isfinite(weights[i])||weights[i]<0||frame_entries[i]<0||frame_entries[i]>1) return 2;
    // A frame boundary is a locator, never a distinctive business point.
    for(std::size_t i=0;i<count;++i) output[i]=frame_entries[i]?0.:weights[i];
    return 0;
}

// One row: prior score, identity, prior admission, semantic compatibility,
// target/baseline duration ms, baseline jank, before distances us (2),
// after distances us (2), sigma us. NaN denotes an unavailable anchor only.
// Output: score, admission, duration similarity, anchor similarity, risk prior.
PERFSAGE_KERNEL int perfsage_operation_candidates(const double* rows,std::size_t count,double* output) {
    try {
        if ((count&&(!rows||!output)) || count>SIZE_MAX/12 || count>SIZE_MAX/5) return 2;
        std::vector<double> result(count*5,0.);
        for (std::size_t i=0;i<count;++i) {
            const double* r=rows+i*12;double* out=result.data()+i*5;
            for (std::size_t j=0;j<12;++j)
                if (!std::isfinite(r[j]) && !(j>=7&&j<=10&&std::isnan(r[j]))) return 2;
            if(r[4]<0||r[5]<0||r[11]<=0) return 2;
            const double duration=std::min(r[4],r[5])/std::max({r[4],r[5],.001});
            double anchors=0.;int available=0;bool same_interval=true;
            for(std::size_t j: {std::size_t(7),std::size_t(9)}) {
                if(std::isnan(r[j])||std::isnan(r[j+1])) continue;
                // A candidate across this observed event is incompatible.
                const double delta=(r[j]-r[j+1])/r[11];
                if(r[j]<0||r[j+1]<0) same_interval=false;
                anchors+=r[j]>=0&&r[j+1]>=0?std::exp(-.5*delta*delta):0.;
                ++available;
            }
            if(available) anchors/=available;
            const double risk=r[6]>0?1.:std::min(1.,r[5]/std::max(16.667,r[4]*.65));
            const bool admitted=r[3]>0&&same_interval&&
                ((r[2]>0&&(!available||anchors>=.3))||(available&&anchors>=.7));
            // Slow/jank frames are a bounded supporting prior, never admission.
            const double score=available?.38*r[0]+.50*anchors+.08*duration+.04*risk:
                                               .88*r[0]+.08*duration+.04*risk;
            out[0]=score;out[1]=admitted?1.:0.;out[2]=duration;out[3]=anchors;out[4]=risk;
        }
        std::copy(result.begin(),result.end(),output);return 0;
    } catch (const std::bad_alloc&) {return 4;}
}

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
