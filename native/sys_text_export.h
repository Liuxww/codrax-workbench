#pragma once
#include "kernel_api.h"
#include <cstdint>
#include <cstddef>

// UTF-8 file paths; windows is N x 2 int64 [start,end) in Trace nanoseconds.
// The caller owns an output scratch file and publishes it only on success.
// stats[6]: scanned records, selected known events (including malformed payloads),
// written events, selected unknown event IDs, output bytes, byte-escaped events.
// On success, stats[1] - stats[2] gives the skipped malformed payload count.
// Failure may leave a partial scratch file.
// Return 0 success, 2 invalid/corrupt input, 3 budget, 4 allocation, 5 cancelled,
// 6 file IO. error() is borrowed thread-local text, valid until the next call.
PERFSAGE_KERNEL int perfsage_sys_text_export_abi() noexcept;
PERFSAGE_KERNEL int perfsage_sys_export_text(const char*,const char*,const std::int64_t*,
    std::size_t,std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t,
    const std::uint32_t*,std::uint64_t*) noexcept;
PERFSAGE_KERNEL const char* perfsage_sys_text_export_error() noexcept;
