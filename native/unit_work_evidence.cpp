#include "unit_work_evidence_budget.h"
#include "analysis_unit_contract.h"
#include "unit_json.h"
#include <algorithm>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <string_view>
#include <tuple>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
constexpr std::size_t kScopeWorks=256,kUnitWorks=8192,kBytes=8*1024*1024,kStrings=256*1024;
constexpr std::size_t kScopeEdges=512,kUnitEdges=16384;
constexpr std::size_t kScopes=8192;
constexpr std::size_t kShardBytes=1024*1024,kScalarString=256;
const Value& get(const Value& v,const char* key) {
    static const Value absent;
    return std::holds_alternative<Object>(v.data)?v.at(key):absent;
}
const Array& rows(const Value& v) {
    static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;
}
bool yes(const Value& v) {const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
I number(const Value& v,I fallback=-1) {const auto* p=std::get_if<I>(&v.data);return p?*p:fallback;}
Value scalar(const Value& v) {
    if(const auto* text=std::get_if<std::string>(&v.data))return text->size()<=kScalarString?Value(*text):Value();
    if(std::holds_alternative<I>(v.data)||std::holds_alternative<bool>(v.data))return v;
    return Value();
}
Array identifiers(const Value& value) {
    Array result;const auto& input=rows(value);result.reserve(std::min<std::size_t>(32,input.size()));
    for(std::size_t i=0;i<std::min<std::size_t>(32,input.size());++i)result.push_back(scalar(input[i]));
    return result;
}
// Conservative allocation reservations include two persistent Value copies,
// map-node overhead and escaped scalar text. Admission precedes construction.
struct ProjectionBudget {
    std::size_t memory=0,serialized=4096,strings=0;bool limited=false;
    std::size_t memory_limit=kBytes,string_limit=kStrings;
    explicit ProjectionBudget(const EvidenceMemoryReservation& prior={}) {
        memory_limit=prior.derived_bytes>kBytes?0:kBytes-prior.derived_bytes;
        string_limit=prior.string_bytes>kStrings?0:kStrings-prior.string_bytes;
        limited=prior.derived_bytes>kBytes||prior.string_bytes>kStrings;
        if(prior.derived_bytes||prior.string_bytes)strings=4096; // Fixed headers/keys, two output copies.
    }
    bool fixed_header_fits()const {
        return !limited&&memory<=memory_limit&&strings<=string_limit;
    }
    bool admit(std::size_t mem,std::size_t bytes,std::size_t text=0) {
        if(memory>memory_limit||strings>string_limit||serialized>kShardBytes||
                mem>memory_limit-memory||bytes>kShardBytes-serialized||text>string_limit-strings){limited=true;return false;}
        memory+=mem;serialized+=bytes;strings+=text;return true;
    }
};
bool has_prepaid(const EvidenceMemoryReservation& prior) {
    return prior.derived_bytes!=0||prior.string_bytes!=0;
}
void report_shared_budget(Value& summary,const ProjectionBudget& meter,
        const EvidenceMemoryReservation& prior) {
    if(!has_prepaid(prior))return;
    summary["shared_prepaid_derived_bytes"]=I(prior.derived_bytes);
    summary["shared_prepaid_string_bytes"]=I(prior.string_bytes);
    summary["own_projection_reserved_bytes"]=I(meter.memory);
    summary["own_string_reserved_bytes"]=I(meter.strings);
    summary["shared_total_reserved_bytes"]=I(prior.derived_bytes+meter.memory);
    summary["shared_total_string_reserved_bytes"]=I(prior.string_bytes+meter.strings);
}
std::size_t text_size(const Value& value) {
    const auto* text=std::get_if<std::string>(&value.data);
    return text&&text->size()<=kScalarString?text->size():0;
}
std::size_t escaped_size(const Value& value) {
    const auto* text=std::get_if<std::string>(&value.data);if(!text||text->size()>kScalarString)return 4;
    std::size_t result=2;for(const unsigned char c:*text)result+=c<32?6:c=='"'||c=='\\'?2:1;
    return result;
}
void check(const ControlView& c) {if(c.cancelled&&*c.cancelled)throw std::runtime_error("work evidence cancelled");}
using ScopeKey=std::tuple<std::size_t,I,I,I,std::string_view>;
ScopeKey key(std::size_t source,I tid,I start,I end,const Value& observation) {
    const auto& raw=get(observation,"observation_id").null()?get(observation,"id"):get(observation,"observation_id");
    const auto* text=std::get_if<std::string>(&raw.data);
    const std::string_view id=text&&text->size()<=kScalarString?std::string_view(*text):std::string_view();
    return {source,tid,start,end,id};
}
Value ref(const WorkEvidenceView::Scope& s,const WorkIdentityView& ids) {
    const auto& source=*ids.sources.at(s.source_index).descriptor;
    return Object{{"source_id",scalar(get(source,"source_id"))},{"side",scalar(get(source,"side"))},
        {"observation_id",s.observation?(get(*s.observation,"observation_id").null()?
            scalar(get(*s.observation,"id")):scalar(get(*s.observation,"observation_id"))):Value()},
        {"thread_id",s.tid},{"start_ns",s.start_ns},{"end_ns",s.end_ns}};
}
Value counters() {return Object{{"eligible",0},{"examined",0},{"not_examined",0},
    {"supported",0},{"partial",0},{"unexplained",0}};}
void increment(Value& counts,const char* name) {counts[name]=number(get(counts,name),0)+1;}
bool known_text(const Value& value) {
    const auto* text=std::get_if<std::string>(&value.data);
    return text&&!text->empty()&&text->size()<=kScalarString;
}
Value source_ref(const Value& d) {
    // This is a source locator, never a fabricated execution or clock bridge.
    return Object{{"source_id",scalar(get(d,"source_id"))},{"side",scalar(get(d,"side"))},{"status",scalar(get(d,"status"))},
        {"source_generation_ref",Value()},{"thread_incarnation_ref",Value()},
        {"physical_execution_ref",known_text(get(d,"test_case_execution_id"))&&known_text(get(d,"test_case_name"))?
            Value(Object{{"test_case_name",scalar(get(d,"test_case_name"))},{"test_case_execution_id",scalar(get(d,"test_case_execution_id"))},
                {"source_id",scalar(get(d,"source_id"))},{"identity_scope","source_local"}}):Value()},
        {"test_case_ref",scalar(get(d,"test_case_name"))},{"acquisition_ref",Value()},
        {"clock_ref",Object{{"domain","trace-local"},{"source_id",scalar(get(d,"source_id"))}}},
        {"clock_alignment_ref",Value()},
        {"object_ref",Value()},{"object_incarnation_ref",Value()},{"content_generation_ref",Value()},
        {"task_ref",Value()},{"queue_ref",Value()},{"buffer_ref",Value()},{"buffer_generation_ref",Value()},
        {"target_ref",Value()},{"consumer_ref",Value()},{"output_ref",Value()},
        {"platform_build_ref",Value()},
        {"identity_status","source_local_only"}};
}
bool audited_support(const Value& finding) {
    const auto& p=get(finding,"primary_conclusion");
    const auto& audit=get(p,"decision_audit");
    const auto& c=get(audit,"coverage");
    return get(p,"status").text()=="supported"&&number(get(p,"impact_duration_ns"),0)>0&&
        known_text(get(p,"scheduler_state"))&&known_text(get(p,"id"))&&
        yes(get(c,"complete"))&&rows(get(audit,"checked_fact_families")).size()>0&&
        rows(get(audit,"gaps")).empty();
}
Value scope_summary(const WorkEvidenceView::Scope& s,const WorkIdentityView& ids,bool limited) {
    const Value empty;const auto& finding=s.finding?*s.finding:empty;
    const auto& source=*ids.sources[s.source_index].descriptor;
    const auto& coverage=s.evidence?get(s.evidence->metadata,"coverage"):empty;
    const auto& continuation=get(finding,"continuation");
    const auto& completed=get(continuation,"completed_coverage");
    Array missing_facts,missing_relations,conflicts,paths,budget,unsupported,fact_refs;
    if(!s.evidence)missing_facts.emplace_back("scope_measurement_not_available");
    if(!yes(get(coverage,"complete"))||number(get(coverage,"unknown_ns"))!=0)
        missing_facts.emplace_back("scheduler_coverage_incomplete");
    if(!yes(get(completed,"event_families_complete")))missing_facts.emplace_back("required_fact_coverage_unproven");
    const auto& business_scope=get(finding,"scope");
    const auto& execution=get(business_scope,"test_case_execution_id").null()?
        get(source,"test_case_execution_id"):get(business_scope,"test_case_execution_id");
    const auto& case_name=get(business_scope,"test_case_name").null()?
        get(source,"test_case_name"):get(business_scope,"test_case_name");
    const bool execution_known=known_text(execution)&&known_text(case_name);
    if(!execution_known)missing_relations.emplace_back("physical_execution_identity_unknown");
    if(number(get(completed,"wakeup_frontier_count"),0)>0) {
        missing_relations.emplace_back("dependency_frontier_unresolved");budget.emplace_back("original_dependency_budget");
    }
    if(!get(finding,"dependency_diagnostic").null())missing_relations.emplace_back("dependency_investigation_incomplete");
    if(!rows(get(continuation,"quality_gaps")).empty())missing_facts.emplace_back("source_quality_gap");
    if(!rows(get(continuation,"partial_reasons")).empty())missing_relations.emplace_back("original_investigation_partial");
    if(get(continuation,"stop_reason").text()=="budget_exhausted")budget.emplace_back("original_investigation_budget");
    if(limited||s.omitted_work)budget.emplace_back("work_evidence_capacity_limited");
    if(rows(get(finding,"decision_ids")).size()>32)budget.emplace_back("diagnostic_reference_capacity_limited");
    const auto& hypotheses=rows(get(finding,"hypotheses"));
    if(hypotheses.size()>32)budget.emplace_back("hypothesis_obligations_capacity_limited");
    for(std::size_t i=0;i<std::min<std::size_t>(hypotheses.size(),32);++i) {
        const auto& hypothesis=hypotheses[i];
        if(get(hypothesis,"status").text()=="conflicting"&&conflicts.empty())conflicts.emplace_back("existing_conflicting_evidence");
        if(get(hypothesis,"reason").text()=="unsupported_rule"&&unsupported.empty())unsupported.emplace_back("existing_unsupported_rule");
    }
    const bool support=audited_support(finding);
    if(support)paths.push_back(Object{{"kind","existing_diagnostic_path"},
        {"decision_id",scalar(get(get(finding,"primary_conclusion"),"id"))}});
    for(const auto* field:{"query_coverage","resource_context","kernel_wait_context","frame_responsibility",
            "sleep_investigation","wakeup_source_graph","content_paths","presentation_validation"})
        if(!get(finding,field).null())fact_refs.emplace_back(field);
    const bool examined=s.evidence&&s.finding&&(!s.control||
        (yes(get(coverage,"complete"))&&yes(get(completed,"event_families_complete"))&&
         rows(get(continuation,"quality_gaps")).empty()&&rows(get(continuation,"partial_reasons")).empty()));
    const bool complete=examined&&support&&missing_facts.empty()&&missing_relations.empty()&&
        budget.empty()&&conflicts.empty()&&unsupported.empty();
    const char* status=complete?"supported":examined&&(support||s.work_count)?"partial":"unexplained";
    const auto& alignment=get(finding,"operation_alignment");
    const Value operation=get(alignment,"status").text()=="matched"?
        Value(Object{{"container","finding.scope"},{"observation_id",scalar(get(finding,"observation_id"))},
            {"alignment_status","matched"}}):Value();
    return Object{{"scope_ref",ref(s,ids)},{"assessment",s.control?"normal_control":"observed_problem"},
        {"operation_ref",operation},{"physical_execution_ref",execution_known&&!get(finding,"physical_execution_identity").null()?
            Value(Object{{"container","finding"},{"field","physical_execution_identity"}}):Value()},
        {"examined",examined},{"status",status},{"diagnosis_refs",identifiers(get(finding,"decision_ids"))},
        {"fact_refs",std::move(fact_refs)},
        {"responsibility_path_refs",std::move(paths)},{"missing_facts",std::move(missing_facts)},
        {"missing_relations",std::move(missing_relations)},{"unsupported_rules",std::move(unsupported)},
        {"budget_limited",std::move(budget)},{"conflicting_evidence",std::move(conflicts)},
        {"required_obligations",Array{"existing_diagnostic_support","scheduler_coverage","fact_family_coverage","required_dependency_completion"}},
        {"continuation_ref",scalar(get(continuation,"query_id"))},{"stop_reason",scalar(get(continuation,"stop_reason"))},
        {"query_profile",s.evidence?scalar(get(s.evidence->metadata,"profile")):Value()},
        {"work_segments",I(s.work_count)},{"omitted_work_segments",I(s.omitted_work)}};
}
}

WorkIdentityView::PopulationCoverage work_population_coverage(const ScopePlan& plan,
        const Value& frozen_rows,const Value& native_window_rows,const Value& source_summaries,
        const std::string& kind,const ControlView& control) {
    using Coverage=WorkIdentityView::PopulationCoverage;using Status=Coverage::Status;
    Coverage result;check(control);
    const auto* requested=std::get_if<Array>(&frozen_rows.data);
    const auto* calculated=std::get_if<Array>(&native_window_rows.data);
    if(requested&&!requested->empty()) {
        result.unit="input_window";
        if(requested->size()>kScopes||!calculated||calculated->size()>kScopes) {
            result.reason="window_enumeration_not_recorded_or_capacity_limited";return result;
        }
        // All temporary identity vectors are prepaid by this fixed bound:
        // at most three * 8192 int64 entries (192 KiB), no arbitrary objects.
        std::vector<I> input_ids,output_ids,admitted_ids;
        input_ids.reserve(requested->size());output_ids.reserve(calculated->size());
        admitted_ids.reserve(std::min(kScopes,plan.scopes.size()));
        for(const auto& row:*requested) {
            check(control);const auto id=number(get(row,"row"));
            if(id<0){result.reason="window_identity_not_recorded";return result;}
            input_ids.push_back(id);
        }
        for(const auto& row:*calculated) {
            check(control);const auto id=number(get(get(row,"window"),"row"),number(get(row,"row")));
            if(id<0){result.reason="calculated_window_identity_not_recorded";return result;}
            output_ids.push_back(id);
        }
        if(plan.scopes.size()>kScopes){result.reason="window_scope_enumeration_capacity_limited";return result;}
        for(const auto& scope:plan.scopes) {
            const auto& nested=get(scope.observation,"window");
            const auto id=number(get(nested.null()?scope.observation:nested,"row"));
            if(id>=0)admitted_ids.push_back(id);
        }
        std::sort(input_ids.begin(),input_ids.end());std::sort(output_ids.begin(),output_ids.end());
        std::sort(admitted_ids.begin(),admitted_ids.end());
        if(input_ids!=output_ids||std::adjacent_find(input_ids.begin(),input_ids.end())!=input_ids.end()) {
            result.reason="frozen_and_calculated_window_universes_differ";return result;
        }
        // A successful window status is insufficient without a real admitted
        // ScopePlan entry. Row IDs are only window IDs, never frame counts.
        I unexamined=0;for(const auto& row:*calculated) {
            const auto id=number(get(get(row,"window"),"row"),number(get(row,"row")));
            const auto status=get(row,"status").text();
            unexamined+=(kind=="startup"?status!="matched":status!="analyzed")||
                !std::binary_search(admitted_ids.begin(),admitted_ids.end(),id);
        }
        result.requested=I(input_ids.size());result.enumerated=I(output_ids.size());
        result.not_examined=unexamined;
        result.status=result.not_examined?Status::incomplete:Status::complete;
        result.reason=result.not_examined?"input_window_not_examined":"frozen_window_universe_enumerated";
        return result;
    }
    if(kind!="trace") {
        result.reason="automatic_startup_population_enumeration_not_recorded";return result;
    }
    const auto count=number(get(plan.frame_inventory,"frame_count"));
    const auto normal=number(get(plan.frame_inventory,"measured_normal_frame_count"));
    const auto anomalies=number(get(plan.frame_inventory,"observed_anomaly_frame_count"));
    const auto unknown=number(get(plan.frame_inventory,"unmeasured_frame_count"));
    if(count<=0||normal<0||anomalies<0||unknown<0) {
        result.reason="frame_population_enumeration_not_recorded";return result;
    }
    result.unit="frame_observation";result.requested=count;result.enumerated=count;
    if(normal>count||anomalies>count-normal||unknown!=count-normal-anomalies) {
        result.status=Status::incomplete;result.reason="frame_inventory_partition_inconsistent";return result;
    }
    const auto* sources=std::get_if<Array>(&source_summaries.data);
    bool available=sources&&!sources->empty();
    if(sources)for(const auto& source:*sources) {
        check(control);available&=get(source,"status").text()=="observed";
    }
    const auto* source_counts=std::get_if<Array>(&get(plan.frame_inventory,"source_counts").data);
    bool enumerated=source_counts&&sources&&source_counts->size()==sources->size();
    if(source_counts)for(const auto& source:*source_counts) {
        check(control);enumerated&=number(get(source,"frame_count"))>0&&
            number(get(source,"unmeasured_frame_count"))==0;
    }
    if(!available||!enumerated||unknown||I(plan.scopes.size())!=anomalies) {
        result.status=Status::incomplete;result.reason=!available?"incomplete_sources":
            !enumerated?"source_frame_enumeration_unproven":unknown?"unmeasured_frame_population":"anomaly_scope_universe_incomplete";return result;
    }
    result.status=Status::complete;result.not_examined=0;
    result.reason="frozen_frame_inventory_and_anomaly_scopes_agree";return result;
}

WorkEvidenceView collect_work_evidence(const ScopePlan& plan,const EvidenceSet& evidence,
        const InvestigationResults& investigation,const WorkIdentityView& identities,const ControlView& control) {
    check(control);
    if(evidence.scopes.size()!=plan.scopes.size())throw std::invalid_argument("work evidence scope alignment mismatch");
    for(const auto& source:identities.sources)
        if(!source.descriptor||!std::holds_alternative<Object>(source.descriptor->data))
            throw std::invalid_argument("work evidence source identity is unavailable");
    WorkEvidenceView out;
    out.identities.prior_reservation=identities.prior_reservation;
    if(identities.identity_table_limited) {
        out.capacity_limited=true;out.omitted_scopes=plan.scopes.size();out.derived_bytes=4096+(has_prepaid(identities.prior_reservation)?
            identities.sources.capacity()*sizeof(WorkIdentityView::Source):0);
        out.identities.unit_ref=identities.unit_ref;
        out.identities.identity_table_limited=true;
        out.identities.population_coverage=identities.population_coverage;
        out.relation_offsets.push_back(0);return out;
    }
    for(const auto* required:{"unit_identity","analysis_fingerprint","kind"})
        if(!known_text(get(identities.unit_ref,required))) {
            out.capacity_limited=true;out.omitted_scopes=plan.scopes.size();out.derived_bytes=4096+(has_prepaid(identities.prior_reservation)?
            identities.sources.capacity()*sizeof(WorkIdentityView::Source):0);
            out.identities.unit_ref=Object{{"unit_identity",scalar(get(identities.unit_ref,"unit_identity"))},
                {"analysis_fingerprint",scalar(get(identities.unit_ref,"analysis_fingerprint"))},
                {"kind",scalar(get(identities.unit_ref,"kind"))},{"identity_status","capacity_limited"}};
            out.relation_offsets.push_back(0);return out;
        }
    const auto scope_capacity=std::min(kScopes,plan.scopes.size()+std::min(kScopes,evidence.additional.size()));
    const auto work_capacity=std::min(kUnitWorks,scope_capacity*kScopeWorks);
    const auto wake_capacity=std::min(kUnitEdges-kUnitWorks,scope_capacity*(kScopeEdges-kScopeWorks));
    const auto finding_capacity=std::min(kScopes,rows(investigation.findings).size());
    // Charge all derived vector capacities and map-node upper bounds BEFORE
    // reserve/emplace. Borrowed facts/names are not duplicated or charged twice.
    out.derived_bytes=scope_capacity*sizeof(WorkEvidenceView::Scope)+
        work_capacity*(sizeof(std::size_t)+sizeof(std::uint32_t))+
        wake_capacity*sizeof(WorkEvidenceView::Relation)+(scope_capacity+1)*sizeof(std::size_t)+
        identities.sources.size()*sizeof(WorkIdentityView::Source)*3+
        finding_capacity*(sizeof(ScopeKey)+sizeof(const Value*)+64)+4096;
    const auto& prepaid=identities.prior_reservation;
    if(out.derived_bytes>kBytes/2||prepaid.derived_bytes>kBytes||prepaid.string_bytes>kStrings||
            out.derived_bytes>kBytes-prepaid.derived_bytes) {
        out.capacity_limited=true;out.omitted_scopes=plan.scopes.size();
        out.identities.unit_ref=identities.unit_ref;out.relation_offsets.push_back(0);
        out.derived_bytes=4096+(has_prepaid(identities.prior_reservation)?
            identities.sources.capacity()*sizeof(WorkIdentityView::Source):0);return out;
    }
    out.identities=identities;
    out.scopes.reserve(scope_capacity);out.call_index.reserve(work_capacity);out.scope_index.reserve(work_capacity);
    out.wakeup_sources.reserve(wake_capacity);out.relation_offsets.reserve(scope_capacity+1);
    for(const auto& source:identities.sources)
        out.unavailable_sources+=get(*source.descriptor,"status").text()!="observed";
    const auto normal=number(get(plan.frame_inventory,"measured_normal_frame_count"));
    const auto unmeasured=number(get(plan.frame_inventory,"unmeasured_frame_count"));
    out.normal_population=Object{{"eligible",normal<0?Value():Value(normal)},
        {"examined",Value()},{"unknown",unmeasured<0?Value():Value(unmeasured)},
        {"status",normal<0?"not_recorded":unmeasured!=0?"partial":"measured_population"},
        {"unit","frame_observation"}};
    if(out.unavailable_sources)out.normal_population=Object{{"eligible",Value()},{"examined",Value()},
        {"unknown",Value()},{"status","incomplete_sources"},{"unit","frame_observation"}};
    std::map<ScopeKey,const Value*> findings;
    std::size_t strings=0;
    for(const auto& finding:rows(investigation.findings)) {
        check(control);const auto& id=get(finding,"scope_identity");
        auto k=key(std::size_t(std::max<I>(0,number(get(id,"source_index"),0))),number(get(id,"thread_id")),
            number(get(id,"start_ns")),number(get(id,"end_ns")),get(id,"observation"));
        const auto bytes=std::get<4>(k).size();
        if(findings.size()>=finding_capacity||strings+bytes>kStrings-prepaid.string_bytes){out.capacity_limited=true;break;}
        strings+=bytes;findings.emplace(std::move(k),&finding);
    }
    out.relation_offsets.push_back(0);
    const auto add=[&](WorkEvidenceView::Scope scope) {
        check(control);
        if(scope.source_index>=identities.sources.size())throw std::invalid_argument("work evidence source index out of bounds");
        if(scope.end_ns<=scope.start_ns)throw std::invalid_argument("work evidence nonpositive scope");
        if(out.scopes.size()>=scope_capacity){out.capacity_limited=true;++out.omitted_scopes;return;}
        const auto found=findings.find(key(scope.source_index,scope.tid,scope.start_ns,scope.end_ns,
            scope.observation?*scope.observation:Value()));
        if(found!=findings.end())scope.finding=found->second;
        if(scope.finding) {
            const auto& original_edges=rows(get(get(*scope.finding,"wakeup_source_graph"),"edges"));
            // Reserve room for at most one contains reference per retained work.
            const auto available=std::min(kScopeEdges-kScopeWorks,kUnitEdges-kUnitWorks-out.wakeup_sources.size());
            const auto retained=std::min(original_edges.size(),available);
            for(std::size_t i=0;i<retained;++i) {
                if((i&63u)==0u)check(control);
                out.wakeup_sources.push_back({std::uint32_t(out.scopes.size()),&original_edges[i]});
            }
            if(retained<original_edges.size())out.capacity_limited=true;
        }
        scope.first_work=out.call_index.size();
        if(scope.evidence) {
            const auto& e=*scope.evidence;
            if(e.calls.size%9||e.call_states.size%6||e.source_calls.size%2||
                    e.calls.size/9!=e.call_states.size/6||e.calls.size/9!=e.source_calls.size/2||
                    (e.calls.size&&(!e.calls.data||!e.call_states.data||!e.source_calls.data)))
                throw std::invalid_argument("malformed work evidence borrowed columns");
            const auto count=e.calls.size/9;
            const auto retained=std::min({count,kScopeWorks,kUnitWorks-out.call_index.size()});
            for(std::size_t row=0;row<retained;++row) {
                if((row&63u)==0u)check(control);
                const auto* call=e.calls.data+row*9;
                if(call[1]<=call[0]||call[0]<scope.start_ns||call[1]>scope.end_ns||
                        call[5]!=e.source_calls.data[row*2+1]||call[5]<0||e.source_calls.data[row*2]<0)
                    throw std::invalid_argument("work evidence source-call identity mismatch");
                out.scope_index.push_back(std::uint32_t(out.scopes.size()));out.call_index.push_back(row);
            }
            scope.work_count=retained;scope.omitted_work=count-retained;
            if(scope.omitted_work)out.capacity_limited=true;
        }
        out.scopes.push_back(std::move(scope));
        out.relation_offsets.push_back(out.wakeup_sources.size());
    };
    for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto& s=plan.scopes[i];
        add({s.source_index,s.ordinal,s.tid,s.start_ns,s.end_ns,&s.observation,nullptr,evidence.scopes[i],0,0,0,false});
    }
    for(const auto& extra:evidence.additional) {
        const auto purpose=get(extra.request.identity,"purpose").text();
        // Existing roots are already present. Keep actual contrast/control measurements only once.
        if(purpose!="normal_control"&&purpose!="baseline_frame_reference")continue;
        const auto start=extra.request.ranges.empty()?0:extra.request.ranges.front().start_ns;
        const auto end=extra.request.ranges.empty()?0:extra.request.ranges.back().end_ns;
        add({extra.request.source_index,out.scopes.size(),extra.request.tid,start,end,&extra.request.identity,
            nullptr,extra.evidence,0,0,0,true});
    }
    check(control);return out;
}

Value project_work_evidence(const WorkEvidenceView& view,const ControlView& control) {
    return project_work_evidence(view,control,nullptr);
}
Value project_work_evidence(const WorkEvidenceView& view,const ControlView& control,
        EvidenceMemoryReservation* own_reservation) {
    if(own_reservation)*own_reservation={};
    check(control);Array sources,scopes,segments,contains,wakeups;bool limited=view.capacity_limited;
    const auto& prepaid=view.identities.prior_reservation;
    ProjectionBudget meter(prepaid);meter.memory=view.derived_bytes+16384;
    // Fixed header admission precedes all new vectors/Value trees. An exhausted
    // trusted host reservation must not fail or falsify the original analysis.
    if(!meter.fixed_header_fits())return Object{};
    const auto source_slots=std::min<std::size_t>(view.identities.sources.size(),128);
    const auto scope_slots=std::min<std::size_t>(view.scopes.size(),512);
    const auto work_slots=std::min<std::size_t>(view.call_index.size(),4096);
    const auto wake_slots=std::min<std::size_t>(view.wakeup_sources.size(),4096);
    // Reserve all outer vector storage, including the second durable copy.
    const auto slots=source_slots+scope_slots+work_slots*2+wake_slots;
    if(meter.admit(slots*sizeof(Value)*2,0)) {
        sources.reserve(source_slots);scopes.reserve(scope_slots);segments.reserve(work_slots);
        contains.reserve(work_slots);wakeups.reserve(wake_slots);
    } else {
        Value fallback=Object{{"analysis_depth_summary",Object{{"schema","analysis-depth-summary/1"},
            {"population_ref",view.identities.unit_ref},{"counts",Value()},{"complete",false},
            {"status","recorded"},{"capacity_limited",true},{"additional_queries",0}}},
            {"work_evidence_summary",Object{{"schema","work-evidence-summary/1"},
            {"population_ref",view.identities.unit_ref},{"complete",false},{"capacity_limited",true},{"additional_queries",0}}}};
        report_shared_budget(fallback["work_evidence_summary"],meter,prepaid);
        if(own_reservation)*own_reservation={meter.memory,meter.strings};return fallback;
    }
    for(const auto& source:view.identities.sources) {
        const auto& descriptor=*source.descriptor;
        const auto chars=text_size(get(descriptor,"source_id"))*3+text_size(get(descriptor,"side"))+
            text_size(get(descriptor,"status"))+text_size(get(descriptor,"test_case_name"))*2+
            text_size(get(descriptor,"test_case_execution_id"));
        if(sources.size()==source_slots||!meter.admit(8192+chars*2,2048+chars*6,chars)){limited=true;break;}
        if(!known_text(get(descriptor,"source_id")))limited=true;
        sources.push_back(source_ref(descriptor));
    }
    auto counts=counters(),controls=counters();
    using CoverageStatus=WorkIdentityView::PopulationCoverage::Status;
    const auto& population=view.identities.population_coverage;
    const bool population_proven=population.status==CoverageStatus::complete;
    bool complete=!limited&&view.unavailable_sources==0&&population_proven;
    std::size_t omitted_scopes=view.omitted_scopes;
    std::set<std::string> scope_keys;
    struct ObservationState {bool all_supported=true,any_examined=false,all_examined=true,local=false,control=false;};
    std::map<std::string,ObservationState> observations;
    bool unknown_observation=false;
    std::size_t source_scope_index=0;
    for(const auto& s:view.scopes) {
        check(control);const auto current_scope=source_scope_index++;
        const auto& descriptor=*view.identities.sources.at(s.source_index).descriptor;
        const Value absent;const auto& f=s.finding?*s.finding:absent;
        std::size_t chars=text_size(get(descriptor,"source_id"))+text_size(get(descriptor,"side"));
        if(s.observation)chars+=text_size(get(*s.observation,"observation_id"));
        chars+=text_size(get(f,"physical_execution_identity"))+text_size(get(get(f,"continuation"),"query_id"))+
            text_size(get(get(f,"primary_conclusion"),"id"))*2;
        const auto& ids=rows(get(f,"decision_ids"));
        for(std::size_t i=0;i<std::min<std::size_t>(32,ids.size());++i)chars+=text_size(ids[i]);
        const auto ref_count=std::min<std::size_t>(32,ids.size());
        if(scopes.size()==scope_slots||!meter.admit(16384+ref_count*sizeof(Value)*2+chars*2,
                4096+chars*6,chars)) {limited=true;complete=false;++omitted_scopes;continue;}
        auto row=scope_summary(s,view.identities,view.capacity_limited);row["scope_index"]=I(current_scope);
        const auto& scope_id=get(row,"scope_ref");
        const auto observation_identity=Value(Array{get(scope_id,"source_id"),get(scope_id,"side"),
            get(scope_id,"observation_id"),get(scope_id,"observation_id").null()?Value(I(s.ordinal)):Value()}).json();
        auto identity=scope_id.json();if(!scope_keys.insert(identity).second)continue;
        unknown_observation|=get(scope_id,"observation_id").null()||
            get(scope_id,"source_id").null()||get(scope_id,"side").null();
        auto& state=observations[observation_identity];
        state.control=s.control;state.all_supported&=get(row,"status").text()=="supported";
        state.any_examined|=yes(get(row,"examined"));state.all_examined&=yes(get(row,"examined"));
        state.local|=get(row,"status").text()=="supported"||get(row,"status").text()=="partial";
        if(!s.control&&get(row,"status").text()!="supported")complete=false;
        scopes.push_back(std::move(row));
    }
    for(std::size_t index=0;index<view.call_index.size();++index) {
        if((index&127u)==0u)check(control);
        const auto& scope=view.scopes.at(view.scope_index[index]);const auto& e=*scope.evidence;
        const auto row=view.call_index[index];const auto* call=e.calls.data+row*9;const auto* states=e.call_states.data+row*6;
        if(segments.size()==work_slots||!meter.admit(sizeof(Value)*40+512,512,64)) {limited=true;complete=false;break;}
        // A compact segment, not an expanded event/function tree. Row[3] is a
        // source-local call reference. No name is used as work identity.
        Value segment=Array{I(scope.source_index),scope.tid,call[5],e.source_calls.data[row*2],
            call[0],call[1],states[0],states[1],states[2],states[3],states[4],states[5],
            call[7],I(view.scope_index[index])};
        segments.push_back(std::move(segment));
        if(call[4]>0)contains.emplace_back(Array{I(scope.source_index),scope.tid,call[4]-1,call[5],
            I(view.scope_index[index]),"contains","not_a_dependency"});
    }
    if(view.relation_offsets.size()!=view.scopes.size()+1||
            view.relation_offsets.back()!=view.wakeup_sources.size())
        throw std::invalid_argument("work evidence relation offsets malformed");
    for(const auto& relation:view.wakeup_sources) {
        check(control);const auto& edge=*relation.evidence;
        if(wakeups.size()==wake_slots||!meter.admit(sizeof(Value)*20+256,320,32)) {limited=true;complete=false;break;}
        Array lines;const auto& original_lines=rows(get(edge,"source_lines"));lines.reserve(std::min<std::size_t>(2,original_lines.size()));
        for(std::size_t i=0;i<std::min<std::size_t>(2,original_lines.size());++i)
            lines.push_back(std::holds_alternative<I>(original_lines[i].data)?original_lines[i]:Value());
        Value row=Array{I(relation.scope_index),scalar(get(edge,"waker_tid")),scalar(get(edge,"wakee_tid")),
            scalar(get(edge,"start_ns")),scalar(get(edge,"end_ns")),"observed_wakeup_source",false,std::move(lines)};
        wakeups.push_back(std::move(row));
    }
    for(const auto& entry:observations) {
        const auto& state=entry.second;auto& count=state.control?controls:counts;
        increment(count,"eligible");
        if(state.any_examined) {
            increment(count,"examined");
            increment(count,state.all_supported&&state.all_examined&&!limited?"supported":state.local?"partial":"unexplained");
        } else increment(count,"not_examined");
    }
    Value lower_bounds=Object{{"eligible",unknown_observation?Value():get(counts,"eligible")},
        {"examined",unknown_observation?Value():get(counts,"examined")},
        {"supported",Value()},{"partial",Value()},{"unexplained",Value()}};
    if(!population_proven||omitted_scopes||unknown_observation||view.unavailable_sources)counts=Value();
    if(limited)for(auto& scope:scopes) {
        if(get(scope,"status").text()=="supported") {
            scope["status"]="partial";
        }
        scope["budget_limited"].items().emplace_back("work_evidence_capacity_limited");
    }
    Value depth=Object{{"schema","analysis-depth-summary/1"},{"contract_revision","u01-analysis-contract/1"},
        {"population_ref",view.identities.unit_ref},{"counts",std::move(counts)},
        {"count_lower_bounds",lower_bounds},
        {"count_unit","source_side_observation"},
        {"examined_predicate","at_least_one_required_scope_has_original_measurement_and_investigation"},
        {"fully_checked_predicate","every_required_scope_has_completed_obligations"},
        {"population_coverage",Object{{"status",population.status==CoverageStatus::complete?"complete":
            population.status==CoverageStatus::incomplete?"incomplete":"not_recorded"},
            {"unit",population.unit},{"requested",population.requested<0?Value():Value(population.requested)},
            {"enumerated",population.enumerated<0?Value():Value(population.enumerated)},
            {"not_examined",population.not_examined<0?Value():Value(population.not_examined)},{"reason",population.reason}}},
        {"normal_control_scopes",std::move(controls)},{"normal_population",view.normal_population},
        {"scope_records",std::move(scopes)},{"complete",complete},{"capacity_limited",limited},
        {"additional_queries",0},{"status","recorded"},{"omitted_scopes",I(omitted_scopes)},
        {"unavailable_sources",I(view.unavailable_sources)},
        {"unknown_observation_identity",unknown_observation}};
    Value work=Object{{"schema","work-evidence-summary/1"},{"population_ref",view.identities.unit_ref},
        {"identity_scope","unit_source_local"},{"sources",std::move(sources)},
        {"measurement_axis","original_thread_scheduler"},
        {"responsibility_accounting","use_existing_finding_frame_responsibility_do_not_add_ui_sleep_to_render_work"},
        {"segment_columns",Array{"source_index","thread_id","source_call","query_range","start_ns","end_ns",
            "running_ns","runnable_ns","sleep_ns","d_ns","io_ns","unknown_ns","work_kind_code","scope_index"}},
        {"segments",std::move(segments)},{"contains_columns",Array{"source_index","thread_id","parent_source_call","child_source_call","scope_index","kind","causal_status"}},
        {"contains",std::move(contains)},{"additional_queries",0},{"derived_bytes",I(view.derived_bytes)},
        {"wakeup_columns",Array{"scope_index","waker_tid","wakee_tid","start_ns","end_ns","relation","causal_claim","source_lines"}},
        {"wakeup_sources",std::move(wakeups)},
        {"capacity_limited",limited},{"complete",!limited&&population_proven},{"collection_complete",!limited},
        {"projection_status",limited?"supplemental_projection_partial":"bounded_projection_recorded"},
        {"source_receipt_ref",Object{{"unit_identity",scalar(get(view.identities.unit_ref,"unit_identity"))},
            {"containers",Array{"analysis.findings","analysis.scope_findings","receipt.payload"}}}},
        {"projection_reserved_bytes",I(meter.memory)},{"serialized_upper_bound_bytes",I(meter.serialized)},
        {"unknown_identity_fields",Array{"source_generation","thread_incarnation","object","object_incarnation","content_generation","task","queue","buffer_generation","target","consumer","output"}}};
    report_shared_budget(work,meter,prepaid);
    Value output=Object{{"analysis_depth_summary",std::move(depth)},{"work_evidence_summary",std::move(work)}};
    check(control);if(own_reservation)*own_reservation={meter.memory,meter.strings};return output;
}

Value reduce_work_evidence(const std::vector<WorkEvidenceSummaryRef>& references,
        const Value& frozen_population_ref,const ControlView& control,
        const EvidenceMemoryReservation& prepaid,EvidenceMemoryReservation* own_reservation) {
    if(own_reservation)*own_reservation={};
    check(control);Array units;Value counts=counters();ProjectionBudget meter(prepaid);
    meter.memory=16384+references.capacity()*sizeof(WorkEvidenceSummaryRef);
    // Caller-owned reference storage is still live even if no Value output fits.
    if(own_reservation)*own_reservation={meter.memory,meter.strings};
    if(!meter.fixed_header_fits())return Object{};
    const auto slots=std::min(kScopes,references.size());
    if(meter.admit(slots*sizeof(Value)*2,0))units.reserve(slots);
    bool complete=true;I missing=0,unknown_counts=0;
    bool limited=meter.limited||yes(get(frozen_population_ref,"reference_table_limited"));
    for(const auto& reference:references) {
        check(control);
        if(units.size()>=slots){limited=true;complete=false;break;}
        if(!reference.unit_ref)throw std::invalid_argument("work summary unit identity missing");
        if(!known_text(*reference.unit_ref)) {
            if(!meter.admit(1024,256)){limited=true;complete=false;break;}
            ++missing;complete=false;
            units.emplace_back(Object{{"status","not_recorded"},{"reason","identity_capacity_limited"},
                {"unit_ordinal",I(&reference-references.data())},{"counts",Value()}});continue;
        }
        // Existing reduction already validates seen/unit and source_unit_owner.
        // This narrow port receives those admitted unique references, not a
        // second population or deduplication subsystem.
        if(units.size()>=slots||!meter.admit(12288,2048+escaped_size(*reference.unit_ref)*2,
                text_size(*reference.unit_ref)*2)){limited=true;complete=false;break;}
        const auto id=reference.unit_ref->text();
        if(!reference.depth||reference.depth->null()) {
            ++missing;complete=false;Value row=Object{{"unit_identity",id},{"status","not_recorded"},{"counts",Value()}};
            units.push_back(std::move(row));continue;
        }
        if(get(*reference.depth,"schema").text()!="analysis-depth-summary/1"||
                !reference.work||get(*reference.work,"schema").text()!="work-evidence-summary/1")
            throw std::invalid_argument("unsupported work evidence summary schema");
        const auto& depth=*reference.depth;
        if(get(get(depth,"population_ref"),"unit_identity").text()!=id||
                get(get(*reference.work,"population_ref"),"unit_identity").text()!=id)
            throw std::invalid_argument("work evidence summary belongs to another unit");
        // Keep small fixed-unit summary references. Case segment arrays stay in
        // immutable case receipts and are never copied into a global mega-array.
        Value unit_counts=counters();
        if(get(depth,"counts").null()) {++unknown_counts;complete=false;unit_counts=Value();}
        else for(const auto* name:{"eligible","examined","not_examined","supported","partial","unexplained"}) {
            const I value=number(get(get(depth,"counts"),name));
            if(value<0||number(get(counts,name),0)>std::numeric_limits<I>::max()-value)
                throw std::invalid_argument("invalid work summary count");
            counts[name]=number(get(counts,name),0)+value;
            unit_counts[name]=value;
        }
        const bool terminal=yes(get(depth,"complete"));complete&=terminal;
        const auto& normal=get(depth,"normal_population");
        const auto normal_chars=text_size(get(normal,"status"))+text_size(get(normal,"unit"));
        if(!meter.admit(normal_chars*2,escaped_size(get(normal,"status"))+escaped_size(get(normal,"unit")),
                normal_chars)){limited=true;complete=false;break;}
        Value normal_counts=Object{{"eligible",scalar(get(normal,"eligible"))},{"examined",scalar(get(normal,"examined"))},
            {"unknown",scalar(get(normal,"unknown"))},{"status",scalar(get(normal,"status"))},{"unit",scalar(get(normal,"unit"))}};
        Value row=Object{{"unit_identity",id},{"status","recorded"},{"complete",terminal},
            {"counts",std::move(unit_counts)},{"normal_population",std::move(normal_counts)},
            {"summary_ref",Object{{"container","receipt.payload"},{"unit_identity",id},
                {"fields",Array{"analysis_depth_summary","work_evidence_summary"}}}}};
        units.push_back(std::move(row));
    }
    const Value lower_bounds=Object{{"eligible",get(counts,"eligible")},{"examined",get(counts,"examined")},
        {"supported",Value()},{"partial",Value()},{"unexplained",Value()}};
    const bool excluded=number(get(frozen_population_ref,"excluded_source_count"),0)>0;
    const bool absent_units=references.empty()&&number(get(frozen_population_ref,"expected_source_count"),0)>0;
    const bool unknown_population=!known_text(get(frozen_population_ref,"analysis_fingerprint"));
    if(excluded||absent_units||unknown_population)complete=false;
    if(missing||unknown_counts||limited||excluded||absent_units||unknown_population)counts=Value(); // Unknown historical coverage cannot become zero.
    Value depth=Object{{"schema","analysis-depth-summary/1"},{"population_ref",frozen_population_ref},
        {"status",missing?"partially_recorded":"recorded"},{"counts",std::move(counts)},
        {"count_lower_bounds",lower_bounds},
        {"unit_summaries",std::move(units)},{"unrecorded_units",missing},{"complete",complete},{"capacity_limited",limited},
        {"unknown_count_units",unknown_counts},
        {"unit_summaries_omitted",limited?Value():Value(0)},
        {"additional_queries",0},{"scope_records_location","immutable_unit_receipts"}};
    Value output=Object{{"analysis_depth_summary",std::move(depth)},
        {"work_evidence_summary",Object{{"schema","work-evidence-summary/1"},
            {"population_ref",frozen_population_ref},{"storage","immutable_unit_receipts"},
            {"projection_status",limited?"supplemental_projection_partial":"bounded_projection_recorded"},
            {"projection_reserved_bytes",I(meter.memory)},{"serialized_upper_bound_bytes",I(meter.serialized)},
            {"additional_queries",0},{"complete",complete}}}};
    report_shared_budget(output["work_evidence_summary"],meter,prepaid);
    if(own_reservation)*own_reservation={meter.memory,meter.strings};
    return output;
}
Value reduce_work_evidence(const std::vector<WorkEvidenceSummaryRef>& references,
        const Value& frozen_population_ref,const ControlView& control,
        const EvidenceMemoryReservation& prepaid) {
    return reduce_work_evidence(references,frozen_population_ref,control,prepaid,nullptr);
}
Value copy_without_unit_render_metadata(const Value& input) {
    if(const auto* fields=std::get_if<Object>(&input.data)) {
        Object out;
        for(const auto& field:*fields) {
            // Skip before touching the subtree: old attachments have no
            // authority to reserve a new reducer copy or global identity.
            if(field.first=="render_ui_rt_evidence"||field.first=="render_wait_chain")continue;
            out.emplace(field.first,copy_without_unit_render_metadata(field.second));
        }
        return out;
    }
    if(const auto* rows=std::get_if<Array>(&input.data)) {
        Array out;out.reserve(rows->size());
        for(const auto& row:*rows)out.push_back(copy_without_unit_render_metadata(row));
        return out;
    }
    return input;
}

}
