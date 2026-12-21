#pragma once
#include <regex>
#include <string>
#include <string_view>

namespace perfsage::unit {
inline std::string frame_image_name(std::string_view marker) {
    if(marker.find('.')==marker.npos)return {};
    static const std::regex image(
        R"(([^\s;={},<>"']+\.(?:png|jpe?g|webp|gif|bmp|heic|heif|avif))(?![\w]))",
        std::regex::icase);
    std::match_results<std::string_view::const_iterator> match;
    if(!std::regex_search(marker.begin(),marker.end(),match,image))return {};
    const auto path=match[1].str();
    return path.substr(path.find_last_of("/\\")+1);
}
}
