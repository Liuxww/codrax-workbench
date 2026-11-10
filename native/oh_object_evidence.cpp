#include "oh_object_evidence.h"
#include "oh_trace_semantics.h"
#include "function_load_identity.h"
#include <algorithm>
#include <iomanip>
#include <locale>
#include <map>
#include <numeric>
#include <sstream>

namespace perfsage::unit {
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
