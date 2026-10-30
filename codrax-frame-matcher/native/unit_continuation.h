#pragma once

#include "analysis_dependencies.h"

namespace perfsage::unit {
// Frozen integration port; implementation belongs to parallel task 3.
// It is a native call, never a callback into Python or an alternative root rule.
struct DependencyExecutionResult {
    analysis::DependencyResult result;
    facts::Value continuation=facts::Value::object();
};

// query_identity binds the original source snapshot, observation and exact
// disjoint ranges. execution is resolved_policy._native_execution. Only this
// adapter applies persisted node consumption and idempotent continuation grants.
DependencyExecutionResult execute_dependency_investigation(
    analysis::DependencySource&,const analysis::DependencyRequest&,
    const analysis::DependencyBudget&,analysis::PreparedDependencyFrame,
    const analysis::DependencyFrameBuilder&,const facts::Value& query_identity,
    const facts::Value& execution,facts::Value& budget_state);
}
