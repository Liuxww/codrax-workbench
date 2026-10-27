#include "unit_scope_identity.h"
#include "unit_cross_frame_opportunities.h"
#include "analysis_unit_contract.h"
#include "native_result_transport.h"
#include "unit_reduction_inputs.h"
#include "unit_json.h"
#include "unit_completion.h"
#include "unit_finding_projection.h"
#include "unit_business.h"
#include "unit_optimization_advisor.h"
#include "unit_investigation.h"
#include "unit_frame_difference.h"
#include "unit_frame_matching.h"
#include "unit_fragments.h"
#include "unit_tools.h"
#include "unit_grouping.h"
#include "unit_source_projection.h"
#include "unit_source_probe.h"
#include "unit_work_evidence_budget.h"
#include "unit_render_ui_rt.h"
#include "unit_startup_observations.h"
#include "unit_harmony_startup_phases.h"
#include "unit_memory_observation.h"
#include "unit_execution_progress.h"
#include "unit_oh_rs_frames.h"
#include "unit_oh_frame_dependencies.h"
#include <algorithm>
#include <optional>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <map>
#include <set>
#include <stdexcept>
#include <tuple>
#include <utility>

namespace perfsage::unit {
struct OwnedUnitOutcome {facts::Value value;};
namespace {
using facts::Array;
using facts::Object;
class Cancelled final:public std::runtime_error {
public:Cancelled():std::runtime_error("native analysis unit cancelled"){}
};
class StageVariantError final:public std::bad_variant_access {
    std::string detail;
public:
    StageVariantError(const char* stage,const char* reason):
        detail(std::string("native unit stage=")+stage+": value type mismatch: "+reason){}
    const char* what()const noexcept override{return detail.c_str();}
};
void check(const ControlView& control){if(control.cancelled&&*control.cancelled)throw Cancelled();}
const Object& object(const Value& value,const char* name){
    const auto* result=std::get_if<Object>(&value.data);
    if(!result)throw std::invalid_argument(std::string(name)+" must be an object");return *result;
}
const Array& array(const Value& value,const char* name){
    const auto* result=std::get_if<Array>(&value.data);
    if(!result)throw std::invalid_argument(std::string(name)+" must be an array");return *result;
}
std::string text(const Value& value,const char* name){
    const auto result=value.text();
    if(result.empty()||result.find('\0')!=std::string::npos)throw std::invalid_argument(std::string("invalid ")+name);
    return result;
}
const Value& field(const Value& parent,const char* key){object(parent,"parent document");return parent.at(key);}
ControlView execution_control(const Value& request,ControlView control) {
    if(!field(request,"execution_slots").null()){
        const auto* slots=std::get_if<I>(&request.at("execution_slots").data);
        if(!slots||*slots<1)throw std::invalid_argument("invalid leased native workers");
        control.workers=std::size_t(*slots);
    }
    return control;
}
void merge_unique(Value& target,Value&& source){
    auto& destination=std::get<Object>(target.data);
    object(source,"analysis fields");
    for(auto& item:std::get<Object>(source.data))
        if(!destination.emplace(item.first,std::move(item.second)).second)
            throw std::runtime_error("native modules produced overlapping business field: "+item.first);
}
void identity(Value& target,const char* key,const Value& value){
    auto& destination=std::get<Object>(target.data);const auto existing=destination.find(key);
    if(existing==destination.end())destination.emplace(key,value);
    else if(existing->second.text()!=value.text())throw std::runtime_error(std::string("native output identity mismatch: ")+key);
}
Value source_identities(const Value& manifest){
    Array identities;
    for(const auto& source:array(field(manifest,"sources"),"manifest.sources")){
        Object row;
        for(const auto* key:{"source_id","sha256","side","file_identity","plan_identity","test_case_name","test_case_execution_id"}){
            const auto& value=field(source,key);if(!value.null())row.emplace(key,value);
        }
        identities.emplace_back(std::move(row));
    }return identities;
}
// Called only after unchanged M02/M03 -> U02 -> O04/R13 consumers finish.
// Missing trusted occupancy is an explicit denial, never a zero-prior grant.
void append_completed_render_ui_rt(const Value& findings,const Value& unit,
        EvidenceMemoryReservation* completed,Value& analysis,Value& payload,
        const ControlView& control) {
    check(control);
    if(!completed||completed->derived_bytes>8*1024*1024||
            completed->string_bytes>256*1024)return;
    auto optional=project_render_ui_rt_evidence(findings,unit,*completed,control);
    if(std::get<Object>(optional.evidence.data).empty())return;
    auto& a=std::get<Object>(analysis.data);auto& p=std::get<Object>(payload.data);
    if(a.count("render_ui_rt_evidence")||p.count("render_ui_rt_evidence"))
        throw std::runtime_error("overlapping render UI/RT evidence");
    // The projector prepays its temporary and two retained result copies.
    const auto committed=combine_evidence_reservations(*completed,optional.reservation);
    p.emplace("render_ui_rt_evidence",optional.evidence);
    a.emplace("render_ui_rt_evidence",std::move(optional.evidence));
    *completed=committed;
}
void validate_request(const Value& request){
    if(text(field(request,"schema"),"request.schema")!="native-analysis-unit-request/1")
        throw std::invalid_argument("unsupported native analysis unit request");
    text(field(request,"unit_identity"),"unit_identity");text(field(request,"analysis_fingerprint"),"analysis_fingerprint");
    text(field(request,"attempt"),"attempt");
    const auto kind=text(field(request,"kind"),"kind");
    if(kind!="trace"&&kind!="fence-gap"&&kind!="startup")throw std::invalid_argument("unsupported native unit kind");
    const auto& deferred=field(request,"defer_frame_explanations");
    if(!deferred.null()&&(!std::holds_alternative<bool>(deferred.data)||kind!="trace"))
        throw std::invalid_argument("invalid deferred frame explanation request");
    (void)optimization_output_requested(request);
    if(!field(request,"output_profile").null()&&kind!="trace")
        throw std::invalid_argument("native output profile is only supported for trace units");
    const auto& manifest=field(request,"manifest");object(manifest,"manifest");
    object(field(manifest,"config"),"manifest.config");object(field(request,"budget_receipt"),"budget_receipt");
    object(field(request,"continuation"),"continuation");array(field(request,"input_assets"),"input_assets");
    const auto& sources=array(field(manifest,"sources"),"manifest.sources");
    if(sources.empty()&&field(request,"planning_mode").text()!="source_probe")
        throw std::invalid_argument("native unit has no sources");
    std::set<std::string> ids;
    for(const auto& source:sources){
        const auto id=text(field(source,"source_id"),"source_id");
        if(!ids.insert(id).second)throw std::invalid_argument("duplicate native unit source identity");
        text(field(source,"path"),"source.path");const auto side=text(field(source,"side"),"source.side");
        if(side!="target"&&side!="baseline")throw std::invalid_argument("invalid native unit source role");
    }
    std::set<std::string> assets;
    for(const auto& asset:array(field(request,"input_assets"),"input_assets")){
        const auto source_id=text(field(asset,"source_id"),"asset.source_id");
        if(!ids.count(source_id))throw std::invalid_argument("native asset belongs to another source");
        if(!assets.insert(source_id).second)throw std::invalid_argument("duplicate native source asset");
        text(field(asset,"path"),"asset.path");
    }
    if(kind!="trace")array(field(request,"rows"),"rows");
}
std::vector<ScopeRequest> materialize_requests(const std::vector<ScopeRequest>& requests,ScopeQueryPort& queries,
        EvidenceSet& evidence,const ControlView& control){
    using Ranges=std::vector<std::tuple<I,I,I>>;
    using Key=std::tuple<std::size_t,I,std::string,std::string,Ranges>;
    const auto key_for=[](const ScopeRequest& request)->Key{
        Ranges ranges;ranges.reserve(request.ranges.size());
        for(const auto& range:request.ranges)ranges.emplace_back(range.tid,range.start_ns,range.end_ns);
        return {request.source_index,request.tid,request.profile,canonical_request_identity(request.identity).json(),std::move(ranges)};
    };
    std::set<Key> requested;
    std::vector<ScopeRequest> added;
    for(const auto& previous:evidence.additional)requested.insert(key_for(previous.request));
    for(const auto& request:requests){
        check(control);
        // Unavailable is also a completed query attempt. Repeating the same
        // immutable request cannot repair missing facts or replenish a budget.
        if(!requested.insert(key_for(request)).second)continue;
        auto result=queries.query(request);check(control);
        evidence.additional.push_back({request,std::move(result)});added.push_back(request);}
    return added;
}
void merge_investigation(InvestigationResults& current,InvestigationResults incoming,
        const std::vector<ScopeRequest>& authorized_requests){
    // A deep request can replace its own earlier shallow measurement, never an
    // already-decided root. Keep the original finding position and require the
    // complete original scope identity carried by the native planner.
    auto& additions=std::get<Array>(incoming.findings.data);
    auto& existing_findings=std::get<Array>(current.findings.data);
    std::set<std::string> promoted_observations;
    std::set<std::string> promoted_scopes;
    for(auto cursor=additions.begin();cursor!=additions.end();) {
        const auto& promotion=cursor->at("root_promotion");
        const bool root_promotion=std::holds_alternative<Object>(promotion.data)&&
            promotion.at("status").text()=="authorized";
        auto original=std::find_if(existing_findings.begin(),existing_findings.end(),
            [&](const auto& finding){return finding.at("observation_id").json()==cursor->at("observation_id").json();});
        const auto purpose=cursor->at("analysis_purpose").text();
        const bool reference_promotion=original!=existing_findings.end()&&
            (purpose=="normal_control"||purpose=="baseline_frame_reference")&&
            original->at("analysis_purpose").text()==purpose&&
            original->at("analysis_depth").text()=="shallow"&&cursor->at("analysis_depth").text()=="deep"&&
            cursor->at("analysis_status").text()!="unassessed"&&
            !cursor->at("request_identity").null()&&
            same_request_identity(original->at("request_identity"),cursor->at("request_identity"));
        if(!root_promotion&&!reference_promotion){++cursor;continue;}
        const auto& identity=cursor->at("request_identity");
        const bool authorized=std::any_of(authorized_requests.begin(),authorized_requests.end(),
            [&](const auto& request){return same_request_identity(request.identity,identity)&&
                (request.profile=="all"||request.profile=="deep");});
        if(!authorized||original==existing_findings.end()||original->at("analysis_depth").text()!="shallow"||
           cursor->at("analysis_depth").text()!="deep"||
           !same_scope_identity(original->at("scope_identity"),cursor->at("scope_identity"))||
           (root_promotion&&!same_scope_identity(original->at("scope_identity"),promotion.at("original_scope_identity")))||
           original->at("side").json()!=cursor->at("side").json()||
           original->at("metric_kind").json()!=cursor->at("metric_kind").json()||
           original->at("source_id").json()!=cursor->at("source_id").json())
            throw std::runtime_error("incremental root promotion does not match an authorized shallow scope");
        promoted_observations.insert(cursor->at("observation_id").json());
        promoted_scopes.insert(canonical_scope_identity(cursor->at("scope_identity")).json());
        *original=std::move(*cursor);cursor=additions.erase(cursor);
    }
    const auto append=[](Value& destination,Value& source,const char* name){
        auto& target=std::get<Array>(destination.data);
        const auto key_for=[&](const Value& row){
            if(!std::holds_alternative<Object>(row.data))return row.json();
            if(std::string(name)=="findings"){
                if(!row.at("observation_id").null())return row.at("observation_id").json();
                if(!row.at("scope_identity").null())return canonical_scope_identity(row.at("scope_identity")).json();
            }
            if(std::string(name)=="explanation receipts")
                return Value(Object{{"scope",canonical_scope_identity(row.at("scope"))},{"mechanism",row.at("mechanism")},
                    {"id",row.at("id")},{"signature_key",row.at("signature_key")}}).json();
            if(!row.at("id").null())return row.at("id").json();
            return row.json();
        };
        std::map<std::string,std::string> existing;
        for(const auto& row:target)existing.emplace(key_for(row),row.json());
        for(auto& row:std::get<Array>(source.data)){
            const auto key=key_for(row),content=row.json();const auto found=existing.find(key);
            if(found!=existing.end()){
                if(found->second!=content)throw std::runtime_error(std::string("conflicting incremental ")+name+" identity");
                continue;
            }
            existing.emplace(key,content);target.push_back(std::move(row));
        }
    };
    const auto replace_promoted=[&](Value& destination,Value& source,const char* key="observation_id"){
        if(!std::holds_alternative<Array>(destination.data)||!std::holds_alternative<Array>(source.data))return;
        auto& target=std::get<Array>(destination.data);
        auto& rows=std::get<Array>(source.data);
        for(auto cursor=rows.begin();cursor!=rows.end();){
            if(!std::holds_alternative<Object>(cursor->data)||
               !promoted_observations.count(cursor->at("observation_id").json())){++cursor;continue;}
            const auto existing=std::find_if(target.begin(),target.end(),[&](const auto& row){
                return std::holds_alternative<Object>(row.data)&&
                    row.at(key).json()==cursor->at(key).json();});
            if(existing==target.end()){++cursor;continue;}
            *existing=std::move(*cursor);cursor=rows.erase(cursor);
        }
    };
    const auto receipt_key=[](const Value& row){return Value(Object{{"scope",canonical_scope_identity(row.at("scope"))},
        {"mechanism",row.at("mechanism")},{"id",row.at("id")},{"signature_key",row.at("signature_key")}}).json();};
    auto& incoming_receipts=std::get<Array>(incoming.explanation_receipts.data);
    auto& existing_receipts=std::get<Array>(current.explanation_receipts.data);
    for(auto cursor=incoming_receipts.begin();cursor!=incoming_receipts.end();) {
        if(!promoted_scopes.count(canonical_scope_identity(cursor->at("scope")).json())){++cursor;continue;}
        const auto identity=receipt_key(*cursor);
        const auto old=std::find_if(existing_receipts.begin(),existing_receipts.end(),
            [&](const auto& row){return receipt_key(row)==identity;});
        if(old==existing_receipts.end()){++cursor;continue;}
        *old=std::move(*cursor);cursor=incoming_receipts.erase(cursor);
    }
    replace_promoted(current.decisions,incoming.decisions,"id");
    replace_promoted(current.optimizations,incoming.optimizations,"id");
    append(current.findings,incoming.findings,"findings");
    append(current.decisions,incoming.decisions,"decisions");
    append(current.optimizations,incoming.optimizations,"optimizations");
    append(current.explanation_receipts,incoming.explanation_receipts,"explanation receipts");
    // Display receipts are computed evidence, not report-only decoration. Keep
    // incremental producers visible to the final native population reducer.
    for(auto& entry:std::get<Object>(incoming.display_evidence.data)) {
        auto& fields=std::get<Object>(current.display_evidence.data);
        const auto found=fields.find(entry.first);
        if(found==fields.end())fields.emplace(entry.first,std::move(entry.second));
        else if(std::holds_alternative<Array>(found->second.data)&&std::holds_alternative<Array>(entry.second.data)){
            if(entry.first=="scope_findings")replace_promoted(found->second,entry.second);
            append(found->second,entry.second,entry.first.c_str());
        }
        else if(found->second.json()!=entry.second.json())
            throw std::runtime_error("conflicting incremental display evidence");
    }
    if(!object(incoming.model_candidates,"model candidate facts").empty()){
        if(object(current.model_candidates,"model candidate facts").empty())current.model_candidates=std::move(incoming.model_candidates);
        else {
            auto& current_fields=std::get<Object>(current.model_candidates.data);
            const bool unavailable=current.model_candidates.at("status").text()=="unavailable"||
                incoming.model_candidates.at("status").text()=="unavailable";
            for(auto& entry:std::get<Object>(incoming.model_candidates.data)){
                const auto existing=current_fields.find(entry.first);
                if(existing==current_fields.end())current_fields.emplace(entry.first,std::move(entry.second));
                else if(existing->second.json()==entry.second.json())continue;
                else if(unavailable&&(entry.first=="records"||entry.first=="status"||entry.first=="reason"))continue;
                else if(entry.first=="records"&&std::holds_alternative<Array>(existing->second.data)&&std::holds_alternative<Array>(entry.second.data)){
                    replace_promoted(existing->second,entry.second);
                    append(existing->second,entry.second,"findings");
                }
                else if(existing->second.json()!=entry.second.json())throw std::runtime_error("conflicting model candidate policy");
            }
            if(unavailable||current.model_candidates.json().size()>7*1024*1024){
                current.model_candidates["status"]="unavailable";current.model_candidates["records"]=Value();
                current.model_candidates["reason"]="candidate_metadata_limit";
            }
        }
    }
    // Result fields have one producer. New scopes may add array rows, but must
    // never replace an earlier root or collapse incompatible dictionaries.
    for(auto& item:std::get<Object>(incoming.analysis_fields.data)){
        auto& fields=std::get<Object>(current.analysis_fields.data);const auto found=fields.find(item.first);
        if(found==fields.end())fields.emplace(item.first,std::move(item.second));
        else if(found->second.json()!=item.second.json()){
            if(std::holds_alternative<Array>(found->second.data)&&std::holds_alternative<Array>(item.second.data))
                append(found->second,item.second,item.first.c_str());
            else throw std::runtime_error("conflicting incremental investigation field: "+item.first);
        }
    }
    auto& continuation=std::get<Object>(current.continuation.data);
    for(auto& item:std::get<Object>(incoming.continuation.data)){
        const auto found=continuation.find(item.first);
        if(found==continuation.end())continuation.emplace(item.first,std::move(item.second));
        else if(std::holds_alternative<Array>(found->second.data)&&std::holds_alternative<Array>(item.second.data))
            append(found->second,item.second,item.first.c_str());
        else if(std::holds_alternative<Object>(found->second.data)&&std::holds_alternative<Object>(item.second.data)){
            for(auto& entry:std::get<Object>(item.second.data)){
                auto& entries=std::get<Object>(found->second.data);const auto old=entries.find(entry.first);
                if(old==entries.end())entries.emplace(entry.first,std::move(entry.second));
                else if(old->second.json()!=entry.second.json())throw std::runtime_error("conflicting incremental continuation identity");
            }
        }else if(found->second.json()!=item.second.json())throw std::runtime_error("conflicting incremental continuation field");
    }
    if(!object(incoming.diagnostics,"incremental diagnostics").empty()){
        auto& diagnostics=std::get<Object>(current.diagnostics.data);
        auto inserted=diagnostics.emplace("additional_investigations",Array{});
        inserted.first->second.push(std::move(incoming.diagnostics));
    }
}
void require_trace_fields(const Value& result){
    for(const auto* key:{"schema","status","sources","metrics","findings","decisions","optimizations",
            "groups","formal_groups","scope_views","coverage","hypothesis_validation","impact_attribution",
            "grouping_coverage","comparison_contract"})
        if(result.at(key).null())throw std::runtime_error(std::string("native unit omitted business field: ")+key);
}
void bind_observation_identities(ScopePlan& plan,const SourceSet& sources){
    for(auto& scope:plan.scopes){
        if(scope.source_index>=sources.entries.size())throw std::runtime_error("scope belongs to an unknown source");
        auto& observation=scope.observation;
        object(observation,"scope observation");
        const auto& descriptor=sources.entries.at(scope.source_index).descriptor;
        const auto& metric=observation.at("metric");
        const auto& source_id=descriptor.at("source_id");
        if(std::holds_alternative<Object>(metric.data)&&!metric.at("metric_id").null()){
            const auto& location_index=observation.at("location_index");
            const auto index=location_index.null()?Value(I(0)):location_index;
            if(!std::holds_alternative<I>(index.data))throw std::invalid_argument("invalid metric location identity");
            const auto id=stable_integer_identity("observation",Array{metric.at("metric_id"),source_id,index,
                scope.start_ns,scope.end_ns,scope.tid});
            if(!observation.at("observation_id").null()&&observation.at("observation_id").text()!=id)
                throw std::invalid_argument("scope observation identity differs from its metric location");
            observation["observation_id"]=id;
        } else if(observation.at("observation_id").null()||observation.at("observation_id").text().empty()) {
            if(!observation.at("id").text().empty()) {
                observation["observation_id"]=observation.at("id");
            } else {
                // A window can resolve to several frames, and two windows can
                // resolve to the same frame. Bind both the input window and
                // the actual query scope; never use plan order or a random ID.
                const auto& window=observation.at("window").null()?observation:observation.at("window");
                const auto& interval=window.at("analysis_interval").null()?window:window.at("analysis_interval");
                const Value window_identity=Array{window.at("row"),window.at("id"),window.at("observation_id"),
                    interval.at("start_ns"),interval.at("end_ns"),interval.at("start_us"),interval.at("end_us"),
                    interval.at("start_ms"),interval.at("end_ms")};
                observation["observation_id"]=stable_identity("scope-observation",Array{source_id,
                    scope.purpose,scope.start_ns,scope.end_ns,scope.tid,
                    observation.at("frame_identity"),window_identity});
            }
        }
        // Source and population are independent of the selected metric and
        // stay explicit even for non-metric windows and startup scopes.
        for(const auto* key:{"source_id","side"}){
            if(!observation.at(key).null()&&observation.at(key).json()!=descriptor.at(key).json())
                throw std::invalid_argument("scope observation source identity mismatch");
            observation[key]=descriptor.at(key);
        }
        observation["trace_id"]=std::filesystem::u8path(descriptor.at("path").text()).stem().u8string();
        observation["thread_id"]=scope.tid;observation["start_ns"]=scope.start_ns;
        observation["end_ns"]=scope.end_ns;
    }
}
Value investigation_policy(const Value& config,const std::string& kind){
    object(config,"configuration");
    Value policy=config.at("analysis_policy");if(policy.null())policy=Object{};
    object(policy,"analysis_policy");
    const auto& thresholds=config.at("thresholds");object(thresholds,"thresholds");
    if(kind!="trace")for(const auto& item:object(thresholds,"thresholds"))
        if(!item.second.null())policy[item.first]=item.second;
    if(kind=="trace"&&!thresholds.at("supply_threshold_ms").null())
        policy["supply_threshold_ms"]=thresholds.at("supply_threshold_ms");
    policy["_constraints"]=config.at("constraints").null()?Value(Object{}):config.at("constraints");
    Value query_budget=config.at("budgets");object(query_budget,"budgets");
    const auto& wake_minimum=thresholds.at("sleep_wakeup_min_duration_us");
    if(!wake_minimum.null())query_budget["sleep_wakeup_min_duration_us"]=wake_minimum;
    policy["_query_budget"]=std::move(query_budget);
    policy["_native_execution"]=config.at("_native_execution");
    policy["_model_candidate_policy"]=config.at("codrax");
    return policy;
}
}

Value execute_unit(const Value& request,const ControlView& input_control){
    MemoryObservation memory("execute");
    const char* stage="request_validation";
    ExecutionProgress timing;
    const auto enter=[&](const char* name){timing.enter(name);stage=name;};
    try {
    auto control=execution_control(request,input_control);
    control.execution_progress=&timing;
    validate_request(request);check(control);
    memory.context(request.at("unit_identity"));
    const auto& planning_mode=field(request,"planning_mode");
    timing.context(request.at("unit_identity").json(),!planning_mode.null());
    if(!planning_mode.null()&&
       ((text(planning_mode,"planning_mode")!="fragment_inventory"&&planning_mode.text()!="source_probe")||request.at("kind").text()!="trace"))
        throw std::invalid_argument("unsupported native planning mode");
    enter("configuration");
    const auto started=std::chrono::steady_clock::now();
    const auto& manifest=request.at("manifest");
    Value config=manifest.at("config");
    Value investigation_continuation=request.at("continuation");
    // Fact inventory assets are source recovery, not proof of an earlier
    // dependency investigation. Keep the original request for load_sources.
    if(const auto* wrapper=std::get_if<Object>(&investigation_continuation.data)) {
        const auto prior=wrapper->find("previous");
        if(wrapper->size()==1&&prior!=wrapper->end())
            if(const auto* previous=std::get_if<Object>(&prior->second.data)) {
                const auto assets=previous->find("assets");
                if(previous->size()==1&&assets!=previous->end()&&std::holds_alternative<Array>(assets->second.data))
                    investigation_continuation=Value();
            }
    }
    config["_native_execution"]=Object{{"kind",request.at("kind")},{"continuation",investigation_continuation},
        {"continuation_request",request.at("continuation_request")},{"unit_identity",request.at("unit_identity")},
        {"analysis_fingerprint",request.at("analysis_fingerprint")},
        {"preparation_identity",request.at("preparation_identity")}};
    const auto& analysis_owner=field(request,"analysis_unit_identity");
    if(!analysis_owner.null()) {
        if(text(analysis_owner,"analysis_unit_identity").empty())
            throw std::invalid_argument("analysis_unit_identity is empty");
        config["_native_execution"]["unit_identity"]=analysis_owner;
    }
    Value budget=request.at("budget_receipt");
    // These are frozen data sections, not a service locator. Every stage owns
    // only its declared computation; no intermediate stage crosses Python.
    enter("load_sources");
    auto sources=load_sources(manifest.at("sources"),request.at("input_assets"),config,control);check(control);
    memory.mark("trace_loaded");
    const auto& source_rows=array(manifest.at("sources"),"manifest.sources");
    if(sources.entries.size()!=source_rows.size())throw std::runtime_error("native source set omitted an input");
    for(std::size_t i=0;i<sources.entries.size();++i)
        if(field(sources.entries.at(i).descriptor,"source_id").text()!=source_rows[i].at("source_id").text())
            throw std::runtime_error("native source result order/identity mismatch");
    Value range_input=manifest;range_input["kind"]=request.at("kind");range_input["rows"]=request.at("rows");
    range_input["continuation"]=request.at("continuation");
    range_input["continuation_request"]=request.at("continuation_request");
    if(!planning_mode.null()) {
        // Coarse acquisition pass: summarize only this leased batch, retain
        // its durable fact assets and release all Store ownership on return.
        // The global planner consumes bounded JSON summaries, never Stores.
        const bool probing=planning_mode.text()=="source_probe";
        enter(planning_mode.text()=="source_probe"?"source_probe":"fragment_catalogue");
        auto candidates=probing?source_probe(sources,range_input,control):
            collect_fragment_candidates(sources,range_input,config,control);check(control);
        Array descriptors,recovery_assets,source_diagnostics;std::size_t observed=0,unavailable=0;
        for(const auto& source:sources.entries) {
            check(control);descriptors.push_back(source.descriptor);
            if(source.store)++observed;
            else if(!std::holds_alternative<bool>(source.descriptor.at("skipped_invalid").data)||
                    !std::get<bool>(source.descriptor.at("skipped_invalid").data))++unavailable;
            if(!object(source.recovery_asset,"source recovery asset").empty())
                recovery_assets.push_back(source.recovery_asset);
            source_diagnostics.emplace_back(Object{{"source_id",source.descriptor.at("source_id")},
                {"diagnostics",source.diagnostics}});
        }
        const char* status=unavailable?(observed?"partial":"failed"):"succeeded";
        Value analysis=Object{{"status",status},{"execution_status",status},
            {"run_id",manifest.at("run_id")},{"analysis_fingerprint",request.at("analysis_fingerprint")},
            {"planning_mode",planning_mode},{"sources",std::move(descriptors)}};
        analysis[probing?"source_probe":"fragment_candidates"]=std::move(candidates);
        Value receipt=Object{{"schema","native-analysis-unit-receipt/1"},
            {"unit_identity",request.at("unit_identity")},{"analysis_fingerprint",request.at("analysis_fingerprint")},
            {"analysis_unit_identity",analysis_owner.null()?request.at("unit_identity"):analysis_owner},
            {"kind",request.at("kind")},{"source_identities",source_identities(manifest)},
            {"run_id",manifest.at("run_id")},{"configuration",manifest.at("config")},
            {"budget_receipt",budget},{"payload",Object{{"planning_mode",planning_mode}}}};
        Value continuation=Object{{"investigation",Object{{"dependency_queries",Object{}},
                {"eligible_observation_ids",Array{}}}},
            {"population",Object{}},{"budget_receipt",budget},{"assets",std::move(recovery_assets)}};
        const auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
        check(control);
        return Object{{"schema","native-analysis-unit-result/1"},{"unit_identity",request.at("unit_identity")},
            {"analysis_fingerprint",request.at("analysis_fingerprint")},{"attempt",request.at("attempt")},
            {"analysis",std::move(analysis)},{"receipt",std::move(receipt)},{"continuation",std::move(continuation)},
            {"diagnostics",Object{{"elapsed_ms",elapsed},{"sources",I(sources.entries.size())},
                {"source_diagnostics",std::move(source_diagnostics)},{"scopes",I(0)},
                {"planning_mode",planning_mode}}}};
    }
    enter("plan_scopes");
    auto plan=plan_scopes(sources,range_input,config,control);check(control);
    memory.mark("frames_and_scopes_planned");
    enter("bind_observation_identities");
    bind_observation_identities(plan,sources);
    enter("operation_detail_demand");
    operation_analysis::apply_operation_detail_demand(plan,sources,range_input,control);
    enter("make_scope_queries");
    Value query_configuration=config;
    if(request.at("kind").text()=="startup") {
        const auto& startup=field(config,"startup_analysis");
        const auto& maximum=field(startup,"max_explanation_queries");
        if(!maximum.null()) {
            if(query_configuration.at("analysis_policy").null())query_configuration["analysis_policy"]=Object{};
            query_configuration["analysis_policy"]["max_explanation_queries"]=maximum;
        }
    }
    auto queries=make_scope_queries(sources,query_configuration,budget,control,&plan.comparison_count_only_sources);
    memory.mark("query_session_created");
    if(!queries)throw std::runtime_error("native unit query session unavailable");
    enter("measure_scopes");
    auto evidence=measure_scopes(plan,*queries,control);check(control);
    memory.mark("initial_queries_measured");
    if(evidence.scopes.size()!=plan.scopes.size())throw std::runtime_error("native measurement order/coverage mismatch");
    enter("plan_comparisons");
    auto comparisons=plan_comparisons(sources,plan,evidence,range_input,config,budget,control);check(control);
    // Fixed identity field is covered by the producer's prepaid audit header.
    const bool independent_windows=request.at("kind").text()=="fence-gap";
    if(!independent_windows)if(auto* audit=std::get_if<Object>(&comparisons.contract["frame_matching"]["matching_audit"].data)) {
        const auto* unit_ref=std::get_if<std::string>(&request.at("unit_identity").data);
        (*audit)["unit_ref"]=unit_ref&&unit_ref->size()<=256?Value(*unit_ref):Value();
    }
    enter("comparison_contract");
    // The comparison planner already composes the canonical metric contract
    // with frame correspondence; do not calculate metric pairing twice.
    enter("comparison_evidence");
    auto initial_requests=materialize_requests(comparisons.evidence_requests,*queries,evidence,control);
    operation_analysis::complete_frame_comparisons(comparisons,evidence,control);
    enter("comparison_measurements");
    // Bind to the frozen original configuration and actual loaded artifact.
    // No caller-provided allowance or previously saved JSON grants basic work.
    const Value comparison_selection=Object{{"kind",request.at("kind")}};
    const Value measurement_binding=Object{{"unit_identity",request.at("unit_identity")},
        {"analysis_fingerprint",request.at("analysis_fingerprint")},
        {"configuration_ref",sha256_bytes(manifest.at("config").json())},
        {"implementation_revision",request.at("implementation").at("artifact_sha256")}};
    operation_analysis::measure_comparison_population(sources,plan,evidence,comparisons,*queries,
        comparison_selection,measurement_binding,budget,control);
    check(control);
    auto rounds=I(3);
    memory.mark("comparison_measured");
    const auto& iterative=config.at("iterative_analysis");
    if(!iterative.null()){
        object(iterative,"iterative_analysis");const auto& configured=iterative.at("max_rounds");
        if(!configured.null()){
            const auto* count=std::get_if<I>(&configured.data);
            if(!count||*count<1)throw std::invalid_argument("invalid iterative max_rounds");rounds=*count;
        }
    }
    // Original scopes have already been measured with profile=all. Population
    // rounds query contrast/control scopes; they do not change the immutable
    // facts of these roots. Replaying root investigation would consume the
    // same dependency-node budget again and could degrade an earlier verdict.
    enter("investigation_policy");
    const auto root_policy=investigation_policy(config,request.at("kind").text());
    enter("investigate_scopes");
    auto investigation=investigate_scopes(sources,plan,evidence,comparisons,*queries,root_policy,budget,control);
    check(control);
    if(independent_windows) {
        enter("window_raw_preview");
        append_window_raw_previews(sources,plan,*queries,investigation,control);
        check(control);
    }
    enter("finding_projection");
    memory.mark("root_causes_investigated");
    project_finding_envelopes(investigation,plan,sources,comparisons);
    std::map<std::string,const Value*> operation_bindings;
    for(const auto& binding:comparisons.operation_bindings.items())
        operation_bindings.emplace(binding.at("observation_id").json(),&binding);
    for(auto& finding:investigation.findings.items()) {
        const auto binding=operation_bindings.find(finding.at("observation_id").json());
        if(binding==operation_bindings.end())continue;
        const auto& scope=binding->second->at("scope");
        if(std::holds_alternative<Object>(scope.data))
            for(const auto& field:std::get<Object>(scope.data))finding["scope"][field.first]=field.second;
        if(!binding->second->at("operation_alignment").null())
            finding["operation_alignment"]=binding->second->at("operation_alignment");
        finding["result"]["scope"]=finding.at("scope");
        const auto source_index=finding.at("scope_identity").at("source_index").integer(-1);
        if(source_index>=0&&std::size_t(source_index)<sources.entries.size()) {
            finding["physical_execution_identity"]=physical_execution_identity(
                sources.entries.at(std::size_t(source_index)).descriptor,finding.at("scope"));
            finding["result"]["physical_execution_identity"]=finding.at("physical_execution_identity");
        }
    }
    const auto investigate_new=[&](const std::vector<ScopeRequest>& requests){
        if(requests.empty())return;
        enter("investigate_requested_scopes");
        auto additional=investigate_requested_scopes(sources,plan,evidence,comparisons,*queries,
            root_policy,budget,requests,control);check(control);
        merge_investigation(investigation,std::move(additional),requests);
        refresh_fence_window_contributions(investigation,plan);
    };
    investigate_new(initial_requests);
    const auto investigate_differences=[&]() {
        enter("frame_difference_investigation");
        append_frame_differences(sources,plan,evidence,comparisons,*queries,root_policy,budget,control,investigation);
        check(control);
    };
    if(request.at("kind").text()!="trace")investigate_differences();
    const auto prepare_scoped_explanations=[&]() {
        if(config.at("jank_detection").at("mode").text()!="present_fence")
            append_oh_frame_dependencies(sources,investigation.findings,control);
        // Trace results are projected after population validation. Window and
        // startup details snapshot their findings during validation, so invoke
        // that SAME producer before taking those snapshots as well.
        if(request.at("kind").text()=="trace")return;
        Value scoped=Value::object();scoped["findings"]=std::move(investigation.findings);
        project_native_frame_explanations(scoped,manifest,control);
        if(request.at("kind").text()=="startup")
            refresh_startup_previews(sources,scoped["findings"],control);
        investigation.findings=std::move(scoped["findings"]);
    };
    PopulationOutput population;
    Array population_rounds;
    for(I round=0;round<rounds;++round){
        check(control);
        Value validation_policy=config;
        validation_policy["_native_execution"]["round"]=round;
        validation_policy["_native_execution"]["last_round"]=round+1==rounds;
        prepare_scoped_explanations();
        enter("validate_population");
        population=validate_population(plan,evidence,comparisons,investigation,*queries,validation_policy,budget,control);check(control);
        if(!independent_windows)if(const auto* recorded=std::get_if<Array>(&population.analysis_fields.at("deep_investigation_plan").at("rounds").data))
            for(const auto& row:*recorded)population_rounds.push_back(row);
        if(population.complete)break;
        if(population.next_requests.empty())throw std::runtime_error("native population did not return a terminal coverage receipt");
        enter("additional_evidence");
        auto new_requests=materialize_requests(population.next_requests,*queries,evidence,control);
        investigate_new(new_requests);
        if(round+1==rounds) {
            // The last extraction round still executes its authorized requests.
            // Final validation consumes them without inventing another query
            // round or silently marking unresolved evidence complete.
            validation_policy["_native_execution"]["finalize_only"]=true;
            prepare_scoped_explanations();
            enter("finalize_population");
            population=validate_population(plan,evidence,comparisons,investigation,*queries,
                validation_policy,budget,control);check(control);
            if(!population.complete||!population.next_requests.empty())
                throw std::runtime_error("native population finalization requested additional evidence");
        }
    }
    // Ordinary root promotions own the existing dependency-query receipts.
    // Difference witnesses can reuse those receipts, but must not populate
    // them first for roots whose ordinary projection has yet to run.
    if(request.at("kind").text()=="trace")investigate_differences();
    // Keep only rounds actually executed by this controller, including a final
    // no-request round. Neither the reducer nor publication invents iterations.
    if(!independent_windows) {
        population.analysis_fields["deep_investigation_plan"]["rounds"]=population_rounds;
        population.receipt["deep_investigation_plan"]["rounds"]=std::move(population_rounds);
    }
    // Startup has no later RS queries. ScopeEvidence owns its measured columns;
    // release query indexes/caches before constructing the result/receipt copies.
    if(request.at("kind").text()=="startup") {
        queries.reset();
        memory.mark("startup_queries_released");
    }
    enter("result_projection");
    memory.mark("population_rounds_complete");
    Value analysis=std::move(population.analysis_fields);object(analysis,"population analysis fields");
    if(independent_windows)std::get<Object>(investigation.analysis_fields.data).erase("window_pre_frame_analyses");
    merge_unique(analysis,std::move(investigation.analysis_fields));
    const bool trace_mode=request.at("kind").text()=="trace";
    const bool ordinary_rs_population=trace_mode&&config.at("jank_detection").at("mode").text()!="present_fence"&&
        has_oh_rs_frame_sources(sources,config);
    const auto finding_scope_key=[](const Value& identity){
        return Value(Array{identity.at("source_index"),identity.at("thread_id"),identity.at("start_ns"),
            identity.at("end_ns"),identity.at("observation").at("observation_id")}).json();
    };
    std::set<std::string> original_scopes,original_observations;
    for(const auto& scope:plan.scopes) {
        original_scopes.insert(finding_scope_key(Object{{"source_index",I(scope.source_index)},
            {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},{"observation",scope.observation}}));
        original_observations.insert(scope.observation.at("observation_id").text());
    }
    std::set<std::string> baseline_references;
    for(const auto& requested:initial_requests)
        if(requested.identity.at("purpose").text()=="baseline_frame_reference"&&
           requested.identity.at("side").text()=="baseline"&&
           requested.identity.at("metric_kind").text()=="jank_reference")
            baseline_references.insert(requested.identity.at("observation_id").text());
    std::set<std::string> normal_controls;
    for(const auto& additional:evidence.additional)
        if(additional.request.identity.at("purpose").text()=="normal_control"&&
           additional.request.identity.at("side").text()=="target"&&
           additional.request.identity.at("metric_kind").text()=="jank_control")
            normal_controls.insert(additional.request.identity.at("observation_id").text());
    Array business_findings,validation_findings,business_optimizations;
    const auto partition_findings=[&](bool consume) {
        array(investigation.findings,"investigation findings");
        if(consume) {
            // Value's map move can throw on Windows. Without prepaid capacity,
            // vector growth copies the already transferred findings again.
            business_findings.reserve(investigation.findings.items().size());
            validation_findings.reserve(investigation.findings.items().size());
        }
        for(auto& finding:investigation.findings.items()) {
            const auto& identity=finding.at("scope_identity");object(identity,"finding scope identity");
            const bool reference=baseline_references.count(finding.at("observation_id").text())&&
                finding.at("side").text()=="baseline"&&finding.at("metric_kind").text()=="jank_reference";
            const bool control_finding=normal_controls.count(finding.at("observation_id").text())&&
                finding.at("side").text()=="target"&&finding.at("metric_kind").text()=="jank_control";
            auto& output=original_scopes.count(finding_scope_key(identity))||reference||control_finding?
                business_findings:validation_findings;
            if(consume)output.push_back(std::move(finding));
            else output.push_back(finding);
        }
        if(consume)investigation.findings=Array{};
    };
    // Trace work projectors still borrow the original rows. Transfer them only
    // after those consumers finish, instead of retaining a second full copy.
    if(!trace_mode)partition_findings(false);
    for(const auto& optimization:array(investigation.optimizations,"investigation optimizations"))
        if(original_observations.count(optimization.at("observation_id").text()))business_optimizations.push_back(optimization);
    {
        // Window calculations own the public raw display facts. Keep the
        // planner's internal copy for composition, without copying/serializing
        // that payload again in its diagnostic resolution envelope.
        Value public_resolutions;
        if(independent_windows) {
            Array rows;rows.reserve(plan.external_frame_resolution.items().size());
            for(const auto& resolution:plan.external_frame_resolution.items()) {
                const auto* fields=std::get_if<Object>(&resolution.data);
                if(!fields){rows.push_back(resolution);continue;}
                Object projected;
                for(const auto& field:*fields)if(field.first!="raw_trace_window")
                    projected.emplace(field.first,field.second);
                rows.emplace_back(std::move(projected));
            }
            public_resolutions=std::move(rows);
        } else public_resolutions=plan.external_frame_resolution;
        Value fixed=Object{{"sources",Array{}},{"metrics",plan.metrics},
            {"metric_associations",plan.metric_associations},{"present_fence_quality",plan.fence_quality},
            {"decisions",investigation.decisions},
            {"external_frame_resolution",std::move(public_resolutions)},{"fragment_inventory",plan.fragment_inventory},
            {"frame_inventory",plan.frame_inventory},
            {"comparison_contract",comparisons.contract}};
        if(!trace_mode) {
            fixed["scope_findings"]=std::move(business_findings);
            fixed["validation_findings"]=std::move(validation_findings);
        }
        fixed["optimizations"]=std::move(business_optimizations);
        for(std::size_t index=0;index<sources.entries.size();++index){
            auto descriptor=sources.entries.at(index).descriptor;
            if(trace_mode&&config.at("jank_detection").at("mode").text()!="external"){
                Value detection=Object{{"mode",config.at("jank_detection").at("mode")},{"detected_frames",I(0)}};
                const auto& diagnostic=plan.diagnostics.at("jank_detection");
                if(std::holds_alternative<Object>(diagnostic.data))
                    if(const auto* rows=std::get_if<Array>(&diagnostic.at("sources").data))
                        for(const auto& row:*rows)if(row.at("source_id").text()==descriptor.at("source_id").text()){
                            detection=row;auto& fields=std::get<Object>(detection.data);fields.erase("source_id");fields.erase("source_index");
                            detection["mode"]=config.at("jank_detection").at("mode");break;
                        }
                I count=0;for(const auto& metric:plan.metrics.items())
                    count+=metric.at("source_id").text()==descriptor.at("source_id").text()&&metric.at("metric_kind").text()=="jank";
                detection["detected_frames"]=count;descriptor["jank_detection"]=detection;
                bool observed_frame=false;if(plan.frames)for(const auto& frame:plan.frames->rows)
                    if(frame.source_index==index){observed_frame=true;break;}
                bool complete=descriptor.at("status").text()=="observed"&&(observed_frame||count>0);
                for(const auto* key:{"invalid_fields","incomplete_markers","unassociated_markers","harmony_invalid_fields","harmony_unassociated_markers"})
                    complete&=detection.at(key).integer()==0;
                if(config.at("jank_detection").at("mode").text()=="present_fence"&&count==0)complete=false;
                if(descriptor.at("side").text()=="target"){
                    descriptor["target_detection_status"]=complete?"complete":"unconfirmed";
                    if(complete&&count==0)descriptor["root_cause_analysis_skipped"]="target_no_jank";
                }
                if(descriptor.at("analysis_platform").null())descriptor["analysis_platform"]="all";
            }
            fixed["sources"].push(project_source_summary(sources.entries.at(index),plan,index,
                config.at("jank_detection").at("mode").text(),std::move(descriptor)));
        }
        Value execution=Object{{"sources",fixed.at("sources")},{"metrics",plan.metrics},
            {"metric_associations",plan.metric_associations},{"present_fence_quality",plan.fence_quality},
            {"comparison_contract",comparisons.contract}};
        assess_run_completion(execution);
        fixed["execution_status"]=execution.at("status");
        merge_unique(analysis,std::move(fixed));
        identity(analysis,"run_id",manifest.at("run_id"));
        identity(analysis,"analysis_fingerprint",request.at("analysis_fingerprint"));
        if(!trace_mode)identity(analysis,"kind",request.at("kind"));
    }
    if(!trace_mode)analysis["native_optimization_portfolio"]=optimization_portfolio(analysis,control);
    enter("work_evidence");
    WorkIdentityView work_identities;
    work_identities.prior_reservation=combine_evidence_reservations(
        comparisons.audit_reservation,comparisons.measurement_reservation);
    const auto small_identity=[](const Value& value)->Value {
        if(const auto* text=std::get_if<std::string>(&value.data))
            return text->size()<=256?Value(*text):Value();
        if(std::holds_alternative<I>(value.data)||std::holds_alternative<bool>(value.data))return value;
        return Value();
    };
    work_identities.unit_ref=Object{{"unit_identity",small_identity(request.at("unit_identity"))},
        {"analysis_fingerprint",small_identity(request.at("analysis_fingerprint"))},
        {"kind",small_identity(request.at("kind"))},{"parser_revision",Value()}};
    // Prepay the composer, collected view and return-value reference tables.
    // SourceSet owns descriptor lifetime; source.owner owns facts only.
    work_identities.identity_table_limited=sources.entries.size()>
        (1024*1024)/(3*sizeof(WorkIdentityView::Source));
    if(!work_identities.identity_table_limited) {
        work_identities.sources.reserve(sources.entries.size());
        for(const auto& source:sources.entries)
            work_identities.sources.push_back({&source.descriptor,source.owner});
    }
    // Synchronous consumers finish before SourceSet destruction. Views do not
    // escape/cache, and expose no Store, QueryPort or source services.
    const Value* calculated_windows=&analysis.at("window_calculations");
    const auto& startup_calculation=analysis.at("startup_calculations");
    if(request.at("kind").text()=="startup"&&std::holds_alternative<Object>(startup_calculation.data))
        calculated_windows=&startup_calculation.at("windows");
    work_identities.population_coverage=work_population_coverage(plan,request.at("rows"),
        *calculated_windows,analysis.at("sources"),request.at("kind").text(),control);
    auto work_view=collect_work_evidence(plan,evidence,investigation,work_identities,control);
    EvidenceMemoryReservation work_projection_reservation;
    auto work_projection=project_work_evidence(work_view,control,&work_projection_reservation);
    EvidenceMemoryReservation o04_live;
    struct RawCallSource {const SourceSet* sources;mutable std::optional<SourceLease> lease;};
    RawCallSource raw_source{&sources,{}};
    const CrossFrameRawCallLookup raw_calls{&raw_source,[](const void* borrowed,std::size_t si,I tid,I identity)->const facts::Function* {
        const auto& loaded=*static_cast<const RawCallSource*>(borrowed);
        if(si>=loaded.sources->entries.size()||identity<0)return nullptr;
        loaded.lease.emplace(loaded.sources->acquire(si));
        if(!loaded.lease->store)return nullptr;
        const auto& rows=loaded.lease->store->function_rows(tid);
        return std::size_t(identity)<rows.size()?&rows[std::size_t(identity)]:nullptr;
    }};
    if(!independent_windows&&work_projection_reservation.derived_bytes&&
            manifest.at("operation_frame_population").text()!="jank_only") {
        auto opportunities=discover_cross_frame_opportunities(work_view,
            combine_evidence_reservations(work_identities.prior_reservation,work_projection_reservation),
            manifest.at("sources"),raw_calls,control,&o04_live);
        if(!opportunities.null())work_projection["cross_frame_opportunities"]=std::move(opportunities);
    }
    for(auto& field:std::get<Object>(work_projection.data)) {
        auto& analysis_fields=std::get<Object>(analysis.data);
        auto& receipt_fields=std::get<Object>(population.receipt.data);
        if(analysis_fields.count(field.first)||receipt_fields.count(field.first))
            throw std::runtime_error("overlapping work evidence projection field: "+field.first);
        receipt_fields.emplace(field.first,field.second);
        analysis_fields.emplace(field.first,std::move(field.second));
    }

    // Optional startup metadata comes after original U02, using actual host
    // completed reservations; original scopes/identities/decisions stay fixed.
    auto completed_optional_reservation=combine_evidence_reservations(
        combine_evidence_reservations(work_identities.prior_reservation,work_projection_reservation),o04_live);
    if(work_projection_reservation.derived_bytes&&request.at("kind").text()=="startup"&&std::holds_alternative<Object>(analysis.at("startup_calculations").data)) {
        enter("startup_evidence");
        const auto startup_projection=append_startup_observations(sources,
            analysis["startup_calculations"],completed_optional_reservation,control);
        completed_optional_reservation=combine_evidence_reservations(
            completed_optional_reservation,startup_projection.reservation);
        const auto harmony_process=append_harmony_startup_process(sources,
            analysis["startup_calculations"],completed_optional_reservation,control);
        completed_optional_reservation=combine_evidence_reservations(
            completed_optional_reservation,harmony_process.reservation);
        if(!harmony_process.summary.null()&&std::holds_alternative<Object>(analysis["startup_calculations"].at("startup_evidence_summary").data))
            analysis["startup_calculations"]["startup_evidence_summary"]["harmony_process"]=harmony_process.summary;
        mirror_startup_observations(analysis.at("startup_calculations"),population.receipt["startup_calculations"],control);
    }
    // Both original U02 documents are fixed; no collector/projector replay.
    append_completed_render_ui_rt(investigation.findings,request.at("unit_identity"),
        work_projection_reservation.derived_bytes?&completed_optional_reservation:nullptr,
        analysis,population.receipt,control);
    if(trace_mode&&!ordinary_rs_population) {
        // End every borrowed work view before releasing its query-column owners.
        // Request identities/diagnostics survive for final receipt counters.
        work_view=WorkEvidenceView{};
        queries.reset();
        for(auto& measured:evidence.scopes)measured.reset();
        for(auto& additional:evidence.additional)additional.evidence.reset();
        memory.mark("trace_queries_released");
        // Every raw-fact consumer (including O04's last pinned call) has
        // finished. Final business/explanation projections use owned Values;
        // retain descriptors and recovery assets, but not complete Trace stores.
        raw_source.lease.reset();
        work_identities.sources.clear();
        sources.residency.reset();
        for(auto& source:sources.entries) {
            source.store=nullptr;
            source.owner.reset();
            source.residency_index=std::size_t(-1);
        }
        memory.mark("trace_facts_released");
    }
    if(trace_mode) {
        // U02/O04/R13 have completed every synchronous use of the original
        // findings. Their borrowed pointers are not read after this transfer.
        partition_findings(true);
        analysis["findings"]=std::move(business_findings);
        analysis["validation_findings"]=std::move(validation_findings);
        memory.mark("trace_findings_transferred");
        project_business_result(analysis,manifest);
        memory.mark("trace_business_projected");
        if(const auto* deferred=std::get_if<bool>(&request.at("defer_frame_explanations").data);!deferred||!*deferred)
            project_native_frame_explanations(analysis,manifest,control,{},optimization_output_requested(request));
        memory.mark(request.at("defer_frame_explanations").null()?"trace_explanations_projected":"trace_explanations_request_checked");
        require_trace_fields(analysis);
        // The final explanation projection owns the optimization portfolio.
    }
    // Independent ordinary OH RS population. Run after all original UI work so
    // existing root decisions, query priority and UI statistics stay frozen.
    Value rs_continuation=Value::object();
    if(ordinary_rs_population) {
        enter("oh_rs_frame_planning");
        auto rs=plan_oh_rs_frames(sources,config,control);
        if(!rs.work.scopes.empty()) {
            bind_observation_identities(rs.work,sources);
            enter("oh_rs_frame_measurement");
            auto rs_evidence=measure_scopes(rs.work,*queries,control);
            ComparisonPlan rs_comparisons;
            enter("oh_rs_frame_investigation");
            auto rs_results=investigate_scopes(sources,rs.work,rs_evidence,rs_comparisons,
                *queries,root_policy,budget,control);
            project_finding_envelopes(rs_results,rs.work,sources,rs_comparisons);
            append_oh_frame_dependencies(sources,rs_results.findings,control);
            Value rs_explanations=Object{{"findings",std::move(rs_results.findings)}};
            project_native_frame_explanations(rs_explanations,manifest,control,{},optimization_output_requested(request));
            rs_results.findings=std::move(rs_explanations["findings"]);
            rs_continuation=std::move(rs_results.continuation);
            // Both populations use observation-keyed dependency receipts.
            // Preserve the existing resume protocol, without replaying UI roots.
            for(auto& entry:std::get<Object>(rs_continuation["dependency_queries"].data)) {
                auto& saved=investigation.continuation["dependency_queries"];
                if(!saved.at(entry.first).null()&&saved.at(entry.first).json()!=entry.second.json())
                    throw std::runtime_error("conflicting OH RS dependency continuation identity");
                saved[entry.first]=std::move(entry.second);
            }
            for(const auto& id:rs_continuation.at("eligible_observation_ids").items()) {
                auto& eligible=investigation.continuation["eligible_observation_ids"].items();
                if(std::none_of(eligible.begin(),eligible.end(),[&](const Value& old){return old.text()==id.text();}))
                    eligible.push_back(id);
            }
            analysis["oh_rs_analysis"]=complete_oh_rs_frames(std::move(rs),std::move(rs_results),control);
            population.receipt["oh_rs_analysis"]=analysis.at("oh_rs_analysis");
        } else if(!rs.inventory.at("source_counts").items().empty()) {
            // Detection receipts remain available, but normal/unknown cycles do
            // not enter measurement, dependency scanning or root investigation.
            analysis["oh_rs_analysis"]=complete_oh_rs_frames(std::move(rs),InvestigationResults{},control);
            population.receipt["oh_rs_analysis"]=analysis.at("oh_rs_analysis");
        }
    }
    text(field(analysis,"status"),"analysis.status");
    Value receipt=Object{{"schema","native-analysis-unit-receipt/1"},
        {"unit_identity",request.at("unit_identity")},{"analysis_fingerprint",request.at("analysis_fingerprint")},
        {"analysis_unit_identity",analysis_owner.null()?request.at("unit_identity"):analysis_owner},
        {"kind",request.at("kind")},{"source_identities",source_identities(manifest)},
        {"run_id",manifest.at("run_id")},{"configuration",manifest.at("config")},
        {"budget_receipt",budget}};
    receipt["payload"]=std::move(population.receipt);
    if(trace_mode){
        auto& payload=receipt["payload"];
        const auto add_projection=[&](const char* key,Value value){
            auto& fields=std::get<Object>(payload.data);const auto old=fields.find(key);
            if(old!=fields.end()&&old->second.json()!=value.json())throw std::runtime_error(std::string("conflicting native projection: ")+key);
            if(old==fields.end())fields.emplace(key,std::move(value));
        };
        add_projection("model_population",model_population(analysis.at("sources"),analysis.at("metrics")));
        if(!object(investigation.model_candidates,"model candidate facts").empty())
            add_projection("candidate_facts",std::move(investigation.model_candidates));
    }
    Array recovery_assets,source_diagnostics;
    for(const auto& source:sources.entries){
        if(!object(source.recovery_asset,"source recovery asset").empty())recovery_assets.push_back(source.recovery_asset);
        source_diagnostics.push_back(Object{{"source_id",source.descriptor.at("source_id")},
            {"diagnostics",source.diagnostics}});
    }
    Value continuation=Object{{"budget_receipt",budget}};
    continuation["investigation"]=std::move(investigation.continuation);
    continuation["population"]=std::move(population.continuation);
    continuation["assets"]=std::move(recovery_assets);
    check(control);
    const auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
    Object additional_request_counts;
    for(const auto& measured:evidence.additional){
        const auto purpose=measured.request.identity.at("purpose").text();
        auto& count=additional_request_counts[purpose];
        count=count.null()?I(1):count.integer()+1;
    }
    Value output=Object{{"schema","native-analysis-unit-result/1"},{"unit_identity",request.at("unit_identity")},
        {"analysis_fingerprint",request.at("analysis_fingerprint")},{"attempt",request.at("attempt")}};
    output["analysis"]=std::move(analysis);
    output["receipt"]=std::move(receipt);
    output["continuation"]=std::move(continuation);
    output["diagnostics"]=Object{{"elapsed_ms",elapsed},{"sources",I(sources.entries.size())},
            {"source_diagnostics",std::move(source_diagnostics)},
            {"additional_scope_request_counts",std::move(additional_request_counts)},
            {"scope_plan",plan.diagnostics},{"measurements",evidence.diagnostics},
            {"scopes",I(plan.scopes.size())},{"investigation",std::move(investigation.diagnostics)}};
    memory.mark("result_composed");
    return output;
    }catch(const Cancelled&){
        throw;
    }catch(const std::bad_alloc&){
        throw;
    }catch(const std::bad_variant_access& error){
        throw StageVariantError(stage,error.what());
    }catch(const std::out_of_range& error){
        throw std::out_of_range(std::string("native unit stage=")+stage+": index out of range: "+error.what());
    }catch(const std::invalid_argument& error){
        throw std::invalid_argument(std::string("native unit stage=")+stage+": "+error.what());
    }catch(const std::exception& error){
        throw std::runtime_error(std::string("native unit stage=")+stage+": "+error.what());
    }
}

namespace {
struct Output {std::string text;};
const Value* get(const Value& value,const char* key){
    const auto* fields=std::get_if<Object>(&value.data);if(!fields)return nullptr;
    const auto found=fields->find(key);return found==fields->end()?nullptr:&found->second;
}
void compact_transport(Value& value,const std::uint32_t* stop){
    auto* fields=std::get_if<Object>(&value.data);
    if(!fields||value.at("schema").text()!="native-analysis-unit-result/1")return;
    const auto a=fields->find("analysis"),r=fields->find("receipt");
    if(a==fields->end()||r==fields->end())return;
    auto* analysis=std::get_if<Object>(&a->second.data);
    auto* receipt=std::get_if<Object>(&r->second.data);
    if(!analysis||!receipt)return;
    const auto p=receipt->find("payload");if(p==receipt->end())return;
    auto* payload=std::get_if<Object>(&p->second.data);if(!payload)return;
    Array shared;std::size_t visits=0;
    for(auto it=payload->begin();it!=payload->end();){
        const auto found=analysis->find(it->first);
        const auto* array=std::get_if<Array>(&it->second.data);
        const auto* object=std::get_if<Object>(&it->second.data);
        if(found!=analysis->end()&&((array&&!array->empty())||(object&&!object->empty()))&&
                external_tools::same_transport_value(it->second,found->second,stop,visits)){
            shared.emplace_back(it->first);it=payload->erase(it);
        }else ++it;
    }
    if(!shared.empty())value["checkpoint_codec"]=Object{{"schema","native-checkpoint-shared-fields/1"},
        {"receipt_payload_from_analysis",std::move(shared)}};
}
Value checkpoint_header(const Value& value){
    Object header;
    for(const auto* name:{"schema","unit_identity","analysis_fingerprint","attempt","diagnostics"})
        if(const auto* v=get(value,name))header[name]=*v;
    Object receipt;
    for(const auto* name:{"schema","unit_identity","analysis_unit_identity","analysis_fingerprint",
            "kind","run_id","configuration","source_identities"})
        if(const auto* v=get(value.at("receipt"),name))receipt[name]=*v;
    header["receipt"]=std::move(receipt);Object analysis;
    for(const auto* name:{"status","execution_status"})
        if(const auto* v=get(value.at("analysis"),name))analysis[name]=*v;
    Array sources;
    if(const auto* rows=std::get_if<Array>(&value.at("analysis").at("sources").data))
        for(const auto& source:*rows) {
            Object row;for(const auto* name:{"status","analysis_skipped"})if(const auto* v=get(source,name))row[name]=*v;
            sources.emplace_back(std::move(row));
        }
    analysis["sources"]=std::move(sources);
    if(const auto* alignment=get(value.at("analysis").at("operation_frame_observations"),"alignment"))
        analysis["operation_frame_observations"]=Object{{"alignment",*alignment}};
    header["analysis"]=std::move(analysis);
    header["continuation"]=Object{{"investigation",Object{{"eligible_observation_ids",
        value.at("continuation").at("investigation").at("eligible_observation_ids")}}}};
    return header;
}
void compact_checkpoint(Value& value,const std::uint32_t* stop){
    compact_transport(value,stop);
    auto* receipt=std::get_if<Object>(&value["receipt"].data);
    auto* continuation=std::get_if<Object>(&value["continuation"].data);
    if(!receipt||!continuation)return;
    const auto a=receipt->find("budget_receipt"),b=continuation->find("budget_receipt");
    if(a==receipt->end()||b==continuation->end())return;
    const auto* rows=std::get_if<Array>(&a->second.data);const auto* fields=std::get_if<Object>(&a->second.data);
    std::size_t visits=0;
    if(!((rows&&!rows->empty())||(fields&&!fields->empty()))||
            !external_tools::same_transport_value(a->second,b->second,stop,visits))return;
    // The dedup threshold must not allocate/encode the complete budget again.
    try {if(facts::bounded_result_json(a->second,stop,512).size()<512)return;}
    catch(const facts::ResultTooLarge&){} // Already enough bytes for the existing codec threshold.
    if(value.at("checkpoint_codec").null())value["checkpoint_codec"]=Object{{"receipt_payload_from_analysis",Array{}}};
    value["checkpoint_codec"]["schema"]="native-checkpoint-shared-fields/2";
    value["checkpoint_codec"]["continuation_budget_from_receipt"]=true;
    continuation->erase(b);
}
} // namespace
int bounded_analysis_unit_boundary(const char* bytes,std::size_t size,const std::uint32_t* cancelled,
        PerfsageAnalysisUnitResult* result,bool reduce,std::size_t limit,
        ResultProgressObserver observer,void* observer_context,PerfsageResultWriter writer,void* writer_context,
        OwnedUnitOutcome* borrowed,OwnedUnitOutcome** retained) noexcept {
    if(!result)return 2;*result={nullptr,0,nullptr};
    if(retained)*retained=nullptr;
    MemoryObservation memory(reduce?"reduce_boundary":"execute_boundary","request_and_locals_released");
    bool shared_transport=false,checkpoint_storage=false;std::string result_subtree_codec;
    const auto publish=[&](Value value,bool observe_cancellation=true,const ReductionFindings* finding_rows=nullptr){
        auto owner=std::make_unique<Output>();
        const auto* stop=observe_cancellation?cancelled:nullptr;
        if(writer&&observe_cancellation) {
            auto header=checkpoint_storage?checkpoint_header(value):Value(Object{{"schema","native-stream-result/1"}});
            if(checkpoint_storage) {
                std::get<Object>(value.data).erase("diagnostics");compact_checkpoint(value,stop);
                auto aliases=compact_checkpoint_subtrees(value,ControlView{stop});
                if(!aliases.items().empty()) {
                    if(value.at("checkpoint_codec").null())value["checkpoint_codec"]=Object{{"receipt_payload_from_analysis",Array{}}};
                    value["checkpoint_codec"]["schema"]="native-checkpoint-shared-fields/3";
                    value["checkpoint_codec"]["nested_fields"]=std::move(aliases);
                }
            } else if(shared_transport)compact_transport(value,stop);
            if(!result_subtree_codec.empty()) {
                header["subtree_codec"]=result_subtree_codec;
                const bool streamed_aliases=result_subtree_codec=="native-result-shared-subtrees/2";
                if(streamed_aliases&&std::get<Object>(value.data).count("_native_subtree_aliases"))
                    throw std::invalid_argument("reserved native subtree aliases field");
                auto aliases=compact_checkpoint_subtrees(value,ControlView{stop},{"analysis"});
                if(streamed_aliases) {
                    header["subtree_aliases_field"]="_native_subtree_aliases";
                    value["_native_subtree_aliases"]=std::move(aliases);
                } else header["subtree_aliases"]=std::move(aliases);
            }
            const facts::ResultArrayView rows{finding_rows?finding_rows->size():0,
                [&](std::size_t at){return finding_rows->read(at);}};
            const auto count=facts::stream_result_json(value,[&](const char* data,std::size_t n){
                if(writer(writer_context,data,n))throw std::runtime_error("native result stream writer failed");
            },stop,limit,finding_rows?&rows:nullptr);
            header["streamed_bytes"]=I(count);owner->text=facts::bounded_result_json(header,stop,limit);
        } else {
            if(shared_transport&&observe_cancellation)compact_transport(value,stop);
            owner->text=facts::bounded_result_json(value,stop,
                observe_cancellation?limit:facts::result_transport_limit);
        }
        facts::check_result_append(0,owner->text.size(),facts::result_transport_limit);
        const volatile std::uint32_t* stop_flag=stop;
        if(stop_flag&&*stop_flag)throw facts::ResultEncodingCancelled();
        memory.mark("result_serialized");
        result->data=owner->text.data();result->size=owner->text.size();result->owner=owner.release();};
    try {
        if(!bytes||!size)throw std::invalid_argument("empty native unit request");
        ReductionProgress progress;progress.callback=observer;progress.context=observer_context;
        ControlView control{cancelled};control.progress=observer?&progress:nullptr;
        check(control);auto request=parse_json({bytes,size});check(control);
        const auto codec=field(request,"transport_codec").text();
        if(!codec.empty()&&codec!="native-checkpoint-shared-fields/1")throw std::invalid_argument("unsupported native result transport codec");
        shared_transport=!codec.empty();
        result_subtree_codec=field(request,"result_subtree_codec").text();
        if(!field(request,"result_subtree_codec").null()&&
                ((result_subtree_codec!="native-result-shared-subtrees/1"&&
                  result_subtree_codec!="native-result-shared-subtrees/2")||!reduce||!writer||
                 field(field(request,"frozen_input"),"kind").text()!="fence-gap"))
            throw std::invalid_argument("invalid native result subtree transport codec");
        const auto storage=field(request,"result_storage").text();
        if(!storage.empty()&&(storage!="checkpoint"||!writer||reduce))throw std::invalid_argument("invalid native result storage mode");
        checkpoint_storage=storage=="checkpoint";
        memory.context(field(request,"unit_identity"));
        memory.mark("request_decoded");
        if(request.at("schema").text()=="native-report-version-comparison/1")publish(grouping::project_version_categories(request));
        else if(borrowed) {
            if(borrowed->value.null())throw std::invalid_argument("native outcome was already consumed");
            if(request.at("schema").text()=="native-owned-checkpoint-request/1") {
                if(!writer||!checkpoint_storage)throw std::invalid_argument("owned checkpoint requires a controlled stream");
                auto current=std::move(borrowed->value);borrowed->value=Value{};
                publish(std::move(current));
            } else {
                if(request.at("schema").text()!="native-analysis-tools-request/1")throw std::invalid_argument("invalid owned tool request");
                const auto action=request.at("action").text();
                if(action=="plan")publish(external_tools::plan(borrowed->value,request.at("state")));
                else if(action=="prepare")publish(external_tools::prepare(borrowed->value));
                else if(action=="materialize")publish(external_tools::materialize(borrowed->value,request.at("reservation")));
                else if(action=="io_plan")publish(external_tools::io_plan(borrowed->value));
                else if(action=="apply") {
                    auto current=std::move(borrowed->value);borrowed->value=Value{};
                    borrowed->value=external_tools::apply(std::move(current),request.at("plan"),request.at("replies"));
                    publish(checkpoint_header(borrowed->value));
                } else throw std::invalid_argument("invalid owned tool action");
            }
        }
        else if(request.at("schema").text()=="native-analysis-tools-request/1")publish(external_tools::execute(request));
        else if(request.at("schema").text()=="native-fragment-plan-request/1") {
            auto plan=plan_fragment_catalogues(request,control);check(control);publish(std::move(plan));
        }
        else if(reduce){
            if(text(field(request,"schema"),"reduce.schema")!="native-analysis-unit-reduce/1")throw std::invalid_argument("invalid native reduce schema");
            const auto& references=field(request,"receipts");array(references,"receipts");
            control=execution_control(request,control);
            const auto workspace=request.at("reduction_workspace").null()?std::string():
                text(request.at("reduction_workspace"),"reduction_workspace");
            const auto& frozen=field(request,"frozen_input");
            std::unique_ptr<ReductionFindings> finding_rows;
            const auto& ordered=references.items();
            const bool file_population=!ordered.empty()&&std::all_of(ordered.begin(),ordered.end(),[](const Value& row){
                return field(row,"schema").text()=="native-analysis-unit-reference/1";
            });
            if(writer&&!shared_transport&&!workspace.empty()&&field(frozen,"kind").text()=="trace"&&
                    std::holds_alternative<Object>(field(frozen,"manifest").data)&&file_population)
                finding_rows=std::make_unique<ReductionFindings>(control,workspace);
            auto output=reduce_receipts_in_workspace(references,frozen,control,workspace,finding_rows.get());check(control);
            memory.mark("receipts_reduced");
            if(control.progress)control.progress->enter("output_encoding");
            const auto* streamed_findings=finding_rows&&std::holds_alternative<Array>(field(output,"findings").data)?finding_rows.get():nullptr;
            publish(std::move(output),true,streamed_findings);
            if(control.progress)control.progress->enter("native_completed");
        }else if(retained) {
            if(request.at("schema").text()!="native-analysis-unit-request/1"||request.at("kind").text()!="trace"||
                    !request.at("planning_mode").null())throw std::invalid_argument("invalid owned analysis request");
            auto owned=std::make_unique<OwnedUnitOutcome>();owned->value=execute_unit(request,control);
            publish(checkpoint_header(owned->value));*retained=owned.release();
        }else publish(execute_unit(request,control));
        return 0;
    }catch(const Cancelled& error){try{publish(Object{{"error_code","cancelled"},{"error",error.what()}},false);}catch(...){}return 5;}
    catch(const facts::ResultEncodingCancelled& error){
        try{publish(Object{{"error_code","cancelled"},{"error",error.what()}},false);}catch(...){}return 5;
    }
    catch(const facts::ResultTooLarge& error){
        const bool stopped=cancelled&&*cancelled;
        try{publish(Object{{"error_code",stopped?"cancelled":"native_result_too_large"},
            {"error",error.what()},{"limit_bytes",I(std::min(limit,facts::result_stream_limit))}},false);}catch(...){}
        return stopped?5:2;
    }
    catch(const std::bad_alloc&){return 4;}
    catch(const std::exception& error){
        const bool stopped=cancelled&&*cancelled;
        try{publish(Object{{"error_code",stopped?"cancelled":"native_unit_rejected"},{"error",error.what()}},false);}catch(...){}
        return stopped?5:2;
    }
    catch(...){return 4;}
}
} // namespace perfsage::unit

PERFSAGE_KERNEL int perfsage_analysis_unit_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_analysis_unit_tool_pipeline_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_analysis_unit_io_mapping_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_analysis_unit_transport_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_analysis_unit_stream_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_owned(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void** outcome){
    if(!outcome)return 2;
    perfsage::unit::OwnedUnitOutcome* retained=nullptr;
    const auto code=perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit,nullptr,nullptr,nullptr,nullptr,nullptr,&retained);
    *outcome=retained;return code;
}
PERFSAGE_KERNEL int perfsage_native_outcome_tools(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void* outcome){
    if(!outcome)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit,nullptr,nullptr,nullptr,nullptr,
        static_cast<perfsage::unit::OwnedUnitOutcome*>(outcome));
}
PERFSAGE_KERNEL int perfsage_native_outcome_checkpoint(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void* outcome,PerfsageResultWriter writer,void* context){
    if(!outcome||!writer)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit,nullptr,nullptr,writer,context,
        static_cast<perfsage::unit::OwnedUnitOutcome*>(outcome));
}
PERFSAGE_KERNEL void perfsage_native_outcome_free(void* outcome){delete static_cast<perfsage::unit::OwnedUnitOutcome*>(outcome);}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_stream(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,PerfsageResultWriter writer,void* context){
    if(!writer)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit,nullptr,nullptr,writer,context);
}
PERFSAGE_KERNEL int perfsage_reduce_analysis_units_stream(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,PerfsageResultWriter writer,void* context,
        PerfsageReduceProgressCallback observer,void* observer_context){
    if(!writer)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,true,
        perfsage::facts::result_transport_limit,observer,observer_context,writer,context);
}
PERFSAGE_KERNEL int perfsage_analysis_unit_stream64_abi(){return sizeof(std::size_t)>=8?1:0;}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_stream64(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,PerfsageResultWriter writer,void* context){
    if(!writer||sizeof(std::size_t)<8)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_stream_limit,nullptr,nullptr,writer,context);
}
PERFSAGE_KERNEL int perfsage_reduce_analysis_units_stream64(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,PerfsageResultWriter writer,void* context,
        PerfsageReduceProgressCallback observer,void* observer_context){
    if(!writer||sizeof(std::size_t)<8)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,true,
        perfsage::facts::result_stream_limit,observer,observer_context,writer,context);
}
PERFSAGE_KERNEL int perfsage_native_outcome_checkpoint64(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void* outcome,PerfsageResultWriter writer,void* context){
    if(!outcome||!writer||sizeof(std::size_t)<8)return 2;
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_stream_limit,nullptr,nullptr,writer,context,
        static_cast<perfsage::unit::OwnedUnitOutcome*>(outcome));
}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit(const char* bytes,std::size_t size,const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result){
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit);
}
PERFSAGE_KERNEL int perfsage_reduce_analysis_units(const char* bytes,std::size_t size,const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result){
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,true,
        perfsage::facts::result_transport_limit);
}
PERFSAGE_KERNEL int perfsage_reduce_analysis_units_observed(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,
        PerfsageReduceProgressCallback observer,void* context){
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,true,
        perfsage::facts::result_transport_limit,observer,context);
}
PERFSAGE_KERNEL void perfsage_analysis_unit_result_free(void* owner){
    perfsage::unit::MemoryObservation memory("result_buffer","buffer_released");
    delete static_cast<perfsage::unit::Output*>(owner);
}
