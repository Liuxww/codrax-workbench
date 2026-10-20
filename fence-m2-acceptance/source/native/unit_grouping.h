#pragma once
#include "fact_store.h"

namespace perfsage::unit::grouping {
// Canonical business identities shared by discovery, validation and reporting.
std::string canonical_name(const std::string&);
std::string canonical_caller(const std::string&);
std::string canonical_thread(const std::string&);
facts::Value concrete_signature(const facts::Value& hypothesis);

// Global linear fold over final findings. Never replaces per-frame decisions
// or original root-cause order; formal validation is a separate projection.
void project_business_groups(facts::Value& analysis,const facts::Value& config);
}
