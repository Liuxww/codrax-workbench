#include "unit_continuation.h"
#include "unit_json.h"

#include <algorithm>
#include <cstdint>
#include <iomanip>
#include <limits>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <type_traits>

namespace perfsage::unit {
namespace {
using I=std::int64_t;
using Value=facts::Value;
using V=facts::Value;
using O=facts::Object;
using A=facts::Array;
using analysis::DependencyWaitGraphState;
constexpr I kMaximumBudget=1000000;

const V* field(const V& value,const std::string& key) {
    const auto* fields=std::get_if<O>(&value.data);if(!fields)return nullptr;
    const auto found=fields->find(key);return found==fields->end()?nullptr:&found->second;
}
const O* object(const V& value) {return std::get_if<O>(&value.data);}
const A* array(const V& value) {return std::get_if<A>(&value.data);}
const V& get(const V& value,const std::string& key) {
    static const V missing;const auto* found=field(value,key);return found?*found:missing;
}
std::string text(const V& value) {
    const auto* found=std::get_if<std::string>(&value.data);return found?*found:std::string();
}
bool integer(const V& value,I& output) {
    const auto* found=std::get_if<I>(&value.data);if(!found)return false;output=*found;return true;
}
O& require_object(V& value,const char* label) {
    if(value.null())value=V::object();
    auto* fields=std::get_if<O>(&value.data);
    if(!fields)throw std::invalid_argument(std::string(label)+" must be an object");
    return *fields;
}
const O* read_object(const V& value,const char* label) {
    if(value.null())return nullptr;
    const auto* fields=object(value);
    if(!fields)throw std::invalid_argument(std::string(label)+" must be an object");
    return fields;
}

// Stage only the selected query. Build any missing parent objects detached,
// then attach once; allocation failure/cancellation cannot partly edit the
// caller's ledger. Existing unrelated sources, grants and fields stay owned.
void commit_query(V& state,const std::string& key,V row) {
    static_assert(std::is_nothrow_move_assignable<V>::value,"query commit must not throw on replacement");
    const auto nested=[](const std::string& name,V value) {
        O fields;fields.emplace(name,std::move(value));return V(std::move(fields));
    };
    const auto attach=[](O& fields,const std::string& name,V value) {
        const auto found=fields.find(name);
        if(found==fields.end())fields.emplace(name,std::move(value));
        else found->second=std::move(value);
    };
    if(auto* root=std::get_if<O>(&state.data)) {
        const auto ledger=root->find("native_dependency_continuation");
        if(ledger!=root->end()&&!ledger->second.null()) {
            auto& fields=std::get<O>(ledger->second.data);
            const auto queries=fields.find("queries");
            if(queries!=fields.end()&&!queries->second.null()) {
                attach(std::get<O>(queries->second.data),key,std::move(row));return;
            }
            attach(fields,"queries",nested(key,std::move(row)));return;
        }
        attach(*root,"native_dependency_continuation",nested("queries",nested(key,std::move(row))));return;
    }
    state=nested("native_dependency_continuation",nested("queries",nested(key,std::move(row))));
}
std::string short_hash(const std::string& value) {
    std::uint64_t hash=14695981039346656037ULL;
    for(const unsigned char byte:value){hash^=byte;hash*=1099511628211ULL;}
    std::ostringstream out;out<<std::hex<<std::setw(16)<<std::setfill('0')<<hash;return out.str();
}
Value graph_identity(const DependencyWaitGraphState& state) {
    return O{{"thread_id",state.thread_id},{"start_ns",state.start_ns},{"end_ns",state.end_ns}};
}
Value integer_column(const std::vector<I>& values) {
    A result;result.reserve(values.size());for(const auto value:values)result.emplace_back(value);return result;
}
std::vector<I> parse_column(const V& value,const char* label) {
    const auto* values=array(value);if(!values)throw std::invalid_argument(std::string(label)+" must be an array");
    std::vector<I> result;result.reserve(values->size());
    for(const auto& row:*values) {
        I parsed=0;if(!integer(row,parsed))throw std::invalid_argument(std::string(label)+" must contain integers");
        result.push_back(parsed);
    }
    return result;
}
std::vector<DependencyWaitGraphState> parse_graph_states(const V& value) {
    const auto* rows=array(value);if(!rows)throw std::invalid_argument("continuation graph_states must be an array");
    std::vector<DependencyWaitGraphState> result;result.reserve(rows->size());
    for(const auto& row:*rows) {
        if(!object(row))throw std::invalid_argument("continuation graph state must be an object");
        DependencyWaitGraphState state;I truncated=0;
        if(!integer(get(row,"thread_id"),state.thread_id)||!integer(get(row,"start_ns"),state.start_ns)||
                !integer(get(row,"end_ns"),state.end_ns)||!integer(get(row,"truncated"),truncated)||
                state.thread_id<=0||state.start_ns<0||state.end_ns<=state.start_ns||truncated<0||truncated>1)
            throw std::invalid_argument("continuation graph identity is invalid");
        state.nodes=parse_column(get(row,"nodes"),"continuation nodes");
        state.edges=parse_column(get(row,"edges"),"continuation edges");
        state.frontier=parse_column(get(row,"frontier"),"continuation frontier");
        state.ranking=parse_column(get(row,"ranking"),"continuation ranking");
        state.contribution_spans=parse_column(get(row,"contribution_spans"),"continuation contribution spans");
        if(state.nodes.size()%9||state.edges.size()%6||state.frontier.size()%4||
                state.ranking.size()%8||state.contribution_spans.size()%3)
            throw std::invalid_argument("continuation graph columns have an invalid width");
        state.truncated=truncated;result.push_back(std::move(state));
    }
    return result;
}

Value serialize_result(const analysis::DependencyResult& result) {
    const char* status=result.status==analysis::DependencyStatus::ready?"ready":
        result.status==analysis::DependencyStatus::cancelled?"cancelled":"unresolved";
    A gaps;for(const auto& gap:result.quality_gaps)gaps.push_back(gap);
    // Map initializer lists copy their const elements, including the entire
    // blocker tree. Copy once into the independently owned saved result.
    V saved=V::object();
    saved["status"]=status;saved["remaining_nodes"]=result.remaining_nodes;
    saved["investigated_nodes"]=result.investigated_nodes;
    saved["primary_conclusion"]=result.primary_conclusion;
    saved["investigation"]=result.investigation;
    saved["detail"]=result.detail;saved["quality_gaps"]=std::move(gaps);
    return saved;
}
analysis::DependencyResult deserialize_result(const V& value) {
    if(!object(value))throw std::invalid_argument("saved dependency result must be an object");
    analysis::DependencyResult result;const auto status=text(get(value,"status"));
    if(status=="ready")result.status=analysis::DependencyStatus::ready;
    else if(status=="cancelled")result.status=analysis::DependencyStatus::cancelled;
    else if(status=="unresolved")result.status=analysis::DependencyStatus::unresolved;
    else throw std::invalid_argument("saved dependency result status is invalid");
    if(!integer(get(value,"remaining_nodes"),result.remaining_nodes)||result.remaining_nodes<0||
            !integer(get(value,"investigated_nodes"),result.investigated_nodes)||result.investigated_nodes<0)
        throw std::invalid_argument("saved dependency budget receipt is invalid");
    result.primary_conclusion=get(value,"primary_conclusion");result.investigation=get(value,"investigation");
    result.detail=text(get(value,"detail"));
    if(const auto* gaps=array(get(value,"quality_gaps")))result.quality_gaps.assign(gaps->begin(),gaps->end());
    return result;
}

Value serialize_continuation_state(const std::vector<DependencyWaitGraphState>& states) {
    A graph_rows,visited_rows,frontier_rows;graph_rows.reserve(states.size());visited_rows.reserve(states.size());
    for(const auto& state:states) {
        if(state.nodes.size()%9||state.edges.size()%6||state.frontier.size()%4||
                state.ranking.size()%8||state.contribution_spans.size()%3)
            throw std::runtime_error("native wait-graph state has an invalid column width");
        // Build the signed columns in their final owners. Initializer lists
        // copy their const elements, including every nested Value array.
        auto& graph=graph_rows.emplace_back(graph_identity(state));
        graph["nodes"]=integer_column(state.nodes);graph["edges"]=integer_column(state.edges);
        graph["frontier"]=integer_column(state.frontier);graph["ranking"]=integer_column(state.ranking);
        graph["contribution_spans"]=integer_column(state.contribution_spans);
        graph["truncated"]=state.truncated;
        auto& visited=visited_rows.emplace_back(V::object());
        visited["graph"]=graph_identity(state);
        A nodes;nodes.reserve(state.nodes.size()/9*3);
        for(std::size_t i=0;i<state.nodes.size();i+=9)
            for(std::size_t j=0;j<3;++j)nodes.emplace_back(state.nodes[i+j]);
        visited["nodes"]=std::move(nodes);
        if(!state.frontier.empty()) {
            auto& frontier=frontier_rows.emplace_back(V::object());
            frontier["graph"]=graph_identity(state);frontier["nodes"]=integer_column(state.frontier);
        }
    }
    V saved=V::object();
    saved["graph_states"]=std::move(graph_rows);saved["visited"]=std::move(visited_rows);
    saved["frontier"]=std::move(frontier_rows);
    return saved;
}

const V* find_prior_receipt(const V& previous,const std::string& observation_id) {
    const V* queries=field(get(previous,"investigation"),"dependency_queries");
    if(!queries)queries=field(previous,"dependency_queries");
    if(!queries)return nullptr;
    return field(*queries,observation_id);
}
bool selected_observation(const V& request,const std::string& observation_id) {
    const auto* ids=array(get(request,"observation_ids"));
    if(!ids)throw std::invalid_argument("continuation_request.observation_ids must be an array");
    std::set<std::string> seen;bool selected=false;
    for(const auto& id:*ids) {
        const auto current=text(id);if(current.empty()||!seen.insert(current).second)
            throw std::invalid_argument("continuation_request.observation_ids must be unique non-empty strings");
        selected|=current==observation_id;
    }
    return selected;
}
std::vector<I> exact_scopes(const analysis::DependencyRequest& request) {
    if(request.scope_count&&!request.scopes)throw std::invalid_argument("dependency scopes are missing");
    if(request.scope_count>1000000)
        throw std::invalid_argument("dependency scope count exceeds the supported limit");
    if(request.scope_count>std::numeric_limits<std::size_t>::max()/2)
        throw std::invalid_argument("dependency scope count overflows its exact-range representation");
    std::vector<I> result;
    if(request.scope_count) {
        result.reserve(request.scope_count*2);
        for(std::size_t i=0;i<request.scope_count*2;++i)result.push_back(request.scopes[i]);
    } else result={request.start_ns,request.end_ns};
    return result;
}
void validate_identity(const V& identity,const analysis::DependencyRequest& request) {
    if(!object(identity))throw std::invalid_argument("query_identity must be an object");
    const auto& source=get(identity,"source_snapshot");I tid=0,start=0,end=0;
    const auto sha=text(get(source,"sha256"));
    const bool valid_sha=sha.size()==64&&std::all_of(sha.begin(),sha.end(),[](unsigned char c){
        return (c>='0'&&c<='9')||(c>='a'&&c<='f');});
    if(!object(source)||text(get(source,"source_id")).empty()||!valid_sha||
            text(get(identity,"observation_id")).empty()||!integer(get(identity,"thread_id"),tid)||
            !integer(get(identity,"start_ns"),start)||!integer(get(identity,"end_ns"),end)||
            tid<=0||start<0||end<=start||tid!=request.thread_id||start!=request.start_ns||end!=request.end_ns||
            text(get(identity,"semantic_version"))!="deep-query/1")
        throw std::invalid_argument("query_identity does not bind the native request");
    const auto* rows=array(get(identity,"scopes"));if(!rows)
        throw std::invalid_argument("query_identity.scopes must be an array");
    if(rows->size()>std::numeric_limits<std::size_t>::max()/2)
        throw std::invalid_argument("query_identity scope count overflows its exact-range representation");
    std::vector<I> actual;actual.reserve(rows->size()*2);
    I previous_end=-1;
    for(const auto& row:*rows) {
        I scope_tid=0,a=0,b=0;
        if(!object(row)||!integer(get(row,"thread_id"),scope_tid)||!integer(get(row,"start_ns"),a)||
                !integer(get(row,"end_ns"),b)||scope_tid!=request.thread_id||a<start||b>end||
                b<=a||a<previous_end)
            throw std::invalid_argument("query_identity contains an invalid exact scope");
        previous_end=b;
        actual.insert(actual.end(),{a,b});
    }
    if(actual!=exact_scopes(request))
        throw std::invalid_argument("query_identity exact scopes differ from the native request");
}

std::string analysis_fingerprint(const V& identity,const V& unit_identity,
        const analysis::DependencyRequest& request,const analysis::DependencyBudget& budget) {
    if(request.ancestry_count&&!request.ancestry)
        throw std::invalid_argument("dependency ancestry is missing");
    if(request.ancestry_count>1000000)
        throw std::invalid_argument("dependency ancestry exceeds the supported limit");
    A scopes;const auto exact=exact_scopes(request);
    for(std::size_t i=0;i<exact.size();i+=2)
        scopes.emplace_back(O{{"thread_id",request.thread_id},{"start_ns",exact[i]},{"end_ns",exact[i+1]}});
    A ancestry;for(std::size_t i=0;i<request.ancestry_count;++i)ancestry.emplace_back(request.ancestry[i]);
    const V signature=O{{"query_identity",identity},{"unit_identity",unit_identity},
        {"request",O{{"thread_id",request.thread_id},{"start_ns",request.start_ns},
            {"end_ns",request.end_ns},{"scopes",std::move(scopes)},
            {"ancestry",std::move(ancestry)},{"joint_frame_scope",request.joint_frame_scope}}},
        {"policy",O{{"max_depth",budget.max_depth},{"max_nodes",budget.max_nodes},
            {"minimum_sleep_ns",budget.minimum_sleep_ns},{"graph_depth",budget.graph_depth},
            {"graph_nodes",budget.graph_nodes}}}};
    return short_hash(signature.json());
}

V receipt_signature(const V& identity,const std::string& query_json,
        const std::string& analysis_hash,I generation,V graphs,V completed,V gaps,
        V effective_budget,V visited,V frontier) {
    V signature=V::object();
    signature["identity"]=identity;signature["query_json"]=query_json;
    signature["analysis_fingerprint"]=analysis_hash;signature["generation"]=generation;
    signature["wait_graphs"]=std::move(graphs);signature["completed"]=std::move(completed);
    signature["quality_gaps"]=std::move(gaps);signature["effective_budget"]=std::move(effective_budget);
    signature["visited"]=std::move(visited);signature["frontier"]=std::move(frontier);
    return signature;
}

Value finish_receipt(V receipt,const std::string& query_key,const std::string& integrity) {
    bool resumable=false;
    for(const auto& row:get(receipt,"frontier").items())if(!get(row,"nodes").items().empty())resumable=true;
    const V token=resumable?V("native-dependency/1/"+integrity):V();
    receipt["query_identity"]=std::move(receipt["identity"]);
    auto& fields=std::get<O>(receipt.data);
    fields.erase("identity");fields.erase("query_json");
    receipt["schema"]="native-dependency-continuation/1";
    receipt["query_fingerprint"]=query_key;
    receipt["receipt_fingerprint"]=integrity;
    receipt["status"]=get(receipt.at("completed"),"status");receipt["continuation_token"]=token;
    receipt["eligible_observation_ids"]=resumable?A{get(receipt.at("query_identity"),"observation_id")}:A{};
    return receipt;
}

Value make_receipt(const V& identity,const std::string& query_json,const std::string& query_key,
        const std::string& analysis_hash,I generation,I effective_limit,I graph_allowance,
        const analysis::DependencyResult& result,std::string* packed) {
    auto state=serialize_continuation_state(result.wait_graph_states);
    A gaps;for(const auto& gap:result.quality_gaps)gaps.push_back(gap);
    V effective_budget=O{{"max_dependency_nodes",effective_limit},
        {"remaining_dependency_nodes",result.remaining_nodes},
        {"investigated_dependency_nodes",result.investigated_nodes},
        {"graph_node_allowance",graph_allowance}};
    auto receipt=receipt_signature(identity,query_json,analysis_hash,generation,
        std::move(state["graph_states"]),serialize_result(result),std::move(gaps),
        std::move(effective_budget),std::move(state["visited"]),std::move(state["frontier"]));
    // The exact bytes used for the fingerprint already contain every column
    // and the complete outcome. Keep them only for private direct-card replay.
    auto bytes=receipt.json();
    const auto integrity=short_hash(bytes);
    if(packed)*packed=std::move(bytes);
    return finish_receipt(std::move(receipt),query_key,integrity);
}

analysis::DependencyResult cached_result(const V& receipt) {
    return deserialize_result(get(receipt,"completed"));
}
bool is_frontier(const V& receipt) {
    const auto* rows=array(get(receipt,"frontier"));if(!rows)return false;
    for(const auto& row:*rows)if(const auto* nodes=array(get(row,"nodes"));nodes&&!nodes->empty())return true;
    return false;
}
}

DependencyExecutionResult execute_dependency_investigation(analysis::DependencySource& source,
        const analysis::DependencyRequest& request,const analysis::DependencyBudget& budget,
        analysis::PreparedDependencyFrame root,const analysis::DependencyFrameBuilder& builder,
        const facts::Value& query_identity,const facts::Value& execution,facts::Value& budget_state) {
    if(!object(execution))throw std::invalid_argument("_native_execution must be an object");
    validate_identity(query_identity,request);
    const V& unit_identity=get(execution,"unit_identity");
    if(unit_identity.null())throw std::invalid_argument("_native_execution.unit_identity is required");
    const std::string query_json=query_identity.json();
    const std::string query_key=short_hash(query_json);
    const std::string analysis_hash=analysis_fingerprint(query_identity,unit_identity,request,budget);
    const std::string observation_id=text(get(query_identity,"observation_id"));
    const V& continuation_input=get(execution,"continuation");
    const V& previous=get(continuation_input,"previous");
    const V& continuation_request=get(execution,"continuation_request");
    const V* prior=find_prior_receipt(previous,observation_id);
    if(prior) {
        if(text(get(*prior,"schema"))!="native-dependency-continuation/1"||
                text(get(*prior,"query_fingerprint"))!=query_key||
                get(*prior,"query_identity").json()!=query_json||
                text(get(*prior,"analysis_fingerprint"))!=analysis_hash)
            throw std::invalid_argument("dependency continuation rejected because query identity changed");
        const auto expected=short_hash(receipt_signature(get(*prior,"query_identity"),query_json,analysis_hash,
            get(*prior,"generation").integer(),get(*prior,"wait_graphs"),get(*prior,"completed"),
            get(*prior,"quality_gaps"),get(*prior,"effective_budget"),get(*prior,"visited"),get(*prior,"frontier")).json());
        if(text(get(*prior,"receipt_fingerprint"))!=expected)
            throw std::invalid_argument("dependency continuation receipt integrity check failed");
        const auto token=text(get(*prior,"continuation_token"));
        if((is_frontier(*prior)&&token!="native-dependency/1/"+expected)||
                (!is_frontier(*prior)&&!get(*prior,"continuation_token").null()))
            throw std::invalid_argument("dependency continuation token does not match its saved state");
    }

    const auto has_request=object(continuation_request)!=nullptr;
    const auto* direct=std::get_if<bool>(&get(execution,"direct_cards").data);
    const bool pack_initial=direct&&*direct&&get(execution,"compact_dependency_budget").integer()&&
        !has_request&&previous.null();
    I generation=1,additional_nodes=0;
    if(has_request) {
        if(!integer(get(continuation_request,"generation"),generation)||generation<1||
                !integer(get(continuation_request,"additional_nodes"),additional_nodes)||
                additional_nodes<1||additional_nodes>kMaximumBudget)
            throw std::invalid_argument("continuation_request generation/additional_nodes is invalid");
    }
    if(has_request&&!selected_observation(continuation_request,observation_id)) {
        if(!prior)throw std::invalid_argument("unselected observation has no saved dependency result");
        return {cached_result(*prior),*prior};
    }
    if(!has_request&&prior) return {cached_result(*prior),*prior};
    if(!has_request&&!previous.null()&&!prior&&text(get(previous,"status"))!="cancelled")
        throw std::invalid_argument("previous continuation has no dependency receipt for this observation");
    if(has_request&&!prior)throw std::invalid_argument("dependency continuation receipt is missing");
    if(has_request&&(!object(get(continuation_input,"completed_analysis"))))
        throw std::invalid_argument("continuation.completed_analysis must be the previous full analysis object");

    I prior_generation=0,prior_limit=0,prior_remaining=0,prior_investigated=0;
    std::vector<analysis::DependencyWaitGraphState> saved_states;
    I effective_limit=budget.remaining_nodes?*budget.remaining_nodes:budget.max_nodes;
    I replay_allowance=effective_limit;
    if(prior) {
        if(!integer(get(*prior,"generation"),prior_generation)||prior_generation<1||
                !integer(get(get(*prior,"effective_budget"),"max_dependency_nodes"),prior_limit)||prior_limit<0||
                !integer(get(get(*prior,"effective_budget"),"remaining_dependency_nodes"),prior_remaining)||
                !integer(get(get(*prior,"effective_budget"),"investigated_dependency_nodes"),prior_investigated)||
                prior_remaining<0||prior_investigated<0||prior_limit>kMaximumBudget)
            throw std::invalid_argument("saved dependency continuation budget is invalid");
        if(!is_frontier(*prior))
            throw std::invalid_argument("dependency continuation rejected because no resumable frontier remains");
        if(generation!=prior_generation+1)
            throw std::invalid_argument("dependency continuation generation is stale or skipped");
        saved_states=parse_graph_states(get(*prior,"wait_graphs"));
        if(prior_investigated>kMaximumBudget-prior_remaining||
                prior_investigated+prior_remaining>prior_limit)
            throw std::invalid_argument("dependency continuation grant exceeds its node budget");
        replay_allowance=prior_investigated+prior_remaining;
        effective_limit=prior_limit;
    }
    if(effective_limit<0||effective_limit>kMaximumBudget||replay_allowance<0||replay_allowance>kMaximumBudget)
        throw std::invalid_argument("effective dependency budget is outside the supported range");

    (void)read_object(budget_state,"budget state");
    const auto& ledger=get(budget_state,"native_dependency_continuation");
    (void)read_object(ledger,"native dependency continuation ledger");
    const auto* saved_queries=read_object(get(ledger,"queries"),"native dependency query ledger");
    const O empty_queries;
    const auto& queries=saved_queries?*saved_queries:empty_queries;
    auto query_entry=queries.find(query_key);
    if(query_entry!=queries.end()&&text(get(query_entry->second,"query_json"))!=query_json)
        throw std::invalid_argument("dependency query fingerprint collision");

    const auto cached_result=[&](const V& outcome,const V& continuation)->DependencyExecutionResult {
        auto result=deserialize_result(outcome);
        if(root.project) {
            // A cached graph outcome does not run the caller's frame projector.
            // Replay only its saved graph to restore that transient projection:
            // no new graph nodes, grants, receipt fields or persisted payloads.
            I limit=0,visited=0,remaining=0;
            const auto& saved=get(continuation,"effective_budget");
            if(!integer(get(saved,"max_dependency_nodes"),limit)||limit<0||limit>kMaximumBudget||
               !integer(get(saved,"investigated_dependency_nodes"),visited)||visited<0||
               !integer(get(saved,"remaining_dependency_nodes"),remaining)||remaining<0||
               visited>limit||remaining>limit-visited)
                throw std::invalid_argument("cached dependency budget receipt is invalid");
            auto states=parse_graph_states(get(continuation,"wait_graphs"));
            auto allowance=visited+remaining;
            auto replay_budget=budget;replay_budget.max_nodes=limit;replay_budget.remaining_nodes=&allowance;
            auto replay=analysis::continue_dependencies(source,request,replay_budget,std::move(root),builder,states,0);
            if(replay.status==analysis::DependencyStatus::cancelled)
                return {std::move(replay),continuation};
        }
        return {std::move(result),continuation};
    };
    std::string request_signature;
    std::string grant_key;
    if(has_request) {
        request_signature=V(O{{"unit_identity",unit_identity},{"query_identity",query_identity},
            {"analysis_fingerprint",analysis_hash},
            {"generation",generation},{"additional_nodes",additional_nodes},
            {"observation_ids",get(continuation_request,"observation_ids")}}).json();
        grant_key=short_hash(request_signature);
        const V* grants_value=query_entry==queries.end()?nullptr:field(query_entry->second,"grants");
        if(grants_value) {
            const auto* grants=object(*grants_value);
            if(!grants)throw std::invalid_argument("dependency grant ledger must be an object");
            const auto found=grants->find(grant_key);
            if(found!=grants->end()) {
                if(text(get(found->second,"request_signature"))!=request_signature)
                    throw std::invalid_argument("dependency grant fingerprint collision");
                if(const auto* cached=field(found->second,"outcome")) {
                    const auto& cached_continuation=get(found->second,"continuation");
                    return cached_result(*cached,cached_continuation);
                }
            }
            for(const auto& entry:*grants)if(get(entry.second,"generation").integer()==generation&&entry.first!=grant_key)
                throw std::invalid_argument("a different dependency grant already used this generation");
        }
    } else if(query_entry!=queries.end()) {
        if(text(get(query_entry->second,"analysis_fingerprint"))!=analysis_hash)
            throw std::invalid_argument("dependency analysis policy changed for an existing query");
        V restored;
        if(pack_initial)if(const auto* packed=field(query_entry->second,"_initial_signature")) {
            const auto& bytes=std::get<std::string>(packed->data);
            // Restore one known query. The existing cached replay below owns
            // cancellation and returns the original receipt on cancellation.
            restored=finish_receipt(parse_json(bytes),query_key,short_hash(bytes));
        }
        const auto& cached_continuation=restored.null()?get(query_entry->second,"initial_continuation"):restored;
        const auto* cached=get(execution,"compact_dependency_budget").integer()
            ?field(cached_continuation,"completed"):field(query_entry->second,"initial_outcome");
        if(cached) {
            I saved_limit=0;
            if(!integer(get(get(cached_continuation,"effective_budget"),"max_dependency_nodes"),saved_limit)||
                    saved_limit!=effective_limit)
                throw std::invalid_argument("initial dependency budget changed for an existing query");
            return cached_result(*cached,cached_continuation);
        }
    }

    I run_allowance=replay_allowance;
    analysis::DependencyBudget run_budget=budget;
    run_budget.max_nodes=effective_limit;run_budget.remaining_nodes=&run_allowance;
    const I graph_allowance=has_request?additional_nodes:0;
    auto result=prior?analysis::continue_dependencies(source,request,run_budget,std::move(root),builder,
        saved_states,graph_allowance):analysis::analyze_dependencies(source,request,run_budget,std::move(root),builder);
    if(result.status==analysis::DependencyStatus::cancelled) {
        if(prior)return {std::move(result),*prior};
        V cancelled=O{{"schema","native-dependency-continuation/1"},
            {"query_identity",query_identity},{"query_fingerprint",query_key},
            {"analysis_fingerprint",analysis_hash},{"generation",0},
            {"status","cancelled"},{"continuation_token",V()},{"eligible_observation_ids",A{}}};
        return {std::move(result),std::move(cancelled)};
    }
    // A failed/incomplete native execution must not replace a resumable receipt
    // with a root-only projection that has no actual graph state.
    if(prior&&result.status==analysis::DependencyStatus::unresolved&&result.wait_graph_states.empty())
        return {std::move(result),*prior};
    if(prior)if(const auto* old_gaps=array(get(*prior,"quality_gaps"))) {
        for(const auto& gap:*old_gaps)if(std::none_of(result.quality_gaps.begin(),result.quality_gaps.end(),
                [&](const V& current){return current.json()==gap.json();}))result.quality_gaps.push_back(gap);
    }
    const I receipt_generation=has_request?generation:1;
    std::string packed;
    auto receipt=make_receipt(query_identity,query_json,query_key,analysis_hash,receipt_generation,effective_limit,
        has_request?additional_nodes:budget.graph_nodes,result,pack_initial?&packed:nullptr);
    V staged_query=query_entry==queries.end()?V::object():query_entry->second;
    auto& query_row=require_object(staged_query,"native dependency query receipt");
    query_row["query_json"]=query_json;query_row["query_identity"]=query_identity;
    query_row["analysis_fingerprint"]=analysis_hash;
    if(has_request) {
        auto& grants=require_object(query_row["grants"],"native dependency grant ledger");
        V grant=V::object();grant["request_signature"]=request_signature;
        grant["generation"]=generation;grant["additional_nodes"]=additional_nodes;
        grant["effective_limit"]=effective_limit;grant["outcome"]=serialize_result(result);
        grant["continuation"]=receipt;grants[grant_key]=std::move(grant);
    } else if(pack_initial) {
        query_row["_initial_signature"]=std::move(packed);
    } else {
        if(!get(execution,"compact_dependency_budget").integer()) {
            query_row["initial_outcome"]=serialize_result(result);
            query_row["initial_continuation"]=receipt;
        } else {
            // Fresh card runs keep the graph once in the ledger. Only the
            // projection fields are needed before an explicit owned export.
            auto& saved=query_row["initial_continuation"];
            saved=std::move(receipt);
            receipt=V::object();
            receipt["_initial_query"]=query_key;
            for(const auto* key:{"query_identity","receipt_fingerprint","frontier","generation",
                    "continuation_token","effective_budget"})receipt[key]=get(saved,key);
        }
    }
    commit_query(budget_state,query_key,std::move(staged_query));
    return {std::move(result),std::move(receipt)};
}
}
