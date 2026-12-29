#include "trace_time.h"
#include "trace_lexer_line.h"
#include "event_decode_registry.h"
#include <boost/container/flat_set.hpp>
#include "analysis_unit_contract.h"
#include "unit_execution_progress.h"
#include "unit_source_lanes.h"
#include "trace_source_metadata.h"
#include "priority_semantics.h"
#include "mapped_input.h"
#include "summary_text_index.h"
#include "window_source_index.h"
#include "lock_owner_resolution.h"
#include "state_queries.h"
#include "unit_clock.h"
#include "unit_json.h"
#include "cpu_frequency_tracepoints.h"
#include "frame_marker_prefix.h"
#include "harmony_frame_marker.h"
#include "package_identity.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <charconv>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <exception>
#include <thread>
#include <limits>
#include <map>
#include <memory>
#include <optional>
#include <regex>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <dlfcn.h>
#endif

int perfsage_sys_operation_scheduler_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**,const std::int64_t*,std::size_t)noexcept;
int perfsage_sys_startup_catalogue_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**)noexcept;
int perfsage_sys_block_facts_build(const perfsage::unit::WindowSourceIndex&,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**)noexcept;
int perfsage_sys_indexed_facts_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**,int,const std::int64_t*,std::size_t,std::shared_ptr<void>&,
    const perfsage::unit::WindowSourceIndex*)noexcept;

namespace perfsage::unit {
// Only the second pass knows the windows. Keep the observations needed
// across gaps, without a full header index or a retained source buffer.
struct TextBlockIndex {
    struct Transition {
        // The line starts within a 16 KiB span. A zero kind offset keeps the
        // original wide gap-only transition, including noncanonical layouts.
        std::uint32_t line:14,cpu:8,state:3,kind_start:7;
        enum : unsigned { preempted=1,running=2,wakeup=5,waking=6,wakeup_new=7 };
        struct Wide {std::uint32_t elapsed_us,prev,next;};
        struct Detail {
            std::uint16_t elapsed_us,prev,next,tid;
            std::uint32_t name_start:5,name_length:5,prev_priority:11,next_priority:11;
        };
        union {Wide wide;Detail detail;};
        Wide transition()const {
            return kind_start?Wide{detail.elapsed_us,detail.prev,detail.next}:wide;
        }
        void restore(std::string_view line_text,std::int64_t base,PerfSageTraceLine& row,
                facts::SchedulerPayload& schedule)const {
            const bool sw=state<wakeup;
            row.valid=1;row.cpu=cpu;row.tid=detail.tid;row.line_number=1;row.line_length=line_text.size();
            row.timestamp_ns=base+std::int64_t(detail.elapsed_us)*1000;
            row.name_start=detail.name_start;row.name_length=detail.name_length;
            row.kind_start=kind_start;
            row.kind_length=sw?sizeof("sched_switch")-1:state==waking?sizeof("sched_waking")-1:
                state==wakeup_new?sizeof("sched_wakeup_new")-1:sizeof("sched_wakeup")-1;
            row.body_start=row.kind_start+row.kind_length+2;
            row.body_length=line_text.size()-row.body_start;
            // canonical_schedule validated the exact layout on this lease.
            // Recover only the strings, including the original next_info spelling.
            const auto body=line_text.substr(row.body_start);
            schedule.prev=detail.prev;schedule.next=detail.next;
            schedule.next_priority=int(detail.next_priority)-1024;
            schedule.pstate.reset();schedule.success.reset();schedule.has_next_comm=true;
            if(sw) {
                schedule.prev_priority=int(detail.prev_priority)-1024;
                schedule.state=state==preempted?"R+":state==running?"R":state==3?"S":"D";
                constexpr std::size_t from=sizeof("prev_comm=")-1;
                schedule.prev_comm.assign(body.substr(from,body.find(' ',from)-from));
                constexpr std::string_view next=" ==> next_comm=",info=" next_info=";
                const auto begin=body.find(next)+next.size();
                const auto end=body.find(' ',begin);
                schedule.next_comm.assign(body.substr(begin,end-begin));
                const auto extra=body.find(info,end);
                schedule.has_next_info=extra!=std::string_view::npos;
                if(schedule.has_next_info)schedule.next_info.assign(body.substr(extra+info.size()));
                else schedule.next_info.clear();
            } else {
                schedule.prev_priority.reset();schedule.prev_comm.clear();schedule.state.clear();
                schedule.has_next_info=false;schedule.next_info.clear();
                constexpr std::size_t from=sizeof("comm=")-1;
                schedule.next_comm.assign(body.substr(from,body.find(' ',from)-from));
            }
        }
    };
    static_assert(sizeof(Transition)==16);
    struct SourceLine {
        std::uint16_t line,offset;
        std::string bytes;
    };
    struct Span {
        std::size_t start=0,end=0,first_end=0;
        std::uint64_t first_line=0,next_line=0,events=0;
        std::int64_t first=-1,last=0,transition_base=0;
        std::size_t source_bytes=0;
        bool read=false;
        std::vector<Transition> transitions;
        std::vector<SourceLine> source_lines;
    };
    std::vector<Span> spans;
    facts::Value lock_processes,lock_threads,process_names;
};
}

namespace {
using perfsage::facts::Array;
using perfsage::facts::Builder;
using perfsage::facts::Event;
using perfsage::facts::Function;
using perfsage::facts::Object;
using perfsage::facts::Store;
using perfsage::facts::Value;
using I=std::int64_t;

// Windowed inputs are streamed into a catalogue or selected fact ranges.
// Original file bytes are not their retained parser working set. Keep the
// legacy byte window for full parsing; source count/path ownership still gate
// every batch in load_sources below.
constexpr std::uintmax_t parallel_source_weight(std::uintmax_t bytes,bool windowed) noexcept {
    return windowed?0:bytes;
}
static_assert(parallel_source_weight(2ULL*1024*1024*1024,true)==0);
static_assert(parallel_source_weight(2ULL*1024*1024*1024,false)>1024ULL*1024*1024);

// Whole-input emptiness is distinct from corruption, budgets and cancellation.
struct NoUsableEvents:perfsage::EmptyInputError {using perfsage::EmptyInputError::EmptyInputError;};
struct ParseBudgetExceeded:perfsage::InputSizeLimitExceeded {using perfsage::InputSizeLimitExceeded::InputSizeLimitExceeded;};

using NativeTraceLine=PerfSageTraceLine;

extern "C" int perfsage_trace_lexer_abi();
extern "C" int perfsage_lex_ftrace_headers(const char*,std::size_t,NativeTraceLine*,std::size_t,
                                     std::size_t,std::size_t*);
extern "C" int perfsage_decode_ftrace_payload(const char*,std::size_t,NativeTraceLine*);
extern "C" int perfsage_sys_facts_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**);
extern "C" int perfsage_sys_metadata_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**);
extern "C" int perfsage_sys_catalogue_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**);
extern "C" int perfsage_sys_window_facts_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**,const std::int64_t*,std::size_t);
extern "C" const char* perfsage_sys_facts_error();
extern "C" void perfsage_facts_free(void*);

struct sqlite3;
struct sqlite3_stmt;
constexpr int kSqliteOk=0,kSqliteRow=100,kSqliteDone=101;
constexpr int kSqliteInteger=1,kSqliteFloat=2,kSqliteText=3,kSqliteNull=5;
constexpr int kSqliteOpenReadOnly=0x00000001;
class SqliteUnavailable:public std::runtime_error {
public:using std::runtime_error::runtime_error;
};

class SqliteApi {
public:
    using OpenV2=int(*)(const char*,sqlite3**,int,const char*);
    using CloseV2=int(*)(sqlite3*);
    using Errmsg=const char*(*)(sqlite3*);
    using PrepareV2=int(*)(sqlite3*,const char*,int,sqlite3_stmt**,const char**);
    using Step=int(*)(sqlite3_stmt*);
    using Finalize=int(*)(sqlite3_stmt*);
    using ColumnCount=int(*)(sqlite3_stmt*);
    using ColumnName=const char*(*)(sqlite3_stmt*,int);
    using ColumnType=int(*)(sqlite3_stmt*,int);
    using ColumnInt64=long long(*)(sqlite3_stmt*,int);
    using ColumnDouble=double(*)(sqlite3_stmt*,int);
    using ColumnText=const unsigned char*(*)(sqlite3_stmt*,int);
    using ColumnBytes=int(*)(sqlite3_stmt*,int);
    using BusyTimeout=int(*)(sqlite3*,int);
    using ProgressHandler=void(*)(sqlite3*,int,int(*)(void*),void*);
    using BindText=int(*)(sqlite3_stmt*,int,const char*,int,void(*)(void*));
    using BindInt64=int(*)(sqlite3_stmt*,int,long long);

    SqliteApi() {
#if defined(_WIN32)
        library_=LoadLibraryExW(L"winsqlite3.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
#else
        library_=dlopen("libsqlite3.so.0",RTLD_NOW|RTLD_LOCAL);
        if(!library_)library_=dlopen("libsqlite3.so",RTLD_NOW|RTLD_LOCAL);
        if(!library_)library_=dlopen("libsqlite3.dylib",RTLD_NOW|RTLD_LOCAL);
#endif
        if(!library_)throw SqliteUnavailable("native SQLite runtime is unavailable for Trace Streamer export");
        try {
            open_v2=load<OpenV2>("sqlite3_open_v2");close_v2=load<CloseV2>("sqlite3_close_v2");
            errmsg=load<Errmsg>("sqlite3_errmsg");prepare_v2=load<PrepareV2>("sqlite3_prepare_v2");
            step=load<Step>("sqlite3_step");finalize=load<Finalize>("sqlite3_finalize");
            column_count=load<ColumnCount>("sqlite3_column_count");column_name=load<ColumnName>("sqlite3_column_name");
            column_type=load<ColumnType>("sqlite3_column_type");column_int64=load<ColumnInt64>("sqlite3_column_int64");
            column_double=load<ColumnDouble>("sqlite3_column_double");column_text=load<ColumnText>("sqlite3_column_text");
            column_bytes=load<ColumnBytes>("sqlite3_column_bytes");busy_timeout=load<BusyTimeout>("sqlite3_busy_timeout");
            progress_handler=load<ProgressHandler>("sqlite3_progress_handler");bind_text=load<BindText>("sqlite3_bind_text");
            bind_int64=load<BindInt64>("sqlite3_bind_int64");
        } catch(...) {unload();throw;}
    }
    ~SqliteApi(){unload();}
    SqliteApi(const SqliteApi&)=delete;
    SqliteApi& operator=(const SqliteApi&)=delete;

    OpenV2 open_v2=nullptr;CloseV2 close_v2=nullptr;Errmsg errmsg=nullptr;PrepareV2 prepare_v2=nullptr;
    Step step=nullptr;Finalize finalize=nullptr;ColumnCount column_count=nullptr;ColumnName column_name=nullptr;
    ColumnType column_type=nullptr;ColumnInt64 column_int64=nullptr;ColumnDouble column_double=nullptr;
    ColumnText column_text=nullptr;ColumnBytes column_bytes=nullptr;BusyTimeout busy_timeout=nullptr;
    ProgressHandler progress_handler=nullptr;BindText bind_text=nullptr;BindInt64 bind_int64=nullptr;
private:
    void* library_=nullptr;
    void unload()noexcept {
#if defined(_WIN32)
        if(library_)FreeLibrary(static_cast<HMODULE>(library_));
#else
        if(library_)dlclose(library_);
#endif
        library_=nullptr;
    }
    template<class T>T load(const char* name) {
#if defined(_WIN32)
        const auto symbol=reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(library_),name));
#else
        const auto symbol=dlsym(library_,name);
#endif
        if(!symbol)throw SqliteUnavailable(std::string("native SQLite runtime lacks ")+name);
        return reinterpret_cast<T>(symbol);
    }
};

class SqliteDb {
public:
    SqliteDb(SqliteApi& api,const std::string& path,const perfsage::unit::ControlView& control):api_(api) {
        const auto utf8_path=std::filesystem::u8path(path).u8string();
        const auto result=api_.open_v2(utf8_path.c_str(),&db_,kSqliteOpenReadOnly,nullptr);
        if(result!=kSqliteOk) {const auto message=error();if(db_)api_.close_v2(db_);db_=nullptr;
            throw std::runtime_error("cannot open official Trace Streamer database: "+message);}
        try {
            if(api_.busy_timeout(db_,5000)!=kSqliteOk)throw std::runtime_error("cannot configure SQLite read timeout");
            api_.progress_handler(db_,1000,[](void* value)->int {
                const auto* view=static_cast<const perfsage::unit::ControlView*>(value);
                return view->cancelled&&*view->cancelled?1:0;
            },const_cast<perfsage::unit::ControlView*>(&control));
            run("BEGIN");
        } catch(...) {api_.close_v2(db_);db_=nullptr;throw;}
    }
    ~SqliteDb(){if(db_)api_.close_v2(db_);}
    SqliteDb(const SqliteDb&)=delete;SqliteDb& operator=(const SqliteDb&)=delete;
    sqlite3* get()const noexcept{return db_;}
    std::string error()const {const auto* value=db_?api_.errmsg(db_):nullptr;return value?std::string(value):"SQLite error";}
    void run(const char* sql) {
        sqlite3_stmt* statement=nullptr;const auto result=api_.prepare_v2(db_,sql,-1,&statement,nullptr);
        if(result!=kSqliteOk)throw std::runtime_error(error());
        const auto step_result=api_.step(statement);api_.finalize(statement);
        if(step_result!=kSqliteDone)throw std::runtime_error(error());
    }
private:
    SqliteApi& api_;sqlite3* db_=nullptr;
};

class SqliteStatement {
public:
    SqliteStatement(SqliteApi& api,SqliteDb& db,const std::string& sql):api_(api),db_(db) {
        if(api_.prepare_v2(db_.get(),sql.c_str(),static_cast<int>(sql.size()),&statement_,nullptr)!=kSqliteOk)
            throw std::runtime_error("invalid official Trace Streamer query: "+db_.error());
    }
    ~SqliteStatement(){if(statement_)api_.finalize(statement_);}
    SqliteStatement(const SqliteStatement&)=delete;SqliteStatement& operator=(const SqliteStatement&)=delete;
    void bind_text(int index,const std::string& value) {
        if(api_.bind_text(statement_,index,value.c_str(),static_cast<int>(value.size()),nullptr)!=kSqliteOk)
            throw std::runtime_error("cannot bind official Trace Streamer query: "+db_.error());
    }
    void bind_int64(int index,std::int64_t value) {
        if(api_.bind_int64(statement_,index,static_cast<long long>(value))!=kSqliteOk)
            throw std::runtime_error("cannot bind official Trace Streamer query: "+db_.error());
    }
    bool next() {
        const auto result=api_.step(statement_);
        if(result==kSqliteRow)return true;if(result==kSqliteDone)return false;
        throw std::runtime_error("official Trace Streamer query failed: "+db_.error());
    }
    int type(int column)const{return api_.column_type(statement_,column);}
    bool is_null(int column)const{return type(column)==kSqliteNull;}
    std::int64_t integer(int column,const char* label,bool allow_float=false)const {
        const auto kind=type(column);
        if(kind!=kSqliteInteger&&!(allow_float&&kind==kSqliteFloat))
            throw std::runtime_error(std::string("official Trace Streamer ")+label+" must be numeric");
        if(kind==kSqliteFloat) {
            const auto value=api_.column_double(statement_,column);
            if(!std::isfinite(value)||static_cast<long double>(value)<
                   static_cast<long double>((std::numeric_limits<std::int64_t>::min)())||
               static_cast<long double>(value)>static_cast<long double>((std::numeric_limits<std::int64_t>::max)()))
                throw std::runtime_error(std::string("official Trace Streamer ")+label+" is outside signed 64-bit range");
            return static_cast<std::int64_t>(value);
        }
        return static_cast<std::int64_t>(api_.column_int64(statement_,column));
    }
    std::string text(int column,const char* label,std::size_t limit=(std::numeric_limits<std::size_t>::max)())const {
        if(type(column)==kSqliteNull)return {};
        if(type(column)!=kSqliteText)throw std::runtime_error(std::string("official Trace Streamer ")+label+" must be text");
        const auto* value=api_.column_text(statement_,column);const auto size=api_.column_bytes(statement_,column);
        if(size<0||std::size_t(size)>limit)throw ParseBudgetExceeded(std::string("official Trace Streamer ")+label+" exceeds record budget");
        if(size==0)return {};
        if(!value)throw std::runtime_error(std::string("official Trace Streamer ")+label+" is unavailable");
        std::string result(reinterpret_cast<const char*>(value),std::size_t(size));
        if(!perfsage::facts::valid_utf8(result))throw std::runtime_error(std::string("invalid UTF-8 in official Trace Streamer ")+label);
        return result;
    }
    int columns()const{return api_.column_count(statement_);}
private:
    SqliteApi& api_;SqliteDb& db_;sqlite3_stmt* statement_=nullptr;
};

bool cancelled(const perfsage::unit::ControlView& control) {
    return control.cancelled && *control.cancelled != 0;
}
void check_cancelled(const perfsage::unit::ControlView& control) {
    if (cancelled(control)) throw std::runtime_error("source loading cancelled");
}

const Object* object(const Value& value) { return std::get_if<Object>(&value.data); }
const Array* array(const Value& value) { return std::get_if<Array>(&value.data); }
const std::string* string(const Value& value) { return std::get_if<std::string>(&value.data); }
const std::int64_t* integer(const Value& value) { return std::get_if<std::int64_t>(&value.data); }
std::string text(const Value& value) {
    const auto* result=string(value);return result?*result:std::string();
}
bool boolean_value(const Value& value,bool fallback=false) {
    const auto* result=std::get_if<bool>(&value.data);return result?*result:fallback;
}
std::int64_t positive_limit(const Value& policy,const char* name,std::int64_t fallback) {
    const auto* fields=object(policy);if(!fields)return fallback;
    const auto found=fields->find(name);if(found==fields->end())return fallback;
    const auto* result=integer(found->second);
    if(!result||*result<=0)throw std::runtime_error(std::string("parser_policy.")+name+" must be a positive integer");
    return *result;
}

// Production passes the immutable run configuration; direct parser clients
// still use the narrow max_* policy. Resolve once for parsing and recovery.
std::int64_t parser_limit(const Value& policy,const char* name,const char* budget_name,std::int64_t fallback) {
    const auto& budgets=policy.at("budgets");
    if(!budgets.null()) {
        const auto* fields=object(budgets);
        if(!fields)throw std::invalid_argument("budgets must be an object");
        if(fields->count(budget_name))return positive_limit(budgets,budget_name,fallback);
        if(fields->count(name))return positive_limit(budgets,name,fallback);
    }
    return positive_limit(policy,name,fallback);
}

std::string lower(std::string value) {
    std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return char(std::tolower(c));});
    return value;
}
std::string extension(const std::string& path) {
    return lower(std::filesystem::u8path(path).extension().u8string());
}
std::string descriptor_status(const Value& descriptor) {
    const auto value=text(descriptor.at("status"));
    return value.empty()?"observed":value;
}

struct Asset {
    std::string path,format;
    const Value* value=nullptr;
};
bool matches_source(const Value& asset,std::size_t index,const Value& descriptor) {
    const auto* fields=object(asset);if(!fields)return false;
    const auto sid=text(asset.at("source_id"));
    const auto candidate=text(descriptor.at("source_id"));
    if(sid.empty()||candidate.empty()||sid!=candidate)return false;
    const auto position=fields->find("source_index");
    if(position!=fields->end()) {
        const auto* value=integer(position->second);
        if(!value||*value<0||std::uint64_t(*value)!=index)
            throw std::runtime_error("prepared input asset source_index conflicts with source_id order");
    }
    return true;
}
Asset asset_for(const Value& assets,std::size_t index,const Value& descriptor) {
    const auto* rows=array(assets);if(!rows)return {};
    const Value* selected=nullptr;
    for(const auto& row:*rows)if(matches_source(row,index,descriptor)) {
        if(selected)throw std::runtime_error("more than one prepared asset matches a source descriptor");
        selected=&row;
    }
    if(!selected)return {};
    return {text(selected->at("path")),text(selected->at("format")),selected};
}

Value source_identity(const Value& descriptor) {
    Object identity;
    for(const auto* key:{"source_id","path","sha256","side","file_identity","local_copy_identity",
                         "plan_identity","test_case_name","test_case_execution_id"}) {
        const auto& value=descriptor.at(key);if(!value.null())identity.emplace(key,value);
    }
    return identity;
}
bool text_trace(const std::string& format,const std::string& path);

Value parser_identity(const Value& descriptor,const Value& policy,const Value& input) {
    const auto& override=descriptor.at("present_fence_adapter");
    const auto& configured=policy.at("present_fence_adapter");
    Object identity{{"schema","native-fact-parser/2"},{"parser_generation",11},{"fact_store_generation",4},
        {"max_events",parser_limit(policy,"max_events","max_events_per_trace",1000000)},
        {"max_record_bytes",parser_limit(policy,"max_record_bytes","max_record_bytes",65536)},
        {"present_fence_adapter",override.null()?configured:override}};
    const auto format=descriptor.at("format").text();
    const auto prepared_format=input.at("format").text();
    const auto suffix=extension(descriptor.at("path").text());
    if(text_trace(format,descriptor.at("path").text())||text_trace(prepared_format,"")) {
        identity["text_header_grammar"]="event-before-metadata/1";
        identity["atrace_preamble"]="capture-and-trace-header/1";
        identity["text_process_ownership"]="explicit-tgid-first/1";
        identity["text_private_process_header"]="unique-main-comm-suffix/1";
        identity["text_ipa_limit_origin"]="adjacent-limit-write/1";
        identity["text_thermal_limit_evidence"]="same-writer-cap/1";
    }
    identity["raw_frame_context_points"]="atrace-window-visibility-dumper-activity/2";
    identity["operation_launch_outcomes"]="atrace-framework-completion/1";
    if(format=="trace_streamer_db"||format=="openharmony_sys_export"||
       prepared_format=="trace_streamer_db"||prepared_format=="openharmony_sys_export"||
       suffix==".db"||suffix==".sqlite") {
        identity["frame_timeline_fields"]="composition/1";
        identity["sqlite_metadata_fields"]="capture-integrity/1";
    }
    return identity;
}
Value input_identity(const Value& asset) {
    Object identity{{"schema","native-input-asset-identity/1"}};
    for(const auto* key:{"source_id","format","sha256","file_identity","local_copy_identity",
                         "conversion","trace_streamer_identity","source_supplement"}) {
        const auto& value=asset.at(key);if(!value.null())identity.emplace(key,value);
    }
    return identity;
}
Value recovery_identity(const Value& descriptor,const Value& policy,const Value& asset) {
    const auto input=input_identity(asset);
    return Object{{"source",source_identity(descriptor)},
        {"parser",parser_identity(descriptor,policy,input)},{"input",input}};
}
bool is_recovery_asset(const Asset& asset) {
    return asset.value&&text(asset.value->at("schema"))=="native-fact-asset/1";
}
void validate_recovery_context(const Value& identity,const Value& descriptor,const Value& policy) {
    if(!object(identity)||identity.at("source").json()!=source_identity(descriptor).json()||
       identity.at("parser").json()!=parser_identity(descriptor,policy,identity.at("input")).json()||
       !object(identity.at("input")))
        throw std::runtime_error("native recovery asset identity does not match source and parser policy");
}
// Runtime input identities can contain lossless external integers. Keep
// their canonical boundary JSON opaque to the durable Trace fact scalar codec.
Value durable_recovery_identity(const Value& identity) {
    return Object{{"schema","native-recovery-identity-envelope/1"},
        {"canonical_json",identity.json()}};
}
bool recovery_identity_matches(const Value& stored,const Value& expected) {
    const auto* fields=object(stored);if(!fields)return false;
    const auto schema=fields->find("schema");
    if(schema==fields->end()) {
        // Existing small-integer object metadata remains readable. Large
        // identity integers could never be committed by the old fact codec.
        return stored.json()==expected.json();
    }
    const auto* canonical=std::get_if<std::string>(&stored.at("canonical_json").data);
    return fields->size()==2&&schema->second.text()=="native-recovery-identity-envelope/1"&&
        canonical&&*canonical==expected.json();
}

std::shared_ptr<Store> load_summary_full_facts(const std::string& path,const Asset& asset,
        const Value& identity,std::uint64_t maximum,const perfsage::unit::ControlView& control) {
    const auto fact_path=asset.value->at("_summary_full_fact_path").text();
    const auto& input=identity.at("input");
    const auto checksum=input.at("sha256").text();
    if(fact_path.empty()||checksum.empty()||std::filesystem::file_size(perfsage::native_io_path(path))>maximum)
        return {};
    try {
        auto facts=std::make_shared<Store>(Store::load(fact_path,control.cancelled));
        const auto& metadata=facts->metadata.at("native_recovery_identity");
        const auto saved=metadata.at("schema").text()=="native-recovery-identity-envelope/1"?
            perfsage::unit::parse_json(metadata.at("canonical_json").text()):metadata;
        const auto& saved_input=saved.at("input");
        // Preanalysis can read a validated staging copy. Its storage identity
        // may differ, while the frozen raw checksum and parser must agree.
        if(saved.at("source").json()!=identity.at("source").json()||
           saved.at("parser").json()!=identity.at("parser").json()||
           saved_input.at("format").text()!=asset.format||saved_input.at("sha256").text()!=checksum)
            return {};
        return facts;
    } catch(const std::exception& error) {
        if(control.cancelled&&*control.cancelled)throw;
        std::fprintf(stderr,"[native_summary_preanalysis_facts] status=unavailable reason=%s\n",error.what());
        return {};
    }
}
void validate_recovery_asset(const Asset& asset,const Store& store,const Value& expected) {
    if(!is_recovery_asset(asset))return;
    if(asset.format!="native_facts"||
       text(asset.value->at("format"))!="native_facts"||
       integer(asset.value->at("fact_generation"))==nullptr||
       *integer(asset.value->at("fact_generation"))!=4)
        throw std::runtime_error("unsupported native recovery asset generation");
    if(asset.value->at("identity").json()!=expected.json()||
       !recovery_identity_matches(store.metadata.at("native_recovery_identity"),expected))
        throw std::runtime_error("native recovery asset identity does not match source and parser policy");
}
std::string persist_recovery(Store& store,const Value& descriptor,const Value& asset_value,
    const Value& identity,const perfsage::unit::ControlView& control,Value& recovery_asset) {
    const auto* asset_fields=object(asset_value);if(!asset_fields)return "prepared input asset is unavailable";
    const auto cache_directory=text(asset_value.at("cache_directory"));
    if(cache_directory.empty())return "prepared input asset has no cache_directory";
    if(cache_directory.find('\0')!=std::string::npos)return "prepared input asset cache_directory contains NUL";
    store.metadata["native_recovery_identity"]=durable_recovery_identity(identity);
    const auto directory=std::filesystem::u8path(cache_directory);
    std::filesystem::create_directories(perfsage::native_io_path(cache_directory));
    const auto final_path=directory/"facts.psfacts";
    static std::atomic<std::uint64_t> sequence{0};
    const auto nonce=std::chrono::steady_clock::now().time_since_epoch().count()^
        static_cast<decltype(std::chrono::steady_clock::now().time_since_epoch().count())>(sequence.fetch_add(1));
    auto temporary=final_path;temporary+=std::string(".tmp-")+std::to_string(nonce);
    try {
        check_cancelled(control);
        store.save(temporary.u8string(),control.cancelled);
        check_cancelled(control);
        std::error_code error;
        const auto temporary_io=perfsage::native_io_path(temporary.u8string());
        const auto final_io=perfsage::native_io_path(final_path.u8string());
        std::filesystem::rename(temporary_io,final_io,error);
        if(error) {
            // Windows does not replace an existing destination with rename.
            std::error_code remove_error;std::filesystem::remove(final_io,remove_error);
            error.clear();std::filesystem::rename(temporary_io,final_io,error);
        }
        if(error)throw std::filesystem::filesystem_error("cannot commit native fact asset",temporary,final_path,error);
    } catch(...) {
        std::error_code ignored;std::filesystem::remove(perfsage::native_io_path(temporary.u8string()),ignored);throw;
    }
    const auto source_id=text(descriptor.at("source_id"));
    recovery_asset=Object{{"schema","native-fact-asset/1"},{"source_id",source_id},
        {"path",final_path.u8string()},{"format","native_facts"},{"fact_generation",4},
        {"identity",identity}};
    // Recovery changes only the fact transport, never source provenance.
    // The second analysis pass must retain the same conversion/archive and
    // backend identity without pretending the .psfacts path is the input.
    for(const auto* key:{"conversion","archive_member","adapter_caveats","trace_streamer_identity"})
        if(!asset_value.at(key).null())recovery_asset[key]=asset_value.at(key);
    return {};
}

void set_failure(perfsage::unit::SourceEntry& entry,const std::string& status,const std::string& message) {
    entry.store=nullptr;entry.owner.reset();
    entry.descriptor["status"]=status;entry.descriptor["error"]=message;
    const std::string family_status=status=="unsupported"?"unavailable":"failed";
    Object coverage;
    for(const auto* family:{"scheduler","functions","async_markers","thread_lifecycle","clock_sync",
        "priorities","cpu_frequency","cpu_frequency_limits","wakeup","blocked_reasons","binder",
        "io_intervals","filemap","file_io","bio_latency","interrupts","cpu_idle","present_signals",
        "nonquantitative_states","block_requests"})
        coverage[family]=Object{{"status",family_status},{"row_count",0},{"complete",false},{"reason",message}};
    entry.diagnostics=Object{{"status",status},{"error",message},
        {"fact_family_coverage",Object{{"schema","native-fact-family-coverage/1"},
            {"families",Value(std::move(coverage))}}}};
}

std::uint64_t family_rows(const Store& store,const std::string& family) {
    std::uint64_t count=0;
    auto add=[&](std::uint64_t value){
        if(value>(std::numeric_limits<std::uint64_t>::max)()-count)
            throw std::runtime_error("native fact-family row count overflow");
        count+=value;
    };
    if(family=="scheduler")for(const auto& row:store.states)add(row.second.size());
    else if(family=="functions")for(const auto& row:store.functions)add(row.second.size());
    else if(family=="async_markers") {
        add(store.metadata.at("catalogue_async_endpoint_count").integer());
        if(const auto* rows=store.metadata_family("async_marker_endpoints"))if(const auto* values=std::get_if<Array>(&rows->data))add(values->size());
        for(const auto& thread:store.functions)for(const auto& row:thread.second)if(row.asynchronous)add(1);
    } else if(family=="thread_lifecycle") {
        if(const auto* rows=store.metadata_family("thread_lifecycles"))if(const auto* mapping=std::get_if<Object>(&rows->data))
            for(const auto& row:*mapping)if(const auto* values=std::get_if<Array>(&row.second.data))add(values->size());
    } else if(family=="clock_sync") {
        if(const auto* rows=store.metadata_family("clock_sync_points"))if(const auto* values=std::get_if<Array>(&rows->data))add(values->size());
    } else if(family=="priorities"||family=="cpu_frequency"||family=="cpu_frequency_limits") {
        const auto key=family=="cpu_frequency"?"cpu_frequencies":family=="cpu_frequency_limits"?"cpu_frequency_limits":"priorities";
        const auto found=store.timelines.find(key);if(found!=store.timelines.end())for(const auto& row:found->second)add(row.second.size());
    } else if(family=="wakeup")for(const auto& row:store.wakes)add(row.second.size());
    else if(family=="blocked_reasons"&&!store.blocked.empty()){
        for(const auto& row:store.blocked)add(row.second.size());
    }
    else if(family=="file_io")add(store.file_io_rows().size());
    else if(family=="bio_latency")add(store.bio_latency_rows().size());
    else {
        const char* key=family=="binder"?"binder_events":family=="blocked_reasons"?"blocked_reasons":
            family=="block_requests"?"block_requests":family=="io_intervals"?"io_intervals":family=="filemap"?"filemap_events":
            family=="interrupts"?"interrupt_intervals":family=="cpu_idle"?"cpu_idle_intervals":
            family=="present_signals"?"present_signals":family=="nonquantitative_states"?"nonquantitative_state_counts":nullptr;
        if(key&&Store::compact_family(key))add(store.event_rows(key).size());
        else if(key)if(const auto* rows=store.metadata_family(key)) {
            if(const auto* values=std::get_if<Array>(&rows->data))add(values->size());
            else if(const auto* mapping=std::get_if<Object>(&rows->data))for(const auto& row:*mapping) {
                if(const auto* values=std::get_if<Array>(&row.second.data))add(values->size());
                else if(family=="nonquantitative_states")if(const auto* value=std::get_if<I>(&row.second.data);value&&*value>0)add(std::uint64_t(*value));
            }
        }
    }
    return count;
}

Value fact_family_coverage(const Store& store,const std::string& format,bool recovered) {
    static const std::array<const char*,20> families{{"scheduler","functions","async_markers","thread_lifecycle",
        "clock_sync","priorities","cpu_frequency","cpu_frequency_limits","wakeup","blocked_reasons","binder",
        "io_intervals","filemap","file_io","bio_latency","interrupts","cpu_idle","present_signals",
        "nonquantitative_states","block_requests"}};
    const auto* existing=object(store.metadata.at("fact_family_coverage"));
    if(recovered&&existing) {
        Value retained=store.metadata.at("fact_family_coverage");
        if(retained.at("families").at("block_requests").null())
            retained["families"]["block_requests"]=Object{{"status","unavailable"},{"row_count",0},
                {"complete",false},{"reason","block_request_coverage_not_recorded_in_retained_asset"}};
        return retained;
    }
    const bool direct=!recovered&&(format=="text_ftrace"||format=="openharmony_sys");
    const auto* capabilities=object(store.metadata.at("fact_capabilities"));
    const auto* block_quality=object(store.metadata.at("block_request_quality"));
    Object coverage;
    for(const auto* family:families) {
        const auto count=family_rows(store,family);
        std::string status="unknown",reason="coverage_not_recorded_for_this_fact_asset";
        if(std::string(family)=="block_requests"&&store.metadata.at("block_requests").null()) {
            status="unavailable";reason="block_request_family_not_recorded_in_fact_asset";
        } else if(std::string(family)=="block_requests"&&
                block_quality&&block_quality->count("count")&&block_quality->at("count").integer()>0) {
            status="partial";reason="block_request_endpoint_or_range_quality_issues";
        } else if(direct) {
            if(std::string(family)=="file_io"||std::string(family)=="bio_latency") {
                // These sample tables are specific to exported Trace Streamer
                // databases; the direct ftrace/SYS reader does not synthesize
                // them from block events.
                status="unavailable";reason="not_imported_by_direct_ftrace_or_hitrace_parser";
            } else if(std::string(family)=="present_signals") {
                const auto* adapter=object(store.metadata.at("present_fence_adapter"));
                const auto* enabled=adapter?std::get_if<bool>(&adapter->at("enabled").data):nullptr;
                if(!enabled||!*enabled) {
                    status="unavailable";reason="present_fence_adapter_not_configured_for_source";
                } else {
                    status=store.quality_count?"partial":count?"available":"available_empty";
                    reason=store.quality_count?"source_parser_reported_quality_issues":"configured_present_events_scanned";
                }
            } else {
                status=store.quality_count?"partial":count?"available":"available_empty";
                reason=store.quality_count?"source_parser_reported_quality_issues":"all_supported_events_scanned";
            }
        } else if(capabilities) {
            const std::string capability_name=std::string(family)=="cpu_frequency"?"cpu_frequencies":
                std::string(family)=="cpu_frequency_limits"?"cpu_frequency_limits":
                std::string(family)=="clock_sync"?"clock_sync_points":
                std::string(family)=="async_markers"?"async_raw_endpoints":
                std::string(family)=="thread_lifecycle"?"thread_lifecycles":
                std::string(family)=="cpu_idle"?"cpu_idle_intervals":
                std::string(family)=="interrupts"?"interrupt_payload":
                std::string(family)=="nonquantitative_states"?"exited_and_unknown_state_rows":family;
            const auto found=capabilities->find(capability_name);
            if(found!=capabilities->end()) {
                const auto capability=text(found->second);
                if(capability.rfind("unavailable",0)==0||capability.rfind("not_exported",0)==0||
                   capability.rfind("not_queryable",0)==0) {status="unavailable";reason=capability;}
                else if(capability.find("partial")!=std::string::npos||capability.find("when_exported")!=std::string::npos||
                        capability.find("when_recorded")!=std::string::npos||capability.find("counts_only")!=std::string::npos) {
                    status="partial";reason=capability;
                } else {status=count?"available":"available_empty";reason=capability;}
                if(family==std::string("async_markers")&&capability.rfind("unavailable",0)==0&&count>0) {
                    status="partial";reason="async_callstack_spans_available_but_raw_endpoints_unavailable";
                }
                if(family==std::string("functions")) {
                    const auto* parent_diagnostics=object(store.metadata.at("callstack_parent_diagnostics"));
                    if(parent_diagnostics) {
                        const auto* complete=std::get_if<bool>(&parent_diagnostics->at("complete").data);
                        if(complete&&!*complete) {
                            status="partial";reason="callstack_parent_references_incomplete_or_ambiguous";
                        }
                    }
                }
                if(store.quality_count&&status!="unavailable") {status="partial";reason="source_quality_rows_present";}
            }
        }
        // Official exports retain X/exited and other unrecognized scheduler
        // states as counts, not timed intervals. X is intentionally excluded
        // from scheduler durations; an actually unknown state, however, means
        // the duration coverage is incomplete and must not look like a zero.
        if(family==std::string("scheduler")&&status!="unavailable") {
            if(const auto* counts=object(store.metadata.at("nonquantitative_state_counts"))) {
                const auto unknown=counts->find("unknown");
                if(unknown!=counts->end()&&integer(unknown->second)&&*integer(unknown->second)>0) {
                    status="partial";reason="unknown_scheduler_state_rows_retained_without_durations";
                }
            }
        }
        // This family deliberately describes exact state counters. Its count
        // representation is complete even though it never contributes time
        // to running/runnable/sleep/D/IO totals.
        if(family==std::string("nonquantitative_states")&&status!="unavailable") {
            status=store.quality_count?"partial":count?"available":"available_empty";
            reason=store.quality_count?"source_quality_rows_may_omit_unquantified_state_counts":
                "complete_state_counts_only_no_scheduler_durations";
        }
        I coverage_start=store.first,coverage_end=store.last;
        const auto& supplement=store.metadata.at("raw_metadata_supplement");
        const char* metadata_family=std::string(family)=="clock_sync"?"clock_sync_points":
            std::string(family)=="thread_lifecycle"?"thread_lifecycles":
            std::string(family)=="async_markers"?"async_marker_endpoints":
            std::string(family)=="interrupts"?"interrupt_intervals":
            std::string(family)=="cpu_idle"?"cpu_idle_intervals":family;
        if(object(supplement)&&object(supplement.at("families"))&&
           !supplement.at("families").at(metadata_family).null()) {
            coverage_start=supplement.at("first_ns").integer(-1);
            coverage_end=supplement.at("last_ns").integer(-1);
        }
        if(!perfsage::facts::trace_integrity_complete(store)&&status!="unavailable") {
            if(status!="partial")reason="trace_capture_integrity_incomplete";
            status="partial";
        }
        coverage[family]=Object{{"status",status},{"row_count",static_cast<I>(std::min<std::uint64_t>(count,
            std::uint64_t((std::numeric_limits<I>::max)())))},{"complete",status=="available"||status=="available_empty"},
            {"coverage_start_ns",coverage_start},{"coverage_end_ns",coverage_end},{"reason",reason}};
    }
    return Object{{"schema","native-fact-family-coverage/1"},{"families",Value(std::move(coverage))}};
}

std::size_t bounded_size(std::uint64_t size,std::uint64_t limit) {
    if(size>limit)throw ParseBudgetExceeded("trace byte budget exceeded");
    if(size>std::uint64_t((std::numeric_limits<std::size_t>::max)()))
        throw std::runtime_error("trace is too large for this process");
    return std::size_t(size);
}

bool text_space(unsigned char c) {
    return c==' '||((c<' '||c>=0x80)&&std::isspace(c));
}

std::int64_t header_process_id(std::string_view line,const NativeTraceLine& row) {
    const auto name_end=std::size_t(row.name_start+row.name_length);
    auto open=line.find('(',name_end),close=line.find(')',name_end),bracket=line.find('[',name_end);
    if(open==std::string::npos||close==std::string::npos||bracket==std::string::npos||open>=bracket||close>=bracket||close<=open+1)return 0;
    auto begin=open+1,end=close;
    while(begin<end&&text_space(line[begin]))++begin;
    while(end>begin&&text_space(line[end-1]))--end;
    std::int64_t pid=0;
    for(auto i=begin;i<end;++i) {
        const auto c=static_cast<unsigned char>(line[i]);if(c<'0'||c>'9')return 0;
        const auto d=std::int64_t(c-'0');if(pid>((std::numeric_limits<std::int64_t>::max)()-d)/10)return 0;
        pid=pid*10+d;
    }
    return pid>0?pid:0;
}

bool parse_limit_integer(std::string_view value,I& number,int base=10) {
    if(value.empty())return false;
    const auto result=std::from_chars(value.data(),value.data()+value.size(),number,base);
    return result.ec==std::errc()&&result.ptr==value.data()+value.size();
}

struct ThermalFrequencyRequest {
    std::string mask;
    I frequency,stamp,line;
    perfsage::analysis::CpuLimitOrigin origin;
    bool includes(I cpu)const {
        if(cpu<0)return false;
        I bit=cpu/4;
        for(auto it=mask.rbegin();it!=mask.rend();++it) {
            if(*it==',')continue;
            if(bit--==0) {
                I digit=0;
                return parse_limit_integer(std::string_view(&*it,1),digit,16)&&(digit&(1<<(cpu%4)));
            }
        }
        return false;
    }
};

void parse_fields(Event& event,std::string_view body,bool names_only,
                  boost::container::flat_set<std::string_view>* validation_keys) {
    auto& fields=event.fields;
    if(event.kind=="sched_switch")fields.reserve(10);
    else if(event.kind=="sched_wakeup"||event.kind=="sched_waking"||event.kind=="sched_wakeup_new")fields.reserve(6);
    std::size_t cursor=0;
    while(cursor<body.size()) {
        while(cursor<body.size()&&text_space(body[cursor]))++cursor;
        if(body.compare(cursor,3,"==>")==0){cursor+=3;continue;}
        if(body.compare(cursor,2,"=>")==0&&
           (cursor+2==body.size()||text_space(body[cursor+2]))) {
            cursor+=2;continue;
        }
        const auto key_start=cursor;
        while(cursor<body.size()&&!text_space(body[cursor])&&body[cursor]!='=')++cursor;
        const auto key_end=cursor;
        auto assignment=cursor;
        while(assignment<body.size()&&text_space(body[assignment]))++assignment;
        if(assignment==body.size()||body[assignment]!='=')continue;
        const auto key=body.substr(key_start,key_end-key_start);
        if(key.empty())throw std::runtime_error("malformed text trace field name");
        cursor=assignment+1;
        while(cursor<body.size()&&text_space(body[cursor]))++cursor;
        if(names_only&&key!="prev_comm"&&key!="next_comm"&&key!="comm"&&key!="prev_pid"&&key!="next_pid"&&
                key!="prev_tid"&&key!="next_tid"&&key!="pid"&&key!="success") {
            if(cursor<body.size()&&(body[cursor]=='\''||body[cursor]=='"')) {
                const auto quote=body[cursor++];bool closed=false;
                while(cursor<body.size()) {const auto c=body[cursor++];if(c=='\\'&&cursor<body.size()){++cursor;continue;}
                    if(c==quote){closed=true;break;}}
                if(!closed)throw std::runtime_error("unterminated quoted text trace field");
            } else while(cursor<body.size()&&!text_space(body[cursor]))++cursor;
            continue;
        }
        std::string value;
        if(cursor<body.size()&&(body[cursor]=='\''||body[cursor]=='"')) {
            const auto quote=body[cursor++];bool closed=false;
            while(cursor<body.size()) {
                const auto c=body[cursor++];
                if(c=='\\'&&cursor<body.size()){
                    if(!validation_keys)value.push_back(body[cursor]);
                    ++cursor;continue;
                }
                if(c==quote){closed=true;break;}
                if(!validation_keys)value.push_back(c);
            }
            if(!closed)throw std::runtime_error("unterminated quoted text trace field");
        } else if(const char* terminator=key=="prev_comm"?" prev_pid=":
                  key=="next_comm"?" next_pid=":key=="comm"?" pid=":nullptr) {
            // Scheduler comm names may contain spaces ("Acquire Fence"). The
            // next key of the same report is the delimiter; a bare whitespace
            // scan would silently truncate such names.
            const auto stop=body.find(terminator,cursor);
            if(stop==std::string::npos) {
                const auto value_start=cursor;
                while(cursor<body.size()&&!text_space(body[cursor]))++cursor;
                if(!validation_keys)value=body.substr(value_start,cursor-value_start);
            } else {
                if(!validation_keys)value=body.substr(cursor,stop-cursor);
                cursor=stop;
            }
        } else {
            const auto value_start=cursor;
            while(cursor<body.size()&&!text_space(body[cursor]))++cursor;
            if(!validation_keys)value=body.substr(value_start,cursor-value_start);
        }
        // Ordered PMU pairs may repeat. Other scalar keys remain unique
        // even on events retained solely for header/clock observations.
        if(event.kind=="print_phase_delta"&&(key=="event_id"||key=="delta"))continue;
        const bool unique=validation_keys?validation_keys->insert(key).second:
            fields.emplace(std::string(key),std::move(value)).second;
        if(!unique)
            throw std::runtime_error("duplicate text trace field: "+std::string(key));
    }
    if(validation_keys)validation_keys->clear(); // views expire at the next block refill
}

// Preserve absolute offsets while moving only the unfinished suffix. Keep one
// complete line ahead for the adjacent IPA clock lookup, including split CRLF.
struct TextBlocks {
    std::vector<unsigned char> bytes;
    std::size_t begin=0,end=0,ready=0;
    void refill(std::size_t start,std::size_t size,std::uint64_t max_line,
            const perfsage::unit::WindowSourceIndex& source,const perfsage::unit::ControlView& control,
            std::size_t chunk) {
        if(bytes.empty())bytes.reserve(chunk+2*std::min<std::uint64_t>(max_line+2,chunk));
        if(end>start)std::memmove(bytes.data(),bytes.data()+(start-begin),end-start);
        else end=start; // an indexed replay may jump over entire spans
        begin=start;
        while(true) {
            check_cancelled(control);
            const auto tail=end-begin;
            const auto count=std::min(chunk,size-end);
            if(bytes.size()<tail+count)bytes.resize(tail+count);
            auto length=source.read_block(end,bytes.data()+tail,count);
            if(!length||length>count)throw std::runtime_error("short sequential Trace read");
            end+=length;
            if(end==size){ready=end;return;}
            auto pos=end-begin;
            unsigned lines=0;
            while(pos) {
                if(bytes[--pos]=='\n'&&++lines==2){ready=begin+pos+1;return;}
            }
            // No two line endings yet. A valid CRLF record has at most
            // max_line payload bytes plus the two terminators.
            if((end-begin)/2>max_line+2)throw ParseBudgetExceeded("text trace line exceeds record budget");
        }
    }
};

template<bool Indexed>
std::shared_ptr<Store> build_text_facts(const perfsage::MappedInput* mapped,std::uint64_t max_bytes,
    std::uint64_t max_events,std::uint64_t max_line,const Value& policy,const perfsage::unit::ControlView& control,
    perfsage::unit::SummaryTextCursor* indexed=nullptr,perfsage::unit::WindowSourceIndex* window_index=nullptr) {
    if(perfsage_trace_lexer_abi()!=3)throw std::runtime_error("native text trace lexer ABI mismatch");
    const auto size=bounded_size(mapped?mapped->size:window_index->source_bytes,max_bytes);
    TextBlocks block;
    if(mapped)block.ready=block.end=size;
    const auto& event_window=policy.at("_query_event_window");
    Array fences,counters;
    Builder builder;
    builder.operation_preemption=policy.at("_operation_preemption").integer()==1;
    builder.startup_catalogue=policy.at("_summary_startup_catalogue").integer()!=0;
    builder.catalogue_only=!builder.startup_catalogue&&policy.at("_frame_catalogue_only").integer()!=0;
    const auto& selected=policy.at("_frame_selected_windows");
    builder.selected_windows=!selected.null();
    if(builder.selected_windows)for(const auto& range:selected.items())
        builder.windows.emplace_back(range.items().at(0).integer(),range.items().at(1).integer());
    const bool header_only=builder.catalogue_only||builder.selected_windows;
    auto* record_lines=mapped&&builder.catalogue_only&&window_index?&window_index->text:nullptr;
    const auto* indexed_lines=builder.selected_windows&&window_index&&window_index->text_complete?&window_index->text:nullptr;
    using BlockIndex=perfsage::unit::TextBlockIndex;
    using Step=BlockIndex::Transition;
    auto recording=!mapped&&builder.catalogue_only?std::make_shared<BlockIndex>():nullptr;
    // A caller may query several ranges or budgets under the same input lease.
    const auto* replay=!mapped&&builder.selected_windows?window_index->text_blocks.get():nullptr;
    if(replay) {
        // Both passes observe every marker, including those outside all
        // windows. The catalogue has already resolved these two maps.
        if(!replay->lock_processes.null())builder.store.metadata["lock_namespace_processes"]=replay->lock_processes;
        if(!replay->lock_threads.null())builder.store.metadata["lock_namespace_threads"]=replay->lock_threads;
    }
    // The text header name table is a container/tool-side label. A kernel
    // scheduler comm for the same TID is stronger evidence of what the trace
    // viewer shows and what actually ran.
    builder.scheduler_comm_priority=true;
    if(object(policy.at("present_fence_adapter"))) {
        const auto names=array(policy.at("present_fence_adapter").at("event_names"));
        if(names)for(const auto& name:*names) {
            const auto* value=string(name);if(!value||value->empty())throw std::runtime_error("invalid present fence adapter event name");
            builder.present_names.push_back(*value);
        }
        const auto& config=policy.at("present_fence_adapter");
        const char* keys[]={"display_field","layer_field","sequence_field","slot_field","refresh_hz_field","virtual_field"};
        for(std::size_t i=0;i<6;++i) {
            const auto field=text(config.at(keys[i]));
            if(!field.empty())builder.present_fields[i]=field;
        }
        builder.present_continuous=boolean_value(config.at("assume_continuous"));
    }
    // One lookup per header. Canonical ordering is only needed at finish.
    struct HeaderIdentity {std::string name;I process=0;};
    std::unordered_map<I,HeaderIdentity> identities;
    std::unordered_map<I,std::string> main_headers;
    std::map<std::int64_t,std::int64_t> fork_process_hints;
    std::map<I,ThermalFrequencyRequest> thermal_requests;
    std::uint64_t physical_line=1,event_count=0;
    bool atrace_capture=false;
    std::uint64_t payload_count=0,skipped_window=0;
    I first_observed=-1,last_observed=0;
    const auto remember_header=[&](const NativeTraceLine& row,std::string_view line) {
        // Only the catalogue skips events whose headers still contribute a
        // name. Every other retained header reaches Builder::consume directly.
        const auto pid=header_process_id(line,row);
        if(builder.catalogue_only||pid>0) {
            auto& identity=identities[row.tid];
            if(builder.catalogue_only)
                identity.name.assign(line.substr(std::size_t(row.name_start),std::size_t(row.name_length)));
            if(pid>0&&identity.process!=pid)
                identity.process=identity.process==0?pid:-1; // A conflict stays ambiguous.
            if(!builder.selected_windows&&pid>0&&pid==row.tid&&row.name_length>perfsage::facts::package_comm_length) {
                const auto full=line.substr(std::size_t(row.name_start),std::size_t(row.name_length));
                auto [it,added]=main_headers.try_emplace(pid,full);
                if(!added&&it->second!=full)it->second.clear();
            }
        }
        return pid;
    };
    // Builder consumes each event synchronously. Reuse the strings and
    // flat_map storage across ordinary lines, never a reference into the input.
    Event event{};
    perfsage::facts::SchedulerPayload schedule;
    boost::container::flat_set<std::string_view> validation_keys;
    std::size_t line_start=0;
    constexpr std::size_t span_bytes=16*1024;
    static_assert(span_bytes<=(1u<<14)); // Transition::line counts from the start of this span.
    constexpr std::string_view ipa_clock_marker=": clock_set_rate: ipafreq_c";
    const auto needs_text=[&](const BlockIndex::Span& span) {
        return span.read||(span.events&&builder.retains(span.first,span.last+1));
    };
    std::size_t replay_span=0,next_step=0,next_source=0;
    bool previous_limit=false;
    const BlockIndex::Span* gap=nullptr;
    const BlockIndex::Span* detail_span=nullptr;
    BlockIndex::Span* span_record=nullptr;
    // Reuse one span's growth buffer. Retain only populated transitions in
    // the catalogue instead of a separate geometric capacity per 16 KiB.
    std::vector<Step> pending_steps;
    const auto seal_span=[&] {
        if(pending_steps.empty())return;
        span_record->transitions.assign(pending_steps.begin(),pending_steps.end());
        pending_steps.clear();
    };
    while(line_start<size) {
        if((physical_line&4095u)==1u)check_cancelled(control);
        if(replay&&!gap&&replay_span<replay->spans.size()&&line_start==replay->spans[replay_span].start) {
            const auto& span=replay->spans[replay_span++];
            detail_span=nullptr;
            check_cancelled(control);
            // A repeat query may lower the budget. Decode the boundary span
            // in order so an earlier integrity error still wins.
            if(!needs_text(span)&&span.events+span.source_lines.size()<=max_events-event_count) {
                if(span.events) {
                    event_count+=span.events;skipped_window+=span.events;
                    first_observed=first_observed<0?span.first:std::min(first_observed,span.first);
                    last_observed=std::max(last_observed,span.last);
                }
                gap=&span;next_step=next_source=0;
            } else if(!span.transitions.empty()) {
                detail_span=&span;next_step=0;
            }
        }
        // Merge the two sparse streams by physical line. Resource events and
        // integrity records still go through the ordinary decoder below.
        const BlockIndex::SourceLine* captured=nullptr;
        if(gap) {
            if(next_source<gap->source_lines.size())captured=&gap->source_lines[next_source++];
            while(next_step<gap->transitions.size()) {
                const auto& step=gap->transitions[next_step];
                if(captured&&step.line>=captured->line)break;
                const auto line=gap->first_line+step.line;
                const auto transition=step.transition();
                const auto stamp=gap->transition_base+I(transition.elapsed_us)*1000;
                if(step.state>=Step::wakeup)builder.wake_thread(stamp,line,transition.next);
                else builder.switch_threads(stamp,line,step.cpu,transition.prev,transition.next,
                    step.state==Step::preempted?int(Step::running):int(step.state));
                ++next_step;
            }
            if(!captured) {
                physical_line=gap->next_line;line_start=gap->end;
                gap=nullptr;
                continue;
            }
            physical_line=gap->first_line+captured->line;
            line_start=gap->start+captured->offset;
        }
        if(!captured&&line_start>=block.ready) {
            std::size_t chunk=4*1024*1024;
            auto read_end=size;
            if(replay) {
                // Stop at the known line boundary without fetching the first
                // (possibly very long) gap row unless it is an IPA candidate.
                const auto from=std::max(line_start,block.end);
                for(auto i=replay_span;i<replay->spans.size();++i) {
                    const auto& next=replay->spans[i];
                    if(next.start>from+chunk)break;
                    if(!needs_text(next)) {
                        read_end=next.first_end;
                        if(read_end<=from)block.ready=next.start;
                        else chunk=std::min(chunk,read_end-from);
                        break;
                    }
                }
            }
            if(line_start>=block.ready)block.refill(line_start,read_end,max_line,*window_index,control,chunk);
        }
        const auto* line_data=captured?reinterpret_cast<const unsigned char*>(captured->bytes.data()):
            mapped?mapped->data+line_start:block.bytes.data()+(line_start-block.begin);
        const auto available_end=captured?line_start+captured->bytes.size():block.end;
        auto line_end=line_start;
        const auto* saved_line=indexed_lines?&indexed_lines->at(physical_line-1):nullptr;
        perfsage::unit::SummaryTextRow saved{};
        if(saved_line)line_end=std::size_t(saved_line->end);
        else if constexpr(Indexed) {
            saved=indexed->next();
            line_end=std::size_t(saved.next_offset)-(mapped->data[saved.next_offset-1]=='\n');
        } else {
            const auto* newline=static_cast<const unsigned char*>(std::memchr(line_data,'\n',available_end-line_start));
            line_end=newline?line_start+std::size_t(newline-line_data):size;
        }
        auto line_size=line_end-line_start;if(line_size&&line_data[line_size-1]=='\r')--line_size;
        if(line_size>max_line)throw ParseBudgetExceeded("text trace line exceeds record budget");
        const std::string_view raw_line(reinterpret_cast<const char*>(line_data),line_size);
        // atrace emits these exact envelope lines before the ftrace stream.
        // They are not discarded events. Inside a started stream, retain the
        // existing malformed-line integrity gate, including these same texts.
        const bool atrace_preamble=event_count==0&&
            (raw_line=="capturing trace... done"||raw_line=="TRACE:");
        if(atrace_preamble) {
            if(raw_line=="capturing trace... done")atrace_capture=true;
            else if(atrace_capture)builder.store.metadata["atrace_preamble"]=I(1);
        }
        if(recording) {
            if(!span_record||line_start-span_record->start>=span_bytes) {
                seal_span();
                span_record=&recording->spans.emplace_back();
                span_record->start=line_start;span_record->first_line=physical_line;
                span_record->first_end=previous_limit&&raw_line.find(ipa_clock_marker)!=std::string_view::npos?
                    line_end+(line_end<size):line_start;
            }
            previous_limit=false;
            span_record->end=line_end+(line_end<size);
            span_record->next_line=physical_line+1;
        }
        if(record_lines)record_lines->push_back({line_end,0,0,0,{},false,false,false});
        if(line_size&&!atrace_preamble) {
            NativeTraceLine row{};std::size_t required=0;
            bool typed=false,payload_decoded=false;
            int rc=0;
            if(detail_span&&next_step<detail_span->transitions.size()&&
                    detail_span->first_line+detail_span->transitions[next_step].line==physical_line) {
                const auto& step=detail_span->transitions[next_step++];
                if(step.kind_start) {
                    step.restore(raw_line,detail_span->transition_base,row,schedule);
                    typed=payload_decoded=true;required=1;
                }
            }
            if(saved_line&&!saved_line->reparse) {
                required=saved_line->reported;row.valid=saved_line->valid;
                row.timestamp_ns=saved_line->timestamp;row.tid=saved_line->tid;row.cpu=saved_line->cpu;
                std::tie(row.name_start,row.name_length,row.kind_start,row.kind_length,row.body_start,row.body_length)=
                    std::tie(saved_line->spans[0],saved_line->spans[1],saved_line->spans[2],saved_line->spans[3],saved_line->spans[4],saved_line->spans[5]);
            } else if constexpr(Indexed) {
                rc=(header_only?saved.header_invalid:saved.fully_invalid)?5:0;
                required=saved.reported;row.valid=saved.event;
                row.timestamp_ns=saved.timestamp_ns;row.tid=saved.tid;row.cpu=saved.cpu;
                row.name_start=saved.name_start;row.name_length=saved.name_length;
                row.kind_start=saved.kind_start;row.kind_length=saved.kind_length;
                row.body_start=saved.body_start;row.body_length=saved.body_length;
                row.semantic_status=header_only?0:saved.scheduler_status;
            } else if(!typed) {
                // A block catalogue needs both scheduler names and transitions.
                // The full lexer already produces both for standard layouts.
                // Invalid payload bytes must still fail only when selected.
                if(!header_only||recording||replay) {
                    rc=perfsage::facts::lex_fact_line(raw_line,row,required,&schedule,typed);
                    payload_decoded=rc==0;
                }
                if(header_only&&!payload_decoded)rc=perfsage_lex_ftrace_headers(
                    raw_line.data(),line_size,&row,1,std::size_t(max_line),&required);
            }
            if(rc!=0&&rc!=2) {
                if(rc==5)throw std::runtime_error("text trace is not valid UTF-8 or contains NUL bytes");
                throw std::runtime_error("native text trace lexing failed with status "+std::to_string(rc));
            }
            if(record_lines) {
                // Offsets are relative to this line. Keep wide headers valid by
                // using the same lexer on just those lines in the window pass.
                auto& dest=record_lines->back();
                if(line_size>UINT16_MAX||std::uint64_t(row.tid)>UINT32_MAX||std::uint64_t(row.cpu)>UINT32_MAX)
                    dest.reparse=true;
                else dest={line_end,row.timestamp_ns,std::uint32_t(row.tid),std::uint32_t(row.cpu),
                    {std::uint16_t(row.name_start),std::uint16_t(row.name_length),
                     std::uint16_t(row.kind_start),std::uint16_t(row.kind_length),
                     std::uint16_t(row.body_start),std::uint16_t(row.body_length)},
                    required!=0,row.valid!=0,false};
            }
            // A single frequency sample used to force a full 16 KiB reread.
            // Keep only sparse source lines, including an adjacent IPA candidate.
            // Dense or oversized spans use the file as before.
            const auto keep_source_line=[&](bool lookahead) {
                auto& span=*span_record;
                constexpr std::size_t limit=span_bytes/16;
                auto end=line_end+(line_end<size);
                if(lookahead&&end<size) {
                    const auto* next=line_data+(end-line_start);
                    const auto* newline=static_cast<const unsigned char*>(std::memchr(next,'\n',available_end-end));
                    const auto next_end=newline?line_start+std::size_t(newline-line_data):available_end;
                    const std::string_view following(reinterpret_cast<const char*>(next),next_end-end);
                    if(following.find(ipa_clock_marker)!=std::string_view::npos)end=next_end;
                }
                const auto length=end-line_start;
                if(length+sizeof(BlockIndex::SourceLine)>limit-span.source_bytes) {
                    span.read=true;
                    pending_steps.clear();
                    std::vector<BlockIndex::SourceLine>().swap(span.source_lines);
                    return;
                }
                span.source_bytes+=length+sizeof(BlockIndex::SourceLine);
                span.source_lines.push_back({std::uint16_t(physical_line-span.first_line),
                    std::uint16_t(line_start-span.start),std::string(raw_line.data(),length)});
            };
            if(span_record&&!span_record->read&&!row.valid)keep_source_line(false);
            if(!required) {
                perfsage::facts::source_metadata_line(builder.store,raw_line,std::int64_t(physical_line));
            } else {
                if(required!=1)throw std::runtime_error("native text lexer returned an unexpected row count");
                if(!row.valid) {
                    perfsage::facts::note_trace_loss(builder.store,"malformed_trace_line",1,std::int64_t(physical_line));
                    ++builder.store.quality_count;
                    auto& quality=builder.store.metadata["quality"];
                    if(quality.items().size()<20)quality.push(Object{{"line",std::int64_t(physical_line)},
                        {"reason","malformed_or_non_trace_text_line"}});
                } else {
                    if(++event_count>max_events)throw ParseBudgetExceeded("trace event budget exceeded");
                    first_observed=first_observed<0?row.timestamp_ns:std::min(first_observed,row.timestamp_ns);
                    last_observed=std::max(last_observed,row.timestamp_ns);
                    const auto kind=raw_line.substr(std::size_t(row.kind_start),std::size_t(row.kind_length));
                    if(recording)previous_limit=kind=="cpu_frequency_limits";
                    const bool thermal_limit=kind=="thermal_power_cpu_limit"||kind=="IPA_actor_cpu_limit";
                    const bool marker=kind=="print"||kind=="trace_marker"||kind=="tracing_mark_write"||
                        kind=="tracing_mark_write_xacct"||kind=="xacct_tracing_mark_write";
                    const auto point_end=row.timestamp_ns==(std::numeric_limits<I>::max)()?row.timestamp_ns:row.timestamp_ns+1;
                    const bool in_window=!builder.selected_windows||builder.retains(row.timestamp_ns,point_end);
                    const bool scheduler=kind=="sched_switch"||kind=="sched_wakeup"||kind=="sched_wakeup_new"||kind=="sched_waking";
                    const bool present=std::find(builder.present_names.begin(),builder.present_names.end(),kind)!=builder.present_names.end();
                    const bool catalogue_event=marker||scheduler||kind=="sched_process_fork"||kind=="sched_process_exit"||
                        kind=="sched_process_free"||kind=="task_newtask"||kind=="trace_event_clock_sync"||present;
                    const bool resource=thermal_limit||perfsage::facts::source_resource_event(kind);
                    const bool save=span_record&&!span_record->read;
                    bool keep=resource;
                    if(scheduler&&(save||!in_window)) {
                        const bool sw=kind=="sched_switch";
                        const bool valid=typed||(payload_decoded?row.semantic_status==1:
                            !perfsage_decode_ftrace_payload(raw_line.data(),line_size,&row)&&row.semantic_status==1);
                        if(valid&&(sw||typed||row.success!=0)) {
                            const auto prev=sw?(typed?schedule.prev:row.semantic_a):0;
                            const auto next=typed?schedule.next:sw?row.semantic_b:row.semantic_a;
                            const int state=!sw?-1:typed?
                                (schedule.state=="R"||schedule.state=="R+"?2:schedule.state=="S"?3:schedule.state=="D"?4:0):
                                (row.prev_state<=2?2:row.prev_state<=4?row.prev_state:0);
                            if(save) {
                                auto& span=*span_record;
                                if(pending_steps.empty())span.transition_base=row.timestamp_ns;
                                // Text timestamps are normalized to whole microseconds.
                                const auto delta=row.timestamp_ns-span.transition_base;
                                if(prev>UINT32_MAX||next>UINT32_MAX||row.cpu>UINT8_MAX||delta<0||delta/1000>UINT32_MAX)
                                    keep=true;
                                else {
                                    auto& step=pending_steps.emplace_back();
                                    step.line=std::uint32_t(physical_line-span.first_line);
                                    step.cpu=std::uint32_t(row.cpu);
                                    step.state=sw?unsigned(state):unsigned(Step::wakeup);
                                    if(typed&&state!=0&&delta/1000<=UINT16_MAX&&prev<=UINT16_MAX&&next<=UINT16_MAX&&
                                            std::uint64_t(row.tid)<=UINT16_MAX&&row.name_start<32&&row.name_length<32&&
                                            row.kind_start>0&&row.kind_start<128&&row.body_start==row.kind_start+row.kind_length+2&&
                                            row.body_start+row.body_length==line_size&&
                                            (!sw||(*schedule.prev_priority>=-1024&&*schedule.prev_priority<=1023))&&
                                            *schedule.next_priority>=-1024&&*schedule.next_priority<=1023) {
                                        step.kind_start=std::uint32_t(row.kind_start);
                                        if(!sw)step.state=kind=="sched_waking"?Step::waking:
                                            kind=="sched_wakeup_new"?Step::wakeup_new:Step::wakeup;
                                        else if(schedule.state=="R+")step.state=Step::preempted;
                                        Step::Detail d{};
                                        d.elapsed_us=std::uint16_t(delta/1000);
                                        d.prev=std::uint16_t(prev);d.next=std::uint16_t(next);d.tid=std::uint16_t(row.tid);
                                        d.name_start=std::uint32_t(row.name_start);d.name_length=std::uint32_t(row.name_length);
                                        d.prev_priority=std::uint32_t(schedule.prev_priority.value_or(0)+1024);
                                        d.next_priority=std::uint32_t(*schedule.next_priority+1024);
                                        step.detail=d;
                                    } else {
                                        step.kind_start=0;
                                        step.wide={std::uint32_t(delta/1000),std::uint32_t(prev),std::uint32_t(next)};
                                    }
                                }
                            } else if(sw)builder.switch_threads(row.timestamp_ns,physical_line,row.cpu,prev,next,state);
                            else builder.wake_thread(row.timestamp_ns,physical_line,next);
                        }
                    }
                    if(save) {
                        if(keep)keep_source_line(kind=="cpu_frequency_limits");
                        else {
                            auto& span=*span_record;
                            ++span.events;
                            span.first=span.first<0?row.timestamp_ns:std::min(span.first,row.timestamp_ns);
                            span.last=std::max(span.last,row.timestamp_ns);
                        }
                    }
                    const bool names_only=builder.catalogue_only&&scheduler;
                    const bool record_header=in_window||builder.catalogue_only;
                    const auto pid=record_header?remember_header(row,raw_line):marker&&!replay?header_process_id(raw_line,row):0;
                    if(marker&&!replay)perfsage::analysis::observe_lock_namespace(builder.store,row.tid,pid,
                        raw_line.substr(std::size_t(row.body_start),std::size_t(row.body_length)));
                    if(!in_window)++skipped_window;
                    if((in_window||resource)&&(!builder.catalogue_only||catalogue_event)) {
                    if(header_only&&!names_only&&!payload_decoded) {
                        const auto payload_rc=Indexed?(saved.payload_invalid?5:0):
                            perfsage_decode_ftrace_payload(raw_line.data(),raw_line.size(),&row);
                        if constexpr(Indexed)row.semantic_status=saved.scheduler_status;
                        if(payload_rc)throw std::runtime_error("selected text payload decoding failed with status "+std::to_string(payload_rc));
                    }
                    ++payload_count;
                    const auto span=[&](std::uint64_t begin,std::uint64_t length) {
                        if(begin>line_size||length>line_size-begin)throw std::runtime_error("trace lexer returned an invalid source span");
                        return raw_line.substr(std::size_t(begin),std::size_t(length));
                    };
                    event.stamp=row.timestamp_ns;event.tid=row.tid;event.cpu=row.cpu;event.line=std::int64_t(physical_line);
                    event.kind.assign(span(row.kind_start,row.kind_length));
                    event.name.assign(span(row.name_start,row.name_length));
                    // Switch and wake facts consume only parsed fields. The
                    // lexer already checked the payload on detailed passes.
                    const auto body=span(row.body_start,row.body_length);
                    const auto uses=marker?perfsage::facts::event_uses("print"):
                        scheduler?perfsage::facts::event_uses("sched_switch"):perfsage::facts::event_uses(kind);
                    const bool local_payload=thermal_limit||kind=="clock_set_rate";
                    // Only positional block requests, local resource probes
                    // and registered raw-body consumers read this text.
                    if(marker||local_payload||(uses&perfsage::facts::text_body_payload)||kind.substr(0,9)=="block_rq_")
                        event.body.assign(body);
                    else event.body.clear();
                    event.fields.clear();
                    event.scheduler=typed&&!present?&schedule:nullptr;
                    const bool in_query=!event_window.null()&&event.stamp>=event_window.items()[0].integer()
                        &&event.stamp<event_window.items()[1].integer();
                    if(in_query&&marker&&body.substr(0,2)=="C|") {
                        const auto first=body.find('|',2),last=body.rfind('|');
                        if(first<last&&last+1<body.size())
                            counters.emplace_back(Array{event.stamp,event.tid,std::string(body.substr(first+1,last-first-1)),
                                std::string(body.substr(last+1))});
                    }
                    if(!marker&&!event.scheduler) {
                        const bool fence=(uses&perfsage::facts::fence_query)&&in_query;
                        const bool consume_fields=fence||scheduler||local_payload||present||(uses&perfsage::facts::analysis_payload);
                        parse_fields(event,body,names_only,consume_fields?nullptr:&validation_keys);
                        if(fence) {
                            auto field=[&](const char* key)->Value {
                                const auto it=event.fields.find(key);
                                return it==event.fields.end()?Value():Value(it->second);
                            };
                            fences.emplace_back(Array{event.stamp,event.tid,event.cpu,event.kind,
                                field("driver"),field("context"),field("seqno")});
                        }
                        if(!names_only&&row.semantic_status==2&&event.kind.rfind("sched_",0)==0) {
                            // Force Builder's normal scheduler damage path; a malformed transition
                            // must break continuity instead of being silently ignored.
                            if(event.kind=="sched_switch")event.fields["prev_state"]="__invalid__";
                            else event.fields.erase("pid");
                        }
                    }
                    if(event.kind=="sched_process_fork") {
                        const auto parent=event.fields.find("parent_pid"),child=event.fields.find("child_pid");
                        if(parent!=event.fields.end()&&child!=event.fields.end()) {
                            try {
                                const auto parent_pid=std::stoll(parent->second),child_tid=std::stoll(child->second);
                                if(parent_pid>0&&child_tid>0)
                                    fork_process_hints.try_emplace(child_tid,parent_pid);
                            } catch(...) { /* Builder records malformed lifecycle facts. */ }
                        }
                    }
                    if(thermal_limit) {
                        std::string_view mask,frequency;
                        if(kind=="thermal_power_cpu_limit") {
                            const auto cpus=event.fields.find("cpus"),freq=event.fields.find("freq");
                            if(cpus!=event.fields.end()&&freq!=event.fields.end()) {
                                mask=cpus->second;frequency=freq->second;
                            }
                        } else {
                            // Kirin prints four comma-separated values. The bitmask
                            // can itself contain comma-separated hexadecimal words.
                            const std::string_view body=event.body;
                            const auto last=body.rfind(',');
                            if(last!=std::string_view::npos&&last>0) {
                                const auto state=body.rfind(',',last-1);
                                if(state!=std::string_view::npos&&state>0) {
                                    const auto first=body.rfind(',',state-1);
                                    if(first!=std::string_view::npos) {
                                        mask=body.substr(0,first);
                                        frequency=body.substr(first+1,state-first-1);
                                    }
                                }
                            }
                        }
                        I value=0;
                        if(!mask.empty()&&mask.find_first_not_of("0123456789abcdefABCDEF,")==std::string_view::npos&&
                           parse_limit_integer(frequency,value)&&value>0)
                            thermal_requests.insert_or_assign(row.tid,ThermalFrequencyRequest{
                                std::string(mask),value,event.stamp,event.line,kind=="IPA_actor_cpu_limit"?
                                perfsage::analysis::ipa_limit_origin:perfsage::analysis::thermal_limit_origin});
                        else thermal_requests.erase(row.tid);
                    } else if(kind=="clock_set_rate") {
                        const std::string_view body=event.body;
                        const auto end=body.find(' ');
                        const auto& names=perfsage::analysis::cpu_limit_temperature_names;
                        const auto sensor=std::find(names.begin(),names.end(),body.substr(0,end));
                        const auto state=event.fields.find("state");
                        I value=0;
                        if(sensor!=names.end()&&state!=event.fields.end()&&parse_limit_integer(state->second,value))
                            builder.store.timelines["cpu_limit_temperatures"][sensor-names.begin()].push_back(
                                {event.stamp,value,0,event.line,0});
                    } else if(marker&&!builder.catalogue_only&&event.body.rfind("B|",0)==0) {
                        const std::string_view body=event.body;
                        const auto& names=perfsage::analysis::cpu_limit_request_names;
                        constexpr std::array<std::string_view,3> prefixes{
                            "#LimitRequest,clientId[","#PowerLimitBoost,onOff[","#ThermalLimitBoost,onOff["};
                        const auto name=body.find('#');
                        if(name!=std::string_view::npos)for(std::size_t i=0;i<names.size();++i) {
                            const auto prefix=prefixes[i];
                            if(body.substr(name,prefix.size())!=prefix)continue;
                            const auto value=body.substr(name+prefix.size());
                            I request=0;
                            if(parse_limit_integer(value.substr(0,value.find(']')),request)&&request>=0&&
                               (i==0||request<=1))
                                builder.store.timelines["cpu_limit_requests"][I(i)].push_back(
                                    {event.stamp,request,0,event.line,0});
                            break;
                        }
                    }
                    if(kind=="cpu_frequency_limits"&&!thermal_requests.empty()) {
                        const auto match=thermal_requests.find(row.tid);
                        if(match!=thermal_requests.end()) {
                            const auto& request=match->second;
                            const auto maximum=event.fields.find("max"),target=event.fields.find("cpu_id");
                            I ceiling=0,cpu=0;
                            if(event.stamp>=request.stamp&&event.stamp-request.stamp<=100000&&
                               maximum!=event.fields.end()&&target!=event.fields.end()&&
                               parse_limit_integer(maximum->second,ceiling)&&ceiling==request.frequency&&
                               parse_limit_integer(target->second,cpu)&&request.includes(cpu)) {
                                builder.store.timelines["cpu_frequency_limit_origins"][0].push_back(
                                    {event.stamp,event.line,0,request.line,request.origin});
                                thermal_requests.erase(match);
                            }
                        }
                    }
                    if(kind=="cpu_frequency_limits"&&line_end+1<available_end) {
                        // This source emits an IPA clock record immediately after
                        // its matching limit write. The clock cpu_id is not a CPU.
                        const auto* trailing=reinterpret_cast<const char*>(line_data+(line_end-line_start)+1);
                        const auto* remaining_end=reinterpret_cast<const char*>(line_data+(available_end-line_start));
                        const auto* next_end=std::find(trailing,remaining_end,'\n');
                        const std::string_view next(trailing,std::size_t(next_end-trailing));
                        const auto maximum=event.fields.find("max");
                        if(maximum!=event.fields.end()&&next.find(ipa_clock_marker)!=std::string_view::npos) {
                            NativeTraceLine ipa{};
                            std::size_t count=0;
                            if(!perfsage_lex_ftrace_headers(next.data(),next.size(),&ipa,1,std::size_t(max_line),&count)&&
                               count==1&&ipa.valid&&ipa.tid==row.tid&&ipa.cpu==row.cpu&&
                               ipa.timestamp_ns>=row.timestamp_ns&&ipa.timestamp_ns-row.timestamp_ns<=100000&&
                               next.substr(ipa.kind_start,ipa.kind_length)=="clock_set_rate") {
                                const auto body=next.substr(ipa.body_start,ipa.body_length);
                                constexpr std::string_view prefix="ipafreq_c";
                                const auto separator=body.find(" state=");
                                if(body.substr(0,prefix.size())==prefix&&separator!=std::string_view::npos&&
                                   separator>prefix.size()&&body.substr(prefix.size(),separator-prefix.size()).find_first_not_of("0123456789")==std::string_view::npos) {
                                    const auto state=body.substr(separator+7);
                                    if(state.substr(0,state.find_first_of(" \r\t"))==maximum->second)
                                        builder.store.timelines["cpu_frequency_limit_origins"][0].push_back(
                                            {event.stamp,event.line,0,event.line+1,perfsage::analysis::ipa_limit_origin});
                                }
                            }
                        }
                    }
                    // The full lexer (or its immutable scheduler record) already
                    // validated every byte. Header-only rows still use the
                    // normal path, including malformed scheduler payloads.
                    if(payload_decoded)builder.consume_decoded(event,uses,present,in_window);
                    else builder.consume(std::move(event));
                    // A single large payload must not pin its capacity for the rest of the source.
                    if(line_size>1024)event=Event{};
                    }
                    if(typed&&line_size>1024)schedule=perfsage::facts::SchedulerPayload{};
                }
            }
        }
        if(line_end==size)break;
        line_start=line_end+1;++physical_line;
    }
    seal_span();
    check_cancelled(control);
    std::map<I,std::string> names;
    std::map<I,I> processes;
    std::set<std::int64_t> ambiguous_process_tids;
    for(auto& [tid,identity]:identities) {
        if(builder.catalogue_only)names.emplace(tid,std::move(identity.name));
        if(identity.process>0)processes.emplace(tid,identity.process);
        else if(identity.process<0)ambiguous_process_tids.insert(tid);
    }
    identities.clear();
    // Fork records identify the creator, which may belong to a different
    // process. Preserve the existing fallback only in the absence of a TGID.
    for(const auto& [tid,parent]:fork_process_hints)
        if(!ambiguous_process_tids.count(tid))processes.try_emplace(tid,parent);
    if(!event_count)throw NoUsableEvents("Trace contains no usable events");
    builder.finish(names,processes,ambiguous_process_tids);
    // Keep the scheduler comm as recorded. A complete header can only
    // corroborate a private process on its own, unambiguous main thread.
    Object process_names;
    for(auto& [tid,full]:main_headers) {
        const auto* pid=builder.store.process_id(tid);
        const auto* comm=builder.store.thread_name(tid);
        if(!pid||*pid!=tid||!comm||!perfsage::facts::private_comm(*comm)||
           !perfsage::facts::matches_package_comm_suffix(*comm,full))continue;
        const auto key=std::to_string(tid);
        const auto* lives=array(builder.store.metadata.at("thread_lifecycles").at(key));
        if(lives&&lives->size()==1)process_names.emplace(key,std::move(full));
    }
    if(!process_names.empty())builder.store.metadata["process_names"]=std::move(process_names);
    // A partial hydration cannot establish uniqueness across the recording.
    if(builder.selected_windows&&window_index&&window_index->text_blocks&&!window_index->text_blocks->process_names.null())
        builder.store.metadata["process_names"]=window_index->text_blocks->process_names;
    if(!event_window.null()) {
        builder.store.metadata["query_fences"]=std::move(fences);
        builder.store.metadata["query_counters"]=std::move(counters);
    }
    if(header_only||builder.startup_catalogue) {
        builder.store.first=first_observed;builder.store.last=last_observed;
        builder.store.decode_statistics=Object{{"status","measured"},{"mode",builder.selected_windows?"frame_windows":"frame_catalogue"},
            {"records_scanned",I(event_count)},{"payload_attempts",I(payload_count)},{"skipped_outside_windows",I(skipped_window)}};
    }
    if(builder.selected_windows) {
        Array ranges;for(const auto& range:builder.windows)ranges.emplace_back(Array{range.first,range.second});
        builder.store.metadata["fact_windows"]=std::move(ranges);
        builder.store.metadata["fact_selection_policy"]="event-time-with-source-resource-state/2";
    }
    auto result=std::make_shared<Store>(std::move(builder.store));
    result->metadata["source_format"]="text_ftrace";
    if(record_lines)window_index->text_complete=true;
    if(record_lines&&!result->metadata.at("process_names").null())recording=std::make_shared<BlockIndex>();
    if(recording) {
        recording->lock_processes=result->metadata.at("lock_namespace_processes");
        recording->lock_threads=result->metadata.at("lock_namespace_threads");
        recording->process_names=result->metadata.at("process_names");
        window_index->text_blocks=std::move(recording);
    }
    return result;
}

bool system_trace(const std::string& format,const std::string& path) {
    const auto ext=extension(path);
    return format=="openharmony_sys"||format=="sys"||ext==".sys";
}
bool fact_store(const std::string& format,const std::string& path) {
    const auto ext=extension(path);
    return format=="native_facts"||format=="perfsage_fact_store"||ext==".psfacts";
}
bool text_trace(const std::string& format,const std::string& path) {
    const auto ext=extension(path);
    return format=="text_ftrace"||format=="ftrace"||format=="text_trace"||
        ext==".ftrace"||ext==".systrace"||ext==".trace"||ext==".txt";
}
bool trace_streamer_db(const std::string& format,const std::string& path) {
    const auto ext=extension(path);
    return format=="openharmony_sys_export"||format=="trace_streamer_db"||ext==".db"||ext==".sqlite";
}

std::set<std::string> sqlite_tables(SqliteApi& api,SqliteDb& db) {
    std::set<std::string> result;
    SqliteStatement query(api,db,"SELECT name FROM sqlite_master WHERE type IN ('table','view')");
    while(query.next()) {
        auto name=query.text(0,"table name",256);
        if(name.empty()||name.find('\0')!=std::string::npos)
            throw std::runtime_error("official Trace Streamer database has an invalid table name");
        result.insert(std::move(name));
        if(result.size()>10000)throw ParseBudgetExceeded("official Trace Streamer database table budget exceeded");
    }
    return result;
}

std::set<std::string> sqlite_columns(SqliteApi& api,SqliteDb& db,const std::string& table) {
    static const std::set<std::string> allowed={"thread","process","thread_state","callstack",
        "trace_range","instant","sched_slice","measure","stat","args","data_dict",
        "cpu_measure_filter","file_system_sample","bio_latency_sample","perfsage_filemap",
        "perfsage_filemap_meta","slice","thread_track","trace_bounds",
        "actual_frame_timeline_slice","expected_frame_timeline_slice","metadata","stats"};
    if(!allowed.count(table))throw std::runtime_error("unexpected official Trace Streamer schema query");
    SqliteStatement query(api,db,"PRAGMA table_info(\""+table+"\")");
    std::set<std::string> result;
    while(query.next()) {
        auto name=query.text(1,"column name",256);
        if(name.empty()||name.find('\0')!=std::string::npos)
            throw std::runtime_error("official Trace Streamer database has an invalid column name");
        result.insert(std::move(name));
        if(result.size()>1000)throw ParseBudgetExceeded("official Trace Streamer database column budget exceeded");
    }
    return result;
}

void require_sqlite_columns(SqliteApi& api,SqliteDb& db,const std::string& table,
    std::initializer_list<const char*> required) {
    const auto columns=sqlite_columns(api,db,table);
    for(const auto* name:required)if(!columns.count(name))
        throw std::runtime_error("unsupported official Trace Streamer database schema: "+table+"."+name+" is missing");
}

// SQLite exports from Perfetto use utid/upid and thread tracks. Normalize with
// connection-local TEMP views: no source DB writes and no fact serialization.
bool normalize_perfetto_export(SqliteApi& api,SqliteDb& db,std::set<std::string>& tables) {
    if(tables.count("callstack")||!tables.count("slice")||!tables.count("thread_track")||
       !tables.count("thread")||!tables.count("process")||!tables.count("thread_state")||!tables.count("trace_bounds"))return false;
    require_sqlite_columns(api,db,"thread",{"utid","tid","name","upid"});
    require_sqlite_columns(api,db,"process",{"upid","pid","name"});
    if(sqlite_columns(api,db,"process").count("machine_id")) {
        SqliteStatement machines(api,db,"SELECT count(DISTINCT machine_id) FROM main.process WHERE machine_id IS NOT NULL");
        if(machines.next()&&machines.integer(0,"machine count")>1)
            throw std::runtime_error("multi-machine Perfetto exports require machine-scoped thread identities");
    }
    require_sqlite_columns(api,db,"thread_track",{"id","utid","name"});
    require_sqlite_columns(api,db,"slice",{"id","parent_id","name","ts","dur","track_id"});
    require_sqlite_columns(api,db,"thread_state",{"id","ts","dur","utid","cpu","state"});
    require_sqlite_columns(api,db,"trace_bounds",{"start_ts","end_ts"});
    const bool io_wait=sqlite_columns(api,db,"thread_state").count("io_wait");
    db.run("CREATE TEMP VIEW process AS SELECT upid AS ipid,pid,name FROM main.process");
    db.run("CREATE TEMP VIEW thread AS SELECT utid AS itid,tid,name,upid AS ipid FROM main.thread");
    const std::string states="CREATE TEMP VIEW thread_state AS SELECT s.id,s.ts,s.dur,t.tid,s.cpu,"+
        std::string(io_wait?"CASE WHEN s.state='D' AND s.io_wait=1 THEN 'D-IO' ELSE s.state END":"s.state")+
        " AS state FROM main.thread_state s JOIN main.thread t ON t.utid=s.utid";
    db.run(states.c_str());
    // Named custom thread tracks are retained as asynchronous observations;
    // thread ownership alone does not prove synchronous stack semantics.
    db.run("CREATE TEMP VIEW callstack AS SELECT s.id,s.parent_id,coalesce(s.name,'') AS name,s.ts,s.dur,tt.utid AS callid,CASE WHEN tt.name IS NULL THEN NULL ELSE s.id END AS cookie FROM main.slice s JOIN main.thread_track tt ON tt.id=s.track_id");
    db.run("CREATE TEMP VIEW trace_range AS SELECT start_ts,end_ts FROM main.trace_bounds");
    // Other similarly named tables have different schemas. Do not silently
    // interpret Perfetto args/instant rows as Trace Streamer payloads.
    // Metadata and capture-loss stats have their own schema-checked readers.
    std::set<std::string> compatible{"thread","process","thread_state","callstack","trace_range"};
    for(const auto* name:{"actual_frame_timeline_slice","expected_frame_timeline_slice","metadata","stats"})
        if(tables.count(name))compatible.insert(name);
    tables=std::move(compatible);return true;
}

std::uint64_t import_frame_timeline_rows(SqliteApi& api,SqliteDb& db,const std::set<std::string>& tables,
    Store& store,bool perfetto,std::uint64_t limit,std::size_t max_record,const perfsage::unit::ControlView& control) {
    std::uint64_t count=0;store.metadata["frame_timeline"]=Array{};
    if(!perfetto)return 0;
    for(const bool actual:{false,true}) {
        const std::string table=actual?"actual_frame_timeline_slice":"expected_frame_timeline_slice";
        if(!tables.count(table))continue;
        require_sqlite_columns(api,db,table,{"id","ts","dur","upid","surface_frame_token","display_frame_token","layer_name"});
        if(actual)require_sqlite_columns(api,db,table,{"present_type","on_time_finish","prediction_type","jank_type"});
        const auto columns=sqlite_columns(api,db,table);
        const auto optional=[&](const char* name) {return actual&&columns.count(name)?std::string("f.")+name:std::string("NULL");};
        const std::string extra=std::string(actual?"f.present_type,f.on_time_finish,f.prediction_type,f.jank_type":"NULL,NULL,NULL,NULL")+
            ","+optional("gpu_composition")+","+optional("is_buffer");
        SqliteStatement query(api,db,"SELECT f.id,f.ts,f.dur,f.upid,p.pid,f.surface_frame_token,f.display_frame_token,f.layer_name,"+
            std::string(extra)+" FROM "+table+" f LEFT JOIN main.process p ON p.upid=f.upid ORDER BY f.ts,f.id");
        while(query.next()) {
            check_cancelled(control);if(++count>limit)throw ParseBudgetExceeded("FrameTimeline row budget exceeded");
            const I id=query.integer(0,"FrameTimeline id"),start=query.integer(1,"FrameTimeline timestamp"),duration=query.integer(2,"FrameTimeline duration");
            if(id<0||start<0||duration< -1||(duration>=0&&start>(std::numeric_limits<I>::max)()-duration))
                throw std::runtime_error("invalid FrameTimeline time or row identity");
            const I upid=query.integer(3,"FrameTimeline process identity");
            const I surface=query.is_null(5)?I(0):query.integer(5,"SurfaceFrame token");
            const I display=query.is_null(6)?I(-1):query.integer(6,"DisplayFrame token");
            if(upid<0||surface<0)throw std::runtime_error("invalid FrameTimeline token identity");
            store.append_event("frame_timeline",Object{{"id",id},{"actual",actual},{"start_ns",perfsage::microsecond_ns(start)},
                {"end_ns",duration<0?I(-1):perfsage::microsecond_ns(start+duration)},{"upid",upid},
                {"pid",query.is_null(4)?I(-1):query.integer(4,"FrameTimeline pid")},
                {"surface_token",surface},{"display_token",display},{"layer_name",query.text(7,"FrameTimeline layer",max_record)},
                {"present_type",query.text(8,"FrameTimeline present type",128)},
                {"on_time_finish",query.is_null(9)?I(-1):query.integer(9,"FrameTimeline on time finish")},
                {"prediction_type",query.text(10,"FrameTimeline prediction",128)},
                {"jank_type",query.text(11,"FrameTimeline jank type",max_record)},
                // Optional exporter flags stay unknown when absent or invalid;
                // valid base timeline facts must not be discarded for them.
                {"gpu_composition",query.type(12)==kSqliteInteger&&
                    (query.integer(12,"gpu composition")==0||query.integer(12,"gpu composition")==1)?Value(query.integer(12,"gpu composition")):Value()},
                {"is_buffer",query.type(13)==kSqliteInteger&&
                    (query.integer(13,"buffer update")==0||query.integer(13,"buffer update")==1)?Value(query.integer(13,"buffer update")):Value()}});
        }
    }
    return count;
}

std::uint64_t import_frame_timeline(SqliteApi& api,SqliteDb& db,const std::set<std::string>& tables,
    Store& store,bool perfetto,std::uint64_t limit,std::size_t max_record,const perfsage::unit::ControlView& control) {
    try {return import_frame_timeline_rows(api,db,tables,store,perfetto,limit,max_record,control);}
    catch(const ParseBudgetExceeded&){throw;}
    catch(const std::runtime_error& error) {
        check_cancelled(control);
        // An optional export family cannot invalidate usable scheduler/stack
        // facts. Preserve explicit failure; never admit a partial positive join.
        store.metadata["frame_timeline_import_error"]=std::string(error.what());
        return 0;
    }
}

std::string sqlite_cookie(SqliteStatement& query,int column,const char* label,std::size_t limit) {
    if(query.is_null(column))return {};
    if(query.type(column)==kSqliteInteger)return std::to_string(query.integer(column,label));
    if(query.type(column)==kSqliteText)return query.text(column,label,limit);
    throw std::runtime_error(std::string("official Trace Streamer ")+label+" must be integer or text");
}

std::string trim_ascii(std::string value) {
    const auto first=value.find_first_not_of(" \t\r\n\f\v");
    if(first==std::string::npos)return {};
    const auto last=value.find_last_not_of(" \t\r\n\f\v");
    return value.substr(first,last-first+1);
}

bool parse_integer_text(std::string value,std::int64_t& output,int base=10,bool* out_of_range=nullptr) {
    value=trim_ascii(std::move(value));
    if(value.empty())return false;
    std::string normalized;normalized.reserve(value.size());
    const char* first=value.data();const char* last=first+value.size();
    char sign=0;if(*first=='+'||*first=='-'){sign=*first;++first;}
    if(first==last)return false;
    if(base==0) {
        base=10;
        if(last-first>2&&first[0]=='0') {
            if(first[1]=='x'||first[1]=='X'){base=16;first+=2;}
            else if(first[1]=='o'||first[1]=='O'){base=8;first+=2;}
            else if(first[1]=='b'||first[1]=='B'){base=2;first+=2;}
            else if(std::any_of(first+1,last,[](char c){return c!='0';}))return false;
        }
    }
    if(first==last)return false;
    if(sign=='-')normalized.push_back(sign);
    normalized.append(first,last);
    const auto parsed=std::from_chars(normalized.data(),normalized.data()+normalized.size(),output,base);
    if(parsed.ec==std::errc::result_out_of_range&&out_of_range)*out_of_range=true;
    return parsed.ec==std::errc()&&parsed.ptr==normalized.data()+normalized.size();
}

std::int64_t sqlite_integer_value(const Value& value,const char* label) {
    if(const auto* integer=std::get_if<std::int64_t>(&value.data))return *integer;
    if(const auto* string=std::get_if<std::string>(&value.data)) {
        std::int64_t parsed=0;bool overflow=false;
        if(parse_integer_text(*string,parsed,10,&overflow))return parsed;
        if(overflow)throw std::runtime_error(std::string("official Trace Streamer Binder ")+label+" exceeds signed 64-bit range");
    }
    throw std::runtime_error(std::string("official Trace Streamer Binder ")+label+" is not a signed integer");
}

std::string semantic_function_name(std::string name) {
    // Match trace_streamer._function_name via sys_trace._semantic_marker for
    // the B marker shape used to normalize exported callstack names.
    static const std::regex suffix(R"(\|[MI][0-9]+(?:\|.*)?$)");
    name=std::regex_replace(name,suffix,"");
    if(name.rfind("B|",0)!=0)return name;
    const auto second=name.find('|',2);
    const auto third=second==std::string::npos?std::string::npos:name.find('|',second+1);
    if(second==std::string::npos||third==std::string::npos||third+1>=name.size())return name;
    std::int64_t pid=0;
    const auto* first=name.data()+2;const auto* last=name.data()+second;
    const auto parsed=std::from_chars(first,last,pid);
    if(parsed.ec!=std::errc()||parsed.ptr!=last)return name;
    return name.substr(third+1);
}

struct SqliteFileStamp {
    bool exists=false;
    std::uint64_t size=0;
    std::filesystem::file_time_type modified{};
    bool operator==(const SqliteFileStamp& other)const noexcept {
        return exists==other.exists&&size==other.size&&(!exists||modified==other.modified);
    }
};
SqliteFileStamp sqlite_file_stamp(const std::filesystem::path& path) {
    std::error_code error;
    const auto exists=std::filesystem::exists(path,error);
    if(error)throw std::runtime_error("cannot inspect official Trace Streamer database sidecar");
    if(!exists)return {};
    const auto size=std::filesystem::file_size(path,error);
    if(error)throw std::runtime_error("cannot size official Trace Streamer database sidecar");
    const auto modified=std::filesystem::last_write_time(path,error);
    if(error)throw std::runtime_error("cannot read official Trace Streamer database modification time");
    return {true,size,modified};
}

std::shared_ptr<Store> build_trace_streamer_facts(const std::string& path,std::uint64_t max_bytes,
    std::uint64_t max_events,std::uint64_t max_record,const perfsage::unit::ControlView& control) {
    const auto database_path=std::filesystem::u8path(path);
    auto wal_path=database_path;wal_path+=std::filesystem::path("-wal");
    const auto database_stamp=sqlite_file_stamp(database_path),wal_stamp=sqlite_file_stamp(wal_path);
    if(!database_stamp.exists)throw std::runtime_error("cannot stat official Trace Streamer database");
    if(database_stamp.size>max_bytes||wal_stamp.size>max_bytes-database_stamp.size)
        throw ParseBudgetExceeded("official Trace Streamer database byte budget exceeded");
    SqliteApi api;
    SqliteDb db(api,path,control);
    auto tables=sqlite_tables(api,db);
    const bool perfetto=normalize_perfetto_export(api,db,tables);
    for(const auto* table:{"thread","process","thread_state","callstack","trace_range"})
        if(!tables.count(table))throw std::runtime_error("unsupported official Trace Streamer database schema: missing "+std::string(table));
    require_sqlite_columns(api,db,"thread",{"itid","tid","name","ipid"});
    require_sqlite_columns(api,db,"process",{"ipid","pid"});
    require_sqlite_columns(api,db,"thread_state",{"id","ts","dur","tid","cpu","state"});
    require_sqlite_columns(api,db,"callstack",{"id","parent_id","name","ts","dur","callid","cookie"});
    const auto callstack_columns=sqlite_columns(api,db,"callstack");
    require_sqlite_columns(api,db,"trace_range",{"start_ts","end_ts"});

    bool has_events=false;
    for(const auto* table:{"thread_state","callstack","instant","sched_slice","measure"}) {
        if(!tables.count(table))continue;
        SqliteStatement query(api,db,"SELECT 1 FROM \""+std::string(table)+"\" LIMIT 1");
        if(query.next()){has_events=true;break;}
    }
    if(!has_events)throw NoUsableEvents("Trace Streamer database exported no usable events");

    I first=0,last=0;
    {
        SqliteStatement query(api,db,"SELECT start_ts,end_ts FROM trace_range LIMIT 1");
        if(!query.next())throw std::runtime_error("official Trace Streamer database has no trace range");
        first=perfsage::microsecond_ns(query.integer(0,"trace start"));last=perfsage::microsecond_ns(query.integer(1,"trace end"));
        if(first<0||last<=first)throw std::runtime_error("official Trace Streamer database has an invalid trace range");
    }

    std::uint64_t parsed_events=0,quality_count=0;
    if(tables.count("stat")) {
        require_sqlite_columns(api,db,"stat",{"stat_type","count"});
        SqliteStatement query(api,db,"SELECT stat_type,coalesce(sum(count),0) FROM stat GROUP BY stat_type");
        while(query.next()) {
            const auto kind=query.text(0,"stat type",256);
            const auto count=query.integer(1,"stat count");
            if(count<0)throw std::runtime_error("official Trace Streamer stat count is negative");
            if(kind=="received")parsed_events=std::uint64_t(count);
            else if(kind=="data_lost"||kind=="invalid_data") {
                if(std::uint64_t(count)>std::numeric_limits<std::uint64_t>::max()-quality_count)
                    throw std::runtime_error("official Trace Streamer quality count overflow");
                quality_count+=std::uint64_t(count);
            }
        }
    }
    if(parsed_events>max_events)throw ParseBudgetExceeded("official Trace Streamer event budget exceeded");
    if(quality_count>std::uint64_t((std::numeric_limits<I>::max)()))
        throw std::runtime_error("official Trace Streamer quality count exceeds signed 64-bit range");

    std::map<I,I> processes_by_ipid;
    std::map<I,std::vector<I>> process_candidates;
    {
        SqliteStatement query(api,db,"SELECT ipid,pid FROM process ORDER BY ipid");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer process row budget exceeded");
            const auto ipid=query.integer(0,"process internal id");
            if(ipid<0)throw std::runtime_error("official Trace Streamer process internal id is negative");
            if(query.is_null(1))continue;
            const auto pid=query.integer(1,"process id");
            if(pid<0)throw std::runtime_error("official Trace Streamer process id is negative");
            const auto inserted=processes_by_ipid.emplace(ipid,pid);
            if(!inserted.second&&inserted.first->second!=pid)
                throw std::runtime_error("official Trace Streamer process internal id is ambiguous");
            process_candidates[ipid].push_back(pid);
        }
    }
    std::map<I,I> itid_to_tid;
    std::map<I,std::vector<std::pair<I,std::string>>> thread_candidates;
    std::map<I,std::set<I>> tid_process_candidates;
    std::map<I,std::set<std::string>> tid_name_candidates;
    {
        SqliteStatement query(api,db,"SELECT itid,tid,name,ipid FROM thread ORDER BY itid");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer thread row budget exceeded");
            const auto itid=query.integer(0,"thread internal id");const auto tid=query.integer(1,"thread id");
            const auto name=query.text(2,"thread name",std::size_t(max_record));
            const auto ipid=query.is_null(3)?I(-1):query.integer(3,"thread process internal id");
            if(itid<0||tid<0||ipid< -1)throw std::runtime_error("official Trace Streamer thread identity is negative");
            if(!itid_to_tid.emplace(itid,tid).second)
                throw std::runtime_error("official Trace Streamer thread internal id is duplicated");
            thread_candidates[tid].emplace_back(itid,name);
            tid_name_candidates[tid].insert(name);
            const auto process=processes_by_ipid.find(ipid);
            if(ipid>=0&&process!=processes_by_ipid.end())tid_process_candidates[tid].insert(process->second);
        }
    }

    Builder builder;
    auto& store=builder.store;
    if(tables.count("metadata")) {
        const auto columns=sqlite_columns(api,db,"metadata");
        if(columns.count("name")&&columns.count("str_value")) {
            SqliteStatement query(api,db,"SELECT name,str_value FROM metadata WHERE name LIKE '/sys/devices/system/cpu/%' AND str_value IS NOT NULL");
            std::uint64_t count=0;
            while(query.next()) {
                check_cancelled(control);if(++count>max_events)throw ParseBudgetExceeded("captured policy metadata row budget exceeded");
                perfsage::facts::source_metadata_line(store,query.text(0,"captured sysfs path",std::size_t(max_record))+": "+
                    query.text(1,"captured sysfs value",std::size_t(max_record)),I(count));
            }
        }
    }
    if(tables.count("stats")) {
        const auto columns=sqlite_columns(api,db,"stats");
        if(columns.count("severity")&&columns.count("name")&&columns.count("value")) {
            const bool indexed=columns.count("idx")!=0;
            SqliteStatement query(api,db,indexed?"SELECT name,idx,value FROM stats WHERE severity='data_loss'":
                "SELECT name,0,value FROM stats WHERE severity='data_loss'");
            std::map<std::pair<std::string,I>,I> counts;std::uint64_t count=0;
            while(query.next()) {
                check_cancelled(control);if(++count>max_events)throw ParseBudgetExceeded("capture loss metadata row budget exceeded");
                const auto name=query.text(0,"capture loss name",std::size_t(max_record));
                const I index=query.is_null(1)?0:query.integer(1,"capture loss index"),value=query.integer(2,"capture loss count");
                if(value<0)throw std::runtime_error("negative capture loss counter");
                auto& total=counts[{name,index}];if(value>(std::numeric_limits<I>::max)()-total)throw std::runtime_error("capture loss counter overflow");total+=value;
            }
            for(const auto& row:counts) {
                const auto& name=row.first.first;
                if(name.size()>=6&&name.compare(name.size()-6,6,"_begin")==0)continue;
                I loss=row.second;
                if(name.size()>=4&&name.compare(name.size()-4,4,"_end")==0) {
                    const auto initial=counts.find({name.substr(0,name.size()-4)+"_begin",row.first.second});
                    // Cumulative CPU counters require both endpoints. A positive
                    // initial count describes history before this capture.
                    if(initial==counts.end())continue;
                    loss=std::max<I>(0,loss-initial->second);
                }
                perfsage::facts::note_trace_loss(store,"perfetto_"+name,loss);
            }
        }
    }
    const auto frame_timeline_rows=import_frame_timeline(api,db,tables,store,perfetto,max_events,std::size_t(max_record),control);
    store.metadata["frame_timeline_clock"]=perfetto&&store.metadata.at("frame_timeline_import_error").null()?"perfetto_trace_time":"unavailable";
    store.first=first;store.last=last;
    store.quality_count=quality_count;
    if(quality_count)perfsage::facts::note_trace_loss(store,"export_data_lost_or_invalid",I(quality_count));
    Value candidates=Value::object(),process_names=Value::object(),wake_ambiguities=Value::array();
    for(const auto& candidate:tid_process_candidates) {
        Array values;for(const auto pid:candidate.second)values.emplace_back(pid);
        if(candidate.second.size()>1)candidates[std::to_string(candidate.first)]=std::move(values);
    }
    if(tables.count("process")&&sqlite_columns(api,db,"process").count("name")) {
        std::map<I,std::set<std::string>> names;
        SqliteStatement query(api,db,"SELECT pid,name FROM process ORDER BY pid");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer process-name row budget exceeded");
            if(query.is_null(0))continue;
            const auto pid=query.integer(0,"process id");const auto name=query.text(1,"process name",std::size_t(max_record));
            if(!name.empty()&&name.find('\0')==std::string::npos)names[pid].insert(name);
        }
        for(const auto& row:names)if(row.second.size()==1)process_names[std::to_string(row.first)]=*row.second.begin();
    }
    store.metadata["thread_process_candidates"]=std::move(candidates);
    store.metadata["process_names"]=std::move(process_names);
    store.metadata["wake_association_ambiguities"]=std::move(wake_ambiguities);
    store.metadata["source_ref_kind"]="sqlite_row_id";
    store.metadata["parsed_lines"]=0;
    store.metadata["trace_bounds_ns"]=Array{first,last};
    store.metadata["fact_capabilities"]=Object{{"scheduler","available"},{"functions","available"},
        {"wakeup",tables.count("instant")?"available_when_recorded":"unavailable"},
        {"async_finish_thread","unavailable"},{"async_raw_endpoints","unavailable_from_callstack"},
        {"exited_and_unknown_state_rows","retained_as_counts_only"},
        {"thread_lifecycles","unavailable_from_official_export_schema"},
        {"io_intervals","unavailable_from_official_export_schema"},
        {"block_requests","unavailable_from_official_export_schema"},
        {"present_signals","unavailable_from_official_export_schema"},
        {"cpu_idle_intervals","unavailable_from_official_export_schema"},
        {"priorities",tables.count("sched_slice")?"imported_from_sched_slice":"unavailable"},
        {"cpu_frequencies",tables.count("measure")&&tables.count("cpu_measure_filter")?"imported_from_measure":"unavailable"},
        {"cpu_frequency_limits",tables.count("measure")&&tables.count("cpu_measure_filter")?"imported_from_measure":"unavailable"},
        {"blocked_reasons",tables.count("args")&&tables.count("data_dict")?"imported_when_exported":"unavailable"},
        {"binder",tables.count("args")&&tables.count("data_dict")&&
            callstack_columns.count("cat")&&callstack_columns.count("argsetid")?
            "available_for_import":"unavailable_from_export_schema"},
        {"filemap",tables.count("perfsage_filemap")?"imported_from_native_supplement":"unavailable"},
        {"file_io","unavailable_from_official_sample_tables"},{"bio_latency","unavailable_from_official_sample_tables"},
        {"interrupt_payload","not_exported_as_queryable_rows"},
        {"clock_sync_points","not_exported_as_queryable_rows"},{"resource_event_families","partial_native_import"}};

    std::map<I,std::string> names_by_tid;
    std::map<I,I> unique_processes;
    std::set<I> ambiguous_process_tids;
    for(const auto& row:thread_candidates) {
        const auto tid=row.first;
        if(tid_name_candidates[tid].size()==1)names_by_tid[tid]=*tid_name_candidates[tid].begin();
        const auto pids=tid_process_candidates.find(tid);
        if(pids!=tid_process_candidates.end()) {
            if(pids->second.size()==1)unique_processes[tid]=*pids->second.begin();
            else ambiguous_process_tids.insert(tid);
        }
    }

    std::uint64_t max_ref=0;
    struct PendingState {I start,end,tid,cpu,line,end_line;int kind;};
    std::optional<PendingState> pending;
    std::map<std::string,std::uint64_t> unquantified_state_counts;
    auto flush_state=[&]() {
        if(!pending)return;
        if(pending->kind>=1&&pending->kind<=5)
            store.states[pending->tid].push_back({pending->start,pending->end,pending->line,pending->end_line,pending->cpu,pending->kind});
        pending.reset();
    };
    {
        SqliteStatement query(api,db,"SELECT id,ts,dur,tid,cpu,state FROM thread_state WHERE dur>0 AND dur<9223372036854775807 ORDER BY tid,ts,id");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer thread-state row budget exceeded");
            const auto row_id=query.integer(0,"thread-state row id");const auto raw_start=query.integer(1,"thread-state timestamp");
            const auto duration=query.integer(2,"thread-state duration");const auto tid=query.integer(3,"thread-state tid");
            const auto cpu=query.is_null(4)?I(-1):query.integer(4,"thread-state CPU");const auto label=query.text(5,"thread state",128);
            if(row_id<0||raw_start<0||duration<=0||duration==(std::numeric_limits<I>::max)()||
               raw_start>(std::numeric_limits<I>::max)()-duration||cpu< -1)
                throw std::runtime_error("official Trace Streamer thread-state row is out of range");
            const auto start=perfsage::microsecond_ns(raw_start);
            const auto end=perfsage::microsecond_ns(raw_start+duration);
            if(start==end)continue;
            max_ref=std::max(max_ref,std::uint64_t(row_id));
            int kind=0;
            if(label=="Running")kind=1;else if(label=="R"||label=="R+")kind=2;
            else if(label=="S")kind=3;else if(label=="D"||label=="D-NIO")kind=4;
            else if(label=="D-IO")kind=5;else if(label=="X"||label=="x")kind=6;
            if(kind<1||kind>5)++unquantified_state_counts[kind==6?"exited":"unknown"];
            PendingState current{start,end,tid,cpu,row_id,row_id,kind};
            if(pending&&tid==pending->tid&&start<pending->end) {
                if(cpu==pending->cpu&&kind==pending->kind) {
                    if(current.end>pending->end){pending->end=current.end;pending->end_line=row_id;}
                    continue;
                }
                current.start=pending->end;
                if(current.start>=current.end)continue;
            }
            flush_state();pending=current;
        }
        flush_state();
    }
    Value state_counts=Value::object();
    for(const auto& row:unquantified_state_counts)state_counts[row.first]=std::int64_t(row.second);

    // Callstack spans are already materialized in the official export. Keep
    // their SQLite row identity; do not infer raw async endpoint events.
    struct ParentRef {I tid;std::int64_t local;};
    struct PendingParent {I tid,parent_id;std::int64_t local;bool has_parent,asynchronous;};
    std::map<I,std::vector<ParentRef>> call_ids;
    std::vector<PendingParent> pending_parents;
    std::uint64_t call_rows=0;
    std::uint64_t async_rows=0;
    Object parent_diagnostics{{"parent_references",0},{"resolved",0},{"root_rows",0},
        {"missing",0},{"ambiguous",0},{"cross_thread",0},{"cycles",0},
        {"async_parent_skipped",0}};
    {
        SqliteStatement query(api,db,"SELECT c.id,c.parent_id,c.name,c.ts,c.dur,t.tid,c.cookie,t.ipid FROM callstack c JOIN thread t ON t.itid=c.callid WHERE c.dur>0 AND c.dur<9223372036854775807 ORDER BY c.ts,c.id");
        while(query.next()) {
            check_cancelled(control);if(++call_rows>max_events)throw ParseBudgetExceeded("official Trace Streamer callstack row budget exceeded");
            const auto row_id=query.integer(0,"callstack row id");const bool parent_null=query.is_null(1);
            const auto parent_id=parent_null?I(-1):query.integer(1,"callstack parent id");
            if(query.is_null(2))throw std::runtime_error("official Trace Streamer callstack name is NULL");
            const auto raw_name=query.text(2,"callstack name",std::size_t(max_record));
            const auto raw_start=query.integer(3,"callstack timestamp");const auto duration=query.integer(4,"callstack duration");
            const auto tid=query.integer(5,"callstack tid");const bool async=!query.is_null(6);
            const auto cookie=sqlite_cookie(query,6,"callstack cookie",std::size_t(max_record));
            const auto ipid=query.is_null(7)?I(-1):query.integer(7,"callstack process internal id");
            if(row_id<0||raw_start<0||duration<=0||duration==(std::numeric_limits<I>::max)()||
               raw_start>(std::numeric_limits<I>::max)()-duration||ipid< -1)
                throw std::runtime_error("official Trace Streamer callstack row is out of range");
            const auto start=perfsage::microsecond_ns(raw_start);
            const auto end=perfsage::microsecond_ns(raw_start+duration);
            const bool has_parent=!parent_null&&parent_id!=4294967295LL;
            const auto process=ipid>=0?processes_by_ipid.find(ipid):processes_by_ipid.end();
            Function function{start,end,row_id,row_id,tid,-1,
                process==processes_by_ipid.end()?I(0):process->second,-1,
                semantic_function_name(raw_name),cookie,async,true};
            auto& rows=store.functions[tid];const auto local=static_cast<std::int64_t>(rows.size());
            rows.push_back(std::move(function));call_ids[row_id].push_back({tid,local});
            pending_parents.push_back({tid,parent_id,local,has_parent,async});
            if(async)++async_rows;
            max_ref=std::max(max_ref,std::uint64_t(row_id));
        }
    }
    // The official export's ORDER BY ts,id does not guarantee that a parent
    // row precedes its child. Resolve only after importing the complete
    // callstack while retaining the original per-thread row order.
    for(const auto& pending:pending_parents) {
        if(pending.asynchronous) {++std::get<I>(parent_diagnostics["async_parent_skipped"].data);continue;}
        if(!pending.has_parent) {++std::get<I>(parent_diagnostics["root_rows"].data);continue;}
        ++std::get<I>(parent_diagnostics["parent_references"].data);
        const auto found=call_ids.find(pending.parent_id);
        if(found==call_ids.end()) {++std::get<I>(parent_diagnostics["missing"].data);continue;}
        if(found->second.size()!=1) {++std::get<I>(parent_diagnostics["ambiguous"].data);continue;}
        if(found->second.front().tid!=pending.tid) {++std::get<I>(parent_diagnostics["cross_thread"].data);continue;}
        auto& child=store.functions[pending.tid][std::size_t(pending.local)];
        child.parent=found->second.front().local;
        ++std::get<I>(parent_diagnostics["resolved"].data);
    }
    // Parent links are a functional graph. TraceStreamer export row order is
    // timestamp order, so forward references are valid; only cyclic ancestry
    // is discarded. Keep unrelated imported rows and expose the repair count.
    for(auto& thread:store.functions) {
        auto& rows=thread.second;std::vector<std::uint8_t> color(rows.size(),0);
        for(std::size_t origin=0;origin<rows.size();++origin) {
            if(color[origin])continue;
            std::vector<std::size_t> path;std::map<std::size_t,std::size_t> path_positions;
            std::size_t cursor=origin;
            bool ended_at_root=false;
            while(color[cursor]==0) {
                color[cursor]=1;path_positions[cursor]=path.size();path.push_back(cursor);
                const auto parent=rows[cursor].parent;
                if(parent<0){ended_at_root=true;break;}
                cursor=std::size_t(parent);
            }
            const auto cycle=path_positions.find(cursor);
            if(!ended_at_root&&color[cursor]==1&&cycle!=path_positions.end()) {
                const auto cycle_begin=cycle->second;
                for(std::size_t i=cycle_begin;i<path.size();++i) {
                    rows[path[i]].parent=-1;
                    ++std::get<I>(parent_diagnostics["cycles"].data);
                }
            }
            for(const auto index:path)color[index]=2;
        }
    }
    const auto cycle_count=std::get<I>(parent_diagnostics["cycles"].data);
    if(cycle_count>0) {
        auto& resolved=std::get<I>(parent_diagnostics["resolved"].data);
        resolved=std::max<I>(0,resolved-cycle_count);
    }
    parent_diagnostics["complete"]=std::get<I>(parent_diagnostics["missing"].data)==0&&
        std::get<I>(parent_diagnostics["ambiguous"].data)==0&&
        std::get<I>(parent_diagnostics["cross_thread"].data)==0&&cycle_count==0;
    store.metadata["callstack_parent_diagnostics"]=std::move(parent_diagnostics);
    store.metadata["callstack_async_row_count"]=static_cast<I>(std::min<std::uint64_t>(async_rows,
        std::uint64_t((std::numeric_limits<I>::max)())));
    const auto unresolved_parents=std::get<I>(store.metadata.at("callstack_parent_diagnostics").at("missing").data)+
        std::get<I>(store.metadata.at("callstack_parent_diagnostics").at("ambiguous").data)+
        std::get<I>(store.metadata.at("callstack_parent_diagnostics").at("cross_thread").data)+cycle_count;
    if(unresolved_parents>0) {
        const auto value=static_cast<std::uint64_t>(unresolved_parents);
        if(value>std::uint64_t((std::numeric_limits<I>::max)())-quality_count)
            throw std::runtime_error("callstack parent quality count overflow");
        quality_count+=value;store.quality_count=quality_count;
    }

    // Match TraceStreamerIndex._resource_events' Binder projection. These are
    // explicitly typed transaction send/receive observations; no wait-owner
    // claim is made here. The destination slice argument is the exported
    // row-level identity used by the Python adapter to locate a receiver.
    bool binder_imported=false;
    if(tables.count("args")&&tables.count("data_dict")&&
       callstack_columns.count("cat")&&callstack_columns.count("argsetid")) {
        require_sqlite_columns(api,db,"args",{"argset","key","datatype","value"});
        require_sqlite_columns(api,db,"data_dict",{"id","data"});
        const std::string query_sql=
            "SELECT c.id,c.ts,t.tid,c.name,k.data,a.datatype,"
            "CASE WHEN a.datatype=1 THEN d.data ELSE a.value END,"
            "receiver.id,receiver.ts,rt.tid,a.rowid "
            "FROM callstack c JOIN thread t ON t.itid=c.callid "
            "JOIN args a ON a.argset=c.argsetid "
            "JOIN data_dict k ON k.id=a.key "
            "LEFT JOIN data_dict d ON d.id=a.value AND a.datatype=1 "
            "LEFT JOIN args da ON da.argset=c.argsetid AND da.key=(SELECT id FROM data_dict WHERE data='destination slice id' LIMIT 1) "
            "LEFT JOIN callstack receiver ON receiver.id=da.value "
            "LEFT JOIN thread rt ON rt.itid=receiver.callid "
            "WHERE c.cat='binder' AND c.name IN ('binder transaction','binder transaction async') "
            "ORDER BY c.ts,c.id,a.rowid";
        SqliteStatement query(api,db,query_sql);
        std::uint64_t rows=0;I previous_id=-1;std::map<std::string,Value> attributes;
        I sender_stamp=0,sender_tid=0;std::string sender_name;
        I sender_row=0;std::set<std::tuple<I,I,I>> receiver_candidates;
        auto flush_binder=[&]() {
            if(previous_id<0)return;
            const auto transaction=attributes.find("transaction id");
            if(transaction==attributes.end()) {
                ++quality_count;
                if(store.metadata["quality"].items().size()<20)
                    store.metadata["quality"].push(Object{{"line",sender_row},
                        {"reason","official_binder_transaction_missing_identity"}});
                attributes.clear();previous_id=-1;return;
            }
            const auto identity=sqlite_integer_value(transaction->second,"transaction identity");
            Object send{{"timestamp_ns",sender_stamp},{"event","binder_transaction"},
                {"transaction",identity},{"emitter_tid",sender_tid},{"dest_proc",Value()},
                {"dest_thread",Value()},{"reply",Value()},{"flags",0},{"source_line",sender_row}};
            auto optional_integer=[&](const char* key,const char* field) {
                const auto found=attributes.find(key);
                if(found!=attributes.end())send[field]=sqlite_integer_value(found->second,field);
            };
            optional_integer("destination process","dest_proc");
            optional_integer("destination thread","dest_thread");
            optional_integer("reply transaction?","reply");
            const auto flags=attributes.find("flags");
            if(flags!=attributes.end()) {
                std::string token;
                if(const auto* raw=std::get_if<std::string>(&flags->second.data)) {
                    const auto end=raw->find_first_of(" \t\r\n");token=raw->substr(0,end);
                } else token=flags->second.json();
                I parsed_flags=0;bool overflow=false;
                if(parse_integer_text(token,parsed_flags,0,&overflow))send["flags"]=parsed_flags;
                else if(overflow)throw std::runtime_error("official Trace Streamer Binder flags exceed signed 64-bit range");
            }
            store.append_event("binder_events",Value(std::move(send)));
            max_ref=std::max(max_ref,std::uint64_t(sender_row));
            if(receiver_candidates.size()>1) {
                ++quality_count;
                if(store.metadata["quality"].items().size()<20)
                    store.metadata["quality"].push(Object{{"line",sender_row},
                        {"reason","official_binder_destination_slice_is_ambiguous"}});
            } else if(!receiver_candidates.empty()) {
                const auto [receiver_row,receiver_stamp,receiver_tid]=*receiver_candidates.begin();
                if(receiver_row>=0&&receiver_stamp>=sender_stamp&&receiver_tid>=0) {
                store.append_event("binder_events",Object{{"timestamp_ns",receiver_stamp},
                    {"event","binder_transaction_received"},{"transaction",identity},
                    {"emitter_tid",receiver_tid},{"dest_proc",Value()},{"dest_thread",Value()},
                    {"reply",Value()},{"flags",0},{"source_line",receiver_row}});
                max_ref=std::max(max_ref,std::uint64_t(receiver_row));
                }
            }
            attributes.clear();receiver_candidates.clear();previous_id=-1;
        };
        while(query.next()) {
            check_cancelled(control);
            if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer Binder row budget exceeded");
            const auto row_id=query.integer(0,"Binder sender row");
            if(row_id<0)throw std::runtime_error("official Trace Streamer Binder sender row is out of range");
            if(previous_id>=0&&row_id!=previous_id)flush_binder();
            if(previous_id<0) {
                previous_id=row_id;sender_row=row_id;
                sender_stamp=perfsage::microsecond_ns(query.integer(1,"Binder sender timestamp"));
                sender_tid=query.integer(2,"Binder sender tid");
                sender_name=query.text(3,"Binder call name",128);
                if(sender_stamp<0||sender_tid<0||sender_name.empty())
                    throw std::runtime_error("official Trace Streamer Binder sender identity is invalid");
                receiver_candidates.clear();
            }
            if(!query.is_null(7)) {
                    const auto receiver_row=query.integer(7,"Binder destination callstack row");
                    const auto receiver_stamp=perfsage::microsecond_ns(query.integer(8,"Binder receiver timestamp"));
                    const auto receiver_tid=query.integer(9,"Binder receiver tid");
                    if(receiver_row<0||receiver_stamp<0||receiver_tid<0)
                        throw std::runtime_error("official Trace Streamer Binder destination identity is invalid");
                    receiver_candidates.emplace(receiver_row,receiver_stamp,receiver_tid);
            }
            const auto key=query.text(4,"Binder argument name",512);
            const auto datatype=query.integer(5,"Binder argument datatype");
            if(datatype<0||datatype>std::numeric_limits<int>::max())
                throw std::runtime_error("official Trace Streamer Binder argument datatype is out of range");
            if(query.is_null(6))continue;
            const auto raw=sqlite_cookie(query,6,"Binder argument value",std::size_t(max_record));
            if(query.type(6)==kSqliteInteger)attributes[key]=query.integer(6,"Binder argument value");
            else attributes[key]=raw;
        }
        flush_binder();binder_imported=true;
    }

    if(tables.count("sched_slice")) {
        require_sqlite_columns(api,db,"sched_slice",{"id","ts","dur","itid","cpu","priority"});
        SqliteStatement query(api,db,"SELECT s.id,s.ts,t.tid,s.cpu,s.priority FROM sched_slice s JOIN thread t ON s.itid=t.itid WHERE s.dur>0 ORDER BY s.ts,s.id");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer scheduler-slice row budget exceeded");
            const auto id=query.integer(0,"scheduler-slice row id");const auto stamp=perfsage::microsecond_ns(query.integer(1,"scheduler-slice timestamp"));
            const auto tid=query.integer(2,"scheduler-slice tid");const auto cpu=query.is_null(3)?I(-1):query.integer(3,"scheduler-slice CPU");
            const auto priority=query.integer(4,"scheduler-slice priority");
            if(id<0||stamp<0||cpu< -1)throw std::runtime_error("official Trace Streamer scheduler-slice row is out of range");
            store.timelines["priorities"][tid].push_back({stamp,priority,0,id,0});
            max_ref=std::max(max_ref,std::uint64_t(id));
        }
    }

    if(tables.count("measure")&&tables.count("cpu_measure_filter")) {
        require_sqlite_columns(api,db,"measure",{"ts","filter_id","value"});
        require_sqlite_columns(api,db,"cpu_measure_filter",{"id","name","cpu"});
        {
            SqliteStatement query(api,db,"SELECT m.rowid,m.ts,f.cpu,m.value FROM measure m JOIN cpu_measure_filter f ON f.id=m.filter_id WHERE f.name='cpu_frequency' ORDER BY m.ts,m.rowid");
            std::uint64_t rows=0;
            while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer frequency row budget exceeded");
                const auto id=query.integer(0,"frequency row id");const auto stamp=perfsage::microsecond_ns(query.integer(1,"frequency timestamp"));
                const auto cpu=query.integer(2,"frequency CPU",true);const auto frequency=query.integer(3,"frequency value",true);
                if(id<0||stamp<0)throw std::runtime_error("official Trace Streamer frequency row is out of range");
                store.timelines["cpu_frequencies"][cpu].push_back({stamp,frequency,0,id,0});
                max_ref=std::max(max_ref,std::uint64_t(id));
            }
        }
        {
            SqliteStatement query(api,db,"SELECT m.rowid,m.ts,f.cpu,f.name,m.value FROM measure m JOIN cpu_measure_filter f ON f.id=m.filter_id WHERE f.name IN ('cpu_frequency_limits_max','cpu_frequency_limits_min') ORDER BY m.ts,m.rowid");
            std::map<I,std::map<std::string,I>> pending_limits;std::uint64_t rows=0;
            while(query.next()) {
                check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer frequency-limit row budget exceeded");
                const auto id=query.integer(0,"frequency-limit row id");const auto stamp=perfsage::microsecond_ns(query.integer(1,"frequency-limit timestamp"));
                const auto cpu=query.integer(2,"frequency-limit CPU",true);const auto label=query.text(3,"frequency-limit name",128);
                const auto value=query.integer(4,"frequency-limit value",true);
                const bool is_max=label.size()>=4&&label.substr(label.size()-4)=="_max";
                const bool is_min=label.size()>=4&&label.substr(label.size()-4)=="_min";
                if(id<0||stamp<0||(!is_max&&!is_min))throw std::runtime_error("official Trace Streamer frequency-limit row is invalid");
                auto& values=pending_limits[cpu];values[is_max?"max":"min"]=value;
                if(values.size()==2) {
                    store.timelines["cpu_frequency_limits"][cpu].push_back({stamp,values["min"],values["max"],id,0});
                    max_ref=std::max(max_ref,std::uint64_t(id));
                }
            }
        }
    }

    if(tables.count("args")&&tables.count("data_dict")) {
        require_sqlite_columns(api,db,"args",{"argset","key","datatype","value"});
        require_sqlite_columns(api,db,"data_dict",{"id","data"});
        SqliteStatement query(api,db,"SELECT s.id,s.ts,s.dur,s.tid,s.state,d.data FROM thread_state s JOIN args a ON a.argset=s.arg_setid JOIN data_dict k ON k.id=a.key JOIN data_dict d ON d.id=a.value WHERE k.data='caller' AND a.datatype=1 AND s.dur>0 AND s.state IN ('D','D-IO','D-NIO') ORDER BY s.ts,s.id");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer blocked-reason row budget exceeded");
            const auto id=query.integer(0,"blocked-reason row id");const auto raw_stamp=query.integer(1,"blocked-reason timestamp");
            const auto duration=query.integer(2,"blocked-reason duration");const auto tid=query.integer(3,"blocked-reason tid");
            const auto state=query.text(4,"blocked-reason state",128);
            const auto caller=query.text(5,"blocked-reason caller",std::size_t(max_record));
            if(id<0||raw_stamp<0||duration<=0||raw_stamp>(std::numeric_limits<I>::max)()-duration)
                throw std::runtime_error("official Trace Streamer blocked-reason row is out of range");
            const auto stamp=perfsage::microsecond_ns(raw_stamp);
            const auto end=perfsage::microsecond_ns(raw_stamp+duration);
            if(state!="D"&&state!="D-IO"&&state!="D-NIO")continue;
            store.blocked[std::to_string(tid)].append(Object{{"timestamp_ns",stamp},{"caller",caller},{"io_wait",state=="D-IO"?1:0},
                {"source_line",id},{"raw",caller},{"wait_start_ns",stamp},{"wait_end_ns",end},
                {"wait_duration_ns",end-stamp},{"resolved_wait_state",state=="D-IO"?"io":"d"},
                {"relation_kind","same_thread_state_row_identity"},{"wait_owner_claim",false}});
            max_ref=std::max(max_ref,std::uint64_t(id));
        }
    }

    bool file_io_imported=false;
    if(tables.count("file_system_sample")&&tables.count("data_dict")) {
        const auto fs_columns=sqlite_columns(api,db,"file_system_sample");
        const std::set<std::string> required={"id","start_ts","end_ts","ipid","itid","type","fd","file_id"};
        if(std::includes(fs_columns.begin(),fs_columns.end(),required.begin(),required.end())) {
            require_sqlite_columns(api,db,"data_dict",{"id","data"});
            const auto error_expr=fs_columns.count("error_code")?"f.error_code":"NULL";
            SqliteStatement query(api,db,"SELECT f.id,f.start_ts,f.end_ts,t.tid,f.ipid,f.type,f.fd,f.file_id,d.data,"+
                std::string(error_expr)+" FROM file_system_sample f JOIN thread t ON t.itid=f.itid "+
                "LEFT JOIN data_dict d ON d.id=f.file_id WHERE f.end_ts>f.start_ts ORDER BY f.start_ts,f.id");
            struct FileIoRow {I id,start,end,tid,pid,kind,fd,path_id;bool success;};
            std::vector<FileIoRow> rows;std::vector<I> packed;std::vector<I> resolved;
            std::uint64_t count=0;
            while(query.next()) {
                check_cancelled(control);
                if(++count>max_events)throw ParseBudgetExceeded("official Trace Streamer file-system row budget exceeded");
                const auto id=query.integer(0,"file-system row id");const auto raw_start=query.integer(1,"file-system start");
                const auto raw_end=query.integer(2,"file-system end");const auto tid=query.integer(3,"file-system tid");
                const auto pid=query.integer(4,"file-system process internal id");const auto kind=query.integer(5,"file-system operation");
                const auto fd=query.is_null(6)?I(-1):query.integer(6,"file-system fd");
                const auto path_id=query.is_null(7)?I(-1):query.integer(7,"file-system path id");
                const auto path=query.text(8,"file-system path",std::size_t(max_record));
                const auto error=query.is_null(9)?std::string():sqlite_cookie(query,9,"file-system error code",256);
                if(id<0||raw_start<0||raw_end<=raw_start||tid<0||pid<0||kind<0||fd< -1||path_id< -1)
                    throw std::runtime_error("official Trace Streamer file-system row is out of range");
                const auto start=perfsage::microsecond_ns(raw_start);
                const auto end=perfsage::microsecond_ns(raw_end);
                if(start==end)continue;
                const auto normalized_error=trim_ascii(error);
                const bool success=normalized_error.empty()||normalized_error=="0"||normalized_error=="0x0";
                const auto interned_path=path.empty()?I(-1):store.intern_resource_path(path);
                rows.push_back({id,start,end,tid,pid,kind,fd,interned_path,success});
                packed.insert(packed.end(),{pid,kind,fd,interned_path,
                    success?I(1):I(0),start,end});
                max_ref=std::max(max_ref,std::uint64_t(id));
            }
            if(!rows.empty()) {
                resolved.resize(rows.size());
                if(perfsage_file_descriptor_paths(packed.data(),rows.size(),resolved.data())!=0)
                    throw std::runtime_error("official Trace Streamer file descriptor history is invalid");
            }
            for(std::size_t i=0;i<rows.size();++i) {
                const auto& row=rows[i];const auto source=resolved[i];
                const FileIoRow* source_row=source>=0&&std::uint64_t(source)<rows.size()?&rows[std::size_t(source)]:nullptr;
                const auto path_id=source_row?source_row->path_id:I(-1);
                const auto resolution=path_id<0?2:row.path_id>=0?0:1;
                store.file_io_events.push_back({row.start,row.end,row.tid,row.pid,row.id,row.fd,row.kind,
                    path_id,source_row?source_row->id:I(-1),row.success,resolution});
            }
            file_io_imported=true;
        }
    }

    bool bio_latency_imported=false;
    if(tables.count("bio_latency_sample")&&tables.count("data_dict")) {
        const auto bio_columns=sqlite_columns(api,db,"bio_latency_sample");
        const std::set<std::string> required={"id","start_ts","end_ts","itid"};
        const auto path_column=bio_columns.count("path")?"path":bio_columns.count("path_id")?"path_id":nullptr;
        if(std::includes(bio_columns.begin(),bio_columns.end(),required.begin(),required.end())&&path_column) {
            require_sqlite_columns(api,db,"data_dict",{"id","data"});
            SqliteStatement query(api,db,std::string("SELECT f.id,f.start_ts,f.end_ts,t.tid,d.data FROM bio_latency_sample f ")+ 
                "JOIN thread t ON t.itid=f.itid LEFT JOIN data_dict d ON d.id=f."+path_column+
                " WHERE f.end_ts>f.start_ts ORDER BY f.start_ts,f.id");
            std::uint64_t rows=0;
            while(query.next()) {
                check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer BIO row budget exceeded");
                const auto id=query.integer(0,"BIO row id");const auto raw_start=query.integer(1,"BIO start");
                const auto raw_end=query.integer(2,"BIO end");const auto tid=query.integer(3,"BIO tid");
                const auto path=query.text(4,"BIO path",std::size_t(max_record));
                if(id<0||raw_start<0||raw_end<=raw_start||tid<0)
                    throw std::runtime_error("official Trace Streamer BIO row is out of range");
                const auto start=perfsage::microsecond_ns(raw_start);
                const auto end=perfsage::microsecond_ns(raw_end);
                if(start==end)continue;
                const auto path_id=path.empty()?I(-1):store.intern_resource_path(path);
                store.bio_latency_events.push_back({start,end,tid,id,path_id,path_id<0?2:0});
                max_ref=std::max(max_ref,std::uint64_t(id));
            }
            bio_latency_imported=true;
        }
    }

    if(tables.count("perfsage_filemap")) {
        require_sqlite_columns(api,db,"perfsage_filemap",{"source_offset","ts","tid","cpu","dev","ino","folio_order"});
        SqliteStatement query(api,db,"SELECT source_offset,ts,tid,cpu,dev,ino,folio_order FROM perfsage_filemap ORDER BY ts,source_offset");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer filemap row budget exceeded");
            const auto source_offset=query.integer(0,"filemap source offset");const auto stamp=perfsage::microsecond_ns(query.integer(1,"filemap timestamp"));
            const auto tid=query.integer(2,"filemap tid");const auto cpu=query.is_null(3)?I(-1):query.integer(3,"filemap CPU");
            const auto dev=query.text(4,"filemap device",128);const auto ino_text=query.text(5,"filemap inode",128);
            const auto order=query.integer(6,"filemap folio order");
            std::uint64_t inode=0;const auto* begin=ino_text.data();const auto* end=begin+ino_text.size();
            int base=10;if(ino_text.size()>2&&ino_text[0]=='0'&&ino_text[1]=='x'){begin+=2;base=16;}
            const auto parsed=std::from_chars(begin,end,inode,base);
            if(source_offset<0||stamp<0||cpu< -1||order< -1||parsed.ec!=std::errc()||parsed.ptr!=end)
                throw std::runtime_error("official Trace Streamer filemap row is invalid or out of range");
            Value event=Object{{"timestamp_ns",stamp},{"issuer_tid",tid},{"source_line",source_offset},
                {"source_offset",source_offset},{"dev",dev},
                {"ino",inode<=std::uint64_t((std::numeric_limits<I>::max)())?Value(I(inode)):Value()},{"ino_text",ino_text},
                {"event","mm_filemap_add_to_page_cache"}};
            if(order>=0) {
                if(order>=63)throw std::runtime_error("official Trace Streamer folio order exceeds page-count range");
                event["folio_order"]=order;event["page_count"]=I(1)<<order;
            }
            store.append_event("filemap_events",std::move(event));
        }
    }

    struct BlockedState {I end,start,row_id;int kind;};
    std::map<std::pair<I,I>,std::vector<BlockedState>> blocked_exact;
    {
        SqliteStatement query(api,db,"SELECT id,ts,dur,tid,state FROM thread_state WHERE dur>0 AND state IN ('S','D','D-IO','D-NIO') ORDER BY tid,ts,id");
        std::uint64_t rows=0;
        while(query.next()) {
            check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer blocked-state row budget exceeded");
            const auto id=query.integer(0,"blocked-state row id");const auto raw_start=query.integer(1,"blocked-state timestamp");
            const auto duration=query.integer(2,"blocked-state duration");const auto tid=query.integer(3,"blocked-state tid");
            const auto label=query.text(4,"blocked-state label",128);
            if(id<0||raw_start<0||duration<=0||raw_start>(std::numeric_limits<I>::max)()-duration)
                throw std::runtime_error("official Trace Streamer blocked-state row is out of range");
            const auto start=perfsage::microsecond_ns(raw_start);
            const auto end=perfsage::microsecond_ns(raw_start+duration);
            const auto kind=label=="S"?3:label=="D-IO"?5:4;
            blocked_exact[{tid,raw_start+duration}].push_back({end,start,id,kind});
            max_ref=std::max(max_ref,std::uint64_t(id));
        }
    }
    if(tables.count("instant")) {
        require_sqlite_columns(api,db,"instant",{"ts","name","ref","wakeup_from","ref_type"});
        std::set<std::pair<I,I>> ambiguous_block_end;
        // The DB accessor contract yields unknown when more than one raw
        // blocked row could own the same endpoint.
        {
            SqliteStatement query(api,db,"SELECT ts,name,ref,wakeup_from,ref_type,rowid FROM instant WHERE name='sched_wakeup' AND ref_type='itid' ORDER BY ts,rowid");
            std::uint64_t rows=0;
            while(query.next()) {
                check_cancelled(control);if(++rows>max_events)throw ParseBudgetExceeded("official Trace Streamer instant row budget exceeded");
                const auto raw_stamp=query.integer(0,"instant timestamp");
                const auto stamp=perfsage::microsecond_ns(raw_stamp);const auto name=query.text(1,"instant name",128);
                const auto wakee_itid=query.is_null(2)?I(-1):query.integer(2,"instant wakee itid");
                const auto waker_itid=query.is_null(3)?I(-1):query.integer(3,"instant waker itid");
                const auto ref_type=query.text(4,"instant ref type",128);const auto row_id=query.integer(5,"instant row id");
                if(stamp<0||row_id<0)throw std::runtime_error("official Trace Streamer instant row is out of range");
                const auto wakee=itid_to_tid.find(wakee_itid),waker=itid_to_tid.find(waker_itid);
                if(wakee==itid_to_tid.end()||waker==itid_to_tid.end()||name!="sched_wakeup"||ref_type!="itid")continue;
                I wait_start=-1,wait_line=-1;int state=0;
                const auto candidates=blocked_exact.find({wakee->second,raw_stamp});
                if(candidates!=blocked_exact.end()) {
                    if(candidates->second.size()==1){wait_start=candidates->second[0].start;
                        wait_line=candidates->second[0].row_id;state=candidates->second[0].kind;}
                    else ambiguous_block_end.insert({wakee->second,stamp});
                }
                // Match TraceStreamerIndex.iter_wakes source_line semantics:
                // the blocked thread_state row when uniquely known, otherwise 0.
                store.wakes[wakee->second].push_back({stamp,waker->second,wakee->second,wait_start,wait_line,
                    wait_line>=0?wait_line:I(0),state,1,false});
            }
        }
        for(const auto& key:ambiguous_block_end)store.metadata["wake_association_ambiguities"].push(
            Object{{"wakee_tid",key.first},{"timestamp_ns",key.second},{"reason","multiple_blocked_intervals_end_at_wake"}});
    }

    // Add optional official process names, aggregate table row counts, and
    // explicit capability caveats without fabricating absent payloads.
    std::uint64_t fact_rows=0;
    auto add_fact_rows=[&](std::uint64_t count){
        if(count>std::numeric_limits<std::uint64_t>::max()-fact_rows)
            throw std::runtime_error("official Trace Streamer fact count overflow");
        fact_rows+=count;
    };
    add_fact_rows(call_rows);add_fact_rows(frame_timeline_rows);
    for(const auto& row:store.states)add_fact_rows(row.second.size());
    for(const auto& row:store.wakes)add_fact_rows(row.second.size());
    if(fact_rows>std::uint64_t((std::numeric_limits<I>::max)()))
        throw std::runtime_error("official Trace Streamer fact count exceeds signed 64-bit range");
    store.event_count=parsed_events;
    store.line_count=std::max<std::uint64_t>(max_ref,parsed_events);
    if(!store.event_count)store.event_count=1; // Builder::finish uses non-empty as its invariant.
    // Trace Streamer caller payloads are attached to the same thread_state row
    // through argset. Keep that exact identity instead of running the text
    // Builder's timestamp-nearest state resolver over these prelinked rows.
    builder.finish(names_by_tid,unique_processes,ambiguous_process_tids);
    // The shared text builder tie-breaks by value; the official SQLite
    // adapter's source order is (timestamp,rowid), which controls same-time
    // supply updates. Restore that deterministic DB order after finish().
    for(auto& family:store.timelines)for(auto& thread:family.second)
        std::stable_sort(thread.second.begin(),thread.second.end(),[](const auto& a,const auto& b){
            return std::make_pair(a.stamp,a.line())<std::make_pair(b.stamp,b.line());
        });
    store.event_count=parsed_events;
    store.first=first;store.last=last;
    store.metadata["source_format"]=perfetto?"perfetto_sqlite_export":"openharmony_sys_export";
    store.metadata["fact_capabilities"]["frame_timeline"]=!store.metadata.at("frame_timeline_import_error").null()?
        "invalid_optional_export_family":perfetto&&frame_timeline_rows?"imported_from_perfetto_sqlite":"unavailable";
    if(perfetto)store.metadata["fact_capabilities"]["non_thread_tracks"]="not_imported_as_synchronous_functions";
    store.metadata["source_ref_kind"]="sqlite_row_id";
    store.metadata["event_count_authority"]=parsed_events?"trace_streamer_stat_received":"unavailable";
    store.metadata["fact_row_count"]=std::int64_t(fact_rows);
    store.metadata["source_row_id_max"]=std::int64_t(max_ref);
    store.metadata["fact_capabilities"]["binder"]=binder_imported?"imported_from_callstack_arguments":
        "unavailable_from_export_schema";
    store.metadata["fact_capabilities"]["file_io"]=file_io_imported?"imported_from_file_system_samples":
        "unavailable_from_official_sample_schema";
    store.metadata["fact_capabilities"]["bio_latency"]=bio_latency_imported?"imported_from_bio_samples":
        "unavailable_from_official_sample_schema";
    store.metadata["nonquantitative_state_counts"]=std::move(state_counts);
    if(!(sqlite_file_stamp(database_path)==database_stamp)||!(sqlite_file_stamp(wal_path)==wal_stamp))
        throw std::runtime_error("Trace Streamer database changed while native facts were being imported");
    return std::make_shared<Store>(std::move(store));
}

} // namespace

std::shared_ptr<void> build_system_store(const perfsage::MappedInput* mapped,const Value& descriptor,
    const Value& policy,std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const perfsage::unit::ControlView& control,bool metadata_only,perfsage::unit::WindowSourceIndex* index=nullptr) {
    const auto build=metadata_only?perfsage_sys_metadata_build:
        policy.at("_summary_startup_catalogue").integer()?perfsage_sys_startup_catalogue_build:
        policy.at("_frame_catalogue_only").integer()?perfsage_sys_catalogue_build:perfsage_sys_facts_build;
    const char* const* names=nullptr;std::size_t name_count=0;const char* fields[6]{};
    std::vector<std::string> owned_names;
    const auto& adapter=descriptor.at("present_fence_adapter").null()?policy.at("present_fence_adapter"):descriptor.at("present_fence_adapter");
    std::array<std::string,6> field_names{{"display_id","layer_id","active_sequence","slot_index","refresh_hz","virtual_display"}};
    if(object(adapter)) {
        const auto* input_names=array(adapter.at("event_names"));
        if(input_names)for(const auto& name:*input_names) {
            const auto* value=string(name);if(!value||value->empty())throw std::runtime_error("invalid present fence adapter event name");
            owned_names.push_back(*value);
        }
        const char* keys[]={"display_field","layer_field","sequence_field","slot_field","refresh_hz_field","virtual_field"};
        for(std::size_t field=0;field<6;++field) {
            const auto value=text(adapter.at(keys[field]));if(!value.empty())field_names[field]=value;
        }
    }
    for(std::size_t field=0;field<field_names.size();++field)fields[field]=field_names[field].c_str();
    std::vector<const char*> name_ptrs;name_ptrs.reserve(owned_names.size());
    for(const auto& name:owned_names)name_ptrs.push_back(name.c_str());
    names=name_ptrs.empty()?nullptr:name_ptrs.data();name_count=name_ptrs.size();
    const bool assume_continuous=object(adapter)&&boolean_value(adapter.at("assume_continuous"));
    void* handle=nullptr;
    std::vector<std::int64_t> bounds;
    const Value selected=object(policy.at("_frame_fact_ranges"))?policy.at("_frame_fact_ranges").at(descriptor.at("source_id").text()):Value();
    if(const auto* ranges=array(selected))for(const auto& range:*ranges) {
        bounds.push_back(range.items().at(0).integer());bounds.push_back(range.items().at(1).integer());
    }
    const bool complete_summary=policy.at("_summary_shared_store").integer()==1;
    if(complete_summary)bounds={0,(std::numeric_limits<std::int64_t>::max)()};
    const bool window_decode=!selected.null()||complete_summary;
    const auto window_build=policy.at("_operation_preemption").integer()==1?
        perfsage_sys_operation_scheduler_build:perfsage_sys_window_facts_build;
    // A borrowed raw buffer also has an index owner. Mode 2 is catalogue-only
    // and must never replace full SYS decoding for non-window requests.
    const auto rc=index&&(window_decode||policy.at("_frame_catalogue_only").integer())?
        perfsage_sys_indexed_facts_build(mapped?mapped->data:nullptr,mapped?mapped->size:index->source_bytes,
        max_bytes,max_events,max_line,
        control.cancelled,names,name_count,fields,assume_continuous?1:0,&handle,
        !window_decode?2:policy.at("_operation_preemption").integer()==1?4:3,
        bounds.data(),bounds.size()/2,index->sys,mapped?nullptr:index):
        !mapped?perfsage_sys_block_facts_build(*index,max_bytes,max_events,max_line,
        control.cancelled,names,name_count,fields,assume_continuous?1:0,&handle):
        !metadata_only&&window_decode?window_build(
        mapped->data,mapped->size,max_bytes,max_events,max_line,control.cancelled,names,name_count,
        fields,assume_continuous?1:0,&handle,bounds.data(),bounds.size()/2):
        build(mapped->data,mapped->size,max_bytes,max_events,max_line,
        control.cancelled,names,name_count,fields,assume_continuous?1:0,&handle);
    if(rc!=0) {
        const char* error=perfsage_sys_facts_error();
        if(rc==3)throw ParseBudgetExceeded(error&&*error?error:"native HiTrace parser budget exceeded");
        if(!metadata_only&&error&&std::string(error)=="no supported text Trace events found")
            throw NoUsableEvents("Trace contains no usable events");
        throw std::runtime_error(error&&*error?error:"native HiTrace fact build failed");
    }
    if(!handle)throw std::runtime_error("native HiTrace fact builder returned no owner");
    return std::shared_ptr<void>(handle,perfsage_facts_free);
}


void supplement_export_metadata(Store& store,const Value& descriptor,const Value& asset,
    const Value& policy,std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const perfsage::unit::ControlView& control) {
    const auto& supplement=asset.at("source_supplement");if(supplement.null())return;
    if(!object(supplement)||text(supplement.at("source_id"))!=text(descriptor.at("source_id"))||
       supplement.at("sha256").json()!=descriptor.at("sha256").json())
        throw std::runtime_error("export metadata supplement has a different source identity");
    const auto path=text(supplement.at("path"));
    if(path.empty()||path.find('\0')!=std::string::npos||!system_trace(text(supplement.at("format")),path))
        throw std::runtime_error("export metadata supplement must be a prepared SYS asset");
    const auto file=perfsage::native_io_path(path);
    const auto size=std::filesystem::file_size(file);
    const auto modified=std::filesystem::last_write_time(file);
    perfsage::MappedInput mapped(path.c_str(),max_bytes);
    auto owner=build_system_store(&mapped,descriptor,policy,max_bytes,max_events,max_line,control,true);
    auto& raw=perfsage::facts::mutable_view(owner.get());
    store.decode_statistics=raw.decode_statistics;
    for(const auto* key:{"captured_cpu_policy_files","cpu_frequency_domains","cpu_frequency_metadata_status","cpu_capacity_cluster_order","sys_sections","lock_namespace_processes","lock_namespace_threads"})
        if(!raw.metadata.at(key).null())store.metadata[key]=raw.metadata.at(key);
    // A clean/unknown raw supplement cannot erase loss reported by the export.
    if(const auto* captured=std::get_if<Object>(&raw.metadata.at("cpu_capacity_topology").data)) {
        auto& topology=store.metadata["cpu_capacity_topology"];
        if(topology.null())topology=Object{};
        for(const auto& item:*captured) {
            auto& row=topology[item.first];
            if(row.null())row=item.second;
            else if(row.at("capacity").integer()!=item.second.at("capacity").integer())row["capacity"]=Value();
        }
    }
    if(!perfsage::facts::trace_integrity_complete(raw)) {
        for(const auto& issue:raw.metadata.at("trace_integrity").at("issues").items())
            perfsage::facts::note_trace_loss(store,issue.at("reason").text(),issue.at("count").integer(),issue.at("line").integer());
    } else if(store.metadata.at("trace_integrity").null())store.metadata["trace_integrity"]=raw.metadata.at("trace_integrity");
    if(mapped.size!=size||std::filesystem::file_size(file)!=size||std::filesystem::last_write_time(file)!=modified)
        throw std::runtime_error("raw SYS changed during export metadata supplementation");
    Object families;
    const std::pair<const char*,const char*> selected[]={
        {"thread_lifecycles","thread_lifecycles"},{"clock_sync_points","clock_sync_points"},
        {"interrupt_intervals","interrupt_payload"},{"cpu_idle_intervals","cpu_idle_intervals"},
        {"next_info","next_info"},{"scheduler_idle_intervals","scheduler_idle_intervals"},
        {"async_marker_endpoints","async_raw_endpoints"},{"instant_markers","instant_markers"},
        {"frame_context_points","frame_context_points"},
        {"operation_launch_outcomes","operation_launch_outcomes"},
        {"android_activity_callbacks","android_activity_callbacks"},
        {"block_requests","block_requests"},{"io_intervals","io_intervals"},{"filemap_events","filemap"},{"present_signals","present_signals"}};
    for(const auto& item:selected) {
        auto& value=raw.metadata[item.first];
        if(value.null())continue;
        if(std::string_view(item.first)=="next_info")store.next_info=std::move(raw.next_info);
        if(Store::compact_family(item.first))store.move_event_family_from(raw,item.first);
        else store.metadata[item.first]=std::move(value);
        store.metadata["fact_capabilities"][item.second]=raw.quality_count?
            "partial_raw_sys_metadata_scan":"imported_from_complete_raw_sys_metadata_scan";
        families[item.first]=Object{{"source_ref_kind",std::string(item.first)=="filemap_events"?"sys_byte_offset":"source_line"},
            {"source_id",descriptor.at("source_id")}};
    }
    // Timing anchors come from actual decoded events, never the SQLite row ID.
    if(!raw.metadata.at("scenario_markers").null())
        store.metadata["scenario_markers"]=std::move(raw.metadata["scenario_markers"]);
    store.metadata["first_observed_event_ns"]=raw.first;
    store.metadata["raw_metadata_supplement"]=Object{{"schema","native-export-metadata-supplement/1"},
        {"identity",supplement},{"source_ref_kind","source_line"},{"families",std::move(families)},
        {"status",raw.quality_count?"partial":"observed"},{"quality_count",static_cast<I>(raw.quality_count)},
        {"first_ns",raw.first},{"last_ns",raw.last},
        {"scanned_events",raw.metadata.at("supplement_scanned_events")}};
    if(raw.quality_count) {
        store.quality_count+=raw.quality_count;
        store.metadata["raw_metadata_quality"]=raw.metadata.at("quality");
    }
}

namespace perfsage::unit {

std::shared_ptr<const OpenTraceFile> SummaryFactCache::open_input(const std::string& path,const Value& asset) {
    std::lock_guard<std::mutex> guard(input_mutex_);
    const auto key=Value(Array{path,input_identity(asset)}).json();
    if(const auto found=raw_inputs_.find(key);found!=raw_inputs_.end())return found->second;
    auto opened=std::make_shared<OpenTraceFile>(path.c_str());
    // Large version jobs can contain thousands of files. Limit retained OS
    // handles independently of the memory used by a mapped query.
    constexpr std::size_t raw_handle_limit=64;
    if(raw_inputs_.size()==raw_handle_limit)raw_inputs_.erase(raw_inputs_.begin());
    raw_inputs_.emplace(key,opened);
    std::fprintf(stderr,"[native_summary_input] status=opened\n");
    return opened;
}

std::string SummaryFactCache::text_index(const std::string& path,const Value& asset,
        const MappedInput& mapped,const std::uint32_t* cancelled) {
    constexpr std::uintmax_t budget=4ULL*1024*1024*1024;
    const auto key=Value(Array{path,input_identity(asset)}).json();
    std::shared_ptr<TextIndex> index;
    {
        std::lock_guard<std::mutex> guard(input_mutex_);
        auto& slot=text_indexes_[key];
        if(!slot) {
            slot=std::make_shared<TextIndex>();
            slot->path=(std::filesystem::u8path(directory_)/
                ("text-"+std::to_string(text_indexes_.size()-1)+".psindex")).u8string();
        }
        index=slot;
    }
    // Coalesce duplicate requests for this input without serializing other files.
    std::lock_guard<std::mutex> index_guard(index->mutex);
    if(index->ready)return index->path;
    const auto output_path=native_io_path(index->path);
    std::uintmax_t reserved=0;
    const auto reserve=[&](std::uintmax_t bytes) {
        std::lock_guard<std::mutex> guard(input_mutex_);
        if(bytes>budget-index_bytes_)return false;
        index_bytes_+=bytes;
        reserved+=bytes;
        return true;
    };
    const auto discard=[&] {
        std::error_code ignored;
        std::filesystem::remove(output_path,ignored);
        std::lock_guard<std::mutex> guard(input_mutex_);
        index_bytes_-=reserved;
    };
    try {
        const auto start=std::chrono::steady_clock::now();
        std::ofstream output(output_path,std::ios::binary|std::ios::trunc);
        if(!output)throw std::runtime_error("cannot open summary ftrace index scratch file");
        const auto complete=write_summary_text_index(reinterpret_cast<const char*>(mapped.data),mapped.size,output,
            reserve,cancelled);
        output.close();
        if(!output)throw std::runtime_error("cannot finish summary ftrace index scratch file");
        if(!complete) {
            discard();
            index->path.clear();index->ready=true;
            return {};
        }
        index->ready=true;
        std::fprintf(stderr,"[native_summary_text_index] status=built bytes=%llu wall_ms=%.3f\n",
            static_cast<unsigned long long>(reserved),
            std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count());
        return index->path;
    } catch(const std::exception& error) {
        discard();
        check_cancelled(ControlView{cancelled});
        index->path.clear();index->ready=true;
        std::fprintf(stderr,"[native_summary_text_index] status=unavailable reason=%s\n",error.what());
        return {};
    }
}

std::shared_ptr<void> SummaryFactCache::lock_query(const std::string& key,const ControlView& control) {
    const auto started=std::chrono::steady_clock::now();
    std::timed_mutex* slot;
    {
        std::lock_guard<std::mutex> guard(store_mutex_);
        slot=&query_locks_[key];
    }
    auto lease=std::make_shared<std::unique_lock<std::timed_mutex>>(*slot,std::defer_lock);
    while(!lease->try_lock_for(std::chrono::milliseconds(50)))check_cancelled(control);
    check_cancelled(control);
    const auto wait=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
    if(wait>=1)std::fprintf(stderr,"[native_summary_fact_cache] status=query_wait wall_ms=%.3f\n",wait);
    return lease;
}

void SummaryFactCache::retain(const std::string& key,const SourceEntry& entry) {
    constexpr std::uintmax_t budget=512ULL*1024*1024;
    const auto bytes=entry.store->estimated_resident_bytes();
    // Release evicted Stores after unlocking the cache directory.
    std::vector<SourceEntry> evicted;
    std::lock_guard<std::mutex> guard(store_mutex_);
    auto& saved=entries_.at(key);
    resident_bytes_-=saved.resident_bytes;
    if(saved.resident.store)evicted.push_back(std::exchange(saved.resident,SourceEntry{}));
    saved.resident_bytes=0;
    if(bytes>budget)return;
    while(bytes>budget-resident_bytes_) {
        auto oldest=entries_.end();
        for(auto it=entries_.begin();it!=entries_.end();++it) {
            if(!it->second.resident_bytes||it->second.resident.owner.use_count()!=1)continue;
            if(oldest==entries_.end()||it->second.last_used<oldest->second.last_used)oldest=it;
        }
        if(oldest==entries_.end())return;
        resident_bytes_-=oldest->second.resident_bytes;
        evicted.push_back(std::exchange(oldest->second.resident,SourceEntry{}));
        oldest->second.resident_bytes=0;
    }
    saved.resident=entry;
    saved.resident.summary_query_lease.reset();
    saved.resident_bytes=bytes;
    saved.last_used=++access_;
    resident_bytes_+=bytes;
    std::fprintf(stderr,"[native_summary_fact_cache] status=resident source=%s bytes=%llu total_bytes=%llu\n",
        entry.descriptor.at("source_id").text().c_str(),static_cast<unsigned long long>(bytes),
        static_cast<unsigned long long>(resident_bytes_));
}

bool SummaryFactCache::restore(const std::string& key,SourceEntry& entry,const ControlView& control,bool resident) {
    std::string path;
    SourceEntry saved_entry;
    Value decode_statistics;
    {
        std::lock_guard<std::mutex> guard(store_mutex_);
        const auto saved=entries_.find(key);
        if(saved==entries_.end())return false;
        if(resident&&saved->second.resident.store) {
            entry=saved->second.resident;
            saved->second.last_used=++access_;
        } else {
            path=saved->second.path;
            if(path.empty())return false;
            saved_entry=saved->second.entry;
            decode_statistics=saved->second.decode_statistics;
        }
    }
    if(path.empty()) {
        std::fprintf(stderr,"[native_summary_fact_cache] status=hit source=%s storage=memory\n",
            entry.descriptor.at("source_id").text().c_str());
        return true;
    }
    const auto started=std::chrono::steady_clock::now();
    try {
        auto store=std::make_shared<Store>(Store::load(path,control.cancelled));
        store->decode_statistics=std::move(decode_statistics);
        entry=std::move(saved_entry);
        entry.store=store.get();
        entry.owner=std::move(store);
    } catch(const std::exception& error) {
        check_cancelled(control);
        std::fprintf(stderr,"[native_summary_fact_cache] status=read_failed reason=%s\n",error.what());
        std::error_code ignored;
        std::filesystem::remove(perfsage::native_io_path(path),ignored);
        {
            std::lock_guard<std::mutex> guard(store_mutex_);
            const auto saved=entries_.find(key);
            bytes_-=saved->second.bytes;
            resident_bytes_-=saved->second.resident_bytes;
            entries_.erase(saved);
        }
        return false;
    }
    const auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
    std::fprintf(stderr,"[native_summary_fact_cache] status=hit source=%s storage=disk wall_ms=%.3f\n",
        entry.descriptor.at("source_id").text().c_str(),elapsed);
    if(resident)retain(key,entry);
    return true;
}

void SummaryFactCache::save(const std::string& key,const SourceEntry& entry,const ControlView& control,bool resident) {
    constexpr std::uintmax_t budget=8ULL*1024*1024*1024;
    const bool catalogue=resident&&entry.store->decode_statistics.at("mode").text()=="frame_catalogue";
    std::string file;
    {
        std::lock_guard<std::mutex> guard(store_mutex_);
        if(!catalogue&&bytes_<budget)
            file=(std::filesystem::u8path(directory_)/("summary-"+std::to_string(next_++)+".psfacts")).u8string();
        if(resident)entries_.try_emplace(key);
    }
    if(resident)retain(key,entry);
    if(file.empty())return;
    const auto started=std::chrono::steady_clock::now();
    try {
        entry.store->save(file,control.cancelled);
        const auto bytes=std::filesystem::file_size(perfsage::native_io_path(file));
        bool accepted=false;
        {
            std::lock_guard<std::mutex> guard(store_mutex_);
            if(bytes<=budget-bytes_) {
                auto& saved=entries_[key];
                saved.entry=entry;
                saved.entry.owner.reset();
                saved.entry.store=nullptr;
                saved.entry.summary_query_lease.reset();
                saved.decode_statistics=entry.store->decode_statistics;
                saved.path=file;
                saved.bytes=bytes;
                bytes_+=bytes;
                accepted=true;
            }
        }
        if(!accepted) {
            std::filesystem::remove(perfsage::native_io_path(file));
            return;
        }
        const auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
        std::fprintf(stderr,"[native_summary_fact_cache] status=saved source=%s bytes=%llu wall_ms=%.3f\n",
            entry.descriptor.at("source_id").text().c_str(),static_cast<unsigned long long>(bytes),elapsed);
    } catch(const std::exception& error) {
        std::error_code ignored;
        std::filesystem::remove(perfsage::native_io_path(file),ignored);
        check_cancelled(control);
        std::fprintf(stderr,"[native_summary_fact_cache] status=write_failed reason=%s\n",error.what());
    }
}

// Runtime markers identify the application. Host facts distinguish a guest
// Android runtime from Android on an independently declared Android source.
void detect_application_platform(SourceEntry& entry,const std::string& format,const ControlView& control,
                                 bool comparison) {
    auto& descriptor=entry.descriptor;
    const auto declared=descriptor.at("platform").text();
    const auto trace_platform=descriptor.at("trace_platform").text();
    const auto trace_flavor=descriptor.at("trace_flavor").text();
    bool oh_host=format=="openharmony_sys"||format=="openharmony_sys_export"||
        descriptor.at("format").text()=="openharmony_sys_export"||
        declared=="harmony"||declared=="openharmony"||declared=="guest"||
        trace_platform=="harmony"||trace_platform=="donghu"||trace_flavor=="harmony_hitrace";
    const bool android_host=declared=="aosp"||declared=="android"||
        trace_platform=="android"||trace_flavor=="android_atrace";
    const bool by_frame=descriptor.at("auto_frame_groups").integer()!=0;
    const auto& names=entry.store->thread_names();
    const bool render_service=by_frame&&std::any_of(names.begin(),names.end(),
        [](const auto& thread){return render_service_name(&thread.second);});
    if(render_service)oh_host=true;
    bool harmony=false,android=false;
    static const std::regex aosp_frame(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+[0-9]+\b)",std::regex::icase);
    static const std::regex oh_callback(R"(^OnVsyncEvent\b)",std::regex::icase);
    for(const auto& thread:entry.store->function_threads()) {
        check_cancelled(control);
        const auto* pid=entry.store->process_id(thread.first);
        const auto* name=entry.store->thread_name(pid?*pid:thread.first);
        const bool renderer=by_frame&&render_service_name(name);
        const auto& receive_pattern=harmony_receive_frame(renderer);
        const bool application=pid&&name&&(renderer||(by_frame&&sceneboard_name(name))||
            (name->find('.')!=std::string::npos&&name->find("launcher")==std::string::npos&&
             name->find("shell_assistant")==std::string::npos&&name->find("sceneboard")==std::string::npos));
        std::size_t visited=0;
        for(const auto& fn:thread.second) {
            if((++visited&4095u)==0)check_cancelled(control);
            if(!fn.closed||fn.end()<=fn.start()||fn.asynchronous)continue;
            auto marker=perfsage::hitrace_name(fn.name());
            if(marker.substr(0,2)=="H:")marker.remove_prefix(2);
            if(!oh_host&&marker.rfind("RSMainThread::DoComposition",0)==0)oh_host=true;
            if(!application)continue;
            if(!android&&maybe_raw_aosp_frame(fn.name())&&std::regex_search(fn.name(),aosp_frame))android=true;
            if(!harmony&&((maybe_frame_marker(fn.name(),"onvsyncevent")&&std::regex_search(marker.begin(),marker.end(),oh_callback))||
                (maybe_frame_marker(fn.name(),"receivevsync")&&std::regex_search(marker.begin(),marker.end(),receive_pattern))))harmony=true;
            if(!android&&(marker=="bindApplication"||marker=="activityResume"))android=true;
            if(!harmony&&(marker.find("JsUIAbility::OnStart")!=std::string_view::npos||
                marker.find("JsUIAbility::OnForeground")!=std::string_view::npos))harmony=true;
            if(harmony)oh_host=true;
            if(android&&harmony)break;
        }
        if(android&&harmony)break;
    }
    // A guest also has doFrame and SurfaceFlinger. Never let an atrace
    // envelope override a recorded Harmony host or a conflicting declaration.
    const bool atrace=android&&!oh_host&&entry.store->metadata.at("atrace_preamble").integer();
    // Missing host markers alone never identify an Android application.
    const bool android_only=by_frame&&comparison&&
        android&&!oh_host&&!harmony&&!android_host&&!atrace;
    const auto android_environment=render_service||(oh_host&&!android_host)?"guest":
        (android_host||atrace||android_only)&&!oh_host?"aosp":"unknown";
    const std::string selected=harmony&&!android?"harmony":
        android&&!harmony&&std::string_view(android_environment)!="unknown"?android_environment:"all";
    descriptor["application_platform_detection"]=Object{
        {"selected",selected},{"harmony_observed",harmony},{"android_runtime_observed",android},
        {"android_application_environment",android_environment}};
    if(render_service)descriptor["application_platform_detection"]["host_evidence"]="render_service";
    else if(atrace)descriptor["application_platform_detection"]["host_evidence"]="atrace_preamble";
    else if(android_only)descriptor["application_platform_detection"]["host_evidence"]="android_runtime_without_harmony_host";
}

SourceSet load_sources(const Value& descriptors,const Value& input_assets,
    const Value& requested_policy,const ControlView& control) {
    const auto* rows=array(descriptors);
    if(!rows)throw std::runtime_error("source descriptors must be an array");
    const bool comparison=requested_policy.at("_unpaired_execution").integer()||std::any_of(rows->begin(),rows->end(),
        [](const auto& row){return row.at("side").text()=="baseline";});
    const auto* assets=array(input_assets);
    if(!assets)throw std::runtime_error("prepared input assets must be an array");
    if(!object(requested_policy))throw std::runtime_error("parser policy must be an object");
    const bool shared_available=control.summary_facts&&assets->size()==1&&
        assets->front().at("_summary_shared_store").integer()==1;
    const bool scoped=requested_policy.at("_summary_scoped_store").integer()==1;
    const bool shared=shared_available&&!scoped;
    const bool retain_catalogue=scoped&&requested_policy.at("_frame_catalogue_only").integer()==1;
    Value shared_policy;
    if(shared) {
        shared_policy=requested_policy;
        auto& fields=std::get<Object>(shared_policy.data);
        for(const auto* field:{"_frame_catalogue_only","_frame_fact_ranges","_frame_selected_windows","_summary_open_only"})
            fields.erase(field);
        fields["_operation_preemption"]=I(1);
        fields["_summary_shared_store"]=I(1);
    }
    const auto& parser_policy=shared?shared_policy:requested_policy;
    ProgressItems progress(control.execution_progress,"trace_loading","traces",rows->size());
    const auto max_bytes=std::uint64_t(parser_limit(parser_policy,"max_bytes","max_trace_bytes",256LL*1024*1024));
    const auto max_events=std::uint64_t(parser_limit(parser_policy,"max_events","max_events_per_trace",1000000));
    const auto max_record=std::uint64_t(parser_limit(parser_policy,"max_record_bytes","max_record_bytes",65536));
    // Parser policy is fixed for this pass. Only identical mapped SYS inputs,
    // fence adapters and exact window lists can share the completed store.
    std::mutex views_mutex;
    std::map<std::pair<std::string,std::string>,std::shared_ptr<const perfsage::MappedInput>> views;
    struct SharedSysFacts {
        std::once_flag built;
        std::shared_ptr<void> owner,index;
    };
    std::map<std::tuple<const perfsage::MappedInput*,std::string,std::string>,SharedSysFacts> sys_facts;
    auto load_one=[&](std::size_t index) -> SourceEntry {
        check_cancelled(control);
        SourceEntry entry;entry.descriptor=(*rows)[index];
        const auto* desc=object(entry.descriptor);
        if(!desc) {
            set_failure(entry,"failed","source descriptor must be an object");
            return entry;
        }
        // Application selection is independent of the file/container format.
        // Freeze it per source so discovery, radar and investigation agree.
        auto selected=parser_policy.at("frame_platform");
        const auto& by_side=parser_policy.at("frame_platform_by_side");
        if(!by_side.null())selected=by_side.at(entry.descriptor.at("side").text());
        if(!selected.null()) {
            const auto name=selected.text();
            if(name!="all"&&name!="aosp"&&name!="harmony"&&name!="guest"&&name!="auto")
                throw std::invalid_argument("invalid selected application platform");
            entry.descriptor["frame_platform"]=selected;
            entry.descriptor["analysis_platform"]=selected;
        }
        auto asset=asset_for(input_assets,index,entry.descriptor);
        const auto status=descriptor_status(entry.descriptor);
        if(status!="observed"&&status!="discovered") {
            Object families;
            for(const auto* family:{"scheduler","functions","async_markers","thread_lifecycle","clock_sync",
                "priorities","cpu_frequency","cpu_frequency_limits","wakeup","blocked_reasons","binder",
                "io_intervals","filemap","file_io","bio_latency","interrupts","cpu_idle","present_signals",
                "nonquantitative_states","block_requests"})
                families[family]=Object{{"status","not_attempted"},{"row_count",0},{"complete",false},
                    {"reason","source_not_admitted_by_frozen_descriptor"}};
            entry.diagnostics=Object{{"status",status},{"source_index",std::int64_t(index)},
                {"reason","source_not_admitted_by_frozen_descriptor"},
                {"fact_family_coverage",Object{{"schema","native-fact-family-coverage/1"},
                    {"families",Value(std::move(families))}}}};
            return entry;
        }
        if(!asset.value) {
            set_failure(entry,"failed","prepared input asset is missing for source_id");
            return entry;
        }
        const auto asset_status=text(asset.value->at("status"));
        if(!asset_status.empty()&&asset_status!="observed"&&asset_status!="discovered") {
            set_failure(entry,asset_status,text(asset.value->at("error")).empty()?
                "prepared input asset was not admitted":text(asset.value->at("error")));
            return entry;
        }
        const auto path=asset.path;
        const auto format=asset.format;
        if(path.find('\0')!=std::string::npos) {
            set_failure(entry,"failed","prepared input asset path contains NUL");
            return entry;
        }
        if(path.empty()||format.empty()) {
            set_failure(entry,"failed","prepared input asset must provide path and format");
            return entry;
        }
        std::string summary_key;
        std::shared_ptr<void> summary_query_lease;
        // A summary query leases one source and its lazy projections at a time.
        const bool retain_summary_store=shared&&rows->size()==1;
        if(shared_available) {
            const auto input=input_identity(*asset.value);
            const auto checksum=input.at("sha256").text();
            summary_key=Value(Array{"summary-shared-store/1",entry.descriptor.at("source_id"),
                entry.descriptor.at("side"),format,parser_identity(entry.descriptor,parser_policy,input),I(max_bytes),
                checksum.empty()?Value(Array{path,input}):Value(checksum)}).json();
            summary_query_lease=control.summary_facts->lock_query(summary_key,control);
            if(control.summary_facts->restore(summary_key,entry,control,scoped||retain_summary_store)) {
                entry.descriptor["path"]=(*rows)[index].at("path");
                if(scoped||retain_summary_store)entry.summary_query_lease=std::move(summary_query_lease);
                return entry;
            }
            if(scoped) {
                summary_query_lease.reset();
                summary_key.clear();
            }
        }
        if(!shared&&summary_key.empty()&&control.summary_facts&&!parser_policy.at("_summary_open_only").integer()&&
           !is_recovery_asset(asset)&&asset.value->at("cache_directory").null()&&
           (parser_policy.at("_native_execution").null()||asset.value->at("trace_streamer_identity").null())) {
            // Only settings consumed by this loader belong to the key.
            // Detector and analysis queries run against the restored Store.
            Object identity_policy{{"max_bytes",I(max_bytes)},{"max_events",I(max_events)},
                {"max_record_bytes",I(max_record)},{"workers",I(control.workers)}};
            for(const auto* field:{"present_fence_adapter","_frame_catalogue_only","_frame_fact_ranges",
                                  "_frame_selected_windows","_operation_preemption","_summary_startup_catalogue"})
                if(!parser_policy.at(field).null())identity_policy[field]=parser_policy.at(field);
            summary_key=Value(Array{entry.descriptor,*asset.value,Value(std::move(identity_policy)),I(index)}).json();
            summary_query_lease=control.summary_facts->lock_query(summary_key,control);
            if(control.summary_facts->restore(summary_key,entry,control,retain_catalogue)) {
                if(retain_catalogue)entry.summary_query_lease=std::move(summary_query_lease);
                return entry;
            }
        }
        struct LoadTiming {
            const ControlView& control;
            const Value& descriptor;
            bool windowed,local_copy;
            const char* label="native_source_load";
            std::chrono::steady_clock::time_point started=std::chrono::steady_clock::now();
            const bool diagnostics=performance_diagnostics_enabled();
            ThreadWorkSnapshot before=diagnostics?thread_work_snapshot():ThreadWorkSnapshot{};
            ~LoadTiming() {
                const auto wall=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
                char thread_work[128]={};
                if(diagnostics) {
                    const auto after=thread_work_snapshot();
                    std::snprintf(thread_work,sizeof(thread_work)," thread_cpu_ms=%.3f major_faults=%lld block_reads=%lld",
                        after.cpu_ms<0||before.cpu_ms<0?-1:after.cpu_ms-before.cpu_ms,
                        static_cast<long long>(after.major_faults<0||before.major_faults<0?-1:after.major_faults-before.major_faults),
                        static_cast<long long>(after.block_reads<0||before.block_reads<0?-1:after.block_reads-before.block_reads));
                }
                std::fprintf(stderr,"[%s] unit=%s source=%s workers=%llu windowed=%s local_copy=%s wall_ms=%.3f%s\n",
                    label,control.execution_progress?control.execution_progress->unit():"null",descriptor.at("source_id").text().c_str(),
                    static_cast<unsigned long long>(control.workers),windowed?"true":"false",local_copy?"true":"false",wall,thread_work);
                std::fflush(stderr);
            }
        };
        auto* window_index=control.window_indexes?&control.window_indexes->at(index):nullptr;
        try {
            LoadTiming load_timing{control,entry.descriptor,parser_policy.at("_frame_catalogue_only").integer()!=0||
                !parser_policy.at("_frame_fact_ranges").null(),!asset.value->at("local_copy_identity").null()};
            check_cancelled(control);
            std::uint64_t event_count=0,quality_count=0;
            Store* mutable_store=nullptr;
            const bool recovered=is_recovery_asset(asset);
            const auto complete_metadata=[&](Store& store,const std::string& actual_format) {
                store.metadata["source_format"]=actual_format;
                if(store.metadata.at("fact_family_coverage").null())
                    store.metadata["fact_family_coverage"]=fact_family_coverage(store,actual_format,recovered);
            };
            const auto expected_identity=recovered?asset.value->at("identity"):
                recovery_identity(entry.descriptor,parser_policy,*asset.value);
            if(recovered)validate_recovery_context(expected_identity,entry.descriptor,parser_policy);
            // Version plans may omit a checksum before acquisition. Bind
            // dependency queries to the acquired snapshot without rewriting
            // the immutable plan or confusing the downloaded asset's path
            // with the source identity. Recovery reuses this saved input bind.
            Object dependency_snapshot{{"source_id",entry.descriptor.at("source_id")}};
            auto checksum=entry.descriptor.at("sha256");
            if(checksum.null()||checksum.text().empty())checksum=expected_identity.at("input").at("sha256");
            if(!checksum.null())dependency_snapshot["sha256"]=checksum;
            for(const auto* key:{"side","plan_identity","acquisition_identity","file_identity"})
                if(!entry.descriptor.at(key).null())dependency_snapshot[key]=entry.descriptor.at(key);
            entry.descriptor["dependency_source_snapshot"]=std::move(dependency_snapshot);
            const auto& execution=parser_policy.at("_native_execution");
            if(object(execution)) {
                const auto& preparation=execution.at("preparation_identity");
                const auto& input=expected_identity.at("input");
                if(object(preparation)&&!input.at("trace_streamer_identity").null()&&
                   preparation.at("trace_streamer_identity").json()!=input.at("trace_streamer_identity").json())
                    throw std::runtime_error("Trace Streamer preparation identity changed; create a new analysis");
            }
            std::shared_ptr<Store> published;
            if(control.summary_facts&&!load_timing.windowed&&
               ((!parser_policy.at("_operation_preemption").integer()&&(text_trace(format,path)||system_trace(format,path)))||
                (shared&&trace_streamer_db(format,path))))
                published=load_summary_full_facts(path,asset,expected_identity,max_bytes,control);
            if(published) {
                event_count=published->event_count;quality_count=published->quality_count;
                mutable_store=published.get();entry.store=mutable_store;entry.owner=std::move(published);
                summary_key.clear();
                load_timing.label="native_summary_preanalysis_facts";
            } else if(fact_store(format,path)) {
                auto owned=std::make_shared<Store>(Store::load(path,control.cancelled));
                validate_recovery_asset(asset,*owned,expected_identity);
                event_count=owned->event_count;quality_count=owned->quality_count;
                mutable_store=owned.get();entry.store=mutable_store;entry.owner=owned;
            } else if(system_trace(format,path)||text_trace(format,path)) {
                if(shared)load_timing.label="native_summary_shared_store_build";
                if(scoped)load_timing.label=!parser_policy.at("_frame_catalogue_only").integer()?
                    "native_summary_profile_windows":parser_policy.at("_summary_scoped_profile").integer()?
                    "native_summary_profile_catalogue":"native_summary_behavior_catalogue";
                const bool block_input=window_index&&window_index->source_bytes;
                if(window_index&&!window_index->raw&&!block_input)window_index->text.clear();
                auto mapped=block_input?nullptr:window_index&&window_index->raw?window_index->raw:
                    std::make_shared<const perfsage::MappedInput>(control.summary_facts?
                    control.summary_facts->open_input(path,*asset.value):
                    std::make_shared<perfsage::OpenTraceFile>(path.c_str()),max_bytes);
                SharedSysFacts* common=nullptr;
                if(window_index&&!control.summary_facts&&!block_input) {
                    const auto checksum=asset.value->at("sha256").text();
                    if(!checksum.empty()) {
                        const auto& ranges=parser_policy.at("_frame_fact_ranges");
                        const auto windows=object(ranges)?ranges.at(entry.descriptor.at("source_id").text()).json():std::string{};
                        std::lock_guard<std::mutex> guard(views_mutex);
                        if(!window_index->raw)
                            mapped=views.try_emplace(std::make_pair(path,checksum),mapped).first->second;
                        if(system_trace(format,path)&&(parser_policy.at("_frame_catalogue_only").integer()||object(ranges)))
                            common=&sys_facts[{mapped.get(),entry.descriptor.at("present_fence_adapter").json(),windows}];
                    }
                }
                if(common) {
                    std::call_once(common->built,[&] {
                        common->owner=build_system_store(mapped.get(),entry.descriptor,parser_policy,max_bytes,max_events,max_record,control,false,window_index);
                        auto& store=perfsage::facts::mutable_view(common->owner.get());
                        auto source_format=store.metadata.at("source_format").text();
                        complete_metadata(store,source_format.empty()?"openharmony_sys":source_format);
                        common->index=window_index->sys;
                    });
                    window_index->sys=common->index;
                    entry.owner=common->owner;
                    entry.store=&perfsage::facts::view(entry.owner.get());
                } else if(system_trace(format,path)) {
                    entry.owner=build_system_store(mapped.get(),entry.descriptor,parser_policy,max_bytes,max_events,max_record,control,false,window_index);
                    mutable_store=&perfsage::facts::mutable_view(entry.owner.get());
                } else {
                    Value text_policy=parser_policy;
                    if(object(parser_policy.at("_frame_fact_ranges")))
                        text_policy["_frame_selected_windows"]=parser_policy.at("_frame_fact_ranges").at(entry.descriptor.at("source_id").text());
                    std::unique_ptr<SummaryTextCursor> indexed;
                    if(control.summary_facts&&!shared&&!scoped&&!window_index) {
                        const auto raw_index=control.summary_facts->text_index(path,*asset.value,*mapped,control.cancelled);
                        if(!raw_index.empty())indexed=std::make_unique<SummaryTextCursor>(raw_index);
                    }
                    auto owned=indexed?build_text_facts<true>(mapped.get(),max_bytes,max_events,max_record,text_policy,control,indexed.get()):
                        build_text_facts<false>(mapped.get(),max_bytes,max_events,max_record,text_policy,control,nullptr,window_index);
                    mutable_store=owned.get();entry.owner=std::move(owned);
                }
                // A full SYS decode destroys its Reader before returning the
                // Store. Only the indexed two-pass path retains raw page views.
                if(window_index&&window_index->release_source&&!common&&!window_index->sys&&
                   !parser_policy.at("_frame_catalogue_only").integer()) {
                    mapped.reset();
                    window_index->raw.reset();
                    window_index->release_source(index);
                } else if(window_index)window_index->raw=mapped;
                if(!common)entry.store=mutable_store;
                event_count=entry.store->event_count;quality_count=entry.store->quality_count;
            } else if(trace_streamer_db(format,path)) {
                auto owned=build_trace_streamer_facts(path,max_bytes,max_events,max_record,control);
                supplement_export_metadata(*owned,entry.descriptor,*asset.value,parser_policy,max_bytes,max_events,max_record,control);
                event_count=owned->event_count;quality_count=owned->quality_count;
                mutable_store=owned.get();entry.store=mutable_store;entry.owner=std::move(owned);
            } else {
                const auto ext=extension(path);
                const std::string reason="unsupported source format; provide a declared native fact store or prepared SYS/text/Trace Streamer database asset";
                set_failure(entry,"unsupported",reason);
                return entry;
            }
            if(!entry.store)throw std::runtime_error("source builder completed without a Store");
            auto actual_format=entry.store->metadata.at("source_format").text();
            if(actual_format.empty())actual_format=system_trace(format,path)?"openharmony_sys":
                text_trace(format,path)?"text_ftrace":"native_facts";
            if(mutable_store)complete_metadata(*mutable_store,actual_format);
            entry.descriptor["status"]="observed";
            entry.descriptor["error"]=Value();
            // Public source provenance describes the original input, not the
            // extracted/converted asset consumed by the fact builder.
            if(entry.descriptor.at("format").null())entry.descriptor["format"]=actual_format;
            entry.descriptor["fact_format"]=actual_format;
            if(selected.text()=="auto") {
                if(parser_policy.at("_auto_frame_groups").integer())entry.descriptor["auto_frame_groups"]=std::int64_t(1);
                const auto& detections=parser_policy.at("_frame_application_platforms");
                const auto& catalogue_detection=object(detections)?
                    detections.at(entry.descriptor.at("source_id").text()):Value();
                if(catalogue_detection.null())detect_application_platform(entry,actual_format,control,comparison);
                else entry.descriptor["application_platform_detection"]=catalogue_detection;
                const auto resolved=entry.descriptor.at("application_platform_detection").at("selected").text();
                entry.descriptor["frame_platform"]=resolved;
                entry.descriptor["analysis_platform"]=resolved;
            }
            // Application-frame markers never identify the host scheduler domain.
            auto priority_platform=entry.descriptor.at("analysis_platform").text();
            // Mixed Harmony and guest frames keep the "all" filter but share the Harmony scheduler.
            if(selected.text()=="auto"&&priority_platform=="all"&&
               entry.descriptor.at("application_platform_detection").at("android_application_environment").text()=="guest")
                priority_platform="guest";
            if(priority_platform.empty()||priority_platform=="all")priority_platform=entry.descriptor.at("platform").text();
            const auto semantics=perfsage::analysis::resolve_priority_semantics(
                entry.descriptor.at("priority_semantics").text(),actual_format,priority_platform);
            entry.descriptor["priority_semantics"]=perfsage::analysis::priority_semantics_name(semantics.direction);
            entry.descriptor["priority_semantics_provenance"]=Object{
                {"authority",semantics.authority},{"source_format",actual_format},
                {"analysis_platform",priority_platform},{"platform_conflict",semantics.platform_conflict}};
            if(!asset.value->at("conversion").null())entry.descriptor["conversion"]=asset.value->at("conversion");
            for(const auto* field:{"archive_member","adapter_caveats","trace_streamer_identity"})
                if(!asset.value->at(field).null())entry.descriptor[field]=asset.value->at(field);
            auto alignment=perfsage::unit::source_clock_alignment(entry.descriptor,*entry.store);
            const auto& frozen_alignment=entry.descriptor.at("clock_alignment");
            // Existing callers may supply an explicitly frozen clock map. It
            // remains usable when the source has no native wall-clock anchor;
            // it must never mask conflicting/malformed native sync evidence.
            if(text(alignment.at("status"))=="wall_clock_anchor_missing"&&object(frozen_alignment)&&
               text(frozen_alignment.at("status"))=="aligned"&&integer(frozen_alignment.at("offset_ns"))&&
               integer(frozen_alignment.at("uncertainty_ns"))&&frozen_alignment.at("uncertainty_ns").integer()>=0)
                alignment=frozen_alignment;
            entry.descriptor["clock_alignment"]=std::move(alignment);
            std::string recovery_error;
            if(recovered)entry.recovery_asset=*asset.value;
            else if(mutable_store&&!asset.value->at("cache_directory").null()&&
                    !parser_policy.at("_frame_catalogue_only").integer()&&parser_policy.at("_frame_fact_ranges").null()) {
                try {
                    recovery_error=persist_recovery(*mutable_store,entry.descriptor,*asset.value,
                        expected_identity,control,entry.recovery_asset);
                } catch(const std::exception& error) {
                    if(cancelled(control))throw;
                    recovery_error=error.what();
                }
            }
            const auto* recovery_fields=object(entry.recovery_asset);
            const bool has_recovery_asset=recovery_fields&&!recovery_fields->empty();
            entry.diagnostics=Object{{"status",quality_count||!recovery_error.empty()||!perfsage::facts::trace_integrity_complete(*entry.store)?"partial":"observed"},
                {"source_index",std::int64_t(index)},{"format",actual_format},
                {"event_count",std::int64_t(event_count)},{"quality_count",std::int64_t(quality_count)},
                {"recovery_status",!has_recovery_asset?
                    (recovery_error.empty()?"unavailable":"failed"):"saved"}};
            entry.diagnostics["fact_family_coverage"]=entry.store->metadata.at("fact_family_coverage");
            entry.diagnostics["trace_integrity"]=entry.store->metadata.at("trace_integrity");
            entry.diagnostics["cpu_frequency_metadata_status"]=entry.store->metadata.at("cpu_frequency_metadata_status");
            entry.diagnostics["clock_alignment"]=entry.descriptor.at("clock_alignment");
            entry.diagnostics["event_decoding"]=entry.store->decode_statistics.at("status").null()?
                Value(Object{{"status","not_recorded"}}):entry.store->decode_statistics;
            if(scoped) {
                const auto& stats=entry.store->decode_statistics;
                std::fprintf(stderr,"[native_summary_scoped_decode] source=%s mode=%s records_scanned=%lld payload_attempts=%lld skipped_outside_windows=%lld\n",
                    entry.descriptor.at("source_id").text().c_str(),stats.at("mode").text().c_str(),
                    static_cast<long long>(stats.at("records_scanned").integer(-1)),
                    static_cast<long long>(stats.at("payload_attempts").integer(-1)),
                    static_cast<long long>(stats.at("skipped_outside_windows").integer(-1)));
            }
            if(!entry.store->metadata.at("callstack_parent_diagnostics").null())
                entry.diagnostics["callstack_parent_diagnostics"]=entry.store->metadata.at("callstack_parent_diagnostics");
            if(!recovery_error.empty())entry.diagnostics["recovery_error"]=recovery_error;
            if(recovered)entry.diagnostics["recovery_status"]="reused";
        } catch(const perfsage::InputSizeLimitExceeded& error) {
            if(cancelled(control))throw;
            set_failure(entry,"budget_exhausted",error.what());
            entry.descriptor["error_code"]="parse_budget_exhausted";
        } catch(const perfsage::EmptyInputError& error) {
            if(cancelled(control))throw;
            set_failure(entry,"unsupported",error.what());
            entry.descriptor["skipped_invalid"]=true;
            entry.descriptor["error_code"]="invalid_trace";
        } catch(const SqliteUnavailable& error) {
            if(cancelled(control))throw;
            set_failure(entry,"unsupported",error.what());
        } catch(const std::exception& error) {
            if(cancelled(control))throw;
            set_failure(entry,"failed",error.what());
        }
        if(!summary_key.empty()&&entry.store) {
            control.summary_facts->save(summary_key,entry,control,retain_summary_store||retain_catalogue);
            if(retain_summary_store||retain_catalogue)entry.summary_query_lease=std::move(summary_query_lease);
        }
        return entry;
    };
    SourceSet result;result.entries.reserve(rows->size());
    // One lease is shared by this unit, never multiplied by a nested pool.
    // Parser concurrency follows the unit lease. Path/byte admission still
    // bounds temporary loads; completed facts remain resident until return.
    constexpr std::uintmax_t source_window_bytes=1024ULL*1024*1024;
    const bool windowed=parser_policy.at("_frame_catalogue_only").integer()!=0||
                        !parser_policy.at("_frame_fact_ranges").null();
    const auto workers=std::max(std::size_t(1),std::min(control.workers,rows->size()));
    struct Resources {std::string read,write;std::uintmax_t bytes=0;bool independent=false;};
    auto normalized_path=[](const std::string& path) {
        if(path.empty()||path.find('\0')!=std::string::npos)return std::string();
        std::error_code error;
        auto absolute=std::filesystem::weakly_canonical(perfsage::native_io_path(path),error);
        if(error)return std::string();
        auto name=absolute.u8string();
#if defined(_WIN32)
        std::transform(name.begin(),name.end(),name.begin(),[](unsigned char c){return char(std::tolower(c));});
#endif
        return name;
    };
    auto resources=[&](std::size_t index) {
        Resources resource;
        const auto& descriptor=(*rows)[index];
        if(!object(descriptor))return resource;
        auto selected=parser_policy.at("frame_platform");
        if(!parser_policy.at("frame_platform_by_side").null())
            selected=parser_policy.at("frame_platform_by_side").at(descriptor.at("side").text());
        if(!selected.null()&&selected.text()!="all"&&selected.text()!="aosp"&&
           selected.text()!="harmony"&&selected.text()!="guest"&&selected.text()!="auto")return resource;
        // Do not move whole-unit validation errors ahead of earlier sources.
        Asset asset;
        try {asset=asset_for(input_assets,index,descriptor);} catch(const std::exception&) {return resource;}
        if(!asset.value)return resource;
        // SQLite export ownership/runtime mode is outside this parser change.
        if(!fact_store(asset.format,asset.path)&&!system_trace(asset.format,asset.path)&&
           !text_trace(asset.format,asset.path))return resource;
        if(control.window_indexes&&(control.window_indexes->at(index).raw||control.window_indexes->at(index).source_bytes)) {
            // Both passes are read-only here and already own the source view.
            resource.read=asset.path;resource.independent=true;
            return resource;
        }
        resource.read=normalized_path(asset.path);
        if(resource.read.empty())return resource;
        std::error_code error;
        const auto input_bytes=std::filesystem::file_size(perfsage::native_io_path(asset.path),error);
        if(error)return resource;
        resource.bytes=parallel_source_weight(input_bytes,windowed);
        std::fprintf(stderr,"[native_source_admission] unit=%s source=%s workers=%llu windowed=%s input_bytes=%llu parser_weight_bytes=%llu parser_limit_bytes=%llu oversized_serial=%s\n",
            control.execution_progress?control.execution_progress->unit():"null",descriptor.at("source_id").text().c_str(),
            static_cast<unsigned long long>(workers),windowed?"true":"false",static_cast<unsigned long long>(input_bytes),
            static_cast<unsigned long long>(resource.bytes),static_cast<unsigned long long>(source_window_bytes),
            resource.bytes>source_window_bytes?"true":"false");
        std::fflush(stderr);
        if(resource.bytes>source_window_bytes)return resource;
        if(!is_recovery_asset(asset)) {
            const auto directory=text(asset.value->at("cache_directory"));
            if(!directory.empty()) {
                if(directory.find('\0')!=std::string::npos)return resource;
                resource.write=normalized_path((std::filesystem::u8path(directory)/"facts.psfacts").u8string());
                if(resource.write.empty())return resource;
            }
        }
        resource.independent=true;return resource;
    };
    const auto append_source=[&](std::size_t index,SourceEntry source) {
        if(result.residency&&source.store&&!source.recovery_asset.at("path").text().empty()) {
            // Existing immutable recovery assets are the sole backing. Do
            // not serialize the Trace again or change its cache identity.
            const auto saved=source.recovery_asset;
            const auto identity=saved.at("identity");
            const auto* stop=control.cancelled;
            auto shell=std::make_shared<Store>(std::move(*const_cast<Store*>(source.store)));
            source.owner=shell;source.store=shell.get();
            source.residency_index=index;
            result.residency->add(index,shell,[saved,identity,stop]() {
                const auto path=saved.at("path").text();
                auto reopened=Store::load(path,stop);
                validate_recovery_asset(Asset{path,saved.at("format").text(),&saved},reopened,identity);
                return reopened;
            });
        }
        result.entries.push_back(std::move(source));
        progress.advance(result.entries.size());
    };
    load_source_lanes(rows->size(),workers,source_window_bytes,resources,load_one,
                      append_source,[&]{check_cancelled(control);});
    check_cancelled(control);
    return result;
}

} // namespace perfsage::unit
