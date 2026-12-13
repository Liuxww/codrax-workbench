#include "observed_scheduler.h"
#include "frame_work_analysis.h"
#include "analysis_core.h"
#include "function_load_identity.h"
#include "unit_conclusion_impact.h"
#include "unit_scope_identity.h"
#include "value_array.h"
#include "unit_thread_work_observation.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <set>
#include <stdexcept>

extern "C" int perfsage_select_states(const int64_t*,int64_t,int64_t*,int64_t*);
extern "C" int perfsage_running_fallback_states(const int64_t*,int64_t,int64_t*,int64_t*);
namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
const Value& member(const Value& v,const char* key){return impact_member(v,key);}
const Array& value_array(const Value& v){static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;}
bool yes(const Value& v){const auto* b=std::get_if<bool>(&v.data);return b&&*b;}
void add(I& total,I amount) {
    if(amount<0||amount>9007199254740991LL-total)throw std::runtime_error("frame work measurement exceeds exact integer range");
    total+=amount;
}
std::string receipt_identity(const ScopeDescriptor& scope,const Value& candidate) {
    const auto& observation=member(scope.observation,"observation_id").null()?member(scope.observation,"id"):member(scope.observation,"observation_id");
    return stable_identity("frame-work-receipt",Array{observation,Value(I(scope.source_index)),
        Value(scope.start_ns),Value(scope.end_ns),member(candidate,"thread_id"),
        member(candidate,"mechanism"),member(candidate,"signature_key"),member(candidate,"function")});
}
Object states(const std::array<I,5>& a) {
    static const char* names[]={"running","runnable","sleep","d","io"};Object out;
    for(std::size_t i=0;i<5;++i)out[names[i]]=a[i];return out;
}
}
const char* measured_running_coverage(const ScopeEvidence& evidence,I& covered) {
    covered=0;const I running=evidence.states_ns[0];
    bool calls=false;for(std::size_t i=0;i<evidence.calls.size/9;++i)calls|=evidence.calls.data[i*9+7]==1;
    if(evidence.function_loads.size%6||(evidence.function_loads.size&&!evidence.function_loads.data)||
            (calls&&!evidence.function_loads.size))return "work_measurement_unavailable";
    for(std::size_t i=0;i<evidence.function_loads.size;i+=6) {
        const I amount=evidence.function_loads.data[i+3];
        if(amount<0||amount>running-covered)return "work_coverage_invalid";
        covered+=amount;
    }
    return nullptr;
}
namespace {
bool complete_wait_cause(const Value& cause) {
    const auto id=member(cause,"mechanism").text().empty()?member(cause,"root_cause_id").text():member(cause,"mechanism").text();
    if(id!="sleep_dependency"&&id!="synchronous_wait")return true;
    const auto& detail=member(cause,"sleep_detail");
    return member(detail,"blocker_thread_id").integer()>0&&member(detail,"contribution_ns").integer()>0;
}
bool admitted_cause(const Value& cause,I minimum) {
    const auto id=member(cause,"mechanism").text().empty()?member(cause,"root_cause_id").text():member(cause,"mechanism").text();
    const auto admission=member(cause,"impact_admission").text();
    const auto status=member(cause,"status").text();
    if((status!="supported"&&!(status.empty()&&admission=="admitted"))||id.empty()||id=="unknown"||
            id=="unknown_cpu_execution"||id=="thread_high_load"||
            yes(member(cause,"excluded_by_constraint"))||!complete_wait_cause(cause))return false;
    if(admission=="below_threshold"||admission=="below_frame_threshold"||admission=="frame_state_not_selected"||
            admission=="insufficient_witness"||admission=="not_quantified"||admission=="trace_integrity_incomplete")return false;
    if(id=="function_load"&&member(cause,"function").text().empty()&&
            member(member(cause,"function_detail"),"name").text().empty())return false;
    if(member(cause,"supply_output_rule").text()=="threshold_crossing"||admission=="frequency_source_model")return true;
    const auto& amount=member(cause,"impact_duration_ns").null()?member(cause,"impact_ns"):member(cause,"impact_duration_ns");
    if(const auto* n=std::get_if<double>(&amount.data))return std::isfinite(*n)&&*n>=double(minimum);
    if(!amount.null())return amount.integer(-1)>=minimum;
    const auto& ms=member(cause,"impact_duration_ms");
    if(const auto* n=std::get_if<double>(&ms.data))return std::isfinite(*n)&&*n>=double(minimum)/1e6;
    if(const auto* n=std::get_if<I>(&ms.data))return double(*n)>=double(minimum)/1e6;
    return false;
}
}
void finalize_frame_work_observation(Value& finding,const char* priority_reason) {
    auto* fields=std::get_if<Object>(&finding.data);if(!fields)return;
    const auto found=fields->find("frame_local_conclusion");if(found==fields->end())return;
    auto& local=found->second;
    if(!std::holds_alternative<Object>(local.data)||member(local,"reason").text()=="not_frame_scope")return;
    // Preserve incomplete wait candidates as audit evidence, not positive roots.
    const auto validate_wait=[](Value& cause) {
        if(member(cause,"status").text()=="supported"&&!complete_wait_cause(cause)) {
            cause["status"]="insufficient";cause["reason_code"]="dependency_evidence_incomplete";
            cause["reason"]="dependency_evidence_incomplete";
        }
    };
    validate_wait(finding["primary_conclusion"]);
    if(auto* rows=std::get_if<Array>(&finding["hypotheses"].data))for(auto& row:*rows)validate_wait(row);
    if(member(member(member(finding,"query_coverage"),"trace_integrity"),"status").text()=="loss_observed") {
        local["eligible"]=false;local["status"]="insufficient";local["reason"]="trace_capture_integrity_incomplete";return;
    }
    I minimum=member(local,"impact_threshold_ns").integer();
    if(minimum<=0) {
        if(member(finding,"start_ns").integer(-1)<0||member(finding,"end_ns").integer(-1)<=member(finding,"start_ns").integer())return;
        minimum=scoped_impact_threshold(finding);
    }
    bool specific=false;
    for(const auto* field:{"hypotheses","native_frame_explanations"})
        for(const auto& cause:value_array(member(finding,field)))specific|=admitted_cause(cause,minimum);
    if(specific) {
        local["eligible"]=false;local["status"]="insufficient";local["reason"]=priority_reason;return;
    }
    if(!yes(member(local,"closed_scope"))||!yes(member(local,"constraints_applied"))||
            member(member(local,"conclusion"),"status").text()!="supported")return;
    local["eligible"]=true;local["status"]="supported";local["reason"]="native_absolute_scope_work_observation";
}
FrameWorkAnalysis analyze_frame_work(const ScopeDescriptor& scope,
        const std::vector<FrameWorkParticipant>& participants,const ControlView& control,bool allow_work_observation) {
    if(participants.empty())throw std::invalid_argument("frame analysis has no participants");
    FrameWorkAnalysis result;const I required=scoped_impact_threshold(scope);
    std::array<I,5> work{};I unknown=0,requested=0;bool complete=true,supply_complete=true,supply_allowed=true;
    std::set<I> tids;std::set<std::string> identities;Array measurements,thread_ids,candidates;
    std::vector<perfsage::FrameSupplyMeasurement> supply_parts;
    I sustained_low=0,sustained_running=0;
    const Value* main_wait=nullptr;
    for(const auto& part:participants) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame analysis cancelled");
        if(part.tid<=0||!tids.insert(part.tid).second||!part.evidence||!part.measurement)
            throw std::invalid_argument("frame participant must have unique thread identity and measured evidence");
        const auto& evidence=*part.evidence;const auto& finding=*part.measurement;
        if(part.role=="main")main_wait=&member(finding,"main_wait");
        for(std::size_t i=0;i<5;++i)add(work[i],evidence.states_ns[i]);
        add(unknown,evidence.unknown_ns);
        const auto& coverage=member(evidence.metadata,"coverage");add(requested,member(coverage,"requested_ns").integer());
        complete&=yes(member(coverage,"complete"));
        const auto& supply=member(finding,"frame_work_supply");
        const auto& frequency=member(evidence.metadata,"frequency_supply");
        const I running=evidence.states_ns[0];
        const bool has_supply=!member(supply,"compute_saved_ns").null();
        bool measured=running==0||(has_supply&&member(supply,"covered_running_ns").integer()==running);
        supply_complete&=measured&&observed_scheduler_scope(coverage);
        supply_allowed&=yes(member(finding,"frame_work_supply_allowed"));
        perfsage::FrameSupplyMeasurement numeric{};numeric.running=running;
        if(has_supply&&running>0) {
            numeric.covered=member(supply,"covered_running_ns").integer();
            numeric.compute=member(supply,"compute_saved_ns").integer();
            numeric.frequency=member(supply,"frequency_total_saved_ns").integer();
            numeric.limit=member(supply,"limit_saved_ns").integer();
            numeric.ramp=member(supply,"ramp_saved_ns").integer();
            add(sustained_low,member(frequency,"sustained_low_saved_ns").integer());
            add(sustained_running,member(frequency,"sustained_low_running_ns").integer());
            numeric.cluster=member(supply,"cluster_saved_ns").integer();
        }
        supply_parts.push_back(numeric);thread_ids.emplace_back(part.tid);
        measurements.emplace_back(Object{{"thread_id",part.tid},{"thread_role",part.role},
            {"start_ns",evidence.scope.start_ns},{"end_ns",evidence.scope.end_ns},
            {"ranges",member(evidence.metadata,"ranges")},{"states_ns",states(evidence.states_ns)},
            {"unknown_ns",evidence.unknown_ns},{"coverage",coverage},
            {"supply_measurement",supply},{"frequency_supply",frequency}});
        for(auto candidate:value_array(member(finding,"frame_work_measurements"))) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame analysis cancelled");
            const auto id=member(candidate,"mechanism").text();
            if(id.empty()||id=="unknown"||id=="cpu_supply"||id=="resource_frequency_cap"||id=="frequency_ramp_delay")continue;
            candidate["thread_id"]=part.tid;candidate["thread_role"]=part.role;
            candidate["source_id"]=member(scope.observation,"source_id");
            candidate["root_cause_scope"]="frame_thread";
            if(id=="function_load") {
                auto name=member(member(candidate,"function_detail"),"name").text();
                if(name.empty())name=member(candidate,"function").text();
                const auto key=perfsage::analysis::function_load_key(name);
                Array call_ids,call_refs;
                const auto count=std::min(evidence.calls.size/9,evidence.source_calls.size/2);
                for(std::size_t index=0;index<count;++index) {
                    if((index&4095u)==0u&&control.cancelled&&*control.cancelled)throw std::runtime_error("frame analysis cancelled");
                    const auto* call=evidence.calls.data+index*9;const I named=call[6];
                    if(named<0||std::size_t(named)>=evidence.names.size||call[7]!=1||!call[8]||
                        perfsage::analysis::function_load_key(evidence.names.data[std::size_t(named)])!=key)continue;
                    const I original=evidence.source_calls.data[index*2+1];call_ids.emplace_back(original);
                    call_refs.emplace_back(Object{{"source_id",member(scope.observation,"source_id")},
                        {"thread_id",part.tid},{"source_call_id",original},{"start_ns",call[0]},{"end_ns",call[1]}});
                }
                if(std::holds_alternative<Object>(candidate["function_detail"].data)) {
                    candidate["function_detail"]["source_call_ids"]=std::move(call_ids);
                    candidate["function_detail"]["source_call_refs"]=std::move(call_refs);
                }
            }
            const auto identity=Value(Array{Value(part.tid),Value(id),member(candidate,"signature_key"),member(candidate,"function")}).json();
            if(!identities.insert(identity).second)continue;
            candidates.push_back(std::move(candidate));
        }
    }
    const auto totals=perfsage::sum_frame_supply(supply_parts);
    const bool estimated=supply_complete&&totals.covered==totals.running;
    Value supply=Object{{"schema","frame-work-supply/1"},{"status",estimated?"estimated":"partial"},
        {"impact_basis","cumulative_cpu_work"},{"impact_is_additive",false},
        {"observed_running_ns",totals.running},{"covered_running_ns",totals.covered},
        {"coverage_ratio",totals.running?double(totals.covered)/double(totals.running):1.},
        {"known_saved_ns",totals.compute},{"impact_duration_ns",estimated?Value(totals.compute):Value()},
        {"compute_saved_ns",estimated?Value(totals.compute):Value()},
        {"frequency_total_saved_ns",estimated?Value(totals.frequency):Value()},
        {"limit_saved_ns",estimated?Value(totals.limit):Value()},
        {"ramp_saved_ns",estimated?Value(totals.ramp):Value()},
        {"unexplained_saved_ns",estimated?Value(totals.frequency-totals.limit-totals.ramp):Value()},
        {"sustained_low_saved_ns",estimated?Value(sustained_low):Value()},
        {"sustained_low_running_ns",estimated?Value(sustained_running):Value()},
        {"cluster_saved_ns",estimated?Value(totals.cluster):Value()},
        {"supply_ratio",estimated&&totals.running?Value(1.-double(totals.compute)/double(totals.running)):Value()},
        {"compute_scale_basis","heuristic_not_measured"},
        {"counterfactual_estimate_ns",Value()},{"wall_clock_benefit_ns",Value()},
        {"threshold_crossing_status","unavailable_without_frame_dependency_path"},
        {"participant_thread_ids",thread_ids},{"impact_threshold_ns",required}};
    Value coverage=Object{{"basis","participant_thread_work"},{"requested_ns",requested},
        {"known_ns",requested>=unknown?requested-unknown:I(0)},{"unknown_ns",unknown},{"complete",complete}};
    if(totals.compute>0)candidates.emplace_back(Object{{"mechanism","cpu_supply"},{"root_cause_id","cpu_supply"},
        {"status",estimated&&supply_allowed?"supported":"insufficient"},
        {"scheduler_state","running"},{"observed_ns",totals.running},
        {"impact_duration_ns",estimated?Value(totals.compute):Value()},{"candidate_impact_ns",totals.compute},
        {"supply_counterfactual",supply},{"thread_id",scope.tid},{"thread_role","frame"},
        {"root_cause_scope","frame_thread"},{"participant_thread_ids",thread_ids},
        {"impact_basis","cumulative_cpu_work"},{"impact_group","cpu_frequency_supply"},
        {"impact_is_additive",false},{"supply_output_rule","frame_work_impact_ranking"},
        {"signature_key",Array{Value("cpu_supply"),Value("frame_work")}},
        {"reason",estimated?"frame_work_supply_estimate":"frame_supply_participant_evidence_incomplete"}});
    I work_duration=unknown;for(const auto amount:work)add(work_duration,amount);
    work_duration=std::max(work_duration,scope.end_ns-scope.start_ns);
    std::array<I,5> selected{};I selected_count=0;
    if(perfsage_select_states(work.data(),work_duration,selected.data(),&selected_count))
        throw std::runtime_error("frame work scheduler-state selection failed");
    std::set<std::string> selected_states;
    static const char* state_names[]={"running","runnable","sleep","d","io"};
    for(I index=0;index<selected_count;++index)selected_states.insert(state_names[selected[std::size_t(index)]]);
    if(allow_work_observation&&selected_states.count("running")&&work[0]>=required) {
        I covered=0;bool valid=true;Array details;
        for(const auto& part:participants) {
            I amount=0;const auto& evidence=*part.evidence;
            valid&=measured_running_coverage(evidence,amount)==nullptr&&
                observed_scheduler_scope(evidence.metadata.at("coverage"))&&
                evidence.metadata.at("fact_family_status").at("function_calls").text()=="queried";
            add(covered,amount);
            details.emplace_back(Object{{"thread_id",part.tid},{"thread_role",part.role},
                {"ranges",member(evidence.metadata,"ranges")},{"observed_running_ns",evidence.states_ns[0]},
                {"covered_running_ns",amount},{"unexplained_running_ns",evidence.states_ns[0]-amount}});
        }
        if(valid&&sparse_running_eligible(work[0],covered)) {
            result.work_observation=sparse_running_observation(work[0],covered);
            result.work_observation["participants"]=std::move(details);
            result.work_observation["accounting"]="independent_thread_time";
            result.work_observation["impact_duration_ns"]=Value();
        }
    }
    const bool running_witness=std::any_of(candidates.begin(),candidates.end(),[&](const Value& row){
        return member(row,"scheduler_state").text()=="running"&&member(row,"status").text()=="supported"&&
            member(row,"impact_duration_ns").integer(member(row,"impact_ns").integer())>=required;
    });
    if(selected_states.count("running")&&!running_witness) {
        I count=0;std::array<I,5> fallback{};
        if(perfsage_running_fallback_states(work.data(),work_duration,fallback.data(),&count))
            throw std::runtime_error("frame work Running fallback selection failed");
        for(I index=0;index<count;++index)selected_states.insert(state_names[fallback[std::size_t(index)]]);
    }
    Array selected_rows;for(const auto& name:selected_states)selected_rows.emplace_back(name);
    // The same renderer can still be finishing a different frame. Match the
    // measured main wait to this frame's render work, independent of its cause.
    const auto internal_wait=[&](const Value& candidate) {
        const auto mechanism=member(candidate,"mechanism").text();
        if(mechanism!="sleep_dependency"&&mechanism!="synchronous_wait")return false;
        const auto& detail=member(candidate,"sleep_detail");
        const I blocker=member(detail,"blocker_thread_id").integer();
        if(!tids.count(blocker)||blocker==member(candidate,"thread_id").integer())return false;
        if(member(candidate,"thread_role").text()=="main") {
            for(const auto& part:participants)if(part.role=="render"&&part.tid==blocker)
                for(const auto& range:value_array(member(part.evidence->metadata,"ranges")))
                    if(member(*main_wait,"start_ns").integer()<member(range,"end_ns").integer()&&
                       member(range,"start_ns").integer()<member(*main_wait,"end_ns").integer())return true;
            return false;
        }
        if(mechanism!="sleep_dependency")return false;
        const auto& root=member(detail,"root_cause");
        if(member(root,"mechanism").text()!="function_load"||member(root,"status").text()!="supported")return false;
        auto name=member(root,"function").text();
        if(name.empty())name=member(member(root,"function_detail"),"name").text();
        if(name.empty())return false;
        const auto key=perfsage::analysis::function_load_key(name);
        return std::any_of(candidates.begin(),candidates.end(),[&](const Value& direct) {
            if(member(direct,"thread_id").integer()!=blocker||member(direct,"mechanism").text()!="function_load"||
                    member(direct,"status").text()!="supported"||member(direct,"impact_duration_ns").integer()<required)return false;
            auto work=member(direct,"function").text();
            if(work.empty())work=member(member(direct,"function_detail"),"name").text();
            return perfsage::analysis::function_load_key(work)==key;
        });
    };
    Array audited;
    for(auto& candidate:candidates) {
        const I amount=member(candidate,"impact_duration_ns").integer(member(candidate,"impact_ns").integer());
        const bool witnessed=member(candidate,"status").text()=="supported";
        const bool state_selected=member(candidate,"mechanism").text()=="cpu_supply"||
            yes(member(candidate,"supplementary"))||selected_states.count(member(candidate,"scheduler_state").text());
        const bool internal=internal_wait(candidate);
        const bool admitted=witnessed&&amount>=required&&!internal;
        candidate["state_selected"]=state_selected;
        candidate["impact_threshold_ns"]=required;
        candidate["impact_admission"]=internal?"internal_frame_dependency":admitted?"frame_work_threshold":witnessed?"below_frame_threshold":"insufficient_witness";
        candidate["decision_scope"]="frame";candidate["frame_scope_identity"]=make_scope_identity(scope);
        candidate["status"]=admitted?"supported":"insufficient";
        if(internal)candidate["reason"]=member(candidate,"thread_role").text()=="main"?
            "main_wait_overlaps_same_frame_render_work":"same_frame_function_already_measured_on_participant";
        else if(witnessed&&!admitted)candidate["reason"]="measured_impact_below_frame_threshold";
        Value receipt=Object{{"id",receipt_identity(scope,candidate)},{"mechanism",member(candidate,"mechanism")},{"status",member(candidate,"status")},
            {"thread_id",member(candidate,"thread_id")},{"scope",make_scope_identity(scope)},
            {"coverage",coverage},{"signature_key",member(candidate,"signature_key")},
            {"checked_fact_families",Array{Value("frame_participant_measurements")}},
            {"budget",Object{{"status","shared_frame_investigation_budget"}}},{"gaps",Array{}}};
        audited.push_back(candidate);result.receipts.push_back(std::move(receipt));
        if(admitted)result.decisions.push_back(candidate);
    }
    std::stable_sort(result.decisions.begin(),result.decisions.end(),[](const Value& a,const Value& b){
        return member(a,"impact_duration_ns").integer(member(a,"impact_ns").integer())>
            member(b,"impact_duration_ns").integer(member(b,"impact_ns").integer());
    });
    if(result.decisions.empty()) {
        const auto dominant=std::max_element(work.begin(),work.end())-work.begin();
        static const char* names[]={"running","runnable","sleep","d","io"};
        result.decisions.emplace_back(Object{{"mechanism","unknown"},{"root_cause_id","unknown"},
            {"status","insufficient"},{"scheduler_state",names[dominant]},
            {"thread_id",scope.tid},{"thread_role","frame"},{"root_cause_scope","frame_thread"},
            {"observed_ns",work[dominant]},{"unknown_ns",unknown},{"impact_duration_ns",Value()},
            {"candidate_impact_ns",I(0)},{"impact_threshold_ns",required},
            {"reason_code","frame_work_has_no_admitted_mechanism"},
            {"reason",std::string("现有证据未通过整帧统一根因准入；影响门槛 ")+std::to_string(double(required)/1e6)+" ms；已保留参与线程计量与候选审计"},{"decision_scope","frame"},
            {"supply_counterfactual",supply},{"participant_thread_ids",thread_ids}});
        result.receipts.emplace_back(Object{{"id",receipt_identity(scope,result.decisions.back())},
            {"mechanism","unknown"},{"thread_id",scope.tid},
            {"status","insufficient"},{"scope",make_scope_identity(scope)},{"coverage",coverage},
            {"checked_fact_families",Array{Value("frame_participant_measurements")}},
            {"budget",Object{{"status","shared_frame_investigation_budget"}}},
            {"gaps",Array{Value("no_frame_mechanism_reached_admission")}}});
    }
    result.metadata=Object{{"schema","frame-work-analysis/1"},{"decision_scope","frame"},
        {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},{"frame_duration_ns",scope.end_ns-scope.start_ns},
        {"impact_threshold_ns",required},{"work_states_ns",states(work)},{"unknown_ns",unknown},
        {"work_coverage",coverage},{"selected_states",std::move(selected_rows)},{"participants",std::move(measurements)},
        {"supply",std::move(supply)},{"candidate_audit",std::move(audited)},
        {"wall_clock_benefit_ns",Value()}};
    return result;
}
}
