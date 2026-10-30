#pragma once
#include "native_io_path.h"
#include <cstdint>
#include <filesystem>
#include <stdexcept>
#include <string>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace perfsage {
struct InputSizeLimitExceeded:std::runtime_error {using std::runtime_error::runtime_error;};
struct EmptyInputError:std::runtime_error {using std::runtime_error::runtime_error;};
class MappedInput {
public:
    const unsigned char* data=nullptr;std::uint64_t size=0;
    explicit MappedInput(const char* path,std::uint64_t maximum){
        if(!path)throw std::runtime_error("missing source path");
        try{
#ifdef _WIN32
            file=CreateFileW(native_io_path(path).c_str(),GENERIC_READ,
                FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(file==INVALID_HANDLE_VALUE)throw std::runtime_error("source open failed");
            LARGE_INTEGER length;if(!GetFileSizeEx(file,&length)||length.QuadPart<0)throw std::runtime_error("source size unavailable");
            size=std::uint64_t(length.QuadPart);
#else
            file=::open(path,O_RDONLY);if(file<0)throw std::runtime_error("source open failed");
            struct stat info{};if(fstat(file,&info)||!S_ISREG(info.st_mode)||info.st_size<0)throw std::runtime_error("source size unavailable");size=std::uint64_t(info.st_size);
#endif
            if(size>maximum)throw InputSizeLimitExceeded("trace byte budget exceeded");
            if(!size)throw EmptyInputError("empty source");
#ifdef _WIN32
            mapping=CreateFileMappingW(file,nullptr,PAGE_READONLY,0,0,nullptr);
            if(!mapping)throw std::runtime_error("source mapping failed");
            data=static_cast<const unsigned char*>(MapViewOfFile(mapping,FILE_MAP_READ,0,0,0));
            if(!data)throw std::runtime_error("source mapping failed");
#else
            const auto p=mmap(nullptr,std::size_t(size),PROT_READ,MAP_PRIVATE,file,0);
            if(p==MAP_FAILED)throw std::runtime_error("source mapping failed");data=static_cast<const unsigned char*>(p);
#endif
        }catch(...){release();throw;}
    }
    MappedInput(const MappedInput&)=delete;
    MappedInput& operator=(const MappedInput&)=delete;
    ~MappedInput(){release();}
private:
#ifdef _WIN32
    HANDLE file=INVALID_HANDLE_VALUE,mapping=nullptr;
#else
    int file=-1;
#endif
    void release(){
#ifdef _WIN32
        if(data)UnmapViewOfFile(data);if(mapping)CloseHandle(mapping);if(file!=INVALID_HANDLE_VALUE)CloseHandle(file);
        mapping=nullptr;file=INVALID_HANDLE_VALUE;
#else
        if(data)munmap(const_cast<unsigned char*>(data),std::size_t(size));if(file>=0)::close(file);file=-1;
#endif
        data=nullptr;
    }
};
}
