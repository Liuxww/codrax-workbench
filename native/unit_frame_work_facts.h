#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Summary-only context also applies to shallow/unknown frames without work facts.
Value frame_summary_context(const facts::Store&,const ScopeDescriptor&,const ControlView&);
// Bounded raw facts for the shared frame explanation projection. No root-cause
// choice, source-wide serialization, or independent scheduler measurement.
Value frame_work_facts(const facts::Store&,const ScopeDescriptor&,
    const ScopeEvidence&,const ControlView&,bool compact_frequencies=false);
}
