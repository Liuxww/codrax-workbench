#pragma once
#include "kernel_api.h"

PERFSAGE_KERNEL int perfsage_sleep_aggregate(const int64_t*,size_t,const int64_t*,size_t,
    const int64_t*,size_t,void**);

// Immutable numeric registration, owned by one materialized fact generation.
// Function columns: start,end,node,parent,identity,name,work,marker_complete.
// work: 0 non-stack marker, 1 ordinary work, 2 transport/frame envelope wrapper.
// Preserve this code in query packets for the shared function measurement kernel.
// Scheduler columns: start,end,state (five states; exited is omitted by adapter).
PERFSAGE_KERNEL int perfsage_trace_thread_register(const int64_t*,size_t,
    const int64_t*,size_t,void**);
PERFSAGE_KERNEL int perfsage_trace_thread_from_source(const int64_t*,size_t,const void*,size_t,void**);
PERFSAGE_KERNEL void perfsage_trace_thread_free(void*);
PERFSAGE_KERNEL int perfsage_trace_context_abi();
// Synchronous strided mmap reduction, preserving per-chunk ascending TID and
// event-kind order. Output 0: tid,min timestamp,min line at that timestamp;
// output 1: kind offset,first original position. kind_offset==stride disables it.
PERFSAGE_KERNEL int perfsage_compact_metadata_abi();
PERFSAGE_KERNEL int perfsage_compact_metadata(const void*,size_t,size_t,size_t,size_t,size_t,size_t,void**);
// One call selects functions, clips them, measures five states and builds the
// downstream decision packet. Results own their buffers independently of context.
// Scope columns: start,end,need_competitors. Optional source shares registered
// Running axes; target Runnable ranges are derived by the native context.
PERFSAGE_KERNEL int perfsage_source_scope_query(const void*,const void*,int64_t,
    const int64_t*,size_t,void**);
// Views: 0 totals[6], 1 source keys[2], 2 function packet[9],
// 3 function states[6], 4 running intervals[query,start,end], 5 local names[query,global name],
// 6 competing contributions[thread position,kind,query,Running amount].
PERFSAGE_KERNEL int perfsage_trace_result_view(const void*,int64_t,const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_trace_result_free(void*);

// Source-session fact module. Registration shares immutable thread indexes;
// closing their adapter handles does not invalidate the session. Query results
// own all numeric columns, independently of the session. Batch publication is
// atomic: one invalid request leaves every output pointer null.
struct PerfsageSourceQuery {
    size_t thread;
    const void* running_source;
    int64_t excluded;
    const int64_t* scopes;size_t count;
};
PERFSAGE_KERNEL int perfsage_query_session_abi();
PERFSAGE_KERNEL int perfsage_query_session_open(const void* const*,size_t,void**);
PERFSAGE_KERNEL void perfsage_query_session_free(void*);
PERFSAGE_KERNEL int perfsage_query_session_execute(const void*,
    const PerfsageSourceQuery*,size_t,void**);

// Wake columns: wakee,wait_start,timestamp,waker,source_line,source_index.
// One source registration borrows five-state packed axes synchronously and
// owns its validated numeric indexes. No per-thread empty function contexts.
PERFSAGE_KERNEL int perfsage_wait_graph_source_abi();
PERFSAGE_KERNEL int perfsage_wait_graph_from_source(const void*,const int64_t*,size_t,void**);
PERFSAGE_KERNEL void perfsage_wait_graph_free(void*);
// Frontier columns: tid,start,end,depth; seen columns: tid,start,end.
// Output views: nodes[9], edges[6], frontier[4], truncated[1].
PERFSAGE_KERNEL int perfsage_wait_graph_query(const void*,const int64_t*,size_t,
    const int64_t*,size_t,size_t,int64_t,int64_t,int64_t,void**);
// Edge columns: waker,wakee,start,end,depth,is_sleep. Output ranking[8], spans[3].
PERFSAGE_KERNEL int perfsage_wait_rank(const int64_t*,size_t,int64_t,void**);
// A Sleep source borrows its immutable wait graph; the caller keeps that graph
// alive until source_free. Episodes: tid,original state position,start,end.
// Flags: original wake position,is_sleep. No Python delivery callbacks.
PERFSAGE_KERNEL int perfsage_sleep_source_abi();
PERFSAGE_KERNEL int perfsage_sleep_source_create(const void*,const int64_t*,size_t,
    const int64_t*,size_t,void**);
PERFSAGE_KERNEL void perfsage_sleep_source_free(void*);
PERFSAGE_KERNEL int perfsage_sleep_source_plan(const void*,int64_t,int64_t,int64_t,
    const int64_t*,size_t,const int64_t*,size_t,int64_t,int64_t,int64_t,int64_t,int64_t,void**);
// ABI 2 node=-1 metadata columns: nodes(6), remaining budget(1),
// fact requests(node,tid,start,end,profile: 0..4 states,5 all), node ranges(first,count).
// segment=-1: aggregate(kind 0) or extras(kind 1).
// Otherwise: segment graph(kind 0) or rank(kind 1). Views borrow plan buffers.
PERFSAGE_KERNEL int perfsage_sleep_source_view(const void*,int64_t,int64_t,int64_t,int64_t,
    const int64_t**,size_t*);
PERFSAGE_KERNEL void perfsage_sleep_source_plan_free(void*);
// Register immutable investigation inputs once per fact generation. The session
// owns the thread map and shares query indexes; sleep/Running sources are borrowed
// until session_free. Map: tid,query position (-1 state-only),Running position.
PERFSAGE_KERNEL int perfsage_investigation_source_abi();
PERFSAGE_KERNEL int perfsage_investigation_source_open(const void*,const void*,const void*,
    const int64_t*,size_t,void**);
PERFSAGE_KERNEL void perfsage_investigation_source_free(void*);
// Full source investigation: per-call input contains only scope and budget.
// No callback enters Python; each execution owns its independent result columns.
struct PerfsageSleepExecution {
    const void* source_session;
    int64_t tid,start,end;
    const int64_t* scopes;size_t scope_count;
    const int64_t* ancestry;size_t ancestry_count;
    int64_t depth,budget,minimum,graph_depth,graph_nodes;
};
PERFSAGE_KERNEL int perfsage_sleep_execution_abi();
PERFSAGE_KERNEL int perfsage_sleep_source_execute(const PerfsageSleepExecution*,void**);
// Continuation ABI 1. A graph state is a compact snapshot of one exact
// (tid,start,end) wait-graph query. Node, edge and frontier rows use the same
// widths as perfsage_wait_graph_query. The source snapshot is bound by the
// caller's query identity; no Trace or process pointer is persisted here.
struct PerfsageWaitGraphState {
    int64_t tid,start,end;
    const int64_t* nodes;size_t node_count;       // width 9
    const int64_t* edges;size_t edge_count;       // width 6; source index included
    const int64_t* frontier;size_t frontier_count;// width 4
    const int64_t* ranking;size_t ranking_count;  // width 8
    const int64_t* contribution_spans;size_t contribution_span_count; // width 3
    int64_t truncated;
};
PERFSAGE_KERNEL int perfsage_sleep_continuation_abi();
// Preserves SleepExecution ABI 2 and resumes only saved graph frontiers. The
// additional graph-node allowance is shared by all resumed/new graph segments
// in this execution; already visited nodes are never charged again.
PERFSAGE_KERNEL int perfsage_sleep_source_continue(const PerfsageSleepExecution*,
    const PerfsageWaitGraphState*,size_t,int64_t,void**);
// Plan metadata columns 4: tid,session position. Column 5: fact group,local
// position, in original request order. take_fact transfers one owned result;
// unclaimed results are reclaimed by the existing plan_free.
PERFSAGE_KERNEL int perfsage_sleep_source_take_fact(void*,size_t,void**);
// Caller rows: code,start,end,fallback,has_endpoints,state_rejected,is_io.
PERFSAGE_KERNEL int perfsage_d_wait_scope(const int64_t*,size_t,const int64_t*,size_t,void**);

// Internal display-only selection over the already registered immutable interval
// index. Stops at limit, without measuring functions or creating query packets.
#include <vector>
#include <array>
#include <functional>
namespace perfsage {
struct DWaitRoot {
    std::vector<std::array<int64_t,3>> episodes; // state row, start, end
    const std::vector<unsigned char>& d_wakes;
};
int execute_d_wait(const PerfsageSleepExecution*,const DWaitRoot&,
    const PerfsageWaitGraphState*,size_t,int64_t,void**);
std::vector<int64_t> trace_preview_calls(const void*,int64_t,int64_t,size_t,const uint32_t*);
// C++-only synchronous lookup. The owner outlives the session and its copies;
// only threads requested by a query are registered. Free with query_session_free.
void* trace_query_session_lazy(const std::vector<int64_t>&,
    std::function<void*(int64_t)>);
}
