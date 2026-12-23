#include "analysis_dependencies.h"
#include "priority_semantics.h"
#include "unit_thread_work_observation.h"

#include "frame_execution_envelope.h"
#include "state_queries.h"
#include "state_source.h"

#include <algorithm>
#include <cctype>
#include <limits>
#include <map>
#include <numeric>
#include <regex>
#include <stdexcept>
#include <tuple>

extern "C" void perfsage_running_source_free(void*);

namespace perfsage::analysis {
namespace {
using I=std::int64_t;
using facts::Array;
using facts::Object;
using facts::Value;
constexpr I kMaxExact=9007199254740991LL;

struct Owned {
    void* value=nullptr;
    void (*release)(void*)=nullptr;
    explicit Owned(void (*free_fn)(void*)):release(free_fn){}
    ~Owned(){if(value&&release)release(value);}
    Owned(const Owned&)=delete;
    Owned& operator=(const Owned&)=delete;
    Owned(Owned&& other) noexcept:value(other.value),release(other.release){other.value=nullptr;}
    Owned& operator=(Owned&& other) noexcept {
        if(this!=&other){if(value&&release)release(value);value=other.value;release=other.release;other.value=nullptr;}
        return *this;
    }
};

struct NativeFailure:std::runtime_error {using std::runtime_error::runtime_error;};
struct Cancelled final {};
struct UnknownFrameStorage {
    std::array<I,24> plans{};
    std::array<I,2> wait_plan{};
    std::array<I,17> excluded{};
    PerfsageFrameOutput output{};
};
void require(int code,const char* stage) {
    if(code==2)throw NativeFailure(std::string(stage)+" unavailable or rejected");
    if(code)throw std::runtime_error(std::string(stage)+" failed: "+std::to_string(code));
}
void check_cancel(const DependencyRequest& request) {
    if(request.cancelled&&*request.cancelled)throw Cancelled{};
}
bool valid_span(I a,I b) {return a>=0&&b>a&&b<=kMaxExact;}

void bind_dependency_evidence(Value& finding,const Value& record) {
    if(!std::holds_alternative<Object>(finding.data)||!std::holds_alternative<Object>(record.data))return;
    const auto& blocker=record.at("top_blocker");
    if(!std::holds_alternative<Object>(blocker.data))return;
    if(blocker.at("thread_id").integer()<=0||blocker.at("contribution_ns").integer()<=0)return;
    const auto& worker=blocker.at("result");
    const auto bind=[&](Value& hypothesis) {
        if(!std::holds_alternative<Object>(hypothesis.data))return;
        const auto mechanism=hypothesis.at("mechanism").text();
        if(mechanism!="sleep_dependency"&&mechanism!="synchronous_wait")return;
        Value root;
        if(std::holds_alternative<Object>(worker.data))
            root=!worker.at("dependency_conclusion").null()?worker.at("dependency_conclusion"):
                worker.at("primary_conclusion").null()?worker:worker.at("primary_conclusion");
        if(!std::holds_alternative<Object>(root.data)||root.at("mechanism").null())root=Value();
        if(root.null())root=Object{{"mechanism","unknown"},{"status","insufficient"},
            {"reason","blocker_root_not_confirmed"}};
        // The child verdict describes the worker in isolation. The parent's
        // already calculated kernel witness additionally knows the waiter's
        // priority; never lose that context while binding a local child copy.
        const auto& relation=blocker.at("priority_relation");
        const bool has_priority_relation=std::holds_alternative<Object>(relation.data);
        const I priority_branch=has_priority_relation?relation.at("kernel_branch").integer():I(0);
        const auto local_mechanism=root.at("mechanism").text();
        // A dependency witness explains the parent wait. It must not replace
        // an already supported, more specific diagnosis of the worker itself.
        const bool local_specific=root.at("status").text()=="supported"&&
            local_mechanism!="unknown"&&local_mechanism!="cpu_scheduling_delay";
        if(local_specific&&has_priority_relation)root["dependency_priority_relation"]=relation;
        if(has_priority_relation&&relation.at("applied").integer()&&(priority_branch==1||priority_branch==2)&&
                (priority_branch==1||!local_specific||relation.at("impact_ns").integer()>root.at("impact_duration_ns").integer())) {
            const auto local=root;
            const char* mechanism=priority_branch==1?"priority_inversion":"cpu_scheduling_delay";
            root=Object{{"mechanism",mechanism},{"root_cause_id",mechanism},{"status","supported"},
                {"local_mechanism",local.at("mechanism")},{"local_root_cause",local},
                {"priority_relation",relation},{"impact_duration_ns",relation.at("impact_ns")},
                {"candidate_impact_ns",relation.at("impact_ns")}};
            root["reason"]=priority_branch==1?
                "parent native kernel supports priority inversion in this wait dependency":
                "parent native kernel supports CPU scheduling delay in this wait dependency";
        }
        Value detail=hypothesis.at("sleep_detail");
        if(!std::holds_alternative<Object>(detail.data))detail=Object{};
        const I impact=hypothesis.at("impact_duration_ns").integer(-1),observed=blocker.at("contribution_ns").integer();
        if(detail.at("blocked_function").null())
            detail["blocked_function"]=finding.at("thread_name").null()?Value("线程"):finding.at("thread_name");
        if(root.at("status").text()=="supported"||!std::holds_alternative<Object>(detail.at("root_cause").data)||
                detail.at("blocker_thread_id").integer(-1)!=blocker.at("thread_id").integer())
            detail["root_cause"]=std::move(root);
        detail["blocker_thread_id"]=blocker.at("thread_id");detail["blocker_thread_name"]=blocker.at("thread_name");
        if(std::holds_alternative<Object>(worker.data)&&
                std::holds_alternative<Object>(worker.at("blocker_state_observation").data))
            detail["blocker_state_observation"]=worker.at("blocker_state_observation");
        detail["observed_dependency_contribution_ns"]=observed;
        detail["contribution_ns"]=std::min(impact>=0?impact:hypothesis.at("observed_ns").integer(observed),observed);
        const auto* segments=std::get_if<Array>(&blocker.at("segment_contributions").data);
        detail["sleep_segment_count"]=I(segments?segments->size():0);
        detail["status"]=detail.at("root_cause").at("status").text()=="supported"?"supported":"insufficient";
        detail["reason"]="native_scoped_dependency_investigation";
        perfsage::unit::bind_blocking_running_fallback(hypothesis,detail);
        hypothesis["sleep_detail"]=std::move(detail);
    };
    if(!finding.at("primary_conclusion").null())bind(finding["primary_conclusion"]);
    else if(!finding.at("mechanism").null())bind(finding);
    if(std::holds_alternative<Array>(finding.at("hypotheses").data))
        for(auto& row:finding["hypotheses"].items())bind(row);
    if(std::holds_alternative<Array>(finding.at("frame_work_measurements").data))
        for(auto& row:finding["frame_work_measurements"].items())bind(row);
}

std::vector<I> column(const void* owner,I index) {
    const I* values=nullptr;std::size_t count=0;
    require(perfsage_trace_result_view(owner,index,&values,&count),"native query result view");
    return count?std::vector<I>(values,values+count):std::vector<I>();
}
std::vector<I> sleep_column(const void* plan,I node,I segment,I kind,I index) {
    const I* values=nullptr;std::size_t count=0;
    require(perfsage_sleep_source_view(plan,node,segment,kind,index,&values,&count),"Sleep source view");
    return count?std::vector<I>(values,values+count):std::vector<I>();
}
void add_checked(I& target,I value) {
    if(value<0||value>kMaxExact-target)throw NativeFailure("dependency duration overflow");
    target+=value;
}
std::string status_name(I status) {
    switch(status){case 0:return "ready";case 1:return "dependency_cycle";
    case 2:return "depth_budget_exhausted";case 3:return "node_budget_exhausted";
    default:return "dependency_unresolved";}
}
const char* state_name(I state) {
    static constexpr const char* names[]={"running","runnable","sleep","d","io"};
    return state>=0&&state<5?names[state]:"unknown";
}
const std::string& name_at(const facts::Store& store,I tid) {
    static const std::string empty;
    const auto* found=store.thread_name(tid);return found?*found:empty;
}
Value states_value(const std::array<I,5>& amounts) {
    Object result;for(I i=0;i<5;++i)result[state_name(i)]=amounts[static_cast<std::size_t>(i)];
    return result;
}

PreparedDependencyFrame unknown_frame(I tid,I maximum) {
    auto memory=std::make_shared<UnknownFrameStorage>();
    memory->output.plans=memory->plans.data();memory->output.wait_plan=memory->wait_plan.data();
    PreparedDependencyFrame prepared;prepared.lifetime=memory;prepared.output=memory->output;
    prepared.node.abi_version=1;prepared.node.tid=tid;prepared.node.waiting_tid=tid;
    prepared.node.child=-1;prepared.node.maximum=maximum;prepared.node.guard=1;
    prepared.node.excluded_mechanisms=memory->excluded.data();
    prepared.project=[](const DependencyNodeFacts&,const PerfsageFrameOutput&){
        return Value(Object{{"status","unknown"},{"causal_claim",false}});
    };
    return prepared;
}

struct WakeSourceRow {I tid=0;const facts::Wake* wake=nullptr;};
struct NativeWorld {
    Owned state_source{perfsage_state_source_free};
    Owned running_source{perfsage_running_source_free};
    Owned graph{perfsage_wait_graph_free};
    Owned sleep{perfsage_sleep_source_free};
    std::map<I,Owned> thread_handles;
    Owned query{perfsage_query_session_free};
    Owned investigation{perfsage_investigation_source_free};
    std::vector<WakeSourceRow> wakes;
    std::vector<unsigned char> d_wakes;
    const void* state_handle=nullptr;
    const void* running_handle=nullptr;
    std::map<I,I> query_positions,state_positions;
};

void register_world(const facts::Store& store,NativeWorld& world,const DependencyRequest& request,
        const DependencyThreadLookup& lookup,const void* shared_state,const void* shared_running) {
    std::vector<I> tids;std::vector<std::vector<I>> state_columns;
    std::vector<const I*> state_ptrs;std::vector<std::size_t> state_lengths;
    std::vector<I> reuse;
    tids.reserve(store.state_threads().size());state_columns.reserve(store.state_threads().size());
    for(const auto& item:store.state_threads()) {
        check_cancel(request);
        const auto tid=item.first;const auto& rows=item.second;
        tids.push_back(tid);
        if(shared_state)continue;
        state_columns.emplace_back();
        auto& packed=state_columns.back();packed.reserve(rows.size()*3);
        I previous_end=-1;
        for(const auto& row:rows) {
            if(!valid_span(row.start(),row.end())||row.kind<1||row.kind>5||row.start()<previous_end)
                throw NativeFailure("state source is outside the native query contract");
            previous_end=row.end();
            packed.insert(packed.end(),{row.start(),row.end(),I(row.kind-1)});
        }
    }
    if(shared_state) {world.state_handle=shared_state;world.running_handle=shared_running;}
    else {
        for(const auto& rows:state_columns){state_ptrs.push_back(rows.data());state_lengths.push_back(rows.size()/3);reuse.push_back(-1);}
        require(perfsage_state_source_update(nullptr,tids.data(),state_ptrs.data(),state_lengths.data(),
            reuse.data(),tids.size(),&world.state_source.value),"state source registration");
        require(perfsage_running_source_from_states(world.state_source.value,&world.running_source.value),
            "Running source registration");
        world.state_handle=world.state_source.value;world.running_handle=world.running_source.value;
    }

    // Python's serialized facts iterate wake maps by their string TID keys.
    // Reconstruct that stable order, then retain the original event order per TID.
    std::vector<I> wake_tids;for(const auto& item:store.wake_threads())wake_tids.push_back(item.first);
    std::stable_sort(wake_tids.begin(),wake_tids.end(),[](I a,I b){return std::to_string(a)<std::to_string(b);});
    for(I tid:wake_tids) {
        check_cancel(request);
        for(const auto& wake:store.wake_rows(tid)) {
            if(wake.wait_start<0||wake.waker()<0||wake.stamp<wake.wait_start)continue;
            if(wake.stamp>kMaxExact)throw NativeFailure("wake event is outside the native query contract");
            world.wakes.push_back({tid,&wake});
        }
    }
    std::vector<I> packed;packed.reserve(world.wakes.size()*6);
    std::vector<I> flags;flags.reserve(world.wakes.size()*2);
    for(std::size_t i=0;i<world.wakes.size();++i) {
        const auto& entry=world.wakes[i];const auto& wake=*entry.wake;
        packed.insert(packed.end(),{entry.tid,wake.wait_start,wake.stamp,wake.waker(),wake.line(),I(i)});
        world.d_wakes.push_back(wake.state==4);
        flags.insert(flags.end(),{I(i),I(wake.state==3)});
    }
    require(perfsage_wait_graph_from_source(world.state_handle,packed.data(),world.wakes.size(),
        &world.graph.value),"wait graph registration");
    std::vector<I>().swap(packed);

    std::vector<I> episodes;
    for(const auto& item:store.state_threads())for(std::size_t pos=0;pos<item.second.size();++pos) {
        const auto& state=item.second[pos];if(state.kind==3)
            episodes.insert(episodes.end(),{item.first,I(pos),state.start(),state.end()});
    }
    require(perfsage_sleep_source_create(world.graph.value,episodes.data(),episodes.size()/4,
        flags.data(),flags.size()/2,&world.sleep.value),"Sleep source registration");
    std::vector<I>().swap(flags);std::vector<I>().swap(episodes);

    std::vector<I> mapping;std::map<I,I> query_positions,state_positions;
    for(std::size_t pos=0;pos<tids.size();++pos)state_positions.emplace(tids[pos],I(pos));
    for(I tid:tids)query_positions.emplace(tid,I(query_positions.size()));
    world.query_positions=query_positions;world.state_positions=state_positions;
    world.query.value=perfsage::trace_query_session_lazy(tids,[&store,&world,lookup](I tid)->void* {
        // Scheduler evidence is independently queryable. A missing function
        // stack must not hide this thread from a measured wakeup dependency.
        const auto& functions=store.function_rows(tid);
        void* query_handle=nullptr;
        if(lookup){query_handle=lookup(tid);if(!query_handle)throw NativeFailure("borrowed native thread index unavailable");}
        else {
            const auto cached=world.thread_handles.find(tid);
            if(cached!=world.thread_handles.end())return cached->second.value;
            std::vector<I> calls;calls.reserve(functions.size()*8);std::map<std::string,I> names;
            for(std::size_t i=0;i<functions.size();++i) {
                const auto& row=functions[i];auto inserted=names.emplace(row.name(),I(names.size()));
                const I columns[]={row.start(),row.end(),I(i+1),row.parent<0?0:row.parent+1,I(i),
                    inserted.first->second,perfsage::non_stack_marker(row.name(),row.asynchronous)?I(0):
                        (perfsage::binder_transport_wrapper(row.name())||perfsage::unit::frame_execution_envelope(row.name()))?I(2):I(1),I(row.closed)};
                calls.insert(calls.end(),std::begin(columns),std::end(columns));
            }
            auto handle=Owned(perfsage_trace_thread_free);
            const auto position=world.state_positions.find(tid);
            if(position==world.state_positions.end())throw NativeFailure("thread scheduler index unavailable");
            require(perfsage_trace_thread_from_source(calls.data(),functions.size(),world.state_handle,
                std::size_t(position->second),&handle.value),"thread query registration");
            query_handle=handle.value;world.thread_handles.emplace(tid,std::move(handle));
        }
        return query_handle;
    });
    mapping.reserve(tids.size()*3);
    for(I tid:tids) {
        const auto q=query_positions.find(tid),s=state_positions.find(tid);
        mapping.insert(mapping.end(),{tid,q==query_positions.end()?-1:q->second,s==state_positions.end()?-1:s->second});
    }
    require(perfsage_investigation_source_open(world.sleep.value,world.query.value,world.running_handle,
        mapping.data(),mapping.size()/3,&world.investigation.value),"investigation source registration");
}

struct PlanData {
    std::vector<I> nodes,left,requests,ranges,groups,routing;
    std::vector<Owned> fact_owners;
    std::vector<std::vector<DependencyScopeFact>> scopes;
    std::vector<std::array<I,5>> queried_states;
    std::vector<Value> projected;
};

Value project_graph(const facts::Store& store,const NativeWorld& world,const void* plan,I node,I segment) {
    auto nodes=sleep_column(plan,node,segment,0,0),edges=sleep_column(plan,node,segment,0,1),
         frontier=sleep_column(plan,node,segment,0,2),truncated=sleep_column(plan,node,segment,0,3);
    if(nodes.size()%9||edges.size()%6||frontier.size()%4||truncated.size()!=1)
        throw NativeFailure("invalid wait graph result shape");
    Array output_nodes,output_edges,output_frontier;
    for(std::size_t i=0;i<nodes.size();i+=9) {
        output_nodes.emplace_back(Object{{"thread_id",nodes[i]},{"thread_name",name_at(store,nodes[i])},
            {"start_ns",nodes[i+1]},{"end_ns",nodes[i+2]},{"depth",nodes[i+3]},
            {"states_ns",states_value({nodes[i+4],nodes[i+5],nodes[i+6],nodes[i+7],nodes[i+8]})}});
    }
    for(std::size_t i=0;i<edges.size();i+=6) {
        const auto event_index=edges[i];if(event_index<0||std::size_t(event_index)>=world.wakes.size())
            throw NativeFailure("wait graph event identity is unavailable");
        const auto& wake=*world.wakes[std::size_t(event_index)].wake;
        output_edges.emplace_back(Object{{"wakee_tid",edges[i+1]},{"waker_tid",edges[i+2]},
            {"start_ns",edges[i+3]},{"end_ns",edges[i+4]},{"depth",edges[i+5]},
            {"wait_state",wake.state==3?"sleep":wake.state==4?"d":wake.state==5?"io":"unknown"},
            {"relation","observed_wakeup_source"},{"causal_claim",false},
            {"source_lines",Array{Value(wake.wait_line()),Value(wake.line())}}});
    }
    for(std::size_t i=0;i<frontier.size();i+=4)
        output_frontier.emplace_back(Object{{"thread_id",frontier[i]},{"thread_name",name_at(store,frontier[i])},
            {"start_ns",frontier[i+1]},{"end_ns",frontier[i+2]},{"depth",frontier[i+3]}});
    const bool cut=truncated[0]!=0;
    return Object{{"nodes",std::move(output_nodes)},{"edges",std::move(output_edges)},
        {"frontier",std::move(output_frontier)},{"truncated",cut},
        {"status",cut?"budget_exhausted":edges.empty()?"no_observed_wakeup_source":"observed_sources"},
        {"causal_claim",false}};
}

Value project_rank(const facts::Store& store,const void* plan,I node,I segment) {
    const auto ranked=sleep_column(plan,node,segment,1,0),spans=sleep_column(plan,node,segment,1,1);
    if(ranked.size()%8||spans.size()%3)throw NativeFailure("invalid wake ranking result shape");
    Array result;for(std::size_t i=0;i<ranked.size();i+=8)
        result.emplace_back(Object{{"thread_id",ranked[i]},{"thread_name",name_at(store,ranked[i])},
            {"depth",ranked[i+1]},{"direct",ranked[i+2]!=0},{"responsibility_ns",ranked[i+3]},
            {"delegated_ns",ranked[i+4]},{"contribution_ns",ranked[i+5]},
            {"analysis_start_ns",ranked[i+6]},{"analysis_end_ns",ranked[i+7]},
            {"intervals",Array{}}});
    for(std::size_t i=0;i<spans.size();i+=3) {
        if(spans[i]<0||std::size_t(spans[i])>=result.size())throw NativeFailure("invalid wake ranking interval");
        result[std::size_t(spans[i])]["intervals"].push(Value(Object{{"start_ns",spans[i+1]},{"end_ns",spans[i+2]}}));
    }
    return result;
}

Value project_node(const facts::Store& store,const NativeWorld& world,const void* plan,
        I id,const std::vector<I>& node_rows,I minimum_ns) {
    const auto offset=std::size_t(id)*6;
    if(offset+5>=node_rows.size())throw NativeFailure("invalid Sleep node identity");
    const I tid=node_rows[offset+1],status=node_rows[offset+4];
    if(status) return Object{{"minimum_duration_ns",minimum_ns},{"segments",Array{}},{"blocker_ranking",Array{}},
        {"top_blocker",Value()},{"status",status_name(status)},{"skipped_short_sleep_count",I(0)}};
    const auto skipped=sleep_column(plan,id,-1,1,0),states=sleep_column(plan,id,-1,1,1),
        episodes=sleep_column(plan,id,-1,1,2),dominant=sleep_column(plan,id,-1,1,3);
    if(skipped.size()!=1||states.size()!=5||episodes.size()%3||dominant.size()!=1)
        throw NativeFailure("invalid Sleep node evidence shape");
    Array segments;std::vector<std::pair<std::size_t,std::array<I,8>>> raw_rank_rows;
    for(std::size_t i=0;i<episodes.size();i+=3) {
        const I position=episodes[i],a=episodes[i+1],b=episodes[i+2];
        Array lines;const auto& thread_states=store.state_rows(tid);
        if(position>=0&&std::size_t(position)<thread_states.size()) {
            lines.emplace_back(thread_states[std::size_t(position)].line());
            lines.emplace_back(thread_states[std::size_t(position)].end_line());
        }
        auto graph=project_graph(store,world,plan,id,I(i/3));
        const auto native_ranks=sleep_column(plan,id,I(i/3),1,0);
        if(native_ranks.size()%8)throw NativeFailure("invalid segment wake rank shape");
        for(std::size_t r=0;r<native_ranks.size();r+=8) {
            std::array<I,8> row{};std::copy_n(native_ranks.data()+r,8,row.data());
            raw_rank_rows.push_back({i/3,row});
        }
        auto ranking=project_rank(store,plan,id,I(i/3));
        Value top=ranking.items().empty()?Value():ranking.items().front();
        segments.emplace_back(Object{{"start_ns",a},{"end_ns",b},{"duration_ns",b-a},
            {"source_lines",std::move(lines)},{"wakeup_source_graph",std::move(graph)},
            {"blocker_ranking",std::move(ranking)},{"top_blocker",std::move(top)}});
    }
    const auto grouped=sleep_column(plan,id,-1,0,0),intervals=sleep_column(plan,id,-1,0,1),
        members=sleep_column(plan,id,-1,0,2),order=sleep_column(plan,id,-1,0,3);
    if(grouped.size()%7||intervals.size()%3||members.size()%2||order.size()%1)
        throw NativeFailure("invalid Sleep aggregate result shape");
    if(order.size()!=episodes.size()/3)throw NativeFailure("invalid Sleep segment order");
    Array ordered_segments;for(const auto source:order) {
        if(source<0||std::size_t(source)>=segments.size())throw NativeFailure("invalid Sleep segment order index");
        ordered_segments.push_back(std::move(segments[std::size_t(source)]));
    }
    Array blockers;for(std::size_t i=0;i<grouped.size();i+=7) {
        const I representative=grouped[i+6];Object blocker{{"thread_id",grouped[i]},{"thread_name",name_at(store,grouped[i])},
            {"depth",grouped[i+1]},{"direct",grouped[i+2]!=0},{"responsibility_ns",grouped[i+3]},
            {"delegated_ns",grouped[i+4]},{"contribution_ns",grouped[i+5]},{"intervals",Array{}},
            {"segment_contributions",Array{}},{"representative_segment",Value()}};
        if(representative>=0&&std::size_t(representative)<raw_rank_rows.size()) {
            const auto& selected=raw_rank_rows[std::size_t(representative)];
            const auto p=selected.first*3;const auto& rank=selected.second;
            blocker["representative_segment"]=Object{{"start_ns",episodes[p+1]},{"end_ns",episodes[p+2]},
                {"contribution_ns",rank[5]}};
        }
        blockers.emplace_back(std::move(blocker));
    }
    for(std::size_t i=0;i<intervals.size();i+=3) {
        if(intervals[i]<0||std::size_t(intervals[i])>=blockers.size())throw NativeFailure("invalid Sleep aggregate interval");
        blockers[std::size_t(intervals[i])]["intervals"].push(Value(Object{{"start_ns",intervals[i+1]},{"end_ns",intervals[i+2]}}));
    }
    for(std::size_t i=0;i<members.size();i+=2) {
        const I group=members[i],member=members[i+1];
        if(group<0||std::size_t(group)>=blockers.size()||member<0||std::size_t(member)>=raw_rank_rows.size())
            throw NativeFailure("invalid Sleep aggregate membership");
        const auto g=std::size_t(group);
        if(member>=0&&std::size_t(member)<raw_rank_rows.size()) {
            const auto& selected=raw_rank_rows[std::size_t(member)];const auto p=selected.first*3;
            blockers[g]["segment_contributions"].push(Value(Object{{"start_ns",episodes[p+1]},
                {"end_ns",episodes[p+2]},{"contribution_ns",selected.second[5]}}));
        }
    }
    Value top=blockers.empty()?Value():blockers.front();
    if(!top.null()) top["states_ns"]=states_value({states[0],states[1],states[2],states[3],states[4]});
    const std::string status_name_value=blockers.empty()?"dependency_unresolved":"ready";
    return Object{{"minimum_duration_ns",minimum_ns},{"segments",std::move(ordered_segments)},
        {"blocker_ranking",std::move(blockers)},{"top_blocker",std::move(top)},
        {"dominant_state",dominant[0]>=0?Value(state_name(dominant[0])):Value()},
        {"status",status_name_value},{"skipped_short_sleep_count",skipped[0]}};
}

void set_wait_facts(PerfsageFrameNode& frame,std::array<I,7>& wait,const DependencyNodeFacts* facts,
        bool has_child,bool joint_scope,I depth) {
    wait={0,I(has_child),I(facts&&!facts->sleep_evidence.at("segments").items().empty()),0,0,
        I(joint_scope),-1};
    if(facts) {
        const auto& top=facts->sleep_evidence.at("top_blocker");
        if(!top.null()) {
            wait[4]=top.at("contribution_ns").integer();
            wait[6]=top.at("thread_id").integer(-1);
        }
    }
    frame.wait_facts=wait.data();frame.maximum=depth;
}

bool ascii_equal_at(const std::string& text,std::size_t position,const char* expected,std::size_t length) {
    if(position+length>text.size())return false;
    for(std::size_t i=0;i<length;++i)
        if(std::tolower(static_cast<unsigned char>(text[position+i]))!=
                std::tolower(static_cast<unsigned char>(expected[i])))return false;
    return true;
}

bool digits_id(const std::string& text,std::size_t position,I& id) {
    while(position<text.size()&&std::isspace(static_cast<unsigned char>(text[position])))++position;
    const auto first=position;while(position<text.size()&&std::isdigit(static_cast<unsigned char>(text[position])))++position;
    if(first==position)return false;
    if(position<text.size()&&(std::isalnum(static_cast<unsigned char>(text[position]))||text[position]=='_'))return false;
    try{id=std::stoll(text.substr(first,position-first));}catch(...){return false;}
    return true;
}
I app_frame_id(const std::string& name) {
    std::size_t p=0;while(p<name.size()&&std::isspace(static_cast<unsigned char>(name[p])))++p;
    if(ascii_equal_at(name,p,"H:",2))p+=2;
    std::size_t length=0;
    if(ascii_equal_at(name,p,"Choreographer#doFrame",21))length=21;
    else if(ascii_equal_at(name,p,"Choreographer.doFrame",21))length=21;
    else if(ascii_equal_at(name,p,"doFrame",7))length=7;
    if(!length)return -1;
    p+=length;if(p<name.size()&&!std::isspace(static_cast<unsigned char>(name[p])))return -1;
    I value=-1;return digits_id(name,p,value)?value:-1;
}
I render_frame_id(const std::string& name) {
    for(std::size_t p=0;p<name.size();++p) {
        // Every supported token starts with s/d. Keep locale-sensitive bytes
        // on the original path, and leave prefixes/numeric bounds unchanged.
        const auto first=static_cast<unsigned char>(name[p]);
        if(first<128&&first!='s'&&first!='S'&&first!='d'&&first!='D')continue;
        if(p&&!(name[p-1]=='#'||name[p-1]=='.'||name[p-1]==':'||name[p-1]==' '))continue;
        std::size_t length=0;
        if(ascii_equal_at(name,p,"syncAndDrawFrame",16))length=16;
        else if(ascii_equal_at(name,p,"drawFrames",10))length=10;
        else if(ascii_equal_at(name,p,"drawFrame",9))length=9;
        if(!length)continue;
        I value=-1;if(digits_id(name,p+length,value))return value;
    }
    return -1;
}

DependencyResult run_root_only(PreparedDependencyFrame root,const DependencyRequest& request,
        const DependencyBudget& budget,std::string detail,DependencyStatus status,bool root_unknown=false) {
    DependencyResult result;result.status=status;result.detail=std::move(detail);
    result.remaining_nodes=budget.remaining_nodes?*budget.remaining_nodes:budget.max_nodes;
    DependencyNodeFacts root_facts=root.facts;root_facts.thread_id=request.thread_id;
    root_facts.start_ns=request.start_ns;root_facts.end_ns=request.end_ns;
    root_facts.sleep_evidence=Object{{"segments",Array{}},{"top_blocker",Value()}};
    std::array<I,7> wait{};set_wait_facts(root.node,wait,&root_facts,false,request.joint_frame_scope,budget.max_depth);
    PerfsageFrameOutput output=root.output;PerfsageFrameNode node=root.node;node.child=-1;
    root_unknown=root_unknown||!root_facts.evidence_available;
    if(root_unknown)node.guard=1;
    node.wait_facts=wait.data();PerfsageFrameOutput outputs[1]{output};PerfsageFrameNode nodes[1]{node};
    std::array<I,1> order{};std::size_t ordered=0;void* owner=nullptr;
    PerfsageFrameRequest frame{nodes,1,request.ancestry,request.ancestry_count,outputs,order.data(),&ordered};
    const auto code=perfsage::analyze_frames_with_impact_threshold(&frame,1,request.conclusion_minimum_ns,&owner,
        request.wait_admission_minimum_ns);
    if(code) {
        result.primary_conclusion=Object{{"status","unknown"},{"causal_claim",false},
            {"reason","root frame evidence is unavailable"}};
        result.investigation=Object{{"status","dependency_unresolved"},{"causal_claim",false}};
        return result;
    }
    Owned calculated(perfsage_frames_result_free);calculated.value=owner;
    if(root_unknown)result.primary_conclusion=Object{{"status","unknown"},{"causal_claim",false},
        {"reason",result.detail}};
    else if(root.project)result.primary_conclusion=root.project(root_facts,outputs[0]);
    result.investigation=Object{{"status",status==DependencyStatus::cancelled?"cancelled":"dependency_unresolved"},
        {"causal_claim",false}};
    return result;
}
}

struct DependencySource::Impl {
    const facts::Store& store;
    std::unique_ptr<NativeWorld> world;
    DependencyThreadLookup lookup;
    const void* state_source=nullptr;
    const void* running_source=nullptr;
    Impl(const facts::Store& value,DependencyThreadLookup callback,const void* state,const void* running)
        :store(value),lookup(std::move(callback)),state_source(state),running_source(running) {
        if(bool(state)!=bool(running))throw std::invalid_argument("dependency scheduler indexes must be supplied together");
    }
};
DependencySource::DependencySource(const facts::Store& store,DependencyThreadLookup lookup,
        const void* state,const void* running):impl_(std::make_unique<Impl>(store,std::move(lookup),state,running)){}
DependencySource::~DependencySource()=default;

DependencyResult analyze_dependencies(DependencySource& source,const DependencyRequest& request,
        const DependencyBudget& budget,PreparedDependencyFrame root,const DependencyFrameBuilder& builder) {
    return analyze_dependencies_with_resume(source,request,budget,std::move(root),builder,nullptr,0);
}

DependencyResult continue_dependencies(DependencySource& source,const DependencyRequest& request,
        const DependencyBudget& budget,PreparedDependencyFrame root,const DependencyFrameBuilder& builder,
        const std::vector<DependencyWaitGraphState>& graph_states,I additional_graph_nodes) {
    return analyze_dependencies_with_resume(source,request,budget,std::move(root),builder,
        &graph_states,additional_graph_nodes);
}

DependencyResult analyze_dependencies(const facts::Store& store,const DependencyRequest& request,
        const DependencyBudget& budget,PreparedDependencyFrame root,const DependencyFrameBuilder& builder) {
    DependencySource source(store);
    return analyze_dependencies(source,request,budget,std::move(root),builder);
}

DependencyResult analyze_dependencies_with_resume(DependencySource& source,const DependencyRequest& request,
        const DependencyBudget& budget,PreparedDependencyFrame root,const DependencyFrameBuilder& builder,
        const std::vector<DependencyWaitGraphState>* resume_graphs,I additional_graph_nodes) {
    const auto& store=source.impl_->store;
    if(request.thread_id<=0||!valid_span(request.start_ns,request.end_ns)||budget.max_depth<0||budget.max_depth>64||
            budget.max_nodes<0||budget.max_nodes>1000000||budget.minimum_sleep_ns<0||
            budget.graph_depth<0||budget.graph_nodes<0||request.scope_count>1000000||
            (request.scope_count&&!request.scopes)||(request.ancestry_count&&!request.ancestry)||
            additional_graph_nodes<0||additional_graph_nodes>1000000||(!resume_graphs&&additional_graph_nodes))
        throw std::invalid_argument("invalid dependency analysis request");
    for(std::size_t i=0;i<request.scope_count;++i)
        if(!valid_span(request.scopes[i*2],request.scopes[i*2+1]))throw std::invalid_argument("invalid dependency scope");
    for(std::size_t i=0;i<request.ancestry_count;++i)if(request.ancestry[i]<=0)
        throw std::invalid_argument("invalid dependency ancestry");
    const I initial_budget=budget.remaining_nodes?*budget.remaining_nodes:budget.max_nodes;
    if(initial_budget<0||initial_budget>1000000)throw std::invalid_argument("invalid remaining dependency budget");
    if(request.cancelled&&*request.cancelled) {
        DependencyResult result;result.status=DependencyStatus::cancelled;
        result.remaining_nodes=initial_budget;result.detail="dependency analysis cancelled";
        result.investigation=Object{{"status","cancelled"},{"causal_claim",false}};return result;
    }
    if(!root.facts.evidence_available)
        return run_root_only(std::move(root),request,budget,"root frame evidence is unavailable",
            DependencyStatus::unresolved,true);
    if(store.state_rows(request.thread_id).empty())
        return run_root_only(std::move(root),request,budget,"root scheduler facts are unavailable",
            DependencyStatus::unresolved,true);

    try {
        if(!source.impl_->world){
            auto indexed=std::make_unique<NativeWorld>();register_world(store,*indexed,request,
                source.impl_->lookup,source.impl_->state_source,source.impl_->running_source);
            check_cancel(request);source.impl_->world=std::move(indexed);
        }
        auto& world=*source.impl_->world;check_cancel(request);
        Owned plan(perfsage_sleep_source_plan_free);
        PerfsageSleepExecution execution{};execution.source_session=world.investigation.value;
        execution.tid=request.thread_id;execution.start=request.start_ns;execution.end=request.end_ns;
        execution.scopes=request.scopes;execution.scope_count=request.scope_count;
        execution.ancestry=request.ancestry;execution.ancestry_count=request.ancestry_count;
        execution.depth=budget.max_depth;execution.budget=initial_budget;execution.minimum=budget.minimum_sleep_ns;
        execution.graph_depth=budget.graph_depth;execution.graph_nodes=budget.graph_nodes;
        std::vector<PerfsageWaitGraphState> native_resume;
        if(resume_graphs) {
            native_resume.reserve(resume_graphs->size());
            for(const auto& state:*resume_graphs) {
                if(state.nodes.size()%9||state.edges.size()%6||state.frontier.size()%4||
                        state.ranking.size()%8||state.contribution_spans.size()%3)
                    throw NativeFailure("invalid saved wait graph column shape");
                native_resume.push_back({state.thread_id,state.start_ns,state.end_ns,
                    state.nodes.data(),state.nodes.size()/9,state.edges.data(),state.edges.size()/6,
                    state.frontier.data(),state.frontier.size()/4,state.ranking.data(),state.ranking.size()/8,
                    state.contribution_spans.data(),state.contribution_spans.size()/3,state.truncated});
            }
        }
        int execution_code;
        if(request.d_wait_root) {
            perfsage::DWaitRoot d_root{{},world.d_wakes};
            const auto& states=store.state_rows(request.thread_id);
            auto it=std::lower_bound(states.begin(),states.end(),request.start_ns,
                [](const auto& state,I start){return state.end()<=start;});
            for(;it!=states.end()&&it->start()<request.end_ns;++it)
                if(it->kind==4)d_root.episodes.push_back({I(it-states.begin()),it->start(),it->end()});
            execution_code=perfsage::execute_d_wait(&execution,d_root,native_resume.data(),native_resume.size(),
                resume_graphs?additional_graph_nodes:-1,&plan.value);
        } else execution_code=resume_graphs?
            perfsage_sleep_source_continue(&execution,native_resume.data(),native_resume.size(),
                additional_graph_nodes,&plan.value):
            perfsage_sleep_source_execute(&execution,&plan.value);
        if(execution_code==2&&resume_graphs)
            throw std::invalid_argument("saved dependency continuation does not match the current Sleep plan");
        if(execution_code==2)
            return run_root_only(std::move(root),request,budget,"dependency facts are incomplete",DependencyStatus::unresolved);
        check_cancel(request);require(execution_code,"SleepExecution");

        PlanData data;
        data.nodes=sleep_column(plan.value,-1,-1,0,0);data.left=sleep_column(plan.value,-1,-1,0,1);
        data.requests=sleep_column(plan.value,-1,-1,0,2);data.ranges=sleep_column(plan.value,-1,-1,0,3);
        data.groups=sleep_column(plan.value,-1,-1,0,4);data.routing=sleep_column(plan.value,-1,-1,0,5);
        if(data.nodes.size()%6||data.left.size()!=1||data.ranges.size()!=data.nodes.size()/3||
                data.groups.size()%2||data.routing.size()!=data.requests.size()/5*2)
            throw NativeFailure("invalid SleepExecution plan shape");
        data.fact_owners.reserve(data.groups.size()/2);
        for(std::size_t group=0;group<data.groups.size()/2;++group) {
            auto fact=Owned(perfsage_trace_result_free);
            require(perfsage_sleep_source_take_fact(plan.value,group,&fact.value),"SleepExecution fact transfer");
            data.fact_owners.push_back(std::move(fact));
        }
        const auto count=data.nodes.size()/6;data.scopes.resize(count);data.queried_states.resize(count);
        if(!count)throw NativeFailure("SleepExecution returned no root node");
        data.projected.reserve(count);
        for(std::size_t i=0;i<count;++i)
            data.projected.emplace_back(project_node(store,world,plan.value,I(i),data.nodes,budget.minimum_sleep_ns));
        for(std::size_t request_index=0;request_index<data.requests.size()/5;++request_index) {
            const auto* row=data.requests.data()+request_index*5;
            const auto* route=data.routing.data()+request_index*2;
            if(row[0]<0||std::size_t(row[0])>=count||route[0]<0||std::size_t(route[0])>=data.fact_owners.size()||
                    route[1]<0||data.groups[std::size_t(route[0])*2]!=row[1])
                throw NativeFailure("invalid SleepExecution fact routing");
            data.scopes[std::size_t(row[0])].push_back({row[2],row[3],data.fact_owners[std::size_t(route[0])].value,
                std::size_t(route[1]),row[4]});
        }
        std::vector<I> queried_unknown(count,0);Array quality_gaps;
        for(std::size_t node=0;node<count;++node)for(const auto& scope:data.scopes[node]) {
            const auto values=column(scope.query_result,0);const auto base=scope.query_index*6;
            if(base+5>=values.size())throw NativeFailure("dependency state query is incomplete");
            for(std::size_t state=0;state<5;++state)add_checked(data.queried_states[node][state],values[base+state]);
            add_checked(queried_unknown[node],values[base+5]);
        }
        for(std::size_t node=0;node<count;++node) {
            const auto first=data.ranges[node*2],request_count=data.ranges[node*2+1];
            if(first<0||request_count<0||std::size_t(first+request_count)>data.requests.size()/5)
                throw NativeFailure("invalid SleepExecution request range");
            if(request_count==0&&!data.projected[node].at("top_blocker").null()) {
                data.projected[node]["status"]="dependency_unresolved";
                data.projected[node]["top_blocker"]["result"]=Object{{"status","unknown"},
                    {"reason","blocker scheduler facts are unavailable"},{"causal_claim",false}};
            }
        }

        std::vector<PreparedDependencyFrame> frames;std::vector<DependencyNodeFacts> frame_facts;
        std::vector<std::array<I,7>> wait_storage;std::vector<std::size_t> plan_to_frame(count,std::numeric_limits<std::size_t>::max());
        std::vector<std::size_t> next_frame(count,std::numeric_limits<std::size_t>::max());
        frames.reserve(count+1);frame_facts.reserve(count+1);wait_storage.reserve(count+1);
        frames.push_back(root);plan_to_frame[0]=0;
        for(std::size_t parent=0;parent<count;++parent) {
            check_cancel(request);
            if(data.scopes[parent].empty())continue;
            const auto parent_off=parent*6;const I child_id=data.nodes[parent_off+5];
            const I first_request=data.ranges[parent*2],request_count=data.ranges[parent*2+1];
            if(first_request<0||request_count<=0||std::size_t(first_request+request_count)>data.requests.size()/5)
                throw NativeFailure("invalid SleepExecution request range");
            const I next_tid=data.requests[std::size_t(first_request)*5+1];
            if(child_id>=0) {
                if(std::size_t(child_id)>=count||data.nodes[std::size_t(child_id)*6+1]!=next_tid)
                    throw NativeFailure("SleepExecution child identity mismatch");
            }
            for(I r=0;r<request_count;++r)
                if(data.requests[(std::size_t(first_request)+std::size_t(r))*5+1]!=next_tid)
                    throw NativeFailure("SleepExecution request changes blocker identity");
            DependencyNodeFacts facts{};facts.plan_node=child_id;facts.thread_id=next_tid;
            facts.start_ns=data.scopes[parent].front().start_ns;facts.end_ns=data.scopes[parent].back().end_ns;
            if(child_id>=0) {
                const auto off=std::size_t(child_id)*6;facts.start_ns=data.nodes[off+2];facts.end_ns=data.nodes[off+3];
                facts.status=data.nodes[off+4];facts.child_plan_node=data.nodes[off+5];
                const auto ev=sleep_column(plan.value,child_id,-1,1,1);
                if(ev.size()==5)for(std::size_t s=0;s<5;++s)facts.states_ns[s]=ev[s];
                const auto dominant=sleep_column(plan.value,child_id,-1,1,3);
                if(dominant.size()==1)facts.dominant_state=dominant[0];
                const auto skipped=sleep_column(plan.value,child_id,-1,1,0);
                if(skipped.size()==1)facts.skipped_short_sleep_count=skipped[0];
                facts.sleep_evidence=data.projected[std::size_t(child_id)];
            } else {
                facts.status=0;facts.sleep_evidence=Object{{"status","no_further_dependency"},
                    {"segments",Array{}},{"blocker_ranking",Array{}},{"top_blocker",Value()}};
            }
            facts.scopes=data.scopes[parent];facts.states_ns=data.queried_states[parent];
            facts.unknown_ns=queried_unknown[parent];facts.evidence_available=true;
            facts.frame_states_ns=facts.states_ns;facts.frame_states_ns[2]=0;
            facts.dominant_state=I(std::distance(facts.states_ns.begin(),
                std::max_element(facts.states_ns.begin(),facts.states_ns.end())));
            PreparedDependencyFrame prepared;
            if(builder)prepared=builder(facts);
            else prepared=unknown_frame(next_tid,budget.max_depth);
            if(!prepared.node.abi_version)throw NativeFailure("dependency frame builder returned an empty node");
            prepared.node.tid=next_tid;prepared.node.waiting_tid=next_tid;prepared.node.child=-1;
            if(!prepared.project)prepared.project=[](const DependencyNodeFacts&,const PerfsageFrameOutput&){
                return Value(Object{{"status","unknown"},{"causal_claim",false}});
            };
            const auto frame_index=frames.size();frames.push_back(std::move(prepared));
            frame_facts.push_back(std::move(facts));
            next_frame[parent]=frame_index;
            if(child_id>0)plan_to_frame[std::size_t(child_id)]=frame_index;
            // A selected blocker without another Sleep node still has a valid
            // frame conclusion; it simply terminates the dependency path.
        }
        wait_storage.resize(frames.size());
        // Backing arrays are allocated once, before any frame stores pointers
        // into them, and live through the frame-kernel call.
        DependencyNodeFacts root_facts=root.facts;root_facts.evidence_available=true;
        root_facts.plan_node=0;root_facts.thread_id=request.thread_id;
        root_facts.start_ns=request.start_ns;root_facts.end_ns=request.end_ns;
        root_facts.status=data.nodes[4];root_facts.child_plan_node=data.nodes[5];
        root_facts.sleep_evidence=data.projected[0];
        set_wait_facts(frames[0].node,wait_storage[0],&root_facts,
            !data.scopes[0].empty(),request.joint_frame_scope,budget.max_depth);
        for(std::size_t i=1;i<frames.size();++i) {
            auto& facts=frame_facts[i-1];const I plan_id=facts.plan_node;
            const bool has_next=plan_id>=0&&!data.scopes[std::size_t(plan_id)].empty();
            set_wait_facts(frames[i].node,wait_storage[i],plan_id>=0?&facts:nullptr,has_next,false,budget.max_depth);
        }
        frames[0].node.tid=request.thread_id;frames[0].node.waiting_tid=request.thread_id;
        frames[0].node.child=next_frame[0]!=std::numeric_limits<std::size_t>::max()?I(next_frame[0]):-1;
        for(std::size_t plan_id=0;plan_id<count;++plan_id) {
            if(plan_to_frame[plan_id]==std::numeric_limits<std::size_t>::max())continue;
            auto& frame=frames[plan_to_frame[plan_id]].node;
            frame.child=next_frame[plan_id]!=std::numeric_limits<std::size_t>::max()?I(next_frame[plan_id]):-1;
        }
        for(auto& frame:frames)if(frame.bind_blocker&&frame.node.child>=0){
            const auto child=std::size_t(frame.node.child);
            if(child>=frames.size()||child==0)throw NativeFailure("invalid child evidence binding");
            frame.bind_blocker(frame_facts[child-1],frames[child].node.auxiliary);
        }
        if(request.cancelled&&*request.cancelled)throw Cancelled{};
        std::vector<PerfsageFrameNode> nodes;std::vector<PerfsageFrameOutput> outputs;
        nodes.reserve(frames.size());outputs.reserve(frames.size());
        for(auto& frame:frames){nodes.push_back(frame.node);outputs.push_back(frame.output);}
        std::vector<I> order(frames.size());std::size_t order_count=0;Owned calculated(perfsage_frames_result_free);
        PerfsageFrameRequest frame_request{nodes.data(),nodes.size(),request.ancestry,request.ancestry_count,
            outputs.data(),order.data(),&order_count};
        require(perfsage::analyze_frames_with_impact_threshold(&frame_request,1,request.conclusion_minimum_ns,&calculated.value,
            request.wait_admission_minimum_ns),"dependency frame kernel");
        check_cancel(request);

        std::vector<Value> conclusions(frames.size());
        for(std::size_t i=0;i<frames.size();++i) {
            if(!outputs[i].active) {
                const auto& facts=i?frame_facts[i-1]:root_facts;
                Object states;constexpr const char* names[]={"running","runnable","sleep","d","io"};
                for(std::size_t state=0;state<5;++state)states[names[state]]=facts.states_ns[state];
                conclusions[i]=Object{{"status","not_checked"},{"reason","dependency_node_not_executed"},
                    {"causal_claim",false},{"thread_id",facts.thread_id},{"states_ns",std::move(states)},
                    {"unknown_ns",facts.unknown_ns},{"primary_conclusion",Object{{"mechanism","unknown"},
                        {"status","insufficient"},{"reason","dependency_node_not_executed"}}}};
            }
            else if(frames[i].project)conclusions[i]=frames[i].project(i?frame_facts[i-1]:root_facts,outputs[i]);
            else conclusions[i]=Object{{"status","unknown"},{"causal_claim",false}};
        }
        Array records(count);I contributor_nodes=0;bool contributor_gap=false;
        for(std::size_t rev=count;rev>0;--rev) {
            const auto i=rev-1;Value record=data.projected[i];
            const I first=data.ranges[i*2],scope_count=data.ranges[i*2+1];
            if(scope_count>0) {
                if(first<0||scope_count<0||std::size_t(first+scope_count)>data.requests.size()/5)
                    throw NativeFailure("invalid SleepExecution result range");
                if(next_frame[i]==std::numeric_limits<std::size_t>::max()) {
                    record["top_blocker"]["result"]=Object{{"status","unknown"},{"causal_claim",false}};
                } else {
                    const auto frame_index=next_frame[i];
                    Value child=conclusions[frame_index];
                    const I child_id=data.nodes[i*6+5];
                    if(std::holds_alternative<Object>(child.data)&&child_id>=0&&std::size_t(child_id)<records.size())
                    {
                        child["sleep_investigation"]=records[std::size_t(child_id)];
                        bind_dependency_evidence(child,records[std::size_t(child_id)]);
                    }
                    else if(child.null())child=Object{{"status","unknown"},{"causal_claim",false}};
                    // Bind the exact kernel-selected state, rather than selecting
                    // again from the child's published primary or formatted text.
                    const auto chosen=perfsage::select_dependency_state(outputs[frame_index].verdicts,
                        outputs[frame_index].plans[0],request.wait_admission_minimum_ns>=0?
                            request.wait_admission_minimum_ns:request.conclusion_minimum_ns);
                    static const char* state_names[]={"running","runnable","sleep","d","io"};
                    const auto& selection=child.at("native_scheduler_selection");
                    const auto* branches=std::holds_alternative<Object>(selection.data)?
                        std::get_if<Array>(&selection.at("branches").data):nullptr;
                    if(chosen>=0&&branches)for(const auto& branch:*branches)
                        if(branch.at("scheduler_state").text()==state_names[chosen]) {
                            child["dependency_conclusion"]=branch;break;
                        }
                    record["top_blocker"]["result"]=std::move(child);
                    const auto parent_frame=plan_to_frame[i];
                    if(parent_frame<frames.size()) {
                        const auto& parent=frames[parent_frame].node;
                        const auto& output=outputs[parent_frame];
                        if(parent.auxiliary&&!parent.guard&&output.active&&
                                output.wait_plan[0]==2&&!output.wait_plan[1]&&parent.child>=0) {
                            const auto& auxiliary=*parent.auxiliary;
                            const auto* flags=auxiliary.priority_flags;
                            const I selected=output.priority_choices[1];
                            Value blocker_priority;
                            if(selected>=0&&std::size_t(selected)<auxiliary.blocker_priority_count)
                                blocker_priority=auxiliary.blocker_priorities[std::size_t(selected)*3+2];
                            else if(flags&&flags[1])blocker_priority=auxiliary.blocker_priority;
                            const I branch=output.blocker_priority[0];
                            const auto& worker_output=outputs[frame_index];
                            const auto runnable=frame_facts[frame_index-1].frame_states_ns[1];
                            const auto admission=std::max<I>(1,request.wait_admission_minimum_ns>=0?
                                request.wait_admission_minimum_ns:request.conclusion_minimum_ns);
                            const bool priority_admitted=runnable>=admission;
                            const bool priority_used=(branch==1&&!parent.excluded_mechanisms[9]&&priority_admitted)||(branch==2&&!parent.excluded_mechanisms[7]&&priority_admitted&&
                                (chosen<0||chosen==1||runnable>worker_output.verdicts[chosen*4+1]));
                            record["top_blocker"]["priority_relation"]=Object{
                                {"kernel_branch",branch},{"applied",I(priority_used&&
                                    output.verdicts[2*4+2]!=0&&output.verdicts[2*4+1]>=admission)},
                                {"impact_ns",Value(output.verdicts[2*4+1])},
                                {"waiting_thread_id",parent.tid},
                                {"blocker_thread_id",record.at("top_blocker").at("thread_id")},
                                {"waiting_priority",flags&&flags[0]?Value(auxiliary.waiting_priority):Value()},
                                {"blocker_priority",blocker_priority},
                                {"priority_semantics",priority_semantics_name(flags?flags[3]:0)},
                                {"same_semantics",I(flags&&flags[2])},
                                {"blocker_lower_priority",output.blocker_priority[1]},
                                {"runnable_dominant",output.blocker_priority[2]},
                                {"diagnostic_code",output.blocker_priority[3]},
                                {"source","native_parent_priority_witness"}};
                        }
                    }
                }
            }
            // The graph already proved and bounded these contributors. The
            // former top-only projection discarded their root evidence. Use
            // the same frame kernel on their exact disjoint contribution spans,
            // spending the remaining node allowance (never a fresh budget).
            for(auto& blocker:record["blocker_ranking"].items()) {
                const auto tid=blocker.at("thread_id").integer();
                if(tid==record.at("top_blocker").at("thread_id").integer())continue;
                if(blocker.at("contribution_ns").integer()<budget.minimum_sleep_ns) {
                    blocker["root_status"]="below_investigation_minimum";continue;
                }
                bool reused=false;
                for(std::size_t frame=1;frame<frames.size();++frame) {
                    const auto& known=frame_facts[frame-1];const auto& spans=blocker.at("intervals").items();
                    if(known.thread_id!=tid||known.scopes.size()!=spans.size())continue;
                    bool same=true;
                    for(std::size_t span=0;span<spans.size();++span)
                        same= same&&known.scopes[span].start_ns==spans[span].at("start_ns").integer(-1)&&
                            known.scopes[span].end_ns==spans[span].at("end_ns").integer(-1);
                    if(!same)continue;
                    auto worker=conclusions[frame];
                    if(known.plan_node>I(i)&&std::size_t(known.plan_node)<records.size()) {
                        worker["sleep_investigation"]=records[std::size_t(known.plan_node)];
                        bind_dependency_evidence(worker,records[std::size_t(known.plan_node)]);
                    }
                    blocker["result"]=std::move(worker);reused=true;break;
                }
                if(reused)continue;
                if(tid<=0||data.left[0]<=0||blocker.at("depth").integer()>budget.max_depth) {
                    blocker["root_status"]="not_checked_budget_or_depth";contributor_gap=true;continue;
                }
                DependencyNodeFacts facts;facts.thread_id=tid;facts.evidence_available=true;
                facts.start_ns=kMaxExact;facts.end_ns=0;
                I requested=0;std::vector<I> scopes;
                for(const auto& span:blocker.at("intervals").items()) {
                    const I a=span.at("start_ns").integer(-1),b=span.at("end_ns").integer(-1);
                    if(!valid_span(a,b))throw NativeFailure("invalid contributor interval");
                    // SourceQuery's third column is a boolean competitor flag,
                    // not SleepExecution's all-states profile code (5).
                    scopes.insert(scopes.end(),{a,b,1});
                    facts.start_ns=std::min(facts.start_ns,a);facts.end_ns=std::max(facts.end_ns,b);
                    add_checked(requested,b-a);
                }
                if(scopes.empty())continue;
                const auto query_position=world.query_positions.find(tid),state_position=world.state_positions.find(tid);
                if(query_position==world.query_positions.end()||state_position==world.state_positions.end()) {
                    blocker["root_status"]="blocker_function_facts_unavailable";continue;
                }
                check_cancel(request);--data.left[0];++contributor_nodes;
                Owned queried(perfsage_trace_result_free);
                PerfsageSourceQuery query{std::size_t(query_position->second),world.running_handle,
                    state_position->second,scopes.data(),scopes.size()/3};
                const auto queried_code=perfsage_query_session_execute(world.query.value,&query,1,&queried.value);
                check_cancel(request);require(queried_code,"contributor exact facts");
                const auto totals=column(queried.value,0);
                if(totals.size()!=scopes.size()/3*6)throw NativeFailure("contributor state shape mismatch");
                for(std::size_t span=0;span<scopes.size()/3;++span) {
                    facts.scopes.push_back({scopes[span*3],scopes[span*3+1],queried.value,span,5});
                    for(std::size_t state=0;state<5;++state)add_checked(facts.states_ns[state],totals[span*6+state]);
                }
                facts.frame_states_ns=facts.states_ns;facts.frame_states_ns[2]=0;
                facts.unknown_ns=std::max<I>(0,requested-std::accumulate(facts.states_ns.begin(),facts.states_ns.end(),I(0)));
                facts.sleep_evidence=Object{{"status","not_checked_contributor_scope"},
                    {"segments",Array{}},{"blocker_ranking",Array{}},{"top_blocker",Value()}};
                auto contributor=builder?builder(facts):unknown_frame(tid,budget.max_depth);
                PerfsageFrameNode node=contributor.node;node.child=-1;node.tid=tid;node.waiting_tid=tid;
                // Builders supply scope facts, not dependency adapter buffers.
                // Initialize the same wait contract as selected chain frames;
                // this contributor must not recursively re-count delegated Sleep.
                std::array<I,7> contributor_wait{};
                set_wait_facts(node,contributor_wait,&facts,false,false,budget.max_depth);
                I order_value=0;std::size_t order_size=0;Owned owner(perfsage_frames_result_free);
                PerfsageFrameOutput output=contributor.output;
                PerfsageFrameRequest one{&node,1,request.ancestry,request.ancestry_count,&output,&order_value,&order_size};
                require(perfsage_analyze_frames(&one,1,&owner.value),"contributor root kernel");
                if(contributor.project)blocker["result"]=contributor.project(facts,output);
            }
            records[i]=std::move(record);
        }
        if(!records.empty())bind_dependency_evidence(conclusions[0],records[0]);
        DependencyResult result;result.status=DependencyStatus::ready;result.remaining_nodes=data.left[0];
        result.investigated_nodes=contributor_nodes;
        if(contributor_gap)result.status=DependencyStatus::unresolved;
        for(std::size_t node=0;node<count;++node)if(data.nodes[node*6+4]==0)++result.investigated_nodes;
        result.quality_gaps.reserve(quality_gaps.size());
        for(auto& gap:quality_gaps)result.quality_gaps.push_back(std::move(gap));
        result.wait_graph_states.reserve(data.nodes.size());
        for(std::size_t node=0;node<count;++node) {
            const auto node_tid=data.nodes[node*6+1];
            const auto episodes=sleep_column(plan.value,I(node),-1,1,2);
            if(episodes.size()%3)throw NativeFailure("invalid saved Sleep episode shape");
            for(std::size_t segment=0;segment<episodes.size()/3;++segment) {
                const auto graph_nodes=sleep_column(plan.value,I(node),I(segment),0,0);
                const auto graph_edges=sleep_column(plan.value,I(node),I(segment),0,1);
                const auto frontier=sleep_column(plan.value,I(node),I(segment),0,2);
                const auto truncated=sleep_column(plan.value,I(node),I(segment),0,3);
                const auto ranking=sleep_column(plan.value,I(node),I(segment),1,0);
                const auto contribution_spans=sleep_column(plan.value,I(node),I(segment),1,1);
                if(graph_nodes.size()%9||graph_edges.size()%6||frontier.size()%4||truncated.size()!=1||
                        ranking.size()%8||contribution_spans.size()%3)
                    throw NativeFailure("invalid saved wait graph state shape");
                DependencyWaitGraphState state;state.thread_id=node_tid;
                state.start_ns=episodes[segment*3+1];state.end_ns=episodes[segment*3+2];
                state.nodes=graph_nodes;state.edges=graph_edges;state.frontier=frontier;
                state.ranking=ranking;state.contribution_spans=contribution_spans;state.truncated=truncated[0];
                if(!state.frontier.empty()||state.truncated)result.status=DependencyStatus::unresolved;
                result.wait_graph_states.push_back(std::move(state));
            }
        }
        bool plan_budget_exhausted=false;
        for(std::size_t node=0;node<count;++node)plan_budget_exhausted|=data.nodes[node*6+4]==3;
        if(plan_budget_exhausted)result.status=DependencyStatus::unresolved;
        if(result.status==DependencyStatus::unresolved)
            result.detail="dependency investigation is incomplete because a wait-graph or node budget remains";
        result.primary_conclusion=std::move(conclusions[0]);
        result.investigation=count?std::move(records[0]):Value(Object{{"status","dependency_unresolved"},{"causal_claim",false}});
        if(budget.remaining_nodes)*budget.remaining_nodes=result.remaining_nodes;
        return result;
    } catch(const Cancelled&) {
        DependencyResult result;result.status=DependencyStatus::cancelled;
        result.remaining_nodes=budget.remaining_nodes?*budget.remaining_nodes:budget.max_nodes;
        result.detail="dependency analysis cancelled";
        result.investigation=Object{{"status","cancelled"},{"causal_claim",false}};return result;
    } catch(const NativeFailure& error) {
        return run_root_only(std::move(root),request,budget,error.what(),DependencyStatus::unresolved);
    }
}

Value FrameResponsibilityPlan::project() const {
    Array rows;for(const auto& interval:intervals)rows.emplace_back(Object{{"thread_id",interval.owner_tid},
        {"start_ns",interval.start_ns},{"end_ns",interval.end_ns}});
    return Object{{"status",status},{"accounting",accounting},{"main_thread_id",main_tid},
        {"render_thread_id",render_tid},{"start_ns",start_ns},{"end_ns",end_ns},
        {"main_owned_ns",main_owned_ns},{"render_owned_ns",render_owned_ns},
        {"total_owned_ns",main_owned_ns+render_owned_ns},{"ownership_intervals",std::move(rows)}};
}

I application_frame_identity(const std::string& name) {return app_frame_id(name);}
I render_frame_identity(const std::string& name) {return render_frame_id(name);}

RenderThreadAssociation marker_draws(const facts::Store& store,I main_tid,I callback_start,
        const std::vector<FrameFunctionRef>& rows) {
    static const std::regex render_thread("RenderThread",std::regex::icase);
    static const std::regex draw_marker(R"((?:^|[#.: ])drawFrames?\s+[0-9]+\b)",std::regex::icase);
    RenderThreadAssociation result;
    for(const auto& task:rows) {
        const auto& draw=*task.function;
        if(task.thread_id==main_tid||draw.asynchronous||draw.end()<=draw.start()||draw.start()<callback_start)continue;
        const auto* owner=store.thread_name(task.thread_id);
        if(!owner||!std::regex_match(*owner,render_thread)||!std::regex_search(draw.name(),draw_marker))continue;
        if(!result.draws.empty()&&(result.thread_id!=task.thread_id||draw.start()<result.draws.back().end_ns)) {
            result.status="render_thread_ambiguous";return result;
        }
        result.thread_id=task.thread_id;
        result.draws.push_back({task.thread_id,draw.start(),draw.end()});
    }
    if(result.draws.empty()){result.status="render_frame_unavailable";return result;}
    result.status="linked";
    result.start_ns=result.task_start_ns=result.draws.front().start_ns;
    result.end_ns=result.task_end_ns=result.draws.back().end_ns;
    return result;
}

RenderThreadAssociation find_render_thread(const facts::Store& store,I main_tid,I identity,
        I start,I end,const std::vector<FrameFunctionRef>& rows) {
    RenderThreadAssociation result;
    if(main_tid<=0||identity<0||start<0||end<=start||end>kMaxExact) {
        result.status="invalid_association_request";return result;
    }
    const auto* process=store.process_id(main_tid);
    if(!process){result.status="process_identity_unavailable";return result;}
    std::vector<I> candidates;
    for(const auto& candidate:rows) {
        if(!candidate.function)throw std::invalid_argument("null frame function candidate");
        const I tid=candidate.thread_id;if(tid==main_tid)continue;
        const auto* owner=store.process_id(tid);
        if(!owner||*owner!=*process)continue;
        const auto& row=*candidate.function;
        if(row.closed&&row.start()<end&&row.end()>start&&render_frame_id(row.name())==identity) {
            candidates.push_back(tid);
            result.start_ns=std::max(start,row.start());result.end_ns=std::min(end,row.end());
            result.task_start_ns=row.start();result.task_end_ns=row.end();
        }
    }
    if(candidates.empty()){result.status="render_frame_unavailable";return result;}
    if(candidates.size()!=1){result.status="render_thread_ambiguous";return result;}
    result.status="linked";result.thread_id=candidates.front();return result;
}
RenderThreadAssociation find_render_thread(const facts::Store& store,I main_tid,I identity,
        I start,I end,bool marker_window) {
    // This compatibility adapter retains the original iteration order. It does
    // not expose a second resolver or change duplicate-row ambiguity.
    std::vector<FrameFunctionRef> rows;
    if(main_tid>0&&identity>=0&&start>=0&&end>start&&end<=kMaxExact&&store.process_id(main_tid))
        for(const auto& [tid,functions]:store.function_threads()) {
            if(tid==main_tid)continue;
            const auto* owner=store.process_id(tid);
            if(!owner||*owner!=*store.process_id(main_tid))continue;
            for(const auto& row:functions)if(row.closed&&row.start()<end&&row.end()>start&&render_frame_id(row.name())==identity)
                rows.push_back({tid,&row});
        }
    if(marker_window)return marker_draws(store,main_tid,start,rows);
    return find_render_thread(store,main_tid,identity,start,end,rows);
}

template<class IsFrame>
static FrameResponsibilityPlan partition_handoff(FrameResponsibilityPlan result,
        const std::vector<const facts::Function*>& main_functions,const std::vector<FrameResponsibilityInterval>& draws,IsFrame is_frame,
        FramePlatform platform);

FrameResponsibilityPlan plan_post_and_wait(const facts::Store& store,I main_tid,I render_tid,
        I start,I end,I requested_identity,FramePlatform platform,
        const std::vector<const facts::Function*>& main_candidates,
        const std::vector<const facts::Function*>& render_candidates) {
    FrameResponsibilityPlan result;result.main_tid=main_tid;result.render_tid=render_tid;
    result.start_ns=start;result.end_ns=end;
    if(start<0||end<=start||end>kMaxExact||main_tid<=0||render_tid<=0||main_tid==render_tid||requested_identity<-1)
        throw std::invalid_argument("invalid frame responsibility request");
    if(platform==FramePlatform::harmony){result.status="not_applicable";return result;}
    const auto* main_process=store.process_id(main_tid);const auto* render_process=store.process_id(render_tid);
    if(!main_process||!render_process||*main_process!=*render_process){result.status="association_unavailable";return result;}
    std::vector<const facts::Function*> main_functions,render_functions;std::vector<I> identities;
    for(const auto* candidate:main_candidates) {
        if(!candidate)throw std::invalid_argument("null main frame function candidate");
        const auto& row=*candidate;if(!(row.start()<end&&row.end()>start))continue;
        main_functions.push_back(&row);
        const auto id=row.closed?app_frame_id(row.name()):-1;
        if(id>=0)identities.push_back(id);
    }
    std::sort(identities.begin(),identities.end());identities.erase(std::unique(identities.begin(),identities.end()),identities.end());
    I identity=requested_identity;
    if(identity<0){if(identities.size()!=1){result.status="frame_identity_unavailable";return result;}identity=identities.front();}
    if(!std::binary_search(identities.begin(),identities.end(),identity)){result.status="frame_identity_unavailable";return result;}
    for(const auto* candidate:render_candidates) {
        if(!candidate)throw std::invalid_argument("null render frame function candidate");
        const auto& row=*candidate;
        if(row.closed&&row.start()<end&&row.end()>start&&render_frame_id(row.name())==identity)
            render_functions.push_back(&row);
    }
    if(render_functions.size()!=1){result.status="renderer_frame_ambiguous";return result;}
    return partition_handoff(std::move(result),main_functions,
        {{render_tid,render_functions.front()->start(),render_functions.front()->end()}},
        [identity](const auto& row){return app_frame_id(row.name())==identity;},platform);
}

FrameResponsibilityPlan plan_marker_handoff(const facts::Store& store,I main_tid,I start,I end,
        I identity,const RenderThreadAssociation& render) {
    FrameResponsibilityPlan result;result.main_tid=main_tid;result.render_tid=render.thread_id;
    result.start_ns=start;result.end_ns=end;
    std::vector<const facts::Function*> calls;
    const auto& rows=store.function_rows(main_tid);
    auto it=std::lower_bound(rows.begin(),rows.end(),start,[](const auto& row,I t){return row.start()<t;});
    for(;it!=rows.end()&&it->start()<end;++it)if(it->end()>start)calls.push_back(&*it);
    return partition_handoff(std::move(result),calls,render.draws,
        [identity](const auto& row){return app_frame_id(row.name())==identity;},FramePlatform::android);
}

FrameResponsibilityPlan plan_rs_handoff(const facts::Store& store,I main_tid,I start,I end,
        const RenderThreadAssociation& render) {
    FrameResponsibilityPlan result;result.main_tid=main_tid;result.render_tid=render.thread_id;
    result.start_ns=start;result.end_ns=end;
    std::vector<const facts::Function*> calls;
    const auto& rows=store.function_rows(main_tid);
    auto it=std::lower_bound(rows.begin(),rows.end(),start,[](const auto& row,I t){return row.start()<t;});
    for(;it!=rows.end()&&it->start()<end;++it)
        if(it->closed&&!it->asynchronous&&it->end()<=end)calls.push_back(&*it);
    return partition_handoff(std::move(result),calls,{{render.thread_id,render.task_start_ns,render.task_end_ns}},
        [start,end](const auto& row){return row.start()==start&&row.end()==end&&
            row.name().find("ReceiveVsync")!=std::string::npos;},FramePlatform::harmony);
}

template<class IsFrame>
static FrameResponsibilityPlan partition_handoff(FrameResponsibilityPlan result,
        const std::vector<const facts::Function*>& main_functions,const std::vector<FrameResponsibilityInterval>& draws,IsFrame is_frame,
        FramePlatform platform) {
    const I start=result.start_ns,end=result.end_ns,main_tid=result.main_tid,render_tid=result.render_tid;
    std::vector<I> rows;std::vector<std::string> names;std::vector<const char*> name_ptrs;std::vector<std::size_t> name_sizes;
    rows.reserve(main_functions.size()*4);names.reserve(main_functions.size());
    for(const auto* row:main_functions) {
        const I frame_id_value=row->closed&&is_frame(*row);
        rows.insert(rows.end(),{std::max(start,row->start()),std::min(end,row->end()),I(row->closed),frame_id_value});
        names.push_back(row->name());
        if(platform==FramePlatform::harmony) {
            if(const auto pos=names.back().find("PostAndWait");pos!=std::string::npos)
                names.back()[pos]='p';
        }
    }
    for(const auto& name:names){name_ptrs.push_back(name.data());name_sizes.push_back(name.size());}
    const auto capacity=2*main_functions.size()+1;std::vector<I> output(capacity*3);std::size_t count=0;
    const auto code=perfsage_frame_handoff(rows.data(),name_ptrs.data(),name_sizes.data(),main_functions.size(),
        start,end,output.data(),capacity,&count);
    if(code){result.status=code==3?"partition_capacity_exceeded":"handoff_unavailable";return result;}
    if(!count){result.status="no_complete_post_and_wait";return result;}
    // A same-frame association does not delegate time before/after the actual
    // renderer callback. Keep that part of postAndWait on the main thread.
    auto append_interval=[&](I tid,I a,I b) {
        if(a>=b)return;
        if(!result.intervals.empty()&&result.intervals.back().owner_tid==tid&&
                result.intervals.back().end_ns==a)result.intervals.back().end_ns=b;
        else result.intervals.push_back({tid,a,b});
        add_checked(tid==render_tid?result.render_owned_ns:result.main_owned_ns,b-a);
    };
    I cursor=start;std::size_t first_draw=0;
    for(std::size_t i=0;i<count;++i) {
        const I owner=output[i*3],a=output[i*3+1],b=output[i*3+2];
        if((owner!=0&&owner!=1)||a!=cursor||b<=a||b>end){result.status="invalid_responsibility_partition";result.intervals.clear();return result;}
        cursor=b;
        I left=a;
        if(owner) {
            while(first_draw<draws.size()&&draws[first_draw].end_ns<=a)++first_draw;
            for(auto j=first_draw;j<draws.size()&&draws[j].start_ns<b;++j) {
                const I begin=std::max(left,draws[j].start_ns);
                append_interval(main_tid,left,begin);
                left=std::min(b,draws[j].end_ns);
                append_interval(render_tid,begin,left);
            }
        }
        append_interval(main_tid,left,b);
    }
    if(cursor!=end||result.main_owned_ns+result.render_owned_ns!=end-start) {
        result.status="invalid_responsibility_partition";result.intervals.clear();
        result.main_owned_ns=0;result.render_owned_ns=0;return result;
    }
    result.status="linked";return result;
}

FrameResponsibilityPlan plan_post_and_wait(const facts::Store& store,I main_tid,I render_tid,
        I start,I end,I requested_identity,FramePlatform platform) {
    std::vector<const facts::Function*> main_candidates,render_candidates;
    // Preserve original validation and fast not-applicable paths before collecting.
    if(start>=0&&end>start&&end<=kMaxExact&&main_tid>0&&render_tid>0&&main_tid!=render_tid&&
            requested_identity>=-1&&platform!=FramePlatform::harmony) {
        const auto* main_process=store.process_id(main_tid);const auto* render_process=store.process_id(render_tid);
        if(main_process&&render_process&&*main_process==*render_process) {
            for(const auto& row:store.function_rows(main_tid))if(row.start()<end&&row.end()>start)main_candidates.push_back(&row);
            for(const auto& row:store.function_rows(render_tid))if(row.closed&&row.start()<end&&row.end()>start)
                render_candidates.push_back(&row);
        }
    }
    return plan_post_and_wait(store,main_tid,render_tid,start,end,requested_identity,platform,
        main_candidates,render_candidates);
}

}
