#include "unit_buffer_solution.h"
#include "hitrace_name.h"
#include <algorithm>
#include <stdexcept>
namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
const Value& at(const Value& v,const char* key){static const Value none;const auto* o=std::get_if<Object>(&v.data);if(!o)return none;auto i=o->find(key);return i==o->end()?none:i->second;}
const Array& rows(const Value& v){static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;}
bool yes(const Value& v){const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
bool word(const std::string& s){return !s.empty()&&s.size()<=128&&s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")==std::string::npos&&!(s[0]>='0'&&s[0]<='9');}
bool ref(const Value& v){const auto s=v.text();return !s.empty()&&s.size()<=4096&&s.find_first_not_of(" \t\r\n")!=std::string::npos;}
const Value* call(const Value& cycle,const Value& binding) {
    const Value* selected=nullptr;
    for(const auto& f:rows(at(cycle,"pre_release_calls")))
        if(perfsage::hitrace_name(at(f,"name").text())==at(binding,"name").text()&&
           at(f,"start_ns").integer(-1)==at(binding,"start_ns").integer(-2)&&
           at(f,"end_ns").integer(-1)==at(binding,"end_ns").integer(-2)) {
            if(selected)return nullptr;selected=&f;
        }
    return selected;
}
}
SolutionEvidence prepare_buffer_release_change(const Value& witnesses,const Value& context,const ControlView& c) {
    if(c.cancelled&&*c.cancelled)throw std::runtime_error("buffer solution cancelled");
    SolutionEvidence out;const auto fail=[&](const char* r){out.reason=r;return out;};
    const auto& contract=at(context,"buffer_release");
    if(at(contract,"schema").text()!="buffer-release-contract/1"||!ref(at(contract,"evidence_ref")))return fail("buffer_source_contract_missing");
    if(at(contract,"last_use_semantics").text()!="submission_complete_no_later_cpu_access"||
       at(contract,"fence_protocol").text()!="forward_covering_release_fence"||
       at(contract,"work_effects").text()!="no_buffer_fence_or_ordering_dependencies"||
       at(contract,"error_contract").text()!="release_once_same_fence_on_all_paths")return fail("last_use_fence_or_independence_not_reviewed");
    const Value* cycle=nullptr;
    for(const auto& witness:rows(witnesses)) {
        if(c.cancelled&&*c.cancelled)throw std::runtime_error("buffer solution cancelled");
        const auto& value=at(witness,"release_facts");
        if(at(value,"status").text()!="generation_observed"||
           at(value,"queue_id").text()!=at(contract,"queue_id").text()||
           at(value,"buffer_sequence").text()!=at(contract,"buffer_sequence").text()||
           at(value,"release").json()!=at(contract,"release").json()||
           at(value,"acquire").json()!=at(contract,"acquire").json())continue;
        if(cycle)return fail("buffer_generation_ambiguous");cycle=&value;
    }
    if(!cycle)return fail("native_same_buffer_generation_missing");
    if(yes(at(*cycle,"calls_truncated")))return fail("pre_release_call_evidence_truncated");
    const auto* last=call(*cycle,at(contract,"last_use"));const auto* work=call(*cycle,at(contract,"independent_work"));
    if(!last||!work||last==work||!yes(at(*last,"scheduler_coverage_complete"))||!yes(at(*work,"scheduler_coverage_complete"))||
       at(*last,"end_ns").integer()>at(*work,"start_ns").integer()||
       at(*work,"end_ns").integer()>at(at(*cycle,"release"),"start_ns").integer()||at(*work,"running_ns").integer()<=0)
        return fail("last_use_or_independent_work_not_observed_in_order");
    I overlap=0;
    for(const auto& range:rows(at(*cycle,"wait_intervals_ns")))if(rows(range).size()==2) {
        const I a=std::max(range.items()[0].integer(),at(*work,"start_ns").integer()),
                b=std::min(range.items()[1].integer(),at(*work,"end_ns").integer());if(a<b)overlap+=b-a;
    }
    if(overlap<=0)return fail("independent_work_not_on_observed_producer_wait");
    const auto buffer=at(contract,"buffer_expression").text(),fence=at(contract,"fence_expression").text();
    const auto submit=at(contract,"submit_function").text(),work_fn=at(contract,"work_function").text();
    if(!word(buffer)||!word(fence)||buffer==fence||!word(submit)||!word(work_fn)||submit==work_fn)
        return fail("buffer_change_expression_unsupported");
    const std::string use=submit+"("+buffer+", "+fence+");",independent=work_fn+"();",
        release="consumer->ReleaseBuffer("+buffer+", "+fence+");";
    out.ready=true;out.reason="buffer_generation_last_use_independent_work_and_fence_contract_bound";
    out.change=Object{{"before",use+"\n"+independent+"\n"+release},{"after",use+"\n"+release+"\n"+independent},
        {"scope","consumer_handoff_same_buffer_same_fence"},{"apply_mode","manual_review_no_execution"},
        {"consumer_thread_id",at(at(*cycle,"release"),"thread_id")},{"producer_thread_id",at(*cycle,"producer_thread_id")},
        {"queue_id",at(*cycle,"queue_id")},{"buffer_sequence",at(*cycle,"buffer_sequence")},{"generation_id",at(*cycle,"generation_id")},
        {"activation","在核验的消费调用位置仅交换独立工作与ReleaseBuffer，原样传递同一个release Fence；不等待GPU完成、不缩短真实资源使用、不增加Buffer数量。重建后验证释放与生产者恢复、画面和错误路径；异常时恢复原顺序。"},
        {"observed_work_wait_overlap_ns",overlap},{"overlap_accounting","reference_only_not_estimated_gain"},
        {"fence_signal_required_before_release",false}};
    out.refs=Array{Object{{"kind","native_buffer_generation"},{"generation_id",at(*cycle,"generation_id")},
        {"acquire",at(*cycle,"acquire")},{"release",at(*cycle,"release")}},
        Object{{"kind","native_last_cpu_use_binding"},{"call",*last}},
        Object{{"kind","native_independent_work_binding"},{"call",*work}},
        Object{{"kind","caller_reviewed_resource_effect_contract"},{"ref",at(contract,"evidence_ref")},
            {"fence_signal_status","not_observed_not_required_for_handoff"}}};
    return out;
}
}
