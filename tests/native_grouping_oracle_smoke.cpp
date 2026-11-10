#include <chrono>
#include "unit_grouping.h"
#include "unit_json.h"
#include "unit_operations.h"
#include "unit_supplementary_explanations.h"
#include "trace_source_metadata.h"

#include <cassert>
#include <fstream>
#include <iostream>
#include <iterator>
#include <optional>
#include <string>

using perfsage::facts::Array;
using perfsage::facts::Object;
using perfsage::facts::Value;
namespace {
std::optional<long double> number(const Value& value) {
    if(const auto* integer=std::get_if<std::int64_t>(&value.data))return *integer;
    if(const auto* real=std::get_if<double>(&value.data))return *real;
    return std::nullopt;
}
bool equal(const Value& actual,const Value& expected) {
    if(const auto a=number(actual);a) {
        const auto b=number(expected);return b&&*a==*b;
    }
    if(const auto* a=std::get_if<Array>(&actual.data)) {
        const auto* b=std::get_if<Array>(&expected.data);
        if(!b||a->size()!=b->size())return false;
        for(std::size_t index=0;index<a->size();++index)
            if(!equal((*a)[index],(*b)[index]))return false;
        return true;
    }
    if(const auto* a=std::get_if<Object>(&actual.data)) {
        const auto* b=std::get_if<Object>(&expected.data);
        if(!b||a->size()!=b->size())return false;
        for(const auto& entry:*a) {
            const auto found=b->find(entry.first);
            if(found==b->end()||!equal(entry.second,found->second))return false;
        }
        return true;
    }
    return actual.json()==expected.json();
}
void cause_display_core() {
    namespace g=perfsage::unit::grouping;
    {
        const Value marker=Object{{"thread_id",100},{"name","H:FlushAnimation"},
            {"start_ns",0},{"end_ns",12000000}};
        const Value original=Object{{"root_cause_id","function_load"},{"root_cause","H:FlushAnimation高负载"},
            {"primary_function","H:FlushAnimation"},{"primary_function_markers",Array{marker}},
            {"impact_duration_ms",12.0},{"rank",1}};
        const Value extra=Object{{"root_cause_id","oh_ui_animation_execution"},{"root_cause","UI动画CPU执行"},
            {"source","deterministic_oh_frame_stage"},{"measurement_basis","exclusive_running"},
            {"trace_markers",Array{marker}},{"impact_duration_ms",12.0},{"status","supported"}};
        const Value context=Object{{"source_id","test"},{"thread_id",100},{"start_ns",0},{"end_ns",12000000}};
        const auto merge=[&](const Value& addition) {
            return perfsage::unit::merge_frame_explanations(Array{original},Array{addition},context,{});
        };
        const auto merged=merge(extra);
        assert(merged.items().size()==1);
        assert(merged.items()[0].at("root_cause_id").text()=="function_load");
        assert(std::get<double>(merged.items()[0].at("impact_duration_ms").data)==12.0);
        assert(!merged.items()[0].at("merged_explanations").items().empty());
        for(const auto* field:{"name","thread_id","start_ns"}) {
            auto other=extra;
            other["trace_markers"].items()[0][field]=std::string(field)=="name"?Value("H:FlushTouchEvents"):Value(1);
            assert(merge(other).items().size()==2);
        }
        auto different_work=extra;different_work["impact_duration_ms"]=10.0;
        assert(merge(different_work).items().size()==2);
        auto waiting=extra;waiting["measurement_basis"]="observed_blocking_union";
        assert(merge(waiting).items().size()==2);
        auto foreign=extra;foreign["trace_markers"].items()[0]["source_id"]="other";
        assert(merge(foreign).items().size()==2);
        auto candidate=extra;candidate["status"]="candidate";
        assert(merge(candidate).items().size()==2);
    }
    for(const auto& example:std::vector<std::pair<std::string,std::string>>{
            {"measure","测量"},{"layout","布局"},{"RV OnBindView","RecyclerView列表项绑定"},
            {"H:Measure[Text][self:7]","Text组件测量"},
            {"H:CustomNodeUpdate name:ProductCard,id:7","ProductCard组件状态更新"},
            {"H:CustomNode:BuildRecycle[ProductCard][self:7]","ProductCard组件复用构建"},
            {"H:FrameNode[Image][id:7]::RenderTask","Image组件渲染更新"},
            {"H:FlushRenderTask 90","UI渲染更新任务"},
            {"H:FlushTouchEvents","触摸事件处理"},
            {"H:Et:123,1000,1000,Refresh,1,[page.cpp(Update:20)]","Refresh事件回调处理（提交自 page.cpp::Update）"},
            {"UnknownBusinessWork","UnknownBusinessWork"},{"measureCustomScore","measureCustomScore"},
            {"H:ETCustomTask","H:ETCustomTask"}}) {
        Value cause=Object{{"mechanism","function_load"},{"status","supported"},
            {"function",example.first},{"impact_duration_ns",12000000}};
        const auto signature=g::concrete_signature(cause).json();
        const auto original=cause.json();
        g::project_cause_display(cause);
        assert(cause.at("root_cause_display").at("title").text()==example.second+"高负载");
        assert(g::display_title(cause)==example.second+"高负载");
        assert(g::concrete_signature(cause).json()==signature);
        std::get<Object>(cause.data).erase("root_cause_display");assert(cause.json()==original);
    }
    {
        Value nested=Object{{"mechanism","sleep_dependency"},{"status","supported"},
            {"sleep_detail",Object{{"blocked_subject",Object{{"kind","function"},
                {"name","H:Measure[Text][self:7]"}}},{"blocker_thread_name","worker"},
                {"root_cause",Object{{"mechanism","function_load"},{"status","supported"},
                    {"function","layout"}}}}}};
        const auto signature=g::concrete_signature(nested).json();
        assert(g::display_title(nested)=="Text组件测量被worker阻塞，布局高负载");
        g::project_cause_display(nested);
        assert(g::concrete_signature(nested).json()==signature);
        assert(nested.at("sleep_detail").at("root_cause").at("function").text()=="layout");
        Value model=Object{{"mechanism","function_load"},{"source","llm"},{"function","measure"}};
        assert(g::display_title(model)=="measure高负载");
    }
    {
        Value load=Object{{"mechanism","function_load"},{"status","supported"},{"function","work"},
            {"impact_duration_ns",std::int64_t(10000000)}};
        Value supply=Object{{"mechanism","cpu_supply"},{"status","supported"},
            {"impact_duration_ns",std::int64_t(20000000)}};
        Value io=Object{{"mechanism","io_blocking"},{"status","supported"},
            {"impact_duration_ns",std::int64_t(30000000)},{"io_detail",Object{{"thread_name","workerB"}}}};
        Value lock=Object{{"root_cause_id","art_runtime_lock"},{"root_cause","ART Test锁竞争"},
            {"lock_group",Array{"art_runtime_lock","Test lock"}},
            {"owner_analysis",Array{
                Object{{"thread_name","workerA"},{"analysis",Array{Object{{"deep_result",Object{
                    {"primary_conclusion",load},{"hypotheses",Array{load,supply}}}}}}}},
                Object{{"thread_name","workerB"},{"analysis",Array{Object{{"deep_result",Object{
                    {"primary_conclusion",io},{"hypotheses",Array{io}}}}}}}}}}};
        const auto details=lock.at("owner_analysis").json();
        g::project_cause_display(lock);
        assert(lock.at("root_cause_display").at("title").text()=="ART Test锁竞争，workerB线程IO阻塞");
        assert(lock.at("owner_analysis").json()==details);
        lock["owner_analysis"].items()[1]["analysis"].items()[0]["deep_result"]["primary_conclusion"]["status"]="insufficient";
        lock["owner_analysis"].items()[1]["analysis"].items()[0]["deep_result"]["hypotheses"]=Array{};
        g::project_cause_display(lock);
        assert(lock.at("root_cause_display").at("title").text()=="ART Test锁竞争，workerA线程供给不足");
        auto& result=lock["owner_analysis"].items()[0]["analysis"].items()[0]["deep_result"];
        result["primary_conclusion"]["impact_duration_ns"]=std::int64_t(20000000);
        g::project_cause_display(lock);
        assert(lock.at("root_cause_display").at("title").text()=="ART Test锁竞争，workerA线程work高负载");
        const auto once=lock.json();g::project_cause_display(lock);assert(lock.json()==once);
        // New output reuses the canonical chain; old owner_analysis is read-only compatibility.
        lock["blocking_chain"]=Array{Object{{"thread_id",std::int64_t(33)},{"thread_name","canonical"},
            {"relation","lock_wait_dependency"},{"result",Object{{"primary_conclusion",load},{"hypotheses",Array{load}}}}}};
        g::project_cause_display(lock);
        assert(lock.at("root_cause_display").at("title").text()=="ART Test锁竞争，canonical线程work高负载");
        std::get<Object>(lock.data).erase("owner_analysis");
        const auto chain=lock.at("blocking_chain").json();g::project_cause_display(lock);
        assert(lock.at("blocking_chain").json()==chain);
        assert(lock.at("root_cause_display").at("title").text()=="ART Test锁竞争，canonical线程work高负载");
    }
    const auto load=[](const char* name) {return Value(Object{{"mechanism","function_load"},{"status","supported"},
        {"function",name},{"impact_duration_ns",std::int64_t(12000000)}});};
    auto a=load("H:UIVsyncTask[timestamp:168284551794][vsyncID:3054][instanceID:700000]");
    auto b=load("H:UIVsyncTask[timestamp:168284661794][vsyncID:3055][instanceID:700001]");
    assert(g::concrete_signature(a).json()==g::concrete_signature(b).json());
    assert(g::concrete_signature(load("HTTP2")).json()!=g::concrete_signature(load("L2")).json());
    const auto original=a.at("function").text();g::project_cause_display(a);
    assert(a.at("function").text()==original);
    assert(a.at("root_cause_display").at("title").text()=="H:UIVsyncTask高负载");
    Value root=Object{{"mechanism","cpu_scheduling_delay"},{"status","supported"}};
    Value wait=Object{{"mechanism","sleep_dependency"},{"status","supported"},
        {"sleep_detail",Object{{"blocker_thread_id",514},{"blocker_thread_name","wk:0/-20/0/12"},
            {"blocked_subject",Object{{"kind","function"},{"name","H:ExecuteJS"}}},{"root_cause",root}}}};
    g::project_cause_display(wait);
    assert(wait.at("root_cause_display").at("title").text()=="H:ExecuteJS被wk阻塞，CPU调度延迟");
    assert(!g::concrete_signature(wait).null());

    assert(wait.at("sleep_detail").at("blocker_thread_name").text()=="wk:0/-20/0/12");
    for(const auto* mechanism:{"synchronous_wait","sleep_dependency"}) {
        for(const auto* status:{"insufficient","rejected","supported"}) {
            auto unresolved=wait;unresolved["mechanism"]=mechanism;
            unresolved["sleep_detail"]["root_cause"]=Object{{"mechanism","unknown"},{"status",status}};
            unresolved["sleep_detail"]["blocker_state_observation"]=Object{
                {"schema","native-blocker-state-observation/1"},{"summary","IO等待、CPU执行"},{"causal_claim",false}};
            const auto detail=unresolved.at("sleep_detail").json();
            const auto signature=g::concrete_signature(unresolved).json();
            g::project_cause_display(unresolved);
            assert(g::display_title(unresolved)=="H:ExecuteJS被wk阻塞");
            assert(unresolved.at("root_cause_display").at("title").text()=="H:ExecuteJS被wk阻塞");
            assert(unresolved.at("sleep_detail").json()==detail);
            assert(g::concrete_signature(unresolved).json()==signature);
        }
    }
    auto unsupported=wait;unsupported["sleep_detail"]["root_cause"]["status"]="insufficient";
    assert(g::display_title(unsupported)=="H:ExecuteJS被wk阻塞");
    auto integrity_wait=wait;
    integrity_wait["impact_duration_ns"]=12000000;
    integrity_wait["sleep_detail"]["root_cause"]["priority_detail"]=Object{{"target_priority",40}};
    perfsage::facts::gate_trace_conclusion(integrity_wait,Object{{"status","loss_observed"}});
    const auto signature=g::concrete_signature(integrity_wait).json();
    g::project_cause_display(integrity_wait);
    assert(g::display_title(integrity_wait)=="H:ExecuteJS被wk阻塞，CPU调度延迟（Trace完整性不足，根因待确认）");
    assert(integrity_wait.at("status").text()=="insufficient");
    assert(integrity_wait.at("impact_duration_ns").null());
    assert(integrity_wait.at("sleep_detail").at("root_cause").at("priority_detail").at("target_priority").integer()==40);
    assert(g::concrete_signature(integrity_wait).json()==signature);
    auto thread_wait=unsupported;
    thread_wait["sleep_detail"]["blocked_subject"]=Object{{"kind","thread"},{"name","MainThread"}};
    assert(g::display_title(thread_wait)=="MainThread被wk阻塞");
    auto chained=wait;chained["sleep_detail"]["root_cause"]=unsupported;
    assert(g::display_title(chained)=="H:ExecuteJS被wk阻塞，H:ExecuteJS被wk阻塞");
    auto missing_blocker=unsupported;missing_blocker["sleep_detail"]["blocker_thread_name"]="";
    assert(g::display_title(missing_blocker)=="原因待确认");
    auto numeric=load("DrawFrames 3054");
    const auto numeric_signature=g::concrete_signature(numeric).json();
    g::project_cause_display(numeric);
    assert(numeric.at("root_cause_display").at("title").text()=="DrawFrames 高负载");
    assert(numeric.at("function").text()=="DrawFrames 3054");
    assert(numeric.at("impact_duration_ns").integer()==12000000);
    assert(g::concrete_signature(numeric).json()==numeric_signature);
    const auto projected=numeric.json();g::project_cause_display(numeric);
    assert(numeric.json()==projected);
    assert(g::display_title(load("Worker7_Task[123]"))=="WorkerTask高负载");
    for(const auto* text:{"Task(32.852ms)","Task[nodeId:123]","Task(nodeCount=6)",
            "Task(mode(foo,nodeCount=6))","Task（32.852ms）"})
        assert(g::display_title(load(text))=="Task高负载");
    assert(g::display_title(load("Task 3.5 ms"))=="Task 高负载");
    assert(g::display_title(load("Task 等 6 个子项"))=="Task 子项高负载");
    assert(g::display_title(load("Task nodeCount=6"))=="Task高负载");
    assert(g::display_title(load("Task nodeId=0x1A3F"))=="Task高负载");
    assert(g::display_title(load("Task 1.2e+06ms"))=="Task 高负载");
    assert(g::display_title(load("Task（已记录上下文）"))=="Task（已记录上下文）高负载");
    Value submission=Object{{"source","native_content_submission"},{"mechanism","content_submission_observed"},
        {"status","supported"},{"summary","应用子线程VOutle2-V15独立提交Buffer"},
        {"reason","本窗提交1次，Running 1.226ms；未确认呈现"},{"submitted_frame_count",1}};
    const auto raw_submission=submission.json();g::project_cause_display(submission);
    assert(submission.at("root_cause_display").at("title").text()=="应用子线程VOutleV独立提交Buffer");
    assert(submission.at("summary").text()=="应用子线程VOutle2-V15独立提交Buffer");
    const auto projection=submission.json();g::project_cause_display(submission);assert(submission.json()==projection);
    std::get<Object>(submission.data).erase("root_cause_display");assert(submission.json()==raw_submission);
    const auto stress_start=std::chrono::steady_clock::now();
    const auto digits=std::string(10000,'9');
    assert(g::display_title(load(digits.c_str()))=="高负载");
    const auto brackets=std::string(5000,'(')+std::string(5000,')');
    assert(g::display_title(load(brackets.c_str()))==brackets+"高负载");
    const auto nested=std::string(5000,'(')+"nodeCount=6"+std::string(5000,')');
    assert(g::display_title(load(nested.c_str()))=="高负载");
    auto no_digits=load("Stable（已记录上下文）::Handler");g::project_cause_display(no_digits);
    const auto once=no_digits.json();g::project_cause_display(no_digits);assert(no_digits.json()==once);
    assert(no_digits.at("root_cause_display").at("title").text()=="Stable（已记录上下文）::Handler高负载");
    std::cerr<<"display stress 10k digits/brackets/nested elapsed_ms="<<
        std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-stress_start).count()<<"\n";
    // A display-only removal must not join distinct real API identities.
    assert(g::display_title(load("GLES2"))=="GLES高负载");
    assert(g::concrete_signature(load("GLES2")).json()!=g::concrete_signature(load("GLES3")).json());

    for(int i=0;i<10;++i)wait=Object{{"mechanism","sleep_dependency"},{"status","supported"},
        {"sleep_detail",Object{{"root_cause",std::move(wait)}}}};
    assert(g::concrete_signature(wait).null());
    const auto finding=[](const char* obs,const char* app,Value cause) {
        return Value(Object{{"source_id",std::string("source-")+obs},{"observation_id",obs},{"side","target"},
            {"thread_id",100},{"thread_name","main"},{"count",1},{"start_ns",0},{"end_ns",100000000},
            {"scope",Object{{"application",app}}},{"selection",Object{{"selected",true}}},
            {"hypotheses",Array{std::move(cause)}}});
    };
    auto f1=finding("one","photos",a),f2=finding("two","amap",b);
    Value dirty=Object{{"root_cause_id","harmony_dirty_layout"},{"root_cause","AlbumSetPage 等 6 个节点 脏节点刷新触发长时间布局"},
        {"source","trace_mechanism"},{"impact_admission","admitted"},{"impact_duration_ns",12000000},
        {"investigation_detail",Object{{"intervals",Array{Object{{"start_ns",100},{"end_ns",200}}}}}}};
    f1["native_frame_explanations"]=Array{dirty};
    f2["native_frame_explanations"]=Array{dirty};
    Value analysis=Object{{"findings",Array{f1,f2}},{"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    const auto saved=analysis.at("findings").json();g::project_business_groups(analysis,Object{});
    assert(analysis.at("findings").json()==saved);
    assert(analysis.at("root_cause_categories").null());
}

}

int main(int argc,char** argv) {
    cause_display_core();
    assert(argc==2);
    std::ifstream stream(argv[1],std::ios::binary);assert(stream);
    const std::string bytes((std::istreambuf_iterator<char>(stream)),{});
    const auto fixtures=perfsage::unit::parse_json(bytes);
    assert(!fixtures.items().empty());
    for(const auto& fixture:fixtures.items()) {
        Array validated,optimizations;
        // This fixture freezes the grouping projection with an explicitly
        // supplied validated signature set. It is not an evidence-completeness
        // fixture and does not authorize the full reducer to invent checks.
        for(const auto& signature:fixture.at("signatures").items())
            validated.emplace_back(Object{{"signature",signature},{"validation_complete",true}});
        for(const auto& finding:fixture.at("findings").items())
            if(const auto* selected=std::get_if<bool>(&finding.at("selection").at("selected").data);selected&&*selected)
                optimizations.emplace_back(Object{{"observation_id",finding.at("observation_id")},
                    {"recommendation_status","executable"}});
        Value analysis=Object{{"findings",fixture.at("findings")},{"optimizations",std::move(optimizations)},
            {"hypothesis_validation",Object{{"hypotheses",std::move(validated)}}}};
        auto projected=analysis;
        for(auto& finding:projected["findings"].items())finding=perfsage::unit::grouping::business_finding_projection(finding);
        perfsage::unit::grouping::project_business_groups(analysis,Object{{"budgets",Object{{"max_group_candidates",10000}}}});
        perfsage::unit::ArrayFindingReader original(fixture.at("findings"));
        perfsage::unit::grouping::project_business_groups_projected(projected,Object{{"budgets",Object{{"max_group_candidates",10000}}}},original);
        projected["findings"]=analysis.at("findings");
        assert(projected.json()==analysis.json());
        for(const auto& expected:std::get<Object>(fixture.at("expected").data)) {
            if(expected.first=="scope_views") {
                assert(analysis.at("scope_views").null());
                continue; // Retired business-dimension page; frozen fixture remains unchanged.
            }
            if(!equal(analysis.at(expected.first),expected.second)) {
                std::cerr<<fixture.at("name").text()<<": "<<expected.first<<" differs\n";
                return 1;
            }
        }
        assert(equal(analysis.at("findings"),fixture.at("findings")));
        for(const auto& group:analysis.at("groups").items())
            if(group.at("validation").at("counterexample_observations").integer()>0)
                for(const auto& member:group.at("members").items())
                    for(const auto& optimization:analysis.at("optimizations").items())
                        if(optimization.at("observation_id").json()==member.json())
                            assert(optimization.at("recommendation_status").text()=="evidence_only");
    }
}
