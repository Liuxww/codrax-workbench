#pragma once

#include "mapped_input.h"
#include <array>
#include <cstdint>
#include <memory>
#include <system_error>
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

struct TextBlockIndex;
struct WindowSnapshot;
std::size_t read_snapshot(WindowSnapshot*,std::uint64_t,unsigned char*,std::size_t);
struct WindowSourceIndex {
    WindowSnapshot* snapshot=nullptr;
    std::shared_ptr<const MappedInput> raw;
    // One reader per source. Python owns the open file through the input lease.
    std::intptr_t file=-1;
    std::uint64_t source_bytes=0;
    std::size_t read_block(std::uint64_t offset,unsigned char* dst,std::size_t length)const {
        if(snapshot)return read_snapshot(snapshot,offset,dst,length);
#ifdef _WIN32
        const auto handle=reinterpret_cast<HANDLE>(file);
        LARGE_INTEGER pos;pos.QuadPart=static_cast<LONGLONG>(offset);
        if(!SetFilePointerEx(handle,pos,nullptr,FILE_BEGIN))
            throw std::system_error(GetLastError(),std::system_category(),"seek Trace block");
        DWORD n=0;
        if(!ReadFile(handle,dst,static_cast<DWORD>(length),&n,nullptr))
            throw std::system_error(GetLastError(),std::system_category(),"read Trace block");
#else
        auto n=::pread(static_cast<int>(file),dst,length,static_cast<off_t>(offset));
        if(n<0)throw std::system_error(errno,std::generic_category(),"read Trace block");
#endif
        return static_cast<std::size_t>(n);
    }
    void (*release_source)(std::size_t)=nullptr;
    std::vector<WindowTextLine> text;
    std::shared_ptr<void> sys;
    bool text_complete=false;
    std::shared_ptr<TextBlockIndex> text_blocks;
};

}
