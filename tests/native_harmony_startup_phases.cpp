#include "unit_harmony_startup_phases.h"
#include <cassert>
#include <iostream>
using namespace perfsage::unit;
using perfsage::facts::Object;using perfsage::facts::Array;

int main() {
    auto store=std::make_shared<perfsage::facts::Store>();
    store->first=0;store->last=1000;store->processes[200]=200;
    SourceSet sources;SourceEntry source;source.descriptor=Object{{"source_id","s"}};
    source.owner=store;source.store=store.get();sources.entries.push_back(source);
    const Value baseline=Object{{"startups",Array{Object{{"startup_id","one"},{"source_id","s"},
        {"startup_platform","harmony"},{"start_ns",100},{"end_ns",900},
        {"observation",Object{{"main_thread_id",200},{"lifecycle_seed_ns",200},{"application_start_ns",100}}}}}}};
    {
        auto value=baseline;
        const auto exhausted=append_harmony_startup_process(sources,value,{8*1024*1024,256*1024},{});
        assert(exhausted.reservation.derived_bytes==0&&value.json()==baseline.json());
    }
    {
        auto value=baseline;value["startups"].items()[0]["startup_platform"]="aosp";
        const auto before=value.json();
        const auto result=append_harmony_startup_process(sources,value,{},{});
        assert(result.reservation.derived_bytes==0&&result.reservation.string_bytes==0);
        assert(value.json()==before&&result.summary.null());
    }
    {
        auto value=baseline;std::uint32_t cancelled=1;bool thrown=false;
        try{append_harmony_startup_process(sources,value,{},ControlView{&cancelled,1});}
        catch(const std::runtime_error&){thrown=true;}
        assert(thrown&&value.json()==baseline.json());
    }
    {
        auto value=baseline;
        const auto result=append_harmony_startup_process(sources,value,{},{});
        assert(result.summary.at("retained").integer()==1);
        assert(result.reservation.derived_bytes<8*1024*1024);
        const auto& process=value.at("startups").items()[0].at("startup_evidence").at("harmony_process");
        assert(process.at("first_frame_report").at("status").text()=="not_observed");
        assert(process.at("phases").items().size()==1);
        assert(process.at("phases").items()[0].at("duration_ns").integer()==800);
        assert(value.at("startups").items()[0].at("end_ns").integer()==900);
    }
    std::cout<<"harmony startup budget/cancellation/unknown-window passed\n";
}
