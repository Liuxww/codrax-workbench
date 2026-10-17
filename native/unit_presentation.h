#pragma once
#include "analysis_unit_contract.h"
#include <map>
#include <tuple>

namespace perfsage::unit {
// Borrow compact, clock-normalized exporter facts. FrameTimeline labels select
// evidence; they never replace the common mechanism/root decisions.
class FramePresentationIndex {
public:
    FramePresentationIndex(const facts::Store&,const ControlView&);
    Value validate(I pid,I surface_token,I start_ns,I end_ns,const ControlView&) const;
private:
    const facts::Store* store_;
    facts::MetadataRows rows_;
    std::map<std::pair<I,I>,std::vector<std::size_t>> surfaces_;
    std::map<I,std::vector<std::size_t>> displays_;
    std::map<std::tuple<I,I,I,std::string>,std::vector<std::size_t>> expected_;
};
}
