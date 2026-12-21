#include "trace_time.h"
#include "analysis_evidence.h"
#include "resource_measurement_index.h"
#include "priority_semantics.h"
#include "interval_sets.h"
#include "marker_semantics.h"
#include "transaction_identity.h"
#include <algorithm>
#include <map>
#include <memory>
#include <numeric>
#include <regex>
#include <sstream>
#include <stdexcept>
#include <tuple>

namespace perfsage::analysis {
namespace {
using I=std::int64_t;
using facts::Value;
using facts::Object;
using facts::Array;
constexpr I kMaxExact=9007199254740991LL;
void check_cancelled(const std::uint32_t* cancelled) {
    if(cancelled&&*cancelled)throw std::runtime_error("native analysis cancelled");
}
void poll_cancelled(const std::uint32_t* cancelled,std::size_t position) {
    if((position&4095u)==0u)check_cancelled(cancelled);
}
const Array& rows(const Value& value) {
    static const Array empty;
    const auto* result=std::get_if<Array>(&value.data);return result?*result:empty;
}
const Value& member(const Value& value,const char* key) {
    static const Value missing;
    const auto* fields=std::get_if<Object>(&value.data);if(!fields)return missing;
    const auto found=fields->find(key);return found==fields->end()?missing:found->second;
}
I value_int(const Value& value,I fallback=0) {return value.integer(fallback);}
std::string value_text(const Value& value) {return value.text();}
bool value_bool(const Value& value,bool fallback=false) {
    const auto* result=std::get_if<bool>(&value.data);return result?*result:fallback;
}
std::vector<I> lexical(const std::vector<std::string>& names) {
    auto sorted=names;std::sort(sorted.begin(),sorted.end());
    std::vector<I> result;for(const auto& name:names)
        result.push_back(std::lower_bound(sorted.begin(),sorted.end(),name)-sorted.begin());
    return result;
}
I code(std::vector<std::string>& names,const std::string& name) {
    const auto found=std::find(names.begin(),names.end(),name);
    if(found!=names.end())return found-names.begin();names.push_back(name);return I(names.size()-1);
}
int gc_kind(const std::string& name) {
    const auto semantic=perfsage::hitrace_name(name);
    if(ark_gc_execution(semantic))return 1;
    static const std::array<std::regex,3> patterns{{
        std::regex(R"(^(?:GC:\s*Wait For Completion(?:\s+\w+)*|(?:art::gc::Heap::)?WaitForGcToComplete(?:Locked)?|WaitForGC)(?:$|[ (]))",std::regex::icase),
        std::regex(R"(^(?:(?:Alloc|Background|Explicit|NativeAlloc|CollectorTransition)\s+)?(?:young\s+)?(?:concurrent copying|concurrent mark sweep|mark sweep|semi-space|mark compact)\s+GC$)",std::regex::icase),
        std::regex(R"(^(?:ProcessMarkStack|CopyingPhase|ScanImmuneSpaces|VisitConcurrentRoots|ClearFromSpace|SweepArray|ProcessReferences|Suspending mutator threads|Mutator threads suspended(?: for ScopedPause)?|Resuming mutator threads)$)")}};
    for(std::size_t i=0;i<patterns.size();++i)
        if(std::regex_search(semantic.begin(),semantic.end(),patterns[i]))return int(i);
    return -1;
}
// Each literal set covers every branch of its adjacent regex. It is only
// a necessary-condition guard; the regex remains the semantic authority.
struct GuardedMechanismPattern {
    std::regex expression;
    std::array<const char*,5> literals;
    bool matches(const std::string& name) const {
        for(const auto* literal:literals) {
            if(!literal)break;
            if(name.find(literal)!=std::string::npos)return std::regex_search(name,expression);
        }
        return false;
    }
};
int network_kind(const std::string& name) {
    // Order is the existing mechanism ABI, not a new list of root names.
    static const std::array<std::pair<int,GuardedMechanismPattern>,5> patterns{{
        {1,{std::regex(R"((?:^|[ :.#])(?:getaddrinfo|android_getaddrinfofornet|InetAddress[.#]getAllByName)(?:\b|[ (]))"),{{"getaddrinfo","InetAddress"}}}},
        {0,{std::regex(R"((?:tcp_v[46]_connect|Socket[.#]connect)(?:\b|[ (]))"),{{"tcp_v4_connect","tcp_v6_connect","Socket"}}}},
        {4,{std::regex(R"((?:SSL_connect|SSL_do_handshake|ConscryptEngine[.#]beginHandshake)(?:\b|[ (]))"),{{"SSL_connect","SSL_do_handshake","ConscryptEngine"}}}},
        {3,{std::regex(R"((?:tcp_recvmsg|SocketInputStream[.#](?:read|socketRead0)|SSL_read)(?:\b|[ (]))"),{{"tcp_recvmsg","SocketInputStream","SSL_read"}}}},
        {2,{std::regex(R"(HttpExec::(?:BuildRequestCallback|RequestCallback)(?:\b|[ (]))"),{{"HttpExec::"}}}}}};
    for(const auto& pattern:patterns)if(pattern.second.matches(name))return pattern.first;return -1;
}
I supplementary_mask(const std::string& name) {
    static const std::array<GuardedMechanismPattern,13> patterns{{
        {std::regex(R"((?:sqlite3_step|SQLiteConnection[.#]execute(?:For\w+)?|RdbStore::(?:Query|ExecuteSql))\b)"),{{"sqlite3_step","SQLiteConnection","RdbStore::"}}},
        {std::regex(R"((?:SQLiteConnectionPool[.#]waitForConnection(?:Locked)?|sqlite3_blocking_step)\b)"),{{"SQLiteConnectionPool","sqlite3_blocking_step"}}},
        {std::regex(R"((?:^|[ :.#])(?:fsync|fdatasync|FileChannel[.#]force)\b)"),{{"fsync","fdatasync","FileChannel"}}},
        {std::regex(R"((?:SQLiteSession[.#]endTransaction|sqlite3BtreeCommitPhase(?:One|Two))\b)"),{{"SQLiteSession","sqlite3BtreeCommitPhase"}}},
        {std::regex(R"((?:JSON[.:#]+(?:parse|Parse)|cJSON_Parse(?:WithOpts)?|nlohmann::.*\bparse)\b)"),{{"JSON","cJSON_Parse","nlohmann::"}}},
        {std::regex(R"((?:JSON[.:#]+(?:stringify|Stringify)|cJSON_Print(?:Unformatted)?|ObjectOutputStream[.#]writeObject)\b)"),{{"JSON","cJSON_Print","ObjectOutputStream"}}},
        {std::regex(R"((?:zlib::(?:inflate|deflate)|Brotli(?:DecoderDecompress|EncoderCompress)|ZSTD_(?:decompress|compress)|LZ4_(?:decompress_safe|compress_default))\b)"),{{"zlib::","Brotli","ZSTD_","LZ4_"}}},
        {std::regex(R"((?:EVP_(?:Encrypt|Decrypt)(?:Update|Final_ex)|AES_(?:encrypt|decrypt)|Cipher[.#]doFinal)\b)"),{{"EVP_","AES_","Cipher"}}},
        {std::regex(R"((?:std::(?:stable_sort|sort)|Arrays[.#]sort|Collections[.#]sort)\b)"),{{"std::","Arrays","Collections"}}},
        {std::regex(R"((?:art::gc::Heap::AllocObject\w*|ObjectFactory::New\w+)\b)"),{{"art::gc::Heap::AllocObject","ObjectFactory::New"}}},
        {std::regex(R"((?:WaitForGcToComplete|WaitForGC|SuspendAll|StopTheWorld|SafepointSynchronize::begin)\b)"),{{"WaitForGcToComplete","WaitForGC","SuspendAll","StopTheWorld","SafepointSynchronize::begin"}}},
        {std::regex(R"((?:handle_mm_fault|do_swap_page|major_page_fault)\b)"),{{"handle_mm_fault","do_swap_page","major_page_fault"}}},
        {std::regex(R"((?:try_to_free_pages|do_try_to_free_pages|direct[ _]reclaim)\b)"),{{"try_to_free_pages","do_try_to_free_pages","direct"}}}}};
    I mask=0;for(std::size_t i=0;i<patterns.size();++i)if(patterns[i].matches(name))mask|=I(1)<<i;return mask;
}
Value intervals(const I* values,std::size_t count,std::size_t width,std::size_t offset=0) {
    Array result;for(std::size_t i=0;i<count;i+=width)
        result.emplace_back(Object{{"start_ns",values[i+offset]},{"end_ns",values[i+offset+1]}});
    return result;
}
Value trace_marker(const std::string& reference_prefix,I tid,const std::string& name,
        I start,I end,I source_call,I source_line) {
    Array references;
    if(source_line>0)references.emplace_back(reference_prefix+std::to_string(source_line));
    return Object{{"name",name},{"start_ns",start},{"end_ns",end},
        {"thread_id",tid},{"source_call_id",source_call},{"evidence_refs",std::move(references)}};
}
}

bool ark_gc_execution(std::string_view semantic) {
    // Child helpers need their own reviewed GC execution point.
    if(semantic.substr(0,11)!="PartialGC::"&&semantic.substr(0,8)!="FullGC::"&&
       semantic.substr(0,4)!="GC::")return false;
    static const std::regex execution(
        R"(^(?:PartialGC::(?:RunPhases[01](?:;.*)?|Initialize|Mark|Sweep|Evacuate|Finish)|FullGC::(?:RunPhases(?:;.*)?|Initialize|Mark|Sweep|Finish)|GC::(?:MarkOldToNew|MarkRoots|ProcessOldToNew|ProcessNativeDelete|MarkJitCodeMap))$)");
    return std::regex_match(semantic.begin(),semantic.end(),execution);
}

int gc_marker_kind(const std::string& name) {return gc_kind(name);}
int network_marker_kind(const std::string& name) {return network_kind(name);}
std::int64_t supplementary_marker_mask(const std::string& name) {return supplementary_mask(name);}

Value resource_measurements(const facts::Store& store,I tid,
        const std::vector<std::pair<I,I>>& scopes,const std::uint32_t* cancelled,const ResourceMeasurementIndex* index) {
    check_cancelled(cancelled);
    if(tid<=0||scopes.empty())throw std::invalid_argument("resource measurement requires an exact thread scope");
    I requested=0,previous=-1;
    for(const auto& span:scopes) {
        if(span.first<0||span.second<=span.first||span.second>kMaxExact||span.first<previous)
            throw std::invalid_argument("resource measurement scopes must be ordered, disjoint and half-open");
        if(span.second-span.first>kMaxExact-requested)throw std::overflow_error("resource measurement duration overflow");
        requested+=span.second-span.first;previous=span.second;
    }
    if(index&&!index->bound(store))throw std::invalid_argument("resource index belongs to another Store");
    const auto selected=[&](ResourceMeasurementIndex::Family family,std::size_t count) {
        return index?index->select(family,scopes,cancelled):ResourceMeasurementIndex::all(count);
    };
    std::size_t resource_visits=0;
    const auto intersect_scopes=[&](I start,I end) {
        std::vector<std::pair<I,I>> result;
        for(const auto& span:scopes) {
            if(span.first>=end)break;if(span.second<=start)continue;
            const I left=std::max(start,span.first),right=std::min(end,span.second);
            if(left<right)result.emplace_back(left,right);
        }
        return result;
    };
    const auto union_duration=[](std::vector<std::pair<I,I>> spans) {
        if(spans.empty())return I(0);
        std::sort(spans.begin(),spans.end());I total=0,left=spans.front().first,right=spans.front().second;
        for(std::size_t i=1;i<spans.size();++i) {
            if(spans[i].first>right) {total+=right-left;left=spans[i].first;right=spans[i].second;}
            else right=std::max(right,spans[i].second);
        }
        return total+right-left;
    };
    const auto coverage=[&](const std::string& status,I known,const std::string& reference) {
        known=std::max<I>(0,std::min(known,requested));
        const bool complete=status=="complete"&&known==requested;
        const std::string resolved_status=complete?"complete":status=="unavailable"?"unavailable":"partial";
        Array refs;if(resolved_status.compare("unavailable")!=0&&!reference.empty())
            refs.emplace_back("fact_family:"+reference);
        return Value(Object{{"status",resolved_status},
            {"requested_ns",requested},{"known_ns",known},{"unknown_ns",requested-known},
            {"complete",complete},{"evidence_refs",std::move(refs)}});
    };
    const auto family_status=[&](const char* name) {
        return value_text(member(member(member(member(store.metadata,"fact_family_coverage"),
            "families"),name),"status"));
    };
    // Global parser warnings remain authoritative for root analysis. Resource
    // measurements can independently prove an unaffected fact family when ALL
    // warnings are accounted for. Older truncated diagnostics stay conservative.
    std::map<std::string,I> quality_reasons;
    if(const auto* counts=std::get_if<Object>(&member(store.metadata,"quality_reason_counts").data)) {
        for(const auto& item:*counts)quality_reasons[item.first]=item.second.integer(-1);
    } else for(const auto& row:rows(member(store.metadata,"quality")))
        ++quality_reasons[value_text(member(row,"reason"))];
    const auto resource_quality_complete=[&](const std::string& name) {
        std::uint64_t accounted=0;
        for(const auto& item:quality_reasons) {
            if(item.second<=0||std::uint64_t(item.second)>store.quality_count-accounted)return false;
            accounted+=std::uint64_t(item.second);
            const auto& reason=item.first;
            std::string affected;
            if(reason=="unmatched_marker_end"||reason=="unclosed_markers_at_eof"||
               reason=="marker_nesting_budget_reset"||reason=="async_marker_end_without_unique_begin"||
               reason=="invalid instant marker")affected="markers";
            else if(reason=="CPU_switch_discontinuity"||reason=="thread_running_on_multiple_CPUs"||
                    reason=="thread_clock_regression"||reason=="missing_wakeup_before_switch_in")affected="scheduler";
            else if(reason.rfind("cpu_idle_",0)==0||reason=="unclosed_cpu_idle_endpoints_at_eof")affected="cpu_idle";
            else if(reason=="unclosed_interrupt_endpoints_at_eof"||
                    reason=="irq_handler_exit_without_matching_entry"||reason=="softirq_exit_without_matching_entry"||
                    reason=="ipi_exit_without_matching_entry")affected="interrupts";
            else if(reason=="sched_blocked_reason_missing_pid")affected="blocked_reasons";
            else if(reason=="binder_transaction_missing_identity")affected="binder";
            else return false; // Unclassified/skipped events may damage any family.
            if(affected==name||(affected=="scheduler"&&name=="interrupts"))return false;
        }
        return accounted==store.quality_count;
    };
    const auto family_complete=[&](const char* name) {
        const auto& receipt=member(member(member(store.metadata,"fact_family_coverage"),"families"),name);
        if(!value_bool(member(receipt,"complete"))) {
            if(value_text(member(receipt,"reason"))!="source_parser_reported_quality_issues"||
               !resource_quality_complete(name))return false;
        }
        const auto& lower=member(receipt,"coverage_start_ns");
        const auto& upper=member(receipt,"coverage_end_ns");
        if(!lower.null()||!upper.null()) {
            const auto* begin=std::get_if<I>(&lower.data);const auto* end=std::get_if<I>(&upper.data);
            if(!begin||!end||*end<*begin)return false;
            for(const auto& scope:scopes)if(scope.first<*begin||scope.second>*end)return false;
        }
        return true;
    };
    const auto family_available=[&](const char* name) {
        const auto status=family_status(name);
        return status=="available"||status=="available_empty"||status=="partial";
    };
    Object summary{{"median_cpu_frequency",Value()},{"median_cpu_max_limit",Value()},
        {"competing_running_ns",Value()},{"interrupt_ns",Value()},{"cpu_idle_ns",Value()},
        {"io_duration_ns",Value()},{"blocked_callers",Value()},{"binder_pair_count",Value()}};
    Object coverage_rows;

    const auto median_for=[&](const char* family_name,bool maximum) {
        std::vector<double> values;std::vector<I> weights;std::vector<std::pair<I,I>> covered;
        const auto found=store.point_families().find(family_name);
        if(found!=store.point_families().end())for(const auto& cpu:found->second) {
            check_cancelled(cancelled);const auto& points=cpu.second;
            for(const auto& scope:scopes) {
                auto point=std::upper_bound(points.begin(),points.end(),scope.first,
                    [](I stamp,const auto& row){return stamp<row.stamp;});
                if(point!=points.begin())--point;
                for(;point!=points.end()&&point->stamp<scope.second;++point) {
                    poll_cancelled(cancelled,values.size());const auto next=point+1;
                    const I left=std::max(scope.first,point->stamp);
                    const I right=std::min(scope.second,next!=points.end()?next->stamp:scope.second);
                    const I value=maximum?point->b():point->a();
                    if(left<right&&value>0) {
                        values.push_back(double(value));weights.push_back(right-left);covered.emplace_back(left,right);
                    }
                }
            }
        }
        if(values.empty())return std::tuple<Value,I,std::string>{Value(),I(0),"unavailable"};
        std::vector<std::size_t> order(values.size());std::iota(order.begin(),order.end(),std::size_t(0));
        std::stable_sort(order.begin(),order.end(),[&](std::size_t a,std::size_t b){
            return values[a]<values[b]||(values[a]==values[b]&&a<b);
        });
        I weight=0;for(const auto item:weights) {
            if(item>kMaxExact-weight)throw std::overflow_error("frequency summary weight overflow");weight+=item;
        }
        I cumulative=0;double median=values[order.back()];const I target=(weight+1)/2;
        for(const auto index:order) {cumulative+=weights[index];if(cumulative>=target){median=values[index];break;}}
        const I known=union_duration(std::move(covered));
        const auto status=known==requested?"complete":"partial";
        return std::tuple<Value,I,std::string>{Value(median),known,status};
    };
    const auto [frequency,frequency_known,frequency_status]=median_for("cpu_frequencies",false);
    const auto [limit,limit_known,limit_status]=median_for("cpu_frequency_limits",true);
    summary["median_cpu_frequency"]=frequency;summary["median_cpu_max_limit"]=limit;
    coverage_rows["median_cpu_frequency"]=coverage(family_complete("cpu_frequency")&&frequency_status=="complete"?
        "complete":family_available("cpu_frequency")&&frequency_status!="unavailable"?"partial":"unavailable",
        family_complete("cpu_frequency")?frequency_known:0,"cpu_frequencies");
    coverage_rows["median_cpu_max_limit"]=coverage(family_complete("cpu_frequency_limits")&&limit_status=="complete"?
        "complete":family_available("cpu_frequency_limits")&&limit_status!="unavailable"?"partial":"unavailable",
        family_complete("cpu_frequency_limits")?limit_known:0,"cpu_frequency_limits");

    std::map<std::string,I> competitors;
    for(const auto& item:store.state_threads()) {
        poll_cancelled(cancelled,std::size_t(std::max<I>(0,item.first)));
        if(item.first==tid)continue;
        const auto* thread_name=store.thread_name(item.first);
        const auto key=thread_name&&!thread_name->empty()?*thread_name:"tid:"+std::to_string(item.first);
        // Query generation validates ordered, non-overlapping scheduler axes.
        // Seek into those existing axes rather than rescanning every thread's
        // complete Trace for each selected frame.
        for(const auto& span:scopes) {
            auto state=std::upper_bound(item.second.begin(),item.second.end(),span.first,
                [](I stamp,const auto& row){return stamp<row.end();});
            for(;state!=item.second.end()&&state->start()<span.second;++state) {
                poll_cancelled(cancelled,std::size_t(state-item.second.begin()));
                if(state->kind!=1)continue;
                const I left=std::max(state->start(),span.first),right=std::min(state->end(),span.second);
                if(left<right) {
                    if(right-left>kMaxExact-competitors[key])throw std::overflow_error("competing Running summary overflow");
                    competitors[key]+=right-left;
                }
            }
        }
    }
    const bool scheduler_complete=family_complete("scheduler");
    Object competitor_summary;for(const auto& item:competitors)competitor_summary[item.first]=item.second;
    summary["competing_running_ns"]=std::move(competitor_summary);
    coverage_rows["competing_running_ns"]=coverage(scheduler_complete?"complete":
        family_available("scheduler")?"partial":"unavailable",scheduler_complete?requested:0,"scheduler");

    std::map<std::string,I> interrupts;
    const auto& running_states=store.state_rows(tid);
    const auto& interrupt_rows=store.event_rows("interrupt_intervals");
    for(const auto position:selected(ResourceMeasurementIndex::interrupts,interrupt_rows.size())) {
        poll_cancelled(cancelled,resource_visits++);const auto event=interrupt_rows[position];
        const I start=event.at("start_ns").integer(-1),end=event.at("end_ns").integer(-1),cpu=event.at("cpu").integer(-1);
        if(start<0||end<=start)continue;
        const auto active=std::upper_bound(running_states.begin(),running_states.end(),start,
            [](I stamp,const auto& row){return stamp<row.end();});
        for(auto state=active;state!=running_states.end()&&state->start()<end;++state) {
            poll_cancelled(cancelled,std::size_t(state-running_states.begin()));if(state->kind!=1||state->cpu()!=cpu)continue;
            for(const auto& span:scopes) {
                const I left=std::max({start,state->start(),span.first}),right=std::min({end,state->end(),span.second});
                if(left>=right)continue;
                const auto vector=event.at("vector");const auto family_name=value_text(event.at("family"));
                const auto key=family_name+":"+(vector.text().empty()?std::to_string(vector.integer()):vector.text());
                if(right-left>kMaxExact-interrupts[key])throw std::overflow_error("interrupt summary overflow");
                interrupts[key]+=right-left;
            }
        }
    }
    const bool interrupt_available=family_available("interrupts")||!interrupt_rows.empty();
    if(interrupt_available) {
        Object interrupt_summary;for(const auto& item:interrupts)interrupt_summary[item.first]=item.second;
        summary["interrupt_ns"]=std::move(interrupt_summary);
    }
    coverage_rows["interrupt_ns"]=coverage(family_complete("interrupts")?"complete":
        interrupt_available?"partial":"unavailable",family_complete("interrupts")?requested:0,
        "interrupt_intervals");

    std::map<std::string,I> idle;
    const auto& idle_rows=store.event_rows("cpu_idle_intervals");
    for(const auto position:selected(ResourceMeasurementIndex::idle,idle_rows.size())) {
        poll_cancelled(cancelled,resource_visits++);const auto event=idle_rows[position];
        const I start=event.at("start_ns").integer(-1),end=event.at("end_ns").integer(-1),cpu=event.at("cpu").integer(-1);
        if(start<0||end<=start)continue;
        const auto key="cpu:"+std::to_string(cpu);
        for(const auto& span:intersect_scopes(start,end)) {
            if(span.second-span.first>kMaxExact-idle[key])throw std::overflow_error("CPU idle summary overflow");
            idle[key]+=span.second-span.first;
        }
    }
    const bool idle_available=family_available("cpu_idle")||!idle_rows.empty();
    if(idle_available) {
        Object idle_summary;for(const auto& item:idle)idle_summary[item.first]=item.second;
        summary["cpu_idle_ns"]=std::move(idle_summary);
    }
    coverage_rows["cpu_idle_ns"]=coverage(family_complete("cpu_idle")?"complete":
        idle_available?"partial":"unavailable",family_complete("cpu_idle")?requested:0,
        "cpu_idle_intervals");

    I io_duration=0;
    const auto io_rows=store.event_rows("io_intervals");
    const bool io_available=family_available("io_intervals")||family_available("file_io")||
        family_available("bio_latency")||!io_rows.empty()||!store.file_io_rows().empty()||!store.bio_latency_rows().empty();
    const bool io_interval_complete=family_complete("io_intervals");
    const bool file_io_complete=family_complete("file_io");
    const bool bio_complete=family_complete("bio_latency");
    const char* io_reference=io_interval_complete||(!file_io_complete&&!bio_complete)?"io_intervals":
        file_io_complete?"file_io":"bio_latency";
    if(io_interval_complete||(!file_io_complete&&!bio_complete)) {
        for(const auto position:selected(ResourceMeasurementIndex::io,io_rows.size())) {
            poll_cancelled(cancelled,resource_visits++);const auto event=io_rows[position];
            if(value_int(event.at("issuer_tid"),-1)!=tid)continue;
            const I start=value_int(event.at("start_ns"),-1),end=value_int(event.at("end_ns"),-1);
            if(start<0||end<=start)continue;
            for(const auto& span:intersect_scopes(start,end)) {
                if(span.second-span.first>kMaxExact-io_duration)throw std::overflow_error("IO resource summary overflow");
                io_duration+=span.second-span.first;
            }
        }
    } else if(file_io_complete) {
        for(const auto position:selected(ResourceMeasurementIndex::file_io,store.file_io_rows().size())) {
            poll_cancelled(cancelled,resource_visits++);const auto& event=store.file_io_rows()[position];
            if(event.tid==tid)for(const auto& span:intersect_scopes(event.start,event.end)) {
                if(span.second-span.first>kMaxExact-io_duration)throw std::overflow_error("file IO resource summary overflow");
                io_duration+=span.second-span.first;
            }
        }
    } else if(bio_complete) {
        for(const auto position:selected(ResourceMeasurementIndex::bio,store.bio_latency_rows().size())) {
            poll_cancelled(cancelled,resource_visits++);const auto& event=store.bio_latency_rows()[position];
            if(event.tid==tid)for(const auto& span:intersect_scopes(event.start,event.end)) {
                if(span.second-span.first>kMaxExact-io_duration)throw std::overflow_error("BIO latency summary overflow");
                io_duration+=span.second-span.first;
            }
        }
    }
    if(io_available)summary["io_duration_ns"]=io_duration;
    const bool io_complete=io_interval_complete||file_io_complete||bio_complete;
    coverage_rows["io_duration_ns"]=coverage(io_complete?"complete":io_available?"partial":"unavailable",
        io_complete?requested:0,io_reference);

    std::map<std::string,I> blocked;
    const auto blocked_rows=store.blocked_rows(tid);
    for(const auto row:blocked_rows) {
        poll_cancelled(cancelled,resource_visits++);
        const auto stamp=value_int(row.at("timestamp_ns"),-1);
        I start=value_int(row.at("wait_start_ns"),stamp),end=value_int(row.at("wait_end_ns"),stamp+1);
        if(start<0||end<=start)continue;
        const auto spans=intersect_scopes(start,end);if(spans.empty())continue;
        const auto caller=value_text(row.at("caller"));if(!caller.empty())++blocked[caller];
    }
    const bool blocked_available=family_available("blocked_reasons")||!blocked_rows.empty()||!blocked.empty();
    if(blocked_available) {
        Object blocked_summary;for(const auto& item:blocked)blocked_summary[item.first]=item.second;
        summary["blocked_callers"]=std::move(blocked_summary);
    }
    coverage_rows["blocked_callers"]=coverage(family_complete("blocked_reasons")?"complete":
        blocked_available?"partial":"unavailable",family_complete("blocked_reasons")?requested:0,
        "blocked_reasons");

    I binder_pairs=0;
    const auto& binder=member(store.metadata,"binder_pairs");const auto binder_rows=store.event_rows("binder_pairs");
    for(const auto position:selected(ResourceMeasurementIndex::binder,binder_rows.size())) {
        poll_cancelled(cancelled,resource_visits++);const auto& row=binder_rows[position];
        if(value_int(row.at("sender_tid"),-1)!=tid&&value_int(row.at("receiver_tid"),-1)!=tid)continue;
        const I start=value_int(row.at("start_ns"),-1),end=value_int(row.at("end_ns"),-1);
        if(start<0||end<=start)continue;const auto spans=intersect_scopes(start,end);if(spans.empty())continue;
        ++binder_pairs;
    }
    const auto binder_status=value_text(member(binder,"status"));
    const bool binder_available=family_available("binder")||binder_status=="observed"||binder_status=="partial";
    const bool binder_complete=family_complete("binder")&&binder_status!="partial";
    if(binder_available||binder_complete)summary["binder_pair_count"]=binder_pairs;
    coverage_rows["binder_pair_count"]=coverage(binder_complete?"complete":
        binder_available?"partial":"unavailable",binder_complete?requested:0,"binder_pairs");

    check_cancelled(cancelled);
    return Object{{"schema","native-resource-measurements/1"},
        {"summary",std::move(summary)},{"coverage",std::move(coverage_rows)}};
}

IoSourceIndex::IoSourceIndex(const facts::Store& store,const std::uint32_t* cancelled) {
    std::size_t poll_index=0;
    for(const auto& event:store.event_rows("filemap_events")) {
        poll_cancelled(cancelled,poll_index++);
        const auto start=event.at("timestamp_ns").integer(-1),tid=event.at("issuer_tid").integer(-1);
        if(start<0||start>=kMaxExact||tid<0)
            throw std::invalid_argument("invalid filemap event identity in IO query index");
        auto& thread=by_thread_[tid];
        if(!thread.rows.empty()&&thread.rows.back().timestamp>start)thread.ordered=false;
        thread.rows.push_back({start,event});
    }
    for(auto& [tid,index]:by_thread_) {
        (void)tid;
        if(!index.ordered) {
            check_cancelled(cancelled);
            std::stable_sort(index.rows.begin(),index.rows.end(),[](const auto& a,const auto& b){
                return a.timestamp<b.timestamp;
            });
        }
    }
    check_cancelled(cancelled);
}

std::vector<const IoSourceIndex::EventRef*> IoSourceIndex::query(I tid,I start,I end,
        const std::vector<std::pair<I,I>>& scopes,const std::uint32_t* cancelled) const {    check_cancelled(cancelled);
    if(tid<0||start<0||end<=start||end>kMaxExact)
        throw std::invalid_argument("invalid IO query scope");
    I previous=-1;std::size_t poll_index=0;
    for(const auto& [left,right]:scopes) {
        poll_cancelled(cancelled,poll_index++);
        if(left<start||right<=left||right>end||right>kMaxExact||left<previous)
            throw std::invalid_argument("IO query ranges must be ordered, disjoint and within the scope");
        previous=right;
    }
    const auto found=by_thread_.find(tid);
    if(found==by_thread_.end())return {};
    const auto& indexed=found->second;
    const auto& events=indexed.rows;
    std::vector<const EventRef*> result;
    const auto scan=[&](I left,I right) {
        if(left>=right)return;
        const auto first=std::lower_bound(events.begin(),events.end(),left,
            [](const EventRef& event,I stamp){return event.timestamp<stamp;});
        const auto last=std::lower_bound(first,events.end(),right,
            [](const EventRef& event,I stamp){return event.timestamp<stamp;});
        for(auto event=first;event!=last;++event) {
            poll_cancelled(cancelled,poll_index++);
            result.push_back(&*event);
        }
    };
    if(scopes.empty())scan(start,end);
    else for(const auto& [left,right]:scopes){poll_cancelled(cancelled,poll_index++);scan(left,right);}
    // The requested scopes are ordered and disjoint, and every filemap row is
    // a point event, so each sorted source row can be selected at most once.
    check_cancelled(cancelled);
    return result;
}

Value io_access_fact_projection(const IoAccessFact& fact) {
    Object out{{"kind",fact.kind},{"start_ns",fact.start_ns},{"completion_observed",fact.completion_observed}};
    if(fact.end_ns>=0)out["end_ns"]=fact.end_ns;
    if(fact.issuer_tid>=0)out["issuer_tid"]=fact.issuer_tid;
    if(fact.complete_tid>=0)out["complete_tid"]=fact.complete_tid;
    if(fact.source_line>=0)out["source_line"]=fact.source_line;
    if(!fact.device.empty()) {out["dev"]=fact.device;out["device_role"]="block_device";}
    if(fact.sector>=0)out["sector"]=fact.sector;
    if(fact.nr_sector>=0)out["nr_sector"]=fact.nr_sector;
    if(fact.offset_bytes>=0)out["offset_bytes"]=fact.offset_bytes;
    if(fact.length_bytes>=0)out["length_bytes"]=fact.length_bytes;
    if(fact.request_bytes>=0)out["request_bytes"]=fact.request_bytes;
    if(fact.error_observed)out["error"]=fact.error;
    if(!fact.rwbs.empty())out["rwbs"]=fact.rwbs;
    if(fact.direction>=0)out["direction"]=fact.direction;
    if(!fact.file_path.empty())out["file_path"]=fact.file_path;
    if(fact.path_id>=0)out["path_id"]=fact.path_id;
    if(fact.process_id>=0)out["process_id"]=fact.process_id;
    if(fact.fd>=0)out["fd"]=fact.fd;
    if(fact.operation>=0)out["operation"]=fact.operation;
    if(fact.kind!=io_access_block_request)out["operation_succeeded"]=fact.operation_succeeded;
    out["result_observed"]=fact.result_observed;
    out["descriptor_generation_known"]=fact.descriptor_generation_known;
    if(fact.open_publication_row>=0)out["open_publication_row"]=fact.open_publication_row;
    return out;
}

namespace {
Value member(const facts::MetadataRow& row,const char* key){return row.at(key);}
IoAccessFact block_request_fact(const facts::MetadataRow& row) {
    IoAccessFact fact;
    fact.kind=io_access_block_request;
    fact.start_ns=value_int(member(row,"start_ns"),-1);
    fact.issuer_tid=value_int(member(row,"issuer_tid"),-1);
    fact.source_line=value_int(member(row,"source_line"),-1);
    if(fact.start_ns<0||fact.issuer_tid<0||fact.source_line<0)
        throw std::invalid_argument("invalid block request issue identity");
    fact.device=value_text(member(row,"dev"));
    fact.sector=value_int(member(row,"sector"),-1);
    fact.nr_sector=value_int(member(row,"nr_sector"),-1);
    fact.offset_bytes=value_int(member(row,"offset_bytes"),-1);
    fact.length_bytes=value_int(member(row,"length_bytes"),-1);
    fact.request_bytes=value_int(member(row,"bytes"),-1);
    fact.rwbs=value_text(member(row,"rwbs"));
    fact.direction=int(value_int(member(row,"direction"),-1));
    const auto status=value_text(member(row,"status"));
    const auto& error=member(row,"error");
    if(!error.null()){fact.error=value_int(error,0);fact.error_observed=true;}
    if(status=="complete") {
        fact.end_ns=value_int(member(row,"end_ns"),-1);
        fact.complete_tid=value_int(member(row,"complete_tid"),-1);
        if(fact.end_ns<fact.start_ns||fact.complete_tid<0)
            throw std::invalid_argument("invalid block request completion identity");
        fact.completion_observed=true;
    }else {
        // An issue whose completion was never decoded, or a completion without
        // a decoded issue: one endpoint only, so the request interval stays
        // unknown instead of being synthesized from the trace end.
        const auto completed_by=value_int(member(row,"complete_tid"),-1);
        if(completed_by>=0)fact.complete_tid=completed_by;
    }
    return fact;
}
bool intersects(const IoAccessFact& fact,I left,I right) {
    if(fact.start_ns>=right)return false;
    if(fact.completion_observed)return fact.end_ns>left||(fact.end_ns==fact.start_ns&&fact.start_ns>=left);
    return fact.start_ns>=left;
}
std::vector<std::pair<I,I>> checked_scopes(I start,I end,const std::vector<std::pair<I,I>>& scopes) {
    if(start<0||end<=start||end>kMaxExact)throw std::invalid_argument("invalid IO access query scope");
    I previous=-1;
    for(const auto& [left,right]:scopes) {
        if(left<start||right<=left||right>end||right>kMaxExact||left<previous)
            throw std::invalid_argument("IO access ranges must be ordered, disjoint and within the scope");
        previous=right;
    }
    return scopes;
}
}
IoAccessIndex::IoAccessIndex(const facts::Store& store,const std::uint32_t* cancelled) {
    std::size_t poll_index=0;
    const auto requests=store.event_rows("block_requests");
    const auto& file_operations=store.file_io_rows();
    const auto& bio_samples=store.bio_latency_rows();
    facts_.reserve(requests.size()+file_operations.size()+bio_samples.size());
    for(const auto& row:requests) {
        poll_cancelled(cancelled,poll_index++);
        if(row.value&&!std::get_if<Object>(&row.value->data))
            throw std::invalid_argument("block request fact is not an object");
        facts_.push_back(block_request_fact(row));
    }
    for(const auto& row:file_operations) {
        poll_cancelled(cancelled,poll_index++);
        IoAccessFact fact;
        fact.kind=io_access_file_operation;
        fact.start_ns=row.start;fact.end_ns=row.end;fact.issuer_tid=row.tid;
        fact.process_id=row.process_id;fact.fd=row.fd;fact.operation=row.operation;
        fact.source_line=row.line;fact.operation_succeeded=row.succeeded;
        fact.path_id=row.path_id;
        if(const auto* path=store.resource_path(row.path_id))fact.file_path=*path;
        // The open event that published this descriptor path is the observed
        // open description generation. A direct path row publishes itself.
        if(row.path_resolution==0)fact.open_publication_row=row.line;
        else if(row.path_resolution==1)fact.open_publication_row=row.path_source_line;
        fact.descriptor_generation_known=fact.open_publication_row>=0;
        // These samples carry no request offset, no requested byte count and
        // no byte result; they must never be projected as an exact pread.
        fact.result_observed=false;
        facts_.push_back(std::move(fact));
    }
    for(const auto& row:bio_samples) {
        poll_cancelled(cancelled,poll_index++);
        IoAccessFact fact;
        fact.kind=io_access_bio_sample;
        fact.start_ns=row.start;fact.end_ns=row.end;fact.issuer_tid=row.tid;
        fact.source_line=row.line;fact.path_id=row.path_id;
        if(const auto* path=store.resource_path(row.path_id))fact.file_path=*path;
        fact.operation_succeeded=row.path_resolution!=2;
        fact.result_observed=false;
        facts_.push_back(std::move(fact));
    }
    check_cancelled(cancelled);
    for(std::size_t i=0;i<facts_.size();++i) {
        const auto& fact=facts_[i];
        if(fact.kind==io_access_block_request) {
            by_issuer_[fact.issuer_tid].push_back(i);
            if(fact.completion_observed&&fact.complete_tid!=fact.issuer_tid)
                by_completer_[fact.complete_tid].push_back(i);
        }else file_by_thread_[fact.issuer_tid].push_back(i);
    }
    const auto& block_facts=[&](std::size_t index){
        return facts_[index].kind==io_access_block_request;};
    for(std::size_t i=0;i<facts_.size();++i)if(block_facts(i))by_issue_time_.push_back(i);
    std::stable_sort(by_issue_time_.begin(),by_issue_time_.end(),[&](std::size_t a,std::size_t b){
        const auto& x=facts_[a];const auto& y=facts_[b];
        return std::tie(x.start_ns,x.source_line,a)<std::tie(y.start_ns,y.source_line,b);
    });
    maximum_end_.reserve(by_issue_time_.size());I maximum=-1;
    for(const auto index:by_issue_time_) {
        poll_cancelled(cancelled,poll_index++);
        const auto& fact=facts_[index];
        maximum=std::max(maximum,fact.completion_observed?fact.end_ns:fact.start_ns);
        maximum_end_.push_back(maximum);
    }
    check_cancelled(cancelled);
}
std::vector<const IoAccessFact*> IoAccessIndex::requests(I tid,I start,I end,
        const std::vector<std::pair<I,I>>& scopes,std::size_t limit,const std::uint32_t* cancelled) const {
    const auto exact=checked_scopes(start,end,scopes);
    std::vector<std::size_t> candidates;
    if(const auto found=by_issuer_.find(tid);found!=by_issuer_.end())
        candidates.insert(candidates.end(),found->second.begin(),found->second.end());
    if(const auto found=by_completer_.find(tid);found!=by_completer_.end())
        candidates.insert(candidates.end(),found->second.begin(),found->second.end());
    std::sort(candidates.begin(),candidates.end());
    candidates.erase(std::unique(candidates.begin(),candidates.end()),candidates.end());
    std::vector<const IoAccessFact*> selected;
    std::size_t poll_index=0;
    for(const auto index:candidates) {
        poll_cancelled(cancelled,poll_index++);
        const auto& fact=facts_[index];
        bool inside=false;
        if(exact.empty())inside=intersects(fact,start,end);
        else for(const auto& [left,right]:exact)if(intersects(fact,left,right)){inside=true;break;}
        if(inside)selected.push_back(&fact);
    }
    std::stable_sort(selected.begin(),selected.end(),[](const IoAccessFact* a,const IoAccessFact* b){
        return std::tie(a->start_ns,a->end_ns,a->source_line)<std::tie(b->start_ns,b->end_ns,b->source_line);});
    if(selected.size()>limit) {selected.resize(limit);truncated_.requests=true;}
    check_cancelled(cancelled);
    return selected;
}
std::vector<const IoAccessFact*> IoAccessIndex::in_flight(I start,I end,std::size_t limit,
        const std::uint32_t* cancelled) const {
    if(start<0||end<=start||end>kMaxExact)throw std::invalid_argument("invalid in-flight IO query scope");
    // Prefix maxima let the search stop as soon as no earlier request can still
    // be in service; the Trace is never rescanned.
    auto lower=std::upper_bound(by_issue_time_.begin(),by_issue_time_.end(),end,
        [&](I stamp,std::size_t index){return stamp<facts_[index].start_ns;});
    std::vector<const IoAccessFact*> selected;
    std::size_t poll_index=0;
    while(lower!=by_issue_time_.begin()) {
        const auto position=std::size_t(lower-by_issue_time_.begin())-1;
        if(maximum_end_[position]<=start)break;
        const auto& fact=facts_[by_issue_time_[position]];
        poll_cancelled(cancelled,poll_index++);
        if(fact.completion_observed&&fact.end_ns>start&&fact.start_ns<end)selected.push_back(&fact);
        --lower;
    }
    std::stable_sort(selected.begin(),selected.end(),[](const IoAccessFact* a,const IoAccessFact* b){
        return std::tie(a->start_ns,a->end_ns,a->source_line)<std::tie(b->start_ns,b->end_ns,b->source_line);});
    if(selected.size()>limit) {selected.resize(limit);truncated_.in_flight=true;}
    check_cancelled(cancelled);
    return selected;
}
std::vector<const IoAccessFact*> IoAccessIndex::file_accesses(I tid,I start,I end,
        const std::vector<std::pair<I,I>>& scopes,std::size_t limit,const std::uint32_t* cancelled) const {
    const auto exact=checked_scopes(start,end,scopes);
    std::vector<const IoAccessFact*> selected;
    const auto found=file_by_thread_.find(tid);
    if(found==file_by_thread_.end())return selected;
    std::size_t poll_index=0;
    for(const auto index:found->second) {
        poll_cancelled(cancelled,poll_index++);
        const auto& fact=facts_[index];
        auto overlap=[&](I left,I right){return fact.start_ns<right&&fact.end_ns>left;};
        bool inside=false;
        if(exact.empty())inside=overlap(start,end);
        else for(const auto& [left,right]:exact)if(overlap(left,right)){inside=true;break;}
        if(inside)selected.push_back(&fact);
    }
    std::stable_sort(selected.begin(),selected.end(),[](const IoAccessFact* a,const IoAccessFact* b){
        return std::tie(a->start_ns,a->end_ns,a->source_line)<std::tie(b->start_ns,b->end_ns,b->source_line);});
    if(selected.size()>limit) {selected.resize(limit);truncated_.file_accesses=true;}
    check_cancelled(cancelled);
    return selected;
}

EvidencePacket::EvidencePacket(const facts::Store& store,I tid,I start,I end,
        const std::vector<I>& calls,const std::vector<std::string>& names,
        const std::vector<I>& call_states,I runnable_duration,const std::vector<std::pair<I,I>>& scopes,
        bool exact_scopes,const std::uint32_t* cancelled,const IoSourceIndex* io_index,I scheduler_priority_direction,I minimum_lock_wait_ns) {
    if(minimum_lock_wait_ns<0)throw std::invalid_argument("invalid minimum lock wait");
    evidence_thread_id=tid;
    this->cancelled=cancelled;
    if(store.metadata.at("source_ref_kind").text()=="sqlite_row_id"||
            store.metadata.at("source_format").text()=="openharmony_sys")
        evidence_reference_prefix="trace-event:";
    check_cancelled(cancelled);
    std::size_t poll_index=0;
    if(start<0||end<=start||end>kMaxExact)
        throw std::invalid_argument("invalid evidence scope interval");
    I previous_scope_end=-1;poll_index=0;
    for(const auto& [left,right]:scopes) {
        poll_cancelled(cancelled,poll_index++);
        if(left<start||right<=left||right>end||right>kMaxExact||left<previous_scope_end)
            throw std::invalid_argument("evidence ranges must be ordered, disjoint and within the scope");
        previous_scope_end=right;
    }
    if(calls.size()%9||call_states.size()!=calls.size()/9*6)
        throw std::invalid_argument("invalid selected evidence columns");
    const auto& original_states=store.state_rows(tid);
    std::vector<facts::State> selected_states;
    if(!scopes.empty())for(const auto& [left,right]:scopes){
        poll_cancelled(cancelled,poll_index++);
        auto row=std::upper_bound(original_states.begin(),original_states.end(),left,[](I t,const auto& state){return t<state.end();});
        for(;row!=original_states.end()&&row->start()<right;++row){
            poll_cancelled(cancelled,poll_index++);
            const auto a=std::max(left,row->start()),b=std::min(right,row->end());
            if(a<b)selected_states.emplace_back(a,b,row->line(),row->end_line(),row->cpu(),row->kind);
        }
    }
    const auto& states=scopes.empty()?original_states:selected_states;
    // Select by scheduler end: an event beginning before the window can still
    // carry its complete wait and attribution evidence into this observation.
    const auto first=std::upper_bound(states.begin(),states.end(),start,
        [](I stamp,const auto& row){return stamp<row.end();});
    poll_index=0;
    for(auto i=first;i!=states.end()&&i->start()<end;++i) {
        poll_cancelled(cancelled,poll_index++);
        const auto a=std::max(start,i->start()),b=std::min(end,i->end());
        if(a>=b)continue;
        if(i->kind==3)segments.insert(segments.end(),{a,b});
        if(i->kind==1)running.insert(running.end(),{a,b});
    }
    std::map<std::string,I> interrupt_totals;
    poll_index=0;
    for(const auto& event:store.event_rows("interrupt_intervals")) {
        poll_cancelled(cancelled,poll_index++);
        const auto left=event.at("start_ns").integer(),right=event.at("end_ns").integer();
        if(left>=end)break;if(right<=start)continue;
        I measured=0;std::size_t state_poll=0;
        for(auto s=first;s!=states.end()&&s->start()<std::min(right,end);++s) {
            poll_cancelled(cancelled,state_poll++);
            if(s->kind==1&&s->cpu()==event.at("cpu").integer(-1))
                measured+=std::max<I>(0,std::min({right,end,s->end()})-std::max({left,start,s->start()}));
        }
        if(!measured)continue;
        const auto& vector=event.at("vector");
        const auto key=event.at("family").text()+":"+(vector.text().empty()?std::to_string(vector.integer()):vector.text());
        if(measured>kMaxExact-interrupt_totals[key])
            throw std::overflow_error("interrupt evidence duration exceeds native integer range");
        interrupt_totals[key]+=measured;
    }
    std::vector<std::pair<std::string,I>> interrupt_order(interrupt_totals.begin(),interrupt_totals.end());
    std::stable_sort(interrupt_order.begin(),interrupt_order.end(),[](const auto& a,const auto& b){return a.second>b.second;});
    for(const auto& [name,amount]:interrupt_order){interrupt_names.push_back(name);interrupt_values.push_back(amount);}
    static const std::regex java_pattern(R"(\b(?:monitor|lock)\s+contention\b)",std::regex::icase);
    static const std::regex location(R"(([\w.$/-]+\.java):(\d+))");
    static const std::regex ipc_pattern(R"(BinderProxy[.#]transact|IPCThreadState::transact|IPCObjectProxy::SendRequest|BinderInvoker::SendRequest)");
    struct Classification {int gc,network;I supplementary;bool java,ipc;};
    std::vector<Classification> classifications;classifications.reserve(names.size());
    for(const auto& name:names) {
        poll_cancelled(cancelled,classifications.size());
        classifications.push_back({gc_kind(name),network_kind(name),supplementary_mask(name),
            std::regex_search(name,java_pattern),std::regex_search(name,ipc_pattern)});
    }
    const auto& source_functions=store.function_rows(tid);
    public_states.resize(calls.size()/9);
    for(std::size_t i=0;i<calls.size()/9;++i) {
        poll_cancelled(cancelled,i);
        const auto* call=calls.data()+i*9;
        if(call[6]<0||std::size_t(call[6])>=names.size())throw std::invalid_argument("invalid function label");
        // Scope-call eligibility is marker closure, independent of scheduler gaps.
        const auto& name=names[std::size_t(call[6])];const bool stack=call[7]!=0,complete=call[8]!=0;
        const auto& classification=classifications[std::size_t(call[6])];
        if(call[5]<0||std::size_t(call[5])>=source_functions.size())
            throw std::invalid_argument("invalid evidence source identity");
        const auto& original=source_functions[std::size_t(call[5])];
        if(perfsage_public_mechanisms_needs_states(name.c_str())) {
            auto& spans=public_states[i];
            auto s=std::upper_bound(states.begin(),states.end(),call[0],[](I stamp,const auto& row){return stamp<row.end();});
            std::size_t state_poll=0;
            for(;s!=states.end()&&s->start()<call[1];++s) {
                poll_cancelled(cancelled,state_poll++);
                const auto a=std::max(call[0],s->start()),b=std::min(call[1],s->end());
                if(a<b)spans.insert(spans.end(),{s->kind-1,a,b});
            }
        }
        const auto& public_spans=public_states[i];
        public_functions.push_back({call[0],call[1],tid,I(stack&&complete),name.c_str(),public_spans.data(),public_spans.size()/3});
        public_source_calls.push_back(call[5]);
        public_source_lines.push_back(original.line);
        diagnostics.insert(diagnostics.end(),{I(stack),I(complete)});
        if(stack&&!segments.empty()&&classification.java) {
            I wait_ns=0;
            for(std::size_t j=0;j<segments.size();j+=2)
                wait_ns+=std::max<I>(0,std::min(call[1],segments[j+1])-std::max(call[0],segments[j]));
            if(wait_ns>=minimum_lock_wait_ns) {
            std::string caller="Java";
            for(std::sregex_iterator p(name.begin(),name.end(),location),last;p!=last;++p)
                caller=(*p)[1].str()+":"+(*p)[2].str();
            java_callers.push_back(caller);java.insert(java.end(),{I(java_callers.size()-1),0,call[0],call[1]});
            java_source_calls.emplace_back(Object{{"source_call_id",call[5]},{"thread_id",tid},
                {"start_ns",call[0]},{"end_ns",call[1]},{"marker_complete",complete&&original.closed}});
            }
        }
        const auto kind=classification.gc;
        if(stack&&complete&&kind>=0) {
            const auto position=I(gc_functions.size()/6),label=code(gc_markers,name);
            gc_functions.insert(gc_functions.end(),{0,kind,label,call[0],call[1],call_states[i*6]});
            gc_source_calls.push_back(call[5]);
            gc_source_lines.push_back(original.line);
            std::size_t state_poll=0;
            for(auto s=first;s!=states.end()&&s->start()<call[1];++s) {
                poll_cancelled(cancelled,state_poll++);
                if(s->kind!=1&&s->kind!=3)continue;
                const auto a=std::max(call[0],s->start()),b=std::min(call[1],s->end());
                if(a<b)gc_states.insert(gc_states.end(),{position,s->kind==3?0:1,a,b});
            }
        }
        const auto mask=classification.supplementary;const bool ipc=stack&&classification.ipc;
        if(stack&&original.closed&&(mask||ipc)) {
            const auto position=I(supplementary_functions.size()/6);
            supplementary_functions.insert(supplementary_functions.end(),{I(i),call[0],call[1],mask,1,I(ipc)});
            supplementary_markers.push_back(name);
            supplementary_source_calls.push_back(call[5]);
            supplementary_source_lines.push_back(original.line);
            auto s=std::upper_bound(states.begin(),states.end(),call[0],[](I stamp,const auto& row){return stamp<row.end();});
            std::size_t state_poll=0;
            for(;s!=states.end()&&s->start()<call[1];++s) {
                poll_cancelled(cancelled,state_poll++);
                const auto a=std::max(call[0],s->start()),b=std::min(call[1],s->end());
                if(a<b)supplementary_states.insert(supplementary_states.end(),{position,s->kind-1,a,b});
            }
        }
        const auto nk=classification.network;
        const bool async_http=original.asynchronous&&name.find("HttpRequest_")==(name.rfind("H:",0)==0?2u:0u);
        if(nk<0&&!async_http)continue;
        const auto position=I(network_markers.size());network_markers.push_back(name);
        network_source_calls.push_back(call[5]);
        network_source_lines.push_back(original.line);
        const auto measured=nk==2?call_states[i*6]:call_states[i*6+2]+call_states[i*6+3]+call_states[i*6+4];
        network_functions.insert(network_functions.end(),{nk,I(async_http),I(!stack),I(!original.closed),1,I(complete),call[0],call[1],measured});
        if(nk>=0&&stack&&complete) {
            std::size_t state_poll=0;
            for(auto s=first;s!=states.end()&&s->start()<call[1];++s) {
                poll_cancelled(cancelled,state_poll++);
                if(nk==2?s->kind!=1:(s->kind!=3&&s->kind!=4&&s->kind!=5))continue;
                const auto a=std::max(call[0],s->start()),b=std::min(call[1],s->end());
                if(a<b)network_states.insert(network_states.end(),{position,a,b});
            }
        }
    }
    const auto java_ranks=lexical(java_callers);
    for(std::size_t i=0;i<java_ranks.size();++i)java[i*4+1]=java_ranks[i];
    static const std::regex caller_offset(R"(\+(?:0x)?[0-9a-fA-F]+(?:/(?:0x)?[0-9a-fA-F]+)*$)");
    poll_index=0;
    for(const auto event:store.blocked_rows(tid)) {
        poll_cancelled(cancelled,poll_index++);
        const auto& left=event.at("wait_start_ns");const auto& right=event.at("wait_end_ns");
        const auto stamp=event.at("timestamp_ns").integer();const bool endpoints=!left.null()&&!right.null();
        if(!(start<=stamp&&stamp<end)&&!(endpoints&&left.integer()<end&&start<right.integer()))continue;
        const auto resolved=event.at("resolved_wait_state").text();const I rejected=!resolved.empty()&&resolved!="d",io_wait=event.at("io_wait").integer(-1)==1;
        auto caller=event.at("caller").text();const auto a=caller.find_first_not_of(" \t\r\n"),b=caller.find_last_not_of(" \t\r\n");
        caller=a==std::string::npos?"":std::regex_replace(caller.substr(a,b-a+1),caller_offset,"");
        const auto label=rejected||io_wait||caller.empty()?-1:code(d_callers,caller);
        // Preserve the old provider's duration field; wait_duration is not a
        // substitute for a missing endpoint or a new attribution rule.
        if(exact_scopes){
            if(!endpoints)continue;
            for(const auto& span:scopes){poll_cancelled(cancelled,poll_index++);const auto overlap_start=std::max(span.first,left.integer()),overlap_end=std::min(span.second,right.integer());
                if(overlap_start<overlap_end)d_rows.insert(d_rows.end(),{label,overlap_start,overlap_end,0,1,rejected,io_wait});}
        }else d_rows.insert(d_rows.end(),{label,endpoints?left.integer():0,endpoints?right.integer():0,
            event.at("duration_ns").integer(),I(endpoints),rejected,io_wait});
    }
    d_ranks=lexical(d_callers);
    std::vector<std::pair<I,I>> io_bounds;poll_index=0;
    for(auto s=first;s!=states.end()&&s->start()<end;++s) {
        poll_cancelled(cancelled,poll_index++);
        if(s->kind==5)io_bounds.emplace_back(std::max(start,s->start()),std::min(end,s->end()));
    }
    struct IoRequestEvidence { I page_count=1; bool has_page_count=false; std::string file; };
    std::unique_ptr<IoSourceIndex> local_io_index;
    std::vector<const IoSourceIndex::EventRef*> indexed_events;
    if(!io_bounds.empty()) {
        if(!io_index) {
            local_io_index=std::make_unique<IoSourceIndex>(store,cancelled);
            io_index=local_io_index.get();
        }
        indexed_events=io_index->query(tid,start,end,scopes,cancelled);
    }
    std::vector<IoRequestEvidence> file_events;file_events.reserve(indexed_events.size());
    poll_index=0;
    for(const auto* event:indexed_events) {
        poll_cancelled(cancelled,poll_index++);
        const auto& marker=event->metadata;
        IoRequestEvidence request;
        if(!marker.at("dev").null()) {
            const auto& device=marker.at("dev");
            const auto dev=std::get_if<std::string>(&device.data)?device.text():device.json();
            auto ino=marker.at("ino_text").text();
            if(ino.empty()&&!marker.at("ino").null()) {
                std::ostringstream stream;stream<<"0x"<<std::hex<<marker.at("ino").integer();ino=stream.str();
            }
            if(!ino.empty())request.file="dev "+dev+" ino "+ino;
        }
        const auto& page=marker.at("page_count");
        request.has_page_count=!page.null();request.page_count=std::max<I>(1,page.integer(1));
        file_events.push_back(std::move(request));
    }
    std::vector<std::string> file_labels;
    poll_index=0;
    for(const auto& event:file_events) {
        poll_cancelled(cancelled,poll_index++);
        file_labels.push_back(event.file);
        if(!event.file.empty())code(io_files,event.file);
    }
    std::sort(io_files.begin(),io_files.end());
    io_identity_kinds.resize(io_files.size(),"unavailable");
    for(std::size_t i=0;i<file_labels.size();++i) {
        poll_cancelled(cancelled,i);
        if(file_labels[i].empty())continue;
        const auto position=std::lower_bound(io_files.begin(),io_files.end(),file_labels[i])-io_files.begin();
        if(position>=0&&static_cast<std::size_t>(position)<io_identity_kinds.size())
            io_identity_kinds[std::size_t(position)]="device_inode";
    }
    std::size_t allocation_poll=0;
    for(std::size_t group=0;group<io_bounds.size();++group)for(std::size_t i=0;i<file_events.size();++i) {
        poll_cancelled(cancelled,allocation_poll++);
        const auto& name=file_labels[i];const auto& request=file_events[i];
        const auto label=name.empty()?-1:I(std::lower_bound(io_files.begin(),io_files.end(),name)-io_files.begin());
        io.insert(io.end(),{I(group),I(i),request.page_count,io_bounds[group].second-io_bounds[group].first,
            label,io_bounds[group].first,io_bounds[group].second,I(request.has_page_count)});
    }
    const auto& points=store.point_rows("priorities",tid);std::map<I,I> durations;
    {
        std::size_t state_poll=0;
        for(auto s=first;s!=states.end()&&s->start()<end;++s)if(s->kind==2) {
            poll_cancelled(cancelled,state_poll++);
            const auto a=std::max(start,s->start()),b=std::min(end,s->end());
            auto p=std::upper_bound(points.begin(),points.end(),a,[](I t,const auto& point){return t<point.stamp;});
            I left=a;bool known=p!=points.begin();I priority=known?(p-1)->a():0;
            std::size_t point_poll=0;
            for(;p!=points.end()&&p->stamp<b;++p) {
                poll_cancelled(cancelled,point_poll++);
                if(known&&p->stamp>left)durations[priority]+=p->stamp-left;
                left=p->stamp;priority=p->a();known=true;
            }
            if(known&&b>left)durations[priority]+=b-left;
        }
    }
    std::vector<std::pair<I,I>> ranked(durations.begin(),durations.end());
    std::sort(ranked.begin(),ranked.end(),[](auto a,auto b){return a.second!=b.second?a.second>b.second:a.first<b.first;});
    for(auto [priority,duration]:ranked)priorities.insert(priorities.end(),{double(duration),1,double(priority)});
    auxiliary.java=java.data();auxiliary.java_count=java.size()/4;
    auxiliary.segments=segments.data();auxiliary.segment_count=segments.size()/2;
    auxiliary.d_rows=d_rows.data();auxiliary.d_count=d_rows.size()/7;auxiliary.d_lexical=d_ranks.data();auxiliary.d_names=d_ranks.size();
    auxiliary.io=io.data();auxiliary.io_count=io.size()/8;auxiliary.runnable=runnable.data();
    auxiliary.blocker_states=blocker_states.data();auxiliary.priority_flags=priority_flags.data();
    const auto prior=std::upper_bound(points.begin(),points.end(),end,[](I t,const auto& point){return t<point.stamp;});
    if(prior!=points.begin()){priority_flags[0]=1;auxiliary.waiting_priority=double((prior-1)->a());}
    if(scheduler_priority_direction<0)
        scheduler_priority_direction=resolve_priority_semantics({},store.metadata.at("source_format").text(),{}).direction;
    if(scheduler_priority_direction>2)throw std::invalid_argument("invalid scheduler priority direction");
    priority_flags[3]=scheduler_priority_direction;
    auxiliary.target_priorities=priorities.data();auxiliary.target_priority_count=priorities.size()/3;
    auxiliary.low_minimum_ms=1;auxiliary.low_minimum_ratio=.5;auxiliary.runnable_duration=runnable_duration;
    auxiliary.diagnostic_functions=diagnostics.data();auxiliary.diagnostic_function_count=diagnostics.size()/2;
    mechanisms.abi_version=1;mechanisms.start=start;mechanisms.end=end;mechanisms.network_start=start;mechanisms.network_end=end;mechanisms.network_minimum=1000000;
    mechanisms.gc_functions=gc_functions.data();mechanisms.gc_count=gc_functions.size()/6;
    mechanisms.gc_states=gc_states.data();mechanisms.gc_state_count=gc_states.size()/4;
    mechanisms.running=running.data();mechanisms.running_count=running.size()/2;
    mechanisms.network_functions=network_functions.data();mechanisms.network_function_count=network_functions.size()/9;
    mechanisms.network_states=network_states.data();mechanisms.network_state_count=network_states.size()/3;
    supplementary.abi_version=2;supplementary.start=start;supplementary.end=end;supplementary.minimum=1000000;
    supplementary.functions=supplementary_functions.data();supplementary.function_count=supplementary_functions.size()/6;
    supplementary.states=supplementary_states.data();supplementary.state_count=supplementary_states.size()/4;
    supplementary.rules=supplementary_rules.data();supplementary.rule_count=supplementary_rules.size();
    check_cancelled(cancelled);
}

Value EvidencePacket::project(const PerfsageFrameOutput& output) const {
    check_cancelled(cancelled);
    Value result=Object{{"d_waits",Array{}},{"io_files",Array{}},{"gc",Array{}},{"network",Array{}},{"supplementary",Array{}},{"diagnostics",Array{}}};
    if(output.java_index>=0)result["java_lock"]=Object{{"caller",java_callers.at(std::size_t(output.java_index))},
        {"impact_ns",output.java_impact},{"impact_duration_ns",output.java_impact},
        {"intervals",intervals(output.auxiliary_columns[0],output.auxiliary_sizes[0],2)},
        {"source_call",java_source_calls.at(std::size_t(output.java_index))}};
    for(std::size_t i=0;i<output.auxiliary_sizes[1];i+=2) {
        poll_cancelled(cancelled,i);
        const auto* r=output.auxiliary_columns[1]+i;
        result["d_waits"].push(Object{{"caller",d_callers.at(std::size_t(r[0]))},
            {"impact_ns",r[1]},{"impact_duration_ns",r[1]}});
    }
    for(std::size_t i=0;i<output.auxiliary_sizes[3];i+=4) {
        poll_cancelled(cancelled,i);
        const auto* r=output.auxiliary_columns[3]+i;
        const auto index=std::size_t(r[0]);
        if(index>=io_files.size()||index>=io_identity_kinds.size())throw std::runtime_error("invalid IO file evidence index");
        const auto& kind=io_identity_kinds[index];
        const char* method=r[3]?"io_interval_weighted_by_folio_pages":"io_interval_equal_share_by_filemap_event";
        Array spans;
        for(std::size_t j=0;j<output.auxiliary_sizes[4];j+=3) {
            const auto* interval=output.auxiliary_columns[4]+j;
            if(interval[0]==r[0])spans.emplace_back(Object{{"start_ns",interval[1]},{"end_ns",interval[2]}});
        }
        result["io_files"].push(Object{{"file",io_files[index]},{"file_identity_kind",kind},
            {"count",r[1]},{"impact_ns",r[2]},{"impact_duration_ns",r[2]},
            {"average_event_impact_ns",r[1]>0?perfsage::microsecond_ns(r[2]/r[1]):0},{"estimated",true},
            {"page_weighted",bool(r[3])},{"estimation_method",method},{"intervals",std::move(spans)}});
    }
    for(std::size_t i=0;i<output.mechanism_sizes[0];i+=3) {
        poll_cancelled(cancelled,i);
        const auto* r=output.mechanism_columns[0]+i;
        if(r[0]!=0&&r[0]!=1)throw std::runtime_error("invalid GC mechanism interval kind");
        Array markers;
        for(std::size_t j=0;j<output.mechanism_sizes[1];j+=3) {
            poll_cancelled(cancelled,j);
            const auto* selected=output.mechanism_columns[1]+j;
            const bool related=r[0]==0?(selected[0]==0||selected[0]==2||selected[0]==3):selected[0]==1;
            if(!related)continue;
            if(selected[2]<0||std::size_t(selected[2])>=gc_source_calls.size()||
                    std::size_t(selected[2])>=gc_source_lines.size()||
                    std::size_t(selected[2])*6+4>=gc_functions.size())
                throw std::runtime_error("invalid GC mechanism source identity");
            const auto position=std::size_t(selected[2]);const auto* function=gc_functions.data()+position*6;
            if(function[2]<0||std::size_t(function[2])>=gc_markers.size())
                throw std::runtime_error("invalid GC mechanism marker label");
            if(function[3]<r[2]&&r[1]<function[4])
                markers.push_back(trace_marker(evidence_reference_prefix,evidence_thread_id,
                    gc_markers[std::size_t(function[2])],function[3],function[4],
                    gc_source_calls[position],gc_source_lines[position]));
        }
        result["gc"].push(Object{{"kind",r[0]==0?"gc_completion_wait":"gc_execution"},
            {"start_ns",r[1]},{"end_ns",r[2]},{"markers",std::move(markers)}});
    }
    static const char* network_names[]={"network_connect","network_dns","network_processing","network_response_wait","network_tls","network_transfer","network_wait"};
    for(std::size_t i=0;i<output.mechanism_sizes[5];i+=5) {
        poll_cancelled(cancelled,i);
        const auto* r=output.mechanism_columns[5]+i;
        if(r[0]<0||r[0]>=7)throw std::runtime_error("invalid network verdict");
        Array markers;
        const auto cause_index=I(i/5);
        for(std::size_t j=0;j<output.mechanism_sizes[7];j+=2) {
            poll_cancelled(cancelled,j);
            const auto* marker=output.mechanism_columns[7]+j;
            if(marker[0]!=cause_index)continue;
            if(marker[1]<0||std::size_t(marker[1])>=network_markers.size()||
                    std::size_t(marker[1])*9+8>=network_functions.size()||
                    std::size_t(marker[1])>=network_source_calls.size()||
                    std::size_t(marker[1])>=network_source_lines.size())
                throw std::runtime_error("invalid network mechanism marker identity");
            const auto position=std::size_t(marker[1]);const auto* function=network_functions.data()+position*9;
            markers.push_back(trace_marker(evidence_reference_prefix,evidence_thread_id,
                network_markers[position],function[6],function[7],
                network_source_calls[position],network_source_lines[position]));
        }
        result["network"].push(Object{{"mechanism",network_names[r[0]]},{"impact_ns",r[3]},
            {"supplementary",true},{"markers",std::move(markers)}});
    }
    for(std::size_t i=0;i<output.mechanism_sizes[4];++i)result["diagnostics"].push(Object{
        {"family","gc"},{"reason",output.mechanism_columns[4][i]<0?"gc_execution_scheduler_evidence_missing":"gc_wait_scheduler_evidence_missing"}});
    for(std::size_t i=0;i<output.mechanism_sizes[8];i+=3)result["diagnostics"].push(Object{
        {"family","network"},{"reason_code",output.mechanism_columns[8][i]},{"source_position",output.mechanism_columns[8][i+2]}});
    static const char* supplementary_names[]={"database_query","database_lock","storage_sync","database_commit","json_parse","data_serialize",
        "compression","crypto","data_sort","object_allocation","runtime_pause","memory_page_fault","memory_direct_reclaim"};
    for(std::size_t i=0;i<output.supplementary_sizes[0];i+=3) {
        poll_cancelled(cancelled,i);
        const auto* r=output.supplementary_columns[0]+i;
        if(r[0]<0||r[0]>=13)throw std::runtime_error("invalid supplementary verdict");
        Array markers;
        for(std::size_t j=0;j<output.supplementary_sizes[2];j+=2) {
            poll_cancelled(cancelled,j);
            const auto* marker=output.supplementary_columns[2]+j;
            if(marker[0]!=r[0])continue;
            for(std::size_t k=0;k<supplementary_functions.size();k+=6) {
                if(supplementary_functions[k]!=marker[1])continue;
                const auto marker_index=k/6;
                if(marker_index>=supplementary_markers.size()||marker_index>=supplementary_source_calls.size()||
                        marker_index>=supplementary_source_lines.size())
                    throw std::runtime_error("invalid supplementary mechanism marker identity");
                markers.push_back(trace_marker(evidence_reference_prefix,evidence_thread_id,
                    supplementary_markers[marker_index],supplementary_functions[k+1],supplementary_functions[k+2],
                    supplementary_source_calls[marker_index],supplementary_source_lines[marker_index]));
                break;
            }
        }
        result["supplementary"].push(Object{{"mechanism",supplementary_names[r[0]]},
            {"impact_ns",r[1]},{"calls",r[2]},{"supplementary",true},{"markers",std::move(markers)}});
    }
    return result;
}

Value EvidencePacket::public_explanations(I start,I end,I minimum,I tid,I frame,I main,I render) const {
    check_cancelled(cancelled);
    std::vector<I> packed(32+public_functions.size()*7);std::size_t written=0;
    const auto status=perfsage_public_mechanisms(public_functions.data(),public_functions.size(),start,end,minimum,
        frame,main,render,tid,packed.data(),packed.size(),&written);
    if(status)throw std::runtime_error("native public mechanism evidence rejected: "+std::to_string(status));
    if(!written||written>packed.size())throw std::runtime_error("invalid public mechanism result");
    // Presentation provenance remains in the versioned public registry. Codes
    // and measured impacts are native conclusions, not a request for Python
    // to perform another investigation or causal decision.
    static const char* names[]={"aosp_render_sync_wait","aosp_render_state_sync","oh_ui_layout_execution",
        "oh_ui_render_task_execution","oh_rs_command_execution","oh_hardware_commit_execution","oh_ffrt_executor_cpu",
        "jit_compile","art_app_image_update_cpu","jit_compile"};
    Array output;std::size_t position=1;
    for(I i=0;i<packed[0];++i) {
        if(position+3>written)throw std::runtime_error("truncated public mechanism result");
        const auto kind=packed[position],impact=packed[position+1],count=packed[position+2];position+=3;
        if(kind<0||std::size_t(kind)>=std::size(names)||count<0||std::size_t(count)>written-position)throw std::runtime_error("invalid public mechanism code");
        Array markers;for(I k=0;k<count;++k) {
            const auto index=packed[position++];if(index<0||std::size_t(index)>=public_functions.size())throw std::runtime_error("invalid public marker");
            if(std::size_t(index)>=public_source_calls.size()||std::size_t(index)>=public_source_lines.size())
                throw std::runtime_error("invalid public mechanism source-call identity");
            const auto& f=public_functions[std::size_t(index)];
            markers.push_back(trace_marker(evidence_reference_prefix,evidence_thread_id,
                f.name,f.start,f.end,public_source_calls[std::size_t(index)],
                public_source_lines[std::size_t(index)]));
        }
        output.emplace_back(Object{{"mechanism",names[kind]},{"impact_ns",impact},{"supplementary",true},
            {"evidence_kind",perfsage_public_mechanism_role(names[kind])==1?"stage_measurement":"mechanism_witness"},
            {"causal_status","not_established"},
            {"markers",std::move(markers)},{"baseline_digest",perfsage_public_mechanisms_baseline()}});
        if(kind==9)output.back()["source_key"]="oh-ark-jit";
    }
    if(position!=written)throw std::runtime_error("trailing public mechanism result");
    check_cancelled(cancelled);
    return output;
}
}
