#include "unit_trace_context.h"
#include <cassert>
#include <cmath>
#include <iostream>
#include <limits>
#include <type_traits>

using namespace perfsage::unit::operation_analysis;
using I=std::int64_t;
static V frame(const char* source,I origin) {
    return O{{"_vnext_source_id",source},{"thread_id",100},
        {"_vnext_start_ns",origin+20000000},{"_vnext_end_ns",origin+25000000},
        {"_matching_trace_start_ns",origin},{"_matching_trace_end_ns",origin+100000000},
        {"_matching_operation_start_ns",origin+10000000},{"_matching_operation_end_ns",origin+90000000},
        {"_matching_operation_key","operation"},{"_matching_execution_id","execution"},
        {"_operation_event_position",O{{"before_id",2},{"after_id",3},{"elapsed_us",5000.},{"remaining_us",15000.}}}};
}
static const V& field(const V& value,const char* name) {return value.at(name);}
static void fallback(const V& value) {
    assert(field(value,"basis").text()=="same_execution_operation");
    assert(field(value,"target").at("start_ns").integer()==10000000);
    assert(field(value,"target").at("end_ns").integer()==90000000);
}
int main() {
    static_assert(std::is_same_v<decltype(&aligned_trace_context),V(*)(const V&,const V*)>);
    auto a=frame("target",0),b=frame("baseline",100000000);
    const auto pair=aligned_trace_context(a,&b);
    assert(pair.at("schema").text()=="aligned-trace-context/1");
    assert(pair.at("basis").text()=="paired_key_events");
    assert(pair.at("target").at("start_ns").integer()==15000000);
    assert(pair.at("target").at("end_ns").integer()==35000000);
    assert(pair.at("baseline").at("start_ns").integer()==115000000);
    assert(pair.at("baseline").at("end_ns").integer()==135000000);
    assert(object(get(pair,"target"))->size()==6&&object(get(pair,"baseline"))->size()==6);
    assert(a.at("_vnext_start_ns").integer()==20000000);
    fallback(aligned_trace_context(a));
    for(const char* id:{"before_id","after_id"}) {
        auto missing=b;std::get<O>(missing["_operation_event_position"].data).erase(id);
        const auto value=aligned_trace_context(a,&missing);fallback(value);assert(get(value,"baseline"));
    }
    auto mismatch=b;mismatch["_matching_execution_id"]="different";
    const auto crossed=aligned_trace_context(a,&mismatch);fallback(crossed);
    assert(!get(crossed,"baseline")&&crossed.at("baseline_context_unavailable").text()=="execution_identity_mismatch");
    mismatch=b;mismatch["_matching_operation_key"]="different";
    assert(!get(aligned_trace_context(a,&mismatch),"baseline"));
    for(const char* id:{"_matching_execution_id","_matching_operation_key"}) {
        auto missing=b;missing[id]="";
        const auto value=aligned_trace_context(a,&missing);fallback(value);assert(!get(value,"baseline"));
    }
    for(const char* required:{"_matching_trace_start_ns","_matching_trace_end_ns","_vnext_start_ns","_vnext_end_ns","thread_id"}) {
        auto missing=a;std::get<O>(missing.data).erase(required);assert(aligned_trace_context(missing,&b).null());
    }
    for(const char* start:{"_matching_trace_start_ns","_vnext_start_ns"}) {
        auto invalid=a;invalid[start]=I(-1);assert(aligned_trace_context(invalid,&b).null());
    }
    auto invalid=a;invalid["_matching_trace_start_ns"]=I(30000000);assert(aligned_trace_context(invalid,&b).null());
    invalid=a;invalid["_matching_operation_start_ns"]=I(26000000);invalid["_operation_event_position"]=V();assert(aligned_trace_context(invalid,&b).at("basis").text()=="original_traces");
    invalid=a;invalid["_matching_operation_end_ns"]=I(10000000);invalid["_operation_event_position"]=V();assert(aligned_trace_context(invalid,&b).at("basis").text()=="original_traces");
    invalid=a;invalid["_vnext_start_ns"]=20000000.;assert(aligned_trace_context(invalid,&b).null());
    for(const V& distance:{V(-1.),V(std::nan("")),V(std::numeric_limits<double>::infinity()),V(std::numeric_limits<I>::max())}) {
        invalid=a;invalid["_operation_event_position"]["elapsed_us"]=distance;
        fallback(aligned_trace_context(invalid,&b));
    }
    invalid=a;invalid["_operation_event_position"]["elapsed_us"]=25000.;fallback(aligned_trace_context(invalid,&b));
    invalid=a;invalid["_operation_event_position"]["remaining_us"]=0.;fallback(aligned_trace_context(invalid,&b));
    invalid=a;invalid["_operation_event_position"]["after_id"]=2;fallback(aligned_trace_context(invalid,&b));
    invalid=a;invalid["_operation_event_position"]["before_id"]=0;fallback(aligned_trace_context(invalid,&b));
    // The consumer, not this metadata helper, clamps to the original source.
    // An aligned interval may begin before one side's recording starts.
    auto clipped=a;clipped["_matching_trace_start_ns"]=I(10000000);
    clipped["_operation_event_position"]["elapsed_us"]=15000.;
    const auto outside=aligned_trace_context(clipped,&b);
    assert(outside.at("basis").text()=="paired_key_events");
    assert(outside.at("target").at("start_ns").integer()==5000000);
    assert(outside.at("target").at("trace_start_ns").integer()==10000000);
    // Exact signed endpoints near INT64_MAX must not wrap during +offset.
    constexpr I top=std::numeric_limits<I>::max();
    auto high=a;high["_vnext_start_ns"]=top-10;high["_vnext_end_ns"]=top-1;
    high["_matching_trace_start_ns"]=top-10000;high["_matching_trace_end_ns"]=top;
    high["_matching_operation_start_ns"]=top-5000;high["_matching_operation_end_ns"]=top;
    high["_operation_event_position"]["elapsed_us"]=0.;high["_operation_event_position"]["remaining_us"]=1.;
    const auto overflow=aligned_trace_context(high,&b);
    assert(overflow.at("basis").text()=="same_execution_operation");
    assert(overflow.at("target").at("end_ns").integer()==top);
    high["_operation_event_position"]["remaining_us"]=std::ldexp(1.,63)/1000.;
    assert(aligned_trace_context(high,&b).at("basis").text()=="same_execution_operation");
    // Source fallback is the last tier, never an unbounded scan request.
    auto raw=a,other=b;
    raw["_operation_event_position"]=V();other["_operation_event_position"]=V();
    std::get<O>(raw.data).erase("_matching_operation_start_ns");
    const auto original=aligned_trace_context(raw,&other);
    assert(original.at("basis").text()=="original_traces");
    assert(original.at("target").at("start_ns").integer()==0);
    assert(original.at("target").at("end_ns").integer()==100000000);
    assert(original.at("baseline").at("start_ns").integer()==100000000);
    assert(original.at("baseline").at("end_ns").integer()==200000000);
    assert(original.at("source_pair_basis").text()=="same_execution_operation_identity");
    assert(aligned_trace_context(raw).at("basis").text()=="original_traces");
    // Aligned event intervals remain the first tier even without op time bounds.
    auto events=raw;events["_operation_event_position"]=a.at("_operation_event_position");
    assert(aligned_trace_context(events,&b).at("basis").text()=="paired_key_events");
    raw["_matching_execution_id"]="";raw["_matching_operation_key"]="";
    other["_matching_execution_id"]="";other["_matching_operation_key"]="";
    assert(!get(aligned_trace_context(raw,&other),"baseline"));
    raw["_matching_explicit_source_pair"]=true;other["_matching_explicit_source_pair"]=true;
    const auto explicit_pair=aligned_trace_context(raw,&other);
    assert(explicit_pair.at("basis").text()=="original_traces");
    assert(get(explicit_pair,"baseline"));
    assert(explicit_pair.at("calibration_status").text()=="unavailable");
    assert(explicit_pair.at("frame_correspondence").text()=="not_established");
    assert(explicit_pair.at("source_pair_basis").text()=="explicit_source_pair");
    raw["_matching_execution_id"]="A";other["_matching_execution_id"]="B";
    assert(!get(aligned_trace_context(raw,&other),"baseline"));
    raw["_matching_execution_id"]="";other["_matching_execution_id"]="";
    raw["_matching_operation_key"]="A";other["_matching_operation_key"]="B";
    assert(!get(aligned_trace_context(raw,&other),"baseline"));
    std::get<O>(raw.data).erase("_matching_trace_start_ns");
    assert(aligned_trace_context(raw,&other).null());
    // A baseline capture without doFrame may still supply the uniquely bound
    // source context, but must never acquire an invented frame or thread ID.
    auto source_only=b;
    std::get<O>(source_only.data).erase("_vnext_start_ns");
    std::get<O>(source_only.data).erase("_vnext_end_ns");
    std::get<O>(source_only.data).erase("thread_id");
    assert(!get(aligned_trace_context(a,&source_only),"baseline"));
    source_only["_matching_context_only_source"]=true;
    const auto source_operation=aligned_trace_context(a,&source_only);
    assert(source_operation.at("basis").text()=="same_execution_operation");
    const auto& no_frame=source_operation.at("baseline");
    assert(no_frame.at("thread_id").null());
    assert(no_frame.at("start_ns").integer()==110000000);
    assert(no_frame.at("end_ns").integer()==190000000);
    assert(object(&no_frame)->size()==6&&!get(no_frame,"frame_identity")&&!get(no_frame,"observation_id"));
    source_only["_matching_execution_id"]="different";
    assert(!get(aligned_trace_context(a,&source_only),"baseline"));
    source_only["_matching_execution_id"]=V();source_only["_matching_operation_key"]=V();
    source_only["_matching_explicit_source_pair"]=true;
    auto explicit_target=a;explicit_target["_matching_explicit_source_pair"]=true;
    const auto source_original=aligned_trace_context(explicit_target,&source_only);
    assert(source_original.at("basis").text()=="original_traces");
    assert(source_original.at("baseline").at("thread_id").null());
    assert(source_original.at("baseline").at("start_ns").integer()==100000000);
    assert(source_original.at("baseline").at("end_ns").integer()==200000000);
    assert(source_original.at("frame_correspondence").text()=="not_established");
    auto invalid_source=source_only;invalid_source["thread_id"]=0;
    assert(!get(aligned_trace_context(explicit_target,&invalid_source),"baseline"));
    invalid_source=source_only;invalid_source["_vnext_start_ns"]=I(120000000);
    assert(!get(aligned_trace_context(explicit_target,&invalid_source),"baseline"));
    invalid_source=source_only;std::get<O>(invalid_source.data).erase("_matching_trace_end_ns");
    assert(!get(aligned_trace_context(explicit_target,&invalid_source),"baseline"));
    // The private source marker cannot turn a missing target frame into data.
    assert(aligned_trace_context(source_only,&a).null());
    // Large existing facts are never copied into the six-field scheduling view.
    a["_behavior_profile"]=O{{"large",std::string(10000,'x')}};
    assert(object(get(aligned_trace_context(a,&b),"target"))->size()==6);
    std::cout<<"aligned Trace context: event/operation/source tiers, frame-free baseline, signed bounds and identity gates passed\n";
}
