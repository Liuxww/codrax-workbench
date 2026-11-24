#pragma once
#include <string_view>

namespace perfsage::facts {
inline bool matches_package_comm_suffix(std::string_view comm,std::string_view package) {
    constexpr std::size_t comm_length=15;
    return comm.size()==comm_length&&package.size()>comm_length&&
        package.substr(package.size()-comm_length)==comm;
}
}
