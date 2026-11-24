#pragma once

#include "native_io_path.h"
#include <array>
#include <cstdint>
#include <fstream>
#include <functional>
#include <stdexcept>

namespace perfsage::unit {

// Summary-private spool. Offsets reference the original text mapping and the
// position in this array is the original physical line number minus one.
struct SummaryTextRow {
    std::uint64_t next_offset;
    std::int64_t timestamp_ns,tid,cpu;
    std::uint32_t name_start,name_length,kind_start,kind_length,body_start,body_length;
    std::uint8_t event,reported,header_invalid,payload_invalid,scheduler_status,fully_invalid;
};

// Writes one fixed-size record per physical line, using the native ftrace
// grammar. Returns false when the scratch allowance cannot hold the index.
bool write_summary_text_index(const char* data,std::uint64_t size,std::ostream&,
    const std::function<bool(std::uintmax_t)>& reserve,const std::uint32_t* cancelled);

class SummaryTextCursor {
    std::ifstream input_;
    std::array<SummaryTextRow,1024> rows_;
    std::size_t next_=0,size_=0;
public:
    explicit SummaryTextCursor(const std::string& path):input_(native_io_path(path),std::ios::binary) {
        if(!input_)throw std::runtime_error("cannot open summary ftrace index");
    }
    const SummaryTextRow& next() {
        if(next_==size_) {
            input_.read(reinterpret_cast<char*>(rows_.data()),std::streamsize(rows_.size()*sizeof(SummaryTextRow)));
            const auto bytes=input_.gcount();
            if(!bytes||bytes%sizeof(SummaryTextRow))throw std::runtime_error("summary ftrace index truncated");
            next_=0;
            size_=std::size_t(bytes)/sizeof(SummaryTextRow);
        }
        return rows_[next_++];
    }
};

}
