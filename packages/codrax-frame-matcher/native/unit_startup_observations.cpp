#include "unit_startup_observations.h"
#include "unit_optional_evidence.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string_view>
#include <system_error>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;using facts::Function;using facts::Store;
constexpr std::size_t kBytes=64*1024,kStrings=16*1024,kFunctions=65536,kMarkers=4096;
constexpr std::size_t kMatches=8,kStages=4,kText=256;
const Value& get(const Value& v,const char* key) {
    static const Value empty;
    return std::holds_alternative<Object>(v.data)?v.at(key):empty;
}
const Array& rows(const Value& v) {
    static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;
}
I number(const Value& v,I fallback=-1) {const auto* p=std::get_if<I>(&v.data);return p?*p:fallback;}
std::string_view text(const Value& v) {const auto* p=std::get_if<std::string>(&v.data);return p?std::string_view(*p):std::string_view();}
bool flag(const Value& v) {const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
void check(const ControlView& c) {if(c.cancelled&&*c.cancelled)throw std::runtime_error("startup evidence cancelled");}
bool small(std::string_view s) {return !s.empty()&&s.size()<=kText;}
Value copied(std::string_view s) {return small(s)?Value(std::string(s)):Value();}

// Prepayment covers both retained result/receipt copies and the temporary
// constructor tree. Pointer-only local indexes are stack bounded and covered
// by the fixed header. Sixfold strings include JSON escaping/key storage.
struct Meter {
    EvidenceMemoryReservation used;
    std::size_t byte_limit=0,string_limit=0;bool limited=false;
    explicit Meter(const EvidenceMemoryReservation& prior,std::size_t bytes=kBytes,std::size_t strings=kStrings) {
        constexpr std::size_t common_bytes=8*1024*1024,common_strings=256*1024;
        if(prior.derived_bytes>common_bytes||prior.string_bytes>common_strings){limited=true;return;}
        byte_limit=std::min(bytes,common_bytes-prior.derived_bytes);
        string_limit=std::min(strings,common_strings-prior.string_bytes);
    }
    bool admit(std::size_t nodes,std::size_t strings) {
        constexpr auto node=3*(sizeof(Value)+96);
        if(nodes>(std::numeric_limits<std::size_t>::max)()/node||strings>(std::numeric_limits<std::size_t>::max)()/6){limited=true;return false;}
        const auto memory=nodes*node+6*strings,chars=6*strings;
        if(used.derived_bytes>byte_limit||used.string_bytes>string_limit||
           memory>byte_limit-used.derived_bytes||chars>string_limit-used.string_bytes){limited=true;return false;}
        used.derived_bytes+=memory;used.string_bytes+=chars;return true;
    }
};

// A trace's first observation is not a process birth. Only explicit creation
// authority and an unambiguous containing incarnation authorize attachment.
I lifetime(const Store& store,I tid,I start,I end,I start_line=-1,I end_line=-1,
        bool endpoint_is_point=false) {
    const auto& table=get(store.metadata,"thread_lifecycles");
    const auto* map=std::get_if<Object>(&table.data);if(!map)return -1;
    const auto found=map->find(std::to_string(tid));if(found==map->end())return -1;
    I match=-1;std::size_t examined=0;
    for(const auto& row:rows(found->second)) {
        if(++examined>32)return -1;
        const auto authority=text(get(row,"start_authority"));
        if(authority!="sched_process_fork"&&authority!="task_newtask")continue;
        const auto a=number(get(row,"start_ns")),b=number(get(row,"end_ns"),store.last);
        const auto instance=number(get(row,"incarnation"));
        if(a<0||b<a||instance<1||start<a||end>b)continue;
        // Spans may close at an incarnation's right endpoint; an outcome is
        // a point and never belongs to the exited incarnation at that endpoint.
        if(endpoint_is_point&&!get(row,"end_ns").null()&&end>=b)continue;
        const auto birth_line=number(get(row,"start_line")),exit_line=number(get(row,"end_line"));
        if(start==a&&start_line>=0&&birth_line>=0&&start_line<birth_line)continue;
        if(end==b&&end_line>=0&&exit_line>=0&&end_line>exit_line)continue;
        if(match>=0)return -1;match=instance;
    }
    return match;
}
bool premain_name(std::string_view name) {return name=="ZygoteInit"||name=="ActivityThreadMain";}
struct AsyncRef {const Function* fn=nullptr;I seq=-1;};
struct InstantRef {std::size_t index=0;I seq=-1;std::string_view outcome,package;};
bool sequence(std::string_view name,I& seq,std::string_view& tail) {
    constexpr std::string_view prefix="launchingActivity#";
    if(name.substr(0,prefix.size())!=prefix)return false;
    name.remove_prefix(prefix.size());const auto split=name.find(':');
    const auto raw=name.substr(0,split);if(raw.empty())return false;
    I result=-1;const auto parsed=std::from_chars(raw.data(),raw.data()+raw.size(),result);
    if(parsed.ec!=std::errc()||parsed.ptr!=raw.data()+raw.size()||result<0)return false;
    seq=result;tail=split==std::string_view::npos?std::string_view():name.substr(split+1);return true;
}
bool outcome(std::string_view tail,std::string_view& kind,std::string_view& package) {
    const auto split=tail.find(':');kind=tail.substr(0,split);
    package=split==std::string_view::npos?std::string_view():tail.substr(split+1);
    if(kind=="failed")return package.empty(); // Fixed source has no resolved package on failure.
    return small(package)&&(kind=="completed-cold"||kind=="completed-warm"||kind=="completed-hot"||
        kind=="completed-relaunch"||kind=="completed-same-process"||kind=="canceled");
}
struct SourceIndex {
    std::array<const Function*,kMatches> stages{};std::size_t stage_count=0;
    std::array<AsyncRef,kMatches> launches{};std::size_t launch_count=0;
    std::array<InstantRef,kMatches> outcomes{};std::size_t outcome_count=0;
    std::size_t examined_functions=0,examined_markers=0;bool complete=true;
};
SourceIndex index_source(const Store& store,I main_tid,const ControlView& c) {
    SourceIndex index;
    for(const auto& thread:store.function_threads()) {
        check(c);
        const auto* thread_pid=store.process_id(thread.first);
        const auto* process_name=thread_pid?store.thread_name(*thread_pid):nullptr;
        if(thread.first!=main_tid&&(!process_name||*process_name!="system_server"))continue;
        for(const auto& fn:thread.second) {
        if((index.examined_functions&255u)==0)check(c);
        if(index.examined_functions++>=kFunctions){index.complete=false;return index;}
        if(thread.first==main_tid&&premain_name(fn.name)&&fn.closed&&!fn.asynchronous) {
            if(index.stage_count==kMatches){index.complete=false;continue;}
            index.stages[index.stage_count++]=&fn;
        }
        I seq=-1;std::string_view tail;
        if(!fn.asynchronous||!fn.closed||fn.end<fn.start||fn.cookie!="0"||
           !sequence(fn.name,seq,tail)||!tail.empty())continue;
        const auto* pid=store.process_id(fn.tid);const auto* finish=store.process_id(fn.finish);
        const auto* name=pid?store.thread_name(*pid):nullptr;
        if(!pid||!finish||*pid!=*finish||fn.pid!=*pid||!name||*name!="system_server")continue;
        if(index.launch_count==kMatches){index.complete=false;continue;}
        index.launches[index.launch_count++]={&fn,seq};
        }
    }
    const auto& markers=rows(get(store.metadata,"instant_markers"));
    for(std::size_t i=0;i<markers.size();++i) {
        if((i&255u)==0)check(c);
        if(index.examined_markers++>=kMarkers){index.complete=false;break;}
        const auto& marker=markers[i];I seq=-1;std::string_view tail,kind,package;
        // instant_markers are the existing non-compact family; borrow scalars,
        // never expand a compact family or copy a marker payload.
        const auto& name_value=get(marker,"name");
        if(!sequence(text(name_value),seq,tail)||tail.empty()||!outcome(tail,kind,package))continue;
        // Keep only borrowed row indexes; parse the actual scalar again later.
        if(index.outcome_count==kMatches){index.complete=false;continue;}
        index.outcomes[index.outcome_count++]={i,seq,{},{}};
    }
    return index;
}
Value unknown(const char* reason) {return Object{{"status","unknown"},{"reason",reason}};}

Value pre_main(const Store& store,const SourceIndex& index,I pid,I tid,I start,I end) {
    if(tid!=pid)return unknown("main_process_identity_unavailable");
    const auto incarnation=lifetime(store,tid,start,end);
    if(incarnation<0)return unknown("process_incarnation_not_proven");
    Array refs;bool omitted=false;
    for(std::size_t i=0;i<index.stage_count;++i) {
        const auto* fn=index.stages[i];const auto* owner=store.process_id(fn->tid);
        if(!owner||*owner!=pid||fn->tid!=tid||
           lifetime(store,fn->tid,fn->start,fn->end,fn->line,fn->end_line)!=incarnation)continue;
        if(refs.size()==kStages){omitted=true;continue;}
        refs.emplace_back(Array{Value(fn->name),Value(fn->tid),Value(fn->line),Value(fn->end_line),
            Value(fn->start),Value(fn->end),Value(incarnation),Value(fn->start<start||fn->end>end?"outside_scope":"in_scope")});
    }
    const bool complete=index.complete&&!omitted;
    return Object{{"status",refs.empty()?"unknown":"observed"},{"reason",refs.empty()?"pre_main_not_observed":"same_process_incarnation_reference_only"},
        {"complete",complete},{"enumeration_reason",omitted?"pre_main_reference_capacity":
            index.complete?"complete":"source_evidence_index_capacity"},{"columns",Array{"name","tid","source_line","end_line","start_ns","end_ns","incarnation","scope_relation"}},
        {"entries",std::move(refs)},{"causal_claim",false}};
}

Value first_present(const Value& observation,const std::string_view platform) {
    if(platform=="harmony"||platform=="openharmony")return Object{{"status","not_applicable"},{"reason","no_verified_frametimeline_startup_platform"}};
    if(platform!="aosp")return unknown("startup_platform_unknown");
    const Value* selected=nullptr;std::size_t examined=0;
    for(const auto& frame:rows(get(get(observation,"presentation_validation"),"frames")))
        for(const auto& layer:rows(get(frame,"layers"))) {
            if(++examined>32)return Object{{"status","unknown"},{"reason","presentation_reference_capacity"},{"complete",false}};
            if(text(get(layer,"presentation_status"))!="presented"||!flag(get(layer,"presentation_claim")))continue;
            if(selected) {
                const auto& a=get(layer,"surface_frame");const auto& b=get(*selected,"surface_frame");
                const auto& da=get(layer,"display_frame");const auto& db=get(*selected,"display_frame");
                if(number(get(a,"id"))>=0&&number(get(a,"id"))==number(get(b,"id"))&&
                   number(get(a,"upid"))==number(get(b,"upid"))&&number(get(da,"id"))==number(get(db,"id"))&&
                   number(get(layer,"present_ns"))==number(get(*selected,"present_ns"))&&
                   text(get(layer,"layer_name"))==text(get(*selected,"layer_name")))continue;
                return unknown("multiple_owned_presented_layer_instances");
            }
            if(number(get(get(layer,"surface_frame"),"id"))<0||number(get(get(layer,"surface_frame"),"upid"))<0||
               number(get(get(layer,"display_frame"),"id"))<0||number(get(layer,"present_ns"))<0||number(get(layer,"surface_token"))<=0||
               number(get(layer,"display_token"))<=0||!small(text(get(layer,"layer_name")))||text(get(layer,"timestamp_source"))!="frame_timeline_display_actual_end")continue;
            selected=&layer;
        }
    if(!selected)return unknown("owned_presented_layer_not_observed");
    return Object{{"status","observed"},{"kind","owned_frametimeline_display_presentation"},
        {"timestamp_ns",get(*selected,"present_ns")},{"surface_token",get(*selected,"surface_token")},
        {"display_token",get(*selected,"display_token")},{"layer_name",copied(text(get(*selected,"layer_name")))},
        {"surface_frame_row_id",get(get(*selected,"surface_frame"),"id")},
        {"application_upid",get(get(*selected,"surface_frame"),"upid")},
        {"display_frame_row_id",get(get(*selected,"display_frame"),"id")},
        {"timestamp_source","frame_timeline_display_actual_end"},{"target_content_visible",Value()}};
}

struct LaunchMatch {const Function* fn=nullptr;I pid=-1,incarnation=-1;std::size_t marker=0;};
Value launch_measurement(const Store& store,const SourceIndex& index,const Value& row,const Array& startup_rows) {
    const auto platform=text(get(row,"startup_platform"));
    if(platform=="harmony"||platform=="openharmony")return Object{{"status","not_applicable"},{"reason","no_verified_ams_producer"}};
    if(platform!="aosp")return unknown("startup_platform_unknown");
    if(!index.complete)return unknown("source_evidence_index_incomplete");
    const auto& observation=get(row,"observation");const auto activation=number(get(observation,"activation_ns"));
    const auto package=text(get(row,"application_name"));
    if(activation<0||!small(package))return unknown("startup_package_or_activation_unavailable");
    const auto& markers=rows(get(store.metadata,"instant_markers"));LaunchMatch selected;std::size_t matches=0;
    for(std::size_t i=0;i<index.outcome_count;++i) {
        const auto record=index.outcomes[i];const auto& marker=markers[record.index];
        const auto& name=get(marker,"name");I seq=-1;std::string_view tail,kind,app;
        if(!sequence(text(name),seq,tail)||!outcome(tail,kind,app)||app!=package)continue;
        const auto emitter=number(marker.at("emitter_tid")),stamp=number(marker.at("timestamp_ns"));
        const auto* pid=store.process_id(emitter);const auto* process=pid?store.thread_name(*pid):nullptr;
        if(!pid||!process||*process!="system_server"||number(marker.at("process_id"))!=*pid)continue;
        std::size_t async_count=0;const Function* launch=nullptr;I incarnation=-1;
        for(std::size_t j=0;j<index.launch_count;++j) {
            const auto candidate=index.launches[j];const auto* candidate_pid=store.process_id(candidate.fn->tid);
            if(candidate.seq!=seq||!candidate_pid||*candidate_pid!=*pid||
               candidate.fn->start>activation||activation>=candidate.fn->end||stamp<candidate.fn->end||
               emitter!=candidate.fn->finish||number(marker.at("source_line"))<=candidate.fn->end_line)continue;
            const auto life=lifetime(store,*pid,candidate.fn->start,stamp,candidate.fn->line,number(marker.at("source_line")),true);
            if(life<0)continue;
            std::size_t same_sequence=0;
            for(std::size_t k=0;k<index.launch_count;++k) {
                const auto other=index.launches[k];const auto* owner=store.process_id(other.fn->tid);
                if(other.seq==seq&&owner&&*owner==*pid&&lifetime(store,*pid,other.fn->start,other.fn->end,other.fn->line,other.fn->end_line)==life)++same_sequence;
            }
            if(same_sequence!=1)return unknown("sequence_reused_in_system_incarnation");
            ++async_count;launch=candidate.fn;incarnation=life;
        }
        if(async_count!=1)continue;
        std::size_t owned=0;
        for(const auto& other:startup_rows)if(text(get(other,"source_id"))==text(get(row,"source_id"))&&
            text(get(other,"application_name"))==package) {
            const auto a=number(get(get(other,"observation"),"activation_ns"));
            if(a>=launch->start&&a<launch->end)++owned;
        }
        if(owned!=1)return unknown("concurrent_same_package_startups");
        ++matches;selected={launch,*pid,incarnation,record.index};
    }
    if(matches!=1)return unknown(matches?"ambiguous_launch_outcomes":"complete_unique_ams_launch_not_observed");
    const auto& marker=markers[selected.marker];const auto& name=get(marker,"name");I seq=-1;std::string_view tail,kind,app;
    if(!sequence(text(name),seq,tail)||!outcome(tail,kind,app))throw std::runtime_error("immutable AMS observation changed");
    return Object{{"status","observed"},{"outcome",copied(kind)},{"package",copied(app)},
        {"sequence",seq},{"system_process_id",selected.pid},{"system_incarnation",selected.incarnation},
        {"cookie",selected.fn->cookie},{"start_ns",selected.fn->start},{"end_ns",selected.fn->end},
        {"source_line",selected.fn->line},{"end_line",selected.fn->end_line},{"outcome_source_line",marker.at("source_line")},
        {"windows_drawn_proxy",Value()},{"fully_drawn_handler",unknown("complete_request_identity_not_observed")},
        {"physical_presentation_claim",false},{"overwrites_declared_startup_type",false}};
}
}

StartupEvidenceOutput append_startup_observations(const SourceSet& sources,Value& calculations,
        const EvidenceMemoryReservation& completed,const ControlView& control) {
    check(control);StartupEvidenceOutput output;Meter meter(completed);
    auto* values=std::get_if<Array>(&calculations["startups"].data);
    if(!values)return output;
    // Header charge includes bounded stack indexes and the returned summary.
    if(!meter.admit(16,384))return output;
    I retained=0;bool enumeration_complete=true;const auto eligible=values->size();
    for(auto& row:*values) {
        check(control);
        // Conservative complete-envelope admission occurs before source scans,
        // node construction or any new scalar-string copy.
        if(!meter.admit(95,2048))break;
        std::optional<SourceLease> selected;
        for(const auto& source:sources.loaded())if(text(get(source.descriptor,"source_id"))==text(get(row,"source_id"))) {
            if(selected)throw std::runtime_error("ambiguous source identity for startup evidence");selected.emplace(source);
        }
        Value evidence=Object{{"schema","startup-evidence/1"},{"causal_claim",false},
            {"normal_classification",false},{"device_build_verified",false}};
        if(!selected||!selected->store) {
            evidence["pre_main"]=unknown("source_facts_unavailable");
            evidence["first_present_endpoint"]=unknown("source_facts_unavailable");
            evidence["launch_measurement"]=unknown("source_facts_unavailable");
            evidence["complete"]=false;
        } else {
            const auto& store=*selected->store;const auto& observation=get(row,"observation");
            const auto tid=number(get(observation,"main_thread_id"));const auto* pid=store.process_id(tid);
            const auto platform=text(get(row,"startup_platform"));
            const auto index=platform=="aosp"?index_source(store,tid,control):SourceIndex{};
            evidence["pre_main"]=platform=="aosp"?(pid?pre_main(store,index,*pid,tid,number(get(row,"start_ns")),number(get(row,"end_ns"))):unknown("process_identity_unavailable")):
                platform=="harmony"||platform=="openharmony"?Value(Object{{"status","not_applicable"},{"reason","no_verified_premain_producer"}}):unknown("startup_platform_unknown");
            evidence["first_present_endpoint"]=first_present(observation,text(get(row,"startup_platform")));
            evidence["launch_measurement"]=launch_measurement(store,index,row,*values);
            // Missing evidence is not enumeration clipping. Only an explicit
            // false completeness flag propagates; unknown/not_applicable alone
            // does not invent a scan failure.
            bool complete=index.complete;
            for(const auto* part:{"pre_main","first_present_endpoint","launch_measurement"}) {
                const auto* enumerated=std::get_if<bool>(&get(get(evidence,part),"complete").data);
                if(enumerated&&!*enumerated)complete=false;
            }
            evidence["complete"]=complete;
        }
        enumeration_complete=enumeration_complete&&flag(get(evidence,"complete"));
        row["startup_evidence"]=std::move(evidence);++retained;
    }
    output.reservation=meter.used;
    output.summary=Object{{"schema","startup-evidence-summary/1"},{"eligible",I(eligible)},
        {"retained",retained},{"omitted",I(eligible)-retained},{"complete",enumeration_complete&&eligible==std::size_t(retained)},
        {"derived_reserved_bytes",I(meter.used.derived_bytes)},{"string_reserved_bytes",I(meter.used.string_bytes)},
        {"derived_limit_bytes",I(kBytes)},{"string_limit_bytes",I(kStrings)},
        {"budget_limited",meter.limited},{"additional_queries",0},{"new_roots",0}};
    calculations["startup_evidence_summary"]=output.summary;
    check(control);return output;
}

void mirror_startup_observations(const Value& calculations,Value& receipt,const ControlView& control) {
    const auto& original=rows(get(calculations,"startups"));
    auto* target=std::get_if<Array>(&receipt["startups"].data);
    if(!target||target->size()!=original.size())throw std::runtime_error("startup evidence receipt population changed");
    for(std::size_t i=0;i<original.size();++i) {
        check(control);
        if(text(get(original[i],"startup_id"))!=text(get((*target)[i],"startup_id")))
            throw std::runtime_error("startup evidence receipt order changed");
        if(!get(original[i],"startup_evidence").null())(*target)[i]["startup_evidence"]=get(original[i],"startup_evidence");
    }
    if(!get(calculations,"startup_evidence_summary").null())receipt["startup_evidence_summary"]=get(calculations,"startup_evidence_summary");
}

Value legacy_startup_calculations(const Value& input) {
    const auto* fields=std::get_if<Object>(&input.data);if(!fields)return copy_without_unit_render_metadata(input);
    Object output;
    for(const auto& field:*fields) {
        if(field.first=="startup_evidence_summary"||field.first=="render_ui_rt_evidence"||field.first=="render_wait_chain")continue;
        if(field.first!="startups"){output.emplace(field.first,copy_without_unit_render_metadata(field.second));continue;}
        const auto* values=std::get_if<Array>(&field.second.data);
        if(!values){output.emplace(field.first,copy_without_unit_render_metadata(field.second));continue;}
        Array selected;selected.reserve(values->size());
        for(const auto& row:*values) {
            const auto* members=std::get_if<Object>(&row.data);
            if(!members){selected.push_back(copy_without_unit_render_metadata(row));continue;}
            Object legacy;for(const auto& member:*members)if(member.first!="startup_evidence"&&member.first!="render_ui_rt_evidence"&&member.first!="render_wait_chain")legacy.emplace(member.first,copy_without_unit_render_metadata(member.second));
            selected.emplace_back(std::move(legacy));
        }
        output.emplace(field.first,std::move(selected));
    }
    return output;
}

Value legacy_startup_receipt(const Value& input) {
    const auto* fields=std::get_if<Object>(&input.data);if(!fields)return copy_without_unit_render_metadata(input);
    Object output;
    for(const auto& field:*fields) {
        if(field.first=="render_ui_rt_evidence"||field.first=="render_wait_chain")continue;
        if(field.first!="payload"){output.emplace(field.first,copy_without_unit_render_metadata(field.second));continue;}
        const auto* members=std::get_if<Object>(&field.second.data);
        if(!members){output.emplace(field.first,copy_without_unit_render_metadata(field.second));continue;}
        Object payload;
        for(const auto& member:*members) {
            if(member.first=="render_ui_rt_evidence"||member.first=="render_wait_chain")continue;
            payload.emplace(member.first,member.first=="startup_calculations"?
                legacy_startup_calculations(member.second):copy_without_unit_render_metadata(member.second));
        }
        output.emplace(field.first,std::move(payload));
    }
    return output;
}

namespace {
// Inspect an already-loaded, registered optional document without projection,
// serialization or allocation. Unknown schema/deep/wide payloads grant nothing.
bool cost(const Value& value,std::size_t& nodes,std::size_t& strings,std::size_t depth=0,
        std::size_t node_limit=95,std::size_t string_limit=2048) {
    if(depth>8||++nodes>node_limit)return false;
    if(const auto* s=std::get_if<std::string>(&value.data)) {
        if(s->size()>kText||s->size()>string_limit-strings)return false;strings+=s->size();
    } else if(const auto* object=std::get_if<Object>(&value.data)) {
        for(const auto& field:*object) {
            if(field.first.size()>kText||field.first.size()>string_limit-strings)return false;strings+=field.first.size();
            if(!cost(field.second,nodes,strings,depth+1,node_limit,string_limit))return false;
        }
    } else if(const auto* a=std::get_if<Array>(&value.data)) {
        for(const auto& member:*a)if(!cost(member,nodes,strings,depth+1,node_limit,string_limit))return false;
    }
    return true;
}
const Value& unit_calculations(const Value& reference) {
    const auto& analysis=get(reference,"analysis");
    if(!get(analysis,"startup_calculations").null())return get(analysis,"startup_calculations");
    const auto& receipt=get(reference,"receipt").null()?reference:get(reference,"receipt");
    return get(get(receipt,"payload"),"startup_calculations");
}
std::string_view unit_identity(const Value& reference) {
    const auto& receipt=get(reference,"receipt").null()?reference:get(reference,"receipt");
    return text(get(receipt,"unit_identity"));
}
}

// Fixed pointer storage only; no Value, serialized receipt, second identity
// set or asset read is retained. Cells provide an O(1) read-only cursor.
struct StartupEvidenceUnitCollector::Table {
    std::array<const Value*,8192> entries{};
    std::size_t count=0;
};
StartupEvidenceUnitCollector::StartupEvidenceUnitCollector()=default;
StartupEvidenceUnitCollector::~StartupEvidenceUnitCollector()=default;
void StartupEvidenceUnitCollector::capture(const Value& reference,
        const EvidenceMemoryReservation& prior,const ControlView& control,
        StartupEvidenceHostBudgetProof proof,const Value* retained) {
    check(control);const auto& calculations=unit_calculations(reference);
    bool recorded=text(get(get(calculations,"startup_evidence_summary"),"schema"))=="startup-evidence-summary/1";
    if(!recorded) {
        std::size_t examined=0;
        for(const auto& row:rows(get(calculations,"startups"))) {
            if((examined&31u)==0)check(control);
            if(examined++>=8192){limited_=true;break;}
            if(text(get(get(row,"startup_evidence"),"schema"))=="startup-evidence/1"){recorded=true;break;}
        }
    }
    if(!recorded)return; // Legacy: no table allocation and no new audit field.
    recorded_=true;
    if(!attempted_) {
        attempted_=true;
        // This is the actual table+counter+owner shape, not an arbitrary claim
        // in a result. Allocation is strictly AFTER admission. No extra quota.
        const auto bytes=sizeof(Table)+sizeof(StartupEvidenceUnitCollector)+96;
        constexpr std::size_t common_bytes=8*1024*1024,common_strings=256*1024;
        if(proof!=StartupEvidenceHostBudgetProof::complete_prior_verified||
           prior.derived_bytes>common_bytes||prior.string_bytes>common_strings||
           bytes>common_bytes-prior.derived_bytes) {limited_=true;return;}
        reservation_={bytes,0};
        table_=std::make_unique<Table>();
    }
    if(!table_){limited_=true;return;}
    if(table_->count==table_->entries.size()){limited_=true;return;}
    table_->entries[table_->count++]=retained?retained:&reference;
}
const EvidenceMemoryReservation& StartupEvidenceUnitCollector::reservation()const noexcept {return reservation_;}
StartupEvidenceUnits StartupEvidenceUnitCollector::view()const noexcept {
    return {table_&&table_->count?&table_->entries[0]:nullptr,table_?table_->count:0,
        [](const void* cell)->const Value* {return *static_cast<const Value* const*>(cell);},
        [](const void* cell)->const void* {return static_cast<const Value* const*>(cell)+1;},
        !limited_,recorded_};
}

namespace {
// Every node is a UNIQUE unit selected by the authoritative reducer. The
// borrowed view never reads original duplicate references or copies documents.
// Both discovery and lookup share these exact scan/cancellation limits.
template<class Visitor>
bool scan_startups(const StartupEvidenceUnits& units,const ControlView& control,Visitor visit) {
    if(units.count&&(!units.first||!units.reference||!units.next))
        throw std::invalid_argument("startup evidence unique-unit view is incomplete");
    const void* node=units.first;std::size_t inspected=0,inspected_rows=0;
    while(inspected<units.count) {
        check(control);
        if(inspected++>=8192)return false;
        if(!node)throw std::invalid_argument("startup evidence unique-unit chain ended early");
        const Value* unit=units.reference(node);
        if(!unit)throw std::invalid_argument("startup evidence unique-unit reference missing");
        const auto loaded=units.load?units.load(units.loader_context,unit):std::shared_ptr<const Value>();
        if(units.load&&!loaded)throw std::logic_error("startup evidence snapshot missing");
        if(loaded)unit=loaded.get();
        const auto identity=unit_identity(*unit);
        const auto& calculations=unit_calculations(*unit);
        if(small(identity)&&!visit(identity,calculations,nullptr,loaded))return true;
        if(small(identity))for(const auto& row:rows(get(calculations,"startups"))) {
            if((inspected_rows&31u)==0)check(control);
            if(inspected_rows++>=8192)return false;
            if(!visit(identity,calculations,&row,loaded))return true;
        }
        node=inspected<units.count?units.next(node):nullptr;
    }
    if(node)throw std::invalid_argument("startup evidence unique-unit chain exceeds count");
    return units.complete;
}
}

StartupEvidenceOutput merge_startup_observations(const StartupEvidenceUnits& units,Value& calculation,
        const EvidenceMemoryReservation& completed,const ControlView& control,StartupEvidenceProof proof) {
    check(control);StartupEvidenceOutput result;
    if(proof!=StartupEvidenceProof::source_disjoint_units_verified||!units.recorded)return result;
    auto* target=std::get_if<Array>(&calculation["startups"].data);if(!target)return result;
    bool recorded=false;
    const bool discovery_complete=scan_startups(units,control,[&](std::string_view,const Value& value,const Value* row,const std::shared_ptr<const Value>&) {
        if(row)recorded=text(get(get(*row,"startup_evidence"),"schema"))=="startup-evidence/1";
        else recorded=text(get(get(value,"startup_evidence_summary"),"schema"))=="startup-evidence-summary/1";
        return !recorded;
    });
    // Complete scans of legacy data retain exact old fields. A clipped probe
    // cannot prove legacy absence, so expose an incomplete optional summary.
    if(!recorded&&discovery_complete)return result;
    // New process trees need a bounded merge allowance within the SAME shared
    // 8MiB/256KiB envelope. Legacy-only receipts retain their original subcap.
    bool harmony_process=false;
    scan_startups(units,control,[&](std::string_view,const Value&,const Value* row,const std::shared_ptr<const Value>&) {
        if(row&&text(get(get(get(*row,"startup_evidence"),"harmony_process"),"schema"))=="harmony-startup-process/1")harmony_process=true;
        return !harmony_process;
    });
    Meter meter(completed,harmony_process?2*1024*1024:kBytes,harmony_process?160*1024:kStrings);
    if(!meter.admit(16,384))return result;
    I retained=0,conflicts=0;bool incomplete=!discovery_complete||!units.complete,evidence_partial=false;
    for(auto& row:*target) {
        check(control);
        const Value* evidence=nullptr;std::string_view owner;bool conflict=false;
        std::shared_ptr<const Value> evidence_owner;
        const bool complete=scan_startups(units,control,[&](std::string_view identity,const Value&,const Value* raw,const std::shared_ptr<const Value>& document) {
            if(!raw)return true;
            const auto& original=*raw;
            if(text(get(original,"startup_id"))!=text(get(row,"startup_id"))||
               text(get(original,"source_id"))!=text(get(row,"source_id"))||
               number(get(original,"start_ns"))!=number(get(row,"start_ns"))||
               number(get(original,"end_ns"))!=number(get(row,"end_ns")))return true;
            const auto& candidate=get(original,"startup_evidence");
            if(text(get(candidate,"schema"))!="startup-evidence/1")return true;
            if(evidence&&owner!=identity){conflict=true;return false;}
            evidence_owner=document;evidence=&candidate;owner=identity;return true;
        });
        incomplete=incomplete||!complete;
        if(conflict){++conflicts;continue;}
        if(!evidence||!complete)continue;
        std::size_t nodes=0,strings=0;
        const bool has_process=text(get(get(*evidence,"harmony_process"),"schema"))=="harmony-startup-process/1";
        if(!cost(*evidence,nodes,strings,0,has_process?3072:95,has_process?32*1024:2048)){incomplete=true;continue;}
        if(!meter.admit(nodes,strings))break;
        evidence_partial=evidence_partial||!flag(get(*evidence,"complete"));
        row["startup_evidence"]=*evidence;++retained;
    }
    result.reservation=meter.used;
    result.summary=Object{{"schema","startup-evidence-summary/1"},{"eligible",I(target->size())},
        {"retained",retained},{"omitted",I(target->size())-retained},{"conflicting",conflicts},
        {"complete",!incomplete&&!evidence_partial&&conflicts==0&&std::size_t(retained)==target->size()},
        {"budget_limited",meter.limited},{"derived_reserved_bytes",I(meter.used.derived_bytes)},
        {"string_reserved_bytes",I(meter.used.string_bytes)},{"additional_queries",0},{"new_roots",0}};
    calculation["startup_evidence_summary"]=result.summary;check(control);return result;
}
}
