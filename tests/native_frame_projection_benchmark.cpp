// Diagnostic benchmark over frozen real-Trace findings. Fixture parsing and
// per-iteration reset stay outside the timed production projection.
#include "unit_business.h"
#include "unit_json.h"
#include <algorithm>
#include <chrono>
#include <fstream>
#include <iostream>
#include <iterator>

namespace {
struct Phases {
    using Clock=std::chrono::steady_clock;
    Clock::time_point changed=Clock::now();
    std::string_view current;
    double common=0,merge=0;
    void enter(const char* phase)noexcept {
        const auto now=Clock::now();
        const auto elapsed=std::chrono::duration<double>(now-changed).count();
        if(current=="explanation_common")common+=elapsed;
        else if(current=="explanation_merge")merge+=elapsed;
        current=phase;changed=now;
    }
    static void callback(void* context,const char* phase,std::uint64_t,std::uint64_t,
            std::uint64_t,std::uint64_t,std::uint64_t)noexcept {
        static_cast<Phases*>(context)->enter(phase);
    }
};
}

int main(int argc,char** argv) {
    using namespace perfsage::unit;
    using perfsage::facts::Object;
    if(argc!=2)return 2;
    std::ifstream input(argv[1],std::ios::binary);
    if(!input)return 2;
    const std::string bytes((std::istreambuf_iterator<char>(input)),{});
    const auto fixture=parse_json(bytes);
    if(fixture.at("analysis").at("findings").items().empty())return 4;
    std::vector<double> samples,common,merge;std::string expected;
    for(int i=0;i<7;++i) {
        auto analysis=fixture.at("analysis");
        Phases phases;
        ReductionProgress progress;progress.context=&phases;progress.callback=Phases::callback;
        ControlView control;control.progress=&progress;
        const auto start=std::chrono::steady_clock::now();
        project_native_frame_explanations(analysis,fixture.at("manifest"),control,{},false);
        const auto seconds=std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
        phases.enter("complete");
        const auto digest=sha256_bytes(analysis.json());
        if(i==0)expected=digest;
        else if(digest!=expected)return 3;
        if(i>1){samples.push_back(seconds);common.push_back(phases.common);merge.push_back(phases.merge);}
    }
    std::sort(samples.begin(),samples.end());
    std::sort(common.begin(),common.end());std::sort(merge.begin(),merge.end());
    std::cout<<Value(Object{{"median_seconds",samples[samples.size()/2]},
        {"analysis_sha256",expected},{"samples",I(samples.size())},
        {"common_seconds",common[common.size()/2]},{"merge_seconds",merge[merge.size()/2]},
        {"findings",I(fixture.at("analysis").at("findings").items().size())}}).json()<<'\n';
}
