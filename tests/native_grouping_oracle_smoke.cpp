#include <chrono>
#include "unit_grouping.h"
#include "unit_json.h"
#include "unit_operations.h"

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
Value window_finding(const std::string& source,const std::string& obs) {
    Value cause=Object{{"id","saved-load"},{"signature_key",Array{"function_load","SavedWork"}},
        {"mechanism","function_load"},{"status","supported"},{"function","SavedWork"},
        {"impact_duration_ns",100},{"investigation_detail",Object{{"intervals",Array{Object{{"start_ns",10},{"end_ns",110}}}}}}};
    return Object{{"source_id",source},{"observation_id",obs},{"side","target"},{"thread_id",7},
        {"scope",Object{{"application","saved-app"}}},{"scope_identity",Object{{"id",source+obs},{"observation",Object{{"window",Object{{"start_ms",1.5},{"end_ms",2.5}}}}}}},
        {"primary_conclusion",cause},{"hypotheses",Array{cause}}, {"count",1}};
}
Value window_packet(std::int64_t row,const std::string& source,Array details,const char* admission="selected_long_frame") {
    Array observations,refs;
    for(std::size_t n=0;n<details.size();++n) {
        const auto& detail=details[n];
        observations.emplace_back(Object{{"source_id",source},{"observation_id",detail.at("observation_id")},
            {"scope_identity",detail.at("scope_identity")}});
        Value ref=Object{{"source_id",source},{"observation_id",detail.at("observation_id")},
            {"scope_identity_id",perfsage::unit::grouping::window_scope_identity(detail.at("scope_identity"))},
            {"detail_index",999},{"admission",admission}}; // Final merge must rebase this local index.
        if(std::string(admission)=="supported_gap_primary")ref["cause_ref"]=Object{
            {"field","hypotheses"},{"index",0},{"id","saved-load"},
            {"signature_key",Array{"function_load","SavedWork"}}};
        refs.push_back(std::move(ref));
    }
    return Object{{"window",Object{{"row",row},{"application_name","saved-app"},{"start_ms",1.0},{"end_ms",2.5}}},
        {"raw_trace_window",Object{{"source_id",source}}},{"details",std::move(details)},
        {"observations",std::move(observations)},{"category_scope_refs",std::move(refs)}};
}
void window_category_cases() {
    const auto first=window_finding("A","obs1"),second=window_finding("A","obs2");
    const Value old_groups=Array{Object{{"id","original"},{"affected_metric_count",99}}};
    Value result=Object{{"window_calculations",Array{window_packet(2,"A",Array{first,second})}},
        {"groups",old_groups},{"scope_findings",Array{first,second}}};
    perfsage::unit::grouping::project_window_categories(result);
    const auto& one=result.at("root_cause_categories").at("categories").items();
    assert(one.size()==1&&one[0].at("observation_count").integer()==1&&one[0].at("members").items().size()==2);
    assert(one[0].at("count_basis").text()=="target_source_window_id_union_not_scope_count");
    assert(one[0].at("contribution_union_ns").integer()==100);
    assert(one[0].at("members").items()[0].at("finding_ref").at("index").integer()==0);
    assert(equal(result.at("groups"),old_groups)&&equal(result.at("scope_findings"),Array{first,second}));
    Value multiple=Object{{"window_calculations",Array{window_packet(2,"A",Array{first}),window_packet(3,"A",Array{first})}}};
    perfsage::unit::grouping::project_window_categories(multiple);
    const auto& two=multiple.at("root_cause_categories").at("categories").items();
    assert(two.size()==1&&two[0].at("observation_count").integer()==2);
    assert(two[0].at("contribution_union_ns").integer()==100); // Overlapping saved work is not doubled.
    Value sources=Object{{"window_calculations",Array{window_packet(2,"A",Array{first}),window_packet(2,"B",Array{window_finding("B","obs1")})}}};
    perfsage::unit::grouping::project_window_categories(sources);
    const auto& source_windows=sources.at("window_calculations").items();
    assert(source_windows[0].at("window_id").text()!=source_windows[1].at("window_id").text());
    assert(sources.at("root_cause_categories").at("categories").items()[0].at("source_count").integer()==2);
    auto missing_identity=window_packet(2,"A",Array{first});
    missing_identity["observations"]=Array{};
    Value invalid=Object{{"window_calculations",Array{missing_identity}}};
    perfsage::unit::grouping::project_window_categories(invalid);
    assert(invalid.at("root_cause_categories").at("categories").items().empty());
    auto with_secondary=first;
    std::get<Array>(with_secondary["hypotheses"].data).push_back(Object{{"id","unrelated"},{"mechanism","function_load"},
        {"status","supported"},{"function","OtherWork"},{"signature_key",Array{"function_load","OtherWork"}}});
    Value gap=Object{{"window_calculations",Array{window_packet(2,"A",Array{with_secondary},"supported_gap_primary")}}};
    perfsage::unit::grouping::project_window_categories(gap);
    assert(gap.at("root_cause_categories").at("categories").items().size()==1);
    auto empty=window_packet(4,"A",{});
    empty["native_window_conclusion"]=Object{{"code","saved_observation"},{"status","supported"},{"causal_claim",false}};
    Value zero=Object{{"window_calculations",Array{empty}}};
    perfsage::unit::grouping::project_window_categories(zero);
    assert(zero.at("root_cause_categories").at("categories").items().empty());
    const auto& outcomes=zero.at("root_cause_categories").at("unclassified_window_refs").items();
    assert(outcomes.size()==1&&outcomes[0].at("conclusion_ref").at("field").text()=="native_window_conclusion");
    assert(std::get<bool>(outcomes[0].at("causal_claim").data)==false);
}
}

void cause_display_categories() {
    namespace g=perfsage::unit::grouping;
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
    const auto& directory=analysis.at("root_cause_categories");
    assert(directory.at("schema").text()=="native-root-cause-categories/1");
    const auto& categories=directory.at("categories").items();assert(categories.size()==2);
    assert(categories[0].at("title").text()=="H:UIVsyncTask高负载");
    assert(categories[0].at("observation_count").integer()==2);
    assert(categories[0].at("application_distribution").items().size()==2);
    for(const auto& app:categories[0].at("application_distribution").items())assert(app.at("observation_count").integer()==1);
    assert(categories[0].at("contribution_union_ns").null()); // no wall-clock fallback
    assert(categories[1].at("title").text()=="脏节点刷新触发长时间布局");
    assert(categories[1].at("contribution_union_ns").integer()==200); // different source domains
    assert(categories[0].at("members").items()[0].at("cause_ref").at("field").text()=="hypotheses");
    assert(categories[1].at("members").items()[0].at("cause_ref").at("field").text()=="native_frame_explanations");
    assert(categories[1].at("members").items()[0].at("cause_ref").at("index").integer()==0);
    assert(categories[1].at("estimated_gain_ns").null());

    Value shared_wait=Object{{"mechanism","sleep_dependency"},{"status","supported"},{"impact_duration_ns",12000000},
        {"sleep_detail",Object{{"blocker_thread_id",514},{"blocker_thread_name","CookieMonsterCl"},
            {"blocked_function","H:ExecuteJS"},{"root_cause",Object{{"mechanism","cpu_scheduling_delay"},
                {"status","supported"},{"impact_duration_ns",12000000}}}}}};
    auto other_wait=shared_wait;other_wait["sleep_detail"]["blocked_function"]="OtherWaitCall";
    analysis=Object{{"findings",Array{finding("wait-one","photos",shared_wait),finding("wait-two","amap",other_wait)}},
        {"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    g::project_business_groups(analysis,Object{});
    const auto& terminal=analysis.at("root_cause_categories").at("categories").items();assert(terminal.size()==1);
    assert(terminal[0].at("mechanism").text()=="cpu_scheduling_delay");
    assert(terminal[0].at("observation_count").integer()==2);
    assert(terminal[0].at("members").items()[0].at("thread_id").integer()==514);
    assert(terminal[0].at("members").items()[0].at("cause_ref").at("path").text()=="sleep_detail/root_cause");
    auto lock1=Object{{"mechanism","lock_contention"},{"status","supported"},
        {"wait_detail",Object{{"caller","same_caller"},{"lock_id","lock-one"}}}};
    auto lock2=lock1;lock2["wait_detail"]["lock_id"]="lock-two";
    analysis=Object{{"findings",Array{finding("lock-one","photos",lock1),finding("lock-two","photos",lock2)}},
        {"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    g::project_business_groups(analysis,Object{});
    assert(analysis.at("root_cause_categories").at("categories").items().size()==2);
    auto unknown=finding("unknown","photos",Object{{"mechanism","function_load"},{"status","insufficient"},{"function","H:UIVsyncTask"}});
    analysis=Object{{"findings",Array{unknown}},{"hypothesis_validation",Object{{"hypotheses",Array{}}}}};
    g::project_business_groups(analysis,Object{});
    assert(analysis.at("root_cause_categories").at("categories").items().empty());
    assert(!analysis.at("root_cause_categories").at("unresolved_cause_refs").items().empty());
}

int main(int argc,char** argv) {
    cause_display_categories();
    window_category_cases();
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
