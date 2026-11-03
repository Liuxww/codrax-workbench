#include "unit_frame_matching.h"
#include "unit_json.h"
#include "unit_jank_features.h"
#include <limits>

namespace perfsage::unit::operation_analysis {
namespace {
// Project the shared planner's decision; do not reimplement its priority rules.
V frame_window_projection(const ScopePlan& plan,std::size_t index) {
    const auto& frame=plan.frames->rows.at(index);
    const auto found=plan.frames->aosp_windows.find(index);
    const bool aosp=frame.frame_platform==1;
    const bool available=!aosp||found!=plan.frames->aosp_windows.end();
    const I start=!aosp?frame.start_ns:available?found->second.start_ns:0;
    const char* source=!aosp?"actual_frame":!available?"unavailable":
        found->second.basis==AospFrameWindowBasis::jank_counter?"jank_frames":
        found->second.basis==AospFrameWindowBasis::on_vsync?"on_vsync":"previous_do_frame_end";
    return O{{"window",O{{"start_ns",available?V(start):V()},{"end_ns",frame.end_ns},
                         {"status",available?"available":"unavailable"}}},
        {"features",O{{"actual_duration_ns",frame.end_ns-frame.start_ns},
            {"frame_duration_ns",available?V(frame.end_ns-start):V()},
            {"matching_duration_ns",available?V(frame.end_ns-start):V()},
            {"duration_source",source},{"jank_frames",aosp&&available&&found->second.jank_frames>=0?V(found->second.jank_frames):V()},
            {"is_jank",frame.detection_state==1}}}};
}
using Locator=std::tuple<std::string,I,I>;
using FrameIndex=std::map<Locator,std::vector<std::size_t>>;
constexpr const char* thread_policy="target_input_tid_baseline_exact_thread_name/2";
std::string thread_role(const std::string& name,std::uint8_t kind) {
    return name+"\x1f"+std::to_string(kind);
}
void verify_acquisition(const SourceSet& sources,const char* phase) {
    for(const auto& source:sources.entries)if(!source.store)
        throw std::runtime_error(std::string(phase)+" failed for "+str(source.descriptor,"source_id")+": "+str(source.descriptor,"error"));
}
FrameIndex index_targets(const SourceSet& sources,const ScopePlan& plan) {
    FrameIndex directory;
    if(plan.frames)for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        const auto& f=plan.frames->rows[i];const auto& source=sources.entries.at(f.source_index).descriptor;
        if(str(source,"side")=="target")directory[{str(source,"source_id"),f.tid,f.frame_identity}].push_back(i);
    }
    return directory;
}
// Excel timestamps are estimates. IDs identify candidates; only the nearest
// start disambiguates reused IDs. Equal-distance candidates remain ambiguous.
std::optional<std::size_t> locate_target(const std::vector<std::size_t>& candidates,const ScopePlan& plan,I hint) {
    std::optional<std::size_t> best;std::uint64_t distance=0;bool tied=false;
    for(const auto index:candidates) {
        const auto start=plan.frames->rows[index].start_ns;
        const auto delta=start>=hint?std::uint64_t(start)-std::uint64_t(hint):std::uint64_t(hint)-std::uint64_t(start);
        if(!best||delta<distance){best=index;distance=delta;tied=false;}
        else if(delta==distance)tied=true;
    }
    return tied?std::nullopt:best;
}
V result_document(A results,V matching,V diagnostics) {
    matching["baseline_frame_preference"]="longer";
    matching["thread_selection_policy"]=thread_policy;
    matching["target_time_policy"]="source_tid_frame_id_nearest_start_canonical_frame_window/2";
    matching["target_feature_policy"]="trace_counter_onvsync_previous_end/3";
    matching["matching_priority_policy"]="key_event_first_near_1s_then_longest/1";
    return O{{"schema","codrax-standalone-frame-matches/1"},{"rows",std::move(results)},
        {"frame_matching",std::move(matching)},{"source_diagnostics",std::move(diagnostics)}};
}
}
V execute_standalone_frame_matching(const V& request,const ControlView& control) {
    const auto& manifest=request.at("manifest");V config=manifest.at("config");
    config["_frame_catalogue_only"]=I(1);config["_frame_matching_phase"]=I(1);
    if(str(config.at("jank_detection"),"mode")=="external")config["jank_detection"]["mode"]="frame_duration";
    V input=manifest;input["kind"]="trace";input["metrics"]=A{};
    input["baseline_frame_preference"]="longer";input["frame_thread_name_matching"]=true;
    input["_frame_matching_all_targets"]=true;input["_event_priority_longest_fallback"]=true;
    const auto* rows=array(get(request,"target_janks"));
    if(!rows)throw std::invalid_argument("target_janks must be an array");
    A results;std::set<std::pair<std::string,I>> keys;
    for(const auto& row:*rows) {
        const auto sid=str(row,"source_id");const auto tid=int_at(row,"thread_id"),id=int_at(row,"frame_id"),start=int_at(row,"start_ns"),end=int_at(row,"end_ns");
        if(sid.empty()||!tid||*tid<0||!id||!start||!end||*id<0||*start<0||*end<=*start)
            throw std::invalid_argument("target_janks: invalid source/thread/frame/half-open nanosecond interval");
        if(!keys.emplace(sid,*id).second)throw std::invalid_argument("duplicate target source + frame ID");
        results.emplace_back(O{{"target",row},{"baseline",V()},{"status","unmatched"},{"reason","target_frame_not_located"}});
    }
    // Identity acquisition retains only frame boundaries, without estimated-time admission.
    config["_frame_matching_ranges"]=O{};
    V matching_ranges=O{};
    config["_frame_matching_tids"]=O{};
    for(const auto& row:*rows) {
        auto& tids=config["_frame_matching_tids"][str(row,"source_id")];
        if(tids.null())tids=A{};
        tids.push(*int_at(row,"thread_id"));
    }
    V filtered_sources=A{};V thread_ids=O{};A identity_audit;
    std::vector<std::string> target_names(rows->size());
    std::vector<std::uint8_t> target_kinds(rows->size());
    std::vector<std::optional<std::tuple<I,I,I>>> target_bounds(rows->size());
    // Resolve targets first; baseline then retains frame boundaries only on
    // matching names. Non-frame workers with the same name are not candidates.
    {
        A target_sources,baseline_sources;
        for(const auto& source:manifest.at("sources").items())
            (str(source,"side")=="target"?target_sources:baseline_sources).push_back(source);
        auto identities=load_sources(target_sources,request.at("input_assets"),config,control);
        verify_acquisition(identities,"matching identity acquisition");
        auto identity_plan=plan_scopes(identities,input,config,control);
        const auto directory=index_targets(identities,identity_plan);
        const auto target_operations=bind_jank_operations(identities,identity_plan,input,control);
        std::map<std::string,std::set<I>> selected;
        std::map<std::string,std::vector<std::pair<std::string,I>>> by_name;
        std::set<std::string> required_names,required_roles,ambiguous_names,required_operations;
        for(std::size_t i=0;i<rows->size();++i) {
            check_cancelled(control);const auto& row=(*rows)[i];
            const auto found=directory.find({str(row,"source_id"),*int_at(row,"thread_id"),*int_at(row,"frame_id")});
            if(found==directory.end())continue;
            const auto located=locate_target(found->second,identity_plan,*int_at(row,"start_ns"));
            if(!located){results[i]["reason"]="target_frame_ambiguous";continue;}
            const auto operation=target_operations.operation_key(*located);
            if(operation.empty()){results[i]["reason"]="target_operation_not_found";continue;}
            const auto& frame=identity_plan.frames->rows[*located];
            target_bounds[i]=std::make_tuple(frame.tid,frame.start_ns,frame.end_ns);
            results[i]["resolved_target_frame"]=O{{"frame_id",frame.frame_identity},{"thread_id",frame.tid},
                {"start_ns",frame.start_ns},{"end_ns",frame.end_ns}};
            results[i]["target_window"]=O{{"start_ns",std::min(*int_at(row,"start_ns"),frame.start_ns)},
                {"end_ns",std::max(*int_at(row,"end_ns"),frame.end_ns)}};
            const auto source=identities.acquire(frame.source_index);
            const auto* name=source.store?source.store->thread_name(frame.tid):nullptr;
            if(!name||name->empty()||*name=="<...>"){results[i]["reason"]="target_thread_name_unavailable";continue;}
            required_operations.insert(operation);target_kinds[i]=frame.frame_platform;
            required_roles.insert(thread_role(*name,frame.frame_platform));
            target_names[i]=*name;required_names.insert(*name);selected[str(row,"source_id")].insert(frame.tid);
            results[i]["target_thread"]=O{{"thread_id",frame.tid},{"thread_name",*name}};
        }
        if(required_names.empty())return result_document(std::move(results),O{},O{});
        V baseline_config=config;baseline_config["_frame_matching_phase"]=I(2);A wanted_names;
        for(const auto& name:required_names)wanted_names.emplace_back(name);
        baseline_config["_frame_matching_names"]=std::move(wanted_names);
        auto baseline_identities=load_sources(baseline_sources,request.at("input_assets"),baseline_config,control);
        verify_acquisition(baseline_identities,"baseline frame identity acquisition");
        for(auto& source:baseline_identities.entries)identities.entries.push_back(std::move(source));
        identity_plan=plan_scopes(identities,input,config,control);
        const auto operation_bindings=bind_jank_operations(identities,identity_plan,input,control);
        std::map<std::string,std::vector<std::pair<I,I>>> ranges;
        for(const auto& operation:operation_bindings.operations)if(required_operations.count(operation.identity)&&operation.start_ns&&operation.end_ns) {
            const auto sid=str(identities.entries.at(operation.source_index).descriptor,"source_id");
            ranges[sid].emplace_back(std::max<I>(0,*operation.start_ns-1000000000),*operation.end_ns);
        }
        // Preserve the requested union even when the estimate extends outside
        // the operation. Baseline acquisition still uses operation windows.
        for(std::size_t i=0;i<rows->size();++i)if(!target_names[i].empty()) {
            const auto& window=results[i].at("target_window");
            ranges[str((*rows)[i],"source_id")].emplace_back(
                std::max<I>(0,*int_at(window,"start_ns")-1000000000),*int_at(window,"end_ns"));
        }
        for(auto& source:ranges) {
            auto& values=source.second;std::sort(values.begin(),values.end());std::vector<std::pair<I,I>> merged;
            for(const auto& range:values) {
                if(merged.empty()||merged.back().second<range.first)merged.push_back(range);
                else merged.back().second=std::max(merged.back().second,range.second);
            }
            A windows;for(const auto& range:merged)windows.emplace_back(A{range.first,range.second});
            matching_ranges[source.first]=std::move(windows);
        }
        for(std::size_t s=0;s<identities.entries.size();++s) {
            const auto source=identities.acquire(s);if(str(source.descriptor,"side")!="baseline"||!source.store)continue;
            std::map<std::string,std::set<I>> candidates;
            if(identity_plan.frames)for(std::size_t f=0;f<identity_plan.frames->rows.size();++f) {
                const auto& frame=identity_plan.frames->rows[f];if(frame.source_index!=s)continue;
                const auto* name=source.store->thread_name(frame.tid);if(!name)continue;
                const auto role=thread_role(*name,frame.frame_platform);
                if(required_roles.count(role)&&required_operations.count(operation_bindings.operation_key(f)))
                    candidates[role].insert(frame.tid);
            }
            for(const auto& group:candidates) {
                if(group.second.size()!=1){ambiguous_names.insert(group.first);continue;}
                by_name[group.first].push_back({str(source.descriptor,"source_id"),*group.second.begin()});
            }
        }
        for(std::size_t i=0;i<target_names.size();++i)if(!target_names[i].empty()) {
            const auto name=thread_role(target_names[i],target_kinds[i]);
            if(ambiguous_names.count(name)||!by_name.count(name)) {
                results[i]["reason"]=ambiguous_names.count(name)?"baseline_thread_name_ambiguous":"baseline_thread_name_not_found";
                selected[str((*rows)[i],"source_id")].erase(*int_at(results[i].at("target_thread"),"thread_id"));
                target_names[i].clear();
            }
        }
        for(const auto& name:required_roles)if(!ambiguous_names.count(name))
            for(const auto& source:by_name[name])selected[source.first].insert(source.second);
        for(std::size_t s=0;s<identities.entries.size();++s) {
            const auto source=identities.acquire(s);const auto sid=str(source.descriptor,"source_id");
            if(!selected.count(sid)||selected.at(sid).empty()||!ranges.count(sid))continue;
            filtered_sources.push(source.descriptor);A tids;for(const auto tid:selected.at(sid))tids.emplace_back(tid);
            thread_ids[sid]=std::move(tids);
            identity_audit.emplace_back(O{{"source_id",sid},{"side",source.descriptor.at("side")},
                {"acquisition",source.diagnostics.at("matching_acquisition")}});
        }
    } // Release identity-only storage before selected-thread acquisition.
    if(std::none_of(target_names.begin(),target_names.end(),[](const auto& name){return !name.empty();}))
        return result_document(std::move(results),O{{"matching_acquisition",std::move(identity_audit)}},O{});
    config["_frame_matching_phase"]=I(3);config["_frame_matching_tids"]=std::move(thread_ids);
    config["_frame_matching_ranges"]=std::move(matching_ranges);
    input["sources"]=filtered_sources;
    auto sources=load_sources(filtered_sources,request.at("input_assets"),config,control);
    verify_acquisition(sources,"selected-thread acquisition");
    auto plan=plan_scopes(sources,input,config,control);plan.scopes.clear();
    const auto directory=index_targets(sources,plan);
    std::vector<std::optional<std::size_t>> scopes(rows->size());std::vector<std::size_t> selected_frames;
    for(std::size_t i=0;i<rows->size();++i)if(!target_names[i].empty()) {
        const auto& row=(*rows)[i];const auto sid=str(row,"source_id");
        const auto id=*int_at(row,"frame_id");
        const auto& window=results[i].at("target_window");
        const auto start=*int_at(window,"start_ns"),end=*int_at(window,"end_ns");
        const auto found=directory.find({sid,*int_at(row,"thread_id"),id});if(found==directory.end())continue;
        std::optional<std::size_t> located;
        for(const auto candidate:found->second) {
            const auto& frame=plan.frames->rows[candidate];
            if(std::make_tuple(frame.tid,frame.start_ns,frame.end_ns)==*target_bounds[i]){located=candidate;break;}
        }
        if(!located)continue;
        const auto& f=plan.frames->rows[*located];ScopeDescriptor scope;
        scope.ordinal=plan.scopes.size();scope.source_index=f.source_index;scope.tid=f.tid;
        scope.start_ns=start;scope.end_ns=end;scope.purpose="jank";
        scope.frame_links.push_back({f.tid,f.frame_identity,f.start_ns,f.end_ns,"application"});
        scope.observation=O{{"observation_id",stable_integer_identity("standalone-jank",A{sid,id,start,end})},
            {"source_id",sid},{"side","target"},{"metric_kind","jank"},{"frame_identity",id},
            {"thread_id",f.tid},{"start_ns",start},{"end_ns",end},{"count",1},{"scope",O{}}};
        const auto projection=frame_window_projection(plan,*located);
        results[i]["target_window"]=projection.at("window");
        if(const auto window_start=int_at(projection.at("window"),"start_ns")) {
            scope.start_ns=*window_start;scope.end_ns=f.end_ns;
            scope.observation["start_ns"]=scope.start_ns;scope.observation["end_ns"]=scope.end_ns;
        }
        scopes[i]=plan.scopes.size();plan.scopes.push_back(std::move(scope));selected_frames.push_back(*located);
    }
    // Project only shared marker facts from the selected-thread flat stores.
    const auto jank_features=trace_frame_jank_features(sources,config.at("jank_detection"),control);
    input["_trace_jank_duration_features"]=jank_features;
    std::map<std::tuple<std::string,I,I,I,I>,const V*> feature_index;
    for(const auto& feature:jank_features.items())feature_index.emplace(std::make_tuple(str(feature,"source_id"),
        *int_at(feature,"thread_id"),*int_at(feature,"frame_id"),*int_at(feature,"frame_start_ns"),*int_at(feature,"frame_end_ns")),&feature);
    for(std::size_t i=0;i<results.size();++i)if(scopes[i]) {
        const auto& frame=plan.frames->rows[selected_frames[*scopes[i]]];
        V features=frame_window_projection(plan,selected_frames[*scopes[i]]).at("features");
        const auto feature=feature_index.find({str((*rows)[i],"source_id"),frame.tid,frame.frame_identity,frame.start_ns,frame.end_ns});
        if(frame.frame_platform==1&&feature!=feature_index.end())
            for(const auto& field:*object(feature->second))if(field.first!="source_id")features[field.first]=field.second;
        results[i]["target_features"]=std::move(features);
    }
    const auto operations=bind_jank_operations(sources,plan,input,control);
    for(std::size_t s=0;s<plan.scopes.size();++s) {
        const auto op=operations.frame_operation_keys.find(selected_frames[s]);
        if(op!=operations.frame_operation_keys.end())plan.scopes[s].observation["scope"]=operations.operations.at(op->second).scope;
    }
    auto matches=plan_frame_matches(sources,plan,operations,input,control);
    for(std::size_t i=0;i<results.size();++i)if(scopes[i]) {
        const auto match=matches.by_target_scope.find(*scopes[i]);if(match==matches.by_target_scope.end())continue;
        auto& result=results[i];result["match"]=match->second;result["status"]=match->second.at("status");
        result["operation_binding"]=operations.alignment_reason(selected_frames[*scopes[i]]);result["reason"]=match->second.at("reason");
        const auto reference=str(match->second,"baseline_observation_id");
        for(const auto& ref:matches.references)if(!reference.empty()&&str(ref.identity,"observation_id")==reference) {
            const auto& source=sources.entries.at(ref.source_index).descriptor;
            const auto index=std::size_t(*int_at(ref.identity,"frame_directory_index"));
            const auto& frame=plan.frames->rows.at(index);
            const auto projection=frame_window_projection(plan,index);
            result["baseline"]=O{{"trace_path",source.at("path")},{"frame_id",ref.identity.at("frame_identity")},
                {"start_ns",projection.at("window").at("start_ns")},{"end_ns",frame.end_ns},
                {"window_status",projection.at("window").at("status")},
                {"do_frame_start_ns",frame.start_ns},{"do_frame_end_ns",frame.end_ns}};
            V features=projection.at("features");
            const auto feature=feature_index.find({str(source,"source_id"),frame.tid,
                frame.frame_identity,frame.start_ns,frame.end_ns});
            if(frame.frame_platform==1&&feature!=feature_index.end())
                for(const auto& field:*object(feature->second))if(field.first!="source_id")features[field.first]=field.second;
            result["baseline_features"]=std::move(features);break;
        }
    }
    A acquisition;for(std::size_t s=0;s<sources.entries.size();++s) {
        const auto source=sources.acquire(s);acquisition.emplace_back(O{{"source_id",source.descriptor.at("source_id")},
            {"side",source.descriptor.at("side")},{"acquisition",source.diagnostics.at("matching_acquisition")}});
    }
    matches.document["matching_acquisition"]=std::move(acquisition);
    matches.document["identity_acquisition"]=std::move(identity_audit);
    return result_document(std::move(results),std::move(matches.document),plan.diagnostics);
}
}
