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
// The five reviewed semantics are the caller's external facts. A missing or
// different string keeps the access unknown; none of them is derived here.
const char* reviewed_semantics(const Value& v) {
    if(at(v,"file_semantics").text()!="immutable_regular_file_same_open_description_generation"||
       at(v,"call_mapping").text()!="bound_markers_enclose_only_corresponding_pread"||
       at(v,"read_effects").text()!="no_per_read_validation_or_observable_side_effects"||
       at(v,"buffer_effects").text()!="distinct_valid_nonoverlapping_destinations_first_unmodified"||
       at(v,"failure_semantics").text()!="repeat_validation_not_required_fallback_on_short_or_error")
        return "io_file_generation_effects_or_errors_unknown";
    return nullptr;
}
// A reviewed record must describe exactly this file generation, range and
// byte result; the returned byte count is never implied by the request length.
bool same_resource_range(const Value& access,const Value& v,I offset,I length) {
    return at(access,"offset").integer(-1)==offset&&at(access,"length").integer(-1)==length&&
        at(access,"result").integer(-1)==length&&at(access,"dev").text()==at(v,"dev").text()&&
        at(access,"ino").text()==at(v,"ino").text()&&
        at(access,"file_generation").text()==at(v,"file_generation").text();
}
bool change_expressions(const std::set<std::string>& names,std::size_t expected) {
    if(names.size()!=expected)return false;
    for(const auto& name:names)if(!word(name))return false;
    return true;
}
bool repeat_calls_bound(const Value& f,I tid,const Value*& a,const Value*& b,const Value& v,const ControlView& c) {
    a=call(f,tid,at(v,"first_read"),c);b=call(f,tid,at(v,"second_read"),c);
    if(!a||!b||a==b)return false;
    // The bound calls must be complete synchronous measured calls in this
    // order, and the second one must contain measured IO work.
    if(at(*a,"end_ns").integer()>at(*b,"start_ns").integer())return false;
    return at(at(*b,"states_ns"),"io").integer()>0;
}
// pread-reuse-contract/1: the second read repeats the same exact range.
SolutionEvidence io_reuse(const Value& f,I tid,const Value& v,const ControlView& c) {
    if(at(v,"schema").text()!="pread-reuse-contract/1"||!ref(at(v,"evidence_ref")))return failure("io_access_contract_missing");
    if(const auto* why=reviewed_semantics(v))return failure(why);
    if(!ref(at(v,"file_generation"))||!ref(at(v,"dev"))||!ref(at(v,"ino")))return failure("io_file_generation_effects_or_errors_unknown");
    if(!file_observed(f,tid,v,c))return failure("native_io_file_identity_missing");
    const Value* a=nullptr;const Value* b=nullptr;
    if(!repeat_calls_bound(f,tid,a,b,v,c))return failure("native_ordered_io_call_bindings_missing");
    if(at(at(*b,"states_ns"),"io").integer()<threshold(f))return failure("bound_repeat_read_not_core_io_work");
    const I offset=at(v,"offset").integer(-1),length=at(v,"length").integer(-1);
    if(offset<0||offset>9007199254740991LL||length<=0||length>1048576||offset>9007199254740991LL-length||
       at(v,"first_result").integer(-1)!=length||at(v,"second_result").integer(-1)!=length)
        return failure("io_exact_successful_repeat_range_missing");
    for(const char* key:{"first_access","second_access"})
        if(!same_resource_range(at(v,key),v,offset,length))
            return failure("io_access_records_not_same_resource_and_range");
    const auto fd=at(v,"fd_expression").text(),ba=at(v,"first_buffer").text(),bb=at(v,"second_buffer").text(),
        ra=at(v,"first_result_expression").text(),rb=at(v,"second_result_expression").text();
    if(!change_expressions(std::set<std::string>{fd,ba,bb,ra,rb},5))return failure("io_change_expression_unsupported");
    const auto n=std::to_string(length),off=std::to_string(offset),first=ra+" = pread("+fd+", "+ba+", "+n+", "+off+");",
        second=rb+" = pread("+fd+", "+bb+", "+n+", "+off+");";
    auto out=ready("native_io_file_calls_and_reviewed_exact_repeat_range",v,*b,first+"\n"+second,
        first+"\nif ("+ra+" == "+n+") {\n    memcpy("+bb+", "+ba+", "+n+");\n    "+rb+" = "+ra+";\n} else {\n    "+second+"\n}",
        "仅在核验的不可变文件同一打开代次与相同区间复用已成功读取的数据；首次短读或错误保留第二次pread。保留各调用者返回值、独立目标缓冲与原持久化协议；验证错误/短读、文件更换、冷热IO、字节正确性、内存和目标延迟；失败恢复第二次读取。");
    out.change["dev"]=at(v,"dev");out.change["ino"]=at(v,"ino");out.change["file_generation"]=at(v,"file_generation");
    out.change["offset"]=offset;out.change["length"]=length;out.change["access_arguments_origin"]="caller_reviewed_not_inferred_from_mm_file";
    out.refs.items().push_back(Object{{"kind","native_first_read_binding"},{"call",*a}});return out;
}
// pread-reuse-contract/2: two ordered, contiguous ranges of the same file
// generation become one bounded read. Only a complete combined read is split;
// every short read, error or unverified file generation keeps both calls.
SolutionEvidence io_adjacent_merge(const Value& f,I tid,const Value& v,const ControlView& c) {
    if(!ref(at(v,"evidence_ref")))return failure("io_access_contract_missing");
    if(const auto* why=reviewed_semantics(v))return failure(why);
    if(!ref(at(v,"file_generation"))||!ref(at(v,"dev"))||!ref(at(v,"ino")))return failure("io_file_generation_effects_or_errors_unknown");
    if(at(v,"adjacency_semantics").text()!="contiguous_ordered_same_open_generation_no_overlap")
        return failure("io_adjacency_semantics_unknown");
    if(!file_observed(f,tid,v,c))return failure("native_io_file_identity_missing");
    const Value* a=nullptr;const Value* b=nullptr;
    if(!repeat_calls_bound(f,tid,a,b,v,c))return failure("native_ordered_io_call_bindings_missing");
    if(at(at(*b,"states_ns"),"io").integer()<threshold(f))return failure("bound_repeat_read_not_core_io_work");
    const auto& first=at(v,"first_access");const auto& second=at(v,"second_access");
    const I first_offset=at(first,"offset").integer(-1),first_length=at(first,"length").integer(-1);
    const I second_offset=at(second,"offset").integer(-1),second_length=at(second,"length").integer(-1);
    const auto bounded=[&](I offset,I length){return offset>=0&&length>0&&length<=1048576&&offset<=9007199254740991LL-length;};
    if(!bounded(first_offset,first_length)||!bounded(second_offset,second_length))
        return failure("io_exact_successful_adjacent_range_missing");
    if(first_length>1048576-second_length)return failure("io_adjacent_merge_range_exceeds_bounded_scratch");
    const I total=first_length+second_length;
    // Adjacency is an exact ordered relation, not a near-by heuristic: an
    // overlap, a gap or a reversed order is a different access pattern.
    if(second_offset!=first_offset+first_length||first_offset>9007199254740991LL-total)
        return failure("io_adjacent_ranges_not_mergeable");
    if(!same_resource_range(first,v,first_offset,first_length)||!same_resource_range(second,v,second_offset,second_length))
        return failure("io_access_records_not_same_resource_and_range");
    if(at(v,"merge_buffer_bytes").integer(-1)!=total)return failure("io_merge_buffer_allocation_missing");
    const auto fd=at(v,"fd_expression").text(),ba=at(v,"first_buffer").text(),bb=at(v,"second_buffer").text(),
        ra=at(v,"first_result_expression").text(),rb=at(v,"second_result_expression").text(),
        scratch=at(v,"merge_buffer").text(),merged=at(v,"merge_result_expression").text();
    if(!change_expressions(std::set<std::string>{fd,ba,bb,ra,rb,scratch,merged},7))
        return failure("io_change_expression_unsupported");
    const auto la=std::to_string(first_length),lb=std::to_string(second_length),
        oa=std::to_string(first_offset),ob=std::to_string(second_offset),lt=std::to_string(total);
    const std::string first_call=ra+" = pread("+fd+", "+ba+", "+la+", "+oa+");",
        second_call=rb+" = pread("+fd+", "+bb+", "+lb+", "+ob+");",
        merged_call=merged+" = pread("+fd+", "+scratch+", "+lt+", "+oa+");";
    const std::string after=merged_call+"\nif ("+merged+" == "+lt+") {\n    "+ra+" = "+la+";\n    memcpy("+ba+", "+
        scratch+", "+la+");\n    "+rb+" = "+lb+";\n    memcpy("+bb+", "+scratch+" + "+la+", "+lb+");\n} else {\n    "+
        first_call+"\n    "+second_call+"\n}";
    auto out=ready("native_io_file_calls_and_reviewed_adjacent_exact_ranges",v,*b,first_call+"\n"+second_call,after,
        "仅在核验的不可变文件同一打开代次且两段区间前后相接时合并为一次pread；仅当合并读取完整成功才拆分到各自目标缓冲，否则按原顺序回退两次pread。节省上限是第二次读取已实测的IO，不删除任何fsync、不改变持久化或目标字节；需验证短读/错误回退、返回值、两目标内容、额外临时缓冲占用与内存延迟、文件更换和冷热IO。");
    out.change["dev"]=at(v,"dev");out.change["ino"]=at(v,"ino");out.change["file_generation"]=at(v,"file_generation");
    out.change["first_offset"]=first_offset;out.change["first_length"]=first_length;
    out.change["second_offset"]=second_offset;out.change["second_length"]=second_length;
    out.change["merge_offset"]=first_offset;out.change["merge_length"]=total;
    out.change["merge_scratch_bytes"]=total;
    out.change["access_arguments_origin"]="caller_reviewed_not_inferred_from_mm_file";
    out.refs.items().push_back(Object{{"kind","native_first_read_binding"},{"call",*a}});
    out.refs.items().push_back(Object{{"kind","native_second_read_binding"},{"call",*b}});
    return out;
}
}
SolutionEvidence prepare_io_change(const Value& finding, I tid, const Value& context, const ControlView& c) {
    resource_solution_support::poll(c);
    const auto& contract=resource_solution_support::at(context,"pread_reuse");
    if(resource_solution_support::at(contract,"schema").text()=="pread-reuse-contract/2")
        return io_adjacent_merge(finding,tid,contract,c);
    return io_reuse(finding,tid,contract,c);
}
}
