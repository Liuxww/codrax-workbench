#include "unit_operations_detail.h"
#include "unit_frame_matching.h"
#include "unit_business.h"

#include <map>
#include <numeric>

namespace perfsage::unit::operation_analysis {
namespace {
const std::array<const char*,5> kStates{{"running","runnable","sleep","d","io"}};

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
    if(!evidence||evidence->unknown_ns!=0)return false;
    const auto* coverage=get(evidence->metadata,"coverage");
    return coverage&&truthy(get(*coverage,"complete"));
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
    using Measurements=std::array<std::int64_t,6>;
    std::map<std::string,Measurements> target_values;
    std::set<std::string> names;
    for(std::size_t i=0;i<target.names.size;++i) {
        const auto& name=target.names.data[i];const auto* values=target.function_loads.data+i*6;
        names.insert(name);std::copy(values,values+6,target_values[name].begin());
    }
    std::vector<std::map<std::string,Measurements>> baseline_values;
    baseline_values.reserve(baselines.size());
    for(const auto* base:baselines) {
        auto& values_by_name=baseline_values.emplace_back();
        for(std::size_t i=0;i<base->names.size;++i) {
            const auto& name=base->names.data[i];
            const auto* values=base->function_loads.data+i*6;
            const auto [entry,inserted]=values_by_name.emplace(name,Measurements{});
            if(inserted)std::copy(values,values+6,entry->second.begin());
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
        std::array<std::vector<std::int64_t>,6> measures;
        for(const auto& values_by_name:baseline_values) {
            const auto found=values_by_name.find(name);
            if(found==values_by_name.end()) {for(auto& column:measures)column.push_back(0);continue;}
            for(std::size_t column=0;column<6;++column)measures[column].push_back(found->second[column]);
        }
        // Complete query scopes prove that an omitted symbol contributed no
        // calls; an unavailable/partial scope is rejected by the caller.
        Measurements baseline_median{};
        for(std::size_t column=0;column<6;++column)baseline_median[column]=median(std::move(measures[column]));
        const auto target=target_values.count(name)?target_values[name]:Measurements{};
        const auto delta_calls=target[0]-baseline_median[0];
        const auto delta_running=target[2]-baseline_median[2];
        result.decisions.push_back(FunctionDelta{name,delta_running,delta_calls});
        result.rows.emplace_back(O{{"function",name},
            {"target_calls",target[0]},{"baseline_calls",baseline_median[0]},{"call_delta",delta_calls},
            {"target_wall_ns",target[1]},{"baseline_wall_ns",baseline_median[1]},
            {"wall_delta_ns",target[1]-baseline_median[1]},
            {"target_running_ns",target[2]},{"baseline_running_ns",baseline_median[2]},
            {"running_delta_ns",delta_running},
            {"target_exclusive_running_ns",target[3]},{"baseline_exclusive_running_ns",baseline_median[3]},
            {"exclusive_running_delta_ns",target[3]-baseline_median[3]},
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
        V& budget_state,const ControlView& control) {
    (void)budget_state; // Existing comparison budgets remain owned by the unit controller.
    check_cancelled(control);
    ComparisonPlan result;
    const V* context=get(comparison_input,"comparison_context");
    if(!context)if(const auto* manifest=get(comparison_input,"manifest"))context=get(*manifest,"comparison_context");
    result.contract=context&&object(context)?*context:V::object();
    V comparison_basis=comparison_input;
    const bool baseline=std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source){
        return first_string(source.descriptor,{"side","role"})=="baseline";});
    const auto metric_contract=metric_comparison_contract(scopes.metrics,context?*context:V::object(),baseline);
    result.contract=metric_contract;
    A metric_pairs;std::vector<const V*> contracts{&metric_contract};
    while(!contracts.empty()) {
        const auto* current=contracts.back();contracts.pop_back();
        if(str(*current,"method")=="paired")if(const auto* pairs=array(get(*current,"matched_pairs")))
            metric_pairs.insert(metric_pairs.end(),pairs->begin(),pairs->end());
        if(const auto* children=object(get(*current,"by_metric_kind")))
            for(const auto& child:*children)contracts.push_back(&child.second);
    }
    comparison_basis["_native_metric_matched_pairs"]=std::move(metric_pairs);
    auto operations=build_operation_inventory(sources,scopes,evidence,comparison_input,control);
    auto frames=plan_frame_matches(sources,scopes,operations,comparison_basis,control);
    result.contract["frame_matching"]=frames.document;
    A frame_matches;
    for(const auto& row:frames.by_target_scope)if(str(row.second,"status")!="unmatched")
        frame_matches.push_back(row.second);
    result.contract["frame_matches"]=std::move(frame_matches);
    result.operation_inventory=operations.document;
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
    if(const auto* rows=array(get(operations.document.at("operation_frame_observations"),"rows")))
        for(const auto& row:*rows)frame_alignment.emplace(FrameOperationKey{
            std::size_t(int_at(row,"source_index").value_or(-1)),int_at(row,"thread_id").value_or(-1),
            int_at(row,"start_ns").value_or(-1),int_at(row,"end_ns").value_or(-1)},
            copy(get(row,"operation_alignment")));
    std::map<std::pair<std::size_t,std::string>,V> operation_scopes;
    if(scopes.frames)for(std::size_t frame=0;frame<scopes.frames->rows.size();++frame) {
        if(frame>=operations.frame_operation_keys.size()||operations.frame_operation_keys[frame].empty())continue;
        const auto& row=scopes.frames->rows[frame];
        frame_operations[{row.source_index,row.tid,row.start_ns,row.end_ns}].insert(operations.frame_operation_keys[frame]);
    }
    for(const auto& operation:operations.operations)
        operation_scopes.emplace(std::make_pair(operation.source_index,operation.identity),operation.scope);
    std::vector<std::string> scope_operations(scopes.scopes.size());
    for(std::size_t index=0;index<scopes.scopes.size();++index) {
        const auto& selected=scopes.scopes[index];std::set<std::string> keys;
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
            side=first_string(sources.entries[descriptor.source_index].descriptor,{"side","role"});
        if(side!="target"&&side!="baseline")continue;
        const auto* selection=get(observation,"selection");
        O binding{{"scope_index",static_cast<std::int64_t>(index)},
            {"observation_id",observation_id(observation)},
            {"source_id",observation_source_id(observation)},
            {"side",side},{"metric_kind",scope_kind(descriptor)},
            {"selected",selection?truthy(get(*selection,"selected")):observation_selected(observation)}};
        // Reuse the full inventory's frame assignment. Do not implement a
        // second timestamp/overlap matcher for problem findings.
        std::set<std::string> assigned_operations;
        std::set<std::string> alignment_reasons;
        for(const auto& link:descriptor.frame_links) {
            const auto found=frame_operations.find({descriptor.source_index,link.tid,link.start_ns,link.end_ns});
            if(found!=frame_operations.end())assigned_operations.insert(found->second.begin(),found->second.end());
            const auto status=frame_alignment.find({descriptor.source_index,link.tid,link.start_ns,link.end_ns});
            if(status!=frame_alignment.end())alignment_reasons.insert(first_string(status->second,{"reason"}));
        }
        O business_scope;
        if(descriptor.source_index<sources.entries.size())for(const auto* field:{"test_case_name","test_case_execution_id"})
            if(has(sources.entries[descriptor.source_index].descriptor,field))
                business_scope[field]=copy(get(sources.entries[descriptor.source_index].descriptor,field));
        if(!business_scope.empty())binding["scope"]=std::move(business_scope);
        if(assigned_operations.size()==1) {
            const auto found=operation_scopes.find({descriptor.source_index,*assigned_operations.begin()});
            if(found!=operation_scopes.end()) {
                binding["scope"]=found->second;binding["operation_identity"]=*assigned_operations.begin();
            }
        }
        const auto matched=binding.count("operation_identity")!=0;
        const auto reason=matched?"matched":assigned_operations.size()>1?"multiple_operation_scopes":
            alignment_reasons.size()==1?*alignment_reasons.begin():"frame_scope_unavailable";
        binding["operation_alignment"]=O{{"status",matched?"matched":"unmatched"},{"reason",reason}};
        const auto op_identity=operation_identity(*scope_of(observation),"");
        if(!op_identity.empty()&&!binding.count("operation_identity"))binding["operation_identity"]=op_identity;
        bindings.emplace_back(std::move(binding));
        if(side!="target")continue;

        auto baseline_indices=matching_baseline_scopes(scopes,index,comparison_basis,&scope_operations);
        const auto current_kind=scope_kind(descriptor);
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
                    state_delta[kStates[axis]]=target_evidence->states_ns[axis]-median;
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
    std::set<std::string> admitted_references;
    for(const auto& item:result.items) {
        if(str(item.comparison,"basis")=="comparison_candidate_budget")continue;
        const auto* match=get(item.comparison,"frame_match");
        if(match&&str(*match,"status")!="unmatched") {
            const auto id=str(*match,"baseline_observation_id");
            if(!id.empty())admitted_references.insert(id);
        }
    }
    for(auto& request:frames.references)
        if(admitted_references.count(observation_id(request.identity)))
            result.evidence_requests.push_back(std::move(request));
    // Normal-control planning consumes the matched reference identity. Make
    // admitted shallow requests available before it derives deeper requests;
    // do not discover a reference first and attach its identity afterwards.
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
    return result;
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
ComparisonPlan plan_comparisons(const SourceSet& sources,const ScopePlan& scopes,
        const EvidenceSet& evidence,const Value& comparison_input,const Value& comparison_policy,
        Value& budget_state,const ControlView& control) {
    return operation_analysis::plan_comparisons(sources,scopes,evidence,comparison_input,
        comparison_policy,budget_state,control);
}
}
