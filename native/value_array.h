#pragma once
#include "fact_store.h"
#include <stdexcept>
#include <utility>

namespace perfsage::facts {
// MSVC map moves may throw (the empty sentinel is allocated), so vector's
// ordinary growth copies Value trees. Reserve a known append batch while
// explicitly transferring the existing ownership; never promise noexcept.
inline void reserve_value_append(Array& rows,std::size_t additional) {
    if(additional>rows.max_size()-rows.size())throw std::length_error("Value array append exceeds max_size");
    const auto required=rows.size()+additional;
    if(required<=rows.capacity())return;
    Array next;next.reserve(required);
    for(auto& row:rows)next.push_back(std::move(row));
    rows.swap(next);
}
}
