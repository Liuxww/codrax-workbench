#include "unit_lifecycle_facts.h"
#include "priority_semantics.h"
#include "public_lifecycle.h"
#include "cpu_frequency_domains.h"
#include "analysis_core.h"
#include "interval_sets.h"
#include "lock_owner_resolution.h"
#include <algorithm>
#include <string_view>
#include <set>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
const Value& get(const Value& value,const std::string& key) {
    static const Value empty;
    return std::holds_alternative<Object>(value.data)?value.at(key):empty;
}
const Array& rows(const Value& value) {
    static const Array empty;
    return std::holds_alternative<Array>(value.data)?value.items():empty;
}
Value get(const facts::MetadataRow& row,const std::string& key){return row.at(key);}
void poll(const ControlView& control){if(control.cancelled&&*control.cancelled)throw std::runtime_error("native analysis cancelled");}
constexpr I bound=9007199254740991LL;
I epoch(const facts::Store& store,I tid,I stamp) {
    const auto& lives=rows(get(get(store.metadata,"thread_lifecycles"),std::to_string(tid)));
    auto row=std::upper_bound(lives.begin(),lives.end(),stamp,[](I time,const Value& value){return time<get(value,"start_ns").integer();});
    if(row==lives.begin())return -1;--row;
    return (get(*row,"end_ns").null()||stamp<get(*row,"end_ns").integer())?get(*row,"incarnation").integer(-1):-1;
}
I pid(const facts::Store& store,I tid){const auto* value=store.process_id(tid);return value?*value:-1;}
Value priority(const facts::Store& store,I tid,I end,I direction) {
    const facts::Point* point=nullptr;
    for(I actor:{tid,pid(store,tid)}) {
        const auto& values=store.point_rows("priorities",actor);
        auto item=std::lower_bound(values.begin(),values.end(),end,[](const auto& value,I stamp){return value.stamp<stamp;});
        if(item!=values.begin()){point=&*std::prev(item);break;}
    }
    Value output=Value::object();
    if(point){output["target_scheduler_priority"]=point->a();output["priority_semantics"]=perfsage::analysis::priority_semantics_name(direction);}
    return output;
}
}
struct LifecycleFactsSource::Data {
    const facts::Store* store=nullptr;void* handle=nullptr;I priority_direction=0;
    std::vector<facts::MetadataRow> events;
    std::vector<const facts::Function*> tasks;
    std::vector<const facts::Function*> lock_inputs;
    std::vector<const facts::Wake*> lock_wakes;
    std::vector<const Value*> async_inputs;
    std::map<I,std::vector<facts::MetadataRow>> endpoint_pairs;
    std::map<I,std::vector<const Value*>> explicit_records;
    std::map<I,std::vector<I>> function_end_prefix;
    std::map<I,std::vector<const facts::Function*>> lock_rows;
    std::unique_ptr<perfsage::analysis::CpuFrequencyDomains> frequencies;
    I max_queries=8,max_depth=3,minimum_lock_wait_ns=0;
    ~Data(){if(handle)perfsage_public_lifecycle_free(handle);}
};
LifecycleFactsSource::LifecycleFactsSource(const facts::Store& store,const Value& policy,const ControlView& control,I direction,I minimum_lock_wait_ns):data_(std::make_unique<Data>()) {
    if(minimum_lock_wait_ns<0)throw std::invalid_argument("invalid minimum lock wait");
    data_->minimum_lock_wait_ns=minimum_lock_wait_ns;
    if(direction<0)direction=perfsage::analysis::resolve_priority_semantics({},store.metadata.at("source_format").text(),{}).direction;
    if(direction>2)throw std::invalid_argument("invalid scheduler priority direction");
    data_->priority_direction=direction;
    data_->store=&store;std::vector<PerfsageBinderEvent> events;std::set<I> participants;
    data_->max_queries=std::max<I>(0,std::min<I>(32,get(policy,"max_explanation_queries").integer(8)));
    data_->max_depth=std::max<I>(0,std::min<I>(8,get(policy,"explanation_max_depth").integer(3)));
    for(const auto event:store.event_rows("binder_events")) {
        if((events.size()&1023u)==0)poll(control);
        const auto kind=get(event,"event").text();if(kind!="binder_transaction"&&kind!="binder_transaction_received")continue;
        const I tid=get(event,"emitter_tid").integer(-1),stamp=get(event,"timestamp_ns").integer(-1);
        if(tid<=0||stamp<0||get(event,"transaction").null())continue;
        events.push_back({stamp,tid,pid(store,tid),epoch(store,tid,stamp),get(event,"reply").integer(-1),
            get(event,"flags").integer(-1),get(event,"dest_thread").integer(-1),get(event,"dest_proc").integer(-1),
            static_cast<std::uint64_t>(get(event,"transaction").integer()),I(kind=="binder_transaction_received"),I(data_->events.size())});
        data_->events.push_back(event);participants.insert(tid);
    }
    std::vector<PerfsageLifecycleFunction> functions,lock_functions;
    for(const auto& thread:store.function_threads())for(const auto& function:thread.second) {
        if((functions.size()&1023u)==0)poll(control);
        const auto& name=function.name();
        constexpr std::string_view marker="contention";
        if(function.end()>function.start()&&std::search(name.begin(),name.end(),marker.begin(),marker.end(),
            [](char actual,char lower){return actual==lower||actual==lower-('a'-'A');})!=name.end()) {
            const I owner=pid(store,thread.first),incarnation=epoch(store,owner,function.start());
            const bool complete=function.closed&&!function.asynchronous&&incarnation>0&&
                incarnation==epoch(store,owner,function.end()-1);
            lock_functions.push_back({function.start(),function.end(),thread.first,owner,incarnation,I(complete),name.c_str()});
            data_->lock_inputs.push_back(&function);data_->lock_rows[thread.first].push_back(&function);participants.insert(thread.first);
        }
        if(name.rfind("FFRT",0)&&name.rfind("H:FFRT",0)&&name.rfind("FFWK|",0)&&name.rfind("H:FFWK|",0)&&
                name.rfind("FFBK",0)&&name.rfind("H:FFBK",0)&&name.rfind("P ",0)&&name.rfind("H:P ",0)&&
                name.rfind("P[sq_",0)&&name.rfind("H:P[sq_",0))continue;
        const I owner=pid(store,thread.first),incarnation=epoch(store,owner,function.start());
        const I last=std::max(function.start(),function.end()-1);
        const bool complete=function.closed&&!function.asynchronous&&incarnation>0&&
            incarnation==epoch(store,owner,last)&&epoch(store,thread.first,function.start())>0&&
            epoch(store,thread.first,function.start())==epoch(store,thread.first,last);
        functions.push_back({function.start(),function.end(),thread.first,owner,incarnation,I(complete),name.c_str()});
        data_->tasks.push_back(&function);
    }
    std::vector<I> states;
    for(I tid:participants)for(const auto& state:store.state_rows(tid)) {
        if((states.size()&8191u)==0)poll(control);const I incarnation=epoch(store,tid,state.start());
        if(incarnation>0&&state.kind>=1&&state.kind<=5)states.insert(states.end(),{tid,incarnation,I(state.kind-1),state.start(),state.end()});
    }
    std::vector<PerfsageAsyncObservation> asynchronous;
    for(const auto& event:rows(get(store.metadata,"async_marker_endpoints"))) {
        const I stamp=get(event,"timestamp_ns").integer(-1),tid=get(event,"emitter_tid").integer(-1);
        const auto* body=std::get_if<std::string>(&get(event,"body").data);
        if(stamp<0||tid<=0||!body)continue;
        asynchronous.push_back({stamp,stamp,tid,-1,-1,0,body->c_str(),nullptr});data_->async_inputs.push_back(&event);
    }
    for(const auto pair:store.event_rows("binder_pairs"))
        data_->endpoint_pairs[get(pair,"sender_tid").integer(-1)].push_back(pair);
    for(const auto& record:rows(get(store.metadata,"scenario_records")))
        data_->explicit_records[get(get(record,"relationship"),"waiting_thread_id").integer(-1)].push_back(&record);
    const int status=perfsage_public_lifecycle_create_observed(events.data(),events.size(),functions.data(),functions.size(),
        states.data(),states.size()/5,nullptr,0,asynchronous.data(),asynchronous.size(),
        get(get(store.metadata,"fact_capabilities"),"async_raw_endpoints").text()=="unavailable_from_callstack"?2:0,&data_->handle);
    if(status)throw std::runtime_error("invalid native lifecycle source: "+std::to_string(status));
    // The existing core path enables ART owner/wakeup proof without an
    // evolution binding. Pthread PI and FFRT lock context remain separate gates.
    std::vector<I> actors,wakes;
    if(!lock_functions.empty()) {
        const auto& lives=get(store.metadata,"thread_lifecycles");
        if(std::holds_alternative<Object>(lives.data))for(const auto& actor:std::get<Object>(lives.data)) {
            I tid=0;try{tid=std::stoll(actor.first);}catch(...){continue;}
            const I owner=pid(store,tid);if(owner<=0)continue;
            for(const auto& life:rows(actor.second)) {
                const I incarnation=get(life,"incarnation").integer(-1),a=get(life,"start_ns").integer(-1),
                    b=get(life,"end_ns").null()?bound:get(life,"end_ns").integer(-1);
                if(incarnation>0&&a>=0&&a<b)actors.insert(actors.end(),{tid,owner,incarnation,a,b});
            }
        }
        std::set<I> lock_tids;for(const auto& function:lock_functions)lock_tids.insert(function.tid);
        for(I waiter:lock_tids)for(const auto& wake:store.wake_rows(waiter)) {
            if(wake.wait_start<0||wake.stamp<=wake.wait_start||wake.waker()<=0)continue;
            wakes.insert(wakes.end(),{waiter,wake.waker(),wake.wait_start,wake.stamp,I(data_->lock_wakes.size())});
            data_->lock_wakes.push_back(&wake);
        }
    }
    if(perfsage_public_lifecycle_add_locks(data_->handle,lock_functions.data(),lock_functions.size(),
            actors.data(),actors.size()/5,wakes.data(),wakes.size()/5,states.data(),states.size()/5))
        throw std::runtime_error("invalid native ART lock lifecycle source");
    poll(control);
}
LifecycleFactsSource::~LifecycleFactsSource()=default;
Value LifecycleFactsSource::query(I tid,const std::vector<ThreadRange>& spans,const ControlView& control)const {
    std::size_t used=0;return query_bounded(tid,spans,control,used,{},{});
}
Value LifecycleFactsSource::query_bounded(I tid,const std::vector<ThreadRange>& spans,const ControlView& control,
        std::size_t& used,const std::vector<I>& excluded,const std::vector<std::string>& ancestry)const {
    poll(control);const auto& store=*data_->store;
    Value records=Value::array(),audit=Value::array(),tasks=Value::array(),pairs=Value::array(),observations=Value::array();
    I previous_end=-1;
    for(const auto& span:spans) {
    const I start=span.start_ns,end=span.end_ns;
    if(span.tid!=tid||start<0||end<=start||start<previous_end||end>bound)
        throw std::runtime_error("invalid native lifecycle exact contribution range");
    previous_end=end;
    void* raw=nullptr;
    if(perfsage_public_lifecycle_query(data_->handle,tid,start,end,excluded.data(),excluded.size(),256,&raw))
        throw std::runtime_error("invalid native lifecycle scope query");
    struct Guard{void* handle;~Guard(){perfsage_public_lifecycle_result_free(handle);}}guard{raw};
    const I* columns[4]{};std::size_t sizes[4]{};
    if(perfsage_public_lifecycle_columns(raw,columns,sizes)||sizes[0]%12||sizes[1]%3||sizes[2]%6)
        throw std::runtime_error("malformed native lifecycle columns");
    for(std::size_t i=0;i<sizes[0];i+=12) {
        poll(control);const auto* row=columns[0]+i;const std::string id="public-ipc:"+std::to_string(row[0]);
        Value intervals=Value::array();
        for(std::size_t j=0;j<sizes[1];j+=3)if(columns[1][j]==row[0])
            intervals.push(Object{{"start_ns",columns[1][j+1]},{"end_ns",columns[1][j+2]}});
        Value refs=Value::array(),positions=Value::array();
        for(std::size_t j=8;j<12;++j)if(row[j]>=0&&std::size_t(row[j])<data_->events.size()) {
            const auto event=data_->events[std::size_t(row[j])];
            refs.push("trace-event:"+std::to_string(row[j]));
            positions.push(Object{{"event_index",row[j]},{"source_line",get(event,"source_line")}});
        }
        records.push(Object{{"family","ipc"},{"id",id},{"public_lifecycle_id",row[0]},
            {"worker_tid",row[2]},{"sent_ns",row[3]},{"received_ns",row[4]},
            {"start_ns",row[4]},{"end_ns",row[5]},{"reply_received_ns",row[6]},
            {"flags",row[7]},{"reply_to",id},{"evidence_refs",std::move(refs)},
            {"source_positions",std::move(positions)},{"lifecycle_contract","public-lifecycle/1"},
            {"service_boundary","request_received_to_reply_sent_not_business_only"},
            {"relationship",Object{{"kind","await_result"},{"waiting_thread_id",row[1]},
                {"identity",id},{"intervals",std::move(intervals)}}}});
    }
    const I* lock_values=nullptr;std::size_t lock_size=0;
    if(perfsage_public_lifecycle_lock_columns(raw,&lock_values,&lock_size)||lock_size%8)
        throw std::runtime_error("malformed native lock lifecycle columns");
    for(std::size_t i=0;i<lock_size;i+=8) {
        const auto* row=lock_values+i;
        if(row[4]-row[3]<data_->minimum_lock_wait_ns)continue;
        if(row[5]<0||std::size_t(row[5])>=data_->lock_inputs.size()||row[6]<0||std::size_t(row[6])>=data_->lock_wakes.size())
            throw std::runtime_error("invalid native lock lifecycle source identity");
        const auto& marker=*data_->lock_inputs[std::size_t(row[5])];const auto& wake=*data_->lock_wakes[std::size_t(row[6])];
        const std::string id="public-lock:"+std::to_string(row[0]);
        records.push(Object{{"family","lock"},{"id",id},{"public_lifecycle_id",row[0]},
            {"worker_tid",row[2]},{"start_ns",row[3]},{"end_ns",row[4]},
            {"evidence_refs",Array{"lock-marker:"+std::to_string(row[5]),"lock-wake:"+std::to_string(row[6])}},
            {"relationship",Object{{"kind","lock_owner_wakeup"},{"waiting_thread_id",row[1]},
                {"identity",id},{"intervals",Array{Object{{"start_ns",row[3]},{"end_ns",row[4]}}}}}},
            {"lifecycle_contract","public-lock/1"},{"owner_incarnation",row[7]},
            {"marker",Object{{"name",marker.name()},{"thread_id",marker.tid},{"start_ns",marker.start()},{"end_ns",marker.end()},
                {"source_lines",Array{marker.line,marker.end_line}},{"marker_complete",marker.closed}}},
            {"wake_evidence",Object{{"timestamp_ns",wake.stamp},{"wait_start_ns",wake.wait_start},
                {"waker_tid",wake.waker()},{"wakee_tid",wake.wakee},{"source_line",wake.line()}}},
            {"ownership_boundary","sampled_owner_and_observed_wake_not_interval_long_lock_ownership"}});
    }
    // Explicit records already carry the producer's identity; retain their
    // validation outcome rather than inventing worker associations by overlap.
    const auto explicit_group=data_->explicit_records.find(tid);
    const std::vector<const Value*> empty;
    for(const auto* pointer:explicit_group==data_->explicit_records.end()?empty:explicit_group->second) {
        const auto& original=*pointer;
        if(std::find(ancestry.begin(),ancestry.end(),get(original,"id").json())!=ancestry.end())continue;
        const auto& relationship=get(original,"relationship");
        if(get(relationship,"waiting_thread_id").integer(-1)!=tid||get(original,"family").text()=="lock")continue;
        Value clipped=Value::array();
        for(const auto& interval:rows(get(relationship,"intervals"))) {
            const I a=std::max(start,get(interval,"start_ns").integer(-1)),b=std::min(end,get(interval,"end_ns").integer(-1));
            if(a<b)clipped.push(Object{{"start_ns",a},{"end_ns",b}});
        }
        if(clipped.items().empty())continue;
        Value record=original;record["relationship"]["intervals"]=std::move(clipped);records.push(std::move(record));
    }
    for(std::size_t i=0;i<sizes[2];i+=6) {
        const auto* row=columns[2]+i;
        if(row[1]<0||row[2]<0||std::size_t(row[1])>=data_->tasks.size()||std::size_t(row[2])>=data_->tasks.size())
            throw std::runtime_error("invalid native task source identity");
        const auto& submit=*data_->tasks[std::size_t(row[1])];const auto& run=*data_->tasks[std::size_t(row[2])];
        tasks.push(Object{{"identity","public-ffrt:"+std::to_string(row[0])},{"submitted_ns",row[3]},
            {"execution_start_ns",row[4]},{"execution_end_ns",row[5]},{"worker_tid",tid},
            {"submission_marker",submit.name()},{"execution_marker",run.name()},
            {"submission_evidence",Array{submit.line,submit.end_line}},
            {"execution_evidence",Array{run.line,run.end_line}},
            {"readiness","unobserved"},{"completion","unobserved"},
            {"interval_semantics","submission_to_execution_not_proven_queue_delay"}});
    }
    const char* reasons[]={"unknown","public_ipc_record_budget","public_ffrt_record_budget", "public_ipc_actor_lifetime_missing",
        "public_ipc_request_flags_missing","public_ipc_chain_incomplete_or_ambiguous","public_ffrt_lifecycle_incomplete_or_ambiguous",
        "public_ffrt_block_site_budget","public_async_payload_or_cookie_invalid","public_async_observation_budget",
        "lock_owner_chain_not_proven","lock_owner_record_budget"};
    for(std::size_t i=0;i<sizes[3];++i) {
        const I code=columns[3][i];audit.push(Object{{"reason",code>=1&&code<=11?reasons[code]:reasons[0]},{"limit",256}});
    }
    const auto pair_group=data_->endpoint_pairs.find(tid);
    if(pair_group!=data_->endpoint_pairs.end())for(const auto pair:pair_group->second)
        if(get(pair,"start_ns").integer()<end&&get(pair,"end_ns").integer()>start)pairs.push(pair.project());
    const I* async_values=nullptr;std::size_t async_size=0;
    if(perfsage_public_lifecycle_async_columns(raw,&async_values,&async_size)||async_size%9)
        throw std::runtime_error("malformed native async lifecycle columns");
    for(std::size_t i=0;i<async_size;i+=9) {
        const auto* row=async_values+i;
        if(row[0]<0||std::size_t(row[0])>=data_->async_inputs.size())throw std::runtime_error("invalid native async source identity");
        const auto& original=*data_->async_inputs[std::size_t(row[0])];
        const char* name=perfsage_public_lifecycle_async_text(raw,i/9,0),*cookie=perfsage_public_lifecycle_async_text(raw,i/9,1);
        observations.push(Object{{"kind","raw_endpoint"},{"source_observation_index",row[0]},
            {"phase",row[2]==1?Value("S"):row[2]==2?Value("F"):Value()},
            {"name",name?Value(name):Value()},{"raw_cookie",cookie?Value(cookie):Value()},
            {"cookie",row[5]?Value(row[6]):Value()},{"timestamp_ns",row[7]},{"observed_end_ns",row[8]},
            {"timestamp_unit","ns"},{"timestamp_clock_id",get(store.metadata,"timestamp_clock_id")},
            {"emitter_tid",tid},{"causal_claim",false},{"ffrt_gid_association","not_proven"},
            {"source_protocol","text_print_sf"},{"cookie_protocol","observed_signed_storage_not_full_ffrt_gid"},
            {"cookie_parse_status",row[5]?"exact_signed_int64":"invalid_or_out_of_range"},
            {"source_ref",Object{{"kind",get(original,"source_ref_kind")},{"value",get(original,"source_line")}}},
            {"semantics","marker_observation_not_ready_terminal_or_wait"}});
    }
    // CPU cap evidence is projected by the shared source frequency-domain
    // index, including carried first records and representative CPU membership.
    }
    // A lifecycle crossing multiple responsibility pieces remains one record;
    // only its proven relationship intervals contribute to this query.
    Value merged=Value::array();std::map<std::string,std::size_t> identities;
    for(auto& record:records.items()) {
        const auto key=get(record,"family").text()+":"+get(record,"id").json();
        const auto found=identities.find(key);
        if(found==identities.end()) {identities.emplace(key,merged.items().size());merged.push(std::move(record));}
        else {
            auto& saved=merged.items()[found->second];
            auto& links=saved["relationship"]["intervals"];
            for(const auto& interval:rows(get(get(record,"relationship"),"intervals")))links.push(interval);
            if(get(record,"family").text()=="resource_limit") {
                saved["start_ns"]=std::min(get(saved,"start_ns").integer(),get(record,"start_ns").integer());
                saved["end_ns"]=std::max(get(saved,"end_ns").integer(),get(record,"end_ns").integer());
                for(const auto& state:rows(get(record,"target_states")))saved["target_states"].push(state);
            }
        }
    }
    records=std::move(merged);
    if(records.items().size()>256) {
        records.items().resize(256);audit.push(Object{{"reason","scenario_record_budget"},{"limit",256}});
    }
    // Owner samples authorize scoped activity observation, independently of a
    // verified release/wakeup edge. They never prove interval-long ownership.
    Value owner_observations=Value::array();
    const auto lock_thread=data_->lock_rows.find(tid);
    if(lock_thread!=data_->lock_rows.end()) {
        std::vector<const facts::Function*> selected;std::vector<const char*> names;std::vector<std::size_t> lengths;
        for(const auto* fn:lock_thread->second) {
            if(!fn->closed||fn->asynchronous)continue;
            bool overlaps=false;for(const auto& range:spans)overlaps|=fn->start()<range.end_ns&&fn->end()>range.start_ns;
            if(overlaps){selected.push_back(fn);names.push_back(fn->name().data());lengths.push_back(fn->name().size());}
        }
        std::vector<I> decoded(selected.size()*14);
        if(perfsage_lock_markers(names.data(),lengths.data(),selected.size(),decoded.data()))throw std::runtime_error("invalid scoped lock-owner markers");
        for(std::size_t i=0;i<selected.size();++i) {
            poll(control);if(!decoded[i*14])continue;const auto& fn=*selected[i];const auto* decoded_row=decoded.data()+i*14;
            const I raw_owner=decoded_row[1];
            const auto owner_name=decoded_row[7]>0?std::string_view(fn.name()).substr(std::size_t(decoded_row[6]),std::size_t(decoded_row[7])):std::string_view{};
            const auto part=[&](std::size_t slot){return decoded_row[slot+1]>0?fn.name().substr(std::size_t(decoded_row[slot]),std::size_t(decoded_row[slot+1])):std::string();};
            const std::string kind=decoded_row[0]==1?"art_runtime_lock":"java_monitor";
            const auto key=decoded_row[0]==1?part(2):!part(10).empty()?part(10):!part(12).empty()?part(12):"Monitor";
            for(const auto& range:spans) {
                const I a=std::max(fn.start(),range.start_ns),b=std::min(fn.end(),range.end_ns);if(a>=b)continue;
                const auto& waiter=store.state_rows(tid);
                auto state=std::lower_bound(waiter.begin(),waiter.end(),a,[](const auto& row,I stamp){return row.end()<=stamp;});
                for(;state!=waiter.end()&&state->start()<b;++state)if(state->kind>=3&&state->kind<=5) {
                    const I x=std::max(a,state->start()),y=std::min(b,state->end());if(x>=y||y-x<data_->minimum_lock_wait_ns)continue;
                    const auto resolution=perfsage::analysis::resolve_lock_owner(store,tid,fn.pid,raw_owner,owner_name,x,y);
                    const I owner=resolution.thread_id;
                    Value observation=Object{{"thread_id",owner>0?Value(owner):Value()},{"owner_tid_raw",raw_owner>0?Value(raw_owner):Value()},
                        {"waiting_thread_id",tid},{"marker",fn.name()},{"start_ns",a},{"end_ns",b},
                        {"lock_group",Array{kind,key}},
                        {"intervals",Array{Value(Object{{"start_ns",x},{"end_ns",y}})}},
                        {"owner_source",resolution.source},{"wake_source_line",resolution.wake_line},
                        {"activity_status","not_observed"},{"activity_reason",owner>0?"owner_query_budget":resolution.reason},
                        {"states_ns",Object{}},{"ownership_boundary",resolution.source=="wakeup_edge"?Value():Value("sampled_owner_not_interval_long_ownership")}};
                    if(const auto* name=owner>0?store.thread_name(owner):nullptr)observation["thread_name"]=*name;
                    owner_observations.push(std::move(observation));
                }
            }
        }
    }
    auto unique=[](Value& values) {
        std::set<std::string> seen;Array kept;
        for(auto& value:values.items())if(seen.insert(value.json()).second)kept.push_back(std::move(value));
        values=std::move(kept);
    };
    unique(tasks);unique(pairs);unique(observations);unique(audit);
    std::stable_partition(records.items().begin(),records.items().end(),[](const Value& record){
        return std::holds_alternative<bool>(get(record,"observation_only").data)&&std::get<bool>(get(record,"observation_only").data);
    });
    std::set<I> queried_workers;
    std::map<std::tuple<I,I,I>,Value> worker_cache;
    for(auto& record:records.items()) {
        poll(control);const auto family=get(record,"family").text();
        if(family!="task"&&family!="ipc"&&family!="lock")continue;
        const I worker=get(record,"worker_tid").integer(-1);if(worker<=0)continue;
        if(const auto* name=store.thread_name(tid))record["waiting_thread_name"]=*name;
        if(const auto* name=store.thread_name(worker))record["worker_thread_name"]=*name;
        // IPC relationships remain facts for the shared blocking analysis.
        // Do not query or recursively analyze workers for removed IPC explanations.
        if(family=="ipc")continue;
        Value results=Value::array(),worker_states=Value::array();
        // One bounded batch per record, including disjoint ranges, consumes
        // one existing query slot; no slot per individual lock marker.
        const bool seen_worker=queried_workers.count(worker);
        const bool permitted=seen_worker||I(used)<data_->max_queries;
        if(permitted&&!seen_worker){++used;queried_workers.insert(worker);}
        else if(!permitted)audit.push(Object{{"id",get(record,"id")},{"reason","explanation_query_budget"},{"worker_tid",worker}});
        for(const auto& link:rows(get(get(record,"relationship"),"intervals"))) {
            const I a=std::max(get(link,"start_ns").integer(),get(record,"start_ns").integer()),
                b=std::min(get(link,"end_ns").integer(),get(record,"end_ns").integer());
            if(a>=b)continue;
            if(!permitted)break;
            const auto cached_worker=worker_cache.find({worker,a,b});
            if(cached_worker!=worker_cache.end()) {
                results.push(cached_worker->second);
                for(const char* state:{"running","runnable","sleep","d","io"})for(const auto& span:rows(get(get(cached_worker->second,"state_intervals_ns"),state)))
                    worker_states.push(Object{{"state",state},{"start_ns",span.items()[0]},{"end_ns",span.items()[1]}});
                continue;
            }
            std::array<I,5> totals{};
            const auto& source=store.state_rows(worker);
            auto state=std::lower_bound(source.begin(),source.end(),a,[](const auto& value,I time){return value.end()<=time;});
            static const char* names[]={"running","runnable","sleep","d","io"};
            for(;state!=source.end()&&state->start()<b;++state)if(state->kind>=1&&state->kind<=5) {
                const I left=std::max(a,state->start()),right=std::min(b,state->end());if(left>=right)continue;
                totals[std::size_t(state->kind-1)]+=right-left;
                worker_states.push(Object{{"state",names[state->kind-1]},{"start_ns",left},{"end_ns",right}});
            }
            I known=0;Value measured=Value::object();for(std::size_t s=0;s<5;++s){known+=totals[s];measured[names[s]]=totals[s];}
            if(known>b-a)throw std::runtime_error("overlapping native lifecycle worker states");
            const auto& source_functions=store.function_rows(worker);
            auto cached=data_->function_end_prefix.find(worker);
            if(cached==data_->function_end_prefix.end()) {
                std::vector<I> ends;ends.reserve(source_functions.size());I maximum=-1;
                for(std::size_t index=0;index<source_functions.size();++index) {
                    if((index&4095u)==0)poll(control);maximum=std::max(maximum,source_functions[index].end());ends.push_back(maximum);
                }
                cached=data_->function_end_prefix.emplace(worker,std::move(ends)).first;
            }
            Value functions=Value::array();
            std::size_t position=std::size_t(std::upper_bound(cached->second.begin(),cached->second.end(),a)-cached->second.begin());
            for(;position<source_functions.size()&&source_functions[position].start()<b;++position) {
                if((position&1023u)==0)poll(control);const auto& function=source_functions[position];
                const I left=std::max(a,function.start()),right=std::min(b,function.end());if(left>=right)continue;
                std::array<I,5> call_totals{};Value call_intervals=Value::object();
                for(const char* name:names)call_intervals[name]=Value::array();
                auto local=std::lower_bound(source.begin(),source.end(),left,[](const auto& value,I stamp){return value.end()<=stamp;});
                for(;local!=source.end()&&local->start()<right;++local)if(local->kind>=1&&local->kind<=5) {
                    const I x=std::max(left,local->start()),y=std::min(right,local->end());if(x>=y)continue;
                    call_totals[std::size_t(local->kind-1)]+=y-x;call_intervals[names[local->kind-1]].push(Array{x,y});
                }
                I call_known=0;Value call_measured=Value::object();
                for(std::size_t s=0;s<5;++s){call_known+=call_totals[s];call_measured[names[s]]=call_totals[s];}
                if(call_known>right-left)throw std::runtime_error("overlapping native lifecycle worker call states");
                const bool sqlite=get(store.metadata,"source_ref_kind").text()=="sqlite_row_id";
                Value parent;
                if(function.parent>=0&&std::size_t(function.parent)<source_functions.size())
                    parent=sqlite?Value(source_functions[std::size_t(function.parent)].line):Value(function.parent);
                functions.push(Object{{"id",sqlite?Value(function.line):Value(I(position))},{"parent_id",parent},
                    {"name",function.name()},{"thread_id",worker},{"start_ns",left},{"end_ns",right},
                    {"states_ns",std::move(call_measured)},{"unknown_ns",right-left-call_known},
                    {"complete",call_known==right-left},{"scheduler_coverage_complete",call_known==right-left},
                    {"marker_complete",function.closed},{"is_async",function.asynchronous},
                    {"source_lines",Array{function.line,function.end_line}},{"state_intervals_ns",std::move(call_intervals)}});
            }
            const I first_epoch=epoch(store,worker,a),last_epoch=epoch(store,worker,b-1);
            Value context=priority(store,worker,b,data_->priority_direction),runs=Value::array(),intervals=Value::object();
            for(const auto* name:names)intervals[name]=Value::array();
            auto first_state=std::lower_bound(source.begin(),source.end(),a,[](const auto& row,I stamp){return row.end()<=stamp;});
            for(auto row=first_state;row!=source.end()&&row->start()<b;++row)if(row->kind>=1&&row->kind<=5)
                intervals[names[row->kind-1]].push(Array{std::max(a,row->start()),std::min(b,row->end())});
            for(auto it=first_state;it!=source.end()&&it->start()<b;++it) {
                const auto& state=*it;if(state.kind!=1)continue;
                runs.push(Object{{"thread_id",worker},{"start_ns",std::max(a,state.start())},{"end_ns",std::min(b,state.end())},{"cpu",state.cpu()}});
            }
            context["target_running_intervals"]=std::move(runs);
            if(!data_->frequencies)data_->frequencies=std::make_unique<perfsage::analysis::CpuFrequencyDomains>(store,control.cancelled);
            context["frequency_supply"]=data_->frequencies->supply(worker,{{a,b}},control.cancelled);
            results.push(Object{{"thread_id",worker},{"start_ns",a},{"end_ns",b},{"states_ns",std::move(measured)},
                {"start_time_us",double(a)/1000.0},{"end_time_us",double(b)/1000.0},
                {"functions",std::move(functions)},{"state_intervals_ns",std::move(intervals)},
                {"unknown_ns",b-a-known},{"resource_context",std::move(context)},
                {"thread_identity",Object{{"status",first_epoch>0&&last_epoch>0&&first_epoch!=last_epoch?
                    "multiple_incarnations":first_epoch>0&&first_epoch==last_epoch?"observed":"unavailable"}}}});
            worker_cache.emplace(std::make_tuple(worker,a,b),results.items().back());
        }
        record["worker_results"]=std::move(results);record["worker_states"]=std::move(worker_states);
        record["waiting_context"]=priority(store,tid,previous_end,data_->priority_direction);
    }
    for(auto& record:records.items()) {
        const auto family=get(record,"family").text();if(family!="task"&&family!="lock")continue;
        if(std::holds_alternative<bool>(get(record,"observation_only").data)&&std::get<bool>(get(record,"observation_only").data))continue;
        const I worker=get(record,"worker_tid").integer(-1);if(worker<=0)continue;
        auto next_excluded=excluded;const auto& identity=get(record,"public_lifecycle_id");
        if(!identity.null())next_excluded.push_back(identity.integer());
        auto next_ancestry=ancestry;next_ancestry.push_back(get(record,"id").json());
        for(auto& result:record["worker_results"].items()) {
            if(I(used)>=data_->max_queries||I(ancestry.size())>=data_->max_depth) {
                audit.push(Object{{"reason","public_lifecycle_expansion_budget"},{"limit",data_->max_queries}});break;
            }
            std::vector<ThreadRange> worker_ranges{{worker,get(result,"start_ns").integer(),get(result,"end_ns").integer()}};
            result["scenario_evidence"]=query_bounded(worker,worker_ranges,control,used,next_excluded,next_ancestry);
        }
    }
    return Object{{"lock_analysis_min_duration_ns",data_->minimum_lock_wait_ns},{"lock_owner_observations",std::move(owner_observations)},{"records",std::move(records)},{"task_lifecycles",std::move(tasks)},
        {"endpoint_pairs",std::move(pairs)},{"async_observations",std::move(observations)},
        {"async_endpoint_retention",data_->async_inputs.empty()?"unknown":"observed_endpoints_only"},
        {"queries",I(used)},{"max_queries",data_->max_queries},{"audit",std::move(audit)}};
}
}
