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

}
