#include "kernel_api.h"
#include "interval_sets.h"
#include <new>

PERFSAGE_KERNEL int perfsage_interval_union(const std::int64_t* input,
    std::size_t count,std::int64_t* output,std::size_t* written) {
    try {
        std::vector<perfsage::Span> spans;spans.reserve(count);
        for (std::size_t i=0;i<count;++i) spans.emplace_back(input[i*2],input[i*2+1]);
        const auto merged=perfsage::interval_union(std::move(spans));
        for (std::size_t i=0;i<merged.size();++i) {
            output[i*2]=merged[i].first;output[i*2+1]=merged[i].second;
        }
        *written=merged.size();return 0;
    } catch (const std::bad_alloc&) {return 4;}
}
