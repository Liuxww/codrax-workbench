#include "frame_engine.h"
#include <array>
#include <vector>
#include <memory>
#include <algorithm>
#include <limits>
#include <map>
#include <set>
#include <cmath>
#include <string_view>
#include "interval_sets.h"
extern "C" int perfsage_choose_state(const int64_t*,size_t,size_t,int64_t,int64_t,int64_t*);
extern "C" int perfsage_runnable_branch(int64_t,int64_t,const double*,int64_t*);
extern "C" int perfsage_allocate_io_ordered(const int64_t*,size_t,int64_t*);
extern "C" int perfsage_d_wait_scope(const int64_t*,size_t,const int64_t*,size_t,void**);
extern "C" int perfsage_trace_result_view(const void*,int64_t,const int64_t**,size_t*);
extern "C" void perfsage_trace_result_free(void*);
namespace {
struct FrameResult {
    std::vector<void*> mechanisms;
    std::vector<void*> d_waits;
    std::vector<void*> supplementary;
    std::vector<void*> scenarios;
    std::vector<std::array<std::vector<int64_t>,5>> auxiliary;
    std::vector<std::vector<int64_t>> pair_functions;
    ~FrameResult() {
        for (auto* value:mechanisms) perfsage_mechanism_result_free(value);
        for (auto* value:d_waits) perfsage_trace_result_free(value);
        for (auto* value:supplementary) perfsage_supplementary_free(value);
        for (auto* value:scenarios) perfsage_scenario_free(value);
    }
};
int auxiliary(const PerfsageFrameAux& input,PerfsageFrameOutput& out,
        std::array<std::vector<int64_t>,5>& columns,void*& d_wait) {
    if ((input.java_count&&!input.java) || (input.segment_count&&!input.segments) ||
        (input.io_count&&!input.io) || !input.runnable || !input.blocker_states || !input.priority_flags) return 2;
    int64_t best_rank=-1;std::vector<perfsage::Span> best;
    for (size_t i=0;i<input.java_count;++i) {
        const auto* row=input.java+i*4;std::vector<perfsage::Span> overlap;
        for (size_t j=0;j<input.segment_count;++j) {
            const auto a=std::max(row[2],input.segments[j*2]),b=std::min(row[3],input.segments[j*2+1]);
            if (b>a) overlap.emplace_back(a,b);
        }
        overlap=perfsage::interval_union(std::move(overlap));int64_t amount=0;
        for (auto [a,b]:overlap) {if (b-a>9007199254740991LL-amount) return 2;amount+=b-a;}
        if (amount>0 && (amount>out.java_impact || (amount==out.java_impact && row[1]>best_rank))) {
            out.java_index=row[0];out.java_impact=amount;best_rank=row[1];best=std::move(overlap);
        }
    }
    for (auto [a,b]:best) columns[0].insert(columns[0].end(),{a,b});
    auto status=perfsage_runnable_branch(input.low_duration,input.low_minimum,input.runnable,&out.runnable_branch);
    if (status) return status;
    status=perfsage_blocker_priority(input.blocker_states,input.priority_duration,input.waiting_priority,
        input.blocker_priority,input.priority_flags,out.blocker_priority);
    if (status) return status;
    status=perfsage_d_wait_scope(input.d_rows,input.d_count,input.d_lexical,input.d_names,&d_wait);
    if (status) return status;
    for (size_t i=0;i<2;++i) {
        const int64_t* data=nullptr;size_t size=0;
        if (perfsage_trace_result_view(d_wait,static_cast<int64_t>(i),&data,&size)) return 2;
        if (size) columns[i+1].assign(data,data+size);
    }
    std::vector<int64_t> packed;packed.reserve(input.io_count*4);
    for (size_t i=0;i<input.io_count;++i) {
        const auto* row=input.io+i*8;
        packed.insert(packed.end(),row,row+4);
    }
    std::vector<int64_t> shares(input.io_count*2);
    if (input.io_count && perfsage_allocate_io_ordered(packed.data(),input.io_count,shares.data())) return 2;
    struct File {int64_t id=0,impact=0,pages=0;std::set<int64_t> events;std::vector<perfsage::Span> spans;};
    std::map<int64_t,File> files;
    for (size_t i=0;i<input.io_count;++i) {
        const auto position=shares[input.io_count+i];
        if (position<0 || static_cast<size_t>(position)>=input.io_count) return 2;
        const auto* row=input.io+position*8;
        if (row[4]<0) continue;
        auto& file=files[row[4]];file.id=row[4];file.events.insert(row[1]);file.pages|=row[7];
        if (shares[static_cast<size_t>(position)]>9007199254740991LL-file.impact) return 2;
        file.impact+=shares[static_cast<size_t>(position)];file.spans.emplace_back(row[5],row[6]);
    }
    std::vector<File> ranked;
    for (auto& item:files) ranked.push_back(std::move(item.second));
    std::sort(ranked.begin(),ranked.end(),[](const auto& a,const auto& b) {
        if (a.events.size()!=b.events.size()) return a.events.size()>b.events.size();
        return a.impact!=b.impact?a.impact>b.impact:a.id<b.id;
    });
    for (size_t i=0;i<ranked.size();++i) {
        const auto& file=ranked[i];columns[3].insert(columns[3].end(),{file.id,static_cast<int64_t>(file.events.size()),file.impact,file.pages});
        for (auto [a,b]:perfsage::interval_union(file.spans)) columns[4].insert(columns[4].end(),{static_cast<int64_t>(i),a,b});
    }
    return 0;
}
}
static int analyze_frame(const PerfsageFrameNode* nodes,size_t count,
    const int64_t* initial,size_t initial_count,PerfsageFrameOutput* output,
    int64_t* postorder,size_t* postorder_count,void** handle) try {
    if (!nodes || !count || !output || !postorder || !postorder_count || !handle ||
        (initial_count&&!initial)) return 2;
    *handle=nullptr;*postorder_count=0;
    for (size_t i=0;i<count;++i) {
        const auto& node=nodes[i];auto& out=output[i];
        if (node.abi_version!=1 || !node.wait_facts || !out.plans || !out.wait_plan ||
            node.child<-1 || node.child>=static_cast<int64_t>(count) || node.maximum<0 ||
            ((node.state_count+node.delta_count)&&!node.states)) return 2;
        out.active=0;out.running_complete=0;
        out.java_index=-1;out.java_impact=0;out.runnable_branch=0;
        std::fill(out.component_choices,out.component_choices+3,-1);
        std::fill(out.running_clue,out.running_clue+3,0);
        std::fill(out.plans,out.plans+24,0);std::fill(out.wait_plan,out.wait_plan+2,0);
        for (size_t k=0;k<9;++k) {out.mechanism_columns[k]=nullptr;out.mechanism_sizes[k]=0;}
        for (size_t k=0;k<5;++k) {out.auxiliary_columns[k]=nullptr;out.auxiliary_sizes[k]=0;}
        for (size_t k=0;k<4;++k) {out.supplementary_columns[k]=nullptr;out.supplementary_sizes[k]=0;}
        for (size_t k=0;k<4;++k) {out.scenario_columns[k]=nullptr;out.scenario_sizes[k]=0;}
        out.pair_functions=nullptr;out.pair_function_size=0;
        if ((node.pair_function_count&&!node.pair_functions) || node.pair_minimum<0) return 2;
        for (size_t k=0;k<node.pair_function_count;++k) {
            const auto* row=node.pair_functions+k*3;
            if (!node.running || !node.running->functions || !node.names || !node.name_sizes || row[0]<-1 ||
                    (row[0]>=0 && static_cast<size_t>(row[0])>=node.running->functions->name_count) ||
                    row[2]<0 || row[2]>1) return 2;
        }
        for (size_t k=0;k<node.state_count+node.delta_count;++k) {
            if (node.states[k*2]<0 || node.states[k*2]>4 ||
                node.states[k*2+1]>9007199254740991LL || node.states[k*2+1]<-9007199254740991LL) return 2;
        }
    }
    auto result=std::make_unique<FrameResult>();result->mechanisms.resize(count,nullptr);
    result->d_waits.resize(count,nullptr);result->auxiliary.resize(count);
    result->supplementary.resize(count,nullptr);
    result->scenarios.resize(count,nullptr);
    result->pair_functions.resize(count);
    std::vector<bool> seen(count,false);
    // Independent joint-frame thread components are prepared first; their
    // original per-thread priority/caller semantics are not conflated.
    std::vector<size_t> roots;
    for (size_t i=1;i<count;++i) if (nodes[i].independent) roots.push_back(i);
    roots.push_back(0);
    for (const auto root:roots) {
    std::vector<int64_t> path;
    if (!nodes[root].independent && initial_count) path.assign(initial,initial+initial_count);
    std::vector<int64_t> chain;int64_t cursor=static_cast<int64_t>(root);
    while (cursor>=0) {
        const auto index=static_cast<size_t>(cursor);if (seen[index]) return 2;
        seen[index]=true;chain.push_back(cursor);auto& out=output[index];const auto& node=nodes[index];
        out.active=1;
        auto& work=result->pair_functions[index];
        for (size_t k=0;k<node.pair_function_count;++k) {
            const auto* row=node.pair_functions+k*3;int64_t status=0,amount=0;
            if (row[0]>=0) {
                const auto name=static_cast<size_t>(row[0]);
                if (node.name_sizes[name]&&!node.names[name]) return 2;
                const std::string_view text(node.names[name]?node.names[name]:"",node.name_sizes[name]);
                bool wrapper=false;
                for (const auto prefix:{"doFrame ","Choreographer#doFrame","H:ReceiveVsync","H:OnVsyncEvent"})
                    if (text.compare(0,std::string_view(prefix).size(),prefix)==0) {wrapper=true;break;}
                if (!wrapper) {
                    if (row[2]) status=1;
                    else {
                        amount=std::max<int64_t>(0,row[1]);
                        if (amount>=node.pair_minimum) status=2;
                    }
                }
            }
            work.insert(work.end(),{status,amount});
        }
        out.pair_functions=work.data();out.pair_function_size=work.size();
        if (node.state_count) {
            for (int64_t k=0;k<6;++k) {
                const auto status=perfsage_choose_state(node.states,node.state_count,node.delta_count,node.paired,k-1,out.plans+k*4);
                if (status) return status;
            }
        }
        path.push_back(node.waiting_tid);
        // Guards forbid causal promotion, not diagnostic fact preservation.
        // Return network/GC diagnostics in the same batch, even when the
        // primary thread is excluded or its scheduler identity is ambiguous.
        if (node.mechanisms) {
            const auto mechanism_status=perfsage_analyze_frame_mechanisms(node.mechanisms,&result->mechanisms[index]);
            if (mechanism_status) return mechanism_status;
            if (perfsage_mechanism_result_columns(result->mechanisms[index],out.mechanism_columns,out.mechanism_sizes)) return 2;
        }
        if (node.supplementary) {
            const auto code=perfsage_analyze_supplementary_work(node.supplementary,&result->supplementary[index]);
            if (code) return code;
            if (perfsage_supplementary_columns(result->supplementary[index],out.supplementary_columns,out.supplementary_sizes)) return 2;
        }
        if (node.scenarios) {
            const auto code=perfsage_analyze_scenarios(node.scenarios,&result->scenarios[index]);
            if (code) return code;
            if (perfsage_scenario_columns(result->scenarios[index],out.scenario_columns,out.scenario_sizes)) return 2;
        }
        if (node.guard || !node.state_count) break;
        std::array<int64_t,7> wait{};std::copy(node.wait_facts,node.wait_facts+7,wait.begin());
        if (node.auxiliary) {
            const auto aux_status=auxiliary(*node.auxiliary,out,result->auxiliary[index],result->d_waits[index]);
            if (aux_status) return aux_status;
            wait[0]=out.java_index>=0;wait[3]=out.java_impact;
            for (size_t k=0;k<5;++k) {
                out.auxiliary_columns[k]=result->auxiliary[index][k].data();
                out.auxiliary_sizes[k]=result->auxiliary[index][k].size();
            }
        }
        const auto status=perfsage_sleep_investigation_plan(wait.data(),path.data(),path.size(),node.maximum,out.wait_plan);
        if (status) return status;
        if (node.running && node.running_output && node.running->observed_running>0) {
            auto functions=*node.running->functions;
            functions.duration=out.plans[5]; // forced Running plan's duration
            auto running=*node.running;running.functions=&functions;
            const auto running_status=perfsage_analyze_running_scope(&running,node.running_output);
            if (running_status) return running_status;
            out.running_complete=1;
            const auto& calculated=*node.running_output->functions;
            // Supply/interrupt precedence returns before function buffers are
            // populated. Never inspect those uninitialized unused outputs.
            const auto chosen=node.running_output->integers[0]==3?calculated.selection[0]:-1;
            if (chosen>=0 && !calculated.selection[1] && node.names && node.name_sizes) {
                std::vector<int64_t> amounts;
                for (size_t k=0;k<functions.name_count && calculated.order[k]>=0;++k) {
                    if (static_cast<size_t>(calculated.order[k])>=functions.name_count) return 2;
                    amounts.push_back(calculated.groups[static_cast<size_t>(calculated.order[k])*6+1]);
                }
                if (static_cast<size_t>(chosen)>=amounts.size()) return 2;
                const auto name=static_cast<size_t>(calculated.order[chosen]);
                const auto explanatory=functions.paired?static_cast<int64_t>(functions.deltas[name*2]):calculated.groups[name*6+1];
                const auto minimum=std::max(std::trunc(functions.minimum_ms*1000000),std::trunc(functions.duration*functions.minimum_ratio));
                if (minimum>=0 && perfsage_sparse_running_clue(amounts.data(),amounts.size(),running.observed_running,
                    std::max<int64_t>(0,explanatory),static_cast<int64_t>(minimum),node.names[name],node.name_sizes[name],out.running_clue)) return 2;
            }
        }
        if (out.wait_plan[0]!=2 || out.wait_plan[1] || node.child<0) break;
        cursor=node.child;
    }
    for (auto it=chain.rbegin();it!=chain.rend();++it) postorder[(*postorder_count)++]=*it;
    }
    // Select the joint frame's strongest per-thread state explanation once.
    // Preserve stable first-component ties and the original (impact,duration)
    // ordering; Running/Sleep are already attributed as one joint scope.
    for (size_t i=0;i<count;++i) if (nodes[i].independent>0) {
        const auto parent=static_cast<size_t>(nodes[i].independent-1);
        if (parent>=count) return 2;
        for (size_t k=0;k<3;++k) {
            const int64_t state=k==0?1:k==1?3:4;
            const auto amount=output[i].plans[(state+1)*4+1];
            if (amount<=0) continue;
            const auto duration=std::min(amount,output[parent].plans[(state+1)*4+1]);
            const auto impact=k==0 && output[i].runnable_branch!=1?amount:0;
            auto& selected=output[parent].component_choices[k];
            int64_t prior_amount=0,prior_impact=0,prior_duration=0;
            if (selected>=0) {
                prior_amount=output[selected].plans[(state+1)*4+1];
                prior_duration=std::min(prior_amount,output[parent].plans[(state+1)*4+1]);
                prior_impact=k==0 && output[selected].runnable_branch!=1?prior_amount:0;
            }
            if (selected<0 || impact>prior_impact || (impact==prior_impact && duration>prior_duration)) selected=static_cast<int64_t>(i);
        }
    }
    *handle=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_frame_engine_abi() {return 8;}

namespace {
struct FrameBatchResult {
    std::vector<void*> frames;
    ~FrameBatchResult() {for (auto* frame:frames) delete static_cast<FrameResult*>(frame);}
};
}
PERFSAGE_KERNEL int perfsage_analyze_frames(const PerfsageFrameRequest* requests,
    size_t count,void** handle) try {
    if (!handle || (count&&!requests)) return 2;
    *handle=nullptr;
    auto result=std::make_unique<FrameBatchResult>();
    result->frames.resize(count,nullptr);
    for (size_t i=0;i<count;++i) {
        const auto& request=requests[i];
        const auto code=analyze_frame(request.nodes,request.count,
            request.initial,request.initial_count,request.output,request.postorder,
            request.postorder_count,&result->frames[i]);
        if (code) return code;
    }
    *handle=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_frames_result_free(void* handle) {
    delete static_cast<FrameBatchResult*>(handle);
}
