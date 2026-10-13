#pragma once
#include "kernel_api.h"
#include <vector>

namespace perfsage {
// One numeric source query reused by standalone and combined fact scopes.
// Output: original thread position,kind,local,positive Running contribution.
int running_scope_rows(const void*,std::int64_t,const std::int64_t*,std::size_t,
                       std::vector<std::int64_t>&);
}
