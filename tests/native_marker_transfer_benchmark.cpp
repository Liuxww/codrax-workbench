// Component timing only. Parse the frozen profile fixture before measuring the
// exact borrowed-Value aggregation and small result encoding used by production.
#include "unit_supplementary_explanations.h"
#include "unit_json.h"
#include "native_result_transport.h"
#include <algorithm>
#include <chrono>
#include <fstream>
#include <iostream>
#include <iterator>

int main(int argc,char** argv) {
    using namespace perfsage::unit;
    using perfsage::facts::Object;
    if(argc!=2)return 2;
    std::ifstream input(argv[1],std::ios::binary);
    if(!input)return 2;
    const std::string bytes((std::istreambuf_iterator<char>(input)),{});
    const auto profiles=parse_json(bytes);
    std::vector<double> samples;Value batches;
    for(int i=0;i<13;++i) {
        const auto start=std::chrono::steady_clock::now();
        batches=prepare_frame_marker_profiles(profiles,{});
        const auto result=Value(Object{{"schema","native-marker-learning-batches/1"},{"batches",batches}}).json();
        if(result.empty())return 3;
        if(i>1)samples.push_back(std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count());
    }
    std::sort(samples.begin(),samples.end());
    std::uint32_t stopped=1;bool cancelled=false;
    try{prepare_frame_marker_profiles(profiles,ControlView{&stopped});}
    catch(const perfsage::facts::ResultEncodingCancelled&){cancelled=true;}
    if(!cancelled)return 4;
    const auto transport=Value(Object{{"schema","native-marker-learning-batches/1"},{"batches",batches}}).json();
    std::cout<<Value(Object{{"median_seconds",samples[samples.size()/2]},
        {"transport_bytes",I(transport.size())},{"batches",batches},{"cancelled",cancelled}}).json()<<'\n';
}
