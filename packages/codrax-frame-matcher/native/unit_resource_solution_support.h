#pragma once
#include "unit_optimization_evidence.h"
#include "hitrace_name.h"
#include "marker_semantics.h"
#include "unit_conclusion_impact.h"
#include <stdexcept>
#include <utility>

// Borrowed views over already bounded findings. No source IO, Trace queries,
// root classification, mutable cache or resource ownership.
namespace perfsage::unit::resource_solution_support {
using facts::Object;using facts::Array;
inline const Value& at(const Value& v,const char* k){static const Value none;const auto* o=std::get_if<Object>(&v.data);if(!o)return none;auto i=o->find(k);return i==o->end()?none:i->second;}
inline const Array& rows(const Value& v){static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;}
inline bool yes(const Value& v){const auto* p=std::get_if<bool>(&v.data);return p&&*p;}
inline bool ref(const Value& v){const auto* s=std::get_if<std::string>(&v.data);return s&&!s->empty()&&s->size()<=4096&&s->find_first_not_of(" \t\r\n")!=std::string::npos;}
inline bool digest(const Value& v){const auto* s=std::get_if<std::string>(&v.data);return s&&s->size()==64&&s->find_first_not_of("0123456789abcdef")==std::string::npos;}
inline bool word(const std::string& s){return !s.empty()&&s.size()<=128&&s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")==std::string::npos&&!(s[0]>='0'&&s[0]<='9');}
inline void poll(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("resource solution cancelled");}
// Incarnation/scope are also checked by the shared external evidence verifier.
// A binding must designate one complete synchronous measured call, never an
// async marker, name-only match, or aggregate amount supplied by the caller.
inline void locate(const Value& f,I tid,const Value& binding,const Value*& selected,bool& ambiguous,const ControlView& c) {
    poll(c);
    for(const auto& fn:rows(at(at(f,"native_frame_work_facts"),"functions"))) {
        poll(c);
        if(at(fn,"thread_id").integer(-1)!=tid||
           hitrace_name(at(fn,"name").text())!=at(binding,"name").text()||
           at(fn,"start_ns").integer(-1)!=at(binding,"start_ns").integer(-2)||
           at(fn,"end_ns").integer(-1)!=at(binding,"end_ns").integer(-2))continue;
        if(!yes(at(fn,"marker_complete"))||!yes(at(fn,"scheduler_coverage_complete"))||
           yes(at(fn,"is_async"))||non_stack_marker(at(fn,"name").text(),yes(at(fn,"async_marker")))||
           at(fn,"end_ns").integer()<=at(fn,"start_ns").integer())continue;
        // Identical views of the same call can appear in component projections.
        if(selected&&selected->json()!=fn.json())ambiguous=true;
        selected=&fn;
    }
    for(const char* family:{"frame_components","aosp_frame_context_components"})
        for(const auto& part:rows(at(f,family)))locate(at(part,"finding"),tid,binding,selected,ambiguous,c);
}
inline const Value* call(const Value& f,I tid,const Value& binding,const ControlView& c){const Value* p=nullptr;bool ambiguous=false;locate(f,tid,binding,p,ambiguous,c);return ambiguous?nullptr:p;}
inline I threshold(const Value& f){return perfsage::unit::scoped_impact_threshold(f);}
inline SolutionEvidence failure(const char* why){SolutionEvidence out;out.reason=why;return out;}
inline SolutionEvidence ready(const char* why,const Value& contract,const Value& witness,std::string before,std::string after,const char* activation) {
    SolutionEvidence out;out.ready=true;out.reason=why;
    out.change=Object{{"before",std::move(before)},{"after",std::move(after)},
        {"apply_mode","manual_review_no_execution"},{"activation",activation},
        {"estimated_gain_ns",Value()},{"accounting","references_only_no_change_to_root_or_statistics"}};
    out.refs=Array{Object{{"kind","native_resource_call_binding"},{"call",witness}},
        Object{{"kind","caller_reviewed_resource_semantics"},{"ref",at(contract,"evidence_ref")}}};return out;
}
}
