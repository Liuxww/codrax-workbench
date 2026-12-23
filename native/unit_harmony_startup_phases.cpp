#include "unit_harmony_startup_phases.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <limits>
#include <optional>
#include <string_view>
#include "marker_semantics.h"
#include "trace_source_metadata.h"

namespace perfsage::unit {
namespace {
using facts::Object; using facts::Array; using facts::Function; using facts::Store;
const Value& at(const Value& v,const char* key) {
    static const Value empty;return std::holds_alternative<Object>(v.data)?v.at(key):empty;
}
I num(const Value& v,I fallback=-1){return v.integer(fallback);}
std::string_view str(const Value& v){const auto* p=std::get_if<std::string>(&v.data);return p?*p:std::string_view();}
void check(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("harmony startup process cancelled");}
I activation(const Value& row) {
    const auto& o=at(row,"observation");
    for(const auto* key:{"lifecycle_seed_ns","activation_ns","application_start_ns","start_ns"})
        if(num(at(o,key))>=0)return num(at(o,key));
    return num(at(row,"start_ns"));
}
enum Kind {clear_env,spawn,attach,application,ability,transaction,receive,abc,instantiate,evaluate,build,layout,submit,report,none};
Kind kind(std::string_view name) {
    const std::pair<std::string_view,Kind> patterns[]={
        {"AppSpawnExecuteClearEnvHook",clear_env},{"AppSpawnExecuteSpawningHook",spawn},
        {"MainThread::Attach",attach},{"HandleLaunchApplication",application},
        {"HandleLaunchAbility",ability},{"HandleAbilityTransaction",transaction},
        {"ReceiveVsync name:WM_",receive},{"LoadJSPandaFileSecure",abc},
        {"SourceTextModule::Instantiate",instantiate},{"SourceTextModule::Evaluate",evaluate},
        {"FlushBuild",build},{"FlushLayoutTask",layout},{"MarshRSTransactionData",submit}};
    if(name.find("RSJankStats::ReportEventFirstFrame app pid ")!=name.npos)return report;
    for(const auto& p:patterns)if(name.find(p.first)!=name.npos)return p.second;
    return none;
}
I report_pid(std::string_view name) {
    constexpr std::string_view prefix="RSJankStats::ReportEventFirstFrame app pid ";
    const auto pos=name.find(prefix);if(pos==name.npos)return -1;
    name.remove_prefix(pos+prefix.size());I pid=-1;
    const auto parsed=std::from_chars(name.data(),name.data()+name.size(),pid);
    if(parsed.ec!=std::errc()||pid<=0)return -1;
    if(parsed.ptr!=name.data()+name.size()&&*parsed.ptr!='|'&&*parsed.ptr!=' '&&*parsed.ptr!='\t')return -1;
    return pid;
}
bool target_wm(std::string_view name,I tid) {
    const auto pos=name.find("ReceiveVsync name:WM_");if(pos==name.npos)return false;
    name.remove_prefix(pos+21);I parsed_tid=-1;
    const auto parsed=std::from_chars(name.data(),name.data()+name.size(),parsed_tid);
    return parsed.ec==std::errc()&&parsed_tid==tid&&
        (parsed.ptr==name.data()+name.size()||*parsed.ptr==' '||*parsed.ptr=='|'||*parsed.ptr==',');
}
struct Ref {Kind type=none;I tid=0,pid=0,start=0,end=0,line=0,end_line=0;};
// Bounded source index, reused for every startup in this source. It retains
// scalar references, never expands a function tree or serializes raw traces.
struct Index {
    std::array<Ref,512> refs{};std::size_t count=0;bool complete=true,reports_complete=true,phases_complete=true;
    void add(Ref r){if(count==refs.size()){complete=false;(r.type==report?reports_complete:phases_complete)=false;return;}refs[count++]=r;}
    Index(const Store& store,const Array& cohort,std::string_view source_id,const ControlView& c) {
        const auto wanted=[&](I pid){
            for(const auto& row:cohort)if(str(at(row,"source_id"))==source_id&&num(at(at(row,"observation"),"main_thread_id"))==pid)return true;
            return false;
        };
        std::size_t visited=0;
        const auto scan_reports=[&](){for(const auto& thread:store.function_threads())for(const auto& f:thread.second) {
            if((visited++&1023u)==0)check(c);
            if(visited>2097152){complete=reports_complete=false;return;}
            if(kind(f.name())!=report||!f.closed||f.end()<f.start()||f.asynchronous)continue;
            const I target=report_pid(f.name());if(target<1||!wanted(target))continue;
            add({report,f.tid,target,f.start(),f.end(),f.line,f.end_line});
        }};scan_reports();
        visited=0;
        for(const auto m:store.event_rows("instant_markers")) {
            if((visited++&1023u)==0)check(c);
            if(visited>2097152){complete=reports_complete=false;break;}
            const auto name=m.at("name").text();if(kind(name)!=report)continue;
            const I pid=report_pid(name),stamp=num(m.at("timestamp_ns"));if(pid<1||stamp<0||!wanted(pid))continue;
            add({report,num(m.at("thread_id"),num(m.at("emitter_tid"))),pid,stamp,stamp,num(m.at("source_line")),num(m.at("source_line"))});
        }
        // UI traffic from unrelated processes or outside the selected launch
        // must not consume the startup marker capacity.
        visited=0;
        for(const auto& thread:store.function_threads())if(wanted(thread.first)) {
            I lo=store.last,hi=store.first;
            for(const auto& row:cohort)if(str(at(row,"source_id"))==source_id&&num(at(at(row,"observation"),"main_thread_id"))==thread.first) {
                lo=std::min(lo,num(at(row,"start_ns")));hi=std::max(hi,num(at(row,"end_ns")));
            }
            for(std::size_t i=0;i<count;++i)if(refs[i].type==report&&refs[i].pid==thread.first)hi=std::max(hi,refs[i].start);
            for(const auto& f:thread.second) {
                if((visited++&1023u)==0)check(c);if(visited>262144){complete=phases_complete=false;return;}
                const auto k=kind(f.name());if(k==none||k==report||!f.closed||f.end()<f.start()||f.asynchronous)continue;
                if((f.end()<lo&&k!=clear_env&&k!=spawn&&k!=attach)||f.start()>hi)continue;
                const auto* pid=store.process_id(f.tid);if(!pid||*pid!=f.tid)continue;
                if(k==receive&&!target_wm(f.name(),f.tid))continue;
                add({k,f.tid,*pid,f.start(),f.end(),f.line,f.end_line});
            }
        }
    }
};
// Only explicit birth evidence permits reaching outside the original scope.
// Thread first-observed time is not a process creation witness.
std::optional<I> incarnation_birth(const Store& store,I tid,I a,I b) {
    const auto& table=at(store.metadata,"thread_lifecycles");
    const auto* map=std::get_if<Object>(&table.data);if(!map)return {};
    const auto found=map->find(std::to_string(tid));if(found==map->end())return {};
    const auto* rows=std::get_if<Array>(&found->second.data);if(!rows)return {};
    std::optional<I> birth;
    for(const auto& row:*rows) {
        const auto authority=str(at(row,"start_authority"));
        if(authority!="sched_process_fork"&&authority!="task_newtask")continue;
        const I begin=num(at(row,"start_ns")),end=num(at(row,"end_ns"),store.last);
        const bool open=at(row,"end_ns").null();
        if(begin>=0&&a>=begin&&b>=begin&&(open?a<=end&&b<=end:a<end&&b<end)) {
            if(birth)return {};
            birth=begin;
        }
    }
    return birth;
}
bool same_incarnation(const Store& store,I tid,I a,I b) {
    return incarnation_birth(store,tid,a,b).has_value();
}
Value proof(const Ref& r){return Array{r.tid,r.line,r.end_line,r.start,r.end};}
Value scheduler_measurement(const Store& store,I tid,I a,I b,const ControlView& c) {
    std::array<I,5> amounts{};I cursor=a;bool consistent=true;
    const auto& states=store.state_rows(tid);
    auto first=std::lower_bound(states.begin(),states.end(),a,[](const auto& s,I t){return s.end()<=t;});
    for(auto p=first;p!=states.end()&&p->start()<b;++p) {
        check(c);const I lo=std::max(a,p->start()),hi=std::min(b,p->end());if(hi<=lo)continue;
        if(lo<cursor){consistent=false;break;}cursor=hi;
        if(p->kind>=1&&p->kind<=5)amounts[std::size_t(p->kind-1)]+=hi-lo;
    }
    I known=0;for(const auto value:amounts)known+=value;
    const char* keys[]={"running_ns","runnable_ns","sleep_ns","uninterruptible_ns","io_ns"};
    Object out{{"measurement","scheduler_overlap/1"},{"status",consistent?(known==b-a?"complete":"partial"):"inconsistent"},
        {"unobserved_ns",consistent?Value(b-a-known):Value()},{"causal_claim",false}};
    for(std::size_t i=0;i<amounts.size();++i)out[keys[i]]=consistent?Value(amounts[i]):Value();
    return out;
}
Value execution_flow(const Store& store,I tid,I start,I end,const ControlView& c) {
    struct Call {const Function* f;I index,depth;};
    std::array<Call,96> calls{};std::array<I,194> points{};std::size_t count=0,npoints=0,visited=0;
    bool complete=true;const auto& functions=store.function_rows(tid);
    points[npoints++]=start;points[npoints++]=end;
    for(std::size_t i=0;i<functions.size();++i) {
        if((visited++&1023u)==0)check(c);
        if(visited>262144){complete=false;break;}
        const auto& f=functions[i];if(!f.closed||f.end()<=start||f.start()>=end||f.end()<=f.start()||
            perfsage::non_stack_marker(f.name(),f.asynchronous)||kind(f.name())==report)continue;
        // The existing lifecycle/phase markers are the human-readable flow;
        // arbitrary leaf calls stay in the shared root/workload investigation.
        if(kind(f.name())==none&&f.name().find("JsUIAbility::")==std::string::npos&&
           f.name().find("JsAbilityStage::")==std::string::npos&&f.name().find("PageRouterManager::")==std::string::npos&&
           f.name().find("JsiDeclarativeEngine::")==std::string::npos&&f.name().find("ExecuteFromAbcFile")==std::string::npos)continue;
        if(count==calls.size()){complete=false;break;}
        I depth=0,parent=f.parent;
        while(parent>=0&&std::uint64_t(parent)<functions.size()&&depth<64) {
            const auto& ancestor=functions[std::size_t(parent)];
            if(ancestor.asynchronous||!ancestor.closed||ancestor.start()>f.start()||ancestor.end()<f.end())break;
            ++depth;if(ancestor.parent==parent){complete=false;break;}parent=ancestor.parent;
        }
        if(depth==64)complete=false;
        calls[count++]={&f,I(i),depth};points[npoints++]=std::max(start,f.start());points[npoints++]=std::min(end,f.end());
    }
    std::sort(points.begin(),points.begin()+npoints);npoints=std::size_t(std::unique(points.begin(),points.begin()+npoints)-points.begin());
    struct Segment {I a,b;const Call* call;};std::array<Segment,193> segments{};std::size_t used=0;
    for(std::size_t i=1;i<npoints;++i) {
        check(c);const I a=points[i-1],b=points[i];if(b<=a)continue;const Call* selected=nullptr;
        for(std::size_t j=0;j<count;++j) {
            const auto& call=calls[j];if(call.f->start()>a||call.f->end()<b)continue;
            if(!selected||call.depth>selected->depth||(call.depth==selected->depth&&call.f->start()>selected->f->start()))selected=&call;
        }
        if(used&&segments[used-1].call==selected){segments[used-1].b=b;continue;}
        if(used==segments.size()){complete=false;break;}segments[used++]={a,b,selected};
    }
    Array output;
    for(std::size_t i=0;i<used;++i) {
        const auto& s=segments[i];
        std::string label=s.call?s.call->f->name():"未定位片段";
        if(label.size()>128){std::size_t n=128;while(n&&(static_cast<unsigned char>(label[n])&0xc0)==0x80)--n;label.resize(n);}
        output.emplace_back(Array{s.a,s.b,std::move(label),
            tid,s.call?Value(s.call->index):Value(),s.call?Value(s.call->f->line):Value(),
            s.call?Value(s.call->f->end_line):Value(),s.call?Value("observed_call"):Value("unlocated")});
    }
    return Object{{"schema","startup-execution-flow/1"},{"complete",complete},
        {"columns",Array{"start_ns","end_ns","name","tid","source_call","source_line","end_line","status"}},
        {"segments",std::move(output)},{"covered_until_ns",used?segments[used-1].b:start}};
}
Value resolve(const Store& store,const Index& index,const Value& row,const Array& cohort,const Value& findings,const ControlView& c) {
    const auto& o=at(row,"observation");const I tid=num(at(o,"main_thread_id"));
    const auto* owner=store.process_id(tid);
    if(!owner||*owner!=tid)return Object{{"status","unavailable"},{"reason","main_process_identity_unavailable"},{"complete",index.complete}};
    const I seed=activation(row),original_start=num(at(row,"start_ns")),original_end=num(at(row,"end_ns"));
    // Source.last is an observed timestamp, not an exclusive lifetime end.
    // Only the next actual launch is an exclusive instance boundary.
    I lower=store.first,upper=(std::numeric_limits<I>::max)();std::size_t same=0;
    for(const auto& other:cohort) {
        if(str(at(other,"source_id"))!=str(at(row,"source_id"))||num(at(at(other,"observation"),"main_thread_id"))!=tid)continue;
        const I t=activation(other);if(t==seed)++same;
        else if(t<seed)lower=std::max(lower,num(at(other,"end_ns"),t));else upper=std::min(upper,t);
    }
    if(seed<0||original_start<0||original_end<original_start||same!=1)
        return Object{{"status","unavailable"},{"reason","startup_instance_ambiguous"},{"complete",index.complete}};
    const bool explicit_window=!at(o,"window").null();
    const bool clicked=str(at(at(o,"desktop_association"),"status"))=="matched";
    I app_start=num(at(o,"application_start_ns"),seed);bool early_rejected=false;
    if(app_start<lower)app_start=seed;
    std::array<const Ref*,7> anchors{}; // early / application / ability / transaction / receive / report
    const Ref* reported=nullptr;bool report_conflict=false;
    for(std::size_t i=0;i<index.count;++i) {
        check(c);const auto& r=index.refs[i];if(r.pid!=tid||r.start<lower||r.start>=upper)continue;
        if(r.type==report) {
            if(r.start<seed)continue;
            if(!same_incarnation(store,tid,seed,r.start)&&r.start>original_end)continue;
            if(reported&&reported->start!=r.start)report_conflict=true;
            if(!reported||r.start<reported->start)reported=&r;
            continue;
        }
        if(r.tid!=tid)continue;
        if((r.type==clear_env||r.type==spawn||r.type==attach)&&r.start<=seed) {
            const bool inside=r.start>=original_start;
            if(!inside&&!same_incarnation(store,tid,r.start,seed)){early_rejected=true;continue;}
            if(!anchors[0]||r.start<anchors[0]->start)anchors[0]=&r;
        }
        const int slot=r.type==application?1:r.type==ability?2:r.type==transaction?3:r.type==receive?4:-1;
        if(slot<0)continue;
        // A WM_<tid> prefix must end at a real identity delimiter.
        // Indexed receive identity is checked below against its recorded thread.
        if(r.type==receive&&r.start<seed)continue;
        if(r.type!=receive&&r.start>seed&&r.type!=transaction)continue;
        if(r.end<app_start&&(!same_incarnation(store,tid,r.start,seed)||r.start<lower))continue;
        if(!anchors[std::size_t(slot)]||r.start<anchors[std::size_t(slot)]->start)anchors[std::size_t(slot)]=&r;
    }
    if(anchors[1])app_start=std::min(app_start,anchors[1]->start);
    else if(anchors[2]&&anchors[2]->start<=seed)app_start=std::min(app_start,anchors[2]->start);
    if(anchors[0])app_start=std::min(app_start,anchors[0]->start);
    I start=explicit_window||clicked?original_start:app_start;
    const bool early_before=start>app_start;
    const bool report_ok=reported&&!report_conflict&&index.reports_complete;
    I end=report_ok?reported->start:original_end;
    if(explicit_window)end=original_end;
    if(end<start)return Object{{"status","unavailable"},{"reason","startup_boundary_order_conflict"},{"complete",index.complete}};
    Value first=Object{{"status",report_conflict?"ambiguous":report_ok?"observed":"not_observed"},
        {"reason",report_conflict?"multiple_distinct_first_frame_reports":!index.reports_complete?"source_index_incomplete":report_ok?"target_pid_and_startup_instance":"matching_report_not_observed"},
        {"timestamp_ns",report_ok?Value(reported->start):Value()},
        {"elapsed_from_process_start_ns",report_ok&&reported->start>=start?Value(reported->start-start):Value()},
        {"inside_selected_window",report_ok&&reported->start>=start&&reported->start<=end},
        {"presentation_claim",false}};
    if(report_ok){first["evidence"]=proof(*reported);first["scope_relation"]=reported->start>original_end?"outside_original_scope":"in_original_scope";}
    Array intervals,statuses,events;I cursor=start;
    const auto segment=[&](const char* id,I a,I b,const char* status) {
        if(a<start||b>end||b<a)return;
        if(a>cursor)intervals.emplace_back(Object{{"id","unassigned"},{"start_ns",cursor},{"end_ns",a},{"duration_ns",a-cursor},{"status","boundary_not_observed"},
            {"scheduler",scheduler_measurement(store,tid,cursor,a,c)}});
        if(b>a)intervals.emplace_back(Object{{"id",id},{"start_ns",a},{"end_ns",b},{"duration_ns",b-a},{"status",status},
            {"scheduler",scheduler_measurement(store,tid,a,b,c)}});
        cursor=std::max(cursor,b);
    };
    if(clicked&&app_start>start&&app_start<=end)segment("launch_dispatch",start,app_start,"observed_interval");
    const std::array<I,6> boundaries{{app_start,anchors[1]?anchors[1]->start:-1,anchors[2]?anchors[2]->end:-1,
        anchors[3]?anchors[3]->end:-1,anchors[4]?anchors[4]->end:-1,report_ok?reported->start:-1}};
    const char* names[]={"process_initialization","application_ability_load","business_initialization","page_load_first_draw","before_first_frame_report"};
    for(std::size_t i=0;i<5;++i) {
        const I a=boundaries[i],b=boundaries[i+1];
        const I clipped_a=std::max(a,start),clipped_b=std::min(b,end);
        bool valid=index.phases_complete&&a>=0&&b>=a&&clipped_a>=cursor&&clipped_b>=clipped_a;
        // Inverted earlier anchors must not make later intervals appear valid.
        for(std::size_t j=0;j<i&&valid;++j)if(boundaries[j]>=0&&boundaries[j]>a)valid=false;
        statuses.emplace_back(Object{{"id",names[i]},{"status",valid?"observed":"not_observed"},
            {"reason",valid?"observed_marker_boundaries":a>=0&&b>=0&&b<a?"boundary_order_conflict":"boundary_missing_or_outside_window"}});
        if(valid)segment(names[i],clipped_a,clipped_b,"observed_interval");
    }
    if(cursor<end)segment("unassigned",cursor,end,"boundary_not_observed");
    const char* event_names[]={"abc_load","module_instantiate","ets_evaluate","component_build","layout","render_submission"};
    std::size_t emitted=0;bool events_complete=index.complete;
    for(std::size_t i=0;i<index.count;++i) {
        const auto& r=index.refs[i];if(r.tid!=tid||r.type<abc||r.type>submit||r.end<=start||r.start>=end)continue;
        if(emitted==16){events_complete=false;break;}++emitted;
        events.emplace_back(Object{{"id",event_names[r.type-abc]},{"start_ns",std::max(start,r.start)},
            {"end_ns",std::min(end,r.end)},{"duration_ns",std::min(end,r.end)-std::max(start,r.start)},
            {"evidence",proof(r)},{"additive_to_total",false}});
    }
    Array boundary_refs;
    for(std::size_t i=0;i<5;++i)if(anchors[i])boundary_refs.emplace_back(Object{{"role",I(i)},{"evidence",proof(*anchors[i])}});
    auto flow=execution_flow(store,tid,start,end,c);
    Array root_intervals;
    if(const auto* recorded=std::get_if<Array>(&findings.data))for(const auto& finding:*recorded) {
        check(c);if(root_intervals.size()==4)break;
        if(str(at(finding,"source_id"))!=str(at(row,"source_id"))||num(at(finding,"start_ns"))!=original_start||
           num(at(finding,"end_ns"))!=original_end)continue;
        const auto& primary=at(finding,"primary_conclusion");
        if(str(at(primary,"status"))!="supported"||str(at(primary,"mechanism"))!="function_load")continue;
        const I root_tid=num(at(finding,"thread_id"));const auto& root_calls=store.function_rows(root_tid);
        Array ranges;const auto& work=at(at(primary,"function_detail"),"workload_details");
        if(const auto* entries=std::get_if<Array>(&work.data))for(const auto& entry:*entries) {
            if(str(at(entry,"name"))!=str(at(primary,"function")))continue;
            if(const auto* ids=std::get_if<Array>(&at(entry,"source_call_ids").data))for(const auto& id:*ids) {
                const I i=num(id);if(i<0||std::uint64_t(i)>=root_calls.size()||ranges.size()==16)continue;
                const auto& call=root_calls[std::size_t(i)];
                if(!call.closed||call.asynchronous||call.name()!=str(at(primary,"function")))continue;
                const I a=std::max({start,original_start,call.start()}),b=std::min({end,original_end,call.end()});
                if(b>a)ranges.emplace_back(Array{a,b});
            }
        }
        if(ranges.empty())continue;
        root_intervals.emplace_back(Object{{"id",str(at(primary,"id")).empty()?at(finding,"observation_id"):at(primary,"id")},{"thread_id",root_tid},{"intervals",std::move(ranges)},
            {"measurement_scope","whole_startup_root"},{"impact_duration_ns",at(primary,"impact_duration_ns")}});
    }
    return Object{{"schema","harmony-startup-process/1"},{"status",index.complete?"observed":"partial"},
        {"complete",index.complete&&events_complete},{"rule_version","harmony-startup-phases/1"},
        {"start_ns",start},{"end_ns",end},{"time_origin",explicit_window?"explicit_window":clicked?"matched_click":"application_work"},
        {"end_basis",explicit_window?"explicit_window_clipped":report_ok?"first_frame_report":"existing_observation_end"},
        {"application_start_ns",app_start},{"early_initialization",Object{{"status",anchors[0]?"observed":"not_observed"},
            {"reason",anchors[0]?"owned_early_work":early_rejected?"process_incarnation_not_proven":"early_marker_not_observed"},
            {"before_selected_start",early_before}}},
        {"first_frame_report",std::move(first)},{"boundary_refs",std::move(boundary_refs)},
        {"phases",std::move(intervals)},{"phase_status",std::move(statuses)},
        {"work_events",std::move(events)},{"work_events_complete",events_complete},
        {"execution_flow",std::move(flow)},
        {"root_intervals",std::move(root_intervals)},
        {"duration_ns",end-start},{"causal_claim",false},{"changes_legacy_measurements",false}};
}
}
Value harmony_operation_startup_state(const facts::Store& store,I tid,I start,I end,const ControlView& control,
    bool frame_prefix) {
    using facts::Object;
    const facts::Function* launch=nullptr;
    const facts::Function* activation=nullptr;
    const Function *started=nullptr,*created=nullptr,*spawned=nullptr,*attached=nullptr;
    const auto& rows=store.function_rows(tid);
    const auto frame_birth=frame_prefix?incarnation_birth(store,tid,end,end):std::optional<I>{};
    const I lookup_start=frame_prefix?frame_birth.value_or(store.first):start;
    auto cursor=std::lower_bound(rows.begin(),rows.end(),lookup_start,[](const auto& row,I point){return row.start()<point;});
    for(;cursor!=rows.end()&&cursor->start()<end;++cursor) {
        check(control);
        if(!cursor->closed||cursor->asynchronous||cursor->end()>end)continue;
        const bool on_start=cursor->name().find("JsUIAbility::OnStart")!=std::string::npos;
        const bool on_foreground=cursor->name().find("JsUIAbility::OnForeground")!=std::string::npos;
        const auto marker=kind(cursor->name());
        if(marker==spawn&&!launch)spawned=&*cursor;
        if(marker==attach&&!launch)attached=&*cursor;
        if(marker==application&&!launch)launch=&*cursor;
        if((on_start||on_foreground)&&(!frame_prefix||on_start||cursor->start()>=start||launch)&&!activation)
            activation=&*cursor;
        if(on_start&&!started)started=&*cursor;
        if(!created&&cursor->name().find("JsUIAbility::OnSceneCreated")!=std::string::npos)created=&*cursor;
    }
    Value result=Object{{"state","unknown"},{"reason","harmony_startup_lifecycle_unobserved"},
        {"basis","harmony_application_lifecycle_and_process_birth"}};
    if(!activation)return result;
    result["activation_marker"]=activation->name();
    result["activation_ns"]=activation->start();
    result["activation_source_line"]=activation->line;
    const auto birth=frame_prefix?frame_birth:
        incarnation_birth(store,tid,launch?launch->start():activation->start(),activation->start());
    if(birth)result["process_start_ns"]=*birth;
    const auto contains=[](const Function* parent,const Function* child) {
        return parent&&child&&parent->start()<=child->start()&&child->end()<=parent->end();
    };
    if(!frame_prefix&&started==activation&&contains(started,created)) {
        result["state"]="prelaunch";result["reason"]="harmony_scene_created_in_on_start";
        result["scene_created_ns"]=created->start();
    } else if(!birth) {
        // Some SYS captures omit kernel birth events. Only use the complete
        // main-thread chain inside this operation, never as a synthetic birth.
        if(!frame_prefix&&spawned&&attached&&launch&&spawned->end()<=attached->start()&&
           attached->start()<=launch->start()&&launch->start()<=activation->start()) {
            result["state"]="cold";result["reason"]="harmony_spawn_attach_application_launch";
            result["spawn_ns"]=spawned->start();result["attach_ns"]=attached->start();
            result["application_launch_ns"]=launch->start();
            result["application_launch_source_line"]=launch->line;
        } else result["reason"]="harmony_process_incarnation_unverified";
    } else if(launch&&launch->start()<=activation->start()&&*birth>=lookup_start) {
        result["state"]="cold";result["reason"]="harmony_new_process_with_application_launch";
        result["application_launch_ns"]=launch->start();
        result["application_launch_source_line"]=launch->line;
    } else if(!launch&&*birth<start&&store.first<=start&&store.last>=end&&
              facts::trace_integrity_complete(store)&&store.open_markers==0) {
        if(frame_prefix) {
            if(!started){result["state"]="hot";result["reason"]="harmony_existing_process_foreground";}
            return result;
        }
        // Only the first activation belongs to the launch under review. A later
        // page creation in a long operation must not change its classification.
        if(started==activation) {
            result["state"]="warm";result["reason"]="harmony_existing_process_new_ability";
            return result;
        }
        result["state"]="warm_or_hot";result["reason"]="harmony_ability_history_unverified";
        // A prelaunched instance can also enter the background. Inspect the
        // original scene creation in this process before attributing a return.
        const Function *scene=nullptr,*background=nullptr,*previous_foreground=nullptr;
        auto previous=std::lower_bound(rows.begin(),rows.end(),start,[](const auto& row,I t){return row.start()<t;});
        while(previous!=rows.begin()) {
            const auto& call=*--previous;
            if(call.start()<*birth)break;
            check(control);
            if(!call.closed||call.asynchronous||call.end()>start)continue;
            const auto& name=call.name();
            if(name.find("JsUIAbility::OnStop")!=name.npos||name.find("JsUIAbility::OnSceneDestroyed")!=name.npos)break;
            if(!background&&name.find("JsUIAbility::OnBackground")!=name.npos)background=&call;
            if(!scene&&name.find("JsUIAbility::OnSceneCreated")!=name.npos)scene=&call;
            if(name.find("JsUIAbility::OnForeground")!=name.npos) {
                if(!background)break;
                if(!previous_foreground)previous_foreground=&call;
                if(contains(&call,scene)) {
                    result["state"]="hot";result["reason"]="harmony_created_scene_returned_from_background";
                    result["background_ns"]=background->start();
                    result["scene_created_ns"]=scene->start();
                    break;
                }
            }
            if(name.find("JsUIAbility::OnStart")!=name.npos) {
                if(contains(&call,scene)&&!previous_foreground) {
                    result["state"]="prelaunch";result["reason"]="harmony_precreated_scene_activated";
                    result["scene_created_ns"]=scene->start();
                }
                break;
            }
        }
    } else {
        result["reason"]="harmony_startup_coverage_or_lifecycle_unverified";
    }
    return result;
}

StartupEvidenceOutput append_harmony_startup_process(const SourceSet& sources,Value& calculations,
    const EvidenceMemoryReservation& completed,const ControlView& control) {
    check(control);StartupEvidenceOutput out;
    auto* cohort=std::get_if<Array>(&calculations["startups"].data);if(!cohort)return out;
    constexpr std::size_t cap=8*1024*1024,string_cap=256*1024;
    // Shared existing optional envelope; includes source index, temporary tree,
    // result, receipt and reduction copies. No extra user grant or query budget.
    const auto admit=[&](std::size_t bytes,std::size_t strings) {
        if(completed.derived_bytes>cap||completed.string_bytes>string_cap||
           out.reservation.derived_bytes>cap-completed.derived_bytes||
           bytes>cap-completed.derived_bytes-out.reservation.derived_bytes||
           out.reservation.string_bytes>string_cap-completed.string_bytes||
           strings>string_cap-completed.string_bytes-out.reservation.string_bytes)return false;
        out.reservation.derived_bytes+=bytes;out.reservation.string_bytes+=strings;return true;
    };
    I eligible=0,retained=0;bool limited=false,complete=true;
    for(const auto& row:*cohort)if(str(at(row,"startup_platform"))=="harmony"||str(at(row,"startup_platform"))=="openharmony")++eligible;
    if(!eligible)return out;
    if(!admit(4096,512))return out;
    for(std::size_t source_index=0;source_index<sources.entries.size();++source_index) {
        const auto source_id=str(at(sources.entries[source_index].descriptor,"source_id"));
        bool needed=false;for(const auto& row:*cohort) {
            const auto platform=str(at(row,"startup_platform"));
            if(str(at(row,"source_id"))==source_id&&(platform=="harmony"||platform=="openharmony"))needed=true;
        }
        if(!needed)continue;
        if(!admit(sizeof(Index)+1024,0)){limited=true;break;}
        const auto source=sources.acquire(source_index);if(!source.store){complete=false;continue;}
        const Index index(*source.store,*cohort,source_id,control);
        complete=complete&&index.complete;
        for(auto& row:*cohort) {
            check(control);const auto platform=str(at(row,"startup_platform"));
            if(str(at(row,"source_id"))!=source_id||(platform!="harmony"&&platform!="openharmony"))continue;
            if(!admit(640*1024,32*1024)){limited=true;break;}
            if(!std::holds_alternative<Object>(at(row,"startup_evidence").data))
                row["startup_evidence"]=Object{{"schema","startup-evidence/1"},{"causal_claim",false},
                    {"normal_classification",false},{"device_build_verified",false},{"complete",false},
                    {"legacy_metadata_status","not_retained"}};
            row["startup_evidence"]["harmony_process"]=resolve(*source.store,index,row,*cohort,at(calculations,"findings"),control);
            const auto* child_complete=std::get_if<bool>(&at(row["startup_evidence"]["harmony_process"],"complete").data);
            complete=complete&&child_complete&&*child_complete;
            if(!child_complete||!*child_complete)
                row["startup_evidence"]["complete"]=false;
            ++retained;
        }
        if(limited)break;
    }
    out.summary=Object{{"schema","harmony-startup-process-summary/1"},{"eligible",eligible},{"retained",retained},
        {"omitted",eligible-retained},{"complete",complete&&retained==eligible},{"budget_limited",limited},
        {"derived_reserved_bytes",I(out.reservation.derived_bytes)},{"string_reserved_bytes",I(out.reservation.string_bytes)},
        {"additional_queries",0},{"new_roots",0}};
    return out;
}
}
