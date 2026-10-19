#pragma once
#include "analysis_unit_contract.h"
#include <string_view>

namespace perfsage::unit {
// A single source-call lookup capability. Borrowed composer context and
// returned Function stay immutable/alive until this synchronous call finishes;
// no Store, source services, parser, range search or mutable index is exposed.
struct CrossFrameRawCallLookup {
  const void *context = nullptr;
  const facts::Function *(*find)(const void *, std::size_t, I, I) = nullptr;
};
// Formal producer: existing frozen optimization-evidence context, three narrow
// optional attestation arrays, verified through OptimizationEvidence admission.
// Source/clock/execution/call/operation identities always come from native
// facts.
Value discover_cross_frame_opportunities(
    const WorkEvidenceView &,
    const EvidenceMemoryReservation &prior_reservation,
    const Value &source_descriptors, const CrossFrameRawCallLookup &,
    const ControlView &, EvidenceMemoryReservation *own_reservation = nullptr);
// Small saved-summary composition; conflicts are rejected, unavailable/omitted
// units remain explicit. Never joins time across sources or reruns detectors.
Value reduce_cross_frame_opportunities(
    const Value &verified_unit_receipts, const Value &frozen_population_ref,
    const ControlView &,
    const EvidenceMemoryReservation &prior_reservation = {},
    EvidenceMemoryReservation *own_reservation = nullptr);
} // namespace perfsage::unit
