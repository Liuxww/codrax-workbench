#include "observed_scheduler.h"
#include "unit_scope_identity.h"
#include "function_load_identity.h"
#include "unit_verdict_projection.h"
#include "priority_semantics.h"
#include "public_mechanisms.h"
#include "unit_conclusion_impact.h"
#include "unit_thread_work_observation.h"
#include "frame_work_analysis.h"
#include "oh_object_evidence.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <limits>
#include <locale>
#include <map>
#include <numeric>
#include <set>
#include <sstream>
#include <stdexcept>

extern "C" int perfsage_select_states(const std::int64_t*,std::int64_t,std::int64_t*,std::int64_t*);
extern "C" int perfsage_running_fallback_states(const std::int64_t*,std::int64_t,std::int64_t*,std::int64_t*);

namespace perfsage::unit {
namespace {
using facts::Array;
using facts::Object;
using facts::Value;
constexpr std::array<const char*,5> kStates{{"running","runnable","sleep","d","io"}};
constexpr std::array<const char*,17> kMechanisms{{"function_load","cpu_supply","lock_contention",
    "sleep_dependency","io_blocking","priority_insufficiency","gc_completion_wait",
    "cpu_scheduling_delay","interrupt_pressure","priority_inversion","network_connect",
    "network_dns","network_processing","network_response_wait","network_tls",
    "network_transfer","network_wait"}};
const Array& value_array(const Value& value) {
    static const Array empty;
    const auto* result=std::get_if<Array>(&value.data);return result?*result:empty;
}
const Value& value_field(const Value& value,const char* key) {
    static const Value missing;
    const auto* object=std::get_if<Object>(&value.data);
    if(!object)return missing;
    const auto found=object->find(key);
    return found==object->end()?missing:found->second;
}
std::string value_text(const Value& value) {
    const auto* result=std::get_if<std::string>(&value.data);return result?*result:std::string();
}
Value saved_policy(const Value& policy) {
    const auto& execution=value_field(policy,"_native_execution");
    if(value_text(value_field(execution,"kind"))!="fence-gap")return policy;
    // Continuation is a runtime input, not an analysis rule. In particular,
    // completed_analysis must never recursively become each finding's policy.
    // Compose before copying this branch; copy-then-erase still materializes
    // the entire previous run once per finding. The actual durable state and
    // budget receipt remain on the unit continuation path, unchanged.
    const auto* fields=std::get_if<Object>(&policy.data);
    if(!fields)return policy;
    Object snapshot;
    for(const auto& item:*fields) {
        if(item.first!="_native_execution"){snapshot.emplace(item);continue;}
        Object identity;
        if(const auto* values=std::get_if<Object>(&execution.data))for(const auto& value:*values)
            identity.emplace(value.first,value.first=="continuation"?Value(Object{}):value.second);
        snapshot.emplace(item.first,std::move(identity));
    }
    return snapshot;
}
I value_integer(const Value& value,I fallback=0) {
    const auto* result=std::get_if<I>(&value.data);return result?*result:fallback;
}
double value_number(const Value& value,double fallback=0.0) {
    if(const auto* result=std::get_if<double>(&value.data))return *result;
    if(const auto* result=std::get_if<I>(&value.data))return double(*result);
    return fallback;
}
void add_checked(I& total,I value,const char* label) {
    if(value<0||value>9007199254740991LL-total)
        throw std::runtime_error(std::string(label)+" exceeds native integer range");
    total+=value;
}
bool mechanism_excluded(const Value& policy,const std::string& identity) {
    const auto& frozen=value_field(policy,"_constraints");
    const auto& constraints=std::holds_alternative<Object>(frozen.data)?frozen:value_field(policy,"constraints");
    for(const auto& row:value_array(value_field(constraints,"exclude_mechanisms")))
        if(value_text(row)==identity)return true;
    return false;
}
bool root_thread_allowed(const Value& policy,I tid) {
    const auto& frozen=value_field(policy,"_constraints");
    const auto& constraints=std::holds_alternative<Object>(frozen.data)?frozen:value_field(policy,"constraints");
    const auto& allowed=value_field(constraints,"allowed_thread_ids");
    if(allowed.null())return true;
    for(const auto& row:value_array(allowed))if(value_integer(row,-1)==tid)return true;
    return false;
}

Value state_values(const std::array<I,5>& values) {
    Object result;
    for(std::size_t i=0;i<values.size();++i)result[kStates[i]]=values[i];
    return result;
}
Value scope_identity(const ScopeDescriptor& scope) {
    return make_scope_identity(scope);
}

const char* state_label(I state) {
    static constexpr const char* labels[]={"Running","Runnable","Sleep","D","IO"};
    return state>=0&&state<5?labels[state]:"未知调度状态";
}
const char* fallback_mechanism(I state) {
    static constexpr const char* values[]={"unknown","cpu_scheduling_delay","synchronous_wait",
        "lock_contention","io_blocking"};
    return state>=0&&state<5?values[state]:"unknown";
}
std::string mechanism(I code,I state) {
    if(code>=0&&std::size_t(code)<kMechanisms.size())return kMechanisms[std::size_t(code)];
    return fallback_mechanism(state);
}
std::string status_for(I state,bool supported,bool known,I amount,bool coverage_complete) {
    // A measured positive witness survives unrelated missing scheduler time.
    // Coverage is still required for absence/refutation and remains explicit
    // on the mechanism receipt; support here is scoped to the observed work.
    if(supported&&amount>0)return "supported";
    if(!coverage_complete)return "insufficient";
    if(amount<=0)return "not_applicable";
    if(!known||!coverage_complete)return "insufficient";
    if(supported)return "supported";
    return state==3||state==4?"candidate":"insufficient";
}
std::string receipt_status_for(bool applicable,bool supported,bool known,bool coverage_complete) {
    if(!coverage_complete)return "insufficient";
    if(!applicable)return "not_applicable";
    if(!coverage_complete||!known||!supported)return "insufficient";
    return "supported";
}
std::string reason_for(I state,I code,I amount,I impact,bool supported) {
    std::string reason=state_label(state);
    if(state==0&&code==0)reason+="函数占用较高";
    else if(state==0&&code==1)reason+="CPU供给受限";
    else if(state==0&&code==8)reason+="同CPU中断影响";
    else if(state==1&&code==5)reason+="低优先级Runnable等待";
    else if(state==1&&code==7)reason+="CPU调度延迟";
    else if(state==1&&code==9)reason+="优先级反转";
    else if(state==2&&code==2)reason+="Java锁竞争";
    else if(state==2&&code==3)reason+="阻塞线程根因";
    else if(state==3&&code==2)reason+="D状态锁等待";
    else if(state==4&&code==4)reason+="IO等待";
    else reason+="根因待确认";
    reason+=supported?"有内核证据支持":"现有事实不足以确认根因";
    std::ostringstream durations;
    durations.imbue(std::locale::classic());
    durations<<std::fixed<<std::setprecision(2)<<"；状态时长 "<<double(amount)/1e6<<" ms";
    if(impact>0)durations<<"，候选影响 "<<double(impact)/1e6<<" ms";
    return reason+durations.str();
}
Value io_detail(const Value& evidence,const ScopeDescriptor& scope) {
    const auto& rows=value_array(evidence.at("io_files"));
    if(rows.empty())return Value();
    Value result=rows.front();Array others;
    for(std::size_t i=1;i<rows.size()&&i<=5;++i)others.push_back(rows[i]);
    result["other_files"]=std::move(others);result["thread_id"]=scope.tid;
    return result;
}
Array source_ids_for_name(const ScopeEvidence& evidence,I name_index) {
    Array result;std::set<I> identities;
    if(!evidence.calls.data||!evidence.source_calls.data||evidence.calls.size%9||evidence.source_calls.size%2)
        return result;
    const auto count=std::min(evidence.calls.size/9,evidence.source_calls.size/2);
    for(std::size_t i=0;i<count;++i)if(evidence.calls.data[i*9+6]==name_index) {
        const I source_call=evidence.source_calls.data[i*2+1];
        if(source_call>=0&&identities.insert(source_call).second)result.emplace_back(source_call);
    }
    return result;
}
Value signature_key(const std::string& identity,const Value& function,const Value& wait,
        const Value& io,const Value& query_metadata) {
    if(identity=="function_load") {
        const auto name=value_text(value_field(function,"name"));
        if(!name.empty())return Array{Value(identity),Value(name)};
    } else if(identity=="lock_contention") {
        const auto caller=value_text(value_field(wait,"caller"));
        if(!caller.empty())return Array{Value(identity),Value(caller)};
    } else if(identity=="io_blocking") {
        const auto thread=value_text(value_field(query_metadata,"thread_name"));
        const auto file=value_text(value_field(io,"file"));
        if(!thread.empty()||!file.empty())return Array{Value(identity),Value(thread),Value(file)};
    } else if(identity=="cpu_supply"||identity=="priority_insufficiency")
        return Array{Value(identity)};
    return Value();
}
Value mechanism_signature(const std::string& identity,const Value& evidence) {
    std::set<std::string> names;
    for(const auto& marker:value_array(value_field(evidence,"markers"))) {
        const auto name=value_text(value_field(marker,"name"));
        if(!name.empty())names.insert(name);
    }
    if(names.empty())return Value();
    Array signature{Value(identity)};
    if(names.size()==1)signature.emplace_back(*names.begin());
    else {
        Array function_names;for(const auto& name:names)function_names.emplace_back(name);
        signature.emplace_back(std::move(function_names));
    }
    return signature;
}
Value priority_detail(const PerfsageFrameAux& auxiliary,const PerfsageFrameOutput& output,
        const Value& query_metadata) {
    Array durations;const auto selected=output.priority_choices[0];
    Value selected_priority;
    for(std::size_t i=0;i<auxiliary.target_priority_count;++i) {
        const auto* row=auxiliary.target_priorities+i*3;
        durations.emplace_back(Object{{"duration_ns",I(row[0])},{"known",row[1]!=0},
            {"scheduler_priority",row[1]!=0?Value(row[2]):Value()}});
        if(I(i)==selected&&row[1]!=0)selected_priority=I(row[2]);
    }
    const auto semantics=perfsage::analysis::priority_semantics_name(
        auxiliary.priority_flags?auxiliary.priority_flags[3]:0);
    Array competitors;const auto& rows=value_array(query_metadata.at("runnable_running_threads"));
    for(std::size_t i=0;i<rows.size()&&i<5;++i)competitors.push_back(rows[i]);
    Value detail=Object{{"semantics",semantics},{"durations",std::move(durations)},
        {"low_priority_threshold",auxiliary.runnable&&auxiliary.runnable[0]?Value(auxiliary.runnable[2]):Value()},
        {"selected_priority",selected_priority},{"low_priority_duration_ns",output.priority_choices[2]},
        {"low_priority_minimum_ns",output.priority_choices[3]},{"competitors",std::move(competitors)}};
    if(!query_metadata.at("runnable_observations").null())
        detail["runnable_observations"]=query_metadata.at("runnable_observations");
    return detail;
}
struct RawWork {I running=0,uncovered=0;};
using WorkByName=std::map<std::string,RawWork>;
Value selected_function_detail(const ScopeEvidence& evidence,const WorkByName& raw,const PerfsageRunningResult* running,
        bool include_others,const PerfsageFunctionScope& scope,I work_minimum=-1) {
    if(!running||!running->functions||!running->functions->selection||
            !running->functions->groups||!running->functions->order)return Value();
    const auto& function=*running->functions;const auto position=function.selection[0];
    if(position<0||std::size_t(position)>=evidence.names.size)return Value();
    const auto index=function.order[position];
    if(index<0||std::size_t(index)>=evidence.names.size)return Value();
    const auto work_detail=[&](I name) {
        const auto* row=function.groups+std::size_t(name)*6;
        const auto key=perfsage::analysis::function_load_key(evidence.names.data[name]);
        const auto& totals=raw.at(key);
        Value work=Object{{"name",key},{"calls",row[0]},
            {"exclusive_running_ns",totals.running},{"inclusive_running_ns",row[3]},
            {"equivalent_exclusive_running_ns",row[1]},{"uncovered_exclusive_running_ns",totals.uncovered},
            {"exclusive_wall_ns",row[2]},{"inclusive_wall_ns",row[4]}};
        if(scope.paired)work["equivalent_exclusive_running_delta_ns"]=I(scope.deltas[name*2]);
        return work;
    };
    Value detail=work_detail(index);
    const auto key=perfsage::analysis::function_load_key(evidence.names.data[index]);
    if(key!=evidence.names.data[index]) {
        Array raw_names;I count=0;
        for(std::size_t i=0;i<evidence.names.size;++i)
            if(perfsage::analysis::function_load_key(evidence.names.data[i])==key) {
                ++count;if(raw_names.size()<16)raw_names.emplace_back(evidence.names.data[i]);
            }
        detail["name"]=key;detail["grouping"]=perfsage::analysis::function_load_grouping(key);
        detail["representative_raw_name"]=evidence.names.data[index];
        detail["raw_function_names"]=std::move(raw_names);
        detail["raw_function_name_count"]=count;
    }
    if(include_others) {
        Array others;const auto count=std::max<I>(0,function.selection[2]);
        for(I i=0;i<count;++i) {
            const auto selected=function.selection[3+i];
            if(selected<0||std::size_t(selected)>=evidence.names.size)continue;
            const auto name=function.order[selected];
            if(name<0||std::size_t(name)>=evidence.names.size)continue;
            others.emplace_back(work_detail(name));
        }
        detail["other_function_details"]=std::move(others);
    }
    if(work_minimum>=0) {
        // Reuse the shared exclusive-load ordering, not inclusive phase wall
        // time. Borrow the call graph only while projecting bounded evidence.
        std::map<I,const I*> indexed;std::set<I> parents;
        std::map<I,const I*> representative;
        for(std::size_t i=0;i+8<evidence.calls.size;i+=9) {
            const auto* call=evidence.calls.data+i;
            indexed[call[3]]=call;
            if(call[7]==1)parents.insert(call[4]);
            if(call[7]==1&&call[8])representative.emplace(call[6],call);
        }
        Array work;std::set<I> selected_names;
        for(std::size_t pos=0;pos<evidence.names.size&&work.size()<5;++pos) {
            const I name=function.order[pos];
            if(name<0||std::size_t(name)>=evidence.names.size||!selected_names.insert(name).second)continue;
            const auto* load=function.groups+std::size_t(name)*6;
            if(load[0]<=0||load[1]<work_minimum)continue;
            const auto sample=representative.find(name);if(sample==representative.end())continue;
            Array reverse_path;std::set<I> visited;const auto* call=sample->second;
            bool path_complete=true;
            while(call) {
                if(!visited.insert(call[3]).second||reverse_path.size()>=64) {path_complete=false;break;}
                if(call[6]>=0&&std::size_t(call[6])<evidence.names.size)
                    reverse_path.emplace_back(evidence.names.data[call[6]]);
                if(call[4]==0)break;
                const auto parent=indexed.find(call[4]);
                if(parent==indexed.end()||parent->second[0]>call[0]||parent->second[1]<call[1]) {
                    path_complete=false;break;
                }
                call=parent->second;
            }
            std::reverse(reverse_path.begin(),reverse_path.end());
            Array sources;const auto source_count=std::min(evidence.calls.size/9,evidence.source_calls.size/2);
            for(std::size_t j=0;j<source_count&&sources.size()<16;++j)
                if(evidence.calls.data[j*9+6]>=0&&std::size_t(evidence.calls.data[j*9+6])<evidence.names.size&&
                    perfsage::analysis::function_load_key(evidence.names.data[evidence.calls.data[j*9+6]])==
                    perfsage::analysis::function_load_key(evidence.names.data[name])&&evidence.calls.data[j*9+7]==1&&evidence.calls.data[j*9+8])
                    sources.emplace_back(evidence.source_calls.data[j*2+1]);
            auto item=work_detail(name);
            item["impact_threshold_ns"]=work_minimum;item["path"]=std::move(reverse_path);
            item["path_complete"]=path_complete;item["path_basis"]="representative_recorded_call";
            item["work_kind"]=parents.count(sample->second[3])?"residual_self":"recorded_leaf";
            item["source_call_ids"]=std::move(sources);
            work.emplace_back(std::move(item));
        }
        detail["workload_details"]=std::move(work);
        detail["workload_measurement"]="equivalent_exclusive_running/1";
    }
    std::string subject;
    const auto objects=oh_function_object_evidence(evidence,detail,&subject);
    if(!subject.empty())detail["object_work_name"]=std::move(subject);
    if(!objects.empty())detail["object_evidence"]=objects;
    return detail;
}
Value supply_detail(const PerfsageRunningResult* running,const PerfsageRunningScope* scope,const Value& frequency_supply) {
    if(!running||!running->integers||!running->ratios)return Value();
    return Object{{"branch",running->integers[0]},{"observed_duration_ns",scope?scope->observed_duration:0},{"threshold_ns",running->integers[6]},
        {"observed_running_ns",running->integers[2]},{"covered_running_ns",running->integers[3]},
        {"impact_duration_ns",running->integers[4]},{"counterfactual_estimate_ns",running->integers[5]},
        {"coverage_ratio",running->ratios[0]},
        {"supply_ratio",running->ratios[1]>=0?Value(running->ratios[1]):Value()},
        {"threshold_known",running->integers[6]>0},
        {"frequency_domains",value_field(frequency_supply,"domains")},
        {"frequency_total_saved_ns",value_field(frequency_supply,"saved_ns")},
        {"limit_saved_ns",value_field(frequency_supply,"limit_saved_ns")},
        {"ramp_saved_ns",value_field(frequency_supply,"ramp_saved_ns")},
        {"unexplained_saved_ns",value_field(frequency_supply,"unexplained_saved_ns")},
        {"sustained_low_saved_ns",value_field(frequency_supply,"sustained_low_saved_ns")},
        {"sustained_low_running_ns",value_field(frequency_supply,"sustained_low_running_ns")},
        {"compute_saved_ns",value_field(frequency_supply,"compute_saved_ns")},
        {"cluster_saved_ns",value_field(frequency_supply,"cluster_saved_ns")},
        {"compute_clusters",value_field(frequency_supply,"compute_clusters")},
        {"compute_scale_basis",value_field(frequency_supply,"compute_scale_basis")},
        {"reference_policy",value_field(frequency_supply,"compute_policy")}};
}
Value running_clue(const ScopeEvidence& evidence,const WorkByName& raw,const PerfsageFrameOutput& output,
        const PerfsageRunningResult* running,const PerfsageFrameNode& node,const Value& policy) {
    if(!output.running_clue[0]||!running||!running->functions||!running->functions->selection||
            !running->functions->groups||!running->functions->order)return Value();
    static const char* families[]={"","media_codec","graphics_api","graphics_buffer","image_decode","native_audio","trace_marker","texture_upload"};
    static const char* labels[]={"","音视频编解码","GPU／图形接口","图形缓冲区／分配","图像解码","音频处理","特殊点位","纹理上传"};
    const auto& functions=*running->functions;const auto position=functions.selection[0];
    if(position<0||std::size_t(position)>=evidence.names.size)return Value();
    const auto index=functions.order[position];if(index<0||std::size_t(index)>=evidence.names.size)return Value();
    const auto* row=functions.groups+std::size_t(index)*6;const auto family=output.running_clue[0];
    if(family<1||family>7)return Value();
    I covered=0;
    for(const auto& entry:raw)covered+=entry.second.running;
    const auto observed=node.running->observed_running;
    if(covered>observed)return Value();
    return Object{{"family",families[family]},{"label",labels[family]},
        {"marker",evidence.names.data[index]},{"calls",row[0]},
        {"source_ids",source_ids_for_name(evidence,functions.order[std::size_t(position)])},
        {"marker_running_ns",raw.at(perfsage::analysis::function_load_key(evidence.names.data[index])).running},
        {"covered_running_ns",covered},{"observed_running_ns",observed},
        {"unexplained_running_ns",observed-covered},
        {"coverage_ratio",observed?double(covered)/double(observed):0.0},
        {"status","candidate"},{"causal_claim",false},{"impact_duration_ns",Value()},
        {"catalog_version",2},{"limitation","点位仅提供调用机制线索，不能定量归因未覆盖 Running"},
        {"minimum_impact_ms",value_number(policy.at("explanation_minimum_ms"),1.0)}};
}
Value running_mechanism(const ScopeEvidence& evidence,const WorkByName& raw,const PerfsageRunningResult* running,
        const PerfsageFrameNode& node,const Value& policy,
        const std::vector<FunctionDelta>* function_deltas) {
    if(!running||!running->functions||!running->functions->groups||!running->functions->order||
            !node.names||!node.name_sizes)return Value();
    const auto& functions=*running->functions;const auto count=evidence.names.size;
    std::vector<I> amounts(count);std::vector<const char*> names(count);std::vector<std::size_t> sizes(count);
    for(std::size_t i=0;i<count;++i) {
        const auto ordered=functions.order[i];if(ordered<0||std::size_t(ordered)>=count)break;
        const auto name=std::size_t(ordered);
        amounts[i]=raw.at(perfsage::analysis::function_load_key(evidence.names.data[name])).running;
        if(function_deltas) {
            const auto found=std::find_if(function_deltas->begin(),function_deltas->end(),[&](const auto& delta){
                return delta.name==perfsage::analysis::function_load_key(evidence.names.data[name]);});
            if(found!=function_deltas->end())amounts[i]=found->equivalent_exclusive_running_delta_ns;
        }
        names[i]=node.names[name];sizes[i]=node.name_sizes[name];
    }
    const double minimum_ms=value_number(policy.at("explanation_minimum_ms"),1.0);
    if(!std::isfinite(minimum_ms)||minimum_ms<0||minimum_ms>9007199254740991.0/1e6)
        throw std::invalid_argument("invalid Running explanation minimum");
    const auto minimum=std::max<I>(1,I(minimum_ms*1e6));
    std::vector<I> output(4+count);const auto status=perfsage_running_mechanism(amounts.data(),names.data(),
        sizes.data(),count,node.running?node.running->observed_running:0,minimum,output.data());
    if(status)throw std::runtime_error("native Running mechanism projection failed: "+std::to_string(status));
    static const char* ids[]={"","media_codec","graphics_api_work","graphics_buffer_work","image_decode","audio_processing","","texture_upload"};
    static const char* titles[]={"","音视频编解码执行耗时","图形接口执行耗时","图形缓冲区处理耗时","图片解码","音频处理耗时","","纹理上传耗时"};
    if(output[0]<1||output[0]>7||output[0]==6)return Value();
    const I representative=output[3];if(representative<0||std::size_t(representative)>=count)return Value();
    Array members;I total=0;
    for(I i=0;i<output[2];++i) {
        const I position=output[4+std::size_t(i)];if(position<0||std::size_t(position)>=count)continue;
        const auto name_index=functions.order[std::size_t(position)];
        if(name_index<0||std::size_t(name_index)>=evidence.names.size)continue;
        const auto* row=functions.groups+std::size_t(name_index)*6;add_checked(total,amounts[std::size_t(position)],"Running mechanism impact");
        if(members.size()<5) {
            Object member{{"name",evidence.names.data[name_index]},{"calls",row[0]},
                {"running_ns",raw.at(perfsage::analysis::function_load_key(evidence.names.data[name_index])).running},
                {"source_ids",source_ids_for_name(evidence,name_index)}};
            if(function_deltas) {
                const auto delta=std::find_if(function_deltas->begin(),function_deltas->end(),[&](const auto& item){
                    return item.name==perfsage::analysis::function_load_key(evidence.names.data[name_index]);});
                member["equivalent_exclusive_running_delta_ns"]=delta==function_deltas->end()?Value(I(0)):Value(delta->equivalent_exclusive_running_delta_ns);
                member["call_delta"]=delta==function_deltas->end()?Value(I(0)):Value(delta->call_delta);
            }
            members.emplace_back(std::move(member));
        }
    }
    const auto representative_index=functions.order[std::size_t(representative)];
    if(representative_index<0||std::size_t(representative_index)>=evidence.names.size)return Value();
    Array source_ids;std::set<I> unique_sources;std::string evidence_text;
    for(I i=0;i<output[2];++i) {
        const I position=output[4+std::size_t(i)];
        if(position<0||std::size_t(position)>=count)continue;
        const I name_index=functions.order[std::size_t(position)];
        if(name_index<0||std::size_t(name_index)>=evidence.names.size)continue;
        for(const auto& source_id:source_ids_for_name(evidence,name_index))
            if(unique_sources.insert(value_integer(source_id)).second)source_ids.push_back(source_id);
    }
    for(const auto& member:members) {
        if(!evidence_text.empty())evidence_text+="；";
        evidence_text+=value_text(member.at("name"))+"："+std::to_string(value_integer(member.at("calls")))+
            " 次，Running "+std::to_string(value_number(member.at("running_ns"))/1e6)+" ms";
    }
    return Object{{"root_cause_id",ids[output[0]]},{"root_cause",titles[output[0]]},
        {"status","supported"},{"impact_duration_ns",total},
        {"impact_duration_ms",double(total)/1e6},{"source","deterministic_explanation"},
        {"evidence",evidence_text+"；仅归因已观测的调用执行时间，不包含未覆盖 Running"},
        {"investigation_detail",Object{{"measured_running_ns",total},
            {"marker_count",output[2]},{"source_ids",std::move(source_ids)}}},
        {"representative",evidence.names.data[std::size_t(representative_index)]},
        {"members",std::move(members)},
        {"impact_kind",function_deltas?"equivalent_exclusive_running_delta":"exclusive_running"}};
}
}

// The query has already measured eligible calls by their original raw label.
// Reuse that exact exclusive column; never remeasure intervals or normalize IDs.
I marker_exclusive_running(const ScopeEvidence& evidence,const Value& markers) {
    if(evidence.function_loads.size!=evidence.names.size*6)
        throw std::runtime_error("invalid measured function columns for runtime work");
    std::set<std::string> selected;
    for(const auto& marker:value_array(markers))
        if(value_integer(marker.at("thread_id"),-1)==evidence.scope.tid)
            selected.insert(value_text(marker.at("name")));
    I impact=0;
    for(std::size_t i=0;i<evidence.names.size;++i)
        if(selected.count(evidence.names.data[i]))
            add_checked(impact,evidence.function_loads.data[i*6+3],"runtime exclusive Running");
    return impact;
}

// Refine only secondary function explanations whose complete eligible call set
// is explicitly selected by this admitted runtime witness. Keep the primary and
// every raw measurement; names or ancestor containment alone are insufficient.
void absorb_runtime_function(Object& runtime,Array& decisions,const ScopeEvidence& evidence,
        const Value& markers,I impact) {
    if(value_text(runtime.at("status"))!="supported"||evidence.source_calls.size/2!=evidence.calls.size/9)return;
    Array covered;
    for(std::size_t position=1;position<decisions.size();++position) {
        auto& candidate=decisions[position];
        if(value_text(candidate.at("mechanism"))!="function_load"||value_text(candidate.at("status"))!="supported")continue;
        const auto& detail=candidate.at("function_detail");
        const auto key=value_text(detail.at("name"));const I amount=value_integer(detail.at("exclusive_running_ns"));
        if(key.empty()||amount<=0||amount>impact||value_integer(candidate.at("impact_duration_ns"))!=amount)continue;
        Array references;bool complete=true;
        for(std::size_t i=0;i<evidence.calls.size/9;++i) {
            const auto* call=evidence.calls.data+i*9;
            if(call[7]!=1||!call[8]||call[6]<0||std::size_t(call[6])>=evidence.names.size||
                    perfsage::analysis::function_load_key(evidence.names.data[call[6]])!=key)continue;
            const I source_call=evidence.source_calls.data[i*2+1];
            const bool selected=std::any_of(value_array(markers).begin(),value_array(markers).end(),[&](const Value& marker) {
                return value_integer(marker.at("source_call_id"),-1)==source_call&&
                    value_integer(marker.at("thread_id"),-1)==evidence.scope.tid&&
                    value_text(marker.at("name"))==evidence.names.data[call[6]]&&
                    value_integer(marker.at("start_ns"))<=call[0]&&value_integer(marker.at("end_ns"))>=call[1];
            });
            if(!selected||references.size()>=16){complete=false;break;}
            references.emplace_back(source_call);
        }
        if(!complete||references.empty())continue;
        covered.emplace_back(Object{{"name",key},{"exclusive_running_ns",amount},{"source_call_ids",std::move(references)},
            {"object_evidence",detail.at("object_evidence")}});
        candidate["status"]="not_applicable";
        candidate["reason"]="function_work_already_accounted_by_runtime_mechanism";
        candidate["covered_by_mechanism"]=runtime.at("mechanism");
    }
    if(!covered.empty())runtime["evidence"]["covered_functions"]=std::move(covered);
}

ProjectedFrame project_frame(const ScopeDescriptor& scope,const ScopeEvidence& evidence,
        const perfsage::analysis::EvidencePacket& packet,const PerfsageFrameOutput& output,
        const PerfsageFrameNode& node,const PerfsageRunningResult* running,
        const Value& query_metadata,const Value& policy,
        const std::vector<FunctionDelta>* function_deltas,I impact_minimum) {
    const auto duration=std::max<I>(0,scope.end_ns-scope.start_ns);
    const auto required=impact_minimum>=0?std::max<I>(1000,impact_minimum):perfsage::unit::scoped_impact_threshold(scope);
    const bool shared_running=running&&node.running&&output.running_complete&&!node.paired&&!node.guard&&
        root_thread_allowed(policy,scope.tid)&&observed_scheduler_scope(query_metadata.at("coverage"));
    // CPU coverage and exact-call identity use measured time, independently
    // of the work estimate used for ranking.
    WorkByName raw;
    if(running)for(std::size_t i=0;i<evidence.names.size;++i) {
        auto& totals=raw[perfsage::analysis::function_load_key(evidence.names.data[i])];
        totals.running+=evidence.function_loads.data[i*6+3];
        totals.uncovered+=evidence.uncovered_work.data[i];
    }
    const auto running_witness=shared_running?
        perfsage::select_running_witness(*node.running,*running,required,node.excluded_mechanisms):perfsage::RunningWitness{};
    auto primary_state=output.plans[0];
    if(blocking_thread_scope(scope.purpose)) {
        const auto selected=perfsage::select_dependency_state(output.verdicts,primary_state,required);
        if(selected>=0)primary_state=selected;
    }
    if(primary_state<0||primary_state>=5)throw std::runtime_error("native frame returned invalid primary state");
    const auto primary_verdict=output.verdicts+primary_state*4;
    const bool no_positive_pair=output.plans[3]!=0;
    const auto primary_code=no_positive_pair?-1:primary_state==0&&shared_running?running_witness.mechanism:primary_verdict[0];
    const auto primary_amount=blocking_thread_scope(scope.purpose)?
        output.plans[(primary_state+1)*4+1]:output.plans[1];
    const auto primary_impact=primary_state==0&&shared_running?running_witness.impact:primary_verdict[1];
    const auto query_coverage=query_metadata.at("coverage");
    const bool coverage_complete=observed_scheduler_scope(query_coverage);
    const bool allowed_thread=root_thread_allowed(policy,scope.tid);
    const I requested_coverage=value_integer(query_coverage.at("requested_ns"),duration);
    const I known_coverage=std::accumulate(evidence.states_ns.begin(),evidence.states_ns.end(),I(0));
    const I uncovered_coverage=std::max<I>(0,requested_coverage-known_coverage-evidence.unknown_ns);
    const I unknown_coverage=evidence.unknown_ns+uncovered_coverage;
    const auto coverage_detail=[&]() {
        return Object{{"requested_ns",requested_coverage},{"known_ns",known_coverage},
            {"unknown_ns",unknown_coverage},{"complete",coverage_complete}};
    };
    const bool primary_excluded=!no_positive_pair&&mechanism_excluded(policy,mechanism(primary_code,primary_state));
    const bool primary_supported=!no_positive_pair&&allowed_thread&&!primary_excluded&&
        (primary_state==0&&shared_running?running_witness.supported:primary_verdict[2]!=0);
    const bool primary_known=primary_verdict[3]!=0&&coverage_complete;
    const auto primary_status=!allowed_thread||primary_excluded?std::string("insufficient"):
        status_for(primary_state,primary_supported,primary_known,primary_amount,coverage_complete);

    Value evidence_value=packet.project(output);
    I frame_identity=-1,render_tid=-1;
    for(const auto& link:scope.frame_links) {
        if(frame_identity<0&&link.frame_identity>=0)frame_identity=link.frame_identity;
        const auto role=link.role;
        if(role=="render"||role=="renderthread"||role=="render_thread")render_tid=link.tid;
    }
    const int supply_rule=running_witness.supply_rule;
    evidence_value["public_mechanisms"]=packet.public_explanations(scope.start_ns,scope.end_ns,
        I(required),scope.tid,frame_identity,scope.tid,render_tid);
    const bool running_function_unconfirmed=!no_positive_pair&&primary_state==0&&
        coverage_complete&&!primary_supported&&allowed_thread&&!primary_excluded;
    Object primary{{"state",kStates[std::size_t(primary_state)]},
        {"mechanism",no_positive_pair||running_function_unconfirmed||!allowed_thread||primary_excluded?"unknown":mechanism(primary_code,primary_state)}, {"status",no_positive_pair||!allowed_thread||primary_excluded?"insufficient":primary_status},
        {"reason",!allowed_thread?"当前线程不在本次约束允许的线程集合中":primary_excluded?"用户约束排除了机制 "+mechanism(primary_code,primary_state):
            no_positive_pair?"配对 Trace 中未观察到正向调度状态增量，现有事实不能解释业务劣化":
            reason_for(primary_state,primary_code,primary_amount,primary_impact,primary_supported)},
        {"observed_ns",primary_amount},{"unknown_ns",evidence.unknown_ns},
        {"candidate_impact_ns",I(0)},{"cause",Value()},{"function",Value()},
        {"function_detail",Value()},{"other_function_details",Array{}},{"priority_detail",Value()},
        {"wait_detail",Value()},{"io_detail",Value()},{"sleep_detail",Value()},
        {"supply_counterfactual",Value()},{"running_clue",Value()},
        {"running_mechanism",Value()},{"thread_business_context",Value()}};
    if(primary_state==0&&primary_code==0&&running&&running->integers&&(running->integers[0]==1||running->integers[0]==3)) {
        const auto detail=selected_function_detail(evidence,raw,running,true,*node.running->functions,
            perfsage::unit::startup_impact(scope)?required:-1);
        if(!detail.null()) {
            primary["function"]=detail.at("name");primary["function_detail"]=detail;
            primary["other_function_details"]=detail.at("other_function_details");
            if(!primary_supported)primary["candidate_impact_ns"]=detail.at(node.paired?"equivalent_exclusive_running_delta_ns":"equivalent_exclusive_running_ns");
        }
    }
    primary["root_cause_id"]=no_positive_pair||running_function_unconfirmed||!allowed_thread||primary_excluded?"unknown":mechanism(primary_code,primary_state);
    if(!allowed_thread||primary_excluded)primary["candidate_impact_ns"]=0;
    if(!no_positive_pair&&primary_state==1&&primary_code!=5)primary["candidate_impact_ns"]=primary_impact;
    else if(primary_state==2&&!primary_supported&&output.wait_plan[0]==2)
        primary["candidate_impact_ns"]=node.wait_facts&&node.wait_facts[4]?node.wait_facts[4]:primary_amount;
    else if(primary_state==4&&primary_supported&&output.auxiliary_sizes[3]==0)
        primary["candidate_impact_ns"]=primary_impact;
    if(primary_state==1) {
        primary["priority_detail"]=priority_detail(packet.auxiliary,output,query_metadata);
    } else if(primary_state==0&&running) {
        primary["supply_counterfactual"]=supply_detail(running,node.running,evidence.metadata.at("frequency_supply"));
        if(primary_code==0||running_function_unconfirmed) {
            primary["running_clue"]=running_clue(evidence,raw,output,running,node,policy);
            primary["running_mechanism"]=running_mechanism(evidence,raw,running,node,policy,function_deltas);
            const auto& clue=primary["running_clue"];
            if(primary_status=="insufficient"&&!clue.null()) {
                primary["reason"]="未满足供给不足判定条件；Running "+
                    std::to_string(value_number(clue.at("observed_running_ns"))/1e6)+" ms，函数证据覆盖 "+
                    std::to_string(value_number(clue.at("coverage_ratio"))*100)+"%，未解释 "+
                    std::to_string(value_number(clue.at("unexplained_running_ns"))/1e6)+" ms；"+
                    value_text(clue.at("marker"))+" 提供"+value_text(clue.at("label"))+"调用线索，点位 Running "+
                    std::to_string(value_number(clue.at("marker_running_ns"))/1e6)+" ms（"+
                    std::to_string(value_integer(clue.at("calls")))+
                    " 次），不能据此定量归因或认定未覆盖部分的执行内容";
            }
            if(primary_status=="insufficient"&&running->functions&&running->functions->selection&&
                    running->functions->selection[0]>=0&&running->functions->groups) {
                const auto position=running->functions->selection[0];
                if(std::size_t(position)<evidence.names.size) {
                    const auto name=running->functions->order[position];
                    if(name>=0&&std::size_t(name)<evidence.names.size) {
                        const auto* row=running->functions->groups+std::size_t(name)*6;
                        const auto& scope_work=*node.running->functions;
                        const I explanatory=scope_work.paired?I(scope_work.deltas[name*2]):row[1];
                        primary["candidate_impact_ns"]=std::max<I>(0,explanatory);
                        const double share=duration>0?100.0*double(std::max<I>(0,explanatory))/double(duration):0.0;
                        primary["reason"]="未满足供给不足判定条件；"+value_text(primary.at("function"))+
                            (scope_work.paired?" 的等效大核排他 Running 增量 ":" 的等效大核排他 Running ")+
                            std::to_string(double(std::max<I>(0,explanatory))/1e6)+" ms（"+
                            std::to_string(row[0])+" 次）仅解释主要 Running 的 "+std::to_string(share)+
                            "%，不足以认定为根因";
                    }
                }
            }
        }
    } else if(primary_state==4) {
        if(primary_supported) {
            const auto detail=io_detail(evidence_value,scope);
            if(!detail.null()) {
                primary["io_detail"]=detail;primary["io_detail"]["thread_name"]=query_metadata.at("thread_name");
            }
            else primary["io_detail"]=Object{{"file",Value()},{"file_identity_kind","unavailable"},
                {"count",Value()},{"impact_duration_ns",primary_impact},{"thread_id",scope.tid},
                {"thread_name",query_metadata.at("thread_name")}};
            primary["candidate_impact_ns"]=primary_impact;
        }
    } else if(primary_state==2) {
        if(output.wait_plan[0]==1&&std::holds_alternative<Object>(evidence_value.at("java_lock").data))
            primary["wait_detail"]=evidence_value.at("java_lock");
        else if(output.wait_plan[0]==2)primary["sleep_detail"]=Object{{"status","insufficient"},
            {"reason","阻塞线程证据保留在依赖调查结果中"}};
    } else if(primary_state==3&&!value_array(evidence_value.at("d_waits")).empty()) {
        primary["wait_detail"]=evidence_value.at("d_waits").items().front();
    }
    if(primary_status=="supported"&&!no_positive_pair&&allowed_thread&&!primary_excluded) {
        const auto signature=signature_key(mechanism(primary_code,primary_state),
            primary.at("function_detail"),primary.at("wait_detail"),primary.at("io_detail"),query_metadata);
        if(!signature.null())primary["signature_key"]=signature;
    }
    primary["impact_duration_ns"]=primary_supported?Value(primary_impact):Value();
    primary["scheduler_state"]=kStates[std::size_t(primary_state)];
    primary["impact_threshold_ns"]=required;
    primary["conclusion_impact_policy"]=perfsage::unit::impact_policy_name(perfsage::unit::startup_impact(scope));
    if(primary_supported&&primary_impact<required&&!(primary_code==1&&supply_rule==2)) {
        primary["status"]="insufficient";
        primary["reason"]=perfsage::unit::startup_impact(scope)?"measured_impact_below_startup_threshold":"measured_impact_below_frame_threshold";
        primary["impact_admission"]="below_threshold";
    }
    primary["evidence"]=evidence_value;
    if(!allowed_thread||primary_excluded) {
        primary["action"]="apply_mechanism_constraint";
        primary["outcome"]="stop";
    }

    std::array<I,5> selected{};I selected_count=0;
    const I state_duration=std::max<I>(duration,
        std::accumulate(evidence.states_ns.begin(),evidence.states_ns.end(),evidence.unknown_ns));
    const auto select_code=perfsage_select_states(evidence.states_ns.data(),state_duration,selected.data(),&selected_count);
    if(select_code)throw std::runtime_error("native scheduler-state selection failed");
    // Keep the primary state first; secondary state explanations follow the
    // established 60/80 percent selection policy.
    std::vector<I> order{primary_state};
    for(I i=0;i<selected_count;++i)if(selected[std::size_t(i)]!=primary_state)order.push_back(selected[std::size_t(i)]);
    if(primary_state==0&&primary_status=="insufficient") {
        I fallback_count=0;std::array<I,5> fallback{};
        if(perfsage_running_fallback_states(evidence.states_ns.data(),state_duration,fallback.data(),&fallback_count))
            throw std::runtime_error("native Running fallback state selection failed");
        for(I i=0;i<fallback_count;++i)if(std::find(order.begin(),order.end(),fallback[std::size_t(i)])==order.end())
            order.push_back(fallback[std::size_t(i)]);
    }
    const bool frame_measurement=impact_minimum==0;
    if(frame_measurement) {
        order.clear();for(I state=0;state<5;++state)if(evidence.states_ns[std::size_t(state)]>0)order.push_back(state);
    } else if(order.size()>3)order.resize(3);

    ProjectedFrame result;
    Array decisions,receipts,state_branches;std::set<std::string> conclusion_ids;
    auto all_states=order;for(I state=0;state<5;++state)
        if(std::find(all_states.begin(),all_states.end(),state)==all_states.end())all_states.push_back(state);
    for(const auto state:all_states) {
        const auto* verdict=output.verdicts+state*4;
        const bool state_no_positive=output.plans[(state+1)*4+3]!=0;
        const I code=state_no_positive?-1:state==0&&shared_running?running_witness.mechanism:verdict[0];
        const I impact=state==0&&shared_running?running_witness.impact:verdict[1];
        const I supported=state==0&&shared_running?I(running_witness.supported):verdict[2],known=verdict[3];
        const auto amount=output.plans[(state+1)*4+1];
        const bool state_supported=!state_no_positive&&allowed_thread&&supported!=0;
        const auto state_mechanism=state_no_positive?std::string("unknown"):mechanism(code,state);
        const bool state_excluded=!state_no_positive&&mechanism_excluded(policy,state_mechanism);
        const auto status=state_no_positive||!allowed_thread||state_excluded?std::string("insufficient"):
            status_for(state,state_supported,known!=0&&coverage_complete,amount,coverage_complete);
        const bool running_unconfirmed=!state_no_positive&&state==0&&
            coverage_complete&&!state_supported&&allowed_thread&&!state_excluded;
        Object row{{"state",kStates[std::size_t(state)]},
            {"mechanism",state_no_positive||running_unconfirmed||!allowed_thread||state_excluded?"unknown":state_mechanism},
            {"root_cause_id",state_no_positive||running_unconfirmed||!allowed_thread||state_excluded?"unknown":state_mechanism},
            {"status",status},{"reason",!allowed_thread?"当前线程不在本次约束允许的线程集合中":state_excluded?"用户约束排除了机制 "+state_mechanism:state_no_positive?
                "配对 Trace 中未观察到正向调度状态增量，现有事实不能解释业务劣化":
                reason_for(state,code,amount,impact,state_supported)},
            {"observed_ns",amount},{"unknown_ns",evidence.unknown_ns},{"candidate_impact_ns",I(0)},
            {"cause",Value()},{"function",Value()},{"function_detail",Value()},
            {"other_function_details",Array{}},{"priority_detail",Value()},{"wait_detail",Value()},
            {"io_detail",Value()},{"sleep_detail",Value()},{"supply_counterfactual",Value()},
            {"running_clue",Value()},{"running_mechanism",Value()},{"thread_business_context",Value()}};
        if(!allowed_thread||state_excluded) {
            row["action"]="apply_mechanism_constraint";
            row["outcome"]="stop";
        }
    if(state==0&&code==0&&running&&running->integers&&(running->integers[0]==1||running->integers[0]==3)) {
            const auto detail=selected_function_detail(evidence,raw,running,false,*node.running->functions,
                perfsage::unit::startup_impact(scope)?required:-1);
            if(!detail.null()) {
                row["function"]=detail.at("name");row["function_detail"]=detail;
                if(!state_supported)row["candidate_impact_ns"]=detail.at(node.paired?"equivalent_exclusive_running_delta_ns":"equivalent_exclusive_running_ns");
            }
        } else if(state==1&&!state_no_positive)row["priority_detail"]=priority_detail(packet.auxiliary,output,query_metadata);
        else if(state==0&&running) {
            row["supply_counterfactual"]=supply_detail(running,node.running,evidence.metadata.at("frequency_supply"));
            if(code==0||running_unconfirmed) {
                row["running_clue"]=running_clue(evidence,raw,output,running,node,policy);
                row["running_mechanism"]=running_mechanism(evidence,raw,running,node,policy,function_deltas);
            }
        } else if(state==4&&state_supported) {
            const auto detail=io_detail(evidence_value,scope);
            row["io_detail"]=detail.null()?Value(Object{{"file",Value()},
                {"file_identity_kind","unavailable"},{"count",Value()},
                {"impact_duration_ns",impact},{"thread_id",scope.tid}}):detail;
            row["io_detail"]["thread_name"]=query_metadata.at("thread_name");
            row["candidate_impact_ns"]=impact;
        } else if(state==3&&!value_array(evidence_value.at("d_waits")).empty())
            row["wait_detail"]=evidence_value.at("d_waits").items().front();
        else if(state==2&&output.wait_plan[0]==1&&std::holds_alternative<Object>(evidence_value.at("java_lock").data))
            row["wait_detail"]=evidence_value.at("java_lock");
        if(state_supported&&!state_no_positive&&!state_excluded) {
            const auto signature=signature_key(state_mechanism,row.at("function_detail"),
                row.at("wait_detail"),row.at("io_detail"),query_metadata);
            if(!signature.null())row["signature_key"]=signature;
        }
        row["impact_duration_ns"]=state_supported?Value(impact):Value();
        row["scheduler_state"]=kStates[std::size_t(state)];
        row["impact_threshold_ns"]=required;
        row["conclusion_impact_policy"]=perfsage::unit::impact_policy_name(perfsage::unit::startup_impact(scope));
        if(state_supported&&impact<required&&!(state==0&&code==1&&supply_rule==2)) {
            row["status"]="insufficient";
            row["reason"]=perfsage::unit::startup_impact(scope)?"measured_impact_below_startup_threshold":"measured_impact_below_frame_threshold";
            row["impact_admission"]="below_threshold";
        }
        if(state==primary_state)row=primary;
        state_branches.emplace_back(row);
        const auto identity=value_text(row.at("root_cause_id"));
        if((std::find(order.begin(),order.end(),state)!=order.end()||
                (blocking_thread_scope(scope.purpose)&&state_supported&&impact>=required))&&
                conclusion_ids.insert(identity).second)decisions.emplace_back(row);
    }
    if(running_function_unconfirmed) {
        const auto& clue=primary.at("running_mechanism");
        const auto id=value_text(value_field(clue,"root_cause_id"));
        if(std::holds_alternative<Object>(clue.data)&&!id.empty()&&
                value_text(value_field(clue,"status"))=="supported"&&
                value_number(value_field(clue,"impact_duration_ns"))>=required&&conclusion_ids.insert(id).second) {
            const auto signature=Array{Value(id),clue.at("representative")};
            decisions.emplace_back(Object{{"root_cause_id",id},{"mechanism",id},
                {"root_cause",value_field(clue,"root_cause")},{"state","running"},
                {"status","supported"},{"reason",value_field(clue,"evidence")},
                {"impact_ns",value_field(clue,"impact_duration_ns")},
                {"impact_duration_ns",value_field(clue,"impact_duration_ns")},
                {"source","deterministic_explanation"},{"evidence",clue},
                {"signature_key",signature},{"supplementary",true}});
            receipts.emplace_back(Object{{"id",id},{"mechanism",id},{"status","supported"},
                {"scope",scope_identity(scope)},{"signature_key",signature},
                {"checked_fact_families",Array{"function_calls","running_intervals"}},
                {"coverage",coverage_detail()},{"impact_ns",value_field(clue,"impact_duration_ns")},
                {"budget",Object{{"status","not_applicable"},{"reason","native_running_mechanism_has_no_separate_budget"}}},
                {"gaps",Array{}}});
        }
    }
    for(I state=0;state<5;++state) {
        const auto* verdict=output.verdicts+state*4;
        const bool state_no_positive=output.plans[(state+1)*4+3]!=0;
        const I code=state_no_positive?-1:state==0&&shared_running?running_witness.mechanism:verdict[0];
        const I supported=state==0&&shared_running?I(running_witness.supported):verdict[2],known=verdict[3];
        const I selected_impact=state==0&&shared_running?running_witness.impact:verdict[1];
        const auto amount=output.plans[(state+1)*4+1];
        const auto identity=state_no_positive?std::string("unknown"):mechanism(code,state);
        const bool excluded=!state_no_positive&&mechanism_excluded(policy,identity);
        const auto status=state_no_positive?std::string("insufficient"):
            receipt_status_for(amount>0,supported!=0&&(selected_impact>=required||
                (state==0&&code==1&&supply_rule==2)),known!=0,coverage_complete);
        Array checked_families{"scheduler_states"};
        if(state==0)checked_families.insert(checked_families.end(),{"function_calls","running_intervals"});
        if(state==3||state==4)checked_families.emplace_back(state==3?"blocked_reason_markers":"file_io_markers");
        if(state==1)checked_families.emplace_back("priority_samples");
        if(state==2)checked_families.emplace_back("wait_and_lock_facts");
        Value signature;
        if(identity!="unknown"&&!state_no_positive&&!excluded&&allowed_thread) {
            Value function=Value::object(),wait=Value::object(),io=Value::object();
            if(state==0&&running&&running->functions&&running->functions->selection&&running->functions->selection[0]>=0&&
                    running->functions->order&&running->functions->groups) {
                const auto position=running->functions->selection[0];
                if(std::size_t(position)<evidence.names.size) {
                    const auto index=running->functions->order[position];
                    if(index>=0&&std::size_t(index)<evidence.names.size)function=Object{{"name",evidence.names.data[index]}};
                }
            }
            if(state==2)wait=evidence_value.at("java_lock");
            if(state==3&&!value_array(evidence_value.at("d_waits")).empty())wait=evidence_value.at("d_waits").items().front();
            if(state==4)io=io_detail(evidence_value,scope);
            signature=signature_key(identity,function,wait,io,query_metadata);
        }
        Object receipt{{"id",identity},{"mechanism",identity},
            {"selected_for_explanation",std::find(order.begin(),order.end(),state)!=order.end()},
            {"status",!allowed_thread||excluded?"not_checked":status},
            {"scope",scope_identity(scope)},
            {"checked_fact_families",!allowed_thread||excluded?Array{}:std::move(checked_families)},
            {"coverage",Object{{"requested_ns",requested_coverage},
                {"known_ns",known_coverage},{"unknown_ns",unknown_coverage},
                {"state_observed_ns",amount},{"complete",coverage_complete}}},
            {"budget",Object{{"status","not_applicable"},{"reason","frame_kernel_has_no_separate_budget"}}},
            {"gaps",!allowed_thread?Array{"thread_excluded_by_constraint"}:excluded?Array{"mechanism_excluded_by_constraint"}:
                coverage_complete?Array{}:Array{"scheduler_state_coverage_incomplete"}}};
        if(!signature.null())receipt["signature_key"]=std::move(signature);
        receipts.emplace_back(std::move(receipt));
    }
    auto append_supports=[&](const Value& values,const char* fact_family) {
        for(const auto& value:value_array(values)) {
            const auto id=value_text(value.at("mechanism"));if(id.empty()||conclusion_ids.count(id)||
                    !allowed_thread||mechanism_excluded(policy,id))continue;
            // Generic pipeline/executor occupancy remains evidence. A specific
            // child mechanism must independently satisfy its own root rule.
            if(perfsage_public_mechanism_role(id.c_str())==1)continue;
            const auto impact=id=="jit_compile"?marker_exclusive_running(evidence,value.at("markers")):
                value_integer(value.at("impact_ns"));
            if(impact<required)continue;
            Value support=value;
            if(id=="jit_compile") {
                support["inclusive_running_ns"]=value.at("impact_ns");
                support["impact_ns"]=impact;support["measurement_basis"]="exclusive_running";
            }
            conclusion_ids.insert(id);
            const auto support_status=coverage_complete?"supported":"insufficient";
            const auto signature=mechanism_signature(id,support);
            Object row{{"root_cause_id",id},{"mechanism",id},{"status",support_status},
                {"reason",coverage_complete?"mechanism_markers_and_scheduler_states_support":"scheduler_state_coverage_incomplete"},
                {"supplementary",true},{"impact_ns",impact},{"evidence",support}};
            if(!signature.null()) {
                row["signature_key"]=signature;
                row["trace_markers"]=value_field(value,"markers");
            }
            decisions.emplace_back(std::move(row));
            Object receipt{{"id",id},{"mechanism",id},{"status",support_status},
                {"scope",scope_identity(scope)},{"checked_fact_families",Array{fact_family}},
                {"coverage",coverage_detail()},{"impact_ns",impact},
                {"budget",Object{{"status","not_applicable"},
                    {"reason","native_mechanism_kernel_has_no_separate_budget"}}},
                {"gaps",Array{}}};
            if(!signature.null())receipt["signature_key"]=signature;
            receipts.emplace_back(std::move(receipt));
        }
    };
    append_supports(evidence_value.at("network"),"network_markers_and_scheduler_states");
    append_supports(evidence_value.at("supplementary"),"special_function_calls_and_scheduler_states");
    append_supports(evidence_value.at("public_mechanisms"),"public_mechanism_calls_and_scheduler_states");
    std::map<std::string,I> gc_impacts;
    std::map<std::string,Array> gc_markers_by_kind;
    for(const auto& row:value_array(evidence_value.at("gc"))) {
        const auto name=value_text(row.at("kind"));const I a=value_integer(row.at("start_ns")),b=value_integer(row.at("end_ns"));
        if(b>a)gc_impacts[name]+=(b-a);
        auto& selected_markers=gc_markers_by_kind[name];
        for(const auto& marker:value_array(value_field(row,"markers"))) {
            const auto source_id=value_integer(value_field(marker,"source_call_id"),-1);
            const bool duplicate=std::any_of(selected_markers.begin(),selected_markers.end(),[&](const Value& existing) {
                return value_integer(value_field(existing,"source_call_id"),-2)==source_id;
            });
            if(!duplicate)selected_markers.push_back(marker);
        }
    }
    if(gc_impacts.count("gc_execution"))
        gc_impacts["gc_execution"]=marker_exclusive_running(evidence,gc_markers_by_kind["gc_execution"]);
    for(const auto& item:gc_impacts) {
        const std::string id=item.first=="gc_completion_wait"?"gc_completion_wait":"gc_execution";
        if(conclusion_ids.count(id)||item.second<required||!allowed_thread||mechanism_excluded(policy,id))continue;
        conclusion_ids.insert(id);Value detail=Object{{"kind",item.first},{"impact_ns",item.second},
            {"markers",gc_markers_by_kind[item.first]}};
        if(id=="gc_execution")detail["measurement_basis"]="exclusive_running";
        const auto signature=mechanism_signature(id,detail);
        const auto support_status=coverage_complete?"supported":"insufficient";
        Object decision{{"root_cause_id",id},{"mechanism",id},{"status",support_status},
            {"reason",coverage_complete?"gc_markers_and_scheduler_states_support":"scheduler_state_coverage_incomplete"},
            {"supplementary",true},{"impact_ns",item.second},{"evidence",detail}};
        if(!signature.null()) {
            decision["signature_key"]=signature;
            decision["trace_markers"]=detail.at("markers");
        }
        decisions.emplace_back(std::move(decision));
        Object receipt{{"id",id},{"mechanism",id},{"status",support_status},{"scope",scope_identity(scope)},
            {"checked_fact_families",Array{"gc_markers_and_scheduler_states"}},
            {"coverage",coverage_detail()},{"impact_ns",item.second},
            {"budget",Object{{"status","not_applicable"},
                {"reason","native_mechanism_kernel_has_no_separate_budget"}}},
            {"gaps",Array{}}};
        if(!signature.null())receipt["signature_key"]=signature;
        receipts.emplace_back(std::move(receipt));
    }
    if(supply_rule) {
        const auto supply=supply_detail(running,node.running,evidence.metadata.at("frequency_supply"));
        const auto rule=supply_rule==2?"threshold_crossing":"impact_ranking";
        Object candidate{{"mechanism","cpu_supply"},{"root_cause_id","cpu_supply"},
            {"state","running"},{"scheduler_state","running"},{"status","supported"},
            {"observed_ns",evidence.states_ns[0]},{"unknown_ns",evidence.unknown_ns},
            {"impact_duration_ns",running->integers[4]},{"candidate_impact_ns",I(0)},
            {"supply_counterfactual",supply},{"supply_output_rule",rule},
            {"impact_threshold_ns",required},{"impact_admission",supply_rule==2?"threshold_crossing":"scope_impact_threshold"},
            {"impact_group","cpu_frequency_supply"},{"impact_is_additive",false},
            {"signature_key",Array{"cpu_supply"}},
            {"reason",supply_rule==2?"供给给满后的整帧估算低于丢帧判断阈值；同时参与影响时长排序":
                "供给差距估算影响达到当前范围的影响阈值，参与统一影响时长排序"}};
        bool replaced=false;
        for(auto& decision:decisions)if(value_text(decision.at("mechanism"))=="cpu_supply") {
            decision=candidate;replaced=true;break;
        }
        if(!replaced)decisions.emplace_back(candidate);
        // The old deadline branch short-circuited workload selection. Its
        // independently measured function now remains a separate candidate.
        if((running->integers[0]==1||running->integers[0]==3)&&!mechanism_excluded(policy,"function_load")&&
                running->functions&&running->functions->selection&&running->functions->selection[1]&&
                std::none_of(decisions.begin(),decisions.end(),[](const Value& row){return value_text(row.at("mechanism"))=="function_load";})) {
            const auto detail=selected_function_detail(evidence,raw,running,true,*node.running->functions,
                perfsage::unit::startup_impact(scope)?required:-1);
            const auto amount=value_integer(value_field(detail,node.paired?"equivalent_exclusive_running_delta_ns":"equivalent_exclusive_running_ns"));
            if(!detail.null()&&amount>=required) {
                decisions.emplace_back(Object{
                {"mechanism","function_load"},{"root_cause_id","function_load"},
                {"state","running"},{"scheduler_state","running"},{"status","supported"},
                {"function",detail.at("name")},{"function_detail",detail},
                {"other_function_details",detail.at("other_function_details")},
                {"observed_ns",evidence.states_ns[0]},{"impact_duration_ns",amount},
                {"impact_threshold_ns",required},{"supply_counterfactual",supply},
                {"signature_key",Array{"function_load",detail.at("name")}},
                {"reason",reason_for(0,0,evidence.states_ns[0],amount,true)}});
                receipts.emplace_back(Object{{"id","function_load"},{"mechanism","function_load"},{"status","supported"},
                    {"scope",scope_identity(scope)},{"signature_key",Array{"function_load",detail.at("name")}},
                    {"checked_fact_families",Array{"function_calls","running_intervals"}},
                    {"coverage",coverage_detail()},{"impact_ns",amount},
                    {"budget",Object{{"status","not_applicable"},{"reason","shared_running_work_measurement"}}},
                    {"gaps",Array{}}});
            }
        }
        std::stable_sort(decisions.begin(),decisions.end(),[](const Value& a,const Value& b){
            const bool left=value_text(a.at("status"))=="supported",right=value_text(b.at("status"))=="supported";
            if(left!=right)return left;
            return value_number(a.at("impact_duration_ns"),-1)>value_number(b.at("impact_duration_ns"),-1);
        });
        if(!decisions.empty())primary=std::get<Object>(decisions.front().data);
        Value supply_receipt=Object{{"id","cpu_supply"},{"mechanism","cpu_supply"},{"status","supported"},
            {"scope",scope_identity(scope)},{"signature_key",Array{"cpu_supply"}},
            {"checked_fact_families",Array{"scheduler_states","cpu_frequencies"}},
            {"coverage",coverage_detail()},{"impact_ns",running->integers[4]},
            {"supply_output_rule",rule},{"selected_for_explanation",true},
            {"budget",Object{{"status","not_applicable"},{"reason","shared_running_supply_estimate"}}},
            {"gaps",Array{}}};
        bool receipt_replaced=false;
        for(auto& receipt:receipts)if(value_text(receipt.at("mechanism"))=="cpu_supply") {
            receipt=supply_receipt;receipt_replaced=true;break;
        }
        if(!receipt_replaced)receipts.emplace_back(std::move(supply_receipt));
    }
    Array selected_states;Object shares;
    for(const auto state:order)selected_states.emplace_back(kStates[std::size_t(state)]);
    for(std::size_t state=0;state<5;++state)if(evidence.states_ns[state]>0)
        shares[kStates[state]]=state_duration?double(evidence.states_ns[state])/double(state_duration):0.0;
    Value selection=Object{{"duration_ns",state_duration},{"states_ns",state_values(evidence.states_ns)},
        {"selected_states",std::move(selected_states)},{"shares",std::move(shares)},
        {"exclusive_dominance_threshold",.60},{"cumulative_top_two_threshold",.80},{"max_states",3}};
    selection["branches"]=std::move(state_branches);
    Value blocker_observation;
    if(blocking_thread_scope(scope.purpose)&&!node.guard&&allowed_thread) {
        // Reuse the already calculated selection; do not copy all branches or
        // select/renormalize states a second time when coverage is incomplete.
        Array components,observed_states;std::string summary;
        static constexpr const char* labels[]={"CPU执行","Runnable等待","Sleep等待","不可中断阻塞等待","IO等待"};
        for(const I state:order) {
            const I amount=evidence.states_ns[std::size_t(state)];
            if(amount<=0)continue;
            if((state==0&&(mechanism_excluded(policy,"function_load")||mechanism_excluded(policy,"thread_high_load")))||
                    (state==1&&(mechanism_excluded(policy,"cpu_scheduling_delay")||mechanism_excluded(policy,"priority_insufficiency")))||
                    (state==4&&mechanism_excluded(policy,"io_blocking")))continue;
            Object component{{"state",kStates[std::size_t(state)]},{"label",labels[state]},
                {"observed_ns",amount},{"status","observed"},{"causal_claim",false}};
            if(state==4)component["io_detail"]=io_detail(evidence_value,scope);
            if(!summary.empty())summary+="、";summary+=labels[state];
            observed_states.emplace_back(kStates[std::size_t(state)]);
            components.emplace_back(std::move(component));
        }
        if(!components.empty()&&output.function_counts[0]==0) {
            blocker_observation=Object{{"schema","native-blocker-state-observation/1"},
                {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
                {"coverage_basis","exact_dependency_contribution_ranges"},
                {"range_count",I(value_array(query_metadata.at("ranges")).size())},
                {"scheduler_selection_ref","native_scheduler_selection"},
                {"selected_states",std::move(observed_states)},{"components",std::move(components)},
                {"summary",std::move(summary)},{"causal_claim",false},{"coverage",query_coverage}};
        }
        // A blocking thread can be busy across many small instrumented calls.
        // Only a supported specific cause suppresses the thread-level fallback.
        bool specific=false;
        for(const auto& row:decisions) {
            const auto mechanism=value_text(row.at("mechanism"));
            if(value_text(row.at("status"))=="supported"&&mechanism!="unknown"&&
                    mechanism!="unknown_cpu_execution"&&mechanism!="thread_high_load"){specific=true;break;}
        }
        const auto name=value_text(query_metadata.at("thread_name"));
        auto observed=blocking_running_fallback(name.empty()?"线程 "+std::to_string(scope.tid):name,
            evidence.states_ns[0],required,specific,
            mechanism_excluded(policy,"thread_high_load")||mechanism_excluded(policy,"function_load"),evidence.running.size>0);
        if(!observed.null()) {
            for(const auto& field:std::get<Object>(observed.data))primary[field.first]=field.second;
            primary["supply_counterfactual"]=Value();primary["running_clue"]=Value();primary["running_mechanism"]=Value();
            primary["priority_detail"]=Value();primary["io_detail"]=Value();primary["wait_detail"]=Value();
            if(std::holds_alternative<Object>(primary["decision_audit"].data)) {
                primary["decision_audit"]["outcome"]="supported";
                primary["decision_audit"]["reason"]="native_observed_blocker_running_without_specific_cause";
            }
            decisions.insert(decisions.begin(),primary);
        }
    }
    // Supply ranking can append a secondary function after runtime witnesses.
    // Refine only after that selection has finalized the original primary.
    for(auto& decision:decisions) {
        const auto id=value_text(decision.at("mechanism"));
        if(id=="gc_execution"||id=="jit_compile")
            absorb_runtime_function(std::get<Object>(decision.data),decisions,evidence,
                decision.at("evidence").at("markers"),value_integer(decision.at("impact_ns")));
    }
    result.finding=Object{{"conclusion_impact_policy",perfsage::unit::impact_policy_name(perfsage::unit::startup_impact(scope))},
        {"scope_identity",scope_identity(scope)},
        {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"states_ns",state_values(evidence.states_ns)},{"unknown_ns",evidence.unknown_ns}};
    result.finding["primary_conclusion"]=std::move(primary);
    result.finding["hypotheses"]=decisions;
    result.finding["evidence"]=std::move(evidence_value);
    result.finding["query_coverage"]=query_coverage;
    result.finding["analysis_policy"]=saved_policy(policy);
    result.finding["native_scheduler_selection"]=std::move(selection);
    if(frame_measurement) {
        result.finding["decision_scope"]="frame_participant_measurement";
        result.finding["frame_work_measurements"]=decisions;
        result.finding["frame_work_supply"]=supply_detail(running,node.running,evidence.metadata.at("frequency_supply"));
        result.finding["frame_work_supply_allowed"]=allowed_thread&&!mechanism_excluded(policy,"cpu_supply");
    }
    if(supply_rule)result.finding["conclusion_order"]="impact_descending";
    if(!blocker_observation.null())result.finding["blocker_state_observation"]=std::move(blocker_observation);
    result.decisions=std::move(decisions);result.receipts=std::move(receipts);
    return result;
}
} // namespace perfsage::unit
