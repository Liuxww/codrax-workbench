#pragma once
#include <regex>
#include <string>

namespace perfsage::unit {
inline bool render_service_name(const std::string* name) {
    return name&&*name=="render_service";
}
inline bool sceneboard_name(const std::string* name) {
    return name&&*name=="ohos.sceneboard";
}

// Match the outer receiver on the owning process. Other processes can carry RS evidence.
inline const std::regex& harmony_receive_frame(bool render_service) {
    static const std::regex window(R"(^\s*(?:H:)?ReceiveVsync\s+name:WM_.*?\bvsyncId:\s*([0-9]+)\b)",std::regex::icase);
    static const std::regex renderer(R"(^\s*(?:H:)?ReceiveVsync\s+name:(?:WM_|rs\s).*?\bvsyncId:\s*([0-9]+)\b)",std::regex::icase);
    return render_service?renderer:window;
}

inline const std::regex& harmony_frame_timestamp() {
    static const std::regex timestamp(R"(^\s*(?:H:)?(?:OnVsyncEvent\s+now:|ReceiveVsync\s+name:(?:WM_|rs\s).*?\bnow:)\s*([0-9]+)\b)",std::regex::icase);
    return timestamp;
}
}
