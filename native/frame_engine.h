#pragma once
#include "analysis_core.h"
#include "mechanism_investigation.h"
#include "supplementary_work.h"
#include "scenario_investigation.h"
struct PerfsageFrameAux {
    const int64_t* java;size_t java_count; // metadata index,lexical caller,start,end
    const int64_t* segments;size_t segment_count; // start,end
    const int64_t* d_rows;size_t d_count;
    const int64_t* d_lexical;size_t d_names;
    const int64_t* io;size_t io_count; // group,request,weight,duration,file,start,end,pages known
    const double* runnable;
    const int64_t* blocker_states;
    double waiting_priority,blocker_priority;const int64_t* priority_flags;
    const double* target_priorities;size_t target_priority_count; // duration,known,priority
    const double* blocker_priorities;size_t blocker_priority_count;
    double low_minimum_ms,low_minimum_ratio;int64_t runnable_duration;
    const int64_t* diagnostic_functions;size_t diagnostic_function_count; // stack,complete flags
};
// Prepared attributed thread scopes, not published hypotheses. Input buffers
// are borrowed synchronously. Native traversal owns cycle/depth gates and
// returns a postorder for application-side text/source projection.
struct PerfsageFrameNode {
    uint64_t abi_version;
    const int64_t* states;size_t state_count,delta_count;
    int64_t paired,tid,waiting_tid,child,maximum,guard;
    const int64_t* wait_facts;
    const PerfsageRunningScope* running;
    PerfsageRunningResult* running_output;
    const PerfsageMechanismScope* mechanisms;
    const PerfsageFrameAux* auxiliary;
    int64_t independent;
    const char* const* names;const size_t* name_sizes;
    const PerfsageSupplementaryScope* supplementary;
    const PerfsageScenarioScope* scenarios;
    const int64_t* pair_functions;size_t pair_function_count; // name group,raw delta,incomplete marker
    int64_t pair_minimum;
    const int64_t* excluded_mechanisms; // 17 mechanism flags, identity supplied by adapter
};
struct PerfsageFrameOutput {
    int64_t* plans; // six (automatic + five forced) rows of four
    int64_t* wait_plan; // branch,cycle/depth
    int64_t active,running_complete;
    const int64_t* mechanism_columns[9];size_t mechanism_sizes[9];
    int64_t java_index,java_impact,runnable_branch;
    const int64_t* auxiliary_columns[5];size_t auxiliary_sizes[5];
    int64_t blocker_priority[4];
    int64_t component_choices[3],running_clue[3];
    const int64_t* supplementary_columns[4];size_t supplementary_sizes[4];
    const int64_t* scenario_columns[4];size_t scenario_sizes[4];
    const int64_t* pair_functions;size_t pair_function_size; // status (skip/incomplete/work),amount
    int64_t priority_choices[4]; // target row,blocker row,target duration,target minimum
    int64_t function_counts[2],known_state_total;
    int64_t verdicts[20]; // five states: mechanism,measured impact,supported,known
};
PERFSAGE_KERNEL int perfsage_frame_engine_abi();

struct PerfsageFrameRequest {
    const PerfsageFrameNode* nodes;size_t count;
    const int64_t* initial;size_t initial_count;
    PerfsageFrameOutput* output;
    int64_t* postorder;size_t* postorder_count;
};
// A bounded batch crosses the language boundary once. Each frame retains its
// own dependency ancestry, guards and output storage; no budget is shared.
PERFSAGE_KERNEL int perfsage_analyze_frames(const PerfsageFrameRequest*,size_t,void**);
namespace perfsage {
// Select from five numeric verdicts. A supported preferred state retains its
// place when it reaches the caller's floor; otherwise use the strongest witness.
int64_t select_dependency_state(const int64_t* verdicts,int64_t preferred,int64_t minimum);
// Native host only. -1 retains per-node frame admission; a nonnegative value
// supplies an explicit objective's absolute measured-impact floor. C ABI stays unchanged.
int analyze_frames_with_impact_threshold(const PerfsageFrameRequest*,size_t,int64_t,void**,
    int64_t wait_admission_minimum=-1);
}
PERFSAGE_KERNEL void perfsage_frames_result_free(void*);

// Raw paired measurement feeds the existing frame engine without a Python
// numerical round trip. Links: frame name,target group,baseline group,incomplete.
// Group buffers contain six raw measurement columns; loads retain eligible work.
struct PerfsageFrameMeasurementBinding {
    size_t frame;
    const int64_t* target_groups;const int64_t* target_loads;size_t target_names;
    const int64_t* baseline_groups;size_t baseline_names;
    const int64_t* links;size_t link_count;
    double* deltas;size_t delta_count;
    const int64_t* resource_axes; // target/base frequency,target/base max limit; -1 absent
    int64_t* comparison_rows; // link_count rows, target/base calls,Running,wall,exclusive Running
    int64_t* comparison_deltas; // link_count rows of four differences
    int64_t* comparison_order; // stable descending max(Running,wall) difference
    const int64_t* resource_links;size_t resource_count; // target/base slots,interrupt flag; -1 absent
    int64_t* resource_differences;
};
PERFSAGE_KERNEL int perfsage_measured_frames_abi();
PERFSAGE_KERNEL int perfsage_analyze_measured_frames(const PerfsageAnalysisMeasurement*,
    const PerfsageFrameRequest*,size_t,const PerfsageFrameMeasurementBinding*,size_t,void**);

struct PerfsagePairedFrameRequest {
    size_t frame,binding;
    PerfsagePairRequest* decision;
    const int64_t* excluded; // 17 flags: function,supply,lock,dependency,IO,priority,GC,scheduling,interrupt,
                            // priority inversion, seven ordered network mechanisms
    const PerfsageRunningScope* baseline_supply;
    PerfsageRunningResult* baseline_output;
    const int64_t* baseline_loads;
    int64_t* available;
    int64_t* candidate_rows;size_t candidate_capacity;size_t* candidate_count;
    int64_t* baseline_ready;
    int64_t* primary_mechanisms; // five state witness codes; -1 insufficient, -2 not investigated
};
PERFSAGE_KERNEL int perfsage_paired_frames_abi();
PERFSAGE_KERNEL int perfsage_analyze_paired_frames(const PerfsageAnalysisMeasurement*,
    const PerfsageFrameRequest*,size_t,const PerfsageFrameMeasurementBinding*,size_t,
    const PerfsagePairedFrameRequest*,size_t,void**);
