#include "trace_time.h"
#include "unit_presentation_ledger.h"

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstddef>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace perfsage::unit {
namespace {
using O=facts::Object;
using A=facts::Array;

const Value& member(const Value& value,const char* key){return value.at(key);}
std::string text_of(const Value& value){const auto* p=std::get_if<std::string>(&value.data);return p?*p:std::string();}
const O* object_of(const Value& value){return std::get_if<O>(&value.data);}
I int_of(const Value& value,I fallback=-1){const auto* p=std::get_if<I>(&value.data);return p?*p:fallback;}
bool bool_of(const Value& value){const auto* p=std::get_if<bool>(&value.data);return p&&*p;}
A rows_of(const Value& value){const auto* p=std::get_if<A>(&value.data);return p?*p:A{};}
// Source row identities are decimal strings in the shared index contract.
I row_identity(const Value& value) {
    const auto text=text_of(value);
    if(text.empty())return -1;
    I row=0;const auto parsed=std::from_chars(text.data(),text.data()+text.size(),row);
    return parsed.ec==std::errc{}&&parsed.ptr==text.data()+text.size()?row:-1;
}
// Decimal queue/sequence strings from the shared fact contract.
I number_identity(const std::string& text) {
    if(text.empty())return -1;
    I value=0;const auto parsed=std::from_chars(text.data(),text.data()+text.size(),value);
    return parsed.ec==std::errc{}&&parsed.ptr==text.data()+text.size()?value:-1;
}

Value integer_or_null(I value){return value>=0?Value(value):Value();}
[[maybe_unused]] Value text_or_null(const std::string& value){return value.empty()?Value():Value(value);}
void check_control(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("presentation ledger cancelled");
}

// Interval identity anchors on the observed boundary rows, the display domain
// and the source. A bare "10->11" or a name is never a stable identity.
std::string interval_identity(const std::string& source,const std::string& display,
        I from_row,I to_row,const std::string& incarnation){
    std::string id="interval/"+source+"/"+display+"/"+std::to_string(from_row)+"->"+
        std::to_string(to_row)+"/"+(incarnation.empty()?std::string("none"):incarnation);
    return id;
}

Value opportunity_axis(const Value& policy,const Value& window_row) {
    I period=-1;std::string basis;
    const auto& rate=member(policy,"refresh_hz").null()?member(window_row,"refresh_hz"):member(policy,"refresh_hz");
    if(const auto* hz=std::get_if<double>(&rate.data)) {
        if(*hz>0.0){period=I(1000000.0 / *hz)*1000;basis="configured_rate";}
    } else if(const auto* hz=std::get_if<I>(&rate.data)) {
        if(*hz>0){period=I(1000000.0 / double(*hz))*1000;basis="configured_rate";}
    }
    if(period<0) {
        const I configured=int_of(member(policy,"period_ns"));
        if(configured>0){period=perfsage::microsecond_ns(configured);basis="configured_rate";}
    }
    // Rate and wait-return upper bounds never enumerate opportunities. A
    // present_signals row only carries Trace event time; until a collection
    // declares a display clock/role, no observed tick is claimed.
    return O{{"status",basis.empty()?"unresolved":"estimated"},
        {"basis",basis.empty()?Value("none"):Value(basis)},
        {"period_ns",integer_or_null(period)},{"phase_anchor_ns",Value()},
        {"phase_status","unresolved"},{"clock_kind","unknown"},{"role","unknown"},
        {"time_domain","unknown"},{"delivery_eligible",false},{"source","configured_rate"},
        {"opportunities",A{}}};
}

// One row per observed acquire (generation) and per resource return that no
// acquire consumed. The accessor already produced the source-stable identity;
// this ledger only groups and projects it.
struct LifecycleFact {
    std::string queue,sequence;
    I pid=0;
    I acquire_ns=-1,acquire_row=-1,acquire_tid=0;
    I release_ns=-1,release_row=-1,release_tid=0;
    I layer_anchor_ns=-1,layer_anchor_row=-1;
    // Source-wide boundary evidence from the lifecycle accessor; independent of
    // the query window. A query window is never a predecessor boundary.
    I previous_release_ns=-1;
    bool prior_unresolved=false;
    // Source-wide unique flush candidate inside the proven interval, if any.
    bool submit_bound=false;
    I submit_ns=-1,submit_row=-1;
    std::string submission_instance,generation_status,incarnation,layer_identity;
    bool release_only=false,release_ambiguous=false;
};

// A flush is a submission observation. It never defines a generation; it can
// only be attributed when it is the unique observed flush between the previous
// generation boundary and this acquire.
struct FlushFact {
    std::string queue,sequence,node;
    I time_ns=-1,line=-1,thread_id=0,pid=0;
    bool attributed=false;
};

std::vector<LifecycleFact> lifecycle_facts(const Value& lifecycle) {
    std::vector<LifecycleFact> facts;
    for(const auto& row:rows_of(member(lifecycle,"rows"))) {
        if(!object_of(row))continue;
        LifecycleFact fact;
        fact.queue=text_of(member(row,"queue_id"));
        fact.sequence=text_of(member(row,"sequence"));
        if(fact.queue.empty())continue;
        fact.pid=int_of(member(row,"process_id"),0);
        fact.acquire_ns=int_of(member(row,"acquire_ns"));
        fact.acquire_row=int_of(member(row,"acquire_row"));
        fact.acquire_tid=int_of(member(row,"acquire_thread_id"),0);
        fact.release_ns=int_of(member(row,"release_ns"));
        fact.release_row=int_of(member(row,"release_row"));
        fact.release_tid=int_of(member(row,"release_thread_id"),0);
        fact.layer_anchor_ns=int_of(member(row,"layer_anchor_ns"));
        fact.layer_anchor_row=int_of(member(row,"layer_anchor_row"));
        fact.submission_instance=text_of(member(row,"submission_instance"));
        fact.generation_status=text_of(member(row,"generation_status"));
        fact.incarnation=text_of(member(row,"incarnation_status"));
        fact.layer_identity=text_of(member(row,"layer_identity_status"));
        fact.release_only=text_of(member(row,"fact_kind"))=="release_only";
        fact.release_ambiguous=bool_of(member(row,"release_ambiguous"));
        fact.previous_release_ns=int_of(member(row,"previous_release_ns"));
        fact.prior_unresolved=bool_of(member(row,"prior_generation_unresolved"));
        facts.push_back(std::move(fact));
    }
    return facts;
}

std::vector<FlushFact> flush_facts(const Value& generations) {
    std::vector<FlushFact> flushes;
    for(const auto& row:rows_of(member(generations,"rows"))) {
        if(!object_of(row))continue;
        if(text_of(member(row,"kind"))!="submitted")continue;
        FlushFact flush;
        flush.queue=text_of(member(row,"queue_id"));
        flush.sequence=text_of(member(row,"sequence"));
        flush.node=text_of(member(row,"node"));
        flush.time_ns=int_of(member(row,"time_ns"));
        flush.line=row_identity(member(row,"source_line"));
        if(flush.line<0)flush.line=int_of(member(row,"source_line"));
        flush.thread_id=int_of(member(row,"thread_id"),0);
        flush.pid=int_of(member(row,"process_id"),0);
        if(flush.queue.empty()||flush.time_ns<0)continue;
        flushes.push_back(std::move(flush));
    }
    std::stable_sort(flushes.begin(),flushes.end(),[](const FlushFact& a,const FlushFact& b){
        return std::make_tuple(a.time_ns,a.line)<std::make_tuple(b.time_ns,b.line);});
    return flushes;
}

std::string identity_status(const std::string& observed) {
    if(observed=="candidate")return "candidate";
    if(observed=="ambiguous")return "ambiguous";
    // Missing lifecycle facts stay unresolved; never upgrade to a stable layer.
    return "unresolved";
}
int identity_severity(const std::string& status) {
    return status=="ambiguous"?3:status=="unresolved"?2:status=="candidate"?1:2;
}
void merge_identity(std::string& into,const std::string& candidate) {
    if(identity_severity(candidate)>identity_severity(into))into=candidate;
}

struct LayerKey {
    I pid=0;
    std::string queue;
    I anchor_ns=-1,anchor_row=-1;
    bool lifecycle=false;
    bool operator<(const LayerKey& other) const {
        return std::tie(pid,queue,anchor_ns,anchor_row,lifecycle)<
               std::tie(other.pid,other.queue,other.anchor_ns,other.anchor_row,other.lifecycle);
    }
};

struct LayerAggregate {
    I pid=0,tid=0;
    std::string queue,node,identity;
    bool lifecycle=false;
    std::vector<std::size_t> facts;
    std::vector<std::size_t> flushes;
};

struct Observations {
    A layers;
    I lifecycle_rows=0,generation_rows=0,flush_rows=0,submitted_only=0,incarnation_known=0;
    bool release_observed=false,lifecycle_truncated=false,flush_truncated=false;
    I lifecycle_omitted=0;
};

// The generation index is queried once per source+window. It returns the
// state-at-window-start by probing each resource range, so its actual cost is
// O(resources * log(generations per resource) + emitted rows), not only the
// rows in the window. Truncation is reported, never treated as absence.
Observations layer_observations(const Value& lifecycle,const Value& generations,
        const ContentPathIndex& index,const std::string& source,
        const ControlView& control) {
    Observations result;
    result.lifecycle_truncated=bool_of(member(lifecycle,"truncated"));
    result.lifecycle_omitted=int_of(member(lifecycle,"omitted_rows"),0);
    result.flush_truncated=bool_of(member(generations,"truncated"));
    auto facts=lifecycle_facts(lifecycle);
    auto flushes=flush_facts(generations);
    result.lifecycle_rows=I(facts.size());
    result.flush_rows=I(flushes.size());
    // Queue node identity is a display fact from the shared content index.
    // The producer emits the flush and the consumer observes the acquire, so the
    // queue id (not the emitting pid) is the shared resource key.
    std::map<std::string,std::string> queue_nodes;
    for(const auto& row:rows_of(member(generations,"rows"))) {
        if(!object_of(row))continue;
        const std::string queue=text_of(member(row,"queue_id")),node=text_of(member(row,"node"));
        if(!queue.empty()&&!node.empty()&&!queue_nodes.count(queue))
            queue_nodes.emplace(queue,node);
    }
    // Submit association uses only shared source facts: the accessor's
    // source-wide previous return / unresolved-predecessor evidence and the
    // content index's source-wide flush count in the proven interval. A window
    // boundary is never a predecessor boundary, and in-window uniqueness is
    // never source-wide uniqueness. Without a trusted lower boundary or a
    // single source-wide candidate the association stays unresolved.
    std::set<I> bound_flush_rows;
    for(std::size_t i=0;i<facts.size();++i) {
        if(facts[i].release_only||facts[i].acquire_ns<0)continue;
        ++result.generation_rows;
        if(facts[i].incarnation!="unavailable"&&!facts[i].incarnation.empty())++result.incarnation_known;
        if(facts[i].release_ns>=0)result.release_observed=true;
        if(facts[i].prior_unresolved)continue;
        const I queue=number_identity(facts[i].queue),sequence=number_identity(facts[i].sequence);
        if(queue<0||sequence<0)continue;
        // previous_release_ns < 0 means no earlier observed return at all; the
        // candidate interval starts at the trace origin, still a source fact.
        const I lower=facts[i].previous_release_ns;
        const Value candidates=index.flush_candidates(queue,sequence,
            lower<0?0:lower+1,facts[i].acquire_ns,1,control);
        if(int_of(member(candidates,"count"),0)!=1)continue;
        const auto rows=rows_of(member(candidates,"rows"));
        if(rows.empty())continue;
        facts[i].submit_bound=true;
        facts[i].submit_ns=int_of(member(rows.front(),"time_ns"));
        facts[i].submit_row=int_of(member(rows.front(),"source_line"));
        bound_flush_rows.insert(facts[i].submit_row);
    }
    // A window flush is attributed only when it is the exact source-wide
    // candidate; every other window flush stays its own observation.
    for(auto& flush:flushes)if(bound_flush_rows.count(flush.line))flush.attributed=true;
    // Layers are observation groups keyed by pid/queue and the real first
    // observed anchor row. A (pid,queue) anchor is a display hint only and
    // never proves a stable layer, so identity stays candidate/ambiguous/
    // unresolved and same-name rebuilds are not merged into "unique".
    std::map<LayerKey,LayerAggregate> layers;
    std::map<std::string,LayerKey> lifecycle_layer;
    std::set<std::string> ambiguous_queues;
    for(std::size_t i=0;i<facts.size();++i) {
        const auto& fact=facts[i];
        I anchor_ns=fact.layer_anchor_ns;
        I anchor_row=fact.layer_anchor_row;
        if(anchor_ns<0||anchor_row<0) {
            anchor_ns=fact.acquire_ns>=0?fact.acquire_ns:fact.release_ns;
            anchor_row=fact.acquire_ns>=0?fact.acquire_row:fact.release_row;
        }
        const LayerKey key{fact.pid,fact.queue,anchor_ns,anchor_row,true};
        auto [position,inserted]=layers.emplace(key,LayerAggregate{});
        auto& layer=position->second;
        if(inserted) {
            layer.pid=fact.pid;layer.queue=fact.queue;layer.lifecycle=true;
            layer.identity=identity_status(fact.layer_identity);
            layer.tid=fact.acquire_ns>=0?fact.acquire_tid:fact.release_tid;
            const auto node=queue_nodes.find(fact.queue);
            if(node!=queue_nodes.end())layer.node=node->second;
        } else {
            merge_identity(layer.identity,identity_status(fact.layer_identity));
        }
        layer.facts.push_back(i);
        const auto existing=lifecycle_layer.find(fact.queue);
        if(existing==lifecycle_layer.end())lifecycle_layer.emplace(fact.queue,key);
        else if(existing->second.pid!=key.pid||existing->second.anchor_ns!=key.anchor_ns||
                existing->second.anchor_row!=key.anchor_row)ambiguous_queues.insert(fact.queue);
    }
    for(std::size_t i=0;i<flushes.size();++i) {
        const auto& flush=flushes[i];
        const auto existing=ambiguous_queues.count(flush.queue)?lifecycle_layer.end():
            lifecycle_layer.find(flush.queue);
        LayerKey key;
        if(existing!=lifecycle_layer.end()) {
            key=existing->second;
        } else {
            I anchor=-1;
            for(const auto& row:rows_of(member(generations,"rows"))) {
                if(!object_of(row))continue;
                if(text_of(member(row,"queue_id"))!=flush.queue)continue;
                const I identity=row_identity(member(row,"instance_anchor"));
                if(identity>=0){anchor=identity;break;}
            }
            if(anchor<0)anchor=flush.line;
            key=LayerKey{flush.pid,flush.queue,-1,anchor,false};
        }
        auto [position,inserted]=layers.emplace(key,LayerAggregate{});
        auto& layer=position->second;
        if(inserted) {
            layer.pid=flush.pid;layer.queue=flush.queue;layer.lifecycle=false;
            layer.identity="unresolved";layer.tid=flush.thread_id;
            if(!flush.node.empty())layer.node=flush.node;
            else {
                const auto node=queue_nodes.find(flush.queue);
                if(node!=queue_nodes.end())layer.node=node->second;
            }
        }
        layer.flushes.push_back(i);
        if(!flushes[i].attributed)++result.submitted_only;
    }
    struct EventRow {I time_ns;int rank;std::string reference;O row;};
    for(const auto& [key,layer]:layers) {
        std::vector<EventRow> events;
        for(const auto fact_index:layer.facts) {
            const auto& fact=facts[fact_index];
            if(fact.acquire_ns>=0)
                events.push_back({fact.acquire_ns,1,"row/"+std::to_string(fact.acquire_row),
                    O{{"kind","acquired"},{"time_ns",fact.acquire_ns},
                      {"source","buffer_dependency_index"},
                      {"evidence_ref","row/"+std::to_string(fact.acquire_row)},
                      {"status","observed"}}});
            if(fact.release_ns>=0)
                events.push_back({fact.release_ns,2,"row/"+std::to_string(fact.release_row),
                    O{{"kind","released"},{"time_ns",fact.release_ns},
                      {"source","buffer_dependency_index"},
                      {"evidence_ref","row/"+std::to_string(fact.release_row)},
                      {"status","observed"}}});
        }
        for(const auto flush_index:layer.flushes) {
            const auto& flush=flushes[flush_index];
            events.push_back({flush.time_ns,0,"row/"+std::to_string(flush.line),
                O{{"kind","submitted"},{"time_ns",flush.time_ns},
                  {"source","content_path_index"},
                  {"evidence_ref","row/"+std::to_string(flush.line)},
                  {"status","observed"}}});
        }
        std::stable_sort(events.begin(),events.end(),[](const EventRow& a,const EventRow& b){
            if(a.time_ns!=b.time_ns)return a.time_ns<b.time_ns;
            if(a.rank!=b.rank)return a.rank<b.rank;
            return a.reference<b.reference;});
        A event_rows;
        for(auto& event:events)event_rows.push_back(Value(std::move(event.row)));
        struct SubmissionRow {I key;std::string instance;O row;};
        std::vector<SubmissionRow> submissions;
        for(const auto fact_index:layer.facts) {
            const auto& fact=facts[fact_index];
            if(fact.release_only||fact.acquire_ns<0)continue;
            const bool bound=fact.submit_bound&&fact.submit_ns>=0;
            O row{{"submission_instance",fact.submission_instance},
                {"queue_id",fact.queue},{"sequence",fact.sequence},
                {"submit_ns",bound?Value(fact.submit_ns):Value()},
                {"submit_kind",bound?"flush":"unknown"},
                {"submit_association",bound?"same_queue_sequence_before_acquire":"unresolved"},
                {"submission_status","generation"},
                {"release_ns",fact.release_ns>=0?Value(fact.release_ns):Value()},
                {"generation_status",fact.generation_status.empty()?"unresolved":fact.generation_status},
                {"release_ambiguous",fact.release_ambiguous},
                {"submit_evidence_ref",bound?Value("row/"+std::to_string(fact.submit_row)):Value()}};
            const I key=bound?fact.submit_ns:fact.acquire_ns;
            submissions.push_back({key,fact.submission_instance,std::move(row)});
        }
        for(const auto flush_index:layer.flushes) {
            const auto& flush=flushes[flush_index];
            if(flush.attributed)continue;
            const std::string instance="submission-candidate/"+source+"/"+flush.queue+"/"+
                flush.sequence+"/"+std::to_string(flush.line);
            O row{{"submission_instance",instance},
                {"queue_id",flush.queue},{"sequence",flush.sequence},
                {"submit_ns",flush.time_ns},{"submit_kind","flush"},
                {"submit_association","unresolved"},{"submission_status","submitted_only"},
                {"release_ns",Value()},{"generation_status","unresolved"},
                {"release_ambiguous",false},{"submit_evidence_ref",Value()}};
            submissions.push_back({flush.time_ns,instance,std::move(row)});
        }
        std::stable_sort(submissions.begin(),submissions.end(),[](const SubmissionRow& a,const SubmissionRow& b){
            if(a.key!=b.key)return a.key<b.key;
            return a.instance<b.instance;});
        A submission_rows;
        for(auto& submission:submissions)
            submission_rows.push_back(Value(std::move(submission.row)));
        const std::string instance=layer.lifecycle?
            "layer/"+source+"/"+std::to_string(layer.pid)+"/"+layer.queue+"/"+
                std::to_string(key.anchor_ns)+"/"+std::to_string(key.anchor_row):
            "layer/"+source+"/"+std::to_string(layer.pid)+"/"+layer.queue+"/queue/"+
                std::to_string(key.anchor_row);
        O layer_row{{"instance_id",instance},{"queue_id",layer.queue},
            {"node_id",layer.node.empty()?Value():Value(layer.node)},
            {"surface_name",Value()},
            {"pid",layer.pid>0?Value(layer.pid):Value()},
            {"tid",layer.tid>0?Value(layer.tid):Value()},
            {"thread_incarnation",Value()},{"role_candidate","unknown"},
            {"identity_status",layer.identity},{"events",std::move(event_rows)},
            {"submissions",std::move(submission_rows)}};
        result.layers.push_back(Value(std::move(layer_row)));
    }
    return result;
}

// Commit rows come from the collected CommitLayers markers. batch identity is
// the source row; names/size are candidates and never a stable layer identity.
Value commit_rows_from(const Value& commit_facts,const std::string& source){
    A commits;
    for(const auto& row:rows_of(member(commit_facts,"rows"))) {
        const I tid=int_of(member(row,"thread_id"),0),line=int_of(member(row,"source_line"));
        A layers;
        for(const auto& layer:rows_of(member(row,"layers")))
            layers.push_back(O{{"surface_name",member(layer,"surface_name")},
                {"zorder",member(layer,"zorder")},{"queue_id",Value()},{"node_id",Value()},
                {"identity_status",member(layer,"identity_status")}});
        commits.push_back(O{{"batch_id","batch/"+source+"/"+std::to_string(tid)+"/"+std::to_string(line)},
            {"display",Value()},{"vsync_id",member(row,"vsync_id")},
            {"now_ns",member(row,"now_ns")},
            {"commit_start_ns",int_of(member(row,"commit_start_ns"),0)},
            {"commit_end_ns",int_of(member(row,"commit_end_ns"),0)},
            {"commit_tid",tid},{"commit_incarnation",Value()},
            {"declared_size",member(row,"declared_size")},
            {"parsed_layer_count",int_of(member(row,"parsed_layer_count"),0)},
            {"names_count_matches_size",bool_of(member(row,"names_count_matches_size"))},
            {"names_truncated",bool_of(member(row,"names_truncated"))},
            {"layer_identity_complete",false},
            {"names_complete",bool_of(member(row,"names_complete"))},
            {"layers",std::move(layers)},{"status",text_of(member(row,"status"))},
            {"reason",text_of(member(row,"reason"))}});
    }
    return O{{"rows",commits},{"status",commits.empty()?"unavailable":"partial"}};
}

// Reuse the exported fact-family receipt. A whole-family complete receipt is
// only raw-family coverage; marker-specific families stay partial below.
Value family_coverage_row(const facts::Store& store,const std::string& family) {
    const Value& root=member(store.metadata,"fact_family_coverage");
    const Value& families=root.null()?Value():member(root,"families");
    const Value& receipt=member(families,family.c_str());
    if(!object_of(receipt))return O{{"family",family},{"source_api","unavailable"},
        {"marker_specific",false},{"status","unavailable"},{"row_count",0},
        {"coverage",Value()},{"reason","fact_family_coverage_receipt_missing"}};
    const std::string raw=text_of(member(receipt,"status"));
    const bool complete=bool_of(member(receipt,"complete"));
    const std::string status=complete?"complete":raw=="partial"?"partial":"unavailable";
    A coverage;
    const I a=int_of(member(receipt,"coverage_start_ns")),b=int_of(member(receipt,"coverage_end_ns"));
    if(a>=0&&b>=a)coverage.push_back(Value(A{a,b}));
    return O{{"family",family},{"source_api","fact_family_coverage"},{"marker_specific",false},
        {"status",status},{"row_count",int_of(member(receipt,"row_count"),0)},
        {"coverage",coverage.empty()?Value():Value(coverage)},
        {"reason",text_of(member(receipt,"reason"))}};
}

std::string coverage_source_status(const Value& coverage) {
    const std::string status=text_of(member(coverage,"status"));
    return status=="complete"?"observed":status=="partial"?"partial":"unavailable";
}

} // namespace

// One bounded scan per source: present_signals rows are sorted by Trace event
// time so later windows use a lower_bound. The event time is not a display
// clock; no display-domain role is inferred from the family name.
std::shared_ptr<const PresentSignalFacts> load_present_signals(const facts::Store& store,
        const ControlView& control) {
    auto facts=std::make_shared<PresentSignalFacts>();
    std::size_t visited=0;
    for(const auto row:store.event_rows("present_signals")) {
        if((visited++&1023u)==0)check_control(control);
        const I time=row.at("signal_ns").integer(-1);
        if(time<0)continue;
        PresentSignalFact fact;
        fact.display=row.at("display_id").text();
        if(fact.display.empty())fact.display="default";
        fact.event_name=row.at("event_name").text();
        fact.layer=row.at("layer_id").text();
        fact.sequence=row.at("sequence_id").text();
        fact.time_ns=time;
        fact.slot=row.at("slot_index").integer(-1);
        fact.virtual_display=bool_of(row.at("virtual_display"));
        fact.active_known=bool_of(row.at("active_range_known"));
        fact.refresh_hz=row.at("refresh_hz");
        const auto& evidence=row.at("evidence_ref");
        if(!evidence.null()) {
            fact.evidence_ref=evidence;
            fact.line=evidence.at("source_line").integer(-1);
        }
        facts->push_back(std::move(fact));
    }
    std::stable_sort(facts->begin(),facts->end(),[](const PresentSignalFact& a,const PresentSignalFact& b){
        return std::make_tuple(a.time_ns,a.line,a.event_name,a.display)<
               std::make_tuple(b.time_ns,b.line,b.event_name,b.display);});
    check_control(control);
    return facts;
}

Value build_presentation_ledger(const Value& fence_match,const ContentPathIndex& index,
        const BufferDependencyIndex& buffer_dependencies,const FramePresentationIndex& presentation_index,
        const facts::Store& store,const PresentSignalFacts& signal_facts,const Value& window_row,
        I source_index,const Value& descriptor,I start_ns,I end_ns,const Value& policy,
        const ControlView& control) {
    (void)source_index;(void)descriptor;
    const std::string source=text_of(member(window_row,"source_id"));
    const std::string platform=text_of(member(window_row,"platform"));
    const auto& boundary=member(fence_match,"boundary");
    const bool has_boundary=object_of(boundary)!=nullptr;
    constexpr std::size_t interval_limit=32,buffer_limit=128,frame_limit=128,
        commit_limit=32,signal_limit=256;
    // One lower_bound + a window-sized iteration; cap stops the scan instead of
    // continuing through the whole family.
    bool signals_truncated=false;
    std::size_t signal_examined=0;
    std::vector<const PresentSignalFact*> window_signals;
    const auto signal_first=std::lower_bound(signal_facts.begin(),signal_facts.end(),start_ns,
        [](const PresentSignalFact& fact,I stamp){return fact.time_ns<stamp;});
    for(auto cursor=signal_first;cursor!=signal_facts.end()&&cursor->time_ns<end_ns;++cursor) {
        ++signal_examined;
        if((signal_examined&255u)==0)check_control(control);
        if(window_signals.size()>=signal_limit){signals_truncated=true;break;}
        window_signals.push_back(&*cursor);
    }
    const Value pairs=index.fence_wait_pairs(start_ns,end_ns,interval_limit,control);
    const bool intervals_truncated=bool_of(member(pairs,"truncated"));
    A intervals;
    if(const auto* rows=std::get_if<A>(&member(pairs,"rows").data))for(const auto& pair:*rows) {
        const std::string pair_display=text_of(member(pair,"display"));
        const I from_serial=int_of(member(pair,"from_serial"));
        const I to_serial=int_of(member(pair,"to_serial"));
        const I from_end=int_of(member(pair,"from_end_ns"));
        const I to_end=int_of(member(pair,"to_end_ns"));
        const I from_row=int_of(member(pair,"from_row"));
        const I to_row=int_of(member(pair,"to_row"));
        intervals.push_back(O{{"interval_id",interval_identity(source,pair_display,from_row,to_row,std::string())},
            {"from_serial",integer_or_null(from_serial)},{"to_serial",integer_or_null(to_serial)},
            {"display",pair_display}, {"from_end_ns",integer_or_null(from_end)},
            {"to_end_ns",integer_or_null(to_end)},
            {"gap_ns",(from_end>=0&&to_end>from_end)?Value(to_end-from_end):Value()},
            {"boundary_status","observed"},
            {"timestamp_semantics","wait_return_upper_bound"},
            {"opportunity_axis",opportunity_axis(policy,window_row)},
            {"evidence_state","observed"}});
    }

    // Display signals: wait-return upper bounds and real explicit present
    // signals share one ordered fact stream; only explicit signals can enumerate
    // observed ticks, and none is a delivery deadline before M3.
    struct SignalRow {I time_ns;std::string tie;O row;};
    std::vector<SignalRow> signal_rows;
    if(const auto* rows=std::get_if<A>(&member(pairs,"rows").data))for(const auto& pair:*rows)
        for(const auto* edge:{"from_serial","to_serial"}) {
            const bool from=std::string(edge)=="from_serial";
            const I time=from?int_of(member(pair,"from_end_ns")):int_of(member(pair,"to_end_ns"));
            signal_rows.push_back({time,"wait/"+text_of(member(pair,"display"))+"/"+std::string(edge),
                O{{"display",text_of(member(pair,"display"))},
                {"serial",integer_or_null(int_of(member(pair,edge)))},{"time_ns",time},
                {"semantics","wait_return_upper_bound"},{"signal_status","unknown"},
                {"refresh_hz",member(policy,"refresh_hz")},{"active_known",Value()},
                {"idle",Value()},{"intentional_limit",Value()},{"virtual_display",Value()},
                {"thread_incarnation",Value()},{"source","fence_wait_stream"},
                {"clock_kind","unknown"},{"role","unknown"},{"time_domain","unknown"},
                {"delivery_eligible",false}}});
        }
    // Configured present-signal events are observed signal candidates only.
    // signal_ns is Trace event time; no display clock mapping or presentation
    // deadline is inferred from the family name or adapter event names.
    for(const auto* tick:window_signals) {
        signal_rows.push_back({tick->time_ns,"tick/"+tick->display+"/"+tick->event_name,
            O{{"display",tick->display},{"serial",Value()},{"time_ns",tick->time_ns},
            {"semantics","configured_present_signal"},{"signal_status","unknown"},
            {"signal_basis","configured_event_name"},
            {"refresh_hz",tick->refresh_hz},{"active_known",tick->active_known},
            {"idle",Value()},{"intentional_limit",Value()},
            {"virtual_display",tick->virtual_display},{"thread_incarnation",Value()},
            {"layer_id",tick->layer.empty()?Value():Value(tick->layer)},
            {"sequence_id",tick->sequence.empty()?Value():Value(tick->sequence)},
            {"slot_index",integer_or_null(tick->slot)},{"event_name",tick->event_name},
            {"source","present_signals"},{"clock_kind","trace"},
            {"role","presentation_tick"},{"role_basis","configured_present_signal"},
            {"time_domain","unknown"},{"timestamp_semantics","trace_event_time"},
            {"delivery_eligible",false},{"evidence_ref",tick->evidence_ref}}});
    }
    std::stable_sort(signal_rows.begin(),signal_rows.end(),[](const SignalRow& a,const SignalRow& b){
        if(a.time_ns!=b.time_ns)return a.time_ns<b.time_ns;
        return a.tie<b.tie;});
    A signals;
    for(auto& signal:signal_rows)signals.push_back(Value(std::move(signal.row)));

    // Shared Buffer lifecycle facts: acquire/release generations and the raw
    // releases that no generation consumed. Flushes stay submission observations.
    const Value lifecycle=buffer_dependencies.buffer_lifecycle(start_ns,end_ns,buffer_limit,control);
    const Value generations=index.queue_generations(start_ns,end_ns,buffer_limit,control);
    auto observations=layer_observations(lifecycle,generations,index,source,control);

    // FrameTimeline rows: real tokens/time/domain/layer candidates only.
    const Value frames=presentation_index.window_facts(start_ns,end_ns,source,frame_limit,control);
    const std::string frames_status=text_of(member(frames,"status"));
    const std::string frames_reason=text_of(member(frames,"reason"));
    const bool frames_truncated=bool_of(member(frames,"truncated"));
    const A frame_rows=rows_of(member(frames,"rows"));

    // Commit layer facts from collected CommitLayers markers.
    const Value commit_facts=index.commit_facts(start_ns,end_ns,commit_limit,control);
    const Value commits=commit_rows_from(commit_facts,source);
    const A commit_rows=rows_of(member(commits,"rows"));
    const bool commits_truncated=bool_of(member(commit_facts,"truncated"));

    const Value binder_coverage=family_coverage_row(store,"binder");
    const Value signals_coverage=family_coverage_row(store,"present_signals");
    const Value lifecycle_coverage=family_coverage_row(store,"thread_lifecycle");
    Value frames_coverage;
    const Value frames_receipt=family_coverage_row(store,"frame_timeline");
    if(text_of(member(frames_receipt,"source_api"))=="fact_family_coverage")
        frames_coverage=Value(frames_receipt);
    else if(frames_status=="observed") {
        // Import success is not proof of complete FT capture or trace-wide
        // coverage, so keep the family observed but never claim complete over
        // store.first/last without an explicit receipt.
        frames_coverage=O{{"family","frame_timeline"},{"source_api","fact_capabilities_frame_timeline"},
            {"marker_specific",false},{"status","partial"},
            {"row_count",int_of(member(frames,"row_count"),0)},
            {"coverage",Value()},
            {"reason","frame_timeline_import_succeeded_family_coverage_not_recorded"}};
    } else {
        frames_coverage=O{{"family","frame_timeline"},{"source_api","fact_capabilities_frame_timeline"},
            {"marker_specific",false},{"status","unavailable"},
            {"row_count",int_of(member(frames,"row_count"),0)},{"coverage",Value()},
            {"reason",frames_reason}};
    }

    const bool truncated=intervals_truncated||signals_truncated||
        observations.lifecycle_truncated||observations.flush_truncated||frames_truncated||
        commits_truncated;
    const bool buffer_truncated=observations.lifecycle_truncated||observations.flush_truncated;

    A sources;
    sources.push_back(O{{"kind","buffer_queue"},
        {"status",observations.lifecycle_rows==0&&observations.flush_rows==0?"unavailable":
            buffer_truncated?"partial":"observed"},
        {"row_count",observations.lifecycle_rows+observations.flush_rows},
        {"coverage",Value()},{"reason","buffer_lifecycle_accessor"}});
    std::string signal_status=coverage_source_status(signals_coverage);
    if(signal_status=="unavailable"&&!signals.empty())signal_status="partial";
    sources.push_back(O{{"kind","display_signal"},{"status",signal_status},
        {"row_count",I(signals.size())},
        {"coverage",member(signals_coverage,"coverage")},
        {"reason",text_of(member(signals_coverage,"reason"))}});
    sources.push_back(O{{"kind","lifecycle"},{"status",coverage_source_status(lifecycle_coverage)},
        {"row_count",observations.incarnation_known},
        {"coverage",member(lifecycle_coverage,"coverage")},
        {"reason",text_of(member(lifecycle_coverage,"reason"))}});
    sources.push_back(O{{"kind","frame_timeline"},
        {"status",frames_status=="observed"?(frames_truncated?"partial":"observed"):"unavailable"},
        {"row_count",I(frame_rows.size())},
        {"coverage",member(frames_coverage,"coverage")},{"reason",frames_reason}});
    sources.push_back(O{{"kind","request"},{"status","unavailable"},{"row_count",0},
        {"coverage",Value()},{"reason","request_facts_remain_m4"}});

    A coverage;
    coverage.push_back(O{{"family","flush_marker"},{"source_api","local_index_observation"},
        {"marker_specific",false},{"status","partial"},
        {"row_count",observations.flush_rows},{"coverage",Value()},
        {"reason","no_marker_specific_coverage_api"}});
    coverage.push_back(O{{"family","acquire_marker"},{"source_api","local_index_observation"},
        {"marker_specific",false},{"status","partial"},
        {"row_count",observations.generation_rows},{"coverage",Value()},
        {"reason","no_marker_specific_coverage_api"}});
    coverage.push_back(O{{"family","commit_marker"},{"source_api","local_index_observation"},
        {"marker_specific",false},{"status","partial"},
        {"row_count",I(commit_rows.size())},{"coverage",Value()},
        {"reason","no_marker_specific_coverage_api"}});
    coverage.push_back(Value(binder_coverage));
    coverage.push_back(Value(signals_coverage));
    coverage.push_back(Value(frames_coverage));
    coverage.push_back(Value(lifecycle_coverage));

    A missing;
    if(!observations.release_observed)missing.push_back(O{{"id","missing:buffer_queue_release"}});
    if(frames_status!="observed")missing.push_back(O{{"id","missing:frame_timeline"}});
    for(const char* id:{"missing:choreographer","missing:hwc_layer_binding"})
        missing.push_back(O{{"id",id}});
    if(coverage_source_status(binder_coverage)=="unavailable")
        missing.push_back(O{{"id","missing:binder_transactions"}});
    if(observations.submitted_only>0)missing.push_back(O{{"id","missing:submission_identity"}});
    for(const auto& commit:commit_rows)
        if(!bool_of(member(commit,"layer_identity_complete"))) {
            missing.push_back(O{{"id","missing:commit_layer_identity"}});break;
        }

    A truncated_scopes;
    if(intervals_truncated)truncated_scopes.push_back(O{{"kind","interval"},
        {"source_id",source},{"id","fence_wait_pairs"},{"scope","window"},
        {"affected_rows",Value()},{"limit",I(interval_limit)},{"reason","row_cap"}});
    if(observations.lifecycle_truncated)truncated_scopes.push_back(O{{"kind","submission"},
        {"source_id",source},{"id","buffer_lifecycle"},{"scope","window"},
        {"affected_rows",observations.lifecycle_omitted},
        {"limit",I(buffer_limit)},{"reason","row_cap"}});
    if(observations.flush_truncated)truncated_scopes.push_back(O{{"kind","event"},
        {"source_id",source},{"id","queue_generations"},{"scope","window"},
        // Only a cap flag is exposed: never invent an omitted row count.
        {"affected_rows",Value()},{"limit",I(buffer_limit)},{"reason","row_cap"}});
    if(frames_truncated)truncated_scopes.push_back(O{{"kind","frame_timeline"},
        {"source_id",source},{"id","frame_timeline"},{"scope","window"},
        {"affected_rows",Value()},{"limit",I(frame_limit)},{"reason","row_cap"}});
    if(commits_truncated)truncated_scopes.push_back(O{{"kind","commit"},
        {"source_id",source},{"id","commit_layers"},{"scope","window"},
        {"affected_rows",Value()},{"limit",I(commit_limit)},{"reason","row_cap"}});
    if(signals_truncated)truncated_scopes.push_back(O{{"kind","coverage"},
        {"source_id",source},{"id","present_signals"},{"scope","window"},
        {"affected_rows",Value()},{"limit",I(signal_limit)},{"reason","row_cap"}});

    return O{{"schema","presentation-ledger-facts/1"},{"mode","diagnose"},
        {"status",truncated?"partial":has_boundary?"observed":"partial"},{"truncated",truncated},
        {"window",O{{"source_id",source},{"row",int_of(member(window_row,"row"))},
            {"start_ns",start_ns},{"end_ns",end_ns},
            {"platform",platform.empty()?Value():Value(platform)},
            {"entry_kind","fence_interval"}}},
        {"sources",sources},{"fence_intervals",intervals},
        {"layer_observations",std::move(observations.layers)},
        {"commits",Value(commit_rows)},
        {"display_signals",signals},
        {"frame_timeline",Value(frame_rows)},{"presentation_evidence",A{}},
        {"requests",O{{"status","unavailable"},{"rows",A{}}}},
        {"scan",O{{"frame_timeline",member(frames,"scan")},
            {"commit",member(commit_facts,"scan")},
            {"present_signals",O{{"strategy","time_sorted_lower_bound"},
                {"family_rows",I(signal_facts.size())},
                {"rows_examined",I(signal_examined)}}}}},
        {"coverage",coverage},{"missing",missing},{"truncated_scopes",truncated_scopes}};
}
} // namespace perfsage::unit
