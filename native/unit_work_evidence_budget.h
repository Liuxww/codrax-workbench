#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// Same projection implementation; the original two-argument API delegates here.
Value project_work_evidence(const WorkEvidenceView&,const ControlView&,
    EvidenceMemoryReservation* own_reservation);
// Trusted host-only accounting from the SAME reduction implementation. The
// four-argument production API keeps its existing signature and delegates here.
// This narrow shared header belongs to A01; no saved JSON is an allocation grant.
Value reduce_work_evidence(const std::vector<WorkEvidenceSummaryRef>&,
    const Value& frozen_population_ref,const ControlView&,
    const EvidenceMemoryReservation& prior_reservation,
    EvidenceMemoryReservation* own_reservation);
// A01-only clone boundary: omit UNIT-local render attachments before allocating
// their Value/string trees during a global reduction. No parsing or decisions.
Value copy_without_unit_render_metadata(const Value&);
// Completed host ledger from this SAME reduction implementation, after H02.
// This is not saved JSON and does not authorize a new global UIRT projection.
Value reduce_receipts(const Value&,const Value&,const ControlView&,
    EvidenceMemoryReservation* completed_reservation);
}
