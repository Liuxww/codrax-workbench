#include "oh_object_evidence.h"
#include "oh_trace_semantics.h"
#include "hitrace_name.h"
#include "function_load_identity.h"
#include <algorithm>
#include <iomanip>
#include <locale>
#include <map>
#include <numeric>
#include <sstream>

namespace perfsage::unit {
void OhBuildWork::add(std::string_view marker,I self_running) {
    if(self_running<=0)return;
    const auto name=perfsage::hitrace_name(marker);
    if(name.find("CustomNode:BuildItem")!=0) {
        other+=self_running;
        return;
    }
    // CustomNode::Render emits GetJSViewName() first. Never substitute the
    // reuse ID or parentCustomNode when the object cannot be identified.
    OhObjectIdentity object;
    if(decode_oh_object(marker,object)==OhParseStatus::object)
        components[object.component]+=self_running;
    else unnamed+=self_running;
}

std::pair<std::string,std::string> OhBuildWork::describe() const {
    std::vector<std::pair<std::string,I>> ordered(components.begin(),components.end());
    std::stable_sort(ordered.begin(),ordered.end(),[](const auto& a,const auto& b){
        return a.second>b.second;
    });
    std::string title="构建 ";
    std::ostringstream detail;
    detail.imbue(std::locale::classic());
    detail<<std::fixed<<std::setprecision(2);
    for(std::size_t i=0;i<ordered.size()&&i<8;++i) {
        const auto& [name,amount]=ordered[i];
        if(i<3)title+=(i?"、":"")+name;
        detail<<(i?"，":"按组件统计独占 Running：")<<name<<" "<<double(amount)/1e6<<" ms";
    }
    if(ordered.size()>8)detail<<"（仅列 CPU 时间最多的 8 项）";
    if(unnamed)detail<<(ordered.empty()?"":"，")<<"未识别组件 "<<double(unnamed)/1e6<<" ms";
    if(other)detail<<((unnamed||!ordered.empty())?"，":"")<<"其他构建 "<<double(other)/1e6<<" ms";
    if(ordered.empty())title=other?"UI组件构建CPU执行":"构建自定义组件（名称未识别）";
    else title+=(ordered.size()>3||unnamed||other)?" 等组件":" 组件";
    return {title,detail.str()};
}

std::string oh_function_object_evidence(const ScopeEvidence& evidence,const Value& detail) {
    const auto binding=evidence.oh_objects;
    if(!binding||binding->status!=OhObjectBindings::Status::complete||!binding->matches(evidence)||
            evidence.source_calls.size!=evidence.calls.size/9*2)return {};
    const auto name=detail.at("name").text();
    const auto measured=detail.at("exclusive_running_ns").integer();
    if(name.empty()||measured<=0)return {};
    const auto key=perfsage::analysis::function_load_key(name);
    std::vector<bool> names(evidence.names.size);
    for(std::size_t i=0;i<names.size();++i)
        names[i]=perfsage::analysis::function_load_key(evidence.names.data[i])==key;
    // Statistical names only select the existing verdict's function group.
    // Attribution is then joined by exact query fragment + raw source call.
    std::map<std::pair<I,I>,bool> selected;
    for(std::size_t i=0;i<evidence.calls.size/9;++i) {
        const I code=evidence.calls.data[i*9+6];
        const auto* source=evidence.source_calls.data+i*2;
        if(code>=0&&std::size_t(code)<names.size())selected.emplace(std::make_pair(source[0],source[1]),names[std::size_t(code)]);
    }
    std::vector<I> amounts(binding->objects.size());I total=0;
    for(const auto& call:binding->calls) {
        const auto at=selected.find({call.query_index,call.source_call});
        if(at==selected.end()||!at->second||call.exclusive_running_ns<=0)continue;
        if(call.object>=amounts.size()||call.exclusive_running_ns>measured-total)return {};
        amounts[call.object]+=call.exclusive_running_ns;total+=call.exclusive_running_ns;
    }
    if(!total)return {};
    std::vector<std::size_t> order(amounts.size());std::iota(order.begin(),order.end(),std::size_t(0));
    std::sort(order.begin(),order.end(),[&](std::size_t a,std::size_t b){
        return amounts[a]!=amounts[b]?amounts[a]>amounts[b]:binding->objects[a].source_call<binding->objects[b].source_call;
    });
    std::ostringstream out;out.imbue(std::locale::classic());out<<std::fixed<<std::setprecision(3);
    out<<"对象绑定（本窗口观测的函数排他 Running，已绑定 "<<double(total)/1e6<<" ms）：";
    std::size_t shown=0,positive=0;
    for(const auto index:order) {
        if(!amounts[index])break;
        ++positive;if(shown>=3)continue;
        const auto& object=binding->objects[index];auto label=object.identity.component;
        if(label.size()>64) {
            std::size_t end=64;while(end&&((static_cast<unsigned char>(label[end])&0xc0)==0x80))--end;
            label=label.substr(0,end)+"…";
        }
        if(shown++)out<<"；";
        out<<label<<"（节点 "<<object.identity.node_id<<"，起点相对窗口 "
            <<double(object.start_ns-evidence.scope.start_ns)/1e6<<" ms）："<<double(amounts[index])/1e6<<" ms";
    }
    if(positive>shown)out<<"；仅列前 "<<shown<<"/"<<positive<<" 笔对象调用";
    // No whole subtree, reuse-hit, redundancy or impact-delta claim is made.
    return out.str();
}
}
