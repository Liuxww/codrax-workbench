#include "unit_oh_frame_diagnosis.h"
#include "unit_conclusion_impact.h"
#include "unit_frame_explanations.h"
#include "hitrace_name.h"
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
    {"oh_ui_update_execution","UI状态更新CPU执行","PipelineContext::FlushDirtyNodeUpdate","ui-context"},
    {"oh_ui_build_execution","UI组件构建CPU执行","CustomNode::Build","ui-node"},
    {"oh_ui_layout_execution","UI布局任务CPU执行","UITaskScheduler::FlushLayoutTask","ui-scheduler"},
    {"oh_ui_render_task_execution","UI渲染更新任务CPU执行","UITaskScheduler::FlushRenderTask","ui-scheduler"},
    {"oh_ui_animation_execution","UI动画CPU执行","PipelineContext::FlushAnimation","ui-context"},
    {"oh_ui_input_execution","UI输入处理CPU执行","PipelineContext::FlushTouchEvents","ui-context"},
    {"oh_ui_transaction_execution","UI事务提交CPU执行","PipelineContext::FlushMessages","ui-context"},
    {"oh_rs_command_execution","RS渲染指令执行","RSMainThread::ProcessCommandForUniRender","rs-main"},
    {"oh_rs_transaction_handling","RS事务处理CPU执行","RSMainThread::ProcessCommandForUniRender","rs-main"},
    {"oh_rs_animation_execution","RS动画CPU执行","RSMainThread::Animate","rs-main"},
    {"oh_rs_occlusion_execution","RS遮挡计算CPU执行","RSMainThread::CalcOcclusion","rs-main"},
    {"oh_rs_prepare_execution","RS场景准备CPU执行","RSUniRenderVisitor::QuickPrepareSurfaceRenderNode","rs-visitor"},
    {"oh_rs_sync_execution","RS参数同步CPU执行","RSDrawFrame::Sync","rs-draw"},
    {"oh_rs_draw_execution","RS绘制调用CPU执行","RSDrawFrame::Render","rs-draw"},
    {"oh_rs_cache_execution","RS缓存工作CPU执行","RSSurfaceRenderNodeDrawable::OnDraw","rs-surface"},
    {"oh_rs_handoff_execution","RS线程交接CPU执行","RSDrawFrame::PostAndWait","rs-draw"},
    {"oh_rs_output_execution","RS输出调用CPU执行","RSDrawFrame::RenderFrame","rs-draw"},
    {"oh_rs_direct_execution","RS直接合成CPU执行","RSMainThread::DoDirectComposition","rs-main"},
    {"oh_rs_skip_execution","RS节点跳过检查CPU执行","RSSurfaceRenderNodeDrawable::OnDraw","rs-surface"},
    {"unclassified","未分类工作","",""}};
constexpr int unclassified=int(std::size(phases))-1;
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
I payload(std::string_view name,std::string_view prefix) {
    const auto at=name.find(prefix);if(at==name.npos||name.find(prefix,at+prefix.size())!=name.npos)return -1;
    const auto begin=at+prefix.size(),end=name.find(']',begin);
    return end==name.npos?-1:decimal(name.substr(begin,end-begin));
}
struct Call {const Value* row;std::string_view name;I start,end;int parent=-1,depth=0,phase=unclassified;I owner=-1;bool valid=true,barrier=false;};
struct Totals {std::array<I,6> state{};I calls=0;Array refs,markers;};
Value state_value(const std::array<I,6>& counts) {Object o;for(std::size_t i=0;i<counts.size();++i)o[states[i]]=counts[i];return o;}
}

OhFrameDiagnosis diagnose_oh_frame(const Value& finding,const ControlView& control) {
    poll(control);OhFrameDiagnosis result;const auto& scope=get(finding,"scope");
    const bool rs=get(scope,"frame_domain").text()=="rs";
    const auto platform=get(scope,"platform").text();
    if(!rs&&platform!="harmony"&&platform!="openharmony")return result;
    const I start=get(finding,"start_ns").integer(-1),end=get(finding,"end_ns").integer(-1);
    if(start<0||end<=start)return result;
    const auto& raw=get(finding,"native_frame_work_facts");const auto& input=rows(get(raw,"functions"));
    const auto& schedule=rows(get(raw,"target_state_intervals_ns"));
    if(schedule.size()%3)throw std::invalid_argument("OH frame scheduler columns must have width three");
    if(get(raw,"target_state_intervals_ns").null()) {
        result.detail=Object{{"schema","oh-frame-diagnosis/1"},{"status","facts_not_recorded"},
            {"missing_evidence",Array{"bounded_scheduler_intervals_not_recorded"}}};
        if(!get(finding,"native_oh_dependency_facts").null())result.detail["dependency_chains"]=get(finding,"native_oh_dependency_facts");
        return result;
    }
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
    Array work,queues;I omitted=0,invalid_transactions=0;
    std::map<std::tuple<I,I,std::string>,Value> nodes;I omitted_nodes=0;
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
            else {++invalid_transactions;c.phase=unclassified;c.barrier=true;}
        }
        // A generic Sync is meaningful only inside a real RenderFrame scope.
        if(c.phase==12) {
            int p=c.parent;while(p>=0&&calls[std::size_t(p)].name!="RenderFrame")p=calls[std::size_t(p)].parent;
            if(p<0)c.phase=unclassified;
        }
        if(c.phase==unclassified&&!c.barrier)continue;
        if(!rs) {
            const I node=payload(c.name,c.name.substr(0,10)=="FrameNode["?"[id:":"[self:");
            const char* kind=named(c.name,"CreateTaskMeasure")?"measure_task_root":named(c.name,"CreateTaskLayout")?"layout_task_root":
                named(c.name,"Measure")?"measure":named(c.name,"Layout")?"layout":
                c.phase==1?"build":c.phase==3&&c.name.substr(0,10)=="FrameNode["?"render":nullptr;
            if(node>=0&&kind) {
                I instance=-1;int p=int(i);
                while(p>=0) {
                    const auto& ancestor=calls[std::size_t(p)];
                    if(named(ancestor.name,"UIVsyncTask")){instance=payload(ancestor.name,"[instanceID:");break;}
                    p=ancestor.parent;
                }
                // Missing container identity cannot merge equal node numbers
                // from different embedded containers into repeated work.
                const auto key=std::make_tuple(instance>=0?instance:-I(i)-2,node,std::string(kind));
                auto at=nodes.find(key);
                if(at==nodes.end()&&nodes.size()<64)at=nodes.emplace(key,Object{{"node_id",node},
                    {"container_instance_id",instance>=0?Value(instance):Value()},{"kind",kind},{"visits",I(0)},
                    {"identity_scope",instance>=0?"container_in_observation":"unresolved_container"},
                    {"redundant_work_claim",false}}).first;
                if(at!=nodes.end())at->second["visits"]=get(at->second,"visits").integer()+1;else ++omitted_nodes;
            }
            if(named(c.name,"FlushRenderTask")&&queues.size()<64) {
                constexpr std::string_view prefix="FlushRenderTask ";
                const auto count=c.name.substr(0,prefix.size())==prefix?c.name.substr(prefix.size()):std::string_view();
                if(!count.empty()&&std::all_of(count.begin(),count.end(),[](char digit){return digit>='0'&&digit<='9';}))
                    queues.emplace_back(Object{{"call_id",get(*c.row,"id")},{"queued_roots",std::string(count)},
                        {"count_unit","one_page_render_queue_batch"},{"executed_node_count_claim",false}});
            }
        }
        auto& total=measured[std::size_t(c.phase)];++total.calls;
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
        if(work.size()<64)work.emplace_back(Object{{"call_id",get(*c.row,"id")},{"parent_id",get(*c.row,"parent_id")},
            {"phase",phases[c.phase].id},{"start_ns",c.start},{"end_ns",c.end},
            {"sender_pid",c.owner>0?Value(c.owner):Value()},{"source_lines",get(*c.row,"source_lines")}});
        else ++omitted;
    }
    I previous=start;std::array<std::vector<I>,6> axes;std::array<I,6> totals{};
    for(std::size_t i=0;i<schedule.size();i+=3) {
        const I a=schedule[i].integer(-1),b=schedule[i+1].integer(-1),kind=schedule[i+2].integer(-1);
        if(a<previous||b<=a||b>end||kind<0||kind>=5)throw std::invalid_argument("OH scheduler intervals must be ordered, disjoint and within scope");
        if(previous<a){axes[5].insert(axes[5].end(),{previous,a});totals[5]+=a-previous;}
        axes[std::size_t(kind)].insert(axes[std::size_t(kind)].end(),{a,b});totals[std::size_t(kind)]+=b-a;previous=b;
    }
    if(previous<end){axes[5].insert(axes[5].end(),{previous,end});totals[5]+=end-previous;}
    std::map<I,std::array<I,6>> assigned;std::array<I,6> shared{},unattributed{};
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
    if(ambiguous) {measured[unclassified].state=totals;unattributed=totals;}
    else for(std::size_t s=0;s<6;++s) {
        poll(control);std::vector<I> inclusive,child_amounts,exclusive(selected.size()*2);
        for(const auto& a:amounts)inclusive.push_back(a[s]);
        for(auto child:child_ids)child_amounts.push_back(amounts[std::size_t(positions[std::size_t(child)])][s]);
        if(perfsage_exclusive_load(bounds.data(),inclusive.data(),selected.size(),offsets.data(),child_bounds.data(),
            child_amounts.data(),axes[s].data(),axes[s].size()/2,exclusive.data()))
            throw std::runtime_error("OH stage partition failed in shared exclusive-load kernel");
        I sum=0;
        for(std::size_t i=0;i<selected.size();++i) {
            const auto index=selected[i];const int phase=index<0?unclassified:calls[std::size_t(index)].phase;
            const I n=exclusive[i*2],owner=index<0?-1:calls[std::size_t(index)].owner;sum+=n;
            measured[std::size_t(phase)].state[s]+=n;
            if(owner>0)assigned[owner][s]+=n;
            else if(rs&&phase!=unclassified)shared[s]+=n;else unattributed[s]+=n;
        }
        if(sum!=totals[s])throw std::runtime_error("OH stage partition did not conserve measured scheduler duration");
    }
    // Stage partitions remain context. Root contributions use the same per-call
    // self-Running kernel as ordinary function and supplementary mechanisms.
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
    std::array<I,std::size(phases)> self_running{};
    const auto loads=exclusive_frame_work(functions,running,control,true);
    for(const auto& row:rows(loads)) {
        const auto at=call_phases.find(key(row));
        if(at!=call_phases.end())self_running[std::size_t(at->second)]+=get(row,"running_ns").integer();
    }
    Array stages,contributions;const I minimum=scoped_impact_threshold(finding);
    const bool identity_ok=get(get(finding,"thread_identity"),"status").text()!="multiple_incarnations";
    const auto integrity=get(get(get(finding,"query_coverage"),"trace_integrity"),"status").text();
    const bool source_ok=integrity!="loss_observed";
    const bool complete=yes(get(get(finding,"query_coverage"),"complete"))&&totals[5]==0&&identity_ok&&!ambiguous&&source_ok;
    const auto& constraints=get(finding,"constraints");
    const auto& allowed=get(constraints,"allowed_thread_ids");
    const bool thread_allowed=allowed.null()||std::any_of(rows(allowed).begin(),rows(allowed).end(),
        [&](const Value& id){return id.integer(-2)==tid;});
    for(std::size_t i=0;i<std::size(phases);++i) {
        auto& total=measured[i];I wall=0;for(auto n:total.state)wall+=n;
        if(!wall&&!total.calls)continue;
        const auto source=provenance(int(i));
        stages.emplace_back(Object{{"id",phases[i].id},{"title",phases[i].title},{"marker_calls",total.calls},
            {"exclusive_states_ns",state_value(total.state)},{"exclusive_elapsed_ns",wall},
            {"references",total.refs},{"source",source},{"gpu_execution_claim",false},{"presentation_claim",false},
            {"context_only",true},{"function_exclusive_running_ns",self_running[i]}});
        if(int(i)==unclassified||!complete)continue;
        const auto emit=[&](const std::string& id,const std::string& title,I amount,const char* axis) {
            if(amount<minimum||!thread_allowed)return;
            for(const auto& excluded:rows(get(constraints,"exclude_mechanisms")))if(excluded.text()==id)return;
            result.explanations.push(Object{{"root_cause_id",id},{"root_cause",title},{"source","deterministic_oh_frame_stage"},
                {"supplementary",true},{"status","supported"},{"evidence_kind",std::string_view(axis)=="running"?"function_execution":"stage_wait_measurement"},
                {"measurement_basis",std::string_view(axis)=="running"?"exclusive_running":"observed_blocking_union"},
                {"impact_kind","measured"},{"impact_is_additive",false},
                {"measurement_context",Object{{"stage_running_ns",total.state[0]},
                    {"stage_elapsed_ns",wall},{"context_only",true}}},
                {"scheduler_state",axis},{"impact_duration_ns",amount},{"impact_duration_ms",double(amount)/1e6},
                {"thread_id",tid},{"start_ns",start},{"end_ns",end},
                {"evidence",title+(std::string_view(axis)=="running"
                    ?"；按已观测函数排他 Running 计量；阶段总量仅作上下文。"
                    :"；按已观测阻塞区间并集计量。")},
                {"code_provenance",source},{"source_url",get(source,"url")},{"trace_markers",total.markers},
                {"investigation_detail",Object{{"phase_id",phases[i].id},{"accounting",std::string_view(axis)=="running"
                    ?"function_exclusive_running":"innermost_observed_stage_partition"},
                    {"references",total.refs},{"state",axis},{"delay_owner_claim",false},{"presentation_claim",false}}}});
        };
        emit(phases[i].id,phases[i].title,self_running[i],"running");
        if(i==12||i==14||i==15||i==16)emit(std::string(phases[i].id)+"_wait",std::string(phases[i].title).substr(0,std::string(phases[i].title).find("CPU"))+"阻塞等待",
            total.state[2]+total.state[3]+total.state[4],"blocked");
    }
    for(const auto& entry:assigned)contributions.emplace_back(Object{{"process_id",entry.first},
        {"application_name",get(*applications.at(entry.first),"application_name")},
        {"states_ns",state_value(entry.second)},{"basis","observed_transaction_handling_scope"},
        {"command_execution_claim",false},{"delay_owner_claim",false}});
    Array missing{"vendor_build_source_mapping_unverified","stage_absence_does_not_prove_no_work",
        "gpu_jobs_and_visible_presentation_not_measured"};
    if(rs)missing.emplace_back("node_content_generation_and_cross_thread_task_edges_not_proven");
    if(!complete)missing.emplace_back("scheduler_source_or_identity_coverage_incomplete");
    if(ambiguous)missing.emplace_back("call_ancestry_or_overlap_ambiguous");
    if(invalid_transactions)missing.emplace_back("transaction_handling_sender_or_index_unresolved");
    Array node_rows;for(auto& node:nodes)node_rows.push_back(std::move(node.second));
    result.detail=Object{{"schema","oh-frame-diagnosis/1"},{"domain",rs?"rs":"ui"},
        {"status",complete?"measured":"partial"},{"source_id",get(finding,"source_id")},
        {"observation_id",get(finding,"observation_id")},{"thread_id",tid},{"start_ns",start},{"end_ns",end},
        {"accounting","innermost_observed_stage_partition"},{"states_ns",state_value(totals)},
        {"stages",std::move(stages)},{"work_instances",std::move(work)},{"omitted_work_instances",omitted},
        {"node_observations",std::move(node_rows)},{"omitted_node_observations",omitted_nodes},
        {"queue_observations",std::move(queues)},
        {"application_contributions",std::move(contributions)},{"shared_states_ns",state_value(shared)},
        {"unattributed_states_ns",state_value(unattributed)},{"missing_evidence",std::move(missing)},
        {"primary_unchanged",true},{"delay_owner_claim",false},{"presentation_claim",false}};
    if(!get(finding,"native_oh_dependency_facts").null())
        result.detail["dependency_chains"]=get(finding,"native_oh_dependency_facts");
    return result;
}
}
