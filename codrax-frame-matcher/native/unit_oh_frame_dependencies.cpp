#include "unit_oh_frame_dependencies.h"
#include "transaction_identity.h"
#include "marker_semantics.h"
#include "interval_sets.h"
#include <algorithm>
#include <map>
#include <regex>
#include <set>
#include <tuple>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;using facts::Function;
const Value& get(const Value& v,const char* k) {
    static const Value empty;const auto* o=std::get_if<Object>(&v.data);
    if(!o)return empty;const auto it=o->find(k);return it==o->end()?empty:it->second;
}
const Array& rows(const Value& v){static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;}
void poll(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("OH dependency evidence cancelled");}
bool complete(const Function& f){return f.closed&&!f.asynchronous&&f.end>f.start&&!perfsage::non_stack_marker(f.name,f.asynchronous);}
bool completed_frame(const Value& value) {
    const auto* flag=std::get_if<bool>(&get(value,"frame_result_complete").data);return flag&&*flag;
}
struct Ref {I tid,call,pid;const Function* fn;I frame=-1;};
Value ref(const Ref& r) {
    return Object{{"thread_id",r.tid},{"process_id",r.pid},{"source_call",r.call},
        {"source_line",r.fn->line},{"start_ns",r.fn->start},{"end_ns",r.fn->end},
        {"composition_call",r.frame>=0?Value(r.frame):Value()}};
}
I composition(const std::vector<Function>& calls,I index,const ControlView& control) {
    const auto& child=calls[std::size_t(index)];I cursor=child.parent;
    // A malformed/cyclic ancestry never establishes a frame edge.
    for(std::size_t depth=0;cursor>=0&&std::size_t(cursor)<calls.size()&&depth<calls.size();++depth) {
        if((depth&1023u)==0)poll(control);
        const auto& p=calls[std::size_t(cursor)];
        if(!complete(p)||p.start>child.start||p.end<child.end)return -1;
        if(perfsage::hitrace_name(p.name)=="RSMainThread::DoComposition")return cursor;
        if(p.parent==cursor)return -1;cursor=p.parent;
    }
    return -1;
}
bool stable_sender(const facts::Store& store,I pid) {
    const auto* actual=store.process_id(pid);if(!actual||*actual!=pid)return false;
    const auto* family=store.metadata_family("thread_lifecycles");
    if(family) {
        const auto* o=std::get_if<Object>(&family->data);
        if(o){const auto it=o->find(std::to_string(pid));if(it!=o->end()&&rows(it->second).size()>1)return false;}
    }
    return true;
}
struct Transaction {std::vector<Ref> selected,deferred,skipped;};
using Key=std::tuple<I,I,std::uint64_t>; // receiving RS process, sender, exact uint64 index
struct UiWork {Ref call;std::string role,node;int skip=-1;};
// One compact source scan per projection, never one scan per anomalous frame.
// Saturation invalidates uniqueness globally; it cannot manufacture an edge.
constexpr std::size_t index_limit=4096,detail_limit=64;
bool touches(const Ref& r,I tid,I a,I b){return r.tid==tid&&r.fn->start<b&&r.fn->end>a;}
bool oh(const Value& finding) {
    const auto& scope=get(finding,"scope");const auto platform=get(scope,"platform").text();
    return get(scope,"frame_domain").text()=="rs"||platform=="harmony"||platform=="openharmony";
}
Value blocked_in_scope(const Value& finding,const Ref& call) {
    const auto& schedule=get(get(finding,"native_frame_work_facts"),"target_state_intervals_ns");
    if(schedule.null())return Object{{"status","not_recorded"}};
    const auto& flat=rows(schedule);if(flat.size()%3)throw std::invalid_argument("OH dependency scheduler columns must have width three");
    std::vector<perfsage::Span> spans;
    const I a=std::max(call.fn->start,get(finding,"start_ns").integer()),
        b=std::min(call.fn->end,get(finding,"end_ns").integer());
    for(std::size_t i=0;i<flat.size();i+=3) {
        const I kind=flat[i+2].integer(-1);
        if(kind>=2&&kind<=4)spans.emplace_back(std::max(a,flat[i].integer()),std::min(b,flat[i+1].integer()));
    }
    I total=0;for(const auto& span:perfsage::interval_union(std::move(spans)))total+=span.second-span.first;
    return Object{{"status","observed_intersection"},{"observed_blocked_ns",total},
        {"accounting","scheduler_blocked_union_inside_marker_and_finding"},
        {"wait_owner_claim",false},{"causal_impact_claim",false}};
}
Value transaction_id(I sender,std::uint64_t index) {
    return Object{{"sender_pid",sender},{"index",std::to_string(index)}};
}
}

void append_oh_frame_dependencies(const facts::Store& store,const std::string& source_id,
    Value& findings,const ControlView& control) {
    bool needed=false;
    for(const auto& f:rows(findings))if(!completed_frame(f)&&get(f,"source_id").text()==source_id&&oh(f))needed=true;
    if(!needed)return;
    std::map<Key,Transaction> transactions;
    std::map<perfsage::TransactionIdentity,std::vector<Ref>> submitted;
    std::vector<UiWork> ui;
    std::size_t observed=0;bool limited=false;
    static const std::regex submit(R"(^MarshRSTransactionData\b.*?\btransactionFlag:(\[[0-9]+,[0-9]+\]))");
    static const std::regex drawable(R"(^RSSubThread::DrawableCache \[.*\] id:\[([0-9]+)\]$)");
    static const std::regex subdraw(R"(^RsSubThreadCache::SubDraw\[.*\] ([0-9]+), w:)");
    static const std::regex wait(R"(^HandleSubThreadNode wait ([01]) ([0-9]+)$)");
    static const std::regex consume(R"(^DrawUIFirstCacheWithStarting hasCache:([01]), nodeId:([0-9]+)$)");
    for(const auto& thread:store.function_threads())for(std::size_t i=0;i<thread.second.size();++i) {
        if((i&1023u)==0)poll(control);
        const auto& fn=thread.second[i];
        const auto view=perfsage::hitrace_name(fn.name);
        const auto prefix=[&](std::string_view p){return view.substr(0,p.size())==p;};
        if(!prefix("RSMainThread::ProcessCommand")&&!prefix("MarshRSTransactionData")&&
            !prefix("RSSubThread::DrawableCache")&&!prefix("RsSubThreadCache::SubDraw")&&
            !prefix("HandleSubThreadNode wait")&&!prefix("DrawUIFirstCache"))continue;
        // Most calls cannot contribute. Preserve the complete-marker check,
        // but run its regular expressions only for a candidate semantic name.
        if(!complete(fn))continue;
        const auto n=std::string(view);
        const auto* pid=store.process_id(thread.first);
        Ref r{thread.first,I(i),pid?*pid:-1,&fn,-1};
        perfsage::RsTransactionSelection selection;std::smatch m;
        if(perfsage::rs_transaction_selection(n,selection)) {
            const auto size=selection.selected.size()+selection.deferred.size()+selection.index_skip.size();
            if(size>index_limit-observed){limited=true;continue;}observed+=size;
            r.frame=composition(thread.second,I(i),control);
            for(const auto& id:selection.selected)transactions[{r.pid,id.first,id.second}].selected.push_back(r);
            for(const auto& id:selection.deferred)transactions[{r.pid,id.first,id.second}].deferred.push_back(r);
            for(const auto& id:selection.index_skip)transactions[{r.pid,id.first,id.second}].skipped.push_back(r);
        }else if(std::regex_search(n,m,submit)) {
            std::vector<perfsage::TransactionIdentity> ids;
            if(!perfsage::transaction_identities(m[1].str(),ids)||ids.size()!=1||ids[0].first!=r.pid)continue;
            if(observed==index_limit){limited=true;continue;}++observed;submitted[ids[0]].push_back(r);
        }else {
            std::string role,node;int skip=-1;
            if(std::regex_match(n,m,drawable)){role="cache_production";node=m[1].str();}
            else if(std::regex_search(n,m,subdraw)){role="subdraw";node=m[1].str();}
            else if(std::regex_match(n,m,wait)){role="cache_wait_branch";skip=m[1].str()=="1"?1:0;node=m[2].str();}
            else if(std::regex_match(n,m,consume)){role="cache_consumption_attempt";node=m[2].str();}
            else if(n=="DrawUIFirstCache_NOSTARTING")role="cache_consumption_attempt";
            if(role.empty())continue;
            if(observed==index_limit){limited=true;continue;}++observed;
            ui.push_back({r,std::move(role),std::move(node),skip});
        }
    }
    std::map<std::pair<I,I>,const UiWork*> ui_calls;
    for(const auto& work:ui)ui_calls.emplace(std::make_pair(work.call.tid,work.call.call),&work);
    for(auto& finding:findings.items()) {
        poll(control);if(completed_frame(finding)||get(finding,"source_id").text()!=source_id||!oh(finding))continue;
        const I tid=get(finding,"thread_id").integer(-1),a=get(finding,"start_ns").integer(-1),b=get(finding,"end_ns").integer(-1);
        Array chains,cache,propagation;I omitted=0;
        const auto add=[&](Array& output,Value row){if(output.size()<detail_limit)output.push_back(std::move(row));else ++omitted;};
        for(const auto& item:transactions) {
            poll(control);const auto [rs_pid,sender,index]=item.first;const auto& t=item.second;
            const auto sends=submitted.find({std::int32_t(sender),index});
            const auto involved=[&](const std::vector<Ref>& refs){return std::any_of(refs.begin(),refs.end(),[&](const Ref& r){return touches(r,tid,a,b);});};
            if(!involved(t.selected)&&!involved(t.deferred)&&!involved(t.skipped)&&
                (sends==submitted.end()||!involved(sends->second)))continue;
            const bool sender_ok=stable_sender(store,sender);
            Array endpoints,edges,missing;
            const Ref* send=sends!=submitted.end()&&sends->second.size()==1?&sends->second.front():nullptr;
            const Ref* selected=t.selected.size()==1?&t.selected.front():nullptr;
            if(send)endpoints.emplace_back(Object{{"stage","submit_marshalling"},{"call",ref(*send)}});
            if(selected)endpoints.emplace_back(Object{{"stage","ordered_selection"},{"call",ref(*selected)}});
            const bool receiver_ok=stable_sender(store,rs_pid);
            const bool joined=!limited&&sender_ok&&receiver_ok&&send&&selected&&send->fn->end<=selected->fn->start;
            if(joined)edges.emplace_back(Object{{"kind","same_transaction_identity"},{"from",ref(*send)},{"to",ref(*selected)},
                {"elapsed_between_markers_ns",selected->fn->start-send->fn->end},{"blocked_duration_claim",false}});
            else missing.emplace_back("unique_ordered_submit_to_selection_not_established");
            missing.emplace_back("ipc_receive_unmarshal_and_sync_execution_edges_not_recorded");
            if(!sender_ok)missing.emplace_back("sender_process_generation_unknown");
            if(!receiver_ok)missing.emplace_back("receiver_process_generation_unknown");
            const auto owner=Object{{"status",sender_ok?"recorded_process":"unknown"},
                {"process_id",sender_ok?Value(sender):Value()}};
            add(chains,Object{{"identity",transaction_id(sender,index)},{"rs_process_id",rs_pid},
                {"application",owner},{"status",joined?"linked_partial":"unresolved"},
                {"endpoints",std::move(endpoints)},{"edges",std::move(edges)},
                {"deferred_observations",I(t.deferred.size())},{"index_skip_observations",I(t.skipped.size())},
                {"missing_evidence",std::move(missing)},{"context_only",true},
                {"command_execution_claim",false},{"delay_owner_claim",false}});
            // A cache marker is an observed deferral of this transaction, not
            // a blocker or an index-gap estimate of lost frames.
            if(limited||!sender_ok||!receiver_ok||!selected||selected->frame<0||!t.skipped.empty())continue;
            std::vector<Ref> deferred=t.deferred;
            std::sort(deferred.begin(),deferred.end(),[](const Ref& x,const Ref& y){return std::tie(x.fn->start,x.tid,x.call)<std::tie(y.fn->start,y.tid,y.call);});
            Array prior;std::set<std::pair<I,I>> frames;bool ordered=true;
            for(const auto& d:deferred) {
                if(d.frame<0||d.fn->end>selected->fn->start||d.pid!=selected->pid||d.tid!=selected->tid||d.frame==selected->frame){ordered=false;break;}
                if(!frames.insert({d.tid,d.frame}).second){ordered=false;break;}
                if(prior.size()<detail_limit)prior.push_back(ref(d));else{ordered=false;++omitted;break;}
            }
            if(ordered&&!prior.empty())add(propagation,Object{{"kind","transaction_deferral_across_compositions"},
                {"identity",transaction_id(sender,index)},{"application",owner},{"deferred_in",std::move(prior)},
                {"selected_in",ref(*selected)},{"status","observed_deferral_propagation"},
                {"context_only",true},
                {"blocking_predecessor_claim",false},{"sustained_queue_backlog_claim",false},
                {"missing_evidence",Array{"queue_ready_time_and_blocking_predecessor_not_recorded"}}});
        }
        for(const auto& work:ui) {
            poll(control);if(!touches(work.call,tid,a,b))continue;
            Array relations;
            // Actual same-thread ancestry establishes production structure;
            // node equality alone never joins a historical cache generation.
            if(work.role=="subdraw"||work.role=="cache_wait_branch") {
                const auto& calls=store.function_rows(work.call.tid);I cursor=work.call.fn->parent;
                for(std::size_t depth=0;cursor>=0&&std::size_t(cursor)<calls.size()&&depth<calls.size();++depth) {
                    if((depth&1023u)==0)poll(control);
                    const auto& p=calls[std::size_t(cursor)];
                    if(!complete(p)||p.start>work.call.fn->start||p.end<work.call.fn->end)break;
                    const auto parent=ui_calls.find({work.call.tid,cursor});
                    if(parent!=ui_calls.end()) {
                        const auto& observed=*parent->second;
                        if(work.role=="subdraw"&&observed.role=="cache_production"&&observed.node==work.node) {
                            relations.emplace_back(Object{{"kind","actual_production_ancestor"},{"producer",ref(observed.call)}});break;
                        }
                        if(work.role=="cache_wait_branch"&&observed.role=="cache_consumption_attempt") {
                            relations.emplace_back(Object{{"kind","actual_consumer_ancestor"},{"consumer",ref(observed.call)},
                                {"cache_generation_claim",false}});break;
                        }
                    }
                    if(p.parent==cursor)break;cursor=p.parent;
                }
            }
            add(cache,Object{{"role",work.role},{"node_id",work.node.empty()?Value():Value(work.node)},
                {"call",ref(work.call)},{"application_status","unknown"},
                {"scheduler_observation",blocked_in_scope(finding,work.call)},
                {"can_skip_wait",work.skip<0?Value():Value(work.skip==1)},
                {"wait_branch",work.skip==1?"skip_without_wait":work.skip==0?"wait_path_requested":"not_recorded"},
                {"relations",std::move(relations)},{"generation_status","not_recorded"},
                {"cross_frame_producer_claim",false},{"blocked_duration_claim",false},
                {"missing_evidence",Array{"cache_task_generation_and_completion_to_consumer_edge_not_recorded"}}});
        }
        finding["native_oh_dependency_facts"]=Object{{"schema","oh-frame-dependencies/1"},
            {"source_id",source_id},{"status",limited?"index_limited":"observed_partial"},
            {"index_limit",I(index_limit)},{"index_entries",I(observed)},{"omitted_detail_rows",omitted},
            {"transaction_chains",std::move(chains)},{"uifirst_observations",std::move(cache)},
            {"cross_frame_propagation",std::move(propagation)},
            {"primary_unchanged",true},{"statistics_unchanged",true},{"causal_impact_claim",false}};
    }
}
void append_oh_frame_dependencies(const SourceSet& sources,Value& findings,const ControlView& control) {
    for(std::size_t i=0;i<sources.entries.size();++i) {
        poll(control);const auto id=sources.entries[i].descriptor.at("source_id").text();
        if(std::none_of(rows(findings).begin(),rows(findings).end(),[&](const Value& f){return get(f,"source_id").text()==id&&oh(f);}))continue;
        const auto source=sources.acquire(i);if(source.store)append_oh_frame_dependencies(*source.store,id,findings,control);
    }
}
}
