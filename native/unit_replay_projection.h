#pragma once
#include "unit_operation_timeline.h"
#include "unit_operations_detail.h"
#include "package_identity.h"

// Presentation only. Reuse the catalogue lease and the common operation clock.
// No source is reopened at publication time, including historical checkpoints.
namespace perfsage::unit::user_replay {
using facts::Array;
using facts::Object;
inline Value project(const SourceSet& sources,const Value& profiles,
                     const operation_analysis::OperationBindings& bindings,const ControlView& control,
                     const Value* matching=nullptr) {
    // A physical clock can participate in multiple comparisons. A replay
    // without a selected peer must not borrow an arbitrary peer's cuts.
    using Clock=std::tuple<std::string,std::string,I,I,I>;
    const auto clock=[](const std::string& side,const Value& row) {
        return Clock{side,row.at("source_id").text(),row.at("thread_id").integer(),
                     row.at("start_ns").integer(),row.at("end_ns").integer()};
    };
    std::map<Clock,const Value*> aligned;
    std::map<Clock,Value> extra;
    std::set<Clock> profiled;
    for(const auto& row:profiles.items())profiled.insert(clock(row.at("side").text(),row));
    if(matching&&!matching->null()&&!matching->at("operation_alignment").null())
        for(const auto& pair:matching->at("operation_alignment").items()) {
            if(pair.at("target").null()||pair.at("baseline").null())continue;
            for(const auto* side:{"target","baseline"}) {
                const auto& lane=pair.at(side);
                if(lane.at("stages").items().empty())continue;
                const auto key=clock(side,lane);
                const auto [it,inserted]=aligned.emplace(key,&lane);
                if(!inserted) {
                    it->second=nullptr;
                    extra.erase(key);
                    continue;
                }
                // A system UI main thread may be excluded from application
                // statistics. Project its measured clock without changing counts.
                if(profiled.count(key)||!std::get<bool>(lane.at("main").data)||lane.at("first_ns").null())continue;
                Value row=Object{{"side",side},{"first_frame_ns",lane.at("first_ns")}};
                for(const auto* field:{"source_id","thread_id","start_ns","end_ns"})row[field]=lane.at(field);
                for(const auto* field:{"platform","test_scene_name","app_name","atom_scene_operation","execution_id"})
                    row[field]=pair.at(field);
                extra.emplace(key,std::move(row));
            }
        }
    std::map<std::string,std::size_t> index;
    for(std::size_t i=0;i<sources.entries.size();++i)
        index.emplace(sources.entries[i].descriptor.at("source_id").text(),i);
    std::vector<const Value*> tracks;
    for(const auto& row:profiles.items())tracks.push_back(&row);
    for(const auto& entry:extra)tracks.push_back(&entry.second);
    // A catalogue interval can have input and compositor activity without an
    // application frame. Never assign it a drawing thread or borrow a peer.
    using Interval=std::tuple<std::string,std::string,I,I>;
    std::set<Interval> covered;
    for(const auto* row:tracks)
        covered.emplace(row->at("side").text(),row->at("source_id").text(),
                        row->at("start_ns").integer(),row->at("end_ns").integer());
    Array missing;
    for(const auto& op:bindings.operations) {
        using namespace operation_analysis;
        if(op.status!="observed"||!op.start_ns||!op.end_ns||
           !covered.emplace(op.side,op.source_id,*op.start_ns,*op.end_ns).second)continue;
        const auto& desc=sources.entries[op.source_index].descriptor;
        auto platform=first_string(desc,{"analysis_platform","platform","frame_platform"});
        if(platform=="openharmony")platform="harmony";
        if(platform=="aosp")platform="android";
        if(platform!="harmony"&&platform!="android"&&platform!="guest")continue;
        const auto& scope=op.scope;
        missing.emplace_back(Object{{"source_id",op.source_id},{"side",op.side},{"platform",platform},
            {"report_platform",desc.at("auto_frame_groups").integer()?platform:""},
            {"start_ns",*op.start_ns},{"end_ns",*op.end_ns},
            {"test_scene_name",first_string(scope,{"test_case_name","test_scene_name","test_case","case_name"})},
            {"app_name",first_string(scope,{"application","application_name","app_name","app"})},
            {"atom_scene_operation",first_string(scope,{"operation_name","atom_scene_operation","operation"})},
            {"operation_index",scalar_key(get(scope,"operation_index"))},
            {"execution_id",scalar_key(get(scope,"test_case_execution_id"))}});
    }
    for(const auto& row:missing)tracks.push_back(&row);
    Array result;
    for(const auto* profile:tracks) {
        const auto& row=*profile;
        timeline::check(control);
        const auto sid=row.at("source_id").text();
        const auto pos=index.at(sid);
        const auto lease=sources.acquire(pos);
        if(!lease.store)continue;
        const auto& source=sources.entries[pos].descriptor;
        const I start=row.at("start_ns").integer(),end=row.at("end_ns").integer();
        const I tid=row.at("thread_id").integer(),first=row.at("first_frame_ns").integer();
        const bool system=row.at("thread_id").null();
        if(start<0||end<=start||(!system&&tid<=0))continue;
        const auto& calls=lease.store->function_rows(tid);
        auto call=std::lower_bound(calls.begin(),calls.end(),first,
            [](const auto& c,I t){return c.start()<t;});
        // Marker PID in an Android guest differs from the kernel TID.
        const bool harmony=row.at("platform").text()=="harmony";
        const auto declared=source.at("analysis_platform").text().empty()?
            source.at("platform").text():source.at("analysis_platform").text();
        const bool guest=declared=="guest"||(!harmony&&declared!="android"&&declared!="aosp"&&
            row.at("platform").text()=="guest");
        const std::string layer=harmony?"harmony":guest?"guest":"android";
        const std::string platform=guest?"guest":layer;
        I pid=0;
        for(;!system&&call!=calls.end()&&call->start()==first;++call) {
            const std::string_view name=call->name();
            if(harmony?name.find("ReceiveVsync")!=name.npos:name.find("doFrame")!=name.npos) {
                pid=call->pid;break;
            }
        }
        Object owners;
        if(pid>0)owners[guest&&harmony?"host":layer]=pid;
        const auto side=row.at("side").text()=="baseline"?"baseline":"target";
        const auto observed=row.at("observed_application").text();
        const auto declared_app=row.at("app_name").text();
        const bool conflict=!row.at("identity_conflict").null();
        const bool child=observed.find(':')!=observed.npos&&(facts::private_comm(observed)||facts::process_label(observed));
        const auto app=conflict?std::string():child||facts::matches_package_comm_suffix(declared_app,observed)?observed:declared_app;
        Value query=Object{{"origin_ns",start},{"operation_end_ns",end},{"drawing_tid",tid},
            {"marker_pids",std::move(owners)},{"side",side},{"application",app},{"framework_package",row.at("framework_startup").null()?Value():row.at("framework_startup").at("application")},{"replay_interactions",1}};
        if(!conflict&&!row.at("resolved_process").null())query["framework_package"]=row.at("resolved_process");
        // Look back for the launch gesture without moving the operation clock.
        // Only a matching package launch or a contact crossing zero admits pre-roll.
        const I observe=!system&&(guest||harmony)?std::max<I>(0,start-4000000000LL):start;
        const auto lane=aligned.find(clock(side,row));
        const auto* track=system||lane==aligned.end()?nullptr:lane->second;
        auto raw=timeline::scan(*lease.store,Object{{"source_id",sid},{"platform",platform}},query,observe,end,control,track);
        const auto& events=raw.at("events").items();
        if(system&&raw.at("gestures").items().empty()&&
           std::none_of(events.begin(),events.end(),[](const auto& e){
               const auto kind=e.at("kind").text();
               return kind=="system_interaction"||kind=="animation_start"||kind=="launch_from_icon"||
                      kind=="input_dispatch"||kind=="input_notify"||kind=="input_focus";
           }))continue;
        I launch=0,prelude=0;
        const auto resolved=raw.at("resolved_application").text();
        for(const auto& e:events) {
            const I offset=e.at("offset_ns").integer();
            if(offset>=0)break;
            if(e.at("kind").text()!="launch_from_icon")continue;
            const auto package=e.at("params").at("package").text();
            launch=(!resolved.empty()&&resolved==package)?offset:0;
        }
        prelude=launch;
        Array signals,contacts;
        std::string frames;
        for(const auto& frame:raw.at("frames").items()) {
            if(frame.at("offset_us").null())continue;
            const auto& e=events.at(frame.at("event_id").integer());
            frames+=std::to_string(frame.at("offset_us").integer())+","+
                std::to_string((e.at("end_ns").integer()-e.at("timestamp_ns").integer())/1000)+";";
        }
        for(const auto& g:raw.at("gestures").items()) {
            const auto& ids=g.at("event_ids").items();
            const I down=events.at(ids.front().integer()).at("offset_ns").integer();
            const I last=events.at(ids.back().integer()).at("offset_ns").integer();
            if(last<0&&!(launch&&last<=launch&&launch-last<=300000000&&g.at("state").text()=="complete"))continue;
            prelude=std::min(prelude,down);
            Array points;
            for(const auto& id:g.at("event_ids").items()) {
                const auto& e=events.at(id.integer());
                const auto& p=e.at("params");
                points.emplace_back(Array{e.at("offset_ns").integer()/1000,p.at("x"),p.at("y")});
            }
            const auto& first_event=events.at(g.at("event_ids").items().front().integer());
            contacts.emplace_back(Array{g.at("state"),first_event.at("layer"),std::move(points)});
        }
        std::map<std::pair<std::string,std::string>,I> previous;
        std::map<std::string,std::pair<std::string,I>> focused;
        Array surfaces;
        std::set<std::string> inflatedTypes;
        std::map<std::string,std::size_t> nodes;
        // Preserve gesture boundaries even when DOWN, MOVE and UP all fall
        // inside the normal 250 ms input bucket. Keep only the first MOVE.
        bool dispatchMoving=false,deliveryMoving=false;
        std::string lastListener;
        I listenerAt=-1;
        for(const auto& event:events) {
            const I offset=event.at("offset_ns").integer();
            if(event.at("kind").text()=="rs_draw"){
                const auto& params=event.at("params");
                const auto node=params.at("node").text();
                const auto role=params.at("role").text();
                if(offset<prelude&&role!="display")continue;
                auto [it,first]=nodes.emplace(node,surfaces.size());
                if(!first&&role=="display")continue;
                if(first)surfaces.emplace_back(Array{role,node,Array{}});
                auto& samples=std::get<Array>(std::get<Array>(surfaces[it->second].data)[2].data);
                Array sample{std::max(offset,prelude)/1000};
                for(const auto& v:params.at("rect").items())sample.push_back(v);
                sample.push_back(event.at("source_line"));
                samples.emplace_back(std::move(sample));
                continue;
            }
            if(offset<prelude)continue;
            const auto k=event.at("kind").text();
            if(k=="touch"||k=="do_frame"||k=="receive_vsync")continue;
            const auto& params=event.at("params");
            const I at=event.at("offset_ns").integer()/1000;
            if(k=="touch_listener"){
                const auto component=params.at("component").text();
                if(listenerAt>=0&&at-listenerAt<100000&&component==lastListener)continue;
                listenerAt=at;lastListener=component;
            }
            if(k=="activity_create"||k=="performPause")inflatedTypes.clear();
            if(k=="view_type"&&!inflatedTypes.insert(params.at("component").text()).second)continue;
            if(k=="surface_focus"){
                if(offset<0)continue;
                auto& last=focused[event.at("layer").text()];
                const auto scene=params.at("scene").text();
                const bool repeated=last.first==scene&&at-last.second<500000;
                last={scene,at};
                if(repeated)continue;
            }
            if(k=="render_task"&&params.at("preceding_load_ref").null())continue;
            // Collapse bursts of repeated UI work for navigation only. The frame clock stays lossless.
            bool boundary=k=="draw"&&params.at("activity_draw").integer()==1;
            if(at>=0&&((k=="input_dispatch"&&params.at("app_channel").integer()==1)||
                       (k=="input_delivery"&&event.at("scope").text()=="owner"))){
                const auto action=params.at("action").text();
                auto& moving=k=="input_dispatch"?dispatchMoving:deliveryMoving;
                const bool move=action=="2"||action=="MOVE"||action=="ACTION_MOVE";
                boundary=move||action=="0"||action=="1"||action=="3"||action=="DOWN"||action=="UP"||
                    action=="CANCEL"||action.rfind("ACTION_",0)==0||action.rfind("POINTER_",0)==0||
                    action=="5"||action=="6"||action=="261"||action=="262";
                if(move&&moving)continue;
                if(boundary)moving=move;
            }
            if(!boundary&&at>=0&&(k=="layout"||k=="inflate"||k=="draw"||k=="draw_layer"||k=="render_frame"||
               k=="render_surface"||k=="queue_buffer"||k=="buffer_available"||k=="compose"||k=="create_view"||
               k=="prefetch"||k=="list_layout"||k=="scroll"||k=="input_notify"||
               k=="input_dispatch"||k=="input_delivery"||k=="thumbnail_query"||k=="decode_start")) {
                auto& last=previous[{event.at("layer").text(),k}];
                if(last&&at+1-last<250000)continue;
                last=at+1;
            }
            if(offset<0&&k!="launch_from_icon"&&k!="animation_start"&&k!="animation_end"&&
               k!="bounds"&&k!="scale"&&k!="translate"&&k!="starting_window_add"&&k!="starting_window_remove"&&
               k!="bind"&&k!="first_frame_report"&&k!="activityStart"&&k!="ability_start")continue;
            signals.emplace_back(Array{at,k,event.at("layer"),params,offset<0?Value("context"):event.at("scope"),event.at("source_line")});
        }
        Value rec=Object{{"events",std::move(signals)},{"gestures",std::move(contacts)},
            {"frames",std::move(frames)},{"stages",std::move(raw["drawing_stages"])},{"platform",platform}};
        rec["application_identity"]=Object{{"name",resolved},{"observed",observed},
            {"basis",conflict?"conflict":resolved.empty()?(app.empty()?"unknown":"ambiguous"):
                resolved!=app&&child&&declared_app!=observed&&facts::declared_owner(declared_app,resolved)?"declared":
                resolved!=app?"framework_suffix":app.size()==facts::package_comm_length?"short_name":
                app==observed?"observed":"declared"}};
        rec["stage_basis"]=system?"system_events":track?"operation_alignment":"single_drawing";
        if(!surfaces.empty())rec["rs_surfaces"]=std::move(surfaces);
        if(!raw.at("media_tracks").null())rec["media_tracks"]=std::move(raw["media_tracks"]);
        if(track) {
            rec["missing"]=track->at("missing");
            if(!track->at("behavior_boundaries").null())rec["behavior_boundaries"]=track->at("behavior_boundaries");
        }
        if(prelude<0)rec["prelude_start_us"]=std::max(observe-start,prelude-200000000)/1000;
        if(launch)rec["context_launch_us"]=launch/1000;
        for(const auto* key:{"source_id","side","test_scene_name","app_name","atom_scene_operation",
            "operation_index","execution_id","report_platform","start_ns","end_ns","thread_id"})
            rec[key]=row.at(key);
        result.push_back(std::move(rec));
    }
    return result;
}
}
