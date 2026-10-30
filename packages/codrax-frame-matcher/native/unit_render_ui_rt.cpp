#include "unit_render_ui_rt.h"
#include "unit_conclusion_impact.h"
#include "public_mechanisms.h"
#include "hitrace_name.h"
#include <string_view>
#include <charconv>
#include <limits>
#include <algorithm>
#include <array>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using facts::Array;
using facts::Object;
const Value& get(const Value& value,const char* key) {
    static const Value missing;
    return std::holds_alternative<Object>(value.data)?value.at(key):missing;
}
const Array& rows(const Value& value) {
    static const Array empty;
    const auto* data=std::get_if<Array>(&value.data);return data?*data:empty;
}
bool yes(const Value& value) {
    const auto* flag=std::get_if<bool>(&value.data);return flag&&*flag;
}
void poll(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("render UI/RT projection cancelled");
}
Value identity(const Value& value) {
    if(std::holds_alternative<I>(value.data))return value;
    if(const auto* text=std::get_if<std::string>(&value.data))
        if(!text->empty()&&text->size()<=256)return value;
    return Value();
}
struct Stage {const char* id;const char* axis;const char* proposal;};
constexpr std::array<Stage,4> stages{{
    {"aosp_render_sync_wait","sleep","RP03.P01.preserve-stage-only"},
    {"aosp_render_state_sync","running","RP03.P01.preserve-stage-only"},
    {"oh_ui_layout_execution","running","RP05.F01"},
    {"oh_ui_render_task_execution","running","RP05.F02"}}};
// Fixed conservative reservations include the result, analysis and receipt
// copies, map nodes, vector capacity and escaped text. No marker/name trees
// are copied. These are reservations, not measured RSS or execution cost.
constexpr std::size_t header_bytes=16384,header_strings=2048;
constexpr std::size_t record_bytes=131072,record_strings=16384;
constexpr std::size_t own_bytes=512*1024,own_strings=64*1024;
constexpr std::size_t shared_bytes=8*1024*1024,shared_strings=256*1024;

bool named(std::string_view name,std::string_view symbol) {
    return name==symbol||(name.size()>symbol.size()&&name.substr(0,symbol.size())==symbol&&
        std::string_view(" ([|:").find(name[symbol.size()])!=std::string_view::npos);
}
const char* local_kind(std::string_view name) {
    for(const auto* symbol:{"AddDirtyLayoutNode","AddDirtyRenderNode","AddDirtyCustomNode","AddDirtyPropertyNode"})
        if(named(name,symbol))return "dirty_request";
    if(named(name,"CustomNodeUpdate"))return "custom_update_entry";
    if(named(name,"CreateTaskMeasure"))return "measure_task_root";
    if(named(name,"CreateTaskLayout"))return "layout_task_root";
    if(named(name,"Measure"))return "measure_visit";
    if(named(name,"Layout"))return "layout_visit";
    if(named(name,"SkipMeasure"))return "measure_skip";
    if(named(name,"SkipLayout"))return "layout_skip";
    if(named(name,"RenderTask"))return "render_task_entry";
    if(named(name,"FlushLayoutTask"))return "layout_queue_observation";
    if(named(name,"FlushRenderTask"))return "render_queue_observation";
    return nullptr;
}
Value payload_id(std::string_view name,std::string_view key,char terminal=']') {
    const auto at=name.find(key);if(at==std::string_view::npos||name.find(key,at+key.size())!=std::string_view::npos)return Value();
    const auto begin=at+key.size(),stop=terminal?name.find(terminal,begin):name.size();
    if(stop==std::string_view::npos||stop==begin)return Value();
    I result=0;const auto parsed=std::from_chars(name.data()+begin,name.data()+stop,result);
    if(parsed.ec!=std::errc()||parsed.ptr!=name.data()+stop||
            result<std::numeric_limits<std::int32_t>::min()||result>std::numeric_limits<std::int32_t>::max())return Value();
    return Value(result); // Observed payload only, never an object incarnation.
}

Value local_work(const Value& finding,I start,I end,const ControlView& control) {
    Array work;const auto& functions=rows(get(get(finding,"native_frame_work_facts"),"functions"));
    const auto examined=std::min<std::size_t>(256,functions.size());std::size_t matched=0;
    for(std::size_t i=0;i<examined;++i) {
        if((i&31u)==0)poll(control);
        const auto& fn=functions[i];const auto* raw=std::get_if<std::string>(&get(fn,"name").data);
        if(!raw)continue;
        const auto name=perfsage::hitrace_name(*raw);
        const auto* kind=local_kind(name);if(!kind)continue;
        const I a=get(fn,"start_ns").integer(-1),b=get(fn,"end_ns").integer(-1);
        if(a>=end||b<=start)continue;
        if(a<start||b>end||b<=a)continue;
        if(get(fn,"thread_id").integer(-1)!=get(finding,"thread_id").integer(-2))continue;
        if(yes(get(fn,"is_async"))||yes(get(fn,"async_marker")))continue;
        ++matched;if(work.size()==8)continue;
        const I running=get(get(fn,"states_ns"),"running").integer(-1);
        const bool covered=yes(get(fn,"scheduler_coverage_complete"))&&get(fn,"unknown_ns").integer(-1)==0;
        if(running>b-a)throw std::invalid_argument("render local work exceeds its scope");
        // Source-call and function-row locate the unmodified raw marker, including N.
        // No node/object generation or successful output is inferred from its text.
        work.emplace_back(Array{I(i),identity(get(fn,"id")),Value(kind),a,b,
            covered&&running>=0?Value(running):Value(),yes(get(fn,"marker_complete")),
            named(name,"CustomNodeUpdate")?payload_id(name,",id:",0):payload_id(name,"[self:"),
            payload_id(name,"[parent:"),payload_id(name,"[pageId:"),payload_id(name,"[depth:"),
            Value(),Value(),Value()});
    }
    return Object{{"columns",Array{"function_row","source_call","work_kind","start_ns","end_ns","running_ns",
        "marker_complete","node_payload_id","parent_payload_id","page_id","depth",
        "node_identity","content_generation","successful_output"}},
        {"rows",std::move(work)},{"examined_function_rows",I(examined)},
        {"eligible_function_rows",I(functions.size())},{"matched_entry_rows",I(matched)},{"matched_entry_rows_is_lower_bound",examined<functions.size()},
        {"collection_complete",examined==functions.size()&&matched<=8},
        {"raw_marker_ref","finding.native_frame_work_facts.functions"},
        {"identity_scope","unit_source_thread_call"},{"accounting","local_work_not_additive_latency"}};
}

Value stage_record(const Stage& stage,const Value& finding,I start,I end,
        const ControlView& control) {
    poll(control);
    const Value* witness=nullptr;bool duplicate=false;
    const auto& public_rows=rows(get(get(finding,"evidence"),"public_mechanisms"));
    // The existing public kernel produces at most nine families. A changed or
    // malformed producer must not turn a supplemental projection into a scan.
    if(public_rows.size()>9)throw std::invalid_argument("render stage witness family limit");
    for(const auto& row:public_rows)if(get(row,"mechanism").text()==stage.id) {
        duplicate=witness!=nullptr;witness=&row;
    }
    const auto minimum=perfsage::unit::scoped_impact_threshold(finding);
    const auto& coverage=get(finding,"query_coverage");
    const bool covered=yes(get(coverage,"complete"))&&get(coverage,"unknown_ns").integer(-1)==0;
    const auto& responsibility=get(finding,"frame_responsibility");
    const bool transferred=get(responsibility,"status").text()=="linked"&&
        get(responsibility,"accounting").text()=="responsibility_path";
    const bool wait=std::string_view(stage.id)=="aosp_render_sync_wait";
    const I measured=witness?get(*witness,"impact_ns").integer(-1):-1;
    const bool valid=witness&&!duplicate&&measured>=minimum&&measured<=end-start&&
        get(*witness,"evidence_kind").text()=="stage_measurement"&&
        get(*witness,"baseline_digest").text()==perfsage_public_mechanisms_baseline();
    // UI wait is contextual only: R12-WAIT owns waiting explanations. Under
    // responsibility replacement it cannot be added to RenderThread work.
    const bool identity_ok=get(get(finding,"thread_identity"),"status").text()!="multiple_incarnations";
    const bool admitted=valid&&covered&&identity_ok&&!wait;
    const char* status=duplicate?"conflicting_witnesses":!witness?"not_observed":
        !valid?"witness_not_admissible":!covered?"scheduler_coverage_incomplete":
        !identity_ok?"thread_incarnation_ambiguous":
        wait?(transferred?"replaced_by_render_responsibility":"context_only_wait"):"measured_stage";
    return Object{{"mechanism",stage.id},{"proposal_key",stage.proposal},
        {"status",status},{"measurement_axis",stage.axis},
        {"local_duration_ns",valid?Value(measured):Value()},
        {"impact_duration_ns",admitted?Value(measured):Value()},
        {"impact_threshold_ns",minimum},{"evidence_kind","stage_measurement"},
        {"causal_status","not_established"},{"action_eligibility","not_established"},
        {"witness_ref",witness?Value(Object{{"container","finding.evidence.public_mechanisms"},
            {"mechanism",stage.id}}):Value()}};
}
}

RenderUiRtProjection project_render_ui_rt_evidence(const Value& findings,
        const Value& unit_identity,const EvidenceMemoryReservation& prepaid,
        const ControlView& control) {
    poll(control);RenderUiRtProjection output;
    const auto* input=std::get_if<Array>(&findings.data);
    if(!input)throw std::invalid_argument("render UI/RT findings must be an array");
    const auto remaining_bytes=prepaid.derived_bytes>shared_bytes?0:shared_bytes-prepaid.derived_bytes;
    const auto remaining_strings=prepaid.string_bytes>shared_strings?0:shared_strings-prepaid.string_bytes;
    const auto bytes=std::min(own_bytes,remaining_bytes),strings=std::min(own_strings,remaining_strings);
    if(bytes<header_bytes||strings<header_strings)return output; // absent means not_recorded.
    output.reservation={header_bytes,header_strings};
    Array records;I examined=0;
    for(std::size_t ordinal=0;ordinal<input->size();++ordinal) {
        poll(control);
        if(record_bytes>bytes-output.reservation.derived_bytes||
                record_strings>strings-output.reservation.string_bytes)break;
        // Charge before allocating this record and its persistent copies.
        output.reservation.derived_bytes+=record_bytes;
        output.reservation.string_bytes+=record_strings;
        const auto& finding=(*input)[ordinal];
        const I start=get(finding,"start_ns").integer(-1),end=get(finding,"end_ns").integer(-1);
        const auto minimum=perfsage::unit::scoped_impact_threshold(finding);(void)minimum;
        Array measurements;
        for(const auto& stage:stages)measurements.push_back(stage_record(stage,finding,start,end,control));
        // No flattening or summing of child threads. Each RT component keeps
        // its own scope and witness references in the immutable finding.
        const auto& responsibility=get(finding,"frame_responsibility");
        Array gaps{"trigger_to_frame_instance_edge_not_produced", "node_content_generation_not_produced"};
        if(get(responsibility,"status").text()!="linked")gaps.emplace_back("ui_render_handoff_not_proven");
        if(get(responsibility,"accounting").text()=="cumulative_thread_time")
            gaps.emplace_back("cumulative_threads_are_not_a_responsibility_partition");
        if(!rows(get(finding,"aosp_frame_context_components")).empty())
            gaps.emplace_back("pre_frame_context_is_not_a_trigger_dependency");
        records.emplace_back(Object{{"finding_ordinal",I(ordinal)},
            {"observation_id",identity(get(finding,"observation_id"))},
            {"source_index",identity(get(get(finding,"scope_identity"),"source_index"))},
            {"thread_id",identity(get(finding,"thread_id"))},{"start_ns",start},{"end_ns",end},
            {"stages",std::move(measurements)},{"local_work",local_work(finding,start,end,control)},
            {"missing_relations",std::move(gaps)},
            {"render_components_ref",rows(get(finding,"frame_components")).empty()?Value():
                Value("finding.frame_components")},
            {"responsibility_ref",get(responsibility,"status").text()=="linked"?
                Value("finding.frame_responsibility"):Value()},
            {"scope_status","local_evidence_only"}});
        ++examined;
    }
    output.evidence=Object{{"schema","render-ui-rt-evidence/1"},
        {"unit_identity",identity(unit_identity)},
        {"method","reuse-public-mechanisms-and-responsibility/1"},
        {"source_baseline_digest",perfsage_public_mechanisms_baseline()},
        {"version_applicability","upstream_reference_vendor_build_unverified"},
        {"findings_ref","immutable_unit_findings_by_source_observation_thread_bounds"},
        {"count_unit","investigation_scope"},
        {"records",std::move(records)},{"eligible",I(input->size())},{"examined",examined},
        {"omitted",I(input->size())-examined},{"collection_complete",std::size_t(examined)==input->size()},
        {"mechanisms_fully_checked",false},{"additional_queries",0},
        {"derived_reserved_bytes",I(output.reservation.derived_bytes)},
        {"string_reserved_bytes",I(output.reservation.string_bytes)}};
    poll(control);return output;
}
}
