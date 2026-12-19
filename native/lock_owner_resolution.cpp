#include "lock_owner_resolution.h"
#include "analysis_core.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <regex>

namespace perfsage::analysis {
namespace {
using I=std::int64_t;using facts::Value;using facts::Array;
I number(std::string_view text) {
    I out=0;const auto parsed=std::from_chars(text.data(),text.data()+text.size(),out);
    return parsed.ec==std::errc{}&&parsed.ptr==text.data()+text.size()&&out>0?out:0;
}
void pair(Value& table,const std::string& key,I value) {
    auto& row=table[key];if(row.null())row=Array{};
    if(row.items().size()<2&&std::none_of(row.items().begin(),row.items().end(),[&](const Value& v){return v.integer()==value;}))row.push(value);
}
I unique(const Value& table,const std::string& key) {
    if(!std::holds_alternative<facts::Object>(table.data))return 0;
    const auto& row=table.at(key);return std::holds_alternative<Array>(row.data)&&row.items().size()==1?row.items()[0].integer():0;
}
bool present(const facts::Store& store,I tid) {
    return tid>0&&(!store.state_rows(tid).empty()||!store.function_rows(tid).empty());
}
bool incarnation_conflict(const facts::Store& store,I tid,I a,I b) {
    const auto& family=store.metadata.at("thread_lifecycles");
    if(!std::holds_alternative<facts::Object>(family.data))return false;
    const auto& lives=family.at(std::to_string(tid));if(!std::holds_alternative<Array>(lives.data))return false;
    I observed=0;for(const auto& life:lives.items()) {
        const I end=life.at("end_ns").null()?store.last:life.at("end_ns").integer();
        if(life.at("start_ns").integer()<b&&end>a&&++observed>1)return true;
    }
    return false;
}
}
void observe_lock_namespace(facts::Store& store,I host_tid,I host_pid,std::string_view marker) {
    if(host_tid<=0||host_pid<=0||marker.size()<4||marker.substr(0,2)!="B|")return;
    const auto split=marker.find('|',2);if(split==std::string_view::npos)return;
    const I ns_pid=number(marker.substr(2,split-2));if(ns_pid<=0)return;
    auto& processes=store.metadata["lock_namespace_processes"];if(processes.null())processes=Value::object();
    pair(processes,std::to_string(ns_pid),host_pid);
    if(ns_pid==host_pid)return;
    const std::string name(marker.substr(split+1));if(name.find("tid")==std::string::npos)return;
    const char* bytes=name.data();const auto size=name.size();std::array<I,14> lock{};
    if(perfsage_lock_markers(&bytes,&size,1,lock.data())||lock[0])return;
    static const std::regex self(R"((?:^|[|,;:([{])\s*tid[:=]\s*([0-9]{1,8})(?=$|[^A-Za-z0-9_]))");
    I tid=0;for(auto it=std::sregex_iterator(name.begin(),name.end(),self);it!=std::sregex_iterator();++it) {
        const I value=number((*it)[1].str());if(!value||(tid&&tid!=value))return;tid=value;
    }
    if(!tid)return;
    auto& threads=store.metadata["lock_namespace_threads"];if(threads.null())threads=Value::object();
    pair(threads,std::to_string(ns_pid)+":"+std::to_string(tid),host_tid);
}
LockOwnerResolution resolve_lock_owner(const facts::Store& store,I waiter,I ns_pid,I owner,
        std::string_view owner_name,I start,I end) {
    LockOwnerResolution out;out.raw_thread_id=owner;
    const auto* pid=store.process_id(waiter);const bool divergent=pid&&ns_pid>0&&ns_pid!=*pid;
    const auto usable=[&](I tid){return tid!=waiter&&present(store,tid)&&!incarnation_conflict(store,tid,start,end);};
    if(owner>0&&!divergent&&usable(owner)) {
        const auto* name=store.thread_name(owner);
        if(owner_name.empty()||(name&&*name==owner_name)) {out.thread_id=owner;out.source="contention_payload";out.reason="recorded_owner";return out;}
    }
    if(owner>0&&divergent) {
        const I process=unique(store.metadata.at("lock_namespace_processes"),std::to_string(ns_pid));
        I mapped=unique(store.metadata.at("lock_namespace_threads"),std::to_string(ns_pid)+":"+std::to_string(owner));
        if(!mapped&&owner==ns_pid)mapped=process;
        const auto* mapped_pid=mapped?store.process_id(mapped):nullptr;
        if(process>0&&process==*pid&&usable(mapped)&&mapped_pid&&*mapped_pid==process) {
            out.thread_id=mapped;out.source="ns_span_derivation";out.reason="mapped_namespace_owner";return out;
        }
    }
    const auto& wakes=store.wake_rows(waiter);
    auto wake=std::upper_bound(wakes.begin(),wakes.end(),end,[](I time,const facts::Wake& row){return time<row.stamp;});
    while(wake!=wakes.begin()) {
        --wake;if(wake->stamp<=start)break;
        // Source Sleep intervals provide the exact closing wake, not a nearby
        // thread or an arbitrary wake elsewhere in a whole lock group.
        if(wake->kind!=2&&wake->wakee==waiter&&wake->stamp==end&&wake->wait_start>=0&&wake->wait_start<=start&&usable(wake->waker())) {
            out.thread_id=wake->waker();out.source="wakeup_edge";out.reason="closing_wakeup_counterpart";out.wake_line=wake->line();return out;
        }
    }
    return out;
}
}
