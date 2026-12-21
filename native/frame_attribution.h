#pragma once
#include "unit_investigation.h"
#include "cpu_frequency_domains.h"
#include "unit_constraint_facts.h"

namespace perfsage::unit {
// Additive frame wall time. Never used to select or re-open an investigation.
Value frame_attribution(const SourceEntry&,const ScopeDescriptor&,const ScopeEvidence&,
    const ComparisonFrameWork&,const Value& finding,const analysis::CpuFrequencyDomains*,
    const ControlView&,const ConstraintFactsSource*,bool allow_work_observation);
Value attribution_difference(const Value& target,const Value& baseline);
}
