#pragma once
#include "mechanism_investigation.h"
#include "supplementary_work.h"
#include "scenario_investigation.h"
struct PerfsageInvestigationNode {
    const PerfsageMechanismScope* mechanisms;
    const PerfsageSupplementaryScope* work;
    const PerfsageScenarioScope* scenarios;
    int64_t start,end,depth,maximum,minimum,guard;
};
struct PerfsageInvestigationOutput {
    int64_t active;
    const int64_t* mechanisms[9];size_t mechanism_sizes[9];
    const int64_t* work[4];size_t work_sizes[4];
    const int64_t* scenarios[4];size_t scenario_sizes[4];
};
// Edge: parent,child,kind (0 proved scenario / 1 wake dependency),
// scenario record index, original ordinal, attributed contribution.
// Native controls traversal; the application receives only a postorder for
// source/label projection, not a request to recursively decide dependencies.
PERFSAGE_KERNEL int perfsage_analyze_investigation_tree(const PerfsageInvestigationNode*,size_t,
    const int64_t*,size_t,PerfsageInvestigationOutput*,int64_t*,size_t*,void**);
PERFSAGE_KERNEL void perfsage_investigation_tree_free(void*);
