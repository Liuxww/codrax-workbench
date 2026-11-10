#include "unit_summary_scan.h"
#include <algorithm>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit {
Value scan_summary_frames(const Value& request,const ControlView& control) {
    using facts::Object;using facts::Array;
    const auto check=[&](){if(control.cancelled&&*control.cancelled)throw std::runtime_error("summary frame scan cancelled");};
    check();
    const auto& source=request.at("source");
    const auto format=source.at("format").text();
    if(format!="text_ftrace"&&format!="openharmony_sys")
        throw std::invalid_argument("summary frame scan requires native SYS or text ftrace input");
    const auto integer=[&](const char* key)->I {
        const auto* value=std::get_if<I>(&request.at(key).data);
        if(!value)throw std::invalid_argument(std::string("summary scan integer required: ")+key);
        return *value;
    };
    const I start=integer("start_ns"),end=integer("end_ns"),tid=integer("thread_id");
    if(start<0||end<=start||end-start>30000000000LL||tid<=0)
        throw std::invalid_argument("summary scan requires one thread and a half-open window of at most 30 seconds");
    auto policy=request.at("configuration");
    policy["_frame_catalogue_only"]=I(1); // Existing parsers explicitly skip persist_recovery.
    auto asset=source;
    // A caller cannot sneak a writable recovery path into this interface.
    std::get<Object>(asset.data).erase("cache_directory");
    std::get<Object>(asset.data).erase("fact_path");
    auto sources=load_sources(Array{source},Array{asset},policy,control);
    if(sources.entries.size()!=1)
        throw std::runtime_error("summary scan native source load failed");
    const auto source_view=sources.acquire(0);
    if(!source_view.store)throw std::runtime_error("summary scan native source load failed");
    const auto plan=plan_scopes(sources,Object{{"kind","trace"},{"metrics",Array{}},{"rows",Array{}}},policy,control);
    if(!plan.frames)throw std::runtime_error("summary scan native frame catalogue unavailable");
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
        frames.emplace_back(Object{{"start_ns",f.start_ns},{"end_ns",f.end_ns},
            {"duration_ns",f.end_ns-f.start_ns},{"frame_id",f.frame_identity},
            {"source_call",f.source_call},{"detection_state",f.detection_state},
            {"crosses_window_end",f.end_ns>end}});
    }
    const auto& coverage=plan.frames->diagnostics.at("source_frame_completeness").at("0");
    const auto* incomplete=std::get_if<bool>(&coverage.at("incomplete_threads").at(std::to_string(tid)).data);
    return Object{{"schema","native-summary-frame-scan/1"},{"source_id",source.at("source_id")},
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
}
}
