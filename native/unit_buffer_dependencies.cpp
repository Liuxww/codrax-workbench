#include "unit_buffer_dependencies.h"
#include "hitrace_name.h"
#include "marker_semantics.h"
#include "unit_json.h"
#include <algorithm>
#include <charconv>
#include <map>
#include <mutex>
#include <set>
#include <stdexcept>
#include <tuple>
#include <utility>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;using facts::Function;
using Span=std::pair<I,I>;
const Value& get(const Value& v,const char* key) {
    static const Value empty;
    return std::holds_alternative<Object>(v.data)?v.at(key):empty;
}
const Array& rows(const Value& v) {
    static const Array empty;const auto* p=std::get_if<Array>(&v.data);return p?*p:empty;
}
void poll(const ControlView& c) {if(c.cancelled&&*c.cancelled)throw std::runtime_error("buffer dependency cancelled");}
bool flag(const Value& v) {const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
bool prefix(std::string_view name,std::string_view token) {
    return name.substr(0,token.size())==token&&(name.size()==token.size()||
        name[token.size()]==' '||name[token.size()]==':'||name[token.size()]=='(');
}
enum class Kind {other,producer,request,release};
Kind kind(std::string_view name) {
    if(prefix(name,"ReleaseBuffer name:")||name=="releaseBuffer")return Kind::release;
    if(prefix(name,"RequestBuffer name:"))return Kind::request;
    for(const auto* word:{"ProducerSurfaceDelegator::QueueBuffer","ProducerSurfaceDelegator::DequeueBuffer",
            "ProducerDelegator::QueueBuffer","ProducerDelegator::DequeueBuffer","queueBuffer","dequeueBuffer",
            "eglSwapBuffers","eglSwapBuffersWithDamageKHR","NativeWindowRequestBuffer","NativeWindowFlushBuffer"})
        if(prefix(name,word))return Kind::producer;
    return Kind::other;
}
// Queue identities are uint64 in OH; never narrow to signed measurements or
// compare with a guest PID, Android slot or doFrame identity.
std::string number(std::string_view name,std::string_view key) {
    const auto pos=name.find(key);if(pos==std::string_view::npos||name.find(key,pos+key.size())!=std::string_view::npos)return {};
    auto start=pos+key.size();while(start<name.size()&&name[start]==' ')++start;
    auto end=start;while(end<name.size()&&name[end]>='0'&&name[end]<='9')++end;
    if(end==start||(end<name.size()&&name[end]!=' '&&name[end]!=','&&name[end]!='|'))return {};
    std::uint64_t value=0;const auto result=std::from_chars(name.data()+start,name.data()+end,value);
    return result.ec==std::errc{}&&result.ptr==name.data()+end?std::to_string(value):std::string();
}
std::vector<Span> unite(std::vector<Span> value) {
    std::sort(value.begin(),value.end());std::vector<Span> result;
    for(const auto& s:value)if(s.first<s.second) {
        if(!result.empty()&&s.first<=result.back().second)result.back().second=std::max(result.back().second,s.second);
        else result.push_back(s);
    }
    return result;
}
I duration(const std::vector<Span>& v) {I n=0;for(const auto& s:v)n+=s.second-s.first;return n;}
Array span_rows(const std::vector<Span>& v) {Array out;for(const auto& s:v)out.emplace_back(Array{s.first,s.second});return out;}
Value proof(const Function& f) {return Object{{"thread_id",f.tid},{"start_ns",f.start()},{"end_ns",f.end()},
    {"name",f.name()},{"source_lines",Array{f.line,f.end_line}}};}
bool permitted(const Value& constraints,I tid) {
    const auto& allowed=get(constraints,"allowed_thread_ids");
    if(allowed.null())return true;
    for(const auto& id:rows(allowed))if(id.integer(-1)==tid)return true;
    return false;
}
struct Marker {const Function* call;Kind type;std::string queue,sequence;};
struct Index {
    std::vector<Marker> markers;std::vector<I> prefix_end;
    void finish() {I end=-1;for(const auto& m:markers){end=std::max(end,m.call->end());prefix_end.push_back(end);}}
};
constexpr const char* oh_source="https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/buffer_queue.cpp#L1118";
constexpr const char* android_source="https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/libs/gui/BufferQueueProducer.cpp#342";
}
struct BufferDependencyIndex::Data {
    const facts::Store* store;
    std::string source_namespace;
    std::map<I,Index> threads;
    using Resource=std::tuple<I,std::string,std::string>;
    struct Acquisition {const Function* parent;const Function* sequence;};
    std::map<Resource,std::vector<Acquisition>> acquisitions;
    std::map<Resource,std::vector<const Function*>> releases;
    // One row per observed acquire plus one row per release that no acquire
    // consumed. Generation is source-stable: it is anchored on observed rows,
    // never on a window, so the same fact keeps its identity across windows.
    struct Generation {
        I pid=0;std::string queue,sequence;
        I acquire_ns=-1,acquire_row=-1,acquire_tid=0;
        I release_ns=-1,release_row=-1,release_tid=0;
        bool release_ambiguous=false,release_only=false;
        I layer_anchor_ns=-1,layer_anchor_row=-1;
        // Source-wide submit boundary evidence: latest observed return before
        // this acquire and whether an earlier acquisition lacks a trusted
        // return. Never derived from the query window.
        I previous_release_ns=-1;
        bool prior_generation_unresolved=false;
        std::string incarnation;     // unique|ambiguous|unavailable
        std::string layer_identity;  // candidate|ambiguous|unavailable
    };
    // Derived on demand by diagnose-only queries. Off investigations never pay
    // this scan or memory. A cancelled derivation publishes nothing.
    struct LifecycleIndex {
        std::vector<Generation> generations;
        std::vector<std::size_t> by_acquire,by_release;
        // Contiguous per-resource acquire groups, sorted by acquire instant; a
        // window only binary-searches the last group member before its start.
        std::vector<std::pair<std::size_t,std::size_t>> resource_ranges;
    };
    mutable std::mutex lifecycle_mutex;
    mutable std::shared_ptr<const LifecycleIndex> lifecycle;
    std::string incarnation_status(I tid,I start,I end) const {
        if(tid<=0)return "unavailable";
        const auto* family=store->metadata_family("thread_lifecycles");
        if(!family)return "unavailable";
        const auto& lives=get(*family,std::to_string(tid).c_str());
        if(rows(lives).empty())return "unavailable";
        std::size_t count=0;
        for(const auto& life:rows(lives)) {
            const I a=get(life,"start_ns").integer(-1),b=get(life,"end_ns").null()?store->last:get(life,"end_ns").integer(-1);
            if(a>=0&&a<=end&&b>start)++count;
        }
        // No covering lifetime is unknown evidence, not an ambiguous one.
        return count==0?"unavailable":count==1?"unique":"ambiguous";
    }
    std::string lifecycle_status(const Generation& generation) const {
        const std::string acquire=generation.acquire_ns>=0?
            incarnation_status(generation.acquire_tid,generation.acquire_ns,
                generation.release_ns>=0?generation.release_ns:generation.acquire_ns):
            std::string("unique");
        const std::string release=generation.release_ns>=0?
            incarnation_status(generation.release_tid,
                generation.acquire_ns>=0?generation.acquire_ns:generation.release_ns,
                generation.release_ns):std::string("unique");
        if(acquire=="ambiguous"||release=="ambiguous")return "ambiguous";
        if(acquire!="unique"||release!="unique")return "unavailable";
        return "unique";
    }
    // Total order of two observed markers. Zero means the two facts are
    // indistinguishable (SQLite row ids at one instant), never "equal so far".
    int order(const Function& first,const Function& second) const {
        if(starts_before(first,second.start(),second.line))return -1;
        if(starts_before(second,first.start(),first.line))return 1;
        return 0;
    }
    std::shared_ptr<const LifecycleIndex> derive(const ControlView&) const;
    std::shared_ptr<const LifecycleIndex> lifecycle_index(const ControlView& control) const {
        std::lock_guard<std::mutex> lock(lifecycle_mutex);
        if(!lifecycle)lifecycle=derive(control);
        return lifecycle;
    }
    bool starts_before(const Function& f,I stamp,I line) const {
        if(f.start()<stamp)return true;
        if(f.start()!=stamp||get(store->metadata,"source_ref_kind").text()=="sqlite_row_id")return false;
        // Raw line/event order resolves equal timestamps on the same thread;
        // row IDs in different official database tables do not provide order.
        return f.line>0&&line>f.line;
    }
    bool incarnation(I tid,I start,I end) const {
        const auto* family=store->metadata_family("thread_lifecycles");if(!family)return true;
        const auto& lives=get(*family,std::to_string(tid).c_str());if(rows(lives).empty())return true;
        std::size_t count=0;
        for(const auto& life:rows(lives)) {
            const I a=get(life,"start_ns").integer(-1),b=get(life,"end_ns").null()?store->last:get(life,"end_ns").integer(-1);
            if(a>=0&&a<=end&&b>start)++count;
        }
        return count==1;
    }
    std::vector<const Marker*> containing(I tid,I stamp,Kind type) const {
        std::vector<const Marker*> out;const auto group=threads.find(tid);if(group==threads.end())return out;
        const auto& index=group->second;
        auto i=std::size_t(std::upper_bound(index.prefix_end.begin(),index.prefix_end.end(),stamp)-index.prefix_end.begin());
        for(;i<index.markers.size()&&index.markers[i].call->start()<=stamp;++i) {
            const auto& m=index.markers[i];if(m.type==type&&stamp<m.call->end())out.push_back(&m);
        }
        return out;
    }
};
bool buffer_dependency_candidate(const ScopeEvidence& evidence) {
    if(evidence.calls.size%9||evidence.call_states.size!=evidence.calls.size/9*6)
        throw std::runtime_error("invalid buffer wait candidate columns");
    for(std::size_t i=0;i<evidence.calls.size/9;++i) {
        const I code=evidence.calls.data[i*9+6];
        if(code<0||std::size_t(code)>=evidence.names.size)throw std::runtime_error("invalid buffer marker name");
        const auto type=kind(perfsage::hitrace_name(evidence.names.data[std::size_t(code)]));
        const I* states=evidence.call_states.data+i*6;
        if((type==Kind::producer||type==Kind::request)&&(states[2]>0||states[3]>0||states[4]>0))return true;
    }
    return false;
}
BufferDependencyIndex::BufferDependencyIndex(const facts::Store& store,const ControlView& c,
        std::string source_namespace) {
    auto d=std::make_shared<Data>();d->store=&store;d->source_namespace=std::move(source_namespace);
    std::size_t n=0;
    for(const auto& group:store.function_threads())for(const auto& f:group.second) {
        if((n++&1023u)==0)poll(c);
        if(!f.closed||f.end()<=f.start()||f.asynchronous||perfsage::non_stack_marker(f.name(),f.asynchronous))continue;
        const auto name=perfsage::hitrace_name(f.name());const auto type=kind(name);
        if(type!=Kind::other) {
            auto sequence=number(name,"seq:");
            if(sequence.size()>10||(sequence.size()==10&&sequence>"4294967295"))sequence.clear();
            d->threads[group.first].markers.push_back({&f,type,number(name,"queueId:"),std::move(sequence)});
        }
    }
    for(auto& group:d->threads){poll(c);group.second.finish();}
    for(const auto& group:store.function_threads())for(const auto& f:group.second) {
        if((n++&1023u)==0)poll(c);
        const auto name=perfsage::hitrace_name(f.name());
        if(kind(name)==Kind::release) {
            const auto queue=number(name,"queueId:"),seq=number(name,"seq:");const auto* pid=store.process_id(f.tid);
            if(pid&&*pid>0&&!queue.empty()&&!seq.empty()&&seq.size()<=10&&
               (seq.size()<10||seq<="4294967295"))d->releases[{*pid,queue,seq}].push_back(&f);
        }
        if(f.end()<f.start()||!prefix(name,"acquire buffer sequence:"))continue;
        const auto sequence=number(name,"acquire buffer sequence:");
        if(sequence.empty()||sequence.size()>10||(sequence.size()==10&&sequence>"4294967295"))continue;
        I parent=f.parent;
        for(int depth=0;parent>=0&&std::size_t(parent)<group.second.size()&&depth<64;++depth) {
            const auto& owner=group.second[std::size_t(parent)];const auto owner_name=perfsage::hitrace_name(owner.name());
            if(prefix(owner_name,"AcquireBuffer name:")) {
                const auto queue=number(owner_name,"queueId:");const auto* pid=store.process_id(f.tid);
                if(!queue.empty()&&pid&&*pid>0&&
                   owner.start()<=f.start()&&f.end()<=owner.end()&&owner.end()>owner.start())
                    d->acquisitions[{*pid,queue,sequence}].push_back({&owner,&f});
                break;
            }
            if(owner.parent==parent)break;parent=owner.parent;
        }
    }
    for(auto& group:d->acquisitions)std::sort(group.second.begin(),group.second.end(),[](const auto& a,const auto& b){return a.parent->start()<b.parent->start();});
    for(auto& group:d->releases)std::sort(group.second.begin(),group.second.end(),[](const auto* a,const auto* b){return a->start()<b->start();});
    // Lifecycle generations are derived on demand by buffer_lifecycle only, so
    // off investigations never carry this scan or its memory.
    poll(c);data_=std::move(d);
}

std::shared_ptr<const BufferDependencyIndex::Data::LifecycleIndex>
BufferDependencyIndex::Data::derive(const ControlView& c) const {
    auto index=std::make_shared<LifecycleIndex>();
    std::size_t scan=0;
    const auto tick=[&]{if((scan++&1023u)==0)poll(c);};
    std::map<Resource,std::vector<char>> consumed;
    // One generation per observed acquire. The two markers are walked in
    // timestamp order, so an acquire only inspects the releases that are still
    // unclaimed: the previous nested scan was quadratic per resource.
    for(const auto& [resource,acquisitions]:acquisitions) {
        tick();
        const auto& [pid,queue,sequence]=resource;
        std::vector<std::pair<const Acquisition*,std::size_t>> ordered;
        ordered.reserve(acquisitions.size());
        for(std::size_t i=0;i<acquisitions.size();++i)ordered.emplace_back(&acquisitions[i],i);
        std::sort(ordered.begin(),ordered.end(),[](const auto& a,const auto& b){
            const auto& first=*a.first->sequence;const auto& second=*b.first->sequence;
            return std::make_tuple(first.start(),first.line,a.second)<
                   std::make_tuple(second.start(),second.line,b.second);
        });
        const auto found=releases.find(resource);
        std::vector<char> used;
        if(found!=releases.end())used.assign(found->second.size(),0);
        const auto range_begin=index->generations.size();
        std::size_t cursor=0;
        // Source-wide submit-boundary evidence for this resource chain: the
        // latest observed return before this acquire, and whether an earlier
        // acquisition has no trusted return. Both are independent of a query
        // window, so a window can never invent a predecessor boundary.
        bool prior_unresolved=false;
        for(std::size_t k=0;k<ordered.size();++k) {
            tick();
            const Acquisition& acquisition=*ordered[k].first;
            const Function& marker=*acquisition.sequence;
            const Function* next=k+1<ordered.size()?ordered[k+1].first->sequence:nullptr;
            Generation generation;
            generation.pid=pid;generation.queue=queue;generation.sequence=sequence;
            generation.acquire_ns=marker.start();generation.acquire_row=marker.line;
            generation.acquire_tid=marker.tid;
            generation.prior_generation_unresolved=prior_unresolved;
            if(found!=releases.end()) {
                const auto& previous=found->second;
                const auto before=std::lower_bound(previous.begin(),previous.end(),marker.start(),
                    [](const Function* release,I stamp){return release->start()<stamp;});
                if(before!=previous.begin())generation.previous_release_ns=(*std::prev(before))->start();
                const auto& candidates=found->second;
                // Releases strictly before this acquire belong to an earlier,
                // unobserved generation; they stay raw release facts.
                while(cursor<candidates.size()&&order(*candidates[cursor],marker)<0)++cursor;
                if(cursor<candidates.size()) {
                    const Function& release=*candidates[cursor];
                    if(!next||order(release,*next)<=0) {
                        // Equal instants are not a trusted order; the release
                        // still binds to this generation, but as ambiguous.
                        const bool boundary=order(marker,release)==0||
                            (next!=nullptr&&order(release,*next)==0);
                        used[cursor]=1;++cursor;
                        generation.release_ns=release.start();
                        generation.release_row=release.line;
                        generation.release_tid=release.tid;
                        generation.release_ambiguous=boundary;
                    }
                }
            }
            // Once a generation is open or its return is ambiguous, every later
            // generation of this resource has an unproven lower boundary.
            if(generation.release_ns<0||generation.release_ambiguous)prior_unresolved=true;
            index->generations.push_back(std::move(generation));
        }
        index->resource_ranges.emplace_back(range_begin,index->generations.size());
        if(found!=releases.end())consumed.emplace(resource,std::move(used));
    }
    // A release that no generation consumed stays a raw release fact; it is
    // never silently dropped and never force-paired to another resource.
    for(const auto& [resource,resource_releases]:releases) {
        tick();
        const auto& [pid,queue,sequence]=resource;
        const auto used=consumed.find(resource);
        for(std::size_t i=0;i<resource_releases.size();++i) {
            if(used!=consumed.end()&&used->second[i])continue;
            const auto& release=*resource_releases[i];
            Generation generation;
            generation.pid=pid;generation.queue=queue;generation.sequence=sequence;
            generation.release_ns=release.start();generation.release_row=release.line;
            generation.release_tid=release.tid;generation.release_only=true;
            index->generations.push_back(std::move(generation));
        }
    }
    // Layer anchors are the first observed (pid,queue) row in the whole index;
    // an observed acquire wins over a release. They are display hints only:
    // they never merge generations, and they cannot prove layer continuity.
    std::map<std::pair<I,std::string>,std::size_t> acquired_anchors,released_anchors;
    const auto key_of=[](const Generation& generation){
        return std::make_pair(generation.pid,generation.queue);};
    for(std::size_t i=0;i<index->generations.size();++i) {
        tick();
        const auto& generation=index->generations[i];
        if(generation.acquire_ns<0)continue;
        const auto key=key_of(generation);
        const auto found=acquired_anchors.find(key);
        if(found==acquired_anchors.end()){acquired_anchors.emplace(key,i);continue;}
        const auto& current=index->generations[found->second];
        if(std::tie(generation.acquire_ns,generation.acquire_row)<
           std::tie(current.acquire_ns,current.acquire_row))found->second=i;
    }
    for(std::size_t i=0;i<index->generations.size();++i) {
        tick();
        const auto& generation=index->generations[i];
        if(generation.acquire_ns>=0)continue;
        const auto key=key_of(generation);
        if(acquired_anchors.count(key))continue;
        const auto found=released_anchors.find(key);
        if(found==released_anchors.end()){released_anchors.emplace(key,i);continue;}
        const auto& current=index->generations[found->second];
        if(std::tie(generation.release_ns,generation.release_row)<
           std::tie(current.release_ns,current.release_row))found->second=i;
    }
    for(std::size_t i=0;i<index->generations.size();++i) {
        tick();
        auto& generation=index->generations[i];
        const auto key=key_of(generation);
        const auto acquired=acquired_anchors.find(key);
        const auto released=released_anchors.find(key);
        const std::size_t anchor=acquired!=acquired_anchors.end()?acquired->second:
            released!=released_anchors.end()?released->second:i;
        const auto& row=index->generations[anchor];
        generation.layer_anchor_ns=row.acquire_ns>=0?row.acquire_ns:row.release_ns;
        generation.layer_anchor_row=row.acquire_ns>=0?row.acquire_row:row.release_row;
        // A (pid,queue) anchor never proves a stable layer: one unique
        // incarnation only makes it a candidate, and missing lifecycle
        // metadata keeps it unavailable instead of pretending uniqueness.
        const std::string proven=lifecycle_status(row);
        generation.layer_identity=proven=="unique"?"candidate":proven;
        generation.incarnation=lifecycle_status(generation);
    }
    for(std::size_t i=0;i<index->generations.size();++i) {
        if(index->generations[i].acquire_ns>=0)index->by_acquire.push_back(i);
        if(index->generations[i].release_ns>=0)index->by_release.push_back(i);
    }
    std::sort(index->by_acquire.begin(),index->by_acquire.end(),[&](std::size_t a,std::size_t b){
        return std::tie(index->generations[a].acquire_ns,index->generations[a].acquire_row,a)<
               std::tie(index->generations[b].acquire_ns,index->generations[b].acquire_row,b);});
    std::sort(index->by_release.begin(),index->by_release.end(),[&](std::size_t a,std::size_t b){
        return std::tie(index->generations[a].release_ns,index->generations[a].release_row,a)<
               std::tie(index->generations[b].release_ns,index->generations[b].release_row,b);});
    poll(c);
    return index;
}
Value BufferDependencyIndex::investigate(const ScopeDescriptor& scope,const ScopeEvidence& evidence,
        const Value& sleep,const Value& constraints,const ControlView& c) const {
    poll(c);const auto& d=*data_;Array markers,episodes;std::vector<Span> waits;
    if(!permitted(constraints,scope.tid))return Value();
    std::vector<Span> ranges;
    for(const auto& row:rows(get(evidence.metadata,"ranges"))) {
        const I a=get(row,"start_ns").integer(-1),b=get(row,"end_ns").integer(-1);
        if(a<0||a>=b||(!ranges.empty()&&a<ranges.back().second))
            throw std::runtime_error("invalid buffer contribution range");
        ranges.emplace_back(a,b);
    }
    if(ranges.empty())ranges.emplace_back(scope.start_ns,scope.end_ns);
    if(evidence.calls.size%9||evidence.source_calls.size!=evidence.calls.size/9*2)
        throw std::runtime_error("invalid buffer evidence columns");
    const auto& calls=d.store->function_rows(scope.tid);const auto& states=d.store->state_rows(scope.tid);
    std::set<I> visited;
    for(std::size_t i=0;i<evidence.calls.size/9;++i) {
        poll(c);const I source=evidence.source_calls.data[i*2+1];
        if(source<0||std::size_t(source)>=calls.size())throw std::runtime_error("invalid buffer source call");
        const auto& call=calls[std::size_t(source)];const auto type=kind(perfsage::hitrace_name(call.name()));
        if((type!=Kind::producer&&type!=Kind::request)||!call.closed||call.asynchronous||
            perfsage::non_stack_marker(call.name(),call.asynchronous)||!visited.insert(source).second)continue;
        bool waited=false;
        for(const auto& range:ranges) {
            const I a=std::max(call.start(),range.first),b=std::min(call.end(),range.second);
            auto s=std::lower_bound(states.begin(),states.end(),a,[](const auto& row,I t){return row.end()<=t;});
            for(;s!=states.end()&&s->start()<b;++s)if(s->kind>=3&&s->kind<=5) {
                const I x=std::max(a,s->start()),y=std::min(b,s->end());
                if(x<y){waits.emplace_back(x,y);waited=true;}
            }
        }
        if(waited)markers.push_back(proof(call));
    }
    waits=unite(std::move(waits));
    if(waits.empty())return Value();
    struct LinkedWait {
        std::vector<Span> ranges;
        I first_wait_line=0,last_wake_line=0;
    };
    std::map<std::pair<I,std::string>,LinkedWait> linked_waits;
    bool truncated=false;I supported=0;
    for(const auto& segment:rows(get(sleep,"segments"))) {
        poll(c);const I a=get(segment,"start_ns").integer(-1),b=get(segment,"end_ns").integer(-1);
        std::vector<Span> overlap;for(const auto& w:waits)if(std::max(a,w.first)<std::min(b,w.second))overlap.emplace_back(std::max(a,w.first),std::min(b,w.second));
        if(overlap.empty())continue;
        const auto& graph=get(segment,"wakeup_source_graph");truncated|=flag(get(graph,"truncated"));
        const auto& edges=rows(get(graph,"edges"));Array path,release_links,gaps,worker_states,worker_conclusions;
        std::set<I> reached{scope.tid};std::set<std::size_t> accepted;
        std::set<I> admitted,frontier;
        for(const auto& node:rows(get(graph,"nodes")))admitted.insert(get(node,"thread_id").integer(-1));
        for(const auto& node:rows(get(graph,"frontier")))frontier.insert(get(node,"thread_id").integer(-1));
        bool changed=true;
        while(changed) {
            changed=false;
            for(std::size_t i=0;i<edges.size();++i) {
                poll(c);const auto& edge=edges[i];
                const I wakee=get(edge,"wakee_tid").integer(-1),waker=get(edge,"waker_tid").integer(-1);
                if(accepted.count(i)||!reached.count(wakee)||waker<=0||!admitted.count(waker)||
                    frontier.count(waker)||!permitted(constraints,waker))continue;
                const auto& wakes=d.store->wake_rows(wakee);const facts::Wake* actual=nullptr;
                const auto& lines=rows(get(edge,"source_lines"));
                if(lines.size()<2)continue;
                auto cursor=std::lower_bound(wakes.begin(),wakes.end(),get(edge,"start_ns").integer(a),
                    [](const auto& row,I t){return row.stamp<t;});
                for(;cursor!=wakes.end()&&cursor->stamp<=b;++cursor)
                    if(cursor->waker()==waker&&cursor->line()==lines.back().integer(-1)&&
                        cursor->stamp<=get(edge,"end_ns").integer(b)) {actual=&*cursor;break;}
                if(!actual)continue;
                if(!d.incarnation(wakee,actual->wait_start,actual->stamp)||
                    !d.incarnation(waker,actual->wait_start,actual->stamp)) {
                    gaps.emplace_back("thread_incarnation_ambiguous");continue;
                }
                accepted.insert(i);reached.insert(waker);changed=true;path.push_back(edge);
                for(const auto* release:d.containing(waker,actual->stamp,Kind::release)) {
                    if(!d.starts_before(*release->call,actual->stamp,actual->line()))continue;
                    Array requests;std::set<std::pair<I,std::string>> keys;
                    for(const auto* request:d.containing(wakee,actual->wait_start,Kind::request))
                        if(actual->stamp<request->call->end()&&!request->queue.empty()&&
                            d.starts_before(*request->call,actual->wait_start,actual->wait_line())) {
                            const auto* pid=d.store->process_id(wakee);
                            if(pid&&*pid>0){keys.emplace(*pid,request->queue);requests.push_back(proof(*request->call));}
                        }
                    const auto* release_pid=d.store->process_id(waker);
                    const bool same_key=release_pid&&*release_pid>0&&!release->queue.empty()&&keys.size()==1&&
                        *keys.begin()==std::make_pair(*release_pid,release->queue);
                    const bool same=same_key&&!release->sequence.empty();
                    const bool mismatch=!release->queue.empty()&&!keys.empty()&&!same_key;
                    if(mismatch){gaps.emplace_back("request_release_queue_identity_conflict");continue;}
                    if(same) {
                        ++supported;
                        // The request and release belong to one queue. Only their observed
                        // wait's overlap with the producer's blocked interval is attributable.
                        for(const auto& span:overlap) {
                            const I start=std::max({span.first,actual->wait_start,get(edge,"start_ns").integer(a)});
                            const I end=std::min({span.second,actual->stamp,get(edge,"end_ns").integer(b)});
                            if(start>=end)continue;
                            auto& wait=linked_waits[{*release_pid,release->queue}];
                            wait.ranges.emplace_back(start,end);
                            if(!wait.first_wait_line || actual->wait_line()<wait.first_wait_line)
                                wait.first_wait_line=actual->wait_line();
                            wait.last_wake_line=std::max(wait.last_wake_line,actual->line());
                        }
                    }
                    const auto* release_name=d.store->thread_name(waker);
                    release_links.emplace_back(Object{{"relationship",same?"same_queue_release_wakeup":"observed_release_wakeup"},
                        {"release_thread_name",release_name?Value(*release_name):Value()},
                        {"queue_identity_confirmed",same},{"delay_cause_proven",false},
                        {"queue_id",release->queue.empty()?Value():Value(release->queue)},
                        {"buffer_sequence",release->sequence.empty()?Value():Value(release->sequence)},
                        {"release",proof(*release->call)},{"requests",std::move(requests)},
                        {"wake",Object{{"waker_tid",waker},{"wakee_tid",wakee},{"timestamp_ns",actual->stamp},
                            {"source_line",actual->line()}}}});
                    if(!same)gaps.emplace_back("queue_identity_unavailable");
                    if(same_key&&release->sequence.empty())gaps.emplace_back("release_sequence_unavailable_or_invalid");
                }
            }
        }
        for(const auto& node:rows(get(graph,"nodes")))if(reached.count(get(node,"thread_id").integer(-1))&&
            get(node,"thread_id").integer()!=scope.tid)worker_states.push_back(node);
        for(const auto& worker:rows(get(sleep,"blocker_ranking"))) {
            poll(c);const I tid=get(worker,"thread_id").integer(-1);if(!reached.count(tid)||tid==scope.tid)continue;
            const auto& primary=get(get(worker,"result"),"primary_conclusion");
            Object detail{{"thread_id",tid},{"thread_name",get(worker,"thread_name")},
                {"contribution_ns",get(worker,"contribution_ns")},{"intervals",get(worker,"intervals")},
                {"status",primary.null()?"not_investigated":"existing_dependency_result"},
                {"accounting","reference_only_not_added_to_producer_wait"}};
            Object conclusion;for(const auto* field:{"root_cause_id","mechanism","status","state","reason","function","impact_ns"})
                if(!get(primary,field).null())conclusion[field]=get(primary,field);
            detail["conclusion"]=std::move(conclusion);worker_conclusions.emplace_back(std::move(detail));
        }
        if(path.empty())gaps.emplace_back("dependency_path_unavailable");
        if(release_links.empty())gaps.emplace_back("release_endpoint_unresolved");
        if(flag(get(graph,"truncated")))gaps.emplace_back("existing_dependency_budget_exhausted");
        gaps.emplace_back("release_notification_does_not_assign_entire_wait_to_releaser");
        episodes.emplace_back(Object{{"start_ns",a},{"end_ns",b},{"wait_intervals_ns",span_rows(unite(std::move(overlap)))},
            {"path",std::move(path)},{"release_links",std::move(release_links)},
            {"worker_states",std::move(worker_states)},{"worker_conclusions",std::move(worker_conclusions)},
            {"gaps",std::move(gaps)}});
    }
    Array linked;
    for(auto& [queue,wait]:linked_waits) {
        const auto intervals=unite(std::move(wait.ranges));
        const auto resource="queue:"+std::to_string(queue.first)+":"+queue.second;
        Array ranges;
        for(const auto& [start,end]:intervals)
            ranges.emplace_back(Object{{"start_ns",start},{"end_ns",end}});
        const auto contribution=stable_identity("producer-wait",Array{d.source_namespace,scope.tid,resource,ranges});
        linked.emplace_back(Object{{"mechanism","bufferqueue_wait"},{"mechanism_proven",true},
            {"impact_kind","measured"},{"impact_ns",duration(intervals)},{"resource_id",resource},
            {"contribution_id",contribution},{"producer_wait_ranges",std::move(ranges)},
            {"evidence_level","same_queue_release_wakeup"},
            {"start_evidence_ref","trace:L"+std::to_string(wait.first_wait_line)},
            {"end_evidence_ref","trace:L"+std::to_string(wait.last_wake_line)}});
    }
    Object result{{"schema","buffer-backpressure/1"},{"thread_id",scope.tid},
        {"status",supported?"release_link_observed":episodes.empty()?"dependency_unavailable":"wait_observed"},
        {"wait_ns",duration(waits)},{"wait_intervals_ns",span_rows(waits)},
        {"producer_markers",std::move(markers)},{"episodes",std::move(episodes)},
        {"dependency_budget_truncated",truncated},{"accounting","producer_wait_union"},
        {"presentation_claim",false},{"delay_owner_claim",false}};
    if(!linked.empty())result["linked_producer_waits"]=std::move(linked);
    return result;
}

Value BufferDependencyIndex::buffer_lifecycle(I start,I end,std::size_t limit,
        const ControlView& control) const {
    poll(control);
    if(start>end)throw std::runtime_error("invalid buffer lifecycle window");
    const auto& d=*data_;
    const auto index=d.lifecycle_index(control);
    const auto& generations=index->generations;
    std::vector<std::size_t> eligible;std::set<std::size_t> selected;
    std::size_t scan=0;
    const auto tick=[&]{if((scan++&1023u)==0)poll(control);};
    const auto admit=[&](std::size_t candidate) {
        const auto& generation=generations[candidate];
        const bool acquired=generation.acquire_ns>=0&&
            generation.acquire_ns>=start&&generation.acquire_ns<end;
        const bool released=generation.release_ns>=0&&
            generation.release_ns>=start&&generation.release_ns<end;
        // Held across the whole window: acquired before it and not returned
        // before its half-open end. A release exactly at the window start does
        // not overlap the window; it is a fact of the later window. A degenerate
        // [x,x) window owns no duration and therefore no held facts.
        const bool spanning=start<end&&generation.acquire_ns>=0&&generation.acquire_ns<start&&
            (generation.release_ns<0||generation.release_ns>=end);
        if(!acquired&&!released&&!spanning)return;
        if(selected.insert(candidate).second)eligible.push_back(candidate);
    };
    auto cursor=std::lower_bound(index->by_acquire.begin(),index->by_acquire.end(),start,
        [&](std::size_t candidate,I stamp){return generations[candidate].acquire_ns<stamp;});
    for(;cursor!=index->by_acquire.end()&&generations[*cursor].acquire_ns<end;++cursor) {
        tick();admit(*cursor);
    }
    auto release_cursor=std::lower_bound(index->by_release.begin(),index->by_release.end(),start,
        [&](std::size_t candidate,I stamp){return generations[candidate].release_ns<stamp;});
    for(;release_cursor!=index->by_release.end()&&
            generations[*release_cursor].release_ns<end;++release_cursor) {
        tick();admit(*release_cursor);
    }
    // Bounded state-at-window-start probe: only the last acquisition before the
    // window can still be held by each resource, so history is never rescanned.
    for(const auto& range:index->resource_ranges) {
        tick();
        const Data::Generation* begin=generations.data()+range.first;
        const Data::Generation* finish=generations.data()+range.second;
        auto item=std::lower_bound(begin,finish,start,
            [](const Data::Generation& generation,I stamp){return generation.acquire_ns<stamp;});
        if(item==begin)continue;
        --item;
        admit(std::size_t(item-generations.data()));
    }
    // Deterministic order: first observed fact instant, then its source row.
    std::sort(eligible.begin(),eligible.end(),[&](std::size_t first,std::size_t second){
        const auto& a=generations[first];const auto& b=generations[second];
        const I a_ns=a.acquire_ns>=0?a.acquire_ns:a.release_ns;
        const I b_ns=b.acquire_ns>=0?b.acquire_ns:b.release_ns;
        if(a_ns!=b_ns)return a_ns<b_ns;
        const I a_row=a.acquire_ns>=0?a.acquire_row:a.release_row;
        const I b_row=b.acquire_ns>=0?b.acquire_row:b.release_row;
        return a_row!=b_row?a_row<b_row:first<second;
    });
    const std::string source=d.source_namespace.empty()?std::string("-"):d.source_namespace;
    const auto emit=[&](const Data::Generation& generation) {
        const bool released=generation.release_ns>=0;
        const std::string status=generation.release_only?"unresolved":
            !released?"unresolved":generation.release_ambiguous?"ambiguous":"observed";
        Object row{{"fact_kind",generation.release_only?"release_only":"generation"},
            {"resource_id","resource/"+source+"/"+std::to_string(generation.pid)+"/"+
                generation.queue+"/"+generation.sequence},
            {"process_id",generation.pid},{"queue_id",generation.queue},
            {"sequence",generation.sequence},
            {"acquire_ns",generation.acquire_ns>=0?Value(generation.acquire_ns):Value()},
            {"acquire_row",generation.acquire_row>=0?Value(generation.acquire_row):Value()},
            {"acquire_thread_id",generation.acquire_ns>=0?Value(generation.acquire_tid):Value()},
            {"release_ns",released?Value(generation.release_ns):Value()},
            {"release_row",generation.release_row>=0?Value(generation.release_row):Value()},
            {"release_thread_id",released?Value(generation.release_tid):Value()},
            {"layer_anchor_ns",generation.layer_anchor_ns>=0?Value(generation.layer_anchor_ns):Value()},
            {"layer_anchor_row",generation.layer_anchor_row>=0?Value(generation.layer_anchor_row):Value()},
            {"layer_identity_status",generation.layer_identity},
            {"previous_release_ns",generation.previous_release_ns>=0?
                Value(generation.previous_release_ns):Value()},
            {"prior_generation_unresolved",generation.prior_generation_unresolved},
            {"release_ambiguous",generation.release_ambiguous},
            // Resource return only: never an observed presentation end.
            {"release_is_display_end",false},
            {"generation_status",status},
            {"incarnation_status",generation.incarnation}};
        row["submission_instance"]=generation.release_only?Value():
            Value("submission/"+source+"/"+std::to_string(generation.pid)+"/"+
                generation.queue+"/"+generation.sequence+"/"+
                std::to_string(generation.acquire_row));
        return Value(std::move(row));
    };
    const std::size_t emitted=std::min(limit,eligible.size());
    Array rows;rows.reserve(emitted);
    for(std::size_t i=0;i<emitted;++i){tick();rows.push_back(emit(generations[eligible[i]]));}
    const std::size_t omitted=eligible.size()-emitted;
    poll(control);
    return Object{{"status",eligible.empty()?"unavailable":omitted>0?"partial":"observed"},
        {"rows",std::move(rows)},{"truncated",omitted>0},
        {"omitted_rows",I(omitted)},{"eligible_rows",I(eligible.size())},
        {"limit",I(limit)}};
}
Value BufferDependencyIndex::release_facts(const Value& packet,const ScopeDescriptor& scope,const ControlView& c) const {
    poll(c);const auto& d=*data_;Array cycles;std::set<std::string> seen;
    for(const auto& episode:rows(get(packet,"episodes")))for(const auto& link:rows(get(episode,"release_links"))) {
        poll(c);if(!flag(get(link,"queue_identity_confirmed")))continue;
        const auto& release=get(link,"release");const I tid=get(release,"thread_id").integer(-1);
        const auto identity=stable_identity("buffer-release",release);if(!seen.insert(identity).second)continue;
        const auto* pid=d.store->process_id(tid);
        Object row{{"release",release},{"queue_id",get(link,"queue_id")},{"buffer_sequence",get(link,"buffer_sequence")},
            {"producer_thread_id",get(packet,"thread_id")},{"wake",get(link,"wake")},{"status","unknown"},
            {"last_cpu_use","unknown"},{"release_fence_coverage","unknown"},{"delay_owner_claim",false}};
        const auto emit=[&](const char* gap){row["reason"]=gap;cycles.emplace_back(std::move(row));};
        if(!pid||*pid<=0){emit("consumer_process_identity_missing");continue;}
        const Data::Resource key{*pid,get(link,"queue_id").text(),get(link,"buffer_sequence").text()};
        const auto found=d.acquisitions.find(key);if(found==d.acquisitions.end()){emit("acquire_queue_sequence_not_observed");continue;}
        const I release_start=get(release,"start_ns").integer(-1);
        auto item=std::lower_bound(found->second.begin(),found->second.end(),release_start,[](const auto& a,I t){return a.parent->start()<t;});
        if(item==found->second.begin()){emit("acquire_before_release_missing");continue;}--item;
        const auto& acquire=*item->parent;
        if(!acquire.closed||acquire.asynchronous||!item->sequence->closed||item->sequence->asynchronous||
           acquire.end()>=release_start||(item!=found->second.begin()&&std::prev(item)->parent->end()>=acquire.start())) {
            emit("acquire_generation_order_ambiguous");continue;
        }
        const auto releases=d.releases.find(key);
        if(releases==d.releases.end()){emit("release_generation_unresolved");continue;}
        if(item!=found->second.begin()) {
            const auto& previous=*std::prev(item)->parent;
            auto between=std::lower_bound(releases->second.begin(),releases->second.end(),previous.end(),[](const auto* f,I t){return f->start()<t;});
            if(between==releases->second.end()||!(*between)->closed||(*between)->asynchronous||(*between)->end()>=acquire.start()) {
                emit("reacquire_without_observed_release");continue;
            }
        }
        auto first=std::lower_bound(releases->second.begin(),releases->second.end(),acquire.start(),[](const auto* f,I t){return f->start()<t;});
        if(first==releases->second.end()||!(*first)->closed||(*first)->asynchronous||(*first)->tid!=tid||(*first)->start()!=release_start||
           (*first)->end()!=get(release,"end_ns").integer()||
           (std::next(first)!=releases->second.end()&&(*std::next(first))->start()==release_start)) {
            emit("intervening_or_ambiguous_release_generation");continue;
        }
        const auto* lives=d.store->metadata_family("thread_lifecycles");
        if(!lives||rows(get(*lives,std::to_string(tid).c_str())).empty()||
           rows(get(*lives,std::to_string(acquire.tid).c_str())).empty()||
           !d.incarnation(tid,acquire.start(),get(release,"end_ns").integer())||
           !d.incarnation(acquire.tid,acquire.start(),acquire.end())) {emit("consumer_thread_lifetime_unverified");continue;}
        row["status"]="generation_observed";row["consumer_process_id"]=*pid;
        row["acquire"]=proof(acquire);row["acquire_sequence"]=proof(*item->sequence);
        row["generation_id"]=stable_identity("buffer-generation",Array{*pid,get(link,"queue_id"),get(link,"buffer_sequence"),proof(acquire),proof(*item->sequence)});
        std::vector<Span> permitted_ranges;
        for(const auto& worker:rows(get(episode,"worker_conclusions")))if(get(worker,"thread_id").integer(-1)==tid)
            for(const auto& span:rows(get(worker,"intervals"))) {
                const I a=std::max({scope.start_ns,acquire.end(),get(span,"start_ns").integer(-1)}),
                        b=std::min({scope.end_ns,release_start,get(span,"end_ns").integer(-1)});
                if(a<b)permitted_ranges.emplace_back(a,b);
            }
        permitted_ranges=unite(std::move(permitted_ranges));row["evidence_ranges_ns"]=span_rows(permitted_ranges);
        Array samples;bool truncated=flag(get(packet,"dependency_budget_truncated"));const auto& functions=d.store->function_rows(tid);
        auto call=std::lower_bound(functions.begin(),functions.end(),permitted_ranges.empty()?release_start:permitted_ranges.front().first,[](const auto& f,I t){return f.start()<t;});
        for(;call!=functions.end()&&call->start()<release_start;++call) {
            poll(c);if(!call->closed||call->asynchronous||call->end()>release_start||call->end()>scope.end_ns||
                call->end()<=call->start()||perfsage::non_stack_marker(call->name(),call->asynchronous))continue;
            if(std::none_of(permitted_ranges.begin(),permitted_ranges.end(),[&](const auto& r){return r.first<=call->start()&&call->end()<=r.second;}))continue;
            if(samples.size()==128){truncated=true;break;}
            Value sample=proof(*call);I known=0,running=0;
            const auto& states=d.store->state_rows(tid);
            auto state=std::lower_bound(states.begin(),states.end(),call->start(),[](const auto& s,I t){return s.end()<=t;});
            for(;state!=states.end()&&state->start()<call->end();++state) {
                const I a=std::max(state->start(),call->start()),b=std::min(state->end(),call->end());
                if(a<b&&state->kind>=1&&state->kind<=5){known+=b-a;if(state->kind==1)running+=b-a;}
            }
            sample["scheduler_coverage_complete"]=known==call->end()-call->start();
            sample["running_ns"]=running;samples.push_back(std::move(sample));
        }
        row["pre_release_calls"]=std::move(samples);row["calls_truncated"]=truncated;
        row["wait_intervals_ns"]=get(packet,"wait_intervals_ns");
        emit("last_use_and_fence_contract_require_source_evidence");
    }
    return Object{{"schema","buffer-release-facts/1"},{"cycles",std::move(cycles)},
        {"accounting","references_only_not_added_to_producer_wait"},{"additional_queries",0}};
}

namespace {
void explanations(const Value& finding,const Value& constraints,const ControlView& c,Array& out,bool components) {
    poll(c);const auto& raw=get(finding,"native_frame_work_facts");
    const auto& hypotheses=rows(get(finding,"hypotheses"));
    if(!hypotheses.empty()&&get(hypotheses.front(),"mechanism").text()=="excluded_by_constraint")return;
    const auto& packet=get(raw,"buffer_backpressure");
    const I tid=get(packet,"thread_id").integer(-1),impact=get(packet,"wait_ns").integer();
    const I a=get(finding,"start_ns").integer(),b=get(finding,"end_ns").integer();
    bool excluded=false;
    for(const auto& id:rows(get(constraints,"exclude_mechanisms")))
        excluded|=id.text()=="bufferqueue_wait"||id.text()=="buffer_wait";
    if(!packet.null()&&get(get(finding,"thread_identity"),"status").text()!="multiple_incarnations"&&
        tid>0&&impact>0&&
        !excluded&&permitted(constraints,tid)) {
        std::string evidence="Buffer 提交／请求调用内实测等待 "+std::to_string(impact/1000000.0)+
            " ms；按生产者等待区间并集计量，不叠加下游线程工作";
        Array marks=rows(get(packet,"producer_markers"));bool linked=false;
        for(const auto& episode:rows(get(packet,"episodes")))for(const auto& link:rows(get(episode,"release_links"))) {
            linked|=flag(get(link,"queue_identity_confirmed"));marks.push_back(get(link,"release"));
        }
        evidence+=linked?"；已观测同队列释放唤醒链，释放线程不是整段等待的自动责任者":
            "；队列容量／释放端点证据仍不完整，不能仅凭调用名确定 Buffer 不足或 GPU 慢";
        const Value guidance=Object{{"direction",linked?
            "缩短同队列消费到释放的持有周期，将不依赖 Buffer 的工作移到释放之后，并检查异常路径是否及时归还；按已有子调查优化释放链上的 CPU、IO 或锁等待":
            "核对队列占用、请求阻塞分支与释放 Fence；区分容量等待、分配、锁竞争及 GPU 同步后再调整"},
            {"verification","对照同操作等待区间和实际消费／释放，不盲目增加 Buffer 数，不将其他 Surface 更新当作目标正常呈现"},
            {"implementation_locations",Array{
                Object{{"url",oh_source},{"symbol","BufferQueue::ReleaseBufferLocked"},
                    {"path","surface/src/buffer_queue.cpp"},{"line",1118},
                    {"commit","173b05e1bd01657f1743e97bf24427a3855e7e15"}},
                Object{{"url",android_source},{"symbol","BufferQueueProducer::waitForFreeSlotThenRelock"},
                    {"path","libs/gui/BufferQueueProducer.cpp"},{"line",342},
                    {"commit","2827a4a16b0340ecd07c2d5a6c89991799b362bb"}}}}};
        out.emplace_back(Object{{"root_cause_id","bufferqueue_wait"},{"root_cause","BufferQueue 等待阻塞提交"},
            {"source","deterministic_explanation"},{"supplementary",true},{"status","supported"},
            {"thread_id",tid},{"start_ns",a},{"end_ns",b},{"impact_duration_ns",impact},
            {"impact_duration_ms",double(impact)/1e6},{"impact_kind","measured"},
            {"evidence",std::move(evidence)},{"trace_markers",std::move(marks)},
            {"investigation_detail",packet},{"code_guidance",guidance},
            {"code_provenance",Array{Object{{"source",oh_source}},Object{{"source",android_source}}}}});
    }
    if(components)for(const auto* family:{"frame_components","aosp_frame_context_components"})
        for(const auto& part:rows(get(finding,family))) {
            const auto& child=get(part,"finding");if(child.null())continue;
            explanations(child,constraints,c,out,false);
        }
}
}
Value buffer_dependency_explanations(const Value& finding,const ControlView& c) {
    Array out;explanations(finding,get(finding,"constraints"),c,out,true);
    // The common ID merger retains the first owner. A small main-thread wait
    // must not hide a larger RT wait; other scopes remain merged evidence.
    std::stable_sort(out.begin(),out.end(),[](const auto& a,const auto& b) {
        return get(a,"impact_duration_ns").integer()>get(b,"impact_duration_ns").integer();
    });
    return out;
}
}
