// HiTrace raw-page decoding only. Analysis semantics remain in the fact builder.
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <iomanip>
#include <limits>
#include <queue>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>
#include <vector>
#include <memory>
#include <optional>
#include <atomic>
#include <charconv>
#include <string_view>
#include "trace_time.h"
#include "fact_store.h"
#include "lock_owner_resolution.h"
#include "trace_source_metadata.h"
#include "event_decode_registry.h"
#include "mapped_input.h"
#include "window_source_index.h"
#include "analysis_unit_contract.h"
#include "unit_json.h"
#include "sys_text_export.h"
#include "trace_export_outputs.h"
#include <fstream>
#include <locale>
#ifdef _WIN32
#define SYS_API extern "C" __declspec(dllexport)
#else
#define SYS_API extern "C" __attribute__((visibility("default")))
#endif

struct SysField { const char* name; std::int64_t offset,size; std::uint32_t flags; };
struct SysSegment { std::uint64_t offset,size; };
struct SysRow { std::uint64_t stamp,line,body_offset,body_size; std::int64_t pid,cpu; std::uint32_t id,malformed;
                std::uint64_t values_offset,values_size; };
struct SysFilemap { std::uint64_t stamp,offset,ino,major,minor; std::int64_t tid,cpu,order; };
namespace {
// Keep offsets relative to the original mapped file, including annotations.
template<class Number>
std::uint64_t find_sys_container(Number number,std::uint64_t size,
        const std::uint32_t* cancelled=nullptr) {
    const auto header=[&](std::uint64_t p) {
        return p<=size&&size-p>=20&&number(p,2)&&((number(p+8,4)>>1)&31);
    };
    if(size>=12&&(number(0,2)==0xdf49||number(0,2)==0x1234))return 0;
    if(header(0)) {
        const auto magic=number(0,2);
        if(magic==0xdf49||magic==0x1234||(number(2,1)==1&&number(4,2)==1&&number(16,4)<=size-20))return 0;
    }
    const auto limit=std::min<std::uint64_t>(size,1024*1024);unsigned candidates=0;
    for(std::uint64_t p=1;p<limit&&size-p>=20;++p) {
        if((p&4095u)==0&&cancelled&&*cancelled)throw std::runtime_error("native SYS decode cancelled");
        const auto magic=number(p,2);
        if((magic!=0xdf49&&magic!=0x1234)||!header(p)||number(p+2,1)!=1||number(p+4,2)!=1)continue;
        if(++candidates>64)throw std::runtime_error("too many HiTrace header candidates in annotation prefix");
        bool formats=false,raw=false,valid=true;std::uint64_t at=p+12;unsigned sections=0;
        while(at<size) {
            if(++sections>4096||size-at<8) {valid=false;break;}
            const auto type=number(at,4),length=number(at+4,4);at+=8;
            if(length>size-at) {valid=false;break;}
            if(type==1&&length)formats=true;
            if(type>=4&&type<=4+((number(p+8,4)>>1)&31)&&length>=4096)raw=true;
            at+=length;
        }
        if(valid&&at==size&&formats&&raw)return p;
    }
    throw std::runtime_error("invalid HiTrace file header or unsupported annotation prefix");
}
enum class NinfoLayout { none, compact, extended };
struct Field {
    std::string name; std::int64_t offset,size; std::uint32_t flags;
    NinfoLayout ninfo=NinfoLayout::none;
    const std::string& output_name() const {
        static const std::string canonical="next_info";
        return ninfo==NinfoLayout::none ? name : canonical;
    }
};
struct EventFieldDecodeError:std::runtime_error {using std::runtime_error::runtime_error;};
struct Format { std::vector<Field> fields; bool marker,scheduler,filemap; };
void configure_switch_fields(Format& format) {
    auto has=[&](const char* name){
        return std::any_of(format.fields.begin(),format.fields.end(),
            [&](const Field& field){return field.name==name;});
    };
    if(has("next_info"))return;
    for(auto& field:format.fields) {
        if(field.name=="ninfo" && field.size==8 && !(field.flags&4))
            field.ninfo=has("cg") ? NinfoLayout::compact : NinfoLayout::extended;
    }
}
struct HeaderField {const Field* field=nullptr;bool identity=false,body=false,retain=false;};
struct EventDecodePlan {
    const Format* format=nullptr;
    const std::string* event_name=nullptr;
    bool payload=false,supplement=false,present=false,text_body=false,source_resource=false;
    bool catalogue=false;
    std::uint64_t body_bound=0;
    const Field* marker_body=nullptr;
    std::vector<HeaderField> header_fields;
    // Fixed, numerical fields consumed by the outside-window decoder.
    std::array<const Field*,3> gap{};
    std::uint64_t gap_size=0;
};
static std::int64_t signed_bits(std::uint64_t value) {
    if(value<=std::uint64_t((std::numeric_limits<std::int64_t>::max)()))return std::int64_t(value);
    return -1-std::int64_t(~value);
}
static std::uint64_t checked_stamp(std::uint64_t base,std::uint64_t delta) {
    if(delta>(std::numeric_limits<std::uint64_t>::max)()-base)
        throw std::overflow_error("HiTrace event timestamp overflow");
    return base+delta;
}
// The absolute record offset breaks timestamp ties as in the Python heap.
using Cursor=std::tuple<std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t>;
constexpr std::uint64_t raw_page_size=4096;
// The timestamp merge jumps between CPU sections. Keep a bounded set of
// active blocks with one page of overlap for unaligned section starts.
struct SysBlocks {
    static constexpr std::size_t span=256*1024;
    struct Block {
        std::uint64_t start=0,used=0;
        std::unique_ptr<unsigned char[]> bytes;
    };
    std::array<Block,16> blocks{};
    std::uint64_t clock=0;
    const perfsage::unit::WindowSourceIndex& source;
    const std::uint32_t* cancelled;
    SysBlocks(const perfsage::unit::WindowSourceIndex& input,const std::uint32_t* flag)
        :source(input),cancelled(flag){}
    void read(std::uint64_t pos,unsigned char* dst,std::size_t length)const {
        while(length) {
            if(cancelled&&*cancelled)throw std::runtime_error("trace parsing cancelled");
            auto count=std::min(length,span+raw_page_size);
            auto n=source.read_block(pos,dst,count);
            if(!n||n>count)throw std::runtime_error("short SYS block read");
            pos+=n;dst+=n;length-=n;
        }
    }
    const unsigned char* get(std::uint64_t pos) {
        auto start=pos/span*span;
        auto* victim=&blocks.front();
        for(auto& block:blocks) {
            if(block.start==start&&block.bytes) {
                block.used=++clock;
                return block.bytes.get()+(pos-start);
            }
            if(block.used<victim->used)victim=&block;
        }
        if(!victim->bytes)victim->bytes.reset(new unsigned char[span+raw_page_size]);
        read(start,victim->bytes.get(),std::min<std::uint64_t>(span+raw_page_size,source.source_bytes-start));
        victim->start=start;victim->used=++clock;
        return victim->bytes.get()+(pos-start);
    }
};
struct Page { std::uint64_t stamp,offset,base,cpu; };
struct Reader {
    const unsigned char* data; std::uint64_t size,line=0,maximum,position=0;
    std::unique_ptr<SysBlocks> blocks;
    const unsigned char* active=nullptr;
    std::uint64_t active_start=0;
    const unsigned char* at(std::uint64_t p) {
        if(data)return data+p;
        if(!active||p-active_start>=SysBlocks::span) {
            active_start=p/SysBlocks::span*SysBlocks::span;
            active=blocks->get(active_start);
        }
        return active+(p-active_start);
    }
    std::string section(std::uint64_t offset,std::size_t length)const {
        if(data)return std::string(reinterpret_cast<const char*>(data+offset),length);
        std::string text(length,'\0');
        blocks->read(offset,reinterpret_cast<unsigned char*>(text.data()),length);
        return text;
    }
    std::vector<Page> pages;
    std::priority_queue<Cursor,std::vector<Cursor>,std::greater<Cursor>> heap;
    std::unordered_map<std::uint32_t,Format> formats;
    bool has_format_metadata=false;
    std::vector<SysRow> rows; std::string text,error,scheduler_values;
    std::vector<SysFilemap> filemaps;
    bool advance=false; Cursor prior;
    Reader(const unsigned char* p,std::uint64_t n,std::uint64_t budget):data(p),size(n),maximum(budget) {}
    std::uint64_t number(std::uint64_t p,std::uint64_t n) {
        if(p>size || n>size-p || n>8) throw std::runtime_error("raw event exceeds page");
        std::uint64_t value=0;
        const auto* src=at(p);
        for(std::uint64_t i=0;i<n;++i) value|=std::uint64_t(src[i])<<(8*i);
        return value;
    }
    bool read_cursor(std::uint64_t cursor,std::uint64_t page_index,Cursor& result) {
        const auto& page=pages[page_index];
        const auto end=page.offset+raw_page_size;
        if(cursor>end || end-cursor<6) return false;
        auto delta=number(cursor,4),length=number(cursor+4,2);cursor+=6;
        if(!length) return false;
        if(length>end-cursor) throw std::runtime_error("raw event exceeds page");
        result={checked_stamp(page.base,delta),cursor,length,page_index};
        return true;
    }
    template<class MorePages>
    bool next(Cursor& value,MorePages&& more_pages) {
        if(advance) {
            advance=false;
            auto [stamp,cursor,length,page_index]=prior;(void)stamp;
            if(read_cursor(cursor+((length+3)&~std::uint64_t(3)),page_index,value)) {
                // A contiguous run from this page needs no heap round trip.
                // Compare the complete cursor for physical ties and still
                // admit every unopened page at the successor timestamp.
                if(position<pages.size()&&pages[position].stamp>std::get<0>(value)&&
                        (heap.empty()||value<heap.top())) {
                    prior=value;advance=true;return true;
                }
                heap.push(value);
            }
        }
        while(position<pages.size()||more_pages()) {
            if(!heap.empty()&&pages[position].stamp>std::get<0>(heap.top()))break;
            if(read_cursor(pages[position].offset+17,position,value))heap.push(value);
            ++position;
        }
        if(heap.empty()) return false;
        value=heap.top();heap.pop();prior=value;advance=true;return true;
    }
    bool next(Cursor& value) {return next(value,[]{return false;});}
    std::uint64_t integer(std::uint64_t record,std::uint64_t length,const Field& f,bool string=false) {
        if(f.offset<0 || (f.size!=1 && f.size!=2 && f.size!=4 && f.size!=8) ||
           std::uint64_t(f.offset)>length || std::uint64_t(f.size)>length-std::uint64_t(f.offset))
            throw EventFieldDecodeError(std::string(string ? "event string field exceeds record: " : "event field exceeds record: ")+f.name);
        auto value=number(record+std::uint64_t(f.offset),std::uint64_t(f.size));
        if((f.flags&1) && f.size<8 && (value&(std::uint64_t(1)<<(f.size*8-1))))
            value|=(~std::uint64_t(0))<<(f.size*8);
        return value;
    }
    std::int64_t signed_integer(std::uint64_t record,std::uint64_t length,const Field& f) {
        const auto value=integer(record,length,f);
        if(!(f.flags&1)&&value>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
            throw std::overflow_error("unsigned event identity exceeds signed 64-bit range: "+f.name);
        return signed_bits(value);
    }
    std::string_view string_field(std::uint64_t record,std::uint64_t length,const Field& f) {
            if(f.offset<0 || f.size<0 || std::uint64_t(f.offset)>length ||
               std::uint64_t(f.size)>length-std::uint64_t(f.offset))
                throw EventFieldDecodeError("event string field exceeds record: "+f.name);
            auto offset=std::uint64_t(f.offset),size_=std::uint64_t(f.size);
            if(f.flags&4) {
                auto location=integer(record,length,f,true);offset=location&65535;size_=(location>>16)&65535;
                if(offset>length || size_>length-offset) return {};
            }
            if(!size_)return {};
            const char* p=reinterpret_cast<const char*>(at(record+offset));
            const void* zero=std::memchr(p,0,static_cast<std::size_t>(size_));
            return std::string_view(p,zero ? static_cast<const char*>(zero)-p : static_cast<std::size_t>(size_));
    }
    std::size_t field_size(std::uint64_t record,std::uint64_t length,const Field& f) {
        if(f.flags&2)return string_field(record,length,f).size();
        const auto value=integer(record,length,f);char buffer[32];
        if(f.flags&8) {
            const bool negative=(f.flags&1)&&signed_bits(value)<0;
            const auto result=std::to_chars(buffer,buffer+sizeof(buffer),negative?~value+1:value,16);
            return std::size_t(result.ptr-buffer)+2+(negative?1:0);
        }
        const auto result=f.flags&1?std::to_chars(buffer,buffer+sizeof(buffer),signed_bits(value)):
            std::to_chars(buffer,buffer+sizeof(buffer),value);
        return std::size_t(result.ptr-buffer);
    }
    std::string field(std::uint64_t record,std::uint64_t length,const Field& f) {
        if(f.ninfo!=NinfoLayout::none) {
            const auto packed=integer(record,length,f);
            const auto info=packed>>32;
            // At most eight hex digits and six comma-separated decimal fields.
            char buffer[32];
            auto end=std::to_chars(buffer,buffer+sizeof(buffer),std::uint32_t(packed),16).ptr;
            const auto append=[&](unsigned value) {
                *end++=',';
                end=std::to_chars(end,buffer+sizeof(buffer),value).ptr;
            };
            append((info&1023)<<1);append((info>>10)&3);append((info>>12)&1);append((info>>13)&7);
            if(f.ninfo==NinfoLayout::extended){append((info>>16)&31);append((info>>21)&127);}
            return std::string(buffer,end);
        }
        if(f.flags&2)return std::string(string_field(record,length,f));
        auto value=integer(record,length,f);
        if(f.flags&8) {
            char buffer[19]={'0','x','-'};
            const bool negative=(f.flags&1)&&signed_bits(value)<0;
            auto end=std::to_chars(buffer+2+negative,buffer+sizeof(buffer),negative?~value+1:value,16).ptr;
            return std::string(buffer,end);
        }
        return f.flags&1 ? std::to_string(signed_bits(value)) : std::to_string(value);
    }
    void decode(const Cursor& cursor,std::uint32_t id,SysRow& row) {
        auto record=std::get<1>(cursor),length=std::get<2>(cursor);
        const auto& format=formats.at(id);
        const Field* pid=nullptr;
        for(const auto& f:format.fields) if(f.name=="common_pid") pid=&f;
        row.pid=pid ? signed_integer(record,length,*pid) : 0;
        std::vector<std::pair<std::string,std::string>> values;
        for(const auto& f:format.fields) {
            if(f.name.compare(0,7,"common_")==0) continue;
            auto value=field(record,length,f);
            const auto& key=f.output_name();
            auto old=std::find_if(values.begin(),values.end(),[&](const auto& v){return v.first==key;});
            if(old==values.end()) values.emplace_back(key,std::move(value));else old->second=std::move(value);
        }
        if(format.scheduler) for(const auto& v:values) {
            scheduler_values+=v.first;scheduler_values+='\0';scheduler_values+=v.second;scheduler_values+='\0';
        }
        if(format.marker) {
            for(const auto* name:{"buf","buffer","str"}) {
                auto it=std::find_if(values.begin(),values.end(),[&](const auto& v){return v.first==name;});
                if(it!=values.end()) {text+=it->second;return;}
            }
        }
        bool first=true;
        for(const auto& v:values) {if(!first) text+=' ';first=false;text+=v.first;text+='=';text+=v.second;}
    }
};
// Shared numeric decoder for the selective scanner and the full fact builder.
// Inode is an unsigned kernel identity; never narrow it to signed event text.
struct FilemapPlan {const Field *pid=nullptr,*dev=nullptr,*ino=nullptr,*order=nullptr;};
FilemapPlan filemap_plan(const Format& format) {
    FilemapPlan p;
    for(const auto& f:format.fields) {
        if(f.name=="common_pid")p.pid=&f;
        else if(f.name=="s_dev"||f.name=="dev")p.dev=&f;
        else if(f.name=="i_ino"||f.name=="ino")p.ino=&f;
        else if(f.name=="order")p.order=&f;
    }
    if(!p.pid||!p.dev||!p.ino)throw std::runtime_error("filemap format lacks pid/dev/ino");
    return p;
}
SysFilemap filemap_row(Reader& r,const FilemapPlan& p,std::uint64_t record,
        std::uint64_t length,std::uint64_t stamp,std::uint64_t cpu) {
    const auto dev=r.integer(record,length,*p.dev),ino=r.integer(record,length,*p.ino);
    const auto tid=r.signed_integer(record,length,*p.pid);
    const auto order=p.order?r.signed_integer(record,length,*p.order):-1;
    if(dev>0xffffffffULL||order< -1||order>30||tid<0||
       cpu>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
        throw std::runtime_error("invalid filemap identity/order");
    return {stamp,record,ino,dev>>20,dev&0xfffff,tid,static_cast<std::int64_t>(cpu),order};
}
}
SYS_API void* perfsage_sys_open(const unsigned char* data,std::uint64_t size,const SysSegment* segments,
                              std::uint64_t count,std::uint64_t maximum) noexcept {
    Reader* reader=nullptr;
    try {
        reader=new Reader(data,size,maximum);
        for(std::uint64_t i=0;i<count;++i) {
            const auto s=segments[i];
            if(s.offset>size || s.size>size-s.offset) throw std::runtime_error("invalid HiTrace segment size");
            for(auto p=s.offset;s.size>=4096 && p<=s.offset+s.size-4096;p+=4096) {
                auto base=reader->number(p,8),cpu=reader->number(p+16,1);
                auto delta=reader->number(p+17,4),length=reader->number(p+21,2);
                if(length) reader->pages.push_back({base+delta,p,base,cpu});
            }
        }
        std::sort(reader->pages.begin(),reader->pages.end(),[](const Page& a,const Page& b){
            return std::tie(a.stamp,a.offset,a.base,a.cpu)<std::tie(b.stamp,b.offset,b.base,b.cpu);});
        return reader;
    } catch(const std::exception& e) {if(reader) {reader->error=e.what();return reader;}return nullptr;}
      catch(...) {delete reader;return nullptr;}
}
SYS_API int perfsage_sys_format(void* context,std::uint32_t id,const SysField* fields,std::uint64_t count,int marker) noexcept {
    try {auto& r=*static_cast<Reader*>(context);Format f;f.marker=(marker&1)!=0;f.scheduler=(marker&2)!=0;f.filemap=(marker&4)!=0;
        for(std::uint64_t i=0;i<count;++i) f.fields.push_back({fields[i].name,fields[i].offset,fields[i].size,fields[i].flags});
        if(marker&8)configure_switch_fields(f);
        r.formats[id]=std::move(f);return 0;
    } catch(...) {return -1;}
}
SYS_API const char* perfsage_sys_error(void* context) noexcept {return static_cast<Reader*>(context)->error.c_str();}
SYS_API int perfsage_sys_batch(void* context,std::uint64_t capacity,const SysRow** rows,const char** text,std::uint64_t* count) noexcept {
    auto& r=*static_cast<Reader*>(context);r.rows.clear();r.text.clear();
    try {
        if(!r.error.empty()) throw std::runtime_error(r.error);
        Cursor cursor;
        while(r.rows.size()<capacity && r.next(cursor)) {
            auto length=std::get<2>(cursor),record=std::get<1>(cursor);if(length<2) continue;
            auto id=static_cast<std::uint32_t>(r.number(record,2));if(!r.formats.count(id)) continue;
            if(++r.line>r.maximum) throw std::runtime_error("trace event budget exceeded");
            SysRow row{};row.line=r.line;row.stamp=perfsage::microsecond_ns(std::get<0>(cursor));row.cpu=r.pages[std::get<3>(cursor)].cpu;row.id=id;
            row.body_offset=r.text.size();
            r.scheduler_values.clear();
            try {r.decode(cursor,id,row);} catch(const std::runtime_error& e) {
                r.text.resize(static_cast<std::size_t>(row.body_offset));row.malformed=1;r.text+=e.what();
            }
            row.body_size=r.text.size()-row.body_offset;row.values_offset=r.text.size();
            if(!row.malformed) r.text+=r.scheduler_values;
            row.values_size=r.text.size()-row.values_offset;r.rows.push_back(row);
        }
    } catch(const std::exception& e) {r.error=e.what();}
      catch(...) {r.error="native HiTrace decoder failure";}
    *rows=r.rows.data();*text=r.text.data();*count=r.rows.size();return r.error.empty() ? 0 : -1;
}
SYS_API void perfsage_sys_close(void* context) noexcept {delete static_cast<Reader*>(context);}
SYS_API int perfsage_sys_decoder_abi() noexcept {return 2;}
SYS_API int perfsage_sys_header_offset(const unsigned char* data,std::uint64_t size,
        std::uint64_t* output) noexcept {
    if(!data||!output)return 2;
    try {
        Reader reader(data,size,0);
        *output=find_sys_container([&](auto p,auto n){return reader.number(p,n);},size);
        return 0;
    }catch(...) {return 2;}
}

#ifndef PERFSAGE_REFERENCE_PARSERS_ONLY
namespace {
std::string sys_trim(const std::string& s){const auto a=s.find_first_not_of(" \t\r\n"),b=s.find_last_not_of(" \t\r\n");return a==std::string::npos?std::string():s.substr(a,b-a+1);}
std::int64_t sys_int(const std::string& s){const auto value=sys_trim(s);std::size_t n=0;const auto v=std::stoll(value,&n);if(n!=value.size())throw std::runtime_error("invalid event format integer");return v;}
void sys_formats(Reader& reader,const std::string& data,std::unordered_map<std::uint32_t,std::string>& names){
    if(!perfsage::facts::valid_utf8(data))throw std::runtime_error("invalid UTF-8 in HiTrace event format metadata");
    std::istringstream input(data);std::string line,name;std::int64_t id=-1;Format format{};
    bool have_name=false,have_id=false;
    while(std::getline(input,line)){
        line=sys_trim(line);
        if(line.rfind("name: ",0)==0){name=sys_trim(line.substr(6));have_name=true;}
        else if(line.rfind("ID: ",0)==0){id=sys_int(line.substr(4));have_id=true;}
        else if(line.rfind("field:",0)==0){
            std::vector<std::string> parts;std::istringstream fields(line);std::string p;while(std::getline(fields,p,';'))parts.push_back(sys_trim(p));
            if(parts.size()<4)throw std::runtime_error("invalid event field declaration");
            const auto declaration=sys_trim(parts[0].substr(6));const auto split=declaration.rfind(' ');
            if(split==std::string::npos)throw std::runtime_error("invalid event field type/name");
            const auto type=sys_trim(declaration.substr(0,split));auto field_name=sys_trim(declaration.substr(split+1));
            field_name=field_name.substr(0,field_name.find('['));
            if(parts[1].rfind("offset:",0)||parts[2].rfind("size:",0)||parts[3].rfind("signed:",0))throw std::runtime_error("invalid event field layout");
            const auto offset=sys_int(parts[1].substr(7)),size=sys_int(parts[2].substr(5));
            const std::uint32_t flags=(sys_trim(parts[3].substr(7))=="1"?1u:0u)|
                (type.find("char")!=std::string::npos||type.find("__data_loc")!=std::string::npos?2u:0u)|
                (type.find("__data_loc")!=std::string::npos?4u:0u)|
                (field_name=="caller"||field_name=="ip"||field_name=="parent_ip"||type.find('*')!=std::string::npos?8u:0u);
            format.fields.push_back({field_name,offset,size,flags});
        }else if(line.rfind("print fmt:",0)==0){
            // Raw records carry a uint16 event id. Python retains other IDs as
            // unreachable metadata; narrowing them here would alias a real ID.
            if(have_name&&have_id){
                reader.has_format_metadata=true;
                // Raw records carry a uint16 event id. Python retains other
                // IDs as unreachable metadata; narrowing would alias a real ID.
                if(id>=0&&id<=std::numeric_limits<std::uint16_t>::max()){
                    const auto event_id=std::uint32_t(id);
                    format.marker=(perfsage::facts::event_uses(name)&perfsage::facts::marker_payload)!=0;
                    format.scheduler=name=="sched_switch"||name=="sched_wakeup"||name=="sched_wakeup_new"||name=="sched_waking";
                    if(name=="sched_switch")configure_switch_fields(format);
                    reader.formats[event_id]=std::move(format);names[event_id]=name;}}
            format=Format{};name.clear();id=-1;have_name=false;have_id=false;
        }
    }
}
thread_local std::string sys_facts_error;
struct FactsBudgetExceeded:std::runtime_error {using std::runtime_error::runtime_error;};
std::uint64_t load_sys_metadata(Reader& reader,std::uint64_t max_bytes,std::uint64_t max_events,
    const std::uint32_t* cancelled,std::unordered_map<std::uint32_t,std::string>& event_names,
    std::map<std::int64_t,std::string>& names,std::map<std::int64_t,std::int64_t>& processes,
    std::vector<SysSegment>& segments,perfsage::facts::Store& captured_metadata,
    perfsage::facts::Array& section_inventory) {
    const auto size=reader.size;
    if(size<12)throw std::runtime_error("truncated HiTrace file header");
    const auto header_offset=find_sys_container([&](auto p,auto n){return reader.number(p,n);},size,cancelled);
    const auto cpus=(reader.number(header_offset+8,4)>>1)&31;
    if(!cpus)throw std::runtime_error("invalid HiTrace CPU count");
        const auto metadata_text=[&](std::uint64_t offset,std::uint64_t length) {
            // Annotation/header metadata is bounded independently of raw pages.
            if(length>1024*1024)return;
            const auto text=reader.section(offset,std::size_t(length));
            if(!perfsage::facts::valid_utf8(text)||text.find('\0')!=std::string::npos)return;
            std::istringstream lines(text);std::string line;std::int64_t position=0;
            while(std::getline(lines,line)) {
                ++position;
                perfsage::facts::source_metadata_line(captured_metadata,line,position);
            }
        };
        if(header_offset)metadata_text(0,header_offset);
        std::uint64_t section_count=0;
        for(std::uint64_t p=header_offset+12;p<size;){
            if(size-p<8)throw std::runtime_error("truncated HiTrace segment header");
            const auto type=reader.number(p,4),length=reader.number(p+4,4);p+=8;
            if(length>max_bytes||length>size-p)throw std::runtime_error("invalid HiTrace segment size");
            if(++section_count>max_events)throw FactsBudgetExceeded("HiTrace metadata section budget exceeded");
            section_inventory.emplace_back(perfsage::facts::Object{{"type",std::int64_t(type)},{"size",std::int64_t(length)}});
            if(type==33)metadata_text(p,length);
            if(type==1)sys_formats(reader,reader.section(p,std::size_t(length)),event_names);
            else if(type==2||type==3){
                std::istringstream rows(reader.section(p,std::size_t(length)));std::string row;
                while(std::getline(rows,row)){
                    row.erase(std::remove(row.begin(),row.end(),'\t'),row.end());row=sys_trim(row);const auto split=row.find(' ');
                    if(split==std::string::npos)continue;
                    try{const auto tid=sys_int(row.substr(0,split));if(type==2)names[tid]=perfsage::facts::replace_invalid_utf8(row.substr(split+1));else processes[tid]=sys_int(row.substr(split+1));}
                    catch(const std::exception&){}
                }
            }else if(type>=4&&type<=4+cpus)segments.push_back({p,length});p+=length;
        }
        if(!reader.has_format_metadata)throw std::runtime_error("HiTrace contains no event format metadata");
    return header_offset;
}
}
SYS_API const char* perfsage_sys_facts_error()noexcept{return sys_facts_error.c_str();}
SYS_API int perfsage_sys_facts_abi()noexcept{return 1;}
namespace {
thread_local std::string sys_export_error;
struct ExportCancelled:std::runtime_error {using std::runtime_error::runtime_error;};
std::pair<std::string,bool> export_single_line(const std::string& value) {
    const bool invalid=!perfsage::facts::valid_utf8(value);
    if(!invalid&&value.find_first_of("\r\n")==std::string::npos&&value.find('\0')==std::string::npos)
        return {value,false};
    std::string out;static constexpr char hex[]="0123456789abcdef";
    for(const unsigned char c:value) {
        if(c=='\\')out+="\\\\";
        else if(c=='\n')out+="\\n";
        else if(c=='\r')out+="\\r";
        else if(c=='\0')out+="\\0";
        else if(invalid&&c>=128){out+="\\x";out+=hex[c>>4];out+=hex[c&15];}
        else out+=char(c);
    }
    return {std::move(out),true};
}
}
int perfsage_sys_text_export_abi() noexcept{return 1;}
const char* perfsage_sys_text_export_error() noexcept{return sys_export_error.c_str();}
static int export_sys_text(const char* source,const char* const* destinations,const std::int64_t* windows,
    std::size_t count,std::size_t output_count,std::uint64_t max_input,std::uint64_t max_events,std::uint64_t max_line,
    std::uint64_t max_output,const std::uint32_t* cancelled,std::uint64_t* stats,int* statuses,
    perfsage::unit::SummaryFactCache* cache=nullptr,const perfsage::facts::Value* asset=nullptr) noexcept {
    sys_export_error.clear();
    try {
        if(count>100000||!stats||
                !max_input||!max_events||!max_line)
            throw std::invalid_argument("invalid SYS text export arguments");
        const auto check=[&](){if(cancelled&&*cancelled)throw ExportCancelled("SYS text export cancelled");};
        check();
        perfsage::TraceExportOutputs outputs(source,destinations,windows,count,output_count,max_output);
        perfsage::MappedInput mapped(cache?cache->open_input(source,*asset):
            std::make_shared<perfsage::OpenTraceFile>(source),max_input);
        Reader reader(mapped.data,mapped.size,max_events);
        std::unordered_map<std::uint32_t,std::string> event_names;
        std::map<std::int64_t,std::string> names;std::map<std::int64_t,std::int64_t> processes;
        std::vector<SysSegment> segments;perfsage::facts::Store metadata;perfsage::facts::Array inventory;
        const auto prefix=load_sys_metadata(reader,max_input,max_events,cancelled,event_names,names,processes,segments,metadata,inventory);
        for(const auto& segment:segments) {
            if(segment.size%4096)throw std::invalid_argument("SYS text export: incomplete raw page");
            for(auto p=segment.offset;segment.size>=4096&&p<=segment.offset+segment.size-4096;p+=4096) {
                check();const auto base=reader.number(p,8),cpu=reader.number(p+16,1);
                const auto delta=reader.number(p+17,4),length=reader.number(p+21,2);
                if(length)reader.pages.push_back({checked_stamp(base,delta),p,base,cpu});
            }
        }
        std::sort(reader.pages.begin(),reader.pages.end(),[](const Page& a,const Page& b){
            return std::tie(a.stamp,a.offset,a.base,a.cpu)<std::tie(b.stamp,b.offset,b.base,b.cpu);});
        std::vector<std::string> annotations;
        if(prefix&&prefix<=1024*1024) {
            const std::string annotation(reinterpret_cast<const char*>(mapped.data),std::size_t(prefix));
            if(perfsage::facts::valid_utf8(annotation)&&annotation.find('\0')==std::string::npos) {
                std::istringstream lines(annotation);std::string line;
                while(std::getline(lines,line))annotations.push_back((line.rfind("#",0)==0?"":"# ")+line+"\n");
            }
        }
        for(std::size_t i=0;i<output_count;++i) {
            outputs.write(i,"# tracer: nop\n");
            outputs.write(i,"# codrax native SYS text export; strict event-time windows [start_ns,end_ns)\n");
            for(const auto& range:outputs.rows[i].ranges)
                outputs.write(i,"# window_ns "+std::to_string(range.first)+" "+std::to_string(range.second)+"\n");
            for(const auto& line:annotations)outputs.write(i,line);
        }
        Cursor cursor;
        std::uint64_t scanned=0;
        std::vector<std::size_t> selected;
        while((statuses||!outputs.rows.front().status)&&reader.next(cursor)) {
            if((scanned&4095u)==0)check();
            if(++scanned>max_events)throw FactsBudgetExceeded("SYS text export event budget exceeded");
            const auto stamp=perfsage::microsecond_ns(std::get<0>(cursor));
            if(stamp>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
                throw std::invalid_argument("SYS timestamp exceeds int64 nanoseconds");
            // SYS ordering can regress within a damaged page. Route each record
            // by its own timestamp and keep its original decoder order.
            selected.clear();
            outputs.selected(std::int64_t(stamp),[&](auto index){selected.push_back(index);});
            if(selected.empty())continue;
            const auto record=std::get<1>(cursor),length=std::get<2>(cursor);
            if(length<2) {
                for(const auto index:selected)outputs.rows[index].fail(2,"SYS selected event has no event ID");
                continue;
            }
            const auto id=std::uint32_t(reader.number(record,2));
            if(!reader.formats.count(id)){
                for(const auto index:selected)++outputs.rows[index].stats[3];
                continue;
            }
            for(const auto index:selected)++outputs.rows[index].stats[1];
            reader.text.clear();reader.scheduler_values.clear();SysRow row{};
            try {
                reader.decode(cursor,id,row);
            } catch(const EventFieldDecodeError& error) {
                for(const auto index:selected) {
                    auto& first=outputs.rows[index].first_malformed;
                    if(first.empty())first=event_names.at(id)+" at "+std::to_string(stamp)+" ns: "+error.what();
                }
                continue;
            }
            if(reader.text.size()>max_line){
                for(const auto index:selected)outputs.rows[index].fail(3,"SYS decoded payload exceeds line byte budget");
                continue;
            }
            const auto name=names.find(row.pid);
            const auto thread=row.pid==0?std::string("<idle>"):name==names.end()?std::string("<...>"):name->second;
            const auto body=export_single_line(reader.text),thread_text=export_single_line(thread);
            const auto process=processes.find(row.pid);std::ostringstream line;line.imbue(std::locale::classic());
            line<<thread_text.first<<'-'<<row.pid;
            if(process!=processes.end())line<<" ("<<process->second<<')';
            line<<" ["<<std::setw(3)<<std::setfill('0')<<reader.pages[std::get<3>(cursor)].cpu<<"] .... "<<stamp/1000000000ULL
                <<'.'<<std::setw(9)<<std::setfill('0')<<stamp%1000000000ULL<<": "<<event_names.at(id)<<": "<<body.first<<'\n';
            const auto rendered=line.str();
            for(const auto index:selected) {
                auto& output=outputs.rows[index];
                if(rendered.size()>max_line){output.fail(3,"SYS rendered record exceeds line byte budget");continue;}
                if(body.second||thread_text.second)++output.stats[5];
                if(outputs.write(index,rendered))++output.stats[2];
            }
        }
        check();
        for(std::size_t i=0;i<output_count;++i) {
            auto& output=outputs.rows[i];
            const auto& stats=output.stats;
            outputs.write(i,"# selected_unknown_event_ids "+std::to_string(stats[3])+"\n");
            if(!output.first_malformed.empty()) {
                const auto skipped=std::to_string(stats[1]-stats[2]);
                if(!stats[2]){
                    output.fail(2,"no decodable SYS events ("+skipped+" skipped); "+output.first_malformed);
                    continue;
                }
                outputs.write(i,"# selected_malformed_event_payloads "+skipped+"\n");
                outputs.write(i,"# first_malformed_event_payload "+output.first_malformed+"\n");
            }
        }
        return outputs.finish(scanned,stats,statuses,sys_export_error);
    } catch(const ExportCancelled& error){sys_export_error=error.what();return 5;}
      catch(const FactsBudgetExceeded& error){sys_export_error=error.what();return 3;}
      catch(const perfsage::InputSizeLimitExceeded& error){sys_export_error=error.what();return 3;}
      catch(const std::bad_alloc&){sys_export_error="SYS text export allocation failed";return 4;}
      catch(const std::exception& error){sys_export_error=error.what();return cancelled&&*cancelled?5:2;}
      catch(...){sys_export_error="unknown native SYS export failure";return 2;}
}

int perfsage_sys_export_text(const char* source,const char* destination,const std::int64_t* windows,
    std::size_t count,std::uint64_t max_input,std::uint64_t max_events,std::uint64_t max_line,
    std::uint64_t max_output,const std::uint32_t* cancelled,std::uint64_t* stats) noexcept {
    return export_sys_text(source,&destination,windows,count,1,max_input,max_events,max_line,max_output,cancelled,stats,nullptr);
}

SYS_API int perfsage_sys_export_text_batch(const char* source,const char* const* destinations,const std::int64_t* windows,
    std::size_t count,std::uint64_t max_input,std::uint64_t max_events,std::uint64_t max_line,
    std::uint64_t max_output,const std::uint32_t* cancelled,std::uint64_t* stats,int* statuses) noexcept {
    if(!statuses){sys_export_error="missing batch export statuses";return 2;}
    return export_sys_text(source,destinations,windows,count,count,max_input,max_events,max_line,max_output,cancelled,stats,statuses);
}

SYS_API int perfsage_summary_export_sys(void* owner,const char* source_json,const char* destination,
    const std::int64_t* windows,std::size_t count,std::uint64_t max_input,std::uint64_t max_events,
    std::uint64_t max_line,std::uint64_t max_output,const std::uint32_t* cancelled,std::uint64_t* stats) noexcept {
    try {
        if(!owner||!source_json)throw std::invalid_argument("summary SYS export requires a source session");
        const auto asset=perfsage::unit::parse_json(source_json);
        const auto path=asset.at("path").text();
        return export_sys_text(path.c_str(),&destination,windows,count,1,max_input,max_events,max_line,max_output,
            cancelled,stats,nullptr,static_cast<perfsage::unit::SummaryFactCache*>(owner),&asset);
    } catch(const std::bad_alloc&){sys_export_error="SYS text export allocation failed";return 4;}
      catch(const std::exception& error){sys_export_error=error.what();return 2;}
      catch(...){sys_export_error="unknown native SYS export failure";return 2;}
}
namespace {
// Each complete run has exactly the space previously used by its record
// offsets. A zero first word (never a valid record location) replaces those
// offsets only when both a merge checkpoint and all gap facts fit. Restoring
// the checkpoint uses the normal page heap, including physical offset ties.
struct SysWindowRun {
    static constexpr std::size_t count=1024;
    enum Header { tag,first_location,next_page,steps,end,base_low,base_high,last_us,line_bound,header_size };
    enum Kind : std::uint32_t { sw,wake,frequency,limits };
    // A wake uses only two of its twelve auxiliary bits. The upper two tag
    // short records carrying a single TID and a 16-bit microsecond delta.
    enum Short : std::uint32_t { short_wake=1,from_idle=2,to_idle=3 };
    std::array<std::uint32_t,count> words;
    std::uint64_t base=0;
    bool fits=false;

    void start(const Reader& r,std::uint32_t first,std::uint64_t stamp) {
        fits=r.heap.size()<=64;
        if(!fits)return;
        base=stamp;
        words[tag]=0;words[first_location]=first;words[next_page]=std::uint32_t(r.position);
        words[base_low]=std::uint32_t(base);words[base_high]=std::uint32_t(base>>32);
        words[last_us]=0;words[line_bound]=0;
        auto pending=r.heap;
        std::uint32_t pos=header_size;
        while(!pending.empty()) {
            const auto [time,record,length,index]=pending.top();
            const auto& page=r.pages[index];
            words[pos++]=std::uint32_t(index*raw_page_size+record-page.offset);
            words[pos++]=std::uint32_t(time-page.base);
            words[pos++]=std::uint32_t(length);
            pending.pop();
        }
        words[steps]=words[end]=pos;
    }
    static void restore(Reader& r,const std::uint32_t* run) {
        r.position=run[next_page];r.heap={};
        for(std::size_t i=header_size;i<run[steps];i+=3) {
            const auto index=run[i]/raw_page_size;
            const auto& page=r.pages[index];
            r.heap.emplace(page.base+run[i+1],page.offset+run[i]%raw_page_size,run[i+2],index);
        }
    }
    bool append(Reader& r,const EventDecodePlan& plan,const Cursor& cursor,
            std::uint64_t stamp,std::uint32_t offset) {
        if(stamp<base+std::uint64_t(words[last_us])*1000||(stamp-base)/1000>UINT32_MAX)return false;
        words[last_us]=std::uint32_t((stamp-base)/1000);
        if(!plan.source_resource&&!plan.format->scheduler)return true;
        if(!plan.gap_size||std::get<2>(cursor)<plan.gap_size||plan.body_bound>UINT32_MAX)return false;
        const auto& name=*plan.event_name;
        const auto kind=name=="sched_switch"?sw:plan.format->scheduler?wake:name=="cpu_frequency"?frequency:limits;
        auto& pos=words[end];
        const auto read=[&](std::size_t n) {
            return r.integer(std::get<1>(cursor),std::get<2>(cursor),*plan.gap[n]);
        };
        const auto a=read(0),b=plan.gap[1]?read(1):0,c=plan.gap[2]?read(2):0;
        if(a>UINT32_MAX||b>UINT32_MAX||c>UINT32_MAX)return false;
        const auto cpu=r.pages[std::get<3>(cursor)].cpu;
        if((kind==sw&&(a>UINT16_MAX||b>UINT16_MAX||c>4095))||
           (plan.source_resource&&a>4095))return false;
        words[line_bound]=std::max(words[line_bound],std::uint32_t(plan.body_bound));
        // Row ordinal (10), CPU (8), event kind (2), pstate or frequency CPU (12).
        const auto extra=kind==sw?c:plan.source_resource?a:name=="sched_waking"?1:name=="sched_wakeup_new"?2:0;
        const auto key=offset|std::uint32_t(cpu<<10);
        if(words[last_us]<=UINT16_MAX&&((kind==wake&&a<=UINT16_MAX)||
                (kind==sw&&(!a||!b)&&c<1024))) {
            if(pos+2>count)return false;
            const auto code=kind==wake?short_wake:!a?from_idle:to_idle;
            words[pos++]=key|(wake<<18)|std::uint32_t(extra<<20)|(std::uint32_t(code)<<30);
            words[pos++]=words[last_us]|(std::uint32_t(code==from_idle?b:a)<<16);
            return true;
        }
        if(pos+(kind==limits?4:3)>count)return false;
        words[pos++]=key|(std::uint32_t(kind)<<18)|std::uint32_t(extra<<20);
        words[pos++]=words[last_us];
        words[pos++]=std::uint32_t(kind==sw?a|(b<<16):kind==wake?a:b);
        if(kind==limits)words[pos++]=std::uint32_t(c);
        return true;
    }
    static std::size_t replay(const std::uint32_t* run,perfsage::facts::Builder& builder,
            std::int64_t first,std::uint64_t line) {
        perfsage::facts::Event event{};
        perfsage::facts::SchedulerPayload payload;
        std::size_t events=0;
        for(std::size_t i=run[steps];i<run[end];++events) {
            const auto key=run[i++];
            auto kind=(key>>18)&3u,extra=key>>20;
            const auto code=kind==wake?key>>30:0u;
            auto delta=run[i++];
            std::uint32_t value;
            if(code) {
                extra&=1023u;
                if(code!=short_wake)kind=sw;
                value=code==from_idle?delta&0xffff0000u:delta>>16;
                delta&=65535u;
            } else value=run[i++];
            event.stamp=first+std::int64_t(delta)*1000;
            event.line=std::int64_t(line+(key&1023u)+1);event.cpu=(key>>10)&255u;
            if(kind==sw||kind==wake) {
                event.kind=kind==sw?"sched_switch":extra==1?"sched_waking":
                    extra==2?"sched_wakeup_new":"sched_wakeup";
                payload.prev=value&65535u;payload.next=kind==sw?value>>16:value;
                payload.pstate=extra;event.scheduler=&payload;
            } else {
                event.scheduler=nullptr;event.fields.clear();
                event.kind=kind==limits?"cpu_frequency_limits":"cpu_frequency";
                event.fields["cpu_id"]=std::to_string(key>>20);
                event.fields[kind==limits?"min":"state"]=std::to_string(value);
                if(kind==limits)event.fields["max"]=std::to_string(run[i++]);
            }
            builder.consume(std::move(event));
        }
        return events;
    }
};
}
// The buffer is borrowed synchronously. No source event or Python callback crosses
// the ABI; cancellation is a caller-owned flag checked between bounded batches.
struct SysFactIndex {
    Reader reader;
    std::unordered_map<std::uint32_t,std::string> event_names;
    std::map<std::int64_t,std::string> names;
    std::map<std::int64_t,std::int64_t> processes;
    perfsage::facts::Store captured_metadata;
    perfsage::facts::Array section_inventory;
    std::unordered_map<std::uint32_t,EventDecodePlan> decode_plans;
    // Keep merged locations or a same-size SysWindowRun. Sections need not start on a page boundary,
    // so use the sorted page ordinal and the offset within that page.
    // Page ordinals, not file offsets, determine the width. A trace uses
    // exactly one of these vectors for both the catalogue and window pass.
    std::vector<std::uint32_t> records;
    std::vector<std::uint64_t> wide_records;
    std::uint64_t header_offset=0;
    std::optional<perfsage::facts::Object> catalogue_locks;
    SysFactIndex(const unsigned char* data,std::uint64_t size,std::uint64_t max_events):reader(data,size,max_events){}
};

static int sys_facts_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* present_names,std::size_t present_count,
    const char* const* present_fields,int present_continuous,void** output,int metadata_only,
    const std::int64_t* ranges=nullptr,std::size_t range_count=0,std::shared_ptr<void>* shared_index=nullptr,
    bool startup_catalogue=false,const perfsage::unit::WindowSourceIndex* source=nullptr)noexcept{
    if(output)*output=nullptr;sys_facts_error.clear();
    try{
        if(!output||(!data&&!source))throw std::runtime_error("invalid HiTrace fact build input");
        if(size>max_bytes||size>std::uint64_t((std::numeric_limits<std::size_t>::max)()))
            throw FactsBudgetExceeded("trace byte budget exceeded");
        if(max_events>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
            throw FactsBudgetExceeded("trace event budget exceeds signed 64-bit fact limits");
        const bool indexed=shared_index&&*shared_index;
        auto index=indexed?std::static_pointer_cast<SysFactIndex>(*shared_index):
            std::make_shared<SysFactIndex>(data,size,max_events);
        auto& [input_reader,event_names,names,processes,captured_metadata,section_inventory,decode_plans,records,wide_records,header_offset,catalogue_locks]=*index;
        auto& reader=input_reader; // C++17 lambdas cannot capture a structured binding.
        bool catalogue_lock_format=shared_index&&!indexed&&metadata_only==2;
        const bool reuse_locks=indexed&&metadata_only>=3&&catalogue_locks.has_value();
        // A private snapshot can merge its cached pages again without source IO.
        // Keep the format, page and lock tables, but no offset per event.
        const bool store_offsets=shared_index&&!(source&&source->snapshot);
        const bool replay_offsets=indexed&&store_offsets;
        if(indexed&&!replay_offsets) {
            reader.position=0;reader.advance=false;reader.prior={};reader.heap={};
        }
        if(source) {
            // The index owns offsets, never a borrowed pointer into a block
            // evicted at the end of a previous pass.
            reader.active=nullptr;
            reader.blocks=std::make_unique<SysBlocks>(*source,cancelled);
        }
        std::vector<SysSegment> segments;
        if(!indexed) {
        header_offset=load_sys_metadata(reader,max_bytes,max_events,cancelled,event_names,
            names,processes,segments,captured_metadata,section_inventory);
        decode_plans.reserve(reader.formats.size());
        for(const auto& item:reader.formats) {
            const auto& name=event_names.at(item.first);const auto uses=perfsage::facts::event_uses(name);
            bool present=false;
            if(present_count) {
                if(!present_names)throw std::runtime_error("invalid present adapter");
                present=std::any_of(present_names,present_names+present_count,[&](const char* value){
                    if(!value)throw std::runtime_error("invalid present adapter");return name==value;});
            }
            EventDecodePlan plan;plan.present=present;plan.payload=(uses&perfsage::facts::analysis_payload)||present;
            // The index owns both immutable metadata tables for both passes.
            plan.format=&item.second;plan.event_name=&name;
            // A conservative bound for "key=value " in the decoded text
            // budget. Fixed strings cannot exceed a raw page, __data_loc
            // lengths are 16-bit. Count aliases too. Tight budgets use the
            // original exact calculation, including the last alias only.
            for(const auto& field:item.second.fields)if(field.name.rfind("common_",0)!=0) {
                const auto width=field.ninfo!=NinfoLayout::none?32u:
                    !(field.flags&2)?20u:(field.flags&4)?65535u:
                    (std::min)(std::uint64_t(field.size),std::uint64_t(raw_page_size));
                plan.body_bound+=field.output_name().size()+2+width;
            }
            plan.source_resource=perfsage::facts::source_resource_event(name);
            plan.catalogue=item.second.marker||item.second.scheduler||present||name=="trace_event_clock_sync"||
                name=="sched_process_fork"||name=="sched_process_exit"||name=="sched_process_free"||name=="task_newtask";
            // Non-adapter markers consume only the preferred body. Decode all
            // fields for validation, preserving alias priority and last value.
            if(item.second.marker&&!present)for(const auto* key:{"str","buffer","buf"})
                for(const auto& field:item.second.fields)if(field.name==key)plan.marker_body=&field;
            // The outside-window reader takes the last alias in wire order.
            // Catalogue decoding uses buf > buffer > str. Keep the original
            // reader for the whole source if these choices could differ.
            if(catalogue_lock_format&&item.second.marker&&std::count_if(item.second.fields.begin(),item.second.fields.end(),
                [](const Field& f){return f.name=="buf"||f.name=="buffer"||f.name=="str";})>1)catalogue_lock_format=false;
            plan.text_body=item.second.marker||(uses&perfsage::facts::text_body_payload);
            if(source&&catalogue_lock_format&&plan.payload&&!present&&!plan.text_body&&
                    (item.second.scheduler||plan.source_resource)) {
                // Restrict reuse to the fixed numeric HM switch, successful
                // implicit wakes and frequency schemas. Aliases, textual states,
                // extra resource fields and explicit wake success replay raw.
                const bool sw=name=="sched_switch",wake=item.second.scheduler&&!sw;
                const bool limits=name=="cpu_frequency_limits";
                const std::array<std::string_view,3> keys=sw?
                    std::array<std::string_view,3>{"prev_tid","next_tid","pstate"}:
                    wake?std::array<std::string_view,3>{"pid","",""}:
                    std::array<std::string_view,3>{"cpu_id",limits?"min":"state",limits?"max":""};
                bool valid=true;
                for(const auto& field:item.second.fields) {
                    const auto& key=field.output_name();
                    if(key.rfind("common_",0)==0&&key!="common_pid")continue;
                    const auto found=std::find(keys.begin(),keys.end(),key);
                    if(found==keys.end()&&key!="common_pid") {
                        if(!item.second.scheduler||key=="success"||key=="prev_pid"||key=="next_pid"||
                           key=="prev_state"||key=="pid"||key=="prev_tid"||key=="next_tid"||key=="pstate")
                            valid=false;
                        continue;
                    }
                    if(field.offset<0||field.offset>4096||(field.flags&~1u)||
                            (field.size!=1&&field.size!=2&&field.size!=4&&field.size!=8)||
                            (field.size==8&&!(field.flags&1))){valid=false;break;}
                    plan.gap_size=std::max(plan.gap_size,std::uint64_t(field.offset+field.size));
                    if(found!=keys.end()) {
                        auto& slot=plan.gap[std::size_t(found-keys.begin())];
                        if(slot)valid=false;
                        slot=&field;
                    }
                }
                for(std::size_t n=0;n<keys.size();++n)if(!keys[n].empty()&&!plan.gap[n])valid=false;
                if(!valid)plan.gap_size=0;
            }
            plan.supplement=(uses&perfsage::facts::export_supplement)||present||perfsage::facts::supplemental_header(name);
            if(name=="sched_switch")plan.supplement=std::any_of(item.second.fields.begin(),item.second.fields.end(),
                [](const auto& field){return field.name=="next_info";});
            if(!plan.payload||(metadata_only==2&&item.second.scheduler&&!present)) {
                std::unordered_map<std::string,const Field*> last;
                for(const auto& field:item.second.fields)if(field.name.rfind("common_",0)!=0)last[field.output_name()]=&field;
                for(const auto& field:item.second.fields) {
                    if(field.name=="common_pid")plan.header_fields.push_back({&field,true,false});
                    else if(field.name.rfind("common_",0)!=0) {
                        const auto& key=field.output_name();
                        // Catalogue scheduling observes identities, comms and wake success.
                        // Unusual priority/state encodings still require Builder's numeric validation.
                        const bool numeric=(field.flags&~1u)==0&&(field.size<8||(field.flags&1));
                        const bool retain=plan.payload&&(key=="pid"||key=="success"||key=="prev_pid"||
                            key=="next_pid"||key=="prev_tid"||key=="next_tid"||key=="prev_comm"||
                            key=="next_comm"||(!numeric&&(key=="pprio"||key=="nprio"||key=="pstate"||
                            key=="prev_prio"||key=="next_prio")));
                        plan.header_fields.push_back({&field,false,last.at(key)==&field,retain});
                    }
                }
            }
            decode_plans.emplace(item.first,std::move(plan));
        }
        for(const auto& segment:segments)if(segment.size%4096)
            perfsage::facts::note_trace_loss(captured_metadata,"sys_partial_raw_page",1);
        }
        const auto before=[](const Page& a,const Page& b) {
            return std::tie(a.stamp,a.offset)<std::tie(b.stamp,b.offset);
        };
        std::size_t segment=0;
        const auto scan_pages=[&](std::uint64_t count) {
            while(segment<segments.size()&&count) {
                auto& s=segments[segment];
                if(s.size<raw_page_size){++segment;continue;}
                const auto p=s.offset;
                const auto base=reader.number(p,8),cpu=reader.number(p+16,1);
                const auto delta=reader.number(p+17,4),length=reader.number(p+21,2);
                if(length)reader.pages.push_back({checked_stamp(base,delta),p,base,cpu});
                s.offset+=raw_page_size;s.size-=raw_page_size;--count;
            }
        };
        // Look ahead in half the existing block cache, leaving room for
        // unfinished page cursors. Start decoding while those blocks are hot.
        // For potentially wide indexes count nonempty pages before choosing
        // the record width, as on the mapped path.
        const bool stream=source&&!indexed&&(!shared_index||size<=(std::uint64_t{1}<<32));
        const auto finish_inventory=[&] {
            scan_pages(size/raw_page_size);
            std::sort(reader.pages.begin(),reader.pages.end(),before);
        };
        if(!indexed&&!stream)finish_inventory();
        bool regressed=false;
        const auto more_pages=[&] {
            const auto first=reader.pages.size();
            while(segment<segments.size()&&reader.pages.size()==first)
                scan_pages(8*SysBlocks::span/raw_page_size);
            if(first==reader.pages.size())return false;
            auto begin=reader.pages.begin()+first;
            std::sort(begin,reader.pages.end(),before);
            regressed=first&&before(*begin,reader.pages[first-1]);
            return !regressed;
        };
        for(;;) {
        bool collect_locks=catalogue_lock_format;
        perfsage::facts::Builder builder;
        for(const auto& item:std::get<perfsage::facts::Object>(captured_metadata.metadata.data))
            builder.store.metadata[item.first]=item.second;
        if(reuse_locks)for(const auto& item:*catalogue_locks)builder.store.metadata[item.first]=item.second;
        std::int64_t first_observed=-1,last_observed=0;
        for(std::size_t i=0;i<present_count;++i){if(!present_names||!present_names[i])throw std::runtime_error("invalid present adapter");builder.present_names.emplace_back(present_names[i]);}
        if(present_fields)for(std::size_t i=0;i<6;++i)builder.present_fields[i]=present_fields[i]?present_fields[i]:"";
        builder.present_continuous=present_continuous!=0;
        builder.catalogue_only=metadata_only==2;builder.selected_windows=metadata_only>=3;
        builder.startup_catalogue=startup_catalogue;
        builder.operation_preemption=metadata_only==4;
        builder.scheduler_constraints_only=metadata_only==1;
        for(std::size_t i=0;i<range_count;++i)builder.windows.emplace_back(ranges[2*i],ranges[2*i+1]);
        Cursor cursor;
        std::uint64_t payload_attempts=0,header_attempts=0;
        std::uint64_t skipped_outside_windows=0;
        perfsage::facts::Object header_counts;
        // Paired sources can replay this immutable index over different windows.
        std::uint64_t line=0;
        const bool wide=reader.pages.size()>(std::uint64_t{1}<<32)/raw_page_size;
        const auto record_count=wide?wide_records.size():records.size();
        // Each fixed SYS format overwrites the same fields on every valid
        // row. Reuse their map nodes locally, never in the shared index.
        std::unordered_map<std::uint32_t,perfsage::facts::Event> header_events;
        // Bind destinations once per format in wire order. Node addresses
        // survive rehash and no destination outlives this decode pass.
        struct SchedulerField {
            const Field* field;
            std::string* text=nullptr;
            std::int64_t* number=nullptr;
        };
        struct SchedulerRow {
            perfsage::facts::Event event{};
            perfsage::facts::SchedulerPayload payload;
            std::vector<SchedulerField> fields;
            static bool transition_field(std::string_view key) {
                return key=="prev_tid"||key=="next_tid"||key=="pstate"||key=="prev_pid"||
                    key=="next_pid"||key=="prev_state"||key=="pid"||key=="success";
            }
            void bind(const Format& format,bool sw,bool bounded,bool outside,bool catalogue) {
                auto& map=event.fields;
                const auto include=[outside](const Field& f) {
                    return f.name.rfind("common_",0)!=0&&(!outside||transition_field(f.output_name()));
                };
                for(const auto& field:format.fields)if(include(field))
                    if(!map.try_emplace(field.output_name()).second)bounded=false;
                const bool hm=map.count("prev_tid")!=0;
                bool typed=bounded&&(sw?(map.count(hm?"prev_tid":"prev_pid")&&map.count(hm?"next_tid":"next_pid")&&
                    map.count(hm?"pstate":"prev_state")):map.count("pid")!=0);
                if(typed)for(const auto& field:format.fields) {
                    if(field.name=="common_pid"){fields.push_back({&field,nullptr,&event.tid});continue;}
                    if(!include(field))continue;
                    const auto& key=field.output_name();
                    SchedulerField slot{&field};
                    if(sw) {
                        if(key==(hm?"prev_tid":"prev_pid"))slot.number=&payload.prev;
                        else if(key==(hm?"next_tid":"next_pid"))slot.number=&payload.next;
                        else if(key==(hm?"pprio":"prev_prio"))slot.number=&payload.prev_priority.emplace();
                        else if(key==(hm?"nprio":"next_prio"))slot.number=&payload.next_priority.emplace();
                        else if(hm&&key=="pstate")slot.number=&payload.pstate.emplace();
                        else if(!hm&&key=="prev_state")slot.text=&payload.state;
                        else if(key=="prev_comm")slot.text=&payload.prev_comm;
                        else if(key=="next_comm"){slot.text=&payload.next_comm;payload.has_next_comm=true;}
                        else if(!catalogue&&key=="next_info"){slot.text=&payload.next_info;payload.has_next_info=true;}
                    } else {
                        if(key=="pid")slot.number=&payload.next;
                        else if(key=="prio")slot.number=&payload.next_priority.emplace();
                        else if(key=="success")slot.number=&payload.success.emplace();
                        else if(!catalogue&&key=="comm")slot.text=&payload.next_comm;
                    }
                    // A textual, hex or unsigned 64-bit value can fail in
                    // Builder. Preserve the generic validation and its timing.
                    if(slot.number&&((field.flags&~1u)||(field.size==8&&!(field.flags&1)))) {
                        typed=false;break;
                    }
                    fields.push_back(slot);
                }
                if(typed){event.scheduler=&payload;map.clear();return;}
                fields.clear();
                for(const auto& field:format.fields) {
                    if(field.name=="common_pid")fields.push_back({&field,nullptr,&event.tid});
                    else if(include(field))fields.push_back({&field,&map.at(field.output_name())});
                }
            }
        };
        // Gap rows only contribute state transitions. Their field set and
        // damage checks are deliberately narrower than detailed rows.
        std::unordered_map<std::uint32_t,SchedulerRow> scheduler_rows,transition_rows;
        perfsage::facts::Event gap_event{};
        perfsage::facts::SchedulerPayload gap_payload;
        gap_event.scheduler=&gap_payload;
        SysWindowRun run;
        bool merging=false;
        try {
        while(replay_offsets?line<record_count:reader.next(cursor,more_pages)){
            if(regressed)break;
            const auto row_index=std::size_t(line%SysWindowRun::count);
            if(replay_offsets) {
                auto location=wide?wide_records[line]:records[line];
                if(!row_index) {
                    merging=!location;
                    if(merging) {
                        const auto* saved=records.data()+line;
                        using Run=SysWindowRun;
                        const auto first=std::int64_t(saved[Run::base_low]|
                            (std::uint64_t(saved[Run::base_high])<<32));
                        const auto last=first+std::int64_t(saved[Run::last_us])*1000;
                        if(reuse_locks&&max_events-line>=Run::count&&max_line>=saved[Run::line_bound]&&
                                !builder.retains(first,last+1)) {
                            if(cancelled&&*cancelled)throw std::runtime_error("trace parsing cancelled");
                            const auto payload=Run::replay(saved,builder,first,line);
                            if(first_observed<0)first_observed=first;
                            last_observed=last;line+=Run::count;
                            payload_attempts+=payload;skipped_outside_windows+=Run::count-payload;
                            continue;
                        }
                        Run::restore(reader,saved);
                        location=saved[Run::first_location];
                    }
                }
                if(merging&&row_index) {
                    if(!reader.next(cursor))throw std::runtime_error("incomplete indexed HiTrace run");
                } else {
                    const auto page_index=location/raw_page_size;
                    const auto& page=reader.pages[page_index];
                    const auto record=page.offset+location%raw_page_size;
                    cursor={checked_stamp(page.base,reader.number(record-6,4)),record,reader.number(record-2,2),page_index};
                    if(merging){reader.prior=cursor;reader.advance=true;}
                }
            }
            const auto [raw_timestamp,record,length,page_index]=cursor;
            const auto timestamp=perfsage::microsecond_ns(raw_timestamp);
            if((!replay_offsets||merging)&&length<2)continue;
            const auto id=std::uint32_t(reader.number(record,2));
            const auto decoded=decode_plans.find(id);
            if(decoded==decode_plans.end()) {
                if(replay_offsets&&!merging)throw std::runtime_error("indexed HiTrace event has no format");
                continue;
            }
            const auto& decode_plan=decoded->second;
            const auto& format=*decode_plan.format;
            const auto& event_name=*decode_plan.event_name;
            const auto& page=reader.pages[page_index];
            const auto cpu=page.cpu;
            if(!indexed&&store_offsets) {
                const auto location=page_index*raw_page_size+(record-page.offset);
                if(wide)wide_records.push_back(location);
                else records.push_back(static_cast<std::uint32_t>(location));
            }
            if(++line>max_events)throw FactsBudgetExceeded("trace event budget exceeded");
            if((line&4095)==1&&cancelled&&*cancelled)throw std::runtime_error("trace parsing cancelled");
            if(timestamp>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
                throw std::overflow_error("HiTrace event timestamp exceeds signed 64-bit fact limits");
            if(store_offsets&&source&&collect_locks&&!wide) {
                if(!row_index)run.start(reader,records.back(),timestamp);
                if(run.fits)run.fits=run.append(reader,decode_plan,cursor,timestamp,std::uint32_t(row_index));
                if(run.fits&&row_index+1==SysWindowRun::count)
                    std::copy_n(run.words.begin(),run.words[SysWindowRun::end],records.end()-SysWindowRun::count);
            }
            // Keep switch/wake transitions continuous without scheduler details.
            const bool outside=builder.selected_windows&&!builder.retains(
                static_cast<std::int64_t>(timestamp),static_cast<std::int64_t>(timestamp)+1);
            // The catalogue already proved the numeric field layout. On a
            // snapshot we retain no per-event offsets, but the same gap plan
            // used by indexed runs can hydrate just the transition columns.
            // Short records and tight budgets keep the full error path.
            if(outside&&indexed&&source&&source->snapshot&&format.scheduler&&
                    decode_plan.gap_size&&length>=decode_plan.gap_size&&decode_plan.body_bound<=max_line) {
                const auto& fields=decode_plan.gap;
                if(event_name=="sched_switch") {
                    gap_payload.prev=reader.signed_integer(record,length,*fields[0]);
                    gap_payload.next=reader.signed_integer(record,length,*fields[1]);
                    gap_payload.pstate=reader.signed_integer(record,length,*fields[2]);
                } else {
                    gap_payload.next=reader.signed_integer(record,length,*fields[0]);
                }
                gap_event.stamp=std::int64_t(timestamp);gap_event.line=std::int64_t(line);
                gap_event.cpu=std::int64_t(cpu);gap_event.kind=event_name;
                ++payload_attempts;
                if(first_observed<0)first_observed=gap_event.stamp;
                last_observed=gap_event.stamp;
                builder.consume_decoded(gap_event,perfsage::facts::analysis_payload,false,false);
                continue;
            }
            if(outside&&!decode_plan.source_resource&&!format.scheduler) {
                if(format.marker&&!reuse_locks) {
                    try {
                        std::int64_t tid=0;std::string marker;
                        for(const auto& field:format.fields) {
                            if(field.name=="common_pid")tid=reader.signed_integer(record,length,field);
                            else if(field.name=="buf"||field.name=="buffer"||field.name=="str")marker=reader.field(record,length,field);
                        }
                        const auto process=processes.find(tid);
                        perfsage::analysis::observe_lock_namespace(builder.store,tid,process==processes.end()?0:process->second,marker);
                    } catch(const std::runtime_error&) { /* No usable identity evidence; preserve strict fact selection. */ }
                }
                if(first_observed<0)first_observed=static_cast<std::int64_t>(timestamp);
                last_observed=static_cast<std::int64_t>(timestamp);++skipped_outside_windows;continue;
            }
            if(metadata_only==1) {
                if(first_observed<0)first_observed=static_cast<std::int64_t>(timestamp);
                last_observed=static_cast<std::int64_t>(timestamp);
                if(!decode_plan.supplement&&!format.marker)continue; // identity markers remain compact source facts
            }
            // Catalogue-mode Builder uses scheduler records for thread identity and skips their timelines.
            if(metadata_only==2&&!decode_plan.catalogue) {
                if(first_observed<0)first_observed=static_cast<std::int64_t>(timestamp);
                last_observed=static_cast<std::int64_t>(timestamp);continue;
            }
            // Use the same bound numeric destinations in both passes. The
            // catalogue only needs identities, but must still visit every
            // field. Keep the header decoder for aliases, textual numbers
            // and exact size accounting when the bound exceeds the budget.
            SchedulerRow* reuse=nullptr;
            if(decode_plan.payload&&format.scheduler&&!decode_plan.text_body&&!decode_plan.present) {
                auto [it,inserted]=(outside?transition_rows:scheduler_rows).try_emplace(id);
                reuse=&it->second;
                if(inserted)reuse->bind(format,event_name=="sched_switch",decode_plan.body_bound<=max_line,
                    outside,metadata_only==2);
            }
            if(!decode_plan.payload||(metadata_only==2&&format.scheduler&&!decode_plan.present&&
                    (!reuse||!reuse->event.scheduler))) {
                if(decode_plan.payload)++payload_attempts;
                else {
                    ++header_attempts;
                    auto& count=header_counts[event_name];count=count.integer()+1;
                }
                // Validate the same record/identity/line-budget contract without
                // formatting unused values or allocating body/field maps.
                std::int64_t tid=0;std::uint64_t body_size=0,body_fields=0;
                auto& event=header_events[id];
                const bool bounded=decode_plan.body_bound<=max_line;
                try {
                    for(const auto& planned:decode_plan.header_fields) {
                        const auto& field=*planned.field;
                        if(planned.identity)tid=reader.signed_integer(record,length,field);
                        else if(bounded&&!(planned.retain&&planned.body)) {
                            if((field.flags&2)&&field.ninfo==NinfoLayout::none)reader.string_field(record,length,field);
                            else reader.integer(record,length,field);
                        }
                        else {
                            const auto& key=field.output_name();
                            std::size_t size_;
                            if(planned.retain&&planned.body) {
                                auto value=reader.field(record,length,field);
                                size_=value.size();
                                event.fields[key]=std::move(value);
                            } else if(field.ninfo!=NinfoLayout::none)size_=reader.field(record,length,field).size();
                            else size_=reader.field_size(record,length,field);
                            if(planned.body){body_size+=key.size()+1+size_;++body_fields;}
                        }
                    }
                }catch(const std::overflow_error&){throw;}
                 catch(const std::runtime_error&){
                    builder.note_quality(std::int64_t(line),"malformed_hitrace_event_payload_skipped");continue;
                 }
                if(body_fields)body_size+=body_fields-1;
                if(body_size>max_line)throw FactsBudgetExceeded("decoded event exceeds record budget");
                const auto name=names.find(tid);
                event.stamp=std::int64_t(timestamp);
                event.tid=tid;
                event.cpu=std::int64_t(cpu);
                event.line=std::int64_t(line);
                event.kind=event_name;
                event.name=tid==0?"<idle>":name==names.end()?"<...>":name->second;
                builder.consume(std::move(event));
                if(first_observed<0)first_observed=std::int64_t(timestamp);
                last_observed=std::int64_t(timestamp);continue;
            }
            ++payload_attempts;
            if(event_name=="mm_filemap_add_to_page_cache"&&
                    !(filemap_plan(format).dev->flags&2)) {
                const auto plan=filemap_plan(format); // invalid schema fails explicitly
                try {
                    const auto row=filemap_row(reader,plan,record,length,timestamp,cpu);
                    std::ostringstream ino;ino<<"0x"<<std::hex<<row.ino;
                    const auto name=names.find(row.tid);
                    perfsage::facts::Event event{static_cast<std::int64_t>(row.stamp),row.tid,row.cpu,
                        static_cast<std::int64_t>(line),"mm_filemap_add_to_page_cache",
                        name==names.end()?"<...>":name->second,"",{}};
                    event.fields["dev"]=std::to_string(row.major)+":"+std::to_string(row.minor);
                    event.fields["ino"]=ino.str();
                    if(row.order>=0)event.fields["order"]=std::to_string(row.order);
                    builder.consume(std::move(event));
                    auto fact=builder.store.event_rows("filemap_events")[builder.store.event_rows("filemap_events").size()-1].project();
                    fact["cpu"]=row.cpu;fact["source_offset"]=static_cast<std::int64_t>(row.offset);
                    fact["source_reference"]="sys_byte_offset";
                    builder.store.replace_last_event("filemap_events",std::move(fact));
                }catch(const std::runtime_error&) {
                    builder.note_quality(std::int64_t(line),"malformed_hitrace_filemap_payload_skipped");
                }
                if(first_observed<0)first_observed=static_cast<std::int64_t>(timestamp);
                last_observed=static_cast<std::int64_t>(timestamp);
                continue;
            }
            perfsage::facts::Event ordinary{};
            auto& e=reuse?reuse->event:ordinary;
            e.stamp=std::int64_t(timestamp);e.tid=0;e.cpu=std::int64_t(cpu);e.line=std::int64_t(line);e.kind=event_name;
            std::vector<std::pair<std::string,std::string>> values;
            try{
                if(reuse) {
                    for(const auto& [field,destination,number]:reuse->fields) {
                        if(number)*number=reader.signed_integer(record,length,*field);
                        else if((field->flags&2)&&field->ninfo==NinfoLayout::none) {
                            const auto text=reader.string_field(record,length,*field);
                            if(destination)destination->assign(text);
                        } else if(destination)*destination=reader.field(record,length,*field);
                        else reader.integer(record,length,*field);
                    }
                } else for(const auto& field:format.fields){
                    if(field.name=="common_pid")e.tid=reader.signed_integer(record,length,field);
                    if(field.name.rfind("common_",0)==0)continue;
                    if(decode_plan.marker_body) {
                        auto value=reader.field(record,length,field);
                        if(&field==decode_plan.marker_body)e.body=std::move(value);
                        continue;
                    }
                    const auto& key=field.output_name();
                    if(outside&&format.scheduler&&!SchedulerRow::transition_field(key))continue;
                    auto value=reader.field(record,length,field);
                    if(decode_plan.text_body&&!format.marker) {
                        e.fields[key]=value;
                        const auto previous=std::find_if(values.begin(),values.end(),[&](const auto& v){return v.first==key;});
                        if(previous==values.end())values.emplace_back(key,std::move(value));else previous->second=std::move(value);
                    }else e.fields[key]=std::move(value);
                }
            }catch(const std::overflow_error&){throw;}
             catch(const std::runtime_error&){
                // Preserve the reference reader's skip/no-continuity-reset
                // behavior, but do not report complete family coverage when
                // a recognized binary event could not be decoded.
                // A bad auxiliary marker field may leave a usable body for
                // the narrower outside-window reader. Replay in source order.
                if(format.marker)collect_locks=false;
                builder.note_quality(std::int64_t(line),"malformed_hitrace_event_payload_skipped");
                continue;
             }
            if(format.marker){if(!decode_plan.marker_body)for(const auto* key:{"buf","buffer","str"})if(e.fields.count(key)){e.body=e.fields.at(key);break;}}
            else if(decode_plan.text_body)for(const auto& v:values){if(!e.body.empty())e.body+=' ';e.body+=v.first;e.body+='=';e.body+=v.second;}
            // The fact builder consumes typed fields for scheduler/resource
            // events. Keep the original decoded-text budget without allocating
            // a second key=value representation that no consumer reads.
            std::uint64_t body_size=e.body.size();
            if(!format.marker&&!decode_plan.text_body&&!e.scheduler) {
                for(const auto& field:e.fields)body_size+=field.first.size()+1+field.second.size();
                if(!e.fields.empty())body_size+=e.fields.size()-1;
            }
            if(body_size>max_line)throw FactsBudgetExceeded("decoded event exceeds record budget");
            if(!outside||!reuse) {
                const auto name=names.find(e.tid);e.name=e.tid==0?"<idle>":name==names.end()?"<...>":name->second;
            }
            if(format.marker&&!reuse_locks) {
                const auto process=processes.find(e.tid);
                perfsage::analysis::observe_lock_namespace(builder.store,e.tid,process==processes.end()?0:process->second,e.body);
                if(builder.selected_windows&&!builder.retains(e.stamp,e.stamp+1))continue;
            }
            if(first_observed<0)first_observed=e.stamp;last_observed=e.stamp;
            if(metadata_only==1) {
                const bool marker=format.marker;
                const bool metadata_event=decode_plan.supplement&&(!marker||decode_plan.present);
                const bool metadata_marker=marker&&((e.name=="sh"&&e.body.rfind("B|66666|TestScenarios_",0)==0)||
                    e.body.rfind("S|",0)==0||e.body.rfind("F|",0)==0||
                    e.body.rfind("C|",0)==0||sys_trim(e.body).rfind("trace_event_clock_sync:",0)==0);
                if(!metadata_event&&!metadata_marker)continue;
            }
            builder.consume(std::move(e));
        }
        } catch(const std::runtime_error&) {
            // An unseen earlier page can change which record fails first.
            // Finish checking page headers before reporting a speculative error.
            if(!stream||segment==segments.size()||(cancelled&&*cancelled))throw;
            while(more_pages()){}
            if(!regressed)throw;
        }
        // Also applies when next() stopped with no active cursor.
        if(regressed) {
            // No facts have escaped. Retain every scanned header, order the
            // full directory once and rebuild only the provisional results.
            finish_inventory();
            reader.position=0;reader.advance=false;reader.prior={};reader.heap={};
            records.clear();regressed=false;
            continue;
        }
        if(cancelled&&*cancelled)throw std::runtime_error("trace parsing cancelled");
        builder.store.metadata["sys_sections"]=shared_index?section_inventory:std::move(section_inventory);
        builder.finish(names,processes);
        if(collect_locks) {
            auto& locks=catalogue_locks.emplace();
            for(const auto* key:{"lock_namespace_processes","lock_namespace_threads"}) {
                const auto& table=builder.store.metadata.at(key);
                if(!table.null())locks.emplace(key,table);
            }
        }
        if(header_offset)builder.store.metadata["sys_annotation_prefix_bytes"]=std::int64_t(header_offset);
        builder.store.decode_statistics=perfsage::facts::Object{
            {"schema",perfsage::facts::event_registry_version},{"status","measured"},
            {"mode",metadata_only==1?"official_export_supplement":(metadata_only==2||startup_catalogue)?"frame_catalogue":builder.selected_windows?"frame_windows":"complete_analysis"},
            {"records_scanned",std::int64_t(line)},
            {"payload_attempts",std::int64_t(payload_attempts)},
            {"header_only_attempts",std::int64_t(header_attempts)},
            {"skipped_outside_windows",std::int64_t(skipped_outside_windows)},
            {"header_only_by_event",std::move(header_counts)}};
        if(metadata_only) {
            builder.store.first=first_observed;builder.store.last=last_observed;
            if(metadata_only==1) {
                builder.store.metadata["supplement_scanned_events"]=static_cast<std::int64_t>(line);
                builder.store.metadata["source_ref_kind"]="source_line";
            }
        }
        if(builder.selected_windows) {
            perfsage::facts::Array selected;
            for(const auto& range:builder.windows)selected.emplace_back(perfsage::facts::Array{range.first,range.second});
            builder.store.metadata["fact_windows"]=std::move(selected);
            builder.store.metadata["fact_selection_policy"]="event-time-with-source-resource-state/2";
        }
        if(source){reader.active=nullptr;reader.blocks.reset();}
        *output=perfsage::facts::own(std::move(builder.store));
        if(shared_index&&!indexed) {
            *shared_index=std::move(index);
        }
        return 0;
        }
    }catch(const FactsBudgetExceeded& e){sys_facts_error=e.what();return 3;}
     catch(const std::exception& e){sys_facts_error=e.what();return 1;}catch(...){sys_facts_error="native SYS fact allocation failed";return 1;}
}

int perfsage_sys_block_facts_build(const perfsage::unit::WindowSourceIndex& source,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* names,std::size_t count,
    const char* const* fields,int continuous,void** output)noexcept {
    return sys_facts_build(nullptr,source.source_bytes,max_bytes,max_events,max_line,cancelled,
        names,count,fields,continuous,output,0,nullptr,0,nullptr,false,&source);
}
SYS_API int perfsage_sys_facts_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* present_names,std::size_t present_count,
    const char* const* present_fields,int present_continuous,void** output)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,present_names,present_count,
        present_fields,present_continuous,output,false);
}
// Native export supplementation: scan once, retain only missing metadata
// families. No second scheduler/function fact store or Python event projection.
SYS_API int perfsage_sys_metadata_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* present_names,std::size_t present_count,
    const char* const* present_fields,int present_continuous,void** output)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,present_names,present_count,
        present_fields,present_continuous,output,true);
}

SYS_API int perfsage_sys_catalogue_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* names,std::size_t count,
    const char* const* fields,int continuous,void** output)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,names,count,fields,continuous,output,2);
}
int perfsage_sys_startup_catalogue_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* names,std::size_t count,
    const char* const* fields,int continuous,void** output)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,names,count,fields,continuous,
        output,0,nullptr,0,nullptr,true);
}
SYS_API int perfsage_sys_window_facts_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* names,std::size_t count,
    const char* const* fields,int continuous,void** output,const std::int64_t* ranges,std::size_t range_count)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,names,count,fields,continuous,output,3,ranges,range_count);
}

int perfsage_sys_indexed_facts_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* names,std::size_t count,
    const char* const* fields,int continuous,void** output,int mode,
    const std::int64_t* ranges,std::size_t range_count,std::shared_ptr<void>& index,
    const perfsage::unit::WindowSourceIndex* source)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,names,count,fields,continuous,
        output,mode,ranges,range_count,&index,false,source);
}

int perfsage_sys_operation_scheduler_build(const unsigned char* data,std::uint64_t size,
    std::uint64_t max_bytes,std::uint64_t max_events,std::uint64_t max_line,
    const std::uint32_t* cancelled,const char* const* names,std::size_t count,
    const char* const* fields,int continuous,void** output,const std::int64_t* ranges,std::size_t range_count)noexcept {
    return sys_facts_build(data,size,max_bytes,max_events,max_line,cancelled,names,count,fields,continuous,output,4,ranges,range_count);
}

#endif // PERFSAGE_REFERENCE_PARSERS_ONLY

// A separate narrow capability: no all-event merge, text rendering or Python
// event objects. Source offsets are byte references, never synthetic line IDs.
SYS_API int perfsage_sys_filemap_abi() noexcept {return 1;}
SYS_API int perfsage_sys_filemap_scan(void* context,std::uint64_t limit,const SysFilemap** rows,
                                    std::uint64_t* count,std::uint64_t* scanned,
                                    std::uint64_t* malformed) noexcept {
    auto& r=*static_cast<Reader*>(context);r.filemaps.clear();*count=0;*scanned=0;*malformed=0;*rows=nullptr;
    try {
        if(!r.error.empty()) throw std::runtime_error(r.error);
        std::vector<FilemapPlan> plans(65536);std::vector<bool> known(65536,false),selected(65536,false);
        bool any=false;
        for(const auto& entry:r.formats) {
            if(entry.first>=plans.size()) throw std::runtime_error("invalid HiTrace event ID");
            known[entry.first]=true;
            if(!entry.second.filemap) continue;
            any=true;selected[entry.first]=true;plans[entry.first]=filemap_plan(entry.second);
        }
        if(!any) return 0;
        for(const auto& page:r.pages) {
            const auto end=page.offset+4096;
            for(auto cursor=page.offset+17;cursor<=end && end-cursor>=6;) {
                auto delta=r.number(cursor,4),length=r.number(cursor+4,2);cursor+=6;
                if(!length) break;
                if(length>end-cursor) throw std::runtime_error("raw event exceeds page");
                if(length>=2) {
                    auto id=r.number(cursor,2);
                    if(known[id] && ++*scanned>r.maximum) throw std::runtime_error("trace event budget exceeded");
                    if(selected[id]) {
                        const auto& p=plans[id];
                        try {
                            if(delta>std::numeric_limits<std::uint64_t>::max()-page.base)
                                throw std::runtime_error("filemap timestamp overflow");
                            if(r.filemaps.size()>=limit) throw std::length_error("filemap row budget exceeded");
                            r.filemaps.push_back(filemap_row(r,p,cursor,length,page.base+delta,page.cpu));
                        } catch(const std::runtime_error&) {++*malformed;}
                    }
                }
                cursor+=(length+3)&~std::uint64_t(3);
            }
        }
        std::sort(r.filemaps.begin(),r.filemaps.end(),[](const SysFilemap& a,const SysFilemap& b) {
            return std::tie(a.stamp,a.offset)<std::tie(b.stamp,b.offset);
        });
        for(auto& row:r.filemaps)row.stamp=perfsage::microsecond_ns(row.stamp);
        *rows=r.filemaps.data();*count=r.filemaps.size();return 0;
    } catch(const std::exception& e) {r.error=e.what();}
      catch(...) {r.error="native filemap scan failure";}
    r.filemaps.clear();return -1;
}
