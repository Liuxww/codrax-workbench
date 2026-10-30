#include "unit_frame_matching.h"
#include "unit_json.h"

namespace perfsage::unit::operation_analysis {
V execute_standalone_frame_matching(const V& request,const ControlView& control) {
    const auto& manifest=request.at("manifest");
    V config=manifest.at("config");
    // Identical compact acquisition to production's pre-hydration matching.
    config["_frame_catalogue_only"]=I(1);
    if(str(config.at("jank_detection"),"mode")=="external")
        config["jank_detection"]["mode"]="frame_duration";
    V input=manifest;input["kind"]="trace";input["metrics"]=A{};
    input["baseline_frame_preference"]="longer";
    auto sources=load_sources(manifest.at("sources"),request.at("input_assets"),config,control);
    auto plan=plan_scopes(sources,input,config,control);
    // Only caller-supplied anomalies select results. Neighbour and baseline
    // populations remain the complete ordinary frame directory.
    plan.scopes.clear();
    A results;std::vector<std::optional<std::size_t>> scopes;
    using Locator=std::tuple<std::string,I,I,I>;
    std::map<Locator,std::vector<std::size_t>> directory;
    std::vector<std::size_t> selected_frames;
    if(plan.frames)for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        const auto& f=plan.frames->rows[i];const auto& source=sources.entries.at(f.source_index).descriptor;
        if(str(source,"side")=="target")
            directory[{str(source,"source_id"),f.frame_identity,f.start_ns,f.end_ns}].push_back(i);
    }
    std::set<std::pair<std::string,I>> keys;
    const auto* rows=array(get(request,"target_janks"));
    if(!rows)throw std::invalid_argument("target_janks must be an array");
    for(const auto& row:*rows) {
        check_cancelled(control);
        const auto sid=str(row,"source_id");
        const auto id=int_at(row,"frame_id"),start=int_at(row,"start_ns"),end=int_at(row,"end_ns");
        if(sid.empty()||!id||!start||!end||*id<0||*start<0||*end<=*start)
            throw std::invalid_argument("target_janks: invalid source/frame/half-open nanosecond interval");
        if(!keys.emplace(sid,*id).second)throw std::invalid_argument("duplicate target source + frame ID");
        V result=O{{"target",row},{"baseline",V()},{"status","unmatched"},{"reason","target_frame_not_located"}};
        const auto located=directory.find({sid,*id,*start,*end});
        static const std::vector<std::size_t> empty;
        const auto& found=located==directory.end()?empty:located->second;
        std::optional<std::size_t> selected;
        if(found.size()==1) {
            const auto& f=plan.frames->rows[found.front()];
            ScopeDescriptor scope;scope.ordinal=plan.scopes.size();scope.source_index=f.source_index;
            scope.tid=f.tid;scope.start_ns=f.start_ns;scope.end_ns=f.end_ns;scope.purpose="jank";
            scope.frame_links.push_back({f.tid,f.frame_identity,f.start_ns,f.end_ns,"application"});
            scope.observation=O{{"observation_id",stable_integer_identity("standalone-jank",A{sid,*id,*start,*end})},
                {"source_id",sid},{"side","target"},{"metric_kind","jank"},{"frame_identity",*id},
                {"thread_id",f.tid},{"start_ns",*start},{"end_ns",*end},{"count",1},{"scope",O{}}};
            selected=plan.scopes.size();plan.scopes.push_back(std::move(scope));
            selected_frames.push_back(found.front());
        } else if(found.size()>1)result["reason"]="target_frame_ambiguous";
        scopes.push_back(selected);results.push_back(std::move(result));
    }
    const auto operations=bind_jank_operations(sources,plan,input,control);
    // Preserve production operation identities in selected observation scopes.
    for(std::size_t s=0;s<plan.scopes.size();++s) {
        auto& scope=plan.scopes[s];
        const auto op=operations.frame_operation_keys.find(selected_frames[s]);
        if(op!=operations.frame_operation_keys.end())scope.observation["scope"]=operations.operations.at(op->second).scope;
    }
    auto matches=plan_frame_matches(sources,plan,operations,input,control);
    for(std::size_t i=0;i<results.size();++i)if(scopes[i]) {
        const auto match=matches.by_target_scope.find(*scopes[i]);
        if(match==matches.by_target_scope.end())continue;
        auto& result=results[i];result["match"]=match->second;result["status"]=match->second.at("status");
        result["operation_binding"]=operations.alignment_reason(selected_frames[*scopes[i]]);
        result["reason"]=match->second.at("reason");
        const auto reference=str(match->second,"baseline_observation_id");
        for(const auto& ref:matches.references)if(!reference.empty()&&str(ref.identity,"observation_id")==reference) {
            const auto& source=sources.entries.at(ref.source_index).descriptor;
            result["baseline"]=O{{"trace_path",source.at("path")},{"frame_id",ref.identity.at("frame_identity")},
                {"start_ns",ref.identity.at("start_ns")},{"end_ns",ref.identity.at("end_ns")}};
            break;
        }
    }
    return O{{"schema","codrax-standalone-frame-matches/1"},{"rows",std::move(results)},
        {"frame_matching",std::move(matches.document)},{"source_diagnostics",plan.diagnostics}};
}
}
