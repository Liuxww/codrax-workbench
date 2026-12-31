#include "analysis_unit_contract.h"
#include "unit_clock.h"
#include "unit_operations_detail.h"
#include "analysis_evidence.h"
#include "resource_measurement_index.h"
#include "trace_lexer_line.h"
#include "window_source_index.h"
#include <cstdio>
#ifdef _WIN32
#include <io.h>
#endif
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>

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
    emit(41,2,"binder_transaction_received",{{"transaction","7"}});
    // Append buffers and discarded-marker tails must not remain reserved for
    // the complete query lifetime. Compare resource ownership and fact values.
    builder.store.states[77].reserve(8192);
    builder.store.states[77].push_back({0,10000,1,2,0,0});
    builder.store.functions[77].reserve(8192);
    perfsage::facts::Function function;function.set_start(0);function.set_end(10000);function.tid=77;
    function.set_name("retained");function.closed=true;builder.store.functions[77].push_back(function);
    builder.store.wakes[77].reserve(8192);
    builder.store.wakes[77].push_back({5,1,77,0,1,2,0,0,false});
    builder.store.timelines["priorities"][77].reserve(8192);
    builder.store.timelines["priorities"][77].push_back({5,10,0,1,0});
    builder.finish({{1,"sender"},{2,"receiver"}},{{1,1},{2,2}});
    const auto& store=builder.store;
    assert(store.states.at(77).capacity()<8192&&store.states.at(77).size()==1);
    assert(store.states.at(77)[0].start()==0&&store.states.at(77)[0].end()==10000);
    assert(store.functions.at(77).capacity()<8192&&store.functions.at(77).size()==1);
    assert(store.functions.at(77)[0].name()=="retained"&&store.functions.at(77)[0].parent==-1);
    assert(store.wakes.at(77).capacity()<8192&&store.wakes.at(77)[0].wakee==77);
    assert(store.timelines.at("priorities").at(77).capacity()<8192);
    assert(store.timelines.at("priorities").at(77)[0].a()==10);
    const auto events=store.event_rows("binder_events");
    assert(events.size()==9&&events[0].at("event").text()=="binder_transaction_received");
    const auto& paired=store.metadata.at("binder_pairs");
    const auto pairs=store.event_rows("binder_pairs");
    assert(pairs.size()==2);
    assert(pairs[0].at("start_ns").integer()==10&&pairs[0].at("end_ns").integer()==10);
    assert(pairs[0].at("evidence_lines").items()[0].integer()==2);
    assert(pairs[0].at("evidence_lines").items()[1].integer()==1);
    assert(pairs[1].at("start_ns").integer()==20&&pairs[1].at("end_ns").integer()==21);
    const auto& ambiguous=paired.at("ambiguous").items();
    assert(ambiguous.size()==4&&ambiguous[0].at("sends").integer()==2);
    assert(ambiguous[1].at("sends").integer()==0&&ambiguous[1].at("receive_line").integer()==9);
    assert(ambiguous[2].at("send_lines").json()=="[5,6]"&&ambiguous[3].at("send_lines").json()=="[8]");
}

void verify_wait_and_event_order(){
    using namespace perfsage::facts;
    Builder builder;
    auto& states=builder.store.states[10];
    states.emplace_back(6000000,7000000,30,31,-1,4);
    states.emplace_back(1000000,5001000,10,11,-1,4);
    states.emplace_back(4000000,5000000,20,21,-1,4);
    for(I line=1;line<=4;++line)
        builder.consume({5000000,10,0,line,"sched_blocked_reason","main","raw "+std::to_string(line),
            {{"pid","10"},{"caller","io_schedule"},{"io_wait",line==1?"1":"0"}}});
    builder.finish({},{});
    const auto reasons=builder.store.blocked_rows(10);
    // Containment wins over proximity. At the exclusive end, starts at
    // exactly +/-1ms are eligible and the source line breaks the tie.
    assert(reasons.size()==4&&reasons[0].at("wait_start_line").integer()==10);
    assert(states[1].kind==5&&reasons[0].at("caller").text()=="io_schedule");
    assert(reasons[1].at("wait_start_line").integer()==20&&states[2].kind==4);
    assert(reasons[2].at("wait_start_line").integer()==30);
    assert(reasons[3].at("wait_start_ns").null()&&reasons[3].at("raw").text()=="raw 4");

    CompactRows rows;
    rows.append(O{{"time",20},{"tag","first"}});
    rows.append(O{{"extra",1},{"time",10},{"tag","other"}});
    rows.append(O{{"time",20},{"tag","second"}});
    rows.append(O{{"time",V()},{"tag","null"}});
    rows.sort("time");
    assert(rows.field(0,"tag").text()=="null"&&rows.field(1,"tag").text()=="other");
    assert(rows.field(2,"tag").text()=="first"&&rows.field(3,"tag").text()=="second");
}

void verify_marker_order(){
    perfsage::facts::Builder builder;I line=0;
    const auto emit=[&](I tid,I us,const char* body,I cpu=0){
        builder.consume({us*1000,tid,cpu,++line,"print","app",body,{}});
    };
    emit(10,1,"B|10|parent");emit(10,2,"B|10|child");emit(10,3,"E");emit(10,4,"E");
    emit(10,4,"B|10|sibling");emit(10,5,"E");
    emit(20,6,"S|20|async|1");emit(20,7,"B|20|open");emit(20,8,"B|20|kept");
    emit(20,9,"E");emit(21,10,"F|20|async|1");
    emit(20,11,"S|20|async|1");emit(21,12,"F|20|async|1");
    emit(30,15,"B|30|later");emit(30,16,"E");
    emit(30,13,"B|30|earlier",1);emit(30,14,"E",1);
    builder.finish({},{});
    const auto& ordered=builder.store.function_rows(10);
    assert(ordered.size()==3&&ordered[0].name()=="parent"&&ordered[1].parent==0);
    assert(ordered[2].name()=="sibling"&&ordered[2].parent==-1);
    const auto& mixed=builder.store.function_rows(20);
    assert(builder.store.open_markers==1&&mixed.size()==3);
    assert(mixed[0].asynchronous&&mixed[0].finish==21&&mixed[0].start()==6000);
    assert(mixed[1].name()=="kept"&&mixed[1].parent==-1&&mixed[2].start()==11000);
    const auto& reordered=builder.store.function_rows(30);
    assert(reordered.size()==2&&reordered[0].name()=="earlier"&&reordered[1].name()=="later");
}

void verify_packed_states(){
    using perfsage::facts::State;
    static_assert(sizeof(State)<=24,"scheduler row grew beyond the packed layout");
    constexpr I segment=(I{1}<<32)*1000;
    State short_row(segment+1999,segment+3999,0,UINT32_MAX,253,1);
    assert(!short_row.is_wide()&&short_row.cpu()==253&&short_row.line()==0&&short_row.end_line()==UINT32_MAX);
    assert(short_row.start()==segment+1000&&short_row.end()==segment+3000);
    State cross(segment-1000,segment+2000,12,13,-1,3);
    assert(cross.is_wide()&&cross.start()==segment-1000&&cross.end()==segment+2000);
    State copied=cross;
    cross.set_end(segment-1);
    assert(!cross.is_wide()&&cross.end()==segment-1000&&cross.cpu()==-1);
    assert(copied.is_wide()&&copied.end()==segment+2000&&copied.kind==3);
    short_row=copied;
    copied.set_end(INT64_MAX);
    assert(copied.end()==INT64_MAX/1000*1000&&short_row.end()==segment+2000);
    State wide(1000,2000,INT64_MAX,INT64_MAX-1,INT64_MAX,4);
    std::vector<State> rows;
    rows.push_back(std::move(wide));rows.push_back(short_row);rows.push_back(cross);
    std::swap(rows[0],rows[2]);
    assert(!rows[0].is_wide()&&rows[1].line()==12&&rows[1].end_line()==13);
    assert(rows[2].cpu()==INT64_MAX&&rows[2].line()==INT64_MAX&&rows[2].end_line()==INT64_MAX-1);
    rows[2]=rows[0];
    assert(!rows[2].is_wide()&&rows[2].kind==3&&rows[2].cpu()==-1);
}

void verify_resource_index_blocks(){
    using Index=perfsage::analysis::ResourceMeasurementIndex;
    perfsage::facts::Store store;
    auto& calls=store.functions[10];
    // Three blocks, including a partial tail. Reverse insertion and repeated
    // starts exercise original ordinal order independently of tree traversal.
    for(I i=34;i>=0;--i){
        const auto start=(i/2)*10000,end=i==0?300000:start+5000;
        store.append_event("cpu_idle_intervals",O{{"start_ns",start},{"end_ns",end}});
        calls.emplace_back(start,end,1,2,10,-1,10,-1,"call","",i==17,i!=16);
    }
    Index index(store);
    std::uint32_t cancelled=1;
    bool stopped=false;
    try{index.select_functions(10,0,1000,&cancelled);}catch(const std::runtime_error&){stopped=true;}
    assert(stopped);
    for(I t=0;t<310000;t+=5000){
        std::vector<std::size_t> all,functions;
        for(std::size_t i=0;i<calls.size();++i){
            const auto& row=calls[i];
            if(row.start()>=t+10000||row.end()<=t)continue;
            all.push_back(i);
            if(row.closed&&!row.asynchronous)functions.push_back(i);
        }
        const auto hits=index.select(Index::idle,{{t,t+6000},{t+5000,t+10000}},nullptr);
        assert(hits.positions==all);
        assert(index.select_functions(10,t,t+10000,nullptr).positions==functions);
    }
}

void verify_sparse_function_and_evidence(){
    using namespace perfsage::facts;
    Function retained;
    {
        Builder catalogue;
        catalogue.catalogue_only=true;
        for(I i=0;i<2;++i) {
            catalogue.consume({1000+i*2000,10,0,1+i*2,"print","task","B|10|shared catalogue marker",{}});
            catalogue.consume({2000+i*2000,10,0,2+i*2,"print","task","E",{}});
        }
        catalogue.finish({},{});
        auto& calls=catalogue.store.functions.at(10);
        assert(calls.size()==2 && &calls[0].name()==&calls[1].name());
        assert(calls[0].line!=calls[1].line&&calls[0].end()!=calls[1].end());
        retained=calls[0];
        calls[1].set_name("different");
        assert(calls[0].name()=="shared catalogue marker");
    }
    assert(retained.name()=="shared catalogue marker");

    static_assert(sizeof(FunctionCookie)==sizeof(void*));
    Function original;
    assert(original.cookie.empty()&&original.cookie=="");
    original.cookie="0|exact";
    Function copied=original;
    original.cookie="";
    assert(original.cookie.empty()&&copied.cookie.rfind("0|",0)==0);
    const V projected=O{{"cookie",copied.cookie}};
    assert(projected.at("cookie").text()=="0|exact");
    const auto large=std::string(160,'x');
    copied.cookie=large;
    std::vector<Function> functions;
    functions.push_back(std::move(copied));
    functions.push_back(original);
    std::swap(functions[0],functions[1]);
    assert(functions[0].cookie.empty()&&functions[1].cookie==large);

    CompactRows rows;
    const V mixed=O{{"time",20},{"first",A{I(INT64_MIN),I(INT64_MAX)}},{"second",A{7,7}},
                    {"other",A{true,9}},{"empty",A{}},{"label","keep"}};
    const V earlier=O{{"time",10},{"first",A{3,4}}};
    rows.append(mixed);
    rows.append(mixed);
    rows.replace_last(earlier);
    rows.append(O{{"time",20},{"second",A{1,2}}});
    rows.sort("time");
    assert(rows.project(0).json()==earlier.json()&&rows.project(1).json()==mixed.json());
    assert(rows.field(2,"second").json()=="[1,2]"&&rows.field(2,"first").null());
    auto detached=rows.field(1,"first");detached.items()[0]=0;
    assert(rows.field(1,"first").items()[0].integer()==INT64_MIN);
}

void verify_compact_storage(const std::filesystem::path& root){
    using namespace perfsage::facts;
    Builder builder;
    builder.consume({1000,10,0,1,"print","task","B|10|function after wire metadata",{}});
    builder.consume({2000,10,0,2,"print","task","E",{}});
    builder.consume({3000,10,0,3,"print","task","S|10|async|0|long-raw-cookie-token",{}});
    builder.consume({4000,11,0,4,"print","receiver","F|10|async|0|long-raw-cookie-token",{}});
    builder.consume({5000,10,0,5,"binder_transaction","task","",{{"transaction","111"}}});
    builder.consume({6000,11,0,6,"binder_transaction_received","receiver","",{{"transaction","111"}}});
    auto& store=builder.store;
    const auto event=[](I i){
        return V(O{{"timestamp_ns",i*1000},{"dev","1:2"},{"ino_text",std::string(60,'x')+std::to_string(i)}});
    };
    for(I i=0;i<257;++i)store.append_event("filemap_events",event(i));
    constexpr I segment=(I{1}<<32)*1000;
    store.states[10].emplace_back(1000,2000,1,2,-1,2);
    store.states[10].emplace_back(segment-1000,segment+1000,1,2,254,1);
    const V scalars=O{{"a",V()},{"b",false},{"c",true},{"d",0},{"e",255},{"f",256},
        {"g",65535},{"h",65536},{"i",I(UINT32_MAX)},{"j",I(UINT32_MAX)+1},
        {"k",I(INT64_MIN)},{"l",I(INT64_MAX)},{"m",-0.0},{"n",1.25},{"z","label"}};
    const V nested=O{{"start_ns",1000},{"first",A{1,2}},{"second",O{{"id","nested"}}}};
    store.append_event("interrupt_intervals",nested);
    store.replace_last_event("interrupt_intervals",scalars);
    store.append_event("interrupt_intervals",nested);
    store.append_event("instant_markers",scalars);
    store.append_event("instant_markers",nested);
    for(const auto* family:{"interrupt_intervals","instant_markers"}){
        const auto rows=store.event_rows(family);
        for(const auto& [name,value]:std::get<O>(scalars.data))
            assert(rows[0].at(name).json()==value.json());
        assert(rows[0].project().json()==scalars.json()&&rows[1].project().json()==nested.json());
    }
    store.next_info.threads["10"].reserve(8192);
    store.next_info.append("10",1000,"0x01,0,1",1);
    store.blocked["10"].append(O{{"raw","observed text"},{"timestamp_ns",1000}});
    const auto wire=[&](const Store& data,const char* filename){
        const auto path=root/filename;
        data.save(path.u8string());
        std::ifstream input(path,std::ios::binary);
        return std::string(std::istreambuf_iterator<char>(input),std::istreambuf_iterator<char>());
    };
    const auto original=wire(store,"original.psfacts");
    const auto before=store.estimated_resident_bytes();
    store.compact_event_family("filemap_events");
    assert(store.estimated_resident_bytes()<before);
    assert(wire(store,"compact.psfacts")==original);
    builder.finish({},{});
    assert(store.next_info.rows(10).capacity()<8192);
    assert(store.event_rows("filemap_events")[256].project().json()==event(256).json());
    const auto saved=wire(store,"before.psfacts");
    auto restored=Store::load((root/"before.psfacts").u8string());
    const auto& states=restored.state_rows(10);
    assert(states.size()==2&&states[0].cpu()==-1&&states[1].cpu()==254);
    assert(states[1].start()==segment-1000&&states[1].end()==segment+1000&&states[1].end_line()==2);
    for(const auto* family:{"interrupt_intervals","instant_markers"}){
        const auto rows=restored.event_rows(family);
        assert(rows.size()==2&&rows[0].project().json()==scalars.json()&&rows[1].project().json()==nested.json());
        assert(std::signbit(std::get<double>(rows[0].at("m").data)));
    }
    assert(restored.function_rows(10).at(0).name()=="function after wire metadata");
    assert(restored.function_rows(10).at(0).cookie.empty());
    const auto& async=restored.function_rows(10).at(1);
    assert(async.asynchronous&&async.finish==11&&async.cookie=="0|long-raw-cookie-token");
    assert(restored.event_rows("binder_pairs").size()==1);
    assert(restored.event_rows("binder_pairs")[0].at("evidence_lines").json()=="[5,6]");
    assert(restored.blocked_rows(10)[0].at("raw").text()=="observed text");
    assert(restored.next_info.texts.at(restored.next_info.rows(10).at(0).text_id)=="0x01,0,1");
    assert(wire(restored,"after.psfacts")==saved);
    // A write after compaction must reuse the old IDs. Duplicating a text
    // in the compact wire dictionary would make the subsequent load fail.
    restored.append_event("filemap_events",event(1));
    restored.replace_last_event("filemap_events",event(257));
    restored.append_event("filemap_events",event(0));
    restored.save((root/"extended.psfacts").u8string());
    const auto extended=Store::load((root/"extended.psfacts").u8string());
    const auto events=extended.event_rows("filemap_events");
    assert(events.size()==259&&events[257].project().json()==event(257).json());
    assert(events[258].project().json()==event(0).json());
}

void verify_scheduler_decode(const std::filesystem::path& root){
    using namespace perfsage::facts;
    const auto wire=[&](const Store& data,const char* filename){
        const auto path=root/filename;
        data.save(path.u8string());
        std::ifstream input(path,std::ios::binary);
        return std::string(std::istreambuf_iterator<char>(input),std::istreambuf_iterator<char>());
    };
    // Force the original text grammar with redundant whitespace. Every
    // source line, time, identity and projected fact must remain identical.
    const auto text=[&](bool ordinary){
        const auto path=root/(ordinary?"ordinary.ftrace":"canonical.ftrace");
        std::ofstream stream(path,std::ios::binary);
        const auto gap=ordinary?"  ":" ";
        stream<<"main-10 ( 100) [000] .... 1.000001: sched_switch: prev_comm=idle prev_pid=0"<<gap
              <<"prev_prio=120 prev_state=R ==> next_comm=main next_pid=10 next_prio=-2 next_info=0x400,0,0x0,0\r\n"
              <<"main-10 ( 100) [000] .... 1.000002: sched_switch: prev_comm=main prev_pid=10"<<gap
              <<"prev_prio=-2 prev_state=S ==> next_comm=worker next_pid=20 next_prio=120\n"
              <<"worker-20 [000] .... 1.000003: sched_waking: comm=main pid=10"<<gap<<"prio=-3 target_cpu=002\n"
              <<"worker-20 [000] .... 1.000004: sched_switch: prev_comm=worker prev_pid=20"<<gap
              <<"prev_prio=120 prev_state=R+ ==> next_comm=main next_pid=10 next_prio=-3\n"
              <<"main-10 [000] .... 1.000005: print: B|10|frame\n"
              <<"main-10 [000] .... 1.000006: print: E\n";
        stream.close();
        const V source=O{{"source_id","mix"},{"path",path.u8string()},{"format","text_ftrace"},
            {"status","observed"},{"sha256",ordinary?"ordinary":"canonical"},{"side","target"}};
        const auto loaded=load_sources(A{source},A{source},O{{"_operation_preemption",1}},ControlView{});
        if(!loaded.entries[0].store)throw std::runtime_error(loaded.entries[0].descriptor.json());
        const auto& store=*loaded.entries[0].store;
        assert(store.wake_rows(10).size()==1&&store.point_rows("wake_priority",10).at(0).a()==-3);
        assert(store.next_info.rows(10).size()==2);
        assert(store.event_rows("operation_preemption_switches").size()==1);
        assert(store.event_count==6&&store.quality_count==0);
        return wire(store,ordinary?"ordinary.psfacts":"canonical.psfacts");
    };
    const auto canonical=text(false),ordinary=text(true);
    assert(!canonical.empty()&&canonical==ordinary);
    SchedulerPayload payload;
    const auto decode=[&](const char* body,bool expected){
        const std::string line=std::string("worker-20 [000] .... 1.000003: sched_wakeup: ")+body;
        PerfSageTraceLine row{};std::size_t count=0;bool typed=false;
        const auto rc=lex_fact_line(line,row,count,&payload,typed);
        assert(rc==0&&count==1&&row.valid&&typed==expected);
        return row.semantic_status;
    };
    decode("comm=main pid=10 prio=-3 target_cpu=002",true);
    assert(payload.next_priority==-3&&payload.next==10);
    assert(decode("comm=\"guest task\" pid=10 prio=-3 target_cpu=002",false)==1);
    assert(decode("comm=main pid=10 prio=-3 target_cpu=002 pid=11",false)==2);
    assert(decode("comm=main pid=9223372036854775808 prio=-3 target_cpu=002",false)==2);
    const auto extra=[&](const std::string& fields,const V& policy){
        const auto path=root/"extra.ftrace";
        std::ofstream stream(path,std::ios::binary);
        stream<<"probe-42 ( 40) [002] .... 1.000009: vendor_probe: "<<fields<<"\n"
              <<"probe-42 ( 40) [002] .... 1.000010: print_phase_delta: event_id=1 delta=0 event_id=2 delta=7\n";
        stream.close();
        const V source=O{{"source_id","probe"},{"path",path.u8string()},{"format","text_ftrace"},
            {"status","observed"},{"sha256","synthetic-probe"},{"side","target"}};
        return load_sources(A{source},A{source},policy,ControlView{});
    };
    const auto headers=extra("display_id=\"panel A\" slot_index=4",O{});
    const auto* observed=headers.entries[0].store;
    assert(observed&&observed->event_count==2&&observed->first==1000009000&&observed->last==1000010000);
    assert(observed->names.at(42)=="probe"&&observed->processes.at(42)==40);
    const auto adapted=extra("display_id=\"panel A\" slot_index=4",O{
        {"present_fence_adapter",O{{"event_names",A{"vendor_probe"}}}}});
    assert(adapted.entries[0].store&&adapted.entries[0].store->event_rows("present_signals")[0].at("display_id").text()=="panel A");
    const auto duplicate=extra("value=1 value=2",O{});
    assert(duplicate.entries[0].descriptor.at("error").text()=="duplicate text trace field: value");
    const auto quoted=extra("value=\"unfinished",O{});
    assert(quoted.entries[0].descriptor.at("error").text()=="unterminated quoted text trace field");

    // SYS uses the exact length path when the format bound exceeds the
    // budget. Decode the very same bytes twice, including packed ninfo.
    const std::string format=
        "name: sched_switch\nID: 100\nformat:\n"
        "field:int common_pid; offset:4; size:4; signed:1;\n"
        "field:int prev_tid; offset:8; size:4; signed:1;\n"
        "field:int next_tid; offset:12; size:4; signed:1;\n"
        "field:int pstate; offset:16; size:4; signed:1;\n"
        "field:int pprio; offset:20; size:4; signed:1;\n"
        "field:int nprio; offset:24; size:4; signed:1;\n"
        "field:long ninfo; offset:28; size:8; signed:0;\nprint fmt: ignored\n"
        "name: sched_wakeup\nID: 101\nformat:\n"
        "field:int common_pid; offset:4; size:4; signed:1;\n"
        "field:int pid; offset:8; size:4; signed:1;\n"
        "field:int success; offset:12; size:4; signed:1;\n"
        "field:int prio; offset:16; size:4; signed:1;\n"
        "field:char unused[128]; offset:20; size:128; signed:0;\nprint fmt: ignored\n";
    std::string data;
    const auto put=[&](std::uint64_t value,int bytes=4){
        for(int i=0;i<bytes;++i)data.push_back(char(value>>(8*i)));
    };
    put(0x1234,2);put(1,2);put(1);put(2);
    put(1);put(format.size());data+=format;put(4);put(4096);
    const auto page=data.size();
    put(1000000000,8);put(3*42+2*154,8);put(0,1);
    const auto sw=[&](int delta,int prev,int next,int state){
        put(delta);put(36,2);put(100);put(prev);put(prev);put(next);put(state);
        put(120);put(0xfffffffeu);put(0x1234567800000400ULL,8);
    };
    sw(1000,0,10,0);sw(2000,10,20,1);
    for(int success:{0,1}){
        put(3000+success*1000);put(148,2);put(101);put(20);put(10);put(success);put(0xfffffffdu);
        data.append(128,'\0');
    }
    sw(5000,20,10,256);
    data.resize(page+4096);
    const auto path=root/"scheduler.sys";
    std::ofstream raw(path,std::ios::binary);raw.write(data.data(),data.size());raw.close();
    const V source=O{{"source_id","sys"},{"path",path.u8string()},{"format","openharmony_sys"},
        {"status","observed"},{"sha256","synthetic-sys"},{"side","target"}};
    const auto sys=[&](int budget){
        const auto loaded=load_sources(A{source},A{source},O{{"max_record_bytes",budget}},ControlView{});
        if(!loaded.entries[0].store)throw std::runtime_error(loaded.entries[0].descriptor.json());
        const auto& store=*loaded.entries[0].store;
        assert(store.event_count==5&&store.quality_count==0);
        assert(store.wake_rows(10).size()==1&&store.wake_rows(10)[0].line()==4);
        assert(store.point_rows("wake_priority",10).at(0).a()==-3);
        assert(store.next_info.rows(10).size()==2);
        return wire(store,budget==128?"exact.psfacts":"bound.psfacts");
    };
    const auto exact=sys(128),bound=sys(65536);
    assert(!exact.empty()&&exact==bound);
    const auto limited=load_sources(A{source},A{source},O{{"max_record_bytes",32}},ControlView{});
    assert(limited.entries[0].descriptor.at("status").text()=="budget_exhausted");

    // Replay against the independent single-pass selected-window decoder.
    // A second body alias changes wire-order selection outside the window.
    // A malformed auxiliary field may still leave a usable outside body.
    for(int variant=0;variant<3;++variant) {
        data.resize(page+4096);
        std::string marker_format="name: print\nID: 102\nformat:\n"
            "field:int common_pid; offset:4; size:4; signed:1;\n"
            "field:char buf[32]; offset:8; size:32; signed:0;\n";
        if(variant==1)marker_format+="field:char str[32]; offset:40; size:32; signed:0;\n";
        if(variant==2)marker_format+="field:int extra; offset:72; size:4; signed:0;\n";
        marker_format+="print fmt: ignored\n";
        const std::string processes="10 100\n20 200\n";
        put(1);put(marker_format.size());data+=marker_format;
        put(3);put(processes.size());data+=processes;
        put(4);put(4096);const auto marker_page=data.size();
        put(1000000000,8);put(3*78,8);put(0,1);
        const auto marker=[&](int delta,int tid,const char* body,const char* alias){
            put(delta);put(72,2);const auto start=data.size();
            put(102);put(tid);data+=body;data.resize(start+40);data+=alias;data.resize(start+72);
        };
        marker(6000,10,"B|7|outside","B|9|alias");
        marker(7000,20,"B|7|inside","B|8|unused");
        marker(8000,20,"E","E");
        data.resize(marker_page+4096);
        const auto probe=root/("locks-"+std::to_string(variant)+".sys");
        std::ofstream file(probe,std::ios::binary);file.write(data.data(),data.size());file.close();
        V asset=source;asset["path"]=probe.u8string();asset["sha256"]=probe.filename().u8string();
        std::vector<WindowSourceIndex> index(1);
        ControlView control{};control.window_indexes=&index;
        const auto catalogue=load_sources(A{asset},A{asset},O{{"_frame_catalogue_only",1}},control);
        assert(catalogue.entries.front().store&&index.front().sys);
        V policy=O{{"_frame_fact_ranges",O{{"sys",A{A{1000004000,1000006000},A{1000007000,1000009000}}}}}};
        const auto replay=load_sources(A{asset},A{asset},policy,control);
        policy["max_record_bytes"]=128; // force exact-size, generic scheduling fields
        const auto direct=load_sources(A{asset},A{asset},policy,ControlView{});
        const auto* a=replay.entries.front().store;
        const auto* b=direct.entries.front().store;
        if(!a||!b)throw std::runtime_error(replay.entries.front().descriptor.json()+direct.entries.front().descriptor.json());
        assert(a->decode_statistics.json()==b->decode_statistics.json());
        const auto left=wire(*a,"locks-replay.psfacts"),right=wire(*b,"locks-direct.psfacts");
        assert(!left.empty()&&left==right);
        const auto& owners=a->metadata.at("lock_namespace_processes");
        assert(owners.at(variant==1?"9":"7").items().at(0).integer()==100);
        if(!variant)assert(owners.at("7").items().at(1).integer()==200);
        if(variant==2)assert(a->quality_count==2);
    }
}

void verify_block_windows(const std::filesystem::path& root){
    const auto text_path=root/"block.ftrace";
    std::ofstream stream(text_path,std::ios::binary);
    stream<<"main-10 ( 100) [000] .... 1.000001: sched_switch: prev_comm=idle prev_pid=0 prev_state=R ==> next_comm=main next_pid=10\r\n"
          <<"main-10 ( 100) [000] .... 1.000002: sched_switch: prev_comm=main prev_pid=10 prev_state=S ==> next_comm=worker next_pid=20\r\n"
          <<"main-10 ( 100) [000] .... 1.000003: print: B|7|foreign-namespace\r\n"
          <<"main-10 ( 100) [000] .... 1.000004: print: E\r\n";
    // The gap spans both the sequential read boundary and many replay
    // blocks. Its switches and namespace mapping remain observable.
    const std::string padding(1000,'z');
    for(int i=0;i<4100;++i)
        stream<<"worker-20 [000] .... 1.000005: vendor_probe: payload="<<padding<<"\r\n";
    stream<<"worker-20 [000] .... 1.000006: sched_waking: comm=main pid=10 prio=99 target_cpu=000\n"
          <<"worker-20 [000] .... 1.000007: sched_switch: prev_comm=worker prev_pid=20 prev_state=R+ ==> next_comm=main next_pid=10\n";
    for(int i=0;i<200;++i)
        stream<<"main-10 [000] .... 1.000008: vendor_probe: payload="<<padding<<"\n";
    stream<<"main-10 [000] .... 1.000009: cpu_frequency: cpu_id=0 state=1000000\n";
    for(int i=0;i<200;++i)
        stream<<"main-10 [000] .... 1.000010: vendor_probe: payload="<<padding<<"\n";
    stream<<"main-10 [000] .... 1.300000: print: B|10|selected\n"
          <<"main-10 [000] .... 1.300001: print: E\n"
          <<"main-10 [000] .... 1.300002: sched_switch: prev_comm=main prev_pid=10 prev_state=D ==> next_comm=worker next_pid=20";
    stream.close();
    for(bool sys:{false,true}) {
        const auto path=sys?root/"scheduler.sys":text_path;
        const V source=O{{"source_id","raw"},{"path",path.u8string()},{"format",sys?"openharmony_sys":"text_ftrace"},
            {"status","observed"},{"sha256",sys?"synthetic-sys":"synthetic-text"},{"side","target"}};
#ifdef _WIN32
        std::FILE* opened=nullptr;
        _wfopen_s(&opened,path.c_str(),L"rb");
        std::unique_ptr<std::FILE,decltype(&std::fclose)> file(opened,std::fclose);
#else
        std::unique_ptr<std::FILE,decltype(&std::fclose)> file(std::fopen(path.c_str(),"rb"),std::fclose);
#endif
        if(!file)throw std::runtime_error("cannot open synthetic block Trace");
        std::vector<WindowSourceIndex> mapped(1),blocks(1);
        auto& input=blocks.front();
#ifdef _WIN32
        input.file=_get_osfhandle(_fileno(file.get()));
#else
        input.file=fileno(file.get());
#endif
        input.source_bytes=std::filesystem::file_size(path);
        ControlView memory{},chunked{};memory.window_indexes=&mapped;chunked.window_indexes=&blocks;
        const auto wire=[&](const perfsage::facts::Store& store,const char* name){
            const auto out=root/name;
            store.save(out.u8string());
            std::ifstream bytes(out,std::ios::binary);
            return std::string(std::istreambuf_iterator<char>(bytes),std::istreambuf_iterator<char>());
        };
        for(int mode=0;mode<4;++mode){
            V policy=O{};
            if(!mode)policy["_frame_catalogue_only"]=1;
            else {
                const A ranges=mode==2?A{}:sys?A{A{1000004000,1000006000}}:
                    A{A{1100000000,1500000000}};
                policy["_frame_fact_ranges"]=O{{"raw",ranges}};
                if(mode==3)policy["_operation_preemption"]=1;
            }
            const auto prior=input.sys;
            const auto prior_blocks=input.text_blocks,prior_mapped=mapped.front().text_blocks;
            const auto baseline=load_sources(A{source},A{source},policy,memory);
            const auto actual=load_sources(A{source},A{source},policy,chunked);
            const auto* expected=baseline.entries.front().store;
            const auto* found=actual.entries.front().store;
            if(!expected||!found)throw std::runtime_error(baseline.entries.front().descriptor.json()+actual.entries.front().descriptor.json());
            assert(!input.raw&&mapped.front().raw&&mapped.front().raw->size==input.source_bytes);
            if(sys)assert(input.sys&&(!mode||input.sys==prior)&&!input.text_blocks&&!mapped.front().text_blocks);
            else {
                // Both readers retain the catalogue's block index across window queries.
                assert(input.text_blocks&&mapped.front().text_blocks);
                if(mode)assert(input.text_blocks==prior_blocks&&mapped.front().text_blocks==prior_mapped);
            }
            assert(expected->decode_statistics.json()==found->decode_statistics.json());
            // Empty windows can still carry source resource points without
            // any retained event line. Compare their in-memory projection.
            if(mode==2){
                assert(expected->project({}).json()==found->project({}).json());
                assert(found->event_count==0&&found->first==expected->first&&found->last==expected->last);
                continue;
            }
            const auto left=wire(*expected,"mapped.psfacts"),right=wire(*found,"blocks.psfacts");
            assert(!left.empty()&&left==right);
            if(mode==1&&!sys){
                assert(found->metadata.at("lock_namespace_processes").at("7").items().at(0).integer()==100);
                assert(found->point_rows("cpu_frequencies",0).size()==1);
                assert(!found->states.at(10).empty());
            }
        }
        const V bounded=O{{"_frame_fact_ranges",O{{"raw",A{}}}},{"max_events",4}};
        const auto limited=load_sources(A{source},A{source},bounded,chunked);
        assert(limited.entries[0].descriptor.at("status").text()=="budget_exhausted");
        const std::uint32_t stop=1;
        chunked.cancelled=&stop;
        bool cancelled=false;
        try{load_sources(A{source},A{source},bounded,chunked);}
        catch(const std::runtime_error& e){cancelled=std::string(e.what()).find("cancelled")!=std::string::npos;}
        assert(cancelled);
    }
}

void verify_text_scheduler(const std::filesystem::path& root){
    const auto path=root/"scheduler.ftrace";
    std::ofstream stream(path,std::ios::binary);
    stream<<"header-10 ( 100) [000] .... 0001.1: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=S ==> next_comm=Acquire Fence next_pid=10 next_prio=99 next_info=0x400,0,0\n"
          <<"alias-10 ( 100) [000] .... 1.100001987: sched_waking: comm=\"guest task\" pid=11 prio=80 target_cpu=001\n"
          <<"guest-11 ( 110) [001] .... 1.100002: print: B|11|frame\n"
          <<"<...>-11 ( 110) [001] .... 1.100003: print: E\n"
          <<"header-only-33 ( 330) [001] .... 1.100004: cpu_frequency: state=123 cpu_id=1\n";
    stream.close();
    const V source=O{{"source_id","scheduler"},{"path",path.u8string()},{"format","text_ftrace"},
        {"status","observed"},{"sha256","synthetic"},{"side","target"}};
    for(int mode=0;mode<3;++mode){
        V policy=O{};
        if(mode==1)policy["_frame_catalogue_only"]=1;
        if(mode==2)policy["_frame_fact_ranges"]=O{{"scheduler",A{A{1100000000,1100005000}}}};
        auto loaded=load_sources(A{source},A{source},policy,ControlView{});
        if(!loaded.entries[0].store)throw std::runtime_error(loaded.entries[0].descriptor.json());
        const auto& store=*loaded.entries[0].store;
        assert(store.names.at(10)=="Acquire Fence"&&store.names.at(11)=="guest task");
        assert(store.names.at(33)=="header-only"&&store.processes.at(11)==110);
        assert(store.first==1100000000&&store.last==1100004000);
        if(mode==1)continue;
        const auto& wakes=store.wake_rows(11);
        assert(wakes.size()==1&&wakes[0].stamp==1100001000&&wakes[0].line()==2);
        assert(store.point_rows("priorities",10).at(0).a()==99);
        assert(store.next_info.rows(10).size()==1);
    }
    const auto boundary=root/"timestamp.ftrace";
    std::ofstream limits(boundary,std::ios::binary);
    for(const auto* time:{"-0.1","+1.0","1.1234567890","9223372036.854775808","9223372036.854775807"})
        limits<<"task-1 [000] .... "<<time<<": cpu_frequency: state=123 cpu_id=0\n";
    limits.close();
    V edge=source;edge["path"]=boundary.u8string();edge["sha256"]="limits";
    const auto loaded=load_sources(A{edge},A{edge},O{},ControlView{});
    if(!loaded.entries[0].store)throw std::runtime_error(loaded.entries[0].descriptor.json());
    const auto& store=*loaded.entries[0].store;
    assert(store.event_count==1&&store.quality_count==4&&store.first==9223372036854775000LL);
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
            const auto row=std::find_if(functions.begin(),functions.end(),[&](const auto& f){return f.name()==name;});
            assert(row!=functions.end());return *row;
        };
        assert(functions.size()==3);
        assert(find("outer").start()==1000&&find("outer").end()==6000&&find("outer").closed);
        assert(find(child).start()==3000&&find(child).end()==4000&&find(child).closed);
        assert(find(child).parent>=0&&functions.at(std::size_t(find(child).parent)).name()=="outer");
        const auto& async=find("async");
        assert(async.start()==7000&&async.end()==8000&&async.finish==20&&async.asynchronous);
        assert(async.cookie=="cookie|with|pipes");
        assert(std::none_of(functions.begin(),functions.end(),[](const auto& f){return f.name()=="unfinished";}));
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
    verify_wait_and_event_order();
    verify_marker_order();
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
        verify_packed_states();
        verify_resource_index_blocks();
        verify_sparse_function_and_evidence();
        verify_compact_storage(root);
        verify_scheduler_decode(root);
        verify_block_windows(root);
        if(argc==2&&std::string(argv[1])=="--packed-store"){
            std::filesystem::remove_all(root);
            std::cout<<"packed state and metadata storage tests passed\n";
            return 0;
        }
        verify_text_scheduler(root);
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
            assert(operation.start_ns&&*operation.start_ns==1000000000);
            assert(operation.end_ns&&*operation.end_ns==1060000000);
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
