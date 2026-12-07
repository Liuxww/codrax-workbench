#pragma once

// Diagnostics only: process snapshots are not per-Trace ownership measurements.
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <string>
#include <utility>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <psapi.h>
#else
#include <unistd.h>
#include <sys/resource.h>
#endif

namespace perfsage::unit {
inline bool performance_diagnostics_enabled() noexcept {
#ifdef _WIN32
    char value[2];
    return GetEnvironmentVariableA("PERFSAGE_PERFORMANCE_DIAGNOSTICS",value,sizeof(value))==1&&value[0]=='1';
#else
    const auto* value=std::getenv("PERFSAGE_PERFORMANCE_DIAGNOSTICS");
    return value&&value[0]=='1'&&value[1]=='\0';
#endif
}

struct ThreadWorkSnapshot {
    double cpu_ms=-1;
    std::int64_t major_faults=-1,block_reads=-1;
};
inline ThreadWorkSnapshot thread_work_snapshot() noexcept {
    ThreadWorkSnapshot out;
#ifdef _WIN32
    FILETIME created{},exited{},kernel{},user{};
    if(GetThreadTimes(GetCurrentThread(),&created,&exited,&kernel,&user)) {
        const auto ticks=[](FILETIME value){return (std::uint64_t(value.dwHighDateTime)<<32)|value.dwLowDateTime;};
        out.cpu_ms=double(ticks(kernel)+ticks(user))/10000.;
    }
#elif defined(__linux__)
    rusage usage{};
    if(getrusage(RUSAGE_THREAD,&usage)==0) {
        out.cpu_ms=1000.*double(usage.ru_utime.tv_sec+usage.ru_stime.tv_sec)+
            double(usage.ru_utime.tv_usec+usage.ru_stime.tv_usec)/1000.;
        out.major_faults=usage.ru_majflt;out.block_reads=usage.ru_inblock;
    }
#endif
    return out;
}

struct ProcessMemorySnapshot {
    std::int64_t rss=-1,private_committed=-1,anonymous_resident=-1;
};
inline ProcessMemorySnapshot process_memory_snapshot() noexcept {
    ProcessMemorySnapshot out;
#ifdef _WIN32
    using Query=BOOL(WINAPI*)(HANDLE,PPROCESS_MEMORY_COUNTERS,DWORD);
    const auto module=GetModuleHandleW(L"kernel32.dll");
    const auto query=module?reinterpret_cast<Query>(GetProcAddress(module,"K32GetProcessMemoryInfo")):nullptr;
    PROCESS_MEMORY_COUNTERS_EX counters{};
    counters.cb=sizeof(counters);
    if(query&&query(GetCurrentProcess(),reinterpret_cast<PPROCESS_MEMORY_COUNTERS>(&counters),sizeof(counters))) {
        out.rss=std::int64_t(counters.WorkingSetSize);
        out.private_committed=std::int64_t(counters.PrivateUsage);
    }
#elif defined(__linux__)
    if(auto* file=std::fopen("/proc/self/status","r")) {
        char line[256];long long kb=0;
        while(std::fgets(line,sizeof(line),file)) {
            if(std::sscanf(line,"VmRSS: %lld kB",&kb)==1)out.rss=kb*1024;
            else if(std::sscanf(line,"RssAnon: %lld kB",&kb)==1)out.anonymous_resident=kb*1024;
        }
        std::fclose(file);
    }
#endif
    return out;
}
class MemoryObservation {
    const bool enabled_=performance_diagnostics_enabled();
    std::uint64_t id_=0;
    const char* operation_;
    const char* released_;
    std::string context_="null";
    ProcessMemorySnapshot previous_;
    std::chrono::steady_clock::time_point started_=std::chrono::steady_clock::now();
    double previous_elapsed_=0;
public:
    explicit MemoryObservation(const char* operation,const char* released="locals_released") noexcept
        :operation_(operation),released_(released) {
        if(!enabled_)return;
        static std::atomic<std::uint64_t> sequence{0};
        id_=++sequence;previous_=process_memory_snapshot();mark("begin");
    }
    ~MemoryObservation(){mark(released_);}
    template<class Identity> void context(const Identity& identity) noexcept {
        if(!enabled_)return;
        try { context_=identity.json(); } catch(...) {}
    }
    void mark(const char* stage) noexcept {
        if(!enabled_)return;
        const auto now=process_memory_snapshot();
        const auto delta=now.rss<0||previous_.rss<0?std::int64_t(0):now.rss-previous_.rss;
        const auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started_).count();
#ifdef _WIN32
        const auto pid=static_cast<unsigned long>(GetCurrentProcessId());
#else
        const auto pid=static_cast<unsigned long>(getpid());
#endif
        std::fprintf(stderr,"[native_memory] pid=%lu observation=%llu unit=%s operation=%s stage=%s elapsed_ms=%.3f stage_elapsed_ms=%.3f scope=process rss_bytes=%lld rss_delta_bytes=%lld private_committed_bytes=%lld anonymous_resident_bytes=%lld unavailable=-1\n",
            pid,static_cast<unsigned long long>(id_),context_.c_str(),operation_,stage,elapsed,elapsed-previous_elapsed_,
            static_cast<long long>(now.rss),static_cast<long long>(delta),
            static_cast<long long>(now.private_committed),static_cast<long long>(now.anonymous_resident));
        previous_=now;
        previous_elapsed_=elapsed;
    }
};
}
