#pragma once
#include "unit_startup_observations.h"

namespace perfsage::unit {
// Additive process evidence, after original startup decisions. No scope/root or
// legacy measurement changes. Source leases own every borrowed index entry.
StartupEvidenceOutput append_harmony_startup_process(const SourceSet&, Value& calculations,
    const EvidenceMemoryReservation& completed, const ControlView&);
Value harmony_operation_startup_state(const facts::Store&, I main_tid, I start, I end, const ControlView&,
    bool frame_prefix=false);
}
