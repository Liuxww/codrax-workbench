// PREPARED NOT RUN. Link against the exact new production objects, never include
// the implementation .cpp and never load an old DLL to accept these assertions.
#include "unit_startup_observations.h"
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Store;
using perfsage::facts::Function;
void require(bool value,const char* message) {if(!value)throw std::runtime_error(message);}
Value life(I end=1000) {
    return Array{Object{{"incarnation",1},{"start_ns",0},{"end_ns",end},
        {"start_line",1},{"end_line",end==210?22:2000},{"start_authority","sched_process_fork"}}};
}
Store facts(I declared_pid=1,I server_end=1000) {
    Store store;store.last=1000;store.processes={{1,1},{100,100}};
    store.names={{1,"system_server"},{100,"example.app"}};
    store.metadata["thread_lifecycles"]=Object{{"1",life(server_end)},{"100",life()}};
    Function launch;launch.set_start(100);launch.set_end(200);launch.line=10;launch.end_line=20;
    launch.tid=1;launch.finish=1;launch.pid=declared_pid;launch.set_name("launchingActivity#7");
    launch.cookie="0";launch.asynchronous=true;launch.closed=true;
    store.functions[1].push_back(launch);
    store.metadata["instant_markers"]=Array{Object{{"name","launchingActivity#7:completed-cold:example.app"},
        {"timestamp_ns",210},{"emitter_tid",1},{"process_id",1},{"source_line",21}}};return store;
}
Value calculation(I activation=150) {
    return Object{{"status","PARTIAL"},{"startups",Array{Object{{"startup_id","startup-one"},
        {"source_id","s"},{"start_ns",150},{"end_ns",190},{"application_name","example.app"},
        {"startup_platform","aosp"},{"observation",Object{{"main_thread_id",100},{"activation_ns",activation}}},
        {"first_frame_endpoint",Object{{"status","unknown"},{"presentation_claim",false}}}}}}};
}
StartupEvidenceOutput append(Store& store,Value& value) {
    SourceSet sources;SourceEntry source;source.store=&store;
    source.descriptor=Object{{"source_id","s"}};sources.entries.push_back(std::move(source));
    return append_startup_observations(sources,value,{},{});
}
const Value& evidence(const Value& value) {return value.at("startups").items()[0].at("startup_evidence");}
Value reference(const Value& value,const char* id="unit-one") {
    return Object{{"receipt",Object{{"unit_identity",id},{"payload",Object{{"startup_calculations",value}}}}},
        {"analysis",Object{{"startup_calculations",value}}}};
}
// Test fixture authority; production instead reuses reducer seen/map nodes.
struct FixtureUnits {
    struct Node {const Value* ref;Node* next=nullptr;};
    std::map<std::string,Node> unique;Node* first=nullptr;Node* last=nullptr;
    explicit FixtureUnits(const Array& refs) {
        for(const auto& ref:refs) {
            const auto id=ref.at("receipt").at("unit_identity").text();
            const auto inserted=unique.emplace(id,Node{&ref,nullptr});
            if(!inserted.second) {
                require(inserted.first->second.ref->json()==ref.json(),"conflicting fixture duplicate");continue;
            }
            auto* node=&inserted.first->second;if(last)last->next=node;else first=node;last=node;
        }
    }
    StartupEvidenceUnits view()const {
        return {first,unique.size(),
            [](const void* node)->const Value* {return static_cast<const Node*>(node)->ref;},
            [](const void* node)->const void* {return static_cast<const Node*>(node)->next;}};
    }
};
void run(const std::string& name) {
    if(name=="positive"||name=="wrong-async-pid"||name=="activation-at-end"||name=="outcome-at-exit"||name=="span-at-exit") {
        auto store=facts(name=="wrong-async-pid"?999:1,name=="outcome-at-exit"?210:1000);
        if(name=="span-at-exit") {
            // A closed synchronous span may end exactly at the app exit; this
            // must not be broken by the stricter instantaneous outcome check.
            store.metadata["thread_lifecycles"]["100"]=life(190);
            Function stage;stage.tid=100;stage.pid=100;stage.set_start(150);stage.set_end(190);
            stage.line=30;stage.end_line=31;stage.closed=true;stage.set_name("ActivityThreadMain");
            store.functions[100].push_back(stage);
        }
        auto value=calculation(name=="activation-at-end"?200:150);const auto before=value;
        append(store,value);
        require(evidence(value).at("launch_measurement").at("status").text()==
            (name=="positive"||name=="span-at-exit"?"observed":"unknown"),"PID/half-open point failed");
        if(name=="span-at-exit")require(evidence(value).at("pre_main").at("status").text()=="observed","legal span endpoint rejected");
        require(legacy_startup_calculations(value).json()==before.json(),"legacy fields changed");
    } else if(name=="premain-clipped"||name=="presentation-clipped") {
        auto store=facts();auto value=calculation();const auto before=value;
        if(name=="premain-clipped")for(I n=0;n<5;++n) {
            Function stage;stage.tid=100;stage.pid=100;stage.set_start(20+2*n);stage.set_end(21+2*n);
            stage.line=30+2*n;stage.end_line=31+2*n;stage.closed=true;stage.set_name("ActivityThreadMain");
            store.functions[100].push_back(stage);
        } else value["startups"].items()[0]["observation"]["presentation_validation"]=
            Object{{"frames",Array{Object{{"layers",Array(33,Value::object())}}}}};
        const auto legacy=legacy_startup_calculations(value);const auto output=append(store,value);
        const auto part=name=="premain-clipped"?"pre_main":"first_present_endpoint";
        require(!std::get<bool>(evidence(value).at(part).at("complete").data),"part clipping hidden");
        require(!std::get<bool>(evidence(value).at("complete").data),"attachment clipping hidden");
        require(!std::get<bool>(output.summary.at("complete").data),"unit clipping hidden");
        const Array refs{reference(value)};FixtureUnits unique(refs);auto global=legacy;
        const auto merged=merge_startup_observations(unique.view(),global,{}, {},StartupEvidenceProof::source_disjoint_units_verified);
        require(!std::get<bool>(merged.summary.at("complete").data),"global clipping hidden");
        require(legacy_startup_calculations(value).json()==legacy.json(),"legacy fields changed");
    } else if(name=="duplicate-units") {
        auto store=facts();auto value=calculation();append(store,value);const auto ref=reference(value);
        const Array one_ref{ref},many_refs(8193,ref);FixtureUnits one(one_ref),many(many_refs);
        require(one.unique.size()==1&&many.unique.size()==1,"fixture authority not unique");
        auto a=calculation(),b=calculation();
        const auto x=merge_startup_observations(one.view(),a,{}, {},StartupEvidenceProof::source_disjoint_units_verified);
        const auto y=merge_startup_observations(many.view(),b,{}, {},StartupEvidenceProof::source_disjoint_units_verified);
        require(x.summary.at("retained").integer()==1&&y.summary.at("retained").integer()==1,"replay lost attachment");
        require(a.json()==b.json(),"duplicate replay changed optional result");
    } else if(name=="collector-legacy"||name=="collector-unavailable"||name=="collector-exhausted"||name=="collector-positive") {
        auto store=facts();auto value=calculation();
        if(name!="collector-legacy")append(store,value);
        const auto ref=reference(value);StartupEvidenceUnitCollector collector;
        const auto proof=name=="collector-unavailable"?StartupEvidenceHostBudgetProof::unavailable:
            StartupEvidenceHostBudgetProof::complete_prior_verified;
        collector.capture(ref,name=="collector-exhausted"?EvidenceMemoryReservation{8*1024*1024,256*1024}:EvidenceMemoryReservation{}, {},proof);
        const auto view=collector.view();
        require(view.recorded==(name!="collector-legacy"),"legacy misclassified as recorded");
        require(view.count==(name=="collector-positive"?1u:0u),"unpaid table allocated or paid ref lost");
        require((collector.reservation().derived_bytes>0)==(name=="collector-positive"),"table reservation not coupled to real allocation");
        auto global=calculation();const auto output=merge_startup_observations(view,global,collector.reservation(), {},StartupEvidenceProof::source_disjoint_units_verified);
        if(name=="collector-legacy")require(output.summary.null(),"legacy gained audit fields");
        else require(output.summary.at("retained").integer()==(name=="collector-positive"?1:0),"host grant result wrong");
    } else if(name=="bounded-discovery"||name=="discovery-cancel") {
        auto value=calculation();auto& entries=value["startups"].items();
        const auto row=entries[0];entries.assign(8193,row);
        const Array refs{reference(value)};FixtureUnits unique(refs);auto global=calculation();
        std::uint32_t stop=name=="discovery-cancel"?1:0;bool cancelled=false;
        try {
            const auto result=merge_startup_observations(unique.view(),global,{},ControlView{&stop,1},StartupEvidenceProof::source_disjoint_units_verified);
            require(!std::get<bool>(result.summary.at("complete").data),"clipped recorded probe claimed complete");
            require(result.summary.at("retained").integer()==0,"unseen evidence invented");
        } catch(const std::runtime_error&) {cancelled=true;}
        require(cancelled==(name=="discovery-cancel"),"cancellation semantics changed");
    } else throw std::runtime_error("unknown case");
}
int main(int argc,char** argv) {
    if(argc!=2)return 2;
    try{run(argv[1]);std::cout<<argv[1]<<": PASS\n";return 0;}
    catch(const std::exception& e){std::cerr<<argv[1]<<": FAIL: "<<e.what()<<'\n';return 1;}
}
