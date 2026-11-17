#include "unit_trace_context.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <optional>

namespace perfsage::unit::operation_analysis {
namespace {
using I=std::int64_t;
constexpr I maximum=std::numeric_limits<I>::max();
struct Interval {I start,end;};
struct FrameContext {
    const V& frame;
    std::string source,operation,execution;
    std::optional<I> thread;std::optional<Interval> raw;
    Interval trace;std::optional<Interval> operation_range;
};
std::optional<I> exact_integer(const V& value,const char* name) {
    const auto* field=get(value,name);
    if(!field)return {};
    if(const auto* number=std::get_if<I>(&field->data))return *number;
    return {};
}
std::string context_identity(const V& value,const char* name) {
    const auto* field=get(value,name);
    if(!field)return {};
    if(const auto* text=std::get_if<std::string>(&field->data))return *text;
    if(const auto* number=std::get_if<I>(&field->data))return std::to_string(*number);
    return {};
}
std::optional<Interval> interval(const V& value,const char* start,const char* end) {
    const auto left=exact_integer(value,start),right=exact_integer(value,end);
    if(!left||!right||*left<0||*right<=*left)return {};
    return Interval{*left,*right};
}
bool overlaps(const Interval& a,const Interval& b) {
    return a.start<b.end&&b.start<a.end;
}
bool covers_frame(const FrameContext& row,const Interval& selected) {
    const Interval clipped{std::max(selected.start,row.trace.start),std::min(selected.end,row.trace.end)};
    return clipped.start<clipped.end&&(!row.raw||overlaps(clipped,*row.raw));
}
std::optional<FrameContext> frame_context(const V& frame,bool allow_source_context=false) {
    const auto raw=interval(frame,"_vnext_start_ns","_vnext_end_ns");
    const auto trace=interval(frame,"_matching_trace_start_ns","_matching_trace_end_ns");
    const auto operation=interval(frame,"_matching_operation_start_ns","_matching_operation_end_ns");
    const auto source=context_identity(frame,"_vnext_source_id");const auto thread=exact_integer(frame,"thread_id");
    const bool context_only=allow_source_context&&boolean(get(frame,"_matching_context_only_source"));
    const auto supplied=[](const V& row,const char* field){const auto* value=get(row,field);return value&&!value->null();};
    if(!trace||source.empty())return {};
    if(!context_only&&(!raw||!thread||*thread<=0))return {};
    // An explicit source-only handoff permits absent frame/TID metadata, not
    // contradictory or malformed values that happen to carry that marker.
    if(!raw&&(supplied(frame,"_vnext_start_ns")||supplied(frame,"_vnext_end_ns")))return {};
    if(!thread&&supplied(frame,"thread_id"))return {};
    if(thread&&*thread<=0)return {};
    if(raw&&(raw->start<trace->start||raw->end>trace->end))return {};
    FrameContext row{frame,source,context_identity(frame,"_matching_operation_key"),
        context_identity(frame,"_matching_execution_id"),thread,raw,*trace,operation};
    if(row.operation_range&&!covers_frame(row,*row.operation_range))row.operation_range.reset();
    return row;
}
std::optional<I> elapsed_ns(const V& position,const char* field) {
    const auto* raw=get(position,field);
    if(!raw)return {};
    if(const auto* number=std::get_if<I>(&raw->data)) {
        if(*number<0||*number>maximum/1000)return {};
        return *number*1000;
    }
    if(const auto* number=std::get_if<double>(&raw->data)) {
        if(!std::isfinite(*number)||*number<0)return {};
        const auto nanos=std::round(static_cast<long double>(*number)*1000.L);
        // 2^63 is exactly representable even on targets with 64-bit long double.
        // Comparing to double(INT64_MAX) would incorrectly admit that value.
        if(!std::isfinite(nanos)||nanos<0||nanos>=std::ldexp(1.L,63))return {};
        return static_cast<I>(nanos);
    }
    return {};
}
std::optional<Interval> event_interval(const FrameContext& row,const V& position) {
    if(!row.raw)return {};
    const auto before=elapsed_ns(position,"elapsed_us"),after=elapsed_ns(position,"remaining_us");
    if(!before||!after||*before>row.raw->start||*after>maximum-row.raw->start)return {};
    const Interval result{row.raw->start-*before,row.raw->start+*after};
    if(result.start>=result.end||!covers_frame(row,result))return {};
    return result;
}
V side(const FrameContext& row,const Interval& selected) {
    return O{{"source_id",row.source},{"thread_id",row.thread?V(*row.thread):V()},
        {"start_ns",selected.start},{"end_ns",selected.end},
        {"trace_start_ns",row.trace.start},{"trace_end_ns",row.trace.end}};
}
V document(const FrameContext& row,const Interval& selected,const char* basis,const char* reason=nullptr) {
    V result=O{{"schema","aligned-trace-context/1"},{"basis",basis},{"target",side(row,selected)}};
    if(!row.operation.empty())result["operation_key"]=row.operation;
    if(!row.execution.empty())result["execution_id"]=row.execution;
    if(reason)result["baseline_context_unavailable"]=reason;
    return result;
}
V single_context(const FrameContext& row,const char* reason=nullptr) {
    if(row.operation_range)return document(row,*row.operation_range,"same_execution_operation",reason);
    auto result=document(row,row.trace,"original_traces",reason);
    result["range_reason"]="operation_window_unavailable";
    return result;
}
V original_pair(const FrameContext& a,const FrameContext& b,bool verified) {
    auto result=document(a,a.trace,"original_traces");result["baseline"]=side(b,b.trace);
    result["range_reason"]="aligned_operation_window_unavailable";
    result["source_pair_basis"]=verified?"same_execution_operation_identity":"explicit_source_pair";
    if(!verified) {
        result["calibration_status"]="unavailable";
        result["frame_correspondence"]="not_established";
    }
    return result;
}
}
V aligned_trace_context(const V& target,const V* baseline) {
    const auto a=frame_context(target);
    if(!a)return {};
    if(!baseline)return single_context(*a);
    const auto b=frame_context(*baseline,true);
    if(!b)return single_context(*a,"baseline_bounds_unavailable");
    // Explicit source pairing may cover missing identities, never a known
    // contradictory execution or operation.
    if(!a->execution.empty()&&!b->execution.empty()&&a->execution!=b->execution)
        return single_context(*a,"execution_identity_mismatch");
    if(!a->operation.empty()&&!b->operation.empty()&&a->operation!=b->operation)
        return single_context(*a,"operation_identity_mismatch");
    const bool verified=!a->execution.empty()&&!b->execution.empty()&&
        !a->operation.empty()&&!b->operation.empty();
    if(!verified) {
        if(boolean(get(a->frame,"_matching_explicit_source_pair"))&&
           boolean(get(b->frame,"_matching_explicit_source_pair")))return original_pair(*a,*b,false);
        return single_context(*a,a->execution.empty()||b->execution.empty()?
            "execution_identity_unavailable":"operation_identity_unavailable");
    }
    const auto* x=get(a->frame,"_operation_event_position");const auto* y=get(b->frame,"_operation_event_position");
    if(x&&y) {
        const auto before=exact_integer(*x,"before_id"),after=exact_integer(*x,"after_id");
        if(before&&after&&*before>0&&*after>*before&&before==exact_integer(*y,"before_id")&&
                after==exact_integer(*y,"after_id")) {
            const auto left=event_interval(*a,*x),right=event_interval(*b,*y);
            if(left&&right) {
                auto result=document(*a,*left,"paired_key_events");result["baseline"]=side(*b,*right);
                return result;
            }
        }
    }
    if(a->operation_range&&b->operation_range) {
        auto result=document(*a,*a->operation_range,"same_execution_operation");
        result["baseline"]=side(*b,*b->operation_range);return result;
    }
    return original_pair(*a,*b,true);
}
}
