#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Only an explicit pair request reserves this fixed status envelope and bounded
// pair-identity validation scratch before the existing M03/U02 reservations.
EvidenceMemoryReservation history_difference_header_reservation(const Value& summary_input);
// A04 H02: borrowed immutable summaries and the already computed H01 detail.
// The host supplies actual prepaid M02/M03/U02 memory, never saved JSON claims.
// prior includes the host-prepaid header plus actual completed M02/M03/U02.
// reservation receives additional comparison evidence only. Exhaustion keeps a
// prepaid capacity_limited receipt; only missing comparison_pairs returns null.
Value frozen_history_differences(const Value& summary_input,const Value& population_detail,
    const EvidenceMemoryReservation& prior,EvidenceMemoryReservation& reservation,
    const ControlView&);
}
