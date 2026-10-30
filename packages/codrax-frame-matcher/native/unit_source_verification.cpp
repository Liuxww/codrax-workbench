#include "unit_source_verification.h"
#include "unit_json.h"
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
const Value& at(const Value& v,const char* key) {
    static const Value none;const auto* o=std::get_if<Object>(&v.data);
    if(!o)return none;const auto i=o->find(key);return i==o->end()?none:i->second;
}
void poll(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("optimization evidence cancelled");}
bool hex(const std::string& s){return s.size()==64&&s.find_first_not_of("0123456789abcdef")==std::string::npos;}
bool visible(const std::string& code,std::size_t end,bool shell,const ControlView& c) {
    // Not a language parser. Unsupported preprocessing/quoting must remain
    // unknown rather than approve an apparent statement in inactive text.
    if((shell&&code.find("<<")!=std::string::npos)||
       (!shell&&(code.find("R\"")!=std::string::npos||code.find("\"\"\"")!=std::string::npos)))return false;
    enum State {normal,line_comment,block_comment,single_quote,double_quote,backtick};
    State state=normal;bool escape=false;int conditional_depth=0;
    for(std::size_t n=0;n<end;++n) {
        if((n&16383u)==0)poll(c);const char x=code[n],next=n+1<code.size()?code[n+1]:0;
        if(!shell&&x=='\\') {
            auto continuation=n+1;
            while(continuation<code.size()&&(code[continuation]==' '||code[continuation]=='\t'))++continuation;
            if((continuation<code.size()&&(code[continuation]=='\n'||code[continuation]=='\r'))||next=='u'||next=='U')return false;
        }
        if(state==line_comment){if(x=='\n')state=normal;continue;}
        if(state==block_comment){if(x=='*'&&next=='/'){++n;state=normal;}continue;}
        if(escape){escape=false;continue;}
        if(x=='\\'&&state!=single_quote){escape=true;continue;}
        if(state==single_quote){if(x=='\'')state=normal;continue;}
        if(state==double_quote){if(x=='"')state=normal;continue;}
        if(state==backtick){if(x=='`')state=normal;continue;}
        if(!shell&&x=='#') {
            const auto previous=code.rfind('\n',n);
            const auto line_start=previous==std::string::npos?0:previous+1;
            const bool directive=code.find_first_not_of(" \t\r",line_start)==n;
            if(directive) {
                auto first=code.find_first_not_of(" \t",n+1);
                if(first!=std::string::npos&&first<end) {
                    const auto last=code.find_first_not_of("abcdefghijklmnopqrstuvwxyz",first);
                    const auto word=code.substr(first,last-first);
                    if(word=="if"||word=="ifdef"||word=="ifndef")++conditional_depth;
                    else if(word=="endif"&&conditional_depth>0)--conditional_depth;
                }
            }
        }
        if((shell&&x=='#')||(!shell&&x=='/'&&next=='/')){state=line_comment;continue;}
        if(!shell&&x=='/'&&next=='*'){state=block_comment;++n;continue;}
        if(x=='\'')state=single_quote;else if(x=='"')state=double_quote;else if(shell&&x=='`')state=backtick;
    }
    return state==normal&&!escape&&conditional_depth==0;
}
std::string trim(const std::string& s) {
    const auto a=s.find_first_not_of(" \t\r"),b=s.find_last_not_of(" \t\r");
    return a==std::string::npos?std::string():s.substr(a,b-a+1);
}
}
std::string SourceSnapshotVerifier::verify_block(const Value& site,const std::string& expected,
        bool shell,bool transformation,const ControlView& c) {
    poll(c);
    const auto lines=std::count(expected.begin(),expected.end(),'\n');
    if(expected.empty()||expected.size()>4096||lines>15)return "source_change_block_unsupported";
    const auto snapshot=at(site,"snapshot_path").text(),digest=at(site,"sha256").text();
    if(snapshot.empty()||snapshot.size()>4096||snapshot.find('\0')!=std::string::npos||!hex(digest))return "actual_change_location_missing";
    const auto key=stable_identity("optimization-source-snapshot",Array{snapshot,digest});
    auto it=snapshots_.find(key);
    if(it==snapshots_.end()) {
        std::filesystem::path path;
        try{path=std::filesystem::u8path(snapshot);}catch(const std::filesystem::filesystem_error&){return "code_snapshot_path_invalid";}
        std::error_code error;
        if(!std::filesystem::is_regular_file(path,error)||error)return "code_snapshot_unavailable_changed_or_oversized";
        const auto size=std::filesystem::file_size(path,error);
        if(error||size>1048576)return "code_snapshot_unavailable_changed_or_oversized";
        std::ifstream stream(path,std::ios::binary);std::string data;char buffer[16384];
        while(stream&&data.size()<=1048576){poll(c);stream.read(buffer,sizeof buffer);data.append(buffer,std::size_t(stream.gcount()));}
        Value saved;
        if(!stream.bad()&&stream.eof()&&data.size()<=1048576&&sha256_bytes(data)==digest) {
            if(data.find('\0')!=std::string::npos||!facts::valid_utf8(data))
                saved=Object{{"error","code_snapshot_not_utf8_source_text"}};
            else saved=std::move(data);
        }
        const auto* text=std::get_if<std::string>(&saved.data);const auto bytes=text?text->size():0;
        if(snapshot_bytes_+bytes>16777216||snapshots_.size()>=1024){snapshots_.clear();snapshot_bytes_=0;}
        snapshot_bytes_+=bytes;it=snapshots_.emplace(key,std::move(saved)).first;
    }
    if(it->second.null())return "code_snapshot_unavailable_changed_or_oversized";
    if(std::holds_alternative<Object>(it->second.data))return at(it->second,"error").text();
    const auto& code=std::get<std::string>(it->second.data);
    std::size_t begin=0;const I line=at(site,"line").integer();
    if(line<=0)return "actual_change_location_missing";
    for(I n=1;n<line;++n){poll(c);const auto next=code.find('\n',begin);if(next==std::string::npos)return "enablement_line_not_found";begin=next+1;}
    if(!visible(code,begin,shell,c))return "enablement_expression_not_reviewed";
    std::string block=trim(code.substr(begin,code.find('\n',begin)-begin));
    if(block.empty())return "enablement_expression_not_reviewed";
    for(std::ptrdiff_t n=0;n<lines;++n) {
        const auto next=code.find('\n',begin);if(next==std::string::npos)return "buffer_change_block_incomplete";begin=next+1;
        if(!visible(code,begin,shell,c))return "buffer_change_block_not_reviewed";
        const auto statement=trim(code.substr(begin,code.find('\n',begin)-begin));
        if(statement.empty())return "buffer_change_block_not_reviewed";
        block+='\n'+statement;
    }
    if(block!=expected)return transformation?"buffer_change_block_not_reviewed":"enablement_expression_not_reviewed";
    // A line-spliced last statement can match the text above but disappear in
    // the language translation phase. Check its bytes too, not only the prefix.
    const auto end=code.find('\n',begin);
    if(!visible(code,end==std::string::npos?code.size():end,shell,c))return "source_block_lexical_form_unsupported";
    return {};
}
}
