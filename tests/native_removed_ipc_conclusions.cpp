#include "scenario_investigation.h"
#include "supplementary_work.h"
#include <cassert>

int main() {
    // The legacy endpoint/IPC eligibility ABI remains accepted, but produces
    // no IPC delivery result. Ordinary function work must still be measured.
    const int64_t functions[]{0,0,100,1,1,1};
    const int64_t states[]{0,0,0,50,0,2,50,100};
    const int64_t rules[]{1},endpoints[]{0,100};
    PerfsageSupplementaryScope work{2,0,100,1,functions,1,states,2,rules,1,endpoints,1};
    void* result=nullptr;
    assert(perfsage_analyze_supplementary_work(&work,&result)==0);
    const int64_t* columns[4]{};size_t sizes[4]{};
    assert(perfsage_supplementary_columns(result,columns,sizes)==0);
    assert(sizes[0]==3&&columns[0][0]==0&&columns[0][1]==50);
    perfsage_supplementary_free(result);
    work.rule_count=0;
    assert(perfsage_analyze_supplementary_work(&work,&result)==0);
    assert(perfsage_supplementary_columns(result,columns,sizes)==0);
    for(auto size:sizes)assert(size==0);
    perfsage_supplementary_free(result);

    const int64_t record[]{1,1,1,0,10,20,80,100,1,0};
    const int64_t links[]{0,0,100};
    const int64_t worker[]{0,0,20,40,0,1,40,60,0,3,60,70,0,4,70,80};
    const double priority[]{1,120,1,130,1,1};
    PerfsageScenarioScope ipc{2,0,100,1,record,1,links,1,worker,4,priority};
    assert(perfsage_analyze_scenarios(&ipc,&result)==0);
    assert(perfsage_scenario_columns(result,columns,sizes)==0);
    for(auto size:sizes)assert(size==0);
    perfsage_scenario_free(result);
}
