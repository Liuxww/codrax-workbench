#include "unit_content_paths.h"
#include "marker_semantics.h"
#include "hitrace_name.h"
#include <algorithm>
#include <charconv>
#include <cctype>
#include <functional>
#include <iterator>
#include <limits>
#include <map>
#include <mutex>
#include <regex>
#include <set>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit {
bool application_supply_missing(const TargetSupplyEvidence& facts) noexcept {
    return facts.target_resolved&&facts.update_required&&facts.producer_coverage_complete&&
        facts.observed_start_ns>=0&&facts.observed_start_ns<facts.deadline_ns&&
        facts.deadline_ns<facts.observed_end_ns&&facts.target_submissions_before_deadline==0;
}
namespace {
using facts::Function;using facts::Object;using facts::Array;
const Value& field(const Value& row,const char* key) {
    static const Value absent;const auto* obj=std::get_if<Object>(&row.data);
    if(!obj)return absent;const auto it=obj->find(key);return it==obj->end()?absent:it->second;
}
void check(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("content association cancelled");}
I capture(std::string_view text,const char* expression) {
    text=perfsage::hitrace_name(text);
    // Immutable emitter patterns, compiled once; no per-frame regex creation.
    static const std::map<std::string,std::regex> patterns=[] {
        std::map<std::string,std::regex> out;
        for(const auto* pattern:{R"((?:DrawFrames?|drawFrames?|syncAndDrawFrame)\s+([0-9]+))",R"(doFrame\s+([0-9]+))",
            R"(queueId:\s*([0-9]+))",R"(sequence:\s*([0-9]+))",R"(seq:\s*([0-9]+))",
            R"(acquire buffer sequence:\s*([0-9]+))",R"(now:\s*([0-9]+))",R"(vsyncId:\s*([0-9]+))",
            R"(seq\s*=\s*([0-9]+))",R"(acquireTimeStamp\s*=\s*([0-9]+))",
            R"(size:\s*([0-9]+))",
            R"(flushTimestamp:\s*([0-9]+))",R"(flushTimeStamp:\s*([0-9]+))",
            R"(presentTimestamp:\s*([0-9]+))",
            R"(PresentFence_([0-9]+))",R"(PresentFence_[0-9]+\s+([0-9]+))"})out.emplace(pattern,std::regex(pattern));
        return out;
    }();
    const auto& pattern=patterns.at(expression);std::match_results<std::string_view::const_iterator> m;
    if(!std::regex_search(text.begin(),text.end(),m,pattern))return -1;
    const auto end=std::size_t(m.position(1)+m.length(1));
    if(end<text.size()&&(std::isalnum(static_cast<unsigned char>(text[end]))||text[end]=='_'))return -1;
    std::match_results<std::string_view::const_iterator> repeated;
    if(std::regex_search(m.suffix().first,text.end(),repeated,pattern))return -1;
    const auto* first=text.data()+m.position(1);const auto* last=first+m.length(1);
    I n=-1;const auto parsed=std::from_chars(first,last,n);
    return parsed.ec==std::errc()&&parsed.ptr==last?n:-1;
}
bool has(const Function& f,const char* text){return perfsage::hitrace_name(f.name()).find(text)!=std::string_view::npos;}
bool named(const Function& f,const char* text){return perfsage::hitrace_name(f.name())==text;}
std::string callback_package(const Function& f) {
    const auto name=perfsage::hitrace_name(f.name());const auto begin=name.find("SurfaceView[");
    if(begin==std::string_view::npos)return {};
    const auto end=name.find('/',begin+12);if(end==std::string_view::npos)return {};
    return std::string(name.substr(begin+12,end-begin-12));
}
bool contains(const Function& f,I stamp){return f.start()<=stamp&&stamp<f.end();}
bool usable(const Function& f){return f.closed&&f.end()>f.start()&&!f.asynchronous&&!perfsage::non_stack_marker(f.name(),f.asynchronous);}
std::string surface(const Function& f) {
    const auto name=perfsage::hitrace_name(f.name());
    const auto pos=name.find("name: ");if(pos==std::string_view::npos)return {};
    const auto first=pos+6;const auto last=name.find(" queueId:",first);
    return std::string(name.substr(first,last==std::string_view::npos?last:last-first));
}
Value content_proof(const Function& f,const facts::Store& store) {
    Value value=Object{{"thread_id",f.tid},{"start_ns",f.start()},{"end_ns",f.end()},
        {"source_line",f.line},{"name",f.name()},{"source_context","containing_native_source"},
        {"closed",f.closed},{"open_end",!f.closed},{"original_start_ns",f.start()},{"original_end_ns",f.end()}};
    const auto& rows=store.function_rows(f.tid);
    const auto first=reinterpret_cast<std::uintptr_t>(rows.data()),position=reinterpret_cast<std::uintptr_t>(&f);
    const bool valid=!rows.empty()&&position>=first&&(position-first)%sizeof(Function)==0&&
        (position-first)/sizeof(Function)<rows.size();
    const auto index=valid?I((position-first)/sizeof(Function)):I(-1);
    const auto kind=field(store.metadata,"source_ref_kind").text()=="sqlite_row_id"?"sqlite_row_id":"thread_function_index";
    value["refkind"]=kind;value["source_call_index"]=index>=0?Value(index):Value();
    value["source_row_id"]=std::string(kind)=="sqlite_row_id"?Value(f.line):Value();
    if(std::string_view(kind)!="sqlite_row_id"&&f.closed)value["source_end_line"]=f.end_line;
    value["original_parent_call_index"]=f.parent>=0?Value(f.parent):Value();
    value["identity_status"]=index>=0?"recorded_function":"call_position_unavailable";
    return value;
}
Value integer_or_null(I value) {return value>=0?Value(value):Value();}
struct Pair {I sender,receiver,start,received,end=-1;};
struct ServiceIndex {
    std::map<I,std::vector<Pair>> rows;
    std::map<I,std::vector<I>> prefix_end;
};
struct Flush {const Function* call;I queue,sequence;std::string name;};
bool maybe_vsync_request(std::string_view name) {
    constexpr std::string_view token="requestnextvsync";
    // Candidate selection only: the regex still owns separators and boundaries.
    // Treat non-ASCII bytes as possible matches for locale compatibility.
    return std::search(name.begin(),name.end(),token.begin(),token.end(),
        [](unsigned char c,char expected) {
            return c>=128||c==expected||(c>='A'&&c<='Z'&&c+('a'-'A')==expected);
        })!=name.end();
}
std::string node_identity(const Function& f,bool parent=false,bool draw=false) {
    static const std::regex node(R"(surfaceHandler\(id:\s*([0-9]+)\))"),ancestor(R"(parentNodeId\s*=\s*([0-9]+))"),
        drawn(R"(^RSSurfaceRenderNodeDrawable::OnDraw\[.*\].*?, id:([0-9]+), alpha:)" );
    const auto name=perfsage::hitrace_name(f.name());
    if(!draw&&name.find(parent?"parentNodeId":"surfaceHandler(id:")==std::string_view::npos)return {};
    std::match_results<std::string_view::const_iterator> match;
    if(!std::regex_search(name.begin(),name.end(),match,draw?drawn:parent?ancestor:node))return {};
    std::uint64_t id=0;const auto* first=name.data()+match.position(1);const auto* last=first+match.length(1);
    const auto parsed=std::from_chars(first,last,id);
    return parsed.ec==std::errc{}&&parsed.ptr==last?std::to_string(id):std::string();
}
struct Acquired {const Function* call;I queue,sequence,cycle;std::string node,parent;
    const Function* queue_call=nullptr;};
struct FunctionIndex {
    std::vector<const Function*> rows;std::vector<I> prefix_end;
    void push_back(const Function* call){rows.push_back(call);}
    void finish(){I end=-1;for(const auto* call:rows){end=std::max(end,call->end());prefix_end.push_back(end);}}
};
// Lazily built once per source on the first commit window query. Start-sorted
// rows plus a max-end tree retrieve overlapping commits (including long ones
// that start before the window) without rescanning every collected marker.
struct CommitWindowIndex {
    std::vector<const Function*> rows;
    std::vector<I> starts,ends,tree;
};
}
void rebind_content_references(Value& value,const facts::Store& store,const std::string& source,const ControlView& control) {
    check(control);
    if(auto* rows=std::get_if<Array>(&value.data)) {
        for(auto& row:*rows)rebind_content_references(row,store,source,control);
        return;
    }
    auto* object=std::get_if<Object>(&value.data);if(!object)return;
    if(field(value,"source_context").text()=="containing_native_source"&&
       object->count("source_call_index")) {
        // Never reuse an index from the catalogue in a different Store.
        // A miss must not leave a usable index pointing at an unrelated call.
        value["source_call_index"]=Value();
        value["original_parent_call_index"]=Value();
        value["identity_status"]="call_position_unavailable";
        const bool sql=field(store.metadata,"source_ref_kind").text()=="sqlite_row_id";
        if((!field(value,"source_id").null()&&field(value,"source_id").text()!=source)||
           field(value,"refkind").text()!=(sql?"sqlite_row_id":"thread_function_index"))return;
        const I tid=field(value,"thread_id").integer(-1),line=field(value,"source_line").integer(-1);
        const I start=field(value,"start_ns").integer(-1),end=field(value,"end_ns").integer(-1);
        if(tid<=0||line<0||start<0||end<start||(sql&&field(value,"source_row_id").integer(-1)!=line))return;
        const auto& calls=store.function_rows(tid);const Function* selected=nullptr;
        auto cursor=std::lower_bound(calls.begin(),calls.end(),start,
            [](const Function& fn,I stamp){return fn.start()<stamp;});
        for(;cursor!=calls.end()&&cursor->start()==start;++cursor) {
            if(cursor->tid!=tid||cursor->line!=line||cursor->end()!=end||
               (std::holds_alternative<bool>(field(value,"closed").data)&&cursor->closed!=std::get<bool>(field(value,"closed").data))||
               (!field(value,"source_end_line").null()&&cursor->end_line!=field(value,"source_end_line").integer(-1)))continue;
            if(selected){selected=nullptr;break;}selected=&*cursor;
        }
        if(selected) {
            const auto rebound=content_proof(*selected,store);
            for(const char* key:{"source_call_index","source_row_id","original_parent_call_index","identity_status","refkind"})
                value[key]=rebound.at(key);
        }
        return;
    }
    for(auto& row:*object)rebind_content_references(row.second,store,source,control);
}
struct ContentPathIndex::Data {
    const facts::Store* store;
    I application_pid=-1;
    Value proof(const Function& f) const {return content_proof(f,*store);}
    std::map<I,FunctionIndex> producers,draws,callbacks,egl_swaps,compositions,commits,rs_renders,rs_mains;
    std::map<std::pair<I,std::string>,std::vector<const Function*>> node_draws;
    std::map<std::pair<I,I>,std::vector<const Function*>> application_ids;
    std::map<I,std::set<std::string>> application_packages;
    std::map<std::tuple<I,I,I>,std::vector<const Flush*>> flush_ids;
    std::map<I,std::vector<const Acquired*>> acquisition_cycles;
    std::vector<Flush> flushes;
    // Source-wide flush rows per (queue, sequence), already time ordered. It
    // lets the ledger prove a candidate set across windows without a rescan.
    std::map<std::pair<I,I>,std::vector<const Flush*>> flushes_by_resource;
    std::map<I,std::vector<const Function*>> dropped_producers;
    std::map<I,FunctionIndex> drop_process_producers;
    std::vector<Acquired> acquired;
    std::map<std::pair<I,I>,I> queue_first_row; // (pid, queue) -> first observed row
    std::vector<const Function*> fences,waits,vsync_requests;
    std::map<std::pair<I,I>,std::vector<const Function*>> buffer_present_times;
    std::vector<I> wait_prefix_end;
    std::map<std::pair<I,I>,std::vector<const Function*>> draw_ids,rs_main_ids,rs_render_ids;
    std::map<std::pair<I,I>,std::vector<const Function*>> wait_streams;
    std::map<std::tuple<I,I,I>,std::vector<const Function*>> fence_keys;
    mutable std::mutex service_mutex;
    mutable std::shared_ptr<const ServiceIndex> service_index;
    mutable std::mutex presentation_mutex;
    mutable std::map<std::pair<I,I>,std::shared_ptr<const ContentPathIndex>> presentation_windows;
    std::shared_ptr<const ServiceIndex> services(const ControlView& control) const {
        std::lock_guard<std::mutex> lock(service_mutex);
        if(service_index)return service_index;
        auto index=std::make_shared<ServiceIndex>();
        const auto& store=*this->store;
        // Pair service entries with their stack-matching synchronous replies.
        // An unmatched reply invalidates the active stack rather than guessing.
            std::size_t visited=0;
        struct Endpoint {I stamp,tid,peer,line;bool reply;Pair pair;};std::vector<Endpoint> endpoints;
        {
            for(const auto p:store.event_rows("binder_pairs")) {
                if((visited++&1023u)==0)check(control);
                const auto reply_value=p.at("reply");const auto* reply=std::get_if<I>(&reply_value.data);if(!reply)continue;
                Pair pair{p.at("sender_tid").integer(-1),p.at("receiver_tid").integer(-1),
                    p.at("start_ns").integer(-1),p.at("end_ns").integer(-1)};
                if(pair.sender<=0||pair.receiver<=0||pair.start<0||pair.received<pair.start)continue;
                const auto line_values=p.at("evidence_lines");const auto* lines=std::get_if<Array>(&line_values.data);
                const I send_line=lines&&!lines->empty()?(*lines)[0].integer(-1):-1;
                const I receive_line=lines&&lines->size()>1?(*lines)[1].integer(-1):-1;
                if(*reply==0)endpoints.push_back({pair.received,pair.receiver,pair.sender,receive_line,false,pair});
                else if(*reply==1)endpoints.push_back({pair.start,pair.sender,pair.receiver,send_line,true,pair});
            }
        }
        std::stable_sort(endpoints.begin(),endpoints.end(),[](const auto& a,const auto& b){return std::tie(a.stamp,a.line)<std::tie(b.stamp,b.line);});
        std::map<I,std::vector<Pair>> active;
        for(const auto& endpoint:endpoints) {
            if((visited++&1023u)==0)check(control);
            auto& stack=active[endpoint.tid];
            if(!endpoint.reply){stack.push_back(endpoint.pair);continue;}
            if(stack.empty())continue;
            if(stack.back().sender!=endpoint.peer){stack.clear();continue;}
            auto service=stack.back();stack.pop_back();service.end=endpoint.stamp;
            if(service.end>service.received)index->rows[service.receiver].push_back(service);
        }
        for(auto& group:index->rows) {
            std::stable_sort(group.second.begin(),group.second.end(),[](const auto& a,const auto& b){return a.received<b.received;});
            I end=-1;auto& prefix=index->prefix_end[group.first];
            for(const auto& service:group.second){end=std::max(end,service.end);prefix.push_back(end);}
        }
        check(control);service_index=index;return index;
    }

    mutable std::mutex commit_mutex;
    mutable std::shared_ptr<const CommitWindowIndex> commit_cache;
    std::shared_ptr<const CommitWindowIndex> commit_window(const ControlView& control) const {
        std::lock_guard<std::mutex> lock(commit_mutex);
        if(commit_cache)return commit_cache;
        auto index=std::make_shared<CommitWindowIndex>();
        std::size_t visited=0;
        for(const auto& group:commits)for(const auto& row:group.second.rows) {
            if((visited++&1023u)==0)check(control);
            index->rows.push_back(row);
        }
        std::stable_sort(index->rows.begin(),index->rows.end(),[](const Function* a,const Function* b){
            return std::make_tuple(a->start(),a->tid,a->line)<std::make_tuple(b->start(),b->tid,b->line);});
        check(control);
        index->starts.resize(index->rows.size());
        index->ends.resize(index->rows.size());
        for(std::size_t i=0;i<index->rows.size();++i) {
            if((i&1023u)==0)check(control);
            index->starts[i]=index->rows[i]->start();
            index->ends[i]=index->rows[i]->end();
        }
        std::size_t leaf=1;while(leaf<index->rows.size())leaf<<=1;
        index->tree.assign(leaf*2,(std::numeric_limits<I>::min)());
        for(std::size_t i=0;i<index->ends.size();++i)index->tree[leaf+i]=index->ends[i];
        for(std::size_t i=leaf;i>1;--i) {
            if((i&255u)==0)check(control); // publish only a complete, uncancelled index
            index->tree[i-1]=std::max(index->tree[(i-1)*2],index->tree[(i-1)*2+1]);
        }
        check(control);
        commit_cache=index;
        return index;
    }

    I pid(I tid) const {const auto* p=store->process_id(tid);return p?*p:-1;}
    bool node_in_batch(const Acquired& acquired,const Function& composition,const ControlView& control) const {
        if(acquired.node.empty())return false;
        const auto& calls=store->function_rows(composition.tid);
        auto cursor=std::lower_bound(calls.begin(),calls.end(),composition.start(),
            [](const Function& fn,I stamp){return fn.start()<stamp;});
        const auto token="layerId="+acquired.node+",";
        for(;cursor!=calls.end()&&cursor->start()<composition.end();++cursor) {
            check(control);
            if(has(*cursor,"RSRenderSurfaceLayer::GetDelegateMode in:")&&
                cursor->name().find(token)!=std::string::npos)return true;
        }
        return false;
    }
    Value presentation(const Acquired& acquired,const Function& flush,const Function& composition,
            const Function& commit,const Function& wait,const ControlView& control) const {
        if(acquired.node.empty()||!node_in_batch(acquired,composition,control))return Value();
        const I vsync=capture(commit.name(),R"(vsyncId:\s*([0-9]+))");
        if(vsync<0)return Value();
        const auto& calls=store->function_rows(acquired.call->tid);
        auto cursor=std::lower_bound(calls.begin(),calls.end(),acquired.call->end(),
            [](const Function& fn,I stamp){return fn.start()<stamp;});
        const Function* recorded_flush=nullptr;bool video=false;
        for(;cursor!=calls.end()&&cursor->start()<commit.start();++cursor) {
            check(control);
            const auto name=perfsage::hitrace_name(cursor->name());
            if(name.rfind("AcquireBuffer name:",0)==0)break;
            if(name=="video node: "+acquired.node)video=true;
            if(name.rfind("RecordFlushTime ",0)!=0||capture(name,R"(vsyncId:\s*([0-9]+))")!=vsync)continue;
            if(recorded_flush)return Value();
            recorded_flush=&*cursor;
        }
        if(!recorded_flush)return Value();
        const I stamp=capture(recorded_flush->name(),R"(flushTimestamp:\s*([0-9]+))");
        if(stamp<flush.start()||stamp>flush.end())return Value();
        const auto records=buffer_present_times.find({pid(commit.tid),stamp});
        if(records==buffer_present_times.end())return Value();
        const Function* record=nullptr;I presented=-1;
        for(const auto* row:records->second) {
            check(control);
            const I time=capture(row->name(),R"(presentTimestamp:\s*([0-9]+))");
            // The exact producer timestamp and selected Fence interval must
            // agree. Merely returning from any Fence never proves presentation.
            if(time<wait.start()||time>wait.end()||row->start()<time)continue;
            if(record&&presented!=time)return Value();
            record=row;presented=time;
        }
        if(!record)return Value();
        return Object{{"status","presented"},{"presented_ns",presented},{"flush_timestamp_ns",stamp},
            {"display_id",capture(wait.name(),R"(PresentFence_([0-9]+))")},
            {"layer_kind",video?"video":"surface"},{"node_id",acquired.node},
            {"flush_time_ref",proof(*recorded_flush)},{"present_time_ref",proof(*record)},
            {"association","queue_generation_node_cycle_flush_timestamp_fence_interval"}};
    }
    const Function* enclosing(const std::map<I,FunctionIndex>& groups,I tid,I stamp,bool unique=false) const {
        const auto group=groups.find(tid);if(group==groups.end())return nullptr;
        const Function* selected=nullptr;
        const auto& index=group->second;
        const auto first=std::upper_bound(index.prefix_end.begin(),index.prefix_end.end(),stamp);
        for(std::size_t i=std::size_t(first-index.prefix_end.begin());i<index.rows.size();++i) {
            const auto* call=index.rows[i];
            if(call->start()>stamp)break;
            if(contains(*call,stamp)) {
                if(unique&&selected)return nullptr;
                if(!selected||call->end()-call->start()<selected->end()-selected->start())selected=call;
            }
        }
        return selected;
    }
    std::pair<const Function*,const Function*> cycle(const Function& wait,I lower,I end,
            std::map<std::string,I>& rejected,std::string* failure) const {
        const auto fail=[&](const char* reason)->std::pair<const Function*,const Function*> {
            if(failure)*failure=reason;return {nullptr,nullptr};
        };
        if(pid(wait.tid)<=0)return fail("present_fence_process_identity_unavailable");
        const I display=capture(wait.name(),R"(PresentFence_([0-9]+))"),serial=capture(wait.name(),R"(PresentFence_[0-9]+\s+([0-9]+))");
        if(display<0||serial<0)return fail("present_fence_key_unavailable");
        const Function* composition=nullptr;
        const auto fences=fence_keys.find({pid(wait.tid),display,serial});
        if(fences==fence_keys.end())return fail("submission_present_fence_key_unmatched");
        for(const auto* fence:fences->second)if(fence->start()>=lower&&fence->start()<end) {
            const auto* task=enclosing(compositions,fence->tid,fence->start(),true);
            // The public hardware-thread CommitLayers scope covers Repaint. An
            // exact typed fence marker nested there supplies the batch context
            // even when this implementation emits no ProcessComposerFrame scope.
            if(!task&&!enclosing(compositions,fence->tid,fence->start()))
                task=enclosing(commits,fence->tid,fence->start(),true);
            if(!task){++rejected["composition_call_context_unavailable"];continue;}
            if(task->start()<lower){++rejected["composition_outside_lookback"];continue;}
            if(composition&&composition!=task)return fail("composition_call_context_ambiguous");composition=task;
        }
        if(!composition)return fail("composition_for_selected_fence_unresolved");
        const Function* commit=nullptr;
        const auto commits_for_thread=commits.find(composition->tid);
        if(commits_for_thread==commits.end())return fail("commit_layers_not_observed_on_composition_thread");
        auto commit_row=std::lower_bound(commits_for_thread->second.rows.begin(),commits_for_thread->second.rows.end(),composition->start(),
            [](const auto* row,I stamp){return row->start()<stamp;});
        for(;commit_row!=commits_for_thread->second.rows.end()&&(*commit_row)->start()<composition->end();++commit_row) {
            if(commit)return fail("commit_layers_context_ambiguous");commit=*commit_row;
        }
        if(!commit)return fail("commit_layers_not_observed_in_composition");
        return {composition,commit};
    }
    const Function* selected_wait(I start,I end,std::string* failure) const {
        const auto fail=[&](const char* reason)->const Function* {if(failure)*failure=reason;return nullptr;};
        const Function* wait=nullptr;
        I display_domain=-1;
        const auto first_wait=std::upper_bound(wait_prefix_end.begin(),wait_prefix_end.end(),start);
        for(std::size_t i=std::size_t(first_wait-wait_prefix_end.begin());i<waits.size();++i) {
            const auto* row=waits[i];if(row->start()>=end)break;if(row->end()<=start)continue;
            const I domain=capture(row->name(),R"(PresentFence_([0-9]+))");
            if(display_domain>=0&&domain!=display_domain)return fail("multiple_present_fence_domains");
            display_domain=domain;
            if(!wait||row->start()>wait->start())wait=row;
        }
        if(!wait)return fail("present_fence_wait_not_observed_in_window");
        return wait;
    }
    const Function* producer(I tid,I stamp,Array& edges,const ControlView& control,
                             std::string* failure=nullptr,bool render_request=false) const {
        const auto service_index=services(control);
        std::set<std::pair<I,I>> visited;
        const auto missing=[&](const char* reason)->const Function* {
            if(failure)*failure=reason;return nullptr;
        };
        // The observed service graph is finite. A broker can add another real
        // hop; do not truncate it at the topology of one device sample. Each
        // edge goes to an observed request at or before the current timestamp,
        // with a cycle guard and cancellation, never a nearest-thread fallback.
        for(;;) {
            check(control);if(!visited.emplace(tid,stamp).second)return missing("binder_service_cycle");
            if(const auto* p=enclosing(render_request?draws:producers,tid,stamp,render_request))return p;
            const auto group=service_index->rows.find(tid);
            if(group==service_index->rows.end()&&!render_request)return missing("synchronous_binder_service_unavailable");
            const Pair* selected=nullptr;
            if(group!=service_index->rows.end()) {
              const auto& ends=service_index->prefix_end.at(tid);
              const auto first=std::upper_bound(ends.begin(),ends.end(),stamp);
              for(std::size_t i=std::size_t(first-ends.begin());i<group->second.size();++i) {
                const auto& service=group->second[i];if(service.received>stamp)break;
                if(render_request&&stamp<service.end&&selected)return missing("binder_service_context_ambiguous");
                if(stamp<service.end&&(!selected||service.received>selected->received))selected=&service;
              }
            }
            if(!selected&&render_request) {
                // A wakeup is usable only through uninterrupted known runnable /
                // running states up to this request (or the next IPC send).
                // Sleeping again, gaps, and conflicting sources break the chain.
                const auto& wakes=store->wake_rows(tid);const facts::Wake* wake=nullptr;
                auto cursor=std::upper_bound(wakes.begin(),wakes.end(),stamp,
                    [](I t,const auto& w){return t<w.stamp;});
                if(cursor!=wakes.begin())wake=&*--cursor;
                if(!wake||wake->waker()<=0||wake->waker()==tid||wake->wait_start<0||wake->stamp<wake->wait_start)
                    return missing("request_wakeup_source_unresolved");
                for(auto other=cursor;other!=wakes.begin();) {
                    --other;if(other->stamp!=wake->stamp)break;
                    if(other->waker()!=wake->waker())return missing("request_wakeup_source_ambiguous");
                }
                I covered=wake->stamp;const auto& states=store->state_rows(tid);
                auto state=std::lower_bound(states.begin(),states.end(),covered,
                    [](const auto& s,I t){return s.end()<=t;});
                for(;state!=states.end()&&covered<stamp;++state) {
                    check(control);
                    if(state->start()>covered||(state->kind!=1&&state->kind!=2))break;
                    covered=std::max(covered,state->end());
                }
                if(covered<stamp)return missing("request_wakeup_continuity_unproven");
                edges.emplace_back(Object{{"kind","observed_wakeup"},{"sender_tid",wake->waker()},
                    {"receiver_tid",tid},{"send_ns",wake->stamp},{"receive_ns",wake->stamp},
                    {"continuation_end_ns",stamp},
                    {"source_line",wake->line()},{"presentation_claim",false}});
                tid=wake->waker();stamp=wake->stamp;continue;
            }
            if(!selected)return missing("flush_outside_complete_binder_service");
            edges.emplace_back(Object{{"kind","typed_binder_service"},{"sender_tid",selected->sender},
                {"receiver_tid",selected->receiver},{"send_ns",selected->start},
                {"receive_ns",selected->received},{"reply_ns",selected->end}});
            if(render_request)edges.back()["continuation_end_ns"]=stamp;
            tid=selected->sender;stamp=selected->start;
        }
    }
    ContentProducer describe(const Function& source,Array edges) const {
        ContentProducer out;out.tid=source.tid;out.pid=pid(out.tid);
        const auto* callback=enclosing(callbacks,out.tid,source.start());
        const auto* draw=enclosing(draws,out.tid,source.start());
        const auto* egl=enclosing(egl_swaps,out.tid,source.start());
        if(egl&&egl->end()<source.end())egl=nullptr;
        const auto* task=callback?callback:draw?draw:egl?egl:&source;
        out.start_ns=task->start();out.end_ns=task->end();
        std::string path=callback&&has(*callback,"SurfaceView[")?"surfaceview_blast":
            draw&&has(*draw,"prepareAndDraw")?"renderthread_self_driven":
            named(source,"NativeWindowFlushBuffer")?"oh_native_window":
            !draw&&egl?"native_egl":"buffer_producer";
        if(out.tid==out.pid&&path!="oh_native_window")path="main_buffer_producer";
        if(draw) {
            const I id=capture(draw->name(),R"((?:DrawFrames?|drawFrames?|syncAndDrawFrame)\s+([0-9]+))");
            const Function* main=nullptr;
            const auto candidates=application_ids.find({out.pid,id});
            if(id>=0&&candidates!=application_ids.end())
                for(const auto* frame:candidates->second)if(frame->start()<=draw->start()) {
                    if(main){main=nullptr;break;}main=frame;
                }
            if(main){out.application_tid=main->tid;out.application_start_ns=main->start();
                out.application_end_ns=main->end();path="main_renderthread";}
        }
        const auto* name=store->thread_name(out.tid);
        const std::string prefix=name&&!name->empty()&&*name!="<...>"?*name+" 线程":"内容生产线程";
        const std::string description=path=="surfaceview_blast"?"通过 SurfaceView／BLAST 独立提交 Buffer":
            path=="renderthread_self_driven"?"通过自驱绘制提交 Buffer":
            path=="oh_native_window"?"通过 NativeWindow 提交 Buffer":
            path=="native_egl"?"通过 EGL 交换提交 Buffer":"提交 Buffer";
        out.evidence=Object{{"path",path},{"producer_tid",out.tid},{"process_id",out.pid},
            {"producer",proof(source)},{"task",proof(*task)},{"thread_name",name?Value(*name):Value()},
            {"description",prefix+description},{"edges",std::move(edges)},
            {"presentation_claim",false},{"target_validation","unresolved"}};
        if(out.application_tid>0)out.evidence["application_frame"]=Object{{"thread_id",out.application_tid},
            {"start_ns",out.application_start_ns},{"end_ns",out.application_end_ns}};
        return out;
    }
};

ContentPathIndex::ContentPathIndex(const facts::Store& store,const ControlView& control,I application_pid,bool collect_drops)
    :ContentPathIndex(store,control,application_pid,-1,-1,nullptr,collect_drops) {}

ContentPathIndex::ContentPathIndex(const facts::Store& store,const ControlView& control,I application_pid,
        I lower,I upper,const ContentPathIndex* shared_services,bool collect_drops) {
    auto data=std::make_shared<Data>();data->store=&store;data->application_pid=application_pid;std::size_t visited=0;
    std::vector<Flush> drops;
    std::map<std::tuple<I,I,I>,std::vector<I>> consumed;
    if(shared_services)data->service_index=shared_services->data_->services(control);
    for(const auto& thread:store.function_threads()) {
        if(application_pid>0) {
            const auto* pid=store.process_id(thread.first);
            if(!pid||*pid!=application_pid)continue;
        }
        I last_queue=-1,last_cycle=-1;const Function* last_acquire=nullptr;
        const Function* acquire_scope=nullptr;
        I acquire_queue=-1;
        auto first=thread.second.begin();
        if(lower>=0)first=std::lower_bound(first,thread.second.end(),lower,
            [](const Function& fn,I stamp){return fn.start()<stamp;});
        for(auto cursor=first;cursor!=thread.second.end()&&(upper<0||cursor->start()<upper);++cursor) {
            const auto& f=*cursor;
            if((visited++&1023u)==0)check(control);
            if(!f.closed||f.end()<f.start())continue;
            if(application_pid<=0&&has(f,"PresentFence_")) {
                if(has(f,"Waiting for PresentFence_"))data->waits.push_back(&f);
                else data->fences.push_back(&f);
            }
            if(!usable(f))continue;
            const auto semantic=perfsage::hitrace_name(f.name());
            if(application_pid<=0&&semantic.rfind("RecordBufferTime ",0)==0) {
                const I stamp=capture(semantic,R"(flushTimeStamp:\s*([0-9]+))");
                if(stamp>=0)data->buffer_present_times[{data->pid(f.tid),stamp}].push_back(&f);
            }
            static const std::regex request(R"((^|::|#|\s)RequestNextVSync(?:\b|\())",std::regex::icase);
            if(application_pid<=0&&maybe_vsync_request(semantic)&&
               std::regex_search(semantic.begin(),semantic.end(),request))data->vsync_requests.push_back(&f);
            if(has(f,"ProducerSurfaceDelegator::QueueBuffer")||semantic.rfind("queueBuffer",0)==0||
                has(f,"::queueBuffer")||named(f,"NativeWindowFlushBuffer"))data->producers[thread.first].push_back(&f);
            if(named(f,"eglSwapBuffers")||named(f,"eglSwapBuffersWithDamageKHR"))
                data->egl_swaps[thread.first].push_back(&f);
            if(has(f,"Choreographer#doFrame ")) {
                const I id=capture(f.name(),R"(doFrame\s+([0-9]+))");
                if(id>=0)data->application_ids[{data->pid(thread.first),id}].push_back(&f);
            }
            if(has(f,"DrawFrame")||has(f,"drawFrame")||has(f,"syncAndDrawFrame")||has(f,"prepareAndDraw "))
                data->draws[thread.first].push_back(&f);
            if(has(f,"onFrameAvailable - ")) {
                data->callbacks[thread.first].push_back(&f);
                const auto package=callback_package(f);
                if(!package.empty())data->application_packages[data->pid(thread.first)].insert(package);
            }
            if(application_pid>0)continue;
            if(has(f,"ProcessComposerFrame"))data->compositions[thread.first].push_back(&f);
            if(semantic.rfind("ReceiveVsync name:rs ",0)==0)data->rs_mains[thread.first].push_back(&f);
            if(semantic.rfind("Render vsyncId:",0)==0)data->rs_renders[thread.first].push_back(&f);
            if(semantic.rfind("RSSurfaceRenderNodeDrawable::OnDraw[",0)==0) {
                const auto id=node_identity(f,false,true);
                if(!id.empty())data->node_draws[{data->pid(thread.first),id}].push_back(&f);
            }
            // CommitLayers is emitted by the hardware task as well as device
            // composer adapters; the kernel comm is not its identity.
            if(semantic.rfind("CommitLayers ",0)==0)data->commits[thread.first].push_back(&f);
            if(semantic.rfind("FlushBuffer name:",0)==0||semantic.rfind("DoFlushBuffer name:",0)==0) {
                const I queue=capture(f.name(),R"(queueId:\s*([0-9]+))"),
                    seq=capture(f.name(),semantic.rfind("DoFlushBuffer",0)==0?R"(seq:\s*([0-9]+))":R"(sequence:\s*([0-9]+))");
                if(queue>=0&&seq>=0)data->flushes.push_back({&f,queue,seq,surface(f)});
            }
            if(collect_drops&&semantic.rfind("DropBuffer name:",0)==0) {
                const I queue=capture(f.name(),R"(queueId:\s*([0-9]+))"),seq=capture(f.name(),R"(seq:\s*([0-9]+))");
                if(queue>0&&seq>=0)drops.push_back({&f,queue,seq,surface(f)});
            }
            if(collect_drops&&(semantic.rfind("AcquireBuffer name:",0)==0||
                semantic.rfind("AcquireBuffer with PresentTimestamp name:",0)==0)) {
                acquire_scope=&f;
                acquire_queue=capture(semantic,R"(queueId:\s*([0-9]+))");
            }
            if(collect_drops&&acquire_scope&&acquire_queue>0&&contains(*acquire_scope,f.start())&&
                f.end()<=acquire_scope->end()&&semantic.rfind("acquire buffer sequence:",0)==0) {
                const I seq=capture(semantic,R"(acquire buffer sequence:\s*([0-9]+))");
                if(seq>=0)consumed[{data->pid(f.tid),acquire_queue,seq}].push_back(f.start());
            }
            if(has(f,"ReceiveVsync name:rs ")){last_cycle=capture(f.name(),R"(now:\s*([0-9]+))");last_queue=-1;last_acquire=nullptr;}
            if(semantic.rfind("AcquireBuffer name:",0)==0) {
                last_queue=capture(f.name(),R"(queueId:\s*([0-9]+))");last_acquire=&f;
            }
            // BufferQueue emits this only after a successful dirty-list pop.
            // Unlike the optional RS debug point, the selected sequence is
            // inside the queue's own scope. Preserve that exact queue context.
            if(semantic.rfind("acquire buffer sequence:",0)==0&&last_acquire&&last_queue>=0&&last_cycle>=0&&
                contains(*last_acquire,f.start())&&f.end()<=last_acquire->end()) {
                const I seq=capture(f.name(),R"(acquire buffer sequence:\s*([0-9]+))");
                if(seq>=0)data->acquired.push_back({&f,last_queue,seq,last_cycle,{},{},last_acquire});
            }
            if(has(f,"AcquireBuffer success")&&last_queue>=0&&last_cycle>=0) {
                const I seq=capture(f.name(),R"(seq\s*=\s*([0-9]+))");
                const I cycle=capture(f.name(),R"(acquireTimeStamp\s*=\s*([0-9]+))");
                if(seq>=0&&cycle==last_cycle)data->acquired.push_back({&f,last_queue,seq,cycle,node_identity(f),node_identity(f,true),last_acquire});
                last_queue=-1;
            }
        }
    }
    const auto order=[](const auto* a,const auto* b){return std::make_tuple(a->start(),a->tid,a->line)<std::make_tuple(b->start(),b->tid,b->line);};
    for(auto& group:data->node_draws)std::stable_sort(group.second.begin(),group.second.end(),order);
    for(auto* groups:{&data->producers,&data->draws,&data->callbacks,&data->egl_swaps,&data->compositions,&data->commits,&data->rs_renders,&data->rs_mains})
        for(auto& group:*groups)group.second.finish();
    for(const auto& group:data->draws)for(const auto* call:group.second.rows) {
        const I id=capture(call->name(),R"((?:DrawFrames?|drawFrames?|syncAndDrawFrame)\s+([0-9]+))");
        if(id>=0)data->draw_ids[{data->pid(call->tid),id}].push_back(call);
    }
    for(const auto& group:data->rs_mains)for(const auto* call:group.second.rows) {
        const I id=capture(call->name(),R"(vsyncId:\s*([0-9]+))");
        if(id>=0)data->rs_main_ids[{data->pid(call->tid),id}].push_back(call);
    }
    for(const auto& group:data->rs_renders)for(const auto* call:group.second.rows) {
        const I id=capture(call->name(),R"(vsyncId:\s*([0-9]+))");
        if(id>=0)data->rs_render_ids[{data->pid(call->tid),id}].push_back(call);
    }
    for(auto* rows:{&data->waits,&data->fences})std::stable_sort(rows->begin(),rows->end(),order);
    for(const auto* wait:data->waits) {
        const I display=capture(wait->name(),R"(PresentFence_([0-9]+))");
        if(data->pid(wait->tid)>0&&display>=0)data->wait_streams[{data->pid(wait->tid),display}].push_back(wait);
    }
    I wait_end=-1;for(const auto* wait:data->waits){wait_end=std::max(wait_end,wait->end());data->wait_prefix_end.push_back(wait_end);}
    for(const auto* fence:data->fences) {
        if((visited++&1023u)==0)check(control);
        const I display=capture(fence->name(),R"(PresentFence_([0-9]+))"),serial=capture(fence->name(),R"(PresentFence_[0-9]+\s+([0-9]+))");
        if(display>=0&&serial>=0)data->fence_keys[{data->pid(fence->tid),display,serial}].push_back(fence);
    }
    std::stable_sort(data->flushes.begin(),data->flushes.end(),[](const auto& a,const auto& b){return a.call->start()<b.call->start();});
std::stable_sort(data->acquired.begin(),data->acquired.end(),[](const auto& a,const auto& b){return a.call->start()<b.call->start();});
    for(const auto& flush:data->flushes) {
        const auto key=std::make_pair(data->pid(flush.call->tid),flush.queue);
        if(!data->queue_first_row.count(key))data->queue_first_row[key]=flush.call->line;
    }
    for(const auto& acquired:data->acquired) {
        const auto key=std::make_pair(data->pid(acquired.call->tid),acquired.queue);
        if(!data->queue_first_row.count(key))data->queue_first_row[key]=acquired.call->line;
    }
    // Nested FlushBuffer/DoFlushBuffer are one submission generation. Prefer
    // the outer public call; standalone DoFlushBuffer remains a typed witness.
    std::map<std::tuple<I,I,I>,const Function*> outer_flush;
    data->flushes.erase(std::remove_if(data->flushes.begin(),data->flushes.end(),[&](const auto& flush) {
        if((visited++&1023u)==0)check(control);
        const auto key=std::make_tuple(flush.call->tid,flush.queue,flush.sequence);
        const auto prior=outer_flush.find(key);
        if(prior!=outer_flush.end()&&contains(*prior->second,flush.call->start())&&flush.call->end()<=prior->second->end())return true;
        outer_flush[key]=flush.call;return false;
    }),data->flushes.end());
    // The queue success and RS debug success may describe the same acquisition.
    // Retain the latter's node detail without duplicating the submission count.
    std::map<std::tuple<I,I,I,I>,std::size_t> acquisition_instances;
    std::set<std::size_t> conflicting_acquisitions;
    std::vector<Acquired> unique_acquired;unique_acquired.reserve(data->acquired.size());
    for(auto& row:data->acquired) {
        if((visited++&1023u)==0)check(control);
        const auto key=std::make_tuple(row.call->tid,row.queue,row.cycle,
            row.queue_call?row.queue_call->start():row.call->start());
        const auto inserted=acquisition_instances.emplace(key,unique_acquired.size());
        if(inserted.second)unique_acquired.push_back(std::move(row));
        else if(unique_acquired[inserted.first->second].sequence!=row.sequence)
            conflicting_acquisitions.insert(inserted.first->second);
        else if(!row.node.empty())unique_acquired[inserted.first->second]=std::move(row);
    }
    std::size_t acquisition_ordinal=0;
    unique_acquired.erase(std::remove_if(unique_acquired.begin(),unique_acquired.end(),[&](const auto&) {
        return conflicting_acquisitions.count(acquisition_ordinal++)!=0;
    }),unique_acquired.end());
    data->acquired=std::move(unique_acquired);
    for(const auto& flush:data->flushes)data->flush_ids[{data->pid(flush.call->tid),flush.queue,flush.sequence}].push_back(&flush);
    for(const auto& flush:data->flushes)data->flushes_by_resource[{flush.queue,flush.sequence}].push_back(&flush);
    for(auto& entry:consumed)std::sort(entry.second.begin(),entry.second.end());
    std::map<const Function*,std::set<const Function*>> terminal_drops;
    std::set<const Function*> duplicate_terminal;
    for(const auto& drop:drops) {
        check(control);
        const auto resource=data->flushes_by_resource.find({drop.queue,drop.sequence});
        if(resource==data->flushes_by_resource.end()||drop.name.empty())continue;
        const auto& submissions=resource->second;
        const auto next=std::lower_bound(submissions.begin(),submissions.end(),drop.call->start(),
            [](const auto* flush,I stamp){return flush->call->start()<stamp;});
        if(next==submissions.begin())continue;
        const auto* submit=*std::prev(next);
        if(submit->call->end()>drop.call->start()||submit->name!=drop.name||
            data->pid(submit->call->tid)<=0||data->pid(submit->call->tid)!=data->pid(drop.call->tid))continue;
        if(next-1!=submissions.begin()&&(*(next-2))->call->end()>submit->call->start())continue;
        if(next!=submissions.end()&&(*next)->call->start()<drop.call->end())continue;
        const auto previously_consumed=consumed.find({data->pid(drop.call->tid),drop.queue,drop.sequence});
        if(previously_consumed!=consumed.end()) {
            const auto& times=previously_consumed->second;
            const auto acquire=std::lower_bound(times.begin(),times.end(),submit->call->start());
            if(acquire!=times.end()&&(next==submissions.end()||*acquire<(*next)->call->start()))continue;
        }
        Array edges;const auto* producer=data->producer(submit->call->tid,submit->call->start(),edges,control,nullptr);
        if(producer&&!terminal_drops[producer].insert(submit->call).second)duplicate_terminal.insert(producer);
    }
    if(!terminal_drops.empty()) {
        std::map<const Function*,std::size_t> submissions;
        for(const auto& flush:data->flushes) {
            check(control);
            Array edges;const auto* producer=data->producer(flush.call->tid,flush.call->start(),edges,control,nullptr);
            if(terminal_drops.count(producer))++submissions[producer];
        }
        for(const auto& [producer,terminals]:terminal_drops)
            if(terminals.size()==submissions[producer]&&!duplicate_terminal.count(producer)) {
                data->dropped_producers[producer->tid].push_back(producer);
                data->drop_process_producers.try_emplace(data->pid(producer->tid));
            }
        for(const auto& [tid,group]:data->producers) {
            const auto found=data->drop_process_producers.find(data->pid(tid));
            if(found!=data->drop_process_producers.end())
                found->second.rows.insert(found->second.rows.end(),group.rows.begin(),group.rows.end());
        }
        for(auto& entry:data->dropped_producers)std::sort(entry.second.begin(),entry.second.end(),order);
        for(auto& entry:data->drop_process_producers) {
            auto& group=entry.second;
            std::sort(group.rows.begin(),group.rows.end(),order);
            group.finish();
        }
    }
    for(const auto& acquired:data->acquired)data->acquisition_cycles[acquired.cycle].push_back(&acquired);
    std::stable_sort(data->vsync_requests.begin(),data->vsync_requests.end(),
        [](const auto* a,const auto* b){return std::make_tuple(a->start(),a->tid,a->line)<std::make_tuple(b->start(),b->tid,b->line);});
    check(control);data_=std::move(data);
}

bool ContentPathIndex::application_buffer_dropped(I tid,I start,I end,const ControlView& control) const {
    const auto& d=*data_;
    const auto proven=d.dropped_producers.find(tid);
    const auto candidates=d.drop_process_producers.find(d.pid(tid));
    if(proven==d.dropped_producers.end()||candidates==d.drop_process_producers.end())return false;
    const auto& rows=candidates->second.rows;
    const auto& ends=candidates->second.prefix_end;
    const auto& drops=proven->second;
    bool observed=false;
    auto it=rows.begin()+(std::upper_bound(ends.begin(),ends.end(),start)-ends.begin());
    for(;it!=rows.end()&&(*it)->start()<end;++it) {
        check(control);
        const auto* call=*it;
        if(call->end()<=start)continue;
        if(call->tid!=tid||call->start()<start||call->end()>end)return false;
        // Producer APIs can nest. An inner call belongs to the same submission.
        const auto next=std::upper_bound(drops.begin(),drops.end(),call->start(),
            [](I stamp,const auto* drop){return stamp<drop->start();});
        if(next==drops.begin()||(*std::prev(next))->start()<start||(*std::prev(next))->end()<call->end())return false;
        observed=true;
    }
    return observed;
}

Value ContentPathIndex::request_vsync_paths(I start,I end,const ControlView& control) const {
    const auto& d=*data_;Array paths;
    auto cursor=std::lower_bound(data_->vsync_requests.begin(),data_->vsync_requests.end(),start,
        [](const auto* request,I stamp){return request->start()<stamp;});
    for(;cursor!=data_->vsync_requests.end()&&(*cursor)->start()<end;++cursor) {
        check(control);const auto* request=*cursor;
        Array edges;std::string failure;
        const auto* draw=data_->producer(request->tid,request->start(),edges,control,&failure,true);
        if(!draw||edges.empty())continue;
        const auto* name=data_->store->thread_name(draw->tid);
        if(!name||name->find("RenderThread")==std::string::npos)continue;
        auto origin=data_->describe(*draw,Array{});
        if(origin.application_tid<=0)continue;
        Array stages{Value(Object{{"role","vsync_request"},{"thread_id",request->tid},
            {"start_ns",request->start()},{"end_ns",request->end()},
            {"association","renderthread_ipc_request_next_vsync"},{"presentation_claim",false}})};
        for(const auto& edge:edges) {
            const I a=field(edge,"receive_ns").integer(-1),b=field(edge,"continuation_end_ns").integer(-1);
            if(a<0||b<=a)continue;
            const I tid=field(edge,"receiver_tid").integer(-1);
            stages.emplace_back(Object{{"role",tid==request->tid?"vsync_request":"ipc"},{"thread_id",tid},
                {"start_ns",a},{"end_ns",b},{"association","renderthread_ipc_request_next_vsync"},
                {"presentation_claim",false}});
        }
        paths.emplace_back(Object{{"association","renderthread_ipc_request_next_vsync"},
            {"application_frame",origin.evidence.at("application_frame")},{"render",d.proof(*draw)},
            {"request",d.proof(*request)},{"edges",std::move(edges)},
            {"pipeline_stages",std::move(stages)},
            {"presentation_claim",false}});
    }
    return paths;
}

Value ContentPathIndex::match_fence_window(const Value& frames,I start,I end,bool harmony,const ControlView& control) const {
    const auto& d=*data_;Array paths,markers,gaps;Value boundary;
    // Read-only endpoint facts for the selected boundary pair. They never
    // change the boundary, the matching or the frame selection; they only let
    // the scope assembly decide whether a single adjacent gap may be emitted.
    bool endpoints_adjacent=false,serial_continuous=false;std::string endpoint_display;
    I first_serial=-1,last_serial=-1;
    auto finish=[&](const char* status,const char* reason) {return Value(Object{{"status",status},{"reason",reason},
        {"boundary",boundary},{"paths",paths},{"markers",markers},{"gaps",gaps},
        {"endpoint_facts",Object{{"adjacent",endpoints_adjacent},{"continuous",serial_continuous},
            {"first_serial",first_serial},{"last_serial",last_serial},{"display",endpoint_display}}},
        {"analysis_scope_policy","matched_frame_bounds_only"},{"presentation_claim",false}});};
    const Function* first=nullptr;const Function* last=nullptr;const std::vector<const Function*>* stream=nullptr;
    for(const auto& group:d.wait_streams) {
        check(control);const auto& rows=group.second;
        auto a=std::lower_bound(rows.begin(),rows.end(),start,[](const Function* call,I stamp){return call->start()<stamp;});
        auto b=std::lower_bound(rows.begin(),rows.end(),end,[](const Function* call,I stamp){return call->start()<stamp;});
        if(a==rows.begin()||b==rows.begin())continue;--a;--b;
        if((a!=rows.begin()&&(*(a-1))->start()==(*a)->start())||(b!=rows.begin()&&(*(b-1))->start()==(*b)->start())||stream)
            return finish("ambiguous","fence_boundary_domain_ambiguous");
        first=*a;last=*b;stream=&rows;endpoint_display=std::to_string(group.first.second);
        endpoints_adjacent=(*a!=*b)&&std::next(a)==b;
        first_serial=capture((*a)->name(),R"(PresentFence_[0-9]+\s+([0-9]+))");
        last_serial=capture((*b)->name(),R"(PresentFence_[0-9]+\s+([0-9]+))");
        serial_continuous=first_serial>=0&&last_serial>=0&&last_serial==first_serial+1;
    }
    if(!stream)return finish("unavailable","fence_start_boundaries_not_observed");
    boundary=Object{{"start_ns",first->start()},{"end_ns",last->end()},{"basis","strict_predecessor_fence_start_to_last_end"},
        {"half_open",true},{"start_fence",d.proof(*first)},{"end_fence",d.proof(*last)}};
    for(const auto& entry:std::vector<std::pair<const Function*,const char*>>{{first,"start"},{last,"end"}}) {
        if(first==last&&std::string(entry.second)=="end")continue;
        auto p=d.proof(*entry.first);p["boundary_role"]=first==last?"start_end":entry.second;p["thread_role"]="present";
        markers.push_back(std::move(p));
    }
    struct Cycle {const Function* wait;const Function* composition;const Function* commit;};
    std::vector<Cycle> cycles;std::map<std::string,I> rejected;
    auto cycle_cursor=std::lower_bound(stream->begin(),stream->end(),first->start(),
        [](const Function* call,I stamp){return call->start()<stamp;});
    for(;cycle_cursor!=stream->end()&&(*cycle_cursor)->start()<=last->start();++cycle_cursor) {
        check(control);const auto* wait=*cycle_cursor;
        std::string reason;const auto cycle=d.cycle(*wait,0,std::max(wait->end(),wait->start()+1),rejected,&reason);
        if(!cycle.first||!cycle.second) {gaps.emplace_back(Object{{"reason",reason},{"fence",d.proof(*wait)}});continue;}
        cycles.push_back({wait,cycle.first,cycle.second});
        if(wait==first||wait==last) {
            auto p=d.proof(*cycle.first);p["boundary_role"]=first==last?"start_end_composition":wait==first?"start_composition":"end_composition";
            markers.push_back(std::move(p));
        }
    }
    if(cycles.empty())return finish("resolved","fence_composition_identity_unresolved");
    I earliest=start;for(const auto& frame:frames.items())earliest=std::min(earliest,field(frame,"start_ns").integer(start));
    const auto requests=request_vsync_paths(earliest,end,control);
    auto stage=[&](const Function& call,const char* role) {auto p=d.proof(call);p["role"]=role;
        p["process_id"]=d.pid(call.tid);p["association"]="matched_fence_frame";p["presentation_claim"]=false;return p;};
    for(const auto& frame:frames.items()) {
        check(control);const I tid=field(frame,"thread_id").integer(),a=field(frame,"start_ns").integer(),b=field(frame,"end_ns").integer();
        const I id=field(frame,"frame_identity").integer(-1);const Function* draw=nullptr;bool ambiguous=false;
        const auto draws=d.draw_ids.find({d.pid(tid),id});
        if(!harmony&&draws!=d.draw_ids.end())for(const auto* call:draws->second) {
                if(call->start()<a)continue;
                const auto origin=d.describe(*call,Array{});
                if(origin.application_tid!=tid||origin.application_start_ns!=a||origin.application_end_ns!=b)continue;
                if(draw&&draw!=call)ambiguous=true;draw=call;
            }
        if(!harmony&&(!draw||ambiguous))continue;
        const Value* request_path=nullptr;ambiguous=false;
        for(const auto& path:requests.items()) {
            const auto& app=field(path,"application_frame");
            if(d.pid(field(field(path,"request"),"thread_id").integer())!=d.pid(first->tid))continue;
            if(field(app,"thread_id").integer(-1)!=tid||field(app,"start_ns").integer(-1)!=a||field(app,"end_ns").integer(-1)!=b)continue;
            if(request_path)ambiguous=true;request_path=&path;
        }
        if(ambiguous){gaps.emplace_back(Object{{"reason","request_vsync_path_ambiguous"},{"application_frame",frame}});continue;}
        const Cycle* selected=nullptr;const Function* rs_main=nullptr;const Function* rs_render=nullptr;
        if(request_path) {
            const auto& request=field(*request_path,"request");
            const I request_end=field(request,"end_ns").integer(),pid=d.pid(field(request,"thread_id").integer());
            I next=-1;
            for(const auto& group:d.rs_mains)if(d.pid(group.first)==pid) {
                auto row=std::lower_bound(group.second.rows.begin(),group.second.rows.end(),request_end,
                    [](const Function* call,I stamp){return call->start()<stamp;});
                if(row==group.second.rows.end())continue;
                if(next<0||(*row)->start()<next){rs_main=*row;next=(*row)->start();ambiguous=false;}
                else if((*row)->start()==next&&rs_main!=*row)ambiguous=true;
            }
            const I vsync=rs_main?capture(rs_main->name(),R"(vsyncId:\s*([0-9]+))"):-1;
            if(rs_main&&!ambiguous&&vsync>=0)for(const auto& cycle:cycles)
                if(d.pid(cycle.commit->tid)==pid&&cycle.composition->start()>=rs_main->start()&&
                   capture(cycle.commit->name(),R"(vsyncId:\s*([0-9]+))")==vsync) {
                    if(selected&&selected->composition!=cycle.composition)ambiguous=true;selected=&cycle;
                }
            if(!selected||ambiguous) {
                gaps.emplace_back(Object{{"reason","request_next_rs_cycle_unresolved"},{"application_frame",frame}});continue;
            }
        } else {
            // Select the first actual composition after drawing globally in
            // this RS process, then require its Fence to lie in the bracket.
            // Do not skip an earlier out-of-window task to force a match.
            const Function* next=nullptr;const I ready=draw?draw->end():b;
            for(const auto& group:d.compositions)if(d.pid(group.first)==d.pid(first->tid)) {
                auto row=std::upper_bound(group.second.rows.begin(),group.second.rows.end(),ready,
                    [](I stamp,const Function* call){return stamp<call->start();});
                if(row==group.second.rows.end())continue;
                if(!next||(*row)->start()<next->start()){next=*row;ambiguous=false;}
                else if((*row)->start()==next->start()&&next!=*row)ambiguous=true;
            }
            if(!ambiguous)for(const auto& cycle:cycles)if(cycle.composition==next) {
                if(selected&&selected->wait!=cycle.wait)ambiguous=true;selected=&cycle;
            }
            if(!selected||ambiguous)continue;
        }
        if(harmony||request_path) {
            const I vsync=capture(selected->commit->name(),R"(vsyncId:\s*([0-9]+))");
            const auto mains=d.rs_main_ids.find({d.pid(selected->commit->tid),vsync});
            if(mains!=d.rs_main_ids.end())for(const auto* call:mains->second)
                if(call->start()<=selected->composition->start()) {
                    if(rs_main&&rs_main!=call)ambiguous=true;rs_main=call;
                }
            const auto renders=d.rs_render_ids.find({d.pid(selected->commit->tid),vsync});
            if(renders!=d.rs_render_ids.end())for(const auto* call:renders->second)
                if(rs_main&&call->start()>=rs_main->start()&&call->start()<selected->composition->end()) {
                    if(rs_render&&rs_render!=call)ambiguous=true;rs_render=call;
                }
            if(!rs_main||!rs_render||ambiguous) {
                gaps.emplace_back(Object{{"reason","same_vsync_rs_pipeline_unresolved"},{"application_frame",frame}});continue;
            }
        }
        Value app_stage=frame;app_stage["role"]="application";app_stage["association"]="matched_application_frame";
        Array stages{app_stage};if(draw&&!harmony)stages.push_back(stage(*draw,"render"));
        if(harmony){stages.push_back(stage(*rs_main,"rs_main"));stages.push_back(stage(*rs_render,"rs_render"));}
        stages.push_back(stage(*selected->composition,"composition"));
        Value path=Object{{"association","fence_frame_pipeline"},{"application_frame",frame},
            {"matching_method",request_path?"request_next_rs_vsync":"first_composition_after_draw_end"},
            {"pipeline_stages",std::move(stages)},{"composition",d.proof(*selected->composition)},
            {"present_fence",d.proof(*selected->wait)},{"presentation_claim",false}};
        if(request_path){path["request"]=field(*request_path,"request");path["edges"]=field(*request_path,"edges");}
        if(rs_main)path["rs_main"]=d.proof(*rs_main);
        if(rs_render)path["rs_render"]=d.proof(*rs_render);
        if(draw)path["render"]=d.proof(*draw);
        paths.push_back(std::move(path));
    }
    return finish("resolved",paths.empty()?"no_application_frame_in_fence_bracket":"matched_fence_frame_pipelines");
}

std::vector<ContentProducer> ContentPathIndex::link_wait(const facts::Function& wait,I lower,
        I end,const std::string& application,const std::set<I>& confirmed_application_pids,
        std::map<std::string,I>& rejected,const ControlView& control,std::string* failure) const {
    std::vector<ContentProducer> result;
    const auto fail=[&](const char* reason) {
        if(failure)*failure=reason;return std::vector<ContentProducer>{};
    };
    const auto& d=*data_;
    const auto context=d.cycle(wait,lower,end,rejected,failure);
    const auto* composition=context.first;const auto* commit=context.second;
    if(!composition||!commit)return result;
    const I cycle=capture(commit->name(),R"(now:\s*([0-9]+))");
    if(cycle<0)return fail("commit_cycle_identity_unavailable");
    std::set<std::tuple<I,I,I,I,I,I>> seen;
    const auto acquisitions=d.acquisition_cycles.find(cycle);
    if(acquisitions==d.acquisition_cycles.end())return fail("rs_acquisition_for_commit_cycle_unavailable");
    for(const auto* acquired:acquisitions->second) {
        const auto& acquisition=*acquired;
        check(control);
        if(acquisition.cycle!=cycle||d.pid(acquisition.call->tid)!=d.pid(commit->tid)||acquisition.call->start()>=commit->start()) {
            ++rejected["acquisition_process_or_cycle_context_mismatch"];continue;
        }
        const Flush* selected=nullptr;
        const auto flushes=d.flush_ids.find({d.pid(acquisition.call->tid),acquisition.queue,acquisition.sequence});
        if(flushes!=d.flush_ids.end()) {
            auto cursor=std::lower_bound(flushes->second.begin(),flushes->second.end(),acquisition.call->start(),
                [](const auto* flush,I stamp){return flush->call->start()<stamp;});
            if(cursor!=flushes->second.begin()){--cursor;if((*cursor)->call->start()>=lower)selected=*cursor;}
        }
        const auto commit_name=perfsage::hitrace_name(commit->name());
        if(!selected){++rejected["queue_sequence_flush_generation_unavailable_in_lookback"];continue;}
        if(selected->name.empty()){++rejected["flush_surface_identity_unavailable"];continue;}
        if(commit_name.find("Names:"+selected->name+",zorder:")==std::string_view::npos&&
             commit_name.find(","+selected->name+",zorder:")==std::string_view::npos&&
             !d.node_in_batch(acquisition,*composition,control)) {
            ++rejected["surface_not_confirmed_in_commit_batch"];continue;
        }
        Array edges;std::string failure_text;
        const auto* producer=d.producer(selected->call->tid,selected->call->start(),edges,control,&failure_text);
        if(!producer){++rejected[failure_text];continue;}
        if(producer->start()<lower||producer->start()>=end){++rejected["producer_outside_analysis_lookback"];continue;}
        auto linked=d.describe(*producer,std::move(edges));
        if(linked.pid<=0){++rejected["producer_process_identity_unavailable"];continue;}
        const auto* callback=d.enclosing(d.callbacks,producer->tid,producer->start());
        const auto* app=d.store->thread_name(linked.pid);
        const auto packages=d.application_packages.find(linked.pid);
        const bool exact_package=packages!=d.application_packages.end()&&packages->second.size()==1&&packages->second.count(application);
        const bool package_filter=application.find('.')!=std::string::npos&&
            std::all_of(application.begin(),application.end(),[](unsigned char c){return std::isalnum(c)||c=='.'||c=='_';});
        const bool confirmed_process=!package_filter&&confirmed_application_pids.size()==1&&confirmed_application_pids.count(linked.pid);
        if(!application.empty()&&!confirmed_process&&(!callback||callback_package(*callback)!=application)&&
            (!app||*app!=application)&&!exact_package){++rejected["application_identity_not_confirmed"];continue;}
        if(!seen.emplace(linked.tid,linked.start_ns,linked.end_ns,selected->queue,
            selected->sequence,selected->call->start()).second)continue;
        linked.evidence["flush"]=d.proof(*selected->call);linked.evidence["acquire"]=d.proof(*acquisition.call);
        if(acquisition.queue_call)linked.evidence["acquire_queue"]=d.proof(*acquisition.queue_call);
        linked.evidence["queue_id"]=selected->queue;linked.evidence["buffer_sequence"]=selected->sequence;
        linked.evidence["submission_generation_ns"]=selected->call->start();
        linked.evidence["composition"]=d.proof(*composition);linked.evidence["commit"]=d.proof(*commit);
        linked.evidence["composition_context"]=has(*composition,"CommitLayers ")?"commit_layers_scope":"process_composer_scope";
        linked.evidence["present_fence"]=d.proof(wait);linked.evidence["surface_name"]=selected->name;
        linked.evidence["association"]="binder_queue_sequence_cycle_batch";
        linked.evidence["application_identity_basis"]=confirmed_process?"selected_frame_recorded_process":"recorded_package_or_process_name";
        linked.evidence["submission_witness"]="consumer_acquired";
        const auto presented=d.presentation(acquisition,*selected->call,*composition,*commit,wait,control);
        if(!presented.null()) {
            linked.evidence["presentation"]=presented;
            linked.evidence["presentation_claim"]=true;
        }
        if(!acquisition.node.empty()) {
            linked.evidence["consumer_node"]=Object{{"node_id",acquisition.node},{"parent_node_id",acquisition.parent},
                {"source",d.proof(*acquisition.call)},{"status","acquired_node_observed"}};
            const auto group=d.node_draws.find({d.pid(acquisition.call->tid),acquisition.node});
            Array work;
            if(group!=d.node_draws.end())for(auto cursor=std::lower_bound(group->second.begin(),group->second.end(),acquisition.call->start(),
                [](const auto* row,I stamp){return row->start()<stamp;});cursor!=group->second.end()&&(*cursor)->start()<commit->start();++cursor) {
                const auto* draw=*cursor;check(control);
                const auto* render=d.enclosing(d.rs_renders,draw->tid,draw->start(),true);
                if(!render||draw->end()>render->end())continue;
                static const std::regex vsync(R"(vsyncId:\s*([0-9]+))");
                const auto identity=[](const Function& f){
                    const auto name=perfsage::hitrace_name(f.name());std::match_results<std::string_view::const_iterator> m;
                    return std::regex_search(name.begin(),name.end(),m,vsync)?m[1].str():std::string();
                };
                if(identity(*render).empty()||identity(*render)!=identity(*commit))continue;
                work.push_back(d.proof(*draw));
            }
            if(!work.empty())linked.evidence["consumer_node"]["render_work"]=std::move(work);
        }
        linked.evidence["gaps"]=Array{"target_operation_visibility_unresolved","per_buffer_presentation_unresolved"};
        result.push_back(std::move(linked));
    }
    std::stable_sort(result.begin(),result.end(),[](const auto& a,const auto& b){return std::tie(a.start_ns,a.tid)<std::tie(b.start_ns,b.tid);});
    return result;
}

std::vector<ContentProducer> ContentPathIndex::reverse_fence(I start,I end,I lookback,
        const std::string& application,const ControlView& control,Value* diagnostics,
        const std::set<I>& confirmed_application_pids) const {
    check(control);std::vector<ContentProducer> result;
    std::map<std::string,I> rejected;
    const auto finish=[&](const char* reason) {
        if(diagnostics) {
            Object counts;for(const auto& row:rejected)counts[row.first]=row.second;
            *diagnostics=Object{{"schema","guest-rs-link-audit/1"},
                {"status",result.empty()?"unresolved":"linked"},{"reason",reason},
                {"linked_producer_count",I(result.size())},{"rejected_candidates",std::move(counts)},
                {"start_ns",start},{"end_ns",end},{"lookback_ns",lookback},
                {"application_filter",application},{"presentation_claim",false},
                {"absence_proven",false}};
        }
        return std::move(result);
    };
    if(start<0||end<=start||lookback<0)return finish("invalid_analysis_range");
    const auto& d=*data_;const I lower=start>lookback?start-lookback:0;
    std::string failure;
    const auto* wait=d.selected_wait(start,end,&failure);
    if(!wait)return finish(failure.c_str());
    result=link_wait(*wait,lower,end,application,confirmed_application_pids,rejected,control,&failure);
    if(!failure.empty())return finish(failure.c_str());
    return finish(result.empty()?"no_proven_producer_for_selected_batch":"buffer_producers_linked");
}

Value ContentPathIndex::fence_stages(I start,I end,I lookback,bool harmony,const ControlView& control) const {
    check(control);Array stages,gaps;std::string failure;Value wait_proof;
    const auto finish=[&]() {return Value(Object{{"stages",stages},{"gaps",gaps},
        {"status",stages.empty()?"unresolved":gaps.empty()?"linked":"partial"},
        {"reason",failure},{"application_association","unresolved"},{"presentation_claim",false},
        {"present_fence_wait",wait_proof}});};
    if(start<0||end<=start||lookback<0){failure="invalid_analysis_range";return finish();}
    const auto& d=*data_;const I lower=start>lookback?start-lookback:0;
    const auto* wait=d.selected_wait(start,end,&failure);if(!wait)return finish();
    wait_proof=d.proof(*wait);
    if(const auto* name=d.store->thread_name(wait->tid))wait_proof["thread_name"]=*name;
    std::map<std::string,I> rejected;
    const auto context=d.cycle(*wait,lower,end,rejected,&failure);
    const auto* composition=context.first;const auto* commit=context.second;
    if(!composition||!commit)return finish();
    auto add=[&](const Function& call,const char* role,const char* association) {
        auto stage=d.proof(call);stage["role"]=role;stage["association"]=association;
        stage["process_id"]=d.pid(call.tid);stage["presentation_claim"]=false;
        stages.push_back(std::move(stage));
    };
    add(*composition,"composition","present_fence_key_and_call_context");
    if(harmony) {
        const I vsync=capture(commit->name(),R"(vsyncId:\s*([0-9]+))");
        const auto select=[&](const auto& groups,const char* role,I earliest)->const Function* {
            const Function* selected=nullptr;bool ambiguous=false;
            if(vsync>=0)for(const auto& group:groups) {
                if(d.pid(group.first)!=d.pid(commit->tid))continue;
                auto cursor=std::lower_bound(group.second.rows.begin(),group.second.rows.end(),std::max(lower,earliest),
                    [](const Function* call,I stamp){return call->start()<stamp;});
                for(;cursor!=group.second.rows.end()&&(*cursor)->start()<commit->start();++cursor) {
                    check(control);const auto* call=*cursor;
                    if(call->end()>commit->start()||capture(call->name(),R"(vsyncId:\s*([0-9]+))")!=vsync)continue;
                    if(selected)ambiguous=true;else selected=call;
                }
            }
            if(selected&&!ambiguous){add(*selected,role,"same_rs_process_unique_vsync_cycle");return selected;}
            gaps.emplace_back(Object{{"role",role},{"reason",ambiguous?"rs_cycle_ambiguous":
                vsync<0?"commit_vsync_identity_missing":"rs_cycle_not_observed"}});
            return nullptr;
        };
        const auto* main=select(d.rs_mains,"rs_main",lower);
        select(d.rs_renders,"rs_render",main?main->start():lower);
    }
    return finish();
}

void ContentPathIndex::window_preview_seeds(I application_tid,const Value& decision,
        I start,I end,std::size_t limit,WindowPreviewSeeds& out,const ControlView& control) const {
    check(control);if(start<0||end<=start||!limit)return;
    const auto& d=*data_;const I application_pid=d.pid(application_tid);
    std::set<I> context;
    for(const auto* family:{"pipeline_stages","fence_markers"})
        if(const auto* rows=std::get_if<Array>(&field(decision,family).data))for(const auto& row:*rows) {
            const I tid=field(row,"thread_id").integer(-1);
            if(tid>0)context.insert(tid);
        }
    const auto collect=[&](const FunctionIndex& index,I tid,const char* role) {
        check(control);
        const auto it=std::upper_bound(index.prefix_end.begin(),index.prefix_end.end(),start);
        std::size_t position=std::size_t(it-index.prefix_end.begin());
        if(position>=index.rows.size()||index.rows[position]->start()>=end)return;
        if(!out.calls_by_thread.count(tid)&&out.calls_by_thread.size()>=8) {out.threads_truncated=true;return;}
        auto& calls=out.calls_by_thread[tid];
        const auto& functions=d.store->function_rows(tid);
        for(;position<index.rows.size()&&index.rows[position]->start()<end;++position) {
            if((position&255u)==0)check(control);
            const auto* fn=index.rows[position];if(fn->end()<=start)continue;
            const I call=I(fn-functions.data());
            if(std::find(calls.begin(),calls.end(),call)!=calls.end())continue;
            if(calls.size()>=limit){out.calls_truncated[tid]=true;break;}
            calls.push_back(call);out.roles_by_thread[tid]=role;
        }
    };
    for(const auto tid:context) {
        for(const auto* groups:{&d.compositions,&d.commits,&d.rs_mains,&d.rs_renders}) {
            const auto found=groups->find(tid);
            if(found!=groups->end())collect(found->second,tid,"context");
        }
    }
    // A same-process recorded DrawFrames is a renderer observation even if
    // its comm is not literally RenderThread. It is never token-bound here.
    if(application_pid>0)for(const auto& group:d.draws) {
        check(control);if(d.pid(group.first)==application_pid)collect(group.second,group.first,"render");
    }
    check(control);
}

I bounded_window_preview_limit(I period) noexcept {
    return period>0?(period>100000000/3?I(100000000):period*3):I(0);
}
I bounded_window_preview_lower(const facts::Store& store,I start,I period) noexcept {
    return std::max(store.first,start-std::min(start,bounded_window_preview_limit(period)));
}

Value collect_content_preview_seeds(const facts::Store& store,const Value& paths,
        const std::string& source,I start,I end,std::size_t limit,WindowPreviewSeeds& out,
        const ControlView& control,I display_lower_ns) {
    check(control);Array gaps;I missing=0,omitted=0;
    const auto gap=[&](I tid,const char* reason){++missing;if(gaps.size()<16)gaps.emplace_back(Object{{"thread_id",tid},{"reason",reason}});};
    const auto kind=field(store.metadata,"source_ref_kind").text()=="sqlite_row_id"?"sqlite_row_id":"thread_function_index";
    if(source.empty()||start<0||end<=start||!limit)return Object{{"status","unavailable"},{"reason","preview_source_or_range_invalid"}};
    const auto* path_rows=std::get_if<Array>(&paths.data);
    if(path_rows)for(const auto& path:*path_rows) {
        check(control);const auto declared=field(path,"source_id").text();
        if(!declared.empty()&&declared!=source){gap(-1,"content_source_mismatch");continue;}
        const auto& producer=field(path,"producer");
        const I submitted=field(producer,"start_ns").integer(-1);
        const auto& fence=field(path,"present_fence");
        const bool prior_linked=display_lower_ns>=0&&display_lower_ns<=start&&submitted<start&&
            field(producer,"end_ns").integer(-1)<=start&&field(producer,"end_ns").integer(-1)>display_lower_ns&&
            field(path,"association").text()=="binder_queue_sequence_cycle_batch"&&
            field(path,"submission_witness").text()=="consumer_acquired"&&
            field(path,"queue_id").integer(-1)>=0&&field(path,"buffer_sequence").integer(-1)>=0&&
            field(fence,"start_ns").integer(end)<end&&field(fence,"end_ns").integer(-1)>start&&
            std::get_if<bool>(&field(fence,"closed").data)&&std::get<bool>(field(fence,"closed").data);
        if(submitted<0||submitted>=end||(submitted<start&&!prior_linked))continue;
        const I visible_start=prior_linked?display_lower_ns:start;
        for(const auto* role:{"producer","task","flush","acquire","acquire_queue","composition","commit","present_fence","render"}) {
            const auto& proof=field(path,role);if(proof.null())continue;
            const I tid=field(proof,"thread_id").integer(-1),index=field(proof,"source_call_index").integer(-1);
            if(!field(proof,"source_id").text().empty()&&field(proof,"source_id").text()!=source){gap(tid,"content_call_source_mismatch");continue;}
            if(field(proof,"source_context").text()!="containing_native_source"||field(proof,"refkind").text()!=kind||tid<=0||index<0) {gap(tid,"content_call_identity_unavailable");continue;}
            const auto& calls=store.function_rows(tid);
            if(std::size_t(index)>=calls.size()){gap(tid,"content_call_index_unavailable");continue;}
            const auto& fn=calls[std::size_t(index)];
            if(fn.tid!=tid||fn.line!=field(proof,"source_line").integer(-1)||
                fn.start()!=field(proof,"start_ns").integer(-1)||fn.end()!=field(proof,"end_ns").integer(-1)) {gap(tid,"content_call_identity_conflict");continue;}
            if(fn.start()>=end||fn.end()<=visible_start)continue;
            if(!out.roles_by_thread.count(tid)&&out.roles_by_thread.size()>=8){out.threads_truncated=true;++omitted;continue;}
            auto& selected=out.calls_by_thread[tid];
            if(std::find(selected.begin(),selected.end(),index)!=selected.end())continue;
            if(selected.size()>=limit){out.calls_truncated[tid]=true;++omitted;continue;}
            selected.push_back(index);
            const std::string name=role;
            if(!out.roles_by_thread.count(tid))out.roles_by_thread[tid]=name=="producer"||name=="task"?"content_producer":
                name=="composition"||name=="commit"?"composition":name=="present_fence"?"present":"content_submission";
        }
    }
    Array threads;for(const auto& thread:out.roles_by_thread)threads.emplace_back(thread.first);
    return Object{{"schema","native-content-preview-seeds/1"},{"status",missing||omitted?"partial":"observed"},
        {"source_id",source},{"start_ns",start},{"end_ns",end},{"thread_budget",8},{"call_budget",I(limit)},
        {"selected_thread_ids",std::move(threads)},{"unavailable_proof_count",missing},{"omitted_proof_count",omitted},
        {"gaps",std::move(gaps)},{"presentation_claim",false}};
}

Value ContentPathIndex::queue_generations(I start,I end,std::size_t limit,const ControlView& control) const {
    check(control);
    const auto& d=*data_;
    // Deterministic time merge of the already parsed rows: flushes and acquires
    // share one ordered stream so a later flush can never starve an acquire.
    std::vector<std::pair<I,std::tuple<int,I,I,I,const Function*,const std::string*>>> ordered;
    auto flush=std::lower_bound(d.flushes.begin(),d.flushes.end(),start,
        [](const Flush& row,I stamp){return row.call->start()<stamp;});
    for(;flush!=d.flushes.end()&&flush->call->start()<end;++flush) {
        check(control);
        ordered.emplace_back(flush->call->start(),std::make_tuple(0,flush->queue,flush->sequence,flush->call->line,
            flush->call,&flush->name));
    }
    auto acquired=std::lower_bound(d.acquired.begin(),d.acquired.end(),start,
        [](const Acquired& row,I stamp){return row.call->start()<stamp;});
    for(;acquired!=d.acquired.end()&&acquired->call->start()<end;++acquired) {
        check(control);
        ordered.emplace_back(acquired->call->start(),std::make_tuple(1,acquired->queue,acquired->sequence,
            acquired->call->line,acquired->call,&acquired->node));
    }
    std::stable_sort(ordered.begin(),ordered.end(),[](const auto& a,const auto& b){return a.first<b.first;});
    Array rows;bool truncated=false;I emitted=0;
    for(const auto& item:ordered) {
        const auto& [kind,queue,sequence,line,call,name]=item.second;
        if(emitted>=I(limit)){truncated=true;break;}
        const auto pid=d.pid(call->tid);
        const auto anchor=d.queue_first_row.find({pid,queue});
        rows.push_back(Object{{"kind",kind?"acquired":"submitted"},{"queue_id",std::to_string(queue)},
            {"sequence",std::to_string(sequence)},{"time_ns",call->start()},
            {"thread_id",call->tid},{"process_id",pid},
            {"source_line",line},{"node",*name},
            {"instance_anchor",anchor==d.queue_first_row.end()?Value():Value(std::to_string(anchor->second))}});
        ++emitted;
    }
    return Object{{"status",rows.empty()?"unavailable":"observed"},
        {"rows",std::move(rows)},{"truncated",truncated},
        {"dropped_unknown",truncated?Value():Value(true)}};
}
Value ContentPathIndex::flush_candidates(I queue,I sequence,I start,I end,
        std::size_t limit,const ControlView& control) const {
    check(control);
    const auto& d=*data_;
    Array rows;I count=0;bool truncated=false;
    const auto found=d.flushes_by_resource.find({queue,sequence});
    if(found!=d.flushes_by_resource.end()) {        const auto& flushes=found->second;
        auto cursor=std::lower_bound(flushes.begin(),flushes.end(),start,
            [](const Flush* flush,I stamp){return flush->call->start()<stamp;});
        for(;cursor!=flushes.end()&&(*cursor)->call->start()<end;++cursor) {
            check(control);++count;
            if(rows.size()>=limit){truncated=true;continue;}
            const auto* call=(*cursor)->call;
            rows.push_back(Object{{"queue_id",std::to_string(queue)},
                {"sequence",std::to_string(sequence)},{"time_ns",call->start()},
                {"thread_id",call->tid},{"process_id",d.pid(call->tid)},
                {"source_line",call->line},{"node",(*cursor)->name}});
        }
    }
    // count is exact even when only the first rows are materialized: callers
    // decide uniqueness from the source-wide count, never from the window.
    return Object{{"status",count?"observed":"unavailable"},{"count",count},
        {"rows",std::move(rows)},{"truncated",truncated}};
}
Value ContentPathIndex::commit_facts(I start,I end,std::size_t limit,
        const ControlView& control) const {
    check(control);
    const auto& d=*data_;
    const auto index=d.commit_window(control);
    std::size_t first=static_cast<std::size_t>(
        std::lower_bound(index->starts.begin(),index->starts.end(),start)-index->starts.begin());
    std::size_t examined=0;
    std::vector<const Function*> commits;
    const std::size_t cap=limit+1;
    if(start<end) {
        std::size_t nodes=0;
        // Long commits that begin before the window are found by the max-end tree.
        std::function<void(std::size_t,std::size_t,std::size_t)> collect_backward;
        collect_backward=[&](std::size_t node,std::size_t left,std::size_t right) {
            if((++nodes&255u)==0)check(control);
            if(left>=first||commits.size()>=cap||index->tree[node]<=start)return;
            if(right-left==1) {
                ++examined;
                if(left<index->rows.size())commits.push_back(index->rows[left]);
                return;
            }
            const auto middle=(left+right)/2;
            collect_backward(node*2,left,middle);
            collect_backward(node*2+1,middle,right);
        };
        if(!index->rows.empty())collect_backward(1,0,index->tree.size()/2);
        for(std::size_t position=first;position<index->rows.size()&&commits.size()<cap;++position) {
            if((position&255u)==0)check(control);
            if(index->starts[position]>=end)break;
            ++examined;
            if(index->ends[position]<=start)continue;
            commits.push_back(index->rows[position]);
        }
    }
    const bool truncated=commits.size()>limit;
    if(truncated)commits.resize(limit);
    const auto trim=[](std::string value) {
        const auto first=value.find_first_not_of(" \t\r\n");
        if(first==std::string::npos)return std::string();
        const auto last=value.find_last_not_of(" \t\r\n");
        return value.substr(first,last-first+1);
    };
    Array rows;
    for(const auto* commit:commits) {
        check(control);
        const auto semantic=perfsage::hitrace_name(commit->name());
        const I declared=capture(semantic,R"(size:\s*([0-9]+))");
        const I now=capture(semantic,R"(now:\s*([0-9]+))");
        const I vsync=capture(semantic,R"(vsyncId:\s*([0-9]+))");
        std::vector<std::pair<std::string,I>> layers;
        bool malformed=false,has_names=false,zorder_missing=false;
        const auto names_pos=semantic.find("Names:");
        if(names_pos!=std::string_view::npos) {
            has_names=true;
            std::string_view body=semantic.substr(names_pos+6);
            std::vector<std::string> tokens;
            std::size_t begin=0;
            while(begin<=body.size()) {
                const auto comma=body.find(',',begin);
                const auto stop=comma==std::string_view::npos?body.size():comma;
                tokens.emplace_back(trim(std::string(body.substr(begin,stop-begin))));
                if(comma==std::string_view::npos)break;
                begin=comma+1;
            }
            std::size_t index=0;
            while(index<tokens.size()) {
                // A trailing empty token is the normal list terminator.
                if(tokens[index].empty()&&index+1==tokens.size())break;
                if(index+1>=tokens.size()){malformed=true;break;}
                const auto& zorder=tokens[index+1];
                if(zorder.rfind("zorder:",0)!=0){malformed=true;break;}
                auto digits=zorder.substr(7);
                const auto first=digits.find_first_not_of(" \t");
                if(first==std::string::npos){zorder_missing=true;malformed=true;break;}
                digits=digits.substr(first);
                I value=0;
                const auto parsed=std::from_chars(digits.data(),digits.data()+digits.size(),value);
                if(parsed.ec!=std::errc{}||parsed.ptr!=digits.data()+digits.size()){malformed=true;break;}
                layers.emplace_back(tokens[index],value);
                index+=2;
            }
        }
        const I parsed_layers=I(layers.size());
        const bool names_truncated=declared>=0&&parsed_layers<declared;
        const bool names_count_matches=declared>=0&&parsed_layers==declared;
        std::map<std::string,I> name_counts;
        for(const auto& layer:layers)if(!layer.first.empty())++name_counts[layer.first];
        bool empty_name=false,duplicate_name=false;
        for(const auto& layer:layers) {
            if(layer.first.empty())empty_name=true;
            else if(name_counts[layer.first]>1)duplicate_name=true;
        }
        const bool names_complete=has_names&&!malformed&&!empty_name&&names_count_matches;
        Array layer_rows;
        for(const auto& layer:layers) {
            const bool duplicate=!layer.first.empty()&&name_counts[layer.first]>1;
            layer_rows.push_back(Object{{"surface_name",layer.first.empty()?Value():Value(layer.first)},
                {"zorder",integer_or_null(layer.second)},{"queue_id",Value()},{"node_id",Value()},
                {"identity_status",layer.first.empty()?"unresolved":duplicate?"ambiguous":"candidate"}});
        }
        std::string reason="commit_layer_names_complete_identity_not_stable";
        if(!has_names)reason="commit_layer_names_not_collected";
        else if(malformed)reason=zorder_missing?"commit_layer_zorder_missing":"commit_layer_names_malformed";
        else if(empty_name)reason="commit_layer_names_empty_candidate";
        else if(names_truncated)reason="commit_layer_names_truncated";
        else if(declared<0)reason="commit_declared_size_not_collected";
        else if(duplicate_name)reason="commit_duplicate_layer_name_candidates";
        rows.push_back(Object{{"thread_id",commit->tid},{"source_line",commit->line},
            {"commit_start_ns",commit->start()},{"commit_end_ns",commit->end()},
            {"vsync_id",integer_or_null(vsync)},{"now_ns",integer_or_null(now)},
            {"declared_size",integer_or_null(declared)},{"parsed_layer_count",parsed_layers},
            {"names_truncated",names_truncated},{"names_count_matches_size",names_count_matches},
            // A complete names list is still only a candidate list: names are not
            // stable layer identities, so absence/truncation cannot prove that a
            // layer did not change generation.
            {"names_complete",names_complete},{"layer_identity_complete",false},
            {"layers",std::move(layer_rows)},{"status","partial"},{"reason",reason}});
    }
    check(control);
    return Object{{"status",rows.empty()?"unavailable":"observed"},{"rows",std::move(rows)},
        {"truncated",truncated},{"limit",static_cast<I>(limit)},
        {"scan",Object{{"strategy","start_sorted_max_end_tree"},
            {"index_rows",static_cast<I>(index->rows.size())},
            {"rows_examined",static_cast<I>(examined)}}}};
}
/*
 * fence_wait_pairs: enumerate the real adjacent wait pairs of one display
 * stream inside the window. A multi-period window is many pairs, never one
 * bracket-wide interval, and every pair carries source-stable row anchors.
 */
Value ContentPathIndex::fence_wait_pairs(I start,I end,std::size_t limit,const ControlView& control) const {
    check(control);
    const auto& d=*data_;
    Array pairs;bool truncated=false,full=false;
    for(const auto& group:d.wait_streams) {
        if(full)break;
        const std::string display=std::to_string(group.first.second);
        const auto& rows=group.second;
        auto cursor=std::lower_bound(rows.begin(),rows.end(),start,
            [](const Function* call,I stamp){return call->start()<stamp;});
        if(cursor!=rows.begin())--cursor;
        for(;cursor!=rows.end()&&(*cursor)->start()<end;++cursor) {
            check(control);
            if(full)break;
            const auto next=std::next(cursor);
            if(next==rows.end()||(*next)->start()>=end)continue;
            const I from_serial=capture((*cursor)->name(),R"(PresentFence_[0-9]+\s+([0-9]+))");
            const I to_serial=capture((*next)->name(),R"(PresentFence_[0-9]+\s+([0-9]+))");
            if(from_serial<0||to_serial!=from_serial+1)continue;
            // Only a real adjacent pair can exceed the cap; a non-pair must not
            // report truncation for observations it would never emit.
            if(pairs.size()>=limit){truncated=true;full=true;break;}
            pairs.push_back(Object{{"display",display},
                {"from_serial",from_serial},{"to_serial",to_serial},
                {"from_start_ns",(*cursor)->start()},{"from_end_ns",(*cursor)->end()},
                {"to_end_ns",(*next)->end()},
                {"from_row",(*cursor)->line},{"to_row",(*next)->line}});
        }
    }
    return Object{{"status",pairs.empty()?"unavailable":"observed"},
        {"rows",std::move(pairs)},{"truncated",truncated}};
}
Value ContentPathIndex::rs_shader_cache_work(const facts::Array& transactions,const ControlView& control) const {
    const auto& d=*data_;
    Array work;
    std::set<std::tuple<I,I,I>> seen;
    for(const auto& transaction:transactions) {
        check(control);
        if(field(transaction,"selection_status").text()!="ordered_selection_observed")continue;
        const I tid=field(transaction,"rs_thread_id").integer(-1);
        const I start=field(transaction,"rs_command_start_ns").integer(-1);
        const I end=field(transaction,"rs_command_end_ns").integer(-1);
        const I pid=d.pid(tid);
        if(pid<=0||start<0||end<=start)continue;
        const auto* main=d.enclosing(d.rs_mains,tid,start,true);
        if(!main||end>main->end())continue;
        const I vsync=capture(main->name(),R"(vsyncId:\s*([0-9]+))");
        const auto renders=d.rs_render_ids.find({pid,vsync});
        if(renders==d.rs_render_ids.end()||renders->second.size()!=1)continue;
        const auto* render=renders->second.front();
        if(render->start()<end||!seen.emplace(render->tid,render->start(),render->end()).second)continue;
        const auto& functions=d.store->function_rows(render->tid);
        for(auto call=std::lower_bound(functions.begin(),functions.end(),render->start(),
                [](const Function& f,I stamp){return f.start()<stamp;});
                call!=functions.end()&&call->start()<render->end();++call) {
            if(!usable(*call)||call->end()>render->end())continue;
            const auto name=perfsage::hitrace_name(call->name());
            if(name=="shader_cache: load/compile shaders, use_cache:0"||
               name=="shader_cache: load/compile shaders, use_cache:1")
                work.emplace_back(Object{{"thread_id",call->tid},{"start_ns",call->start()},{"end_ns",call->end()},
                    {"source_line",call->line},{"rs_vsync_id",vsync}});
        }
    }
    return work;
}

Value ContentPathIndex::observe(I pid,I start,I end,const ControlView& control,I presentation_end) const {
    check(control);Array paths;const auto& d=*data_;std::set<std::tuple<I,I,I,std::string>> seen;
    const I horizon=presentation_end>=end?presentation_end:end;
    if(pid>0&&start>=0&&end>start)for(const auto& group:d.producers)if(d.pid(group.first)==pid) {
        const auto& rows=group.second.rows;
        auto cursor=std::lower_bound(rows.begin(),rows.end(),start,
            [](const Function* f,I stamp){return f->start()<stamp;});
        for(;cursor!=rows.end()&&(*cursor)->start()<end;++cursor) {
            check(control);auto producer=d.describe(**cursor,{});
            const auto path=field(producer.evidence,"path").text();
            if(path!="surfaceview_blast"&&path!="renderthread_self_driven"&&path!="native_egl")continue;
            if(!seen.emplace(producer.tid,(*cursor)->start(),(*cursor)->end(),path).second)continue;
            paths.push_back(std::move(producer.evidence));
        }
    }
    // PresentFence waits inside the same scope are the observable batch
    // endpoints. Reuse the Fence-window chain per wait, then attach a batch
    // only to the submission whose QueueBuffer function it actually reached.
    // This adds batch evidence; per-buffer timely presentation stays unclaimed.
    if(d.application_pid<=0&&pid>0&&start>=0&&end>start&&!paths.empty()) {
        // A submission can sit in a callback that started just before the
        // scope; bound the chain by the earliest enclosing task, not by the
        // scope start, so an in-scope QueueBuffer is not rejected.
        I lower=start;
        for(const auto& path:paths) {
            const I task_start=field(field(path,"task"),"start_ns").integer(-1);
            if(task_start>=0&&task_start<lower)lower=task_start;
        }
        std::vector<const Function*> waits;std::set<std::pair<I,I>> seen_waits;
        const auto first=std::upper_bound(d.wait_prefix_end.begin(),d.wait_prefix_end.end(),start);
        for(std::size_t i=std::size_t(first-d.wait_prefix_end.begin());i<d.waits.size();++i) {
            const auto* row=d.waits[i];if(row->start()>=horizon)break;if(row->end()<=start)continue;
            const auto key=std::make_pair(capture(row->name(),R"(PresentFence_([0-9]+))"),
                capture(row->name(),R"(PresentFence_[0-9]+\s+([0-9]+))"));
            if(key.first<0||key.second<0||!seen_waits.insert(key).second)continue;
            waits.push_back(row);
        }
        // 64 fences cover more than half a second at 120 Hz; keep one scope's
        // association work bounded instead of turning it into a full scan.
        constexpr std::size_t max_fence_links=64;
        if(waits.size()>max_fence_links)waits.resize(max_fence_links);
        std::map<std::string,I> rejected;
        for(const auto* wait:waits) {
            check(control);std::string failure;
            auto linked=link_wait(*wait,lower,horizon,"",{},rejected,control,&failure);
            if(!failure.empty())continue;
            for(auto& row:linked) {
                check(control);if(row.pid!=pid)continue;
                const auto& produced=field(row.evidence,"producer");
                const I producer_tid=field(produced,"thread_id").integer(-1);
                const I producer_start=field(produced,"start_ns").integer(-1);
                const I producer_end=field(produced,"end_ns").integer(-1);
                if(producer_tid<=0||producer_start<0||producer_end<=producer_start)continue;
                for(auto& path:paths) {
                    if(field(path,"producer_tid").integer(-1)!=producer_tid)continue;
                    const auto& proven=field(path,"producer");
                    if(field(proven,"start_ns").integer(-1)!=producer_start||
                       field(proven,"end_ns").integer(-1)!=producer_end)continue;
                    // Keep the earliest batch that carried this submission.
                    const auto& existing=field(path,"present_fence");
                    if(!existing.null()&&field(existing,"start_ns").integer(-1)<=wait->start())break;
                    for(const auto* key:{"flush","acquire","acquire_queue","queue_id","buffer_sequence",
                        "submission_generation_ns","composition","commit","composition_context","present_fence",
                        "surface_name","association","application_identity_basis","submission_witness",
                        "consumer_node","edges","gaps","presentation","presentation_claim"})
                        if(!row.evidence.at(key).null())path[key]=row.evidence.at(key);
                    break;
                }
            }
        }
    }
    const auto summaries=summarize_content_submissions(Value(paths),start,end,control);
    Value result=Object{{"schema","content-path-validation/1"},{"classification_id",content_presented_id},
        {"submission_summaries",summaries},
        {"status",paths.empty()?"not_observed":"independent_submission_observed"},
        {"paths",std::move(paths)},{"visual_jank_disposition","unresolved"},{"presentation_claim",false},
        {"gaps",Array{"operation_target_set_unresolved","visible_timely_presentation_unresolved"}}};
    if(d.application_pid>0)result["pipeline_association"]="not_requested_application_frame";
    return result;
}

Value ContentPathIndex::observe_presented(I pid,I start,I end,const ControlView& control) const {
    auto observed=observe(pid,start,end,control);
    if(observed.at("paths").items().empty())return observed;
    // Native window context is already limited to 200 ms. Buckets share
    // bounded source views between adjacent frames; never build a full RS index.
    constexpr I context=200000000;
    if(start<0||end<=start||end>(std::numeric_limits<I>::max)()-2*context)return observed;
    const I lower=std::max<I>(0,start/context*context-context);
    const I upper=(end/context+1)*context+context;
    std::shared_ptr<const ContentPathIndex> selected;
    {
        std::lock_guard<std::mutex> lock(data_->presentation_mutex);
        const auto key=std::make_pair(lower,upper);
        const auto found=data_->presentation_windows.find(key);
        if(found!=data_->presentation_windows.end())selected=found->second;
        else {
            selected=std::shared_ptr<const ContentPathIndex>(new ContentPathIndex(
                *data_->store,control,-1,lower,upper,this));
            check(control);
            if(data_->presentation_windows.size()>=8)data_->presentation_windows.erase(data_->presentation_windows.begin());
            data_->presentation_windows.emplace(key,selected);
        }
    }
    auto result=selected->observe(pid,start,end,control,end+context);
    result["pipeline_association"]="on_demand_bounded_host_evidence";
    result["association_bounds"]=Object{{"start_ns",lower},{"end_ns",upper},
        {"analysis_start_ns",start},{"analysis_end_ns",end},{"cached_window_limit",I(8)}};
    return result;
}

Value summarize_content_submissions(const Value& paths,I start,I end,const ControlView& control) {
    check(control);Array out;if(start<0||end<=start)return out;
    struct Submission {bool fence=false;};
    struct Group {Value sample;std::map<std::tuple<I,I,I>,Submission> submissions;};
    std::map<std::tuple<I,I,std::string>,Group> groups;
    for(const auto& path:paths.items()) {
        check(control);
        // Fence matches also carry application/render pipeline paths. Those
        // remain original context, but only a recorded producer is a submission.
        if(!std::holds_alternative<Object>(path.data))continue;
        const auto& producer=path.at("producer");
        if(!std::holds_alternative<Object>(producer.data))continue;
        const I tid=producer.at("thread_id").integer(-1),a=producer.at("start_ns").integer(-1),b=producer.at("end_ns").integer(-1);
        if(tid<=0||a<start||a>=end||b<=a||path.at("description").text().empty())continue;
        auto& group=groups[{path.at("process_id").integer(-1),tid,path.at("path").text()}];
        if(group.sample.null())group.sample=path;
        auto& submission=group.submissions[{tid,a,b}];
        submission.fence|=!path.at("present_fence").null();
    }
    for(const auto& entry:groups) {
        check(control);const auto& group=entry.second;I linked=0;
        for(const auto& submission:group.submissions){check(control);if(submission.second.fence)++linked;}
        const I count=I(group.submissions.size());
        out.emplace_back(Object{{"schema","content-submission-summary/1"},
            {"root_cause_id","content_submission_observed"},{"root_cause",group.sample.at("description")},
            {"status","supported"},{"source","native_content_submission"},{"supplementary",true},
            {"display_as_conclusion",false},
            {"causal_claim",false},{"presentation_claim",false},{"visual_jank_disposition","unresolved"},
            {"thread_id",std::get<1>(entry.first)},{"process_id",std::get<0>(entry.first)},
            {"thread_name",group.sample.at("thread_name")},
            {"path",std::get<2>(entry.first)},{"start_ns",start},{"end_ns",end},
            {"submitted_frame_count",count},{"fence_linked_frame_count",linked},
            {"count_basis","unique_producer_submission_in_half_open_range"},
            {"evidence","本分析范围内观察到 "+std::to_string(count)+" 次独立 Buffer 提交（按真实提交调用去重）；其中 "+
                std::to_string(linked)+" 帧已关联 PresentFence 合成批次。逐 Buffer 及时呈现尚未完整验证，不据此排除丢帧。"}});
    }
    struct Layer {
        Value sample;
        bool ambiguous=false;
        std::map<std::tuple<I,I,I>,const Value*> submissions;
    };
    std::map<std::tuple<I,I,std::string,I>,Layer> layers;
    for(const auto& path:paths.items()) {
        check(control);const auto& producer=field(path,"producer");
        const auto& presentation=field(path,"presentation");
        const I pid=field(path,"process_id").integer(-1),queue=field(path,"queue_id").integer(-1);
        const auto node=field(field(path,"consumer_node"),"node_id").text();
        const I a=field(producer,"start_ns").integer(-1),b=field(producer,"end_ns").integer(-1);
        const I tid=field(producer,"thread_id").integer(-1);
        if(pid<=0||queue<0||node.empty()||tid<=0||a<start||a>=end||b<=a)continue;
        const I display=field(presentation,"display_id").integer(-1);
        if(display<0)continue;
        auto& layer=layers[{pid,queue,node,display}];
        if(layer.sample.null())layer.sample=path;
        const auto key=std::make_tuple(tid,a,b);
        const auto old=layer.submissions.find(key);
        if(old!=layer.submissions.end()&&field(field(*old->second,"presentation"),"presented_ns").integer(-1)!=
                field(presentation,"presented_ns").integer(-1))layer.ambiguous=true;
        else layer.submissions.emplace(key,&path);
    }
    for(const auto& entry:layers) {
        check(control);const auto& layer=entry.second;if(layer.sample.null()||layer.ambiguous)continue;
        const auto& sample=layer.sample;Array refs,threads;std::set<I> tids,times;std::set<std::string> seen_refs;
        bool complete=true;
        for(const auto& path:paths.items()) {
            if(field(path,"process_id").integer(-1)!=std::get<0>(entry.first)||
                field(path,"queue_id").integer(-1)!=std::get<1>(entry.first)||
                field(field(path,"consumer_node"),"node_id").text()!=std::get<2>(entry.first))continue;
            if(field(field(path,"presentation"),"status").text()!="presented")complete=false;
        }
        for(const auto& row:layer.submissions) {
            const auto& path=*row.second;const auto& presentation=field(path,"presentation");
            if(field(presentation,"status").text()!="presented"){complete=false;break;}
            times.insert(field(presentation,"presented_ns").integer(-1));tids.insert(std::get<0>(row.first));
            for(const char* role:{"producer","flush","acquire","acquire_queue","composition","commit","present_fence"}) {
                const auto& ref=field(path,role);
                if(!ref.null()&&seen_refs.insert(ref.json()).second)refs.push_back(ref);
            }
        }
        if(!complete||times.empty()||*times.begin()<0)continue;
        for(const I tid:tids)threads.emplace_back(tid);
        I maximum_gap=0;
        for(auto it=std::next(times.begin());it!=times.end();++it)maximum_gap=std::max(maximum_gap,*it-*std::prev(it));
        const bool video=field(field(sample,"presentation"),"layer_kind").text()=="video";
        std::string title=video?"独立视频层":"独立图层";
        title+=times.size()>1?"持续呈现":"已呈现";
        if(layers.size()>1)title+="（图层 "+std::get<2>(entry.first)+"，队列 "+
            std::to_string(std::get<1>(entry.first))+"，屏幕 "+std::to_string(std::get<3>(entry.first))+"）";
        std::string detail="本帧分析时段内，独立图层已有 "+std::to_string(times.size())+
            " 笔 buffer 关联宿主 PresentFence 和实际呈现记录。";
        if(times.size()>1)detail+="最大呈现间隔 "+std::to_string(double(maximum_gap)/1e6)+" ms。";
        detail+="若当时正在滑动或点击，操作响应仍可能受影响；若停留观看视频，可能没有明显感知卡顿。请结合当时操作判断。";
        out.emplace_back(Object{{"schema","content-submission-summary/1"},{"root_cause_id","content_submission_observed"},
            {"root_cause",title},{"root_cause_display",Object{{"schema","native-root-cause-display/1"},
                {"mechanism","content_submission_observed"},{"title",title}}},
            {"status","supported"},{"source","native_content_submission"},{"supplementary",true},
            {"display_as_conclusion",true},{"causal_claim",false},{"presentation_claim",true},
            {"visual_jank_disposition","unresolved"},{"process_id",std::get<0>(entry.first)},
            {"queue_id",std::get<1>(entry.first)},{"node_id",std::get<2>(entry.first)},
            {"display_id",std::get<3>(entry.first)},{"thread_ids",std::move(threads)},
            {"start_ns",start},{"end_ns",end},{"submitted_frame_count",I(layer.submissions.size())},
            {"fence_linked_frame_count",I(layer.submissions.size())},{"presented_buffer_count",I(times.size())},
            {"first_presented_ns",*times.begin()},{"last_presented_ns",*times.rbegin()},
            {"max_presentation_gap_ns",maximum_gap},{"presentation_refs",std::move(refs)},
            {"count_basis","source_process_queue_node_display_unique_submission"},{"evidence",detail}});
    }
    return out;
}
}
