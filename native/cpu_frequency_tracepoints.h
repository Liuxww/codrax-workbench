#pragma once

#include <array>
#include <string_view>

namespace perfsage::analysis {
inline constexpr std::array<std::string_view,10> cpu_limit_temperature_names{
    "shell_frame_temp","board_temp","soc_temp","soc_sw_temp","soc_ctrl_temp",
    "cluster0_temp","cluster1_temp","cluster2_temp","gpu_temp","npu_temp"
};
inline constexpr std::array<std::string_view,3> cpu_limit_request_names{
    "LimitRequest","PowerLimitBoost","ThermalLimitBoost"
};
enum CpuLimitOrigin {ipa_limit_origin,thermal_limit_origin};
}
