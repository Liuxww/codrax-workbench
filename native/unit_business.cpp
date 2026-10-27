#include "unit_business.h"
#include "unit_reduction_inputs.h"
#include "unit_json.h"
#include "unit_completion.h"
#include "unit_grouping.h"
#include "unit_frame_explanations.h"
#include "unit_oh_frame_diagnosis.h"
#include "unit_supplementary_explanations.h"
#include "trace_source_metadata.h"
#include "unit_buffer_dependencies.h"
#include "unit_optimization_advisor.h"
#include "unit_conclusion_impact.h"
#include "frequency_conclusion_impact.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <map>
#include <optional>
#include <set>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using V=Value;using O=facts::Object;using A=facts::Array;
const V& f(const V& row,const std::string& key){
    static const V missing;const auto* fields=std::get_if<O>(&row.data);
    if(!fields)return missing;const auto found=fields->find(key);return found==fields->end()?missing:found->second;
}
const A& rows(const V& value){static const A empty;const auto* result=std::get_if<A>(&value.data);return result?*result:empty;}
V fallback(const V& value,V otherwise){return value.null()?std::move(otherwise):value;}
bool truth(const V& value){const auto* flag=std::get_if<bool>(&value.data);return flag&&*flag;}
std::optional<double> number(const V& value){
    if(const auto* n=std::get_if<I>(&value.data))return double(*n);
    if(const auto* n=std::get_if<double>(&value.data);n&&std::isfinite(*n))return *n;
    return {};
}
double required_number(const V& value){const auto n=number(value);if(!n)throw std::invalid_argument("metric measurement must be finite numeric evidence");return *n;}
A strings(const std::set<std::string>& values){A result;for(const auto& value:values)result.emplace_back(value);return result;}
const std::array<const char*,6> scope_fields{{"product","platform","hardware","refresh_policy","scenario","collection_signature"}};
std::optional<A> comparable_scope(const V& value){
    A identity;for(const auto* field:scope_fields){const auto text=f(value,field).text();
        if(text.empty()||text.find_first_not_of(" \t\r\n")==std::string::npos)return {};identity.emplace_back(text);}
    return identity;
}
V stratified_rates(const V& input,const V& weights){
    struct Group{V scope;std::map<std::string,std::vector<const V*>> sides;};
    std::map<std::string,Group> groups;A unknown,excluded,eligible;I ordinal=0;
    for(const auto& row:rows(input)){
        if(!std::holds_alternative<O>(row.data))throw std::invalid_argument("stratum must be an object");
        const auto side=f(row,"side").text();if(side!="target"&&side!="baseline")throw std::invalid_argument("invalid stratum side");
        const auto identity=comparable_scope(f(row,"scope"));const auto count=number(f(row,"count")),exposure=number(f(row,"opportunities"));
        if(!identity)unknown.emplace_back(O{{"row",ordinal},{"reason","scope_incomplete"}});
        else if(!count||*count<0||!exposure||*exposure<=0)unknown.emplace_back(O{{"row",ordinal},{"reason","count_or_exposure_invalid"}});
        else{auto& group=groups[stable_identity("stratum",*identity)];O scope;
            for(std::size_t i=0;i<scope_fields.size();++i)scope[scope_fields[i]]=(*identity)[i];
            group.scope=std::move(scope);group.sides[side].push_back(&row);}
        ++ordinal;
    }
    double total=0;
    for(auto& entry:groups){const auto& key=entry.first;auto& group=entry.second;std::string reason;
        if(group.sides["target"].size()!=1||group.sides["baseline"].size()!=1)reason="missing_or_duplicate_stratum";
        else if(f(*group.sides["target"][0],"coverage_status").text()!="complete"||
                f(*group.sides["baseline"][0],"coverage_status").text()!="complete")reason="coverage_incomplete";
        if(!reason.empty()){excluded.emplace_back(O{{"stratum_id",key},{"scope",group.scope},{"reason",reason}});continue;}
        const auto& t=*group.sides["target"][0];const auto& b=*group.sides["baseline"][0];
        const auto weight=number(weights.null()?f(b,"opportunities"):f(weights,key));
        if(!weight||*weight<=0){excluded.emplace_back(O{{"stratum_id",key},{"scope",group.scope},{"reason","reference_weight_missing"}});continue;}
        eligible.emplace_back(O{{"stratum_id",key},{"scope",group.scope},{"weight",*weight},
            {"target_count",f(t,"count")},{"baseline_count",f(b,"count")},
            {"target_exposure",f(t,"opportunities")},{"baseline_exposure",f(b,"opportunities")},
            {"target_rate",required_number(f(t,"count"))/required_number(f(t,"opportunities"))},
            {"baseline_rate",required_number(f(b,"count"))/required_number(f(b,"opportunities"))}});total+=*weight;
    }
    double target=0,baseline=0;
    for(auto& row:eligible){const double weight=required_number(f(row,"weight"))/total;row["weight"]=weight;
        target+=weight*required_number(f(row,"target_rate"));baseline+=weight*required_number(f(row,"baseline_rate"));}
    const auto status=eligible.empty()?"insufficient":excluded.empty()&&unknown.empty()?"complete":"partial";
    return O{{"version","comparison-scope/1"},{"status",status},{"strata",std::move(eligible)},
        {"excluded",std::move(excluded)},{"unknown",std::move(unknown)},
        {"target_rate",total?V(target):V()},{"baseline_rate",total?V(baseline):V()},
        {"rate_difference",total?V(target-baseline):V()},{"weight_basis",weights.null()?"baseline_exposure":"declared_reference"},
        {"inference_scope","checked_strata_only"},{"causal_status","not_established"}};
}
V exposure_basis(const V& context){
    const auto& exposure=f(context,"exposure");const auto& t=f(exposure,"target");const auto& b=f(exposure,"baseline");
    if(f(t,"coverage_status").text()!="complete"||f(b,"coverage_status").text()!="complete")return {};
    for(const auto* key:{"execution_count","observation_duration_ns","opportunity_count"}){
        const auto left=number(f(t,key)),right=number(f(b,key));if(left&&right&&*left>0&&*right>0)return key;}
    return {};
}
using Definition=std::array<std::string,4>;
Definition definition(const V& metric){
    const auto kind=f(metric,"metric_kind").text();const auto detector=f(metric,"metric_definition_id").text();
    auto unit=kind=="startup"?f(f(metric,"measurement"),"unit").text():f(metric,"count_unit").text();
    if(unit.empty()&&kind!="startup")unit=detector=="present_fence_gap"?"missed_present_opportunities":"source_count";
    return {kind,detector,f(metric,"definition_revision").text(),unit};
}
A definition_rows(const std::set<Definition>& definitions){
    A result;
    for(const auto& item:definitions)result.emplace_back(A{item[0],item[1],item[2],item[3]});
    return result;
}
std::string quality_status(const V& metric){
    const auto& explicit_status=f(metric,"quality_status");if(!explicit_status.null())return explicit_status.text();
    const auto& quality=f(metric,"quality");if(std::holds_alternative<O>(quality.data))return fallback(f(quality,"status"),"unknown").text();
    return quality.null()?"unknown":quality.text();
}
V distribution(std::vector<double> values){
    if(values.empty())return O{{"samples",0},{"median",V()},{"q1",V()},{"q3",V()},{"minimum",V()},{"maximum",V()}};
    std::sort(values.begin(),values.end());const auto percentile=[&](double fraction){
        const double position=(values.size()-1)*fraction;const auto lo=std::size_t(position),hi=std::min(lo+1,values.size()-1);
        return values[lo]*(1-(position-lo))+values[hi]*(position-lo);};
    return O{{"samples",I(values.size())},{"median",percentile(.5)},{"q1",percentile(.25)},
        {"q3",percentile(.75)},{"minimum",values.front()},{"maximum",values.back()}};
}
V compact_count(double value){
    if(std::trunc(value)==value&&std::abs(value)<=9007199254740991.0)return I(value);return value;
}

// The application lens is an aggregate of extracted facts, not a second root
// decision. Keep its availability counts distinct from explanation coverage.
V application_resource_lenses(const FindingRowReader& findings){
    using Items=std::map<std::string,double>;
    struct Side {std::map<std::string,Items> values;std::map<std::string,I> available;I count=0;};
    std::map<std::string,std::map<std::string,Side>> applications;
    const std::map<std::string,std::string> units{{"compute_supply","jank frame with extracted supply"},
        {"high_load_threads","equivalent big-core ms"},{"frame_func_info","exclusive running ms"},
        {"blocking_threads","blocking contribution ms"},{"io_file","filemap event count"},{"caller","affected jank frames"}};
    const ProjectedFindingReader resources(findings,{{"metric_kind"},{"scope"},{"side"},{"hypotheses"},
        {"native_frame_work_facts","functions"},{"native_frame_work_facts","resource_context","top_running_threads"},
        {"result","functions"},{"result","resource_context","top_running_threads"}});
    for(const auto& finding:resources){
        if(f(finding,"metric_kind").text()!="jank")continue;
        std::string app;for(const auto* key:{"application","app","app_name"}){app=f(f(finding,"scope"),key).text();if(!app.empty())break;}
        if(app.empty())continue;
        auto side=f(finding,"side").text();if(side.empty())side="target";
        auto& aggregate=applications[app][side];++aggregate.count;
        std::map<std::string,Items> values;std::set<std::string> available;
        const auto& work=f(finding,"native_frame_work_facts");
        const auto& result=work.null()?f(finding,"result"):work;std::set<std::string> parents;
        for(const auto& function:rows(f(result,"functions")))if(!f(function,"parent_id").null())parents.insert(f(function,"parent_id").json());
        for(const auto& function:rows(f(result,"functions"))){
            if(parents.count(f(function,"id").json()))continue;
            const auto name=grouping::canonical_name(f(function,"name").text());
            const auto running=number(f(f(function,"states_ns"),"running")).value_or(0)/1e6;
            if(!name.empty()&&running>0){available.insert("frame_func_info");values["frame_func_info"][name]+=running;}
        }
        const auto& threads=rows(f(f(result,"resource_context"),"top_running_threads"));
        for(const auto& thread:threads){auto name=grouping::canonical_thread(f(thread,"thread_name").text());
            if(name.empty())name="线程"+std::to_string(f(thread,"thread_id").integer());
            const auto value=number(f(thread,"equivalent_running_ns"));
            if(!value)continue;
            available.insert("high_load_threads");values["high_load_threads"][name]+=*value/1e6;
        }
        for(const auto& original:rows(f(finding,"hypotheses"))){
            const auto& nested=f(f(original,"sleep_detail"),"root_cause");
            const auto& hypothesis=f(original,"mechanism").text()=="sleep_dependency"&&!nested.null()?nested:original;
            const auto supply=number(f(f(hypothesis,"supply_counterfactual"),"supply_ratio"));
            if(supply){available.insert("compute_supply");values["compute_supply"]["mean_supply"]+=*supply;}
            if(f(hypothesis,"mechanism").text()=="io_blocking"){
                const auto& detail=f(hypothesis,"io_detail");const auto name=f(detail,"file").text();
                if(!name.empty()){available.insert("io_file");values["io_file"][name]+=number(f(detail,"count")).value_or(0);
                    for(const auto& item:rows(f(detail,"other_files"))){auto file=f(item,"file").text();if(file.empty())file="未知文件";values["io_file"][file]+=number(f(item,"count")).value_or(0);}}
            }
            if(f(hypothesis,"mechanism").text()=="lock_contention"){
                const auto caller=grouping::canonical_caller(f(f(hypothesis,"wait_detail"),"caller").text());
                if(!caller.empty()){available.insert("caller");values["caller"][caller]+=1;}}
            const auto& sleep=f(original,"sleep_detail");const auto blocker=grouping::canonical_thread(f(sleep,"blocker_thread_name").text());
            if(!blocker.empty()){available.insert("blocking_threads");values["blocking_threads"][blocker]+=number(f(sleep,"contribution_ns")).value_or(0)/1e6;}
        }
        for(const auto& lens:available)++aggregate.available[lens];
        for(const auto& lens:values)for(const auto& item:lens.second)aggregate.values[lens.first][item.first]+=item.second;
    }
    A output;const auto rounded=[](double value){return std::nearbyint(value*1e4)/1e4;};
    for(auto& app:applications){auto& target=app.second["target"];auto& baseline=app.second["baseline"];std::set<std::string> lenses;
        for(auto* side:{&target,&baseline})for(const auto& lens:side->values)lenses.insert(lens.first);
        for(const auto& lens:lenses){auto tv=target.values[lens],bv=baseline.values[lens];
            if(lens=="compute_supply"){if(target.available[lens])tv={{"mean_supply",tv["mean_supply"]/target.available[lens]}};if(baseline.available[lens])bv={{"mean_supply",bv["mean_supply"]/baseline.available[lens]}};}
            std::set<std::string> names;for(const auto& item:tv)names.insert(item.first);for(const auto& item:bv)names.insert(item.first);
            std::vector<std::string> ordered(names.begin(),names.end());std::sort(ordered.begin(),ordered.end(),[&](const auto& a,const auto& b){return tv[a]!=tv[b]?tv[a]>tv[b]:a<b;});
            A comparisons,changes;for(const auto& name:ordered){const double t=rounded(tv[name]),b=rounded(bv[name]);const V delta=baseline.available[lens]?V(rounded(t-b)):V();
                V row=O{{"item",name},{"target_value",t},{"baseline_value",baseline.available[lens]?V(b):V()},{"delta",delta}};
                comparisons.push_back(row);if(!delta.null()&&number(delta).value_or(0)!=0)changes.push_back(std::move(row));}
            output.emplace_back(O{{"schema_version","difference_lens_result/0.1"},{"lens",lens},{"scope","application"},{"scope_key",A{app.first}},
                {"statistical_unit",units.at(lens)},{"target_coverage",O{{"available_count",target.available[lens]},{"total_count",target.count}}},
                {"baseline_coverage",O{{"available_count",baseline.available[lens]},{"total_count",baseline.count}}},
                {"availability",target.available[lens]?(baseline.available[lens]?"both":"target_only"):"baseline_only"},
                {"changes",std::move(changes)},{"affected_jank_count",target.count},{"counterexamples",A{}},{"conclusion",""},{"recommendation_route",""},
                {"comparison_total_count",I(comparisons.size())},{"comparison_rows",std::move(comparisons)}});
        }
    }
    return output;
}

} // namespace

std::string physical_execution_identity(const Value& source,const Value& scope) {
    const auto first=[](const V& value,std::initializer_list<const char*> keys){
        for(const auto* key:keys){const auto text=f(value,key).text();if(!text.empty())return text;}
        return std::string();
    };
    auto name=first(scope,{"test_case_name","test_case","test_scene_name"});
    if(name.empty())name=first(source,{"test_case_name","test_case","test_scene_name"});
    auto execution=first(scope,{"test_case_execution_id","execution_id","execution"});
    if(execution.empty())execution=first(source,{"test_case_execution_id","execution_id","execution"});
    const auto source_id=first(source,{"source_id"});
    const auto fallback_identity=[&](){return V(A{"physical_execution/1","source",source_id,name,execution}).json();};
    if(name.empty()||execution.empty())return fallback_identity();
    const auto& group=f(source,"acquisition_group").null()?f(source,"acquisition_ref"):f(source,"acquisition_group");
    auto dataset=first(group,{"dataset_id"});auto selection=first(group,{"selection_id"});
    // Older version receipts encode [dataset_id, JSON([selection_id,item_id])].
    // Decode only this bounded identity document, never a Trace or facts.
    if((dataset.empty()||selection.empty())&&std::holds_alternative<std::string>(group.data)&&group.text().size()<=4096) {
        try {
            const auto outer=parse_json(group.text());const auto& values=rows(outer);
            if(values.size()==2&&!values[0].text().empty()&&values[1].text().size()<=4096) {
                const auto inner=parse_json(values[1].text());const auto& item=rows(inner);
                if(item.size()==2&&!item[0].text().empty()) {dataset=values[0].text();selection=item[0].text();}
            }
        }catch(const std::exception&) { /* Opaque legacy identity: use proven directory/source only. */ }
    }
    if(!dataset.empty()&&!selection.empty())
        return V(A{"physical_execution/1","group",dataset,selection,name,execution}).json();
    auto directory=first(source,{"case_directory","data_directory"});
    if(directory.empty())directory=first(scope,{"case_directory","data_directory"});
    if(directory.empty())return fallback_identity();
    directory=std::filesystem::u8path(directory).lexically_normal().generic_u8string();
    return V(A{"physical_execution/1","directory",directory,name,execution}).json();
}

void project_native_frame_explanations(Value& analysis,const Value& manifest,const ControlView& control){
    project_native_frame_explanations(analysis,manifest,control,{});
}
void project_native_frame_explanations(Value& analysis,const Value& manifest,const ControlView& control,std::string_view workspace,bool optimization_advice){
    const auto& input=f(analysis,"findings");if(!std::holds_alternative<A>(input.data))return;
    ArrayFindingEditor findings(analysis["findings"]);
    project_native_frame_explanations(analysis,manifest,control,workspace,findings,optimization_advice);
}
void project_native_frame_explanations(Value& analysis,const Value& manifest,const ControlView& control,
        std::string_view workspace,FindingRowEditor& findings,bool optimization_advice){
    {
    // Producer populations are temporary. Release them before the final gate
    // and optimization portfolio allocate their own population-wide output.
    Value policy=f(f(manifest,"config"),"analysis_policy");if(!std::holds_alternative<O>(policy.data))policy=O{};
    policy["_constraints"]=fallback(f(f(manifest,"config"),"constraints"),O{});
    bool missing_policy=false;
    const ProjectedFindingReader policy_rows(findings,{{"constraints"},{"supplementary_policy"}});
    for(const auto& finding:policy_rows)
        if(f(finding,"constraints").null()||f(finding,"supplementary_policy").null()){missing_policy=true;break;}
    if(missing_policy)findings.transform([&](Value& finding){
        if(f(finding,"constraints").null())finding["constraints"]=policy.at("_constraints");
        if(f(finding,"supplementary_policy").null())finding["supplementary_policy"]=fallback(f(finding,"analysis_policy"),policy);
    });
    // Global cohort/reference passes remain intact. Only completed per-ID
    // producer rows spill; no complete common/work/audit population is decoded
    // alongside the findings. Legacy embedded calls retain in-memory storage.
    const bool spill=!workspace.empty();
    ReductionRowMap common(control,workspace,spill),work(control,workspace,spill),audits(control,workspace,spill);
    const auto phase=[&](const char* name){
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("native frame explanation cancelled");
        if(control.progress)control.progress->enter(name);
    };
    phase("explanation_common");
    supplementary_frame_explanations_to(findings,policy,control,
        [&](const std::string& id,Value row){common.put(id,row);},workspace);
    const auto history=effective_frame_marker_history(f(manifest,"frame_marker_history"),
        f(manifest,"frame_marker_batches"),f(f(f(analysis,"comparison_contract"),"frame_matching"),"marker_profiles"));
    phase("explanation_work");
    frame_work_explanations_to(findings,history,policy,control,
        [&](const std::string& id,Value row){work.put(id,row);},
        [&](const std::string& id,Value row){audits.put(id,row);});
    phase("explanation_merge");
    findings.transform([&](Value& finding){
        if(!frame_explanation_target(finding))return;
        const auto id=f(finding,"observation_id").text();
        Value causes=common.get(id).value_or(V(A{}));
        // Typed producer-wait intervals own this supplementary ID; retain old
        // point explanations as merged evidence without using their wall time.
        causes=merge_frame_explanations(buffer_dependency_explanations(finding,control),causes,finding,control);
        if(const auto additions=work.get(id))
            causes=merge_frame_explanations(causes,*additions,finding,control);
        auto oh=diagnose_oh_frame(finding,control);
        if(!oh.detail.null()) {
            finding["oh_frame_diagnosis"]=std::move(oh.detail);
            // Preserve every established supplementary producer's decision.
            // Existing stage IDs gain detail in the independent diagnosis;
            // only previously absent explanations append after the old order.
            std::set<std::string> existing;
            for(const auto& cause:causes.items())existing.insert(f(cause,"root_cause_id").text());
            for(auto& cause:oh.explanations.items())
                if(existing.insert(f(cause,"root_cause_id").text()).second)causes.push(std::move(cause));
        }
        project_blocking_evidence(causes,finding,control);
        const auto minimum=perfsage::unit::scoped_impact_threshold(finding);
        A admitted,rejected;
        for(auto cause:causes.items()) {
            const bool frequency_source=perfsage::analysis::frequency_source_explanation(cause);
            const auto& milliseconds=f(cause,"impact_duration_ms");
            const auto& nanoseconds=f(cause,"impact_duration_ns");
            double measured=-1;
            if(const auto* value=std::get_if<I>(&nanoseconds.data))measured=double(*value);
            else if(const auto* value=std::get_if<double>(&nanoseconds.data))measured=*value;
            else if(const auto* value=std::get_if<double>(&milliseconds.data))measured=std::round(*value*1e6);
            else if(const auto* value=std::get_if<I>(&milliseconds.data))measured=double(*value)*1e6;
            if(f(cause,"impact_kind").text()=="estimated"||f(cause,"impact_kind").text()=="upper_bound")measured=-1;
            cause["impact_threshold_ns"]=frequency_source?f(f(cause,"investigation_detail"),"minimum_impact_ns"):V(minimum);
            if(!frequency_source&&(!std::isfinite(measured)||measured<minimum)) {
                cause["impact_admission"]=measured>=0?"below_threshold":"not_quantified";
                cause["status"]="insufficient";
                rejected.push_back(std::move(cause));continue;
            }
            cause["impact_admission"]=frequency_source?"frequency_source_model":"admitted";
            cause["impact_ratio"]=measured/double(f(finding,"end_ns").integer()-f(finding,"start_ns").integer());
            if(f(cause,"scheduler_state").null()) {
                const auto& state=f(f(cause,"state_hypothesis"),"state");
                cause["scheduler_state"]=state.null()?V("unclassified"):state;
            }
            cause["rank"]=I(admitted.size()+2);
            admitted.push_back(std::move(cause));
        }
        causes=std::move(admitted);
        finding["native_frame_explanation_evidence"]=std::move(rejected);
        finding["native_frame_explanations"]=std::move(causes);
        // Final admitted explanations/updated primary verdicts take priority
        // over a provisional frame-local work observation. This changes only
        // its display authorization, never existing roots or statistics.
        if(truth(f(f(finding,"frame_local_conclusion"),"eligible"))) {
            const auto& primary=rows(f(finding,"hypotheses"));
            const bool confirmed=std::any_of(primary.begin(),primary.end(),[](const V& row){
                return f(row,"status").text()=="supported";});
            const bool specific=std::any_of(rows(f(finding,"native_frame_explanations")).begin(),
                rows(f(finding,"native_frame_explanations")).end(),[](const V& row){
                    return !perfsage::analysis::frequency_source_explanation(row)||f(row,"status").text()=="supported";
                });
            if(confirmed||specific) {
                finding["frame_local_conclusion"]["eligible"]=false;
                finding["frame_local_conclusion"]["status"]="insufficient";
                finding["frame_local_conclusion"]["reason"]="published_specific_explanation_has_priority";
            }
        }
        const auto audit=audits.get(id);
        finding["native_frame_explanation_audit"]=!audit||audit->null()?V(A{}):V(A{*audit});
    });
    }
    findings.transform([&](Value& finding){
        facts::gate_trace_finding(finding,f(f(finding,"query_coverage"),"trace_integrity"));
        grouping::project_conclusion_display(finding);
        if(!optimization_advice){
            auto& fields=std::get<O>(finding.data);
            fields.erase("native_optimization_proposals");fields.erase("native_optimization_audit");
        }
    });
    if(optimization_advice){
        project_optimization_advice(findings,control,f(manifest,"sources"));
        analysis["native_optimization_portfolio"]=optimization_portfolio(analysis,control,findings);
    } else std::get<O>(analysis.data).erase("native_optimization_portfolio");
    analysis["analysis_execution_contract"]="native-complete-unit/1";
}

Value metric_comparison_contract(const Value& metrics,const Value& context,bool has_baseline){
    std::map<std::string,A> by_kind;for(const auto& metric:rows(metrics))by_kind[f(metric,"metric_kind").text()].push_back(metric);
    if(has_baseline&&by_kind.size()>1){O children;A identities;I targets=0,baselines=0;
        for(const auto& entry:by_kind){
            V child_context=f(f(context,"by_metric_kind"),entry.first);
            if(child_context.null()){
                child_context=std::holds_alternative<O>(context.data)?context:V::object();
                std::get<O>(child_context.data).erase("by_metric_kind");
                std::map<std::string,std::set<std::string>> samples;
                for(const auto& metric:entry.second)samples[f(metric,"side").text()].insert(f(metric,"sample_id").json());
                A pairs;for(const auto& pair:rows(f(context,"matched_pairs")))
                    if(samples["target"].count(f(pair,"target_sample_id").json())&&samples["baseline"].count(f(pair,"baseline_sample_id").json()))pairs.push_back(pair);
                if(!rows(f(context,"matched_pairs")).empty()&&f(context,"method").text()=="paired"&&pairs.empty())child_context["method"]="raw_counts_only";
                child_context["matched_pairs"]=std::move(pairs);
            }
            auto child=metric_comparison_contract(entry.second,child_context,true);
            targets+=f(child,"target_records").integer();baselines+=f(child,"baseline_records").integer();
            identities.emplace_back(A{entry.first,f(child,"id")});children[entry.first]=std::move(child);
        }
        return O{{"id",stable_identity("comparison",identities)},{"method","multiple_metric_kinds"},{"reasons",A{}},
            {"target_records",targets},{"baseline_records",baselines},{"definitions",A{}},{"by_metric_kind",std::move(children)},{"context",context}};
    }
    std::set<Definition> definitions;std::map<std::string,A> sides;std::map<std::string,std::map<std::string,const V*>> samples;
    std::map<std::string,std::set<std::string>> duplicates,qualities;
    std::map<std::string,std::set<std::pair<std::string,std::string>>> snapshots;
    for(const auto& metric:rows(metrics)){
        const auto side=f(metric,"side").text();definitions.insert(definition(metric));sides[side].push_back(metric);
        snapshots[side].emplace(f(metric,"source_id").text(),f(metric,"snapshot_id").text());qualities[side].insert(quality_status(metric));
        const auto sample=f(metric,"sample_id").text();if(!sample.empty()&&!samples[side].emplace(sample,&metric).second)duplicates[side].insert(sample);
    }
    O snapshot_values,quality_values;for(const auto* side:{"target","baseline"}){A values;
        for(const auto& pair:snapshots[side])values.emplace_back(O{{"source_id",pair.first},{"snapshot_id",pair.second}});
        snapshot_values[side]=std::move(values);quality_values[side]=strings(qualities[side]);}
    const auto defs=definition_rows(definitions);const V empty_sides=O{{"target",A{}},{"baseline",A{}}};
    if(!has_baseline){A snapshot_ids;for(const auto& pair:snapshots["target"])snapshot_ids.emplace_back(A{pair.first,pair.second});
        return O{{"schema","perfsage-comparison-contract/1"},{"id",stable_identity("single-dataset",A{defs,snapshot_ids,strings(qualities["target"])})},
            {"method","single_dataset"},{"reasons",A{}},{"target_records",I(sides["target"].size())},{"baseline_records",0},
            {"definitions",defs},{"requested_universe",empty_sides},{"matched_pairs",A{}},{"excluded",empty_sides},
            {"source_snapshots",std::move(snapshot_values)},{"quality",std::move(quality_values)},
            {"exposure",O{{"target",O{}},{"baseline",O{}}}},{"exposure_basis",V()},{"conditions",O{}},{"matching_rule_version",V()},{"limitations",A{}}};
    }
    A reasons,pairs;const auto reason=[&](const char* value){
        if(std::none_of(reasons.begin(),reasons.end(),[&](const V& row){return row.text()==value;}))reasons.emplace_back(value);};
    if(definitions.size()>1)reason("metric_definition_or_unit_mismatch");
    const auto& declared=rows(f(context,"matched_pairs"));
    for(const auto& pair:declared){const auto t=samples["target"].find(f(pair,"target_sample_id").text()),b=samples["baseline"].find(f(pair,"baseline_sample_id").text());
        if(t==samples["target"].end()||b==samples["baseline"].end()){reason("declared_pair_missing_record");continue;}
        auto row=pair;row["target_metric_id"]=f(*t->second,"metric_id");row["baseline_metric_id"]=f(*b->second,"metric_id");pairs.push_back(std::move(row));}
    const auto requested=f(context,"method").text();const auto& comparable=f(f(context,"conditions"),"comparable");
    const auto basis=exposure_basis(context);std::string method;
    if(sides["baseline"].empty()){method="not_comparable";reason("baseline_missing");}
    else if(!reasons.empty())method="not_comparable";
    else if(const auto* flag=std::get_if<bool>(&comparable.data);flag&&!*flag){method="not_comparable";reason("declared_conditions_not_comparable");}
    else if(requested=="not_comparable"){method=requested;reason("declared_not_comparable");}
    else if(requested=="paired"){
        if(declared.empty()){method="not_comparable";reason("declared_pairing_empty");}
        else if(pairs.size()!=declared.size()||!duplicates["target"].empty()||!duplicates["baseline"].empty()){
            method="not_comparable";if(!duplicates["target"].empty()||!duplicates["baseline"].empty())reason("sample_identity_ambiguous");}
        else method="paired";
    }else if(requested=="stratified_normalized"){
        if(basis.null()||!truth(comparable)){method="not_comparable";reason("normalization_eligibility_missing");}else method=requested;
    }else if(requested=="raw_counts_only")method=requested;
    else{
        bool same=!samples["target"].empty()&&samples["target"].size()==samples["baseline"].size()&&duplicates["target"].empty()&&duplicates["baseline"].empty();
        for(const auto& entry:samples["target"])same&=samples["baseline"].count(entry.first)>0;
        if(same){method="paired";pairs.clear();for(const auto& entry:samples["target"])pairs.emplace_back(O{{"target_sample_id",entry.first},{"baseline_sample_id",entry.first},
            {"target_metric_id",f(*entry.second,"metric_id")},{"baseline_metric_id",f(*samples["baseline"].at(entry.first),"metric_id")}});}
        else{method="raw_counts_only";reason("trusted_pairing_unavailable");}
    }
    bool scoped=!f(context,"strata").null();for(const auto& metric:rows(metrics))scoped|=!f(metric,"comparison_scope").null();V audit;
    if(scoped){A rejected,qualified;for(const auto& pair:pairs){
        const auto left=comparable_scope(f(*samples["target"].at(f(pair,"target_sample_id").text()),"comparison_scope"));
        const auto right=comparable_scope(f(*samples["baseline"].at(f(pair,"baseline_sample_id").text()),"comparison_scope"));
        std::string why=!left||!right?"scope_incomplete":V(*left).json()==V(*right).json()?"":"scope_mismatch";
        if(why.empty())qualified.push_back(pair);else{auto row=pair;row["reason"]=why;rejected.push_back(std::move(row));}}
        if(method=="paired"&&!rejected.empty()){method="not_comparable";reason("pair_scope_not_comparable");}
        pairs=std::move(qualified);audit=O{{"rejected_pairs",std::move(rejected)}};
        if(requested=="stratified_normalized"){
            auto standardized=stratified_rates(f(context,"strata"),f(context,"stratum_weights"));
            if(f(standardized,"status").text()!="complete"){method="not_comparable";reason("stratum_eligibility_incomplete");}
            else if(by_kind.size()!=1||by_kind.begin()->first!="jank"){method="not_comparable";reason("stratified_rate_metric_not_supported");}
            else for(const auto* side:{"target","baseline"}){double count=0,exposure=0,raw=0;
                for(const auto& row:rows(f(standardized,"strata"))){count+=required_number(f(row,std::string(side)+"_count"));exposure+=required_number(f(row,std::string(side)+"_exposure"));}
                for(const auto& row:sides[side])raw+=required_number(f(row,"count"));
                const auto total=number(f(f(f(context,"exposure"),side),basis.text()));
                if(count!=raw||!total||exposure!=*total){method="not_comparable";reason("stratum_aggregate_not_reconciled");}}
            audit["standardized"]=std::move(standardized);
        }
    }
    const auto universe=fallback(f(context,"requested_universe"),empty_sides),excluded=fallback(f(context,"excluded"),empty_sides);
    A limitations;if(rows(f(universe,"target")).empty()&&rows(f(universe,"baseline")).empty())limitations.emplace_back("requested_execution_universe_unknown");
    if(basis.null())limitations.emplace_back("complete_comparable_exposure_unknown");if(comparable.null())limitations.emplace_back("environment_comparability_unknown");
    A identity{defs,method,universe,pairs,excluded,snapshot_values,quality_values,fallback(f(context,"exposure"),O{}),
        fallback(f(context,"conditions"),O{}),f(context,"matching_rule_version")};if(scoped)identity.push_back(audit);
    V result=O{{"schema","perfsage-comparison-contract/1"},{"id",stable_identity("comparison",identity)},{"method",method},{"reasons",std::move(reasons)},
        {"target_records",I(sides["target"].size())},{"baseline_records",I(sides["baseline"].size())},{"definitions",defs},
        {"requested_universe",universe},{"matched_pairs",std::move(pairs)},{"excluded",excluded},
        {"source_snapshots",std::move(snapshot_values)},{"quality",std::move(quality_values)},
        {"exposure",fallback(f(context,"exposure"),O{{"target",O{}},{"baseline",O{}}})},{"exposure_basis",basis},
        {"conditions",fallback(f(context,"conditions"),O{})},{"matching_rule_version",f(context,"matching_rule_version")},{"limitations",std::move(limitations)}};
    if(scoped)result["scope_audit"]=std::move(audit);return result;
}

Value metric_ledgers(const Value& metrics,const Value& contract,const Value& findings){
    return metric_ledgers(metrics,contract,ArrayFindingReader(findings));
}
Value metric_ledgers(const Value& metrics,const Value& contract,const FindingRowReader& findings){
    std::map<std::string,A> kinds;std::map<std::string,const V*> by_metric;
    for(const auto& metric:rows(metrics)){kinds[f(metric,"metric_kind").text()].push_back(metric);by_metric[f(metric,"metric_id").text()]=&metric;}
    O by_kind,normalized_by_kind,transition_by_kind;V normalized;V overall=O{{"status","multiple_metric_kinds"},{"kinds",A{}}};
    for(const auto& entry:kinds){std::vector<double> target,baseline;std::set<std::string> units;bool fence=false;
        for(const auto& metric:entry.second){const auto side=f(metric,"side").text();
            const auto value=entry.first=="startup"?f(f(metric,"measurement"),"value"):f(metric,"count");
            (side=="target"?target:baseline).push_back(required_number(value));
            if(entry.first=="startup")units.insert(f(f(metric,"measurement"),"unit").text());fence|=f(metric,"metric_definition_id").text()=="present_fence_gap";}
        const auto td=distribution(target),bd=distribution(baseline);double ts=0,bs=0;for(const auto value:target)ts+=value;for(const auto value:baseline)bs+=value;
        const bool startup=entry.first=="startup";const auto unit=startup?(units.size()==1?*units.begin():"mixed"):fence?"missed_present_opportunities":"source_count";
        const auto t=startup?f(td,"median"):compact_count(ts),b=startup?f(bd,"median"):compact_count(bs);
        by_kind[entry.first]=O{{"target",t},{"baseline",b},{"delta",!t.null()&&!b.null()&&unit!="mixed"&&(!baseline.empty()||startup)?compact_count(required_number(t)-required_number(b)):V()},
            {"unit",unit},{"statistic",startup?"median":"sum"},{"target_samples",I(target.size())},{"baseline_samples",I(baseline.size())},
            {"target_distribution",td},{"baseline_distribution",bd}};
    }
    if(kinds.size()==1){overall=by_kind.begin()->second;if(kinds.begin()->first!="startup")for(const auto* key:{"statistic","target_samples","baseline_samples","target_distribution","baseline_distribution"})std::get<O>(overall.data).erase(key);}
    else{A names;for(const auto& entry:kinds)names.emplace_back(entry.first);overall["kinds"]=std::move(names);}
    const auto method=f(contract,"method").text();const auto& basis=f(contract,"exposure_basis");
    if(!basis.null()&&kinds.size()==1){const auto t=number(f(f(f(contract,"exposure"),"target"),basis.text())),b=number(f(f(f(contract,"exposure"),"baseline"),basis.text()));
        const auto& book=by_kind.begin()->second;const auto tv=number(f(book,"target")),bv=number(f(book,"baseline"));
        if(t&&b&&*t>0&&*b>0&&tv&&bv)normalized=O{{"basis",basis},{"target",*tv/ *t},{"baseline",*bv/ *b},{"delta",*tv/ *t-*bv/ *b},{"eligible",method=="stratified_normalized"}};}
    const auto& standardized=f(f(contract,"scope_audit"),"standardized");if(!standardized.null())normalized=O{{"basis",basis},
        {"target",f(standardized,"target_rate")},{"baseline",f(standardized,"baseline_rate")},{"delta",f(standardized,"rate_difference")},
        {"eligible",method=="stratified_normalized"},{"weight_basis",f(standardized,"weight_basis")},{"strata",f(standardized,"strata")},{"inference_scope",f(standardized,"inference_scope")}};
    if(method=="multiple_metric_kinds")for(const auto& entry:kinds){const auto child=metric_ledgers(entry.second,f(f(contract,"by_metric_kind"),entry.first),A{});
        if(!f(child,"normalized").null())normalized_by_kind[entry.first]=f(child,"normalized");transition_by_kind[entry.first]=f(child,"transitions");}
    V transitions=O{{"status","unavailable"},{"W",A{}},{"I",A{}},{"P",A{}},{"N",A{}},{"unmatched",A{}}};
    std::map<std::pair<std::string,std::string>,std::string> category;std::set<std::string> worsened,supported_worsened;
    if(method=="paired"&&kinds.size()==1){transitions["status"]="observed";std::set<std::string> paired;double positive=0,negative=0;
        for(const auto& pair:rows(f(contract,"matched_pairs"))){const auto ti=f(pair,"target_metric_id").text(),bi=f(pair,"baseline_metric_id").text();
            if(!by_metric.count(ti)||!by_metric.count(bi)){transitions["unmatched"].push(O{{"target_sample_id",f(pair,"target_sample_id")},{"baseline_sample_id",f(pair,"baseline_sample_id")}});continue;}
            const auto& t=*by_metric.at(ti);const auto& b=*by_metric.at(bi);const bool startup=f(t,"metric_kind").text()=="startup";
            const auto tv=startup?f(f(t,"measurement"),"value"):f(t,"count"),bv=startup?f(f(b,"measurement"),"value"):f(b,"count");
            const auto a=required_number(tv),z=required_number(bv);const auto bucket=a>z?"W":a<z?"I":a!=0?"P":"N";
            const double p=std::max(a-z,0.0),n=std::max(z-a,0.0);positive+=p;negative+=n;
            transitions[bucket].push(O{{"identity",O{{"target_sample_id",f(pair,"target_sample_id")},{"baseline_sample_id",f(pair,"baseline_sample_id")}}},
                {"target_metric_id",ti},{"baseline_metric_id",bi},{"target",tv},{"baseline",bv},{"positive",compact_count(p)},{"negative",compact_count(n)}});
            paired.insert(ti);paired.insert(bi);category[{"target",ti}]=bucket;category[{"baseline",bi}]=bucket;if(std::string(bucket)=="W")worsened.insert(ti);
        }
        for(const auto& metric:rows(metrics))if(!paired.count(f(metric,"metric_id").text()))transitions["unmatched"].push(O{{"side",f(metric,"side")},{"sample_id",f(metric,"sample_id")},{"metric_id",f(metric,"metric_id")}});
        transitions["positive_change"]=compact_count(positive);transitions["negative_change"]=compact_count(negative);
    }
    const ProjectedFindingReader ledger_rows(findings,{{"side"},{"metric_id"},{"sample_id"},{"hypotheses"},
        {"scope"},{"observation_id"},{"source_id"},{"trace_id"},{"thread_id"},{"start_ns"},{"end_ns"},{"evidence_refs"}});
    A mechanisms;for(const auto& finding:ledger_rows)for(const auto& hypothesis:rows(f(finding,"hypotheses"))){
        if(f(hypothesis,"source").text()=="llm"||f(hypothesis,"mechanism").text()=="llm_candidate")continue;
        const auto side=f(finding,"side").text(),metric=f(finding,"metric_id").text();const auto found=category.find({side,metric});
        const auto cat=found==category.end()?"unmatched":found->second;auto status=fallback(f(hypothesis,"status"),"insufficient");
        const auto& scope=f(finding,"scope");const auto& proof=f(scope,"application_frame_link");
        const auto proof_method=f(proof,"method").text();
        if(status.text()=="supported"&&f(scope,"detector").text()=="present_fence"&&
                (!truth(f(proof,"complete"))||(proof_method!="buffer_identity"&&proof_method!="platform_frame_identity")||
                 f(proof,"observation_id").json()!=f(finding,"observation_id").json()||rows(f(proof,"evidence_refs")).empty()||
                 f(proof,"source_id").text().empty()||f(proof,"source_id").json()!=f(finding,"source_id").json()))status="insufficient";
        O interval;for(const auto* key:{"source_id","trace_id","thread_id","start_ns","end_ns"})interval[key]=f(finding,key);
        mechanisms.emplace_back(O{{"observation_id",f(finding,"observation_id")},{"metric_id",f(finding,"metric_id")},{"sample_id",f(finding,"sample_id")},
            {"side",side},{"transition_category",cat},{"mechanism",fallback(f(hypothesis,"mechanism"),"unknown")},{"status",status},
            {"interval",std::move(interval)},{"evidence_refs",fallback(f(finding,"evidence_refs"),A{})}});
        if(side=="target"&&cat=="W"&&status.text()=="supported")supported_worsened.insert(metric);
    }
    return O{{"overall",overall},{"by_metric_kind",std::move(by_kind)},{"normalized",normalized},
        {"normalized_by_metric_kind",std::move(normalized_by_kind)},{"transitions",transitions},{"transitions_by_metric_kind",std::move(transition_by_kind)},
        {"mechanisms",std::move(mechanisms)},{"mechanism_coverage_on_worsened",O{{"status",worsened.empty()?"not_applicable":"observed"},
            {"evidence_level","supported"},{"numerator",I(supported_worsened.size())},{"denominator",I(worsened.size())},
            {"ratio",worsened.empty()?V():V(double(supported_worsened.size())/worsened.size())}}}};
}

Value model_population(const Value& sources,const Value& metrics){
    A targets,unmeasured;double total=0;
    for(const auto& source:rows(sources))if(f(source,"side").text()=="target"){
        const auto id=f(source,"source_id").text();targets.emplace_back(A{id,fallback(f(source,"sha256"),"")});
        const auto& skipped=f(source,"analysis_skipped");
        const bool invalid_skip=!skipped.null()&&!(std::holds_alternative<bool>(skipped.data)&&!truth(skipped))&&skipped.text()!="target_no_jank";
        if(f(source,"status").text()!="observed"||f(source,"target_detection_status").text()=="unconfirmed"||invalid_skip)
            unmeasured.emplace_back(id);
    }
    for(const auto& metric:rows(metrics))if(f(metric,"side").text()=="target"&&f(metric,"metric_kind").text()=="jank")
        total+=f(metric,"count").null()?0:required_number(f(metric,"count"));
    return O{{"schema","codrax-investigation-population/1"},{"basis","selected_target_jank_metrics"},
        {"target_jank",total},{"complete",!targets.empty()&&unmeasured.empty()},
        {"target_sources",std::move(targets)},{"unmeasured_source_ids",std::move(unmeasured)}};
}

static void project_external_tool_summary_rows(Value& analysis,const Value& config,const FindingRowReader& findings){
    V codrax=O{{"enabled",truth(f(f(config,"codrax"),"enabled"))},{"eligible",0},{"submitted",0},
        {"succeeded",0},{"supported",0},{"candidate",0},{"unknown",0},{"failed",0},
        {"cache_hits",0},{"deferred",0},{"results",A{}},{"ineligible_reasons",O{}}};
    std::map<std::string,V> conversions;
    const ProjectedFindingReader tool_rows(findings,{{"codrax_eligibility"},{"codrax"},{"source_id"},
        {"kernel_wait_context","io_requests"}});
    for(const auto& finding:tool_rows){
        if(truth(codrax.at("enabled"))&&!f(finding,"codrax_eligibility").null()){
            const auto& eligibility=f(finding,"codrax_eligibility");
            if(truth(f(eligibility,"eligible")))codrax["eligible"]=codrax.at("eligible").integer()+1;
            else {const auto reason=f(eligibility,"reason").text();
                codrax["ineligible_reasons"][reason]=f(codrax.at("ineligible_reasons"),reason).integer()+1;}
        }
        const auto& audit=f(finding,"codrax");
        if(!audit.null()){
            codrax["submitted"]=codrax.at("submitted").integer()+1;
            const bool ok=f(audit,"status").text()=="succeeded";
            codrax[ok?"succeeded":"failed"]=codrax.at(ok?"succeeded":"failed").integer()+1;
            if(ok){const bool explained=f(f(audit,"result"),"status").text()=="explained";
                codrax[explained?"candidate":"unknown"]=codrax.at(explained?"candidate":"unknown").integer()+1;}
            codrax["results"].push(audit);
        }
        for(const auto& request:rows(f(f(finding,"kernel_wait_context"),"io_requests"))){
            const auto& conversion=f(request,"conversion");
            const V identity=A{f(finding,"source_id"),f(request,"dev"),f(request,"ino_text"),f(request,"ino")};
            conversions[identity.json()]=conversion;
        }
    }
    codrax["deferred"]=std::max<I>(0,codrax.at("eligible").integer()-codrax.at("submitted").integer());
    analysis["codrax"]=std::move(codrax);
    analysis["llm"]=O{{"enabled",truth(f(f(config,"llm"),"enabled"))},{"eligible",0},{"submitted",0},{"answered",0},{"unresolved",0}};
    V io=O{{"enabled",truth(f(f(config,"io_conversion"),"enabled"))},{"requested",I(conversions.size())},
        {"mapped",0},{"unresolved",0},{"ambiguous",0},{"failed",0},{"cache_hit",false},{"status","disabled"}};
    if(truth(io.at("enabled"))){
        for(const auto& entry:conversions){auto status=f(entry.second,"status").text();
            if(status!="mapped"&&status!="ambiguous"&&status!="failed")status="unresolved";
            io[status]=io.at(status).integer()+1;}
        io["status"]=conversions.empty()?"not_applicable":io.at("mapped").integer()==I(conversions.size())?"succeeded":"partial";
        // Optional file-name enrichment does not change analysis completion.
        // Keep incomplete conversion counts/status in the IO summary below.
    } else if(conversions.empty())io["status"]="not_applicable";
    analysis["io_conversion"]=std::move(io);
}

void project_business_result(Value& analysis,const Value& manifest){
    project_business_result(analysis,manifest,ArrayFindingReader(f(analysis,"findings")));
}
void project_external_tool_summary(Value& analysis,const Value& config){
    project_external_tool_summary_rows(analysis,config,ArrayFindingReader(f(analysis,"findings")));
}
void project_business_result(Value& analysis,const Value& manifest,const FindingRowReader& findings){
    const auto& config=f(manifest,"config");const auto& metrics=f(analysis,"metrics");
    analysis["application_resource_lenses"]=application_resource_lenses(findings);
    analysis["analysis_execution_contract"]="native-complete-unit/1";
    // Adapt location-resolution receipts to the existing per-metric public
    // envelope. Frame association stays separate from locating an explicit
    // thread/window; finding no frame must not discard a valid query range.
    if(std::any_of(rows(f(analysis,"metric_associations")).begin(),rows(f(analysis,"metric_associations")).end(),
            [](const V& row){return !f(row,"metric_index").null();})) {
        A associations;
        const auto raw=rows(f(analysis,"metric_associations"));
        for(std::size_t index=0;index<rows(metrics).size();++index) {
            const auto& metric=rows(metrics)[index];A locations;
            bool all_matched=true;std::set<I> resolved;
            for(const auto& receipt:raw) {
                if(f(receipt,"metric_index").integer(-1)!=I(index))continue;
                const auto location_index=f(receipt,"location_index").integer(-1);
                const auto& inputs=rows(f(metric,"locations"));
                if(location_index<0&&f(receipt,"status").text()=="native_frame_duration")continue;
                V location=location_index>=0&&std::size_t(location_index)<inputs.size()?inputs[std::size_t(location_index)]:V(O{});
                const auto status=f(receipt,"status").text();
                const bool matched=status=="matched"||status=="exact_identity_or_exact_interval"||
                    status=="native_frame_duration"||status=="range_split_by_observed_application_threads"||
                    (status=="scope_only_unassociated"&&!f(location,"thread_id").null());
                location["resolution_status"]=status;location["status"]=matched?"matched":status;
                locations.push_back(std::move(location));all_matched&=matched;
                if(matched)resolved.insert(location_index);
            }
            if(locations.empty())continue;
            all_matched&=resolved.size()==rows(f(metric,"locations")).size();
            associations.emplace_back(O{{"metric_id",f(metric,"metric_id")},{"record_id",f(metric,"record_id")},
                {"status",all_matched?"matched":"unresolved"},{"locations",std::move(locations)}});
        }
        analysis["metric_associations"]=std::move(associations);
    }
    bool baseline=false;for(const auto& source:rows(f(manifest,"sources")))baseline|=f(source,"side").text()=="baseline";
    analysis["engine"]="vnext-r5/1";analysis["report_contract"]="vnext-report/1";
    analysis["problem_aggregation_version"]="supported-mechanism-overview/1";
    analysis["analysis_mode"]=baseline?"comparison":"single_dataset";
    analysis["jank_detection"]=f(config,"jank_detection");
    project_external_tool_summary_rows(analysis,config,findings);
    I healthy=0,uncertain=0,baseline_omitted=0;
    for(const auto& source:rows(f(analysis,"sources"))){
        healthy+=f(source,"side").text()=="target"&&(f(source,"root_cause_analysis_skipped").text()=="target_no_jank"||f(source,"analysis_skipped").text()=="target_no_jank");
        uncertain+=f(source,"side").text()=="target"&&f(source,"target_detection_status").text()=="unconfirmed";
        baseline_omitted+=f(source,"side").text()=="baseline"&&!f(source,"analysis_skipped").null()&&f(source,"analysis_skipped").json()!="false";
    }
    analysis["analysis_pruning"]=O{{"version","target-demand/2"},{"target_traces_without_jank",healthy},
        {"baseline_traces_not_analyzed",baseline_omitted},{"targets_detection_unconfirmed",uncertain},
        {"baseline_statistics_scope",baseline_omitted?"admitted_target_problem_scopes":"complete"}};
    const auto constraints=fallback(f(config,"constraints"),O{});
    analysis["constraint_revision"]=O{{"id",stable_identity("constraints",constraints)},{"values",constraints},{"source","immutable_run_config"}};
    // Internal reduction uses compact rows; the established public contract is
    // an observation-to-owner map. Do not make downstream consumers infer it.
    for(const auto* family:{"impact_attribution","pattern_impact_attribution"}) {
        auto& impact=analysis[family];
        if(impact.null())continue;
        const auto* assignments=std::get_if<A>(&f(impact,"primary_assignment").data);
        if(!assignments)continue;
        O owners;
        for(const auto& assignment:*assignments) {
            const auto id=f(assignment,"observation_id").text();
            const auto owner=f(assignment,std::string(family)=="impact_attribution"?"hypothesis_id":"pattern_id").text();
            if(id.empty()||owner.empty())throw std::runtime_error("invalid primary impact assignment");
            const auto inserted=owners.emplace(id,owner);
            if(!inserted.second&&inserted.first->second.text()!=owner)
                throw std::runtime_error("conflicting primary impact assignment");
        }
        impact["primary_assignment"]=std::move(owners);
    }
    auto contract=analysis["comparison_contract"];
    if(!std::holds_alternative<O>(contract.data))contract=O{};
    const auto metric_contract=metric_comparison_contract(metrics,f(manifest,"comparison_context"),baseline);
    for(const auto& [name,value]:std::get<O>(metric_contract.data))contract[name]=value;
    analysis["comparison_contract"]=std::move(contract);
    analysis["ledgers"]=metric_ledgers(metrics,f(analysis,"comparison_contract"),findings);
    const bool legacy_unknown=truth(f(analysis,"legacy_checkpoint"))&&!rows(f(analysis,"sources")).empty()&&
        std::all_of(rows(f(analysis,"sources")).begin(),rows(f(analysis,"sources")).end(),[](const V& source){return f(source,"status").null();});
    assess_run_completion(analysis);
    // Keep execution/input accounting alongside explanation coverage. They
    // answer different questions; a parsed source is not an explained frame.
    auto& coverage=analysis["coverage"];
    if(coverage.null())coverage=O{};
    coverage["sources"]=I(rows(f(analysis,"sources")).size());
    I observed=0,invalid=0,baseline_skipped=0,failed=0,unsupported=0,budget_exhausted=0;
    for(const auto& source:rows(f(analysis,"sources"))) {
        const auto status=f(source,"status").text();
        observed+=status=="observed";invalid+=truth(f(source,"skipped_invalid"));
        const auto& skipped=f(source,"analysis_skipped");
        baseline_skipped+=f(source,"side").text()=="baseline"&&(truth(skipped)||!skipped.text().empty());
        failed+=status=="failed";unsupported+=status=="unsupported"&&!truth(f(source,"skipped_invalid"));
        budget_exhausted+=status=="budget_exhausted";
    }
    coverage["analyzed"]=observed;coverage["invalid_traces"]=invalid;
    coverage["baseline_not_analyzed"]=baseline_skipped;coverage["failed"]=failed;
    coverage["unsupported"]=unsupported;coverage["budget_exhausted"]=budget_exhausted;
    coverage["metrics"]=I(rows(metrics).size());
    I matched=0;for(const auto& association:rows(f(analysis,"metric_associations")))matched+=f(association,"status").text()=="matched";
    coverage["matched_metrics"]=matched;
    coverage["unresolved_metrics"]=I(rows(f(analysis,"metric_associations")).size())-matched;
    I unresolved_fences=0;for(const auto& row:rows(f(analysis,"present_fence_quality")))unresolved_fences+=f(row,"status").text()!="observed";
    coverage["unresolved_fence_groups"]=unresolved_fences;
    // Materialization coverage belongs to the budgeted candidate plan, never
    // to parser event/function totals. Missing receipts remain unavailable.
    const auto& fragments=f(analysis,"fragment_inventory");
    for(const auto& entry:std::array<std::pair<const char*,const char*>,5>{{
            {"fragment_candidates","candidate_fragments"},{"materialized_fragments","materialized_fragments"},
            {"omitted_fragments","summarized_only_fragments"},{"budget_omitted_fragments","omitted_planned_fragments"},
            {"omitted_anomaly_fragments","omitted_anomaly_fragments"}}})
        coverage[entry.first]=f(fragments,entry.second);
    if(f(fragments,"status").text()=="budget_exhausted") {
        if(!std::holds_alternative<A>(f(analysis,"limitations").data))analysis["limitations"]=A{};
        auto& limitations=analysis["limitations"].items();
        const std::string reason="unlabelled_fragment_materialization_budget_exhausted";
        if(std::none_of(limitations.begin(),limitations.end(),[&](const V& value){return value.text()==reason;}))
            limitations.emplace_back(reason);
    }
    // Adaptive business scope views are dimension folds. Materialization
    // coverage uses the preserved per-observation measurement rows instead.
    const auto& measured_views=f(analysis,"native_scope_measurements");
    const auto& coverage_views=std::holds_alternative<A>(measured_views.data)?measured_views:f(analysis,"scope_views");
    if(const auto* views=std::get_if<A>(&coverage_views.data)) {
        std::set<std::string> primary,baseline_refs,controls,deep;
        for(const auto& view:*views) {
            const auto id=f(view,"observation_id").text();if(id.empty())continue;
            const auto kind=f(view,"metric_kind").text();
            (kind=="jank_reference"?baseline_refs:primary).insert(id);
            if(kind=="jank_control")controls.insert(id);
            if(f(view,"analysis_depth").text()=="deep")deep.insert(id);
        }
        coverage["observations"]=I(primary.size());coverage["baseline_reference_observations"]=I(baseline_refs.size());
        coverage["normal_control_observations"]=I(controls.size());
        coverage["deep_observations"]=I(deep.size());
        coverage["shallow_only_observations"]=I(primary.size()>deep.size()?primary.size()-deep.size():0);
    }
    if(legacy_unknown&&f(analysis,"status").text()=="failed") {
        analysis["status"]="partial";
        analysis["legacy_source_availability"]="not_recorded";
    }
}
}
