#include "unit_continuation.h"
#include "fact_store.h"

#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
using I=std::int64_t;
// Store timestamps have microsecond resolution. Keep the two lifetimes
// and both disjoint queries on that grid, in the kernel's nanosecond units.
constexpr I us=1000;
using perfsage::facts::Store;
using perfsage::facts::Value;
using perfsage::analysis::DependencyBudget;
using perfsage::analysis::DependencyNodeFacts;
using perfsage::analysis::DependencyRequest;
using perfsage::analysis::PreparedDependencyFrame;
using perfsage::unit::DependencyExecutionResult;
using perfsage::unit::execute_dependency_investigation;

struct FrameMemory {
    std::array<I,10> states{};
    std::array<I,24> plans{};
    std::array<I,2> wait_plan{};
    std::array<I,17> excluded{};
    PerfsageFrameOutput output{};
};

PreparedDependencyFrame prepare_frame(const std::array<I,5>& states,I tid,I start=100*us,I end=300*us) {
    auto memory=std::make_shared<FrameMemory>();
    for(std::size_t i=0;i<5;++i){memory->states[i*2]=I(i);memory->states[i*2+1]=states[i];}
    memory->output.plans=memory->plans.data();memory->output.wait_plan=memory->wait_plan.data();
    PreparedDependencyFrame prepared;prepared.lifetime=memory;prepared.output=memory->output;
    prepared.node.abi_version=1;prepared.node.states=memory->states.data();prepared.node.state_count=5;
    prepared.node.tid=tid;prepared.node.waiting_tid=tid;prepared.node.child=-1;prepared.node.maximum=8;
    prepared.node.excluded_mechanisms=memory->excluded.data();
    prepared.facts.evidence_available=true;prepared.facts.thread_id=tid;
    prepared.facts.start_ns=start;prepared.facts.end_ns=end;
    prepared.facts.states_ns=states;prepared.facts.frame_states_ns=states;
    prepared.facts.unknown_ns=7*us;
    prepared.project=[tid](const DependencyNodeFacts& facts,const PerfsageFrameOutput& output){
        Value::Array child_states;for(const auto amount:facts.frame_states_ns)child_states.emplace_back(amount);
        return Value(Value::Object{{"thread_id",tid},{"frame_states_ns",std::move(child_states)},
            {"unknown_ns",facts.unknown_ns},{"scope_count",I(facts.scopes.size())},
            {"frame_branch",output.plans?output.plans[0]:-1},{"status","analyzed"}});
    };
    return prepared;
}

Store chain_store(I thread_count=5) {
    Store store;
    const I last_tid=9+thread_count;
    for(I tid=10;tid<=last_tid;++tid) {
        const int state_kind=tid==last_tid?1:3;
        store.states[tid]={{0,200*us,10,11,0,state_kind},{220*us,400*us,12,13,0,state_kind}};
        store.names[tid]=tid==10?"app.main":"Worker"+std::to_string(tid);
        store.processes[tid]=77;
        store.functions[tid].push_back({0,400*us,1,2,tid,-1,77,-1,
            tid==10?"Choreographer#doFrame 1":"worker",{},false,true});
        if(tid<last_tid)
            store.wakes[tid].push_back({300*us,tid+1,tid,100*us,20+tid,30+tid,3,1,false});
    }
    return store;
}

Value identity(const std::string& snapshot="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        const std::string& observation="observation-continuation-1",bool exact_scopes=true) {
    Value::Array scopes;
    if(exact_scopes) {
        scopes.emplace_back(Value::Object{{"thread_id",10},{"start_ns",100*us},{"end_ns",160*us}});
        scopes.emplace_back(Value::Object{{"thread_id",10},{"start_ns",240*us},{"end_ns",300*us}});
    } else scopes.emplace_back(Value::Object{{"thread_id",10},{"start_ns",100*us},{"end_ns",300*us}});
    return Value::Object{{"source_snapshot",Value::Object{{"source_id","synthetic-trace"},{"sha256",snapshot}}},
        {"observation_id",observation},{"thread_id",10},{"start_ns",100*us},{"end_ns",300*us},
        {"scopes",std::move(scopes)},{"semantic_version","deep-query/1"}};
}

DependencyRequest make_request(std::uint32_t* cancelled=nullptr) {
    static const std::array<I,4> ranges{{100*us,160*us,240*us,300*us}};
    DependencyRequest request;request.thread_id=10;request.start_ns=100*us;request.end_ns=300*us;
    request.scopes=ranges.data();request.scope_count=2;request.cancelled=cancelled;return request;
}

DependencyBudget make_budget(I graph_nodes=1) {
    DependencyBudget budget;budget.max_depth=8;budget.max_nodes=16;budget.minimum_sleep_ns=1;
    budget.graph_depth=8;budget.graph_nodes=graph_nodes;return budget;
}

Value execution(const Value& previous=Value(),I generation=0,I additional_nodes=0,
        Value::Array observation_ids={}) {
    Value::Object value{{"unit_identity",Value::Object{{"unit_id","unit-1"},{"attempt",1}}}};
    if(!previous.null())value["continuation"]=Value::Object{{"previous",previous},
        {"completed_analysis",Value::Object{{"schema","synthetic-full-analysis/1"}}}};
    if(generation>0)value["continuation_request"]=Value::Object{{"additional_nodes",additional_nodes},
        {"observation_ids",std::move(observation_ids)},{"generation",generation}};
    return value;
}

Value::Array selected() {return {Value("observation-continuation-1")};}
Value previous_map(const Value& receipt,const std::string& observation="observation-continuation-1") {
    return Value::Object{{"dependency_queries",Value::Object{{observation,receipt}}}};
}

DependencyExecutionResult call(perfsage::analysis::DependencySource& source,
        DependencyRequest request,DependencyBudget budget,
        const Value& query_identity,const Value& run,Value& state) {
    auto builder=[](const DependencyNodeFacts& facts){
        return prepare_frame(facts.frame_states_ns,facts.thread_id,facts.start_ns,facts.end_ns);
    };
    return execute_dependency_investigation(source,request,budget,
        prepare_frame({{0,0,100*us,0,0}},request.thread_id,request.start_ns,request.end_ns),
        builder,query_identity,run,state);
}

const Value::Array& as_array(const Value& value) {return std::get<Value::Array>(value.data);}

void test_incremental_resume_matches_uninterrupted_and_grants_once() {
    auto store=chain_store();perfsage::analysis::DependencySource source(store);Value state=Value::object();
    auto first=call(source,make_request(),make_budget(1),identity(),execution(),state);
    assert(first.result.status==perfsage::analysis::DependencyStatus::unresolved);
    assert(!as_array(first.continuation.at("frontier")).empty());
    assert(as_array(first.continuation.at("quality_gaps")).empty());
    auto after_first=state;

    auto second=call(source,make_request(),make_budget(1),identity(),
        execution(previous_map(first.continuation),2,1,selected()),state);
    assert(second.result.status==perfsage::analysis::DependencyStatus::unresolved);
    assert(second.continuation.at("generation").integer()==2);
    assert(second.continuation.at("effective_budget").at("max_dependency_nodes").integer()==16);
    assert(second.continuation.at("status").text()=="unresolved");
    assert(!as_array(second.continuation.at("frontier")).empty());
    assert(!second.continuation.at("continuation_token").null());
    const auto once_state=state.json();
    auto retry=call(source,make_request(),make_budget(1),identity(),
        execution(previous_map(first.continuation),2,1,selected()),state);
    assert(retry.continuation.json()==second.continuation.json());
    assert(state.json()==once_state);

    auto third=call(source,make_request(),make_budget(1),identity(),
        execution(previous_map(second.continuation),3,1,selected()),state);
    assert(third.result.status==perfsage::analysis::DependencyStatus::unresolved);
    assert(third.continuation.at("generation").integer()==3);
    auto completed=call(source,make_request(),make_budget(1),identity(),
        execution(previous_map(third.continuation),4,64,selected()),state);
    assert(completed.result.status==perfsage::analysis::DependencyStatus::ready);
    assert(as_array(completed.continuation.at("frontier")).empty());
    assert(as_array(completed.continuation.at("eligible_observation_ids")).empty());
    assert(as_array(completed.continuation.at("quality_gaps")).empty());

    auto full_store=chain_store();perfsage::analysis::DependencySource full_source(full_store);
    Value full_state=Value::object();
    const auto full=call(full_source,make_request(),make_budget(64),identity(),execution(),full_state);
    assert(full.result.status==perfsage::analysis::DependencyStatus::ready);
    assert(completed.result.investigation.json()==full.result.investigation.json());
    assert(completed.result.primary_conclusion.json()==full.result.primary_conclusion.json());
    assert(completed.result.quality_gaps.size()==full.result.quality_gaps.size());
    assert(after_first.json().find("\"initial_outcome\"")!=std::string::npos);
}

void test_direct_card_signature_replays_exact_receipt_and_grants_once() {
    for(const I nodes:{I(1),I(64)}) {
        auto store=chain_store();perfsage::analysis::DependencySource source(store);
        Value full=Value::object(),state=Value::object();
        auto policy=execution();policy["direct_cards"]=true;policy["compact_dependency_budget"]=I(1);
        const auto expected=call(source,make_request(),make_budget(nodes),identity(),execution(),full);
        const auto first=call(source,make_request(),make_budget(nodes),identity(),policy,state);
        assert(first.continuation.json()==expected.continuation.json());
        const auto key=first.continuation.at("query_fingerprint").text();
        const auto& row=state.at("native_dependency_continuation").at("queries").at(key);
        assert(!row.at("_initial_signature").text().empty());
        assert(row.at("initial_outcome").null()&&row.at("initial_continuation").null());
        const auto before=state.json();
        std::uint32_t cancelled=1;
        const auto stopped=call(source,make_request(&cancelled),make_budget(nodes),identity(),policy,state);
        assert(stopped.result.status==perfsage::analysis::DependencyStatus::cancelled);
        assert(stopped.continuation.json()==expected.continuation.json());
        assert(before==state.json());
        cancelled=0;
        const auto replay=call(source,make_request(&cancelled),make_budget(nodes),identity(),policy,state);
        assert(replay.continuation.json()==expected.continuation.json());
        assert(replay.result.investigation.json()==expected.result.investigation.json());
        assert(replay.result.primary_conclusion.json()==expected.result.primary_conclusion.json());
        assert(replay.result.remaining_nodes==expected.result.remaining_nodes);
        assert(replay.result.investigated_nodes==expected.result.investigated_nodes);
        assert(before==state.json());
        if(nodes==1) {
            auto grant=execution(previous_map(replay.continuation),2,2,selected());
            const auto reference=call(source,make_request(),make_budget(nodes),identity(),grant,full);
            grant["direct_cards"]=true;grant["compact_dependency_budget"]=I(1);
            const auto extended=call(source,make_request(),make_budget(nodes),identity(),grant,state);
            const auto granted=state.json();
            const auto again=call(source,make_request(),make_budget(nodes),identity(),grant,state);
            assert(extended.continuation.json()==reference.continuation.json());
            assert(again.continuation.json()==reference.continuation.json());
            assert(state.json()==granted);
        }
    }
}

void test_cancellation_preserves_receipt_and_allows_same_grant_retry() {
    auto store=chain_store();perfsage::analysis::DependencySource source(store);Value state=Value::object();
    auto first=call(source,make_request(),make_budget(1),identity(),execution(),state);
    const auto before=state.json();std::uint32_t cancelled=1;
    auto stopped=call(source,make_request(&cancelled),make_budget(1),identity(),
        execution(previous_map(first.continuation),2,2,selected()),state);
    assert(stopped.result.status==perfsage::analysis::DependencyStatus::cancelled);
    assert(stopped.continuation.json()==first.continuation.json());
    assert(state.json()==before);
    cancelled=0;
    auto resumed=call(source,make_request(&cancelled),make_budget(1),identity(),
        execution(previous_map(first.continuation),2,2,selected()),state);
    assert(resumed.continuation.at("generation").integer()==2);
    assert(resumed.result.status==perfsage::analysis::DependencyStatus::unresolved);
}

void test_unselected_observation_retains_old_result() {
    auto store=chain_store();perfsage::analysis::DependencySource source(store);Value state=Value::object();
    auto first=call(source,make_request(),make_budget(1),identity(),execution(),state);
    const auto before=state.json();
    Value::Array other{Value("some-other-observation")};
    auto skipped=call(source,make_request(),make_budget(1),identity(),
        execution(previous_map(first.continuation),2,4,std::move(other)),state);
    assert(skipped.continuation.json()==first.continuation.json());
    assert(skipped.result.investigation.json()==first.result.investigation.json());
    assert(state.json()==before);
}

void test_changed_snapshot_and_non_exact_lifecycle_scopes_are_rejected() {
    auto store=chain_store();perfsage::analysis::DependencySource source(store);Value state=Value::object();
    auto first=call(source,make_request(),make_budget(1),identity(),execution(),state);
    bool changed=false;
    try {
        (void)call(source,make_request(),make_budget(1),identity(
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"),
            execution(previous_map(first.continuation),2,1,selected()),state);
    } catch(const std::invalid_argument&) {changed=true;}
    assert(changed);

    auto request=make_request();
    const auto hull=identity("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        "observation-continuation-1",false);
    bool hull_rejected=false;
    try {(void)call(source,request,make_budget(1),hull,execution(),state);}
    catch(const std::invalid_argument&) {hull_rejected=true;}
    assert(hull_rejected);
}

void test_same_tid_disjoint_lifetimes_are_persisted_as_exact_graphs() {
    auto store=chain_store();perfsage::analysis::DependencySource source(store);Value state=Value::object();
    auto first=call(source,make_request(),make_budget(1),identity(),execution(),state);
    const auto& graphs=as_array(first.continuation.at("wait_graphs"));
    bool first_life=false,second_life=false,hull=false;
    for(const auto& graph:graphs) {
        const auto start=graph.at("start_ns").integer(),end=graph.at("end_ns").integer();
        first_life|=start==100*us&&end==160*us;second_life|=start==240*us&&end==300*us;
        hull|=start==100*us&&end==300*us;
    }
    assert(first_life&&second_life&&!hull);
    assert(first.continuation.at("query_identity").at("scopes").json()==identity().at("scopes").json());
}

void test_no_frontier_cannot_be_granted_again() {
    auto store=chain_store(2);perfsage::analysis::DependencySource source(store);Value state=Value::object();
    auto first=call(source,make_request(),make_budget(32),identity(),execution(),state);
    assert(first.result.status==perfsage::analysis::DependencyStatus::ready);
    bool rejected=false;
    try {
        (void)call(source,make_request(),make_budget(32),identity(),
            execution(previous_map(first.continuation),2,1,selected()),state);
    } catch(const std::invalid_argument&) {rejected=true;}
    assert(rejected);
}

void test_query_transaction_preserves_foreign_state_and_rolls_back_failure() {
    auto store=chain_store();perfsage::analysis::DependencySource source(store);
    Value::Array payload;for(int i=0;i<1000;++i)payload.emplace_back(std::string(128,'x'));
    const Value foreign=Value::Object{{"saved_facts",std::move(payload)},{"grant",17}};
    Value state=Value::Object{{"foreign_budget",foreign},{"native_dependency_continuation",Value::Object{
        {"owner","source-owned"},{"queries",Value::Object{{"foreign-query",foreign}}}}}};
    const auto foreign_json=foreign.json();
    (void)call(source,make_request(),make_budget(32),identity(),execution(),state);
    assert(state.at("foreign_budget").json()==foreign_json);
    assert(state.at("native_dependency_continuation").at("owner").text()=="source-owned");
    assert(state.at("native_dependency_continuation").at("queries").at("foreign-query").json()==foreign_json);
    const auto committed=state.json();
    (void)call(source,make_request(),make_budget(32),identity(),execution(),state);
    assert(state.json()==committed); // A cached replay must not create a grant.
    auto root=prepare_frame({{0,0,100*us,0,0}},10);
    root.project=[](const DependencyNodeFacts&,const PerfsageFrameOutput&)->Value {throw std::bad_alloc();};
    bool rejected=false;
    try {
        auto builder=[](const DependencyNodeFacts& facts){
            return prepare_frame(facts.frame_states_ns,facts.thread_id,facts.start_ns,facts.end_ns);
        };
        (void)execute_dependency_investigation(source,make_request(),make_budget(32),std::move(root),builder,
            identity("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","new-query"),execution(),state);
    } catch(const std::bad_alloc&) {rejected=true;}
    assert(rejected&&state.json()==committed);
    for(auto initial:{Value(),Value(Value::Object{{"native_dependency_continuation",Value()}}),
            Value(Value::Object{{"native_dependency_continuation",Value::Object{{"queries",Value()}}}})}) {
        (void)call(source,make_request(),make_budget(32),identity(),execution(),initial);
        assert(std::get<Value::Object>(initial.at("native_dependency_continuation").at("queries").data).size()==1);
    }
}
}

int main() {
    try {
        test_incremental_resume_matches_uninterrupted_and_grants_once();
        test_direct_card_signature_replays_exact_receipt_and_grants_once();
        test_cancellation_preserves_receipt_and_allows_same_grant_retry();
        test_unselected_observation_retains_old_result();
        test_changed_snapshot_and_non_exact_lifecycle_scopes_are_rejected();
        test_same_tid_disjoint_lifetimes_are_persisted_as_exact_graphs();
        test_no_frontier_cannot_be_granted_again();
        test_query_transaction_preserves_foreign_state_and_rolls_back_failure();
        std::puts("native parallel task 3 continuation tests passed");
    } catch(const std::exception& error) {
        std::fprintf(stderr,"exception: %s\n",error.what());return 2;
    } catch(...) {std::fprintf(stderr,"unknown exception\n");return 3;}
}
