#include "fact_store.h"
#include "trace_source_metadata.h"
#include "native_result_transport.h"
#include "native_io_path.h"
#include "trace_engine.h"
#include "state_source.h"
#include "marker_semantics.h"
#include "event_decode_registry.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <functional>
#include <limits>
#include <set>
#include <sstream>
#include <tuple>
#include <memory>
#include <cmath>
#include <iomanip>
#include <regex>
#include <cstring>
#include <string_view>

namespace perfsage::facts {
bool valid_utf8(const std::string& value) noexcept{
    const auto* bytes=reinterpret_cast<const unsigned char*>(value.data());
    for(std::size_t i=0;i<value.size();){
        while(value.size()-i>=sizeof(std::uint64_t)){
            std::uint64_t word;
            std::memcpy(&word,bytes+i,sizeof(word));
            if(word&0x8080808080808080ULL)break;
            i+=sizeof(word);
        }
        if(i==value.size())break;
        const auto first=bytes[i];
        if(first<0x80){++i;continue;}
        std::size_t length=0;
        if(first>=0xc2&&first<=0xdf)length=2;
        else if(first>=0xe0&&first<=0xef)length=3;
        else if(first>=0xf0&&first<=0xf4)length=4;
        else return false;
        if(length>value.size()-i)return false;
        for(std::size_t j=1;j<length;++j)if((bytes[i+j]&0xc0)!=0x80)return false;
        if((first==0xe0&&bytes[i+1]<0xa0)||(first==0xed&&bytes[i+1]>=0xa0)||
           (first==0xf0&&bytes[i+1]<0x90)||(first==0xf4&&bytes[i+1]>=0x90))return false;
        i+=length;
    }
    return true;
}
std::string replace_invalid_utf8(const std::string& value){
    constexpr char replacement[]={char(0xef),char(0xbf),char(0xbd)};
    const auto* bytes=reinterpret_cast<const unsigned char*>(value.data());
    std::string output;output.reserve(value.size());
    for(std::size_t i=0;i<value.size();){
        const auto first=bytes[i];
        if(first<0x80){output.push_back(char(first));++i;continue;}
        std::size_t length=0;
        if(first>=0xc2&&first<=0xdf)length=2;
        else if(first>=0xe0&&first<=0xef)length=3;
        else if(first>=0xf0&&first<=0xf4)length=4;
        bool valid=length!=0&&length<=value.size()-i;
        if(valid)for(std::size_t j=1;j<length;++j)if((bytes[i+j]&0xc0)!=0x80){valid=false;break;}
        if(valid&&((first==0xe0&&bytes[i+1]<0xa0)||(first==0xed&&bytes[i+1]>=0xa0)||
                   (first==0xf0&&bytes[i+1]<0x90)||(first==0xf4&&bytes[i+1]>=0x90)))valid=false;
        if(valid){output.append(value,i,length);i+=length;continue;}
        output.append(replacement,sizeof(replacement));
        if(length&&length>value.size()-i){
            bool prefix=true;for(std::size_t j=1;i+j<value.size();++j)if((bytes[i+j]&0xc0)!=0x80){prefix=false;break;}
            i=prefix?value.size():i+1;continue;
        }
        ++i;
    }
    return output;
}
namespace {
struct IntegerRangeError : std::runtime_error {using std::runtime_error::runtime_error;};
static void load_poll(const std::uint32_t* cancelled,std::uint64_t& polls){
    if((++polls&4095u)==0u&&cancelled&&*cancelled)throw std::runtime_error("fact store load cancelled");
}
[[maybe_unused]] static std::int64_t signed_bits(std::uint64_t value){
    if(value<=std::uint64_t(std::numeric_limits<std::int64_t>::max()))return std::int64_t(value);
    return -1-std::int64_t(~value);
}
}
static const char* state_name(int kind){
    static const char* names[]={"unknown","running","runnable","sleep","d","io"};
    return kind>=0&&kind<=5?names[kind]:names[0];
}
namespace {
struct JsonStringSink {
    std::string text;
    void checkpoint()const noexcept{}
    void ensure(std::size_t)const noexcept{}
    void append(const char* bytes,std::size_t size){text.append(bytes,size);}
    void append(const std::string& value){append(value.data(),value.size());}
    void put(char value){text.push_back(value);}
};
struct ResultStringSink {
    std::string text;
    const std::uint32_t* cancelled;
    std::size_t limit;
    void checkpoint()const {
        const volatile std::uint32_t* flag=cancelled;
        if(flag&&*flag)throw ResultEncodingCancelled();
    }
    void ensure(std::size_t size)const {
        checkpoint();check_result_append(text.size(),size,limit);
    }
    void append(const char* bytes,std::size_t size){ensure(size);text.append(bytes,size);}
    void append(const std::string& value){append(value.data(),value.size());}
    void put(char value){ensure(1);text.push_back(value);}
};
struct ResultStreamSink {
    const std::function<void(const char*,std::size_t)>& write;
    const std::uint32_t* cancelled;std::size_t limit,total=0;
    std::string buffer;
    void checkpoint()const {
        const volatile std::uint32_t* flag=cancelled;
        if(flag&&*flag)throw ResultEncodingCancelled();
    }
    void ensure(std::size_t size)const {checkpoint();check_result_append(total,size,limit);}
    void flush(){checkpoint();if(!buffer.empty()){write(buffer.data(),buffer.size());buffer.clear();}}
    void append(const char* bytes,std::size_t size){
        ensure(size);total+=size;
        while(size) {
            const auto n=std::min<std::size_t>(65536-buffer.size(),size);
            buffer.append(bytes,n);bytes+=n;size-=n;
            if(buffer.size()==65536)flush();
        }
    }
    void append(const std::string& value){append(value.data(),value.size());}
    void put(char value){append(&value,1);}
};
template<class Sink> void quote(Sink& out,const std::string& value){
    constexpr char hex[]="0123456789abcdef";out.put('"');
    // The encoded value cannot be shorter than its raw UTF-8 byte sequence.
    out.ensure(value.size());std::size_t begin=0;
    for(std::size_t i=0;i<value.size();++i){
        if((i&4095u)==0u)out.checkpoint();
        const auto c=static_cast<unsigned char>(value[i]);
        if(c=='"'||c=='\\'||c<32){
            out.append(value.data()+begin,i-begin);
            if(c=='"'||c=='\\'){const char escaped[]={'\\',char(c)};out.append(escaped,2);}
            else {const char escaped[]={'\\','u','0','0',hex[c>>4],hex[c&15]};out.append(escaped,6);}
            begin=i+1;
        }
    }
    out.append(value.data()+begin,value.size()-begin);out.put('"');
}
template<class Sink> void json(Sink& out,const Value& v){
    out.checkpoint();
    if(v.null())out.append("null",4);
    else if(const auto* p=std::get_if<bool>(&v.data))out.append(*p?"true":"false",*p?4:5);
    else if(const auto* p=std::get_if<std::int64_t>(&v.data))out.append(std::to_string(*p));
    else if(const auto* p=std::get_if<std::string>(&v.data))quote(out,*p);
    else if(const auto* p=std::get_if<IdentityInteger>(&v.data))out.append(p->decimal);
    else if(const auto* p=std::get_if<double>(&v.data)){
        if(!std::isfinite(*p))throw std::runtime_error("non-finite number in native fact JSON");
        std::ostringstream stream;stream<<std::setprecision(17)<<*p;
        auto encoded=stream.str();if(encoded.find_first_of(".eE")==std::string::npos)encoded+=".0";
        out.append(encoded);}
    else if(const auto* p=std::get_if<Array>(&v.data)){
        out.put('[');bool first=true;for(const auto& item:*p){if(!first)out.put(',');first=false;json(out,item);}out.put(']');
    }else{
        out.put('{');bool first=true;for(const auto& item:std::get<Object>(v.data)){
            if(!first)out.put(',');first=false;quote(out,item.first);out.put(':');json(out,item.second);
        }out.put('}');
    }
}
} // namespace
std::string Value::json()const{JsonStringSink out;facts::json(out,*this);return std::move(out.text);}
std::string bounded_result_json(const Value& value,const std::uint32_t* cancelled,std::size_t limit){
    ResultStringSink out{{},cancelled,std::min(limit,result_transport_limit)};
    out.checkpoint();json(out,value);out.checkpoint();return std::move(out.text);
}
std::size_t stream_result_json(const Value& value,const std::function<void(const char*,std::size_t)>& write,
        const std::uint32_t* cancelled,std::size_t limit){
    return stream_result_json(value,write,cancelled,limit,nullptr);
}
std::size_t stream_result_json(const Value& value,const std::function<void(const char*,std::size_t)>& write,
        const std::uint32_t* cancelled,std::size_t limit,const ResultArrayView* findings){
    ResultStreamSink out{write,cancelled,std::min(limit,result_stream_limit),0,{}};
    out.buffer.reserve(65536);out.checkpoint();
    if(!findings)json(out,value);
    else {
        const auto* fields=std::get_if<Object>(&value.data);
        if(!fields||!fields->count("findings")||!std::holds_alternative<Array>(fields->at("findings").data))
            throw std::logic_error("streamed finding population requires a root findings array");
        out.put('{');bool first=true;
        for(const auto& item:*fields){
            if(!first)out.put(',');first=false;quote(out,item.first);out.put(':');
            if(item.first!="findings")json(out,item.second);
            else {out.put('[');for(std::size_t i=0;i<findings->size;++i){
                out.checkpoint();if(i)out.put(',');const auto row=findings->read(i);
                if(!row)throw std::logic_error("streamed finding row unavailable");json(out,*row);
            }out.put(']');}
        }out.put('}');
    }
    out.flush();return out.total;
}
static void validate_value(const Value&,int);

// Common references have a 40-bit byte offset, 22-bit schema and one
// nested-value flag. Bit 63 selects the unmodified wide descriptor.
static constexpr std::uint64_t wide_row_bit=std::uint64_t{1}<<63;
static constexpr std::uint64_t nested_row_bit=std::uint64_t{1}<<62;
static constexpr std::uint64_t row_offset_mask=(std::uint64_t{1}<<40)-1;
static constexpr std::uint32_t row_schema_mask=(1u<<22)-1;
void CompactRows::append_row(Row row){
    const auto schema=row.schema==UINT32_MAX?row_schema_mask:row.schema;
    if(row.offset>row_offset_mask||(row.schema!=UINT32_MAX&&schema>=row_schema_mask)){
        wide_rows_.push_back(row);
        rows_.push_back(wide_row_bit|(wide_rows_.size()-1));
    }else rows_.push_back(row.offset|(std::uint64_t(schema)<<40)|(row.nested?nested_row_bit:0));
}
CompactRows::Row CompactRows::resolve_row(std::uint64_t ref)const noexcept{
    if(ref&wide_row_bit)return wide_rows_[std::size_t(ref&~wide_row_bit)];
    const auto schema=std::uint32_t(ref>>40)&row_schema_mask;
    return {std::size_t(ref&row_offset_mask),schema==row_schema_mask?UINT32_MAX:schema,bool(ref&nested_row_bit)};
}

// Keep the exact scalar bits. The low three tag bits identify the Value
// alternative, the rest give the payload length. Zero needs only the tag.
// memcpy uses native byte order here; FactWireWriter always emits the original
// fixed-width representation, including signed integers and floating -0.
void CompactRows::append_cell(Cell cell){
    const auto append=[&](auto bits){
        const auto offset=cells_.size();
        cells_.resize(offset+1+sizeof(bits));
        cells_[offset]=std::uint8_t(cell.type|(sizeof(bits)<<3));
        std::memcpy(cells_.data()+offset+1,&bits,sizeof(bits));
    };
    if(!cell.bits)cells_.push_back(cell.type);
    else if(cell.bits<=UINT8_MAX)append(std::uint8_t(cell.bits));
    else if(cell.bits<=UINT16_MAX)append(std::uint16_t(cell.bits));
    else if(cell.bits<=UINT32_MAX)append(std::uint32_t(cell.bits));
    else append(cell.bits);
}
std::size_t CompactRows::cell_offset(const Row& row,std::size_t column)const noexcept{
    auto cursor=row.offset;
    for(std::size_t i=0;i<column;++i)cursor+=1+(cells_[cursor]>>3);
    return cursor;
}
CompactRows::Cell CompactRows::read_cell(std::size_t& cursor)const noexcept{
    const auto tag=cells_[cursor++];
    const auto load=[&](auto bits){
        std::memcpy(&bits,cells_.data()+cursor,sizeof(bits));
        cursor+=sizeof(bits);
        return std::uint64_t(bits);
    };
    Cell cell;cell.type=tag&7;
    switch(tag>>3){
        case 1:cell.bits=cells_[cursor++];break;
        case 2:cell.bits=load(std::uint16_t{});break;
        case 4:cell.bits=load(std::uint32_t{});break;
        case 8:cell.bits=load(std::uint64_t{});break;
    }
    return cell;
}

void CompactRows::append(Value value){
    auto* object=std::get_if<Object>(&value.data);
    const auto fallback=std::numeric_limits<std::uint32_t>::max();
    if(!object||std::any_of(object->begin(),object->end(),[](const auto& item){
        return item.second.data.index()>6;
    })) {append_row({fallback_.size(),fallback});fallback_.push_back(std::move(value));return;}
    // Most consecutive rows in an event family have the same ordered fields.
    // Compare in place before allocating a key vector for dictionary lookup.
    auto schema=rows_.empty()?fallback:resolve_row(rows_.back()).schema;
    if(schema==fallback||schemas_[schema].size()!=object->size()||
            !std::equal(schemas_[schema].begin(),schemas_[schema].end(),object->begin(),
                [](const auto& key,const auto& field){return key==field.first;})){
        std::vector<std::string> keys;keys.reserve(object->size());for(const auto& item:*object)keys.push_back(item.first);
        const auto found=schema_ids_.find(keys);
        if(found==schema_ids_.end()){
            if(schemas_.size()>=fallback)throw std::overflow_error("compact metadata schema limit exceeded");
            schema=static_cast<std::uint32_t>(schemas_.size());schemas_.push_back(keys);schema_ids_.emplace(std::move(keys),schema);
        }else schema=found->second;
    }
    const auto offset=cells_.size();bool nested=false;
    for(auto& item:*object){
        Cell cell;cell.type=static_cast<std::uint8_t>(item.second.data.index());
        if(const auto* v=std::get_if<bool>(&item.second.data))cell.bits=*v;
        else if(const auto* v=std::get_if<std::int64_t>(&item.second.data))std::memcpy(&cell.bits,v,sizeof(*v));
        else if(const auto* v=std::get_if<double>(&item.second.data))std::memcpy(&cell.bits,v,sizeof(*v));
        else if(auto* v=std::get_if<std::string>(&item.second.data)){
            // Finished families retain the authoritative ID -> text table.
            // Only an explicit later write needs reverse lookup again.
            if(string_ids_.empty()&&!strings_.empty())
                for(std::size_t i=0;i<strings_.size();++i)string_ids_.emplace(strings_[i],i);
            const auto [id,inserted]=string_ids_.try_emplace(*v,strings_.size());
            if(inserted)strings_.push_back(std::move(*v));
            cell.bits=id->second;
        }
        else if(cell.type==4||cell.type==5){
            nested=true;
            // Binder evidence lines are a pair of signed integers. Store the
            // pair inline in one shared column, never a heap array per event.
            const auto* pair=std::get_if<Array>(&item.second.data);
            if(pair&&pair->size()==2&&std::holds_alternative<std::int64_t>((*pair)[0].data)&&
               std::holds_alternative<std::int64_t>((*pair)[1].data)){
                cell.type=7;cell.bits=line_pairs_.size();
                line_pairs_.push_back({(*pair)[0].integer(),(*pair)[1].integer()});
            }else{
                cell.bits=fallback_.size();fallback_.push_back(std::move(item.second));
            }
        }
        append_cell(cell);
    }
    append_row({offset,schema,nested});
}
Value CompactRows::field_row(const Row& row,const std::string& key)const{
    if(row.schema==std::numeric_limits<std::uint32_t>::max())return fallback_[row.offset].at(key);
    const auto& schema=schemas_[row.schema];const auto found=std::lower_bound(schema.begin(),schema.end(),key);
    if(found==schema.end()||*found!=key)return {};
    auto position=cell_offset(row,std::size_t(found-schema.begin()));
    return cell_value(read_cell(position));
}
Value CompactRows::cell_value(Cell cell)const{
    if(cell.type==0)return {};if(cell.type==1)return bool(cell.bits);
    if(cell.type==2){std::int64_t result;std::memcpy(&result,&cell.bits,sizeof(result));return result;}
    if(cell.type==3)return strings_[std::size_t(cell.bits)];
    if(cell.type==4||cell.type==5)return fallback_[std::size_t(cell.bits)];
    if(cell.type==7){
        const auto& pair=line_pairs_[std::size_t(cell.bits)];
        return Array{pair[0],pair[1]};
    }
    double result;std::memcpy(&result,&cell.bits,sizeof(result));return result;
}
Value CompactRows::field(std::size_t index,const std::string& key)const{return field_row(resolve_row(rows_.at(index)),key);}
Value CompactRows::project(std::size_t index)const{
    const auto row=resolve_row(rows_.at(index));
    if(row.schema==std::numeric_limits<std::uint32_t>::max())return fallback_[row.offset];
    auto cursor=row.offset;Object result;
    for(const auto& key:schemas_[row.schema])result.emplace_hint(result.end(),key,cell_value(read_cell(cursor)));
    return result;
}
void CompactRows::replace_last(Value value){
    if(rows_.empty())throw std::out_of_range("cannot replace absent compact metadata row");
    const auto ref=rows_.back();rows_.pop_back();
    const auto row=resolve_row(ref);
    if(ref&wide_row_bit)wide_rows_.pop_back();
    if(row.schema==std::numeric_limits<std::uint32_t>::max())fallback_.pop_back();else {
        if(row.nested){
            auto cursor=row.offset,objects=fallback_.size(),pairs=line_pairs_.size();
            while(cursor<cells_.size()){
                const auto cell=read_cell(cursor);
                if(cell.type==4||cell.type==5)objects=std::min(objects,std::size_t(cell.bits));
                if(cell.type==7)pairs=std::min(pairs,std::size_t(cell.bits));
            }
            fallback_.resize(objects);line_pairs_.resize(pairs);
        }
        cells_.resize(row.offset);
    }
    append(std::move(value));
}
void CompactRows::sort(const std::string& key){
    // Most event families have one schema. Resolve the timestamp column
    // once, retaining Value::integer semantics on other types and layouts.
    if(rows_.size()<2)return;
    const auto schema=resolve_row(rows_.front()).schema;
    auto column=std::string::npos;
    if(schema!=std::numeric_limits<std::uint32_t>::max()){
        const auto& keys=schemas_[schema];
        const auto found=std::lower_bound(keys.begin(),keys.end(),key);
        if(found!=keys.end()&&*found==key)column=std::size_t(found-keys.begin());
    }
    const auto stamp=[&](const Row& row){
        if(row.schema!=schema||column==std::string::npos)return field_row(row,key).integer();
        auto cursor=cell_offset(row,column);
        const auto cell=read_cell(cursor);
        if(cell.type!=2)return cell_value(cell).integer();
        std::int64_t value;std::memcpy(&value,&cell.bits,sizeof(value));return value;
    };
    const auto less=[&](auto a,auto b){return stamp(resolve_row(a))<stamp(resolve_row(b));};
    if(!std::is_sorted(rows_.begin(),rows_.end(),less))std::stable_sort(rows_.begin(),rows_.end(),less);
}
void CompactRows::validate()const{
    for(const auto& text:strings_)if(!valid_utf8(text))throw std::runtime_error("invalid UTF-8 in compact metadata string");
    for(const auto& schema:schemas_)for(const auto& key:schema)if(!valid_utf8(key))throw std::runtime_error("invalid UTF-8 in compact metadata key");
    for(std::size_t cursor=0;cursor<cells_.size();){
        if((cells_[cursor]&7)!=6){cursor+=1+(cells_[cursor]>>3);continue;}
        const auto cell=read_cell(cursor);double v;std::memcpy(&v,&cell.bits,sizeof(v));
        if(!std::isfinite(v))throw std::runtime_error("non-finite number in native fact store");
    }
    for(const auto& row:fallback_)validate_value(row,2);
}
static std::string_view trim_view(std::string_view value){
    const auto a=value.find_first_not_of(" \t\r\n"),b=value.find_last_not_of(" \t\r\n");
    return a==std::string_view::npos?std::string_view():value.substr(a,b-a+1);
}
static std::string trim(std::string value){return std::string(trim_view(value));}
static bool parse_integer(std::string_view text,std::int64_t& output,int base=10){
    if(text.empty())return false;
    const char* first=text.data();const char* last=first+text.size();
    if(*first=='+')++first;
    if(base==0){base=10;if(last-first>2&&first[0]=='0'&&(first[1]=='x'||first[1]=='X')){first+=2;base=16;}}
    const auto r=std::from_chars(first,last,output,base);
    if(r.ec==std::errc::result_out_of_range)throw IntegerRangeError("integer exceeds signed 64-bit range");
    return r.ec==std::errc()&&r.ptr==last;
}
static Value number(const Fields& f,const std::string& name,bool required=false,int base=10){
    const auto i=f.find(name);std::int64_t result=0;
    if(i==f.end()){if(!required)return {};}
    else if(parse_integer(i->second,result,base))return result;
    throw std::runtime_error("missing, duplicate or invalid "+name);
}
static Value field(const Fields& f,const std::string& name){const auto i=f.find(name);return i==f.end()?Value():Value(i->second);}
namespace {
// Exact, observed-only layout of the two documented positional block request
// print layouts. Nothing is inferred from missing tokens.
struct BlockTextLayout {
    std::string dev,rwbs,cmd,comm;
    std::uint64_t sector=0,nr_sector=0,bytes=0;
    std::int64_t error=0;
    bool device_observed=false,rwbs_observed=false,command_observed=false,sector_observed=false,
        nr_sector_observed=false,bytes_observed=false,completion_value_observed=false,comm_observed=false;
};
static void block_skip_spaces(const std::string& body,std::size_t& cursor) {
    while(cursor<body.size()&&std::isspace(static_cast<unsigned char>(body[cursor])))++cursor;
}
// Reject digits that cannot stay inside signed 64-bit arithmetic. The request
// then keeps its range unobserved instead of wrapping.
static bool block_scan_unsigned(const std::string& body,std::size_t& cursor,std::uint64_t& value) {
    block_skip_spaces(body,cursor);
    const auto begin=cursor;std::uint64_t result=0;
    const auto limit=std::uint64_t((std::numeric_limits<std::int64_t>::max)());
    while(cursor<body.size()&&body[cursor]>='0'&&body[cursor]<='9') {
        const auto digit=std::uint64_t(body[cursor]-'0');
        if(result>limit/10||result*10+digit>limit)return false;
        result=result*10+digit;++cursor;
    }
    if(cursor==begin)return false;value=result;return true;
}
static bool block_expect(const std::string& body,std::size_t& cursor,char expected) {
    block_skip_spaces(body,cursor);
    if(cursor>=body.size()||body[cursor]!=expected)return false;
    ++cursor;return true;
}
// block_rq class:  "MAJOR,MINOR RWBS BYTES (CMD) SECTOR + NR_SECTOR [COMM]"
// block_rq_completion: "MAJOR,MINOR RWBS (CMD) SECTOR + NR_SECTOR [ERROR]"
static bool parse_block_rq_layout(const std::string& body,bool completion,BlockTextLayout& out) {
    std::size_t cursor=0;
    block_skip_spaces(body,cursor);
    std::uint64_t major=0,minor=0;
    if(!block_scan_unsigned(body,cursor,major))return false;
    if(cursor>=body.size()||(body[cursor]!=':'&&body[cursor]!=','))return false;
    ++cursor;
    if(!block_scan_unsigned(body,cursor,minor))return false;
    out.dev=std::to_string(major)+":"+std::to_string(minor);out.device_observed=true;
    block_skip_spaces(body,cursor);
    const auto rwbs_begin=cursor;
    while(cursor<body.size()&&body[cursor]>='A'&&body[cursor]<='Z'&&cursor-rwbs_begin<8)++cursor;
    if(cursor==rwbs_begin)return false;
    out.rwbs=body.substr(rwbs_begin,cursor-rwbs_begin);out.rwbs_observed=true;
    if(!completion) {
        block_skip_spaces(body,cursor);
        if(!block_scan_unsigned(body,cursor,out.bytes))return false;
        out.bytes_observed=true;
    }
    if(!block_expect(body,cursor,'('))return false;
    const auto command_begin=cursor;
    while(cursor<body.size()&&body[cursor]!=')'&&body[cursor]!='('&&cursor-command_begin<256)++cursor;
    if(cursor>=body.size()||body[cursor]!=')')return false;
    out.cmd=body.substr(command_begin,cursor-command_begin);out.command_observed=true;++cursor;
    if(!block_scan_unsigned(body,cursor,out.sector))return false;
    out.sector_observed=true;
    if(!block_expect(body,cursor,'+'))return false;
    if(!block_scan_unsigned(body,cursor,out.nr_sector))return false;
    out.nr_sector_observed=true;
    if(!block_expect(body,cursor,'['))return false;
    const auto tail_begin=cursor;
    while(cursor<body.size()&&body[cursor]!=']'&&cursor-tail_begin<256)++cursor;
    if(cursor>=body.size()||body[cursor]!=']')return false;
    const auto tail=body.substr(tail_begin,cursor-tail_begin);++cursor;
    block_skip_spaces(body,cursor);
    if(cursor!=body.size())return false;
    if(completion) {
        std::uint64_t magnitude=0;std::size_t value_cursor=0;bool negative=false;
        if(!tail.empty()&&tail[0]=='-'){negative=true;value_cursor=1;}
        if(!block_scan_unsigned(tail,value_cursor,magnitude)||value_cursor!=tail.size())return false;
        if(!negative&&magnitude>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))return false;
        out.error=negative?std::int64_t(0)-std::int64_t(magnitude):std::int64_t(magnitude);
        out.completion_value_observed=true;
    }else{out.comm=tail;out.comm_observed=true;}
    return true;
}
// 0 read, 1 write, 2 discard, 3 flush, 4 other, -1 unknown. Letters come from
// the kernel's blk_fill_rwbs; merging them into a direction is a projection,
// not a new observation, so an unrecognized letter stays unknown.
static std::int64_t block_request_direction(const std::string& rwbs) {
    if(rwbs.empty())return -1;
    bool read=false,write=false,discard=false,flush=false;
    for(const char letter:rwbs)switch(letter) {
        case 'R':case 'A':read=true;break;
        case 'W':write=true;break;
        case 'D':discard=true;break;
        case 'F':flush=true;break;
        case 'N':case 'M':case 'S':break;
        default:return -1;
    }
    if(discard)return 2;if(write)return 1;if(read)return 0;if(flush)return 3;return 4;
}
// New access-fact quality is independent of the frozen legacy measurement
// coverage. Missing request endpoints must remain visible without changing
// the old source quality count or the old io_intervals accounting.
void block_quality(Store& store,std::int64_t line,const std::string& reason) {
    auto& q=store.metadata["block_request_quality"];
    if(q.null())q=Object{{"count",0},{"samples",Array{}}};
    q["count"]=q.at("count").integer()+1;
    if(q.at("samples").items().size()<20)q["samples"].push(Object{{"line",line},{"reason",reason}});
}

}
Builder::Builder(){
    for(const char* family:{"priorities","next_info","cpu_frequencies","cpu_frequency_limits","blocked_reasons","thread_lifecycles","quality_reason_counts"})
        store.metadata[family]=Value::object();
    for(const char* family:{"binder_events","io_intervals","block_requests","filemap_events","interrupt_intervals","cpu_idle_intervals",
                            "present_signals","clock_sync_points","async_marker_endpoints","instant_markers","quality"})store.metadata[family]=Value::array();
    store.metadata["nonquantitative_state_counts"]=Value::object();
    store.metadata["present_fence_adapter"]=Object{{"event_names",Array{}},{"display_field","display_id"},
        {"layer_field","layer_id"},{"sequence_field","active_sequence"},{"slot_field","slot_index"},
        {"refresh_hz_field","refresh_hz"},{"virtual_field","virtual_display"},{"assume_continuous",false},{"enabled",false}};
}
void Builder::issue(std::int64_t line,const std::string& reason){
    ++store.quality_count;auto& quality=store.metadata["quality"];
    auto& count=store.metadata["quality_reason_counts"][reason];
    count=count.integer()+1;
    if(quality.items().size()<20)quality.push(Object{{"line",line},{"reason",reason}});
}
void Builder::note_quality(std::int64_t line,const std::string& reason){
    scheduler_idle.clear();
    issue(line,reason);note_trace_loss(store,"skipped_source_event: "+reason,1,line);
}
void Builder::scheduler_damage(std::int64_t line,const std::string& reason,const std::vector<std::int64_t>& tids,std::int64_t cpu){
    scheduler_idle.erase(cpu);
    issue(line,reason);if(tids.empty())active.clear();else for(auto tid:tids)active.erase(tid);running_cpu.erase(cpu);
}
// The common authority exceeds the short-string buffer. Reuse it on every
// observation, including the overwhelmingly common already-live thread.
static const std::string first_observed="first_observed_event";
void Builder::observe(std::int64_t tid,std::int64_t stamp,std::int64_t line,const std::string& authority){
    if(!tid||live.count(tid))return;
    auto& rows=lives[tid];live[tid]=rows.size();
    rows.emplace_back(Object{{"thread_id",tid},{"incarnation",std::int64_t(rows.size()+1)},{"start_ns",stamp},{"end_ns",{}},
        {"start_line",line},{"start_authority",authority},{"end_line",{}},{"end_authority",{}}});
}
bool Builder::retains(std::int64_t start,std::int64_t end)const noexcept {
    if(!selected_windows)return true;
    const auto it=std::lower_bound(windows.begin(),windows.end(),start,
        [](const auto& range,std::int64_t time){return range.second<=time;});
    return it!=windows.end()&&it->first<end;
}
void Builder::change(std::int64_t tid,std::int64_t stamp,int kind,std::int64_t line,std::int64_t cpu){
    if(!tid)return;
    auto old=active.find(tid);
    if(old!=active.end()&&stamp<old->second.start){scheduler_damage(line,"thread_clock_regression",{tid},cpu);old=active.end();}
    if(old!=active.end()&&stamp>old->second.start&&old->second.state>=1&&old->second.state<=5&&retains(old->second.start,stamp))
        store.states[tid].emplace_back(old->second.start,stamp,old->second.line,line,old->second.cpu,old->second.state);
    if(old==active.end())active.emplace(tid,Active{stamp,line,cpu,kind});
    else old->second={stamp,line,cpu,kind};
}
bool source_resource_event(std::string_view kind) noexcept {
    return kind=="cpu_frequency"||kind=="cpu_frequency_limits";
}
void Builder::record_switch_constraints(const Event& e,std::int64_t prev,std::int64_t next) {
    if(prev<0||next<0)throw std::runtime_error("negative sched_switch TID");
    if(startup_catalogue)return;
    if(next){
        const std::string* info=nullptr;
        if(e.scheduler){
            if(e.scheduler->has_next_info)info=&e.scheduler->next_info;
        }else if(const auto it=e.fields.find("next_info");it!=e.fields.end())info=&it->second;
        const auto key=std::to_string(next);
        auto& table=store.next_info;
        if(info)table.append(key,e.stamp,*info,e.line);
        else {
            // A missing payload clears the previous non-empty constraint once.
            const auto old=table.threads.find(key);
            if(old!=table.threads.end()&&!old->second.empty()&&!table.texts[old->second.back().text_id].empty())
                table.append(key,e.stamp,{},e.line);
        }
    }
    if(e.cpu<0)return;
    const auto entry=scheduler_idle.find(e.cpu);
    if(entry!=scheduler_idle.end()) {
        const auto [start,line]=entry->second;
        if(prev==0&&next>0&&e.stamp>start) {
            store.append_event("scheduler_idle_intervals",Object{{"cpu",e.cpu},
                {"start_ns",start},{"end_ns",e.stamp},{"entry_line",line},{"exit_line",e.line},
                {"relation_kind","sched_switch_idle_task"}});
        }
        scheduler_idle.erase(entry);
    }
    if(prev>0&&next==0)scheduler_idle.emplace(e.cpu,std::make_pair(e.stamp,e.line));
}
// Windowed decoders feed the same transitions outside the detailed ranges.
// change() stores only closed states intersecting at least one selected range.
void Builder::switch_threads(std::int64_t t,std::int64_t l,std::int64_t cpu,
        std::int64_t prev,std::int64_t nxt,int state,const Event* detail) {
    const auto running=running_cpu.find(cpu);
    const bool continuous=running!=running_cpu.end()&&running->second==prev;
    if(!continuous&&running!=running_cpu.end())scheduler_damage(l,"CPU_switch_discontinuity",{prev,running->second},cpu);
    if(nxt&&(!continuous||prev!=nxt)){
        const auto incoming=active.find(nxt);
        if(incoming!=active.end()&&incoming->second.state==1)
            scheduler_damage(l,"thread_running_on_multiple_CPUs",{nxt},cpu);
    }
    if(detail)record_switch_constraints(*detail,prev,nxt);
    running_cpu[cpu]=nxt;
    auto& outgoing=active[prev];
    if(outgoing.state==1)change(prev,t,state,l);else outgoing={t,l,-1,state};
    if(auto waiting=active.find(nxt);waiting!=active.end()&&
       (waiting->second.state==3||waiting->second.state==4)) {
        // Both switches are observed. The missing wake obscures the split
        // between waiting and runnable, but this thread did not run.
        const auto& out=waiting->second;
        if(out.start<t&&retains(out.start,t))
            store.timelines["off_cpu_unknown"][nxt].push_back({out.start,t,out.line,l,0});
        if(detail)issue(l,"missing_wakeup_before_switch_in");
        active.erase(waiting);
    }
    change(nxt,t,1,l,cpu);
}
void Builder::wake_thread(std::int64_t t,std::int64_t l,std::int64_t target,const Event* detail) {
    const auto before=active.find(target);const auto old=before==active.end()?Active{0,0,-1,0}:before->second;
    const bool wait=old.state==3||old.state==4;
    if(wait&&detail) {
        std::optional<std::int64_t> priority;
        if(detail->scheduler)priority=detail->scheduler->next_priority;
        else if(const auto it=detail->fields.find("prio");it!=detail->fields.end()){
            std::int64_t p;if(parse_integer(it->second,p))priority=p;
        }
        if(priority)store.timelines["wake_priority"][target].push_back({t,*priority,0,l,0});
    }
    if(detail)store.wakes[target].emplace_back(t,detail->tid,target,wait?old.start:-1,wait?old.line:-1,l,old.state,
        detail->kind=="sched_wakeup"?1:detail->kind=="sched_wakeup_new"?2:3,false);
    if(before==active.end()||(old.state!=1&&old.state!=2))change(target,t,2,l);
}
void Builder::consume(Event&& e){
    const auto normalize=[](std::string& value){if(!valid_utf8(value))value=replace_invalid_utf8(value);};
    normalize(e.kind);normalize(e.name);normalize(e.body);
    if(auto* row=e.scheduler){
        normalize(row->prev_comm);normalize(row->next_comm);
        normalize(row->state);normalize(row->next_info);
    }else for(auto& field:e.fields)normalize(field.second);
    consume_decoded(e,event_uses(e.kind),
        std::find(present_names.begin(),present_names.end(),e.kind)!=present_names.end(),
        !selected_windows||retains(e.stamp,e.stamp+1));
}
void Builder::consume_decoded(Event& e,unsigned uses,bool present,bool in_window){
    if(e.stamp<0)throw IntegerRangeError("event timestamp is outside the supported signed 64-bit range");
    if(e.line<=0)throw std::runtime_error("event source line must be positive");
    if(selected_windows) {
        if(!in_window) {
            // SYS passes only transition fields for out-of-window scheduling.
            if(source_resource_event(e.kind)||e.kind=="sched_switch"||e.kind=="sched_wakeup"||
                    e.kind=="sched_waking"||e.kind=="sched_wakeup_new") {
                try{event(e,uses,present,false);}catch(const IntegerRangeError&){throw;}
                catch(const std::runtime_error& error){
                    if(event_uses(e.kind)&analysis_payload)note_trace_loss(store,"malformed_event: "+e.kind,1,e.line);
                    issue(e.line,error.what());
                }
            }
            return;
        }
        // Only scheduling has a continuous stream of transitions across gaps.
        const auto previous=std::lower_bound(windows.begin(),windows.end(),store.last,
            [](const auto& range,std::int64_t time){return range.second<=time;});
        if(store.event_count&&previous!=windows.end()&&e.stamp>=previous->second) {
            last_cpu.clear();stacks.clear();
            asynchronous.clear();pending_io.clear();interrupts.clear();idle.clear();scheduler_idle.clear();
        }
    }
    ++store.event_count;store.line_count=std::uint64_t(e.line);
    store.first=store.first<0?e.stamp:std::min(store.first,e.stamp);store.last=std::max(store.last,e.stamp);
    auto& last=last_cpu[e.cpu];
    if(e.stamp<last)throw std::runtime_error("CPU clock regression at line "+std::to_string(e.line));
    last=e.stamp;observe(e.tid,e.stamp,e.line,first_observed);
    // A shortened ftrace emitter must not erase a name already recorded in
    // metadata or scheduler comms. This is identity recovery, not app guessing.
    // Text headers take priority only while no kernel scheduler comm was seen
    // for the TID; after that the header is the weaker container-side label.
    if(!e.name.empty()&&e.name!="<...>") {
        if(!scheduler_comm_priority||!scheduler_names.count(e.tid))store.names[e.tid]=e.name;
    }
    else store.names.try_emplace(e.tid,e.name);
    const bool marker=(uses&marker_payload)!=0;
    if(catalogue_only&&!marker&&e.kind!="trace_event_clock_sync"&&e.kind!="sched_process_fork"&&e.kind!="sched_process_exit"&&e.kind!="sched_process_free"&&e.kind!="task_newtask"&&
       e.kind!="sched_switch"&&e.kind!="sched_wakeup"&&e.kind!="sched_wakeup_new"&&e.kind!="sched_waking"&&
       !present)return;
    try{event(e,uses,present,true);}catch(const IntegerRangeError&){throw;}catch(const std::runtime_error& error){
        if(event_uses(e.kind)&analysis_payload)note_trace_loss(store,"malformed_event: "+e.kind,1,e.line);
        if(e.kind.rfind("sched_",0)==0||e.kind=="binder_set_priority")scheduler_damage(e.line,error.what(),{e.tid},e.cpu);
        else if(e.kind=="print"||e.kind=="trace_marker"||e.kind=="tracing_mark_write"||e.kind=="tracing_mark_write_xacct"||e.kind=="xacct_tracing_mark_write"){
            issue(e.line,error.what());stacks.erase(e.tid);
        }else if(e.kind.rfind("irq_handler_",0)==0||e.kind.rfind("softirq_",0)==0||e.kind.rfind("ipi_",0)==0){issue(e.line,error.what());interrupts.clear();}
        else issue(e.line,error.what());
    }
}
void Builder::event(Event& e,unsigned uses,bool present,bool in_window){
    auto& f=e.fields;const auto& k=e.kind;const auto t=e.stamp,l=e.line,tid=e.tid,cpu=e.cpu;
    if(!(uses&analysis_payload)&&!present)return; // header already observed by consume()
    const bool marker=(uses&marker_payload)!=0;
    if(k=="trace_event_clock_sync"||(marker&&trim_view(e.body).rfind("trace_event_clock_sync:",0)==0)){
        static const std::regex key(R"(\brealtime_ts\s*=)");
        static const std::regex value(R"(\brealtime_ts\s*=\s*([0-9]+)(?=\s|$))");
        const auto keys=std::distance(std::sregex_iterator(e.body.begin(),e.body.end(),key),std::sregex_iterator());
        std::smatch match;std::int64_t ms;
        if(keys==1&&std::regex_search(e.body,match,value)){
            if(parse_integer(match[1].str(),ms)){
                if(ms>(std::numeric_limits<std::int64_t>::max)()/1000000||
                   ms<(std::numeric_limits<std::int64_t>::min)()/1000000)
                    throw IntegerRangeError("clock sync timestamp exceeds signed 64-bit nanosecond range");
                auto& points=store.metadata["clock_sync_points"].items();
                points.emplace_back(Object{{"trace_ns",t},{"unix_ns",ms*1000000},{"uncertainty_ns",999000},{"origin","trace_event_clock_sync"}});
                if(points.size()>2){std::stable_sort(points.begin(),points.end(),[](const Value& a,const Value& b){
                    return static_cast<long double>(a.at("unix_ns").integer())-a.at("trace_ns").integer()<
                        static_cast<long double>(b.at("unix_ns").integer())-b.at("trace_ns").integer();});
                    points.erase(points.begin()+1,points.end()-1);}
            }
        }
    }
    if(present){
        auto get_field=[&](std::size_t i){return present_fields[i].empty()?Value():field(f,present_fields[i]);};
        auto display=get_field(0);if(display.null()||display.text().empty())display="default";
        auto sequence=get_field(2);if(sequence.null()&&present_continuous)sequence="continuous";
        auto slot=get_field(3);if(!slot.null()){
            const auto text=slot.text();std::int64_t value;
            if(text.empty()||!std::all_of(text.begin(),text.end(),[](unsigned char c){return c>='0'&&c<='9';})||!parse_integer(text,value))throw std::runtime_error("invalid "+present_fields[3]);slot=value;
        }
        auto rate=get_field(4);if(!rate.null()){
            std::size_t length=0;double value;
            try{value=std::stod(rate.text(),&length);}catch(const std::exception&){throw std::runtime_error("invalid "+present_fields[4]);}
            if(length!=rate.text().size()||!std::isfinite(value)||value<=0)throw std::runtime_error("invalid "+present_fields[4]);rate=value;
        }
        bool virt=false;const auto virtual_field=get_field(5);
        if(!virtual_field.null()){
            auto text=virtual_field.text();std::transform(text.begin(),text.end(),text.begin(),[](unsigned char c){return char(std::tolower(c));});
            if(text=="1"||text=="true"||text=="yes"||text=="virtual")virt=true;
            else if(text!="0"&&text!="false"&&text!="no"&&text!="physical")throw std::runtime_error("invalid "+present_fields[5]);
        }
        store.metadata["present_signals"].push(Object{{"event_id",k+":"+std::to_string(l)+":"+std::to_string(t)},
            {"fence_kind","present"},{"signal_ns",t},{"event_name",k},{"display_id",display},{"layer_id",get_field(1)},
            {"sequence_id",sequence},{"slot_index",slot},{"refresh_hz",rate},{"virtual_display",virt},{"active_range_known",!sequence.null()},
            {"evidence_ref",Object{{"source_line",l},{"event_name",k},{"signal_ns",t}}}});
    }else if(k=="sched_switch"){
        const auto* decoded=e.scheduler;
        const bool hm=decoded?decoded->pstate.has_value():f.count("prev_tid")!=0;
        const auto prev=decoded?decoded->prev:number(f,hm?"prev_tid":"prev_pid",true).integer();
        const auto nxt=decoded?decoded->next:number(f,hm?"next_tid":"next_pid",true).integer();
        std::optional<std::int64_t> pp,np;
        if(decoded){pp=decoded->prev_priority;np=decoded->next_priority;}
        else{
            const auto before=number(f,hm?"pprio":"prev_prio"),after=number(f,hm?"nprio":"next_prio");
            if(!before.null())pp=before.integer();
            if(!after.null())np=after.integer();
        }
        std::string_view flag;
        if(hm){const auto n=decoded?*decoded->pstate:number(f,"pstate").integer(-1);flag=n==0?"R":n==1?"S":n==2?"D":n==16?"X":n==256?"R+":"?";}
        else if(decoded)flag=decoded->state;
        else if(const auto found=f.find("prev_state");found!=f.end())flag=found->second;
        const bool known_state=flag=="R"||flag=="R+"||flag=="S"||flag=="D"||flag=="I"||flag=="X"||
            flag=="Z"||flag=="T"||flag=="t"||flag=="P";
        const int state=flag=="R"||flag=="R+"?2:flag=="S"?3:flag=="D"?4:0;
        if(!in_window) {
            switch_threads(t,l,cpu,prev,nxt,state);
            return;
        }
        if(scheduler_constraints_only) {
            record_switch_constraints(e,prev,nxt);
            return;
        }
        observe(prev,t,l,first_observed);observe(nxt,t,l,first_observed);
        const auto comm=[&](const char* key)->const std::string*{
            const auto it=f.find(key);return it==f.end()?nullptr:&it->second;
        };
        const auto* next_name=decoded?(decoded->has_next_comm?&decoded->next_comm:nullptr):comm("next_comm");
        const auto remember=[&](std::int64_t id,const std::string* name){
            if(id<=0||!name||name->empty()||*name=="<...>")return;
            if(scheduler_comm_priority)scheduler_names[id]=*name;
            else store.names[id]=*name;
        };
        remember(prev,decoded?&decoded->prev_comm:comm("prev_comm"));
        remember(nxt,next_name);
        if(catalogue_only)return; // Reuse authoritative names without scheduler facts.
        if(startup_catalogue&&known_state) {
            record_switch_constraints(e,prev,nxt);
            return;
        }
        // Preserve the successor on a preemptive switch without a second switch log.
        if(pp||np){
            auto& priorities=store.timelines["priorities"];
            if(pp)priorities[prev].emplace_back(t,*pp,flag=="R+"?nxt:0,l,0);
            if(np)priorities[nxt].emplace_back(t,*np,0,l,0);
        }
        if(flag!="R"&&flag!="R+"&&flag!="S"&&flag!="D") {
            auto& count=std::get<Object>(store.metadata["nonquantitative_state_counts"].data)[std::string(flag)];
            const auto current=std::get_if<std::int64_t>(&count.data);
            if(current&&*current==(std::numeric_limits<std::int64_t>::max)())
                throw IntegerRangeError("nonquantitative scheduler-state count exceeds signed 64-bit range");
            count=std::int64_t(current?*current+1:1);
        }
        if(!known_state)throw std::runtime_error("unknown prev_state");
        if(operation_preemption&&flag=="R+"&&prev>0&&nxt>0&&retains(t,t+1)) {
            store.append_event("operation_preemption_switches",Object{{"source_line",l},{"timestamp_ns",t},{"cpu",cpu},
                {"prev_tid",prev},{"next_tid",nxt},{"next_comm",next_name?Value(*next_name):Value()}});
        }
        switch_threads(t,l,cpu,prev,nxt,state,&e);
    }else if(k=="sched_wakeup"||k=="sched_wakeup_new"||k=="sched_waking"){
        const auto target=e.scheduler?e.scheduler->next:number(f,"pid",true).integer();
        const auto success=e.scheduler?e.scheduler->success.value_or(1):number(f,"success").integer(1);
        if(!in_window) {
            if(success==1)wake_thread(t,l,target);
            return;
        }
        observe(target,t,l,first_observed);
        if(success!=1){if(success==0)return;throw std::runtime_error("invalid wakeup success");}
        if(scheduler_comm_priority&&target>0) {
            const std::string* recorded=nullptr;
            if(e.scheduler)recorded=&e.scheduler->next_comm;
            else if(const auto it=f.find("comm");it!=f.end())recorded=&it->second;
            if(recorded&&!recorded->empty()&&*recorded!="<...>") {
                scheduler_names[target]=*recorded;
            }
        }
        if(catalogue_only||startup_catalogue)return;
        wake_thread(t,l,target,&e);
    }else if(marker){
        std::string_view body=e.body;
        // API 19 tag/level suffix is metadata, not part of the name/cookie.
        for(std::size_t p=body.find('|');p!=std::string::npos;p=body.find('|',p+1)){
            if(p+2>=body.size()||(body[p+1]!='M'&&body[p+1]!='I'))continue;
            auto end=body.find('|',p+2);const auto stop=end==std::string::npos?body.size():end;
            if(stop>p+2&&std::all_of(body.begin()+std::ptrdiff_t(p+2),body.begin()+std::ptrdiff_t(stop),[](unsigned char c){return c>='0'&&c<='9';})){body=body.substr(0,p);break;}
        }
        // E uses only the normalized body. Other actions need at most four
        // borrowed fields; materialize strings only when the store owns them.
        const char action=body.empty()?'\0':body[0];
        std::array<std::string_view,4> parts{};std::size_t count=0,a=0;
        const auto maximum=body.empty()?0:(body[0]=='S'||body[0]=='F'?3:2);
        if(action!='E') {
            for(int n=0;n<maximum;++n){const auto b=body.find('|',a);if(b==std::string::npos)break;parts[count++]=body.substr(a,b-a);a=b+1;}
            parts[count++]=body.substr(a);
        }
        std::int64_t pid=0;
        if((body.rfind("B|",0)==0||body.rfind("S|",0)==0||body.rfind("F|",0)==0)&&
           count>2&&!parts[2].empty()&&parse_integer(parts[1],pid)&&pid>0&&tid) {
            auto& candidates=process_candidates[tid];
            // Only unique versus ambiguous is consumed at finish; two distinct
            // candidates are sufficient, and explicit header identities still
            // replace this marker-derived state there.
            if(candidates.size()<2&&std::find(candidates.begin(),candidates.end(),pid)==candidates.end())candidates.push_back(pid);
        }
        if(e.body.rfind("S|",0)==0||e.body.rfind("F|",0)==0) {
            // Catalogue coverage counts even unmatched endpoints. Matching uses
            // the paired spans below, and investigation loads its own raw rows.
            if(catalogue_only||startup_catalogue) {
                auto& count=store.metadata["catalogue_async_endpoint_count"];
                count=count.integer()+1;
            } else store.metadata["async_marker_endpoints"].push(Object{
                {"timestamp_ns",t},{"emitter_tid",tid},{"body",e.body},{"source_line",l},{"source_ref_kind","decoded_event_index"}});
        }
        if(action=='B'){
            if(count!=3||!parse_integer(parts[1],pid)||pid<0)throw std::runtime_error("invalid marker begin");
            // Read the marker itself, independent of the B/E call stack and frame windows.
            if(pid==66666 && e.name=="sh" && parts[1]=="66666") {
                const auto name=parts[2];
                constexpr std::string_view start="TestScenarios_Start_",end="TestScenarios_End_";
                const bool opening=name.rfind(start,0)==0;
                const auto prefix=opening?start:end;
                const auto split=name.find('&');
                if((opening||name.rfind(end,0)==0)&&split!=name.npos&&split>prefix.size()&&
                   !trim_view(name.substr(split+1)).empty()) {
                    auto& points=store.metadata["scenario_markers"];
                    if(points.null())points=Value::array();
                    points.push(Object{
                        {"timestamp_ns",t},{"tid",tid},{"source_line",l},{"type",opening?"start":"end"},
                        {"marker_identity",std::string(name.substr(prefix.size(),split-prefix.size()))},
                        {"operation_name",std::string(name.substr(split+1))}});
                }
                if(scheduler_constraints_only)return; // SYS supplement omits the closing E.
            }
            auto& stack=stacks[tid];if(stack.size()>=128){issue(l,"marker_nesting_budget_reset");stack.clear();}
            // Ignore the unnamed call, not its nesting: its E must never
            // close a named ancestor. No Function or capture-loss is emitted.
            const auto ignored=std::numeric_limits<std::size_t>::max();
            if(parts[2].empty()) {
                stack.push_back(ignored);
                store.metadata["ignored_empty_marker_count"]=store.metadata.at("ignored_empty_marker_count").integer()+1;
                return;
            }
            Function node;node.set_start(t);node.line=l;node.tid=tid;node.pid=pid;
            if(catalogue_only||selected_windows) {
                const auto found=catalogue_names.find(parts[2]);
                if(found!=catalogue_names.end())node.label_=found->second;
                else {
                    node.set_name(std::string(parts[2]));
                    catalogue_names.emplace(node.name(),node.label_);
                }
            } else node.set_name(std::string(parts[2]));
            const auto parent=std::find_if(stack.rbegin(),stack.rend(),[&](auto index){return index!=ignored;});
            node.parent=parent==stack.rend()?-1:std::int64_t(*parent);
            spans[tid].push_back(std::move(node));stack.push_back(spans[tid].size()-1);
        }else if(action=='E'&&(body=="E"||body.rfind("E|",0)==0)){
            auto& stack=stacks[tid];if(stack.empty()){issue(l,"unmatched_marker_end");return;}
            const auto index=stack.back();stack.pop_back();
            if(index==std::numeric_limits<std::size_t>::max())return;
            auto& node=spans[tid][index];
            if(t<node.start())throw std::runtime_error("marker_clock_regression");
            node.set_end(t);node.end_line=l;node.closed=true;
            // Keep rare app lifecycle callbacks even when the owning process has no frame window.
            const std::string_view name=node.name();
            if(name=="activityResume"||name=="ActivityResume"||name=="bindApplication"||
               name=="activityStart"||name=="ActivityStart"||
               name.substr(0,13)=="performStart:"||name.substr(0,12)=="performStop:") {
                auto& callbacks=store.metadata["android_activity_callbacks"];
                if(callbacks.null())callbacks=Value::array();
                callbacks.push(Object{
                    {"name",node.name()},{"start_ns",node.start()},{"end_ns",t},{"emitter_tid",tid}});
            }
            if(!retains(node.start(),node.end()))spans[tid].resize(index);
        }else if(action=='S'||action=='F'){
            if(count!=4||!parse_integer(parts[1],pid)||pid<0||parts[2].empty()||parts[3].empty())
                throw std::runtime_error(action=='S'?"invalid async marker begin":"invalid async marker end");
            std::string key;key.reserve(parts[1].size()+parts[2].size()+parts[3].size()+2);
            key.append(parts[1]);key+='\0';key.append(parts[2]);key+='\0';key.append(parts[3]);
            if(action=='S'){
                Function node;node.set_start(t);node.line=l;node.tid=tid;node.pid=pid;node.set_name(std::string(parts[2]));node.cookie=parts[3];node.asynchronous=true;
                asynchronous[std::move(key)].push_back(std::move(node));
            }else{
                // A finish consumes all candidates, including ambiguous ones.
                // Unique cookies must not pin an empty bucket until EOF.
                auto pending=asynchronous.extract(key);
                if(pending.empty()||pending.mapped().size()!=1){issue(l,"async_marker_end_without_unique_begin");return;}
                auto& node=pending.mapped().back();node.set_end(t);node.end_line=l;node.finish=tid;node.closed=true;
                if(retains(node.start(),node.end()))spans[node.tid].push_back(std::move(node));
            }
        }else if(action=='I'&&count==3&&parse_integer(parts[1],pid)&&pid>0) {
            const auto name=parts[2];
            if(name.substr(0,18)=="launchingActivity#"&&name.find(":completed-")!=name.npos) {
                auto& launches=store.metadata["operation_launch_outcomes"];
                if(launches.null())launches=Value::array();
                launches.push(Object{{"timestamp_ns",t},{"source_line",l},{"name",std::string(name)}});
            }
            constexpr std::string_view dumper="hidumper";
            if(name.find(" visibilityChanged oldVisibility=")!=name.npos||
               std::search(name.begin(),name.end(),dumper.begin(),dumper.end(),
                    [](unsigned char c,char expected){return std::tolower(c)==expected;})!=name.end()) {
                auto& points=store.metadata["frame_context_points"];
                if(points.null())points=Value::array();
                points.push(Object{{"timestamp_ns",t},{"emitter_tid",tid},{"process_id",pid},{"name",std::string(name)}});
            }
        }else if(action=='C'){
            if(count!=3||!parse_integer(parts[1],pid)||pid<0||parts[2].empty()){
                issue(l,"invalid instant marker");return;
            }
            store.append_event("instant_markers",Object{{"timestamp_ns",t},{"emitter_tid",tid},
                {"process_id",pid},{"name",std::string(parts[2])},{"source_line",l},
                {"source_ref_kind","trace_event_line"}});
        }
    }else if(k=="cpu_frequency"){
        const auto hz=number(f,"state",true),target=number(f,"cpu_id",true);store.timelines["cpu_frequencies"][target.integer()].push_back({t,hz.integer(),0,l,0});
    }else if(k=="cpu_frequency_limits"){
        const auto lo=number(f,"min",true),hi=number(f,"max",true),target=number(f,"cpu_id",true);
        store.timelines["cpu_frequency_limits"][target.integer()].push_back({t,lo.integer(),hi.integer(),l,0});
    }else if(k=="cpu_idle"){
        const auto target=number(f,"cpu_id",true).integer();const auto state_text=field(f,"state").text();
        std::int64_t state=0;const bool exit=state_text=="18446744073709551615"||state_text=="4294967295"||state_text=="-1";
        if(!exit&&!parse_integer(state_text,state))throw std::runtime_error("missing, duplicate or invalid state");
        if(exit){
            const auto found=idle.find(target);
            if(found==idle.end())issue(l,"cpu_idle_exit_without_entry");
            else{auto row=std::move(found->second);idle.erase(found);
                if(t<=row.at("start_ns").integer())issue(l,"cpu_idle_nonpositive_interval");
                else{row["end_ns"]=t;row["exit_line"]=l;row["relation_kind"]="typed_cpu_idle_entry_exit";store.append_event("cpu_idle_intervals",std::move(row));}}
        }else{if(idle.count(target)){issue(l,"cpu_idle_duplicate_entry");idle.erase(target);}
            idle[target]=Object{{"cpu",target},{"idle_state",state},{"start_ns",t},{"entry_line",l}};}
    }else if(k=="sched_pi_setprio"){
        const auto target=number(f,"pid",true),priority=number(f,"newprio",true);store.timelines["priorities"][target.integer()].push_back({t,priority.integer(),0,l,1});
    }else if(k=="sched_process_fork"||k=="task_newtask"){
        auto child=number(f,"child_pid");if(child.null())child=number(f,"pid");
        if(child.null())issue(l,k+"_missing_child_identity");else if(live.count(child.integer()))issue(l,"thread_lifecycle_duplicate_birth");
        else observe(child.integer(),t,l,k);
    }else if(k=="sched_process_exit"||k=="sched_process_free"){
        const auto target=number(f,"pid").integer(tid);const auto found=live.find(target);
        if(found==live.end())issue(l,"thread_lifecycle_end_without_observed_start");
        else{auto& row=lives[target][found->second];live.erase(found);
            if(t<row.at("start_ns").integer())issue(l,"thread_lifecycle_clock_regression");
            else{row["end_ns"]=t;row["end_line"]=l;row["end_authority"]=k;}}
    }else if(k=="sched_blocked_reason"){
        const auto target=number(f,"pid");if(target.null()){issue(l,"sched_blocked_reason_missing_pid");return;}
        auto io=number(f,"io_wait");if(io.null())io=number(f,"iowait");
        pending_reasons_[target.integer()].push_back({t,l,field(f,"caller"),io,std::move(e.body)});
    }else if(k=="binder_transaction"||k=="binder_transaction_received"){
        auto id=number(f,"transaction");if(id.null())id=number(f,"debug_id");
        if(id.null()){issue(l,"binder_transaction_missing_identity");return;}
        store.append_event("binder_events",Object{{"timestamp_ns",t},{"event",k},{"transaction",id},{"emitter_tid",tid},
            {"dest_proc",number(f,"dest_proc")},{"dest_thread",number(f,"dest_thread")},{"reply",number(f,"reply")},
            {"flags",number(f,"flags",false,0)},{"source_line",l}});
    }else if(k=="block_rq_issue"||k=="block_rq_insert"||k=="block_rq_complete"||k=="block_rq_error"){
        // Preserve the original typed-field measurement projection exactly.
        // Positional decoding and error endpoints enrich block_requests only;
        // they must not silently enlarge io_intervals or its measured duration.
        if(k!="block_rq_error") {
            const auto legacy_dev=field(f,"dev"),legacy_sector=number(f,"sector");
            if(!legacy_dev.null()&&!legacy_sector.null()) {
                const auto nr=number(f,"nr_sector");
                auto& previous=pending_io["legacy:"+legacy_dev.text()+":"+legacy_sector.json()+":"+nr.json()];
                if(k=="block_rq_issue")previous.emplace_back(Object{{"start_ns",t},{"issuer_tid",tid},
                    {"dev",legacy_dev},{"sector",legacy_sector},{"nr_sector",nr},{"source_line",l},{"event",k}});
                else if(k=="block_rq_complete") {
                    if(previous.size()==1) {
                        auto row=std::move(previous.back());previous.clear();row["end_ns"]=t;row["complete_tid"]=tid;
                        row["complete_line"]=l;row["relation_kind"]="typed_block_issue_complete";
                        store.append_event("io_intervals",std::move(row));
                    } else if(!previous.empty()) {issue(l,"block_rq_complete_ambiguous_pending_identity");previous.clear();}
                    else issue(l,"block_rq_complete_without_unique_issue");
                }
            }
        }
        // Issue/completion carry the same request identity but are different
        // observations: the issuer thread is not the completion thread, and a
        // completion without a decodable issue is not a measured latency.
        // Typed fields arrive from supported field dictionaries; text ftrace
        // prints the request positionally, so recover only the documented
        // layouts. Anything else stays unknown instead of being guessed.
        const bool completion=k=="block_rq_complete"||k=="block_rq_error";
        // Builder initializes the family; a directly constructed Store may not.
        if(store.metadata["block_requests"].null())store.metadata["block_requests"]=Value::array();
        auto dev=field(f,"dev");if(dev.null())dev=field(f,"s_dev");
        auto sector=number(f,"sector");
        auto nr=number(f,"nr_sector");
        BlockTextLayout text_layout;
        if((dev.null()||sector.null()||nr.null())&&parse_block_rq_layout(e.body,completion,text_layout)) {
            if(dev.null()&&text_layout.device_observed)dev=text_layout.dev;
            if(sector.null()&&text_layout.sector_observed)sector=Value(std::int64_t(text_layout.sector));
            if(nr.null()&&text_layout.nr_sector_observed)nr=Value(std::int64_t(text_layout.nr_sector));
            if(!f.count("rwbs")&&text_layout.rwbs_observed)f["rwbs"]=text_layout.rwbs;
            if(!f.count("cmd")&&text_layout.command_observed)f["cmd"]=text_layout.cmd;
            if(!f.count("comm")&&text_layout.comm_observed)f["comm"]=text_layout.comm;
            if(!f.count("bytes")&&text_layout.bytes_observed)f["bytes"]=std::to_string(text_layout.bytes);
            if(!f.count("error")&&text_layout.completion_value_observed)
                f["error"]=std::to_string(text_layout.error);
        }
        if(dev.null()||sector.null()||nr.null()) {block_quality(store,l,k+"_request_range_not_decodable");return;}
        // Normalize only the separator spelling so block device identity from
        // the same kernel is comparable; never resolve it to a file system path.
        auto device=dev.text();
        const auto comma=device.find(',');
        if(comma!=std::string::npos)device=std::string(device,0,comma)+":"+device.substr(comma+1);
        const auto key="request:"+device+":"+sector.json()+":"+nr.json();auto& pending=pending_io[key];
        const auto direction=block_request_direction(field(f,"rwbs").text());
        if(k=="block_rq_issue") {
            Value request=Object{{"start_ns",t},{"issuer_tid",tid},{"dev",device},{"sector",sector},{"nr_sector",nr},
                {"source_line",l},{"event",k},{"status","issued"},{"completion_observed",false},
                {"direction",direction},{"device_role","block_device"},
                {"range_unit","512_byte_sector"}};
            const auto bytes=number(f,"bytes");if(!bytes.null())request["bytes"]=bytes;
            const auto command=field(f,"cmd");if(!command.null()&&!command.text().empty())request["cmd"]=command;
            const auto comm=field(f,"comm");if(!comm.null()&&!comm.text().empty())request["comm"]=comm;
            const auto rwbs=field(f,"rwbs");if(!rwbs.null()&&!rwbs.text().empty())request["rwbs"]=rwbs;
            // Sector to byte offsets is exact integer arithmetic; a value that
            // would leave signed 64-bit range stays unobserved rather than clamped.
            const auto sector_value=sector.integer(-1),nr_value=nr.integer(-1);
            if(sector_value>=0&&sector_value<=(std::numeric_limits<std::int64_t>::max)()/512)
                request["offset_bytes"]=sector_value*512;
            else if(sector_value>=0)block_quality(store,l,"block_rq_offset_exceeds_signed_integer_range");
            if(nr_value>=0&&nr_value<=(std::numeric_limits<std::int64_t>::max)()/512)
                request["length_bytes"]=nr_value*512;
            else if(nr_value>=0)block_quality(store,l,"block_rq_length_exceeds_signed_integer_range");
            auto& requests=store.metadata["block_requests"].items();
            pending.emplace_back(Object{{"index",std::int64_t(requests.size())}});
            requests.push_back(std::move(request));
        }else if(completion) {
            Value completion_value=field(f,"error");
            if(!completion_value.null()&&!completion_value.text().empty()) {
                std::int64_t parsed=0;
                completion_value=parse_integer(completion_value.text(),parsed)?Value(parsed):completion_value;
            }else completion_value=Value();
            if(pending.size()==1) {
                auto entry=std::move(pending.back());pending.clear();
                auto& requests=store.metadata["block_requests"].items();
                const auto index=std::size_t(entry.at("index").integer(-1));
                if(index<requests.size()) {
                    auto& request=requests[index];
                    request["end_ns"]=t;request["complete_tid"]=tid;request["complete_line"]=l;
                    request["status"]="complete";request["completion_observed"]=true;
                    if(!completion_value.null())request["error"]=completion_value;
                    const auto rwbs=field(f,"rwbs");if(!rwbs.null()&&!rwbs.text().empty())request["rwbs"]=rwbs;
                }
            }else if(!pending.empty()) {
                // Several identical request identities are pending: no unique
                // completion relation exists, so keep every issue as unknown.
                for(auto& entry:pending) {
                    auto& requests=store.metadata["block_requests"].items();
                    const auto index=std::size_t(entry.at("index").integer(-1));
                    if(index<requests.size())requests[index]["status"]="completion_ambiguous";
                }
                block_quality(store,l,"block_rq_complete_ambiguous_pending_identity");pending.clear();
            }else {
                Value orphan=Object{{"start_ns",t},{"issuer_tid",tid},{"dev",device},{"sector",sector},{"nr_sector",nr},
                    {"source_line",l},{"event",k},{"status","complete_without_issue"},{"completion_observed",true},
                    {"complete_tid",tid},{"complete_line",l},{"direction",direction},
                    {"device_role","block_device"},{"range_unit","512_byte_sector"}};
                if(!completion_value.null())orphan["error"]=completion_value;
                const auto rwbs=field(f,"rwbs");if(!rwbs.null()&&!rwbs.text().empty())orphan["rwbs"]=rwbs;
                store.metadata["block_requests"].push(std::move(orphan));
                block_quality(store,l,"block_rq_complete_without_unique_issue");
            }
        }
    }else if(k=="mm_filemap_add_to_page_cache"){
        // Text ftrace also uses space-separated dev/ino, not key=value.
        // Binary records already provide typed fields; never reinterpret them.
        if(!f.count("dev")&&!f.count("s_dev")){
            static const std::regex device(R"((?:^|\s)dev\s+([0-9]+[:,][0-9]+)(?=\s|$))");
            std::smatch match;if(std::regex_search(e.body,match,device))f["dev"]=match[1].str();
        }
        if(!f.count("ino")&&!f.count("i_ino")){
            static const std::regex inode(R"((?:^|\s)ino\s+(0[xX][0-9a-fA-F]+|[0-9]+)(?=\s|$))");
            std::smatch match;if(std::regex_search(e.body,match,inode))f["ino"]=match[1].str();
        }
        auto dev=field(f,"dev");if(dev.null())dev=field(f,"s_dev");auto ino=field(f,"ino");if(ino.null())ino=field(f,"i_ino");
        if(dev.null()||ino.null()){issue(l,"mm_filemap_add_to_page_cache_missing_dev_or_ino");return;}
        const auto text=ino.text();std::uint64_t inode=0;
        const bool hex=text.rfind("0x",0)==0||text.rfind("0X",0)==0;
        const auto* begin=text.data()+(hex?2:0);const auto* end=text.data()+text.size();
        const auto parsed=std::from_chars(begin,end,inode,hex?16:10);
        if(begin==end||parsed.ec!=std::errc()||parsed.ptr!=end)throw std::runtime_error("invalid inode");
        const Value numeric=inode<=std::uint64_t((std::numeric_limits<std::int64_t>::max)())?Value(std::int64_t(inode)):Value();
        Value row=Object{{"timestamp_ns",t},{"issuer_tid",tid},{"dev",dev},{"ino",numeric},{"ino_text",ino},{"source_line",l},{"event",k}};
        const auto order=number(f,"order");if(!order.null()&&order.integer()>=0&&order.integer()<=30){row["folio_order"]=order;row["page_count"]=std::int64_t(1)<<order.integer();}
        store.append_event("filemap_events",std::move(row));
    }else if(k=="irq_handler_entry"||k=="irq_handler_exit"||k=="softirq_entry"||k=="softirq_exit"||k=="ipi_entry"||k=="ipi_exit"){
        const auto family=k.rfind("irq_handler_",0)==0?"irq":k.rfind("softirq_",0)==0?"softirq":"ipi";
        Value vector;
        if(std::string(family)=="ipi"){
            auto s=field(f,"reason");if(s.null())s=field(f,"name");auto text=trim(s.null()?e.body:s.text());
            std::transform(text.begin(),text.end(),text.begin(),[](unsigned char c){return char(std::tolower(c));});if(!text.empty())vector=text;
        }else vector=number(f,std::string(family)=="irq"?"irq":"vec");
        if(vector.null()){issue(l,k+"_missing_typed_identity");return;}
        const auto key=std::string(family)+":"+std::to_string(cpu)+":"+vector.json();auto& pending=interrupts[key];
        if(k.size()>=6&&k.substr(k.size()-6)=="_entry")pending.emplace_back(Object{{"family",family},{"cpu",cpu},{"vector",vector},
            {"start_ns",t},{"entry_tid",tid},{"entry_line",l}});
        else if(pending.empty())issue(l,k+"_without_matching_entry");
        else{auto row=std::move(pending.back());pending.pop_back();row["end_ns"]=t;row["exit_tid"]=tid;row["exit_line"]=l;
            row["relation_kind"]="typed_interrupt_entry_exit";store.append_event("interrupt_intervals",std::move(row));}
    }
}

// Also used after cache decoding. Existing families keep their original
// representation and wire IDs, including empty or legacy metadata arrays.
static void finish_event_storage(Store& store){
    for(const auto& item:std::get<Object>(store.metadata.data))
        if(store.compact_events(item.first))store.compact_event_family(item.first);
    store.compact_event_family("blocked_reasons");
    for(auto& thread:store.next_info.threads)thread.second.shrink_to_fit();
    store.next_info.texts.shrink_to_fit();
}

void Builder::finish(const std::map<std::int64_t,std::string>& names,
                     const std::map<std::int64_t,std::int64_t>& processes,
                     const std::set<std::int64_t>& ambiguous_process_tids){
    finish_source_metadata(store);
    if(!store.event_count&&!selected_windows&&!catalogue_only)throw std::runtime_error("no supported text Trace events found");
    Array present;for(const auto& name:present_names)present.emplace_back(name);
    store.metadata["present_fence_adapter"]=Object{{"event_names",std::move(present)},
        {"display_field",present_fields[0].empty()?Value():Value(present_fields[0])},
        {"layer_field",present_fields[1].empty()?Value():Value(present_fields[1])},
        {"sequence_field",present_fields[2].empty()?Value():Value(present_fields[2])},
        {"slot_field",present_fields[3].empty()?Value():Value(present_fields[3])},
        {"refresh_hz_field",present_fields[4].empty()?Value():Value(present_fields[4])},
        {"virtual_field",present_fields[5].empty()?Value():Value(present_fields[5])},
        {"assume_continuous",present_continuous},{"enabled",!present_names.empty()}};
    for(const auto& row:stacks)store.open_markers+=row.second.size();
    for(const auto& row:asynchronous)store.open_markers+=row.second.size();
    if(store.open_markers)issue(std::int64_t(store.line_count),"unclosed_markers_at_eof");
    if(std::any_of(interrupts.begin(),interrupts.end(),[](const auto& row){return !row.second.empty();}))
        issue(std::int64_t(store.line_count),"unclosed_interrupt_endpoints_at_eof");
    // A request whose completion was never observed keeps its exact range and
    // issuer, but no latency: the two endpoints are different observations.
    for(const auto& family:pending_io)if(family.first.rfind("request:",0)==0&&!family.second.empty()) {
        block_quality(store,std::int64_t(store.line_count),"block_rq_issue_without_observed_completion");
        break;
    }
    if(!idle.empty())issue(std::int64_t(store.line_count),"unclosed_cpu_idle_endpoints_at_eof");
    for(const auto& row:names) {
        const auto recorded=replace_invalid_utf8(row.second);const auto found=store.names.find(row.first);
        // SYS task-name metadata is authoritative; scheduler comms are a
        // fallback only when the supplied identity table/header has no name.
        // For text ftrace the supplied table is the header name table, which
        // loses to an observed kernel scheduler comm in scheduler_comm_priority.
        if(scheduler_comm_priority&&scheduler_names.count(row.first))continue;
        if(found==store.names.end())store.names.emplace(row.first,recorded);
        else if(!recorded.empty()&&recorded!="<...>")found->second=recorded;
    }
    for(auto& [tid,comm]:scheduler_names)store.names[tid]=std::move(comm);
    scheduler_names.clear();
    // An explicit thread-to-process identity recovered from the ftrace header
    // is stronger than the PID token embedded in an atrace marker. In
    // particular, RenderThread markers can carry the emitting thread id while
    // the header carries the process TGID. Keep marker PIDs only as a fallback
    // for threads whose headers did not expose a TGID.
    for(const auto& row:processes)if(row.first>0&&row.second>0&&!ambiguous_process_tids.count(row.first)) {
        auto& candidates=process_candidates[row.first];candidates.clear();candidates.push_back(row.second);
    }
    for(auto& row:process_candidates){if(ambiguous_process_tids.count(row.first))continue;auto& ids=row.second;std::sort(ids.begin(),ids.end());
        ids.erase(std::unique(ids.begin(),ids.end()),ids.end());if(ids.size()==1)store.processes[row.first]=ids[0];}
    for(auto& row:lives)store.metadata["thread_lifecycles"][std::to_string(row.first)]=std::move(row.second);
    catalogue_names.clear();
    stacks.clear();asynchronous.clear();lives.clear();live.clear();
    process_candidates.clear();active.clear();running_cpu.clear();last_cpu.clear();
    pending_io.clear();interrupts.clear();idle.clear();
    for(auto& thread:spans){
        auto& input=thread.second;const auto absent=input.size();
        // Synchronous B appends in preorder. If no E is missing and roots are
        // already timestamp-stable, the stored parent ordinals are final.
        // F appends at completion, so mixed streams still need the permutation.
        bool ordered=true;std::int64_t last_root=-1;
        for(std::size_t i=0;i<input.size();++i){
            const auto& node=input[i];
            if(!node.closed||node.asynchronous){ordered=false;break;}
            if(node.parent<0){
                if(node.start()<last_root){ordered=false;break;}
                last_root=node.start();
            }else if(std::size_t(node.parent)>=i)throw std::runtime_error("invalid marker ancestor order");
        }
        if(ordered&&!input.empty()){
            store.functions[thread.first]=std::move(input);
            continue;
        }
        std::vector<std::size_t> first_child(input.size(),absent),next_sibling(input.size(),absent),roots;
        // A missing outer E does not invalidate a child's observed B/E pair.
        // Resolve the nearest retained ancestor once, in append order, without
        // inventing an end for open calls or walking long open chains per child.
        // Reuse this vector for the final permutation after indexing.
        std::vector<std::size_t> destination(input.size(),absent);
        for(std::size_t i=0;i<input.size();++i) {
            const auto& node=input[i];
            if(node.parent>=0&&std::size_t(node.parent)>=i)
                throw std::runtime_error("invalid marker ancestor order");
            destination[i]=node.closed?i:node.parent<0?absent:destination[std::size_t(node.parent)];
        }
        for(std::size_t i=input.size();i>0;){--i;const auto& node=input[i];
            if(!node.closed)continue;
            const auto parent=node.parent<0?absent:destination[std::size_t(node.parent)];
            if(parent==absent)roots.push_back(i);
            else {next_sibling[i]=first_child[parent];first_child[parent]=i;}
        }
        std::reverse(roots.begin(),roots.end());
        std::stable_sort(roots.begin(),roots.end(),[&](auto a,auto b){return input[a].start()<input[b].start();});
        std::fill(destination.begin(),destination.end(),absent);
        std::vector<std::pair<std::size_t,std::int64_t>> todo;std::size_t retained=0;
        for(const auto root:roots){
            todo.emplace_back(root,-1);
            while(!todo.empty()){
                const auto [index,parent]=todo.back();todo.pop_back();const auto id=std::int64_t(retained++);
                destination[index]=std::size_t(id);input[index].parent=parent;
                if(next_sibling[index]!=absent)todo.emplace_back(next_sibling[index],parent);
                if(first_child[index]!=absent)todo.emplace_back(first_child[index],id);
            }
        }
        // Complete the permutation with discarded/open nodes. Rearrange the
        // existing rows in place, avoiding a second full Function allocation
        // and one separately allocated child vector per function.
        auto discarded=retained;
        for(auto& index:destination)if(index==absent)index=discarded++;
        for(std::size_t i=0;i<input.size();++i)while(destination[i]!=i) {
            const auto target=destination[i];std::swap(input[i],input[target]);std::swap(destination[i],destination[target]);
        }
        input.resize(retained);
        if(input.empty())store.functions.erase(thread.first);
        else store.functions[thread.first]=std::move(input);
    }
    spans.clear();
    // No further appends to these tables. Release vector growth before
    // building the wait and Binder indexes, while there are no borrowed rows.
    for(auto& thread:store.states)thread.second.shrink_to_fit();
    for(auto& thread:store.functions)thread.second.shrink_to_fit();
    for(auto& thread:store.wakes)thread.second.shrink_to_fit();
    for(auto& family:store.timelines)for(auto& thread:family.second)thread.second.shrink_to_fit();
    store.resource_paths.shrink_to_fit();
    store.file_io_events.shrink_to_fit();
    store.bio_latency_events.shrink_to_fit();
    // Closed episodes are indexed once; unavailable tails never become facts.
    for(auto& thread:store.wakes){
        auto& rows=store.states[thread.first];std::map<std::pair<std::int64_t,std::int64_t>,std::vector<std::size_t>> exact;
        bool indexed=false;
        for(auto& wake:thread.second){
            const auto& recorded=store.names[wake.waker()];
            if(wake.state!=3||wake.wait_start<0)continue;
            const auto name=trim_view(recorded);
            constexpr std::string_view prefix="udk-irq-";
            if(name.size()<=prefix.size()||!std::equal(prefix.begin(),prefix.end(),name.begin(),
                [](char a,unsigned char b){return a==std::tolower(b);})||
               !std::all_of(name.begin()+prefix.size(),name.end(),[](unsigned char c){return c>='0'&&c<='9';}))continue;
            // Only IRQ wakeups need the exact sleep-interval index.
            if(!indexed){
                for(std::size_t i=rows.size();i>0;--i)if(rows[i-1].kind==3)
                    exact[{rows[i-1].start(),rows[i-1].end()}].push_back(i-1);
                indexed=true;
            }
            const auto start=wake.wait_start,end=wake.stamp;auto& candidates=exact[{start,end}];
            if(candidates.empty())continue;const auto pos=candidates.back();candidates.pop_back();rows[pos].kind=5;
            wake.state=5;wake.io=true;
        }
    }
    for(auto& [tid,pending]:pending_reasons_){
        auto& rows=store.states[tid];
        auto& reasons=store.blocked[std::to_string(tid)];
        std::vector<std::size_t> indices;
        for(std::size_t i=0;i<rows.size();++i)if(rows[i].kind==4)indices.push_back(i);
        const auto earlier=[&](auto a,auto b){
            return std::make_tuple(rows[a].start(),rows[a].end(),a)<std::make_tuple(rows[b].start(),rows[b].end(),b);
        };
        if(!std::is_sorted(indices.begin(),indices.end(),earlier))std::sort(indices.begin(),indices.end(),earlier);
        std::vector<std::int64_t> maximum;maximum.reserve(indices.size());
        for(auto i:indices)maximum.push_back(maximum.empty()?rows[i].end():std::max(maximum.back(),rows[i].end()));
        std::vector<bool> used(indices.size());
        for(auto& src:pending){
            const auto stamp=src.stamp;
            Value reason=Object{{"timestamp_ns",stamp},{"io_wait",src.io},{"source_line",src.line}};
            reason["caller"]=std::move(src.caller);reason["raw"]=std::move(src.raw);
            const auto lower=stamp<(std::numeric_limits<std::int64_t>::min)()+1000000?
                (std::numeric_limits<std::int64_t>::min)():stamp-1000000;
            const auto upper=stamp>(std::numeric_limits<std::int64_t>::max)()-1000000?
                (std::numeric_limits<std::int64_t>::max)():stamp+1000000;
            // The union starts at the first potentially overlapping wait or
            // the first start within 1 ms. Rank directly in that range; row
            // index is the original final tie-break, independent of scan order.
            const auto overlap=std::upper_bound(maximum.begin(),maximum.end(),stamp)-maximum.begin();
            const auto nearby=std::lower_bound(indices.begin(),indices.end(),lower,
                [&](auto i,auto time){return rows[i].start()<time;})-indices.begin();
            using Rank=std::tuple<int,std::int64_t,std::int64_t,std::size_t>;
            Rank best{2,0,0,0};auto match=indices.size();
            for(auto pos=std::size_t(std::min(overlap,nearby));pos<indices.size();++pos){
                const auto i=indices[pos];const auto& row=rows[i];
                if(row.start()>upper)break;
                if(used[pos])continue;
                const bool contained=row.start()<=stamp&&stamp<row.end();
                if(!contained&&row.start()<lower)continue;
                const Rank rank{contained?0:1,std::llabs(stamp-row.start()),std::llabs(src.line-row.line()),i};
                if(rank<best){best=rank;match=pos;}
            }
            if(match==indices.size()){reasons.append(std::move(reason));continue;}
            used[match]=true;auto& row=rows[indices[match]];
            const bool io=src.io.integer(-1)==1;
            reason["wait_start_ns"]=row.start();reason["wait_end_ns"]=row.end();reason["wait_duration_ns"]=row.end()-row.start();
            reason["wait_start_line"]=row.line();reason["wait_end_line"]=row.end_line();
            reason["raw_wait_state"]="d";
            reason["resolved_wait_state"]=io?"io":"d";if(io)row.kind=5;
            reasons.append(std::move(reason));
        }
        std::vector<PendingReason>().swap(pending);
    }
    pending_reasons_.clear();
    store.compact_event_family("block_requests");
    finish_event_storage(store);
    for(const auto* family:{"binder_events","filemap_events","io_intervals","interrupt_intervals","cpu_idle_intervals"}){
        const auto key=std::string(family)=="binder_events"||std::string(family)=="filemap_events"?"timestamp_ns":"start_ns";
        store.sort_events(family,key);
    }
    if(store.event_rows("scheduler_idle_intervals").size())
        store.sort_events("scheduler_idle_intervals","start_ns");
    // Typed Binder endpoint pairing, including non-overlapping transaction reuse.
    // Keep the public timestamp-stable order. Only simultaneous endpoints
    // need a private permutation, and only unresolved sends survive a group.
    store.clear_event_family("binder_pairs");
    const auto events=store.event_rows("binder_events");
    std::map<std::string,std::vector<MetadataRow>> pending;Value ambiguous=Value::array();
    const auto pair_endpoint=[&](MetadataRow event){
        const auto id=event.at("transaction");auto key=id.json();
        if(event.at("event").text()=="binder_transaction"){
            pending[std::move(key)].push_back(event);return;
        }
        const auto found=pending.find(key);
        const auto count=found==pending.end()?0:found->second.size();
        if(count==1){
            const auto sent=found->second.back();pending.erase(found);
            store.append_event("binder_pairs",Object{{"transaction",id},{"start_ns",sent.at("timestamp_ns")},{"end_ns",event.at("timestamp_ns")},
                {"sender_tid",sent.at("emitter_tid")},{"receiver_tid",event.at("emitter_tid")},{"dest_proc",sent.at("dest_proc")},
                {"dest_thread",sent.at("dest_thread")},{"reply",sent.at("reply")},
                {"evidence_lines",Array{sent.at("source_line"),event.at("source_line")}},{"relation_kind","typed_binder_endpoint_pair"},{"wait_owner_claim",false}});
        }else ambiguous.push(Object{{"transaction",id},{"sends",std::int64_t(count)},{"receives",1},
            {"reason","no_unique_pending_binder_send_for_receive"},{"receive_line",event.at("source_line")}});
    };
    std::vector<MetadataRow> ties;
    for(std::size_t first=0;first<events.size();){
        const auto stamp=events[first].at("timestamp_ns").integer();
        auto end=first+1;
        while(end<events.size()&&events[end].at("timestamp_ns").integer()==stamp)++end;
        if(end==first+1)pair_endpoint(events[first]);
        else{
            ties.clear();
            for(auto i=first;i<end;++i)ties.push_back(events[i]);
            std::stable_sort(ties.begin(),ties.end(),[](const auto& a,const auto& b){
                return std::make_pair(a.at("event").text()!="binder_transaction",a.at("source_line").integer())<
                       std::make_pair(b.at("event").text()!="binder_transaction",b.at("source_line").integer());});
            for(const auto event:ties)pair_endpoint(event);
        }
        first=end;
    }
    for(const auto& row:pending){
        Array lines;for(const auto event:row.second)lines.push_back(event.at("source_line"));
        ambiguous.push(Object{{"transaction",row.second[0].at("transaction")},{"sends",std::int64_t(lines.size())},{"receives",0},
            {"reason","binder_send_without_receive"},{"send_lines",std::move(lines)}});
    }
    const auto status=!store.event_rows("binder_pairs").empty()?"observed":!ambiguous.items().empty()?"partial":"unavailable";
    auto& binder_pairs=store.metadata["binder_pairs"];
    binder_pairs["ambiguous"]=std::move(ambiguous);binder_pairs["status"]=status;
    if(store.compact_events("binder_pairs"))store.compact_event_family("binder_pairs");
    const auto by_value=[](const Point& a,const Point& b){
        if(a.stamp!=b.stamp)return a.stamp<b.stamp;
        return std::make_tuple(a.a(),a.b(),a.line(),a.kind)<std::make_tuple(b.a(),b.b(),b.line(),b.kind);
    };
    for(auto& family:store.timelines)for(auto& thread:family.second){
        auto& rows=thread.second;
        if(!std::is_sorted(rows.begin(),rows.end(),by_value))
            std::stable_sort(rows.begin(),rows.end(),by_value);
    }
}

const std::vector<State>& Store::state_rows(std::int64_t tid)const noexcept{
    static const std::vector<State> empty;const auto found=states.find(tid);return found==states.end()?empty:found->second;
}
const std::vector<Function>& Store::function_rows(std::int64_t tid)const noexcept{
    static const std::vector<Function> empty;const auto found=functions.find(tid);return found==functions.end()?empty:found->second;
}
const std::vector<Wake>& Store::wake_rows(std::int64_t tid)const noexcept{
    static const std::vector<Wake> empty;const auto found=wakes.find(tid);return found==wakes.end()?empty:found->second;
}
const std::vector<Point>& Store::point_rows(const std::string& family,std::int64_t tid)const noexcept{
    static const std::vector<Point> empty;const auto group=timelines.find(family);if(group==timelines.end())return empty;
    const auto found=group->second.find(tid);return found==group->second.end()?empty:found->second;
}
const std::vector<FileIoEvent>& Store::file_io_rows()const noexcept{return file_io_events;}
const std::vector<BioLatencyEvent>& Store::bio_latency_rows()const noexcept{return bio_latency_events;}
std::int64_t Store::intern_resource_path(const std::string& value){
    if(!valid_utf8(value))throw std::runtime_error("invalid UTF-8 in native resource path");
    const auto found=resource_path_ids.find(value);if(found!=resource_path_ids.end())return found->second;
    if(std::uint64_t(resource_paths.size())>=std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
        throw std::runtime_error("native resource path dictionary exceeds signed 64-bit range");
    const auto id=static_cast<std::int64_t>(resource_paths.size());
    resource_paths.push_back(value);resource_path_ids.emplace(resource_paths.back(),id);return id;
}
const std::string* Store::resource_path(std::int64_t id)const noexcept{
    if(id<0||std::uint64_t(id)>=resource_paths.size())return nullptr;
    return &resource_paths[std::size_t(id)];
}
const std::map<std::int64_t,std::vector<State>>& Store::state_threads()const noexcept{return states;}
const std::map<std::int64_t,std::vector<Function>>& Store::function_threads()const noexcept{return functions;}
const std::map<std::int64_t,std::vector<Wake>>& Store::wake_threads()const noexcept{return wakes;}
const std::map<std::string,std::map<std::int64_t,std::vector<Point>>>& Store::point_families()const noexcept{return timelines;}
const std::string* Store::thread_name(std::int64_t tid)const noexcept{
    const auto found=names.find(tid);return found==names.end()?nullptr:&found->second;
}
const std::int64_t* Store::process_id(std::int64_t tid)const noexcept{
    const auto found=processes.find(tid);return found==processes.end()?nullptr:&found->second;
}
const std::map<std::int64_t,std::string>& Store::thread_names()const noexcept{return names;}
const std::map<std::int64_t,std::int64_t>& Store::process_ids()const noexcept{return processes;}
void NextInfoTable::append(const std::string& key,std::int64_t stamp,const std::string& text,std::int64_t line){
    const auto [entry,inserted]=ids.try_emplace(text,texts.size());
    if(inserted)texts.push_back(text);
    threads[key].push_back({stamp,line,entry->second});
}
const std::vector<NextInfoTable::Point>& NextInfoTable::rows(std::int64_t tid)const{
    static const std::vector<Point> empty;
    const auto found=threads.find(std::to_string(tid));
    return found==threads.end()?empty:found->second;
}
MetadataRows Store::blocked_rows(std::int64_t tid)const{
    const auto key=std::to_string(tid);
    const auto found=blocked.find(key);
    if(found!=blocked.end())return MetadataRows(&found->second);
    const auto& legacy=metadata.at("blocked_reasons");
    return MetadataRows(std::holds_alternative<Object>(legacy.data)
        ?std::get_if<Array>(&legacy.at(key).data):nullptr);
}
Value Store::project_threads(const std::string& family)const{
    Object result;
    if(family=="blocked_reasons"){
        for(const auto& [key,group]:blocked){
            Array rows;rows.reserve(group.size());
            for(const auto row:MetadataRows(&group))rows.push_back(row.project());
            result.emplace(key,std::move(rows));
        }
    }else{
        for(const auto& [key,group]:next_info.threads){
            Array rows;rows.reserve(group.size());
            for(const auto& point:group)rows.emplace_back(Array{point.stamp,next_info.texts[point.text_id],point.line});
            result.emplace(key,std::move(rows));
        }
    }
    return result;
}
const Value* Store::metadata_family(const std::string& family)const{
    if((family=="blocked_reasons"&&!blocked.empty())||(family=="next_info"&&!next_info.threads.empty())){
        auto found=projected_metadata_.find(family);
        if(found==projected_metadata_.end())found=projected_metadata_.emplace(family,project_threads(family)).first;
        return &found->second;
    }
    if(compact_events(family)){
        auto found=projected_metadata_.find(family);
        if(found==projected_metadata_.end()){
            Array rows;const auto selected=event_rows(family);rows.reserve(selected.size());
            for(const auto row:selected)rows.push_back(row.project());
            Value projected=std::move(rows);
            if(family=="binder_pairs"){Value wrapper=metadata.at(family);wrapper["pairs"]=std::move(projected);projected=std::move(wrapper);}
            found=projected_metadata_.emplace(family,std::move(projected)).first;
        }
        return &found->second;
    }
    if(!std::holds_alternative<Object>(metadata.data))return nullptr;
    const auto& values=std::get<Object>(metadata.data);const auto found=values.find(family);
    return found==values.end()?nullptr:&found->second;
}
bool Store::compact_family(const std::string& family)noexcept{
    return family=="interrupt_intervals"||family=="cpu_idle_intervals"||family=="scheduler_idle_intervals"||family=="filemap_events"||family=="frame_timeline"||
        family=="binder_events"||family=="binder_pairs"||family=="block_requests"||family=="io_intervals"||
        family=="operation_preemption_switches"||family=="instant_markers";
}
MetadataRows Store::event_rows(const std::string& family)const{
    const auto found=compact_metadata_.find(family);if(found!=compact_metadata_.end())return MetadataRows(&found->second);
    const auto& fields=std::get<Object>(metadata.data);const auto value=fields.find(family);
    if(value==fields.end())return MetadataRows(static_cast<const Array*>(nullptr));
    if(family=="binder_pairs"&&!std::holds_alternative<Object>(value->second.data))
        return MetadataRows(static_cast<const Array*>(nullptr));
    const auto& rows=family=="binder_pairs"&&std::holds_alternative<Object>(value->second.data)?value->second.at("pairs"):value->second;
    return MetadataRows(std::get_if<Array>(&rows.data));
}
void Store::compact_event_family(const std::string& family){
    // Discard only append-time lookup nodes and spare capacity. Queries,
    // projection and the wire writer read the same rows, offsets and IDs.
    const auto finish=[](CompactRows& rows){
        rows.string_ids_.clear();
        rows.cells_.shrink_to_fit();
        rows.rows_.shrink_to_fit();
        rows.wide_rows_.shrink_to_fit();
        rows.line_pairs_.shrink_to_fit();
        rows.strings_.shrink_to_fit();
        rows.fallback_.shrink_to_fit();
    };
    if(family=="blocked_reasons"){
        for(auto& item:blocked)finish(item.second);
        return;
    }
    if(const auto current=compact_metadata_.find(family);current!=compact_metadata_.end()){
        finish(current->second);return;
    }
    if(!compact_family(family))return;
    auto& fields=std::get<Object>(metadata.data);const auto found=fields.find(family);if(found==fields.end())return;
    auto* original=&found->second;
    if(family=="binder_pairs"){
        auto* wrapper=std::get_if<Object>(&original->data);if(!wrapper)return;
        const auto pairs=wrapper->find("pairs");if(pairs==wrapper->end())return;original=&pairs->second;
    }
    auto* rows=std::get_if<Array>(&original->data);if(!rows)return;
    auto& compact=compact_metadata_[family];for(auto& row:*rows){
        if(family=="block_requests"&&!std::holds_alternative<Object>(row.data))
            throw std::runtime_error("invalid block request fact in fact store");
        compact.append(std::move(row));
    }
    *original=Array{};projected_metadata_.erase(family);
}
void Store::clear_event_family(const std::string& family){
    compact_metadata_.erase(family);projected_metadata_.erase(family);
    metadata[family]=family=="binder_pairs"?Value(Object{{"pairs",Array{}}}):Value(Array{});
}
void Store::append_event(const std::string& family,Value value){
    if(family=="block_requests"&&!std::holds_alternative<Object>(value.data))
        throw std::runtime_error("invalid block request fact in fact store");
    if(!compact_family(family)){metadata[family].push(std::move(value));return;}
    if(family=="binder_pairs"&&metadata[family].null())metadata[family]=Object{{"pairs",Array{}}};
    auto found=compact_metadata_.find(family);
    if(found==compact_metadata_.end()){
        compact_event_family(family);
        found=compact_metadata_.find(family);
    }
    if(found==compact_metadata_.end()){
        auto& original=metadata[family];
        if(original.null())original=Array{};
        auto* rows=std::get_if<Array>(&original.data);
        if(!rows)throw std::runtime_error("compact metadata family is not an array");
        found=compact_metadata_.emplace(family,CompactRows{}).first;
        for(auto& row:*rows)found->second.append(std::move(row));original=Array{};
    }
    projected_metadata_.erase(family);found->second.append(std::move(value));
}
void Store::replace_last_event(const std::string& family,Value value){
    projected_metadata_.erase(family);compact_metadata_.at(family).replace_last(std::move(value));
}
void Store::sort_events(const std::string& family,const std::string& key){
    projected_metadata_.erase(family);const auto found=compact_metadata_.find(family);
    if(found!=compact_metadata_.end())found->second.sort(key);
    else {auto& rows=metadata[family].items();std::stable_sort(rows.begin(),rows.end(),[&](const auto& a,const auto& b){return a.at(key).integer()<b.at(key).integer();});}
}
void Store::move_event_family_from(Store& source,const std::string& family){
    projected_metadata_.erase(family);compact_metadata_.erase(family);
    auto node=source.compact_metadata_.extract(family);if(!node.empty())compact_metadata_.insert(std::move(node));
    metadata[family]=std::move(source.metadata[family]);source.projected_metadata_.erase(family);
}
void Store::validate_events()const{
    for(const auto& item:compact_metadata_)item.second.validate();
    for(const auto& item:blocked)item.second.validate();
}

Value Store::project(const std::vector<std::pair<std::int64_t,std::int64_t>>& windows)const{
    auto result=metadata;result["states"]=Value::object();result["functions"]=Value::object();result["wakes"]=Value::object();
    if(!blocked.empty())result["blocked_reasons"]=project_threads("blocked_reasons");
    if(!next_info.threads.empty())result["next_info"]=project_threads("next_info");
    for(const auto& family:compact_metadata_){Array rows;rows.reserve(family.second.size());for(std::size_t i=0;i<family.second.size();++i)rows.push_back(family.second.project(i));
        if(family.first=="binder_pairs")result[family.first]["pairs"]=std::move(rows);else result[family.first]=std::move(rows);}
    // Legacy snapshot readers omit absent optional families. Keep actual
    // instantaneous facts in the Store, but do not add an empty public field.
    if(const auto* markers=std::get_if<Array>(&result.at("instant_markers").data);markers&&markers->empty())
        std::get<Object>(result.data).erase("instant_markers");
    if(const auto* counts=std::get_if<Object>(&result.at("nonquantitative_state_counts").data);counts&&counts->empty())
        std::get<Object>(result.data).erase("nonquantitative_state_counts");
    auto overlaps=[&](std::int64_t a,std::int64_t b){return windows.empty()||std::any_of(windows.begin(),windows.end(),[&](const auto& w){return a<w.second&&w.first<b;});};
    for(const auto& thread:states){Array rows;for(const auto& row:thread.second)if(overlaps(row.start(),row.end()))
        rows.emplace_back(Array{row.start(),row.end(),state_name(row.kind),row.line(),row.end_line(),row.cpu()<0?Value():Value(row.cpu())});
        if(windows.empty()||!rows.empty())result["states"][std::to_string(thread.first)]=std::move(rows);}
    for(const auto& thread:functions){Array rows;
        for(std::size_t i=0;i<thread.second.size();++i){const auto& row=thread.second[i];if(!overlaps(row.start(),row.end()))continue;
            rows.emplace_back(Object{{"id",std::int64_t(i)},{"parent_id",row.parent<0?Value():Value(row.parent)},{"name",row.name()},
                {"start_ns",row.start()},{"end_ns",row.end()},{"source_lines",Array{row.line,row.end_line}},{"process_id",row.pid},
                {"marker_complete",true},{"async_marker",row.asynchronous},{"cookie",row.asynchronous?Value(row.cookie.text()):Value()},
                {"finish_tid",row.finish<0?Value():Value(row.finish)}});
        }if(!rows.empty())result["functions"][std::to_string(thread.first)]=std::move(rows);
    }
    for(const auto& thread:wakes){Array rows;for(const auto& row:thread.second){const auto t=row.stamp;
        const bool point_in_window=windows.empty()||std::any_of(windows.begin(),windows.end(),[&](const auto& w){return w.first<=t&&t<w.second;});
        if(!point_in_window&&!(row.wait_start>=0&&overlaps(row.wait_start,t)))continue;
        Value item=Object{{"timestamp_ns",t},{"waker_tid",row.waker()},{"wakee_tid",row.wakee},{"event_kind",row.kind==1?"sched_wakeup":row.kind==2?"sched_wakeup_new":"sched_waking"},
            {"source_line",row.line()},{"exited_state",state_name(row.state)},{"wait_start_ns",row.wait_start>=0?Value(row.wait_start):Value()},
            {"wait_start_line",row.wait_line()>=0?Value(row.wait_line()):Value()},{"emitter_context","task_or_interrupt_unresolved"},{"causal_claim",false}};
        if(row.wait_start>=0){
            item["raw_exited_state"]=state_name(row.io?3:row.state);
            if(const auto* name=thread_name(row.waker()))item["waker_thread_name"]=*name;
        }
        if(row.io){item["io_classification"]="udk_irq_wakeup";
            item["io_wait_start_ns"]=row.wait_start;item["io_wait_end_ns"]=t;}
        rows.push_back(std::move(item));}
        if(!rows.empty())result["wakes"][std::to_string(thread.first)]=std::move(rows);}
    for(const auto& family:timelines)for(const auto& thread:family.second){
        if(family.first=="off_cpu_unknown"||family.first=="wake_priority")continue;
        Array rows;
        for(const auto& p:thread.second){
            if(family.first=="priorities")rows.emplace_back(Array{p.stamp,p.a(),p.line(),p.kind==0?"sched_switch":"sched_pi_setprio"});
            else if(family.first=="cpu_frequencies")rows.emplace_back(Array{p.stamp,p.a(),p.line()});
            else rows.emplace_back(Array{p.stamp,p.a(),p.b(),p.line()});
        }result[family.first][std::to_string(thread.first)]=std::move(rows);}
    result["thread_names"]=Value::object();for(const auto& row:names)result["thread_names"][std::to_string(row.first)]=row.second;
    result["thread_process_ids"]=Value::object();for(const auto& row:processes)result["thread_process_ids"][std::to_string(row.first)]=row.second;
    result["event_count"]=std::int64_t(event_count);result["quality_issue_count"]=std::int64_t(quality_count);
    result["open_markers"]=std::int64_t(open_markers);result["first_ns"]=first;result["last_ns"]=last;
    result["source_format"]="openharmony_sys";result["archive_member"]={};result["adapter_caveats"]=Array{};
    result["extractor_backend"]="cpp_fact_store";result["scheduler_backend"]="cpp_fact_store";result["marker_backend"]="cpp_fact_store";
    return result;
}

// Pointer-free persistence. Only facts are serialized, never raw Trace pages.
static constexpr std::uint64_t kFnvOffset=14695981039346656037ull;
static constexpr std::uint64_t kFnvPrime=1099511628211ull;
static std::uint64_t update_checksum(std::uint64_t hash,const char* bytes,std::size_t size){
    for(std::size_t i=0;i<size;++i){hash^=static_cast<unsigned char>(bytes[i]);hash*=kFnvPrime;}
    return hash;
}
// Coalesce scalar writes and checksum exactly the bytes sent to the stream.
// The footer itself is not part of the checksum.
class FactOutput {
    std::ofstream stream;
    std::array<char,64*1024> buffer;
    std::size_t used=0;
    std::uint64_t hash=kFnvOffset;
    const std::uint32_t* cancelled;
    void flush_block(){
        if(cancelled&&*cancelled)throw std::runtime_error("fact store save cancelled");
        hash=update_checksum(hash,buffer.data(),used);
        stream.write(buffer.data(),std::streamsize(used));
        if(!stream)throw std::runtime_error("fact store write failed");
        used=0;
    }
public:
    FactOutput(const std::string& path,const std::uint32_t* stop)
        :stream(perfsage::native_io_path(path),std::ios::binary|std::ios::trunc),cancelled(stop){
        if(!stream)throw std::runtime_error("cannot create fact store");
    }
    void write(const char* data,std::size_t size){
        while(size){
            if(used==buffer.size())flush_block();
            const auto n=std::min(size,buffer.size()-used);
            std::memcpy(buffer.data()+used,data,n);
            used+=n;data+=n;size-=n;
        }
    }
    void finish(){
        flush_block();
        stream.write(reinterpret_cast<const char*>(&hash),sizeof(hash));
        stream.close();
        if(!stream)throw std::runtime_error("fact store integrity footer write or close failed");
    }
};
template<class T> static void put(FactOutput& out,const T& value){out.write(reinterpret_cast<const char*>(&value),sizeof(value));}
template<class T> static T get(std::istream& in){T value{};in.read(reinterpret_cast<char*>(&value),sizeof(value));if(!in)throw std::runtime_error("truncated fact store");return value;}
// A load knows its payload bound once. Tracking consumed bytes preserves the
// allocation guards without seeking to EOF and back for every nested length.
class FactInput {
    std::istream& stream;
    std::uint64_t bytes_left;
    std::array<char,64*1024> buffer;
    std::size_t cursor=0,limit=0;
    void refill(){
        limit=std::size_t(std::min<std::uint64_t>(buffer.size(),bytes_left));
        stream.read(buffer.data(),std::streamsize(limit));
        if(!stream)throw std::runtime_error("truncated fact store");
        cursor=0;
    }
public:
    FactInput(std::istream& input,std::uint64_t length):stream(input),bytes_left(length){}
    std::uint64_t remaining()const noexcept{return bytes_left;}
    int peek(){if(!bytes_left)throw std::runtime_error("truncated fact store");if(cursor==limit)refill();return static_cast<unsigned char>(buffer[cursor]);}
    void read(char* data,std::streamsize size) {
        if(size<0||std::uint64_t(size)>bytes_left)throw std::runtime_error("truncated fact store");
        while(size){
            if(cursor==limit)refill();
            const auto n=std::min(std::size_t(size),limit-cursor);
            std::memcpy(data,buffer.data()+cursor,n);
            cursor+=n;data+=n;size-=std::streamsize(n);bytes_left-=n;
        }
    }
};
template<class T> static T get(FactInput& in){T value{};in.read(reinterpret_cast<char*>(&value),sizeof(value));return value;}
static void put_string(FactOutput& out,const std::string& s){
    if(!valid_utf8(s))throw std::runtime_error("invalid UTF-8 in native fact store string");
    if(s.size()>std::size_t((std::numeric_limits<std::streamsize>::max)()))throw std::runtime_error("fact store string exceeds stream limit");
    put(out,std::uint64_t(s.size()));out.write(s.data(),s.size());}
static std::uint64_t count(FactInput& in){const auto n=get<std::uint64_t>(in);
    if(n>in.remaining()||n>std::uint64_t((std::numeric_limits<std::size_t>::max)()))throw std::runtime_error("invalid fact store length");return n;}
static constexpr std::uint64_t kFactStoreMagic=0x33544341465350;
static constexpr std::uint64_t kFactStoreV4Magic=0x34544341465350;
static constexpr std::uint64_t kFactStoreV5Magic=0x35544341465350;
static constexpr std::uint64_t kLegacyFactStoreMagic=0x32544341465350;
static std::uint64_t checksum_prefix(const std::string& path,std::uint64_t size,
    const std::uint32_t* cancelled=nullptr,std::uint64_t* polls=nullptr){
    std::ifstream in(perfsage::native_io_path(path),std::ios::binary);if(!in)throw std::runtime_error("cannot read fact store for integrity check");
    std::array<char,64*1024> buffer{};std::uint64_t hash=kFnvOffset,remaining=size;
    while(remaining){const auto chunk=std::streamsize(std::min<std::uint64_t>(remaining,buffer.size()));in.read(buffer.data(),chunk);
        if(in.gcount()!=chunk)throw std::runtime_error("truncated fact store during integrity check");
        hash=update_checksum(hash,buffer.data(),std::size_t(chunk));
        if(cancelled&&*cancelled)throw std::runtime_error("fact store load cancelled");
        if(polls)load_poll(cancelled,*polls);
        remaining-=std::uint64_t(chunk);
    }
    return hash;
}
static bool get_bool(FactInput& in){const auto value=get<std::uint8_t>(in);if(value>1)throw std::runtime_error("invalid fact store boolean");return value!=0;}
static std::string get_string(FactInput& in){
    const auto n=count(in);if(n>std::uint64_t((std::numeric_limits<std::streamsize>::max)())||n>std::uint64_t((std::numeric_limits<std::size_t>::max)()))
        throw std::runtime_error("fact store string exceeds platform limit");
    std::string s(std::size_t(n),'\0');in.read(s.data(),std::streamsize(n));
    if(!valid_utf8(s))throw std::runtime_error("invalid UTF-8 in native fact store string");return s;}
static void save_poll(const std::uint32_t* cancelled,std::uint64_t& polls){
    if((++polls&4095u)==0u&&cancelled&&*cancelled)throw std::runtime_error("fact store save cancelled");
}
[[maybe_unused]] static void put_value(FactOutput& out,const Value& value,const std::uint32_t* cancelled,std::uint64_t& polls){
    if(std::holds_alternative<IdentityInteger>(value.data))throw std::runtime_error("boundary identity integer is not a durable fact scalar");
    save_poll(cancelled,polls);
    put(out,std::uint8_t(value.data.index()));
    if(const auto* v=std::get_if<bool>(&value.data))put(out,std::uint8_t(*v));
    else if(const auto* v=std::get_if<std::int64_t>(&value.data))put(out,*v);
    else if(const auto* v=std::get_if<std::string>(&value.data))put_string(out,*v);
    else if(const auto* v=std::get_if<double>(&value.data)){if(!std::isfinite(*v))throw std::runtime_error("non-finite number in native fact store");put(out,*v);}
    else if(const auto* v=std::get_if<Array>(&value.data)){put(out,std::uint64_t(v->size()));for(const auto& x:*v)put_value(out,x,cancelled,polls);}
    else if(const auto* v=std::get_if<Object>(&value.data)){put(out,std::uint64_t(v->size()));for(const auto& x:*v){put_string(out,x.first);put_value(out,x.second,cancelled,polls);}}
}
// Grouped families retain the original object-of-arrays wire shape. Decode
// one row at a time so a cache hit never needs a second full-size object tree.
template<class ReadRow>
static void read_fact_thread(FactInput& in,Store& store,const std::string& family,
                             const std::string& tid,ReadRow read_row){
    if(get<std::uint8_t>(in)!=4)throw std::runtime_error("invalid fact thread array");
    const auto length=count(in);
    if(family=="blocked_reasons"){
        auto [group,inserted]=store.blocked.try_emplace(tid);
        if(!inserted)throw std::runtime_error("duplicate blocked thread");
        for(std::uint64_t j=0;j<length;++j)group->second.append(read_row());
    }else{
        if(!store.next_info.threads.try_emplace(tid).second)throw std::runtime_error("duplicate scheduler thread");
        for(std::uint64_t j=0;j<length;++j){
            const auto row=read_row();
            const auto& point=row.items();
            if(point.size()!=3||!std::holds_alternative<std::int64_t>(point[0].data)||
               !std::holds_alternative<std::string>(point[1].data)||!std::holds_alternative<std::int64_t>(point[2].data))
                throw std::runtime_error("invalid next_info fact");
            store.next_info.append(tid,point[0].integer(),point[1].text(),point[2].integer());
        }
    }
}
static Value get_value(FactInput& in,int depth=0,const std::uint32_t* cancelled=nullptr,
    std::uint64_t* polls=nullptr,Store* store=nullptr,int type=-1){
    if(polls)load_poll(cancelled,*polls);
    if(depth>128)throw std::runtime_error("fact store nesting exceeds budget");
    switch(type<0?get<std::uint8_t>(in):type){
        case 0:return {};case 1:{const auto value=get<std::uint8_t>(in);if(value>1)throw std::runtime_error("invalid fact store boolean");return bool(value);}
        case 2:return get<std::int64_t>(in);case 3:return get_string(in);case 6:{const auto value=get<double>(in);if(!std::isfinite(value))throw std::runtime_error("invalid fact store number");return value;}
        case 4:{Array a;const auto n=count(in);a.reserve(std::size_t(n));for(std::uint64_t i=0;i<n;++i)a.push_back(get_value(in,depth+1,cancelled,polls));return a;}
        case 5:{Object o;const auto n=count(in);for(std::uint64_t i=0;i<n;++i){auto key=get_string(in);
            if(o.count(key))throw std::runtime_error("duplicate fact store object key");
            if(depth==0&&store&&(key=="blocked_reasons"||key=="next_info")&&in.peek()==5){
                get<std::uint8_t>(in);const auto groups=count(in);
                for(std::uint64_t j=0;j<groups;++j){
                    const auto tid=get_string(in);
                    read_fact_thread(in,*store,key,tid,[&]{return get_value(in,depth+3,cancelled,polls);});
                }
                o.emplace(std::move(key),Object{});
            }else if(depth==0&&store&&Store::compact_family(key)&&key!="binder_pairs"){
                const auto tag=get<std::uint8_t>(in);
                if(tag==4){const auto length=count(in);store->metadata[key]=Array{};
                    for(std::uint64_t j=0;j<length;++j)store->append_event(key,get_value(in,depth+2,cancelled,polls));
                    o.emplace(std::move(key),Array{});
                }else o.emplace(std::move(key),get_value(in,depth+1,cancelled,polls,nullptr,tag));
            }else o.emplace(std::move(key),get_value(in,depth+1,cancelled,polls));
        }return o;}
        default:throw std::runtime_error("invalid fact store type");
    }
}
static void validate_value(const Value& value,int depth=0){
    if(depth>128)throw std::runtime_error("fact store nesting exceeds budget");
    if(std::holds_alternative<IdentityInteger>(value.data))throw std::runtime_error("boundary identity integer is not a durable fact scalar");
    if(const auto* text=std::get_if<std::string>(&value.data)){if(!valid_utf8(*text))throw std::runtime_error("invalid UTF-8 in native fact store string");}
    else if(const auto* number=std::get_if<double>(&value.data)){if(!std::isfinite(*number))throw std::runtime_error("non-finite number in native fact store");}
    else if(const auto* rows=std::get_if<Array>(&value.data))for(const auto& row:*rows)validate_value(row,depth+1);
    else if(const auto* fields=std::get_if<Object>(&value.data))for(const auto& field:*fields){
        if(!valid_utf8(field.first))throw std::runtime_error("invalid UTF-8 in native fact store key");validate_value(field.second,depth+1);}
}
static void validate_store(const Store& store){
    validate_value(store.metadata);
    store.validate_events();
    if(!std::holds_alternative<Object>(store.metadata.data))throw std::runtime_error("fact store metadata is not an object");
    const auto signed_max=std::uint64_t((std::numeric_limits<std::int64_t>::max)());
    if(store.event_count>signed_max||store.line_count>signed_max||store.quality_count>signed_max||store.open_markers>signed_max)
        throw std::runtime_error("fact store counters exceed signed 64-bit projection limits");
    if(store.event_count&&(store.first<0||store.last<store.first||store.line_count<store.event_count))
        throw std::runtime_error("invalid fact store event bounds");
    const bool sqlite_rows=store.metadata.at("source_ref_kind").text()=="sqlite_row_id";
    auto valid_line=[&](std::int64_t line){return (sqlite_rows?line>=0:line>0)&&std::uint64_t(line)<=store.line_count;};
    for(const auto& thread:store.states)for(const auto& row:thread.second)
        if(row.start()<0||row.end()<=row.start()||row.kind<1||row.kind>5||!valid_line(row.line())||!valid_line(row.end_line())||row.cpu()< -1)
            throw std::runtime_error("invalid state row in fact store");
    for(const auto& thread:store.functions)for(std::size_t i=0;i<thread.second.size();++i){const auto& row=thread.second[i];
        if(row.tid!=thread.first||row.start()<0||row.end()<row.start()||!row.closed||!valid_line(row.line)||!valid_line(row.end_line)||
           row.parent< -1||(row.parent>=0&&(std::uint64_t(row.parent)>=thread.second.size()||row.parent==std::int64_t(i)))||
           !valid_utf8(row.name())||!valid_utf8(row.cookie.text()))
            throw std::runtime_error("invalid function row in fact store");}
    // SQLite callstack rows are ordered by timestamp, not parent identity, so
    // valid parents may appear after their children. Preserve row identity and
    // order while rejecting cyclic ancestry before saving or consuming facts.
    for(const auto& thread:store.functions) {
        std::vector<std::uint8_t> color(thread.second.size(),0);
        std::vector<std::size_t> path;
        for(std::size_t origin=0;origin<thread.second.size();++origin) {
            if(color[origin])continue;
            path.clear();std::size_t cursor=origin;
            while(color[cursor]==0) {
                color[cursor]=1;path.push_back(cursor);
                const auto parent=thread.second[cursor].parent;
                if(parent<0)break;
                cursor=std::size_t(parent);
            }
            if(color[cursor]==1&&(!path.empty()&&std::size_t(thread.second[path.back()].parent)==cursor))
                throw std::runtime_error("cyclic function ancestry in fact store");
            for(const auto index:path)color[index]=2;
        }
    }
    const bool sqlite_row_refs=store.metadata.at("source_ref_kind").text()=="sqlite_row_id";
    for(const auto& thread:store.wakes)for(const auto& row:thread.second)
        if(row.wakee!=thread.first||row.stamp<0||row.kind<1||row.kind>3||row.state<0||row.state>5||
           (row.line()==0?!sqlite_row_refs:!valid_line(row.line()))||
           (row.wait_start<0&&row.wait_start!=-1)||(row.wait_start>=0&&row.wait_start>row.stamp)||
           (row.wait_line()<0&&row.wait_line()!=-1)||(row.wait_start<0&&row.wait_line()!=-1))
            throw std::runtime_error("invalid wake row in fact store");
    for(const auto& family:store.timelines)for(const auto& thread:family.second)for(const auto& row:thread.second)
        if(row.stamp<0||!valid_line(row.line()))throw std::runtime_error("invalid point row in fact store");
    for(const auto& row:store.names)if(!valid_utf8(row.second))throw std::runtime_error("invalid UTF-8 in native thread name");
    if(store.resource_path_ids.size()!=store.resource_paths.size())
        throw std::runtime_error("invalid native resource path dictionary index");
    for(std::size_t i=0;i<store.resource_paths.size();++i) {
        const auto& path=store.resource_paths[i];const auto found=store.resource_path_ids.find(path);
        if(!valid_utf8(path)||found==store.resource_path_ids.end()||found->second!=std::int64_t(i))
            throw std::runtime_error("invalid native resource path dictionary entry");
    }
    for(const auto& row:store.file_io_events) {
        const bool has_path=row.path_id>=0&&std::uint64_t(row.path_id)<store.resource_paths.size();
        if(row.start<0||row.end<=row.start||row.tid<0||row.process_id<0||!valid_line(row.line)||
           row.fd< -1||row.operation<0||row.path_id< -1||(row.path_id>=0&&!has_path)||
           row.path_source_line< -1||(row.path_source_line>=0&&!valid_line(row.path_source_line))||
           row.path_resolution<0||row.path_resolution>2||
           (row.path_resolution==0&&(!has_path||row.path_source_line!=row.line))||
           (row.path_resolution==1&&(!has_path||row.path_source_line<0))||
           (row.path_resolution==2&&(row.path_id!=-1||row.path_source_line!=-1)))
            throw std::runtime_error("invalid file-system sample in fact store");
    }
    for(const auto& row:store.bio_latency_events) {
        const bool has_path=row.path_id>=0&&std::uint64_t(row.path_id)<store.resource_paths.size();
        if(row.start<0||row.end<=row.start||row.tid<0||!valid_line(row.line)||row.path_id< -1||
           (row.path_id>=0&&!has_path)||(row.path_resolution!=0&&row.path_resolution!=2)||
           (row.path_resolution==0&&!has_path)||(row.path_resolution==2&&row.path_id!=-1))
            throw std::runtime_error("invalid BIO sample in fact store");
    }
    // Block request rows are typed access facts, not file accesses: a device
    // sector range never becomes a file offset and a completion endpoint stays
    // unobserved when the producer did not emit it.
        for(const auto row:store.event_rows("block_requests")) {
            if(row.value&&!std::holds_alternative<Object>(row.value->data))throw std::runtime_error("invalid block request fact in fact store");
            const auto start=row.at("start_ns").integer(-1),issuer=row.at("issuer_tid").integer(-1);
            const auto sector=row.at("sector").integer(-1),nr=row.at("nr_sector").integer(-1);
            const auto line=row.at("source_line").integer(-1);
            const auto status=row.at("status").text(),device=row.at("dev").text();
            const bool known_status=status=="issued"||status=="complete"||status=="completion_ambiguous"||
                status=="complete_without_issue";
            if(start<0||issuer<0||sector<0||nr<0||line<0||!known_status||!valid_utf8(device))
                throw std::runtime_error("invalid block request fact in fact store");
            if(status=="complete") {
                const auto end=row.at("end_ns").integer(-1),complete_tid=row.at("complete_tid").integer(-1);
                if(end<start||complete_tid<0)throw std::runtime_error("invalid block request completion in fact store");
            }
            for(const char* key:{"offset_bytes","length_bytes","bytes"}) {
                const auto& observed=row.at(key);
                if(observed.null())continue;
                if(observed.data.index()!=2||observed.integer(-1)<0)
                    throw std::runtime_error("invalid block request range in fact store");
            }
        }
}
// Storage-only codec. Shared strings/schemas retain exact Values; CompactRows
// is serialized from its existing columns without projecting per-event maps.
struct FactWireWriter {
    FactOutput& out;
    const std::uint32_t* cancelled;
    std::uint64_t polls=0;
    std::map<std::string,std::uint32_t> strings;
    std::map<std::vector<std::string>,std::uint32_t> schemas;
    FactWireWriter(FactOutput& stream,const std::uint32_t* stop):out(stream),cancelled(stop){}
    void poll(){save_poll(cancelled,polls);}
    void string(const std::string& text){
        auto found=strings.find(text);
        if(found!=strings.end()){put(out,found->second);return;}
        if(strings.size()>=std::numeric_limits<std::uint32_t>::max())throw std::runtime_error("fact string dictionary exceeds limit");
        const auto id=static_cast<std::uint32_t>(strings.size());strings.emplace(text,id);
        put(out,id);put_string(out,text);
    }
    void schema(const std::vector<std::string>& keys){
        auto found=schemas.find(keys);
        if(found!=schemas.end()){put(out,found->second);return;}
        if(schemas.size()>=std::numeric_limits<std::uint32_t>::max())throw std::runtime_error("fact schema dictionary exceeds limit");
        const auto id=static_cast<std::uint32_t>(schemas.size());schemas.emplace(keys,id);
        put(out,id);put(out,std::uint64_t(keys.size()));for(const auto& key:keys)string(key);
    }
    void scalar(std::uint8_t type,std::uint64_t bits){
        put(out,type);
        if(type==1)put(out,std::uint8_t(bits));
        else if(type==2||type==6)put(out,bits);
        else if(type!=0)throw std::runtime_error("invalid compact fact scalar");
    }
    void compact(const CompactRows& rows){
        if(rows.strings_.size()>=std::numeric_limits<std::uint32_t>::max())throw std::runtime_error("compact string limit exceeded");
        put(out,std::uint8_t(7));
        put(out,std::uint64_t(rows.schemas_.size()));
        for(const auto& keys:rows.schemas_){poll();put(out,std::uint64_t(keys.size()));for(const auto& key:keys)string(key);}
        put(out,std::uint64_t(rows.strings_.size()));for(const auto& text:rows.strings_){poll();string(text);}
        put(out,std::uint64_t(rows.rows_.size()));
        for(std::size_t index=0;index<rows.rows_.size();++index){
            poll();
            const auto row=rows.resolve_row(rows.rows_[index]);
            if(row.nested) {
                put(out,std::numeric_limits<std::uint32_t>::max());
                value(rows.project(index));continue;
            }
            put(out,row.schema);
            if(row.schema==std::numeric_limits<std::uint32_t>::max()){value(rows.fallback_[row.offset]);continue;}
            auto cursor=row.offset;
            for(std::size_t i=0;i<rows.schemas_[row.schema].size();++i){
                const auto [bits,type]=rows.read_cell(cursor);
                if(type==3){put(out,type);put(out,static_cast<std::uint32_t>(bits));}
                else scalar(type,bits);
            }
        }
    }
    // Keep the existing v5 generic-array wire shape for newly compacted families.
    // Stream existing cells directly; saving never expands an entire family.
    void array(const CompactRows& rows){
        put(out,std::uint8_t(4));put(out,std::uint64_t(rows.size()));
        for(const auto ref:rows.rows_){
            poll();
            const auto row=rows.resolve_row(ref);
            if(row.schema==std::numeric_limits<std::uint32_t>::max()){value(rows.fallback_[row.offset]);continue;}
            put(out,std::uint8_t(5));schema(rows.schemas_[row.schema]);
            auto cursor=row.offset;
            for(std::size_t i=0;i<rows.schemas_[row.schema].size();++i){
                const auto [bits,type]=rows.read_cell(cursor);
                if(type==3){put(out,type);string(rows.strings_[std::size_t(bits)]);}
                else if(type==4||type==5)value(rows.fallback_[std::size_t(bits)]);
                else if(type==7){
                    const auto& pair=rows.line_pairs_[std::size_t(bits)];
                    poll();put(out,std::uint8_t(4));put(out,std::uint64_t(2));
                    value(pair[0]);value(pair[1]);
                }
                else scalar(type,bits);
            }
        }
    }
    void pairs(const Value& wrapper,const CompactRows& rows){
        const auto& fields=std::get<Object>(wrapper.data);put(out,std::uint8_t(5));
        std::vector<std::string> keys;for(const auto& item:fields)keys.push_back(item.first);schema(keys);
        for(const auto& item:fields){if(item.first=="pairs")array(rows);else value(item.second);}
    }
    void value(const Value& v,const Store* store=nullptr){
        poll();const auto type=static_cast<std::uint8_t>(v.data.index());put(out,type);
        if(type==0)return;
        if(const auto* x=std::get_if<bool>(&v.data))put(out,std::uint8_t(*x));
        else if(const auto* x=std::get_if<std::int64_t>(&v.data))put(out,*x);
        else if(const auto* x=std::get_if<double>(&v.data))put(out,*x);
        else if(const auto* x=std::get_if<std::string>(&v.data))string(*x);
        else if(const auto* x=std::get_if<Array>(&v.data)){
            put(out,std::uint64_t(x->size()));for(const auto& row:*x)value(row);
        }else if(const auto* x=std::get_if<Object>(&v.data)){
            std::vector<std::string> keys;keys.reserve(x->size());for(const auto& item:*x)keys.push_back(item.first);schema(keys);
            for(const auto& item:*x){
                if(store&&item.first=="blocked_reasons"&&!store->blocked.empty()){
                    put(out,std::uint8_t(5));std::vector<std::string> tids;
                    for(const auto& group:store->blocked)tids.push_back(group.first);
                    schema(tids);
                    for(const auto& group:store->blocked)array(group.second);
                }else if(store&&item.first=="next_info"&&!store->next_info.threads.empty()){
                    put(out,std::uint8_t(5));std::vector<std::string> tids;
                    for(const auto& group:store->next_info.threads)tids.push_back(group.first);
                    schema(tids);
                    for(const auto& group:store->next_info.threads){
                        put(out,std::uint8_t(4));put(out,std::uint64_t(group.second.size()));
                        for(const auto& point:group.second){
                            put(out,std::uint8_t(4));put(out,std::uint64_t(3));
                            value(point.stamp);put(out,std::uint8_t(3));string(store->next_info.texts[point.text_id]);value(point.line);
                        }
                    }
                }else if(store&&store->compact_events(item.first)){
                    const auto& rows=store->compact_metadata_.at(item.first);
                    if(item.first=="binder_pairs")pairs(item.second,rows);
                    else if(item.first=="binder_events"||item.first=="block_requests"||item.first=="io_intervals"||item.first=="instant_markers")array(rows);
                    else compact(rows);
                }
                else value(item.second);
            }
        }else throw std::runtime_error("boundary identity integer is not a durable fact scalar");
    }
};
struct FactWireReader {
    FactInput& in;
    const std::uint32_t* cancelled;
    std::uint64_t polls=0;
    std::vector<std::string> strings;
    std::vector<std::vector<std::string>> schemas;
    FactWireReader(FactInput& stream,const std::uint32_t* stop):in(stream),cancelled(stop){}
    void poll(){load_poll(cancelled,polls);}
    std::string string(){
        poll();const auto id=get<std::uint32_t>(in);
        if(id>strings.size())throw std::runtime_error("invalid fact string dictionary reference");
        if(id==strings.size())strings.push_back(get_string(in));
        return strings[id];
    }
    std::uint32_t schema(){
        const auto id=get<std::uint32_t>(in);
        if(id>schemas.size())throw std::runtime_error("invalid fact schema dictionary reference");
        if(id==schemas.size()){
            const auto n=count(in);std::vector<std::string> keys;
            for(std::uint64_t i=0;i<n;++i){auto key=string();if(!keys.empty()&&key<=keys.back())throw std::runtime_error("unordered fact schema keys");keys.push_back(std::move(key));}
            schemas.push_back(std::move(keys));
        }
        return id;
    }
    CompactRows compact(){
        CompactRows rows;const auto schemas_count=count(in);
        if(schemas_count>=std::numeric_limits<std::uint32_t>::max())throw std::runtime_error("compact schema limit exceeded");
        for(std::uint64_t i=0;i<schemas_count;++i){
            const auto n=count(in);std::vector<std::string> keys;
            for(std::uint64_t j=0;j<n;++j){auto key=string();if(!keys.empty()&&key<=keys.back())throw std::runtime_error("unordered compact fact schema");keys.push_back(std::move(key));}
            if(!rows.schema_ids_.emplace(keys,static_cast<std::uint32_t>(i)).second)throw std::runtime_error("duplicate compact schema");
            rows.schemas_.push_back(std::move(keys));
        }
        const auto string_count=count(in);
        if(string_count>=std::numeric_limits<std::uint32_t>::max())throw std::runtime_error("compact string limit exceeded");
        for(std::uint64_t i=0;i<string_count;++i){auto text=string();if(!rows.string_ids_.emplace(text,rows.strings_.size()).second)throw std::runtime_error("duplicate compact fact string");rows.strings_.push_back(std::move(text));}
        const auto n=count(in);
        for(std::uint64_t i=0;i<n;++i){
            poll();const auto id=get<std::uint32_t>(in);
            if(id==std::numeric_limits<std::uint32_t>::max()){
                rows.append_row({rows.fallback_.size(),id});rows.fallback_.push_back(value(2));continue;
            }
            if(id>=rows.schemas_.size())throw std::runtime_error("invalid compact fact schema reference");
            rows.append_row({rows.cells_.size(),id});
            for(std::size_t j=0;j<rows.schemas_[id].size();++j){
                const auto type=get<std::uint8_t>(in);std::uint64_t bits=0;
                if(type==1){bits=get<std::uint8_t>(in);if(bits>1)throw std::runtime_error("invalid compact fact boolean");}
                else if(type==2||type==6){bits=get<std::uint64_t>(in);if(type==6){double x;std::memcpy(&x,&bits,8);if(!std::isfinite(x))throw std::runtime_error("non-finite compact fact scalar");}}
                else if(type==3){bits=get<std::uint32_t>(in);if(bits>=rows.strings_.size())throw std::runtime_error("invalid compact fact string reference");}
                else if(type!=0)throw std::runtime_error("invalid compact fact scalar type");
                rows.append_cell({bits,type});
            }
        }
        return rows;
    }
    Value value(int depth=0,Store* store=nullptr,bool pair_object=false){
        poll();if(depth>128)throw std::runtime_error("fact store nesting exceeds budget");
        const auto type=get<std::uint8_t>(in);
        switch(type){
            case 0:return {};
            case 1:{const auto x=get<std::uint8_t>(in);if(x>1)throw std::runtime_error("invalid fact boolean");return bool(x);}
            case 2:return get<std::int64_t>(in);
            case 3:return string();
            case 6:{const auto x=get<double>(in);if(!std::isfinite(x))throw std::runtime_error("non-finite fact scalar");return x;}
            case 4:{const auto n=count(in);Array a;for(std::uint64_t i=0;i<n;++i)a.push_back(value(depth+1));return a;}
            case 5:{
                const auto id=schema();Object o;const auto n=schemas[id].size();
                for(std::size_t i=0;i<n;++i){
                    // Recursive schema definitions can reallocate schemas.
                    auto key=schemas[id][i];
                    if(depth==0&&store&&(key=="blocked_reasons"||key=="next_info")&&in.peek()==5){
                        get<std::uint8_t>(in);const auto threads=schema();const auto groups=schemas[threads].size();
                        for(std::size_t j=0;j<groups;++j){
                            const auto tid=schemas[threads][j];
                            read_fact_thread(in,*store,key,tid,[&]{return value(depth+3);});
                        }
                        o.emplace(std::move(key),Object{});continue;
                    }
                    if(depth==0&&store&&(key=="interrupt_intervals"||key=="cpu_idle_intervals"||key=="scheduler_idle_intervals"||
                            key=="filemap_events"||key=="frame_timeline"||key=="operation_preemption_switches")){
                        if(in.peek()==7){get<std::uint8_t>(in);store->compact_metadata_.emplace(key,compact());o.emplace(std::move(key),Array{});continue;}
                    }
                    if(store&&((depth==0&&(key=="binder_events"||key=="block_requests"||key=="io_intervals"||key=="instant_markers"))||
                        (pair_object&&key=="pairs"))&&in.peek()==4){
                        get<std::uint8_t>(in);const auto length=count(in);CompactRows rows;
                        for(std::uint64_t j=0;j<length;++j){
                            poll();auto row=value(depth+2);
                            if(!pair_object&&key=="block_requests"&&!std::holds_alternative<Object>(row.data))
                                throw std::runtime_error("invalid block request fact in fact store");
                            rows.append(std::move(row));
                        }
                        store->compact_metadata_.emplace(pair_object?"binder_pairs":key,std::move(rows));
                        o.emplace(std::move(key),Array{});continue;
                    }
                    if(depth==0&&store&&key=="binder_pairs"&&in.peek()==5){
                        auto wrapper=value(depth+1,store,true);o.emplace(std::move(key),std::move(wrapper));continue;
                    }
                    o.emplace(std::move(key),value(depth+1));
                }
                return o;
            }
            default:throw std::runtime_error("invalid compact fact value type");
        }
    }
};

std::uintmax_t Store::estimated_resident_bytes()const{
    constexpr auto node_overhead=4*sizeof(void*);
    const auto string_bytes=[](const std::string& text) {
        return text.capacity()+1;
    };
    const auto value_bytes=[&](const auto& self,const Value& value)->std::uintmax_t {
        if(const auto* text=std::get_if<std::string>(&value.data))return string_bytes(*text);
        if(const auto* integer=std::get_if<IdentityInteger>(&value.data))return string_bytes(integer->decimal);
        if(const auto* rows=std::get_if<Array>(&value.data)) {
            std::uintmax_t size=rows->capacity()*sizeof(Value);
            for(const auto& row:*rows)size+=self(self,row);
            return size;
        }
        if(const auto* fields=std::get_if<Object>(&value.data)) {
            std::uintmax_t size=fields->size()*(sizeof(Object::value_type)+node_overhead);
            for(const auto& field:*fields)size+=string_bytes(field.first)+self(self,field.second);
            return size;
        }
        return 0;
    };
    const auto vector_bytes=[](const auto& rows) {
        return rows.capacity()*sizeof(typename std::decay_t<decltype(rows)>::value_type);
    };
    const auto map_bytes=[&](const auto& rows) {
        return rows.size()*(sizeof(typename std::decay_t<decltype(rows)>::value_type)+node_overhead);
    };
    const auto strings_bytes=[&](const auto& rows) {
        std::uintmax_t size=vector_bytes(rows);
        for(const auto& text:rows)size+=string_bytes(text);
        return size;
    };
    std::uintmax_t size=sizeof(Store)+value_bytes(value_bytes,metadata)+value_bytes(value_bytes,decode_statistics);
    size+=map_bytes(states)+map_bytes(functions)+map_bytes(wakes)+map_bytes(timelines);
    const auto scheduler_bytes=[&](const auto& rows,std::size_t wide_bytes=3*sizeof(std::int64_t)){
        return vector_bytes(rows)+wide_bytes*std::count_if(rows.begin(),rows.end(),
            [](const auto& row){return row.is_wide();});
    };
    for(const auto& row:states)size+=scheduler_bytes(row.second,State::wide_bytes);
    for(const auto& row:wakes)size+=scheduler_bytes(row.second);
    for(const auto& row:functions) {
        size+=vector_bytes(row.second);
        for(const auto& call:row.second){
            size+=string_bytes(call.name());
            if(!call.cookie.empty())size+=sizeof(std::string)+string_bytes(call.cookie.text());
        }
    }
    for(const auto& family:timelines) {
        size+=string_bytes(family.first)+map_bytes(family.second);
        for(const auto& row:family.second)size+=scheduler_bytes(row.second);
    }
    size+=map_bytes(names)+map_bytes(processes)+map_bytes(resource_path_ids)+strings_bytes(resource_paths);
    for(const auto& row:names)size+=string_bytes(row.second);
    for(const auto& row:resource_path_ids)size+=string_bytes(row.first);
    size+=vector_bytes(file_io_events)+vector_bytes(bio_latency_events)+map_bytes(compact_metadata_)+map_bytes(projected_metadata_);
    for(const auto& row:projected_metadata_)size+=string_bytes(row.first)+value_bytes(value_bytes,row.second);
    size+=map_bytes(next_info.threads)+strings_bytes(next_info.texts)+map_bytes(next_info.ids)+map_bytes(blocked);
    for(const auto& [key,rows]:next_info.threads)size+=string_bytes(key)+vector_bytes(rows);
    for(const auto& text:next_info.ids)size+=string_bytes(text.first);
    for(const auto* table:{&compact_metadata_,&blocked})for(const auto& [family,rows]:*table) {
        size+=string_bytes(family)+vector_bytes(rows.cells_)+vector_bytes(rows.rows_);
        size+=vector_bytes(rows.wide_rows_)+vector_bytes(rows.line_pairs_);
        size+=vector_bytes(rows.schemas_)+map_bytes(rows.schema_ids_)+strings_bytes(rows.strings_)+map_bytes(rows.string_ids_);
        for(const auto& schema:rows.schemas_)size+=strings_bytes(schema);
        for(const auto& schema:rows.schema_ids_)size+=strings_bytes(schema.first);
        for(const auto& text:rows.string_ids_)size+=string_bytes(text.first);
        size+=vector_bytes(rows.fallback_);
        for(const auto& value:rows.fallback_)size+=value_bytes(value_bytes,value);
    }
    return size;
}

void Store::save(const std::string& path,const std::uint32_t* cancelled)const{
    if(cancelled&&*cancelled)throw std::runtime_error("fact store save cancelled");
    validate_store(*this);
    std::uint64_t polls=0;
    auto poll=[&](){save_poll(cancelled,polls);};
    FactOutput out(path,cancelled);
    // Physical encoding only: logical facts, parser/cache identities and the
    // native-fact-asset generation remain unchanged. Read v2/v3/v4 explicitly.
    put(out,kFactStoreV5Magic);
    put(out,event_count);put(out,line_count);put(out,quality_count);put(out,open_markers);put(out,first);put(out,last);
    FactWireWriter codec(out,cancelled);codec.value(metadata,this);
    put(out,std::uint64_t(states.size()));for(const auto& t:states){poll();put(out,t.first);put(out,std::uint64_t(t.second.size()));for(const auto& r:t.second){poll();put(out,r.start());put(out,r.end());put(out,r.line());put(out,r.end_line());put(out,r.cpu());put(out,std::int32_t(r.kind));}}
    put(out,std::uint64_t(functions.size()));for(const auto& t:functions){poll();put(out,t.first);put(out,std::uint64_t(t.second.size()));for(const auto& r:t.second){poll();
        for(auto v:{r.start(),r.end(),r.line,r.end_line,r.finish,r.pid,r.parent})put(out,v);
        codec.string(r.name());put(out,std::uint8_t((r.asynchronous?1:0)|(r.cookie.empty()?0:2)));
        if(!r.cookie.empty())codec.string(r.cookie.text());}}
    put(out,std::uint64_t(wakes.size()));for(const auto& t:wakes){poll();put(out,t.first);put(out,std::uint64_t(t.second.size()));for(const auto& w:t.second){poll();
        for(auto v:{w.stamp,w.waker(),w.wait_start,w.wait_line(),w.line()})put(out,v);put(out,std::int32_t(w.state));put(out,std::int32_t(w.kind));put(out,std::uint8_t(w.io));}}
    put(out,std::uint64_t(timelines.size()));for(const auto& family:timelines){poll();put_string(out,family.first);put(out,std::uint64_t(family.second.size()));
        for(const auto& thread:family.second){poll();put(out,thread.first);put(out,std::uint64_t(thread.second.size()));for(const auto& p:thread.second){poll();
            put(out,p.stamp);put(out,p.a());put(out,p.b());put(out,p.line());put(out,std::int32_t(p.kind));}}}
    put(out,std::uint64_t(names.size()));for(const auto& t:names){poll();put(out,t.first);put_string(out,t.second);}
    put(out,std::uint64_t(processes.size()));for(const auto& t:processes){poll();put(out,t.first);put(out,t.second);}
    put(out,std::uint64_t(resource_paths.size()));for(const auto& path:resource_paths){poll();put_string(out,path);}
    put(out,std::uint64_t(file_io_events.size()));for(const auto& row:file_io_events){poll();
        for(const auto value:{row.start,row.end,row.tid,row.process_id,row.line,row.fd,row.operation,row.path_id,row.path_source_line})put(out,value);
        put(out,std::uint8_t(row.succeeded));put(out,std::int32_t(row.path_resolution));}
    put(out,std::uint64_t(bio_latency_events.size()));for(const auto& row:bio_latency_events){poll();
        for(const auto value:{row.start,row.end,row.tid,row.line,row.path_id})put(out,value);put(out,std::int32_t(row.path_resolution));}
    if(cancelled&&*cancelled)throw std::runtime_error("fact store save cancelled");
    out.finish();
}
Store Store::load(const std::string& path,const std::uint32_t* cancelled){
    std::uint64_t cancellation_polls=0;
    auto poll=[&](){load_poll(cancelled,cancellation_polls);};
    if(cancelled&&*cancelled)throw std::runtime_error("fact store load cancelled");
    const auto file_path=perfsage::native_io_path(path);
    const auto file_size=std::filesystem::file_size(file_path);
    if(file_size<sizeof(std::uint64_t))throw std::runtime_error("truncated fact store");
    std::ifstream stream(file_path,std::ios::binary);if(!stream)throw std::runtime_error("cannot open fact store");
    const auto magic=get<std::uint64_t>(stream);std::uint64_t payload_size=file_size;
    const bool compact_wire=magic==kFactStoreV5Magic;
    const bool has_resource_sections=magic==kFactStoreV4Magic||compact_wire;
    if(magic==kFactStoreMagic||has_resource_sections){
        if(file_size<sizeof(std::uint64_t)*2)throw std::runtime_error("truncated checksummed fact store");
        payload_size=file_size-sizeof(std::uint64_t);stream.seekg(std::streamoff(payload_size));const auto expected=get<std::uint64_t>(stream);
        if(checksum_prefix(path,payload_size,cancelled,&cancellation_polls)!=expected)throw std::runtime_error("fact store integrity check failed");
        stream.clear();stream.seekg(sizeof(std::uint64_t));
    }else if(magic==kLegacyFactStoreMagic){
        // Read-only compatibility for the earlier unchecksummed format. New
        // writes use the checksummed v4 format; structural validation applies to v2.
        stream.clear();stream.seekg(sizeof(std::uint64_t));
    }else throw std::runtime_error("unsupported fact store version");
    FactInput in(stream,payload_size-sizeof(std::uint64_t));
    FactWireReader codec(in,cancelled);
    Store s;s.event_count=get<std::uint64_t>(in);s.line_count=get<std::uint64_t>(in);s.quality_count=get<std::uint64_t>(in);s.open_markers=get<std::uint64_t>(in);
    s.first=get<std::int64_t>(in);s.last=get<std::int64_t>(in);
    s.metadata=compact_wire?codec.value(0,&s):get_value(in,0,cancelled,&cancellation_polls,&s);
    // Only metadata uses schema references. Strings are shared through the
    // final function cookie, but no later sections refer to either dictionary.
    decltype(codec.schemas)().swap(codec.schemas);
    if(std::holds_alternative<Object>(s.metadata.data))finish_event_storage(s);
    auto n=count(in);for(std::uint64_t i=0;i<n;++i){poll();auto tid=get<std::int64_t>(in);if(s.states.count(tid))throw std::runtime_error("duplicate thread in fact store states");auto m=count(in);auto& rows=s.states[tid];rows.reserve(std::size_t(m));for(std::uint64_t j=0;j<m;++j){poll();
        const auto start=get<std::int64_t>(in),end=get<std::int64_t>(in);
        const auto line=get<std::int64_t>(in),end_line=get<std::int64_t>(in),cpu=get<std::int64_t>(in);
        const auto kind=get<std::int32_t>(in);
        if(kind<1||kind>5)throw std::runtime_error("invalid state row in fact store");
        // A positive legacy interval can become empty on the microsecond grid.
        // Match Builder::change, which emits only positive scheduler spans.
        if(start>=0&&start<end&&start/1000==end/1000)continue;
        rows.emplace_back(start,end,line,end_line,cpu,kind);}}
    n=count(in);for(std::uint64_t i=0;i<n;++i){poll();auto tid=get<std::int64_t>(in);if(s.functions.count(tid))throw std::runtime_error("duplicate thread in fact store functions");auto m=count(in);auto& rows=s.functions[tid];rows.reserve(std::size_t(m));for(std::uint64_t j=0;j<m;++j){poll();
        const auto start=get<std::int64_t>(in),end=get<std::int64_t>(in);
        if(end<start)throw std::runtime_error("invalid function row in fact store");
        Function r;r.set_start(start);r.set_end(end);r.line=get<std::int64_t>(in);r.end_line=get<std::int64_t>(in);r.tid=compact_wire?tid:get<std::int64_t>(in);r.finish=get<std::int64_t>(in);r.pid=get<std::int64_t>(in);r.parent=get<std::int64_t>(in);
        if(compact_wire){r.set_name(codec.string());const auto flags=get<std::uint8_t>(in);
            if(flags>3)throw std::runtime_error("invalid compact function flags");
            r.asynchronous=(flags&1)!=0;if(flags&2)r.cookie=FunctionCookie(codec.string());
        }else{r.set_name(get_string(in));r.cookie=FunctionCookie(get_string(in));r.asynchronous=get_bool(in);}
        r.closed=true;rows.push_back(std::move(r));}}
    decltype(codec.strings)().swap(codec.strings);
    n=count(in);for(std::uint64_t i=0;i<n;++i){poll();auto tid=get<std::int64_t>(in);if(s.wakes.count(tid))throw std::runtime_error("duplicate thread in fact store wakes");auto m=count(in);auto& rows=s.wakes[tid];rows.reserve(std::size_t(m));for(std::uint64_t j=0;j<m;++j){poll();
        const auto stamp=get<std::int64_t>(in),waker=get<std::int64_t>(in),wakee=compact_wire?tid:get<std::int64_t>(in);
        const auto start=get<std::int64_t>(in),wait_line=get<std::int64_t>(in),line=get<std::int64_t>(in);
        const auto state=get<std::int32_t>(in),kind=get<std::int32_t>(in);
        if(state<0||state>5||kind<1||kind>3)throw std::runtime_error("invalid wake row in fact store");
        rows.emplace_back(stamp,waker,wakee,start,wait_line,line,state,kind,get_bool(in));}}
    n=count(in);for(std::uint64_t i=0;i<n;++i){poll();auto name=get_string(in);if(s.timelines.count(name))throw std::runtime_error("duplicate family in fact store timelines");auto m=count(in);auto& family=s.timelines[name];for(std::uint64_t j=0;j<m;++j){poll();
        auto tid=get<std::int64_t>(in);if(family.count(tid))throw std::runtime_error("duplicate thread in fact store timeline");auto len=count(in);auto& rows=family[tid];rows.reserve(std::size_t(len));for(std::uint64_t k=0;k<len;++k){poll();
            const auto stamp=get<std::int64_t>(in),a=get<std::int64_t>(in),b=get<std::int64_t>(in),line=get<std::int64_t>(in);
            rows.emplace_back(stamp,a,b,line,get<std::int32_t>(in));}}}
    n=count(in);for(std::uint64_t i=0;i<n;++i){poll();auto tid=get<std::int64_t>(in);if(!s.names.emplace(tid,get_string(in)).second)throw std::runtime_error("duplicate thread name in fact store");}
    n=count(in);for(std::uint64_t i=0;i<n;++i){poll();auto tid=get<std::int64_t>(in);if(!s.processes.emplace(tid,get<std::int64_t>(in)).second)throw std::runtime_error("duplicate process identity in fact store");}
    if(has_resource_sections) {
        n=count(in);s.resource_paths.reserve(std::size_t(n));
        for(std::uint64_t i=0;i<n;++i){poll();auto path=get_string(in);
            if(std::uint64_t(s.resource_paths.size())>=std::uint64_t((std::numeric_limits<std::int64_t>::max)()))
                throw std::runtime_error("resource path dictionary exceeds signed 64-bit range");
            const auto id=static_cast<std::int64_t>(s.resource_paths.size());
            if(!s.resource_path_ids.emplace(path,id).second)throw std::runtime_error("duplicate resource path in fact store");
            s.resource_paths.push_back(std::move(path));}
        n=count(in);s.file_io_events.reserve(std::size_t(n));
        for(std::uint64_t i=0;i<n;++i){poll();FileIoEvent row{};
            row.start=get<std::int64_t>(in);row.end=get<std::int64_t>(in);row.tid=get<std::int64_t>(in);
            row.process_id=get<std::int64_t>(in);row.line=get<std::int64_t>(in);row.fd=get<std::int64_t>(in);
            row.operation=get<std::int64_t>(in);row.path_id=get<std::int64_t>(in);row.path_source_line=get<std::int64_t>(in);
            row.succeeded=get_bool(in);row.path_resolution=get<std::int32_t>(in);s.file_io_events.push_back(row);}
        n=count(in);s.bio_latency_events.reserve(std::size_t(n));
        for(std::uint64_t i=0;i<n;++i){poll();BioLatencyEvent row{};
            row.start=get<std::int64_t>(in);row.end=get<std::int64_t>(in);row.tid=get<std::int64_t>(in);
            row.line=get<std::int64_t>(in);row.path_id=get<std::int64_t>(in);row.path_resolution=get<std::int32_t>(in);
            s.bio_latency_events.push_back(row);}
    }
    if(cancelled&&*cancelled)throw std::runtime_error("fact store load cancelled");
    if(in.remaining())throw std::runtime_error("trailing fact store payload bytes");
    for(const auto* family:{"binder_events","binder_pairs","block_requests","io_intervals"})
        if(!s.compact_events(family))s.compact_event_family(family);
    validate_store(s);return s;
}

struct Handle {
    Store store;
    std::string text,error;
    explicit Handle(Store&& value):store(std::move(value)){}
};
void* own(Store&& store){return new Handle(std::move(store));}
const Store& view(const void* handle){
    if(!handle)throw std::runtime_error("missing native fact session");
    return static_cast<const Handle*>(handle)->store;
}
Store& mutable_view(void* handle){
    if(!handle)throw std::runtime_error("missing native fact session");
    return static_cast<Handle*>(handle)->store;
}
}

namespace {
thread_local std::string fact_error;
using perfsage::facts::Handle;
}
PERFSAGE_KERNEL int perfsage_facts_abi(){return 1;}
PERFSAGE_KERNEL const char* perfsage_facts_error(){return fact_error.c_str();}
PERFSAGE_KERNEL void perfsage_facts_free(void* value){delete static_cast<Handle*>(value);}
PERFSAGE_KERNEL int perfsage_facts_open(const char* path,void** output){
    if(output)*output=nullptr;fact_error.clear();
    try{if(!path||!output)throw std::runtime_error("invalid fact store input");*output=perfsage::facts::own(perfsage::facts::Store::load(path));return 0;}
    catch(const std::exception& e){fact_error=e.what();return 1;}catch(...){fact_error="native fact store allocation failed";return 1;}
}
PERFSAGE_KERNEL int perfsage_facts_save(const void* value,const char* path){
    fact_error.clear();try{if(!value||!path)throw std::runtime_error("invalid fact store input");static_cast<const Handle*>(value)->store.save(path);return 0;}
    catch(const std::exception& e){fact_error=e.what();return 1;}catch(...){fact_error="native fact store write failed";return 1;}
}
PERFSAGE_KERNEL int perfsage_facts_decode_statistics(void* value,const char** output,std::size_t* size){
    if(output)*output=nullptr;if(size)*size=0;fact_error.clear();
    try {
        if(!value||!output||!size)throw std::runtime_error("invalid decode diagnostic request");
        auto& handle=*static_cast<Handle*>(value);
        const auto& statistics=handle.store.decode_statistics;
        handle.text=statistics.at("status").null()?perfsage::facts::Value(perfsage::facts::Object{
            {"status","not_recorded"}}).json():statistics.json();
        *output=handle.text.data();*size=handle.text.size();return 0;
    }catch(const std::exception& error){fact_error=error.what();return 1;}
    catch(...){fact_error="native decode diagnostic allocation failed";return 1;}
}
PERFSAGE_KERNEL int perfsage_facts_project(void* value,const std::int64_t* windows,std::size_t count,const char** output,std::size_t* size){
    if(output)*output=nullptr;if(size)*size=0;fact_error.clear();
    try{
        if(!value||!output||!size||(count&&!windows))throw std::runtime_error("invalid fact projection");
        std::vector<std::pair<std::int64_t,std::int64_t>> ranges;
        for(std::size_t i=0;i<count;++i){const auto a=windows[2*i],b=windows[2*i+1];if(a<0||b<=a)throw std::runtime_error("invalid fact window");ranges.emplace_back(a,b);}
        auto& handle=*static_cast<Handle*>(value);handle.text=handle.store.project(ranges).json();*output=handle.text.data();*size=handle.text.size();return 0;
    }catch(const std::exception& e){fact_error=e.what();return 1;}catch(...){fact_error="native fact projection allocation failed";return 1;}
}
// Numeric columns are registered inside C++; Python never repacks parsed facts
// to reach the existing kernel. Returned contexts share its normal ownership ABI.
PERFSAGE_KERNEL int perfsage_facts_thread(void* value,std::int64_t tid,void** output,const char** labels,std::size_t* size){
    if(output)*output=nullptr;fact_error.clear();
    try{
        if(!value||!output||!labels||!size)throw std::runtime_error("invalid fact thread input");
        auto& h=*static_cast<Handle*>(value);const auto found=h.store.functions.find(tid);
        std::vector<std::int64_t> calls,states;std::vector<std::string> names;std::map<std::string,std::int64_t> groups;
        if(found!=h.store.functions.end())for(std::size_t i=0;i<found->second.size();++i){
            const auto& row=found->second[i];auto [p,inserted]=groups.emplace(row.name(),std::int64_t(names.size()));if(inserted)names.push_back(row.name());
            // Metadata marker names are excluded exactly as in the shared
            // marker predicate; async spans are never synchronous CPU work.
            const bool work=!perfsage::non_stack_marker(row.name(),row.asynchronous);
            const std::int64_t columns[]={row.start(),row.end(),std::int64_t(i+1),row.parent<0?0:row.parent+1,std::int64_t(i),p->second,work?1:0,1};
            calls.insert(calls.end(),std::begin(columns),std::end(columns));
        }
        const auto st=h.store.states.find(tid);if(st!=h.store.states.end())for(const auto& row:st->second){states.push_back(row.start());states.push_back(row.end());states.push_back(row.kind-1);}
        if(perfsage_trace_thread_register(calls.data(),calls.size()/8,states.data(),states.size()/3,output))throw std::runtime_error("native parsed thread registration rejected");
        perfsage::facts::Array labels_array;for(auto& name:names)labels_array.emplace_back(std::move(name));h.text=perfsage::facts::Value(std::move(labels_array)).json();
        *labels=h.text.data();*size=h.text.size();return 0;
    }catch(const std::exception& e){fact_error=e.what();return 1;}catch(...){fact_error="native thread registration allocation failed";return 1;}
}
PERFSAGE_KERNEL std::size_t perfsage_facts_thread_count(const void* value,std::int64_t tid){
    if(!value)return 0;const auto& functions=static_cast<const Handle*>(value)->store.functions;
    const auto found=functions.find(tid);return found==functions.end()?0:found->second.size();
}
PERFSAGE_KERNEL int perfsage_facts_state_source(void* value,void** output,const char** labels,std::size_t* size){
    if(output)*output=nullptr;fact_error.clear();
    try{
        if(!value||!output||!labels||!size)throw std::runtime_error("invalid parsed state source");
        auto& h=*static_cast<Handle*>(value);const auto& threads=h.store.states;
        std::vector<std::int64_t> tids,reuse(threads.size(),-1);std::vector<std::vector<std::int64_t>> columns;
        std::vector<const std::int64_t*> pointers;std::vector<std::size_t> lengths;perfsage::facts::Array names;
        for(const auto& thread:threads){tids.push_back(thread.first);names.emplace_back(std::to_string(thread.first));
            columns.emplace_back();auto& packed=columns.back();for(const auto& r:thread.second){packed.push_back(r.start());packed.push_back(r.end());packed.push_back(r.kind-1);}}
        for(const auto& c:columns){pointers.push_back(c.data());lengths.push_back(c.size()/3);}
        if(perfsage_state_source_update(nullptr,tids.data(),pointers.data(),lengths.data(),reuse.data(),tids.size(),output))throw std::runtime_error("parsed native state source rejected");
        h.text=perfsage::facts::Value(std::move(names)).json();*labels=h.text.data();*size=h.text.size();return 0;
    }catch(const std::exception& e){fact_error=e.what();return 1;}catch(...){fact_error="native state registration allocation failed";return 1;}
}
