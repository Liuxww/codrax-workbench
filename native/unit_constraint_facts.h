#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Immutable CPU occupancy index, created only when a queried thread has
// recorded scheduler snapshots. It borrows source rows for one generation.
class ConstraintFactsSource {
public:
    ConstraintFactsSource(const facts::Store&,const ControlView&);
    Value query(I tid,const std::vector<ThreadRange>&,const Value& ranked_topology,const ControlView&) const;
private:
    struct Running {const facts::State* state;I tid;};
    const facts::Store* store_;
    std::map<I,std::vector<Running>> running_;
    std::map<std::pair<I,int>,std::vector<facts::MetadataRow>> idle_;
};
}
