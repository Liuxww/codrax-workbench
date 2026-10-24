#pragma once
#include "fact_store.h"
#include <memory>

namespace perfsage::analysis {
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
                        const std::uint32_t* cancelled=nullptr) const;
private:
    struct Data;
    std::unique_ptr<Data> data_;
};
// Values are ratios to each interval's own domain reference. This lets the
// existing numeric Running ABI use reference=1 without a cross-domain maximum.
void normalized_frequency_columns(const facts::Value&,std::vector<std::int64_t>& bounds,
    std::vector<std::int64_t>& cpus,std::vector<double>& values);
}
