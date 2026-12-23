#pragma once
#include <cstddef>
#include <cstdint>
#include <string_view>

// Shared with the existing C lexer. Keep this layout identical to ABI 3.
struct PerfSageTraceLine {
    std::uint64_t line_start,line_length;
    std::uint64_t name_start,name_length;
    std::uint64_t kind_start,kind_length;
    std::uint64_t body_start,body_length;
    std::int64_t timestamp_ns,tid,cpu;
    std::uint32_t line_number,valid;
    // Scheduler and marker fields are parsed while the input bytes are already
    // hot in cache. Python consumes these columns in bulk from the same row
    // array; there is no per-event native call. semantic_status is 0 for an
    // unrelated event, 1 for a valid supported event and 2 when a supported
    // event has malformed/duplicate required fields.
    std::int64_t semantic_a,semantic_b,semantic_c,semantic_d;
    std::int32_t semantic_kind,semantic_status,prev_state,success;
    std::uint32_t semantic_flags;
};

namespace perfsage::facts {
struct SchedulerPayload;
// Acquisition already split and bounded this physical line. A non-null
// payload requests the canonical scheduling layout when it matches exactly.
int lex_fact_line(std::string_view,PerfSageTraceLine&,std::size_t&,SchedulerPayload*,bool&);
}
