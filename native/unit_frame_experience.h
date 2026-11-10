#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Reuse the established event recognizer for factual summary context only.
std::string summary_event_kind(const std::string& name);
// Same-source input/window context, separate from cause or presentation proof.
// The borrowed immutable Store outlives this per-source index and all queries.
class FrameExperienceIndex {
public:
    FrameExperienceIndex(const facts::Store&,const ControlView&);
    Value classify(const Value& selected_frames,I start_ns,I end_ns,const ControlView&) const;
private:
    struct Data;
    std::shared_ptr<const Data> data_;
};
}
