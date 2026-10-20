#pragma once
#include "fact_store.h"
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

    void append(facts::Array& existing,const facts::Array& incoming) {
        for(;indexed_rows<existing.size();++indexed_rows)
            buckets[std::hash<std::string>{}(existing[indexed_rows].json())].push_back(indexed_rows);
        for(const auto& row:incoming) {
            const auto canonical=row.json();
            auto& indices=buckets[std::hash<std::string>{}(canonical)];
            const bool duplicate=std::any_of(indices.begin(),indices.end(),[&](std::size_t index) {
                return existing[index].json()==canonical;
            });
            if(!duplicate) {
                indices.push_back(existing.size());
                existing.push_back(row);
                ++indexed_rows;
            }
        }
    }
};
}
