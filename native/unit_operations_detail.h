#pragma once

#include "unit_operations.h"

namespace perfsage::unit::operation_analysis {
struct OperationRecord {
    std::size_t source_index=0;
    std::string source_id,side,identity;
    V scope=V::object();
    std::optional<std::int64_t> start_ns,end_ns;
    std::string status;
};
struct OperationInventory {
    V document=V::object();
    std::vector<OperationRecord> operations;
    std::vector<std::string> frame_operation_keys;
};

OperationInventory build_operation_inventory(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    const V& comparison_input,const ControlView&,bool bindings_only=false);
void apply_operation_detail_demand(ScopePlan&,const SourceSet&,const V& comparison_input,const ControlView&);
inline OperationInventory build_operation_inventory(const SourceSet& sources,const ScopePlan& plan,
        const V& comparison_input,const ControlView& control) {
    const EvidenceSet empty_evidence;
    return build_operation_inventory(sources,plan,empty_evidence,comparison_input,control);
}

struct PopulationPlans {
    V discovery=V::object();
    V representatives=V::object();
    V deep_investigation=V::object();
    std::vector<ScopeRequest> evidence_requests;
};
PopulationPlans build_population_plans(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    const ComparisonPlan&,const V& comparison_input,const V& validation_policy,const ControlView&);

std::string operation_identity(const V& scope,const std::string& side);
std::string startup_identity(const V& observation);
std::vector<std::size_t> matching_baseline_scopes(const ScopePlan&,std::size_t,
    const V& comparison_input,const std::vector<std::string>* operation_keys=nullptr);
V scope_measurement(const EvidenceSet&,std::size_t);
}
