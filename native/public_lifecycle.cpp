#include "public_lifecycle.h"
#include "interval_sets.h"
#include "ffrt_markers.h"
#include "analysis_core.h"
#include <cstring>
#include <algorithm>
#include <array>
#include <charconv>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

namespace {
constexpr int64_t bound=9007199254740991LL;
using Actor=std::pair<int64_t,int64_t>;
using Span=perfsage::Span;
struct Call {
    PerfsageBinderEvent sent,received{},reply{},done{};
    bool valid=true,has_receive=false,has_reply=false,complete=false;
    int64_t id=-1;
};
struct Task {int64_t pid,epoch;uint64_t gid;std::vector<size_t> submissions,runs,wakes,blocks;};
struct AsyncRow {
    int64_t ordinal,kind,phase,tid,pid,epoch,start,end,cookie=0;
    bool parsed=false;
    std::string_view name,raw_cookie;
};
struct Source {
    struct Lock {int64_t id,waiter,owner,start,end,function,wake,epoch;};
    std::map<int64_t,std::vector<Lock>> locks;
    std::map<int64_t,std::vector<int64_t>> lock_ends;
    std::vector<Call> calls;std::map<int64_t,std::vector<size_t>> callers;
    std::map<int64_t,std::vector<int64_t>> caller_ends,state_ends,worker_ends;
    std::map<int64_t,std::vector<std::array<int64_t,4>>> states;
    std::vector<PerfsageLifecycleFunction> functions;
    std::vector<Task> tasks;std::map<int64_t,std::vector<std::pair<size_t,size_t>>> workers;
    std::map<size_t,std::array<int64_t,5>> task_context;
    std::map<size_t,std::array<int64_t,9>> task_lock_context;
    bool lock_context_enabled=false;
    std::map<int64_t,std::vector<std::array<size_t,3>>> block_sites;
    std::map<int64_t,std::vector<AsyncRow>> asynchronous;
    std::map<int64_t,std::vector<int64_t>> asynchronous_ends;
    int64_t endpoint_retention=0;
    std::map<int64_t,std::vector<std::pair<int64_t,int64_t>>> diagnostics;
};
struct Result {
    std::vector<int64_t> locks;
    std::array<std::vector<int64_t>,4> columns;
    std::vector<int64_t> task_context,block_sites,asynchronous,task_lock_context;
    std::vector<std::array<std::string,2>> async_text;
    int endpoint_retention=0;
};
bool signed_cookie(std::string_view text,int64_t& value) {
    if(text.empty()||text.front()=='+')return false;
    const auto parsed=std::from_chars(text.data(),text.data()+text.size(),value);
    return parsed.ec==std::errc{}&&parsed.ptr==text.data()+text.size();
}
bool decode_endpoint(std::string_view body,AsyncRow& row) {
    if(body.size()<4||(body[0]!='S'&&body[0]!='F')||body[1]!='|')return false;
    const auto pid_end=body.find('|',2),last=body.rfind('|');
    if(pid_end==std::string_view::npos||last<=pid_end)return false;
    if(!signed_cookie(body.substr(2,pid_end-2),row.pid)||row.pid<=0)return false;
    auto cookie_end=body.size(),cookie_begin=last;
    const auto suffix=body.substr(last+1);
    // HiTrace's optional level/tag trailer is metadata, never part of cookie.
    if(!suffix.empty()&&std::string_view("DIWEFM").find(suffix.front())!=std::string_view::npos) {
        cookie_end=last;
        cookie_begin=body.rfind('|',last-1);
        if(cookie_begin==std::string_view::npos||cookie_begin<=pid_end)return false;
    }
    row.phase=body[0]=='S'?1:2;
    row.name=body.substr(pid_end+1,cookie_begin-pid_end-1);
    row.raw_cookie=body.substr(cookie_begin+1,cookie_end-cookie_begin-1);
    row.parsed=signed_cookie(row.raw_cookie,row.cookie);
    // No inferred lifecycle generation and no cookie-to-FFRT-gid association.
    row.epoch=-1;
    return !row.name.empty();
}
bool actor(const PerfsageBinderEvent& e) {return e.tid>0 && e.incarnation>0;}
Actor identity(const PerfsageBinderEvent& e) {return {e.tid,e.incarnation};}
bool destination(const PerfsageBinderEvent& send,const PerfsageBinderEvent& receive) {
    return actor(send)&&actor(receive) && send.tid!=receive.tid &&
        (send.dest_tid<=0 || send.dest_tid==receive.tid) &&
        (send.dest_pid<=0 || receive.pid<=0 || send.dest_pid==receive.pid);
}
void resolve_binder(Source& out,const PerfsageBinderEvent* events,size_t count) {
    std::vector<size_t> order(count);for(size_t i=0;i<count;++i)order[i]=i;
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b){
        return std::tie(events[a].time,events[a].ordinal,events[a].receive)<
            std::tie(events[b].time,events[b].ordinal,events[b].receive);});
    struct Pending {size_t event;int64_t call;};
    std::map<uint64_t,std::vector<Pending>> pending;
    std::map<Actor,std::vector<size_t>> incoming,outgoing;
    std::map<Actor,std::vector<int64_t>> damage;
    auto damaged=[&](const PerfsageBinderEvent& e) {
        // Retain a sorted damage timeline rather than repeatedly walking an
        // arbitrarily deep active stack in incomplete captures (quadratic).
        damage[identity(e)].push_back(e.time);
    };
    for(const auto position:order) {
        const auto& e=events[position];
        if(!actor(e)) {if(!e.receive)out.diagnostics[e.tid].emplace_back(e.time,3);continue;}
        if(!e.receive) {
            int64_t call=-1;
            if(e.reply==0 && e.flags>=0 && !(e.flags&1)) {
                call=static_cast<int64_t>(out.calls.size());
                out.calls.push_back(Call{e});auto& requests=outgoing[identity(e)];
                // Nested calls are valid only inside an observed inbound callback.
                if(!requests.empty() && (incoming[identity(e)].empty() ||
                    out.calls[incoming[identity(e)].back()].received.time<out.calls[requests.back()].sent.time)) {
                    out.calls.back().valid=false;damaged(e);
                }
                requests.push_back(static_cast<size_t>(call));
            } else if(e.reply==1) {
                auto& stack=incoming[identity(e)];
                if(!stack.empty()) {
                    auto& candidate=out.calls[stack.back()];
                    const auto& requests=outgoing[identity(e)];
                    const bool no_child_request=requests.empty() || out.calls[requests.back()].sent.time<candidate.received.time;
                    if(candidate.sent.tid==e.dest_tid && no_child_request) {
                        call=static_cast<int64_t>(stack.back());stack.pop_back();
                        candidate.reply=e;candidate.has_reply=true;
                    } else {candidate.valid=false;stack.pop_back();}
                }
            }
            if(e.reply==0&&e.flags<0)out.diagnostics[e.tid].emplace_back(e.time,4);
            pending[e.transaction].push_back({position,call});continue;
        }
        auto found=pending.find(e.transaction);if(found==pending.end()){damaged(e);continue;}
        auto candidates=std::move(found->second);pending.erase(found);
        if(candidates.size()!=1) {
            for(const auto& p:candidates)if(p.call>=0)out.calls[static_cast<size_t>(p.call)].valid=false;
            damaged(e);
            continue;
        }
        const auto& p=candidates.front();
        if(p.call<0) {
            const auto& sent=events[p.event];
            if(sent.reply!=0||sent.flags<0||!(sent.flags&1))damaged(e);
            continue;
        }
        auto& call=out.calls[static_cast<size_t>(p.call)];const auto& send=events[p.event];
        if(send.time>e.time || !destination(send,e)) {call.valid=false;damaged(e);continue;}
        if(send.reply==0) {
            call.received=e;call.has_receive=true;
            incoming[identity(e)].push_back(static_cast<size_t>(p.call));
        } else {
            auto& requests=outgoing[identity(e)];
            if(identity(e)!=identity(call.sent) || requests.empty() || requests.back()!=static_cast<size_t>(p.call))
                call.valid=false;
            else requests.pop_back();
            call.done=e;call.complete=true;
        }
    }
    for(size_t i=0;i<out.calls.size();++i) {
        auto& call=out.calls[i];call.id=static_cast<int64_t>(i);
        auto intact=[&](const PerfsageBinderEvent& actor_event,int64_t first,int64_t last) {
            const auto found=damage.find(identity(actor_event));if(found==damage.end())return true;
            const auto it=std::lower_bound(found->second.begin(),found->second.end(),first);
            return it==found->second.end()||*it>last;
        };
        if(call.complete&&call.has_receive&&call.has_reply &&
            (!intact(call.sent,call.sent.time,call.done.time)||!intact(call.received,call.received.time,call.reply.time)))call.valid=false;
        if(call.valid&&call.complete&&call.has_receive&&call.has_reply)
            out.callers[call.sent.tid].push_back(i);
        else out.diagnostics[call.sent.tid].emplace_back(call.sent.time,5);
    }
    for(auto& entry:out.callers)std::stable_sort(entry.second.begin(),entry.second.end(),[&](size_t a,size_t b){
        return std::tie(out.calls[a].sent.time,out.calls[a].id)<std::tie(out.calls[b].sent.time,out.calls[b].id);});
}
}

PERFSAGE_KERNEL int perfsage_public_lifecycle_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_function_mask(const char* const* names,size_t count,
    std::uint8_t* selected) {
    if(count&&(!names||!selected))return 2;
    for(size_t i=0;i<count;++i)if(!names[i])return 2;
    for(size_t i=0;i<count;++i) {
        selected[i]=perfsage::ffrt_transport_candidate(names[i])?1:0;
    }
    return 0;
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_async_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_create(const PerfsageBinderEvent* events,size_t event_count,
    const PerfsageLifecycleFunction* functions,size_t function_count,const int64_t* states,size_t state_count,
    const int64_t* explicit_ipc,size_t explicit_count,void** handle) try {
    if(!handle || (event_count&&!events)||(function_count&&!functions)||(state_count&&!states)||
        state_count>static_cast<size_t>(bound)/5||(explicit_count&&!explicit_ipc)||explicit_count>static_cast<size_t>(bound)/9)return 2;
    *handle=nullptr;auto source=std::make_unique<Source>();
    for(size_t i=0;i<event_count;++i) {
        const auto& e=events[i];
        if(e.time<0||e.time>bound||e.ordinal<0||e.flags<-1||e.flags>4294967295LL||
            e.reply<-1||e.reply>1||e.receive<0||e.receive>1)return 2;
    }
    resolve_binder(*source,events,event_count);
    // Prefer a compatible explicit service lifecycle over reconstructing the
    // same request again. Identity matching and ordering stay in the kernel.
    using Explicit=std::tuple<int64_t,int64_t,int64_t,int64_t,int64_t,int64_t,int64_t>;
    std::set<Explicit> supplied;
    for(size_t i=0;i<explicit_count;++i) {
        const auto* row=explicit_ipc+i*9;
        if(row[8] && row[2]<=row[3]&&row[3]<=row[4]&&row[4]<=row[5]&&row[5]<=row[6])
            supplied.emplace(row[0],row[1],row[2],row[3],row[5],row[6],row[7]);
    }
    for(auto& entry:source->callers) {
        auto& rows=entry.second;
        rows.erase(std::remove_if(rows.begin(),rows.end(),[&](size_t i){const auto& c=source->calls[i];
            return supplied.count(Explicit{c.sent.tid,c.received.tid,c.sent.time,c.received.time,c.reply.time,c.done.time,c.sent.flags}) ||
                supplied.count(Explicit{c.sent.tid,c.received.tid,c.sent.time,c.received.time,c.reply.time,c.done.time,-1});}),rows.end());
    }
    // Compact scheduler rows: tid, incarnation, state(0..4), start, end.
    for(size_t i=0;i<state_count;++i) {
        const auto* row=states+5*i;
        if(row[0]<=0||row[1]<=0||row[2]<0||row[2]>4||row[3]<0||row[4]<row[3]||row[4]>bound)return 2;
        if(row[2]>=2&&source->callers.count(row[0]))source->states[row[0]].push_back({row[1],row[2],row[3],row[4]});
    }
    for(const auto& entry:source->callers) {
        int64_t end=0;auto& ends=source->caller_ends[entry.first];
        for(const auto id:entry.second){end=std::max(end,source->calls[id].done.time);ends.push_back(end);}
    }
    for(auto& entry:source->states) {
        auto& rows=entry.second;
        std::stable_sort(rows.begin(),rows.end(),[](const auto& a,const auto& b){return a[2]<b[2];});
        int64_t end=0;auto& ends=source->state_ends[entry.first];
        for(const auto& row:rows){end=std::max(end,row[3]);ends.push_back(end);}
    }
    if(function_count)source->functions.assign(functions,functions+function_count);
    std::map<std::tuple<int64_t,int64_t,uint64_t>,size_t> tasks;
    for(size_t i=0;i<function_count;++i) {
        const auto& f=functions[i];if(!f.name||f.start<0||f.end<f.start||f.end>bound)return 2;
        if(!f.complete||f.pid<=0||f.process_incarnation<=0||f.tid<=0)continue;
        uint64_t gid=0;const auto kind=perfsage::ffrt_marker(f.name,gid);
        if(kind==perfsage::FfrtMarker::none)continue;
        auto key=std::make_tuple(f.pid,f.process_incarnation,gid);auto found=tasks.find(key);
        if(found==tasks.end()) {
            const auto index=source->tasks.size();source->tasks.push_back(Task{f.pid,f.process_incarnation,gid,{},{},{},{}});
            found=tasks.emplace(key,index).first;
        }
        auto& task=source->tasks[found->second];
        (kind==perfsage::FfrtMarker::submission?task.submissions:
            kind==perfsage::FfrtMarker::execution?task.runs:
            kind==perfsage::FfrtMarker::wake?task.wakes:task.blocks).push_back(i);
    }
    std::stable_sort(source->tasks.begin(),source->tasks.end(),[](const auto& a,const auto& b){
        return std::tie(a.pid,a.epoch,a.gid)<std::tie(b.pid,b.epoch,b.gid);});
    for(size_t i=0;i<source->tasks.size();++i) {
        auto& task=source->tasks[i];
        // Marker identity is admissible even when submission/execution was not
        // captured. This is a callsite observation, not a completed lifecycle.
        for(const auto position:task.blocks) {
            const auto& f=source->functions[position];
            source->block_sites[f.tid].push_back({i,position,static_cast<size_t>(perfsage::ffrt_block_site(f.name))});
        }
        std::stable_sort(task.runs.begin(),task.runs.end(),[&](size_t a,size_t b){return source->functions[a].start<source->functions[b].start;});
        bool valid=task.submissions.size()==1 && !task.runs.empty();
        if(valid) {
            valid=source->functions[task.submissions[0]].start<=source->functions[task.runs[0]].start;
            for(size_t j=1;j<task.runs.size();++j)if(source->functions[task.runs[j]].start<source->functions[task.runs[j-1]].end)valid=false;
        }
        if(valid) {
            std::stable_sort(task.wakes.begin(),task.wakes.end(),[&](size_t a,size_t b){return source->functions[a].start<source->functions[b].start;});
            for(size_t j=0;j<task.runs.size();++j) {
                const auto run=task.runs[j];
                source->workers[source->functions[run].tid].emplace_back(i,run);
                const auto previous=j?static_cast<int64_t>(task.runs[j-1]):-1;
                const auto left=j?source->functions[task.runs[j-1]].end:source->functions[task.submissions[0]].start;
                const auto right=source->functions[run].start;
                const auto first=std::lower_bound(task.wakes.begin(),task.wakes.end(),left,[&](size_t id,int64_t stamp){return source->functions[id].start<stamp;});
                const auto last=std::upper_bound(first,task.wakes.end(),right,[&](int64_t stamp,size_t id){return stamp<source->functions[id].start;});
                const auto count=static_cast<int64_t>(last-first);
                // CoWake emits before Ready()/TransferTask(); the fast path
                // emits without a queue transition at all. Retain observations
                // only, never reinterpret this timestamp as ready/enqueue.
                source->task_context.emplace(run,std::array<int64_t,5>{previous,
                    count==1?static_cast<int64_t>(*first):-1,count,task.pid,task.epoch});
            }
        }
        else for(const auto run:task.runs)source->diagnostics[source->functions[run].tid].emplace_back(source->functions[run].start,6);
    }
    for(auto& entry:source->workers) {
        std::stable_sort(entry.second.begin(),entry.second.end(),[&](const auto& a,const auto& b){
            return source->functions[a.second].start<source->functions[b.second].start;});
        int64_t end=0;auto& ends=source->worker_ends[entry.first];
        for(const auto& row:entry.second){end=std::max(end,source->functions[row.second].end);ends.push_back(end);}
    }
    for(auto& entry:source->diagnostics)std::sort(entry.second.begin(),entry.second.end());
    for(auto& entry:source->block_sites)std::stable_sort(entry.second.begin(),entry.second.end(),[&](const auto& a,const auto& b){
        const auto& x=source->functions[a[1]];const auto& y=source->functions[b[1]];
        return std::tie(x.start,a[0],a[2],x.end)<std::tie(y.start,b[0],b[2],y.end);});
    *handle=source.release();return 0;
} catch(const std::bad_alloc&){return 4;}catch(...){return 2;}

PERFSAGE_KERNEL int perfsage_public_lifecycle_create_observed(const PerfsageBinderEvent* events,size_t event_count,
    const PerfsageLifecycleFunction* functions,size_t function_count,const int64_t* states,size_t state_count,
    const int64_t* supplied,size_t supplied_count,const PerfsageAsyncObservation* rows,size_t count,
    int64_t retention,void** handle) try {
    if(!handle)return 2;*handle=nullptr;
    if((count&&!rows)||retention<0||retention>2)return 2;
    void* base=nullptr;
    const auto status=perfsage_public_lifecycle_create(events,event_count,functions,function_count,states,state_count,
        supplied,supplied_count,&base);
    if(status)return status;
    auto source=std::unique_ptr<Source>(static_cast<Source*>(base));source->endpoint_retention=retention;
    for(size_t i=0;i<count;++i) {
        const auto& input=rows[i];
        if(!input.name||input.start<0||input.start>bound||input.end<input.start||input.end>bound||
            input.tid<=0||input.kind<0||input.kind>1)return 2;
        AsyncRow row{static_cast<int64_t>(i),input.kind,0,input.tid,input.pid,input.incarnation,input.start,input.end,0,false,{},{}};
        if(input.kind==0) {
            if(input.end!=input.start||!decode_endpoint(input.name,row)) {
                source->diagnostics[input.tid].emplace_back(input.start,8);continue;
            }
        } else {
            if(input.end<=input.start)return 2;
            row.name=input.name;row.raw_cookie=input.cookie?input.cookie:"";
            row.parsed=signed_cookie(row.raw_cookie,row.cookie);
        }
        if(!row.parsed)source->diagnostics[input.tid].emplace_back(input.start,8);
        if(input.kind==0)source->endpoint_retention=1;
        source->asynchronous[input.tid].push_back(row);
    }
    for(auto& entry:source->asynchronous) {
        auto& values=entry.second;
        std::stable_sort(values.begin(),values.end(),[](const auto& a,const auto& b){return std::tie(a.start,a.ordinal)<std::tie(b.start,b.ordinal);});
        int64_t end=0;
        for(const auto& row:values){end=std::max(end,row.kind?row.end:row.start+1);source->asynchronous_ends[entry.first].push_back(end);}
    }
    for(auto& entry:source->diagnostics)std::sort(entry.second.begin(),entry.second.end());
    *handle=source.release();return 0;
}catch(const std::bad_alloc&){return 4;}catch(...){return 2;}

PERFSAGE_KERNEL int perfsage_public_lifecycle_query(void* handle,int64_t tid,int64_t start,int64_t end,
    const int64_t* excluded,size_t excluded_count,size_t limit,void** result) try {
    if(!handle||!result||tid<=0||start<0||end<=start||end>bound||(excluded_count&&!excluded)||limit>256)return 2;
    *result=nullptr;const auto& source=*static_cast<Source*>(handle);auto output=std::make_unique<Result>();
    std::set<int64_t> omit;if(excluded_count)omit.insert(excluded,excluded+excluded_count);
    const auto lock_entry=source.locks.find(tid);size_t lock_count=0;
    if(lock_entry!=source.locks.end()) {
        const auto& ends=source.lock_ends.at(tid);
        for(size_t i=static_cast<size_t>(std::upper_bound(ends.begin(),ends.end(),start)-ends.begin());i<lock_entry->second.size();++i) {
            const auto& row=lock_entry->second[i];if(row.start>=end)break;
            if(row.end<=start||omit.count(row.id))continue;
            if(lock_count++>=limit){output->columns[3].push_back(11);break;}
            output->locks.insert(output->locks.end(),{row.id,row.waiter,row.owner,std::max(start,row.start),
                std::min(end,row.end),row.function,row.wake,row.epoch});
        }
    }
    const auto entry=source.callers.find(tid);size_t selected=0;
    if(entry!=source.callers.end())for(size_t k=static_cast<size_t>(std::upper_bound(source.caller_ends.at(tid).begin(),
        source.caller_ends.at(tid).end(),start)-source.caller_ends.at(tid).begin());k<entry->second.size();++k) {
        const auto index=entry->second[k];
        const auto& call=source.calls[index];if(call.sent.time>=end)break;
        if(call.done.time<=start||omit.count(call.id))continue;
        std::vector<Span> waits;const auto rows=source.states.find(tid);
        if(rows!=source.states.end())for(size_t j=static_cast<size_t>(std::upper_bound(source.state_ends.at(tid).begin(),
            source.state_ends.at(tid).end(),std::max(start,call.sent.time))-source.state_ends.at(tid).begin());j<rows->second.size();++j) {
            const auto& row=rows->second[j];if(row[2]>=std::min(end,call.done.time))break;
            if(row[0]!=call.sent.incarnation||row[1]<2)continue;
            const auto a=std::max({start,call.sent.time,row[2]}),b=std::min({end,call.done.time,row[3]});
            if(b>a)waits.emplace_back(a,b);
        }
        waits=perfsage::interval_union(std::move(waits));if(waits.empty())continue;
        if(selected++>=limit) {output->columns[3].push_back(1);break;}
        output->columns[0].insert(output->columns[0].end(),{call.id,call.sent.tid,call.received.tid,
            call.sent.time,call.received.time,call.reply.time,call.done.time,call.sent.flags,
            call.sent.ordinal,call.received.ordinal,call.reply.ordinal,call.done.ordinal});
        for(const auto& span:waits)output->columns[1].insert(output->columns[1].end(),{call.id,span.first,span.second});
    }
    const auto tasks=source.workers.find(tid);size_t emitted=0;
    if(tasks!=source.workers.end())for(size_t k=static_cast<size_t>(std::upper_bound(source.worker_ends.at(tid).begin(),
        source.worker_ends.at(tid).end(),start)-source.worker_ends.at(tid).begin());k<tasks->second.size();++k) {
        const auto [task_id,run_id]=tasks->second[k];
        const auto& run=source.functions[run_id];if(run.start>=end)break;if(run.end<=start)continue;
        if(emitted++>=limit){output->columns[3].push_back(2);break;}
        const auto& task=source.tasks[task_id];const auto submit=task.submissions[0];
        output->columns[2].insert(output->columns[2].end(),{static_cast<int64_t>(task_id),static_cast<int64_t>(submit),
            static_cast<int64_t>(run_id),source.functions[submit].start,run.start,run.end});
        const auto& context=source.task_context.at(run_id);
        output->task_context.push_back(static_cast<int64_t>(run_id));
        output->task_context.insert(output->task_context.end(),context.begin(),context.end());
        const auto lock_context=source.task_lock_context.find(run_id);
        if(lock_context!=source.task_lock_context.end()) {
            output->task_lock_context.push_back(static_cast<int64_t>(run_id));
            output->task_lock_context.insert(output->task_lock_context.end(),lock_context->second.begin(),lock_context->second.end());
        }
    }
    const auto blocks=source.block_sites.find(tid);size_t block_count=0;
    if(blocks!=source.block_sites.end()) {
        const auto first=std::lower_bound(blocks->second.begin(),blocks->second.end(),start,[&](const auto& row,int64_t stamp){
            return source.functions[row[1]].start<stamp;});
        for(auto it=first;it!=blocks->second.end();++it) {
            const auto& row=*it;const auto& f=source.functions[row[1]];
            if(f.start>=end)break;
            if(block_count++>=limit){output->columns[3].push_back(7);break;}
            output->block_sites.insert(output->block_sites.end(),{static_cast<int64_t>(row[0]),static_cast<int64_t>(row[1]),
                static_cast<int64_t>(row[2]),f.pid,f.process_incarnation});
        }
    }
    const auto asynchronous=source.asynchronous.find(tid);size_t async_count=0;
    if(asynchronous!=source.asynchronous.end()) {
        const auto& ends=source.asynchronous_ends.at(tid);
        for(size_t i=static_cast<size_t>(std::upper_bound(ends.begin(),ends.end(),start)-ends.begin());i<asynchronous->second.size();++i) {
            const auto& row=asynchronous->second[i];if(row.start>=end)break;
            if(row.kind&&row.end<=start)continue;
            if(async_count++>=limit){output->columns[3].push_back(9);break;}
            output->asynchronous.insert(output->asynchronous.end(),{row.ordinal,row.kind,row.phase,row.pid,row.epoch,
                row.parsed?1:0,row.parsed?row.cookie:0,row.start,row.end});
            output->async_text.push_back({std::string(row.name),std::string(row.raw_cookie)});
        }
    }
    output->endpoint_retention=static_cast<int>(source.endpoint_retention);
    const auto diagnostics=source.diagnostics.find(tid);std::set<int64_t> reasons;
    if(diagnostics!=source.diagnostics.end())for(auto it=std::lower_bound(diagnostics->second.begin(),diagnostics->second.end(),
        std::make_pair(start,int64_t(0)));it!=diagnostics->second.end()&&it->first<end;++it)reasons.insert(it->second);
    output->columns[3].insert(output->columns[3].end(),reasons.begin(),reasons.end());
    *result=output.release();return 0;
}catch(const std::bad_alloc&){return 4;}catch(...){return 2;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_columns(void* result,const int64_t** data,size_t* sizes) {
    if(!result||!data||!sizes)return 2;const auto& rows=static_cast<Result*>(result)->columns;
    for(size_t i=0;i<4;++i){data[i]=rows[i].data();sizes[i]=rows[i].size();}return 0;
}
PERFSAGE_KERNEL void perfsage_public_lifecycle_result_free(void* result){delete static_cast<Result*>(result);}
PERFSAGE_KERNEL void perfsage_public_lifecycle_free(void* handle){delete static_cast<Source*>(handle);}
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_context_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_context_columns(void* result,const int64_t** data,size_t* size) {
    if(!result||!data||!size)return 2;
    const auto& values=static_cast<Result*>(result)->task_context;
    *data=values.data();*size=values.size();return 0;
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_block_sites_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_lock_context_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_enable_task_lock_context(void* handle) try {
    if(!handle)return 2;
    auto& source=*static_cast<Source*>(handle);
    if(source.lock_context_enabled)return 0;
    std::map<size_t,std::array<int64_t,9>> contexts;
    for(const auto& task:source.tasks) {
        // Existing task_context contains only uniquely submitted, nonoverlapping
        // execution timelines in one observed process incarnation.
        auto blocks=task.blocks;
        std::stable_sort(blocks.begin(),blocks.end(),[&](size_t a,size_t b){return source.functions[a].start<source.functions[b].start;});
        for(size_t i=1;i<task.runs.size();++i) {
            const auto run_id=task.runs[i],previous_id=task.runs[i-1];
            const auto ctx=source.task_context.find(run_id);
            if(ctx==source.task_context.end()||ctx->second[1]<0||ctx->second[2]!=1)continue;
            const auto& previous=source.functions[previous_id];const auto& run=source.functions[run_id];
            const auto wake_id=static_cast<size_t>(ctx->second[1]);const auto& wake=source.functions[wake_id];
            if(previous.end>=run.start||wake.start<previous.end||wake.end>run.start)continue;
            auto first=std::lower_bound(blocks.begin(),blocks.end(),previous.start,[&](size_t id,int64_t time){return source.functions[id].start<time;});
            auto last=std::lower_bound(first,blocks.end(),previous.end,[&](size_t id,int64_t time){return source.functions[id].start<time;});
            if(last-first!=1)continue; // No arbitrary choice among repeated/other block reasons.
            const auto block_id=*first;const auto& block=source.functions[block_id];
            const auto tag=perfsage::ffrt_block_site(block.name);
            if((tag!=5&&tag!=6&&tag!=9&&tag!=10)||block.tid!=previous.tid||block.end>previous.end)continue;
            contexts.emplace(run_id,std::array<int64_t,9>{static_cast<int64_t>(block_id),static_cast<int64_t>(wake_id),tag,
                previous.end,run.start,run.start-previous.end,wake.start-previous.end,run.start-wake.start,
                static_cast<int64_t>(previous_id)});
        }
    }
    source.task_lock_context=std::move(contexts);source.lock_context_enabled=true;return 0;
}catch(const std::bad_alloc&){return 4;}catch(...){return 2;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_task_lock_context_columns(void* result,const int64_t** data,size_t* size) {
    if(!result||!data||!size)return 2;
    const auto& rows=static_cast<Result*>(result)->task_lock_context;*data=rows.data();*size=rows.size();return 0;
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_block_site_columns(void* result,const int64_t** data,size_t* size) {
    if(!result||!data||!size)return 2;
    const auto& values=static_cast<Result*>(result)->block_sites;
    *data=values.data();*size=values.size();return 0;
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_async_columns(void* result,const int64_t** data,size_t* size) {
    if(!result||!data||!size)return 2;
    const auto& values=static_cast<Result*>(result)->asynchronous;
    *data=values.data();*size=values.size();return 0;
}
PERFSAGE_KERNEL const char* perfsage_public_lifecycle_async_text(void* result,size_t row,int field) {
    if(!result||field<0||field>1)return nullptr;
    const auto& values=static_cast<Result*>(result)->async_text;
    return row<values.size()?values[row][static_cast<size_t>(field)].c_str():nullptr;
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_async_retention(void* result) {
    return result?static_cast<Result*>(result)->endpoint_retention:-1;
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_locks_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_lock_columns(void* result,const int64_t** data,size_t* size) {
    if(!result||!data||!size)return 2;
    const auto& rows=static_cast<Result*>(result)->locks;*data=rows.data();*size=rows.size();return 0;
}
static int add_observed_locks(void* handle,const PerfsageLifecycleFunction* functions,
    size_t count,const int64_t* actors,size_t actor_count,const int64_t* wakes,size_t wake_count,
    const int64_t* states,size_t state_count,bool pthread_pi) try {
    if(!handle||(count&&!functions)||(actor_count&&!actors)||(wake_count&&!wakes)||(state_count&&!states))return 2;
    auto& source=*static_cast<Source*>(handle);
    if(!source.locks.empty())return 2;
    using Row=std::array<int64_t,4>;
    std::map<int64_t,std::vector<Row>> lives,waiting,waking;
    std::set<int64_t> ambiguous;
    for(size_t i=0;i<actor_count;++i) {
        const auto* row=actors+i*5;
        if(row[0]<=0||row[1]<=0||row[2]<=0||row[3]<0||row[4]<=row[3]||row[4]>bound)return 2;
        lives[row[0]].push_back({row[3],row[4],row[1],row[2]});
    }
    for(auto& [tid,rows]:lives) {
        std::sort(rows.begin(),rows.end());int64_t previous=-1;
        for(const auto& row:rows){if(row[0]<previous)ambiguous.insert(tid);previous=std::max(previous,row[1]);}
    }
    const auto life=[&](int64_t tid,int64_t a,int64_t b)->const Row* {
        const auto it=lives.find(tid);if(it==lives.end()||ambiguous.count(tid))return nullptr;
        const auto& rows=it->second;
        const auto after=std::upper_bound(rows.begin(),rows.end(),a,[](int64_t time,const Row& row){return time<row[0];});
        if(after==rows.begin())return nullptr;
        const auto& row=*std::prev(after);return row[0]<=a&&b<=row[1]?&row:nullptr;
    };
    for(size_t i=0;i<state_count;++i) {
        const auto* row=states+i*5;
        if(row[0]<=0||row[1]<=0||row[2]<0||row[2]>4||row[3]<0||row[4]<row[3]||row[4]>bound)return 2;
        if(row[2]>=2)waiting[row[0]].push_back({row[3],row[4],row[1],row[2]});
    }
    for(auto& [tid,rows]:waiting){(void)tid;std::sort(rows.begin(),rows.end());}
    for(size_t i=0;i<wake_count;++i) {
        const auto* row=wakes+i*5;
        if(row[0]<=0||row[1]<=0||row[2]<0||row[3]<=row[2]||row[3]>bound||row[4]<0)return 2;
        waking[row[0]].push_back({row[3],row[2],row[1],row[4]});
    }
    for(auto& [tid,rows]:waking){(void)tid;std::sort(rows.begin(),rows.end());}
    std::vector<const char*> names;std::vector<size_t> sizes;
    for(size_t i=0;i<count;++i) {
        const auto& f=functions[i];if(!f.name||f.start<0||f.end<=f.start||f.end>bound)return 2;
        names.push_back(f.name);sizes.push_back(std::strlen(f.name));
    }
    std::vector<int64_t> decoded(count*14);
    if(pthread_pi) {
        // Bionic PIMutexTimedLock masks FUTEX_TID_MASK, samples owner, then
        // traces the PI futex call. Normal mutex traces do not emit an owner.
        constexpr std::string_view prefix="Contending for pthread mutex owned by tid: ";
        for(size_t i=0;i<count;++i) {
            std::string_view name(names[i],sizes[i]);
            if(name.substr(0,2)=="H:")name.remove_prefix(2);
            if(name.substr(0,prefix.size())!=prefix)continue;
            name.remove_prefix(prefix.size());int64_t owner=0;
            const auto parsed=std::from_chars(name.data(),name.data()+name.size(),owner);
            if(parsed.ec!=std::errc{}||parsed.ptr!=name.data()+name.size()||owner<=0||owner>INT32_MAX)continue;
            decoded[i*14]=3;decoded[i*14+1]=owner;
        }
    } else if(perfsage_lock_markers(names.data(),sizes.data(),count,decoded.data()))return 2;
    std::map<std::pair<int64_t,int64_t>,Source::Lock> chosen;
    for(size_t i=0;i<count;++i) {
        const auto& f=functions[i];const auto owner=decoded[i*14+1];bool linked=false;
        const auto* caller=life(f.tid,f.start,f.end);const auto* worker=life(owner,f.start,f.end);
        const auto* process=life(f.pid,f.start,f.end);
        if(f.complete&&decoded[i*14]&&owner>0&&owner!=f.tid&&caller&&worker&&process&&
            (*caller)[2]==f.pid&&(*worker)[2]==f.pid&&(*process)[3]==f.process_incarnation) {
            const auto entry=waking.find(f.tid),state=waiting.find(f.tid);
            if(entry!=waking.end()&&state!=waiting.end()) {
                const auto& rows=entry->second;
                for(auto it=std::lower_bound(rows.begin(),rows.end(),f.start,[](const Row& row,int64_t time){return row[0]<time;});
                    it!=rows.end()&&(*it)[0]<=f.end;++it) {
                    const auto& wake=*it;if(wake[2]!=owner)continue;
                    // Conflicting/duplicated wake records are not owner proof.
                    if((it!=rows.begin()&&std::prev(it)->at(0)==wake[0])||
                        (std::next(it)!=rows.end()&&std::next(it)->at(0)==wake[0]))continue;
                    std::vector<Span> spans;
                    const auto& waiting_rows=state->second;
                    auto first=std::upper_bound(waiting_rows.begin(),waiting_rows.end(),std::max(f.start,wake[1]),
                        [](int64_t time,const Row& row){return time<row[0];});
                    if(first!=waiting_rows.begin())--first;
                    for(auto cursor=first;cursor!=waiting_rows.end();++cursor) {
                        const auto& wait=*cursor;
                        if(wait[0]>=wake[0])break;
                        if(wait[2]!=(*caller)[3])continue;
                        const auto a=std::max({f.start,wake[1],wait[0]}),b=std::min(wake[0],wait[1]);
                        if(b>a)spans.emplace_back(a,b);
                    }
                    spans=perfsage::interval_union(std::move(spans));
                    // One continuous observed sleep episode ending at this
                    // owner wake; never attribute gaps or scheduler Running.
                    if(spans.size()!=1||spans[0].second!=wake[0])continue;
                    Source::Lock edge{-1,f.tid,owner,spans[0].first,spans[0].second,
                        static_cast<int64_t>(i),wake[3],(*worker)[3]};
                    const auto key=std::make_pair(f.tid,wake[3]);auto old=chosen.find(key);
                    if(old==chosen.end()||f.end-f.start<functions[old->second.function].end-functions[old->second.function].start)
                        chosen[key]=edge;
                    linked=true;
                }
            }
        }
        if(!linked)source.diagnostics[f.tid].emplace_back(f.start,10);
    }
    int64_t id=static_cast<int64_t>(source.calls.size());
    for(auto& [key,edge]:chosen){(void)key;edge.id=id++;source.locks[edge.waiter].push_back(edge);}
    for(auto& [tid,rows]:source.locks) {
        std::sort(rows.begin(),rows.end(),[](const auto& a,const auto& b){return std::tie(a.start,a.id)<std::tie(b.start,b.id);});
        int64_t end=0;for(const auto& row:rows){end=std::max(end,row.end);source.lock_ends[tid].push_back(end);}
    }
    for(auto& [tid,rows]:source.diagnostics){(void)tid;std::sort(rows.begin(),rows.end());}
    return 0;
}catch(const std::bad_alloc&){return 4;}catch(...){return 2;}

PERFSAGE_KERNEL int perfsage_public_lifecycle_add_locks(void* handle,const PerfsageLifecycleFunction* functions,
    size_t count,const int64_t* actors,size_t actor_count,const int64_t* wakes,size_t wake_count,
    const int64_t* states,size_t state_count) {
    return add_observed_locks(handle,functions,count,actors,actor_count,wakes,wake_count,states,state_count,false);
}
PERFSAGE_KERNEL int perfsage_public_lifecycle_pthread_locks_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_public_lifecycle_add_pthread_locks(void* handle,const PerfsageLifecycleFunction* functions,
    size_t count,const int64_t* actors,size_t actor_count,const int64_t* wakes,size_t wake_count,
    const int64_t* states,size_t state_count) {
    return add_observed_locks(handle,functions,count,actors,actor_count,wakes,wake_count,states,state_count,true);
}
