#include "analysis_session.h"
#include "function_load_identity.h"
#include "function_compute.h"
#include "trace_source_metadata.h"
#include "cpu_frequency_domains.h"
#include "priority_semantics.h"
#include "analysis_evidence.h"
#include "analysis_dependencies.h"
#include "interval_sets.h"
#include "fact_store.h"
#include "mapped_input.h"
#include "model_port.h"
#include "frame_engine.h"
#include "trace_engine.h"
#include "frame_execution_envelope.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <memory>
#include <regex>
#include <stdexcept>
#include <chrono>

extern "C" int perfsage_sys_facts_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**);
extern "C" const char* perfsage_sys_facts_error();
extern "C" void perfsage_facts_free(void*);
extern "C" int perfsage_facts_thread(void*,std::int64_t,void**,const char**,std::size_t*);

namespace {
using perfsage::facts::Value;
using perfsage::facts::Object;
using perfsage::facts::Array;
using perfsage::facts::Store;
struct Owned {
    void* value=nullptr;void (*free)(void*)=nullptr;
    explicit Owned(void (*release)(void*)):free(release){}
    ~Owned(){if(value)free(value);}
    Owned(const Owned&)=delete;
    Owned& operator=(const Owned&)=delete;
};
struct Result {std::string text;};
struct ThreadIndex {
    Owned handle{perfsage_trace_thread_free};
    std::vector<std::string> names;
};
// One source generation owns one index per participating thread. Never rebuild
// or copy a whole thread's call tree for every selected frame/window.
class SourceIndexes {
    void* source;
    std::map<std::int64_t,std::unique_ptr<ThreadIndex>> threads;
public:
    const Store& store;
    perfsage::analysis::DependencySource dependencies;
    perfsage::analysis::CpuFrequencyDomains frequency_domains;
    explicit SourceIndexes(void* value):source(value),store(perfsage::facts::view(value)),
        dependencies(store,[this](std::int64_t tid){return thread(tid).handle.value;}),frequency_domains(store) {}
    ThreadIndex& thread(std::int64_t tid) {
        const auto found=threads.find(tid);if(found!=threads.end())return *found->second;
        auto index=std::make_unique<ThreadIndex>();const char* unused=nullptr;std::size_t size=0;
        if(perfsage_facts_thread(source,tid,&index->handle.value,&unused,&size))throw std::runtime_error("parsed native thread rejected");
        std::map<std::string,std::size_t> names;
        for(const auto& f:store.function_rows(tid))
            if(names.emplace(f.name(),names.size()).second)index->names.push_back(f.name());
        auto* result=index.get();threads.emplace(tid,std::move(index));return *result;
    }
    std::size_t thread_count() const {return threads.size();}
};
const char* state_names[]={"running","runnable","sleep","d","io"};
const char* mechanism_names[]={"function_load","cpu_supply","lock_contention","sleep_dependency","io_blocking",
    "priority_insufficiency","gc_completion_wait","cpu_scheduling_delay","interrupt_pressure","priority_inversion",
    "network_connect","network_dns","network_processing","network_response_wait","network_tls","network_transfer","network_wait"};
void require(int code,const char* stage){if(code)throw std::runtime_error(std::string(stage)+" rejected native facts: "+std::to_string(code));}
void check(const PerfsageAnalysisRequest& request){if(request.cancelled&&*request.cancelled)throw std::runtime_error("analysis cancelled");}
// Internal vertical path: source bytes -> the existing query/frame kernels ->
// structured native verdict. It is intentionally not a production facade until
// the complete case/comparison/Fence/launch parity gates have passed.
struct NativeColumnView {
    const std::int64_t* values=nullptr;
    std::size_t length=0;
    std::size_t size() const {return length;}
    const std::int64_t* begin() const {return values;}
    const std::int64_t* end() const {return length?values+length:values;}
    std::int64_t operator[](std::size_t index) const {return values[index];}
};
struct ScopeColumns {
    std::vector<std::int64_t> totals=std::vector<std::int64_t>(6,0),sources,calls,call_states,runs;
    std::vector<std::string> names;
    std::vector<perfsage::Span> scopes;
};
ScopeColumns collect_columns(SourceIndexes& source,const PerfsageAnalysisWindow& window,
        const perfsage::analysis::DependencyNodeFacts* dependency) {
    ScopeColumns result;const auto& names=source.thread(window.tid).names;
    std::map<std::int64_t,std::int64_t> unified;
    const auto append=[&](const void* handle,std::size_t query,std::size_t segment){
        const auto column=[&](std::int64_t code){const std::int64_t* data=nullptr;std::size_t size=0;
            require(perfsage_trace_result_view(handle,code,&data,&size),"selected scope view");
            return NativeColumnView{data,size};};
        const auto totals=column(0),keys=column(1),calls=column(2),states=column(3),runs=column(4),labels=column(5);
        if(query>=totals.size()/6||keys.size()%2||calls.size()!=keys.size()/2*9||states.size()!=keys.size()/2*6||labels.size()%2||runs.size()%3)
            throw std::runtime_error("invalid selected scope columns");
        for(std::size_t i=0;i<6;++i){const auto value=totals[query*6+i];
            if(value<0||value>9007199254740991LL-result.totals[i])throw std::runtime_error("scope duration exceeds native range");result.totals[i]+=value;}
        std::vector<std::int64_t> local;
        for(std::size_t i=0;i<labels.size();i+=2)if(labels[i]==std::int64_t(query))local.push_back(labels[i+1]);
        const auto offset=std::int64_t(segment)*(std::int64_t(source.store.function_rows(window.tid).size())+1);
        for(std::size_t i=0;i<keys.size()/2;++i)if(keys[i*2]==std::int64_t(query)){
            auto row=std::vector<std::int64_t>(calls.begin()+i*9,calls.begin()+(i+1)*9);
            if(row[6]<0||std::size_t(row[6])>=local.size())throw std::runtime_error("invalid local scope name");
            const auto global=local[std::size_t(row[6])];
            if(global<0||std::size_t(global)>=names.size())throw std::runtime_error("invalid native thread name code");
            const auto found=unified.emplace(global,std::int64_t(result.names.size()));
            if(found.second)result.names.push_back(names[std::size_t(global)]);
            row[6]=found.first->second;row[3]+=offset;if(row[4])row[4]+=offset;
            result.sources.insert(result.sources.end(),{0,keys[i*2+1]});result.calls.insert(result.calls.end(),row.begin(),row.end());
            result.call_states.insert(result.call_states.end(),states.begin()+i*6,states.begin()+(i+1)*6);
        }
        for(std::size_t i=0;i<runs.size();i+=3)if(runs[i]==std::int64_t(query))result.runs.insert(result.runs.end(),{0,runs[i+1],runs[i+2]});
    };
    if(dependency){
        for(std::size_t i=0;i<dependency->scopes.size();++i){const auto& scope=dependency->scopes[i];
            append(scope.query_result,scope.query_index,i);result.scopes.emplace_back(scope.start_ns,scope.end_ns);}
        if(!dependency->evidence_available)result.totals[5]=std::max<std::int64_t>(0,window.end_ns-window.start_ns);
    }else{
        const std::int64_t scope[]={window.start_ns,window.end_ns,0};Owned query(perfsage_trace_result_free);
        require(perfsage_source_scope_query(source.thread(window.tid).handle.value,nullptr,-1,scope,1,&query.value),"native root scope");
        append(query.value,0,0);result.scopes.emplace_back(window.start_ns,window.end_ns);
    }
    result.scopes=perfsage::interval_union(std::move(result.scopes));return result;
}
struct ScopePacket {
    SourceIndexes& source;
    PerfsageAnalysisWindow window;
    const PerfsageAnalysisPolicy& policy;
    std::vector<std::int64_t> totals,sources,calls,call_states,runs,ranks,scheduler;
    std::vector<std::int64_t> running,running_cpus,frequency_bounds,frequency_cpus,load_groups,load_order,decision_loads,raw_work,uncovered_work;
    std::vector<std::string> names;
    std::vector<double> deltas,frequency_values;
    std::array<std::int64_t,8> selection{},running_numbers{};
    std::array<double,2> running_ratios{};
    std::array<std::int64_t,10> state_columns{};
    std::array<std::int64_t,7> wait{};
    std::array<std::int64_t,17> excluded{};
    std::array<std::int64_t,24> plans{};
    std::array<std::int64_t,2> wait_plan{};
    std::vector<const char*> name_views;
    std::vector<std::size_t> name_sizes;
    std::unique_ptr<perfsage::analysis::EvidencePacket> evidence;
    PerfsageFunctionScope functions_scope{};
    perfsage::analysis::FunctionLoadGroups function_groups;
    PerfsageFunctionResult function_result{};
    PerfsageRunningScope running_scope{};
    PerfsageRunningResult running_output{};
    PerfsageFrameNode node{};
    PerfsageFrameOutput output{};
    std::size_t incarnations=0;
    ScopePacket(SourceIndexes& source_value,PerfsageAnalysisWindow window_value,const PerfsageAnalysisPolicy& policy_value,
        std::int64_t platform,const perfsage::analysis::DependencyNodeFacts* dependency=nullptr)
        :source(source_value),window(window_value),policy(policy_value) {
    const auto& store=source.store;
    auto columns=collect_columns(source,window,dependency);
    totals=std::move(columns.totals);sources=std::move(columns.sources);calls=std::move(columns.calls);call_states=std::move(columns.call_states);runs=std::move(columns.runs);names=std::move(columns.names);
    if(totals.size()!=6)throw std::runtime_error("invalid source totals");
    const auto& functions=store.function_rows(window.tid);
    std::map<std::string,std::int64_t> lexical;for(const auto& name:names)lexical.emplace(name,0);
    std::int64_t rank=0;for(auto& pair:lexical)pair.second=rank++;
    ranks.clear();for(const auto& name:names)ranks.push_back(lexical.at(name));
    if(sources.size()!=calls.size()/9*2)throw std::runtime_error("invalid source call mapping");
    for(std::size_t i=0;i<calls.size()/9;++i){
        const auto original=sources[i*2+1];
        if(original<0||std::size_t(original)>=functions.size())throw std::runtime_error("invalid source call identity");
        // Endpoint completeness and scheduler completeness are independent.
        calls[i*9+8]=functions[std::size_t(original)].closed;
        if(calls[i*9+6]>=0&&std::size_t(calls[i*9+6])<names.size()&&
            (perfsage::binder_transport_wrapper(names[std::size_t(calls[i*9+6])])||
             perfsage::unit::frame_execution_envelope(names[std::size_t(calls[i*9+6])])))calls[i*9+7]=2;
    }
    evidence=std::make_unique<perfsage::analysis::EvidencePacket>(store,window.tid,window.start_ns,window.end_ns,calls,names,call_states,totals[1],columns.scopes,dependency!=nullptr,nullptr,nullptr,
        perfsage::analysis::resolve_priority_semantics({},store.metadata.at("source_format").text(),
            platform==1?"aosp":platform==2?"harmony":platform==3?"guest":"all").direction,policy.wake_minimum_ns);
    const auto priority_domain=evidence->priority_flags[3];
    evidence->runnable[0]=double(priority_domain!=0&&policy.low_priority_known[priority_domain]);
    evidence->runnable[2]=policy.low_priority_threshold[priority_domain];
    evidence->auxiliary.low_minimum_ms=policy.low_priority_minimum_ms;
    evidence->auxiliary.low_minimum_ratio=policy.low_priority_minimum_ratio;
    evidence->mechanisms.network_minimum=std::max<std::int64_t>(1,std::int64_t(policy.network_minimum_ms*1000000));
    evidence->supplementary.minimum=std::max<std::int64_t>(1,std::int64_t(policy.explanation_minimum_ms*1000000));
    const auto& states=store.state_rows(window.tid);
    std::int64_t scoped_duration=0;
    for(const auto& span:columns.scopes){
        scoped_duration+=span.second-span.first;
        auto s=std::upper_bound(states.begin(),states.end(),span.first,
            [](std::int64_t stamp,const auto& row){return stamp<row.end();});
        for(;s!=states.end()&&s->start()<span.second;++s)if(s->kind==1){
            running.insert(running.end(),{std::max(s->start(),span.first),std::min(s->end(),span.second)});running_cpus.push_back(s->cpu());
        }
    }
    scheduler.clear();for(std::size_t i=0;i<runs.size();i+=3)scheduler.insert(scheduler.end(),{runs[i+1],runs[i+2]});
    perfsage::FunctionCompute compute(names.size());
    const auto frequency_supply=source.frequency_domains.supply(window.tid,columns.scopes,nullptr,&compute);
    perfsage::analysis::normalized_frequency_columns(frequency_supply,frequency_bounds,frequency_cpus,frequency_values);
    const double maximum_frequency=frequency_values.empty()?0.:1.;
    deltas.assign(names.size()*2,0);
    functions_scope={1,calls.data(),calls.size()/9,scheduler.data(),scheduler.size()/2,
        ranks.data(),deltas.data(),names.size(),0,0,policy.function_minimum_ms,policy.function_minimum_ratio,nullptr,nullptr,nullptr};
    function_groups.apply(functions_scope,names);
    decision_loads.resize(names.size()*6);
    std::vector<std::int64_t> measurements(names.size()*6);
    if(!names.empty()&&perfsage::measure_function_calls({&functions_scope,measurements.data(),decision_loads.data()},nullptr,compute))
        throw std::runtime_error("session function measurement failed");
    for(std::size_t i=0;i<names.size();++i) {
        auto& amount=decision_loads[i*6+1];
        raw_work.push_back(amount);
        uncovered_work.push_back(std::max<std::int64_t>(0,amount-compute.groups[i].covered));
        amount=compute.groups[i].equivalent(amount);
    }
    functions_scope.abi_version=3;functions_scope.call_count=0;functions_scope.measured_loads=decision_loads.data();
    load_groups.resize(std::max<std::size_t>(1,names.size()*6));
    load_order.resize(std::max<std::size_t>(1,names.size()));
    function_result={load_groups.data(),load_order.data(),selection.data()};
    running_scope={1,&functions_scope,running.data(),running_cpus.data(),running_cpus.size(),
        frequency_bounds.data(),frequency_cpus.data(),frequency_values.data(),frequency_values.size(),maximum_frequency,
        evidence->interrupt_values.data(),evidence->interrupt_values.size(),nullptr,0,scoped_duration,totals[0],
        policy.supply_threshold_known,policy.supply_threshold_ms,dependency?1:0,policy.sleep_supply_ratio};
    running_output={&function_result,running_numbers.data(),running_ratios.data()};
    if(dependency)for(std::size_t i=0;i<5;++i)totals[i]=dependency->frame_states_ns[i];
    for(std::size_t i=0;i<5;++i){state_columns[i*2]=std::int64_t(i);state_columns[i*2+1]=totals[i];}
    for(const auto& name:names){name_views.push_back(name.data());name_sizes.push_back(name.size());}
    node={};node.abi_version=1;node.states=state_columns.data();node.state_count=5;
    node.tid=window.tid;node.waiting_tid=window.tid;node.child=-1;node.maximum=std::int64_t(policy.wake_depth);
    node.wait_facts=wait.data();node.running=&running_scope;node.running_output=&running_output;
    node.auxiliary=&evidence->auxiliary;node.mechanisms=&evidence->mechanisms;
    node.supplementary=&evidence->supplementary;
    node.guard=0; // no scheduler-based scope veto; mechanisms use their measured facts
    incarnations=0;
    const auto* lives_family=store.metadata_family("thread_lifecycles");
    const Value missing;
    const auto& life_rows=lives_family?lives_family->at(std::to_string(window.tid)):missing;
    if(const auto* lives=std::get_if<Array>(&life_rows.data))for(const auto& life:*lives)
        if(life.at("start_ns").integer()<window.end_ns&&
                (life.at("end_ns").null()?store.last:life.at("end_ns").integer())>window.start_ns)++incarnations;
    if(incarnations>1||!perfsage::facts::trace_integrity_complete(store))node.guard=1;
    node.names=name_views.data();node.name_sizes=name_sizes.data();node.excluded_mechanisms=excluded.data();
    output={};output.plans=plans.data();output.wait_plan=wait_plan.data();

    }
    Value project(const PerfsageFrameOutput& output) const {
    const auto& store=source.store;
    Value result=Object{{"thread_id",window.tid},{"start_ns",window.start_ns},{"end_ns",window.end_ns},
        {"unknown_ns",totals[5]},{"states_ns",Value::object()},{"quality_issue_count",std::int64_t(store.quality_count)}};
    for(std::size_t i=0;i<5;++i)result["states_ns"][state_names[i]]=totals[i];
    const auto selected=plans[0];if(selected<0||selected>=5)throw std::runtime_error("invalid native state plan");
    const auto* verdict=output.verdicts+selected*4;const auto code=verdict[0];
    const char* mechanism=code>=0&&code<17?mechanism_names[code]:selected==2?"synchronous_wait":selected==3?"lock_contention":selected==4?"io_blocking":"unknown";
    const char* status=verdict[2]?"supported":selected==3||selected==4?"candidate":"insufficient";
    if(node.guard){mechanism="unknown";status="insufficient";}
    // candidate_impact_ns is the legacy unresolved-clue field, not the
    // measured impact of every supported verdict. Supported detail objects
    // carry their own measured intervals and must not change this statistic.
    std::int64_t candidate_impact=0;
    if(!node.guard&&selected==0&&!verdict[2]&&code!=1&&code!=8&&selection[0]>=0){
        const auto name=load_order.at(std::size_t(selection[0]));
        if(name>=0&&std::size_t(name)<names.size())candidate_impact=load_groups.at(std::size_t(name)*6+1);
    }else if(selected==1&&code!=5)candidate_impact=verdict[1];
    else if(selected==2&&!verdict[2]&&wait_plan[0]==2)candidate_impact=wait[4];
    else if(selected==4&&verdict[2]&&output.auxiliary_sizes[3]==0)candidate_impact=verdict[1];
    Value conclusion=Object{{"state",state_names[selected]},{"mechanism",mechanism},
        {"status",status},{"candidate_impact_ns",candidate_impact},{"observed_ns",plans[1]}};
    if(!node.guard&&code==0&&running_numbers[0]==3&&selection[0]>=0){const auto name=load_order[std::size_t(selection[0])];
        if(name<0||std::size_t(name)>=names.size())throw std::runtime_error("invalid native function verdict");conclusion["function"]=names[std::size_t(name)];
        conclusion["function_detail"]=Object{{"name",names[name]},{"calls",load_groups[name*6]},
            {"exclusive_running_ns",raw_work[name]},{"equivalent_exclusive_running_ns",load_groups[name*6+1]},
            {"uncovered_exclusive_running_ns",uncovered_work[name]}};}
    if(code==8&&running_numbers[1]>=0)conclusion["interrupt"]=evidence->interrupt_names.at(std::size_t(running_numbers[1]));
    result["primary_conclusion"]=std::move(conclusion);
    perfsage::facts::gate_trace_finding(result,store.metadata.at("trace_integrity"));
    result["evidence"]=evidence->project(output);
    const auto mechanism_minimum=std::max({std::int64_t(1),std::int64_t(policy.mechanism_minimum_ms*1000000),
        std::int64_t((window.end_ns-window.start_ns)*policy.mechanism_minimum_ratio)});
    result["evidence"]["public_mechanisms"]=evidence->public_explanations(window.start_ns,window.end_ns,mechanism_minimum,window.tid);
    result["thread_identity"]=incarnations>1?"multiple_incarnations":incarnations==1?"single_incarnation":"lifecycle_unavailable";
    // Explicit migration coverage: an unported branch may not masquerade as a
    // complete investigation or silently route back through Python.
    result["migration_coverage"]=Object{{"source_parser",true},{"source_query",true},{"frame_kernel",true},
        {"wait_evidence",true},{"gc_and_network_markers",true},
        {"whole_case_comparison",false},{"dependency_delivery",true},{"supplementary_investigation",false}};
    return result;
    }
};

perfsage::analysis::PreparedDependencyFrame prepare_dependency_frame(std::shared_ptr<ScopePacket> scope,
        const perfsage::analysis::DependencyNodeFacts* facts=nullptr){
    perfsage::analysis::PreparedDependencyFrame prepared;prepared.node=scope->node;prepared.output=scope->output;prepared.lifetime=scope;
    if(facts)prepared.facts=*facts;
    else {prepared.facts.evidence_available=true;prepared.facts.thread_id=scope->window.tid;
        prepared.facts.start_ns=scope->window.start_ns;prepared.facts.end_ns=scope->window.end_ns;
        for(std::size_t i=0;i<5;++i)prepared.facts.states_ns[i]=prepared.facts.frame_states_ns[i]=scope->totals[i];
        prepared.facts.unknown_ns=scope->totals[5];}
    prepared.bind_blocker=[scope](const perfsage::analysis::DependencyNodeFacts& facts,const PerfsageFrameAux* child){
        auto& packet=*scope->evidence;
        packet.blocker_states=facts.frame_states_ns;
        if(child){
            packet.auxiliary.blocker_priorities=child->target_priorities;
            packet.auxiliary.blocker_priority_count=child->target_priority_count;
            packet.auxiliary.blocker_priority=child->waiting_priority;
            packet.priority_flags[1]=child->priority_flags?child->priority_flags[0]:0;
            packet.priority_flags[2]=packet.priority_flags[3]!=0&&child->priority_flags&&child->priority_flags[3]==packet.priority_flags[3];
        }
    };
    prepared.project=[scope](const perfsage::analysis::DependencyNodeFacts&,const PerfsageFrameOutput& output){return scope->project(output);};
    return prepared;
}
Value analyze_window(SourceIndexes& source,const PerfsageAnalysisWindow& window,const PerfsageAnalysisPolicy& policy,
        std::int64_t platform,const std::uint32_t* cancelled){
    auto packet=std::make_shared<ScopePacket>(source,window,policy,platform);
    if(packet->totals[2]<=0||packet->node.guard){
        std::int64_t order=0;std::size_t count=0;Owned calculated(perfsage_frames_result_free);
        PerfsageFrameRequest frame{&packet->node,1,nullptr,0,&packet->output,&order,&count};
        require(perfsage_analyze_frames(&frame,1,&calculated.value),"native frame");return packet->project(packet->output);
    }
    perfsage::analysis::DependencyRequest request;request.thread_id=window.tid;request.start_ns=window.start_ns;request.end_ns=window.end_ns;
    request.cancelled=const_cast<std::uint32_t*>(cancelled);
    perfsage::analysis::DependencyBudget budget;budget.max_depth=std::int64_t(policy.wake_depth);budget.max_nodes=std::int64_t(policy.wake_nodes);
    budget.minimum_sleep_ns=policy.wake_minimum_ns;budget.graph_depth=budget.max_depth;budget.graph_nodes=budget.max_nodes;
    const auto builder=[&](const perfsage::analysis::DependencyNodeFacts& facts){
        PerfsageAnalysisWindow child{window.source,facts.thread_id,facts.start_ns,facts.end_ns};
        return prepare_dependency_frame(std::make_shared<ScopePacket>(source,child,policy,platform,&facts),&facts);
    };
    auto result=perfsage::analysis::analyze_dependencies(source.dependencies,request,budget,prepare_dependency_frame(packet),builder);
    if(result.status==perfsage::analysis::DependencyStatus::cancelled)throw std::runtime_error("analysis cancelled");
    auto document=std::move(result.primary_conclusion);
    if(document.null())throw std::runtime_error("native dependency analysis returned no conclusion");
    document["sleep_investigation"]=std::move(result.investigation);
    document["dependency_remaining_nodes"]=result.remaining_nodes;
    if(!result.detail.empty())document["dependency_diagnostic"]=result.detail;
    return document;
}

}

PERFSAGE_KERNEL int perfsage_analysis_session_abi(){return 2;}
PERFSAGE_KERNEL int perfsage_execute_analysis(const PerfsageAnalysisRequest* input,PerfsageAnalysisResult* output){
    if(!output)return 2;*output={nullptr,0,nullptr};
    try{
        if(!input||input->abi_version!=2||!input->sources||!input->source_count||!input->windows||!input->window_count||!input->policy||input->policy->version!=2)
            throw std::runtime_error("invalid native analysis request");
        const auto& policy=*input->policy;
        if(!std::isfinite(policy.function_minimum_ms)||!std::isfinite(policy.function_minimum_ratio)||policy.function_minimum_ms<0||policy.function_minimum_ratio<0||
            policy.wake_depth>64||policy.wake_nodes>1000000||policy.wake_minimum_ns<0)throw std::runtime_error("invalid native analysis policy");
        for(std::size_t i=0;i<3;++i)if((policy.low_priority_known[i]!=0&&policy.low_priority_known[i]!=1)||!std::isfinite(policy.low_priority_threshold[i])||
                std::abs(policy.low_priority_threshold[i])>9007199254740991.0)throw std::runtime_error("invalid native priority policy");
        for(const auto value:{policy.low_priority_minimum_ms,policy.low_priority_minimum_ratio,policy.network_minimum_ms,
                policy.supply_threshold_ms,policy.sleep_supply_ratio,policy.explanation_minimum_ms,policy.mechanism_minimum_ms})
            if(!std::isfinite(value)||std::abs(value)>9007199254.0)throw std::runtime_error("invalid native evidence policy");
        if(policy.network_minimum_ms<0||(policy.supply_threshold_known!=0&&policy.supply_threshold_known!=1))
            throw std::runtime_error("invalid native evidence policy");
        if(!std::isfinite(policy.mechanism_minimum_ratio)||std::abs(policy.mechanism_minimum_ratio)>1)
            throw std::runtime_error("invalid native mechanism ratio");
        // Validate the whole request before reading any source or publishing a conclusion.
        for(std::size_t i=0;i<input->window_count;++i){const auto& w=input->windows[i];
            if(w.source>=input->source_count||w.tid<=0||w.start_ns<0||w.end_ns<=w.start_ns||w.end_ns>9007199254740991LL)
                throw std::runtime_error("invalid native analysis window");}
        Array results(input->window_count),metrics;for(std::size_t source=0;source<input->source_count;++source){
            check(*input);const auto& request=input->sources[source];
            if(!request.path||!request.identity||!request.max_bytes||!request.max_events||!request.max_record_bytes||request.side<0||request.side>1||request.platform<0||request.platform>3)
                throw std::runtime_error("invalid native analysis source");
            perfsage::MappedInput mapped(request.path,request.max_bytes);Owned parsed(perfsage_facts_free);
            const auto parse_start=std::chrono::steady_clock::now();
            if(perfsage_sys_facts_build(mapped.data,mapped.size,request.max_bytes,request.max_events,request.max_record_bytes,input->cancelled,nullptr,0,nullptr,0,&parsed.value))
                throw std::runtime_error(perfsage_sys_facts_error());
            SourceIndexes indexes(parsed.value);
            const auto parse_end=std::chrono::steady_clock::now();std::size_t windows=0;
            for(std::size_t i=0;i<input->window_count;++i)if(input->windows[i].source==source){
                check(*input);auto result=analyze_window(indexes,input->windows[i],policy,request.platform,input->cancelled);++windows;
                result["source_identity"]=request.identity;result["request_position"]=std::int64_t(i);
                result["dataset_identity"]=request.dataset_identity?request.dataset_identity:"";
                result["execution_identity"]=request.execution_identity?request.execution_identity:"";
                result["side"]=request.side==0?"target":"baseline";results[i]=std::move(result);
            }
            metrics.emplace_back(Object{{"source_identity",request.identity},{"event_count",std::int64_t(indexes.store.event_count)},
                {"thread_index_count",std::int64_t(indexes.thread_count())},{"window_count",std::int64_t(windows)},
                {"parse_ms",std::chrono::duration<double,std::milli>(parse_end-parse_start).count()},
                {"analysis_ms",std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-parse_end).count()}});
        }
        check(*input);auto result=std::make_unique<Result>();
        result->text=Value(Object{{"schema","native-analysis-session/1"},{"unit_identity",input->unit_identity?input->unit_identity:""},
            {"status","migration_validation_only"},{"production_ready",false},{"results",std::move(results)},{"source_metrics",std::move(metrics)},
            {"model",Object{{"status","not_configured"},{"interface","native ModelPort"}}}}).json();
        output->data=result->text.data();output->size=result->text.size();output->owner=result.release();return 0;
    }catch(const std::exception& error){
        try{auto result=std::make_unique<Result>();result->text=Value(Object{{"status","failed"},{"error",error.what()}}).json();
            output->data=result->text.data();output->size=result->text.size();output->owner=result.release();}catch(...){}
        return 2;
    }catch(...){return 4;}
}
PERFSAGE_KERNEL void perfsage_analysis_result_free(void* output){delete static_cast<Result*>(output);}
