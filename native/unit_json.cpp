#include "unit_json.h"
#include "analysis_unit_contract.h"
#include "native_io_path.h"
#include "unit_tools.h"
#include <charconv>
#include <array>
#include <algorithm>
#include <cstring>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <set>
#include <stdexcept>

namespace perfsage::unit {
using facts::Value;
using I=std::int64_t;
namespace {
void receipt_poll(const ControlView* control) {
    const volatile std::uint32_t* flag=control?control->cancelled:nullptr;
    if(flag&&*flag)
        throw std::runtime_error("native receipt loading cancelled");
}
// Older C++17 standard libraries provide integer charconv only. Keep the
// shortest round-trip representation without relying on floating charconv.
[[maybe_unused]] std::string shortest_decimal(double number,long){
    for(int precision=1;precision<=std::numeric_limits<double>::max_digits10;++precision){
        std::ostringstream output;output.imbue(std::locale::classic());
        output<<std::setprecision(precision)<<number;
        const auto text=output.str();
        std::istringstream input(text);input.imbue(std::locale::classic());
        double restored=0;input>>restored;
        // Some num_get implementations set failbit for representable subnormals.
        // Overflow must still be rejected, including saturation to DBL_MAX.
        if((!input.fail()||std::fpclassify(restored)==FP_SUBNORMAL)&&restored==number)
            return text;
    }
    throw std::invalid_argument("identity number conversion failed");
}
#ifndef PERFSAGE_TEST_NO_FLOAT_CHARCONV
template<class Float>
auto shortest_decimal(Float number,int)->decltype(
        std::to_chars(static_cast<char*>(nullptr),static_cast<char*>(nullptr),number),std::string()){
    char buffer[128];const auto converted=std::to_chars(buffer,buffer+sizeof(buffer),number);
    if(converted.ec!=std::errc())throw std::invalid_argument("identity number conversion failed");
    const std::string text(buffer,converted.ptr);
    // The three-argument overload can choose an exact fixed integer rather
    // than the shortest significand (e.g. 99999999999999984). Canonical IDs
    // require the same significant digits as general-format/Python repr.
    return text.find_first_of(".eE")==std::string::npos?shortest_decimal(number,1L):text;
}
#endif
class Sha256 {
    std::array<std::uint32_t,8> state{{0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}};
    std::array<unsigned char,64> buffer{};
    std::size_t used=0;
    std::uint64_t length=0;
    static std::uint32_t rotate(std::uint32_t value,unsigned n){return (value>>n)|(value<<(32-n));}
    void block(const unsigned char* data){
        static constexpr std::uint32_t constants[]={
            0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
            0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
            0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
            0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
            0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
            0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
            0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
            0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
        std::array<std::uint32_t,64> words{};
        for(std::size_t i=0;i<16;++i)words[i]=(std::uint32_t(data[i*4])<<24)|(std::uint32_t(data[i*4+1])<<16)|(std::uint32_t(data[i*4+2])<<8)|data[i*4+3];
        for(std::size_t i=16;i<64;++i){const auto a=words[i-15],b=words[i-2];
            words[i]=words[i-16]+(rotate(a,7)^rotate(a,18)^(a>>3))+words[i-7]+(rotate(b,17)^rotate(b,19)^(b>>10));}
        auto a=state[0],b=state[1],c=state[2],d=state[3],e=state[4],f=state[5],g=state[6],h=state[7];
        for(std::size_t i=0;i<64;++i){
            const auto t1=h+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^((~e)&g))+constants[i]+words[i];
            const auto t2=(rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c));
            h=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;
        }
        state[0]+=a;state[1]+=b;state[2]+=c;state[3]+=d;state[4]+=e;state[5]+=f;state[6]+=g;state[7]+=h;
    }
public:
    void update(std::string_view data){
        if(data.size()>(std::numeric_limits<std::uint64_t>::max)()/8-length)throw std::invalid_argument("receipt too large for SHA256");
        length+=data.size();
        while(!data.empty()){
            const auto count=std::min(buffer.size()-used,data.size());std::memcpy(buffer.data()+used,data.data(),count);
            used+=count;data.remove_prefix(count);if(used==64){block(buffer.data());used=0;}
        }
    }
    std::string finish(){
        buffer[used++]=0x80;
        if(used>56){std::fill(buffer.begin()+used,buffer.end(),0);block(buffer.data());used=0;}
        std::fill(buffer.begin()+used,buffer.begin()+56,0);const auto bits=length*8;
        for(unsigned i=0;i<8;++i)buffer[63-i]=static_cast<unsigned char>(bits>>(i*8));block(buffer.data());
        static constexpr char hex[]="0123456789abcdef";std::string result;result.reserve(64);
        for(const auto word:state)for(int shift=28;shift>=0;shift-=4)result+=hex[(word>>shift)&15];return result;
    }
};
class Parser {
    std::string_view input;
    std::size_t position=0;
    const ControlView* control=nullptr;
    std::size_t next_poll=0;
    void poll() {
        if(control&&position>=next_poll) {
            receipt_poll(control);next_poll=position+4096;
        }
    }
    [[noreturn]] void fail() const {
        throw std::invalid_argument("invalid native unit JSON at byte "+std::to_string(position));
    }
    void whitespace(){while(position<input.size()&&(input[position]==' '||input[position]=='\n'||input[position]=='\r'||input[position]=='\t')){poll();++position;}}
    bool consume(char c){whitespace();if(position<input.size()&&input[position]==c){++position;return true;}return false;}
    void literal(std::string_view value){if(input.substr(position,value.size())!=value)fail();position+=value.size();}
    unsigned hex(){
        if(input.size()-position<4)fail();unsigned result=0;
        for(int i=0;i<4;++i){const auto c=input[position++];unsigned digit;
            if(c>='0'&&c<='9')digit=unsigned(c-'0');else if(c>='a'&&c<='f')digit=unsigned(c-'a'+10);
            else if(c>='A'&&c<='F')digit=unsigned(c-'A'+10);else {fail();}
            result=(result<<4)|digit;
        }return result;
    }
    void unicode(std::string& result){
        unsigned code=hex();
        if(code>=0xd800&&code<=0xdbff){
            if(input.substr(position,2)!="\\u")fail();position+=2;const auto low=hex();
            if(low<0xdc00||low>0xdfff)fail();code=0x10000+((code-0xd800)<<10)+(low-0xdc00);
        }else if(code>=0xdc00&&code<=0xdfff)fail();
        if(code<0x80)result+=char(code);
        else if(code<0x800){result+=char(0xc0|(code>>6));result+=char(0x80|(code&63));}
        else if(code<0x10000){result+=char(0xe0|(code>>12));result+=char(0x80|((code>>6)&63));result+=char(0x80|(code&63));}
        else {result+=char(0xf0|(code>>18));result+=char(0x80|((code>>12)&63));result+=char(0x80|((code>>6)&63));result+=char(0x80|(code&63));}
    }
    std::string string(){
        if(!consume('"'))fail();std::string result;
        while(position<input.size()){
            poll();
            const auto c=input[position++];if(c=='"')return result;
            if(static_cast<unsigned char>(c)<32)fail();
            if(c!='\\'){result+=c;continue;}
            if(position==input.size())fail();
            switch(input[position++]){
                case '"':result+='"';break;case '\\':result+='\\';break;case '/':result+='/';break;
                case 'b':result+='\b';break;case 'f':result+='\f';break;case 'n':result+='\n';break;
                case 'r':result+='\r';break;case 't':result+='\t';break;case 'u':unicode(result);break;
                default:fail();
            }
        }fail();
    }
    Value number(bool identity){
        const auto first=position;if(input[position]=='-')++position;
        if(position==input.size())fail();
        if(input[position]=='0')++position;
        else {if(input[position]<'1'||input[position]>'9')fail();while(position<input.size()&&input[position]>='0'&&input[position]<='9'){poll();++position;}}
        bool floating=false;
        if(position<input.size()&&input[position]=='.'){
            floating=true;++position;const auto begin=position;
            while(position<input.size()&&input[position]>='0'&&input[position]<='9'){poll();++position;}
            if(begin==position)fail();
        }
        if(position<input.size()&&(input[position]=='e'||input[position]=='E')){
            floating=true;++position;
            if(position<input.size()&&(input[position]=='+'||input[position]=='-'))++position;
            const auto begin=position;while(position<input.size()&&input[position]>='0'&&input[position]<='9'){poll();++position;}
            if(begin==position)fail();
        }
        const auto value=input.substr(first,position-first);
        if(!floating){I integer=0;const auto parsed=std::from_chars(value.data(),value.data()+value.size(),integer);
            if(parsed.ec==std::errc::result_out_of_range&&identity)return facts::IdentityInteger{std::string(value)};
            if(parsed.ec!=std::errc()||parsed.ptr!=value.data()+value.size())throw std::invalid_argument("native unit JSON integer exceeds int64");return integer;}
        std::istringstream stream{std::string(value)};stream.imbue(std::locale::classic());double result=0;stream>>result;
        if(!stream||!std::isfinite(result))fail();return result;
    }
    Value value(std::size_t depth,bool identity=false){
        poll();
        if(depth>256)throw std::invalid_argument("native unit JSON nesting exceeds boundary limit");
        whitespace();if(position==input.size())fail();
        switch(input[position]){
            case '{':{
                ++position;facts::Object object;if(consume('}'))return object;
                do {auto key=string();if(!consume(':'))fail();
                    auto item=value(depth+1,identity||key=="file_identity"||key=="local_copy_identity");
                    if(!object.emplace(std::move(key),std::move(item)).second)throw std::invalid_argument("duplicate native unit JSON key");
                }while(consume(','));if(!consume('}'))fail();return object;
            }
            case '[':{++position;facts::Array array;if(consume(']'))return array;
                do {array.push_back(value(depth+1,identity));}while(consume(','));if(!consume(']'))fail();return array;}
            case '"':return string();case 't':literal("true");return true;case 'f':literal("false");return false;
            case 'n':literal("null");return {};
            default:if(input[position]=='-'||(input[position]>='0'&&input[position]<='9'))return number(identity);fail();
        }
    }
public:
    explicit Parser(std::string_view text,const ControlView* view=nullptr):input(text),control(view){}
    Value parse(){auto result=value(0);whitespace();if(position!=input.size())fail();return result;}
};
}
facts::Value parse_json(std::string_view input){
    if(!facts::valid_utf8(std::string(input)))throw std::invalid_argument("native unit JSON must be UTF-8");
    return Parser(input).parse();
}
facts::Value parse_verified_json(std::string_view input,const ControlView& control){
    return Parser(input,&control).parse();
}
std::string stable_identity(std::string_view prefix,const facts::Value& value){
    // Keep Python json.dumps(..., ensure_ascii=False, sort_keys=True,
    // separators=(',', ':')) string escaping, including control characters.
    const auto quote=[](std::string& out,const std::string& input){
        static constexpr char digits[]="0123456789abcdef";
        out+='"';
        for(const unsigned char c:input){
            switch(c){
                case '"':out+="\\\"";break;case '\\':out+="\\\\";break;
                case '\b':out+="\\b";break;case '\f':out+="\\f";break;
                case '\n':out+="\\n";break;case '\r':out+="\\r";break;
                case '\t':out+="\\t";break;
                default:
                    if(c<32){out+="\\u00";out+=digits[c>>4];out+=digits[c&15];}
                    else out+=char(c);
            }
        }
        out+='"';
    };
    std::string canonical;
    const auto encode=[&](const auto& self,const Value& current,std::size_t depth)->void{
        if(depth>256)throw std::invalid_argument("identity nesting exceeds boundary limit");
        if(const auto* number=std::get_if<double>(&current.data)){
            if(!std::isfinite(*number))throw std::invalid_argument("non-finite identity measurement");
            if(*number==0){canonical+=std::signbit(*number)?"-0.0":"0.0";return;}
            std::string representation=shortest_decimal(*number,0);const bool negative=representation.front()=='-';
            if(negative)representation.erase(0,1);
            const auto exponent_at=representation.find_first_of("eE");int exponent=0;
            if(exponent_at!=std::string::npos){exponent=std::stoi(representation.substr(exponent_at+1));representation.resize(exponent_at);}
            auto dot=representation.find('.');if(dot==std::string::npos)dot=representation.size();
            int decimal=int(dot)+exponent;
            representation.erase(std::remove(representation.begin(),representation.end(),'.'),representation.end());
            while(representation.size()>1&&representation.front()=='0'){representation.erase(0,1);--decimal;}
            while(representation.size()>1&&representation.back()=='0')representation.pop_back();
            if(negative)canonical+='-';
            if(decimal>-4&&decimal<=16){
                if(decimal<=0)canonical+="0."+std::string(std::size_t(-decimal),'0')+representation;
                else if(std::size_t(decimal)>=representation.size())canonical+=representation+std::string(std::size_t(decimal)-representation.size(),'0')+".0";
                else canonical+=representation.substr(0,std::size_t(decimal))+"."+representation.substr(std::size_t(decimal));
            }else{
                canonical+=representation.front();if(representation.size()>1)canonical+="."+representation.substr(1);
                const int power=decimal-1;canonical+=power<0?"e-":"e+";
                auto digits=std::to_string(std::abs(power));if(digits.size()<2)canonical+='0';canonical+=digits;
            }
            return;
        }
        if(const auto* text=std::get_if<std::string>(&current.data)){quote(canonical,*text);return;}
        if(const auto* rows=std::get_if<facts::Array>(&current.data)){
            canonical+='[';bool first=true;
            for(const auto& row:*rows){if(!first)canonical+=',';first=false;self(self,row,depth+1);}
            canonical+=']';return;
        }
        if(const auto* fields=std::get_if<facts::Object>(&current.data)){
            canonical+='{';bool first=true;
            for(const auto& row:*fields){
                if(!first)canonical+=',';first=false;quote(canonical,row.first);canonical+=':';
                self(self,row.second,depth+1);
            }
            canonical+='}';return;
        }
        canonical+=current.json();
    };
    encode(encode,value,0);
    Sha256 sha;sha.update(canonical);
    return std::string(prefix)+"-"+sha.finish().substr(0,16);
}
std::string sha256_bytes(std::string_view bytes){
    Sha256 sha;sha.update(bytes);return sha.finish();
}
std::string stable_integer_identity(std::string_view prefix,const facts::Value& value){
    std::vector<const Value*> pending{&value};
    while(!pending.empty()){
        const auto* current=pending.back();pending.pop_back();
        if(std::holds_alternative<double>(current->data))throw std::invalid_argument("floating measurement requires explicit identity normalization");
        if(const auto* rows=std::get_if<facts::Array>(&current->data))for(const auto& row:*rows)pending.push_back(&row);
        if(const auto* fields=std::get_if<facts::Object>(&current->data))for(const auto& row:*fields)pending.push_back(&row.second);
    }
    return stable_identity(prefix,value);
}
facts::Value compact_checkpoint_subtrees(facts::Value& value,const ControlView& control,const facts::Array& prefix) {
    facts::Array aliases,path=prefix;std::size_t visits=0;
    const auto equal_large=[&](const Value& left,const Value& right) {
        if(!std::holds_alternative<facts::Array>(left.data)&&!std::holds_alternative<facts::Object>(left.data))return false;
        try {if(facts::bounded_result_json(left,control.cancelled,512).size()<512)return false;}
        catch(const facts::ResultTooLarge&){}
        return external_tools::same_transport_value(left,right,control.cancelled,visits);
    };
    const auto alias=[&](facts::Array target,facts::Array source) {
        auto target_path=path,source_path=path;
        target_path.insert(target_path.end(),target.begin(),target.end());
        source_path.insert(source_path.end(),source.begin(),source.end());
        aliases.emplace_back(facts::Array{std::move(target_path),std::move(source_path)});
    };
    const auto walk=[&](const auto& self,Value& node)->void {
        receipt_poll(&control);
        if(auto* fields=std::get_if<facts::Object>(&node.data)) {
            const auto result=fields->find("result");
            if(path.size()>=3&&fields->count("scope_identity")&&result!=fields->end())if(auto* mirror=std::get_if<facts::Object>(&result->second.data))
                for(auto it=mirror->begin();it!=mirror->end();) {
                    const auto source=fields->find(it->first);
                    if(source!=fields->end()&&source!=result&&equal_large(it->second,source->second)) {
                        alias({"result",it->first},{it->first});it=mirror->erase(it);
                    }else ++it;
                }
            const auto sleep=fields->find("sleep_investigation"),wait=fields->find("wait_chain");
            if(path.size()>=3&&sleep!=fields->end()&&wait!=fields->end()&&equal_large(wait->second,sleep->second)) {
                alias({"wait_chain"},{"sleep_investigation"});fields->erase(wait);
            }
            for(auto& field:*fields) {
                if(path.empty()&&field.first=="checkpoint_codec")continue;
                path.emplace_back(field.first);self(self,field.second);path.pop_back();
            }
        }else if(auto* rows=std::get_if<facts::Array>(&node.data))for(std::size_t i=0;i<rows->size();++i) {
            path.emplace_back(I(i));self(self,(*rows)[i]);path.pop_back();
        }
    };
    walk(walk,value);return aliases;
}
void restore_checkpoint_subtrees(Value& value,const Value& encoded,const ControlView& control,
        const facts::Array& prefix,bool selected) {
    const auto* aliases=std::get_if<facts::Array>(&encoded.data);
    if(!aliases)throw std::invalid_argument("native checkpoint shared-field subtree table is invalid");
    std::set<std::string> seen;
    const auto path_of=[&](const Value& raw)->const facts::Array& {
        const auto* path=std::get_if<facts::Array>(&raw.data);
        if(!path||path->empty())throw std::invalid_argument("native checkpoint shared-field subtree path is invalid");
        for(const auto& step:*path)if(!std::holds_alternative<std::string>(step.data)&&
                (!std::holds_alternative<I>(step.data)||step.integer()<0))
            throw std::invalid_argument("native checkpoint shared-field subtree path is invalid");
        return *path;
    };
    for(auto it=aliases->rbegin();it!=aliases->rend();++it) {
        receipt_poll(&control);const auto* pair=std::get_if<facts::Array>(&it->data);
        if(!pair||pair->size()!=2)throw std::invalid_argument("native checkpoint shared-field subtree reference is invalid");
        const auto& target=path_of((*pair)[0]);const auto& source=path_of((*pair)[1]);
        const auto same_step=[](const Value& a,const Value& b) {
            return a.data.index()==b.data.index()&&(std::holds_alternative<std::string>(a.data)?a.text()==b.text():a.integer()==b.integer());
        };
        bool local=source.size()>=4&&(target.size()==source.size()||target.size()==source.size()+1);
        for(std::size_t i=0;local&&i+1<source.size();++i)local=same_step(target[i],source[i]);
        local=local&&(target.size()==source.size()?
            target.back().text()=="wait_chain"&&source.back().text()=="sleep_investigation":
            target[source.size()-1].text()=="result"&&source.back().text()!="result"&&same_step(target.back(),source.back()));
        if(!local)throw std::invalid_argument("native checkpoint shared-field subtree reference is not local");
        if(!seen.insert((*pair)[0].json()).second)throw std::invalid_argument("native checkpoint shared-field subtree target is duplicated");
        const auto matches=[&](const facts::Array& path) {
            if(path.size()<=prefix.size())return false;
            for(std::size_t i=0;i<prefix.size();++i)if(!same_step(path[i],prefix[i]))return false;
            return true;
        };
        if(!matches(target)||!matches(source)) {
            if(selected)continue;
            throw std::invalid_argument("native checkpoint shared-field subtree prefix is invalid");
        }
        const auto resolve=[&](const facts::Array& path,bool parent)->Value* {
            Value* node=&value;
            for(std::size_t i=prefix.size();i<path.size()-(parent?1:0);++i) {
                if(const auto* key=std::get_if<std::string>(&path[i].data)) {
                    auto* fields=std::get_if<facts::Object>(&node->data);
                    if(!fields||!fields->count(*key)) {
                        if(selected&&i==prefix.size())return nullptr;
                        throw std::invalid_argument("native checkpoint shared-field subtree source is missing");
                    }
                    node=&fields->at(*key);
                }else {
                    auto* rows=std::get_if<facts::Array>(&node->data);const auto offset=path[i].integer();
                    if(!rows||std::size_t(offset)>=rows->size())throw std::invalid_argument("native checkpoint shared-field subtree index is invalid");
                    node=&(*rows)[std::size_t(offset)];
                }
            }
            return node;
        };
        auto* parent=resolve(target,true);auto* original=resolve(source,false);
        if(!parent||!original)continue;
        auto* fields=std::get_if<facts::Object>(&parent->data);const auto* key=std::get_if<std::string>(&target.back().data);
        if(!fields||!key||fields->count(*key)||
                (!std::holds_alternative<facts::Object>(original->data)&&!std::holds_alternative<facts::Array>(original->data)))
            throw std::invalid_argument("native checkpoint shared-field subtree target is invalid");
        fields->emplace(*key,*original);
    }
}

namespace {
facts::Value restore_checkpoint(facts::Value value,const ControlView* control){
    auto* fields=std::get_if<facts::Object>(&value.data);
    if(!fields)return value;
    const auto codec=fields->find("checkpoint_codec");
    if(codec==fields->end())return value;
    const auto* table=std::get_if<facts::Object>(&codec->second.data);
    const auto* keys=std::get_if<facts::Array>(&codec->second.at("receipt_payload_from_analysis").data);
    auto analysis=fields->find("analysis"),receipt=fields->find("receipt");
    auto* business=analysis==fields->end()?nullptr:std::get_if<facts::Object>(&analysis->second.data);
    auto* receipt_fields=receipt==fields->end()?nullptr:std::get_if<facts::Object>(&receipt->second.data);
    auto* payload=receipt_fields&&receipt_fields->count("payload")?
        std::get_if<facts::Object>(&receipt_fields->at("payload").data):nullptr;
    const auto schema=codec->second.at("schema").text();
    const bool nested=schema=="native-checkpoint-shared-fields/3";
    const bool budget_shared=schema=="native-checkpoint-shared-fields/2"||
        (nested&&table&&table->count("continuation_budget_from_receipt"));
    if(!table||table->size()!=(2u+(budget_shared?1u:0u)+(nested?1u:0u))||
            (schema!="native-checkpoint-shared-fields/1"&&!budget_shared&&!nested)||
            value.at("schema").text()!="native-analysis-unit-result/1"||!keys||
            (keys->empty()&&!budget_shared&&!nested)||!business||!payload)
        throw std::invalid_argument("native checkpoint shared-field codec is invalid");
    facts::Object* continuation=nullptr;
    const facts::Value* budget=nullptr;
    if(budget_shared) {
        const auto flag=table->find("continuation_budget_from_receipt");
        const auto* enabled=flag==table->end()?nullptr:std::get_if<bool>(&flag->second.data);
        const auto next=fields->find("continuation");
        continuation=next==fields->end()?nullptr:std::get_if<facts::Object>(&next->second.data);
        const auto source=receipt_fields->find("budget_receipt");
        budget=source==receipt_fields->end()?nullptr:&source->second;
        if(!enabled||!*enabled||!continuation||continuation->count("budget_receipt")||!budget||
                (!std::holds_alternative<facts::Object>(budget->data)&&!std::holds_alternative<facts::Array>(budget->data)))
            throw std::invalid_argument("native checkpoint shared-field budget reference is invalid");
    }
    if(nested) {
        const auto* aliases=std::get_if<facts::Array>(&codec->second.at("nested_fields").data);
        if(!aliases||aliases->empty())throw std::invalid_argument("native checkpoint shared-field subtree table is invalid");
        restore_checkpoint_subtrees(value,codec->second.at("nested_fields"),control?*control:ControlView{});
    }
    std::set<std::string> seen;
    for(const auto& key:*keys){
        receipt_poll(control);
        const auto* name=std::get_if<std::string>(&key.data);
        if(!name||name->empty()||!seen.insert(*name).second||payload->count(*name)||!business->count(*name))
            throw std::invalid_argument("native checkpoint shared-field reference is invalid");
        const auto& source=business->at(*name);
        if(!std::holds_alternative<facts::Object>(source.data)&&!std::holds_alternative<facts::Array>(source.data))
            throw std::invalid_argument("native checkpoint shared-field reference is invalid");
        payload->emplace(*name,source);
    }
    if(budget_shared) {
        receipt_poll(control);
        continuation->emplace("budget_receipt",*budget);
    }
    fields->erase(codec);
    receipt_poll(control);
    return value;
}
facts::Value read_receipt(const facts::Value& reference,const ControlView* control,
        const std::function<void(std::string_view)>& snapshot={}){
    receipt_poll(control);
    if(!std::holds_alternative<facts::Object>(reference.data))throw std::invalid_argument("invalid receipt reference");
    const auto path=reference.at("path").text(),digest=reference.at("sha256").text();
    const auto* bytes=std::get_if<I>(&reference.at("bytes").data);
    if(path.empty()||path.find('\0')!=std::string::npos||digest.size()!=64||!bytes||*bytes<0||
            std::uint64_t(*bytes)>std::uint64_t((std::numeric_limits<std::streamsize>::max)())||
            std::uint64_t(*bytes)>std::uint64_t(std::string().max_size()))throw std::invalid_argument("invalid receipt reference identity");
    std::ifstream stream(perfsage::native_io_path(path),std::ios::binary);
    if(!stream)throw std::invalid_argument("native receipt unavailable");
    std::string raw(std::size_t(*bytes),'\0');
    if(control) {
        for(std::size_t offset=0;offset<raw.size();) {
            receipt_poll(control);
            const auto count=std::min<std::size_t>(65536,raw.size()-offset);
            stream.read(raw.data()+offset,std::streamsize(count));
            if(!stream)break;
            offset+=count;
        }
    } else if(*bytes)stream.read(raw.data(),std::streamsize(*bytes));
    if(!stream||stream.peek()!=std::char_traits<char>::eof())throw std::invalid_argument("native receipt size changed");
    Sha256 sha;
    if(control)for(std::size_t offset=0;offset<raw.size();offset+=std::min<std::size_t>(65536,raw.size()-offset)) {
        receipt_poll(control);sha.update(std::string_view(raw).substr(offset,std::min<std::size_t>(65536,raw.size()-offset)));
    } else sha.update(raw);
    if(sha.finish()!=digest)throw std::invalid_argument("native receipt integrity check failed");
    if(!control)return restore_checkpoint(parse_json(raw),nullptr);
    // Validate complete UTF-8 before JSON, keeping the old error priority.
    // Chunks end at code-point boundaries; no second whole-file copy per reader.
    for(std::size_t begin=0;begin<raw.size();) {
        receipt_poll(control);
        auto end=std::min(raw.size(),begin+65536);
        if(end<raw.size())while(end>begin&&(static_cast<unsigned char>(raw[end])&0xc0)==0x80)--end;
        if(end==begin||!facts::valid_utf8(raw.substr(begin,end-begin)))
            throw std::invalid_argument("native unit JSON must be UTF-8");
        begin=end;
    }
    auto result=restore_checkpoint(Parser(raw,control).parse(),control);
    if(snapshot)snapshot(raw);
    return result;
}
}
facts::Value read_verified_receipt(const facts::Value& reference){
    return read_receipt(reference,nullptr);
}
facts::Value read_verified_receipt(const facts::Value& reference,const ControlView& control){
    return read_receipt(reference,&control);
}
facts::Value read_verified_receipt(const facts::Value& reference,const ControlView& control,
        const std::function<void(std::string_view)>& snapshot){
    return read_receipt(reference,&control,snapshot);
}
facts::Value parse_verified_checkpoint(std::string_view input,const ControlView& control){
    return restore_checkpoint(Parser(input,&control).parse(),&control);
}
Value copy_without_unit_render_metadata(const Value& input) {
    if(const auto* fields=std::get_if<facts::Object>(&input.data)) {
        facts::Object out;
        for(const auto& field:*fields) {
            if(field.first=="render_ui_rt_evidence"||field.first=="render_wait_chain"||
               field.first=="root_cause_categories"||field.first=="application_resource_lenses"||
               field.first=="analysis_depth_summary"||field.first=="work_evidence_summary")continue;
            out.emplace(field.first,copy_without_unit_render_metadata(field.second));
        }
        return out;
    }
    if(const auto* rows=std::get_if<facts::Array>(&input.data)) {
        facts::Array out;out.reserve(rows->size());
        for(const auto& row:*rows)out.push_back(copy_without_unit_render_metadata(row));
        return out;
    }
    return input;
}

}
