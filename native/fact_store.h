#pragma once
#include <cstdint>
#include <map>
#include <unordered_map>
#include <unordered_set>
#include <limits>
#include <memory>
#include <optional>
#define BOOST_CONTAINER_NO_LIB
#include <boost/container/map.hpp>
#include <boost/container/flat_map.hpp>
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
using Fields=boost::container::flat_map<std::string,std::string>;

// Evidence rows share field schemas and string dictionaries in memory.
// Nested values retain their exact Value in the existing fallback pool.
// and on disk. Expansion happens only at explicit projection boundaries.
class CompactRows {
    friend struct FactWireWriter;
    friend struct FactWireReader;
    friend class Store;
    struct Cell {std::uint64_t bits=0;std::uint8_t type=0;};
    struct Row {std::size_t offset;std::uint32_t schema;bool nested=false;};
    // Row offsets address packed cells, independent of the durable encoding.
    std::vector<std::uint8_t> cells_;
    // The common row index is one word. Outliers retain full offsets/schema
    // IDs in wide_rows_; sort moves only references in either case.
    std::vector<std::uint64_t> rows_;
    std::vector<Row> wide_rows_;
    std::vector<std::array<std::int64_t,2>> line_pairs_;
    std::vector<std::vector<std::string>> schemas_;
    std::map<std::vector<std::string>,std::uint32_t> schema_ids_;
    std::vector<std::string> strings_;
    std::map<std::string,std::size_t> string_ids_;
    std::vector<Value> fallback_;
    void append_row(Row);
    Row resolve_row(std::uint64_t)const noexcept;
    void append_cell(Cell);
    std::size_t cell_offset(const Row&,std::size_t column)const noexcept;
    Cell read_cell(std::size_t& cursor)const noexcept;
    Value cell_value(Cell)const;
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
// One decoded switch or wake, consumed synchronously. Wake target, comm
// and priority use the next columns. Missing values remain distinct from 0.
struct SchedulerPayload {
    std::int64_t prev=0,next=0;
    std::optional<std::int64_t> prev_priority,next_priority,pstate,success;
    std::string prev_comm,next_comm,state,next_info;
    bool has_next_comm=false,has_next_info=false;
};
struct Event {
    std::int64_t stamp,tid,cpu,line;
    std::string kind,name,body;
    Fields fields;
    SchedulerPayload* scheduler=nullptr;
};
// The clock is divided into aligned 2^32 us segments. Each endpoint has
// its own segment so even a multi-segment span retains a single row identity.
// Three bytes cover every segment of the signed 64-bit nanosecond clock.
struct ClockSegment {
    std::uint8_t low=0, middle=0, high=0;
    std::uint32_t encode(std::int64_t ns) {
        if(ns<0)throw std::invalid_argument("negative fact timestamp");
        const auto us=static_cast<std::uint64_t>(ns)/1000;
        low=std::uint8_t(us>>32);
        middle=std::uint8_t(us>>40);
        high=std::uint8_t(us>>48);
        return std::uint32_t(us);
    }
    std::int64_t decode(std::uint32_t offset)const noexcept {
        const std::int64_t segment=low|(middle<<8)|(high<<16);
        return ((segment<<32)+offset)*1000;
    }
};
// A source reference and two integral attributes usually fit in 32 bits.
// SQLite row IDs and SYS offsets can be wider. Only those rows own a wide
// triple. Keep the tag in the line slot (valid source lines are >= 0).
struct StateTag {int kind;};
struct WakeTag {std::int16_t state;std::int8_t kind;bool io;};
template<class Tag> class SchedulerFields : public Tag {
    using I=std::int64_t;
    struct Pair {std::int32_t a,b;};
    struct Wide {I line,a,b;};
    static constexpr auto wide_tag=(std::numeric_limits<std::int32_t>::min)();
    std::int32_t source_;
    union {Pair small_;Wide* wide_;};
    static bool fits(I x)noexcept{return x>=wide_tag&&x<=(std::numeric_limits<std::int32_t>::max)();}
protected:
    SchedulerFields(I line,I a,I b,Tag tag):Tag(tag){
        if(line>wide_tag&&fits(line)&&fits(a)&&fits(b)){
            source_=std::int32_t(line);
            small_={std::int32_t(a),std::int32_t(b)};
        }else{
            source_=wide_tag;
            wide_=new Wide{line,a,b};
        }
    }
    SchedulerFields(const SchedulerFields& row):SchedulerFields(row.line(),row.first_value(),row.second_value(),row){}
    SchedulerFields(SchedulerFields&& row)noexcept:Tag(row),source_(row.source_){
        if(is_wide()){wide_=row.wide_;row.source_=0;row.small_={};}
        else small_=row.small_;
    }
    SchedulerFields& operator=(const SchedulerFields& row){
        return *this=SchedulerFields(row);
    }
    SchedulerFields& operator=(SchedulerFields&& row)noexcept{
        if(this==&row)return *this;
        if(is_wide())delete wide_;
        static_cast<Tag&>(*this)=row;
        source_=row.source_;
        if(is_wide()){wide_=row.wide_;row.source_=0;row.small_={};}
        else small_=row.small_;
        return *this;
    }
    ~SchedulerFields(){if(is_wide())delete wide_;}
    I first_value()const noexcept{return is_wide()?wide_->a:small_.a;}
    I second_value()const noexcept{return is_wide()?wide_->b:small_.b;}
public:
    bool is_wide()const noexcept{return source_==wide_tag;}
    I line()const noexcept{return is_wide()?wide_->line:source_;}
};
// Most closed scheduler intervals fit one clock segment. Share that segment
// and pack CPU -1..253 beside it. A wide row keeps both original endpoint
// identities even across clock segments or with large SQLite/SYS references.
struct State : StateTag {
private:
    using I=std::int64_t;
    struct Lines {std::uint32_t start,end;};
    struct Wide {I start,end,cpu;ClockSegment last;};
    std::uint32_t start_us,end_us;
    ClockSegment first;
    std::uint8_t cpu_code;
    union {Lines lines_;Wide* wide_;};
public:
    static constexpr std::size_t wide_bytes=sizeof(Wide);
    State(I a,I b,I l,I el,I c,int k):StateTag{k}{
        ClockSegment last;
        start_us=first.encode(a);end_us=last.encode(b);
        if(std::uint64_t(l)<=UINT32_MAX&&std::uint64_t(el)<=UINT32_MAX&&c>=-1&&c<=253&&
           first.low==last.low&&first.middle==last.middle&&first.high==last.high){
            cpu_code=std::uint8_t(c+1);
            lines_={std::uint32_t(l),std::uint32_t(el)};
        }else{
            cpu_code=UINT8_MAX;wide_=new Wide{l,el,c,last};
        }
    }
    State(const State& row):State(row.start(),row.end(),row.line(),row.end_line(),row.cpu(),row.kind){}
    State(State&& row)noexcept:StateTag(row),start_us(row.start_us),end_us(row.end_us),first(row.first),cpu_code(row.cpu_code){
        if(is_wide()){wide_=row.wide_;row.cpu_code=0;row.lines_={};}
        else lines_=row.lines_;
    }
    State& operator=(const State& row){return *this=State(row);}
    State& operator=(State&& row)noexcept{
        if(this==&row)return *this;
        if(is_wide())delete wide_;
        kind=row.kind;start_us=row.start_us;end_us=row.end_us;first=row.first;cpu_code=row.cpu_code;
        if(is_wide()){wide_=row.wide_;row.cpu_code=0;row.lines_={};}
        else lines_=row.lines_;
        return *this;
    }
    ~State(){if(is_wide())delete wide_;}
    bool is_wide()const noexcept{return cpu_code==UINT8_MAX;}
    I line()const noexcept{return is_wide()?wide_->start:lines_.start;}
    I end_line()const noexcept{return is_wide()?wide_->end:lines_.end;}
    I cpu()const noexcept{return is_wide()?wide_->cpu:I(cpu_code)-1;}
    void set_end(I ns){*this=State(start(),ns,line(),end_line(),cpu(),kind);}
    I start()const noexcept{return first.decode(start_us);}
    I end()const noexcept{return (is_wide()?wide_->last:first).decode(end_us);}
};
// Synchronous calls have no cookie. Keep this sparse string owned by its
// function so copies and reordered rows never borrow a parser's buffer.
class FunctionCookie {
    std::unique_ptr<std::string> text_;
public:
    FunctionCookie()=default;
    explicit FunctionCookie(std::string text){
        if(!text.empty())text_=std::make_unique<std::string>(std::move(text));
    }
    FunctionCookie(const FunctionCookie& other):FunctionCookie(other.text()){}
    FunctionCookie(FunctionCookie&&)noexcept=default;
    FunctionCookie& operator=(FunctionCookie&&)noexcept=default;
    FunctionCookie& operator=(const FunctionCookie& other){return *this=FunctionCookie(other);}
    FunctionCookie& operator=(std::string_view value){return *this=FunctionCookie(std::string(value));}
    bool empty()const noexcept{return !text_;}
    const std::string& text()const noexcept{
        static const std::string empty_text;
        return text_?*text_:empty_text;
    }
    bool operator==(std::string_view value)const noexcept{return text()==value;}
    bool operator!=(std::string_view value)const noexcept{return !(*this==value);}
    std::size_t rfind(std::string_view value,std::size_t pos)const noexcept{return text().rfind(value,pos);}
    operator Value()const{return Value(text());}
};
struct Function {
    std::int64_t line=0,end_line=0,tid=0,finish=-1,pid=0,parent=-1;
    FunctionCookie cookie;
private:
    std::shared_ptr<const std::string> label_;
public:
    const std::string& name() const noexcept {
        static const std::string empty;
        return label_?*label_:empty;
    }
    void set_name(std::string label){label_=std::make_shared<const std::string>(std::move(label));}
    friend class Builder;
    std::uint32_t start_us=0,end_us=0;
    ClockSegment first,last;
    bool asynchronous=false,closed=false;
    Function()=default;
    Function(std::int64_t a,std::int64_t b,std::int64_t l,std::int64_t el,std::int64_t thread,
             std::int64_t finish_thread,std::int64_t process,std::int64_t parent_index,
             std::string label,std::string token,bool async,bool complete)
        :line(l),end_line(el),tid(thread),finish(finish_thread),pid(process),parent(parent_index),
         cookie(std::move(token)),label_(std::make_shared<const std::string>(std::move(label))),asynchronous(async),closed(complete) {
        set_start(a);
        set_end(b);
    }
    void set_start(std::int64_t ns){start_us=first.encode(ns);}
    void set_end(std::int64_t ns){end_us=last.encode(ns);}
    std::int64_t start()const noexcept{return first.decode(start_us);}
    std::int64_t end()const noexcept{return last.decode(end_us);}
};
struct Active {std::int64_t start,line,cpu;int state;};
struct Wake : SchedulerFields<WakeTag> {
    std::int64_t stamp,wakee,wait_start;
    Wake(std::int64_t time,std::int64_t from,std::int64_t to,std::int64_t start,
         std::int64_t wait_ref,std::int64_t ref,int state,int kind,bool io=false)
        :SchedulerFields(ref,from,wait_ref,{std::int16_t(state),std::int8_t(kind),io}),
         stamp(time),wakee(to),wait_start(start){}
    std::int64_t waker()const noexcept{return first_value();}
    std::int64_t wait_line()const noexcept{return second_value();}
};
struct Point : SchedulerFields<StateTag> {
    std::int64_t stamp;
    Point(std::int64_t time,std::int64_t value,std::int64_t other,std::int64_t ref,int type)
        :SchedulerFields(ref,value,other,{type}),stamp(time){}
    std::int64_t a()const noexcept{return first_value();}
    std::int64_t b()const noexcept{return second_value();}
};
struct FileIoEvent {
    std::int64_t start,end,tid,process_id,line,fd,operation,path_id,path_source_line;
    bool succeeded=false;
    int path_resolution=2; // 0 direct, 1 resolved through the descriptor history, 2 unknown.
};
struct BioLatencyEvent {
    std::int64_t start,end,tid,line,path_id;
    int path_resolution=2; // 0 direct, 2 unknown; BIO samples have no fd history link.
};
struct NextInfoTable {
    struct Point {std::int64_t stamp,line;std::size_t text_id;};
    std::map<std::string,std::vector<Point>> threads;
    std::vector<std::string> texts;
    std::map<std::string,std::size_t> ids;
    void append(const std::string& key,std::int64_t stamp,const std::string& text,std::int64_t line);
    const std::vector<Point>& rows(std::int64_t tid)const;
};
class Store {
    friend struct FactWireWriter;
    friend struct FactWireReader;
    std::map<std::string,CompactRows> compact_metadata_;
    mutable std::map<std::string,Value> projected_metadata_;
public:
    std::map<std::string,CompactRows> blocked;
    NextInfoTable next_info;
    MetadataRows blocked_rows(std::int64_t tid)const;
    Value project_threads(const std::string& family)const;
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
    struct PendingReason {std::int64_t stamp,line;Value caller,io;std::string raw;};
    std::map<std::int64_t,std::vector<PendingReason>> pending_reasons_;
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
    // contract; only scheduler transitions are continuous across frame windows.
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
    // Already validated text payload, with the acquisition pass's selection
    // and event registration. Binary inputs still require normalization.
    void consume_decoded(Event&,unsigned uses,bool present,bool in_window);
    void switch_threads(std::int64_t stamp,std::int64_t line,std::int64_t cpu,
                        std::int64_t prev,std::int64_t next,int state,const Event* detail=nullptr);
    void wake_thread(std::int64_t stamp,std::int64_t line,std::int64_t target,const Event* detail=nullptr);
    // Record a skipped/malformed source event without changing scheduler state.
    // Used by binary decoders that must preserve parser behavior while making
    // coverage loss explicit to downstream consumers.
    void note_quality(std::int64_t line,const std::string& reason);
    void finish(const std::map<std::int64_t,std::string>&,
                const std::map<std::int64_t,std::int64_t>&,
                const std::set<std::int64_t>& ambiguous_process_tids={});
private:
    std::unordered_map<std::int64_t,Active> active;
    std::map<std::int64_t,std::int64_t> running_cpu,last_cpu;
    std::map<std::int64_t,std::vector<std::size_t>> stacks;
    std::map<std::string,std::vector<Function>> asynchronous;
    std::map<std::int64_t,std::vector<Function>> spans;
    std::unordered_map<std::string_view,std::shared_ptr<const std::string>> catalogue_names;
    std::map<std::int64_t,std::vector<Value>> lives;
    std::unordered_map<std::int64_t,std::size_t> live;
    std::map<std::int64_t,std::vector<std::int64_t>> process_candidates;
    std::map<std::string,std::vector<Value>> pending_io,interrupts;
    std::map<std::int64_t,Value> idle;
    std::map<std::int64_t,std::pair<std::int64_t,std::int64_t>> scheduler_idle;
    // Text comms supersede all header names. Publish each final comm once.
    std::unordered_map<std::int64_t,std::string> scheduler_names;
    void issue(std::int64_t,const std::string&);
    void scheduler_damage(std::int64_t,const std::string&,const std::vector<std::int64_t>&,std::int64_t);
    void observe(std::int64_t,std::int64_t,std::int64_t,const std::string& = "first_observed_event");
    void change(std::int64_t,std::int64_t,int,std::int64_t,std::int64_t=-1);
    void record_switch_constraints(const Event&,std::int64_t,std::int64_t);
    void event(Event&,unsigned uses,bool present,bool in_window);
};
}
