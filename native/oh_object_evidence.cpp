#include "oh_object_evidence.h"
#include "oh_trace_semantics.h"
#include "cpu_frequency_domains.h"
#include <set>
#include "hitrace_name.h"
#include "function_load_identity.h"
#include <algorithm>
#include <iomanip>
#include <locale>
#include <map>
#include <numeric>
#include <sstream>

namespace perfsage::unit {
FunctionCompute oh_function_compute(const Value& supply) {
    std::vector<I> bounds,cpus;
    std::vector<double> values;
    analysis::normalized_frequency_columns(supply,bounds,cpus,values);
    FunctionCompute compute(0);
    for(std::size_t i=0;i<values.size();++i)compute.append(bounds[2*i],bounds[2*i+1],values[i]);
    return compute;
}

OhCallWork::OhCallWork(const Value& call):
    running(call.at("running_ns").integer()),
    equivalent(call.at("equivalent_exclusive_running_ns").integer(running)),
    uncovered(call.at("uncovered_exclusive_running_ns").integer(running)) {}

facts::Array BuildItems::top() const {
    std::vector<decltype(components)::const_iterator> order;
    for(auto it=components.begin();it!=components.end();++it)order.push_back(it);
    std::stable_sort(order.begin(),order.end(),[](auto a,auto b){
        return a->second.running>b->second.running;
    });
    facts::Array rows;
    for(auto it:order) {
        const auto& [component,item]=*it;
        rows.emplace_back(facts::Object{{"component",component},{"calls",item.calls},
            {"running_us",item.running/1000}});
        if(!item.uncovered)rows.back()["load_us"]=item.load/1000;
        if(rows.size()==5)break;
    }
    return rows;
}

void OhLoad::add(std::string_view marker,const OhCallWork& work) {
    ++calls;
    running+=work.running;
    equivalent+=work.equivalent;
    uncovered+=work.uncovered;
    if(work.running<=0)return;
    const auto name=perfsage::hitrace_name(marker);
    std::string action;
    OhObjectIdentity object;
    if(decode_oh_object(marker,object)==OhParseStatus::object) {
        switch(object.kind) {
            case OhObjectKind::build: {
                action="构建";
                auto& item=builds.components[object.component];
                item.running+=work.running;
                item.load+=work.equivalent;
                item.uncovered+=work.uncovered;
                ++item.calls;
                break;
            }
            case OhObjectKind::recycle:action="复用构建";break;
            case OhObjectKind::update:action="更新";break;
            case OhObjectKind::measure:action=name.find("CreateTask")==0?"创建测量任务":"测量";break;
            case OhObjectKind::layout:action=name.find("CreateTask")==0?"创建布局任务":"布局";break;
            case OhObjectKind::render:action="渲染更新";break;
        }
    } else if(name.find("CustomNode:BuildItem")==0)action="未识别组件";
    else if(name.find("CustomNode:BuildRecycle")==0)action="未识别复用组件";
    else if(name.find("Builder:BuildLazyItem")==0)action="列表项按需构建";
    else if(name.find("ListLayoutAlgorithm::MeasureListItem")==0)action="列表项测量";
    else if(name.find("Build")==0)action="其他构建";
    else if(name.find("FlushLayoutTask")==0)action="布局调度";
    else if(name.find("FlushRenderTask")==0)action="渲染更新调度";
    else if(name.find("FlushDirty")==0)action="状态刷新";
    parts[{action,object.component}]+=work.running;
}

std::pair<std::string,std::string> OhLoad::describe(const std::string& subject) const {
    using Part=decltype(parts)::value_type;
    std::vector<const Part*> order;
    for(const auto& part:parts)order.push_back(&part);
    std::stable_sort(order.begin(),order.end(),[](auto a,auto b){return a->second>b->second;});
    std::ostringstream text;
    text.imbue(std::locale::classic());
    text<<std::fixed<<std::setprecision(2)<<"排他 Running "<<double(running)/1e6
        <<" ms，等效大核 "<<double(equivalent)/1e6<<" ms";
    if(uncovered)text<<"（其中 "<<std::setprecision(3)<<double(uncovered)/1e6<<" ms 缺频点未折算）";
    text<<std::setprecision(2)<<"，调用 "<<calls<<" 次，影响时长 "<<double(running)/1e6<<" ms";
    std::string names,action;
    std::set<std::string> seen;
    bool mixed=false;
    for(std::size_t i=0;i<order.size();++i) {
        const auto& [verb,name]=order[i]->first;
        if(!name.empty()) {
            if(action.empty())action=verb;
            else if(action!=verb)mixed=true;
            if(seen.insert(name).second&&seen.size()<=3)names+=(names.empty()?"":"、")+name;
        }
        if(i<8&&(!verb.empty()||order.size()>1))
            text<<(i?"，":"；排他时间明细：")<<(verb.empty()?"其他工作":verb)
                <<(name.empty()?"":" ")<<name<<" "<<double(order[i]->second)/1e6<<" ms";
    }
    if(order.size()>8)text<<"（仅列前 8 项）";
    std::string title=subject;
    if(!names.empty()) {
        const bool component=action=="构建"||action=="复用构建"||action=="更新";
        const bool more=seen.size()>3||order.size()>seen.size();
        if(mixed)title=subject+"（"+names+(more?" 等":"")+"）";
        else if(action=="创建测量任务"||action=="创建布局任务")
            title="创建 "+names+(more?" 等节点":" 节点")+action.substr(std::string("创建").size());
        else title=action+" "+names+(more?" 等":" ")+(component?"组件":"节点");
    } else if(order.size()==1) {
        const auto& verb=order.front()->first.first;
        if(verb=="未识别组件")title="构建自定义组件（名称未识别）";
        else if(verb=="未识别复用组件")title="复用构建组件（名称未识别）";
        else if(verb=="列表项按需构建"||verb=="列表项测量")title=verb;
    }
    return {title+"高负载",text.str()};
}

std::string oh_function_object_evidence(const ScopeEvidence& evidence,const Value& detail,std::string* subject) {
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
    const auto marker=perfsage::hitrace_name(name);
    if(subject&&(marker=="JSView: ExecuteRerender"||marker=="aboutToAppear")) {
        std::map<std::string,I> by_name;
        for(const auto index:order) {
            if(!amounts[index])break;
            by_name[binding->objects[index].identity.component]+=amounts[index];
        }
        std::vector<std::pair<std::string,I>> ranked(by_name.begin(),by_name.end());
        std::stable_sort(ranked.begin(),ranked.end(),[](const auto& a,const auto& b){return a.second>b.second;});
        *subject=marker=="aboutToAppear"?"组件出现回调":"组件重新渲染";
        *subject+=total<measured?"（部分关联 ":"（关联 ";
        for(std::size_t i=0;i<ranked.size()&&i<3;++i)*subject+=(i?"、":"")+ranked[i].first;
        *subject+=ranked.size()>3?" 等）":"）";
    }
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
