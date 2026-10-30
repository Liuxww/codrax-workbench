#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Shared clone boundary: omit retired page and UNIT-local render attachments before allocating
// their Value/string trees during a global reduction. No parsing or decisions.
Value copy_without_unit_render_metadata(const Value&);
// Completed host ledger from this SAME reduction implementation, after H02.
// This is not saved JSON and does not authorize a new global UIRT projection.
Value reduce_receipts(const Value&,const Value&,const ControlView&,
    EvidenceMemoryReservation* completed_reservation);
}
