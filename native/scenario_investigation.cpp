#include "scenario_investigation.h"
#include "interval_sets.h"
#include <array>
#include <memory>
#include <vector>
#include <limits>
#include <algorithm>
#include <stdexcept>
namespace {
using Spans=std::vector<perfsage::Span>;
struct Result {std::array<std::vector<int64_t>,4> columns;};
Spans intersect(const Spans& source,int64_t a,int64_t b) {
    Spans out;
    for (auto [left,right]:source) {left=std::max(a,left);right=std::min(b,right);if (right>left) out.emplace_back(left,right);}
    return perfsage::interval_union(std::move(out));
}
Spans intersect(Spans a,Spans b) {
    a=perfsage::interval_union(std::move(a));b=perfsage::interval_union(std::move(b));
    Spans out;size_t i=0,j=0;
    while (i<a.size() && j<b.size()) {
        const auto left=std::max(a[i].first,b[j].first),right=std::min(a[i].second,b[j].second);
        if (right>left) out.emplace_back(left,right);
        if (a[i].second<=b[j].second) ++i;else ++j;
    }
    return out;
}
int64_t duration(const Spans& values) {
    int64_t total=0;
    for (auto [a,b]:values) {
        if (b-a>9007199254740991LL-total) throw std::overflow_error("scenario duration");
        total+=b-a;
    }
    return total;
}
void emit(Result& out,int64_t record,int64_t stage,int64_t a,int64_t b,const Spans& spans,int64_t minimum,int64_t inversion=0) {
    const auto amount=duration(spans);if (amount<minimum) return;
    const auto id=static_cast<int64_t>(out.columns[0].size()/7);
    out.columns[0].insert(out.columns[0].end(),{record,stage,a,b,amount,inversion,id});
    for (auto [left,right]:spans) out.columns[1].insert(out.columns[1].end(),{id,left,right});
}
}
PERFSAGE_KERNEL int perfsage_scenarios_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_analyze_scenarios(const PerfsageScenarioScope* input,void** output) try {
    if (!output) return 2;*output=nullptr;
    if (!input || input->abi_version!=2 || input->end<=input->start || input->minimum<1 ||
        (input->record_count&&(!input->records||!input->priorities))) return 2;
    const std::array<std::pair<const int64_t*,size_t>,3> inputs{{{input->records,input->record_count},
        {input->links,input->link_count},{input->states,input->state_count}}};
    const std::array<size_t,3> widths{{10,3,4}};
    for (size_t i=0;i<inputs.size();++i) {
        const auto [data,count]=inputs[i];if ((count&&!data) || count>std::numeric_limits<size_t>::max()/widths[i]) return 2;
        for (size_t k=0;k<count*widths[i];++k) if (data[k]<-9007199254740991LL || data[k]>9007199254740991LL) return 2;
    }
    for (auto value:{input->start,input->end,input->minimum}) if (value<-9007199254740991LL||value>9007199254740991LL) return 2;
    std::vector<Spans> links(input->record_count);std::vector<std::array<Spans,5>> states(input->record_count);
    for (size_t i=0;i<input->link_count;++i) {
        const auto* row=input->links+i*3;
        if (row[0]<0 || static_cast<size_t>(row[0])>=input->record_count) return 2;
        links[row[0]].emplace_back(row[1],row[2]);
    }
    for (size_t i=0;i<input->state_count;++i) {
        const auto* row=input->states+i*4;
        if (row[0]<0 || static_cast<size_t>(row[0])>=input->record_count || row[1]<0 || row[1]>4) return 2;
        states[row[0]][row[1]].emplace_back(row[2],row[3]);
    }
    auto result=std::make_unique<Result>();
    for (size_t i=0;i<input->record_count;++i) {
        const auto* row=input->records+i*10;const auto index=static_cast<int64_t>(i);
        auto bounds=intersect(links[i],input->start,input->end);if (bounds.empty()) continue;
        if(row[9]<-1 || row[9]>4294967295LL)return 2;
        // AOSP16 IBinder.h:79 FLAG_ONEWAY=1; IPCThreadState.cpp:1100-1102.
        // OH6 BinderInvoker::SendRequest:186-192, OnTransactionComplete:1177-1179
        // (pinned blobs/excerpts in public_ipc_ffrt_candidates.json).
        // TF_ONE_WAY can wait for driver completion, but never authorizes
        // attribution of remote business execution/reply to this caller.
        // Evaluate before lifecycle completeness: one-way has no business reply.
        if(row[0]==1 && row[9]>=0 && (row[9]&1)) {
            result->columns[2].insert(result->columns[2].end(),{index,7});continue;
        }
        if (!row[1]) {result->columns[2].insert(result->columns[2].end(),{index,0});continue;}
        const auto family=row[0];bool order=row[3]<=row[4]&&row[4]<=row[5]&&row[5]<=row[6];
        if (family==1) order=order&&row[6]<=row[7];
        if (family<0 || family>2 || row[2]<-1 || row[2]>2) return 2;
        if (!order) {result->columns[2].insert(result->columns[2].end(),{index,family+1});continue;}
        if (family==1 && !row[8]) {result->columns[2].insert(result->columns[2].end(),{index,5});continue;}
        if (family==0) {
            emit(*result,index,0,row[3],row[4],intersect(bounds,row[3],row[4]),input->minimum);
            emit(*result,index,1,row[4],row[5],intersect(bounds,row[4],row[5]),input->minimum);
        } else if (family==1) {
            emit(*result,index,2,row[3],row[4],intersect(bounds,row[3],row[4]),input->minimum);
            emit(*result,index,3,row[4],row[5],intersect(bounds,row[4],row[5]),input->minimum);
            emit(*result,index,4,row[6],row[7],intersect(bounds,row[6],row[7]),input->minimum);
        }
        if (row[2]!=1) {result->columns[2].insert(result->columns[2].end(),{index,row[2]<0?6:row[2]==0?3:4});continue;}
        result->columns[3].push_back(index);
        std::array<Spans,5> attributed;std::array<int64_t,5> totals{};
        for (size_t state=0;state<5;++state) {attributed[state]=intersect(bounds,states[i][state]);totals[state]=duration(attributed[state]);}
        const auto* priority=input->priorities+i*6;
        const bool dominant=totals[1]>=*std::max_element(totals.begin(),totals.end());
        const bool lower=priority[0]&&priority[2]&&priority[4]&&
            (priority[5]==1?priority[3]>priority[1]:priority[5]==2?priority[3]<priority[1]:false);
        for (auto state:{0,1,4,3}) emit(*result,index,10+state,input->start,input->end,attributed[state],input->minimum,dominant&&lower?1:0);
    }
    *output=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_scenario_columns(const void* handle,const int64_t** data,size_t* sizes) {
    if (!handle || !data || !sizes) return 2;
    const auto& columns=static_cast<const Result*>(handle)->columns;
    for (size_t i=0;i<4;++i) {data[i]=columns[i].data();sizes[i]=columns[i].size();}
    return 0;
}
PERFSAGE_KERNEL void perfsage_scenario_free(void* handle) {delete static_cast<Result*>(handle);}
