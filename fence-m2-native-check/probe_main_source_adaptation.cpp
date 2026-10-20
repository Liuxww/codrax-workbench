// Task-local diagnostic: include the existing smoke test verbatim and wrap its
// entry point so an uncaught exception reports its message instead of aborting.
#include <cstdio>
#include <exception>

#define main native_main_source_adaptation_entry
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wreturn-type"
#include "../tests/native_main_source_adaptation.cpp"
#pragma clang diagnostic pop
#undef main

int main(int argc,char** argv) {
    try {
        const int code=native_main_source_adaptation_entry(argc,argv);
        std::printf("probe: returned %d\n",code);
        return code;
    } catch(const std::exception& error) {
        std::printf("probe: exception: %s\n",error.what());
        return 2;
    } catch(...) {
        std::printf("probe: unknown exception\n");
        return 3;
    }
}
