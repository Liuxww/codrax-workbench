#include "oh_trace_semantics.h"
#include "hitrace_name.h"
#include <charconv>
#include <limits>
#include <unordered_map>
#include <algorithm>

namespace perfsage::unit {
namespace {
using Parse=OhParseStatus;
bool begins(std::string_view n,std::string_view p) {
    return n.substr(0,p.size())==p&&(n.size()==p.size()||
        std::string_view(" [(").find(n[p.size()])!=std::string_view::npos);
}
bool number(std::string_view text,I& value,I minimum=0) {
    if(text.empty())return false;
    const auto result=std::from_chars(text.data(),text.data()+text.size(),value);
    return result.ec==std::errc()&&result.ptr==text.data()+text.size()&&
        value>=minimum&&value<=std::numeric_limits<std::int32_t>::max();
}
bool field(std::string_view n,std::string_view key,std::string_view& value,bool required) {
    const auto at=n.find(key);
    if(at==n.npos)return !required;
    if(n.find(key,at+key.size())!=n.npos)return false;
    const auto end=n.find(']',at+key.size());
    if(end==n.npos||end==at+key.size())return false;
    value=n.substr(at+key.size(),end-at-key.size());return true;
}
bool numeric_field(std::string_view n,std::string_view key,I& value,bool required,I minimum=0) {
    std::string_view text;
    return field(n,key,text,required)&&(text.empty()||number(text,value,minimum));
}
bool component(std::string_view n,std::string_view prefix,std::string& out) {
    auto tail=n.substr(prefix.size());
    while(!tail.empty()&&tail.front()==' ')tail.remove_prefix(1);
    if(tail.empty()||tail.front()!='[')return false;
    const auto end=tail.find(']');
    if(end==tail.npos||end<=1||end>257)return false;
    out=std::string(tail.substr(1,end-1));return out.find('[')==out.npos;
}
void poll(const ControlView& c) {
    if(c.cancelled&&*c.cancelled)throw std::runtime_error("OH object binding cancelled");
}
}

OhParseStatus decode_oh_object(std::string_view raw,OhObjectIdentity& output) {
    const auto n=perfsage::hitrace_name(raw);
    OhObjectIdentity parsed;std::string_view prefix;
    if(begins(n,"CustomNode:BuildItem")){parsed.kind=OhObjectKind::build;prefix="CustomNode:BuildItem";}
    else if(begins(n,"CustomNode:BuildRecycle")){parsed.kind=OhObjectKind::recycle;prefix="CustomNode:BuildRecycle";}
    else if(begins(n,"CustomNodeUpdate")) {
        const std::string_view lead="CustomNodeUpdate name:";
        if(n.substr(0,lead.size())!=lead)return Parse::invalid;
        const auto at=n.find(",id:",lead.size());
        if(at==n.npos||at==lead.size()||at-lead.size()>256||n.find(",id:",at+4)!=n.npos||
                !number(n.substr(at+4),parsed.node_id))return Parse::invalid;
        parsed.kind=OhObjectKind::update;parsed.component=std::string(n.substr(lead.size(),at-lead.size()));
        output=std::move(parsed);return Parse::object;
    } else if(n.substr(0,18)=="CreateTaskMeasure["){parsed.kind=OhObjectKind::measure;prefix="CreateTaskMeasure";}
    else if(n.substr(0,17)=="CreateTaskLayout["){parsed.kind=OhObjectKind::layout;prefix="CreateTaskLayout";}
    else if(n.substr(0,8)=="Measure["){parsed.kind=OhObjectKind::measure;prefix="Measure";}
    else if(n.substr(0,7)=="Layout["){parsed.kind=OhObjectKind::layout;prefix="Layout";}
    else if(n.substr(0,10)=="FrameNode["&&n.find("::RenderTask")!=n.npos) {
        parsed.kind=OhObjectKind::render;prefix="FrameNode";
    } else return Parse::unrelated;
    if(!component(n,prefix,parsed.component))return Parse::invalid;
    // A marker with the leading view name omitted may start at [self:...].
    if(parsed.kind==OhObjectKind::build&&parsed.component.find("self:")==0)return Parse::invalid;
    const bool render=parsed.kind==OhObjectKind::render;
    if(!numeric_field(n,render?"[id:":"[self:",parsed.node_id,true)||
        !numeric_field(n,render?"[parentId:":"[parent:",parsed.parent_id,false,-1)||
        !numeric_field(n,"[pageId:",parsed.page_id,false,-1)||
        !numeric_field(n,"[frameRound:",parsed.frame_round,false))return Parse::invalid;
    std::string_view reuse;
    if(!field(n,"[reuseId:",reuse,false)||reuse.size()>256)return Parse::invalid;
    parsed.reuse_id=std::string(reuse); // Configuration, NOT a cache-hit verdict.
    output=std::move(parsed);return Parse::object;
}

bool has_oh_objects(const ColumnView<std::string>& names) {
    for(std::size_t i=0;i<names.size;++i) {
        OhObjectIdentity object;
        if(decode_oh_object(names.data[i],object)!=Parse::unrelated)return true;
    }
    return false;
}

std::shared_ptr<const OhObjectBindings> bind_oh_objects(const facts::Store& store,
        const ScopeEvidence& evidence,const std::vector<I>& call_work,const ControlView& control) {
    poll(control);
    if(evidence.calls.size%9||evidence.source_calls.size!=evidence.calls.size/9*2)
        throw std::invalid_argument("OH binding received malformed measured call columns");
    if(!has_oh_objects(evidence.names))return {};
    auto result=std::make_shared<OhObjectBindings>();
    result->source_index=evidence.scope.source_index;result->tid=evidence.scope.tid;
    result->start_ns=evidence.scope.start_ns;result->end_ns=evidence.scope.end_ns;
    result->measured_calls=evidence.calls.data;result->source_keys=evidence.source_calls.data;
    result->call_scalars=evidence.calls.size;
    const auto limited=[&](OhObjectBindings::Status status)->std::shared_ptr<const OhObjectBindings> {
        auto receipt=std::make_shared<OhObjectBindings>();
        receipt->source_index=result->source_index;receipt->tid=result->tid;
        receipt->start_ns=result->start_ns;receipt->end_ns=result->end_ns;receipt->status=status;
        receipt->measured_calls=result->measured_calls;receipt->source_keys=result->source_keys;
        receipt->call_scalars=result->call_scalars;
        receipt->visited_ancestors=result->visited_ancestors;return receipt;
    };
    const auto count=evidence.calls.size/9;
    if(count>OhObjectBindings::max_calls)return limited(OhObjectBindings::Status::budget_limited);
    if(call_work.size()!=count*2)throw std::invalid_argument("OH binding requires aligned exclusive call measurements");
    const auto& source=store.function_rows(result->tid);
    // -1: no owner, -2: malformed/ambiguous chain. Never pass through a bad
    // inner marker and attribute it to a valid outer object instead.
    std::unordered_map<I,I> owners;
    std::size_t label_bytes=0;
    for(std::size_t i=0;i<count;++i) {
        if((i&255u)==0)poll(control);
        const auto* call=evidence.calls.data+i*9;
        const auto* key=evidence.source_calls.data+i*2;
        if(call_work[i*2]<0)continue;
        if(key[1]<0||std::size_t(key[1])>=source.size())throw std::invalid_argument("OH source-call identity out of range");
        const auto& original=source[std::size_t(key[1])];
        if(original.asynchronous||!original.closed||original.tid!=result->tid||call[1]<=call[0])continue;
        I cursor=key[1],owner=-1;std::vector<I> path;
        while(cursor>=0) {
            if(path.size()>=64||std::size_t(cursor)>=source.size()||
                std::find(path.begin(),path.end(),cursor)!=path.end()){owner=-2;break;}
            const auto& row=source[std::size_t(cursor)];
            if(!row.closed||row.asynchronous||row.tid!=result->tid||row.start()>original.start()||row.end()<original.end()) {
                owner=-2;break;
            }
            const auto found=owners.find(cursor);if(found!=owners.end()){owner=found->second;break;}
            if(owners.size()+path.size()>=OhObjectBindings::max_ancestors)
                return limited(OhObjectBindings::Status::budget_limited);
            ++result->visited_ancestors;
            OhObjectIdentity parsed;const auto status=decode_oh_object(row.name(),parsed);
            path.push_back(cursor);
            if(status==Parse::invalid){owner=-2;break;}
            if(status==Parse::object) {
                if(result->objects.size()>=OhObjectBindings::max_objects||
                    label_bytes+parsed.component.size()+parsed.reuse_id.size()>128*1024)
                    return limited(OhObjectBindings::Status::budget_limited);
                owner=I(result->objects.size());label_bytes+=parsed.component.size()+parsed.reuse_id.size();
                result->objects.push_back({std::move(parsed),cursor,row.start(),row.end()});break;
            }
            cursor=row.parent;
        }
        for(const auto id:path)owners.emplace(id,owner);
        if(owner<0)continue;
        // Preserve each disjoint query fragment; never dedup measurements by
        // statistical name, component name, node ID or repeated owner ID.
        const auto amount=call_work[i*2];
        if(amount>call[2]||amount>9007199254740991LL-result->bound_running_ns)
            throw std::invalid_argument("OH binding contribution exceeds measured work");
        result->calls.push_back({key[1],key[0],call[0],call[1],amount,std::size_t(owner)});
        result->bound_running_ns+=amount;
    }
    return result;
}
}
