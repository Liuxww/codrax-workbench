#include "unit_frame_mechanism_tags.h"
#include "hitrace_name.h"
#include "marker_semantics.h"
#include "analysis_evidence.h"
#include "analysis_dependencies.h"
#include "aosp_markers.h"
#include "oh_frame_events.h"
#include "trace_source_metadata.h"
#include "unit_content_paths.h"
#include "unit_finding_projection.h"
#include <algorithm>
#include <cctype>
#include <charconv>

namespace perfsage::unit {
namespace {
using I = std::int64_t;
using facts::Array;
using facts::Object;
using facts::Value;
using finding_projection::member;

const Array& rows(const Value& value) {
    static const Array empty;
    const auto* array=std::get_if<Array>(&value.data);
    return array?*array:empty;
}

std::string lower(std::string_view name) {
    std::string result(name);
    for(auto& c:result)c=static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return result;
}

bool contains_folded(std::string_view value,std::string_view lowercase_token) {
    return std::search(value.begin(),value.end(),lowercase_token.begin(),lowercase_token.end(),
        [](unsigned char ch,char expected){return std::tolower(ch)==expected;})!=value.end();
}

I process_of(const facts::Store& store,I tid) {
    const auto* pid=store.process_id(tid);
    return pid?*pid:-1;
}

bool uses_accessibility(std::string_view name) {
    return name.find("accessibility")!=name.npos||name.find("accessibiliy")!=name.npos;
}

bool accessibility_interface(std::string_view name) {
    return name.find("android.view.accessibility.IAccessibilityManager")!=name.npos||
           name.find("android.view.accessibiliy.IAccessibilityManager")!=name.npos;
}

bool compiler_worker(std::string_view name) {
    // The trace may provide either the full thread name or Linux task comm.
    return name=="bisheng_cakend_compilation"||name=="bisheng_backend_compilation"||
           name=="bisheng_cakend_"||name=="bisheng_backend";
}

// A bare marker explicitly identifies a first draw on the owning thread.
// ArkUI also emits the flag on ordinary frames. Require a positive flag and
// its VSync ID before the marker can be attributed to an application frame.
bool first_draw_marker(std::string_view raw,I& identity) {
    if(raw.find("UIVsyncTask[")==raw.npos&&raw.find("FIRST_DRAW_FRAME")==raw.npos)return false;
    const auto name=hitrace_name(raw);
    if(name=="FIRST_DRAW_FRAME") {identity=-1;return true;}
    if(name.substr(0,12)!="UIVsyncTask[")return false;
    const auto flag=name.find("[firstDrawFrame:");
    if(flag==name.npos||name.substr(flag,18)!="[firstDrawFrame:1]"||
       name.find("[firstDrawFrame:",flag+1)!=name.npos)return false;
    const auto start=name.find("[vsyncID:");
    if(start==name.npos||name.find("[vsyncID:",start+1)!=name.npos)return false;
    const auto value=name.substr(start+9);
    const auto end=value.find(']');
    if(end==name.npos||end==0)return false;
    const auto parsed=std::from_chars(value.data(),value.data()+end,identity);
    return parsed.ec==std::errc{}&&parsed.ptr==value.data()+end&&identity>=0;
}

std::string_view drawn_window(std::string_view name) {
    return name.substr(0,9)=="draw-VRI["&&name.back()==']'?name.substr(5):std::string_view();
}

std::string_view relayout_window(std::string_view name) {
    if(name.substr(0,4)!="VRI[")return {};
    const auto end=name.find("]-relayoutWindow#");
    return end==name.npos?std::string_view():name.substr(0,end+1);
}

Span span_of(const Value& row) {
    return {member(row,"start_ns").integer(-1),member(row,"end_ns").integer(-1)};
}

Span intersection(Span a,Span b) {
    return {std::max(a.first,b.first),std::min(a.second,b.second)};
}

template<class Visit>
void visit_overlaps(const std::map<I,std::vector<Span>>& index,I id,Span window,Visit visit) {
    if(window.first>=window.second)return;
    const auto found=index.find(id);
    if(found==index.end())return;
    const auto& spans=found->second;
    for(auto it=std::lower_bound(spans.begin(),spans.end(),window.first,
                [](const Span& span,I start){return span.second<=start;});
            it!=spans.end()&&it->first<window.second;++it)
        visit(intersection(*it,window));
}

void collect_overlaps(const std::map<I,std::vector<Span>>& index,I id,Span window,std::vector<Span>& out) {
    visit_overlaps(index,id,window,[&](Span span){out.push_back(span);});
}

void collect_scheduled(const facts::Store& store,I tid,Span window,bool waiting,std::vector<Span>& out) {
    const auto& states=store.state_rows(tid);
    auto it=std::lower_bound(states.begin(),states.end(),window.first,
        [](const facts::State& state,I start){return state.end()<=start;});
    for(;it!=states.end()&&it->start()<window.second;++it)
        if(waiting?(it->kind==3||it->kind==4||it->kind==5):it->kind==1) {
            const auto span=intersection(window,{it->start(),it->end()});
            if(span.first<span.second)out.push_back(span);
        }
}

I duration(std::vector<Span> spans) {
    I total=0;
    for(const auto& [start,end]:interval_union(std::move(spans)))total+=end-start;
    return total;
}

using Points = std::map<I,std::vector<I>>;
bool has_point(const Points& index,I tid,Span window) {
    const auto found=index.find(tid);
    if(found==index.end())return false;
    const auto& points=found->second;
    const auto point=std::lower_bound(points.begin(),points.end(),window.first);
    return point!=points.end()&&*point<window.second;
}

const Value& metric_of(const ScopeDescriptor& scope) {
    const auto& metric=member(scope.observation,"metric");
    return std::holds_alternative<Object>(metric.data)?metric:scope.observation;
}

const FrameLink* application_frame(const ScopeDescriptor& scope) {
    const auto& metadata=member(metric_of(scope),"scope");
    const I start=member(metadata,"do_frame_start_ns").integer(-1);
    const I end=member(metadata,"do_frame_end_ns").integer(-1);
    const I identity=member(metadata,"do_frame_vsync_id").integer(-1);
    if(start>=0&&end>start&&identity>=0) {
        // The radar severity window may also overlap preceding callbacks.
        const auto observed=std::find_if(scope.frame_links.begin(),scope.frame_links.end(),[&](const auto& link) {
            return link.tid==scope.tid&&link.frame_identity==identity&&link.start_ns==start&&link.end_ns==end;
        });
        return observed==scope.frame_links.end()?nullptr:&*observed;
    }
    const FrameLink* selected=nullptr;
    bool ambiguous=false;
    for(const auto& link:scope.frame_links) {
        if(link.tid!=scope.tid||link.start_ns>=link.end_ns)continue;
        if(!selected||(selected->role!="exact_frame_identity"&&link.role=="exact_frame_identity")) {
            selected=&link;
            ambiguous=false;
        } else if((selected->role=="exact_frame_identity")== (link.role=="exact_frame_identity")&&
                  std::tie(selected->frame_identity,selected->start_ns,selected->end_ns)!=
                  std::tie(link.frame_identity,link.start_ns,link.end_ns))ambiguous=true;
    }
    return ambiguous?nullptr:selected;
}

using Visibility = std::vector<std::pair<I,bool>>;
struct AndroidActivityState {
    Visibility hidden;
    std::map<std::string,int> started;
    bool observed_bind=false;
    bool awaiting_start=false;

    void observe(std::string_view name,I time) {
        if(name=="bindApplication") {
            started.clear();
            observed_bind=true;
            awaiting_start=false;
        } else if(name=="activityStart"||name=="ActivityStart") {
            if(awaiting_start)observed_bind=false;
            awaiting_start=true;
        } else if(name.substr(0,13)=="performStart:") {
            if(name.size()==13)observed_bind=false;
            ++started[std::string(name.substr(13))];
            awaiting_start=false;
        } else if(name.substr(0,12)=="performStop:") {
            auto activity=started.find(std::string(name.substr(12)));
            if(activity==started.end())observed_bind=false;
            else if(--activity->second==0)started.erase(activity);
            hidden.emplace_back(time,observed_bind&&!awaiting_start&&started.empty());
            return;
        } else if(started.empty()||awaiting_start)observed_bind=false;
        hidden.emplace_back(time,false);
    }
};

bool hidden_during(const Visibility& states,Span frame,I lifetime_start) {
    const auto next=std::upper_bound(states.begin(),states.end(),frame.first,
        [](I stamp,const auto& event){return stamp<event.first;});
    if(next==states.begin()||!std::prev(next)->second||std::prev(next)->first<lifetime_start)return false;
    const auto last=std::prev(next);
    for(auto it=last;it!=states.begin()&&std::prev(it)->first==last->first;--it)
        if(!std::prev(it)->second)return false;
    for(auto it=next;it!=states.end()&&it->first<frame.second;++it)
        if(!it->second)return false;
    return true;
}

void record_window_visibility(std::map<std::string,Visibility>& windows,std::string_view name,I time) {
    constexpr std::string_view separator=" visibilityChanged oldVisibility=";
    const auto split=name.find(separator);
    if(split==name.npos||name.substr(0,4)!="VRI["||split<=5||name[split-1]!=']'||time<0)return;
    const auto flags=name.substr(split+separator.size());
    if(flags=="true newVisibility=false"||flags=="false newVisibility=false")
        windows[std::string(name.substr(0,split))].emplace_back(time,true);
    else if(flags=="true newVisibility=true"||flags=="false newVisibility=true")
        windows[std::string(name.substr(0,split))].emplace_back(time,false);
}

void poll(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("frame context indexing cancelled");
}

}

bool frame_context_tags_enabled(const Value& config) {
    const auto& setting=member(member(config,"analysis_policy"),"frame_context_tags");
    if(const auto* enabled=std::get_if<bool>(&setting.data))return *enabled;
    return true;
}

bool context_tag_frame(const ScopeDescriptor& scope) {
    const auto& metric=metric_of(scope);
    return scope.purpose=="jank"&&member(metric,"metric_kind").text()=="jank"&&member(metric,"count").integer()>0;
}

bool android_frame_platform(std::string_view platform) {
    return platform=="aosp"||platform=="android"||platform=="guest";
}

bool harmony_frame_platform(std::string_view platform) {
    return platform=="harmony"||platform=="openharmony"||platform=="ohos";
}

std::string mechanism_frame_platform(const ScopeDescriptor& scope,const Value& source) {
    auto platform=member(member(metric_of(scope),"scope"),"platform").text();
    if(platform.empty()||platform=="all")platform=member(source,"frame_platform").text();
    if(platform.empty()||platform=="all")platform=member(source,"platform").text();
    return platform;
}

Value frame_context_evidence(const ScopePlan& plan,const SourceSet& sources,const ControlView& control) {
    std::map<std::size_t,std::map<I,std::vector<const ScopeDescriptor*>>> candidates;
    for(const auto& scope:plan.scopes)
        if(context_tag_frame(scope)&&application_frame(scope))candidates[scope.source_index][scope.tid].push_back(&scope);
    std::map<std::pair<std::size_t,I>,std::vector<Span>> android_frames;
    std::map<std::tuple<std::size_t,I,bool>,std::vector<I>> callback_starts;
    for(const auto& frame:plan.frames->rows) {
        const auto source=candidates.find(frame.source_index);
        if(source==candidates.end()||!source->second.count(frame.tid))continue;
        if(frame.frame_platform==1||frame.frame_platform==2)
            callback_starts[{frame.source_index,frame.tid,frame.frame_platform==1}].push_back(frame.start_ns);
        if(frame.frame_platform==1)
            android_frames[{frame.source_index,frame.tid}].emplace_back(frame.start_ns,frame.end_ns);
    }
    for(auto& group:callback_starts)std::sort(group.second.begin(),group.second.end());
    Object result;
    for(const auto& [source_index,threads]:candidates) {
        poll(control);
        const auto source=sources.acquire(source_index);
        if(!source.store||!facts::trace_integrity_complete(*source.store))continue;
        const auto& store=*source.store;
        std::unique_ptr<ContentPathIndex> drops;
        std::set<I> processes;
        for(const auto& group:threads)processes.insert(process_of(store,group.first));
        std::map<std::pair<I,I>,std::vector<analysis::FrameFunctionRef>> render_frames;
        std::map<I,std::vector<I>> swap_witnesses,transaction_witnesses;
        std::map<I,std::vector<Span>> submissions;
        std::size_t seen=0;
        // Guest frames can share an OpenHarmony queue even in mixed-platform traces.
        for(const auto& [tid,functions]:store.function_threads()) {
            poll(control);
            const I pid=process_of(store,tid);
            const bool target=pid>0&&processes.count(pid);
            for(const auto& call:functions) {
                if((seen++&4095u)==0)poll(control);
                const auto name=hitrace_name(call.name());
                if(!drops&&call.closed&&name.rfind("DropBuffer name:",0)==0)
                    drops=std::make_unique<ContentPathIndex>(store,control,-1,true);
                if(!target)continue;
                if(!threads.count(tid)&&!call.asynchronous) {
                    const I id=analysis::render_frame_identity(call.name());
                    if(id>=0)render_frames[{pid,id}].push_back({tid,&call});
                }
                const bool swap=aosp::label(name,"eglSwapBuffers")||aosp::label(name,"swapBuffers")||
                    aosp::label(name,"eglSwapBuffersWithDamageKHR");
                const bool transaction=aosp::label(name,"MarshRSTransactionData");
                if(!swap&&!transaction&&name.find("queueBuffer")==name.npos&&name.find("QueueBuffer")==name.npos&&
                   name.find("FlushBuffer")==name.npos&&name.find("vkQueuePresent")==name.npos&&
                   name.find("QueuedBuffer")==name.npos&&name.find("SwapBuffers")==name.npos&&
                   name.find("swapBuffers")==name.npos)continue;
                submissions[pid].emplace_back(call.start(),call.closed?std::max(call.end(),call.start()+1):store.last);
                if(call.closed&&!call.asynchronous&&call.end()>call.start()) {
                    if(swap)swap_witnesses[tid].push_back(call.start());
                    if(transaction)transaction_witnesses[tid].push_back(call.start());
                }
            }
        }
        for(auto& [pid,spans]:submissions) {
            std::sort(spans.begin(),spans.end());
            I end=-1;
            for(auto& span:spans)span.second=end=std::max(end,span.second);
        }
        std::map<I,std::map<std::string,Visibility>> visibility;
        // Catalogue pass: callbacks include processes with no jank observation.
        std::map<I,AndroidActivityState> activity_states;
        std::map<I,I> resumed_process;
        std::vector<std::tuple<I,I,std::string>> activity_events;
        if(const auto* callbacks=store.metadata_family("android_activity_callbacks")) {
            for(const auto& callback:rows(*callbacks)) {
                const I tid=member(callback,"emitter_tid").integer(-1);
                if(tid<=0||process_of(store,tid)!=tid)continue;
                const auto name=member(callback,"name").text();
                const I start=member(callback,"start_ns").integer();
                const I end=member(callback,"end_ns").integer();
                if(name=="activityResume"||name=="ActivityResume") {
                    auto [owner,inserted]=resumed_process.emplace(end,tid);
                    if(!inserted&&owner->second!=tid)owner->second=-1;
                }
                activity_events.emplace_back(name.rfind("performStop:",0)==0?end:start,tid,name);
            }
            std::stable_sort(activity_events.begin(),activity_events.end(),
                [](const auto& a,const auto& b){return std::get<0>(a)<std::get<0>(b);});
            for(const auto& [time,pid,name]:activity_events)activity_states[pid].observe(name,time);
        }
        const auto* points=store.metadata_family("frame_context_points");
        for(const auto& point:points?rows(*points):rows(Value())) {
            if((seen++&4095u)==0)poll(control);
            const I tid=member(point,"emitter_tid").integer(-1);
            // ViewRootImpl logs on the window's owning thread. The marker
            // payload PID can be guest-local while the emitter TID is in the capture namespace.
            if(threads.count(tid))
                record_window_visibility(visibility[tid],member(point,"name").text(),member(point,"timestamp_ns").integer(-1));
        }
        for(const auto& [tid,scopes]:threads) {
            const I pid=process_of(store,tid);
            if(pid<=0)continue;
            auto& windows=visibility[tid];
            const auto observed=android_frames.find({source_index,tid});
            std::vector<I> resumes;
            const auto* lifecycles=store.metadata_family("thread_lifecycles");
            const auto& lifetimes=lifecycles?rows(lifecycles->at(std::to_string(tid))):rows(Value());
            std::vector<std::pair<I,std::string>> window_work;
            Visibility ability;
            std::vector<std::pair<I,std::string_view>> lifecycle;
            for(const auto& call:store.function_rows(tid)) {
                if((seen++&4095u)==0)poll(control);
                if(!call.closed||call.asynchronous)continue;
                auto name=hitrace_name(call.name());
                if(const auto window=drawn_window(name);!window.empty())
                    window_work.emplace_back(call.start(),std::string(window));
                else if(const auto layout=relayout_window(name);!layout.empty())
                    window_work.emplace_back(call.start(),std::string(layout));
                else if(name.substr(0,4)=="VRI[")
                    record_window_visibility(windows,name,call.start());
                else if(observed!=android_frames.end()&&(name=="activityResume"||name=="ActivityResume"))
                    resumes.push_back(call.end());
                else if(name.find("JsUIAbility::")!=name.npos&&(call.pid<=0||call.pid==pid)) {
                    if(name.substr(0,8)=="virtual ")name.remove_prefix(8);
                    const auto event=oh_frame_events::parse(std::string(name));
                    if(*event.lifecycle_name)lifecycle.emplace_back(call.end(),event.phase);
                }
            }
            std::stable_sort(lifecycle.begin(),lifecycle.end(),[](const auto& a,const auto& b){return a.first<b.first;});
            int active=0;
            bool foreground=false;
            for(const auto& [time,phase]:lifecycle) {
                if(phase=="start") {++active;foreground=false;}
                if(phase=="stop") {active=std::max(0,active-1);foreground=false;}
                if(phase=="resume")foreground=active==1;
                const bool background=phase=="pause"&&foreground&&active==1;
                if(phase=="pause")foreground=false;
                ability.emplace_back(time,background);
            }
            // The directory includes normal frames, which also consume the
            // first frame after resume even if they have no investigation card.
            std::map<Span,I> first_after_resume;
            if(!resumes.empty()) {
                auto& frames=observed->second;
                std::sort(frames.begin(),frames.end());
                for(const auto resume:resumes) {
                    const auto frame=std::lower_bound(frames.begin(),frames.end(),Span{resume,0});
                    if(frame!=frames.end()) {
                        auto& latest=first_after_resume[*frame];
                        latest=std::max(latest,resume);
                    }
                }
            }
            for(auto& [window,states]:windows)std::sort(states.begin(),states.end());
            for(const auto* scope:scopes) {
                if((seen++&4095u)==0)poll(control);
                const auto* frame=application_frame(*scope);
                const Span bounds{frame->start_ns,frame->end_ns};
                I lifetime_start=0,lifetime_end=store.last;
                for(const auto& life:lifetimes) {
                    const I begin=member(life,"start_ns").integer(-1);
                    const I end=member(life,"end_ns").integer(store.last);
                    if(begin>=0&&begin<=bounds.first&&bounds.first<end) {
                        lifetime_start=end>=bounds.second?begin:-1;
                        lifetime_end=end;
                        break;
                    }
                }
                if(lifetime_start<0)continue;
                const auto platform=mechanism_frame_platform(*scope,source.descriptor);
                const auto id=member(scope->observation,"observation_id").text();
                if(id.empty())continue;
                const bool android=android_frame_platform(platform);
                const auto& starts=callback_starts[{source_index,tid,android}];
                const auto next=std::upper_bound(starts.begin(),starts.end(),bounds.first);
                if(next!=starts.end()&&*next>=bounds.second&&*next<=lifetime_end&&store.first<=bounds.first) {
                    const auto& spans=submissions[pid];
                    const auto prior=std::lower_bound(spans.begin(),spans.end(),*next,
                        [](const Span& s,I stamp){return s.first<stamp;});
                    if(prior==spans.begin()||std::prev(prior)->second<=bounds.first) {
                        I emitter=tid;
                        if(android) {
                            emitter=-1;
                            const auto found=render_frames.find({pid,frame->frame_identity});
                            if(found!=render_frames.end()) {
                                const auto render=analysis::find_render_thread(store,tid,frame->frame_identity,
                                    bounds.first,*next,found->second);
                                if(render.status=="linked"&&render.task_start_ns>=bounds.first&&render.task_end_ns<=*next)
                                    emitter=render.thread_id;
                            }
                        }
                        const auto& witnesses=android?swap_witnesses:transaction_witnesses;
                        const auto witness=witnesses.find(emitter);
                        if(witness!=witnesses.end()) {
                            const auto first=std::lower_bound(witness->second.begin(),witness->second.end(),lifetime_start);
                            if(first!=witness->second.end()&&*first<lifetime_end)
                                result.try_emplace(id,Value::object()).first->second["drop"]=Object{
                                    {"id","not_presented_frame"},{"evidence",android?"no_render_submission":"no_rs_transaction"}};
                        }
                    }
                }
                if(drops&&drops->application_buffer_dropped(tid,bounds.first,bounds.second,control))
                    result.try_emplace(id,Value::object()).first->second["drop"]=
                        Object{{"id","not_presented_frame"},{"evidence","dropped_buffer_generation"}};
                if(platform=="openharmony"||platform=="harmony"||platform=="ohos") {
                    if(hidden_during(ability,bounds,lifetime_start))
                        result.try_emplace(id,Value::object()).first->second["background"]=
                            Object{{"id","background_frame"},{"evidence","ability_background"},
                            {"duration_ns",bounds.second-bounds.first}};
                } else if(android_frame_platform(platform)) {
                    const auto resume=first_after_resume.find(bounds);
                    if(resume!=first_after_resume.end()&&resume->second>=lifetime_start)
                        result.try_emplace(id,Value::object()).first->second["first"]=
                            Object{{"id","first_frame"},{"evidence","activity_resume_first_frame"}};
                    const auto state=activity_states.find(pid);
                    if(pid==tid&&state!=activity_states.end()&&hidden_during(state->second.hidden,bounds,lifetime_start)) {
                        Object tag{{"id","background_frame"},{"evidence","activities_stopped"},
                                   {"duration_ns",bounds.second-bounds.first}};
                        const auto next=resumed_process.upper_bound(bounds.first);
                        if(next!=resumed_process.begin()) {
                            const auto [stamp,other]=*std::prev(next);
                            if(other>0&&other!=pid&&stamp>=lifetime_start&&
                               (next==resumed_process.end()||next->first>=bounds.second)) {
                                tag["resumed_process_id"]=other;
                                tag["resume_end_ns"]=stamp;
                            }
                        }
                        result.try_emplace(id,Value::object()).first->second["background"]=std::move(tag);
                    }
                    if(windows.empty())continue;
                    const auto work=std::lower_bound(window_work.begin(),window_work.end(),bounds.first,
                        [](const auto& entry,I stamp){return entry.first<stamp;});
                    if(work==window_work.end()||work->first>=bounds.second)continue;
                    const auto& name=work->second;
                    const auto last=std::lower_bound(work,window_work.end(),bounds.second,
                        [](const auto& entry,I stamp){return entry.first<stamp;});
                    if(std::any_of(std::next(work),last,[&](const auto& entry){return entry.second!=name;}))continue;
                    const auto window=windows.find(name);
                    if(window!=windows.end()&&hidden_during(window->second,bounds,lifetime_start))
                        result.try_emplace(id,Value::object()).first->second["background"]=
                            Object{{"id","background_frame"},{"evidence","window_hidden"},
                            {"duration_ns",bounds.second-bounds.first}};
                    else if(window!=windows.end()) {
                        const auto first=std::lower_bound(window->second.begin(),window->second.end(),
                            std::make_pair(bounds.first,false));
                        const bool prior_visible=first!=window->second.begin()&&std::prev(first)->first>=lifetime_start&&
                            !std::prev(first)->second;
                        const auto last_state=std::lower_bound(first,window->second.end(),std::make_pair(bounds.second,false));
                        if(prior_visible||std::any_of(first,last_state,[](const auto& event){return !event.second;})) {
                            const auto entry=result.find(id);
                            if(entry!=result.end())std::get<Object>(entry->second.data).erase("background");
                        }
                    }
                }
            }
        }
    }
    return result;
}

bool explicitly_dropped_frame(const facts::Store& store,const ScopeDescriptor& scope,const Value& finding) {
    const auto* frame=application_frame(scope);
    const I pid=process_of(store,scope.tid);
    if(!frame||pid<=0||frame->frame_identity<=0||!facts::trace_integrity_complete(store))return false;
    const auto& validation=member(finding,"presentation_validation");
    std::set<std::string> layers;
    I incarnation=-1;
    for(const auto& item:rows(member(validation,"frames"))) {
        for(const auto& layer:rows(member(item,"layers"))) {
            const auto& surface=member(layer,"surface_frame");
            if(member(surface,"pid").integer(-1)!=pid||
               member(layer,"surface_token").integer(-1)!=frame->frame_identity)continue;
            const I upid=member(surface,"upid").integer(-1);
            const I start=member(surface,"start_ns").integer(-1),end=member(surface,"end_ns").integer(-1);
            if(start>=frame->end_ns||(end>=0&&end<=frame->start_ns))continue;
            const auto name=member(layer,"layer_name").text();
            if(upid<0||name.empty()||start<0||end<=start||
                (incarnation>=0&&incarnation!=upid)||!layers.insert(name).second||
                member(layer,"presentation_status").text()!="dropped")return false;
            incarnation=upid;
        }
    }
    return !layers.empty();
}

FrameMechanismIndex::FrameMechanismIndex(const facts::Store& store,const std::uint32_t* cancelled,
        bool android_runtime,bool harmony_runtime,bool context_tags) {
    for(const auto& [tid,name]:store.thread_names()) {
        if(android_runtime&&uses_accessibility(lower(name)))android_.accessibility_processes.insert(tid);
        if(harmony_runtime&&name=="accessibility"&&process_of(store,tid)==tid)
            harmony_.accessibility_processes.insert(tid);
        if(context_tags&&contains_folded(name,"hidumper"))test_threads_.insert(tid);
    }
    static const std::regex shader_pattern(shader_compile_pattern,std::regex::icase);
    static const std::regex reply_pattern(R"(^\s*binder[ _]+reply(?:$|[\s_(]))",std::regex::icase);
    std::size_t visited=0;
    for(const auto& [tid,functions]:store.function_threads()) {
        const I pid=process_of(store,tid);
        const auto* name=store.thread_name(tid);
        const bool accessibility_binder=android_.accessibility_processes.count(pid)&&name&&
            lower(*name).find("binder")!=std::string::npos;
        for(const auto& row:functions) {
            if((visited++&4095u)==0&&cancelled&&*cancelled)
                throw std::runtime_error("frame mechanism indexing cancelled");
            I frame_identity=-1;
            if(context_tags&&row.closed&&!row.asynchronous&&row.start()>=0&&
               first_draw_marker(row.name(),frame_identity))
                first_draw_points_[tid].emplace_back(row.start(),frame_identity);
            if(context_tags&&row.closed&&contains_folded(row.name(),"hidumper")) {
                if(!row.asynchronous&&row.end()>row.start())test_calls_[tid].emplace_back(row.start(),row.end());
                else test_points_[tid].push_back(row.start());
            }
            if(row.asynchronous||!row.closed)continue;
            const auto semantic=hitrace_name(row.name());
            if(harmony_runtime&&row.end()>row.start()) {
                const Span span{row.start(),row.end()};
                if(pid>0&&ark_jit_execution(semantic))harmony_.jit_by_process[pid].push_back(span);
                if(analysis::ark_gc_execution(semantic))harmony_.gc[tid].push_back(span);
                if(semantic=="SuspendTime::WaitGCFinished")harmony_.gc_wait[tid].push_back(span);
                if(aosp::label(semantic,"glCompileShader"))
                    harmony_.shader[tid].push_back(span);
            }
            if(!android_runtime)continue;
            if(accessibility_binder&&std::regex_search(semantic.begin(),semantic.end(),reply_pattern))
                reply_ends_.push_back(row.end());
            if(accessibility_interface(semantic)) {
                if(row.end()>row.start())accessibility_calls_[tid].emplace_back(row.start(),row.end());
                else if(row.end()==row.start())accessibility_points_[tid].push_back(row.start());
            }
            if(row.end()<=row.start())continue;
            const Span span{row.start(),row.end()};
            if(pid>0&&art_jit_execution(semantic))android_.jit_by_process[pid].push_back(span);
            if((contains_folded(semantic,"compile")||contains_folded(semantic,"pipeline")||
                    contains_folded(semantic,"creategpuprogram"))&&
                    std::regex_search(semantic.begin(),semantic.end(),shader_pattern))
                android_.shader[tid].push_back(span);
            // The reviewed execution/wait point names all carry a GC identifier.
            if(contains_folded(semantic,"gc")) {
                const auto kind=analysis::gc_marker_kind(row.name());
                if(kind==1)android_.gc[tid].push_back(span);
                if(kind==0)android_.gc_wait[tid].push_back(span);
            }
        }
    }
    for(auto* runtime:{&android_,&harmony_})
        for(auto* index:{&runtime->jit_by_process,&runtime->shader,&runtime->gc,&runtime->gc_wait})
            for(auto& entry:*index)entry.second=interval_union(std::move(entry.second));
    for(auto* index:{&accessibility_calls_,&test_calls_})
        for(auto& entry:*index)entry.second=interval_union(std::move(entry.second));
    if(context_tags)if(const auto* points=store.metadata_family("frame_context_points"))
        for(const auto& point:rows(*points)) {
            if((visited++&4095u)==0u&&cancelled&&*cancelled)
                throw std::runtime_error("frame mechanism indexing cancelled");
            if(contains_folded(member(point,"name").text(),"hidumper"))
                test_points_[member(point,"emitter_tid").integer()].push_back(member(point,"timestamp_ns").integer());
        }
    for(auto& entry:accessibility_points_)std::sort(entry.second.begin(),entry.second.end());
    for(auto& entry:test_points_)std::sort(entry.second.begin(),entry.second.end());
    for(auto& entry:first_draw_points_)std::sort(entry.second.begin(),entry.second.end());
    std::sort(reply_ends_.begin(),reply_ends_.end());
}

Value FrameMechanismIndex::tags(const facts::Store& store,const ScopeDescriptor& scope,
        const Value& finding,bool android_runtime,bool context_tags) const {
    const auto& runtime=android_runtime?android_:harmony_;
    const Span frame=span_of(finding);
    const auto* harmony_frame=android_runtime?nullptr:application_frame(scope);
    const Span runtime_frame=android_runtime?frame:harmony_frame?
        intersection(frame,{harmony_frame->start_ns,harmony_frame->end_ns}):Span{0,0};
    const I tid=member(finding,"thread_id").integer(-1);
    Spans shader,gc_execution,gc_wait,gc_blocker,shader_blocker,interface,wakeup_times,jit;
    bool interface_point=false,wakeup=false;
    Spans test_time;
    bool direct_test=false,dependent_name=false,dependent_call=false;
    const auto collect_test=[&](I thread,Span window,bool& matched) {
        matched|=has_point(test_points_,thread,window);
        visit_overlaps(test_calls_,thread,window,[&](Span span){
            matched=true;
            test_time.push_back(span);
        });
    };
    const auto dependency=[&](I thread,Span window) {
        if(window.first>=window.second)return;
        if(test_threads_.count(thread)) {
            dependent_name=true;
            test_time.push_back(window);
        }
        collect_test(thread,window,dependent_call);
    };
    const auto inspect=[&](I thread,Span window,const Value& part) {
        if(context_tags)collect_test(thread,window,direct_test);
        const auto runtime_window=intersection(window,runtime_frame);
        collect_overlaps(runtime.shader,thread,runtime_window,shader);
        visit_overlaps(runtime.gc,thread,runtime_window,[&](Span span){collect_scheduled(store,thread,span,false,gc_execution);});
        visit_overlaps(runtime.gc_wait,thread,runtime_window,[&](Span span){collect_scheduled(store,thread,span,true,gc_wait);});
        if(android_runtime) {
            collect_overlaps(accessibility_calls_,thread,window,interface);
            interface_point|=has_point(accessibility_points_,thread,window);
        }
        const auto& sleep=member(part,"sleep_investigation");
        const auto inspect_edges=[&](const Value& graph) {
            for(const auto& edge:rows(member(graph,"edges"))) {
                const auto waker=member(edge,"waker_tid").integer(-1);
                const auto span=intersection(window,span_of(edge));
                if(context_tags)dependency(waker,span);
                const auto wake_span=intersection(span,runtime_window);
                if(runtime.accessibility_processes.count(process_of(store,waker))&&
                   (android_runtime||wake_span.first<wake_span.second)) {
                    wakeup=true;
                    if(wake_span.first<wake_span.second)wakeup_times.push_back(wake_span);
                }
            }
        };
        inspect_edges(member(part,"wakeup_source_graph"));
        for(const auto& segment:rows(member(sleep,"segments")))
            inspect_edges(member(segment,"wakeup_source_graph"));
        for(const auto& blocker:rows(member(sleep,"blocker_ranking"))) {
            if(member(blocker,"contribution_ns").integer(0)<=0)continue;
            const I worker=member(blocker,"thread_id").integer(-1);
            const auto* name=store.thread_name(worker);
            for(const auto& range:rows(member(blocker,"intervals"))) {
                const auto blocked=intersection(window,span_of(range));
                if(blocked.first>=blocked.second)continue;
                if(context_tags)dependency(worker,blocked);
                const auto runtime_blocked=intersection(blocked,runtime_window);
                if(runtime_blocked.first>=runtime_blocked.second)continue;
                if(name&&compiler_worker(*name))shader_blocker.push_back(runtime_blocked);
                visit_overlaps(runtime.gc,worker,runtime_blocked,[&](Span span){collect_scheduled(store,worker,span,false,gc_blocker);});
            }
        }
        if(context_tags) {
            const auto& scene=member(member(part,"native_frame_work_facts"),"scenario_evidence");
            for(const auto& lock:rows(member(scene,"lock_owner_observations"))) {
                const I owner=member(lock,"thread_id").integer(-1);
                for(const auto& interval:rows(member(lock,"intervals")))
                    dependency(owner,intersection(window,span_of(interval)));
            }
        }
    };
    inspect(tid,frame,finding);
    for(const auto& component:rows(member(finding,"frame_components"))) {
        if(member(component,"thread_role").text()!="render")continue;
        const auto& part=member(component,"finding");
        inspect(member(component,"thread_id").integer(-1),intersection(frame,span_of(part)),part);
    }
    Array result;
    const auto add=[&](const char* id,const char* evidence,I measured_ns) {
        Object tag{{"id",id},{"evidence",evidence}};
        if(measured_ns>=0)tag["duration_ns"]=measured_ns;
        result.emplace_back(std::move(tag));
    };
    if(context_tags&&harmony_frame) {
        const auto* app=harmony_frame;
        const auto thread=first_draw_points_.find(app->tid);
        if(thread!=first_draw_points_.end()) {
            const auto& points=thread->second;
            const auto first=std::lower_bound(points.begin(),points.end(),Span{app->start_ns,-1});
            for(auto point=first;point!=points.end()&&point->first<app->end_ns;++point)
                if(point->second==-1||point->second==app->frame_identity) {
                    add("first_frame","first_draw_marker",-1);
                    break;
                }
        }
    }
    if(direct_test||dependent_name||dependent_call)
        add("test_influenced_frame",direct_test?"hidumper_frame_call":
            dependent_name?"hidumper_dependency_thread":"hidumper_dependency_call",
            test_time.empty()?-1:duration(std::move(test_time)));
    if(wakeup)add("accessibility_wakeup","wakeup_chain",wakeup_times.empty()?-1:duration(std::move(wakeup_times)));
    else if(interface_point||!interface.empty())
        add("accessibility_wakeup","frame_interface",interface.empty()?-1:duration(std::move(interface)));
    else if(const auto next=std::upper_bound(reply_ends_.begin(),reply_ends_.end(),frame.first);
            android_runtime&&next!=reply_ends_.begin()&&frame.first-*std::prev(next)<=70'000'000)
        add("accessibility_wakeup","binder_reply_70ms",frame.first-*std::prev(next));
    const auto& rs_cache=member(scope.observation,"rs_shader_cache");
    const bool rs_shader=harmony_frame&&member(rs_cache,"thread_id").integer(-1)==harmony_frame->tid&&
        span_of(rs_cache)==Span{harmony_frame->start_ns,harmony_frame->end_ns};
    if(rs_shader)for(const auto& work:rows(member(rs_cache,"work")))shader.push_back(span_of(work));
    if(!shader.empty()||!shader_blocker.empty()) {
        const auto* evidence=rs_shader?"rs_shader_cache":shader.empty()?"compilation_dependency":"frame_shader";
        shader.insert(shader.end(),shader_blocker.begin(),shader_blocker.end());
        add("shader_compile",evidence,duration(std::move(shader)));
    }
    collect_overlaps(runtime.jit_by_process,process_of(store,tid),runtime_frame,jit);
    if(!jit.empty())add("jit_compile","process_overlap",duration(std::move(jit)));
    if(!gc_execution.empty()||!gc_wait.empty()||!gc_blocker.empty()) {
        const auto* evidence=!gc_execution.empty()?"frame_gc":!gc_wait.empty()?"gc_wait":"gc_dependency";
        gc_execution.insert(gc_execution.end(),gc_wait.begin(),gc_wait.end());
        gc_execution.insert(gc_execution.end(),gc_blocker.begin(),gc_blocker.end());
        add("gc_activity",evidence,duration(std::move(gc_execution)));
    }
    return result;
}

}
