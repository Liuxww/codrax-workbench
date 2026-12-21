#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Immutable CPU occupancy index, created only when a queried thread has
// recorded scheduler snapshots. It borrows source rows for one generation.
class ConstraintFactsSource {
public:
    struct Running {const facts::State* state;I tid;};
    ConstraintFactsSource(const facts::Store&,const ControlView&);
    Value query(I tid,const std::vector<ThreadRange>&,I frame_start_ns,const Value& frequency_supply,const ControlView&,
                bool frame_cards_only=false) const;
    const std::vector<I>& scheduler_idle_cpus() const {return idle_cpus_;}
    const std::vector<Running>& running_on(I cpu) const;
    const std::vector<facts::MetadataRow>& scheduler_idle_on(I cpu) const;
    Value bracketed_cpu_mask(I tid,I start,I end) const;
private:
    const facts::Store* store_;
    std::vector<I> idle_cpus_;
    std::map<I,std::vector<Running>> running_;
    std::map<std::pair<I,int>,std::vector<facts::MetadataRow>> idle_;
};
}
