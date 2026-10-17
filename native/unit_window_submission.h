#pragma once
#include "analysis_unit_contract.h"
#include <memory>

namespace perfsage::unit {
// Borrow immutable facts for one source. Only compact rendering indexes are
// owned here; repeated windows never rescan the whole Trace or copy functions.
class WindowSubmissionIndex {
public:
    explicit WindowSubmissionIndex(const facts::Store&,const ControlView&);
    Value project(const Value& application_frames,I start_ns,I end_ns,const ControlView&) const;
private:
    struct Data;
    std::shared_ptr<const Data> data_;
};
}
