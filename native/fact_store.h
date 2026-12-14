#pragma once
#include <cstdint>
#include <map>
#define BOOST_CONTAINER_NO_LIB
#include <boost/container/map.hpp>
#include <string>
#include <string_view>
#include <vector>
#include <variant>
#include <stdexcept>
#include <array>
#include <set>
#include <utility>

namespace perfsage::facts {
// Resource state survives business-window clipping; queries still integrate
// only their requested ranges. The full compact timeline preserves references.
bool source_resource_event(std::string_view) noexcept;
// Opaque boundary identities may contain device/inode integers wider than I64.
// Keep decimal integer spelling exact; never use floating point for identities.
struct IdentityInteger {std::string decimal;};
// Evidence attributes only. Hot scheduler/function columns remain typed.
struct Value {
    using Array=std::vector<Value>;
    using Object=boost::container::map<std::string,Value>;
    std::variant<std::monostate,bool,std::int64_t,std::string,Array,Object,double,IdentityInteger> data;
    Value()=default;
    Value(bool v):data(v){}
    Value(int v):data(std::int64_t(v)){}
    Value(std::int64_t v):data(v){}
    Value(double v):data(v){}
    Value(IdentityInteger v):data(std::move(v)){}
    Value(const char* v):data(std::string(v)){}
    Value(std::string v):data(std::move(v)){}
    Value(Array v):data(std::move(v)){}
    Value(Object v):data(std::move(v)){}
    static Value object(){return Object{};}
    static Value array(){return Array{};}
    Value& operator[](const std::string& key){return std::get<Object>(data)[key];}
    const Value& at(const std::string& key) const {
        const auto& o=std::get<Object>(data);const auto i=o.find(key);
        static const Value missing;return i==o.end()?missing:i->second;
    }
    std::int64_t integer(std::int64_t fallback=0) const {
        if(std::holds_alternative<IdentityInteger>(data))throw std::out_of_range("identity integer cannot be used as int64 measurement");
        const auto* v=std::get_if<std::int64_t>(&data);return v?*v:fallback;
    }
    std::string text() const {const auto* v=std::get_if<std::string>(&data);return v?*v:std::string();}
    bool null() const {return std::holds_alternative<std::monostate>(data);}
    Array& items(){return std::get<Array>(data);}
    const Array& items()const{return std::get<Array>(data);}
    void push(Value v){items().push_back(std::move(v));}
    std::string json()const;
};
using Object=Value::Object;
using Array=Value::Array;
using Fields=std::map<std::string,std::string>;

// Evidence rows share field schemas and string dictionaries in memory.
// Nested values retain their exact Value in the existing fallback pool.
// and on disk. Expansion happens only at explicit projection boundaries.
class CompactRows {
    friend struct FactWireWriter;
    friend struct FactWireReader;
    friend class Store;
    struct Cell {std::uint64_t bits=0;std::uint8_t type=0;};
    struct Row {std::size_t offset;std::uint32_t schema;};
    std::vector<std::uint64_t> cells_;
    std::vector<std::uint8_t> types_;
    std::vector<Row> rows_;
    std::vector<std::vector<std::string>> schemas_;
    std::map<std::vector<std::string>,std::uint32_t> schema_ids_;
    std::vector<std::string> strings_;
    std::map<std::string,std::size_t> string_ids_;
    std::vector<Value> fallback_;
    Value field_row(const Row&,const std::string&)const;
public:
    void append(Value);
    void replace_last(Value);
    void sort(const std::string&);
    std::size_t size()const noexcept{return rows_.size();}
    Value field(std::size_t,const std::string&)const;
    Value project(std::size_t)const;
    void validate()const;
};
struct MetadataRow {
    const CompactRows* compact=nullptr;
    const Value* value=nullptr;
    std::size_t index=0;
    Value at(const std::string& key)const{return compact?compact->field(index,key):value->at(key);}
    Value project()const{return compact?compact->project(index):*value;}
};
class MetadataRows {
    const CompactRows* compact_=nullptr;
    const Array* values_=nullptr;
public:
    explicit MetadataRows(const CompactRows* v):compact_(v){}
    explicit MetadataRows(const Array* v):values_(v){}
    std::size_t size()const noexcept{return compact_?compact_->size():values_?values_->size():0;}
    bool empty()const noexcept{return size()==0;}
    MetadataRow operator[](std::size_t i)const{return {compact_,values_?&(*values_)[i]:nullptr,i};}
    struct Iterator {
        const MetadataRows* rows;std::size_t index;
        MetadataRow operator*()const{return (*rows)[index];}
        Iterator& operator++(){++index;return *this;}
        bool operator!=(const Iterator& other)const{return index!=other.index;}
    };
    Iterator begin()const{return {this,0};}
    Iterator end()const{return {this,size()};}
};
struct Event {
    std::int64_t stamp,tid,cpu,line;
    std::string kind,name,body;
    Fields fields;
};
struct State {std::int64_t start,end,line,end_line,cpu;int kind;};
struct Function {
    std::int64_t start=0,end=0,line=0,end_line=0,tid=0,finish=-1,pid=0,parent=-1;
    std::string name,cookie;
    bool asynchronous=false,closed=false;
};
struct Active {std::int64_t start,line,cpu;int state;};
struct Wake {
    std::int64_t stamp,waker,wakee,wait_start,wait_line,line;
    int state,kind;bool io=false;
};
struct Point {std::int64_t stamp,a,b,line;int kind;};
struct FileIoEvent {
    std::int64_t start,end,tid,process_id,line,fd,operation,path_id,path_source_line;
    bool succeeded=false;
    int path_resolution=2; // 0 direct, 1 resolved through the descriptor history, 2 unknown.
};
struct BioLatencyEvent {
    std::int64_t start,end,tid,line,path_id;
    int path_resolution=2; // 0 direct, 2 unknown; BIO samples have no fd history link.
};
class Store {
    friend struct FactWireWriter;
    friend struct FactWireReader;
    std::map<std::string,CompactRows> compact_metadata_;
    mutable std::map<std::string,Value> projected_metadata_;
public:
    std::map<std::int64_t,std::vector<State>> states;
    std::map<std::int64_t,std::vector<Function>> functions;
    std::map<std::int64_t,std::vector<Wake>> wakes;
    std::map<std::string,std::map<std::int64_t,std::vector<Point>>> timelines;
    // Large official export samples use typed rows and a shared UTF-8 path
    // dictionary; they are not expanded into per-event JSON objects.
    std::vector<std::string> resource_paths;
    std::map<std::string,std::int64_t> resource_path_ids;
    std::vector<FileIoEvent> file_io_events;
    std::vector<BioLatencyEvent> bio_latency_events;
    Value metadata=Value::object();
    // Per-build diagnostic only. Not a fact and never changes the durable
    // format/cache identity. Reopened stores leave it explicitly unmeasured.
    Value decode_statistics=Value::object();
    std::map<std::int64_t,std::string> names;
    std::map<std::int64_t,std::int64_t> processes;
    std::uint64_t event_count=0,line_count=0,quality_count=0,open_markers=0;
    std::int64_t first=-1,last=0;
    // Read-only native accessors avoid copying or projecting large fact sets.
    // References/pointers remain valid while the owning Store/handle lives.
    const std::vector<State>& state_rows(std::int64_t tid) const noexcept;
    const std::vector<Function>& function_rows(std::int64_t tid) const noexcept;
    const std::vector<Wake>& wake_rows(std::int64_t tid) const noexcept;
    const std::vector<Point>& point_rows(const std::string& family,std::int64_t tid) const noexcept;
    const std::map<std::int64_t,std::vector<State>>& state_threads() const noexcept;
    const std::map<std::int64_t,std::vector<Function>>& function_threads() const noexcept;
    const std::map<std::int64_t,std::vector<Wake>>& wake_threads() const noexcept;
    const std::map<std::string,std::map<std::int64_t,std::vector<Point>>>& point_families() const noexcept;
    const std::vector<FileIoEvent>& file_io_rows() const noexcept;
    const std::vector<BioLatencyEvent>& bio_latency_rows() const noexcept;
    std::int64_t intern_resource_path(const std::string&);
    const std::string* resource_path(std::int64_t) const noexcept;
    const std::string* thread_name(std::int64_t tid) const noexcept;
    const std::int64_t* process_id(std::int64_t tid) const noexcept;
    const std::map<std::int64_t,std::string>& thread_names() const noexcept;
    const std::map<std::int64_t,std::int64_t>& process_ids() const noexcept;
    const Value* metadata_family(const std::string& family) const;
    static bool compact_family(const std::string&) noexcept;
    bool compact_events(const std::string& family)const noexcept{return compact_metadata_.count(family)!=0;}
    void validate_events()const;
    MetadataRows event_rows(const std::string&)const;
    void append_event(const std::string&,Value);
    void replace_last_event(const std::string&,Value);
    void sort_events(const std::string&,const std::string&);
    void move_event_family_from(Store&,const std::string&);
    void compact_event_family(const std::string&);
    void clear_event_family(const std::string&);
    Value project(const std::vector<std::pair<std::int64_t,std::int64_t>>&) const;
    void save(const std::string&,const std::uint32_t* cancelled=nullptr)const;
    static Store load(const std::string&,const std::uint32_t* cancelled=nullptr);
    std::uintmax_t estimated_resident_bytes()const;
};
bool valid_utf8(const std::string&) noexcept;
std::string replace_invalid_utf8(const std::string&);
void* own(Store&&);
const Store& view(const void*);
Store& mutable_view(void*);
class Builder {
public:
    Store store;
    std::vector<std::string> present_names;
    std::array<std::string,6> present_fields{{"display_id","layer_id","active_sequence","slot_index","refresh_hz","virtual_display"}};
    bool present_continuous=false;
    // Text ftrace line headers carry a container/tool-side thread name that can
    // disagree with the kernel scheduler comm for the same TID (for example a
    // compatibility-layer media thread). When set, a comm observed in
    // sched_switch/sched_wakeup wins over later header names for that TID; the
    // header name remains the fallback for threads with no scheduling comm.
    bool scheduler_comm_priority=false;
    // Invocation-local acquisition policy. Empty windows keep the full parser
    // contract; selected mode preserves carry-in scheduler state/marker stacks.
    bool catalogue_only=false,selected_windows=false;
    // Validate all input payloads for startup coverage, without storing the
    // scheduler timelines that frame/resource investigation requires.
    bool startup_catalogue=false;
    bool scheduler_constraints_only=false;
    bool operation_preemption=false;
    std::vector<std::pair<std::int64_t,std::int64_t>> windows;
    bool retains(std::int64_t start,std::int64_t end)const noexcept;
    Builder();
    void consume(Event&&);
    // Record a skipped/malformed source event without changing scheduler state.
    // Used by binary decoders that must preserve parser behavior while making
    // coverage loss explicit to downstream consumers.
    void note_quality(std::int64_t line,const std::string& reason);
    void finish(const std::map<std::int64_t,std::string>&,
                const std::map<std::int64_t,std::int64_t>&,
                const std::set<std::int64_t>& ambiguous_process_tids={});
private:
    std::map<std::int64_t,Active> active;
    std::map<std::int64_t,std::int64_t> running_cpu,last_cpu;
    std::map<std::int64_t,std::vector<std::size_t>> stacks;
    std::map<std::string,std::vector<Function>> asynchronous;
    std::map<std::int64_t,std::vector<Function>> spans;
    std::map<std::int64_t,std::vector<Value>> lives;
    std::map<std::int64_t,std::size_t> live;
    std::map<std::int64_t,std::vector<std::int64_t>> process_candidates;
    std::map<std::string,std::vector<Value>> pending_io,interrupts;
    std::map<std::int64_t,Value> idle;
    std::map<std::int64_t,std::pair<std::int64_t,std::int64_t>> scheduler_idle;
    std::set<std::int64_t> scheduler_named;
    void issue(std::int64_t,const std::string&);
    void scheduler_damage(std::int64_t,const std::string&,const std::vector<std::int64_t>&,std::int64_t);
    void observe(std::int64_t,std::int64_t,std::int64_t,const std::string& = "first_observed_event");
    void change(std::int64_t,std::int64_t,int,std::int64_t,std::int64_t=-1);
    void record_switch_constraints(const Event&,std::int64_t,std::int64_t);
    void event(Event&);
};
}
