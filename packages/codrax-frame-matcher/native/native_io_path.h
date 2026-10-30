#pragma once
#include <filesystem>
#include <string>

namespace perfsage {
// OS-facing spelling only. Keep source descriptors and receipt identities in
// their original logical spelling, including when Windows needs an extended path.
inline std::filesystem::path native_io_path(const std::string& value) {
    auto path=std::filesystem::u8path(value);
#ifdef _WIN32
    auto wide=std::filesystem::absolute(path).lexically_normal().native();
    if(wide.compare(0,4,L"\\\\?\\")==0)return std::filesystem::path(wide);
    if(wide.compare(0,2,L"\\\\")==0)return std::filesystem::path(L"\\\\?\\UNC\\"+wide.substr(2));
    return std::filesystem::path(L"\\\\?\\"+wide);
#else
    return path;
#endif
}
}
