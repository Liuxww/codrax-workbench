#include "unit_scope_identity.h"
#include "analysis_unit_contract.h"
#include "unit_frame_mechanism_tags.h"
#include "native_result_transport.h"
#include "unit_reduction_inputs.h"
#include "unit_json.h"
#include "unit_completion.h"
#include "unit_finding_projection.h"
#include "unit_business.h"
#include <array>
#include <mutex>
#include "unit_optimization_advisor.h"
#include "unit_investigation.h"
#include "unit_frame_difference.h"
#include "unit_frame_work_facts.h"
#include "unit_supplementary_explanations.h"
#include "unit_frame_matching.h"
#include "unit_replay_projection.h"
#include "unit_fragments.h"
#include "unit_tools.h"
#include "unit_grouping.h"
#include "unit_operations.h"
#include "operation_name.h"
#include "unit_android_baseline.h"
#include "priority_semantics.h"
#include "priority_rank.h"
#include "unit_source_projection.h"
#include "unit_source_probe.h"
#include "unit_summary_scan.h"
#include "unit_optional_evidence.h"
#include "unit_render_ui_rt.h"
#include "unit_startup_observations.h"
#include "unit_startup_handoff.h"
#include "unit_harmony_startup_phases.h"
#include "unit_memory_observation.h"
#include "value_array.h"
#include "unit_execution_progress.h"
#include "window_source_index.h"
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
    const auto& final_frames=field(request,"final_frame_results");
    if(!final_frames.null()&&(!std::holds_alternative<bool>(final_frames.data)||kind!="trace"))
        throw std::invalid_argument("invalid final frame result request");
    if(const auto* enabled=std::get_if<bool>(&final_frames.data);enabled&&*enabled)
        if(field(request,"output_profile").text()!="report")
            throw std::invalid_argument("final frame results require report output profile");
    if(!field(request,"completed_frame_results").null()) {
        const auto* enabled=std::get_if<bool>(&final_frames.data);
        if(!enabled||!*enabled)throw std::invalid_argument("completed frames require final frame results");
        array(field(request,"completed_frame_results"),"completed_frame_results");
    }
    const auto& cards=field(request,"frame_cards_only");
    if(!cards.null()&&(!std::holds_alternative<bool>(cards.data)||kind!="trace"||
            !std::get_if<bool>(&final_frames.data)||!std::get<bool>(final_frames.data)))
        throw std::invalid_argument("frame card output requires completed Trace results");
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
        auto result=request.identity.at("scope").at("frame_window_status").text()=="unavailable"?
            std::shared_ptr<const ScopeEvidence>{}:queries.query(request);check(control);
        evidence.additional.push_back({request,std::move(result)});added.push_back(request);}
    return added;
}
} // namespace
void merge_investigation(InvestigationResults& current,InvestigationResults incoming,
        const std::vector<ScopeRequest>& authorized_requests){
    // A deep request can replace its own earlier shallow measurement, never an
    // already-decided root. Keep the original finding position and require the
    // complete original scope identity carried by the native planner.
    auto& additions=std::get<Array>(incoming.findings.data);
    auto& existing_findings=std::get<Array>(current.findings.data);
    std::set<std::string> promoted_observations;
    std::set<std::string> promoted_scopes;
    // Joined-thread receipts retain their parent's ordinal/source/observation,
    // but have their own thread and interval. They belong to the SAME authorized
    // promotion; their complete receipt key must still match before replacing.
    const auto owner_key=[](const Value& scope){
        const auto canonical=canonical_scope_identity(scope);
        return Value(Object{{"ordinal",canonical.at("ordinal")},
            {"source_index",canonical.at("source_index")},
            {"observation",canonical.at("observation")}}).json();
    };
    std::set<std::string> promoted_receipt_owners;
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
            throw std::runtime_error(std::string("incremental root promotion does not match an authorized shallow scope")+
                "; observation="+cursor->at("observation_id").text()+
                "; authorized="+(authorized?"true":"false")+
                "; original_depth="+(original==existing_findings.end()?"missing":original->at("analysis_depth").text())+
                "; incoming_depth="+cursor->at("analysis_depth").text()+
                "; same_scope="+(original!=existing_findings.end()&&same_scope_identity(original->at("scope_identity"),cursor->at("scope_identity"))?"true":"false")+
                "; same_promotion_scope="+(!root_promotion||(original!=existing_findings.end()&&same_scope_identity(original->at("scope_identity"),promotion.at("original_scope_identity")))?"true":"false"));
        promoted_observations.insert(cursor->at("observation_id").json());
        promoted_scopes.insert(canonical_scope_identity(cursor->at("scope_identity")).json());
        promoted_receipt_owners.insert(owner_key(cursor->at("scope_identity")));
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
        auto& rows=std::get<Array>(source.data);
        facts::reserve_value_append(target,rows.size());
        std::map<std::string,std::size_t> existing;
        for(std::size_t i=0;i<target.size();++i)existing.emplace(key_for(target[i]),i);
        for(auto& row:rows){
            const auto key=key_for(row);const auto found=existing.find(key);
            if(found!=existing.end()){
                if(target[found->second].json()!=row.json()){
                    const auto& previous=target[found->second];
                    throw std::runtime_error(std::string("conflicting incremental ")+name+" identity: observation="+
                        row.at("observation_id").text()+", id="+row.at("id").text()+
                        ", previous_status="+previous.at("status").text()+", incoming_status="+row.at("status").text());
                }
                continue;
            }
            existing.emplace(key,target.size());target.push_back(std::move(row));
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
        if(!promoted_scopes.count(canonical_scope_identity(cursor->at("scope")).json())&&
           !promoted_receipt_owners.count(owner_key(cursor->at("scope")))){++cursor;continue;}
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
namespace {
void require_trace_fields(const Value& result,bool direct_cards){
    for(const auto* key:{"schema","status","sources","metrics","findings","decisions","optimizations",
            "groups","comparison_contract"})
        if(result.at(key).null())throw std::runtime_error(std::string("native unit omitted business field: ")+key);
    if(direct_cards)return;
    for(const auto* key:{"formal_groups","scope_views","coverage","hypothesis_validation","impact_attribution",
            "grouping_coverage"})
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

Value finalize_owned_frames(Value outcome,const Value& manifest,const ControlView& control,bool explanations_ready=false,
        Value* page_aliases=nullptr,const Value* page_columns=nullptr) {
    const auto unit_identity=outcome.at("unit_identity").text();
    const char* substage="analysis";
    try {
    auto& analysis=outcome["analysis"];
    const bool cards_only=analysis.at("frame_card_schema").text()=="frame-card-checkpoint/1";
    substage="project_frame_explanations";
    if(!explanations_ready) {
        if(std::get<Object>(analysis.data).erase("_preview_explanations_prepared")) {
            ArrayFindingEditor findings(analysis["findings"]);
            finish_frame_explanations(analysis,manifest,control,{},findings,false);
        } else project_native_frame_explanations(analysis,manifest,control,{},false);
    }
    substage="compose_receipt";
    Value receipt=Object{{"schema","native-analysis-unit-receipt/1"},{"kind","trace"},
        {"unit_identity",outcome.at("unit_identity")},{"analysis_fingerprint",outcome.at("analysis_fingerprint")},
        {"run_id",manifest.at("run_id")}};
    receipt["configuration"]=manifest.at("config");
    receipt["source_identities"]=source_identities(manifest);
    if(!cards_only) {
        receipt["payload"]=analysis.at("completed_population_summary");
        Value frozen=Object{{"kind","trace"},{"analysis_fingerprint",outcome.at("analysis_fingerprint")},
            {"output_profile","report"}};
        frozen["manifest"]=manifest;
        substage="summarize_completed_population";
        auto summary=summarize_completed_population(Array{receipt},frozen,control);
        substage="merge_summary";
        for(const auto* key:{"population_discovery","representative_plan","deep_investigation_plan","hypothesis_validation",
                "impact_attribution","pattern_impact_attribution","groups","formal_groups","coverage","grouping_coverage",
                "cross_frame_patterns","history_reviews"})
            if(!summary.at(key).null())analysis[key]=std::move(summary[key]);
        substage="complete_single_cohort_report";
        complete_single_cohort_report(analysis,manifest,control);
    }
    substage="complete_findings";
    analysis["schema"]="perfsage-vnext-analysis/1";analysis["frame_result_schema"]="completed-frame-results/1";
    if(!cards_only) {
        analysis["unit_count"]=I(1);analysis["units"]=Array{Object{{"unit_identity",outcome.at("unit_identity")},
            {"analysis_fingerprint",outcome.at("analysis_fingerprint")}}};
        analysis["source_identities"]=receipt.at("source_identities");
        analysis["case_comparison_contracts"]=Array{analysis.at("comparison_contract")};
    }
    I targets=0,baselines=0;
    for(const auto& source:manifest.at("sources").items()) {
        targets+=source.at("side").text()=="target";baselines+=source.at("side").text()=="baseline";
    }
    if(!cards_only) {
        analysis["target_source_count"]=targets;analysis["baseline_source_count"]=baselines;
    }
    analysis["analysis_mode"]=baselines?"comparison":"single_dataset";
    ArrayFindingEditor(analysis["findings"]).transform_sources(control,[&](Value& row) {
        if(const auto* done=std::get_if<bool>(&row.at("frame_result_complete").data);done&&*done)return;
        // An owned outcome must keep full ledgers through its last tool call.
        if(cards_only&&page_aliases&&!explanations_ready) {
            finding_projection::project_page_scheduler(row,control);
            if(!row.at("result").null())finding_projection::project_page_scheduler(row["result"],control);
        }
        if(!cards_only&&row.at("side").text()=="baseline")row["completed_comparison_facts"]=completed_comparison_facts(row);
        for(const auto& source:manifest.at("sources").items())if(source.at("source_id").text()==row.at("source_id").text())
            row["completion_source_sha256"]=source.at("sha256");
        row["completion_analysis_fingerprint"]=outcome.at("analysis_fingerprint");
        const auto* pending=std::get_if<bool>(&row.at("completed_investigation_pending").data);
        row["frame_result_complete"]=!(pending&&*pending);
    });
    substage="compact_completed_frame_results";
    finding_projection::compact_completed_rows(analysis,control,cards_only?page_aliases:nullptr,page_columns);
    substage="project_frame_cards";
    if(cards_only) {
        // Application-selection status is displayed in the report even when
        // no frame exists. Preserve its factual label, not the inventory.
        if(const auto* inventory=std::get_if<Object>(&analysis.at("frame_inventory").data))
        if(const auto found=inventory->find("source_counts");found!=inventory->end())
        if(const auto* counts=std::get_if<Array>(&found->second.data))
            for(auto& source:analysis["sources"].items())for(const auto& row:*counts)
                if(row.at("source_id").text()==source.at("source_id").text()&&!row.at("application_check").null()) {
                    Object check;
                    for(const auto* key:{"status","requested_application","analysis_kind"})
                        if(!row.at("application_check").at(key).null())check.emplace(key,row.at("application_check").at(key));
                    source["application_check"]=std::move(check);
                }
        // Presentation consumes this bounded case once. Checkpointing keeps
        // only the projected frame-page records, never this analysis envelope.
        Object page;
        for(const auto* key:{"status","execution_status","run_id","analysis_fingerprint","sources","findings",
                "groups","comparison_contract","jank_detection","analysis_mode","analysis_execution_contract",
                "problem_aggregation_version","overview_conclusion_basis","frame_result_schema","frame_card_schema",
            "frame_results_reused","analysis_pruning","scenario_catalog","operation_startup_states","operation_threshold_counts","operation_frame_profiles","user_operation_replays",
                "detected_frame_counts_by_platform","android_comparison_groups"})
            if(!analysis.at(key).null())page.emplace(key,std::move(analysis[key]));
        if(!analysis.at("frame_count_summary").null())page.emplace("frame_count_summary",std::move(analysis["frame_count_summary"]));
        analysis=std::move(page);
    }
    substage="compose_outcome";
    receipt["payload"]=Object{};receipt["budget_receipt"]=Object{};
    outcome["receipt"]=std::move(receipt);
    outcome["continuation"]=Object{{"investigation",Object{{"eligible_observation_ids",Array{}}}}};
    return outcome;
    }catch(const std::bad_variant_access& error){
        const auto stage=std::string("finalize_frames substage=")+substage+" unit_identity="+unit_identity;
        throw StageVariantError(stage.c_str(),error.what());
    }
}

static Value execute_unit_impl(const Value& request,const ControlView& input_control,bool owned,
        void (*inputs_consumed)(std::size_t)=nullptr,Value* page_aliases=nullptr){
    MemoryObservation memory("execute");
    const char* stage="request_validation";
    const char* projection_substage=nullptr;
    std::string projection_source,projection_observation;
    ExecutionProgress timing;
    const auto enter=[&](const char* name){timing.enter(name);stage=name;projection_substage=nullptr;};
    const auto projecting=[&](const char* name){
        projection_substage=name;projection_source.clear();projection_observation.clear();
    };
    const auto error_stage=[&](){
        std::string context=stage;
        if(projection_substage) {
            context+=" substage=";context+=projection_substage;
            const auto* fields=std::get_if<Object>(&request.data);
            if(fields)if(const auto found=fields->find("unit_identity");found!=fields->end())
                context+=" unit_identity="+found->second.text();
            if(!projection_source.empty())context+=" source_id="+projection_source;
            if(!projection_observation.empty())context+=" observation_id="+projection_observation;
        }
        return context;
    };
    try {
    auto control=execution_control(request,input_control);
    control.execution_progress=&timing;
    validate_request(request);check(control);
    memory.context(request.at("unit_identity"));
    const auto& planning_mode=field(request,"planning_mode");
    timing.context(request.at("unit_identity").json(),!planning_mode.null());
    const bool startup_handoff=planning_mode.text()=="startup_ranges"&&request.at("kind").text()=="startup";
    if(!planning_mode.null()&&!startup_handoff&&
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
    const auto& window_request=request.at("frame_fact_window_ms");
    const bool windowed=!window_request.null();
    if(windowed&&(request.at("kind").text()!="trace"||
            (window_request.integer()!=200&&window_request.integer()!=500)))
        throw std::invalid_argument("frame_fact_window_ms requires Trace mode and 200ms or 500ms");
    Value range_input=manifest;range_input["kind"]=request.at("kind");range_input["rows"]=request.at("rows");
    range_input["continuation"]=request.at("continuation");
    range_input["continuation_request"]=request.at("continuation_request");
    ScopePlan plan;
    Value frame_context=Value::object();
    Value startup_states=Value::array();
    Value operation_profiles=Value::array();
    Value user_replays=Value::array();
    std::vector<Array> startup_binds;
    Value threshold_projection=Object{{"counts",Array{}},{"interval_operations",Array{}}};
    std::optional<operation_analysis::FrameMatchPlan> catalogue_matches;
    std::optional<operation_analysis::OperationBindings> comparison_bindings;
    std::vector<WindowSourceIndex> mapped_indexes;
    if(request.at("kind").text()=="trace" && config.at("frame_platform").text()=="auto" &&
       config.at("frame_platform_by_side").null())config["_auto_frame_groups"]=I(1);
    const auto threshold_mode=config.at("jank_detection").at("mode").text();
    const auto& input_sources=manifest.at("sources").items();
    const bool has_baseline=std::any_of(input_sources.begin(),input_sources.end(),
        [](const Value& row){return row.at("side").text()=="baseline";});
    if(request.at("unpaired_execution").integer())range_input["unpaired_execution"]=I(1);
    Value load_policy=config;
    const bool unpaired_execution=request.at("unpaired_execution").integer()!=0;
    if(unpaired_execution) {
        load_policy["_unpaired_execution"]=I(1);
        range_input["unpaired_execution"]=I(1);
    }
    load_policy["_frame_application_platforms"]=Value();
    if(windowed) {
        for(const auto& asset:request.at("input_assets").items())
            if(asset.at("format").text()!="openharmony_sys"&&asset.at("format").text()!="text_ftrace")
                throw std::invalid_argument("frame windows require native SYS or text ftrace inputs");
        load_policy["_frame_catalogue_only"]=I(1);
        if(!control.window_indexes) {
            mapped_indexes.resize(manifest.at("sources").items().size());
            control.window_indexes=&mapped_indexes;
        }
    }
    enter(windowed?"frame_catalogue_scan":"load_sources");
    auto sources=load_sources(manifest.at("sources"),request.at("input_assets"),load_policy,control);check(control);
    const bool split_platforms=config.at("_auto_frame_groups").integer()!=0;
    const bool guest_comparison=request.at("kind").text()=="trace"&&config.at("frame_platform").text()=="guest"&&
        config.at("frame_platform_by_side").null();
    operation_analysis::AndroidComparisonGroups android_groups(split_platforms);
    std::string android_side;
    if((has_baseline||unpaired_execution)&&(split_platforms||guest_comparison)&&
       (threshold_mode=="frame_duration"||threshold_mode=="frame_interval"||threshold_mode=="jank_event_sync")) {
        std::set<std::string> android,host;
        for(const auto& source:sources.entries) {
            const auto& desc=source.descriptor;
            if(desc.at("status").text()!="observed")continue;
            const auto& detection=desc.at("application_platform_detection");
            const auto side=desc.at("side").text();
            if(desc.at("analysis_platform").text()=="aosp")android.insert(side);
            else if(desc.at("analysis_platform").text()=="harmony"||
                    detection.at("android_application_environment").text()=="guest")host.insert(side);
        }
        if(android.size()==1&&host.size()==1&&*android.begin()!=*host.begin())android_side=*android.begin();
        if(unpaired_execution) {
            if(!android.empty()&&host.empty())android_side=*android.begin();
            else if(!host.empty()&&android.empty())android_side=*host.begin()=="target"?"baseline":"target";
        }
    }
    Value scenario_catalog;
    if(request.at("kind").text()=="trace"&&planning_mode.null())
        scenario_catalog=operation_analysis::resolve_scenario_operations(sources,range_input,control);
    const bool operation_thresholds=request.at("kind").text()=="trace"&&!range_input.at("local_scopes").items().empty();
    const auto* replay_cards=std::get_if<bool>(&request.at("frame_cards_only").data);
    range_input["_reverse_frame_cards"]=replay_cards&&*replay_cards&&has_baseline&&request.at("kind").text()=="trace";
    const bool replay_enabled=operation_thresholds&&replay_cards&&*replay_cards;
    const auto collect_replays=[&](const Value* matching,const operation_analysis::OperationBindings* catalogue=nullptr) {
        if(!replay_enabled)return;
        if(catalogue) {
            user_replays=user_replay::project(sources,operation_profiles,*catalogue,control,plan.frames.get(),matching);
        } else if(!plan.frames) {
            const auto bindings=operation_analysis::bind_jank_operations(sources,plan,range_input,control,false);
            user_replays=user_replay::project(sources,operation_profiles,bindings,control,plan.frames.get(),matching);
        }
        else {
            // The count projection retains only janks. Playback also needs smooth operations.
            std::vector<std::size_t> main_frames;
            for(std::size_t i=0;i<plan.frames->rows.size();++i) {
                if((i&4095u)==0)check(control);
                if(plan.frames->rows[i].application_main)main_frames.push_back(i);
            }
            const auto bindings=operation_analysis::bind_jank_operations(sources,plan,range_input,control,true,&main_frames);
            auto profiles=operation_analysis::operation_frame_profiles(sources,plan,bindings,{},control);
            user_replays=user_replay::project(sources,profiles,bindings,control,plan.frames.get());
        }
    };
    if(operation_thresholds&&(threshold_mode=="frame_interval"||threshold_mode=="jank_event_sync"))
        config["jank_detection"]["_operation_threshold_counts"]=I(1);
    if(windowed) {
        memory.mark("frame_catalogue_loaded");
        enter("frame_catalogue_plan");
        {
            SubstageTimings subtiming(control.execution_progress,"frame_catalogue_plan");
            subtiming.next("plan_scopes");plan=plan_scopes(sources,range_input,config,control);
            subtiming.next("bind_observation_identities");bind_observation_identities(plan,sources);
            if(!has_baseline&&plan.frames) {
                subtiming.next("operation_startup_states");
                const auto bindings=operation_analysis::bind_jank_operations(sources,plan,range_input,control,!android_side.empty());
                if(!android_side.empty())android_groups.assign(sources,plan,bindings,control,android_side);
                startup_states=operation_analysis::operation_startup_states(sources,plan,bindings,control);
            }
            if(operation_thresholds) {
                subtiming.next("operation_threshold_counts");
                threshold_projection=operation_analysis::operation_threshold_counts(
                    sources,plan,range_input,config.at("jank_detection"),control,
                    has_baseline?nullptr:&comparison_bindings);
                std::vector<FrameThresholdSample>().swap(plan.threshold_samples);
            }
            subtiming.next("apply_frame_detail_demand");
            operation_analysis::apply_frame_detail_demand(plan,sources,range_input,control);
            if(frame_context_tags_enabled(config)) {
                subtiming.next("frame_context_evidence");
                frame_context=frame_context_evidence(plan,sources,control);
            }
        }
        std::vector<ScopeRequest> catalogue_requests;
        if(has_baseline) {
            enter("frame_catalogue_matching");
            // These three projections see the same complete catalogue. Threshold
            // samples and hydrated windows keep their own frame assignments.
            const auto bindings=operation_analysis::bind_jank_operations(sources,plan,range_input,control);
            if(!android_side.empty())android_groups.assign(sources,plan,bindings,control,android_side);
            startup_states=operation_analysis::operation_startup_states(sources,plan,bindings,control);
            projecting("plan_comparisons");
            Value discovery_budget=budget;
            EvidenceSet discovery_evidence;discovery_evidence.scopes.resize(plan.scopes.size());
            auto discovery_comparisons=operation_analysis::plan_comparisons(sources,plan,discovery_evidence,
                range_input,config,discovery_budget,control,&catalogue_matches,&bindings,
                operation_thresholds?&operation_profiles:nullptr);
            catalogue_requests=std::move(discovery_comparisons.evidence_requests);
            if(threshold_mode!="external") {
                projecting("startup_bind_evidence");
                startup_binds=startup_bind_evidence(sources,plan,catalogue_requests,control);
            }
            projecting("frame_fact_ranges");
            collect_replays(catalogue_matches?&catalogue_matches->document:nullptr,&bindings);
        } else collect_replays(nullptr);
        std::map<std::size_t,std::vector<std::pair<I,I>>> windows;
        const I margin=window_request.integer()*1000000;
        for(std::size_t index=0;index<plan.scopes.size();++index) {
            const auto& scope=plan.scopes[index];
            // Each side's own anomalies require investigation independently
            // of correspondence. Matched normal baselines are added below.
            if(scope.observation.at("frame_window_status").text()!="unavailable"&&scope.end_ns>scope.start_ns)
                windows[scope.source_index].emplace_back(std::max(I(0),scope.start_ns-margin),
                    scope.end_ns>(std::numeric_limits<I>::max)()-margin?(std::numeric_limits<I>::max)():scope.end_ns+margin);
        }
        for(const auto& request:catalogue_requests)for(const auto& range:request.ranges)if(
                request.identity.at("scope").at("frame_window_status").text()!="unavailable"&&range.end_ns>range.start_ns)
            windows[request.source_index].emplace_back(std::max(I(0),range.start_ns-margin),
                range.end_ns>(std::numeric_limits<I>::max)()-margin?(std::numeric_limits<I>::max)():range.end_ns+margin);
        load_policy=config;load_policy["_frame_fact_ranges"]=Object{};
        load_policy["_frame_application_platforms"]=Object{};
        for(std::size_t index=0;index<sources.entries.size();++index) {
            auto& ranges=windows[index];std::sort(ranges.begin(),ranges.end());
            std::vector<std::pair<I,I>> merged;
            for(const auto& range:ranges) {
                if(!merged.empty()&&range.first<=merged.back().second)merged.back().second=std::max(merged.back().second,range.second);
                else merged.push_back(range);
            }
            Array saved;for(const auto& range:merged)saved.emplace_back(Array{range.first,range.second});
            const auto& descriptor=sources.entries[index].descriptor;
            const auto source_id=descriptor.at("source_id").text();
            load_policy["_frame_fact_ranges"][source_id]=std::move(saved);
            const auto& detection=descriptor.at("application_platform_detection");
            if(!detection.null())load_policy["_frame_application_platforms"][source_id]=detection;
        }
        sources=SourceSet();memory.mark("frame_catalogue_released");
        enter("window_fact_load");
        sources=load_sources(manifest.at("sources"),request.at("input_assets"),load_policy,control);check(control);
    }
    // load_sources has joined the readers. Window indexes still borrow text
    // offsets and SYS readers until the second pass has finished.
    if(control.window_indexes) {
        const auto count=control.window_indexes->size();
        control.window_indexes->clear();
        control.window_indexes=nullptr;
        if(inputs_consumed)inputs_consumed(count);
    }
    memory.mark("trace_loaded");
    const auto& source_rows=array(manifest.at("sources"),"manifest.sources");
    if(sources.entries.size()!=source_rows.size())throw std::runtime_error("native source set omitted an input");
    for(std::size_t i=0;i<sources.entries.size();++i)
        if(field(sources.entries.at(i).descriptor,"source_id").text()!=source_rows[i].at("source_id").text())
            throw std::runtime_error("native source result order/identity mismatch");

    if(startup_handoff)return startup_range_handoff(request,sources,range_input,config,control);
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
    if(!windowed)plan=plan_scopes(sources,range_input,config,control);
    if(!windowed&&request.at("kind").text()=="trace") {
        if(plan.frames)startup_states=operation_analysis::operation_startup_states(sources,plan,
            operation_analysis::bind_jank_operations(sources,plan,range_input,control,false),control);
        if(operation_thresholds) {
            threshold_projection=operation_analysis::operation_threshold_counts(
                sources,plan,range_input,config.at("jank_detection"),control,
                has_baseline?nullptr:&comparison_bindings);
            std::vector<FrameThresholdSample>().swap(plan.threshold_samples);
        }
    }
    check(control);
    memory.mark("frames_and_scopes_planned");
    enter("bind_observation_identities");
    bind_observation_identities(plan,sources);
    enter("frame_detail_demand");
    operation_analysis::apply_frame_detail_demand(plan,sources,range_input,control);
    enter("make_scope_queries");
    Value query_configuration=config;
    query_configuration["_frame_cards_only"]=request.at("frame_cards_only");
    if(!windowed&&frame_context_tags_enabled(config))
        frame_context=frame_context_evidence(plan,sources,control);
    query_configuration["_native_frame_context"]=std::move(frame_context);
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
    // Keep the comparison's complete frame bindings through projection. A
    // scope-only rebind loses secondary producers and repeats catalogue work.
    const bool paired_replay=!windowed&&has_baseline&&replay_enabled;
    if(paired_replay||(!windowed&&!android_side.empty()))
        comparison_bindings.emplace(operation_analysis::bind_jank_operations(sources,plan,range_input,control));
    if(!windowed&&!android_side.empty())android_groups.assign(sources,plan,*comparison_bindings,control,android_side);
    auto comparisons=operation_analysis::plan_comparisons(sources,plan,evidence,range_input,config,budget,control,
        windowed?&catalogue_matches:nullptr,comparison_bindings?&*comparison_bindings:nullptr,
        !windowed&&has_baseline&&operation_thresholds?&operation_profiles:nullptr);check(control);
    // plan_comparisons has copied the catalogue document and its target index
    // into the final contract and per-scope comparisons. No later pass borrows it.
    catalogue_matches.reset();
    if(!windowed)collect_replays(has_baseline?&comparisons.contract.at("frame_matching"):nullptr,
                                paired_replay?&*comparison_bindings:nullptr);
    comparison_bindings.reset();
    // Metric and observation IDs are already frozen. Publish the same operation
    // coordinates on the detector metric and its observation as on the finding.
    for(const auto& binding:comparisons.operation_bindings.items()) {
        auto& selected=plan.scopes.at(binding.at("scope_index").integer());
        if(!selected.radar_operation_frame)continue;
        const auto& business=binding.at("scope");
        auto& metric=selected.observation["metric"];
        auto& published=plan.metrics.items().at(selected.observation.at("metric_index").integer());
        for(const auto* field:{"operation_name","operation_start_us","operation_end_us","operation_binding_reason"})
            if(!business.at(field).null()) {
                metric["scope"][field]=business.at(field);
                published["scope"][field]=business.at(field);
            }
    }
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
    if(request.at("frame_cards_only").null()||!std::get<bool>(request.at("frame_cards_only").data)) {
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
    }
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
    auto root_policy=investigation_policy(config,request.at("kind").text());
    const auto* cards=std::get_if<bool>(&request.at("frame_cards_only").data);
    const auto* defer_final=std::get_if<bool>(&request.at("defer_frame_explanations").data);
    const bool direct_cards=cards&&*cards&&!(defer_final&&*defer_final);
    const auto* completed_mode=std::get_if<bool>(&request.at("final_frame_results").data);
    const bool final_cards=direct_cards&&completed_mode&&*completed_mode&&request.at("kind").text()=="trace";
    const auto projection=request.at("marker_learning_transport").text();
    const bool page_only=final_cards&&(projection=="native-frame-card-projection/1"||
                                       projection=="native-frame-card-projection/2");
    // Fresh card runs only need the completed result inside each query receipt.
    // Externally supplied ledgers retain their original replay/validation path.
    const bool compact_budget=cards&&*cards&&(direct_cards||owned)&&
        budget.at("native_dependency_continuation").null();
    if(compact_budget)root_policy["_native_execution"]["compact_dependency_budget"]=I(1);
    // The request owns the opaque saved cards. Investigation needs only the
    // token identity, not a copy of each chart in every policy and round.
    std::map<std::string,const Value*> saved_cards;
    if(!request.at("completed_frame_results").null()) {
        Array tokens;
        for(const auto& saved:request.at("completed_frame_results").items()) {
            if(saved.at("schema").text()!="completed-frame-token/1") {
                tokens.push_back(saved);
                continue;
            }
            Object token;
            for(const auto& [key,value]:object(saved,"completed frame token")) {
                if(key=="completed_result_payload")saved_cards.emplace(saved.at("observation_id").text(),&value);
                else token.emplace(key,value);
            }
            tokens.emplace_back(std::move(token));
        }
        root_policy["_native_execution"]["completed_frame_results"]=std::move(tokens);
    }
    if(cards&&*cards) {
        root_policy["_native_execution"]["frame_cards_only"]=true;
        if(page_only&&page_aliases)root_policy["_native_execution"]["page_scheduler"]=true;
        if(direct_cards)root_policy["_native_execution"]["direct_cards"]=true;
        root_policy["_native_execution"]["share_frame_sleep"]=direct_cards||owned;
        bool enabled=false;
        if(const auto* model=std::get_if<Object>(&root_policy.at("_model_candidate_policy").data))
            if(const auto found=model->find("enabled");found!=model->end())
                if(const auto* flag=std::get_if<bool>(&found->second.data))enabled=*flag;
        root_policy["_native_execution"]["model_candidates_requested"]=enabled;
    }
    enter("investigate_scopes");
    auto investigation=investigate_scopes(sources,plan,evidence,comparisons,*queries,root_policy,budget,control);
    check(control);
    if(final_cards) {
        // Validation only checks whether a root was measured. A promotion
        // uses its new deep query, but can still read any paired baseline.
        // Preserve those columns and every ambiguous observation in full.
        std::set<std::size_t> baselines;
        for(const auto& item:comparisons.items)
            baselines.insert(item.baseline_scopes.begin(),item.baseline_scopes.end());
        std::map<std::string,std::size_t> occurrences;
        for(const auto& scope:plan.scopes)++occurrences[scope.observation.at("observation_id").text()];
        for(std::size_t i=0;i<evidence.scopes.size();++i) {
            check(control);
            auto& measured=evidence.scopes[i];
            const auto id=plan.scopes[i].observation.at("observation_id").text();
            if(!measured||id.empty()||occurrences.at(id)!=1||baselines.count(i))continue;
            auto summary=std::make_shared<ScopeEvidence>();
            summary->scope=measured->scope;
            summary->states_ns=measured->states_ns;
            summary->unknown_ns=measured->unknown_ns;
            summary->metadata["profile"]=measured->metadata.at("profile");
            summary->metadata["coverage"]=measured->metadata.at("coverage");
            measured=std::move(summary);
        }
    }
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
    std::map<std::tuple<I,I,I,I>,const Value*> interval_operations;
    for(const auto& interval:threshold_projection.at("interval_operations").items())
        interval_operations.emplace(std::make_tuple(interval.at("source_index").integer(),
            interval.at("thread_id").integer(),interval.at("start_ns").integer(),interval.at("end_ns").integer()),
            &interval.at("scope"));
    for(auto& finding:investigation.findings.items()) {
        if(const auto* done=std::get_if<bool>(&finding.at("frame_result_complete").data);done&&*done)continue;
        const auto binding=operation_bindings.find(finding.at("observation_id").json());
        if(binding==operation_bindings.end())continue;
        const auto& scope=binding->second->at("scope");
        if(std::holds_alternative<Object>(scope.data))
            for(const auto& field:std::get<Object>(scope.data))finding["scope"][field.first]=field.second;
        if(!binding->second->at("operation_alignment").null())
            finding["operation_alignment"]=binding->second->at("operation_alignment");
        const auto source_index=finding.at("scope_identity").at("source_index").integer(-1);
        if(finding.at("scope").at("detector").text()=="frame_interval"&&
           finding.at("scope").at("operation_name").null()) {
            // A submitted-frame interval can lack a doFrame link. Reuse
            // its verified, whole-operation interval assignment for reporting.
            const auto interval=interval_operations.find({source_index,finding.at("thread_id").integer(),
                finding.at("start_ns").integer(),finding.at("end_ns").integer()});
            if(interval!=interval_operations.end()) {
                std::get<Object>(finding["scope"].data).erase("operation_binding_reason");
                for(const auto& field:std::get<Object>(interval->second->data))finding["scope"][field.first]=field.second;
                finding["operation_alignment"]=Object{{"status","matched"},
                    {"reason","whole_submitted_interval_in_operation"}};
            }
        }
        finding["result"]["scope"]=finding.at("scope");
        if(source_index>=0&&std::size_t(source_index)<sources.entries.size()) {
            finding["physical_execution_identity"]=physical_execution_identity(
                sources.entries.at(std::size_t(source_index)).descriptor,finding.at("scope"));
            finding["result"]["physical_execution_identity"]=finding.at("physical_execution_identity");
        }
    }
    const auto investigate_new=[&](const std::vector<ScopeRequest>& requests){
        std::vector<ScopeRequest> pending;
        for(const auto& request:requests) {
            const bool completed=request.ranges.size()==1&&std::any_of(
                investigation.findings.items().begin(),investigation.findings.items().end(),[&](const Value& row){
                    const auto* done=std::get_if<bool>(&row.at("frame_result_complete").data);
                    return done&&*done&&row.at("observation_id").text()==request.identity.at("observation_id").text()&&
                        row.at("scope_identity").at("source_index").integer(-1)==I(request.source_index)&&
                        row.at("thread_id").integer(-1)==request.tid&&
                        row.at("start_ns").integer(-1)==request.ranges[0].start_ns&&
                        row.at("end_ns").integer(-1)==request.ranges[0].end_ns;
                });
            if(!completed)pending.push_back(request);
        }
        if(pending.empty())return;
        enter("investigate_requested_scopes");
        auto additional=investigate_requested_scopes(sources,plan,evidence,comparisons,*queries,
            root_policy,budget,pending,control);check(control);
        enter("merge_requested_scopes");
        merge_investigation(investigation,std::move(additional),pending);
        refresh_fence_window_contributions(investigation,plan);
    };
    investigate_new(initial_requests);
    const auto investigate_differences=[&]() {
        enter("frame_difference_investigation");
        append_frame_differences(plan,comparisons,control,investigation);
        check(control);
    };
    if(request.at("kind").text()!="trace")investigate_differences();
    const auto prepare_scoped_explanations=[&]() {
        // Trace results are projected after population validation. Window and
        // startup details snapshot their findings during validation, so invoke
        // that SAME producer before taking those snapshots as well.
        if(request.at("kind").text()=="trace")return;
        Value scoped=Value::object();scoped["findings"]=std::move(investigation.findings);
        project_native_frame_explanations(scoped,manifest,control);
        refresh_published_previews(sources,scoped["findings"],control);
        investigation.findings=std::move(scoped["findings"]);
    };
    // Tool passes may still read the intermediate receipt before finalization.
    PopulationOutput population;
    Array population_rounds;
    for(I round=0;round<rounds;++round){
        check(control);
        Value validation_policy=config;
        validation_policy["_native_execution"]["direct_cards"]=direct_cards;
        validation_policy["_native_execution"]["round"]=round;
        validation_policy["_native_execution"]["last_round"]=round+1==rounds;
        prepare_scoped_explanations();
        enter("validate_population");
        population=validate_population(plan,evidence,comparisons,investigation,*queries,validation_policy,budget,control);check(control);
        if(!independent_windows&&!direct_cards)if(const auto* recorded=std::get_if<Array>(&population.analysis_fields.at("deep_investigation_plan").at("rounds").data))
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
    if(request.at("kind").text()=="trace") {
        // Population validation was the last query consumer. Differences use
        // the completed findings and comparison receipts, never query columns.
        queries.reset();
        for(auto& measured:evidence.scopes)measured.reset();
        for(auto& additional:evidence.additional)additional.evidence.reset();
        if(final_cards) {
            // No more requests, grants or incremental merges. Final cards
            // return an empty budget and only use the pending observation IDs.
            budget=Value();
            std::get<Object>(investigation.continuation.data).erase("dependency_queries");
            if(page_only)investigation.explanation_receipts=Array{};
            investigation.decisions=Array{};
            comparisons.population_discovery=Value();
            comparisons.representative_plan=Value();
            comparisons.deep_investigation_plan=Value();
            comparisons.evidence_requests.clear();
        }
        memory.mark("trace_queries_released");
        investigate_differences();
        if(final_cards)comparisons.items.clear();
    }
    // Keep only rounds actually executed by this controller, including a final
    // no-request round. Neither the reducer nor publication invents iterations.
    if(!independent_windows&&!direct_cards) {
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
    projecting("population_analysis_fields");
    memory.mark("population_rounds_complete");
    Value analysis=std::move(population.analysis_fields);object(analysis,"population analysis fields");
    if(const auto* counts=operation_analysis::get(plan.frame_inventory,"detected_frame_counts_by_platform"))
        analysis["detected_frame_counts_by_platform"]=*counts;
    if(const auto* groups=operation_analysis::get(plan.frame_inventory,"android_comparison_groups")) {
        analysis["android_comparison_groups"]=*groups;
        android_groups.project(operation_profiles);
        android_groups.bind_progress(operation_profiles);
        android_groups.project(threshold_projection["counts"]);
        android_groups.project(user_replays);
        if(auto* matching=operation_analysis::get(comparisons.contract,"frame_matching"))
            if(auto* lanes=operation_analysis::get(*matching,"operation_alignment"))android_groups.project(*lanes);
    }
    // Compare uniquely numbered actions across callback families without
    // assigning a physical frame or replacing either side's catalogue label.
    if(has_baseline&&operation_profiles.items().size()>1) {
        using Action=std::tuple<std::string,std::string,std::string,std::string>;
        std::map<Action,std::array<std::vector<Value*>,2>> steps;
        for(auto& row:operation_profiles.items()) {
            const auto label=row.at("atom_scene_operation").text();
            const auto action=operation_analysis::operation_action_name(label);
            const auto app=row.at("app_name").text(),scene=row.at("test_scene_name").text();
            const auto execution=row.at("execution_id").text();
            if(action==label||app.empty()||scene.empty()||execution.empty()||
               row.at("operation_index").text().empty()||!row.at("identity_conflict").null())continue;
            steps[{scene,execution,app,action}][row.at("side").text()=="baseline"].push_back(&row);
        }
        for(auto& [key,sides]:steps) {
            if(sides[0].size()!=1||sides[1].size()!=1)continue;
            const auto& a=*sides[0].front();
            const auto& b=*sides[1].front();
            if((a.at("platform").text()=="harmony")==(b.at("platform").text()=="harmony")||
               a.at("atom_scene_operation").text()==b.at("atom_scene_operation").text())continue;
            for(int side=0;side<2;++side) {
                auto& row=*sides[side].front();
                const auto& peer=*sides[1-side].front();
                row["business_correspondence"]="same_execution_step_and_action";
                row["peer_source_id"]=peer.at("source_id");
                row["peer_operation_index"]=peer.at("operation_index");
                row["peer_atom_scene_operation"]=peer.at("atom_scene_operation");
            }
        }
    }
    if(!scenario_catalog.null())analysis["scenario_catalog"]=std::move(scenario_catalog);
    if(!startup_states.items().empty())analysis["operation_startup_states"]=std::move(startup_states);
    if(!user_replays.items().empty())analysis["user_operation_replays"]=std::move(user_replays);
    if(!operation_profiles.items().empty())analysis["operation_frame_profiles"]=std::move(operation_profiles);
    if(!threshold_projection.at("counts").items().empty())
        analysis["operation_threshold_counts"]=std::move(threshold_projection["counts"]);
    if(windowed) {
        projecting("window_frame_count_summary");
        std::map<std::tuple<std::string,std::string,std::string,std::string,std::string,std::string>,I> counts;
        std::set<std::string> counted;
        for(const auto& scope:plan.scopes) {
            const auto& metric=operation_analysis::metric_payload(scope.observation);
            if(operation_analysis::observation_metric_kind(scope.observation)!="jank")continue;
            const auto observation=scope.observation.at("observation_id").text();
            if(!counted.insert(observation).second)continue;
            const auto& source=sources.entries.at(scope.source_index).descriptor;
            // Thread names are optional facts in a selected window. Neither
            // the wrapped metric nor its observation must have a scope object.
            const auto application_in=[](const Value& row) {
                const auto* scope=operation_analysis::get(row,"scope");
                const auto* name=scope?operation_analysis::get(*scope,"application"):nullptr;
                return name?name->text():std::string{};
            };
            auto application=application_in(metric);
            if(application.empty())application=application_in(scope.observation);
            std::string owner_status;
            const auto assigned=operation_bindings.find(scope.observation.at("observation_id").json());
            if(assigned!=operation_bindings.end()) {
                const auto& business=assigned->second->at("scope");
                if(const auto* owner=operation_analysis::get(business,"frame_application")) {
                    owner_status=owner->at("status").text();
                    application=owner->at("application").text();
                }
            }
            const auto* labels=operation_analysis::get(metric,"scope");
            const auto* environment=labels?operation_analysis::get(*labels,"application_environment"):nullptr;
            const auto* group=labels?operation_analysis::get(*labels,"report_platform"):nullptr;
            counts[{source.at("source_id").text(),source.at("side").text(),application,
                environment?environment->text():std::string{},group?group->text():std::string{},owner_status}]+=metric.at("count").integer(1);
        }
        Array summary;for(const auto& row:counts) {
            const auto& [source,side,application,environment,group,owner_status]=row.first;
            Object item{{"source_id",source},{"side",side},{"application",application},{"count",row.second}};
            if(!owner_status.empty())item.emplace("frame_application",Object{{"status",owner_status},{"application",application}});
            if(!group.empty())item.emplace("report_platform",group);
            if(!environment.empty())item.emplace("application_environment",environment);
            summary.emplace_back(std::move(item));
        }
        analysis["frame_count_summary"]=std::move(summary);
    }
    projecting("merge_investigation_fields");
    if(cards&&*cards)
        analysis["frame_card_schema"]="frame-card-checkpoint/1";
    if(independent_windows)std::get<Object>(investigation.analysis_fields.data).erase("window_pre_frame_analyses");
    merge_unique(analysis,std::move(investigation.analysis_fields));
    const bool trace_mode=request.at("kind").text()=="trace";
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
        projecting("partition_findings");
        array(investigation.findings,"investigation findings");
        if(consume) {
            // Value's map move can throw on Windows. Without prepaid capacity,
            // vector growth copies the already transferred findings again.
            business_findings.reserve(investigation.findings.items().size());
            if(!direct_cards)validation_findings.reserve(investigation.findings.items().size());
        }
        for(auto& finding:investigation.findings.items()) {
            projection_source=finding.at("source_id").text();
            projection_observation=finding.at("observation_id").text();
            const auto& identity=finding.at("scope_identity");object(identity,"finding scope identity");
            const bool reference=baseline_references.count(finding.at("observation_id").text())&&
                finding.at("metric_kind").text()=="jank_reference";
            const bool control_finding=normal_controls.count(finding.at("observation_id").text())&&
                finding.at("side").text()=="target"&&finding.at("metric_kind").text()=="jank_control";
            const bool business=original_scopes.count(finding_scope_key(identity))||reference||control_finding;
            if(!business&&direct_cards)continue;
            if(!saved_cards.empty()&&finding.at("schema").text()=="completed-frame-token/1") {
                const auto saved=saved_cards.find(projection_observation);
                if(saved!=saved_cards.end())finding["completed_result_payload"]=*saved->second;
            }
            // Release pair-only switches before the explanation and preview
            // trees grow. Deferred tools and full analysis retain raw records.
            if(page_only&&page_aliases&&finding.at("completed_result_payload").null()) {
                finding_projection::project_page_scheduler(finding,control);
                if(!finding.at("result").null())finding_projection::project_page_scheduler(finding["result"],control);
            }
            auto& output=business?business_findings:validation_findings;
            if(consume)output.push_back(std::move(finding));
            else output.push_back(finding);
        }
        if(consume)investigation.findings=Array{};
    };
    // Trace work projectors still borrow the original rows. Transfer them only
    // after those consumers finish, instead of retaining a second full copy.
    if(!trace_mode)partition_findings(false);
    projecting("business_optimizations");
    array(investigation.optimizations,"investigation optimizations");
    for(auto& optimization:investigation.optimizations.items())
        if(original_observations.count(optimization.at("observation_id").text()))business_optimizations.push_back(std::move(optimization));
    {
        projecting("fixed_result_fields");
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
        Value fixed=Object{{"sources",Array{}}};
        fixed["metrics"]=plan.metrics;
        fixed["metric_associations"]=plan.metric_associations;
        fixed["present_fence_quality"]=plan.fence_quality;
        fixed["decisions"]=std::move(investigation.decisions);
        fixed["external_frame_resolution"]=std::move(public_resolutions);
        fixed["fragment_inventory"]=plan.fragment_inventory;
        fixed["frame_inventory"]=plan.frame_inventory;
        fixed["comparison_contract"]=std::move(comparisons.contract);
        if(!trace_mode) {
            fixed["scope_findings"]=std::move(business_findings);
            fixed["validation_findings"]=std::move(validation_findings);
        }
        fixed["optimizations"]=std::move(business_optimizations);
        for(std::size_t index=0;index<sources.entries.size();++index){
            projecting("source_summary");
            auto descriptor=sources.entries.at(index).descriptor;
            projection_source=descriptor.at("source_id").text();
            if(!startup_binds.empty()&&!startup_binds[index].empty())
                descriptor["startup_bind_evidence"]=std::move(startup_binds[index]);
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
        projecting("run_completion");
        // Preserve the pre-projection status before business associations can change.
        fixed["execution_status"]=run_completion_status(fixed);
        merge_unique(analysis,std::move(fixed));
        identity(analysis,"run_id",manifest.at("run_id"));
        identity(analysis,"analysis_fingerprint",request.at("analysis_fingerprint"));
        if(!trace_mode)identity(analysis,"kind",request.at("kind"));
    }
    projecting("optimization_portfolio");
    if(!trace_mode)analysis["native_optimization_portfolio"]=optimization_portfolio(analysis,control);
    // Only live frame/startup consumers reserve the shared optional envelope.
    auto completed_optional_reservation=combine_evidence_reservations(
        comparisons.audit_reservation,comparisons.measurement_reservation);
    if(request.at("kind").text()=="startup"&&std::holds_alternative<Object>(analysis.at("startup_calculations").data)) {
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
    // Only full and intermediate documents consume this separate UI/RT ledger.
    if(!direct_cards) {
        projecting("completed_render_ui_rt");
        append_completed_render_ui_rt(investigation.findings,request.at("unit_identity"),
            &completed_optional_reservation,analysis,population.receipt,control);
    }
    if(trace_mode) {
        // Frame/startup consumers have completed every synchronous use of the original
        // findings. Their borrowed pointers are not read after this transfer.
        partition_findings(true);
        analysis["findings"]=std::move(business_findings);
        analysis["validation_findings"]=std::move(validation_findings);
        memory.mark("trace_findings_transferred");
        projecting("trace_business_result");
        project_business_result(analysis,manifest);
        memory.mark("trace_business_projected");
        projecting("trace_frame_explanations");
        if(!defer_final||!*defer_final)
            project_native_frame_explanations(analysis,manifest,control,{},optimization_output_requested(request));
        else if(const auto* direct=std::get_if<bool>(&request.at("final_frame_results").data);owned&&direct&&*direct) {
            // Preview tracks need the live Store. Defer the final gate until tool replies arrive.
            ArrayFindingEditor findings(analysis["findings"]);
            prepare_frame_explanations(manifest,control,{},findings);
            analysis["_preview_explanations_prepared"]=true;
        }
        memory.mark("trace_frame_explanations_complete");
        projecting("trace_previews");
        refresh_published_previews(sources,analysis["findings"],control);
        projecting("validation_previews");
        if(!direct_cards)refresh_published_previews(sources,analysis["validation_findings"],control);
        memory.mark("trace_previews_complete");
        // Summary context is factual output, including shallow/unknown frames
        // that never produced work facts. Extract once before Store release.
        projecting("summary_context");
        std::map<std::string,std::size_t> summary_sources;
        for(std::size_t i=0;i<sources.entries.size();++i)
            summary_sources.emplace(sources.entries[i].descriptor.at("source_id").text(),i);
        // Use the physical callback, including on normal baseline references.
        // Evidence windows may start before it or extend into another scene.
        struct CardFrame {Value* row;I pid,tid;bool guest;};
        std::map<std::size_t,std::multimap<I,CardFrame>> card_frames;
        for(const auto* field:{"findings","validation_findings"})for(auto& row:analysis[field].items()) {
            projection_source=row.at("source_id").text();
            projection_observation=row.at("observation_id").text();
            const auto kind=row.at("metric_kind").text();
            if((kind!="jank"&&kind!="jank_reference")||!row.at("completed_result_payload").null())continue;
            const auto found=summary_sources.find(row.at("source_id").text());
            if(found==summary_sources.end())continue;
            const auto source=found->second;
            const bool animations=plan.frames&&!plan.frames->harmony_animations[source].intervals.empty();
            if(kind!="jank"&&!animations)continue;
            const auto lease=sources.acquire(source);
            if(!lease.store)continue;
            ScopeDescriptor context_scope;
            context_scope.source_index=source;
            context_scope.tid=row.at("thread_id").integer(-1);
            context_scope.start_ns=row.at("start_ns").integer(-1);
            context_scope.end_ns=row.at("end_ns").integer(-1);
            if(kind=="jank"&&context_scope.tid>0&&context_scope.start_ns>=0&&context_scope.end_ns>context_scope.start_ns)
                row["summary_context"]=frame_summary_context(*lease.store,context_scope,control);
            if(!animations||!std::holds_alternative<Object>(row.at("scope").data))continue;
            const auto& scope=row.at("scope");
            const auto tid=context_scope.tid;
            const bool interval=kind=="jank"&&scope.at("detector").text()=="frame_interval";
            const auto stamp=interval?context_scope.end_ns:scope.at("receive_vsync_start_ns").integer(
                scope.at("do_frame_start_ns").integer(context_scope.start_ns));
            const auto& frames=plan.frames->rows;
            const auto after=std::upper_bound(frames.begin(),frames.end(),std::tie(source,tid,stamp),
                [](const auto& key,const auto& f){return key<std::tie(f.source_index,f.tid,f.start_ns);});
            if(after==frames.begin())continue;
            const auto& frame=*std::prev(after);
            if(frame.source_index!=source||frame.tid!=tid)continue;
            // The right frameTimelineInfo marker lies inside the guest callback.
            // Require its own vsync ID, never just a nearby doFrame.
            if(interval&&frame.frame_platform==1) {
                if(stamp>=frame.end_ns||frame.frame_identity!=scope.at("vsync_id").integer(-1))continue;
            } else if(frame.start_ns!=stamp)continue;
            const auto& descriptor=lease.descriptor;
            const auto& detection=descriptor.at("application_platform_detection");
            const bool guest=frame.frame_platform==1&&(descriptor.at("frame_platform").text()=="guest"||
                (!detection.null()&&detection.at("android_application_environment").text()=="guest")||
                (detection.null()&&descriptor.at("auto_frame_groups").integer()));
            const auto* pid=lease.store->process_id(tid);
            if(guest||(frame.frame_platform==2&&pid))
                card_frames[source].emplace(frame.start_ns,CardFrame{&row,pid?*pid:-1,tid,guest});
        }
        for(const auto& [source,frames]:card_frames)for(const auto& span:plan.frames->harmony_animations[source].intervals) {
            check(control);
            for(auto it=frames.lower_bound(span.start);it!=frames.end()&&it->first<span.end;++it) {
                const auto& frame=it->second;
                if(frame.guest&&!span.rs)continue;
                if(!frame.guest&&(span.pid!=frame.pid||(!span.rs&&span.tid!=frame.tid)))continue;
                auto& coverage=(*frame.row)["animation_coverage"];
                if(coverage.null())coverage=Array{};
                Object scene{{"owner",frame.guest?"host_rs":span.rs?"rs":"ui"},{"scene_id",span.scene},
                    {"start_ns",span.start},{"end_ns",span.end},{"pid",span.pid},{"tid",span.tid},
                    {"bundle_name",span.bundle},{"page_name",span.page},{"animator_type",span.type}};
                if(span.uid>=0)scene["unique_id"]=span.uid;
                coverage.push(std::move(scene));
            }
        }
        // Published supplementary paths are the last raw-fact consumer. Keep
        // the same source owners until their bounded previews are assembled;
        // release all Trace stores before checkpoint/final serialization.
        projecting("release_trace_facts");
        memory.mark("trace_summary_context_complete");
        sources.residency.reset();
        for(auto& source:sources.entries) {
            source.store=nullptr;
            source.owner.reset();
            source.residency_index=std::size_t(-1);
        }
        memory.mark("trace_facts_released");
        memory.mark(request.at("defer_frame_explanations").null()?"trace_explanations_projected":"trace_explanations_request_checked");
        projecting("require_trace_fields");
        require_trace_fields(analysis,direct_cards);
        // The final explanation projection owns the optimization portfolio.
    }
    projecting("completed_frame_metadata");
    std::optional<SubstageTimings> assembly;
    if(performance_diagnostics_enabled()) {
        assembly.emplace(control.execution_progress,"result_assembly");
        assembly->next("frame_metadata");
    }
    text(field(analysis,"status"),"analysis.status");
    if(trace_mode&&request.at("output_profile").text()=="report"&&completed_mode&&*completed_mode) {
        if(analysis.at("frame_card_schema").null()) {
            analysis["completed_population_summary"]=population.receipt;
            analysis["completed_population_summary"]["model_population"]=model_population(analysis.at("sources"),analysis.at("metrics"));
            if(!object(investigation.model_candidates,"model candidate facts").empty())
                analysis["completed_population_summary"]["candidate_facts"]=investigation.model_candidates;
        }
        // Private page records resume from the completed card payload. Only
        // analysis replay needs a second copy of the investigation receipts.
        std::map<std::string,std::vector<const Value*>> checks;
        if(!page_only)for(const auto& check:investigation.explanation_receipts.items())
            checks[check.at("observation_id").text()].push_back(&check);
        std::set<std::string> pending;
        for(const auto& id:investigation.continuation.at("eligible_observation_ids").items())pending.insert(id.text());
        for(auto& row:analysis["findings"].items()) {
            if(const auto* done=std::get_if<bool>(&row.at("frame_result_complete").data);done&&*done)continue;
            const auto id=row.at("observation_id").text();
            row["completed_investigation_pending"]=pending.count(id)!=0;
            if(page_only)continue;
            Array receipts;
            if(const auto found=checks.find(id);found!=checks.end()) {
                receipts.reserve(found->second.size());
                for(const auto* check:found->second)receipts.push_back(*check);
            }
            row["completed_evidence_checks"]=std::move(receipts);
        }
    }
    if(const auto* direct=std::get_if<bool>(&request.at("final_frame_results").data);direct&&*direct&&!(defer_final&&*defer_final)) {
        if(!trace_mode)throw std::invalid_argument("final frame results require a Trace unit");
        enter("complete_frame_results");
        analysis["frame_results_reused"]=investigation.diagnostics.at("completed_frames_reused");
        Value result=Object{{"schema","native-analysis-unit-result/1"},{"unit_identity",request.at("unit_identity")},
            {"analysis_fingerprint",request.at("analysis_fingerprint")},{"attempt",request.at("attempt")}};
        // initializer_list elements are const: putting analysis in that list
        // deep-copies it even when its temporary pair was constructed by move.
        result["analysis"]=std::move(analysis);
        const auto* columns=page_only&&projection=="native-frame-card-projection/2"?
            &request.at("frame_page_columns"):nullptr;
        result=finalize_owned_frames(std::move(result),manifest,control,true,page_aliases,columns);
        memory.mark("frame_results_finalized");return result;
    }

    projecting("result_receipt");
    if(assembly)assembly->next("receipt");
    Value receipt=Object{{"schema","native-analysis-unit-receipt/1"},
        {"unit_identity",request.at("unit_identity")},{"analysis_fingerprint",request.at("analysis_fingerprint")},
        {"analysis_unit_identity",analysis_owner.null()?request.at("unit_identity"):analysis_owner},
        {"kind",request.at("kind")},{"source_identities",source_identities(manifest)},
        {"run_id",manifest.at("run_id")}};
    receipt["configuration"]=manifest.at("config");
    // The owned frame finalizer consumes neither budget mirror. Only checkpoint
    // export needs to materialize the public receipt from the continuation.
    if(!compact_budget)receipt["budget_receipt"]=budget;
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
    projecting("recovery_assets");
    if(assembly)assembly->next("recovery_assets");
    Array recovery_assets,source_diagnostics;
    for(auto& source:sources.entries){
        if(!object(source.recovery_asset,"source recovery asset").empty())recovery_assets.push_back(std::move(source.recovery_asset));
        source_diagnostics.emplace_back(Object{{"source_id",source.descriptor.at("source_id")}});
        source_diagnostics.back()["diagnostics"]=std::move(source.diagnostics);
    }
    Value continuation=Object{};
    continuation["budget_receipt"]=std::move(budget);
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
    projecting("result_envelope");
    if(assembly)assembly->next("envelope");
    Value output=Object{{"schema","native-analysis-unit-result/1"},{"unit_identity",request.at("unit_identity")},
        {"analysis_fingerprint",request.at("analysis_fingerprint")},{"attempt",request.at("attempt")}};
    output["analysis"]=std::move(analysis);
    output["receipt"]=std::move(receipt);
    output["continuation"]=std::move(continuation);
    output["diagnostics"]=Object{{"elapsed_ms",elapsed},{"sources",I(sources.entries.size())},
            {"scopes",I(plan.scopes.size())}};
    auto& diagnostics=output["diagnostics"];
    diagnostics["source_diagnostics"]=std::move(source_diagnostics);
    diagnostics["additional_scope_request_counts"]=std::move(additional_request_counts);
    diagnostics["scope_plan"]=std::move(plan.diagnostics);
    diagnostics["measurements"]=std::move(evidence.diagnostics);
    diagnostics["investigation"]=std::move(investigation.diagnostics);
    memory.mark("result_composed");
    return output;
    }catch(const Cancelled&){
        throw;
    }catch(const std::bad_alloc&){
        throw;
    }catch(const std::bad_variant_access& error){
        throw StageVariantError(error_stage().c_str(),error.what());
    }catch(const std::out_of_range& error){
        throw std::out_of_range(std::string("native unit stage=")+error_stage()+": index out of range: "+error.what());
    }catch(const std::invalid_argument& error){
        throw std::invalid_argument(std::string("native unit stage=")+error_stage()+": "+error.what());
    }catch(const std::exception& error){
        throw std::runtime_error(std::string("native unit stage=")+error_stage()+": "+error.what());
    }
}

Value execute_unit(const Value& request,const ControlView& input_control){
    return execute_unit_impl(request,input_control,false);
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
        OwnedUnitOutcome* borrowed,OwnedUnitOutcome** retained,SummaryFactCache* summary_facts,
        const WindowRawInput* window_inputs,std::size_t window_input_count,void (*inputs_consumed)(std::size_t),
        const std::intptr_t* input_files,WindowSnapshot* const* snapshots) noexcept {
    if(!result)return 2;*result={nullptr,0,nullptr};
    if(retained)*retained=nullptr;
    MemoryObservation memory(reduce?"reduce_boundary":"execute_boundary","request_and_locals_released");
    bool shared_transport=false,checkpoint_storage=false,marker_learning_transport=false,card_projection=false;
    Value page_aliases;
    std::string result_subtree_codec;
    const auto publish=[&](Value value,bool observe_cancellation=true,const ReductionFindings* finding_rows=nullptr){
        auto owner=std::make_unique<Output>();
        const auto* stop=observe_cancellation?cancelled:nullptr;
        if(marker_learning_transport&&observe_cancellation&&!retained) {
            const auto& analysis=field(value,"analysis");
            if(writer||reduce||field(analysis,"frame_card_schema").text()!="frame-card-checkpoint/1")
                throw std::invalid_argument("marker learning transport requires completed frame-card analysis");
            const auto started=std::chrono::steady_clock::now();
            const auto& profiles=field(field(field(analysis,"comparison_contract"),"frame_matching"),"marker_profiles");
            auto batches=prepare_frame_marker_profiles(profiles,ControlView{stop});
            const auto count=batches.items().size();
            value["_native_marker_learning"]=Object{{"schema","native-marker-learning-batches/1"}};
            value["_native_marker_learning"]["batches"]=std::move(batches);
            if(card_projection) {
                if(!profiles.null())
                    std::get<Object>(value["analysis"]["comparison_contract"]["frame_matching"].data).erase("marker_profiles");
                if(page_aliases.null()) {
                    auto& rows=value["analysis"]["findings"];
                    for(auto& row:rows.items())std::get<Object>(row.data).erase("completed_evidence_checks");
                    page_aliases=compact_checkpoint_subtrees(rows,ControlView{stop},{"analysis","findings"});
                }
                if(!page_aliases.items().empty())value["_native_subtree_aliases"]=std::move(page_aliases);
            }
            std::fprintf(stderr,"stage=native_marker_learning batches=%zu elapsed_us=%lld\n",count,
                static_cast<long long>(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-started).count()));
        }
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
        std::vector<WindowSourceIndex> window_indexes;
        if(window_inputs) {
            // Full-frame and fragment inventory passes consume the same bounded
            // raw input as window scans, without enabling windowed analysis.
            const auto* final_frames=std::get_if<bool>(&request.at("final_frame_results").data);
            if(request.at("schema").text()!="native-analysis-unit-request/1"||
               (request.at("frame_fact_window_ms").null()&&!(final_frames&&*final_frames)&&
                request.at("planning_mode").text()!="fragment_inventory")||
               window_input_count!=request.at("manifest").at("sources").items().size())
                throw std::invalid_argument("prepared raw inputs require a frame or inventory request in manifest source order");
            window_indexes.resize(window_input_count);
            for(std::size_t i=0;i<window_input_count;++i) {
                auto& input=window_indexes[i];
                if(window_inputs[i].data) {
                    input.raw=std::make_shared<const MappedInput>(window_inputs[i].data,
                        window_inputs[i].size,(std::numeric_limits<std::uint64_t>::max)());
                } else if(snapshots&&snapshots[i]&&window_inputs[i].size) {
                    input.snapshot=snapshots[i];
                    input.source_bytes=window_inputs[i].size;
                } else if(input_files&&window_inputs[i].size) {
                    // Both window passes borrow the same open file until the readers join.
                    input.file=input_files[i];
                    input.source_bytes=window_inputs[i].size;
                } else continue;
                if(request.at("frame_fact_window_ms").null())input.release_source=inputs_consumed;
            }
            control.window_indexes=&window_indexes;
        }
        if(summary_facts) {
            const auto schema=request.at("schema").text();
            if(schema!="native-summary-frame-scan-request/1"&&schema!="native-analysis-unit-request/1")
                throw std::invalid_argument("invalid summary fact query");
            control.summary_facts=summary_facts;
        }
        const auto& marker_transport=request.at("marker_learning_transport");
        if(!marker_transport.null()) {
            card_projection=marker_transport.text()=="native-frame-card-projection/1"||
                            marker_transport.text()=="native-frame-card-projection/2";
            if(!card_projection&&marker_transport.text()!="native-marker-learning-batches/1")throw std::invalid_argument("unsupported marker learning transport");
            marker_learning_transport=true;
        }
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
        if(borrowed) {
            if(borrowed->value.null())throw std::invalid_argument("native outcome was already consumed");
            if(request.at("schema").text()=="native-owned-checkpoint-request/1") {
                if(!writer||!checkpoint_storage)throw std::invalid_argument("owned checkpoint requires a controlled stream");
                auto current=std::move(borrowed->value);borrowed->value=Value{};
                // A deferred checkpoint exposes the full, pre-card envelope.
                // Recreate its mirrors only when this export is actually requested.
                if(current.at("analysis").at("frame_card_schema").text()=="frame-card-checkpoint/1"&&
                        !current.at("analysis").at("validation_findings").null()) {
                    for(const auto* family:{"findings","validation_findings"})for(auto& row:current["analysis"][family].items()) {
                        if(finding_projection::member(row.at("native_frame_work_facts"),"_sleep_from_finding").null())continue;
                        check(control);
                        auto& work=row["native_frame_work_facts"];
                        std::get<Object>(work.data).erase("_sleep_from_finding");
                        work["sleep_investigation"]=row.at("sleep_investigation");
                        row["result"]["sleep_investigation"]=row.at("sleep_investigation");
                    }
                }
                if(current.at("analysis").at("frame_card_schema").text()=="frame-card-checkpoint/1"&&
                        current.at("receipt").at("budget_receipt").null()) {
                    auto& budget=current["continuation"]["budget_receipt"];
                    if(!budget.at("native_dependency_continuation").null()) {
                        auto& queries=budget["native_dependency_continuation"]["queries"];
                        auto& observations=current["continuation"]["investigation"]["dependency_queries"];
                        if(auto* rows=std::get_if<Object>(&observations.data))
                            for(auto& [id,receipt]:*rows) {
                                const auto key=receipt.at("_initial_query").text();
                                if(!key.empty())receipt=queries.at(key).at("initial_continuation");
                            }
                        for(auto& [key,row]:std::get<Object>(queries.data)) {
                            check(control);
                            if(!row.at("initial_continuation").null())
                                row["initial_outcome"]=row.at("initial_continuation").at("completed");
                        }
                    }
                    current["receipt"]["budget_receipt"]=budget;
                }
                publish(std::move(current));
            } else {
                if(request.at("schema").text()!="native-analysis-tools-request/1")throw std::invalid_argument("invalid owned tool request");
                const auto action=request.at("action").text();
                if(action=="plan")publish(external_tools::plan(borrowed->value,request.at("state")));
                else if(action=="prepare")publish(external_tools::prepare(borrowed->value));
                else if(action=="materialize")publish(external_tools::materialize(borrowed->value,request.at("reservation")));
                else if(action=="io_plan")publish(external_tools::io_plan(borrowed->value));
                else if(action=="finalize_frames") {
                    auto current=std::move(borrowed->value);borrowed->value=Value{};
                    publish(finalize_owned_frames(std::move(current),request.at("manifest"),execution_control(request,control),
                        false,card_projection?&page_aliases:nullptr));
                }
                else if(action=="apply") {
                    auto current=std::move(borrowed->value);borrowed->value=Value{};
                    borrowed->value=external_tools::apply(std::move(current),request.at("plan"),request.at("replies"));
                    publish(checkpoint_header(borrowed->value));
                } else throw std::invalid_argument("invalid owned tool action");
            }
        }
        else if(request.at("schema").text()=="native-investigation-candidates/1")
            publish(grouping::investigation_candidates(request,control));
        else if(request.at("schema").text()=="native-frame-problem-index-request/1")
            publish(grouping::frame_problem_index(request,control));
        else if(request.at("schema").text()=="native-priority-comparison/1") {
            const auto rank=[](const Value& side) {
                return analysis::priority_rank(analysis::priority_direction(side.at("semantics").text()),
                                               side.at("selected_priority").integer(-1));
            };
            const auto target=rank(request.at("target")),baseline=rank(request.at("baseline"));
            publish(Object{{"target_rank",target},{"baseline_rank",baseline},
                           {"target_lower",baseline>=0&&target>baseline}});
        }
        else if(request.at("schema").text()=="native-report-projection-request/1")publish(project_saved_report_conclusions(request,control));
        else if(request.at("schema").text()=="native-summary-frame-scan-request/1")publish(scan_summary_frames(request,control));
        else if(request.at("schema").text()=="native-operation-evidence-comparison-request/1")
            publish(compare_operation_evidence(request,control));
        else if(request.at("schema").text()=="native-operation-applications/1") {
            // Only distinct display keys cross this port. Never serialize lane events or frames.
            const auto& keys=request.at("keys").items();
            std::map<std::string,perfsage::facts::PackageIndex> candidates;
            for(const auto& key:keys) {
                check(control);
                const auto app=key.at("app").text();
                if(app.size()>perfsage::facts::package_comm_length)
                    candidates[key.at("group").text()].add(app);
            }
            perfsage::facts::Array names;
            for(const auto& key:keys) {
                const auto app=key.at("app").text();
                const auto match=candidates.find(key.at("group").text());
                names.emplace_back(match==candidates.end()?app:match->second.resolve(app));
            }
            publish(Object{{"names",std::move(names)}});
        }
        else if(request.at("schema").text()=="native-operation-screen-request/1")
            publish(operation_analysis::screen_operation_profiles(request.at("records"),control));
        else if(request.at("schema").text()=="native-startup-state-comparison-request/1")
            publish(operation_analysis::compare_operation_startup_states(request.at("records"),control));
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
            // Owned checkpoint transport serves trace, fence and startup jobs.
            // execute_unit retains the complete kind/rows/evidence validation.
            if(request.at("schema").text()!="native-analysis-unit-request/1"||
                    !request.at("planning_mode").null())throw std::invalid_argument("invalid owned analysis request");
            auto owned=std::make_unique<OwnedUnitOutcome>();owned->value=execute_unit_impl(request,control,true,inputs_consumed);
            publish(checkpoint_header(owned->value));*retained=owned.release();
        }else publish(execute_unit_impl(request,control,false,inputs_consumed,card_projection?&page_aliases:nullptr));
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
PERFSAGE_KERNEL int perfsage_report_projection_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_marker_learning_transport_abi(){return 1;}
PERFSAGE_KERNEL void perfsage_saved_report_result_free(void* owner){delete static_cast<perfsage::unit::Output*>(owner);}
// Small saved-result batches do not need source residency, a worker thread or
// per-stage process diagnostics. Share the existing result owner/free ABI.
PERFSAGE_KERNEL int perfsage_project_saved_report(const char* bytes,std::size_t size,PerfsageAnalysisUnitResult* result) {
    if(!result)return 2;*result={};
    const auto publish=[&](const perfsage::facts::Value& value) {
        auto owner=std::make_unique<perfsage::unit::Output>();
        owner->text=perfsage::facts::bounded_result_json(value,nullptr,perfsage::facts::result_transport_limit);
        result->data=owner->text.data();result->size=owner->text.size();result->owner=owner.release();
    };
    try {
        if(!bytes||!size)throw std::invalid_argument("empty saved report projection request");
        auto request=perfsage::unit::parse_json({bytes,size});
        if(request.at("schema").text()!="native-report-projection-request/1")throw std::invalid_argument("invalid saved report projection schema");
        publish(perfsage::unit::project_saved_report_conclusions(request,{}));return 0;
    } catch(const std::bad_alloc&){return 4;}
      catch(const std::exception& error){
        try{publish(perfsage::facts::Object{{"error",error.what()}});}catch(...){return 4;}return 2;
    }
}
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
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_read_snapshots(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void** outcome,
        const perfsage::unit::WindowRawInput* inputs,std::size_t input_count,void (*inputs_consumed)(std::size_t),
        const std::intptr_t* input_files,perfsage::unit::WindowSnapshot* const* snapshots){
    perfsage::unit::OwnedUnitOutcome* retained=nullptr;
    const auto code=perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit,nullptr,nullptr,nullptr,nullptr,nullptr,outcome?&retained:nullptr,
        nullptr,inputs,input_count,inputs_consumed,input_files,snapshots);
    if(outcome)*outcome=retained;
    return code;
}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_read_files(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void** outcome,
        const perfsage::unit::WindowRawInput* inputs,std::size_t input_count,void (*inputs_consumed)(std::size_t),
        const std::intptr_t* input_files){
    return perfsage_execute_analysis_unit_read_snapshots(bytes,size,cancelled,result,outcome,
        inputs,input_count,inputs_consumed,input_files,nullptr);
}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_consume_sources(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void** outcome,
        const perfsage::unit::WindowRawInput* inputs,std::size_t input_count,void (*inputs_consumed)(std::size_t)){
    return perfsage_execute_analysis_unit_read_files(bytes,size,cancelled,result,outcome,inputs,input_count,inputs_consumed,nullptr);
}
PERFSAGE_KERNEL int perfsage_execute_analysis_unit_window_inputs(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void** outcome,
        const perfsage::unit::WindowRawInput* inputs,std::size_t input_count){
    return perfsage_execute_analysis_unit_consume_sources(bytes,size,cancelled,result,outcome,inputs,input_count,nullptr);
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
PERFSAGE_KERNEL void* perfsage_summary_fact_cache_open(const char* directory) {
    if(!directory||!*directory)return nullptr;
    try { return new perfsage::unit::SummaryFactCache(directory); }
    catch(...) { return nullptr; }
}
PERFSAGE_KERNEL void perfsage_summary_fact_cache_close(void* cache) {
    delete static_cast<perfsage::unit::SummaryFactCache*>(cache);
}
PERFSAGE_KERNEL int perfsage_execute_summary_fact_query(const char* bytes,std::size_t size,
        const std::uint32_t* cancelled,PerfsageAnalysisUnitResult* result,void* cache) {
    return perfsage::unit::bounded_analysis_unit_boundary(bytes,size,cancelled,result,false,
        perfsage::facts::result_transport_limit,nullptr,nullptr,nullptr,nullptr,nullptr,nullptr,
        static_cast<perfsage::unit::SummaryFactCache*>(cache));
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
