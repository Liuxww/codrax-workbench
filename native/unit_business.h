#pragma once
#include "analysis_unit_contract.h"
#include "unit_finding_rows.h"
#include <stdexcept>

namespace perfsage::unit {
// Runtime consumers declare products; legacy/direct callers retain complete
// output. This controls advice production, never evidence/root decisions.
inline bool optimization_output_requested(const Value& request){
    const auto& value=request.at("output_profile");if(value.null())return true;
    const auto* profile=std::get_if<std::string>(&value.data);
    if(!profile||(*profile!="report"&&*profile!="complete"))
        throw std::invalid_argument("invalid native output profile");
    return *profile=="complete";
}
// Original metric eligibility and ledgers, computed from the complete ordered
// population. The reducer calls the same implementation after combining units.
Value metric_comparison_contract(const Value& metrics,const Value& context,bool has_baseline);
Value metric_ledgers(const Value& metrics,const Value& contract,const Value& findings);
Value metric_ledgers(const Value& metrics,const Value& contract,const FindingRowReader& findings);
Value model_population(const Value& sources,const Value& metrics);
// Capture-group/case/execution identity, independent of individual Trace files.
// Incomplete business identity conservatively falls back to source identity.
std::string physical_execution_identity(const Value& source_descriptor,const Value& scope);
void project_external_tool_summary(Value& analysis,const Value& configuration);
void project_business_result(Value& analysis,const Value& manifest);
void project_business_result(Value& analysis,const Value& manifest,const FindingRowReader& findings);
// Completed report results own their conclusions and display evidence. Drop
// calculation-only context only after all native explanation producers finish.
void compact_completed_frame_results(Value&,const ControlView&);
Value summarize_completed_population(const Value&,const Value&,const ControlView&,EvidenceMemoryReservation* completed=nullptr);
void complete_single_cohort_report(Value&,const Value& manifest,const ControlView&);
Value completed_comparison_facts(const Value&);
// Consume already measured bounded frame facts; report publication never
// reruns Python cause decisions. Invoke again over the complete reduced cohort.
void project_native_frame_explanations(Value& analysis,const Value& manifest,const ControlView&);
void prepare_frame_explanations(const Value& manifest,const ControlView&,std::string_view workspace,FindingRowEditor&);
void finish_frame_explanations(Value& analysis,const Value& manifest,const ControlView&,std::string_view workspace,FindingRowEditor&,bool optimization_advice);
void project_native_frame_explanations(Value& analysis,const Value& manifest,const ControlView&,
    std::string_view workspace,bool optimization_advice=true);
void project_native_frame_explanations(Value& analysis,const Value& manifest,const ControlView&,
    std::string_view workspace,FindingRowEditor& findings,bool optimization_advice=true);
}
