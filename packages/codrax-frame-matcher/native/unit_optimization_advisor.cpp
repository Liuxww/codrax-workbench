#include "unit_optimization_advisor.h"
#include "unit_optimization_knowledge.h"
#include "unit_optimization_evidence.h"
#include "unit_json.h"
#include "hitrace_name.h"
#include "marker_semantics.h"
#include "unit_conclusion_impact.h"
#include "unit_cause_identity.h"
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
struct Diagnosis {std::string id;I amount=0,thread_id=-1;std::string scope;Array refs;Value bound_scope;};
Value dependency_scope(const Value& finding,const cause_identity::RootPath& path) {
    const auto source=at(finding,"source_id").text(),observation=at(finding,"observation_id").text();
    if(source.empty()||observation.empty()||!path.root||path.size<2)return Value();
    const Value* context=&finding;std::string context_path;
    const Value* record=nullptr;std::string record_path;
    for(std::size_t depth=0;depth+1<path.size;++depth) {
        const I tid=at(at(*path.nodes[depth],"sleep_detail"),"blocker_thread_id").integer(-1);
        if(tid<=0)return Value();
        const auto& investigation=at(*context,"sleep_investigation");
        record=&at(investigation,"top_blocker");record_path=context_path+"sleep_investigation/top_blocker";
        if(at(*record,"thread_id").integer(-1)!=tid) {
            record=nullptr;const auto& rankings=rows(at(investigation,"blocker_ranking"));
            for(std::size_t i=0;i<rankings.size();++i)if(at(rankings[i],"thread_id").integer(-1)==tid) {
                record=&rankings[i];record_path=context_path+"sleep_investigation/blocker_ranking/"+std::to_string(i);break;
            }
        }
        if(!record)return Value();context=&at(*record,"result");
        if(at(*context,"thread_id").integer(-1)!=tid)return Value();
        context_path=record_path+"/result/";
    }
    const auto& coverage=at(*context,"query_coverage");
    if(!yes(at(coverage,"complete"))||at(coverage,"unknown_ns").integer(-1)!=0||
        at(coverage,"requested_ns").integer()<=0||rows(at(*record,"intervals")).empty())return Value();
    I measured=0,last=-1;
    for(const auto& span:rows(at(*record,"intervals"))) {
        const I a=at(span,"start_ns").integer(-1),b=at(span,"end_ns").integer(-1);
        if(a<0||b<=a||a<last||b-a>9007199254740991LL-measured)return Value();
        measured+=b-a;last=b;
    }
    if(measured!=at(coverage,"requested_ns").integer(-1))return Value();
    return Object{{"schema","native-diagnosis-scope/1"},{"kind","dependency_interval_union"},
        {"source_id",source},{"observation_id",observation},{"thread_id",at(*context,"thread_id")},
        {"start_ns",at(*context,"start_ns")},{"end_ns",at(*context,"end_ns")},
        {"bounds_semantics","bounding_only_not_contiguous_query"},{"requested_ns",at(coverage,"requested_ns")},
        {"unknown_ns",I(0)},{"complete",true},{"interval_ref",record_path+"/intervals"},
        {"thread_identity_ref",context_path+"thread_identity"},{"parent_observation_ref","observation"}};
}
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
        Object ref{{"producer_thread_id",at(packet,"thread_id")},
            {"queue_id",at(link,"queue_id")},{"buffer_sequence",at(link,"buffer_sequence")},
            {"wake",at(link,"wake")},{"release",at(link,"release")},{"delay_cause_proven",false}};
        for(const auto& cycle:rows(at(at(raw,"buffer_release_facts"),"cycles")))
            if(at(cycle,"release").json()==at(link,"release").json())ref["release_facts"]=cycle;
        evidence.release_refs.emplace_back(std::move(ref));
    }
}
Evidence evidence_for(const Value& finding,const ControlView& c) {
    Evidence out;append_evidence(finding,out,c);
    for(const char* family:{"frame_components","aosp_frame_context_components"})
        for(const auto& component:rows(at(finding,family)))append_evidence(at(component,"finding"),out,c);
    return out;
}
const Value* observed(const Evidence& evidence,std::string_view name,I tid) {
    for(const auto* f:evidence.functions)if(hitrace_name(at(*f,"name").text())==name&&
        at(*f,"thread_id").integer(-1)==tid&&
        at(at(*f,"states_ns"),"running").integer()>0)return f;
    return nullptr;
}
Value marker_ref(const Value& f) {
    return Object{{"thread_id",at(f,"thread_id")},{"source_call_id",at(f,"id")},
        {"name",at(f,"name")},{"start_ns",at(f,"start_ns")},{"end_ns",at(f,"end_ns")},
        {"source_lines",at(f,"source_lines")}};
}
bool gate(const Recipe& r,const Evidence& e,I tid,Array& refs) {
    const Value* witness=nullptr;
    switch(r.gate) {
    case Gate::measured_work:return true;
    case Gate::full_invalidation:witness=observed(e,"RV FullInvalidate",tid);break;
    case Gate::same_queue_release:
        if(e.same_queue_release)for(const auto& ref:e.release_refs)
            if(at(ref,"producer_thread_id").integer(-1)==tid)refs.push_back(ref);
        return !refs.empty();
    case Gate::capture:witness=observed(e,"endCapture",tid);break;
    case Gate::forced_sync:
        // Waiting itself can have no Running. Native typed root supplies its
        // waiting witness; use a complete matching call, never another Fence.
        for(const auto* f:e.functions)if(at(*f,"thread_id").integer(-1)==tid&&
            hitrace_name(at(*f,"name").text())=="Finishing GPU work") {witness=f;break;}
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
Value proposal(const Recipe& recipe,const Diagnosis& diagnosis,const Value& finding,Array proof,const SolutionEvidence& solution) {
    const auto knowledge=std::string(optimization::knowledge_revision);
    const auto scope=diagnosis.bound_scope.null()?scope_ref(finding):diagnosis.bound_scope;
    Array identity{knowledge,at(finding,"source_id"),at(finding,"observation_id"),diagnosis.id,recipe.identity,solution.digest};
    if(!diagnosis.bound_scope.null())identity.emplace_back(Array{Value(diagnosis.thread_id),at(diagnosis.bound_scope,"interval_ref")});
    const auto id=stable_identity("repair-proposal",identity);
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
        Object{{"condition","actual_change_location"},{"status","unknown"},{"required","取得实际业务调用或设备构建映射，不将点位发射位置当缺陷位置"}},
        // These are projections of the shared resolver's final admission, not
        // another implementation of its rules. A short-circuit rejection does
        // not prove that any of the remaining conditions passed.
        Object{{"condition","trace_evidence_binding"},{"status","unknown"},{"required","optimization_evidence.source_id/trace_sha256与实际sources[].source_id/sha256绑定且无歧义"}},
        Object{{"condition","thread_lifetime_and_scope"},{"status","unknown"},{"required","scope.thread_id/incarnation/start_ns/end_ns覆盖实际诊断线程代次和半开范围"}},
        Object{{"condition","reviewed_build_mapping"},{"status","unknown"},{"required","build.components的repository/commit/mapping_evidence与采集namespace匹配已审核实现"}},
        Object{{"condition","business_completion_contract"},{"status","unknown"},{"required","intent.kind/required_outputs/evidence_ref确认本次完成义务允许实际动作"}},
        Object{{"condition","source_content"},{"status","unknown"},{"required","实际change_site或enablement_site的源码sha256/line及before代码块经共用验证器核验"}}};
    if(solution.ready)for(auto& condition:conditions)
        if(at(condition,"status").text()=="unknown")condition["status"]="verified_from_bound_external_facts";
    Value result=Object{{"schema","repair-proposal/1"},{"proposal_id",id},{"knowledge_revision",knowledge},
        {"recipe_id",recipe.identity},{"root_cause_id",diagnosis.id},{"diagnosis_refs",diagnosis.refs},
        {"diagnosis_thread_id",diagnosis.thread_id},{"root_cause_scope",diagnosis.scope},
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
        {"code_change_approved",false},{"device_source_location_verified",false},
        {"source_content_verified",false}};
    result["solution_evidence_reason"]=solution.reason;
    if(!diagnosis.bound_scope.null())result["parent_scope_ref"]=scope_ref(finding);
    result["presentation"]=Object{{"status","条件待核实"},{"note","方案条件尚未全部确认，未实施修改，也未验证优化收益。"}};
    if(solution.ready) {
        // The admitted capture adapter changes a system property in the actual
        // enablement script. Unresolved capture candidates may instead need a
        // callback code change, so only classify the bound, prepared action.
        if(std::string_view(recipe.identity)=="capture_disable"&&
           at(solution.change,"before").text()=="setprop debug.hwui.capture_skp_enabled true"&&
           at(solution.change,"after").text()=="setprop debug.hwui.capture_skp_enabled false")
            result["kind"]="configuration";
        result["research_level"]=2;result["status"]="proposed";result["readiness"]="ready_for_implementation";
        result["unresolved_gaps"]=Array{};
        result["component_locations"].items().push_back(solution.location);
        result["change_target"]=at(solution.location,"path").text()+":"+std::to_string(at(solution.location,"line").integer())+" · "+at(solution.location,"symbol").text();
        result["code_changes"]=Array{solution.change};result["solution_evidence_refs"]=solution.refs;
        result["solution_evidence_digest"]=solution.digest;
        result["before_after_behavior"]=Object{{"before",at(solution.change,"before")},{"after",at(solution.change,"after")}};
        result["source_content_verified"]=true;
        result["applicability"]="provided_build_and_run_contract";
        result["evidence_trust"]="caller_attested_build_and_run_facts_native_checked_source_content";
        result["presentation"]=Object{{"status","可实施方案"},{"note","方案依据已提供的构建与运行事实及原生核验的启用位置；未执行修改，尚未验证收益。"}};
    }
    return result;
}
void advise(Value& finding,const ControlView& c,OptimizationEvidence& external) {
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
    const I minimum=perfsage::unit::scoped_impact_threshold(finding);
    std::vector<Diagnosis> diagnoses;std::map<std::string,std::size_t> positions;Array binding_gaps;
    const auto add=[&](const Value& cause,const std::string& ref) {
        if(!eligible(cause,minimum))return;
        const auto path=cause_identity::supported_root(cause);
        const Value* admitted=&cause;Value scope;std::string actual_ref=ref;
        if(path.root&&path.size>1) {
            scope=dependency_scope(finding,path);if(scope.null()) {
                binding_gaps.emplace_back(Object{{"cause_ref",ref},{"reason","supported_dependency_scope_identity_or_coverage_unavailable"}});return;
            }
            admitted=path.root;
            if(!eligible(*admitted,0)||impact(*admitted)<=0)return;
            for(std::size_t level=1;level<path.size;++level)actual_ref+="/sleep_detail/root_cause";
        }
        const auto id=canonical(*admitted);
        if(id.empty()||id=="unknown"||id=="excluded_by_constraint"||excluded(finding,id)||perfsage_public_mechanism_role(id.c_str())==1)return;
        const I tid=scope.null()?at(*admitted,"root_cause_thread_id").integer(
                at(*admitted,"thread_id").integer(at(finding,"thread_id").integer(-1))):at(scope,"thread_id").integer(-1);
        if(tid<=0)return;
        const auto identity=id+'\0'+std::to_string(tid)+'\0'+at(scope,"interval_ref").text();
        const auto [it,inserted]=positions.emplace(identity,diagnoses.size());
        if(inserted)diagnoses.push_back(Diagnosis{id,0,-1,{}, {},Value()});
        auto& d=diagnoses[it->second];I measured=std::min(impact(cause),impact(*admitted));
        if(!scope.null())measured=std::min(measured,at(scope,"requested_ns").integer());
        if(measured>d.amount) {
            d.amount=measured;d.thread_id=tid;d.scope=at(*admitted,"root_cause_scope").text();d.bound_scope=std::move(scope);
        }
        d.refs.emplace_back(actual_ref);
    };
    add(at(finding,"primary_conclusion"),"primary_conclusion");
    for(const char* family:{"hypotheses","native_frame_explanations"}) {
        const auto& values=rows(at(finding,family));for(std::size_t i=0;i<values.size();++i) {
            poll(c);add(values[i],std::string(family)+"/"+std::to_string(i));
        }
    }
    Evidence evidence;bool evidence_ready=false;const auto catalog=optimization::reviewed_recipes();
    Array gaps=std::move(binding_gaps);std::set<std::string> covered;I rejected=0,ready=0;
    for(const auto& diagnosis:diagnoses)for(std::size_t i=0;i<catalog.size;++i) {
        poll(c);const auto& recipe=catalog.data[i];if(!includes(recipe.mechanisms,diagnosis.id))continue;
        covered.insert(diagnosis.id);Array refs;
        // Ordinary conditional recipes only reference the existing diagnosis.
        // Scan bounded calls once, lazily, only for a pattern-specific gate.
        if(recipe.gate!=Gate::measured_work&&!evidence_ready) {
            evidence=evidence_for(finding,c);evidence_ready=true;
        }
        if(!gate(recipe,evidence,diagnosis.thread_id,refs)){++rejected;gaps.emplace_back(Object{{"recipe_id",recipe.identity},
            {"root_cause_id",diagnosis.id},{"reason","pattern_specific_witness_missing"}});continue;}
        SolutionEvidence solution;
        if(!diagnosis.bound_scope.null())solution.reason="nested_dependency_scope_adapter_not_implemented";
        else solution=external.resolve(recipe.identity,finding,diagnosis.thread_id,Value(refs),c);
        if(solution.ready)++ready;
        else gaps.emplace_back(Object{{"recipe_id",recipe.identity},{"root_cause_id",diagnosis.id},{"reason",solution.reason}});
        proposals.push_back(proposal(recipe,diagnosis,finding,std::move(refs),solution));
    }
    for(const auto& diagnosis:diagnoses)if(!covered.count(diagnosis.id))
        gaps.emplace_back(Object{{"root_cause_id",diagnosis.id},{"reason","reviewed_solution_knowledge_missing"}});
    std::stable_partition(proposals.begin(),proposals.end(),[](const Value& p){return at(p,"research_level").integer()==2;});
    audit["reason"]=proposals.empty()?"no_supported_solution_candidate":"concrete_candidates_require_business_evidence";
    audit["candidate_count"]=I(proposals.size());audit["rejected_pattern_count"]=rejected;
    audit["ready_solution_count"]=ready;
    if(ready>0){audit["research_level"]=2;audit["solution_status"]="actionable_solutions_available";audit["reason"]="bound_evidence_admitted";}
    audit["gaps"]=std::move(gaps);audit["additional_queries"]=0;audit["additional_budget_consumed"]=0;
    finding["native_optimization_proposals"]=std::move(proposals);finding["native_optimization_audit"]=std::move(audit);
}
}
void project_optimization_advice(Value& findings,const ControlView& c) {
    const Value empty=Array{};project_optimization_advice(findings,c,empty);
}
void project_optimization_advice(Value& findings,const ControlView& c,const Value& sources) {
    if(!std::holds_alternative<Array>(findings.data))return;
    ArrayFindingEditor rows(findings);project_optimization_advice(rows,c,sources);
}
void project_optimization_advice(FindingRowEditor& findings,const ControlView& c,const Value& sources) {
    OptimizationEvidence external(sources);
    findings.transform([&](Value& finding){poll(c);if(std::holds_alternative<Object>(finding.data))advise(finding,c,external);});
}
Value optimization_portfolio(const Value& analysis,const ControlView& c) {
    return optimization_portfolio(analysis,c,ArrayFindingReader(at(analysis,"findings")));
}
Value optimization_portfolio(const Value& analysis,const ControlView& c,const FindingRowReader& findings) {
    struct Group {Value sample;std::set<std::pair<std::string,std::string>> observations;std::set<std::string> sources;Array refs;};
    std::map<std::string,Group> groups;std::set<std::string> seen;
    const auto add=[&](const Value& finding) {
        for(const auto& p:rows(at(finding,"native_optimization_proposals"))) {
            poll(c);const auto id=at(p,"proposal_id").text();if(id.empty()||!seen.insert(id).second)continue;
            const auto key=at(p,"recipe_id").text()+"/"+at(p,"root_cause_id").text();auto& g=groups[key];
            if(g.sample.null())g.sample=Object{{"recipe_id",at(p,"recipe_id")},{"root_cause_id",at(p,"root_cause_id")},
                {"pattern_ids",at(p,"pattern_ids")},{"title",at(p,"title")}};
            const auto observation=at(finding,"observation_id").text(),source=at(finding,"source_id").text();
            if(!observation.empty())g.observations.emplace(source,observation);
            if(!source.empty())g.sources.insert(source);
            g.refs.emplace_back(Object{{"proposal_id",id},{"scope_refs",at(p,"scope_refs")}});
        }
    };
    for(const auto& f:findings)add(f);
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
