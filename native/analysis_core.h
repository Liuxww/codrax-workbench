#pragma once
#include "kernel_api.h"
#include <vector>

// One complete function-evidence scope. All columns are borrowed for this call;
// no file names, HTTP objects, Python dictionaries or Trace ownership enter here.
// Calls: start,end,running,node,parent,call_identity,name,kind,eligible (9 columns).
// eligible describes valid marker endpoints, never scheduler-state coverage.
// Name and identity codes preserve equality; lexical ranks preserve Unicode order.
struct PerfsageFunctionScope {
    uint64_t abi_version;
    const int64_t* calls;
    size_t call_count;
    const int64_t* scheduler;
    size_t scheduler_count;
    const int64_t* name_ranks;
    const double* deltas; // exclusive Running and call delta per name
    size_t name_count;
    int64_t paired;
    int64_t duration;
    double minimum_ms;
    double minimum_ratio;
    // ABI 2: separate scheduler axes; null for ABI 1 compatibility.
    const int64_t* call_threads;
    const int64_t* scheduler_threads;
    // ABI 3: already measured immutable groups, six columns per name.
    const int64_t* measured_loads;
};
PERFSAGE_KERNEL int perfsage_multithread_function_abi();
PERFSAGE_KERNEL int perfsage_function_scope_abi();
// Call column 7: 0 marker, 1 work, 2 Binder transport wrapper.
PERFSAGE_KERNEL int perfsage_function_wrapper_abi();
struct PerfsageFunctionResult {
    int64_t* groups; // calls,exclusive Running/wall,inclusive Running/wall,leaf calls
    int64_t* order; // populated name codes; unused tail is -1
    int64_t* selection; // selected ordered position, supported, detail count, positions
};
PERFSAGE_KERNEL int perfsage_analyze_function_scope(
    const PerfsageFunctionScope*, PerfsageFunctionResult*);

// Raw measurement, not a verdict: all-row calls/wall/Running plus eligible
// exclusive Running/wall and eligible call count per name. Includes markers
// in inclusive accounting; excludes markers and Binder wrappers from exclusive work.
struct PerfsageFunctionMeasurement {
    const PerfsageFunctionScope* scope;
    int64_t* groups; // six columns per name
    int64_t* loads; // complete eligible load groups, six columns per name
};
PERFSAGE_KERNEL int perfsage_function_measurement_abi();
struct PerfsageResourceMeasurement {
    const double* values;
    const int64_t* weights;size_t value_count;
    const int64_t* axes;size_t axis_count;
    int64_t* indices;
    const int64_t* aggregate_rows;size_t aggregate_count; // slot,a,b,operation
    int64_t* aggregate_totals;size_t aggregate_slots;
};
PERFSAGE_KERNEL int perfsage_analysis_measurement_abi();
struct PerfsageAnalysisMeasurement {
    const PerfsageFunctionMeasurement* functions;size_t function_count;
    const PerfsageResourceMeasurement* resources;
};
PERFSAGE_KERNEL int perfsage_frequency_summaries(const double*,const int64_t*,size_t,const int64_t*,size_t,int64_t*);
PERFSAGE_KERNEL int perfsage_measure_analysis_scopes(const PerfsageAnalysisMeasurement*);

namespace perfsage {
// Internal C++ measurement extensions. Existing C ABI and grouped accounting
// stay unchanged. Calls are aligned to input rows; {-1,-1} means ineligible.
struct FunctionCompute;
int measure_function_calls(const PerfsageFunctionMeasurement&,std::vector<int64_t>*,FunctionCompute&);
int project_exclusive_calls(const int64_t*,const int64_t*,size_t,const int64_t*,
    const int64_t*,const int64_t*,const int64_t*,size_t,const int64_t*,size_t,
    int64_t*,int64_t*,FunctionCompute* = nullptr);
}

struct PerfsageRunningScope {
    uint64_t abi_version;
    const PerfsageFunctionScope* functions;
    const int64_t* runs;
    const int64_t* run_cpus;
    size_t run_count;
    const int64_t* frequencies;
    const int64_t* frequency_cpus;
    const double* frequency_values;
    size_t frequency_count;
    double reference_frequency; // zero denotes absent evidence
    const int64_t* interrupts;
    size_t interrupt_count;
    const int64_t* interrupt_deltas;
    size_t interrupt_delta_count;
    int64_t observed_duration;
    int64_t observed_running;
    int64_t threshold_known;
    double threshold_ms;
    int64_t blocker_scope;
    double blocker_ratio;
};
struct PerfsageRunningResult {
    PerfsageFunctionResult* functions;
    int64_t* integers; // branch,interrupt index,total,covered,impact,estimate,threshold,status
    double* ratios; // coverage,supply ratio (-1 if absent)
};
PERFSAGE_KERNEL int perfsage_analyze_running_scope(
    const PerfsageRunningScope*, PerfsageRunningResult*);

namespace perfsage {
  struct FrameSupplyMeasurement {
      int64_t running=0,covered=0,compute=0,frequency=0,limit=0,ramp=0,cluster=0;
  };
  // Sum measured CPU work, retaining parallel participants. This is never a
  // wall-clock counterfactual or a deadline-crossing proof.
  FrameSupplyMeasurement sum_frame_supply(const std::vector<FrameSupplyMeasurement>&);
// Independent of function/interrupt precedence: 0 unavailable, 1 rank by
// admitted estimated impact, 2 additionally crosses the frame deadline.
// The caller supplies the shared scope impact threshold (frame 10%, startup 10ms).
int running_supply_output_rule(const PerfsageRunningScope&,const PerfsageRunningResult&,int64_t impact_minimum);
// Native-only shared Running choice. Mechanism codes match frame verdicts;
// equal impacts retain the legacy branch's first candidate.
struct RunningWitness {
    int64_t mechanism=-1,impact=0;
    bool supported=false;
    int supply_rule=0;
};
RunningWitness select_running_witness(const PerfsageRunningScope&,const PerfsageRunningResult&,
    int64_t impact_minimum,const int64_t* excluded);
}

// Each bounded raw-pair decision is synchronous and independent. Candidate
// rows: state code, local candidate index, target measure, baseline bound. No published verdict
// enters the kernel. Witnesses are indexed by state; final order indexes only
// accepted witnesses in investigation order.
struct PerfsagePairRequest {
    const int64_t* states; // target five states, baseline five states
    int64_t target,baseline,threshold;
    const int64_t* flags; // excluded,ambiguous,target coverage,baseline coverage
    const int64_t* candidates;size_t candidate_count;
    int64_t* plan; // status,count,ordered states[5],selected states[5]
    int64_t* witnesses; // five rows: candidate index,clipped amount,accepted
    int64_t* final; // status,explained,unexplained,count,accepted order[5]
    int64_t* candidate_amounts; // max(0,target measure-baseline bound), original row order
};
PERFSAGE_KERNEL int perfsage_pair_decision_abi();
PERFSAGE_KERNEL int perfsage_decide_pairs(const PerfsagePairRequest*,size_t);
// Sleep flags: Java lock, blocker facts, episodes, lock impact, blocker impact,
// joint frame, blocker tid. Output: branch, cycle/depth gate.
PERFSAGE_KERNEL int perfsage_sleep_investigation_plan(const int64_t*,const int64_t*,size_t,int64_t,int64_t*);
// Priority flags: waiting known, blocker known, same semantics, direction,
// nested already inversion. Output: projection branch, lower, Runnable dominant, diagnostic code.
PERFSAGE_KERNEL int perfsage_blocker_priority(const int64_t*,int64_t,double,double,const int64_t*,int64_t*);
// Select a temporal leaf and Binder parent from the already encoded call tree.
PERFSAGE_KERNEL int perfsage_blocked_leaves_many(const int64_t*,size_t,const int64_t*,size_t,
    const int64_t*,const int64_t*,const int64_t*,size_t,int64_t*);
// Low-coverage names are investigative clues, never quantified attribution.
// Output: family (0 means none), exclusive covered Running, unexplained Running.
// Running clue family: 1 media,2 graphics API,3 buffer,4 image,5 audio,
// 6 generic marker (never aggregate root),7 texture upload CPU Running.
PERFSAGE_KERNEL int perfsage_sparse_running_clue(const int64_t*,size_t,int64_t,int64_t,
    int64_t,const char*,size_t,int64_t*);
// One explicit mechanism over all exclusive leaves. Output: family, amount,
// member count, representative, then member indices; capacity 4 + leaf count.
PERFSAGE_KERNEL int perfsage_running_mechanism(const int64_t*,const char* const*,
    const size_t*,size_t,int64_t,int64_t,int64_t*);
// Mechanism role and process-level business context; never a causal verdict.
PERFSAGE_KERNEL int perfsage_thread_business(const char*,size_t,const char*,size_t,int64_t,int64_t*);
// Batch lock-marker decoding. Fourteen int64 columns per input, same order:
// kind (0 none,1 ART,2 monitor), explicit valid Linux TID or 0, then six
// UTF-8 byte offset/length pairs: lock name, explicit owner, reported owner
// name, reported numeric identity, wait location, blocking caller.
// Reported monitor identity requires producer-version mapping before TID use.
PERFSAGE_KERNEL int perfsage_lock_markers(const char* const*,const size_t*,size_t,int64_t*);
