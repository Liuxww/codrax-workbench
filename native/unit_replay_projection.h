#pragma once
#include "unit_operation_timeline.h"
#include "unit_operations_detail.h"
#include "package_identity.h"

// Presentation only. Reuse the catalogue lease and the common operation clock.
// No source is reopened at publication time, including historical checkpoints.
namespace perfsage::unit::user_replay {
using facts::Array;
using facts::Object;

// Only the selected application's UI thread can describe this side. The
// playback illustration, previous step and system pre-roll are not evidence.
struct PageEvidence {
    using Key=std::pair<std::string,std::string>;
    Array routes,features,lifecycle,transitions;
    std::set<Key> seen;
    // Router and nested Navigation have independent histories. A prior
    // observed destination is weaker than an explicit source on this edge.
    struct Location {
        std::string name,path;
        Value line;
    };
    Location activity,router,navigation,paused;
    std::set<Key> visited;
    std::map<std::string,std::string> pending;

    void observe(const Value& event,const std::string& kind,I offset,bool wrapper) {
        const auto& params=event.at("params");
        const bool android=kind=="performResume"||kind=="activityResume";
        const bool route=android||kind=="router_page"||kind=="router_main"||kind=="nav_destination";
        const bool draw=kind=="draw"&&params.at("activity_draw").integer();
        const bool callback=kind.rfind("perform",0)==0||kind.rfind("activity",0)==0||
            kind.rfind("ability_",0)==0||kind=="navigation_main"||kind=="navigation";
        if(callback||route||draw||kind=="page_show"||kind=="page_hide"||kind=="route_load"){
            const auto label=params.at("component").text();
            const auto& line=event.at("source_line");
            lifecycle.emplace_back(Array{offset/1000,kind,label,line});
            if(draw&&!transitions.empty())transitions.back()["draw"]=I(lifecycle.size()-1);
            if(wrapper)return;
            if(!label.empty()){
                if(kind=="activity_create")pending[label]="create";
                if(kind=="activity_restart")pending[label]="restart";
                if(kind=="performStart"||kind=="activityStart")pending.emplace(label,"start");
                if(kind=="activity_destroy")pending.erase(label);
                if(kind=="performPause"||kind=="activityPause"||
                   ((kind=="performStop"||kind=="activityStop")&&activity.name==label&&paused.name.empty()))
                    paused={label,{},line};
            }
            if(route&&!label.empty()){
                const bool nav=kind=="nav_destination";
                auto& previous=android?activity:nav?navigation:router;
                const auto path=params.at("route_key").text();
                const auto from=params.at("from").text();
                const bool pause=android&&!paused.name.empty();
                const auto origin=!from.empty()?Location{from,params.at("from_key").text(),line}:pause?paused:previous;
                Value transition=Object{};
                if(!path.empty())transition["route_key"]=path;
                if(!origin.name.empty()){
                    transition["from"]=origin.name;
                    transition["from_line"]=origin.line;
                    transition["basis"]=!from.empty()?"explicit":pause?"pause":"previous";
                    if(!origin.path.empty())transition["from_key"]=origin.path;
                }
                const bool same=origin.name==label&&(path.empty()||origin.path.empty()||path==origin.path);
                const bool known=!visited.emplace(nav?"navigation":android?"activity":"router",
                                                  path.empty()?label:path).second;
                transition["kind"]=origin.name.empty()?"first":same?(pause?"resume":"repeat"):known?"revisit":"switch";
                if(android){
                    if(auto it=pending.find(label);it!=pending.end()){
                        transition["activation"]=it->second;
                        if(same&&it->second=="create")transition["kind"]="recreate";
                        pending.erase(it);
                    }
                    paused={};
                }
                previous={label,path,line};
                transitions.push_back(std::move(transition));
            }
        }
        if(!route&&kind!="view_type"&&kind!="node_update"&&kind!="image_loaded"&&
           kind!="active_range"&&kind!="list_layout"&&kind!="modal_visible"&&kind!="modal_removed"&&
           kind!="page_show"&&kind!="page_hide"&&kind!="route_load"&&
           !(kind=="render_task"&&!params.at("preceding_load_ref").null())&&
           !draw)return;
        const auto label=params.at("component").text();
        if(route) {
            if(label.empty())return;
            seen.clear();
        } else if(!seen.emplace(kind,label).second)return;
        (route?routes:features).emplace_back(Array{offset/1000,kind,label,event.at("source_line")});
    }
};

inline Value compare_pages(const Value& target,const Value& baseline) {
    Object peer;
    for(const auto* field:{"source_id","thread_id","start_ns","end_ns"})peer[field]=baseline.at(field);
    Value result=Object{{"peer",std::move(peer)},{"status","incomparable"},
                        {"target_only",Array{}},{"baseline_only",Array{}}};
    const auto application=[](const Value& row) {
        const auto& identity=row.at("application_identity");
        const auto basis=identity.at("basis").text();
        const auto name=identity.at("name").text();
        if(basis=="conflict"||basis=="ambiguous"||basis=="short_name"||!facts::package_label(name))
            return std::string();
        return name;
    };
    const auto app=application(target);
    if(app.empty()||app!=application(baseline)||target.at("platform").text()!=baseline.at("platform").text()||
       target.at("page_layer").text()!=baseline.at("page_layer").text())
        return result;
    const auto& a=target.at("page_evidence");
    const auto& b=baseline.at("page_evidence");
    const auto& left=a.at("routes").items();
    const auto& right=b.at("routes").items();
    const auto key=[](const Value& point) {
        return PageEvidence::Key{point.items()[1].text(),point.items()[2].text()};
    };
    // Absolute playback times never decide whether two routes differ. A
    // truncated sequence cannot establish the other recording skipped a page.
    if(left.empty()||right.empty()){
        result["status"]=left.empty()&&right.empty()?"unknown":"incomplete";
        return result;
    }
    const auto& ta=a.at("transitions").items();
    const auto& tb=b.at("transitions").items();
    // Keep repeated restores on the timeline, but don't shift later page
    // comparisons by one just because one side resumed twice.
    const auto route_key=[&](const Value& point){
        auto id=key(point);
        if(id.first=="activityResume")id.first="performResume";
        return id;
    };
    const auto milestones=[&](const Array& routes,const Array& changes){
        std::vector<std::size_t> indices;
        for(std::size_t i=0;i<routes.size();++i){
            const auto kind=changes[i].at("kind").text();
            if(i&&(kind=="repeat"||kind=="resume"||kind=="recreate")&&
               route_key(routes[i])==route_key(routes[i-1]))continue;
            indices.push_back(i);
        }
        return indices;
    };
    const auto xroute=milestones(left,ta),yroute=milestones(right,tb);
    for(std::size_t i=0;i<std::min(xroute.size(),yroute.size());++i) {
        const auto x=xroute[i],y=yroute[i];
        const auto l=route_key(left[x]),r=route_key(right[y]);
        if(l.first!=r.first){
            result["status"]="incomplete";
            return result;
        }
        const auto differs=[&](const char* field) {
            const auto akey=ta[x].at(field).text(),bkey=tb[y].at(field).text();
            return !akey.empty()&&!bkey.empty()&&akey!=bkey;
        };
        const bool origin=ta[x].at("basis").text()!="previous"&&tb[y].at("basis").text()!="previous"&&
            (differs("from")||differs("from_key"));
        const bool destination=l.second!=r.second||differs("route_key");
        if(origin||destination) {
            result["status"]="different_route";
            result["divergence_index"]=I(x);
            result["baseline_divergence_index"]=I(y);
            result["divergence_kind"]=destination?"destination":"origin";
            return result;
        }
    }
    if(xroute.size()!=yroute.size()) {
        result["status"]="incomplete";
        return result;
    }
    result["status"]="same_route";
    // Retain the last common milestone on each original clock, not a speed
    // ratio, frame correspondence or claim of actual display.
    result["progress"]=Object{{"index",I(xroute.back())},{"target_us",left[xroute.back()].items()[0]},
                              {"baseline_us",right[yroute.back()].items()[0]}};
    if(xroute.back()!=yroute.back())result["progress"]["baseline_index"]=I(yroute.back());
    const auto& x=a.at("features").items();
    const auto& y=b.at("features").items();
    const auto duration=[](const Value& row) {
        return (row.at("end_ns").integer()-row.at("start_ns").integer()+999)/1000;
    };
    // Slice on each side's own route clock. A view arriving later in the
    // same route is still common, even when it falls beyond the shorter tail.
    Array only_a,only_b,out_a,out_b;
    std::size_t ia=0,ib=0;
    I start_a=0,start_b=0;
    for(std::size_t i=0;i<=xroute.size();++i) {
        const I end_a=i<xroute.size()?left[xroute[i]].items()[0].integer():duration(target);
        const I end_b=i<yroute.size()?right[yroute[i]].items()[0].integer():duration(baseline);
        const I span=std::min(end_a-start_a,end_b-start_b);
        const auto collect=[&](const Array& points,std::size_t& cursor,I start,I end,Array& outside) {
            std::map<PageEvidence::Key,std::size_t> entries;
            while(cursor<points.size()&&points[cursor].items()[0].integer()<end) {
                if(points[cursor].items()[0].integer()-start>=span)outside.emplace_back(I(cursor));
                entries.emplace(key(points[cursor]),cursor);
                ++cursor;
            }
            return entries;
        };
        const auto ax=collect(x,ia,start_a,end_a,out_a),by=collect(y,ib,start_b,end_b,out_b);
        for(const auto& [k,j]:ax)if(!by.count(k)&&x[j].items()[0].integer()-start_a<span)only_a.emplace_back(I(j));
        for(const auto& [k,j]:by)if(!ax.count(k)&&y[j].items()[0].integer()-start_b<span)only_b.emplace_back(I(j));
        start_a=end_a;
        start_b=end_b;
    }
    result["target_only"]=std::move(only_a);
    result["baseline_only"]=std::move(only_b);
    result["target_outside"]=std::move(out_a);
    result["baseline_outside"]=std::move(out_b);
    return result;
}

// A route prefix identifies candidate work, never a version regression.
// Compare lifecycle repetitions inside their own milestone, before consulting
// weaker view hints. All offsets keep their original operation clock.
inline Value comparability(const Value& left,const Value& right,const Value& comparison) {
    const auto status=comparison.at("status").text();
    Value verdict=Object{{"level","unknown"},{"title","证据不足，暂不能判断可比性"},
        {"reason",status=="incomparable"?"identity":status},{"first",Object{}},{"frames",Object{}},
        {"difference",status=="incomparable"?"双方应用或平台身份不支持对照。":
            status=="incomplete"?"两侧路由记录不完整，无法定位首次分叉。":"没有可对齐的页面记录。"},
        {"stages",Array{}},{"scope","缺少可核实的共同阶段，仅查看各侧记录。"}};
    if(status!="same_route"&&status!="different_route")return verdict;
    const auto& a=left.at("page_evidence");
    const auto& b=right.at("page_evidence");
    const auto& x=a.at("routes").items();
    const auto& y=b.at("routes").items();
    const auto& tx=a.at("transitions").items();
    const auto& ty=b.at("transitions").items();
    auto& first=verdict["first"];
    std::string reason="same";
    const auto prefix=[](const Array& stages,const Value& step,std::size_t index) {
        if(step.at("basis").text()=="pause"){
            for(std::size_t i=0;i<stages.size();++i)
                if(stages[i].items()[3].integer()==step.at("from_line").integer())
                    return Array{"lifecycle",I(i)};
        }
        return Array{"routes",I(index)};
    };
    const auto repeated=[](const Value& step){
        const auto k=step.at("kind").text();
        return k=="resume"||k=="recreate";
    };
    const bool branch=status=="different_route";
    const auto ax=branch?std::size_t(comparison.at("divergence_index").integer()):x.size();
    const auto by=branch?std::size_t(comparison.at("baseline_divergence_index").integer()):y.size();
    // A same-class pause/recover cycle is distinct work even when the
    // subsequent destinations remain in the same order.
    std::size_t i=0,j=0;
    while(i<ax||j<by){
        if(i<ax&&tx[i].at("kind").text()=="repeat"){++i;continue;}
        if(j<by&&ty[j].at("kind").text()=="repeat"){++j;continue;}
        const bool u=i<ax&&repeated(tx[i]),v=j<by&&repeated(ty[j]);
        if(u!=v||(u&&v&&tx[i].at("kind").text()!=ty[j].at("kind").text())){
            if(u)first["target"]=prefix(a.at("lifecycle").items(),tx[i],i);
            if(v)first["baseline"]=prefix(b.at("lifecycle").items(),ty[j],j);
            reason=(u&&tx[i].at("kind").text()=="recreate")||(v&&ty[j].at("kind").text()=="recreate")?"recreate":"resume";
            break;
        }
        if(i<ax)++i;
        if(j<by)++j;
    }
    if(reason=="same"&&branch){
        reason=comparison.at("divergence_kind").text();
        first["target"]=Array{"routes",I(ax)};
        first["baseline"]=Array{"routes",I(by)};
    }
    if(reason=="same"){
        for(auto side:{"target","baseline"}){
            const auto& indices=comparison.at(std::string(side)+"_only").items();
            if(indices.empty())continue;
            I index=indices.front().integer();
            for(const auto& v:indices)index=std::min(index,v.integer());
            first[side]=Array{"features",index};
            reason="feature";
        }
    }
    verdict["reason"]=reason;
    const auto cut=[&](const char* side,const Value& page,const Value& row){
        const auto& ref=first.at(side);
        if(ref.null())return (row.at("end_ns").integer()-row.at("start_ns").integer()+999)/1000;
        return page.at(ref.items()[0].text()).items()[ref.items()[1].integer()].items()[0].integer();
    };
    const I stopA=cut("target",a,left),stopB=cut("baseline",b,right);
    const bool common=ax&&by&&x[0].items()[0].integer()<stopA&&y[0].items()[0].integer()<stopB;
    Array stages;
    if(common){
        const auto kind=x[0].items()[1].text();
        if(kind=="performResume"||kind=="activityResume"){
            if(tx[0].at("activation").text()=="create"&&ty[0].at("activation").text()=="create")
                stages.emplace_back("入口创建");
            stages.emplace_back("首次恢复");
            const auto& da=tx[0].at("draw");
            const auto& db=ty[0].at("draw");
            if(!da.null()&&!db.null()){
                const auto drawA=a.at("lifecycle").items()[da.integer()].items()[0].integer();
                const auto drawB=b.at("lifecycle").items()[db.integer()].items()[0].integer();
                const auto span=std::min(stopA-x[0].items()[0].integer(),stopB-y[0].items()[0].integer());
                if(drawA-x[0].items()[0].integer()<span&&drawB-y[0].items()[0].integer()<span)
                    stages.emplace_back("首次绘制");
            }
        } else stages.emplace_back(kind=="nav_destination"?"共同导航":"入口路由");
    }
    std::string shared;
    for(const auto& stage:stages)shared+=(shared.empty()?"":"、")+stage.text();
    verdict["stages"]=std::move(stages);
    const bool same=reason=="same",feature=reason=="feature";
    const bool blocked=branch&&!common;
    verdict["level"]=blocked?"incomparable":!common?"unknown":same?"candidate":"partial";
    verdict["title"]=blocked?"页面路径不同，不能直接对比":!common?"共同前段未确认":same?
        "页面路径一致，需核对负载":"仅可局部对比";
    const std::string side=first.at("target").null()?"基线侧":first.at("baseline").null()?"目标侧":"两侧";
    if(reason=="origin"||reason=="destination"){
        verdict["difference"]=std::string(common?"共同前段后，":"首个可定位的切换点，")+
            (reason=="origin"?"来源页面不同。":"两侧去往不同的页面路径。");
    } else if(feature){
        const bool target=!first.at("target").null();
        const auto& ref=first.at(target?"target":"baseline").items();
        const auto k=(target?a:b).at("features").items()[ref[1].integer()].items()[1].text();
        const auto label=k=="list_layout"?"列表布局":k=="draw"?"绘制":k=="view_type"?"视图准备":
            k=="node_update"?"节点更新":k=="image_loaded"?"图片加载":"页面处理";
        verdict["difference"]=side+(side=="两侧"?"各有单侧记录的页面特征":"单独记录到"+std::string(label))+"，不能据此确认切页。";
    } else if(same){
        verdict["difference"]="共同范围内未观察到页面路径分叉，实际内容和负载仍需核对。";
    } else {
        verdict["difference"]=side+(reason=="recreate"?"记录到同名重新创建。":"记录到暂停或停止后同名恢复。")+
            (branch?"后续页面路径也有分叉。":"未据此认定切页。");
    }
    if(common)verdict["scope"]="可核对"+shared+(same?"，整段性能仍需相同操作和负载。":
        feature?"，单侧工作需分开核实。":branch?"，分叉后的工作分开分析。":"，额外恢复或创建工作单列。");
    return verdict;
}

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
                // This lane was absent from the statistics profile. Keep its
                // alignment ordinal, without inventing an execution registration.
                row["operation_index"]=operation_analysis::scalar_key(&pair.at("operation_ordinal"));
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
    std::map<Clock,std::vector<const FrameDirectoryRow*>> janks;
    std::map<std::pair<Clock,int>,Array> analysis_windows;
    if(directory){
        std::size_t visited=0;
        for(const auto& [i,key]:bindings.frame_operation_keys){
            if((visited++&4095u)==0)timeline::check(control);
            const auto& f=directory->rows[i];
            const auto& op=bindings.operations[key];
            if(!f.application_main)continue;
            const Clock frame_clock{op.side,op.source_id,f.tid,*op.start_ns,*op.end_ns};
            const auto exact=directory->aosp_windows.find(i);
            const auto begin=exact==directory->aosp_windows.end()?f.start_ns:exact->second.start_ns;
            const auto finish=exact==directory->aosp_windows.end()?f.end_ns:exact->second.end_ns;
            if(finish>begin)
                analysis_windows[{frame_clock,f.frame_platform}].emplace_back(Array{f.frame_identity,
                    begin-*op.start_ns,finish-*op.start_ns,f.detection_state});
            if(f.detection_state==1&&f.end_ns>f.start_ns&&
               f.start_ns>=*op.start_ns&&f.start_ns<*op.end_ns)
                janks[{op.side,op.source_id,f.tid,*op.start_ns,*op.end_ns}].push_back(&f);
            if(others.empty()||f.end_ns>*op.end_ns)continue;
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
    std::map<const Value*,std::size_t> projected;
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
        const std::string page_layer=guest&&harmony?"host":layer;
        I pid=0;
        for(;!system&&call!=calls.end()&&call->start()==first;++call) {
            const std::string_view name=call->name();
            if(harmony?name.find("ReceiveVsync")!=name.npos:name.find("doFrame")!=name.npos) {
                pid=call->pid;break;
            }
        }
        Object owners;
        if(pid>0)owners[page_layer]=pid;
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
        if(!system&&side==std::string("target"))query["preceding_work"]=1;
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
        PageEvidence page;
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
            if(offset>=0&&offset<end-start&&event.at("thread_id").integer()==tid&&
               event.at("layer").text()==page_layer&&event.at("scope").text()=="owner"){
                // Some captures name the outer resume too. Prefer the inner
                // callback on this thread and keep both lifecycle locators.
                bool wrapper=false;
                if(k=="activityResume"&&!event.at("params").at("component").text().empty()){
                    const I until=std::min(end,event.at("end_ns").integer());
                    for(auto child=&event+1;child!=events.data()+events.size()&&child->at("timestamp_ns").integer()<until;++child){
                        if(child->at("kind").text()=="performResume"&&child->at("thread_id").integer()==tid&&
                           child->at("layer").text()==page_layer&&child->at("scope").text()=="owner"&&
                           !child->at("params").at("component").text().empty()){wrapper=true;break;}
                    }
                }
                page.observe(event,k,offset,wrapper);
            }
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
            if(offset<0&&event.at("scope").text()=="owner"&&event.at("layer").text()==page_layer&&
               (k=="route_load"||k=="router_main"||k=="router_page"||k=="nav_destination"||
                k=="performResume"||k=="activityResume"||k=="page_show"||k=="page_hide"||
                k=="performStop"||k=="ability_stop"||k=="ability_resume"||k=="ability_start"))
                page_context.emplace_back(Array{(offset-999)/1000,k,event.at("layer"),event.at("params"),event.at("source_line")});
            if(offset<prelude)continue;
            if(k=="class_descriptor"||k=="component_type"||
               (event.at("thread_id").integer()!=tid&&timeline::page_observation(k)))continue;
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
        rec["page_layer"]=page_layer;
        if(auto it=analysis_windows.find({clock(side,row),harmony?2:1});it!=analysis_windows.end())
            rec["analysis_frames"]=it->second;
        rec["page_evidence"]=Object{{"routes",std::move(page.routes)},{"features",std::move(page.features)},
                                    {"lifecycle",std::move(page.lifecycle)},{"transitions",std::move(page.transitions)}};
        if(!raw.at("page_observations").null())
            rec["page_evidence"]["observations"]=std::move(raw["page_observations"]);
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
        if(!raw.at("preceding_work").null())rec["preceding_work"]=std::move(raw["preceding_work"]);
        if(track) {
            rec["missing"]=track->at("missing");
            if(!track->at("behavior_boundaries").null())rec["behavior_boundaries"]=track->at("behavior_boundaries");
        }
        if(prelude<0)rec["prelude_start_us"]=std::max(observe-start,prelude-200000000)/1000;
        if(launch)rec["context_launch_us"]=launch/1000;
        for(const auto* key:{"source_id","side","test_scene_name","app_name","atom_scene_operation",
            "operation_index","execution_id","report_platform","start_ns","end_ns","thread_id"})
            rec[key]=row.at(key);
        if(row.at("report_platform").null()&&source.at("auto_frame_groups").integer())
            rec["report_platform"]=row.at("platform");
        if(track)projected.emplace(track,result.size());
        result.push_back(std::move(rec));
    }
    // Reuse the exact physical lanes, never pair captures by their order or
    // by a matching operation title. Ambiguous clocks were excluded above.
    if(!projected.empty())for(const auto& pair:matching->at("operation_alignment").items()){
        const auto locate=[&](const Value& lane) {
            const auto& parts=lane.at("captures");
            return projected.find(parts.null()?&lane:parts.items().size()==1?&parts.items().front():nullptr);
        };
        if(pair.at("target").null()||pair.at("baseline").null())continue;
        const auto a=locate(pair.at("target")),b=locate(pair.at("baseline"));
        if(a==projected.end()||b==projected.end())continue;
        auto& target=result[a->second];
        const auto& baseline=result[b->second];
        auto comparison=compare_pages(target,baseline);
        auto verdict=comparability(target,baseline,comparison);
        for(const auto* side:{"target","baseline"}){
            const auto& ref=verdict.at("first").at(side);
            if(ref.null())continue;
            const auto& lane=side==std::string("target")?target:baseline;
            const auto found=janks.find(clock(side,lane));
            if(found==janks.end())continue;
            const auto& points=lane.at("page_evidence").at(ref.items()[0].text()).items();
            const I start=lane.at("start_ns").integer();
            const I at=start+1000*points[ref.items()[1].integer()].items()[0].integer();
            Array frames;
            for(const auto* f:found->second){
                if(f->frame_platform!=(lane.at("platform").text()=="harmony"?2:1))continue;
                // Evidence offsets retain microseconds. A tick straddling
                // either end of a callback cannot establish strict order.
                const I begin=f->start_ns,end=f->end_ns;
                const auto relation=at+1000<=begin?"before":at>=end?"after":
                    at>=begin&&at+1000<=end?"inside":"boundary";
                Value timing=Object{{"start_ns",begin},{"end_ns",end},{"start_us",(begin-start)/1000},
                    {"end_us",(end-start)/1000},{"relation",relation},
                    {"gap_us",std::max<I>({0,begin-at,at-end})/1000}};
                if(end>lane.at("end_ns").integer())timing["crosses_end"]=true;
                frames.push_back(std::move(timing));
            }
            if(!frames.empty())verdict["frames"][side]=std::move(frames);
        }
        comparison["comparability"]=std::move(verdict);
        target["page_comparison"]=std::move(comparison);
    }
    return result;
}
}
