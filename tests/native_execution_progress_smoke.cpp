#include "unit_execution_progress.h"
#include <cassert>
#include <stdexcept>
#include <string>
#include <cstdio>
#include <thread>
#if defined(_WIN32)
#include <io.h>
#define DUP _dup
#define DUP2 _dup2
#define FILENO _fileno
#define CLOSE _close
#else
#include <unistd.h>
#define DUP dup
#define DUP2 dup2
#define FILENO fileno
#define CLOSE close
#endif

int main() {
    using namespace perfsage::unit;
#if defined(_WIN32)
    FILE* capture=nullptr;assert(tmpfile_s(&capture)==0);
#else
    auto* capture=std::tmpfile();
#endif
    assert(capture);
    const auto saved=DUP(FILENO(stderr));assert(saved>=0);
    assert(DUP2(FILENO(capture),FILENO(stderr))>=0);
    {
        ExecutionProgress progress(std::chrono::milliseconds(0));
        progress.context("\"case-test\"");progress.enter("measure_scopes");
        ProgressItems scopes(&progress,"scope_measurement","scopes",3);
        {ProgressItems::Item item(scopes,1);}
        {ProgressItems nested(&progress,"nested","scopes",2);nested.advance(1);}
        try {
            ProgressItems::Item failed(scopes,2);
            throw std::runtime_error("cancelled");
        } catch(const std::runtime_error&) {}
        std::fflush(stderr);
        const auto size=std::ftell(capture);
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
        std::fflush(stderr);assert(std::ftell(capture)==size);
    }
    try {
        ExecutionProgress progress;
        progress.context("\"failed-unit\"");progress.enter("operation_detail_demand");
        {ProgressItems quick(&progress,"quick_step","frames",1);quick.advance(1);}
        ProgressItems items(&progress,"frame_operation_binding","frames",100);
        items.advance(7);throw std::runtime_error("cancel");
    } catch(const std::runtime_error&) {}
    {
        ExecutionProgress progress(std::chrono::milliseconds(5));
        progress.context("\"slow-unit\"");progress.enter("measure_scopes");
        ProgressItems items(&progress,"slow_step","scopes",2);
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
        items.advance(1);
    }
    std::fflush(stderr);assert(DUP2(saved,FILENO(stderr))>=0);CLOSE(saved);
    std::rewind(capture);std::string output;char buffer[4096];
    while(const auto count=std::fread(buffer,1,sizeof(buffer),capture))output.append(buffer,count);
    std::fclose(capture);
    assert(output.find("phase=measure_scopes status=started")!=std::string::npos);
    assert(output.find("phase_scope=unit phase_index=7 phase_total=12")!=std::string::npos);
    assert(output.find("step=scope_measurement finished=1 total=3")!=std::string::npos);
    assert(output.find("step=scope_measurement finished=2")==std::string::npos);
    assert(output.find("status=step_failed")!=std::string::npos);
    assert(output.find("step=frame_operation_binding finished=7 total=100")!=std::string::npos);
    assert(output.find("phase=operation_detail_demand status=failed")!=std::string::npos);
    assert(output.find("progress_known=false")!=std::string::npos);
    if(!performance_diagnostics_enabled()) {
        assert(output.find("step=quick_step")==std::string::npos);
        assert(output.find("step=slow_step finished=0")==std::string::npos);
        assert(output.find("[native_thread_work]")==std::string::npos);
    }
    const auto running=output.find("phase=measure_scopes status=running",output.find("unit=\"slow-unit\""));
    assert(running!=std::string::npos);
    assert(output.find("step=slow_step finished=1 total=2",running)!=std::string::npos);
    assert(output.find("phase=measure_scopes status=step_completed",running)!=std::string::npos);
}
