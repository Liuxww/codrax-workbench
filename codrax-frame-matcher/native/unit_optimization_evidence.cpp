#include "unit_optimization_evidence.h"
#include "unit_json.h"
#include "unit_buffer_solution.h"
#include "unit_resource_solution.h"
#include <algorithm>
#include <stdexcept>

namespace perfsage::unit {
namespace {
using facts::Object;using facts::Array;
const Value& at(const Value& v,const std::string& key) {
    static const Value none;const auto* p=std::get_if<Object>(&v.data);
    if(!p)return none;const auto it=p->find(key);return it==p->end()?none:it->second;
}
const Array& rows(const Value& v){static const Array empty;const auto* p=std::get_if<Array>(&v.data);return p?*p:empty;}
void poll(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("optimization evidence cancelled");}
bool nonempty(const Value& v){const auto* s=std::get_if<std::string>(&v.data);return s&&!s->empty()&&s->size()<=4096&&s->find_first_not_of(" \r\n\t")!=std::string::npos;}
bool hex(const std::string& s,std::size_t n){return s.size()==n&&s.find_first_not_of("0123456789abcdef")==std::string::npos;}
I incarnation(const Value& f,I tid) {
    if(at(f,"thread_id").integer(-1)==tid) {
        const auto& identity=at(f,"thread_identity");const auto& values=rows(at(identity,"incarnations"));
        if(at(identity,"status").text()=="single_incarnation"&&values.size()==1)return at(values[0],"incarnation").integer(-1);
        return -1;
    }
    for(const char* family:{"frame_components","aosp_frame_context_components"})
        for(const auto& c:rows(at(f,family)))if(at(c,"thread_id").integer(-1)==tid)
            return incarnation(at(c,"finding"),tid);
    return -1;
}
bool relative_path(const std::string& s) {
    if(s.empty()||s.size()>4096||s[0]=='/'||s.find('\\')!=std::string::npos||s.find(':')!=std::string::npos)return false;
    std::size_t pos=0;while(pos<s.size()){auto end=s.find('/',pos);auto part=s.substr(pos,end-pos);
        if(part.empty()||part=="."||part=="..")return false;if(end==std::string::npos)break;pos=end+1;}
    return s.back()!='/';
}

}
SolutionEvidence OptimizationEvidence::resolve(const std::string& recipe,const Value& finding,
        I tid,const Value& witnesses,const ControlView& c) {
    try{return resolve_checked(recipe,finding,tid,witnesses,c);}
    catch(const std::out_of_range&){SolutionEvidence out;out.reason="external_evidence_integer_out_of_range";return out;}
    catch(const std::bad_variant_access&){SolutionEvidence out;out.reason="external_evidence_type_invalid";return out;}
    catch(const std::invalid_argument&){SolutionEvidence out;out.reason="external_evidence_invalid";return out;}
}
const Value* OptimizationEvidence::observation_context(const Value& finding,I tid,
        std::string& reason,const ControlView& c) {
    poll(c);reason="solution_evidence_missing";
    if(!sources_indexed_) {
        for(const auto& s:rows(sources_)) {
            poll(c);const auto inserted=source_index_.emplace(at(s,"source_id").text(),&s);
            if(!inserted.second)inserted.first->second=nullptr;
        }
        sources_indexed_=true;
    }
    const auto entry=source_index_.find(at(finding,"source_id").text());
    if(entry==source_index_.end())return nullptr;
    const auto* source=entry->second;
    if(!source){reason="source_identity_ambiguous";return nullptr;}
    const Value* imported=&at(*source,"optimization_evidence");
    const auto& asset=at(*source,"optimization_evidence_asset");
    if(!asset.null()) {
        if(!imported->null()){reason="evidence_inline_and_asset_ambiguous";return nullptr;}
        if(at(asset,"schema").text()!="optimization-evidence-asset/1"||
           at(asset,"bytes").integer(-1)<0||at(asset,"bytes").integer()>2097152||
           !hex(at(asset,"sha256").text(),64)||!nonempty(at(asset,"path"))) {
            reason="evidence_frozen_asset_invalid";return nullptr;
        }
        const auto key=stable_identity("optimization-evidence-asset",Array{at(asset,"path"),at(asset,"sha256"),at(asset,"bytes")});
        auto found=imported_contexts_.find(key);
        if(found==imported_contexts_.end()) {
            Value saved;
            // This is a local, hash-bound auxiliary document, not a Trace or
            // intermediate fact projection. Never mask cancellation as a gap.
            poll(c);
            try {saved=read_verified_receipt(asset);}catch(const std::bad_alloc&) {throw;}catch(const std::exception&) {poll(c);}
            poll(c);
            const auto bytes=saved.null()?0:std::size_t(at(asset,"bytes").integer());
            if(imported_context_bytes_+bytes>16777216||imported_contexts_.size()>=1024) {
                imported_contexts_.clear();imported_context_bytes_=0;
            }
            imported_context_bytes_+=bytes;
            found=imported_contexts_.emplace(key,std::move(saved)).first;
        }
        if(found->second.null()) {reason="evidence_frozen_asset_unavailable_or_changed";return nullptr;}
        const auto& document=found->second;const auto& binding=at(document,"binding");
        if(at(document,"schema").text()!="optimization-evidence-input/1"||
           at(binding,"source_id").text()!=at(*source,"source_id").text()||
           at(binding,"trace_sha256").text()!=at(*source,"sha256").text()) {
            reason="evidence_frozen_asset_source_mismatch";return nullptr;
        }
        imported=&at(document,"context");
    }
    const auto& context=*imported;
    if(context.null()) {
        const auto& intake=at(*source,"optimization_evidence_intake");
        if(at(intake,"status").text()=="unavailable")reason="evidence_intake_"+at(intake,"reason").text();
        return nullptr;
    }
    const auto fail=[&](const char* why){reason=why;return static_cast<const Value*>(nullptr);};
    if(at(context,"schema").text()!="optimization-evidence/1"||
       at(context,"source_id").text()!=at(*source,"source_id").text()||
       !hex(at(*source,"sha256").text(),64)||at(context,"trace_sha256").text()!=at(*source,"sha256").text())return fail("trace_evidence_identity_mismatch");
    const auto& validity=at(context,"scope");
    const I life=incarnation(finding,tid);
    if(life<=0||at(validity,"thread_id").integer(-1)!=tid||at(validity,"incarnation").integer(-1)!=life||
       at(validity,"start_ns").integer(-1)<0||at(validity,"start_ns").integer(-1)>at(finding,"start_ns").integer(-1)||
       at(validity,"end_ns").integer(-1)<at(finding,"end_ns").integer(-1))return fail("evidence_scope_or_thread_lifetime_mismatch");
    reason.clear();return &context;
}
SolutionEvidence OptimizationEvidence::resolve_checked(const std::string& recipe,const Value& finding,
        I tid,const Value& witnesses,const ControlView& c) {
    SolutionEvidence out;poll(c);
    const bool buffer=recipe=="buffer_release";
    const bool resource=recipe=="rv_incremental"||recipe=="image_target_size"||recipe=="io_access";
    const bool transformation=buffer||resource;
    if(!transformation&&recipe!="capture_disable"&&recipe!="forced_sync_disable") {out.reason="semantic_evidence_adapter_not_implemented";return out;}
    const auto* observed=observation_context(finding,tid,out.reason,c);
    if(!observed)return out;
    const auto& context=*observed;
    const auto fail=[&](const char* reason){out.reason=reason;return out;};
    if(!resource&&rows(witnesses).empty())return fail("native_branch_witness_missing");
    const auto& build=at(context,"build");const Value* hwui=nullptr;
    const auto& example=at(build,"example_only");const auto* example_flag=std::get_if<bool>(&example.data);
    if(at(build,"schema").text()!="codrax-component-build/1"||
       (!example.null()&&(!example_flag||*example_flag)))return fail("component_build_unverified");
    const std::string component_name=buffer?"graphic_surface":recipe=="rv_incremental"?"recyclerview":recipe=="io_access"?"application":recipe=="image_target_size"?"framework":"hwui";
    for(const auto& component:rows(at(build,"components")))if(at(component,"component").text()==component_name) {
        if(hwui)return fail("component_build_ambiguous");hwui=&component;
    }
    const std::string reviewed_repository=buffer?"https://github.com/openharmony/graphic_graphic_surface":recipe=="rv_incremental"?"https://android.googlesource.com/platform/frameworks/support":"https://android.googlesource.com/platform/frameworks/base";
    const std::string reviewed_commit=buffer?"173b05e1bd01657f1743e97bf24427a3855e7e15":recipe=="rv_incremental"?"edd8bafb328feda384a1048242a66d77f12b6699":"99b01a65cc4c104933788b3143285ab6bae65827";
    const bool application=recipe=="io_access";
    if(!hwui||(!application&&(at(*hwui,"repository").text()!=reviewed_repository||at(*hwui,"commit").text()!=reviewed_commit))||
       (application&&(!nonempty(at(*hwui,"repository"))||!hex(at(*hwui,"commit").text(),40)))||
       !nonempty(at(*hwui,"mapping_evidence"))||at(at(*hwui,"capture"),"format").text()!="atrace"||
       at(at(*hwui,"capture"),"namespace").text()!=(buffer?"host":"application"))return fail("reviewed_component_mapping_missing");
    const auto& intent=at(context,"intent");const auto& outputs=rows(at(intent,"required_outputs"));
    if(at(intent,"kind").text()!="interactive_rendering"||outputs.size()!=1||outputs[0].text()!="display"||
       !nonempty(at(intent,"evidence_ref")))return fail("diagnostic_output_or_completion_contract_unknown");
    const auto& setting=at(context,"setting");const bool capture=recipe=="capture_disable";
    if(!transformation&&(!nonempty(at(setting,"evidence_ref"))||at(setting,"origin").text()!="process_snapshot"||
       at(setting,"value").text()!="true"||at(setting,"name").text()!=
           (capture?"debug.hwui.capture_skp_enabled":"Properties::waitForGpuCompletion")||
       at(setting,"kind").text()!=(capture?"system_property":"native_assignment")||
       (capture&&at(setting,"picture_callback").text()!="absent")))return fail("actual_enablement_path_unknown");
    SolutionEvidence prepared_change;
    if(buffer){prepared_change=prepare_buffer_release_change(witnesses,context,c);if(!prepared_change.ready)return prepared_change;}
    if(resource){prepared_change=prepare_resource_change(recipe,finding,tid,context,c);if(!prepared_change.ready)return prepared_change;}
    const auto& site=at(context,transformation?"change_site":"enablement_site");const auto digest=at(site,"sha256").text();
    const auto snapshot=at(site,"snapshot_path").text();
    if(!hex(digest,64)||!hex(at(site,"commit").text(),40)||!nonempty(at(site,"repository"))||
       !relative_path(at(site,"path").text())||!nonempty(at(site,"symbol"))||
       !nonempty(at(site,"mapping_evidence"))||at(site,"line").integer()<=0||!nonempty(at(site,"snapshot_path"))||
       snapshot.find('\0')!=std::string::npos)return fail("actual_change_location_missing");
    if(application&&(at(site,"repository").text()!=at(*hwui,"repository").text()||at(site,"commit").text()!=at(*hwui,"commit").text()))return fail("application_change_site_build_mismatch");
    const std::string before=capture?"setprop debug.hwui.capture_skp_enabled true":"Properties::waitForGpuCompletion = true;";
    const std::string after=capture?"setprop debug.hwui.capture_skp_enabled false":"Properties::waitForGpuCompletion = false;";
    const auto source_error=source_verifier_.verify_block(site,
        transformation?at(prepared_change.change,"before").text():before,capture&&!transformation,transformation,c);
    if(!source_error.empty())return fail(source_error.c_str());
    const I line=at(site,"line").integer();
    out.ready=true;out.reason="native_branch_and_bound_external_facts_complete";
    // Local acquisition paths are not semantic identities; relocating an
    // identical immutable snapshot must not change the solution reference.
    Value identity=context;std::get<Object>(identity[transformation?"change_site":"enablement_site"].data).erase("snapshot_path");
    out.digest=sha256_bytes(identity.json());
    out.location=Object{{"repository",at(site,"repository")},{"commit",at(site,"commit")},{"path",at(site,"path")},
        {"symbol",at(site,"symbol")},{"line",line},{"sha256",digest},{"role","verified_enablement_site"},
        {"applicability","caller_attested_build_mapping_with_native_snapshot_validation"},
        {"symbol_status","caller_attested_not_ast_verified"}};
    out.change=Object{{"before",before},{"after",after},{"scope","enablement_only_not_rendering_protocol"},
        {"apply_mode","manual_review_no_execution"},
        {"activation",capture?"修改本次性能任务的启用脚本后重建进程，保证Properties::load重新读取；先恢复旧值再结束实验":"修改启用者的原生赋值并重建对应构建，重启目标进程；不修改EGL／Vulkan正常同步"}};
    out.refs=Array{Object{{"kind","imported_build_mapping"},{"ref",at(*hwui,"mapping_evidence")}},
        Object{{"kind","imported_enablement_mapping"},{"ref",at(site,"mapping_evidence")}},
        Object{{"kind","imported_run_contract"},{"ref",at(intent,"evidence_ref")}},
        Object{{"kind","imported_process_snapshot"},{"ref",at(setting,"evidence_ref")}},
        Object{{"kind","native_source_content_check"},{"sha256",digest},{"line",line},{"verifier","source-block-verification/2"}}};
    if(transformation) {
        out.change=std::move(prepared_change.change);out.refs=std::move(prepared_change.refs);
        out.refs.items().emplace_back(Object{{"kind","imported_build_mapping"},{"ref",at(*hwui,"mapping_evidence")}});
        out.refs.items().emplace_back(Object{{"kind","imported_change_site_mapping"},{"ref",at(site,"mapping_evidence")},{"sha256",digest},{"line",line}});
        out.refs.items().emplace_back(Object{{"kind","imported_run_contract"},{"ref",at(intent,"evidence_ref")}});
        out.refs.items().emplace_back(Object{{"kind","native_source_content_check"},{"sha256",digest},
            {"line",line},{"verifier","source-block-verification/2"}});
        out.reason=prepared_change.reason;out.location["role"]=buffer?"verified_consumer_handoff_site":"verified_resource_change_site";
    }
    return out;
}
}
