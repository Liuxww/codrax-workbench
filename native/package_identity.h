#pragma once
#include <string_view>

namespace perfsage::facts {
inline constexpr std::size_t package_comm_length=15;

inline bool matches_package_comm_suffix(std::string_view comm,std::string_view package) {
    return comm.size()==package_comm_length&&package.size()>package_comm_length&&
        package.substr(package.size()-package_comm_length)==comm;
}
}
