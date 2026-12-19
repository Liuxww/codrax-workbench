#pragma once
#include "trace_time.h"
#include "unit_json.h"
#include "unit_business.h"
#include "unit_completion.h"
#include "native_result_transport.h"
#include <algorithm>
#include <cmath>
#include <map>
#include <set>
#include <stdexcept>
extern "C" int perfsage_delegation_order_i64(const double*,const std::int64_t*,const std::int64_t*,
    const char*,std::size_t,const std::size_t*,const std::size_t*,std::size_t,std::int64_t*);

namespace perfsage::unit::external_tools {
using V=facts::Value;using O=facts::Object;using A=facts::Array;using I=std::int64_t;
inline const A& rows(const V& v){static const A empty;const auto* p=std::get_if<A>(&v.data);return p?*p:empty;}
inline const V& get(const V& v,const char* key){static const V missing;return std::holds_alternative<O>(v.data)?v.at(key):missing;}
inline bool yes(const V& v){const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
inline void require(bool ok,const char* why){if(!ok)throw std::invalid_argument(why);}
inline bool same_transport_value(const Value& left,const Value& right,const volatile std::uint32_t* stop,std::size_t& visits){
    if(++visits%1024==0&&stop&&*stop)throw facts::ResultEncodingCancelled();
    if(left.data.index()!=right.data.index())return false;
    if(const auto* a=std::get_if<A>(&left.data)){
        const auto& b=std::get<A>(right.data);if(a->size()!=b.size())return false;
        for(std::size_t i=0;i<a->size();++i)if(!same_transport_value((*a)[i],b[i],stop,visits))return false;
        return true;
    }
    if(const auto* a=std::get_if<O>(&left.data)){
        const auto& b=std::get<O>(right.data);if(a->size()!=b.size())return false;
        auto other=b.begin();for(const auto& item:*a){
            if(item.first!=other->first||!same_transport_value(item.second,other->second,stop,visits))return false;
            ++other;
        }return true;
    }
    if(const auto* a=std::get_if<std::string>(&left.data))return *a==std::get<std::string>(right.data);
    if(const auto* a=std::get_if<I>(&left.data))return *a==std::get<I>(right.data);
    if(const auto* a=std::get_if<bool>(&left.data))return *a==std::get<bool>(right.data);
    if(const auto* a=std::get_if<double>(&left.data)){
        const auto b=std::get<double>(right.data);return *a==b&&std::signbit(*a)==std::signbit(b);
    }
    if(const auto* a=std::get_if<facts::IdentityInteger>(&left.data))
        return a->decimal==std::get<facts::IdentityInteger>(right.data).decimal;
    return true;
}
// Preparation and materialization are independent of the shared budget ledger.
// Only reserve() consumes the ordered run state; no findings/IO trees enter it.
inline std::string parent_binding(const V& outcome){
    const auto& receipt=outcome.at("receipt");
    require(outcome.at("schema").text()=="native-analysis-unit-result/1","tool parent is not a unit result");
    const auto fingerprint=receipt.at("analysis_fingerprint").text(),unit=receipt.at("unit_identity").text();
    require(!fingerprint.empty()&&!unit.empty(),"tool parent identity missing");
    return stable_identity("tool-parent",A{unit,fingerprint,receipt.at("source_identities"),
        receipt.at("configuration"),receipt.at("payload").at("candidate_facts")});
}
inline V prepare(const V& outcome){
    const auto binding=parent_binding(outcome);
    const auto& receipt=outcome.at("receipt");const auto& analysis=outcome.at("analysis");
    const auto& records=rows(receipt.at("payload").at("candidate_facts").at("records"));
    std::set<std::string> sources,findings;
    for(const auto& row:rows(analysis.at("sources")))sources.insert(row.at("source_id").text());
    for(const auto& row:rows(analysis.at("findings")))findings.insert(row.at("observation_id").text());
    A metrics;for(const auto& row:rows(analysis.at("metrics")))
        if(row.at("side").text()=="target"&&row.at("metric_kind").text()=="jank")
            metrics.emplace_back(O{{"metric_id",row.at("metric_id")},{"count",row.at("count")}});
    std::vector<std::size_t> eligible;
    for(std::size_t i=0;i<records.size();++i)if(yes(records[i].at("audit").at("eligible")))eligible.push_back(i);
    std::vector<double> counts;std::vector<I> starts,ends,order(eligible.size());
    std::vector<std::size_t> offsets,sizes;std::string names;
    for(const auto index:eligible){const auto& row=records[index];const auto& count=row.at("count");
        counts.push_back(std::holds_alternative<double>(count.data)?std::get<double>(count.data):double(count.integer()));
        starts.push_back(row.at("start_ns").integer());ends.push_back(row.at("end_ns").integer());
        const auto name=row.at("observation_id").text();offsets.push_back(names.size());sizes.push_back(name.size());names+=name;}
    require(!perfsage_delegation_order_i64(counts.data(),starts.data(),ends.data(),names.data(),names.size(),
        offsets.data(),sizes.data(),eligible.size(),order.data()),"native delegation ordering failed");
    A ranked;for(const auto index:order){const auto original=eligible.at(std::size_t(index));const auto& row=records[original];
        ranked.emplace_back(O{{"id",row.at("observation_id")},{"index",I(original)},
            {"valid",bool(findings.count(row.at("observation_id").text())&&sources.count(row.at("source_id").text()))}});}
    const auto& codrax=receipt.at("configuration").at("codrax");
    return O{{"schema","native-tool-admission-input/1"},{"unit_identity",receipt.at("unit_identity")},
        {"analysis_fingerprint",receipt.at("analysis_fingerprint")},{"parent_binding",binding},
        {"metrics",std::move(metrics)},{"eligible",std::move(ranked)},
        {"codrax",O{{"enabled",codrax.at("enabled")},{"analysis_intensity",codrax.at("analysis_intensity")},
            {"max_delegation_ratio",codrax.at("max_delegation_ratio")}}}};
}
inline V reserve(const V& prepared,V state){
    require(prepared.at("schema").text()=="native-tool-admission-input/1","invalid native tool admission input");
    const auto fingerprint=prepared.at("analysis_fingerprint").text(),unit=prepared.at("unit_identity").text();
    const auto binding=prepared.at("parent_binding").text();
    require(!fingerprint.empty()&&!unit.empty()&&!binding.empty(),"tool parent identity missing");
    if(state.null()||state.json()=="{}")state=O{{"analysis_fingerprint",fingerprint},{"metrics",O{}},{"admitted",I(0)},{"units",O{}},{"observations",O{}}};
    if(state.at("observations").null())state["observations"]=O{};
    require(state.at("analysis_fingerprint").text()==fingerprint,"tool admission belongs to another analysis");
    const auto prior=state.at("units").at(unit);const bool replay=!prior.null();std::set<std::string> reserved;
    if(replay){
        require(prior.at("parent_binding").text()==binding,"tool reservation source/policy changed");
        for(const auto& id:rows(prior.at("admitted_ids")))reserved.insert(id.text());
    }
    for(const auto& metric:rows(prepared.at("metrics"))){
        const auto id=metric.at("metric_id").text();require(!id.empty(),"tool population metric identity missing");
        const auto& previous=state.at("metrics").at(id);
        require(previous.null()||previous.json()==metric.at("count").json(),"tool population metric changed");
        state["metrics"][id]=metric.at("count");
    }
    double population=0;for(const auto& item:std::get<O>(state.at("metrics").data)){
        const auto& v=item.second;const double count=std::holds_alternative<double>(v.data)?std::get<double>(v.data):double(v.integer());
        require(std::isfinite(count)&&count>=0,"invalid tool population count");population+=count;
    }
    const auto& codrax=prepared.at("codrax");double ratio=.1;
    const bool all_frames=codrax.at("analysis_intensity").text()=="high"||codrax.at("analysis_intensity").text()=="medium";
    if(!codrax.at("max_delegation_ratio").null())ratio=std::holds_alternative<double>(codrax.at("max_delegation_ratio").data)?std::get<double>(codrax.at("max_delegation_ratio").data):double(codrax.at("max_delegation_ratio").integer());
    require(std::isfinite(ratio)&&ratio>=0&&ratio<=(all_frames?1.0:.3),"invalid native delegation ratio");
    require(std::isfinite(population)&&population<=9007199254740991.,"tool population exceeds exact numeric range");
    I quota=replay?I(reserved.size()):all_frames?I(rows(prepared.at("eligible")).size()):
        std::max<I>(0,I(std::ceil(population*ratio))-state.at("admitted").integer());
    A admitted_ids,indices;I admitted=0;
    if(yes(codrax.at("enabled")))for(const auto& candidate:rows(prepared.at("eligible"))){
        if(admitted>=quota)break;
        const auto id=candidate.at("id").text();
        if(replay&&!reserved.count(id))continue;
        if(!replay&&!state.at("observations").at(id).null())continue;
        require(yes(candidate.at("valid")),"tool candidate is outside frozen findings");
        admitted_ids.emplace_back(id);indices.push_back(candidate.at("index"));++admitted;
        state["observations"][id]=unit;
    }
    if(!replay)state["admitted"]=state.at("admitted").integer()+admitted;
    state["units"][unit]=O{{"parent_binding",binding},{"admitted_ids",admitted_ids}};
    V reservation=O{{"schema","native-tool-reservation/1"},{"unit_identity",unit},{"analysis_fingerprint",fingerprint},
        {"parent_binding",binding},{"admitted_ids",std::move(admitted_ids)},{"candidate_indices",std::move(indices)}};
    V response=O{};response["state"]=std::move(state);response["reservation"]=std::move(reservation);
    return response;
}
inline V io_request(const V& analysis){
    std::map<std::string,const V*> sources,findings;
    for(const auto& source:rows(analysis.at("sources")))sources.emplace(source.at("source_id").text(),&source);
    for(const auto& finding:rows(analysis.at("findings")))findings.emplace(finding.at("observation_id").text(),&finding);
    std::map<std::string,V> io;
    for(const auto& entry:findings){const auto& f=*entry.second;const auto sid=f.at("source_id").text();
        if(!sources.count(sid))continue;const auto& source=*sources.at(sid);
        for(const auto& raw:rows(get(get(f,"kernel_wait_context"),"io_requests"))){
            V identity=O{{"dev",raw.at("dev")},{"ino",raw.at("ino_text").null()?raw.at("ino"):raw.at("ino_text")}};
            const auto id=stable_identity("io",A{sid,identity});
            if(!io.count(id)){
                V record=O{{"conversion_id",id},{"source_id",sid},{"trace_id",source.at("trace_id")},
                    {"trace_path",source.at("path")},{"source_sha256",source.at("sha256")},
                    {"data_directory",source.at("data_directory")},{"raw_identity",identity},{"occurrences",A{}}};
                for(const auto* key:{"io_map_file","io_map_files","io_map_prepared"})if(!source.at(key).null())record[key]=source.at(key);
                io.emplace(id,std::move(record));
            }
            io[id]["occurrences"].push(O{{"observation_id",entry.first},{"issuer_tid",raw.at("issuer_tid")},
                {"timestamp_ns",raw.at("timestamp_ns")}});
        }
    }
    A records;for(auto& entry:io)records.push_back(std::move(entry.second));
    return O{{"schema","perfsage-io-conversion-request/1"},{"records",std::move(records)}};
}
inline V tool_plan(const V& outcome,V requests,const V& admitted_ids,const std::string& binding){
    const auto& receipt=outcome.at("receipt");
    V result=O{{"schema","native-unit-tool-plan/1"},{"unit_identity",receipt.at("unit_identity")},
        {"analysis_fingerprint",receipt.at("analysis_fingerprint")},{"parent_binding",binding},
        {"codrax",std::move(requests)},{"io",io_request(outcome.at("analysis"))}};
    result["plan_identity"]=stable_identity("tool-plan",A{binding,admitted_ids,result.at("io")});
    return result;
}
inline V io_plan(const V& outcome){return tool_plan(outcome,A{},A{},parent_binding(outcome));}
inline V materialize(const V& outcome,const V& reservation){
    const auto& receipt=outcome.at("receipt");const auto& analysis=outcome.at("analysis");
    const auto unit=receipt.at("unit_identity").text(),fingerprint=receipt.at("analysis_fingerprint").text();
    const auto binding=parent_binding(outcome);
    require(reservation.at("schema").text()=="native-tool-reservation/1"&&
        reservation.at("unit_identity").text()==unit&&reservation.at("analysis_fingerprint").text()==fingerprint&&
        reservation.at("parent_binding").text()==binding,"tool reservation source/policy changed");
    std::map<std::string,const V*> sources,findings;
    for(const auto& source:rows(analysis.at("sources")))sources.emplace(source.at("source_id").text(),&source);
    for(const auto& finding:rows(analysis.at("findings")))findings.emplace(finding.at("observation_id").text(),&finding);
    const auto& candidates=rows(receipt.at("payload").at("candidate_facts").at("records"));
    const auto& admitted_ids=reservation.at("admitted_ids");const auto& indices=rows(reservation.at("candidate_indices"));
    require(rows(admitted_ids).size()==indices.size(),"invalid tool reservation candidate population");
    A requests;std::size_t ordinal=0;
    for(const auto& selected:rows(admitted_ids)){
        const auto index=indices[ordinal++].integer(-1);
        require(index>=0&&std::uint64_t(index)<candidates.size(),"invalid tool reservation candidate index");
        const auto& candidate=candidates[std::size_t(index)];const auto id=selected.text(),source_id=candidate.at("source_id").text();
        require(candidate.at("observation_id").text()==id&&yes(candidate.at("audit").at("eligible"))&&
            findings.count(id)&&sources.count(source_id),"tool candidate is outside frozen findings");
        const auto& f=*findings.at(id);const auto& source=*sources.at(source_id);const auto& audit=candidate.at("audit");
        V request=O{{"schema","perfsage-codrax-frame-request/1"},{"observation_id",id},
            {"trace",O{{"path",source.at("path")},{"source_id",source_id},{"trace_id",f.at("trace_id")},
                {"sha256",source.at("sha256")},{"side",source.at("side")},{"binary",source.at("format").text()=="openharmony_sys"}}},
            {"frame",O{{"thread_id",f.at("thread_id")},{"start_time_us",f.at("start_ns").integer()/1000},
                {"end_time_us",f.at("end_ns").integer()/1000},{"locator",O{}}}},
            {"metric",O{{"kind",f.at("metric_kind")},{"metric_id",f.at("metric_id")},{"count",f.at("count")}}},
            {"scope",f.at("scope")},{"preliminary",f.at("primary_conclusion")},
            {"preanalysis",O{{"schema","perfsage-preanalysis/2"},{"finding",f}}},
            {"explanation_budget",O{{"required_explanation_ns",audit.at("required_explanation_ns")},
                {"deterministic_impact_ns",audit.at("deterministic_impact_ns")}}},
            {"required_result_schema","perfsage-codrax-frame-result/1"}};
        requests.push_back(O{{"id",id},{"request",std::move(request)}});
    }
    return tool_plan(outcome,std::move(requests),admitted_ids,binding);
}
inline V plan(const V& outcome,V state){
    auto admitted=reserve(prepare(outcome),std::move(state));
    auto result=materialize(outcome,admitted.at("reservation"));
    V response=O{};response["plan"]=std::move(result);response["state"]=std::move(admitted["state"]);
    return response;
}

inline V apply(V outcome,const V& reservation,const V& replies){
    require(replies.at("plan_identity").text()==reservation.at("plan_identity").text(),"tool response plan identity changed");
    require(outcome.at("receipt").at("unit_identity").text()==reservation.at("unit_identity").text()&&
        outcome.at("receipt").at("analysis_fingerprint").text()==reservation.at("analysis_fingerprint").text(),"tool response parent changed");
    A ids;for(const auto& item:rows(reservation.at("codrax")))ids.push_back(item.at("id"));
    V replay_state=O{{"analysis_fingerprint",reservation.at("analysis_fingerprint")},{"metrics",O{}},{"admitted",0},
        {"units",O{{reservation.at("unit_identity").text(),O{{"parent_binding",reservation.at("parent_binding")},{"admitted_ids",std::move(ids)}}}}}};
    V verified=plan(outcome,replay_state).at("plan"),claimed=reservation;
    for(auto* value:{&verified,&claimed})for(auto& request:(*value)["codrax"].items())
        std::get<O>(request["request"].data).erase("preanalysis");
    require(verified.json()==claimed.json(),"tool plan differs from native frozen evidence");
    std::map<std::string,const V*> codrax,io;std::set<std::string> allowed;
    for(const auto& request:rows(reservation.at("codrax")))allowed.insert(request.at("id").text());
    for(const auto& reply:rows(replies.at("codrax"))){const auto id=reply.at("observation_id").text();
        require(allowed.count(id)&&codrax.emplace(id,&reply).second,"unknown/duplicate model response");}
    allowed.clear();for(const auto& request:rows(reservation.at("io").at("records")))allowed.insert(request.at("conversion_id").text());
    for(const auto& reply:rows(replies.at("io"))){const auto id=reply.at("conversion_id").text();
        require(allowed.count(id)&&io.emplace(id,&reply).second,"unknown/duplicate IO response");
        const auto status=reply.at("status").text();
        require(status=="mapped"||status=="failed"||status=="unresolved"||status=="ambiguous","invalid IO response status");
        if(status=="mapped"){
            bool named=false;for(const auto* field:{"file_identity","normalized_key","display_name","path"})
                named|=!get(reply.at("mapped"),field).text().empty();
            require(named,"mapped IO response has no file identity");
        }
    }
    std::map<std::string,const V*> audits;
    for(const auto& candidate:rows(outcome.at("receipt").at("payload").at("candidate_facts").at("records")))
        audits.emplace(candidate.at("observation_id").text(),&candidate.at("audit"));
    for(auto& f:outcome["analysis"]["findings"].items()){
        const auto eligibility=audits.find(f.at("observation_id").text());
        if(eligibility!=audits.end())f["codrax_eligibility"]=*eligibility->second;
        const auto model=codrax.find(f.at("observation_id").text());
        if(model!=codrax.end()){
            f["codrax"]=*model->second;
            A conclusions;bool supported_conclusion=false;
            if(model->second->at("status").text()=="succeeded")for(const auto& item:rows(model->second->at("result").at("conclusions"))){
                require(!item.at("mechanism").text().empty()&&!item.at("cause").text().empty(),"invalid model candidate");
                V conclusion=item;conclusion["source"]="codrax_agent";
                const bool supported=item.at("causal_qualifier").text()=="proven";
                supported_conclusion|=supported;
                conclusion["status"]=supported?"supported":"insufficient";
                conclusion["causal_claim"]=supported;conclusion["reason"]=item.at("cause");
                conclusion["supplementary"]=true;
                const auto id=stable_identity("agent-conclusion",A{f.at("observation_id"),item});
                conclusion["id"]=id;
                const auto* number=std::get_if<double>(&item.at("impact_ms").data);
                const double impact_ms=number?*number:double(item.at("impact_ms").integer());
                require(std::isfinite(impact_ms)&&impact_ms>0&&impact_ms*1e6<=double(f.at("end_ns").integer()-f.at("start_ns").integer()),
                    "agent conclusion impact exceeds frame window");
                const I impact=perfsage::milliseconds_ns(impact_ms);
                conclusion["impact_duration_ns"]=impact;
                conclusion["impact_ms"]=double(impact)/1e6;
                const auto title=item.at("summary").text().empty()?item.at("cause").text():item.at("summary").text();
                conclusion["root_cause_display"]=O{{"schema","native-root-cause-display/1"},
                    {"mechanism",item.at("mechanism")},{"title",title}};
                bool exists=false;for(const auto& previous:rows(f.at("hypotheses")))exists|=previous.at("id").text()==id;
                if(!exists)f["hypotheses"].push(conclusion);
                conclusions.push_back(std::move(conclusion));
            }
            f["agent_conclusions"]=std::move(conclusions);
            if(model->second->at("status").text()=="succeeded")
                f["codrax"]["result"]["status"]=supported_conclusion?"explained":"unknown";
            f["result"]["hypotheses"]=f.at("hypotheses");
        }
        if(std::holds_alternative<A>(get(get(f,"kernel_wait_context"),"io_requests").data))
        for(auto& request:f["kernel_wait_context"]["io_requests"].items()){
            const V identity=O{{"dev",request.at("dev")},{"ino",request.at("ino_text").null()?request.at("ino"):request.at("ino_text")}};
            const auto id=stable_identity("io",A{f.at("source_id"),identity});const auto reply=io.find(id);
            if(reply!=io.end())request["conversion"]=*reply->second;
        }
        if(!f.at("kernel_wait_context").null())f["result"]["kernel_wait_context"]=f.at("kernel_wait_context");
    }
    outcome["receipt"]["external_tools"]=O{{"plan_identity",reservation.at("plan_identity")},
        {"codrax_count",I(codrax.size())},{"io_count",I(io.size())}};
    project_external_tool_summary(outcome["analysis"],outcome.at("receipt").at("configuration"));
    assess_run_completion(outcome["analysis"]);
    outcome["analysis"]["execution_status"]=outcome.at("analysis").at("status");
    return outcome;
}
inline V execute(const V& request){
    if(request.at("action").text()=="reserve")return reserve(request.at("prepared"),request.at("state"));
    const auto& outcome=request.at("outcome");
    if(request.at("action").text()=="io_plan")return io_plan(outcome);
    if(request.at("action").text()=="prepare")return prepare(outcome);
    if(request.at("action").text()=="materialize")return materialize(outcome,request.at("reservation"));
    if(request.at("action").text()=="plan")return plan(outcome,request.at("state"));
    if(request.at("action").text()=="apply_updates"){
        // Run the same native decision/validation path; only transport changes.
        auto updated=apply(outcome,request.at("plan"),request.at("replies"));
        O summary;for(const auto* key:{"codrax","llm","io_conversion","status","acceptance_status","execution_status"})
            summary[key]=updated.at("analysis").at(key);
        A findings;std::size_t index=0,visits=0;
        for(const auto& finding:rows(updated.at("analysis").at("findings"))){
            const auto& before=rows(outcome.at("analysis").at("findings")).at(index++);
            const auto* original=std::get_if<O>(&before.data);
            O fields,result;
            const auto* object=std::get_if<O>(&finding.data);
            for(const auto* key:{"codrax_eligibility","codrax","hypotheses","model_candidates","agent_conclusions","kernel_wait_context"})
                if(object&&object->count(key)&&(!original||!original->count(key)||
                    !same_transport_value(finding.at(key),before.at(key),nullptr,visits)))fields[key]=finding.at(key);
            const auto* nested=std::get_if<O>(&finding.at("result").data);
            const auto* old_result=std::get_if<O>(&get(before,"result").data);
            for(const auto* key:{"kernel_wait_context","model_candidates","hypotheses"})
                if(nested&&nested->count(key)&&(!old_result||!old_result->count(key)||
                    !same_transport_value(finding.at("result").at(key),old_result->at(key),nullptr,visits)))
                    result[key]=finding.at("result").at(key);
            findings.emplace_back(O{{"observation_id",finding.at("observation_id")},
                {"fields",std::move(fields)},{"result",std::move(result)}});
        }
        return O{{"schema","native-tool-updates/1"},{"unit_identity",outcome.at("receipt").at("unit_identity")},
            {"analysis_fingerprint",outcome.at("receipt").at("analysis_fingerprint")},
            {"analysis",std::move(summary)},{"findings",std::move(findings)},
            {"external_tools",updated.at("receipt").at("external_tools")}};
    }
    require(request.at("action").text()=="apply","unknown native tool operation");
    return apply(outcome,request.at("plan"),request.at("replies"));
}
}
