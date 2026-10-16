#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Original metric eligibility and ledgers, computed from the complete ordered
// population. The reducer calls the same implementation after combining units.
Value metric_comparison_contract(const Value& metrics,const Value& context,bool has_baseline);
Value metric_ledgers(const Value& metrics,const Value& contract,const Value& findings);
Value model_population(const Value& sources,const Value& metrics);
void project_external_tool_summary(Value& analysis,const Value& configuration);
void project_business_result(Value& analysis,const Value& manifest);
}
