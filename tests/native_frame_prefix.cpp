#include "frame_marker_prefix.h"
#include "unit_execution_progress.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <regex>
#include <string>
#include <vector>

using perfsage::unit::maybe_aosp_frame;
using perfsage::unit::maybe_frame_marker;
int main() {
    const std::regex frame(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+([0-9]+)\b)",std::regex::icase);
    const std::regex marker(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\b)",std::regex::icase);
    const std::regex receive(R"(^\s*(?:H:)?ReceiveVsync\s+name:WM_.*?\bvsyncId:\s*([0-9]+)\b)",std::regex::icase);
    const std::regex vsync(R"(^\s*(?:H:)?OnVsyncEvent\b)",std::regex::icase);
    const std::regex now(R"(\bnow:([0-9]+))",std::regex::icase);
    const std::regex id(R"(\bvsyncId:([0-9]+))",std::regex::icase);
    std::vector<std::string> names;
    for(const std::string lead:{"","H:","h:"," \tH:","\nH:","H: ","H:H:","H:[123,456] "})
    for(const std::string token:{"doFrame","DOFRAME","Choreographer#doFrame","choreographer.doframe",
                               "ReceiveVsync name:WM_app vsyncId:","receivevsync name:WM_ vsyncId:",
                               "OnVsyncEvent","ONVSYNCEVENT","unrelated","汉字"})
    for(const std::string tail:{""," 42","42"," 42abc"," 42_"," 9223372036854775808"," 0\tnow:5 vsyncId:8"})
        names.push_back(lead+token+tail);
    names.push_back("H:OnVsyncEvent now:123 vsyncId:4");
    names.push_back("other ReceiveVsync now:123abc vsyncId:456_");
    names.push_back("H:doFrame 42|D00|D01");
    names.push_back("  H:doFrame 42|D00|D01");
    for(const auto& raw:names) {
        const auto name=perfsage::hitrace_name(raw);
        const auto search=[&](const std::regex& re){return std::regex_search(name.begin(),name.end(),re);};
        assert(search(frame)==(maybe_aosp_frame(raw)&&search(frame)));
        assert(search(marker)==(maybe_aosp_frame(raw)&&search(marker)));
        assert(std::regex_search(raw,marker)==(perfsage::unit::maybe_raw_aosp_frame(raw)&&std::regex_search(raw,marker)));
        assert(search(receive)==(maybe_frame_marker(raw,"receivevsync")&&search(receive)));
        assert(search(vsync)==(maybe_frame_marker(raw,"onvsyncevent")&&search(vsync)));
    }
    assert(!maybe_aosp_frame("SystemServer::epoll_wait unrelated"));
    {
        perfsage::unit::ExecutionProgress progress;progress.context("prefix-test");
        perfsage::unit::SubstageTimings timing(&progress,"scope_plan");
        timing.next("scope_collect_frames");timing.functions=names.size();timing.next("scope_finalize");
        timing.next("scope_collect_frames");timing.next("scope_finalize");
    }
    const std::string negative="SystemServer::epoll_wait ioctl Binder transact unrelated function";
    std::size_t before=0,after=0;constexpr int count=100000;
    auto search=[&](const std::regex& re){return std::regex_search(negative,re);};
    const auto start=std::chrono::steady_clock::now();
    for(int i=0;i<count;++i) {before+=search(now);before+=search(id);}
    const auto middle=std::chrono::steady_clock::now();
    for(int i=0;i<count;++i)if(negative.find("ReceiveVsync")!=std::string::npos) {after+=search(now);after+=search(id);}
    const auto end=std::chrono::steady_clock::now();assert(before==after);
    std::cout<<"{\"baseline_ms\":"<<std::chrono::duration<double,std::milli>(middle-start).count()
             <<",\"guarded_ms\":"<<std::chrono::duration<double,std::milli>(end-middle).count()
             <<",\"functions\":"<<count<<",\"corpus\":"<<names.size()<<"}\n";
}
