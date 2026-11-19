#include "trace_source_metadata.h"
#include <algorithm>
#include <charconv>
#include <regex>
#include <sstream>
#include <limits>

namespace perfsage::facts {
namespace {
using I=std::int64_t;
I number(const std::string& text) {
    I value=0;const auto parsed=std::from_chars(text.data(),text.data()+text.size(),value);
    if(parsed.ec!=std::errc()||parsed.ptr!=text.data()+text.size()||value<0)
        throw std::runtime_error("invalid captured CPU policy metadata number");
    return value;
}
std::vector<I> cpu_list(std::string text) {
    std::replace(text.begin(),text.end(),',',' ');std::istringstream in(text);std::string token;
    std::vector<I> cpus;
    while(in>>token) {
        const auto dash=token.find('-');const I lo=number(token.substr(0,dash));
        const I hi=dash==std::string::npos?lo:number(token.substr(dash+1));
        if(hi<lo||hi-lo>65535||hi>65535)throw std::runtime_error("captured CPU policy membership exceeds bound");
        for(I cpu=lo;cpu<=hi;++cpu)cpus.push_back(cpu);
    }
    std::sort(cpus.begin(),cpus.end());cpus.erase(std::unique(cpus.begin(),cpus.end()),cpus.end());return cpus;
}
}
void note_trace_loss(Store& store,const std::string& reason,I count,I line) {
    if(count<=0)return;
    if(store.metadata.at("trace_integrity").null())store.metadata["trace_integrity"]=Object{{"status","loss_observed"},{"issues",Array{}}};
    auto& integrity=store.metadata["trace_integrity"];integrity["status"]="loss_observed";
    auto& issues=integrity["issues"].items();
    if(issues.size()<64)issues.emplace_back(Object{{"reason",reason},{"count",count},{"line",line},{"scope","source"}});
}
bool trace_integrity_complete(const Store& store) {
    const auto& value=store.metadata.at("trace_integrity");
    return value.null()||value.at("status").text()!="loss_observed";
}
void gate_trace_conclusion(Value& conclusion,const Value& integrity) {
    if(integrity.null()||integrity.at("status").text()!="loss_observed"||!std::holds_alternative<Object>(conclusion.data))return;
    conclusion["status"]="insufficient";conclusion["reason"]="trace_capture_integrity_incomplete";
    conclusion["causal_claim"]=false;conclusion["impact_duration_ns"]=Value();
    conclusion["impact_duration_ms"]=Value();conclusion["candidate_impact_ns"]=I(0);
    conclusion["impact_admission"]="trace_integrity_incomplete";
    auto& fields=std::get<Object>(conclusion.data);const auto detail=fields.find("sleep_detail");
    if(detail!=fields.end()&&std::holds_alternative<Object>(detail->second.data)) {
        auto& children=std::get<Object>(detail->second.data);const auto root=children.find("root_cause");
        if(root!=children.end())gate_trace_conclusion(root->second,integrity);
    }
}
void gate_trace_finding(Value& finding,const Value& integrity) {
    if(integrity.null()||integrity.at("status").text()!="loss_observed"||!std::holds_alternative<Object>(finding.data))return;
    finding["trace_integrity"]=integrity;
    auto& fields=std::get<Object>(finding.data);
    for(const auto* key:{"primary_conclusion","frame_local_conclusion"}) {
        const auto found=fields.find(key);if(found!=fields.end())gate_trace_conclusion(found->second,integrity);
    }
    for(const auto* key:{"hypotheses","native_frame_explanations","supplementary_explanations"}) {
        const auto found=fields.find(key);if(found==fields.end())continue;
        if(auto* rows=std::get_if<Array>(&found->second.data))for(auto& row:*rows)gate_trace_conclusion(row,integrity);
    }
}
void source_metadata_line(Store& store,std::string_view raw,I line) {
    // Only callers' metadata/header lines enter here; never parse marker names
    // or arbitrary application messages as capture authority.
    const std::string text(raw);std::smatch match;
    static const std::regex lost(R"((?:LOST\s+([0-9]+)\s+EVENTS|lost events:\s*([0-9]+)))");
    if(std::regex_search(text,match,lost))note_trace_loss(store,"ftrace_lost_events",number(match[1].matched?match[1].str():match[2].str()),line);
    static const std::regex entries(R"(entries-in-buffer/entries-written:\s*([0-9]+)/([0-9]+))");
    if(std::regex_search(text,match,entries)) {
        const I retained=number(match[1]),written=number(match[2]);
        if(written>retained)note_trace_loss(store,"ftrace_buffer_overwrite",written-retained,line);
    }
    static const std::regex cluster_order(R"(^\s*#\s*codrax_cpu_cluster_order:\s*ascending_cpu_id\s*$)");
    if(std::regex_match(text,cluster_order)) {
        store.metadata["cpu_capacity_cluster_order"]="ascending_cpu_id";
        return;
    }
    static const std::regex capacity(R"(/sys/devices/system/cpu/cpu([0-9]+)/cpu_capacity\s*[:=]\s*([0-9]+)\s*$)");
    if(std::regex_search(text,match,capacity)) {
        const I cpu=number(match[1].str()),value=number(match[2].str());
        if(cpu>=64||value<=0)return; // next_info carries at most 64 bits.
        auto& topology=store.metadata["cpu_capacity_topology"];
        if(topology.null())topology=Object{};
        auto& row=topology[std::to_string(cpu)];
        if(row.null())row=Object{{"cpu",cpu},{"capacity",value},{"source_reference",line},
            {"metadata_source","captured_sysfs"}};
        else if(row.at("capacity").integer()!=value)row["capacity"]=Value();
        return;
    }
    static const std::regex sysfs(R"(/sys/devices/system/cpu/(?:cpufreq/policy|cpu)([0-9]+)(?:/cpufreq)?/(related_cpus|cpuinfo_max_freq|scaling_max_freq)\s*[:=]\s*([0-9, \t-]+)\s*$)");
    if(!std::regex_search(text,match,sysfs))return;
    const auto key=match[1].str(),field=match[2].str(),value=match[3].str();
    if(store.metadata.at("captured_cpu_policy_files").null())store.metadata["captured_cpu_policy_files"]=Object{};
    auto& files=store.metadata["captured_cpu_policy_files"];
    if(files.at(key).null())files[key]=Object{};
    auto& policy=files[key];Value parsed;
    if(field=="related_cpus") {Array members;for(I cpu:cpu_list(value))members.emplace_back(cpu);parsed=std::move(members);}
    else {std::istringstream input(value);std::string token,extra;input>>token;if(input>>extra)throw std::runtime_error("invalid captured CPU frequency");parsed=number(token);}
    if(!policy.at(field).null()&&policy.at(field).json()!=parsed.json())throw std::runtime_error("conflicting captured CPU policy metadata");
    policy[field]=std::move(parsed);policy["source_line"]=line;
}
void finish_source_metadata(Store& store) {
    if(store.metadata.at("trace_integrity").null())store.metadata["trace_integrity"]=Object{{"status","not_reported"},{"issues",Array{}}};
    const auto& files=store.metadata.at("captured_cpu_policy_files");Array domains;
    if(const auto* policies=std::get_if<Object>(&files.data))for(const auto& item:*policies) {
        const auto& policy=item.second;const auto* members=std::get_if<Array>(&policy.at("related_cpus").data);
        if(!members||members->empty())continue;
        const I maximum=policy.at("cpuinfo_max_freq").integer();
        // policyN is a policy identity, not proof that CPU N emits its cap.
        // The domain index resolves the observed representative within members.
        Object domain{{"related_cpus",*members},
            {"policy_id",item.first},{"metadata_source","captured_sysfs"},{"source_line",policy.at("source_line")},
            {"reference_frequency",maximum>0?Value(maximum):Value()},
            {"reference_kind",maximum>0?"hardware_max":""}};
        if(!policy.at("scaling_max_freq").null())domain["captured_scaling_max_freq"]=policy.at("scaling_max_freq");
        bool duplicate=false;for(const auto& prior:domains)if(prior.at("related_cpus").json()==Value(*members).json()) {
            if(prior.at("reference_frequency").json()!=domain.at("reference_frequency").json())throw std::runtime_error("conflicting captured CPU policy maximum");
            duplicate=true;
        }
        if(!duplicate)domains.emplace_back(std::move(domain));
    }
    if(!domains.empty())store.metadata["cpu_frequency_domains"]=std::move(domains);
    store.metadata["cpu_frequency_metadata_status"]=store.metadata.at("cpu_frequency_domains").null()?"not_recorded":"captured_policy_membership";
}
}
