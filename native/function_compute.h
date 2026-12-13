#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace perfsage {
// One thread's disjoint Running slices, already split at frequency changes.
// Accumulate lost compute so that uncovered Running keeps its original duration.
struct FunctionCompute {
    using I=std::int64_t;
    struct Work {
        I covered=0;
        double saved=0;
        I equivalent(I raw) const {return raw-std::clamp<I>(I(std::nearbyint(saved)),0,raw);}
    };
    struct Slice {I start,end;double ratio;Work prefix;};
    std::vector<Slice> slices;
    std::vector<Work> groups;
    Work total;
    explicit FunctionCompute(std::size_t names):groups(names) {}
    void append(I a,I b,double ratio) {
        slices.push_back({a,b,ratio,total});
        total.covered+=b-a;total.saved+=(b-a)*(1.-ratio);
    }
    Work before(I stamp) const {
        auto it=std::upper_bound(slices.begin(),slices.end(),stamp,
            [](I t,const Slice& span){return t<span.start;});
        if(it==slices.begin())return {};
        --it;
        const I n=std::min(stamp,it->end)-it->start;
        return {it->prefix.covered+n,it->prefix.saved+n*(1.-it->ratio)};
    }
    void add(std::size_t name,I a,I b) {
        if(a>=b||slices.empty())return;
        const auto left=before(a),right=before(b);
        groups[name].covered+=right.covered-left.covered;
        groups[name].saved+=right.saved-left.saved;
    }
};
int exclusive_load(const std::int64_t*,const std::int64_t*,std::size_t,const std::int64_t*,
    const std::int64_t*,const std::int64_t*,const std::int64_t*,std::size_t,std::int64_t*,
    const std::int64_t*,FunctionCompute*);
}
