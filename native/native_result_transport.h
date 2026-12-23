#pragma once

#include "kernel_api.h"

#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>
#include <functional>
#include <memory>

namespace perfsage::facts {
struct Value;
struct ResultArrayView {
    std::size_t size;
    std::function<std::shared_ptr<const Value>(std::size_t)> read;
};
// ABI-1 result lengths must also fit consumers with a signed 32-bit copy length.
inline constexpr std::size_t result_transport_limit =
    static_cast<std::size_t>(std::numeric_limits<int>::max());
// Negotiated streams never expose a contiguous signed-32-bit copy. The
// receipt header carries a signed int64 byte count; each callback stays small.
inline constexpr std::size_t result_stream_limit =
    static_cast<std::size_t>((std::numeric_limits<std::int64_t>::max)());
class ResultTooLarge final:public std::length_error {
public:explicit ResultTooLarge(std::size_t limit=result_transport_limit):std::length_error(
    limit>result_transport_limit?"native result exceeds negotiated int64 stream byte limit":
    "native result exceeds INT_MAX transport byte limit"){}
};
class ResultEncodingCancelled final:public std::runtime_error {
public:ResultEncodingCancelled():std::runtime_error("native result encoding cancelled"){}
};
// Subtraction avoids overflow; called before reading or appending the span.
inline void check_result_append(std::size_t current,std::size_t additional,std::size_t limit) {
    if(current>limit||additional>limit-current)throw ResultTooLarge(limit);
}
// The contiguous encoder always clamps to the legacy copy limit. Streaming
// defaults to that same limit; only negotiated callers pass result_stream_limit.
std::string bounded_result_json(const Value&,const std::uint32_t* cancelled=nullptr,
    std::size_t limit=result_transport_limit);
std::size_t stream_result_json(const Value&,const std::function<void(const char*,std::size_t)>&,
    const std::uint32_t* cancelled=nullptr,std::size_t limit=result_transport_limit);
std::size_t stream_result_json(const Value&,const std::function<void(const char*,std::size_t)>&,
    const std::uint32_t* cancelled,std::size_t limit,const ResultArrayView* findings);
} // namespace perfsage::facts

struct PerfsageAnalysisUnitResult;
// Additive capability; ABI-1 callers without a codec keep the original bytes.
PERFSAGE_KERNEL int perfsage_analysis_unit_transport_abi();
using PerfsageResultWriter=int (*)(void*,const char*,std::size_t);
PERFSAGE_KERNEL int perfsage_analysis_unit_stream_abi();
PERFSAGE_KERNEL int perfsage_analysis_unit_stream64_abi();
namespace perfsage::unit {
struct OwnedUnitOutcome;
class SummaryFactCache;
struct WindowRawInput;
struct WindowSnapshot;
using ResultProgressObserver=void (*)(void*,const char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,std::uint64_t) noexcept;
// Internal C++ entry for the real execute/reduce boundary. Legacy C ABI callers
// pass result_transport_limit; stream64 callers pass result_stream_limit.
// Neither request JSON nor the environment can raise a transport limit.
int bounded_analysis_unit_boundary(const char*,std::size_t,const std::uint32_t*,
    PerfsageAnalysisUnitResult*,bool reduce,std::size_t limit,
    ResultProgressObserver observer=nullptr,void* observer_context=nullptr,
    PerfsageResultWriter writer=nullptr,void* writer_context=nullptr,
    OwnedUnitOutcome* borrowed=nullptr,OwnedUnitOutcome** retained=nullptr,
    SummaryFactCache* summary_facts=nullptr,const WindowRawInput* window_inputs=nullptr,
    std::size_t window_input_count=0,void (*inputs_consumed)(std::size_t)=nullptr,
    const std::intptr_t* input_files=nullptr,WindowSnapshot* const* snapshots=nullptr) noexcept;
} // namespace perfsage::unit

PERFSAGE_KERNEL int perfsage_execute_analysis_unit_stream64(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*,PerfsageResultWriter,void*);
PERFSAGE_KERNEL int perfsage_reduce_analysis_units_stream64(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*,PerfsageResultWriter,void*,
    perfsage::unit::ResultProgressObserver,void*);
PERFSAGE_KERNEL int perfsage_native_outcome_checkpoint64(const char*,std::size_t,
    const std::uint32_t*,PerfsageAnalysisUnitResult*,void*,PerfsageResultWriter,void*);
