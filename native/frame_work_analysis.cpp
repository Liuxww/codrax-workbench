#include "observed_scheduler.h"
#include "frame_work_analysis.h"
#include "analysis_core.h"
#include "function_load_identity.h"
#include "unit_conclusion_impact.h"
#include "unit_scope_identity.h"
#include "value_array.h"
#include <algorithm>
#include <array>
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
FrameWorkAnalysis analyze_frame_work(const ScopeDescriptor& scope,
        const std::vector<FrameWorkParticipant>& participants,const ControlView& control) {
    if(participants.empty())throw std::invalid_argument("frame analysis has no participants");
    FrameWorkAnalysis result;const I required=scoped_impact_threshold(scope);
    std::array<I,5> work{};I unknown=0,requested=0;bool complete=true,supply_complete=true,supply_allowed=true;
    std::set<I> tids;std::set<std::string> identities;Array measurements,thread_ids,candidates;
    std::vector<perfsage::FrameSupplyMeasurement> supply_parts;
    for(const auto& part:participants) {
        if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame analysis cancelled");
        if(part.tid<=0||!tids.insert(part.tid).second||!part.evidence||!part.measurement)
            throw std::invalid_argument("frame participant must have unique thread identity and measured evidence");
        const auto& evidence=*part.evidence;const auto& finding=*part.measurement;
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
    Array audited;
    for(auto& candidate:candidates) {
        const I amount=member(candidate,"impact_duration_ns").integer(member(candidate,"impact_ns").integer());
        const bool witnessed=member(candidate,"status").text()=="supported";
        const bool state_selected=member(candidate,"mechanism").text()=="cpu_supply"||
            yes(member(candidate,"supplementary"))||selected_states.count(member(candidate,"scheduler_state").text());
        const bool admitted=witnessed&&state_selected&&amount>=required;
        candidate["state_selected"]=state_selected;
        candidate["impact_threshold_ns"]=required;
        candidate["impact_admission"]=admitted?"frame_work_threshold":!state_selected?"frame_state_not_selected":witnessed?"below_frame_threshold":"insufficient_witness";
        candidate["decision_scope"]="frame";candidate["frame_scope_identity"]=make_scope_identity(scope);
        candidate["status"]=admitted?"supported":"insufficient";
        if(witnessed&&!admitted)candidate["reason"]="measured_impact_below_frame_threshold";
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
