#pragma once
#include "fact_store.h"
#include "unit_value_compare.h"
#include <algorithm>
#include <functional>
#include <map>
#include <vector>

namespace perfsage::unit::detail {
// One append-only destination array, owned by the caller. Row ordinals survive
// vector growth; no borrowed pointers, serialized rows or Value copies persist.
// Destroy this index before replacing, reordering or modifying indexed rows.
struct RecordArrayMergeIndex {
    std::map<std::size_t,std::vector<std::size_t>> buckets;
    std::size_t indexed_rows=0;

private:
    template<bool consume,class Rows> void append_rows(facts::Array& existing,Rows& incoming) {
        for(;indexed_rows<existing.size();++indexed_rows)
            buckets[canonical_value_hash(existing[indexed_rows])].push_back(indexed_rows);
        for(auto& row:incoming) {
            auto& indices=buckets[canonical_value_hash(row)];
            const bool duplicate=std::any_of(indices.begin(),indices.end(),[&](std::size_t index) {
                return canonical_value_equal(existing[index],row);
            });
            if(!duplicate) {
                indices.push_back(existing.size());
                if constexpr(consume)existing.push_back(std::move(row));
                else existing.push_back(row);
                ++indexed_rows;
            }
        }
    }
public:
    void append(facts::Array& existing,const facts::Array& incoming) {
        append_rows<false>(existing,incoming);
    }
    // A completed shard transfers accepted rows. Hash and equality are checked
    // before moving; duplicates retain the same canonical comparison semantics.
    void append(facts::Array& existing,facts::Array&& incoming) {
        if(&existing==&incoming){append_rows<false>(existing,incoming);return;}
        append_rows<true>(existing,incoming);
        incoming.clear();
    }
};
}
