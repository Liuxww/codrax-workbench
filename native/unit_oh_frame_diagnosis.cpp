#include "unit_oh_frame_diagnosis.h"
#include "unit_conclusion_impact.h"
#include "unit_frame_explanations.h"
#include "hitrace_name.h"
#include "oh_object_evidence.h"
#include <iomanip>
#include <sstream>
#include "transaction_identity.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <string_view>
#include <tuple>

PERFSAGE_KERNEL int perfsage_exclusive_load(const std::int64_t*,const std::int64_t*,std::size_t,
    const std::int64_t*,const std::int64_t*,const std::int64_t*,const std::int64_t*,std::size_t,std::int64_t*);

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;
const Value& get(const Value& v,const char* key) {
    static const Value missing;const auto* o=std::get_if<Object>(&v.data);
    if(!o)return missing;const auto i=o->find(key);return i==o->end()?missing:i->second;
}
const Array& rows(const Value& v) {static const Array empty;const auto* a=std::get_if<Array>(&v.data);return a?*a:empty;}
bool yes(const Value& v){const auto* b=std::get_if<bool>(&v.data);return b&&*b;}
void poll(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("OH frame diagnosis cancelled");}
bool named(std::string_view n,std::string_view p) {
    return n==p||(n.size()>p.size()&&n.substr(0,p.size())==p&&std::string_view(" [:,(|").find(n[p.size()])!=std::string_view::npos);
}
struct Phase {const char* id;const char* title;const char* symbol;const char* source;};
const char* const ui_commit="36e564869291f147d2675c1098dae483eca47ba5";
const char* const rs_commit="0fa4396a14a9717472a45ca45f184338760f720a";
constexpr Phase phases[]={
    {"oh_ui_update_execution","UI状态更新","PipelineContext::FlushDirtyNodeUpdate","ui-context"},
    {"oh_ui_build_execution","UI组件构建","CustomNode::Render","ui-node"},
    {"oh_ui_layout_execution","UI布局任务","UITaskScheduler::FlushLayoutTask","ui-scheduler"},
    {"oh_ui_render_task_execution","UI渲染更新任务","UITaskScheduler::FlushRenderTask","ui-scheduler"},
    {"oh_ui_animation_execution","UI动画","PipelineContext::FlushAnimation","ui-context"},
    {"oh_ui_input_execution","UI输入处理","PipelineContext::FlushTouchEvents","ui-context"},
    {"oh_ui_transaction_execution","UI事务提交","PipelineContext::FlushMessages","ui-context"},
    {"oh_rs_command_execution","RS渲染指令","RSMainThread::ProcessCommandForUniRender","rs-main"},
    {"oh_rs_transaction_handling","RS事务处理","RSMainThread::ProcessCommandForUniRender","rs-main"},
    {"oh_rs_animation_execution","RS动画","RSMainThread::Animate","rs-main"},
    {"oh_rs_occlusion_execution","RS遮挡计算","RSMainThread::CalcOcclusion","rs-main"},
    {"oh_rs_prepare_execution","RS场景准备","RSUniRenderVisitor::QuickPrepareSurfaceRenderNode","rs-visitor"},
    {"oh_rs_sync_execution","RS参数同步","RSDrawFrame::Sync","rs-draw"},
    {"oh_rs_draw_execution","RS绘制调用","RSDrawFrame::Render","rs-draw"},
    {"oh_rs_cache_execution","RS缓存工作","RSSurfaceRenderNodeDrawable::OnDraw","rs-surface"},
    {"oh_rs_handoff_execution","RS线程交接","RSDrawFrame::PostAndWait","rs-draw"},
    {"oh_rs_output_execution","RS输出调用","RSDrawFrame::RenderFrame","rs-draw"},
    {"oh_rs_direct_execution","RS直接合成","RSMainThread::DoDirectComposition","rs-main"},
    {"oh_rs_skip_execution","RS节点跳过检查","RSSurfaceRenderNodeDrawable::OnDraw","rs-surface"},
    {"unclassified","未分类工作","",""}};
constexpr int unclassified=int(std::size(phases))-1;
constexpr bool has_wait_phase(int i) {return i==12||i==14||i==15||i==16;}
const char* const states[]={"running","runnable","sleep","d","io","unknown"};
struct Source {const char* key;const char* repo;const char* path;};
constexpr Source sources[]={
    {"ui-context","arkui_ace_engine","frameworks/core/pipeline_ng/pipeline_context.cpp"},
    {"ui-node","arkui_ace_engine","frameworks/core/components_ng/pattern/custom/custom_node.cpp"},
    {"ui-scheduler","arkui_ace_engine","frameworks/core/pipeline_ng/ui_task_scheduler.cpp"},
    {"rs-main","graphic_graphic_2d","rosen/modules/render_service/core/pipeline/main_thread/rs_main_thread.cpp"},
    {"rs-visitor","graphic_graphic_2d","rosen/modules/render_service/core/pipeline/main_thread/rs_uni_render_visitor.cpp"},
    {"rs-draw","graphic_graphic_2d","rosen/modules/render_service/core/pipeline/render_thread/rs_draw_frame.cpp"},
    {"rs-surface","graphic_graphic_2d","rosen/modules/render_service/core/drawable/rs_surface_render_node_drawable.cpp"}};
Value provenance(int phase) {
    for(const auto& s:sources)if(std::string_view(s.key)==phases[phase].source) {
        const auto* commit=std::string_view(s.repo)=="arkui_ace_engine"?ui_commit:rs_commit;
        return Object{{"repository",std::string("https://github.com/openharmony/")+s.repo},
            {"commit",commit},{"path",s.path},{"symbol",phases[phase].symbol},
            {"url",std::string("https://github.com/openharmony/")+s.repo+"/blob/"+commit+"/"+s.path},
            {"applicability","upstream_reference_vendor_build_unverified"}};
    }
    return Value();
}
// Exact producer families; skipped draws and queue observations never become
// successful drawing or completed rendering. Generic Sync/Animate are RS-only.
int classify(std::string_view n,bool rs) {
    if(!rs) {
        if(named(n,"FlushDirtyNodeUpdate")||named(n,"CustomNodeUpdate")||named(n,"FlushDirtyPropertyNodes"))return 0;
        if(named(n,"Build")||named(n,"CustomNode:BuildItem")||named(n,"CustomNode:BuildRecycle")||named(n,"Builder:BuildLazyItem"))return 1;
        if(named(n,"FlushLayoutTask")||named(n,"CreateTaskMeasure")||named(n,"CreateTaskLayout")||named(n,"Measure")||named(n,"Layout"))return 2;
        if(named(n,"FlushRenderTask")||named(n,"FrameNode::RenderTask")||
            (n.substr(0,10)=="FrameNode["&&n.size()>12&&n.substr(n.size()-12)=="::RenderTask"))return 3;
        if(named(n,"FlushAnimation")||named(n,"FlushAnimationClosure"))return 4;
        if(named(n,"FlushTouchEvents"))return 5;
        if(named(n,"FlushMessages"))return 6;
        return unclassified;
    }
    if(n.substr(0,35)=="RSSurfaceRenderNodeDrawable::OnDraw"&&
       (n.find("SkipDraw")!=std::string_view::npos||n.find("occlusion skip")!=std::string_view::npos||
       n.find("should not paint")!=std::string_view::npos||n.find("surface skipped")!=std::string_view::npos))return 18;
    if(named(n,"RSMainThread::ProcessCommandUni")||n=="RSMainThread::ProcessCommand")return 7;
    if(n.substr(0,5)=="[pid:")return 8;
    if(named(n,"Animate"))return 9;
    if(named(n,"RSMainThread::CalcOcclusion"))return 10;
    if(named(n,"QuickPrepareSurfaceRenderNode")||named(n,"QuickPrepareCanvasRenderNode")||named(n,"QuickPrepareScreenRenderNode")||
        named(n,"RSUniRender::QuickPrepare")||named(n,"RSUniRender:QuickPrepareScreenRenderNode")||
        named(n,"RSUniRender:QuickPrepareLogicalDisplayRenderNode")||
        named(n,"RSUniRenderVisitor::QuickPrepareScreenRenderNode"))return 11;
    if(n=="Sync")return 12;
    if(named(n,"Render vsyncId")||named(n,"RSSurfaceRenderNodeDrawable::OnDraw"))return 13;
    if(named(n,"Drawing cachedImage by capture")||named(n,"DrawCacheImageForMultiScreenView")||named(n,"RSSubThread::DrawableCache")||named(n,"RsSubThreadCache::SubDraw"))return 14;
    if(named(n,"PostAndWait")||n=="UnlockMainThread")return 15;
    if(n=="Repaint"||n=="SwapBuffers"||n=="Commit")return 16;
    if(n=="DoDirectComposition PostProcess")return 17;
    return unclassified;
}
I decimal(std::string_view text) {
    if(text.empty())return -1;I n=0;const auto parsed=std::from_chars(text.data(),text.data()+text.size(),n);
    return parsed.ec==std::errc{}&&parsed.ptr==text.data()+text.size()&&n>=0&&n<=std::numeric_limits<std::int32_t>::max()?n:-1;
}
// The upstream execution-scope emitter uses signed %d. Do not reconstruct
// truncated uint64 indices or accept arbitrary bracket strings as identities.
std::pair<I,I> transaction(std::string_view n) {
    constexpr std::string_view prefix="[pid:",middle=", index:";
    const auto m=n.find(middle);if(n.substr(0,prefix.size())!=prefix||m==n.npos||n.back()!=']')return {-1,-1};
    return {decimal(n.substr(prefix.size(),m-prefix.size())),decimal(n.substr(m+middle.size(),n.size()-m-middle.size()-1))};
}
struct Call {const Value* row;std::string_view name;I start,end;int parent=-1,depth=0,phase=unclassified;I owner=-1;bool valid=true,barrier=false;};
struct Totals {I blocked=0;Array refs,markers;};

}

bool selected_rs_transaction(std::string_view command,std::string_view item,const Value& association,const facts::Store& store) {
    const auto [pid,index]=transaction(item);
    if(pid<=0||index<0)return false;
    perfsage::RsTransactionSelection batch;
    if(!perfsage::rs_transaction_selection(command,batch))return false;
    const perfsage::TransactionIdentity identity{std::uint64_t(pid),std::uint64_t(index)};
    if(std::find(batch.selected.begin(),batch.selected.end(),identity)==batch.selected.end())return false;
    // Ordinary duration frames have no fence application list. Only accept
    // a process leader known to this capture, never a child TID or an RS name.
    if(association.null()) {
        const auto* process=store.process_id(pid);
        const auto* name=store.thread_name(pid);
        return process&&*process==pid&&name&&!name->empty()&&*name!="<...>"&&*name!="render_service";
    }
    for(const auto& app:rows(get(association,"applications")))
        if(get(app,"process_id").integer()==pid)return true;
    return false;
}
OhExecutionPhase oh_execution_phase(std::string_view raw,bool rs) {
    const int i=classify(perfsage::hitrace_name(raw),rs);
    // Transaction labels alone cannot prove membership in the selected batch.
    if(i==unclassified||i==8)return {};
    return {phases[i].id,phases[i].title,has_wait_phase(i)};
}

Value oh_frame_execution_explanations(const Value& finding,const ControlView& control) {
    poll(control);Value result=Array{};const auto& scope=get(finding,"scope");
    const bool rs=get(scope,"frame_domain").text()=="rs";
    const auto platform=get(scope,"platform").text();
    if(!rs&&platform!="harmony"&&platform!="openharmony")return result;
    const I start=get(finding,"start_ns").integer(-1),end=get(finding,"end_ns").integer(-1);
    if(start<0||end<=start)return result;
    const auto& raw=get(finding,"native_frame_work_facts");const auto& input=rows(get(raw,"functions"));
    const auto& schedule=rows(get(raw,"target_state_intervals_ns"));
    if(schedule.size()%3)throw std::invalid_argument("OH frame scheduler columns must have width three");
    if(get(raw,"target_state_intervals_ns").null())return result;
    std::vector<Call> calls;calls.reserve(input.size());std::map<std::string,int> ids;bool ambiguous=false;
    const I tid=get(finding,"thread_id").integer(-1);
    for(const auto& row:input) {
        if((calls.size()&1023u)==0)poll(control);
        if(get(row,"thread_id").integer(-2)!=tid)continue;
        const I a=get(row,"start_ns").integer(-1),b=get(row,"end_ns").integer(-1);
        if(a<start||b>end||b<=a)continue;
        // Keep the borrowed view in the raw Value, never a temporary string.
        const auto* name_storage=std::get_if<std::string>(&get(row,"name").data);
        if(!name_storage)continue;
        Call c{&row,perfsage::hitrace_name(*name_storage),a,b};
        c.valid=yes(get(row,"marker_complete"))&&!yes(get(row,"is_async"))&&!yes(get(row,"async_marker"));
        c.phase=c.valid?classify(c.name,rs):unclassified;
        if(!get(row,"id").null()&&!ids.emplace(get(row,"id").json(),int(calls.size())).second)ambiguous=true;
        calls.push_back(c);
    }
    for(auto& c:calls) {
        const auto parent=ids.find(get(*c.row,"parent_id").json());
        if(parent!=ids.end()) {
            const auto& p=calls[std::size_t(parent->second)];
            if(p.start<=c.start&&p.end>=c.end&&p.row!=c.row)c.parent=parent->second;
            else {c.valid=false;c.phase=unclassified;ambiguous=true;}
        }
    }
    std::vector<unsigned char> visited(calls.size());
    for(std::size_t i=0;i<calls.size();++i) {
        if((i&1023u)==0)poll(control);std::vector<int> path;int at=int(i);
        while(at>=0&&visited[std::size_t(at)]==0) {
            visited[std::size_t(at)]=1;path.push_back(at);at=calls[std::size_t(at)].parent;
            if((path.size()&1023u)==0)poll(control);
        }
        const bool cycle=at>=0&&visited[std::size_t(at)]==1;
        if(cycle)ambiguous=true;
        for(auto j=path.rbegin();j!=path.rend();++j) {
            auto& c=calls[std::size_t(*j)];
            if(cycle){c.valid=false;c.phase=unclassified;c.parent=-1;}
            c.depth=c.parent<0?0:calls[std::size_t(c.parent)].depth+1;visited[std::size_t(*j)]=2;
        }
    }
    std::map<I,const Value*> applications;
    for(const auto& app:rows(get(get(scope,"application_association"),"applications")))
        if(get(app,"process_id").integer(-1)>0)applications.emplace(get(app,"process_id").integer(),&app);
    std::array<Totals,std::size(phases)> measured;
    for(std::size_t i=0;i<calls.size();++i) {
        auto& c=calls[i];if((i&1023u)==0)poll(control);
        if(c.phase==8) {
            const auto identity=transaction(c.name);bool found=false;
            int p=c.parent;
            while(p>=0) {
                const auto& parent=calls[std::size_t(p)];
                if(parent.phase==7&&parent.valid) {
                    perfsage::RsTransactionSelection selected;
                    if(perfsage::rs_transaction_selection(parent.name,selected))
                        found=std::find(selected.selected.begin(),selected.selected.end(),
                            perfsage::TransactionIdentity{std::uint64_t(identity.first),std::uint64_t(identity.second)})!=selected.selected.end();
                    break;
                }
                p=parent.parent;
            }
            if(identity.first>0&&identity.second>=0&&found&&applications.count(identity.first))c.owner=identity.first;
            else {c.phase=unclassified;c.barrier=true;}
        }
        // A generic Sync is meaningful only inside a real RenderFrame scope.
        if(c.phase==12) {
            int p=c.parent;while(p>=0&&calls[std::size_t(p)].name!="RenderFrame")p=calls[std::size_t(p)].parent;
            if(p<0)c.phase=unclassified;
        }
        if(c.phase==unclassified&&!c.barrier)continue;
        auto& total=measured[std::size_t(c.phase)];
        if(total.refs.size()<8) {
            total.refs.emplace_back(Object{{"call_id",get(*c.row,"id")},{"source_lines",get(*c.row,"source_lines")},
                {"start_ns",c.start},{"end_ns",c.end}});
            const auto source_id=get(finding,"source_id").text();
            if(!source_id.empty()&&!get(*c.row,"id").null())total.markers.emplace_back(Object{
                {"name",get(*c.row,"name")},{"source_id",source_id},{"thread_id",tid},
                {"start_ns",c.start},{"end_ns",c.end},
                {"source_function_ref",Object{{"schema","native-work-function-ref/1"},{"source_id",source_id},
                    {"thread_id",tid},{"field","native_frame_work_facts.functions"},{"id",get(*c.row,"id")},
                    {"parent_id",get(*c.row,"parent_id")},{"source_lines",get(*c.row,"source_lines")},
                    {"start_ns",c.start},{"end_ns",c.end}}}});
        }
    }
    I previous=start;std::array<std::vector<I>,6> axes;std::array<I,6> totals{};
    for(std::size_t i=0;i<schedule.size();i+=3) {
        const I a=schedule[i].integer(-1),b=schedule[i+1].integer(-1),kind=schedule[i+2].integer(-1);
        if(a<previous||b<=a||b>end||kind<0||kind>=5)throw std::invalid_argument("OH scheduler intervals must be ordered, disjoint and within scope");
        if(previous<a){axes[5].insert(axes[5].end(),{previous,a});totals[5]+=a-previous;}
        axes[std::size_t(kind)].insert(axes[std::size_t(kind)].end(),{a,b});totals[std::size_t(kind)]+=b-a;previous=b;
    }
    if(previous<end){axes[5].insert(axes[5].end(),{previous,end});totals[5]+=end-previous;}
    // Reuse the production exclusive-load kernel, once for each measured
    // scheduler axis. OH supplies semantic groups and the nearest classified
    // parent; it does not implement a second interval accounting engine.
    std::vector<int> selected{-1};std::vector<int> positions(calls.size(),-1);
    for(std::size_t i=0;i<calls.size();++i)if(calls[i].phase!=unclassified||calls[i].barrier) {
        positions[i]=int(selected.size());selected.push_back(int(i));
    }
    std::vector<std::vector<int>> children(selected.size());
    for(std::size_t i=1;i<selected.size();++i) {
        poll(control);int p=calls[std::size_t(selected[i])].parent;
        while(p>=0&&positions[std::size_t(p)]<0)p=calls[std::size_t(p)].parent;
        children[p>=0?std::size_t(positions[std::size_t(p)]):0].push_back(selected[i]);
    }
    std::vector<I> bounds,offsets{0},child_bounds;std::vector<int> child_ids;
    for(std::size_t i=0;i<selected.size();++i) {
        poll(control);const auto index=selected[i];
        bounds.insert(bounds.end(),{index<0?start:calls[std::size_t(index)].start,index<0?end:calls[std::size_t(index)].end});
        auto& list=children[i];std::sort(list.begin(),list.end(),[&](int a,int b){return calls[std::size_t(a)].start<calls[std::size_t(b)].start;});
        I last=-1;
        for(auto child:list) {
            const auto& c=calls[std::size_t(child)];if(c.start<last)ambiguous=true;last=c.end;
            child_bounds.insert(child_bounds.end(),{c.start,c.end});child_ids.push_back(child);
        }
        offsets.push_back(I(child_ids.size()));
    }
    std::vector<std::array<I,6>> amounts(selected.size());amounts[0]=totals;
    for(std::size_t i=1;i<selected.size();++i) {
        const auto& c=calls[std::size_t(selected[i])];I sum=0;
        for(std::size_t s=0;s<6;++s) {
            const I n=s==5?get(*c.row,"unknown_ns").integer(-1):get(get(*c.row,"states_ns"),states[s]).integer(-1);
            if(n<0||n>c.end-c.start-sum){ambiguous=true;break;}amounts[i][s]=n;sum+=n;
        }
        if(sum!=c.end-c.start)ambiguous=true;
    }
    // Only waiting roots need classified blocking ownership. No stage CPU,
    // node, queue, sender contribution or report-context totals are produced.
    const bool waiting=rs&&std::any_of(calls.begin(),calls.end(),[](const Call& c){
        return c.phase==12||c.phase==14||c.phase==15||c.phase==16;});
    if(!ambiguous&&waiting)for(std::size_t state=2;state<=4;++state) {
        poll(control);std::vector<I> inclusive,child_amounts,exclusive(selected.size()*2);
        for(const auto& a:amounts)inclusive.push_back(a[state]);
        for(auto child:child_ids)child_amounts.push_back(amounts[std::size_t(positions[std::size_t(child)])][state]);
        if(perfsage_exclusive_load(bounds.data(),inclusive.data(),selected.size(),offsets.data(),child_bounds.data(),
            child_amounts.data(),axes[state].data(),axes[state].size()/2,exclusive.data()))
            throw std::runtime_error("OH blocking ownership rejected measured facts");
        for(std::size_t i=1;i<selected.size();++i)
            measured[std::size_t(calls[std::size_t(selected[i])].phase)].blocked+=exclusive[i*2];
    }
    // Root contributions reuse ordinary per-call self-Running accounting.
    Array running;
    for(std::size_t i=0;i<axes[0].size();i+=2)running.emplace_back(Array{axes[0][i],axes[0][i+1]});
    const auto key=[](const Value& row){return std::make_tuple(get(row,"id").json(),
        get(row,"thread_id").integer(-1),get(row,"start_ns").integer(-1),
        get(row,"end_ns").integer(-1),get(row,"name").text());};
    std::map<decltype(key(Value())),int> call_phases;Array functions;
    for(const auto& c:calls) {
        functions.push_back(*c.row);
        if(c.valid&&!c.barrier&&c.phase!=unclassified)call_phases.emplace(key(*c.row),c.phase);
    }
    std::array<OhLoad,std::size(phases)> work;
    auto compute=oh_function_compute(get(get(raw,"resource_context"),"frequency_supply"));
    const auto loads=exclusive_frame_work(functions,running,control,true,&compute);
    for(const auto& row:rows(loads)) {
        const auto at=call_phases.find(key(row));
        if(at==call_phases.end())continue;
        work[std::size_t(at->second)].add(get(row,"name").text(),OhCallWork(row));
    }
    const I minimum=scoped_impact_threshold(finding);
    const bool identity_ok=get(get(finding,"thread_identity"),"status").text()!="multiple_incarnations";
    const auto integrity=get(get(get(finding,"query_coverage"),"trace_integrity"),"status").text();
    const bool source_ok=integrity!="loss_observed";
    const bool complete=yes(get(get(finding,"query_coverage"),"complete"))&&totals[5]==0&&identity_ok&&!ambiguous&&source_ok;
    const auto& constraints=get(finding,"constraints");
    const auto& allowed=get(constraints,"allowed_thread_ids");
    const bool thread_allowed=allowed.null()||std::any_of(rows(allowed).begin(),rows(allowed).end(),
        [&](const Value& id){return id.integer(-2)==tid;});
    for(std::size_t i=0;i<std::size(phases);++i) {
        const auto& total=measured[i];
        if(int(i)==unclassified||!complete)continue;
        const auto source=provenance(int(i));
        const auto emit=[&](const std::string& id,std::string title,I amount,const char* axis) {
            if(amount<minimum||!thread_allowed)return;
            for(const auto& excluded:rows(get(constraints,"exclude_mechanisms")))if(excluded.text()==id)return;
            std::string evidence;
            if(std::string_view(axis)=="running") {
                std::tie(title,evidence)=work[i].describe(title);
            } else {
                std::ostringstream note;
                note.imbue(std::locale::classic());
                note<<"影响时长 "<<std::fixed<<std::setprecision(2)<<double(amount)/1e6
                    <<" ms；按已观测阻塞区间并集计量。";
                evidence=note.str();
            }
            result.push(Object{{"root_cause_id",id},{"root_cause",title},{"source","deterministic_oh_frame_stage"},
                {"supplementary",true},{"status","supported"},{"evidence_kind",std::string_view(axis)=="running"?"function_execution":"stage_wait_measurement"},
                {"measurement_basis",std::string_view(axis)=="running"?"exclusive_running":"observed_blocking_union"},
                {"impact_kind","measured"},{"impact_is_additive",false},
                {"scheduler_state",axis},{"impact_duration_ns",amount},{"impact_duration_ms",double(amount)/1e6},
                {"thread_id",tid},{"start_ns",start},{"end_ns",end},
                {"evidence",evidence},
                {"code_provenance",source},{"source_url",get(source,"url")},{"trace_markers",total.markers},
                {"investigation_detail",Object{{"phase_id",phases[i].id},{"accounting",std::string_view(axis)=="running"
                    ?"function_exclusive_running":"innermost_observed_stage_partition"},
                    {"references",total.refs},{"state",axis},{"delay_owner_claim",false},{"presentation_claim",false}}}});
            if(id=="oh_ui_build_execution"&&!work[i].builds.components.empty())
                result.items().back()["build_items"]=work[i].builds.top();
        };
        emit(phases[i].id,phases[i].title,work[i].running,"running");
        if(has_wait_phase(i))emit(std::string(phases[i].id)+"_wait",std::string(phases[i].title)+"阻塞等待",
            total.blocked,"blocked");
    }
    return result;
}
}
