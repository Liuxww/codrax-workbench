#pragma once

#include "mapped_input.h"
#include <array>
#include <cstdint>
#include <memory>
#include <vector>

namespace perfsage::unit {

struct WindowRawInput {
    const unsigned char* data;
    std::uint64_t size;
};

struct WindowTextLine {
    std::uint64_t end;
    std::int64_t timestamp;
    std::uint32_t tid,cpu;
    std::array<std::uint16_t,6> spans;
    bool reported,valid,reparse;
};
static_assert(sizeof(WindowTextLine)==40);

struct WindowSourceIndex {
    std::shared_ptr<const MappedInput> raw;
    std::vector<WindowTextLine> text;
    std::shared_ptr<void> sys;
    bool text_complete=false;
};

}
