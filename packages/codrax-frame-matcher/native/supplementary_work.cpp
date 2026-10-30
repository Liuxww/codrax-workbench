#include "supplementary_work.h"
#include "interval_sets.h"
#include <array>
#include <vector>
#include <memory>
#include <limits>
namespace {
using Spans=std::vector<perfsage::Span>;
struct Result {std::array<std::vector<int64_t>,4> columns;};
size_t first_rule(uint64_t mask) {
    size_t index=0;
    for (const auto shift:{32U,16U,8U,4U,2U,1U}) {
        if (!(mask & ((uint64_t(1)<<shift)-1))) {mask>>=shift;index+=shift;}
    }
    return index;
}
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
PERFSAGE_KERNEL int perfsage_supplementary_work_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_analyze_supplementary_work(const PerfsageSupplementaryScope* input,void** output) try {
    if (!output) return 2;*output=nullptr;
    if (!input || input->abi_version!=2 || input->end<=input->start || input->minimum<1 || input->rule_count>62) return 2;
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
    for (size_t rule=0;rule<input->rule_count;++rule)
        if (input->rules[rule]<0 || input->rules[rule]>31) return 2;
    if (!input->function_count) {*output=result.release();return 0;}
    std::vector<Spans> combined(input->rule_count);
    std::vector<std::vector<int64_t>> markers(input->rule_count),missing(input->rule_count);
    std::vector<size_t> ipc;
    const auto allowed=(uint64_t(1)<<input->rule_count)-1;
    for (size_t i=0;i<input->function_count;++i) {
        const auto* row=input->functions+i*6;
        // The old rule loop validated these fields only when rules existed.
        if (input->rule_count && (row[0]<0 || row[3]<0)) return 2;
        if (row[5]) ipc.push_back(i);
        if (!row[4]) continue;
        auto mask=static_cast<uint64_t>(row[3]) & allowed;
        if (!mask) continue;
        const auto a=std::max(input->start,row[1]),b=std::min(input->end,row[2]);
        if (b<=a) continue;
        // Different rules often request the same state set. Compute its
        // clipped union once for this function, not once for every rule.
        auto measure=[&](size_t flags) {
            Spans selected;
            for (size_t k=0;k<5;++k) if (flags & (size_t(1)<<k))
                selected.insert(selected.end(),states[i][k].begin(),states[i][k].end());
            return intersect(a,b,selected);
        };
        auto record=[&](size_t rule,const Spans& exact) {
            if (exact.empty()) missing[rule].push_back(row[0]);
            else {
                markers[rule].push_back(row[0]);
                combined[rule].insert(combined[rule].end(),exact.begin(),exact.end());
            }
        };
        if (!(mask & (mask-1))) {
            const auto rule=first_rule(mask);
            record(rule,measure(static_cast<size_t>(input->rules[rule])));
            continue;
        }
        std::array<Spans,32> exact;uint32_t measured=0;
        while (mask) {
            const auto rule=first_rule(mask);mask&=mask-1;
            const auto flags=static_cast<size_t>(input->rules[rule]);
            const auto bit=uint32_t(1)<<flags;
            if (!(measured & bit)) {
                exact[flags]=measure(flags);measured|=bit;
            }
            record(rule,exact[flags]);
        }
    }
    // Projection order remains rule-major, with original function order.
    for (size_t rule=0;rule<input->rule_count;++rule) {
        for (auto index:missing[rule]) result->columns[3].insert(result->columns[3].end(),{static_cast<int64_t>(rule),index});
        if (!emit(*result,static_cast<int64_t>(rule),std::move(combined[rule]),markers[rule],input->minimum)) return 2;
    }
    for (size_t pair=0;pair<input->endpoint_count;++pair) {
        const auto a=input->endpoints[pair*2],b=input->endpoints[pair*2+1];
        Spans waits;std::vector<int64_t> markers;
        for (auto i:ipc) {
            const auto* row=input->functions+i*6;
            if (!(row[1]<=a && a<row[2])) continue;
            markers.push_back(row[0]);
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
