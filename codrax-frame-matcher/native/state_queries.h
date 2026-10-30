#pragma once
#include "kernel_api.h"
#include <vector>
// Rows: process,type,fd,path ID,success,start,end; output source-row path index.
PERFSAGE_KERNEL int perfsage_file_descriptor_paths(const int64_t*,size_t,int64_t*);

PERFSAGE_KERNEL int perfsage_running_source_abi();
PERFSAGE_KERNEL int perfsage_running_source_packed(const std::int64_t* const*,
    const std::size_t*,const std::int64_t*,std::size_t,void**);
PERFSAGE_KERNEL int perfsage_running_source_from_states(const void*,void**);
struct PerfsagePreparedState {
    std::int64_t status;
    const std::int64_t* data;
    std::size_t count;
    void* owner;
};
PERFSAGE_KERNEL int perfsage_prepare_state_abi();
PERFSAGE_KERNEL int perfsage_prepare_state_axes(const std::int64_t* const*,const std::size_t*,
    std::size_t,PerfsagePreparedState*);
PERFSAGE_KERNEL void perfsage_prepared_state_free(void*);

namespace perfsage {
// One numeric source query reused by standalone and combined fact scopes.
// Output: original thread position,kind,local,positive Running contribution.
int running_scope_rows(const void*,std::int64_t,const std::int64_t*,std::size_t,
                       std::vector<std::int64_t>&);
}
