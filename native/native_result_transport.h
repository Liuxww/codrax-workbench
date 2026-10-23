#pragma once

#include "kernel_api.h"

#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>
#include <functional>

namespace perfsage::facts {
struct Value;
// ABI-1 result lengths must also fit consumers with a signed 32-bit copy length.
inline constexpr std::size_t result_transport_limit =
    static_cast<std::size_t>(std::numeric_limits<int>::max());
class ResultTooLarge final:public std::length_error {
public:ResultTooLarge():std::length_error("native result exceeds INT_MAX transport byte limit"){}
};
class ResultEncodingCancelled final:public std::runtime_error {
public:ResultEncodingCancelled():std::runtime_error("native result encoding cancelled"){}
};
// Subtraction avoids overflow; called before reading or appending the span.
inline void check_result_append(std::size_t current,std::size_t additional,std::size_t limit) {
    if(current>limit||additional>limit-current)throw ResultTooLarge();
}
// A smaller limit is available for bounded behavior tests, never a larger ABI limit.
std::string bounded_result_json(const Value&,const std::uint32_t* cancelled=nullptr,
    std::size_t limit=result_transport_limit);
std::size_t stream_result_json(const Value&,const std::function<void(const char*,std::size_t)>&,
    const std::uint32_t* cancelled=nullptr,std::size_t limit=result_transport_limit);
} // namespace perfsage::facts

struct PerfsageAnalysisUnitResult;
// Additive capability; ABI-1 callers without a codec keep the original bytes.
PERFSAGE_KERNEL int perfsage_analysis_unit_transport_abi();
using PerfsageResultWriter=int (*)(void*,const char*,std::size_t);
PERFSAGE_KERNEL int perfsage_analysis_unit_stream_abi();
namespace perfsage::unit {
struct OwnedUnitOutcome;
using ResultProgressObserver=void (*)(void*,const char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,std::uint64_t) noexcept;
// Internal C++ entry for the real execute/reduce boundary. Public C ABI callers
// always pass result_transport_limit; no request or environment cap is accepted.
int bounded_analysis_unit_boundary(const char*,std::size_t,const std::uint32_t*,
    PerfsageAnalysisUnitResult*,bool reduce,std::size_t limit,
    ResultProgressObserver observer=nullptr,void* observer_context=nullptr,
    PerfsageResultWriter writer=nullptr,void* writer_context=nullptr,
    OwnedUnitOutcome* borrowed=nullptr,OwnedUnitOutcome** retained=nullptr) noexcept;
} // namespace perfsage::unit
