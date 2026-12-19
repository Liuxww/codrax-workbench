#include "analysis_unit_contract.h"
#include "unit_clock.h"
#include "unit_operations_detail.h"
#include "analysis_evidence.h"
#include <algorithm>
#include <cassert>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>

using namespace perfsage::unit;
using V=perfsage::facts::Value;using O=perfsage::facts::Object;using A=perfsage::facts::Array;
using I=std::int64_t;

void verify_builder_finalization(){
    perfsage::facts::Builder builder;I line=0;
    const auto emit=[&](I stamp,I tid,const char* kind,perfsage::facts::Fields fields){
        builder.consume({stamp,tid,0,++line,kind,"worker","",std::move(fields)});
    };
    // Same-timestamp receive precedes send in source order. Pairing sorts sends
    // first without modifying the public event sequence or copying its rows.
    emit(10,2,"binder_transaction_received",{{"transaction","7"}});
    emit(10,1,"binder_transaction",{{"transaction","7"},{"dest_proc","2"},{"dest_thread","2"}});
    emit(20,1,"binder_transaction",{{"transaction","7"}});
    emit(21,2,"binder_transaction_received",{{"transaction","7"}});
    emit(30,1,"binder_transaction",{{"transaction","8"}});
    emit(31,1,"binder_transaction",{{"transaction","8"}});
    emit(32,2,"binder_transaction_received",{{"transaction","8"}});
    emit(40,1,"binder_transaction",{{"transaction","9"}});
    // Append buffers and discarded-marker tails must not remain reserved for
    // the complete query lifetime. Compare resource ownership and fact values.
    builder.store.states[77].reserve(8192);
    builder.store.states[77].push_back({0,10000,1,2,0,0});
    builder.store.functions[77].reserve(8192);
    perfsage::facts::Function function;function.set_start(0);function.set_end(10000);function.tid=77;
    function.name="retained";function.closed=true;builder.store.functions[77].push_back(function);
    builder.store.wakes[77].reserve(8192);
    builder.store.wakes[77].push_back({5,1,77,0,1,2,0,0,false});
    builder.store.timelines["priorities"][77].reserve(8192);
    builder.store.timelines["priorities"][77].push_back({5,10,0,1,0});
    builder.finish({{1,"sender"},{2,"receiver"}},{{1,1},{2,2}});
    const auto& store=builder.store;
    assert(store.states.at(77).capacity()<8192&&store.states.at(77).size()==1);
    assert(store.states.at(77)[0].start()==0&&store.states.at(77)[0].end()==10000);
    assert(store.functions.at(77).capacity()<8192&&store.functions.at(77).size()==1);
    assert(store.functions.at(77)[0].name=="retained"&&store.functions.at(77)[0].parent==-1);
    assert(store.wakes.at(77).capacity()<8192&&store.wakes.at(77)[0].wakee==77);
    assert(store.timelines.at("priorities").at(77).capacity()<8192);
    assert(store.timelines.at("priorities").at(77)[0].a()==10);
    const auto events=store.event_rows("binder_events");
    assert(events.size()==8&&events[0].at("event").text()=="binder_transaction_received");
    const auto& paired=store.metadata.at("binder_pairs");
    const auto pairs=store.event_rows("binder_pairs");
    assert(pairs.size()==2);
    assert(pairs[0].at("start_ns").integer()==10&&pairs[0].at("end_ns").integer()==10);
    assert(pairs[0].at("evidence_lines").items()[0].integer()==2);
    assert(pairs[0].at("evidence_lines").items()[1].integer()==1);
    assert(pairs[1].at("start_ns").integer()==20&&pairs[1].at("end_ns").integer()==21);
    assert(paired.at("ambiguous").items().size()==3);
}

void verify_export_supplement(const char* database,const char* raw_path){
    const V descriptor=O{{"source_id","export"},{"path",raw_path},{"capture_name","record_20261016080000@1.sys"},
        {"format","openharmony_sys"},{"sha256","frozen"},{"side","target"},{"status","observed"}};
    V asset=O{{"source_id","export"},{"path",database},{"format","openharmony_sys_export"},
        {"sha256","frozen"},{"trace_streamer_identity",A{"export/1","tool","digest"}},
        {"cache_directory",std::string(database)+".facts"},
        {"source_supplement",O{{"source_id","export"},{"path",raw_path},{"format","openharmony_sys"},{"sha256","frozen"}}}};
    const V policy=O{{"budgets",O{{"max_trace_bytes",10000000},{"max_events",10000}}}};
    auto loaded=load_sources(A{descriptor},A{asset},policy,ControlView{});
    if(!loaded.entries[0].store)throw std::runtime_error(loaded.entries[0].descriptor.json());
    const auto& store=*loaded.entries[0].store;
    const auto& families=store.metadata.at("fact_family_coverage").at("families");
    assert(std::get<bool>(families.at("clock_sync").at("complete").data));
    assert(families.at("file_io").at("status").text()=="unavailable");
    assert(store.metadata.at("async_marker_endpoints").items().size()==2);
    assert(store.function_rows(100).size()==1); // no second raw function projection
    assert(store.function_rows(100)[0].line==0); // Valid official IDs are zero based.
    assert(store.state_rows(100)[0].line()==0);
    assert(store.point_rows("priorities",100)[0].line()==0);
    assert(store.metadata.at("first_observed_event_ns").integer()==1000000101);
    assert(loaded.entries[0].descriptor.at("clock_alignment").at("origin").text()=="trace_event_clock_sync");
    const auto restored=load_sources(A{descriptor},A{loaded.entries[0].recovery_asset},policy,ControlView{});
    assert(restored.entries[0].store);
    assert(restored.entries[0].store->function_rows(100)[0].line==0);
    assert(restored.entries[0].store->state_rows(100)[0].line()==0);
    assert(restored.entries[0].store->metadata.at("async_marker_endpoints").items().size()==2);
    const auto filemaps=restored.entries[0].store->event_rows("filemap_events");
    assert(filemaps.size()==1&&filemaps[0].at("ino").null());
    assert(filemaps[0].at("ino_text").text()=="0xfedcba9876543210");
    assert(filemaps[0].at("source_reference").text()=="sys_byte_offset");
    perfsage::analysis::IoSourceIndex io_index(*restored.entries[0].store);
    perfsage::analysis::EvidencePacket packet(*restored.entries[0].store,100,1000000000,1060000000,
        {},{},{},0,{{1000000000,1060000000}},true,nullptr,&io_index);
    std::int64_t io_rows[4]={0,1,500000,0};PerfsageFrameOutput frame{};frame.java_index=-1;
    frame.auxiliary_columns[3]=io_rows;frame.auxiliary_sizes[3]=4;
    const auto projection=packet.project(frame);
    assert(projection.at("io_files").items()[0].at("file").text()=="dev 260:132 ino 0xfedcba9876543210");
    assert(restored.entries[0].descriptor.at("clock_alignment").json()==loaded.entries[0].descriptor.at("clock_alignment").json());
    asset["source_supplement"]["sha256"]="foreign";
    loaded=load_sources(A{descriptor},A{asset},policy,ControlView{});
    assert(!loaded.entries[0].store&&loaded.entries[0].descriptor.at("status").text()=="failed");
}

void verify_marker_field_ownership(){
    using namespace perfsage::facts;
    for(int mode=0;mode<3;++mode) {
        Builder builder;builder.catalogue_only=mode==1;builder.selected_windows=mode==2;
        builder.windows={{0,20000}};I line=0;
        const auto emit=[&](I stamp,I tid,std::string body) {
            builder.consume({stamp*1000,tid,0,++line,"print","app",std::move(body),{}});
        };
        const auto child=std::string(160,'x')+"|pipe|Mnot-a-tag";
        emit(1,10,"B|+10|outer");
        emit(2,10,"B|10||M0538");
        emit(3,10,"B|10|"+child);
        emit(4,10,"E|arbitrary|M17");
        emit(5,10,"E");
        emit(6,10,"E|I42");
        const std::string start="S|10|async|cookie|with|pipes|M7";
        const std::string end="F|10|async|cookie|with|pipes|I7";
        emit(7,10,start);emit(8,20,end);
        emit(9,10,"C|10|counter|extra|M2");
        emit(10,10," \ttrace_event_clock_sync: realtime_ts=1234\r\n");
        emit(11,10,"B|10|unfinished");
        // Borrowed event fields must survive neither consume nor a later event.
        // Persisted names/cookies/raw evidence must retain their owned bytes.
        builder.finish({{10,"app"},{20,"worker"}},{{10,10},{20,10}});
        const auto& functions=builder.store.function_rows(10);
        const auto find=[&](const std::string& name)->const Function& {
            const auto row=std::find_if(functions.begin(),functions.end(),[&](const auto& f){return f.name==name;});
            assert(row!=functions.end());return *row;
        };
        assert(functions.size()==3);
        assert(find("outer").start()==1000&&find("outer").end()==6000&&find("outer").closed);
        assert(find(child).start()==3000&&find(child).end()==4000&&find(child).closed);
        assert(find(child).parent>=0&&functions.at(std::size_t(find(child).parent)).name=="outer");
        const auto& async=find("async");
        assert(async.start()==7000&&async.end()==8000&&async.finish==20&&async.asynchronous);
        assert(async.cookie=="cookie|with|pipes");
        assert(std::none_of(functions.begin(),functions.end(),[](const auto& f){return f.name=="unfinished";}));
        assert(builder.store.open_markers==1);
        assert(builder.store.metadata.at("ignored_empty_marker_count").integer()==1);
        const auto& raw=builder.store.metadata.at("async_marker_endpoints").items();
        if(builder.catalogue_only) {
            assert(raw.empty());
            assert(builder.store.metadata.at("catalogue_async_endpoint_count").integer()==2);
        } else {
            assert(raw.size()==2&&raw[0].at("body").text()==start&&raw[1].at("body").text()==end);
        }
        assert(builder.store.compact_events("instant_markers"));
        const auto instant=builder.store.event_rows("instant_markers");
        assert(instant.size()==1&&instant[0].at("name").text()=="counter|extra");
        assert(builder.store.metadata.at("clock_sync_points").items().size()==1);
        assert(builder.store.metadata.at("clock_sync_points").items()[0].at("unix_ns").integer()==1234000000);
    }
    for(const auto* body:{"B|bad|name","B|-1|name","S|10|name","F|10||cookie","C|bad|counter","E"}) {
        Builder builder;builder.consume({1,10,0,1,"print","app",body,{}});
        assert(builder.store.quality_count==1);
    }
    Builder overflow;bool rejected=false;
    try{overflow.consume({1,10,0,1,"print","app","B|9223372036854775808|name",{}});}
    catch(const std::runtime_error&){rejected=true;}
    assert(rejected);
}

int main(int argc,char** argv){
    verify_marker_field_ownership();
    verify_builder_finalization();
    if(argc==3)verify_export_supplement(argv[1],argv[2]);
    perfsage::facts::Store facts;facts.first=1000000101;
    const V descriptor=O{{"capture_name","record_20261016080000@99999999999999.sys"}};
    const auto alignment=source_clock_alignment(descriptor,facts);
    assert(alignment.at("status").text()=="aligned");
    assert(alignment.at("origin").text()=="filename_and_first_observed_event");
    assert(alignment.at("uncertainty_ns").integer(-1)==0);
    const I unix_ns=1792108800000000000LL; // 2026-10-16 00:00:00 UTC
    assert(alignment.at("offset_ns").integer()==unix_ns-facts.first);
    assert(source_clock_alignment(O{{"path","no-date@20261016080000.sys"}},facts).at("status").text()=="wall_clock_anchor_missing");
    assert(source_clock_alignment(O{{"path","20260230080000@1.sys"}},facts).at("status").text()=="wall_clock_anchor_missing");
    assert(source_clock_alignment(O{{"path","20261016080000_20261017080000@1.sys"}},facts).at("status").text()=="wall_clock_anchor_missing");
    facts.metadata["clock_sync_points"]=A{O{{"trace_ns",100},{"unix_ns",1000},{"uncertainty_ns",9}},
        O{{"trace_ns",200},{"unix_ns",1105},{"uncertainty_ns",9}}};
    auto sync=source_clock_alignment(descriptor,facts);
    assert(sync.at("offset_ns").integer()==905&&sync.at("uncertainty_ns").integer()==4);
    facts.metadata["clock_sync_points"].push(O{{"trace_ns",300},{"unix_ns",5000},{"uncertainty_ns",0}});
    assert(source_clock_alignment(descriptor,facts).at("status").text()=="conflicting_sync_points");

    const auto root=std::filesystem::temp_directory_path()/"native-main-fixtures"/
        ("codrax-native-source-test-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    std::filesystem::create_directories(root);
    try {
        A descriptors,assets,operations;
        for(int execution=1;execution<=3;++execution){
            const auto path=root/("record_20261016080000@"+std::to_string(execution)+".ftrace");
            std::ofstream stream(path,std::ios::binary);
            stream<<"com.example.demo-100 ( 100) [000] .... 1.000000101: print: B|100|Choreographer#doFrame 7\n"
                  <<"com.example.demo-100 ( 100) [000] .... 1.050000101: print: E\n";stream.close();
            const auto id="source-"+std::to_string(execution);
            V source=O{{"source_id",id},{"path",path.u8string()},{"format","text_ftrace"},{"status","observed"},
                {"sha256","synthetic-immutable"},{"side","target"},{"test_case_name","same-case"},
                {"test_case_execution_id",std::to_string(execution)}};
            descriptors.push_back(source);source["cache_directory"]=(root/id).u8string();assets.push_back(source);
            operations.emplace_back(O{{"source_id",id},{"side","target"},{"time_domain","unix"},
                {"start_us",unix_ns/1000},{"end_us",unix_ns/1000+60000},{"application","com.example.demo"},
                {"test_case_name","same-case"},{"test_case_execution_id",std::to_string(execution)},
                {"operation_id","open"},{"operation_index",0},{"operation_name","open"}});
        }
        // Some tools encode integral Unix microseconds as JSON floating values.
        operations[1]["start_us"]=static_cast<double>(unix_ns/1000);
        operations[1]["end_us"]=static_cast<double>(unix_ns/1000+60000);
        const V policy=O{{"budgets",O{{"max_trace_bytes",10000000},{"max_events",10000}}},
            {"jank_detection",O{{"mode","frame_duration"},{"frame_duration_ms",33.3},{"refresh_hz",60}}}};
        auto sources=load_sources(V(descriptors),V(assets),policy,ControlView{});
        assert(sources.entries.size()==3);
        for(const auto& source:sources.entries){
            assert(source.store&&source.descriptor.at("clock_alignment").at("status").text()=="aligned");
            assert(source.recovery_asset.at("fact_generation").integer()==4);
        }
        V budget_policy=policy;
        budget_policy["max_events"]=1; // Narrow-client fallback must not shadow the run budget.
        budget_policy["budgets"]["max_events_per_trace"]=2;
        auto budget_sources=load_sources(V(descriptors),V(assets),budget_policy,ControlView{});
        assert(budget_sources.entries[0].store);
        budget_policy["budgets"]["max_events_per_trace"]=1;
        budget_sources=load_sources(V(descriptors),V(assets),budget_policy,ControlView{});
        assert(!budget_sources.entries[0].store);
        assert(budget_sources.entries[0].descriptor.at("error").text().find("budget")!=std::string::npos);
        budget_policy["budgets"]["max_events_per_trace"]=2;
        budget_policy["budgets"]["max_trace_bytes"]=1;
        budget_sources=load_sources(V(descriptors),V(assets),budget_policy,ControlView{});
        assert(!budget_sources.entries[0].store);
        auto plan=plan_scopes(sources,O{{"kind","trace"}},policy,ControlView{});
        auto inventory=operation_analysis::bind_jank_operations(sources,plan,
            V(O{{"local_scopes",operations}}),ControlView{});
        assert(inventory.operations.size()==3);
        for(const auto& operation:inventory.operations){
            assert(operation.start_ns&&*operation.start_ns==1000000101);
            assert(operation.end_ns&&*operation.end_ns==1060000101);
        }
        assert(inventory.frame_operation_keys.size()==3);
        for(const auto& key:inventory.frame_operation_keys)assert(!inventory.operation_key(key.first).empty());
        auto foreign=operations;foreign[0]["source_id"]="foreign";
        const auto rejected=operation_analysis::bind_jank_operations(sources,plan,
            V(O{{"local_scopes",foreign}}),ControlView{});
        bool foreign_unresolved=false;
        for(const auto& operation:rejected.operations)
            if(operation.source_id=="foreign")foreign_unresolved=operation.status=="source_unresolved";
        assert(foreign_unresolved);
        // Missing/conflicting clocks cannot be silently mapped into a normal operation.
        sources.entries[1].descriptor["clock_alignment"]=O{{"status","conflicting_sync_points"}};
        inventory=operation_analysis::bind_jank_operations(sources,plan,V(O{{"local_scopes",operations}}),ControlView{});
        assert(!inventory.operations[1].start_ns&&!inventory.operations[1].end_ns);
    }catch(...){std::filesystem::remove_all(root);throw;}
    std::filesystem::remove_all(root);
    std::cout<<"native main source adaptation tests passed\n";
}
