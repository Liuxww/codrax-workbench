#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
std::string normalize_anomaly_name(const std::string&);
Value collect_fragment_candidates(const SourceSet&,const Value& range_input,
    const Value& range_policy,const ControlView&);
Value plan_fragment_catalogues(const Value& request,const ControlView&);
Value normal_control_observations(const SourceEntry&,const Value& metrics,
    std::int64_t maximum,const ControlView&);
// Budgeted unlabelled observations are separate from the full fact inventory.
// External metrics remain authoritative and exclude only their own sources.
void plan_unlabelled_scopes(ScopePlan&,const SourceSet&,const Value& range_input,
    const Value& range_policy,const ControlView&);
}
