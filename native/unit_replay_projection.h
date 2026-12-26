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
                     const FrameDirectory* directory,const Value* matching=nullptr) {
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
            const auto bind_clock=[&](const char* side,const Value& lane) {
                if(lane.at("stages").items().empty())return;
                const auto key=clock(side,lane);
                const auto [it,inserted]=aligned.emplace(key,&lane);
                if(!inserted) {
                    it->second=nullptr;
                    extra.erase(key);
                    return;
                }
                // A system UI main thread may be excluded from application
                // statistics. Project its measured clock without changing counts.
                if(profiled.count(key)||!std::get<bool>(lane.at("main").data)||lane.at("first_ns").null())return;
                Value row=Object{{"side",side},{"first_frame_ns",lane.at("first_ns")}};
                for(const auto* field:{"source_id","thread_id","start_ns","end_ns"})row[field]=lane.at(field);
                for(const auto* field:{"platform","test_scene_name","app_name","atom_scene_operation","execution_id"})
                    row[field]=pair.at(field);
                extra.emplace(key,std::move(row));
            };
            for(const auto* side:{"target","baseline"}) {
                const auto& lane=pair.at(side);
                const auto& parts=lane.at("captures");
                if(parts.null())bind_clock(side,lane);
                else for(const auto& part:parts.items())bind_clock(side,part);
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
    // Counts keep their original primary producer. Only index an additional
    // main thread when the common operation catalogue actually found several.
    using Family=std::tuple<std::string,std::string,I,I,int>;
    struct Peer {const FrameDirectoryRow* frame=nullptr;std::string resolved;};
    std::map<Family,std::map<I,Peer>> others;
    for(const auto& r:profiles.items())if(r.at("other_main_frames").integer()>0)
        others[{r.at("side").text(),r.at("source_id").text(),r.at("start_ns").integer(),
                r.at("end_ns").integer(),r.at("platform").text()=="harmony"?2:1}];
    if(directory&&!others.empty()){
        std::size_t visited=0;
        for(const auto& [i,key]:bindings.frame_operation_keys){
            if((visited++&4095u)==0)timeline::check(control);
            const auto& f=directory->rows[i];
            const auto& op=bindings.operations[key];
            if(!f.application_main||f.end_ns>*op.end_ns)continue;
            const auto it=others.find({op.side,op.source_id,*op.start_ns,*op.end_ns,f.frame_platform});
            if(it==others.end())continue;
            const auto owner=op.frame_owners.find({f.frame_platform,f.tid});
            if(owner!=op.frame_owners.end()&&owner->second.at("status").text()=="ambiguous_suffix")continue;
            const bool known=owner!=op.frame_owners.end()&&owner->second.at("status").text()=="resolved_process";
            if(f.application_code<0&&!known)continue;
            auto& peer=it->second[f.tid];
            if(!peer.frame&&known)peer.resolved=owner->second.at("application").text();
            if(!peer.frame||peer.frame->start_ns>f.start_ns)peer.frame=&f;
        }
    }
    // Collect focus across the unobserved gap once per interval. A long
    // recording must not be rescanned from zero for every operation.
    std::map<std::string,std::set<I>> ends;
    for(const auto* r:tracks)ends[r->at("source_id").text()].insert(r->at("end_ns").integer());
    Array result;
    const auto primary_count=tracks.size();
    for(std::size_t track_index=0;track_index<tracks.size();++track_index) {
        const auto& row=*tracks[track_index];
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
        auto app=conflict?std::string():child||facts::matches_package_comm_suffix(declared_app,observed)?observed:declared_app;
        // The PID in guest markers belongs to the guest namespace. Only
        // consult ordinary process metadata if the main thread is the same
        // process in both namespaces. A host PID with the same number is
        // otherwise unrelated. Conflicting evidence is never a fallback.
        const auto automatic=conflict?std::string():row.at("window_owner").text();
        if(!automatic.empty())app=automatic;
        const bool guest_owner=guest&&!harmony&&!conflict&&pid>0&&!child&&automatic.empty();
        std::string pid_name;
        if(guest_owner){
            const auto key=std::to_string(pid);
            const auto* owner=lease.store->process_id(tid);
            const auto& names=lease.store->metadata.at("process_names");
            if(owner&&*owner==pid&&tid==pid&&!names.null()){
                const auto name=names.at(key).text();
                if(facts::process_label(name)&&name.size()!=facts::package_comm_length){
                    pid_name=name;
                }
            }
            if(!facts::process_label(pid_name)||pid_name.find(':')!=pid_name.npos||
               (facts::package_label(observed)&&!facts::same_application(observed,pid_name))||
               (facts::package_label(declared_app)&&!facts::declared_owner(declared_app,pid_name)))pid_name.clear();
        }
        Value query=Object{{"origin_ns",start},{"operation_end_ns",end},{"drawing_tid",tid},
            {"marker_pids",std::move(owners)},{"side",side},{"application",app},{"framework_package",row.at("framework_startup").null()?Value():row.at("framework_startup").at("application")},{"replay_interactions",1}};
        if(!conflict&&!row.at("resolved_process").null()&&
           (track_index<primary_count||row.at("resolved_process").text()!=app))
            query["framework_package"]=row.at("resolved_process");

        // Look back for the launch gesture without moving the operation clock.
        // Only a matching package launch or a contact crossing zero admits pre-roll.
        const I observe=!system&&(guest||harmony)?std::max<I>(0,start-4000000000LL):start;
        const auto& cuts=ends.at(sid);
        const auto cut=cuts.upper_bound(start);
        const I prior=cut==cuts.begin()?lease.store->first:*std::prev(cut);
        const I focus_start=std::max<I>(0,std::min<I>(prior,start-4000000000LL));
        query["focus_start_ns"]=focus_start;
        if(guest)query["project_channels"]=1;
        const auto lane=aligned.find(clock(side,row));
        const auto* track=system||lane==aligned.end()?nullptr:lane->second;
        const bool secondary=track_index>=primary_count;
        const bool multi=!secondary&&directory&&row.at("other_main_frames").integer()>0;
        std::set<std::string> focus_nodes;
        auto raw=timeline::scan(*lease.store,Object{{"source_id",sid},{"platform",platform},
                                {"application",source.at("application")},{"application_name",source.at("application_name")},
                                {"bundle_name",source.at("bundle_name")}},query,observe,end,control,track,
                                multi&&harmony?&focus_nodes:nullptr);
        const auto& events=raw.at("events").items();
        if(multi||secondary){
            // Collect the focus prefilter during the original scan. Background
            // producers do not trigger an extra timeline scan. A selected peer
            // must independently pass the same identity and RS PID checks.
            facts::PackageIndex packages;
            std::set<std::string> focused;
            bool window=false;
            for(const auto& e:events){
                const auto& p=e.at("params");
                if(e.at("offset_ns").integer()<0||e.at("layer").text()!=platform)continue;
                if(e.at("kind").text()=="input_focus"&&p.at("state").text()=="true"){
                    const auto name=p.at("package").text();
                    packages.add(name);
                    focused.insert(name);
                }else if(e.at("kind").text()=="surface_focus"&&p.at("scene").text()=="AppWindow")window=true;
            }
            if(secondary){
                const auto id=raw.at("resolved_application").text();
                if(id.empty()||!(harmony?window:focused.count(id.substr(0,id.find(':')))))continue;
            }else if(!focus_nodes.empty()||!focused.empty()){
                for(const auto& [other,peer_info]:others.at({side,sid,start,end,harmony?2:1})){
                    const auto* f=peer_info.frame;
                    const Clock key{side,sid,other,start,end};
                    if(other==tid||profiled.count(key)||extra.count(key))continue;
                    const bool known=!peer_info.resolved.empty();
                    const auto& name=known?peer_info.resolved:directory->applications[f->application_code];
                    if(!facts::package_label(name))continue;
                    const auto package=harmony?name:packages.resolve(name);
                    if(harmony){
                        const auto tail=name.substr(name.rfind('.')+1);
                        if(!std::any_of(focus_nodes.begin(),focus_nodes.end(),[&](const auto& node){
                            return node.size()>tail.size()&&node.compare(0,tail.size(),tail)==0&&
                                   node.find_first_not_of("0123456789",tail.size())==node.npos;
                        }))continue;
                    }else if(!focused.count(package))continue;
                    Value peer=Object{{"app_name",name},{"observed_application",name},{"thread_id",other},
                                      {"first_frame_ns",f->start_ns},{"resolved_process",package}};
                    if(known){
                        peer["observed_application"]=f->application_code<0?"":directory->applications[f->application_code];
                        if(name.find(':')==name.npos)peer["window_owner"]=name;
                    }
                    for(const auto* field:{"source_id","side","platform","report_platform","start_ns","end_ns",
                        "test_scene_name","atom_scene_operation","operation_index","execution_id"})peer[field]=row.at(field);
                    tracks.push_back(&extra.emplace(key,std::move(peer)).first->second);
                }
            }
        }
        if(system&&
           std::none_of(events.begin(),events.end(),[](const auto& e){
               if(e.at("offset_ns").integer()<0)return false;
               const auto kind=e.at("kind").text();
               return kind=="touch"||kind=="system_interaction"||kind=="surface_focus"||kind=="animation_start"||kind=="launch_from_icon"||
                      kind=="input_dispatch"||kind=="input_notify"||kind=="input_focus";
           }))continue;
        I launch=0,prelude=0;
        auto resolved=raw.at("resolved_application").text();
        std::string identity_basis=system?"system_scene":!automatic.empty()?"window_owner":
            raw.at("verified_package").integer()?"verified_package":"";
        // A process hint cannot overrule a package established by this recording.
        if(!pid_name.empty()&&((resolved==app&&(!facts::package_label(app)||
            facts::matches_package_comm_suffix(app,pid_name)))||(resolved.empty()&&app.empty()))){
            resolved=pid_name;
            identity_basis="guest_process";
        }
        if(guest_owner&&identity_basis.empty()&&(!resolved.empty()||app.empty())&&
           (!facts::package_label(resolved)||resolved.size()==facts::package_comm_length||
            (!facts::package_label(observed)&&resolved==declared_app))){
            // A Java namespace is not an APK name. Qualify a unique known
            // candidate, never derive a package by removing class segments.
            std::set<std::string> candidates,matched;
            std::string preceding;
            const auto compatible=[&](const std::string& pkg){
                return facts::process_label(pkg)&&pkg.find(':')==pkg.npos&&
                   (!facts::package_label(observed)||facts::same_application(observed,pkg))&&
                   (!facts::package_label(declared_app)||facts::same_application(declared_app,pkg));
            };
            const auto offer=[&](const std::string& pkg){if(compatible(pkg))candidates.insert(pkg);};
            if(declared_app.size()!=facts::package_comm_length)offer(declared_app);
            offer(source.at("application").text());
            offer(source.at("application_name").text());
            const auto& mapping=source.at("guest_process_names");
            const auto hint=mapping.null()?std::string():mapping.at(std::to_string(pid)).text();
            offer(hint);
            for(const auto& e:events)if(e.at("layer").text()=="guest"&&e.at("kind").text()=="input_focus"&&
                e.at("params").at("state").text()=="true")offer(e.at("params").at("package").text());
            for(const auto& e:events){
                if(e.at("layer").text()!="guest"||e.at("scope").text()!="owner"||
                   e.at("thread_id").integer()!=tid||
                   (e.at("kind").text()!="performResume"&&e.at("kind").text()!="activityResume"))continue;
                const auto package=e.at("params").at("package").text();
                if(e.at("offset_ns").integer()<0){
                    // Previous activity is context only. A full package on the
                    // same logical thread can corroborate a visible comm suffix.
                    preceding=compatible(package)&&facts::matches_package_comm_suffix(observed,package)?package:"";
                    continue;
                }
                if(!package.empty()){
                    if(compatible(package))matched.insert(package);
                    continue;
                }
                const auto component=e.at("params").at("component").text();
                for(const auto& pkg:candidates)if(component.compare(0,pkg.size(),pkg)==0&&
                    component.size()>pkg.size()+1&&component[pkg.size()]=='.')matched.insert(pkg);
            }
            if(matched.empty()&&!preceding.empty()&&(candidates.empty()||
               (candidates.size()==1&&candidates.count(preceding))))matched.insert(preceding);
            if(matched.size()==1){
                resolved=*matched.begin();
                identity_basis=resolved==hint?"guest_process":"guest_component";
            }else if(matched.empty()&&candidates.size()==1&&candidates.count(hint)){
                resolved=hint;
                identity_basis="guest_process";
            }else if(matched.size()>1){
                resolved.clear();
                identity_basis="ambiguous";
            }
        }
        for(const auto& e:events) {
            const I offset=e.at("offset_ns").integer();
            if(offset>=0)break;
            if(e.at("kind").text()!="launch_from_icon")continue;
            const auto package=e.at("params").at("package").text();
            launch=(!resolved.empty()&&resolved==package)?offset:0;
        }
        prelude=launch;
        Array signals,contacts,focus_context;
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
            Array contact{g.at("state"),first_event.at("layer"),std::move(points)};
            const auto& window=first_event.at("params").at("window_id");
            if(!window.null()||first_event.at("scope").text()=="owner"){
                contact.push_back(window);
                contact.push_back(first_event.at("scope"));
            }
            contacts.emplace_back(std::move(contact));
        }
        std::map<std::pair<std::string,std::string>,I> previous;
        std::map<std::pair<std::string,I>,I> producers;
        Array page_context;
        Array surfaces;
        std::set<std::string> inflatedTypes;
        std::map<std::string,std::size_t> nodes;
        // Preserve gesture boundaries even when DOWN, MOVE and UP all fall
        // inside the normal 250 ms input bucket. Keep only the first MOVE.
        std::map<std::pair<std::string,I>,bool> moving_by_window;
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
            const auto k=event.at("kind").text();
            if(offset<0&&offset>=focus_start-start){
                // Separate state checkpoints from playable signals: no earlier
                // action, launch, callback or duration enters the current step.
                const auto& p=event.at("params");
                if(k=="surface_focus"||k=="input_focus"||k=="launch_from_icon"||
                   (k=="system_interaction"&&(p.at("scene").text()=="OPEN_APP"||p.at("scene").text()=="CLOSE_APP"||
                    p.at("scene").text()=="ENTER_RECENT"||p.at("scene").text()=="EXIT_RECENT"))){
                    // Preserve distinct focus lines, even for the same scene.
                    focus_context.emplace_back(Array{(offset-999)/1000,k,event.at("layer"),
                        k=="launch_from_icon"?Value(Object{}):p,event.at("source_line")});
                }
            }
            if(offset<0&&event.at("scope").text()=="owner"&&event.at("layer").text()==layer&&
               (k=="route_load"||k=="router_main"||k=="router_page"||k=="nav_destination"||
                k=="performResume"||k=="activityResume"||k=="page_show"||k=="page_hide"||
                k=="performStop"||k=="ability_stop"||k=="ability_resume"||k=="ability_start"))
                page_context.emplace_back(Array{(offset-999)/1000,k,event.at("layer"),event.at("params"),event.at("source_line")});
            if(offset<prelude)continue;
            if(k=="touch"||k=="do_frame"||k=="receive_vsync")continue;
            auto params=event.at("params");
            if(k=="input_dispatch"&&!params.at("_guest_channel").null()){
                auto& fields=std::get<Object>(params.data);
                if(!conflict&&!resolved.empty()&&params.at("_guest_channel").text()==resolved&&
                   (resolved.size()!=facts::package_comm_length||!identity_basis.empty()))fields["app_channel"]=1;
                else fields.erase("window_key");
                fields.erase("_guest_channel");
            }
            if(k=="scale"||k=="translate"||k=="bounds"){
                const auto key=std::make_pair(event.at("layer").text(),event.at("marker_pid").integer());
                params["producer"]=producers.try_emplace(key,I(producers.size()+1)).first->second;
            }
            const I at=event.at("offset_ns").integer()/1000;
            if(k=="touch_listener"){
                const auto component=params.at("component").text();
                if(listenerAt>=0&&at-listenerAt<100000&&component==lastListener)continue;
                listenerAt=at;lastListener=component;
            }
            if(k=="activity_create"||k=="performPause")inflatedTypes.clear();
            if(k=="view_type"&&!inflatedTypes.insert(params.at("component").text()).second)continue;
            if(k=="surface_focus"&&offset<0)continue;
            if(k=="render_task"&&params.at("preceding_load_ref").null())continue;
            // Collapse bursts of repeated UI work for navigation only. The frame clock stays lossless.
            bool boundary=(k=="draw"&&params.at("activity_draw").integer()==1)||
                ((k=="input_notify"||k=="input_delivery")&&!params.at("x").null()&&!params.at("y").null());
            if(at>=0&&((k=="input_dispatch"&&params.at("app_channel").integer()==1)||
                       (k=="input_delivery"&&event.at("scope").text()=="owner"))){
                const auto action=params.at("action").text();
                auto& moving=moving_by_window[{k,params.at("window_key").integer()}];
                const bool move=action=="2"||action=="MOVE"||action=="ACTION_MOVE";
                boundary=boundary||move||action=="0"||action=="1"||action=="3"||action=="DOWN"||action=="UP"||
                    action=="CANCEL"||action.rfind("ACTION_",0)==0||action.rfind("POINTER_",0)==0||
                    action=="5"||action=="6"||action=="261"||action=="262";
                if(move&&moving&&(params.at("x").null()||params.at("y").null()))continue;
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
            signals.emplace_back(Array{at,k,event.at("layer"),std::move(params),offset<0?Value("context"):event.at("scope"),event.at("source_line")});
        }
        Value rec=Object{{"events",std::move(signals)},{"gestures",std::move(contacts)},
            {"frames",std::move(frames)},{"stages",std::move(raw["drawing_stages"])},{"platform",platform}};
        if(!row.at("producer_basis").null())rec["producer_basis"]=row.at("producer_basis");
        rec["application_identity"]=Object{{"name",system?"":resolved},{"observed",observed},
            {"basis",!identity_basis.empty()?identity_basis:conflict?"conflict":resolved.empty()?(app.empty()?"unknown":"ambiguous"):
                resolved!=app&&child&&declared_app!=observed&&facts::declared_owner(declared_app,resolved)?"declared":
                resolved!=app?"framework_suffix":app.size()==facts::package_comm_length?"short_name":
                app==observed?"observed":"declared"}};
        if(focus_start<start)rec["focus_lookback_us"]=(start-focus_start)/1000;
        if(!focus_context.empty())rec["focus_context"]=std::move(focus_context);
        if(!page_context.empty())rec["page_context"]=std::move(page_context);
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
