#include "unit_optimization_advisor.h"
#include "unit_optimization_knowledge.h"
#include "unit_json.h"
#include "hitrace_name.h"
#include "marker_semantics.h"
#include "conclusion_impact.h"
#include "public_mechanisms.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>

extern "C" int perfsage_conclusion_identity(const char*,const char*,int,int,int,char*,size_t,int*);

namespace perfsage::unit {
namespace {
using facts::Object;using facts::Array;
using optimization::Recipe;using optimization::Gate;
const Value& at(const Value& value,const std::string& key) {
    static const Value empty;const auto* p=std::get_if<Object>(&value.data);
    if(!p)return empty;const auto it=p->find(key);return it==p->end()?empty:it->second;
}
const Array& rows(const Value& v) {static const Array empty;const auto* p=std::get_if<Array>(&v.data);return p?*p:empty;}
bool yes(const Value& v) {const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
void poll(const ControlView& c) {if(c.cancelled&&*c.cancelled)throw std::runtime_error("optimization advice cancelled");}
bool includes(std::string_view list,std::string_view item) {
    while(!list.empty()) {const auto end=list.find(',');if(list.substr(0,end)==item)return true;
        if(end==std::string_view::npos)break;list.remove_prefix(end+1);}
    return false;
}
Array tokens(std::string_view text) {Array out;while(!text.empty()) {const auto end=text.find(',');out.emplace_back(std::string(text.substr(0,end)));
    if(end==std::string_view::npos)break;text.remove_prefix(end+1);}return out;}
std::string canonical(const Value& cause) {
    auto raw=at(cause,"root_cause_id").text();if(raw.empty())raw=at(cause,"mechanism").text();
    if(raw.empty())return {};const auto lock=at(cause,"lock_kind").text();
    std::vector<char> buffer(raw.size()+64);int scope=0;
    if(perfsage_conclusion_identity(raw.c_str(),lock.c_str(),0,0,0,buffer.data(),buffer.size(),&scope))return {};
    return buffer.data();
}
I impact(const Value& row) {
    for(const char* key:{"impact_duration_ns","impact_ns","impact_duration_ms"}) {
        const auto& v=at(row,key);long double n=-1;
        if(const auto* p=std::get_if<I>(&v.data))n=*p;
        else if(const auto* p=std::get_if<double>(&v.data))n=*p;
        if(n<0||!std::isfinite(n))continue;
        if(std::string_view(key)=="impact_duration_ms")n=std::round(n*1000000);
        return n<=9007199254740991.L?I(n):-1;
    }return -1;
}
bool eligible(const Value& row,I minimum) {
    const auto status=at(row,"status").text(),source=at(row,"source").text();
    return (status=="supported"||(status.empty()&&at(row,"impact_admission").text()=="admitted"))&&
        source.find("llm")==std::string::npos&&source!="model"&&source!="codrax"&&
        !yes(at(row,"is_llm_candidate"))&&
        at(row,"impact_kind").text()!="estimated"&&at(row,"impact_kind").text()!="upper_bound"&&
        impact(row)>=minimum;
}
struct Diagnosis {std::string id;I amount=0;Array refs;};
struct Evidence {
    std::vector<const Value*> functions;
    bool same_queue_release=false;
    Array release_refs;
};
void append_evidence(const Value& finding,Evidence& evidence,const ControlView& c) {
    poll(c);const auto& raw=at(finding,"native_frame_work_facts");
    for(const auto& f:rows(at(raw,"functions"))) {
        poll(c);
        if(yes(at(f,"marker_complete"))&&yes(at(f,"scheduler_coverage_complete"))&&
            !yes(at(f,"is_async"))&&!non_stack_marker(at(f,"name").text(),yes(at(f,"async_marker")))&&
            at(f,"end_ns").integer() > at(f,"start_ns").integer())evidence.functions.push_back(&f);
    }
    const auto& packet=at(raw,"buffer_backpressure");
    for(const auto& e:rows(at(packet,"episodes")))for(const auto& link:rows(at(e,"release_links"))) {
        poll(c);if(!yes(at(link,"queue_identity_confirmed")))continue;
        evidence.same_queue_release=true;
        evidence.release_refs.emplace_back(Object{{"queue_id",at(link,"queue_id")},{"buffer_sequence",at(link,"buffer_sequence")},
            {"wake",at(link,"wake")},{"release",at(link,"release")},{"delay_cause_proven",false}});
    }
}
Evidence evidence_for(const Value& finding,const ControlView& c) {
    Evidence out;append_evidence(finding,out,c);
    for(const char* family:{"frame_components","aosp_frame_context_components"})
        for(const auto& component:rows(at(finding,family)))append_evidence(at(component,"finding"),out,c);
    return out;
}
const Value* observed(const Evidence& evidence,std::string_view name) {
    for(const auto* f:evidence.functions)if(hitrace_name(at(*f,"name").text())==name&&
        at(at(*f,"states_ns"),"running").integer()>0)return f;
    return nullptr;
}
Value marker_ref(const Value& f) {
    return Object{{"thread_id",at(f,"thread_id")},{"source_call_id",at(f,"id")},
        {"name",at(f,"name")},{"start_ns",at(f,"start_ns")},{"end_ns",at(f,"end_ns")},
        {"source_lines",at(f,"source_lines")}};
}
bool gate(const Recipe& r,const Evidence& e,Array& refs) {
    const Value* witness=nullptr;
    switch(r.gate) {
    case Gate::measured_work:return true;
    case Gate::full_invalidation:witness=observed(e,"RV FullInvalidate");break;
    case Gate::same_queue_release:if(e.same_queue_release){refs=e.release_refs;return true;}break;
    case Gate::capture:witness=observed(e,"endCapture");break;
    case Gate::forced_sync:
        // Waiting itself can have no Running. Native typed root supplies its
        // waiting witness; use a complete matching call, never another Fence.
        for(const auto* f:e.functions)if(hitrace_name(at(*f,"name").text())=="Finishing GPU work") {witness=f;break;}
        break;
    }
    if(witness){refs.push_back(marker_ref(*witness));return true;}return false;
}
bool platform_supported(const Value& finding) {
    auto platform=at(at(finding,"scope"),"platform").text();
    const auto& observation=at(at(finding,"scope_identity"),"observation");
    if(platform.empty())platform=at(observation,"startup_platform").text();
    if(platform.empty())platform=at(observation,"platform").text();
    if(platform.empty())platform=at(at(observation,"window"),"platform").text();
    return platform=="aosp"||platform=="android"||platform=="guest"||platform=="zhuoyitong";
}
bool excluded(const Value& finding,const std::string& id) {
    for(const auto& entry:rows(at(at(finding,"constraints"),"exclude_mechanisms")))
        if(entry.text()==id)return true;
    return false;
}
Value scope_ref(const Value& finding) {
    Object ref;for(const char* key:{"observation_id","source_id","side","metric_kind","start_ns","end_ns","thread_id","physical_execution_identity"})
        if(!at(finding,key).null())ref[key]=at(finding,key);
    Object business;for(const char* key:{"application","application_name","test_case","test_case_name","test_case_execution_id", "execution_id","operation_id","operation_index","operation_name","version"})
        if(!at(at(finding,"scope"),key).null())business[key]=at(at(finding,"scope"),key);
    ref["business_identity"]=std::move(business);return ref;
}
Value proposal(const Recipe& recipe,const Diagnosis& diagnosis,const Value& finding,Array proof) {
    const auto knowledge=std::string(optimization::knowledge_revision);
    const auto scope=scope_ref(finding);
    const auto id=stable_identity("repair-proposal",Array{knowledge,at(finding,"observation_id"),diagnosis.id,recipe.identity});
    Value location=Object{{"url",recipe.reference},{"symbol",recipe.change_target},
        {"role","upstream_reference"},{"applicability","upstream_reference_not_device_change_location"}};
    const std::string url=recipe.reference;const auto commit=url.find("/+/"),line=url.rfind('#');
    if(commit!=std::string::npos&&commit+43<url.size()) {
        location["commit"]=url.substr(commit+3,40);
        location["path"]=url.substr(commit+44,line==std::string::npos?std::string::npos:line-commit-44);
    }
    Array conditions{Object{{"condition","admitted_native_mechanism"},{"status","observed"},{"root_cause_id",diagnosis.id}},
        Object{{"condition","pattern_specific_witness"},{"status",proof.empty()?"not_required":"observed"}},
        Object{{"condition","semantic_eligibility"},{"status","unknown"},{"required",recipe.requirement}},
        Object{{"condition","exclusions_absent"},{"status","unknown"},{"required",recipe.exclusion}},
        Object{{"condition","actual_change_location"},{"status","unknown"},{"required","取得实际业务调用或设备构建映射，不将点位发射位置当缺陷位置"}}};
    // A recipe with concrete changes is useful, but unknown business conditions
    // cannot promote it to a final solution. No client supplied approval flags.
    return Object{{"schema","repair-proposal/1"},{"proposal_id",id},{"knowledge_revision",knowledge},
        {"recipe_id",recipe.identity},{"root_cause_id",diagnosis.id},{"diagnosis_refs",diagnosis.refs},
        {"scope_refs",Array{scope}},{"pattern_ids",tokens(recipe.patterns)},{"title",recipe.title},
        {"goal",recipe.goal},{"strategy",recipe.strategy},{"kind","code"},{"status","candidate"},
        {"research_level",1},{"target_research_level",2},{"readiness","conditions_required"},
        {"change_target",recipe.change_target},{"before_after_behavior",Object{{"before",recipe.before},{"after",recipe.after}}},
        {"preconditions",std::move(conditions)},{"evidence_refs",std::move(proof)},
        {"component_locations",Array{std::move(location)}},{"counterexamples",Array{recipe.exclusion}},
        {"unresolved_gaps",Array{"semantic_eligibility","exclusions_absent","actual_change_location"}},
        {"verification_plan",Array{recipe.verification}},{"risks",Array{recipe.risk}},
        {"rollback_plan","保留原实现和基线；正确性、目标延迟或资源代价恶化时撤回该项修改"},
        {"impact_basis",Object{{"observed_contribution_ns",diagnosis.amount},{"kind","measured_diagnostic_contribution"},
            {"accounting","reference_only_not_added_to_diagnosis_or_other_proposals"}}},
        {"expected_effect",Object{{"validated",false},{"estimated_gain_ns",Value()}}},
        {"code_change_approved",false},{"device_source_location_verified",false}};
}
void advise(Value& finding,const ControlView& c) {
    poll(c);Array proposals;Object audit{{"knowledge_revision",std::string(optimization::knowledge_revision)},
        {"target_research_level",2},{"research_level",1},{"solution_status","cause_explanation_only"}};
    if(!platform_supported(finding)||at(finding,"side").text()=="baseline") {
        audit["reason"]="platform_or_population_not_in_scope";
        finding["native_optimization_proposals"]=std::move(proposals);finding["native_optimization_audit"]=std::move(audit);return;
    }
    if(at(finding,"observation_id").text().empty()||at(finding,"source_id").text().empty()) {
        audit["reason"]="observation_or_source_identity_missing";
        finding["native_optimization_proposals"]=std::move(proposals);finding["native_optimization_audit"]=std::move(audit);return;
    }
    const I a=at(finding,"start_ns").integer(-1),b=at(finding,"end_ns").integer(-1);
    if(a<0||b<=a) {audit["reason"]="invalid_scope";finding["native_optimization_proposals"]=std::move(proposals);
        finding["native_optimization_audit"]=std::move(audit);return;}
    const I minimum=perfsage::conclusion_impact_threshold(a,b);
    std::vector<Diagnosis> diagnoses;std::map<std::string,std::size_t> positions;
    const auto add=[&](const Value& cause,const std::string& ref) {
        if(!eligible(cause,minimum))return;
        const auto id=canonical(cause);
        if(id.empty()||id=="unknown"||id=="excluded_by_constraint"||excluded(finding,id)||perfsage_public_mechanism_role(id.c_str())==1)return;
        const auto [it,inserted]=positions.emplace(id,diagnoses.size());
        if(inserted)diagnoses.push_back(Diagnosis{id,0,{}});
        auto& d=diagnoses[it->second];d.amount=std::max(d.amount,impact(cause));d.refs.emplace_back(ref);
    };
    add(at(finding,"primary_conclusion"),"primary_conclusion");
    for(const char* family:{"hypotheses","native_frame_explanations"}) {
        const auto& values=rows(at(finding,family));for(std::size_t i=0;i<values.size();++i) {
            poll(c);add(values[i],std::string(family)+"/"+std::to_string(i));
        }
    }
    const auto evidence=evidence_for(finding,c);const auto catalog=optimization::reviewed_recipes();
    Array gaps;std::set<std::string> covered;I rejected=0;
    for(const auto& diagnosis:diagnoses)for(std::size_t i=0;i<catalog.size;++i) {
        poll(c);const auto& recipe=catalog.data[i];if(!includes(recipe.mechanisms,diagnosis.id))continue;
        covered.insert(diagnosis.id);Array refs;
        if(!gate(recipe,evidence,refs)){++rejected;gaps.emplace_back(Object{{"recipe_id",recipe.identity},
            {"root_cause_id",diagnosis.id},{"reason","pattern_specific_witness_missing"}});continue;}
        proposals.push_back(proposal(recipe,diagnosis,finding,std::move(refs)));
    }
    for(const auto& diagnosis:diagnoses)if(!covered.count(diagnosis.id))
        gaps.emplace_back(Object{{"root_cause_id",diagnosis.id},{"reason","reviewed_solution_knowledge_missing"}});
    audit["reason"]=proposals.empty()?"no_supported_solution_candidate":"concrete_candidates_require_business_evidence";
    audit["candidate_count"]=I(proposals.size());audit["rejected_pattern_count"]=rejected;
    audit["gaps"]=std::move(gaps);audit["additional_queries"]=0;audit["additional_budget_consumed"]=0;
    finding["native_optimization_proposals"]=std::move(proposals);finding["native_optimization_audit"]=std::move(audit);
}
}
void project_optimization_advice(Value& findings,const ControlView& c) {
    if(!std::holds_alternative<Array>(findings.data))return;
    for(auto& finding:findings.items()){poll(c);if(std::holds_alternative<Object>(finding.data))advise(finding,c);}
}
Value optimization_portfolio(const Value& analysis,const ControlView& c) {
    struct Group {Value sample;std::set<std::string> observations,sources;Array refs;};
    std::map<std::string,Group> groups;std::set<std::string> seen;
    const auto add=[&](const Value& finding) {
        for(const auto& p:rows(at(finding,"native_optimization_proposals"))) {
            poll(c);const auto id=at(p,"proposal_id").text();if(id.empty()||!seen.insert(id).second)continue;
            const auto key=at(p,"recipe_id").text()+"/"+at(p,"root_cause_id").text();auto& g=groups[key];
            if(g.sample.null())g.sample=Object{{"recipe_id",at(p,"recipe_id")},{"root_cause_id",at(p,"root_cause_id")},
                {"pattern_ids",at(p,"pattern_ids")},{"title",at(p,"title")}};
            const auto observation=at(finding,"observation_id").text(),source=at(finding,"source_id").text();
            if(!observation.empty())g.observations.insert(source+"/"+observation);
            if(!source.empty())g.sources.insert(source);
            g.refs.emplace_back(Object{{"proposal_id",id},{"scope_refs",at(p,"scope_refs")}});
        }
    };
    for(const auto& f:rows(at(analysis,"findings")))add(f);
    for(const auto& window:rows(at(analysis,"window_calculations")))for(const auto& f:rows(at(window,"details")))add(f);
    for(const auto& f:rows(at(at(analysis,"startup_calculations"),"findings")))add(f);
    Array output;for(auto& entry:groups) {
        poll(c);auto row=std::move(entry.second.sample);row["observed_diagnosis_count"]=I(entry.second.observations.size());
        row["source_count"]=I(entry.second.sources.size());row["proposal_refs"]=std::move(entry.second.refs);
        row["causal_claim"]=false;row["shared_defect_proven"]=false;row["estimated_gain_ns"]=Value();
        row["accounting"]="opportunity_group_only_not_jank_population_or_gain";output.push_back(std::move(row));
    }
    return Object{{"schema","optimization-portfolio/1"},{"knowledge_revision",std::string(optimization::knowledge_revision)},
        {"groups",std::move(output)},{"cross_scope_causal_claim",false}};
}
}
