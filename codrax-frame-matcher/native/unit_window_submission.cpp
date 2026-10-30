#include "unit_window_submission.h"
#include "unit_content_paths.h"
#include "marker_semantics.h"
#include "analysis_dependencies.h"
#include <algorithm>
#include <charconv>
#include <cstdlib>
#include <map>
#include <regex>
#include <set>
#include <stdexcept>
#include <tuple>
#include <vector>

extern "C" int perfsage_window_submissions(const std::int64_t*,std::size_t,int,int,int,int,std::int64_t*);

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;using facts::Function;
const Value& get(const Value& row,const char* key) {
    static const Value missing;const auto* fields=std::get_if<Object>(&row.data);
    if(!fields)return missing;const auto found=fields->find(key);return found==fields->end()?missing:found->second;
}
I number(const Value& row,const char* key,I fallback=-1){return get(row,key).integer(fallback);}
void check(const ControlView& control){if(control.cancelled&&*control.cancelled)throw std::runtime_error("window submission cancelled");}
struct Event {I tid,pid,identity;const Function* call;};
bool event_order(const Event& a,const Event& b){return std::tie(a.call->start,a.tid,a.call->end)<std::tie(b.call->start,b.tid,b.call->end);}
Value project_event(const Event& row) {
    return Object{{"thread_id",row.tid},{"process_id",row.pid},{"start_ns",row.call->start},
        {"end_ns",row.call->end},{"name",row.call->name},{"source_line",row.call->line}};
}
I identity(const std::string& name) {
    static const std::regex pattern(R"((?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)\s+([0-9]+)\b)",std::regex::icase);
    std::smatch match;if(!std::regex_search(name,match,pattern))return -1;
    const auto value=match[1].str();I result=-1;
    const auto parsed=std::from_chars(value.data(),value.data()+value.size(),result);
    return parsed.ec==std::errc()&&parsed.ptr==value.data()+value.size()?result:-1;
}
std::string frame_id(const Value& frame) {
    const auto id=number(frame,"frame_identity");return id>=0?std::to_string(id):std::to_string(number(frame,"start_ns"));
}
struct MarkerIndex {
    std::vector<Event> rows;std::vector<I> prefix_end;
    void finish(){std::stable_sort(rows.begin(),rows.end(),event_order);I maximum=-1;
        for(const auto& row:rows){maximum=std::max(maximum,row.call->end);prefix_end.push_back(maximum);}}
    Array overlap(I start,I end) const {
        Array out;const auto first=std::upper_bound(prefix_end.begin(),prefix_end.end(),start);
        for(auto i=std::size_t(first-prefix_end.begin());i<rows.size()&&rows[i].call->start<end;++i)
            if(rows[i].call->end>start)out.push_back(project_event(rows[i]));
        return out;
    }
};
}

struct WindowSubmissionIndex::Data {
    const facts::Store* store;
    std::map<std::pair<I,I>,std::vector<Event>> frames;
    std::map<std::pair<I,I>,std::vector<I>> frame_prefix_end;
    std::map<I,MarkerIndex> markers;
    std::map<std::pair<I,I>,std::vector<Event>> thread_markers;
    std::map<I,std::set<I>> render_threads;
    std::map<I,std::vector<Event>> application_frames;
    std::map<I,MarkerIndex> blocking_calls;
    std::map<I,std::vector<Event>> unclosed_frames;
};

WindowSubmissionIndex::WindowSubmissionIndex(const facts::Store& store,const ControlView& control) {
    auto data=std::make_shared<Data>();data->store=&store;
    static const std::regex swap(R"((?:^|[#.: ])(?:egl)?swapBuffers(?:WithDamageKHR)?(?:$|[ (]))",std::regex::icase);
    static const std::regex render_name(R"(renderthread)",std::regex::icase);
    static const std::regex blocking(R"(lock contention|monitor contention|binder transaction|transact\[|wait for completion)",std::regex::icase);
    std::size_t visited=0;
    for(const auto& thread:store.function_threads()) {
        const auto* owner=store.process_id(thread.first);const auto* name=store.thread_name(thread.first);
        if(owner&&name&&std::regex_search(*name,render_name))data->render_threads[*owner].insert(thread.first);
        for(const auto& call:thread.second) {
            if((visited++&4095u)==0)check(control);
            if(!call.closed&&!call.asynchronous&&analysis::application_frame_identity(call.name)>=0)
                data->unclosed_frames[thread.first].push_back({thread.first,call.pid,-1,&call});
            if(!call.closed||call.end<=call.start||call.asynchronous||perfsage::non_stack_marker(call.name,call.asynchronous))continue;
            const I pid=call.pid>0?call.pid:owner?*owner:-1;if(pid<=0)continue;
            const I main_id=analysis::application_frame_identity(call.name);
            if(main_id>=0)data->application_frames[thread.first].push_back({thread.first,pid,main_id,&call});
            if(std::regex_search(call.name,blocking))data->blocking_calls[thread.first].rows.push_back({thread.first,pid,-1,&call});
            if(name&&std::regex_search(*name,render_name))data->render_threads[pid].insert(thread.first);
            const I id=identity(call.name);Event event{thread.first,pid,id,&call};
            if(id>=0){data->frames[{pid,id}].push_back(event);data->render_threads[pid].insert(thread.first);}
            else if(std::regex_search(call.name,swap)) {
                data->markers[pid].rows.push_back(event);
                data->thread_markers[{pid,thread.first}].push_back(event);
            }
        }
    }
    for(auto& group:data->frames) {
        std::stable_sort(group.second.begin(),group.second.end(),event_order);
        auto& prefix=data->frame_prefix_end[group.first];prefix.reserve(group.second.size());I maximum=-1;
        for(const auto& row:group.second){maximum=std::max(maximum,row.call->end);prefix.push_back(maximum);}
    }
    for(auto& group:data->application_frames)std::stable_sort(group.second.begin(),group.second.end(),event_order);
    for(auto& group:data->unclosed_frames)std::stable_sort(group.second.begin(),group.second.end(),event_order);
    for(auto& group:data->blocking_calls)group.second.finish();
    for(auto& group:data->thread_markers)std::stable_sort(group.second.begin(),group.second.end(),event_order);
    for(auto& group:data->markers) {
        const auto owners=data->render_threads.find(group.first);
        auto& rows=group.second.rows;
        rows.erase(std::remove_if(rows.begin(),rows.end(),[&](const Event& event){
            return owners==data->render_threads.end()||!owners->second.count(event.tid);
        }),rows.end());
        group.second.finish();
    }
    data_=std::move(data);
}

FramePipelineWork WindowSubmissionIndex::pipeline_work(const Value& frame,const Value& paths,const ControlView& control) const {
    check(control);FramePipelineWork work;
    const I tid=number(frame,"thread_id"),id=number(frame,"frame_identity"),a=number(frame,"start_ns"),b=number(frame,"end_ns");
    if(tid<=0||a<0||b<=a)return work;
    work.ranges.push_back({tid,a,b});
    const auto* pid=data_->store->process_id(tid);
    if(pid&&id>=0) {
        const auto found=data_->frames.find({*pid,id});
        std::vector<analysis::FrameFunctionRef> candidates;
        // Same-frame rendering may begin after doFrame returns. Bound the
        // identity lookup by the next application frame (or one second at a
        // trace tail); the shared resolver retains process/ambiguity gates.
        I association_end=b;
        const auto mains=data_->application_frames.find(tid);
        if(mains!=data_->application_frames.end()) {
            const auto next=std::upper_bound(mains->second.begin(),mains->second.end(),a,
                [](I time,const Event& row){return time<row.call->start;});
            association_end=next!=mains->second.end()?std::max(b,next->call->start):
                std::max(b,a<=I{9007198254740991}?a+I{1000000000}:b);
        }
        if(found!=data_->frames.end()) {
            const auto& prefix=data_->frame_prefix_end.at(found->first);
            const auto first=std::size_t(std::upper_bound(prefix.begin(),prefix.end(),a)-prefix.begin());
            for(std::size_t i=first;i<found->second.size();++i) {
                const auto& row=found->second[i];if(row.call->start>=association_end)break;
                if(row.tid==tid||row.call->end<=a)continue;
                candidates.push_back({row.tid,row.call});
                if(candidates.size()==2)break; // Two exact rows already prove ambiguity.
            }
        }
        const auto render=analysis::find_render_thread(*data_->store,tid,id,a,association_end,candidates);
        if(render.status=="linked"&&render.task_end_ns>render.task_start_ns) {
            work.stages|=2;work.ranges.push_back({render.thread_id,render.task_start_ns,render.task_end_ns});
        }
    }
    bool matched_fence=false;
    for(const auto& path:paths.items()) {
        const auto& app=get(path,"application_frame");
        if(get(path,"association").text()!="fence_frame_pipeline"||number(app,"thread_id")!=tid||
           number(app,"start_ns")!=a||number(app,"end_ns")!=b)continue;
        work.ranges.clear();work.stages=0;matched_fence=true;
        for(const auto& stage:get(path,"pipeline_stages").items()) {
            const I t=number(stage,"thread_id"),s=number(stage,"start_ns"),e=number(stage,"end_ns");
            const auto role=get(stage,"role").text();if(t<=0||s<0||e<=s)continue;
            work.stages|=role=="application"?1:role=="render"?2:role=="rs_main"?8:role=="rs_render"?16:4;
            work.ranges.push_back({t,s,e});
        }
        break;
    }
    if(!matched_fence)for(const auto& path:paths.items()) {
        const auto& app=get(path,"application_frame");
        const auto association=get(path,"association").text();
        if(association=="renderthread_ipc_request_next_vsync") {
            const auto& source=get(path,"render");
            if(!(work.stages&2)||!std::any_of(work.ranges.begin(),work.ranges.end(),[&](const auto& range){
                return range.tid==number(source,"thread_id")&&range.start_ns==number(source,"start_ns")&&
                    range.end_ns==number(source,"end_ns");}))continue;
        }
        if((association!="binder_queue_sequence_cycle_batch"&&association!="rs_transaction_cycle"&&
            association!="renderthread_ipc_request_next_vsync")||
            number(app,"thread_id")!=tid||number(app,"start_ns")!=a||number(app,"end_ns")!=b)continue;
        if(association=="rs_transaction_cycle"||association=="renderthread_ipc_request_next_vsync") {
            for(const auto& stage:get(path,"pipeline_stages").items()) {
                const I t=number(stage,"thread_id"),s=number(stage,"start_ns"),e=number(stage,"end_ns");
                const auto role=get(stage,"role").text();
                if(t>0&&s>=0&&e>s) {
                    work.stages|=role=="rs_main"?8:role=="rs_render"?16:(role=="vsync_request"||role=="ipc")?32:4;
                    work.ranges.push_back({t,s,e});
                }
            }
            continue;
        }
        for(const auto* role:{"composition","commit"}) {
            const auto& point=get(path,role);const I t=number(point,"thread_id"),s=number(point,"start_ns"),e=number(point,"end_ns");
            if(t>0&&s>=0&&e>s){work.stages|=4;work.ranges.push_back({t,s,e});}
        }
    }
    std::sort(work.ranges.begin(),work.ranges.end(),[](const auto& x,const auto& y){
        return std::tie(x.tid,x.start_ns,x.end_ns)<std::tie(y.tid,y.start_ns,y.end_ns);});
    std::vector<ThreadRange> disjoint;
    for(const auto& range:work.ranges) {
        if(!disjoint.empty()&&disjoint.back().tid==range.tid&&range.start_ns<=disjoint.back().end_ns)
            disjoint.back().end_ns=std::max(disjoint.back().end_ns,range.end_ns);
        else disjoint.push_back(range);
    }
    work.ranges=std::move(disjoint);
    std::vector<std::pair<I,I>> spans;for(const auto& range:work.ranges)spans.emplace_back(range.start_ns,range.end_ns);
    std::sort(spans.begin(),spans.end());I left=-1,right=-1;
    for(const auto& span:spans) {
        if(left<0){left=span.first;right=span.second;}
        else if(span.first<=right)right=std::max(right,span.second);
        else {work.duration_ns+=right-left;left=span.first;right=span.second;}
    }
    if(left>=0)work.duration_ns+=right-left;
    return work;
}

std::vector<Value> WindowSubmissionIndex::neighbours(const Value& frame,const ControlView& control) const {
    check(control);std::vector<Value> out;const I tid=number(frame,"thread_id"),a=number(frame,"start_ns"),b=number(frame,"end_ns");
    const auto found=data_->application_frames.find(tid);if(found==data_->application_frames.end())return out;
    const auto& rows=found->second;
    auto point=std::lower_bound(rows.begin(),rows.end(),a,[](const Event& row,I time){return row.call->start<time;});
    const auto position=std::size_t(point-rows.begin());const auto first=position>4?position-4:0;
    std::set<std::tuple<I,I,I>> seen;
    for(std::size_t i=first;i<rows.size()&&i<position+5;++i) {
        const auto& row=rows[i];const auto& call=*row.call;
        if((call.start==a&&call.end==b)||std::llabs(call.start-a)>1000000000LL)continue;
        if(!seen.emplace(row.identity,call.start,call.end).second)continue;
        out.emplace_back(Object{{"thread_id",tid},{"frame_identity",row.identity},
            {"process_id",row.pid},{"start_ns",call.start},{"end_ns",call.end}});
    }
    return out;
}

Value WindowSubmissionIndex::pre_frame_scope(const Value& frame,const ControlView& control) const {
    check(control);
    const I tid=number(frame,"thread_id"),a=number(frame,"start_ns"),b=number(frame,"end_ns"),pid=number(frame,"process_id");
    const I lower=std::max<I>(data_->store->first,std::max<I>(0,a-1000000000LL));
    Value previous,nearest;
    for(const auto& candidate:neighbours(frame,control)) {
        if(number(candidate,"end_ns")<=a&&number(candidate,"end_ns")>=lower&&
                (nearest.null()||number(candidate,"end_ns")>number(nearest,"end_ns")))nearest=candidate;
        if(number(candidate,"process_id")==pid&&number(candidate,"end_ns")<=a&&
                number(candidate,"end_ns")>=lower&&
                (previous.null()||number(candidate,"end_ns")>number(previous,"end_ns")))previous=candidate;
    }
    const bool process_mismatch=!nearest.null()&&number(nearest,"process_id")!=pid;
    if(process_mismatch)previous=Value();
    const I start=process_mismatch?a:previous.null()?lower:number(previous,"end_ns");
    bool complete=!previous.null();std::string reason=complete?"observed_previous_complete_frame":"previous_frame_not_observed_within_bound";
    if(process_mismatch)reason="previous_frame_process_mismatch";
    Array gaps;if(!complete)gaps.emplace_back(reason);
    const auto unfinished=data_->unclosed_frames.find(tid);
    if(unfinished!=data_->unclosed_frames.end()) {
        auto it=std::lower_bound(unfinished->second.begin(),unfinished->second.end(),lower,
            [](const Event& row,I stamp){return row.call->start<stamp;});
        if(it!=unfinished->second.end()&&it->call->start<a&&it->pid==pid){complete=false;reason="previous_frame_unclosed";gaps.emplace_back(reason);}
    }
    std::vector<std::pair<I,I>> blocked;
    const auto blocking=data_->blocking_calls.find(tid);
    if(blocking!=data_->blocking_calls.end())for(const auto& call:blocking->second.overlap(start,a))
        if(number(call,"process_id")==pid)blocked.emplace_back(std::max(start,number(call,"start_ns")),std::min(a,number(call,"end_ns")));
    std::sort(blocked.begin(),blocked.end());
    std::vector<std::pair<I,I>> merged;
    for(const auto& span:blocked) {
        if(!merged.empty()&&span.first<=merged.back().second)merged.back().second=std::max(merged.back().second,span.second);
        else merged.push_back(span);
    }
    const auto& states=data_->store->state_rows(tid);
    auto state=std::lower_bound(states.begin(),states.end(),start,[](const facts::State& row,I stamp){return row.end<=stamp;});
    I cursor=start,first_work=a,first_unknown=a,active=0,sleep=0,blocking_ns=0,unknown=0;std::size_t visited=0;
    for(;state!=states.end()&&state->start<a;++state) {
        if((visited++&1023u)==0)check(control);
        const I left=std::max(cursor,state->start),right=std::min(a,state->end);
        if(right<=left)continue;
        if(left>cursor){unknown+=left-cursor;first_unknown=std::min(first_unknown,cursor);}
        if(state->kind==1||state->kind==2||state->kind==4||state->kind==5) {
            active+=right-left;first_work=std::min(first_work,left);
        }
        else if(state->kind==3) {
            // Unattributed Sleep is not counted as work. It must not discard
            // observed work earlier in the same frame, including lock waits.
            I at=left;
            auto first=std::upper_bound(merged.begin(),merged.end(),left,
                [](I stamp,const std::pair<I,I>& span){return stamp<span.second;});
            for(;first!=merged.end()&&first->first<right;++first) {
                const auto& span=*first;
                if(span.first>at)sleep+=span.first-at;
                const I begin=std::max(at,span.first),end=std::min(right,span.second);
                blocking_ns+=end-begin;first_work=std::min(first_work,begin);at=end;
            }
            if(at<right)sleep+=right-at;
        } else {unknown+=right-left;first_unknown=std::min(first_unknown,left);}
        cursor=right;
    }
    if(cursor<a){unknown+=a-cursor;first_unknown=std::min(first_unknown,cursor);}
    if(unknown){complete=false;reason="scheduler_coverage_incomplete";gaps.emplace_back(reason);}
    // Query the real incomplete frame context together with its known work.
    // Unknown time never contributes to accounted_duration_ns or admission.
    if(!previous.null()&&active+blocking_ns>0)first_work=std::min(first_work,first_unknown);
    return Object{{"schema","window-pre-frame-scope/1"},{"status",complete?"complete":"incomplete"},
        {"reason",reason},{"coverage_gaps",std::move(gaps)},{"complete",complete},{"thread_id",tid},{"previous_frame",previous},
        {"lookback_limit_ns",I(1000000000)},{"start_ns",start},{"end_ns",a},
        {"active_ns",active},{"unattributed_sleep_ns",sleep},{"blocking_ns",blocking_ns},{"unknown_ns",unknown},
        {"included_start_ns",first_work},{"included_end_ns",b},{"pre_frame_included_ns",active+blocking_ns},
        {"accounted_duration_ns",active+blocking_ns+b-a},
        {"combined_duration_ns",b-first_work},{"basis","observed_frame_work"},{"causal_claim",false}};
}

Value WindowSubmissionIndex::project(const Value& input,I start,I end,const ControlView& control) const {
    check(control);const auto* source_frames=std::get_if<Array>(&input.data);
    if(!source_frames)throw std::invalid_argument("window application frames must be an array");
    auto frames=*source_frames;
    std::stable_sort(frames.begin(),frames.end(),[](const Value& a,const Value& b){
        return std::make_tuple(number(a,"start_ns"),number(a,"end_ns"),number(a,"thread_id"))<
               std::make_tuple(number(b,"start_ns"),number(b,"end_ns"),number(b,"thread_id"));});
    std::set<I> owners,processes,missing_owners;bool harmony=!frames.empty();
    for(const auto& frame:frames) {
        const I tid=number(frame,"thread_id");owners.insert(tid);
        I pid=number(frame,"process_id");if(pid<=0)if(const auto* owner=data_->store->process_id(tid))pid=*owner;
        if(pid>0)processes.insert(pid);else missing_owners.insert(tid);
        harmony&=get(frame,"platform").text()=="harmony";
    }
    Value swaps=Object{{"status","application_identity_unresolved"},{"markers",Array{}},{"window_markers",Array{}},
        {"thread_ids",Array{}},{"frame_submissions",Array{}},{"attribution","application_identity_unresolved"},
        {"marker_available",false},{"frame_id_link_available",false},{"association","frame_vsync_id"}};
    Value result=Object{{"renderthread_submission",swaps},{"submission_sequence",Value()},{"draw_sequence",Value()},
        {"submission_classification","unknown"},{"conclusion","多帧已绘制，提交状态待确认"},
        {"diagnostic_reason","application_renderthread_unmatched"},{"causal_claim",false},{"presentation_claim",false}};
    if(harmony) {
        result["renderthread_submission"]["status"]="render_path_not_applicable";
        result["renderthread_submission"]["attribution"]="rs_unified_rendering";return result;
    }
    if(owners.empty()||processes.size()!=1||!missing_owners.empty())return result;
    const I pid=*processes.begin();std::set<I> render_ids;
    const auto named=data_->render_threads.find(pid);
    if(named!=data_->render_threads.end())render_ids=named->second;
    for(const auto tid:owners)render_ids.erase(tid);
    Array thread_ids;for(const auto tid:render_ids)thread_ids.emplace_back(tid);
    swaps["thread_ids"]=thread_ids;swaps["application_pid"]=pid;
    swaps["application_pids"]=Array{Value(pid)};swaps["process_resolution"]="frame_process";
    Array owner_ids;for(const auto tid:owners)owner_ids.emplace_back(tid);swaps["application_thread_ids"]=std::move(owner_ids);
    swaps["status"]=render_ids.empty()?"no_matching_render_thread":"not_observed";
    swaps["attribution"]=render_ids.empty()?"no_same_process_render_thread":"same_process";
    const auto marker_group=data_->markers.find(pid);
    if(marker_group!=data_->markers.end()) {
        swaps["marker_available"]=!marker_group->second.rows.empty();
        swaps["window_markers"]=marker_group->second.overlap(start,end);
    }
    Array submissions,markers;std::set<std::tuple<I,I,I,std::string>> seen;
    std::vector<I> states;
    for(const auto& frame:frames) {
        check(control);const I tid=number(frame,"thread_id"),id=number(frame,"frame_identity");
        Array linked;std::size_t count=0;std::set<std::tuple<I,I,I,std::string>> frame_seen;
        const auto found=data_->frames.find({pid,id});
        if(found!=data_->frames.end()) {
            auto cursor=std::lower_bound(found->second.begin(),found->second.end(),number(frame,"start_ns"),
                [](const Event& event,I stamp){return event.call->start<stamp;});
            for(;cursor!=found->second.end()&&cursor->call->start<end;++cursor) {
                if(owners.count(cursor->tid))continue;linked.push_back(project_event(*cursor));
                const auto row_group=data_->thread_markers.find({pid,cursor->tid});if(row_group==data_->thread_markers.end())continue;
                auto marker=std::lower_bound(row_group->second.begin(),row_group->second.end(),cursor->call->start,
                    [](const Event& event,I stamp){return event.call->start<stamp;});
                for(;marker!=row_group->second.end()&&marker->call->start<cursor->call->end;++marker) {
                    if(marker->call->end>cursor->call->end)continue;
                    const auto key=std::make_tuple(marker->tid,marker->call->start,marker->call->end,marker->call->name);
                    if(!frame_seen.insert(key).second)continue;++count;
                    if(seen.insert(key).second) {
                        auto projected=project_event(*marker);projected["frame_id"]=std::to_string(id);markers.push_back(std::move(projected));
                    }
                }
            }
        }
        const char* state=id<0?"frame_id_missing":count?"submitted":linked.empty()?"render_frame_not_observed":"no_buffer_submission_observed";
        states.push_back(id<0?0:count?2:1);
        submissions.emplace_back(Object{{"frame_id",id>=0?Value(std::to_string(id)):Value()},
            {"thread_id",tid},{"start_ns",get(frame,"start_ns")},{"end_ns",get(frame,"end_ns")},
            {"status",state},{"render_frames",std::move(linked)},{"submission_count",I(count)}});
    }
    // Frame IDs are required to claim a submission to a candidate frame. An
    // unrelated owned swap in the window is retained as context, not proof.
    bool any_owned_frames=false;
    for(const auto& group:data_->frames)if(group.first.first==pid&&
        std::any_of(group.second.begin(),group.second.end(),[&](const Event& event){return !owners.count(event.tid);}))
        {any_owned_frames=true;break;}
    swaps["frame_id_link_available"]=any_owned_frames;
    swaps["frame_submissions"]=submissions;swaps["markers"]=markers;
    if(!markers.empty())swaps["status"]="observed";
    I classification=0;
    // An uncaptured renderer is not proof that no renderer or submission exists.
    const bool owned_window_submission=!get(swaps,"window_markers").items().empty();
    if(perfsage_window_submissions(states.data(),states.size(),render_ids.empty()?0:1,0,
        markers.empty()&&!owned_window_submission?0:1,0,&classification))throw std::runtime_error("window submission classification rejected frame facts");
    const bool unlinked_markers=std::any_of(get(swaps,"window_markers").items().begin(),get(swaps,"window_markers").items().end(),
        [&](const Value& marker){return !seen.count({number(marker,"thread_id"),number(marker,"start_ns"),
            number(marker,"end_ns"),get(marker,"name").text()});});
    I first_frame=start,last_frame=end;
    for(const auto& frame:frames){first_frame=std::min(first_frame,number(frame,"start_ns"));last_frame=std::max(last_frame,number(frame,"end_ns"));}
    const bool range_captured=data_->store->first>=0&&data_->store->first<=first_frame&&data_->store->last>=last_frame;
    if(!render_ids.empty()&&(!any_owned_frames||unlinked_markers)) {
        // A missing association blocks negative sequence claims, but cannot
        // erase an independently recorded positive candidate submission.
        classification=std::any_of(states.begin(),states.end(),[](I state){return state==2;})?3:0;
        if(classification==0) {
            result["conclusion"]="候选帧提交状态待确认（RenderThread缺少帧号）";
            result["diagnostic_reason"]="render_frame_id_unavailable";
        }
    }
    if(!range_captured) {
        classification=0;result["conclusion"]="候选帧提交状态待确认";
        result["diagnostic_reason"]="submission_range_not_fully_captured";
    }
    const char* code=classification==1?"application_not_submitted":classification==2?"preceding_not_submitted":classification==3?"submitted":"unknown";
    result["submission_classification"]=code;result["renderthread_submission"]=std::move(swaps);
    if(classification==1){result["conclusion"]="应用未送显";result["diagnostic_reason"]="no_buffer_submission_observed";}
    else if(classification==3){result["conclusion"]="应用未送显";result["diagnostic_reason"]="buffer_submitted_fence_cause_unlinked";}
    else if(classification==2) {
        Array earlier;I first=-1;
        bool ordered=true;for(std::size_t i=0;i<frames.size();++i) {
            if(states[i]==2&&first<0)first=I(i);
            if(i+1<frames.size()&&number(frames[i],"end_ns")>number(frames[i+1],"start_ns"))ordered=false;
        }
        for(std::size_t i=0;i+1<frames.size();++i)if(states[i]==1)earlier.emplace_back(frame_id(frames[i]));
        if(owners.size()==1&&ordered&&!earlier.empty()&&first>=0) {
            result["submission_sequence"]=Object{{"status","preceding_frames_not_submitted"},{"count",I(earlier.size())},
                {"frame_ids",std::move(earlier)},{"first_submitted_frame_id",frame_id(frames[std::size_t(first)])},
                {"last_submitted_frame_id",frame_id(frames.back())},{"association","same_process_renderthread_frame_vsync_id"}};
            result["conclusion"]="前序帧未送显";result["diagnostic_reason"]="frame_sequence_observed";
        } else {classification=3;result["submission_classification"]="submitted";result["conclusion"]="应用未送显";
            result["diagnostic_reason"]="buffer_submitted_fence_cause_unlinked";}
    }
    // Empty earlier doFrames are a separate progress observation. Require a
    // later owned render stage and positive absence checks within each main
    // frame; an ordinary long piece of work must not become "not drawn".
    std::vector<std::size_t> observed;
    for(std::size_t i=0;i<frames.size();++i)
        if(number(frames[i],"start_ns")>=start&&number(frames[i],"start_ns")<end)observed.push_back(i);
    std::size_t first_draw=observed.size();
    const bool known_ids=std::all_of(states.begin(),states.end(),[](I state){return state==1||state==2;});
    if(range_captured&&known_ids&&!unlinked_markers&&owners.size()==1&&observed.size()>1&&!render_ids.empty()) {
        for(std::size_t i=0;i<observed.size();++i)
            if(!get(submissions[observed[i]],"render_frames").items().empty()){first_draw=i;break;}
        bool empty=first_draw>0&&first_draw<observed.size();
        static const std::regex draw(R"((?:^|[#.: ])(?:traversal|performTraversals|draw|measure|layout|recordView|syncAndDrawFrame)(?:$|[ #(]))",std::regex::icase);
        static const std::regex bookkeeping(R"(^Choreographer#(?:setMetaDataFps|scheduleVsyncLocked)(?:\s|$))",std::regex::icase);
        const auto& calls=data_->store->function_rows(*owners.begin());
        for(std::size_t i=0;empty&&i<first_draw;++i) {
            const auto& frame=frames[observed[i]];const auto a=number(frame,"start_ns"),b=number(frame,"end_ns");
            auto cursor=std::lower_bound(calls.begin(),calls.end(),a,[](const Function& call,I stamp){return call.start<stamp;});
            for(;cursor!=calls.end()&&cursor->start<b;++cursor) {
                if(cursor->end>b||cursor->end<=cursor->start||(cursor->start==a&&cursor->end==b)||
                    cursor->asynchronous||perfsage::non_stack_marker(cursor->name,cursor->asynchronous))continue;
                if(std::regex_search(cursor->name,draw)||
                    (!std::regex_search(cursor->name,bookkeeping)&&cursor->end-cursor->start>=1000000)) {empty=false;break;}
            }
        }
        if(empty) {
            Array ids;for(std::size_t i=0;i<first_draw;++i)ids.emplace_back(frame_id(frames[observed[i]]));
            result["draw_sequence"]=Object{{"status","preceding_frames_not_drawn"},{"count",I(ids.size())},
                {"frame_ids",std::move(ids)},{"first_drawn_frame_id",frame_id(frames[observed[first_draw]])}};
            if(classification!=2){result["conclusion"]="应用未绘制";result["diagnostic_reason"]="frame_sequence_observed";}
        }
    }
    // Restore the mature, bounded UI-frame observation. A target-wide supply
    // claim is a different question and cannot erase these recorded facts.
    result["candidate_submission_classification"]=get(result,"submission_classification");
    result["conclusion_scope"]="observed_candidate_application_frames";
    result["target_supply_status"]="unverified";
    result["presentation_claim"]=false;
    if(classification==1||classification==2||!get(result,"draw_sequence").null()) {
        result["candidate_submission_sequence"]=get(result,"submission_sequence");
        result["candidate_draw_sequence"]=get(result,"draw_sequence");
        result["supply_gaps"]=Array{"operation_target_unresolved","update_requirement_unresolved",
            "all_producer_coverage_unproven","affected_display_opportunity_unresolved"};
    }
    return result;
}
}
