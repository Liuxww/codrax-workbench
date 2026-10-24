#pragma once
#include "analysis_unit_contract.h"
#include <memory>

namespace perfsage::unit {
// Optional, evidence-only metadata. Invoke AFTER existing U02 has reserved its
// completed allocations. Never reconstruct the prior from saved receipt JSON.
struct StartupEvidenceOutput {
    EvidenceMemoryReservation reservation;
    Value summary;
};
StartupEvidenceOutput append_startup_observations(const SourceSet&,
    Value& startup_calculations,const EvidenceMemoryReservation& completed,
    const ControlView&);
// Copy only new, prepaid metadata into the existing receipt rows. No replay,
// source query, original observation mutation or whole-calculation clone.
void mirror_startup_observations(const Value& startup_calculations,
    Value& receipt_calculations,const ControlView&);
// Used at the existing global clone sites BEFORE optional new nodes can be
// copied. Old keys/rows are preserved, including normal population metadata.
Value legacy_startup_calculations(const Value&);
Value legacy_startup_receipt(const Value&);
enum class StartupEvidenceProof {unverified,source_disjoint_units_verified};
// Host-only borrowed read view. All references are first-seen unique units
// owned by immutable resolved_value, never accepted/stripped clones. The table
// and its owning collector live until the reduction returns.
struct StartupEvidenceUnits {
    const void* first=nullptr;
    std::size_t count=0;
    const Value* (*reference)(const void*)=nullptr;
    const void* (*next)(const void*)=nullptr;
    bool complete=true;
    bool recorded=true;
    // File-backed reductions load one verified snapshot at a time. The table
    // still owns only pointers into the reducer's stable identity array.
    const void* loader_context=nullptr;
    std::shared_ptr<const Value> (*load)(const void*,const Value*)=nullptr;
};
// Host-only proof; never reconstructed from request/receipt JSON. The existing
// composer must deduct this allocation from the SAME 8MiB typed live envelope
// before allowing the table, and carry reservation() through later consumers.
enum class StartupEvidenceHostBudgetProof {unavailable,complete_prior_verified};
class StartupEvidenceUnitCollector {
    struct Table;
    std::unique_ptr<Table> table_;
    EvidenceMemoryReservation reservation_;
    bool recorded_=false,limited_=false,attempted_=false;
public:
    StartupEvidenceUnitCollector();
    ~StartupEvidenceUnitCollector();
    StartupEvidenceUnitCollector(const StartupEvidenceUnitCollector&)=delete;
    StartupEvidenceUnitCollector& operator=(const StartupEvidenceUnitCollector&)=delete;
    // Called ONLY in the existing reducer seen-first branch. prior is a real
    // host reservation, not bytes claimed by optional documents.
    void capture(const Value& reference,const EvidenceMemoryReservation& prior,
        const ControlView&,StartupEvidenceHostBudgetProof,const Value* retained=nullptr);
    const EvidenceMemoryReservation& reservation()const noexcept;
    StartupEvidenceUnits view()const noexcept;
};
StartupEvidenceOutput merge_startup_observations(const StartupEvidenceUnits& verified_units,
    Value& global_calculations,const EvidenceMemoryReservation& completed,
    const ControlView&,StartupEvidenceProof);
}
