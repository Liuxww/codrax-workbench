#include "unit_source_residency.h"
#include "unit_json.h"
#include "unit_operations_detail.h"
#include "unit_source_probe.h"
#include "unit_fragments.h"
#include <cassert>
#include <chrono>
#include <iostream>
#include <filesystem>
#include <fstream>

using perfsage::facts::Store;
using perfsage::unit::SourceResidency;

int main() {
    {
        using namespace perfsage::unit;
        using perfsage::facts::Array;using perfsage::facts::Object;using perfsage::facts::Value;
        const auto make_store=[](I index) {
            Store store;const I tid=100+index;store.names[tid]="main";store.processes[tid]=tid;
            store.first=0;store.last=100;store.event_count=2;
            perfsage::facts::Function call;call.tid=tid;call.pid=tid;call.set_start(1);call.set_end(50);
            call.set_name("Choreographer#doFrame 1");call.closed=true;call.line=1;call.end_line=2;
            store.functions[tid].push_back(std::move(call));
            store.states[tid].push_back({0,100,1,2,0,1});return store;
        };
        SourceSet resident,cached;cached.residency=std::make_shared<SourceResidency>(8,2);
        for(I i=0;i<8;++i) {
            SourceEntry entry;entry.descriptor=Object{{"source_id","source-"+std::to_string(i)},
                {"path","source-"+std::to_string(i)+".ftrace"},{"side","target"},
                {"sha256",std::string(64,'a')},{"status","observed"}};
            auto owner=std::make_shared<Store>(make_store(i));entry.owner=owner;entry.store=owner.get();
            resident.entries.push_back(entry);
            auto shell=std::make_shared<Store>(make_store(i));entry.owner=shell;entry.store=shell.get();
            entry.residency_index=std::size_t(i);cached.entries.push_back(entry);
            cached.residency->add(std::size_t(i),shell,[&,i]{return make_store(i);});
        }
        const Value input=Object{{"kind","trace"}},policy=Object{{"jank_detection",Object{{"mode","external"}}}};
        const auto expected=collect_fragment_candidates(resident,input,policy,{}).json();
        const auto actual=collect_fragment_candidates(cached,input,policy,{}).json();
        assert(actual==expected);
        std::cout<<"fragment candidate ownership: eight resident sources and explicit two-slot eviction match\n";
    }
    // A unit must keep its loaded facts alive without reopening recovery files.
    // The four-parser limit must not evict earlier sources from a six-source unit.
    try {
        using namespace perfsage::unit;
        using perfsage::facts::Array;using perfsage::facts::Object;using perfsage::facts::Value;
        namespace fs=std::filesystem;
        const auto parent=fs::temp_directory_path();
        const auto root=parent/("codrax-unit-facts-"+std::to_string(
            std::chrono::steady_clock::now().time_since_epoch().count()));
        assert(fs::create_directory(root));
        struct Cleanup {
            fs::path root,parent;
            ~Cleanup(){if(root.parent_path()==parent&&root.filename().u8string().find("codrax-unit-facts-")==0){
                std::error_code error;fs::remove_all(root,error);}}
        } cleanup{root,parent};
        Array descriptors,assets;
        for(int i=0;i<6;++i){
            const auto id="source-"+std::to_string(i);const auto path=root/(id+".ftrace");
            const auto trace="worker-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_state=R ==> next_pid=10\n# "+id+"\n";
            std::ofstream(path,std::ios::binary)<<trace;
            descriptors.emplace_back(Object{{"source_id",id},{"path",path.u8string()},
                {"format","text_ftrace"},{"sha256",sha256_bytes(trace)},{"status","observed"},{"side","target"}});
            assets.emplace_back(Object{{"source_id",id},{"path",path.u8string()},
                {"format","text_ftrace"},{"sha256",sha256_bytes(trace)},
                {"cache_directory",(root/(id+"-cache")).u8string()}});
        }
        ControlView control{};control.workers=4;
        auto sources=load_sources(Value(descriptors),Value(assets),Object{},control);
        assert(sources.entries.size()==6);
        for(const auto& source:sources.entries){
            if(!source.store)throw std::runtime_error(source.diagnostics.json());
            const auto path=source.recovery_asset.at("path").text();assert(!path.empty());
            fs::rename(fs::u8path(path),fs::u8path(path+".held"));
        }
        for(int pass=0;pass<3;++pass)for(std::size_t i=0;i<6;++i){
            const auto source=sources.acquire(i);assert(source.store&&source.store->event_count>=1);
        }
        std::cout<<"unit_owned_facts sources=6 passes=3 no_recovery_reopen=1"<<std::endl;
    }catch(const std::exception& error){
        std::cerr<<"unit_owned_facts failure: "<<error.what()<<std::endl;return 2;
    }
    // Assigned rows and unassigned rows are projected separately. Both need
    // frame names, but must not restore every evicted source twice.
    {
        using namespace perfsage::unit;
        using perfsage::facts::Array;
        using perfsage::facts::Object;
        SourceSet sources;
        sources.residency=std::make_shared<SourceResidency>(8,4);
        unsigned reopens=0;
        ScopePlan plan;auto directory=std::make_shared<FrameDirectory>();plan.frames=directory;
        Array operations;
        for(std::size_t i=0;i<8;++i) {
            auto make_store=[i]{
                Store store;
                for(I call=0;call<2;++call)store.functions[7].push_back(perfsage::facts::Function{
                    1000+call*2000,2000+call*2000,0,0,7,0,7,-1,
                    "frame-"+std::to_string(i)+"-"+std::to_string(call),{},false,true});
                return store;
            };
            auto store=std::make_shared<Store>(make_store());
            SourceEntry entry;entry.owner=store;entry.store=store.get();entry.residency_index=i;
            const auto id=std::to_string(i);
            const auto* side=i%2?"baseline":"target";
            entry.descriptor=Object{{"source_id",id},{"side",side}};
            sources.entries.push_back(std::move(entry));
            sources.residency->add(i,store,[&,make_store]{++reopens;return make_store();});
            for(I call=0;call<2;++call) {
                FrameDirectoryRow frame;frame.source_index=i;frame.tid=7;
                frame.source_call=call;frame.frame_identity=call;
                frame.start_ns=1000+call*2000;frame.end_ns=2000+call*2000;
                frame.detection_state=1;directory->rows.push_back(frame);
            }
            operations.emplace_back(Object{{"source_id",id},{"side",side},
                {"operation_name","assigned"},{"start_us",1},{"end_us",2},{"time_domain","trace"}});
        }
        const auto inventory=operation_analysis::bind_jank_operations(sources,plan,
            Object{{"operations",operations}},ControlView{});
        assert(inventory.frame_reasons.size()==16);
        assert(inventory.frame_operation_keys.size()==8);
        // Binding consumes only the directory/catalogue, never raw event names.
        assert(reopens==0);
        assert(reopens<=8);
    }
    // Version operation binding only needs descriptors. It must not reopen
    // evicted event stores while indexing source/case/side identities.
    {
        using namespace perfsage::unit;
        SourceSet sources;
        sources.residency=std::make_shared<SourceResidency>(64,4);
        unsigned reopens=0;
        for(std::size_t i=0;i<64;++i) {
            auto store=std::make_shared<Store>();store->event_count=100+i;
            SourceEntry entry;entry.owner=store;entry.store=store.get();entry.residency_index=i;
            entry.descriptor=perfsage::facts::Object{{"source_id",std::to_string(i)},
                {"side",i%2?"baseline":"target"},{"test_case_name","case"},
                {"test_case_execution_id","execution"},{"status","observed"}};
            sources.entries.push_back(std::move(entry));
            sources.residency->add(i,store,[&,i]{++reopens;Store value;value.event_count=100+i;return value;});
        }
        const auto started=std::chrono::steady_clock::now();
        for(unsigned repeat=0;repeat<3;++repeat) {
            const auto inventory=operation_analysis::bind_jank_operations(sources,ScopePlan{},
                perfsage::facts::Object{},ControlView{});
            assert(inventory.operations.empty());
        }
        std::cout<<"metadata_binding sources=64 passes=3 reopens="<<reopens<<" elapsed_us="
                 <<std::chrono::duration_cast<std::chrono::microseconds>(
                     std::chrono::steady_clock::now()-started).count()<<std::endl;
        assert(reopens==0);
        using perfsage::facts::Array;
        using perfsage::facts::Object;
        Array locations;
        for(std::size_t i=0;i<64;++i)locations.emplace_back(Object{
            {"source_id",std::to_string(i)},{"start",0},{"end",100},{"unit","us"}});
        const Value metrics=Array{Object{{"metric_id","metric"},{"locations",locations}}};
        const auto associations=locate_probe_metrics(sources,metrics,ControlView{});
        assert(associations.items().size()==1);
        assert(associations.items()[0].at("locations").items().size()==64);
        for(std::size_t i=0;i<64;++i) {
            const auto& location=associations.items()[0].at("locations").items()[i];
            assert(location.at("source_id").text()==std::to_string(i));
            assert(location.at("status").text()=="matched");
        }
        // Sub-microsecond ranges collapse to empty intervals without opening a Store.
        const Value tiny=Array{Object{{"metric_id","tiny"},{"locations",Array{
            Object{{"source_id","0"},{"start",0},{"end",999}}}}}};
        const auto short_range=locate_probe_metrics(sources,tiny,ControlView{});
        assert(short_range.items()[0].at("status").text()=="missing_range");
        assert(reopens==0);
        ScopePlan demand_plan;demand_plan.frames=std::make_shared<FrameDirectory>();
        operation_analysis::apply_frame_detail_demand(demand_plan,sources,Object{},ControlView{});
        assert(reopens==0);
        // Explicit event access still reopens and protects the requested Store.
        const auto lease=sources.acquire(0);
        assert(reopens==1&&lease.store->event_count==100);
    }
    auto cache=std::make_shared<SourceResidency>(8,2);
    std::vector<std::shared_ptr<Store>> stores;
    std::vector<std::size_t> evicted;
    unsigned reopened=0;
    const auto watching=cache->observe(&evicted,[&](std::size_t index){evicted.push_back(index);});
    for(std::size_t i=0;i<3;++i) {
        auto store=std::make_shared<Store>();store->event_count=100+i;stores.push_back(store);
        cache->add(i,store,[&,i]{++reopened;Store s;s.event_count=100+i;return s;});
    }
    assert(stores[0]->event_count==0&&evicted==std::vector<std::size_t>{0});
    const auto* identity=stores[0].get();
    auto held=cache->pin(0);
    assert(reopened==1&&stores[0]->event_count==100&&stores[0].get()==identity);
    for(std::size_t i=3;i<8;++i) {
        auto store=std::make_shared<Store>();store->event_count=100+i;stores.push_back(store);
        cache->add(i,store,[&,i]{++reopened;Store s;s.event_count=100+i;return s;});
        assert(stores[0]->event_count==100); // Active borrowed rows cannot be evicted.
        std::size_t resident=0;for(const auto& s:stores)resident+=s->event_count!=0;
        assert(resident==2);
    }
    held.reset();
    {const auto pin=cache->pin(1);assert(stores[1]->event_count==101);}
    assert(stores[0]->event_count==0);
    // Active borrowers may temporarily exceed capacity. A subsequent hot pin
    // must trim the released excess without invalidating the remaining row.
    auto one=cache->pin(1),seven=cache->pin(7),zero=cache->pin(0);
    one.reset();seven.reset();
    {
        const auto repeated=cache->pin(0);
        std::size_t resident=0;for(const auto& s:stores)resident+=s->event_count!=0;
        assert(resident==2&&stores[0]->event_count==100);
    }
    // Failed verified reopening must propagate and leave no active lease.
    auto failing=std::make_shared<SourceResidency>(2,1);
    auto first=std::make_shared<Store>();first->event_count=1;
    failing->add(0,first,[]()->Store{throw std::runtime_error("fact asset integrity changed");});
    failing->add(1,std::make_shared<Store>(),[]{return Store();});
    try {failing->pin(0);assert(false);}catch(const std::runtime_error& error) {
        assert(std::string(error.what())=="fact asset integrity changed");
    }
    // A cancelled reopen must not count an unloaded slot as resident or leak
    // a lease. Retrying the same slot must restore and evict normally.
    auto retry=std::make_shared<SourceResidency>(3,1);
    auto restored=std::make_shared<Store>();restored->event_count=7;
    bool cancelled=true;
    unsigned attempts=0,notifications=0;
    retry->add(0,restored,[&]{
        ++attempts;
        if(cancelled)throw std::runtime_error("cancelled during reopen");
        Store result;result.event_count=7;return result;
    });
    auto other=std::make_shared<Store>();other->event_count=8;
    auto observer=retry->observe(&notifications,[&](std::size_t index){
        assert(index==0?restored->event_count==7:other->event_count==8);
        ++notifications;
    });
    retry->add(1,other,[]{Store result;result.event_count=8;return result;});
    try {retry->pin(0);assert(false);}catch(const std::runtime_error& error) {
        assert(std::string(error.what())=="cancelled during reopen");
    }
    assert(attempts==1&&restored->event_count==0&&other->event_count==8);
    cancelled=false;
    {const auto lease=retry->pin(0);assert(restored->event_count==7&&other->event_count==0);}
    assert(attempts==2&&notifications==2);
    observer.reset();
    {const auto lease=retry->pin(1);assert(restored->event_count==0&&other->event_count==8);}
    assert(notifications==2);
    // Re-registering an already loaded slot cannot inflate resident accounting.
    retry->add(1,other,[]{Store result;result.event_count=8;return result;});
    assert(other->event_count==8);
    auto many=std::make_shared<SourceResidency>(4000,4000);
    for(std::size_t index=0;index<4000;++index) {
        auto store=std::make_shared<Store>();store->event_count=1;
        many->add(index,store,[]{Store result;result.event_count=1;return result;});
    }
    const auto start=std::chrono::steady_clock::now();
    for(std::size_t index=0;index<50000;++index) {
        const auto lease=many->pin(index%4000);assert(lease);
    }
    std::cout<<"source_residency_hot_pin sources=4000 pins=50000 elapsed_us="
             <<std::chrono::duration_cast<std::chrono::microseconds>(
                 std::chrono::steady_clock::now()-start).count()<<'\n';
}
