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
struct OperationBindings {
    std::map<std::size_t,std::string> frame_reasons;
    std::string operation_key(std::size_t frame) const {
        const auto found=frame_operation_keys.find(frame);
        return found==frame_operation_keys.end()?std::string{}:operations.at(found->second).identity;
    }
    std::string alignment_reason(std::size_t frame) const {
        const auto found=frame_reasons.find(frame);
        return found==frame_reasons.end()?(frame_operation_keys.count(frame)?"matched":std::string{}):found->second;
    }
    std::vector<OperationRecord> operations;
    // Borrow operation identity by index; never copy its business JSON per frame.
    std::map<std::size_t,std::size_t> frame_operation_keys;
    std::map<std::size_t,std::vector<std::size_t>> overlapping_operations;

    template<class Visit> void visit_frame_operations(std::size_t frame, Visit visit) const {
        const auto primary=frame_operation_keys.find(frame);
        if(primary!=frame_operation_keys.end())visit(operations.at(primary->second));
        const auto overlap=overlapping_operations.find(frame);
        if(overlap!=overlapping_operations.end())for(const auto index:overlap->second)
            visit(operations.at(index));
    }
};

OperationBindings bind_jank_operations(const SourceSet&,const ScopePlan&,
    const V& comparison_input,const ControlView&,bool bind_frames=true);
V operation_startup_states(const SourceSet&,const ScopePlan&,const V&,const ControlView&);
V compare_operation_startup_states(const V&,const ControlView&);
void apply_frame_detail_demand(ScopePlan&,const SourceSet&,const V& comparison_input,const ControlView&);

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
