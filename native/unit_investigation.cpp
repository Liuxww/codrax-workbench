#include "trace_time.h"
#include "observed_scheduler.h"
#include <atomic>
#include "unit_scope_identity.h"
#include "unit_source_lanes.h"
#include "function_load_identity.h"
#include "value_array.h"
#include "unit_execution_progress.h"
#include "trace_source_metadata.h"
#include "unit_investigation.h"
#include "unit_jank_features.h"
#include "priority_semantics.h"
#include "unit_comparison_frame_work.h"
#include "unit_grouping.h"
#include "unit_content_paths.h"
#include "unit_json.h"
#include "unit_business.h"
#include "unit_finding_projection.h"
#include "unit_frame_mechanism_tags.h"
#include "unit_cause_identity.h"

#include "analysis_core.h"
#include "frame_work_analysis.h"
#include "analysis_dependencies.h"
#include "analysis_evidence.h"
#include "resource_measurement_index.h"
#include "analysis_unit_contract.h"
#include "frame_execution_envelope.h"
#include "interval_sets.h"
#include "unit_conclusion_impact.h"
#include "state_source.h"
#include "state_queries.h"
#include "trace_engine.h"
#include "unit_continuation.h"
#include "unit_verdict_projection.h"
#include "unit_thread_work_observation.h"
#include "unit_frame_work_facts.h"
#include "oh_trace_semantics.h"
#include "unit_frame_difference.h"
#include "unit_buffer_dependencies.h"
#include "unit_constraint_facts.h"
#include "unit_lifecycle_facts.h"
#include "cpu_frequency_domains.h"
#include "frame_attribution.h"
#include "function_compute.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <numeric>
#include <optional>
#include <regex>
#include <set>
#include <sstream>
#include <chrono>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

extern "C" void perfsage_running_source_free(void*);
extern "C" int perfsage_select_states(const int64_t*,int64_t,int64_t*,int64_t*);

namespace perfsage::unit {
namespace {
using facts::Array;
using facts::Object;
using facts::Value;
constexpr I kMaxExact=9007199254740991LL;
constexpr std::array<const char*,5> kStateNames{{"running","runnable","sleep","d","io"}};
constexpr std::array<const char*,17> kMechanismNames{{"function_load","cpu_supply","lock_contention",
    "sleep_dependency","io_blocking","priority_insufficiency","gc_completion_wait",
    "cpu_scheduling_delay","interrupt_pressure","priority_inversion","network_connect",
    "network_dns","network_processing","network_response_wait","network_tls",
    "network_transfer","network_wait"}};

void check_cancel(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("native analysis cancelled");
}
bool valid_span(I start,I end) {return start>=0&&end>start&&end<=kMaxExact;}
void add_checked(I& target,I value,const char* label) {
    if(value<0||value>kMaxExact-target)throw std::runtime_error(std::string(label)+" exceeds native integer range");
    target+=value;
}
std::vector<perfsage::Span> runnable_ranges(const facts::Store& store,I target,
        const std::vector<perfsage::Span>& scopes,const ControlView& control) {
    std::vector<perfsage::Span> spans;
    const auto& target_states=store.state_rows(target);
    for(const auto& scope:scopes) {
        auto ready=std::lower_bound(target_states.begin(),target_states.end(),scope.first,
            [](const auto& row,I t){return row.end()<=t;});
        for(;ready!=target_states.end()&&ready->start()<scope.second;++ready) {
            check_cancel(control);if(ready->kind!=2)continue;
            const I a=std::max(scope.first,ready->start()),b=std::min(scope.second,ready->end());
            if(a<b)spans.emplace_back(a,b);
        }
    }
    return perfsage::interval_union(std::move(spans));
}

Value runnable_observations(const facts::Store& store,I tid,
        const std::vector<std::pair<I,I>>& scopes,
        const std::vector<std::array<I,3>>& competitors,const ControlView& control) {
    Array episodes;std::vector<perfsage::Span> occupied;I measured=0;
    bool truncated=competitors.size()>20;std::size_t marks=0;
    const auto& states=store.state_rows(tid);const auto& wakes=store.wake_rows(tid);
    const auto continuous=perfsage::interval_union(scopes);
    for(const auto& scope:continuous) {
        auto state=std::lower_bound(states.begin(),states.end(),scope.first,
            [](const auto& row,I stamp){return row.end()<=stamp;});
        for(;state!=states.end()&&state->start()<scope.second;++state) {
            check_cancel(control);if(state->kind!=2)continue;
            const I a=std::max(scope.first,state->start()),b=std::min(scope.second,state->end());
            if(b<=a)continue;
            if(episodes.size()==64){truncated=true;break;}
            add_checked(measured,b-a,"observed Runnable duration");
            std::string origin="unresolved";Value waker;
            const auto wake=std::lower_bound(wakes.begin(),wakes.end(),state->start(),
                [](const auto& row,I stamp){return row.stamp<stamp;});
            if(a!=state->start())origin="scope_started_after_ready";
            else if(wake!=wakes.end()&&wake->stamp==state->start()) {
                const facts::Wake* ready=nullptr;std::size_t checked=0;bool ambiguous=false;
                for(auto candidate=wake;candidate!=wakes.end()&&candidate->stamp==state->start();++candidate) {
                    if(++checked>64){truncated=true;ambiguous=true;break;}
                    if(candidate->kind!=1&&candidate->kind!=2)continue;
                    if(ready){ambiguous=true;break;}ready=&*candidate;
                }
                if(ambiguous)origin="ambiguous_wakeup";
                else if(ready){origin="wakeup";waker=ready->waker()>0?Value(ready->waker()):Value();}
                else origin="waking_only";
            } else if(state!=states.begin()&&std::prev(state)->kind==1&&
                    std::prev(state)->end()==state->start())origin="switch_out_runnable";
            const auto next=std::next(state);
            const bool complete=a==state->start()&&b==state->end()&&next!=states.end()&&
                next->kind==1&&next->start()==state->end();
            Array witnesses;
            if(state->cpu()>=0)for(std::size_t i=0;i<competitors.size()&&i<20;++i) {
                check_cancel(control);const I other=competitors[i][0];if(other==tid)continue;
                const auto& axis=store.state_rows(other);
                auto run=std::lower_bound(axis.begin(),axis.end(),a,
                    [](const auto& row,I stamp){return row.end()<=stamp;});
                for(;run!=axis.end()&&run->start()<b;++run) {
                    if(run->kind!=1||run->cpu()!=state->cpu())continue;
                    if(marks==64){truncated=true;break;}
                    const I left=std::max(a,run->start()),right=std::min(b,run->end());
                    if(right<=left)continue;
                    witnesses.emplace_back(Object{{"thread_id",other},{"cpu",state->cpu()},
                        {"start_ns",left},{"end_ns",right},{"source_line",run->line()}});
                    occupied.emplace_back(left,right);++marks;
                }
                if(marks==64){truncated=true;break;}
            }
            episodes.emplace_back(Object{{"start_ns",a},{"end_ns",b},{"ready_origin",origin},
                {"waker_tid",waker},{"last_cpu",state->cpu()>=0?Value(state->cpu()):Value()},
                {"observed_runnable_ns",b-a},{"ready_to_run_ns",complete&&
                    (origin=="wakeup"||origin=="switch_out_runnable")?Value(b-a):Value()},
                {"complete_episode",complete},{"same_cpu_running",std::move(witnesses)},
                {"preemption_status","unresolved"},{"source_line",state->line()}});
        }
        if(episodes.size()==64&&scope.second!=continuous.back().second){truncated=true;break;}
    }
    I overlap=0;for(const auto& span:perfsage::interval_union(std::move(occupied)))
        add_checked(overlap,span.second-span.first,"same-CPU Running union");
    return Object{{"schema","runnable-observations/1"},{"episodes",std::move(episodes)},
        {"measured_runnable_ns",measured},{"same_cpu_running_union_ns",overlap},
        {"truncated",truncated},{"causal_claim",false},{"impact_is_additive",false},
        {"trace_integrity",store.metadata.at("trace_integrity")},
        {"boundary","Ready-to-Running is observed scheduling latency. Last CPU is not an affinity constraint; simultaneous Running does not prove preemption or exclusive responsibility."}};
}
I value_int(const Value& value,I fallback) {
    if(const auto* item=std::get_if<I>(&value.data))return *item;
    return fallback;
}
bool exact_int(const Value& value,I& output) {
    const auto* item=std::get_if<I>(&value.data);
    if(!item||*item<-kMaxExact||*item>kMaxExact)return false;
    output=*item;return true;
}
bool value_bool(const Value& value,bool fallback=false) {
    if(const auto* item=std::get_if<bool>(&value.data))return *item;
    return fallback;
}
double value_number(const Value& value,double fallback) {
    if(const auto* item=std::get_if<double>(&value.data))return *item;
    if(const auto* item=std::get_if<I>(&value.data))return double(*item);
    return fallback;
}
std::string value_text(const Value& value,const std::string& fallback={}) {
    if(const auto* item=std::get_if<std::string>(&value.data))return *item;
    return fallback;
}
const Value& member(const Value& value,const char* key) {
    static const Value missing;
    const auto* fields=std::get_if<Object>(&value.data);if(!fields)return missing;
    const auto found=fields->find(key);return found==fields->end()?missing:found->second;
}
[[noreturn]] void scope_type_error(const char* flow,const char* substage,
        const ScopeDescriptor* scope,const std::bad_variant_access& error,I row=-1) {
    std::string message="native scope value type mismatch: flow="+std::string(flow)+
        " substage="+substage;
    if(scope) {
        const auto id=value_text(member(scope->observation,"observation_id").null()?
            member(scope->observation,"id"):member(scope->observation,"observation_id"));
        message+=" source_index="+std::to_string(scope->source_index)+" tid="+std::to_string(scope->tid)+
            " ordinal="+std::to_string(scope->ordinal)+" purpose="+scope->purpose+" observation_id="+id;
    } else message+=" scope=unbound";
    if(row>=0)message+=" window_row="+std::to_string(row);
    throw std::runtime_error(message+" original="+error.what());
}
Value scope_identity(const ScopeDescriptor& scope) {
    return make_scope_identity(scope);
}

const Array& value_array(const Value& value) {
    static const Array empty;
    const auto* result=std::get_if<Array>(&value.data);return result?*result:empty;
}
const Value& constraint_policy(const Value& policy) {
    const auto& value=policy.at("_constraints");
    if(value.null()) {
        const auto& legacy=policy.at("constraints");
        if(legacy.null()) {static const Value empty=Object{};return empty;}
        if(!std::holds_alternative<Object>(legacy.data))
            throw std::invalid_argument("resolved policy constraints must be an object");
        return legacy;
    }
    if(!std::holds_alternative<Object>(value.data))throw std::invalid_argument("resolved policy _constraints must be an object");
    return value;
}
bool thread_allowed(const Value& policy,I tid) {
    const auto& constraints=constraint_policy(policy);const auto& allowed=constraints.at("allowed_thread_ids");
    if(allowed.null())return true;
    const auto* rows=std::get_if<Array>(&allowed.data);
    if(!rows)throw std::invalid_argument("allowed_thread_ids must be an array or null");
    for(const auto& row:*rows) {
        I candidate=0;if(!exact_int(row,candidate)||candidate<=0)
            throw std::invalid_argument("allowed_thread_ids must contain positive exact integers");
        if(candidate==tid)return true;
    }
    return false;
}
std::array<I,17> excluded_mechanisms(const Value& policy) {
    static const std::array<const char*,17> names{{"function_load","cpu_supply","lock_contention",
        "sleep_dependency","io_blocking","priority_insufficiency","gc_completion_wait",
        "cpu_scheduling_delay","interrupt_pressure","priority_inversion","network_connect",
        "network_dns","network_processing","network_response_wait","network_tls",
        "network_transfer","network_wait"}};
    std::array<I,17> result{};const auto& values=constraint_policy(policy).at("exclude_mechanisms");
    if(values.null())return result;
    const auto* rows=std::get_if<Array>(&values.data);
    if(!rows)throw std::invalid_argument("exclude_mechanisms must be an array or null");
    std::set<std::string> excluded;
    for(const auto& row:*rows) {
        const auto* name=std::get_if<std::string>(&row.data);
        if(!name||name->empty())throw std::invalid_argument("exclude_mechanisms must contain non-empty strings");
        excluded.insert(*name);
    }
    for(std::size_t i=0;i<names.size();++i)result[i]=excluded.count(names[i])?1:0;
    return result;
}
struct QueryBudget {
    I nodes=0,depth=0,minimum_sleep_ns=0;
    bool complete=false;
};
QueryBudget resolved_query_budget(const Value& policy) {
    QueryBudget result;const auto& value=policy.at("_query_budget");
    if(const auto* fields=std::get_if<Object>(&value.data)) {
        I nodes=0,depth=0;const auto nodes_it=fields->find("max_investigation_nodes");
        const auto depth_it=fields->find("max_wakeup_depth");
        const auto sleep_it=fields->find("sleep_wakeup_min_duration_us");
        if(nodes_it==fields->end()||depth_it==fields->end()||sleep_it==fields->end()||
                !exact_int(nodes_it->second,nodes)||!exact_int(depth_it->second,depth)||
                nodes<0||nodes>1000000||depth<0||depth>64||sleep_it->second.null())return result;
        const auto sleep_us=value_number(sleep_it->second,-1.0);
        if(!std::isfinite(sleep_us)||sleep_us<0||sleep_us>double(kMaxExact)/1000.0)return result;
        result.nodes=nodes;result.depth=depth;result.minimum_sleep_ns=I(sleep_us*1000.0);
        result.complete=true;return result;
    }
    // Compatibility for direct legacy C++ callers is allowed only when the
    // complete old trio is explicitly supplied. There is no implicit 256/8
    // budget and no partial mixture of old and frozen fields.
    I nodes=0,depth=0,minimum_ns=0;
    if(exact_int(policy.at("max_wakeup_nodes"),nodes)&&
            exact_int(policy.at("max_wakeup_depth"),depth)&&
            exact_int(policy.at("wake_minimum_ns"),minimum_ns)&&
            nodes>=0&&nodes<=1000000&&depth>=0&&depth<=64&&minimum_ns>=0&&minimum_ns<=kMaxExact) {
        result.nodes=nodes;result.depth=depth;result.minimum_sleep_ns=minimum_ns;result.complete=true;
    }
    return result;
}
I checked_ns(double milliseconds,const char* label) {
    if(!std::isfinite(milliseconds)||milliseconds<0||milliseconds>double(kMaxExact)/1e6)
        throw std::invalid_argument(std::string("invalid ")+label);
    return I(milliseconds*1e6);
}

// Measurement-only supplement. Original Runnable witnesses and verdict inputs
// remain unchanged; only significant waits may seek beyond their preview cap.
void append_runnable_contention(Value& resource,const Value& observed,
        const facts::Store& store,I tid,I runnable_ns,I unknown_ns,I minimum_ns,
        const std::vector<std::array<I,3>>& competitors,const ControlView& control) {
    const auto started=std::chrono::steady_clock::now();
    Value detail=Object{{"schema","runnable-contention/1"},{"runnable_ns",runnable_ns},
        {"minimum_ns",minimum_ns},{"thread_id",tid},{"causal_claim",false},{"impact_is_additive",false},
        {"evidence_source","reused"},{"status","below_threshold"},
        {"boundary","Same last-observed CPU overlap is not affinity or proof of preemption."}};
    if(runnable_ns>0&&runnable_ns>=minimum_ns) {
        constexpr std::size_t candidate_limit=256,mark_limit=256;
        bool supplement=value_bool(observed.at("truncated"));
        bool truncated=observed.at("measured_runnable_ns").integer()!=runnable_ns;
        bool cpu_known=true;std::size_t marks=0,recovered_cpus=0;
        std::vector<I> episode_cpus;episode_cpus.reserve(observed.at("episodes").items().size());
        std::map<I,std::vector<perfsage::Span>> spans;
        std::set<std::tuple<I,I,I,I>> witnesses;
        for(const auto& episode:observed.at("episodes").items()) {
            check_cancel(control);
            I cpu=episode.at("last_cpu").integer(-1);
            if(cpu<0) {
                // A non-running state need not carry a CPU. Reuse only the
                // immediately preceding Running -> Runnable switch, never a
                // wakeup's caller CPU or the eventual resume CPU.
                const auto& axis=store.state_rows(tid);
                auto ready=std::upper_bound(axis.begin(),axis.end(),episode.at("start_ns").integer(),
                    [](I stamp,const auto& row){return stamp<row.end();});
                if(ready!=axis.end()&&ready->kind==2&&ready!=axis.begin()) {
                    const auto& prior=*std::prev(ready);
                    if(prior.kind==1&&prior.end()==ready->start()&&prior.cpu()>=0) {
                        cpu=prior.cpu();++recovered_cpus;supplement=true;
                    }
                }
            }
            episode_cpus.push_back(cpu);
            if(cpu<0)cpu_known=false;
            for(const auto& witness:episode.at("same_cpu_running").items()) {
                const I other=witness.at("thread_id").integer(),a=witness.at("start_ns").integer(),b=witness.at("end_ns").integer();
                if(witnesses.emplace(other,cpu,a,b).second){spans[other].emplace_back(a,b);++marks;}
            }
        }
        if(supplement&&competitors.size()>candidate_limit)truncated=true;
        std::size_t episode_index=0;
        if(supplement)for(const auto& episode:observed.at("episodes").items()) {
            check_cancel(control);
            const I cpu=episode_cpus[episode_index++],a=episode.at("start_ns").integer(),b=episode.at("end_ns").integer();
            if(cpu<0)continue;
            for(std::size_t i=0;i<competitors.size()&&i<candidate_limit;++i) {
                check_cancel(control);const I other=competitors[i][0];if(other==tid)continue;
                const auto& axis=store.state_rows(other);
                auto run=std::lower_bound(axis.begin(),axis.end(),a,[](const auto& row,I stamp){return row.end()<=stamp;});
                for(;run!=axis.end()&&run->start()<b;++run) {
                    check_cancel(control);
                    if(run->kind!=1||run->cpu()!=cpu)continue;
                    const I left=std::max(a,run->start()),right=std::min(b,run->end());
                    if(right<=left||witnesses.count({other,cpu,left,right}))continue;
                    if(marks==mark_limit){truncated=true;break;}
                    witnesses.emplace(other,cpu,left,right);spans[other].emplace_back(left,right);++marks;
                }
                if(marks==mark_limit){truncated=true;break;}
            }
            if(marks==mark_limit)break;
        }
        Object totals;
        for(auto& [other,ranges]:spans) {
            check_cancel(control);I amount=0;
            for(const auto& span:perfsage::interval_union(std::move(ranges)))add_checked(amount,span.second-span.first,"Runnable same-CPU overlap");
            const auto* name=store.thread_name(other);
            totals[(name?*name:std::string("线程"))+" (TID "+std::to_string(other)+")"]=amount;
        }
        const bool complete=!truncated&&cpu_known;
        detail["status"]=complete?"observed":"partial";
        detail["evidence_source"]=supplement?"supplemented":"reused";
        detail["truncated"]=truncated;detail["cpu_known"]=cpu_known;
        detail["unknown_ns"]=unknown_ns;detail["occupant_count"]=I(totals.size());
        detail["witness_count"]=I(witnesses.size());
        detail["recovered_last_cpu_episodes"]=I(recovered_cpus);
        detail["trace_integrity"]=observed.at("trace_integrity");
        resource["summary"]["runnable_same_cpu_running_ns"]=std::move(totals);
        resource["coverage"]["runnable_same_cpu_running_ns"]=Object{
            {"complete",complete},{"status",complete?"complete":"partial"},
            {"requested_ns",runnable_ns},{"basis","observed_runnable_last_cpu"}};
    }
    detail["elapsed_ns"]=I(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-started).count())*1000;
    resource["runnable_contention"]=std::move(detail);
}

struct OwnedHandle {
    void* value=nullptr;
    void (*release)(void*)=nullptr;
    OwnedHandle()=default;
    explicit OwnedHandle(void (*free_fn)(void*)):release(free_fn){}
    ~OwnedHandle(){if(value&&release)release(value);}
    OwnedHandle(const OwnedHandle&)=delete;
    OwnedHandle& operator=(const OwnedHandle&)=delete;
    OwnedHandle(OwnedHandle&& other) noexcept:value(other.value),release(other.release){other.value=nullptr;}
    OwnedHandle& operator=(OwnedHandle&& other) noexcept {
        if(this!=&other){if(value&&release)release(value);value=other.value;release=other.release;other.value=nullptr;}
        return *this;
    }
};

struct ThreadQueryIndex {
    I tid=0;
    std::vector<const std::string*> source_names;
    OwnedHandle thread{perfsage_trace_thread_free};
};
struct SourceQueryGeneration {
    const SourceEntry* entry=nullptr;
    const SourceSet* sources=nullptr;
    std::size_t source_index=0;
    const ControlView* control=nullptr;
    std::vector<I> state_tids;
    std::map<I,std::size_t> state_positions;
    std::unique_ptr<perfsage::analysis::IoSourceIndex> io_index;
    std::unique_ptr<perfsage::analysis::ResourceMeasurementIndex> resource_index;
    std::unique_ptr<perfsage::analysis::IoAccessIndex> io_access_index;
    std::unique_ptr<LifecycleFactsSource> lifecycle_facts;
    std::unique_ptr<ConstraintFactsSource> constraint_facts;
    std::unique_ptr<perfsage::analysis::CpuFrequencyDomains> frequency_domains;
    OwnedHandle state_source{perfsage_state_source_free};
    // The Running view borrows immutable axes from state_source, so declaration
    // order keeps it alive through the Running source's destruction.
    OwnedHandle running_source{perfsage_running_source_free};
    std::map<I,std::unique_ptr<ThreadQueryIndex>> threads;
    std::vector<const void*> handles;
    OwnedHandle session{perfsage_query_session_free};
    bool session_dirty=true;
    std::mutex mutex;

    bool initialized=false;
    std::exception_ptr initialization_error;
    explicit SourceQueryGeneration(const SourceSet& input,std::size_t index,const ControlView& owner_control,bool deferred=false)
        :entry(&input.entries.at(index)),sources(&input),source_index(index),control(&owner_control) {if(!deferred)initialize();}
    void initialize() {
        if(initialization_error)std::rethrow_exception(initialization_error);
        if(initialized)return;
        try {
        const auto source=sources->acquire(source_index);
        if(!source.store){initialized=true;return;}
        const auto& store=*source.store;
        frequency_domains=std::make_unique<perfsage::analysis::CpuFrequencyDomains>(store,control->cancelled);
        // V02-ARENA-SUBSET: preserve eager filemap admission and all consumers.
        io_index=std::make_unique<perfsage::analysis::IoSourceIndex>(store,control->cancelled);
        // Registration copies the packed handoff into owned StateAxes. Only
        // this constructor staging changes: one arena instead of per-thread vectors.
        const auto& state_threads=store.state_threads();
        std::size_t packed_rows=0,packed_threads=0;
        for(const auto& thread:state_threads) {
            if((packed_threads++&4095u)==0u)check_cancel(*control);
            if(thread.second.size()>(std::numeric_limits<std::size_t>::max()/3)-packed_rows)
                throw std::runtime_error("native scheduler facts exceed the staging arena");
            packed_rows+=thread.second.size();
        }
        std::vector<I> packed;packed.reserve(packed_rows*3);
        std::vector<std::size_t> lengths;lengths.reserve(state_threads.size());
        state_tids.reserve(state_threads.size());
        for(const auto& thread:state_threads) {
            check_cancel(*control);
            state_positions.emplace(thread.first,state_tids.size());
            state_tids.push_back(thread.first);
            lengths.push_back(thread.second.size());
            I previous_end=-1;
            std::size_t row_index=0;
            for(const auto& row:thread.second) {
                if((row_index++&4095u)==0u)check_cancel(*control);
                if(!valid_span(row.start(),row.end())||row.kind<1||row.kind>5||row.start()<previous_end)
                    throw std::runtime_error("invalid native scheduler facts for query generation");
                previous_end=row.end();
                packed.insert(packed.end(),{row.start(),row.end(),I(row.kind-1)});
            }
        }
        std::vector<const I*> state_ptrs;state_ptrs.reserve(state_threads.size());
        std::size_t packed_offset=0;
        for(const auto length:lengths) {
            // An empty arena may have null data(); never perform null + 0.
            state_ptrs.push_back(length?packed.data()+packed_offset:nullptr);
            packed_offset+=length*3;
        }
        std::vector<I> fresh(state_threads.size(),-1);
        const auto status=perfsage_state_source_update(nullptr,state_tids.data(),state_ptrs.data(),
            lengths.data(),fresh.data(),state_tids.size(),&state_source.value);
        // Synchronous registration owns every axis before releasing this arena.
        std::vector<I>().swap(packed);
        if(status)throw std::runtime_error("native scheduler query index registration failed: "+std::to_string(status));
        const auto running_status=perfsage_running_source_from_states(state_source.value,&running_source.value);
        if(running_status)throw std::runtime_error("native Running query index registration failed: "+std::to_string(running_status));
        initialized=true;
        } catch(...) {initialization_error=std::current_exception();throw;}
    }

    void refresh_session() {
        handles.clear();handles.reserve(threads.size());
        for(const auto& row:threads)handles.push_back(row.second->thread.value);
        OwnedHandle replacement(perfsage_query_session_free);
        const auto status=perfsage_query_session_open(handles.data(),handles.size(),&replacement.value);
        if(status)throw std::runtime_error("native query session update failed: "+std::to_string(status));
        session=std::move(replacement);session_dirty=false;
    }
    ThreadQueryIndex& thread(I tid,bool ensure_session=true) {
        initialize();
        auto found=threads.find(tid);
        if(found!=threads.end()) {
            if(ensure_session&&session_dirty)refresh_session();
            return *found->second;
        }
        if(!entry||!entry->store)throw std::runtime_error("source facts are unavailable");
        const auto source=sources->acquire(source_index);
        const auto& store=*source.store;auto next=std::make_unique<ThreadQueryIndex>();next->tid=tid;
        const auto& functions=store.function_rows(tid);std::vector<I> calls;calls.reserve(functions.size()*8);
        std::map<std::string,I> name_codes,node_codes;node_codes.emplace(std::string(),0);
        for(std::size_t i=0;i<functions.size();++i) {
            if((i&4095u)==0u)check_cancel(*control);
            const auto& row=functions[i];
            if(!valid_span(row.start(),row.end())&&row.start()!=row.end())
                throw std::runtime_error("function interval is outside the query contract");
            if(row.start()<0||row.end()<row.start()||row.end()>kMaxExact||row.parent>=I(functions.size())||row.parent==I(i))
                throw std::runtime_error("invalid function identity in native query generation");
            if(!facts::valid_utf8(row.name()))throw std::runtime_error("function name is not valid UTF-8");
            const auto name=name_codes.emplace(row.name(),I(name_codes.size()));
            if(name.second)next->source_names.push_back(&row.name());
            const I identity=I(i);
            const I node=I(i)+1;
            const I parent=row.parent<0?0:row.parent+1;
            const I work=row.asynchronous||perfsage::non_stack_marker(row.name(),row.asynchronous)?0:
                (perfsage::binder_transport_wrapper(row.name())||perfsage::unit::frame_execution_envelope(row.name()))?2:1;
            calls.insert(calls.end(),{row.start(),row.end(),node,parent,identity,name.first->second,work,I(row.closed)});
        }
        const auto position=state_positions.find(tid);
        if(position!=state_positions.end()) {
            const auto status=perfsage_trace_thread_from_source(calls.data(),functions.size(),state_source.value,
                position->second,&next->thread.value);
            if(status)throw std::runtime_error("native function query index registration failed: "+
                std::to_string(status)+" source_id="+entry->descriptor.at("source_id").text()+
                " tid="+std::to_string(tid)+" functions="+std::to_string(functions.size())+
                " state_position="+std::to_string(position->second));
        } else {
            const auto status=perfsage_trace_thread_register(calls.data(),functions.size(),nullptr,0,&next->thread.value);
            if(status)throw std::runtime_error("native state-free query index registration failed: "+std::to_string(status));
        }
        auto* pointer=next.get();threads.emplace(tid,std::move(next));
        session_dirty=true;
        if(ensure_session)refresh_session();
        return *pointer;
    }
};

struct QueryStorage {
    std::array<std::vector<I>,7> columns;
    std::vector<std::string> names;
};

class UnitQueryPort final:public ScopeQueryPort {
public:
    UnitQueryPort(const SourceSet& sources,const Value& policy,Value& budget,const ControlView& control,
            const std::vector<std::uint8_t>* count_only_sources=nullptr)
        :sources_(&sources),control_(control),explanation_policy_(member(policy,"analysis_policy")) {
        context_tags_enabled_=frame_context_tags_enabled(policy);
        frame_cards_only_=value_bool(member(policy,"_frame_cards_only"));
        frame_context_=member(policy,"_native_frame_context");
        const auto platform=member(policy,"frame_platform").text();
        index_android_runtime_=!harmony_frame_platform(platform);
        index_harmony_runtime_=!android_frame_platform(platform);
        if(explanation_policy_.null())explanation_policy_=Object{};
        const auto wait_budget=resolved_query_budget(explanation_policy_);
        minimum_lock_wait_ns_=wait_budget.minimum_sleep_ns;
        if(!wait_budget.complete&&!explanation_policy_.at("sleep_wakeup_min_duration_us").null()) {
            const auto micros=value_number(explanation_policy_.at("sleep_wakeup_min_duration_us"),-1);
            if(!std::isfinite(micros)||micros<0||micros>double(kMaxExact)/1000.0)
                throw std::invalid_argument("invalid sleep wakeup minimum");
            minimum_lock_wait_ns_=I(micros*1000.0);
        }
        (void)budget;
        generations_.resize(sources.entries.size());
        for(std::size_t i=0;i<sources.entries.size();++i)cache_mutexes_.push_back(std::make_unique<std::mutex>());
        dependencies_.resize(sources.entries.size());
        buffer_dependencies_.resize(sources.entries.size());
        frame_mechanisms_.resize(sources.entries.size());
        if(sources.residency)residency_observer_=sources.residency->observe(this,[this](std::size_t index) {
            std::lock_guard<std::mutex> lock(*cache_mutexes_.at(index));
            buffer_dependencies_[index].reset();dependencies_[index].reset();generations_[index].reset();
        });
        for(std::size_t index=0;index<sources.entries.size();++index) {
            check_cancel(control_);
            const bool deferred=count_only_sources&&index<count_only_sources->size()&&(*count_only_sources)[index];
            generations_[index]=std::make_unique<SourceQueryGeneration>(sources,index,control_,deferred);
        }
    }
    std::shared_ptr<const ScopeEvidence> query(const ScopeRequest& request) override;
    std::shared_ptr<ScopeEvidence> fresh_query(const ScopeRequest& request);
    std::shared_ptr<ScopeEvidence> from_dependency(std::size_t source,I tid,
        const std::vector<perfsage::analysis::DependencyScopeFact>& scopes,
        const Value& identity,const Value& observation);
    void* thread_handle(std::size_t source,I tid) {
        if(source>=generations_.size())return nullptr;
        const auto lease=sources_->acquire(source);
        auto& generation=generation_for(source);std::lock_guard<std::mutex> lock(generation.mutex);
        return generation.thread(tid,false).thread.value;
    }
    perfsage::analysis::DependencySource& dependency_source(std::size_t source_index) {
        if(source_index>=sources_->entries.size()||!sources_->acquire(source_index).store)
            throw std::invalid_argument("dependency source is unavailable");
        const auto lease=sources_->acquire(source_index);
        auto& generation=generation_for(source_index);
        {std::lock_guard<std::mutex> lock(generation.mutex);generation.initialize();}
        std::lock_guard<std::mutex> lock(*cache_mutexes_.at(source_index));
        auto& entry=dependencies_[source_index];
        if(!entry) {
            const auto* store=lease.store;
            entry=std::make_unique<perfsage::analysis::DependencySource>(*store,
                [this,source_index](I tid){return thread_handle(source_index,tid);},
                generation.state_source.value,generation.running_source.value);
        }
        return *entry;
    }
    SourceLease source(std::size_t index)const{return sources_->acquire(index);}
    Value frame_mechanism_tags(const ScopeDescriptor& scope,const SourceEntry& source,const Value& finding) {
        const auto platform=mechanism_frame_platform(scope,source.descriptor);
        const bool android_runtime=android_frame_platform(platform);
        const bool harmony_runtime=harmony_frame_platform(platform);
        if(!android_runtime&&!harmony_runtime)return Array{};
        const bool context_tags=context_tags_enabled_&&context_tag_frame(scope);
        const auto index=scope.source_index;
        const auto& store=*source.store;
        const FrameMechanismIndex* mechanisms;
        {
            std::lock_guard<std::mutex> lock(*cache_mutexes_.at(index));
            auto& cached=frame_mechanisms_.at(index);
            if(!cached)cached=std::make_unique<FrameMechanismIndex>(store,control_.cancelled,
                android_runtime||index_android_runtime_,harmony_runtime||index_harmony_runtime_,context_tags_enabled_);
            mechanisms=cached.get();
        }
        auto tags=mechanisms->tags(store,scope,finding,android_runtime,context_tags);
        if(context_tags) {
            const auto id=member(finding,"observation_id").text();
            const auto& context=member(frame_context_,id.c_str());
            const auto& first=member(context,"first");
            if(!first.null())tags.push(first);
            const auto& background=member(context,"background");
            if(!background.null())tags.push(background);
            if(explicitly_dropped_frame(store,scope,finding))
                tags.push(Object{{"id","not_presented_frame"},{"evidence","dropped_surface_frame"}});
            else if(member(finding,"presentation_validation").null()&&!member(context,"drop").null())
                tags.push(member(context,"drop"));
        }
        return tags;
    }
    const BufferDependencyIndex& buffer_dependencies(std::size_t index) {
        if(index>=sources_->entries.size()||!sources_->acquire(index).store)
            throw std::invalid_argument("buffer dependency source is unavailable");
        const auto lease=sources_->acquire(index);
        std::lock_guard<std::mutex> lock(*cache_mutexes_.at(index));
        auto& entry=buffer_dependencies_[index];
        if(!entry)entry=std::make_unique<BufferDependencyIndex>(*lease.store,control_,
            lease.descriptor.at("source_id").text());
        return *entry;
    }
    const perfsage::analysis::IoSourceIndex* io_index(std::size_t index) {
        if(index>=generations_.size())return nullptr;
        const auto lease=sources_->acquire(index);
        auto& generation=generation_for(index);
        std::lock_guard<std::mutex> lock(generation.mutex);
        generation.initialize();return generation.io_index.get();
    }
    const ConstraintFactsSource* measured_constraints(std::size_t index,const facts::Store& store) {
        auto& generation=generation_for(index);
        std::lock_guard<std::mutex> lock(generation.mutex);
        // Frames without a CPU mask still need the per-CPU Running index.
        if(!generation.constraint_facts)generation.constraint_facts=std::make_unique<ConstraintFactsSource>(store,control_);
        return generation.constraint_facts.get();
    }
    const analysis::CpuFrequencyDomains* measured_domains(std::size_t index) {
        return generation_for(index).frequency_domains.get();
    }
    Value io_access_context(std::size_t index,I tid,I start,I end,
            const std::vector<std::pair<I,I>>& scopes) {
        if(index>=generations_.size()||scopes.empty())return Value::object();
        const auto lease=sources_->acquire(index);
        auto& generation=generation_for(index);
        // Index flags are mutable; serialize its lazy construction and queries
        // with the same source-local lock, never a global Trace lock.
        std::lock_guard<std::mutex> lock(generation.mutex);
        check_cancel(control_);
        if(!generation.entry->store)return Value::object();
        if(!generation.io_access_index)generation.io_access_index=
            std::make_unique<perfsage::analysis::IoAccessIndex>(*generation.entry->store,control_.cancelled);
        const auto& access=*generation.io_access_index;
        auto blocks=access.requests(tid,start,end,scopes,257,control_.cancelled);
        const bool block_truncated=blocks.size()>256;
        if(block_truncated)blocks.resize(256);
        Array block_rows;
        for(const auto* row:blocks)block_rows.push_back(perfsage::analysis::io_access_fact_projection(*row));
        return Object{{"block_requests",std::move(block_rows)},
            {"access_evidence",Object{{"schema","io-access-context/1"},
                {"association","same_thread_and_io_scope_overlap_not_file_or_wait_owner_proof"},
                {"block_family_present",!generation.entry->store->metadata.at("block_requests").null()},
                {"block_requests_truncated",block_truncated}}}};
    }
    const ControlView& control()const{return control_;}
private:
    SourceQueryGeneration& generation_for(std::size_t index) {
        // Every caller already holds this source's lease, excluding eviction.
        if(auto* ready=generations_.at(index).get())return *ready;
        std::lock_guard<std::mutex> lock(*cache_mutexes_.at(index));
        auto& generation=generations_.at(index);
        if(!generation)generation=std::make_unique<SourceQueryGeneration>(*sources_,index,control_,true);
        return *generation;
    }
    std::shared_ptr<ScopeEvidence> execute(std::size_t,I,const std::vector<ThreadRange>&,
        const std::string&,const Value&,const Value&);
    const SourceSet* sources_;
    ControlView control_;
    Value explanation_policy_;
    I minimum_lock_wait_ns_=0;
    std::vector<std::unique_ptr<SourceQueryGeneration>> generations_;
    std::vector<std::unique_ptr<FrameMechanismIndex>> frame_mechanisms_;
    Value frame_context_;
    bool frame_cards_only_;
    bool context_tags_enabled_=true,index_android_runtime_=true,index_harmony_runtime_=true;
    std::vector<std::unique_ptr<perfsage::analysis::DependencySource>> dependencies_;
    std::vector<std::unique_ptr<BufferDependencyIndex>> buffer_dependencies_;
    std::vector<std::unique_ptr<std::mutex>> cache_mutexes_;
    std::shared_ptr<void> residency_observer_;
};

const perfsage::analysis::IoSourceIndex* io_source_index(ScopeQueryPort& query,std::size_t source_index) {
    auto* native=dynamic_cast<UnitQueryPort*>(&query);
    return native?native->io_index(source_index):nullptr;
}

void append_buffer_dependencies(Value& work,const ScopeDescriptor& scope,const ScopeEvidence& evidence,
        const Value& sleep,ScopeQueryPort& query,const Value& policy,const ControlView& control) {
    auto* native=dynamic_cast<UnitQueryPort*>(&query);
    if(!native||!buffer_dependency_candidate(evidence))return;
    const auto packet=native->buffer_dependencies(scope.source_index).investigate(scope,evidence,sleep,
        constraint_policy(policy),control);
    if(!packet.null()) {
        work["buffer_release_facts"]=native->buffer_dependencies(scope.source_index).release_facts(packet,scope,control);
        work["buffer_backpressure"]=packet;
    }
}

std::vector<I> view_column(const void* result,I column) {
    const I* data=nullptr;std::size_t size=0;
    const auto status=perfsage_trace_result_view(result,column,&data,&size);
    if(status)throw std::runtime_error("native trace query column unavailable: "+std::to_string(status));
    return size?std::vector<I>(data,data+size):std::vector<I>();
}
template<class T> std::vector<T> copy_column(ColumnView<T> column) {
    if(!column.size)return {};
    if(!column.data)throw std::runtime_error("native scope evidence has a null column");
    return std::vector<T>(column.data,column.data+column.size);
}

std::shared_ptr<ScopeEvidence> UnitQueryPort::execute(std::size_t source_index,I tid,
        const std::vector<ThreadRange>& ranges,const std::string& profile,const Value& identity,
        const Value& observation) {
    check_cancel(control_);
    if(source_index>=sources_->entries.size())throw std::invalid_argument("scope query source index is out of range");
    const auto source_lease=sources_->acquire(source_index);
    if(!source_lease.store)return nullptr;
    const auto& retained=source_lease.store->metadata.at("fact_windows");
    if(const auto* windows=std::get_if<Array>(&retained.data))for(const auto& range:ranges) {
        bool covered=false;
        for(const auto& window:*windows)if(window.items().at(0).integer()<=range.start_ns&&window.items().at(1).integer()>=range.end_ns){covered=true;break;}
        // Strict selection never expands or invents an empty measurement:
        // use the existing explicit unavailable-evidence contract.
        if(!covered)return nullptr;
    }
    if(tid<=0||ranges.empty()||ranges.size()>1000000)throw std::invalid_argument("invalid native scope query");
    const std::set<std::string> profiles{"all","none","scheduler","running","runnable","sleep","d","io",
        "calls","function_load","shallow","deep","runnable_priority","comparison_basic"};
    if(!profiles.count(profile))throw std::invalid_argument("unknown native query profile");
    I requested=0,previous_end=-1;
    std::vector<I> scopes;scopes.reserve(ranges.size()*3);
    const bool competitor_profile=profile!="none"&&profile!="scheduler"&&
        (profile=="all"||profile=="deep"||profile=="runnable"||profile=="runnable_priority");
    std::size_t query_poll=0;
    for(const auto& range:ranges) {
        if((query_poll++&4095u)==0u)check_cancel(control_);
        if(range.tid!=tid||!valid_span(range.start_ns,range.end_ns)||range.start_ns<previous_end)
            throw std::invalid_argument("scope query ranges must be ordered, disjoint, half-open and same-thread");
        previous_end=range.end_ns;add_checked(requested,range.end_ns-range.start_ns,"scope query duration");
        // Full-scope competing Running is also an application resource fact.
        // Absence of target Runnable only suppresses its narrower overlap
        // query; it must not erase the requested full-scope measurement.
        scopes.insert(scopes.end(),{range.start_ns,range.end_ns,I(competitor_profile)});
    }
    auto& generation=generation_for(source_index);
    std::lock_guard<std::mutex> lock(generation.mutex);
    auto& index=generation.thread(tid);
    check_cancel(control_);
    PerfsageSourceQuery query{static_cast<std::size_t>(std::distance(generation.handles.begin(),
        std::find(generation.handles.begin(),generation.handles.end(),index.thread.value))),
        generation.running_source.value,generation.state_positions.count(tid)?
            I(generation.state_positions.at(tid)):I(-1),
        scopes.data(),ranges.size()};
    void* raw=nullptr;
    const auto status=perfsage_query_session_execute(generation.session.value,&query,1,&raw);
    OwnedHandle owner(perfsage_trace_result_free);owner.value=raw;
    if(status)throw std::runtime_error("native compact scope query failed: "+std::to_string(status));
    if(!raw)throw std::runtime_error("native compact scope query returned no result");
    auto storage=std::make_shared<QueryStorage>();
    auto evidence=std::make_shared<ScopeEvidence>();
    const auto totals=view_column(raw,0),keys=view_column(raw,1),calls=view_column(raw,2),
        call_states=view_column(raw,3),running=view_column(raw,4),labels=view_column(raw,5),
        competitors=view_column(raw,6);
    if(totals.size()!=ranges.size()*6||keys.size()%2||calls.size()!=keys.size()/2*9||
            call_states.size()!=keys.size()/2*6||running.size()%3||labels.size()%2||competitors.size()%4)
        throw std::runtime_error("native compact query returned malformed columns");
    auto& values=storage->columns;
    const bool calls_requested=profile!="none"&&profile!="scheduler";
    std::array<I,5> state_totals{};I unknown=0;
    for(std::size_t q=0;q<ranges.size();++q) {
        for(std::size_t state=0;state<5;++state)add_checked(state_totals[state],totals[q*6+state],"scheduler duration");
        add_checked(unknown,totals[q*6+5],"unknown scheduler duration");
    }
    std::map<I,I> global_to_local;
    std::vector<std::vector<I>> query_name_codes(ranges.size());
    std::vector<std::vector<I>> scoped_calls(ranges.size());
    if(calls_requested)for(std::size_t i=0;i<labels.size();i+=2) {
        if((i&8191u)==0u)check_cancel(control_);
        if(labels[i]<0||std::size_t(labels[i])>=ranges.size()||labels[i+1]<0||
                std::size_t(labels[i+1])>=index.source_names.size())
            throw std::runtime_error("native query returned an invalid function name identity");
        const auto global=labels[i+1];const auto q=std::size_t(labels[i]);
        if(std::find(query_name_codes[q].begin(),query_name_codes[q].end(),global)!=query_name_codes[q].end())
            throw std::runtime_error("native query returned a duplicate local function name identity");
        query_name_codes[q].push_back(global);
        I local=0;const auto found=global_to_local.find(global);
        if(found==global_to_local.end()) {
            local=I(storage->names.size());global_to_local.emplace(global,local);
            storage->names.push_back(*index.source_names[std::size_t(global)]);
        } else local=found->second;
        (void)q;
    }
    const auto call_source=sources_->acquire(source_index);
    const auto& original_functions=call_source.store->function_rows(tid);
    if(calls_requested)for(std::size_t i=0;i<keys.size()/2;++i) {
        if((i&4095u)==0u)check_cancel(control_);
        const I q=keys[i*2],source_call=keys[i*2+1];
        if(q<0||std::size_t(q)>=ranges.size()||source_call<0||
                std::size_t(source_call)>=sources_->acquire(source_index).store->function_rows(tid).size())
            throw std::runtime_error("native query returned an invalid source-call identity");
        const auto* row=calls.data()+i*9;
        if(row[6]<0||std::size_t(row[6])>=query_name_codes[std::size_t(q)].size())
            throw std::runtime_error("native query returned an invalid local name code");
        const auto global=query_name_codes[std::size_t(q)][std::size_t(row[6])];
        const auto found=global_to_local.find(global);
        if(found==global_to_local.end())throw std::runtime_error("native query name is missing from its dictionary");
        for(std::size_t col=0;col<9;++col)scoped_calls[std::size_t(q)].push_back(col==6?found->second:col==8?I(original_functions[std::size_t(source_call)].closed):row[col]);
        for(std::size_t col=0;col<6;++col)values[1].push_back(call_states[i*6+col]);
        values[2].insert(values[2].end(),{q,source_call});
    }
    if(calls_requested)for(std::size_t i=0;i<running.size();i+=3) {
        if((i&12287u)==0u)check_cancel(control_);
        if(running[i]<0||std::size_t(running[i])>=ranges.size()||running[i+2]<=running[i+1])
            throw std::runtime_error("native query returned an invalid Running interval");
        values[3].insert(values[3].end(),{running[i],running[i+1],running[i+2]});
    }
    for(const auto& calls_for_range:scoped_calls)values[0].insert(values[0].end(),calls_for_range.begin(),calls_for_range.end());

    // Raw function measurements are produced by the existing native numeric
    // kernel, per exact range, then accumulated without inventing a verdict.
    std::vector<std::pair<I,I>> exact_resource_scopes;exact_resource_scopes.reserve(ranges.size());
    for(const auto& range:ranges)exact_resource_scopes.emplace_back(range.start_ns,range.end_ns);
    perfsage::FunctionCompute work(storage->names.size());
    Value frequency_supply;
    if(profile!="comparison_basic")
        frequency_supply=generation.frequency_domains->supply(tid,exact_resource_scopes,control_.cancelled,calls_requested?&work:nullptr);
    else if(!storage->names.empty())
        generation.frequency_domains->equivalent_running(tid,exact_resource_scopes,control_.cancelled,&work);
    values[4].assign(calls_requested?storage->names.size()*6:0,0);
    values[5].assign(values[4].size(),0);
    values[6].resize(storage->names.size());
    std::vector<I> measured_call_work;
    const bool capture_oh=calls_requested&&values[0].size()/9<=OhObjectBindings::max_calls&&
        has_oh_objects({storage->names.data(),storage->names.size()});
    if(calls_requested) {
    std::vector<I> ranks(storage->names.size());
    std::vector<I> lexical(storage->names.size());std::iota(lexical.begin(),lexical.end(),I(0));
    std::stable_sort(lexical.begin(),lexical.end(),[&](I a,I b){return storage->names[std::size_t(a)]<storage->names[std::size_t(b)];});
    for(std::size_t i=0;i<lexical.size();++i)ranks[std::size_t(lexical[i])]=I(i);
    for(std::size_t q=0;q<ranges.size();++q) {
        check_cancel(control_);
        const auto& query_calls=scoped_calls[q];if(query_calls.empty())continue;
        std::vector<I> scheduler;
        for(std::size_t i=0;i<running.size();i+=3)if(std::size_t(running[i])==q)
            scheduler.insert(scheduler.end(),{running[i+1],running[i+2]});
        std::vector<I> groups(storage->names.size()*6),loads(storage->names.size()*6);
        std::vector<double> zero_deltas(storage->names.size()*2,0.0);
        PerfsageFunctionScope function_scope{1,query_calls.data(),query_calls.size()/9,scheduler.data(),scheduler.size()/2,
            ranks.data(),zero_deltas.data(),storage->names.size(),0,
            ranges[q].end_ns-ranges[q].start_ns,0.0,0.0,nullptr,nullptr,nullptr};
        PerfsageFunctionMeasurement measured{&function_scope,groups.data(),loads.data()};
        std::vector<I> call_work;
        const auto measure_status=perfsage::measure_function_calls(measured,capture_oh?&call_work:nullptr,work);
        if(measure_status)throw std::runtime_error("native function measurement failed: "+std::to_string(measure_status));
        if(capture_oh)measured_call_work.insert(measured_call_work.end(),call_work.begin(),call_work.end());
        for(std::size_t i=0;i<groups.size();++i) {
            add_checked(values[4][i],groups[i],"function measurement");
            add_checked(values[5][i],loads[i],"eligible function measurement");
        }
    }
    for(std::size_t i=0;i<work.groups.size();++i) {
        auto& amount=values[5][i*6+1];
        values[6][i]=std::max<I>(0,amount-work.groups[i].covered);
        amount=work.groups[i].equivalent(amount);
    }
    }
    const auto total_known=std::accumulate(state_totals.begin(),state_totals.end(),I(0));
    const I requested_ns=requested;
    Array range_metadata;range_metadata.reserve(ranges.size());
    for(const auto& range:ranges)range_metadata.emplace_back(Object{{"thread_id",tid},
        {"start_ns",range.start_ns},{"end_ns",range.end_ns}});
    Value resource_summary;
    if(profile!="comparison_basic") {
        if(!generation.resource_index)generation.resource_index=std::make_unique<perfsage::analysis::ResourceMeasurementIndex>(*source_lease.store);
        resource_summary=perfsage::analysis::resource_measurements(
            *source_lease.store,tid,exact_resource_scopes,control_.cancelled,generation.resource_index.get());
    }
    const auto* source_thread_name=sources_->acquire(source_index).store->thread_name(tid);
    Array runnable_running_threads;
    std::vector<std::array<I,3>> competitor_rows;
    const auto store_lease=sources_->acquire(source_index);const auto& store=*store_lease.store;
    for(std::size_t i=0;i<competitors.size();i+=4) {
        const I thread_position=competitors[i],kind=competitors[i+1],query_index=competitors[i+2],amount=competitors[i+3];
        if(thread_position<0||std::size_t(thread_position)>=generation.state_tids.size()||
                (kind!=0&&kind!=1)||query_index<0||std::size_t(query_index)>=ranges.size()||amount<=0)
            throw std::runtime_error("native query returned an invalid competing Running contribution");
        if(kind==1)competitor_rows.push_back({generation.state_tids[std::size_t(thread_position)],query_index,amount});
    }
    std::map<I,std::pair<I,I>> competitor_totals;
    for(const auto& row:competitor_rows) {
        auto& total=competitor_totals[row[0]];
        add_checked(total.first,row[2],"competing Running duration");
        total.second=std::max(total.second,ranges[std::size_t(row[1])].end_ns);
    }
    std::vector<std::array<I,3>> ordered_competitors;
    ordered_competitors.reserve(competitor_totals.size());
    for(const auto& [competitor_tid,total]:competitor_totals)
        ordered_competitors.push_back({competitor_tid,total.first,total.second});
    std::stable_sort(ordered_competitors.begin(),ordered_competitors.end(),[](const auto& a,const auto& b){
        return a[1]>b[1]||(a[1]==b[1]&&a[0]<b[0]);
    });
    const auto runnable_scopes=profile!="comparison_basic"&&!ordered_competitors.empty()?
        runnable_ranges(store,tid,exact_resource_scopes,control_):std::vector<perfsage::Span>{};
    for(const auto& row:ordered_competitors) {
        const I competitor_tid=row[0],amount=row[1],right=row[2];
        const facts::Point* priority=nullptr;
        const auto find_priority=[&](I key) {
            const auto& points=store.point_rows("priorities",key);
            const auto found=std::upper_bound(points.begin(),points.end(),right,
                [](I stamp,const facts::Point& point){return stamp<point.stamp;});
            if(found!=points.begin())priority=&*std::prev(found);
        };
        find_priority(competitor_tid);
        if(!priority)if(const auto* pid=store.process_id(competitor_tid))find_priority(*pid);
        const auto* name=store.thread_name(competitor_tid);
        Value normalized=Object{{"thread_id",competitor_tid},
            {"thread_name",name?Value(*name):Value(std::string())},{"running_ns",amount},
            {"scheduler_priority",priority?Value(priority->a()):Value()}};
        if(profile!="comparison_basic"&&runnable_running_threads.size()<5) {
            const auto equivalent=generation.frequency_domains->equivalent_running(competitor_tid,runnable_scopes,control_.cancelled);
            for(const auto& field:std::get<Object>(equivalent.data))normalized[field.first]=field.second;
        }
        runnable_running_threads.push_back(std::move(normalized));
    }
    Array fact_families{"scheduler_states"};
    Object fact_family_status{{"scheduler_states","queried"}}; // queried scope and raw scheduler coverage are independent
    if(calls_requested)fact_families.insert(fact_families.end(),
        {"function_calls","running_intervals","function_loads"});
    if(calls_requested) {
        fact_family_status["function_calls"]="queried";
        fact_family_status["running_intervals"]="queried";
        fact_family_status["function_loads"]="queried";
    }
    if(competitor_profile) {
        fact_families.insert(fact_families.end(),{"competing_running","priority_samples"});
        fact_family_status["competing_running"]="queried";
        fact_family_status["priority_samples"]="queried";
    }
    Value metadata=Object{{"identity",identity},{"observation",observation},{"profile",profile},
        {"thread_name",source_thread_name?Value(*source_thread_name):Value()},
        {"ranges",std::move(range_metadata)},
        {"runnable_running_threads",std::move(runnable_running_threads)},
        {"requested_ns",requested_ns},{"coverage",Object{{"requested_ns",requested_ns},
            {"known_ns",total_known},{"unknown_ns",unknown},
            {"complete",unknown==0&&total_known==requested_ns&&facts::trace_integrity_complete(store)},
            {"trace_integrity",store.metadata.at("trace_integrity")}}},
        {"fact_families",std::move(fact_families)},
        {"fact_family_status",std::move(fact_family_status)},
        {"resource_measurements",std::move(resource_summary)}};
    if(competitor_profile) {
        metadata["runnable_observations"]=runnable_observations(
            store,tid,exact_resource_scopes,ordered_competitors,control_);
        append_runnable_contention(metadata["resource_measurements"],metadata.at("runnable_observations"),
            store,tid,state_totals[1],unknown,
            checked_ns(value_number(explanation_policy_.at("explanation_min_duration_ms"),1.0),"explanation minimum"),
            ordered_competitors,control_);
    }
    if(profile!="comparison_basic")metadata["frequency_supply"]=std::move(frequency_supply);
    if(profile=="comparison_basic") {
        // Keep the same scheduler/call/function kernels and exact coverage.
        // Comparison foundation work does not request resource/lifecycle facts.
        auto& fields=std::get<Object>(metadata.data);
        for(const auto* key:{"resource_measurements","runnable_running_threads"})fields.erase(key);
    }
    if(profile=="all"||profile=="deep"||profile=="sleep"){
        if(!generation.lifecycle_facts)generation.lifecycle_facts=std::make_unique<LifecycleFactsSource>(store,explanation_policy_,control_,
            perfsage::analysis::priority_direction(sources_->acquire(source_index).descriptor.at("priority_semantics").text()),minimum_lock_wait_ns_);
        metadata["scenario_evidence"]=generation.lifecycle_facts->query(tid,ranges,control_);
    }
    if(competitor_profile){
        const auto platform=value_text(member(sources_->acquire(source_index).descriptor,"analysis_platform"));
        if(platform!="aosp"&&platform!="android"&&!store.next_info.rows(tid).empty()){
            if(!generation.constraint_facts)generation.constraint_facts=std::make_unique<ConstraintFactsSource>(store,control_);
            metadata["constraint_context"]=generation.constraint_facts->query(
                tid,ranges,value_int(member(identity,"frame_start_ns"),ranges.front().start_ns),
                metadata.at("frequency_supply"),control_,frame_cards_only_);
        }
    }
    evidence->scope.ordinal=0;evidence->scope.source_index=source_index;evidence->scope.tid=tid;
    evidence->scope.start_ns=ranges.front().start_ns;evidence->scope.end_ns=ranges.back().end_ns;
    evidence->lifetime=storage;
    evidence->states_ns=state_totals;evidence->unknown_ns=unknown;
    evidence->calls={values[0].data(),values[0].size()};
    evidence->call_states={values[1].data(),values[1].size()};
    evidence->source_calls={values[2].data(),values[2].size()};
    evidence->running={values[3].data(),values[3].size()};
    evidence->function_loads={values[4].data(),values[4].size()};
    evidence->decision_loads={values[5].data(),values[5].size()};
    evidence->uncovered_work={values[6].data(),values[6].size()};
    evidence->names={storage->names.data(),storage->names.size()};
    evidence->metadata=std::move(metadata);
    if(calls_requested)evidence->oh_objects=bind_oh_objects(*call_source.store,*evidence,measured_call_work,control_);
    return evidence;
}

void append_reference_frame_link(ScopeDescriptor& scope,I frame_identity) {
    // A severity window is evidence time, not the recorded doFrame extent.
    // Keep render-thread association anchored to the original directory frame.
    const auto& metadata=member(scope.observation,"scope");
    auto basis=value_text(member(scope.observation,"analysis_window_basis"));
    if(basis.empty())basis=value_text(member(metadata,"analysis_window_basis"));
    const bool severity=jank_marker_window(basis)||basis=="severity_fixed_periods_ending_at_do_frame_end"||basis=="jank_counter_or_actual_start_to_frame_end"||basis=="on_vsync_to_do_frame_end"||
        basis=="previous_do_frame_end_to_do_frame_end";
    const bool harmony_delay=basis=="skipped_time_or_actual_start_to_receive_end"||basis=="harmony_radar_frame";
    const auto start=harmony_delay?value_int(member(metadata,"receive_vsync_start_ns"),scope.start_ns):
        severity?value_int(member(metadata,"do_frame_start_ns"),scope.start_ns):scope.start_ns;
    const auto end=harmony_delay?value_int(member(metadata,"receive_vsync_end_ns"),scope.end_ns):
        severity?value_int(member(metadata,"do_frame_end_ns"),scope.end_ns):scope.end_ns;
    scope.frame_links.push_back({scope.tid,frame_identity,start,end,"main"});
}

std::vector<std::pair<I,I>> exact_ranges(const ScopeEvidence& evidence,const ScopeDescriptor& scope) {
    std::vector<std::pair<I,I>> result;
    const auto& rows=value_array(evidence.metadata.at("ranges"));I previous=-1;
    for(const auto& row:rows) {
        const I start=value_int(row.at("start_ns"),-1),end=value_int(row.at("end_ns"),-1);
        if(!valid_span(start,end)||start<previous||start<scope.start_ns||end>scope.end_ns)
            throw std::runtime_error("scope evidence carries invalid exact intervals");
        previous=end;result.emplace_back(start,end);
    }
    if(result.empty())result.emplace_back(scope.start_ns,scope.end_ns);
    return result;
}

std::shared_ptr<const ScopeEvidence> UnitQueryPort::query(const ScopeRequest& request) {
    return fresh_query(request);
}

std::shared_ptr<ScopeEvidence> UnitQueryPort::fresh_query(const ScopeRequest& request) {
    return execute(request.source_index,request.tid,request.ranges,request.profile,request.identity,Value::object());
}

std::shared_ptr<ScopeEvidence> UnitQueryPort::from_dependency(std::size_t source_index,I tid,
        const std::vector<perfsage::analysis::DependencyScopeFact>& scopes,const Value& identity,
        const Value& observation) {
    check_cancel(control_);
    if(source_index>=sources_->entries.size()||!sources_->acquire(source_index).store)return nullptr;
    if(scopes.empty())return nullptr;
    std::vector<ThreadRange> ranges;ranges.reserve(scopes.size());
    for(const auto& scope:scopes) {
        if(scope.profile<0||scope.profile>5||!scope.query_result||!valid_span(scope.start_ns,scope.end_ns))
            throw std::runtime_error("dependency scope facts are incomplete");
        ranges.push_back({tid,scope.start_ns,scope.end_ns});
    }
    // Query by exact disjoint contribution spans. The query is native and
    // uses the generation's immutable indexes; no bounding interval is used.
    return execute(source_index,tid,ranges,"all",identity,observation);
}

using JointFrameEvidence=ComparisonFrameWork;

// execute() creates a fresh evidence owner. Bind its scope before publishing
// it as const. Other ports may share immutable results across observations.
std::shared_ptr<ScopeEvidence> component_measurement(ScopeQueryPort& query,const ScopeRequest& request) {
    if(auto* native=dynamic_cast<UnitQueryPort*>(&query))return native->fresh_query(request);
    const auto shared=query.query(request);
    return shared?std::make_shared<ScopeEvidence>(*shared):nullptr;
}

JointFrameEvidence query_joint_frame_evidence(const SourceEntry& source,const ScopeDescriptor& scope,
        const std::shared_ptr<const ScopeEvidence>& main_owner,ScopeQueryPort& query,const ControlView& control,
        const std::string& requested_profile,const ComparisonFrameWorkIndex* comparison_index=nullptr) {
    const auto& original=*main_owner;
    JointFrameEvidence result;result.main_evidence=main_owner;
    const auto query_profile=requested_profile.empty()?
        value_text(original.metadata.at("profile"),"all"):requested_profile;
    if(scope.frame_links.empty())return result;
    result.attempted=true;
    auto fail=[&](const std::string& status) {
        result.status=status;
        if(!std::holds_alternative<Object>(result.responsibility.data)||
                std::get<Object>(result.responsibility.data).empty())
            result.responsibility=Object{{"status",status},{"accounting","responsibility_path"}};
        return result;
    };
    auto platform=value_text(member(member(member(scope.observation,"metric"),"scope"),"platform"));
    if(platform.empty())platform=value_text(member(member(scope.observation,"scope"),"platform"));
    if(platform.empty())platform=value_text(source.descriptor.at("frame_platform"));
    if(platform.empty())platform=value_text(source.descriptor.at("platform"));
    const auto& metric_scope=member(member(scope.observation,"metric"),"scope");
    const auto& metadata=metric_scope.null()?member(scope.observation,"scope"):metric_scope;
    const auto basis=value_text(member(metadata,"analysis_window_basis"));
    if(basis=="jank_marker_lookback_to_do_frame_end") {
        result.status="main_only";
        result.responsibility=Object{{"status",result.status},{"main_thread_id",scope.tid},
            {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},{"main_observed_ns",scope.end_ns-scope.start_ns},
            {"delegated_sleep_ns",I(0)},{"delegated_sleep_ranges",Array{}}};
        return result;
    }
    const bool marker_draws=basis=="jank_marker_lookback_to_render_end";
    const bool rs=value_text(member(metadata,"frame_association"))=="rs_render_vsync";
    if(!rs&&harmony_frame_platform(platform))return fail("not_applicable");
    if(!rs&&platform!="aosp"&&platform!="android"&&platform!="guest"&&platform!="all"&&platform!="")
        return fail("platform_not_supported");
    if(!source.store)return fail("source_facts_unavailable");
    struct FrameWindow {I identity,start,end;};
    std::map<std::pair<I,I>,FrameWindow> frame_windows;
    perfsage::analysis::RenderThreadAssociation rs_render;
    if(rs) {
        const I tid=value_int(member(metadata,"render_tid"),-1);
        const I start=value_int(member(metadata,"rs_render_start_ns"),-1);
        const I end=value_int(member(metadata,"rs_render_end_ns"),-1);
        const auto* name=source.store->thread_name(tid);
        if(!name||name->rfind("RSUniRenderThre",0)!=0||start>=end)return fail("render_frame_unavailable");
        rs_render={"linked",tid,start,end,start,end};
    }
    for(const auto& link:scope.frame_links)if(link.tid==scope.tid&&link.frame_identity>=0&&
            link.start_ns<scope.end_ns&&link.end_ns>scope.start_ns) {
        // The radar window may also cover the next RS callback.
        if(rs&&link.start_ns!=value_int(member(metadata,"receive_vsync_start_ns"),-1))continue;
        const I start=marker_draws?link.start_ns:std::max(scope.start_ns,link.start_ns);
        const I analysis_end=value_int(member(metric_scope,"analysis_end_ns"),
            value_int(member(member(scope.observation,"scope"),"analysis_end_ns"),link.end_ns));
        const I end=std::min(scope.end_ns,rs?link.end_ns:std::max(link.end_ns,analysis_end));
        if(start>=end)continue;
        const auto key=std::make_pair(link.frame_identity,start);
        auto [it,inserted]=frame_windows.emplace(key,FrameWindow{link.frame_identity,start,end});
        if(!inserted&&it->second.end!=end)return fail("main_frame_identity_ambiguous");
    }
    if(frame_windows.empty())return fail("main_frame_identity_unavailable");
    std::map<I,std::vector<ThreadRange>> render_ranges_by_tid;
    std::map<I,std::vector<I>> identities_by_tid;
    struct Transfer {I start,end,frame;};std::vector<Transfer> transfers;
    for(const auto& [key,frame]:frame_windows) {
        (void)key;check_cancel(control);
        const auto association=rs?rs_render:comparison_index?
            indexed_comparison_render_frame(*comparison_index,scope.tid,frame.identity,frame.start,frame.end,control,marker_draws):
            perfsage::analysis::find_render_thread(*source.store,scope.tid,frame.identity,frame.start,frame.end,marker_draws);
        if(association.status!="linked") {
            bool post_wait_seen=false;
            if(comparison_index)post_wait_seen=indexed_comparison_post_wait_seen(
                *comparison_index,original,scope.tid,frame.start,frame.end,control);
            else for(const auto& fn:source.store->function_rows(scope.tid))
                if(fn.closed&&fn.start()<frame.end&&fn.end()>frame.start&&fn.name().find("postAndWait")!=std::string::npos) {
                    post_wait_seen=true;break;
                }
            if(post_wait_seen)return fail(association.status);
            continue;
        }
        const auto responsibility=marker_draws?perfsage::analysis::plan_marker_handoff(
            *source.store,scope.tid,frame.start,frame.end,frame.identity,association):
            rs?perfsage::analysis::plan_rs_handoff(
            *source.store,scope.tid,frame.start,frame.end,association):comparison_index?
            indexed_comparison_post_and_wait(*comparison_index,original,scope.tid,
                association.thread_id,frame.start,frame.end,frame.identity,control):
            perfsage::analysis::plan_post_and_wait(*source.store,scope.tid,
                association.thread_id,frame.start,frame.end,frame.identity,
                perfsage::analysis::FramePlatform::android);
        // Keep every draw, even without a handoff. Never measure the gap between VRIs.
        auto& ranges=render_ranges_by_tid[association.thread_id];
        if(marker_draws)for(const auto& draw:association.draws)
            ranges.push_back({draw.owner_tid,draw.start_ns,draw.end_ns});
        else ranges.push_back({association.thread_id,association.task_start_ns,association.task_end_ns});
        identities_by_tid[association.thread_id].push_back(frame.identity);
        if(responsibility.status=="no_complete_post_and_wait")continue;
        if(responsibility.status!="linked")return fail(responsibility.status);
        I cursor=frame.start;
        for(const auto& interval:responsibility.intervals) {
            if(interval.start_ns!=cursor||interval.end_ns<=interval.start_ns||interval.end_ns>frame.end)
                return fail("invalid_responsibility_partition");
            cursor=interval.end_ns;
            if(interval.owner_tid==association.thread_id) {
                if(interval.end_ns>scope.start_ns)
                    transfers.push_back({std::max(interval.start_ns,scope.start_ns),interval.end_ns,frame.identity});
            } else if(interval.owner_tid!=scope.tid)return fail("responsibility_owner_mismatch");
        }
        if(cursor!=frame.end)return fail("invalid_responsibility_partition");
    }
    if(transfers.empty()&&render_ranges_by_tid.empty())return fail("no_complete_post_and_wait");
    std::sort(transfers.begin(),transfers.end(),[](const auto& a,const auto& b){
        return std::tie(a.start,a.end,a.frame)<std::tie(b.start,b.end,b.frame);});
    I render_owned=0;std::vector<ThreadRange> main_ranges;std::vector<Value> owner_rows;
    const I duration=scope.end_ns-scope.start_ns;
    I cursor=scope.start_ns;
    for(const auto& transfer:transfers) {
        if(transfer.start<cursor||transfer.end<=transfer.start||transfer.end>scope.end_ns)
            return fail("overlapping_frame_responsibility_intervals");
        if(cursor<transfer.start) {
            main_ranges.push_back({scope.tid,cursor,transfer.start});
            owner_rows.emplace_back(Object{{"thread_id",scope.tid},{"start_ns",cursor},{"end_ns",transfer.start}});
        }
        I owner_tid=0;
        for(const auto& [tid,identities]:identities_by_tid)
            if(std::find(identities.begin(),identities.end(),transfer.frame)!=identities.end()) {
                if(owner_tid)return fail("ambiguous_render_responsibility_owner");owner_tid=tid;
            }
        if(!owner_tid)return fail("render_responsibility_owner_missing");
        owner_rows.emplace_back(Object{{"thread_id",owner_tid},{"start_ns",transfer.start},
            {"end_ns",transfer.end},{"frame_identity",transfer.frame}});
        add_checked(render_owned,transfer.end-transfer.start,"render responsibility duration");
        cursor=transfer.end;
    }
    if(cursor<scope.end_ns) {
        main_ranges.push_back({scope.tid,cursor,scope.end_ns});
        owner_rows.emplace_back(Object{{"thread_id",scope.tid},{"start_ns",cursor},{"end_ns",scope.end_ns}});
    }
    std::sort(owner_rows.begin(),owner_rows.end(),[](const Value& a,const Value& b){
        return value_int(a.at("start_ns"),0)<value_int(b.at("start_ns"),0);});
    if(main_ranges.empty())return fail("responsibility_partition_has_no_main_work");
    // Full main-thread facts remain authoritative. Only Sleep inside a proven
    // handoff is excluded from duplicate dependency investigation.
    Array delegated_sleep;I delegated_sleep_ns=0;
    for(const auto& transfer:transfers) {
        const auto& states=source.store->state_rows(scope.tid);
        auto row=std::lower_bound(states.begin(),states.end(),transfer.start,
            [](const auto& state,I stamp){return state.end()<=stamp;});
        for(;row!=states.end()&&row->start()<transfer.end;++row)if(row->kind==3) {
            const I a=std::max(transfer.start,row->start()),b=std::min(transfer.end,row->end());
            if(a<b){delegated_sleep.emplace_back(Object{{"start_ns",a},{"end_ns",b}});delegated_sleep_ns+=b-a;}
        }
    }
    const I main_owned=duration-render_owned;
    for(const auto& [tid,ranges]:render_ranges_by_tid) {
        ScopeRequest render_request;render_request.source_index=scope.source_index;render_request.tid=tid;
        render_request.ranges=ranges;std::sort(render_request.ranges.begin(),render_request.ranges.end(),
            [](const auto& a,const auto& b){return std::tie(a.start_ns,a.end_ns)<std::tie(b.start_ns,b.end_ns);});
        std::vector<ThreadRange> disjoint;
        for(const auto& range:render_request.ranges) {
            if(!disjoint.empty()&&range.start_ns<=disjoint.back().end_ns)
                disjoint.back().end_ns=std::max(disjoint.back().end_ns,range.end_ns);
            else disjoint.push_back(range);
        }
        render_request.ranges=std::move(disjoint);
        render_request.profile=query_profile;render_request.identity=Object{{"scope_ordinal",I(scope.ordinal)},
            {"thread_role","render"},{"purpose","post_and_wait_responsibility"},{"frame_start_ns",scope.start_ns}};
        auto render=component_measurement(query,render_request);if(!render)return fail("joint_render_query_unavailable");
        const auto& coverage=render->metadata.at("coverage");I requested=0;
        for(const auto& range:render_request.ranges)add_checked(requested,range.end_ns-range.start_ns,"render query duration");
        if(value_int(coverage.at("requested_ns"),-1)!=requested)
            return fail("joint_thread_scheduler_coverage_incomplete");
        result.components.emplace_back();auto& component=result.components.back();
        component.thread_id=tid;component.frame_identities=identities_by_tid[tid];
        component.scope=scope;component.scope.tid=tid;component.scope.frame_links.clear();
        component.scope.start_ns=render_request.ranges.front().start_ns;
        component.scope.end_ns=render_request.ranges.back().end_ns;
        component.scope.purpose="render_component";
        render->scope=component.scope;component.evidence=std::move(render);
    }
    if(result.components.empty())return fail("joint_render_query_unavailable");
    if(main_owned<0||render_owned<0||main_owned>duration||render_owned>duration||main_owned+render_owned!=duration)
        return fail("invalid_responsibility_partition");
    I render_measured=0;
    for(const auto& component:result.components)for(const auto& range:exact_ranges(*component.evidence,component.scope))
        add_checked(render_measured,range.second-range.first,"render measured duration");
    result.responsibility=Object{{"status","linked"},{"accounting","independent_thread_time"},
        {"main_thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"main_owned_ns",main_owned},{"render_owned_ns",render_owned},{"total_owned_ns",duration},
        {"main_observed_ns",duration},{"render_observed_ns",render_measured},
        {"delegated_sleep_ns",delegated_sleep_ns},{"delegated_sleep_ranges",delegated_sleep},
        {"ownership_intervals",std::move(owner_rows)}};
    if(rs)result.responsibility["frame_association"]="rs_render_vsync";
    // Query the complement of delegated Sleep, not the complement of the
    // whole postAndWait call. This keeps factual coverage and all non-Sleep
    // work consistent for both decision selection and dependency traversal.
    if(delegated_sleep_ns>0) {
        ScopeRequest main_request;main_request.source_index=scope.source_index;
        main_request.tid=scope.tid;main_request.profile=query_profile;
        main_request.identity=Object{{"purpose","nondelegated_main_work"},{"scope_ordinal",I(scope.ordinal)},
            {"frame_start_ns",scope.start_ns}};
        for(const auto& span:exact_ranges(original,scope)) {
            I cursor=span.first;
            for(const auto& row:delegated_sleep) {
                const I a=std::max(span.first,value_int(row.at("start_ns"),0));
                const I b=std::min(span.second,value_int(row.at("end_ns"),0));
                if(a>=b)continue;
                if(cursor<a)main_request.ranges.push_back({scope.tid,cursor,a});
                cursor=std::max(cursor,b);
            }
            if(cursor<span.second)main_request.ranges.push_back({scope.tid,cursor,span.second});
        }
        if(!main_request.ranges.empty()) {
            auto main=component_measurement(query,main_request);
            if(!main)return fail("nondelegated_main_query_unavailable");
            main->scope=scope;result.main_evidence=std::move(main);
        } else {
            auto empty=std::make_shared<ScopeEvidence>(original);empty->states_ns.fill(0);
            empty->unknown_ns=0;empty->metadata["coverage"]=Object{{"requested_ns",0},{"known_ns",0},{"unknown_ns",0},{"complete",true}};
            result.main_evidence=std::move(empty);
        }
    }
    result.ready=true;result.status="linked";return result;
}

void append_frame_unique(Array& destination,Value row,I tid,const char* role,const char* related_field) {
    if(!std::holds_alternative<Object>(row.data))return;
    row["thread_id"]=tid;row["thread_role"]=role;
    auto id=value_text(row.at("root_cause_id"));if(id.empty())id=value_text(row.at("id"));
    if(id.empty()){destination.push_back(std::move(row));return;}
    for(auto& existing:destination) {
        if(!std::holds_alternative<Object>(existing.data))continue;
        auto existing_id=value_text(existing.at("root_cause_id"));if(existing_id.empty())existing_id=value_text(existing.at("id"));
        if(existing_id!=id)continue;
        auto& object=std::get<Object>(existing.data);
        auto found=object.find(related_field);
        if(found==object.end())found=object.emplace(related_field,Array{}).first;
        auto* rows=std::get_if<Array>(&found->second.data);
        if(rows)rows->push_back(std::move(row));
        return;
    }
    destination.push_back(std::move(row));
}

// Supplemental evidence has its own ranges. It must not change the frozen
// primary responsibility partition, detector count or frame duration.
std::vector<JointFrameEvidence::Component> query_aosp_frame_context(
        const SourceEntry& source,const ScopeDescriptor& scope,const ScopeEvidence& bounded,ScopeQueryPort& query,
        const ControlView& control,const std::string& profile,const Value& policy,Array& gaps) {
    std::vector<JointFrameEvidence::Component> output;
    if(!source.store||scope.purpose=="aosp_frame_context"||scope.purpose=="lock_owner_dependency"||!thread_allowed(policy,scope.tid))return output;
    const auto& functions=source.store->function_rows(scope.tid);
    std::vector<const facts::Function*> frames;
    std::set<I> frame_indices;
    // Reuse the source references of the bounded query: never scan the whole
    // Trace again per frame or bypass a profile which did not request calls.
    for(std::size_t i=0;i<bounded.source_calls.size/2;++i) {
        if((i&1023u)==0)check_cancel(control);
        const I index=bounded.source_calls.data[i*2+1];
        if(index<0||std::size_t(index)>=functions.size()||!frame_indices.insert(index).second)continue;
        const auto& fn=functions[std::size_t(index)];
        if(fn.closed&&!fn.asynchronous&&!perfsage::non_stack_marker(fn.name(),fn.asynchronous)&&
            fn.start()<scope.end_ns&&fn.end()>scope.start_ns&&perfsage::analysis::application_frame_identity(fn.name())>=0)frames.push_back(&fn);
    }
    std::set<std::tuple<I,I,I>> selected;
    const auto add=[&](I tid,I start,I end,I identity,const char* role) {
        if(start<0||end<=start||!thread_allowed(policy,tid)||!selected.emplace(tid,start,end).second)return;
        check_cancel(control);
        ScopeRequest request;request.source_index=scope.source_index;request.tid=tid;
        request.ranges={{tid,start,end}};request.profile=profile;
        request.identity=Object{{"scope_ordinal",I(scope.ordinal)},
            {"purpose","aosp_frame_context"},{"thread_role",role},{"frame_identity",identity},{"frame_start_ns",scope.start_ns}};
        auto evidence=component_measurement(query,request);
        if(!evidence){gaps.emplace_back(Object{{"reason","aosp_context_query_unavailable"},
            {"thread_id",tid},{"start_ns",start},{"end_ns",end}});return;}
        JointFrameEvidence::Component component;component.thread_id=tid;component.frame_identities={identity};
        component.scope=scope;component.scope.tid=tid;component.scope.start_ns=start;component.scope.end_ns=end;
        component.scope.frame_links.clear();component.scope.purpose="aosp_frame_context";
        evidence->scope=component.scope;
        component.evidence=std::move(evidence);output.push_back(std::move(component));
    };
    for(const auto* frame:frames) {
        check_cancel(control);const I identity=perfsage::analysis::application_frame_identity(frame->name());
        const auto count=std::count_if(frames.begin(),frames.end(),[&](const auto* other){
            return perfsage::analysis::application_frame_identity(other->name())==identity;});
        if(count!=1){gaps.emplace_back(Object{{"reason","aosp_main_frame_identity_ambiguous"},
            {"frame_identity",identity}});continue;}
        const auto render=perfsage::analysis::find_render_thread(*source.store,scope.tid,
            identity,frame->start(),frame->end());
        if(render.status=="linked")add(render.thread_id,std::max(scope.end_ns,render.task_start_ns),
            render.task_end_ns,identity,"render");
        else if(render.status=="render_thread_ambiguous")
            gaps.emplace_back(Object{{"reason",render.status},{"frame_identity",identity}});
        // No extrapolated first-frame or nearest-time padding. A complete
        // preceding application frame is the only frame-prework boundary.
        if(frames.size()==1&&frame->start()>=scope.start_ns) {
            const facts::Function* previous=nullptr;
            auto it=std::lower_bound(functions.begin(),functions.end(),frame->start(),
                [](const auto& row,I start){return row.start()<start;});
            for(;it!=functions.begin();) {
                --it;check_cancel(control);
                if(!it->closed||it->asynchronous||it->end()>frame->start()||perfsage::analysis::application_frame_identity(it->name())<0)continue;
                previous=&*it;break;
            }
            if(previous&&scope.purpose=="jank")
                add(scope.tid,previous->end(),std::min(scope.start_ns,frame->start()),identity,"main");
        }
    }
    return output;
}

std::string stable_native_id(const char* kind,const Value& identity) {
    const auto encoded=identity.json();std::uint64_t hash=14695981039346656037ULL;
    for(const unsigned char byte:encoded){hash^=byte;hash*=1099511628211ULL;}
    static constexpr char hex[]="0123456789abcdef";std::string suffix(16,'0');
    for(std::size_t i=0;i<16;++i)suffix[15-i]=hex[(hash>>(i*4))&0xf];
    return std::string("native-")+kind+":"+suffix;
}

Array grouping_call_structure(const ScopeEvidence& evidence) {
    std::vector<std::size_t> calls;
    for(std::size_t row=0;row<evidence.calls.size/9;++row)calls.push_back(row);
    const auto less=[&](std::size_t a,std::size_t b) {
        const auto* left=evidence.calls.data+a*9;const auto* right=evidence.calls.data+b*9;
        return std::tie(left[0],left[1],a)<std::tie(right[0],right[1],b);
    };
    const auto count=std::min<std::size_t>(4,calls.size());
    std::partial_sort(calls.begin(),calls.begin()+count,calls.end(),less);
    Array output;
    for(std::size_t index=0;index<count;++index) {
        const auto* call=evidence.calls.data+calls[index]*9;
        const auto name=call[6]>=0&&std::size_t(call[6])<evidence.names.size?
            Value(evidence.names.data[std::size_t(call[6])]):Value("");
        output.emplace_back(Object{{"name",name},{"start_ns",call[0]},{"end_ns",call[1]}});
    }
    return output;
}

Array compact_function_groups(const ScopeEvidence& evidence,bool with_bounds=false) {
    Array result;
    if(!evidence.function_loads.data||evidence.function_loads.size%6||
            !evidence.names.data||evidence.function_loads.size/6>evidence.names.size)return result;
    const auto groups=evidence.function_loads.size/6;
    if(!groups)return result;
    result.reserve(groups);
    const auto count=evidence.calls.data&&evidence.calls.size%9==0&&
        evidence.source_calls.data&&evidence.source_calls.size%2==0?
        std::min(evidence.calls.size/9,evidence.source_calls.size/2):0;
    // Index the existing rows once. Prepending in reverse keeps first-seen
    // source IDs in the original order even for disjoint scope ranges.
    std::vector<std::size_t> first_call(groups,count),next_call(count);
    for(std::size_t i=count;i-- > 0;) {
        const I group=evidence.calls.data[i*9+6];
        if(group<0||std::size_t(group)>=groups)continue;
        auto& head=first_call[std::size_t(group)];
        next_call[i]=head;head=i;
    }
    for(std::size_t group=0;group<groups;++group) {
        const auto* row=evidence.function_loads.data+group*6;Array source_ids;std::set<I> unique;
        const bool has_calls=first_call[group]!=count;
        bool measurement_complete=evidence.calls.size/9==evidence.source_calls.size/2;
        I first=evidence.scope.end_ns,last=evidence.scope.start_ns;
        for(std::size_t i=first_call[group];i<count;i=next_call[i]) {
            if(with_bounds) {
                first=std::min(first,evidence.calls.data[i*9]);
                last=std::max(last,evidence.calls.data[i*9+1]);
            }
            if(!evidence.call_states.data||evidence.call_states.size<count*6||evidence.call_states.data[i*6+5]!=0)
                measurement_complete=false;
            const I source_call=evidence.source_calls.data[i*2+1];
            if(source_call>=0&&unique.insert(source_call).second)source_ids.emplace_back(source_call);
        }
        result.emplace_back(Object{{"name",evidence.names.data[group]},{"calls",row[0]},
            {"wall_ns",row[1]},{"running_ns",row[2]},
            {"exclusive_running_ns",row[3]},{"exclusive_wall_ns",row[4]},
            {"equivalent_exclusive_running_ns",evidence.decision_loads.data[group*6+1]},
            {"uncovered_exclusive_running_ns",evidence.uncovered_work.data[group]},
            {"inclusive_running_ns",row[2]},{"inclusive_wall_ns",row[1]},
            {"eligible_calls",row[5]},{"measurement_complete",has_calls&&measurement_complete}});
        result.back()["source_call_ids"]=std::move(source_ids);
        if(with_bounds&&has_calls) {
            result.back()["start_ns"]=first;result.back()["end_ns"]=last;
        }
    }
    return result;
}

Array exact_state_timeline(const facts::Store& store,const ScopeDescriptor& scope,
        const std::vector<std::pair<I,I>>& exact,const ControlView& control) {
    static constexpr const char* labels[]={"unknown","running","runnable","sleep","d","io"};
    Array rows;const auto& states=store.state_rows(scope.tid);std::size_t poll=0;
    for(auto cursor=std::lower_bound(states.begin(),states.end(),scope.start_ns,
            [](const facts::State& state,I stamp){return state.end()<=stamp;});
            cursor!=states.end()&&cursor->start()<scope.end_ns;++cursor) {const auto& state=*cursor;
        if((poll++&4095u)==0u)check_cancel(control);
        if(state.kind<1||state.kind>5)continue;
        for(const auto& span:exact) {
            const I start=std::max(state.start(),span.first),end=std::min(state.end(),span.second);
            if(start<end)rows.emplace_back(Object{{"thread_id",scope.tid},{"state",labels[state.kind]},
                {"start_ns",start},{"end_ns",end},{"cpu",state.cpu()}});
        }
    }
    return rows;
}

// Display-only source columns for a content thread. No mechanism query or root is run.
void append_content_preview_participant(const SourceEntry& source,const ScopeDescriptor& window,
        I tid,const std::string& role,const std::vector<I>& pins,UnitQueryPort& query,
        Array& tracks,std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>>& participants,
        const ControlView& control) {
    const auto& store=*source.store;const auto& functions=store.function_rows(tid);
    ScopeDescriptor local;local.ordinal=window.ordinal;local.source_index=window.source_index;
    local.tid=tid;local.start_ns=window.start_ns;local.end_ns=window.end_ns;
    const auto context=perfsage::trace_preview_calls(query.thread_handle(window.source_index,tid),
        window.start_ns,window.end_ns,81,control.cancelled);
    std::set<I> selected;bool truncated=false,ancestor_gap=false;
    const auto pin=[&](I index,bool required) {
        std::set<I> chain,seen;I current=index;
        while(current>=0&&std::size_t(current)<functions.size()&&seen.insert(current).second) {
            check_cancel(control);const auto& fn=functions[std::size_t(current)];
            if(fn.start()<window.end_ns&&fn.end()>window.start_ns&&!perfsage::non_stack_marker(fn.name(),fn.asynchronous))chain.insert(current);
            current=fn.parent;if(seen.size()>=128&&current>=0){ancestor_gap=true;break;}
        }
        auto combined=selected;combined.insert(chain.begin(),chain.end());
        if(combined.size()>80){truncated=true;ancestor_gap|=required;return;}selected=std::move(combined);
    };
    for(const I index:pins)pin(index,true);
    for(const I index:context)pin(index,false);
    truncated|=context.size()>80;
    auto columns=std::make_shared<std::vector<I>>();columns->reserve(selected.size()*2);
    for(const I index:selected)columns->insert(columns->end(),{I(0),index});
    auto evidence=std::make_shared<ScopeEvidence>();evidence->scope=local;evidence->lifetime=columns;
    evidence->metadata=Object{{"coverage",Object{{"complete",false}}}};
    evidence->source_calls={columns->data(),columns->size()};
    const auto& states=store.state_rows(tid);
    const auto first=std::lower_bound(states.begin(),states.end(),window.start_ns,[](const facts::State& state,I time){return state.end()<=time;});
    const auto last=std::lower_bound(first,states.end(),window.end_ns,[](const facts::State& state,I time){return state.start()<time;});
    const auto count=std::size_t(last-first);Array rows;I known=0;
    for(std::size_t n=0;n<std::min<std::size_t>(180,count);++n) {
        check_cancel(control);const auto index=count<=180?n:n*(count-1)/179;const auto& state=first[index];
        if(state.kind<1||state.kind>5)continue;
        const I a=std::max(window.start_ns,state.start()),b=std::min(window.end_ns,state.end());if(b<=a)continue;known+=b-a;
        static constexpr const char* labels[]={"unknown","running","runnable","sleep","d","io"};
        rows.emplace_back(Object{{"id","state:"+std::to_string(tid)+":"+std::to_string(std::size_t(first-states.begin())+index)},
            {"state",labels[state.kind]},{"start_ns",a},{"end_ns",b},{"source_state_index",I(std::size_t(first-states.begin())+index)}});
    }
    tracks.emplace_back(Object{{"thread_id",tid},{"thread_role",role},{"states",std::move(rows)},
        {"calls_truncated",truncated},{"ancestor_gap",ancestor_gap},{"states_truncated",count>180},
        {"coverage",Object{{"complete",known==window.end_ns-window.start_ns&&count<=180}}}});
    participants.emplace_back(std::move(local),std::move(evidence));
}
// Duration-selected RS callbacks can have an observed render cycle without a
// transaction match. Publish only that cycle, outside the investigation plan.
void append_rs_cycle_preview(const SourceEntry& source,const ScopeDescriptor& scope,ScopeQueryPort& query,
        Array& tracks,std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>>& participants,
        const ControlView& control) {
    const auto& direct=member(scope.observation,"scope");
    const auto& meta=direct.null()?member(member(scope.observation,"metric"),"scope"):direct;
    const auto& cycle=member(meta,"rs_attribution_cycle");
    if(cycle.null())return;
    const I tid=cycle.at("thread_id").integer();
    if(std::any_of(participants.begin(),participants.end(),[&](const auto& p){return p.first.tid==tid;}))return;
    ScopeDescriptor window;
    window.ordinal=scope.ordinal;window.source_index=scope.source_index;
    window.start_ns=std::max(scope.start_ns,cycle.at("start_ns").integer());
    window.end_ns=std::min(scope.end_ns,cycle.at("end_ns").integer());
    if(window.start_ns<window.end_ns)if(auto* native=dynamic_cast<UnitQueryPort*>(&query))
        append_content_preview_participant(source,window,tid,"rs_render",{},*native,tracks,participants,control);
}
void project_saved_content(Value& finding,const Value& observation,const SourceEntry& source,
        const ControlView& control) {
    for(const char* key:{"content_path_validation","content_paths","presentation_validation","content_submission_summaries"}) {
        if(member(observation,key).null())continue;
        finding[key]=member(observation,key);
        if(source.store&&std::string_view(key)!="presentation_validation")
            rebind_content_references(finding[key],*source.store,
                value_text(source.descriptor.at("source_id")),control);
    }
}
Value append_saved_content_preview_participants(const SourceEntry& source,const ScopeDescriptor& scope,
        ScopeQueryPort& query,Array& tracks,
        std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>>& preview_participants,
        WindowPreviewSeeds& content_seeds,const ControlView& control) {
    Value content_preview_audit;const auto* store=source.store;
    auto content_paths=member(member(scope.observation,"content_path_validation"),"paths");
    if(store&&!content_paths.null())rebind_content_references(content_paths,*store,
        value_text(source.descriptor.at("source_id")),control);
        if(!value_array(content_paths).empty())if(auto* native=dynamic_cast<UnitQueryPort*>(&query)) {
            for(const auto& part:preview_participants)content_seeds.roles_by_thread[part.first.tid]=part.first.tid==scope.tid?"main":"render";
            content_preview_audit=collect_content_preview_seeds(*store,content_paths,
                value_text(source.descriptor.at("source_id")),scope.start_ns,scope.end_ns,80,content_seeds,control);
            for(const auto& role:content_seeds.roles_by_thread) {
                if(std::any_of(preview_participants.begin(),preview_participants.end(),[&](const auto& part){return part.first.tid==role.first;}))continue;
                const auto found=content_seeds.calls_by_thread.find(role.first);
                if(found!=content_seeds.calls_by_thread.end())append_content_preview_participant(source,scope,role.first,role.second,
                    found->second,*native,tracks,preview_participants,control);
            }
        }
    return content_preview_audit;
}

void qualify_preview_source(Value& preview,const std::string& source) {
    preview["source_id"]=source;
    for(auto& track:preview["tracks"].items()) {
        track["source_id"]=source;
        for(auto& event:track["events"].items()){event["source_id"]=source;event["thread_id"]=track.at("thread_id");}
    }
    for(const char* field:{"relations","selection_events"})
        if(auto* value=std::get_if<Array>(&preview[field].data))for(auto& row:*value)row["source_id"]=source;
}

// Preview admission consumes final published verdicts, never validation
// candidates or every contributor encountered by the dependency investigation.
// It only selects recorded edges; it does not query or re-evaluate a root.
using PreviewCauseBinding=std::tuple<std::string,I,std::string,std::string,I>;
PreviewCauseBinding preview_cause_binding(const Value& identity,I tid,const Value& cause) {
    return {identity.json(),tid,value_text(member(cause,"mechanism")),member(cause,"signature_key").json(),
        value_int(member(member(cause,"sleep_detail"),"blocker_thread_id"),-1)};
}
void bind_preview_root(Value& edge,const std::string& id) {
    if(id.empty())return;
    auto& ids=edge["root_decision_ids"];if(ids.null())ids=Array{};
    if(std::none_of(ids.items().begin(),ids.items().end(),[&](const Value& saved){return value_text(saved)==id;}))ids.push(id);
}
Value conclusion_preview_graph(const Value& finding,I root_tid,const ControlView& control,
        const std::set<PreviewCauseBinding>* component_bindings=nullptr) {
    Array selected;std::set<std::tuple<I,I,I,I>> seen_edges;
    std::map<std::tuple<I,I,I,I>,std::size_t> selected_edges;
    bool truncated=false;std::set<std::tuple<const Value*,I,I>> missing_paths;
    struct Selection {const Value *conclusion,*investigation;I tid;I blocker=-1,start=-1,end=-1;std::string root_id;};
    std::vector<Selection> work;

    const auto publish=[&](const Value& owner,I fallback,bool component=false) {
        const I tid=value_int(member(owner,"thread_id"),fallback);
        const auto& direct_record=member(owner,"sleep_investigation");
        const auto& record=direct_record.null()?member(member(owner,"result"),"sleep_investigation"):direct_record;
        const auto admitted=[&](const Value& cause) {
            return !component||(component_bindings&&component_bindings->count(
                preview_cause_binding(member(owner,"scope_identity"),tid,cause)));
        };
        const auto& primary=member(owner,"primary_conclusion");
        if(!primary.null()&&value_int(member(primary,"thread_id"),tid)==tid&&admitted(primary))
            work.push_back({&primary,&record,tid,-1,-1,-1,value_text(member(primary,"id"))});
        for(const auto& row:value_array(member(owner,"hypotheses")))
            if(value_int(member(row,"thread_id"),tid)==tid&&value_text(member(row,"status"))=="supported"&&
                    !value_bool(member(row,"excluded_by_constraint"))&&admitted(row))work.push_back({&row,&record,tid,-1,-1,-1,value_text(member(row,"id"))});
        // Startup's saved supplementary chain is already published evidence.
        // Reuse the same original wake-path selector as frame conclusions;
        // do not expand the preview to every investigated candidate blocker.
        for(const auto* field:{"native_frame_explanations","native_frame_explanation_evidence"})
            for(const auto& explanation:value_array(member(owner,field)))
                if(value_text(member(finding,"analysis_purpose"))=="startup"||
                        value_text(member(explanation,"root_cause_id")).rfind("sparse_blocker_running_",0)==0)
                    for(const auto& chain:value_array(member(explanation,"blocking_chain"))) {
                        const auto& root=member(chain,"root_cause");
                        const I blocker=value_int(member(chain,"thread_id"),-1);
                        const I start=value_int(member(chain,"wait_start_ns"),-1),end=value_int(member(chain,"wait_end_ns"),-1);
                        if(blocker>0&&blocker!=tid&&start>=0&&end>start&&
                                value_text(member(chain,"relation"))=="scoped_wakeup_dependency_contribution")
                            work.push_back({&root,&record,tid,blocker,start,end,value_text(member(root,"id"))});
                    }
    };
    publish(finding,root_tid);
    // Only exact cause bindings admitted into the outer final decision set
    // authorize component paths; merely saving context does not publish it.
    for(const auto* field:{"frame_components","aosp_frame_context_components"})
        for(const auto& component:value_array(member(finding,field)))
            publish(member(component,"finding"),value_int(member(component,"thread_id"),root_tid),true);
    std::set<std::tuple<const Value*,const Value*,I,I,I,I,std::string>> visited;
    for(std::size_t cursor=0;cursor<work.size();++cursor) {
        check_cancel(control);const auto item=work[cursor];
        if(!visited.emplace(item.conclusion,item.investigation,item.tid,item.blocker,item.start,item.end,item.root_id).second)continue;
        const auto mechanism=value_text(member(*item.conclusion,"mechanism"));
        if(item.blocker<0&&mechanism!="sleep_dependency"&&mechanism!="synchronous_wait")continue;
        const auto& detail=member(*item.conclusion,"sleep_detail");
        const I blocker=item.blocker>0?item.blocker:value_int(member(detail,"blocker_thread_id"),-1);
        if(item.tid<=0||blocker<=0||blocker==item.tid)continue;
        const Value* contribution=&member(*item.investigation,"top_blocker");
        if(value_int(member(*contribution,"thread_id"),-1)!=blocker) {
            contribution=nullptr;
            // Identity lookup for the output's already selected blocker only.
            for(const auto& row:value_array(member(*item.investigation,"blocker_ranking")))
                if(value_int(member(row,"thread_id"),-1)==blocker){contribution=&row;break;}
        }
        if(!contribution){missing_paths.emplace(item.investigation,item.tid,blocker);continue;}
        bool found_path=false;
        const auto& spans=value_array(member(*contribution,"segment_contributions"));
        for(const auto& segment:value_array(member(*item.investigation,"segments"))) {
            check_cancel(control);
            const I start=value_int(member(segment,"start_ns"),-1),end=value_int(member(segment,"end_ns"),-1);
            if(item.start>=0&&(start>=item.end||end<=item.start))continue;
            if(!std::any_of(spans.begin(),spans.end(),[&](const Value& span){
                return value_int(member(span,"start_ns"),-2)==start&&value_int(member(span,"end_ns"),-2)==end&&
                    value_int(member(span,"contribution_ns"),0)>0;
            }))continue;
            const auto& edges=value_array(member(member(segment,"wakeup_source_graph"),"edges"));
            std::map<I,std::vector<std::size_t>> forward,backward;
            for(std::size_t index=0;index<edges.size();++index) {
                if((index&255u)==0u)check_cancel(control);
                const I a=value_int(member(edges[index],"wakee_tid"),-1),b=value_int(member(edges[index],"waker_tid"),-1);
                const auto& lines=value_array(member(edges[index],"source_lines"));
                if(a<=0||b<=0||a==b||lines.size()!=2||value_int(lines[0],-1)<0||value_int(lines[1],-1)<0)continue;
                forward[a].push_back(index);backward[b].push_back(index);
            }
            // The saved graph's outward levels define the observed root path.
            // Keep all recorded shortest paths to the selected blocker, never
            // branches that merely share a root/waker or a nearby timestamp.
            std::map<I,std::size_t> distance{{item.tid,0}};std::vector<I> queue{item.tid};
            for(std::size_t q=0;q<queue.size();++q) {
                check_cancel(control);const auto found=forward.find(queue[q]);if(found==forward.end())continue;
                for(const auto index:found->second) {
                    const I next=value_int(member(edges[index],"waker_tid"),-1);
                    if(distance.emplace(next,distance.at(queue[q])+1).second)queue.push_back(next);
                }
            }
            if(!distance.count(blocker))continue;
            found_path=true;
            std::set<I> toward{blocker};queue={blocker};std::set<std::size_t> path;
            for(std::size_t q=0;q<queue.size();++q) {
                check_cancel(control);const auto found=backward.find(queue[q]);if(found==backward.end())continue;
                for(const auto index:found->second) {
                    const I previous=value_int(member(edges[index],"wakee_tid"),-1);
                    const auto d=distance.find(previous);
                    if(d==distance.end()||d->second+1!=distance.at(queue[q]))continue;
                    path.insert(index);if(toward.insert(previous).second)queue.push_back(previous);
                }
            }
            for(const auto index:path) {
                const auto& edge=edges[index];const auto& lines=value_array(member(edge,"source_lines"));
                const auto key=std::make_tuple(value_int(member(edge,"wakee_tid"),-1),value_int(member(edge,"waker_tid"),-1),
                    value_int(lines[0],-1),value_int(lines[1],-1));
                if(!seen_edges.insert(key).second) {
                    const auto saved=selected_edges.find(key);
                    if(saved!=selected_edges.end())bind_preview_root(selected[saved->second],item.root_id);
                    continue;
                }
                if(selected.size()>=64){truncated=true;continue;}
                auto saved=edge;bind_preview_root(saved,item.root_id);selected_edges.emplace(key,selected.size());selected.push_back(std::move(saved));
            }
        }
        if(!found_path)missing_paths.emplace(item.investigation,item.tid,blocker);
        const auto& child=member(*contribution,"result");
        const auto& next=member(detail,"root_cause");
        if(!next.null())work.push_back({&next,&member(child,"sleep_investigation"),blocker,-1,-1,-1,item.root_id});
    }
    const I excluded=I(seen_edges.size()-selected.size());
    return Object{{"edges",std::move(selected)},{"truncated",truncated},{"excluded_relation_count",excluded},{"unavailable_path_count",I(missing_paths.size())},
        {"selection_basis","published_conclusion_blocker_paths"}};
}

// Extract bounded facts with intact source IDs and nesting. Python owns the
// report's relative time units, labels and track/event display envelope.
Value frame_preview(const facts::Store& store,const ScopeDescriptor& scope,const Array& native_tracks,
        const std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>>& participants,
        const Value& dependency_graph,const ControlView& control,
        std::size_t visible_thread_limit=std::numeric_limits<std::size_t>::max(),
        const WindowPreviewSeeds* content_seeds=nullptr,const std::string& source_id={},
        const Value* conclusions=nullptr,const std::map<I,std::set<I>>* evidence_calls=nullptr,
        const Value* ledger=nullptr) {
    Array tracks,relations,content_marks;I observed=0,emitted=0,relation_count=0,unavailable_relations=0;
    tracks.reserve(participants.size()*2);
    bool truncated=false,coverage_complete=true;std::set<I> visible,base_threads;
    std::set<std::string> seen_relations;
    for(const auto& part:participants){visible.insert(part.first.tid);base_threads.insert(part.first.tid);}
    const auto append_wake=[&](I tid,const facts::Wake& wake)->Value* {
        if(wake.stamp<scope.start_ns||wake.stamp>=scope.end_ns)return nullptr;
        const auto id="sched_wakeup:"+std::to_string(wake.waker())+":"+std::to_string(tid)+":"+
            std::to_string(wake.stamp)+":"+std::to_string(wake.line());
        if(!seen_relations.insert(id).second) {
            for(auto& saved:relations)if(value_text(member(saved,"id"))==id)return &saved;
            return nullptr;
        }
        ++relation_count;if(relations.size()>=64)return nullptr;
        const std::size_t needed=std::size_t(!visible.count(tid))+
            std::size_t(wake.waker()!=tid&&!visible.count(wake.waker()));
        if(visible.size()>visible_thread_limit||needed>visible_thread_limit-visible.size()) {
            truncated=true;++unavailable_relations;return nullptr;
        }
        visible.insert(tid);visible.insert(wake.waker());
        relations.emplace_back(Object{{"id",id},{"evidence_id",id},{"kind","wakeup"},
            {"source_thread",std::to_string(wake.waker())},{"target_thread",std::to_string(tid)},
            {"source_ns",wake.stamp},{"target_ns",wake.stamp},{"wait_start_ns",wake.wait_start},
            {"wait_state",wake.state==3?"sleep":wake.state==4?"d":wake.state==5?"io":"unknown"},
            {"source_lines",Array{Value(wake.wait_line()),Value(wake.line())}},
            {"source_anchor_status","unavailable"},{"target_anchor_status","unavailable"}});
        return &relations.back();
    };
    // These are already-proven scoped edges, not a new wake-chain search.
    // Graph ends may be clipped: resolve the actual recorded wake before
    // presenting an instant. A clipped wait end is never a synthetic wake.
    std::vector<const Value*> proof_edges;
    // A ledger TOP can have a different blocker from the original conclusion.
    // Resolve its recorded hops through the same bounded Store lookup below.
    Array ledger_edges;
    if(ledger) {
        // Admit routes round-robin across eligible contributors. Sorting all
        // hops by depth can spend the 64 slots on repeated intermediate wakes.
        std::vector<const Array*> paths;
        std::size_t rounds=0;
        for(const auto* group:{"sleep","d","lock"})
            for(const auto& peer:value_array(member(member(*ledger,"entry_blockers"),group))) {
                const auto& routes=value_array(member(peer,"wake_paths"));
                if(routes.empty())continue;
                paths.push_back(&routes);
                rounds=std::max(rounds,routes.size());
            }
        std::set<std::tuple<I,I,I,I>> seen;
        for(std::size_t n=0;n<rounds;++n)for(const auto* routes:paths) {
            if(n>=routes->size())continue;
            check_cancel(control);
            const auto& route=(*routes)[n].items();
            for(std::size_t i=2;i<route.size();++i) {
                const auto& ref=route[i].items();
                if(!seen.emplace(ref[0].integer(),ref[1].integer(),ref[2].integer(),ref[3].integer()).second)continue;
                ledger_edges.emplace_back(Object{{"wakee_tid",ref[0]},{"waker_tid",ref[1]},
                    {"source_lines",Array{ref[2],ref[3]}}});
            }
        }
        for(const auto& edge:ledger_edges)proof_edges.push_back(&edge);
    }
    for(const auto& edge:value_array(member(dependency_graph,"edges"))) {
        check_cancel(control);proof_edges.push_back(&edge);
    }
    const auto display_depth=[](const Value& edge) {
        const I depth=value_int(member(edge,"depth"),-1);
        return depth>=0?depth:std::numeric_limits<I>::max();
    };
    std::stable_sort(proof_edges.begin()+ledger_edges.size(),proof_edges.end(),[&](const Value* a,const Value* b){
        return display_depth(*a)<display_depth(*b);
    });
    check_cancel(control);
    for(const auto* candidate:proof_edges) {
        const auto& edge=*candidate;
        check_cancel(control);
        const I tid=value_int(edge.at("wakee_tid"),-1),waker=value_int(edge.at("waker_tid"),-1);
        const auto& lines=value_array(edge.at("source_lines"));
        if(tid<0||waker<0||lines.size()!=2){++unavailable_relations;continue;}
        const auto& wakes=store.wake_rows(tid);bool matched=false;
        auto it=std::lower_bound(wakes.begin(),wakes.end(),scope.start_ns,
            [](const facts::Wake& wake,I stamp){return wake.stamp<stamp;});
        for(;it!=wakes.end()&&it->stamp<scope.end_ns;++it) {
            if(it->waker()==waker&&it->line()==value_int(lines[1],-1)&&
                    it->wait_line()==value_int(lines[0],-1)) {
                if(auto* saved=append_wake(tid,*it))for(const auto& id:value_array(member(edge,"root_decision_ids"))) {
                    auto& ids=(*saved)["root_decision_ids"];if(ids.null())ids=Array{};
                    if(std::none_of(ids.items().begin(),ids.items().end(),[&](const Value& old){return value_text(old)==value_text(id);}))ids.push(id);
                }
                matched=true;break;
            }
        }
        if(!matched)++unavailable_relations;
    }
    // Coincident main/RT wakes remain in the immutable Store. A conclusion
    // preview carries only relations selected by the scoped investigation.
    const auto state_track=[&](const Value& raw,I tid,I observed_count) {
        const auto key=std::to_string(tid);const auto* recorded_name=store.thread_name(tid);
        const auto& all_states=value_array(raw.at("states"));std::set<std::size_t> selected;
        const auto position=[&](I stamp,const std::string& label,bool blocked)->std::size_t {
            if(blocked&&label!="sleep"&&label!="d"&&label!="io")return all_states.size();
            auto it=std::lower_bound(all_states.begin(),all_states.end(),stamp,
                [](const Value& state,I t){return value_int(state.at("end_ns"),0)<t;});
            for(;it!=all_states.end()&&value_int(it->at("start_ns"),stamp)<=stamp;++it) {
                const I start=value_int(it->at("start_ns"),stamp),end=value_int(it->at("end_ns"),stamp);
                // A recorded waker may begin Running at this exact stamp.
                // The wakee still anchors to a nonempty wait ending here.
                if((blocked?start<stamp:start<=stamp)&&end>=stamp&&
                        value_text(it->at("state"))==label&&(!blocked||end==stamp))
                    return std::size_t(it-all_states.begin());
            }
            return all_states.size();
        };
        const auto event_id=[&](std::size_t index) {
            const auto saved=value_text(all_states[index].at("id"));
            return saved.empty()?"state:"+key+":"+std::to_string(index):saved;
        };
        // At most 64 selected relations, hence at most 128 anchor positions.
        // Pin them before filling the existing 180-state display allowance.
        for(auto& relation:relations) {
            const bool target=value_text(relation.at("target_thread"))==key;
            const bool source=value_text(relation.at("source_thread"))==key;
            if(!target&&!source)continue;
            if(target) {
                const auto index=position(value_int(relation.at("target_ns"),0),value_text(relation.at("wait_state")),true);
                if(index<all_states.size()) {
                    selected.insert(index);relation["target_event_id"]=event_id(index);
                    relation["target_anchor_status"]="observed";
                }
            }
            if(source) {
                const auto index=position(value_int(relation.at("source_ns"),0),"running",false);
                if(index<all_states.size()) {
                    selected.insert(index);relation["source_event_id"]=event_id(index);
                    relation["source_anchor_status"]="observed";
                }
            }
        }
        // A supported IO verdict must retain its original IO intervals before
        // sampling ordinary context. Otherwise a long wait can disappear from
        // the thumbnail while its full measured contribution remains visible.
        bool pin_io=false;
        if(conclusions)for(const auto& cause:value_array(member(*conclusions,"hypotheses")))
            pin_io|=value_text(member(cause,"mechanism"))=="io_blocking"&&
                value_text(member(cause,"status"))=="supported"&&
                value_int(member(cause,"thread_id"),scope.tid)==tid;
        std::size_t io_pinned=0;
        if(pin_io)for(std::size_t index=0;index<all_states.size();++index) {
            if((index&4095u)==0u)check_cancel(control);
            if(value_text(member(all_states[index],"state"))!="io")continue;
            if(selected.size()<1024){if(selected.insert(index).second)++io_pinned;}else truncated=true;
        }
        for(std::size_t index=0;index<all_states.size();++index)
            if(value_text(all_states[index].at("state"))=="unknown")selected.insert(index);
        const auto count=std::min<std::size_t>(std::max<std::size_t>(selected.size(),std::min<std::size_t>(1024,180+io_pinned)),all_states.size());
        if(count==all_states.size()) {
            for(std::size_t index=0;index<count;++index)selected.insert(index);
        } else if(selected.size()<count) {
            std::vector<std::size_t> ranked_states(all_states.size());
            std::iota(ranked_states.begin(),ranked_states.end(),std::size_t(0));
            std::stable_sort(ranked_states.begin(),ranked_states.end(),[&](auto a,auto b){
                const auto duration=[&](auto i){return value_int(all_states[i].at("end_ns"),0)-value_int(all_states[i].at("start_ns"),0);};
                return duration(a)>duration(b);
            });
            for(const auto index:ranked_states) {
                if(selected.size()==count)break;
                selected.insert(index);
            }
        }
        Array states;states.reserve(selected.size());
        const auto& priority_points=store.point_rows("priorities",tid);
        const auto& saved_states=store.state_rows(tid);
        const bool sql_source=store.metadata.at("source_ref_kind").text()=="sqlite_row_id";
        for(const auto index:selected) {
            const auto& state=all_states[index];
            const I start=value_int(state.at("start_ns"),scope.start_ns),end=value_int(state.at("end_ns"),scope.end_ns);
            Value projected=Object{{"id",event_id(index)},{"name",state.at("state")},
                {"start_ns",start},{"end_ns",end},{"duration_ns",end-start},{"depth",0},
                {"parent_event_id",Value()},{"clipped",false},{"open_end",false}};
            if(value_text(state.at("state"))=="running") {
                // Display only: reuse source/thread-owned priority observations.
                // Keep states intact, including unknown prefixes and PI changes.
                const auto& points=priority_points;
                const auto original=std::lower_bound(saved_states.begin(),saved_states.end(),start,
                    [](const auto& row,I stamp){return row.end()<=stamp;});
                const I run_start=original!=saved_states.end()&&original->kind==1&&original->start()<=start?
                    original->start():start;
                auto next=std::upper_bound(points.begin(),points.end(),start,
                    [](I stamp,const auto& point){return stamp<point.stamp;});
                const facts::Point* current=nullptr;
                if(next!=points.begin()&&(next-1)->stamp>=run_start) {
                    const I stamp=(next-1)->stamp;
                    for(auto p=next;p!=points.begin()&&(p-1)->stamp==stamp;) {
                        --p;
                        check_cancel(control);
                        if(!current||p->line()>current->line())current=&*p;
                    }
                }
                Array segments;I left=start;std::size_t polls=0;
                while(left<end) {
                    check_cancel(control);
                    const I right=next==points.end()?end:std::min(end,next->stamp);
                    if(right>left)segments.emplace_back(Object{{"start_ns",left},{"end_ns",right},
                        {"priority",current?Value(current->a()):Value()},
                        {"observed_ns",current?Value(current->stamp):Value()},
                        {"source_ref",current?Value(current->line()):Value()},
                        {"source",current?Value(sql_source?"sched_slice":current->kind==0?
                            "sched_switch":"sched_pi_setprio"):Value()}});
                    left=right;
                    if(left>=end)break; // Half-open: exclude switch-out observations.
                    const I stamp=next->stamp;
                    current=&*next;
                    do {
                        if((polls++&4095u)==0u)check_cancel(control);
                        if(next->line()>current->line())current=&*next;
                        ++next;
                    } while(next!=points.end()&&next->stamp==stamp);
                }
                projected["priority_segments"]=std::move(segments);
            }
            if(visible_thread_limit!=std::numeric_limits<std::size_t>::max()||value_int(member(state,"source_state_index"),-1)>=0) {
                const I position=value_int(state.at("source_state_index"),-1);
                const auto& saved=store.state_rows(tid);
                if(position>=0&&std::size_t(position)<saved.size()) {
                    const auto& original=saved[std::size_t(position)];
                    projected["refkind"]="state_index";projected["source_state_index"]=position;
                    projected["source_lines"]=Array{Value(original.line()),Value(original.end_line())};
                    projected["original_start_ns"]=original.start();projected["original_end_ns"]=original.end();
                    projected["closed"]=original.end_line()>0;projected["open_end"]=original.end_line()<=0;
                    projected["clipped"]=original.start()<scope.start_ns||original.end()>scope.end_ns;
                }
            }
            states.push_back(std::move(projected));
        }
        observed+=observed_count;emitted+=I(states.size());truncated|=observed_count>I(states.size());
        coverage_complete&=observed_scheduler_scope(raw.at("coverage"));
        if(!states.empty()) {
            Array omitted;I omitted_ns=0;
            for(std::size_t i=0;i<all_states.size();++i)if(!selected.count(i)) {
                const auto& row=all_states[i];const I a=value_int(row.at("start_ns"),0),b=value_int(row.at("end_ns"),0);
                omitted_ns+=b-a;
                if(!omitted.empty()&&value_int(omitted.back().at("end_ns"),0)==a)omitted.back()["end_ns"]=b;
                else omitted.emplace_back(Object{{"start_ns",a},{"end_ns",b}});
            }
            Value track=Value::object();
            for(const auto& field:std::get<Object>(raw.data))
                if(field.first!="states"&&field.first!="functions"&&field.first!="_calls")track[field.first]=field.second;
            track["omitted_state_ranges"]=std::move(omitted);
            track["omitted_state_count"]=I(all_states.size()-selected.size());track["omitted_state_ns"]=omitted_ns;
            track["state_selection"]="duration_descending_with_evidence_anchors/1";
            track["thread_key"]=key;track["thread_name"]=recorded_name?*recorded_name:key;
            track["kind"]="state";track["events"]=std::move(states);tracks.push_back(std::move(track));
        }
    };
    // The grouped function total has no single call stack. Only follow
    // member-local call indices on threads admitted by the existing graph.
    std::map<I,std::vector<const Value*>> worker_calls;
    if(ledger)for(const char* group:{"sleep","d"}) {
        const auto collect=[&](const Value& worker) {
            const I tid=worker.at("thread_id").integer();
            if(!visible.count(tid)||base_threads.count(tid))return;
            for(const auto& fn:value_array(member(worker,"functions")))worker_calls[tid].push_back(&fn);
        };
        for(const auto& row:value_array(member(member(*ledger,"wait_rows"),group))) {
            if(row.at("part").text()!="blocker_load")continue;
            const auto& members=value_array(member(row,"members"));
            if(members.empty())collect(row);
            else for(const auto& worker:members)collect(worker);
        }
    }
    const auto slice_track=[&](I tid,const Value& raw,const ScopeEvidence* evidence) {
        const auto key=std::to_string(tid);
        const auto* recorded_name=store.thread_name(tid);
        const auto name=recorded_name?*recorded_name:key;
        const bool bounded_preview=content_seeds||value_text(raw.at("thread_role"))=="rs_render";
        if(bounded_preview)truncated|=value_bool(member(raw,"calls_truncated"))||value_bool(member(raw,"states_truncated"))||value_bool(member(raw,"ancestor_gap"));
        const auto& functions=store.function_rows(tid);
        std::set<I> candidates;
        const auto include_call=[&](I call) {
            if(call<0||std::size_t(call)>=functions.size())return;
            const auto& fn=functions[std::size_t(call)];
            if(fn.start()<scope.end_ns&&fn.end()>scope.start_ns&&
                    !perfsage::non_stack_marker(fn.name(),fn.asynchronous))candidates.insert(call);
        };
        if(!raw.at("_calls").null()) {
            for(const auto& id:raw.at("_calls").items())include_call(id.integer());
        } else if(evidence&&evidence->source_calls.data&&evidence->source_calls.size%2==0) {
            for(std::size_t index=1;index<evidence->source_calls.size;index+=2)
                include_call(evidence->source_calls.data[index]);
        }
        std::set<I> pinned;bool pinned_gap=false;
        if(evidence_calls) {
            const auto found=evidence_calls->find(tid);
            if(found!=evidence_calls->end())for(const I index:found->second)
                if(index>=0&&std::size_t(index)<functions.size()) {
                    const auto& fn=functions[std::size_t(index)];
                    if(fn.start()<scope.end_ns&&fn.end()>scope.start_ns) {candidates.insert(index);pinned.insert(index);}
                }
        }
        if(content_seeds) {
            const auto found=content_seeds->calls_by_thread.find(tid);
            if(found!=content_seeds->calls_by_thread.end())for(const I seed:found->second) {
                I index=seed;std::set<I> seen;
                while(index>=0&&std::size_t(index)<functions.size()&&seen.insert(index).second) {
                    const auto& fn=functions[std::size_t(index)];
                    if(fn.start()<scope.end_ns&&fn.end()>scope.start_ns&&!perfsage::non_stack_marker(fn.name(),fn.asynchronous)) {
                        candidates.insert(index);pinned.insert(index);
                    }
                    index=fn.parent;if(seen.size()>=128&&index>=0){pinned_gap=true;break;}
                }
            }
        }
        const bool complete_render=value_text(raw.at("thread_role"))=="render";
        // The bounded RS context may already have dropped a contributing call.
        // Reuse the ledger's own Store positions and retain the same stack budget.
        std::set<I> representatives,contributors;
        const auto include_contributor=[&](const Value& fn) {
            check_cancel(control);
            I longest=0,representative=-1;
            const auto& calls=fn.at("execution_call_indices").items();
            const auto& ranges=fn.at("execution_windows_us").items();
            for(std::size_t j=0;j<calls.size();++j) {
                const I id=calls[j].integer();
                const auto& span=ranges[j].items();
                const I duration=span[1].integer()-span[0].integer();
                if(duration>longest){longest=duration;representative=id;}
                if(!contributors.insert(id).second||candidates.count(id))continue;
                for(I i=id;i>=0&&!candidates.count(i);i=functions[std::size_t(i)].parent) {
                    include_call(i);
                    if(!candidates.count(i))break;
                }
            }
            if(representative>=0&&fn.at("load_us").integer()>=ledger->at("impact_threshold_us").integer())
                representatives.insert(representative);
        };
        if(ledger&&!complete_render) {
            if(const auto found=worker_calls.find(tid);found!=worker_calls.end()) {
                // A peer can fall below the individual threshold while its
                // group still qualifies in the single or paired panel.
                for(const auto* fn:found->second)include_contributor(*fn);
            } else for(const auto& fn:value_array(member(*ledger,"functions"))) {
                if(fn.at("thread_id").integer()!=tid||value_bool(member(fn,"frame_entry"))||
                   fn.at("load_us").integer()<ledger->at("impact_threshold_us").integer())continue;
                include_contributor(fn);
            }
        }
        observed+=I(candidates.size());
        const bool limit=!complete_render&&candidates.size()>80;
        std::set<I> limited;
        if(limit) {
            std::vector<I> ranked(candidates.begin(),candidates.end());
            std::stable_sort(ranked.begin(),ranked.end(),[&](I a,I b){
                if(pinned.count(a)!=pinned.count(b))return bool(pinned.count(a));
                if(representatives.count(a)!=representatives.count(b))return bool(representatives.count(a));
                if(contributors.count(a)!=contributors.count(b))return bool(contributors.count(a));
                const auto& x=functions[std::size_t(a)];const auto& y=functions[std::size_t(b)];
                const auto dx=std::min(scope.end_ns,x.end())-std::max(scope.start_ns,x.start());
                const auto dy=std::min(scope.end_ns,y.end())-std::max(scope.start_ns,y.start());
                return dx!=dy?dx>dy:x.start()<y.start();
            });
            // Keep the whole ancestor chain or none of it, including when
            // a recorded conclusion already pinned one of its members.
            if(evidence_calls)for(const I index:pinned)if(limited.size()<80)limited.insert(index);
            for(const auto index:ranked) {
                if(limited.size()==80)break;
                std::set<I> chain;I current=index;
                std::size_t size=limited.size();
                while(current>=0&&std::size_t(current)<functions.size()&&candidates.count(current)&&chain.insert(current).second) {
                    if(!limited.count(current)&&++size>80)break;
                    current=functions[std::size_t(current)].parent;
                }
                if(size<=80)limited.insert(chain.begin(),chain.end());
            }
        }
        const auto& selected=limit?limited:candidates;
        const bool sql=value_text(store.metadata.at("source_ref_kind"))=="sqlite_row_id";
        const auto event_id=[&](I index) {
            const auto identity=sql?functions[std::size_t(index)].line:index;
            return std::string("function:")+(tid==scope.tid?"":key+":")+std::to_string(identity);
        };
        Array slices;slices.reserve(selected.size());
        for(const auto index:selected) {
            const auto& fn=functions[std::size_t(index)];I depth=0,parent=fn.parent;std::set<I> seen;
            while(selected.count(parent)&&seen.insert(parent).second) {++depth;parent=functions[std::size_t(parent)].parent;}
            const auto id=event_id(index);
            slices.emplace_back(Object{{"id",id},{"name",fn.name()},
                {"refkind",sql?"sqlite_row_id":"thread_function_index"},{"source_call_index",index},
                {"start_ns",std::max(scope.start_ns,fn.start())},{"end_ns",std::min(scope.end_ns,fn.end())},
                {"duration_ns",fn.closed?Value(fn.end()-fn.start()):Value()},
                {"depth",complete_render?depth:std::min<I>(12,depth)},{"open_end",!fn.closed},
                {"clipped",fn.start()<scope.start_ns||fn.end()>scope.end_ns},
                {"parent_event_id",selected.count(fn.parent)?Value(event_id(fn.parent)):Value()}});
            auto& event=slices.back();
            // The index addresses this Store only. Keep the original record
            // coordinates on emitted calls, including clipped ancestors.
            event["source_line"]=fn.line;
            if(sql)event["source_row_id"]=fn.line;
            else if(fn.closed)event["source_end_line"]=fn.end_line;
            if(content_seeds||evidence_calls||fn.start()<scope.start_ns||fn.end()>scope.end_ns) {
                event["original_start_ns"]=fn.start();event["original_end_ns"]=fn.end();
            }
            if(content_seeds||evidence_calls) {
                if(!sql)event["source_row_id"]=Value();
                event["closed"]=fn.closed;
                event["original_parent_call_index"]=fn.parent>=0?Value(fn.parent):Value();
                if(content_seeds&&pinned.count(index))content_marks.emplace_back(Object{{"id",id},{"thread_id",tid},
                    {"refkind",event.at("refkind")},{"purpose","content_submission_observation"}});
            }
        }
        truncated|=candidates.size()>selected.size();emitted+=I(slices.size());
        if(!slices.empty()) {
            std::stable_sort(slices.begin(),slices.end(),[](const Value& a,const Value& b){
                return value_int(a.at("start_ns"),0)<value_int(b.at("start_ns"),0);
            });
            Value track=Object{{"thread_key",key},{"thread_name",name},{"kind","slice"},
                {"thread_id",tid},{"thread_role",raw.at("thread_role")}};
            track["events"]=std::move(slices);
            if(bounded_preview) {
                track["call_budget"]=value_text(raw.at("thread_role"))=="render"?Value():Value(80);track["pinned_call_count"]=I(pinned.size());
                track["calls_truncated"]=candidates.size()>selected.size()||value_bool(member(raw,"calls_truncated"));
                track["ancestor_gap"]=pinned_gap||!std::includes(selected.begin(),selected.end(),pinned.begin(),pinned.end())||value_bool(member(raw,"ancestor_gap"));
                track["selection_policy"]="recorded_content_calls_and_ancestors_then_bounded_context";
            }
            tracks.push_back(std::move(track));
        }
    };
    for(std::size_t part=0;part<participants.size();++part) {
        check_cancel(control);
        const auto tid=participants[part].first.tid;
        const auto& raw=native_tracks[part];
        state_track(raw,tid,I(value_array(raw.at("states")).size()));
        slice_track(tid,raw,participants[part].second.get());
    }
    // Add only endpoints of the already-selected scoped relations. Read the
    // immutable scheduler index in this same display window, not the whole Trace.
    facts::reserve_value_append(tracks,visible.size()-base_threads.size()+worker_calls.size());
    for(const I tid:visible)if(!base_threads.count(tid)) {
        check_cancel(control);const auto& rows=store.state_rows(tid);
        const auto first=std::lower_bound(rows.begin(),rows.end(),scope.start_ns,
            [](const facts::State& state,I stamp){return state.end()<=stamp;});
        const auto last=std::lower_bound(first,rows.end(),scope.end_ns,
            [](const facts::State& state,I stamp){return state.start()<stamp;});
        std::set<std::size_t> pinned;
        for(const auto& relation:relations) {
            const auto key=std::to_string(tid);
            const bool target=value_text(relation.at("target_thread"))==key;
            const bool source=value_text(relation.at("source_thread"))==key;
            if(!target&&!source)continue;
            const I stamp=value_int(relation.at(target?"target_ns":"source_ns"),0);
            auto it=std::lower_bound(first,last,stamp,[](const facts::State& state,I t){return state.end()<t;});
            for(;it!=last&&it->start()<=stamp;++it) {
                static constexpr const char* labels[]={"unknown","running","runnable","sleep","d","io"};
                if(it->kind<1||it->kind>5)continue;
                const auto label=target?value_text(relation.at("wait_state")):"running";
                if((target?it->start()<stamp:it->start()<=stamp)&&it->end()>=stamp&&
                        label==labels[it->kind]&&(!target||it->end()==stamp))
                    {pinned.insert(std::size_t(it-rows.begin()));break;}
            }
        }
        I known=0,count=0;std::size_t poll=0;
        const auto visit=[&](const auto& emit) {
            I cursor=scope.start_ns;
            for(auto it=first;it!=last;++it) {
                if((poll++&4095u)==0u)check_cancel(control);
                if(it->kind<1||it->kind>5)continue;
                const I start=std::max(scope.start_ns,it->start()),end=std::min(scope.end_ns,it->end());
                if(start>=end)continue;
                if(cursor<start)emit(cursor,start,I(0),std::numeric_limits<std::size_t>::max());
                emit(start,end,I(it->kind),std::size_t(it-rows.begin()));cursor=std::max(cursor,end);
            }
            if(cursor<scope.end_ns)emit(cursor,scope.end_ns,I(0),std::numeric_limits<std::size_t>::max());
        };
        visit([&](I start,I end,I kind,std::size_t){++count;if(kind)known+=end-start;});
        std::set<I> sample;
        for(I i=0;i<std::min<I>(180,count);++i)sample.insert(count<=180?i:i*(count-1)/179);
        Array states;I ordinal=0;
        visit([&](I start,I end,I kind,std::size_t index) {
            const I position=ordinal++;
            if(!sample.count(position)&&!pinned.count(index))return;
            if(visible_thread_limit!=std::numeric_limits<std::size_t>::max()&&
                    index==std::numeric_limits<std::size_t>::max())return;
            static constexpr const char* labels[]={"unknown","running","runnable","sleep","d","io"};
            Value state=Object{{"id","state:"+std::to_string(tid)+":source:"+std::to_string(position)},
                {"state",labels[kind]},{"start_ns",start},{"end_ns",end}};
            if(visible_thread_limit!=std::numeric_limits<std::size_t>::max())state["source_state_index"]=I(index);
            states.push_back(std::move(state));
        });
        const I requested=scope.end_ns-scope.start_ns;
        Value raw=Object{{"thread_id",tid},{"thread_role","dependency"},
            {"coverage",Object{{"requested_ns",requested},{"known_ns",known},{"unknown_ns",requested-known},
                {"complete",known==requested}}}};
        raw["states"]=std::move(states);
        state_track(raw,tid,count);
        if(worker_calls.count(tid))slice_track(tid,raw,nullptr);
    }
    unavailable_relations+=value_int(member(dependency_graph,"excluded_relation_count"),0)+
        value_int(member(dependency_graph,"unavailable_path_count"),0);
    for(const auto& relation:relations)
        coverage_complete&=value_text(relation.at("target_anchor_status"))=="observed";
    coverage_complete&=unavailable_relations==0&&!value_bool(member(dependency_graph,"truncated"),false);
    Value result=Object{{"schema","native-frame-preview-facts/1"},
        {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"main_thread_key",std::to_string(scope.tid)},
        {"event_count",emitted},{"observed_event_count",observed},{"truncated",truncated},
        {"relations_truncated",relation_count>64||value_bool(member(dependency_graph,"truncated"))},
        {"coverage_complete",coverage_complete},{"unavailable_relation_count",unavailable_relations}};
    result["tracks"]=std::move(tracks);
    result["relations"]=std::move(relations);
    Array fixed_ids,causal_ids,relation_ids;std::set<I> fixed;
    for(std::size_t part=0;part<participants.size();++part)
        if(value_text(member(native_tracks[part],"thread_role"))!="dependency")fixed.insert(participants[part].first.tid);
    for(const I tid:fixed)fixed_ids.emplace_back(tid);
    for(const I tid:visible)if(!fixed.count(tid))causal_ids.emplace_back(tid);
    for(const auto& relation:value_array(result.at("relations")))relation_ids.push_back(member(relation,"id"));
    result["source_id"]=source_id;
    result["preview_selection"]=Object{{"schema","native-preview-selection/1"},{"authoritative",true},
        {"source_id",source_id},{"fixed_thread_ids",std::move(fixed_ids)},
        {"causal_thread_ids",std::move(causal_ids)},{"relation_ids",std::move(relation_ids)}};
    if(content_seeds)result["selection_events"]=std::move(content_marks);
    qualify_preview_source(result,source_id);
    return result;
}

void finish_frame_preview(Value& preview,bool complete,Value links) {
    preview["status"]=complete&&value_bool(preview.at("coverage_complete"))&&
        !value_bool(preview.at("truncated"))&&!value_bool(preview.at("relations_truncated"))?"complete":"partial";
    preview["frame_links"]=std::move(links);
}

// Only direct cards with a resident Store use this path. The exact ranges,
// call identities and admitted wake paths were frozen during investigation.
// This projection does not issue a query or rerun any dependency decisions.
void publish_card_preview(const SourceSet& sources,Value& finding,const ControlView& control) {
    if(member(finding,"_card_preview").null())return;
    auto saved=std::get<Object>(finding.data).extract("_card_preview");
    auto& input=saved.mapped();
    const auto source=sources.acquire(std::size_t(input.at("source_index").integer()));
    ScopeDescriptor window;
    window.tid=input.at("thread_id").integer();
    window.start_ns=input.at("start_ns").integer();window.end_ns=input.at("end_ns").integer();
    auto& tracks=input["tracks"].items();
    std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>> participants;
    participants.reserve(tracks.size());
    for(std::size_t i=0;i<tracks.size();++i) {
        check_cancel(control);
        auto& track=tracks[i];
        auto& fields=std::get<Object>(track.data);
        ScopeDescriptor local;local.tid=track.at("thread_id").integer();
        local.start_ns=fields.extract("_start").mapped().integer();
        local.end_ns=fields.extract("_end").mapped().integer();
        auto evidence=std::make_shared<ScopeEvidence>();
        if(track.at("states").null()) {
            evidence->metadata["ranges"]=track.at("scope_ranges");
            track["states"]=exact_state_timeline(*source.store,local,exact_ranges(*evidence,local),control);
        }
        participants.emplace_back(std::move(local),std::move(evidence));
    }
    auto preview=frame_preview(*source.store,window,tracks,participants,input.at("graph"),control,
        std::numeric_limits<std::size_t>::max(),nullptr,input.at("source_id").text(),&input,nullptr,
        &member(finding,"frame_attribution"));
    finish_frame_preview(preview,value_bool(input.at("complete")),std::move(input["frame_links"]));
    finding["frame_trace_window"]=std::move(preview);
}

ProjectedFrame project_absolute_frame(const ScopeDescriptor& scope,const ScopeEvidence& evidence,
        const perfsage::analysis::EvidencePacket& packet,const PerfsageFrameNode& relative_node,
        const Value& query_metadata,const Value& policy,bool frame_measurement=false,
        const PerfsageFrameOutput* resolved_wait=nullptr) {
    if(!relative_node.running||!relative_node.running->functions)
        throw std::runtime_error("absolute validation requires measured function scope");
    const auto& source_functions=*relative_node.running->functions;
    PerfsageFunctionScope absolute_functions=source_functions;
    std::vector<double> zero_deltas(source_functions.name_count*2,0.0);
    absolute_functions.deltas=zero_deltas.data();absolute_functions.paired=0;
    std::vector<I> groups(std::max<std::size_t>(1,source_functions.name_count*6)),
        order(std::max<std::size_t>(1,source_functions.name_count),-1),selection(8,-1);
    PerfsageFunctionResult absolute_function_result{groups.data(),order.data(),selection.data()};
    if(perfsage_analyze_function_scope(&absolute_functions,&absolute_function_result))
        throw std::runtime_error("absolute function validation failed");
    PerfsageRunningScope absolute_running_scope=*relative_node.running;
    absolute_running_scope.functions=&absolute_functions;
    std::array<I,8> running_numbers{};std::array<double,2> running_ratios{};
    PerfsageRunningResult absolute_running{&absolute_function_result,running_numbers.data(),running_ratios.data()};
    PerfsageFrameNode absolute_node=relative_node;
    absolute_node.paired=0;absolute_node.delta_count=0;absolute_node.running=&absolute_running_scope;
    absolute_node.running_output=&absolute_running;absolute_node.pair_functions=nullptr;
    absolute_node.pair_function_count=0;absolute_node.pair_minimum=0;
    std::array<I,24> plans{};std::array<I,2> wait_plan{};PerfsageFrameOutput absolute_output{};
    absolute_output.plans=plans.data();absolute_output.wait_plan=wait_plan.data();
    std::array<I,1> postorder{};std::size_t postorder_count=0;void* frame_owner=nullptr;
    PerfsageFrameRequest request{&absolute_node,1,nullptr,0,&absolute_output,postorder.data(),&postorder_count};
    if(perfsage::analyze_frames_with_impact_threshold(&request,1,
        frame_measurement?0:perfsage::unit::startup_impact(scope)?perfsage::unit::startup_impact_minimum_ns:-1,&frame_owner))
        throw std::runtime_error("absolute frame validation failed");
    OwnedHandle release_frame(perfsage_frames_result_free);release_frame.value=frame_owner;
    // This single-node projection has no blocker child. The graph already
    // measured that child's contribution on this exact frame. Carry only
    // the Sleep witness, retaining absolute state amounts and ranking.
    if(resolved_wait) {
        constexpr auto sleep=2*4;
        std::copy_n(resolved_wait->verdicts+sleep,4,absolute_output.verdicts+sleep);
        std::copy_n(resolved_wait->wait_plan,2,absolute_output.wait_plan);
    }
    return project_frame(scope,evidence,packet,absolute_output,absolute_node,&absolute_running,
        query_metadata,policy,nullptr,frame_measurement?0:-1);
}

// A separate publication domain, not a replacement of the relative verdict or
// its validation audit. Reuses the absolute kernel result already computed for
// this scope; no query, baseline copy, or second cause-selection engine.
Value frame_local_conclusion(const SourceEntry& source,const ScopeDescriptor& scope,
        const ScopeEvidence& evidence,const Value& primary,
        const Value& finding,const Value& policy,bool guarded) {
    const auto observation_id=value_text(finding.at("observation_id"));
    const auto source_id=value_text(source.descriptor.at("source_id"));
    const auto duration=scope.end_ns-scope.start_ns;
    const auto required=perfsage::unit::scoped_impact_threshold(scope);
    Value result=Object{{"schema","native-frame-local-conclusion/1"},
        {"domain","frame_local_absolute"},{"eligible",false},{"status","insufficient"},
        {"source_id",source_id},{"observation_id",observation_id},{"thread_id",scope.tid},
        {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"causal_claim",false},{"regression_impact_ns",Value()},
        {"observed_running_ns",evidence.states_ns[0]},{"impact_threshold_ns",required},
        {"closed_scope",false},{"constraints_applied",false},
        {"reason","not_eligible"},{"conclusion",Value()}};
    auto reject=[&](const char* reason){result["reason"]=reason;return result;};
    if(scope.purpose!="jank"||value_text(finding.at("metric_kind"))!="jank")
        return reject("not_frame_scope");
    const auto source_status=value_text(source.descriptor.at("status"));
    const bool observed_source=source.store&&(source_status=="observed"||source_status=="available");
    if(guarded||source_id.empty()||observation_id.empty()||scope.tid<=0||!valid_span(scope.start_ns,scope.end_ns)||
            !thread_allowed(policy,scope.tid)||!observed_source)
        return reject("scope_identity_or_constraint_incomplete");
    const auto& coverage=evidence.metadata.at("coverage");
    const auto known=std::accumulate(evidence.states_ns.begin(),evidence.states_ns.end(),I(0));
    if(!observed_scheduler_scope(coverage)||
            value_int(coverage.at("requested_ns"),duration)!=duration||
            value_text(evidence.metadata.at("fact_family_status").at("function_calls"))!="queried")
        return reject("scope_coverage_incomplete");
    const auto excluded=excluded_mechanisms(policy);
    if(excluded[0])return reject("work_mechanism_excluded");
    for(const auto& name:value_array(constraint_policy(policy).at("exclude_mechanisms")))
        if(value_text(name)=="thread_high_load")return reject("work_mechanism_excluded");
    if(value_text(primary.at("state"))!="running"||evidence.states_ns[0]<required)
        return reject("running_not_selected_or_below_threshold");
    Value conclusion;
    if(value_text(primary.at("mechanism"))=="function_load"&&value_text(primary.at("status"))=="supported"&&
            value_int(primary.at("function_detail").at("equivalent_exclusive_running_ns"),0)>=required) {
        const auto name=value_text(primary.at("function"));
        const auto& detail=primary.at("function_detail");
        if(name.empty()||value_int(detail.at("equivalent_exclusive_running_ns"),0)<required)
            return reject("absolute_function_not_supported");
        conclusion=Object{{"mechanism","function_load"},{"root_cause_id","function_load"},
            {"status","supported"},{"title",name+"高负载"},{"function",name},
            {"function_detail",Object{{"name",name},{"calls",detail.at("calls")},
                {"exclusive_running_ns",detail.at("exclusive_running_ns")},
                {"equivalent_exclusive_running_ns",detail.at("equivalent_exclusive_running_ns")},
                {"uncovered_exclusive_running_ns",detail.at("uncovered_exclusive_running_ns")}}},
            {"observed_work_ns",detail.at("equivalent_exclusive_running_ns")},
            {"evidence_kind","measured_function_running"}};
    } else {
        // Frame-local unknown execution includes both zero and sparse work calls.
        bool work_calls=false;
        if(!excluded[1]&&!excluded[8])for(std::size_t i=0;i<evidence.calls.size/9;++i)
            if(evidence.calls.data[i*9+7]==1){work_calls=true;break;}
        const auto* pid=source.store->process_id(scope.tid);
        const bool unresolved_main=pid&&*pid==scope.tid;
        if((work_calls||unresolved_main)&&!excluded[1]&&!excluded[8]&&evidence.running.size>0) {
            // Only split an unresolved main-frame observation. Existing
            // absolute/relative causes and non-main thread observations retain priority.
            if(!unresolved_main&&scope.purpose!="wait_dependency_blocker")
                return reject("sparse_running_not_unresolved_main_frame");
            for(const auto& name:value_array(constraint_policy(policy).at("exclude_mechanisms")))
                if(value_text(name)=="unknown_cpu_execution")return reject("work_mechanism_excluded");
            std::array<I,5> selected{};I count=0;
            if(perfsage_select_states(evidence.states_ns.data(),duration,selected.data(),&count))
                throw std::runtime_error("sparse Running state selection failed");
            if(std::find(selected.begin(),selected.begin()+count,I(0))==selected.begin()+count)
                return reject("running_not_selected");
            const I running=evidence.states_ns[0];I covered=0;
            if(const auto* reason=measured_running_coverage(evidence,covered))return reject(reason);
            if(!sparse_running_eligible(running,covered))return reject("function_coverage_not_sparse");
            conclusion=sparse_running_observation(running,covered);
        } else {
            if(const auto* reason=thread_running_rejection(false,excluded[1]||excluded[8],work_calls,evidence.running.size>0))
                return reject(reason);
            // Unknown frequency is not evidence of insufficient supply; a measured
            // supply/interrupt primary above already prevents this fallback.
            const auto thread_name=source.store?source.store->thread_name(scope.tid):nullptr;
            const auto label=thread_name&&!thread_name->empty()?*thread_name:"线程 "+std::to_string(scope.tid);
            conclusion=thread_running_observation(label,evidence.states_ns[0]);
        }
    }
    // Refer to the existing same-finding facts, without another interval/call
    // array in every checkpoint. A reference does not manufacture a call.
    conclusion["scheduler_evidence_field"]="native_frame_work_facts.resource_context.target_running_intervals";
    conclusion["causal_claim"]=false;conclusion["impact_duration_ns"]=Value();
    result["eligible"]=true;result["status"]="supported";
    result["closed_scope"]=true;result["constraints_applied"]=true;
    result["coverage"]=Object{{"requested_ns",duration},{"known_ns",known},
        {"unknown_ns",evidence.unknown_ns},{"complete",value_bool(coverage.at("complete"))}};
    result["reason"]="native_absolute_scope_work_observation";
    result["conclusion"]=std::move(conclusion);
    return result;
}

std::string normalize_candidate_name(const std::string& input) {
    return grouping::canonical_name(input);
}
bool candidate_is_llm(const Value& hypothesis) {
    return value_text(member(hypothesis,"source"))=="llm"||
        value_text(member(hypothesis,"mechanism"))=="llm_candidate";
}
// Bind a saved wait contribution to a saved original call. This is identity
// projection after the decision, not a second wait/root or function-load rule.
Value dependency_subject(const Value& finding,const Value& detail,const ControlView& control) {
    const auto source=value_text(member(finding,"source_id"));const I tid=value_int(member(finding,"thread_id"),-1);
    const auto& raw=member(finding,"native_frame_work_facts");
    auto name=value_text(member(finding,"thread_name"));if(name.empty())name=value_text(member(raw,"thread_name"));
    Value subject=Object{{"schema","native-blocked-subject/1"},{"kind","thread"},
        {"source_id",source},{"thread_id",tid},{"name",name},{"call_ref",Value()},
        {"binding_status","thread_only"},{"wait_scope_refs",Array{}},{"gaps",Array{}}};
    if(source.empty()||tid<=0){subject["binding_status"]="unavailable";subject["gaps"].push("blocked_subject_identity_missing");return subject;}
    const I blocker=value_int(member(detail,"blocker_thread_id"),-1);
    const auto& investigation=member(finding,"sleep_investigation");
    const Value* record=&member(investigation,"top_blocker");
    if(value_int(member(*record,"thread_id"),-1)!=blocker) {
        record=nullptr;for(const auto& row:value_array(member(investigation,"blocker_ranking")))
            if(value_int(member(row,"thread_id"),-1)==blocker){record=&row;break;}
    }
    if(!record){subject["gaps"].push("blocked_wait_scopes_unavailable");return subject;}
    const auto& spans=value_array(member(*record,"segment_contributions"));
    if(spans.empty()){subject["gaps"].push("blocked_wait_scopes_unavailable");return subject;}
    struct SubjectCall {I id,start,end,parent;const Value* fact;};
    std::vector<SubjectCall> calls;
    for(const auto& fn:value_array(member(raw,"functions"))) {
        check_cancel(control);const I id=value_int(member(fn,"id"),-1);
        if(id>=0&&value_int(member(fn,"thread_id"),-1)==tid)calls.push_back({id,value_int(member(fn,"start_ns"),-1),
            value_int(member(fn,"end_ns"),-1),value_int(member(fn,"parent_id"),-1),&fn});
    }
    std::sort(calls.begin(),calls.end(),[](const auto& a,const auto& b){return a.id<b.id;});
    if(std::adjacent_find(calls.begin(),calls.end(),[](const auto& a,const auto& b){return a.id==b.id;})!=calls.end()) {
        subject["gaps"].push("blocked_subject_call_identity_ambiguous");return subject;
    }
    const auto find_call=[&](I id)->const SubjectCall* {
        const auto at=std::lower_bound(calls.begin(),calls.end(),id,[](const auto& call,I key){return call.id<key;});
        return at!=calls.end()&&at->id==id?&*at:nullptr;
    };
    std::vector<std::size_t> by_start;by_start.reserve(calls.size());
    for(std::size_t i=0;i<calls.size();++i)by_start.push_back(i);
    std::sort(by_start.begin(),by_start.end(),[&](auto a,auto b){return std::make_pair(calls[a].start,calls[a].id)<std::make_pair(calls[b].start,calls[b].id);});
    std::vector<I> prefix_end;prefix_end.reserve(calls.size());I maximum=-1;
    for(const auto index:by_start){maximum=std::max(maximum,calls[index].end);prefix_end.push_back(maximum);}
    check_cancel(control);
    I selected=-1;bool mixed=false;
    for(const auto& span:spans) {
        check_cancel(control);const I a=value_int(member(span,"start_ns"),-1),b=value_int(member(span,"end_ns"),-1);
        if(!valid_span(a,b)){subject["gaps"].push("blocked_wait_scope_invalid");return subject;}
        subject["wait_scope_refs"].push(Object{{"start_ns",a},{"end_ns",b},{"contribution_ns",member(span,"contribution_ns")}});
        std::set<I> candidates;
        auto position=std::size_t(std::lower_bound(prefix_end.begin(),prefix_end.end(),b)-prefix_end.begin());
        for(;position<by_start.size()&&calls[by_start[position]].start<=a;++position) {
            if((position&255u)==0)check_cancel(control);
            const auto& item=calls[by_start[position]];const auto& fn=*item.fact;
            if(!value_bool(member(fn,"marker_complete"))||value_bool(member(fn,"is_async"))||value_bool(member(fn,"async_marker"))||
                value_int(member(fn,"start_ns"),b)>a||value_int(member(fn,"end_ns"),a)<b)continue;
            if(!value_text(member(fn,"source_id")).empty()&&value_text(member(fn,"source_id"))!=source)continue;
            I cursor=a;
            const auto& sleep_rows=value_array(member(member(fn,"state_intervals_ns"),"sleep"));
            auto sleep_at=std::lower_bound(sleep_rows.begin(),sleep_rows.end(),a,[](const Value& row,I stamp){
                const auto& pair=value_array(row);return pair.size()==2&&value_int(pair[1],-1)<=stamp;});
            for(;sleep_at!=sleep_rows.end();++sleep_at) {
                const auto& sleep=*sleep_at;
                const auto& pair=value_array(sleep);if(pair.size()!=2)continue;
                const I x=value_int(pair[0],-1),y=value_int(pair[1],-1);
                if(y<=cursor)continue;if(x>cursor)break;cursor=std::max(cursor,y);if(cursor>=b)break;
            }
            if(cursor>=b)candidates.insert(item.id);
        }
        I inner=-1;std::size_t matching=0;
        for(const I id:candidates) {
            std::set<I> ancestors;I parent=find_call(id)->parent;
            while(parent>=0&&ancestors.size()<128&&ancestors.insert(parent).second) {
                const auto* found=find_call(parent);if(!found)break;parent=found->parent;
            }
            if(std::all_of(candidates.begin(),candidates.end(),[&](I other){return other==id||ancestors.count(other);})) {
                inner=id;++matching;
            }
        }
        if(matching!=1)inner=-1;
        if(inner<0){mixed=true;continue;}
        if(selected<0)selected=inner;else if(selected!=inner)mixed=true;
    }
    if(mixed||selected<0){subject["binding_status"]=mixed?"mixed_calls":"thread_only";subject["gaps"].push("blocked_subject_not_uniquely_bound");return subject;}
    const auto& fn=*find_call(selected)->fact;subject["kind"]="function";subject["name"]=member(fn,"name");subject["binding_status"]="observed_unique";
    subject["call_ref"]=Object{{"schema","native-work-function-ref/1"},{"source_id",source},{"thread_id",tid},
        {"field","native_frame_work_facts.functions"},{"id",selected},{"parent_id",member(fn,"parent_id")},
        {"source_lines",member(fn,"source_lines")},{"start_ns",member(fn,"start_ns")},{"end_ns",member(fn,"end_ns")}};
    return subject;
}
std::optional<std::string> candidate_signature(const Value& hypothesis,const Value** impact_root=nullptr) {
    auto signature=grouping::concrete_signature(hypothesis);
    if(signature.null())return {};
    if(impact_root) {
        const Value* root=&hypothesis;
        std::size_t depth=0;
        while(value_text(root->at("mechanism"))=="sleep_dependency"&&depth++<8)
            root=&root->at("sleep_detail").at("root_cause");
        *impact_root=root;
    }
    return signature.json();
}
I candidate_integer(const Value& value,I fallback=0) {
    if(const auto* integer=std::get_if<I>(&value.data))return *integer;
    if(const auto* number=std::get_if<double>(&value.data)) {
        if(std::isfinite(*number)&&*number>=double(-kMaxExact)&&*number<=double(kMaxExact))return I(*number);
    }
    return fallback;
}
I candidate_hypothesis_impact(const Value& hypothesis) {
    const auto mechanism=value_text(member(hypothesis,"mechanism"));const Value* detail=&hypothesis;
    if(mechanism=="sleep_dependency")detail=&member(member(hypothesis,"sleep_detail"),"root_cause");
    I amount=0;
    const auto root_mechanism=value_text(member(*detail,"mechanism"));
    if(root_mechanism=="function_load") {
        amount=candidate_integer(member(member(*detail,"function_detail"),"equivalent_exclusive_running_ns"));
        if(amount<=0)amount=candidate_integer(member(*detail,"observed_ns"));
    } else if(root_mechanism=="lock_contention") {
        amount=candidate_integer(member(member(*detail,"wait_detail"),"impact_duration_ns"));
        if(amount<=0)amount=candidate_integer(member(*detail,"observed_ns"));
    } else if(root_mechanism=="io_blocking") {
        amount=candidate_integer(member(member(*detail,"io_detail"),"impact_duration_ns"));
        if(amount<=0)amount=candidate_integer(member(*detail,"observed_ns"));
    } else if(root_mechanism=="cpu_supply")
        amount=candidate_integer(member(member(*detail,"supply_counterfactual"),"impact_duration_ns"));
    else amount=candidate_integer(member(*detail,"observed_ns"));
    return std::max<I>(0,amount);
}
bool family_facts_complete(const Value& finding) {
    const auto& statuses=finding.at("resource_context").at("fact_family_status");
    const auto* families=std::get_if<Object>(&statuses.data);
    if(!families||families->empty())return false;
    for(const auto& family:*families)if(value_text(family.second)!="queried")return false;
    return true;
}
Value candidate_continuation(const Value& finding) {
    const auto& coverage=member(finding,"query_coverage");
    const bool range_complete=observed_scheduler_scope(coverage);
    const bool deep=value_text(finding.at("analysis_depth"))=="deep";
    const bool events_complete=deep&&range_complete&&family_facts_complete(finding);
    Array gaps;const auto quality_count=value_int(member(member(finding,"source_status"),"quality_issue_count"),0);
    if(quality_count>0)gaps.emplace_back(Object{{"code","trace_quality_rows_present"},
        {"count",quality_count}});
    const auto& dependency=member(finding,"dependency_continuation");
    const auto& graph=member(finding,"wakeup_source_graph");
    const auto& frontier_rows=value_array(member(graph,"frontier"));
    const I frontier=I(frontier_rows.size());
    const bool dependency_partial=frontier>0||!member(finding,"dependency_diagnostic").null();
    const auto& query_identity=member(dependency,"query_identity");
    const auto& snapshot=member(query_identity,"source_snapshot").null()?
        member(member(finding,"source_status"),"source_snapshot"):member(query_identity,"source_snapshot");
    const auto& selection=member(finding,"selection");
    const auto thread_id=member(finding,"thread_id").null()?member(selection,"thread_id"):member(finding,"thread_id");
    const auto start=member(selection,"start_ns").null()?member(query_identity,"start_ns"):member(selection,"start_ns");
    const auto end=member(selection,"end_ns").null()?member(query_identity,"end_ns"):member(selection,"end_ns");
    Array reasons;
    if(frontier>0)reasons.emplace_back(Object{{"code","wakeup_node_budget_exhausted"},
        {"scope",Object{{"thread_id",thread_id},{"frontier",Value(frontier_rows)}}}});
    for(const auto& gap:gaps)reasons.emplace_back(Object{{"code","source_quality_gap"},{"detail",gap}});
    if(dependency_partial&&frontier==0)reasons.emplace_back(Object{{"code","dependency_investigation_incomplete"},
        {"detail",member(finding,"dependency_diagnostic")}});
    const auto query_id=stable_identity("query",Array{member(finding,"observation_id"),thread_id,
        Value(value_int(start,0)/1000),Value(value_int(end,0)/1000),member(finding,"query_profile")});
    const auto dependency_id=stable_identity("query-dependencies",Object{{"source_snapshot",snapshot},
        {"observation_id",member(finding,"observation_id")},{"query_identity",query_identity}});
    const bool resumable=frontier>0&&!member(dependency,"continuation_token").null();
    return Object{{"schema","perfsage-vnext-continuation/1"},{"query_id",query_id},
        {"semantic_version","deep-query/1"},{"dependency_fingerprint",dependency_id},
        {"source_snapshot",snapshot},{"business_snapshot",Object{{"metric_id",member(finding,"metric_id")},
            {"sample_id",member(member(member(finding,"scope_identity"),"observation"),"sample_id")}}},
        {"requested_scope",Object{{"thread_id",thread_id},{"start_ns",start},{"end_ns",end},
            {"event_families",member(member(finding,"investigation_plan"),"fact_families")}}},
        {"effective_budget",member(dependency,"effective_budget")},
        {"committed_shard_ids",member(snapshot,"sha256").null()?Array{}:Array{member(snapshot,"sha256")}},
        {"completed_coverage",Object{{"time_range_complete",range_complete},
        {"thread_scope_complete",range_complete&&value_int(member(finding,"thread_id"),0)>0},
        {"event_families_complete",events_complete},{"wakeup_frontier_count",frontier},
        {"wakeup_graph_nodes",I(value_array(member(graph,"nodes")).size())},
        {"wakeup_graph_edges",I(value_array(member(graph,"edges")).size())}}},
        {"continuation_token",resumable?member(dependency,"continuation_token"):Value()},
        {"generation",member(dependency,"generation").null()?Value(1):member(dependency,"generation")},
        {"quality_gaps",std::move(gaps)},
        {"partial_reasons",std::move(reasons)},
        {"stop_reason",frontier>0?"budget_exhausted":dependency_partial?"incomplete":
            value_text(member(graph,"status"))=="no_observed_wakeup_source"?"completed_no_wakeup_source":"completed"}};
}
Value evidence_coverage_gap(const Value& finding) {
    if(value_text(member(finding,"analysis_depth"))!="deep")return "deep_analysis_not_completed";
    const auto& result=member(finding,"result");
    const auto& saved=member(member(finding,"native_frame_work_facts"),"_defer_card_evidence").null()?
        member(result,"continuation"):member(finding,"continuation");
    const auto computed=saved.null()?candidate_continuation(finding):Value();
    const auto& continuation=saved.null()?computed:saved;
    const auto& coverage=member(continuation,"completed_coverage");
    for(const auto* name:{"time_range_complete","thread_scope_complete","event_families_complete"})
        if(!value_bool(member(coverage,name),false))return std::string(name)+"_unproven";
    if(!value_array(member(continuation,"quality_gaps")).empty())return "trace_quality_gap";
    if(!value_array(member(continuation,"partial_reasons")).empty()||
            value_int(member(coverage,"wakeup_frontier_count"),0)>0||
            value_text(member(continuation,"stop_reason"))=="budget_exhausted")return "partial_investigation";
    return Value();
}
I required_candidate_explanation_ns(const Value& finding) {
    const I start=value_int(finding.at("start_ns"),0),end=value_int(finding.at("end_ns"),0);
    const I window=std::max<I>(1,end-start);double threshold=std::numeric_limits<double>::quiet_NaN();
    if(!member(finding,"threshold_ns").null())threshold=value_number(member(finding,"threshold_ns"),threshold);
    const auto& scope=member(finding,"scope");
    if(!std::isfinite(threshold)&&!member(scope,"threshold_ms").null())
        threshold=value_number(member(scope,"threshold_ms"),std::numeric_limits<double>::quiet_NaN())*1000000.0;
    if(!std::isfinite(threshold)&&!member(scope,"refresh_hz").null()) {
        const auto hz=value_number(member(scope,"refresh_hz"),0.0);if(hz>0)threshold=std::floor(1000000.0/hz)*1000.0;
    }
    if(!std::isfinite(threshold))return window;
    const auto remaining=double(window)-threshold;
    if(remaining<=1.0)return 1;
    if(remaining>=double(kMaxExact))return kMaxExact;
    return std::max<I>(1,I(remaining));
}
Array scope_lifecycle_evidence(const facts::Store& store,const ScopeDescriptor& scope,bool& available) {
    Array result;
    if(const auto* family=store.metadata_family("thread_lifecycles")) {
        const auto& records=value_array(family->at(std::to_string(scope.tid)));
        available=!records.empty();
        for(const auto& life:records) {
            const I start=value_int(life.at("start_ns"),-1);
            const I end=life.at("end_ns").null()?store.last:value_int(life.at("end_ns"),-1);
            if(start>=0&&start<scope.end_ns&&end>scope.start_ns)result.push_back(life);
        }
    }
    return result;
}
Value build_candidate_facts(const Array& findings,const Value& resolved_policy) {
    const auto& configured=member(resolved_policy,"_model_candidate_policy");
    const bool all_frames=value_text(member(configured,"analysis_intensity"))=="high";
    const bool unresolved_frames=value_text(member(configured,"analysis_intensity"))=="medium";
    const bool task_intensity=all_frames||unresolved_frames;
    if(!configured.null()&&!std::holds_alternative<Object>(configured.data))
        throw std::invalid_argument("codrax: expected object");
    double explained_ratio=0.30,residual_ms=5.0;
    const auto read_policy_number=[&](const char* name,double& output,double minimum,double maximum,bool has_max) {
        const auto& value=member(configured,name);if(value.null())return;
        if(std::holds_alternative<bool>(value.data))throw std::invalid_argument(std::string("codrax.")+name+": expected number");
        output=value_number(value,std::numeric_limits<double>::quiet_NaN());
        if(!std::isfinite(output)||output<minimum||(has_max&&output>maximum))
            throw std::invalid_argument(std::string("codrax.")+name+": value is outside its supported range");
    };
    read_policy_number("max_deterministic_explained_ratio",explained_ratio,0.0,1.0,true);
    read_policy_number("min_residual_duration_ms",residual_ms,0.0,0.0,false);
    Object rules{{"max_deterministic_explained_ratio",explained_ratio},
        {"min_residual_duration_ms",residual_ms}};
    Array records;
    const auto* requested=std::get_if<bool>(&member(member(resolved_policy,"_native_execution"),"model_candidates_requested").data);
    for(const auto& finding:findings) {
        if(value_text(member(member(finding,"scope"),"frame_window_status"))=="unavailable")continue;
        if(requested&&!*requested)break;
        if(value_bool(member(finding,"frame_result_complete")))continue;
        if((!task_intensity&&value_text(finding.at("side"))!="target")||value_text(finding.at("metric_kind"))!="jank")continue;
        const auto observation_id=value_text(finding.at("observation_id"));
        const auto source_id=value_text(finding.at("source_id"));
        if(observation_id.empty()||source_id.empty())throw std::invalid_argument("candidate facts require observation and source identities");
        Object audit{{"eligible",false},{"reason",Value()},{"required_explanation_ns",I(0)},
            {"deterministic_impact_ns",I(0)},{"explained_ratio",0.0},{"residual_ns",I(0)}};
        const auto purpose=value_text(finding.at("analysis_purpose")).empty()?"frame_root_cause":
            value_text(finding.at("analysis_purpose"));
        if(purpose!="frame_root_cause")audit["reason"]="not_frame_root_cause_analysis";
        else if(value_int(finding.at("thread_id"),0)<=0||value_int(finding.at("end_ns"),0)<=value_int(finding.at("start_ns"),0))
            audit["reason"]="thread_or_frame_window_unavailable";
        else if(!task_intensity&&!value_bool(finding.at("selection").at("selected"),false))audit["reason"]="not_selected_for_investigation";
        else if(!task_intensity&&value_text(finding.at("analysis_depth"))!="deep")audit["reason"]="deep_analysis_not_completed";
        else {
            const auto gap=evidence_coverage_gap(finding);
            const I required=required_candidate_explanation_ns(finding);
            std::map<std::string,I> distinct_impacts;
            for(const auto* field:{"hypotheses","validation_hypotheses"})
                for(const auto& hypothesis:value_array(finding.at(field))) {
                    if(candidate_is_llm(hypothesis))continue;
                    const Value* impact_root=nullptr;const auto signature=candidate_signature(hypothesis,&impact_root);
                    const I impact=signature&&impact_root?candidate_hypothesis_impact(*impact_root):
                        candidate_integer(hypothesis.at("candidate_impact_ns"));
                    const auto identity=signature?"supported:"+*signature:
                        "candidate:"+value_text(hypothesis.at("mechanism"))+":"+value_text(hypothesis.at("state"));
                    if(impact>0)distinct_impacts[identity]=std::max(distinct_impacts[identity],impact);
                }
            I total=0;for(const auto& item:distinct_impacts)add_checked(total,item.second,"deterministic candidate impact");
            const I explained=std::min(required,total),residual=std::max<I>(0,required-explained);
            const double ratio=required?double(explained)/double(required):1.0;
            audit["required_explanation_ns"]=required;audit["deterministic_impact_ns"]=explained;
            audit["explained_ratio"]=std::round(ratio*1000000.0)/1000000.0;audit["residual_ns"]=residual;
            audit["local_evidence_complete"]=gap.null();audit["local_coverage_gap"]=gap;
            std::string reason;
            if(all_frames){reason="high_intensity_all_frames";audit["eligible"]=true;}
            else if(unresolved_frames){
                const auto& primary=finding.at("primary_conclusion");
                const auto root=cause_identity::supported_root(primary);
                const auto admission=value_text(primary.at("impact_admission"));
                const bool confirmed=root.root&&!cause_identity::mechanism(*root.root).empty()&&
                    cause_identity::mechanism(*root.root)!="unknown"&&admission!="below_threshold"&&admission!="not_quantified";
                reason=confirmed?"deterministic_root_confirmed":"medium_intensity_unresolved_frame";
                audit["eligible"]=!confirmed;
            }
            else if(ratio>explained_ratio)reason="deterministic_contribution_not_small";
            else if(double(residual)<residual_ms*1000000.0)reason="residual_below_minimum";
            else {reason="large_unexplained_single_frame_residual";audit["eligible"]=true;}
            audit["reason"]=reason;
        }
        const auto& metric=member(member(finding.at("scope_identity").at("observation"),"metric"),"metric_id");
        const auto count=candidate_integer(finding.at("count"),0);
        records.emplace_back(Object{{"observation_id",observation_id},{"source_id",source_id},
            {"metric_id",member(finding,"metric_id").null()?metric:member(finding,"metric_id")},
            {"count",count},
            {"start_ns",value_int(finding.at("start_ns"),0)},
            {"end_ns",value_int(finding.at("end_ns"),0)},
            {"thread_id",value_int(finding.at("thread_id"),0)>0?finding.at("thread_id"):Value()},
            {"audit",std::move(audit)}});
    }
    Value result=Object{{"schema","codrax-candidate-facts/1"},{"status","complete"},
        {"policy_version",all_frames?"all-frames-delegation-eligibility/1":unresolved_frames?"unresolved-frames-delegation-eligibility/1":"single-frame-delegation-eligibility/1"},{"policy",std::move(rules)},
        {"source_readiness","requires_source_validation"},{"records",std::move(records)}};
    if(result.json().size()>7*1024*1024) {
        result["status"]="unavailable";result["records"]=Value();result["reason"]="candidate_metadata_limit";
    }
    return result;
}

} // namespace

ComparisonFrameWork query_comparison_frame_work(const SourceEntry& source,const ScopeDescriptor& scope,
        const ScopeEvidence& original,ScopeQueryPort& query,const ControlView& control,
        const ComparisonFrameWorkIndex& index) {
    check_cancel(control);
    if(scope.source_index!=original.scope.source_index||scope.tid!=original.scope.tid||
            scope.start_ns!=original.scope.start_ns||scope.end_ns!=original.scope.end_ns||
            !valid_span(scope.start_ns,scope.end_ns)||!comparison_frame_work_index_bound(index,source.store))
        throw std::invalid_argument("comparison frame measurement identity mismatch");
    const auto ranges=exact_ranges(original,scope);
    if(ranges.size()!=1||ranges[0].first!=scope.start_ns||ranges[0].second!=scope.end_ns)
        throw std::invalid_argument("comparison joint frame requires one exact authorized interval");
    // Exact reuse borrows existing compact columns. Do not copy old all/deep
    // resource/lifecycle metadata and then erase it after the large allocation.
    ScopeEvidence lean;
    lean.scope.ordinal=original.scope.ordinal;lean.scope.source_index=scope.source_index;
    lean.scope.tid=scope.tid;lean.scope.start_ns=scope.start_ns;lean.scope.end_ns=scope.end_ns;
    lean.lifetime=original.lifetime;lean.states_ns=original.states_ns;lean.unknown_ns=original.unknown_ns;
    lean.calls=original.calls;lean.call_states=original.call_states;lean.source_calls=original.source_calls;
    lean.running=original.running;lean.function_loads=original.function_loads;
    lean.decision_loads=original.decision_loads;lean.uncovered_work=original.uncovered_work;lean.names=original.names;
    const auto primitive=[](const Value& value)->Value {
        if(std::holds_alternative<I>(value.data)||std::holds_alternative<bool>(value.data))return value;
        return Value();
    };
    const auto& coverage=original.metadata.at("coverage");
    Object family_status;
    for(const auto* family:{"scheduler_states","function_calls","running_intervals","function_loads"}) {
        const auto* state=std::get_if<std::string>(&original.metadata.at("fact_family_status").at(family).data);
        family_status[family]=state&&state->size()<=32?Value(*state):Value();
    }
    lean.metadata=Object{{"profile","comparison_basic"},
        {"ranges",Array{Object{{"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns}}}},
        {"coverage",Object{{"requested_ns",primitive(coverage.at("requested_ns"))},
            {"known_ns",primitive(coverage.at("known_ns"))},{"unknown_ns",primitive(coverage.at("unknown_ns"))},
            {"complete",primitive(coverage.at("complete"))}}},{"fact_family_status",std::move(family_status)}};
    ComparisonFrameWork unavailable;unavailable.main_evidence=std::make_shared<ScopeEvidence>(std::move(lean));
    if(!comparison_frame_work_index_available(index)) {
        unavailable.status="index_capacity_unavailable";return unavailable;
    }
    try {
        // Reuse the single production ownership resolver with borrowed indexed
        // rows. Only the new basic population path uses this bounded index.
        return query_joint_frame_evidence(source,scope,unavailable.main_evidence,query,control,"comparison_basic",&index);
    } catch(const ComparisonIndexCapacityExceeded&) {
        unavailable.status="index_capacity_unavailable";return unavailable;
    }
}

std::unique_ptr<ScopeQueryPort> make_scope_queries(const SourceSet& sources,const Value& query_policy,
        Value& budget_state,const ControlView& control,const std::vector<std::uint8_t>* count_only_sources) {
    (void)budget_state;
    check_cancel(control);
    if(!std::holds_alternative<Object>(query_policy.data)&&!query_policy.null())
        throw std::invalid_argument("query policy must be an object");
    return std::make_unique<UnitQueryPort>(sources,query_policy,budget_state,control,count_only_sources);
}

// Each lane owns a source; its scopes keep their input order. External
// query ports retain their serial contract. No extra execution pool or slots.
using ScopeLane=std::vector<std::size_t>;
std::vector<ScopeLane> scope_lanes(const ScopePlan& plan,bool parallel) {
    std::vector<ScopeLane> lanes;
    std::map<std::size_t,std::size_t> positions;
    for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto source=parallel?plan.scopes[i].source_index:0;
        auto found=positions.emplace(source,lanes.size());
        if(found.second)lanes.emplace_back();
        lanes[found.first->second].push_back(i);
    }
    return lanes;
}
template<class Work,class Publish>
void scope_source_lanes(std::size_t count,const ControlView& control,Work work,Publish publish) {
    struct Resource {std::string read,write;std::uintmax_t bytes=0;bool independent=true;};
    const auto workers=std::max(std::size_t(1),std::min({count,control.workers,std::size_t(8)}));
    std::fprintf(stderr,"[native_scope_lanes] unit=%s source_lanes=%llu granted_workers=%llu lane_workers=%llu\n",
        control.execution_progress?control.execution_progress->unit():"null",
        static_cast<unsigned long long>(count),static_cast<unsigned long long>(control.workers),
        static_cast<unsigned long long>(workers));
    std::fflush(stderr);
    load_source_lanes(count,workers,0,
        [](std::size_t i){return Resource{std::to_string(i),{},0,true};},
        work,publish,[&]{check_cancel(control);},count);
}

EvidenceSet measure_scopes(const ScopePlan& plan,ScopeQueryPort& query,const ControlView& control) {
    EvidenceSet result;result.scopes.resize(plan.scopes.size());
    std::vector<Value> failures(plan.scopes.size());
    const auto lanes=scope_lanes(plan,control.workers>1&&dynamic_cast<UnitQueryPort*>(&query));
    std::size_t completed_count=0;
    ProgressItems progress(control.execution_progress,"scope_measurement","scopes",plan.scopes.size());
    scope_source_lanes(lanes.size(),control,[&](std::size_t lane) {
      for(const auto i:lanes[lane]) {
        std::optional<ProgressItems::Item> completed;
        if(lanes.size()==1)completed.emplace(progress,i+1);
        check_cancel(control);const auto& scope=plan.scopes[i];
        if(value_text(member(scope.observation,"frame_window_status"))=="unavailable") {
            failures[i]=Object{{"ordinal",I(scope.ordinal)},
                {"status","unavailable"},{"reason","frame_window_unavailable"}};continue;
        }
        if(scope.tid<=0||!valid_span(scope.start_ns,scope.end_ns))
            throw std::invalid_argument("invalid native scope descriptor");
        ScopeRequest request;request.source_index=scope.source_index;request.tid=scope.tid;
        request.ranges.push_back({scope.tid,scope.start_ns,scope.end_ns});
        request.profile=value_text(scope.observation.at("analysis_depth"))=="shallow"?"shallow":"all";
        request.identity=Object{{"ordinal",I(scope.ordinal)},{"source_index",I(scope.source_index)},
            {"observation",scope_observation_identity(scope)}};
        auto evidence=query.query(request);
        if(!evidence) {
            failures[i]=Object{{"ordinal",I(scope.ordinal)},
                {"source_index",I(scope.source_index)},{"status","source_unavailable"}};
            continue;
        }
        result.scopes[i]=std::move(evidence);
    }
      return lanes[lane].size();
    },[&](std::size_t,std::size_t count) {
        completed_count+=count;ProgressItems::Item published(progress,completed_count);
    });
    Array diagnostics;
    for(auto& failure:failures)if(!failure.null())diagnostics.push_back(std::move(failure));
    const auto missing=diagnostics.size();
    result.diagnostics=Object{{"status",missing?"partial":"complete"},
        {"scope_count",I(plan.scopes.size())},{"missing_scope_count",I(missing)},
        {"scopes",std::move(diagnostics)}};
    return result;
}

// Narrow producer for the population reducer's exact Fence coverage contract.
// Finding support and measured coverage are independent: partial checks retain
// their positive evidence but cannot certify a complete window investigation.
Value fence_contribution_receipts(const ScopePlan& plan,const InvestigationResults& investigation) {
    Array output;
    for(const auto& scope:plan.scopes) {
        const auto& window=member(scope.observation,"window");
        if(window.null()||member(window,"row").null()||scope.purpose.find("fence")==std::string::npos)continue;
        const auto identity=scope_identity(scope);
        const Value* finding=nullptr;
        for(const auto& row:value_array(investigation.findings))
            if(same_scope_identity(member(row,"scope_identity"),identity)){finding=&row;break;}
        const auto& gap=member(planned_frame_decision(scope),"present_fence_gap");
        const I left=value_int(member(gap,"start_ns"),-1),right=value_int(member(gap,"end_ns"),-1);
        bool complete=finding&&left>=0&&right>left;
        bool checked=false;
        for(const auto& receipt:value_array(investigation.explanation_receipts)) {
            if(!same_scope_identity(member(receipt,"scope"),identity))continue;
            checked=true;
            const auto status=value_text(member(receipt,"status"));
            const auto budget=value_text(member(member(receipt,"budget"),"status"));
            if(!observed_scheduler_scope(member(receipt,"coverage"))||status=="not_checked"||
               budget=="unavailable"||budget=="exhausted"||budget=="budget_exhausted")complete=false;
        }
        complete=complete&&checked;
        Array contributions;
        if(finding&&left>=0&&right>left) {
            const auto& primary=member(*finding,"primary_conclusion");
            const auto mechanism=value_text(member(primary,"mechanism"));
            I impact=std::max<I>(0,value_int(member(primary,"candidate_impact_ns"),0));
            if(mechanism=="function_load")impact=std::max(impact,value_int(member(member(primary,"function_detail"),"equivalent_exclusive_running_ns"),0));
            if(mechanism=="cpu_supply")impact=std::max(impact,value_int(member(member(primary,"supply_counterfactual"),"impact_duration_ns"),0));
            if(mechanism=="io_blocking")impact=std::max(impact,value_int(member(member(primary,"io_detail"),"impact_duration_ns"),0));
            std::set<I> participants;
            for(const auto& function:value_array(member(*finding,"functions")))
                participants.insert(value_int(member(function,"thread_id"),scope.tid));
            contributions.emplace_back(Object{{"frame_start_ns",scope.start_ns},{"frame_end_ns",scope.end_ns},
                {"gap_start_ns",left},{"gap_end_ns",right},{"unclipped_impact_ns",impact},
                {"supported",value_text(member(primary,"status"))=="supported"},
                {"participant_count",I(std::max<std::size_t>(1,participants.size()))},
                {"endpoint_interval",value_bool(member(scope.observation,"endpoint_interval"))}});
        }
        output.emplace_back(Object{{"row",member(window,"row")},{"source_id",member(scope.observation,"source_id")},
            {"observation_id",member(scope.observation,"observation_id")},
            {"coverage_status",complete?"complete":"insufficient"},
            {"gap_duration_ns",left>=0&&right>left?Value(right-left):Value()},
            {"contributions",std::move(contributions)},
            {"reason",complete?"all_scope_checks_covered":"missing_gap_or_incomplete_scope_checks"}});
    }
    return output;
}

// Enrich the final saved preview from lifecycle receipts already admitted by
// the common analysis. This queries immutable indexes for display, not causes.
void refresh_lifecycle_worker_preview(const SourceSet& sources,Value& finding,const ControlView& control) {
    auto& preview=finding["frame_trace_window"];
    if(value_text(member(preview,"schema"))!="native-frame-preview-facts/1")return;
    const auto source_id=value_text(member(finding,"source_id"));
    const auto source=std::find_if(sources.entries.begin(),sources.entries.end(),[&](const SourceEntry& row){return value_text(member(row.descriptor,"source_id"))==source_id;});
    if(source==sources.entries.end())return;const auto lease=sources.acquire(std::size_t(source-sources.entries.begin()));if(!lease.store)return;
    const auto& store=*lease.store;
    std::map<I,std::vector<std::pair<I,I>>> requested;
    std::map<I,std::set<I>> evidence_calls;
    Array proof_edges;
    // Walk only saved, published detail. Source-local call IDs resolve facts;
    // names, coincident timestamps and investigated candidates do not.
    const auto calls=[&](auto&& self,const Value& value)->void {
        check_cancel(control);
        if(const auto* object=std::get_if<Object>(&value.data)) {
            const auto& ref=member(value,"source_function_ref");
            if(value_text(member(ref,"schema"))=="native-work-function-ref/1"&&
                    value_text(member(ref,"source_id"))==source_id) {
                const I tid=value_int(member(ref,"thread_id"),-1),id=value_int(member(ref,"id"),-1);
                const auto& rows=store.function_rows(tid);
                if(tid>0&&id>=0&&std::size_t(id)<rows.size()) {
                    const auto& fn=rows[std::size_t(id)];
                    const I a=std::max(fn.start(),value_int(member(preview,"start_ns"),0));
                    const I b=std::min(fn.end(),value_int(member(preview,"end_ns"),0));
                    if(a<b) {evidence_calls[tid].insert(id);requested[tid].emplace_back(a,b);}
                }
            }
            for(const auto& entry:*object)self(self,entry.second);
        } else if(const auto* rows=std::get_if<Array>(&value.data))for(const auto& row:*rows)self(self,row);
    };
    const auto sleep_participants=[&](auto&& self,const Value& result,I tid)->void {
        const auto& record=member(result,"sleep_investigation");
        std::set<I> visited;
        const auto selected=[&](const Value& cause) {
            const auto mechanism=value_text(member(cause,"mechanism"));
            if(value_text(member(cause,"status"))!="supported"||
                    (mechanism!="sleep_dependency"&&mechanism!="synchronous_wait"))return;
            const I blocker=value_int(member(member(cause,"sleep_detail"),"blocker_thread_id"),-1);
            if(blocker<=0||blocker==tid||!visited.insert(blocker).second)return;
            const Value* top=&member(record,"top_blocker");
            if(value_int(member(*top,"thread_id"),-1)!=blocker) {
                top=nullptr;for(const auto& row:value_array(member(record,"blocker_ranking")))
                    if(value_int(member(row,"thread_id"),-1)==blocker){top=&row;break;}
            }
            if(!top)return;
            for(const auto& span:value_array(member(*top,"intervals"))) {
                const I a=value_int(member(span,"start_ns"),-1),b=value_int(member(span,"end_ns"),-1);
                if(a>=0&&a<b)requested[blocker].emplace_back(a,b);
            }
            self(self,member(*top,"result"),blocker);
        };
        check_cancel(control);selected(member(result,"primary_conclusion"));
        for(const auto& cause:value_array(member(result,"hypotheses")))selected(cause);
    };
    // Sleep-chain evidence records the worker on the parent, but its measured
    // contribution intervals and scheduler verdict belong to the detail.
    const auto worker_tid=[](const Value& parent,const Value& detail) {
        const auto family=value_text(member(parent,"family"));
        const bool from_parent=family=="sleep_wakeup_dependency"||
            (family=="wakeup_dependency"&&!member(parent,"intervals").null());
        return value_int(member(from_parent?parent:detail,"worker_tid"),-1);
    };
    for(const auto& cause:value_array(member(finding,"native_frame_explanations"))) {
        if(value_text(member(cause,"impact_admission"))!="admitted")continue;
        calls(calls,cause);
        for(const auto& owner:value_array(member(cause,"blocking_chain"))) {
                if(value_text(member(owner,"relation"))!="lock_wait_dependency")continue;
                const auto& result=member(owner,"result");const I tid=value_int(member(owner,"thread_id"),-1);
                if(tid<=0||result.null())continue;
                sleep_participants(sleep_participants,result,tid);
                const auto graph=conclusion_preview_graph(result,tid,control);
                for(const auto& edge:value_array(member(graph,"edges")))proof_edges.push_back(edge);
            }
        const auto& detail=member(cause,"investigation_detail");
        const auto& parent=member(cause,"investigation_parent");
        const bool dependency=value_text(member(parent,"family"))=="wakeup_dependency"&&!member(parent,"intervals").null();
        const auto& participant=dependency?parent:detail;
        const I worker=worker_tid(parent,detail);
        if(worker>0)for(const auto& span:value_array(member(participant,"intervals"))) {
            const I a=value_int(member(span,"start_ns"),-1),b=value_int(member(span,"end_ns"),-1);if(a>=0&&a<b)requested[worker].emplace_back(a,b);
        }
        for(const auto& owner:value_array(member(cause,"lock_owners")))if(value_text(member(owner,"activity_status"))=="observed") {
            const I tid=value_int(member(owner,"thread_id"),-1),a=value_int(member(owner,"start_ns"),-1),b=value_int(member(owner,"end_ns"),-1);
            if(tid<=0)continue;
            const auto& spans=value_array(member(owner,"intervals"));
            if(spans.empty()) {if(a>=0&&a<b)requested[tid].emplace_back(a,b);}
            else for(const auto& span:spans) {
                const I start=value_int(member(span,"start_ns"),0),end=value_int(member(span,"end_ns"),0);
                if(start<end)requested[tid].emplace_back(start,end);
            }
        }
    }
    if(requested.empty())return;
    ScopeDescriptor window;window.tid=value_int(member(finding,"thread_id"),-1);
    window.start_ns=value_int(member(preview,"start_ns"),0);window.end_ns=value_int(member(preview,"end_ns"),0);
    std::set<I> fixed;for(const auto& tid:value_array(member(member(preview,"preview_selection"),"fixed_thread_ids")))fixed.insert(value_int(tid,-1));
    Array native_tracks;std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>> participants;
    std::vector<std::shared_ptr<std::vector<I>>> buffers;
    for(auto& entry:requested) {
        check_cancel(control);const I tid=entry.first;
        if(fixed.count(tid)&&!evidence_calls.count(tid))continue;
        for(const auto& track:value_array(member(preview,"tracks")))
            if(value_int(member(track,"thread_id"),-1)==tid&&value_text(member(track,"kind"))=="state")
                for(const auto& event:value_array(member(track,"events"))) {
                    const I a=value_int(member(event,"start_ns"),-1),b=value_int(member(event,"end_ns"),-1);
                    if(a>=0&&a<b)entry.second.emplace_back(a,b);
                }
        auto ranges=perfsage::interval_union(std::move(entry.second));if(ranges.empty())continue;
        if(fixed.count(tid))ranges={{window.start_ns,window.end_ns}};
        ScopeDescriptor local=window;local.tid=tid;local.start_ns=ranges.front().first;local.end_ns=ranges.back().second;
        auto evidence=std::make_shared<ScopeEvidence>();evidence->scope=local;
        auto refs=std::make_shared<std::vector<I>>();const auto& calls=store.function_rows(tid);
        for(std::size_t i=0;i<calls.size()&&calls[i].start()<local.end_ns;++i) {
            if((i&4095u)==0u)check_cancel(control);const auto& fn=calls[i];
            if(fn.end()>local.start_ns&&std::any_of(ranges.begin(),ranges.end(),[&](const auto& r){return fn.start()<r.second&&fn.end()>r.first;}))refs->insert(refs->end(),{I(i),I(i)});
        }
        evidence->source_calls={refs->data(),refs->size()};evidence->lifetime=refs;buffers.push_back(refs);
        auto states=exact_state_timeline(store,local,ranges,control);I known=0,requested_ns=0;for(const auto& r:ranges)requested_ns+=r.second-r.first;
        const auto& original_states=store.state_rows(tid);
        for(auto& state:states) {
            const I start=value_int(member(state,"start_ns"),0),end=value_int(member(state,"end_ns"),0);known+=end-start;
            const auto original=std::lower_bound(original_states.begin(),original_states.end(),start,
                [](const facts::State& saved,I stamp){return saved.end()<=stamp;});
            if(original!=original_states.end()&&original->start()<=start&&end<=original->end()) {
                const I index=I(original-original_states.begin());state["source_state_index"]=index;
                state["id"]="state:"+std::to_string(tid)+":"+std::to_string(index)+":"+std::to_string(start)+":"+std::to_string(end);
            }
        }
        std::string role="dependency";
        for(const auto& track:value_array(member(preview,"tracks")))if(value_int(member(track,"thread_id"),-1)==tid&&
                value_text(member(track,"thread_role"))=="render")role="render";
        native_tracks.emplace_back(Object{{"thread_id",tid},{"thread_role",role},{"states",std::move(states)},
            {"coverage",Object{{"known_ns",known},{"requested_ns",requested_ns},{"unknown_ns",requested_ns-known},{"complete",known==requested_ns}}}});
        participants.emplace_back(local,std::move(evidence));
    }
    const auto extra=frame_preview(store,window,native_tracks,participants,Object{{"edges",std::move(proof_edges)}},control,
        std::numeric_limits<std::size_t>::max(),nullptr,source_id,&finding,&evidence_calls);
    for(const auto& track:value_array(member(extra,"tracks"))) {
        auto& tracks=preview["tracks"].items();const I tid=value_int(member(track,"thread_id"),0);const auto kind=value_text(member(track,"kind"));
        if(fixed.count(tid)&&kind=="state")continue;
        tracks.erase(std::remove_if(tracks.begin(),tracks.end(),[&](const Value& saved){return value_int(member(saved,"thread_id"),0)==tid&&value_text(member(saved,"kind"))==kind;}),tracks.end());
        tracks.push_back(track);
    }
    auto& selection=preview["preview_selection"];std::set<I> causal;
    for(const auto& tid:value_array(member(selection,"causal_thread_ids")))causal.insert(value_int(tid,-1));
    for(const auto& entry:requested)if(!fixed.count(entry.first))causal.insert(entry.first);
    for(const auto& tid:value_array(member(member(extra,"preview_selection"),"causal_thread_ids")))
        if(!fixed.count(value_int(tid,-1)))causal.insert(value_int(tid,-1));
    Array causal_ids;for(const I tid:causal)if(tid>0)causal_ids.emplace_back(tid);selection["causal_thread_ids"]=std::move(causal_ids);
    for(const auto& edge:value_array(member(extra,"relations"))) {
        auto& relations=preview["relations"].items();
        auto saved=std::find_if(relations.begin(),relations.end(),[&](const Value& row){return value_text(member(row,"id"))==value_text(member(edge,"id"));});
        if(saved==relations.end())relations.push_back(edge);
        else for(const auto& id:value_array(member(edge,"root_decision_ids")))bind_preview_root(*saved,value_text(id));
        auto& ids=selection["relation_ids"].items();
        if(std::none_of(ids.begin(),ids.end(),[&](const Value& id){return value_text(id)==value_text(member(edge,"id"));}))ids.push_back(member(edge,"id"));
    }
    for(auto& cause:finding["native_frame_explanations"].items()) {
        const auto bind_wake=[&](I waiter,const facts::Wake* wake,const char* label) {
            if(wake->stamp<window.start_ns||wake->stamp>window.end_ns)return;
            const I worker=wake->waker(),line=wake->line();
            const std::string id="sched_wakeup:"+std::to_string(worker)+":"+std::to_string(waiter)+":"+std::to_string(wake->stamp)+":"+std::to_string(line);
            const std::string wait_state=wake->state==4?"d":wake->state==5?"io":"sleep";
            Value edge=Object{{"id",id},{"kind","wakeup"},{"source_id",source_id},{"source_thread",std::to_string(worker)},
                {"target_thread",std::to_string(waiter)},{"source_ns",wake->stamp},{"target_ns",wake->stamp},
                {"wait_state",wait_state},{"source_line",line},{"label",label},
                {"source_anchor_status","unavailable"},{"target_anchor_status","unavailable"}};
            for(const auto& track:value_array(member(preview,"tracks")))if(value_text(member(track,"kind"))=="state") {
                const I tid=value_int(member(track,"thread_id"),0);
                for(const auto& event:value_array(member(track,"events"))) {
                    const I a=value_int(member(event,"start_ns"),0),b=value_int(member(event,"end_ns"),0);
                    if(tid==worker&&value_text(member(event,"name"))=="running"&&a<=wake->stamp&&wake->stamp<=b) {
                        edge["source_event_id"]=member(event,"id");edge["source_anchor_status"]="observed";
                    }
                    if(tid==waiter&&value_text(member(event,"name"))==wait_state&&a<wake->stamp&&b==wake->stamp) {
                        edge["target_event_id"]=member(event,"id");edge["target_anchor_status"]="observed";
                    }
                }
            }
            auto& relations=preview["relations"].items();
            if(std::none_of(relations.begin(),relations.end(),[&](const Value& row){return value_text(member(row,"id"))==id;}))relations.push_back(std::move(edge));
            auto& ids=selection["relation_ids"].items();if(std::none_of(ids.begin(),ids.end(),[&](const Value& row){return value_text(row)==id;}))ids.emplace_back(id);
            auto& refs=cause["trace_relation_refs"];if(refs.null())refs=Array{};
            refs.push(Object{{"id",id},{"kind","wakeup"},{"source_id",source_id},{"source_thread",std::to_string(worker)},{"target_thread",std::to_string(waiter)}});
        };
        for(const auto& owner:value_array(member(cause,"lock_owners"))) {
            if(value_text(member(owner,"activity_status"))!="observed"||value_text(member(owner,"owner_source"))!="wakeup_edge")continue;
            const I waiter=value_int(member(owner,"waiting_thread_id"),-1),worker=value_int(member(owner,"thread_id"),-1);
            const I line=value_int(member(owner,"wake_source_line"),0);if(waiter<=0||worker<=0||line<=0)continue;
            const auto& wakes=store.wake_rows(waiter);
            const auto wake=std::find_if(wakes.begin(),wakes.end(),[&](const facts::Wake& row){return row.line()==line&&row.waker()==worker&&row.kind!=2;});
            if(wake!=wakes.end())bind_wake(waiter,&*wake,"锁等待结束处的实际唤醒，不能据此确认持锁者");
        }
        const auto& detail=member(cause,"investigation_detail");
        const auto& parent=member(cause,"investigation_parent");
        const bool dependency=value_text(member(parent,"family"))=="wakeup_dependency"&&!member(parent,"intervals").null();
        const I worker=worker_tid(parent,detail);if(worker<=0)continue;
        const bool sleep_chain=value_text(member(parent,"family"))=="sleep_wakeup_dependency";
        if(sleep_chain&&value_text(member(cause,"impact_admission"))!="admitted")continue;
        if(dependency) {
            if(const auto* name=store.thread_name(worker))cause["investigation_parent"]["worker_name"]=*name;
            const I waiter=value_int(member(parent,"waiting_thread_id"),-1);
            if(waiter>0)for(const auto& span:value_array(member(parent,"intervals"))) {
                const I end=value_int(member(span,"end_ns"),-1);
                const auto& wakes=store.wake_rows(waiter);
                auto it=std::lower_bound(wakes.begin(),wakes.end(),end,[](const facts::Wake& row,I time){return row.stamp<time;});
                for(;it!=wakes.end()&&it->stamp==end;++it)
                    if(it->waker()==worker&&it->kind!=2)bind_wake(waiter,&*it,"依赖线程在等待结束处唤醒等待方");
            }
        }
        const auto& verdict=sleep_chain?member(detail,"worker_root_cause"):cause;
        const auto state=value_text(member(verdict,"scheduler_state"));
        Array refs;
        for(const auto& track:value_array(member(preview,"tracks")))if(value_int(member(track,"thread_id"),0)==worker&&value_text(member(track,"kind"))=="state")
            for(const auto& event:value_array(member(track,"events")))if(value_text(member(event,"name"))==state)
                for(const auto& span:value_array(member(detail,"intervals"))) {
                    const I a=std::max(value_int(member(event,"start_ns"),0),value_int(member(span,"start_ns"),0)),b=std::min(value_int(member(event,"end_ns"),0),value_int(member(span,"end_ns"),0));
                    if(a<b)refs.emplace_back(Object{{"id",member(event,"id")},{"source_id",source_id},{"thread_id",worker},{"refkind",member(event,"refkind")},{"start_ns",a},{"end_ns",b}});
                }
        cause["trace_event_refs"]=std::move(refs);
        const I sent=value_int(member(detail,"sent_ns"),-1),received=value_int(member(detail,"received_ns"),-1);
        if(value_text(member(parent,"family"))=="ipc"&&sent>=window.start_ns&&received>=sent&&received<window.end_ns) {
            const auto id="ipc-request:"+value_text(member(detail,"id"));const I waiter=value_int(member(cause,"waiting_thread_id"),window.tid);
            auto& relations=preview["relations"].items();
            if(std::none_of(relations.begin(),relations.end(),[&](const Value& r){return value_text(member(r,"id"))==id;}))relations.emplace_back(Object{
                {"id",id},{"kind","ipc"},{"source_id",source_id},{"source_thread",std::to_string(waiter)},{"target_thread",std::to_string(worker)},
                {"source_ns",sent},{"target_ns",received},{"source_event_id",Value()},{"target_event_id",Value()},
                {"source_anchor_status","lifecycle_endpoint"},{"target_anchor_status","lifecycle_endpoint"},
                {"label","同一同步IPC请求：发送→服务端接收（不等于唤醒）"},{"evidence_refs",member(detail,"evidence_refs")}});
            auto& ids=selection["relation_ids"].items();if(std::none_of(ids.begin(),ids.end(),[&](const Value& r){return value_text(r)==id;}))ids.emplace_back(id);
            cause["trace_relation_refs"]=Array{Value(Object{{"id",id},{"kind","ipc"},{"source_id",source_id},{"source_thread",std::to_string(waiter)},{"target_thread",std::to_string(worker)}})};
        }
    }
    I count=0;for(const auto& track:value_array(member(preview,"tracks")))count+=I(value_array(member(track,"events")).size());preview["event_count"]=count;
    if(std::holds_alternative<Object>(finding["result"].data))finding["result"]["frame_trace_window"]=preview;
}

void refresh_published_previews(const SourceSet& sources,Value& findings,const ControlView& control) {
    for(auto& finding:findings.items()) {
        check_cancel(control);
        if(value_bool(member(finding,"frame_result_complete")))continue;
        if(!member(finding,"_card_preview").null()) {
            publish_card_preview(sources,finding,control);
            if(!member(finding,"frame_components").null())
                for(auto& component:finding["frame_components"].items())
                    publish_card_preview(sources,component["finding"],control);
        }
        refresh_lifecycle_worker_preview(sources,finding,control);
        // Direct cards publish the final preview with the other envelope
        // fields after per-frame compaction, including any sparse paths below.
        const bool sparse=std::any_of(value_array(member(finding,"native_frame_explanations")).begin(),
            value_array(member(finding,"native_frame_explanations")).end(),[](const Value& cause){
                return value_text(member(cause,"root_cause_id")).rfind("sparse_blocker_running_",0)==0;
            });
        if(value_text(member(finding,"analysis_purpose"))!="startup"&&!sparse)continue;
        const auto source_id=value_text(member(finding,"source_id"));
        const auto source=std::find_if(sources.entries.begin(),sources.entries.end(),[&](const SourceEntry& row){
            return value_text(member(row.descriptor,"source_id"))==source_id;
        });
        if(source==sources.entries.end())continue;
        auto& preview=finding["frame_trace_window"];
        if(value_text(member(preview,"schema"))!="native-frame-preview-facts/1")continue;
        ScopeDescriptor scope;scope.tid=value_int(member(finding,"thread_id"),-1);
        scope.start_ns=value_int(member(preview,"start_ns"),-1);scope.end_ns=value_int(member(preview,"end_ns"),-1);
        if(scope.tid<=0||scope.start_ns<0||scope.end_ns<=scope.start_ns)continue;
        const auto graph=conclusion_preview_graph(finding,scope.tid,control);
        if(value_array(member(graph,"edges")).empty())continue;
        const auto lease=sources.acquire(std::size_t(source-sources.entries.begin()));
        if(!lease.store)continue;
        const auto extra=frame_preview(*lease.store,scope,Array{}, {},graph,control,
            std::numeric_limits<std::size_t>::max(),nullptr,source_id);
        std::set<I> existing_threads;
        for(const auto& track:value_array(member(preview,"tracks")))
            existing_threads.insert(value_int(member(track,"thread_id"),-1));
        for(const auto& track:value_array(member(extra,"tracks")))
            if(!existing_threads.count(value_int(member(track,"thread_id"),-1)))
                preview["tracks"].items().push_back(track);
        std::set<std::string> relations;
        for(const auto& edge:value_array(member(preview,"relations")))relations.insert(value_text(member(edge,"id")));
        for(const auto& original:value_array(member(extra,"relations"))) {
            if(!relations.insert(value_text(member(original,"id"))).second) {
                for(auto& saved:preview["relations"].items())if(value_text(member(saved,"id"))==value_text(member(original,"id")))
                    for(const auto& id:value_array(member(original,"root_decision_ids")))bind_preview_root(saved,value_text(id));
                continue;
            }
            auto edge=original;
            for(const auto* side:{"source","target"}) {
                const std::string id_key=std::string(side)+"_event_id",status_key=std::string(side)+"_anchor_status";
                const auto tid=value_text(member(edge,(std::string(side)+"_thread").c_str()));
                const auto original_id=value_text(member(edge,id_key.c_str()));
                const Value* anchor=nullptr;
                for(const auto& track:value_array(member(extra,"tracks")))if(value_text(member(track,"thread_key"))==tid)
                    for(const auto& event:value_array(member(track,"events")))
                        if(value_text(member(event,"id"))==original_id)anchor=&event;
                bool matched=false;
                if(anchor)for(const auto& track:value_array(member(preview,"tracks")))
                    if(value_text(member(track,"thread_key"))==tid&&value_text(member(track,"kind"))=="state")
                        for(const auto& event:value_array(member(track,"events")))
                            if(member(event,"start_ns").json()==member(*anchor,"start_ns").json()&&
                                    member(event,"end_ns").json()==member(*anchor,"end_ns").json()&&
                                    member(event,"name").json()==member(*anchor,"name").json()) {
                                edge[id_key]=member(event,"id");matched=true;break;
                            }
                if(!matched){edge[id_key]=Value();edge[status_key]="unavailable";}
            }
            preview["relations"].items().push_back(std::move(edge));
        }
        auto& selection=preview["preview_selection"];
        std::set<I> fixed,causal;
        for(const auto& tid:value_array(member(selection,"fixed_thread_ids")))fixed.insert(value_int(tid,-1));
        for(const auto& tid:value_array(member(selection,"causal_thread_ids")))causal.insert(value_int(tid,-1));
        for(const auto& tid:value_array(member(member(extra,"preview_selection"),"causal_thread_ids")))
            if(!fixed.count(value_int(tid,-1)))causal.insert(value_int(tid,-1));
        Array causal_ids,relation_ids;
        for(const I tid:causal)causal_ids.emplace_back(tid);
        for(const auto& id:relations)relation_ids.emplace_back(id);
        selection["causal_thread_ids"]=std::move(causal_ids);selection["relation_ids"]=std::move(relation_ids);
        preview["truncated"]=value_bool(member(preview,"truncated"))||value_bool(member(extra,"truncated"));
        preview["relations_truncated"]=value_bool(member(preview,"relations_truncated"))||value_bool(member(extra,"relations_truncated"));
        preview["coverage_complete"]=value_bool(member(preview,"coverage_complete"))&&value_bool(member(extra,"coverage_complete"));
        for(const auto& edge:value_array(member(preview,"relations")))
            if(value_text(member(edge,"source_anchor_status"))!="observed"||value_text(member(edge,"target_anchor_status"))!="observed")
                preview["coverage_complete"]=false;
        if(!value_bool(member(preview,"coverage_complete")))preview["status"]="partial";
        I count=0;for(const auto& track:value_array(member(preview,"tracks")))count+=I(value_array(member(track,"events")).size());
        preview["event_count"]=count;
        if(std::holds_alternative<Object>(finding["result"].data))
            finding["result"]["frame_trace_window"]=preview;
    }
}

void refresh_fence_window_contributions(InvestigationResults& investigation,const ScopePlan& plan) {
    investigation.display_evidence["fence_window_contributions"]=fence_contribution_receipts(plan,investigation);
}

static void project_frame_mechanism_tags(Value& finding,const SourceEntry& source,
        const ScopeDescriptor& scope,ScopeQueryPort& query) {
    if(member(finding,"metric_kind").text()!="jank")return;
    if(auto* native=dynamic_cast<UnitQueryPort*>(&query)) {
        auto tags=native->frame_mechanism_tags(scope,source,finding);
        if(!tags.items().empty())finding["special_frame_tags"]=std::move(tags);
    }
}

static Value short_fence_scope_finding(const SourceEntry& source,const ScopeDescriptor& scope,
        const ScopeEvidence& measured,const Value& comparison,ScopeQueryPort& query,const ControlView& control) {
    const auto& wrapped=member(scope.observation,"metric");
    const auto& metric=std::holds_alternative<Object>(wrapped.data)?wrapped:scope.observation;
    const auto observation=member(scope.observation,"observation_id").null()?
        member(scope.observation,"id"):member(scope.observation,"observation_id");
    Object states;for(std::size_t state=0;state<kStateNames.size();++state)
        states[kStateNames[state]]=measured.states_ns[state];
    // Short Fence observations use window submission rules, not frame roots.
    Value primary=Value::object();
    Value finding=Object{{"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"start_time_us",scope.start_ns/1000},
        {"end_time_us",scope.end_ns/1000},{"frame_start_ns",scope.start_ns},{"frame_end_ns",scope.end_ns},
        {"duration_ns",scope.end_ns-scope.start_ns},{"states_ns",Value(std::move(states))},
        {"unknown_ns",measured.unknown_ns},{"observation_id",observation},
        {"source_id",source.descriptor.at("source_id")},{"side",source.descriptor.at("side")},
        {"trace_id",member(scope.observation,"trace_id").null()?member(source.descriptor,"trace_id"):
            member(scope.observation,"trace_id")},
        {"scope_identity",scope_identity(scope)},{"analysis_depth","window"},
        {"query_profile",member(measured.metadata,"profile")},{"analysis_status","measured"},
        {"mechanism_check_complete",false},
        {"analysis_purpose",scope.purpose=="jank"?Value("frame_root_cause"):Value(scope.purpose)},
        {"query_coverage",member(measured.metadata,"coverage")},
        {"functions",compact_function_groups(measured)},{"grouping_call_structure",grouping_call_structure(measured)},
        {"primary_conclusion",primary},{"hypotheses",Array{}},{"validation_hypotheses",Array{}},
        {"decision_ids",Array{}},{"confirmed_impact_ns",Value()},{"causal_claim",false},
        {"investigation_plan",Object{{"profile","window"},
            {"reason","short_frames_use_window_submission_rules"},
            {"fact_families",member(measured.metadata,"fact_families")}}},
        {"comparison",comparison}};
    for(const auto* key:{"metric_kind","metric_id","count","scope","sample_id","metric_definition_id","definition_revision"})
        finding[key]=member(metric,key);
    for(const auto* key:{"operation_alignment","thread_selection","normalized_function","top_function"})
        if(!member(scope.observation,key).null())finding[key]=member(scope.observation,key);
    Value selection=Object{{"observation_id",observation},{"thread_id",scope.tid},
        {"source_id",source.descriptor.at("source_id")},{"side",source.descriptor.at("side")},
        {"metric_kind",member(metric,"metric_kind")},{"purpose",scope.purpose},
        {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"selected",value_text(source.descriptor.at("side"))=="target"&&
            value_text(member(metric,"metric_kind"))=="jank"&&value_int(member(metric,"count"),0)>0}};
    finding["selection"]=std::move(selection);
    project_saved_content(finding,scope.observation,source,control);
    const auto ranges=exact_ranges(measured,scope);
    const auto* name=source.store->thread_name(scope.tid);
    Array tracks;
    tracks.emplace_back(Object{{"thread_id",scope.tid},{"thread_role",scope.frame_links.empty()?"thread":"main"},
        {"thread_key","native-thread:"+std::to_string(scope.tid)},
        {"thread_name",name?Value(*name):Value()},{"scope_ranges",member(measured.metadata,"ranges")},
        {"coverage",member(measured.metadata,"coverage")}});
    tracks.back()["states"]=exact_state_timeline(*source.store,scope,ranges,control);
    Array links;for(const auto& link:scope.frame_links)links.emplace_back(Object{{"thread_id",link.tid},
        {"frame_identity",link.frame_identity},{"start_ns",link.start_ns},{"end_ns",link.end_ns},{"role",link.role}});
    finding["frame_timeline"]=Object{{"status",scope.frame_links.empty()?"scope_only":"frame_linked"},
        {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},{"frame_links",links}};
    std::shared_ptr<const ScopeEvidence> borrowed(&measured,[](const ScopeEvidence*){});
    std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>> participants{{scope,borrowed}};
    WindowPreviewSeeds content_seeds;
    const auto content_audit=append_saved_content_preview_participants(source,scope,query,tracks,participants,content_seeds,control);
    append_rs_cycle_preview(source,scope,query,tracks,participants,control);
    finding["frame_trace_window"]=frame_preview(*source.store,scope,tracks,participants,Value(),control,
        content_audit.null()?std::numeric_limits<std::size_t>::max():8,content_audit.null()?nullptr:&content_seeds,value_text(source.descriptor.at("source_id")));
    if(!content_audit.null()) {
        auto& preview=finding["frame_trace_window"];qualify_preview_source(preview,value_text(source.descriptor.at("source_id")));
        preview["content_preview_audit"]=content_audit;preview["threads_truncated"]=content_seeds.threads_truncated;
        preview["truncated"]=content_seeds.threads_truncated||value_bool(preview.at("truncated"));
    }
    finding["frame_trace_window"]["status"]=value_bool(member(member(measured.metadata,"coverage"),"complete"),false)&&
        value_bool(finding["frame_trace_window"].at("coverage_complete"),false)&&
        !value_bool(finding["frame_trace_window"].at("truncated"),false)&&
        !value_bool(finding["frame_trace_window"].at("relations_truncated"),false)?"complete":"partial";
    finding["frame_trace_window"]["frame_links"]=std::move(links);
    finding["source_status"]=Object{{"status",source.descriptor.at("status")},
        {"source_id",source.descriptor.at("source_id")},{"side",source.descriptor.at("side")},
        {"source_snapshot",Object{{"source_id",source.descriptor.at("source_id")},
            {"sha256",source.descriptor.at("sha256")}}},{"diagnostics",source.diagnostics}};
    finding["continuation"]=candidate_continuation(finding);
    return finding;
}

static Value unavailable_frame_finding(const SourceEntry& source,const ScopeDescriptor& scope) {
    const auto& wrapped=member(scope.observation,"metric");
    const auto& metric=std::holds_alternative<Object>(wrapped.data)?wrapped:scope.observation;
    Value finding=Object{{"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
        {"scope_identity",scope_identity(scope)},{"observation_id",member(scope.observation,"observation_id")},
        {"source_id",source.descriptor.at("source_id")},{"side",source.descriptor.at("side")},
        {"trace_id",member(scope.observation,"trace_id")},{"duration_ns",Value()},
        {"analysis_status","unassessed"},{"analysis_depth","shallow"},{"mechanism_check_complete",false},
        {"analysis_purpose","frame_root_cause"},{"states_ns",Object{}},{"unknown_ns",Value()},
        {"functions",Array{}},{"hypotheses",Array{}},{"validation_hypotheses",Array{}},
        {"decision_ids",Array{}},{"confirmed_impact_ns",Value()},{"causal_claim",false},
        {"primary_conclusion",Object{{"mechanism","unknown"},{"root_cause_id","unknown"},
            {"status","insufficient"},{"reason","frame_window_unavailable"},{"impact_ns",Value()}}},
        {"query_coverage",Object{{"status","unavailable"},{"complete",false},{"reason","frame_window_unavailable"}}}};
    for(const auto* key:{"metric_kind","metric_id","count","scope","sample_id","metric_definition_id","definition_revision"})
        finding[key]=member(metric,key);
    finding["selection"]=Object{{"observation_id",finding.at("observation_id")},{"thread_id",scope.tid},
        {"source_id",source.descriptor.at("source_id")},{"side",source.descriptor.at("side")},
        {"metric_kind",member(metric,"metric_kind")},{"purpose",scope.purpose},
        {"selected",value_text(source.descriptor.at("side"))=="target"&&value_int(member(metric,"count"),0)>0}};
    return finding;
}

// Continuation allowances belong to a query identity, not to a unit-wide
// counter. Give each source only its existing ledger rows; never duplicate a
// grant or share a mutable Value between workers. Unknown rows stay untouched.
bool source_budgets(const SourceSet& sources,const ScopePlan& plan,
        const std::vector<ScopeLane>& lanes,Value& budget,std::vector<Value>& output,bool transfer=false) {
    if(!std::holds_alternative<Object>(budget.data))return false;
    const auto& ledger=member(budget,"native_dependency_continuation");
    const auto& queries=member(ledger,"queries");
    if((!ledger.null()&&!std::holds_alternative<Object>(ledger.data))||
       (!queries.null()&&!std::holds_alternative<Object>(queries.data)))return false;
    std::map<std::string,std::size_t> owners;
    for(std::size_t lane=0;lane<lanes.size();++lane) {
        const auto index=plan.scopes[lanes[lane].front()].source_index;
        if(index>=sources.entries.size())return false;
        const auto& descriptor=sources.entries[index].descriptor;
        auto snapshot=member(descriptor,"dependency_source_snapshot");
        if(!std::holds_alternative<Object>(snapshot.data))snapshot=Object{
            {"source_id",member(descriptor,"source_id")},{"sha256",member(descriptor,"sha256")}};
        if(!owners.emplace(snapshot.json(),lane).second)return false;
    }
    Object base;
    for(const auto& field:std::get<Object>(budget.data)) {
        if(field.first!="native_dependency_continuation")base.emplace(field);
        else {
            Object fields;
            if(const auto* object=std::get_if<Object>(&field.second.data))
                for(const auto& entry:*object)if(entry.first!="queries")fields.emplace(entry);
            base.emplace(field.first,std::move(fields));
        }
    }
    output.assign(lanes.size(),Value(base));
    const auto* rows=std::get_if<Object>(&queries.data);
    if(!rows)return true;
    // Finish validation before transferring any rows: the serial path must
    // still see the entire ledger if a supplied identity fails validation.
    for(const auto& row:*rows) {
        // An unrecognized/corrupt ledger must take the original validation
        // path, never lose its cached policy/grant checks through sharding.
        const auto& identity=member(row.second,"query_identity");
        if(!std::holds_alternative<Object>(identity.data)||
                value_text(member(row.second,"query_json"))!=identity.json())return false;
    }
    for(auto& row:std::get<Object>(budget["native_dependency_continuation"]["queries"].data)) {
        const auto found=owners.find(member(member(row.second,"query_identity"),"source_snapshot").json());
        if(found!=owners.end()) {
            auto& lane_ledger=output[found->second]["native_dependency_continuation"];
            if(lane_ledger.null())lane_ledger=Object{};
            auto& lane_queries=lane_ledger["queries"];
            if(lane_queries.null())lane_queries=Object{};
            if(transfer)lane_queries[row.first]=std::exchange(row.second,Value{});
            else lane_queries[row.first]=row.second;
        }
    }
    return true;
}
void merge_source_budget(Value& budget,Value& source) {
    auto& ledger=source["native_dependency_continuation"];
    const auto* fields=std::get_if<Object>(&ledger.data);
    if(!fields)return;
    const auto found=fields->find("queries");
    if(found==fields->end())return;
    auto* rows=std::get_if<Object>(&ledger["queries"].data);
    if(!rows)return;
    auto& target_ledger=budget["native_dependency_continuation"];
    if(target_ledger.null())target_ledger=Object{};
    auto& target_queries=target_ledger["queries"];
    if(target_queries.null())target_queries=Object{};
    for(auto& row:*rows) {
        auto& target=target_queries[row.first];
        if(!target.null()&&member(target,"query_json").json()!=member(row.second,"query_json").json())
            throw std::invalid_argument("dependency query fingerprint collision");
        target=std::move(row.second);
    }
}
struct ScopeInvestigationRows {
    Array findings,decisions,receipts,diagnostics;
    Object dependency_queries;
    I completed_count=0;
};

static const Value& reverse_matches(const ComparisonPlan& plan) {
    return member(member(plan.contract,"frame_matching"),"reverse_by_observation");
}

static bool comparable_normal_frame(const Value& match) {
    return value_text(member(match,"status"))=="baseline_normal";
}

// Nested investigations return selected evidence to one parent. Only a
// top-level investigation publishes its own candidates and optimizations.
enum class InvestigationUse { root,render,deferred_render,context,card_context,lock_owner };
struct PromotedRoot {
    const std::string& observation;
    std::size_t index;
    const std::shared_ptr<const ScopeEvidence>& measurement;
};
static InvestigationResults investigate_scopes_impl(const SourceSet& sources,const ScopePlan& plan,
        const EvidenceSet& evidence,const ComparisonPlan& comparison,ScopeQueryPort& query,
        const Value& requested_policy,Value& budget_state,const ControlView& control,
        const std::string& requested_profile,const PromotedRoot* promotion=nullptr,
        bool comparison_component=false,bool frame_participant=false,InvestigationUse use=InvestigationUse::root) {
    const ScopeDescriptor* type_scope=nullptr;
    const char* type_stage="initialization";
    try {
    InvestigationResults result;Array findings,decisions,receipts,diagnostics;
    facts::reserve_value_append(findings,plan.scopes.size());
    // This is a transport choice, not part of a saved verdict or a replay
    // fingerprint. Nested components receive only the original analysis policy.
    const bool page_scheduler=value_bool(member(member(requested_policy,"_native_execution"),"page_scheduler"));
    Value calculation_policy;
    if(page_scheduler) {
        calculation_policy=requested_policy;
        std::get<Object>(calculation_policy["_native_execution"].data).erase("page_scheduler");
    }
    const auto& analysis_policy=page_scheduler?calculation_policy:requested_policy;
    const auto query_budget=resolved_query_budget(analysis_policy);
    const bool compact_frequencies=value_bool(member(member(analysis_policy,"_native_execution"),"frame_cards_only"));
    const bool direct_cards=value_bool(member(member(analysis_policy,"_native_execution"),"direct_cards"));
    // These parents extract a fixed subset of fields. They still consume
    // raw functions, worker graphs, IO and Buffer evidence, never a separate
    // context preview or its aggregate function groups.
    const bool evidence_only=use==InvestigationUse::card_context||use==InvestigationUse::lock_owner;
    const auto has_frontier=[](const Value& root) {
        std::vector<const Value*> pending{&root};
        while(!pending.empty()) {
            const auto* current=pending.back();pending.pop_back();
            if(std::holds_alternative<Object>(current->data)&&
                    (!value_array(current->at("frontier")).empty()||
                     value_text(current->at("status"))=="budget_exhausted"))return true;
            if(const auto* fields=std::get_if<Object>(&current->data))
                for(const auto& field:*fields)pending.push_back(&field.second);
            else if(const auto* rows=std::get_if<Array>(&current->data))
                for(const auto& row:*rows)pending.push_back(&row);
        }
        return false;
    };
    Object dependency_queries;
    std::map<std::string,const Value*> completed_frames;
    I completed_count=0;
    for(const auto& saved:value_array(
            member(member(analysis_policy,"_native_execution"),"completed_frame_results"))) {
        const auto id=value_text(saved.at("observation_id"));
        if(id.empty()||!completed_frames.emplace(id,&saved).second)
            throw std::invalid_argument("invalid completed frame identity");
    }
    if(evidence.scopes.size()!=plan.scopes.size())throw std::invalid_argument("evidence set does not align with scope plan");
    // A promotion replaces one slot, also when the same slot is referenced
    // by a comparison. Other scopes and additional requests remain borrowed.
    const auto measurement_at=[&](std::size_t index)->const std::shared_ptr<const ScopeEvidence>& {
        return promotion&&promotion->index==index?promotion->measurement:evidence.scopes[index];
    };
    const auto& source_failures=value_array(plan.diagnostics.at("source_failures"));
    if(!source_failures.empty())diagnostics.emplace_back(Object{{"status","insufficient"},
        {"reason","one_or_more_trace_sources_are_unavailable"},{"count",I(source_failures.size())}});
    if(value_text(evidence.diagnostics.at("status"))=="partial")
        diagnostics.emplace_back(Object{{"status","insufficient"},
            {"reason","scope_measurement_set_is_partial"},{"measurement_diagnostics",evidence.diagnostics}});
    for(const auto& materialized:evidence.additional) {
        check_cancel(control);
        const auto& extra=materialized.evidence;
        if(!extra) {
            diagnostics.emplace_back(Object{{"status","insufficient"},
                {"reason","additional_evidence_request_source_unavailable"}});continue;
        }
    }
    const bool can_parallel=requested_profile.empty()&&!frame_participant&&
        control.workers>1&&dynamic_cast<UnitQueryPort*>(&query);
    auto lanes=scope_lanes(plan,can_parallel);
    std::vector<Value> budgets;
    const bool parallel=can_parallel&&lanes.size()>1&&source_budgets(sources,plan,lanes,budget_state,budgets);
    if(!parallel)lanes=scope_lanes(plan,false);
    std::vector<ScopeInvestigationRows> rows(plan.scopes.size());
    ProgressItems progress(control.execution_progress,"scope_investigation","scopes",plan.scopes.size());
    std::size_t published_count=0;
    auto worker_control=control;
    if(parallel)worker_control.execution_progress=nullptr;
    const auto investigate=[&](std::size_t lane,Value& budget_state,const ControlView& control) {
      const ScopeDescriptor* type_scope=nullptr;
      const char* type_stage="scope_entry";
      try {
      for(const auto i:lanes[lane]) {
        std::optional<ProgressItems::Item> completed;
        if(!parallel)completed.emplace(progress,i+1);
        auto& findings=rows[i].findings;auto& decisions=rows[i].decisions;
        auto& receipts=rows[i].receipts;auto& diagnostics=rows[i].diagnostics;
        auto& dependency_queries=rows[i].dependency_queries;
        auto& completed_count=rows[i].completed_count;
        check_cancel(control);const auto& scope=plan.scopes[i];
        type_scope=&plan.scopes[i];type_stage="scope_entry";
        const auto current_id=value_text(member(scope.observation,"observation_id").null()?
            member(scope.observation,"id"):member(scope.observation,"observation_id"));
        if(promotion&&current_id!=promotion->observation)continue;
        if(scope.source_index>=sources.entries.size())throw std::invalid_argument("scope source index is out of range");
        const auto& source=sources.acquire(scope.source_index);
        // Scope observations are frozen authorization identities. Store-local
        // call indices are rebound only in preview/output evidence copies.
        auto measured=measurement_at(i);
        if(const auto cached=completed_frames.find(current_id);requested_profile.empty()&&cached!=completed_frames.end()) {
            const auto& saved=*cached->second;
            if(!value_bool(saved.at("frame_result_complete"))||
               saved.at("completion_analysis_fingerprint").text()!=analysis_policy.at("_native_execution").at("analysis_fingerprint").text()||
               saved.at("completion_source_sha256").text()!=source.descriptor.at("sha256").text()||
               saved.at("source_id").text()!=source.descriptor.at("source_id").text()||
               saved.at("side").text()!=source.descriptor.at("side").text()||
               saved.at("thread_id").integer()!=scope.tid||saved.at("start_ns").integer()!=scope.start_ns||
               saved.at("end_ns").integer()!=scope.end_ns)
                throw std::invalid_argument("completed frame differs from frozen source/range");
            auto restored=saved;
            restored["scope_identity"]=Object{{"ordinal",I(i)},{"source_index",I(scope.source_index)},
                {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
                {"observation",scope.observation}};
            if(saved.at("schema").text()=="completed-frame-token/1"&&saved.at("side").text()=="baseline"&&measured&&source.store) {
                // A partial run can need this baseline's measurements for a
                // new target. Re-query immutable facts, never its saved root
                // decision or a discarded investigation/checkpoint graph.
                Value witness=saved;
                const auto& wrapped=member(scope.observation,"metric");
                witness["scope"]=member(std::holds_alternative<Object>(wrapped.data)?wrapped:scope.observation,"scope");
                auto base=measured;
                JointFrameEvidence joined;
                if(saved.at("metric_kind").text()=="jank") {
                    joined=query_joint_frame_evidence(source,scope,measured,query,control,"all");
                    if(joined.ready)base=joined.main_evidence;
                }
                auto work=frame_work_facts(*source.store,scope,*base,control);
                for(const auto& part:joined.components) {
                    auto part_work=frame_work_facts(*source.store,part.scope,*part.evidence,control);
                    if(work.at("associated_render_functions").null())work["associated_render_functions"]=Array{};
                    facts::reserve_value_append(work["associated_render_functions"].items(),part_work.at("functions").items().size());
                    for(auto& fn:part_work["functions"].items()) {
                        fn["association"]="vsync_linked_render_thread";
                        work["associated_render_functions"].push(std::move(fn));
                    }
                }
                bool lifecycle_available=false;
                const auto incarnations=scope_lifecycle_evidence(*source.store,scope,lifecycle_available).size();
                if(saved.at("metric_kind").text()=="jank"&&incarnations<=1) {
                    Array gaps;
                    const auto context=query_aosp_frame_context(source,scope,*measured,query,control,"all",analysis_policy,gaps);
                    for(const auto& part:context) {
                        auto part_work=frame_work_facts(*source.store,part.scope,*part.evidence,control);
                        const char* field=part.thread_id==scope.tid?"associated_pre_frame_functions":"associated_render_functions";
                        if(work.at(field).null())work[field]=Array{};
                        facts::reserve_value_append(work[field].items(),part_work.at("functions").items().size());
                        for(auto& fn:part_work["functions"].items()) {
                            fn["association"]=part.thread_id==scope.tid?"preceding_application_frame":"vsync_linked_render_thread";
                            fn["evidence_scope"]="aosp_frame_context";
                            fn["context_start_ns"]=part.scope.start_ns;fn["context_end_ns"]=part.scope.end_ns;
                            work[field].push(std::move(fn));
                        }
                    }
                }
                witness["native_frame_work_facts"]=std::move(work);
                restored["completed_comparison_facts"]=completed_comparison_facts(witness);
            }
            findings.push_back(std::move(restored));
            for(const auto& row:value_array(saved.at("hypotheses")))decisions.push_back(row);
            for(const auto& row:value_array(saved.at("completed_evidence_checks")))receipts.push_back(row);
            ++completed_count;
            continue;
        }
        if(value_text(member(scope.observation,"frame_window_status"))=="unavailable") {
            findings.push_back(unavailable_frame_finding(source,scope));continue;
        }
        if(!measured||!source.store) {
            diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                {"status","insufficient"},{"reason","source_or_scope_evidence_unavailable"}});continue;
        }
        const auto* store=source.store;
        if(!std::accumulate(measured->states_ns.begin(),measured->states_ns.end(),measured->unknown_ns)) {
            diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                {"status","insufficient"},{"reason","scheduler_facts_missing"}});continue;
        }
        if(value_text(member(planned_frame_decision(scope),"kind"))=="short_frames") {
            type_stage="short_fence_observation_projection";
            Value paired=Value::object();
            for(const auto& item:comparison.items)if(item.target_scope==i){paired=item.comparison;break;}
            auto finding=short_fence_scope_finding(source,scope,*measured,paired,query,control);
            project_frame_mechanism_tags(finding,source,scope,query);
            findings.push_back(std::move(finding));
            continue;
        }
        std::string effective_profile=requested_profile;
        // Root janks always receive the shared deep investigation. Explicit
        // narrow profiles still belong to dependency/reference queries.
        // Unlabelled candidates authorize only the shallow facts already
        // queried. A later explicit deep request still promotes them normally.
        if(effective_profile.empty())effective_profile=scope.purpose=="basic_investigation"&&
            value_text(member(scope.observation,"analysis_depth"))=="shallow"?"shallow":"all";
        type_stage="query_joint_frame_evidence";
        auto joint=query_joint_frame_evidence(source,scope,measured,query,control,effective_profile);
        const bool unified_frame=(joint.ready||joint.status=="main_only")&&!perfsage::unit::startup_impact(scope);
        const bool joint_measurement=unified_frame||frame_participant;
        const auto display_evidence=measured;
        if(joint.ready)measured=joint.main_evidence;
        // The main decision query excludes only confirmed delegated Sleep;
        // reuse its exact factual ranges for dependency investigation too.
        const auto& wait_evidence=*measured;
        std::vector<I> calls=copy_column(measured->calls);
        std::vector<I> call_states=copy_column(measured->call_states);
        std::vector<std::string> names=copy_column(measured->names);
        const auto exact=exact_ranges(*measured,scope);
        const auto& wait_exact=exact;
        const auto runnable=measured->states_ns[1];
        type_stage="evidence_packet";
        auto packet=std::make_shared<perfsage::analysis::EvidencePacket>(*store,scope.tid,scope.start_ns,
            scope.end_ns,calls,names,call_states,runnable,exact,true,control.cancelled,
            io_source_index(query,scope.source_index),
            perfsage::analysis::priority_direction(source.descriptor.at("priority_semantics").text()),query_budget.minimum_sleep_ns);

        type_stage="kernel_inputs";
        const auto& policy=analysis_policy;
        const bool startup_objective=perfsage::unit::startup_impact(scope);
        const double function_minimum=startup_objective?double(perfsage::unit::startup_impact_minimum_ns)/1e6:value_number(policy.at("function_load_min_duration_ms"),1.0);
        const double function_ratio=startup_objective?0.0:value_number(policy.at("function_load_min_running_ratio"),.10);
        if(!std::isfinite(function_minimum)||function_minimum<0||!std::isfinite(function_ratio)||function_ratio<0)
            throw std::invalid_argument("invalid native function-load policy");
        std::vector<I> lexical(names.size());std::iota(lexical.begin(),lexical.end(),I(0));
        std::stable_sort(lexical.begin(),lexical.end(),[&](I a,I b){return names[std::size_t(a)]<names[std::size_t(b)];});
        std::vector<I> ranks(names.size());for(std::size_t j=0;j<lexical.size();++j)ranks[std::size_t(lexical[j])]=I(j);
        std::vector<double> deltas(names.size()*2,0.0);
        const auto min_duration=checked_ns(function_minimum,"function-load minimum");
        (void)min_duration;
        bool paired=false;std::vector<I> state_deltas(5,0);
        std::vector<FunctionDelta> scope_deltas;
        std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>> baseline_views;
        for(const auto& item:comparison.items)if(item.target_scope==i){
            const auto status=value_text(item.comparison.at("status"));
            // A target-only run has no delta to validate. Missing optional
            // comparison data must not downgrade complete local measurement.
            if(status=="single_dataset")break;
            const auto measurement_status=value_text(item.comparison.at("measurement_status"));
            const auto measurement_coverage=value_text(item.comparison.at("measurement_coverage"));
            const auto& baseline_ids=value_array(item.comparison.at("baseline_observation_ids"));
            for(const auto baseline_index:item.baseline_scopes)
                if(baseline_index<plan.scopes.size()&&baseline_index<evidence.scopes.size())
                    baseline_views.emplace_back(plan.scopes[baseline_index],measurement_at(baseline_index));
            if(baseline_views.empty()) {
                const auto reference_id=value_text(member(member(item.comparison,"frame_match"),"baseline_observation_id"));
                if(!reference_id.empty())for(const auto& additional:evidence.additional) {
                    const auto& request=additional.request;
                    if(value_text(request.identity.at("observation_id"))!=reference_id||
                            value_text(request.identity.at("purpose"))!="baseline_frame_reference"||
                            request.ranges.size()!=1)continue;
                    ScopeDescriptor reference;reference.source_index=request.source_index;reference.tid=request.tid;
                    reference.start_ns=request.ranges.front().start_ns;reference.end_ns=request.ranges.front().end_ns;
                    reference.purpose="baseline_frame_reference";reference.observation=request.identity;
                    append_reference_frame_link(reference,value_int(request.identity.at("frame_identity"),-1));
                    baseline_views.emplace_back(std::move(reference),additional.evidence);
                }
            }
            bool complete=(status=="paired"||status=="cohort")&&
                measurement_status=="measured"&&measurement_coverage=="complete"&&
                !baseline_views.empty()&&baseline_ids.size()==baseline_views.size()&&
                (status!="paired"||baseline_views.size()==1)&&
                value_bool(measured->metadata.at("coverage").at("complete"),false);
            if(scope.source_index>=sources.entries.size())complete=false;
            else {
                auto target_role=value_text(sources.entries.at(scope.source_index).descriptor.at("side"));
                if(target_role.empty())target_role=value_text(sources.entries.at(scope.source_index).descriptor.at("role"));
                if(target_role!="target")complete=false;
            }
            for(const auto& baseline_id:baseline_ids)
                if(value_text(baseline_id).empty())complete=false;
            for(const auto& baseline_view:baseline_views) {
                if(!baseline_view.second||
                        !value_bool(baseline_view.second->metadata.at("coverage").at("complete"),false))
                    complete=false;
                else {
                    const auto baseline_source=baseline_view.first.source_index;
                    if(baseline_source>=sources.entries.size())complete=false;
                    else {
                        auto role=value_text(sources.entries.at(baseline_source).descriptor.at("side"));
                        if(role.empty())role=value_text(sources.entries.at(baseline_source).descriptor.at("role"));
                        if(role!="baseline")complete=false;
                    }
                }
            }
            const auto& raw=item.comparison.at("state_delta_ns");
            if(!std::holds_alternative<Object>(raw.data))complete=false;
            for(std::size_t s=0;s<5&&complete;++s)
                complete=exact_int(raw.at(kStateNames[s]),state_deltas[s]);
            bool function_delta_complete=value_text(item.comparison.at("function_delta_status"))=="measured";
            std::set<std::string> delta_names;
            for(const auto& delta:item.function_deltas) {
                if(delta.name.empty()||!facts::valid_utf8(delta.name)||
                        delta.equivalent_exclusive_running_delta_ns<-kMaxExact||delta.equivalent_exclusive_running_delta_ns>kMaxExact||
                        delta.call_delta<-kMaxExact||delta.call_delta>kMaxExact||
                        !delta_names.insert(delta.name).second)function_delta_complete=false;
            }
            if(complete) {
                paired=true;
                if(function_delta_complete)scope_deltas=item.function_deltas;
                else diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                    {"status","insufficient"},{"reason","comparison_function_deltas_incomplete"}});
            }
            else diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                {"status","insufficient"},{"reason","comparison_measurement_or_state_deltas_incomplete"}});
            break;
        }
        if(joint.ready&&paired) {
            bool recomputed=false;
            for(const auto& item:comparison.items)if(item.target_scope==i) {
                if(baseline_views.empty())break;
                struct ResponsibilityTotals {
                    std::array<I,5> states{};
                    std::map<std::string,I> calls,running;
                    bool complete=true;
                };
                const auto aggregate=[&](const JointFrameEvidence& responsibility) {
                    ResponsibilityTotals totals;
                    const auto add=[&](const ScopeEvidence& part) {
                        if(!value_bool(part.metadata.at("coverage").at("complete"),false)||
                                value_text(part.metadata.at("fact_family_status").at("function_loads"))!="queried"||
                                !part.function_loads.data||part.function_loads.size%6||!part.names.data||
                                part.function_loads.size/6!=part.names.size) {totals.complete=false;return;}
                        for(std::size_t state=0;state<5;++state)
                            add_checked(totals.states[state],part.states_ns[state],"joint paired scheduler duration");
                        for(std::size_t group=0;group<part.names.size;++group) {
                            const auto* values=part.function_loads.data+group*6;
                            const auto key=perfsage::analysis::function_load_key(part.names.data[group]);
                            add_checked(totals.calls[key],values[0],"joint paired function calls");
                            add_checked(totals.running[key],part.decision_loads.data[group*6+1],
                                "joint paired Running");
                        }
                    };
                    if(!responsibility.main_evidence)totals.complete=false;
                    else add(*responsibility.main_evidence);
                    for(const auto& part:responsibility.components)if(part.evidence)add(*part.evidence);
                    else totals.complete=false;
                    return totals;
                };
                const auto target_totals=aggregate(joint);
                std::vector<ResponsibilityTotals> baseline_totals;
                bool baseline_ready=target_totals.complete;
                for(const auto& baseline_view:baseline_views) {
                    if(!baseline_view.second) {baseline_ready=false;break;}
                    const auto& baseline_scope=baseline_view.first;
                    if(baseline_scope.source_index>=sources.entries.size()) {baseline_ready=false;break;}
                    const auto& baseline_source=sources.acquire(baseline_scope.source_index);
                    auto baseline_joint=query_joint_frame_evidence(baseline_source,baseline_scope,
                        baseline_view.second,query,control,effective_profile);
                    if(!baseline_joint.ready) {baseline_ready=false;break;}
                    baseline_totals.push_back(aggregate(baseline_joint));
                    if(!baseline_totals.back().complete) {baseline_ready=false;break;}
                }
                if(!baseline_ready||baseline_totals.size()!=baseline_views.size())break;
                const auto median=[](std::vector<I> values) {
                    const auto middle=values.begin()+static_cast<std::ptrdiff_t>(values.size()/2);
                    std::nth_element(values.begin(),middle,values.end());
                    if(values.size()%2)return *middle;
                    const I lower=*std::max_element(values.begin(),middle);
                    return lower+(*middle-lower)/2;
                };
                std::set<std::string> aggregate_names;
                for(const auto& row:target_totals.running)aggregate_names.insert(row.first);
                for(const auto& row:target_totals.calls)aggregate_names.insert(row.first);
                for(const auto& baseline:baseline_totals) {
                    for(const auto& row:baseline.running)aggregate_names.insert(row.first);
                    for(const auto& row:baseline.calls)aggregate_names.insert(row.first);
                }
                for(std::size_t state=0;state<5;++state)
                {
                    std::vector<I> values;values.reserve(baseline_totals.size());
                    for(const auto& baseline:baseline_totals)values.push_back(baseline.states[state]);
                    state_deltas[state]=target_totals.states[state]-perfsage::microsecond_ns(median(std::move(values)));
                }
                scope_deltas.clear();
                for(const auto& name:aggregate_names) {
                    const auto target_running=target_totals.running.count(name)?
                        target_totals.running.at(name):I(0);
                    const auto target_calls=target_totals.calls.count(name)?target_totals.calls.at(name):I(0);
                    std::vector<I> baseline_running,baseline_calls;
                    baseline_running.reserve(baseline_totals.size());baseline_calls.reserve(baseline_totals.size());
                    for(const auto& baseline:baseline_totals) {
                        const auto running=baseline.running.find(name);
                        const auto baseline_count=baseline.calls.find(name);
                        baseline_running.push_back(running==baseline.running.end()?0:running->second);
                        baseline_calls.push_back(baseline_count==baseline.calls.end()?0:baseline_count->second);
                    }
                    scope_deltas.push_back({name,target_running-perfsage::microsecond_ns(median(std::move(baseline_running))),
                        target_calls-median(std::move(baseline_calls))});
                }
                paired=true;recomputed=true;break;
            }
            if(!recomputed) {
                paired=false;scope_deltas.clear();std::fill(state_deltas.begin(),state_deltas.end(),0);
                diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                    {"status","insufficient"},
                    {"reason","comparison_joint_responsibility_measurement_unavailable"}});
            }
        }
        // Resolve only the final responsibility deltas. Both consumers use
        // the first raw name in each load group, in the original delta order.
        std::vector<I> paired_functions;
        if(!scope_deltas.empty()) {
            std::map<std::string_view,I> positions;
            for(const auto& delta:scope_deltas)positions.emplace(delta.name,-1);
            for(std::size_t j=0;j<names.size();++j) {
                if((j&1023u)==0)check_cancel(control);
                const auto found=positions.find(perfsage::analysis::function_load_key(names[j]));
                if(found!=positions.end()&&found->second<0)found->second=I(j);
            }
            paired_functions.reserve(scope_deltas.size()*3);
            for(const auto& delta:scope_deltas) {
                const I index=positions.at(delta.name);
                if(index>=0) {
                    deltas[std::size_t(index)*2]=double(delta.equivalent_exclusive_running_delta_ns);
                    deltas[std::size_t(index)*2+1]=double(delta.call_delta);
                }
                paired_functions.insert(paired_functions.end(),{index,delta.equivalent_exclusive_running_delta_ns,0});
            }
        }
        // The numeric ABI requires owned output buffers even with zero names.
        // A Sleep-only scope is valid and must still reach wait investigation.
        std::vector<I> function_groups(std::max<std::size_t>(1,names.size()*6)),
            function_order(std::max<std::size_t>(1,names.size()),-1),function_selection(8,-1);
        PerfsageFunctionResult function_result{function_groups.data(),function_order.data(),function_selection.data()};
        PerfsageFunctionScope function_scope{3,nullptr,0,nullptr,0,ranks.data(),deltas.data(),names.size(),
            I(paired&&!scope_deltas.empty()),scope.end_ns-scope.start_ns,function_minimum,function_ratio,nullptr,nullptr,measured->decision_loads.data};
        perfsage::analysis::FunctionLoadGroups function_grouping;
        function_grouping.apply(function_scope,names);
        if(perfsage_analyze_function_scope(&function_scope,&function_result))
            throw std::runtime_error("native function selection failed");
        std::vector<I> running,running_cpus,frequency_bounds,frequency_cpus,interrupt_values;
        std::vector<double> frequency_values;
        const auto& state_rows=store->state_rows(scope.tid);
        auto state=std::upper_bound(state_rows.begin(),state_rows.end(),scope.start_ns,
            [](I stamp,const auto& row){return stamp<row.end();});
        I scoped_duration=0;
        for(const auto& span:exact) {
            state=std::upper_bound(state_rows.begin(),state_rows.end(),span.first,
                [](I stamp,const auto& row){return stamp<row.end();});
            for(;state!=state_rows.end()&&state->start()<span.second;++state)if(state->kind==1) {
                const I a=std::max(span.first,state->start()),b=std::min(span.second,state->end());
                if(a<b){running.insert(running.end(),{a,b});running_cpus.push_back(state->cpu());}
            }
            add_checked(scoped_duration,span.second-span.first,"scope duration");
        }
        // EvidencePacket owns the already measured, ordered interrupt totals.
        // Do not rescan a conditional Value temporary through value_array():
        // its returned reference outlives the temporary before iteration starts.
        interrupt_values=packet->interrupt_values;
        const auto priority_domain=packet->priority_flags[3];
        const auto& priority_policy=analysis_policy;
        const char* threshold_key=priority_domain==2?"harmony_low_priority_threshold":priority_domain==1?"aosp_low_priority_threshold":"low_priority_threshold";
        const auto& threshold=priority_policy.at(threshold_key);
        const bool priority_known=priority_domain!=0&&!threshold.null();
        const double threshold_value=value_number(threshold,0.0);
        packet->runnable[0]=priority_known;packet->runnable[2]=threshold_value;
        packet->auxiliary.low_minimum_ms=value_number(policy.at("low_priority_min_duration_ms"),1.0);
        packet->auxiliary.low_minimum_ratio=value_number(policy.at("low_priority_min_runnable_ratio"),.5);
        const double network_minimum=value_number(policy.at("network_min_duration_ms"),1.0);
        const double explanation_minimum=value_number(policy.at("explanation_min_duration_ms"),1.0);
        packet->mechanisms.network_minimum=checked_ns(network_minimum,"network minimum");
        packet->supplementary.minimum=checked_ns(explanation_minimum,"explanation minimum");
        perfsage::analysis::normalized_frequency_columns(measured->metadata.at("frequency_supply"),
            frequency_bounds,frequency_cpus,frequency_values);
        const double reference_frequency=frequency_values.empty()?0.:1.;
        PerfsageRunningScope running_scope{1,&function_scope,running.data(),running_cpus.data(),running_cpus.size(),
            frequency_bounds.data(),frequency_cpus.data(),frequency_values.data(),frequency_values.size(),
            double(reference_frequency),interrupt_values.data(),interrupt_values.size(),nullptr,0,
            scoped_duration,measured->states_ns[0],I(!policy.at("supply_threshold_ms").null()),
            value_number(policy.at("supply_threshold_ms"),0),0,value_number(policy.at("sleep_supply_ratio_threshold"),.60)};
        if(!startup_objective) {
            const auto& metric=member(scope.observation,"metric").null()?scope.observation:member(scope.observation,"metric");
            const auto& business=member(metric,"scope");
            const double threshold=value_number(member(business,"threshold_ms"),0);
            // Only the actual frame's missed deadline licenses this claim.
            if(threshold>0) {
                running_scope.observed_duration=scope.end_ns-scope.start_ns;
                running_scope.threshold_known=threshold>0;
                running_scope.threshold_ms=threshold;
            }
        }
        std::array<I,8> running_numbers{};std::array<double,2> running_ratios{};
        PerfsageRunningResult running_result{&function_result,running_numbers.data(),running_ratios.data()};
        PerfsageFrameAux* unused_aux=nullptr;(void)unused_aux;
        PerfsageFrameNode node{};std::array<I,20> state_columns{};std::array<I,7> wait{};
        for(std::size_t s=0;s<5;++s){state_columns[s*2]=I(s);state_columns[s*2+1]=measured->states_ns[s];}
        if(paired) {
            for(std::size_t s=0;s<5;++s) {
                state_columns[10+s*2]=I(s);state_columns[11+s*2]=state_deltas[s];
            }
        }
        node.abi_version=1;node.states=state_columns.data();node.state_count=5;node.delta_count=paired?5:0;
        node.paired=I(paired);node.tid=scope.tid;
        node.waiting_tid=scope.tid;node.child=-1;node.maximum=query_budget.depth;
        node.wait_facts=wait.data();node.running=&running_scope;node.running_output=&running_result;
        node.auxiliary=&packet->auxiliary;node.mechanisms=&packet->mechanisms;node.supplementary=&packet->supplementary;
        node.guard=0;std::vector<const char*> name_views;std::vector<std::size_t> name_sizes;
        for(const auto& name:names){name_views.push_back(name.data());name_sizes.push_back(name.size());}
        auto excluded=excluded_mechanisms(analysis_policy);
        node.names=name_views.data();node.name_sizes=name_sizes.data();node.excluded_mechanisms=excluded.data();
        node.pair_functions=paired_functions.data();node.pair_function_count=paired_functions.size()/3;
        const double pair_minimum=std::max(double(min_duration),double(scope.end_ns-scope.start_ns)*function_ratio);
        if(!std::isfinite(pair_minimum)||pair_minimum>double(kMaxExact))throw std::invalid_argument("paired function threshold is out of range");
        node.pair_minimum=I(pair_minimum);
        packet->auxiliary.diagnostic_functions=packet->diagnostics.data();packet->auxiliary.diagnostic_function_count=packet->diagnostics.size()/2;
        // Sleep dependency facts are populated only by analysis_dependencies.
        // Marker segment count is unrelated evidence and must not synthesize
        // a blocker/child relationship.
        wait.fill(0);wait[6]=scope.tid;
        // Unknown portions do not erase positive witnesses in measured work.
        // Per-mechanism receipts still retain incomplete coverage, so this
        // does not authorize refutation or complete explanation claims.
        node.guard=0; // known state quantities drive rules; Unknown never aborts the scope
        const bool root_thread_allowed=thread_allowed(analysis_policy,scope.tid);
        if(!root_thread_allowed) {
            node.guard=1;
            diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                {"status","insufficient"},{"reason","thread_excluded_by_constraint"},
                {"thread_id",scope.tid}});
        }
        bool lifecycle_available=false;
        auto scope_lifecycles=scope_lifecycle_evidence(*store,scope,lifecycle_available);
        const auto incarnations=scope_lifecycles.size();
        const bool lifecycle_ambiguous=lifecycle_available&&incarnations!=1;
        if(lifecycle_ambiguous) {
            node.guard=1;
            diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                {"status","insufficient"},{"reason","thread_identity_lifecycle_ambiguous"},
                {"lifecycle_count",I(incarnations)}});
        }
        std::array<I,24> plans{};std::array<I,2> wait_plan{};PerfsageFrameOutput frame_output{};
        frame_output.plans=plans.data();frame_output.wait_plan=wait_plan.data();
        ProjectedFrame projected,absolute_projection;
        if(wait_evidence.states_ns[2]>0&&!node.guard&&!query_budget.complete)
            diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                {"status","insufficient"},{"reason","resolved_dependency_query_budget_unavailable"},
                {"required_fields",Array{"max_investigation_nodes","max_wakeup_depth",
                    "sleep_wakeup_min_duration_us"}}});
        const auto scope_profile=effective_profile.empty()?
            value_text(measured->metadata.at("profile")):effective_profile;
        const bool dependency_profile=scope_profile=="all"||scope_profile=="deep"||scope_profile=="sleep";
        // First retain the normal verdict. The D investigation only supplies
        // additional worker evidence and spends the remaining node budget.
        for(bool d_wait:{false,true}) {
        if(d_wait && (wait_evidence.states_ns[3]<=0 || node.guard || !query_budget.complete ||
                !(scope_profile=="all" || scope_profile=="deep" || scope_profile=="d")))break;
        if(d_wait || (wait_evidence.states_ns[2]>0&&!node.guard&&query_budget.complete&&dependency_profile)) {
            struct ChildRuntime {
                ScopeDescriptor scope;
                std::shared_ptr<const ScopeEvidence> evidence;
                std::unique_ptr<perfsage::analysis::EvidencePacket> packet;
                std::vector<I> calls,call_states,ranks,running,running_cpus;
                std::vector<I> frequency_bounds,frequency_cpus;
                std::vector<double> frequency_values,deltas;
                std::vector<std::string> names;
                std::vector<const char*> name_views;
                std::vector<std::size_t> name_sizes;
                std::array<I,8> running_numbers{};
                std::array<double,2> running_ratios{};
                std::array<I,20> states{};
                std::array<I,7> wait{};
                std::array<I,24> plans{};
                std::array<I,2> wait_plan{};
                std::array<I,17> excluded{};
                std::vector<I> function_groups,function_order,function_selection;
                PerfsageFunctionScope function_scope{};
                perfsage::analysis::FunctionLoadGroups function_grouping;
                PerfsageFunctionResult function_result{};
                PerfsageRunningScope running_scope{};
                PerfsageRunningResult running_result{};
                PerfsageFrameNode node{};
                PerfsageFrameOutput output{};
                Value thread_identity=Object{{"status","lifecycle_unavailable"},{"incarnations",Array{}}};
            };
            auto* unit_query=dynamic_cast<UnitQueryPort*>(&query);
            if(!unit_query)throw std::runtime_error("dependency investigation requires the native query port");
            ProjectedFrame root_projection;
            perfsage::analysis::PreparedDependencyFrame root;
            root.node=node;root.output=frame_output;root.lifetime=packet;
            root.facts.evidence_available=!node.guard;
            root.facts.thread_id=scope.tid;root.facts.start_ns=scope.start_ns;root.facts.end_ns=scope.end_ns;
            root.facts.states_ns=wait_evidence.states_ns;root.facts.frame_states_ns=measured->states_ns;
            root.facts.unknown_ns=wait_evidence.unknown_ns;
            root.bind_blocker=[packet](const perfsage::analysis::DependencyNodeFacts& facts,
                    const PerfsageFrameAux* blocker) {
                packet->blocker_states=facts.frame_states_ns;
                if(!blocker)return;
                packet->auxiliary.blocker_priorities=blocker->target_priorities;
                packet->auxiliary.blocker_priority_count=blocker->target_priority_count;
                packet->auxiliary.blocker_priority=blocker->waiting_priority;
                packet->priority_flags[1]=blocker->priority_flags?blocker->priority_flags[0]:0;
                packet->priority_flags[2]=packet->priority_flags[3]!=0&&blocker->priority_flags&&
                    blocker->priority_flags[3]==packet->priority_flags[3];
            };
            root.project=[&](const perfsage::analysis::DependencyNodeFacts& facts,
                    const PerfsageFrameOutput& output) {
                const auto previous_stage=type_stage;type_stage="dependency_root_project_frame";
                root_projection=project_frame(scope,*measured,*packet,output,node,&running_result,
                    measured->metadata,analysis_policy,paired?&scope_deltas:nullptr,joint_measurement?0:-1);
                type_stage="dependency_root_absolute_projection";
                // Without an observed contribution the graph can use a
                // relative state delta. Never import that fallback here.
                const bool resolved=paired&&unified_frame&&output.wait_plan[0]==2&&
                    output.verdicts[2*4+2]&&
                    member(member(facts.sleep_evidence,"top_blocker"),"contribution_ns").integer()>0;
                absolute_projection=project_absolute_frame(scope,*measured,*packet,node,
                    measured->metadata,analysis_policy,joint_measurement,resolved?&output:nullptr);
                root_projection.finding["validation_hypotheses"]=std::move(absolute_projection.decisions);
                type_stage=previous_stage;
                return root_projection.finding;
            };
            const auto build_blocker=[&](const perfsage::analysis::DependencyNodeFacts& facts) {
                auto child=std::make_shared<ChildRuntime>();child->scope=scope;
                child->scope.tid=facts.thread_id;child->scope.start_ns=facts.start_ns;
                child->scope.end_ns=facts.end_ns;child->scope.frame_links.clear();
                child->scope.purpose="wait_dependency_blocker";
                const char* child_stage="from_dependency";
                try {
                Value identity=Object{{"parent_ordinal",I(scope.ordinal)},
                    {"thread_id",facts.thread_id},{"start_ns",facts.start_ns},{"end_ns",facts.end_ns}};
                auto raw=unit_query->from_dependency(scope.source_index,facts.thread_id,
                    facts.scopes,identity,scope.observation);
                if(raw) {
                    raw->scope=child->scope;raw->states_ns=facts.frame_states_ns;
                    raw->unknown_ns=facts.unknown_ns;child->evidence=std::move(raw);
                    child->calls=copy_column(child->evidence->calls);
                    child->call_states=copy_column(child->evidence->call_states);
                    child->names=copy_column(child->evidence->names);
                    std::vector<std::pair<I,I>> exact;I observed=0;
                    for(const auto& span:facts.scopes) {
                        exact.emplace_back(span.start_ns,span.end_ns);
                        add_checked(observed,span.end_ns-span.start_ns,"blocker scope duration");
                    }
                    child->packet=std::make_unique<perfsage::analysis::EvidencePacket>(*store,
                        facts.thread_id,facts.start_ns,facts.end_ns,child->calls,child->names,
                        child->call_states,facts.frame_states_ns[1],exact,true,control.cancelled,
                        io_source_index(query,scope.source_index),
                        perfsage::analysis::priority_direction(source.descriptor.at("priority_semantics").text()),query_budget.minimum_sleep_ns);
                    const auto child_domain=child->packet->priority_flags[3];
                    const char* child_threshold_key=child_domain==2?"harmony_low_priority_threshold":
                        child_domain==1?"aosp_low_priority_threshold":"low_priority_threshold";
                    const auto& child_threshold=analysis_policy.at(child_threshold_key);
                    child->packet->runnable[0]=child_domain!=0&&!child_threshold.null();
                    child->packet->runnable[2]=value_number(child_threshold,0.0);
                    child->packet->auxiliary.low_minimum_ms=value_number(analysis_policy.at("low_priority_min_duration_ms"),1.0);
                    child->packet->auxiliary.low_minimum_ratio=value_number(analysis_policy.at("low_priority_min_runnable_ratio"),.5);
                    child->packet->mechanisms.network_minimum=checked_ns(
                        value_number(analysis_policy.at("network_min_duration_ms"),1.0),"network minimum");
                    child->packet->supplementary.minimum=checked_ns(
                        value_number(analysis_policy.at("explanation_min_duration_ms"),1.0),"explanation minimum");
                    child->ranks.resize(child->names.size());child->deltas.assign(child->names.size()*2,0.0);
                    std::vector<I> lexical(child->names.size());std::iota(lexical.begin(),lexical.end(),I(0));
                    std::stable_sort(lexical.begin(),lexical.end(),[&](I a,I b){
                        return child->names[std::size_t(a)]<child->names[std::size_t(b)];});
                    for(std::size_t k=0;k<lexical.size();++k)child->ranks[std::size_t(lexical[k])]=I(k);
                    const auto& child_states=store->state_rows(facts.thread_id);
                    for(const auto& span:exact) {
                        auto state_row=std::upper_bound(child_states.begin(),child_states.end(),span.first,
                            [](I stamp,const auto& row){return stamp<row.end();});
                        for(;state_row!=child_states.end()&&state_row->start()<span.second;++state_row)
                            if(state_row->kind==1) {
                                const I a=std::max(span.first,state_row->start()),b=std::min(span.second,state_row->end());
                                if(a<b) {
                                    child->running.insert(child->running.end(),{a,b});
                                    child->running_cpus.push_back(state_row->cpu());
                                }
                            }
                    }
                    const double child_minimum=function_minimum;
                    const double child_ratio=function_ratio;
                    child->function_groups.resize(std::max<std::size_t>(1,child->names.size()*6));
                    child->function_order.resize(std::max<std::size_t>(1,child->names.size()),-1);
                    child->function_selection.resize(8,-1);
                    child->function_result={child->function_groups.data(),child->function_order.data(),
                        child->function_selection.data()};
                    child->function_scope={3,nullptr,0,nullptr,0,child->ranks.data(),
                        child->deltas.data(),child->names.size(),0,observed,child_minimum,child_ratio,
                        nullptr,nullptr,child->evidence->decision_loads.data};
                    child->function_grouping.apply(child->function_scope,child->names);
                    perfsage::analysis::normalized_frequency_columns(child->evidence->metadata.at("frequency_supply"),
                        child->frequency_bounds,child->frequency_cpus,child->frequency_values);
                    const double child_reference_frequency=child->frequency_values.empty()?0.:1.;
                    child->running_result={&child->function_result,child->running_numbers.data(),
                        child->running_ratios.data()};
                    child->running_scope={1,&child->function_scope,child->running.data(),
                        child->running_cpus.data(),child->running_cpus.size(),child->frequency_bounds.data(),
                        child->frequency_cpus.data(),child->frequency_values.data(),child->frequency_values.size(),
                        double(child_reference_frequency),child->packet->interrupt_values.data(),
                        child->packet->interrupt_values.size(),nullptr,0,observed,
                        facts.frame_states_ns[0],I(!analysis_policy.at("supply_threshold_ms").null()),
                        value_number(analysis_policy.at("supply_threshold_ms"),0.0),1,
                        value_number(analysis_policy.at("sleep_supply_ratio_threshold"),.60)};
                    for(std::size_t s=0;s<5;++s) {
                        child->states[s*2]=I(s);child->states[s*2+1]=facts.frame_states_ns[s];
                    }
                    for(const auto& name:child->names) {
                        child->name_views.push_back(name.data());child->name_sizes.push_back(name.size());
                    }
                    child->node.abi_version=1;child->node.states=child->states.data();
                    child->node.state_count=5;child->node.tid=facts.thread_id;
                    child->node.waiting_tid=facts.thread_id;child->node.child=-1;
                    child->node.maximum=query_budget.depth;
                    child->node.wait_facts=child->wait.data();child->node.running=&child->running_scope;
                    child->node.running_output=&child->running_result;
                    child->node.auxiliary=&child->packet->auxiliary;
                    child->node.mechanisms=&child->packet->mechanisms;
                    child->node.supplementary=&child->packet->supplementary;
                    child->node.names=child->name_views.data();child->node.name_sizes=child->name_sizes.data();
                    const auto child_excluded=excluded_mechanisms(analysis_policy);
                    std::copy(child_excluded.begin(),child_excluded.end(),child->excluded.begin());
                    child->node.excluded_mechanisms=child->excluded.data();
                    bool child_lifecycle_ambiguous=false;
                    if(const auto* family=store->metadata_family("thread_lifecycles")) {
                        const auto& rows=family->at(std::to_string(facts.thread_id));
                        if(!value_array(rows).empty()) {
                            std::size_t count=0;Array lives;
                            for(const auto& life:value_array(rows)) {
                                const I start=value_int(life.at("start_ns"),-1);
                                const I end=life.at("end_ns").null()?store->last:value_int(life.at("end_ns"),-1);
                                if(start>=0&&start<facts.end_ns&&end>facts.start_ns){++count;lives.push_back(life);}
                            }
                            child_lifecycle_ambiguous=count!=1;
                            child->thread_identity=Object{{"status",count>1?"multiple_incarnations":count==1?"single_incarnation":"lifecycle_unavailable"},
                                {"incarnations",std::move(lives)}};
                        }
                    }
                    // Coverage gaps forbid absence/completeness claims, not a
                    // positive scheduler interval already measured in this
                    // exact blocker scope. Keep the original coverage receipt.
                    // Original states include Sleep delegated to another
                    // dependency node; that known wait must still recurse.
                    const I child_known=std::accumulate(facts.states_ns.begin(),facts.states_ns.end(),I(0));
                    child->node.guard=child_known<=0||child_lifecycle_ambiguous||
                        !thread_allowed(analysis_policy,facts.thread_id);
                    child->packet->auxiliary.diagnostic_functions=child->packet->diagnostics.data();
                    child->packet->auxiliary.diagnostic_function_count=child->packet->diagnostics.size()/2;
                } else {
                    for(std::size_t s=0;s<5;++s) {
                        child->states[s*2]=I(s);child->states[s*2+1]=facts.frame_states_ns[s];
                    }
                    child->node.abi_version=1;child->node.states=child->states.data();
                    child->node.state_count=5;child->node.tid=facts.thread_id;
                    child->node.waiting_tid=facts.thread_id;child->node.child=-1;
                    child->node.maximum=query_budget.depth;
                    child->node.wait_facts=child->wait.data();child->node.guard=1;
                }
                child->output.plans=child->plans.data();child->output.wait_plan=child->wait_plan.data();
                perfsage::analysis::PreparedDependencyFrame prepared;
                prepared.node=child->node;prepared.output=child->output;prepared.facts=facts;
                prepared.lifetime=child;
                prepared.bind_blocker=[child](const perfsage::analysis::DependencyNodeFacts& nested,
                        const PerfsageFrameAux* blocker) {
                    if(!child->packet)return;
                    child->packet->blocker_states=nested.frame_states_ns;
                    if(!blocker)return;
                    child->packet->auxiliary.blocker_priorities=blocker->target_priorities;
                    child->packet->auxiliary.blocker_priority_count=blocker->target_priority_count;
                    child->packet->auxiliary.blocker_priority=blocker->waiting_priority;
                    child->packet->priority_flags[1]=blocker->priority_flags?blocker->priority_flags[0]:0;
                    child->packet->priority_flags[2]=child->packet->priority_flags[3]!=0&&blocker->priority_flags&&
                        blocker->priority_flags[3]==child->packet->priority_flags[3];
                };
                // D-wakeup blocker rows remain part of the published investigation.
                prepared.project=[child,&analysis_policy,store,control,&query,
                        compact=compact_frequencies&&!d_wait](const perfsage::analysis::DependencyNodeFacts& dependency_facts,
                        const PerfsageFrameOutput& output) {
                    const char* child_stage="project_frame";
                    try {
                    if(!child->evidence||!child->packet)return Value(Object{{"status","unknown"},
                        {"causal_claim",false},{"reason","blocker_scope_evidence_unavailable"}});
                    auto result=project_frame(child->scope,*child->evidence,*child->packet,output,
                        child->node,&child->running_result,child->evidence->metadata,analysis_policy,nullptr,-1);
                    child_stage="frame_work_facts";
                    auto facts=frame_work_facts(*store,child->scope,*child->evidence,control,compact);
                    child_stage="buffer_dependencies";
                    append_buffer_dependencies(facts,child->scope,*child->evidence,dependency_facts.sleep_evidence,
                        query,analysis_policy,control);
                    for(auto& field:std::get<Object>(facts.data))result.finding[field.first]=std::move(field.second);
                    result.finding["thread_identity"]=child->thread_identity;
                    result.finding["supply_counterfactual"]=member(result.finding.at("primary_conclusion"),"supply_counterfactual");
                    return std::move(result.finding);
                    } catch(const std::bad_variant_access& error) {
                        scope_type_error("dependency_project",child_stage,&child->scope,error);
                    }
                };
                return prepared;
                } catch(const std::bad_variant_access& error) {
                    scope_type_error("dependency_prepare",child_stage,&child->scope,error);
                }
            };
            const I max_depth=query_budget.depth;
            const I max_nodes=query_budget.nodes;
            perfsage::analysis::DependencyBudget dependency_budget;
            dependency_budget.max_depth=max_depth;dependency_budget.max_nodes=max_nodes;
            dependency_budget.minimum_sleep_ns=query_budget.minimum_sleep_ns;
            dependency_budget.graph_depth=max_depth;dependency_budget.graph_nodes=max_nodes;
            std::vector<I> dependency_scopes;dependency_scopes.reserve(wait_exact.size()*2);
            for(const auto& span:wait_exact)dependency_scopes.insert(dependency_scopes.end(),{span.first,span.second});
            perfsage::analysis::DependencyRequest dependency_request;
            dependency_request.conclusion_minimum_ns=joint_measurement?1:startup_objective?perfsage::unit::startup_impact_minimum_ns:-1;
            // A below-floor priority witness must not displace an admitted
            // worker cause before the parent applies this same frame floor.
            if(joint_measurement||!startup_objective)
                dependency_request.wait_admission_minimum_ns=perfsage::unit::scoped_impact_threshold(scope);
            dependency_request.thread_id=scope.tid;dependency_request.start_ns=scope.start_ns;
            dependency_request.ancestry=scope.dependency_ancestry.data();dependency_request.ancestry_count=scope.dependency_ancestry.size();
            dependency_request.end_ns=scope.end_ns;dependency_request.scopes=dependency_scopes.data();
            dependency_request.scope_count=wait_exact.size();
            dependency_request.cancelled=const_cast<std::uint32_t*>(control.cancelled);
            Array query_scope_rows;query_scope_rows.reserve(exact.size());
            for(const auto& span:wait_exact)query_scope_rows.emplace_back(Object{{"thread_id",scope.tid},
                {"start_ns",span.first},{"end_ns",span.second}});
            auto observation_id=value_text(scope.observation.at("observation_id"));
            if(observation_id.empty())observation_id=value_text(scope.observation.at("id"));
            const auto source_id=value_text(source.descriptor.at("source_id"));
            const auto& acquired_snapshot=source.descriptor.at("dependency_source_snapshot");
            const auto source_sha=value_text(member(acquired_snapshot,"sha256")).empty()?
                value_text(source.descriptor.at("sha256")):value_text(member(acquired_snapshot,"sha256"));
            if(observation_id.empty()||source_id.empty()||source_sha.empty()) {
                std::string missing;
                if(observation_id.empty())missing+="observation_id ";
                if(source_id.empty())missing+="source_id ";
                if(source_sha.empty())missing+="source_sha256";
                throw std::invalid_argument("dependency query identity is missing "+missing);
            }
            Value source_snapshot=std::holds_alternative<Object>(acquired_snapshot.data)?acquired_snapshot:
                Value(Object{{"source_id",source_id},{"sha256",source_sha}});
            Value query_identity=Object{{"source_snapshot",std::move(source_snapshot)},
                {"observation_id",observation_id},{"thread_id",scope.tid},
                {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
                {"scopes",std::move(query_scope_rows)},{"semantic_version","deep-query/1"}};
            const auto& execution=analysis_policy.at("_native_execution");
            auto& dependency_index=unit_query->dependency_source(scope.source_index);
            type_stage="dependency_execute_or_bind";
            std::array<I,24> d_plans{};std::array<I,2> d_wait_plan{};
            if(d_wait) {
                dependency_request.d_wait_root=true;
                observation_id+=":d-wakeup";
                query_identity["observation_id"]=observation_id;
                dependency_budget.max_nodes=value_int(projected.finding.at("dependency_remaining_nodes"),max_nodes);
                dependency_budget.graph_nodes=dependency_budget.max_nodes;
                root.node={};root.node.abi_version=1;root.node.states=state_columns.data();
                root.node.state_count=5;root.node.child=-1;
                root.node.excluded_mechanisms=node.excluded_mechanisms;
                root.output={};root.output.plans=d_plans.data();root.output.wait_plan=d_wait_plan.data();
                root.bind_blocker={};root.project={};
            }
            auto dependency_execution=execute_dependency_investigation(dependency_index,
                dependency_request,dependency_budget,std::move(root),build_blocker,
                query_identity,execution,budget_state);
            auto& dependency_result=dependency_execution.result;
            if(dependency_result.status==perfsage::analysis::DependencyStatus::cancelled)
                throw std::runtime_error("native dependency investigation cancelled");
            // The complete receipt is available here, including nested budget
            // exhaustion that need not appear on the outer graph frontier.
            // Keep that decision with the private ledger and release the
            // expanded copy before the next wait or frame is investigated.
            if(direct_cards&&execution.at("compact_dependency_budget").integer()&&!dependency_execution.continuation.null()) {
                auto& receipt=dependency_execution.continuation;
                const auto key=value_text(receipt.at("query_fingerprint"));
                const auto& queries=member(member(budget_state,"native_dependency_continuation"),"queries");
                if(!member(member(queries,key.c_str()),"_initial_signature").null()) {
                    budget_state["native_dependency_continuation"]["queries"][key]["_pending"]=has_frontier(receipt);
                    Value projection=Object{{"_initial_query",key}};
                    for(const auto* field:{"query_identity","receipt_fingerprint","frontier","generation",
                            "continuation_token","effective_budget"})
                        projection[field]=std::move(receipt[field]);
                    receipt=std::move(projection);
                }
            }
            if(d_wait) {
                projected.finding["d_wakeup_investigation"]=std::move(dependency_result.investigation);
                projected.finding["dependency_remaining_nodes"]=dependency_result.remaining_nodes;
                if(!dependency_execution.continuation.null())
                    dependency_queries[observation_id]=std::move(dependency_execution.continuation);
                continue;
            }

            const std::string budget_status=dependency_result.status==perfsage::analysis::DependencyStatus::ready?
                "completed":"incomplete";
            for(auto& receipt:root_projection.receipts.items()) {
                const auto mechanism=value_text(receipt.at("mechanism"));
                if(mechanism!="sleep_dependency"&&mechanism!="synchronous_wait")continue;
                receipt["budget"]=dependency_execution.continuation.at("effective_budget");
                if(budget_status!="completed")receipt["gaps"].items().push_back("dependency_investigation_incomplete");
            }
            projected=std::move(root_projection);
            const auto& dependency_primary=dependency_result.primary_conclusion.at("primary_conclusion");
            const Value* dependency_detail=&dependency_primary.at("sleep_detail");
            if(dependency_detail->null())for(const auto& row:value_array(dependency_result.primary_conclusion.at("hypotheses"))) {
                const auto mechanism=value_text(row.at("mechanism"));
                if((mechanism=="sleep_dependency"||mechanism=="synchronous_wait")&&!row.at("sleep_detail").null()) {
                    dependency_detail=&row.at("sleep_detail");break;
                }
            }
            if(!dependency_detail->null()) {
                const auto bind=[&](Value& row) {
                    const auto mechanism=value_text(row.at("mechanism"));
                    if(mechanism=="sleep_dependency"||mechanism=="synchronous_wait") {
                        row["sleep_detail"]=*dependency_detail;
                        bind_blocking_running_fallback(row,row["sleep_detail"]);
                    }
                };
                bind(projected.finding["primary_conclusion"]);
                for(auto& row:projected.finding["hypotheses"].items())bind(row);
                for(auto& row:projected.decisions.items())bind(row);
                if(paired&&unified_frame)
                    for(auto& row:absolute_projection.finding["frame_work_measurements"].items())
                        if(value_text(row.at("mechanism"))=="sleep_dependency")bind(row);
            }
            projected.finding["sleep_investigation"]=std::move(dependency_result.investigation);
            projected.finding["dependency_remaining_nodes"]=dependency_result.remaining_nodes;
            if(!dependency_execution.continuation.null()) {
                const auto& saved=dependency_execution.continuation;Array public_frontier;
                for(const auto& graph:value_array(saved.at("frontier"))) {
                    const auto& nodes=value_array(graph.at("nodes"));
                    if(nodes.size()%4)throw std::runtime_error("invalid dependency frontier projection");
                    for(std::size_t offset=0;offset<nodes.size();offset+=4)
                        public_frontier.emplace_back(Object{{"thread_id",nodes[offset]},
                            {"start_ns",nodes[offset+1]},{"end_ns",nodes[offset+2]},{"depth",nodes[offset+3]},
                            {"graph",graph.at("graph")}});
                }
                // Preserve the public graph contract from the facts already
                // calculated for the root's exact Sleep episodes. Do not run
                // a second broad query or blend separate lifetimes together.
                Array graph_nodes,graph_edges;std::set<std::string> seen_nodes,seen_edges;
                bool graph_truncated=!public_frontier.empty();
                for(const auto& segment:value_array(member(member(projected.finding,"sleep_investigation"),"segments"))) {
                    const auto& graph=segment.at("wakeup_source_graph");
                    graph_truncated|=value_text(graph.at("status"))=="budget_exhausted";
                    for(const auto& node:value_array(graph.at("nodes")))
                        if(seen_nodes.insert(node.json()).second)graph_nodes.push_back(node);
                    for(const auto& edge:value_array(graph.at("edges")))
                        if(seen_edges.insert(edge.json()).second)graph_edges.push_back(edge);
                }
                const auto graph_status=graph_truncated?"budget_exhausted":
                    graph_edges.empty()?"no_observed_wakeup_source":"observed_sources";
                projected.finding["wakeup_source_graph"]=Object{{"schema","native-scoped-wakeup-graphs/1"},
                    {"graph_source","sleep_investigation"},{"nodes",std::move(graph_nodes)},
                    {"edges",std::move(graph_edges)},{"status",graph_status},{"truncated",graph_truncated},
                    {"causal_claim",false},{"frontier",std::move(public_frontier)}};
                projected.finding["dependency_continuation"]=Object{{"generation",saved.at("generation")},
                    {"continuation_token",saved.at("continuation_token")},
                    {"query_identity",saved.at("query_identity")},
                    {"effective_budget",Object{{"max_wakeup_nodes",max_nodes},{"max_wakeup_depth",max_depth}}}};
                auto found=dependency_queries.find(observation_id);
                if(found!=dependency_queries.end()&&found->second.at("query_identity").json()!=query_identity.json())
                    throw std::runtime_error("duplicate observation id has different dependency query identities");
                dependency_queries[observation_id]=std::move(dependency_execution.continuation);
            }
            if(!dependency_result.detail.empty()) {
                projected.finding["dependency_diagnostic"]=dependency_result.detail;
                diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                    {"status","insufficient"},{"reason",dependency_result.detail}});
            }
        } else {
            std::array<I,1> order{};std::size_t postorder_count=0;void* frame_owner=nullptr;
            PerfsageFrameRequest frame_request{&node,1,nullptr,0,&frame_output,order.data(),&postorder_count};
            if(perfsage::analyze_frames_with_impact_threshold(&frame_request,1,
                joint_measurement?0:startup_objective?perfsage::unit::startup_impact_minimum_ns:-1,&frame_owner))throw std::runtime_error("native frame kernel failed");
            OwnedHandle release_frame(perfsage_frames_result_free);release_frame.value=frame_owner;
            type_stage="project_frame";
            projected=project_frame(scope,*measured,*packet,frame_output,node,&running_result,
                measured->metadata,analysis_policy,paired?&scope_deltas:nullptr,joint_measurement?0:-1);
            if(paired) {
                type_stage="absolute_frame_projection";
                absolute_projection=project_absolute_frame(scope,*measured,*packet,node,
                    measured->metadata,analysis_policy,joint_measurement);
                projected.finding["validation_hypotheses"]=std::move(absolute_projection.decisions);
            } else {
                // This one-node invocation already used zero deltas, no pair
                // functions and the absolute impact threshold. Freeze the
                // audit before suppression, role binding and admission mutate
                // the published decisions. Dependency roots above instead have
                // a distinct wait plan and must keep independent validation.
                projected.finding["validation_hypotheses"]=projected.decisions;
                if(!unified_frame)
                    absolute_projection.finding["primary_conclusion"]=projected.finding.at("primary_conclusion");
            }
            if(root_thread_allowed&&wait_evidence.states_ns[2]>0&&!query_budget.complete) {
                projected.finding["dependency_diagnostic"]="resolved_dependency_query_budget_unavailable";
                const auto dependency_mechanism=[](const Value& row) {
                    const auto identity=value_text(row.at("mechanism"));
                    const auto root=value_text(row.at("root_cause_id"));
                    return identity=="sleep_dependency"||identity=="synchronous_wait"||
                        root=="sleep_dependency"||root=="synchronous_wait";
                };
                const auto suppress_dependency_claim=[](Value& row) {
                    row["mechanism"]="unknown";row["root_cause_id"]="unknown";
                    row["status"]="insufficient";row["impact_ns"]=Value();
                    row["impact_duration_ns"]=Value();row["candidate_impact_ns"]=0;
                    row["causal_claim"]=false;
                };
                for(auto& decision:projected.decisions.items())if(dependency_mechanism(decision))
                    suppress_dependency_claim(decision);
                for(const auto* field:{"hypotheses","validation_hypotheses"})
                    for(auto& decision:projected.finding[field].items())
                        if(dependency_mechanism(decision))suppress_dependency_claim(decision);
                for(auto& receipt:projected.receipts.items())if(dependency_mechanism(receipt)) {
                    receipt["status"]="not_checked";receipt["checked_fact_families"]=Array{};
                    receipt["budget"]=Object{{"status","unavailable"},
                        {"reason","resolved_dependency_query_budget_missing"}};
                    receipt["gaps"]=Array{"resolved_dependency_query_budget_unavailable"};
                }
                // No wait witness may produce only an "unknown" primary
                // verdict. Still record that the requested dependency check
                // did not run; absence is not a completed negative check.
                const auto& rows=projected.receipts.items();
                if(std::none_of(rows.begin(),rows.end(),[](const Value& row){return value_text(row.at("mechanism"))=="sleep_dependency";}))
                    projected.receipts.push(Object{{"id","sleep_dependency_budget_missing"},
                        {"scope",scope_identity(scope)},{"mechanism","sleep_dependency"},{"status","not_checked"},
                        {"checked_fact_families",Array{}},{"evidence_refs",Array{}},
                        {"coverage",Object{{"requested_ns",scope.end_ns-scope.start_ns},{"known_ns",0},
                            {"unknown_ns",scope.end_ns-scope.start_ns},{"complete",false}}},
                        {"budget",Object{{"status","unavailable"},{"reason","resolved_dependency_query_budget_missing"}}},
                        {"gaps",Array{"resolved_dependency_query_budget_unavailable"}}});
                if(dependency_mechanism(projected.finding.at("primary_conclusion")))
                    suppress_dependency_claim(projected.finding["primary_conclusion"]);
            }
        }
        }
        type_stage="frame_responsibility_and_contributions";
        const bool compare_frame=comparison_component||scope.purpose=="baseline_frame_reference"||
            (scope.purpose=="jank"&&comparable_normal_frame(member(reverse_matches(comparison),
                scope.observation.at("observation_id").text().c_str())))||
            (scope.purpose=="jank"&&std::any_of(comparison.items.begin(),comparison.items.end(),[&](const auto& item){
                const auto& match=member(item.comparison,"frame_match");
                return item.target_scope==i&&comparable_normal_frame(match);
            }));
        // Capture local measurements before joint projection and admission. The pair
        // consumes these facts once, without re-running either dependency graph.
        Value witness;
        if(compare_frame) {
            witness=Object{{"thread_id",scope.tid},{"states_ns",member(projected.finding,"states_ns")}};
            // Only the pair consumes this private projection. Keep the original
            // finding intact, including its complete hypotheses and dependency graph.
            witness["native_scheduler_selection"]=member(projected.finding,"native_scheduler_selection");
            witness["analysis_policy"]=Value::object();
            for(const char* key:{"_constraints","constraints"})
                finding_projection::copy_present(witness["analysis_policy"],member(projected.finding,"analysis_policy"),key);
            witness["evidence"]=Value::object();
            for(const char* key:{"java_lock","io_files","d_waits"})
                finding_projection::copy_present(witness["evidence"],member(projected.finding,"evidence"),key);
            Array sleep_rows;
            for(const auto& row:value_array(member(projected.finding,"hypotheses"))) {
                const auto& detail=member(row,"sleep_detail");
                if(!detail.null())sleep_rows.emplace_back(Object{})["sleep_detail"]=detail;
            }
            witness["hypotheses"]=std::move(sleep_rows);
            witness["primary_conclusion"]=Value::object();
            finding_projection::copy_present(witness["primary_conclusion"],member(projected.finding,"primary_conclusion"),"sleep_detail");
            if(!scope.frame_links.empty())
                witness["difference_window"]=measure_difference_window(*store,scope,*display_evidence,control);
            witness["functions"]=compact_function_groups(*measured,true);
            witness["resource_context"]=Value::object();
            witness["resource_context"]["runnable_running_threads"]=measured->metadata.at("runnable_running_threads");
            witness["supply_counterfactual"]=Object{{"branch",running_numbers[0]},
                {"impact_duration_ns",running_numbers[4]},{"counterfactual_estimate_ns",running_numbers[5]},
                {"threshold_ns",running_numbers[6]},{"coverage_ratio",running_ratios[0]}};
            witness["guarded"]=node.guard!=0||lifecycle_ambiguous;
            // Retain every measured lock identity before selecting by delta.
            // The ordinary frame projection deliberately exposes only its top lock.
            std::map<std::string,std::vector<perfsage::Span>> locks;
            for(std::size_t j=0;j+3<packet->java.size();j+=4) {
                const auto caller=packet->java[j];
                if(caller<0||std::size_t(caller)>=packet->java_callers.size())continue;
                for(std::size_t k=0;k+1<packet->segments.size();k+=2) {
                    const I a=std::max(packet->java[j+2],packet->segments[k]);
                    const I b=std::min(packet->java[j+3],packet->segments[k+1]);
                    if(a<b)locks[packet->java_callers[std::size_t(caller)]].emplace_back(a,b);
                }
            }
            Array lock_rows;
            for(auto& entry:locks) {
                const auto spans=perfsage::interval_union(std::move(entry.second));
                I total=0;for(const auto& span:spans)
                    add_checked(total,span.second-span.first,"paired Java lock duration");
                lock_rows.emplace_back(Object{{"caller",entry.first},{"impact_ns",total},{"lock_kind","java_monitor"},
                    {"start_ns",spans.front().first},{"end_ns",spans.back().second}});
            }
            witness["java_locks"]=std::move(lock_rows);
            const auto& sleep=projected.finding.at("sleep_investigation");
            const auto& ranking=value_array(member(sleep,"blocker_ranking"));
            const auto& top=member(sleep,"top_blocker");
            Array blockers;blockers.reserve(ranking.size());
            for(const auto& row:ranking) {
                auto& blocker=blockers.emplace_back(Object{});
                for(const auto* key:{"thread_id","thread_name","contribution_ns","segment_contributions"})
                    finding_projection::copy_present(blocker,row,key);
                if(const auto* pid=store->process_id(value_int(member(row,"thread_id"),-1)))
                    if(const auto* name=store->thread_name(*pid);name&&!name->empty()) {
                        blocker["process_id"]=*pid;
                        blocker["process_name"]=*name;
                    }
                const bool is_top=value_int(member(row,"thread_id"),-1)==value_int(member(top,"thread_id"),-2);
                const auto& result=member(is_top?top:row,"result");
                blocker["result"]=Value::object();
                for(const auto* key:{"primary_conclusion","blocker_state_observation"})
                    finding_projection::copy_present(blocker["result"],result,key);
            }
            witness["blockers"]=std::move(blockers);
        }
        if(unified_frame)projected.finding["frame_work_measurements"]=std::move(projected.decisions);
        else if(frame_participant)projected.finding["frame_work_measurements"]=projected.decisions;
        if(joint.attempted) {
            projected.finding["frame_responsibility_status"]=joint.status;
            if(std::holds_alternative<Object>(joint.responsibility.data))
                projected.finding["frame_responsibility"]=joint.responsibility;
            if(joint.status!="linked"&&joint.status!="main_only"&&joint.status!="not_applicable")
                diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                    {"status","insufficient"},{"reason","post_and_wait_joint_analysis_"+joint.status}});
        }
        projected.finding["thread_identity"]=Object{{"status",incarnations>1?"multiple_incarnations":
            incarnations==1?"single_incarnation":"lifecycle_unavailable"},{"incarnations",std::move(scope_lifecycles)}};
        Array frame_decisions,frame_receipts;Value joint_work_observation;
        std::set<PreviewCauseBinding> preview_component_bindings;
        std::vector<Value> frame_measurements;frame_measurements.reserve(joint.components.size()+1);
        std::vector<FrameWorkParticipant> frame_participants;
        const auto retain_measurement=[&](I tid,const char* role,const ScopeEvidence* facts,const Value& finding) {
            auto& snapshot=frame_measurements.emplace_back(Object{});
            for(const auto* key:{"frame_work_measurements","frame_work_supply","frame_work_supply_allowed"})
                snapshot[key]=member(finding,key);
            if(tid==scope.tid) {
                // The graph owns this frame's actual wait interval even when
                // the participant measurements came from absolute projection.
                const auto& blocker=member(member(projected.finding,"sleep_investigation"),"top_blocker");
                snapshot["main_wait"]=member(blocker,"representative_segment");
            }
            frame_participants.push_back({tid,role,facts,&snapshot});
        };
        Value absolute_primary;
        if(unified_frame) {
            retain_measurement(scope.tid,"main",measured.get(),
                paired?absolute_projection.finding:projected.finding);
            projected.receipts=Array{};
        } else absolute_primary=std::move(absolute_projection.finding["primary_conclusion"]);
        // The absolute audit has its own owner above. Do not carry the entire
        // second verdict and scheduler evidence through recursive components.
        absolute_projection=ProjectedFrame{};
        // Only analyze_frame_work supplies unified decisions and receipts.
        // Keep the measurements above, skip the discarded participant merge.
        if(!unified_frame) {
            const char* main_role=scope.frame_links.empty()?"thread":"main";
            for(auto& row:projected.decisions.items())
                append_frame_unique(frame_decisions,std::move(row),scope.tid,main_role,"thread_evidence");
            for(auto& row:projected.receipts.items())
                append_frame_unique(frame_receipts,std::move(row),scope.tid,main_role,"additional_scope_evidence");
        }
        const bool direct_frame=direct_cards&&(scope.purpose=="jank"||scope.purpose=="baseline_frame_reference");
        // Content previews carry their own pinned call sets and admission audit.
        // Leave those and evictable sources on the original eager path.
        const bool defer_preview=(direct_frame||use==InvestigationUse::deferred_render)&&
            source.entry->residency_index==std::size_t(-1)&&
            value_array(member(member(scope.observation,"content_path_validation"),"paths")).empty();
        if(joint.ready) {
            Array components,render_tids;
            facts::reserve_value_append(components,joint.components.size());
            const auto state_values=[](const ScopeEvidence& facts) {
                Object states;for(std::size_t state=0;state<kStateNames.size();++state)
                    states[kStateNames[state]]=facts.states_ns[state];
                return Value(std::move(states));
            };
            Array thread_states{Object{{"thread_id",scope.tid},{"states_ns",state_values(*display_evidence)},
                {"unknown_ns",measured->unknown_ns}}};
            for(const auto& joined:joint.components) {
                ScopePlan component_plan;component_plan.scopes.push_back(joined.scope);
                EvidenceSet component_evidence;component_evidence.scopes.push_back(joined.evidence);
                ComparisonPlan component_comparison;
                auto component=investigate_scopes_impl(sources,component_plan,component_evidence,
                    component_comparison,query,analysis_policy,budget_state,control,effective_profile,{},compare_frame,unified_frame,
                    defer_preview?InvestigationUse::deferred_render:InvestigationUse::render);
                Array frame_identities;for(const auto identity:joined.frame_identities)frame_identities.emplace_back(identity);
                render_tids.emplace_back(joined.thread_id);
                thread_states.emplace_back(Object{{"thread_id",joined.thread_id},
                    {"states_ns",state_values(*joined.evidence)},{"unknown_ns",joined.evidence->unknown_ns}});
                if(!component.findings.items().empty()) {
                    Value component_finding=std::move(component.findings.items().front());
                    if(compare_frame) {
                        auto& fields=std::get<Object>(component_finding.data);
                        auto child=fields.extract("_frame_measurements");
                        if(!child.empty()) {
                            auto& raw=child.mapped();
                            raw["thread_name"]=store->thread_name(joined.thread_id)?Value(*store->thread_name(joined.thread_id)):Value();
                            raw["thread_role"]="render";
                            if(witness.at("components").null())witness["components"]=Array{};
                            if(!component_finding.at("_paired_function_groups").null())
                                component_finding["_paired_function_groups"]=I(witness.at("components").items().size());
                            witness["components"].push(std::move(raw));
                        }
                    }
                    if(unified_frame)retain_measurement(joined.thread_id,"render",joined.evidence.get(),component_finding);
                    component_finding["thread_role"]="render";
                    component_finding["frame_identities"]=frame_identities;
                    Object part{{"thread_id",joined.thread_id},{"thread_role","render"}};
                    part.emplace("frame_identities",std::move(frame_identities));
                    part.emplace("finding",std::move(component_finding));
                    components.emplace_back(std::move(part));
                }
                if(!unified_frame) {
                    for(auto& row:component.decisions.items()) {
                        if(value_text(member(row,"status"))=="supported")preview_component_bindings.insert(
                            preview_cause_binding(scope_identity(joined.scope),joined.thread_id,row));
                        append_frame_unique(frame_decisions,std::move(row),joined.thread_id,"render","thread_evidence");
                    }
                    for(auto& row:component.explanation_receipts.items())
                        append_frame_unique(frame_receipts,std::move(row),joined.thread_id,"render","additional_scope_evidence");
                }
                if(component.diagnostics.at("status").text()=="partial")
                    diagnostics.emplace_back(Object{{"ordinal",I(scope.ordinal)},
                        {"status","insufficient"},{"reason","render_component_investigation_partial"},
                        {"thread_id",joined.thread_id},{"diagnostics",component.diagnostics}});
            }
            projected.finding["frame_components"]=std::move(components);
            projected.finding["render_thread_ids"]=std::move(render_tids);
            projected.finding["frame_responsibility"]=joint.responsibility;
            Value scheduler=joint.responsibility;
            scheduler["thread_states"]=std::move(thread_states);
            if(joint.components.size()==1)scheduler["render_thread_id"]=joint.components.front().thread_id;
            const bool rs=value_text(member(scheduler,"frame_association"))=="rs_render_vsync";
            projected.finding[rs?"joint_frame_scope":"android_frame_scope"]=std::move(scheduler);
            projected.finding["analysis_states_ns"]=state_values(*measured);
            projected.finding["states_ns"]=state_values(*display_evidence);
            projected.finding["frame_display_states_ns"]=state_values(*display_evidence);
            projected.finding["frame_display_unknown_ns"]=display_evidence->unknown_ns;
        }
        const auto make_track=[&](const ScopeDescriptor& track_scope,const ScopeEvidence& track_evidence,
                const char* role) {
            const auto* thread_name=source.store->thread_name(track_scope.tid);
            // frame_preview builds slices from source_calls, never from aggregate groups.
            Value track=Object{{"thread_id",track_scope.tid},{"thread_role",role},
                {"thread_key","native-thread:"+std::to_string(track_scope.tid)},
                {"thread_name",thread_name?Value(*thread_name):Value()},
                {"scope_ranges",track_evidence.metadata.at("ranges")},
                {"coverage",track_evidence.metadata.at("coverage")}};
            if(!defer_preview&&!evidence_only)track["states"]=exact_state_timeline(*source.store,track_scope,
                exact_ranges(track_evidence,track_scope),control);
            return track;
        };
        Array frame_links;for(const auto& link:scope.frame_links)frame_links.emplace_back(Object{
            {"thread_id",link.tid},{"frame_identity",link.frame_identity},
            {"start_ns",link.start_ns},{"end_ns",link.end_ns},{"role",link.role}});
        Array tracks;tracks.reserve(1+joint.components.size());
        tracks.push_back(make_track(scope,*display_evidence,scope.frame_links.empty()?"thread":"main"));
        std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>> preview_participants{{scope,display_evidence}};
        if(joint.ready)for(const auto& component:joint.components)
        {
            tracks.push_back(make_track(component.scope,*component.evidence,"render"));
            preview_participants.emplace_back(component.scope,component.evidence);
        }
        const auto profile=value_text(measured->metadata.at("profile"));
        const auto investigation_profile=effective_profile.empty()?profile:effective_profile;
        const bool deep_profile=investigation_profile=="all"||investigation_profile=="deep";
        WindowPreviewSeeds content_seeds;
        const auto content_preview_audit=append_saved_content_preview_participants(source,scope,query,tracks,
            preview_participants,content_seeds,control);
        const auto& function_status=measured->metadata.at("fact_family_status").at("function_calls");
        const bool trace_window_complete=value_bool(measured->metadata.at("coverage").at("complete"),false)&&
            value_text(function_status)=="queried"&&
            std::all_of(preview_participants.begin(),preview_participants.end(),[](const auto& part){
                return value_bool(part.second->metadata.at("coverage").at("complete"),false);
            });
        projected.finding["query_profile"]=profile;
        projected.finding["analysis_depth"]=deep_profile?"deep":"shallow";
        if(!evidence_only) {
            // The pair witness is the same ordered grouping with two extra
            // bounds. Keep one owner until all target/reference pairs finish.
            // A partial reference transfers the witness alone to a different
            // unassessed row, so the ownership marker stays on this finding.
            if(direct_cards&&compare_frame&&(direct_frame||comparison_component))
                projected.finding["_paired_function_groups"]=true;
            else projected.finding["functions"]=compact_function_groups(*measured);
            projected.finding["grouping_call_structure"]=grouping_call_structure(*measured);
        }
        type_stage="frame_work_facts";
        projected.finding["native_frame_work_facts"]=frame_work_facts(*store,scope,*measured,control,compact_frequencies);
        projected.finding["scheduler_transitions"]=projected.finding.at("native_frame_work_facts").at("scheduler_transitions");
        auto& frame_work=projected.finding["native_frame_work_facts"];
        if(scope.purpose!="lock_owner_dependency"&&deep_profile&&query_budget.complete) {
            // Resolve first, then reuse this exact production investigation
            // entry with the lock's disjoint intervals. Never query an owner's
            // whole frame and never run a second lock-specific decision policy.
            auto& scene=frame_work["scenario_evidence"];
            auto& observations=scene["lock_owner_observations"];
            struct LockQuery {Value group;I tid=0,wait_ns=0;std::vector<std::pair<I,I>> spans;};
            std::map<std::string,std::vector<std::pair<I,I>>> group_waits;
            std::map<std::string,std::vector<std::pair<I,I>>> full_group_waits;
            std::map<std::string,LockQuery> owners;
            for(const auto& observation:value_array(observations)) {
                const auto& group=member(observation,"lock_group");const auto group_key=group.json();
                const I tid=value_int(member(observation,"thread_id"),0);
                for(const auto& span:value_array(member(observation,"intervals"))) {
                    const I a=value_int(member(span,"start_ns"),0),b=value_int(member(span,"end_ns"),0);if(a>=b)continue;
                    full_group_waits[group_key].emplace_back(a,b);
                    if(b-a<query_budget.minimum_sleep_ns)continue;
                    group_waits[group_key].emplace_back(a,b);
                    if(tid>0) {auto& entry=owners[group_key+":"+std::to_string(tid)];entry.group=group;entry.tid=tid;entry.spans.emplace_back(a,b);}
                }
            }
            const I minimum=perfsage::unit::scoped_impact_threshold(scope);
            std::map<std::string,I> group_ns,full_group_ns;
            for(auto& entry:group_waits)
                for(const auto& span:perfsage::interval_union(std::move(entry.second)))group_ns[entry.first]+=span.second-span.first;
            for(auto& entry:full_group_waits)
                for(const auto& span:perfsage::interval_union(std::move(entry.second)))full_group_ns[entry.first]+=span.second-span.first;
            std::vector<std::pair<std::string,LockQuery*>> ranked;
            for(auto& entry:owners) {
                auto& owner=entry.second;owner.spans=perfsage::interval_union(std::move(owner.spans));
                for(const auto& span:owner.spans)owner.wait_ns+=span.second-span.first;
                ranked.emplace_back(entry.first,&owner);
            }
            std::stable_sort(ranked.begin(),ranked.end(),[](const auto& a,const auto& b){return a.second->wait_ns>b.second->wait_ns;});
            I remaining=value_int(member(projected.finding,"dependency_remaining_nodes"),query_budget.nodes);
            Array owner_results;
            for(const auto& entry:ranked) {
                check_cancel(control);const auto& owner=*entry.second;const auto group=owner.group.json();
                if(group_ns[group]<minimum)continue;
                const auto& ranges=owner.spans;if(ranges.empty())continue;
                const I total=full_group_ns[group],owner_minimum=(total/10000+I(total%10000!=0))*1000;
                Value receipt=Object{{"lock_group",owner.group},{"thread_id",owner.tid},{"intervals",Array{}},
                    {"contribution_ns",owner.wait_ns},{"lock_wait_ns",total},{"minimum_contribution_ns",owner_minimum},
                    {"analysis_status","not_checked"},{"reason","lock_dependency_budget_or_cycle"}};
                for(const auto& range:ranges)receipt["intervals"].push(Object{{"start_ns",range.first},{"end_ns",range.second}});
                // User-selected 10% of this lock's measured wait union. Filter
                // before consuming shared query/depth budget; equality passes.
                if(owner.wait_ns<owner_minimum) {
                    receipt["analysis_status"]="filtered";receipt["reason"]="lock_owner_wait_share_below_10_percent";
                    owner_results.push_back(std::move(receipt));continue;
                }
                // The Sleep/D graph may already have spent the shared node on this
                // exact owner. A wider span (even for the same TID) cannot be reused.
                const Value* saved_owner=nullptr;
                for(const auto* field:{"sleep_investigation","d_wakeup_investigation"}) {
                    const auto& investigation=member(projected.finding,field);
                    for(const auto& worker:value_array(member(investigation,"blocker_ranking"))) {
                        if(value_int(member(worker,"thread_id"),-1)!=owner.tid)continue;
                        const auto& spans=value_array(member(worker,"intervals"));
                        if(spans.size()!=ranges.size()||!std::equal(spans.begin(),spans.end(),ranges.begin(),
                            [](const auto& span,const auto& range){
                                return value_int(member(span,"start_ns"),-1)==range.first&&
                                       value_int(member(span,"end_ns"),-1)==range.second;
                            }))continue;
                        const auto& top=member(investigation,"top_blocker");
                        const auto& result=member(value_int(member(top,"thread_id"),-1)==owner.tid?top:worker,"result");
                        if(!member(result,"primary_conclusion").null())saved_owner=&result;
                    }
                    if(saved_owner)break;
                }
                if(saved_owner) {
                    receipt["analysis_status"]="analyzed";receipt["reason"]=Value();
                    receipt["reused_dependency"]=true;receipt["result"]=*saved_owner;
                    owner_results.push_back(std::move(receipt));continue;
                }
                auto ancestry=scope.dependency_ancestry;ancestry.push_back(scope.tid);
                if(remaining>0&&ancestry.size()<=std::size_t(query_budget.depth)&&
                        std::find(ancestry.begin(),ancestry.end(),owner.tid)==ancestry.end()) {
                    --remaining;
                    ScopeDescriptor local;local.source_index=scope.source_index;local.tid=owner.tid;
                    local.start_ns=ranges.front().first;local.end_ns=ranges.back().second;
                    local.purpose="lock_owner_dependency";local.dependency_ancestry=ancestry;
                    const auto id=current_id+":lock:"+sha256_bytes(entry.first+receipt["intervals"].json()).substr(0,16);
                    local.observation=Object{{"observation_id",id},{"source_id",source.descriptor.at("source_id")},
                        {"side",source.descriptor.at("side")},{"thread_id",owner.tid},
                        {"metric_kind","dependency"},{"start_ns",local.start_ns},{"end_ns",local.end_ns},
                        {"scope",Object{{"platform",member(member(scope.observation,"scope"),"platform")}}}};
                    if(startup_objective)local.observation["metric_kind"]="startup";
                    ScopeRequest request;request.source_index=scope.source_index;request.tid=owner.tid;request.profile="all";
                    request.identity=Object{{"purpose",local.purpose},{"observation_id",id}};
                    for(const auto& range:ranges)request.ranges.push_back({owner.tid,range.first,range.second});
                    auto observed=query.query(request);
                    if(observed) {
                        ScopePlan local_plan;local_plan.scopes.push_back(local);EvidenceSet local_facts;local_facts.scopes.push_back(observed);
                        Value local_policy=analysis_policy;
                        if(!local_policy["_query_budget"].null()) {
                            local_policy["_query_budget"]["max_investigation_nodes"]=remaining;
                            local_policy["_query_budget"]["max_wakeup_depth"]=std::max<I>(0,query_budget.depth-1);
                        }
                        ComparisonPlan none;
                        auto analyzed=investigate_scopes_impl(sources,local_plan,local_facts,none,query,local_policy,
                            budget_state,control,"all",{},false,false,InvestigationUse::lock_owner);
                        if(!analyzed.findings.items().empty()) {
                            auto& child=analyzed.findings.items().front();Value saved=Object{};
                            for(const char* key:{"thread_id","thread_name","start_ns","end_ns","states_ns","unknown_ns","primary_conclusion","hypotheses","sleep_investigation","thread_identity","resource_context","native_scheduler_selection"})
                                if(!member(child,key).null())saved[key]=std::move(child[key]);
                            receipt["result"]=std::move(saved);receipt["analysis_status"]="analyzed";receipt["reason"]=Value();
                            remaining=std::min(remaining,value_int(member(child,"dependency_remaining_nodes"),remaining));
                        }
                    }
                }
                owner_results.push_back(std::move(receipt));
            }
            scene["lock_dependency_results"]=std::move(owner_results);
            projected.finding["dependency_remaining_nodes"]=remaining;
        }
        append_buffer_dependencies(frame_work,scope,*measured,projected.finding.at("sleep_investigation"),
            query,analysis_policy,control);
        // sleep_facts resolves the marker against the owning finding. A direct
        // render participant has its own graph, never its parent's graph.
        const bool card_root=!frame_participant&&scope.purpose!="aosp_frame_context"&&scope.purpose!="lock_owner_dependency";
        const bool direct_participant=direct_cards&&frame_participant&&scope.purpose=="render_component";
        if(!evidence_only&&!projected.finding.at("sleep_investigation").null()) {
            if(direct_participant||(card_root&&value_bool(member(member(analysis_policy,"_native_execution"),"share_frame_sleep"))))
                frame_work["_sleep_from_finding"]=true;
            else frame_work["sleep_investigation"]=projected.finding.at("sleep_investigation");
        }
        // The direct finalizer discards the work-fact mirrors. Deferred
        // checkpoints still need their original, pre-suppression snapshots.
        if(card_root&&direct_cards)frame_work["_defer_card_evidence"]=true;
        else if(!direct_participant&&!evidence_only)for(const auto* key:{"d_wakeup_investigation","frame_components"})
            if(!projected.finding.at(key).null())frame_work[key]=projected.finding.at(key);
        for(const auto* key:{"thread_identity","android_frame_scope","joint_frame_scope","states_ns","unknown_ns"})
            if(!projected.finding.at(key).null())frame_work[key]=projected.finding.at(key);
        if(const auto* name=store->thread_name(scope.tid))frame_work["thread_name"]=*name;
        if(const auto* pid=store->process_id(scope.tid))if(const auto* name=store->thread_name(*pid))frame_work["process_name"]=*name;
        if(direct_frame) {
            // Supplementary work can read the owning components in frame order.
            // Indices survive population moves; no pointer leaves this finding.
            frame_work["_card_context_calls"]=Array{};
        } else {
            Array render_work;
            for(const auto& component:value_array(projected.finding.at("frame_components"))) {
                const auto& work=member(member(component,"finding"),"native_frame_work_facts");
                const auto& functions=value_array(member(work,"functions"));
                facts::reserve_value_append(render_work,functions.size());
                for(auto function:functions){
                    function["association"]="vsync_linked_render_thread";render_work.push_back(std::move(function));
                }
            }
            frame_work["associated_render_functions"]=std::move(render_work);
        }
        Array context_gaps,context_components;
        const auto context=incarnations>1?std::vector<JointFrameEvidence::Component>{}:
            query_aosp_frame_context(source,scope,*display_evidence,query,control,profile,analysis_policy,context_gaps);
        facts::reserve_value_append(context_components,context.size());
        for(const auto& part:context) {
            ScopePlan context_plan;context_plan.scopes.push_back(part.scope);
            EvidenceSet context_evidence;context_evidence.scopes.push_back(part.evidence);
            ComparisonPlan context_comparison;
            auto extra=investigate_scopes_impl(sources,context_plan,context_evidence,context_comparison,
                query,analysis_policy,budget_state,control,effective_profile,{},false,false,
                direct_frame?InvestigationUse::card_context:InvestigationUse::context);
            const char* role=part.thread_id==scope.tid?"main":"render";
            if(!unified_frame)for(auto& decision:extra.decisions.items()) {
                I impact=value_int(decision.at("impact_duration_ns"),0);
                if(impact==0)impact=value_int(decision.at("candidate_impact_ns"),0);
                if(impact==0)impact=value_int(member(member(decision,"function_detail"),"equivalent_exclusive_running_ns"),0);
                if(value_text(decision.at("status"))=="supported"&&
                    impact>=perfsage::unit::scoped_impact_threshold(scope)) {
                    preview_component_bindings.insert(preview_cause_binding(scope_identity(part.scope),part.thread_id,decision));
                    append_frame_unique(frame_decisions,std::move(decision),part.thread_id,role,"thread_evidence");
                }
            }
            if(!unified_frame)for(auto& receipt:extra.explanation_receipts.items())
                append_frame_unique(frame_receipts,std::move(receipt),part.thread_id,role,"additional_scope_evidence");
            if(direct_frame) {
                check_cancel(control);
                // Context scopes have no frame links: the child used this exact
                // bounded evidence, without joint-frame Sleep subtraction.
                auto& refs=frame_work["_card_context_calls"].items();
                if(!extra.findings.items().empty()&&!member(member(extra.findings.items().front(),
                        "native_frame_work_facts"),"functions").null()) {
                    refs.emplace_back(I(context_components.size()));
                } else {
                    // An unassessed scope can still have measured markers.
                    auto work=frame_work_facts(*store,part.scope,*part.evidence,control);
                    auto& record=refs.emplace_back(Object{{"thread_role",role},
                        {"start_ns",part.scope.start_ns},{"end_ns",part.scope.end_ns}});
                    record["functions"]=std::move(work["functions"]);
                }
            } else {
                auto context_facts=frame_work_facts(*store,part.scope,*part.evidence,control);
                const char* field=part.thread_id==scope.tid?"associated_pre_frame_functions":"associated_render_functions";
                if(frame_work.at(field).null())frame_work[field]=Array{};
                facts::reserve_value_append(frame_work[field].items(),context_facts.at("functions").items().size());
                for(auto& fn:context_facts["functions"].items()) {
                    fn["association"]=part.thread_id==scope.tid?"preceding_application_frame":"vsync_linked_render_thread";
                    fn["evidence_scope"]="aosp_frame_context";
                    fn["context_start_ns"]=part.scope.start_ns;fn["context_end_ns"]=part.scope.end_ns;
                    frame_work[field].push(std::move(fn));
                }
            }
            if(!extra.findings.items().empty()) {
                Object component{{"thread_id",part.thread_id},{"thread_role",role},
                    {"start_ns",part.scope.start_ns},{"end_ns",part.scope.end_ns}};
                component.emplace("finding",std::move(extra.findings.items().front()));
                if(!direct_frame) {
                    component.emplace("continuation",std::move(extra.continuation));
                    component.emplace("diagnostics",std::move(extra.diagnostics));
                }
                context_components.emplace_back(std::move(component));
            }
        }
        if(!context_components.empty())projected.finding["aosp_frame_context_components"]=std::move(context_components);
        if(!context_gaps.empty())projected.finding["aosp_frame_context_gaps"]=std::move(context_gaps);
        projected.finding["resource_context"]=Value::object();
        for(const auto* key:{"resource_measurements","runnable_running_threads","runnable_observations","fact_family_status"})
            projected.finding["resource_context"][key]=measured->metadata.at(key);
        projected.finding["frame_timeline"]=Object{
            {"status",scope.frame_links.empty()?"scope_only":"frame_linked"},
            {"start_ns",scope.start_ns},{"end_ns",scope.end_ns},{"frame_links",frame_links},
            {"responsibility",projected.finding.at("frame_responsibility")}};
        type_stage="io_context";
        Array io_requests;
        std::vector<std::pair<I,I>> io_scopes;
        const auto& io_states=source.store->state_rows(scope.tid);
        if(measured->states_ns[4]>0)for(auto cursor=std::lower_bound(io_states.begin(),io_states.end(),scope.start_ns,
                [](const facts::State& state,I stamp){return state.end()<=stamp;});
                cursor!=io_states.end()&&cursor->start()<scope.end_ns;++cursor){const auto& state=*cursor;
            if(state.kind==5)
                for(const auto& span:exact){const auto lo=std::max(state.start(),span.first),hi=std::min(state.end(),span.second);
                    if(lo<hi)io_scopes.emplace_back(lo,hi);}
        }
        // Filemap points can be emitted while Running, before the IO wait.
        // Match EvidencePacket's exact scope for identity conversion; keep
        // io_scopes below for access/wait attribution, not file identity.
        if(measured->states_ns[4]>0)if(const auto* index=io_source_index(query,scope.source_index))
            for(const auto* event:index->query(scope.tid,scope.start_ns,scope.end_ns,exact,control.cancelled)) {
                const auto& marker=event->metadata;
                if(marker.at("dev").null()||(marker.at("ino").null()&&marker.at("ino_text").null()))continue;
                io_requests.push_back(marker.project());
            }
        projected.finding["kernel_wait_context"]=Object{{"io_requests",std::move(io_requests)}};
        if(!io_scopes.empty())if(auto* native=dynamic_cast<UnitQueryPort*>(&query)) {
            const auto access=native->io_access_context(scope.source_index,scope.tid,scope.start_ns,scope.end_ns,io_scopes);
            for(const auto& field:std::get<Object>(access.data))
                projected.finding["kernel_wait_context"][field.first]=field.second;
        }
        type_stage="finding_projection_and_cause_binding";
        Value selection=Object{{"observation_id",scope.observation.at("observation_id")},
            {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
            {"purpose",scope.purpose},{"source_id",source.descriptor.at("source_id")},
            {"side",source.descriptor.at("side")}};
        const auto& wrapped_metric=member(scope.observation,"metric");
        const auto& metric=std::holds_alternative<Object>(wrapped_metric.data)?wrapped_metric:scope.observation;
        selection["metric_kind"]=member(metric,"metric_kind");
        const auto& original_selection=scope.observation.at("selection").null()?
            scope.observation.at("selection_hint"):scope.observation.at("selection");
        if(std::holds_alternative<Object>(original_selection.data))
            for(const auto& field:std::get<Object>(original_selection.data))selection[field.first]=field.second;
        else selection["selected"]=value_text(source.descriptor.at("side"))=="target"&&
            value_text(member(metric,"metric_kind"))=="jank"&&value_int(member(metric,"count"),0)>0;
        projected.finding["selection"]=std::move(selection);
        const auto metric_kind=value_text(member(metric,"metric_kind"));
        projected.finding["metric_kind"]=member(metric,"metric_kind");
        projected.finding["metric_id"]=member(metric,"metric_id");
        projected.finding["count"]=member(metric,"count");
        projected.finding["scope"]=member(metric,"scope");
        for(const auto* key:{"normalized_function","top_function"})
            if(!scope.observation.at(key).null())projected.finding[key]=scope.observation.at(key);
        projected.finding["observation_id"]=member(scope.observation,"observation_id").null()?
            member(scope.observation,"id"):member(scope.observation,"observation_id");
        projected.finding["analysis_purpose"]=metric_kind=="jank"&&scope.purpose=="jank"?
            Value("frame_root_cause"):Value(scope.purpose);
        const auto& original_plan=scope.observation.at("investigation_plan");
        projected.finding["investigation_plan"]=std::holds_alternative<Object>(original_plan.data)?
            original_plan:Value(Object{{"profile",profile},{"fact_families",measured->metadata.at("fact_families")},
                {"reason","native_scope_query"}});
        const auto& descriptor=source.descriptor;
        projected.finding["source_id"]=descriptor.at("source_id");
        projected.finding["trace_id"]=member(scope.observation,"trace_id").null()?
            source.descriptor.at("trace_id"):member(scope.observation,"trace_id");
        projected.finding["side"]=descriptor.at("side");
        projected.finding["source_status"]=Object{{"status",value_text(descriptor.at("status"),"available")},
            {"source_id",descriptor.at("source_id")},{"side",descriptor.at("side")},
            {"source_snapshot",descriptor.at("dependency_source_snapshot").null()?
                Value(Object{{"source_id",descriptor.at("source_id")},{"sha256",descriptor.at("sha256")}}):
                descriptor.at("dependency_source_snapshot")},
            {"diagnostics",source.diagnostics},{"fact_capabilities",source.store->metadata.at("fact_capabilities")},
            {"quality_issue_count",I(std::min<std::uint64_t>(source.store->quality_count,
                static_cast<std::uint64_t>(kMaxExact)))}};
        bool observation_allowed=false;
        if(unified_frame||scope.purpose=="jank"||scope.purpose=="baseline_frame_reference") {
            observation_allowed=!node.guard&&!lifecycle_ambiguous&&thread_allowed(analysis_policy,scope.tid)&&
                !excluded[0]&&!excluded[1]&&!excluded[8]&&
                !projected.finding.at("source_id").text().empty()&&
                !projected.finding.at("observation_id").text().empty()&&
                (source.descriptor.at("status").text()=="observed"||source.descriptor.at("status").text()=="available");
            for(const auto& part:frame_participants)observation_allowed&=thread_allowed(analysis_policy,part.tid);
            for(const auto& name:value_array(constraint_policy(analysis_policy).at("exclude_mechanisms")))
                if(name.text()=="thread_high_load"||name.text()=="unknown_cpu_execution")observation_allowed=false;
        }
        const bool share_scope=direct_cards&&card_root&&use==InvestigationUse::root;
        if(unified_frame) {
            if(frame_participants.size()!=joint.components.size()+1)
                throw std::runtime_error("frame participant measurement missing after query");
            auto frame=analyze_frame_work(scope,frame_participants,control,observation_allowed&&scope.purpose=="jank");
            frame_participants.clear();
            frame_measurements.clear();
            // analyze_frame_work binds every candidate to this frame, including
            // renderer candidates. Keep field presence (the unknown fallback
            // has none) without copying the observation into each projection.
            if(share_scope) {
                for(auto& candidate:frame.metadata["candidate_audit"].items())
                    candidate["frame_scope_identity"]=Value();
                for(auto& decision:frame.decisions)
                    if(!member(decision,"frame_scope_identity").null())decision["frame_scope_identity"]=Value();
            }
            joint_work_observation=std::move(frame.work_observation);
            frame.metadata["delegated_main_sleep_ns"]=member(joint.responsibility,"delegated_sleep_ns");
            frame.metadata["delegated_main_sleep_ranges"]=member(joint.responsibility,"delegated_sleep_ranges");
            projected.finding["frame_analysis"]=std::move(frame.metadata);
            projected.finding["decision_scope"]="frame";
            frame_decisions=std::move(frame.decisions);frame_receipts=std::move(frame.receipts);
            projected.finding["conclusion_order"]="impact_descending";
            projected.finding["validation_hypotheses"]=frame_decisions;
            for(const auto& decision:frame_decisions)for(const auto& component:joint.components)
                if(value_int(member(decision,"thread_id"),-1)==component.thread_id)
                    preview_component_bindings.insert(preview_cause_binding(scope_identity(component.scope),component.thread_id,decision));
        }
        const auto observation_id=value_text(scope.observation.at("observation_id"));
        for(auto& decision:frame_decisions)facts::gate_trace_conclusion(decision,source.store->metadata.at("trace_integrity"));
        if(value_text(projected.finding.at("conclusion_order"))=="impact_descending")
            std::stable_sort(frame_decisions.begin(),frame_decisions.end(),[](const Value& a,const Value& b){
                const bool left=value_text(a.at("status"))=="supported",right=value_text(b.at("status"))=="supported";
                if(left!=right)return left;
                return value_number(a.at("impact_duration_ns"),-1)>value_number(b.at("impact_duration_ns"),-1);
            });
        Array decision_ids;
        std::map<I,Value> blocked_subjects;
        for(auto& decision:frame_decisions) {
            if(!std::holds_alternative<Object>(decision.data))continue;
            const auto mechanism=value_text(decision.at("mechanism"));
            if((mechanism=="sleep_dependency"||mechanism=="synchronous_wait")&&
                value_int(decision.at("thread_id"),scope.tid)==scope.tid) {
                auto& detail=decision["sleep_detail"];const I blocker=value_int(member(detail,"blocker_thread_id"),-1);
                if(blocker>0) {
                    auto found=blocked_subjects.find(blocker);
                    if(found==blocked_subjects.end())found=blocked_subjects.emplace(blocker,dependency_subject(projected.finding,detail,control)).first;
                    detail["blocked_subject"]=found->second;
                    if(value_text(found->second.at("kind"))=="function")detail["blocked_function"]=found->second.at("name");
                }
            }
            grouping::project_cause_display(decision);
            const auto mechanism_id=value_text(decision.at("root_cause_id"));
            const auto signature=decision.at("signature_key");
            const Value identity=Array{descriptor.at("source_id"),Value(observation_id),
                Value(mechanism_id),decision.at("thread_id"),decision.at("thread_role"),signature};
            const auto decision_id=stable_native_id("decision",identity);
            decision["id"]=decision_id;decision["source_id"]=descriptor.at("source_id");
            decision["observation_id"]=observation_id;decision["trace_id"]=scope.observation.at("trace_id");
            decision["side"]=descriptor.at("side");decision["metric_kind"]=member(metric,"metric_kind");
            decision["scope_identity"]=share_scope?Value():scope_identity(scope);
            // Workflow audit projection of the already computed verdict.
            // This does not promote evidence or alter hypothesis ordering.
            if(decision.at("action").null())decision["action"]="evaluate_mechanism_witness";
            if(decision.at("outcome").null())decision["outcome"]=decision.at("status");
            for(const auto& receipt:frame_receipts)
                if(value_text(receipt.at("mechanism"))==mechanism_id&&
                    value_int(receipt.at("thread_id"),value_int(decision.at("thread_id"),scope.tid))==
                        value_int(decision.at("thread_id"),scope.tid)) {
                    decision["decision_audit"]=Object{{"source","native_frame_kernel"},
                        {"action",decision.at("action")},{"outcome",decision.at("outcome")},
                        {"reason",decision.at("reason")},{"checked_fact_families",receipt.at("checked_fact_families")},
                        {"coverage",receipt.at("coverage")},{"budget",receipt.at("budget")},
                        {"gaps",receipt.at("gaps")},{"signature_key",receipt.at("signature_key")}};
                    break;
                }
            decision_ids.emplace_back(decision_id);
        }
        for(auto& receipt:frame_receipts)for(const auto& decision:frame_decisions)
            if(value_text(receipt.at("mechanism"))==value_text(decision.at("root_cause_id"))&&
                    value_int(receipt.at("thread_id"),value_int(decision.at("thread_id"),scope.tid))==
                        value_int(decision.at("thread_id"),scope.tid)) {
                receipt["decision_id"]=decision.at("id");break;
            }
        projected.finding["decision_ids"]=std::move(decision_ids);
        // The first deterministic decision remains the primary conclusion.
        // Publish its completed audit envelope too; do not retain a stale
        // pre-audit copy with a different shape from hypotheses.front().
        if(!frame_decisions.empty())projected.finding["primary_conclusion"]=frame_decisions.front();
        // A unified parent consumes only its renderer finding. Its own frame
        // kernel supplies the ledger, including every participant's audit.
        if(frame_participant) {
            projected.finding["hypotheses"]=std::move(frame_decisions);
            frame_receipts.clear();
        } else projected.finding["hypotheses"]=frame_decisions;
        type_stage="frame_preview";
        // A renderer can also be a blocker outside its same-frame callback.
        // Display the union of those already-investigated ranges on the existing
        // renderer track; do not change the frame/component analysis evidence.
        const auto& dependency_nodes=value_array(member(member(projected.finding,"wakeup_source_graph"),"nodes"));
        for(std::size_t index=0;index<preview_participants.size();++index) {
            if(value_text(tracks[index].at("thread_role"))!="render")continue;
            auto& participant=preview_participants[index];
            auto ranges=exact_ranges(*participant.second,participant.first);
            const auto original_ranges=ranges;
            for(const auto& node:dependency_nodes) {
                if(value_int(member(node,"thread_id"),-1)!=participant.first.tid)continue;
                const I a=value_int(member(node,"start_ns"),-1),b=value_int(member(node,"end_ns"),-1);
                if(a>=0&&b>a)ranges.emplace_back(a,b);
            }
            std::sort(ranges.begin(),ranges.end());std::vector<std::pair<I,I>> joined;
            for(const auto& range:ranges) {
                if(!joined.empty()&&range.first<=joined.back().second)
                    joined.back().second=std::max(joined.back().second,range.second);
                else joined.push_back(range);
            }
            if(joined==original_ranges)continue;
            ScopeRequest request;request.source_index=scope.source_index;request.tid=participant.first.tid;
            request.profile=profile;request.identity=Object{{"purpose","render_preview_analyzed_ranges"}};
            for(const auto& range:joined)request.ranges.push_back({request.tid,range.first,range.second});
            auto facts=query.query(request);
            if(!facts)throw std::runtime_error("renderer analyzed-range preview facts unavailable");
            participant.first.start_ns=joined.front().first;participant.first.end_ns=joined.back().second;
            participant.second=std::move(facts);
            tracks[index]=make_track(participant.first,*participant.second,"render");
        }
        append_rs_cycle_preview(source,scope,query,tracks,preview_participants,control);
        auto preview_scope=scope;
        for(const auto& part:preview_participants) {
            preview_scope.start_ns=std::min(preview_scope.start_ns,part.first.start_ns);
            preview_scope.end_ns=std::max(preview_scope.end_ns,part.first.end_ns);
        }
        auto graph=evidence_only?Value():conclusion_preview_graph(projected.finding,scope.tid,control,&preview_component_bindings);
        Value input=Object{{"hypotheses",Array{}}};
        if(!evidence_only) {
            // Capture pre-validation IO pins, not a later, possibly suppressed verdict.
            for(const auto& cause:value_array(projected.finding.at("hypotheses")))
                if(value_text(member(cause,"mechanism"))=="io_blocking")
                    input["hypotheses"].push(Object{{"mechanism","io_blocking"},{"status",member(cause,"status")},
                        {"thread_id",member(cause,"thread_id")}});
        }
        if(defer_preview) {
            input["source_index"]=I(scope.source_index);input["source_id"]=source.descriptor.at("source_id");
            input["thread_id"]=scope.tid;input["start_ns"]=preview_scope.start_ns;input["end_ns"]=preview_scope.end_ns;
            input["complete"]=trace_window_complete;
            for(std::size_t i=0;i<preview_participants.size();++i) {
                const auto& part=preview_participants[i];auto& track=tracks[i];
                track["_start"]=part.first.start_ns;track["_end"]=part.first.end_ns;
                const auto calls=part.second->source_calls;
                Array ids;ids.reserve(calls.size/2);
                if(calls.data&&calls.size%2==0)for(std::size_t j=1;j<calls.size;j+=2) {
                    if((j&8191u)==1u)check_cancel(control);
                    ids.emplace_back(calls.data[j]);
                }
                track["_calls"]=std::move(ids);
            }
            input["tracks"]=std::move(tracks);input["graph"]=std::move(graph);
            input["frame_links"]=std::move(frame_links);
            projected.finding["_card_preview"]=std::move(input);
        }
        type_stage="frame_causal_function_projection";
        const I top=function_order[0];
        projected.finding["top_function"]=top>=0&&std::size_t(top)<names.size()&&
            function_groups[std::size_t(top)*6+1]>0?Value(names[std::size_t(top)]):Value();
        const auto causal_function=value_text(projected.finding.at("primary_conclusion").at("function"));
        projected.finding["causal_function"]=causal_function.empty()?Value():Value(normalize_candidate_name(causal_function));
        type_stage="frame_continuation_projection";
        projected.finding["continuation"]=candidate_continuation(projected.finding);
        type_stage="frame_local_conclusion_projection";
        if(unified_frame) {
            const bool eligible=!joint_work_observation.null();
            projected.finding["frame_local_conclusion"]=Object{
                {"schema","native-frame-local-conclusion/1"},{"domain","frame_local_absolute"},
                {"source_id",projected.finding.at("source_id")},{"observation_id",projected.finding.at("observation_id")},
                {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
                {"eligible",eligible},{"status",eligible?"supported":"insufficient"},
                {"closed_scope",eligible},{"constraints_applied",eligible},{"causal_claim",false},
                {"regression_impact_ns",Value()},{"impact_threshold_ns",scoped_impact_threshold(scope)},
                {"observed_running_ns",member(joint_work_observation,"observed_work_ns")},
                {"reason",eligible?"native_absolute_scope_work_observation":"frame_work_observation_not_eligible"},
                {"conclusion",std::move(joint_work_observation)}};
        } else projected.finding["frame_local_conclusion"]=frame_local_conclusion(source,scope,*measured,
            absolute_primary,projected.finding,analysis_policy,node.guard!=0||lifecycle_ambiguous);
        finalize_frame_work_observation(projected.finding,"published_cause_has_priority");
        project_saved_content(projected.finding,scope.observation,source,control);
        if(!frame_participant)project_frame_mechanism_tags(projected.finding,source,scope,query);
        facts::gate_trace_finding(projected.finding,source.store->metadata.at("trace_integrity"));
        grouping::project_conclusion_display(projected.finding);
        if(compare_frame)projected.finding["_frame_measurements"]=std::move(witness);
        if(!node.guard&&!lifecycle_ambiguous&&!frame_participant&&
           (scope.purpose=="jank"||scope.purpose=="baseline_frame_reference")) {
            auto* port=dynamic_cast<UnitQueryPort*>(&query);
            projected.finding["frame_attribution"]=frame_attribution(source,scope,*display_evidence,joint,
                projected.finding,port?port->measured_domains(scope.source_index):nullptr,control,
                port?port->measured_constraints(scope.source_index,*source.store):nullptr,observation_allowed);
            auto& ledger=projected.finding["frame_attribution"];
            if(page_scheduler&&direct_frame&&!member(ledger,"scheduler").null()) {
                // The page consumes ranges and occupants now. Only compare_preemptors
                // still needs individual switches, including the full first successor,
                // all repeat observations and lifecycle IDs for ambiguity checks.
                Array switches;
                auto& events=ledger["scheduler"].items();
                switches.reserve(events.size());
                for(auto& row:events) {
                    check_cancel(control);
                    if(row.at("successor").null())continue;
                    auto& saved=std::get<Object>(switches.emplace_back(Object{}).data);
                    for(const char* key:{"entry","thread_id","thread_name","start_us","end_us"})
                        saved.emplace(key,row.at(key));
                    auto& fields=std::get<Object>(row.data);
                    for(const char* key:{"process_name","incarnation","successor","direct_overlap_us"}) {
                        auto field=fields.extract(key);
                        if(!field.empty())saved.insert(std::move(field));
                    }
                }
                finding_projection::project_page_scheduler(projected.finding,control);
                if(!switches.empty())ledger["scheduler"]=std::move(switches);
            }
        }
        if(!defer_preview&&!evidence_only) {
            auto preview=frame_preview(*source.store,preview_scope,tracks,preview_participants,graph,control,
                content_preview_audit.null()?std::numeric_limits<std::size_t>::max():8,
                content_preview_audit.null()?nullptr:&content_seeds,value_text(source.descriptor.at("source_id")),&input,
                nullptr,&member(projected.finding,"frame_attribution"));
            if(!content_preview_audit.null()) {
                qualify_preview_source(preview,value_text(source.descriptor.at("source_id")));
                preview["content_preview_audit"]=content_preview_audit;preview["threads_truncated"]=content_seeds.threads_truncated;
                preview["truncated"]=value_bool(preview.at("truncated"))||content_seeds.threads_truncated;
            }
            finish_frame_preview(preview,trace_window_complete,std::move(frame_links));
            projected.finding["frame_trace_window"]=std::move(preview);
        }
        if(direct_frame&&!projected.finding.at("aosp_frame_context_components").null()) {
            // The parent preview has consumed the admitted component paths.
            // Direct cards discard these contexts after Buffer, IO and resource
            // advice. Keep their exact call rows and attribution inputs, without
            // retaining a second preview, query receipt or scheduler projection.
            for(auto& component:projected.finding["aosp_frame_context_components"].items()) {
                auto& child=component["finding"];
                auto& fields=std::get<Object>(child.data);
                Object saved;
                for(const auto* key:{"thread_id","thread_identity","start_ns","end_ns",
                        "primary_conclusion","hypotheses","kernel_wait_context"}) {
                    auto node=fields.extract(key);
                    if(!node.empty())saved.insert(std::move(node));
                }
                if(auto it=fields.find("native_frame_work_facts");it!=fields.end()) {
                    auto& work=std::get<Object>(it->second.data);
                    Object retained;
                    for(const auto* key:{"functions","buffer_backpressure","buffer_release_facts"}) {
                        auto node=work.extract(key);
                        if(!node.empty())retained.insert(std::move(node));
                    }
                    saved.emplace("native_frame_work_facts",std::move(retained));
                }
                child=std::move(saved);
            }
        }
        // The independent decision ledger still compares complete rows on
        // incremental merges. Only finding-local mirrors borrow the identity.
        for(auto& row:frame_decisions) {
            if(share_scope) {
                const auto& identity=projected.finding.at("scope_identity");
                row["scope_identity"]=identity;
                if(unified_frame&&std::get<Object>(row.data).count("frame_scope_identity"))
                    row["frame_scope_identity"]=identity;
            }
            decisions.push_back(std::move(row));
        }
        findings.push_back(std::move(projected.finding));
        for(auto& row:frame_receipts)receipts.push_back(std::move(row));
    }
      } catch(const std::bad_variant_access& error) {
        scope_type_error("investigate_scopes",type_stage,type_scope,error);
      }
      return lanes[lane].size();
    };
    scope_source_lanes(lanes.size(),control,[&](std::size_t lane) {
        return investigate(lane,parallel?budgets[lane]:budget_state,worker_control);
    },[&](std::size_t,std::size_t count) {
        published_count+=count;ProgressItems::Item completed(progress,published_count);
    });
    // Results and ledgers are only published after every borrowed worker joins.
    // Source completion order never changes scope order, budgets or receipts.
    if(parallel)for(auto& budget:budgets)merge_source_budget(budget_state,budget);
    // A growing vector can deep-copy every previous Value on Windows.
    // Worker sizes are final now, so allocate each destination just once.
    std::size_t decision_count=0,receipt_count=0;
    for(const auto& row:rows) {
        decision_count+=row.decisions.size();
        receipt_count+=row.receipts.size();
    }
    decisions.reserve(decision_count);
    receipts.reserve(receipt_count);
    for(auto& row:rows) {
        for(auto& value:row.findings)findings.push_back(std::move(value));
        for(auto& value:row.decisions)decisions.push_back(std::move(value));
        for(auto& value:row.receipts)receipts.push_back(std::move(value));
        for(auto& value:row.diagnostics)diagnostics.push_back(std::move(value));
        completed_count+=row.completed_count;
        for(auto& item:row.dependency_queries) {
            const auto found=dependency_queries.find(item.first);
            if(found!=dependency_queries.end()&&found->second.at("query_identity").json()!=item.second.at("query_identity").json())
                throw std::runtime_error("duplicate observation id has different dependency query identities");
            dependency_queries[item.first]=std::move(item.second);
        }
    }
    type_scope=nullptr;type_stage="aggregate_optimization_projection";
    result.findings=std::move(findings);result.decisions=std::move(decisions);
    result.explanation_receipts=std::move(receipts);

    Array optimizations;
    if(use==InvestigationUse::root)for(const auto& finding:result.findings.items()) {
        if(value_bool(member(finding,"frame_result_complete")))continue;
        const auto& primary=finding.at("primary_conclusion");
        if(value_text(primary.at("mechanism"))!="function_load"||value_text(primary.at("status"))!="supported")continue;
        const auto& detail=primary.at("function_detail");const auto function=value_text(detail.at("name"));
        const auto& identity=finding.at("scope_identity");const auto& observation=identity.at("observation");
        if(function.empty())continue;
        const auto observation_id=value_text(observation.at("observation_id"));
        const auto thread_id=value_int(identity.at("thread_id"),0);
        const auto candidate_id="native-optimization:"+observation_id+":"+function;
        optimizations.emplace_back(Object{{"id",candidate_id},{"observation_id",observation_id},
            {"object",Object{{"function",function},{"thread_id",thread_id}}},
            {"evidence_level","supported"},
            {"change","检查并消除该函数在关键区间内的不必要工作或重复调用"},
            {"conditions",Array{"保持返回值、顺序和数据一致性"}},
            {"risks",Array{"可能转移耗时或改变功能行为"}},
            {"expected_direction","减少关键区间 Running 时长"},{"expected_benefit_ms",Value()},
            {"verification",Array{"相同指标口径和场景重新采集","确认函数 Running 下降",
                "确认业务异常计数下降","执行功能回归并保留回滚方案"}},
            {"source_status","source_unverified"}});
    }
    result.optimizations=std::move(optimizations);
    type_stage="aggregate_display_evidence";
    if(use==InvestigationUse::root)
        result.display_evidence=Object{{"fence_window_contributions",fence_contribution_receipts(plan,result)}};
    Array eligible_observations;
    std::set<std::string> eligible_ids;
    for(const auto& item:dependency_queries) {
        const auto key=value_text(member(item.second,"_initial_query"));
        if(key.empty()) {
            if(!has_frontier(item.second))continue;
        } else {
            const auto& saved=budget_state.at("native_dependency_continuation").at("queries").at(key);
            const auto& pending=saved.at("_pending");
            if(!(pending.null()?has_frontier(saved.at("initial_continuation")):value_bool(pending)))continue;
        }
        if(eligible_ids.insert(item.first).second)eligible_observations.emplace_back(item.first);
    }
    result.continuation=Value::object();
    result.continuation["dependency_queries"]=std::move(dependency_queries);
    result.continuation["eligible_observation_ids"]=std::move(eligible_observations);
    result.diagnostics=Object{{"status",diagnostics.empty()?"complete":"partial"},
        {"completed_frames_reused",completed_count},
        {"items",std::move(diagnostics)},
        {"limitations",Array{"startup_and_fence_calculations_are_projected_by_population_validation",
            "mechanism_specific_negative_witnesses_are_required_before_refutation_can_be_claimed",
            "frame_conclusions_remain_scoped_to_measured_fact_families"}}};
    type_stage="aggregate_candidate_projection";
    if(use==InvestigationUse::root)
        result.model_candidates=build_candidate_facts(result.findings.items(),analysis_policy);
    return result;
    } catch(const std::bad_variant_access& error) {
        scope_type_error("investigate_scopes",type_stage,type_scope,error);
    }
}

InvestigationResults investigate_scopes(const SourceSet& sources,const ScopePlan& plan,
        const EvidenceSet& evidence,const ComparisonPlan& comparison,ScopeQueryPort& query,
        const Value& analysis_policy,Value& budget_state,const ControlView& control) {
    return investigate_scopes_impl(sources,plan,evidence,comparison,query,analysis_policy,
        budget_state,control,{});
}

void append_frame_differences(const ScopePlan& plan,ComparisonPlan& comparisons,
        const ControlView& control,InvestigationResults& output) {
    std::map<std::string,Value*> references;
    // Findings own their measurements throughout this pass. Index the first
    // observation as before, even when several rows share its ID.
    std::map<std::string,const Value*> measurements;
    for(const auto& row:output.findings.items()) {
        const auto& raw=row.at("_frame_measurements");
        if(!raw.null())measurements.emplace(row.at("observation_id").text(),&raw);
    }
    for(auto& row:output.findings.items())
        if(row.at("analysis_purpose").text()=="baseline_frame_reference")
            references.emplace(row.at("observation_id").text(),&row);
    // Compare only after both single-frame investigations. A reverse pair
    // cannot alter the forward cohort, its primary cause, or its budget.
    const auto& reverse=reverse_matches(comparisons);
    if(!reverse.null())for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto id=plan.scopes[i].observation.at("observation_id").text();
        const auto& match=member(reverse,id.c_str());
        if(match.null())continue;
        auto& item=comparisons.items.emplace_back();
        item.target_scope=i;
        item.comparison=Object{{"direction","baseline_to_target"},{"frame_match",match},
            {"status",match.at("status").text()=="unmatched"?"unmatched":"paired"}};
    }
    for(auto& item:comparisons.items) {
        check_cancel(control);
        if(item.target_scope<plan.scopes.size()) {
            const auto id=plan.scopes[item.target_scope].observation.at("observation_id").text();
            const bool complete=std::any_of(output.findings.items().begin(),output.findings.items().end(),[&](const Value& finding){
                return finding.at("observation_id").text()==id&&value_bool(finding.at("frame_result_complete"));
            });
            if(complete)continue;
        }
        const auto& match=member(item.comparison,"frame_match");
        const auto status=value_text(member(match,"status"));
        if(status=="unmatched"&&value_text(member(item.comparison,"direction"))=="baseline_to_target") {
            for(auto& finding:output.findings.items())
                if(finding.at("observation_id").text()==match.at("target_observation_id").text())
                    finding["comparison"]=item.comparison;
            continue;
        }
        if(status!="baseline_jank"&&status!="baseline_normal")continue;
        if(item.target_scope>=plan.scopes.size())continue;
        const auto& target_scope=plan.scopes[item.target_scope];
        const auto baseline_id=value_text(member(match,"baseline_observation_id"));
        Value investigation=Object{{"schema","native-frame-difference/1"},{"status","baseline_scope_unavailable"},{"causes",Array{}}};
        if(status=="baseline_jank")investigation["status"]="baseline_jank_not_compared";
        if(status=="baseline_normal") {
            const auto target=measurements.find(member(target_scope.observation,"observation_id").text());
            const auto base=measurements.find(baseline_id);
            if(target!=measurements.end()&&base!=measurements.end())
                investigation=frame_difference(*target->second,*base->second,control);
        }
        investigation["target_observation_id"]=member(match,"target_observation_id");
        investigation["baseline_observation_id"]=baseline_id;
        item.comparison["investigation"]=std::move(investigation);
        for(auto& finding:output.findings.items())
            if(value_text(member(finding,"observation_id"))==value_text(member(target_scope.observation,"observation_id")))
                finding["comparison"]=item.comparison;
    }
    measurements.clear();
    const auto publish_groups=[&](Value& finding,Value& measurement) {
        auto& groups=measurement["functions"];
        std::size_t index=0;
        for(auto& group:groups.items()) {
            if((index++&1023u)==0)check_cancel(control);
            auto& columns=std::get<Object>(group.data);
            columns.erase("start_ns");columns.erase("end_ns");
        }
        finding["functions"]=std::move(groups);
    };
    for(auto& row:output.findings.items()) {
        auto& fields=std::get<Object>(row.data);
        auto raw=fields.extract("_frame_measurements");
        if(raw.empty()||!fields.erase("_paired_function_groups"))continue;
        publish_groups(row,raw.mapped());
        if(!row.at("frame_components").null())for(auto& part:row["frame_components"].items()) {
            auto& child=part["finding"];
            auto index=std::get<Object>(child.data).extract("_paired_function_groups");
            if(!index.empty())
                publish_groups(child,raw.mapped()["components"].items()[std::size_t(index.mapped().integer())]);
        }
    }
    // Completed reference frames can arrive via a promotion, outside the witness loop.
    std::map<std::string,const Value*> measured;
    // A jank reference can have its own ID but share the exact measured frame.
    const auto window=[](const Value& row){
        return std::make_tuple(row.at("source_id").text(),row.at("thread_id").integer(),
            row.at("start_ns").integer(),row.at("end_ns").integer());
    };
    std::map<decltype(window(Value{})),const Value*> frames;
    for(const auto& row:output.findings.items()) {
        const auto& data=row.at("frame_attribution");
        if(data.null())continue;
        measured.emplace(row.at("observation_id").text(),&data);
        if(row.at("side").text()=="baseline"&&row.at("analysis_purpose").text()=="frame_root_cause") {
            auto [it,unique]=frames.emplace(window(row),&data);
            if(!unique)it->second=nullptr;
        }
    }
    for(auto& row:output.findings.items()) {
        const auto& match=member(member(row,"comparison"),"frame_match");
        const auto status=value_text(member(match,"status"));
        const auto& ledger=row.at("frame_attribution");
        if(ledger.null())continue;
        // An excluded cross-runtime observation has no physical counterpart
        // against which a new-frame contribution could be measured.
        if(!member(member(row,"scope"),"frame_comparison_basis").null())continue;
        // A missing comparison cannot establish a new frame.
        if(!member(match,"comparison_exclusion").null())continue;
        if(status=="unmatched"&&!ledger.at("trace_truncation").null()&&row.at("side").text()=="target"&&
           value_text(member(row.at("comparison"),"status"))!="single_dataset") {
            row["frame_attribution_difference"]=Object{
                {"schema","frame-attribution-difference/1"},{"status","trace_truncated"},{"side","target"}};
            continue;
        }
        if(status=="unmatched"&&row.at("side").text()=="target"&&
           value_text(member(row.at("comparison"),"status"))!="single_dataset") {
            // The single-frame ledger already contains every contribution. Keep
            // its evidence there and distinguish this from a measured frame pair.
            const auto& duration=ledger.at("duration_us");
            row["frame_attribution_difference"]=Object{
                {"schema","frame-attribution-difference/1"},{"revision",5},
                {"status","new_frame"},{"basis","unmatched_target"},
                {"duration_us",duration},{"target_duration_us",duration},{"baseline_duration_us",0},
                {"increase_us",duration},{"decrease_us",0},
                {"totals_us",ledger.at("totals_us")},{"breakdown_us",ledger.at("breakdown_us")}};
            continue;
        }
        if(status!="baseline_normal"&&status!="baseline_jank")continue;
        const auto baseline_id=value_text(member(match,"baseline_observation_id"));
        if(baseline_id.empty())continue;
        const auto saved=references.find(baseline_id);
        if(saved!=references.end()&&!measured.count(baseline_id)) {
            const auto frame=frames.find(window(*saved->second));
            if(frame!=frames.end()&&frame->second) {
                (*saved->second)["frame_attribution"]=*frame->second;
                measured.emplace(baseline_id,frame->second);
            }
        }
        const auto base=measured.find(baseline_id);
        if(base==measured.end())continue;
        if(!ledger.at("trace_truncation").null()||!base->second->at("trace_truncation").null())
            row["frame_attribution_difference"]=Object{
                {"schema","frame-attribution-difference/1"},{"status","trace_truncated"},{"side",ledger.at("trace_truncation").null()?"baseline":"target"}};
        else row["frame_attribution_difference"]=attribution_difference(ledger,*base->second);
    }
    // Shared baselines (including promoted and partial references) must stay
    // intact until the last pair. The page projection is already complete.
    for(auto& row:output.findings.items())
        if(!member(member(row,"frame_attribution"),"_scheduler_display").null())
            std::get<Object>(row["frame_attribution"].data).erase("scheduler");
}

namespace {
struct RequestedRowSpan {
    std::array<std::size_t,6> begin{},end{};
};
struct RequestedRowCapture {
    RequestedRowSpan* span;
    std::array<Array*,6> arrays;
    RequestedRowCapture(RequestedRowSpan* value,std::array<Array*,6> rows):span(value),arrays(rows) {
        if(span)for(std::size_t i=0;i<arrays.size();++i)span->begin[i]=arrays[i]->size();
    }
    ~RequestedRowCapture() {
        if(span)for(std::size_t i=0;i<arrays.size();++i)span->end[i]=arrays[i]->size();
    }
};
}

static InvestigationResults investigate_requested_scopes_serial(const SourceSet& sources,const ScopePlan& original_plan,
        const EvidenceSet& evidence,const ComparisonPlan& comparison,ScopeQueryPort& query,
        const Value& resolved_policy,Value& budget_state,const std::vector<ScopeRequest>& new_requests,
        const ControlView& control,const ScopeLane* indices=nullptr,
        std::vector<RequestedRowSpan>* spans=nullptr,std::size_t* current=nullptr,
        const std::atomic<std::size_t>* stop_before=nullptr) {
    const char* type_stage="request_binding";
    try {
    InvestigationResults result;Array findings,decisions,receipts,optimizations,diagnostics,eligible;
    facts::reserve_value_append(findings,indices?indices->size():new_requests.size());
    Object dependency_queries;std::map<std::string,std::string> request_keys;std::set<std::string> eligible_ids;
    (void)comparison;
    const auto observation_id_of=[](const Value& value) {
        const auto id=value_text(value.at("observation_id"));
        return id.empty()?value_text(value.at("id")):id;
    };
    const auto metric_kind_of=[](const Value& observation) {
        const auto& metric=member(observation,"metric");
        const auto nested=value_text(member(metric,"metric_kind"));
        return nested.empty()?value_text(member(observation,"metric_kind")):nested;
    };
    const auto scope_identity=[](const ScopeDescriptor& scope) {
        return make_scope_identity(scope);
    };
    for(std::size_t position=0;position<(indices?indices->size():new_requests.size());++position) {
        const auto n=indices?indices->at(position):position;
        if(stop_before&&n>=stop_before->load(std::memory_order_relaxed))break;
        if(current)*current=n;
        RequestedRowCapture capture(spans?&spans->at(n):nullptr,
            {{&findings,&decisions,&receipts,&optimizations,&diagnostics,&eligible}});
        check_cancel(control);const auto& request=new_requests[n];
        if(request.source_index>=sources.entries.size())throw std::invalid_argument("incremental source index is out of range");
        if(request.tid<=0||request.ranges.empty()||!std::holds_alternative<Object>(request.identity.data))
            throw std::invalid_argument("incremental request needs a thread, exact ranges and identity object");
        const auto observation_id=observation_id_of(request.identity);
        const auto purpose=value_text(request.identity.at("purpose"));
        const auto side=value_text(request.identity.at("side"));
        const auto metric_kind=value_text(request.identity.at("metric_kind"));
        static const std::set<std::string> supported_profiles{
            "all","none","scheduler","running","runnable","sleep","d","io",
            "calls","function_load","shallow","deep","runnable_priority"};
        if(observation_id.empty()||purpose.empty()||(side!="target"&&side!="baseline")||metric_kind.empty())
            throw std::invalid_argument("incremental identity must include observation_id, purpose, side and metric_kind");
        if(!supported_profiles.count(request.profile))
            throw std::invalid_argument("incremental request has an unknown native query profile");
        if(purpose=="history_review"&&value_text(request.identity.at("historical_revision_id")).empty())
            throw std::invalid_argument("history_review requires historical_revision_id");
        const auto& source=sources.acquire(request.source_index);
        auto source_side=value_text(source.descriptor.at("side"));
        if(source_side.empty())source_side=value_text(source.descriptor.at("role"));
        if(!source_side.empty()&&source_side!=side)
            throw std::invalid_argument("incremental side does not match its source");

        I requested_ns=0,previous=-1;
        for(const auto& range:request.ranges) {
            if(range.tid!=request.tid||!valid_span(range.start_ns,range.end_ns)||range.start_ns<previous)
                throw std::invalid_argument("incremental ranges must be ordered, disjoint half-open spans on request.tid");
            add_checked(requested_ns,range.end_ns-range.start_ns,"incremental duration");
            previous=range.end_ns;
        }
        std::string request_fingerprint=std::to_string(request.source_index)+"|"+std::to_string(request.tid)+"|"+
            request.profile+"|"+canonical_request_identity(request.identity).json();
        for(const auto& range:request.ranges)request_fingerprint+="|"+std::to_string(range.tid)+":"+
            std::to_string(range.start_ns)+":"+std::to_string(range.end_ns);
        const auto prior_identity=request_keys.find(observation_id);
        if(prior_identity!=request_keys.end()&&prior_identity->second!=request_fingerprint)
            throw std::invalid_argument("incremental observation id identifies conflicting requests");
        if(prior_identity!=request_keys.end()) {
            diagnostics.emplace_back(Object{{"status","reused"},{"reason","duplicate_incremental_request"},
                {"observation_id",observation_id},{"purpose",purpose}});continue;
        }
        request_keys.emplace(observation_id,request_fingerprint);

        ScopeDescriptor scope;scope.ordinal=original_plan.scopes.size()+n;scope.source_index=request.source_index;
        scope.tid=request.tid;scope.start_ns=request.ranges.front().start_ns;
        scope.end_ns=request.ranges.back().end_ns;scope.observation=request.identity;scope.purpose=purpose;
        bool preserve_existing_shallow=false;
        // Additional observations keep their first materialized position when
        // the same identity is later authorized with a deeper query profile.
        // A per-round request index is not a durable scope identity.
        for(std::size_t position=0;position<evidence.additional.size();++position) {
            const auto& prior=evidence.additional[position].request;
            if(prior.source_index!=request.source_index||prior.tid!=request.tid||
               !same_request_identity(prior.identity,request.identity)||prior.ranges.size()!=request.ranges.size())continue;
            bool same_ranges=true;
            for(std::size_t range=0;range<request.ranges.size();++range)
                same_ranges&=prior.ranges[range].tid==request.ranges[range].tid&&
                    prior.ranges[range].start_ns==request.ranges[range].start_ns&&
                    prior.ranges[range].end_ns==request.ranges[range].end_ns;
            if(same_ranges){
                scope.ordinal=original_plan.scopes.size()+position;
                // Even an empty/unavailable shallow query is a prior immutable
                // attempt. A failed deep upgrade belongs in diagnostics, not
                // a second conflicting finding for the same reference frame.
                preserve_existing_shallow=(purpose=="normal_control"||purpose=="baseline_frame_reference")&&
                    (request.profile=="all"||request.profile=="deep")&&prior.profile=="shallow";
                break;
            }
        }
        Array requested_ranges;for(const auto& range:request.ranges)requested_ranges.emplace_back(Object{
            {"thread_id",range.tid},{"start_ns",range.start_ns},{"end_ns",range.end_ns}});
        scope.observation["requested_ranges"]=requested_ranges;
        I frame_identity=-1;
        if(request.ranges.size()==1&&exact_int(request.identity.at("frame_identity"),frame_identity)&&frame_identity>=0)
            append_reference_frame_link(scope,frame_identity);

        bool existing_root=false,identity_conflict=false;
        std::size_t promotion_index=original_plan.scopes.size();
        for(const auto& original:original_plan.scopes) {
            if(observation_id_of(original.observation)!=observation_id)continue;
            existing_root=true;
            promotion_index=std::size_t(&original-original_plan.scopes.data());
            if(original.source_index!=scope.source_index||original.tid!=scope.tid||
                    original.start_ns!=scope.start_ns||original.end_ns!=scope.end_ns||request.ranges.size()!=1)
                identity_conflict=true;
            const auto original_purpose=original.purpose.empty()?
                value_text(member(original.observation,"purpose")):original.purpose;
            if(!original_purpose.empty()&&original_purpose!=purpose)identity_conflict=true;
            if(!metric_kind_of(original.observation).empty()&&
                    metric_kind_of(original.observation)!=metric_kind)identity_conflict=true;
            if(original.source_index>=sources.entries.size())identity_conflict=true;
            else {
                const auto& original_source=sources.acquire(original.source_index);
                auto original_side=value_text(member(original_source.descriptor,"side"));
                if(original_side.empty())original_side=value_text(member(original_source.descriptor,"role"));
                if(!original_side.empty()&&original_side!=side)identity_conflict=true;
            }
        }
        bool initially_deep=false;
        const bool frozen_initial_plan=std::holds_alternative<Array>(
            member(comparison.deep_investigation_plan,"representative_fact_ids").data)||
            std::holds_alternative<Array>(member(comparison.deep_investigation_plan,"representative_target_ids").data);
        bool managed_initial_root=false;
        for(const auto& row:value_array(member(comparison.deep_investigation_plan,"representative_population")))
            managed_initial_root|=value_text(member(row,"observation_id"))==observation_id;
        for(const auto* key:{"representative_fact_ids","representative_target_ids"})
            for(const auto& id:value_array(member(comparison.deep_investigation_plan,key)))
                initially_deep|=id.text()==observation_id;
        const bool root_promotion=existing_root&&frozen_initial_plan&&managed_initial_root&&!identity_conflict&&!initially_deep&&
            (request.profile=="all"||request.profile=="deep")&&
            !member(request.identity,"original_scope_identity").null()&&
            promotion_index<original_plan.scopes.size()&&
            same_scope_identity(member(request.identity,"original_scope_identity"),
                scope_identity(original_plan.scopes[promotion_index]))&&
            same_scope_observation(member(request.identity,"original_observation"),
                original_plan.scopes[promotion_index]);
        if(root_promotion) {
            bool complete=false;
            for(const auto& saved:value_array(member(member(resolved_policy,"_native_execution"),"completed_frame_results")))
                if(value_bool(member(saved,"frame_result_complete"))&&value_text(member(saved,"observation_id"))==observation_id&&
                        same_scope_identity(member(saved,"scope_identity"),scope_identity(original_plan.scopes[promotion_index]))) {
                    complete=true;break;
                }
            if(complete) {
                diagnostics.emplace_back(Object{{"status","reused"},{"reason","completed_root_promotion_skipped"},
                    {"observation_id",observation_id}});
                continue;
            }
        }
        if(existing_root&&!root_promotion) {
            diagnostics.emplace_back(Object{{"status",identity_conflict?"insufficient":"reused"},
                {"reason",identity_conflict?"requested_identity_conflicts_with_existing_root":"existing_root_reused"},
                {"observation_id",observation_id},{"request_identity",request.identity},
                {"scope_identity",scope_identity(scope)}});continue;
        }

        if(root_promotion)scope.frame_decision_identity=original_plan.scopes[promotion_index].frame_decision_identity;
        type_stage="materialized_evidence";
        const EvidenceSet::Additional* materialized=nullptr;
        for(const auto& extra:evidence.additional) {
            const auto& prior=extra.request;
            if(prior.source_index!=request.source_index||prior.tid!=request.tid||
                    prior.profile!=request.profile||!same_request_identity(prior.identity,request.identity)||
                    prior.ranges.size()!=request.ranges.size())continue;
            bool same=true;
            for(std::size_t r=0;r<request.ranges.size();++r) {
                const auto& a=prior.ranges[r];const auto& b=request.ranges[r];
                if(a.tid!=b.tid||a.start_ns!=b.start_ns||a.end_ns!=b.end_ns){same=false;break;}
            }
            if(same) {
                if(materialized)throw std::runtime_error("duplicate materialized incremental request");
                materialized=&extra;
            }
        }
        const std::shared_ptr<const ScopeEvidence> measured=materialized?materialized->evidence:nullptr;
        const auto unassessed=[&](const std::string& reason,const ScopeEvidence* facts_evidence) {
            I known=0;bool complete=false;
            Value coverage=Object{{"requested_ns",requested_ns},{"known_ns",0},
                {"unknown_ns",requested_ns},{"complete",false},{"status","unavailable"},
                {"evidence_refs",Array{}}};
            Array ranges;for(const auto& row:request.ranges)ranges.emplace_back(Object{
                {"thread_id",row.tid},{"start_ns",row.start_ns},{"end_ns",row.end_ns}});
            Array functions,states;
            if(facts_evidence) {
                const auto& query_coverage=facts_evidence->metadata.at("coverage");
                known=std::max<I>(0,std::min(requested_ns,value_int(query_coverage.at("known_ns"),0)));
                complete=value_bool(query_coverage.at("complete"),false)&&known==requested_ns&&
                    value_int(query_coverage.at("requested_ns"),-1)==requested_ns&&
                    value_int(query_coverage.at("unknown_ns"),requested_ns-known)==0;
                coverage=Object{{"requested_ns",requested_ns},{"known_ns",known},
                    {"unknown_ns",requested_ns-known},{"complete",complete},
                    {"status",complete?"complete":known?"partial":"unavailable"},
                    {"evidence_refs",value_array(query_coverage.at("evidence_refs"))}};
                functions=compact_function_groups(*facts_evidence);
                if(source.store)states=exact_state_timeline(*source.store,scope,
                    exact_ranges(*facts_evidence,scope),control);
            }
            const auto exact_depth=request.profile=="all"||request.profile=="deep"?"deep":"shallow";
            const auto identity=root_promotion?canonical_scope_identity(request.identity.at("original_scope_identity")):scope_identity(scope);
            const Value resource=facts_evidence?facts_evidence->metadata.at("resource_measurements"):Value();
            Object primary{{"mechanism","unknown"},{"root_cause_id","unknown"},
                {"status","insufficient"},{"reason",reason},{"candidate_impact_ns",I(0)},
                {"impact_ns",Value()},{"signature_key",Value()}};
            Value resource_context=Object{{"resource_measurements",resource},
                {"fact_family_status",facts_evidence?
                    facts_evidence->metadata.at("fact_family_status"):Value()}};
            Value source_status=Object{{"status",value_text(source.descriptor.at("status"),"available")},
                {"source_id",source.descriptor.at("source_id")},{"side",side},
                {"source_snapshot",source.descriptor.at("dependency_source_snapshot").null()?
                    Value(Object{{"source_id",source.descriptor.at("source_id")},{"sha256",source.descriptor.at("sha256")}}):
                    source.descriptor.at("dependency_source_snapshot")},
                {"diagnostics",source.diagnostics},
                {"fact_capabilities",source.store?member(source.store->metadata,"fact_capabilities"):Value()}};
            Array unassessed_receipts;
            const auto add_unchecked_receipt=[&](const char* mechanism) {
                unassessed_receipts.emplace_back(Object{
                {"id",mechanism},{"mechanism",mechanism},{"status","not_checked"},
                {"scope",identity},{"signature_key",Value()},{"checked_fact_families",Array{}},{"coverage",coverage},
                {"budget",Object{{"status","not_applicable"},{"reason","mechanism_rule_not_executed"}}},
                {"gaps",Array{reason}}});
            };
            for(const auto* mechanism:kMechanismNames)add_unchecked_receipt(mechanism);
            add_unchecked_receipt("gc_execution");add_unchecked_receipt("synchronous_wait");
            if(root_promotion||preserve_existing_shallow) {
                // An unsuccessful immutable attempt cannot replace the
                // original shallow facts or masquerade as completed deep work.
                for(auto& receipt:unassessed_receipts) {
                    receipt["observation_id"]=observation_id;receipt["side"]=side;
                    receipt["metric_kind"]=metric_kind;receipt["purpose"]=purpose;
                    receipt["request_identity"]=request.identity;
                }
                Value attempt=Object{{"status","insufficient"},{"reason",reason},
                    {"observation_id",observation_id},{"request_identity",request.identity},
                    {"scope_identity",identity},{"query_profile",request.profile},
                    {root_promotion?"root_promotion":"additional_scope_upgrade",Object{{"status","attempted_unassessed"},
                        {"from_depth","shallow"},{"to_depth","shallow"},
                        {"original_scope_identity",identity}}}};
                // Failed deeper checks are separate attempts, not replacements
                // for the shallow scope's existing positive mechanism receipts.
                attempt["attempt_receipts"]=std::move(unassessed_receipts);
                diagnostics.push_back(std::move(attempt));
                return;
            }
            Value finding=Object{{"observation_id",observation_id},{"request_identity",request.identity},
                {"analysis_purpose",purpose},{"population_role",purpose},{"scope_identity",identity},
                {"target_jank_frame",side=="target"&&metric_kind=="jank"&&
                    purpose!="normal_control"&&purpose!="history_review"},
                {"confirmed_impact_ns",Value()},{"causal_claim",false},
                {"thread_id",scope.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns},
                {"duration_ns",requested_ns},{"states_ns",facts_evidence?Value(Object{
                    {"running",facts_evidence->states_ns[0]},{"runnable",facts_evidence->states_ns[1]},
                    {"sleep",facts_evidence->states_ns[2]},{"d",facts_evidence->states_ns[3]},
                    {"io",facts_evidence->states_ns[4]}}):Value()},
                {"unknown_ns",facts_evidence?Value(facts_evidence->unknown_ns):Value()},
                {"primary_conclusion",std::move(primary)},{"hypotheses",Array{}},
                {"validation_hypotheses",Array{}},{"decision_ids",Array{}},
                {"query_coverage",coverage},{"explanation_receipts",unassessed_receipts},
                {"analysis_status","unassessed"},{"analysis_depth",exact_depth},
                {"query_profile",request.profile},{"functions",functions},
                {"resource_context",std::move(resource_context)},
                {"frame_timeline",Object{{"status","unassessed"},{"start_ns",scope.start_ns},
                    {"end_ns",scope.end_ns},{"frame_links",Array{}}}},
                {"frame_trace_window",Object{{"schema","native-frame-trace-window/1"},
                    {"status",facts_evidence?"partial":"unavailable"},{"start_ns",scope.start_ns},
                    {"end_ns",scope.end_ns},{"tracks",Array{Object{{"thread_id",scope.tid},
                        {"thread_role","thread"},{"scope_ranges",ranges},{"states",states},
                        {"functions",functions},{"coverage",facts_evidence?
                            facts_evidence->metadata.at("coverage"):Value()}}}},
                    {"frame_links",Array{}}}},
                {"wait_chain",Value()},{"selection",Object{{"observation_id",observation_id},
                    {"thread_id",scope.tid},{"source_id",source.descriptor.at("source_id")},
                {"side",side},{"metric_kind",metric_kind},{"purpose",purpose},
                {"selected",side=="target"&&metric_kind=="jank"},{"ranges",ranges}}},
                {"investigation_plan",Object{{"profile",request.profile},{"purpose",purpose},
                    {"fact_families",facts_evidence?facts_evidence->metadata.at("fact_families"):Value()},
                    {"ranges",ranges}}},
                {"source_id",source.descriptor.at("source_id")},
                {"trace_id",request.identity.at("trace_id").null()?source.descriptor.at("trace_id"):
                    request.identity.at("trace_id")},
                {"side",side},{"metric_kind",metric_kind},
                {"source_status",std::move(source_status)},{"reason",reason}};
            finding["frame_trace_window"]["preview_selection"]=Object{{"schema","native-preview-selection/1"},
                {"source_id",source.descriptor.at("source_id")},{"authoritative",true},
                {"fixed_thread_ids",Array{Value(scope.tid)}},{"causal_thread_ids",Array{}},{"relation_ids",Array{}}};
            finding["frame_trace_window"]["source_id"]=source.descriptor.at("source_id");
            finding["duration_ns"]=requested_ns;
            const auto& original_selection=request.identity.at("selection_hint");
            if(std::holds_alternative<Object>(original_selection.data))
                for(const auto& field:std::get<Object>(original_selection.data))finding["selection"][field.first]=field.second;
            for(const auto* key:{"control_status","top_function","normalized_function"})
                if(!request.identity.at(key).null())finding[key]=request.identity.at(key);
            finding["grouping_call_structure"]=facts_evidence?Value(grouping_call_structure(*facts_evidence)):Value(Array{});
            if(facts_evidence&&source.store)
                finding["native_frame_work_facts"]=frame_work_facts(*source.store,scope,*facts_evidence,control);
            finding["scope"]=member(request.identity,"scope");
            if(!std::holds_alternative<Object>(finding.at("scope").data))finding["scope"]=Object{};
            if(!member(request.identity,"operation_alignment").null())
                finding["operation_alignment"]=member(request.identity,"operation_alignment");
            for(const auto* key:{"metric_id","count","sample_id","metric_definition_id",
                    "definition_revision","startup_type","measurement"})
                finding[key]=member(request.identity,key);
            Array evidence_refs;const auto& source_ref=member(source.descriptor,"original_path").null()?
                member(source.descriptor,"path"):member(source.descriptor,"original_path");
            if(!source_ref.null())evidence_refs.push_back(source_ref);
            const auto& location=member(request.identity,"location");if(!location.null())evidence_refs.push_back(location);
            finding["evidence_refs"]=std::move(evidence_refs);
            finding["historical_revision_id"]=member(request.identity,"historical_revision_id");
            finding["startup_phase"]=member(request.identity,"startup_phase");
            if(finding.at("startup_phase").null())
                finding["startup_phase"]=member(member(request.identity,"location"),"phase");
            finding["trace_id"]=member(request.identity,"trace_id").null()?
                member(source.descriptor,"trace_id"):member(request.identity,"trace_id");
            finding["selection"]["start_ns"]=scope.start_ns;
            finding["selection"]["end_ns"]=scope.end_ns;
            finding["selection"]["historical_revision_id"]=member(request.identity,"historical_revision_id");
            if(reason=="frame_window_unavailable") {
                finding["duration_ns"]=Value();finding["unknown_ns"]=Value();
                finding["query_coverage"]=Object{{"status","unavailable"},{"complete",false},{"reason",reason}};
                finding["frame_timeline"]=Object{{"status","unavailable"},{"reason",reason}};
                finding["frame_trace_window"]=Object{{"status","unavailable"},{"reason",reason}};
            }
            const auto make_result_envelope=[&](const Value& source_finding) {
                Value envelope=Object{{"thread_id",scope.tid},{"start_time_us",scope.start_ns/1000},
                    {"end_time_us",scope.end_ns/1000},{"frame_start_ns",scope.start_ns},
                    {"frame_end_ns",scope.end_ns},{"analysis_depth",exact_depth}};
                for(const auto* key:{"states_ns","unknown_ns","primary_conclusion","query_coverage","evidence",
                        "sleep_investigation","d_wakeup_investigation","dependency_remaining_nodes","dependency_diagnostic","thread_identity",
                        "frame_components","frame_responsibility","frame_responsibility_status","render_thread_ids",
                        "android_frame_scope","joint_frame_scope","frame_analysis","frame_attribution","analysis_states_ns","frame_display_states_ns","frame_display_unknown_ns",
                        "functions","resource_context","kernel_wait_context","frame_timeline","frame_trace_window","wait_chain","wakeup_source_graph","dependency_continuation",
                        "decision_ids","selection","investigation_plan","query_profile","validation_hypotheses",
                        "source_status","continuation","analysis_purpose","metric_kind","metric_id","count","scope"})
                    if(!source_finding.at(key).null())envelope[key]=source_finding.at(key);
                return envelope;
            };
            Value finding_result=make_result_envelope(finding);
            finding["continuation"]=candidate_continuation(finding);
            finding_result["continuation"]=finding.at("continuation");
            finding["result"]=std::move(finding_result);
            findings.push_back(std::move(finding));
            for(const auto& receipt:unassessed_receipts)receipts.push_back(receipt);
            diagnostics.emplace_back(Object{{"status","insufficient"},{"reason",reason},
                {"observation_id",observation_id},{"purpose",purpose},{"query_profile",request.profile}});
        };

        if(value_text(member(member(request.identity,"scope"),"frame_window_status"))=="unavailable") {
            unassessed("frame_window_unavailable",nullptr);continue;
        }
        if(!source.store) {unassessed("incremental_source_unavailable",nullptr);continue;}
        if(!materialized) {unassessed("requested_scope_not_materialized",nullptr);continue;}
        if(!measured) {unassessed("incremental_scope_evidence_unavailable",nullptr);continue;}
        const auto& measured_ranges=value_array(measured->metadata.at("ranges"));
        bool range_identity_matches=measured_ranges.size()==request.ranges.size();
        for(std::size_t i=0;i<request.ranges.size()&&range_identity_matches;++i) {
            const auto& row=measured_ranges[i];const auto& expected=request.ranges[i];
            range_identity_matches=value_int(row.at("thread_id"),-1)==expected.tid&&
                value_int(row.at("start_ns"),-1)==expected.start_ns&&
                value_int(row.at("end_ns"),-1)==expected.end_ns;
        }
        if(!range_identity_matches) {unassessed("incremental_scope_identity_mismatch",nullptr);continue;}
        const bool full_profile=request.profile=="all"||request.profile=="deep";
        const auto& measured_coverage=measured->metadata.at("coverage");
        const bool complete=observed_scheduler_scope(measured_coverage)&&
            value_int(measured_coverage.at("requested_ns"),-1)==requested_ns;
        const bool shallow_reference=request.profile=="shallow"&&
            (purpose=="normal_control"||purpose=="baseline_frame_reference");
        if(!full_profile&&!shallow_reference) {
            unassessed("query_profile_insufficient_for_mechanism_investigation",measured.get());continue;
        }
        const bool partial_reference=!complete&&!shallow_reference&&!preserve_existing_shallow&&
            purpose=="baseline_frame_reference"&&request.ranges.size()==1&&
            (request.identity.at("side").text()=="target"||
             std::any_of(comparison.items.begin(),comparison.items.end(),[&](const auto& item){
                const auto& match=member(item.comparison,"frame_match");
                return comparable_normal_frame(match)&&value_text(member(match,"baseline_observation_id"))==observation_id;
            }));
        if(!complete&&!shallow_reference&&!partial_reference) {
            unassessed("incremental_scheduler_coverage_incomplete",measured.get());continue;
        }
        if(root_promotion&&evidence.scopes.size()!=original_plan.scopes.size()) {
            unassessed("original_root_evidence_set_unavailable",nullptr);continue;
        }

        type_stage="root_investigation";
        InvestigationResults investigated;
        if(root_promotion) {
            const PromotedRoot promotion{observation_id,promotion_index,measured};
            investigated=investigate_scopes_impl(sources,original_plan,evidence,comparison,
                query,resolved_policy,budget_state,control,request.profile,&promotion);
            project_finding_envelopes(investigated,original_plan,sources,comparison);
        } else {
            ScopePlan appended;appended.scopes.push_back(scope);
            EvidenceSet appended_evidence;appended_evidence.scopes.push_back(measured);
            ComparisonPlan no_comparison;
            investigated=investigate_scopes_impl(sources,appended,appended_evidence,no_comparison,
                query,resolved_policy,budget_state,control,request.profile);
        }
        if(partial_reference) {
            // Keep measured intervals for the pair without promoting an incomplete reference.
            unassessed("incremental_scheduler_coverage_incomplete",measured.get());
            if(!investigated.findings.items().empty()) {
                auto& raw=investigated.findings.items().front();
                for(const auto* field:{"_frame_measurements","frame_attribution"})
                    if(!raw.at(field).null())findings.back()[field]=std::move(raw[field]);
            }
            continue;
        }
        const auto suppress_conclusion=[](Value& conclusion) {
            auto* fields=std::get_if<Object>(&conclusion.data);if(!fields)return;
            for(const auto* key:{"impact_ns","impact_duration_ns","impact_duration_ms","confirmed_impact_ns"}) {
                const auto found=fields->find(key);if(found!=fields->end())found->second=Value();
            }
            const auto candidate=fields->find("candidate_impact_ns");
            if(candidate!=fields->end())candidate->second=I(0);
            const auto causal=fields->find("causal_claim");
            if(causal!=fields->end())causal->second=false;
        };
        const auto suppress_finding=[&](auto&& self,Value& current)->void {
            auto* fields=std::get_if<Object>(&current.data);if(!fields)return;
            const auto primary=fields->find("primary_conclusion");
            if(primary!=fields->end())suppress_conclusion(primary->second);
            for(const auto* key:{"hypotheses","validation_hypotheses"}) {
                const auto found=fields->find(key);if(found==fields->end())continue;
                if(auto* rows=std::get_if<Array>(&found->second.data))
                    for(auto& row:*rows)suppress_conclusion(row);
            }
            const auto components=fields->find("frame_components");
            if(components!=fields->end())if(auto* rows=std::get_if<Array>(&components->second.data))
                for(auto& row:*rows)if(auto* child=std::get_if<Object>(&row.data)) {
                    const auto found=child->find("finding");
                    if(found!=child->end())self(self,found->second);
                }
            (*fields)["target_jank_frame"]=false;
            (*fields)["confirmed_impact_ns"]=Value();
            (*fields)["causal_claim"]=false;
        };
        type_stage="finding_projection";
        for(auto& finding:investigated.findings.items()) {
            if(root_promotion) {
                finding["request_identity"]=request.identity;
                for(const auto& item:comparison.items)if(item.target_scope==promotion_index){
                    finding["comparison"]=item.comparison;break;
                }
                const auto& original=original_plan.scopes[promotion_index];
                for(const auto* key:{"operation_alignment","thread_selection"})
                    if(!member(original.observation,key).null())finding[key]=member(original.observation,key);
                for(const auto& binding:value_array(comparison.operation_bindings))
                    if(value_text(member(binding,"observation_id"))==observation_id) {
                        if(std::holds_alternative<Object>(member(binding,"scope").data))
                            for(const auto& field:std::get<Object>(member(binding,"scope").data))
                                finding["scope"][field.first]=field.second;
                        if(!member(binding,"operation_alignment").null())finding["operation_alignment"]=member(binding,"operation_alignment");
                    }
                finding["physical_execution_identity"]=physical_execution_identity(source.descriptor,member(finding,"scope"));
                finding["result"]["scope"]=finding.at("scope");
                finding["result"]["physical_execution_identity"]=finding.at("physical_execution_identity");
                finding["root_promotion"]=Object{{"status","authorized"},
                    {"from_depth","shallow"},{"to_depth","deep"},
                    {"original_scope_identity",canonical_scope_identity(request.identity.at("original_scope_identity"))}};
                findings.push_back(std::move(finding));
                continue;
            }
            finding["observation_id"]=observation_id;finding["request_identity"]=request.identity;
            // A shared complete fact query does not upgrade a shallow
            // comparison request into a deep causal investigation.
            finding["analysis_depth"]=full_profile?"deep":"shallow";
            finding["analysis_purpose"]=purpose;finding["population_role"]=purpose;
            finding["side"]=side;finding["metric_kind"]=metric_kind;finding["duration_ns"]=requested_ns;
            finding["scope"]=member(request.identity,"scope");
            if(!std::holds_alternative<Object>(finding.at("scope").data))finding["scope"]=Object{};
            if(!member(request.identity,"operation_alignment").null())
                finding["operation_alignment"]=member(request.identity,"operation_alignment");
            for(const auto* key:{"metric_id","count","sample_id","metric_definition_id",
                    "definition_revision","startup_type","measurement"})
                finding[key]=member(request.identity,key);
            finding["historical_revision_id"]=member(request.identity,"historical_revision_id");
            finding["startup_phase"]=member(request.identity,"startup_phase");
            if(finding.at("startup_phase").null())
                finding["startup_phase"]=member(member(request.identity,"location"),"phase");
            finding["source_id"]=member(source.descriptor,"source_id");
            finding["trace_id"]=member(request.identity,"trace_id").null()?
                member(source.descriptor,"trace_id"):member(request.identity,"trace_id");
            finding["evidence_refs"]=Array{};
            const auto& source_ref=member(source.descriptor,"original_path").null()?
                member(source.descriptor,"path"):member(source.descriptor,"original_path");
            if(!source_ref.null())finding["evidence_refs"].items().push_back(source_ref);
            const auto& location=member(request.identity,"location");
            if(!location.null())finding["evidence_refs"].items().push_back(location);
            auto& selection=finding["selection"];
            selection["observation_id"]=observation_id;selection["thread_id"]=scope.tid;
            selection["source_id"]=member(source.descriptor,"source_id");selection["side"]=side;
            selection["metric_kind"]=metric_kind;selection["purpose"]=purpose;
            selection["selected"]=side=="target"&&metric_kind=="jank";
            if(std::holds_alternative<Object>(request.identity.at("selection_hint").data))
                for(const auto& field:std::get<Object>(request.identity.at("selection_hint").data))
                    selection[field.first]=field.second;
            for(const auto* key:{"control_status","top_function","normalized_function"})
                if(!request.identity.at(key).null())finding[key]=request.identity.at(key);
            selection["start_ns"]=scope.start_ns;selection["end_ns"]=scope.end_ns;
            selection["ranges"]=requested_ranges;
            if(purpose=="history_review")
                selection["historical_revision_id"]=member(request.identity,"historical_revision_id");
            if(purpose=="normal_control"||purpose=="history_review") {
                suppress_finding(suppress_finding,finding);
            }
            Value finding_result=Object{{"thread_id",scope.tid},{"start_time_us",scope.start_ns/1000},
                {"end_time_us",scope.end_ns/1000},{"frame_start_ns",scope.start_ns},
                {"frame_end_ns",scope.end_ns}};
            finding["continuation"]=candidate_continuation(finding);
            finding_projection::project_frame_evidence(finding_result,finding,{"frame_analysis","frame_attribution"});
            for(const auto* key:{"states_ns","unknown_ns","query_coverage","evidence",
                    "dependency_remaining_nodes","dependency_diagnostic","thread_identity",
                    "frame_responsibility","frame_responsibility_status","render_thread_ids",
                    "android_frame_scope","joint_frame_scope","analysis_states_ns","frame_display_states_ns","frame_display_unknown_ns",
                    "kernel_wait_context",
                    "decision_ids","selection","investigation_plan","query_profile","analysis_depth",
                    "target_jank_frame","confirmed_impact_ns",
                    "analysis_purpose","metric_kind","metric_id","count","scope"})
                if(!finding.at(key).null())finding_result[key]=finding.at(key);
            if(member(member(finding,"native_frame_work_facts"),"_defer_card_evidence").null())
                finding_projection::copy_present(finding_result,finding,"wait_chain");
            finding["result"]=std::move(finding_result);
            findings.push_back(std::move(finding));
        }
        type_stage="decision_projection";
        for(auto& decision:investigated.decisions.items()) {
            decision["observation_id"]=observation_id;decision["purpose"]=purpose;
            decision["side"]=side;decision["metric_kind"]=metric_kind;
            if(purpose=="normal_control"||purpose=="history_review") {
                decision["impact_ns"]=Value();decision["impact_duration_ns"]=Value();
                decision["impact_duration_ms"]=Value();decision["candidate_impact_ns"]=0;
                decision["causal_claim"]=false;
            }
            decisions.push_back(std::move(decision));
        }
        for(auto& receipt:investigated.explanation_receipts.items()) {
            receipt["observation_id"]=observation_id;receipt["purpose"]=purpose;
            receipt["side"]=side;receipt["metric_kind"]=metric_kind;
            if(purpose=="normal_control"||purpose=="history_review")receipt["impact_ns"]=Value();
            receipts.push_back(std::move(receipt));
        }
        if(purpose!="normal_control"&&purpose!="history_review")
            for(auto& optimization:investigated.optimizations.items())optimizations.push_back(std::move(optimization));
        type_stage="continuation_projection";
        for(auto& item:std::get<Object>(investigated.continuation["dependency_queries"].data)) {
            const auto found=dependency_queries.find(item.first);
            if(found!=dependency_queries.end()&&found->second.json()!=item.second.json())
                throw std::runtime_error("incremental dependency continuation identity conflict");
            dependency_queries[item.first]=std::move(item.second);
        }
        for(const auto& id:value_array(investigated.continuation.at("eligible_observation_ids")))
            if(eligible_ids.insert(value_text(id)).second)eligible.push_back(id);
        for(const auto& item:value_array(investigated.diagnostics.at("items")))diagnostics.push_back(item);
    }
    type_stage="result_projection";
    result.findings=std::move(findings);result.decisions=std::move(decisions);
    result.optimizations=std::move(optimizations);result.explanation_receipts=std::move(receipts);
    result.continuation=Value::object();
    result.continuation["dependency_queries"]=std::move(dependency_queries);
    result.continuation["eligible_observation_ids"]=std::move(eligible);
    result.diagnostics=Object{{"status",diagnostics.empty()?"complete":"partial"},
        {"items",std::move(diagnostics)}};
    if(!indices)result.model_candidates=build_candidate_facts(result.findings.items(),resolved_policy);
    return result;
    } catch(const std::bad_variant_access& error) {
        scope_type_error("investigate_requested_scopes",type_stage,nullptr,error);
    }
}

InvestigationResults investigate_requested_scopes(const SourceSet& sources,const ScopePlan& original_plan,
        const EvidenceSet& evidence,const ComparisonPlan& comparison,ScopeQueryPort& query,
        const Value& resolved_policy,Value& budget_state,const std::vector<ScopeRequest>& new_requests,
        const ControlView& control) {
    const auto serial=[&] {
        return investigate_requested_scopes_serial(sources,original_plan,evidence,comparison,query,
            resolved_policy,budget_state,new_requests,control);
    };
    if(control.workers<=1||new_requests.size()<2||!dynamic_cast<UnitQueryPort*>(&query))return serial();
    ScopePlan requests;
    std::map<std::string,std::size_t> identities;
    for(const auto& request:new_requests) {
        check_cancel(control);
        if(request.source_index>=sources.entries.size()||
                !std::holds_alternative<Object>(request.identity.data))return serial();
        const auto id=value_text(request.identity.at("observation_id")).empty()?
            value_text(request.identity.at("id")):value_text(request.identity.at("observation_id"));
        if(id.empty())return serial();
        const auto prior=identities.emplace(id,request.source_index);
        // Cross-source identity conflicts retain the original ordered validator.
        if(!prior.second&&prior.first->second!=request.source_index)return serial();
        ScopeDescriptor scope;scope.source_index=request.source_index;
        requests.scopes.push_back(std::move(scope));
    }
    const auto lanes=scope_lanes(requests,true);
    std::vector<Value> budgets;
    const bool compact=member(member(resolved_policy,"_native_execution"),"compact_dependency_budget").integer()!=0;
    if(lanes.size()<2||!source_budgets(sources,requests,lanes,budget_state,budgets,compact))return serial();
    struct LaneResult {
        InvestigationResults value;
        std::exception_ptr error;
        std::size_t current=0;
    };
    std::vector<LaneResult> completed(lanes.size());
    std::vector<RequestedRowSpan> spans(new_requests.size());
    std::atomic<std::size_t> stop_before{new_requests.size()};
    auto worker_control=control;
    worker_control.workers=1; // One shared unit lease, never nested source pools.
    worker_control.execution_progress=nullptr;
    scope_source_lanes(lanes.size(),control,[&](std::size_t lane) {
        LaneResult out;out.current=lanes[lane].front();
        try {
            out.value=investigate_requested_scopes_serial(sources,original_plan,evidence,comparison,
                query,resolved_policy,budgets[lane],new_requests,worker_control,&lanes[lane],&spans,&out.current,&stop_before);
        } catch(...) {
            out.error=std::current_exception();
            auto prior=stop_before.load(std::memory_order_relaxed);
            while(out.current<prior&&!stop_before.compare_exchange_weak(prior,out.current,std::memory_order_relaxed)){}
        }
        return out;
    },[&](std::size_t lane,LaneResult out){completed[lane]=std::move(out);});
    const LaneResult* failed=nullptr;
    for(const auto& lane:completed)if(lane.error&&(!failed||lane.current<failed->current))failed=&lane;
    if(failed)std::rethrow_exception(failed->error);
    InvestigationResults result;
    Array findings,decisions,receipts,optimizations,diagnostics,eligible;
    std::array<Array*,6> output{{&findings,&decisions,&receipts,&optimizations,&diagnostics,&eligible}};
    for(std::size_t field=0;field<output.size();++field) {
        std::size_t total=0;
        for(const auto& span:spans)total+=span.end[field]-span.begin[field];
        output[field]->reserve(total);
    }
    std::vector<std::size_t> owner(new_requests.size());
    for(std::size_t lane=0;lane<lanes.size();++lane)for(auto index:lanes[lane])owner[index]=lane;
    std::set<std::string> eligible_ids;
    for(std::size_t n=0;n<new_requests.size();++n) {
        check_cancel(control);
        auto& row=completed[owner[n]].value;
        std::array<Array*,6> input{{&row.findings.items(),&row.decisions.items(),
            &row.explanation_receipts.items(),&row.optimizations.items(),
            &row.diagnostics["items"].items(),&row.continuation["eligible_observation_ids"].items()}};
        for(std::size_t field=0;field<input.size();++field)
            for(auto i=spans[n].begin[field];i<spans[n].end[field];++i) {
                auto& value=input[field]->at(i);
                if(field!=5||eligible_ids.insert(value_text(value)).second)output[field]->push_back(std::move(value));
            }
    }
    Object dependency_queries;
    for(std::size_t lane=0;lane<completed.size();++lane) {
        for(auto& item:std::get<Object>(completed[lane].value.continuation["dependency_queries"].data)) {
            const auto found=dependency_queries.find(item.first);
            if(found!=dependency_queries.end()&&found->second.json()!=item.second.json())
                throw std::runtime_error("incremental dependency continuation identity conflict");
            dependency_queries[item.first]=std::move(item.second);
        }
        merge_source_budget(budget_state,budgets[lane]);
    }
    result.findings=std::move(findings);result.decisions=std::move(decisions);
    result.optimizations=std::move(optimizations);result.explanation_receipts=std::move(receipts);
    result.continuation=Value::object();
    result.continuation["dependency_queries"]=std::move(dependency_queries);
    result.continuation["eligible_observation_ids"]=std::move(eligible);
    result.diagnostics=Object{{"status",diagnostics.empty()?"complete":"partial"},{"items",std::move(diagnostics)}};
    result.model_candidates=build_candidate_facts(result.findings.items(),resolved_policy);
    return result;
}


void append_window_raw_previews(const SourceSet& sources,ScopePlan& plan,ScopeQueryPort& query,
        const InvestigationResults& investigation,const ControlView& control) {
    auto* native=dynamic_cast<UnitQueryPort*>(&query);if(!native)return;
    std::set<std::pair<I,I>> windows;
    std::map<std::size_t,std::map<I,std::vector<I>>> render_threads;
    std::map<std::pair<std::string,std::string>,const Value*> findings;
    for(const auto& finding:value_array(investigation.findings))
        findings.emplace(std::make_pair(value_text(member(finding,"source_id")),value_text(member(finding,"observation_id"))),&finding);
    std::map<std::pair<std::size_t,I>,std::vector<const ScopeDescriptor*>> window_scopes;
    for(const auto& scope:plan.scopes) {
        const I row=value_int(member(member(scope.observation,"window"),"row"),-1);
        if(row>=0)window_scopes[{scope.source_index,row}].push_back(&scope);
    }
    for(auto& resolution:plan.external_frame_resolution.items()) {
        check_cancel(control);
        const auto& row=resolution.at("observation");const auto& decision=resolution.at("frame_decision");
        const I source_index=value_int(resolution.at("source_index"),-1),number=value_int(member(row,"row"),-1);
        if(source_index<0||std::size_t(source_index)>=sources.entries.size()||number<0||decision.null())continue;
        if(!windows.emplace(source_index,number).second)continue;
        const auto& source=sources.acquire(std::size_t(source_index));if(!source.store)continue;
        const auto& store=*source.store;
        const auto convert=[&](const char* nanos,const char* millis) {
            const auto& ns=row.at(nanos);if(!ns.null())return perfsage::microsecond_ns(value_int(ns,-1));
            const double ms=value_number(row.at(millis),-1);return ms>=0&&ms<=double(kMaxExact)/1e6?perfsage::milliseconds_ns(ms):I(-1);
        };
        const I start=convert("start_ns","start_ms"),end=convert("end_ns","end_ms");
        if(!valid_span(start,end))continue;
        I main=value_int(member(member(decision,"application_selection"),"selected_thread_id"),-1);
        if(main<=0)main=value_int(row.at("thread_id"),-1);
        const auto source_id=value_text(source.descriptor.at("source_id"));
        const std::string refkind=value_text(store.metadata.at("source_ref_kind"))=="sqlite_row_id"?"sqlite_row_id":"thread_function_index";
        const auto seed_entry=plan.window_preview_seeds.find({std::size_t(source_index),number});
        const WindowPreviewSeeds* seeds=seed_entry==plan.window_preview_seeds.end()?nullptr:&seed_entry->second;
        // A display-only prefix is justified by saved key calls/boundaries,
        // never by an arbitrary open envelope or a second frame selection.
        const I period=value_int(decision.at("refresh_period_ns"),0);
        const I prefix_limit=bounded_window_preview_limit(period);
        const I lower=bounded_window_preview_lower(store,start,period);
        I display_start=start;
        const auto earlier=[&](I a,I b) {
            if(a>=0&&b>a&&a<start&&b>lower)display_start=std::min(display_start,std::max(lower,a));
        };
        if(seeds)for(const auto& thread:seeds->calls_by_thread) {
            const auto& functions=store.function_rows(thread.first);
            for(const I index:thread.second)if(index>=0&&std::size_t(index)<functions.size()) {
                check_cancel(control);const auto& fn=functions[std::size_t(index)];
                if(fn.closed)earlier(fn.start(),fn.end());
            }
        }
        for(const auto& marker:value_array(decision.at("fence_markers")))
            earlier(value_int(marker.at("start_ns"),-1),value_int(marker.at("end_ns"),-1));
        std::vector<std::pair<I,std::string>> tids;std::set<I> seen,core;bool threads_truncated=false;
        const auto admit=[&](I tid,const char* role,bool essential=false) {
            if(tid<=0)return;
            if(seen.count(tid)){if(essential)core.insert(tid);return;}
            if(tids.size()>=8) {
                threads_truncated=true;if(!essential)return;
                const auto optional=std::find_if(tids.rbegin(),tids.rend(),[&](const auto& item){return !core.count(item.first);});
                if(optional==tids.rend())return;
                seen.erase(optional->first);tids.erase(std::next(optional).base());
            }
            seen.insert(tid);if(essential)core.insert(tid);tids.emplace_back(tid,role);
        };
        admit(main,"main",true);
        // RenderThread is an observed scheduler identity in the same process,
        // not a guessed frame match. No unrelated named thread is admitted.
        auto renders=render_threads.find(std::size_t(source_index));
        if(renders==render_threads.end()) {
            std::map<I,std::vector<I>> rows;
            for(const auto& entry:store.thread_names()) {
                check_cancel(control);if(entry.second!="RenderThread")continue;
                if(const auto* pid=store.process_id(entry.first))rows[*pid].push_back(entry.first);
            }
            renders=render_threads.emplace(std::size_t(source_index),std::move(rows)).first;
        }
        if(main>0)if(const auto* pid=store.process_id(main)) {
            const auto found=renders->second.find(*pid);
            if(found!=renders->second.end())for(const I tid:found->second)admit(tid,"render",tid==found->second.front());
        }
        // Preserve the mature participant order. Core preservation only
        // changes admission when more than eight actual threads compete.
        for(const auto* field:{"pipeline_stages","fence_markers"})
            for(const auto& part:value_array(decision.at(field))) {
                const auto role=value_text(part.at("thread_role"));
                const auto boundary=value_text(part.at("boundary_role"));
                const bool essential=role=="present"||role=="composition"||
                    boundary=="start_composition"||boundary=="end_composition";
                admit(value_int(part.at("thread_id"),-1),"context",essential);
            }
        // An unbounded/short Fence cycle may retain its exact present wait
        // only in the stage-resolution proof. It remains a fixed display role
        // even when no independent composition investigation was admitted.
        I present_tid=-1,present_call=-1;
        const auto& present=member(member(decision,"pipeline_stage_resolution"),"present_fence_wait");
        const auto declared_source=value_text(member(present,"source_id"));
        const bool same_present_source=declared_source==source_id||
            (declared_source.empty()&&value_text(member(present,"source_context"))=="containing_native_source");
        const I saved_tid=value_int(member(present,"thread_id"),-1),saved_call=value_int(member(present,"source_call_index"),-1);
        if(same_present_source&&value_text(member(present,"refkind"))==refkind&&saved_tid>0&&saved_call>=0) {
            const auto& calls=store.function_rows(saved_tid);
            if(std::size_t(saved_call)<calls.size()) {
                const auto& fn=calls[std::size_t(saved_call)];
                const bool row_identity=refkind!="sqlite_row_id"||value_int(member(present,"source_row_id"),-1)==fn.line;
                if(fn.tid==saved_tid&&row_identity&&fn.line==value_int(member(present,"source_line"),-1)&&
                    fn.start()==value_int(member(present,"start_ns"),-1)&&fn.end()==value_int(member(present,"end_ns"),-1)&&
                    fn.closed&&value_bool(member(present,"closed"))&&fn.start()<end&&fn.end()>display_start) {
                    present_tid=saved_tid;present_call=saved_call;admit(present_tid,"present",true);
                }
            }
        }
        if(seeds)for(const auto& role:seeds->roles_by_thread)admit(role.first,role.second.c_str(),role.second=="content_producer");
        Array edges;I observed_relations=0,outside_display_relations=0,unavailable_path_relations=0;
        std::set<std::string> selected_relations;std::set<I> excluded_causal;
        // Raw context does not create its own wake graph. Only the final long
        // representative (or a proven stage of it) may contribute a root path.
        // Short-window secondary findings retain their own selected previews.
        const auto scoped=window_scopes.find({std::size_t(source_index),number});
        const auto& representative=member(decision,"representative");
        if(value_text(member(decision,"kind"))=="long_frame"&&scoped!=window_scopes.end())
            for(const auto* scope:scoped->second) {
                check_cancel(control);
                const auto& parent=member(scope->observation,"pipeline_parent_frame");
                const I selected_tid=value_int(member(representative,"thread_id"),-1);
                const I selected_start=value_int(member(representative,"start_ns"),-1),selected_end=value_int(member(representative,"end_ns"),-1);
                const bool exact=scope->tid==selected_tid&&((scope->start_ns==selected_start&&scope->end_ns==selected_end)||
                    std::any_of(scope->frame_links.begin(),scope->frame_links.end(),[&](const FrameLink& link){
                        return link.tid==selected_tid&&link.start_ns==selected_start&&link.end_ns==selected_end;
                    }));
                if(!exact&&(parent.null()||parent.json()!=representative.json()))continue;
                auto observation=value_text(member(scope->observation,"observation_id"));
                if(observation.empty())observation=value_text(member(scope->observation,"id"));
                const auto found=findings.find({source_id,observation});if(found==findings.end())continue;
                const auto& preview=member(*found->second,"frame_trace_window");
                const auto& selection=member(preview,"preview_selection");
                if(value_text(member(selection,"schema"))!="native-preview-selection/1"||
                    value_text(member(selection,"source_id"))!=source_id)continue;
                for(const auto& relation:value_array(member(preview,"relations"))) {
                    const auto id=value_text(member(relation,"id"));
                    if(id.empty()||!selected_relations.insert(id).second)continue;
                    const I wakee=std::stoll(value_text(member(relation,"target_thread"),"-1"));
                    const I waker=std::stoll(value_text(member(relation,"source_thread"),"-1"));
                    const I stamp=value_int(member(relation,"target_ns"),-1);
                    if(wakee<=0||waker<=0)continue;
                    const std::size_t needed=std::size_t(!seen.count(wakee))+
                        std::size_t(waker!=wakee&&!seen.count(waker));
                    if(needed>8-tids.size()) {
                        threads_truncated=true;++unavailable_path_relations;
                        if(!seen.count(wakee))excluded_causal.insert(wakee);
                        if(!seen.count(waker))excluded_causal.insert(waker);
                        continue;
                    }
                    admit(wakee,"dependency");admit(waker,"dependency");
                    // A selected blocker remains a causal context thread when
                    // its real wake lies outside this display interval. Do not
                    // move the instant or query a wider range to draw an arrow.
                    if(stamp<display_start||stamp>=end){++outside_display_relations;continue;}
                    ++observed_relations;if(edges.size()>=64)continue;
                    edges.emplace_back(Object{{"wakee_tid",wakee},{"waker_tid",waker},
                        {"source_lines",member(relation,"source_lines")},{"stamp_ns",stamp},{"depth",I(0)}});
                }
            }
        ScopeDescriptor window;window.source_index=std::size_t(source_index);window.tid=main;
        window.start_ns=display_start;window.end_ns=end;
        Array tracks;std::vector<std::pair<ScopeDescriptor,std::shared_ptr<const ScopeEvidence>>> participants;
        std::vector<std::vector<I>> source_calls;source_calls.reserve(tids.size());
        bool calls_truncated=false,states_truncated=false;
        std::map<I,bool> thread_calls_truncated,thread_parent_gaps;
        std::map<I,std::size_t> pinned_calls;
        std::map<std::pair<I,std::string>,const facts::State*> original_states;
        for(const auto& thread:tids) {
            check_cancel(control);const I tid=thread.first;ScopeDescriptor local;local.ordinal=window.ordinal;local.source_index=window.source_index;
    local.tid=tid;local.start_ns=window.start_ns;local.end_ns=window.end_ns;
            // Reuse the source generation's immutable interval index. Selection
            // is capped before numeric query packets or measured groups exist.
            const auto context=perfsage::trace_preview_calls(native->thread_handle(window.source_index,tid),display_start,end,81,control.cancelled);
            const auto& functions=store.function_rows(tid);std::set<I> selected_calls;
            const auto pin=[&](I index,bool required) {
                std::set<I> chain,ancestry;I current=index;
                while(current>=0&&std::size_t(current)<functions.size()&&ancestry.insert(current).second) {
                    check_cancel(control);const auto& fn=functions[std::size_t(current)];
                    if(fn.start()<end&&fn.end()>display_start&&!perfsage::non_stack_marker(fn.name(),fn.asynchronous))chain.insert(current);
                    current=fn.parent;if(ancestry.size()>=128&&current>=0){thread_parent_gaps[tid]=true;break;}
                }
                std::set<I> combined=selected_calls;combined.insert(chain.begin(),chain.end());
                if(combined.size()>80){if(required)thread_parent_gaps[tid]=true;thread_calls_truncated[tid]=true;return;}
                selected_calls=std::move(combined);
            };
            if(tid==present_tid&&present_call>=0)pin(present_call,true);
            if(seeds) {
                const auto found=seeds->calls_by_thread.find(tid);
                if(found!=seeds->calls_by_thread.end())for(const I index:found->second)pin(index,true);
                const auto limited=seeds->calls_truncated.find(tid);
                thread_calls_truncated[tid]|=limited!=seeds->calls_truncated.end()&&limited->second;
                if(tid==main)thread_calls_truncated[tid]|=seeds->frames_truncated;
            }
            pinned_calls[tid]=selected_calls.size();
            // Context is optional after the observed frame/marker seeds and
            // intact ancestor chains have consumed their real call positions.
            for(const I index:context) {
                if(selected_calls.count(index))continue;
                const auto before=selected_calls.size();pin(index,false);
                if(selected_calls.size()==before&&!selected_calls.count(index))thread_calls_truncated[tid]=true;
            }
            thread_calls_truncated[tid]|=context.size()>80||thread_parent_gaps[tid];
            calls_truncated|=thread_calls_truncated[tid];
            source_calls.emplace_back();auto& keys=source_calls.back();keys.reserve(selected_calls.size()*2);
            for(const I index:selected_calls)keys.insert(keys.end(),{I(0),index});
            auto evidence=std::make_shared<ScopeEvidence>();evidence->scope=local;
            evidence->source_calls={keys.data(),keys.size()};
            const auto& states=store.state_rows(tid);
            const auto first=std::lower_bound(states.begin(),states.end(),display_start,
                [](const facts::State& state,I stamp){return state.end()<=stamp;});
            const auto last=std::lower_bound(first,states.end(),end,
                [](const facts::State& state,I stamp){return state.start()<stamp;});
            std::set<std::size_t> selected;Array state_rows;I known=0;
            // Pin both recorded wake endpoints before filling the same 180-state cap.
            // Otherwise a late waker Running interval can disappear while its
            // selected relation and the wakee wait endpoint remain visible.
            for(const auto& edge:edges) {
                const I stamp=value_int(edge.at("stamp_ns"),-1);
                auto found=std::lower_bound(first,last,stamp,[](const facts::State& state,I value){return state.end()<value;});
                if(value_int(edge.at("wakee_tid"),-1)==tid&&found!=last&&found->start()<stamp&&found->end()==stamp)
                    selected.insert(std::size_t(found-states.begin()));
                if(value_int(edge.at("waker_tid"),-1)==tid)
                    for(;found!=last&&found->start()<=stamp;++found)
                        if(found->kind==1&&found->end()>=stamp) {
                            selected.insert(std::size_t(found-states.begin()));break;
                        }
            }
            for(auto it=first;it!=last&&selected.size()<180;++it)selected.insert(std::size_t(it-states.begin()));
            states_truncated|=std::size_t(last-first)>selected.size();
            for(const auto index:selected) {
                const auto& state=states[index];if(state.kind<1||state.kind>5)continue;
                static constexpr const char* labels[]={"unknown","running","runnable","sleep","d","io"};
                const auto id="state:"+std::to_string(tid)+":"+std::to_string(index);
                const I a=std::max(display_start,state.start()),b=std::min(end,state.end());if(b<=a)continue;known+=b-a;
                original_states.emplace(std::make_pair(tid,id),&state);
                state_rows.emplace_back(Object{{"id",id},{"state",labels[state.kind]},
                    {"start_ns",a},{"end_ns",b},{"source_state_index",I(index)}});
            }
            tracks.emplace_back(Object{{"thread_id",tid},{"thread_role",thread.second},
                {"states",std::move(state_rows)},{"coverage",Object{{"complete",known==end-display_start}}}});
            participants.emplace_back(std::move(local),std::move(evidence));
        }
        const bool selected_edges_truncated=std::size_t(observed_relations)>edges.size();
        Value graph=Object{{"edges",std::move(edges)},{"truncated",selected_edges_truncated}};
        Value preview=frame_preview(store,window,tracks,participants,graph,control,8,nullptr,source_id);
        preview["source_id"]=source_id;preview["refkind"]=refkind;
        if(!decision.at("content_preview_audit").null())preview["content_preview_audit"]=decision.at("content_preview_audit");
        preview["context_kind"]="requested_window_raw_facts";preview["presentation_claim"]=false;
        preview["analysis_range"]=Object{{"start_ns",start},{"end_ns",end},{"interval","half_open"},
            {"unit","ns"},{"coordinate_system","source_native_trace_time"},{"source_id",source_id}};
        preview["display_range"]=Object{{"start_ns",display_start},{"end_ns",end},{"interval","half_open"},
            {"unit","ns"},{"coordinate_system","source_native_trace_time"},{"source_id",source_id},
            {"basis","bounded_saved_key_context"},{"pre_context_limit_ns",prefix_limit},
            {"trace_origin_ns",store.first}};
        if(seeds)threads_truncated|=seeds->threads_truncated;
        preview["threads_truncated"]=threads_truncated;
        preview["outside_display_relation_count"]=outside_display_relations;
        preview["excluded_causal_thread_count"]=I(excluded_causal.size());
        preview["unavailable_relation_count"]=value_int(preview.at("unavailable_relation_count"),0)+unavailable_path_relations;
        preview["relations_truncated"]=selected_edges_truncated||unavailable_path_relations>0||value_bool(preview.at("relations_truncated"));
        preview["truncated"]=threads_truncated||calls_truncated||states_truncated||value_bool(preview.at("truncated"));
        preview["observed_event_count_exact"]=!value_bool(preview.at("truncated"));
        preview["source_open_marker_count"]=I(store.open_markers);
        if(store.open_markers)preview["source_gap"]="unclosed_source_markers_not_localized_in_fact_store";
        preview["status"]=value_bool(preview.at("truncated"))||value_bool(preview.at("relations_truncated"))||
            store.open_markers?"partial":"complete";
        if(main<=0)preview["identity_gap"]="application_thread_identity_unavailable";
        Array application_observations;
        if(seeds)for(const auto& frame:seeds->application_frames) {
            if(frame.source_call<0||frame.tid!=main)continue;
            const auto& rows=store.function_rows(frame.tid);
            if(std::size_t(frame.source_call)>=rows.size())continue;
            const auto& fn=rows[std::size_t(frame.source_call)];
            const I identity=refkind=="sqlite_row_id"?fn.line:frame.source_call;
            application_observations.emplace_back(Object{{"source_id",source_id},{"thread_id",frame.tid},
                {"refkind",refkind},{"source_call_index",frame.source_call},{"source_line",fn.line},
                {"frame_identity",frame.frame_identity},{"name",fn.name()},
                {"event_id","function:"+std::to_string(identity)},
                {"original_start_ns",fn.start()},{"original_end_ns",fn.end()},
                {"start_ns",std::max(start,fn.start())},{"end_ns",std::min(end,fn.end())},
                {"association","temporal_overlap_only"},{"presentation_claim",false},{"fence_causal_claim",false}});
        }
        preview["window_application_observations"]=Object{{"items",std::move(application_observations)},
            {"domain","requested_window"},{"truncated",seeds&&seeds->frames_truncated},
            {"fence_frame_match_status",decision.at("kind")},{"presentation_claim",false}};
        for(auto& track:preview["tracks"].items()) {
            const I tid=value_int(track.at("thread_id"),-1);track["source_id"]=source_id;track["refkind"]=refkind;
            if(value_text(track.at("kind"))=="slice") {
                track["selection_policy"]="observed_key_calls_and_ancestors_then_bounded_context";
                track["call_budget"]=80;track["pinned_call_count"]=I(pinned_calls[tid]);
                track["calls_truncated"]=thread_calls_truncated[tid];
                track["ancestor_gap"]=thread_parent_gaps[tid];
                track["context_coverage"]=thread_calls_truncated[tid]?"partial_not_evidence_of_absence":"complete";
            }
            const auto& functions=store.function_rows(tid);
            for(auto& event:track["events"].items()) {
                event["source_id"]=source_id;event["thread_id"]=tid;
                const auto state=original_states.find({tid,value_text(event.at("id"))});
                if(state!=original_states.end()) {
                    const auto& row=*state->second;event["refkind"]="state_index";
                    event["original_start_ns"]=row.start();event["original_end_ns"]=row.end();
                    event["closed"]=row.end_line()>0;event["open_end"]=row.end_line()<=0;
                    event["source_state_index"]=I(&row-store.state_rows(tid).data());
                    event["source_lines"]=Array{Value(row.line()),Value(row.end_line())};
                    event["clipped"]=row.start()<display_start||row.end()>end;continue;
                }
                if(value_text(track.at("kind"))!="slice")continue;
                const auto id=value_text(event.at("id"));const auto position=id.rfind(':');
                if(position==std::string::npos)continue;const I identity=std::stoll(id.substr(position+1));
                // Selected call positions are bounded; avoid a per-event full thread scan.
                const auto participant=std::find_if(tids.begin(),tids.end(),[&](const auto& item){return item.first==tid;});
                if(participant==tids.end())continue;const auto local=std::size_t(participant-tids.begin());
                for(std::size_t n=0;n<source_calls[local].size();n+=2) {
                    const I index=source_calls[local][n+1];const auto& fn=functions[std::size_t(index)];
                    if((refkind=="sqlite_row_id"?fn.line:index)!=identity)continue;
                    event["refkind"]=refkind;event["source_call_index"]=index;
                    event["source_row_id"]=refkind=="sqlite_row_id"?Value(fn.line):Value();
                    event["source_line"]=fn.line;event["original_start_ns"]=fn.start();event["original_end_ns"]=fn.end();
                    if(refkind!="sqlite_row_id"&&fn.closed)event["source_end_line"]=fn.end_line;
                    event["closed"]=fn.closed;event["original_parent_call_index"]=fn.parent>=0?Value(fn.parent):Value();
                    if(fn.parent>=0&&std::size_t(fn.parent)<functions.size()) {
                        const I parent_id=refkind=="sqlite_row_id"?functions[std::size_t(fn.parent)].line:fn.parent;
                        event["original_parent_event_id"]="function:"+(tid==main?std::string():std::to_string(tid)+":")+std::to_string(parent_id);
                    } else event["original_parent_event_id"]=Value();
                    I depth=0,parent=fn.parent;std::set<I> ancestry;
                    while(parent>=0&&std::size_t(parent)<functions.size()&&ancestry.insert(parent).second&&depth<128) {
                        ++depth;parent=functions[std::size_t(parent)].parent;
                    }
                    event["original_depth"]=depth;break;
                }
            }
        }
        for(auto& relation:preview["relations"].items()) {
            relation["source_id"]=source_id;relation["association"]="recorded_sched_wakeup";
            relation["causal_claim"]=false;
        }
        resolution["raw_trace_window"]=std::move(preview);
    }
}

} // namespace perfsage::unit
