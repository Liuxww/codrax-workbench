#pragma once
#include <string_view>

namespace perfsage::analysis {
// Same family codes as perfsage_running_mechanism. Zero means no known API.
int running_api_family(std::string_view name);
}
