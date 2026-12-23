#include "analysis_unit_contract.h"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#include <memory>
#include <string>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <dlfcn.h>
#endif

using namespace perfsage;
using namespace perfsage::unit;
using facts::Array;
using facts::Object;
using I=std::int64_t;

struct sqlite3;
namespace {
class SqliteFixtureApi {
public:
    using Open=int(*)(const char*,sqlite3**,int,const char*);
    using Exec=int(*)(sqlite3*,const char*,int(*)(void*,int,char**,char**),void*,char**);
    using Close=int(*)(sqlite3*);
    using Free=void(*)(void*);
    SqliteFixtureApi(){
#if defined(_WIN32)
        library_=LoadLibraryExW(L"winsqlite3.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
#else
        library_=dlopen("libsqlite3.so.0",RTLD_NOW|RTLD_LOCAL);
        if(!library_)library_=dlopen("libsqlite3.so",RTLD_NOW|RTLD_LOCAL);
        if(!library_)library_=dlopen("libsqlite3.dylib",RTLD_NOW|RTLD_LOCAL);
#endif
        if(!library_)throw std::runtime_error("SQLite runtime unavailable for native DB fixture");
        try{open=load<Open>("sqlite3_open_v2");exec=load<Exec>("sqlite3_exec");close=load<Close>("sqlite3_close_v2");free=load<Free>("sqlite3_free");}
        catch(...){unload();throw;}
    }
    ~SqliteFixtureApi(){unload();}
    SqliteFixtureApi(const SqliteFixtureApi&)=delete;
    SqliteFixtureApi& operator=(const SqliteFixtureApi&)=delete;
    Open open=nullptr;Exec exec=nullptr;Close close=nullptr;Free free=nullptr;
private:
    void* library_=nullptr;
    void unload()noexcept{
#if defined(_WIN32)
        if(library_)FreeLibrary(static_cast<HMODULE>(library_));
#else
        if(library_)dlclose(library_);
#endif
        library_=nullptr;
    }
    template<class T>T load(const char* name){
#if defined(_WIN32)
        const auto symbol=reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(library_),name));
#else
        const auto symbol=dlsym(library_,name);
#endif
        if(!symbol)throw std::runtime_error(std::string("SQLite runtime lacks ")+name);
        return reinterpret_cast<T>(symbol);
    }
};

std::filesystem::path make_trace_streamer_db(const std::filesystem::path& dir,const std::string& filename="official-export.db"){
    SqliteFixtureApi api;const auto path=dir/filename;
    const auto utf8=path.u8string();sqlite3* db=nullptr;
    constexpr int read_write=0x2,create=0x4;
    if(api.open(utf8.c_str(),&db,read_write|create,nullptr)!=0)throw std::runtime_error("cannot create SQLite fixture");
    const char* sql=R"SQL(
CREATE TABLE thread(itid,tid,name,ipid);
CREATE TABLE process(ipid,pid,name);
CREATE TABLE trace_range(start_ts,end_ts);
CREATE TABLE stat(stat_type,count);
CREATE TABLE callstack(id,parent_id,name,ts,dur,callid,cookie,cat,argsetid);
CREATE TABLE thread_state(id,ts,dur,tid,cpu,state,arg_setid);
CREATE TABLE instant(ts,name,ref,wakeup_from,ref_type);
CREATE TABLE sched_slice(id,ts,dur,itid,cpu,priority);
CREATE TABLE measure(ts,dur,value,filter_id);
CREATE TABLE cpu_measure_filter(id,name,cpu);
CREATE TABLE args(argset,key,datatype,value);
CREATE TABLE data_dict(id,data);
CREATE TABLE perfsage_filemap(source_offset,ts,tid,cpu,dev,ino,folio_order);
CREATE TABLE file_system_sample(id,start_ts,end_ts,ipid,itid,type,fd,file_id,error_code);
CREATE TABLE bio_latency_sample(id,start_ts,end_ts,itid,path_id);
INSERT INTO thread VALUES(1,500,'app',2),(3,600,'worker',2),(4,500,'app',3);
INSERT INTO process VALUES(2,400,'foundation'),(3,401,'compat');
INSERT INTO trace_range VALUES(100,300);
INSERT INTO stat VALUES('received',10),('data_lost',1);
INSERT INTO callstack VALUES(11,4294967295,'Choreographer#doFrame 1',100,100,1,NULL,NULL,NULL);
INSERT INTO callstack VALUES(12,11,'B|0|draw|M0538',110,80,1,NULL,NULL,NULL);
INSERT INTO callstack VALUES(13,12,'async task',130,10,1,2147483648,NULL,NULL);
INSERT INTO callstack VALUES(14,4294967295,'binder transaction',115,1,1,NULL,'binder',30);
INSERT INTO callstack VALUES(15,4294967295,'binder receive',125,1,3,NULL,'binder',NULL);
INSERT INTO thread_state VALUES(1,100,20,500,NULL,'S',NULL);
INSERT INTO thread_state VALUES(7,100,10,500,NULL,'S',NULL);
INSERT INTO thread_state VALUES(2,120,30,500,0,'Running',NULL);
INSERT INTO thread_state VALUES(3,150,20,500,NULL,'D-IO',9);
INSERT INTO thread_state VALUES(4,170,30,500,NULL,'D-NIO',10);
INSERT INTO thread_state VALUES(5,210,10,500,NULL,'X',NULL);
INSERT INTO thread_state VALUES(6,220,10,500,NULL,'CustomState',NULL);
INSERT INTO instant VALUES(120,'sched_wakeup',1,3,'itid');
INSERT INTO instant VALUES(130,'sched_wakeup',1,3,'itid');
INSERT INTO sched_slice VALUES(21,120,30,1,0,120);
INSERT INTO cpu_measure_filter VALUES(1,'cpu_frequency',0),(2,'cpu_frequency_limits_min',0),(3,'cpu_frequency_limits_max',0);
INSERT INTO measure(rowid,ts,dur,value,filter_id) VALUES(31,100,0,600000,1),(32,100,0,300000,2),(33,100,0,900000,3),(34,100,0,500000,1);
INSERT INTO args VALUES(9,1,1,2);
INSERT INTO data_dict VALUES(1,'caller'),(2,'lock_wait+0x1'),(3,'transaction id'),
    (4,'destination slice id'),(5,'destination process'),(6,'destination thread'),
    (7,'reply transaction?'),(8,'flags'),(9,'9'),(11,'/data/app.bin'),(12,'/data/bio.bin');
INSERT INTO args VALUES(30,3,0,77),(30,4,0,15),(30,5,0,401),(30,6,0,600),(30,7,0,76),(30,8,1,9);
UPDATE thread_state SET arg_setid=9 WHERE id=3;
INSERT INTO perfsage_filemap VALUES(88,160,500,0,'8:0','0x2a',2);
INSERT INTO file_system_sample VALUES(41,90,100,2,1,0,3,11,NULL),(42,140,150,2,1,2,3,NULL,NULL),(43,160,170,2,1,1,3,NULL,NULL);
INSERT INTO bio_latency_sample VALUES(51,160,180,1,12);
-- Fixture times above are microseconds. Export columns carry nanoseconds.
UPDATE trace_range SET start_ts=start_ts*1000,end_ts=end_ts*1000;
UPDATE callstack SET ts=ts*1000,dur=dur*1000;
UPDATE thread_state SET ts=ts*1000,dur=dur*1000;
UPDATE instant SET ts=ts*1000;
UPDATE sched_slice SET ts=ts*1000,dur=dur*1000;
UPDATE measure SET ts=ts*1000,dur=dur*1000;
UPDATE perfsage_filemap SET ts=ts*1000;
UPDATE file_system_sample SET start_ts=start_ts*1000,end_ts=end_ts*1000;
UPDATE bio_latency_sample SET start_ts=start_ts*1000,end_ts=end_ts*1000;
)SQL";
    char* error=nullptr;const auto status=api.exec(db,sql,nullptr,nullptr,&error);
    std::string message=error?error:"SQLite fixture insert failed";if(error)api.free(error);api.close(db);
    if(status!=0)throw std::runtime_error(message);
    return path;
}

void mutate_trace_streamer_db(const std::filesystem::path& path,const char* sql){
    SqliteFixtureApi api;const auto utf8=path.u8string();sqlite3* db=nullptr;constexpr int read_write=0x2;
    if(api.open(utf8.c_str(),&db,read_write,nullptr)!=0)throw std::runtime_error("cannot reopen SQLite fixture");
    char* error=nullptr;const auto status=api.exec(db,sql,nullptr,nullptr,&error);
    std::string message=error?error:"SQLite fixture mutation failed";if(error)api.free(error);api.close(db);
    if(status!=0)throw std::runtime_error(message);
}
}

// fact_store.cpp includes projection entry points that are outside Agent 1's
// test surface. Keep this executable focused on loading, ownership and scopes.
extern "C" int perfsage_trace_thread_register(const I*,std::size_t,const I*,std::size_t,void**){return -1;}
extern "C" int perfsage_state_source_update(const void*,const I*,const I* const*,const std::size_t*,const I*,std::size_t,void**){return -1;}
extern "C" void perfsage_trace_thread_free(void*){}
extern "C" void perfsage_state_source_free(void*){}
extern "C" int perfsage_fence_application_range(const I*,std::size_t,const I*,std::size_t,I,I,I,I* output,std::size_t count){
    if(output&&count)output[0]=1;return 0;
}
extern "C" int perfsage_file_descriptor_paths(const std::int64_t* rows,std::size_t count,std::int64_t* output){
    if(count&&(!rows||!output))return 2;
    std::map<std::pair<I,I>,I> opened;
    for(std::size_t i=0;i<count;++i){const auto* row=rows+i*7;output[i]=row[3]>=0?I(i):-1;
        if(row[0]<0||row[2]<0||row[5]<0||row[6]<=row[5])return 2;
        const auto key=std::make_pair(row[0],row[2]);
        if(row[1]==0){if(row[4]){opened.erase(key);if(row[3]>=0)opened[key]=I(i);}}
        else if(row[1]==1){const auto prior=opened.find(key);if(output[i]<0&&prior!=opened.end())output[i]=prior->second;
            if(row[4]&&prior!=opened.end())opened.erase(prior);}
        else {const auto prior=opened.find(key);if(output[i]<0&&prior!=opened.end())output[i]=prior->second;}
    }
    return 0;
}

namespace {
void put32(std::vector<unsigned char>& out,std::uint32_t value){for(int i=0;i<4;++i)out.push_back((value>>(8*i))&255);}
void write_bytes(const std::filesystem::path& path,const std::vector<unsigned char>& bytes){
    std::ofstream stream(path,std::ios::binary);stream.write(reinterpret_cast<const char*>(bytes.data()),std::streamsize(bytes.size()));
    if(!stream)throw std::runtime_error("test input write failed");
}
void append_segment(std::vector<unsigned char>& output,std::uint32_t kind,const std::vector<unsigned char>& content){
    put32(output,kind);put32(output,static_cast<std::uint32_t>(content.size()));output.insert(output.end(),content.begin(),content.end());
}
std::vector<unsigned char> bytes(const std::string& value){return {value.begin(),value.end()};}

std::filesystem::path make_sys(const std::filesystem::path& dir){
    std::vector<unsigned char> output(12,0);
    output[0]=0x34;output[1]=0x12;output[2]=1;output[4]=1;output[8]=2; // one CPU, HiTrace v1
    const std::string format="name: print\nID: 1\nformat:\n"
        " field:unsigned short common_type; offset:0; size:2; signed:0;\n"
        " field:int common_pid; offset:4; size:4; signed:1;\n"
        " field:char buf[128]; offset:8; size:128; signed:1;\n"
        "print fmt: ignored\n";
    append_segment(output,1,bytes(format));
    std::string invalid_name="100 com.example.";invalid_name.push_back(char(0xff));invalid_name+="app\n";
    append_segment(output,2,bytes(invalid_name));
    append_segment(output,3,bytes("100 100\n"));
    std::vector<unsigned char> page(4096,0);const std::uint64_t base=1'000'000'000ULL;
    for(int event=0;event<2;++event){
        const std::uint32_t delta=static_cast<std::uint32_t>(100+event*50'000'000);
        std::string marker=event==0?"B|100|Choreographer#doFrame 42":"E";
        std::vector<unsigned char> payload(136,0);payload[0]=1;payload[4]=100;
        std::copy(marker.begin(),marker.end(),payload.begin()+8);
        const std::size_t cursor=17+event*142;
        for(int i=0;i<4;++i)page[cursor+i]=static_cast<unsigned char>(delta>>(8*i));
        page[cursor+4]=static_cast<unsigned char>(payload.size());
        page[cursor+5]=static_cast<unsigned char>(payload.size()>>8);
        std::copy(payload.begin(),payload.end(),page.begin()+std::ptrdiff_t(cursor+6));
    }
    for(int i=0;i<8;++i)page[i]=static_cast<unsigned char>(base>>(8*i));
    page[16]=0;
    append_segment(output,4,page);
    const auto path=dir/"agent1.sys";write_bytes(path,output);return path;
}

Value descriptors_for(const std::filesystem::path& path,const std::string& format,const std::string& source_id,
    const std::string& platform){
    return Array{Value(Object{{"source_id",source_id},{"path",path.u8string()},
        {"format",format},{"platform",platform},{"side","target"}})};
}
Value default_range_policy(){return Object{{"jank_detection",Object{{"mode","external"},{"refresh_hz",60}}}};}
SourceSet load_one(const std::filesystem::path& path,const std::string& format,const std::string& source_id,
    const std::string& platform="aosp",const Value& parser=Value::object()){
    const Value asset=Object{{"source_id",source_id},{"path",path.u8string()},{"format",format},
        {"status","observed"},{"cache_directory",(path.parent_path()/(source_id+"-facts")).u8string()}};
    std::uint32_t flag=0;return load_sources(descriptors_for(path,format,source_id,platform),Array{asset},parser,ControlView{&flag});
}


void test_drawing_observation_requires_complete_function_facts() {
    const Value valid_family=Object{{"status","available"},{"complete",true},
        {"coverage_start_ns",I(1000000000)},{"coverage_end_ns",I(1201000000)}};
    const auto run=[&](const Value& coverage,const std::string& marker=std::string(),bool closed=true) {
        auto store=std::make_shared<facts::Store>();
        store->first=1000000000;store->last=1201000000;
        store->names[100]="com.demo.app";store->processes[100]=100;
        store->metadata=Object{{"fact_family_coverage",coverage}};
        for(I n=0;n<3;++n) {
            const I start=1010000000+n*15000000;
            store->functions[100].push_back(facts::Function{start,start+5000000,n*2+1,n*2+2,
                100,0,100,-1,"Choreographer#doFrame "+std::to_string(n+1),{},false,true});
        }
        if(!marker.empty())store->functions[100].push_back(facts::Function{
            1100000000,1101000000,10,11,100,0,100,-1,marker,{},false,closed});
        SourceEntry source;source.owner=store;source.store=store.get();
        source.descriptor=Object{{"source_id","drawing-source"},{"side","target"},{"platform","guest"}};
        SourceSet sources;sources.entries.push_back(source);
        const Value row=Object{{"row",2},{"source_id","drawing-source"},{"thread_id",100},
            {"platform","guest"},{"start_ns",I(1010000000)},{"end_ns",I(1190000000)}};
        const auto plan=plan_scopes(sources,Object{{"kind","fence-gap"},{"rows",Array{row}}},
            default_range_policy(),ControlView{});
        for(const auto& resolution:plan.external_frame_resolution.items()) {
            const auto& decision=resolution.at("frame_decision");
            if(std::holds_alternative<Object>(decision.data))return decision.at("application_drawing_observation");
        }
        throw std::runtime_error("drawing scope must preserve a frame decision");
    };
    const auto valid=run(Object{{"families",Object{{"functions",valid_family}}}});
    assert(std::get<bool>(valid.at("complete").data));
    assert(valid.at("frame_count").integer()==3&&valid.at("max_gap_ns").integer()==145000000);
    for(const auto& marker:{std::string("CHOREOGRAPHER#DOFRAME 500"),std::string("Choreographer#doFrame")}) {
        const auto missing=run(Object{{"families",Object{{"functions",valid_family}}}},marker,
            marker=="Choreographer#doFrame");
        assert(!std::get<bool>(missing.at("complete").data)&&missing.at("max_gap_ns").null());
    }
    // Provider-contract variants: no physical JSON corruption or fabricated
    // causal evidence. Missing/unknown coverage must never become absence.
    const Array incomplete{
        Value(),Object{},Object{{"families",Value()}},Object{{"families",Object{}}},
        Object{{"families",Object{{"functions",Value()}}}},
        Object{{"families",Object{{"functions",Object{{"status","unknown"}}}}}},
        Object{{"families",Object{{"functions",Object{{"complete",false}}}}}},
        Object{{"families",Object{{"functions",Object{{"status","unknown"},{"complete",true},
            {"coverage_start_ns",I(1000000000)},{"coverage_end_ns",I(1201000000)}}}}}},
        Object{{"families",Object{{"functions",Object{{"complete",true},
            {"coverage_start_ns",I(1020000000)},{"coverage_end_ns",I(1190000000)}}}}}}
    };
    for(const auto& coverage:incomplete) {
        const auto observed=run(coverage);
        assert(!std::get<bool>(observed.at("complete").data));
        assert(observed.at("status").text()=="insufficient"&&observed.at("max_gap_ns").null());
    }
}


void test_native_text_and_scope_semantics(const std::filesystem::path& dir){
    const auto trace=dir/"agent1.ftrace";
    const std::string content=
        "com.example.app-100 ( 100) [000] .... 1.000000123: print: B|100|Choreographer#doFrame 42\n"
        "com.example.app-100 ( 100) [000] .... 1.050000789: print: E\n"
        "com.example.app-100 ( 100) [000] .... 1.100000123: print: B|100|Choreographer#doFrame 42\n"
        "com.example.app-100 ( 100) [000] .... 1.180000789: print: E\n"
        "com.example.app-100 ( 100) [000] .... 1.200000123: print: B|100|Choreographer#doFrame 43\n"
        "com.example.app-100 ( 100) [000] .... 1.210000789: print: E\n";
    {std::ofstream stream(trace,std::ios::binary);stream<<content;}
    auto sources=load_one(trace,"text_ftrace","source-text");
    assert(sources.entries.size()==1&&sources.entries[0].store&&sources.entries[0].owner);
    const auto& store=*sources.entries[0].store;
    const auto& rows=store.function_rows(100);assert(rows.size()==3);
    assert(rows[0].start()==1'000'000'000LL&&rows[0].end()==1'050'000'000LL);
    assert(rows[0].closed&&rows[1].closed&&rows[0].name()=="Choreographer#doFrame 42");

    Value metric=Object{{"source_id","source-text"},{"metric_kind","jank"},
        {"scope",Object{{"do_frame_vsync_id",42}}},
        {"locations",Array{Object{{"thread_id",100},{"start",1'110'000'000LL},
            {"end",1'120'000'000LL},{"unit","ns"}}}}};
    Value input=Object{{"kind","trace"},{"metrics",Array{metric}}};
    auto plan=plan_scopes(sources,input,default_range_policy(),ControlView{});
    assert(plan.frames&&plan.frames->rows.size()==3);
    assert(plan.frames->rows[0].frame_identity==42&&plan.frames->rows[1].frame_identity==42);
    assert(plan.frames->rows[0].start_ns==1'000'000'000LL);
    assert(plan.metric_associations.items().size()==1);
    assert(plan.metric_associations.items()[0].at("status").text()=="exact_identity_or_exact_interval");
    assert(plan.metric_associations.items()[0].at("frame_index").integer()==1);
    assert(plan.scopes.size()==1&&plan.scopes[0].frame_links.size()==1);
    assert(plan.scopes[0].frame_links[0].start_ns==1'100'000'000LL);
    assert(plan.frames->rows[0].detection_state==-1&&plan.frames->rows[1].detection_state==1&&
        plan.frames->rows[2].detection_state==-1);
    assert(std::get<Object>(plan.fragment_inventory.data).at("sources").items().size()==1);

    Value policy=Object{{"jank_detection",Object{{"mode","frame_duration"},
        {"refresh_hz",60},{"frame_duration_ms",40.0}}}};
    auto detected=plan_scopes(sources,Object{{"kind","trace"}},policy,ControlView{});
    assert(detected.metrics.items().size()==2&&detected.scopes.size()==2);
    assert(detected.frames->rows[0].detection_state==1&&detected.frames->rows[1].detection_state==1&&
        detected.frames->rows[2].detection_state==0);

    Value present_fences=Array{
        Object{{"source_id","source-text"},{"fence_kind","present"},{"display_id","primary"},
            {"sequence_id",1},{"signal_ns",1'190'000'000LL},{"refresh_hz",60.0},{"active_range_known",true}},
        Object{{"source_id","source-text"},{"fence_kind","present"},{"display_id","primary"},
            {"sequence_id",2},{"signal_ns",1'256'666'667LL},{"refresh_hz",60.0},{"active_range_known",true}}
    };
    Value present_policy=Object{{"jank_detection",Object{{"mode","present_fence"},{"fence_refresh_hz",60.0}}}};
    auto present_plan=plan_scopes(sources,Object{{"kind","trace"},{"present_fences",present_fences}},
        present_policy,ControlView{});
    assert(present_plan.metrics.items().size()==1&&present_plan.scopes.size()==1);
    assert(present_plan.metrics.items()[0].at("scope").at("frame_association").text()==
        "unique_do_frame_ending_in_present_gap");
    assert(present_plan.metrics.items()[0].at("scope").at("do_frame_vsync_id").integer()==43);
    assert(present_plan.fence_quality.items()[0].at("qualifying_gaps").integer()==1);

    Value explicit_window=Object{{"kind","trace"},{"local_scopes",Array{Object{{"source_id","source-text"},
        {"thread_id",100},{"start_ns",1'050'000'789LL},{"end_ns",1'060'000'000LL}}}}};
    auto boundary=plan_scopes(sources,explicit_window,default_range_policy(),ControlView{});
    assert(boundary.scopes.size()==1&&boundary.scopes[0].frame_links.empty()); // [end, end+delta) excludes frame end

    Value fence_row=Object{{"source_id","source-text"},{"kind","fence-gap"},
        {"start_ns",1'150'000'000LL},{"end_ns",1'160'000'000LL}};
    auto fallback=plan_scopes(sources,Object{{"kind","fence-gap"},{"rows",Array{fence_row}}},
        default_range_policy(),ControlView{});
    assert(fallback.scopes.size()==1&&fallback.fence_quality.items().size()==1);
    assert(fallback.external_frame_resolution.items()[0].at("status").text()=="fence_fixed_lookback_fallback");
    assert(fallback.scopes[0].start_ns==1'100'000'000LL&&fallback.scopes[0].end_ns==1'180'000'000LL);
    assert(fallback.scopes[0].observation.at("window").at("end_ns").integer()==1'160'000'000LL);

    std::uint32_t cancelled=1;bool cancelled_plan=false;
    try{(void)plan_scopes(sources,Object{{"kind","trace"}},default_range_policy(),ControlView{&cancelled});}
    catch(const std::runtime_error&){cancelled_plan=true;}
    assert(cancelled_plan);

    const auto startup=dir/"aosp-startup.ftrace";
    {std::ofstream stream(startup,std::ios::binary);
        stream<<"launcher-2 (   2) [000] .... 1.970000000: print: B|2|publishMotionEvent(inputChannel=com.launcher/home, action=1)\n"
              <<"launcher-2 (   2) [000] .... 1.970000000: print: B|2|publishMotionEvent(inputChannel=com.launcher/home, action=1)\n"
              <<"launcher-2 (   2) [000] .... 1.971000000: print: E\n"
              <<"launcher-2 (   2) [000] .... 1.971000000: print: E\n"
              <<"system_server-1 (   1) [000] .... 1.980000000: print: B|1|startActivityInner\n"
              <<"system_server-1 (   1) [000] .... 1.981000000: print: E\n"
              <<"system_server-1-1 (   1) [000] .... 1.985000000: print: C|1|Start proc: com.example.app\n"
              <<"com.example.app-100 ( 100) [000] .... 1.990000000: print: B|100|bindApplication\n"
              <<"com.example.app-100 ( 100) [000] .... 1.991000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.000000000: print: B|100|activityStart\n"
              <<"com.example.app-100 ( 100) [000] .... 2.001000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.010000000: print: B|100|activityResume\n"
              <<"com.example.app-100 ( 100) [000] .... 2.011000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.020000000: print: B|100|Choreographer#doFrame 91\n"
              <<"RenderThread-101 ( 100) [000] .... 2.025000000: print: B|101|DrawFrames 91\n"
              <<"com.example.app-100 ( 100) [000] .... 2.030000000: print: E\n"
              <<"RenderThread-101 ( 100) [000] .... 2.040000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.050000000: print: C|100|QueuedBuffer - com.example.app/surface\n";}
    auto startup_sources=load_one(startup,"text_ftrace","startup-aosp");
    assert(startup_sources.entries[0].store->process_id(101)&&
        *startup_sources.entries[0].store->process_id(101)==100);
    auto startup_plan=plan_scopes(startup_sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    assert(startup_plan.scopes.size()==1&&startup_plan.scopes[0].purpose=="startup");
    assert(startup_plan.scopes[0].start_ns==1'970'000'000LL&&startup_plan.scopes[0].end_ns==2'040'000'000LL);
    assert(startup_plan.scopes[0].observation.at("application_start_ns").integer()==1'990'000'000LL&&
        startup_plan.scopes[0].observation.at("desktop_association").at("status").text()=="matched");
    assert(startup_plan.scopes[0].observation.at("desktop_association").at("candidate_clicks").integer()==1);
    assert(startup_plan.scopes[0].observation.at("activation_ns").integer()==2'000'000'000LL);
    assert(startup_plan.scopes[0].observation.at("response_evidence").text()=="not_observed");
    assert(startup_plan.scopes[0].observation.at("first_application_buffer_ns").integer()==2'050'000'000LL&&
        startup_plan.scopes[0].observation.at("first_frame_evidence").text()==
            "application_draw_completed_fallback"&&
        startup_plan.scopes[0].observation.at("first_frame_ns").integer()==2'040'000'000LL&&
        !std::get<bool>(startup_plan.scopes[0].observation.at("first_frame_endpoint").at("presentation_claim").data));
    assert(startup_plan.scopes[0].observation.at("startup_request_ns").integer()==1'980'000'000LL&&
        startup_plan.scopes[0].observation.at("process_start_ns").integer()==1'985'000'000LL&&
        startup_plan.scopes[0].observation.at("startup_milestones").items().size()>=5);
    assert(startup_plan.scopes[0].observation.at("first_draw_evidence").at("status").text()=="observed"&&
        startup_plan.scopes[0].observation.at("first_draw_evidence").at("thread_id").integer()==101&&
        startup_plan.scopes[0].observation.at("first_draw_evidence").at("frame_identity").integer()==91&&
        !std::get<bool>(startup_plan.scopes[0].observation.at("first_draw_evidence").at("presentation_claim").data));
    assert(startup_plan.scopes[0].observation.at("owned_render_thread_ids").items().size()==1&&
        startup_plan.scopes[0].observation.at("owned_render_thread_ids").items()[0].integer()==101);
    assert(!startup_plan.scopes[0].observation.at("startup_flow").items().empty()&&
        startup_plan.scopes[0].observation.at("startup_flow").items()[0].at("start_ns").integer()==1'970'000'000LL&&
        startup_plan.scopes[0].observation.at("startup_flow").items()[0].at("end_ns").integer()==1'980'000'000LL);
    auto filtered_policy=default_range_policy();
    filtered_policy["_native_startup_execution"]=Object{{"application","com.example.other"}};
    const auto filtered=plan_scopes(startup_sources,Object{{"kind","startup"}},filtered_policy,ControlView{});
    assert(filtered.scopes.empty());
    auto stop_policy=default_range_policy();
    stop_policy["_native_startup_execution"]=Object{{"application","com.example.app"},{"stop_at_first_frame",true}};
    const auto stop_plan=plan_scopes(startup_sources,Object{{"kind","startup"}},stop_policy,ControlView{});
    assert(stop_plan.scopes.size()==1&&std::get<bool>(stop_plan.scopes[0].observation.at("stop_at_first_frame_requested").data)&&
        stop_plan.scopes[0].observation.at("presentation_endpoint_status").text()=="requires_correlated_presentation_evidence");

    const auto ambiguous_startup=dir/"aosp-startup-ambiguous.ftrace";
    {std::ofstream stream(ambiguous_startup,std::ios::binary);
        stream<<"launcher-2 (   2) [000] .... 2.090000000: print: B|2|publishMotionEvent(inputChannel=com.launcher/home, action=1)\n"
              <<"launcher-2 (   2) [000] .... 2.091000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.095000000: print: B|100|bindApplication\n"
              <<"com.example.app-100 ( 100) [000] .... 2.096000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.100000000: print: B|100|activityStart\n"
              <<"com.example.app-100 ( 100) [000] .... 2.101000000: print: E\n"
              <<"com.example.other-200 ( 200) [000] .... 2.105000000: print: B|200|bindApplication\n"
              <<"com.example.other-200 ( 200) [000] .... 2.106000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.110000000: print: B|100|activityResume\n"
              <<"com.example.app-100 ( 100) [000] .... 2.111000000: print: E\n"
              <<"com.example.other-200 ( 200) [000] .... 2.120000000: print: B|200|activityStart\n"
              <<"com.example.other-200 ( 200) [000] .... 2.121000000: print: E\n"
              <<"com.example.other-200 ( 200) [000] .... 2.130000000: print: B|200|activityResume\n"
              <<"com.example.other-200 ( 200) [000] .... 2.131000000: print: E\n"
              <<"com.example.app-100 ( 100) [000] .... 2.150000000: print: C|100|QueuedBuffer - com.example.app/surface\n"
              <<"com.example.other-200 ( 200) [000] .... 2.160000000: print: C|200|QueuedBuffer - com.example.other/surface\n";}
    auto ambiguous_sources=load_one(ambiguous_startup,"text_ftrace","startup-aosp-ambiguous");
    const auto ambiguous_plan=plan_scopes(ambiguous_sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    assert(ambiguous_plan.scopes.size()==2);
    for(const auto& scope:ambiguous_plan.scopes) {
        assert(scope.observation.at("desktop_association").at("status").text()=="ambiguous");
        assert(scope.observation.at("desktop_association").at("candidate_clicks").integer()==1);
        assert(scope.start_ns!=2'090'000'000LL);
    }
    auto filtered_ambiguous_policy=default_range_policy();
    filtered_ambiguous_policy["_native_startup_execution"]=Object{{"application","com.example.app"}};
    const auto filtered_ambiguous=plan_scopes(ambiguous_sources,Object{{"kind","startup"}},
        filtered_ambiguous_policy,ControlView{});
    assert(filtered_ambiguous.scopes.size()==1);
    assert(filtered_ambiguous.scopes[0].observation.at("desktop_association").at("status").text()=="ambiguous");
    assert(filtered_ambiguous.scopes[0].start_ns!=2'090'000'000LL);
}

void test_harmony_frame_identity_and_startup(const std::filesystem::path&){
    auto store=std::make_shared<facts::Store>();store->first=1;store->last=100;
    store->names[10]="com.example.app";store->processes[10]=10;
    store->functions[10]={
        facts::Function{5,9,0,0,10,-1,10,-1,"HandleLaunchApplication",{},false,true},
        facts::Function{10,20,1,2,10,-1,10,-1,"H:JsUIAbility::OnStart",{},false,true},
        facts::Function{30,40,3,4,10,-1,10,-1,"MarshRSTransactionData",{},false,true},
        facts::Function{50,80,5,6,10,-1,10,-1,"ReceiveVsync now:777 vsyncId:9",{},false,true},
        facts::Function{55,75,7,8,10,-1,10,-1,"OnVsyncEvent now:777",{},false,true},
        facts::Function{85,95,9,10,10,-1,10,-1,"ReceiveVsync now:777 vsyncId:10",{},false,true},
        facts::Function{86,96,11,12,10,-1,10,-1,"ReceiveVsync now:777 vsyncId:11",{},false,true}
    };
    store->names[20]="com.launcher";store->processes[20]=20;
    store->functions[20]={
        facts::Function{3,9,1,2,20,-1,20,-1,"DispatchTouchEvent type:1",{},false,true},
        facts::Function{4,8,3,4,20,-1,20,-1,"startSceneFromIcon bundleName:com.example.app",{},false,true}};
    SourceSet sources;SourceEntry entry;entry.descriptor=Object{{"source_id","source-harmony"},{"platform","harmony"}};
    entry.owner=store;entry.store=store.get();sources.entries.push_back(std::move(entry));
    auto plan=plan_scopes(sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    assert(plan.scopes.size()==1&&plan.scopes[0].purpose=="startup");
    assert(plan.scopes[0].start_ns==3&&plan.scopes[0].end_ns==40);
    assert(plan.scopes[0].observation.at("lifecycle_seed_ns").integer()==10);
    assert(plan.scopes[0].observation.at("application_start_ns").integer()==5&&
        plan.scopes[0].observation.at("desktop_association").at("status").text()=="matched"&&
        plan.scopes[0].observation.at("desktop_association").at("method").text()=="explicit_bundle");
    assert(plan.scopes[0].observation.at("first_frame_evidence").text()=="application_RS_transaction_not_present_fence");
    // Multiple ReceiveVsync values for the same process timestamp invalidate
    // the application-frame identity instead of selecting the last one.
    assert(plan.frames->rows.size()==1&&plan.frames->rows[0].frame_identity==-1);

    auto ambiguous_harmony=std::make_shared<facts::Store>(*store);
    ambiguous_harmony->functions[10].push_back(facts::Function{12,18,13,14,10,-1,10,-1,
        "H:JsUIAbility::OnStart",{},false,true});
    ambiguous_harmony->functions[10].push_back(facts::Function{32,42,15,16,10,-1,10,-1,
        "MarshRSTransactionData",{},false,true});
    SourceSet ambiguous_harmony_sources;SourceEntry ambiguous_harmony_entry;
    ambiguous_harmony_entry.descriptor=Object{{"source_id","ambiguous-harmony"},{"platform","harmony"}};
    ambiguous_harmony_entry.owner=ambiguous_harmony;ambiguous_harmony_entry.store=ambiguous_harmony.get();
    ambiguous_harmony_sources.entries.push_back(std::move(ambiguous_harmony_entry));
    const auto ambiguous_harmony_plan=plan_scopes(ambiguous_harmony_sources,Object{{"kind","startup"}},
        default_range_policy(),ControlView{});
    assert(ambiguous_harmony_plan.scopes.size()==2);
    for(const auto& scope:ambiguous_harmony_plan.scopes)
        assert(scope.observation.at("desktop_association").at("status").text()=="ambiguous");

    auto unknown_bundle=std::make_shared<facts::Store>(*store);
    unknown_bundle->functions[20][1].set_name("startSceneFromIcon");
    SourceSet unknown_bundle_sources;SourceEntry unknown_bundle_entry;
    unknown_bundle_entry.descriptor=Object{{"source_id","unknown-harmony-bundle"},{"platform","harmony"}};
    unknown_bundle_entry.owner=unknown_bundle;unknown_bundle_entry.store=unknown_bundle.get();
    unknown_bundle_sources.entries.push_back(std::move(unknown_bundle_entry));
    const auto unknown_bundle_plan=plan_scopes(unknown_bundle_sources,Object{{"kind","startup"}},
        default_range_policy(),ControlView{});
    assert(unknown_bundle_plan.scopes.size()==1&&
        unknown_bundle_plan.scopes[0].observation.at("desktop_association").at("status").text()==
            "unresolved_bundle_identity"&&unknown_bundle_plan.scopes[0].start_ns==5);

    auto conflict=std::make_shared<facts::Store>();conflict->first=1;conflict->last=20;
    conflict->names[10]="com.example.app";conflict->processes[10]=10;
    conflict->functions[10]={facts::Function{1,5,1,2,10,-1,10,-1,"ReceiveVsync now:7 vsyncId:1",{},false,true},
        facts::Function{2,6,3,4,10,-1,10,-1,"ReceiveVsync now:7 vsyncId:2",{},false,true},
        facts::Function{7,15,5,6,10,-1,10,-1,"OnVsyncEvent now:7",{},false,true}};
    SourceSet conflict_sources;SourceEntry conflict_entry;conflict_entry.descriptor=Object{{"source_id","conflict"},{"platform","harmony"}};
    conflict_entry.owner=conflict;conflict_entry.store=conflict.get();conflict_sources.entries.push_back(std::move(conflict_entry));
    auto conflict_plan=plan_scopes(conflict_sources,Object{{"kind","trace"}},default_range_policy(),ControlView{});
    assert(conflict_plan.frames->rows.size()==1&&conflict_plan.frames->rows[0].frame_identity==-1);

    SourceSet guest_sources;SourceEntry guest;guest.descriptor=Object{{"source_id","guest"},{"platform","guest"}};
    guest.owner=store;guest.store=store.get();guest_sources.entries.push_back(std::move(guest));
    auto guest_plan=plan_scopes(guest_sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    assert(guest_plan.scopes.empty()&&guest_plan.external_frame_resolution.items()[0].at("status").text()==
        "guest_startup_candidate_not_observed");

    auto guest_launch=std::make_shared<facts::Store>();guest_launch->first=0;guest_launch->last=100;
    guest_launch->names[100]="com.example.guest";guest_launch->processes[100]=10;
    guest_launch->names[10]="com.example.guest";
    guest_launch->names[200]="SceneBoard";guest_launch->processes[200]=20;
    guest_launch->functions[200]={
        facts::Function{2,8,1,2,200,-1,20,-1,"DispatchTouchEvent type:1",{},false,true},
        facts::Function{3,5,3,4,200,-1,20,-1,"startSceneFromIcon bundleName:com.example.guest",{},false,true}};
    guest_launch->functions[100]={
        facts::Function{10,15,1,2,100,-1,10,-1,"activityStart",{},false,true},
        facts::Function{20,25,3,4,100,-1,10,-1,"activityResume",{},false,true},
        facts::Function{30,31,5,6,100,-1,10,-1,"QueuedBuffer - com.example.guest/surface",{},false,true}};
    SourceSet associated_guest_sources;SourceEntry associated_guest;
    associated_guest.descriptor=Object{{"source_id","associated-guest"},{"platform","guest"}};
    associated_guest.owner=guest_launch;associated_guest.store=guest_launch.get();
    associated_guest_sources.entries.push_back(std::move(associated_guest));
    const auto associated_guest_plan=plan_scopes(associated_guest_sources,Object{{"kind","startup"}},
        default_range_policy(),ControlView{});
    assert(associated_guest_plan.scopes.size()==1&&associated_guest_plan.scopes[0].start_ns==2&&
        associated_guest_plan.scopes[0].end_ns==31);
    const auto& guest_observation=associated_guest_plan.scopes[0].observation;
    assert(guest_observation.at("application_environment").text()=="guest"&&
        guest_observation.at("desktop_association").at("status").text()=="matched"&&
        guest_observation.at("desktop_association").at("method").text()=="explicit_package");
    assert(associated_guest_plan.external_frame_resolution.items().back().at("status").text()==
        "automatic_guest_startup_uniquely_associated");

    auto ambiguous_guest=std::make_shared<facts::Store>(*guest_launch);
    ambiguous_guest->names[101]="com.example.guest";ambiguous_guest->processes[101]=11;
    ambiguous_guest->names[11]="com.example.guest";
    ambiguous_guest->functions[101]={
        facts::Function{11,16,1,2,101,-1,11,-1,"activityStart",{},false,true},
        facts::Function{21,26,3,4,101,-1,11,-1,"activityResume",{},false,true},
        facts::Function{32,33,5,6,101,-1,11,-1,"QueuedBuffer - com.example.guest/surface",{},false,true}};
    SourceSet ambiguous_guest_sources;SourceEntry ambiguous_guest_entry;
    ambiguous_guest_entry.descriptor=Object{{"source_id","ambiguous-guest"},{"platform","guest"}};
    ambiguous_guest_entry.owner=ambiguous_guest;ambiguous_guest_entry.store=ambiguous_guest.get();
    ambiguous_guest_sources.entries.push_back(std::move(ambiguous_guest_entry));
    const auto ambiguous_guest_plan=plan_scopes(ambiguous_guest_sources,Object{{"kind","startup"}},
        default_range_policy(),ControlView{});
    assert(ambiguous_guest_plan.scopes.size()==2);
    for(const auto& scope:ambiguous_guest_plan.scopes)
        assert(scope.observation.at("desktop_association").at("status").text()=="ambiguous");
    assert(ambiguous_guest_plan.scopes[0].start_ns!=2&&ambiguous_guest_plan.scopes[1].start_ns!=2);

    auto focus_only_guest=std::make_shared<facts::Store>();focus_only_guest->first=0;focus_only_guest->last=50;
    focus_only_guest->names[100]="com.example.guest";focus_only_guest->processes[100]=10;
    focus_only_guest->functions[100]={
        facts::Function{10,12,1,2,100,-1,10,-1,"MSG_WINDOW_FOCUS_CHANGED hasFocus:true",{},false,true},
        facts::Function{30,31,3,4,100,-1,10,-1,"QueuedBuffer - com.example.guest/surface",{},false,true}};
    SourceSet focus_guest_sources;SourceEntry focus_guest_entry;
    focus_guest_entry.descriptor=Object{{"source_id","focus-guest"},{"platform","guest"}};
    focus_guest_entry.owner=focus_only_guest;focus_guest_entry.store=focus_only_guest.get();
    focus_guest_sources.entries.push_back(std::move(focus_guest_entry));
    const auto focus_guest_plan=plan_scopes(focus_guest_sources,Object{{"kind","startup"}},
        default_range_policy(),ControlView{});
    assert(focus_guest_plan.scopes.empty());
    assert(focus_guest_plan.external_frame_resolution.items()[0].at("status").text()==
        "guest_focus_candidate_requires_unique_desktop_association");

    auto unfinished=std::make_shared<facts::Store>();unfinished->first=1;unfinished->last=30000000000LL;
    unfinished->names[10]="com.example.app";unfinished->processes[10]=10;
    unfinished->functions[10]={facts::Function{10,20,1,2,10,-1,10,-1,"JsUIAbility::OnForeground",{},false,true}};
    SourceSet unfinished_sources;SourceEntry unfinished_entry;
    unfinished_entry.descriptor=Object{{"source_id","unfinished"},{"platform","harmony"}};
    unfinished_entry.owner=unfinished;unfinished_entry.store=unfinished.get();
    unfinished_sources.entries.push_back(std::move(unfinished_entry));
    auto unfinished_plan=plan_scopes(unfinished_sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    assert(unfinished_plan.scopes.size()==1&&unfinished_plan.scopes[0].start_ns==10);
    assert(unfinished_plan.scopes[0].end_ns==10000000010LL);
    assert(unfinished_plan.scopes[0].observation.at("first_frame_evidence").text()=="not_observed");

    auto linked=std::make_shared<facts::Store>();linked->first=1'000'000'000LL;linked->last=1'110'000'000LL;
    linked->names[10]="com.example.app";linked->processes[10]=10;
    linked->names[30]="RSMainThread";linked->processes[30]=30;
    linked->functions[10]={
        facts::Function{1'001'000'000LL,1'005'000'000LL,1,2,10,-1,10,-1,"ReceiveVsync now:777 vsyncId:99",{},false,true},
        facts::Function{1'010'000'000LL,1'100'000'000LL,3,4,10,-1,10,-1,"OnVsyncEvent now:777",{},false,true},
        facts::Function{1'020'000'000LL,1'025'000'000LL,5,6,10,-1,10,-1,"MarshRSTransactionData transactionFlag:[10,20] timestamp:777",{},false,true}};
    linked->functions[30]={
        facts::Function{1'030'000'000LL,1'040'000'000LL,1,2,30,-1,30,-1,"RSMainThread::ProcessCommandUni transactionFlag:[10,20]",{},false,true},
        facts::Function{1'025'000'000LL,1'045'000'000LL,3,4,30,-1,30,-1,"RSMainThread::DoComposition",{},false,true}};
    SourceSet linked_sources;SourceEntry linked_entry;
    linked_entry.descriptor=Object{{"source_id","linked-harmony"},{"platform","harmony"}};
    linked_entry.owner=linked;linked_entry.store=linked.get();linked_sources.entries.push_back(std::move(linked_entry));
    auto duration_policy=Object{{"jank_detection",Object{{"mode","frame_duration"},
        {"frame_duration_ms",40.0},{"refresh_hz",60}}}};
    auto linked_plan=plan_scopes(linked_sources,Object{{"kind","trace"}},duration_policy,ControlView{});
    assert(linked_plan.metrics.items().size()==1);
    const auto& linked_scope=linked_plan.metrics.items()[0].at("scope");
    assert(linked_scope.at("vsync_id").integer()==99);
    assert(linked_scope.at("app_vsync_timestamp_ns").integer()==777);
    assert(linked_scope.at("transaction_flag").items().size()==2);
    assert(linked_scope.at("transaction_start_ns").integer()==1'020'000'000LL);
    assert(linked_scope.at("rs_command_start_ns").integer()==1'030'000'000LL);
    assert(linked_scope.at("rs_frame_start_ns").integer()==1'025'000'000LL&&
        linked_scope.at("rs_frame_end_ns").integer()==1'045'000'000LL);
}

void test_harmony_startup_present_fence_boundary(){
    auto make_plan=[](const std::string& wait_serial) {
        auto store=std::make_shared<facts::Store>();store->first=1;store->last=100;
        store->names[10]="com.example.app";store->processes[10]=10;
        store->functions[10]={
            facts::Function{10,15,1,2,10,-1,10,-1,"JsUIAbility::OnStart",{},false,true},
            facts::Function{16,20,3,4,10,-1,10,-1,"MarshRSTransactionData",{},false,true},
            facts::Function{21,22,5,6,10,-1,10,-1,"QuickPrepare: nodeId[123] pid[10]",{},false,true},
            facts::Function{25,40,7,8,10,-1,10,-1,"H:Render vsyncId:7",{},false,true},
            facts::Function{30,34,9,10,10,-1,10,3,
                "H:RSSurfaceRenderNodeDrawable::OnDraw[app], id:123",{},false,true}};
        store->names[20]="RenderService";store->processes[20]=20;
        store->functions[20]={
            facts::Function{41,52,11,12,20,-1,20,-1,"H:CommitLayers vsyncId:7",{},false,true},
            facts::Function{50,51,13,14,20,-1,20,0,"H:PresentFence_0 1163",{},false,true}};
        store->names[30]="PresentFence_0";store->processes[30]=30;
        store->functions[30]={facts::Function{51,60,15,16,30,-1,30,-1,
            "H:Waiting for PresentFence_0 "+wait_serial,{},false,true}};
        SourceSet sources;SourceEntry entry;
        entry.descriptor=Object{{"source_id","harmony-presentation"},{"platform","harmony"}};
        entry.owner=store;entry.store=store.get();sources.entries.push_back(std::move(entry));
        return plan_scopes(sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    };
    const auto correlated=make_plan("1163");
    assert(correlated.scopes.size()==1&&correlated.scopes[0].start_ns==10&&correlated.scopes[0].end_ns==60);
    const auto& observation=correlated.scopes[0].observation;
    assert(observation.at("first_application_submission_ns").integer()==20&&
        observation.at("first_frame_ns").integer()==60&&
        observation.at("first_frame_evidence").text()=="application_correlated_present_fence_wait_end");
    assert(!std::get<bool>(observation.at("first_frame_endpoint").at("presentation_claim").data));
    assert(observation.at("presentation_links").at("application").at("timestamp_source").text()==
        "present_fence_wait_end");
    assert(!std::get<bool>(observation.at("presentation_links").at("application").at("presentation_claim").data));
    assert(observation.at("presentation_links").at("application").at("wait").at("thread_id").integer()==30);
    assert(observation.at("completion_evidence").text()=="not_observed");

    const auto wrong_identity=make_plan("1164");
    assert(wrong_identity.scopes.size()==1&&wrong_identity.scopes[0].end_ns==20&&
        wrong_identity.scopes[0].observation.at("presentation_links").at("application").null()&&
        wrong_identity.scopes[0].observation.at("first_frame_ns").integer()==20&&
        wrong_identity.scopes[0].observation.at("first_frame_evidence").text()==
            "application_RS_transaction_not_present_fence");
}

void test_startup_draw_identity_refusal(){
    auto make_plan=[](bool duplicate_main,bool matching_render_id,bool main_draw=false,I main_draw_end=35,
                      bool nested_swap=false) {
        auto store=std::make_shared<facts::Store>();store->first=1;store->last=60;
        store->names[10]="com.example.app";store->processes[10]=10;
        store->names[101]="RenderThread";store->processes[101]=10;
        store->functions[10]={
            facts::Function{10,12,1,2,10,-1,10,-1,"activityStart",{},false,true},
            facts::Function{20,22,3,4,10,-1,10,-1,"activityResume",{},false,true},
            facts::Function{30,35,5,6,10,-1,10,-1,"Choreographer#doFrame 91",{},false,true}};
        if(duplicate_main)store->functions[10].push_back(
            facts::Function{31,36,7,8,10,-1,10,-1,"Choreographer#doFrame 91",{},false,true});
        if(main_draw)store->functions[10].push_back(
            facts::Function{32,main_draw_end,9,10,10,-1,10,-1,"performDraw",{},false,true});
        store->functions[101]={facts::Function{32,40,1,2,101,-1,10,-1,
            matching_render_id?"DrawFrames 91":"DrawFrames 92",{},false,true}};
        if(nested_swap)store->functions[101].push_back(
            facts::Function{33,37,3,4,101,-1,10,0,"eglSwapBuffers",{},false,true});
        store->metadata["instant_markers"]=Array{Value(Object{{"timestamp_ns",45},
            {"process_id",10},{"name","QueuedBuffer - com.example.app/surface"},{"source_line",9}})};
        SourceSet sources;SourceEntry entry;
        entry.descriptor=Object{{"source_id","draw-identity"},{"platform","aosp"}};
        entry.owner=store;entry.store=store.get();sources.entries.push_back(std::move(entry));
        return plan_scopes(sources,Object{{"kind","startup"}},default_range_policy(),ControlView{});
    };
    for(const auto [duplicate,matching]:{std::pair{false,false},std::pair{true,true}}) {
        const auto plan=make_plan(duplicate,matching);
        assert(plan.scopes.size()==1);
        assert(plan.scopes[0].observation.at("first_frame_evidence").text()==
            "application_QueuedBuffer_not_present_fence");
        assert(plan.scopes[0].observation.at("first_draw_evidence").at("status").text()=="not_observed");
        assert(!std::get<bool>(plan.scopes[0].observation.at("first_draw_evidence").at("presentation_claim").data));
    }
    const auto fallback=make_plan(false,false,true,38);
    assert(fallback.scopes.size()==1&&
        fallback.scopes[0].observation.at("first_draw_evidence").at("status").text()=="observed"&&
        fallback.scopes[0].observation.at("first_draw_evidence").at("thread_id").integer()==10&&
        fallback.scopes[0].observation.at("first_draw_evidence").at("association").text()==
            "application_main_thread_draw_fallback");
    assert(!std::get<bool>(fallback.scopes[0].observation.at("first_draw_evidence").at("presentation_claim").data));
    const auto swap=make_plan(false,true,false,35,true);
    assert(swap.scopes.size()==1&&swap.scopes[0].end_ns==37&&
        swap.scopes[0].observation.at("first_frame_evidence").text()=="application_swapBuffers_fallback"&&
        swap.scopes[0].observation.at("first_frame_endpoint").at("timestamp_source").text()==
            "AOSP_swapBuffers_end_RS_link_unavailable");
    const auto outside=make_plan(false,false,true,70);
    assert(outside.scopes.size()==1&&
        outside.scopes[0].observation.at("first_draw_evidence").at("status").text()=="not_observed");
}

void test_frame_identity_across_render_contexts(){
    auto store=std::make_shared<facts::Store>();store->first=1;store->last=50;
    store->names[100]="com.example.app";store->processes[100]=10;
    store->names[101]="com.example.app";store->processes[101]=10;
    store->functions[100]={facts::Function{10,20,0,1,100,-1,10,-1,
        "Choreographer#doFrame 42",{},false,true}};
    store->functions[101]={facts::Function{30,40,2,3,101,-1,10,-1,
        "Choreographer#doFrame 42",{},false,true}};
    SourceSet sources;SourceEntry entry;entry.descriptor=Object{{"source_id","multi-context"},
        {"platform","aosp"}};entry.owner=store;entry.store=store.get();sources.entries.push_back(std::move(entry));
    Value metric=Object{{"source_id","multi-context"},{"metric_kind","jank"},
        {"scope",Object{{"do_frame_vsync_id",42}}},
        {"locations",Array{Object{{"thread_id",101},{"start",30},{"end",40},{"unit","ns"}}}}};
    auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{metric}}},
        default_range_policy(),ControlView{});
    assert(plan.frames&&plan.frames->rows.size()==2);
    assert(plan.frames->rows[0].frame_identity==42&&plan.frames->rows[1].frame_identity==42);
    assert(plan.frames->rows[0].tid!=plan.frames->rows[1].tid);
    assert(plan.metric_associations.items().size()==1&&
        plan.metric_associations.items()[0].at("status").text()=="exact_identity_or_exact_interval");
    assert(plan.scopes.size()==1&&plan.scopes[0].tid==101&&plan.scopes[0].frame_links.size()==1);
}

void test_sys_and_fact_store_persistence(const std::filesystem::path& dir){
    const auto sys=make_sys(dir);auto sources=load_one(sys,"openharmony_sys","source-sys");
    assert(sources.entries.size()==1&&sources.entries[0].store&&sources.entries[0].owner);
    assert(sources.entries[0].recovery_asset.at("schema").text()=="native-fact-asset/1");
    assert(sources.entries[0].recovery_asset.at("fact_generation").integer()==4);
    assert(sources.entries[0].recovery_asset.at("format").text()=="native_facts");
    const auto recovered_path=std::filesystem::u8path(sources.entries[0].recovery_asset.at("path").text());
    assert(std::filesystem::is_regular_file(recovered_path));
    const auto* thread_name=sources.entries[0].store->thread_name(100);
    assert(thread_name&&facts::valid_utf8(*thread_name)&&thread_name->find("\xef\xbf\xbd")!=std::string::npos);
    const auto& rows=sources.entries[0].store->function_rows(100);
    assert(rows.size()==1&&rows[0].start()==1'000'000'000LL&&rows[0].end()==1'050'000'000LL);
    auto original_descriptor=descriptors_for(sys,"openharmony_sys","source-sys","harmony");
    std::filesystem::remove(sys); // Recovery must use the prepared native asset, not reopen the logical path.
    auto restored=load_sources(original_descriptor,Array{sources.entries[0].recovery_asset},Value::object(),ControlView{});
    assert(restored.entries[0].store&&restored.entries[0].diagnostics.at("recovery_status").text()=="reused");
    assert(restored.entries[0].diagnostics.at("format").text()=="openharmony_sys");
    auto changed_descriptor=descriptors_for(dir/"different.sys","openharmony_sys","source-sys","harmony");
    auto rejected_recovery=load_sources(changed_descriptor,Array{sources.entries[0].recovery_asset},Value::object(),ControlView{});
    assert(!rejected_recovery.entries[0].store&&rejected_recovery.entries[0].diagnostics.at("status").text()=="failed");
    auto changed_policy=Value(Object{{"max_events",100}});
    auto rejected_policy=load_sources(original_descriptor,Array{sources.entries[0].recovery_asset},changed_policy,ControlView{});
    assert(!rejected_policy.entries[0].store&&rejected_policy.entries[0].diagnostics.at("status").text()=="failed");
    auto stale_generation=sources.entries[0].recovery_asset;stale_generation["fact_generation"]=3;
    auto rejected_generation=load_sources(original_descriptor,Array{stale_generation},Value::object(),ControlView{});
    assert(!rejected_generation.entries[0].store&&
        rejected_generation.entries[0].diagnostics.at("status").text()=="failed");

    const auto facts_path=dir/"roundtrip.psfacts";
    auto original=std::make_shared<facts::Store>();original->event_count=3;original->line_count=4;
    original->first=10;original->last=20;original->names[7]="thread";original->processes[7]=9;
    original->functions[7].push_back(facts::Function{10,20,2,3,7,7,9,-1,"work","cookie",true,true});
    original->metadata["source_format"]="native_facts";original->metadata["quality"]="partial";
    original->save(facts_path.u8string());
    auto loaded=load_one(facts_path,"native_facts","source-facts");
    assert(loaded.entries[0].store&&loaded.entries[0].store->event_count==3);
    assert(loaded.entries[0].store->function_rows(7).size()==1);
    assert(loaded.entries[0].store->function_rows(7)[0].cookie=="cookie");
    std::weak_ptr<void> lifetime=loaded.entries[0].owner;
    loaded=SourceSet{};assert(lifetime.expired());

    std::uint32_t cancelled=1;bool cancellation=false;
    try{(void)facts::Store::load(facts_path.u8string(),&cancelled);}catch(const std::runtime_error&){cancellation=true;}
    assert(cancellation);
    bool save_cancellation=false;const auto cancelled_save=dir/"cancelled.psfacts";
    try{original->save(cancelled_save.u8string(),&cancelled);}catch(const std::runtime_error&){save_cancellation=true;}
    assert(save_cancellation&&!std::filesystem::exists(cancelled_save));
    const auto corrupt=dir/"corrupt.psfacts";std::filesystem::copy_file(facts_path,corrupt);
    {std::fstream stream(corrupt,std::ios::binary|std::ios::in|std::ios::out);stream.seekp(20);char value=0x7f;stream.write(&value,1);}
    auto damaged=load_one(corrupt,"native_facts","source-damaged");
    assert(!damaged.entries[0].store&&damaged.entries[0].diagnostics.at("status").text()=="failed");
}

void test_trace_streamer_native_import(const std::filesystem::path& dir){
    const auto database=make_trace_streamer_db(dir);
    auto sources=load_one(database,"openharmony_sys_export","official-export","harmony");
    if(!sources.entries[0].store||!sources.entries[0].owner)
        std::cerr<<"TraceStreamer native import failed: "<<sources.entries[0].diagnostics.at("error").text()<<"\n";
    assert(sources.entries.size()==1&&sources.entries[0].store&&sources.entries[0].owner);
    assert(sources.entries[0].diagnostics.at("format").text()=="openharmony_sys_export");
    const auto& store=*sources.entries[0].store;
    assert(store.first==100000&&store.last==300000&&store.event_count==10&&store.quality_count==1);
    assert(store.metadata.at("source_ref_kind").text()=="sqlite_row_id");
    assert(store.metadata.at("parsed_lines").integer()==0);
    assert(store.metadata.at("thread_process_candidates").at("500").items().size()==2);
    assert(store.process_id(500)==nullptr&&store.process_id(600)&&*store.process_id(600)==400);
    assert(store.thread_name(500)&&*store.thread_name(500)=="app");
    const auto& functions=store.function_rows(500);
    assert(functions.size()==4);
    assert(functions[0].name()=="Choreographer#doFrame 1"&&functions[0].line==11);
    assert(functions[1].name()=="B|0|draw"&&functions[1].parent==0&&functions[1].line==12);
    assert(functions[3].asynchronous&&functions[3].cookie=="2147483648"&&functions[3].parent==-1);
    assert(store.state_rows(500).size()==4);
    assert(store.state_rows(500)[0].start()==100000&&store.state_rows(500)[0].end()==120000&&
        store.state_rows(500)[0].line()==1&&store.state_rows(500)[0].end_line()==1);
    assert(store.state_rows(500)[1].kind==1&&store.state_rows(500)[2].kind==5&&store.state_rows(500)[3].kind==4);
    assert(store.metadata.at("nonquantitative_state_counts").at("exited").integer()==1);
    assert(store.metadata.at("nonquantitative_state_counts").at("unknown").integer()==1);
    const auto& wakes=store.wake_rows(500);
    assert(wakes.size()==2&&wakes[0].stamp==120000&&wakes[0].waker()==600&&wakes[0].wakee==500);
    assert(wakes[0].wait_start==100000&&wakes[0].wait_line()==1&&wakes[0].line()==1&&wakes[0].state==3);
    assert(wakes[1].stamp==130000&&wakes[1].wait_start==-1&&wakes[1].wait_line()==-1&&wakes[1].line()==0);
    assert(store.metadata.at("fact_capabilities").at("async_raw_endpoints").text()=="unavailable_from_callstack");
    const auto& priority=store.point_rows("priorities",500);assert(priority.size()==1&&priority[0].a()==120&&priority[0].line()==21);
    const auto& frequency=store.point_rows("cpu_frequencies",0);
    assert(frequency.size()==2&&frequency[0].a()==600000&&frequency[0].line()==31&&frequency[1].a()==500000&&frequency[1].line()==34);
    const auto& limits=store.point_rows("cpu_frequency_limits",0);assert(limits.size()==1&&limits[0].a()==300000&&limits[0].b()==900000);
    const auto blocked=store.blocked_rows(500);
    assert(blocked.size()==1&&blocked[0].at("caller").text()=="lock_wait+0x1"&&blocked[0].at("io_wait").integer()==1);
    assert(blocked[0].at("wait_start_ns").integer()==150000&&blocked[0].at("wait_end_ns").integer()==170000&&
        blocked[0].at("relation_kind").text()=="same_thread_state_row_identity");
    const auto& filemap=store.metadata.at("filemap_events").items();
    assert(filemap.size()==1&&filemap[0].at("ino").integer()==42&&filemap[0].at("page_count").integer()==4);
    assert(store.metadata.at("fact_capabilities").at("binder").text()=="imported_from_callstack_arguments");
    const auto binder=store.event_rows("binder_events");
    assert(binder.size()==2&&binder[0].at("event").text()=="binder_transaction"&&
        binder[0].at("transaction").integer()==77&&binder[0].at("emitter_tid").integer()==500&&
        binder[0].at("dest_proc").integer()==401&&binder[0].at("dest_thread").integer()==600&&
        binder[0].at("reply").integer()==76&&binder[0].at("flags").integer()==9&&
        binder[1].at("event").text()=="binder_transaction_received"&&
        binder[1].at("timestamp_ns").integer()==125000&&binder[1].at("emitter_tid").integer()==600);
    const auto binder_pairs=store.event_rows("binder_pairs");
    assert(binder_pairs.size()==1&&binder_pairs[0].at("transaction").integer()==77&&
        binder_pairs[0].at("start_ns").integer()==115000&&binder_pairs[0].at("end_ns").integer()==125000&&
        binder_pairs[0].at("sender_tid").integer()==500&&binder_pairs[0].at("receiver_tid").integer()==600&&
        !std::get<bool>(binder_pairs[0].at("wait_owner_claim").data));
    assert(store.metadata.at("fact_capabilities").at("file_io").text()=="imported_from_file_system_samples");
    const auto& file_io=store.file_io_rows();
    assert(file_io.size()==3&&store.resource_path(file_io[0].path_id)&&
        *store.resource_path(file_io[0].path_id)=="/data/app.bin"&&file_io[0].path_resolution==0&&
        file_io[1].path_id==file_io[0].path_id&&file_io[1].path_resolution==1&&
        file_io[1].path_source_line==41&&file_io[2].path_id==file_io[0].path_id);
    assert(store.metadata.at("fact_capabilities").at("bio_latency").text()=="imported_from_bio_samples");
    const auto& bio=store.bio_latency_rows();
    assert(bio.size()==1&&bio[0].start==160000&&bio[0].end==180000&&
        store.resource_path(bio[0].path_id)&&*store.resource_path(bio[0].path_id)=="/data/bio.bin");
    const auto asset_path=std::filesystem::u8path(sources.entries[0].recovery_asset.at("path").text());
    assert(std::filesystem::is_regular_file(asset_path));
    auto recovered=load_sources(descriptors_for(database,"openharmony_sys_export","official-export","harmony"),
        Array{sources.entries[0].recovery_asset},Value::object(),ControlView{});
    assert(recovered.entries[0].store&&recovered.entries[0].store->metadata.at("source_format").text()=="openharmony_sys_export");
    assert(recovered.entries[0].store->file_io_rows().size()==3&&recovered.entries[0].store->bio_latency_rows().size()==1);
    sources=SourceSet{};recovered=SourceSet{};
    std::error_code remove_error;std::filesystem::remove(database,remove_error);
    assert(!remove_error&&!std::filesystem::exists(database));
}

void test_trace_streamer_invalid_facts_and_cancellation(const std::filesystem::path& dir){
    const auto ambiguous_binder=make_trace_streamer_db(dir,"ambiguous-binder.db");
    mutate_trace_streamer_db(ambiguous_binder,
        "INSERT INTO callstack VALUES(16,4294967295,'binder receive alternate',130000,1000,3,NULL,'binder',NULL);"
        "INSERT INTO args VALUES(30,4,0,16);");
    auto ambiguous_binder_result=load_one(ambiguous_binder,"openharmony_sys_export","ambiguous-binder");
    assert(ambiguous_binder_result.entries[0].store);
    const auto& ambiguous_binder_store=*ambiguous_binder_result.entries[0].store;
    assert(ambiguous_binder_store.event_rows("binder_events").size()==1&&
        ambiguous_binder_store.event_rows("binder_events")[0].at("event").text()=="binder_transaction");
    assert(ambiguous_binder_store.event_rows("binder_pairs").empty()&&
        ambiguous_binder_store.metadata.at("binder_pairs").at("ambiguous").items().size()==1);

    const auto binder_overflow=make_trace_streamer_db(dir,"binder-overflow.db");
    mutate_trace_streamer_db(binder_overflow,
        "INSERT INTO data_dict VALUES(10,'9223372036854775808');"
        "UPDATE args SET datatype=1,value=10 WHERE argset=30 AND key=3;");
    auto binder_overflow_result=load_one(binder_overflow,"openharmony_sys_export","binder-overflow");
    assert(!binder_overflow_result.entries[0].store&&
        binder_overflow_result.entries[0].diagnostics.at("status").text()=="failed");

    const auto binder_flags_overflow=make_trace_streamer_db(dir,"binder-flags-overflow.db");
    mutate_trace_streamer_db(binder_flags_overflow,
        "INSERT INTO data_dict VALUES(10,'9223372036854775808');"
        "UPDATE args SET datatype=1,value=10 WHERE argset=30 AND key=8;");
    auto binder_flags_result=load_one(binder_flags_overflow,"openharmony_sys_export","binder-flags-overflow");
    assert(!binder_flags_result.entries[0].store&&
        binder_flags_result.entries[0].diagnostics.at("status").text()=="failed");

    const auto overflow=make_trace_streamer_db(dir,"overflow.db");
    mutate_trace_streamer_db(overflow,"UPDATE callstack SET ts=9223372036854775807 WHERE id=11");
    auto overflow_result=load_one(overflow,"openharmony_sys_export","overflow");
    assert(!overflow_result.entries[0].store&&overflow_result.entries[0].diagnostics.at("status").text()=="failed");
    assert(overflow_result.entries[0].diagnostics.at("error").text().find("out of range")!=std::string::npos);

    const auto fractional=make_trace_streamer_db(dir,"fractional.db");
    mutate_trace_streamer_db(fractional,"UPDATE callstack SET dur=1.5 WHERE id=11");
    auto fractional_result=load_one(fractional,"openharmony_sys_export","fractional");
    assert(!fractional_result.entries[0].store&&fractional_result.entries[0].diagnostics.at("status").text()=="failed");
    assert(fractional_result.entries[0].diagnostics.at("error").text().find("numeric")!=std::string::npos);

    const auto invalid_utf8=make_trace_streamer_db(dir,"invalid-utf8.db");
    mutate_trace_streamer_db(invalid_utf8,"UPDATE thread SET name=CAST(X'80' AS TEXT) WHERE itid=1");
    auto utf8_result=load_one(invalid_utf8,"openharmony_sys_export","invalid-utf8");
    assert(!utf8_result.entries[0].store&&utf8_result.entries[0].diagnostics.at("status").text()=="failed");
    assert(utf8_result.entries[0].diagnostics.at("error").text().find("UTF-8")!=std::string::npos);

    const auto invalid_path_utf8=make_trace_streamer_db(dir,"invalid-path-utf8.db");
    mutate_trace_streamer_db(invalid_path_utf8,
        "UPDATE data_dict SET data=CAST(X'80' AS TEXT) WHERE id=11;");
    auto invalid_path_result=load_one(invalid_path_utf8,"openharmony_sys_export","invalid-path-utf8");
    assert(!invalid_path_result.entries[0].store&&
        invalid_path_result.entries[0].diagnostics.at("status").text()=="failed");
    assert(invalid_path_result.entries[0].diagnostics.at("error").text().find("UTF-8")!=std::string::npos);

    const auto ambiguous=make_trace_streamer_db(dir,"ambiguous-wake.db");
    mutate_trace_streamer_db(ambiguous,"UPDATE thread_state SET dur=20000 WHERE id=7");
    auto ambiguous_result=load_one(ambiguous,"openharmony_sys_export","ambiguous-wake");
    assert(ambiguous_result.entries[0].store);
    const auto& ambiguous_wakes=ambiguous_result.entries[0].store->wake_rows(500);
    assert(ambiguous_wakes.size()==2&&ambiguous_wakes[0].wait_start==-1&&ambiguous_wakes[0].line()==0);
    assert(ambiguous_result.entries[0].store->metadata.at("wake_association_ambiguities").items().size()==1);

    std::uint32_t cancelled=1;bool cancellation_observed=false;
    try{(void)load_sources(descriptors_for(overflow,"openharmony_sys_export","cancelled-db","harmony"),
        Array{Value(Object{{"source_id","cancelled-db"},{"path",overflow.u8string()},
            {"format","openharmony_sys_export"},{"status","observed"}})},Value::object(),ControlView{&cancelled});}
    catch(const std::runtime_error&){cancellation_observed=true;}
    assert(cancellation_observed);
    for(const auto& path:{ambiguous_binder,binder_overflow,binder_flags_overflow,overflow,fractional,invalid_utf8,invalid_path_utf8,ambiguous}){
        std::error_code remove_error;std::filesystem::remove(path,remove_error);
        assert(!remove_error&&!std::filesystem::exists(path));
    }
}

void test_invalid_inputs_and_cancellation(const std::filesystem::path& dir){
    const auto bad_utf8=dir/"invalid-utf8.ftrace";
    std::vector<unsigned char> invalid{'a','p','p','-','1',' ','(',' ','1',' ',')',' ','[','0','0','0',']',' ','.','.','.',' ','1','.','0',':',' ','p','r','i','n','t',':',' ',0xff,'\n'};
    write_bytes(bad_utf8,invalid);auto rejected=load_one(bad_utf8,"text_ftrace","invalid");
    assert(!rejected.entries[0].store&&rejected.entries[0].diagnostics.at("status").text()=="failed");
    const auto db=dir/"official.db";{std::ofstream stream(db);stream<<"not a database";}
    auto unsupported=load_one(db,"openharmony_sys_export","db");
    assert(!unsupported.entries[0].store&&unsupported.entries[0].diagnostics.at("status").text()=="failed");
    std::uint32_t cancelled=1;bool observed=false;
    try{(void)load_sources(descriptors_for(bad_utf8,"text_ftrace","cancelled","aosp"),Value::array(),Value::object(),ControlView{&cancelled});}
    catch(const std::runtime_error&){observed=true;}
    assert(observed);

    bool assets_shape_rejected=false;
    try{(void)load_sources(Value::array(),Value::object(),Value::object(),ControlView{});}
    catch(const std::runtime_error&){assets_shape_rejected=true;}
    assert(assets_shape_rejected);
    bool policy_shape_rejected=false;
    try{(void)load_sources(Value::array(),Value::array(),Value::array(),ControlView{});}
    catch(const std::runtime_error&){policy_shape_rejected=true;}
    assert(policy_shape_rejected);
    bool scope_shape_rejected=false;
    try{(void)plan_scopes(SourceSet{},Object{{"kind","trace"},{"metrics","not-an-array"}},
        default_range_policy(),ControlView{});}
    catch(const std::invalid_argument&){scope_shape_rejected=true;}
    assert(scope_shape_rejected);

    const auto nul_asset=Object{{"source_id","nul-path"},{"path",std::string("bad\0path",8)},
        {"format","text_ftrace"},{"status","observed"}};
    auto nul_path=load_sources(descriptors_for(bad_utf8,"text_ftrace","nul-path","aosp"),
        Array{Value(nul_asset)},Value::object(),ControlView{});
    assert(!nul_path.entries[0].store&&nul_path.entries[0].diagnostics.at("status").text()=="failed");
    const auto failed_asset=Object{{"source_id","failed-asset"},{"path",bad_utf8.u8string()},
        {"format","text_ftrace"},{"status","failed"},{"error","staging failed"}};
    auto unadmitted=load_sources(descriptors_for(bad_utf8,"text_ftrace","failed-asset","aosp"),
        Array{Value(failed_asset)},Value::object(),ControlView{});
    assert(!unadmitted.entries[0].store&&unadmitted.entries[0].diagnostics.at("error").text()=="staging failed");
}

void test_damaged_events_and_process_identity(const std::filesystem::path& dir){
    const auto conflict=dir/"process-conflict.ftrace";
    {std::ofstream stream(conflict,std::ios::binary);
        stream<<"com.example.app-100 ( 100) [000] .... 1.000000000: cpu_frequency: state=100 cpu_id=0\n"
              <<"com.example.app-100 ( 101) [000] .... 1.001000000: cpu_frequency: state=200 cpu_id=0\n";}
    auto ambiguous=load_one(conflict,"text_ftrace","process-conflict");
    assert(ambiguous.entries[0].store&&ambiguous.entries[0].store->process_id(100)==nullptr);

    const auto incomplete=dir/"missing-end.ftrace";
    {std::ofstream stream(incomplete,std::ios::binary);
        stream<<"com.example.app-100 ( 100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 88\n";}
    auto missing_end=load_one(incomplete,"text_ftrace","missing-end");
    assert(missing_end.entries[0].store&&missing_end.entries[0].store->open_markers==1);
    assert(missing_end.entries[0].store->function_rows(100).empty());
    auto incomplete_plan=plan_scopes(missing_end,Object{{"kind","trace"}},default_range_policy(),ControlView{});
    assert(incomplete_plan.frames->rows.empty());

    const auto malformed=dir/"damaged-marker.ftrace";
    {std::ofstream stream(malformed,std::ios::binary);
        stream<<"com.example.app-100 ( 100) [000] .... 1.000000000: print: B|not-a-pid|Choreographer#doFrame 88\n";}
    auto damaged=load_one(malformed,"text_ftrace","damaged-marker");
    assert(damaged.entries[0].store&&damaged.entries[0].store->quality_count>0);
    assert(damaged.entries[0].store->function_rows(100).empty());

    const auto regression=dir/"clock-regression.ftrace";
    {std::ofstream stream(regression,std::ios::binary);
        stream<<"com.example.app-100 ( 100) [000] .... 1.100000000: cpu_frequency: state=100 cpu_id=0\n"
              <<"com.example.app-100 ( 100) [000] .... 1.000000000: cpu_frequency: state=200 cpu_id=0\n";}
    auto out_of_order=load_one(regression,"text_ftrace","clock-regression");
    assert(!out_of_order.entries[0].store&&out_of_order.entries[0].diagnostics.at("status").text()=="failed");

    const auto largest=dir/"int64-max-time.ftrace";
    {std::ofstream stream(largest,std::ios::binary);
        stream<<"com.example.app-100 ( 100) [000] .... 9223372036.854775807: cpu_frequency: state=100 cpu_id=0\n";}
    auto max_time=load_one(largest,"text_ftrace","int64-max-time");
    assert(max_time.entries[0].store&&max_time.entries[0].store->first==std::numeric_limits<I>::max());

    const auto overflow=dir/"time-overflow.ftrace";
    {std::ofstream stream(overflow,std::ios::binary);
        stream<<"com.example.app-100 ( 100) [000] .... 9223372036.854775808: cpu_frequency: state=100 cpu_id=0\n";}
    auto overflow_time=load_one(overflow,"text_ftrace","time-overflow");
    assert(!overflow_time.entries[0].store&&overflow_time.entries[0].diagnostics.at("status").text()=="failed");
}
}

int main(){
    const auto dir=std::filesystem::temp_directory_path()/"perfsage-native-agent1-contract";
    std::filesystem::remove_all(dir);std::filesystem::create_directories(dir);
    try {
        test_drawing_observation_requires_complete_function_facts();
        test_native_text_and_scope_semantics(dir);
        test_harmony_frame_identity_and_startup(dir);
        test_harmony_startup_present_fence_boundary();
        test_startup_draw_identity_refusal();
        test_frame_identity_across_render_contexts();
        test_sys_and_fact_store_persistence(dir);
        test_trace_streamer_native_import(dir);
        test_trace_streamer_invalid_facts_and_cancellation(dir);
        test_invalid_inputs_and_cancellation(dir);
        test_damaged_events_and_process_identity(dir);
        std::filesystem::remove_all(dir);
        std::cout<<"native Agent 1 source/scope contract tests passed\n";
    } catch(const std::exception& error) {
        std::cerr<<"native Agent 1 contract test failed: "<<error.what()<<"\n";
        return 1;
    }
}
