#pragma once

#include "package_identity.h"
#include "unit_operations_detail.h"

namespace perfsage::unit::operation_analysis {

// The Harmony host determines the partition in either comparison direction.
// Runtime, scheduling domain and frame-matching family stay source-local.
class AndroidComparisonGroups {
    using Case=std::pair<std::string,std::string>;
    using Key=std::pair<Case,std::string>;
    struct Population {
        I harmony=0,guest=0,android=0;
        I harmony_jank=0,guest_jank=0,android_jank=0;
        std::set<std::string> sources;
        std::string platform;
    };
    std::map<Key,Population> groups;
    std::map<Case,facts::PackageIndex> packages;
    std::map<std::pair<std::string,std::string>,std::string> operation_groups;
    std::string android_side;
    const bool split_reports;

public:
    explicit AndroidComparisonGroups(bool split):split_reports(split) {}

    void assign(const SourceSet& sources,ScopePlan& plan,const OperationBindings& bindings,
                const ControlView& control,const std::string& side) {
        const auto& directory=*plan.frames;
        android_side=side;
        const bool single_pair=sources.entries.size()==2;
        const bool one_side=std::all_of(sources.entries.begin(),sources.entries.end(),[&](const auto& entry) {
            return str(entry.descriptor,"side")==str(sources.entries.front().descriptor,"side");
        });
        // Resolve each producer once per operation. Normal callbacks are
        // required here: a valid counterpart may have no anomalous frames.
        using Producer=std::tuple<std::size_t,I,int,const OperationRecord*>;
        struct Lane {Case identity;std::string app;I frames=0;Population* group=nullptr;};
        std::map<Producer,Lane> lanes;
        std::map<std::size_t,Lane*> observations;
        std::map<std::size_t,std::size_t> associations;
        for(const auto& a:plan.metric_associations.items())
            if(!a.at("frame_index").null()&&!a.at("scope_ordinal").null())
                associations[a.at("scope_ordinal").integer()]=a.at("frame_index").integer();
        const auto lane_for=[&](std::size_t source,I tid,int family,const std::string& name,
                                const OperationRecord* op)->Lane& {
            auto [it,created]=lanes.try_emplace({source,tid,family,op});
            auto& lane=it->second;
            if(!created)return lane;
            const auto& desc=sources.entries[source].descriptor;
            lane.identity={first_string(desc,{"test_case_name","test_scene_name","test_case"}),
                           first_string(desc,{"test_case_execution_id","execution_id"})};
            lane.app=name;
            if(op) {
                if(lane.identity.first.empty())lane.identity.first=str(op->scope,"test_case_name");
                if(lane.identity.second.empty())lane.identity.second=scalar_key(get(op->scope,"test_case_execution_id"));
                const auto owner=op->frame_owners.find({std::uint8_t(family),tid});
                if(owner!=op->frame_owners.end()) {
                    if(str(owner->second,"status")=="resolved_process")lane.app=str(owner->second,"application");
                    else if(str(owner->second,"status")=="ambiguous_suffix")lane.app.clear();
                }
                const auto declared=str(op->scope,"application");
                if(facts::matches_package_comm_suffix(lane.app,declared))lane.app=declared;
            }
            if(lane.app=="main"||lane.app=="<...>")lane.app.clear();
            if(lane.app.size()>facts::package_comm_length)packages[lane.identity].add(lane.app);
            return lane;
        };
        const auto frame_lane=[&](std::size_t i)->Lane& {
            const auto& f=directory.rows[i];
            const auto bound=bindings.frame_operation_keys.find(i);
            const auto* op=bound==bindings.frame_operation_keys.end()?nullptr:&bindings.operations[bound->second];
            static const std::string empty;
            return lane_for(f.source_index,f.tid,f.frame_platform,
                f.application_code<0?empty:directory.applications[f.application_code],op);
        };
        for(std::size_t i=0;i<directory.rows.size();++i) {
            if((i&4095u)==0)check_cancelled(control);
            if(directory.rows[i].source_call>=0)++frame_lane(i).frames;
        }
        for(auto& s:plan.scopes) {
            if(observation_metric_kind(s.observation)!="jank")continue;
            const auto& scope=*observation_scope(s.observation);
            const auto found=associations.find(s.ordinal);
            auto& lane=found!=associations.end()?frame_lane(found->second):
                lane_for(s.source_index,s.tid,str(scope,"report_platform")=="harmony"?2:1,
                         str(scope,"application"),nullptr);
            observations.emplace(s.ordinal,&lane);
        }
        for(auto& [producer,lane]:lanes) {
            const auto& [source,tid,family,op]=producer;
            const auto& desc=sources.entries[source].descriptor;
            lane.app=packages[lane.identity].resolve(lane.app);
            auto& group=groups[{lane.identity,lane.app}];
            lane.group=&group;
            group.sources.insert(str(desc,"source_id"));
            if(str(desc,"side")==android_side)group.android+=lane.frames;
            else if(family==2)group.harmony+=lane.frames;
            else if(str(desc.at("application_platform_detection"),"android_application_environment")=="guest")
                group.guest+=lane.frames;
        }
        I harmony=0,guest=0,unassigned=0;
        for(auto& [key,g]:groups) {
            const auto& [identity,app]=key;
            const bool known=!app.empty()&&(!identity.first.empty()||single_pair);
            g.platform=known&&g.android&&(bool(g.harmony)!=bool(g.guest))?
                (g.harmony?"harmony":"guest"):"unassigned";
            harmony+=g.harmony;
            guest+=g.guest;
            if(g.platform=="harmony")harmony+=g.android;
            else if(g.platform=="guest")guest+=g.android;
            else unassigned+=g.android;
            auto [it,added]=operation_groups.emplace(std::make_pair(identity.first,app),g.platform);
            if(!added&&it->second!=g.platform)it->second="unassigned";
        }
        for(const auto& [ordinal,lane]:observations) {
            auto& s=plan.scopes[ordinal];
            auto& metric=s.observation["metric"];
            auto& g=*lane->group;
            const auto role=str(sources.entries[s.source_index].descriptor,"side");
            auto& scope=metric["scope"];
            (role==android_side?g.android_jank:str(scope,"report_platform")=="harmony"?
                g.harmony_jank:g.guest_jank)+=metric.at("count").integer(1);
            if(split_reports&&role==android_side)scope["report_platform"]=g.platform;
            if(g.platform!="guest")scope["frame_comparison_basis"]=g.platform=="harmony"?
                "business_step_only":"no_application_correspondence";
            const auto index=s.observation.at("metric_index").integer(-1);
            if(index>=0) {
                auto& recorded=plan.metrics.items()[index]["scope"];
                if(split_reports)recorded["report_platform"]=scope.at("report_platform");
                if(g.platform!="guest")recorded["frame_comparison_basis"]=scope.at("frame_comparison_basis");
            }
        }
        A coverage;
        for(const auto& [key,g]:groups) {
            const auto& [identity,app]=key;
            const auto status=g.platform!="unassigned"?"paired":
                one_side?"missing_execution":
                app.empty()?"unknown_application":identity.first.empty()&&!single_pair?"unknown_case":
                g.harmony&&g.guest?"ambiguous_platform":!g.android?"missing_android":"missing_host_application";
            const auto host_jank=g.harmony_jank+g.guest_jank;
            coverage.emplace_back(O{{"test_case_name",identity.first},{"test_case_execution_id",identity.second},
                {"application",app},{"status",status},{"report_platform",g.platform},{"android_side",android_side},
                {"harmony_frames",g.harmony},{"guest_frames",g.guest},{"android_frames",g.android},
                {"harmony_count",g.harmony_jank},{"guest_count",g.guest_jank},{"android_count",g.android_jank},
                {"target_count",android_side=="target"?g.android_jank:host_jank},
                {"baseline_count",android_side=="baseline"?g.android_jank:host_jank},
                {"source_ids",A(g.sources.begin(),g.sources.end())}});
        }
        plan.frame_inventory["android_comparison_groups"]=std::move(coverage);
        if(split_reports)plan.frame_inventory["detected_frame_counts_by_platform"]=O{
            {"harmony",harmony},{"guest",guest},{"unassigned",unassigned}};
    }

    void project(V& rows) const {
        if(!split_reports||groups.empty())return;
        for(auto& row:rows.items())if(str(row,"side")==android_side||
                (str(row,"side").empty()&&str(row,"platform")=="aosp")) {
            const auto found=operation_groups.find({first_string(row,{"test_scene_name","test_case_name"}),
                first_string(row,{"app_name","application"})});
            row["report_platform"]=found==operation_groups.end()?"unassigned":found->second;
        }
    }

    // Matching the business step does not create a physical frame pair.
    // The operation catalogue already normalizes the business action. Do not
    // substitute a similar callback, a nearby step or a similarly named app.
    void bind_progress(V& profiles) const {
        using Step=std::tuple<std::string,std::string,std::string,std::string,std::string>;
        std::map<Step,std::array<std::vector<V*>,2>> steps;
        for(auto& row:profiles.items()) {
            if(str(row,"report_platform")!="harmony")continue;
            const auto app=str(row,"app_name"),scene=str(row,"test_scene_name");
            const auto execution=str(row,"execution_id"),index=str(row,"operation_index");
            const auto action=str(row,"atom_scene_operation");
            row["business_correspondence"]="unconfirmed";
            if(app.empty()||scene.empty()||execution.empty()||index.empty()||action.empty()||
               !row.at("identity_conflict").null())continue;
            steps[{scene,execution,app,index,action}][str(row,"side")=="baseline"].push_back(&row);
        }
        for(auto& [key,sides]:steps) {
            if(sides[0].size()!=1||sides[1].size()!=1)continue;
            for(int side=0;side<2;++side) {
                auto& row=*sides[side].front();
                row["business_correspondence"]="same_execution_step_and_action";
                row["peer_source_id"]=sides[1-side].front()->at("source_id");
            }
        }
    }
};
}
