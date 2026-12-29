#include "trace_time.h"
#include "observed_scheduler.h"
#include "unit_operations_detail.h"
#include "function_load_identity.h"
#include "unit_frame_matching.h"
#include "unit_business.h"
#include "unit_investigation.h"
#include "unit_json.h"

#include <map>
#include <numeric>

namespace perfsage::unit::operation_analysis {
namespace {
const std::array<const char*,5> kStates{{"running","runnable","sleep","d","io"}};

// Only saved summaries enter this calculation. It issues no fact query and
// never upgrades a missing historical measurement to zero or a causal claim.
V historical_population(const V& input,const ControlView& control) {
    if(str(input,"schema")!="history-summary-input/1"||str(input,"snapshot_identity").empty()||
       !array(get(input,"selected_runs"))||!array(get(input,"selected_revisions"))||!array(get(input,"results")))
        throw std::invalid_argument("invalid frozen historical summary envelope");
    std::set<std::string> selected,seen_runs;
    for(const auto& run:*array(get(input,"selected_runs")))
        if(run.text().empty()||!selected.insert(run.text()).second)
            throw std::invalid_argument("invalid historical summary selection");
    struct Cohort {V dimensions;A missing,members;std::int64_t normal=0,measured=0,unknown=0;};
    std::map<std::string,Cohort> cohorts;
    A unavailable,populations;
    for(const auto& result:*array(get(input,"results"))) {
        check_cancelled(control);
        const auto run=str(result,"run_id");
        if(!selected.count(run)||!seen_runs.insert(run).second)
            throw std::invalid_argument("historical summary is outside frozen selection");
        const auto* summary=get(result,"summary");
        if(str(result,"status")!="saved"||!summary||!object(summary)) {
            unavailable.emplace_back(O{{"run_id",run},{"reason",copy(get(result,"reason"))}});continue;
        }
        if(str(*summary,"run_id")!=run||str(result,"result_revision").empty())
            throw std::invalid_argument("historical summary identity is incomplete");
        // Preserve the authoritative saved full frame denominator separately
        // from metric records. Findings are a selected investigation subset.
        populations.emplace_back(O{{"run_id",run},{"result_revision",copy(get(result,"result_revision"))},
            {"frame_population",copy(get(*summary,"frame_inventory"))},
            {"coverage",copy(get(*summary,"coverage"))}});
        const auto* metrics=array(get(*summary,"metrics"));
        if(!metrics)continue;
        std::set<std::string> ids;
        for(const auto& metric:*metrics) {
            check_cancelled(control);
            const auto kind=str(metric,"metric_kind");
            if(kind!="jank"&&kind!="startup"&&kind!="interaction_latency")continue;
            const auto id=first_string(metric,{"metric_id","record_id"});
            if(id.empty()||!ids.insert(id).second)
                throw std::invalid_argument("historical metric identity is missing or duplicated");
            const auto* scope=get(metric,"comparison_scope");
            const auto field=[&](const char* key){return copy(scope?get(*scope,key):nullptr);};
            const auto* metric_scope=get(metric,"scope");
            V refresh=copy(metric_scope?get(*metric_scope,"refresh_hz"):nullptr);
            const auto* detection=get(*summary,"jank_detection");
            if(refresh.null()&&detection)refresh=copy(get(*detection,"refresh_hz"));
            if(refresh.null()&&detection&&str(metric,"metric_definition_id")=="present_fence_gap")
                refresh=copy(get(*detection,"fence_refresh_hz"));
            // Reuse the established definition/unit projection, including its
            // legacy source_count convention; do not invent a second decoder.
            const auto definition=metric_comparison_contract(V(A{metric}),V::object(),false);
            const auto* definitions=array(get(definition,"definitions"));
            V metric_definition=definitions&&definitions->size()==1?(*definitions)[0]:V();
            const V* contract=get(*summary,"comparison_contract");
            if(const auto* children=contract?get(*contract,"by_metric_kind"):nullptr)
                if(const auto* child=get(*children,kind))contract=child;
            const auto* exposure=contract?get(*contract,"exposure"):nullptr;
            const auto* side_exposure=exposure?get(*exposure,str(metric,"side")):nullptr;
            const auto coverage=side_exposure?str(*side_exposure,"coverage_status"):std::string();
            V dimensions=O{{"hardware",field("hardware")},{"refresh_policy",field("refresh_policy")},
                {"refresh_hz",refresh},
                {"metric",metric_definition},{"side",copy(get(metric,"side"))},
                {"scope",O{{"product",field("product")},{"platform",field("platform")},
                    {"scenario",field("scenario")}}},
                {"sampling",field("collection_signature")},{"coverage",coverage.empty()?V():V(coverage)}};
            A missing;
            for(const auto* key:{"hardware","refresh_policy","collection_signature","product","platform","scenario"})
                if(!scope||str(*scope,key).find_first_not_of(" \t\r\n")==std::string::npos)missing.emplace_back(key);
            if(str(metric,"metric_definition_id").empty()||str(metric,"definition_revision").empty())missing.emplace_back("metric_definition");
            const auto rate=number(&refresh);
            if(!rate||*rate<=0)missing.emplace_back("refresh_hz");
            if(str(metric,"side")!="target"&&str(metric,"side")!="baseline")missing.emplace_back("side");
            if(kind=="startup"&&(!get(metric,"measurement")||str(*get(metric,"measurement"),"unit").empty()))missing.emplace_back("metric_unit");
            if(coverage!="complete")missing.emplace_back("coverage_complete");
            // Unknown coordinates remain per-record partial populations. Two
            // missing hardware/sampling values never create a comparable group.
            A identity{dimensions};
            if(!missing.empty()) {identity.emplace_back(run);identity.emplace_back(id);}
            const auto key=stable_identity("history-cohort",V(std::move(identity)));
            auto& cohort=cohorts[key];cohort.dimensions=std::move(dimensions);cohort.missing=std::move(missing);
            std::optional<double> value;
            if(kind=="startup") {
                const auto* measurement=get(metric,"measurement");
                if(measurement)value=number(get(*measurement,"value"));
            } else value=number(get(metric,"count"));
            if(value&&*value>=0) {++cohort.measured;if(kind=="jank"&&*value==0)++cohort.normal;}
            else ++cohort.unknown;
            cohort.members.emplace_back(O{{"run_id",run},{"result_revision",copy(get(result,"result_revision"))},
                {"metric_id",id},{"value",value&&*value>=0?V(*value):V()}});
        }
    }
    if(str(input,"status")!="not_recorded"&&seen_runs!=selected)
        throw std::invalid_argument("frozen history omitted selected run summaries");
    A rows;
    for(auto& [id,cohort]:cohorts) {
        std::sort(cohort.members.begin(),cohort.members.end(),[](const V& a,const V& b){return a.json()<b.json();});
        rows.emplace_back(O{{"cohort_id",id},{"dimensions",std::move(cohort.dimensions)},
            {"status",cohort.missing.empty()?"comparable":"partial"},{"missing",std::move(cohort.missing)},
            {"sample_count",cohort.measured+cohort.unknown},{"measured_samples",cohort.measured},
            {"normal_samples",cohort.normal},{"unknown_samples",cohort.unknown},
            {"denominator_basis","saved_metric_records_not_frame_exposure"},{"members",std::move(cohort.members)}});
    }
    return V(O{{"schema","history-comparison-detail/1"},{"snapshot_identity",copy(get(input,"snapshot_identity"))},
        {"selected_runs",copy(get(input,"selected_runs"))},{"selected_revisions",copy(get(input,"selected_revisions"))},
        {"input_status",copy(get(input,"status"))},
        {"cohorts",std::move(rows)},{"populations",std::move(populations)},{"unavailable",std::move(unavailable)},
        {"measurements",V::array()},{"opportunity_changes",V::array()},{"causal_claim",false},
        {"limitations",A{V("summary_only_no_new_causal_evidence"),V("performance_differences_require_H02")}}});
}

std::string side_of(const V& observation) {
    return observation_side(observation);
}
std::string metric_id(const V& observation) {
    const auto& payload=metric_payload(observation);
    return first_string(payload,{"metric_id","record_id"});
}
std::string metric_definition(const V& observation) {
    const auto& payload=metric_payload(observation);
    return first_string(payload,{"metric_definition_id","definition_revision"});
}
const V* scope_of(const V& observation) {
    return observation_scope(observation);
}
std::string scope_kind(const ScopeDescriptor& scope) {
    return observation_metric_kind(scope.observation,scope.purpose);
}
std::string startup_cohort_identity(const V& observation) {
    O result;
    const auto* scope=scope_of(observation);
    const auto& payload=metric_payload(observation);
    for(const auto* key:{"application_name","test_case_name","operation_name","operation_ordinal","startup_type"}) {
        if(has(payload,key))result[key]=copy(get(payload,key));
        else if(has(*scope,key))result[key]=copy(get(*scope,key));
    }
    auto stable=identity_fields(V(std::move(result)));
    if(std::get<O>(stable.data).empty())return {};
    return stable.json();
}
bool startup_boundaries_compatible(const V& target,const V& baseline,std::string& endpoint) {
    const auto& target_payload=metric_payload(target);const auto& base_payload=metric_payload(baseline);
    const auto* target_window=get(target,"window");const auto* base_window=get(baseline,"window");
    const auto* target_evidence=get(target_payload,"milestone_evidence");
    if(!target_evidence&&target_window)target_evidence=get(*target_window,"milestone_evidence");
    const auto* base_evidence=get(base_payload,"milestone_evidence");
    if(!base_evidence&&base_window)base_evidence=get(*base_window,"milestone_evidence");
    if(!target_evidence||!base_evidence||!object(target_evidence)||!object(base_evidence))return false;
    const auto target_start=str(*target_evidence,"start");
    if(target_start.empty()||target_start!=str(*base_evidence,"start"))return false;
    static const std::set<std::string> forbidden={"not_observed","startup_observation_end",
        "external_Excel_interval_end","application_QueuedBuffer_not_present_fence",
        "application_RS_transaction_not_present_fence"};
    for(const auto& row:{std::pair<const char*,const char*>{"complete_us","complete"},
                         std::pair<const char*,const char*>{"first_frame_us","first_frame"}}) {
        if((!has(target_payload,row.first)&&(!target_window||!has(*target_window,row.first)))||
           (!has(base_payload,row.first)&&(!base_window||!has(*base_window,row.first))))continue;
        const auto evidence=str(*target_evidence,row.second);
        if(evidence.empty()||evidence!=str(*base_evidence,row.second)||forbidden.count(evidence))continue;
        endpoint=row.first;return true;
    }
    return false;
}
const ScopeEvidence* evidence_for(const EvidenceSet& evidence,std::size_t index) {
    return index<evidence.scopes.size()?evidence.scopes[index].get():nullptr;
}
bool complete_measurement(const ScopeEvidence* evidence) {
    if(!evidence)return false;
    const auto* coverage=get(evidence->metadata,"coverage");
    return coverage&&observed_scheduler_scope(*coverage);
}
std::optional<std::int64_t> metric_count(const V& observation) {
    const auto& payload=metric_payload(observation);
    if(const auto count=int_at(payload,"count"))return count;
    if(const auto value=int_at(payload,"value"))return value;
    return std::nullopt;
}
V measured_states(const ScopeEvidence* evidence) {
    if(!evidence)return V();
    O result;
    for(std::size_t state=0;state<kStates.size();++state)
        result[kStates[state]]=evidence->states_ns[state];
    return V(std::move(result));
}

const std::array<const char*,8> kResourceFields{{"median_cpu_frequency","median_cpu_max_limit",
    "competing_running_ns","interrupt_ns","cpu_idle_ns","io_duration_ns",
    "blocked_callers","binder_pair_count"}};

struct ResourceView {
    const V* summary=nullptr;
    const V* coverage=nullptr;
};

ResourceView resource_view(const ScopeEvidence* evidence) {
    if(!evidence)return {};
    const auto* measurements=get(evidence->metadata,"resource_measurements");
    if(!measurements||str(*measurements,"schema")!="native-resource-measurements/1")return {};
    return {get(*measurements,"summary"),get(*measurements,"coverage")};
}

bool resource_coverage_complete(const ResourceView& view,const char* field) {
    if(!view.summary||!view.coverage)return false;
    const auto* item=get(*view.coverage,field);
    if(!item||!truthy(get(*item,"complete")))return false;
    const auto status=str(*item,"status");
    if(status.empty()||status=="unavailable"||status=="unknown"||status=="partial")return false;
    const auto requested=int_at(*item,"requested_ns");
    const auto known=int_at(*item,"known_ns");
    const auto unknown=int_at(*item,"unknown_ns");
    if(!requested||!known||!unknown||*requested<0||*known<0||*unknown<0||*unknown!=0)return false;
    if(*known>*requested||*unknown>*requested)return false;
    return *known==*requested-*unknown;
}

V numeric_value(double value,bool integral) {
    if(integral&&std::isfinite(value)&&
       value>=static_cast<double>(std::numeric_limits<std::int64_t>::min())&&
       value<=static_cast<double>(std::numeric_limits<std::int64_t>::max())&&std::trunc(value)==value)
        return V(static_cast<std::int64_t>(value));
    return std::isfinite(value)?V(value):V();
}

double median_number(std::vector<double> values) {
    if(values.empty())return 0.0;
    const auto middle=values.begin()+static_cast<std::ptrdiff_t>(values.size()/2);
    std::nth_element(values.begin(),middle,values.end());
    if(values.size()%2)return *middle;
    const auto lower=*std::max_element(values.begin(),middle);
    return lower+(static_cast<long double>(*middle)-lower)/2.0;
}

V resource_delta(const ScopeEvidence* target,const std::vector<const ScopeEvidence*>& baselines) {
    const auto target_view=resource_view(target);
    const auto field_complete=[&](const char* field) {
        if(!resource_coverage_complete(target_view,field)||baselines.empty())return false;
        return std::all_of(baselines.begin(),baselines.end(),[&](const auto* evidence) {
            return resource_coverage_complete(resource_view(evidence),field);
        });
    };
    O coverage,delta{{"target_median_cpu_frequency",V()},{"baseline_median_cpu_frequency",V()},
        {"median_cpu_frequency_delta",V()},{"target_median_cpu_max_limit",V()},
        {"baseline_median_cpu_max_limit",V()},{"median_cpu_max_limit_delta",V()},
        {"competing_running_delta_ns",V()},{"interrupt_delta_ns",V()},{"cpu_idle_delta_ns",V()},
        {"io_duration_delta_ns",V()},{"blocked_caller_delta",V()},{"binder_pair_count_delta",V()}};
    std::size_t measured_fields=0;
    for(const auto* field:kResourceFields) {
        const bool complete=field_complete(field);
        if(complete)++measured_fields;
        A baseline_coverage;
        for(const auto* evidence:baselines) {
            const auto view=resource_view(evidence);
            baseline_coverage.emplace_back(copy(view.coverage?get(*view.coverage,field):nullptr));
        }
        const auto target_coverage=copy(target_view.coverage?get(*target_view.coverage,field):nullptr);
        coverage[field]=O{{"status",complete?V("complete"):V(target_view.summary?"partial":"unavailable")},
            {"complete",complete},{"target",target_coverage},{"baselines",V(std::move(baseline_coverage))}};
        if(!complete||!target_view.summary)continue;
        const auto* target_value=get(*target_view.summary,field);
        if(!target_value||target_value->null())continue;
        std::vector<const V*> baseline_values;
        bool values_valid=true;
        for(const auto* evidence:baselines) {
            const auto view=resource_view(evidence);
            const auto* value=view.summary?get(*view.summary,field):nullptr;
            if(!value||value->null()) {values_valid=false;break;}
            baseline_values.push_back(value);
        }
        if(!values_valid)continue;
        const bool mapping=std::string(field)=="competing_running_ns"||std::string(field)=="interrupt_ns"||
            std::string(field)=="cpu_idle_ns"||std::string(field)=="blocked_callers";
        if(mapping) {
            const auto* target_map=object(target_value);
            if(!target_map)continue;
            std::set<std::string> names;
            for(const auto& [name,value]:*target_map){(void)value;names.insert(name);}
            std::vector<const O*> baseline_maps;
            for(const auto* value:baseline_values) {
                const auto* values=object(value);if(!values){values_valid=false;break;}
                baseline_maps.push_back(values);
                for(const auto& [name,amount]:*values){(void)amount;names.insert(name);}
            }
            if(!values_valid)continue;
            O differences;
            for(const auto& name:names) {
                const auto target_amount=number(get(*target_value,name));
                if(!target_amount) {values_valid=false;break;}
                std::vector<double> amounts;
                for(const auto* values:baseline_maps) {
                    const auto found=values->find(name);
                    if(found==values->end())amounts.push_back(0.0);
                    else if(const auto amount=number(&found->second))amounts.push_back(*amount);
                    else {values_valid=false;break;}
                }
                if(!values_valid)break;
                const bool integral=std::trunc(*target_amount)==*target_amount&&
                    std::all_of(amounts.begin(),amounts.end(),[](double value){return std::trunc(value)==value;});
                differences[name]=numeric_value(*target_amount-median_number(std::move(amounts)),integral);
            }
            if(values_valid) {
                const char* output_field=std::string(field)=="competing_running_ns"?"competing_running_delta_ns":
                    std::string(field)=="interrupt_ns"?"interrupt_delta_ns":
                    std::string(field)=="cpu_idle_ns"?"cpu_idle_delta_ns":"blocked_caller_delta";
                delta[output_field]=V(std::move(differences));
            }
            continue;
        }
        const auto target_number=number(target_value);
        if(!target_number)continue;
        std::vector<double> amounts;bool integral=std::trunc(*target_number)==*target_number;
        for(const auto* value:baseline_values) {
            const auto amount=number(value);if(!amount){values_valid=false;break;}
            integral=integral&&std::trunc(*amount)==*amount;amounts.push_back(*amount);
        }
        if(!values_valid)continue;
        const auto baseline_median=median_number(std::move(amounts));
        const auto difference=*target_number-baseline_median;
        if(std::string(field)=="median_cpu_frequency") {
            delta["target_median_cpu_frequency"]=numeric_value(*target_number,false);
            delta["baseline_median_cpu_frequency"]=numeric_value(baseline_median,false);
            delta["median_cpu_frequency_delta"]=numeric_value(difference,false);
        } else if(std::string(field)=="median_cpu_max_limit") {
            delta["target_median_cpu_max_limit"]=numeric_value(*target_number,false);
            delta["baseline_median_cpu_max_limit"]=numeric_value(baseline_median,false);
            delta["median_cpu_max_limit_delta"]=numeric_value(difference,false);
        } else if(std::string(field)=="io_duration_ns") {
            delta["io_duration_delta_ns"]=numeric_value(difference,integral);
        } else if(std::string(field)=="binder_pair_count") {
            delta["binder_pair_count_delta"]=numeric_value(difference,integral);
        }
    }
    return V(O{{"status",measured_fields==kResourceFields.size()?V("measured"):measured_fields?V("partial"):V("unavailable")},
        {"delta",V(std::move(delta))},{"coverage",V(std::move(coverage))}});
}

std::vector<std::size_t> explicit_metric_matches(const ScopePlan& plan,std::size_t target_index,
        const V& comparison_input) {
    std::vector<std::size_t> result;
    if(target_index>=plan.scopes.size())return result;
    const auto target_metric=metric_id(plan.scopes[target_index].observation);
    const V* context=get(comparison_input,"comparison_context");
    if(!context)if(const auto* manifest=get(comparison_input,"manifest"))context=get(*manifest,"comparison_context");
    const auto* rows=context?array(get(*context,"matched_pairs")):nullptr;
    if(target_metric.empty())return result;
    std::set<std::string> baseline_ids;
    const auto collect=[&](const A* pairs){if(pairs)for(const auto& pair:*pairs)
        if(str(pair,"target_metric_id")==target_metric) {
            const auto id=str(pair,"baseline_metric_id");if(!id.empty())baseline_ids.insert(id);
        }};
    collect(rows);
    // A metric pair remains valid even when its drawing frame is unavailable.
    // The shared contract resolves sample-only declarations to metric IDs.
    if(baseline_ids.empty())collect(array(get(comparison_input,"_native_metric_matched_pairs")));
    for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto& candidate=plan.scopes[i].observation;
        if(side_of(candidate)=="baseline"&&baseline_ids.count(metric_id(candidate)))result.push_back(i);
    }
    return result;
}
bool explicit_pair_contract(const V& comparison_input) {
    const V* context=get(comparison_input,"comparison_context");
    if(!context)if(const auto* manifest=get(comparison_input,"manifest"))context=get(*manifest,"comparison_context");
    return context&&get(*context,"matched_pairs")&&array(get(*context,"matched_pairs"));
}

struct FunctionComparisons {std::vector<FunctionDelta> decisions;A rows;};
FunctionComparisons function_differences(const ScopeEvidence& target,
        const std::vector<const ScopeEvidence*>& baselines) {
    FunctionComparisons result;
    if(baselines.empty()||!target.names.data||!target.function_loads.data||
       target.function_loads.size%6||target.function_loads.size/6!=target.names.size)return result;
    for(const auto* baseline:baselines) {
        if(!baseline||!baseline->names.data||!baseline->function_loads.data||
           baseline->function_loads.size%6||baseline->function_loads.size/6!=baseline->names.size)return {};
    }
    using Measurements=std::array<std::int64_t,8>;
    std::map<std::string,Measurements> target_values;
    std::set<std::string> names;
    for(std::size_t i=0;i<target.names.size;++i) {
        const auto name=perfsage::analysis::function_load_key(target.names.data[i]);const auto* values=target.function_loads.data+i*6;
        names.insert(name);auto& total=target_values[name];
        total[6]+=target.decision_loads.data[i*6+1];
        total[7]+=target.uncovered_work.data[i];
        for(std::size_t j=0;j<6;++j){if(values[j]<0||values[j]>9007199254740991LL-total[j])throw std::overflow_error("grouped target function load outside exact range");total[j]+=values[j];}
    }
    std::vector<std::map<std::string,Measurements>> baseline_values;
    baseline_values.reserve(baselines.size());
    for(const auto* base:baselines) {
        auto& values_by_name=baseline_values.emplace_back();
        for(std::size_t i=0;i<base->names.size;++i) {
            const auto name=perfsage::analysis::function_load_key(base->names.data[i]);
            const auto* values=base->function_loads.data+i*6;
            const auto [entry,inserted]=values_by_name.emplace(name,Measurements{});
            entry->second[6]+=base->decision_loads.data[i*6+1];
            entry->second[7]+=base->uncovered_work.data[i];
            for(std::size_t j=0;j<6;++j){if(values[j]<0||values[j]>9007199254740991LL-entry->second[j])throw std::overflow_error("grouped baseline function load outside exact range");entry->second[j]+=values[j];}
            names.insert(name);
        }
    }
    auto median=[](std::vector<std::int64_t> values)->std::int64_t {
        const auto mid=values.begin()+static_cast<std::ptrdiff_t>(values.size()/2);
        std::nth_element(values.begin(),mid,values.end());
        if(values.size()%2)return *mid;
        const auto low=*std::max_element(values.begin(),mid);
        return low+(static_cast<long double>(*mid)-low)/2;
    };
    for(const auto& name:names) {
        std::array<std::vector<std::int64_t>,8> measures;
        for(const auto& values_by_name:baseline_values) {
            const auto found=values_by_name.find(name);
            if(found==values_by_name.end()) {for(auto& column:measures)column.push_back(0);continue;}
            for(std::size_t column=0;column<measures.size();++column)measures[column].push_back(found->second[column]);
        }
        // Complete query scopes prove that an omitted symbol contributed no
        // calls; an unavailable/partial scope is rejected by the caller.
        Measurements baseline_median{};
        for(std::size_t column=0;column<measures.size();++column){
            const auto value=median(std::move(measures[column]));
            baseline_median[column]=column==0?value:perfsage::microsecond_ns(value);
        }
        const auto target=target_values.count(name)?target_values[name]:Measurements{};
        const auto delta_calls=target[0]-baseline_median[0];
        const auto delta_running=target[2]-baseline_median[2];
        const auto delta_equivalent=target[6]-baseline_median[6];
        result.decisions.push_back(FunctionDelta{name,delta_equivalent,delta_calls});
        result.rows.emplace_back(O{{"function",name},
            {"target_calls",target[0]},{"baseline_calls",baseline_median[0]},{"call_delta",delta_calls},
            {"target_wall_ns",target[1]},{"baseline_wall_ns",baseline_median[1]},
            {"wall_delta_ns",target[1]-baseline_median[1]},
            {"target_running_ns",target[2]},{"baseline_running_ns",baseline_median[2]},
            {"running_delta_ns",delta_running},
            {"target_exclusive_running_ns",target[3]},{"baseline_exclusive_running_ns",baseline_median[3]},
            {"exclusive_running_delta_ns",target[3]-baseline_median[3]},
            {"target_equivalent_exclusive_running_ns",target[6]},{"baseline_equivalent_exclusive_running_ns",baseline_median[6]},
            {"equivalent_exclusive_running_delta_ns",delta_equivalent},
            {"target_uncovered_exclusive_running_ns",target[7]},{"baseline_uncovered_exclusive_running_ns",baseline_median[7]},
            {"target_exclusive_wall_ns",target[4]},{"baseline_exclusive_wall_ns",baseline_median[4]},
            {"exclusive_wall_delta_ns",target[4]-baseline_median[4]}});
    }
    std::vector<std::size_t> order(result.rows.size());
    for(std::size_t i=0;i<order.size();++i)order[i]=i;
    std::stable_sort(order.begin(),order.end(),[&](auto a,auto b) {
        const auto ar=std::max(int_at(result.rows[a],"running_delta_ns").value_or(0),int_at(result.rows[a],"wall_delta_ns").value_or(0));
        const auto br=std::max(int_at(result.rows[b],"running_delta_ns").value_or(0),int_at(result.rows[b],"wall_delta_ns").value_or(0));
        if(ar!=br)return ar>br;
        return str(result.rows[a],"function")<str(result.rows[b],"function");
    });
    A sorted_rows;std::vector<FunctionDelta> sorted_decisions;
    for(const auto index:order){sorted_rows.push_back(result.rows[index]);sorted_decisions.push_back(result.decisions[index]);}
    result.rows=std::move(sorted_rows);result.decisions=std::move(sorted_decisions);
    return result;
}
}

V scope_measurement(const EvidenceSet& evidence,std::size_t index) {
    const auto* row=evidence_for(evidence,index);
    if(!row)return V();
    return V(O{{"states_ns",measured_states(row)},
        {"unknown_ns",row->unknown_ns},{"metadata",row->metadata},
        {"measurement_status",complete_measurement(row)?V("complete"):V("partial")}});
}

std::vector<std::size_t> matching_baseline_scopes(const ScopePlan& plan,std::size_t target_index,
        const V& comparison_input,const std::vector<std::string>* operation_keys) {
    if(target_index>=plan.scopes.size())return {};
    auto explicit_matches=explicit_metric_matches(plan,target_index,comparison_input);
    if(!explicit_matches.empty()||explicit_pair_contract(comparison_input))return explicit_matches;
    const auto& target=plan.scopes[target_index].observation;
    const auto target_kind=scope_kind(plan.scopes[target_index]);
    std::vector<std::size_t> matches;
    if(target_kind=="startup") {
        const auto identity=startup_cohort_identity(target);
        for(std::size_t i=0;i<plan.scopes.size();++i) {
            const auto& row=plan.scopes[i].observation;
            if(side_of(row)=="baseline"&&scope_kind(plan.scopes[i])=="startup"&&
               !identity.empty()&&metric_definition(row)==metric_definition(target)&&
               startup_cohort_identity(row)==identity)
                matches.push_back(i);
        }
        return matches;
    }
    const auto key_for=[&](std::size_t index) {
        return operation_keys&&index<operation_keys->size()&&!(*operation_keys)[index].empty()?
            (*operation_keys)[index]:operation_identity(*scope_of(plan.scopes[index].observation),"");
    };
    const auto exact=key_for(target_index);
    if(!exact.empty())for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto& row=plan.scopes[i].observation;
        if(side_of(row)=="baseline"&&scope_kind(plan.scopes[i])==target_kind&&
           metric_definition(row)==metric_definition(target)&&
           key_for(i)==exact)matches.push_back(i);
    }
    // Without explicit metric pairs or a complete business identity, source
    // order, names and nearby timestamps are not comparison evidence.
    return matches;
}

ComparisonPlan plan_comparisons(const SourceSet& sources,const ScopePlan& scopes,
        const EvidenceSet& evidence,const V& comparison_input,const V& comparison_policy,
        V& budget_state,const ControlView& control,std::optional<FrameMatchPlan>* reusable_frame_matches,
        const OperationBindings* reusable_operations,V* operation_profiles) {
    (void)budget_state; // Existing comparison budgets remain owned by the unit controller.
    check_cancelled(control);
    ComparisonPlan result;
    if(str(comparison_input,"kind")=="fence-gap") {
        // Excel already owns the business assignment. These narrow bindings
        // feed the existing finding/window consumers without scanning the
        // operation catalogue or assigning every frame to an operation.
        A bindings;bindings.reserve(scopes.scopes.size());
        for(std::size_t index=0;index<scopes.scopes.size();++index) {
            check_cancelled(control);
            const auto& selected=scopes.scopes[index];
            const auto* window=get(selected.observation,"window");
            if(!window||!object(window))continue;
            if(selected.source_index>=sources.entries.size())
                throw std::invalid_argument("window scope belongs to an unknown source");
            const auto& source=sources.entries.at(selected.source_index).descriptor;
            O scope{{"source_id",copy(get(source,"source_id"))},
                {"window_row",copy(get(*window,"row"))},
                {"source_row",copy(get(*window,has(*window,"source_row")?"source_row":"row"))}};
            for(const auto* key:{"test_case_name","test_case_execution_id","operation_name",
                    "operation_id","operation_index","platform"})
                if(const auto* value=get(*window,key))scope[key]=*value;
            if(const auto* application=get(*window,"application_name"))scope["application"]=*application;
            bindings.emplace_back(O{{"scope_index",I(index)},
                {"observation_id",observation_id(selected.observation)},
                {"source_id",copy(get(source,"source_id"))},{"side",copy(get(source,"side"))},
                {"scope",V(std::move(scope))},{"binding_basis","explicit_window_row"}});
        }
        result.operation_bindings=std::move(bindings);
        return result;
    }
    const V* context=get(comparison_input,"comparison_context");
    if(!context)if(const auto* manifest=get(comparison_input,"manifest"))context=get(*manifest,"comparison_context");
    result.contract=context&&object(context)?*context:V::object();
    const bool baseline=std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source){
        return first_string(source.descriptor,{"side","role"})=="baseline";});
    const auto metric_contract=metric_comparison_contract(scopes.metrics,context?*context:V::object(),baseline);
    result.contract=metric_contract;
    const auto* history=get(comparison_input,"history_summary_input");
    if(!history)if(const auto* manifest=get(comparison_input,"manifest"))history=get(*manifest,"history_summary_input");
    if(history)result.contract["history_comparison_detail"]=historical_population(*history,control);
    A metric_pairs;std::vector<const V*> contracts{&metric_contract};
    while(!contracts.empty()) {
        const auto* current=contracts.back();contracts.pop_back();
        if(str(*current,"method")=="paired")if(const auto* pairs=array(get(*current,"matched_pairs")))
            metric_pairs.insert(metric_pairs.end(),pairs->begin(),pairs->end());
        if(const auto* children=object(get(*current,"by_metric_kind")))
            for(const auto& child:*children)contracts.push_back(&child.second);
    }
    // No metric pairs means the immutable input already provides the full basis.
    V augmented;
    if(!metric_pairs.empty()||has(comparison_input,"_native_metric_matched_pairs")) {
        augmented=comparison_input;
        augmented["_native_metric_matched_pairs"]=std::move(metric_pairs);
    }
    const auto& comparison_basis=augmented.null()?comparison_input:augmented;
    const char* step="bind_jank_operations";
    try {
    const auto local_operations=reusable_operations?OperationBindings{}:
        bind_jank_operations(sources,scopes,comparison_input,control);
    const auto& operations=reusable_operations?*reusable_operations:local_operations;
    step="plan_frame_matches";
    auto frames=reusable_frame_matches&&reusable_frame_matches->has_value()?
        **reusable_frame_matches:plan_frame_matches(sources,scopes,operations,comparison_basis,control);
    if(reusable_frame_matches&&!reusable_frame_matches->has_value())*reusable_frame_matches=frames;
    step="operation_frame_profiles";
    if(operation_profiles)*operation_profiles=operation_frame_profiles(
        sources,scopes,operations,frames.by_target_scope,control);
    result.audit_reservation=frames.audit_reservation;
    result.contract["frame_matching"]=std::move(frames.document);
    step="bind_comparison_scopes";
    A frame_matches;
    for(const auto& row:frames.by_target_scope)if(str(row.second,"status")!="unmatched")
        frame_matches.push_back(row.second);
    result.contract["frame_matches"]=std::move(frame_matches);
    result.population_discovery=V(O{{"schema","population-discovery/1"},
        {"status","pending_validation"},{"target_population",0},{"candidates",V::array()},
        {"investigate_observation_ids",V::array()},{"deferred_observation_ids",V::array()},
        {"diagnostic","candidate selection is produced with validation receipts"}});
    result.representative_plan=V(O{{"schema","representative-selection/1"},
        {"status","pending_validation"},{"groups",V::array()},
        {"representative_observation_ids",V::array()}});
    result.deep_investigation_plan=V(O{{"schema","native-deep-investigation-plan/1"},
        {"status","derived_by_controller"},{"requests",V::array()}});

    const auto configured_limit=integer(get(comparison_policy,"max_comparison_candidates"));
    if(has(comparison_policy,"max_comparison_candidates")&&
       (!configured_limit||*configured_limit<0))throw std::invalid_argument(
        "comparison_policy.max_comparison_candidates must be a nonnegative integer");
    std::size_t comparison_candidates=0;
    using FrameOperationKey=std::tuple<std::size_t,std::int64_t,std::int64_t,std::int64_t>;
    std::map<FrameOperationKey,std::set<std::string>> frame_operations;
    std::map<FrameOperationKey,V> frame_alignment;
    std::map<FrameOperationKey,const V*> frame_owners;
    std::map<std::pair<std::size_t,std::string>,const V*> operation_scopes;
    for(const auto& item:operations.frame_reasons) {
        const auto& frame=scopes.frames->rows.at(item.first);
        const auto operation=operations.operation_key(item.first);
        const FrameOperationKey key{frame.source_index,frame.tid,frame.start_ns,frame.end_ns};
        if(const auto assigned=operations.frame_operation_keys.find(item.first);assigned!=operations.frame_operation_keys.end()) {
            const auto& owners=operations.operations[assigned->second].frame_owners;
            const auto owner=owners.find({frame.frame_platform,frame.tid});
            if(owner!=owners.end())frame_owners.emplace(key,&owner->second);
        }
        frame_alignment.emplace(key,O{{"status",operation.empty()?"unmatched":"matched"},{"reason",item.second}});
        if(!operation.empty())frame_operations[key].insert(operation);
    }
    for(const auto& operation:operations.operations)
        if(operation.source_index<sources.entries.size())
            operation_scopes.emplace(std::make_pair(operation.source_index,operation.identity),&operation.scope);
    std::vector<std::string> scope_operations(scopes.scopes.size());
    std::vector<const OperationRecord*> radar_operations(scopes.scopes.size());
    for(std::size_t index=0;index<scopes.scopes.size();++index) {
        const auto& selected=scopes.scopes[index];std::set<std::string> keys;
        if(const auto& frame=selected.radar_operation_frame) {
            const auto& assignments=frame->directory_row?operations.frame_operation_keys:operations.radar_scope_operations;
            const auto found=assignments.find(frame->directory_row.value_or(index));
            if(found!=assignments.end()) {
                radar_operations[index]=&operations.operations.at(found->second);
                scope_operations[index]=radar_operations[index]->identity;
            }
            continue;
        }
        for(const auto& link:selected.frame_links) {
            const auto found=frame_operations.find({selected.source_index,link.tid,link.start_ns,link.end_ns});
            if(found!=frame_operations.end())keys.insert(found->second.begin(),found->second.end());
        }
        if(keys.size()==1)scope_operations[index]=*keys.begin();
    }
    A bindings;
    for(std::size_t index=0;index<scopes.scopes.size();++index) {
        if((index&127u)==0)check_cancelled(control);
        const auto& descriptor=scopes.scopes[index];
        const auto& observation=descriptor.observation;
        auto side=side_of(observation);
        if(side.empty()&&descriptor.source_index<sources.entries.size())
            side=first_string(sources.entries.at(descriptor.source_index).descriptor,{"side","role"});
        if(side!="target"&&side!="baseline")continue;
        const auto* selection=get(observation,"selection");
        O binding{{"scope_index",static_cast<std::int64_t>(index)},
            {"source_index",I(descriptor.source_index)},{"thread_id",descriptor.tid},
            {"start_ns",descriptor.start_ns},{"end_ns",descriptor.end_ns},
            {"observation_id",observation_id(observation)},
            {"source_id",observation_source_id(observation)},
            {"side",side},{"metric_kind",scope_kind(descriptor)},
            {"selected",selection?truthy(get(*selection,"selected")):observation_selected(observation)}};
        // Reuse the selected jank frame's assignment. Do not implement a
        // second timestamp/overlap matcher for problem findings.
        std::set<std::string> assigned_operations;
        std::set<std::string> alignment_reasons;
        if(const auto& frame=descriptor.radar_operation_frame) {
            const auto& reasons=frame->directory_row?operations.frame_reasons:operations.radar_scope_reasons;
            const auto reason=reasons.find(frame->directory_row.value_or(index));
            if(reason!=reasons.end())alignment_reasons.insert(reason->second);
        } else for(const auto& link:descriptor.frame_links) {
            const auto found=frame_operations.find({descriptor.source_index,link.tid,link.start_ns,link.end_ns});
            if(found!=frame_operations.end())assigned_operations.insert(found->second.begin(),found->second.end());
            const auto status=frame_alignment.find({descriptor.source_index,link.tid,link.start_ns,link.end_ns});
            if(status!=frame_alignment.end())alignment_reasons.insert(first_string(status->second,{"reason"}));
        }
        O business_scope;
        if(descriptor.source_index<sources.entries.size())for(const auto* field:{"test_case_name","test_case_execution_id"})
            if(has(sources.entries.at(descriptor.source_index).descriptor,field))
                business_scope[field]=copy(get(sources.entries.at(descriptor.source_index).descriptor,field));
        if(const auto* record=radar_operations[index]) {
            binding["scope"]=record->scope;binding["operation_identity"]=record->identity;
        } else if(assigned_operations.size()==1) {
            const auto found=operation_scopes.find({descriptor.source_index,*assigned_operations.begin()});
            if(found!=operation_scopes.end()) {
                binding["scope"]=*found->second;binding["operation_identity"]=*assigned_operations.begin();
            }
        }
        const auto matched=binding.count("operation_identity")!=0;
        if(matched&&!frame_owners.empty())for(const auto& link:descriptor.frame_links) {
            if(link.tid!=descriptor.tid)continue;
            const auto owner=frame_owners.find({descriptor.source_index,link.tid,link.start_ns,link.end_ns});
            if(owner!=frame_owners.end()) {
                binding["scope"]["frame_application"]=*owner->second;
                binding["scope"]["application_identity_source"]="operation_catalog";
            }
        }
        const auto reason=matched?"matched":assigned_operations.size()>1?"multiple_operation_scopes":
            alignment_reasons.size()==1?*alignment_reasons.begin():"frame_scope_unavailable";
        binding["operation_alignment"]=O{{"status",matched?"matched":"unmatched"},{"reason",reason}};
        const auto op_identity=operation_identity(*scope_of(observation),"");
        if(!op_identity.empty()&&!binding.count("operation_identity"))binding["operation_identity"]=op_identity;
        if(!binding.count("operation_identity")&&scope_kind(descriptor)=="jank")
            business_scope["operation_binding_reason"]=reason;
        if(!binding.count("scope")&&!business_scope.empty())binding["scope"]=std::move(business_scope);
        bindings.emplace_back(std::move(binding));
        if(side!="target")continue;

        const auto current_kind=scope_kind(descriptor);
        // A shared test step is an operation boundary, never a measured
        // baseline frame. Do not turn an inapplicable frame into a new one.
        if(current_kind=="jank") {
            const auto basis=str(*scope_of(observation),"frame_comparison_basis");
            if(!basis.empty()) {
                ComparisonItem item;
                item.target_scope=index;
                item.comparison=O{{"status","unpaired"},{"basis",basis},
                    {"target_observation_id",observation_id(observation)},{"baseline_observation_ids",V::array()},
                    {"measurement_status","unavailable"},{"causal_claim",false},{"paired_frames",false}};
                if(const auto match=frames.by_target_scope.find(index);match!=frames.by_target_scope.end())
                    item.comparison["frame_match"]=match->second;
                result.items.push_back(std::move(item));
                continue;
            }
        }
        auto baseline_indices=matching_baseline_scopes(scopes,index,comparison_basis,&scope_operations);
        bool startup_paired=false;
        std::string startup_endpoint;
        if(current_kind=="startup"&&baseline_indices.size()==1) {
            const auto& baseline=scopes.scopes[baseline_indices.front()].observation;
            startup_paired=startup_identity(observation)==startup_identity(baseline)&&
                startup_boundaries_compatible(observation,baseline,startup_endpoint);
        }
        ComparisonItem item;
        item.target_scope=index;
        if(const auto found=frames.by_target_scope.find(index);found!=frames.by_target_scope.end())
            item.comparison["frame_match"]=found->second;
        item.baseline_scopes=baseline_indices;
        const auto* target_evidence=evidence_for(evidence,index);
        A baseline_ids;
        for(const auto baseline_index:baseline_indices) {
            const auto& baseline=scopes.scopes[baseline_index].observation;
            baseline_ids.emplace_back(observation_id(baseline));
        }
        const bool has_baseline_sources=std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source) {
            return first_string(source.descriptor,{"side","role"})=="baseline";
        });
        if(configured_limit&&comparison_candidates>=static_cast<std::size_t>(*configured_limit)) {
            item.comparison=V(O{{"status",has_baseline_sources?V("unassessed"):V("single_dataset")},
                {"basis","comparison_candidate_budget"},{"target_observation_id",observation_id(observation)},
                {"baseline_observation_ids",V::array()},{"measurement_status","unavailable"},
                {"reason","comparison_candidate_budget_exhausted"},{"causal_claim",false},{"paired_frames",false}});
            result.items.push_back(std::move(item));continue;
        }
        ++comparison_candidates;
        const char* status=!has_baseline_sources?"single_dataset":baseline_indices.empty()?"unpaired":
            (current_kind=="startup"&&!startup_paired)?"cohort":
            baseline_indices.size()==1?"paired":"cohort";
        const auto frame_match=copy(get(item.comparison,"frame_match"));
        item.comparison=V(O{{"status",status},
            {"basis",baseline_indices.empty()?V("identity_boundary_unmatched"):
                startup_paired?V("same_startup_identity_and_milestone_boundary"):
                baseline_indices.size()==1?V("explicit_or_exact_scope_identity"):V("population_cohort")},
            {"target_observation_id",observation_id(observation)},
            {"baseline_observation_ids",V(std::move(baseline_ids))},
            {"causal_claim",false},{"paired_frames",false},
            {"resource_delta_status","unavailable"},{"resource_delta",V()}});
        if(!frame_match.null())item.comparison["frame_match"]=frame_match;
        if(startup_paired)item.comparison["startup_endpoint"]=startup_endpoint;
        if(!baseline_indices.empty()) {
            const auto target_count=metric_count(observation);
            std::vector<std::int64_t> baseline_counts;
            for(const auto baseline_index:baseline_indices) {
                const auto count=metric_count(scopes.scopes[baseline_index].observation);
                if(!count){baseline_counts.clear();break;}
                baseline_counts.push_back(*count);
            }
            if(target_count&&!baseline_counts.empty()) {
                const auto middle=baseline_counts.begin()+static_cast<std::ptrdiff_t>(baseline_counts.size()/2);
                std::nth_element(baseline_counts.begin(),middle,baseline_counts.end());
                std::int64_t baseline_median=*middle;
                if(baseline_counts.size()%2==0) {
                    const auto lower=*std::max_element(baseline_counts.begin(),middle);
                    baseline_median=lower+(static_cast<long double>(*middle)-lower)/2;
                }
                item.comparison["metric_measurement_status"]="measured";
                item.comparison["target_metric_value"]=*target_count;
                item.comparison["baseline_metric_median"]=baseline_median;
                item.comparison["metric_delta"]=*target_count-baseline_median;
                // Population discovery's existing delta gate consumes the
                // paired metric value. It is not a frame duration claim.
                item.comparison["trusted_metric_delta"]=true;
            } else {
                item.comparison["metric_measurement_status"]="unavailable";
            }
            std::vector<const ScopeEvidence*> baseline_evidence,baseline_resource_evidence;
            bool baseline_evidence_available=true,baselines_complete=true;
            for(const auto baseline_index:baseline_indices) {
                const auto* measured=evidence_for(evidence,baseline_index);
                baseline_resource_evidence.push_back(measured);
                if(!measured){baseline_evidence_available=false;baselines_complete=false;continue;}
                if(!complete_measurement(measured))baselines_complete=false;
                baseline_evidence.push_back(measured);
            }
            const auto resources=resource_delta(target_evidence,baseline_resource_evidence);
            item.comparison["resource_delta_status"]=copy(get(resources,"status"));
            item.comparison["resource_delta"]=copy(get(resources,"delta"));
            item.comparison["resource_delta_coverage"]=copy(get(resources,"coverage"));
            if(!target_evidence) {
                item.comparison["measurement_status"]="target_measurement_unavailable";
            } else if(!baseline_evidence_available) {
                item.comparison["measurement_status"]="baseline_measurement_unavailable";
            } else {
                const bool target_complete=complete_measurement(target_evidence);
                const bool comparison_complete=target_complete&&baselines_complete;
                item.comparison["measurement_status"]=comparison_complete?V("measured"):V("partial");
                item.comparison["target_states_ns"]=measured_states(target_evidence);
                O state_delta;
                for(std::size_t axis=0;axis<kStates.size();++axis) {
                    std::vector<std::int64_t> values;
                    for(const auto* base:baseline_evidence)values.push_back(base->states_ns[axis]);
                    if(values.empty())continue;
                    const auto middle=values.begin()+static_cast<std::ptrdiff_t>(values.size()/2);
                    std::nth_element(values.begin(),middle,values.end());
                    std::int64_t median=*middle;
                    if(values.size()%2==0) {
                        const auto lower=*std::max_element(values.begin(),middle);
                        median=lower+(static_cast<long double>(*middle)-lower)/2;
                    }
                    state_delta[kStates[axis]]=target_evidence->states_ns[axis]-perfsage::microsecond_ns(median);
                }
                const auto target_unknown=clamp_nonnegative(target_evidence->unknown_ns);
                std::int64_t baseline_unknown=0;
                for(const auto* base:baseline_evidence)
                    baseline_unknown=std::max(baseline_unknown,clamp_nonnegative(base->unknown_ns));
                item.comparison["target_unknown_ns"]=target_unknown;
                item.comparison["baseline_unknown_ns"]=baseline_unknown;
                item.comparison["measurement_coverage"]=comparison_complete?V("complete"):V("partial");
                if(comparison_complete) {
                    item.comparison["state_delta_ns"]=V(std::move(state_delta));
                    auto function_comparison=function_differences(*target_evidence,baseline_evidence);
                    item.function_deltas=std::move(function_comparison.decisions);
                    item.comparison["function_deltas"]=V(std::move(function_comparison.rows));
                    item.comparison["function_delta_status"]="measured";
                } else {
                    item.comparison["state_delta_status"]="partial_measurement";
                    item.comparison["function_delta_status"]="partial_measurement";
                }
            }
        } else if(has_baseline_sources) {
            item.comparison["reason"]=(current_kind=="startup"?
                V("no_unambiguous_startup_cohort"):V("no_explicit_or_exact_scope_candidate"));
        }
        result.items.push_back(std::move(item));
    }
    result.operation_bindings=V(std::move(bindings));
    if(configured_limit&&comparison_candidates<result.items.size())
        result.contract["candidate_limit_status"]="comparison_candidate_budget_applied";
    // Frame correspondence can describe all candidates, but a reference is
    // queried only when an admitted comparison actually consumes it. In
    // particular, a candidate-budget rejection must not issue extra queries.
    std::set<std::string> admitted_references, normal_pairs;
    for(const auto& item:result.items) {
        if(str(item.comparison,"basis")=="comparison_candidate_budget")continue;
        const auto* match=get(item.comparison,"frame_match");
        if(match&&str(*match,"status")!="unmatched") {
            const auto id=str(*match,"baseline_observation_id");
            if(!id.empty()) {
                admitted_references.insert(id);
                if(str(*match,"status")=="baseline_normal")normal_pairs.insert(id);
            }
        }
    }
    // Reverse references never participate in target cohorts or target counts.
    // Only controls absent from the original target janks require a query.
    if(const auto* reverse=object(get(result.contract.at("frame_matching"),"reverse_by_observation")))
        for(const auto& entry:*reverse) {
            const auto id=str(entry.second,"baseline_observation_id");
            if(id.empty())continue;
            admitted_references.insert(id);
            if(str(entry.second,"status")=="baseline_normal")normal_pairs.insert(id);
        }
    for(auto& request:frames.references)
        if(admitted_references.count(observation_id(request.identity)))
            result.evidence_requests.push_back(std::move(request));
    // Normal-control planning consumes the matched reference identity. Make
    // admitted shallow requests available before it derives deeper requests;
    // do not discover a reference first and attach its identity afterwards.
    step="build_population_plans";
    auto population=build_population_plans(sources,scopes,evidence,result,comparison_input,comparison_policy,control);
    result.population_discovery=std::move(population.discovery);
    result.representative_plan=std::move(population.representatives);
    result.deep_investigation_plan=std::move(population.deep_investigation);
    const auto same_reference=[](const ScopeRequest& left,const ScopeRequest& right) {
        if(str(left.identity,"purpose")!="baseline_frame_reference"||
           str(right.identity,"purpose")!="baseline_frame_reference"||
           str(left.identity,"side")!="baseline"||str(right.identity,"side")!="baseline"||
           str(left.identity,"metric_kind")!="jank_reference"||
           str(right.identity,"metric_kind")!="jank_reference"||
           observation_id(left.identity).empty()||
           observation_id(left.identity)!=observation_id(right.identity)||
           left.source_index!=right.source_index||left.tid!=right.tid||
           left.ranges.size()!=right.ranges.size())return false;
        for(std::size_t range=0;range<left.ranges.size();++range) {
            const auto& a=left.ranges[range];const auto& b=right.ranges[range];
            if(a.tid!=b.tid||a.start_ns!=b.start_ns||a.end_ns!=b.end_ns)return false;
        }
        // A planner role annotates why this exact query was requested. Every
        // other identity field remains part of its semantics and must agree.
        auto a=left.identity,b=right.identity;
        std::get<O>(a.data).erase("request_role");
        std::get<O>(b.data).erase("request_role");
        return a.json()==b.json();
    };
    for(auto& request:population.evidence_requests) {
        bool covered=false;
        if(request.profile=="all"||request.profile=="shallow")
            for(auto& prior:result.evidence_requests) {
                if(!((prior.profile=="shallow"&&request.profile=="all")||
                     (prior.profile=="all"&&request.profile=="shallow"))||
                   !same_reference(prior,request))continue;
                if(request.profile=="all")prior=std::move(request);
                covered=true;break;
            }
        if(!covered)result.evidence_requests.push_back(std::move(request));
    }
    for(auto& request:result.evidence_requests)
        if(request.profile=="shallow"&&str(request.identity,"purpose")=="baseline_frame_reference"&&
           normal_pairs.count(observation_id(request.identity)))request.profile="all";
    return result;
    } catch(const std::bad_variant_access& error) {
        throw std::runtime_error(std::string("value type mismatch: step=")+step+
            " sources="+std::to_string(sources.entries.size())+" scopes="+std::to_string(scopes.scopes.size())+
            " reason="+error.what());
    }
}

void complete_frame_comparisons(ComparisonPlan& comparisons,const EvidenceSet& evidence,
        const ControlView& control) {
    std::map<std::string,const EvidenceSet::Additional*> references;
    for(const auto& additional:evidence.additional)
        if(str(additional.request.identity,"purpose")=="baseline_frame_reference")
            references.emplace(observation_id(additional.request.identity),&additional);
    for(auto& item:comparisons.items) {
        check_cancelled(control);
        const auto* match=get(item.comparison,"frame_match");
        if(!match||str(*match,"status")=="unmatched")continue;
        const auto found=references.find(str(*match,"baseline_observation_id"));
        if(found==references.end())continue;
        const auto* baseline=found->second->evidence.get();
        const auto* target=evidence_for(evidence,item.target_scope);
        // A concrete matched frame supersedes the former operation cohort.
        // The investigation resolves this controlled reference from additional
        // evidence; retaining cohort indices would count unrelated frames too.
        item.baseline_scopes.clear();
        auto& out=item.comparison;
        out["status"]="paired";out["basis"]="frame_correspondence";
        out["paired_frames"]=true;out["baseline_observation_ids"]=A{V(found->first)};
        out["causal_claim"]=false;
        out["metric_measurement_status"]="measured";
        out["target_metric_value"]=1;
        const auto baseline_count=int_at(found->second->request.identity,"count").value_or(0);
        out["baseline_metric_median"]=baseline_count;out["metric_delta"]=1-baseline_count;
        out["trusted_metric_delta"]=true;
        const bool complete=complete_measurement(target)&&complete_measurement(baseline);
        out["measurement_status"]=!target?"target_measurement_unavailable":
            !baseline?"baseline_measurement_unavailable":complete?"measured":"partial";
        out["measurement_coverage"]=complete?"complete":"partial";
        out["state_delta_ns"]=V();out["function_deltas"]=V::array();item.function_deltas.clear();
        out["state_delta_status"]=complete?"measured":"partial_measurement";
        out["function_delta_status"]=complete?"measured":"partial_measurement";
        if(target){out["target_states_ns"]=measured_states(target);out["target_unknown_ns"]=target->unknown_ns;}
        if(baseline)out["baseline_unknown_ns"]=baseline->unknown_ns;
        const auto resources=resource_delta(target,{baseline});
        out["resource_delta_status"]=copy(get(resources,"status"));
        out["resource_delta"]=copy(get(resources,"delta"));
        out["resource_delta_coverage"]=copy(get(resources,"coverage"));
        if(!complete)continue;
        O delta;for(std::size_t i=0;i<kStates.size();++i)
            delta[kStates[i]]=target->states_ns[i]-baseline->states_ns[i];
        out["state_delta_ns"]=std::move(delta);
        auto functions=function_differences(*target,{baseline});
        item.function_deltas=std::move(functions.decisions);
        out["function_deltas"]=std::move(functions.rows);
    }
}

} // namespace perfsage::unit::operation_analysis

namespace perfsage::unit {
Value frozen_history_population(const Value& history_summary_input,const ControlView& control) {
    return operation_analysis::historical_population(history_summary_input,control);
}
ComparisonPlan plan_comparisons(const SourceSet& sources,const ScopePlan& scopes,
        const EvidenceSet& evidence,const Value& comparison_input,const Value& comparison_policy,
        Value& budget_state,const ControlView& control) {
    return operation_analysis::plan_comparisons(sources,scopes,evidence,comparison_input,
        comparison_policy,budget_state,control,nullptr);
}
}

// M03 foundation measurements. Included in the existing comparison TU; no
// second matching, CPU attribution or root-decision implementation.
namespace perfsage::unit::operation_analysis {
namespace m03_detail {
constexpr std::size_t kDerivedCap=512*1024,kStringCap=64*1024;
constexpr std::size_t kSharedDerived=8*1024*1024,kSharedStrings=256*1024;
constexpr const char* kRevision="comparison-measurements/1";
constexpr std::size_t kLiveDocuments=4; // comparisons, fixed, execution, analysis.
constexpr std::size_t kWorkLimit=4;
using Key=std::tuple<std::size_t,I,I,I,I,I>;
Key key(const FrameDirectoryRow& f){return {f.source_index,f.tid,f.source_call,f.start_ns,f.end_ns,f.frame_identity};}
std::string text(const V& v,const char* name){return str(v,name);}
const V& field(const V& v,const char* name){static const V missing;const auto* p=get(v,name);return p?*p:missing;}
I i64(const V& v,const char* name,I fallback=0){return int_at(v,name).value_or(fallback);}
void add(I& target,I value){if(value<0||target>(std::numeric_limits<I>::max)()-value)throw std::overflow_error("comparison foundation duration/count overflow");target+=value;}
struct Quota {
 std::size_t bytes=0,strings=0,byte_limit=0,string_limit=0;
 explicit Quota(EvidenceMemoryReservation prior,EvidenceMemoryReservation initial={}){
  byte_limit=prior.derived_bytes<=kSharedDerived-16384?std::min(kDerivedCap,kSharedDerived-16384-prior.derived_bytes):0;
  string_limit=prior.string_bytes<=kSharedStrings-4096?std::min(kStringCap,kSharedStrings-4096-prior.string_bytes):0;
  if(initial.derived_bytes>byte_limit||initial.string_bytes>string_limit){byte_limit=string_limit=0;}else{bytes=initial.derived_bytes;strings=initial.string_bytes;}
 }
 bool take(std::size_t b,std::size_t s,std::size_t copies=1){
  if(copies==0)return true;const auto left=byte_limit-bytes;
  if(b>left/copies||s>(string_limit-strings)/copies)return false;const auto objects=b*copies;
  // Two escaped JSON buffers (native result + persisted outcome boundary),
  // at most six bytes per source byte, are prepaid before Value allocation.
  if(left-objects<256||s>(left-objects-256)/12)return false;
  bytes+=objects+12*s+256;strings+=s*copies;return true;
 }
};
// Upper bound for a map node, its Value, key/string capacity and allocator
// bookkeeping, before construction. std::string capacity is charged at 2*n+32.
std::size_t string_cost(std::size_t n){return 2*n+32;}
std::size_t object_cost(std::size_t fields,std::size_t strings=0){return sizeof(V)+fields*(sizeof(O::value_type)+6*sizeof(void*)+64)+strings;}
bool short_string(const V& v){const auto* s=std::get_if<std::string>(&v.data);return s&&s->size()<=256;}
V small(const V& v){if(short_string(v)||std::holds_alternative<I>(v.data)||std::holds_alternative<bool>(v.data))return v;return V();}
std::string measurement_id(const V& binding,const FrameDirectoryRow& f,I start,I end){
 // Numeric frame coordinates are source-namespaced; fixed unit identity is
 // bounded at the boundary, never a mutable Trace filename or operation name.
 return "cm:"+text(binding,"unit_identity")+":"+small(field(binding,"analysis_fingerprint")).text()+":"+small(field(binding,"configuration_ref")).text()+":"+kRevision+":"+std::to_string(f.source_index)+":"+std::to_string(f.tid)+":"+
  std::to_string(f.source_call)+":"+std::to_string(start)+":"+std::to_string(end);
}
std::string frame_platform(const SourceEntry& source,const FrameDirectoryRow& f){
 if(f.frame_platform==1)return "aosp";if(f.frame_platform==2)return "harmony";
 if(f.frame_platform!=0)throw std::invalid_argument("invalid foundation frame platform code");
 const auto* chosen=get(source.descriptor,"frame_platform");const auto* name=chosen?std::get_if<std::string>(&chosen->data):nullptr;
 if(name&&(*name=="aosp"||*name=="android"||*name=="guest"))return "aosp";
 if(name&&(*name=="harmony"||*name=="ohos"||*name=="openharmony"))return "harmony";
 return "unknown";
}
// Fixed five-field source rows have no arbitrary metadata. Charge their
// actual bounded key/value strings before allocation; a generic 1KiB text
// allowance would exceed the entire 4KiB four-copy table for every nonempty ID.
std::size_t source_stub_strings(const V& id,const V& side,const char* status){
 std::size_t cost=0;
 for(const auto* key:{"source_index","source_id","side","status","population"})cost+=string_cost(std::char_traits<char>::length(key));
 if(const auto* value=std::get_if<std::string>(&id.data))cost+=string_cost(value->size());
 if(const auto* value=std::get_if<std::string>(&side.data))cost+=string_cost(value->size());
 return cost+string_cost(std::char_traits<char>::length(status));
}
struct Counts {
 I eligible=0,observed=0,partial=0,unmeasured=0,normal=0,anomaly=0,unknown=0;
 void inventory(const FrameDirectoryRow& f){add(eligible,1);if(f.detection_state<0)add(unknown,1);else if(f.detection_state==0)add(normal,1);else add(anomaly,1);}
 void measured(const std::string& status){if(status=="observed")add(observed,1);else if(status=="partial")add(partial,1);else add(unmeasured,1);}
 V project()const{return O{{"eligible_frames",eligible},{"observed_frames",observed},{"partial_frames",partial},{"unmeasured_frames",unmeasured},{"normal_frames",normal},{"anomaly_frames",anomaly},{"detection_unknown_frames",unknown}};}
};
struct RangeIndex {
 using Group=std::pair<std::size_t,I>;std::map<Group,std::vector<std::pair<I,I>>> by_thread;
 bool complete=true,whole_trace=false;
 RangeIndex(const ScopePlan& plan,const V& selection,Quota& quota){
  const auto kind=text(selection,"kind");whole_trace=kind.empty()||kind=="trace";
  if(whole_trace)return;
  if(plan.scopes.size()>kDerivedCap/(sizeof(ThreadRange)+192)||!quota.take(plan.scopes.size()*(sizeof(ThreadRange)+192),0)){complete=false;return;}
  for(const auto& s:plan.scopes)if(s.end_ns>s.start_ns)by_thread[{s.source_index,s.tid}].push_back({s.start_ns,s.end_ns});
  for(auto& entry:by_thread){auto& spans=entry.second;std::sort(spans.begin(),spans.end());std::size_t out=0;
   for(const auto& r:spans){if(out&&r.first<=spans[out-1].second)spans[out-1].second=std::max(spans[out-1].second,r.second);else spans[out++]=r;}spans.resize(out);}
 }
 struct Selected {bool eligible=false,disjoint=false;I start=0,end=0;};
 Selected select(const FrameDirectoryRow& f)const {
  if(!complete)return {};
  if(whole_trace)return {true,false,f.start_ns,f.end_ns};
  const auto found=by_thread.find({f.source_index,f.tid});if(found==by_thread.end())return {};
  const auto& spans=found->second;auto it=std::lower_bound(spans.begin(),spans.end(),f.start_ns,[](const auto& r,I n){return r.second<=n;});
  Selected out;for(;it!=spans.end()&&it->first<f.end_ns;++it){const I a=std::max(f.start_ns,it->first),b=std::min(f.end_ns,it->second);if(b<=a)continue;
   if(out.eligible){out.disjoint=true;return out;}out={true,false,a,b};}return out;
 }
};
bool exact(const ScopeEvidence& e,const ScopeRequest& r){
 if(e.scope.source_index!=r.source_index||e.scope.tid!=r.tid)return false;
 const auto* rs=array(get(e.metadata,"ranges"));if(!rs||rs->size()!=r.ranges.size())return false;
 for(std::size_t i=0;i<rs->size();++i)if(i64((*rs)[i],"start_ns",-1)!=r.ranges[i].start_ns||i64((*rs)[i],"end_ns",-1)!=r.ranges[i].end_ns)return false;
 const auto* families=get(e.metadata,"fact_family_status");return families&&text(*families,"function_loads")=="queried";
}
struct ReuseEntry{std::size_t source;I tid,start,end;const std::shared_ptr<const ScopeEvidence>* evidence;};
struct FoundationQueries final:ScopeQueryPort {
 ScopeQueryPort& downstream;const ControlView& control;std::vector<ReuseEntry> reuse;
 I grant=0,attempted=0,reused=0,unavailable=0,exhausted=0;unsigned frame_used=0;
 FoundationQueries(ScopeQueryPort& q,const EvidenceSet& input,const ControlView& c,Quota& quota,I n):downstream(q),control(c){
  if(n>(std::numeric_limits<I>::max)()/3)throw std::overflow_error("comparison foundation grant overflow");grant=3*n;
  const auto nitems=input.scopes.size()+input.additional.size();
  if(nitems>kDerivedCap/(sizeof(ReuseEntry)*2)||!quota.take(nitems*sizeof(ReuseEntry)*2,0))return;
  reuse.reserve(nitems);auto push=[&](const std::shared_ptr<const ScopeEvidence>& e){if(e)reuse.push_back({e->scope.source_index,e->scope.tid,e->scope.start_ns,e->scope.end_ns,&e});};
  for(const auto& e:input.scopes)push(e);for(const auto& e:input.additional)push(e.evidence);
  std::sort(reuse.begin(),reuse.end(),[](const auto& a,const auto& b){return std::tie(a.source,a.tid,a.start,a.end)<std::tie(b.source,b.tid,b.start,b.end);});
 }
 void begin_frame(){frame_used=0;}
 std::shared_ptr<const ScopeEvidence> query(const ScopeRequest& r)override{
  check_cancelled(control);if(r.ranges.empty())throw std::invalid_argument("empty comparison foundation request");
  const I a=r.ranges.front().start_ns,b=r.ranges.back().end_ns;
  auto it=std::lower_bound(reuse.begin(),reuse.end(),std::make_tuple(r.source_index,r.tid,a,b),[](const auto& e,const auto& k){return std::tie(e.source,e.tid,e.start,e.end)<k;});
  for(;it!=reuse.end()&&std::tie(it->source,it->tid,it->start,it->end)==std::make_tuple(r.source_index,r.tid,a,b);++it)
   if(exact(**it->evidence,r)){add(reused,1);return *it->evidence;}
  if(frame_used>=3||attempted>=grant){add(exhausted,1);return {};}
  ++frame_used;add(attempted,1);auto answer=downstream.query(r);check_cancelled(control);if(!answer)add(unavailable,1);return answer;
 }
 V project(I eligible)const{return O{{"eligible_frames",eligible},{"granted_owner_queries",grant},{"attempted_owner_queries",attempted},{"reused_exact_queries",reused},{"unavailable_owner_queries",unavailable},{"exhausted_owner_queries",exhausted}};}
};
struct Work {std::string name,role;I observed=0,complete=0,wall=0,running=0,exclusive=0;bool count_complete=true,cpu_complete=false,count_truncated=false;};
struct ThreadFacts {I tid=0,requested=0,unknown=0;std::array<I,5> states{};bool complete=false;std::string role;};
struct Measurement {
 std::array<ThreadFacts,2> threads{};std::size_t thread_count=0;I threads_omitted=0;
 std::string status="unmeasured",basis="main_thread_only",reason="query_unavailable";
 std::array<I,5> states{};I unknown=0;bool additive=false;std::vector<Work> work;I omitted=0;
};
bool scheduler_complete(const ScopeEvidence& e){
 return complete_measurement(&e);
}
// Borrow already-computed numeric groups. Source-call identity prevents the
// same work call split across ownership ranges from becoming several calls.
void collect_work(Measurement& result,const SourceEntry& source,const ScopeEvidence& e,const char* role,const ControlView& control){
 if(!e.function_loads.data||e.function_loads.size%6||e.function_loads.size/6!=e.names.size||
   !e.calls.data||e.calls.size%9||!e.source_calls.data||e.source_calls.size!=e.calls.size/9*2||
   !e.call_states.data||e.call_states.size!=e.calls.size/9*6){result.reason="function_measurement_unavailable";result.status="partial";return;}
 const auto count=e.calls.size/9;std::array<I,kWorkLimit> retained{};std::size_t nretained=0;
 for(std::size_t row=0;row<count;++row){if((row&1023u)==0)check_cancelled(control);const auto* call=e.calls.data+row*9;
  if(call[7]!=1||call[6]<0||std::uint64_t(call[6])>=e.names.size)continue;bool have=false;for(std::size_t j=0;j<nretained;++j)have|=retained[j]==call[6];
  if(!have&&nretained<retained.size())retained[nretained++]=call[6];}
 for(std::size_t name=0;name<e.names.size;++name){check_cancelled(control);const auto* load=e.function_loads.data+name*6;if(load[0]<=0)continue;
  bool keep=false;for(std::size_t j=0;j<nretained;++j)keep|=retained[j]==I(name);if(!keep){if(load[5]>0)add(result.omitted,1);continue;}
  if(result.work.size()>=kWorkLimit||e.names.data[name].size()>256){add(result.omitted,1);continue;}
  Work w;w.name=e.names.data[name];w.role=role;w.wall=load[1];w.running=load[2];w.exclusive=load[3];
  // No fresh per-call set or N*names scan: original source IDs arrive grouped
  // by query, not name. The bounded name loop is at most kWorkLimit; each
  // retained work kind scans the existing compact call columns once.
  std::array<I,128> ids{};std::size_t written=0;bool id_overflow=false;
  const auto thread=source.store?source.store->functions.find(e.scope.tid):decltype(source.store->functions.find(e.scope.tid)){};
  for(std::size_t row=0;row<count;++row){if((row&1023u)==0)check_cancelled(control);const auto* call=e.calls.data+row*9;if(call[6]!=I(name)||call[7]!=1)continue;
   const I id=e.source_calls.data[row*2+1];bool duplicate=false;for(std::size_t j=0;j<written;++j)if(ids[j]==id){duplicate=true;break;}
   if(duplicate)continue;if(written==ids.size()){id_overflow=true;break;}ids[written++]=id;add(w.observed,1);
   bool complete=id>=0&&source.store&&thread!=source.store->functions.end()&&std::uint64_t(id)<thread->second.size();
   if(complete){const auto& raw=thread->second[std::size_t(id)];complete=raw.closed&&raw.start()==call[0]&&raw.end()==call[1]&&raw.end()>raw.start();}
   if(complete)add(w.complete,1);
  }
  w.count_complete=!id_overflow&&w.complete==w.observed;
  w.cpu_complete=w.count_complete&&w.observed==load[5]&&scheduler_complete(e);
  // When one original call appears in multiple owner slices, raw load[0]
  // intentionally differs; preserve distinct count and reject whole-call cost.
  if(id_overflow){w.count_complete=false;w.count_truncated=true;}
  result.work.push_back(std::move(w));
 }
}
V work_value(const Work& w){return O{{"name",w.name},{"thread_role",w.role},{"observed_calls",w.observed},
 {"complete_calls",w.complete},{"call_count_lower_bound",w.observed},{"count_truncated",w.count_truncated},{"count_status",w.count_complete?"observed":"partial"},{"inclusive_wall_ns",w.wall},
 {"inclusive_running_ns",w.running},{"exclusive_running_ns",w.exclusive},
 {"exclusive_running_per_call_ns",w.cpu_complete&&w.complete>0?V(double(perfsage::microsecond_ns(w.exclusive/w.complete))):V()},
 {"unit_cost_status",w.complete==0?"zero_calls":w.cpu_complete?"observed":"partial"},{"distribution_status","not_retained"}};}
void collect_thread(Measurement& m,const ScopeEvidence& e,const char* role){if(m.thread_count==m.threads.size()){++m.threads_omitted;return;}auto& t=m.threads[m.thread_count++];
 t.tid=e.scope.tid;t.role=role;t.states=e.states_ns;t.unknown=e.unknown_ns;t.complete=scheduler_complete(e);t.requested=i64(field(e.metadata,"coverage"),"requested_ns",-1);}
Measurement measure(const SourceEntry& source,const ScopeDescriptor& scope,FoundationQueries& query,const ControlView& control,const ComparisonFrameWorkIndex& index){
 Measurement out;ScopeRequest r;r.source_index=scope.source_index;r.tid=scope.tid;r.profile="comparison_basic";
 r.ranges={{scope.tid,scope.start_ns,scope.end_ns}};r.identity=O{{"purpose","comparison_foundation"}};
 auto original=query.query(r);if(!original)return out;
 ComparisonFrameWork joint;
 if(text(field(scope.observation,"scope"),"platform")=="unknown"){joint.attempted=true;joint.status="platform_identity_unavailable";joint.main_evidence=original;}
 else joint=query_comparison_frame_work(source,scope,*original,query,control,index);
 const auto main=joint.main_evidence?joint.main_evidence:original;
 out.status=scheduler_complete(*main)?"observed":"partial";out.reason=out.status=="observed"?"":"scheduler_coverage_incomplete";
 out.states=main->states_ns;out.unknown=main->unknown_ns;out.additive=true;collect_thread(out,*main,"main");
 if(joint.ready){
  if(text(joint.responsibility,"accounting")=="responsibility_path"){
   out.basis="responsibility_path";for(const auto& component:joint.components){if(!component.evidence){out.status="partial";out.additive=false;continue;}
    for(std::size_t i=0;i<5;++i)add(out.states[i],component.evidence->states_ns[i]);add(out.unknown,component.evidence->unknown_ns);
    if(!scheduler_complete(*component.evidence))out.status="partial";collect_thread(out,*component.evidence,"render");collect_work(out,source,*component.evidence,"render",control);}
  }else{out.basis="thread_facts_not_additive";out.status="partial";out.reason="overlapping_thread_facts_not_additive";out.additive=false;
   for(const auto& component:joint.components)if(component.evidence){collect_thread(out,*component.evidence,"render");collect_work(out,source,*component.evidence,"render",control);}}
 }else if(joint.attempted&&joint.status!="not_applicable"&&joint.status!="no_complete_post_and_wait"){
  out.status="partial";out.reason=joint.status;out.additive=false;
 }
 collect_work(out,source,*main,"main",control);return out;
}
const V* operation_row(const ComparisonPlan& comparisons,const FrameDirectoryRow& f){
 for(const auto& row:comparisons.operation_bindings.items())
  if(int_at(row,"source_index").value_or(-1)==I(f.source_index)&&
     int_at(row,"thread_id").value_or(-1)==f.tid&&
     int_at(row,"start_ns").value_or(-1)==f.start_ns&&int_at(row,"end_ns").value_or(-1)==f.end_ns)return &row;
 return nullptr;
}
V states_value(const Measurement& m){if(!m.additive)return V();O states;for(std::size_t i=0;i<5;++i)states[kStates[i]]=m.states[i];return states;}
V frame_ref(const SourceEntry& source,const FrameDirectoryRow& f,I start,I end){return O{{"source_id",small(field(source.descriptor,"source_id"))},
 {"source_index",I(f.source_index)},{"source_revision",small(field(source.descriptor,"sha256"))},{"side",small(field(source.descriptor,"side"))},{"thread_id",f.tid},{"frame_identity",f.frame_identity},
 {"source_call",f.source_call},{"platform",frame_platform(source,f)},{"start_ns",start},{"end_ns",end}};}
V row_value(const SourceEntry& source,const FrameDirectoryRow& f,I start,I end,const Measurement& m,const V& binding,const V* operation){
 A threads;for(std::size_t n=0;n<m.thread_count;++n){const auto& t=m.threads[n];O states;for(std::size_t i=0;i<5;++i)states[kStates[i]]=t.states[i];threads.emplace_back(O{{"thread_id",t.tid},{"thread_role",t.role},{"status",t.complete?"observed":"partial"},{"requested_ns",t.requested>=0?V(t.requested):V()},{"states_ns",std::move(states)},{"unknown_ns",t.unknown}});}
 A works;for(const auto& w:m.work)works.emplace_back(work_value(w));O operation_scope;
 if(operation)for(const auto* name:{"application","test_case_name","test_case_execution_id","operation_id","operation_name"})operation_scope[name]=small(field(field(*operation,"scope"),name));
 return O{{"thread_measurements",std::move(threads)},{"thread_measurements_omitted",m.threads_omitted},{"operation_scope",operation_scope.empty()?V():V(std::move(operation_scope))},{"measurement_id",measurement_id(binding,f,start,end)},
 {"frame_ref",frame_ref(source,f,start,end)},{"observation_id",V()},{"status",m.status},{"basis",m.basis},
 {"reason",m.reason.empty()?V():V(m.reason)},{"wall_ns",end-start},{"states_ns",states_value(m)},
 {"unknown_ns",m.additive?V(m.unknown):V()},{"work",std::move(works)},{"work_omitted",m.omitted}};
}
std::size_t row_bytes(const Measurement& m,std::size_t strings){return object_cost(17,strings)+object_cost(10)+object_cost(5)+m.thread_count*(object_cost(6)+object_cost(5))+object_cost(5)+m.work.size()*object_cost(14)+m.work.size()*sizeof(V)*2;}
std::size_t row_strings(const SourceEntry& source,const Measurement& m,const V& binding,const V* operation){
 std::size_t n=1024+text(binding,"unit_identity").size()*2+small(field(binding,"analysis_fingerprint")).text().size()*2+small(field(binding,"configuration_ref")).text().size()*2+small(field(source.descriptor,"source_id")).text().size()*2;
 if(operation)for(const auto* name:{"application","test_case_name","test_case_execution_id","operation_id","operation_name"}){const auto& v=field(field(*operation,"scope"),name);if(short_string(v))n+=string_cost(v.text().size());}
 n+=m.thread_count*256;for(const auto& w:m.work)n+=384+string_cost(w.name.size());return n;
}
V comparable(const SourceEntry& target,const SourceEntry& baseline){
 O dimensions;A reasons;const auto& a=field(target.descriptor,"comparison_scope");const auto& b=field(baseline.descriptor,"comparison_scope");
 for(const auto* key:{"hardware","workload","clock_duration_semantics"}){
  const auto& x=field(a,key);const auto& y=field(b,key);const bool known=!x.null()&&!y.null()&&short_string(x)&&short_string(y);
  const bool same=known&&x.text()==y.text();dimensions[key]=!known?"unknown":same?"equal":"different";
  if(!known)reasons.emplace_back(std::string(key)+"_missing");else if(!same)reasons.emplace_back(std::string(key)+"_different");
 }
 return O{{"status",reasons.empty()?"comparable":"incomparable"},{"dimensions",std::move(dimensions)},{"reasons",std::move(reasons)}};
}
const V* find_detail(const A& rows,std::size_t source,I tid,I start,I end){for(const auto& row:rows){const auto& f=field(row,"frame_ref");
 if(i64(f,"source_index",-1)==I(source)&&i64(f,"thread_id")==tid&&i64(f,"start_ns")==start&&i64(f,"end_ns")==end)return &row;}return nullptr;}
V compare_rows(const V* target,const V* baseline,const SourceSet& sources,const V& match,const std::string& ref){
 V comparison=O{{"schema","work-measurement-comparison/1"},{"comparison_ref",ref},{"status","unmeasured"},
 {"observation_refs",O{{"target",small(field(match,"target_observation_id"))},{"baseline",small(field(match,"baseline_observation_id"))}}},
 {"measurement_refs",O{{"target",target?copy(get(*target,"measurement_id")):V()},{"baseline",baseline?copy(get(*baseline,"measurement_id")):V()}}},
 {"matching",O{{"status",copy(get(match,"status"))},{"quality",copy(get(match,"quality"))},{"method",copy(get(match,"match_basis"))}}},
 {"comparability",O{{"status","unknown"},{"reasons",A{V("measurement_detail_unavailable")}}}},
 {"state_delta_ns",V()},{"work_differences",A{}},{"causal_claim",false}};
 if(has(match,"selection_tier"))comparison["matching"]["selection_tier"]=match.at("selection_tier");
 if(!target||!baseline)return comparison;
 const I ti=i64(field(*target,"frame_ref"),"source_index",-1),bi=i64(field(*baseline,"frame_ref"),"source_index",-1);
 if(ti<0||bi<0||std::uint64_t(ti)>=sources.entries.size()||std::uint64_t(bi)>=sources.entries.size())throw std::invalid_argument("comparison measurement source reference is invalid");
 const auto comparability=comparable(sources.entries.at(std::size_t(ti)),sources.entries.at(std::size_t(bi)));comparison["comparability"]=comparability;
 const bool complete=text(*target,"status")=="observed"&&text(*baseline,"status")=="observed";
 const bool can_compare=text(comparability,"status")=="comparable";
 comparison["status"]=complete?"observed":"partial";
 if(complete&&can_compare){O delta;for(const auto* state:kStates)delta[state]=i64(field(*target,"states_ns"),state)-i64(field(*baseline,"states_ns"),state);comparison["state_delta_ns"]=std::move(delta);}
 const auto* tw=array(get(*target,"work"));const auto* bw=array(get(*baseline,"work"));if(!tw||!bw)return comparison;
 // Both bounded work lists have at most four rows. Missing kinds are zero only
 // when both complete lists were retained and the relevant call data observed.
 A differences;std::array<const V*,8> kinds{};std::size_t nk=0;
 for(const auto& w:*tw)kinds[nk++]=&w;
 for(const auto& w:*bw){bool exists=false;for(std::size_t j=0;j<nk;++j)if(text(*kinds[j],"name")==text(w,"name")&&text(*kinds[j],"thread_role")==text(w,"thread_role")){exists=true;break;}if(!exists&&nk<kinds.size())kinds[nk++]=&w;}
 for(std::size_t k=0;k<nk;++k){const auto& work=*kinds[k];const V* t=nullptr;const V* b=nullptr;
  for(const auto& w:*tw)if(text(work,"name")==text(w,"name")&&text(work,"thread_role")==text(w,"thread_role")){t=&w;break;}
  for(const auto& w:*bw)if(text(work,"name")==text(w,"name")&&text(work,"thread_role")==text(w,"thread_role")){b=&w;break;}
  const bool tzero=!t&&i64(*target,"work_omitted")==0&&text(*target,"status")!="unmeasured";
  const bool bzero=!b&&i64(*baseline,"work_omitted")==0&&text(*baseline,"status")!="unmeasured";
  const bool counts=(t?text(*t,"count_status")=="observed":tzero)&&(b?text(*b,"count_status")=="observed":bzero);
  const auto ta=t?num_at(*t,"exclusive_running_per_call_ns"):std::optional<double>{};const auto ba=b?num_at(*b,"exclusive_running_per_call_ns"):std::optional<double>{};
  differences.emplace_back(O{{"name",copy(get(work,"name"))},{"thread_role",copy(get(work,"thread_role"))},
   {"target_calls",t?copy(get(*t,"observed_calls")):tzero?V(0):V()},{"baseline_calls",b?copy(get(*b,"observed_calls")):bzero?V(0):V()},
   {"call_delta",counts?V((t?i64(*t,"observed_calls"):0)-(b?i64(*b,"observed_calls"):0)):V()},
   {"target_cpu_per_call_ns",ta?V(*ta):V()},{"baseline_cpu_per_call_ns",ba?V(*ba):V()},
   {"cpu_per_call_delta_ns",can_compare&&ta&&ba?V(*ta-*ba):V()},
   {"count_delta_status",counts?"observed":"partial"},{"cpu_per_call_delta_status",!can_compare?"incomparable":ta&&ba?"observed":"partial"},
   {"status",!can_compare?"incomparable":counts&&ta&&ba?"observed":"partial"}});
 }comparison["work_differences"]=std::move(differences);return comparison;
}
bool value_cost(const V& value,std::size_t& bytes,std::size_t& strings,unsigned depth=0){
 if(depth>12)return false;
 bytes+=sizeof(V)+64;
 if(const auto* str=std::get_if<std::string>(&value.data)){if(str->size()>2048)return false;bytes+=string_cost(str->size());strings+=string_cost(str->size());}
 else if(const auto* arr=std::get_if<A>(&value.data)){if(arr->size()>32)return false;bytes+=2*arr->size()*sizeof(V);for(const auto& v:*arr)if(!value_cost(v,bytes,strings,depth+1))return false;}
 else if(const auto* obj=std::get_if<O>(&value.data)){if(obj->size()>32)return false;bytes+=obj->size()*(sizeof(O::value_type)+6*sizeof(void*)+64);for(const auto& f:*obj){strings+=string_cost(f.first.size());bytes+=string_cost(f.first.size());if(!value_cost(f.second,bytes,strings,depth+1))return false;}}
 return bytes<=kDerivedCap&&strings<=kStringCap;
}
} // namespace m03_detail

void measure_comparison_population(const SourceSet& sources,const ScopePlan& plan,const EvidenceSet& evidence,
 ComparisonPlan& comparisons,ScopeQueryPort& raw_query,const V& frozen_selection,const V& binding,
 V& budget_state,const ControlView& control){
 using namespace m03_detail;check_cancelled(control);
 if(text(frozen_selection,"kind")=="fence-gap")return;
 // A single-source task is not silently expanded into a normal-population
 // investigation. Failed baseline descriptors still express an explicit side.
 const bool requested=std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& s){return first_string(s.descriptor,{"side","role"})=="baseline";});
 if(!requested)return;
 Quota quota(comparisons.audit_reservation);
 // Fixed summary, transient four-work scratch and caller's three contract
 // copies are prepaid before any new Value/tree/index is allocated.
 if(!quota.take(12*1024,2048,kLiveDocuments))return;
 RangeIndex ranges(plan,frozen_selection,quota);I eligible=0;Key previous{};bool seen=false;
 if(plan.frames)for(const auto& f:plan.frames->rows){check_cancelled(control);if(f.end_ns<=f.start_ns||f.source_index>=sources.entries.size())throw std::invalid_argument("invalid foundation FrameDirectory row");
  const auto k=key(f);if(seen&&k==previous)continue;if(seen&&k<previous)throw std::invalid_argument("foundation FrameDirectory must retain source/thread/source-call order");previous=k;seen=true;if(ranges.select(f).eligible&&plan.comparison_detail_required(std::size_t(&f-plan.frames->rows.data())))add(eligible,1);}
 FoundationQueries query(raw_query,evidence,control,quota,eligible);
 using DetailKey=std::tuple<std::size_t,I,I,I>;std::array<DetailKey,8> important{};std::array<ComparisonItem*,4> selected_items{};std::array<const V*,4> selected_matches{};std::size_t ni=0,nt=0;I formal_pairs=0;
 const auto* matching=get(comparisons.contract,"frame_matching");const auto* references=matching?array(get(*matching,"baseline_references")):nullptr;
 const auto* formal_rows=matching?array(get(*matching,"rows")):nullptr;
 if(formal_rows)for(const auto& match:*formal_rows){if(text(match,"status")=="unmatched")continue;++formal_pairs;
  if(nt>=selected_items.size())continue;
  const ScopeDescriptor* scope_ptr=nullptr;for(const auto& scope:plan.scopes)if(observation_id(scope.observation)==text(match,"target_observation_id")){scope_ptr=&scope;break;}
  if(!scope_ptr)continue;const auto& scope=*scope_ptr;const FrameLink* selected=nullptr;bool multiple=false;
  for(const auto& link:scope.frame_links)if(link.tid==scope.tid){if(selected)multiple=true;selected=&link;}
  if(!selected||multiple)continue;
  const V* reference=nullptr;if(references)for(const auto& ref:*references)if(text(ref,"observation_id")==text(match,"baseline_observation_id")){reference=&ref;break;}
  if(!reference)continue;std::size_t baseline_source=sources.entries.size();const auto sid=text(*reference,"source_id");
  for(std::size_t i=0;i<sources.entries.size();++i)if(text(sources.entries.at(i).descriptor,"source_id")==sid){baseline_source=i;break;}
  const I start=i64(*reference,"start_ns"),end=i64(*reference,"end_ns"),tid=i64(*reference,"thread_id");
  if(baseline_source==sources.entries.size()||end<=start)continue;
  important[ni++]={scope.source_index,scope.tid,selected->start_ns,selected->end_ns};important[ni++]={baseline_source,tid,start,end};
  for(auto& item:comparisons.items)if(item.target_scope==scope.ordinal){selected_items[nt]=&item;break;}
  selected_matches[nt++]=&match;
 }
 std::size_t target_detail_bytes=0,target_detail_strings=0,baseline_detail_bytes=0,baseline_detail_strings=0;
 Counts target,baseline,unknown;I unavailable_sources=0,source_omitted=0,row_omitted=0,work_omitted=0;
 I ta=0,tu=0,ba=0,bu=0;
 ComparisonFrameWorkIndexBudget index_budget;std::shared_ptr<const ComparisonFrameWorkIndex> index;
 A source_rows,rows;Counts current;std::size_t source_summary_bytes=0,source_summary_strings=0;
 auto source_admit=[&](std::size_t bytes,std::size_t strings){const auto before_b=quota.bytes,before_s=quota.strings;
  if(source_rows.size()>=32||bytes*kLiveDocuments+12*strings+256>32*1024-source_summary_bytes||strings*kLiveDocuments>4096-source_summary_strings)return false;
  if(!quota.take(bytes,strings,kLiveDocuments))return false;source_summary_bytes+=quota.bytes-before_b;source_summary_strings+=quota.strings-before_s;return true;};std::size_t current_source=(std::numeric_limits<std::size_t>::max)();
 auto flush=[&](){if(current_source>=sources.entries.size())return;const auto& src=sources.entries.at(current_source);
  const auto id=small(field(src.descriptor,"source_id"));const auto side=small(field(src.descriptor,"side"));
  const auto sl=string_cost(id.text().size())+string_cost(side.text().size())+512;
  if(source_admit(object_cost(6)+object_cost(8)+sl,sl))source_rows.emplace_back(O{{"source_index",I(current_source)},{"source_id",id},{"side",side},
   {"status",src.store?(current.eligible?"observed":"no_authorized_frames"):"unavailable"},{"population",current.project()}});else ++source_omitted;current=Counts{};};
 // Source inventory and measurements retain different status axes. An absent
 // Store can never contribute a zero normal/anomaly/CPU population.
 for(std::size_t si=0;si<sources.entries.size();++si){const auto& s=sources.entries.at(si);const auto side=first_string(s.descriptor,{"side","role"});
  if(side=="target"){if(s.store)++ta;else ++tu;}else if(side=="baseline"){if(s.store)++ba;else ++bu;}
  if(!s.store){++unavailable_sources;const auto id=small(field(s.descriptor,"source_id"));const auto side_value=small(field(s.descriptor,"side"));const auto strings=source_stub_strings(id,side_value,"unavailable");
   if(source_admit(object_cost(5)+strings,strings))source_rows.emplace_back(O{{"source_index",I(si)},{"source_id",id},{"side",side_value},{"status","unavailable"},{"population",V()}});else ++source_omitted;}
 }
 seen=false;
 if(plan.frames)for(const auto& f:plan.frames->rows){check_cancelled(control);if(f.end_ns<=f.start_ns||f.source_index>=sources.entries.size())throw std::invalid_argument("invalid foundation FrameDirectory row");
  const auto k=key(f);if(seen&&k==previous)continue;if(seen&&k<previous)throw std::invalid_argument("foundation FrameDirectory must retain source/thread/source-call order");previous=k;seen=true;const auto selected=ranges.select(f);if(!selected.eligible)continue;
  if(current_source!=f.source_index){flush();index.reset();current_source=f.source_index;}
  const bool count_only=!plan.comparison_detail_required(std::size_t(&f-plan.frames->rows.data()));
  const auto side=first_string(sources.entries.at(f.source_index).descriptor,{"side","role"});auto& population=side=="target"?target:side=="baseline"?baseline:unknown;
  population.inventory(f);current.inventory(f);Measurement measured;
  if(count_only){population.measured("count_only");current.measured("count_only");continue;}
  const auto source=sources.acquire(f.source_index);
  if(source.store&&!index)index=make_comparison_frame_work_index(source,index_budget,control);
  if(!source.store)measured.reason="source_facts_unavailable";
  else if(selected.disjoint)measured.reason="disjoint_authorized_frame";
  else{
   ScopeDescriptor scope;scope.source_index=f.source_index;scope.tid=f.tid;scope.start_ns=selected.start;scope.end_ns=selected.end;scope.purpose="comparison_foundation";
   scope.frame_links={{f.tid,f.frame_identity,selected.start,selected.end,"main"}};scope.observation=O{{"scope",O{{"platform",frame_platform(source,f)}}}};
   query.begin_frame();measured=measure(source,scope,query,control,*index);
   if(selected.start!=f.start_ns||selected.end!=f.end_ns){measured.status="partial";measured.reason="frame_clipped_to_authorized_scope";}
  }
  population.measured(measured.status);current.measured(measured.status);add(work_omitted,measured.omitted);
  bool priority=formal_pairs==0;for(std::size_t j=0;j<ni;++j)priority|=important[j]==DetailKey{f.source_index,f.tid,selected.start,selected.end};
  const auto* op=operation_row(comparisons,f);const auto strings=row_strings(source,measured,binding,op);const auto bytes=row_bytes(measured,strings);
  auto& detail_bytes=side=="baseline"?baseline_detail_bytes:target_detail_bytes;auto& detail_strings=side=="baseline"?baseline_detail_strings:target_detail_strings;
  // Each side may spend only one quarter of the optional detail allowance; early
  // target rows cannot consume the future baseline's entire row budget.
  const bool side_room=bytes*kLiveDocuments<=kDerivedCap/4-detail_bytes&&strings*kLiveDocuments<=kStringCap/4-detail_strings;
  if(priority&&side_room&&short_string(field(binding,"unit_identity"))&&quota.take(bytes,strings,kLiveDocuments)){
   detail_bytes+=bytes*kLiveDocuments;detail_strings+=strings*kLiveDocuments;
   rows.emplace_back(row_value(source,f,selected.start,selected.end,measured,binding,op));}else ++row_omitted;
 }
 flush();index.reset();
 if(plan.frames){std::size_t cursor=0;for(std::size_t si=0;si<sources.entries.size();++si){check_cancelled(control);if(!sources.entries.at(si).store)continue;
   while(cursor<plan.frames->rows.size()&&plan.frames->rows[cursor].source_index<si)++cursor;bool any=false;
   for(auto at=cursor;at<plan.frames->rows.size()&&plan.frames->rows[at].source_index==si;++at)if(ranges.select(plan.frames->rows[at]).eligible){any=true;break;}
   if(!any){const auto id=small(field(sources.entries.at(si).descriptor,"source_id"));const auto side_value=small(field(sources.entries.at(si).descriptor,"side"));const char* status=ranges.complete?"no_authorized_frames":"range_index_unavailable";const auto ss=source_stub_strings(id,side_value,status);
    if(source_admit(object_cost(5)+ss,ss))source_rows.emplace_back(O{{"source_index",I(si)},{"source_id",id},{"side",side_value},
      {"status",status},{"population",V()}});else ++source_omitted;}
  }}
 A paired_comparisons;I paired_omitted=formal_pairs;
 // No per-frame metadata is kept in EvidenceSet: query buffers are released at
 // each iteration, while original source/fact indexes retain their old owner.
 for(std::size_t ticket=0;ticket<nt;++ticket){check_cancelled(control);auto* item=selected_items[ticket];const auto* match=selected_matches[ticket];
  const auto& target_key=important[ticket*2];const auto& baseline_key=important[ticket*2+1];
  const V* t=find_detail(rows,std::get<0>(target_key),std::get<1>(target_key),std::get<2>(target_key),std::get<3>(target_key));
  const V* b=find_detail(rows,std::get<0>(baseline_key),std::get<1>(baseline_key),std::get<2>(baseline_key),std::get<3>(baseline_key));
  const auto baseline_id=text(*match,"baseline_observation_id");
  const auto ref="cmp:"+text(binding,"unit_identity")+":"+small(field(binding,"analysis_fingerprint")).text()+":"+small(field(binding,"configuration_ref")).text()+":"+kRevision+":"+text(*match,"target_observation_id")+":"+baseline_id;
  // Pair summaries are also prepaid. Optional exhaustion leaves the original
  // comparison intact rather than forging a normal/excluded measurement.
  const auto* tw=t?array(get(*t,"work")):nullptr;const auto* bw=b?array(get(*b,"work")):nullptr;const std::size_t kinds=(tw?tw->size():0)+(bw?bw->size():0);
  const std::size_t pair_strings=2048+ref.size()*2+kinds*512;
  if(quota.take(object_cost(16)+kinds*object_cost(12)+pair_strings,pair_strings,kLiveDocuments)){
   auto detail=compare_rows(t,b,sources,*match,ref);
   detail["source_refs"]=O{{"target",small(field(sources.entries.at(std::get<0>(target_key)).descriptor,"source_id"))},{"baseline",small(field(sources.entries.at(std::get<0>(baseline_key)).descriptor,"source_id"))}};
   // The full small comparison has one authority. Business findings receive
   // only its reference/status; global/report consume this same saved array.
   if(item)item->comparison["work_measurement_comparison"]=O{{"schema","work-measurement-comparison/1"},{"comparison_ref",ref},{"status",field(detail,"status")}};
   paired_comparisons.emplace_back(std::move(detail));--paired_omitted;
  }
 }
 V fixed_binding=O{{"measurement_revision",kRevision}};for(const auto* name:{"unit_identity","analysis_fingerprint","configuration_ref","implementation_revision"})fixed_binding[name]=small(field(binding,name));
 const bool full=ranges.complete&&ta>0&&ba>0&&target.eligible>0&&baseline.eligible>0&&target.partial==0&&baseline.partial==0&&target.unmeasured==0&&baseline.unmeasured==0&&unavailable_sources==0;
 auto side_population=[&](const Counts& counts,I available,I missing){V out=counts.project();
  if(!ranges.complete||(available==0&&missing>0))for(auto& f:std::get<O>(out.data))f.second=V();
  out["coverage_status"]=!ranges.complete?"unmeasured":missing>0?available>0?"partial":"unmeasured":counts.eligible==0?"unmeasured":"observed";out["available_sources"]=available;out["unavailable_sources"]=missing;return out;};
 const I count_only=I(std::count(plan.comparison_count_only_frames.begin(),plan.comparison_count_only_frames.end(),std::uint8_t(1)));
 V summary=O{{"schema",kRevision},{"measurement_policy","target-operation-demand/1"},{"count_only_frames",count_only},{"status",full?"observed":eligible?"partial":count_only?"count_only":"unmeasured"},{"binding",std::move(fixed_binding)},
  {"population",O{{"target",side_population(target,ta,tu)},{"baseline",side_population(baseline,ba,bu)},{"unavailable_sources",unavailable_sources},{"unknown_side_frames",unknown.eligible}}},
  {"sources",std::move(source_rows)},{"measurements",std::move(rows)},{"pair_comparisons",std::move(paired_comparisons)},{"query_budget",query.project(eligible)},
  {"completeness",O{{"measurement_rows_omitted",row_omitted},{"source_rows_omitted",source_omitted},{"work_rows_omitted",work_omitted},
    {"optional_rows_complete",row_omitted==0&&source_omitted==0&&work_omitted==0&&paired_omitted==0},{"eligible_pair_comparisons",formal_pairs},{"omitted_pair_comparisons",paired_omitted},{"authorized_range_index_complete",ranges.complete}}},
  {"causal_claim",false}};
 comparisons.measurement_reservation.derived_bytes=quota.bytes;comparisons.measurement_reservation.string_bytes=quota.strings;
 summary["index_cost"]=O{{"peak_bytes",I(index_budget.peak_bytes)},{"live_bytes_after",I(index_budget.live_bytes)},{"limit_bytes",I(ComparisonFrameWorkIndexBudget::limit_bytes)}};
 summary["reservation"]=O{{"derived_bytes",I(quota.bytes)},{"string_bytes",I(quota.strings)},{"live_document_copies",I(kLiveDocuments)}};
 comparisons.contract["comparison_measurements"]=std::move(summary);
 // Replace this stage's receipt on deterministic retry; never trust it as a
 // grant, never add its consumed counters to a new frozen-frame grant.
 budget_state["comparison_foundation"]=query.project(eligible);
}
} // namespace perfsage::unit::operation_analysis
namespace perfsage::unit {
static Value reduce_comparison_measurements_impl(std::size_t count,
 const std::function<ComparisonMeasurementUnitView(std::size_t,Value&)>& read,
 EvidenceMemoryReservation& measurement_reservation,const EvidenceMemoryReservation& prior,
 const ControlView& control,ComparisonPopulationProof proof){
 using namespace operation_analysis;using namespace operation_analysis::m03_detail;
 if(count==0)return V();Quota quota(prior,measurement_reservation);if(!quota.take(12*1024,2048,kLiveDocuments))return V();
 struct Aggregate {
  Counts counts;I available=0,unavailable=0;bool missing=false;
  void consume(const V& v){
   const auto collect=[&](const char* key,I& amount){const auto n=int_at(v,key);if(!n||*n<0)missing=true;else add(amount,*n);};
   collect("eligible_frames",counts.eligible);collect("observed_frames",counts.observed);collect("partial_frames",counts.partial);collect("unmeasured_frames",counts.unmeasured);
   collect("normal_frames",counts.normal);collect("anomaly_frames",counts.anomaly);collect("detection_unknown_frames",counts.unknown);collect("available_sources",available);collect("unavailable_sources",unavailable);
   if(text(v,"coverage_status")!="observed")missing=true;
  }
  V project(bool legacy)const{V out=counts.project();const bool unknown=missing||legacy||unavailable>0;
   if(unknown&&available==0)for(auto& f:std::get<O>(out.data))f.second=V();
   out["available_sources"]=available;out["unavailable_sources"]=unavailable;out["coverage_status"]=unknown?available>0?"partial":"unmeasured":counts.eligible?"observed":"unmeasured";return out;}
 } target_total,baseline_total;
 I missing_sources=0;
 A refs,pairs;I eligible=0,unavailable=0,omitted=0,legacy=0,pair_eligible=0,pair_omitted=0,pair_ambiguities=0;
 const auto projected_counts=[](const V& source){O out;for(const auto* key:{"eligible_frames","observed_frames","partial_frames","unmeasured_frames","normal_frames","anomaly_frames","detection_unknown_frames","available_sources","unavailable_sources"}){
   const auto* value=get(source,key);out[key]=value&&std::holds_alternative<I>(value->data)?*value:V();}
  const auto& coverage=field(source,"coverage_status");out["coverage_status"]=short_string(coverage)?coverage:V();return V(std::move(out));};
 for(std::size_t i=0;i<count;++i){check_cancelled(control);V lease;const auto input=read(i,lease);if(!input.measurements||text(*input.measurements,"schema")!=kRevision){++legacy;continue;}++eligible;
  const auto& document=*input.measurements;
  if(proof==ComparisonPopulationProof::source_disjoint_units_verified){const auto& p=field(document,"population");target_total.consume(field(p,"target"));baseline_total.consume(field(p,"baseline"));
   const auto missing=int_at(p,"unavailable_sources");if(missing&&*missing>=0)add(missing_sources,*missing);else{target_total.missing=true;baseline_total.missing=true;}}
  const auto& unit=field(field(document,"binding"),"unit_identity");
  const auto* asset=input.unit_asset_reference;
  const bool completed=asset&&text(*asset,"schema")=="completed-frame-result-reference/1";
  const bool available=asset&&(text(*asset,"schema")=="native-analysis-unit-reference/1"||completed)&&
   short_string(unit)&&short_string(field(*asset,"unit_identity"))&&field(*asset,"unit_identity").text()==unit.text()&&std::holds_alternative<std::string>(field(*asset,"path").data)&&std::get<std::string>(field(*asset,"path").data).size()<=4096&&
   (completed?(short_string(field(*asset,"request_identity"))&&short_string(field(*asset,"header_sha256"))):short_string(field(*asset,"sha256")));
  if(!available)++unavailable;
  if(const auto* native_pairs=array(get(document,"pair_comparisons")))for(const auto& pair:*native_pairs){check_cancelled(control);++pair_eligible;
   std::size_t bytes=object_cost(2),strings=string_cost(short_string(unit)?unit.text().size():0)+128;
   if(!short_string(unit)||text(pair,"schema")!="work-measurement-comparison/1"||!value_cost(pair,bytes,strings)||!quota.take(bytes,strings,kLiveDocuments)){++pair_omitted;continue;}
   const auto& target=field(field(pair,"observation_refs"),"target");bool duplicate=false;
   for(auto& previous:pairs)if(short_string(target)&&field(field(previous,"observation_refs"),"target").text()==target.text()&&field(field(previous,"source_refs"),"target").text()==field(field(pair,"source_refs"),"target").text()){
    previous["target_reference_status"]="ambiguous_across_units";duplicate=true;}
   if(duplicate)++pair_ambiguities;
   V saved=pair;saved["unit_ref"]=unit;saved["target_reference_status"]=duplicate?"ambiguous_across_units":"unique";pairs.emplace_back(std::move(saved));
  }
  // Only fixed counts and a bounded real asset reference are copied. Input
  // receipts, original business rows and complete unit details are borrowed.
  std::size_t strings=2048+(short_string(unit)?unit.text().size()*2:0)+(available?field(*asset,"path").text().size()*2+field(*asset,"sha256").text().size()*2:0);
  std::size_t bytes=object_cost(7)+2*object_cost(10)+object_cost(4)+strings;
  if(completed){
   // Final-result locators have known scalar fields, not a legacy receipt
   // envelope. Charge their actual bounded values with the same caps/copies.
   strings=3*string_cost(64)+2*string_cost(unit.text().size()); // schema, section, reference status, unit refs.
   for(const auto* value:{&field(document,"status"),
       &field(field(field(document,"population"),"target"),"coverage_status"),
       &field(field(field(document,"population"),"baseline"),"coverage_status")})
    if(short_string(*value))strings+=string_cost(value->text().size());
   if(available)for(const auto* key:{"path","request_identity","header_sha256"})
    strings+=string_cost(field(*asset,key).text().size());
   bytes=object_cost(6)+object_cost(4)+2*object_cost(10)+object_cost(5)+strings;
  }
  if(!short_string(unit)||refs.size()>=1024||!quota.take(bytes,strings,kLiveDocuments)){++omitted;continue;}
  const auto& population=field(document,"population");V summary=O{{"status",small(field(document,"status"))},
   {"target",projected_counts(field(population,"target"))},{"baseline",projected_counts(field(population,"baseline"))},
   {"unavailable_sources",small(field(population,"unavailable_sources"))}};
  V reference=O{{"unit_ref",unit},{"status",available?"available":"unavailable"},{"unit_summary",std::move(summary)},
   {"asset_ref",available?V(O{{"schema","native-analysis-unit-reference/1"},{"path",field(*asset,"path")},{"sha256",field(*asset,"sha256")},{"unit_identity",unit}}):V()},
   {"section",available?V("/analysis/comparison_contract/comparison_measurements"):V()}};
  if(available&&completed)reference["asset_ref"]=O{{"schema","completed-frame-result-reference/1"},
    {"path",field(*asset,"path")},{"request_identity",field(*asset,"request_identity")},
    {"header_sha256",field(*asset,"header_sha256")},{"unit_identity",unit}};
  refs.emplace_back(std::move(reference));
 }
 if(eligible==0)return V();
 measurement_reservation={quota.bytes,quota.strings};
 // Only the existing reducer's post-validation proof may combine population
 // counters. This token neither proves workload equality nor causal attribution.
 const bool verified=proof==ComparisonPopulationProof::source_disjoint_units_verified;
 const bool full=verified&&legacy==0&&!target_total.missing&&!baseline_total.missing&&missing_sources==0&&
  target_total.counts.eligible>0&&baseline_total.counts.eligible>0&&target_total.counts.partial==0&&baseline_total.counts.partial==0&&target_total.counts.unmeasured==0&&baseline_total.counts.unmeasured==0;
 V population=verified?V(O{{"target",target_total.project(legacy!=0)},{"baseline",baseline_total.project(legacy!=0)},{"unavailable_sources",missing_sources},{"unknown_side_frames",V()}}):V();
 return O{{"schema",kRevision},{"status",full?"observed":"partial"},{"scope","unit_asset_references"},
  {"population",std::move(population)},{"population_aggregation",verified?"verified_disjoint_source_inventory":"not_aggregated_no_disjointness_proof"},{"unit_refs",std::move(refs)},{"pair_comparisons",std::move(pairs)},
  {"eligible_units",eligible},{"unavailable_units",unavailable},{"omitted_units",omitted},{"not_recorded_units",legacy},
  {"completeness",O{{"unit_refs_complete",omitted==0&&unavailable==0&&legacy==0},{"population_complete",full},{"eligible_pair_comparisons",pair_eligible},{"omitted_pair_comparisons",pair_omitted},{"pair_reference_ambiguities",pair_ambiguities}}},
  {"reservation",O{{"derived_bytes",I(quota.bytes)},{"string_bytes",I(quota.strings)},{"live_document_copies",I(kLiveDocuments)}}},
  {"causal_claim",false}};
}
Value reduce_comparison_measurements(const std::vector<ComparisonMeasurementUnitView>& units,
 EvidenceMemoryReservation& reservation,const EvidenceMemoryReservation& prior,
 const ControlView& control,ComparisonPopulationProof proof){
 return reduce_comparison_measurements_impl(units.size(),[&](std::size_t i,Value&){return units[i];},
     reservation,prior,control,proof);
}
} // namespace perfsage::unit
