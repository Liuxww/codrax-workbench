#pragma once
#include "fact_store.h"
#include "frame_engine.h"
#include "public_mechanisms.h"
#include <array>
#include <cstdint>
#include <map>
#include <utility>
#include <vector>

namespace perfsage::analysis {
// Bounded resource summaries for the frozen task-2 handoff. Values carry
// per-field coverage; unavailable measurements remain null rather than zero.
facts::Value resource_measurements(const facts::Store&,std::int64_t thread_id,
    const std::vector<std::pair<std::int64_t,std::int64_t>>& exact_scopes,
    const std::uint32_t* cancelled=nullptr);

// Reusable per-Trace index over native mm_filemap point facts. It does not
// index typed filesystem or BIO events. Rows borrow immutable Store records;
// queries return timestamp hits from the exact half-open scopes.
struct IoSourceIndex {
    struct EventRef {
        std::int64_t timestamp=0;
        const facts::Value* metadata=nullptr;
    };
    struct ThreadEvents {
        std::vector<EventRef> rows;
        bool ordered=true;
    };
    explicit IoSourceIndex(const facts::Store&,const std::uint32_t* cancelled=nullptr);
    std::vector<const EventRef*> query(std::int64_t tid,std::int64_t start,std::int64_t end,
        const std::vector<std::pair<std::int64_t,std::int64_t>>& scopes,
        const std::uint32_t* cancelled=nullptr) const;
private:
    std::map<std::int64_t,ThreadEvents> by_thread_;
};

// Owns only the selected scope's compact columns. The source remains immutable;
// all causal gates and interval allocations run in the existing frame kernel.
struct EvidencePacket {
    std::int64_t evidence_thread_id=0;
    const std::uint32_t* cancelled=nullptr; // Borrowed for this synchronous native analysis only.
    std::string evidence_reference_prefix="trace-line:";
    std::vector<std::int64_t> java,segments,d_rows,d_ranks,io,diagnostics;
    std::vector<std::int64_t> gc_functions,gc_states,gc_segments,gc_workers,running;
    std::vector<std::int64_t> network_functions,network_states;
    std::vector<std::int64_t> supplementary_functions,supplementary_states,supplementary_endpoints;
    std::array<std::int64_t,13> supplementary_rules{{1,28,28,31,1,1,1,1,1,1,31,31,31}};
    std::vector<std::int64_t> interrupt_values;
    std::vector<std::string> interrupt_names;
    std::vector<double> priorities;
    std::vector<std::vector<std::int64_t>> public_states;
    std::vector<PublicFunction> public_functions;
    std::array<double,7> runnable{};
    std::array<std::int64_t,5> blocker_states{},priority_flags{};
    std::vector<std::string> java_callers,d_callers,io_files,io_identity_kinds,network_markers,gc_markers,
        supplementary_markers;
    // Source-call identities keep projected mechanism evidence traceable to
    // the original event without constructing a Python-side evidence copy.
    std::vector<std::int64_t> network_source_calls,network_source_lines,
        gc_source_calls,gc_source_lines,supplementary_source_calls,supplementary_source_lines,
        public_source_calls,public_source_lines;
    PerfsageFrameAux auxiliary{};
    PerfsageMechanismScope mechanisms{};
    PerfsageSupplementaryScope supplementary{};
    EvidencePacket(const facts::Store&,std::int64_t tid,std::int64_t start,std::int64_t end,
        const std::vector<std::int64_t>& calls,const std::vector<std::string>& names,
        const std::vector<std::int64_t>& call_states,std::int64_t runnable_duration,
        const std::vector<std::pair<std::int64_t,std::int64_t>>& scopes={},bool exact_scopes=false,
        const std::uint32_t* cancelled=nullptr,const IoSourceIndex* io_index=nullptr);
    EvidencePacket(const EvidencePacket&)=delete;
    EvidencePacket& operator=(const EvidencePacket&)=delete;
    facts::Value project(const PerfsageFrameOutput&) const;
    facts::Value public_explanations(std::int64_t start,std::int64_t end,std::int64_t minimum,
        std::int64_t tid,std::int64_t frame=-1,std::int64_t main=-1,std::int64_t render=-1) const;
};
}
