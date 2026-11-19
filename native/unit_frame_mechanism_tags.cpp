#include "unit_frame_mechanism_tags.h"
#include "hitrace_name.h"
#include "marker_semantics.h"
#include "analysis_evidence.h"
#include "unit_finding_projection.h"
#include <algorithm>
#include <cctype>

namespace perfsage::unit {
namespace {
using I = std::int64_t;
using facts::Array;
using facts::Object;
using facts::Value;
using finding_projection::member;

const Array& rows(const Value& value) {
    static const Array empty;
    const auto* array=std::get_if<Array>(&value.data);
    return array?*array:empty;
}

std::string lower(std::string_view name) {
    std::string result(name);
    for(auto& c:result)c=static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return result;
}

bool contains_folded(std::string_view value,std::string_view lowercase_token) {
    return std::search(value.begin(),value.end(),lowercase_token.begin(),lowercase_token.end(),
        [](unsigned char ch,char expected){return std::tolower(ch)==expected;})!=value.end();
}

I process_of(const facts::Store& store,I tid) {
    const auto* pid=store.process_id(tid);
    return pid?*pid:-1;
}

bool uses_accessibility(std::string_view name) {
    return name.find("accessibility")!=name.npos||name.find("accessibiliy")!=name.npos;
}

bool accessibility_interface(std::string_view name) {
    return name.find("android.view.accessibility.IAccessibilityManager")!=name.npos||
           name.find("android.view.accessibiliy.IAccessibilityManager")!=name.npos;
}

bool compiler_worker(std::string_view name) {
    // The trace may provide either the full thread name or Linux task comm.
    return name=="bisheng_cakend_compilation"||name=="bisheng_backend_compilation"||
           name=="bisheng_cakend_"||name=="bisheng_backend";
}

Span span_of(const Value& row) {
    return {member(row,"start_ns").integer(-1),member(row,"end_ns").integer(-1)};
}

Span intersection(Span a,Span b) {
    return {std::max(a.first,b.first),std::min(a.second,b.second)};
}

template<class Visit>
void visit_overlaps(const std::map<I,std::vector<Span>>& index,I id,Span window,Visit visit) {
    if(window.first>=window.second)return;
    const auto found=index.find(id);
    if(found==index.end())return;
    const auto& spans=found->second;
    for(auto it=std::lower_bound(spans.begin(),spans.end(),window.first,
                [](const Span& span,I start){return span.second<=start;});
            it!=spans.end()&&it->first<window.second;++it)
        visit(intersection(*it,window));
}

void collect_overlaps(const std::map<I,std::vector<Span>>& index,I id,Span window,std::vector<Span>& out) {
    visit_overlaps(index,id,window,[&](Span span){out.push_back(span);});
}

void collect_scheduled(const facts::Store& store,I tid,Span window,bool waiting,std::vector<Span>& out) {
    const auto& states=store.state_rows(tid);
    auto it=std::lower_bound(states.begin(),states.end(),window.first,
        [](const facts::State& state,I start){return state.end<=start;});
    for(;it!=states.end()&&it->start<window.second;++it)
        if(waiting?(it->kind==3||it->kind==4||it->kind==5):it->kind==1) {
            const auto span=intersection(window,{it->start,it->end});
            if(span.first<span.second)out.push_back(span);
        }
}

I duration(std::vector<Span> spans) {
    I total=0;
    for(const auto& [start,end]:interval_union(std::move(spans)))total+=end-start;
    return total;
}
}

FrameMechanismIndex::FrameMechanismIndex(const facts::Store& store,const std::uint32_t* cancelled) {
    for(const auto& [tid,name]:store.thread_names())
        if(uses_accessibility(lower(name)))accessibility_processes_.insert(tid);
    static const std::regex shader_pattern(shader_compile_pattern,std::regex::icase);
    static const std::regex reply_pattern(R"(^\s*binder[ _]+reply(?:$|[\s_(]))",std::regex::icase);
    std::size_t visited=0;
    for(const auto& [tid,functions]:store.function_threads()) {
        const I pid=process_of(store,tid);
        const auto* name=store.thread_name(tid);
        const bool accessibility_binder=accessibility_processes_.count(pid)&&name&&
            lower(*name).find("binder")!=std::string::npos;
        for(const auto& row:functions) {
            if((visited++&4095u)==0&&cancelled&&*cancelled)
                throw std::runtime_error("frame mechanism indexing cancelled");
            if(row.asynchronous||!row.closed)continue;
            const auto semantic=hitrace_name(row.name);
            if(accessibility_binder&&std::regex_search(semantic.begin(),semantic.end(),reply_pattern))
                reply_ends_.push_back(row.end);
            if(accessibility_interface(semantic)) {
                if(row.end>row.start)accessibility_calls_[tid].emplace_back(row.start,row.end);
                else if(row.end==row.start)accessibility_points_[tid].push_back(row.start);
            }
            if(row.end<=row.start)continue;
            const Span span{row.start,row.end};
            if(pid>0&&art_jit_execution(semantic))jit_by_process_[pid].push_back(span);
            if((contains_folded(semantic,"compile")||contains_folded(semantic,"pipeline")||
                    contains_folded(semantic,"creategpuprogram"))&&
                    std::regex_search(semantic.begin(),semantic.end(),shader_pattern))
                shader_[tid].push_back(span);
            // The reviewed execution/wait point names all carry a GC identifier.
            if(contains_folded(semantic,"gc")) {
                const auto kind=analysis::gc_marker_kind(row.name);
                if(kind==1)gc_[tid].push_back(span);
                if(kind==0)gc_wait_[tid].push_back(span);
            }
        }
    }
    for(auto* index:{&jit_by_process_,&shader_,&gc_,&gc_wait_,&accessibility_calls_})
        for(auto& entry:*index)entry.second=interval_union(std::move(entry.second));
    for(auto& entry:accessibility_points_)std::sort(entry.second.begin(),entry.second.end());
    std::sort(reply_ends_.begin(),reply_ends_.end());
}

Value FrameMechanismIndex::tags(const facts::Store& store,const Value& finding) const {
    const Span frame=span_of(finding);
    const I tid=member(finding,"thread_id").integer(-1);
    Spans shader,gc_execution,gc_wait,gc_blocker,shader_blocker,interface,wakeup_times,jit;
    bool interface_point=false,wakeup=false;
    const auto inspect=[&](I thread,Span window,const Value& part) {
        collect_overlaps(shader_,thread,window,shader);
        collect_overlaps(accessibility_calls_,thread,window,interface);
        if(const auto it=accessibility_points_.find(thread);it!=accessibility_points_.end()) {
            const auto& points=it->second;
            const auto point=std::lower_bound(points.begin(),points.end(),window.first);
            interface_point|=point!=points.end()&&*point<window.second;
        }
        visit_overlaps(gc_,thread,window,[&](Span span){collect_scheduled(store,thread,span,false,gc_execution);});
        visit_overlaps(gc_wait_,thread,window,[&](Span span){collect_scheduled(store,thread,span,true,gc_wait);});
        const auto& sleep=member(part,"sleep_investigation");
        const auto inspect_edges=[&](const Value& graph) {
            for(const auto& edge:rows(member(graph,"edges"))) {
                const auto waker=member(edge,"waker_tid").integer(-1);
                if(!accessibility_processes_.count(process_of(store,waker)))continue;
                wakeup=true;
                const auto span=intersection(window,span_of(edge));
                if(span.first<span.second)wakeup_times.push_back(span);
            }
        };
        inspect_edges(member(part,"wakeup_source_graph"));
        for(const auto& segment:rows(member(sleep,"segments")))
            inspect_edges(member(segment,"wakeup_source_graph"));
        for(const auto& blocker:rows(member(sleep,"blocker_ranking"))) {
            if(member(blocker,"contribution_ns").integer(0)<=0)continue;
            const I worker=member(blocker,"thread_id").integer(-1);
            const auto* name=store.thread_name(worker);
            for(const auto& range:rows(member(blocker,"intervals"))) {
                const auto blocked=intersection(window,span_of(range));
                if(blocked.first>=blocked.second)continue;
                if(name&&compiler_worker(*name))shader_blocker.push_back(blocked);
                visit_overlaps(gc_,worker,blocked,[&](Span span){collect_scheduled(store,worker,span,false,gc_blocker);});
            }
        }
    };
    inspect(tid,frame,finding);
    for(const auto& component:rows(member(finding,"frame_components"))) {
        if(member(component,"thread_role").text()!="render")continue;
        const auto& part=member(component,"finding");
        inspect(member(component,"thread_id").integer(-1),intersection(frame,span_of(part)),part);
    }
    Array result;
    const auto add=[&](const char* id,const char* evidence,I measured_ns) {
        Object tag{{"id",id},{"evidence",evidence}};
        if(measured_ns>=0)tag["duration_ns"]=measured_ns;
        result.emplace_back(std::move(tag));
    };
    if(wakeup)add("accessibility_wakeup","wakeup_chain",wakeup_times.empty()?-1:duration(std::move(wakeup_times)));
    else if(interface_point||!interface.empty())
        add("accessibility_wakeup","frame_interface",interface.empty()?-1:duration(std::move(interface)));
    else if(const auto next=std::upper_bound(reply_ends_.begin(),reply_ends_.end(),frame.first);
            next!=reply_ends_.begin()&&frame.first-*std::prev(next)<=70'000'000)
        add("accessibility_wakeup","binder_reply_70ms",frame.first-*std::prev(next));
    if(!shader.empty()||!shader_blocker.empty()) {
        const auto* evidence=shader.empty()?"compilation_dependency":"frame_shader";
        shader.insert(shader.end(),shader_blocker.begin(),shader_blocker.end());
        add("shader_compile",evidence,duration(std::move(shader)));
    }
    collect_overlaps(jit_by_process_,process_of(store,tid),frame,jit);
    if(!jit.empty())add("jit_compile","process_overlap",duration(std::move(jit)));
    if(!gc_execution.empty()||!gc_wait.empty()||!gc_blocker.empty()) {
        const auto* evidence=!gc_execution.empty()?"frame_gc":!gc_wait.empty()?"gc_wait":"gc_dependency";
        gc_execution.insert(gc_execution.end(),gc_wait.begin(),gc_wait.end());
        gc_execution.insert(gc_execution.end(),gc_blocker.begin(),gc_blocker.end());
        add("gc_activity",evidence,duration(std::move(gc_execution)));
    }
    return result;
}

}
