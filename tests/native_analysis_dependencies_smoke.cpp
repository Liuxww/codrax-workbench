#include "analysis_dependencies.h"
#include "fact_store.h"
#include "state_source.h"
#include "state_queries.h"
#include "unit_buffer_dependencies.h"

#include <array>
#include <algorithm>
#include <map>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

extern "C" void perfsage_running_source_free(void*);

namespace {
using I=std::int64_t;
using perfsage::facts::Store;
using perfsage::facts::Value;
using perfsage::unit::BufferDependencyIndex;
using perfsage::unit::ControlView;
using perfsage::analysis::DependencyBudget;
using perfsage::analysis::DependencyNodeFacts;
using perfsage::analysis::DependencyRequest;
using perfsage::analysis::DependencyResult;
using perfsage::analysis::PreparedDependencyFrame;

struct FrameMemory {
    std::array<I,10> states{};
    std::array<I,24> plans{};
    std::array<I,2> wait_plan{};
    std::array<I,17> excluded{};
    PerfsageFrameOutput output{};
};

PreparedDependencyFrame prepare_frame(const std::array<I,5>& states,I tid) {
    auto memory=std::make_shared<FrameMemory>();
    for(std::size_t i=0;i<5;++i){memory->states[i*2]=I(i);memory->states[i*2+1]=states[i];}
    memory->output.plans=memory->plans.data();memory->output.wait_plan=memory->wait_plan.data();
    PreparedDependencyFrame prepared;prepared.lifetime=memory;prepared.output=memory->output;
    prepared.node.abi_version=1;prepared.node.states=memory->states.data();prepared.node.state_count=5;
    prepared.node.tid=tid;prepared.node.waiting_tid=tid;prepared.node.child=-1;prepared.node.maximum=8;
    prepared.node.excluded_mechanisms=memory->excluded.data();
    prepared.facts.evidence_available=true;prepared.facts.thread_id=tid;
    prepared.facts.start_ns=0;prepared.facts.end_ns=1000000;
    prepared.facts.states_ns=states;prepared.facts.frame_states_ns=states;
    prepared.facts.unknown_ns=0;
    prepared.project=[tid](const DependencyNodeFacts& facts,const PerfsageFrameOutput& output){
        Value::Array child_states;for(const auto amount:facts.frame_states_ns)child_states.emplace_back(amount);
        return Value(Value::Object{{"thread_id",tid},{"frame_states_ns",std::move(child_states)},
            {"unknown_ns",facts.unknown_ns},{"scope_count",I(facts.scopes.size())},
            {"frame_branch",output.plans?output.plans[0]:-1},{"status","analyzed"}});
    };
    return prepared;
}

Store base_store(bool child_sleeps=false) {
    constexpr I end=1000000;
    Store store;
    store.states[1]={{0,end,10,11,0,3}};
    store.states[2]={{0,end,20,21,0,child_sleeps?3:1}};
    store.wakes[1].push_back({end,2,1,0,9,12,3,1,false});
    store.names[1]="app.main";store.names[2]="RenderThread";
    store.processes[1]=50;store.processes[2]=50;
    store.functions[1].push_back({0,end,1,2,1,-1,50,-1,"Choreographer#doFrame 7",{},false,true});
    store.functions[1].push_back({200000,600000,3,4,1,-1,50,0,"postAndWait",{},false,true});
    store.functions[2].push_back({0,end,5,6,2,-1,50,-1,"syncAndDrawFrame 7",{},false,true});
    if(child_sleeps)store.wakes[2].push_back({end,1,2,0,19,22,3,1,false});
    return store;
}

DependencyRequest request_for(std::uint32_t* cancelled=nullptr) {
    DependencyRequest request;request.thread_id=1;request.start_ns=0;request.end_ns=1000000;
    request.cancelled=cancelled;return request;
}

DependencyBudget budget_for(I* remaining=nullptr) {
    DependencyBudget budget;budget.max_depth=8;budget.max_nodes=4;budget.minimum_sleep_ns=1;
    budget.graph_depth=8;budget.graph_nodes=16;budget.remaining_nodes=remaining;return budget;
}

DependencyResult analyze(const Store& store,DependencyRequest request,DependencyBudget budget,
        std::vector<std::array<I,5>>* child_states=nullptr) {
    auto root=prepare_frame({{0,0,1000000,0,0}},1);
    auto builder=[child_states](const DependencyNodeFacts& facts){
        if(child_states)child_states->push_back(facts.frame_states_ns);
        return prepare_frame(facts.frame_states_ns,facts.thread_id);
    };
    return perfsage::analysis::analyze_dependencies(store,request,budget,std::move(root),builder);
}

void test_saved_sleep_hypothesis_without_optional_priority_relation() {
    auto store=base_store();
    const auto root_frame=[](I parent_wait=1000000,bool quantified=true) {
        auto root=prepare_frame({{0,0,1000000,0,0}},1);
        // PreparedDependencyFrame does not require a priority auxiliary witness.
        // Keep a normal saved Sleep decision so actual records reach binding.
        assert(root.node.auxiliary==nullptr);
        root.project=[parent_wait,quantified](const DependencyNodeFacts&,const PerfsageFrameOutput&) {
            Value primary=Value::Object{{"mechanism","sleep_dependency"},{"status",quantified?"supported":"insufficient"},
                {"observed_ns",parent_wait},{"impact_duration_ns",quantified?Value(parent_wait):Value()},
                {"sleep_detail",Value::Object{{"blocked_function","postAndWait"}}}};
            return Value(Value::Object{{"thread_id",1},{"primary_conclusion",primary},
                {"hypotheses",Value::Array{primary}}});
        };
        return root;
    };
    const auto builder=[](const DependencyNodeFacts& facts) {
        auto child=prepare_frame(facts.frame_states_ns,facts.thread_id);
        child.project=[](const DependencyNodeFacts& facts,const PerfsageFrameOutput&) {
            Value primary=Value::Object{{"mechanism","function_load"},{"status","supported"},
                {"function","existing-work"},{"impact_duration_ns",1000000}};
            return Value(Value::Object{{"thread_id",facts.thread_id},{"primary_conclusion",primary},
                {"hypotheses",Value::Array{primary}}});
        };
        return child;
    };
    const auto result=perfsage::analysis::analyze_dependencies(store,request_for(),budget_for(),root_frame(),builder);
    assert(result.investigation.at("top_blocker").at("priority_relation").null());
    const auto& detail=result.primary_conclusion.at("primary_conclusion").at("sleep_detail");
    assert(detail.at("root_cause").at("mechanism").text()=="function_load");
    assert(detail.at("root_cause").at("function").text()=="existing-work");
    assert(detail.at("contribution_ns").integer()==1000000);
    assert(result.primary_conclusion.at("primary_conclusion").at("impact_duration_ns").integer()==1000000);
    for(const I bound:{I(0),I(250000)}) {
        const auto limited=perfsage::analysis::analyze_dependencies(store,request_for(),budget_for(),root_frame(bound,false),builder);
        assert(limited.primary_conclusion.at("primary_conclusion").at("sleep_detail").at("contribution_ns").integer()==bound);
    }
    const auto missing=perfsage::analysis::analyze_dependencies(store,request_for(),budget_for(),root_frame(),{});
    const auto& unresolved=missing.primary_conclusion.at("primary_conclusion").at("sleep_detail");
    assert(unresolved.at("root_cause").at("mechanism").text()=="unknown");
    assert(unresolved.at("root_cause").at("status").text()=="insufficient");
    assert(missing.investigation.at("top_blocker").at("priority_relation").null());
}

void test_single_dependency() {
    auto store=base_store();I remaining=4;auto budget=budget_for(&remaining);
    const auto result=analyze(store,request_for(),budget);
    assert(result.status==perfsage::analysis::DependencyStatus::ready);
    assert(remaining==3&&result.remaining_nodes==3);
    const auto& investigation=result.investigation;
    assert(investigation.at("status").text()=="ready");
    const auto& blocker=investigation.at("top_blocker");
    assert(blocker.at("thread_id").integer()==2);
    assert(blocker.at("contribution_ns").integer()==1000000);
    assert(blocker.at("result").at("thread_id").integer()==2);
    assert(blocker.at("result").at("status").text()=="analyzed");
}

void test_unresolved_sleep_keeps_evidence_envelope() {
    auto no_wake=base_store();no_wake.wakes.clear();
    const auto unresolved=analyze(no_wake,request_for(),budget_for());
    assert(unresolved.detail.empty());
    assert(unresolved.investigation.at("status").text()=="dependency_unresolved");
    assert(unresolved.investigation.at("segments").items().size()==1);
    assert(unresolved.investigation.at("top_blocker").null());

    auto minimum=budget_for();minimum.minimum_sleep_ns=2000000;
    const auto short_wait=analyze(base_store(),request_for(),minimum);
    assert(short_wait.detail.empty());
    assert(short_wait.investigation.at("segments").items().empty());
    assert(short_wait.investigation.at("skipped_short_sleep_count").integer()==1);

    auto terminal=base_store(true);terminal.wakes.erase(2);
    const auto chain=analyze(terminal,request_for(),budget_for());
    assert(chain.detail.empty());
    const auto& blocker=chain.investigation.at("top_blocker");
    assert(blocker.at("thread_id").integer()==2);
    assert(blocker.at("contribution_ns").integer()==1000000);
    const auto& saved=blocker.at("result").at("sleep_investigation");
    assert(saved.at("status").text()=="dependency_unresolved");
    assert(saved.at("segments").items().size()==1);
    assert(saved.at("top_blocker").null());
}

void test_recursive_cycle_and_sleep_accounting() {
    auto store=base_store(true);std::vector<std::array<I,5>> frame_states;
    const auto result=analyze(store,request_for(),budget_for(),&frame_states);
    assert(result.status==perfsage::analysis::DependencyStatus::ready);
    assert(frame_states.size()==2);
    assert(frame_states[0][2]==0&&frame_states[1][2]==0);
    const auto& first=result.investigation.at("top_blocker").at("result");
    assert(first.at("thread_id").integer()==2);
    assert(first.at("sleep_investigation").at("status").text()=="ready");
    const auto& second=first.at("sleep_investigation").at("top_blocker").at("result");
    assert(second.at("thread_id").integer()==1);
    assert(second.at("sleep_investigation").at("status").text()=="dependency_cycle");
}

void test_unknown_and_budget_termination() {
    auto missing=base_store();missing.states.erase(2);
    const auto unresolved=analyze(missing,request_for(),budget_for());
    assert(unresolved.status==perfsage::analysis::DependencyStatus::ready);
    assert(unresolved.investigation.at("status").text()=="dependency_unresolved");
    assert(unresolved.investigation.at("top_blocker").at("result").at("status").text()=="unknown");

    auto store=base_store();I remaining=0;auto budget=budget_for(&remaining);
    const auto exhausted=analyze(store,request_for(),budget);
    assert(exhausted.investigation.at("status").text()=="node_budget_exhausted");
    assert(remaining==0&&exhausted.remaining_nodes==0);
}

void test_depth_budget_termination() {
    auto store=base_store();auto budget=budget_for();budget.max_depth=0;
    const auto result=analyze(store,request_for(),budget);
    assert(result.status==perfsage::analysis::DependencyStatus::ready);
    assert(result.investigation.at("status").text()=="depth_budget_exhausted");
}

void test_missing_child_builder_preserves_unknown() {
    auto store=base_store();
    auto root=prepare_frame({{0,0,1000000,0,0}},1);
    const auto result=perfsage::analysis::analyze_dependencies(store,request_for(),budget_for(),
        std::move(root),{});
    assert(result.status==perfsage::analysis::DependencyStatus::ready);
    const auto& child=result.investigation.at("top_blocker").at("result");
    assert(child.at("status").text()=="unknown");
    assert(!std::get<bool>(child.at("causal_claim").data));

    auto missing_root=base_store();missing_root.states.erase(1);
    auto missing_root_frame=prepare_frame({{0,0,1000000,0,0}},1);
    const auto root_unresolved=perfsage::analysis::analyze_dependencies(missing_root,request_for(),
        budget_for(),std::move(missing_root_frame),{});
    assert(root_unresolved.status==perfsage::analysis::DependencyStatus::unresolved);
    assert(root_unresolved.primary_conclusion.at("status").text()=="unknown");
    assert(root_unresolved.investigation.at("status").text()=="dependency_unresolved");

    auto absent_facts=prepare_frame({{0,0,1000000,0,0}},1);absent_facts.facts.evidence_available=false;
    const auto no_root_evidence=perfsage::analysis::analyze_dependencies(base_store(),request_for(),
        budget_for(),std::move(absent_facts),{});
    assert(no_root_evidence.primary_conclusion.at("status").text()=="unknown");
    assert(no_root_evidence.investigation.at("status").text()=="dependency_unresolved");
}

void test_source_reuse_and_cancelled_registration() {
    auto store=base_store();perfsage::analysis::DependencySource source(store);
    auto builder=[](const DependencyNodeFacts& facts){return prepare_frame(facts.frame_states_ns,facts.thread_id);};
    std::uint32_t cancelled=1;
    auto stopped=perfsage::analysis::analyze_dependencies(source,request_for(&cancelled),budget_for(),
        prepare_frame({{0,0,1000000,0,0}},1),builder);
    assert(stopped.status==perfsage::analysis::DependencyStatus::cancelled);
    cancelled=0;
    std::string expected;
    for(int repeat=0;repeat<2;++repeat){
        auto result=perfsage::analysis::analyze_dependencies(source,request_for(&cancelled),budget_for(),
            prepare_frame({{0,0,1000000,0,0}},1),builder);
        assert(result.status==perfsage::analysis::DependencyStatus::ready);
        if(!repeat)expected=result.investigation.json();else assert(expected==result.investigation.json());
    }
}

void test_lazy_thread_indexes_and_borrowed_scheduler() {
    auto store=base_store();
    // Unrelated threads must not acquire function indexes during registration.
    for(I tid=100;tid<200;++tid)store.states[tid]={{0,1000000,1,2,0,1}};
    std::vector<I> tids,reuse;
    std::vector<std::vector<I>> columns;
    for(const auto& entry:store.state_threads()) {
        tids.push_back(entry.first);reuse.push_back(-1);columns.emplace_back();
        for(const auto& state:entry.second)
            columns.back().insert(columns.back().end(),{state.start(),state.end(),I(state.kind-1)});
    }
    std::vector<const I*> pointers;std::vector<std::size_t> lengths;
    for(const auto& rows:columns){pointers.push_back(rows.data());lengths.push_back(rows.size()/3);}
    void* raw_state=nullptr;void* raw_running=nullptr;
    assert(!perfsage_state_source_update(nullptr,tids.data(),pointers.data(),lengths.data(),
        reuse.data(),tids.size(),&raw_state));
    std::unique_ptr<void,decltype(&perfsage_state_source_free)> state(raw_state,perfsage_state_source_free);
    assert(!perfsage_running_source_from_states(state.get(),&raw_running));
    std::unique_ptr<void,decltype(&perfsage_running_source_free)> running(raw_running,perfsage_running_source_free);
    using Handle=std::unique_ptr<void,decltype(&perfsage_trace_thread_free)>;
    std::map<I,Handle> handles;
    std::uint32_t cancelled=0;
    auto lookup=[&](I tid)->void* {
        assert(tid==1||tid==2);
        auto found=handles.find(tid);if(found!=handles.end())return found->second.get();
        const auto& functions=store.function_rows(tid);std::vector<I> calls;std::map<std::string,I> names;
        for(std::size_t i=0;i<functions.size();++i) {
            const auto& row=functions[i];const auto name=names.emplace(row.name(),I(names.size()));
            calls.insert(calls.end(),{row.start(),row.end(),I(i+1),row.parent<0?0:row.parent+1,I(i),
                name.first->second,I(1),I(row.closed)});
        }
        const auto position=std::find(tids.begin(),tids.end(),tid)-tids.begin();
        void* raw=nullptr;assert(!perfsage_trace_thread_from_source(calls.data(),functions.size(),
            state.get(),std::size_t(position),&raw));
        auto inserted=handles.emplace(tid,Handle(raw,perfsage_trace_thread_free));return inserted.first->second.get();
    };
    auto builder=[](const DependencyNodeFacts& facts){return prepare_frame(facts.frame_states_ns,facts.thread_id);};
    {
        perfsage::analysis::DependencySource source(store,lookup,state.get(),running.get());
        std::string expected;
        for(int repeat=0;repeat<2;++repeat) {
            const auto result=perfsage::analysis::analyze_dependencies(source,request_for(&cancelled),budget_for(),
                prepare_frame({{0,0,1000000,0,0}},1),builder);
            assert(result.status==perfsage::analysis::DependencyStatus::ready);
            assert(!handles.empty()&&handles.size()<=2);
            if(!repeat)expected=result.investigation.json();else assert(expected==result.investigation.json());
        }
    }
    // Borrowers must not free the scheduler owners when they are destroyed.
    void* raw_thread=nullptr;
    assert(!perfsage_trace_thread_from_source(nullptr,0,state.get(),0,&raw_thread));
    perfsage_trace_thread_free(raw_thread);
    perfsage::analysis::DependencySource cancelled_source(store,[&](I tid)->void* {
        cancelled=1;return lookup(tid);
    },state.get(),running.get());
    const auto stopped=perfsage::analysis::analyze_dependencies(cancelled_source,request_for(&cancelled),budget_for(),
        prepare_frame({{0,0,1000000,0,0}},1),builder);
    assert(stopped.status==perfsage::analysis::DependencyStatus::cancelled);
}

void test_cancellation_and_frame_handoff() {
    auto store=base_store();std::uint32_t cancelled=1;I remaining=4;auto budget=budget_for(&remaining);
    const auto stopped=analyze(store,request_for(&cancelled),budget);
    assert(stopped.status==perfsage::analysis::DependencyStatus::cancelled);
    assert(remaining==4&&stopped.investigation.at("status").text()=="cancelled");

    std::uint32_t cancelled_during_query=0;I deferred_budget=4;
    auto request=request_for(&cancelled_during_query);auto current_budget=budget_for(&deferred_budget);
    auto root=prepare_frame({{0,0,1000000,0,0}},1);
    auto cancelling_builder=[&cancelled_during_query](const DependencyNodeFacts& facts){
        cancelled_during_query=1;return prepare_frame(facts.frame_states_ns,facts.thread_id);
    };
    const auto interrupted=perfsage::analysis::analyze_dependencies(store,request,current_budget,
        std::move(root),cancelling_builder);
    assert(interrupted.status==perfsage::analysis::DependencyStatus::cancelled);
    assert(deferred_budget==4);

    const auto plan=perfsage::analysis::plan_post_and_wait(store,1,2,0,1000000,7,
        perfsage::analysis::FramePlatform::android);
    assert(plan.status=="linked");
    assert(plan.intervals.size()==3);
    assert(plan.intervals[0].owner_tid==1&&plan.intervals[1].owner_tid==2&&plan.intervals[2].owner_tid==1);
    assert(plan.main_owned_ns==600000&&plan.render_owned_ns==400000);
    assert(plan.main_owned_ns+plan.render_owned_ns==1000000);
    // A postAndWait [200000,600000) only delegates its actual overlap with
    // the same-frame renderer. Disjoint and touching callbacks keep all Sleep.
    for(const auto bounds:std::vector<std::array<I,3>>{
            {300000,500000,200000},{0,400000,200000},
            {400000,900000,200000},{600000,900000,0},{0,200000,0}}) {
        auto clipped=base_store();
        clipped.functions[2][0].set_start(bounds[0]);clipped.functions[2][0].set_end(bounds[1]);
        const auto actual=perfsage::analysis::plan_post_and_wait(clipped,1,2,0,1000000,7,
            perfsage::analysis::FramePlatform::android);
        assert(actual.status=="linked"&&actual.render_owned_ns==bounds[2]);
        assert(actual.main_owned_ns+actual.render_owned_ns==1000000);
        I cursor=0;
        for(const auto& interval:actual.intervals) {
            assert(interval.start_ns==cursor&&interval.end_ns>cursor);
            if(interval.owner_tid==2)assert(interval.start_ns>=bounds[0]&&interval.end_ns<=bounds[1]);
            cursor=interval.end_ns;
        }
        assert(cursor==1000000);
    }
    const auto disabled=perfsage::analysis::plan_post_and_wait(store,1,2,0,1000000,7,
        perfsage::analysis::FramePlatform::harmony);
    assert(disabled.status=="not_applicable"&&disabled.intervals.empty());
}
// ---------------------------------------------------------------------------
// Shared Buffer lifecycle facts (BufferDependencyIndex::buffer_lifecycle).
// These use the production marker parsing: AcquireBuffer parent + nested
// "acquire buffer sequence:" child, and standalone ReleaseBuffer markers.
// ---------------------------------------------------------------------------
struct BufferTrace {
    Store store;
    I consumer=100,releaser=101;
    explicit BufferTrace(I pid=50) {
        store.last=1000000000;
        store.processes[consumer]=pid;store.processes[releaser]=pid;
    }
    static perfsage::facts::Function call(I tid,I start,I end,I line,I parent,std::string name) {
        perfsage::facts::Function function;
        function.set_start(start);function.set_end(end);function.line=line;function.end_line=line+1;
        function.tid=tid;function.parent=parent;function.set_name(std::move(name));
        function.closed=true;function.asynchronous=false;return function;
    }
    void acquire(I queue,I sequence,I sequence_line,I at) {
        auto& functions=store.functions[consumer];
        const auto parent=I(functions.size());
        functions.push_back(call(consumer,at,at+100000,sequence_line+1,-1,
            "AcquireBuffer name: SurfaceView queueId: "+std::to_string(queue)));
        functions.push_back(call(consumer,at,at+10000,sequence_line,parent,
            "acquire buffer sequence: "+std::to_string(sequence)));
    }
    void release(I queue,I sequence,I line,I at) {
        store.functions[releaser].push_back(call(releaser,at,at+10000,line,-1,
            "ReleaseBuffer name: SurfaceView queueId: "+std::to_string(queue)+
            " seq: "+std::to_string(sequence)));
    }
    void lifecycles(I tid,I incarnation,I start,I end) {
        Value& family=store.metadata["thread_lifecycles"];
        if(family.null())family=Value::object();
        Value& rows=family[std::to_string(tid)];
        if(rows.null())rows=Value::array();
        rows.push(Value(Value::Object{{"incarnation",incarnation},{"start_ns",start},{"end_ns",end},
            {"start_line",1},{"end_line",2},{"start_authority","sched_process_fork"}}));
    }
};

Value query_lifecycle(const BufferDependencyIndex& index,I start,I end,std::size_t limit=64,
        const ControlView& control=ControlView{}) {
    return index.buffer_lifecycle(start,end,limit,control);
}

perfsage::facts::Array lifecycle_rows(const Value& value) {
    const auto* rows=std::get_if<perfsage::facts::Array>(&value.at("rows").data);
    if(!rows)throw std::runtime_error("buffer lifecycle rows are missing");
    // Return a copy: callers bind the result to a reference to a temporary
    // lifecycle Value, so a borrowed row array would dangle.
    return *rows;
}

bool flag_value(const Value& value) {
    const auto* flag=std::get_if<bool>(&value.data);
    return flag&&*flag;
}

std::string submission_for(const Value& value,I acquire_ns) {
    for(const auto& row:lifecycle_rows(value))
        if(row.at("acquire_ns").integer(I(-1))==acquire_ns)
            return row.at("submission_instance").text();
    return std::string();
}

void test_buffer_lifecycle_reuse_generations() {
    BufferTrace trace;
    trace.acquire(7,3,11,1000000);trace.release(7,3,21,1500000);
    trace.acquire(7,3,31,3000000);trace.release(7,3,41,3500000);
    trace.lifecycles(100,1,0,100000000);trace.lifecycles(101,1,0,100000000);
    const BufferDependencyIndex index(trace.store,ControlView{},"source-a");
    const Value value=query_lifecycle(index,900000,4000000);
    assert(value.at("status").text()=="observed");
    assert(value.at("eligible_rows").integer()==2);
    assert(!flag_value(value.at("truncated")));
    const auto& rows=lifecycle_rows(value);
    assert(rows.size()==2);
    // A release then a re-acquire of the same queue/sequence is two submission
    // generations; each keeps the release that actually belongs to it.
    assert(rows[0].at("fact_kind").text()=="generation");
    assert(rows[0].at("acquire_ns").integer()==1000000);
    assert(rows[0].at("acquire_row").integer()==11);
    assert(rows[0].at("release_ns").integer()==1500000);
    assert(rows[0].at("release_row").integer()==21);
    assert(rows[1].at("acquire_ns").integer()==3000000);
    assert(rows[1].at("release_ns").integer()==3500000);
    assert(rows[1].at("release_row").integer()==41);
    const std::string first=rows[0].at("submission_instance").text();
    const std::string second=rows[1].at("submission_instance").text();
    assert(first!=second);
    assert(first.find("/source-a/")!=std::string::npos);
    // Resource, layer anchor and submission are separate identities; the
    // layer anchor is the observed first (pid,queue) row, never a (0,0) default.
    assert(rows[0].at("resource_id").text()==rows[1].at("resource_id").text());
    assert(rows[0].at("layer_anchor_ns").integer()==1000000);
    assert(rows[0].at("layer_anchor_row").integer()==11);
    assert(rows[1].at("layer_anchor_ns").integer()==1000000);
    assert(rows[1].at("layer_anchor_row").integer()==11);
    assert(rows[0].at("incarnation_status").text()=="unique");
    assert(rows[0].at("layer_identity_status").text()=="candidate");
    // A release is resource return, never proven display end.
    assert(!flag_value(rows[0].at("release_is_display_end")));
    assert(!flag_value(rows[1].at("release_is_display_end")));
    assert(rows[1].at("generation_status").text()=="observed");
    assert(!flag_value(rows[0].at("release_ambiguous")));
}

void test_buffer_lifecycle_half_open_window() {
    BufferTrace trace;
    trace.acquire(5,1,10,1000000);trace.release(5,1,20,5000000);
    trace.lifecycles(100,1,0,100000000);trace.lifecycles(101,1,0,100000000);
    const BufferDependencyIndex index(trace.store,ControlView{},"source-a");
    assert(lifecycle_rows(query_lifecycle(index,1000000,1100000)).size()==1);
    // acquire before the window start and release after the window end: the
    // resource is still held during [2000000,3000000) ns, so the generation is retained.
    const Value open=query_lifecycle(index,2000000,3000000);
    const auto& open_rows=lifecycle_rows(open);
    assert(open_rows.size()==1);
    assert(open_rows[0].at("acquire_ns").integer()==1000000);
    assert(open_rows[0].at("release_ns").integer()==5000000);
    // Strict half-open boundaries: a release at exactly the window start is a
    // fact of the later window, and no fact leaks past the window end.
    assert(lifecycle_rows(query_lifecycle(index,5001000,6000000)).empty());
    assert(lifecycle_rows(query_lifecycle(index,5000000,6000000)).size()==1);
    assert(lifecycle_rows(query_lifecycle(index,5000000,5000000)).empty());
    const Value empty=query_lifecycle(index,1000000,1000000);
    assert(lifecycle_rows(empty).empty());
    assert(empty.at("status").text()=="unavailable");
    assert(empty.at("eligible_rows").integer()==0);
    // One open generation keeps one identity while it spans several windows.
    const std::string open_id=open_rows[0].at("submission_instance").text();
    assert(!open_id.empty());
    const auto& later=lifecycle_rows(query_lifecycle(index,4000000,5000000));
    assert(later.size()==1&&later[0].at("submission_instance").text()==open_id);
    const auto& release_window=lifecycle_rows(query_lifecycle(index,5000000,6000000));
    assert(release_window.size()==1&&release_window[0].at("submission_instance").text()==open_id);
}

void test_buffer_lifecycle_bounded_omission() {
    BufferTrace trace;
    // Both generations have acquire and release inside one window; a unique
    // fact must be counted once, not once per index pass.
    trace.acquire(2,1,11,1000000);trace.release(2,1,21,1500000);
    trace.acquire(2,2,31,1100000);trace.release(2,2,41,1600000);
    trace.lifecycles(100,1,0,100000000);trace.lifecycles(101,1,0,100000000);
    const BufferDependencyIndex index(trace.store,ControlView{},"source-a");
    const Value none=query_lifecycle(index,900000,2000000,0);
    assert(lifecycle_rows(none).empty());
    assert(none.at("eligible_rows").integer()==2);
    assert(none.at("omitted_rows").integer()==2);
    assert(flag_value(none.at("truncated")));
    assert(none.at("status").text()=="partial");
    const Value one=query_lifecycle(index,900000,2000000,1);
    assert(lifecycle_rows(one).size()==1);
    assert(one.at("omitted_rows").integer()==1);
    assert(flag_value(one.at("truncated")));
    const Value two=query_lifecycle(index,900000,2000000,2);
    assert(lifecycle_rows(two).size()==2);
    assert(two.at("omitted_rows").integer()==0);
    assert(!flag_value(two.at("truncated")));
    assert(two.at("status").text()=="observed");
    // A limit larger than the eligible set is not a truncation.
    const Value roomy=query_lifecycle(index,900000,2000000,8);
    assert(lifecycle_rows(roomy).size()==2);
    assert(!flag_value(roomy.at("truncated")));
    assert(roomy.at("omitted_rows").integer()==0);
}

void test_buffer_lifecycle_release_only_facts() {
    BufferTrace trace;
    trace.release(11,5,80,4000000);   // no acquire observed for this resource
    trace.release(12,6,90,5000000);   // release before the first observed acquire
    trace.acquire(12,6,95,6000000);   // acquire without a later release
    trace.lifecycles(101,1,0,100000000);
    const BufferDependencyIndex index(trace.store,ControlView{},"source-a");
    const auto& rows=lifecycle_rows(query_lifecycle(index,3500000,6500000));
    assert(rows.size()==3);
    assert(rows[0].at("fact_kind").text()=="release_only");
    assert(rows[0].at("queue_id").text()=="11");
    assert(rows[0].at("acquire_ns").null());
    assert(rows[0].at("release_ns").integer()==4000000);
    assert(rows[0].at("submission_instance").null());
    assert(rows[0].at("generation_status").text()=="unresolved");
    // An unbound/early release is not dropped and is not force-paired.
    assert(rows[1].at("fact_kind").text()=="release_only");
    assert(rows[1].at("queue_id").text()=="12");
    assert(rows[1].at("release_ns").integer()==5000000);
    assert(rows[2].at("fact_kind").text()=="generation");
    assert(rows[2].at("acquire_ns").integer()==6000000);
    assert(rows[2].at("release_ns").null());
    assert(rows[2].at("generation_status").text()=="unresolved");
    // The acquire thread has no lifecycle rows in this fixture.
    assert(rows[2].at("incarnation_status").text()=="unavailable");
    assert(!flag_value(rows[0].at("release_is_display_end")));
}

void test_buffer_lifecycle_same_instant_order() {
    // SQLite row references give no trusted order at one timestamp: the
    // release stays a fact but the generation is explicitly ambiguous.
    BufferTrace sqlite;
    sqlite.store.metadata["source_ref_kind"]="sqlite_row_id";
    sqlite.acquire(9,4,60,2000000);sqlite.release(9,4,70,2000000);
    sqlite.lifecycles(100,1,0,100000000);sqlite.lifecycles(101,1,0,100000000);
    {
        const BufferDependencyIndex index(sqlite.store,ControlView{},"source-a");
        const auto& rows=lifecycle_rows(query_lifecycle(index,1900000,2100000));
        assert(rows.size()==1);
        assert(rows[0].at("release_ns").integer()==2000000);
        assert(flag_value(rows[0].at("release_ambiguous")));
        assert(rows[0].at("generation_status").text()=="ambiguous");
    }
    // Raw source-line references do order equal timestamps on one thread.
    BufferTrace raw;
    raw.acquire(9,4,60,2000000);raw.release(9,4,70,2000000);
    raw.lifecycles(100,1,0,100000000);raw.lifecycles(101,1,0,100000000);
    const BufferDependencyIndex index(raw.store,ControlView{},"source-a");
    const auto& rows=lifecycle_rows(query_lifecycle(index,1900000,2100000));
    assert(rows.size()==1);
    assert(rows[0].at("release_ns").integer()==2000000);
    assert(!flag_value(rows[0].at("release_ambiguous")));
    assert(rows[0].at("generation_status").text()=="observed");
}

void test_buffer_lifecycle_lifecycle_metadata() {
    BufferTrace missing;
    missing.acquire(3,1,11,1000000);missing.release(3,1,21,1500000);
    {
        const BufferDependencyIndex index(missing.store,ControlView{},"source-a");
        const auto& rows=lifecycle_rows(query_lifecycle(index,900000,1600000));
        assert(rows.size()==1);
        // Missing lifecycle metadata is unavailable, never a proven unique
        // incarnation, while the observed anchor itself stays real.
        assert(rows[0].at("incarnation_status").text()=="unavailable");
        assert(rows[0].at("layer_identity_status").text()=="unavailable");
        assert(rows[0].at("layer_anchor_ns").integer()==1000000);
        assert(rows[0].at("layer_anchor_row").integer()==11);
    }
    BufferTrace unique;
    unique.acquire(3,1,11,1000000);unique.release(3,1,21,1500000);
    unique.lifecycles(100,1,0,100000000);unique.lifecycles(101,1,0,100000000);
    {
        const BufferDependencyIndex index(unique.store,ControlView{},"source-a");
        const auto& rows=lifecycle_rows(query_lifecycle(index,900000,1600000));
        assert(rows.size()==1);
        assert(rows[0].at("incarnation_status").text()=="unique");
        // A (pid,queue) anchor cannot prove layer continuity even with one
        // incarnation, so the layer identity remains a candidate.
        assert(rows[0].at("layer_identity_status").text()=="candidate");
    }
    BufferTrace reused;
    reused.acquire(3,1,11,1000000);reused.release(3,1,21,1500000);
    reused.lifecycles(100,1,0,1200000);reused.lifecycles(100,2,1100000,100000000);
    reused.lifecycles(101,1,0,100000000);
    {
        const BufferDependencyIndex index(reused.store,ControlView{},"source-a");
        const auto& rows=lifecycle_rows(query_lifecycle(index,900000,1600000));
        assert(rows.size()==1);
        assert(rows[0].at("incarnation_status").text()=="ambiguous");
        assert(rows[0].at("layer_identity_status").text()=="ambiguous");
    }
}

void test_buffer_lifecycle_cross_window_identity() {
    BufferTrace trace;
    trace.acquire(7,3,11,1000000);trace.release(7,3,21,1500000);
    trace.acquire(7,3,31,3000000);trace.release(7,3,41,3500000);
    trace.lifecycles(100,1,0,100000000);trace.lifecycles(101,1,0,100000000);
    const BufferDependencyIndex index(trace.store,ControlView{},"source-a");
    const std::string wide=submission_for(query_lifecycle(index,900000,4000000),1000000);
    const std::string acquired=submission_for(query_lifecycle(index,1000000,1100000),1000000);
    const std::string released=submission_for(query_lifecycle(index,1200000,1600000),1000000);
    assert(!wide.empty());
    assert(wide==acquired&&wide==released);
    const std::string second=submission_for(query_lifecycle(index,900000,4000000),3000000);
    const std::string second_acquired=submission_for(query_lifecycle(index,3000000,3100000),3000000);
    assert(!second.empty()&&second==second_acquired&&second!=wide);
}

void test_buffer_lifecycle_cancellation() {
    BufferTrace trace;
    trace.acquire(7,3,11,1000000);trace.release(7,3,21,1500000);
    trace.lifecycles(100,1,0,100000000);trace.lifecycles(101,1,0,100000000);
    std::uint32_t cancelled=1;
    const ControlView stopped{&cancelled};
    bool constructor_stopped=false;
    try {
        const BufferDependencyIndex index(trace.store,stopped,"source-a");
        (void)index;
    } catch(const std::runtime_error& error) {
        constructor_stopped=std::string(error.what()).find("cancelled")!=std::string::npos;
    }
    assert(constructor_stopped);
    cancelled=0;
    const BufferDependencyIndex index(trace.store,stopped,"source-a");
    // The generation index is derived on demand; a cancelled derivation must
    // publish nothing, so the next uncancelled query sees every fact.
    cancelled=1;
    bool query_stopped=false;
    try {(void)query_lifecycle(index,900000,1600000,64,stopped);}
    catch(const std::runtime_error& error) {
        query_stopped=std::string(error.what()).find("cancelled")!=std::string::npos;
    }
    assert(query_stopped);
    cancelled=0;
    const auto& rows=lifecycle_rows(query_lifecycle(index,900000,1600000,64,stopped));
    assert(rows.size()==1);
    assert(rows[0].at("release_ns").integer()==1500000);
    assert(!rows[0].at("submission_instance").text().empty());
}
}

void test_unexecuted_child_keeps_observed_facts() {
    auto store=base_store();
    auto root=prepare_frame({{0,0,1000000,0,0}},1);root.node.guard=1;
    I prepared=0;
    const auto result=perfsage::analysis::analyze_dependencies(store,request_for(),budget_for(),
        std::move(root),[&](const DependencyNodeFacts& facts) {
            ++prepared;
            auto child=prepare_frame(facts.frame_states_ns,facts.thread_id);
            child.project=[](const DependencyNodeFacts&,const PerfsageFrameOutput&)->Value {
                throw std::runtime_error("unexecuted child must not project zero verdicts");
            };
            return child;
        });
    assert(prepared==1);
    const auto& child=result.investigation.at("top_blocker").at("result");
    assert(child.at("status").text()=="not_checked");
    assert(child.at("reason").text()=="dependency_node_not_executed");
    assert(child.at("states_ns").at("running").integer()==1000000);
    assert(child.at("primary_conclusion").at("status").text()=="insufficient");
}

void test_independent_state_selection_and_priority() {
    std::array<std::int64_t,20> rows{};
    rows[0]=0;rows[1]=2000000;rows[2]=0;rows[3]=1;
    rows[4]=7;rows[5]=47085000;rows[6]=1;rows[7]=1;
    assert(perfsage::select_dependency_state(rows.data(),0,30658700)==1);
    rows[2]=1;rows[1]=70000000;
    assert(perfsage::select_dependency_state(rows.data(),0,30658700)==0);
    rows[1]=2000000;
    assert(perfsage::select_dependency_state(rows.data(),0,30658700)==1);
    rows[6]=0;
    assert(perfsage::select_dependency_state(rows.data(),0,30658700)==0);
    const std::int64_t states[]{70192000,47085000,0,0,296000};
    std::int64_t flags[]{1,1,1,2,0},output[4]{};
    assert(!perfsage_blocker_priority(states,47085000,53,20,flags,output));
    assert(output[0]==1&&output[1]==1&&output[2]==0);
    flags[3]=1;
    assert(!perfsage_blocker_priority(states,47085000,10,120,flags,output));
    assert(output[0]==1&&output[2]==0);
    assert(!perfsage_blocker_priority(states,47085000,120,120,flags,output));
    assert(output[0]==2&&output[1]==0);
    flags[2]=0;
    assert(!perfsage_blocker_priority(states,47085000,10,120,flags,output));
    assert(output[0]!=1);
}
void test_render_frame_candidates() {
    const std::vector<std::pair<std::string,I>> rows={
        {"",-1},{"ordinaryFunction",-1},{"drawFrame12",12},{"DrawFrames 42",42},
        {"prefix#SYNCANDDRAWFRAME 42",42},{"prefix.drawFrame\t42",42},
        {"prefix:drawFrame 42",42},{"xdrawFrame 42",-1},{"prefix\tdrawFrame 42",-1},
        {"drawFrame -1",-1},{"drawFrame 42x",-1},{"drawFrame 42_",-1},
        {"drawFrame 42.",42},{"drawFrame 9223372036854775807",9223372036854775807LL},
        {"drawFrame 9223372036854775808",-1},{"drawFrame 999999999999999999999999",-1},
        {"drawFrame bad drawFrame 7",7},{std::string("\xFF")+"#drawFrame 42",42}};
    for(const auto& row:rows)assert(perfsage::analysis::render_frame_identity(row.first)==row.second);
    for(const auto* prefix:{"", "H:", "x#", "x::", "x "})
        for(const auto* marker:{"drawFrame", "DRAWFRAMES", "syncAndDrawFrame", "sYnCaNdDrAwFrAmE"})
            assert(perfsage::analysis::render_frame_identity(std::string(prefix)+marker+" 42")==42);
}
int main() {
    try {
        test_render_frame_candidates();
        test_independent_state_selection_and_priority();
        test_saved_sleep_hypothesis_without_optional_priority_relation();
        test_unexecuted_child_keeps_observed_facts();
        test_single_dependency();test_unresolved_sleep_keeps_evidence_envelope();
        test_recursive_cycle_and_sleep_accounting();
        test_unknown_and_budget_termination();test_depth_budget_termination();
        test_missing_child_builder_preserves_unknown();test_cancellation_and_frame_handoff();
        test_source_reuse_and_cancelled_registration();
        test_lazy_thread_indexes_and_borrowed_scheduler();
        test_buffer_lifecycle_reuse_generations();test_buffer_lifecycle_half_open_window();
        test_buffer_lifecycle_bounded_omission();test_buffer_lifecycle_release_only_facts();
        test_buffer_lifecycle_same_instant_order();test_buffer_lifecycle_lifecycle_metadata();
        test_buffer_lifecycle_cross_window_identity();test_buffer_lifecycle_cancellation();
        std::puts("native analysis dependency smoke tests passed");
    } catch(const std::exception& error) {
        std::fprintf(stderr,"exception: %s\n",error.what());return 2;
    } catch(...) {std::fprintf(stderr,"unknown exception\n");return 3;}
}
