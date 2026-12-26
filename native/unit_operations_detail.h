#pragma once

#include "unit_operations.h"

namespace perfsage::unit::operation_analysis {
struct OperationRecord {
    std::size_t source_index=0;
    std::string source_id,side,identity;
    V scope=V::object();
    std::optional<std::int64_t> start_ns,end_ns;
    std::string status;
    // Only uncertain producers need an override. Business identity remains unchanged.
    std::map<std::pair<std::uint8_t,I>,V> frame_owners{};
    std::string match_identity{};
    // Only multi-producer operations need an explicit display preference.
    struct Primary {I tid;const char* basis;};
    std::map<std::uint8_t,Primary> primary{};
    // Comparison-only suffix equivalence never becomes a local window observation.
    std::map<std::pair<std::uint8_t,I>,std::string> matching_aliases{};
};
struct OperationBindings {
    // Uncatalogued containing frames have no directory index or threshold sample.
    std::map<std::size_t,std::size_t> radar_scope_operations;
    std::map<std::size_t,std::string> radar_scope_reasons;
    std::map<std::size_t,std::string> frame_reasons;
    std::string operation_key(std::size_t frame) const {
        const auto found=frame_operation_keys.find(frame);
        return found==frame_operation_keys.end()?std::string{}:operations.at(found->second).identity;
    }
    std::string match_key(std::size_t frame) const {
        const auto found=frame_operation_keys.find(frame);
        return found==frame_operation_keys.end()?std::string{}:operations.at(found->second).match_identity;
    }
    std::string alignment_reason(std::size_t frame) const {
        const auto found=frame_reasons.find(frame);
        return found==frame_reasons.end()?(frame_operation_keys.count(frame)?"matched":std::string{}):found->second;
    }
    std::vector<OperationRecord> operations;
    // Borrow operation identity by index; never copy its business JSON per frame.
    std::map<std::size_t,std::size_t> frame_operation_keys;
};

OperationBindings bind_jank_operations(const SourceSet&,const ScopePlan&,
    const V& comparison_input,const ControlView&,bool bind_frames=true,
    const std::vector<std::size_t>* frame_subset=nullptr,
    const std::vector<FrameThresholdSample>* threshold_samples=nullptr);
V operation_threshold_counts(const SourceSet&,const ScopePlan&,const V& input,
    const V& detection,const ControlView&,std::optional<OperationBindings>* single_version_bindings);
V resolve_scenario_operations(const SourceSet&,V& input,const ControlView&);
V operation_startup_states(const SourceSet&,const ScopePlan&,const OperationBindings&,const ControlView&);
V compare_operation_startup_states(const V&,const ControlView&);
V operation_frame_profiles(const SourceSet&,const ScopePlan&,const OperationBindings&,
    const std::map<std::size_t,V>&,const ControlView&);
V screen_operation_profiles(const V&,const ControlView&);
struct MarkerDifference {
    I common=0,total=0,target_rate=0,baseline_rate=0;
    std::string marker;
    bool significant() const {
        return std::abs(target_rate-baseline_rate)>=400 || (total&&common<0.65*total);
    }
};
MarkerDifference compare_marker_rates(const std::map<std::string,std::pair<I,I>>&);
void apply_frame_detail_demand(ScopePlan&,const SourceSet&,const V& comparison_input,const ControlView&);

struct PopulationPlans {
    V discovery=V::object();
    V representatives=V::object();
    V deep_investigation=V::object();
    std::vector<ScopeRequest> evidence_requests;
};
PopulationPlans build_population_plans(const SourceSet&,const ScopePlan&,const EvidenceSet&,
    const ComparisonPlan&,const V& comparison_input,const V& validation_policy,const ControlView&);

std::string operation_identity(const V& scope,const std::string& side,bool for_matching=false);
std::string startup_identity(const V& observation);
std::vector<std::size_t> matching_baseline_scopes(const ScopePlan&,std::size_t,
    const V& comparison_input,const std::vector<std::string>* operation_keys=nullptr);
V scope_measurement(const EvidenceSet&,std::size_t);
}
