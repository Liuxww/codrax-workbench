#include "supplementary_work.h"
#include "interval_sets.h"
#include <array>
#include <vector>
#include <memory>
#include <limits>
namespace {
using Spans=std::vector<perfsage::Span>;
struct Result {std::array<std::vector<int64_t>,4> columns;};
Spans intersect(int64_t a,int64_t b,const Spans& spans) {
    Spans output;
    for (auto [left,right]:spans) {
        left=std::max(a,left);right=std::min(b,right);
        if (right>left) output.emplace_back(left,right);
    }
    return perfsage::interval_union(std::move(output));
}
bool emit(Result& result,int64_t code,Spans spans,const std::vector<int64_t>& markers,int64_t minimum) {
    spans=perfsage::interval_union(std::move(spans));int64_t amount=0;
    for (auto [a,b]:spans) {
        if (b-a>9007199254740991LL-amount) return false;
        amount+=b-a;
    }
    if (amount<minimum) return true;
    result.columns[0].insert(result.columns[0].end(),{code,amount,static_cast<int64_t>(markers.size())});
    for (auto [a,b]:spans) result.columns[1].insert(result.columns[1].end(),{code,a,b});
    for (const auto marker:markers) result.columns[2].insert(result.columns[2].end(),{code,marker});
    return true;
}
}
PERFSAGE_KERNEL int perfsage_analyze_supplementary_work(const PerfsageSupplementaryScope* input,void** output) try {
    if (!output) return 2;*output=nullptr;
    if (!input || input->abi_version!=1 || input->end<=input->start || input->minimum<1 || input->rule_count>62) return 2;
    for (const auto value:{input->start,input->end,input->minimum})
        if (value<-9007199254740991LL || value>9007199254740991LL) return 2;
    const std::array<std::pair<const int64_t*,size_t>,4> columns{{{input->functions,input->function_count},
        {input->states,input->state_count},{input->rules,input->rule_count},{input->endpoints,input->endpoint_count}}};
    const std::array<size_t,4> widths{{6,4,1,2}};
    for (size_t i=0;i<columns.size();++i) {
        const auto [data,count]=columns[i];
        if ((count&&!data) || count>std::numeric_limits<size_t>::max()/widths[i]) return 2;
        for (size_t k=0;k<count*widths[i];++k)
            if (data[k]<-9007199254740991LL || data[k]>9007199254740991LL) return 2;
    }
    std::vector<std::array<Spans,5>> states(input->function_count);
    for (size_t i=0;i<input->state_count;++i) {
        const auto* row=input->states+i*4;
        if (row[0]<0 || static_cast<size_t>(row[0])>=input->function_count || row[1]<0 || row[1]>4) return 2;
        states[static_cast<size_t>(row[0])][static_cast<size_t>(row[1])].emplace_back(row[2],row[3]);
    }
    auto result=std::make_unique<Result>();
    for (size_t rule=0;rule<input->rule_count;++rule) {
        const auto flags=input->rules[rule];if (flags<0 || flags>31) return 2;
        Spans combined;std::vector<int64_t> markers;
        for (size_t i=0;i<input->function_count;++i) {
            const auto* row=input->functions+i*6;
            if (row[0]!=static_cast<int64_t>(i) || row[3]<0) return 2;
            if (!row[4] || !(row[3] & (int64_t(1)<<rule))) continue;
            const auto a=std::max(input->start,row[1]),b=std::min(input->end,row[2]);
            if (b<=a) continue;
            Spans selected;
            for (size_t k=0;k<5;++k) if (flags & (int64_t(1)<<k))
                selected.insert(selected.end(),states[i][k].begin(),states[i][k].end());
            auto exact=intersect(a,b,selected);
            if (exact.empty()) result->columns[3].insert(result->columns[3].end(),{static_cast<int64_t>(rule),static_cast<int64_t>(i)});
            else {
                markers.push_back(static_cast<int64_t>(i));combined.insert(combined.end(),exact.begin(),exact.end());
            }
        }
        if (!emit(*result,static_cast<int64_t>(rule),std::move(combined),markers,input->minimum)) return 2;
    }
    for (size_t pair=0;pair<input->endpoint_count;++pair) {
        const auto a=input->endpoints[pair*2],b=input->endpoints[pair*2+1];
        Spans waits;std::vector<int64_t> markers;
        for (size_t i=0;i<input->function_count;++i) {
            const auto* row=input->functions+i*6;
            if (!row[5] || !(row[1]<=a && a<row[2])) continue;
            markers.push_back(static_cast<int64_t>(i));
            for (size_t state=2;state<5;++state) waits.insert(waits.end(),states[i][state].begin(),states[i][state].end());
        }
        if (!emit(*result,static_cast<int64_t>(input->rule_count+pair),
            intersect(std::max(input->start,a),std::min(input->end,b),waits),markers,input->minimum)) return 2;
    }
    *output=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_supplementary_columns(const void* handle,const int64_t** data,size_t* sizes) {
    if (!handle || !data || !sizes) return 2;
    const auto& columns=static_cast<const Result*>(handle)->columns;
    for (size_t i=0;i<4;++i) {data[i]=columns[i].data();sizes[i]=columns[i].size();}
    return 0;
}
PERFSAGE_KERNEL void perfsage_supplementary_free(void* handle) {delete static_cast<Result*>(handle);}
