#pragma once
#include "native_io_path.h"
#include <cstdint>
#include <filesystem>
#include <memory>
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
class OpenTraceFile {
    friend class MappedInput;
    std::uint64_t size_=0;
#ifdef _WIN32
    HANDLE file_=INVALID_HANDLE_VALUE;
#else
    int file_=-1;
#endif
    void close() noexcept {
#ifdef _WIN32
        if(file_!=INVALID_HANDLE_VALUE)CloseHandle(file_);
#else
        if(file_>=0)::close(file_);
#endif
    }
public:
    explicit OpenTraceFile(const char* path){
        if(!path)throw std::runtime_error("missing source path");
        try{
#ifdef _WIN32
            file_=CreateFileW(native_io_path(path).c_str(),GENERIC_READ,
                FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(file_==INVALID_HANDLE_VALUE)throw std::runtime_error("source open failed");
            LARGE_INTEGER length;if(!GetFileSizeEx(file_,&length)||length.QuadPart<0)throw std::runtime_error("source size unavailable");
            size_=std::uint64_t(length.QuadPart);
#else
            file_=::open(path,O_RDONLY);if(file_<0)throw std::runtime_error("source open failed");
            struct stat info{};if(fstat(file_,&info)||!S_ISREG(info.st_mode)||info.st_size<0)throw std::runtime_error("source size unavailable");
            size_=std::uint64_t(info.st_size);
#endif
        }catch(...){close();throw;}
    }
    OpenTraceFile(const OpenTraceFile&)=delete;
    OpenTraceFile& operator=(const OpenTraceFile&)=delete;
    ~OpenTraceFile(){close();}
};
class MappedInput {
public:
    const unsigned char* data=nullptr;std::uint64_t size=0;
    MappedInput(const unsigned char* bytes,std::uint64_t length,std::uint64_t maximum):data(bytes),size(length){
        if(size>maximum)throw InputSizeLimitExceeded("trace byte budget exceeded");
        if(!size)throw EmptyInputError("empty source");
    }
    explicit MappedInput(const char* path,std::uint64_t maximum)
        :MappedInput(std::make_shared<OpenTraceFile>(path),maximum){}
    MappedInput(std::shared_ptr<const OpenTraceFile> file,std::uint64_t maximum)
        :size(file->size_),file_(std::move(file)){
        try{
            if(size>maximum)throw InputSizeLimitExceeded("trace byte budget exceeded");
            if(!size)throw EmptyInputError("empty source");
#ifdef _WIN32
            mapping=CreateFileMappingW(file_->file_,nullptr,PAGE_READONLY,0,0,nullptr);
            if(!mapping)throw std::runtime_error("source mapping failed");
            data=static_cast<const unsigned char*>(MapViewOfFile(mapping,FILE_MAP_READ,0,0,0));
            if(!data)throw std::runtime_error("source mapping failed");
#else
            const auto p=mmap(nullptr,std::size_t(size),PROT_READ,MAP_PRIVATE,file_->file_,0);
            if(p==MAP_FAILED)throw std::runtime_error("source mapping failed");data=static_cast<const unsigned char*>(p);
#endif
        }catch(...){release();throw;}
    }
    MappedInput(const MappedInput&)=delete;
    MappedInput& operator=(const MappedInput&)=delete;
    ~MappedInput(){release();}
private:
    std::shared_ptr<const OpenTraceFile> file_;
#ifdef _WIN32
    HANDLE mapping=nullptr;
#endif
    void release(){
        if(!file_)return; // The input preparation owner retains borrowed bytes.
#ifdef _WIN32
        if(data)UnmapViewOfFile(data);if(mapping)CloseHandle(mapping);
        mapping=nullptr;
#else
        if(data)munmap(const_cast<unsigned char*>(data),std::size_t(size));
#endif
        data=nullptr;
    }
};
}
