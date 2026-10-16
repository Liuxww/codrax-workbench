#include "analysis_dependencies.h"
#include "fact_store.h"

#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>

namespace {
using I=std::int64_t;
using perfsage::facts::Store;
using perfsage::facts::Value;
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
    const auto disabled=perfsage::analysis::plan_post_and_wait(store,1,2,0,1000000,7,
        perfsage::analysis::FramePlatform::harmony);
    assert(disabled.status=="not_applicable"&&disabled.intervals.empty());
}
}

int main() {
    try {
        test_single_dependency();test_recursive_cycle_and_sleep_accounting();
        test_unknown_and_budget_termination();test_depth_budget_termination();
        test_missing_child_builder_preserves_unknown();test_cancellation_and_frame_handoff();
        test_source_reuse_and_cancelled_registration();
        std::puts("native analysis dependency smoke tests passed");
    } catch(const std::exception& error) {
        std::fprintf(stderr,"exception: %s\n",error.what());return 2;
    } catch(...) {std::fprintf(stderr,"unknown exception\n");return 3;}
}
