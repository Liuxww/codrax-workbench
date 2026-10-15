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
struct Field { std::string name; std::int64_t offset,size; std::uint32_t flags; };
struct Format { std::vector<Field> fields; bool marker,scheduler,filemap; };
// Tie ordering is exactly the Python reference heap tuple, including cursor.
using Cursor=std::tuple<std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t>;
struct Page { std::uint64_t stamp,offset,base,cpu; };
struct Reader {
    const unsigned char* data; std::uint64_t size,line=0,maximum,position=0;
    std::vector<Page> pages;
    std::priority_queue<Cursor,std::vector<Cursor>,std::greater<Cursor>> heap;
    std::unordered_map<std::uint32_t,Format> formats;
    std::vector<SysRow> rows; std::string text,error,scheduler_values;
    std::vector<SysFilemap> filemaps;
    bool advance=false; Cursor prior;
    Reader(const unsigned char* p,std::uint64_t n,std::uint64_t budget):data(p),size(n),maximum(budget) {}
    std::uint64_t number(std::uint64_t p,std::uint64_t n) const {
        if(p>size || n>size-p || n>8) throw std::runtime_error("raw event exceeds page");
        std::uint64_t value=0;
        for(std::uint64_t i=0;i<n;++i) value|=std::uint64_t(data[p+i])<<(8*i);
        return value;
    }
    void add(std::uint64_t cursor,std::uint64_t end,std::uint64_t base,std::uint64_t cpu) {
        if(cursor>end || end-cursor<6) return;
        auto delta=number(cursor,4),length=number(cursor+4,2);cursor+=6;
        if(!length) return;
        if(length>end-cursor) throw std::runtime_error("raw event exceeds page");
        heap.emplace(base+delta,cursor,length,end,base,cpu);
    }
    bool next(Cursor& value) {
        if(advance) {
            advance=false;
            auto [stamp,cursor,length,end,base,cpu]=prior;(void)stamp;
            add(cursor+((length+3)&~std::uint64_t(3)),end,base,cpu);
        }
        while(position<pages.size() && (heap.empty() || pages[position].stamp<=std::get<0>(heap.top()))) {
            const auto page=pages[position++];add(page.offset+17,page.offset+4096,page.base,page.cpu);
        }
        if(heap.empty()) return false;
        value=heap.top();heap.pop();prior=value;advance=true;return true;
    }
    std::uint64_t integer(std::uint64_t record,std::uint64_t length,const Field& f,bool string=false) {
        if(f.offset<0 || (f.size!=1 && f.size!=2 && f.size!=4 && f.size!=8) ||
           std::uint64_t(f.offset)>length || std::uint64_t(f.size)>length-std::uint64_t(f.offset))
            throw std::runtime_error(std::string(string ? "event string field exceeds record: " : "event field exceeds record: ")+f.name);
        auto value=number(record+std::uint64_t(f.offset),std::uint64_t(f.size));
        if((f.flags&1) && f.size<8 && (value&(std::uint64_t(1)<<(f.size*8-1))))
            value|=(~std::uint64_t(0))<<(f.size*8);
        return value;
    }
    std::string field(std::uint64_t record,std::uint64_t length,const Field& f) {
        if(f.flags&2) {
            if(f.offset<0 || f.size<0 || std::uint64_t(f.offset)>length ||
               std::uint64_t(f.size)>length-std::uint64_t(f.offset))
                throw std::runtime_error("event string field exceeds record: "+f.name);
            auto offset=std::uint64_t(f.offset),size_=std::uint64_t(f.size);
            if(f.flags&4) {
                auto location=integer(record,length,f,true);offset=location&65535;size_=(location>>16)&65535;
                if(offset>length || size_>length-offset) return {};
            }
            const char* p=reinterpret_cast<const char*>(data+record+offset);
            const void* zero=std::memchr(p,0,static_cast<std::size_t>(size_));
            return std::string(p,zero ? static_cast<const char*>(zero)-p : static_cast<std::size_t>(size_));
        }
        auto value=integer(record,length,f);
        if(f.flags&8) {
            std::ostringstream out;out<<"0x";
            if((f.flags&1) && static_cast<std::int64_t>(value)<0) out<<'-'<<std::hex<<(~value+1);
            else out<<std::hex<<value;
            return out.str();
        }
        return f.flags&1 ? std::to_string(static_cast<std::int64_t>(value)) : std::to_string(value);
    }
    void decode(const Cursor& cursor,std::uint32_t id,SysRow& row) {
        auto record=std::get<1>(cursor),length=std::get<2>(cursor);
        const auto& format=formats.at(id);
        const Field* pid=nullptr;
        for(const auto& f:format.fields) if(f.name=="common_pid") pid=&f;
        row.pid=pid ? static_cast<std::int64_t>(integer(record,length,*pid)) : 0;
        std::vector<std::pair<std::string,std::string>> values;
        for(const auto& f:format.fields) {
            if(f.name.compare(0,7,"common_")==0) continue;
            auto value=field(record,length,f);
            auto old=std::find_if(values.begin(),values.end(),[&](const auto& v){return v.first==f.name;});
            if(old==values.end()) values.emplace_back(f.name,std::move(value));else old->second=std::move(value);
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
            SysRow row{};row.line=r.line;row.stamp=std::get<0>(cursor);row.cpu=std::get<5>(cursor);row.id=id;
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

// A separate narrow capability: no all-event merge, text rendering or Python
// event objects. Source offsets are byte references, never synthetic line IDs.
SYS_API int perfsage_sys_filemap_abi() noexcept {return 1;}
SYS_API int perfsage_sys_filemap_scan(void* context,std::uint64_t limit,const SysFilemap** rows,
                                    std::uint64_t* count,std::uint64_t* scanned,
                                    std::uint64_t* malformed) noexcept {
    auto& r=*static_cast<Reader*>(context);r.filemaps.clear();*count=0;*scanned=0;*malformed=0;*rows=nullptr;
    try {
        if(!r.error.empty()) throw std::runtime_error(r.error);
        struct Plan { const Field *pid=nullptr,*dev=nullptr,*ino=nullptr,*order=nullptr; };
        std::vector<Plan> plans(65536);std::vector<bool> known(65536,false),selected(65536,false);
        bool any=false;
        for(const auto& entry:r.formats) {
            if(entry.first>=plans.size()) throw std::runtime_error("invalid HiTrace event ID");
            known[entry.first]=true;
            if(!entry.second.filemap) continue;
            any=true;selected[entry.first]=true;auto& p=plans[entry.first];
            for(const auto& f:entry.second.fields) {
                if(f.name=="common_pid") p.pid=&f;
                else if(f.name=="s_dev" || f.name=="dev") p.dev=&f;
                else if(f.name=="i_ino" || f.name=="ino") p.ino=&f;
                else if(f.name=="order") p.order=&f;
            }
            if(!p.pid || !p.dev || !p.ino) throw std::runtime_error("filemap format lacks pid/dev/ino");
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
                            auto dev=r.integer(cursor,length,*p.dev),ino=r.integer(cursor,length,*p.ino);
                            auto tid=static_cast<std::int64_t>(r.integer(cursor,length,*p.pid));
                            auto order=p.order ? static_cast<std::int64_t>(r.integer(cursor,length,*p.order)) : -1;
                            // Kernel dev_t, not the userspace encoded st_dev layout.
                            if(dev>0xffffffffULL || order < -1 || order>30 || tid<0)
                                throw std::runtime_error("invalid filemap identity/order");
                            if(r.filemaps.size()>=limit) throw std::length_error("filemap row budget exceeded");
                            r.filemaps.push_back({page.base+delta,cursor,ino,dev>>20,dev&0xfffff,tid,
                                                 static_cast<std::int64_t>(page.cpu),order});
                        } catch(const std::runtime_error&) {++*malformed;}
                    }
                }
                cursor+=(length+3)&~std::uint64_t(3);
            }
        }
        std::sort(r.filemaps.begin(),r.filemaps.end(),[](const SysFilemap& a,const SysFilemap& b) {
            return std::tie(a.stamp,a.offset)<std::tie(b.stamp,b.offset);
        });
        *rows=r.filemaps.data();*count=r.filemaps.size();return 0;
    } catch(const std::exception& e) {r.error=e.what();}
      catch(...) {r.error="native filemap scan failure";}
    r.filemaps.clear();return -1;
}
