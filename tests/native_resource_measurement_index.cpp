#include "analysis_evidence.h"
#include "resource_measurement_index.h"
#include <cassert>
#include <chrono>
#include <iostream>

using namespace perfsage;
using facts::Object;
using facts::Array;
using I=std::int64_t;

int main() try {
    facts::Store store;
    store.metadata["io_intervals"]=Array{};
    // Unsorted, nested and touching intervals; negative/empty rows stay ignored.
    for(const auto span:std::vector<std::pair<I,I>>{{30,40},{0,100},{10,20},{20,30},{-1,10},{10,10}}) {
        const Object row{{"start_ns",span.first},{"end_ns",span.second},{"cpu",0},
            {"family","irq"},{"vector",1},{"issuer_tid",7}};
        store.append_event("interrupt_intervals",row);
        store.append_event("cpu_idle_intervals",row);
        store.append_event("io_intervals",row);
    }
    store.metadata["binder_pairs"]=Object{{"status","observed"},{"pairs",Array{
        Object{{"start_ns",10},{"end_ns",20},{"sender_tid",7}},
        Object{{"start_ns",20},{"end_ns",30},{"receiver_tid",7}},
        Object{{"start_ns",1},{"end_ns",99},{"sender_tid",8}}}}};
    analysis::ResourceMeasurementIndex index(store);
    for(const auto& scopes:std::vector<std::vector<std::pair<I,I>>>{{{20,30}},{{0,10},{30,40}},{{200,300}}}) {
        assert(analysis::resource_measurements(store,7,scopes).json()==
            analysis::resource_measurements(store,7,scopes,nullptr,&index).json());
    }
    const auto touching=index.select(analysis::ResourceMeasurementIndex::idle,{{20,30}},nullptr);
    assert((touching.positions==std::vector<std::size_t>{1,3}));
    std::uint32_t cancelled=1;
    try {index.select(analysis::ResourceMeasurementIndex::idle,{{20,30}},&cancelled);assert(false);}
    catch(const std::runtime_error&) {}
    facts::Store other;
    try {analysis::resource_measurements(other,7,{{20,30}},nullptr,&index);assert(false);}
    catch(const std::invalid_argument&) {}

    for(bool file:{false,true}) {
        facts::Store typed;
        typed.metadata["fact_family_coverage"]=Object{{"families",Object{
            {file?"file_io":"bio_latency",Object{{"complete",true},{"status","available"}}}}}};
        if(file) {
            facts::FileIoEvent event{};event.start=10;event.end=20;event.tid=7;
            typed.file_io_events.push_back(event);
        } else {
            facts::BioLatencyEvent event{};event.start=10;event.end=20;event.tid=7;
            typed.bio_latency_events.push_back(event);
        }
        analysis::ResourceMeasurementIndex selected(typed);
        const std::vector<std::pair<I,I>> scope{{15,25}};
        const auto raw=analysis::resource_measurements(typed,7,scope);
        assert(raw.at("summary").at("io_duration_ns").integer()==5);
        assert(raw.json()==analysis::resource_measurements(typed,7,scope,nullptr,&selected).json());
    }

    // A malformed Binder wrapper was never an admitted pair family. Compact
    // row access must not turn a legacy array-shaped wrapper into evidence.
    facts::Store unsupported;
    unsupported.metadata["binder_pairs"]=Array{Object{{"start_ns",10},{"end_ns",20}}};
    analysis::ResourceMeasurementIndex ignored(unsupported);
    assert(ignored.select(analysis::ResourceMeasurementIndex::binder,{{10,20}},nullptr).count==0);

    // One very long interval prevents a prefix-maximum shortcut from pruning.
    // The segment tree must still produce only the exact original-order hits.
    facts::Store large;
    large.append_event("cpu_idle_intervals",Object{{"start_ns",0},{"end_ns",I(2000000)},{"cpu",0}});
    for(I i=0;i<100000;++i)large.append_event("cpu_idle_intervals",
        Object{{"start_ns",i*10},{"end_ns",i*10+5},{"cpu",0}});
    analysis::ResourceMeasurementIndex cached(large);
    cached.select(analysis::ResourceMeasurementIndex::idle,{{900000,900001}},nullptr);
    const std::vector<std::pair<I,I>> measured{{900000,900001}};
    const auto expected=analysis::resource_measurements(large,7,measured).json();
    assert(expected==analysis::resource_measurements(large,7,measured,nullptr,&cached).json());
    const auto slow=std::chrono::steady_clock::now();
    for(int i=0;i<10;++i)assert(analysis::resource_measurements(large,7,measured).json()==expected);
    const auto slow_ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-slow).count();
    const auto fast=std::chrono::steady_clock::now();
    for(int i=0;i<10;++i)assert(analysis::resource_measurements(large,7,measured,nullptr,&cached).json()==expected);
    const auto fast_ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-fast).count();
    std::cout<<"resource measurement identical JSON; 10 full scans ms="<<slow_ms<<"; 10 indexed queries ms="<<fast_ms<<'\n';
    const auto start=std::chrono::steady_clock::now();
    for(I i=0;i<1000;++i) {
        const auto selected=cached.select(analysis::ResourceMeasurementIndex::idle,{{900000+i*10,900001+i*10}},nullptr);
        assert(selected.count==2&&selected.positions.front()==0);
    }
    std::cout<<"resource index exact-order/half-open/cancellation invariants passed; 1000 indexed queries ms="
        <<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<'\n';
} catch(const std::exception& error) {
    std::cerr<<"resource index regression failed: "<<error.what()<<'\n';
    return 1;
}
