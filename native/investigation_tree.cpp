#include "investigation_tree.h"
#include <array>
#include <memory>
#include <vector>
#include <set>
#include <algorithm>
#include <limits>
#include <unordered_map>
namespace {
struct Result {
    std::vector<void*> mechanisms,work,scenarios;
    ~Result() {
        for (auto* p:mechanisms) perfsage_mechanism_result_free(p);
        for (auto* p:work) perfsage_supplementary_free(p);
        for (auto* p:scenarios) perfsage_scenario_free(p);
    }
};
}
static int analyze_tree(const PerfsageInvestigationNode* nodes,size_t count,
    const int64_t* edges,size_t edge_count,PerfsageInvestigationOutput* outputs,
    int64_t* order,size_t* order_count,void** handle) try {
    if (!nodes || !count || !outputs || !order || !order_count || !handle ||
        (edge_count&&!edges) || edge_count>std::numeric_limits<size_t>::max()/6) return 2;
    *handle=nullptr;*order_count=0;
    std::vector<std::vector<std::array<int64_t,6>>> children(count);
    for (size_t i=0;i<edge_count;++i) {
        std::array<int64_t,6> row;std::copy(edges+i*6,edges+(i+1)*6,row.begin());
        if (row[0]<0 || row[1]<0 || static_cast<size_t>(row[0])>=count || static_cast<size_t>(row[1])>=count ||
            row[2]<0 || row[2]>1 || row[4]<0 || row[5]<0 || row[5]>9007199254740991LL) return 2;
        children[row[0]].push_back(row);
    }
    for (size_t i=0;i<count;++i) {
        const auto& node=nodes[i];
        if (node.minimum<1 || node.maximum<0 || node.maximum>8 || node.guard<0 || node.guard>2 ||
            node.start<-9007199254740991LL || node.end>9007199254740991LL) return 2;
        auto& output=outputs[i];output.active=0;
        for (size_t k=0;k<9;++k) {output.mechanisms[k]=nullptr;output.mechanism_sizes[k]=0;}
        for (size_t k=0;k<4;++k) {
            output.work[k]=nullptr;output.work_sizes[k]=0;output.scenarios[k]=nullptr;output.scenario_sizes[k]=0;
        }
    }
    auto result=std::make_unique<Result>();result->mechanisms.resize(count,nullptr);
    result->work.resize(count,nullptr);result->scenarios.resize(count,nullptr);
    // Only identical borrowed scope objects may share numeric results. Node
    // traversal, depth gates and postorder remain independent. A cached
    // handle has exactly one owning vector entry, preventing double free.
    std::unordered_map<const PerfsageMechanismScope*,void*> mechanisms;
    std::unordered_map<const PerfsageSupplementaryScope*,void*> work;
    std::unordered_map<const PerfsageScenarioScope*,void*> scenarios;
    std::vector<unsigned char> visited(count,0);
    std::vector<std::pair<size_t,bool>> stack{{0,false}};
    while (!stack.empty()) {
        const auto [index,exit]=stack.back();stack.pop_back();
        if (exit) {visited[index]=2;order[(*order_count)++]=static_cast<int64_t>(index);continue;}
        if (visited[index]==2) continue;
        // Cyclic legacy payloads have no safe replacement semantics; preserve
        // the existing oracle instead of inventing a new depth/cycle verdict.
        if (visited[index]==1) return 2;
        visited[index]=1;outputs[index].active=1;const auto& node=nodes[index];auto& output=outputs[index];
        std::set<int64_t> workers;
        if (!node.guard) {
            if (node.mechanisms) {
                auto found=mechanisms.find(node.mechanisms);
                if (found==mechanisms.end()) {
                    const auto status=perfsage_analyze_frame_mechanisms(node.mechanisms,&result->mechanisms[index]);if (status) return status;
                    found=mechanisms.emplace(node.mechanisms,result->mechanisms[index]).first;
                }
                if (perfsage_mechanism_result_columns(found->second,output.mechanisms,output.mechanism_sizes)) return 2;
            }
            if (node.work) {
                auto found=work.find(node.work);
                if (found==work.end()) {
                    const auto status=perfsage_analyze_supplementary_work(node.work,&result->work[index]);if (status) return status;
                    found=work.emplace(node.work,result->work[index]).first;
                }
                if (perfsage_supplementary_columns(found->second,output.work,output.work_sizes)) return 2;
            }
            if (node.scenarios) {
                auto found=scenarios.find(node.scenarios);
                if (found==scenarios.end()) {
                    const auto status=perfsage_analyze_scenarios(node.scenarios,&result->scenarios[index]);if (status) return status;
                    found=scenarios.emplace(node.scenarios,result->scenarios[index]).first;
                }
                if (perfsage_scenario_columns(found->second,output.scenarios,output.scenario_sizes)) return 2;
                for (size_t k=0;k<output.scenario_sizes[3];++k) workers.insert(output.scenarios[3][k]);
            }
        }
        stack.emplace_back(index,true);
        if (node.guard) continue;
        for (auto it=children[index].rbegin();it!=children[index].rend();++it) {
            const auto& edge=*it;
            const bool active=edge[2]==0?workers.count(edge[3])!=0:
                node.depth<node.maximum && edge[4]<8 && edge[5]>=node.minimum;
            if (!active) continue;
            const auto child=static_cast<size_t>(edge[1]);
            if (nodes[child].depth!=(edge[2]==0?0:node.depth+1)) return 2;
            stack.emplace_back(child,false);
        }
    }
    *handle=result.release();return 0;
} catch (...) {return 4;}
namespace {
struct BatchResult {
    std::vector<void*> trees;
    ~BatchResult() {for (auto* tree:trees) delete static_cast<Result*>(tree);}
};
}
PERFSAGE_KERNEL int perfsage_investigation_batch_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_analyze_investigations(const PerfsageInvestigationRequest* requests,
    size_t count,int* statuses,void** handle) try {
    if (!handle) return 2;
    *handle=nullptr;
    if ((count && (!requests || !statuses)) || count>std::numeric_limits<size_t>::max()/sizeof(PerfsageInvestigationRequest)) return 2;
    auto result=std::make_unique<BatchResult>();result->trees.resize(count,nullptr);
    for (size_t i=0;i<count;++i) {
        const auto& request=requests[i];
        statuses[i]=analyze_tree(request.nodes,request.node_count,request.edges,request.edge_count,
            request.outputs,request.order,request.order_count,&result->trees[i]);
    }
    *handle=result.release();return 0;
} catch (...) {return 4;}
PERFSAGE_KERNEL void perfsage_investigations_free(void* handle) {delete static_cast<BatchResult*>(handle);}
