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
class ResourceMeasurementIndex;
// -1 unclassified, 0 completion wait, 1 collector execution, 2 GC subphase.
int gc_marker_kind(const std::string&);
int network_marker_kind(const std::string&);
std::int64_t supplementary_marker_mask(const std::string&);
bool ark_gc_execution(std::string_view);
// Bounded resource summaries for the frozen task-2 handoff. Values carry
// per-field coverage; unavailable measurements remain null rather than zero.
facts::Value resource_measurements(const facts::Store&,std::int64_t thread_id,
    const std::vector<std::pair<std::int64_t,std::int64_t>>& exact_scopes,
    const std::uint32_t* cancelled=nullptr,const ResourceMeasurementIndex* index=nullptr);

// Reusable per-Trace index over native mm_filemap point facts. It does not
// index typed filesystem or BIO events. Rows borrow immutable Store records;
// queries return timestamp hits from the exact half-open scopes.
struct IoSourceIndex {
    struct EventRef {
        std::int64_t timestamp=0;
        facts::MetadataRow metadata;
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

// Typed access facts. Every row separates the request from its observation and
// leaves unobserved fields unknown: a page-cache fill is not a read request, a
// block device sector range is not a file offset, and an issue is not a
// completion. Content generation is never observed by these sources and is
// therefore not a field. Rows own their strings; the index owns the rows and
// must not outlive the Store it borrowed during construction.
enum IoAccessKind {io_access_block_request=0,io_access_file_operation=1,io_access_bio_sample=2};
struct IoAccessFact {
    int kind=io_access_block_request;
    std::int64_t start_ns=-1;      // issue time, or the official sample start
    std::int64_t end_ns=-1;        // completion time; negative when unobserved
    std::int64_t issuer_tid=-1;
    std::int64_t complete_tid=-1;  // the completing thread; never the issuer by default
    std::string device;            // block device "major:minor", never a file path
    std::int64_t sector=-1;
    std::int64_t nr_sector=-1;
    std::int64_t offset_bytes=-1;  // sector*512 from the kernel's own range unit
    std::int64_t length_bytes=-1;
    std::int64_t request_bytes=-1;
    std::int64_t error=-1;         // completion status when the producer printed it
    std::string rwbs;              // observed blk_fill_rwbs letters
    int direction=-1;              // 0 read,1 write,2 discard,3 flush,4 other,-1 unknown
    bool completion_observed=false;
    bool error_observed=false;
    std::int64_t source_line=-1;
    // Official file-system/BIO observations carry path identity only. They do
    // not carry pread offset, requested bytes or a byte result.
    std::string file_path;
    std::int64_t path_id=-1;
    std::int64_t process_id=-1;
    std::int64_t fd=-1;
    std::int64_t operation=-1;
    // The open event that published this descriptor path. Equal non-negative
    // values mean the same observed open description generation; -1 is unknown.
    std::int64_t open_publication_row=-1;
    bool operation_succeeded=false;
    bool result_observed=false;
    bool descriptor_generation_known=false;
};
// Same value shape as the existing projections. It is a projection of one
// observed fact only; callers must not read it as a root cause or a saving.
facts::Value io_access_fact_projection(const IoAccessFact&);
// One build per Store generation. Queries never rescan the Trace; they binary
// search per-thread and issue-time axes and honour the caller's limit.
class IoAccessIndex {
public:
    struct Truncation {bool requests=false,file_accesses=false,in_flight=false;};
    explicit IoAccessIndex(const facts::Store&,const std::uint32_t* cancelled=nullptr);
    std::size_t size() const noexcept {return facts_.size();}
    const Truncation& truncation() const noexcept {return truncated_;}
    // Block requests whose issue or completion is attributable to tid and that
    // intersect the exact scopes (or the whole window when no scope is given).
    std::vector<const IoAccessFact*> requests(std::int64_t tid,std::int64_t start,std::int64_t end,
        const std::vector<std::pair<std::int64_t,std::int64_t>>& scopes,std::size_t limit,
        const std::uint32_t* cancelled=nullptr) const;
    // Completed requests actually in service somewhere inside [start,end).
    std::vector<const IoAccessFact*> in_flight(std::int64_t start,std::int64_t end,std::size_t limit,
        const std::uint32_t* cancelled=nullptr) const;
    // Official file-system/BIO rows issued by tid inside the exact scopes.
    std::vector<const IoAccessFact*> file_accesses(std::int64_t tid,std::int64_t start,std::int64_t end,
        const std::vector<std::pair<std::int64_t,std::int64_t>>& scopes,std::size_t limit,
        const std::uint32_t* cancelled=nullptr) const;
private:
    std::vector<IoAccessFact> facts_;
    std::map<std::int64_t,std::vector<std::size_t>> by_issuer_,by_completer_,file_by_thread_;
    std::vector<std::size_t> by_issue_time_;
    std::vector<std::int64_t> maximum_end_;
    mutable Truncation truncated_;
};

// Owns only the selected scope's compact columns. The source remains immutable;
// all causal gates and interval allocations run in the existing frame kernel.
struct EvidencePacket {
    std::int64_t evidence_thread_id=0;
    const std::uint32_t* cancelled=nullptr; // Borrowed for this synchronous native analysis only.
    std::string evidence_reference_prefix="trace-line:";
    std::vector<std::int64_t> java,segments,d_rows,d_ranks,io,diagnostics;
    std::vector<facts::Value> java_source_calls;
    std::vector<std::int64_t> gc_functions,gc_states,gc_segments,gc_workers,running;
    std::vector<std::int64_t> network_functions,network_states;
    std::vector<std::int64_t> supplementary_functions,supplementary_states,supplementary_endpoints;
    std::array<std::int64_t,13> supplementary_rules{{1,28,28,31,1,1,1,1,1,1,28,31,31}};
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
        const std::uint32_t* cancelled=nullptr,const IoSourceIndex* io_index=nullptr,
        std::int64_t scheduler_priority_direction=-1,std::int64_t minimum_lock_wait_ns=0);
    EvidencePacket(const EvidencePacket&)=delete;
    EvidencePacket& operator=(const EvidencePacket&)=delete;
    facts::Value project(const PerfsageFrameOutput&) const;
    facts::Value public_explanations(std::int64_t start,std::int64_t end,std::int64_t minimum,
        std::int64_t tid,std::int64_t frame=-1,std::int64_t main=-1,std::int64_t render=-1) const;
};
}
