#pragma once
#include "fact_store.h"

namespace perfsage::unit::grouping {
// Canonical business identities shared by discovery, validation and reporting.
std::string canonical_name(const std::string&);
std::string canonical_caller(const std::string&);
std::string canonical_thread(const std::string&);
facts::Value concrete_signature(const facts::Value& hypothesis);
std::string display_title(const facts::Value& hypothesis);
void project_cause_display(facts::Value& cause);
// Saved display metadata only. No verdict, ordering, impact or Trace mutation.
void project_conclusion_display(facts::Value& finding);

// Global linear fold over final findings. Never replaces per-frame decisions
// or original root-cause order; formal validation is a separate projection.
void project_business_groups(facts::Value& analysis,const facts::Value& config);
// Same cause builder, explicit saved window membership/count domain only.
std::string window_scope_identity(const facts::Value& saved_scope_identity);
void project_window_categories(facts::Value& analysis);
// Read-only comparison of saved admitted causes; reuses the category builder.
facts::Value project_version_categories(const facts::Value& request);
}
