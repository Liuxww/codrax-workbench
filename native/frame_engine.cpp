#include "frame_engine.h"
#include "pair_admission.h"
#include "conclusion_impact.h"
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
    constexpr double maximum=9007199254740991.0;
    if ((input.target_priority_count&&!input.target_priorities) ||
            (input.blocker_priority_count&&!input.blocker_priorities) ||
            input.target_priority_count>SIZE_MAX/3 || input.blocker_priority_count>SIZE_MAX/3 ||
            !std::isfinite(input.low_minimum_ms) || !std::isfinite(input.low_minimum_ratio)) return 2;
    auto select_priority=[&](const double* rows,size_t count,bool known_only,int64_t& selected) {
        selected=-1;
        for (size_t i=0;i<count;++i) {
            const auto* row=rows+i*3;
            for (size_t j=0;j<3;++j) if (!std::isfinite(row[j]) || std::abs(row[j])>maximum) return false;
            if (known_only&&!row[1]) continue;
            if (selected<0 || row[0]>rows[static_cast<size_t>(selected)*3]) selected=static_cast<int64_t>(i);
        }
        return true;
    };
    if (!select_priority(input.target_priorities,input.target_priority_count,false,out.priority_choices[0]) ||
            !select_priority(input.blocker_priorities,input.blocker_priority_count,true,out.priority_choices[1])) return 2;
    const auto target=out.priority_choices[0],blocker=out.priority_choices[1];
    const double ms=input.low_minimum_ms*1e6,ratio=input.runnable_duration*input.low_minimum_ratio;
    if (!std::isfinite(ms)||!std::isfinite(ratio)||std::abs(ms)>maximum||std::abs(ratio)>maximum) return 2;
    out.priority_choices[2]=target<0?0:static_cast<int64_t>(input.target_priorities[static_cast<size_t>(target)*3]);
    out.priority_choices[3]=std::max(static_cast<int64_t>(ms),static_cast<int64_t>(ratio));
    std::array<double,7> runnable;
    std::copy_n(input.runnable,7,runnable.begin());
    runnable[0]=target>=0 && input.target_priorities[static_cast<size_t>(target)*3+1] && input.runnable[0];
    runnable[1]=target<0?0:input.target_priorities[static_cast<size_t>(target)*3+2];
    const double blocker_value=blocker<0?input.blocker_priority:input.blocker_priorities[static_cast<size_t>(blocker)*3+2];
    const auto blocker_duration=blocker<0?(input.priority_flags[1]?input.blocker_states[1]:0):
        static_cast<int64_t>(input.blocker_priorities[static_cast<size_t>(blocker)*3]);
    std::array<int64_t,5> flags;std::copy_n(input.priority_flags,5,flags.begin());
    if (blocker>=0) flags[1]=1;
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
    // Keep the low-priority threshold in its original numeric domain in saved
    // facts. Normalize only this existing lower-is-higher comparison input.
    if(input.priority_flags[3]==2) {runnable[1]=-runnable[1];runnable[2]=-runnable[2];}
    else if(input.priority_flags[3]!=1)runnable[0]=0;
    auto status=perfsage_runnable_branch(out.priority_choices[2],out.priority_choices[3],runnable.data(),&out.runnable_branch);
    if (status) return status;
    status=perfsage_blocker_priority(input.blocker_states,blocker_duration,input.waiting_priority,
        blocker_value,flags.data(),out.blocker_priority);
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
    int64_t* postorder,size_t* postorder_count,void** handle,int64_t impact_minimum=-1,
    int64_t wait_admission_minimum=-1) try {
    if (!nodes || !count || !output || !postorder || !postorder_count || !handle ||
        (initial_count&&!initial)) return 2;
    *handle=nullptr;*postorder_count=0;
    for (size_t i=0;i<count;++i) {
        const auto& node=nodes[i];auto& out=output[i];
        if (node.abi_version!=1 || !node.wait_facts || !out.plans || !out.wait_plan ||
            node.child<-1 || node.child>=static_cast<int64_t>(count) || node.maximum<0 ||
            ((node.state_count+node.delta_count)&&!node.states)) return 2;
        out.active=0;out.running_complete=0;
        out.function_counts[0]=0;out.function_counts[1]=0;out.known_state_total=0;
        if(node.auxiliary) {
            const auto& aux=*node.auxiliary;
            if(aux.diagnostic_function_count>SIZE_MAX/2 ||
                (aux.diagnostic_function_count&&!aux.diagnostic_functions)) return 2;
            for(size_t k=0;k<aux.diagnostic_function_count;++k) {
                const auto stack=aux.diagnostic_functions[k*2],complete=aux.diagnostic_functions[k*2+1];
                if(stack<0||stack>1||complete<0||complete>1) return 2;
                out.function_counts[0]+=stack;out.function_counts[1]+=stack&&complete;
            }
        }
        out.java_index=-1;out.java_impact=0;out.runnable_branch=0;
        out.priority_choices[0]=-1;out.priority_choices[1]=-1;out.priority_choices[2]=0;out.priority_choices[3]=0;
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
            if(k<node.state_count) {
                const auto value=node.states[k*2+1],low=std::numeric_limits<int64_t>::min(),high=std::numeric_limits<int64_t>::max();
                if((value>0&&out.known_state_total>high-value)||(value<0&&out.known_state_total<low-value)) return 2;
                out.known_state_total+=value;
            }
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
        // A lock below the frame's conclusion threshold cannot explain away a
        // valid observed wait dependency. Keep its measured evidence, but let
        // the existing planner investigate the remaining Sleep. Significant
        // locks and the established joint-frame precedence remain unchanged.
        if (wait[0] && wait[1] && !wait[5] && node.child>=0 &&
                node.running && node.running->functions) {
            const auto duration=node.running->functions->duration;
            const auto wait_minimum=wait_admission_minimum>=0?wait_admission_minimum:
                impact_minimum>=0?impact_minimum:perfsage::conclusion_impact_threshold(0,duration);
            if (duration>0 && duration<=9007199254740991LL &&
                    out.java_impact<wait_minimum &&
                    wait[4]>0) wait[0]=0;
        }
        const auto status=perfsage_sleep_investigation_plan(wait.data(),path.data(),path.size(),node.maximum,out.wait_plan);
        if (status) return status;
        // Lock selection remains the published verdict. Its blocking thread
        // still needs the same bounded Sleep analysis as any other waiter.
        std::array<int64_t,2> traversal{{out.wait_plan[0],out.wait_plan[1]}};
        if(out.wait_plan[0]==1&&wait[1]&&node.child>=0) {
            auto dependency_wait=wait;dependency_wait[0]=0;
            if(perfsage_sleep_investigation_plan(dependency_wait.data(),path.data(),path.size(),node.maximum,traversal.data()))return 2;
        }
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
        if (traversal[0]!=2 || traversal[1] || node.child<0) break;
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

int64_t perfsage::select_dependency_state(const int64_t* verdicts,int64_t preferred,int64_t minimum) {
    const auto valid=[&](int64_t state){return state>=0&&state<5&&verdicts[state*4+2]&&verdicts[state*4+3];};
    if(valid(preferred)&&verdicts[preferred*4+1]>=std::max<int64_t>(1,minimum))return preferred;
    int64_t chosen=-1;
    for(int64_t state=0;state<5;++state)if(valid(state)&&verdicts[state*4+1]>=std::max<int64_t>(1,minimum)&&
            (chosen<0||verdicts[state*4+1]>verdicts[chosen*4+1]))chosen=state;
    return chosen>=0?chosen:valid(preferred)?preferred:-1;
}
namespace {
struct StateWitness {int64_t mechanism=-1,impact=0;bool supported=false,known=true;};
int64_t state_amount(const PerfsageFrameNode& node,int64_t state) {
    for (size_t i=0;i<node.state_count;++i) if (node.states[i*2]==state) return node.states[i*2+1];
    return 0;
}
StateWitness state_witness(const PerfsageFrameRequest& frame,size_t index,int64_t state,
    const int64_t* excluded,int64_t impact_minimum=-1,size_t depth=0,int64_t wait_minimum=-1) {
    const auto& node=frame.nodes[index];const auto& out=frame.output[index];StateWitness result;
    if (node.guard || !out.active || depth>frame.count) return result;
    size_t selected=index;
    if (state==1 || state==3 || state==4) {
        const auto choice=out.component_choices[state==1?0:state==3?1:2];
        if (choice>=0) selected=static_cast<size_t>(choice);
    }
    const auto& local=frame.nodes[selected];const auto& calculated=frame.output[selected];
    if (state==0 && out.running_complete) {
        const auto& running=*node.running_output;
        const auto minimum=impact_minimum>=0?std::max<int64_t>(1,impact_minimum):
            perfsage::conclusion_impact_threshold(0,node.running->functions->duration);
        const auto witness=perfsage::select_running_witness(*node.running,running,minimum,excluded);
        result={witness.mechanism,witness.impact,witness.supported,true};
    } else if (state==1) {
        result=calculated.runnable_branch==1?
            StateWitness{5,depth?0:calculated.priority_choices[2],true,true}:
            StateWitness{7,state_amount(local,1),true,true};
    } else if (state==3 && calculated.auxiliary_sizes[1]) {
        const auto impact=calculated.auxiliary_columns[1][1];
        if (impact>0) result={2,impact,true,true};
    } else if (state==4 && state_amount(local,4)>0) {
        // Scheduler IO is a measured wait even when a filename is unavailable.
        // Filemap rows refine the attribution; they do not decide its existence.
        result={4,state_amount(local,4),true,true};
    } else if (state==2) {
        if (out.wait_plan[0]==1) result={2,out.java_impact,true,true};
        else if (out.wait_plan[0]==2 && node.child>=0) {
            StateWitness nested;
            const auto child=static_cast<size_t>(node.child);
            if (!out.wait_plan[1] && frame.output[child].active) {
                const auto branch=frame.output[child].plans[0];
                std::array<StateWitness,5> choices;
                std::array<int64_t,20> verdicts{};
                for(int64_t state=0;state<5;++state) {
                    choices[state]=state_witness(frame,child,state,excluded,impact_minimum,depth+1,wait_minimum);
                    const auto& value=choices[state];
                    const std::array<int64_t,4> row{{value.mechanism,value.impact,value.supported,value.known}};
                    std::copy(row.begin(),row.end(),verdicts.begin()+state*4);
                }
                const auto chosen=perfsage::select_dependency_state(verdicts.data(),branch,
                    wait_minimum>=0?wait_minimum:impact_minimum);
                if(chosen>=0)nested=choices[chosen];
                // Projection selects the first supported, non-excluded network
                // explanation only when the child's primary is insufficient.
                // Reuse the same ordered raw mechanism rows, not its text.
                if (!nested.supported && !frame.nodes[child].guard) {
                    const auto& network=frame.output[child];
                    for(size_t k=0;k<network.mechanism_sizes[5];k+=5) {
                        const auto kind=network.mechanism_columns[5][k];
                        if(kind<0||kind>=7) {nested.known=false;break;}
                        if(!excluded[10+kind]) {
                            nested={10+kind,network.mechanism_columns[5][k+3],true,true};break;
                        }
                    }
                }
            }
            const auto runnable=state_amount(frame.nodes[child],1);
            const auto admission=std::max<int64_t>(1,wait_minimum>=0?wait_minimum:impact_minimum);
            // A below-floor priority candidate must not displace an already
            // admitted concrete witness (e.g. frame 2808's supply explanation).
            if (out.blocker_priority[0]==1&&!excluded[9]&&
                    (runnable>=admission||!nested.supported||nested.impact<admission))
                nested={9,runnable,true,true};
            else if (out.blocker_priority[0]==2&&!excluded[7]&&(!nested.supported||state_amount(frame.nodes[child],1)>nested.impact))
                nested={7,state_amount(frame.nodes[child],1),true,true};
            if (!nested.known) result.known=false;
            else if (nested.supported) {
                // Preserve wait_impact's zero-contribution fallback to the
                // selected branch's observed amount. Nested priority-only
                // hypotheses intentionally have no measured wait impact.
                const auto contribution=node.wait_facts[4]?node.wait_facts[4]:out.plans[(state+1)*4+1];
                result={3,std::min(contribution,nested.impact),true,true};
            }
        }
    }
    if (result.mechanism>=0 && result.mechanism<17 && excluded[result.mechanism]) result.supported=false;
    return result;
}
}

PERFSAGE_KERNEL int perfsage_paired_frames_abi() {return 6;}
PERFSAGE_KERNEL int perfsage_analyze_paired_frames(const PerfsageAnalysisMeasurement* measurement,
    const PerfsageFrameRequest* frames,size_t count,const PerfsageFrameMeasurementBinding* bindings,
    size_t binding_count,const PerfsagePairedFrameRequest* pairs,size_t pair_count,void** handle) try {
    if (!handle || (pair_count&&!pairs)) return 2;
    *handle=nullptr;
    for (size_t i=0;i<pair_count;++i) {
        const auto& p=pairs[i];
        if (p.frame>=count || p.binding>=binding_count || bindings[p.binding].frame!=p.frame ||
            !p.decision || !p.excluded || !p.available || !p.candidate_count || !p.baseline_ready || !p.primary_mechanisms ||
            (p.candidate_capacity&&(!p.candidate_rows||!p.decision->candidate_amounts))) return 2;
        *p.available=0;*p.candidate_count=0;*p.baseline_ready=0;
    }
    void* calculated=nullptr;
    const auto code=perfsage_analyze_measured_frames(measurement,frames,count,bindings,binding_count,&calculated);
    if (code) return code;
    std::unique_ptr<void,decltype(&perfsage_frames_result_free)> owned(calculated,perfsage_frames_result_free);
    for (size_t i=0;i<pair_count;++i) {
        const auto& p=pairs[i];const auto& frame=frames[p.frame];const auto& binding=bindings[p.binding];
        auto q=*p.decision;q.candidates=nullptr;q.candidate_count=0;
        if (perfsage_decide_pairs(&q,1)) return 2;
        std::vector<int64_t> rows;bool complete=true;
        std::array<int64_t,5> primary{{-2,-2,-2,-2,-2}};
        for (int64_t step=0;step<q.plan[1];++step) {
            const auto state=q.plan[7+step];auto witness=state_witness(frame,0,state,p.excluded);
            if (!witness.known) {complete=false;break;}
            primary[static_cast<size_t>(state)]=witness.supported?witness.mechanism:-1;
            int64_t position=0;
            const auto append=[&](int64_t measured,int64_t bound) {
                rows.insert(rows.end(),{state,position++,measured,bound});
            };
            if (witness.supported && witness.mechanism==0) {
                const auto& root=frame.output[0];
                if (root.pair_function_size!=binding.link_count*2) {complete=false;break;}
                for (size_t k=0;k<binding.link_count;++k) {
                    const auto j=binding.comparison_order[k];
                    if (root.pair_functions[j*2]==2) append(root.pair_functions[j*2+1],0);
                }
            } else if (witness.supported && witness.mechanism>=1 && witness.mechanism<=5) {
                int64_t baseline=q.states[state+5];
                if (witness.mechanism==1) {
                    if (!p.baseline_supply || !p.baseline_output) {
                        if (q.states[5]) {complete=false;break;}
                        baseline=0;
                    } else {
                        auto scope=*p.baseline_supply;auto functions=*scope.functions;
                        functions.measured_loads=p.baseline_loads;functions.abi_version=3;scope.functions=&functions;
                        if (perfsage_analyze_running_scope(&scope,p.baseline_output)) return 2;
                        *p.baseline_ready=1;
                        if (p.baseline_output->ratios[0]>=.8) baseline=p.baseline_output->integers[4];
                        else if (!q.states[5]) baseline=0;
                    }
                }
                append(witness.impact,baseline);
            }
            if (state==2 && !p.excluded[6]) {
                const auto& root=frame.output[0];int64_t duration=0;
                for (size_t j=0;j<root.mechanism_sizes[0];j+=3)
                    if (root.mechanism_columns[0][j]==0)
                        duration+=root.mechanism_columns[0][j+2]-root.mechanism_columns[0][j+1];
                // Preserve the established milliseconds projection round trip.
                if (duration) append(static_cast<int64_t>((static_cast<double>(duration)/1000000)*1000000),q.states[7]);
            }
        }
        if (!complete) continue;
        if (rows.size()/4>p.candidate_capacity) return 2;
        if (!rows.empty()) std::copy(rows.begin(),rows.end(),p.candidate_rows);
        q.candidates=p.candidate_rows;q.candidate_count=rows.size()/4;
        if (perfsage_decide_pairs(&q,1)) return 2;
        std::copy(primary.begin(),primary.end(),p.primary_mechanisms);
        *p.candidate_count=q.candidate_count;*p.available=1;
    }
    *handle=owned.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_frame_engine_abi() {return 11;}

namespace {
struct FrameBatchResult {
    std::vector<void*> frames;
    ~FrameBatchResult() {for (auto* frame:frames) delete static_cast<FrameResult*>(frame);}
};
}
int perfsage::analyze_frames_with_impact_threshold(const PerfsageFrameRequest* requests,
    size_t count,int64_t impact_minimum,void** handle,int64_t wait_admission_minimum) try {
    if(impact_minimum < -1 || impact_minimum > 9007199254740991LL)return 2;
    if(wait_admission_minimum < -1 || wait_admission_minimum > 9007199254740991LL)return 2;
    if (!handle || (count&&!requests)) return 2;
    *handle=nullptr;
    auto result=std::make_unique<FrameBatchResult>();
    result->frames.resize(count,nullptr);
    for (size_t i=0;i<count;++i) {
        const auto& request=requests[i];
        const auto code=analyze_frame(request.nodes,request.count,
            request.initial,request.initial_count,request.output,request.postorder,
            request.postorder_count,&result->frames[i],impact_minimum,wait_admission_minimum);
        if (code) return code;
        // The kernel owns final state/dependency decisions. The adapter only
        // restores source labels in the already computed postorder.
        for (size_t node=0;node<request.count;++node) {
            const auto* excluded=request.nodes[node].excluded_mechanisms;
            if (!excluded) return 2;
            for (size_t k=0;k<17;++k) if (excluded[k]!=0 && excluded[k]!=1) return 2;
            for (int64_t state=0;state<5;++state) {
                const auto verdict=state_witness(request,node,state,excluded,impact_minimum,0,wait_admission_minimum);
                auto* row=request.output[node].verdicts+state*4;
                row[0]=verdict.mechanism;row[1]=verdict.impact;
                row[2]=verdict.supported;row[3]=verdict.known;
            }
        }
    }
    *handle=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL int perfsage_analyze_frames(const PerfsageFrameRequest* requests,
    size_t count,void** handle) {
    return perfsage::analyze_frames_with_impact_threshold(requests,count,-1,handle);
}
PERFSAGE_KERNEL void perfsage_frames_result_free(void* handle) {
    delete static_cast<FrameBatchResult*>(handle);
}

PERFSAGE_KERNEL int perfsage_measured_frames_abi() {return 5;}
PERFSAGE_KERNEL int perfsage_analyze_measured_frames(const PerfsageAnalysisMeasurement* measurement,
    const PerfsageFrameRequest* requests,size_t count,const PerfsageFrameMeasurementBinding* bindings,
    size_t binding_count,void** handle) try {
    if (!handle || !measurement || (count&&!requests) || (binding_count&&!bindings)) return 2;
    *handle=nullptr;
    std::vector<bool> linked(count,false);
    // Validate structural linkage before numerical calculation. Application
    // projection is permitted only after the complete combined call succeeds.
    for (size_t k=0;k<binding_count;++k) {
        const auto& b=bindings[k];
        if (b.frame>=count || linked[b.frame] || !requests[b.frame].count || !requests[b.frame].nodes ||
            (b.target_names&&(!b.target_groups||!b.target_loads)) ||
            (b.baseline_names&&!b.baseline_groups) || (b.link_count&&!b.links) ||
            (b.delta_count&&!b.deltas) || !b.resource_axes ||
            (b.link_count&&(!b.comparison_rows||!b.comparison_deltas||!b.comparison_order)) ||
            b.resource_count>SIZE_MAX/3 ||
            (b.resource_count&&(!b.resource_links||!b.resource_differences||!measurement->resources))) return 2;
        for(size_t i=0;i<b.resource_count;++i) {
            for(size_t side=0;side<2;++side) {
                const auto slot=b.resource_links[i*3+side];
                if(slot<-1 || (slot>=0 && static_cast<uint64_t>(slot)>=measurement->resources->aggregate_slots)) return 2;
            }
            if(b.resource_links[i*3+2]<0||b.resource_links[i*3+2]>1) return 2;
        }
        linked[b.frame]=true;
        const auto* running=requests[b.frame].nodes[0].running;
        if ((running && (!running->functions || b.delta_count!=running->functions->name_count)) ||
            (!running && b.delta_count)) return 2;
        for (size_t i=0;i<4;++i)
            if (b.resource_axes[i]<-1 || (b.resource_axes[i]>=0 &&
                (!measurement->resources || static_cast<size_t>(b.resource_axes[i])>=measurement->resources->axis_count))) return 2;
        for (size_t i=0;i<b.link_count;++i) {
            const auto* row=b.links+i*4;
            if (row[0]<-1 || row[1]<-1 || row[2]<-1 || row[3]<0 || row[3]>1 ||
                (row[0]>=0 && static_cast<size_t>(row[0])>=b.delta_count) ||
                (row[1]>=0 && static_cast<size_t>(row[1])>=b.target_names) ||
                (row[2]>=0 && static_cast<size_t>(row[2])>=b.baseline_names)) return 2;
        }
    }
    const auto status=perfsage_measure_analysis_scopes(measurement);
    if (status) return status;
    std::vector<PerfsageFrameRequest> prepared;
    if (count) prepared.assign(requests,requests+count);
    std::vector<std::vector<PerfsageFrameNode>> nodes(binding_count);
    std::vector<PerfsageRunningScope> running(binding_count);
    std::vector<PerfsageFunctionScope> functions(binding_count);
    std::vector<std::vector<PerfsageFrameAux>> auxiliary_scopes(binding_count);
    std::vector<std::vector<std::array<double,7>>> runnable(binding_count);
    std::vector<std::vector<double>> deltas(binding_count);
    std::vector<std::vector<int64_t>> loads(binding_count),candidates(binding_count),interrupt_deltas(binding_count);
    for (size_t k=0;k<binding_count;++k) {
        const auto& b=bindings[k];const auto& original=requests[b.frame];
        constexpr size_t axes[4]={0,2,1,3};
        for(size_t i=0;i<b.link_count;++i) {
            const auto* link=b.links+i*4;
            const auto* target=link[1]>=0?b.target_groups+link[1]*6:nullptr;
            const auto* baseline=link[2]>=0?b.baseline_groups+link[2]*6:nullptr;
            for(size_t axis=0;axis<4;++axis) {
                b.comparison_rows[i*8+axis]=target?target[axes[axis]]:0;
                b.comparison_rows[i*8+4+axis]=baseline?baseline[axes[axis]]:0;
            }
        }
        if(b.link_count>static_cast<size_t>(std::numeric_limits<int64_t>::max())) return 2;
        const int64_t range[2]={0,static_cast<int64_t>(b.link_count)};
        if(perfsage_pair_measurement_deltas(b.comparison_rows,b.link_count,range,1,
                b.comparison_deltas,b.comparison_order)) return 2;
        for(size_t i=0;i<b.resource_count;++i) {
            const auto target_slot=b.resource_links[i*3],base_slot=b.resource_links[i*3+1];
            const auto target=target_slot>=0?measurement->resources->aggregate_totals[target_slot]:0;
            const auto baseline=base_slot>=0?measurement->resources->aggregate_totals[base_slot]:0;
            const auto low=std::numeric_limits<int64_t>::min(),high=std::numeric_limits<int64_t>::max();
            if((baseline>0&&target<low+baseline)||(baseline<0&&target>high+baseline)) return 2;
            b.resource_differences[i]=target-baseline;
            if(b.resource_links[i*3+2]) interrupt_deltas[k].push_back(b.resource_differences[i]);
        }
        nodes[k].assign(original.nodes,original.nodes+original.count);
        auto& root=nodes[k][0];
        auxiliary_scopes[k].resize(nodes[k].size());runnable[k].resize(nodes[k].size());
        for (size_t node=0;node<nodes[k].size();++node) {
            auto& current=nodes[k][node];
            if (!current.auxiliary || (node!=0 && current.independent!=1)) continue;
            auxiliary_scopes[k][node]=*current.auxiliary;
            if (!current.auxiliary->runnable) return 2;
            std::copy_n(current.auxiliary->runnable,7,runnable[k][node].begin());
            const auto median=[&](int64_t axis,double& value) {
                if (axis<0) return false;
                const auto* resource=measurement->resources;
                const auto a=resource->indices[axis*2],b_index=resource->indices[axis*2+1];
                if (a<0 || b_index<0) return false;
                if (static_cast<size_t>(a)>=resource->value_count || static_cast<size_t>(b_index)>=resource->value_count) return false;
                value=a==b_index?resource->values[a]:(resource->values[a]+resource->values[b_index])/2;
                return true;
            };
            for (size_t kind=0;kind<2;++kind) {
                double target=0,baseline=0;
                const bool known=median(b.resource_axes[kind*2],target)&&median(b.resource_axes[kind*2+1],baseline);
                const size_t flag=kind==0?5:3;
                runnable[k][node][flag]=known?1:0;runnable[k][node][flag+1]=known?target-baseline:0;
            }
            auxiliary_scopes[k][node].runnable=runnable[k][node].data();
            current.auxiliary=&auxiliary_scopes[k][node];
        }
        prepared[b.frame].nodes=nodes[k].data();
        if (!root.running) continue;
        running[k]=*root.running;functions[k]=*running[k].functions;
        running[k].interrupt_deltas=interrupt_deltas[k].data();
        running[k].interrupt_delta_count=interrupt_deltas[k].size();
        deltas[k].assign(b.delta_count*2,0);loads[k].assign(b.delta_count*6,0);
        auto& rows=candidates[k];rows.reserve(b.link_count*3);
        std::vector<bool> seen(b.delta_count,false);
        for (size_t i=0;i<b.link_count;++i) {
            const auto* link=b.links+i*4;
            const auto* t=link[1]>=0?b.target_groups+link[1]*6:nullptr;
            const auto* base=link[2]>=0?b.baseline_groups+link[2]*6:nullptr;
            const int64_t amount=(t?t[3]:0)-(base?base[3]:0);
            const int64_t calls=(t?t[0]:0)-(base?base[0]:0);
            if (amount>9007199254740991LL || amount<-9007199254740991LL ||
                calls>9007199254740991LL || calls<-9007199254740991LL) return 2;
            rows.insert(rows.end(),{link[0],amount,link[3]});
            if (link[0]<0) continue;
            const auto name=static_cast<size_t>(link[0]);
            if (seen[name] || link[1]<0) return 2;
            seen[name]=true;deltas[k][name*2]=static_cast<double>(amount);
            deltas[k][name*2+1]=static_cast<double>(calls);
            std::copy_n(b.target_loads+link[1]*6,6,loads[k].data()+name*6);
        }
        if (std::find(seen.begin(),seen.end(),false)!=seen.end()) return 2;
        functions[k].deltas=deltas[k].data();functions[k].measured_loads=loads[k].data();
        functions[k].abi_version=3;
        running[k].functions=&functions[k];root.running=&running[k];
        root.pair_functions=rows.data();root.pair_function_count=b.link_count;
    }
    // Existing engine owns traversal, shared mechanisms and result lifetime.
    // No projection or callback is invoked between measurement and analysis.
    void* result=nullptr;
    const auto code=perfsage_analyze_frames(prepared.data(),count,&result);
    if (code) return code;
    for (size_t k=0;k<binding_count;++k)
        if (!deltas[k].empty()) std::copy(deltas[k].begin(),deltas[k].end(),bindings[k].deltas);
    *handle=result;return 0;
} catch (...) {return 4;}
