// Private immutable snapshot. One decoder per source, owned by the input lease.
#include "window_source_index.h"
#include "kernel_api.h"
#include <algorithm>
#include <cstring>
#include <limits>
#include <new>
#include "third_party/lz4/lz4.c"

namespace perfsage::unit {
struct WindowSnapshot {
    static constexpr std::size_t step=256*1024;
    std::uint64_t size=0;
    std::vector<std::string> chunks;
    std::vector<char> scratch;
    std::size_t cached=std::numeric_limits<std::size_t>::max();

    void append(const char* data,std::size_t length) {
        scratch.resize(step);
        while(length) {
            const int n=static_cast<int>(std::min(step,length));
            const int used=LZ4_compress_fast(data,scratch.data(),n,n-1,1);
            if(used)chunks.emplace_back(scratch.data(),used);
            else chunks.emplace_back(data,n);
            data+=n;length-=n;size+=n;
        }
    }

    std::size_t read(std::uint64_t pos,unsigned char* out,std::size_t length) {
        if(pos>size||length>size-pos)throw std::runtime_error("snapshot range exceeds Trace size");
        for(std::size_t left=length;left;) {
            const std::size_t index=pos/step,offset=pos%step;
            const auto& part=chunks[index];
            const auto n=std::min<std::uint64_t>(step,size-(pos-offset));
            const auto take=std::min<std::size_t>(left,n-offset);
            if(part.size()==n)std::memcpy(out,part.data()+offset,take);
            else {
                const bool whole=take==n;
                if(cached!=index) {
                    auto* dst=whole?reinterpret_cast<char*>(out):scratch.data();
                    const auto expected=static_cast<int>(n);
                    if(LZ4_decompress_safe(part.data(),dst,static_cast<int>(part.size()),expected)!=expected)
                        throw std::runtime_error("corrupt compressed Trace block");
                    if(!whole)cached=index;
                }
                if(cached==index)std::memcpy(out,scratch.data()+offset,take);
            }
            pos+=take;out+=take;left-=take;
        }
        return length;
    }
};

std::size_t read_snapshot(WindowSnapshot* input,std::uint64_t offset,unsigned char* dst,std::size_t length) {
    return input->read(offset,dst,length);
}
}

using perfsage::unit::WindowSnapshot;

PERFSAGE_KERNEL void* perfsage_snapshot_create() noexcept {
    return new(std::nothrow) WindowSnapshot;
}
PERFSAGE_KERNEL void perfsage_snapshot_free(void* pointer) noexcept {
    delete static_cast<WindowSnapshot*>(pointer);
}
PERFSAGE_KERNEL std::size_t perfsage_snapshot_storage_bytes(const void* pointer) noexcept {
    const auto& snapshot=*static_cast<const WindowSnapshot*>(pointer);
    auto bytes=sizeof(snapshot)+snapshot.scratch.capacity()+snapshot.chunks.capacity()*sizeof(std::string);
    for(const auto& chunk:snapshot.chunks)bytes+=chunk.capacity()+1;
    return bytes;
}
PERFSAGE_KERNEL int perfsage_snapshot_append(void* pointer,const char* data,std::size_t count) noexcept {
    auto* snapshot=static_cast<WindowSnapshot*>(pointer);
    if(!snapshot||!data||!count||snapshot->size%WindowSnapshot::step)return 2;
    try {snapshot->append(data,count);return 0;}
    catch(const std::bad_alloc&){return 4;}
    catch(const std::length_error&){return 2;}
}
