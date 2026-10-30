#include "unit_reduction_inputs.h"
#include "unit_json.h"
#include "native_io_path.h"
#include "native_result_transport.h"
#include "unit_value_compare.h"
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <limits>
#include <map>
#include <mutex>
#include <random>
#include <set>
#include <stdexcept>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <share.h>
#include <sys/stat.h>
#else
#include <fcntl.h>
#include <unistd.h>
#endif

namespace perfsage::unit {
namespace {
void check(const ControlView& control){
    const volatile std::uint32_t* flag=control.cancelled;
    if(flag&&*flag)throw std::runtime_error("native receipt loading cancelled");
}
struct Span {std::uint64_t offset=0;std::size_t size=0;};
using Fields=std::map<std::string,Span>;

// Structural indexing only, AFTER the authoritative JSON parser accepted the
// same bytes. It neither interprets evidence nor accepts a new JSON dialect.
class Indexer {
    std::string_view raw_;const ControlView& control_;std::size_t next_poll_=0;
    void poll(std::size_t at){if(at>=next_poll_){check(control_);next_poll_=at+65536;}}
    void space(std::size_t& at){while(at<raw_.size()&&std::string_view(" \r\n\t").find(raw_[at])!=std::string_view::npos){poll(at);++at;}}
    std::size_t quoted(std::size_t at){
        ++at;
        while(at<raw_.size()) {poll(at);const auto c=raw_[at++];if(c=='"')return at;if(c=='\\')++at;}
        throw std::logic_error("verified snapshot string index failed");
    }
    std::size_t value(std::size_t at){
        const char first=raw_.at(at);
        if(first=='"')return quoted(at);
        if(first=='{'||first=='['){
            std::size_t depth=1;++at;
            while(at<raw_.size()) {
                poll(at);const char c=raw_[at];
                if(c=='"'){at=quoted(at);continue;}
                ++at;if(c=='{'||c=='[')++depth;
                else if((c=='}'||c==']')&&!--depth)return at;
            }
        } else {
            while(at<raw_.size()&&std::string_view(",]} \r\n\t").find(raw_[at])==std::string_view::npos){poll(at);++at;}
            return at;
        }
        throw std::logic_error("verified snapshot value index failed");
    }
public:
    Indexer(std::string_view raw,const ControlView& control):raw_(raw),control_(control){}
    Fields object(std::size_t at){
        next_poll_=0;check(control_);
        space(at);if(at>=raw_.size()||raw_[at]!='{')return {};
        Fields fields;++at;space(at);
        if(raw_[at]=='}')return fields;
        for(;;){
            const auto key_begin=at;const auto key_end=quoted(at);
            auto key=parse_verified_json(raw_.substr(key_begin,key_end-key_begin),control_).text();
            at=key_end;space(at);++at;space(at);
            const auto begin=at;at=value(at);fields.emplace(std::move(key),Span{begin,at-begin});
            space(at);if(raw_[at++]=='}')break;space(at);
        }
        return fields;
    }
};

std::FILE* temporary_file(const std::filesystem::path& workspace){
#ifdef _WIN32
    // CRT tmpfile may target a drive root. Use the user's temporary directory,
    // exclusive creation, no inheritance and OS deletion even after a crash.
    const auto root=workspace.empty()?std::filesystem::temp_directory_path():workspace;std::random_device random;
    for(unsigned attempt=0;attempt<32;++attempt){
        const auto path=root/(L"perfsage-reduce-"+std::to_wstring(random())+L"-"+std::to_wstring(random())+L".tmp");
        int fd=-1;
        if(_wsopen_s(&fd,path.c_str(),_O_RDWR|_O_CREAT|_O_EXCL|_O_BINARY|_O_TEMPORARY|_O_NOINHERIT,
                _SH_DENYRW,_S_IREAD|_S_IWRITE)!=0)continue;
        auto* file=_fdopen(fd,"w+b");if(file)return file;
        _close(fd);throw std::runtime_error("native reduction snapshot stream unavailable");
    }
#else
    std::FILE* file=nullptr;
    if(workspace.empty())file=std::tmpfile();
    else {
        const auto name=(workspace/".perfsage-reduce-XXXXXX").u8string();
        std::vector<char> writable(name.begin(),name.end());writable.push_back('\0');
        const auto fd=::mkstemp(writable.data());
        if(fd<0)throw std::runtime_error("native reduction workspace storage unavailable");
        if(::unlink(writable.data())!=0){::close(fd);throw std::runtime_error("native reduction snapshot unlink failed");}
        file=::fdopen(fd,"w+b");if(!file)::close(fd);
    }
    if(file) {
        if(::fcntl(::fileno(file),F_SETFD,FD_CLOEXEC)==0)return file;
        std::fclose(file);
    }
#endif
    throw std::runtime_error("native reduction snapshot storage unavailable");
}
std::uint64_t tell(std::FILE* file){
#ifdef _WIN32
    const auto at=_ftelli64(file);
#else
    const auto at=ftello(file);
#endif
    if(at<0)throw std::runtime_error("native reduction snapshot position failed");
    return std::uint64_t(at);
}
void seek(std::FILE* file,std::uint64_t offset){
    if(offset>std::uint64_t((std::numeric_limits<std::int64_t>::max)()))throw std::runtime_error("native reduction snapshot offset overflow");
#ifdef _WIN32
    const auto status=_fseeki64(file,std::int64_t(offset),SEEK_SET);
#else
    const auto status=fseeko(file,static_cast<off_t>(offset),SEEK_SET);
#endif
    if(status)throw std::runtime_error("native reduction snapshot seek failed");
}
}
struct ReductionRowMap::Impl {
    struct Index {bool object=false;Fields fields;};
    struct Row {Span span;Value memory;mutable std::map<std::vector<std::string>,Index> indices;};
    ControlView control;std::filesystem::path workspace;bool spill;
    mutable std::FILE* file=nullptr;
    std::uint64_t end=0;
    std::map<std::string,Row> rows;
    mutable std::vector<const std::pair<const std::string,Row>*> order;
    Impl(const ControlView& view,std::string_view directory,bool disk):control(view),spill(disk){
        if(!directory.empty()) {
            if(directory.find('\0')!=std::string_view::npos||!std::filesystem::u8path(directory).is_absolute())
                throw std::invalid_argument("invalid native reduction row workspace");
            workspace=perfsage::native_io_path(std::string(directory));
        }
    }
    ~Impl(){if(file)std::fclose(file);}
    std::string bytes(const Span& span)const {
        check(control);seek(file,span.offset);std::string raw(span.size,'\0');
        for(std::size_t at=0;at<raw.size();) {
            check(control);const auto n=std::min<std::size_t>(65536,raw.size()-at);
            if(std::fread(raw.data()+at,1,n,file)!=n)throw std::runtime_error("native reduction row read failed");
            at+=n;
        }
        return raw;
    }
    Value read(const Row& row)const {
        check(control);if(!spill)return row.memory;
        return parse_verified_json(bytes(row.span),control);
    }
    const Index& index(const Row& row,const std::vector<std::string>& path,const Span& span)const{
        const auto found=row.indices.find(path);if(found!=row.indices.end())return found->second;
        const auto raw=bytes(span);Index result;
        result.object=!raw.empty()&&raw.front()=='{';
        if(result.object){
            result.fields=Indexer(raw,control).object(0);
            for(auto& field:result.fields)field.second.offset+=span.offset;
        }
        return row.indices.emplace(path,std::move(result)).first->second;
    }
    Value decode_field(const Span& span,const std::vector<std::string>& path)const{
        // The authoritative parser recognizes exact identity integers from
        // their enclosing file_identity path. Keep that context even when
        // selecting one leaf; parsing a bare uint64 token would change it.
        auto raw=bytes(span);
        for(auto at=path.rbegin();at!=path.rend();++at)raw="{"+Value(*at).json()+":"+raw+"}";
        auto value=parse_verified_json(raw,control);const Value* selected=&value;
        for(const auto& name:path)selected=&selected->at(name);
        return *selected;
    }
    Value read_fields(const Row& row,const FindingFields& paths)const{
        check(control);
        if(paths.empty())return read(row);
        if(!spill)return select_finding_fields(row.memory,paths);
        Value selected=facts::Object{};
        for(const auto& path:paths){
            if(path.empty())throw std::invalid_argument("empty finding field path");
            Span span=row.span;std::vector<std::string> prefix;Value* target=&selected;
            for(std::size_t i=0;i<path.size();++i){
                const auto& current=index(row,prefix,span);
                if(!current.object)break;
                const auto found=current.fields.find(path[i]);if(found==current.fields.end())break;
                span=found->second;prefix.push_back(path[i]);
                if(i+1==path.size()){
                    (*target)[path[i]]=decode_field(span,prefix);break;
                }
                if(!index(row,prefix,span).object){
                    (*target)[path[i]]=decode_field(span,prefix);break;
                }
                auto& next=(*target)[path[i]];
                if(!std::holds_alternative<facts::Object>(next.data))next=facts::Object{};
                target=&next;
            }
        }
        return selected;
    }
};
ReductionRowMap::ReductionRowMap(const ControlView& control,std::string_view workspace,bool spill):
    impl_(std::make_unique<Impl>(control,workspace,spill)){}
ReductionRowMap::~ReductionRowMap()=default;
std::optional<Value> ReductionRowMap::get(const std::string& key)const {
    const auto found=impl_->rows.find(key);
    if(found==impl_->rows.end())return {};
    return impl_->read(found->second);
}
std::optional<Value> ReductionRowMap::get_fields(const std::string& key,const FindingFields& fields)const {
    const auto found=impl_->rows.find(key);if(found==impl_->rows.end())return {};
    return impl_->read_fields(found->second,fields);
}
void ReductionRowMap::put(const std::string& key,const Value& value){
    auto& state=*impl_;check(state.control);Impl::Row row;
    if(state.spill) {
        if(!state.file)state.file=temporary_file(state.workspace);
        // Reads reposition this same stream. Use its explicit 64-bit append
        // offset, never Windows' signed-32-bit fseek or a whole-row JSON copy.
        seek(state.file,state.end);
        const auto bytes=facts::stream_result_json(value,[&](const char* data,std::size_t size){
            if(std::fwrite(data,1,size,state.file)!=size)throw std::runtime_error("native reduction row write failed");
        },state.control.cancelled,facts::result_stream_limit-state.end);
        row.span={state.end,bytes};state.end+=bytes;
    } else row.memory=value;
    state.rows[key]=std::move(row);state.order.clear();
}
void ReductionRowMap::clear(){impl_->order.clear();impl_->rows.clear();impl_->end=0;if(impl_->file){std::fclose(impl_->file);impl_->file=nullptr;}}
ReductionRowMap::Iterator ReductionRowMap::begin()const {
    auto& state=*impl_;state.order.clear();state.order.reserve(state.rows.size());
    for(const auto& row:state.rows)state.order.push_back(&row);
    return {this,0,{}};
}
ReductionRowMap::Iterator ReductionRowMap::end()const{return {this,impl_->rows.size(),{}};}
const std::pair<std::string,Value>& ReductionRowMap::Iterator::operator*()const {
    if(!current) {
        const auto& row=*source->impl_->order.at(position);
        current.emplace(row.first,source->impl_->read(row.second));
    }
    return *current;
}

struct ReductionFindings::Impl {
    ControlView control;std::string workspace;
    std::unique_ptr<ReductionRowMap> rows,updates;std::size_t count=0;
    std::map<std::size_t,std::vector<std::size_t>> hashes;
    // The original input verification owns workspace validation and its error
    // priority. Do not introduce an earlier row-workspace error at the boundary.
    Impl(const ControlView& view,std::string_view directory):control(view),workspace(directory){}
};
ReductionFindings::ReductionFindings(const ControlView& control,std::string_view workspace):
    impl_(std::make_unique<Impl>(control,workspace)){}
ReductionFindings::~ReductionFindings()=default;
std::size_t ReductionFindings::size()const{return impl_->count;}
std::shared_ptr<const Value> ReductionFindings::read(std::size_t at)const{
    if(at>=size())throw std::out_of_range("finding row outside reduction population");
    auto value=impl_->rows->get(std::to_string(at));
    if(!value)throw std::logic_error("committed finding row unavailable");
    if(auto patch=impl_->updates?impl_->updates->get(std::to_string(at)):std::optional<Value>{}) {
        auto& fields=std::get<facts::Object>(value->data);
        for(const auto& name:patch->at("erase").items())fields.erase(name.text());
        for(const auto& field:std::get<facts::Object>(patch->at("set").data))fields[field.first]=field.second;
    }
    return std::make_shared<const Value>(std::move(*value));
}
std::shared_ptr<const Value> ReductionFindings::read_fields(std::size_t at,const FindingFields& paths)const{
    if(paths.empty())return read(at);
    if(at>=size())throw std::out_of_range("finding row outside reduction population");
    const auto key=std::to_string(at);auto value=impl_->rows->get_fields(key,paths);
    if(!value)throw std::logic_error("committed finding row unavailable");
    FindingFields patch_paths{{"erase"},{"keys"}};
    for(const auto& path:paths){auto selected=path;selected.insert(selected.begin(),"set");patch_paths.push_back(std::move(selected));}
    if(auto patch=impl_->updates?impl_->updates->get_fields(key,patch_paths):std::optional<Value>{}){
        auto& fields=std::get<facts::Object>(value->data);
        for(const auto& name:patch->at("erase").items())fields.erase(name.text());
        for(const auto& name:patch->at("keys").items())fields.erase(name.text());
        if(const auto* changed=std::get_if<facts::Object>(&patch->at("set").data))
            for(const auto& field:*changed)fields[field.first]=field.second;
    }
    return std::make_shared<const Value>(std::move(*value));
}
bool ReductionFindings::append(const Value& row,bool deduplicate){
    auto& indices=impl_->hashes[detail::canonical_value_hash(row)];
    if(deduplicate)for(const auto at:indices)
        if(detail::canonical_value_equal(*read(at),row))return false;
    if(!impl_->rows)impl_->rows=std::make_unique<ReductionRowMap>(impl_->control,impl_->workspace,true);
    impl_->rows->put(std::to_string(size()),row);indices.push_back(impl_->count++);return true;
}
void ReductionFindings::transform(const std::function<void(Value&)>& edit){
    // Appending/deduplication ends before the first mutation. Hash ordinals
    // are no longer an authority over edited output rows.
    impl_->hashes.clear();
    for(std::size_t at=0;at<size();++at){
        const auto before=read(at);Value value=*before;edit(value);
        if(detail::canonical_value_equal(*before,value))continue;
        const auto* previous=std::get_if<facts::Object>(&before->data);
        const auto* next=std::get_if<facts::Object>(&value.data);
        if(!previous||!next)throw std::invalid_argument("finding edits require object rows");
        auto patch=(impl_->updates?impl_->updates->get(std::to_string(at)):std::optional<Value>{}).value_or(Value(facts::Object{{"set",facts::Object{}},{"erase",facts::Array{}}}));
        auto& changed=std::get<facts::Object>(patch["set"].data);
        std::set<std::string> erased;
        for(const auto& name:patch.at("erase").items())erased.insert(name.text());
        for(const auto& field:*next) {
            const auto old=previous->find(field.first);
            if(old==previous->end()||!detail::canonical_value_equal(old->second,field.second)) {
                changed[field.first]=field.second;erased.erase(field.first);
            }
        }
        for(const auto& field:*previous)if(!next->count(field.first)){changed.erase(field.first);erased.insert(field.first);}
        facts::Array names;for(const auto& name:erased)names.emplace_back(name);
        patch["erase"]=std::move(names);
        facts::Array keys;for(const auto& field:changed)keys.emplace_back(field.first);
        patch["keys"]=std::move(keys);
        if(!impl_->updates)impl_->updates=std::make_unique<ReductionRowMap>(impl_->control,impl_->workspace,true);
        impl_->updates->put(std::to_string(at),patch);
    }
}

struct ReductionInputStore::Impl {
    struct Document {
        std::uint64_t base=0;std::size_t bytes=0,identity_root=0;Fields fields,analysis,receipt,payload;
        std::vector<std::string> shared;Value nested=facts::Array{};bool budget_shared=false,payload_object=false,captured=false;
    };
    ControlView control;std::filesystem::path workspace;mutable std::mutex mutex;std::FILE* file=nullptr;std::vector<Document> documents;
    std::map<std::string,std::vector<std::size_t>> byte_candidates;
    Impl(std::size_t count,const ControlView& view,std::string_view directory):control(view),documents(count){
        if(!directory.empty()) {
            const std::string path(directory);
            if(path.find('\0')!=std::string::npos||!std::filesystem::u8path(path).is_absolute())
                throw std::invalid_argument("invalid native reduction workspace");
            workspace=perfsage::native_io_path(path);
        }
    }
    ~Impl(){if(file)std::fclose(file);}
    std::string bytes(const Document& doc,const Span& span)const {
        check(control);seek(file,doc.base+span.offset);std::string raw(span.size,'\0');
        for(std::size_t at=0;at<raw.size();) {
            check(control);const auto size=std::min<std::size_t>(65536,raw.size()-at);
            if(std::fread(raw.data()+at,1,size,file)!=size)throw std::runtime_error("native reduction snapshot read failed");
            at+=size;
        }
        return raw;
    }
    const Document& document(std::size_t position)const {
        const auto& doc=documents.at(position);
        if(!doc.captured)throw std::logic_error("native reduction snapshot missing verified input");
        return doc;
    }
};
ReductionInputStore::ReductionInputStore(std::size_t count,const ControlView& control,std::string_view workspace):impl_(std::make_unique<Impl>(count,control,workspace)){}
ReductionInputStore::~ReductionInputStore()=default;
void ReductionInputStore::capture(std::size_t position,std::string_view raw,std::string_view verified_digest){
    auto& state=*impl_;Indexer index(raw,state.control);
    auto fields=index.object(0);Fields analysis,receipt,payload;std::vector<std::string> shared;
    Value nested=facts::Array{};bool budget_shared=false,payload_object=false;
    if(const auto found=fields.find("analysis");found!=fields.end())analysis=index.object(std::size_t(found->second.offset));
    if(const auto found=fields.find("receipt");found!=fields.end())receipt=index.object(std::size_t(found->second.offset));
    if(const auto found=receipt.find("payload");found!=receipt.end()) {
        payload_object=raw[std::size_t(found->second.offset)]=='{';
        if(payload_object)payload=index.object(std::size_t(found->second.offset));
    }
    if(const auto found=fields.find("checkpoint_codec");found!=fields.end()) {
        const auto codec=parse_verified_json(raw.substr(std::size_t(found->second.offset),found->second.size),state.control);
        for(const auto& key:std::get<facts::Array>(codec.at("receipt_payload_from_analysis").data))shared.push_back(key.text());
        budget_shared=codec.at("schema").text()=="native-checkpoint-shared-fields/2"||
            (codec.at("schema").text()=="native-checkpoint-shared-fields/3"&&!codec.at("continuation_budget_from_receipt").null());
        if(codec.at("schema").text()=="native-checkpoint-shared-fields/3")nested=codec.at("nested_fields");
    }
    std::lock_guard<std::mutex> guard(state.mutex);
    auto& doc=state.documents.at(position);
    if(doc.captured)throw std::logic_error("native reduction snapshot captured twice");
    if(!state.file)state.file=temporary_file(state.workspace);
    // Captures run only during the validation pass; readers start afterwards.
    const auto base=tell(state.file);
    std::size_t identity_root=position;
    const std::string digest(verified_digest);
    // The digest only selects candidates. Prove equality against the current
    // verified bytes while they are still in memory, reading each candidate
    // sequentially. Never alternate thousands of seeks between two large
    // records, and never substitute hash equality for byte equality.
    if(const auto bucket=state.byte_candidates.find(digest);bucket!=state.byte_candidates.end()) {
        std::array<char,65536> buffer;
        for(const auto candidate:bucket->second) {
            const auto& previous=state.document(candidate);
            if(previous.bytes!=raw.size())continue;
            seek(state.file,previous.base);bool equal=true;
            for(std::size_t at=0;at<raw.size();) {
                check(state.control);const auto count=std::min(buffer.size(),raw.size()-at);
                if(std::fread(buffer.data(),1,count,state.file)!=count)
                    throw std::runtime_error("native reduction snapshot read failed");
                if(!std::equal(buffer.begin(),buffer.begin()+count,raw.data()+at)){equal=false;break;}
                at+=count;
            }
            if(equal){identity_root=previous.identity_root;break;}
        }
        seek(state.file,base);
    }
    for(std::size_t at=0;at<raw.size();) {
        check(state.control);const auto size=std::min<std::size_t>(65536,raw.size()-at);
        if(std::fwrite(raw.data()+at,1,size,state.file)!=size)throw std::runtime_error("native reduction snapshot write failed");
        at+=size;
    }
    doc.base=base;doc.bytes=raw.size();doc.identity_root=identity_root;
    doc.fields=std::move(fields);doc.analysis=std::move(analysis);
    doc.receipt=std::move(receipt);doc.payload=std::move(payload);doc.shared=std::move(shared);
    doc.budget_shared=budget_shared;doc.nested=std::move(nested);
    doc.payload_object=payload_object;doc.captured=true;
    if(identity_root==position)state.byte_candidates[digest].push_back(position);
}
Value ReductionInputStore::load(std::size_t position)const {
    auto& state=*impl_;std::lock_guard<std::mutex> guard(state.mutex);const auto& doc=state.document(position);
    std::string raw="{";bool first=true;
    // The v2 codec also restores continuation's budget. Include the original
    // continuation for this complete conflict-check view; reduction_input()
    // deliberately reads only receipt/payload and never expands that budget.
    for(const auto* name:{"schema","analysis","receipt","continuation","checkpoint_codec"}) {
        if(std::string_view(name)=="continuation"&&!doc.budget_shared)continue;
        const auto found=doc.fields.find(name);if(found==doc.fields.end())continue;
        if(!first)raw+=',';first=false;
        raw+='"';raw+=name;raw+="\":";raw+=state.bytes(doc,found->second);
    }
    raw+='}';return parse_verified_checkpoint(raw,state.control);
}
Value ReductionInputStore::analysis(std::size_t position,const std::vector<std::string>& fields)const {
    auto& state=*impl_;std::lock_guard<std::mutex> guard(state.mutex);const auto& doc=state.document(position);
    if(fields.empty()) {
        const auto found=doc.fields.find("analysis");
        if(found==doc.fields.end())return Value();
        auto value=parse_verified_json(state.bytes(doc,found->second),state.control);
        restore_checkpoint_subtrees(value,doc.nested,state.control,{"analysis"},true);return value;
    }
    std::string raw="{";bool first=true;
    for(const auto& name:fields) {
        const auto found=doc.analysis.find(name);if(found==doc.analysis.end())continue;
        if(!first)raw+=',';first=false;
        raw+=Value(name).json();raw+=':';raw+=state.bytes(doc,found->second);
    }
    raw+='}';auto value=parse_verified_json(raw,state.control);
    restore_checkpoint_subtrees(value,doc.nested,state.control,{"analysis"},true);return value;
}
Value ReductionInputStore::reduction_input(std::size_t position)const {
    auto& state=*impl_;std::lock_guard<std::mutex> guard(state.mutex);const auto& doc=state.document(position);
    std::string raw="{\"analysis\":{";bool first=true;
    const auto append=[&](const std::string& key,const Span& span) {
        if(!first)raw+=',';first=false;raw+=Value(key).json();raw+=':';raw+=state.bytes(doc,span);
    };
    if(const auto found=doc.analysis.find("comparison_contract");found!=doc.analysis.end())append(found->first,found->second);
    raw+="},\"receipt\":{";first=true;
    for(const auto* key:{"schema","unit_identity","analysis_unit_identity","analysis_fingerprint","kind","run_id","source_identities"})
        if(const auto found=doc.receipt.find(key);found!=doc.receipt.end())append(found->first,found->second);
    if(const auto found=doc.receipt.find("payload");found!=doc.receipt.end()) {
        if(!doc.payload_object)append(found->first,found->second); // Preserve invalid business-input errors.
        else {
            if(!first)raw+=',';raw+="\"payload\":{";first=true;
            for(const auto& field:doc.payload)append(field.first,field.second);
            // The authoritative reader already checked these aliases. This
            // pass owns only the receipt view, so no second analysis copy is
            // needed to materialize the same immutable payload fields.
            for(const auto& key:doc.shared)append(key,doc.analysis.at(key));
            raw+='}';
        }
    }
    raw+="}}";auto value=parse_verified_json(raw,state.control);
    auto& business=value["receipt"]["payload"];
    if(std::holds_alternative<facts::Object>(business.data))
        restore_checkpoint_subtrees(business,doc.nested,state.control,{"receipt","payload"},true);
    facts::Array aliases;
    for(const auto& pair:doc.nested.items()) {
        const auto& path=pair.items()[0].items();
        if(path.size()>1&&path[0].text()=="analysis"&&
                std::find(doc.shared.begin(),doc.shared.end(),path[1].text())!=doc.shared.end())aliases.push_back(pair);
    }
    if(std::holds_alternative<facts::Object>(business.data))
        restore_checkpoint_subtrees(business,Value(std::move(aliases)),state.control,{"analysis"},true);
    return value;
}
bool ReductionInputStore::identical_bytes(std::size_t first,std::size_t second)const {
    auto& state=*impl_;std::lock_guard<std::mutex> guard(state.mutex);
    const auto& left=state.document(first);const auto& right=state.document(second);
    check(state.control);return left.identity_root==right.identity_root;
}
std::shared_ptr<const Value> ReductionAnalyses::read(std::size_t index,const std::vector<std::string>& fields)const {
    const auto& entry=entries_.at(index);
    if(store_)return std::make_shared<const Value>(store_->analysis(entry.position,fields));
    return {entry.value,[](const Value*){}};
}
const Value* ReductionAnalyses::Range::Iterator::operator*()const {
    if(!current)current=range->source->read(position,range->fields);
    return current.get();
}
ReductionAnalyses::Range ReductionAnalyses::select(std::initializer_list<const char*> fields)const {
    Range range{this,{}};for(const auto* field:fields)range.fields.emplace_back(field);return range;
}
}
