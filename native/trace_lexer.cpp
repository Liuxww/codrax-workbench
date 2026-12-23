// Fast, bounded ftrace physical-line/header lexer.  The native layer also
// rebuilds only the strict scheduler facts whose continuity can be proven;
// every damaged or ambiguous scheduler stream is rejected as a whole and is
// reconstructed by the auditable Python reference state machine instead.
#include <algorithm>
#include <cctype>
#include <charconv>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#include <stdexcept>
#include "trace_time.h"
#include "trace_lexer_line.h"
#include "fact_store.h"
#include "analysis_unit_contract.h"
#include "mapped_input.h"
#include "summary_text_index.h"
#include "trace_export_outputs.h"
#include "unit_json.h"

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif


struct PerfSageStateInterval {
    std::int64_t start_ns,end_ns,tid,cpu;
    std::uint32_t state,start_line,end_line;
};

struct PerfSageWakeInterval {
    std::int64_t timestamp_ns,waker_tid,wakee_tid,wait_start_ns;
    std::uint32_t exited_state,source_line,wait_start_line,event_kind;
};

struct PerfSageFunctionInterval {
    std::int64_t start_ns,end_ns,owner_tid,finish_tid,parent_index;
    std::uint64_t name_start,name_length,cookie_start,cookie_length;
    std::uint32_t begin_line,end_line,flags;
};

#pragma pack(push,1)
struct PerfSageIndexHeader {
    char magic[8];
    std::uint32_t version,header_size;
    std::uint64_t source_size;
    std::uint64_t state_offset,state_count,wake_offset,wake_count;
    std::uint64_t function_offset,function_count,event_offset,event_count,thread_offset,thread_count;
    std::uint64_t string_offset,string_size,parsed_lines,parsed_events,quality_issues;
};
struct PerfSageIndexEvent {
    std::int64_t timestamp_ns,tid,cpu;
    std::uint64_t kind_offset,body_offset;
    std::uint32_t kind_length,body_length,source_line,reserved;
};
struct PerfSageIndexFunction {
    std::int64_t start_ns,end_ns,owner_tid,finish_tid,parent_index;
    std::uint64_t name_offset;
    std::uint32_t name_length,begin_line,end_line,flags;
};
struct PerfSageIndexThread {
    std::int64_t tid;
    std::uint64_t name_offset;
    std::uint32_t name_length,reserved;
};
#pragma pack(pop)

// Bounded aggregate tables returned to Python.  These intentionally contain
// no per-event payload: the shallow-analysis pass can rank threads and decide
// which windows deserve hydration without materialising the complete index.
struct PerfSageThreadStateSummary {
    std::int64_t tid;
    std::uint64_t running_ns,runnable_ns,sleep_ns,d_ns,interval_count;
};
struct PerfSageEventKindSummary {
    std::uint64_t kind_offset;
    std::uint32_t kind_length,reserved;
    std::uint64_t count;
};
struct PerfSageFunctionNameSummary {
    std::uint64_t name_offset,count,total_duration_ns,max_duration_ns;
    std::int64_t first_start_ns,last_end_ns;
    std::uint32_t name_length,reserved;
};
struct PerfSageFunctionCandidate {
    std::uint64_t function_index;
    std::int64_t start_ns,end_ns,owner_tid,finish_tid,parent_index;
    std::uint64_t name_offset;
    std::uint32_t name_length,begin_line,end_line,flags;
};

enum SemanticKind : std::int32_t {
    SEMANTIC_NONE=0,SCHED_SWITCH=1,SCHED_WAKEUP=2,
    MARKER_BEGIN=3,MARKER_END=4,MARKER_ASYNC_BEGIN=5,MARKER_ASYNC_END=6
};
enum SchedulerFlags : std::uint32_t {
    HAS_A=1u<<0,HAS_B=1u<<1,HAS_C=1u<<2,HAS_D=1u<<3,HAS_STATE=1u<<4,HAS_SUCCESS=1u<<5
};

static bool trace_space(unsigned char c) {
    // Avoid a CRT classification call for every printable ASCII byte.
    return c==' '||((c<' '||c>=0x80)&&std::isspace(c));
}

static bool valid_utf8_without_nul(const char* data,std::size_t size) {
    // Validate bytes in native code so the Python wrapper does not allocate a
    // complete decoded copy before it starts consuming the columnar rows.
    for (std::size_t i=0;i<size;) {
        // A word of nonzero ASCII needs no per-byte UTF-8 decoding. Fall
        // through at the first possible NUL or multibyte sequence.
        while(size-i>=sizeof(std::uint64_t)) {
            std::uint64_t word;
            std::memcpy(&word,data+i,sizeof(word));
            if((word|(word-0x0101010101010101ULL))&0x8080808080808080ULL)break;
            i+=sizeof(word);
        }
        if(i==size)break;
        const auto lead=static_cast<unsigned char>(data[i]);
        if (lead==0) return false;
        if (lead<0x80) {++i;continue;}
        std::size_t width=0;std::uint32_t value=0,minimum=0;
        if ((lead&0xE0)==0xC0) {width=2;value=lead&0x1F;minimum=0x80;}
        else if ((lead&0xF0)==0xE0) {width=3;value=lead&0x0F;minimum=0x800;}
        else if ((lead&0xF8)==0xF0) {width=4;value=lead&0x07;minimum=0x10000;}
        else return false;
        if (i+width>size) return false;
        for (std::size_t offset=1;offset<width;++offset) {
            const auto tail=static_cast<unsigned char>(data[i+offset]);
            if ((tail&0xC0)!=0x80) return false;
            value=(value<<6)|(tail&0x3F);
        }
        if (value<minimum || value>0x10FFFF || (value>=0xD800 && value<=0xDFFF)) return false;
        i+=width;
    }
    return true;
}
static void trim(const char* data,std::size_t& a,std::size_t& b) {
    while (a<b && trace_space(data[a])) ++a;
    while (b>a && trace_space(data[b-1])) --b;
}
static bool number(const char* data,std::size_t a,std::size_t b,std::int64_t& out) {
    if (a>=b) return false;
    std::int64_t value=0;
    for (auto i=a;i<b;++i) {
        const auto digit=static_cast<unsigned>(data[i]-'0');
        if (digit>9||value>INT64_MAX/10||(value==INT64_MAX/10&&digit>INT64_MAX%10)) return false;
        value=value*10+digit;
    }
    out=value;return true;
}

static bool signed_number(const char* data,std::size_t a,std::size_t b,std::int64_t& out) {
    if (a<b && data[a]=='-') {
        std::int64_t magnitude=0;if (!number(data,a+1,b,magnitude)) return false;
        out=-magnitude;return true;
    }
    return number(data,a,b,out);
}

static bool token_equals(const char* data,std::size_t a,std::size_t b,const char* expected) {
    const auto length=std::strlen(expected);
    return b-a==length && std::memcmp(data+a,expected,length)==0;
}

static std::int32_t state_code(const char* data,std::size_t a,std::size_t b) {
    if (token_equals(data,a,b,"R")) return 1;
    if (token_equals(data,a,b,"R+")) return 2;
    if (token_equals(data,a,b,"S")) return 3;
    if (token_equals(data,a,b,"D")) return 4;
    if (token_equals(data,a,b,"I")) return 5;
    if (token_equals(data,a,b,"X")) return 6;
    if (token_equals(data,a,b,"Z")) return 7;
    if (token_equals(data,a,b,"T")) return 8;
    if (token_equals(data,a,b,"t")) return 9;
    if (token_equals(data,a,b,"P")) return 10;
    return 0;
}

static void parse_scheduler_fields(const char* data,std::size_t kind_a,std::size_t kind_b,
                                   std::size_t body_a,std::size_t body_b,PerfSageTraceLine& row) {
    if (token_equals(data,kind_a,kind_b,"sched_switch")) row.semantic_kind=SCHED_SWITCH;
    else if (token_equals(data,kind_a,kind_b,"sched_wakeup")) {row.semantic_kind=SCHED_WAKEUP;row.semantic_d=1;}
    else if (token_equals(data,kind_a,kind_b,"sched_wakeup_new")) {row.semantic_kind=SCHED_WAKEUP;row.semantic_d=2;}
    else if (token_equals(data,kind_a,kind_b,"sched_waking")) {row.semantic_kind=SCHED_WAKEUP;row.semantic_d=3;}
    else return;
    row.semantic_status=1;row.success=-1;
    std::size_t cursor=body_a;
    while (cursor<body_b) {
        while (cursor<body_b && trace_space(data[cursor])) ++cursor;
        const auto name_a=cursor;
        while (cursor<body_b && data[cursor]!='=' && !trace_space(data[cursor])) ++cursor;
        if (cursor>=body_b || data[cursor]!='=') {
            while (cursor<body_b && !trace_space(data[cursor])) ++cursor;
            continue;
        }
        const auto name_b=cursor++;
        const auto value_a=cursor;
        while (cursor<body_b && !trace_space(data[cursor])) ++cursor;
        const auto value_b=cursor;
        std::uint32_t flag=0;std::int64_t* target=nullptr;
        if (row.semantic_kind==SCHED_SWITCH) {
            if (token_equals(data,name_a,name_b,"prev_pid")) {flag=HAS_A;target=&row.semantic_a;}
            else if (token_equals(data,name_a,name_b,"next_pid")) {flag=HAS_B;target=&row.semantic_b;}
            else if (token_equals(data,name_a,name_b,"prev_prio")) {flag=HAS_C;target=&row.semantic_c;}
            else if (token_equals(data,name_a,name_b,"next_prio")) {flag=HAS_D;target=&row.semantic_d;}
            else if (token_equals(data,name_a,name_b,"prev_state")) {
                flag=HAS_STATE;
                if (row.semantic_flags&flag || !(row.prev_state=state_code(data,value_a,value_b))) row.semantic_status=2;
                row.semantic_flags|=flag;continue;
            }
        } else {
            if (token_equals(data,name_a,name_b,"pid")) {flag=HAS_A;target=&row.semantic_a;}
            else if (token_equals(data,name_a,name_b,"success")) {
                flag=HAS_SUCCESS;std::int64_t value=0;
                if (row.semantic_flags&flag || !number(data,value_a,value_b,value) || (value!=0 && value!=1)) row.semantic_status=2;
                else row.success=static_cast<std::int32_t>(value);
                row.semantic_flags|=flag;continue;
            }
        }
        if (target) {
            std::int64_t value=0;
            const auto parsed=(flag==HAS_C || flag==HAS_D)
                ? signed_number(data,value_a,value_b,value):number(data,value_a,value_b,value);
            if (row.semantic_flags&flag || !parsed) row.semantic_status=2;
            else *target=value;
            row.semantic_flags|=flag;
        }
    }
    const auto required=row.semantic_kind==SCHED_SWITCH ? (HAS_A|HAS_B|HAS_STATE):HAS_A;
    if ((row.semantic_flags&required)!=required) row.semantic_status=2;
}

static void parse_marker_fields(const char* data,std::size_t kind_a,std::size_t kind_b,
                                std::size_t body_a,std::size_t body_b,PerfSageTraceLine& row) {
    if (!(token_equals(data,kind_a,kind_b,"tracing_mark_write") ||
          token_equals(data,kind_a,kind_b,"trace_marker") ||
          token_equals(data,kind_a,kind_b,"print") ||
          token_equals(data,kind_a,kind_b,"tracing_mark_write_xacct") ||
          token_equals(data,kind_a,kind_b,"xacct_tracing_mark_write"))) return;
    if (body_b==body_a+1 && data[body_a]=='E') {
        row.semantic_kind=MARKER_END;row.semantic_status=1;return;
    }
    if (body_b>body_a+1 && data[body_a]=='E' && data[body_a+1]=='|') {
        row.semantic_kind=MARKER_END;row.semantic_status=1;return;
    }
    if (body_b<=body_a+2 || data[body_a+1]!='|') return;
    const auto action=data[body_a];
    if (action!='B' && action!='S' && action!='F') return;
    auto first=body_a+2;
    auto second=static_cast<std::size_t>(std::find(data+first,data+body_b,'|')-data);
    row.semantic_status=2;
    if (second>=body_b || !number(data,first,second,row.semantic_a)) return;
    const auto name_a=second+1;
    auto third=static_cast<std::size_t>(std::find(data+name_a,data+body_b,'|')-data);
    if (action=='B') {
        auto name_b=body_b;
        // An API tag/level suffix alone is still an empty name. Preserve
        // existing name spans for every nonempty marker.
        if (name_a+2<body_b && data[name_a]=='|' && (data[name_a+1]=='M'||data[name_a+1]=='I')) {
            const auto stop=std::find(data+name_a+2,data+body_b,'|');
            if (stop!=data+name_a+2 && std::all_of(data+name_a+2,stop,[](unsigned char c){return c>='0'&&c<='9';}))
                name_b=name_a;
        }
        if (name_b==name_a && row.semantic_a<0) return;
        row.semantic_kind=MARKER_BEGIN;row.semantic_b=static_cast<std::int64_t>(name_a);
        row.semantic_c=static_cast<std::int64_t>(name_b-name_a);row.semantic_status=1;return;
    }
    if (third>=body_b || third==name_a || third+1>=body_b) return;
    row.semantic_kind=action=='S' ? MARKER_ASYNC_BEGIN:MARKER_ASYNC_END;
    row.semantic_b=static_cast<std::int64_t>(name_a);
    row.semantic_c=static_cast<std::int64_t>(third-name_a);
    row.semantic_d=static_cast<std::int64_t>(third+1);
    row.semantic_flags=static_cast<std::uint32_t>(body_b-(third+1));
    row.semantic_status=1;
}


static bool parse_header(const char* data,std::size_t begin,std::size_t end,PerfSageTraceLine& row,bool semantics=true) {
    std::size_t a=begin,b=end;trim(data,a,b);if (a>=b) return false;
    std::size_t open=a,close=b;std::int64_t cpu=0;
    // comm can itself contain '[' (for example sdcu[0xe2b20000). Only a
    // numeric bracket identifies the CPU; inspect each candidate in one pass.
    for(;;) {
        open=static_cast<std::size_t>(std::find(data+open,data+b,'[')-data);
        if(open>=b)return false;
        auto cursor=open+1;
        while(cursor<b&&trace_space(data[cursor]))++cursor;
        const auto cpu_a=cursor;
        while(cursor<b&&data[cursor]>='0'&&data[cursor]<='9')++cursor;
        const auto cpu_b=cursor;
        while(cursor<b&&trace_space(data[cursor]))++cursor;
        if(cursor<b&&data[cursor]==']'&&number(data,cpu_a,cpu_b,cpu)){close=cursor;break;}
        ++open;
    }

    // The event name is preceded by flags and a decimal timestamp. Locate the
    // timestamp colon first, then the event-name colon.
    std::size_t cursor=close+1;while (cursor<b && trace_space(data[cursor])) ++cursor;
    while (cursor<b && !trace_space(data[cursor])) ++cursor; // flags
    while (cursor<b && trace_space(data[cursor])) ++cursor;
    // Unsigned from_chars stops at the exact separator without rescanning
    // the seconds and fraction. Signs and missing digits remain invalid.
    std::uint64_t seconds=0,fraction=0;
    const auto whole=std::from_chars(data+cursor,data+b,seconds);
    if(whole.ec!=std::errc{}||whole.ptr==data+b||*whole.ptr!='.')return false;
    const auto part=std::from_chars(whole.ptr+1,data+b,fraction);
    if(part.ec!=std::errc{}||part.ptr==data+b||*part.ptr!=':')return false;
    const auto fraction_digits=std::size_t(part.ptr-(whole.ptr+1));if(fraction_digits>9)return false;
    cursor=std::size_t(part.ptr-data)+1;
    for (std::size_t i=fraction_digits;i<9;++i) fraction*=10;
    if (seconds>(INT64_MAX-fraction)/1000000000LL) return false;

    while (cursor<b && trace_space(data[cursor])) ++cursor;
    const auto kind_a=cursor;while (cursor<b && data[cursor]!=':' && !trace_space(data[cursor])) ++cursor;
    const auto kind_b=cursor;if (kind_a==kind_b) return false;
    while (cursor<b && data[cursor]!=':') ++cursor;
    if (cursor>=b) return false;
    ++cursor;
    while (cursor<b && trace_space(data[cursor])) ++cursor;
    const auto body_a=cursor;

    // Canonical prefix is comm-TID, optionally followed by "( TGID )".
    std::size_t prefix_a=a,prefix_b=open;trim(data,prefix_a,prefix_b);
    if (prefix_b>prefix_a && data[prefix_b-1]==')') {
        auto left=prefix_b-1;while (left>prefix_a && data[left]!='(') --left;
        if (data[left]=='(') {prefix_b=left;trim(data,prefix_a,prefix_b);}
    }
    auto dash=prefix_b;while (dash>prefix_a && data[dash-1]!='-') --dash;
    if (dash<=prefix_a || data[dash-1]!='-') return false;
    std::int64_t tid=0;if (!number(data,dash,prefix_b,tid)) return false;
    // An empty comm is valid in exported ftrace. TID and the remaining header
    // still identify the event; keep the missing name for scheduler recovery.
    std::size_t name_a=prefix_a,name_b=dash-1;trim(data,name_a,name_b);

    row.name_start=name_a;row.name_length=name_b-name_a;row.kind_start=kind_a;row.kind_length=kind_b-kind_a;
    row.body_start=body_a;row.body_length=b-body_a;row.timestamp_ns=perfsage::microsecond_ns(std::int64_t(seconds*1000000000ULL+fraction));
    row.tid=tid;row.cpu=cpu;row.valid=1;
    if(semantics) {
        parse_scheduler_fields(data,kind_a,kind_b,body_a,b,row);
        if (row.semantic_kind==SEMANTIC_NONE) parse_marker_fields(data,kind_a,kind_b,body_a,b,row);
    }
    return true;
}

static std::int64_t header_tgid(const std::string& line,const PerfSageTraceLine& row) {
    // atrace may put the TGID in "comm-TID ( TGID ) [CPU]" even when the
    // trace contains no B|TGID marker. Preserve that identity in the compact
    // index so frame and RenderThread ownership can be checked reliably.
    const auto name_end=static_cast<std::size_t>(row.name_start+row.name_length);
    const auto cpu_open=line.find('[',name_end);
    if (cpu_open==std::string::npos) return 0;
    const auto open=line.find('(',name_end);
    if (open==std::string::npos || open>=cpu_open) return 0;
    const auto close=line.find(')',open+1);
    if (close==std::string::npos || close>=cpu_open) return 0;
    std::size_t a=open+1,b=close;trim(line.data(),a,b);
    std::int64_t pid=0;
    return number(line.data(),a,b,pid) && pid>0 ? pid : 0;
}

static bool is_ftrace_metadata(std::string_view line) {
    if(line.rfind("CPU:",0)==0||line.rfind("CPU ",0)==0)return true;
    if(line.empty()||line.front()!='#')return false;
    line.remove_prefix(1);
    const auto first=line.find_first_not_of(" \t");
    if(first==std::string_view::npos)return true; // Trace header separator.
    line.remove_prefix(first);
    for(const auto* prefix:{"tracer:","entries-in-buffer/entries-written:","CPU:","CPU ",
                            "codrax native SYS text export; ","window_ns ","selected_unknown_event_ids ",
                            "LOST ","lost events:","/sys/devices/system/cpu/","codrax_cpu_cluster_order:","TASK-PID"})
        if(line.rfind(prefix,0)==0)return true;
    // ftrace prints the flag legend as an arrow and the column guide as bars.
    const auto text=line.find_first_not_of(" |/_->=\t");
    return text==std::string_view::npos||
        (text>0&&(line.substr(0,text).find("=>")!=std::string_view::npos||
                  line.substr(text)=="delay"));
}

static int scan_rows(const char* data,std::size_t size,std::size_t max_line_bytes,
                     std::vector<PerfSageTraceLine>& rows,bool headers_only=false) {
    if (!data || (!headers_only&&!valid_utf8_without_nul(data,size))) return 5;
    std::size_t start=0;std::uint32_t line=1;
    for (std::size_t i=0;i<=size;++i) {
        if (i<size && data[i]!='\n') continue;
        auto end=i;if (end>start && data[end-1]=='\r') --end;
        if (end-start>max_line_bytes) return 3;
        std::size_t a=start,b=end;trim(data,a,b);
        if (a<b) {
            PerfSageTraceLine row{};row.line_start=start;row.line_length=end-start;row.line_number=line;
            parse_header(data,start,end,row,!headers_only);
            if(row.valid||!is_ftrace_metadata(std::string_view(data+a,b-a))) {
                if(headers_only&&!valid_utf8_without_nul(data+start,row.valid?std::size_t(row.body_start)-start:end-start))return 5;
                rows.push_back(row);
            }
        }
        start=i+1;++line;
    }
    return 0;
}

struct ActiveState {
    std::int64_t start_ns=0,cpu=-1;
    std::uint32_t state=0,line=0;
};

static std::uint32_t switched_state(std::int32_t code) {
    if (code==1 || code==2) return 2; // R/R+ -> runnable
    if (code==3) return 3;            // S -> sleep
    if (code==4) return 4;            // D
    return 0;                         // unsupported terminal/parked states
}

static int scheduler_facts(const std::vector<PerfSageTraceLine>& rows,
                           std::vector<PerfSageStateInterval>& intervals,
                           std::vector<PerfSageWakeInterval>& wakes) {
    std::unordered_map<std::int64_t,ActiveState> active;
    std::unordered_map<std::int64_t,std::int64_t> running_cpu,last_cpu;
    auto emit=[&](std::int64_t tid,std::int64_t stamp,std::uint32_t end_line) {
        const auto found=active.find(tid);if (found==active.end()) return;
        const auto& old=found->second;
        if (stamp>old.start_ns && old.state>=1 && old.state<=4)
            intervals.push_back({old.start_ns,stamp,tid,old.cpu,old.state,old.line,end_line});
    };
    auto change=[&](std::int64_t tid,std::int64_t stamp,std::uint32_t state,std::uint32_t line,std::int64_t cpu) {
        if (!tid) return true;
        const auto found=active.find(tid);
        if (found!=active.end() && stamp<found->second.start_ns) return false;
        emit(tid,stamp,line);active[tid]={stamp,cpu,state,line};return true;
    };
    for (const auto& row:rows) {
        if (!row.valid) return 2; // Python integrity barriers own damaged input.
        const auto last=last_cpu.find(row.cpu);
        if (last!=last_cpu.end() && row.timestamp_ns<last->second) return 3;
        last_cpu[row.cpu]=row.timestamp_ns;
        if (row.semantic_kind!=SCHED_SWITCH && row.semantic_kind!=SCHED_WAKEUP) continue;
        if (row.semantic_status!=1) return 2;
        if (row.semantic_kind==SCHED_SWITCH) {
            const auto prev=row.semantic_a,nxt=row.semantic_b;
            const auto running=running_cpu.find(row.cpu);
            if (running!=running_cpu.end() && running->second!=prev) return 2;
            const auto next_active=active.find(nxt);
            if (nxt && next_active!=active.end() && next_active->second.state==1 &&
                    (running==running_cpu.end() || running->second!=nxt)) return 2;
            running_cpu[row.cpu]=nxt;
            const auto previous=active.find(prev);
            const auto state=switched_state(row.prev_state);
            if (previous!=active.end() && previous->second.state==1) {
                if (!change(prev,row.timestamp_ns,state,row.line_number,-1)) return 2;
            } else if (prev) active[prev]={row.timestamp_ns,-1,state,row.line_number};
            const auto before=active.find(nxt);
            if (before!=active.end() && (before->second.state==3 || before->second.state==4)) return 2;
            if (!change(nxt,row.timestamp_ns,1,row.line_number,row.cpu)) return 2;
        } else {
            const auto target=row.semantic_a;
            if ((row.semantic_flags&HAS_SUCCESS) && row.success==0) continue;
            const auto before=active.find(target);
            const auto prior=before==active.end()?ActiveState{}:before->second;
            wakes.push_back({row.timestamp_ns,row.tid,target,
                (prior.state==3 || prior.state==4)?prior.start_ns:-1,
                prior.state,row.line_number,(prior.state==3 || prior.state==4)?prior.line:0,
                static_cast<std::uint32_t>(row.semantic_d)});
            if (before==active.end() || (prior.state!=1 && prior.state!=2))
                if (!change(target,row.timestamp_ns,2,row.line_number,-1)) return 2;
        }
    }
    return 1;
}

static int marker_facts(const char* data,const std::vector<PerfSageTraceLine>& rows,
                        std::vector<PerfSageFunctionInterval>& spans) {
    const auto ignored=std::numeric_limits<std::size_t>::max();
    std::unordered_map<std::int64_t,std::vector<std::size_t>> stacks;
    std::unordered_map<std::string,std::vector<std::size_t>> asynchronous;
    auto key_for=[&](const PerfSageTraceLine& row) {
        std::string key=std::to_string(row.semantic_a);key.push_back('\0');
        key.append(data+row.semantic_b,static_cast<std::size_t>(row.semantic_c));key.push_back('\0');
        key.append(data+row.semantic_d,static_cast<std::size_t>(row.semantic_flags));return key;
    };
    for (const auto& row:rows) {
        if (!row.valid) return 2;
        if (row.semantic_status==2 && row.semantic_kind==SEMANTIC_NONE) return 2;
        if (row.semantic_kind<MARKER_BEGIN || row.semantic_kind>MARKER_ASYNC_END) continue;
        if (row.semantic_status!=1) return 2;
        if (row.semantic_kind==MARKER_BEGIN) {
            auto& stack=stacks[row.tid];if (stack.size()>=128) return 2;
            if (!row.semantic_c) {stack.push_back(ignored);continue;}
            const auto ancestor=std::find_if(stack.rbegin(),stack.rend(),[&](auto index){return index!=ignored;});
            const auto parent=ancestor==stack.rend()?-1:static_cast<std::int64_t>(*ancestor);
            spans.push_back({row.timestamp_ns,0,row.tid,row.tid,parent,
                static_cast<std::uint64_t>(row.semantic_b),static_cast<std::uint64_t>(row.semantic_c),
                0,0,row.line_number,0,0});
            stack.push_back(spans.size()-1);
        } else if (row.semantic_kind==MARKER_END) {
            auto& stack=stacks[row.tid];if (stack.empty()) return 2;
            const auto index=stack.back();stack.pop_back();
            if (index==ignored) continue;
            auto& span=spans[index];
            if (row.timestamp_ns<span.start_ns) return 3;
            span.end_ns=row.timestamp_ns;span.end_line=row.line_number;
        } else if (row.semantic_kind==MARKER_ASYNC_BEGIN) {
            spans.push_back({row.timestamp_ns,0,row.tid,row.tid,-1,
                static_cast<std::uint64_t>(row.semantic_b),static_cast<std::uint64_t>(row.semantic_c),
                static_cast<std::uint64_t>(row.semantic_d),static_cast<std::uint64_t>(row.semantic_flags),
                row.line_number,0,1});
            asynchronous[key_for(row)].push_back(spans.size()-1);
        } else {
            auto& candidates=asynchronous[key_for(row)];if (candidates.size()!=1) return 2;
            auto& span=spans[candidates.back()];candidates.clear();
            if (row.timestamp_ns<span.start_ns) return 3;
            span.end_ns=row.timestamp_ns;span.end_line=row.line_number;span.finish_tid=row.tid;
        }
    }
    for (const auto& item:stacks)
        if (std::any_of(item.second.begin(),item.second.end(),[&](auto index){return index!=ignored;})) return 2;
    for (const auto& item:asynchronous) if (!item.second.empty()) return 2;
    return 1;
}

struct StreamMarker {
    std::int64_t start_ns=0,end_ns=0,owner_tid=0,finish_tid=0,parent_index=-1;
    std::uint64_t name_offset=0;
    std::uint32_t name_length=0,begin_line=0,end_line=0,flags=0;
};

static bool write_bytes(std::ofstream& stream,const void* data,std::size_t bytes) {
    if (bytes) stream.write(static_cast<const char*>(data),static_cast<std::streamsize>(bytes));
    return static_cast<bool>(stream);
}

static bool indexed_resource_kind(const char* data,std::size_t a,std::size_t b) {
    static const char* kinds[]={
        "cpu_frequency","cpu_frequency_limits","cpu_idle","sched_pi_setprio","trace_event_clock_sync",
        "sched_process_fork","task_newtask","sched_process_exit","sched_process_free",
        "sched_blocked_reason","binder_transaction","binder_transaction_received",
        "block_rq_issue","block_rq_insert","block_rq_complete","mm_filemap_add_to_page_cache",
        "irq_handler_entry","irq_handler_exit","softirq_entry","softirq_exit","ipi_entry","ipi_exit"
    };
    for (const auto* kind:kinds) if (token_equals(data,a,b,kind)) return true;
    return false;
}

// One streaming pass preserves semantic continuity across read buffers and
// writes pointer-free facts for memory-mapped, windowed Python queries.
// Damage is isolated to the affected CPU/thread/marker stack; it never forces
// the complete Trace back through the Python parser.
EXPORT int perfsage_build_trace_index(const char* input_utf8,const char* output_utf8,
                                      std::size_t max_line_bytes,
                                      std::uint64_t* parsed_events,
                                      std::uint64_t* quality_issues) {
    if (!input_utf8 || !output_utf8 || !parsed_events || !quality_issues) return 1;
    *parsed_events=0;*quality_issues=0;
    std::ifstream input(std::filesystem::u8path(input_utf8),std::ios::binary);
    if (!input) return 6;
    input.seekg(0,std::ios::end);const auto end_position=input.tellg();input.seekg(0,std::ios::beg);
    if (end_position<0) return 6;
    const auto source_size=static_cast<std::uint64_t>(end_position);
    std::vector<PerfSageStateInterval> states;
    std::vector<PerfSageWakeInterval> wakes;
    std::vector<StreamMarker> markers;
    std::vector<PerfSageIndexEvent> events;
    std::vector<char> strings;
    std::unordered_map<std::string,std::uint64_t> interned;
    std::unordered_map<std::int64_t,std::pair<std::uint64_t,std::uint32_t>> thread_names;
    std::unordered_map<std::int64_t,std::int64_t> thread_processes;
    std::unordered_map<std::int64_t,bool> next_info_present;
    std::unordered_map<std::int64_t,ActiveState> active;
    std::unordered_map<std::int64_t,std::int64_t> running_cpu,last_cpu;
    std::unordered_map<std::int64_t,std::vector<std::size_t>> stacks;
    std::unordered_map<std::string,std::vector<std::size_t>> asynchronous;
    auto intern=[&](const char* data,std::size_t length) {
        std::string value(data,length);const auto found=interned.find(value);
        if (found!=interned.end()) return found->second;
        const auto offset=static_cast<std::uint64_t>(strings.size());
        strings.insert(strings.end(),value.begin(),value.end());interned.emplace(std::move(value),offset);return offset;
    };
    auto emit=[&](std::int64_t tid,std::int64_t stamp,std::uint32_t line) {
        const auto found=active.find(tid);if (found==active.end()) return;
        const auto& old=found->second;
        if (stamp>old.start_ns && old.state>=1 && old.state<=4)
            states.push_back({old.start_ns,stamp,tid,old.cpu,old.state,old.line,line});
    };
    auto change=[&](std::int64_t tid,std::int64_t stamp,std::uint32_t state,std::uint32_t line,std::int64_t cpu) {
        if (!tid) return;
        const auto found=active.find(tid);
        if (found!=active.end() && stamp<found->second.start_ns) {active.erase(found);++*quality_issues;}
        emit(tid,stamp,line);active[tid]={stamp,cpu,state,line};
    };
    std::string line;std::uint32_t line_number=0;
    while (std::getline(input,line)) {
        ++line_number;
        if (!line.empty() && line.back()=='\r') line.pop_back();
        if (line.size()>max_line_bytes) return 3;
        PerfSageTraceLine row{};row.line_number=line_number;
        if (!parse_header(line.data(),0,line.size(),row)) continue;
        ++*parsed_events;
        if (row.name_length) {
            const auto offset=intern(line.data()+row.name_start,static_cast<std::size_t>(row.name_length));
            thread_names[row.tid]={offset,static_cast<std::uint32_t>(row.name_length)};
        }
        const auto prefix_pid=header_tgid(line,row);
        const auto observed_pid=prefix_pid>0 ? prefix_pid :
            (row.semantic_status==1 && row.semantic_a>0 && row.semantic_c>0 &&
             (row.semantic_kind==MARKER_BEGIN || row.semantic_kind==MARKER_ASYNC_BEGIN)
                ? row.semantic_a : 0);
        if (row.tid>0 && observed_pid>0) {
            const auto previous=thread_processes.find(row.tid);
            if (previous==thread_processes.end() || previous->second!=observed_pid) {
                thread_processes[row.tid]=observed_pid;
                const auto body=std::string("pid=")+std::to_string(observed_pid);
                const auto kind=intern("__thread_process",16);
                const auto offset=intern(body.data(),body.size());
                events.push_back({row.timestamp_ns,row.tid,row.cpu,kind,offset,16,
                    static_cast<std::uint32_t>(body.size()),line_number,0});
            }
        }
        constexpr char clock_marker_prefix[]="trace_event_clock_sync:";
        constexpr char clock_kind[]="trace_event_clock_sync";
        const auto kind_a=static_cast<std::size_t>(row.kind_start);
        const auto kind_b=static_cast<std::size_t>(row.kind_start+row.kind_length);
        const bool marker_event=token_equals(line.data(),kind_a,kind_b,"print") ||
            token_equals(line.data(),kind_a,kind_b,"trace_marker") ||
            token_equals(line.data(),kind_a,kind_b,"tracing_mark_write") ||
            token_equals(line.data(),kind_a,kind_b,"tracing_mark_write_xacct") ||
            token_equals(line.data(),kind_a,kind_b,"xacct_tracing_mark_write");
        const bool clock_marker=marker_event && row.body_length>=sizeof(clock_marker_prefix)-1 &&
            std::memcmp(line.data()+row.body_start,clock_marker_prefix,sizeof(clock_marker_prefix)-1)==0;
        const bool async_endpoint=marker_event&&row.body_length>=2&&
            (line[row.body_start]=='S'||line[row.body_start]=='F')&&line[row.body_start+1]=='|';
        if (clock_marker || async_endpoint || indexed_resource_kind(line.data(),kind_a,kind_b)) {
            const auto kind_length=clock_marker ? sizeof(clock_kind)-1 : static_cast<std::size_t>(row.kind_length);
            const auto kind_offset=clock_marker ? intern(clock_kind,kind_length) : intern(line.data()+row.kind_start,kind_length);
            const auto body_offset=intern(line.data()+row.body_start,static_cast<std::size_t>(row.body_length));
            events.push_back({row.timestamp_ns,row.tid,row.cpu,kind_offset,body_offset,
                static_cast<std::uint32_t>(kind_length),static_cast<std::uint32_t>(row.body_length),
                line_number,0});
            if(async_endpoint) {
                constexpr char endpoint_kind[]="async_marker_endpoint";
                auto& event=events.back();event.kind_offset=intern(endpoint_kind,sizeof(endpoint_kind)-1);
                event.kind_length=sizeof(endpoint_kind)-1;
            }
        }
        const auto cpu_last=last_cpu.find(row.cpu);
        if (cpu_last!=last_cpu.end() && row.timestamp_ns<cpu_last->second) {
            ++*quality_issues;running_cpu.erase(row.cpu);
        }
        last_cpu[row.cpu]=row.timestamp_ns;
        if ((row.semantic_kind==SCHED_SWITCH || row.semantic_kind==SCHED_WAKEUP) && row.semantic_status!=1) {
            ++*quality_issues;if (row.semantic_kind==SCHED_SWITCH) running_cpu.erase(row.cpu);continue;
        }
        if (row.semantic_kind==SCHED_SWITCH) {
            const auto prev=row.semantic_a,nxt=row.semantic_b;
            const auto priority_kind=intern("__sched_priority",16);
            // Keep exact policy payloads, including unknown formats. A missing
            // snapshot after a known one is a barrier, not a carried policy.
            const auto info_offset=line.find("next_info=",row.body_start);
            const bool has_info=info_offset!=std::string::npos && info_offset<row.body_start+row.body_length;
            const auto previous_info=next_info_present.find(nxt);
            if (nxt && (has_info || (previous_info!=next_info_present.end() && previous_info->second))) {
                const auto policy_kind=intern("__sched_next_info",17);
                const auto policy_body=has_info ? std::string(line.data()+row.body_start,row.body_length) : std::string();
                const auto offset=intern(policy_body.data(),policy_body.size());
                events.push_back({row.timestamp_ns,nxt,row.cpu,policy_kind,offset,17,
                    static_cast<std::uint32_t>(policy_body.size()),line_number,0});
                next_info_present[nxt]=has_info;
            }
            if (prev && (row.semantic_flags&HAS_C)) {
                const auto body=std::string("priority=")+std::to_string(row.semantic_c);
                const auto body_offset=intern(body.data(),body.size());
                events.push_back({row.timestamp_ns,prev,row.cpu,priority_kind,body_offset,16,
                    static_cast<std::uint32_t>(body.size()),line_number,0});
            }
            if (nxt && (row.semantic_flags&HAS_D)) {
                const auto body=std::string("priority=")+std::to_string(row.semantic_d);
                const auto body_offset=intern(body.data(),body.size());
                events.push_back({row.timestamp_ns,nxt,row.cpu,priority_kind,body_offset,16,
                    static_cast<std::uint32_t>(body.size()),line_number,0});
            }
            const auto running=running_cpu.find(row.cpu);
            if (running!=running_cpu.end() && running->second!=prev) {
                ++*quality_issues;active.erase(prev);running_cpu.erase(running);
            }
            running_cpu[row.cpu]=nxt;
            const auto state=switched_state(row.prev_state);
            const auto previous=active.find(prev);
            if (previous!=active.end() && previous->second.state==1) change(prev,row.timestamp_ns,state,line_number,-1);
            else if (prev) active[prev]={row.timestamp_ns,-1,state,line_number};
            const auto before=active.find(nxt);
            if (before!=active.end() && (before->second.state==3 || before->second.state==4)) {
                ++*quality_issues;active.erase(before);
            }
            change(nxt,row.timestamp_ns,1,line_number,row.cpu);
        } else if (row.semantic_kind==SCHED_WAKEUP) {
            if ((row.semantic_flags&HAS_SUCCESS) && row.success==0) continue;
            const auto target=row.semantic_a;const auto before=active.find(target);
            const auto prior=before==active.end()?ActiveState{}:before->second;
            wakes.push_back({row.timestamp_ns,row.tid,target,
                (prior.state==3 || prior.state==4)?prior.start_ns:-1,prior.state,line_number,
                (prior.state==3 || prior.state==4)?prior.line:0,static_cast<std::uint32_t>(row.semantic_d)});
            if (before==active.end() || (prior.state!=1 && prior.state!=2))
                change(target,row.timestamp_ns,2,line_number,-1);
        }
        if (row.semantic_kind<MARKER_BEGIN || row.semantic_kind>MARKER_ASYNC_END) continue;
        if (row.semantic_status!=1) {++*quality_issues;stacks[row.tid].clear();continue;}
        if (row.semantic_kind==MARKER_BEGIN) {
            auto& stack=stacks[row.tid];
            if (stack.size()>=128) {++*quality_issues;stack.clear();continue;}
            const auto ignored=std::numeric_limits<std::size_t>::max();
            if (!row.semantic_c) {stack.push_back(ignored);continue;}
            const auto ancestor=std::find_if(stack.rbegin(),stack.rend(),[&](auto index){return index!=ignored;});
            const auto parent=ancestor==stack.rend()?-1:static_cast<std::int64_t>(*ancestor);
            const auto offset=intern(line.data()+row.semantic_b,static_cast<std::size_t>(row.semantic_c));
            markers.push_back({row.timestamp_ns,0,row.tid,0,parent,offset,
                static_cast<std::uint32_t>(row.semantic_c),line_number,0,0});
            stack.push_back(markers.size()-1);
        } else if (row.semantic_kind==MARKER_END) {
            auto& stack=stacks[row.tid];
            if (stack.empty()) {++*quality_issues;continue;}
            const auto index=stack.back();stack.pop_back();
            if (index==std::numeric_limits<std::size_t>::max()) continue;
            auto& span=markers[index];
            if (row.timestamp_ns<span.start_ns) {++*quality_issues;continue;}
            span.end_ns=row.timestamp_ns;span.finish_tid=row.tid;span.end_line=line_number;
        } else {
            std::string key=std::to_string(row.semantic_a);key.push_back('\0');
            key.append(line.data()+row.semantic_b,static_cast<std::size_t>(row.semantic_c));key.push_back('\0');
            key.append(line.data()+row.semantic_d,static_cast<std::size_t>(row.semantic_flags));
            if (row.semantic_kind==MARKER_ASYNC_BEGIN) {
                const auto offset=intern(line.data()+row.semantic_b,static_cast<std::size_t>(row.semantic_c));
                markers.push_back({row.timestamp_ns,0,row.tid,row.tid,-1,offset,
                    static_cast<std::uint32_t>(row.semantic_c),line_number,0,1});
                asynchronous[key].push_back(markers.size()-1);
            } else {
                auto& candidates=asynchronous[key];
                if (candidates.size()!=1) {++*quality_issues;candidates.clear();continue;}
                auto& span=markers[candidates.back()];candidates.clear();
                if (row.timestamp_ns<span.start_ns) {++*quality_issues;continue;}
                span.end_ns=row.timestamp_ns;span.finish_tid=row.tid;span.end_line=line_number;
            }
        }
    }
    std::vector<PerfSageIndexFunction> functions;functions.reserve(markers.size());
    std::vector<std::int64_t> remap(markers.size(),-1);
    for (std::size_t index=0;index<markers.size();++index) {
        const auto& marker=markers[index];if (marker.end_ns<=marker.start_ns) {++*quality_issues;continue;}
        remap[index]=static_cast<std::int64_t>(functions.size());
        functions.push_back({marker.start_ns,marker.end_ns,marker.owner_tid,marker.finish_tid,
            marker.parent_index,marker.name_offset,marker.name_length,marker.begin_line,marker.end_line,marker.flags});
    }
    for (auto& function:functions)
        function.parent_index=(function.parent_index>=0 && static_cast<std::size_t>(function.parent_index)<remap.size())
            ? remap[static_cast<std::size_t>(function.parent_index)]:-1;
    std::vector<PerfSageIndexThread> threads;threads.reserve(thread_names.size());
    for (const auto& item:thread_names) threads.push_back({item.first,item.second.first,item.second.second,0});
    std::sort(threads.begin(),threads.end(),[](const auto& left,const auto& right){return left.tid<right.tid;});
    const auto temporary=std::filesystem::u8path(std::string(output_utf8)+".tmp");
    std::ofstream output(temporary,std::ios::binary|std::ios::trunc);if (!output) return 7;
    PerfSageIndexHeader header{};std::memcpy(header.magic,"PSIDX02",7);header.version=2;
    header.header_size=sizeof(header);header.source_size=source_size;header.parsed_lines=line_number;
    header.parsed_events=*parsed_events;header.quality_issues=*quality_issues;output.seekp(sizeof(header));
    header.state_offset=static_cast<std::uint64_t>(output.tellp());header.state_count=states.size();
    if (!write_bytes(output,states.data(),states.size()*sizeof(states[0]))) return 7;
    header.wake_offset=static_cast<std::uint64_t>(output.tellp());header.wake_count=wakes.size();
    if (!write_bytes(output,wakes.data(),wakes.size()*sizeof(wakes[0]))) return 7;
    header.function_offset=static_cast<std::uint64_t>(output.tellp());header.function_count=functions.size();
    if (!write_bytes(output,functions.data(),functions.size()*sizeof(functions[0]))) return 7;
    header.event_offset=static_cast<std::uint64_t>(output.tellp());header.event_count=events.size();
    if (!write_bytes(output,events.data(),events.size()*sizeof(events[0]))) return 7;
    header.thread_offset=static_cast<std::uint64_t>(output.tellp());header.thread_count=threads.size();
    if (!write_bytes(output,threads.data(),threads.size()*sizeof(threads[0]))) return 7;
    header.string_offset=static_cast<std::uint64_t>(output.tellp());header.string_size=strings.size();
    if (!write_bytes(output,strings.data(),strings.size())) return 7;
    output.seekp(0);if (!write_bytes(output,&header,sizeof(header))) return 7;
    output.close();if (!output) return 7;
    std::error_code error;std::filesystem::remove(std::filesystem::u8path(output_utf8),error);error.clear();
    std::filesystem::rename(temporary,std::filesystem::u8path(output_utf8),error);
    return error ? 7:0;
}

// Aggregate a published compact index without reading the source Trace and
// without exporting millions of rows across the C++/Python boundary.
EXPORT int perfsage_index_summaries_alloc(const char* index_utf8,
        PerfSageThreadStateSummary** thread_output,std::size_t* thread_count,
        PerfSageEventKindSummary** event_output,std::size_t* event_count) {
    if (!index_utf8 || !thread_output || !thread_count || !event_output || !event_count) return 1;
    *thread_output=nullptr;*thread_count=0;*event_output=nullptr;*event_count=0;
    std::ifstream input(std::filesystem::u8path(index_utf8),std::ios::binary);
    if (!input) return 6;
    input.seekg(0,std::ios::end);const auto end_position=input.tellg();input.seekg(0,std::ios::beg);
    if (end_position<0 || static_cast<std::uint64_t>(end_position)<sizeof(PerfSageIndexHeader)) return 8;
    const auto file_size=static_cast<std::uint64_t>(end_position);
    PerfSageIndexHeader header{};
    input.read(reinterpret_cast<char*>(&header),sizeof(header));
    if (!input || std::memcmp(header.magic,"PSIDX02",7)!=0 || header.version!=2 ||
            header.header_size!=sizeof(header)) return 8;
    auto section_valid=[&](std::uint64_t offset,std::uint64_t count,std::uint64_t width) {
        return offset>=sizeof(header) && offset<=file_size && count<=(file_size-offset)/width;
    };
    if (!section_valid(header.state_offset,header.state_count,sizeof(PerfSageStateInterval)) ||
            !section_valid(header.event_offset,header.event_count,sizeof(PerfSageIndexEvent)) ||
            header.string_offset>file_size || header.string_size>file_size-header.string_offset) return 8;

    std::unordered_map<std::int64_t,PerfSageThreadStateSummary> threads;
    input.seekg(static_cast<std::streamoff>(header.state_offset));
    for (std::uint64_t index=0;index<header.state_count;++index) {
        PerfSageStateInterval row{};input.read(reinterpret_cast<char*>(&row),sizeof(row));if (!input) return 8;
        if (row.end_ns<=row.start_ns || row.state<1 || row.state>4) continue;
        auto& summary=threads[row.tid];summary.tid=row.tid;
        const auto duration=static_cast<std::uint64_t>(row.end_ns-row.start_ns);
        if (row.state==1) summary.running_ns+=duration;
        else if (row.state==2) summary.runnable_ns+=duration;
        else if (row.state==3) summary.sleep_ns+=duration;
        else summary.d_ns+=duration;
        ++summary.interval_count;
    }
    std::vector<PerfSageThreadStateSummary> thread_rows;thread_rows.reserve(threads.size());
    for (const auto& item:threads) thread_rows.push_back(item.second);
    std::sort(thread_rows.begin(),thread_rows.end(),[](const auto& left,const auto& right){return left.tid<right.tid;});

    struct EventAggregate {std::uint32_t length=0;std::uint64_t count=0;};
    std::unordered_map<std::uint64_t,EventAggregate> event_kinds;
    input.seekg(static_cast<std::streamoff>(header.event_offset));
    for (std::uint64_t index=0;index<header.event_count;++index) {
        PerfSageIndexEvent row{};input.read(reinterpret_cast<char*>(&row),sizeof(row));if (!input) return 8;
        if (row.kind_offset>header.string_size || row.kind_length>header.string_size-row.kind_offset) return 8;
        auto& summary=event_kinds[row.kind_offset];summary.length=row.kind_length;++summary.count;
    }
    std::vector<PerfSageEventKindSummary> event_rows;event_rows.reserve(event_kinds.size());
    for (const auto& item:event_kinds)
        event_rows.push_back({item.first,item.second.length,0,item.second.count});
    std::sort(event_rows.begin(),event_rows.end(),[](const auto& left,const auto& right){
        return left.kind_offset<right.kind_offset;
    });

    if (!thread_rows.empty()) {
        const auto bytes=thread_rows.size()*sizeof(thread_rows[0]);
        *thread_output=static_cast<PerfSageThreadStateSummary*>(std::malloc(bytes));
        if (!*thread_output) return 4;
        std::memcpy(*thread_output,thread_rows.data(),bytes);*thread_count=thread_rows.size();
    }
    if (!event_rows.empty()) {
        const auto bytes=event_rows.size()*sizeof(event_rows[0]);
        *event_output=static_cast<PerfSageEventKindSummary*>(std::malloc(bytes));
        if (!*event_output) {std::free(*thread_output);*thread_output=nullptr;*thread_count=0;return 4;}
        std::memcpy(*event_output,event_rows.data(),bytes);*event_count=event_rows.size();
    }
    return 0;
}

// Return one row per interned function name.  Python classifies this small
// catalog using pluggable domain rules; C++ remains unaware of Android frame,
// startup or any future analysis vocabulary.
EXPORT int perfsage_index_function_catalog_alloc(const char* index_utf8,
        PerfSageFunctionNameSummary** output,std::size_t* output_count) {
    if (!index_utf8 || !output || !output_count) return 1;
    *output=nullptr;*output_count=0;
    std::ifstream input(std::filesystem::u8path(index_utf8),std::ios::binary);if (!input) return 6;
    input.seekg(0,std::ios::end);const auto end_position=input.tellg();input.seekg(0,std::ios::beg);
    if (end_position<0 || static_cast<std::uint64_t>(end_position)<sizeof(PerfSageIndexHeader)) return 8;
    const auto file_size=static_cast<std::uint64_t>(end_position);PerfSageIndexHeader header{};
    input.read(reinterpret_cast<char*>(&header),sizeof(header));
    if (!input || std::memcmp(header.magic,"PSIDX02",7)!=0 || header.version!=2 ||
            header.header_size!=sizeof(header) || header.function_offset>file_size ||
            header.function_count>(file_size-header.function_offset)/sizeof(PerfSageIndexFunction) ||
            header.string_offset>file_size || header.string_size>file_size-header.string_offset) return 8;
    std::unordered_map<std::uint64_t,PerfSageFunctionNameSummary> summaries;
    input.seekg(static_cast<std::streamoff>(header.function_offset));
    for (std::uint64_t index=0;index<header.function_count;++index) {
        PerfSageIndexFunction row{};input.read(reinterpret_cast<char*>(&row),sizeof(row));if (!input) return 8;
        if (row.name_offset>header.string_size || row.name_length>header.string_size-row.name_offset ||
                row.end_ns<=row.start_ns) continue;
        const auto duration=static_cast<std::uint64_t>(row.end_ns-row.start_ns);
        auto found=summaries.find(row.name_offset);
        if (found==summaries.end()) {
            PerfSageFunctionNameSummary summary{};summary.name_offset=row.name_offset;
            summary.name_length=row.name_length;summary.count=1;summary.total_duration_ns=duration;
            summary.max_duration_ns=duration;summary.first_start_ns=row.start_ns;summary.last_end_ns=row.end_ns;
            summaries.emplace(row.name_offset,summary);
        } else {
            auto& summary=found->second;++summary.count;summary.total_duration_ns+=duration;
            summary.max_duration_ns=std::max(summary.max_duration_ns,duration);
            summary.first_start_ns=std::min(summary.first_start_ns,row.start_ns);
            summary.last_end_ns=std::max(summary.last_end_ns,row.end_ns);
        }
    }
    std::vector<PerfSageFunctionNameSummary> rows;rows.reserve(summaries.size());
    for (const auto& item:summaries) rows.push_back(item.second);
    std::sort(rows.begin(),rows.end(),[](const auto& left,const auto& right){return left.name_offset<right.name_offset;});
    if (rows.empty()) return 0;
    const auto bytes=rows.size()*sizeof(rows[0]);*output=static_cast<PerfSageFunctionNameSummary*>(std::malloc(bytes));
    if (!*output) return 4;
    std::memcpy(*output,rows.data(),bytes);*output_count=rows.size();return 0;
}

// Materialize only records whose interned name was selected by Python.  When
// no names are selected, a bounded longest-duration fallback is supported.
EXPORT int perfsage_index_select_functions_alloc(const char* index_utf8,
        const std::uint64_t* name_offsets,std::size_t name_count,std::size_t fallback_limit,
        PerfSageFunctionCandidate** output,std::size_t* output_count) {
    if (!index_utf8 || !output || !output_count || (name_count && !name_offsets)) return 1;
    *output=nullptr;*output_count=0;
    std::ifstream input(std::filesystem::u8path(index_utf8),std::ios::binary);if (!input) return 6;
    input.seekg(0,std::ios::end);const auto end_position=input.tellg();input.seekg(0,std::ios::beg);
    if (end_position<0 || static_cast<std::uint64_t>(end_position)<sizeof(PerfSageIndexHeader)) return 8;
    const auto file_size=static_cast<std::uint64_t>(end_position);PerfSageIndexHeader header{};
    input.read(reinterpret_cast<char*>(&header),sizeof(header));
    if (!input || std::memcmp(header.magic,"PSIDX02",7)!=0 || header.version!=2 ||
            header.header_size!=sizeof(header) || header.function_offset>file_size ||
            header.function_count>(file_size-header.function_offset)/sizeof(PerfSageIndexFunction)) return 8;
    std::unordered_set<std::uint64_t> selected;
    for (std::size_t index=0;index<name_count;++index) selected.insert(name_offsets[index]);
    std::vector<PerfSageFunctionCandidate> rows;
    if (!selected.empty()) rows.reserve(std::min<std::uint64_t>(header.function_count,65536));
    else rows.reserve(std::min<std::uint64_t>(header.function_count,fallback_limit));
    input.seekg(static_cast<std::streamoff>(header.function_offset));
    for (std::uint64_t index=0;index<header.function_count;++index) {
        PerfSageIndexFunction row{};input.read(reinterpret_cast<char*>(&row),sizeof(row));if (!input) return 8;
        if (row.end_ns<=row.start_ns) continue;
        PerfSageFunctionCandidate candidate{index,row.start_ns,row.end_ns,row.owner_tid,row.finish_tid,
            row.parent_index,row.name_offset,row.name_length,row.begin_line,row.end_line,row.flags};
        if (!selected.empty()) {
            if (selected.find(row.name_offset)!=selected.end()) rows.push_back(candidate);
        } else if (fallback_limit) {
            rows.push_back(candidate);
            std::sort(rows.begin(),rows.end(),[](const auto& left,const auto& right){
                const auto left_duration=left.end_ns-left.start_ns,right_duration=right.end_ns-right.start_ns;
                return left_duration>right_duration || (left_duration==right_duration && left.function_index<right.function_index);
            });
            if (rows.size()>fallback_limit) rows.pop_back();
        }
    }
    std::sort(rows.begin(),rows.end(),[](const auto& left,const auto& right){return left.function_index<right.function_index;});
    if (rows.empty()) return 0;
    const auto bytes=rows.size()*sizeof(rows[0]);*output=static_cast<PerfSageFunctionCandidate*>(std::malloc(bytes));
    if (!*output) return 4;
    std::memcpy(*output,rows.data(),bytes);*output_count=rows.size();return 0;
}

// Recognize only the fixed ftrace layouts. Other layouts still go through
// the general semantic checks and the quoted/multiword field parser.
static bool canonical_schedule(std::string_view kind,std::string_view body,perfsage::facts::SchedulerPayload& out) {
    const bool sw=kind=="sched_switch";
    if(!sw&&kind!="sched_wakeup"&&kind!="sched_wakeup_new"&&kind!="sched_waking")return false;
    auto take=[&](std::string_view prefix,std::string_view& value) {
        if(body.substr(0,prefix.size())!=prefix)return false;
        body.remove_prefix(prefix.size());
        if(body.empty()||body.front()=='"'||body.front()=='\'')return false;
        std::size_t n=0;
        while(n<body.size()&&!trace_space(body[n]))++n;
        value=body.substr(0,n);body.remove_prefix(n);
        return n!=0;
    };
    auto integer=[&](std::string_view prefix,std::int64_t& value,bool priority=false) {
        std::string_view token;
        return take(prefix,token)&&(priority?signed_number:number)(token.data(),0,token.size(),value);
    };
    std::string_view before,after,state,info;
    std::int64_t prev=0,next=0,pp=0,np=0;
    if(sw) {
        if(!take("prev_comm=",before)||!integer(" prev_pid=",prev)||!integer(" prev_prio=",pp,true)||
           !take(" prev_state=",state)||!state_code(state.data(),0,state.size())||
           !take(" ==> next_comm=",after)||!integer(" next_pid=",next)||!integer(" next_prio=",np,true)||
           (!body.empty()&&!take(" next_info=",info))||!body.empty())return false;
    } else {
        std::int64_t cpu=0;
        if(!take("comm=",after)||!integer(" pid=",next)||!integer(" prio=",np,true)||
           !integer(" target_cpu=",cpu)||!body.empty())return false;
    }
    out.prev=prev;out.next=next;
    if(sw)out.prev_priority=pp;else out.prev_priority.reset();
    out.next_priority=np;out.pstate.reset();out.success.reset();
    out.prev_comm.assign(before);out.next_comm.assign(after);out.has_next_comm=true;
    out.state.assign(state);out.next_info.assign(info);out.has_next_info=!info.empty();
    return true;
}

int perfsage::facts::lex_fact_line(std::string_view line,PerfSageTraceLine& row,std::size_t& required,
                                   SchedulerPayload* decoded,bool& typed) {
    typed=false;
    const auto* data=line.data();
    if(!valid_utf8_without_nul(data,line.size()))return 5;
    const auto end=line.size()-(!line.empty()&&line.back()=='\r');
    std::size_t a=0,b=end;trim(data,a,b);
    if(a==b){required=0;return 0;}
    required=1;row.line_length=end;row.line_number=1;
    if(!parse_header(data,0,end,row,false)) {
        if(is_ftrace_metadata(line.substr(a,b-a)))required=0;
        return 0;
    }
    // Builder reads markers from the original body. Only the scheduler
    // damage status is consumed from the semantic columns on this path.
    typed=decoded&&canonical_schedule(line.substr(row.kind_start,row.kind_length),
                                      line.substr(row.body_start,row.body_length),*decoded);
    if(!typed)parse_scheduler_fields(data,row.kind_start,row.kind_start+row.kind_length,
                                    row.body_start,row.body_start+row.body_length,row);
    return 0;
}

EXPORT int perfsage_trace_lexer_abi() { return 3; }

EXPORT int perfsage_lex_ftrace(const char* data,std::size_t size,PerfSageTraceLine* output,
                               std::size_t capacity,std::size_t max_line_bytes,std::size_t* required) {
    if (!data || !required) return 1;
    // Full text acquisition passes one physical line at a time. Keep scan_rows'
    // validation order and write ordinary events directly into the caller's row.
    if (!std::memchr(data,'\n',size)) {
        if (!valid_utf8_without_nul(data,size)) return 5;
        const auto end=size-(size && data[size-1]=='\r');
        if (end>max_line_bytes) return 3;
        std::size_t a=0,b=end;trim(data,a,b);
        if (a==b) {*required=0;return 0;}
        // An event name can look like metadata. Parse it before deciding to
        // omit the line, without touching output for actual metadata.
        const bool metadata=is_ftrace_metadata(std::string_view(data+a,b-a));
        PerfSageTraceLine scratch;
        auto& row=output && capacity && !metadata ? *output : scratch;
        row={};row.line_length=end;row.line_number=1;
        if (!parse_header(data,0,end,row) && metadata) {*required=0;return 0;}
        *required=1;
        if (metadata && capacity && output) *output=row;
        return capacity?0:2;
    }
    std::vector<PerfSageTraceLine> rows;const auto code=scan_rows(data,size,max_line_bytes,rows);
    if (code) return code;
    *required=rows.size();const auto copied=std::min(capacity,rows.size());
    if (copied && output) std::memcpy(output,rows.data(),copied*sizeof(PerfSageTraceLine));
    return rows.size()>capacity ? 2:0;
}

// Same bounded header grammar and row layout, without payload semantics.
// Retained rows decode their payload using these offsets, without reparsing headers.
EXPORT int perfsage_lex_ftrace_headers(const char* data,std::size_t size,PerfSageTraceLine* output,
                               std::size_t capacity,std::size_t max_line_bytes,std::size_t* required) {
    if(!data||!required)return 1;
    if(!std::memchr(data,'\n',size)) {
        if(size>max_line_bytes)return 3;
        std::size_t a=0,b=size;if(b&&data[b-1]=='\r')--b;trim(data,a,b);
        if(a==b){*required=0;return 0;}
        PerfSageTraceLine row{};row.line_length=b;row.line_number=1;
        parse_header(data,0,b,row,false);
        if(!row.valid&&is_ftrace_metadata(std::string_view(data+a,b-a))){*required=0;return 0;}
        if(!valid_utf8_without_nul(data,row.valid?std::size_t(row.body_start):b))return 5;
        *required=1;if(capacity&&output)*output=row;
        return capacity?0:2;
    }
    std::vector<PerfSageTraceLine> rows;const auto code=scan_rows(data,size,max_line_bytes,rows,true);
    if(code)return code;
    *required=rows.size();const auto copied=std::min(capacity,rows.size());
    if(copied&&output)std::memcpy(output,rows.data(),copied*sizeof(PerfSageTraceLine));
    return rows.size()>capacity?2:0;
}

// Internal acquisition companion to the header scan. Only scheduler integrity
// fields are consumed from lexer semantics by Builder; marker bodies are parsed
// once by Builder's shared marker implementation instead of here as well.
EXPORT int perfsage_decode_ftrace_payload(const char* data,std::size_t size,PerfSageTraceLine* row) {
    if(!data||!row||!row->valid||row->body_start>size||row->body_length>size-row->body_start||
       row->kind_start>row->body_start||row->kind_length>row->body_start-row->kind_start)return 1;
    if(!valid_utf8_without_nul(data+row->body_start,std::size_t(row->body_length)))return 5;
    row->semantic_a=row->semantic_b=row->semantic_c=row->semantic_d=0;
    row->semantic_kind=row->semantic_status=row->prev_state=row->success=0;row->semantic_flags=0;
    parse_scheduler_fields(data,std::size_t(row->kind_start),std::size_t(row->kind_start+row->kind_length),
        std::size_t(row->body_start),std::size_t(row->body_start+row->body_length),*row);
    return 0;
}

bool perfsage::unit::write_summary_text_index(const char* data,std::uint64_t size,std::ostream& output,
        const std::function<bool(std::uintmax_t)>& reserve,const std::uint32_t* cancelled) {
    std::uint64_t start=0,number=0;
    std::array<SummaryTextRow,1024> pending;
    std::size_t used=0;
    const auto flush=[&] {
        const auto bytes=used*sizeof(SummaryTextRow);
        if(!reserve(bytes))return false;
        output.write(reinterpret_cast<const char*>(pending.data()),std::streamsize(bytes));
        if(!output)throw std::runtime_error("summary ftrace index write failed");
        used=0;
        return true;
    };
    while(start<size) {
        if((number++&4095u)==0&&cancelled&&*cancelled)throw std::runtime_error("summary ftrace index cancelled");
        const auto* line=data+start;
        const auto* newline=static_cast<const char*>(std::memchr(line,'\n',std::size_t(size-start)));
        const auto* end=newline?newline:data+size;
        const auto length=std::size_t(end-line);
        if(length>(std::numeric_limits<std::uint32_t>::max)())return false;
        std::size_t a=0,b=length;
        if(b&&line[b-1]=='\r')--b;
        const auto content_size=b;
        trim(line,a,b);
        PerfSageTraceLine parsed{};
        SummaryTextRow record{};
        record.next_offset=std::uint64_t(end-data)+(newline?1:0);
        record.event=parse_header(line,0,content_size,parsed,false);
        record.reported=record.event||(a<b&&!is_ftrace_metadata(std::string_view(line+a,b-a)));
        const auto header_size=record.event?std::size_t(parsed.body_start):content_size;
        record.header_invalid=record.reported&&!valid_utf8_without_nul(line,header_size);
        record.fully_invalid=record.reported?record.header_invalid:!valid_utf8_without_nul(line,content_size);
        if(record.event) {
            record.timestamp_ns=parsed.timestamp_ns;record.tid=parsed.tid;record.cpu=parsed.cpu;
            record.name_start=std::uint32_t(parsed.name_start);record.name_length=std::uint32_t(parsed.name_length);
            record.kind_start=std::uint32_t(parsed.kind_start);record.kind_length=std::uint32_t(parsed.kind_length);
            record.body_start=std::uint32_t(parsed.body_start);record.body_length=std::uint32_t(parsed.body_length);
            record.payload_invalid=perfsage_decode_ftrace_payload(line,content_size,&parsed)!=0;
            record.scheduler_status=std::uint8_t(parsed.semantic_status);
            record.fully_invalid=record.fully_invalid||record.payload_invalid;
        }
        pending[used++]=record;
        if(used==pending.size()&&!flush())return false;
        start=record.next_offset;
    }
    return used==0||flush();
}

// Single-scan ownership-explicit form. Memory is released by perfsage_free,
// exported from the companion interval translation unit in the same library.
EXPORT int perfsage_lex_ftrace_alloc(const char* data,std::size_t size,std::size_t max_line_bytes,
                                     PerfSageTraceLine** output,std::size_t* required) {
    if (!data || !output || !required) return 1;
    *output=nullptr;*required=0;std::vector<PerfSageTraceLine> rows;
    const auto code=scan_rows(data,size,max_line_bytes,rows);if (code) return code;
    *required=rows.size();if (rows.empty()) return 0;
    const auto bytes=rows.size()*sizeof(PerfSageTraceLine);
    auto* memory=static_cast<PerfSageTraceLine*>(std::malloc(bytes));
    if (!memory) return 4;
    std::memcpy(memory,rows.data(),bytes);*output=memory;return 0;
}

// Build normalized scheduler facts in one native pass.  Status is 1 when the
// result is authoritative for the admitted rows, 2 when Python must apply its
// detailed integrity barriers, and 3 for a CPU clock regression.  Returned
// buffers are owned by the caller and released with perfsage_free.
EXPORT int perfsage_scheduler_facts_alloc(const char* data,std::size_t size,std::size_t max_line_bytes,
        PerfSageStateInterval** state_output,std::size_t* state_count,
        PerfSageWakeInterval** wake_output,std::size_t* wake_count,std::uint32_t* status) {
    if (!data || !state_output || !state_count || !wake_output || !wake_count || !status) return 1;
    *state_output=nullptr;*wake_output=nullptr;*state_count=0;*wake_count=0;*status=0;
    std::vector<PerfSageTraceLine> rows;const auto scan=scan_rows(data,size,max_line_bytes,rows);
    if (scan) return scan;
    std::vector<PerfSageStateInterval> states;std::vector<PerfSageWakeInterval> wakes;
    *status=static_cast<std::uint32_t>(scheduler_facts(rows,states,wakes));
    if (*status!=1) return 0;
    if (!states.empty()) {
        const auto bytes=states.size()*sizeof(PerfSageStateInterval);
        auto* memory=static_cast<PerfSageStateInterval*>(std::malloc(bytes));if (!memory) return 4;
        std::memcpy(memory,states.data(),bytes);*state_output=memory;*state_count=states.size();
    }
    if (!wakes.empty()) {
        const auto bytes=wakes.size()*sizeof(PerfSageWakeInterval);
        auto* memory=static_cast<PerfSageWakeInterval*>(std::malloc(bytes));
        if (!memory) {std::free(*state_output);*state_output=nullptr;*state_count=0;return 4;}
        std::memcpy(memory,wakes.data(),bytes);*wake_output=memory;*wake_count=wakes.size();
    }
    return 0;
}

// Combined entry point used by workbench: one native scan produces both the
// physical/header rows and normalized scheduler facts.  This avoids paying a
// second scan merely to accelerate the Python state machine.
EXPORT int perfsage_extract_ftrace_alloc(const char* data,std::size_t size,std::size_t max_line_bytes,
        PerfSageTraceLine** row_output,std::size_t* row_count,
        PerfSageStateInterval** state_output,std::size_t* state_count,
        PerfSageWakeInterval** wake_output,std::size_t* wake_count,std::uint32_t* scheduler_status,
        PerfSageFunctionInterval** function_output,std::size_t* function_count,std::uint32_t* marker_status) {
    if (!data || !row_output || !row_count || !state_output || !state_count ||
            !wake_output || !wake_count || !scheduler_status || !function_output ||
            !function_count || !marker_status) return 1;
    *row_output=nullptr;*state_output=nullptr;*wake_output=nullptr;*function_output=nullptr;
    *row_count=0;*state_count=0;*wake_count=0;*function_count=0;*scheduler_status=0;*marker_status=0;
    std::vector<PerfSageTraceLine> rows;const auto scan=scan_rows(data,size,max_line_bytes,rows);
    if (scan) return scan;
    if (!rows.empty()) {
        const auto bytes=rows.size()*sizeof(PerfSageTraceLine);
        auto* memory=static_cast<PerfSageTraceLine*>(std::malloc(bytes));if (!memory) return 4;
        std::memcpy(memory,rows.data(),bytes);*row_output=memory;*row_count=rows.size();
    }
    std::vector<PerfSageStateInterval> states;std::vector<PerfSageWakeInterval> wakes;
    *scheduler_status=static_cast<std::uint32_t>(scheduler_facts(rows,states,wakes));
    if (*scheduler_status==1 && !states.empty()) {
        const auto bytes=states.size()*sizeof(PerfSageStateInterval);
        auto* memory=static_cast<PerfSageStateInterval*>(std::malloc(bytes));
        if (!memory) {std::free(*row_output);*row_output=nullptr;*row_count=0;return 4;}
        std::memcpy(memory,states.data(),bytes);*state_output=memory;*state_count=states.size();
    }
    if (*scheduler_status==1 && !wakes.empty()) {
        const auto bytes=wakes.size()*sizeof(PerfSageWakeInterval);
        auto* memory=static_cast<PerfSageWakeInterval*>(std::malloc(bytes));
        if (!memory) {
            std::free(*row_output);std::free(*state_output);*row_output=nullptr;*state_output=nullptr;
            *row_count=0;*state_count=0;return 4;
        }
        std::memcpy(memory,wakes.data(),bytes);*wake_output=memory;*wake_count=wakes.size();
    }
    std::vector<PerfSageFunctionInterval> functions;
    *marker_status=static_cast<std::uint32_t>(marker_facts(data,rows,functions));
    if (*marker_status==1 && !functions.empty()) {
        const auto bytes=functions.size()*sizeof(PerfSageFunctionInterval);
        auto* memory=static_cast<PerfSageFunctionInterval*>(std::malloc(bytes));
        if (!memory) {
            std::free(*row_output);std::free(*state_output);std::free(*wake_output);
            *row_output=nullptr;*state_output=nullptr;*wake_output=nullptr;
            *row_count=0;*state_count=0;*wake_count=0;return 4;
        }
        std::memcpy(memory,functions.data(),bytes);*function_output=memory;*function_count=functions.size();
    }
    return 0;
}

static thread_local std::string ftrace_export_error;
EXPORT int perfsage_ftrace_text_export_abi() noexcept {return 1;}
EXPORT const char* perfsage_ftrace_text_export_error() noexcept {return ftrace_export_error.c_str();}
template<typename NextLine>
static int export_ftrace_lines(const char* source,const char* const* destinations,
        const std::int64_t* windows,std::size_t count,std::size_t output_count,
        std::uint64_t max_input,std::uint64_t max_events,std::uint64_t max_line,std::uint64_t max_output,
        const std::uint32_t* cancelled,std::uint64_t* stats,int* statuses,NextLine next_line,
        std::uint64_t* order_proven=nullptr) {
    if(!stats||!max_input||!max_events||!max_line)throw std::invalid_argument("invalid ftrace text export request");
    perfsage::TraceExportOutputs outputs(source,destinations,windows,count,output_count,max_output);
    std::string_view line;
    bool header=true;
    std::uint64_t scanned=0,unknown=0;
    std::int64_t last_stamp=-1;
    bool sorted=true;
    std::vector<std::size_t> last_selected;
    const perfsage::unit::SummaryTextRow* saved=nullptr;
    while(next_line(line,saved)) {
        if(cancelled&&*cancelled){ftrace_export_error="ftrace export cancelled";return 5;}
        if(line.size()>max_line){ftrace_export_error="ftrace line budget exceeded";return 3;}
        if(scanned++==0 && line.rfind("# tracer",0)!=0)
            for(std::size_t i=0;i<output_count;++i)outputs.write(i,"# tracer: nop\n");
        PerfSageTraceLine row{};
        const bool event=saved?saved->event!=0:parse_header(line.data(),0,line.size(),row,false);
        if(event) {
            const auto stamp=saved?saved->timestamp_ns:row.timestamp_ns;
            if(order_proven) {
                sorted=sorted&&last_stamp<=stamp;
                last_stamp=stamp;
            }
            header=false;
            last_selected.clear();
            outputs.selected(stamp,[&](std::size_t index) {
                auto& output=outputs.rows[index];
                if(++output.stats[1]>max_events){output.fail(3,"selected event budget exceeded");return;}
                if(outputs.write(index,line,true)) {
                    ++output.stats[2];
                    last_selected.push_back(index);
                }
            });
        } else {
            std::size_t left=0,right=line.size();
            trim(line.data(),left,right);
            if(is_ftrace_metadata(line.substr(left,right-left))) {
                if(header) {
                    for(std::size_t i=0;i<output_count;++i)outputs.write(i,line,true);
                } else {
                    for(const auto index:last_selected)outputs.write(index,line,true);
                }
            } else if(left<right)++unknown;
        }
        if(!statuses&&outputs.rows.front().status)break;
    }
    for(auto& output:outputs.rows)output.stats[3]=unknown;
    const auto result=outputs.finish(scanned,stats,statuses,ftrace_export_error);
    if(order_proven)*order_proven=!result&&sorted&&!unknown&&last_stamp>=0;
    return result;
}

static int export_ftrace_file(const char* source,const char* const* destinations,
        const std::int64_t* windows,std::size_t count,std::size_t output_count,
        std::uint64_t max_input,std::uint64_t max_events,std::uint64_t max_line,std::uint64_t max_output,
        const std::uint32_t* cancelled,std::uint64_t* stats,int* statuses,std::uint64_t* order_proven=nullptr) noexcept {
    ftrace_export_error.clear();
    try {
        if(!source)throw std::invalid_argument("invalid ftrace text export request");
        const auto path=perfsage::native_io_path(source);
        if(std::filesystem::file_size(path)>max_input){ftrace_export_error="input byte budget exceeded";return 3;}
        std::ifstream input(path,std::ios::binary);
        if(!input){ftrace_export_error="cannot open ftrace export input/output";return 6;}
        std::string buffer;
        const auto code=export_ftrace_lines(source,destinations,windows,count,output_count,max_input,max_events,max_line,max_output,
            cancelled,stats,statuses,[&](std::string_view& line,const perfsage::unit::SummaryTextRow*&){
                if(!std::getline(input,buffer))return false;
                line=buffer;return true;
            },order_proven);
        if(!code&&input.bad()){ftrace_export_error="ftrace input read failed";return 6;}
        return code;
    } catch(const std::bad_alloc&) {ftrace_export_error="allocation failed";return 4;}
      catch(const std::exception& error) {ftrace_export_error=error.what();return 2;}
      catch(...) {ftrace_export_error="unknown ftrace export error";return 2;}
}

// The caller supplies an order proof from a successful full export of the
// same file identity. Only touch the header, probes and the selected interval.
EXPORT int perfsage_ftrace_export_text_windowed(const char* source,const char* destination,
        const std::int64_t* windows,std::size_t count,std::uint64_t max_input,
        std::uint64_t max_events,std::uint64_t max_line,std::uint64_t max_output,
        const std::uint32_t* cancelled,std::uint64_t* stats,std::uint64_t* order) noexcept {
    if(!order||!windows||count!=1)return 1;
    if(!order[0])return export_ftrace_file(source,&destination,windows,count,1,max_input,max_events,max_line,
        max_output,cancelled,stats,nullptr,order);
    ftrace_export_error.clear();
    try {
        const perfsage::MappedInput mapped(source,max_input);
        const auto* current=reinterpret_cast<const char*>(mapped.data);
        const auto* end=current+mapped.size;
        bool header=true,done=false;
        const auto read_line=[&](const char*& cursor) {
            const auto* newline=static_cast<const char*>(std::memchr(cursor,'\n',std::size_t(end-cursor)));
            const auto* stop=newline?newline:end;
            const std::string_view line(cursor,std::size_t(stop-cursor));
            cursor=newline?stop+1:stop;
            order[1]+=line.size()+(newline!=nullptr);
            return line;
        };
        return export_ftrace_lines(source,&destination,windows,count,1,max_input,max_events,max_line,max_output,
            cancelled,stats,nullptr,[&](std::string_view& line,const perfsage::unit::SummaryTextRow*&) {
                if(current==end||done)return false;
                line=read_line(current);
                PerfSageTraceLine row{};
                if(!parse_header(line.data(),0,line.size(),row,false))return true;
                if(!header)return row.timestamp_ns<windows[1];
                header=false;
                done=row.timestamp_ns>=windows[1];
                if(row.timestamp_ns>=windows[0])return true;
                const auto started=std::chrono::steady_clock::now();
                const auto* low=current;
                const auto* high=end;
                while(high-low>128*1024&&!(cancelled&&*cancelled)) {
                    const auto* probe=low+(high-low)/2;
                    read_line(probe); // Start at the next physical line.
                    bool narrowed=false;
                    while(probe<high&&!(cancelled&&*cancelled)) {
                        const auto* offset=probe;
                        const auto candidate=read_line(probe);
                        if(!parse_header(candidate.data(),0,candidate.size(),row,false))continue;
                        if(row.timestamp_ns<windows[0])low=probe;
                        else high=offset;
                        narrowed=true;
                        break;
                    }
                    if(!narrowed)break;
                }
                current=low;
                order[2]=std::chrono::duration_cast<std::chrono::microseconds>(
                    std::chrono::steady_clock::now()-started).count();
                return true;
            });
    } catch(const std::exception& error) {ftrace_export_error=error.what();return 2;}
      catch(...) {ftrace_export_error="unknown ftrace window export error";return 2;}
}

EXPORT int perfsage_ftrace_export_text(const char* source,const char* destination,
        const std::int64_t* windows,std::size_t count,std::uint64_t max_input,
        std::uint64_t max_events,std::uint64_t max_line,std::uint64_t max_output,
        const std::uint32_t* cancelled,std::uint64_t* stats) noexcept {
    return export_ftrace_file(source,&destination,windows,count,1,max_input,max_events,max_line,max_output,cancelled,stats,nullptr);
}

EXPORT int perfsage_ftrace_export_text_batch(const char* source,const char* const* destinations,
        const std::int64_t* windows,std::size_t count,std::uint64_t max_input,
        std::uint64_t max_events,std::uint64_t max_line,std::uint64_t max_output,
        const std::uint32_t* cancelled,std::uint64_t* stats,int* statuses) noexcept {
    if(!statuses){ftrace_export_error="missing batch export statuses";return 2;}
    return export_ftrace_file(source,destinations,windows,count,count,max_input,max_events,max_line,max_output,cancelled,stats,statuses);
}

EXPORT int perfsage_summary_export_ftrace(void* owner,const char* source_json,const char* destination,
        const std::int64_t* windows,std::size_t count,std::uint64_t max_input,
        std::uint64_t max_events,std::uint64_t max_line,std::uint64_t max_output,
        const std::uint32_t* cancelled,std::uint64_t* stats) noexcept {
    ftrace_export_error.clear();
    try {
        if(!owner||!source_json)throw std::invalid_argument("summary ftrace export requires a source session");
        auto source=perfsage::unit::parse_json(source_json);
        const auto path=source.at("path").text();
        auto& cache=*static_cast<perfsage::unit::SummaryFactCache*>(owner);
        const perfsage::MappedInput mapped(cache.open_input(path,source),max_input);
        if(cancelled&&*cancelled){ftrace_export_error="ftrace export cancelled";return 5;}
        const auto raw_index=cache.text_index(path,source,mapped,cancelled);
        std::unique_ptr<perfsage::unit::SummaryTextCursor> indexed;
        if(!raw_index.empty())indexed=std::make_unique<perfsage::unit::SummaryTextCursor>(raw_index);
        const auto* current=reinterpret_cast<const char*>(mapped.data);
        const auto* end=current+mapped.size;
        return export_ftrace_lines(path.c_str(),&destination,windows,count,1,max_input,max_events,max_line,max_output,
            cancelled,stats,nullptr,[&](std::string_view& line,const perfsage::unit::SummaryTextRow*& saved){
                if(current==end)return false;
                if(indexed) {
                    const auto& record=indexed->next();
                    const auto* next=reinterpret_cast<const char*>(mapped.data)+record.next_offset;
                    line=std::string_view(current,std::size_t(next-current)-(next[-1]=='\n'));
                    current=next;saved=&record;
                    return true;
                }
                const auto* newline=static_cast<const char*>(std::memchr(current,'\n',std::size_t(end-current)));
                const auto* next=newline?newline:end;
                line=std::string_view(current,std::size_t(next-current));
                current=next==end?end:next+1;
                return true;
            });
    } catch(const perfsage::InputSizeLimitExceeded& error){ftrace_export_error=error.what();return 3;}
      catch(const std::bad_alloc&) {ftrace_export_error="allocation failed";return 4;}
      catch(const std::exception& error) {ftrace_export_error=error.what();return cancelled&&*cancelled?5:2;}
      catch(...) {ftrace_export_error="unknown ftrace export error";return 2;}
}
