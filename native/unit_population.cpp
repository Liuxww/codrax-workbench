#include "unit_scope_identity.h"
#include "unit_oh_rs_frames.h"
#include <cstddef>
#include "unit_cross_frame_opportunities.h"
#include "unit_startup_observations.h"
#include "unit_work_evidence_budget.h"
#include "unit_history_differences.h"
#include "unit_operations_detail.h"
#include "operation_target_fault.h"
#include "marker_semantics.h"
#include "unit_json.h"
#include "unit_reduction_inputs.h"
#include "unit_completion.h"
#include "unit_business.h"
#include "unit_grouping.h"
#include "unit_fragments.h"
#include "unit_record_merge.h"
#include "native_io_path.h"
#include <exception>
#include <thread>

#include <algorithm>
#include <array>
#include <cmath>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <functional>
#include <limits>
#include <map>
#include <numeric>
#include <optional>
#include <set>
#include <sstream>

extern "C" int perfsage_fence_explanation_coverage(const std::int64_t*,std::size_t,
        std::int64_t,std::int64_t*);

namespace perfsage::unit::operation_analysis {
namespace {

bool completed_application_check(const V* inventory) {
    if(!inventory)return false;
    const auto* rows=array(get(*inventory,"source_counts"));if(!rows)return false;
    for(const auto& row:*rows)if(const auto* check=get(row,"application_check")) {
        const auto status=str(*check,"status");
        if(!status.empty()&&status!="source_unavailable")return true;
    }
    return false;
}

// Catalog provenance is separate from per-mechanism evidence completeness.
// Only an explicitly frozen, complete selected directory permits negative
// membership claims ("new" among those directories, never globally new).
V history_catalog_coverage(const V* catalog,const V* selected,const V* revisions) {
    const auto fail=[](){throw std::invalid_argument("invalid frozen historical revision catalog");};
    std::set<std::string> expected;
    A selected_values,covered,missing,reasons;
    if(const auto* runs=array(selected))for(const auto& run:*runs) {
        const auto id=string(&run);
        if(id.empty()||!expected.insert(id).second)fail();
        selected_values.push_back(run);
    }
    V result=O{{"schema","history-revision-catalog-coverage/1"},
        {"selected_runs",V(selected_values)},{"complete",false},{"status","not_recorded"},
        {"covered_runs",A{}},{"missing_runs",V(selected_values)},{"reasons",A{}}};
    if(!catalog)return result;
    if(!object(catalog)||str(*catalog,"schema")!="history-revision-catalog/1"||
       str(*catalog,"snapshot_identity").empty())fail();
    const auto* catalog_runs=array(get(*catalog,"selected_runs"));
    if(!catalog_runs)fail();
    std::set<std::string> declared;
    for(const auto& run:*catalog_runs) {
        const auto id=string(&run);if(id.empty()||!declared.insert(id).second)fail();
    }
    if(declared!=expected)fail();
    result["snapshot_identity"]=copy(get(*catalog,"snapshot_identity"));
    if(str(*catalog,"status")=="not_recorded")return result;
    if(str(*catalog,"status")!="frozen"||str(*catalog,"catalog_id").empty())fail();
    const auto* rows=array(get(*catalog,"runs"));if(!rows)fail();
    std::map<std::string,std::set<std::string>> revision_ids;
    for(const auto& id:expected)revision_ids.emplace(id,std::set<std::string>{});
    if(const auto* values=array(revisions))for(const auto& revision:*values) {
        const auto id=str(revision,"revision_id"),run=str(revision,"run_id");
        if(id.empty()||!expected.count(run)||!revision_ids[run].insert(id).second)fail();
    }
    std::set<std::string> seen;
    for(const auto& row:*rows) {
        const auto run=str(row,"run_id");
        if(!expected.count(run)||!seen.insert(run).second)fail();
        const auto* ids=array(get(row,"revision_ids"));if(!ids)fail();
        std::set<std::string> found;
        for(const auto& value:*ids) {
            const auto id=string(&value);if(id.empty()||!found.insert(id).second)fail();
        }
        if(found!=revision_ids[run])fail();
        const auto* record=get(row,"run_record");
        const auto* analyzed=get(row,"analysis_stage");
        const auto* published=get(row,"publication_stage");
        const auto status=record?str(*record,"status"):std::string();
        const bool terminal=status=="completed"||status=="succeeded"||status=="partial";
        const auto run_watermark=record?num_at(*record,"updated"):std::nullopt;
        const auto analysis_watermark=analyzed?num_at(*analyzed,"updated"):std::nullopt;
        const auto publication_watermark=published?num_at(*published,"updated"):std::nullopt;
        bool within_watermark=run_watermark&&analysis_watermark&&publication_watermark&&
            std::isfinite(*run_watermark)&&std::isfinite(*analysis_watermark)&&std::isfinite(*publication_watermark)&&
            *analysis_watermark<=*publication_watermark&&*publication_watermark<=*run_watermark;
        const auto* records=array(get(row,"revision_records"));if(!records)fail();
        std::set<std::string> recorded;
        for(const auto& revision:*records) {
            const auto id=str(revision,"revision_id");
            if(!found.count(id)||!recorded.insert(id).second)fail();
            const auto created=num_at(revision,"created");
            within_watermark=within_watermark&&created&&std::isfinite(*created)&&
                analysis_watermark&&*created<=*analysis_watermark;
        }
        if(recorded!=found)fail();
        const bool complete=object(record)&&terminal&&object(analyzed)&&object(published)&&within_watermark&&
            str(*analyzed,"status")==status&&str(*published,"status")==status&&
            !str(*analyzed,"artifact").empty()&&!str(*published,"artifact").empty();
        if(complete)covered.emplace_back(run);
        else {
            missing.emplace_back(run);
            reasons.emplace_back(O{{"run_id",run},{"reason",!object(record)?"run_not_in_catalog":
                !terminal?"run_not_terminal":!within_watermark?"revision_outside_publication_watermark":
                    "publication_not_recorded"}});
        }
    }
    if(seen!=expected)fail();
    const bool complete=missing.empty();
    result["complete"]=complete;result["status"]=complete?"complete":"partial";
    result["covered_runs"]=V(std::move(covered));result["missing_runs"]=V(std::move(missing));
    result["reasons"]=V(std::move(reasons));return result;
}

bool history_catalog_complete(const V& coverage) {
    const auto* value=get(coverage,"complete");
    const auto* complete=value?std::get_if<bool>(&value->data):nullptr;
    return complete&&*complete;
}

const std::array<const char*,5> kStateNames{{"running","runnable","sleep","d","io"}};
struct CandidateRow {
    std::size_t index=0;
    std::string id,source,side,scope_key,branch,leaf;
    std::int64_t start=0,end=0,duration=0;
    std::optional<std::int64_t> delta;
    bool selected=false,explicit_metric=false;
    std::array<std::int64_t,5> states{};
};
struct CandidateGroup {
    std::string scope,branch,leaf;
    std::vector<std::size_t> rows;
};

std::int64_t median(std::vector<std::int64_t> values) {
    if(values.empty())return 0;
    const auto middle=values.begin()+static_cast<std::ptrdiff_t>(values.size()/2);
    std::nth_element(values.begin(),middle,values.end());
    if(values.size()%2)return *middle;
    const auto lower=*std::max_element(values.begin(),middle);
    const long double average=(static_cast<long double>(lower)+*middle)/2.0L;
    return static_cast<std::int64_t>(average);
}
std::optional<std::int64_t> hypothesis_impact(const V& hypothesis) {
    const V* root=&hypothesis;
    const auto mechanism=str(hypothesis,"mechanism");
    if(mechanism=="sleep_dependency") {
        const auto* detail=get(hypothesis,"sleep_detail");
        if(detail)if(const auto* cause=get(*detail,"root_cause");cause&&object(cause))root=cause;
    }
    const auto root_mechanism=str(*root,"mechanism");
    if(root_mechanism=="function_load") {
        const auto* detail=get(*root,"function_detail");
        if(detail)if(const auto value=int_at(*detail,"exclusive_running_ns"))return *value;
        return int_at(*root,"observed_ns");
    }
    if(root_mechanism=="lock_contention") {
        const auto* detail=get(*root,"wait_detail");
        if(detail)if(const auto value=int_at(*detail,"impact_duration_ns"))return *value;
        return int_at(*root,"observed_ns");
    }
    if(root_mechanism=="io_blocking") {
        const auto* detail=get(*root,"io_detail");
        if(detail)if(const auto value=int_at(*detail,"impact_duration_ns"))return *value;
        return int_at(*root,"observed_ns");
    }
    if(root_mechanism=="cpu_supply") {
        const auto* detail=get(*root,"supply_counterfactual");
        if(detail)return int_at(*detail,"impact_duration_ns");
        return std::nullopt;
    }
    return int_at(*root,"observed_ns");
}
std::string normalize_function(const std::string& input) {
    std::string value;value.reserve(input.size());
    for(std::size_t i=0;i<input.size();) {
        const auto c=static_cast<unsigned char>(input[i]);
        if(std::isdigit(c)) {
            std::size_t end=i+1;while(end<input.size()&&std::isdigit(static_cast<unsigned char>(input[end])))++end;
            const bool left=i==0||(!std::isalpha(static_cast<unsigned char>(input[i-1]))||
                input[i-1]=='_'||input[i-1]=='#');
            const bool right=end==input.size()||!std::isalpha(static_cast<unsigned char>(input[end]));
            if(left&&right)value+="{n}";else value.append(input,i,end-i);
            i=end;
        } else {value.push_back(static_cast<char>(std::tolower(c)));++i;}
    }
    const auto first=value.find_first_not_of(" \t\r\n"),last=value.find_last_not_of(" \t\r\n");
    return first==std::string::npos?std::string():value.substr(first,last-first+1);
}
V stable_scope(const V& original,const V* source_descriptor) {
    O scope;
    const auto* nested=observation_scope(original);
    const auto source=observation_source_id(original).empty()&&source_descriptor?
        first_string(*source_descriptor,{"source_id","id","trace_id"}):observation_source_id(original);
    const auto add=[&](const char* key,std::initializer_list<const char*> aliases) {
        const auto value=nested?first_string(*nested,aliases):std::string();
        const auto normalized=(value.empty()&&(std::string(key)=="platform"||
            std::string(key)=="application"))?"unknown-source:"+source:value;
        if(!normalized.empty())scope[key]=normalized;
    };
    add("platform",{"platform"});add("application",{"application","application_name","app_name"});
    add("process_role",{"process_role"});add("thread_role",{"thread_role"});
    const auto& payload=metric_payload(original);
    const auto definition=first_string(payload,{"metric_definition_id"});
    if(!definition.empty())scope["metric_definition_id"]=definition;
    return V(std::move(scope));
}
std::array<std::int64_t,5> state_values(const ScopeEvidence* evidence) {
    return evidence?evidence->states_ns:std::array<std::int64_t,5>{};
}
std::string mechanism_profile(const std::string& mechanism) {
    if(mechanism=="function_load"||mechanism=="cpu_supply"||mechanism=="interrupt_pressure")return "running";
    if(mechanism=="priority_insufficiency"||mechanism=="cpu_scheduling_delay")return "runnable";
    if(mechanism=="sleep_dependency")return "sleep";
    if(mechanism=="lock_contention")return "d";
    if(mechanism=="io_blocking")return "io";
    return {};
}
std::string branch_for(const std::array<std::int64_t,5>& states) {
    std::size_t best=0;for(std::size_t i=1;i<states.size();++i)if(states[i]>states[best])best=i;
    return std::any_of(states.begin(),states.end(),[](auto value){return value>0;})?kStateNames[best]:"unknown";
}
std::string leaf_for(const ScopeEvidence* evidence) {
    if(!evidence)return {};
    if(const auto declared=first_string(evidence->metadata,{"dominant_leaf_function","leaf_function"});!declared.empty())
        return normalize_function(declared);
    if(!evidence->calls.data||evidence->calls.size%9||!evidence->names.data)return {};
    const auto count=evidence->calls.size/9;
    if(evidence->call_states.data&&evidence->call_states.size!=count*6)return {};
    std::set<std::int64_t> parents;
    for(std::size_t i=0;i<count;++i) {
        const auto* row=evidence->calls.data+i*9;
        const auto name_index=row[6];
        if(row[7]&&name_index>=0&&static_cast<std::size_t>(name_index)<evidence->names.size&&
           !perfsage::non_stack_marker(evidence->names.data[name_index],false))parents.insert(row[3]);
    }
    std::string selected;std::int64_t best_running=-1,best_duration=-1;
    for(std::size_t i=0;i<count;++i) {
        const auto* row=evidence->calls.data+i*9;
        const auto name_index=row[6];
        if(!row[7]||name_index<0||static_cast<std::size_t>(name_index)>=evidence->names.size||
           perfsage::non_stack_marker(evidence->names.data[name_index],false)||parents.count(row[4]))continue;
        const auto running=evidence->call_states.data?evidence->call_states.data[i*6]:row[2];
        const auto duration=std::max<std::int64_t>(0,row[1]-row[0]);
        if(running>best_running||(running==best_running&&duration>best_duration)) {
            selected=evidence->names.data[name_index];best_running=running;best_duration=duration;
        }
    }
    return normalize_function(selected);
}
std::vector<double> feature_vector(const CandidateRow& row) {
    const auto total=std::accumulate(row.states.begin(),row.states.end(),std::int64_t(0),
        [](std::int64_t sum,std::int64_t value){return sum+std::max<std::int64_t>(0,value);});
    std::vector<double> output{static_cast<double>(std::max<std::int64_t>(1,row.duration))};
    for(auto state:row.states)output.push_back(static_cast<double>(std::max<std::int64_t>(0,state))/
        std::max<std::int64_t>(1,total));
    return output;
}
double median_double(std::vector<double> values) {
    if(values.empty())return 0.0;
    const auto middle=values.begin()+static_cast<std::ptrdiff_t>(values.size()/2);
    std::nth_element(values.begin(),middle,values.end());
    if(values.size()%2)return *middle;
    return (*std::max_element(values.begin(),middle)+*middle)/2.0;
}
std::vector<double> feature_scales(const std::vector<std::size_t>& rows,const std::vector<CandidateRow>& values) {
    if(rows.empty())return {};
    std::vector<std::vector<double>> vectors;vectors.reserve(rows.size());
    for(auto row:rows)vectors.push_back(feature_vector(values[row]));
    std::vector<double> scales(vectors.front().size(),1.0);
    for(std::size_t column=0;column<scales.size();++column) {
        std::vector<double> values_for_column;values_for_column.reserve(vectors.size());
        for(const auto& vector:vectors)values_for_column.push_back(vector[column]);
        const auto center=median_double(values_for_column);std::vector<double> deviations;
        for(const auto value:values_for_column)deviations.push_back(std::abs(value-center));
        const auto bounds=std::minmax_element(values_for_column.begin(),values_for_column.end());
        scales[column]=std::max({2.0*median_double(std::move(deviations)),*bounds.second-*bounds.first,1e-9});
    }
    return scales;
}
double feature_distance(const CandidateRow& left,const CandidateRow& right,const std::vector<double>& scales) {
    const auto a=feature_vector(left),b=feature_vector(right);
    if(a.size()!=b.size()||a.size()!=scales.size())return std::numeric_limits<double>::infinity();
    double total=0;
    for(std::size_t i=0;i<a.size();++i)total+=std::min(1.0,std::abs(a[i]-b[i])/scales[i]);
    return total/std::max<std::size_t>(1,a.size());
}
std::size_t typical_row(const std::vector<std::size_t>& rows,const std::vector<CandidateRow>& values) {
    const auto scales=feature_scales(rows,values);
    double best=std::numeric_limits<double>::infinity();std::size_t selected=rows.front();
    for(std::size_t i=0;i<rows.size();++i) {
        double score=0;
        for(const auto candidate:rows)score+=feature_distance(values[rows[i]],values[candidate],scales);
        if(score<best||(score==best&&values[rows[i]].id<values[selected].id)) {
            best=score;selected=rows[i];
        }
    }
    return selected;
}
V scope_identity_value(const ScopeDescriptor& scope);
ScopeRequest query_request(const ScopeDescriptor& scope,const std::string& id,const std::string& profile) {
    ScopeRequest request;request.source_index=scope.source_index;request.tid=scope.tid;
    request.ranges.push_back(ThreadRange{scope.tid,scope.start_ns,scope.end_ns});request.profile=profile;
    request.identity=V(O{{"observation_id",id},{"scope_index",static_cast<std::int64_t>(scope.ordinal)},
        {"purpose",scope.purpose},{"side",observation_side(scope.observation)},
        {"metric_kind",observation_metric_kind(scope.observation,scope.purpose)},
        {"original_scope_identity",scope_identity_value(scope)},
        {"original_observation",scope_observation_identity(scope)}});
    if(const auto* business=observation_scope(scope.observation))request.identity["scope"]=*business;
    return request;
}
bool has_deep_request(const EvidenceSet& evidence,const std::string& id) {
    for(const auto& item:evidence.additional)
        if(str(item.request.identity,"observation_id")==id&&item.request.profile!="shallow")return true;
    return false;
}
bool application_association_complete(const V& observation) {
    const auto* scope=observation_scope(observation);
    if(!scope||first_string(*scope,{"detector"})!="present_fence")return true;
    const auto* proof=get(*scope,"application_frame_link");
    if(!proof||!object(proof)||!boolean(get(*proof,"complete")))return false;
    const auto method=first_string(*proof,{"method"});
    if(method!="buffer_identity"&&method!="platform_frame_identity")return false;
    const auto id=observation_id(observation),source=observation_source_id(observation);
    if(id.empty()||first_string(*proof,{"observation_id"})!=id||source.empty()||
       first_string(*proof,{"source_id"})!=source)return false;
    const auto* evidence_refs=array(get(*proof,"evidence_refs"));
    return evidence_refs&&!evidence_refs->empty();
}
}

PopulationPlans build_population_plans(const SourceSet& sources,const ScopePlan& scopes,
        const EvidenceSet& evidence,const ComparisonPlan& comparisons,const V& comparison_input,
        const V& validation_policy,const ControlView& control) {
    check_cancelled(control);
    PopulationPlans output;
    const auto* iterative_config=get(validation_policy,"iterative_analysis");
    const auto representative_limit=integer(iterative_config?get(*iterative_config,"max_representatives_per_group"):nullptr).value_or(3);
    const auto control_limit=integer(iterative_config?get(*iterative_config,"max_normal_control_frames_per_source"):nullptr).value_or(16);
    if(representative_limit<1||control_limit<0)throw std::invalid_argument("invalid existing population/representative budget");
    std::vector<CandidateRow> rows;
    std::vector<std::size_t> selected_targets;
    for(std::size_t i=0;i<scopes.scopes.size();++i) {
        if((i&127u)==0)check_cancelled(control);
        const auto& descriptor=scopes.scopes[i];const auto& observation=descriptor.observation;
        const auto kind=observation_metric_kind(observation,descriptor.purpose);
        if(kind!="jank"&&kind!="jank_control"&&kind!="frame_population"&&kind!="basic_investigation")continue;
        const auto side=observation_side(observation).empty()&&descriptor.source_index<sources.entries.size()?
            first_string(sources.entries.at(descriptor.source_index).descriptor,{"side","role"}):observation_side(observation);
        if(side!="target"&&side!="baseline")continue;
        const auto id=observation_id(observation);
        if(id.empty())continue;
        CandidateRow row;row.index=i;row.id=id;row.source=observation_source_id(observation);
        if(row.source.empty()&&descriptor.source_index<sources.entries.size())
            row.source=first_string(sources.entries.at(descriptor.source_index).descriptor,{"source_id","id"});
        row.side=side;row.start=descriptor.start_ns;row.end=descriptor.end_ns;
        row.duration=std::max<std::int64_t>(0,row.end-row.start);
        row.selected=(kind=="jank"||kind=="basic_investigation")&&side=="target"&&observation_selected(observation);
        const auto authority=first_string(metric_payload(observation),{"detection_authority"});
        row.explicit_metric=kind!="basic_investigation"&&(authority.empty()||authority=="external_metric"||
            (authority.rfind("native_",0)!=0&&!first_string(metric_payload(observation),{"metric_id"}).empty()));
        const auto* measured=i<evidence.scopes.size()?evidence.scopes[i].get():nullptr;
        row.states=state_values(measured);row.branch=branch_for(row.states);row.leaf=leaf_for(measured);
        const auto* source_descriptor=descriptor.source_index<sources.entries.size()?&sources.entries[descriptor.source_index].descriptor:nullptr;
        const auto identity_scope=stable_scope(observation,source_descriptor);
        row.scope_key=identity_scope.json();
        for(const auto& item:comparisons.items)if(item.target_scope==i) {
            const auto value=int_at(item.comparison,"metric_delta");
            if(value&&truthy(get(item.comparison,"trusted_metric_delta")))row.delta=*value;
            break;
        }
        rows.push_back(std::move(row));
        if(rows.back().selected)selected_targets.push_back(rows.size()-1);
    }
    std::vector<std::int64_t> durations;for(auto index:selected_targets)durations.push_back(rows[index].duration);
    const auto center=median(durations);std::vector<std::int64_t> deviations;
    for(auto value:durations)deviations.push_back(std::llabs(value-center));
    const auto severe_limit=durations.empty()?0:center+std::max<std::int64_t>({
        static_cast<std::int64_t>(std::llround(median(deviations)*3.0*1.4826)),
        static_cast<std::int64_t>(std::llround(center*.25)),1000000});
    std::map<std::string,CandidateGroup> groups;
    for(auto index:selected_targets) {
        auto& row=rows[index];const auto key=row.scope_key+"|"+row.branch+"|"+row.leaf;
        auto& group=groups[key];group.scope=row.scope_key;group.branch=row.branch;group.leaf=row.leaf;group.rows.push_back(index);
    }
    std::set<std::string> investigate,deferred;
    A candidates;
    for(auto& entry:groups) {
        auto& group=entry.second;
        std::stable_sort(group.rows.begin(),group.rows.end(),[&](auto a,auto b) {
            return std::tie(rows[a].source,rows[a].start,rows[a].id)<
                   std::tie(rows[b].source,rows[b].start,rows[b].id);
        });
        const bool repeated=group.rows.size()>=2;
        const auto maximum=std::max_element(group.rows.begin(),group.rows.end(),[&](auto a,auto b) {
            return rows[a].duration<rows[b].duration;
        });
        const bool severe=maximum!=group.rows.end()&&rows[*maximum].duration>severe_limit;
        const bool explicit_target=std::any_of(group.rows.begin(),group.rows.end(),[&](auto index){return rows[index].explicit_metric;});
        std::vector<std::int64_t> deltas;for(auto index:group.rows)if(rows[index].delta)deltas.push_back(*rows[index].delta);
        const bool worsened=!deltas.empty()&&median(deltas)>0;
        const bool eligible=explicit_target||repeated||severe||worsened;
        A members,reasons;
        for(auto index:group.rows) {
            members.emplace_back(rows[index].id);
            (eligible?investigate:deferred).insert(rows[index].id);
        }
        if(explicit_target)reasons.emplace_back("explicit_target_jank");
        if(repeated)reasons.emplace_back("repeated_population_clue");
        if(severe)reasons.emplace_back("robust_severity_outlier");
        if(worsened)reasons.emplace_back("trusted_baseline_worsening");
        if(!eligible)reasons.emplace_back("isolated_low_priority_clue");
        std::vector<std::int64_t> group_durations;for(auto index:group.rows)group_durations.push_back(rows[index].duration);
        const auto prevalence=static_cast<double>(group.rows.size())/std::max<std::size_t>(1,selected_targets.size());
        const auto severity=static_cast<double>(maximum==group.rows.end()?0:rows[*maximum].duration)/std::max<std::int64_t>(1,severe_limit);
        const auto delta_ratio=deltas.empty()?0.0:static_cast<double>(std::max<std::int64_t>(0,median(deltas)))/
            std::max<std::int64_t>(1,median(group_durations));
        const auto score=std::round((std::min(1.0,prevalence)*.45+
            std::min(2.0,severity)/2*.35+std::min(1.0,delta_ratio)*.20)*10000.0)/10000.0;
        std::ostringstream candidate_id;candidate_id<<"population-candidate:"<<entry.first;
        const auto* candidate_scope=observation_scope(scopes.scopes[group.rows.front()].observation);
        candidates.emplace_back(O{{"id",candidate_id.str()},{"candidate_key",candidate_id.str()},
            {"analysis_purpose","cross_frame_anomaly_discovery"},
            {"scope",candidate_scope?*candidate_scope:V::object()},
            {"clue",O{{"branch",group.branch},{"leaf_function",group.leaf.empty()?V():V(group.leaf)}}},
            {"member_observation_ids",V(std::move(members))},
            {"member_observations",[&] { A rows_value; for(auto index:group.rows) rows_value.emplace_back(O{{"observation_id",rows[index].id},{"duration_ns",rows[index].duration},{"paired_delta_ns",rows[index].delta?V(*rows[index].delta):V()}}); return V(std::move(rows_value)); }()},
            {"affected_frames",static_cast<std::int64_t>(group.rows.size())},
            {"prevalence",std::round(prevalence*10000.0)/10000.0},{"median_duration_ns",median(group_durations)},
            {"median_paired_delta_ns",deltas.empty()?V():V(median(deltas))},{"score",score},
            {"status",eligible?"investigate":"deferred"},{"reasons",V(std::move(reasons))}});
    }
    std::vector<std::string> investigate_order(investigate.begin(),investigate.end());
    std::vector<std::string> deferred_order(deferred.begin(),deferred.end());
    std::sort(investigate_order.begin(),investigate_order.end());std::sort(deferred_order.begin(),deferred_order.end());
    A investigate_ids,deferred_ids;for(const auto& id:investigate_order)investigate_ids.emplace_back(id);
    for(const auto& id:deferred_order)deferred_ids.emplace_back(id);
    std::stable_sort(candidates.begin(),candidates.end(),[](const V& left,const V& right) {
        const auto left_status=str(left,"status"),right_status=str(right,"status");
        if(left_status!=right_status)return left_status=="investigate";
        const auto left_count=int_at(left,"affected_frames").value_or(0);
        const auto right_count=int_at(right,"affected_frames").value_or(0);
        if(left_count!=right_count)return left_count>right_count;
        const auto left_score=num_at(left,"score").value_or(0.0);
        const auto right_score=num_at(right,"score").value_or(0.0);
        if(left_score!=right_score)return left_score>right_score;
        return str(left,"id")<str(right,"id");
    });
    output.discovery=V(O{{"schema","population-discovery/1"},
        {"target_population",static_cast<std::int64_t>(selected_targets.size())},
        {"candidates",V(std::move(candidates))},{"investigate_observation_ids",V(std::move(investigate_ids))},
        {"deferred_observation_ids",V(std::move(deferred_ids))},
        {"investigation_frames",static_cast<std::int64_t>(investigate.size())},
        {"deferred_frames",static_cast<std::int64_t>(deferred.size())},
        {"coverage_ratio",static_cast<double>(investigate.size())/std::max<std::size_t>(1,selected_targets.size())},
        {"severity_limit_ns",severe_limit}});

    std::map<std::string,std::vector<std::size_t>> eligible_groups;
    for(auto index:selected_targets)if(investigate.count(rows[index].id))
        eligible_groups[rows[index].scope_key+"|"+rows[index].branch+"|"+rows[index].leaf].push_back(index);
    A representative_groups,representative_ids;std::set<std::string> seen_representatives;
    std::map<std::string,std::size_t> row_by_id;for(std::size_t i=0;i<rows.size();++i)row_by_id[rows[i].id]=i;
    for(auto& [key,members]:eligible_groups) {
        auto typical=typical_row(members,rows);
        const auto severe=*std::max_element(members.begin(),members.end(),[&](auto a,auto b) {
            if(rows[a].duration!=rows[b].duration)return rows[a].duration<rows[b].duration;
            if(rows[a].start!=rows[b].start)return rows[a].start>rows[b].start;
            return rows[a].id>rows[b].id;
        });
        std::vector<std::size_t> paired;
        for(auto index:members)if(rows[index].delta)paired.push_back(index);
        std::optional<std::size_t> contrast;
        if(!paired.empty())contrast=*std::max_element(paired.begin(),paired.end(),[&](auto a,auto b) {
            if(*rows[a].delta!=*rows[b].delta)return *rows[a].delta<*rows[b].delta;
            if(rows[a].duration!=rows[b].duration)return rows[a].duration<rows[b].duration;
            return rows[a].id>rows[b].id;
        });
        A representatives;
        auto add=[&](std::size_t row,const char* role,const char* reason) {
            if(representatives.size()>=static_cast<std::size_t>(representative_limit)||!seen_representatives.insert(rows[row].id).second)return;
            representatives.emplace_back(O{{"observation_id",rows[row].id},{"role",role},{"reason",reason}});
            representative_ids.emplace_back(rows[row].id);
        };
        add(typical,"typical","minimum_robust_group_distance");
        add(severe,"severe","maximum_frame_duration");
        if(contrast)add(*contrast,"contrast","maximum_trusted_baseline_delta");
        // Pick one nearest real normal/baseline reference within the same
        // business scope and mechanism branch; absence is not a normal sample.
        std::vector<std::size_t> references;
        for(std::size_t i=0;i<rows.size();++i)
            if(rows[i].scope_key==rows[typical].scope_key&&rows[i].branch==rows[typical].branch&&
               rows[i].leaf==rows[typical].leaf&&(rows[i].side=="baseline"||!rows[i].selected))references.push_back(i);
        if(!references.empty()&&representatives.size()<static_cast<std::size_t>(representative_limit)) {
            auto reference_population=members;
            reference_population.insert(reference_population.end(),references.begin(),references.end());
            const auto scales=feature_scales(reference_population,rows);
            auto closest=*std::min_element(references.begin(),references.end(),[&](auto a,auto b) {
                const auto ad=feature_distance(rows[typical],rows[a],scales);
                const auto bd=feature_distance(rows[typical],rows[b],scales);
                return ad==bd?rows[a].id<rows[b].id:ad<bd;
            });
            add(closest,"counterexample","nearest_normal_or_baseline_reference");
        }
        std::string group_id="representative-group:"+key;
        representative_groups.emplace_back(O{{"id",group_id},
            {"scope",observation_scope(scopes.scopes[rows[typical].index].observation)?
                *observation_scope(scopes.scopes[rows[typical].index].observation):V::object()},
            {"clue",O{{"branch",rows[typical].branch},{"leaf_function",rows[typical].leaf.empty()?V():V(rows[typical].leaf)}}},
            {"member_observation_ids",V::array()},{"representatives",V(std::move(representatives))},
            {"population_frames",static_cast<std::int64_t>(members.size())}});
        A group_members;for(auto index:members)group_members.emplace_back(rows[index].id);
        representative_groups.back()["member_observation_ids"]=V(std::move(group_members));
        representative_groups.back()["scope_key"]=rows[typical].scope_key;
    }
    output.representatives=V(O{{"schema","representative-selection/1"},
        {"groups",V(std::move(representative_groups))},
        {"representative_observation_ids",V(std::move(representative_ids))},
        {"selected_target_frames",static_cast<std::int64_t>(selected_targets.size())},
        {"representative_frames",static_cast<std::int64_t>(seen_representatives.size())}});

    A deep_ids,reference_ids,deep_rows;
    std::set<std::string> requested_observations;
    for(const auto& item:output.representatives.at("representative_observation_ids").items()) {
        const auto id=item.text();auto found=row_by_id.find(id);if(found==row_by_id.end())continue;
        const auto& row=rows[found->second];if(row.side!="target")continue;
        deep_ids.emplace_back(id);
        A references;
        std::vector<std::pair<std::size_t,std::string>> baseline_references;
        std::vector<ScopeRequest> matched_references;
        for(const auto& comparison:comparisons.items)if(comparison.target_scope==row.index) {
            for(auto base:comparison.baseline_scopes) {
                if(base>=scopes.scopes.size())continue;
                const auto baseline_id=observation_id(scopes.scopes[base].observation);
                if(baseline_id.empty())continue;
                references.emplace_back(baseline_id);
                baseline_references.emplace_back(base,baseline_id);
            }
            const auto* match=get(comparison.comparison,"frame_match");
            const auto baseline_id=match?str(*match,"baseline_observation_id"):std::string();
            const auto status=match?str(*match,"status"):std::string();
            if(!baseline_id.empty()&&(status=="baseline_jank"||status=="baseline_normal")) {
                const ScopeRequest* original=nullptr;
                for(const auto& extra:evidence.additional)if(str(extra.request.identity,"observation_id")==baseline_id&&
                    str(extra.request.identity,"purpose")=="baseline_frame_reference") {original=&extra.request;break;}
                if(!original)for(const auto& pending:comparisons.evidence_requests)
                    if(str(pending.identity,"observation_id")==baseline_id&&str(pending.identity,"purpose")=="baseline_frame_reference") {original=&pending;break;}
                if(!original)throw std::runtime_error("matched baseline reference has no native query identity");
                if(std::none_of(references.begin(),references.end(),[&](const V& value){return string(&value)==baseline_id;}))references.emplace_back(baseline_id);
                auto deep=*original;deep.profile="all";deep.identity["request_role"]="paired_baseline_reference";
                matched_references.push_back(std::move(deep));
            }
        }
        reference_ids.emplace_back(O{{"observation_id",id},{"baseline_observation_ids",V(references)}});
        auto request=query_request(scopes.scopes[row.index],id,"all");
        request.identity["request_role"]="target_representative";
        if(!has_deep_request(evidence,id)&&requested_observations.insert(id).second)
            output.evidence_requests.push_back(request);
        for(const auto& [base,baseline_id]:baseline_references) {
            if(has_deep_request(evidence,baseline_id)||!requested_observations.insert(baseline_id).second)continue;
            auto baseline_request=query_request(scopes.scopes[base],baseline_id,"all");
            baseline_request.identity["request_role"]="paired_baseline_reference";
            output.evidence_requests.push_back(std::move(baseline_request));
        }
        for(auto& baseline_request:matched_references) {
            const auto baseline_id=str(baseline_request.identity,"observation_id");
            if(!has_deep_request(evidence,baseline_id)&&requested_observations.insert(baseline_id).second)
                output.evidence_requests.push_back(std::move(baseline_request));
        }
        deep_rows.emplace_back(O{{"observation_id",id},{"scope_index",static_cast<std::int64_t>(row.index)},
            {"profile","all"},{"baseline_observation_ids",V(std::move(references))}});
    }

    // Reuse the exact legacy candidate population (including nested frame-like
    // spans and the bounded non-frame fallback). Normality requires proof;
    // this shallow time-uniform sample is not a negative mechanism receipt.
    A control_ids,control_rows;
    const auto has_business_scope=[](const V& scope) {
        for(const auto* key:{"test_case","case","test_scene_name","case_name","test_case_name",
                             "operation","operation_name","atom_scene_operation"})
            if(const auto* value=get(scope,key);value&&!value->null()&&
               (!std::holds_alternative<std::string>(value->data)||!value->text().empty()))return true;
        return false;
    };
    bool include_normal_controls=false;
    for(const auto& metric:scopes.metrics.items())
        if(const auto* scope=get(metric,"scope");scope&&has_business_scope(*scope))include_normal_controls=true;
    if(const auto* local=array(get(comparison_input,"local_scopes")))for(const auto& scope:*local)
        include_normal_controls=include_normal_controls||has_business_scope(scope);
    // Target admission freezes configured jank-only input authority. The old
    // execution contract excludes whole-Trace control expansion in that path.
    const auto* detection=get(validation_policy,"jank_detection");
    const auto detector=detection?str(*detection,"mode"):std::string();
    const auto* input_metrics=array(get(comparison_input,"metrics"));
    const bool jank_only=!input_metrics||std::all_of(input_metrics->begin(),input_metrics->end(),
        [](const V& metric){return str(metric,"metric_kind")=="jank";});
    const bool has_target=std::any_of(sources.entries.begin(),sources.entries.end(),
        [](const SourceEntry& source){return str(source.descriptor,"side")=="target";});
    if(has_target&&!detector.empty()&&detector!="external"&&jank_only)include_normal_controls=false;
    const auto analysis_kind=str(comparison_input,"kind");
    if(!analysis_kind.empty()&&analysis_kind!="trace")include_normal_controls=false;
    for(std::size_t source_index=0;include_normal_controls&&source_index<sources.entries.size();++source_index) {
        check_cancelled(control);
        const auto controls=normal_control_observations(sources.acquire(source_index),scopes.metrics,control_limit,control);
        for(const auto& observation:controls.items()) {
            const auto id=first_string(observation,{"observation_id"});
            const auto tid=int_at(observation,"thread_id"),start=int_at(observation,"start_ns"),end=int_at(observation,"end_ns");
            if(id.empty()||!tid||!start||!end||*end<=*start)throw std::logic_error("invalid native normal control observation");
            if(scopes.comparison_count_only(source_index,*tid,*start,*end))continue;
            control_ids.emplace_back(id);
            auto row=observation;row["source_index"]=I(source_index);row["purpose"]="normal_control";
            control_rows.push_back(row);
            ScopeRequest request;request.source_index=source_index;request.tid=*tid;request.profile="shallow";
            const auto end_us=std::max(*start/1000+1,*end/1000);
            if(end_us>(std::numeric_limits<I>::max)()/1000)throw std::overflow_error("normal control query endpoint overflow");
            request.ranges.push_back(ThreadRange{*tid,(*start/1000)*1000,end_us*1000});
            request.identity=std::move(row);request.identity["normal_control"]=true;
            const bool materialized=std::any_of(evidence.additional.begin(),evidence.additional.end(),[&](const auto& item) {
                return str(item.request.identity,"purpose")=="normal_control"&&
                    str(item.request.identity,"observation_id")==id&&item.evidence;
            });
            if(!materialized)output.evidence_requests.push_back(std::move(request));
        }
    }
    output.representatives["normal_control_observation_ids"]=V(std::move(control_ids));
    output.representatives["normal_control_observations"]=V(control_rows);
    A representative_population;
    for(const auto& row:rows) {
        const auto& observation=scopes.scopes[row.index].observation;
        const auto* nested_scope=observation_scope(observation);
        O state_map;for(std::size_t i=0;i<kStateNames.size();++i)state_map[kStateNames[i]]=row.states[i];
        representative_population.emplace_back(O{{"observation_id",row.id},{"source_id",row.source},
            {"side",row.side},{"scope_key",row.scope_key},
            {"scope",nested_scope?*nested_scope:V::object()},{"start_ns",row.start},{"end_ns",row.end},
            {"duration_ns",row.duration},{"selected",row.selected},{"branch",row.branch},
            {"leaf_function",row.leaf.empty()?V():V(row.leaf)},{"states_ns",V(std::move(state_map))},
            {"paired_delta_ns",row.delta?V(*row.delta):V()}});
    }
    A base_scopes;
    for(std::size_t index=0;index<scopes.scopes.size();++index) {
        const auto& scope=scopes.scopes[index];const auto& observation=scope.observation;
        const auto* source=scope.source_index<sources.entries.size()?&sources.entries[scope.source_index].descriptor:nullptr;
        const auto source_id=source?first_string(*source,{"source_id","id"}):std::string();
        auto side=observation_side(observation);
        if(side.empty()&&source)side=first_string(*source,{"side","role"});
        base_scopes.emplace_back(O{{"observation_id",observation_id(observation)},
            {"scope_index",static_cast<std::int64_t>(index)},
            {"source_index",static_cast<std::int64_t>(scope.source_index)},
            {"source_id",source_id.empty()?V():V(source_id)},
            {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
            {"purpose",scope.purpose},{"side",side.empty()?V():V(side)},
            {"metric_kind",observation_metric_kind(observation,scope.purpose)}});
    }
    // The production controller passes its manifest directly. Explicit
    // comparison callers may wrap that SAME document; use one view for all
    // fields, and never treat a malformed explicit wrapper as absent history.
    const V* manifest=get(comparison_input,"manifest");
    if(manifest&&!object(manifest))throw std::invalid_argument("comparison manifest must be an object");
    if(!manifest)manifest=&comparison_input;
    const V* selected_history=get(*manifest,"selected_history");
    if(selected_history&&!array(selected_history))
        throw std::invalid_argument("selected history must be the frozen revision array");
    const auto* history_config=manifest?get(*manifest,"config"):nullptr;
    std::set<std::string> explicitly_selected_runs;
    if(const auto* runs=history_config?array(get(*history_config,"history_runs")):nullptr)
        for(const auto& run:*runs) {
            const auto id=scalar_key(&run);
            if(!id.empty())explicitly_selected_runs.insert(id);
        }
    std::set<std::string> selected_revision_ids;
    if(selected_history)for(const auto& revision:*array(selected_history)) {
        const auto revision_id=first_string(revision,{"revision_id"});
        const auto run_id=first_string(revision,{"run_id"});
        const auto* signature=get(revision,"signature");
        if(revision_id.empty()||run_id.empty()||!signature||!object(signature)||
           (!explicitly_selected_runs.empty()&&!explicitly_selected_runs.count(run_id))||
           !selected_revision_ids.insert(revision_id).second)
            throw std::invalid_argument("selected history contains an unselected or incomplete revision");
    }
    V baseline_reference_plan(reference_ids);
    A deep_requests;
    const auto append_request=[&](const ScopeRequest& request,const char* status) {
        A ranges;for(const auto& range:request.ranges)
            ranges.emplace_back(O{{"thread_id",range.tid},{"start_ns",range.start_ns},{"end_ns",range.end_ns}});
        const auto source_id=request.source_index<sources.entries.size()?
            first_string(sources.entries.at(request.source_index).descriptor,{"source_id","id"}):std::string();
        deep_requests.emplace_back(O{{"identity",request.identity},
            {"source_index",static_cast<std::int64_t>(request.source_index)},
            {"source_id",source_id.empty()?V():V(source_id)},{"thread_id",request.tid},
            {"profile",request.profile},{"ranges",V(std::move(ranges))},{"status",status}});
    };
    for(const auto& item:evidence.additional)append_request(item.request,"materialized");
    for(const auto& request:output.evidence_requests) {
        append_request(request,"planned");
    }
    V history_budget_value=V(8);
    const V* manifest_config=manifest?get(*manifest,"config"):nullptr;
    A selected_history_runs;
    const V* configured_history_runs=manifest_config?get(*manifest_config,"history_runs"):nullptr;
    if(const auto* values=array(configured_history_runs)) {
        std::set<std::string> seen_runs;
        for(const auto& value:*values) {
            const auto run=scalar_key(&value);
            if(!run.empty()&&seen_runs.insert(run).second)selected_history_runs.emplace_back(run);
        }
    }
    if(manifest_config)if(const auto* budgets=get(*manifest_config,"budgets"))
        if(const auto* max_queries=get(*budgets,"max_history_queries"))history_budget_value=*max_queries;
    A history_source_snapshot;
    for(const auto& source:sources.entries) {
        O row;
        for(const auto* field:{"source_id","sha256","side"})if(const auto* value=get(source.descriptor,field))row[field]=*value;
        history_source_snapshot.emplace_back(std::move(row));
    }
    const auto dataset_id=manifest?first_string(*manifest,{"run_id"}):std::string();
    const auto evidence_snapshot=manifest&&has(*manifest,"analysis_fingerprint")?
        first_string(*manifest,{"analysis_fingerprint"}):
        stable_identity("history-evidence-snapshot",V(A{V(dataset_id),V(std::move(history_source_snapshot))}));
    std::set<std::string> seed_fact_ids;
    for(const auto& id:deep_ids)seed_fact_ids.insert(string(&id));
    for(const auto& reference:reference_ids)for(const auto& id:reference.at("baseline_observation_ids").items())seed_fact_ids.insert(string(&id));
    // Baseline root distributions describe the entire detected population,
    // independently of target representatives and frame correspondence. The
    // original scope evidence is already measured; admit each baseline jank to
    // the shared investigator without another extraction or a duplicate root.
    for(const auto& row:rows) {
        check_cancelled(control);
        const auto& scope=scopes.scopes[row.index];
        if(row.side!="baseline"||observation_metric_kind(scope.observation,scope.purpose)!="jank")continue;
        seed_fact_ids.insert(row.id);
    }
    A seed_fact_rows;for(const auto& id:seed_fact_ids)seed_fact_rows.emplace_back(id);
    output.deep_investigation=V(O{{"schema","deep-investigation-plan/1"},
        {"representative_target_ids",V(std::move(deep_ids))},
        {"representative_fact_ids",V(std::move(seed_fact_rows))},
        {"baseline_reference_ids",V(std::move(reference_ids))},
        {"investigation_population_ids",copy(get(output.discovery,"investigate_observation_ids"))},
        {"deep_observations",V(std::move(deep_rows))},
        {"representative_population",V(std::move(representative_population))},
        {"max_representatives_per_group",representative_limit},
        {"max_normal_control_frames_per_source",control_limit},
        {"normal_control_ids",copy(get(output.representatives,"normal_control_observation_ids"))},
        {"normal_control_observations",V(std::move(control_rows))},
        {"deferred_target_ids",copy(get(output.discovery,"deferred_observation_ids"))},
        {"initial_query_count",static_cast<std::int64_t>(output.evidence_requests.size())},
        {"base_measurement_plan",O{{"schema","population-base-measurement/1"},
            {"status","original_scopes_already_materialized"},{"profile","all"},
            {"scope_count",static_cast<std::int64_t>(base_scopes.size())},
            {"scopes",V(std::move(base_scopes))},
            {"mechanism_check_complete",false}}},
        {"deep_request_plan",O{{"schema","population-deep-request-plan/1"},
            {"profile","all"},{"requests",V(std::move(deep_requests))},
            {"representative_target_ids",copy(get(output.representatives,"representative_observation_ids"))},
            {"normal_control_ids",copy(get(output.representatives,"normal_control_observation_ids"))},
            {"paired_baseline_ids",std::move(baseline_reference_plan)}}},
        {"selected_history",selected_history?*selected_history:V::array()},
        {"selected_history_runs",V(std::move(selected_history_runs))},
        {"selected_history_query_budget",history_budget_value},
        {"history_dataset_id",dataset_id},{"history_evidence_snapshot",evidence_snapshot}});
    if(manifest)if(const auto* catalog=get(*manifest,"selected_history_catalog"))
        output.deep_investigation["selected_history_catalog"]=*catalog;
    if(selected_history)output.deep_investigation["selected_history_review_schema"]="selected-history-review/1";
    return output;
}

namespace {
V scope_identity_value(const ScopeDescriptor& scope) {
    return make_scope_identity(scope);
}

std::string exact_signature(const V& row) {
    const auto source=first_string(row,{"source","origin","candidate_source"});
    const auto mechanism=first_string(row,{"mechanism"});
    if(mechanism.empty()||source=="llm"||source=="codrax"||mechanism=="llm_candidate")return {};
    const auto* signature=get(row,"signature_key");
    if(!signature)signature=get(row,"signature");
    if(!signature||signature->null())return {};
    return mechanism+"|"+signature->json();
}
std::string exact_signature_display(const V& row) {
    const auto* signature=get(row,"signature_key");
    if(!signature)signature=get(row,"signature");
    if(!signature)return {};
    if(const auto* text=std::get_if<std::string>(&signature->data))return *text;
    return signature->json();
}
bool complete_receipt(const V& row) {
    const auto* coverage=get(row,"coverage");
    return coverage&&truthy(get(*coverage,"complete"));
}
V history_metric_definition(const V& observation) {
    const auto& payload=metric_payload(observation);
    const auto id=first_string(payload,{"metric_definition_id","definition_id"});
    const auto revision=first_string(payload,{"definition_revision","metric_definition_revision"});
    if(id.empty()||revision.empty())return V();
    return V(O{{"id",id},{"revision",revision}});
}
bool history_observation_applicable(const V& observation,const V& signature) {
    const auto* scope=observation_scope(observation);
    if(!scope||!object(scope))return false;
    const auto platform=first_string(*scope,{"platform"});
    const auto application=first_string(*scope,{"application","application_name","app_name"});
    const auto expected_platform=first_string(signature,{"platform"});
    const auto expected_application=first_string(signature,{"application"});
    const auto* expected_metric=get(signature,"metric_definition");
    const auto metric=history_metric_definition(observation);
    return !platform.empty()&&!application.empty()&&platform==expected_platform&&
        application==expected_application&&expected_metric&&metric.json()==expected_metric->json();
}
V history_candidate_identity(const V& candidate,const V& observation) {
    const auto* scope=observation_scope(observation);
    const auto& payload=metric_payload(observation);
    V metric=history_metric_definition(observation);
    const auto* saved_identity=get(candidate,"history_identity");
    const auto function=first_string(candidate,{"function","function_name"});
    const auto cause=first_string(candidate,{"cause","object"});
    auto object_name=!function.empty()?function:cause;
    if(object_name.empty())object_name=first_string(candidate,{"caller","file"});
    if(saved_identity&&object(saved_identity))object_name=first_string(*saved_identity,{"object"});
    const auto rule=saved_identity&&object(saved_identity)?first_string(*saved_identity,{"rule_version"}):
        first_string(candidate,{"revision","rule_version"});
    const auto platform=scope?first_string(*scope,{"platform"}):std::string();
    const auto application=scope?first_string(*scope,{"application","application_name","app_name"}):std::string();
    const auto identity_metric=saved_identity&&object(saved_identity)?get(*saved_identity,"metric_definition"):nullptr;
    const auto* observed_rule=get(payload,"rule_version");
    if(!observed_rule) {
        // A finding projection may omit this metadata while retaining the
        // exact original scope. Recover only that already-frozen value;
        // explicit flat null/unknown must never be repaired from elsewhere.
        const auto* identity=get(observation,"scope_identity");
        const auto* original=identity?get(*identity,"observation"):nullptr;
        const auto id=observation_id(observation),source=observation_source_id(observation);
        const auto tid=int_at(observation,"thread_id"),start=int_at(observation,"start_ns"),end=int_at(observation,"end_ns");
        if(identity&&object(identity)&&original&&object(original)&&!id.empty()&&!source.empty()&&
           observation_id(*original)==id&&observation_source_id(*original)==source&&tid&&start&&end&&
           int_at(*identity,"thread_id")==tid&&int_at(*identity,"start_ns")==start&&int_at(*identity,"end_ns")==end)
            observed_rule=get(metric_payload(*original),"rule_version");
    }
    const auto effective_rule=rule.empty()?copy(observed_rule):V(rule);
    O result{{"mechanism",saved_identity&&object(saved_identity)?copy(get(*saved_identity,"mechanism")):
            V(first_string(candidate,{"mechanism"}))},
        {"metric_definition",identity_metric?copy(identity_metric):std::move(metric)},
        {"object",object_name.empty()?V():V(object_name)},
        {"rule_version",string(&effective_rule)=="unknown"?V():effective_rule},
        {"normalization","problem-match/1"}};
    result["platform"]=saved_identity&&object(saved_identity)?copy(get(*saved_identity,"platform")):
        platform.empty()?V():V(platform);
    result["application"]=saved_identity&&object(saved_identity)?copy(get(*saved_identity,"application")):
        application.empty()?V():V(application);
    return V(std::move(result));
}
std::string history_comparison(const V& candidate,const V& previous) {
    static const std::array<const char*,6> required{{"platform","application","metric_definition",
        "mechanism","object","rule_version"}};
    for(const auto* key:required)if(!has(candidate,key)||!has(previous,key)||
        copy(get(candidate,key)).null()||copy(get(previous,key)).null())return "insufficient";
    if(const auto* metric=get(candidate,"metric_definition");!object(metric)||
       first_string(*metric,{"id"}).empty()||first_string(*metric,{"revision"}).empty())return "insufficient";
    if(const auto* metric=get(previous,"metric_definition");!object(metric)||
       first_string(*metric,{"id"}).empty()||first_string(*metric,{"revision"}).empty())return "insufficient";
    for(std::size_t i=0;i<5;++i)if(copy(get(candidate,required[i])).json()!=copy(get(previous,required[i])).json())
        return "incompatible";
    return copy(get(candidate,"rule_version")).json()==copy(get(previous,"rule_version")).json()&&
        copy(get(candidate,"normalization")).json()==copy(get(previous,"normalization")).json()?"exact":"compatible";
}

// A history review is a distinct request over an existing physical scope, not
// a second identity for the original jank/root observation. Stable request IDs
// preserve exact query/continuation matching without weakening the root guard.
std::string history_review_observation_id(const V& plan,const std::string& revision,
        const std::string& original_id,const ScopeDescriptor& scope) {
    const auto* catalog=get(plan,"selected_history_catalog");
    return stable_identity("history-review-observation",V(A{
        copy(get(plan,"history_dataset_id")),copy(get(plan,"history_evidence_snapshot")),
        catalog?copy(get(*catalog,"snapshot_identity")):V(),V(revision),V(original_id),
        scope_identity_value(scope)}));
}
std::string history_review_source_observation(const ScopeRequest& request,
        const ScopePlan& scopes,const V& plan) {
    const auto schema=str(request.identity,"history_review_schema");
    const auto original_id=str(request.identity,"history_original_observation_id");
    if(schema.empty()&&original_id.empty())return str(request.identity,"observation_id"); // Explicit legacy request.
    if(schema!="history-review-observation/1"||original_id.empty())
        throw std::invalid_argument("invalid historical review source identity");
    const auto revision=str(request.identity,"historical_revision_id");
    const auto* revisions=array(get(plan,"selected_history"));
    if(revision.empty()||!revisions||std::none_of(revisions->begin(),revisions->end(),[&](const V& row){
            return str(row,"revision_id")==revision;}))
        throw std::invalid_argument("historical review revision is outside the frozen selection");
    const ScopeDescriptor* original_scope=nullptr;
    for(const auto& scope:scopes.scopes)if(observation_id(scope.observation)==original_id) {
        if(original_scope)throw std::invalid_argument("historical review source observation is ambiguous");
        original_scope=&scope;
    }
    if(!original_scope||original_scope->source_index!=request.source_index||original_scope->tid!=request.tid||
       request.ranges.size()!=1||request.ranges[0].tid!=original_scope->tid||
       request.ranges[0].start_ns!=original_scope->start_ns||request.ranges[0].end_ns!=original_scope->end_ns||
       !same_scope_identity(copy(get(request.identity,"original_scope_identity")),scope_identity_value(*original_scope))||
       !same_scope_observation(copy(get(request.identity,"original_observation")),*original_scope)||
       str(request.identity,"observation_id")!=history_review_observation_id(plan,revision,original_id,*original_scope))
        throw std::invalid_argument("historical review differs from its frozen original scope");
    return original_id;
}

// Reconstruct the public pairing catalogue from already resolved operation
// records. Matching remains owned by the frame matcher; this is its input audit.
void project_frame_pairing_catalogue(V& result,const V& manifest) {
    const auto* sources=array(get(result,"sources"));
    bool has_baseline=false;std::map<std::string,std::string> source_sides;std::set<std::string> observed_sources;
    if(sources)for(const auto& source:*sources) {
        const auto id=first_string(source,{"source_id","id"});const auto side=str(source,"side");
        source_sides[id]=side;has_baseline=has_baseline||side=="baseline";
        if(str(source,"status")=="observed")observed_sources.insert(id);
    }
    if(const auto* metrics=array(get(manifest,"metrics")))for(const auto& metric:*metrics)
        has_baseline=has_baseline||str(metric,"side")=="baseline";
    if(!has_baseline)return;
    A populations,pairs;std::set<std::string> seen;
    const auto key_for=[](const V& scope)->V {
        const auto key=operation_identity(scope,"");if(key.empty())return V();
        const auto canonical=parse_json(key);A fields;
        for(const auto* name:{"test_case_name","test_case_execution_id","operation_index","operation_name"}) {
            const auto value=scalar_key(get(canonical,name));if(value.empty())return V();fields.emplace_back(value);
        }
        return V(std::move(fields));
    };
    const auto* inventory=get(result,"operation_frame_inventory");
    const auto* operations=inventory?array(get(*inventory,"operations")):nullptr;
    if(operations)for(const auto& row:*operations) {
        const auto* scope=get(row,"scope");if(!scope||!object(scope))continue;
        const auto source=str(row,"source_id");const auto side=source_sides.find(source);
        const auto start=int_at(row,"start_ns"),end=int_at(row,"end_ns");
        if(side==source_sides.end()||!observed_sources.count(source)||!start||!end||*end<=*start)continue;
        const auto key=key_for(*scope);if(key.null())continue;
        const auto canonical=parse_json(operation_identity(*scope,""));
        V resolved=O{};
        for(const auto* name:{"test_case_name","test_case_execution_id","operation_index","operation_name"})
            resolved[name]=copy(get(canonical,name));
        if(const auto app=str(canonical,"application");!app.empty())resolved["application"]=app;
        resolved["operation_start_us"]=static_cast<double>(*start)/1000.;
        resolved["operation_end_us"]=static_cast<double>(*end)/1000.;
        const auto identity=V(A{source,key,V(*start),V(*end)}).json();
        if(seen.insert(identity).second)populations.emplace_back(O{{"source_id",source},{"side",side->second},
            {"operation_identity",key},{"scope",std::move(resolved)}});
    }
    bool business_scoped=false;
    const auto inspect=[&](const V& scope) {
        for(const auto* key:{"test_case","test_case_name","test_scene_name","operation","operation_name",
                "atom_scene_operation","execution_id","test_case_execution_id","test_scene_trial_id"})
            if(!scalar_key(get(scope,key)).empty())business_scoped=true;
    };
    if(const auto* metrics=array(get(manifest,"metrics")))for(const auto& metric:*metrics)
        if(const auto* scope=get(metric,"scope"))inspect(*scope);
    if(const auto* scopes=array(get(manifest,"local_scopes")))for(const auto& scope:*scopes)inspect(scope);
    std::vector<std::string> targets,baselines;
    if(sources)for(const auto& source:*sources) {
        const auto side=str(source,"side");const auto id=first_string(source,{"source_id","id"});
        if(side=="target")targets.push_back(id);else if(side=="baseline")baselines.push_back(id);
    }
    if(!business_scoped&&targets.size()==1&&baselines.size()==1)
        pairs.emplace_back(O{{"target_source_id",targets.front()},{"baseline_source_id",baselines.front()},
            {"basis","explicit_target_baseline_sources"},{"scope","frame_only"}});
    std::map<std::pair<std::string,std::string>,V> target_operations;
    if(const auto* findings=array(get(result,"findings")))for(const auto& finding:*findings)
        if(str(finding,"side")=="target"&&str(finding,"metric_kind")=="jank")
            if(const auto* scope=get(finding,"scope")) {
                const auto key=key_for(*scope);if(!key.null())
                    target_operations.emplace(std::make_pair(str(finding,"source_id"),key.json()),key);
            }
    std::map<std::string,std::vector<const V*>> baseline_populations;
    for(const auto& population:populations)if(str(population,"side")=="baseline")
        baseline_populations[copy(get(population,"operation_identity")).json()].push_back(&population);
    for(const auto& target:target_operations) {
        const auto found=baseline_populations.find(target.second.json());if(found==baseline_populations.end())continue;
        for(const auto* population:found->second)
            pairs.emplace_back(O{{"target_source_id",target.first.first},
                {"baseline_source_id",copy(get(*population,"source_id"))},
                {"basis","exact_case_execution_operation"},{"operation_identity",target.second},
                {"baseline_scope",copy(get(*population,"scope"))}});
    }
    if(!has(result,"comparison_contract"))result["comparison_contract"]=V::object();
    result["comparison_contract"]["frame_operation_populations"]=V(std::move(populations));
    result["comparison_contract"]["frame_source_pairs"]=V(std::move(pairs));
}

// Historical review decisions are computed during population validation. This
// projection associates those immutable decisions with the final adaptive groups;
// it never infers resolution from an absent match or an unobserved mechanism.
void project_group_history(V& result,const V& manifest,bool projected=false) {
    auto* groups=get(result,"groups");auto* values=groups?std::get_if<A>(&groups->data):nullptr;
    if(!values)return;
    const auto* history=get(result,"history_reviews");
    const auto* selected=history?array(get(*history,"selected_runs")):nullptr;
    const auto* revisions=array(get(manifest,"selected_history"));
    const auto* reviews=history?array(get(*history,"reviews")):nullptr;
    const ArrayFindingReader memory(result.at("findings"));
    const FindingRowReader& findings=memory;
    std::map<std::string,std::vector<std::size_t>> finding_by_observation;
    std::size_t ordinal=0;
    for(const auto& finding:findings)
        finding_by_observation[str(finding,"observation_id")].push_back(ordinal++);
    const auto catalog=history_catalog_coverage(get(manifest,"selected_history_catalog"),
        history?get(*history,"selected_runs"):nullptr,revisions?get(manifest,"selected_history"):nullptr);
    const bool directory_complete=history_catalog_complete(catalog);
    for(auto& group:*values) {
        A candidates,previous_runs,previous_impacts;std::set<std::string> exact_problems,known_runs;
        std::map<std::string,V> impacts;
        std::set<std::string> members;
        if(const auto* rows=array(get(group,"members")))for(const auto& row:*rows)members.insert(string(&row));
        std::vector<std::size_t> group_positions;
        for(const auto& id:members) {
            const auto found=finding_by_observation.find(id);
            if(found!=finding_by_observation.end())
                group_positions.insert(group_positions.end(),found->second.begin(),found->second.end());
        }
        const SelectedFindingReader group_findings(findings,group_positions);
        V group_identity;bool identity_seen=false;
        for(const auto& finding:group_findings)
            if(const auto* hypotheses=array(get(finding,"hypotheses")))for(const auto& hypothesis:*hypotheses) {
                if(str(hypothesis,"mechanism")!=str(group,"mechanism"))continue;
                auto identity=projected?copy(get(hypothesis,"_reduction_history_identity")):history_candidate_identity(hypothesis,finding);
                if(!identity_seen){group_identity=identity;identity_seen=true;}
                else for(const auto* field:{"platform","application","metric_definition","object","rule_version"})
                    if(copy(get(group_identity,field)).json()!=copy(get(identity,field)).json())group_identity[field]=V();
            }
        if(identity_seen)group["history_identity"]=std::move(group_identity);
        bool insufficient=false,compatible=false,incompatible=false;
        if(revisions)for(const auto& revision:*revisions) {
            const auto* signature=get(revision,"signature");if(!signature||!object(signature))continue;
            std::string relation="incompatible";
            for(const auto& finding:group_findings) {
                const auto* hypotheses=array(get(finding,"hypotheses"));if(!hypotheses)continue;
                for(const auto& candidate:*hypotheses) {
                    if(str(candidate,"mechanism")!=str(group,"mechanism"))continue;
                    const auto identity=projected?copy(get(candidate,"_reduction_history_identity")):history_candidate_identity(candidate,finding);
                    const auto value=history_comparison(identity,*signature);
                    if(value=="exact")relation=value;
                    else if(relation!="exact"&&(value=="compatible"||relation=="incompatible"))relation=value;
                }
            }
            const auto revision_id=str(revision,"revision_id");const V* review=nullptr;
            if(reviews)for(const auto& row:*reviews)if(str(row,"revision_id")==revision_id){review=&row;break;}
            bool checked_member=false;
            if(review)if(const auto* payload=get(*review,"payload"))
                if(const auto* checked=array(get(*payload,"checked_observations")))for(const auto& id:*checked)
                    checked_member=checked_member||members.count(string(&id));
            const bool supported=relation=="exact"&&review&&str(*review,"status")=="supported"&&checked_member;
            const auto status=supported?std::string("exact"):relation=="exact"?std::string("insufficient"):relation;
            incompatible=incompatible||status=="incompatible";
            insufficient=insufficient||status=="insufficient";compatible=compatible||status=="compatible";
            if(status=="incompatible")continue;
            V row=O{{"problem_id",copy(get(revision,"problem_id"))},{"source_problem_id",copy(get(revision,"problem_id"))},
                {"revision_id",revision_id},{"run_id",copy(get(revision,"run_id"))},{"status",status}};
            if(review)row["review"]=*review;
            candidates.push_back(std::move(row));
            if(supported) {
                exact_problems.insert(str(revision,"problem_id"));known_runs.insert(str(revision,"run_id"));
                const auto* old_group=get(revision,"group");
                impacts[str(revision,"run_id")]=old_group?copy(get(*old_group,"affected_metric_count")):V();
            }
        }
        if(selected)for(const auto& run:*selected)if(known_runs.count(string(&run))) {
            previous_runs.push_back(run);previous_impacts.push_back(impacts[string(&run)]);
        }
        const bool requested=selected&&!selected->empty();
        const auto status=!requested?"not_requested":exact_problems.size()>1?"ambiguous":
            !exact_problems.empty()?"known":compatible?"compatible":insufficient?"insufficient":
            !directory_complete?"unknown":incompatible?"incompatible":"new";
        V projected=O{{"status",status},{"selected_runs",selected?V(*selected):V(A{})},
            {"previous_runs",V(std::move(previous_runs))},{"previous_impacts",V(std::move(previous_impacts))},
            {"match_version","problem-match/1"},{"candidates",V(std::move(candidates))}};
        if(exact_problems.size()==1){projected["match_status"]="exact";projected["problem_id"]=*exact_problems.begin();}
        if(requested)projected["catalog_coverage"]=O{{"status",copy(get(catalog,"status"))},
            {"complete",copy(get(catalog,"complete"))},{"snapshot_identity",copy(get(catalog,"snapshot_identity"))}};
        group["history"]=std::move(projected);
    }
}

struct SignatureAssessment {std::string status,reason;V impact;};
std::string validation_gap(const V* finding) {
    if(!finding||str(*finding,"analysis_depth")!="deep")return "deep_analysis_not_completed";
    const auto* nested=get(*finding,"result");const auto& result=nested&&object(nested)?*nested:*finding;
    if(int_at(result,"unknown_ns")!=0)return "scheduler_coverage_incomplete";
    const auto* continuation=get(result,"continuation");
    if(!continuation)continuation=get(*finding,"continuation");
    const auto* coverage=continuation?get(*continuation,"completed_coverage"):nullptr;
    for(const auto* name:{"time_range_complete","thread_scope_complete","event_families_complete"})
        if(!coverage||!boolean(get(*coverage,name)))return std::string(name)+"_unproven";
    if(const auto* gaps=array(get(*continuation,"quality_gaps"));gaps&&!gaps->empty())return "trace_quality_gap";
    if((array(get(*continuation,"partial_reasons"))&&!array(get(*continuation,"partial_reasons"))->empty())||
       truthy(get(*continuation,"continuation_token"))||int_at(*coverage,"wakeup_frontier_count").value_or(0)>0||
       str(*continuation,"stop_reason")=="budget_exhausted")return "partial_investigation";
    return {};
}
SignatureAssessment assess_signature(const V* finding,const std::vector<const V*>& receipts,
        const std::string& key,const std::string& mechanism,bool associated=true) {
    if(!associated)return {"insufficient","application_frame_association_unproven",V()};
    const V* positive=nullptr;
    if(finding)for(const auto* family:{"hypotheses","validation_hypotheses"})if(const auto* rows=array(get(*finding,family)))
        for(const auto& row:*rows)if(exact_signature(row)==key&&str(row,"status")=="supported")positive=&row;
    if(positive)return {"supported","matching_positive_evidence",hypothesis_impact(*positive)?V(*hypothesis_impact(*positive)):V()};
    const V* exact=nullptr;bool conflict=false;
    for(const auto* receipt:receipts)if(exact_signature(*receipt)==key) {
        if(exact&&str(*exact,"status")!=str(*receipt,"status"))conflict=true;exact=receipt;
    }
    if(conflict)return {"insufficient","conflicting_mechanism_receipts",V()};
    if(exact&&str(*exact,"status")=="supported")return {"supported","matching_positive_evidence",hypothesis_impact(*exact)?V(*hypothesis_impact(*exact)):V()};
    const auto gap=validation_gap(finding);
    if(gap.empty()&&finding) {
        const auto* nested=get(*finding,"result");const auto& result=nested&&object(nested)?*nested:*finding;
        const auto* states=get(result,"states_ns");std::vector<const char*> required;
        if(mechanism=="function_load"||mechanism=="cpu_supply"||mechanism=="interrupt_pressure")required={"running"};
        else if(mechanism=="priority_insufficiency")required={"runnable"};
        else if(mechanism=="sleep_dependency")required={"sleep"};
        else if(mechanism=="lock_contention")required={"d"};
        else if(mechanism=="io_blocking")required={"io"};
        if(states&&!required.empty()&&std::all_of(required.begin(),required.end(),[&](const char* state){return int_at(*states,state)==0;}))
            return {"not_applicable","required_state_absent",V(0)};
        if(exact&&complete_receipt(*exact)&&str(*exact,"status")=="refuted")
            return {"refuted","complete_signature_check",V(0)};
    }
    bool attempted=exact||(finding&&str(*finding,"analysis_depth")=="deep");
    if(finding)for(const auto* family:{"hypotheses","validation_hypotheses"})if(const auto* rows=array(get(*finding,family)))
        for(const auto& row:*rows)attempted|=str(row,"mechanism")==mechanism;
    if(attempted)return {"insufficient",gap.empty()?"no_complete_signature_check":gap,V()};
    return {"unassessed","mechanism_not_checked",V()};
}
V source_identity(const V& source) {
    O identity;
    for(const auto* key:{"source_id","sha256","side","file_identity","plan_identity",
            "test_case_name","test_case_execution_id"})
        if(const auto* value=get(source,key);value&&!value->null())identity[key]=*value;
    return V(std::move(identity));
}
bool same_json(const V* left,const V* right) {
    return left&&right&&detail::canonical_value_equal(*left,*right);
}
template<bool consume=false,class Source>
void merge_record_array(V& destination,Source& source,const char* field,
        detail::RecordArrayMergeIndex* retained=nullptr) {
    auto* value=get(source,field);
    auto* incoming=value?std::get_if<A>(&value->data):nullptr;
    if(!incoming)return;
    if(!has(destination,field))destination[field]=V::array();
    auto* existing=std::get_if<A>(&get(destination,field)->data);
    if(!existing)throw std::invalid_argument(std::string("unit business field is not an array: ")+field);
    detail::RecordArrayMergeIndex local;
    if constexpr(consume)(retained?*retained:local).append(*existing,std::move(*incoming));
    else (retained?*retained:local).append(*existing,*incoming);
}

// M02 global output owns only bounded references to already verified immutable
// unit assets. Full optional details remain authoritative in those unit assets.
bool matching_optional_field(std::string_view name) {
    for(const auto* field:{"target_frame_key","baseline_frame_key","target_frame_ref","baseline_frame_ref",
            "similarity_components","event_segment","segment_basis","position_evidence","position_conflict_baseline_frame_key",
            "anchor_evidence","sequence_coverage","match_audit_group_id","ambiguous","near_candidate_count",
            "near_candidates_omitted","near_candidates_truncated","near_candidate_frame_keys","audit_evidence_status","sub_reason",
            "work_measurement_comparison"})
        if(name==field)return true;
    return false;
}
V matching_legacy_row(const V& value) {
    O out;if(const auto* fields=object(&value))for(const auto& field:*fields)
        if(!matching_optional_field(field.first))out.emplace(field.first,field.second);
    return V(std::move(out));
}
V matching_legacy_document(const V& value) {
    O out;if(const auto* fields=object(&value))for(const auto& field:*fields) {
        if(field.first=="matching_audit"||field.first=="empty_correspondence_reason")continue;
        if(field.first=="rows") {
            A rows;if(const auto* input=array(&field.second)){rows.reserve(input->size());for(const auto& row:*input)rows.push_back(matching_legacy_row(row));}
            out[field.first]=std::move(rows);
        }else out.emplace(field.first,field.second);
    }
    return V(std::move(out));
}
V measurement_legacy_comparison(const V& value) {
    if(!object(&value))return copy_without_unit_render_metadata(value);
    O out;if(const auto* fields=object(&value))for(const auto& field:*fields)
        if(field.first!="work_measurement_comparison"&&field.first!="render_ui_rt_evidence"&&field.first!="render_wait_chain")out.emplace(field.first,copy_without_unit_render_metadata(field.second));
    return V(std::move(out));
}
V measurement_legacy_business_row(const V& value) {
    if(!object(&value))return copy_without_unit_render_metadata(value);
    O out;if(const auto* fields=object(&value))for(const auto& field:*fields)
        if(field.first!="work_measurement_comparison"&&field.first!="render_ui_rt_evidence"&&field.first!="render_wait_chain")out.emplace(field.first,
            field.first=="comparison"?measurement_legacy_comparison(field.second):copy_without_unit_render_metadata(field.second));
    return V(std::move(out));
}
V measurement_legacy_business_rows(const V& value) {
    if(!array(&value))return copy_without_unit_render_metadata(value);
    A out;if(const auto* rows=array(&value)){out.reserve(rows->size());
        for(const auto& row:*rows)out.push_back(measurement_legacy_business_row(row));}
    return V(std::move(out));
}
V matching_legacy_contract(const V& value) {
    O out;if(const auto* fields=object(&value))for(const auto& field:*fields) {
        if(field.first=="comparison_measurements"||field.first=="render_ui_rt_evidence"||field.first=="render_wait_chain")continue;
        out.emplace(field.first,field.first=="frame_matching"?matching_legacy_document(field.second):
            field.first=="frame_matches"?measurement_legacy_business_rows(field.second):copy_without_unit_render_metadata(field.second));
    }
    return V(std::move(out));
}
bool composed_elsewhere_field(std::string_view field) {
    for(const auto* name:{"population_discovery","representative_plan","deep_investigation_plan",
            "hypothesis_validation","impact_attribution","pattern_impact_attribution","groups",
            "formal_groups","scope_views","coverage","grouping_coverage","operation_frame_inventory",
            "operation_comparisons","cross_frame_patterns","operation_frame_observations",
            "operation_execution_comparisons","history_reviews","ledgers","comparison_contract",
            "task_graph","frame_inventory","codrax","llm","io_conversion","status","run_id",
            "analysis_fingerprint","analysis_generation","oh_rs_analysis"})if(field==name)return true;
    return false;
}
V matching_legacy_analysis(const V& value,bool merge_only=false) {
    // Replace existing clones, without retaining unit-only optional metadata.
    O out;if(const auto* fields=object(&value))for(const auto& field:*fields) {
        if(field.first=="render_ui_rt_evidence"||field.first=="render_wait_chain"||
           (merge_only&&composed_elsewhere_field(field.first)))continue;
        out.emplace(field.first,field.first=="comparison_contract"?matching_legacy_contract(field.second):
            field.first=="startup_calculations"?legacy_startup_calculations(field.second):
            (field.first=="findings"||field.first=="scope_findings"||field.first=="scope_views"||
             field.first=="operation_comparisons")?measurement_legacy_business_rows(field.second):copy_without_unit_render_metadata(field.second));
    }
    return V(std::move(out));
}

const std::string* matching_text(const V* value) {
    return value?std::get_if<std::string>(&value->data):nullptr;
}
// Called only after strict receipt/implementation/source ownership validation.
// The full source_id disjointness proof belongs to that existing reducer pass.
V global_comparison_measurements(const A& references,const A& original_references,
        const EvidenceMemoryReservation& prior,EvidenceMemoryReservation& reservation,const ControlView& control) {
    bool present=false;
    const auto measurements=[](const V& reference)->const V* {
        const auto* analysis=get(reference,"analysis");const auto* contract=analysis?get(*analysis,"comparison_contract"):nullptr;
        return contract?get(*contract,"comparison_measurements"):nullptr;
    };
    for(const auto& reference:references)if(measurements(reference)){present=true;break;}
    if(!present)return V(); // Legacy receipts never gain synthetic measurements.
    constexpr std::size_t max_views=8192;
    const auto count=references.size();
    if(count!=original_references.size())throw std::runtime_error("comparison unit reference order changed");
    if(count>max_views) {
        // Do not allocate an unbounded pointer table or inherit the first unit.
        constexpr std::size_t bytes=16*1024,strings=2048;
        if(prior.derived_bytes>8*1024*1024-bytes||prior.string_bytes>256*1024-strings)return V();
        reservation={bytes,strings};
        return O{{"schema","comparison-measurements/1"},{"scope","unit_asset_references"},
            {"status","unavailable"},{"reason","unit_reference_table_capacity_exceeded"},
            {"population",V()},{"population_aggregation","unavailable"},
            {"omitted_unit_reference_inputs",I(count)},{"unit_refs",A{}},{"pair_comparisons",A{}},
            {"causal_claim",false}};
    }
    // One existing input position table, one order column and one keep byte.
    // Prepay every capacity BEFORE allocation. All scalar keys remain borrowed.
    const auto prepaid=count*(sizeof(ComparisonMeasurementUnitView)+sizeof(std::size_t)+sizeof(unsigned char))+
        sizeof(std::vector<ComparisonMeasurementUnitView>)+sizeof(std::vector<std::size_t>)+
        sizeof(std::vector<unsigned char>)+4096u;
    if(prepaid>512*1024||prior.derived_bytes>8*1024*1024-prepaid)return V();
    reservation={prepaid,0};
    std::vector<ComparisonMeasurementUnitView> views;views.reserve(count);
    std::vector<std::size_t> order;order.reserve(count);
    std::vector<unsigned char> keep;keep.reserve(count);keep.assign(count,0);
    const auto receipt=[](const V& reference)->const V& {
        const auto* wrapped=get(reference,"receipt");return wrapped&&object(wrapped)?*wrapped:reference;
    };
    const auto unit_key=[&](std::size_t position)->const std::string& {
        const auto* value=get(receipt(references[position]),"unit_identity");
        const auto* key=value?std::get_if<std::string>(&value->data):nullptr;
        if(!key||key->empty())throw std::runtime_error("verified comparison unit identity unavailable");
        return *key;
    };
    for(std::size_t n=0;n<count;++n){if((n&4095u)==0u)check_cancelled(control);
        views.push_back({measurements(references[n]),&original_references[n]});order.push_back(n);}
    if(views.capacity()!=count||order.capacity()!=count||keep.capacity()!=count)
        throw std::runtime_error("comparison reference table allocation exceeds prepaid capacity");
    std::sort(order.begin(),order.end(),[&](std::size_t a,std::size_t b){
        const auto& x=unit_key(a);const auto& y=unit_key(b);return x==y?a<b:x<y;});
    const std::string* previous=nullptr;
    for(const auto position:order){const auto& key=unit_key(position);
        if(!previous||*previous!=key){keep[position]=1;previous=&key;}}
    std::size_t output=0;
    for(std::size_t n=0;n<count;++n)if(keep[n])views[output++]=views[n];
    views.resize(output); // Preserve original request order after deduplication.
    // Embedded/legacy fixture receipts lack the production file/source binding
    // proof. Their measurements remain readable without granting full coverage.
    const bool verified_files=std::all_of(original_references.begin(),original_references.end(),
        [](const V& reference){return str(reference,"schema")=="native-analysis-unit-reference/1";});
    auto result=reduce_comparison_measurements(views,reservation,prior,control,verified_files?
        ComparisonPopulationProof::source_disjoint_units_verified:ComparisonPopulationProof::unverified);
    if(result.null())reservation={};
    return result;
}

// Structural presence probe only. It grants no facts, lifetime or budget.
bool recorded_startup_optional_document(const V& reference,const ControlView& control) {
    const V* calculation=nullptr;
    if(const auto* analysis=get(reference,"analysis"))calculation=get(*analysis,"startup_calculations");
    if(!calculation||calculation->null()) {
        const V* receipt=&reference;
        if(const auto* wrapped=get(reference,"receipt");wrapped&&object(wrapped))receipt=wrapped;
        if(const auto* payload=get(*receipt,"payload"))calculation=get(*payload,"startup_calculations");
    }
    if(!calculation)return false;
    if(const auto* summary=get(*calculation,"startup_evidence_summary");summary&&
       str(*summary,"schema")=="startup-evidence-summary/1")return true;
    if(const auto* entries=array(get(*calculation,"startups"))) {
        std::size_t inspected=0;
        for(const auto& row:*entries) {
            if((inspected&31u)==0)check_cancelled(control);
            if(inspected++>=8192)break;
            if(const auto* evidence=get(row,"startup_evidence");evidence&&
               str(*evidence,"schema")=="startup-evidence/1")return true;
        }
    }
    return false;
}
// Prepay the future OLD M02/M03/U02 obligations before allocating R13's
// pointer table. This conservative bridge is replaced by real stage own values
// as the pipeline advances; it is not charged a second time or serialized.
bool startup_capture_host_prior(std::size_t unique_unit_upper_bound,
        std::size_t work_reference_capacity,const EvidenceMemoryReservation& history_header,
        EvidenceMemoryReservation& prior) {
    constexpr std::size_t bytes=8*1024*1024,strings=256*1024;
    constexpr std::size_t matching_cap=512*1024,measurement_cap=512*1024;
    constexpr std::size_t serialized_body=1024*1024-4096;
    if(history_header.derived_bytes>bytes||history_header.string_bytes>strings)return false;
    std::size_t ceiling=history_header.derived_bytes;
    const auto add=[&](std::size_t n) {
        if(n>bytes-ceiling)return false;
        ceiling+=n;return true;
    };
    if(work_reference_capacity>bytes/sizeof(WorkEvidenceSummaryRef))return false;
    const auto slots=std::min<std::size_t>(8192,unique_unit_upper_bound);
    if(slots>bytes/(2*sizeof(V)))return false;
    // Every old U02 admission has memory <=6*serialized admission, except
    // the fixed header/reference table and the separately reserved Value slots.
    // complete row 12288/(2048+...) <=6; missing 1024/256=4;
    // normal chars <=2*escaped chars. No assumption of unconditional64KiB slack.
    if(!add(matching_cap)||!add(measurement_cap)||!add(16384)||
       !add(work_reference_capacity*sizeof(WorkEvidenceSummaryRef))||
       !add(slots*2*sizeof(V))||!add(6*serialized_body))return false;
    prior={ceiling,strings}; // All legacy strings prepaid; the table uses zero.
    return true;
}

struct GlobalMatchingAuditCollector {
    A references;EvidenceMemoryReservation prepaid;
    I eligible=0,unavailable=0,omitted=0,legacy=0;
    bool active=false;
    void consume(const V& reference,const V& analysis,const V& receipt,
            const EvidenceMemoryReservation& host_prior={}) {
        const auto* contract=get(analysis,"comparison_contract");
        const auto* matching=contract?get(*contract,"frame_matching"):nullptr;
        const auto* audit=matching?get(*matching,"matching_audit"):nullptr;
        if(!audit||!object(audit)){++legacy;return;}
        const auto verify_shared_host=[&](std::size_t own_bytes,std::size_t own_strings) {
            if(host_prior.derived_bytes>8*1024*1024||host_prior.string_bytes>256*1024||
               own_bytes>8*1024*1024-host_prior.derived_bytes||
               own_strings>256*1024-host_prior.string_bytes)
                throw std::invalid_argument("invalid matching audit host reservation");
        };
        if(!active){verify_shared_host(32*1024,8*1024);active=true;prepaid={32*1024,8*1024};}
        ++eligible;
        const auto* unit=matching_text(get(receipt,"unit_identity"));
        const auto* path=matching_text(get(reference,"path"));
        const auto* digest=matching_text(get(reference,"sha256"));
        const auto* ref_unit=matching_text(get(reference,"unit_identity"));
        const auto* ref_schema=matching_text(get(reference,"schema"));
        const auto* audit_unit=matching_text(get(*audit,"unit_ref"));
        const auto* revision=matching_text(get(*audit,"revision"));
        const bool available=revision&&*revision=="frame-matching-audit/1"&&unit&&audit_unit&&*unit==*audit_unit&&
            path&&digest&&ref_unit&&*unit==*ref_unit&&ref_schema&&*ref_schema=="native-analysis-unit-reference/1";
        if(!available){++unavailable;return;}
        if(unit->size()>256||path->size()>256||digest->size()>256){++omitted;return;}
        // Include both unit string occurrences, every fixed key and fixed value.
        constexpr std::size_t fixed_text=sizeof("unit_refstatusasset_refschemapathsha256unit_identitysectionavailablenative-analysis-unit-reference/1/analysis/comparison_contract/frame_matching")-1;
        const auto text=2*unit->size()+path->size()+digest->size()+fixed_text;
        // Fixed seven outer/asset fields. Nodes, four live Value copies and four
        // escaped serializer buffers are prepaid from this ONE global envelope.
        const auto node=sizeof(O::value_type)+4*sizeof(void*)+32;
        const auto memory=4*(10*node+2*sizeof(V)+2*text+10*32)+4*(6*text+256);
        const auto strings=4*text;
        if(references.size()>=1024||
                memory>512*1024-prepaid.derived_bytes||strings>64*1024-prepaid.string_bytes){++omitted;return;}
        verify_shared_host(prepaid.derived_bytes+memory,prepaid.string_bytes+strings);
        prepaid.derived_bytes+=memory;prepaid.string_bytes+=strings;
        references.emplace_back(O{{"unit_ref",*unit},{"status","available"},
            {"asset_ref",O{{"schema","native-analysis-unit-reference/1"},{"path",*path},{"sha256",*digest},{"unit_identity",*unit}}},
            {"section","/analysis/comparison_contract/frame_matching"}});
    }
    V project() {
        if(!active)return V();
        return O{{"revision","frame-matching-audit/1"},{"causal_claim",false},
            {"scope","unit_asset_references"},{"unit_refs",std::move(references)},
            {"eligible_units",eligible},{"unavailable_units",unavailable},{"omitted_units",omitted},{"not_recorded_units",legacy},
            {"truncated",omitted!=0||unavailable!=0||legacy!=0},{"full_unit_audits_inline",false},
            {"mechanism_check_complete",V()},{"reserved_derived_bytes",I(prepaid.derived_bytes)},
            {"reserved_string_bytes",I(prepaid.string_bytes)}};
    }
};

void merge_unit_frame_contracts(V& destination,const ReductionAnalyses& analyses) {
    A rows,pairs,limitations,references;std::map<std::string,V> rows_by_id,pairs_by_id,refs_by_id;
    std::set<std::string> limitation_ids;std::map<std::string,V> profiles;
    std::vector<std::string> profile_order;
    std::map<std::string,detail::RecordArrayMergeIndex> profile_frame_indexes;
    V matching;bool attempted=true;I aligned=0;
    const auto collect=[](const V& source,const char* field,A& output,std::map<std::string,V>& seen,const char* identity) {
        if(const auto* items=array(get(source,field)))for(const auto& row:*items) {
            const auto id=first_string(row,{identity});if(id.empty())throw std::invalid_argument("frame correspondence row has no identity");
            const auto [found,inserted]=seen.emplace(id,row);
            if(!inserted&&found->second.json()!=row.json())throw std::runtime_error("conflicting frame correspondence across units");
            if(inserted)output.push_back(row);
        }
    };
    for(const auto* analysis:analyses.select({"comparison_contract"})) {
        const auto* original=get(*analysis,"comparison_contract");if(!original)continue;
        const auto projected=matching_legacy_contract(*original);const auto* contract=&projected;
        const auto* part=get(*contract,"frame_matching");if(!part||!object(part))continue;
        if(matching.null())matching=*part;
        else if(str(matching,"schema")!=str(*part,"schema")||str(matching,"algorithm")!=str(*part,"algorithm"))
            throw std::runtime_error("incompatible frame correspondence algorithms across units");
        collect(*part,"rows",rows,rows_by_id,"target_observation_id");
        collect(*contract,"frame_matches",pairs,pairs_by_id,"target_observation_id");
        collect(*part,"baseline_references",references,refs_by_id,"observation_id");
        attempted&=truthy(get(*part,"all_target_janks_attempted"));
        const auto count=int_at(*part,"aligned_groups").value_or(0);
        if(count<0||count>(std::numeric_limits<I>::max)()-aligned)throw std::overflow_error("frame correspondence group total overflow");
        aligned+=count;
        if(const auto* entries=array(get(*part,"limitations")))for(const auto& row:*entries)
            if(limitation_ids.insert(row.json()).second)limitations.push_back(row);
        if(const auto* entries=array(get(*part,"marker_profiles")))for(const auto& row:*entries) {
            const auto key=V(A{copy(get(row,"app")),copy(get(row,"role"))}).json();
            const auto [found,inserted]=profiles.emplace(key,row);
            if(inserted)profile_order.push_back(key);else merge_record_array(found->second,row,"frames",&profile_frame_indexes[key]);
        }
    }
    if(matching.null())return;
    O counts{{"baseline_jank",0},{"baseline_normal",0},{"unmatched",0}};
    for(const auto& row:rows) {const auto status=str(row,"status");if(!counts.count(status))throw std::invalid_argument("invalid frame correspondence status");counts[status]=counts[status].integer()+1;}
    A marker_profiles;for(const auto& key:profile_order)marker_profiles.push_back(profiles.at(key));
    matching["rows"]=V(std::move(rows));matching["counts"]=V(std::move(counts));matching["target_jank_frames"]=I(rows_by_id.size());
    matching["all_target_janks_attempted"]=attempted;matching["aligned_groups"]=aligned;
    matching["limitations"]=V(std::move(limitations));matching["baseline_references"]=V(std::move(references));
    matching["marker_profiles"]=V(std::move(marker_profiles));
    if(!object(get(destination,"comparison_contract")))destination["comparison_contract"]=V::object();
    destination["comparison_contract"]["frame_matching"]=std::move(matching);
    destination["comparison_contract"]["frame_matches"]=V(std::move(pairs));
}
void merge_fragment_inventories(V& destination,const ReductionAnalyses& analyses) {
    V inventory,global_inventory;std::string global_identity;std::size_t planning_units=0;A sources;std::set<std::string> source_ids;
    for(const auto* analysis:analyses.select({"fragment_inventory"})) {
        const auto* original=get(*analysis,"fragment_inventory");if(!original||!object(original))continue;
        const auto projected=copy_without_unit_render_metadata(*original);const auto* contribution=&projected;
        const bool planned=int_at(*contribution,"candidate_fragments").value_or(0)>0;
        const auto identity=str(*contribution,"global_plan_identity");
        if(!identity.empty()) {
            auto business=*contribution;std::get<O>(business.data).erase("sources");
            if(global_identity.empty()){global_identity=identity;global_inventory=business;}
            else if(global_identity!=identity||global_inventory.json()!=business.json())
                throw std::runtime_error("conflicting global fragment admission plans across units");
        } else if(planned&&++planning_units>1)
            throw std::runtime_error("global unlabelled fragment cohorts cannot be reduced from independent plans");
        if(inventory.null()||planned)inventory=*contribution;
        if(const auto* rows=array(get(*contribution,"sources")))for(const auto& source:*rows) {
            const auto* identity=get(source,"identity");const auto id=identity?str(*identity,"source_id"):std::string();
            if(id.empty())throw std::invalid_argument("fragment fact inventory has no source identity");
            if(!source_ids.insert(id).second)throw std::runtime_error("duplicate fragment fact inventory source");
            sources.push_back(source);
        }
    }
    if(!global_identity.empty()&&planning_units)throw std::runtime_error("local and global fragment plans cannot be mixed");
    if(inventory.null())return;
    inventory["sources"]=V(sources);destination["fragment_inventory"]=std::move(inventory);
    if(!object(get(destination,"frame_inventory")))destination["frame_inventory"]=V::object();
    destination["frame_inventory"]["source_fact_inventory"]=V(std::move(sources));
}
void rebase_source_index(V& row,const std::string& source_id,
        const std::map<std::string,std::size_t>& manifest_source_order) {
    const auto found=manifest_source_order.find(source_id);
    row["source_index"]=found==manifest_source_order.end()?V():V(static_cast<std::int64_t>(found->second));
}
V startup_business_identity(const V& observation) {
    O identity;
    const auto& payload=metric_payload(observation);
    const auto* scope=observation_scope(observation);
    for(const auto* key:{"application_name","test_case_name","operation_name","operation_ordinal",
            "startup_type","metric_definition_id","definition_revision"}) {
        if(has(payload,key))identity[key]=copy(get(payload,key));
        else if(scope&&has(*scope,key))identity[key]=copy(get(*scope,key));
    }
    return identity_fields(V(std::move(identity)));
}
struct StartupStageAggregate {
    V identity;
    std::set<std::string> target_ids,baseline_ids;
    std::map<std::string,std::map<std::string,std::int64_t>> target;
    std::map<std::string,std::map<std::string,std::int64_t>> baseline;
    std::map<std::string,V> stage_identity;
    std::map<std::string,std::map<std::string,std::vector<I>>> report_samples;
    std::map<std::string,std::map<std::string,I>> report_types;
};
std::pair<A,A> aggregate_startup_stages(const std::vector<V>& startup_rows) {
    std::map<std::string,StartupStageAggregate> cohorts;
    for(const auto& startup:startup_rows) {
        const auto side=first_string(startup,{"side"});
        if(side!="target"&&side!="baseline")continue;
        const auto id=first_string(startup,{"startup_id"});if(id.empty())continue;
        const auto identity=copy(get(startup,"business_identity"));
        const auto key=object(&identity)?identity.json():std::string();
        if(key.empty())continue;
        auto& cohort=cohorts[key];if(cohort.identity.null())cohort.identity=identity;
        auto& ids=side=="target"?cohort.target_ids:cohort.baseline_ids;
        auto& values=side=="target"?cohort.target:cohort.baseline;
        if(!ids.insert(id).second)continue;
        const auto* observation=get(startup,"observation");
        auto kind=observation?first_string(*observation,{"startup_type"}):std::string();
        if(kind!="cold"&&kind!="warm"&&kind!="hot")kind="unknown";
        ++cohort.report_types[side][kind];
        if(const auto* measured=get(startup,"report_measurements"))
            for(const auto* metric:{"response","present","content","first_frame","complete"})
                if(const auto value=int_at(*measured,metric))cohort.report_samples[side][metric].push_back(*value);
        const auto* stages=array(get(startup,"stages"));if(!stages)continue;
        for(const auto& stage:*stages) {
            const auto from=first_string(stage,{"start_boundary"}),to=first_string(stage,{"end_boundary"});
            const auto duration=int_at(stage,"duration_ns");if(from.empty()||to.empty()||!duration||*duration<0)continue;
            const auto stage_key=V(A{V(from),V(to)}).json();
            cohort.stage_identity.emplace(stage_key,O{{"start_boundary",from},{"end_boundary",to}});
            values[stage_key].emplace(id,*duration);
        }
    }
    A applications,statistics;
    for(const auto& [cohort_key,cohort]:cohorts) {
        (void)cohort_key;
        A target_ids,baseline_ids;
        for(const auto& id:cohort.target_ids)target_ids.emplace_back(id);
        for(const auto& id:cohort.baseline_ids)baseline_ids.emplace_back(id);
        O report_metrics,report_types;
        for(const auto* side:{"target","baseline"}) {
            O types{{"cold",0},{"warm",0},{"hot",0},{"unknown",0}};
            const auto found=cohort.report_types.find(side);
            if(found!=cohort.report_types.end())for(const auto& type:found->second)types[type.first]=type.second;
            report_types[side]=std::move(types);
        }
        for(const auto* metric:{"response","present","content","first_frame","complete"}) {
            O sides;
            for(const auto* side:{"target","baseline"}) {
                std::vector<I> samples;
                const auto found=cohort.report_samples.find(side);
                if(found!=cohort.report_samples.end()) {
                    const auto values=found->second.find(metric);
                    if(values!=found->second.end())samples=values->second;
                }
                sides[side]=samples.empty()?V():V(O{{"median",double(median(samples))/1000000.}});
            }
            report_metrics[metric]=std::move(sides);
        }
        applications.emplace_back(O{{"business_identity",cohort.identity},
            {"report_metrics",std::move(report_metrics)},{"report_types",std::move(report_types)},
            {"target_startup_count",static_cast<std::int64_t>(cohort.target_ids.size())},
            {"baseline_startup_count",static_cast<std::int64_t>(cohort.baseline_ids.size())},
            {"target_startup_ids",V(std::move(target_ids))},
            {"baseline_startup_ids",V(std::move(baseline_ids))}});
        for(const auto& [stage_key,stage]:cohort.stage_identity) {
            const auto target=cohort.target.find(stage_key),baseline=cohort.baseline.find(stage_key);
            const std::map<std::string,std::int64_t> empty;
            const auto& target_values=target==cohort.target.end()?empty:target->second;
            const auto& baseline_values=baseline==cohort.baseline.end()?empty:baseline->second;
            std::vector<std::int64_t> target_durations,baseline_durations;
            for(const auto& [id,duration]:target_values){(void)id;target_durations.push_back(duration);}
            for(const auto& [id,duration]:baseline_values){(void)id;baseline_durations.push_back(duration);}
            const bool target_complete=!cohort.target_ids.empty()&&target_values.size()==cohort.target_ids.size();
            const bool baseline_complete=!cohort.baseline_ids.empty()&&baseline_values.size()==cohort.baseline_ids.size();
            const V target_median=target_durations.empty()?V():V(median(std::move(target_durations)));
            const V baseline_median=baseline_durations.empty()?V():V(median(std::move(baseline_durations)));
            V delta;
            if(target_complete&&baseline_complete) {
                const auto target_value=std::get_if<std::int64_t>(&target_median.data);
                const auto baseline_value=std::get_if<std::int64_t>(&baseline_median.data);
                if(target_value&&baseline_value)delta=V(*target_value-*baseline_value);
            }
            const auto status=target_values.empty()&&baseline_values.empty()?"unavailable":
                target_complete&&baseline_complete?"measured":"partial";
            statistics.emplace_back(O{{"business_identity",cohort.identity},{"stage",stage},
                {"target_median_duration_ns",target_median},{"baseline_median_duration_ns",baseline_median},
                {"duration_delta_ns",delta},{"target_coverage",O{{"known",static_cast<std::int64_t>(target_values.size())},
                    {"total",static_cast<std::int64_t>(cohort.target_ids.size())},{"complete",target_complete}}},
                {"baseline_coverage",O{{"known",static_cast<std::int64_t>(baseline_values.size())},
                    {"total",static_cast<std::int64_t>(cohort.baseline_ids.size())},{"complete",baseline_complete}}},
                {"comparison_basis",cohort.baseline_ids.empty()?V("unpaired_population"):V("population_cohort")},
                {"causal_claim",false},{"status",status}});
        }
    }
    return {std::move(applications),std::move(statistics)};
}
V insufficient_window_explanation(const std::string& reason) {
    return O{{"basis","anomalous_fence_gap_union"},{"status","insufficient"},{"reason",reason},
        {"total_ns",V()},{"explained_ns",V()},{"unexplained_ns",V()},{"ratio",V()}};
}
std::string startup_window_status(const std::string& source_status) {
    if(source_status=="matched"||source_status.find("uniquely_associated")!=std::string::npos)return "matched";
    if(source_status=="skipped_invalid"||source_status.find("invalid")!=std::string::npos)return "skipped_invalid";
    if(source_status.find("unresolved")!=std::string::npos||source_status.find("unmatched")!=std::string::npos||
       source_status.find("ambiguous")!=std::string::npos||source_status.find("not_observed")!=std::string::npos)
        return "application_unresolved";
    if(source_status=="cancelled")return "cancelled";
    if(source_status=="outside_trace")return "outside_trace";
    return "failed";
}
V project_startup_windows(const V* input_rows,const V& startups,const V& errors,const V& local_windows) {
    const auto* frozen=array(input_rows);
    if(!frozen)return V::array();
    std::map<std::int64_t,V> supplied;
    if(const auto* rows=array(&local_windows))for(const auto& item:*rows) {
        const auto row=int_at(item,"row");const auto* window=get(item,"window");
        if(!row||!window||!object(window))throw std::invalid_argument("startup window calculation lacks its frozen row");
        const auto [found,inserted]=supplied.emplace(*row,item);
        if(!inserted&&found->second.json()!=item.json())
            throw std::runtime_error("conflicting startup window calculation identity");
    }
    A output;
    for(const auto& input:*frozen) {
        const auto row=int_at(input,"row");
        if(!row)throw std::invalid_argument("frozen startup window has no integer row identity");
        auto found=supplied.find(*row);
        if(found!=supplied.end()) {
            if(!same_json(get(found->second,"window"),&input))
                throw std::runtime_error("startup calculation differs from frozen Excel row");
            output.push_back(found->second);supplied.erase(found);continue;
        }
        const auto expected_startup_id="Excel row "+std::to_string(*row);
        const V* matched_startup=nullptr;
        if(const auto* rows=array(&startups))for(const auto& startup:*rows)
            if(first_string(startup,{"input_startup_id"})==expected_startup_id) {
                matched_startup=&startup;break;
            }
        V status;V startup_id;V error;
        if(matched_startup) {
            status=V("matched");startup_id=copy(get(*matched_startup,"startup_id"));
        } else {
            if(const auto* rows=array(&errors))for(const auto& candidate:*rows)
                if(first_string(candidate,{"startup_id"})==expected_startup_id||int_at(candidate,"row")==row) {
                    error=candidate;
                    status=V(startup_window_status(first_string(candidate,{"status","error","reason"})));
                    break;
                }
            if(status.null()) {
                if(const auto raw=first_string(input,{"status"});raw=="skipped_invalid"||raw=="failed"||raw=="cancelled")
                    status=V(raw);
                else status=V(array(&startups)&&!array(&startups)->empty()?"application_unresolved":"failed");
            }
        }
        O result{{"row",*row},{"window",input},{"status",status}};
        if(!startup_id.null())result["startup_id"]=startup_id;
        if(!error.null())result["error"]=error;
        output.emplace_back(std::move(result));
    }
    if(!supplied.empty())throw std::runtime_error("startup calculation is outside frozen Excel rows");
    return V(std::move(output));
}
V calculate_window_explanation(const V* inputs,std::int64_t row_number) {
    if(!inputs||!object(inputs))return insufficient_window_explanation("window_contribution_receipt_unavailable");
    const auto* expected=array(get(*inputs,"expected_scopes"));
    const auto* receipts=array(get(*inputs,"receipts"));
    if(!expected||!receipts)return insufficient_window_explanation("window_contribution_receipt_malformed");
    const auto identity_key=[](const V& value) {
        return first_string(value,{"source_id"})+"\x1f"+first_string(value,{"observation_id"});
    };
    std::map<std::string,V> expected_by_identity,receipt_by_identity;
    bool expected_identity_complete=true;
    if(expected->empty())return insufficient_window_explanation("window_scope_unavailable");
    for(const auto& item:*expected) {
        const auto key=identity_key(item);
        if(first_string(item,{"source_id"}).empty()||first_string(item,{"observation_id"}).empty())
            {expected_identity_complete=false;continue;}
        const auto [found,inserted]=expected_by_identity.emplace(key,item);
        if(!inserted&&found->second.json()!=item.json())
            return insufficient_window_explanation("conflicting_expected_scope_identity");
    }
    for(const auto& receipt:*receipts) {
        if(!object(&receipt)||int_at(receipt,"row").value_or(-1)!=row_number)continue;
        const auto key=identity_key(receipt);
        if(first_string(receipt,{"source_id"}).empty()||first_string(receipt,{"observation_id"}).empty())
            return insufficient_window_explanation("contribution_scope_identity_missing");
        if(!expected_by_identity.count(key))
            return insufficient_window_explanation("contribution_outside_window_scope");
        const auto [found,inserted]=receipt_by_identity.emplace(key,receipt);
        if(!inserted&&found->second.json()!=receipt.json())
            return insufficient_window_explanation("conflicting_window_contribution_receipt");
    }
    if(!expected_identity_complete||expected_by_identity.empty())
        return insufficient_window_explanation("window_scope_identity_incomplete");
    if(receipt_by_identity.size()!=expected_by_identity.size())
        return insufficient_window_explanation("window_contribution_coverage_incomplete");
    std::optional<std::int64_t> budget;
    std::vector<std::int64_t> rows;
    for(const auto& [identity,receipt]:receipt_by_identity) {
        (void)identity;
        if(first_string(receipt,{"coverage_status","status"})!="complete")
            return insufficient_window_explanation("window_contribution_coverage_incomplete");
        const auto receipt_budget=int_at(receipt,"gap_duration_ns");
        const auto* contributions=array(get(receipt,"contributions"));
        if(!receipt_budget||*receipt_budget<0||!contributions)
            return insufficient_window_explanation("window_contribution_receipt_malformed");
        if(budget&&*budget!=*receipt_budget)
            return insufficient_window_explanation("conflicting_window_gap_budget");
        budget=*receipt_budget;
        for(const auto& contribution:*contributions) {
            const auto frame_start=int_at(contribution,"frame_start_ns");
            const auto frame_end=int_at(contribution,"frame_end_ns");
            const auto gap_start=int_at(contribution,"gap_start_ns");
            const auto gap_end=int_at(contribution,"gap_end_ns");
            const auto impact=int_at(contribution,"unclipped_impact_ns");
            const auto participants=int_at(contribution,"participant_count");
            const auto* supported_value=get(contribution,"supported");
            const auto* endpoint_value=get(contribution,"endpoint_interval");
            const auto* supported=supported_value?std::get_if<bool>(&supported_value->data):nullptr;
            const auto* endpoint=endpoint_value?std::get_if<bool>(&endpoint_value->data):nullptr;
            if(!object(&contribution)||!frame_start||!frame_end||!gap_start||!gap_end||!impact||
               !participants||!supported||!endpoint||*frame_end<*frame_start||*impact<0||*participants<=0)
                return insufficient_window_explanation("window_contribution_row_malformed");
            rows.insert(rows.end(),{*frame_start,*frame_end,*gap_start,*gap_end,*impact,
                *supported?1:0,*participants,*endpoint?1:0});
        }
    }
    if(!budget)return insufficient_window_explanation("window_gap_budget_unavailable");
    if(*budget==0)return insufficient_window_explanation("zero_fence_gap_budget");
    std::int64_t output[2]{};
    const auto* data=rows.empty()?nullptr:rows.data();
    const auto code=perfsage_fence_explanation_coverage(data,rows.size()/8,*budget,output);
    if(code!=0)throw std::runtime_error("native fence explanation coverage kernel rejected contribution rows");
    return O{{"basis","anomalous_fence_gap_union"},{"status","measured"},{"total_ns",*budget},
        {"explained_ns",output[0]},{"unexplained_ns",output[1]},
        {"ratio",static_cast<double>(output[0])/static_cast<double>(*budget)}};
}
void project_window_execution(V& result) {
    const auto* windows=array(get(result,"window_calculations"));
    if(!windows)return;
    std::size_t failed=0;bool cancelled=false;
    std::set<std::string> sources,invalid_sources;
    for(const auto& row:*windows) {
        const auto status=str(row,"status");
        cancelled=cancelled||status=="cancelled";
        if(status=="failed"||status=="outside_trace"||status=="invalid_trace")++failed;
        const auto* window=get(row,"window");
        const auto source=window?first_string(*window,{"source_id","local_trace","trace_key","trace","trace_url"}):std::string();
        if(!source.empty()) {
            sources.insert(source);
            if(status=="skipped_invalid")invalid_sources.insert(source);
        }
    }
    result["window_execution_status"]=cancelled?"cancelled":windows->empty()||failed==windows->size()?"failed":
        failed?"partial":"completed";
    result["trace_count"]=static_cast<std::int64_t>(sources.size());
    result["invalid_traces"]=static_cast<std::int64_t>(invalid_sources.size());
}
V build_window_calculations(const ScopePlan& scopes,const EvidenceSet& evidence,
        const ComparisonPlan& comparisons,const InvestigationResults& investigation) {
    struct WindowRow {V window;std::set<std::size_t> scopes;std::vector<std::string> resolutions;
        V trace_bounds_ms,frame_decision,submission,experience,raw_trace_window;bool skipped_invalid=false;};
    std::map<std::int64_t,WindowRow> windows;
    std::map<std::size_t,std::string> source_by_scope;
    if(const auto* bindings=array(&comparisons.operation_bindings))for(const auto& binding:*bindings) {
        const auto index=int_at(binding,"scope_index");
        if(index&&*index>=0)source_by_scope[static_cast<std::size_t>(*index)]=first_string(binding,{"source_id"});
    }
    const auto add_window=[&](const V& row,const std::string& resolution) {
        if(!object(&row))return;
        const auto number=int_at(row,"row");if(!number)return;
        auto& entry=windows[*number];
        if(entry.window.null())entry.window=row;
        else if(entry.window.json()!=row.json())throw std::runtime_error("conflicting frozen window row identity");
        if(!resolution.empty())entry.resolutions.push_back(resolution);
    };
    if(const auto* resolutions=array(&scopes.external_frame_resolution))for(const auto& resolution:*resolutions)
        if(const auto* row=get(resolution,"observation")) {
            add_window(*row,first_string(resolution,{"status"}));
            if(const auto number=int_at(*row,"row")) {
                auto& entry=windows[*number];
                if(const auto* bounds=get(resolution,"trace_bounds_ms"))entry.trace_bounds_ms=*bounds;
                if(const auto* decision=get(resolution,"frame_decision"))entry.frame_decision=*decision;
                if(const auto* submission=get(resolution,"window_submission"))entry.submission=*submission;
                if(const auto* experience=get(resolution,"experience_impact"))entry.experience=*experience;
                if(const auto* preview=get(resolution,"raw_trace_window"))entry.raw_trace_window=*preview;
                entry.skipped_invalid|=truthy(get(resolution,"skipped_invalid"));
            }
        }
    for(std::size_t index=0;index<scopes.scopes.size();++index) {
        const auto& scope=scopes.scopes[index];
        if(scope.purpose.find("fence")==std::string::npos&&!has(scope.observation,"window"))continue;
        const auto* nested=get(scope.observation,"window");
        const auto* row=nested&&object(nested)?nested:&scope.observation;
        add_window(*row,{});
        if(const auto number=int_at(*row,"row"))windows[*number].scopes.insert(index);
    }
    if(windows.empty())return V::array();
    std::map<std::string,std::vector<const V*>> findings_by_scope;
    if(const auto* findings=array(&investigation.findings))for(const auto& finding:*findings)
        if(const auto* identity=get(finding,"scope_identity");identity&&object(identity))
            findings_by_scope[canonical_scope_identity(*identity).json()].push_back(&finding);
    const auto* contribution_rows=array(get(investigation.display_evidence,"fence_window_contributions"));
    A calculations;
    for(const auto& [row_number,window]:windows) {
        A details,observations,category_scope_refs;std::map<std::string,I> seen_findings;std::set<std::string> seen_frames;
        const V* planned_decision=get(window.window,"frame_decision");
        if(!planned_decision&&!window.frame_decision.null())planned_decision=&window.frame_decision;
        const bool long_window=planned_decision&&str(*planned_decision,"kind")=="long_frame";
        A expected_scopes,window_contributions;std::set<std::string> expected_scope_keys;
        struct FindingAggregate {std::string mechanism,title;std::set<std::string> members;
            std::map<std::string,std::int64_t> impacts;};
        std::map<std::string,FindingAggregate> grouped_findings;
        for(const auto index:window.scopes) {
            const auto& scope=scopes.scopes[index];const auto identity=scope_identity_value(scope);
            auto source=observation_source_id(scope.observation);
            const auto bound_source=source_by_scope.find(index);
            if(bound_source!=source_by_scope.end()) {
                if(!source.empty()&&!bound_source->second.empty()&&source!=bound_source->second)
                    throw std::runtime_error("window scope source differs from its verified binding");
                if(source.empty())source=bound_source->second; // Explicit legacy binding, never an index/path guess.
            }
            const auto observation=observation_id(scope.observation);
            const auto expected_key=source+"\x1f"+observation;
            if(expected_scope_keys.insert(expected_key).second)
                expected_scopes.emplace_back(O{{"source_id",source.empty()?V():V(source)},
                    {"observation_id",observation.empty()?V():V(observation)},
                    {"scope_identity",identity}});
            A links;
            for(const auto& link:scope.frame_links) {
                const auto key=source+"|"+std::to_string(scope.source_index)+"|"+std::to_string(link.tid)+"|"+
                    std::to_string(link.frame_identity)+"|"+std::to_string(link.start_ns)+"|"+
                    std::to_string(link.end_ns);
                if(!seen_frames.insert(key).second)continue;
                links.emplace_back(O{{"source_id",source.empty()?V():V(source)},
                    {"thread_id",link.tid},{"frame_identity",link.frame_identity},
                    {"start_ns",link.start_ns},{"end_ns",link.end_ns},{"role",link.role}});
            }
            const auto* measured=index<evidence.scopes.size()?evidence.scopes[index].get():nullptr;
            observations.emplace_back(O{{"source_id",source.empty()?V():V(source)},
                {"observation_id",observation.empty()?V():V(observation)},
                {"scope_identity",identity},{"thread_id",scope.tid},
                {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
                {"measurement_status",!measured?V("unavailable"):measured->unknown_ns?V("partial"):V("measured")},
                {"unknown_ns",measured?V(measured->unknown_ns):V()},{"frame_links",V(std::move(links))}});
            const auto found=findings_by_scope.find(identity.json());if(found==findings_by_scope.end())continue;
            for(const auto* finding:found->second) {
                const auto [detail_position,new_detail]=seen_findings.emplace(finding->json(),I(details.size()));
                if(new_detail)details.push_back(*finding);
                const I detail_index=detail_position->second;
                const auto eligibility=[&](const char* admission,V cause_ref=V()) {
                    if(source.empty()||observation.empty())return;
                    V binding=O{{"source_id",source},{"observation_id",observation},
                        {"scope_identity_id",grouping::window_scope_identity(identity)},
                        {"detail_index",detail_index},{"admission",admission}};
                    if(!cause_ref.null())binding["cause_ref"]=std::move(cause_ref);
                    category_scope_refs.push_back(std::move(binding));
                };
                // The existing selected-long-frame domain admits the saved
                // native causes; this adds refs, never a new decision.
                if(long_window)eligibility("selected_long_frame");
                const auto* primary=get(*finding,"primary_conclusion");
                if(!primary||str(*primary,"status")!="supported")continue;
                // A supported cause inside an ordinary short frame does not
                // establish the cause of the whole Fence observation gap.
                bool gap_scope=false;
                if(!long_window&&truthy(get(scope.observation,"endpoint_interval"))&&contribution_rows)
                    for(const auto& receipt:*contribution_rows) {
                        if(int_at(receipt,"row")!=row_number||str(receipt,"source_id")!=source||
                           str(receipt,"observation_id")!=observation||str(receipt,"coverage_status")!="complete")continue;
                        if(const auto* rows=array(get(receipt,"contributions")))for(const auto& row:*rows)
                            if(truthy(get(row,"supported"))&&int_at(row,"unclipped_impact_ns").value_or(0)>0&&
                               int_at(row,"frame_start_ns").value_or(-1)<int_at(row,"gap_end_ns").value_or(-1)&&
                               int_at(row,"frame_end_ns").value_or(-1)>int_at(row,"gap_start_ns").value_or(-1))gap_scope=true;
                    }
                if(!long_window&&!gap_scope)continue;
                if(!long_window) {
                    // A gap receipt supports this original primary only, not
                    // every independently true cause within a short frame.
                    const auto& primary_id=primary->at("id");
                    const auto* hypotheses=array(get(*finding,"hypotheses"));
                    std::optional<I> matched;bool conflict=false;
                    if(hypotheses&&!primary_id.null())for(std::size_t n=0;n<hypotheses->size();++n)
                        if((*hypotheses)[n].at("id").json()==primary_id.json()) {
                            if(matched){conflict=true;break;}matched=I(n);
                        }
                    if(matched&&!conflict)eligibility("supported_gap_primary",O{
                        {"field","hypotheses"},{"index",*matched},{"id",primary_id},
                        {"signature_key",(*hypotheses)[std::size_t(*matched)].at("signature_key")}});
                }
                const auto mechanism=first_string(*primary,{"mechanism"});
                const auto title=first_string(*primary,{"title","name","conclusion","mechanism"});
                const auto signature=exact_signature(*primary);
                const auto key=mechanism+"|"+(signature.empty()?title:signature);
                auto& aggregate=grouped_findings[key];aggregate.mechanism=mechanism;aggregate.title=title;
                const auto member=observation.empty()?identity.json():observation;
                aggregate.members.insert(member);
                if(const auto impact=int_at(*primary,"impact_duration_ns"))aggregate.impacts[member]=*impact;
                else if(const auto impact=int_at(*primary,"impact_ns"))aggregate.impacts[member]=*impact;
            }
        }
        if(contribution_rows)for(const auto& contribution:*contribution_rows)
            if(int_at(contribution,"row")==row_number)window_contributions.push_back(contribution);
        A findings;std::string conclusion;
        A resolution_statuses;for(const auto& resolution:window.resolutions)resolution_statuses.emplace_back(resolution);
        for(const auto& [key,aggregate]:grouped_findings) {
            (void)key;if(conclusion.empty()&&!aggregate.title.empty())conclusion=aggregate.title;
            V impact;
            if(!aggregate.members.empty()&&aggregate.impacts.size()==aggregate.members.size()) {
                std::int64_t sum=0;bool overflow=false;
                for(const auto& [id,value]:aggregate.impacts) {
                    (void)id;if(value>(std::numeric_limits<std::int64_t>::max)()-sum){overflow=true;break;}sum+=value;
                }
                if(!overflow)impact=V(sum);
            }
            findings.emplace_back(O{{"mechanism",aggregate.mechanism},{"conclusion",aggregate.title},
                {"affected_frames",static_cast<std::int64_t>(aggregate.members.size())},{"impact_ns",impact},
                {"impact_coverage",O{{"known",static_cast<std::int64_t>(aggregate.impacts.size())},
                    {"total",static_cast<std::int64_t>(aggregate.members.size())},
                    {"complete",aggregate.impacts.size()==aggregate.members.size()}}}});
        }
        const std::string status=!window.scopes.empty()?"analyzed":
            window.skipped_invalid?"skipped_invalid":
            std::any_of(window.resolutions.begin(),window.resolutions.end(),[](const auto& value) {
                return value.find("invalid")!=std::string::npos;
            })?"invalid_trace":
            std::any_of(window.resolutions.begin(),window.resolutions.end(),[](const auto& value) {
                return value.find("cancelled")!=std::string::npos;
            })?"cancelled":
            std::any_of(window.resolutions.begin(),window.resolutions.end(),[](const auto& value) {
                return value.find("outside_trace")!=std::string::npos||value.find("outside_bounds")!=std::string::npos;
            })?"outside_trace":
            std::any_of(window.resolutions.begin(),window.resolutions.end(),[](const auto& value) {
                return value=="fence_frame_not_found"||value=="thread_identity_missing_no_frame_candidate";
            })?"analyzed":"failed";
        if(conclusion.empty())conclusion=status=="failed"?"Trace 分析失败":
            status=="outside_trace"?"时间区间不在 Trace 内":status=="invalid_trace"?"输入区间无效":"原因待确认";
        const V* decision=get(window.window,"frame_decision");
        if(!decision&&!window.frame_decision.null())decision=&window.frame_decision;
        if(!decision)for(const auto index:window.scopes)
            if(!planned_frame_decision(scopes.scopes[index]).null()){decision=&planned_frame_decision(scopes.scopes[index]);break;}
        const V coverage_inputs=O{{"expected_scopes",V(expected_scopes)},
            {"receipts",V(window_contributions)}};
        auto explanation=calculate_window_explanation(&coverage_inputs,row_number);
        auto frame_decision=copy(decision);
        if(object(&frame_decision))frame_decision["explanation_coverage"]=explanation;
        if(object(&frame_decision)) {
            A analyzed_frames;I left=(std::numeric_limits<I>::max)(),right=0;
            if(const auto* frames=array(get(frame_decision,"candidate_frames")))for(const auto& frame:*frames) {
                const I tid=int_at(frame,"thread_id").value_or(-1),a=int_at(frame,"start_ns").value_or(-1),b=int_at(frame,"end_ns").value_or(-1);
                const bool measured=std::any_of(observations.begin(),observations.end(),[&](const V& observed) {
                    return str(observed,"measurement_status")!="unavailable"&&int_at(observed,"thread_id").value_or(-2)==tid&&
                        int_at(observed,"start_ns").value_or((std::numeric_limits<I>::max)())<=a&&int_at(observed,"end_ns").value_or(-1)>=b;
                });
                if(!measured||a<0||b<=a)continue;
                analyzed_frames.push_back(frame);left=std::min(left,a);right=std::max(right,b);
            }
            if(!analyzed_frames.empty())frame_decision["analysis_frame_range"]=O{
                {"start_ns",left},{"end_ns",right},{"frames",std::move(analyzed_frames)},
                {"basis","measured_application_frame_envelope"}};
        }
        const bool supported_window=!findings.empty();
        const bool short_observation=str(frame_decision,"kind")=="short_frames"&&object(&window.submission);
        if(short_observation) {
            // Submission observations describe application progress only.
            // They never become confirmed Fence causes or impact receipts.
            if(findings.empty())conclusion=first_string(window.submission,{"conclusion"});
            observations.emplace_back(O{{"title","RenderThread swapBuffers"},
                {"status","observed"},{"source","window_submission"},{"causal_claim",false},
                {"evidence",copy(get(window.submission,"renderthread_submission"))}});
        }
        A fence_markers;
        if(const auto* markers=array(get(window.window,"fence_markers")))fence_markers=*markers;
        if(fence_markers.empty()&&decision)
            if(const auto* markers=array(get(*decision,"fence_markers")))fence_markers=*markers;
        // The report projects the saved local progress classification. It is
        // not a proof of target-wide supply loss or actual buffer presentation.
        V content_primary;
        const bool progress_observed=short_observation&&(
            object(get(window.submission,"draw_sequence"))||object(get(window.submission,"submission_sequence"))||
            str(window.submission,"submission_classification")=="application_not_submitted");
        if(progress_observed&&!supported_window) {
            content_primary=O{{"source","window_observation"},{"mechanism","window_presentation"},
                {"status","supported"},{"summary",copy(get(window.submission,"conclusion"))},
                {"reason","所选应用帧及同进程逐帧 RenderThread 调用中的绘制／提交进度；不证明全部目标内容供给或真实送显"},
                {"conclusion_scope","observed_candidate_application_frames"},{"causal_claim",false}};
        }
        // A positive local submission observation is a display classification,
        // not a fabricated frame match, first cause or buffer presentation claim.
        const bool prior_submission_domain=short_observation&&progress_observed&&!supported_window&&
            (str(window.submission,"submission_classification")=="application_not_submitted"||
             str(window.submission,"submission_classification")=="application_not_drawn");
        const bool long_observation=str(frame_decision,"kind")=="long_frame";
        if(str(frame_decision,"kind")=="no_frame"||prior_submission_domain||long_observation) {
            const auto* context=get(frame_decision,"content_observation_context");
            const auto source_id=context?str(*context,"source_id"):std::string();
            const I pid=context?int_at(*context,"application_process_id").value_or(-1):-1;
            const I main=context?int_at(*context,"application_thread_id").value_or(-1):-1;
            const I start=context?int_at(*context,"start_ns").value_or(-1):-1;
            const I end=context?int_at(*context,"end_ns").value_or(-1):-1;
            A members;std::set<I> threads;I eligible_members=0;bool members_truncated=false;
            const bool context_known=!source_id.empty()&&source_id==str(window.window,"source_id")&&pid>0&&main>0&&end>start&&
                str(*context,"basis")=="native_selected_application_process";
            // Independent child submissions remain positive observations,
            // never proof that the selected application submitted nothing.
            if(context_known&&!prior_submission_domain)
                if(const auto* summaries=array(get(frame_decision,"content_submission_summaries")))for(const auto& summary:*summaries) {
                    const I tid=int_at(summary,"thread_id").value_or(-1);
                    if(tid<=0||tid==main||int_at(summary,"process_id").value_or(-1)!=pid||
                       int_at(summary,"start_ns").value_or(-1)!=start||int_at(summary,"end_ns").value_or(-1)!=end||
                       int_at(summary,"submitted_frame_count").value_or(0)<=0||str(summary,"status")!="supported"||
                       str(summary,"count_basis")!="unique_producer_submission_in_half_open_range")continue;
                    threads.insert(tid);++eligible_members;
                    if(members.size()>=80){members_truncated=true;continue;}
                    members.emplace_back(O{{"source_id",source_id},{"thread_id",tid},
                        {"thread_name",copy(get(summary,"thread_name"))},{"process_id",pid},
                        {"submitted_frame_count",copy(get(summary,"submitted_frame_count"))},
                        {"count_basis",copy(get(summary,"count_basis"))},{"path",copy(get(summary,"path"))}});
                }
            if(context_known&&prior_submission_domain)if(const auto* paths=array(get(frame_decision,"content_paths"))) {
                std::set<std::pair<I,I>> seen;
                for(const auto& path:*paths) {
                    const auto* producer=get(path,"producer");const auto* fence=get(path,"present_fence");
                    if(!producer||!fence)continue;
                    const I tid=int_at(*producer,"thread_id").value_or(-1),call=int_at(*producer,"source_call_index").value_or(-1);
                    const I a=int_at(*producer,"start_ns").value_or(-1),b=int_at(*producer,"end_ns").value_or(-1);
                    const auto kind=str(path,"path"),refkind=str(*producer,"refkind");
                    const auto* closed=get(*fence,"closed");
                    if(tid<=0||tid==main||call<0||a<0||b<=a||b>start||int_at(path,"process_id").value_or(-1)!=pid||
                       (kind!="surfaceview_blast"&&kind!="native_egl"&&kind!="renderthread_self_driven")||
                       str(path,"association")!="binder_queue_sequence_cycle_batch"||str(path,"submission_witness")!="consumer_acquired"||
                       int_at(path,"queue_id").value_or(-1)<0||int_at(path,"buffer_sequence").value_or(-1)<0||
                       str(*producer,"source_context")!="containing_native_source"||
                       (refkind!="thread_function_index"&&refkind!="sqlite_row_id")||
                       (!str(path,"source_id").empty()&&str(path,"source_id")!=source_id)||
                       (!str(*producer,"source_id").empty()&&str(*producer,"source_id")!=source_id)||
                       int_at(*fence,"start_ns").value_or(end)>=end||int_at(*fence,"end_ns").value_or(-1)<=start||
                       !closed||!std::holds_alternative<bool>(closed->data)||!std::get<bool>(closed->data)||
                       !seen.insert({tid,call}).second)continue;
                    threads.insert(tid);++eligible_members;
                    if(members.size()>=80){members_truncated=true;continue;}
                    members.emplace_back(O{{"source_id",source_id},{"thread_id",tid},{"process_id",pid},
                        {"thread_name",copy(get(path,"thread_name"))},{"path",kind},{"submitted_frame_count",I(0)},
                        {"linked_prior_submission_count",I(1)},{"submit_start_ns",a},{"submit_end_ns",b},
                        {"count_basis","unique_source_thread_producer_call_linked_to_in_window_fence_batch"},
                        {"queue_id",copy(get(path,"queue_id"))},{"buffer_sequence",copy(get(path,"buffer_sequence"))},
                        {"producer_ref",*producer},{"present_fence_ref",*fence}});
                }
            }
            if(!members.empty()) {
                std::string thread_name=threads.size()==1?str(members.front(),"thread_name"):std::string();
                if(thread_name.empty()&&threads.size()==1)thread_name="TID "+std::to_string(*threads.begin());
                const auto title=std::string("\u5e94\u7528\u5b50\u7ebf\u7a0b")+thread_name+(prior_submission_domain?
                    "\u7a97\u524d\u72ec\u7acb\u63d0\u4ea4 Buffer\uff08\u5173\u8054\u672c\u7a97 Fence \u6279\u6b21\uff09":"\u72ec\u7acb\u63d0\u4ea4 Buffer");
                const std::string reason=prior_submission_domain?
                    "\u540c\u4e00\u5e94\u7528\u5b50\u7ebf\u7a0b\u7684\u7a97\u524d\u63d0\u4ea4\u5df2\u901a\u8fc7 queue/sequence \u5173\u8054\u672c\u7a97 Fence \u5408\u6210\u6279\u6b21\uff1b\u7a97\u5185\u63d0\u4ea4\u8ba1\u6570\u4ecd\u4e3a0\uff0c\u9010 Buffer \u5448\u73b0\u4ecd\u672a\u786e\u8ba4":
                    "\u672c\u65f6\u95f4\u7a97\u5185\u5df2\u89c2\u5bdf\u5230\u6240\u9009\u5e94\u7528\u5b50\u7ebf\u7a0b\u7684\u72ec\u7acb Buffer \u63d0\u4ea4\uff1b\u672a\u5339\u914d Fence \u5173\u8054\u5e94\u7528\u5e27\uff0c\u9010 Buffer \u5448\u73b0\u4ecd\u672a\u786e\u8ba4";
                V independent=O{{"source","native_content_submission"},{"root_cause_id","content_submission_observed"},
                    {"mechanism","content_submission_observed"},{"status","supported"},{"summary",title},
                    {"reason",reason},
                    {"conclusion_scope",prior_submission_domain?"selected_application_prior_submission_linked_to_requested_fence_batch":
                        "selected_application_independent_submission_in_requested_window"},
                    {"source_id",source_id},{"start_ns",start},{"end_ns",end},{"members",std::move(members)},
                    {"member_budget",I(80)},{"eligible_member_count",eligible_members},{"members_truncated",members_truncated},
                    {"causal_claim",false},{"presentation_claim",false},{"visual_jank_disposition","unresolved"}};
                if(!long_observation&&content_primary.null()&&!supported_window) {
                    content_primary=std::move(independent);conclusion=title;
                } else observations.emplace_back(O{{"title",title},{"status","observed"},
                    {"source","native_content_submission"},{"evidence",std::move(independent)},
                    {"causal_claim",false},{"presentation_claim",false}});
            }
        }
        const auto belongs_to_long=[&](const V& detail) {
            const auto* selected=get(frame_decision,"representative");if(!object(selected))return false;
            const bool main=int_at(detail,"thread_id")==int_at(*selected,"thread_id")&&
                int_at(detail,"start_ns")==int_at(*selected,"start_ns")&&int_at(detail,"end_ns")==int_at(*selected,"end_ns");
            const auto* identity=get(detail,"scope_identity");const auto* observation=identity?get(*identity,"observation"):nullptr;
            const auto* parent=observation?get(*observation,"pipeline_parent_frame"):nullptr;
            return main||(parent&&parent->json()==selected->json());
        };
        if(long_observation) {
            const V* saved_selected_primary=nullptr;const auto* selected=get(frame_decision,"representative");
            for(const auto& detail:details) {
                if(!belongs_to_long(detail))continue;
                const auto* primary=get(detail,"primary_conclusion");if(!primary)continue;
                if(selected&&int_at(detail,"thread_id")==int_at(*selected,"thread_id")&&
                   int_at(detail,"start_ns")==int_at(*selected,"start_ns")&&int_at(detail,"end_ns")==int_at(*selected,"end_ns"))
                    saved_selected_primary=primary;
                if(str(*primary,"status")=="supported"){content_primary=*primary;break;}
            }
            if(content_primary.null()&&saved_selected_primary)content_primary=*saved_selected_primary;
            if(content_primary.null())content_primary=O{{"source","window_observation"},{"mechanism","unknown"},{"status","insufficient"},
                {"summary","原因待确认"},{"reason","所选长帧尚未确认具体原因"},
                {"conclusion_scope","selected_long_application_frame"},{"causal_claim",false},{"presentation_claim",false}};
            conclusion=first_string(content_primary,{"summary","title","name","conclusion","function"});
            if(conclusion.empty())conclusion="原因待确认";
            if(!has(content_primary,"summary"))content_primary["summary"]=conclusion;
        }
        if(long_observation&&object(get(frame_decision,"pipeline_selection"))) {
            const V* pipeline_primary=nullptr;I best_impact=-1;
            for(const auto& detail:details) {
                const auto* primary=get(detail,"primary_conclusion");
                if(!primary||str(*primary,"status")!="supported")continue;
                if(belongs_to_long(detail)) {
                    const I impact=int_at(*primary,"impact_duration_ns").value_or(-1);
                    if(!pipeline_primary||impact>best_impact){pipeline_primary=primary;best_impact=impact;}
                }
            }
            if(pipeline_primary) {
                content_primary=*pipeline_primary;
            }
            if(object(&content_primary)&&!has(content_primary,"summary"))content_primary["summary"]=
                first_string(content_primary,{"title","name","conclusion","function","mechanism"});
        }
        if(long_observation&&!content_primary.null()) {
            const auto selected_title=first_string(content_primary,{"summary","title","name","conclusion","function"});
            conclusion=selected_title.empty()?"原因待确认":selected_title;
        }
        if(str(frame_decision,"kind")=="no_frame"&&content_primary.null()&&!supported_window) {
            const auto resolved_platform=str(frame_decision,"frame_platform");
            const auto platform=resolved_platform.empty()?first_string(window.window,{"frame_platform","platform"}):resolved_platform;
            if(platform=="guest"||platform=="aosp"||platform=="android") {
                conclusion="未找到应用帧";
                content_primary=O{{"source","window_observation"},{"mechanism","window_presentation"},
                    {"status","insufficient"},{"summary",conclusion},
                    {"reason","未找到所选应用的doFrame绘制帧"},
                    {"conclusion_scope","selected_application_frame_search"},{"causal_claim",false},{"presentation_claim",false}};
            }
        }
        if(short_observation&&content_primary.null()&&!supported_window) {
            const auto* drawing=get(frame_decision,"application_drawing_observation");
            const auto* complete=drawing?get(*drawing,"complete"):nullptr;
            const I gap=drawing?int_at(*drawing,"max_gap_ns").value_or(-1):-1;
            const I threshold=drawing?int_at(*drawing,"threshold_ns").value_or(-1):-1;
            if(complete&&std::holds_alternative<bool>(complete->data)&&std::get<bool>(complete->data)&&
                    str(*drawing,"status")=="observed"&&threshold>0&&gap>threshold) {
                conclusion="应用长时间未绘制";
                content_primary=O{{"source","window_observation"},{"mechanism","window_presentation"},
                    {"status","supported"},{"summary",conclusion},{"reason","本窗口内应用绘制帧之间存在较长空白"},
                    {"reason_code","drawing_gap_observed"},
                    {"conclusion_scope","complete_source_main_frame_directory_interval_union"},
                    {"source_id",copy(get(*drawing,"source_id"))},{"thread_id",copy(get(*drawing,"thread_id"))},
                    {"start_ns",copy(get(*drawing,"max_gap_start_ns"))},{"end_ns",copy(get(*drawing,"max_gap_end_ns"))},
                    {"observation",*drawing},{"causal_claim",false},{"presentation_claim",false},
                    {"visual_jank_disposition","unresolved"}};
            }
        }
        // An explicit native unknown is authoritative too. Preserve it after
        // drawing-gap admission so report compatibility cannot infer no-swap
        // from an empty candidate-marker list with unlinked owned submissions.
        if(short_observation&&content_primary.null()&&!supported_window) {
            conclusion=first_string(window.submission,{"conclusion"});
            if(conclusion.empty())conclusion="候选帧提交状态待确认";
            const bool submitted=str(window.submission,"submission_classification")=="submitted";
            content_primary=O{{"source","window_observation"},{"mechanism","window_presentation"},
                {"status",submitted?"supported":"insufficient"},{"summary",conclusion},
                {"reason",submitted?"已观察到应用 Buffer 提交，但未关联到本窗口 Fence，按窗口口径判定应用未送显":"本窗口的候选帧提交关联尚未确认"},
                {"submission_classification",copy(get(window.submission,"submission_classification"))},
                {"conclusion_scope","observed_candidate_application_frames"},{"causal_claim",false},{"presentation_claim",false}};
        }
        calculations.emplace_back(O{{"row",row_number},{"window",window.window},{"status",status},
            {"conclusion",conclusion},{"frame_count",static_cast<std::int64_t>(seen_frames.size())},
            {"frame_decision",std::move(frame_decision)},{"explanation_coverage",std::move(explanation)},
            {"details",V(std::move(details))},{"findings",V(std::move(findings))},
            {"category_scope_refs",V(std::move(category_scope_refs))},
            {"observations",V(std::move(observations))},{"fence_markers",V(std::move(fence_markers))},
            {"resolution_statuses",V(std::move(resolution_statuses))},
            {"_native_explanation_coverage_inputs",coverage_inputs}});
        if(!content_primary.null()) {
            grouping::project_cause_display(content_primary);
            calculations.back()["native_window_conclusion"]=std::move(content_primary);
        }
        if(!window.experience.null())calculations.back()["experience_impact"]=window.experience;
        if(!window.raw_trace_window.null())calculations.back()["raw_trace_window"]=window.raw_trace_window;
        if(const auto* supplements=array(get(investigation.analysis_fields,"window_pre_frame_analyses")))
            for(const auto& supplement:*supplements)if(int_at(supplement,"row")==row_number) {
                if(expected_scopes.empty()||str(expected_scopes.front(),"source_id")!=str(supplement,"source_id"))
                    throw std::runtime_error("pre-frame supplement differs from verified window source");
                const auto* analysis=get(supplement,"analysis");if(!analysis)continue;
                calculations.back()["pre_frame_analysis"]=*analysis;
                if(const auto* explanations=get(*analysis,"explanations"))calculations.back()["explanations"]=*explanations;
            }
        if(!window.trace_bounds_ms.null())calculations.back()["trace_bounds_ms"]=window.trace_bounds_ms;
        if(!scopes.presentation_ledgers.null()) {
            // M2 diagnose-only facts: one ledger per source+window, projected by
            // window row identity. Earlier windows keep their own ledger.
            if(const auto* ledgers=std::get_if<A>(&scopes.presentation_ledgers.data))
                for(const auto& ledger:*ledgers) {
                    const auto* ledger_window=get(ledger,"window");
                    const auto ledger_row=ledger_window?int_at(*ledger_window,"row"):std::nullopt;
                    if(!ledger_row||*ledger_row!=row_number)continue;
                    A current;
                    if(const auto* existing=std::get_if<A>(&calculations.back().at("presentation_ledgers").data))
                        current=*existing;
                    current.push_back(ledger);
                    calculations.back()["presentation_ledgers"]=V(std::move(current));
                }
        }
        if(window.skipped_invalid)calculations.back()["skipped_invalid"]=true;
        if(short_observation) {
            for(const auto* key:{"renderthread_submission","submission_sequence","draw_sequence",
                    "candidate_submission_sequence","candidate_draw_sequence","candidate_submission_classification","supply_gaps"})
                calculations.back()[key]=copy(get(window.submission,key));
            calculations.back()["diagnostic_reason"]=!supported_window?
                copy(get(window.submission,"diagnostic_reason")):V("supported_cause");
        }
    }
    return V(std::move(calculations));
}
bool checkpoint_pool_field(const std::string& field) {
    static const std::set<std::string> fields={"functions","nodes","edges","states","events","records","slices"};
    return fields.count(field)!=0;
}
std::optional<std::int64_t> checkpoint_codec_integer(const V& value) {
    if(const auto* integer_value=std::get_if<std::int64_t>(&value.data))return *integer_value;
    return std::nullopt;
}
V decode_checkpoint_evidence(const V& checkpoint) {
    const auto* receipt=get(checkpoint,"receipt");
    if(!receipt||!object(receipt))throw std::invalid_argument("derived checkpoint omits its receipt object");
    const auto* codec=get(checkpoint,"receipt_codec");
    if(!codec)return *receipt;
    if(str(*codec,"version")!="checkpoint-evidence/1")
        throw std::invalid_argument("derived checkpoint uses an unsupported evidence codec");
    const auto* paths=array(get(*codec,"paths"));const auto* pool=array(get(*codec,"pool"));
    if(!paths||!pool)throw std::invalid_argument("derived checkpoint evidence table is malformed");
    for(const auto& value:*pool)if(!object(&value))
        throw std::invalid_argument("derived checkpoint evidence pool contains a non-object");
    V decoded=*receipt;std::set<std::string> seen_paths;
    for(const auto& path_value:*paths) {
        const auto* path=array(&path_value);
        if(!path||path->empty()||!seen_paths.insert(path_value.json()).second)
            throw std::invalid_argument("derived checkpoint evidence path is invalid or duplicated");
        V* node=&decoded;
        for(std::size_t index=0;index<path->size();++index) {
            const auto& step=(*path)[index];const bool final=index+1==path->size();
            if(const auto* key=std::get_if<std::string>(&step.data)) {
                if(final&&(!checkpoint_pool_field(*key)||!object(node)))
                    throw std::invalid_argument("derived checkpoint evidence path is outside pooled fields");
                auto* fields=std::get_if<O>(&node->data);
                if(!fields)throw std::invalid_argument("derived checkpoint evidence path does not resolve");
                const auto found=fields->find(*key);
                if(found==fields->end())
                    throw std::invalid_argument("derived checkpoint evidence path does not resolve");
                node=&found->second;
            } else {
                const auto offset=checkpoint_codec_integer(step);auto* rows=std::get_if<A>(&node->data);
                if(!offset||*offset<0||!rows||static_cast<std::size_t>(*offset)>=rows->size()||final)
                    throw std::invalid_argument("derived checkpoint evidence path has an invalid index");
                node=&(*rows)[static_cast<std::size_t>(*offset)];
            }
        }
        auto* encoded=std::get_if<A>(&node->data);
        if(!encoded)throw std::invalid_argument("derived checkpoint encoded evidence is not an array");
        A expanded;expanded.reserve(encoded->size());
        for(const auto& reference:*encoded) {
            const auto* pair=array(&reference);
            if(!pair||pair->size()!=2)throw std::invalid_argument("derived checkpoint evidence reference is malformed");
            const auto tag=checkpoint_codec_integer((*pair)[0]);
            if(!tag)throw std::invalid_argument("derived checkpoint evidence reference tag is invalid");
            if(*tag==0)expanded.push_back((*pair)[1]);
            else if(*tag==1) {
                const auto index=checkpoint_codec_integer((*pair)[1]);
                if(!index||*index<0||static_cast<std::size_t>(*index)>=pool->size())
                    throw std::invalid_argument("derived checkpoint evidence pool index is out of range");
                expanded.push_back((*pool)[static_cast<std::size_t>(*index)]);
            } else throw std::invalid_argument("derived checkpoint evidence reference tag is unsupported");
        }
        *node=V(std::move(expanded));
    }
    return decoded;
}
V legacy_case_checkpoint_unit(const V& reference,const V& frozen_input,
        const std::map<std::string,std::string>& manifest_sources,
        const std::map<std::string,std::size_t>& manifest_source_order) {
    const auto expected_fingerprint=first_string(frozen_input,{"analysis_fingerprint"});
    if(str(reference,"codec")!="case-checkpoint-receipt/1"||expected_fingerprint.empty()||
       first_string(reference,{"analysis_fingerprint"})!=expected_fingerprint||
       str(frozen_input,"kind")!="trace")
        throw std::invalid_argument("derived checkpoint reference codec, kind, or fingerprint is invalid");
    const auto checkpoint=read_verified_receipt(reference);
    if(str(checkpoint,"schema")!="case-checkpoint/1"||
       first_string(checkpoint,{"fingerprint"})!=expected_fingerprint)
        throw std::invalid_argument("verified derived checkpoint identity differs from frozen input");
    const auto batch_id=first_string(checkpoint,{"batch_id"});
    if(batch_id.empty())throw std::invalid_argument("derived checkpoint omits its batch identity");
    const auto decoded=decode_checkpoint_evidence(checkpoint);
    const auto* facts=get(decoded,"facts");const auto* evidence=get(decoded,"evidence");
    const auto* investigation=get(decoded,"investigation");
    const auto legacy_investigation_copy=[](const V* value)->V {
        return value?copy_without_unit_render_metadata(*value):V();
    };
    if(!facts||!object(facts)||!evidence||!object(evidence)||!investigation||!object(investigation))
        throw std::invalid_argument("decoded derived checkpoint omits facts, evidence, or investigation");
    const auto* source_rows=array(get(*facts,"sources"));
    if(!source_rows||source_rows->empty())throw std::invalid_argument("derived checkpoint has no source identities");
    A source_identities;std::set<std::string> source_ids;std::map<std::string,std::string> source_sides;
    std::size_t prior_order=0;bool first=true;
    for(const auto& source:*source_rows) {
        const auto identity=source_identity(source);const auto id=first_string(identity,{"source_id"});
        const auto expected=manifest_sources.find(id);const auto order=manifest_source_order.find(id);
        if(id.empty()||first_string(identity,{"sha256"}).empty()||first_string(identity,{"side"}).empty()||
           expected==manifest_sources.end()||order==manifest_source_order.end()||
           expected->second!=identity.json()||!source_ids.insert(id).second||(!first&&order->second<=prior_order))
            throw std::invalid_argument("derived checkpoint source lineage or manifest order is invalid");
        first=false;prior_order=order->second;source_sides.emplace(id,first_string(identity,{"side"}));
        source_identities.push_back(identity);
    }
    const auto* observations=array(get(*facts,"observations"));A target_ids,scope_views;
    std::set<std::string> target_seen;std::int64_t target_count=0;
    if(observations)for(const auto& observation:*observations) {
        const auto id=first_string(observation,{"observation_id"});
        const auto kind=first_string(observation,{"metric_kind","kind"});
        const auto side=first_string(observation,{"side","population_side"});
        if(id.empty())continue;
        const auto source=first_string(observation,{"source_id","trace_id"});
        const auto lineage=source_sides.find(source);
        if(source.empty()||lineage==source_sides.end()||side.empty()||lineage->second!=side)
            throw std::invalid_argument("derived checkpoint observation is outside its source lineage");
        if(side=="target"&&kind=="jank"&&target_seen.insert(id).second) {
            target_ids.emplace_back(id);++target_count;
        }
        scope_views.emplace_back(O{{"observation_id",id},{"source_id",copy(get(observation,"source_id"))},
            {"side",side.empty()?V():V(side)},{"metric_kind",kind.empty()?V():V(kind)},
            {"analysis_depth",copy(get(observation,"analysis_depth"))},
            {"measurement_status","unavailable"},{"legacy_source","case-checkpoint/1"}});
    }
    const auto* population_saved=get(*evidence,"population_discovery");
    V population=population_saved&&object(population_saved)?*population_saved:
        V(O{{"schema","population-discovery/1"},{"status","legacy_partial"},
            {"target_population",target_count},{"candidates",A{}},
            {"investigate_observation_ids",A{}},{"deferred_observation_ids",A{}},
            {"investigation_frames",0},{"deferred_frames",0},{"coverage_ratio",0.0}});
    auto representative=copy(get(*evidence,"representative_plan"));
    if(!object(&representative))representative=V(O{{"schema","representative-selection/1"},
        {"status","legacy_partial"},{"groups",A{}},{"representative_observation_ids",A{}}});
    auto deep=copy(get(*evidence,"deep_investigation_plan"));
    if(!object(&deep))deep=V(O{{"schema","deep-investigation-plan/1"},{"status","legacy_partial"}});
    A unexplained=target_ids;
    V validation=O{{"schema","hypothesis-validation/1"},{"status","legacy_partial"},
        {"hypotheses",A{}},{"matrix",A{}},{"normal_control_matrix",A{}},
        {"target_jank_frames",target_count},{"explained_target_frames",0},
        {"unexplained_target_observation_ids",V(std::move(unexplained))},
        {"coverage_ratio",0.0},{"signature_catalogue_complete",false}};
    V impact=O{{"schema","impact-attribution/2"},{"status","legacy_partial"},
        {"problems",A{}},{"target_jank_frames",target_count},{"explained_union_frames",0},
        {"unexplained_frames",target_count},{"unexplained_target_observation_ids",V(target_ids)},
        {"overlap_frames",0},{"accounting_complete",true},{"primary_assignment",A{}}};
    V coverage=O{{"target_jank_frames",target_count},{"explained_target_frames",0},
        {"unexplained_target_frames",target_count},{"known_scope_frames",0},
        {"query_gaps",true},{"comparison_gaps",false},{"ratio",0.0},{"status","partial"}};
    auto old_frames=copy(get(decoded,"operation_frames"));
    if(!object(&old_frames)) {
        A rows;
        if(const auto* saved_rows=array(&old_frames))rows=*saved_rows;
        old_frames=V(O{{"schema","operation-frame-observations/1"},{"rows",V(std::move(rows))},
            {"coverage",A{}},{"alignment",A{}},{"behavior_findings",A{}},{"omitted",0},
            {"unscoped",0},{"display_sampling","none_all_observations"}});
    }
    const auto* old_frame_rows=array(get(old_frames,"rows"));
    V inventory=O{{"schema","operation-frame-inventory/1"},{"operations",A{}},
        {"unassigned_frame_observations",A{}},{"operation_frame_observations",old_frames},
        {"operation_count",0},{"frame_count",static_cast<std::int64_t>(old_frame_rows?old_frame_rows->size():0)},
        {"assigned_frames",0},{"unassigned_frames",0},{"normal_frames",0},{"anomaly_frames",0},{"unknown_frames",0}};
    V payload=O{{"schema","native-analysis-unit-population-receipt/1"},
        {"population_discovery",std::move(population)},{"representative_plan",std::move(representative)},
        {"deep_investigation_plan",std::move(deep)},{"hypothesis_validation",std::move(validation)},
        {"impact_attribution",std::move(impact)},
        {"pattern_impact_attribution",O{{"schema","cross-frame-pattern-impact/1"},
            {"status","legacy_partial"},{"patterns",A{}},{"target_jank_frames",target_count},
            {"covered_union_frames",0},{"uncovered_frames",target_count},{"coverage_ratio",0.0}}},
        {"groups",A{}},{"formal_groups",A{}},{"scope_views",V(std::move(scope_views))},
        {"coverage",std::move(coverage)},
        {"grouping_coverage",O{{"target_jank_frames",target_count},{"grouped_frames",0},
            {"unexplained_frames",target_count},{"unexplained_observation_ids",V(target_ids)},
            {"accounting_complete",true}}},
        {"operation_frame_inventory",std::move(inventory)},{"operation_comparisons",A{}},
        {"operation_frame_observations",std::move(old_frames)},
        {"cross_frame_patterns",copy(get(decoded,"cross_frame_patterns"))},
        {"history_reviews",copy(get(decoded,"history_reviews"))},
        {"target_observation_ids",V(std::move(target_ids))},{"target_observation_durations",A{}},
        {"query_request_ledger",A{}},{"analysis_status","partial"},{"complete",false},{"legacy_checkpoint",true}};
    const auto* manifest=get(frozen_input,"manifest");
    if(!manifest||!object(manifest))throw std::invalid_argument("derived checkpoint requires a frozen manifest");
    V receipt=O{{"schema","native-analysis-unit-receipt/1"},{"unit_identity",batch_id},
        {"analysis_fingerprint",expected_fingerprint},{"kind","trace"},
        {"run_id",copy(get(*manifest,"run_id"))},{"configuration",copy(get(*manifest,"config"))},
        {"source_identities",V(source_identities)},{"budget_receipt",V::object()},
        {"payload",std::move(payload)}};
    V analysis=O{{"schema","perfsage-vnext-analysis/1"},{"status","partial"},
        {"run_id",copy(get(*manifest,"run_id"))},{"analysis_fingerprint",expected_fingerprint},
        {"sources",V(*source_rows)},{"metrics",copy(get(*facts,"metrics"))},
        {"findings",legacy_investigation_copy(get(*investigation,"findings"))},{"decisions",legacy_investigation_copy(get(*investigation,"decisions"))},
        {"optimizations",legacy_investigation_copy(get(*investigation,"optimizations"))},
        {"comparison_contract",copy(get(*facts,"contract"))},{"ledgers",V::object()},
        {"legacy_checkpoint",true}};
    for(const auto* field:{"sources","metrics","findings","decisions","optimizations"})
        if(!array(get(analysis,field)))analysis[field]=V::array();
    return V(O{{"receipt",std::move(receipt)},{"analysis",std::move(analysis)}});
}
V compose_business_result(const ReductionAnalyses& analyses,V& reduction,const V& frozen_input,
        const ControlView& control,ReductionFindings* finding_rows=nullptr) {
    const auto phase=[&](const char* name){
        check_cancelled(control);
        if(control.progress)control.progress->enter(name);
    };
    if(analyses.empty()) {
        V result=O{};
        const auto* manifest=get(frozen_input,"manifest");
        result["schema"]="perfsage-vnext-analysis/1";
        result["status"]=str(reduction,"status").empty()?V("failed"):copy(get(reduction,"status"));
        result["run_id"]=manifest?copy(get(*manifest,"run_id")):V();
        result["analysis_fingerprint"]=copy(get(frozen_input,"analysis_fingerprint"));
        result["analysis_mode"]="single_dataset";
        if(manifest&&str(frozen_input,"kind")=="trace")if(const auto* sources=array(get(*manifest,"sources")))
            for(const auto& source:*sources)if(first_string(source,{"side","role"})=="baseline")result["analysis_mode"]="comparison";
        result["sources"]=V::array();
        if(const auto* excluded=array(get(frozen_input,"excluded_sources")))result["sources"]=V(*excluded);
        result["source_failures"]=copy(get(frozen_input,"excluded_sources"));
        result["metrics"]=manifest?copy(get(*manifest,"metrics")):V::array();
        result["metric_associations"]=V::array();result["findings"]=V::array();
        result["decisions"]=V::array();result["optimizations"]=V::array();
        result["comparison_contract"]=V::object();result["ledgers"]=V::object();
        result["failure_reason"]="no_valid_analysis_units";
        for(const auto* field:{"population_discovery","representative_plan","deep_investigation_plan",
                "hypothesis_validation","impact_attribution","pattern_impact_attribution","groups",
                "formal_groups","scope_views","coverage","grouping_coverage","operation_frame_inventory",
                "operation_comparisons","cross_frame_patterns","operation_frame_observations",
                "operation_execution_comparisons","history_reviews"})
            if(auto* value=get(reduction,field))result[field]=std::move(*value);
        if(!has(result,"groups"))result["groups"]=V::array();
        if(!has(result,"formal_groups"))result["formal_groups"]=V::array();
        if(!has(result,"scope_views"))result["scope_views"]=V::array();
        if(!has(result,"coverage"))result["coverage"]=V::object();
        if(!has(result,"hypothesis_validation"))result["hypothesis_validation"]=V::object();
        if(!has(result,"impact_attribution"))result["impact_attribution"]=V::object();
        if(!has(result,"grouping_coverage"))result["grouping_coverage"]=V::object();
        const auto kind=str(frozen_input,"kind");
        if(kind=="fence-gap") {
            A windows;
            if(manifest)if(const auto* rows=array(get(*manifest,"window_rows")))for(const auto& window:*rows) {
                const auto row=int_at(window,"row");if(!row)continue;
                windows.emplace_back(O{{"row",*row},{"window",window},{"status","failed"},
                    {"conclusion","Trace 分析失败"},{"error","no_valid_analysis_units"},
                    {"frame_count",0},{"details",A{}},{"findings",A{}},{"observations",A{}},
                    {"fence_markers",A{}},{"explanation_coverage",O{{"status","insufficient"},
                        {"reason","no_valid_analysis_units"},{"total_ns",V()},{"explained_ns",V()},
                        {"unexplained_ns",V()},{"ratio",V()}}}});
            }
            result["window_calculations"]=V(std::move(windows));
            project_window_execution(result);
        } else if(kind=="startup") {
            result["execution_status"]=copy(get(result,"status"));
            const auto* excluded=array(get(frozen_input,"excluded_sources"));
            const auto* windows=manifest?get(*manifest,"window_rows"):nullptr;
            const auto startup_windows=project_startup_windows(windows,V::array(),
                excluded?V(*excluded):V::array(),V::array());
            result["startup_calculations"]=O{{"schema","native-startup-calculations/1"},
                {"status","FAIL"},{"startups",A{}},{"applications",A{}},{"stage_statistics",A{}},
                {"windows",startup_windows},
                {"findings",A{}},{"errors",excluded?V(*excluded):V::array()},
                {"execution_summary",O{{"startup_count",0},{"finding_count",0},{"cache_hits",0},
                    {"cache_hits_status","unavailable"}}}};
        }
        return V(std::move(result));
    }
    V result;
    phase("business_inventory");
    {const auto first=analyses.read(0);result=matching_legacy_analysis(*first);}
    if(!object(&result))throw std::invalid_argument("unit business analysis must be an object");
    const auto consume_findings=[&](V& shard,bool deduplicate) {
        if(!finding_rows)return;
        auto* value=get(shard,"findings");auto* rows=value?std::get_if<A>(&value->data):nullptr;
        if(!rows)return;
        if(&shard!=&result) {
            if(!has(result,"findings"))result["findings"]=A{};
            if(!std::holds_alternative<A>(result.at("findings").data))
                throw std::invalid_argument("unit business field is not an array: findings");
        }
        A projected;
        for(auto& finding:*rows) {
            check_cancelled(control);
            if(finding_rows->append(finding,deduplicate)) {
                auto view=grouping::business_finding_projection(finding);
                const auto* original=array(get(finding,"hypotheses"));
                auto& hypotheses=view["hypotheses"].items();
                if(original)for(std::size_t i=0;i<original->size();++i)
                    hypotheses.at(i)["_reduction_history_identity"]=history_candidate_identity((*original)[i],finding);
                projected.push_back(std::move(view));
            }
            finding=V();
        }
        if(&shard==&result)*value=std::move(projected);
        else {
            auto& destination=result["findings"].items();
            for(auto& finding:projected)destination.push_back(std::move(finding));
            *value=A{};
        }
    };
    consume_findings(result,false);
    // Inventory counts are additive only across distinct source identities.
    // Do not leave the first shard's totals in a multi-execution report.
    std::map<std::string,V> source_frames;std::set<std::string> inventory_applications;
    bool inventory_complete=true;
    for(const auto* analysis:analyses.select({"frame_inventory"})) {
        const auto* original=get(*analysis,"frame_inventory");
        const auto projected=original?copy_without_unit_render_metadata(*original):V();
        const auto* inventory=&projected;
        const auto* contributions=inventory?array(get(*inventory,"source_counts")):nullptr;
        if(!contributions){inventory_complete=false;continue;}
        if(const auto* names=array(get(*inventory,"applications")))for(const auto& name:*names)
            inventory_applications.insert(string(&name));
        for(const auto& contribution:*contributions) {
            const auto id=str(contribution,"source_id");
            if(id.empty())throw std::invalid_argument("frame inventory contribution has no source identity");
            const auto [found,inserted]=source_frames.emplace(id,contribution);
            if(!inserted&&found->second.json()!=contribution.json())
                throw std::runtime_error("conflicting frame inventory for one source");
            if(const auto* names=array(get(contribution,"applications")))for(const auto& name:*names)
                inventory_applications.insert(string(&name));
        }
    }
    if(inventory_complete) {
        V inventory=O{{"application_count",static_cast<std::int64_t>(inventory_applications.size())}};
        for(const auto* field:{"frame_count","unmeasured_frame_count","measured_normal_frame_count","observed_anomaly_frame_count"}) {
            std::int64_t total=0;
            for(const auto& [id,row]:source_frames) {
                (void)id;const auto value=int_at(row,field);
                if(!value||*value<0||*value>(std::numeric_limits<std::int64_t>::max)()-total)
                    throw std::invalid_argument("invalid frame inventory contribution");
                total+=*value;
            }
            inventory[field]=total;
        }
        A contributions;for(const auto& [id,row]:source_frames){(void)id;contributions.push_back(row);}
        detail::RecordArrayMergeIndex present_fence_index;
        for(const auto* analysis:analyses.select({"frame_inventory"}))if(const auto* original=get(*analysis,"frame_inventory")) {
            const auto projected=copy_without_unit_render_metadata(*original);
            merge_record_array(inventory,projected,"present_fences",&present_fence_index);
        }
        A application_names;for(const auto& name:inventory_applications)application_names.emplace_back(name);
        inventory["applications"]=std::move(application_names);
        inventory["source_counts"]=std::move(contributions);result["frame_inventory"]=std::move(inventory);
    }
    // These six arrays only append in this loop. Drop all indexes before the
    // later global projections can replace or reorder any destination field.
    {
    phase("business_row_merge");
    std::map<std::string,detail::RecordArrayMergeIndex> record_indexes;
    for(std::size_t i=1;i<analyses.size();++i) {
        V analysis;
        {const auto input=analyses.read(i);analysis=matching_legacy_analysis(*input,true);}
        if(!object(&analysis))throw std::invalid_argument("unit business analysis must be an object");
        for(const auto* field:{"sources","metrics","metric_associations","findings","decisions","optimizations"}) {
            if(finding_rows&&std::string_view(field)=="findings")consume_findings(analysis,true);
            else merge_record_array<true>(result,analysis,field,&record_indexes[field]);
        }
        // Batch reports may add producer-specific business fields. Preserve
        // their exact rows while keeping aggregation identities explicit.
        for(const auto& [field,value]:std::get<O>(analysis.data)) {
            if(field=="sources"||field=="metrics"||field=="metric_associations"||field=="findings"||
               field=="decisions"||field=="optimizations")continue;
            if(composed_elsewhere_field(field))continue;
            const auto* existing=get(result,field);
            if(!existing)result[field]=value;
            else if(auto* left=std::get_if<A>(&get(result,field)->data);left&&std::get_if<A>(&value.data)) {
                // This field only appends until all unit contributions have
                // been consumed. Reuse row ordinals, with no accumulated-array
                // copies or rebuild of the prior units' seen set.
                record_indexes[field].append(*left,std::get<A>(value.data));
            } else if(!detail::canonical_value_equal(*existing,value)) {
                if(std::get_if<O>(&existing->data)&&std::get_if<O>(&value.data)) {
                    // Distinct per-unit dictionaries cannot be collapsed by
                    // choosing one shard. Keep the original unit payloads in
                    // an explicit contribution field for the owning reducer.
                    if(!has(result,"unit_business_contributions"))result["unit_business_contributions"]=V::array();
                    auto* contributions=std::get_if<A>(&get(result,"unit_business_contributions")->data);
                    contributions->emplace_back(O{{"field",field},{"unit_index",static_cast<std::int64_t>(i)},
                        {"value",value}});
                }
            }
        }
    }
    }
    for(const auto* field:{"population_discovery","representative_plan","deep_investigation_plan",
            "hypothesis_validation","impact_attribution","pattern_impact_attribution","groups",
            "formal_groups","scope_views","coverage","grouping_coverage","operation_frame_inventory",
            "operation_comparisons","cross_frame_patterns","operation_frame_observations",
            "operation_execution_comparisons","history_reviews"})
        if(auto* value=get(reduction,field))result[field]=std::move(*value);
    if(const auto* status=get(reduction,"status")) {
        const auto value=string(status);
        if(value=="partial"||value=="failed"||value=="cancelled")result["status"]=value;
    }
    if(const auto* manifest=get(frozen_input,"manifest")) {
        if(const auto* run_id=get(*manifest,"run_id"))result["run_id"]=*run_id;
        if(str(frozen_input,"kind")=="trace") {
            result["schema"]="perfsage-vnext-analysis/1";
            const auto* manifest_sources=array(get(*manifest,"sources"));
            const bool baseline=manifest_sources&&std::any_of(manifest_sources->begin(),manifest_sources->end(),
                [](const V& source){return first_string(source,{"side","role"})=="baseline";});
            result["analysis_mode"]=baseline?V("comparison"):V("single_dataset");
        }
        if(const auto* excluded=array(get(frozen_input,"excluded_sources"))) {
            if(!excluded->empty()) {
                result["source_failures"]=V(*excluded);
                if(!has(result,"sources"))result["sources"]=V::array();
                auto* sources=std::get_if<A>(&get(result,"sources")->data);
                if(!sources)throw std::invalid_argument("unit business sources must be an array");
                std::set<std::string> known;
                for(const auto& row:*sources)known.insert(first_string(row,{"source_id","id"}));
                for(const auto& row:*excluded) {
                    const auto id=first_string(row,{"source_id","id"});
                    if(!id.empty()&&!known.count(id)){sources->push_back(row);known.insert(id);}
                }
                if(const auto* rows=array(get(*manifest,"sources"))) {
                    std::map<std::string,std::size_t> order;
                    for(std::size_t i=0;i<rows->size();++i)order[first_string((*rows)[i],{"source_id","id"})]=i;
                    const auto rank=[&order](const V& row) {
                        const auto found=order.find(first_string(row,{"source_id","id"}));
                        return found==order.end()?(std::numeric_limits<std::size_t>::max)():found->second;
                    };
                    std::stable_sort(sources->begin(),sources->end(),[&](const V& left,const V& right) {
                        return rank(left)<rank(right);
                    });
                }
            }
        }
    }
    if(const auto* fingerprint=get(frozen_input,"analysis_fingerprint"))result["analysis_fingerprint"]=*fingerprint;
    if(const auto* generation=get(frozen_input,"continuation_request"))
        if(const auto* value=get(*generation,"generation"))result["analysis_generation"]=*value;
    if(const auto* status=get(reduction,"status"))result["status"]=*status;
    if(str(frozen_input,"kind")=="trace") {
        const auto* manifest=get(frozen_input,"manifest");
        if(!manifest)throw std::invalid_argument("trace business result requires its frozen manifest");
        phase("business_contracts");
        merge_unit_frame_contracts(result,analyses);
        merge_fragment_inventories(result,analyses);
        phase("business_statistics");
        if(finding_rows)project_business_result(result,*manifest,*finding_rows);
        else project_business_result(result,*manifest);
        phase("business_pairing");
        project_frame_pairing_catalogue(result,*manifest);
        phase("business_grouping");
        if(finding_rows)grouping::project_business_groups_projected(result,manifest->at("config"),*finding_rows);
        else grouping::project_business_groups(result,manifest->at("config"));
        phase("business_history");
        project_group_history(result,*manifest,finding_rows!=nullptr);
        if(const auto* status=get(reduction,"status")) {
            const auto value=string(status);
            // Reduction completeness describes evidence/validation coverage.
            // An unexplained observation must not change completed execution
            // into a failed/partial task. Actual source failures were assessed
            // above; terminal execution errors still take precedence.
            if(value=="failed"||value=="cancelled")result["status"]=*status;
        }
    } else if(str(frozen_input,"kind")=="fence-gap") {
        std::map<std::int64_t,V> merged_windows;
        const auto append_unique=[](V& destination,const V& source,const char* field) {
            if(!has(destination,field))destination[field]=A{};
            auto* current=std::get_if<A>(&get(destination,field)->data);
            const auto* incoming=array(get(source,field));if(!current||!incoming)return;
            std::set<std::string> seen;for(const auto& row:*current)seen.insert(row.json());
            for(const auto& row:*incoming)if(seen.insert(row.json()).second)current->push_back(row);
        };
        for(const auto* analysis:analyses.select({"window_calculations"})) {
            const auto* original=get(*analysis,"window_calculations");
            const auto projected=original?copy_without_unit_render_metadata(*original):V();
            if(const auto* rows=array(&projected))for(const auto& calculation:*rows) {
                const auto row=int_at(calculation,"row");const auto* window=get(calculation,"window");
                if(!row||!window||!object(window))throw std::invalid_argument("native window calculation has no frozen row identity");
                auto found=merged_windows.find(*row);
                if(found==merged_windows.end())merged_windows.emplace(*row,calculation);
                else {
                    if(!same_json(get(found->second,"window"),window))
                        throw std::runtime_error("conflicting native window inputs across units");
                    const auto old_status=str(found->second,"status"),new_status=str(calculation,"status");
                    for(const auto* field:{"details","findings","observations","fence_markers","resolution_statuses","category_scope_refs"})
                        append_unique(found->second,calculation,field);
                    if(old_status!="analyzed"&&new_status=="analyzed") {
                        found->second["status"]="analyzed";
                        found->second["conclusion"]=copy(get(calculation,"conclusion"));
                    }
                    if(const auto* incoming=get(calculation,"_native_explanation_coverage_inputs")) {
                        if(!has(found->second,"_native_explanation_coverage_inputs"))
                            found->second["_native_explanation_coverage_inputs"]=*incoming;
                        else {
                            auto& current=found->second["_native_explanation_coverage_inputs"];
                            append_unique(current,*incoming,"expected_scopes");
                            append_unique(current,*incoming,"receipts");
                        }
                    }
                    std::set<std::string> frame_ids;
                    if(const auto* observations=array(get(found->second,"observations")))for(const auto& observation:*observations)
                        if(const auto* links=array(get(observation,"frame_links")))for(const auto& link:*links)
                            frame_ids.insert(first_string(link,{"source_id"})+"|"+
                                std::to_string(int_at(link,"thread_id").value_or(0))+"|"+
                                std::to_string(int_at(link,"frame_identity").value_or(-1))+"|"+
                                std::to_string(int_at(link,"start_ns").value_or(0))+"|"+
                                std::to_string(int_at(link,"end_ns").value_or(0)));
                    found->second["frame_count"]=static_cast<std::int64_t>(frame_ids.size());
                }
            }
        }
        for(auto& [row,calculation]:merged_windows) {
            calculation["explanation_coverage"]=calculate_window_explanation(
                get(calculation,"_native_explanation_coverage_inputs"),row);
            if(auto* decision=get(calculation,"frame_decision");decision&&object(decision))
                (*decision)["explanation_coverage"]=copy(get(calculation,"explanation_coverage"));
            if(auto* fields=std::get_if<O>(&calculation.data))
                fields->erase("_native_explanation_coverage_inputs");
        }
        A ordered;
        const auto* manifest=get(frozen_input,"manifest");
        const auto* input_rows=manifest?array(get(*manifest,"window_rows")):nullptr;
        if(input_rows)for(const auto& input:*input_rows) {
            const auto row=int_at(input,"row");if(!row)throw std::invalid_argument("frozen window row has no integer identity");
            const auto found=merged_windows.find(*row);
            if(found!=merged_windows.end()) {
                if(!same_json(get(found->second,"window"),&input))
                    throw std::runtime_error("native window result differs from the frozen input row");
                ordered.push_back(found->second);merged_windows.erase(found);
            } else ordered.emplace_back(O{{"row",*row},{"window",input},{"status","failed"},
                {"conclusion","Trace 分析失败"},{"error","native_window_result_missing"},
                {"frame_count",0},{"details",A{}},{"findings",A{}},{"observations",A{}},
                {"fence_markers",A{}},{"explanation_coverage",O{{"status","insufficient"},
                    {"reason","native_window_result_missing"},{"total_ns",V()},
                    {"explained_ns",V()},{"unexplained_ns",V()},{"ratio",V()}}}});
        }
        if(!merged_windows.empty())throw std::runtime_error("native window calculation is outside frozen input rows");
        result["window_calculations"]=V(std::move(ordered));
        project_window_execution(result);
        grouping::project_window_categories(result);
    } else if(str(frozen_input,"kind")=="startup") {
        std::map<std::string,V> startups;A findings,errors;std::set<std::string> finding_ids,error_ids;
        std::int64_t cache_hits=0;std::size_t startup_unit_count=0;A local_startup_windows;
        bool cache_hits_complete=true,failed=false,partial=false;
        for(const auto* analysis:analyses.select({"startup_calculations"})) {
            const auto* original=get(*analysis,"startup_calculations");
            const auto projected=original?legacy_startup_calculations(*original):V();
            const auto* calculation=&projected;if(!object(calculation))continue;
            ++startup_unit_count;
            const auto status=str(*calculation,"status");failed=failed||status=="FAIL";partial=partial||status=="PARTIAL";
            const V* execution=get(*calculation,"execution_summary");
            const auto unit_cache_hits=execution?int_at(*execution,"cache_hits"):std::nullopt;
            cache_hits_complete=cache_hits_complete&&execution&&
                first_string(*execution,{"cache_hits_status"})=="measured"&&unit_cache_hits&&*unit_cache_hits>=0;
            if(unit_cache_hits) {
                if(*unit_cache_hits<0||*unit_cache_hits>(std::numeric_limits<std::int64_t>::max)()-cache_hits)
                    throw std::overflow_error("startup cache-hit total overflow");
                cache_hits+=*unit_cache_hits;
            }
            if(const auto* rows=array(get(*calculation,"startups")))for(const auto& startup:*rows) {
                const auto id=first_string(startup,{"startup_id"});if(id.empty())throw std::invalid_argument("startup sample has no identity");
                const auto [found,inserted]=startups.emplace(id,startup);
                if(!inserted&&found->second.json()!=startup.json())
                    throw std::runtime_error("conflicting startup sample identity across units");
            }
            if(const auto* rows=array(get(*calculation,"findings")))for(const auto& row:*rows)
                if(finding_ids.insert(row.json()).second)findings.push_back(row);
            if(const auto* rows=array(get(*calculation,"errors")))for(const auto& row:*rows)
                if(error_ids.insert(row.json()).second)errors.push_back(row);
            if(const auto* rows=array(get(*calculation,"windows")))for(const auto& row:*rows)
                local_startup_windows.push_back(row);
        }
        if(startup_unit_count==0)cache_hits_complete=false;
        if(const auto* excluded=array(get(frozen_input,"excluded_sources")))for(const auto& row:*excluded)
            if(error_ids.insert(row.json()).second)errors.push_back(row);
        std::vector<V> startup_rows;startup_rows.reserve(startups.size());
        for(const auto& [id,row]:startups){(void)id;startup_rows.push_back(row);}
        std::map<std::string,std::size_t> source_order;
        if(const auto* manifest=get(frozen_input,"manifest"))if(const auto* sources=array(get(*manifest,"sources")))
            for(std::size_t index=0;index<sources->size();++index)
                source_order[first_string((*sources)[index],{"source_id","id"})]=index;
        std::stable_sort(startup_rows.begin(),startup_rows.end(),[&](const V& left,const V& right) {
            const auto li=source_order.find(first_string(left,{"source_id"}));
            const auto ri=source_order.find(first_string(right,{"source_id"}));
            const auto lr=li==source_order.end()?(std::numeric_limits<std::size_t>::max)():li->second;
            const auto rr=ri==source_order.end()?(std::numeric_limits<std::size_t>::max)():ri->second;
            if(lr!=rr)return lr<rr;
            return std::make_tuple(int_at(left,"start_ns").value_or(0),first_string(left,{"startup_id"}))<
                std::make_tuple(int_at(right,"start_ns").value_or(0),first_string(right,{"startup_id"}));
        });
        const auto [applications,stage_statistics]=aggregate_startup_stages(startup_rows);
        A startup_array;for(const auto& row:startup_rows)startup_array.push_back(row);
        const auto* startup_manifest=get(frozen_input,"manifest");
        const auto* frozen_windows=startup_manifest?get(*startup_manifest,"window_rows"):nullptr;
        const auto projected_windows=project_startup_windows(frozen_windows,V(startup_array),
            V(errors),V(local_startup_windows));
        const auto status=startup_rows.empty()&&!completed_application_check(get(result,"frame_inventory"))?
            "FAIL":(failed||partial)?"PARTIAL":"PASS";
        const auto finding_count=static_cast<std::int64_t>(findings.size());
        result["startup_calculations"]=O{{"schema","native-startup-calculations/1"},{"status",status},
            {"startups",V(std::move(startup_array))},{"applications",applications},{"windows",projected_windows},
            {"stage_statistics",stage_statistics},{"findings",V(std::move(findings))},
            {"errors",V(std::move(errors))},{"execution_summary",O{{"startup_count",static_cast<std::int64_t>(startup_rows.size())},
                {"finding_count",finding_count},{"cache_hits",cache_hits},
                {"cache_hits_status",cache_hits_complete?V("measured"):V("unavailable")}}}};
    }
    return result;
}

V build_startup_calculations(const ScopePlan& scopes,const ComparisonPlan& comparisons,
        const InvestigationResults& investigation) {
    std::map<std::size_t,V> bindings;
    if(const auto* rows=array(&comparisons.operation_bindings))for(const auto& binding:*rows) {
        const auto index=int_at(binding,"scope_index");
        if(index&&*index>=0)bindings.emplace(static_cast<std::size_t>(*index),binding);
    }
    const auto startup_id=[&](std::size_t index) {
        const auto& scope=scopes.scopes[index];
        const auto binding=bindings.find(index);
        const auto source=binding==bindings.end()?observation_source_id(scope.observation):
            first_string(binding->second,{"source_id"});
        const auto side=binding==bindings.end()?observation_side(scope.observation):
            first_string(binding->second,{"side"});
        const auto business=startup_business_identity(scope.observation);
        const auto& payload=metric_payload(scope.observation);
        const auto start=int_at(scope.observation,"start_ns").value_or(
            int_at(payload,"start_ns").value_or(scope.start_ns));
        const auto end=int_at(scope.observation,"end_ns").value_or(
            int_at(payload,"end_ns").value_or(scope.end_ns));
        auto original=first_string(scope.observation,{"observation_id","startup_id","id"});
        if(original.empty())original=first_string(payload,{"observation_id","startup_id","id","metric_id"});
        return stable_identity("native-startup-observation",V(A{V(source),V(side),V(original),business,
            V(start),V(end),copy(get(scope.observation,"startup_identity"))}));
    };
    std::map<std::string,V> rows_by_id;
    bool missing_stage_data=false;
    for(std::size_t index=0;index<scopes.scopes.size();++index) {
        const auto& scope=scopes.scopes[index];
        if(scope.purpose!="startup"&&observation_metric_kind(scope.observation,scope.purpose)!="startup")continue;
        const auto binding=bindings.find(index);
        const auto source=binding==bindings.end()?observation_source_id(scope.observation):
            first_string(binding->second,{"source_id"});
        const auto side=binding==bindings.end()?observation_side(scope.observation):
            first_string(binding->second,{"side"});
        const auto& payload=metric_payload(scope.observation);
        const auto* stages=array(get(scope.observation,"startup_flow"));
        if(!stages)stages=array(get(payload,"startup_flow"));
        if(!stages||stages->empty())missing_stage_data=true;
        if(first_string(scope.observation,{"startup_discovery_basis"})=="window_owned_work"&&
            first_string(scope.observation.at("first_frame_endpoint"),{"status"})!="observed")
            missing_stage_data=true;
        A stage_rows;if(stages)stage_rows=*stages;
        auto business=startup_business_identity(scope.observation);
        if(const auto* identity=object(&business);identity&&identity->empty())
            business=V(O{{"unresolved_startup_identity",startup_id(index)}});
        auto input_startup_id=first_string(scope.observation,{"startup_id"});
        if(input_startup_id.empty())input_startup_id=first_string(payload,{"startup_id"});
        const auto start=int_at(scope.observation,"start_ns").value_or(
            int_at(payload,"start_ns").value_or(scope.start_ns));
        const auto end=int_at(scope.observation,"end_ns").value_or(
            int_at(payload,"end_ns").value_or(scope.end_ns));
        auto application_name=copy(get(scope.observation,"application_name"));
        if(application_name.null())application_name=copy(get(payload,"application_name"));
        auto startup_platform=copy(get(scope.observation,"startup_platform"));
        if(startup_platform.null())startup_platform=copy(get(payload,"startup_platform"));
        auto start_evidence=copy(get(scope.observation,"start_evidence"));
        if(start_evidence.null())start_evidence=copy(get(payload,"start_evidence"));
        auto first_frame_endpoint=copy(get(scope.observation,"first_frame_endpoint"));
        if(first_frame_endpoint.null())first_frame_endpoint=copy(get(payload,"first_frame_endpoint"));
        V row=O{{"startup_id",startup_id(index)},{"source_id",source.empty()?V():V(source)},
            {"side",side.empty()?V():V(side)},
            {"input_startup_id",input_startup_id.empty()?V():V(input_startup_id)},
            {"business_identity",business},
            {"application_name",std::move(application_name)},
            {"startup_platform",std::move(startup_platform)},
            {"start_ns",start},{"end_ns",end},
            {"start_evidence",std::move(start_evidence)},
            {"first_frame_endpoint",std::move(first_frame_endpoint)},
            {"milestones",get(scope.observation,"startup_milestones")?
                copy(get(scope.observation,"startup_milestones")):copy(get(payload,"startup_milestones"))},
            {"stages",V(std::move(stage_rows))},{"observation",scope.observation}};
        // Additive report measurements, never inferred response/completion.
        O report_measurements;
        const auto* endpoint=get(row,"first_frame_endpoint");
        const auto first=endpoint&&str(*endpoint,"status")=="observed"?int_at(*endpoint,"timestamp_ns"):std::nullopt;
        const auto response=int_at(scope.observation,"response_ns");
        if(first&&*first>=start)report_measurements["first_frame"]=*first-start;
        if(response&&*response>=start)report_measurements["response"]=*response-start;
        if(first&&response&&*first>=*response)report_measurements["present"]=*first-*response;
        const auto completion=first_string(scope.observation,{"completion_evidence"});
        const auto complete=int_at(scope.observation,"complete_ns");
        if(complete&&*complete>=start&&completion!="not_observed"&&completion!="startup_observation_end") {
            report_measurements["complete"]=*complete-start;
            if(first&&*complete>=*first)report_measurements["content"]=*complete-*first;
        }
        row["report_measurements"]=std::move(report_measurements);
        // Legacy window fields describe the supplied analysis endpoint, not
        // physical presentation. Compute them here, never in Python/reporting.
        if(const auto* window=get(scope.observation,"window");window&&object(window)) {
            row["start_us"]=double(start)/1000.;row["complete_us"]=double(end)/1000.;
            row["complete_basis"]="external_Excel_interval_end";
            row["durations_ms"]=O{{"complete",double(end-start)/1000000.}};
        }
        for(const auto* field:{"application_environment","desktop_association","presentation_links","first_frame_evidence",
                "response_evidence","response_endpoint","completion_evidence","first_draw_evidence",
                "stop_at_first_frame_requested","presentation_endpoint_status"}) {
            const auto* value=get(scope.observation,field);if(!value)value=get(payload,field);
            if(value)row[field]=*value;
        }
        for(const auto& comparison:comparisons.items)if(comparison.target_scope==index) {
            A baseline_ids;
            for(const auto baseline_index:comparison.baseline_scopes)
                if(baseline_index<scopes.scopes.size())baseline_ids.emplace_back(startup_id(baseline_index));
            row["baseline_startup_ids"]=V(std::move(baseline_ids));
            row["comparison_status"]=copy(get(comparison.comparison,"status"));
            row["comparison_basis"]=copy(get(comparison.comparison,"basis"));
            row["causal_claim"]=false;
            break;
        }
        const auto id=first_string(row,{"startup_id"});
        const auto previous=rows_by_id.find(id);
        if(previous==rows_by_id.end())rows_by_id.emplace(id,std::move(row));
        else if(get(previous->second,"observation")&&
                get(previous->second,"observation")->json()!=scope.observation.json())
            throw std::runtime_error("conflicting startup observation identity across owned scopes");
    }
    std::vector<V> startup_rows;startup_rows.reserve(rows_by_id.size());
    for(const auto& [id,row]:rows_by_id){(void)id;startup_rows.push_back(row);}
    const auto [applications,stage_statistics]=aggregate_startup_stages(startup_rows);
    A findings,errors;std::set<std::string> finding_identities,error_identities;
    if(const auto* rows=array(&investigation.findings))for(const auto& finding:*rows) {
        const auto* identity=get(finding,"scope_identity");
        const auto* observation=identity?get(*identity,"observation"):nullptr;
        if(!observation||!object(observation))continue;
        const auto source=first_string(finding,{"source_id"});
        const bool belongs=std::any_of(startup_rows.begin(),startup_rows.end(),[&](const V& startup) {
            return get(startup,"observation")&&get(startup,"observation")->json()==observation->json()&&
                (source.empty()||first_string(startup,{"source_id"})==source);
        });
        if(belongs&&finding_identities.insert(finding.json()).second)findings.push_back(finding);
    }
    A startup_windows;
    if(const auto* resolutions=array(&scopes.external_frame_resolution))for(const auto& resolution:*resolutions) {
        const auto* observation=get(resolution,"observation");
        const V* window=get(resolution,"window");
        if(!window&&observation)window=get(*observation,"window");
        const auto row_number=int_at(resolution,"row").value_or(
            window?int_at(*window,"row").value_or(observation?int_at(*observation,"row").value_or(-1):-1):
                observation?int_at(*observation,"row").value_or(-1):-1);
        if(row_number>=0&&window&&object(window)) {
            O row{{"row",row_number},{"window",*window},
                {"status",startup_window_status(first_string(resolution,{"status"}))}};
            for(const auto* field:{"startup_id","first_frame_observed","error","skipped_invalid","trace_bounds_ms"})
                if(has(resolution,field))row[field]=copy(get(resolution,field));
            startup_windows.emplace_back(std::move(row));
        }
        if(!observation||!object(observation)||
           (first_string(*observation,{"kind"})!="startup"&&!has(*observation,"first_frame_us")))continue;
        const auto status=first_string(resolution,{"status"});
        if(status.find("unresolved")==std::string::npos&&status.find("unavailable")==std::string::npos&&
           status.find("invalid")==std::string::npos)continue;
        if(error_identities.insert(resolution.json()).second)errors.push_back(resolution);
    }
    A startups;for(const auto& row:startup_rows)startups.push_back(row);
    const auto finding_count=static_cast<std::int64_t>(findings.size());
    const auto investigation_status=str(investigation.diagnostics,"status");
    const auto status=startup_rows.empty()&&!completed_application_check(&scopes.frame_inventory)?"FAIL":
        missing_stage_data||investigation_status!="complete"?"PARTIAL":"PASS";
    const auto cache_hits=int_at(scopes.diagnostics,"startup_cache_hits");
    if(cache_hits&&*cache_hits<0)throw std::invalid_argument("startup cache-hit count must be nonnegative");
    return O{{"schema","native-startup-calculations/1"},{"status",status},
        {"startups",V(std::move(startups))},{"applications",applications},
        {"stage_statistics",stage_statistics},{"windows",V(std::move(startup_windows))},
        {"findings",V(std::move(findings))},
        {"errors",V(std::move(errors))},
        {"execution_summary",O{{"startup_count",static_cast<std::int64_t>(startup_rows.size())},
            {"finding_count",finding_count},{"cache_hits",cache_hits.value_or(0)},
            {"cache_hits_status",cache_hits?V("measured"):V("unavailable")}}}};
}
}

PopulationOutput validate_population(const ScopePlan& scopes,const EvidenceSet& evidence,
        const ComparisonPlan& comparisons,const InvestigationResults& investigation,
        ScopeQueryPort& query,const V& validation_policy,V& budget_state,const ControlView& control) {
    (void)query;(void)budget_state;
    check_cancelled(control);
    PopulationOutput output;
    const auto* iterative=get(validation_policy,"iterative_analysis");
    const auto max_rounds=integer(iterative?get(*iterative,"max_rounds"):nullptr).value_or(3);
    const auto residual_limit=integer(iterative?get(*iterative,"max_residual_representatives_per_branch"):nullptr).value_or(3);
    const auto* execution=get(validation_policy,"_native_execution");
    const auto round=integer(execution?get(*execution,"round"):nullptr).value_or(0);
    const auto last_round=truthy(execution?get(*execution,"last_round"):nullptr);
    const auto finalize_only=truthy(execution?get(*execution,"finalize_only"):nullptr);
    if(max_rounds<1||residual_limit<1||round<0)throw std::invalid_argument("invalid iterative population limits");

    if(execution&&str(*execution,"kind")=="fence-gap") {
        // Window conclusions already come from the shared investigation of
        // their own scopes. No population/representative inference is needed.
        output.analysis_fields=O{{"schema","native-analysis-unit-analysis/1"},{"status","complete"},
            {"window_calculations",build_window_calculations(scopes,evidence,comparisons,investigation)}};
        project_window_execution(output.analysis_fields);
        output.complete=true;
        output.receipt=O{{"schema","native-analysis-unit-population-receipt/1"},
            {"window_calculations",copy(get(output.analysis_fields,"window_calculations"))},
            {"analysis_status","complete"},{"complete",true}};
        output.continuation=O{{"round",round+1},{"terminal",true}};
        return output;
    }

    std::map<std::string,std::size_t> index_by_id;
    std::map<std::size_t,std::string> side_by_index;
    if(const auto* bindings=array(&comparisons.operation_bindings))for(const auto& binding:*bindings) {
        const auto index=int_at(binding,"scope_index");const auto side=first_string(binding,{"side"});
        if(index&&*index>=0&&!side.empty())side_by_index[static_cast<std::size_t>(*index)]=side;
    }
    std::vector<std::string> ids(scopes.scopes.size());
    std::set<std::string> target_ids;
    std::vector<std::size_t> relevant;
    for(std::size_t i=0;i<scopes.scopes.size();++i) {
        const auto& descriptor=scopes.scopes[i];const auto& observation=descriptor.observation;
        if(observation_metric_kind(observation,descriptor.purpose)!="jank")continue;
        const auto id=observation_id(observation);if(id.empty())continue;
        ids[i]=id;index_by_id.emplace(id,i);relevant.push_back(i);
        auto side=side_by_index[i];
        if(side.empty())side=observation_side(observation);
        if(side.empty())side=first_string(metric_payload(observation),{"side","population_side"});
        if(side=="target"&&observation_selected(observation))target_ids.insert(id);
    }
    const auto* representative_groups=array(get(comparisons.representative_plan,"groups"));
    const auto representative_ids=unique_strings(get(comparisons.representative_plan,"representative_observation_ids"));

    // Scope identity is the exact join key emitted by investigation. If it
    // does not identify one planned scope, the finding is not attached.
    std::map<std::string,std::size_t> scope_to_index;
    std::set<std::string> ambiguous_scope_keys;
    for(const auto index:relevant) {
        const auto key=scope_identity_value(scopes.scopes[index]).json();
        if(!scope_to_index.emplace(key,index).second)ambiguous_scope_keys.insert(key);
    }
    std::map<std::string,const V*> finding_by_id;
    std::set<std::string> ambiguous_findings;
    std::map<std::string,const V*> requested_findings;
    std::map<std::string,std::string> request_by_scope;
    std::set<std::string> ambiguous_requested_findings;
    if(const auto* findings=array(&investigation.findings))for(const auto& finding:*findings) {
        if(const auto* identity=get(finding,"request_identity");identity&&object(identity)) {
            const auto key=canonical_request_identity(*identity).json();
            if(std::any_of(evidence.additional.begin(),evidence.additional.end(),[&](const auto& extra) {
                return object(&extra.request.identity)&&canonical_request_identity(extra.request.identity).json()==key;
            })) {
                if(const auto [found,inserted]=requested_findings.emplace(key,&finding);!inserted&&
                   found->second->json()!=finding.json())ambiguous_requested_findings.insert(key);
                if(const auto* scope=get(finding,"scope_identity")) {
                    const auto [found,inserted]=request_by_scope.emplace(canonical_scope_identity(*scope).json(),key);
                    if(!inserted&&found->second!=key)throw std::runtime_error("additional finding scope has conflicting request identities");
                }
            }
        }
        const auto* identity=get(finding,"scope_identity");if(!identity)continue;
        const auto key=canonical_scope_identity(*identity).json();const auto index=scope_to_index.find(key);
        if(index==scope_to_index.end()||ambiguous_scope_keys.count(key))continue;
        const auto& id=ids[index->second];
        const auto [found,inserted]=finding_by_id.emplace(id,&finding);
        if(!inserted&&found->second->json()!=finding.json()) {
            const auto previous=str(*found->second,"analysis_depth"),current=str(finding,"analysis_depth");
            const auto authorized=[&](const V& row) {
                const auto* promotion=get(row,"root_promotion");
                return promotion&&str(*promotion,"status")=="authorized"&&
                    str(*promotion,"from_depth")=="shallow"&&str(*promotion,"to_depth")=="deep"&&
                    same_scope_identity(copy(get(*promotion,"original_scope_identity")),*identity);
            };
            if(previous=="shallow"&&current=="deep"&&authorized(finding))found->second=&finding;
            else if(previous!="deep"||current!="shallow"||!authorized(*found->second))ambiguous_findings.insert(id);
        }
    }
    for(const auto& id:ambiguous_findings)finding_by_id.erase(id);
    for(const auto& key:ambiguous_requested_findings)requested_findings.erase(key);

    std::map<std::string,std::vector<const V*>> receipts_by_id;
    std::map<std::string,std::vector<const V*>> requested_receipts;
    if(const auto* receipts=array(&investigation.explanation_receipts))for(const auto& receipt:*receipts) {
        const auto* identity=get(receipt,"scope");if(!identity)continue;
        const auto requested=request_by_scope.find(canonical_scope_identity(*identity).json());
        if(requested!=request_by_scope.end())requested_receipts[requested->second].push_back(&receipt);
        const auto key=canonical_scope_identity(*identity).json();const auto index=scope_to_index.find(key);
        if(index==scope_to_index.end()||ambiguous_scope_keys.count(key))continue;
        receipts_by_id[ids[index->second]].push_back(&receipt);
    }

    struct Hypothesis {std::string key,mechanism,title,signature;V signature_value;std::set<std::string> origins;};
    std::map<std::string,Hypothesis> hypotheses;
    A unkeyed_receipts;
    for(const auto& [id,rows]:receipts_by_id)for(const auto* receipt:rows)if(exact_signature(*receipt).empty())
        unkeyed_receipts.emplace_back(O{{"observation_id",id},{"mechanism",first_string(*receipt,{"mechanism","id"})},
            {"source_status",str(*receipt,"status")},{"status","insufficient"},
            {"reason","candidate_signature_missing"},{"coverage",copy(get(*receipt,"coverage"))}});
    for(const auto& id:representative_ids) {
        const auto found=finding_by_id.find(id);if(found==finding_by_id.end())continue;
        const auto planned=index_by_id.find(id);
        if(planned==index_by_id.end()||!application_association_complete(scopes.scopes[planned->second].observation))continue;
        for(const auto* field:{"hypotheses","validation_hypotheses"})if(const auto* rows=array(get(*found->second,field)))
            for(const auto& row:*rows) {
                const auto key=exact_signature(row);if(key.empty())continue;
                auto& hypothesis=hypotheses[key];hypothesis.key=key;
                hypothesis.mechanism=first_string(row,{"mechanism"});
                hypothesis.title=first_string(row,{"title","name","root_cause","cause"});
                if(hypothesis.title.empty()) {
                    if(hypothesis.mechanism=="function_load") {
                        auto name=first_string(row,{"function"});
                        if(name.empty())if(const auto* detail=get(row,"function_detail"))name=str(*detail,"name");
                        hypothesis.title=(name.empty()?"线程":name)+std::string("高负载");
                    } else if(hypothesis.mechanism=="cpu_supply")hypothesis.title="供给不足";
                    else if(hypothesis.mechanism=="priority_insufficiency")hypothesis.title="优先级不足";
                    else if(hypothesis.mechanism=="io_blocking")hypothesis.title="IO阻塞";
                    else if(hypothesis.mechanism=="lock_contention")hypothesis.title="锁竞争";
                    else hypothesis.title="原因待确认";
                }
                hypothesis.signature=exact_signature_display(row);
                const auto* signature=get(row,"signature_key");if(!signature)signature=get(row,"signature");
                if(signature)hypothesis.signature_value=*signature;
                if(str(row,"status")=="supported")hypothesis.origins.insert(id);
            }
        for(const auto* receipt:receipts_by_id[id]) {
            // Complete checks of unselected scheduler states can validate a
            // known mechanism, but do not introduce a new business conclusion.
            if(const auto* selected=get(*receipt,"selected_for_explanation");selected&&!truthy(selected))continue;
            const auto key=exact_signature(*receipt);if(key.empty())continue;
            auto& hypothesis=hypotheses[key];hypothesis.key=key;
            hypothesis.mechanism=first_string(*receipt,{"mechanism"});
            hypothesis.signature=exact_signature_display(*receipt);
            const auto* signature=get(*receipt,"signature_key");if(!signature)signature=get(*receipt,"signature");
            if(signature)hypothesis.signature_value=*signature;
            if(str(*receipt,"status")=="supported")hypothesis.origins.insert(id);
        }
    }

    A matrix,hypothesis_rows,normal_control_matrix;
    std::set<std::string> explained;
    for(const auto& [key,hypothesis]:hypotheses) {
        std::set<std::string> target_support,baseline_support,target_unknown,baseline_unknown;
        for(const auto index:relevant) {
            if((index&127u)==0)check_cancelled(control);
            const auto& descriptor=scopes.scopes[index];const auto& id=ids[index];
            auto side=side_by_index[index];
            if(side.empty())side=observation_side(descriptor.observation);
            if(side.empty())side=first_string(metric_payload(descriptor.observation),{"side","population_side"});
            const auto finding=finding_by_id.find(id);
            const auto assessment=assess_signature(finding==finding_by_id.end()?nullptr:finding->second,
                receipts_by_id[id],key,hypothesis.mechanism,application_association_complete(descriptor.observation));
            const auto& status=assessment.status;const auto& reason=assessment.reason;const auto& impact=assessment.impact;
            if(side=="target"&&status=="supported"&&target_ids.count(id)) {
                target_support.insert(id);explained.insert(id);
            }
            if(side=="baseline"&&status=="supported")baseline_support.insert(id);
            if(side=="target"&&target_ids.count(id)&&(status=="unassessed"||status=="insufficient"))target_unknown.insert(id);
            if(side=="baseline"&&(status=="unassessed"||status=="insufficient"))baseline_unknown.insert(id);
            matrix.emplace_back(O{{"hypothesis_key",key},{"hypothesis_id","hypothesis:"+key},
                {"observation_id",id},{"side",side},{"status",status},{"reason",reason},
                {"impact_duration_ns",impact}});
        }
        // Additional baseline frames and controls are observations too. Select
        // the deepest materialization for each immutable observation identity;
        // shallow and deep copies are not independent population members.
        std::map<std::string,const EvidenceSet::Additional*> additional_observations;
        std::set<std::string> conflicting_additional;
        for(const auto& extra:evidence.additional) {
            const auto purpose=str(extra.request.identity,"purpose");
            if(purpose!="normal_control"&&purpose!="baseline_frame_reference")continue;
            const auto id=str(extra.request.identity,"observation_id");if(id.empty()||index_by_id.count(id))continue;
            const auto [found,inserted]=additional_observations.emplace(id,&extra);
            if(!inserted) {
                const auto& previous=found->second->request;const auto& current=extra.request;
                bool same=previous.source_index==current.source_index&&previous.tid==current.tid&&previous.ranges.size()==current.ranges.size();
                for(std::size_t n=0;same&&n<previous.ranges.size();++n)
                    same=previous.ranges[n].tid==current.ranges[n].tid&&previous.ranges[n].start_ns==current.ranges[n].start_ns&&previous.ranges[n].end_ns==current.ranges[n].end_ns;
                if(!same)conflicting_additional.insert(id);
                else if(previous.profile=="shallow"&&current.profile!="shallow")found->second=&extra;
            }
        }
        for(const auto& entry:additional_observations) {
            check_cancelled(control);const auto& id=entry.first;const auto& extra=*entry.second;const auto& request=extra.request;
            const auto request_key=canonical_request_identity(request.identity).json();const auto found=requested_findings.find(request_key);
            const auto* finding=found==requested_findings.end()?nullptr:found->second;
            auto assessment=assess_signature(finding,requested_receipts[request_key],key,hypothesis.mechanism,
                application_association_complete(request.identity));
            if(conflicting_additional.count(id))assessment={"insufficient","conflicting_observation_scopes",V()};
            const auto& status=assessment.status;const auto& reason=assessment.reason;
            const bool normal=str(request.identity,"purpose")=="normal_control";
            const auto side=normal?std::string("target"):str(request.identity,"side");
            if(side=="baseline"&&status=="supported")baseline_support.insert(id);
            if(side=="baseline"&&(status=="insufficient"||status=="unassessed"))baseline_unknown.insert(id);
            V row=O{{"hypothesis_key",key},{"hypothesis_id","hypothesis:"+key},
                {"observation_id",id},{"side",side},{"metric_kind",normal?"jank_control":"jank_reference"},
                {"role",normal?"normal_control":"baseline_reference"},{"request_identity",request.identity},
                {"scope_identity",request.identity},{"status",status},{"reason",reason},
                {"impact_duration_ns",assessment.impact}};
            matrix.push_back(row);if(normal)normal_control_matrix.push_back(std::move(row));
        }
        A target_rows,baseline_rows,target_gaps,baseline_gaps;
        for(const auto& id:target_support)target_rows.emplace_back(id);
        for(const auto& id:baseline_support)baseline_rows.emplace_back(id);
        for(const auto& id:target_unknown)target_gaps.emplace_back(id);
        for(const auto& id:baseline_unknown)baseline_gaps.emplace_back(id);
        const auto origin_ids=hypothesis.origins;
        hypothesis_rows.emplace_back(O{{"id","hypothesis:"+key},{"signature_key",hypothesis.signature},
            {"signature",hypothesis.signature_value},{"mechanism",hypothesis.mechanism},
            {"title",hypothesis.title},{"origin_observation_ids",[&] { A a;for(const auto& id:origin_ids)a.emplace_back(id);return V(std::move(a)); }()},
            {"target_supported_observation_ids",V(std::move(target_rows))},
            {"baseline_supported_observation_ids",V(std::move(baseline_rows))},
            {"target_unassessed_observation_ids",V(std::move(target_gaps))},
            {"baseline_unassessed_observation_ids",V(std::move(baseline_gaps))},
            {"validation_complete",target_unknown.empty()},{"baseline_validation_complete",baseline_unknown.empty()}});
    }

    const auto candidate_explained=explained;
    std::set<std::string> complete_hypothesis_ids;
    for(const auto& hypothesis:hypothesis_rows)if(truthy(get(hypothesis,"validation_complete")))
        complete_hypothesis_ids.insert(str(hypothesis,"id"));
    explained.clear();
    for(const auto& row:matrix)if(str(row,"side")=="target"&&str(row,"status")=="supported"&&
            complete_hypothesis_ids.count(str(row,"hypothesis_id"))&&target_ids.count(str(row,"observation_id")))
        explained.insert(str(row,"observation_id"));
    A candidate_unexplained;
    for(const auto& id:target_ids)if(!candidate_explained.count(id))candidate_unexplained.emplace_back(id);
    A target_ids_value,unexplained_ids,representatives_value,target_durations;
    for(const auto& id:target_ids) {
        target_ids_value.emplace_back(id);
        if(!explained.count(id))unexplained_ids.emplace_back(id);
        const auto found=index_by_id.find(id);
        if(found!=index_by_id.end()) {
            const auto& scope=scopes.scopes[found->second];
            target_durations.emplace_back(O{{"observation_id",id},
                {"duration_ns",std::max<std::int64_t>(0,scope.end_ns-scope.start_ns)}});
        }
    }
    for(const auto& id:representative_ids)representatives_value.emplace_back(id);
    const auto explained_target=static_cast<std::int64_t>(explained.size());
    V validation=V(O{{"schema","hypothesis-validation/1"},{"rounds",V::array()},
        {"hypotheses",V(std::move(hypothesis_rows))},{"target_jank_frames",static_cast<std::int64_t>(target_ids.size())},
        {"explained_target_frames",explained_target},{"unexplained_target_observation_ids",V(std::move(unexplained_ids))},
        {"candidate_explained_target_frames",static_cast<std::int64_t>(candidate_explained.size())},
        {"candidate_unexplained_target_observation_ids",V(std::move(candidate_unexplained))},
        {"representative_observation_ids",V(std::move(representatives_value))},
        {"coverage_ratio",std::round(static_cast<double>(explained_target)/std::max<std::size_t>(1,target_ids.size())*10000.)/10000.},
        {"matrix",V(std::move(matrix))},{"normal_control_matrix",V(std::move(normal_control_matrix))},
        {"unkeyed_receipts",V(unkeyed_receipts)},
        {"signature_catalogue_complete",unkeyed_receipts.empty()}});

    // Residual representative requests are bounded by the already-frozen
    // per-branch budget. An absent exact signature stays unknown after query.
    std::set<std::string> attempted;
    for(const auto& entry:finding_by_id)if(str(*entry.second,"analysis_depth")=="deep") {
        const auto index=index_by_id.find(entry.first);
        if(index!=index_by_id.end()&&index->second<evidence.scopes.size()&&evidence.scopes[index->second])attempted.insert(entry.first);
    }
    // An immutable explicit deep request has consumed its attempt even when
    // unavailable. Do not spend the same budget each round; this set is never
    // used as proof of materialization or successful mechanism coverage.
    for(const auto& item:evidence.additional)if((item.request.profile=="all"||item.request.profile=="deep")&&
            str(item.request.identity,"purpose")!="history_review") {
        const auto id=str(item.request.identity,"observation_id");if(!id.empty())attempted.insert(id);
    }
    const auto population_values=unique_strings(get(comparisons.deep_investigation_plan,"investigation_population_ids"));
    const std::set<std::string> investigation_population_ids(population_values.begin(),population_values.end());
    std::set<std::string> requested_ids,round_applicable_ids,round_supported_profiles;
    const auto queue_deep=[&](ScopeRequest request) {
        const auto id=str(request.identity,"observation_id");
        if(id.empty()||attempted.count(id)||!requested_ids.insert(id).second)return;
        output.next_requests.push_back(std::move(request));
    };
    const auto queue_target=[&](std::size_t index) {
        queue_deep(query_request(scopes.scopes[index],ids[index],"all"));
        for(const auto& comparison:comparisons.items)if(comparison.target_scope==index) {
            for(const auto baseline_index:comparison.baseline_scopes)if(baseline_index<scopes.scopes.size())
                queue_deep(query_request(scopes.scopes[baseline_index],observation_id(scopes.scopes[baseline_index].observation),"all"));
            const auto* match=get(comparison.comparison,"frame_match");
            const auto baseline_id=match?str(*match,"baseline_observation_id"):std::string();
            if(baseline_id.empty()||attempted.count(baseline_id))continue;
            const ScopeRequest* reference=nullptr;
            for(const auto& extra:evidence.additional)if(str(extra.request.identity,"observation_id")==baseline_id&&
                    str(extra.request.identity,"purpose")=="baseline_frame_reference")reference=&extra.request;
            if(!reference)for(const auto& request:comparisons.evidence_requests)
                if(str(request.identity,"observation_id")==baseline_id&&str(request.identity,"purpose")=="baseline_frame_reference")reference=&request;
            if(reference){auto request=*reference;request.profile="all";queue_deep(std::move(request));}
        }
    };
    std::set<std::string> history_requested_observations;
    std::set<std::string> materialized_history_observations;
    for(const auto& item:evidence.additional)if(str(item.request.identity,"purpose")=="history_review") {
        const auto id=history_review_source_observation(item.request,scopes,comparisons.deep_investigation_plan);
        if(!id.empty())materialized_history_observations.insert(id);
    }
    const auto* history_rows=array(get(comparisons.deep_investigation_plan,"selected_history"));
    const auto history_budget=integer(get(comparisons.deep_investigation_plan,"selected_history_query_budget")).value_or(8);
    if(history_budget<0)throw std::invalid_argument("selected-history query budget must be nonnegative");
    std::size_t history_requested_count=materialized_history_observations.size();
    std::set<std::string> supported_origins;
    for(const auto& entry:finding_by_id)if(investigation_population_ids.count(entry.first)&&attempted.count(entry.first)&&
            str(*entry.second,"analysis_depth")=="deep")
        if(const auto* rows=array(get(*entry.second,"hypotheses")))for(const auto& hypothesis:*rows) {
            const auto origin=first_string(hypothesis,{"source","origin","candidate_source"});
            if(str(hypothesis,"status")!="supported"||origin=="llm"||origin=="codrax"||
               str(hypothesis,"mechanism")=="llm_candidate"||truthy(get(hypothesis,"supplementary")))continue;
            supported_origins.insert(entry.first);const auto profile=mechanism_profile(str(hypothesis,"mechanism"));
            if(!profile.empty())round_supported_profiles.insert(profile);
        }
    for(const auto& id:investigation_population_ids) {
        const auto index=index_by_id.find(id);if(index==index_by_id.end())continue;
        const auto* measured=index->second<evidence.scopes.size()?evidence.scopes[index->second].get():nullptr;
        if(!round_supported_profiles.count(branch_for(state_values(measured))))continue;
        round_applicable_ids.insert(id);
        if(!finalize_only&&!attempted.count(id))queue_target(index->second);
    }
    std::map<std::string,std::size_t> requested_branch_count;
    std::set<std::string> residual_seed_ids;
    if(!finalize_only&&representative_groups)for(const auto& group_value:*representative_groups) {
        const auto* members=array(get(group_value,"member_observation_ids"));if(!members)continue;
        const auto* clue=get(group_value,"clue");const auto branch=clue?str(*clue,"branch"):std::string("unknown");
        const auto group_budget_key=str(group_value,"id")+"|"+branch;
        bool has_supported_seed=false;
        for(const auto& member:*members)if(supported_origins.count(string(&member)))has_supported_seed=true;
        if(has_supported_seed)continue;
        std::vector<std::size_t> residual;
        for(const auto& member:*members) {
            const auto id=string(&member);const auto found=index_by_id.find(id);
            if(found!=index_by_id.end()&&target_ids.count(id)&&!attempted.count(id))residual.push_back(found->second);
        }

        std::size_t taken=0;
        for(const auto index:residual) {
            if(taken>=static_cast<std::size_t>(residual_limit))break;
            if(requested_branch_count[group_budget_key]>=static_cast<std::size_t>(residual_limit))break;
            const auto id=ids[index];queue_target(index);
            residual_seed_ids.insert(id);++taken;++requested_branch_count[group_budget_key];
        }
    }
    // Complete a queued root promotion before issuing a separate history review
    // of the same observation; different purposes cannot share a resume handle.
    if(history_rows&&!last_round&&!finalize_only)for(const auto& previous:*history_rows) {
        const auto revision_id=first_string(previous,{"revision_id"});
        const auto* signature=get(previous,"signature");
        if(revision_id.empty()||!signature||!object(signature))continue;
        for(std::size_t index=0;index<scopes.scopes.size();++index) {
            const auto& descriptor=scopes.scopes[index];const auto& observation=descriptor.observation;
            auto side=side_by_index[index];
            if(side.empty())side=observation_side(observation);
            if(side!="target"||observation_metric_kind(observation,descriptor.purpose)!="jank"||
               !history_observation_applicable(observation,*signature))continue;
            const auto id=ids[index];if(id.empty())continue;
            bool already_requested=false;
            for(const auto& extra:evidence.additional)
                if(str(extra.request.identity,"purpose")=="history_review"&&
                   history_review_source_observation(extra.request,scopes,comparisons.deep_investigation_plan)==id&&
                   extra.evidence)already_requested=true;
            if(already_requested||history_requested_observations.count(id)||requested_ids.count(id))continue;
            if(history_requested_count>=static_cast<std::size_t>(history_budget))continue;
            auto request=query_request(descriptor,id,"all");
            request.identity["history_review_schema"]="history-review-observation/1";
            request.identity["history_original_observation_id"]=id;
            request.identity["observation_id"]=history_review_observation_id(
                comparisons.deep_investigation_plan,revision_id,id,descriptor);
            request.identity["selection_hint"]=O{{"selected",false}};
            request.identity["purpose"]="history_review";
            request.identity["side"]="target";
            request.identity["metric_kind"]="jank";
            request.identity["historical_revision_id"]=revision_id;
            request.identity["request_role"]="selected_history_review";
            requested_ids.insert(str(request.identity,"observation_id"));
            output.next_requests.push_back(std::move(request));
            history_requested_observations.insert(id);++history_requested_count;
        }
    }
    const auto* selected_runs=array(get(comparisons.deep_investigation_plan,"selected_history_runs"));
    A selected_history_reviews,persistence_receipts;
    std::set<std::string> history_query_results;
    std::map<std::string,const V*> history_finding_by_observation;
    std::map<std::string,const EvidenceSet::Additional*> history_extra_by_observation;
    for(const auto& extra:evidence.additional)if(str(extra.request.identity,"purpose")=="history_review") {
        const auto id=history_review_source_observation(extra.request,scopes,comparisons.deep_investigation_plan);
        if(id.empty())continue;
        history_query_results.insert(id);history_extra_by_observation.emplace(id,&extra);
        const auto found=requested_findings.find(canonical_request_identity(extra.request.identity).json());
        if(found!=requested_findings.end())history_finding_by_observation.emplace(id,found->second);
    }
    const auto* history_rows_for_review=array(get(comparisons.deep_investigation_plan,"selected_history"));
    const auto dataset_id=str(comparisons.deep_investigation_plan,"history_dataset_id");
    const auto snapshot=str(comparisons.deep_investigation_plan,"history_evidence_snapshot");
    const auto* constraints=get(validation_policy,"constraints");
    if(!constraints)constraints=get(validation_policy,"_constraints");
    bool history_retryable=false;
    if(history_rows_for_review)for(const auto& previous:*history_rows_for_review) {
        check_cancelled(control);
        const auto revision_id=first_string(previous,{"revision_id"});
        const auto problem_id=first_string(previous,{"problem_id"});
        const auto source_run=first_string(previous,{"run_id"});
        const auto* signature=get(previous,"signature");
        if(revision_id.empty()||!signature||!object(signature))continue;
        A applicable_ids,checked_ids;std::set<std::string> refs_seen;A evidence_refs;
        bool retryable=false,rule_semantics_changed=false,query_failed=false,query_pending=false;
        bool supported=false,budget_stopped=false;
        for(std::size_t index=0;index<scopes.scopes.size();++index) {
            const auto& descriptor=scopes.scopes[index];const auto& observation=descriptor.observation;
            auto side=side_by_index[index];
            if(side.empty())side=observation_side(observation);
            if(side!="target"||observation_metric_kind(observation,descriptor.purpose)!="jank"||
               !history_observation_applicable(observation,*signature))continue;
            const auto id=ids[index];if(id.empty())continue;
            if(std::find_if(applicable_ids.begin(),applicable_ids.end(),[&](const V& value){return string(&value)==id;})==applicable_ids.end())
                applicable_ids.emplace_back(id);
            const auto extra=history_extra_by_observation.find(id);
            if(extra==history_extra_by_observation.end()) {
                if(history_requested_count>=static_cast<std::size_t>(history_budget)&&
                   !history_requested_observations.count(id))budget_stopped=true;
                else if(last_round)query_pending=true;
                else query_pending=true;
                continue;
            }
            checked_ids.emplace_back(id);
            if(!extra->second->evidence) {query_failed=true;retryable=true;continue;}
            const auto finding=history_finding_by_observation.find(id);
            if(finding==history_finding_by_observation.end()) {query_pending=true;retryable=true;continue;}
            const V* candidates=array(get(*finding->second,"hypotheses"))?get(*finding->second,"hypotheses"):get(*finding->second,"validation_hypotheses");
            if(const auto* rows=array(candidates))for(const auto& candidate:*rows) {
                if(str(candidate,"status")!="supported"||exact_signature(candidate).empty())continue;
                const auto comparison=history_comparison(history_candidate_identity(candidate,observation),*signature);
                if(comparison=="compatible")rule_semantics_changed=true;
                if(comparison!="exact")continue;
                const auto* candidate_refs=array(get(candidate,"evidence_refs"));
                const auto* finding_refs=array(get(*finding->second,"evidence_refs"));
                for(const auto* group:{candidate_refs,finding_refs})if(group)for(const auto& ref:*group)
                    if(refs_seen.insert(ref.json()).second)evidence_refs.push_back(ref);
                if(!evidence_refs.empty())supported=true;
            }
        }
        std::string reason="mechanism_not_confirmed";
        if(applicable_ids.empty())reason="applicable_observation_missing";
        else if(budget_stopped) {reason="history_query_budget";retryable=true;}
        else if(query_failed)reason="history_query_failed";
        else if(query_pending) {reason=last_round?"population_round_budget_exhausted":"history_investigation_pending";retryable=true;}
        else if(rule_semantics_changed)reason="rule_semantics_require_revalidation";
        if(supported)reason="exact_mechanism_reobserved";
        history_retryable=history_retryable||retryable;
        const auto metric_definition=copy(get(*signature,"metric_definition"));
        O context{{"evidence_snapshot",snapshot},{"metric_definition",metric_definition},
            {"scope",O{{"platform",copy(get(*signature,"platform"))},
                {"application",copy(get(*signature,"application"))}}},
            {"rule_version",copy(get(*signature,"rule_version"))},
            {"query_version","selected-history-review/1"},
            {"budgets",O{{"max_queries",history_budget}}},
            {"constraints",constraints?*constraints:V::object()}};
        const auto request_id=stable_identity("selected-history-review",V(A{V(dataset_id),V(revision_id),V(context)}));
        A checked_values;for(const auto& item:checked_ids)checked_values.push_back(item);
        V refs_value(std::move(evidence_refs));
        V payload=V(O{{"reason",reason},{"checked_observations",V(std::move(checked_values))},
            {"applicable_observations",V(applicable_ids)},
            {"evidence_refs",refs_value},
            {"mechanism_check",O{{"status",supported?V("supported"):V("insufficient")},
                {"mechanism",copy(get(*signature,"mechanism"))},{"complete",false},
                {"evidence_refs",refs_value}}},
            {"absence_is_not_resolution",true}});
        const auto status=supported?std::string("supported"):std::string("insufficient");
        V review=O{{"problem_id",problem_id},{"revision_id",revision_id},{"source_run_id",source_run},
            {"request_id",request_id},{"context",V(context)},{"status",status},{"payload",payload},{"replayed",false}};
        selected_history_reviews.push_back(review);
        if(!retryable&&!cancelled(control))persistence_receipts.emplace_back(O{{"request_id",request_id},
            {"revision_id",revision_id},{"dataset_id",dataset_id},{"context",V(std::move(context))},
            {"status",status},{"payload",std::move(payload)}});
    }
    A selected_run_values;
    if(selected_runs)for(const auto& run:*selected_runs)selected_run_values.push_back(run);
    if(selected_run_values.empty()&&history_rows_for_review) {
        std::set<std::string> seen_runs;
        for(const auto& row:*history_rows_for_review) {
            const auto run=first_string(row,{"run_id"});if(!run.empty()&&seen_runs.insert(run).second)selected_run_values.emplace_back(run);
        }
    }
    const bool history_requested=!selected_run_values.empty();
    const bool has_pending_history=std::any_of(output.next_requests.begin(),output.next_requests.end(),[](const auto& request) {
        return str(request.identity,"purpose")=="history_review";
    });
    const auto history_catalog=history_catalog_coverage(
        get(comparisons.deep_investigation_plan,"selected_history_catalog"),
        get(comparisons.deep_investigation_plan,"selected_history_runs"),history_rows_for_review?get(comparisons.deep_investigation_plan,"selected_history"):nullptr);
    V selected_history_review=V(O{{"version","selected-history-review/1"},
        {"status",!history_requested?V("not_requested"):(has_pending_history||history_retryable)?V("pending"):
            history_catalog_complete(history_catalog)?V("checked"):V("unknown")},
        {"selected_runs",V(std::move(selected_run_values))},{"reviews",V(std::move(selected_history_reviews))},
        {"queries",static_cast<std::int64_t>(history_query_results.size())},{"max_queries",history_budget},
        {"persistence_requests",V(std::move(persistence_receipts))}});
    if(history_requested) {
        selected_history_review["catalog_coverage"]=history_catalog;
        selected_history_review["status_scope"]="catalog_coverage_and_review_attempts";
        selected_history_review["absence_is_not_resolution"]=true;
    }
    const bool terminal=output.next_requests.empty();
    output.complete=terminal;
    A requested_value;for(const auto& id:requested_ids)requested_value.emplace_back(id);
    validation["rounds"]=V(A{O{{"round",round+1},{"seed_observation_ids",V(requested_value)},
        {"hypotheses_total",static_cast<std::int64_t>(hypotheses.size())},
        {"explained_frames",explained_target},{"residual_frames",static_cast<std::int64_t>(target_ids.size()-explained.size())},
        {"stop_reason",output.next_requests.empty()?V("no_unqueried_residual_representatives"):V()}}});

    A comparison_rows;
    for(const auto& item:comparisons.items)if(comparisons.operation_inventory.at("operation_page_enabled").null()&&item.target_scope<ids.size())
        comparison_rows.emplace_back(O{{"target_observation_id",ids[item.target_scope]},
            {"comparison",item.comparison}});
    std::map<std::string,std::set<std::string>> target_membership;
    std::map<std::string,std::map<std::string,std::int64_t>> impact_by_observation;
    std::map<std::pair<std::string,std::string>,std::string> status_by_hypothesis_observation;
    if(const auto* rows=array(get(validation,"matrix")))for(const auto& row:*rows) {
        const auto hid=first_string(row,{"hypothesis_id"}),id=first_string(row,{"observation_id"});
        const auto status=str(row,"status"),side=str(row,"side");
        if(hid.empty()||id.empty())continue;
        status_by_hypothesis_observation[{hid,id}]=status;
        if(status=="supported"&&side=="target"&&complete_hypothesis_ids.count(hid)) {
            if(target_ids.count(id)) {
                target_membership[id].insert(hid);
                if(const auto amount=int_at(row,"impact_duration_ns"))
                    impact_by_observation[id][hid]=*amount;
            }
        }
    }
    std::map<std::string,std::set<std::string>> target_to_baselines,baseline_to_targets;
    for(const auto& row:comparison_rows) {
        const auto id=first_string(row,{"target_observation_id"});
        const auto* comparison=get(row,"comparison");if(id.empty()||!comparison)continue;
        auto baseline_ids=unique_strings(get(*comparison,"baseline_observation_ids"));
        if(const auto singular=first_string(*comparison,{"baseline_observation_id"});!singular.empty())baseline_ids.push_back(singular);
        for(const auto& baseline_id:baseline_ids) {
            target_to_baselines[id].insert(baseline_id);baseline_to_targets[baseline_id].insert(id);
        }
    }
    A problem_rows,primary_assignments;std::set<std::string> explained_union;
    for(const auto& item:target_membership)explained_union.insert(item.first);
    const auto* validation_hypotheses=array(get(validation,"hypotheses"));
    if(validation_hypotheses)for(const auto& hypothesis:*validation_hypotheses) {
        const auto hid=first_string(hypothesis,{"id"});
        if(hid.empty()||!complete_hypothesis_ids.count(hid))continue;
        auto targets=unique_strings(get(hypothesis,"target_supported_observation_ids"));
        targets.erase(std::remove_if(targets.begin(),targets.end(),[&](const auto& id){return !target_ids.count(id);}),targets.end());
        const auto baselines=unique_strings(get(hypothesis,"baseline_supported_observation_ids"));
        A new_ids,persistent_ids,unmatched_ids,unknown_ids,improved_ids,unknown_improvement_ids;
        std::vector<std::int64_t> impacts;std::int64_t exclusive=0,overlap=0;
        for(const auto& id:targets) {
            const auto refs=target_to_baselines[id];
            if(refs.empty())unmatched_ids.emplace_back(id);
            else {
                bool any_supported=false,all_refuted=true;
                for(const auto& ref:refs) {
                    any_supported=any_supported||std::find(baselines.begin(),baselines.end(),ref)!=baselines.end();
                    const auto status=status_by_hypothesis_observation[{hid,ref}];
                    if(status!="refuted"&&status!="not_applicable")all_refuted=false;
                }
                if(any_supported)persistent_ids.emplace_back(id);
                else if(all_refuted)new_ids.emplace_back(id);
                else unknown_ids.emplace_back(id);
            }
            const auto membership=target_membership.find(id);
            if(membership!=target_membership.end()&&membership->second.size()==1)++exclusive;else ++overlap;
            const auto values=impact_by_observation.find(id);
            if(values!=impact_by_observation.end()) {
                const auto amount=values->second.find(hid);
                if(amount!=values->second.end())impacts.push_back(amount->second);
            }
        }
        for(const auto& id:baselines) {
            const auto linked=baseline_to_targets[id];if(linked.empty())continue;
            bool all_improved=true;bool any_target=false;
            bool linked_target_supported=false;
            for(const auto& target:linked) {
                any_target=true;const auto status=status_by_hypothesis_observation[{hid,target}];
                if(status!="refuted"&&status!="not_applicable")all_improved=false;
                if(std::find(targets.begin(),targets.end(),target)!=targets.end())linked_target_supported=true;
            }
            if(any_target&&all_improved)improved_ids.emplace_back(id);
            else if(any_target&&!linked_target_supported)unknown_improvement_ids.emplace_back(id);
        }
        const auto impact_known=static_cast<std::int64_t>(impacts.size());
        const auto impact_total=static_cast<std::int64_t>(targets.size());
        const bool impact_complete=impact_known==impact_total&&impact_total>0;
        const auto median_impact=impact_complete?V(median(std::move(impacts))):V();
        auto problem=O{{"hypothesis_id",hid},{"signature_key",copy(get(hypothesis,"signature_key"))},
            {"title",copy(get(hypothesis,"title"))},{"mechanism",copy(get(hypothesis,"mechanism"))},
            {"target_affected_frames",static_cast<std::int64_t>(targets.size())},
            {"baseline_affected_frames",static_cast<std::int64_t>(baselines.size())},
            {"median_impact_ns",median_impact},
            {"impact_coverage",O{{"known",impact_known},{"total",impact_total},{"complete",impact_complete}}},
            {"new_frames",static_cast<std::int64_t>(new_ids.size())},
            {"persistent_frames",static_cast<std::int64_t>(persistent_ids.size())},
            {"improved_frames",static_cast<std::int64_t>(improved_ids.size())},
            {"unknown_transition_frames",static_cast<std::int64_t>(unknown_ids.size())},
            {"unknown_improvement_frames",static_cast<std::int64_t>(unknown_improvement_ids.size())},
            {"unmatched_frames",static_cast<std::int64_t>(unmatched_ids.size())},
            {"exclusive_frames",exclusive},{"overlap_frames",overlap},{"primary_frames",0},
            {"new_observation_ids",V(std::move(new_ids))},{"persistent_observation_ids",V(std::move(persistent_ids))},
            {"improved_observation_ids",V(std::move(improved_ids))},
            {"unknown_transition_observation_ids",V(std::move(unknown_ids))},
            {"unknown_improvement_observation_ids",V(std::move(unknown_improvement_ids))},
            {"unmatched_observation_ids",V(std::move(unmatched_ids))},
            {"target_observation_ids",copy(get(hypothesis,"target_supported_observation_ids"))},
            {"baseline_observation_ids",copy(get(hypothesis,"baseline_supported_observation_ids"))}};
        problem_rows.emplace_back(std::move(problem));
    }
    for(const auto& [id,members]:target_membership) {
        auto winner=members.begin();std::int64_t best=0;bool best_known=false;
        for(auto candidate=members.begin();candidate!=members.end();++candidate) {
            std::optional<std::int64_t> amount;
            if(const auto row=impact_by_observation.find(id);row!=impact_by_observation.end())
                if(const auto value=row->second.find(*candidate);value!=row->second.end())amount=value->second;
            const bool known=amount.has_value();
            if((known&&!best_known)||(known==best_known&&known&&*amount>best)||
                    (known==best_known&&(!known||*amount==best)&&*candidate>*winner)) {
                best=known?*amount:0;best_known=known;winner=candidate;
            }
        }
        primary_assignments.emplace_back(O{{"observation_id",id},{"hypothesis_id",*winner}});
        if(validation_hypotheses)for(const auto& hypothesis:*validation_hypotheses)
            if(first_string(hypothesis,{"id"})==*winner) {
                // `primary_frames` is assigned after per-row construction below.
                for(auto& problem:problem_rows)if(first_string(problem,{"hypothesis_id"})==*winner)
                    problem["primary_frames"]=int_at(problem,"primary_frames").value_or(0)+1;
                break;
            }
    }
    std::stable_sort(problem_rows.begin(),problem_rows.end(),[](const V& a,const V& b) {
        const auto an=int_at(a,"new_frames").value_or(0),bn=int_at(b,"new_frames").value_or(0);
        if(an!=bn)return an>bn;
        const auto ac=int_at(a,"target_affected_frames").value_or(0),bc=int_at(b,"target_affected_frames").value_or(0);
        if(ac!=bc)return ac>bc;
        const auto ap=int_at(a,"primary_frames").value_or(0),bp=int_at(b,"primary_frames").value_or(0);
        if(ap!=bp)return ap>bp;
        return str(a,"title")<str(b,"title");
    });
    A unexplained_support_ids;for(const auto& id:target_ids)if(!explained_union.count(id))unexplained_support_ids.emplace_back(id);
    const auto support_overlap=static_cast<std::int64_t>(std::count_if(target_membership.begin(),target_membership.end(),
        [](const auto& item){return item.second.size()>1;}));
    const auto explained_and_unexplained=static_cast<std::int64_t>(explained_union.size()+unexplained_support_ids.size());
    V attribution=V(O{{"schema","impact-attribution/2"},{"problems",V(std::move(problem_rows))},
        {"target_jank_frames",static_cast<std::int64_t>(target_ids.size())},
        {"explained_union_frames",static_cast<std::int64_t>(explained_union.size())},
        {"unexplained_frames",static_cast<std::int64_t>(unexplained_support_ids.size())},
        {"unexplained_target_observation_ids",V(std::move(unexplained_support_ids))},
        {"overlap_frames",support_overlap},
        {"accounting_complete",explained_and_unexplained==static_cast<std::int64_t>(target_ids.size())},
        {"primary_assignment",V(std::move(primary_assignments))}});
    A uncovered_pattern_ids;for(const auto& id:target_ids)uncovered_pattern_ids.emplace_back(id);
    V pattern_attribution=V(O{{"schema","cross-frame-pattern-impact/1"},{"status","insufficient_signature_evidence"},
        {"patterns",V::array()},
        {"target_jank_frames",static_cast<std::int64_t>(target_ids.size())},
        {"covered_union_frames",0},{"uncovered_frames",static_cast<std::int64_t>(target_ids.size())},
        {"coverage_ratio",0.0},
        {"reason","cross_frame_pattern_candidates_not_provided"},
        {"uncovered_observation_ids",V(std::move(uncovered_pattern_ids))}});
    A groups,formal_groups;
    std::set<std::string> grouped_targets;
    if(const auto* rows=array(get(validation,"hypotheses")))for(const auto& hypothesis:*rows) {
        const auto* supported=array(get(hypothesis,"target_supported_observation_ids"));
        if(!supported||supported->empty())continue;
        A selected_support;
        for(const auto& item:*supported)if(target_ids.count(string(&item)))selected_support.push_back(item);
        if(selected_support.empty())continue;
        const auto selected_count=static_cast<std::int64_t>(selected_support.size());
        auto group=O{{"id",copy(get(hypothesis,"id"))},{"name",copy(get(hypothesis,"title"))},
            {"cause",copy(get(hypothesis,"title"))},
            {"mechanism",copy(get(hypothesis,"mechanism"))},{"signature_key",copy(get(hypothesis,"signature_key"))},
            {"status",truthy(get(hypothesis,"validation_complete"))?V("supported"):V("insufficient")},
            {"affected_observation_ids",V(std::move(selected_support))},{"affected_frames",selected_count},
            {"validation_complete",copy(get(hypothesis,"validation_complete"))}};
        for(const auto& item:*supported)if(target_ids.count(string(&item)))grouped_targets.insert(string(&item));
        groups.emplace_back(group);
        if(truthy(get(hypothesis,"validation_complete")))formal_groups.emplace_back(std::move(group));
    }
    A unexplained_group_ids;
    for(const auto& id:target_ids)if(!grouped_targets.count(id))unexplained_group_ids.emplace_back(id);
    const bool grouping_accounted=grouped_targets.size()+unexplained_group_ids.size()==target_ids.size();
    A scope_views;
    std::map<std::size_t,const ComparisonItem*> comparison_by_scope;
    for(const auto& item:comparisons.items)comparison_by_scope[item.target_scope]=&item;
    std::map<std::size_t,const V*> binding_by_scope;
    if(const auto* bindings=array(&comparisons.operation_bindings))for(const auto& binding:*bindings) {
        const auto index=int_at(binding,"scope_index");if(index&&*index>=0)binding_by_scope[static_cast<std::size_t>(*index)]=&binding;
    }
    for(std::size_t i=0;i<scopes.scopes.size();++i) {
        if((i&127u)==0)check_cancelled(control);
        const auto& descriptor=scopes.scopes[i];const auto& observation=descriptor.observation;
        const auto id=observation_id(observation);const auto* measured=i<evidence.scopes.size()?evidence.scopes[i].get():nullptr;
        auto view_side=side_by_index[i];if(view_side.empty())view_side=observation_side(observation);
        if(view_side.empty())view_side=first_string(metric_payload(observation),{"side","population_side"});
        O view{{"scope_index",static_cast<std::int64_t>(i)},
            {"observation_id",id.empty()?V():V(id)},
            {"source_id",observation_source_id(observation)},
            {"source_index",static_cast<std::int64_t>(descriptor.source_index)},
            {"thread_id",descriptor.tid},{"start_ns",descriptor.start_ns},{"end_ns",descriptor.end_ns},
            {"side",view_side},{"metric_kind",observation_metric_kind(observation,descriptor.purpose)},
            {"scope",copy(observation_scope(observation))},{"selected",observation_selected(observation)},
            {"metric_definition_id",copy(get(metric_payload(observation),"metric_definition_id"))},
            {"measurement_status",!measured?V("unavailable"):measured->unknown_ns?V("partial"):V("measured")}};
        if(measured)view["measurement"]=V(O{{"states_ns",V(O{{"running",measured->states_ns[0]},
            {"runnable",measured->states_ns[1]},{"sleep",measured->states_ns[2]},
            {"d",measured->states_ns[3]},{"io",measured->states_ns[4]}})},
            {"unknown_ns",measured->unknown_ns}});
        if(measured)if(const auto* resources=get(measured->metadata,"resource_measurements"))
            view["resource_measurements"]=*resources;
        if(const auto found=comparison_by_scope.find(i);found!=comparison_by_scope.end())view["comparison"]=found->second->comparison;
        if(const auto found=binding_by_scope.find(i);found!=binding_by_scope.end())view["operation_binding"]=*found->second;
        if(measured) {
            const auto profile=str(measured->metadata,"profile");
            // A full fact query may be shared with a shallow observation. Only
            // its actual investigated finding can establish deep analysis.
            view["analysis_depth"]="shallow";
            if(!profile.empty())view["query_profile"]=profile;
        }
        if(const auto found=finding_by_id.find(id);found!=finding_by_id.end()) {
            view["primary_conclusion"]=copy(get(*found->second,"primary_conclusion"));
            view["hypotheses"]=copy(get(*found->second,"hypotheses"));
            const auto depth=str(*found->second,"analysis_depth");
            if(depth=="deep"||depth=="shallow")view["analysis_depth"]=depth;
            if(const auto* profile=get(*found->second,"query_profile"))view["query_profile"]=*profile;
        }
        scope_views.emplace_back(std::move(view));
    }
    const auto* planned_controls=array(get(comparisons.deep_investigation_plan,"normal_control_observations"));
    if(planned_controls)for(const auto& control:*planned_controls) {
        auto view=control;
        // A planned depth is not proof that its query completed.
        view["analysis_depth"]=V();view["query_profile"]=V();
        const auto id=first_string(control,{"observation_id"});
        const EvidenceSet::Additional* extra=nullptr;
        for(const auto& item:evidence.additional)
            if(str(item.request.identity,"purpose")=="normal_control"&&
               str(item.request.identity,"observation_id")==id) {extra=&item;break;}
        if(extra) {
            view["request_identity"]=extra->request.identity;
            view["measurement_status"]=!extra->evidence?V("unavailable"):
                extra->evidence->unknown_ns?V("partial"):V("measured");
            const auto finding=requested_findings.find(canonical_request_identity(extra->request.identity).json());
            if(finding!=requested_findings.end()) {
                view["hypotheses"]=copy(get(*finding->second,"hypotheses"));
                view["validation_hypotheses"]=copy(get(*finding->second,"validation_hypotheses"));
                view["investigation_status"]="completed";
            } else view["investigation_status"]="not_investigated";
        } else {
            view["measurement_status"]="pending";
            view["investigation_status"]="pending";
        }
        view["role"]="normal_control";
        if(extra&&extra->evidence) {
            if(const auto* resources=get(extra->evidence->metadata,"resource_measurements"))
                view["resource_measurements"]=*resources;
            const auto profile=str(extra->evidence->metadata,"profile");
            // Facts alone do not establish a deep investigation. The actual
            // investigated finding below may independently establish its depth.
            view["analysis_depth"]="shallow";
            if(!profile.empty())view["query_profile"]=profile;
            const auto finding=requested_findings.find(canonical_request_identity(extra->request.identity).json());
            if(finding!=requested_findings.end()) {
                const auto depth=str(*finding->second,"analysis_depth");
                if(depth=="deep"||depth=="shallow")view["analysis_depth"]=depth;
            }
        }
        scope_views.emplace_back(std::move(view));
    }
    // Baseline references are measured requests, not selected target scopes.
    std::map<std::string,const EvidenceSet::Additional*> baseline_measurements;
    for(const auto& extra:evidence.additional) {
        if(str(extra.request.identity,"purpose")!="baseline_frame_reference")continue;
        const auto id=str(extra.request.identity,"observation_id");if(id.empty())continue;
        const auto previous=baseline_measurements.find(id);
        if(previous==baseline_measurements.end()||extra.request.profile=="all")baseline_measurements[id]=&extra;
    }
    for(const auto& entry:baseline_measurements) {
        const auto& extra=*entry.second;auto view=extra.request.identity;
        view["analysis_depth"]=V();view["query_profile"]=V();
        view["observation_id"]=entry.first;view["side"]="baseline";
        view["metric_kind"]="jank_reference";view["role"]="baseline_reference";
        view["selected"]=false;view["source_index"]=static_cast<std::int64_t>(extra.request.source_index);
        if(extra.evidence) {
            const auto profile=str(extra.evidence->metadata,"profile");
            // Facts alone do not establish a deep investigation. The actual
            // investigated finding below may independently establish its depth.
            view["analysis_depth"]="shallow";
            if(!profile.empty())view["query_profile"]=profile;
        }
        view["request_identity"]=extra.request.identity;
        view["measurement_status"]=!extra.evidence?V("unavailable"):
            extra.evidence->unknown_ns?V("partial"):V("measured");
        if(extra.evidence)view["measurement"]=V(O{{"states_ns",V(O{
            {"running",extra.evidence->states_ns[0]},{"runnable",extra.evidence->states_ns[1]},
            {"sleep",extra.evidence->states_ns[2]},{"d",extra.evidence->states_ns[3]},
            {"io",extra.evidence->states_ns[4]}})},{"unknown_ns",extra.evidence->unknown_ns}});
        if(extra.evidence)if(const auto* resources=get(extra.evidence->metadata,"resource_measurements"))
            view["resource_measurements"]=*resources;
        const auto found=requested_findings.find(canonical_request_identity(extra.request.identity).json());
        if(found!=requested_findings.end()) {
            view["primary_conclusion"]=copy(get(*found->second,"primary_conclusion"));
            view["hypotheses"]=copy(get(*found->second,"hypotheses"));
            if(extra.evidence) {
                const auto depth=str(*found->second,"analysis_depth");
                if(depth=="deep"||depth=="shallow")view["analysis_depth"]=depth;
            }
        }
        scope_views.emplace_back(std::move(view));
    }
    const auto population_key=[](const V& view) {
        const auto* scope=get(view,"scope");const auto source=first_string(view,{"source_id"});
        O identity;
        const auto platform=scope?first_string(*scope,{"platform"}):std::string();
        const auto application=scope?first_string(*scope,{"application","application_name","app_name"}):std::string();
        identity["platform"]=platform.empty()?V("unknown-source:"+source):V(platform);
        identity["application"]=application.empty()?V("unknown-source:"+source):V(application);
        if(scope)for(const auto* field:{"process_role","thread_role"})
            if(has(*scope,field))identity[field]=copy(get(*scope,field));
        if(has(view,"metric_definition_id")&&!copy(get(view,"metric_definition_id")).null())
            identity["metric_definition_id"]=copy(get(view,"metric_definition_id"));
        return V(std::move(identity)).json();
    };
    std::map<std::string,const V*> view_by_id;
    std::map<std::string,std::set<std::string>> target_population_by_scope;
    std::map<std::string,std::vector<const V*>> control_views_by_scope;
    for(const auto& view:scope_views) {
        const auto id=first_string(view,{"observation_id"});if(!id.empty())view_by_id[id]=&view;
        const auto key=population_key(view);
        if(str(view,"side")=="target"&&str(view,"metric_kind")=="jank"&&target_ids.count(id))
            target_population_by_scope[key].insert(id);
        if(str(view,"side")=="target"&&str(view,"metric_kind")=="jank_control")
            control_views_by_scope[key].push_back(&view);
    }
    std::map<std::pair<std::string,std::string>,std::string> validation_status;
    if(const auto* rows=array(get(validation,"matrix")))for(const auto& row:*rows) {
        const auto hypothesis=first_string(row,{"hypothesis_id"}),id=first_string(row,{"observation_id"});
        if(!hypothesis.empty()&&!id.empty())validation_status[{hypothesis,id}]=str(row,"status");
    }
    struct PatternGroup {const V* hypothesis=nullptr;std::set<std::string> members;};
    std::map<std::string,PatternGroup> repeated_mechanisms;
    if(const auto* rows=array(get(validation,"hypotheses")))for(const auto& hypothesis:*rows) {
        const auto hypothesis_id=first_string(hypothesis,{"id"});
        if(hypothesis_id.empty()||!complete_hypothesis_ids.count(hypothesis_id))continue;
        for(const auto& id:unique_strings(get(hypothesis,"target_supported_observation_ids"))) {
            const auto view=view_by_id.find(id);if(view==view_by_id.end())continue;
            const auto scope_key=population_key(*view->second);
            auto& group=repeated_mechanisms[hypothesis_id+"|"+scope_key];
            group.hypothesis=&hypothesis;group.members.insert(id);
        }
    }
    A cross_frame_patterns;
    for(const auto& [group_key,group]:repeated_mechanisms) {
        (void)group_key;
        if(!group.hypothesis||group.members.size()<2)continue;
        const auto hypothesis_id=first_string(*group.hypothesis,{"id"});
        const auto first_view=view_by_id.find(*group.members.begin());if(first_view==view_by_id.end())continue;
        const auto key=population_key(*first_view->second);
        const auto population=target_population_by_scope.find(key);
        A members,representatives,unverified,counterexamples,unverified_controls;
        std::vector<std::int64_t> impacts;
        for(const auto& id:group.members) {
            members.emplace_back(id);
            const auto matrix_status=validation_status[{hypothesis_id,id}];
            if(matrix_status!="supported")unverified.emplace_back(id);
            if(const auto* rows=array(get(validation,"matrix")))for(const auto& row:*rows)
                if(first_string(row,{"hypothesis_id"})==hypothesis_id&&first_string(row,{"observation_id"})==id)
                    if(const auto impact=int_at(row,"impact_duration_ns"))impacts.push_back(*impact);
        }
        for(auto it=group.members.begin();it!=group.members.end()&&representatives.size()<3;++it)
            representatives.emplace_back(*it);
        const auto controls=control_views_by_scope.find(key);
        std::int64_t checked_controls=0,supported_controls=0;
        if(controls!=control_views_by_scope.end())for(const auto* control:controls->second) {
            const auto id=first_string(*control,{"observation_id"});
            const auto status=validation_status[{hypothesis_id,id}];
            if(status=="supported") {counterexamples.emplace_back(id);++supported_controls;++checked_controls;}
            else if(status=="refuted"||status=="not_applicable")++checked_controls;
            else if(!id.empty())unverified_controls.emplace_back(id);
        }
        const auto planned_count=static_cast<std::int64_t>(controls==control_views_by_scope.end()?0:controls->second.size());
        const bool control_missing=planned_count==0&&integer(get(comparisons.deep_investigation_plan,
            "max_normal_control_frames_per_source")).value_or(16)>0;
        const bool complete=unverified.empty()&&unverified_controls.empty()&&counterexamples.empty()&&!control_missing;
        const auto total=population==target_population_by_scope.end()?static_cast<std::int64_t>(group.members.size()):
            static_cast<std::int64_t>(population->second.size());
        const auto impact_known=static_cast<std::int64_t>(impacts.size());
        const auto impact_total=static_cast<std::int64_t>(group.members.size());
        const bool impact_complete=impact_known==impact_total&&impact_total>0;
        const auto median_impact=impact_complete?V(median(std::move(impacts))):V();
        const V impact_coverage=O{{"known",impact_known},{"total",impact_total},{"complete",impact_complete}};
        const auto control_rate=checked_controls?static_cast<double>(supported_controls)/checked_controls:0.0;
        const auto target_rate=static_cast<double>(group.members.size())/std::max<std::int64_t>(1,total);
        const auto signature=copy(get(*group.hypothesis,"signature"));
        A member_values;for(const auto& id:group.members)member_values.emplace_back(id);
        O business_labels;
        const auto* label_scope=get(*first_view->second,"scope");
        if(label_scope)for(const auto* field:{"application","application_name","app_name","platform",
                "process_role","thread_role","test_case_name","test_case"})
            if(has(*label_scope,field))business_labels[field]=copy(get(*label_scope,field));
        const auto pattern_id=stable_identity("cross-frame-root-cause",V(A{V("cross-frame-root-cause/2"),
            V(key),V(exact_signature(*group.hypothesis)),signature,V(member_values)}));
        V pattern=O{{"id",pattern_id},{"analysis_purpose","cross_frame_anomaly_discovery"},
            {"kind","repeated_root_cause"},{"title",copy(get(*group.hypothesis,"title"))},
            {"hypothesis_id",hypothesis_id},{"business_labels",V(std::move(business_labels))},
            {"status",complete?V("confirmed"):V("candidate")},{"reportable",complete},
            {"scope",copy(get(*first_view->second,"scope"))},
            {"affected_observation_ids",V(member_values)},
            {"affected_frames",static_cast<std::int64_t>(group.members.size())},
            {"population_frames",total},{"coverage_ratio",static_cast<double>(group.members.size())/std::max<std::int64_t>(1,total)},
            {"impact_coverage",impact_coverage},
            {"target",O{{"frames",static_cast<std::int64_t>(group.members.size())},
                {"median_impact_ns",median_impact},{"impact_coverage",impact_coverage}}},
            {"baseline",V()},{"delta",V()},
            {"evidence",O{{"mechanism",copy(get(*group.hypothesis,"mechanism"))},
                {"validation","same_cause_across_frames"},{"median_impact_ns",median_impact},
                {"impact_coverage",impact_coverage},
                {"signature_key",copy(get(*group.hypothesis,"signature_key"))}}},
            {"representative_observation_ids",V(std::move(representatives))},
            {"explanation",O{{"mechanism",copy(get(*group.hypothesis,"mechanism"))},
                {"supported_frames",static_cast<std::int64_t>(group.members.size())},
                {"observation_ids",V(member_values)},{"hypothesis",*group.hypothesis}}},
            {"unverified_observation_ids",V(std::move(unverified))},
            {"counterexample_observation_ids",V(std::move(counterexamples))},
            {"unverified_control_observation_ids",V(std::move(unverified_controls))},
            {"normal_control_coverage",O{{"status",control_missing?V("not_available"):planned_count==0?V("not_requested"):
                checked_controls==planned_count?V("complete"):V("partial")},
                {"planned",planned_count},{"checked",checked_controls},{"supported",supported_controls}}},
            {"counterexample_validation",O{{"status",checked_controls?V("measured"):V("insufficient")},
                {"target_rate",target_rate},{"normal_control_rate",checked_controls?V(control_rate):V()},
                {"relative_risk",checked_controls&&control_rate>0?V(target_rate/control_rate):V()},
                {"target_observations",static_cast<std::int64_t>(group.members.size())},
                {"normal_control_observations",checked_controls}}}};
        cross_frame_patterns.push_back(std::move(pattern));
    }
    if(const auto* candidates=array(get(comparisons.population_discovery,"candidates")))
        for(const auto& candidate:*candidates)if(str(candidate,"status")=="investigate"&&
            int_at(candidate,"affected_frames").value_or(0)>=2) {
            cross_frame_patterns.emplace_back(O{{"id","population-clue:"+first_string(candidate,{"id"})},
                {"analysis_purpose","cross_frame_anomaly_discovery"},{"kind","population_anomaly_candidate"},
                {"title","跨帧状态/函数候选"},{"status","candidate"},{"reportable",false},
                {"scope",copy(get(candidate,"scope"))},
                {"affected_observation_ids",copy(get(candidate,"member_observation_ids"))},
                {"affected_frames",copy(get(candidate,"affected_frames"))},
                {"evidence",O{{"source","population_discovery"},{"candidate_id",copy(get(candidate,"id"))},
                    {"clue",copy(get(candidate,"clue"))}}}});
        }
    A pattern_impact_rows;std::set<std::string> pattern_covered;
    std::map<std::string,std::set<std::string>> pattern_membership;
    std::map<std::string,std::map<std::string,std::int64_t>> pattern_impact_by_observation;
    std::map<std::string,std::string> pattern_hypothesis;
    for(auto& pattern:cross_frame_patterns)if(truthy(get(pattern,"reportable"))) {
        const auto id=first_string(pattern,{"id"});
        const auto hypothesis_id=first_string(pattern,{"hypothesis_id"});
        if(!hypothesis_id.empty())pattern_hypothesis[id]=hypothesis_id;
        const auto affected=unique_strings(get(pattern,"affected_observation_ids"));
        for(const auto& observation_id:affected)if(target_ids.count(observation_id)) {
            pattern_covered.insert(observation_id);
            pattern_membership[observation_id].insert(id);
            if(!hypothesis_id.empty()) {
                const auto impacts=impact_by_observation.find(observation_id);
                if(impacts!=impact_by_observation.end()) {
                    const auto value=impacts->second.find(hypothesis_id);
                    if(value!=impacts->second.end())pattern_impact_by_observation[observation_id][id]=value->second;
                }
            }
        }
    }
    for(auto& pattern:cross_frame_patterns)if(truthy(get(pattern,"reportable"))) {
        const auto id=first_string(pattern,{"id"});
        const auto affected=unique_strings(get(pattern,"affected_observation_ids"));A selected;
        for(const auto& observation_id:affected)if(target_ids.count(observation_id))selected.emplace_back(observation_id);
        std::int64_t exclusive=0,overlap=0;
        for(const auto& item:selected) {
            const auto& memberships=pattern_membership[string(&item)];
            if(memberships.size()==1)++exclusive;else ++overlap;
        }
        std::int64_t primary=0;
        for(const auto& item:selected) {
            const auto observation_id=string(&item);const auto memberships=pattern_membership.find(observation_id);
            if(memberships==pattern_membership.end())continue;
            auto winner=memberships->second.begin();std::int64_t winner_impact=0;bool winner_known=false;
            for(auto candidate=memberships->second.begin();candidate!=memberships->second.end();++candidate) {
                std::optional<std::int64_t> amount;
                if(const auto impact_rows=pattern_impact_by_observation.find(observation_id);
                        impact_rows!=pattern_impact_by_observation.end())
                    if(const auto value=impact_rows->second.find(*candidate);value!=impact_rows->second.end())
                        amount=value->second;
                const bool known=amount.has_value();
                if((known&&!winner_known)||(known==winner_known&&known&&*amount>winner_impact)||
                        (known==winner_known&&(!known||*amount==winner_impact)&&*candidate>*winner)) {
                    winner=candidate;winner_impact=known?*amount:0;winner_known=known;
                }
            }
            if(*winner==id)++primary;
        }
        V impact_row=O{{"pattern_id",id},{"title",copy(get(pattern,"title"))},{"kind",copy(get(pattern,"kind"))},
            {"affected_jank_frames",static_cast<std::int64_t>(selected.size())},
            {"exclusive_frames",exclusive},{"overlap_frames",overlap},{"primary_frames",primary},
            {"affected_observation_ids",V(std::move(selected))}};
        pattern["impact_attribution"]=impact_row;pattern_impact_rows.push_back(std::move(impact_row));
    }
    A pattern_uncovered;for(const auto& id:target_ids)if(!pattern_covered.count(id))pattern_uncovered.emplace_back(id);
    pattern_attribution=V(O{{"schema","cross-frame-pattern-impact/1"},
        {"status",pattern_impact_rows.empty()?V("insufficient_signature_evidence"):V("measured")},
        {"patterns",V(std::move(pattern_impact_rows))},{"target_jank_frames",static_cast<std::int64_t>(target_ids.size())},
        {"covered_union_frames",static_cast<std::int64_t>(pattern_covered.size())},
        {"uncovered_frames",static_cast<std::int64_t>(target_ids.size()-pattern_covered.size())},
        {"coverage_ratio",static_cast<double>(pattern_covered.size())/std::max<std::size_t>(1,target_ids.size())},
        {"overlap_frames",static_cast<std::int64_t>(std::count_if(pattern_membership.begin(),pattern_membership.end(),
            [](const auto& row){return row.second.size()>1;}))},
        {"uncovered_observation_ids",V(std::move(pattern_uncovered))}});
    std::int64_t known_target=0;
    for(std::size_t i=0;i<scopes.scopes.size();++i)
        if(target_ids.count(ids[i])&&i<evidence.scopes.size()&&evidence.scopes[i])++known_target;
    const bool query_gaps=std::any_of(scopes.scopes.begin(),scopes.scopes.end(),[&](const auto& descriptor) {
        const auto id=observation_id(descriptor.observation);if(!target_ids.count(id))return false;
        const auto found=index_by_id.find(id);return found==index_by_id.end()||found->second>=evidence.scopes.size()||!evidence.scopes[found->second];
    });
    const bool comparison_gaps=std::any_of(comparisons.items.begin(),comparisons.items.end(),[](const auto& item) {
        const auto status=str(item.comparison,"status");
        return (status=="paired"||status=="cohort")&&
            (str(item.comparison,"measurement_status")=="target_measurement_unavailable"||
             str(item.comparison,"measurement_status")=="baseline_measurement_unavailable"||
             str(item.comparison,"measurement_coverage")=="partial");
    });
    const auto result_status=(explained.size()==target_ids.size()&&!query_gaps&&!comparison_gaps)?"complete":"partial";
    V coverage=V(O{{"target_jank_frames",static_cast<std::int64_t>(target_ids.size())},
        {"explained_target_frames",explained_target},{"unexplained_target_frames",static_cast<std::int64_t>(target_ids.size()-explained.size())},
        {"known_scope_frames",known_target},{"query_gaps",query_gaps},
        {"comparison_gaps",comparison_gaps},
        {"ratio",static_cast<double>(explained_target)/std::max<std::size_t>(1,target_ids.size())},
        {"status",result_status}});
    V grouping_coverage=V(O{{"target_jank_frames",static_cast<std::int64_t>(target_ids.size())},
        {"grouped_frames",static_cast<std::int64_t>(grouped_targets.size())},
        {"unexplained_frames",static_cast<std::int64_t>(unexplained_group_ids.size())},
        {"unexplained_observation_ids",V(std::move(unexplained_group_ids))},
        {"accounting_complete",grouping_accounted}});
    A request_ledger;std::set<std::string> materialized_deep_ids;
    for(const auto& item:evidence.additional) {
        A ranges;for(const auto& range:item.request.ranges)
            ranges.emplace_back(O{{"thread_id",range.tid},{"start_ns",range.start_ns},{"end_ns",range.end_ns}});
        const auto id=str(item.request.identity,"observation_id");
        if(item.evidence&&!id.empty()&&str(item.request.identity,"purpose")!="history_review") {
            const auto finding=requested_findings.find(canonical_request_identity(item.request.identity).json());
            if(finding!=requested_findings.end()&&str(*finding->second,"analysis_depth")=="deep")
                materialized_deep_ids.insert(id);
        }
        request_ledger.emplace_back(O{{"observation_id",id.empty()?V():V(id)},
            {"source_index",static_cast<std::int64_t>(item.request.source_index)},
            {"thread_id",item.request.tid},{"profile",item.request.profile},
            {"ranges",V(std::move(ranges))},
            {"status",!item.evidence?V("unavailable"):item.evidence->unknown_ns?V("partial"):V("measured")},
            {"unknown_ns",item.evidence?V(item.evidence->unknown_ns):V()},
            {"coverage",item.evidence?copy(get(item.evidence->metadata,"coverage")):V()}});
    }
    for(const auto& entry:finding_by_id)if(str(*entry.second,"analysis_depth")=="deep") {
        const auto index=index_by_id.find(entry.first);
        if(index!=index_by_id.end()&&index->second<evidence.scopes.size()&&evidence.scopes[index->second])
            materialized_deep_ids.insert(entry.first);
    }
    const auto investigation_population=unique_strings(get(comparisons.deep_investigation_plan,"investigation_population_ids"));
    const std::set<std::string> population_ids(investigation_population.begin(),investigation_population.end());
    std::set<std::string> supported_representative_ids,validation_target_ids,supported_profiles,requested_fact_ids;
    for(const auto& id:supported_origins)if(materialized_deep_ids.count(id))supported_representative_ids.insert(id);
    validation_target_ids=round_applicable_ids;supported_profiles=round_supported_profiles;
    for(const auto& request:output.next_requests)if(request.profile!="shallow"&&str(request.identity,"purpose")!="history_review") {
        const auto id=str(request.identity,"observation_id");
        if(!id.empty()&&!materialized_deep_ids.count(id))requested_fact_ids.insert(id);
    }
    const auto values=[](const std::set<std::string>& ids) {A rows;for(const auto& id:ids)rows.emplace_back(id);return V(std::move(rows));};
    std::set<std::string> deferred_ids;
    for(const auto& id:population_ids)if(!materialized_deep_ids.count(id))deferred_ids.insert(id);
    auto deep_plan_for_analysis=comparisons.deep_investigation_plan;
    deep_plan_for_analysis["materialized_validation_observation_ids"]=values(materialized_deep_ids);
    deep_plan_for_analysis["materialized_fact_ids"]=values(materialized_deep_ids);
    deep_plan_for_analysis["supported_representative_ids"]=values(supported_representative_ids);
    deep_plan_for_analysis["validation_target_ids"]=values(validation_target_ids);
    deep_plan_for_analysis["deferred_target_ids"]=values(deferred_ids);
    deep_plan_for_analysis["rounds"]=A{};
    if(!finalize_only)deep_plan_for_analysis["rounds"]=A{O{{"round",round+1},
        {"supported_profiles",values(supported_profiles)},
        {"supported_observation_ids",values(supported_representative_ids)},
        {"validation_target_ids",values(validation_target_ids)},{"residual_seed_ids",values(residual_seed_ids)},
        {"requested_fact_ids",values(requested_fact_ids)}}};
    auto analysis=V(O{{"schema","native-analysis-unit-analysis/1"},{"status",result_status},
        {"population_discovery",comparisons.population_discovery},
        {"representative_plan",comparisons.representative_plan},
        {"deep_investigation_plan",deep_plan_for_analysis},
        {"hypothesis_validation",validation},{"impact_attribution",attribution},
        {"pattern_impact_attribution",pattern_attribution},
        {"cross_frame_patterns",V(cross_frame_patterns)},
        {"normal_control_matrix",copy(get(validation,"normal_control_matrix"))},
        {"history_reviews",selected_history_review},
        {"groups",V(std::move(groups))},{"formal_groups",V(std::move(formal_groups))},
        {"scope_views",V(std::move(scope_views))},{"coverage",coverage},
        {"grouping_coverage",grouping_coverage},
        {"operation_frame_inventory",comparisons.operation_inventory},
        {"operation_frame_observations",copy(get(comparisons.operation_inventory,"operation_frame_observations"))},
        {"operation_comparisons",V(comparison_rows)}});
    const auto requested_kind=execution?str(*execution,"kind"):std::string();
    const bool startup_mode=requested_kind=="startup"||std::any_of(scopes.scopes.begin(),scopes.scopes.end(),[](const auto& scope) {
        return scope.purpose=="startup"||observation_metric_kind(scope.observation,scope.purpose)=="startup";
    });
    if(startup_mode)analysis["startup_calculations"]=build_startup_calculations(scopes,comparisons,investigation);
    const bool discovered_fence=std::any_of(scopes.scopes.begin(),scopes.scopes.end(),[](const auto& scope) {
        return scope.purpose.find("fence")!=std::string::npos;
    })||!scopes.fence_quality.items().empty()||
        std::any_of(scopes.external_frame_resolution.items().begin(),scopes.external_frame_resolution.items().end(),
            [](const V& row) {
                const auto* observation=get(row,"observation");
                return observation&&has(*observation,"row")&&!has(*observation,"first_frame_us");
            });
    const bool fence_mode=requested_kind=="fence-gap"||(!startup_mode&&discovered_fence);
    if(fence_mode) {
        analysis["window_calculations"]=build_window_calculations(scopes,evidence,comparisons,investigation);
        project_window_execution(analysis);
    }
    output.analysis_fields=std::move(analysis);
    output.continuation=V(O{{"round",round+1},{"terminal",terminal},
        {"requested_observation_ids",V(requested_value)},
        {"unexplained_target_observation_ids",copy(get(validation,"unexplained_target_observation_ids"))}});
    output.receipt=V(O{{"schema","native-analysis-unit-population-receipt/1"},
        {"operation_frame_inventory",comparisons.operation_inventory},
        {"population_discovery",comparisons.population_discovery},
        {"representative_plan",comparisons.representative_plan},
        {"deep_investigation_plan",deep_plan_for_analysis},
        {"hypothesis_validation",validation},{"impact_attribution",attribution},
        {"pattern_impact_attribution",pattern_attribution},
        {"cross_frame_patterns",V(std::move(cross_frame_patterns))},
        {"normal_control_matrix",copy(get(validation,"normal_control_matrix"))},
        {"history_reviews",std::move(selected_history_review)},
        {"groups",copy(get(output.analysis_fields,"groups"))},
        {"formal_groups",copy(get(output.analysis_fields,"formal_groups"))},
        {"scope_views",copy(get(output.analysis_fields,"scope_views"))},
        {"coverage",copy(get(output.analysis_fields,"coverage"))},
        {"grouping_coverage",copy(get(output.analysis_fields,"grouping_coverage"))},
        {"operation_comparisons",V(std::move(comparison_rows))},
        {"operation_frame_observations",copy(get(comparisons.operation_inventory,"operation_frame_observations"))},
        {"target_observation_ids",V(std::move(target_ids_value))},
        {"target_observation_durations",V(std::move(target_durations))},
        {"query_request_ledger",V(std::move(request_ledger))},
        {"analysis_status",result_status},
        {"complete",terminal}});
    if(startup_mode)output.receipt["startup_calculations"]=copy(get(output.analysis_fields,"startup_calculations"));
    if(fence_mode)output.receipt["window_calculations"]=copy(get(output.analysis_fields,"window_calculations"));
    if(!comparisons.operation_inventory.at("operation_page_enabled").null()) {
        for(auto* document:{&output.analysis_fields,&output.receipt}) {
            auto& fields=std::get<O>(document->data);
            for(const auto* key:{"operation_frame_inventory","operation_frame_observations","operation_comparisons"})fields.erase(key);
            (*document)["operation_page_enabled"]=false;
        }
    }
    return output;
}

// Operation alignment diagnostics: the producer already saves per-source
// directory counts, clock alignment scalars and frame reason counts in
// operation-frame-observations/1.alignment[]. The reducer carries those saved
// values into the global row instead of rebuilding it from three counters.
//
// Authority and composition:
//   * source/side/source_index keep their existing derivation from the verified
//     source identity table and the frozen manifest order. A row never grants
//     itself a side, an index or source membership.
//   * the eight diagnostics are reported for a source bound to a declared
//     identity. An unbound source keeps the legacy counters and reports every
//     diagnostic as unknown (null).
//   * every alignment row contributes to the legacy observed/matched/unmatched
//     counters exactly as before. Duplicate rows inside one unit are neither
//     skipped nor resolved by preferring one row.
//   * a diagnostic is reported only when every contributing row carries the
//     same valid value. Missing, invalid and conflicting values are unknown
//     (null): nothing is filled by arrival order and no row wins.
//   * retained state is bounded by construction: scalar text is at most
//     kAlignmentScalarText, reason keys are limited in count and length before
//     allocation, and no per-unit identity table or copied container is kept.
constexpr std::size_t kAlignmentScalarText=128;
constexpr std::size_t kAlignmentReasonKeys=16;
constexpr std::size_t kAlignmentReasonText=64;

// Exact value identity for validated diagnostic scalars (text, integer, null).
bool alignment_identical(const V& left,const V& right) {
    if(left.data.index()!=right.data.index())return false;
    if(const auto* text=std::get_if<std::string>(&left.data))
        return *text==std::get<std::string>(right.data);
    if(const auto* number=std::get_if<std::int64_t>(&left.data))
        return *number==std::get<std::int64_t>(right.data);
    return true;
}

enum class AlignmentScalarForm {text,integer,count};

// One saved diagnostic scalar. A producer-typed value is either text, a signed
// nanosecond integer or a nonnegative count; every other form is invalid and
// therefore unknown. Missing and conflicting contributions are unknown too.
struct AlignmentScalar {
    explicit AlignmentScalar(AlignmentScalarForm shape):form(shape) {}
    AlignmentScalarForm form;
    bool seen=false,absent=false,conflict=false;
    V value;
    bool valid(const V& incoming)const {
        if(incoming.null())return true;
        if(form==AlignmentScalarForm::text) {
            const auto* text=std::get_if<std::string>(&incoming.data);
            return text&&text->size()<=kAlignmentScalarText;
        }
        const auto* number=std::get_if<std::int64_t>(&incoming.data);
        return number&&(form==AlignmentScalarForm::integer||*number>=0);
    }
    void observe(const V* incoming) {
        if(!incoming||!valid(*incoming)){absent=true;return;}
        if(!seen){seen=true;value=*incoming;return;}
        if(!alignment_identical(value,*incoming))conflict=true;
    }
    bool authoritative()const{return seen&&!absent&&!conflict;}
};

bool alignment_add(std::int64_t left,std::int64_t right,std::int64_t& result) {
    if((right>0&&left>(std::numeric_limits<std::int64_t>::max)()-right)||
       (right<0&&left<(std::numeric_limits<std::int64_t>::min)()-right))return false;
    result=left+right;return true;
}

// A nonnegative directory count. Missing, negative, non-integer and overflowing
// contributions are unknown; a count is never assumed to be zero.
struct AlignmentCount {
    std::int64_t total=0;
    bool reported=false,invalid=false,overflow=false;
    void observe(const V* incoming) {
        const auto* number=incoming?std::get_if<std::int64_t>(&incoming->data):nullptr;
        if(!number||*number<0){invalid=true;return;}
        std::int64_t next=0;
        if(!alignment_add(total,*number,next)){overflow=true;return;}
        total=next;reported=true;
    }
    bool authoritative()const{return reported&&!invalid&&!overflow;}
};

// Per-source frame reason counts. Keys are bounded in count and length before
// insertion, so an inconsistent payload cannot retain an unbounded map.
struct AlignmentReasons {
    std::map<std::string,std::int64_t> counts;
    bool reported=false,invalid=false,overflow=false;
    void observe(const V* incoming) {
        const auto* entries=object(incoming);
        if(!entries){invalid=true;return;}
        for(const auto& entry:*entries) {
            const auto* number=std::get_if<std::int64_t>(&entry.second.data);
            if(!number||*number<0||entry.first.empty()||entry.first.size()>kAlignmentReasonText) {
                invalid=true;return;
            }
            const auto known=counts.find(entry.first);
            if(known==counts.end()&&counts.size()>=kAlignmentReasonKeys){invalid=true;return;}
            std::int64_t next=0;
            if(!alignment_add(known==counts.end()?0:known->second,*number,next)){overflow=true;return;}
            counts[entry.first]=next;
        }
        reported=true;
    }
    bool authoritative()const{return reported&&!invalid&&!overflow;}
};

struct OperationAlignmentAggregate {
    std::int64_t observed=0,matched=0,unmatched=0;
    AlignmentCount catalog_records,bound_records,eligible_records;
    AlignmentReasons reasons;
    AlignmentScalar clock_status{AlignmentScalarForm::text};
    AlignmentScalar clock_origin{AlignmentScalarForm::text};
    AlignmentScalar offset_ns{AlignmentScalarForm::integer};
    AlignmentScalar uncertainty_ns{AlignmentScalarForm::count};
};

void merge_operation_alignment(OperationAlignmentAggregate& aggregate,const V& row) {
    aggregate.observed+=int_at(row,"observed").value_or(0);
    aggregate.matched+=int_at(row,"matched").value_or(0);
    aggregate.unmatched+=int_at(row,"unmatched").value_or(0);
    aggregate.catalog_records.observe(get(row,"catalog_records"));
    aggregate.bound_records.observe(get(row,"bound_records"));
    aggregate.eligible_records.observe(get(row,"eligible_records"));
    aggregate.reasons.observe(get(row,"reasons"));
    aggregate.clock_status.observe(get(row,"clock_status"));
    aggregate.clock_origin.observe(get(row,"clock_origin"));
    aggregate.offset_ns.observe(get(row,"offset_ns"));
    aggregate.uncertainty_ns.observe(get(row,"uncertainty_ns"));
}

// Rebuild the global row from the saved unit diagnostics. The seven legacy
// fields keep their original producers and values; the eight restored fields
// appear only for a source bound to a declared identity.
V project_operation_alignment(const OperationAlignmentAggregate& aggregate,
        const std::string& source_id,bool bound,const std::string& identity_side,
        const V& source_index) {
    const auto saved=[&](const AlignmentScalar& field) {
        return bound&&field.authoritative()?field.value:V();
    };
    const auto count=[&](const AlignmentCount& field) {
        return bound&&field.authoritative()?V(field.total):V();
    };
    V reasons;
    if(bound&&aggregate.reasons.authoritative()) {
        O saved_reasons;
        for(const auto& entry:aggregate.reasons.counts)
            saved_reasons.emplace(entry.first,V(entry.second));
        reasons=V(std::move(saved_reasons));
    }
    return V(O{{"source_id",source_id},{"source_index",source_index},
        {"side",identity_side.empty()?V():V(identity_side)},
        {"observed",aggregate.observed},{"matched",aggregate.matched},
        {"unmatched",aggregate.unmatched},{"raw_available",aggregate.observed>0},
        {"catalog_records",count(aggregate.catalog_records)},
        {"bound_records",count(aggregate.bound_records)},
        {"eligible_records",count(aggregate.eligible_records)},
        {"clock_status",saved(aggregate.clock_status)},
        {"clock_origin",saved(aggregate.clock_origin)},
        {"offset_ns",saved(aggregate.offset_ns)},
        {"uncertainty_ns",saved(aggregate.uncertainty_ns)},
        {"reasons",std::move(reasons)}});
}

V reduce_receipts(const V& ordered_receipt_refs,const V& frozen_input,const ControlView& control,
        const EvidenceMemoryReservation& history_header={},EvidenceMemoryReservation* completed_reservation=nullptr,
        std::string_view workspace={},ReductionFindings* finding_rows=nullptr) {
    if(completed_reservation)*completed_reservation={};
    check_cancelled(control);
    const auto* input_references=array(&ordered_receipt_refs);
    if(!input_references)throw std::invalid_argument("ordered receipt references must be an array");
    const bool independent_windows=str(frozen_input,"kind")=="fence-gap";
    // Counters describe committed input references, not unique business units or
    // bytes merely read by a speculative worker. No payload serialization occurs.
    auto* progress=control.progress;
    const auto receipt_bytes=[&](const V& reference)->std::uint64_t {
        if(str(reference,"schema")!="native-analysis-unit-reference/1")return 0;
        const auto* value=std::get_if<I>(&reference.at("bytes").data);
        return value&&*value>=0?std::uint64_t(*value):0;
    };
    if(progress) {
        progress->total_units=input_references->size();
        for(const auto& reference:*input_references) {
            const auto bytes=receipt_bytes(reference);
            const auto maximum=(std::numeric_limits<std::uint64_t>::max)();
            progress->input_bytes=bytes>maximum-progress->input_bytes?maximum:progress->input_bytes+bytes;
        }
        progress->enter("receipt_validation");
    }
    const auto verified=[&](const V& reference) {
        if(!progress)return;
        ++progress->verified_units;
        const auto bytes=receipt_bytes(reference),maximum=(std::numeric_limits<std::uint64_t>::max)();
        progress->verified_bytes=bytes>maximum-progress->verified_bytes?maximum:progress->verified_bytes+bytes;
        progress->notify();
    };
    const auto reduced=[&](){if(progress){++progress->reduced_units;progress->notify();}};
    // All registered-file modes share the exact-byte verification barrier and
    // private snapshots. Embedded/derived contracts retain their ownership.
    const bool bounded_inputs=input_references->size()>1&&
        std::all_of(input_references->begin(),input_references->end(),[](const V& reference){
            return str(reference,"schema")=="native-analysis-unit-reference/1";
        });
    ReductionInputStore snapshots(input_references->size(),control,workspace);
    ReductionAnalyses business_analyses(bounded_inputs?&snapshots:nullptr);
    A resolved_references;GlobalMatchingAuditCollector matching_audit;
    const auto retained_reference=[&](V value)->V {
        if(!bounded_inputs)return value;
        const auto* receipt=get(value,"receipt");const auto* analysis=get(value,"analysis");
        O retained_receipt,retained_payload,retained_analysis;
        if(const auto* unit=receipt?get(*receipt,"unit_identity"):nullptr)retained_receipt.emplace("unit_identity",*unit);
        const auto* payload=receipt?get(*receipt,"payload"):nullptr;
        for(const auto* key:{"analysis_depth_summary","work_evidence_summary","cross_frame_opportunities"})
            if(const auto* field=payload?get(*payload,key):nullptr)retained_payload.emplace(key,*field);
        retained_receipt.emplace("payload",std::move(retained_payload));
        const auto* contract=analysis?get(*analysis,"comparison_contract"):nullptr;
        if(const auto* measurements=contract?get(*contract,"comparison_measurements"):nullptr)
            retained_analysis.emplace("comparison_contract",O{{"comparison_measurements",*measurements}});
        return O{{"receipt",std::move(retained_receipt)},{"analysis",std::move(retained_analysis)}};
    };
    bool all_references_source_bound=true;
    std::vector<WorkEvidenceSummaryRef> work_summary_refs;
    work_summary_refs.reserve(8192);bool work_summary_refs_limited=false;
    const auto expected_fingerprint=first_string(frozen_input,{"analysis_fingerprint"});
    const auto* manifest=get(frozen_input,"manifest");
    const auto* frozen_selected_history=manifest?get(*manifest,"selected_history"):nullptr;
    if(frozen_selected_history&&!array(frozen_selected_history))
        throw std::invalid_argument("frozen selected history must be a revision array");
    const auto* frozen_config=manifest?get(*manifest,"config"):nullptr;
    std::set<std::string> frozen_history_runs;
    if(const auto* runs=frozen_config?array(get(*frozen_config,"history_runs")):nullptr)
        for(const auto& run:*runs) {
            const auto id=scalar_key(&run);if(!id.empty())frozen_history_runs.insert(id);
        }
    std::map<std::string,V> frozen_history_by_revision;
    if(const auto* rows=array(frozen_selected_history))for(const auto& row:*rows) {
        const auto revision=first_string(row,{"revision_id"}),run=first_string(row,{"run_id"});
        if(revision.empty()||run.empty()||!object(get(row,"signature"))||
           (!frozen_history_runs.empty()&&!frozen_history_runs.count(run))||
           !frozen_history_by_revision.emplace(revision,row).second)
            throw std::invalid_argument("frozen history selection contains an invalid revision");
    }
    std::map<std::string,std::string> manifest_sources;
    std::map<std::string,const V*> manifest_source_descriptors;
    std::map<std::string,std::size_t> manifest_source_order;
    if(manifest)if(const auto* rows=array(get(*manifest,"sources")))for(std::size_t index=0;index<rows->size();++index) {
        const auto& source=(*rows)[index];const auto id=first_string(source,{"source_id"});
        if(!id.empty()) {
            manifest_sources[id]=source_identity(source).json();
            manifest_source_descriptors[id]=&source;
            manifest_source_order[id]=index;
        }
    }
    // Frozen admission and per-file verification are independent. Workers
    // own only their receipt; the original all-receipts-before-business barrier
    // and ordered error delivery stay below this bounded read window.
    const auto native_header=[&](const V& reference)->const V* {
        if(!manifest||!array(get(*manifest,"sources")))
            throw std::invalid_argument("native unit references require frozen manifest sources");
        const V* lineage=nullptr;
        if(const auto* entries=array(get(frozen_input,"receipt_lineage")))for(const auto& entry:*entries)
            if(str(entry,"unit_identity")==str(reference,"unit_identity")) {
                if(lineage)throw std::invalid_argument("duplicate native receipt lineage");
                lineage=&entry;
            }
        if(lineage)for(const auto* key:{"analysis_fingerprint","implementation","source_identities","run_id"})
            if(!same_json(get(*lineage,key),get(reference,key)))
                throw std::invalid_argument("native receipt differs from committed lineage");
        if(expected_fingerprint.empty()||(!lineage&&first_string(reference,{"analysis_fingerprint"})!=expected_fingerprint))
            throw std::invalid_argument("native unit reference does not match frozen analysis fingerprint");
        const auto* implementation=get(frozen_input,"implementation");
        if(!implementation||!same_json(get(reference,"implementation"),implementation))
            throw std::invalid_argument("native unit reference implementation differs from frozen input");
        if(!has(frozen_input,"kind"))throw std::invalid_argument("native unit references require frozen analysis kind");
        return lineage;
    };
    const auto native_receipt=[&](const V& reference,const V* lineage,std::size_t position)->V {
        // Validate in place, then transfer both nodes to resolved_value.
        auto outcome=bounded_inputs?read_verified_receipt(reference,control,[&](std::string_view raw){
            snapshots.capture(position,raw,reference.at("sha256").text());
        }):read_verified_receipt(reference,control);
        if(str(outcome,"schema")!="native-analysis-unit-result/1")
            throw std::invalid_argument("verified outcome has an unsupported native result schema");
        const auto unit=first_string(reference,{"unit_identity"});
        const auto fingerprint=first_string(reference,{"analysis_fingerprint"});
        if(unit.empty()||str(outcome,"unit_identity")!=unit||str(outcome,"analysis_fingerprint")!=fingerprint)
            throw std::invalid_argument("verified outcome identity differs from its file reference");
        auto* receipt=get(outcome,"receipt");
        auto* analysis=get(outcome,"analysis");
        if(!receipt||!analysis||!object(analysis)||str(*receipt,"schema")!="native-analysis-unit-receipt/1"||
           str(*receipt,"unit_identity")!=unit||str(*receipt,"analysis_fingerprint")!=fingerprint)
            throw std::invalid_argument("verified outcome omits its matching business analysis or receipt");
        if(lineage&&(!same_json(get(*receipt,"configuration"),get(*manifest,"config"))||
                !same_json(get(*receipt,"run_id"),get(*lineage,"run_id"))))
            throw std::invalid_argument("native receipt configuration/run differs from assembly lineage");
        if(const auto* kind=get(frozen_input,"kind");kind&&string(kind)=="trace") {
            const auto* run_id=get(lineage?*lineage:*manifest,"run_id");
            if(!run_id||!same_json(get(*analysis,"run_id"),run_id))
                throw std::invalid_argument("verified outcome belongs to another run");
            if(string(get(*analysis,"analysis_fingerprint"))!=fingerprint)
                throw std::invalid_argument("verified business analysis has another fingerprint");
        }
        if(const auto* kind=get(frozen_input,"kind");kind&&str(*receipt,"kind")!=string(kind))
            throw std::invalid_argument("verified outcome kind differs from frozen input");
        const auto* reference_sources=array(get(reference,"source_identities"));
        const auto* receipt_sources=array(get(*receipt,"source_identities"));
        if(!reference_sources||reference_sources->empty()||!receipt_sources||
           V(*reference_sources).json()!=V(*receipt_sources).json())
            throw std::invalid_argument("verified outcome source identities differ from file reference");
        std::set<std::string> covered_sources;
        std::size_t prior_source_order=0;bool first_source=true;
        for(const auto& source:*reference_sources) {
            const auto id=first_string(source,{"source_id"});
            const auto found=manifest_sources.find(id);
            const auto source_order=manifest_source_order.find(id);
            bool compatible=found!=manifest_sources.end()&&found->second==source.json();
            if(lineage&&found!=manifest_sources.end()) {
                const auto frozen=parse_json(found->second);
                compatible=true;
                for(const auto* key:{"source_id","sha256","side"})
                    compatible&=same_json(get(frozen,key),get(source,key));
                if(const auto* fields=object(&frozen))for(const auto& item:*fields)
                    compatible&=same_json(&item.second,get(source,item.first.c_str()));
            }
            if(id.empty()||source_order==manifest_source_order.end()||!compatible||
               !covered_sources.insert(id).second||(!first_source&&source_order->second<=prior_source_order))
                throw std::invalid_argument("verified outcome source identity is outside frozen manifest");
            first_source=false;prior_source_order=source_order->second;
        }
        O verified;
        verified.emplace("receipt",std::move(*receipt));
        verified.emplace("analysis",std::move(*analysis));
        return V(std::move(verified));
    };
    const auto native_batch=[&](std::size_t first)->std::size_t {
        struct Slot {const V* reference=nullptr;const V* lineage=nullptr;V value;std::exception_ptr error;};
        const auto workers=std::min<std::size_t>(4,control.workers);
        constexpr std::uintmax_t read_window=64u*1024u*1024u;
        std::vector<Slot> slots;slots.reserve(workers);
        std::uintmax_t admitted_bytes=0;
        for(std::size_t offset=0;offset<workers&&first+offset<input_references->size();++offset) {
            check_cancelled(control);
            const auto& reference=(*input_references)[first+offset];
            if(str(reference,"schema")!="native-analysis-unit-reference/1")break;
            Slot slot;slot.reference=&reference;
            try {
                slot.lineage=native_header(reference);
                // Runtime residency hint only: an unknown, changed or large
                // file is read serially with the unchanged authoritative checks.
                // Bound by actual file size as well as the declared byte count.
                auto size=read_window+1;
                const auto* declared=std::get_if<I>(&reference.at("bytes").data);
                const auto path=first_string(reference,{"path"});
                if(declared&&*declared>=0&&!path.empty()&&path.find('\0')==std::string::npos) {
                    try {
                        std::error_code error;
                        const auto actual=std::filesystem::file_size(perfsage::native_io_path(path),error);
                        if(!error)size=std::max(std::uintmax_t(*declared),actual);
                    } catch(const std::bad_alloc&) {throw;}
                    catch(const std::exception&) {} // Authoritative reader preserves the original path/error order.
                }
                if(!slots.empty()&&(size>read_window||size>read_window-admitted_bytes))break;
                admitted_bytes+=size;
                slots.push_back(std::move(slot));
                if(admitted_bytes>=read_window)break;
            } catch(...) {
                slot.error=std::current_exception();slots.push_back(std::move(slot));break;
            }
        }
        const auto compute=[&](std::size_t index) {
            auto& slot=slots[index];if(slot.error)return;
            try {slot.value=retained_reference(native_receipt(*slot.reference,slot.lineage,first+index));}
            catch(...) {slot.error=std::current_exception();}
        };
        std::vector<std::thread> threads;threads.reserve(slots.size()-1);
        std::size_t next=1;
        try {
            for(;next<slots.size();++next)
                if(!slots[next].error)threads.emplace_back(compute,next);
            compute(0);
        } catch(const std::system_error&) {
            // Thread capacity is an optimization, not a new requirement for
            // otherwise valid input. Finish only unscheduled slots serially.
            for(auto& thread:threads)if(thread.joinable())thread.join();
            compute(0);
            for(;next<slots.size();++next)compute(next);
        } catch(...) {
            for(auto& thread:threads)if(thread.joinable())thread.join();
            throw;
        }
        for(auto& thread:threads)if(thread.joinable())thread.join();
        for(auto& slot:slots) {
            check_cancelled(control);
            if(slot.error)std::rethrow_exception(slot.error);
            resolved_references.push_back(std::move(slot.value));
            verified(*slot.reference);
        }
        return slots.size();
    };
    for(std::size_t position=0;position<input_references->size();++position) {
        if((position&31u)==0)check_cancelled(control);
        const auto& reference=(*input_references)[position];
        const auto schema=str(reference,"schema");
        if(schema=="native-derived-receipt-reference/1") {
            all_references_source_bound=false;
            resolved_references.push_back(legacy_case_checkpoint_unit(reference,frozen_input,
                manifest_sources,manifest_source_order));
            verified(reference);
            continue;
        }
        if(schema=="native-analysis-unit-reference/1") {
            if(control.workers<2) {
                resolved_references.push_back(retained_reference(native_receipt(reference,native_header(reference),position)));
                verified(reference);
            }
            else position+=native_batch(position)-1;
            continue;
        }
        if(schema!="native-analysis-unit-receipt/1")
            throw std::invalid_argument("receipt reference has an unsupported schema");
        // Embedded receipts are retained for focused native unit fixtures;
        // production references always pass through the verified-file path.
        all_references_source_bound=false;
        resolved_references.push_back(copy_without_unit_render_metadata(reference));
        verified(reference);
    }
    V resolved_value(std::move(resolved_references));
    auto* references=std::get_if<A>(&resolved_value.data);
    if(!references)throw std::logic_error("resolved receipt array was not constructed");
    // Borrow summary inputs from immutable resolved_value; complete production
    // inputs live in snapshots and are loaded only for the current unit/pass.
    struct SavedUnit {std::string fingerprint;const V* receipt=nullptr;const V* analysis=nullptr;};
    std::map<std::string,SavedUnit> seen;
    std::map<std::string,std::string> source_unit_owner;
    A source_identities,accepted_receipts;
    std::map<std::string,std::size_t> seen_positions;
    StartupEvidenceUnitCollector startup_evidence_units;
    EvidenceMemoryReservation startup_capture_prior;
    // For successful registered-file reductions, every unique unit has at
    // least one authorized source and the unchanged owner pass rejects source
    // sharing. Duplicates therefore do not consume this upper bound.
    const auto startup_unit_upper_bound=all_references_source_bound?
        std::min(references->size(),manifest_sources.size()):references->size();
    bool startup_host_grant=str(frozen_input,"kind")=="startup"&&
        startup_capture_host_prior(startup_unit_upper_bound,work_summary_refs.capacity(),
            history_header,startup_capture_prior);
    constexpr std::size_t startup_table_upper=sizeof(std::array<const V*,8192>)+sizeof(std::size_t)+
        alignof(std::max_align_t)+sizeof(StartupEvidenceUnitCollector)+96;
    startup_host_grant=startup_host_grant&&startup_table_upper<=8*1024*1024-startup_capture_prior.derived_bytes;
    struct StartupSeenAdvance {std::size_t nodes=0,key_bytes=0,peak_bytes=0;bool attempted=false,complete=true;};
    StartupSeenAdvance startup_seen_advance;
    std::set<std::string> all_targets;
    std::set<std::string> all_baselines;
    std::map<std::string,std::int64_t> target_durations;
    std::set<std::string> conflicting_target_durations;
    struct CandidateAggregate {V row;std::map<std::string,V> members;std::set<std::string> reasons;};
    std::map<std::string,CandidateAggregate> candidates;
    std::map<std::string,V> operations;
    std::map<std::string,std::map<std::string,V>> operation_frames;
    std::map<std::string,V> unassigned_frames;
    std::map<std::string,V> operation_observation_rows,operation_timeline_events;
    std::map<std::string,V> operation_observation_coverage;
    std::map<std::string,OperationAlignmentAggregate> operation_observation_alignment;
    ReductionRowMap base_measurement_scopes(control,workspace,bounded_inputs);
    ReductionRowMap deep_initial_requests(control,workspace,bounded_inputs);
    std::map<std::string,V> selected_history_rows;
    std::string operation_observation_mode;
    std::map<std::string,V> saved_legacy_patterns;
    std::vector<V> history_review_shards;
    A case_comparison_contracts;
    std::int64_t normal_control_budget=16;
    std::int64_t history_query_budget=(std::numeric_limits<std::int64_t>::max)();
    std::set<std::string> unique_sources;
    bool partial_analysis=false;
    if(const auto* excluded=array(get(frozen_input,"excluded_sources"));excluded&&!excluded->empty())
        partial_analysis=true;
    std::map<std::string,V> comparison_by_target;
    std::map<std::string,V> validation_matrix;
    std::map<std::string,V> hypotheses;
    std::map<std::string,V> unkeyed_receipts;
    struct RepresentativeGroupAggregate {V row;std::set<std::string> members;std::map<std::string,V> reps;};
    std::map<std::string,RepresentativeGroupAggregate> representative_groups;
    std::set<std::string> representative_ids,deep_target_ids,deep_fact_ids,investigation_population_ids;
    std::set<std::string> materialized_fact_ids,supported_representative_ids,actual_validation_target_ids;
    std::map<std::string,A> deep_rounds_by_unit,deep_round_sources_by_unit;
    bool actual_materialization_recorded=false;
    std::set<std::string> materialized_validation_ids;
    std::set<std::string> deferred_target_ids,normal_control_ids;
    std::map<std::string,V> deep_observations,deep_reference_rows,representative_population;
    std::map<std::string,V> grouped_rows;
    ReductionRowMap scope_view_rows(control,workspace,bounded_inputs);
    std::set<std::string> conflicting_group_identities;
    std::map<std::string,std::set<std::string>> grouped_members;
    A query_request_ledger;
    std::int64_t representative_budget=(std::numeric_limits<std::int64_t>::max)();

    if(progress)progress->enter("unit_reduction");
    for(std::size_t position=0;position<references->size();++position) {
        if((position&31u)==0)check_cancelled(control);
        V loaded;
        if(bounded_inputs)loaded=snapshots.reduction_input(position);
        auto& reference=bounded_inputs?loaded:(*references)[position];
        V* receipt=&reference;
        if(auto* wrapped=get(reference,"receipt");wrapped&&object(wrapped))receipt=wrapped;
        if(str(*receipt,"schema")!="native-analysis-unit-receipt/1")
            throw std::invalid_argument("receipt reference has an unsupported schema");
        const auto unit=first_string(*receipt,{"unit_identity"});
        const auto fingerprint=first_string(*receipt,{"analysis_fingerprint"});
        const auto* payload=get(*receipt,"payload");
        if(unit.empty()||fingerprint.empty()||!payload||!object(payload))
            throw std::invalid_argument("receipt identity or payload is incomplete");
        const auto* business_analysis=get(reference,"analysis");
        const auto& input_reference=(*input_references)[position];
        const V* validation_receipt=receipt;
        const V* validation_analysis=business_analysis;
        if(str(input_reference,"schema")=="native-analysis-unit-receipt/1") {
            validation_receipt=&input_reference;
            if(const auto* wrapped=get(input_reference,"receipt");wrapped&&object(wrapped))validation_receipt=wrapped;
            validation_analysis=get(input_reference,"analysis");
        }
        if(const auto previous=seen.find(unit);previous!=seen.end()&&!previous->second.fingerprint.empty()) {
            // Both files have already passed the complete original validation
            // barrier. Exact byte identity proves the original receipt/analysis
            // equality without two parsed trees or a digest-only shortcut.
            if(bounded_inputs&&previous->second.fingerprint==fingerprint&&
                    snapshots.identical_bytes(seen_positions.at(unit),position)) {
                reduced();continue;
            }
            V previous_input,current_input;
            const V* previous_receipt=previous->second.receipt;
            const V* previous_analysis=previous->second.analysis;
            if(bounded_inputs) {
                current_input=snapshots.load(position);
                validation_receipt=get(current_input,"receipt");
                validation_analysis=get(current_input,"analysis");
                previous_input=snapshots.load(seen_positions.at(unit));
                previous_receipt=get(previous_input,"receipt");
                previous_analysis=get(previous_input,"analysis");
            }
            // Empty fingerprints are unvalidated R13 placeholders, excluded above.
            // Preserve fingerprint/receipt/analysis conflict order for finite JSON inputs.
            if(previous->second.fingerprint!=fingerprint||
               previous_receipt->json()!=validation_receipt->json()||
               !(previous_analysis==validation_analysis||
                 (previous_analysis&&validation_analysis&&
                  previous_analysis->json()==validation_analysis->json())))
                throw std::runtime_error("conflicting duplicate analysis unit receipt: "+unit);
            reduced();
            continue;
        }
        auto seen_slot=seen.find(unit);
        const SavedUnit saved_unit{fingerprint,bounded_inputs?nullptr:validation_receipt,bounded_inputs?nullptr:validation_analysis};
        if(seen_slot==seen.end())seen.emplace(unit,saved_unit);
        else seen_slot->second=saved_unit;
        if(bounded_inputs)seen_positions.emplace(unit,position);
        if(!startup_host_grant&&!startup_seen_advance.attempted&&
           str(frozen_input,"kind")=="startup"&&recorded_startup_optional_document(reference,control)) {
            startup_seen_advance.attempted=true;
            // Reuse the SAME primary map. Empty fingerprint is an unvalidated
            // placeholder, never a successful unit, receipt or authority.
            for(std::size_t scan=0;scan<references->size();++scan) {
                if((scan&31u)==0)check_cancelled(control);
                const V* candidate=&(*references)[scan];
                if(const auto* wrapped=get(*candidate,"receipt");wrapped&&object(wrapped))candidate=wrapped;
                // Borrow raw strings. All other representations use the exact
                // original first_string equivalence (int/double/bool included).
                const auto* raw_key=matching_text(get(*candidate,"unit_identity"));
                const std::string normalized=raw_key?std::string():first_string(*candidate,{"unit_identity"});
                const auto& key=raw_key?*raw_key:normalized;
                if(key.empty()){startup_seen_advance.complete=false;continue;}
                if(seen.find(key)!=seen.end())continue;
                if(seen.size()>=8192){startup_seen_advance.complete=false;break;}
                // These ARE the original main-business map nodes; fill them
                // in place later. No second identity table or key copy exists.
                constexpr auto node_upper=sizeof(std::pair<const std::string,SavedUnit>)+4*sizeof(void*)+96;
                if(key.size()>((std::numeric_limits<std::size_t>::max)()-node_upper-32)/2||
                   startup_seen_advance.peak_bytes>(std::numeric_limits<std::size_t>::max)()-node_upper-2*key.size()-32) {
                    startup_seen_advance.complete=false;break;
                }
                seen.emplace(key,SavedUnit{});
                ++startup_seen_advance.nodes;startup_seen_advance.key_bytes+=key.size();
                startup_seen_advance.peak_bytes+=node_upper+2*key.size()+32;
            }
            if(startup_seen_advance.complete) {
                startup_host_grant=startup_capture_host_prior(seen.size(),work_summary_refs.capacity(),
                    history_header,startup_capture_prior);
                startup_host_grant=startup_host_grant&&startup_table_upper<=8*1024*1024-startup_capture_prior.derived_bytes;
            }
        }
        if(str(frozen_input,"kind")=="startup")
            startup_evidence_units.capture(reference,startup_capture_prior,control,
                startup_host_grant?StartupEvidenceHostBudgetProof::complete_prior_verified:
                    StartupEvidenceHostBudgetProof::unavailable,
                bounded_inputs?&(*references)[position]:nullptr);
        if(business_analysis&&object(business_analysis)) {
            business_analyses.push_back(business_analysis,position);
            if(!independent_windows) {
                matching_audit.consume((*input_references)[position],*business_analysis,*receipt,
                    combine_evidence_reservations(history_header,startup_evidence_units.reservation()));
                if(const auto* contract=get(*business_analysis,"comparison_contract");contract&&object(contract))
                    case_comparison_contracts.push_back(matching_legacy_contract(*contract));
            }
        }
        O metadata{{"receipt_metadata_schema","native-analysis-unit-receipt-metadata/1"}};
        for(const auto* key:{"schema","unit_identity","analysis_unit_identity",
                "analysis_fingerprint","kind","run_id","source_identities"})
            if(const auto* value=get(*receipt,key))metadata.emplace(key,*value);
        accepted_receipts.emplace_back(std::move(metadata));
        const auto* summary_receipt=bounded_inputs?get((*references)[position],"receipt"):receipt;
        const auto* summary_payload=get(*summary_receipt,"payload");
        if(work_summary_refs.size()<8192)work_summary_refs.push_back({get(*summary_receipt,"unit_identity"),
            get(*summary_payload,"analysis_depth_summary"),get(*summary_payload,"work_evidence_summary")});
        else work_summary_refs_limited=true;
        const auto* source_rows=array(get(*receipt,"source_identities"));
        std::set<std::string> unit_source_ids;
        if(source_rows)for(const auto& source:*source_rows) {
            const auto source_id=first_string(source,{"source_id"});
            if(!source_id.empty()) {
                unit_source_ids.insert(source_id);
                const auto [owner,inserted]=source_unit_owner.emplace(source_id,unit);
                if(!inserted&&owner->second!=unit)
                    throw std::runtime_error("source identity occurs in multiple analysis units: "+source_id);
            }
            if(unique_sources.insert(source.json()).second)source_identities.push_back(source);
        }
        // Unit inputs may carry the frozen operation catalogue for the whole
        // version. An unresolved placeholder for another registered source is
        // not this unit's observation. Retain genuinely unknown/missing sources.
        const auto belongs_to_unit=[&](const V& row) {
            const auto source=first_string(row,{"source_id"});
            return !manifest_sources.count(source)||unit_source_ids.count(source)>0;
        };

        if(str(*payload,"schema")!="native-analysis-unit-population-receipt/1")
            throw std::invalid_argument("population receipt payload has an unsupported schema");
        if(str(*payload,"analysis_status")=="partial"||!truthy(get(*payload,"complete")))partial_analysis=true;
        // Header/file identity, duplicate conflicts, source ownership and the
        // population receipt envelope have all used the same checks above.
        // Window rows are validated by the shared ordered compositor below.
        if(independent_windows) {reduced();continue;}
        if(const auto* rows=array(get(*payload,"groups")))for(const auto& row:*rows) {
            const auto id=first_string(row,{"id"});if(id.empty())continue;
            const auto [found,inserted]=grouped_rows.emplace(id,row);
            if(!inserted&&(exact_signature(found->second)!=exact_signature(row)||
                    first_string(found->second,{"mechanism"})!=first_string(row,{"mechanism"})))
                conflicting_group_identities.insert(id);
            for(const auto& member:unique_strings(get(row,"affected_observation_ids")))grouped_members[id].insert(member);
        }
        if(const auto* rows=array(get(*payload,"scope_views")))for(const auto& source_row:*rows) {
            auto row=measurement_legacy_business_row(source_row);const auto source_id=first_string(row,{"source_id"});
            rebase_source_index(row,source_id,manifest_source_order);
            auto key=source_id+"|"+first_string(row,{"observation_id"});
            if(key=="|")key=unit+"|scope:"+string(get(row,"scope_index"));
            auto found=scope_view_rows.get(key);
            if(!found)scope_view_rows.put(key,row);
            else if(found->json()!=row.json()) {
                (*found)["measurement_status"]="conflicting_duplicate_observation";
                (*found)["comparison"]=V();scope_view_rows.put(key,*found);
            }
        }
        if(const auto* ids=array(get(*payload,"target_observation_ids")))
            for(const auto& id:*ids)all_targets.insert(string(&id));
        if(const auto* durations=array(get(*payload,"target_observation_durations")))for(const auto& item:*durations) {
            const auto id=first_string(item,{"observation_id"});const auto duration=int_at(item,"duration_ns");
            if(!id.empty()&&duration&&!conflicting_target_durations.count(id)) {
                const auto [found,inserted]=target_durations.emplace(id,*duration);
                if(!inserted&&found->second!=*duration) {
                    target_durations.erase(found);conflicting_target_durations.insert(id);
                }
            }
        }
        if(const auto* discovery=get(*payload,"population_discovery")) {
            if(const auto* rows=array(get(*discovery,"candidates")))for(const auto& row:*rows) {
                auto key=first_string(row,{"candidate_key","id"});if(key.empty())continue;
                auto& candidate=candidates[key];if(candidate.row.null())candidate.row=row;
                if(const auto* reasons=array(get(row,"reasons")))for(const auto& reason:*reasons)
                    candidate.reasons.insert(string(&reason));
                const auto* members=array(get(row,"member_observations"));
                if(members)for(const auto& member:*members) {
                    const auto id=first_string(member,{"observation_id"});if(!id.empty()) {
                        const auto [found,inserted]=candidate.members.emplace(id,member);
                        if(!inserted&&found->second.json()!=member.json())
                            found->second=V(O{{"observation_id",id},{"merge_status","conflicting_duplicate"}});
                    }
                } else if(const auto* member_ids=array(get(row,"member_observation_ids")))for(const auto& member:*member_ids) {
                    const auto id=string(&member);if(!id.empty())candidate.members.emplace(id,V(O{{"observation_id",id}}));
                }
            }
        }
        if(const auto* plan=get(*payload,"representative_plan")) {
            if(const auto* ids=array(get(*plan,"representative_observation_ids")))
                for(const auto& id:*ids)representative_ids.insert(string(&id));
            if(const auto* groups=array(get(*plan,"groups")))for(const auto& group:*groups) {
                auto key=first_string(group,{"id"});if(key.empty())continue;
                auto& merged=representative_groups[key];if(merged.row.null())merged.row=group;
                for(const auto& id:unique_strings(get(group,"member_observation_ids")))merged.members.insert(id);
                if(const auto* reps=array(get(group,"representatives")))for(const auto& rep:*reps) {
                    const auto id=first_string(rep,{"observation_id"});if(!id.empty())merged.reps.emplace(id,rep);
                }
            }
        }
        if(const auto* plan=get(*payload,"deep_investigation_plan")) {
            actual_materialization_recorded=actual_materialization_recorded||has(*plan,"materialized_fact_ids");
            for(const auto& id:unique_strings(get(*plan,"materialized_fact_ids")))materialized_fact_ids.insert(id);
            for(const auto& id:unique_strings(get(*plan,"supported_representative_ids")))supported_representative_ids.insert(id);
            for(const auto& id:unique_strings(get(*plan,"validation_target_ids")))actual_validation_target_ids.insert(id);
            if(const auto* rounds=array(get(*plan,"rounds"))) {
                const auto previous=deep_rounds_by_unit.find(unit);
                if(previous!=deep_rounds_by_unit.end()&&V(previous->second).json()!=V(*rounds).json())
                    throw std::runtime_error("conflicting native investigation round history");
                deep_rounds_by_unit[unit]=*rounds;
                A source_ids;
                if(source_rows)for(const auto& source:*source_rows)source_ids.emplace_back(str(source,"source_id"));
                deep_round_sources_by_unit[unit]=std::move(source_ids);
            }
            if(const auto* ids=array(get(*plan,"representative_target_ids")))for(const auto& id:*ids)deep_target_ids.insert(string(&id));
            if(const auto* ids=array(get(*plan,"representative_fact_ids")))for(const auto& id:*ids)deep_fact_ids.insert(string(&id));
            if(const auto* ids=array(get(*plan,"investigation_population_ids")))for(const auto& id:*ids)investigation_population_ids.insert(string(&id));
            if(const auto* ids=array(get(*plan,"deferred_target_ids")))for(const auto& id:*ids)deferred_target_ids.insert(string(&id));
            if(const auto* ids=array(get(*plan,"normal_control_ids")))for(const auto& id:*ids)normal_control_ids.insert(string(&id));
            if(const auto* ids=array(get(*plan,"materialized_validation_observation_ids")))
                for(const auto& id:*ids)materialized_validation_ids.insert(string(&id));
            if(const auto* rows=array(get(*plan,"deep_observations")))for(const auto& row:*rows) {
                const auto id=first_string(row,{"observation_id"});if(!id.empty()) {
                    auto joined=row;joined["unit_identity"]=unit;
                    deep_observations.emplace(unit+"|"+id,std::move(joined));
                }
            }
            if(const auto* rows=array(get(*plan,"baseline_reference_ids")))for(const auto& row:*rows) {
                const auto id=first_string(row,{"observation_id"});if(!id.empty()) {
                    auto joined=row;joined["unit_identity"]=unit;
                    deep_reference_rows.emplace(unit+"|"+id,std::move(joined));
                }
            }
            if(const auto* rows=array(get(*plan,"representative_population")))for(const auto& row:*rows) {
                const auto id=first_string(row,{"observation_id"});if(!id.empty())representative_population.emplace(id,row);
            }
            representative_budget=std::min(representative_budget,
                int_at(*plan,"max_representatives_per_group").value_or(representative_budget));
            normal_control_budget=std::min(normal_control_budget,
                int_at(*plan,"max_normal_control_frames_per_source").value_or(normal_control_budget));
            history_query_budget=std::min(history_query_budget,
                int_at(*plan,"selected_history_query_budget").value_or(history_query_budget));
            if(const auto* base=get(*plan,"base_measurement_plan"))
                if(const auto* scopes=array(get(*base,"scopes")))for(const auto& source_row:*scopes) {
                    auto row=source_row;const auto source=first_string(row,{"source_id"});
                    rebase_source_index(row,source,manifest_source_order);
                    auto key=source+"|"+first_string(row,{"observation_id"});
                    if(key=="|")key=unit+"|scope:"+string(get(row,"scope_index"));
                    auto found=base_measurement_scopes.get(key);
                    if(!found)base_measurement_scopes.put(key,row);
                    else if(found->json()!=row.json()) {
                        (*found)["merge_status"]="conflicting_duplicate_scope_identity";
                        base_measurement_scopes.put(key,*found);
                    }
                }
            if(const auto* request_plan=get(*plan,"deep_request_plan"))
                if(const auto* requests=array(get(*request_plan,"requests")))for(const auto& source_row:*requests) {
                    auto row=source_row;const auto source=first_string(row,{"source_id"});
                    rebase_source_index(row,source,manifest_source_order);
                    const auto* identity=get(row,"identity");
                    const auto key=identity&&object(identity)?identity->json():row.json();
                    auto found=deep_initial_requests.get(key);
                    if(!found)deep_initial_requests.put(key,row);
                    else if(found->json()!=row.json()) {
                        (*found)["merge_status"]="conflicting_duplicate_request_identity";
                        deep_initial_requests.put(key,*found);
                    }
                }
            if(const auto* catalog=get(*plan,"selected_history_catalog")) {
                const auto* frozen_catalog=manifest?get(*manifest,"selected_history_catalog"):nullptr;
                if(!frozen_catalog||catalog->json()!=frozen_catalog->json())
                    throw std::invalid_argument("unit revision catalog differs from the frozen snapshot");
            }
            const auto* selected_plan=get(*plan,"selected_history");
            const auto* rows=array(selected_plan);
            if(selected_plan&&!rows)throw std::invalid_argument("unit selected history is not a revision array");
            if(rows&&!rows->empty()&&!frozen_selected_history)
                throw std::invalid_argument("unit selected history is not bound to the frozen manifest snapshot");
            if(rows&&frozen_selected_history&&V(*rows).json()!=frozen_selected_history->json())
                throw std::invalid_argument("unit selected history differs from the frozen revision snapshot");
            if(rows)for(const auto& source_row:*rows) {
                const auto revision=first_string(source_row,{"revision_id"});
                const auto run=first_string(source_row,{"run_id"});
                if(revision.empty()||run.empty()||!object(get(source_row,"signature")))
                    throw std::invalid_argument("unit selected history contains an incomplete revision");
                if(!frozen_history_by_revision.empty()) {
                    const auto selected=frozen_history_by_revision.find(revision);
                    if(selected==frozen_history_by_revision.end()||selected->second.json()!=source_row.json())
                        throw std::invalid_argument("unit selected history is outside the frozen revision snapshot");
                } else if(!frozen_history_runs.empty()&&!frozen_history_runs.count(run))
                    throw std::invalid_argument("unit selected history is outside the explicitly selected runs");
                const auto [found,inserted]=selected_history_rows.emplace(revision,source_row);
                if(!inserted&&found->second.json()!=source_row.json())
                    throw std::runtime_error("selected historical revision differs between unit receipts: "+revision);
            }
        }
        const auto* operation_inventory=get(*payload,"operation_frame_inventory");
        const auto* operation_observations=get(*payload,"operation_frame_observations");
        if(!operation_observations&&operation_inventory)
            operation_observations=get(*operation_inventory,"operation_frame_observations");
        if(operation_observations&&object(operation_observations)) {
            if(const auto* events=array(get(*operation_observations,"events")))for(const auto& event:*events) {
                if(belongs_to_unit(event))operation_timeline_events.emplace(event.json(),event);
            }
            if(operation_observation_mode.empty())operation_observation_mode=str(*operation_observations,"mode");
            if(const auto* rows=array(get(*operation_observations,"rows")))for(const auto& source_row:*rows) {
                auto row=source_row;const auto source=first_string(row,{"source_id"});
                rebase_source_index(row,source,manifest_source_order);
                const auto key=source+"|"+string(get(row,"thread_id"))+"|"+
                    string(get(row,"frame_identity"))+"|"+string(get(row,"start_ns"))+"|"+
                    string(get(row,"end_ns"))+"|"+string(get(row,"source_call"));
                const auto [found,inserted]=operation_observation_rows.emplace(key,row);
                if(!inserted&&found->second.json()!=row.json()) {
                    found->second["detection_state"]=-1;found->second["is_jank"]=V();
                    found->second["merge_status"]="conflicting_duplicate_frame";
                }
            }
            if(const auto* rows=array(get(*operation_observations,"coverage")))for(const auto& row:*rows) {
                if(!belongs_to_unit(row))continue;
                const auto key=first_string(row,{"source_id"})+"|"+first_string(row,{"operation_id"});
                if(!key.empty()) {
                    auto rebased=row;rebase_source_index(rebased,first_string(row,{"source_id"}),manifest_source_order);
                    operation_observation_coverage.emplace(key,std::move(rebased));
                }
            }
            if(const auto* rows=array(get(*operation_observations,"alignment")))for(const auto& row:*rows) {
                const auto source=first_string(row,{"source_id"});if(source.empty())continue;
                merge_operation_alignment(operation_observation_alignment[source],row);
            }
        }
        if(truthy(get(*payload,"legacy_checkpoint")))
        if(const auto* patterns=array(get(*payload,"cross_frame_patterns")))for(const auto& source_row:*patterns) {
            const auto id=first_string(source_row,{"id"});if(id.empty())continue;
            auto row=source_row;
            if(truthy(get(row,"legacy_source"))||truthy(get(*payload,"legacy_checkpoint"))) {
                row["status"]="candidate";row["reportable"]=false;
                row["validation_status"]="legacy_validation_receipts_unavailable";
            }
            const auto [found,inserted]=saved_legacy_patterns.emplace(id,row);
            if(!inserted&&found->second.json()!=row.json()) {
                found->second["status"]="candidate";found->second["reportable"]=false;
                found->second["merge_status"]="conflicting_duplicate_pattern";
            }
        }
        if(const auto* history=get(*payload,"history_reviews");history&&!history->null())
            history_review_shards.push_back(*history);
        if(const auto* ops=array(operation_inventory?get(*operation_inventory,"operations"):nullptr))for(const auto& op:*ops) {
            if(!belongs_to_unit(op))continue;
            const auto op_id=first_string(op,{"operation_id"});const auto source=first_string(op,{"source_id"});
            const auto side=first_string(op,{"side"});
            const auto start=string(get(op,"start_ns")),end=string(get(op,"end_ns"));
            const auto key=op_id+"|"+source+"|"+side+"|"+start+"|"+end;
            auto rebased_operation=op;rebase_source_index(rebased_operation,source,manifest_source_order);
            if(!operations.count(key))operations.emplace(key,rebased_operation);
            if(const auto* frames=array(get(op,"frames")))for(const auto& frame:*frames) {
                const auto frame_key=source+"|"+string(get(frame,"thread_id"))+"|"+
                    string(get(frame,"frame_identity"))+"|"+string(get(frame,"start_ns"))+"|"+
                    string(get(frame,"end_ns"))+"|"+string(get(frame,"source_call"));
                auto rebased_frame=frame;rebase_source_index(rebased_frame,source,manifest_source_order);
                const auto [found,inserted]=operation_frames[key].emplace(frame_key,rebased_frame);
                if(!inserted&&found->second.json()!=rebased_frame.json()) {
                    found->second["detection_state"]=-1;
                    found->second["merge_status"]="conflicting_duplicate_frame";
                }
            }
        }
        if(const auto* rows=array(get(*payload,"query_request_ledger")))for(const auto& row:*rows) {
            auto joined=row;joined["unit_identity"]=unit;query_request_ledger.push_back(std::move(joined));
        }
        if(const auto* rows=array(operation_inventory?get(*operation_inventory,"unassigned_frame_observations"):nullptr))
            for(const auto& frame:*rows) {
                const auto source=first_string(frame,{"source_id"});
                const auto key=source+"|"+string(get(frame,"thread_id"))+"|"+
                    string(get(frame,"frame_identity"))+"|"+string(get(frame,"start_ns"))+"|"+
                    string(get(frame,"end_ns"))+"|"+string(get(frame,"source_call"));
                auto rebased_frame=frame;rebase_source_index(rebased_frame,source,manifest_source_order);
                const auto [found,inserted]=unassigned_frames.emplace(key,rebased_frame);
                if(!inserted&&found->second.json()!=rebased_frame.json()) {
                    found->second["detection_state"]=-1;
                    found->second["merge_status"]="conflicting_duplicate_frame";
                }
            }
        if(const auto* rows=array(get(*payload,"operation_comparisons")))for(const auto& row:*rows) {
            const auto id=first_string(row,{"target_observation_id"});if(id.empty())continue;
            const auto* comparison=get(row,"comparison");if(!comparison)continue;
            for(const auto& baseline_id:unique_strings(get(*comparison,"baseline_observation_ids")))all_baselines.insert(baseline_id);
            if(const auto baseline_id=first_string(*comparison,{"baseline_observation_id"});!baseline_id.empty())all_baselines.insert(baseline_id);
            const auto found=comparison_by_target.find(id);
            if(found==comparison_by_target.end())comparison_by_target.emplace(id,measurement_legacy_comparison(*comparison));
            else if(found->second.json()!=measurement_legacy_comparison(*comparison).json())
                found->second=V(O{{"status","uncomparable"},{"reason","conflicting_duplicate_observation"},
                    {"target_observation_id",id},{"causal_claim",false}});
        }
        if(const auto* validation=get(*payload,"hypothesis_validation")) {
            if(const auto* rows=array(get(*validation,"unkeyed_receipts")))for(const auto& row:*rows) {
                const auto id=first_string(row,{"observation_id"});const auto mechanism=first_string(row,{"mechanism"});
                const auto key=id+"|"+mechanism+"|"+str(row,"reason");
                if(!key.empty())unkeyed_receipts.emplace(key,row);
            }
            if(const auto* rows=array(get(*validation,"hypotheses")))for(const auto& hypothesis:*rows) {
                const auto key=first_string(hypothesis,{"signature_key"});
                const auto mechanism=first_string(hypothesis,{"mechanism"});
                if(!key.empty()&&!mechanism.empty())hypotheses.emplace(mechanism+"|"+key,hypothesis);
            }
            if(const auto* rows=array(get(*validation,"matrix")))for(const auto& row:*rows) {
                const auto signature=first_string(row,{"hypothesis_key","hypothesis_id"});
                const auto id=first_string(row,{"observation_id"});if(signature.empty()||id.empty())continue;
                const auto key=signature+"|"+id;const auto found=validation_matrix.find(key);
                if(found==validation_matrix.end())validation_matrix.emplace(key,row);
                else if(str(found->second,"status")!=str(row,"status")) {
                    found->second["status"]="insufficient";
                    found->second["reason"]="conflicting_duplicate_observation_receipts";
                    found->second["impact_duration_ns"]=V();
                }
            }
        }
        reduced();
    }

    A units;
    for(const auto& [unit,info]:seen)units.emplace_back(O{{"unit_identity",unit},
        {"analysis_fingerprint",info.fingerprint}});
    std::int64_t target_source_count=0,baseline_source_count=0;
    for(const auto& source:source_identities) {
        const auto side=first_string(source,{"side"});
        if(side=="target")++target_source_count;else if(side=="baseline")++baseline_source_count;
    }
    std::stable_sort(source_identities.begin(),source_identities.end(),[&](const V& left,const V& right) {
        const auto left_order=manifest_source_order.find(first_string(left,{"source_id"}));
        const auto right_order=manifest_source_order.find(first_string(right,{"source_id"}));
        const auto li=left_order==manifest_source_order.end()?(std::numeric_limits<std::size_t>::max)():left_order->second;
        const auto ri=right_order==manifest_source_order.end()?(std::numeric_limits<std::size_t>::max)():right_order->second;
        return li<ri;
    });
    const auto project_receipt_index=[&] {
        check_cancelled(control);return V(std::move(accepted_receipts));
    };
    const auto publish_unit_metadata=[&](V& result,V& reduction) {
        result["receipt_index"]=project_receipt_index();
        for(const auto* field:{"unit_count","units","source_identities",
                "target_source_count","baseline_source_count","case_comparison_contracts"})
            result[field]=std::move(reduction[field]);
    };
    const auto work_summary_binding=[&] {
        const auto summary_identity=[](const V* value)->V {
            if(!value)return V();
            if(const auto* text=std::get_if<std::string>(&value->data))return text->size()<=256?V(*text):V();
            return V();
        };
        return V(O{{"analysis_fingerprint",summary_identity(get(frozen_input,"analysis_fingerprint"))},
            {"kind",summary_identity(get(frozen_input,"kind"))},
            {"reference_table_limited",work_summary_refs_limited},
            {"expected_source_count",I(manifest&&array(get(*manifest,"sources"))?array(get(*manifest,"sources"))->size():0)},
            {"excluded_source_count",I(array(get(frozen_input,"excluded_sources"))?array(get(frozen_input,"excluded_sources"))->size():0)}});
    };
    if(independent_windows) {
        if(progress)progress->enter("work_evidence");
        EvidenceMemoryReservation work_reservation;
        auto summaries=reduce_work_evidence(work_summary_refs,work_summary_binding(),control,{},&work_reservation);
        if(completed_reservation)*completed_reservation=work_reservation;
        V reduction=O{{"schema","native-analysis-unit-reduction/1"},
            {"status",seen.empty()?"failed":partial_analysis?"partial":"complete"},
            {"unit_count",I(seen.size())},{"units",std::move(units)},
            {"source_identities",std::move(source_identities)},
            {"target_source_count",target_source_count},{"baseline_source_count",baseline_source_count},
            {"case_comparison_contracts",A{}}};
        if(progress)progress->enter("business_projection");
        auto result=compose_business_result(business_analyses,reduction,frozen_input,control,finding_rows);
        for(auto& field:std::get<O>(summaries.data))result[field.first]=std::move(field.second);
        publish_unit_metadata(result,reduction);
        return result;
    }

    if(progress)progress->enter("global_reduction");
    std::vector<std::int64_t> all_durations;
    for(const auto& item:target_durations)all_durations.push_back(item.second);
    const auto center=median(all_durations);std::vector<std::int64_t> deviations;
    for(const auto value:all_durations)deviations.push_back(std::llabs(value-center));
    const auto severe_limit=all_durations.empty()?0:center+std::max<std::int64_t>({
        static_cast<std::int64_t>(std::llround(median(deviations)*3.0*1.4826)),
        static_cast<std::int64_t>(std::llround(center*.25)),1000000});
    A merged_candidates;std::set<std::string> investigated,deferred;
    for(auto& [key,aggregate]:candidates) {
        const auto count=aggregate.members.size();std::vector<std::int64_t> durations,deltas;
        A member_ids,member_rows,reasons;
        std::int64_t maximum=0;
        for(const auto& [id,member]:aggregate.members) {
            member_ids.emplace_back(id);member_rows.push_back(member);
            if(const auto duration=int_at(member,"duration_ns")){durations.push_back(*duration);maximum=std::max(maximum,*duration);}
            if(const auto delta=int_at(member,"paired_delta_ns"))deltas.push_back(*delta);
        }
        const bool duration_complete=durations.size()==count;
        const bool paired_delta_complete=deltas.size()==count;
        const bool repeated=count>=2;const bool severe=duration_complete&&maximum>severe_limit;
        const bool explicit_target=aggregate.reasons.count("explicit_target_jank")!=0;
        const auto delta=median(deltas);const bool worsened=paired_delta_complete&&delta>0;
        const bool eligible=explicit_target||repeated||severe||worsened;
        if(explicit_target)reasons.emplace_back("explicit_target_jank");
        if(repeated)reasons.emplace_back("repeated_population_clue");
        if(severe)reasons.emplace_back("robust_severity_outlier");
        if(worsened)reasons.emplace_back("trusted_baseline_worsening");
        if(!eligible)reasons.emplace_back("isolated_low_priority_clue");
        const auto prevalence=static_cast<double>(count)/std::max<std::size_t>(1,all_targets.size());
        const auto severity=duration_complete?static_cast<double>(maximum)/
            std::max<std::int64_t>(1,severe_limit):0.0;
        const auto delta_ratio=!paired_delta_complete||!duration_complete?0.0:
            static_cast<double>(std::max<std::int64_t>(0,delta))/
            std::max<std::int64_t>(1,median(durations));
        auto row=aggregate.row;
        row["candidate_key"]=key;row["member_observation_ids"]=V(std::move(member_ids));
        row["member_observations"]=V(std::move(member_rows));row["affected_frames"]=static_cast<std::int64_t>(count);
        row["prevalence"]=prevalence;
        row["median_duration_ns"]=duration_complete?V(median(durations)):V();
        row["duration_coverage"]=O{{"known",static_cast<std::int64_t>(durations.size())},
            {"total",static_cast<std::int64_t>(count)},
            {"unknown",static_cast<std::int64_t>(count-durations.size())},{"complete",duration_complete}};
        row["median_paired_delta_ns"]=paired_delta_complete?V(delta):V();
        row["paired_delta_coverage"]=O{{"known",static_cast<std::int64_t>(deltas.size())},
            {"total",static_cast<std::int64_t>(count)},
            {"unknown",static_cast<std::int64_t>(count-deltas.size())},{"complete",paired_delta_complete}};
        row["statistic_coverage"]=O{{"duration_complete",duration_complete},
            {"paired_delta_complete",paired_delta_complete}};
        row["score"]=std::min(1.0,prevalence)*.45+std::min(2.0,severity)/2*.35+
            std::min(1.0,delta_ratio)*.20;
        row["status"]=eligible?V("investigate"):V("deferred");row["reasons"]=V(std::move(reasons));
        for(const auto& member:aggregate.members)(eligible?investigated:deferred).insert(member.first);
        merged_candidates.push_back(std::move(row));
    }
    std::stable_sort(merged_candidates.begin(),merged_candidates.end(),[](const V& a,const V& b) {
        if(str(a,"status")!=str(b,"status"))return str(a,"status")=="investigate";
        const auto ac=int_at(a,"affected_frames").value_or(0),bc=int_at(b,"affected_frames").value_or(0);
        if(ac!=bc)return ac>bc;
        const auto as=num_at(a,"score").value_or(0),bs=num_at(b,"score").value_or(0);
        return as==bs?str(a,"id")<str(b,"id"):as>bs;
    });
    A deferred_values,investigate_values;
    for(const auto& candidate:merged_candidates)if(str(candidate,"status")=="investigate") {
        for(const auto& id:unique_strings(get(candidate,"member_observation_ids")))investigate_values.emplace_back(id);
    } else for(const auto& id:unique_strings(get(candidate,"member_observation_ids")))deferred_values.emplace_back(id);
    std::set<std::string> investigate_unique,deferred_unique;
    for(const auto& id:investigate_values)investigate_unique.insert(string(&id));
    for(const auto& id:deferred_values)if(!investigate_unique.count(string(&id)))deferred_unique.insert(string(&id));
    A investigate_array,deferred_array;
    for(const auto& id:investigate_unique)investigate_array.emplace_back(id);
    for(const auto& id:deferred_unique)deferred_array.emplace_back(id);
    V population=V(O{{"schema","population-discovery/1"},{"target_population",static_cast<std::int64_t>(all_targets.size())},
        {"candidates",V(std::move(merged_candidates))},{"investigate_observation_ids",V(std::move(investigate_array))},
        {"deferred_observation_ids",V(std::move(deferred_array))},
        {"investigation_frames",static_cast<std::int64_t>(investigate_unique.size())},
        {"deferred_frames",static_cast<std::int64_t>(deferred_unique.size())},
        {"coverage_ratio",static_cast<double>(investigate_unique.size())/std::max<std::size_t>(1,all_targets.size())},
        {"severity_limit_ns",severe_limit}});

    A global_representative_groups,global_representative_ids;
    for(const auto& id:representative_ids)global_representative_ids.emplace_back(id);
    for(auto& [group_id,group]:representative_groups) {
        A members,reps;for(const auto& id:group.members)members.emplace_back(id);
        for(const auto& entry:group.reps)reps.push_back(entry.second);
        auto row=group.row;row["member_observation_ids"]=V(std::move(members));
        row["representatives"]=V(std::move(reps));
        row["population_frames"]=static_cast<std::int64_t>(group.members.size());
        row["id"]=group_id;global_representative_groups.push_back(std::move(row));
    }
    V representative_plan=V(O{{"schema","representative-selection/1"},
        {"status","combined_unit_shards"},{"selection_basis","preserved_per_unit_selection"},
        {"groups",V(std::move(global_representative_groups))},
        {"representative_observation_ids",V(std::move(global_representative_ids))},
        {"selected_target_frames",static_cast<std::int64_t>(all_targets.size())},
        {"representative_frames",static_cast<std::int64_t>(representative_ids.size())}});
    A global_deep_targets,global_deep_facts,global_population_ids,global_deferred,global_control_ids_rows;
    A global_deep_observations,global_reference_rows,global_population_rows,global_validation_ids;
    std::set<std::string> all_deep_facts=deep_fact_ids;
    for(const auto& id:deep_target_ids) {global_deep_targets.emplace_back(id);all_deep_facts.insert(id);}
    for(const auto& id:investigation_population_ids)global_population_ids.emplace_back(id);
    for(const auto& id:deferred_target_ids)global_deferred.emplace_back(id);
    for(const auto& id:normal_control_ids)global_control_ids_rows.emplace_back(id);
    for(const auto& id:materialized_validation_ids)global_validation_ids.emplace_back(id);
    for(const auto& [id,row]:deep_observations){(void)id;global_deep_observations.push_back(row);}
    for(const auto& [id,row]:deep_reference_rows) {
        (void)id;
        global_reference_rows.push_back(row);
        for(const auto& baseline_id:unique_strings(get(row,"baseline_observation_ids")))all_deep_facts.insert(baseline_id);
    }
    for(const auto& id:all_deep_facts)global_deep_facts.emplace_back(id);
    for(const auto& [id,row]:representative_population){(void)id;global_population_rows.push_back(row);}
    if(const auto* rows=array(frozen_selected_history))for(const auto& row:*rows) {
        const auto revision=first_string(row,{"revision_id"});
        const auto found=selected_history_rows.find(revision);
        if(found!=selected_history_rows.end()&&found->second.json()!=row.json())
            throw std::runtime_error("selected history shard differs from the frozen revision snapshot: "+revision);
        selected_history_rows.emplace(revision,row);
    }
    A global_base_scopes,global_deep_requests,global_selected_history,global_selected_history_runs;
    for(const auto& [key,row]:base_measurement_scopes){(void)key;global_base_scopes.push_back(row);}
    for(const auto& [key,row]:deep_initial_requests){(void)key;global_deep_requests.push_back(row);}
    base_measurement_scopes.clear();deep_initial_requests.clear();
    std::set<std::string> selected_run_ids;
    if(const auto* rows=array(frozen_selected_history))for(const auto& selected:*rows) {
        const auto revision=first_string(selected,{"revision_id"});
        const auto found=selected_history_rows.find(revision);
        if(found!=selected_history_rows.end())global_selected_history.push_back(found->second);
    }
    else for(const auto& [revision,row]:selected_history_rows) {
        (void)revision;global_selected_history.push_back(row);
    }
    if(const auto* runs=frozen_config?array(get(*frozen_config,"history_runs")):nullptr)
        for(const auto& run:*runs) {
            const auto id=scalar_key(&run);
            if(!id.empty()&&selected_run_ids.insert(id).second)global_selected_history_runs.emplace_back(id);
        }
    for(const auto& row:global_selected_history) {
        const auto run=first_string(row,{"run_id"});
        if(!run.empty()&&selected_run_ids.insert(run).second)global_selected_history_runs.emplace_back(run);
    }
    const V global_control_ids(global_control_ids_rows);
    const V global_paired_baseline_ids(global_reference_rows);
    const auto global_representative_budget=representative_budget==(std::numeric_limits<std::int64_t>::max)()?3:representative_budget;
    if(actual_materialization_recorded) {
        global_deferred.clear();
        for(const auto& id:investigation_population_ids)if(!materialized_fact_ids.count(id))global_deferred.emplace_back(id);
    }
    A global_actual_rounds,global_materialized_facts,global_supported_representatives,global_actual_validation_targets;
    for(const auto& id:materialized_fact_ids)global_materialized_facts.emplace_back(id);
    for(const auto& id:supported_representative_ids)global_supported_representatives.emplace_back(id);
    for(const auto& id:actual_validation_target_ids)global_actual_validation_targets.emplace_back(id);
    for(const auto& entry:deep_rounds_by_unit)for(const auto& round:entry.second) {
        auto row=round;
        if(deep_rounds_by_unit.size()>1) {
            row["unit_identity"]=entry.first;
            row["source_ids"]=deep_round_sources_by_unit[entry.first];
        }
        global_actual_rounds.push_back(std::move(row));
    }
    V deep_plan=V(O{{"schema","deep-investigation-plan/1"},{"status","combined_unit_shards"},
        {"materialized_fact_ids",V(std::move(global_materialized_facts))},
        {"supported_representative_ids",V(std::move(global_supported_representatives))},
        {"validation_target_ids",V(std::move(global_actual_validation_targets))},{"rounds",V(std::move(global_actual_rounds))},
        {"representative_target_ids",V(std::move(global_deep_targets))},
        {"representative_fact_ids",V(std::move(global_deep_facts))},
        {"baseline_reference_ids",V(std::move(global_reference_rows))},
        {"investigation_population_ids",V(std::move(global_population_ids))},
        {"deep_observations",V(std::move(global_deep_observations))},
        {"normal_control_ids",V(std::move(global_control_ids_rows))},
        {"deferred_target_ids",V(std::move(global_deferred))},
        {"representative_population",V(std::move(global_population_rows))},
        {"materialized_validation_observation_ids",V(std::move(global_validation_ids))},
        {"max_representatives_per_group",global_representative_budget},
        {"max_normal_control_frames_per_source",normal_control_budget},
        {"initial_query_count",static_cast<std::int64_t>(all_deep_facts.size()+normal_control_ids.size())},
        {"base_measurement_plan",O{{"schema","population-base-measurement/1"},
            {"status","original_scopes_already_materialized"},{"profile","all"},
            {"scope_count",static_cast<std::int64_t>(global_base_scopes.size())},
            {"scopes",V(std::move(global_base_scopes))},{"mechanism_check_complete",false}}},
        {"deep_request_plan",O{{"schema","population-deep-request-plan/1"},{"profile","all"},
            {"requests",V(std::move(global_deep_requests))},
            {"representative_target_ids",copy(get(representative_plan,"representative_observation_ids"))},
            {"normal_control_ids",global_control_ids},{"paired_baseline_ids",global_paired_baseline_ids}}},
        {"selected_history",V(std::move(global_selected_history))},
        {"selected_history_runs",V(std::move(global_selected_history_runs))},
        {"selected_history_query_budget",history_query_budget==(std::numeric_limits<std::int64_t>::max)()?V(8):V(history_query_budget)},
        {"history_dataset_id",manifest?copy(get(*manifest,"run_id")):V()},
        {"history_evidence_snapshot",first_string(frozen_input,{"analysis_fingerprint","fingerprint"})}});

    // Decide after merging all shards: a baseline-only shard may belong to a
    // target fault in another source of this exact case/execution/operation.
    std::map<std::string,std::set<std::string>> operation_source_apps;
    for(const auto* analysis:business_analyses.select({"sources"}))
        if(const auto* sources=array(get(*analysis,"sources")))for(const auto& source:*sources)
            if(const auto* apps=array(get(source,"frame_applications")))for(const auto& app:*apps)
                if(!string(&app).empty())operation_source_apps[str(source,"source_id")].insert(string(&app));
    const auto operation_scope=[&](const V& row) {
        auto scope=copy(get(row,"scope"));if(!object(&scope))scope=V::object();
        if(first_string(scope,{"application","application_name","app_name"}).empty()) {
            const auto found=operation_source_apps.find(str(row,"source_id"));
            if(found!=operation_source_apps.end()&&found->second.size()==1)scope["application"]=*found->second.begin();
        }
        return scope;
    };
    std::map<std::pair<std::string,std::string>,std::string> operation_cohort_cache;
    const auto operation_cohort=[&](const V& row)->const std::string& {
        const auto key=std::make_pair(str(row,"source_id"),str(row,"operation_id"));
        const auto found=operation_cohort_cache.find(key);
        if(found!=operation_cohort_cache.end())return found->second;
        const auto scope=operation_scope(row);const auto identity=operation_identity(scope,"");
        // Unknown/ambiguous applications may keep their own source context,
        // but do not authorize borrowing another source/application's baseline.
        const auto cohort=first_string(scope,{"application","application_name","app_name"}).empty()?
            str(row,"source_id")+"|"+identity:identity;
        return operation_cohort_cache.emplace(key,cohort).first->second;
    };
    std::set<std::string> target_fault_operations;
    for(const auto& [key,op]:operations) {
        if(str(op,"side")!="target")continue;
        const auto found=operation_frames.find(key);if(found==operation_frames.end())continue;
        for(const auto& frame:found->second)
            if(operation_projection::target_fault(0,int_at(frame.second,"detection_state").value_or(-1))) {
                const auto id=operation_cohort(op);if(!id.empty())target_fault_operations.insert(id);
                break;
            }
    }
    A operation_rows,unassigned_rows;std::int64_t operation_frame_count=0,normal_frames=0,anomaly_frames=0,unknown_frames=0,assigned_frames=0;
    for(auto& [key,op]:operations) {
        if(!target_fault_operations.count(operation_cohort(op)))continue;
        op["selected_as_problem_operation"]=true;
        const auto frames=operation_frames.find(key);A rows;std::int64_t normal=0,anomaly=0,unknown=0;
        if(frames!=operation_frames.end())for(const auto& [frame_key,frame]:frames->second) {
            (void)frame_key;rows.push_back(frame);
            const auto state=int_at(frame,"detection_state").value_or(-1);
            if(state<0)++unknown;else if(state==0)++normal;else ++anomaly;
        }
        op["frames"]=V(std::move(rows));op["frame_count"]=static_cast<std::int64_t>(normal+anomaly+unknown);
        op["normal_frames"]=normal;op["anomaly_frames"]=anomaly;op["unmeasured_frames"]=unknown;
        operation_frame_count+=normal+anomaly+unknown;assigned_frames+=normal+anomaly+unknown;
        normal_frames+=normal;anomaly_frames+=anomaly;unknown_frames+=unknown;operation_rows.push_back(op);
    }
    for(const auto& [key,frame]:unassigned_frames) {
        (void)key;unassigned_rows.push_back(frame);++operation_frame_count;
        const auto state=int_at(frame,"detection_state").value_or(-1);
        if(state<0)++unknown_frames;else if(state==0)++normal_frames;else ++anomaly_frames;
    }
    std::stable_sort(unassigned_rows.begin(),unassigned_rows.end(),[](const V& left,const V& right) {
        const auto li=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        const auto ri=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        if(li!=ri)return li<ri;
        return std::make_tuple(int_at(left,"start_ns").value_or(0),int_at(left,"end_ns").value_or(0),
                   int_at(left,"thread_id").value_or(0),int_at(left,"frame_identity").value_or(0))<
               std::make_tuple(int_at(right,"start_ns").value_or(0),int_at(right,"end_ns").value_or(0),
                   int_at(right,"thread_id").value_or(0),int_at(right,"frame_identity").value_or(0));
    });
    std::stable_sort(operation_rows.begin(),operation_rows.end(),[](const V& left,const V& right) {
        const auto li=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        const auto ri=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        if(li!=ri)return li<ri;
        return std::make_tuple(int_at(left,"start_ns").value_or(0),int_at(left,"end_ns").value_or(0),
                   first_string(left,{"operation_id"}))<
               std::make_tuple(int_at(right,"start_ns").value_or(0),int_at(right,"end_ns").value_or(0),
                   first_string(right,{"operation_id"}));
    });
    A comparison_rows;
    std::map<std::string,std::int64_t> comparison_status_counts;
    std::vector<std::int64_t> metric_deltas;
    std::vector<std::pair<std::string,V>> ordered_comparisons(comparison_by_target.begin(),comparison_by_target.end());
    std::map<std::string,std::int64_t> target_order_by_observation;
    for(const auto& [key,view]:scope_view_rows) {
        (void)key;const auto id=first_string(view,{"observation_id"});
        if(!id.empty())target_order_by_observation.emplace(id,
            int_at(view,"source_index").value_or((std::numeric_limits<std::int64_t>::max)()));
    }
    const auto target_source_order=[&](const std::string& id) {
        const auto found=target_order_by_observation.find(id);
        if(found!=target_order_by_observation.end())return found->second;
        return (std::numeric_limits<std::int64_t>::max)();
    };
    std::stable_sort(ordered_comparisons.begin(),ordered_comparisons.end(),[&](const auto& left,const auto& right) {
        const auto li=target_source_order(left.first),ri=target_source_order(right.first);
        return li==ri?left.first<right.first:li<ri;
    });
    for(const auto& [id,comparison]:ordered_comparisons) {
        comparison_rows.emplace_back(O{{"target_observation_id",id},{"comparison",comparison}});
        ++comparison_status_counts[str(comparison,"status")];
        if(const auto delta=int_at(comparison,"metric_delta"))metric_deltas.push_back(*delta);
    }
    // Local representative catalogues may omit a mechanism already supported
    // by a different finding in that unit. Once another unit supplies that
    // exact global signature, retain the measured positive without querying
    // facts again or replacing an existing conservative assessment.
    std::set<std::pair<std::string,std::string>> assessed_hypothesis_observations;
    for(const auto& entry:validation_matrix)
        assessed_hypothesis_observations.emplace(first_string(entry.second,{"hypothesis_id","hypothesis_key"}),
            str(entry.second,"observation_id"));
    {
    struct PositiveFinding {
        std::size_t analysis_index=0,row_index=0;
        bool application_complete=false;
        V evidence;
    };
    std::map<std::string,PositiveFinding> positive_findings;
    std::set<std::string> conflicting_positive_findings;
    std::size_t positive_analysis_index=0;
    for(const auto* analysis:business_analyses.select({"findings"})) {
        check_cancelled(control);
        if(const auto* rows=array(get(*analysis,"findings")))for(std::size_t row_index=0;row_index<rows->size();++row_index) {
            const auto& finding=(*rows)[row_index];
            const auto id=str(finding,"observation_id");
            if(!all_targets.count(id)||str(finding,"side")!="target"||
               str(finding,"metric_kind")!="jank")continue;
            const auto [found,inserted]=positive_findings.try_emplace(id);
            if(inserted) {
                auto& saved=found->second;saved.analysis_index=positive_analysis_index;saved.row_index=row_index;
                saved.application_complete=application_association_complete(finding);O evidence;
                // The following consumer reads only these existing projections.
                // Keep exact duplicate comparison on the complete original row,
                // using its immutable location instead of retaining its result,
                // wait tree and native facts for every target in the run.
                for(const auto* key:{"scope_identity","hypotheses","validation_hypotheses"})
                    if(const auto* value=get(finding,key))evidence.emplace(key,copy_without_unit_render_metadata(*value));
                saved.evidence=std::move(evidence);
            } else {
                const V* original=nullptr;std::shared_ptr<const V> previous;
                if(found->second.analysis_index==positive_analysis_index)original=&(*rows)[found->second.row_index];
                else {
                    previous=business_analyses.read(found->second.analysis_index,{"findings"});
                    const auto* previous_rows=array(get(*previous,"findings"));
                    if(!previous_rows||found->second.row_index>=previous_rows->size())
                        throw std::logic_error("immutable positive finding location changed");
                    original=&(*previous_rows)[found->second.row_index];
                }
                if(measurement_legacy_business_row(*original).json()!=measurement_legacy_business_row(finding).json())
                    conflicting_positive_findings.insert(id);
            }
        }
        ++positive_analysis_index;
    }
    for(const auto& entry:positive_findings) {
        check_cancelled(control);const auto& id=entry.first;const auto& finding=entry.second.evidence;
        if(conflicting_positive_findings.count(id)||!entry.second.application_complete)continue;
        for(const auto* family:{"hypotheses","validation_hypotheses"})if(const auto* rows=array(get(finding,family)))
            for(const auto& positive:*rows) {
                if(str(positive,"status")!="supported"||exact_signature(positive).empty())continue;
                const auto key=str(positive,"mechanism")+"|"+exact_signature_display(positive);
                const auto catalogue=hypotheses.find(key);if(catalogue==hypotheses.end())continue;
                const auto matrix_key=key+"|"+id;
                const auto hid=str(catalogue->second,"id");
                if(validation_matrix.count(matrix_key)||!assessed_hypothesis_observations.emplace(hid,id).second)continue;
                const auto impact=hypothesis_impact(positive);
                validation_matrix.emplace(matrix_key,O{{"hypothesis_key",key},{"hypothesis_id",hid},
                    {"observation_id",id},{"side","target"},{"metric_kind","jank"},
                    {"scope_identity",copy(get(finding,"scope_identity"))},{"status","supported"},
                    {"reason","matching_positive_evidence"},{"impact_duration_ns",impact?V(*impact):V()}});
            }
    }
    }
    A validation_rows,hypothesis_rows;std::set<std::string> explained_targets;
    std::map<std::string,std::set<std::string>> target_support,baseline_support;
    std::map<std::string,std::set<std::string>> target_membership;
    std::map<std::string,std::map<std::string,std::int64_t>> impact_by_observation;
    std::map<std::pair<std::string,std::string>,std::string> validation_statuses;
    for(const auto& [key,row]:validation_matrix) {
        (void)key;
        validation_rows.push_back(row);const auto hid=first_string(row,{"hypothesis_id","hypothesis_key"});
        const auto id=first_string(row,{"observation_id"});const auto side=first_string(row,{"side"});
        validation_statuses[{hid,id}]=str(row,"status");
        if(str(row,"status")=="supported") {
            if(side=="target") {
                if(all_targets.count(id)) {
                    target_support[hid].insert(id);target_membership[id].insert(hid);
                    explained_targets.insert(id);
                    if(const auto amount=int_at(row,"impact_duration_ns"))impact_by_observation[id][hid]=*amount;
                }
            }
            if(side=="baseline")baseline_support[hid].insert(id);
        }
    }
    for(const auto& [key,hypothesis]:hypotheses) {
        (void)key;
        const auto hid=first_string(hypothesis,{"id"});
        A targets,baselines,unknown_targets,unknown_baselines;
        for(const auto& id:target_support[hid])targets.emplace_back(id);
        for(const auto& id:baseline_support[hid])baselines.emplace_back(id);
        bool unknown_target=false,unknown_baseline=false;
        std::set<std::string> checked_targets;
        for(const auto& entry:validation_matrix)if(first_string(entry.second,{"hypothesis_id","hypothesis_key"})==hid&&
                str(entry.second,"side")=="target"&&all_targets.count(str(entry.second,"observation_id")))
            checked_targets.insert(str(entry.second,"observation_id"));
        for(const auto& id:all_targets)if(!checked_targets.count(id)) {
            unknown_targets.emplace_back(id);unknown_target=true;
        }
        for(const auto& [validation_key,row]:validation_matrix)if(first_string(row,{"hypothesis_id","hypothesis_key"})==hid&&
            (str(row,"status")=="unassessed"||str(row,"status")=="insufficient")) {
            (void)validation_key;
            if(str(row,"side")=="target"&&all_targets.count(first_string(row,{"observation_id"}))) {
                unknown_targets.emplace_back(first_string(row,{"observation_id"}));unknown_target=true;
            }
            else if(str(row,"side")=="baseline"){unknown_baselines.emplace_back(first_string(row,{"observation_id"}));unknown_baseline=true;}
        }
        auto merged=hypothesis;merged["target_supported_observation_ids"]=V(std::move(targets));
        merged["baseline_supported_observation_ids"]=V(std::move(baselines));
        merged["target_unassessed_observation_ids"]=V(std::move(unknown_targets));
        merged["baseline_unassessed_observation_ids"]=V(std::move(unknown_baselines));
        merged["validation_complete"]=!unknown_target;merged["baseline_validation_complete"]=!unknown_baseline;
        hypothesis_rows.push_back(std::move(merged));
    }
    const auto candidate_explained_targets=explained_targets;
    std::set<std::string> complete_hypothesis_ids;
    for(const auto& hypothesis:hypothesis_rows)if(truthy(get(hypothesis,"validation_complete")))
        complete_hypothesis_ids.insert(str(hypothesis,"id"));
    explained_targets.clear();target_membership.clear();
    for(const auto& id:complete_hypothesis_ids)for(const auto& observation:target_support[id])
        if(all_targets.count(observation)) {
            explained_targets.insert(observation);target_membership[observation].insert(id);
        }
    const auto explained_count=static_cast<std::int64_t>(explained_targets.size());
    A candidate_unexplained_ids;
    for(const auto& id:all_targets)if(!candidate_explained_targets.count(id))candidate_unexplained_ids.emplace_back(id);
    A unexplained_ids;for(const auto& id:all_targets)if(!explained_targets.count(id))unexplained_ids.emplace_back(id);
    A global_representative_ids_value,unkeyed_receipt_rows;
    for(const auto& id:representative_ids)global_representative_ids_value.emplace_back(id);
    for(const auto& [key,row]:unkeyed_receipts){(void)key;unkeyed_receipt_rows.push_back(row);}
    A global_normal_control_matrix;
    for(const auto& row:validation_rows)if(str(row,"role")=="normal_control")
        global_normal_control_matrix.push_back(row);
    V validation=V(O{{"schema","hypothesis-validation/1"},
        {"status",unkeyed_receipts.empty()?V("combined_unit_shards"):V("partial_signature_contract")},
        {"rounds",V::array()},{"representative_observation_ids",V(std::move(global_representative_ids_value))},
        {"hypotheses",V(std::move(hypothesis_rows))},
        {"target_jank_frames",static_cast<std::int64_t>(all_targets.size())},{"explained_target_frames",explained_count},
        {"unexplained_target_observation_ids",V(std::move(unexplained_ids))},
        {"candidate_explained_target_frames",static_cast<std::int64_t>(candidate_explained_targets.size())},
        {"candidate_unexplained_target_observation_ids",V(std::move(candidate_unexplained_ids))},
        {"coverage_ratio",std::round(static_cast<double>(explained_count)/std::max<std::size_t>(1,all_targets.size())*10000.)/10000.},
        {"matrix",V(std::move(validation_rows))},{"normal_control_matrix",V(std::move(global_normal_control_matrix))},
        {"unkeyed_receipts",V(std::move(unkeyed_receipt_rows))},
        {"signature_catalogue_complete",unkeyed_receipts.empty()}});
    std::map<std::string,std::set<std::string>> target_to_baselines,baseline_to_targets;
    for(const auto& [id,comparison]:comparison_by_target) {
        auto baseline_ids=unique_strings(get(comparison,"baseline_observation_ids"));
        if(const auto baseline_id=first_string(comparison,{"baseline_observation_id"});!baseline_id.empty())baseline_ids.push_back(baseline_id);
        for(const auto& baseline_id:baseline_ids) {
            target_to_baselines[id].insert(baseline_id);baseline_to_targets[baseline_id].insert(id);
        }
    }
    A problems,primary_assignment;
    if(const auto* rows=array(get(validation,"hypotheses")))for(const auto& hypothesis:*rows) {
        const auto id=first_string(hypothesis,{"id"});
        if(id.empty()||!complete_hypothesis_ids.count(id))continue;
        const auto& baselines=baseline_support[id];
        std::set<std::string> targets;
        for(const auto& target_id:target_support[id])if(all_targets.count(target_id))targets.insert(target_id);
        A target_ids_for_hypothesis,baseline_ids_for_hypothesis,new_ids,persistent_ids;
        A improved_ids,unknown_ids,unknown_improvement_ids,unmatched_ids;
        std::vector<std::int64_t> impacts;
        std::int64_t exclusive=0,overlap=0;
        for(const auto& target_id:targets) {
            target_ids_for_hypothesis.emplace_back(target_id);
            const auto references=target_to_baselines[target_id];
            if(references.empty())unmatched_ids.emplace_back(target_id);
            else {
                bool supported_baseline=false,all_refuted=true;
                for(const auto& ref:references) {
                    supported_baseline=supported_baseline||baselines.count(ref)!=0;
                    const auto status=validation_statuses[{id,ref}];
                    if(status!="refuted"&&status!="not_applicable")all_refuted=false;
                }
                if(supported_baseline)persistent_ids.emplace_back(target_id);
                else if(all_refuted)new_ids.emplace_back(target_id);
                else unknown_ids.emplace_back(target_id);
            }
            const auto member=target_membership.find(target_id);
            if(member!=target_membership.end()&&member->second.size()==1)++exclusive;else ++overlap;
            if(const auto found=impact_by_observation.find(target_id);found!=impact_by_observation.end())
                if(const auto amount=found->second.find(id);amount!=found->second.end())impacts.push_back(amount->second);
        }
        for(const auto& baseline_id:baselines) {
            baseline_ids_for_hypothesis.emplace_back(baseline_id);
            const auto targets_linked=baseline_to_targets[baseline_id];if(targets_linked.empty())continue;
            bool all_improved=true;
            bool linked_target_supported=false;
            for(const auto& target_id:targets_linked) {
                const auto status=validation_statuses[{id,target_id}];
                if(status!="refuted"&&status!="not_applicable")all_improved=false;
                if(std::find(targets.begin(),targets.end(),target_id)!=targets.end())linked_target_supported=true;
            }
            if(all_improved)improved_ids.emplace_back(baseline_id);
            else if(!linked_target_supported)unknown_improvement_ids.emplace_back(baseline_id);
        }
        const auto impact_known=static_cast<std::int64_t>(impacts.size());
        const auto impact_total=static_cast<std::int64_t>(targets.size());
        const bool impact_complete=impact_known==impact_total&&impact_total>0;
        const auto median_impact=impact_complete?V(median(std::move(impacts))):V();
        auto problem=O{{"hypothesis_id",id},{"signature_key",copy(get(hypothesis,"signature_key"))},
            {"title",copy(get(hypothesis,"title"))},{"mechanism",copy(get(hypothesis,"mechanism"))},
            {"target_affected_frames",static_cast<std::int64_t>(targets.size())},
            {"baseline_affected_frames",static_cast<std::int64_t>(baselines.size())},
            {"median_impact_ns",median_impact},
            {"impact_coverage",O{{"known",impact_known},{"total",impact_total},{"complete",impact_complete}}},
            {"new_frames",static_cast<std::int64_t>(new_ids.size())},
            {"persistent_frames",static_cast<std::int64_t>(persistent_ids.size())},
            {"improved_frames",static_cast<std::int64_t>(improved_ids.size())},
            {"unknown_transition_frames",static_cast<std::int64_t>(unknown_ids.size())},
            {"unknown_improvement_frames",static_cast<std::int64_t>(unknown_improvement_ids.size())},
            {"unmatched_frames",static_cast<std::int64_t>(unmatched_ids.size())},
            {"exclusive_frames",exclusive},{"overlap_frames",overlap},{"primary_frames",0},
            {"target_observation_ids",V(std::move(target_ids_for_hypothesis))},
            {"baseline_observation_ids",V(std::move(baseline_ids_for_hypothesis))},
            {"new_observation_ids",V(std::move(new_ids))},{"persistent_observation_ids",V(std::move(persistent_ids))},
            {"improved_observation_ids",V(std::move(improved_ids))},
            {"unknown_transition_observation_ids",V(std::move(unknown_ids))},
            {"unknown_improvement_observation_ids",V(std::move(unknown_improvement_ids))},
            {"unmatched_observation_ids",V(std::move(unmatched_ids))}};
        problems.emplace_back(std::move(problem));
    }
    for(const auto& [target_id,members]:target_membership) {
        auto best=members.begin();std::int64_t best_impact=0;bool best_known=false;
        for(auto candidate=members.begin();candidate!=members.end();++candidate) {
            std::optional<std::int64_t> impact_value;
            if(const auto row=impact_by_observation.find(target_id);row!=impact_by_observation.end())
                if(const auto value=row->second.find(*candidate);value!=row->second.end())impact_value=value->second;
            const bool known=impact_value.has_value();
            if((known&&!best_known)||(known==best_known&&known&&*impact_value>best_impact)||
                    (known==best_known&&(!known||*impact_value==best_impact)&&*candidate>*best)) {
                best=candidate;best_impact=known?*impact_value:0;best_known=known;
            }
        }
        primary_assignment.emplace_back(O{{"observation_id",target_id},{"hypothesis_id",*best}});
        for(auto& problem:problems)if(first_string(problem,{"hypothesis_id"})==*best)
            problem["primary_frames"]=int_at(problem,"primary_frames").value_or(0)+1;
    }
    std::stable_sort(problems.begin(),problems.end(),[](const V& a,const V& b) {
        const auto an=int_at(a,"new_frames").value_or(0),bn=int_at(b,"new_frames").value_or(0);
        if(an!=bn)return an>bn;
        const auto ac=int_at(a,"target_affected_frames").value_or(0),bc=int_at(b,"target_affected_frames").value_or(0);
        if(ac!=bc)return ac>bc;
        const auto ap=int_at(a,"primary_frames").value_or(0),bp=int_at(b,"primary_frames").value_or(0);
        if(ap!=bp)return ap>bp;
        return str(a,"title")<str(b,"title");
    });
    const auto overlap_count=static_cast<std::int64_t>(std::count_if(target_membership.begin(),target_membership.end(),
        [](const auto& item){return item.second.size()>1;}));
    V impact=V(O{{"schema","impact-attribution/2"},{"problems",V(std::move(problems))},
        {"target_jank_frames",static_cast<std::int64_t>(all_targets.size())},
        {"explained_union_frames",explained_count},{"unexplained_frames",static_cast<std::int64_t>(all_targets.size()-explained_count)},
        {"unexplained_target_observation_ids",copy(get(validation,"unexplained_target_observation_ids"))},
        {"overlap_frames",overlap_count},{"accounting_complete",explained_count<=static_cast<std::int64_t>(all_targets.size())},
        {"primary_assignment",V(std::move(primary_assignment))}});
    std::map<std::string,std::int64_t> status_counts;
    for(const auto& [status,count]:comparison_status_counts)status_counts[status]=count;
    A baseline_ids_value;for(const auto& id:all_baselines)baseline_ids_value.emplace_back(id);
    std::map<std::string,bool> hypothesis_complete;
    if(const auto* rows=array(get(validation,"hypotheses")))for(const auto& hypothesis:*rows) {
        const auto id=first_string(hypothesis,{"id"});if(!id.empty())
            hypothesis_complete[id]=truthy(get(hypothesis,"validation_complete"));
    }
    std::map<std::string,std::string> hypothesis_id_by_signature;
    if(const auto* rows=array(get(validation,"hypotheses")))for(const auto& hypothesis:*rows) {
        const auto signature=exact_signature(hypothesis);
        const auto id=first_string(hypothesis,{"id"});
        if(!signature.empty()&&!id.empty())hypothesis_id_by_signature.emplace(signature,id);
    }
    std::map<std::string,std::int64_t> primary_frames_by_hypothesis;
    for(const auto& assignment:impact.at("primary_assignment").items())
        ++primary_frames_by_hypothesis[first_string(assignment,{"hypothesis_id"})];
    A global_groups,global_formal_groups;std::set<std::string> grouped_targets;
    for(const auto& [id,saved]:grouped_rows) {
        auto row=saved;A members,candidate_members,unverified;
        const auto group_signature=exact_signature(saved);
        auto hypothesis_id=first_string(saved,{"hypothesis_id"});
        if(hypothesis_id.empty()) {
            const auto match=hypothesis_id_by_signature.find(group_signature);
            if(match!=hypothesis_id_by_signature.end())hypothesis_id=match->second;
        }
        std::vector<std::int64_t> member_impacts;std::int64_t exclusive=0,overlap=0;
        for(const auto& member:grouped_members[id])if(all_targets.count(member)) {
            candidate_members.emplace_back(member);
            const auto status=validation_statuses[{hypothesis_id,member}];
            if(!hypothesis_id.empty()&&status=="supported") {
                members.emplace_back(member);grouped_targets.insert(member);
                const auto found=impact_by_observation.find(member);
                if(found!=impact_by_observation.end()) {
                    const auto impact=found->second.find(hypothesis_id);
                    if(impact!=found->second.end())member_impacts.push_back(impact->second);
                }
                const auto memberships=target_membership.find(member);
                if(memberships!=target_membership.end()&&memberships->second.size()>1)++overlap;
                else ++exclusive;
            } else unverified.emplace_back(member);
        }
        if(candidate_members.empty())continue;
        const auto supported_count=static_cast<std::int64_t>(members.size());
        const bool complete=!hypothesis_id.empty()&&!conflicting_group_identities.count(id)&&
            truthy(get(saved,"validation_complete"))&&hypothesis_complete[hypothesis_id]&&
            unverified.empty()&&supported_count==static_cast<std::int64_t>(candidate_members.size());
        row["hypothesis_id"]=hypothesis_id.empty()?V():V(hypothesis_id);
        row["candidate_observation_ids"]=V(std::move(candidate_members));
        row["unverified_observation_ids"]=V(std::move(unverified));
        const auto supported_member_count=members.size();
        const bool complete_member_impacts=member_impacts.size()==supported_member_count&&!member_impacts.empty();
        const auto median_member_impact=complete_member_impacts?V(median(std::move(member_impacts))):V();
        row["affected_observation_ids"]=V(std::move(members));
        row["affected_frames"]=supported_count;row["target_affected_frames"]=supported_count;
        row["exclusive_frames"]=exclusive;row["overlap_frames"]=overlap;
        row["primary_frames"]=primary_frames_by_hypothesis[hypothesis_id];
        row["median_impact_ns"]=median_member_impact;
        row["validation_complete"]=complete;
        if(!complete)row["status"]="insufficient";
        global_groups.push_back(row);
        if(complete)global_formal_groups.push_back(std::move(row));
    }
    A unexplained_group_ids,global_scope_views;
    for(const auto& id:all_targets)if(!grouped_targets.count(id))unexplained_group_ids.emplace_back(id);
    for(const auto& [key,row]:scope_view_rows){(void)key;global_scope_views.push_back(row);}
    const auto global_population_key=[](const V& view) {
        const auto* scope=get(view,"scope");const auto source=first_string(view,{"source_id"});
        O identity;
        const auto platform=scope?first_string(*scope,{"platform"}):std::string();
        const auto application=scope?first_string(*scope,{"application","application_name","app_name"}):std::string();
        identity["platform"]=platform.empty()?V("unknown-source:"+source):V(platform);
        identity["application"]=application.empty()?V("unknown-source:"+source):V(application);
        if(scope)for(const auto* field:{"process_role","thread_role"})if(has(*scope,field))
            identity[field]=copy(get(*scope,field));
        if(has(view,"metric_definition_id")&&!copy(get(view,"metric_definition_id")).null())
            identity["metric_definition_id"]=copy(get(view,"metric_definition_id"));
        return V(std::move(identity)).json();
    };
    std::map<std::string,const V*> global_views_by_id;
    std::map<std::string,std::set<std::string>> global_target_population;
    std::map<std::string,std::vector<const V*>> global_controls;
    for(const auto& view:global_scope_views) {
        const auto id=first_string(view,{"observation_id"});if(!id.empty())global_views_by_id[id]=&view;
        const auto key=global_population_key(view);
        if(str(view,"side")=="target"&&str(view,"metric_kind")=="jank"&&all_targets.count(id))
            global_target_population[key].insert(id);
        if(str(view,"side")=="target"&&str(view,"metric_kind")=="jank_control")
            global_controls[key].push_back(&view);
    }
    std::map<std::pair<std::string,std::string>,const V*> global_matrix_by_hypothesis_observation;
    std::map<std::pair<std::string,std::string>,std::string> global_validation_status;
    if(const auto* rows=array(get(validation,"matrix")))for(const auto& row:*rows) {
        const auto hypothesis=first_string(row,{"hypothesis_id","hypothesis_key"});
        const auto id=first_string(row,{"observation_id"});if(hypothesis.empty()||id.empty())continue;
        global_matrix_by_hypothesis_observation[{hypothesis,id}]=&row;
        global_validation_status[{hypothesis,id}]=str(row,"status");
    }
    struct GlobalPatternGroup {const V* hypothesis=nullptr;std::set<std::string> members;};
    std::map<std::string,GlobalPatternGroup> global_pattern_groups;
    if(const auto* rows=array(get(validation,"hypotheses")))for(const auto& hypothesis:*rows) {
        const auto id=first_string(hypothesis,{"id"});if(id.empty()||exact_signature(hypothesis).empty())continue;
        for(const auto& observation_id:unique_strings(get(hypothesis,"target_supported_observation_ids"))) {
            const auto view=global_views_by_id.find(observation_id);
            if(view==global_views_by_id.end()||!all_targets.count(observation_id))continue;
            const auto scope_key=global_population_key(*view->second);
            auto& group=global_pattern_groups[id+"|"+scope_key];
            group.hypothesis=&hypothesis;group.members.insert(observation_id);
        }
    }
    A global_cross_frame_patterns;
    std::map<std::string,std::map<std::string,std::int64_t>> global_pattern_impacts;
    for(const auto& [key,group]:global_pattern_groups) {
        (void)key;
        if(!group.hypothesis||group.members.size()<2)continue;
        const auto hypothesis_id=first_string(*group.hypothesis,{"id"});
        const auto first=global_views_by_id.find(*group.members.begin());
        if(first==global_views_by_id.end())continue;
        const auto scope_key=global_population_key(*first->second);
        const auto population=global_target_population.find(scope_key);
        A members,representatives,unverified,counterexamples,unverified_controls;
        std::vector<std::int64_t> impacts;
        for(const auto& id:group.members) {
            members.emplace_back(id);
            const auto status=global_validation_status[{hypothesis_id,id}];
            if(status!="supported")unverified.emplace_back(id);
            const auto row=global_matrix_by_hypothesis_observation.find({hypothesis_id,id});
            if(row!=global_matrix_by_hypothesis_observation.end())
                if(const auto impact=int_at(*row->second,"impact_duration_ns"))impacts.push_back(*impact);
        }
        for(auto it=group.members.begin();it!=group.members.end()&&representatives.size()<3;++it)
            representatives.emplace_back(*it);
        std::set<std::string> operation_ids;
        for(const auto& id:group.members) {
            const auto found=global_views_by_id.find(id);if(found==global_views_by_id.end())continue;
            const auto* scope=get(*found->second,"scope");
            auto operation=scope?first_string(*scope,{"operation_id"}):std::string();
            if(operation.empty())if(const auto* binding=get(*found->second,"operation_binding"))
                operation=first_string(*binding,{"operation_id","operation_identity"});
            if(!operation.empty())operation_ids.insert(operation);
        }
        const auto controls=global_controls.find(scope_key);
        std::int64_t checked_controls=0,supported_controls=0,planned_controls=0;
        if(controls!=global_controls.end())for(const auto* control_view:controls->second) {
            const auto id=first_string(*control_view,{"observation_id"});
            const auto operation=first_string(*control_view,{"operation_id"});
            if(!operation_ids.empty()&&(!operation.empty()&&!operation_ids.count(operation)))continue;
            ++planned_controls;
            const auto status=global_validation_status[{hypothesis_id,id}];
            if(status=="supported") {counterexamples.emplace_back(id);++supported_controls;++checked_controls;}
            else if(status=="refuted"||status=="not_applicable")++checked_controls;
            else if(!id.empty())unverified_controls.emplace_back(id);
        }
        const bool control_missing=planned_controls==0&&normal_control_budget>0;
        const bool complete=unverified.empty()&&unverified_controls.empty()&&
            counterexamples.empty()&&!control_missing;
        const auto total=population==global_target_population.end()?static_cast<std::int64_t>(group.members.size()):
            static_cast<std::int64_t>(population->second.size());
        const auto impact_known=static_cast<std::int64_t>(impacts.size());
        const auto impact_total=static_cast<std::int64_t>(group.members.size());
        const bool impact_complete=impact_known==impact_total&&impact_total>0;
        const auto median_impact=impact_complete?V(median(std::move(impacts))):V();
        const V impact_coverage=O{{"known",impact_known},{"total",impact_total},{"complete",impact_complete}};
        const auto target_rate=static_cast<double>(group.members.size())/std::max<std::int64_t>(1,total);
        const auto control_rate=checked_controls?static_cast<double>(supported_controls)/checked_controls:0.0;
        const auto signature=copy(get(*group.hypothesis,"signature"));
        const auto pattern_id=stable_identity("cross-frame-root-cause",V(A{V("cross-frame-root-cause/2"),
            V(scope_key),V(exact_signature(*group.hypothesis)),signature,V(members)}));
        O labels;
        if(const auto* scope=get(*first->second,"scope"))for(const auto* field:{
            "application","application_name","app_name","platform","process_role","thread_role",
            "test_case_name","test_case"})if(has(*scope,field))labels[field]=copy(get(*scope,field));
        V pattern=O{{"id",pattern_id},{"analysis_purpose","cross_frame_anomaly_discovery"},
            {"kind","repeated_root_cause"},{"title",copy(get(*group.hypothesis,"title"))},
            {"hypothesis_id",hypothesis_id},{"business_labels",V(std::move(labels))},
            {"status",complete?V("confirmed"):V("candidate")},{"reportable",complete},
            {"scope",copy(get(*first->second,"scope"))},{"affected_observation_ids",V(members)},
            {"affected_frames",static_cast<std::int64_t>(group.members.size())},{"population_frames",total},
            {"coverage_ratio",static_cast<double>(group.members.size())/std::max<std::int64_t>(1,total)},
            {"impact_coverage",impact_coverage},
            {"target",O{{"frames",static_cast<std::int64_t>(group.members.size())},
                {"median_impact_ns",median_impact},{"impact_coverage",impact_coverage}}},
            {"baseline",V()},{"delta",V()},
            {"evidence",O{{"mechanism",copy(get(*group.hypothesis,"mechanism"))},
                {"validation","same_cause_across_frames"},{"median_impact_ns",median_impact},
                {"impact_coverage",impact_coverage},
                {"signature_key",copy(get(*group.hypothesis,"signature_key"))}}},
            {"representative_observation_ids",V(std::move(representatives))},
            {"explanation",O{{"mechanism",copy(get(*group.hypothesis,"mechanism"))},
                {"supported_frames",static_cast<std::int64_t>(group.members.size())},
                {"observation_ids",V(members)},{"hypothesis",*group.hypothesis}}},
            {"unverified_observation_ids",V(std::move(unverified))},
            {"counterexample_observation_ids",V(std::move(counterexamples))},
            {"unverified_control_observation_ids",V(std::move(unverified_controls))},
            {"normal_control_coverage",O{{"status",control_missing?V("not_available"):
                !planned_controls?V("not_requested"):checked_controls==planned_controls?V("complete"):V("partial")},
                {"planned",planned_controls},{"checked",checked_controls},{"supported",supported_controls}}},
            {"counterexample_validation",O{{"status",checked_controls?V("measured"):V("insufficient")},
                {"target_rate",target_rate},{"normal_control_rate",checked_controls?V(control_rate):V()},
                {"relative_risk",checked_controls&&control_rate>0?V(target_rate/control_rate):V()},
                {"target_observations",static_cast<std::int64_t>(group.members.size())},
                {"normal_control_observations",checked_controls}}}};
        for(const auto& id:group.members) {
            const auto row=global_matrix_by_hypothesis_observation.find({hypothesis_id,id});
            if(row!=global_matrix_by_hypothesis_observation.end())
                if(const auto amount=int_at(*row->second,"impact_duration_ns"))
                    global_pattern_impacts[pattern_id][id]=*amount;
        }
        global_cross_frame_patterns.push_back(std::move(pattern));
    }
    if(const auto* rows=array(get(population,"candidates")))for(const auto& candidate:*rows)
        if(str(candidate,"status")=="investigate"&&int_at(candidate,"affected_frames").value_or(0)>=2)
            global_cross_frame_patterns.emplace_back(O{{"id","population-clue:"+first_string(candidate,{"id"})},
                {"analysis_purpose","cross_frame_anomaly_discovery"},{"kind","population_anomaly_candidate"},
                {"title","跨帧状态/函数候选"},{"status","candidate"},{"reportable",false},
                {"scope",copy(get(candidate,"scope"))},
                {"affected_observation_ids",copy(get(candidate,"member_observation_ids"))},
                {"affected_frames",copy(get(candidate,"affected_frames"))},
                {"evidence",O{{"source","population_discovery"},{"candidate_id",copy(get(candidate,"id"))},
                    {"clue",copy(get(candidate,"clue"))}}}});
    for(const auto& [id,pattern]:saved_legacy_patterns) {
        (void)id;global_cross_frame_patterns.push_back(pattern);
    }
    std::stable_sort(global_cross_frame_patterns.begin(),global_cross_frame_patterns.end(),[](const V& left,const V& right) {
        const auto left_count=int_at(left,"affected_frames").value_or(0);
        const auto right_count=int_at(right,"affected_frames").value_or(0);
        return left_count==right_count?first_string(left,{"title"})<first_string(right,{"title"}):left_count>right_count;
    });
    std::map<std::string,std::set<std::string>> global_pattern_membership;
    std::set<std::string> global_pattern_covered;
    for(const auto& pattern:global_cross_frame_patterns)if(truthy(get(pattern,"reportable")))
        for(const auto& id:unique_strings(get(pattern,"affected_observation_ids")))
            if(all_targets.count(id)) {
                global_pattern_membership[id].insert(first_string(pattern,{"id"}));
                global_pattern_covered.insert(id);
            }
    A global_pattern_impact_rows,global_pattern_uncovered,global_pattern_primary;
    std::map<std::string,std::int64_t> global_pattern_primary_counts;
    for(const auto& [observation_id,memberships]:global_pattern_membership) {
        auto winner=memberships.begin();std::int64_t winner_impact=0;bool winner_known=false;
        for(auto candidate=memberships.begin();candidate!=memberships.end();++candidate) {
            std::optional<std::int64_t> amount;
            if(const auto values=global_pattern_impacts.find(*candidate);values!=global_pattern_impacts.end())
                if(const auto item=values->second.find(observation_id);item!=values->second.end())amount=item->second;
            const bool known=amount.has_value();
            if((known&&!winner_known)||(known==winner_known&&known&&*amount>winner_impact)||
                    (known==winner_known&&(!known||*amount==winner_impact)&&*candidate>*winner)) {
                winner=candidate;winner_impact=known?*amount:0;winner_known=known;
            }
        }
        ++global_pattern_primary_counts[*winner];
        global_pattern_primary.emplace_back(O{{"observation_id",observation_id},{"pattern_id",*winner}});
    }
    for(const auto& id:all_targets)if(!global_pattern_covered.count(id))global_pattern_uncovered.emplace_back(id);
    for(auto& pattern:global_cross_frame_patterns)if(truthy(get(pattern,"reportable"))) {
        const auto id=first_string(pattern,{"id"});A members;
        for(const auto& observation_id:unique_strings(get(pattern,"affected_observation_ids")))
            if(all_targets.count(observation_id))members.emplace_back(observation_id);
        std::int64_t exclusive=0,overlap=0;
        for(const auto& member:members) {
            const auto count=global_pattern_membership[string(&member)].size();
            if(count==1)++exclusive;else ++overlap;
        }
        V row=O{{"pattern_id",id},{"title",copy(get(pattern,"title"))},{"kind",copy(get(pattern,"kind"))},
            {"affected_jank_frames",static_cast<std::int64_t>(members.size())},
            {"exclusive_frames",exclusive},{"overlap_frames",overlap},
            {"primary_frames",global_pattern_primary_counts[id]},{"affected_observation_ids",V(std::move(members))}};
        pattern["impact_attribution"]=row;global_pattern_impact_rows.push_back(std::move(row));
    }
    const auto global_pattern_overlap=static_cast<std::int64_t>(std::count_if(global_pattern_membership.begin(),
        global_pattern_membership.end(),[](const auto& row){return row.second.size()>1;}));
    V pattern_attribution=O{{"schema","cross-frame-pattern-impact/1"},
        {"status",global_pattern_impact_rows.empty()?V("insufficient_signature_evidence"):V("measured")},
        {"patterns",V(std::move(global_pattern_impact_rows))},
        {"target_jank_frames",static_cast<std::int64_t>(all_targets.size())},
        {"covered_union_frames",static_cast<std::int64_t>(global_pattern_covered.size())},
        {"uncovered_frames",static_cast<std::int64_t>(all_targets.size()-global_pattern_covered.size())},
        {"coverage_ratio",static_cast<double>(global_pattern_covered.size())/std::max<std::size_t>(1,all_targets.size())},
        {"overlap_frames",global_pattern_overlap},{"primary_assignment",V(std::move(global_pattern_primary))},
        {"uncovered_observation_ids",V(std::move(global_pattern_uncovered))}};
    bool query_gaps=false;
    for(const auto& request:query_request_ledger)if(str(request,"profile")!="shallow"&&
            (str(request,"status")=="unavailable"||str(request,"status")=="partial"))query_gaps=true;
    bool comparison_gaps=false;
    for(const auto& [id,comparison]:comparison_by_target) {
        (void)id;const auto status=str(comparison,"status");
        if((status=="paired"||status=="cohort")&&
           (str(comparison,"measurement_status")=="target_measurement_unavailable"||
            str(comparison,"measurement_status")=="baseline_measurement_unavailable"||
            str(comparison,"measurement_coverage")=="partial"))comparison_gaps=true;
    }
    const auto result_status=seen.empty()?std::string("failed"):
        partial_analysis||explained_count!=static_cast<std::int64_t>(all_targets.size())||
        query_gaps||comparison_gaps?std::string("partial"):std::string("complete");
    std::int64_t known_scope_count=0;
    for(const auto& [key,row]:scope_view_rows) {
        (void)key;
        if(all_targets.count(first_string(row,{"observation_id"}))&&
           str(row,"measurement_status")!="unavailable")++known_scope_count;
    }
    V coverage=V(O{{"target_jank_frames",static_cast<std::int64_t>(all_targets.size())},
        {"explained_target_frames",explained_count},
        {"unexplained_target_frames",static_cast<std::int64_t>(all_targets.size())-explained_count},
        {"known_scope_frames",known_scope_count},{"query_gaps",query_gaps},{"comparison_gaps",comparison_gaps},
        {"ratio",static_cast<double>(explained_count)/std::max<std::size_t>(1,all_targets.size())},
        {"status",result_status}});
    V grouping_coverage=V(O{{"target_jank_frames",static_cast<std::int64_t>(all_targets.size())},
        {"grouped_frames",static_cast<std::int64_t>(grouped_targets.size())},
        {"unexplained_frames",static_cast<std::int64_t>(unexplained_group_ids.size())},
        {"unexplained_observation_ids",V(std::move(unexplained_group_ids))},
        {"accounting_complete",true}});
    struct ExecutionViewAggregate {
        V identity;
        std::map<std::string,V> members;
        std::set<std::string> target_executions,baseline_executions;
        std::vector<std::int64_t> target_durations,baseline_durations;
        std::int64_t target_frames=0,baseline_frames=0;
        std::int64_t target_normal=0,baseline_normal=0;
        std::int64_t target_anomaly=0,baseline_anomaly=0;
        std::int64_t target_unmeasured=0,baseline_unmeasured=0;
    };
    std::map<std::string,ExecutionViewAggregate> execution_views;
    for(const auto& operation:operation_rows) {
        const auto scope=operation_scope(operation);
        const auto canonical_key=operation_identity(scope,"");
        if(canonical_key.empty())continue;
        auto canonical=parse_json(canonical_key);
        const auto execution=str(canonical,"test_case_execution_id");
        const auto side=first_string(operation,{"side"});
        const auto source=first_string(operation,{"source_id"});
        if(source.empty()||(side!="target"&&side!="baseline"))continue;
        // Use the same canonical aliases as per-execution matching, then fold
        // only the execution dimension for the cross-execution operation view.
        auto identity=std::get<O>(canonical.data);
        identity.erase("test_case_execution_id");
        const auto business_identity=identity_fields(V(std::move(identity)));
        if(std::get<O>(business_identity.data).empty())continue;
        const auto identity_key=business_identity.json();
        auto& aggregate=execution_views[identity_key];
        if(aggregate.identity.null())aggregate.identity=business_identity;
        const auto member_key=side+"|"+source+"|"+execution+"|"+
            string(get(operation,"start_ns"))+"|"+string(get(operation,"end_ns"));
        V member=O{{"operation_id",copy(get(operation,"operation_id"))},{"source_id",source},
            {"source_index",copy(get(operation,"source_index"))},{"side",side},
            {"test_case_execution_id",execution},{"status",copy(get(operation,"status"))},
            {"start_ns",copy(get(operation,"start_ns"))},{"end_ns",copy(get(operation,"end_ns"))},
            {"frame_count",copy(get(operation,"frame_count"))},{"normal_frames",copy(get(operation,"normal_frames"))},
            {"anomaly_frames",copy(get(operation,"anomaly_frames"))},
            {"unmeasured_frames",copy(get(operation,"unmeasured_frames"))}};
        if(!aggregate.members.emplace(member_key,std::move(member)).second)continue;
        const auto descriptor=manifest_source_descriptors.find(source);
        const V fallback_descriptor=O{{"source_id",source}};
        const auto& execution_source=descriptor==manifest_source_descriptors.end()?fallback_descriptor:*descriptor->second;
        const auto execution_key=physical_execution_identity(execution_source,scope);
        const auto frame_count=int_at(operation,"frame_count").value_or(0);
        const auto normal=int_at(operation,"normal_frames").value_or(0);
        const auto anomaly=int_at(operation,"anomaly_frames").value_or(0);
        const auto unknown=int_at(operation,"unmeasured_frames").value_or(0);
        if(side=="target") {
            aggregate.target_executions.insert(execution_key);aggregate.target_frames+=frame_count;
            aggregate.target_normal+=normal;aggregate.target_anomaly+=anomaly;aggregate.target_unmeasured+=unknown;
            const auto start=int_at(operation,"start_ns"),end=int_at(operation,"end_ns");
            if(start&&end&&*end>=*start)aggregate.target_durations.push_back(*end-*start);
        } else {
            aggregate.baseline_executions.insert(execution_key);aggregate.baseline_frames+=frame_count;
            aggregate.baseline_normal+=normal;aggregate.baseline_anomaly+=anomaly;aggregate.baseline_unmeasured+=unknown;
            const auto start=int_at(operation,"start_ns"),end=int_at(operation,"end_ns");
            if(start&&end&&*end>=*start)aggregate.baseline_durations.push_back(*end-*start);
        }
    }
    A cross_execution_views;
    for(const auto& [identity,aggregate]:execution_views) {
        (void)identity;A members;
        std::vector<V> ordered_members;
        for(const auto& [key,member]:aggregate.members){(void)key;ordered_members.push_back(member);}
        std::stable_sort(ordered_members.begin(),ordered_members.end(),[](const V& left,const V& right) {
            const auto li=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
            const auto ri=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
            if(li!=ri)return li<ri;
            return std::make_tuple(first_string(left,{"test_case_execution_id"}),first_string(left,{"side"}))<
                std::make_tuple(first_string(right,{"test_case_execution_id"}),first_string(right,{"side"}));
        });
        for(const auto& member:ordered_members)members.push_back(member);
        const auto target_measured=aggregate.target_normal+aggregate.target_anomaly;
        const auto baseline_measured=aggregate.baseline_normal+aggregate.baseline_anomaly;
        const auto target_rate=target_measured?V(static_cast<double>(aggregate.target_anomaly)/target_measured):V();
        const auto baseline_rate=baseline_measured?V(static_cast<double>(aggregate.baseline_anomaly)/baseline_measured):V();
        const auto target_duration=aggregate.target_durations.empty()?V():V(median(aggregate.target_durations));
        const auto baseline_duration=aggregate.baseline_durations.empty()?V():V(median(aggregate.baseline_durations));
        cross_execution_views.emplace_back(O{{"business_identity",aggregate.identity},
            {"target_execution_count",static_cast<std::int64_t>(aggregate.target_executions.size())},
            {"baseline_execution_count",static_cast<std::int64_t>(aggregate.baseline_executions.size())},
            {"target_frame_count",aggregate.target_frames},{"baseline_frame_count",aggregate.baseline_frames},
            {"target_normal_frames",aggregate.target_normal},{"baseline_normal_frames",aggregate.baseline_normal},
            {"target_anomaly_frames",aggregate.target_anomaly},{"baseline_anomaly_frames",aggregate.baseline_anomaly},
            {"target_unmeasured_frames",aggregate.target_unmeasured},
            {"baseline_unmeasured_frames",aggregate.baseline_unmeasured},{"executions",V(std::move(members))}});
        cross_execution_views.back()["target_median_duration_ns"]=target_duration;
        cross_execution_views.back()["baseline_median_duration_ns"]=baseline_duration;
        cross_execution_views.back()["median_duration_delta_ns"]=target_duration.null()||baseline_duration.null()?
            V():V(int_at(cross_execution_views.back(),"target_median_duration_ns").value_or(0)-
                int_at(cross_execution_views.back(),"baseline_median_duration_ns").value_or(0));
        cross_execution_views.back()["target_anomaly_rate"]=target_rate;
        cross_execution_views.back()["baseline_anomaly_rate"]=baseline_rate;
        cross_execution_views.back()["anomaly_rate_delta"]=target_rate.null()||baseline_rate.null()?V():
            V(num_at(cross_execution_views.back(),"target_anomaly_rate").value_or(0)-
              num_at(cross_execution_views.back(),"baseline_anomaly_rate").value_or(0));
    }
    V cross_execution_result(std::move(cross_execution_views));
    std::vector<V> ordered_operation_observations;
    for(const auto& [key,row]:operation_observation_rows){(void)key;ordered_operation_observations.push_back(row);}
    std::stable_sort(ordered_operation_observations.begin(),ordered_operation_observations.end(),
        [](const V& left,const V& right) {
            const auto li=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
            const auto ri=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
            if(li!=ri)return li<ri;
            return std::make_tuple(int_at(left,"start_ns").value_or(0),int_at(left,"end_ns").value_or(0),
                       int_at(left,"thread_id").value_or(0),int_at(left,"frame_identity").value_or(0))<
                   std::make_tuple(int_at(right,"start_ns").value_or(0),int_at(right,"end_ns").value_or(0),
                       int_at(right,"thread_id").value_or(0),int_at(right,"frame_identity").value_or(0));
        });
    A global_operation_observation_rows,global_operation_alignment,global_operation_coverage;
    std::int64_t operation_observation_unscoped=0;
    for(const auto& row:ordered_operation_observations) {
        const auto operation=str(row,"operation_id");
        if(!operation.empty()&&!target_fault_operations.count(operation_cohort(row)))continue;
        global_operation_observation_rows.push_back(row);
        if(first_string(row,{"operation_id"}).empty())++operation_observation_unscoped;
    }
    for(const auto& [key,row]:operation_observation_coverage){
        (void)key;if(target_fault_operations.count(operation_cohort(row)))global_operation_coverage.push_back(row);
    }
    for(const auto& [source,aggregate]:operation_observation_alignment) {
        std::string side;bool bound=false;
        for(const auto& identity:source_identities)if(first_string(identity,{"source_id"})==source) {
            side=first_string(identity,{"side"});bound=true;break;
        }
        const auto order=manifest_source_order.find(source);
        const auto global_source_index=order==manifest_source_order.end()?V():
            V(static_cast<std::int64_t>(order->second));
        global_operation_alignment.emplace_back(project_operation_alignment(aggregate,source,bound,side,
            global_source_index));
    }
    std::stable_sort(global_operation_coverage.begin(),global_operation_coverage.end(),[](const V& left,const V& right) {
        const auto li=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        const auto ri=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        return li==ri?first_string(left,{"operation_id"})<first_string(right,{"operation_id"}):li<ri;
    });
    std::stable_sort(global_operation_alignment.begin(),global_operation_alignment.end(),[](const V& left,const V& right) {
        const auto li=int_at(left,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        const auto ri=int_at(right,"source_index").value_or((std::numeric_limits<std::int64_t>::max)());
        return li==ri?first_string(left,{"source_id"})<first_string(right,{"source_id"}):li<ri;
    });
    V operation_observations=O{{"schema","operation-frame-observations/1"},
        {"events",[&](){A events;for(const auto& row:operation_timeline_events)
            if(target_fault_operations.count(operation_cohort(row.second)))events.push_back(row.second);
            return V(std::move(events));}()},
        {"retention","target_fault_operations"},
        {"rows",V(std::move(global_operation_observation_rows))},
        {"coverage",V(std::move(global_operation_coverage))},{"alignment",V(std::move(global_operation_alignment))},
        {"behavior_findings",A{}},{"omitted",0},{"unscoped",operation_observation_unscoped},
        {"display_sampling","none_all_observations"},{"basis","native_frame_directory"},
        {"mode",operation_observation_mode.empty()?V("native"):V(operation_observation_mode)}};
    struct HistoryAggregate {
        V first_review=V(),context=V::object();
        std::string request_id,dataset_id;
        std::set<std::string> applicable,checked,evidence_refs;
        std::set<std::string> retryable_reasons;
        bool supported=false,rule_semantics_changed=false,conflict=false;
    };
    std::map<std::string,HistoryAggregate> global_history;
    A legacy_persistence_receipts;std::set<std::string> legacy_receipt_keys;
    std::set<std::string> selected_history_run_set,history_query_ids;
    A selected_history_run_order;
    bool has_pending_history=!frozen_selected_history&&!frozen_history_runs.empty();
    std::int64_t legacy_history_query_count=0;
    for(const auto& shard:history_review_shards)if(object(&shard)) {
        if(str(shard,"status")=="pending")has_pending_history=true;
        if(const auto* runs=array(get(shard,"selected_runs")))for(const auto& run:*runs) {
            const auto id=scalar_key(&run);
            if(!id.empty()&&selected_history_run_set.insert(id).second)selected_history_run_order.emplace_back(id);
        }
        legacy_history_query_count+=int_at(shard,"queries").value_or(0);
        if(const auto* reviews=array(get(shard,"reviews")))for(const auto& review:*reviews) {
            const auto revision=first_string(review,{"revision_id"});
            const auto request_id=first_string(review,{"request_id"});
            if(revision.empty())continue;
            auto& aggregate=global_history[revision];
            if(aggregate.first_review.null())aggregate.first_review=review;
            if(!aggregate.request_id.empty()&&!request_id.empty()&&aggregate.request_id!=request_id)
                aggregate.conflict=true;
            if(aggregate.request_id.empty())aggregate.request_id=request_id;
            if(aggregate.dataset_id.empty())aggregate.dataset_id=first_string(shard,{"dataset_id"});
            if(const auto* context=get(review,"context");context&&object(context)) {
                if(!object(&aggregate.context)||std::get<O>(aggregate.context.data).empty())aggregate.context=*context;
                else if(aggregate.context.json()!=context->json())aggregate.conflict=true;
            }
            const auto* payload=get(review,"payload");
            if(payload&&object(payload)) {
                if(str(review,"status")=="supported"||str(*payload,"reason")=="exact_mechanism_reobserved")
                    aggregate.supported=true;
                for(const auto& id:unique_strings(get(*payload,"applicable_observations")))aggregate.applicable.insert(id);
                for(const auto& id:unique_strings(get(*payload,"checked_observations"))) {
                    aggregate.checked.insert(id);history_query_ids.insert(id);
                }
                for(const auto& ref:unique_strings(get(*payload,"evidence_refs")))aggregate.evidence_refs.insert(ref);
                const auto reason=str(*payload,"reason");
                if(reason=="rule_semantics_require_revalidation")aggregate.rule_semantics_changed=true;
                if(reason=="history_query_budget"||reason=="history_query_failed"||
                   reason=="history_investigation_pending"||reason=="population_round_budget_exhausted"||
                   reason=="cancelled")aggregate.retryable_reasons.insert(reason);
            }
        }
        if(const auto* receipts=array(get(shard,"persistence_receipts")))for(const auto& receipt:*receipts)
            if(legacy_receipt_keys.insert(receipt.json()).second)legacy_persistence_receipts.push_back(receipt);
    }
    const auto* global_manifest=get(frozen_input,"manifest");
    const auto* global_config=global_manifest?get(*global_manifest,"config"):nullptr;
    if(const auto* runs=global_config?array(get(*global_config,"history_runs")):nullptr)
        for(const auto& run:*runs) {
            const auto id=scalar_key(&run);
            if(!id.empty()&&selected_history_run_set.insert(id).second)selected_history_run_order.emplace_back(id);
        }
    const auto global_history_budget=integer(global_config&&get(*global_config,"budgets")?
        get(*get(*global_config,"budgets"),"max_history_queries"):nullptr).value_or(8);
    const auto global_dataset_id=global_manifest?first_string(*global_manifest,{"run_id"}):std::string();
    for(const auto& [revision,row]:selected_history_rows) {
        (void)row;
        if(!global_history.count(revision))has_pending_history=true;
    }
    A global_history_reviews,global_history_persistence_requests;
    for(auto& [revision,aggregate]:global_history) {
        const auto* source=object(&aggregate.first_review)?&aggregate.first_review:nullptr;
        const auto* first_payload=source?get(*source,"payload"):nullptr;
        auto reason=aggregate.supported?std::string("exact_mechanism_reobserved"):
            !aggregate.retryable_reasons.empty()?*aggregate.retryable_reasons.begin():
            aggregate.rule_semantics_changed?std::string("rule_semantics_require_revalidation"):
            aggregate.applicable.empty()?std::string("applicable_observation_missing"):std::string("mechanism_not_confirmed");
        if(aggregate.conflict)reason="conflicting_duplicate_history_review";
        A applicable_values,checked_values,refs_values;
        for(const auto& id:aggregate.applicable)applicable_values.emplace_back(id);
        for(const auto& id:aggregate.checked)checked_values.emplace_back(id);
        for(const auto& ref:aggregate.evidence_refs)refs_values.emplace_back(ref);
        const auto mechanism=first_payload?copy(get(*first_payload,"mechanism_check")):V::object();
        auto check_mechanism=mechanism;
        if(!object(&check_mechanism))check_mechanism=V::object();
        check_mechanism["status"]=aggregate.supported?V("supported"):V("insufficient");
        check_mechanism["complete"]=false;
        check_mechanism["evidence_refs"]=V(refs_values);
        V payload=O{{"reason",reason},{"applicable_observations",V(std::move(applicable_values))},
            {"checked_observations",V(std::move(checked_values))},{"evidence_refs",V(refs_values)},
            {"mechanism_check",std::move(check_mechanism)},{"absence_is_not_resolution",true}};
        const auto status=aggregate.supported&&!aggregate.conflict?std::string("supported"):std::string("insufficient");
        V review=source?*source:V::object();
        review["revision_id"]=revision;review["request_id"]=aggregate.request_id;
        review["status"]=status;review["payload"]=payload;review["replayed"]=false;
        global_history_reviews.push_back(review);
        if(!aggregate.conflict&&aggregate.retryable_reasons.empty()&&object(&aggregate.context)&&
           !std::get<O>(aggregate.context.data).empty()&&!global_dataset_id.empty())
            global_history_persistence_requests.emplace_back(O{{"request_id",aggregate.request_id},
                {"revision_id",revision},{"dataset_id",global_dataset_id},{"context",aggregate.context},
                {"status",status},{"payload",std::move(payload)}});
    }
    const bool history_was_requested=!selected_history_run_set.empty()||has_pending_history||
        !global_history.empty()||!legacy_persistence_receipts.empty();
    const auto global_history_catalog=history_catalog_coverage(
        global_manifest?get(*global_manifest,"selected_history_catalog"):nullptr,
        get(deep_plan,"selected_history_runs"),frozen_selected_history);
    V global_history_reviews_value=O{{"version","selected-history-review/1"},
        {"status",!history_was_requested?V("not_requested"):has_pending_history?V("pending"):
            history_catalog_complete(global_history_catalog)?V("checked"):V("unknown")},
        {"selected_runs",V(std::move(selected_history_run_order))},{"reviews",V(std::move(global_history_reviews))},
        {"queries",static_cast<std::int64_t>(std::max<std::size_t>(history_query_ids.size(),
            static_cast<std::size_t>(std::max<std::int64_t>(0,legacy_history_query_count))))},
        {"max_queries",global_history_budget},{"persistence_requests",V(std::move(global_history_persistence_requests))},
        {"prior_persistence_receipts",V(std::move(legacy_persistence_receipts))}};
    if(history_was_requested) {
        global_history_reviews_value["catalog_coverage"]=global_history_catalog;
        global_history_reviews_value["status_scope"]="catalog_coverage_and_review_attempts";
        global_history_reviews_value["absence_is_not_resolution"]=true;
    }
    const auto retained_operation_count=operation_rows.size();
    V operation_inventory_result=O{{"schema","operation-frame-inventory/1"},
        {"retention","target_fault_operations"},
        {"operations",V(std::move(operation_rows))},{"unassigned_frame_observations",V(std::move(unassigned_rows))},
        {"operation_frame_observations",operation_observations},
        {"cross_execution_views",cross_execution_result},
        {"operation_count",static_cast<std::int64_t>(retained_operation_count)},
        {"frame_count",operation_frame_count},{"assigned_frames",assigned_frames},
        {"unassigned_frames",static_cast<std::int64_t>(unassigned_frames.size())},
        {"normal_frames",normal_frames},{"anomaly_frames",anomaly_frames},{"unknown_frames",unknown_frames}};
    // Delay output receipt copies until every M03/U02/R13/O04 borrower is
    // done. Final output preserves the same projection and accepted order.
    V reduction=V(O{{"schema","native-analysis-unit-reduction/1"},
        {"status",result_status},{"unit_count",static_cast<std::int64_t>(seen.size())},
        {"units",V(std::move(units))},{"source_identities",V(std::move(source_identities))},
        {"target_source_count",target_source_count},{"baseline_source_count",baseline_source_count},
        {"population_discovery",std::move(population)},{"representative_plan",std::move(representative_plan)},
        {"deep_investigation_plan",std::move(deep_plan)},{"hypothesis_validation",std::move(validation)},
        {"impact_attribution",std::move(impact)},{"pattern_impact_attribution",std::move(pattern_attribution)},
        {"cross_frame_patterns",V(std::move(global_cross_frame_patterns))},
        {"history_reviews",std::move(global_history_reviews_value)},
        {"groups",V(std::move(global_groups))},{"formal_groups",V(std::move(global_formal_groups))},
        {"scope_views",V(std::move(global_scope_views))},{"coverage",coverage},
        {"grouping_coverage",grouping_coverage},
        {"query_request_ledger",V(std::move(query_request_ledger))},
        {"operation_frame_inventory",std::move(operation_inventory_result)},
        {"operation_frame_observations",std::move(operation_observations)},
        {"operation_execution_comparisons",std::move(cross_execution_result)},
        {"operation_comparisons",V(std::move(comparison_rows))},
        {"case_comparison_contracts",V(std::move(case_comparison_contracts))},
        {"comparison_status_counts",[&] {O o;for(const auto& [k,v]:status_counts)o[k]=v;return V(std::move(o));}()},
        {"metric_delta_median",metric_deltas.empty()?V():V(median(std::move(metric_deltas)))},
        {"target_observation_ids",[&] {A a;for(const auto& id:all_targets)a.emplace_back(id);return V(std::move(a));}()},
        {"target_observation_count",static_cast<std::int64_t>(all_targets.size())},
        {"baseline_observation_ids",V(std::move(baseline_ids_value))},
        {"baseline_observation_count",static_cast<std::int64_t>(all_baselines.size())},

        {"frozen_input_identity",first_string(frozen_input,{"analysis_fingerprint","fingerprint"})}});
    if(global_manifest&&first_string(*global_manifest,{"operation_frame_population"})=="jank_only") {
        auto& fields=std::get<O>(reduction.data);
        for(const auto* key:{"operation_frame_inventory","operation_frame_observations",
                "operation_comparisons","operation_execution_comparisons"})fields.erase(key);
        reduction["operation_page_enabled"]=false;
    }
    if(startup_seen_advance.attempted) {
        std::size_t completed_key_bytes=0;
        for(const auto& entry:seen) {
            check_cancelled(control);
            if(entry.second.fingerprint.empty())
                throw std::logic_error("startup host preallocation left an unvalidated unit placeholder");
            completed_key_bytes+=entry.first.size();
        }
        if(startup_seen_advance.nodes>seen.size()||startup_seen_advance.key_bytes>completed_key_bytes)
            throw std::logic_error("startup host preallocation map ownership changed");
    }
    EvidenceMemoryReservation measurement_reservation;
    const auto matching_prior=combine_evidence_reservations(
        combine_evidence_reservations(matching_audit.prepaid,history_header),startup_evidence_units.reservation());
    // Explicit H02 mode reserves the live caller ref table while M03 is built.
    // U02's existing meter counts this same table itself, so it is not added a
    // second time when U02 is later combined into the completed reservation.
    const EvidenceMemoryReservation history_reference_reservation=(history_header.derived_bytes||startup_evidence_units.reservation().derived_bytes)?
        EvidenceMemoryReservation{work_summary_refs.capacity()*sizeof(WorkEvidenceSummaryRef),0}:EvidenceMemoryReservation{};
    const auto measurement_prior=combine_evidence_reservations(matching_prior,history_reference_reservation);
    // The preceding pass has rejected conflicting unit receipts and source IDs
    // assigned to different units. Only now pass the trusted disjointness proof.
    if(progress)progress->enter("comparison_measurements");
    auto comparison_measurements=global_comparison_measurements(*references,*input_references,
        measurement_prior,measurement_reservation,control);
    if(!comparison_measurements.null())reduction["comparison_contract"]=O{{"comparison_measurements",std::move(comparison_measurements)}};
    const auto combined_reservation=combine_evidence_reservations(matching_prior,measurement_reservation);
    EvidenceMemoryReservation work_reservation;
    if(progress)progress->enter("work_evidence");
    auto work_summaries=reduce_work_evidence(work_summary_refs,
        work_summary_binding(),control,combined_reservation,&work_reservation);
    auto completed_optional_reservation=combine_evidence_reservations(combined_reservation,work_reservation);
    EvidenceMemoryReservation o04_reduction_live;
    if(work_reservation.derived_bytes&&
            (!global_manifest||first_string(*global_manifest,{"operation_frame_population"})!="jank_only")) {
        auto opportunities=reduce_cross_frame_opportunities(resolved_value,
            work_summaries.at("analysis_depth_summary").at("population_ref"),control,
            completed_optional_reservation,&o04_reduction_live);
        if(!opportunities.null())reduction["cross_frame_opportunities"]=std::move(opportunities);
    }
    // O04 borrowed the unchanged original U02 output. Transfer rather than add
    // a third live U02 tree: its real own meter prepays two persistent copies.
    for(auto& field:std::get<O>(work_summaries.data))reduction[field.first]=std::move(field.second);
    completed_optional_reservation=combine_evidence_reservations(completed_optional_reservation,o04_reduction_live);
    if(completed_reservation)*completed_reservation=completed_optional_reservation;
    if(!object(get(frozen_input,"manifest"))) {
        reduction["receipt_index"]=project_receipt_index();return reduction;
    }
    if(progress)progress->enter("business_projection");
    // Global decisions are frozen above. These mutable aggregation rows are
    // no longer consumers; release them before constructing complete output.
    scope_view_rows.clear();candidates.clear();representative_groups.clear();
    comparison_by_target.clear();validation_matrix.clear();hypotheses.clear();unkeyed_receipts.clear();
    operations.clear();operation_frames.clear();unassigned_frames.clear();
    operation_observation_rows.clear();operation_timeline_events.clear();operation_observation_coverage.clear();
    grouped_rows.clear();deep_observations.clear();deep_reference_rows.clear();representative_population.clear();
    saved_legacy_patterns.clear();history_review_shards.clear();
    auto result=compose_business_result(business_analyses,reduction,frozen_input,control,finding_rows);
    auto rs_frames=reduce_oh_rs_frames(business_analyses,control);
    if(!rs_frames.null())result["oh_rs_analysis"]=std::move(rs_frames);
    if(str(frozen_input,"kind")=="startup"&&object(get(result,"startup_calculations"))) {
        auto startup_units=startup_evidence_units.view();
        struct StartupSnapshotView {const ReductionInputStore* snapshots;const A* references;};
        const StartupSnapshotView startup_snapshots{&snapshots,references};
        if(bounded_inputs) {
            startup_units.loader_context=&startup_snapshots;
            startup_units.load=[](const void* context,const V* reference)->std::shared_ptr<const V> {
                const auto& view=*static_cast<const StartupSnapshotView*>(context);
                const auto position=std::size_t(reference-view.references->data());
                return std::make_shared<const V>(view.snapshots->load(position));
            };
        }
        const auto startup_projection=merge_startup_observations(startup_units,
            result["startup_calculations"],completed_optional_reservation,control,
            StartupEvidenceProof::source_disjoint_units_verified);
        completed_optional_reservation=combine_evidence_reservations(completed_optional_reservation,startup_projection.reservation);
    }
    if(completed_reservation)*completed_reservation=completed_optional_reservation;
    if(const auto* contract=get(reduction,"comparison_contract"))
        if(const auto* summary=get(*contract,"comparison_measurements")) {
            if(!object(get(result,"comparison_contract")))result["comparison_contract"]=V::object();
            result["comparison_contract"]["comparison_measurements"]=*summary;
        }
    // matching_legacy_contract has removed all unit-only M03 authorities: an
    // absent global field remains absent rather than becoming first-unit data.
    auto matching_summary=matching_audit.project();
    if(!matching_summary.null()&&object(get(result,"comparison_contract")))
        result["comparison_contract"]["frame_matching"]["matching_audit"]=std::move(matching_summary);
    publish_unit_metadata(result,reduction);
    if(!reduction.at("operation_page_enabled").null()) {
        auto& fields=std::get<O>(result.data);
        for(const auto* key:{"operation_frame_inventory","operation_frame_observations",
                "operation_comparisons","operation_execution_comparisons"})fields.erase(key);
        result["operation_page_enabled"]=false;
    }
    for(const auto* field:{"analysis_depth_summary","work_evidence_summary","cross_frame_opportunities"}) {
        if(const auto* summary=get(reduction,field))result[field]=*summary;
        else std::get<O>(result.data).erase(field); // Never inherit first-unit audit as global coverage.
    }
    return result;
}

} // namespace perfsage::unit::operation_analysis

namespace perfsage::unit {
PopulationOutput validate_population(const ScopePlan& scopes,const EvidenceSet& evidence,
        const ComparisonPlan& comparisons,const InvestigationResults& investigation,
        ScopeQueryPort& query,const Value& validation_policy,Value& budget_state,
        const ControlView& control) {
    return operation_analysis::validate_population(scopes,evidence,comparisons,investigation,
        query,validation_policy,budget_state,control);
}
Value reduce_receipts(const Value& ordered_receipt_refs,const Value& frozen_input,
        const ControlView& control) {
    return reduce_receipts(ordered_receipt_refs,frozen_input,control,nullptr);
}
static Value reduce_receipts_with_storage(const Value& ordered_receipt_refs,const Value& frozen_input,
        const ControlView& control,EvidenceMemoryReservation* completed,std::string_view workspace,ReductionFindings* finding_rows=nullptr) {
    if(completed)*completed={};
    const auto* history=operation_analysis::get(frozen_input,"history_summary_input");
    const bool independent_windows=operation_analysis::str(frozen_input,"kind")=="fence-gap";
    const bool history_pairs=!independent_windows&&history&&operation_analysis::get(*history,"comparison_pairs");
    EvidenceMemoryReservation completed_reservation;
    const auto history_header=history_pairs?history_difference_header_reservation(*history):EvidenceMemoryReservation{};
    // Always capture the SAME old implementation's completed reservations.
    // The no-H02 branch still has exactly its original zero history prior.
    auto result=operation_analysis::reduce_receipts(ordered_receipt_refs,frozen_input,control,
        history_header,&completed_reservation,workspace,finding_rows);
    // History is a run-level frozen population, never a sum of case copies.
    if(!independent_windows)if(const auto* input=operation_analysis::get(frozen_input,"history_summary_input")) {
        if(control.progress)control.progress->enter("history_projection");
        const auto detail=frozen_history_population(*input,control);
        const auto require_same=[&](const Value& contract) {
            const auto* previous=operation_analysis::get(contract,"history_comparison_detail");
            if(!previous)return;
            operation_analysis::check_cancelled(control);
            if(operation_analysis::str(*previous,"snapshot_identity")!=
                    operation_analysis::str(detail,"snapshot_identity"))
                throw std::invalid_argument("conflicting frozen historical summary snapshot");
            if(previous->json()!=detail.json())
                throw std::invalid_argument("conflicting frozen historical summary population");
        };
        if(const auto* cases=operation_analysis::array(operation_analysis::get(result,"case_comparison_contracts")))
            for(const auto& contract:*cases)require_same(contract);
        if(const auto* contract=operation_analysis::get(result,"comparison_contract"))require_same(*contract);
        if(!operation_analysis::object(operation_analysis::get(result,"comparison_contract")))
            result["comparison_contract"]=Value::object();
        result["comparison_contract"]["history_comparison_detail"]=detail;
        if(history_pairs) {
            EvidenceMemoryReservation historical_reservation;
            auto differences=frozen_history_differences(*input,detail,completed_reservation,
                historical_reservation,control);
            result["comparison_contract"]["history_comparison_differences"]=std::move(differences);
            completed_reservation=combine_evidence_reservations(completed_reservation,historical_reservation);
        }
    }
    if(control.progress)control.progress->enter("explanation_projection");
    if(std::holds_alternative<facts::Object>(frozen_input.data)) {
        const auto& manifest=frozen_input.at("manifest");
        if(std::holds_alternative<facts::Object>(manifest.data)) {
            if(finding_rows&&std::holds_alternative<facts::Array>(result.at("findings").data)) {
                result["findings"]=facts::Array{}; // Discard computation-only grouping projections.
                project_native_frame_explanations(result,manifest,control,workspace,*finding_rows,optimization_output_requested(frozen_input));
            } else project_native_frame_explanations(result,manifest,control,workspace,optimization_output_requested(frozen_input));
        }
    }
    // No global unit identity or new aggregate contract is minted here. UIRT
    // unit documents stay in their original assets; WAIT remains default-deny.
    if(completed)*completed=completed_reservation;
    return result;
}
Value reduce_receipts(const Value& references,const Value& frozen_input,const ControlView& control,
        EvidenceMemoryReservation* completed) {
    return reduce_receipts_with_storage(references,frozen_input,control,completed,{});
}
Value reduce_receipts_in_workspace(const Value& references,const Value& frozen_input,
        const ControlView& control,std::string_view workspace,ReductionFindings* finding_rows) {
    return reduce_receipts_with_storage(references,frozen_input,control,nullptr,workspace,finding_rows);
}
}
