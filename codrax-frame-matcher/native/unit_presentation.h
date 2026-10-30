#pragma once
#include "analysis_unit_contract.h"
#include <map>
#include <mutex>
#include <tuple>
#include <vector>

namespace perfsage::unit {
// Borrow compact, clock-normalized exporter facts. FrameTimeline labels select
// evidence; they never replace the common mechanism/root decisions.
class FramePresentationIndex {
public:
    FramePresentationIndex(const facts::Store&,const ControlView&);
    Value validate(I pid,I surface_token,I start_ns,I end_ns,const ControlView&) const;
    // Read-only window projection of already imported FrameTimeline rows. The
    // source qualifies the row identity so tokens never collide across sources;
    // no presentation association or deadline is claimed here.
    Value window_facts(I start_ns,I end_ns,const std::string& source,std::size_t limit,
        const ControlView&) const;
private:
    struct WindowIndex;
    // Lazily built once per source when a diagnose ledger first asks for a
    // window; start-sorted with a max-end tree so long spans starting before the
    // window are not missed and out-of-window rows are not rescanned.
    std::shared_ptr<const WindowIndex> window_index(const ControlView&) const;
    const facts::Store* store_;
    facts::MetadataRows rows_;
    std::map<std::pair<I,I>,std::vector<std::size_t>> surfaces_;
    std::map<I,std::vector<std::size_t>> displays_;
    std::map<std::tuple<I,I,I,std::string>,std::vector<std::size_t>> expected_;
    mutable std::mutex window_mutex_;
    mutable std::shared_ptr<const WindowIndex> window_cache_;
};
}
