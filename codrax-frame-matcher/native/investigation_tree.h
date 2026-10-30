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
struct PerfsageInvestigationRequest {
    const PerfsageInvestigationNode* nodes;size_t node_count;
    const int64_t* edges;size_t edge_count;
    PerfsageInvestigationOutput* outputs;
    int64_t* order;size_t* order_count;
};
// Each request owns an independent dependency graph and budget. Per-request
// status allows unsupported siblings to use the reference path without
// repeating successful computations. Borrowed outputs live until batch free.
PERFSAGE_KERNEL int perfsage_investigation_batch_abi();
PERFSAGE_KERNEL int perfsage_analyze_investigations(const PerfsageInvestigationRequest*,size_t,int*,void**);
PERFSAGE_KERNEL void perfsage_investigations_free(void*);
