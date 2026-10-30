#pragma once
#include "analysis_unit_contract.h"
#include "unit_finding_rows.h"

namespace perfsage::unit {
// Reads only admitted native diagnoses and already bounded evidence. Does not
// query facts, expand budgets, decide roots, or mutate any established field.
void project_optimization_advice(Value& findings,const ControlView&);
void project_optimization_advice(Value& findings,const ControlView&,const Value& sources);
void project_optimization_advice(FindingRowEditor& findings,const ControlView&,const Value& sources);
// Non-causal, non-additive opportunity grouping; never creates physical edges
// between observations, applications, Trace sources or software versions.
Value optimization_portfolio(const Value& analysis,const ControlView&);
Value optimization_portfolio(const Value& analysis,const ControlView&,const FindingRowReader& findings);
}
