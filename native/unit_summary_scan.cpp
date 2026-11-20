#include "unit_summary_scan.h"
#include "unit_frame_experience.h"
#include "unit_content_paths.h"
#include "unit_lifecycle_facts.h"
#include "unit_presentation.h"
#include "unit_window_submission.h"
#include <algorithm>
#include <regex>
#include <set>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit {
static Value phase_references(const facts::Array& rows,const ControlView& control) {
    using facts::Array;using facts::Object;
    struct Capture {const Value* record;std::vector<const Value*> frames;I start,end;};
    std::map<I,std::vector<Capture>> cohorts;
    for(const auto& row:rows) {
        const I start=row.at("start_ns").integer(),end=row.at("end_ns").integer();
        if(start<0||end<=start)throw std::invalid_argument("invalid operation phase capture window");
        auto& capture=cohorts[row.at("frame_platform").integer()].emplace_back(Capture{&row,{},start,end});
        for(const auto& frame:row.at("frames").items()) {
            const auto& f=frame.items();
            if(f.size()!=7)throw std::invalid_argument("invalid operation phase frame catalogue row");
            if(f[1].integer()>=start&&f[1].integer()<end&&f[3].integer()>=0)capture.frames.push_back(&frame);
        }
    }
    Array selected;
    for(const auto& cohort:cohorts) {
        const auto platform=cohort.first;
        const auto& captures=cohort.second;
        I common_end=INT64_MAX;
        for(const auto& capture:captures)common_end=std::min(common_end,capture.end-capture.start);
        std::vector<const Capture*> baselines;
        const auto rate=[&](const Capture& capture) {
            I total=0,jank=0;
            for(const auto* row:capture.frames) {
                const auto& f=row->items();
                if(f[1].integer()-capture.start>=common_end)break;
                ++total;if(f[3].integer()==1)++jank;
            }
            return total?double(jank)/total:-1.;
        };
        std::vector<double> rates;
        for(const auto& capture:captures)if(capture.record->at("side").text()=="baseline") {
            const auto value=rate(capture);
            if(value>=0){baselines.push_back(&capture);rates.push_back(value);}
        }
        if(rates.empty())continue;
        std::sort(rates.begin(),rates.end());
        const auto typical=(rates[rates.size()/2]+rates[(rates.size()-1)/2])/2.;
        for(const auto& capture:captures) {
            if(capture.record->at("side").text()!="target"||rate(capture)<=typical)continue;
            for(const auto* row:capture.frames) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation phase selection cancelled");
                const auto& f=row->items();
                const I start=f[1].integer(),end=f[2].integer(),previous=f[4].integer(),counter=f[5].integer();
                const I lo=counter>previous&&counter<start?std::max(capture.start,counter):previous;
                if(f[3].integer()!=1||previous<capture.start||start<=previous||end<=lo||
                    end-capture.start>common_end)continue;
                const I relative_lo=lo-capture.start,relative_hi=end-capture.start,gap=start-previous;
                std::vector<std::pair<I,const Capture*>> references;
                for(const auto* base:baselines) {
                    if(base->record->at("execution_id").text()==capture.record->at("execution_id").text())continue;
                    const I left=base->start+relative_lo,right=base->start+relative_hi;
                    auto point=std::lower_bound(base->frames.begin(),base->frames.end(),left,
                        [](const auto* frame,I stamp){return frame->items()[1].integer()<stamp;});
                    I last=-1,largest=0;bool jank=false;
                    for(;point!=base->frames.end();++point) {
                        const auto& b=(*point)->items();
                        const I time=b[1].integer();
                        if(time>=right)break;
                        if(b[3].integer()==1){jank=true;break;}
                        if(last>=0)largest=std::max(largest,time-last);
                        last=time;
                    }
                    if(!jank&&largest>0&&largest<gap)references.emplace_back(largest,base);
                }
                if(references.empty())continue;
                std::stable_sort(references.begin(),references.end(),[](const auto& a,const auto& b){return a.first<b.first;});
                const auto& [base_gap,base]=references[references.size()/2];
                const auto window=[&](const Capture& sample) {
                    return Object{{"source_id",sample.record->at("source_id")},{"thread_id",sample.record->at("thread_id")},
                        {"start_ns",sample.start+relative_lo},{"end_ns",sample.start+relative_hi},{"frame_platform",platform}};
                };
                selected.emplace_back(Object{{"frame_id",f[0]},{"frame_start_ns",start},
                    {"target",window(capture)},{"baseline",window(*base)},{"drawing_gap_ns",gap},
                    {"baseline_gap_ns",base_gap},{"reference_count",I(references.size())}});
            }
        }
    }
    return Object{{"schema","native-operation-phase-references/1"},{"references",std::move(selected)}};
}

Value compare_operation_evidence(const Value& request,const ControlView& control) {
    using facts::Array;using facts::Object;
    if(const auto* captures=std::get_if<Array>(&request.at("phase_captures").data))
        return phase_references(*captures,control);
    if(const auto* observations=std::get_if<Array>(&request.at("phase_observations").data)) {
        Array classes,unresolved;
        for(const auto& row:*observations) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation phase projection cancelled");
            const auto& id=row.at("observation_id");
            const I target=row.at("target_class_ns").integer(-1),baseline=row.at("baseline_class_ns").integer(-1);
            const I unknown=row.at("baseline_unmeasured_ns").integer(),lead=row.at("callback_to_frame_ns").integer(-1);
            const I gap=row.at("drawing_gap_ns").integer(),reference_gap=row.at("baseline_gap_ns").integer();
            const Value* strongest=nullptr;
            for(const auto& point:row.at("pre_frame_classes").items()) {
                if(point.at("running_ns").integer()<=0)continue;
                if(!strongest||point.at("running_ns").integer()>strongest->at("running_ns").integer())
                    strongest=&point;
            }
            if(strongest&&target>=0&&baseline>=0&&unknown>=0&&target-baseline>unknown) {
                classes.emplace_back(Object{{"observation_id",id},{"dominant_class",strongest->at("name")},
                    {"target_ns",target},{"baseline_ns",baseline},{"baseline_unmeasured_ns",unknown},
                    {"lower_increase_ns",target-baseline-unknown}});
            } else if(row.at("has_state_increase").integer()&&!row.at("has_named_increase").integer()&&
                      lead>=0&&gap-reference_gap>lead) {
                unresolved.emplace_back(Object{{"observation_id",id},{"drawing_gap_ns",gap},
                    {"baseline_gap_ns",reference_gap},{"callback_to_frame_ns",lead}});
            }
        }
        return Object{{"class_work_increase",std::move(classes)},{"unresolved_before_callback",std::move(unresolved)}};
    }
    if(const auto* pairs=std::get_if<Array>(&request.at("threshold_pairs").data)) {
        Array crossings;
        for(const auto& pair:*pairs) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("threshold comparison cancelled");
            const auto& target=pair.at("target");const auto& baseline=pair.at("baseline");
            const auto* anomalous=std::get_if<bool>(&target.at("anomalous").data);
            const auto* normal=std::get_if<bool>(&baseline.at("anomalous").data);
            const auto unit=target.at("unit").text();
            if(!anomalous||!*anomalous||!normal||*normal||
               target.at("detector").text()!=baseline.at("detector").text()||
               unit!=baseline.at("unit").text()||target.at("threshold").integer()!=baseline.at("threshold").integer())
                continue;
            const I boundary=target.at("threshold").integer();
            auto crossed=pair;
            crossed["adjacent_count_crossing"]=unit=="count"&&baseline.at("value").integer()==boundary&&
                target.at("value").integer()-boundary==1;
            crossings.push_back(std::move(crossed));
        }
        return Object{{"crossings",std::move(crossings)}};
    }
    if(const auto* samples=std::get_if<Array>(&request.at("radar_samples").data)) {
        std::vector<double> baseline_rates;
        Array candidates;
        for(const auto& row:*samples) {
            if(row.at("side").text()!="baseline")continue;
            const I total=row.at("observed").integer();
            const I jank=row.at("jank").integer();
            if(total>0)baseline_rates.push_back(double(jank)/double(total));
        }
        if(!baseline_rates.empty()) {
            std::sort(baseline_rates.begin(),baseline_rates.end());
            const auto middle=baseline_rates.size()/2;
            const auto typical=(baseline_rates[middle]+baseline_rates[(baseline_rates.size()-1)/2])/2.0;
            for(const auto& row:*samples) {
                if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
                if(row.at("side").text()!="target")continue;
                const I total=row.at("observed").integer();
                const I jank=row.at("jank").integer();
                if(total>0&&double(jank)/double(total)>typical)
                    candidates.emplace_back(Object{{"source_id",row.at("source_id")},
                        {"jank",jank},{"observed",total},{"baseline_median_rate",typical},
                        {"baseline_observations",I(baseline_rates.size())}});
            }
        }
        return Object{{"schema","native-operation-radar-candidates/1"},
            {"candidates",std::move(candidates)}};
    }
    const auto* rows=std::get_if<Array>(&request.at("records").data);
    if(!rows)throw std::invalid_argument("operation evidence requires execution records");
    struct Sample {const Value* row; I value;};
    Array result;
    for(const char* metric:{"operation_ns","frame_ns","running_ns","runnable_ns","sleep_ns","blocked_ns"}) {
        std::array<std::vector<Sample>,2> sides;
        for(const auto& row:*rows) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
            const auto side=row.at("side").text();
            if(side!="target"&&side!="baseline")throw std::invalid_argument("invalid operation evidence side");
            const auto* v=std::get_if<I>(&row.at(metric).data);
            if(v&&*v>=0)sides[side=="baseline"].push_back({&row,*v});
        }
        if(sides[0].empty()||sides[1].empty())continue;
        const auto describe=[](std::vector<Sample>& values) {
            std::stable_sort(values.begin(),values.end(),[](const auto& a,const auto& b){return a.value<b.value;});
            const auto& middle=values[values.size()/2];
            return Object{{"ns",(double(middle.value)+double(values[(values.size()-1)/2].value))/2},
                {"count",I(values.size())},{"min_ns",values.front().value},{"max_ns",values.back().value},
                {"representative",middle.row->at("id")},{"largest",values.back().row->at("id")}};
        };
        const Value target=describe(sides[0]),baseline=describe(sides[1]);
        const auto delta=std::get<double>(target.at("ns").data)-std::get<double>(baseline.at("ns").data);
        result.emplace_back(Object{{"metric",metric},{"target",target},{"baseline",baseline},{"delta_ns",delta}});
    }
    Object output{{"schema","native-operation-evidence-comparison/1"},{"metrics",std::move(result)}};
    if(const auto* sides=std::get_if<Array>(&request.at("state_slices").data);sides&&sides->size()==2) {
        const auto* target=std::get_if<Array>(&(*sides)[0].data);
        const auto* baseline=std::get_if<Array>(&(*sides)[1].data);
        if(!target||!baseline)throw std::invalid_argument("expected two state slice arrays");
        const auto metric=request.at("state_metric").text();
        if(metric!="running_ns"&&metric!="runnable_ns"&&metric!="sleep_ns"&&metric!="blocked_ns")
            throw std::invalid_argument("invalid slice state metric");
        const auto unknown=request.at("baseline_unmeasured_ns").integer();
        std::map<std::string,const Value*> prior;
        for(const auto& row:*baseline)prior.emplace(row.at("name").text(),&row);
        Array changes;
        for(const auto& row:*target) {
            if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence comparison cancelled");
            const auto found=prior.find(row.at("name").text());
            if(found==prior.end())continue;
            const I delta=row.at(metric).integer()-found->second->at(metric).integer();
            if(delta>unknown)changes.emplace_back(Object{{"name",row.at("name")},{"delta_ns",delta},
                {"min_delta_ns",delta-unknown},
                {"target",row},{"baseline",*found->second}});
        }
        std::stable_sort(changes.begin(),changes.end(),[](const auto& a,const auto& b){
            return a.at("delta_ns").integer()>b.at("delta_ns").integer();
        });
        if(changes.size()>3)changes.resize(3);
        output["state_slices"]=std::move(changes);
    }
    return output;
}

static Value operation_window_evidence(const facts::Store& store,I tid,I start,I end,
        bool aosp_scope,const ControlView& control,bool trace_waits=false) {
    using facts::Array;using facts::Object;
    const auto check=[&](){if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation evidence cancelled");};
    Value result=Object{};
    const auto& states=store.state_rows(tid);
    std::array<I,5> totals{};
    I covered=0;
    auto row=std::upper_bound(states.begin(),states.end(),start,[](I stamp,const auto& value){return stamp<value.end;});
    for(;row!=states.end()&&row->start<end;++row) {
        check();
        const I duration=std::min(end,row->end)-std::max(start,row->start);
        if(duration>0&&row->kind>=1&&row->kind<=4) {
            totals[std::size_t(row->kind)]+=duration;covered+=duration;
        }
    }
    result["operation_scheduler"]=Object{{"covered_ns",covered},{"running_ns",totals[1]},
        {"runnable_ns",totals[2]},{"sleep_ns",totals[3]},{"blocked_ns",totals[4]}};
    // An interval contributes at most once, to the innermost synchronous
    // slice. Inclusive parents would count the same running time again.
    const auto& calls=store.function_rows(tid);
    struct Edge {I stamp; std::size_t call; bool begin;};
    std::vector<Edge> edges;
    for(std::size_t i=0;i<calls.size()&&calls[i].start<end;++i) {
        check();
        const auto& call=calls[i];
        if(call.closed&&!call.asynchronous&&call.end>start&&call.end>call.start) {
            edges.push_back({std::max(start,call.start),i,true});
            edges.push_back({std::min(end,call.end),i,false});
        }
    }
    std::sort(edges.begin(),edges.end(),[](const auto& a,const auto& b){return a.stamp<b.stamp;});
    std::set<std::pair<I,std::size_t>> active;
    struct Slice {std::array<I,5> state{};I first=0,last=0;};
    std::map<std::string,Slice> slices;
    auto state=std::upper_bound(states.begin(),states.end(),start,[](I stamp,const auto& value){return stamp<value.end;});
    I previous=start;
    for(const auto& edge:edges) {
        check();
        if(previous<edge.stamp&&!active.empty()) {
            const auto& call=calls[active.rbegin()->second];
            for(;state!=states.end()&&state->end<=previous;++state){}
            for(auto s=state;s!=states.end()&&s->start<edge.stamp;++s) {
                const auto lo=std::max(previous,s->start),hi=std::min(edge.stamp,s->end);
                if(s->kind<1||s->kind>4||lo>=hi)continue;
                auto& slice=slices[call.name];
                if(slice.last==0)slice.first=lo;
                slice.state[std::size_t(s->kind)]+=hi-lo;slice.last=hi;
            }
        }
        const auto key=std::make_pair(calls[edge.call].start,edge.call);
        if(edge.begin)active.insert(key);else active.erase(key);
        previous=edge.stamp;
    }
    Array details;
    I art_class_running=0,art_pause=0;
    Array callbacks;
    for(const auto& call:calls) {
        if(call.start>=end)break;
        if(call.start<start)continue;
        if(call.name.rfind("Choreographer#onVsync ",0)==0||
                call.name=="Choreographer#scheduleVsyncLocked"||
                call.name.rfind("Choreographer#doFrame - resynced to ",0)==0)
            callbacks.emplace_back(Object{{"name",call.name},{"start_ns",call.start}});
        if(call.closed&&call.name=="FullSuspendCheck")
            art_pause+=std::min(end,call.end)-call.start;
    }
    for(const auto& [name,slice]:slices) {
        const bool class_descriptor=aosp_scope&&!name.empty()&&name.front()=='L'&&
            name.back()==';'&&name.find('/')!=std::string::npos;
        if(class_descriptor)
            art_class_running+=slice.state[1];
        details.emplace_back(Object{{"name",name},{"running_ns",slice.state[1]},
            {"runnable_ns",slice.state[2]},{"sleep_ns",slice.state[3]},{"blocked_ns",slice.state[4]},
            {"start_ns",slice.first},{"end_ns",slice.last}});
        if(trace_waits&&class_descriptor)details.back()["art_class_descriptor"]=true;
    }
    result["operation_state_slices"]=std::move(details);
    result["operation_callback_observations"]=std::move(callbacks);
    if(aosp_scope)
        result["operation_art_observations"]=Object{{"class_descriptor_exclusive_running_ns",art_class_running},
            {"full_suspend_check_ns",art_pause}};
    if(trace_waits) {
        Array waits;
        const auto& wakes=store.wake_rows(tid);
        auto wake=std::lower_bound(wakes.begin(),wakes.end(),start,[](const auto& value,I time){
            return value.stamp<time;});
        for(;wake!=wakes.end()&&wake->stamp<end;++wake) {
            check();
            if(wake->wait_start<0||wake->wait_start>=wake->stamp)continue;
            const auto* name=store.thread_name(wake->waker);
            waits.emplace_back(Object{{"start_ns",wake->wait_start},{"end_ns",wake->stamp},
                {"waker_tid",wake->waker},{"waker_name",name?Value(*name):Value()},
                {"state",I(wake->state)},{"state_source_line",wake->wait_line},
                {"wakeup_source_line",wake->line}});
        }
        result["wakeup_observations"]=std::move(waits);
    }
    return result;
}

Value scan_summary_frames(const Value& request,const ControlView& control) {
    using facts::Object;using facts::Array;
    const auto check=[&](){if(control.cancelled&&*control.cancelled)throw std::runtime_error("summary frame scan cancelled");};
    check();
    const auto& source=request.at("source");
    const auto format=source.at("format").text();
    const bool database=format=="openharmony_sys_export"||format=="trace_streamer_db"||format=="perfetto_sqlite_export";
    const auto integer=[&](const char* key)->I {
        const auto* value=std::get_if<I>(&request.at(key).data);
        if(!value)throw std::invalid_argument(std::string("summary scan integer required: ")+key);
        return *value;
    };
    const I start=integer("start_ns"),end=integer("end_ns"),tid=integer("thread_id");
    const auto* compact_flag=std::get_if<bool>(&request.at("operation_context_only").data);
    const bool compact=compact_flag&&*compact_flag;
    const auto* evidence_flag=std::get_if<bool>(&request.at("operation_evidence").data);
    const bool evidence=evidence_flag&&*evidence_flag;
    const auto application=request.at("catalogue_application").text();
    const bool catalogue=!application.empty();
    const auto* exhaustive_flag=std::get_if<bool>(&request.at("exhaustive_operation").data);
    const bool exhaustive=exhaustive_flag&&*exhaustive_flag;
    if(format!="text_ftrace"&&format!="openharmony_sys"&&!(exhaustive&&database))
        throw std::invalid_argument("summary frame scan requires native Trace input");
    const auto* requested=std::get_if<Array>(&request.at("operation_frame_requests").data);
    std::set<std::pair<I,I>> requested_frames;
    if(requested)for(const auto& frame:*requested)
        requested_frames.emplace(frame.at("thread_id").integer(-1),frame.at("frame_id").integer(-1));
    if(start<0||end<=start||(!compact&&!catalogue&&end-start>30000000000LL)||
            (catalogue?tid!=0:tid<=0)||(catalogue&&evidence)||(exhaustive&&!catalogue))
        throw std::invalid_argument("summary scan requires one thread and a half-open window of at most 30 seconds");
    auto policy=request.at("configuration");
    if(!evidence&&!exhaustive)policy["_frame_catalogue_only"]=I(1);
    const bool read_detectors=exhaustive&&(requested==nullptr||!requested->empty()||
        request.at("operation_reference_windows").null());
    if(read_detectors)policy["jank_detection"]["_summary_detector_facts"]=I(1);
    auto asset=source;
    // A caller cannot sneak a writable recovery path into this interface.
    std::get<Object>(asset.data).erase("cache_directory");
    std::get<Object>(asset.data).erase("fact_path");
    auto sources=load_sources(Array{source},Array{asset},policy,control);
    if(sources.entries.size()!=1)
        throw std::runtime_error("summary scan native source load failed");
    const auto source_view=sources.acquire(0);
    if(!source_view.store)throw std::runtime_error("summary scan native source load failed: "+
        source_view.diagnostics.at("error").text());
    const auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
    if(!plan.frames)throw std::runtime_error("summary scan native frame catalogue unavailable");
    if(catalogue) {
        const auto& store=*source_view.store;
        const auto& detector_facts=plan.frames->diagnostics.at("operation_detector_facts");
        std::vector<const FrameDirectoryRow*> harmony;
        std::map<I,std::vector<std::size_t>> threads;
        for(std::size_t i=0;i<plan.frames->rows.size();++i) {
            check();const auto& frame=plan.frames->rows[i];
            if(frame.start_ns<start||frame.start_ns>=end)continue;
            const auto* name=source_view.store->thread_name(frame.tid);
            if((name&&*name==application)||(frame.application_code>=0&&
                    std::size_t(frame.application_code)<plan.frames->applications.size()&&
                    plan.frames->applications[std::size_t(frame.application_code)]==application)) {
                threads[frame.tid].push_back(i);
                if(exhaustive&&frame.frame_platform==2&&frame.detection_state==1&&
                    (!requested||requested_frames.count({frame.tid,frame.frame_identity})))
                    harmony.push_back(&frame);
            }
        }
        auto harmony_render=operation_harmony_render_receipts(store,harmony,control);
        // The system writes the same connection name and VSync timestamp into
        // SendVsyncTo and its socket payload. This is an identity join, not a
        // comparison of the payload clock with the trace's clock.
        static const std::regex send_vsync(R"(^(?:H:)?SendVsyncTo conn:\s*(WM_[^,]+),\s*now:\s*([0-9]+)\b)");
        static const std::regex receive_vsync(R"(^(?:H:)?ReceiveVsync name:\s*(WM_\S+)\s+.*?\bnow:\s*([0-9]+)\b.*?\bfd:\s*[0-9]+\b)");
        using Connection = std::pair<std::string,std::string>;
        std::map<Connection,std::vector<const facts::Function*>> sends, receives;
        if(!harmony.empty())for(const auto& [thread,calls]:store.function_threads()) {
            for(const auto& call:calls) {
                check();
                if(!call.closed||call.asynchronous)continue;
                std::smatch match;
                if((call.name.rfind("H:SendVsyncTo",0)==0||call.name.rfind("SendVsyncTo",0)==0)&&
                    std::regex_search(call.name,match,send_vsync))
                    sends[{match[1].str(),match[2].str()}].push_back(&call);
                if((call.name.rfind("H:ReceiveVsync",0)==0||call.name.rfind("ReceiveVsync",0)==0)&&
                    std::regex_search(call.name,match,receive_vsync))
                    receives[{match[1].str(),match[2].str()}].push_back(&call);
            }
        }
        std::unique_ptr<WindowSubmissionIndex> render_index;
        std::unique_ptr<FramePresentationIndex> presentation_index;
        std::unique_ptr<LifecycleFactsSource> lifecycle_index;
        std::map<I,std::unique_ptr<ContentPathIndex>> submission_indices;
        const auto& coverage=plan.frames->diagnostics.at("source_frame_completeness").at("0");
        Array sequences;
        for(auto& [thread,indices]:threads) {
            std::stable_sort(indices.begin(),indices.end(),[&](auto a,auto b){
                return plan.frames->rows[a].start_ns<plan.frames->rows[b].start_ns;});
            Array frames,investigations,detectors;
            I previous_start=-1;
            std::uint8_t previous_platform=0;
            for(const auto index:indices) {
                check();const auto& frame=plan.frames->rows[index];
                const auto window=plan.frames->aosp_windows.find(index);
                frames.emplace_back(Array{frame.frame_identity,frame.start_ns,frame.end_ns,
                    frame.detection_state,previous_start,
                    window!=plan.frames->aosp_windows.end()&&
                    (window->second.basis==AospFrameWindowBasis::jank_counter||
                        window->second.basis==AospFrameWindowBasis::jank_and_actual_frame)
                        ?window->second.start_ns:I(-1),I(frame.frame_platform)});
                if(!detector_facts.null()) {
                    const auto& fact=detector_facts.at(std::to_string(thread)+":"+
                        std::to_string(frame.start_ns)+":"+std::to_string(frame.end_ns));
                    if(!fact.null()) {
                        auto measure=fact;
                        measure["frame_id"]=frame.frame_identity;
                        measure["frame_start_ns"]=frame.start_ns;
                        measure["frame_end_ns"]=frame.end_ns;
                        const auto* state=std::get_if<bool>(&fact.at("anomalous").data);
                        if(state&&frame.detection_state>=0&&(*state!=(frame.detection_state==1)))
                            measure["status"]="classification_mismatch";
                        detectors.push_back(std::move(measure));
                    }
                }
                if(exhaustive&&frame.detection_state==1&&
                   (!requested||requested_frames.count({thread,frame.frame_identity}))) {
                    const bool has_previous=previous_start>=start&&previous_platform==frame.frame_platform;
                    const I left=has_previous?previous_start:start;
                    const I right=std::min(frame.end_ns,end);
                    const bool aosp=frame.frame_platform==1;
                    Value observation=Object{{"frame_id",frame.frame_identity},{"frame_start_ns",frame.start_ns},
                        {"frame_end_ns",frame.end_ns},{"pre_start_ns",left},{"in_frame_end_ns",right},
                        {"has_predecessor",has_previous},{"frame_platform",I(frame.frame_platform)},
                        {"frame_crosses_window_end",frame.end_ns>end}};
                    if(left<frame.start_ns) {
                        observation["before_frame"]=operation_window_evidence(
                            *source_view.store,thread,left,frame.start_ns,aosp,control,true);
                        const auto expected="Choreographer#onVsync "+std::to_string(frame.frame_identity);
                        I on_vsync=-1,occurrences=0;
                        for(const auto& point:observation.at("before_frame").at("operation_callback_observations").items())
                            if(point.at("name").text()==expected){on_vsync=point.at("start_ns").integer();++occurrences;}
                        if(aosp&&occurrences==1) {
                            observation["on_vsync_ns"]=on_vsync;
                            observation["on_vsync_to_frame_ns"]=frame.start_ns-on_vsync;
                            observation["after_on_vsync"]=operation_window_evidence(
                                *source_view.store,thread,on_vsync,frame.start_ns,true,control,true);
                        }
                    }
                    if(right>frame.start_ns)observation["in_frame"]=operation_window_evidence(
                        *source_view.store,thread,frame.start_ns,right,aosp,control,true);
                    Value delivery=Object{{"status","missing"},{"reason","system_dispatch_connection_unlinked"}};
                    if(!observation.at("on_vsync_ns").null()) {
                        delivery["status"]="partial";
                        delivery["application_receive_ns"]=observation.at("on_vsync_ns");
                    }
                    const auto& calls=store.function_rows(thread);
                    if(frame.frame_platform==2&&frame.source_call>=0&&std::size_t(frame.source_call)<calls.size()) {
                        const auto& call=calls[std::size_t(frame.source_call)];
                        std::smatch match;
                        if(std::regex_search(call.name,match,receive_vsync)) {
                            delivery["status"]="partial";
                            delivery["application_receive_ns"]=call.start;
                            delivery["receiver_marker"]=call.name;
                            delivery["source_line"]=call.line;
                            const Connection key{match[1].str(),match[2].str()};
                            const auto sent=sends.find(key);
                            if(sent!=sends.end()&&sent->second.size()==1&&receives.at(key).size()==1) {
                                const auto& sender=*sent->second.front();
                                if(sender.start<=call.start) {
                                    delivery["status"]="observed";delivery["reason"]=Value();
                                    delivery["dispatch_call_start_ns"]=sender.start;
                                    delivery["dispatch_source_line"]=sender.line;
                                    delivery["connection_name"]=key.first;
                                    delivery["dispatch_call_to_receive_ns"]=call.start-sender.start;
                                }
                            }
                        }
                    }
                    Value render=Object{{"status","missing"},{"reason","frame_submission_and_present_unlinked"}};
                    if(aosp) {
                        if(!render_index)render_index=std::make_unique<WindowSubmissionIndex>(store,control);
                        auto work=render_index->pipeline_work(Object{{"thread_id",thread},{"frame_identity",frame.frame_identity},
                            {"start_ns",frame.start_ns},{"end_ns",frame.end_ns}},Value::array(),control);
                        Array tasks,submissions;
                        bool linked_presentation=false;
                        const auto* pid=store.process_id(thread);
                        for(const auto& range:work.ranges)if(range.tid!=thread&&range.end_ns>range.start_ns) {
                            const auto* name=store.thread_name(range.tid);
                            tasks.emplace_back(Object{{"thread_id",range.tid},{"thread_name",name?Value(*name):Value()},
                                {"start_ns",range.start_ns},{"end_ns",range.end_ns}});
                            if(!pid)continue;
                            auto& index=submission_indices[*pid];
                            if(!index)index=std::make_unique<ContentPathIndex>(store,control,*pid);
                            auto submitted=index->observe_presented(*pid,range.start_ns,range.end_ns,control);
                            for(const auto& path:submitted.at("paths").items()) {
                                if(path.at("producer_tid").integer(-1)!=range.tid)continue;
                                const auto& app=path.at("application_frame");
                                if(!app.null()&&app.at("thread_id").integer()==thread&&
                                    app.at("start_ns").integer()==frame.start_ns&&app.at("end_ns").integer()==frame.end_ns) {
                                    const auto* claim=std::get_if<bool>(&path.at("presentation_claim").data);
                                    linked_presentation=linked_presentation||(claim&&*claim);
                                }
                                submissions.push_back(path);
                            }
                        }
                        if(!tasks.empty()) {
                            render["status"]="partial";render["reason"]="frame_presentation_unlinked";
                            render["render_tasks"]=std::move(tasks);
                        }
                        if(!submissions.empty())render["submissions"]=std::move(submissions);
                        if(pid&&frame.frame_identity>=0) {
                            if(!presentation_index)presentation_index=std::make_unique<FramePresentationIndex>(store,control);
                            auto path=presentation_index->validate(*pid,frame.frame_identity,frame.start_ns,frame.end_ns,control);
                            bool confirmed=linked_presentation;
                            for(const auto& layer:path.at("layers").items())
                                if(layer.at("presentation_status").text()=="presented")confirmed=true;
                            if(confirmed) {
                                render["status"]=render.at("submissions").null()?"partial":"observed";
                                render["reason"]=render.at("submissions").null()?Value("producer_submission_unlinked"):Value();
                            }
                            render["presentation"]=std::move(path);
                        }
                    } else if(frame.frame_platform==2) {
                        const auto& path=harmony_render.at(std::to_string(thread)+":"+std::to_string(frame.source_call));
                        if(!path.null()) {
                            render["status"]="partial";render["reason"]="transaction_presentation_unlinked";
                            render["transactions"]=path;
                        }
                        const auto* pid=store.process_id(thread);
                        if(pid&&right>frame.start_ns) {
                            auto& index=submission_indices[*pid];
                            if(!index)index=std::make_unique<ContentPathIndex>(store,control,*pid);
                            auto submitted=index->observe_presented(*pid,frame.start_ns,right,control);
                            Array linked;
                            for(const auto& path:submitted.at("paths").items()) {
                                if(path.at("producer_tid").integer(-1)!=thread)continue;
                                const auto& producer=path.at("producer");
                                if(producer.at("start_ns").integer(-1)<frame.start_ns||
                                   producer.at("end_ns").integer(-1)>right)continue;
                                const auto* confirmed=std::get_if<bool>(&path.at("presentation_claim").data);
                                if(confirmed&&*confirmed) {
                                    render["status"]="observed";render["reason"]=Value();
                                } else if(render.at("status").text()=="missing") {
                                    render["status"]="partial";render["reason"]="frame_presentation_unlinked";
                                }
                                linked.push_back(path);
                            }
                            if(!linked.empty())render["submissions"]=std::move(linked);
                        }
                    }
                    Array upstream;
                    I measured_wait=0,covered=0;
                    const auto& states=store.state_rows(thread);
                    auto state=std::upper_bound(states.begin(),states.end(),left,[](I time,const auto& row){return time<row.end;});
                    for(;state!=states.end()&&state->start<right;++state) {
                        check();
                        const I duration=std::min(right,state->end)-std::max(left,state->start);
                        if(state->kind>=1&&state->kind<=5)covered+=duration;
                        if(state->kind>=3&&state->kind<=5)measured_wait+=duration;
                    }
                    for(const std::string phase:{"before_frame","in_frame"}) {
                        const auto& segment=observation.at(phase);
                        if(segment.null())continue;
                        for(const auto& wake:segment.at("wakeup_observations").items()) {
                            const I a=wake.at("start_ns").integer(),b=wake.at("end_ns").integer();
                            if(wake.at("waker_tid").integer()<=0||wake.at("waker_tid").integer()==thread||
                               a<(phase=="in_frame"?frame.start_ns:left)||b<=a)continue;
                            auto edge=wake;edge["phase"]=phase;
                            if(aosp&&wake.at("waker_name").text()=="RenderThread") {
                                const I waker=wake.at("waker_tid").integer();
                                const auto* main_process=store.process_id(thread);
                                const auto* render_process=store.process_id(waker);
                                if(main_process&&render_process&&*main_process==*render_process) {
                                    const facts::Function* enclosing=nullptr;
                                    for(const auto& call:calls) {
                                        if(call.start>a)break;
                                        if(call.closed&&!call.asynchronous&&call.end>=b&&
                                           (!enclosing||call.end-call.start<enclosing->end-enclosing->start))
                                            enclosing=&call;
                                    }
                                    if(enclosing) {
                                        edge["waiting_marker"]=Object{{"name",enclosing->name},{"source_line",enclosing->line},
                                            {"start_ns",enclosing->start},{"end_ns",enclosing->end}};
                                        auto work=operation_window_evidence(store,waker,a,b,true,control);
                                        edge["waker_scheduler"]=std::move(work["operation_scheduler"]);
                                        edge["waker_state_slices"]=std::move(work["operation_state_slices"]);
                                    }
                                }
                            }
                            upstream.push_back(std::move(edge));
                        }
                    }
                    const bool has_edge=!upstream.empty();
                    const bool no_wait=!measured_wait&&has_previous&&covered==right-left&&right==frame.end_ns;
                    Value wait=Object{{"status",no_wait?"observed":has_edge?"partial":"missing"},
                        {"reason",has_edge?"closing_wakeup_observed_origin_unconfirmed":measured_wait?
                            "wait_observed_without_closing_wakeup":no_wait?"complete_scheduler_no_wait":"scheduler_coverage_incomplete"},
                        {"measured_wait_ns",measured_wait},{"covered_ns",covered},
                        {"edges",std::move(upstream)}};
                    if(measured_wait&&left<right) {
                        if(!lifecycle_index) {
                            const auto& configured=policy.at("explanation_policy");
                            lifecycle_index=std::make_unique<LifecycleFactsSource>(store,
                                configured.null()?Value::object():configured,control);
                        }
                        auto lifecycle=lifecycle_index->query(thread,{{thread,left,right}},control);
                        Array links;
                        for(const auto& record:lifecycle.at("records").items()) {
                            const auto family=record.at("family").text();
                            if(family!="lock"&&family!="task"&&family!="ipc")continue;
                            auto link=record;
                            auto& fields=std::get<Object>(link.data);
                            fields.erase("worker_results");
                            fields.erase("worker_states");
                            fields.erase("waiting_context");
                            links.push_back(std::move(link));
                        }
                        if(!links.empty()||!lifecycle.at("lock_owner_observations").items().empty()) {
                            wait["status"]="partial";
                            wait["reason"]="bounded_dependency_observations";
                            wait["links"]=std::move(links);
                            wait["lock_owners"]=lifecycle.at("lock_owner_observations");
                        }
                        wait["query_audit"]=lifecycle.at("audit");
                    }
                    observation["investigation_checks"]=Object{
                        {"per_connection_vsync_delivery",std::move(delivery)},
                        {"render_submission_and_presentation",std::move(render)},
                        {"upstream_wait_cause",std::move(wait)}};
                    investigations.emplace_back(std::move(observation));
                }
                previous_start=frame.start_ns;
                previous_platform=frame.frame_platform;
            }
            sequences.emplace_back(Object{{"thread_id",thread},{"frames",std::move(frames)},
                {"incomplete_frame_markers",coverage.at("incomplete_threads").at(std::to_string(thread))}});
            if(exhaustive)sequences.back()["investigations"]=std::move(investigations);
            if(read_detectors)sequences.back()["detector_rows"]=std::move(detectors);
        }
        Object result{{"schema","native-operation-frame-catalogue/1"},{"sequences",std::move(sequences)},
            {"scan_complete",coverage.at("scan_complete")},
            {"trace_integrity",source_view.store->metadata.at("trace_integrity")}};
        if(const auto* windows=std::get_if<Array>(&request.at("operation_reference_windows").data)) {
            Array measured;
            for(const auto& window:*windows) {
                check();const auto left=window.at("start_ns").integer(),right=window.at("end_ns").integer();
                const auto thread=window.at("thread_id").integer();
                if(left<start||right>end||left>=right||thread<=0)
                    throw std::invalid_argument("reference window is outside its operation capture");
                auto sample=operation_window_evidence(*source_view.store,thread,left,right,
                    window.at("frame_platform").integer()==1,control);
                sample["id"]=window.at("id");
                measured.push_back(std::move(sample));
            }
            result["reference_windows"]=std::move(measured);
        }
        return result;
    }
    std::vector<const FrameDirectoryRow*> selected;
    for(const auto& frame:plan.frames->rows) {
        check();
        if(frame.tid==tid&&frame.start_ns>=start&&frame.start_ns<end)selected.push_back(&frame);
    }
    std::stable_sort(selected.begin(),selected.end(),[](const auto* a,const auto* b){
        return std::tie(a->start_ns,a->end_ns,a->source_call)<std::tie(b->start_ns,b->end_ns,b->source_call);
    });
    Array frames,samples;I normal=0,jank=0,unknown=0,run=0,longest=0;
    I previous_jank=-1,normal_between=0,unknown_between=0;
    const auto count=std::min<std::size_t>(selected.size(),5000);
    for(std::size_t i=0;i<count;++i) {
        check();const auto& f=*selected[i];
        if(f.detection_state==1){
            ++jank;longest=std::max(longest,++run);
            if(samples.size()<8) samples.emplace_back(Object{{"frame_id",f.frame_identity},
                {"start_ns",f.start_ns},{"end_ns",f.end_ns},{"observed_index",I(i)},
                {"previous_jank_frame_id",previous_jank<0?Value():Value(selected[previous_jank]->frame_identity)},
                {"normal_records_since_previous_jank",previous_jank<0?Value():Value(normal_between)},
                {"unknown_records_since_previous_jank",previous_jank<0?Value():Value(unknown_between)}});
            previous_jank=I(i);normal_between=unknown_between=0;
        }
        else {run=0;if(f.detection_state==0){++normal;++normal_between;}else{++unknown;++unknown_between;}}
        if(!compact)frames.emplace_back(Object{{"start_ns",f.start_ns},{"end_ns",f.end_ns},
            {"duration_ns",f.end_ns-f.start_ns},{"frame_id",f.frame_identity},
            {"source_call",f.source_call},{"detection_state",f.detection_state},
            {"crosses_window_end",f.end_ns>end}});
    }
    const auto& coverage=plan.frames->diagnostics.at("source_frame_completeness").at("0");
    const auto* incomplete=std::get_if<bool>(&coverage.at("incomplete_threads").at(std::to_string(tid)).data);
    Value result=Object{{"schema","native-summary-frame-scan/1"},{"source_id",source.at("source_id")},
        {"thread_id",tid},{"start_ns",start},{"end_ns",end},{"frames",std::move(frames)},
        {"counts",Object{{"normal",normal},{"jank",jank},{"unknown",unknown},
            {"longest_observed_jank_run",longest}}},
        {"distribution",Object{{"observed_frame_count",I(count)},
            {"aggregate_scope","all observed directory records in the requested window, capped at 5000; independent of returned sequence page"},
            {"jank_samples",std::move(samples)},{"samples_truncated",jank>8},
            {"interpretation","normal/unknown record counts between observed janks; not refresh slots, idle time or proof of uninterrupted screen coverage"}}},
        {"truncated",selected.size()>count},
        {"frame_coverage",plan.frames->diagnostics.at("source_frame_completeness")},
        {"selected_thread_coverage",Object{{"thread_id",tid},
            {"catalogue_scan_complete",coverage.at("scan_complete")},
            {"incomplete_frame_markers",incomplete&&*incomplete}}},
        {"trace_integrity",source_view.store->metadata.at("trace_integrity")},
        {"source_read_status",sources.entries[0].diagnostics.at("status")},
        {"scope","original native detector, one source/thread/window; observed frame sequence only, no idle or causal inference"}};
    if(evidence) {
        const bool aosp_scope=std::any_of(plan.frames->rows.begin(),plan.frames->rows.end(),[&](const auto& f){
            return f.tid==tid&&f.frame_platform==1;});
        auto details=operation_window_evidence(*source_view.store,tid,start,end,aosp_scope,control);
        for(auto& [key,field]:std::get<Object>(details.data))result[key]=std::move(field);
    }
    if(compact) {
        const auto& timing=request.at("timing_segment");
        if(!timing.null()) {
            const I lo=timing.at("start_ns").integer(-1),hi=timing.at("end_ns").integer(-1);
            const I bins=timing.at("bins").integer();
            if(lo<start||hi>end||hi<=lo||bins<1||bins>80||hi-lo<bins)
                throw std::invalid_argument("invalid aligned summary timing segment");
            const I width=(hi-lo)/bins;
            std::vector<std::vector<I>> durations(static_cast<std::size_t>(bins));
            for(std::size_t i=0;i<count;++i) {
                check();
                const auto& frame=*selected[i];
                if(frame.start_ns<lo)continue;
                if(frame.start_ns>=hi)break;
                if(frame.detection_state!=0||frame.end_ns>hi||frame.end_ns<=frame.start_ns)continue;
                const auto bin=std::min(bins-1,(frame.start_ns-lo)/width);
                durations[static_cast<std::size_t>(bin)].push_back(frame.end_ns-frame.start_ns);
            }
            Array buckets;
            for(I i=0;i<bins;++i) {
                auto& values=durations[static_cast<std::size_t>(i)];
                if(values.size()<3){buckets.emplace_back();continue;}
                std::sort(values.begin(),values.end());
                const auto middle=values.size()/2;
                const auto median=(values[middle]+static_cast<double>(values[(values.size()-1)/2]))/2;
                buckets.emplace_back(Object{{"start_ns",lo+i*width},{"end_ns",i+1==bins?hi:lo+(i+1)*width},
                    {"count",I(values.size())},{"median_ns",median},{"p90_ns",values[(values.size()-1)*9/10]}});
            }
            result["timing_buckets"]=std::move(buckets);
        }
        struct EventRange {I count=0;const facts::Function* first=nullptr;const facts::Function* last=nullptr;};
        std::map<std::string,EventRange> events;
        const auto& calls=source_view.store->function_rows(tid);
        auto call=std::lower_bound(calls.begin(),calls.end(),start,[](const auto& value,I point){return value.start<point;});
        for(;call!=calls.end()&&call->start<end;++call) {
            check();
            if(!call->closed||call->asynchronous||call->end>end)continue;
            const auto kind=summary_event_kind(call->name);
            if(kind.empty()||kind=="frame")continue;
            auto& range=events[kind];
            if(!range.count++)range.first=&*call;
            range.last=&*call;
        }
        Array summary;
        for(const auto& [kind,range]:events)summary.emplace_back(Object{{"kind",kind},{"count",range.count},
            {"first_name",range.first->name},{"first_ns",range.first->start},{"first_source_line",range.first->line},
            {"last_name",range.last->name},{"last_ns",range.last->start},{"last_source_line",range.last->line}});
        result["operation_events"]=std::move(summary);
    }
    return result;
}
}
