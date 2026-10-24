#include "unit_oh_rs_frames.h"
#include "unit_scope_identity.h"
#include "transaction_identity.h"
#include "marker_semantics.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <optional>
#include <regex>
#include <set>
#include <stdexcept>
#include <tuple>

namespace perfsage::unit {
namespace {
using facts::Array;using facts::Object;using facts::Function;using facts::Store;
const Value& field(const Value& value,const std::string& key) {
    static const Value absent;
    return std::holds_alternative<Object>(value.data)?value.at(key):absent;
}
void check(const ControlView& c) {
    if(c.cancelled&&*c.cancelled)throw std::runtime_error("OH RS frame analysis cancelled");
}
bool named(std::string_view name,std::string_view prefix) {
    return name.substr(0,prefix.size())==prefix&&(name.size()==prefix.size()||
        name[prefix.size()]==' '||name[prefix.size()]==':');
}
I vsync(std::string_view name) {
    static const std::regex pattern(R"(\bvsyncId:\s*([0-9]+)\b)",std::regex::icase);
    std::match_results<std::string_view::const_iterator> match;
    if(!std::regex_search(name.begin(),name.end(),match,pattern))return -1;
    I result=-1;const auto value=match[1].str();
    const auto parsed=std::from_chars(value.data(),value.data()+value.size(),result);
    return parsed.ec==std::errc{}&&parsed.ptr==value.data()+value.size()?result:-1;
}
bool complete(const Function& row) {
    return row.closed&&row.end>row.start&&!row.asynchronous&&
        !perfsage::non_stack_marker(row.name,row.asynchronous);
}
bool descendant(const std::vector<Function>& rows,const Function& child,I ancestor) {
    I parent=child.parent;
    for(std::size_t depth=0;parent>=0&&std::size_t(parent)<rows.size()&&depth<rows.size();++depth) {
        if(parent==ancestor)return true;
        const auto next=rows[std::size_t(parent)].parent;if(next==parent)break;parent=next;
    }
    return false;
}
struct Stage {I tid,pid,call,cycle;const Function* row;std::string role;};
Value proof(const Stage& stage) {
    return Object{{"thread_id",stage.tid},{"process_id",stage.pid},{"source_call",stage.call},
        {"source_line",stage.row->line},{"start_ns",stage.row->start},{"end_ns",stage.row->end},
        {"role",stage.role},{"stage_name",stage.row->name}};
}
I cycle_identity(const Store& store,I tid,const Function& row) {
    const auto& calls=store.function_rows(tid);const Function* current=&row;
    // Only real synchronous ancestors supply a cycle. No nearest-time lookup.
    for(std::size_t depth=0;depth<=calls.size();++depth) {
        const auto name=perfsage::hitrace_name(current->name);
        if(current==&row||named(name,"ReceiveVsync")) {
            const auto id=vsync(name);if(id>=0)return id;
        }
        if(current->parent<0||std::size_t(current->parent)>=calls.size())break;
        const auto& parent=calls[std::size_t(current->parent)];
        if(!complete(parent)||parent.start>row.start||parent.end<row.end||&parent==current)break;
        current=&parent;
    }
    return -1;
}
std::string process_name(const Store& store,I pid) {
    const auto name=field(field(store.metadata,"process_names"),std::to_string(pid)).text();
    if(!name.empty()&&name!="<...>")return name;
    const auto* thread=store.thread_name(pid);
    return thread&&*thread!="<...>"?*thread:std::string();
}
Value applications(const Store& store,const std::vector<Stage>& stages,const ControlView& control) {
    std::map<I,Array> owners;I unresolved=0;
    for(const auto& stage:stages)if(stage.role=="rs_main") {
        const auto& rows=store.function_rows(stage.tid);
        auto row=std::lower_bound(rows.begin(),rows.end(),stage.row->start,
            [](const Function& fn,I time){return fn.start<time;});
        std::set<perfsage::TransactionIdentity> seen;
        for(;row!=rows.end()&&row->start<stage.row->end;++row) {
            check(control);if(!complete(*row)||row->end>stage.row->end||!descendant(rows,*row,stage.call))continue;
            perfsage::RsTransactionSelection selected;
            if(!perfsage::rs_transaction_selection(row->name,selected))continue;
            for(const auto& identity:selected.selected)if(seen.insert(identity).second) {
                if(identity.first==stage.pid){++unresolved;continue;}
                const auto* actual=store.process_id(identity.first);
                if(!actual||*actual!=identity.first){++unresolved;continue;}
                if(const auto* family=store.metadata_family("thread_lifecycles")) {
                    const auto& lifetimes=field(*family,std::to_string(identity.first));
                    if(const auto* lives=std::get_if<Array>(&lifetimes.data);lives&&lives->size()>1) {
                        // Selection can consume old work. Without the sender
                        // generation, a currently alive PID cannot bind it.
                        ++unresolved;continue;
                    }
                }
                owners[identity.first].emplace_back(Object{{"kind","rs_ordered_transaction_selection"},
                    {"transaction_index",std::to_string(identity.second)},
                    {"source_line",row->line},{"thread_id",stage.tid},
                    {"execution_claim",false},{"presentation_claim",false}});
            }
        }
    }
    Array output;
    for(auto& owner:owners) {
        const auto name=process_name(store,owner.first);
        output.emplace_back(Object{{"process_id",owner.first},
            {"application_name",name.empty()?Value():Value(name)},
            {"identity_status",name.empty()?"process_only":"recorded_process"},
            {"evidence",std::move(owner.second)}});
    }
    return Object{{"status",output.empty()?"unknown":output.size()==1?"single_application":"multiple_applications"},
        {"applications",std::move(output)},{"unresolved_transaction_sources",unresolved},
        {"coverage","partial"},{"delay_owner_claim",false},{"presentation_claim",false},
        {"boundary","Selected transaction sources identify participants, not exclusive RS work or visible content. Missing node/content mappings remain unknown."}};
}
bool enabled_source(const Value& source,const Value& config) {
    auto platform=field(field(config,"frame_platform_by_side"),source.at("side").text()).text();
    if(platform.empty())platform=config.at("frame_platform").text();
    if(platform.empty())platform=source.at("frame_platform").text();
    if(platform.empty())platform=source.at("platform").text();
    return platform.empty()||platform=="all"||platform=="harmony"||platform=="openharmony"||platform=="ohos";
}
Object counts() {
    return {{"frame_count",I(0)},{"anomaly_frame_count",I(0)},{"normal_frame_count",I(0)},
        {"unmeasured_frame_count",I(0)},{"source_open_marker_count",I(0)},{"incomplete_source_count",I(0)},
        {"unknown_application_frame_count",I(0)},{"multiple_application_frame_count",I(0)},
        {"single_application_frame_count",I(0)},{"incomplete_stage_count",I(0)}};
}
void increment(Value& value,const char* key){value[key]=value.at(key).integer()+1;}
}

bool has_oh_rs_frame_sources(const SourceSet& sources,const Value& config) {
    return std::any_of(sources.entries.begin(),sources.entries.end(),
        [&](const SourceEntry& source){return enabled_source(source.descriptor,config);});
}

OhRsFramePlan plan_oh_rs_frames(const SourceSet& sources,const Value& config,const ControlView& control) {
    OhRsFramePlan result;const auto& detection=config.at("jank_detection");
    const auto mode=detection.at("mode").text();
    if(mode=="present_fence")return result;
    double rate=60;const auto& configured=field(detection,"refresh_hz");
    if(const auto* value=std::get_if<I>(&configured.data))rate=double(*value);
    else if(const auto* value=std::get_if<double>(&configured.data))rate=*value;
    else if(!configured.null())throw std::invalid_argument("invalid OH RS refresh_hz");
    if(!std::isfinite(rate)||rate<=0||rate>1000)throw std::invalid_argument("invalid OH RS refresh_hz");
    const I threshold=I(std::llround(1000000000.0/rate));
    result.inventory=counts();result.inventory["source_counts"]=Array{};
    result.inventory["threshold_ns"]=threshold;result.inventory["authority"]="configured_refresh_period";
    for(std::size_t source_index=0;source_index<sources.entries.size();++source_index) {
        check(control);
        if(!enabled_source(sources.entries[source_index].descriptor,config))continue;
        const auto& source=sources.acquire(source_index);
        Value summary=counts();summary["source_id"]=source.descriptor.at("source_id");
        summary["side"]=source.descriptor.at("side");
        summary["status"]=source.store?"observed":"source_unavailable";
        if(!source.store){result.inventory["source_counts"].push(std::move(summary));continue;}
        const auto& store=*source.store;std::vector<Stage> mains,renders;
        summary["source_open_marker_count"]=I(store.open_markers);
        const auto& function_coverage=field(field(field(store.metadata,"fact_family_coverage"),"families"),"functions");
        const auto& coverage_complete=field(function_coverage,"complete");
        const auto* complete_flag=std::get_if<bool>(&coverage_complete.data);
        const bool source_incomplete=store.open_markers>0||(complete_flag&&!*complete_flag);
        if(source_incomplete)increment(summary,"incomplete_source_count");
        for(const auto& thread:store.function_threads()) {
            const auto* pid=store.process_id(thread.first);if(!pid)continue;
            std::map<I,std::size_t> render_children;
            for(std::size_t i=0;i<thread.second.size();++i) {
                if((i&1023u)==0)check(control);
                const auto& row=thread.second[i];
                if(row.parent>=0&&complete(row)&&named(perfsage::hitrace_name(row.name),"Render vsyncId"))
                    ++render_children[row.parent];
            }
            for(std::size_t i=0;i<thread.second.size();++i) {
                if((i&1023u)==0)check(control);
                const auto& row=thread.second[i];const auto name=perfsage::hitrace_name(row.name);
                const bool main=named(name,"RSMainThread::DoComposition"),render=named(name,"Render vsyncId");
                if(!main&&!render)continue;
                if(!complete(row)){increment(summary,"incomplete_stage_count");continue;}
                Stage stage{thread.first,*pid,I(i),cycle_identity(store,thread.first,row),&row,main?"rs_main":"rs_render"};
                // RSDrawFrame::RenderFrame executes Sync, then unlocks the
                // main thread, then Render. Include the actual parent only
                // when its one complete render child supplies an exact cycle.
                // Neighbouring or ambiguous RenderFrame calls are not joined.
                if(render&&stage.cycle>=0&&row.parent>=0&&std::size_t(row.parent)<thread.second.size()&&
                    render_children[row.parent]==1) {
                    const auto& parent=thread.second[std::size_t(row.parent)];
                    if(complete(parent)&&perfsage::hitrace_name(parent.name)=="RenderFrame"&&
                        parent.start<=row.start&&parent.end>=row.end) {
                        stage.row=&parent;stage.call=row.parent;
                    }
                }
                (main?mains:renders).push_back(std::move(stage));
            }
        }
        std::vector<std::vector<Stage>> frames;std::map<std::pair<I,I>,std::vector<std::size_t>> cycles;
        for(const auto& main:mains) {
            const auto index=frames.size();frames.push_back({main});
            if(main.cycle>=0)cycles[{main.pid,main.cycle}].push_back(index);
        }
        for(const auto& render:renders) {
            const auto found=cycles.find({render.pid,render.cycle});
            if(render.cycle>=0&&found!=cycles.end()&&found->second.size()==1&&
                frames[found->second.front()].front().row->start<=render.row->start)
                frames[found->second.front()].push_back(render);
            else frames.push_back({render});
        }
        std::stable_sort(frames.begin(),frames.end(),[](const auto& a,const auto& b){
            return std::tie(a[0].row->start,a[0].tid,a[0].call)<std::tie(b[0].row->start,b[0].tid,b[0].call);});
        for(const auto& stages:frames) {
            check(control);const auto& anchor=stages.front();
            auto association=applications(store,stages,control);
            const auto state=association.at("status").text();
            const char* owner_key=state=="unknown"?"unknown_application_frame_count":
                state=="multiple_applications"?"multiple_application_frame_count":"single_application_frame_count";
            increment(summary,"frame_count");increment(summary,owner_key);
            const bool anomaly=std::any_of(stages.begin(),stages.end(),[&](const auto& stage){
                return stage.row->end-stage.row->start>threshold;});
            increment(summary,anomaly?"anomaly_frame_count":source_incomplete?"unmeasured_frame_count":"normal_frame_count");
            if(!anomaly)continue;
            const auto frame_id=stable_identity("oh-rs-frame",Array{source.descriptor.at("source_id"),
                anchor.pid,anchor.tid,anchor.row->start,anchor.row->end,anchor.call});
            Array observed_stages;
            for(const auto& stage:stages) {
                auto observed=proof(stage);observed["duration_ns"]=stage.row->end-stage.row->start;
                observed["anomaly"]=stage.row->end-stage.row->start>threshold;
                observed_stages.push_back(std::move(observed));
                if(stage.row->end-stage.row->start<=threshold)continue;
                ScopeDescriptor scope;scope.ordinal=result.work.scopes.size();scope.source_index=source_index;
                scope.tid=stage.tid;scope.start_ns=stage.row->start;scope.end_ns=stage.row->end;scope.purpose="jank";
                const auto metric_id=stable_identity("oh-rs-stage",Array{frame_id,stage.tid,stage.call});
                Value metric_scope=Object{{"platform","openharmony"},{"frame_domain","rs"},
                    {"frame_role",stage.role},{"rs_frame_id",frame_id},{"vsync_id",anchor.cycle>=0?Value(anchor.cycle):Value()},
                    {"application_association",association}};
                Value metric=Object{{"metric_kind","jank"},{"metric_id",metric_id},{"count",I(1)},
                    {"source_id",source.descriptor.at("source_id")},{"side",source.descriptor.at("side")},
                    {"scope",metric_scope},{"duration_ns",scope.end_ns-scope.start_ns},
                    {"threshold_ns",threshold},{"authority","configured_refresh_period"}};
                scope.observation=Object{{"metric",std::move(metric)},{"scope",metric_scope},
                    {"frame_domain","rs"},{"frame_role",stage.role},{"rs_frame_id",frame_id},
                    {"thread_id",stage.tid},{"start_ns",scope.start_ns},{"end_ns",scope.end_ns}};
                result.work.scopes.push_back(std::move(scope));
            }
            result.frames.push(Object{{"frame_id",frame_id},{"source_id",source.descriptor.at("source_id")},
                {"side",source.descriptor.at("side")},{"frame_domain","rs"},{"process_id",anchor.pid},
                {"vsync_id",anchor.cycle>=0?Value(anchor.cycle):Value()},{"application_association",std::move(association)},
                {"stages",std::move(observed_stages)},{"findings",Array{}},{"presentation_claim",false}});
        }
        for(const auto& field:counts())result.inventory[field.first]=result.inventory.at(field.first).integer()+summary.at(field.first).integer();
        result.inventory["source_counts"].push(std::move(summary));
    }
    return result;
}

Value complete_oh_rs_frames(OhRsFramePlan&& plan,InvestigationResults&& investigation,const ControlView& control) {
    std::map<std::string,std::size_t> frames;
    for(std::size_t i=0;i<plan.frames.items().size();++i)frames.emplace(plan.frames.items()[i].at("frame_id").text(),i);
    for(auto& finding:investigation.findings.items()) {
        check(control);const auto& scope=finding.at("scope");
        const auto id=scope.at("rs_frame_id").text();const auto found=frames.find(id);
        if(found==frames.end())throw std::runtime_error("OH RS finding lost its frame identity");
        finding["frame_domain"]="rs";finding["frame_role"]=scope.at("frame_role");
        finding["application_association"]=scope.at("application_association");
        plan.frames.items()[found->second]["findings"].push(std::move(finding));
    }
    const bool measured=investigation.diagnostics.at("status").text()!="partial"&&
        plan.inventory.at("incomplete_stage_count").integer()==0&&
        plan.inventory.at("incomplete_source_count").integer()==0&&
        std::all_of(plan.inventory.at("source_counts").items().begin(),plan.inventory.at("source_counts").items().end(),
            [](const Value& source){return source.at("status").text()=="observed";})&&
        std::all_of(plan.frames.items().begin(),plan.frames.items().end(),[](const Value& frame) {
        return frame.at("findings").items().size()==std::size_t(std::count_if(frame.at("stages").items().begin(),
            frame.at("stages").items().end(),[](const Value& stage){return std::get<bool>(stage.at("anomaly").data);}));});
    return Object{{"schema","oh-rs-frame-analysis/1"},{"population","independent_rs_cycles"},
        {"status",measured?"complete":"partial"},
        {"inventory",std::move(plan.inventory)},{"frames",std::move(plan.frames)},
        {"diagnostics",std::move(investigation.diagnostics)},
        {"ui_statistics_included",false},{"presentation_claim",false}};
}

Value reduce_oh_rs_frames(const ReductionAnalyses& analyses,const ControlView& control) {
    Value inventory=counts();inventory["source_counts"]=Array{};Array frames;bool present=false,partial=false;
    std::set<std::string> seen_sources,seen_frames;
    for(const auto* analysis:analyses.select({"oh_rs_analysis"})) {
        check(control);const auto& rs=analysis->at("oh_rs_analysis");if(rs.null())continue;present=true;
        partial|=rs.at("status").text()=="partial";
        if(rs.at("schema").text()!="oh-rs-frame-analysis/1")throw std::invalid_argument("incompatible OH RS frame analysis");
        for(const auto& source:rs.at("inventory").at("source_counts").items()) {
            if(!seen_sources.insert(source.at("source_id").text()).second)
                throw std::invalid_argument("duplicate OH RS source population");
            for(const auto& field:counts())inventory[field.first]=inventory.at(field.first).integer()+source.at(field.first).integer();
            inventory["source_counts"].push(source);
        }
        for(const auto& frame:rs.at("frames").items()) {
            check(control);if(!seen_frames.insert(frame.at("frame_id").text()).second)
                throw std::invalid_argument("duplicate OH RS frame identity");
            frames.push_back(frame);
        }
    }
    if(!present)return Value();
    return Object{{"schema","oh-rs-frame-analysis/1"},{"population","independent_rs_cycles"},
        {"status",partial?"partial":"complete"},
        {"inventory",std::move(inventory)},{"frames",std::move(frames)},
        {"ui_statistics_included",false},{"presentation_claim",false}};
}
}
