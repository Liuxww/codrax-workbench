// PREPARED_NOT_RUN: link with the freshly combined production objects only.
#include "analysis_unit_contract.h"
#include "unit_startup_observations.h"
// Compile the ACTUAL combined TU; link all candidate objects EXCEPT its separate
// unit_population object. The host helper has intentionally private linkage.
#include "unit_population.cpp"
#include <cassert>
#include <iostream>
using namespace perfsage::unit;
int main() {
    const ControlView control{};
    std::vector<WorkEvidenceSummaryRef> original_refs;original_refs.reserve(8192);
    for(const auto units:{std::size_t(1),std::size_t(4000),std::size_t(8192)}) {
        EvidenceMemoryReservation prior;
        const bool granted=operation_analysis::startup_capture_host_prior(units,
            original_refs.capacity(),{216*1024,160*1024},prior);
        std::cout<<"units="<<units<<" sizeof(Value)="<<sizeof(Value)
            <<" sizeof(WorkRef)="<<sizeof(WorkEvidenceSummaryRef)<<" granted="<<granted
            <<" prior="<<prior.derived_bytes<<','<<prior.string_bytes<<'\n';
        if(granted) {
            const Value reference=Value::Object{{"receipt",Value::Object{
                {"unit_identity","startup-host-probe"},{"payload",Value::Object{
                {"startup_calculations",Value::Object{{"startup_evidence_summary",Value::Object{
                    {"schema","startup-evidence-summary/1"}}}}}}}}}};
            StartupEvidenceUnitCollector collector;
            collector.capture(reference,prior,control,
                StartupEvidenceHostBudgetProof::complete_prior_verified);
            const auto own=collector.reservation();
            // The collector itself checks true sizeof(Table)+owner+allocator
            // before allocation. No fabricated fixed64KiB ownership grant.
            assert(own.string_bytes==0);
            assert(own.derived_bytes<=8*1024*1024-prior.derived_bytes);
            assert(collector.view().count==(own.derived_bytes?1u:0u));
            std::cout<<" actual_table_own="<<own.derived_bytes<<'\n';
        }
    }
    // Legacy absence must never allocate a table or mint an audit field.
    EvidenceMemoryReservation prior;
    assert(operation_analysis::startup_capture_host_prior(1,original_refs.capacity(),{},prior));
    StartupEvidenceUnitCollector legacy;
    legacy.capture(Value::Object{},prior,control,StartupEvidenceHostBudgetProof::complete_prior_verified);
    assert(legacy.reservation().derived_bytes==0&&!legacy.view().recorded);
    return 0;
}
