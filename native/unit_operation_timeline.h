#pragma once
#include "unit_frame_matching.h"
#include "oh_frame_events.h"
#include "ordered_pairs.h"
#include <charconv>
#include <regex>

namespace perfsage::unit::timeline {
using facts::Array;
using facts::Object;

// Values are selected from the marker grammar. Never export the raw payload
// (image URIs, input channels and window titles can contain private data).
struct Point {
    I stamp,tid,pid,line,end;
    std::string layer,kind;
    Object params;
    bool anchor=false;
};

inline bool describe(Point& p,const std::string& name) {
    std::string_view s(name);
    if(s.substr(0,2)=="H:")s.remove_prefix(2);
    s=s.substr(0,s.find('|'));
    const auto starts=[&](std::string_view prefix){return s.substr(0,prefix.size())==prefix;};
    const auto token=[&](std::string_view field) {
        auto pos=s.find(field);
        if(pos==s.npos)return std::string{};
        pos=s.find_first_not_of(" :=[",pos+field.size());
        if(pos==s.npos)return std::string{};
        const auto stop=s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$-",pos);
        return std::string(s.substr(pos,stop-pos));
    };
    const auto number=[&](const char* field,std::string_view label) {
        auto text=token(label);
        I value=0;
        const auto end=text.data()+text.size();
        const auto parsed=std::from_chars(text.data(),end,value);
        if(parsed.ec==std::errc{}&&(parsed.ptr==end||*parsed.ptr=='.'||*parsed.ptr=='-'))
            p.params[field]=value;
    };
    auto& k=p.kind;
    auto& a=p.params;
    if(starts("DispatchTouchEvent ")) {
        const auto touch=oh_frame_events::parse(name);
        using T=oh_frame_events::Touch;
        if(touch.touch==T::none)return false;
        k="touch";
        a["pointer"]=touch.pointer;
        a["action"]=touch.touch==T::down?"down":touch.touch==T::up?"up":touch.touch==T::cancel?"cancel":"move";
        if(auto xy=oh_frame_events::coordinates(name)) {
            a["x"]=xy->first;a["y"]=xy->second;
        }
        number("window_id","windowId");
    } else if(starts("publishMotionEvent")||starts("notifyMotion")||starts("deliverInputEvent")) {
        k=starts("notifyMotion")?"input_notify":starts("publishMotionEvent")?"input_dispatch":"input_delivery";
        auto action=token("action=");
        if(action.empty()&&s.find("ACTION_")!=s.npos)action=token("ACTION_");
        if(!action.empty())a["action"]=action;
        if(starts("notifyMotion(id="))a["event_id"]=token("id=");
        else number("event_id","eventId");
    } else if(s.find("startSceneFromIcon bundleName:")!=s.npos) {
        k="launch_from_icon";a["package"]=token("bundleName:");p.anchor=true;
    } else if(s.find("JsUIAbility::On")!=s.npos) {
        auto marker=oh_frame_events::parse(starts("virtual ")?"H:"+std::string(s.substr(8)):"H:"+std::string(s));
        if(!*marker.phase)return false;
        k=std::string("ability_")+marker.phase;p.anchor=true;
    } else if(starts("bindApplication")) {
        k="bind";p.anchor=true;
    } else if(starts("perform")||starts("activity")) {
        static const std::regex life(R"(^(perform|activity)(Start|Resume|Pause|Stop)(?::([\w.$]+))?(?:[ |]|$))");
        std::smatch m;
        if(!std::regex_search(name,m,life))return false;
        k=m[1].str()+m[2].str();
        // Coarse activity callbacks and named perform callbacks often wrap
        // the same transition. Keep both facts and only cut at the named one.
        p.anchor=m[1].str()=="perform";
        if(m[3].matched)a["component"]=m[3].str();
    } else if(s.find("ReportEventFirstFrame app pid ")!=s.npos) {
        k="first_frame_report";number("subject_pid","app pid ");
    } else if(starts("ReceiveVsync ")) {
        k="receive_vsync";number("frame_id","vsyncId:");
    } else if(starts("Choreographer#doFrame ")||starts("Choreographer::doFrame ")) {
        k="do_frame";number("frame_id","doFrame ");
    } else if(starts("DrawFrames setSurfaceName ")) {
        k="render_surface";
    } else if(starts("DrawFrames ")||starts("DrawFrame ")||s=="DrawFrame") {
        k="render_frame";number("frame_id",starts("DrawFrames ")?"DrawFrames ":"DrawFrame ");
    } else if(starts("MSG_WINDOW_FOCUS_CHANGED")||starts("onWindowFocusChanged")||starts("windowFocusChanged")) {
        k="focus_change";a["state"]=token(s.substr(0,s.find_first_of(": =(")));
    } else if(s.find(" visibilityChanged oldVisibility=")!=s.npos) {
        k="visibility";a["before"]=token("oldVisibility=");a["after"]=token("newVisibility=");
    } else if(starts("OnBoundsSizeChanged")) {
        k="bounds";number("node_id","node:");number("width","width:");number("height","height:");
    } else if(starts("WindowScene::")&&s.find("StartingWindow")!=s.npos) {
        if(starts("WindowScene::AddChild"))k="starting_window_add";
        else if(starts("WindowScene::RemoveChild"))k="starting_window_remove";
        else return false;
    } else if(starts("INTERACTION_APP_JANK:")) {
        k="scene_jank";a["scene"]=token("sceneId");number("max_frame_ms","maxFrameTime=");
        number("reported_start_ms","startTime=");
        const auto pos=s.find("jankCount=[");
        if(pos!=s.npos) {
            Array counts;auto cursor=s.data()+pos+11,last=s.data()+s.size();
            while(cursor<last) {
                I n=0;const auto parsed=std::from_chars(cursor,last,n);
                if(parsed.ec!=std::errc{})break;
                counts.emplace_back(n);cursor=parsed.ptr;
                if(cursor==last||*cursor!=',')break;
                ++cursor;
            }
            if(cursor<last&&*cursor==']')a["buckets"]=std::move(counts);
        }
    } else if(starts("scale from (")||starts("translate from (")) {
        static const std::regex transform(R"(from \((-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?)\) to \((-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?)\))");
        std::smatch m;
        if(!std::regex_search(name,m,transform))return false;
        k=starts("scale")?"scale":"translate";
        a["from"]=Array{std::stod(m[1]),std::stod(m[2])};a["to"]=Array{std::stod(m[3]),std::stod(m[4])};
        number("node_id","id:");a["tag"]=token("tag:");
    } else if(starts("Animation start and current sceneId=")||starts("Animation end and current sceneId=")) {
        k=starts("Animation start")?"animation_start":"animation_end";a["scene"]=token("sceneId=");
    } else if(starts("CustomNodeUpdate name:")) {
        k="node_update";a["component"]=token("name:");number("node_id","id:");
    } else if(starts("LazyForEach active range")) {
        k="active_range";number("parent_id","parentId");number("first","start");number("last","end");
        number("cache_first","cacheStart");number("cache_last","cacheEnd");
    } else if(starts("OnImageLoadSuccess [")) {
        k="image_loaded";number("node_id","Success [");a["media"]=s.find("file://media/")!=s.npos;
    } else if(starts("FrameNode[")&&s.find("::RenderTask")!=s.npos) {
        k="render_task";number("node_id","[id:");number("parent_id","[parentId:");a["component"]=token("FrameNode[");
    } else {
        static constexpr std::pair<std::string_view,const char*> prefix[]={
            {"onPageShow","page_show"},{"onPageHide","page_hide"},{"NavDestinationChange","navigation"},
            {"draw-VRI[","draw"},{"drawLayer","draw_layer"},
            {"onFrameAvailable","buffer_available"},{"queueBuffer","queue_buffer"},
            {"layout","layout"},{"inflate","inflate"},{"RV Scroll","scroll"},{"RV CreateView","create_view"},
            {"RV onCreate","create_view"},{"RV OnLayout","list_layout"},{"RV Prefetch","prefetch"},
            {"androidx.compose.ui.platform.ComposeView","compose"},{"QueryThumbnail ","thumbnail_query"},
            {"StartDecoding","decode_start"},{"OnReachEnd","reach_end"},{"ScrollBy","scroll_by"}};
        for(auto [pattern,label]:prefix)if(starts(pattern)){k=label;break;}
        if(k.empty())return false;
    }
    return true;
}

// Stable callback semantics only. A focus message without a state is
// evidence of a transition, never evidence of gaining or losing focus.
inline std::string phase_identity(const Point& p,std::string& resumed) {
    if(p.end<p.stamp)return {};
    const auto param=[&](const char* key){
        const auto it=p.params.find(key);
        return it==p.params.end()?std::string():it->second.text();
    };
    if(p.kind.rfind("ability_",0)==0||p.kind=="page_show"||p.kind=="page_hide")return p.kind;
    if(p.kind.rfind("perform",0)==0) {
        const auto name=param("component");
        resumed=p.kind=="performResume"?name:std::string();
        return name.empty()?std::string():p.kind+":"+name;
    }
    if(p.kind=="focus_change") {
        const auto state=param("state");
        // A bare dispatcher message carries no focus state. Only pair it
        // in the context of the same observed foreground component.
        if(state.empty())return resumed.empty()?std::string():"focus_change:after:"+resumed;
        if(state=="true"||state=="1")return "focus_change:gain";
        if(state=="false"||state=="0")return "focus_change:loss";
    }
    if(p.kind=="visibility") {
        const auto from=param("before"),to=param("after");
        if(!from.empty()&&!to.empty()&&from!=to)return "visibility:"+from+":"+to;
    }
    return {};
}

inline void check(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation timeline cancelled");
}

inline Value scan(const facts::Store& store,const Value& source,const Value& query,
                  I start,I end,const ControlView& control,const Value* aligned=nullptr) {
    auto platform=source.at("analysis_platform").text();
    if(platform.empty())platform=source.at("platform").text();
    const bool mixed=platform=="guest",oh=platform=="harmony"||platform=="openharmony";
    const I origin=query.at("origin_ns").integer(-1),stop=query.at("operation_end_ns").integer(-1);
    const auto side=query.at("side").text(),app=query.at("application").text();
    const auto& owners=query.at("marker_pids");
    const auto& lane=query.at("drawing");
    const I thread=query.at("drawing_tid").integer();
    if((!mixed&&!oh&&platform!="android"&&platform!="aosp")||
       source.at("source_id").text().empty()||!std::holds_alternative<Object>(owners.data)||
       start>origin||stop<=origin||stop>end||(side!="target"&&side!="baseline"&&side!="single"))
        throw std::invalid_argument("invalid operation timeline source, scope or bounds");
    std::vector<Point> points;
    const auto observe=[&](const std::string& name,I stamp,I finish,I tid,I pid,I line) {
        const bool host=name.compare(0,2,"H:")==0;
        const std::string layer=mixed?(host?"host":"guest"):oh?"harmony":"android";
        const auto selected=owners.at(layer).integer();
        const bool owner=selected>0&&selected==pid;
        if(query.at("context").text()!="all"&&!owner&&!host&&!oh&&name.compare(0,12,"notifyMotion")&&name.compare(0,18,"publishMotionEvent"))return;
        Point p{stamp,tid,pid,line,finish,layer,{},{}};
        if(!describe(p,name))return;
        const auto& k=p.kind;
        if(!owner&&k!="touch"&&k!="input_notify"&&k!="input_dispatch"&&k!="launch_from_icon"&&
           k!="first_frame_report"&&k!="scene_jank"&&k!="bounds"&&k!="starting_window_add"&&
           k!="starting_window_remove"&&k!="scale"&&k!="translate"&&k!="animation_start"&&k!="animation_end"&&
           query.at("context").text()!="all")return;
        points.push_back(std::move(p));
    };
    for(const auto& [tid,calls]:store.function_threads()) {
        check(control);
        auto it=std::lower_bound(calls.begin(),calls.end(),start,[](const auto& f,I at){return f.start()<at;});
        for(;it!=calls.end()&&it->start()<end;++it) {
            if((it->line&4095)==0)check(control);
            observe(it->name,it->start(),it->closed?it->end():-1,tid,it->pid,it->line);
        }
    }
    for(const auto row:store.event_rows("instant_markers")) {
        const I t=row.at("timestamp_ns").integer();
        if(t>=start&&t<end)observe(row.at("name").text(),t,t,row.at("emitter_tid").integer(),
                                   row.at("process_id").integer(),row.at("source_line").integer());
    }
    std::stable_sort(points.begin(),points.end(),[](const Point& x,const Point& y) {
        return std::tie(x.stamp,x.line,x.tid)<std::tie(y.stamp,y.line,y.tid);
    });
    Array events,gestures,frames,callbacks,anchors,intervals;
    std::map<std::tuple<std::string,I,I,std::string,I>,std::size_t> contacts;
    std::map<std::pair<std::string,I>,I> previous;
    std::map<std::tuple<std::string,I,I>,I> images;
    std::map<std::string,I> counts;
    I incomplete=0,coordinate_points=0;
    std::map<std::string,std::string> resumed;
    for(auto& p:points) {
        check(control);
        const auto& k=p.kind;
        const auto id=I(events.size());
        const auto* process=store.process_id(p.tid);
        const auto selected=owners.at(p.layer).integer();
        const bool owner=selected>0&&selected==p.pid;
        const bool subject=k=="first_frame_report"&&selected>0&&p.params["subject_pid"].integer()==selected;
        const bool launch=k=="launch_from_icon"&&!app.empty()&&p.params["package"].text()==app;
        const bool inside=p.stamp>=origin&&p.stamp<stop;
        const auto phase=inside&&owner&&p.tid==thread?phase_identity(p,resumed[p.layer]):std::string();
        Value params=std::move(p.params);
        ++counts[k];
        bool contact=false;
        if(k=="touch") {
            const auto pointer=params.at("pointer").text(),action=params.at("action").text();
            if(!params.at("x").null())++coordinate_points;
            auto key=std::make_tuple(p.layer,p.pid,p.tid,pointer,params.at("window_id").integer(-1));
            if(pointer.empty())++incomplete;
            else if(action=="down") {
                contacts[key]=gestures.size();
                gestures.emplace_back(Object{{"start_ns",p.stamp},{"state","incomplete"},{"event_ids",Array{id}}});
            } else if(auto it=contacts.find(key);it!=contacts.end()) {
                auto& group=gestures[it->second];
                group["event_ids"].push(id);
                if(action=="up"||action=="cancel") {
                    contact=action=="up";
                    group["state"]=contact?"complete":"cancelled";
                    group["end_ns"]=p.stamp;
                    contacts.erase(it);
                }
            } else ++incomplete;
        }
        // Semantic intervals are per layer. Context is observable but never
        // expands operation time or supplies an analysis frame.
        if(!phase.empty()||(owner&&p.anchor&&k!="launch_from_icon")||launch||subject||
           (owner&&(k=="focus_change"||k=="page_show"||k=="page_hide"||k=="navigation"||
                     k.rfind("activity",0)==0||contact))) {
            const auto semantic=params.at("component").text();
            anchors.emplace_back(Object{{"event_id",id},{"timestamp_ns",p.stamp},{"kind",k},
                {"layer",p.layer},{"component",semantic},{"phase",phase},{"inside",inside},
                {"strength",!phase.empty()||(p.anchor&&p.end>=p.stamp)?"lifecycle":"reference"}});
            if(inside&&(p.anchor||!phase.empty())) {
                const auto key=std::make_pair(p.layer,selected);
                if(auto last=previous.find(key);last!=previous.end())intervals[last->second]["end_ns"]=p.stamp;
                previous[key]=I(intervals.size());
                intervals.emplace_back(Object{{"kind",k},{"start_ns",p.stamp},{"end_ns",stop},
                    {"layer",p.layer},{"event_id",id},{"basis","until_next_callback_or_operation_end"}});
            }
        }
        if(k=="image_loaded"||k=="render_task") {
            const I node=params.at("node_id").integer(-1);
            if(node>=0) {
                const auto key=std::make_tuple(p.layer,p.pid,node);
                if(k=="image_loaded")images[key]=id;
                else if(auto it=images.find(key);it!=images.end()&&params.at("component").text()=="Image") {
                    params["preceding_load_ref"]=it->second;
                    images.erase(it);
                }
            }
        }
        if(k=="do_frame"||k=="receive_vsync") {
            Value frame=Object{{"event_id",id},{"frame_id",params.at("frame_id")},{"callback_ns",p.stamp}};
            if(owner&&inside&&thread==p.tid&&p.end>=p.stamp) {
                if(auto it=previous.find({p.layer,selected});it!=previous.end())frame["behavior_index"]=it->second;
                callbacks.emplace_back(Object{{"_vnext_start_ns",p.stamp},{"_vnext_end_ns",p.end},
                    {"_operation_offset_us",(p.stamp-origin)/1000}});
                frame["offset_us"]=(p.stamp-origin)/1000;
            }
            frames.push_back(std::move(frame));
        }
        events.emplace_back(Object{{"timestamp_ns",p.stamp},{"offset_ns",p.stamp-origin},
            {"end_ns",p.end<0?Value():Value(p.end)},{"layer",p.layer},{"marker_pid",p.pid},
            {"thread_id",p.tid},{"process_id",process?Value(*process):Value()},{"source_line",p.line},
            {"scope",owner?"owner":subject?"subject":launch?"package":"context"},
            {"kind",k},{"params",std::move(params)}});
    }
    Array stages;
    std::map<I,std::pair<I,bool>> measurements;
    if(!lane.null()) {
        if(thread<=0||lane.at("source_id").text()!=source.at("source_id").text()||
           lane.at("origin_ns").integer(-1)!=origin||lane.at("thread_id").integer()!=thread||
           lane.at("duration_us").integer(-1)!=(stop-origin)/1000||lane.at("side").text()!=side)
            throw std::invalid_argument("drawing source, side, thread or operation clock mismatch");
        I cursor=0;
        for(const auto& span:lane.at("stages").items()) {
            const auto& cells=span.items();
            if(cells.size()!=5||cells[0].integer(-1)<cursor||cells[1].integer()<=cells[0].integer())
                throw std::invalid_argument("invalid drawing stage order");
            cursor=cells[1].integer();
            stages.push_back(span);
        }
        const auto points_text=lane.at("points").text();
        auto pos=points_text.data(),last=pos+points_text.size();
        while(pos<last) {
            I at=0,duration=0;
            auto field=std::from_chars(pos,last,at);
            if(field.ec!=std::errc{}||field.ptr==last||*field.ptr!=',')throw std::invalid_argument("invalid drawing timestamp");
            field=std::from_chars(field.ptr+1,last,duration);
            if(field.ec!=std::errc{}||field.ptr==last)throw std::invalid_argument("invalid drawing duration");
            pos=field.ptr;
            const bool jank=last-pos>=2&&pos[0]==','&&pos[1]=='1';
            if(jank)pos+=2;
            if(pos==last||*pos++!=';')throw std::invalid_argument("invalid drawing point");
            if(!measurements.emplace(at,std::make_pair(duration,jank)).second)
                throw std::invalid_argument("non-unique callback time in drawing lane");
        }
    } else if(aligned) {
        for(const auto& stage:aligned->at("stages").items()) {
            const auto& fields=stage.items();
            stages.emplace_back(Array(fields.begin(),fields.begin()+5));
        }
    } else stages=operation_analysis::single_drawing_stages(callbacks,(stop-origin+999)/1000,control);
    std::size_t stage=0;
    for(auto& f:frames) {
        const auto at=f.at("offset_us").integer(-1);
        if(at<0)continue;
        if(!lane.null()) {
            auto m=measurements.find(at);
            if(m==measurements.end())continue;
            f["duration_us"]=m->second.first;f["jank"]=m->second.second;
            measurements.erase(m);
        }
        while(stage<stages.size()&&stages[stage].items()[1].integer()<=at)++stage;
        if(stage<stages.size()&&stages[stage].items()[0].integer()<=at)f["stage_index"]=I(stage);
    }
    Object coverage;
    for(const auto& [kind,n]:counts)coverage[kind]=n;
    Value clock;
    if(!lane.null()&&measurements.empty()&&!callbacks.empty())
        clock=Object{{"source_id",source.at("source_id")},{"peer",lane.at("peer")},
            {"thread_id",thread},{"start_ns",origin},{"end_ns",stop},
            {"first_ns",callbacks.front().at("_vnext_start_ns")},{"missing",lane.at("missing")}};
    return Object{{"schema","operation-timeline/1"},{"source_id",source.at("source_id")},{"platform",platform},
        {"drawing_clock",std::move(clock)},
        {"side",side},{"application",app},{"execution_id",query.at("execution_id")},{"operation",query.at("operation")},{"marker_pids",owners},
        {"trace_integrity",store.metadata.at("trace_integrity")},{"clock","trace_ns"},{"origin_ns",origin},{"operation_end_ns",stop},{"duration_ns",stop-origin},
        {"requested_ns",Array{start,end}},{"trace_bounds_ns",Array{store.first,store.last}},
        {"events",std::move(events)},{"gestures",std::move(gestures)},{"frames",std::move(frames)},
        {"anchors",std::move(anchors)},{"behavior_intervals",std::move(intervals)},{"drawing_tid",thread},
        {"drawing_stages",std::move(stages)},{"drawing_basis",!lane.null()?"frame_matching":callbacks.empty()?"unknown":"single_density"},
        {"coverage",Object{{"counts",std::move(coverage)},{"unbound_lane_points",I(measurements.size())},
            {"touch_coordinates",coordinate_points?"observed":"not_observed"},{"orphan_contacts",incomplete},
            {"presentation","not_evaluated"},{"host_guest_frame_link",mixed?"unknown":"not_applicable"}}}};
}

// Compact projections only. Neither raw Trace events nor replay annotations
// participate in pair selection. Repeated landmarks stay reference-only.
inline Value compare(const Value& timelines,const ControlView& control) {
    const auto& t=timelines.at("target");
    const auto& b=timelines.at("baseline");
    for(const auto* side:{"target","baseline"}) {
        const auto& row=timelines.at(side);
        if(row.at("schema").text()!="operation-timeline/1"||row.at("side").text()!=side||
           !std::holds_alternative<Array>(row.at("anchors").data))throw std::invalid_argument("invalid operation timeline pair");
    }
    const auto& x=t.at("anchors").items();
    const auto& y=b.at("anchors").items();
    const auto key=[](const Value& a) {
        return std::make_tuple(a.at("layer").text(),a.at("kind").text(),a.at("component").text(),a.at("phase").text());
    };
    std::map<decltype(key(t)),std::array<int,2>> frequency;
    for(const auto& a:x)++frequency[key(a)][0];
    for(const auto& a:y)++frequency[key(a)][1];
    const bool scope=!t.at("application").text().empty()&&t.at("application").text()==b.at("application").text()&&
        t.at("platform").text()==b.at("platform").text()&&!t.at("execution_id").text().empty()&&
        t.at("execution_id").text()==b.at("execution_id").text()&&!t.at("operation").text().empty()&&
        t.at("operation").text()==b.at("operation").text();
    const auto loss=[](const Value& row) {
        return !row.at("trace_integrity").null()&&row.at("trace_integrity").at("status").text()=="loss_observed";
    };
    const bool partial=loss(t)||loss(b);
    const auto unique=[&](const Value& a){const auto& n=frequency.at(key(a));return n[0]==1&&n[1]==1;};
    const auto strong=[&](const Value& a,const Value& b) {
        return unique(a)&&a.at("strength").text()=="lifecycle"&&b.at("strength").text()=="lifecycle";
    };
    const auto gain=[&](std::size_t i,std::size_t j)->std::optional<std::array<double,2>> {
        if(key(x[i])!=key(y[j]))return std::nullopt;
        return std::array<double,2>{strong(x[i],y[j])?1.:0.,1.};
    };
    const auto matches=ordered_pairs<2>(x.size(),y.size(),gain,[&]{check(control);});
    Array pairs,ranges,unknown;
    std::vector<bool> left(x.size()),right(y.size());
    std::size_t next_x=0,next_y=0;
    bool previous=false;
    for(auto [i,j]:matches) {
        const auto& a=x[i];const auto& c=y[j];
        left[i]=true;right[j]=true;
        const bool inside=std::get<bool>(a.at("inside").data)&&std::get<bool>(c.at("inside").data);
        const bool confirmed=scope&&!partial&&strong(a,c);
        pairs.emplace_back(Object{{"target",a.at("event_id")},{"baseline",c.at("event_id")},
            {"kind",a.at("kind")},{"layer",a.at("layer")},{"in_operation",inside},
            {"status",confirmed?"confirmed":"reference"},
            {"reason",!scope?"scope_unverified":partial?"trace_loss":!unique(a)?"repeated":
                confirmed?"unique_ordered_lifecycle":"auxiliary_observation"}});
        if(confirmed&&inside&&previous&&i==next_x&&j==next_y&&a.at("layer").text()==x[i-1].at("layer").text()) {
            const auto l=x[i-1].at("timestamp_ns").integer(),r=a.at("timestamp_ns").integer();
            const auto u=y[j-1].at("timestamp_ns").integer(),v=c.at("timestamp_ns").integer();
            if(l<r&&u<v)ranges.emplace_back(Object{{"target_ns",Array{l,r}},{"baseline_ns",Array{u,v}},
                {"start_pair",I(pairs.size()-2)},{"end_pair",I(pairs.size()-1)},{"status","confirmed"}});
        }
        previous=confirmed&&inside;next_x=i+1;next_y=j+1;
    }
    for(int side=0;side<2;++side) {
        const auto& sequence=side?y:x;
        for(std::size_t i=0;i<sequence.size();++i)if(!(side?right:left)[i]) {
            const auto& a=sequence[i];
            unknown.emplace_back(Object{{"side",side?"baseline":"target"},{"event_id",a.at("event_id")},
                {"status","unknown"},{"reason",frequency.at(key(a))[1-side]?"order_or_count_conflict":"missing_counterpart"}});
        }
    }
    Array drawing;
    const auto peer=[](const Value& a,const Value& b) {
        const auto& clock=a.at("drawing_clock");
        if(clock.null()||clock.at("peer").null()||b.at("drawing_clock").null())return false;
        const auto& other=clock.at("peer");
        return other.at("source_id").text()==b.at("source_id").text()&&
            other.at("origin_ns").integer()==b.at("drawing_clock").at("start_ns").integer()&&
            other.at("thread_id").integer()==b.at("drawing_clock").at("thread_id").integer();
    };
    if(scope&&peer(t,b)&&peer(b,t)) {
        Value lane=Object{{"platform",t.at("platform")}};
        for(auto side:{"target","baseline"}) {
            lane[side]=timelines.at(side).at("drawing_clock");
            lane[side]["stages"]=timelines.at(side).at("drawing_stages");
        }
        drawing=operation_analysis::drawing_windows(lane,t.at("application").text(),5);
    }
    return Object{{"schema","operation-timeline-pair/1"},{"target_source",t.at("source_id")},
        {"drawing_ranges",std::move(drawing)},
        {"baseline_source",b.at("source_id")},{"target_duration_ns",t.at("duration_ns")},
        {"baseline_duration_ns",b.at("duration_ns")},{"event_pairs",std::move(pairs)},
        {"unpaired",std::move(unknown)},{"behavior_ranges",std::move(ranges)},
        {"outside_ranges","unknown"}};
}
}
