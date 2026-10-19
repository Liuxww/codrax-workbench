#include "unit_io_solution.h"
#include "unit_resource_solution_support.h"
#include <set>

namespace perfsage::unit {
namespace {
using namespace resource_solution_support;
// mm_file proves only file association, never offset/bytes, cache miss or a
// syscall. Exact access arguments/results come from the reviewed access record.
bool file_observed(const Value& f,I tid,const Value& v,const ControlView& c) {
    poll(c);
    if(at(f,"thread_id").integer(-1)==tid)for(const auto& io:rows(at(at(f,"kernel_wait_context"),"io_requests"))) {
        if(at(io,"dev").text()!=at(v,"dev").text())continue;
        auto ino=at(io,"ino_text").text();if(ino.empty())ino=at(io,"ino").text();
        if(ino==at(v,"ino").text())return true;
    }
    // Reuse the authoritative whole-frame IO evidence. The public request
    // presentation can be empty when a page-cache event precedes a D-IO slice;
    // that must not discard the already admitted file association. Per-file
    // equal-share amounts are estimates, never a measured saving here.
    const auto label="dev "+at(v,"dev").text()+" ino "+at(v,"ino").text();
    const auto matches=[&](const Value& cause) {
        return at(cause,"status").text()=="supported"&&at(cause,"root_cause_id").text()=="io_blocking"&&
            at(cause,"thread_id").integer(-1)==tid&&at(at(cause,"io_detail"),"file").text()==label;
    };
    if(matches(at(f,"primary_conclusion")))return true;
    for(const auto& cause:rows(at(f,"hypotheses")))if(matches(cause))return true;
    for(const char* family:{"frame_components","aosp_frame_context_components"})for(const auto& part:rows(at(f,family)))
        if(file_observed(at(part,"finding"),tid,v,c))return true;
    return false;
}
SolutionEvidence io_change(const Value& f,I tid,const Value& v,const ControlView& c) {
    if(at(v,"schema").text()!="pread-reuse-contract/1"||!ref(at(v,"evidence_ref")))return failure("io_access_contract_missing");
    if(at(v,"file_semantics").text()!="immutable_regular_file_same_open_description_generation"||
       at(v,"call_mapping").text()!="bound_markers_enclose_only_corresponding_pread"||
       at(v,"read_effects").text()!="no_per_read_validation_or_observable_side_effects"||
       at(v,"buffer_effects").text()!="distinct_valid_nonoverlapping_destinations_first_unmodified"||
       at(v,"failure_semantics").text()!="repeat_validation_not_required_fallback_on_short_or_error"||
       !ref(at(v,"file_generation"))||!ref(at(v,"dev"))||!ref(at(v,"ino")))return failure("io_file_generation_effects_or_errors_unknown");
    if(!file_observed(f,tid,v,c))return failure("native_io_file_identity_missing");
    const auto* a=call(f,tid,at(v,"first_read"),c);const auto* b=call(f,tid,at(v,"second_read"),c);
    if(!a||!b||a==b||at(*a,"end_ns").integer()>at(*b,"start_ns").integer()||
       at(at(*b,"states_ns"),"io").integer()<=0)return failure("native_ordered_io_call_bindings_missing");
    if(at(at(*b,"states_ns"),"io").integer()<threshold(f))return failure("bound_repeat_read_not_core_io_work");
    const I offset=at(v,"offset").integer(-1),length=at(v,"length").integer(-1);
    if(offset<0||offset>9007199254740991LL||length<=0||length>1048576||offset>9007199254740991LL-length||
       at(v,"first_result").integer(-1)!=length||at(v,"second_result").integer(-1)!=length)
        return failure("io_exact_successful_repeat_range_missing");
    for(const char* key:{"first_access","second_access"}) {
        const auto& access=at(v,key);
        if(at(access,"offset").integer(-1)!=offset||at(access,"length").integer(-1)!=length||
           at(access,"result").integer(-1)!=length||at(access,"dev").text()!=at(v,"dev").text()||
           at(access,"ino").text()!=at(v,"ino").text()||at(access,"file_generation").text()!=at(v,"file_generation").text())
            return failure("io_access_records_not_same_resource_and_range");
    }
    const auto fd=at(v,"fd_expression").text(),ba=at(v,"first_buffer").text(),bb=at(v,"second_buffer").text(),
        ra=at(v,"first_result_expression").text(),rb=at(v,"second_result_expression").text();
    std::set<std::string> names{fd,ba,bb,ra,rb};if(names.size()!=5)return failure("io_change_expression_unsupported");
    for(const auto& name:names)if(!word(name))return failure("io_change_expression_unsupported");
    const auto n=std::to_string(length),off=std::to_string(offset),first=ra+" = pread("+fd+", "+ba+", "+n+", "+off+");",
        second=rb+" = pread("+fd+", "+bb+", "+n+", "+off+");";
    auto out=ready("native_io_file_calls_and_reviewed_exact_repeat_range",v,*b,first+"\n"+second,
        first+"\nif ("+ra+" == "+n+") {\n    memcpy("+bb+", "+ba+", "+n+");\n    "+rb+" = "+ra+";\n} else {\n    "+second+"\n}",
        "仅在核验的不可变文件同一打开代次与相同区间复用已成功读取的数据；首次短读或错误保留第二次pread。保留各调用者返回值、独立目标缓冲与原持久化协议；验证错误/短读、文件更换、冷热IO、字节正确性、内存和目标延迟；失败恢复第二次读取。");
    out.change["dev"]=at(v,"dev");out.change["ino"]=at(v,"ino");out.change["file_generation"]=at(v,"file_generation");
    out.change["offset"]=offset;out.change["length"]=length;out.change["access_arguments_origin"]="caller_reviewed_not_inferred_from_mm_file";
    out.refs.items().push_back(Object{{"kind","native_first_read_binding"},{"call",*a}});return out;
}
}
SolutionEvidence prepare_io_change(const Value& finding, I tid, const Value& context, const ControlView& c) {
    resource_solution_support::poll(c);
    return io_change(finding,tid,resource_solution_support::at(context,"pread_reuse"),c);
}
}
