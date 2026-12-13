#pragma once
#include "fact_store.h"
#include <memory>

namespace perfsage { struct FunctionCompute; }
namespace perfsage::analysis {
// Relative compute at equal normalized frequency, referenced to a faster cluster.
double cluster_compute_scale(std::size_t levels_below);

// Source-lifetime immutable index. Borrows numeric timelines; never owns a Trace
// copy. CPU topology and frequency policy domains are distinct identities.
class CpuFrequencyDomains {
public:
    using I=std::int64_t;
    explicit CpuFrequencyDomains(const facts::Store&,const std::uint32_t* cancelled=nullptr);
    ~CpuFrequencyDomains();
    CpuFrequencyDomains(const CpuFrequencyDomains&)=delete;
    CpuFrequencyDomains& operator=(const CpuFrequencyDomains&)=delete;
    facts::Value describe() const;
    facts::Value supply(I tid,const std::vector<std::pair<I,I>>& ranges,
                        const std::uint32_t* cancelled=nullptr,FunctionCompute* work=nullptr) const;
    // Same integration as supply(), without materializing interval receipts.
    facts::Value equivalent_running(I tid,const std::vector<std::pair<I,I>>& ranges,
                        const std::uint32_t* cancelled=nullptr,FunctionCompute* work=nullptr) const;
private:
    facts::Value integrate(I tid,const std::vector<std::pair<I,I>>& ranges,
                        const std::uint32_t* cancelled,bool detailed,FunctionCompute* work) const;
    struct Data;
    std::unique_ptr<Data> data_;
};
facts::Value frequency_caps_at(const facts::Store&,std::int64_t stamp);
// Values combine domain frequency ratios and inferred perf MCP cluster scales.
// Saved intervals without compute_ratio keep their explicit legacy meaning.
// The existing numeric Running ABI still uses reference=1.
void normalized_frequency_columns(const facts::Value&,std::vector<std::int64_t>& bounds,
    std::vector<std::int64_t>& cpus,std::vector<double>& values);
}
