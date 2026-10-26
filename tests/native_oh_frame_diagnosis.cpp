#include "unit_oh_frame_diagnosis.h"
#include "unit_oh_frame_dependencies.h"
#include <cassert>
#include <iostream>
#include <cstdlib>
using namespace perfsage::unit;
using perfsage::facts::Array;using perfsage::facts::Object;
Value call(I id,I parent,const char* name,I a,I b) {
    return Object{{"id",id},{"parent_id",parent},{"name",name},{"thread_id",I(300)},
        {"start_ns",a},{"end_ns",b},{"marker_complete",true},{"is_async",false},
        {"states_ns",Object{{"running",b-a},{"runnable",I(0)},{"sleep",I(0)},{"d",I(0)},{"io",I(0)}}},
        {"unknown_ns",I(0)},
        {"source_lines",Array{id+1,id+2}}};
}
void sync_states(Value& f) {
    const char* const names[]={"running","runnable","sleep","d","io"};
    const auto& schedule=f.at("native_frame_work_facts").at("target_state_intervals_ns").items();
    for(auto& c:f["native_frame_work_facts"]["functions"].items()) {
        for(auto name:names)c["states_ns"][name]=I(0);
        I known=0;
        for(std::size_t i=0;i<schedule.size();i+=3) {
            const I a=std::max(c.at("start_ns").integer(),schedule[i].integer());
            const I b=std::min(c.at("end_ns").integer(),schedule[i+1].integer());
            if(b<=a)continue;const auto* name=names[std::size_t(schedule[i+2].integer())];
            c["states_ns"][name]=c.at("states_ns").at(name).integer()+b-a;known+=b-a;
        }
        c["unknown_ns"]=c.at("end_ns").integer()-c.at("start_ns").integer()-known;
    }
}
Value finding(bool rs,Array calls) {
    Value scope=Object{{"platform","openharmony"}};
    if(rs) {
        scope["frame_domain"]="rs";
        scope["application_association"]=Object{{"applications",Array{
            Object{{"process_id",I(100)},{"application_name","first"}},
            Object{{"process_id",I(200)},{"application_name","second"}}}}};
    }
    return Object{{"scope",scope},{"thread_id",I(300)},{"start_ns",I(0)},{"end_ns",I(100)},
        {"source_id","test"},{"observation_id","frame"},
        {"query_coverage",Object{{"complete",true}}},
        {"primary_conclusion",Object{{"id","frozen"},{"cause","frozen title"},{"impact_duration_ns",I(70)}}},
        {"native_frame_work_facts",Object{{"functions",calls},
            {"target_state_intervals_ns",Array{I(0),I(100),I(0)}}}}};
}
const Value& phase(const Value& d,const char* id) {
    for(const auto& row:d.at("stages").items())if(row.at("id").text()==id)return row;
    throw std::runtime_error(std::string("missing phase ")+id);
}
void partition(const Value& d) {
    for(const auto* state:{"running","runnable","sleep","d","io","unknown"}) {
        I sum=0;for(const auto& row:d.at("stages").items())sum+=row.at("exclusive_states_ns").at(state).integer();
        assert(sum==d.at("states_ns").at(state).integer());
        sum=d.at("shared_states_ns").at(state).integer()+d.at("unattributed_states_ns").at(state).integer();
        for(const auto& row:d.at("application_contributions").items())sum+=row.at("states_ns").at(state).integer();
        assert(sum==d.at("states_ns").at(state).integer());
    }
}
void dependency_chains() {
    using perfsage::facts::Store;using perfsage::facts::Function;
    Store store;store.processes={{100,100},{200,200},{300,300},{301,300}};
    const auto add=[&](I tid,I a,I b,const char* name,I parent=-1) {
        Function f;f.tid=tid;f.pid=store.processes.at(tid);f.start=a;f.end=b;
        f.name=name;f.parent=parent;f.closed=true;f.line=store.functions[tid].size()+1;
        store.functions[tid].push_back(std::move(f));
    };
    add(100,0,5,"MarshRSTransactionData transactionFlag:[100,18446744073709551615] timestamp:0");
    add(200,0,5,"MarshRSTransactionData transactionFlag:[200,2] timestamp:0");
    add(300,10,30,"RSMainThread::DoComposition");
    add(300,12,20,"RSMainThread::ProcessCommandUni cache[100,18446744073709551615]",0);
    add(300,40,60,"RSMainThread::DoComposition");
    add(300,42,50,"RSMainThread::ProcessCommandUni cache[100,18446744073709551615]",2);
    add(300,70,100,"RSMainThread::DoComposition");
    add(300,72,90,"RSMainThread::ProcessCommandUni [100,18446744073709551615] [200,2] [900,3]",4);
    add(301,70,100,"RSSubThread::DrawableCache [surface] id:[429496729601]");
    add(301,75,95,"RsSubThreadCache::SubDraw[surface] 429496729601, w:2.0 h:2.0, isHigh:0",0);
    add(301,100,125,"DrawUIFirstCache_NOSTARTING");
    add(301,100,120,"HandleSubThreadNode wait 0 429496729601",2);
    add(301,120,125,"HandleSubThreadNode wait 1 429496729601",2);
    auto f=finding(true,{});f["source_id"]="source";f["start_ns"]=I(70);
    Value findings=Array{f};const auto primary=f.at("primary_conclusion").json();
    append_oh_frame_dependencies(store,"source",findings,{});
    const auto& d=findings.items()[0].at("native_oh_dependency_facts");
    assert(findings.items()[0].at("primary_conclusion").json()==primary);
    assert(d.at("transaction_chains").items().size()==3);
    assert(d.at("cross_frame_propagation").items().size()==1);
    const auto& p=d.at("cross_frame_propagation").items()[0];
    assert(p.at("identity").at("index").text()=="18446744073709551615");
    assert(p.at("deferred_in").items().size()==2);
    assert(!std::get<bool>(p.at("blocking_predecessor_claim").data));
    assert(d.at("transaction_chains").items().back().at("application").at("status").text()=="unknown");
    const auto before_noise=findings.json();
    // Candidate-name filtering must keep the old marker eligibility, including
    // malformed envelopes, async markers and incomplete matching calls.
    for(int i=0;i<128;++i) {
        add(300,1,2,"ordinary unrelated function");
        add(300,1,2,"H:[not-an-envelope]#RSMainThread::ProcessCommandUni [100,1]");
    }
    add(300,1,2,"H:[1,2,3]#RSMainThread::ProcessCommandUni [100,1]|D00");
    store.functions[300].back().closed=false;
    add(300,1,2,"MarshRSTransactionData transactionFlag:[300,1] timestamp:0");
    store.functions[300].back().asynchronous=true;
    findings=Array{f};append_oh_frame_dependencies(store,"source",findings,{});
    assert(findings.json()==before_noise);
    // A wait starting exactly at the end is outside this half-open finding.
    findings=Array{f};findings.items()[0]["thread_id"]=I(301);
    append_oh_frame_dependencies(store,"source",findings,{});
    auto cache=findings.items()[0].at("native_oh_dependency_facts").at("uifirst_observations").items();
    assert(cache.size()==2);assert(cache[1].at("relations").items().size()==1);
    findings.items()[0]["start_ns"]=I(100);findings.items()[0]["end_ns"]=I(125);
    findings.items()[0]["native_frame_work_facts"]["target_state_intervals_ns"]=Array{I(95),I(110),I(2),I(110),I(120),I(2),I(120),I(125),I(0)};
    append_oh_frame_dependencies(store,"source",findings,{});
    cache=findings.items()[0].at("native_oh_dependency_facts").at("uifirst_observations").items();
    assert(cache.size()==3);assert(cache[1].at("generation_status").text()=="not_recorded");
    assert(cache[1].at("wait_branch").text()=="wait_path_requested");
    assert(cache[1].at("scheduler_observation").at("observed_blocked_ns").integer()==20);
    assert(cache[1].at("relations").items()[0].at("kind").text()=="actual_consumer_ancestor");
    assert(cache[2].at("wait_branch").text()=="skip_without_wait");
    assert(!std::get<bool>(cache[1].at("cross_frame_producer_claim").data));
    // Repeated selections and index skips cannot establish propagation.
    add(300,130,150,"RSMainThread::ProcessCommandUni skip to[100,18446744073709551615]");
    findings=Array{f};append_oh_frame_dependencies(store,"source",findings,{});
    assert(findings.items()[0].at("native_oh_dependency_facts").at("cross_frame_propagation").items().empty());
    add(300,160,180,"RSMainThread::ProcessCommandUni [100,18446744073709551615]");
    findings=Array{f};append_oh_frame_dependencies(store,"source",findings,{});
    assert(findings.items()[0].at("native_oh_dependency_facts").at("transaction_chains").items()[0].at("status").text()=="unresolved");
    findings=Array{f};append_oh_frame_dependencies(store,"different-source",findings,{});
    assert(findings.items()[0].at("native_oh_dependency_facts").null());
    store.metadata["thread_lifecycles"]=Object{{"100",Array{Object{},Object{}}}};
    findings=Array{f};append_oh_frame_dependencies(store,"source",findings,{});
    const auto& reused=findings.items()[0].at("native_oh_dependency_facts").at("transaction_chains").items()[0];
    assert(reused.at("application").at("status").text()=="unknown");
    assert(reused.at("edges").items().empty());
    for(int i=0;i<4097;++i)add(301,200+i*2,201+i*2,"HandleSubThreadNode wait 0 42");
    findings=Array{f};append_oh_frame_dependencies(store,"source",findings,{});
    assert(findings.items()[0].at("native_oh_dependency_facts").at("status").text()=="index_limited");
    assert(findings.items()[0].at("native_oh_dependency_facts").at("cross_frame_propagation").items().empty());
    std::uint32_t stop=1;ControlView c;c.cancelled=&stop;
    try{append_oh_frame_dependencies(store,"source",findings,c);assert(false);}catch(const std::runtime_error&){}
}
int main() {
#ifdef _WIN32
    _set_error_mode(_OUT_TO_STDERR);
#endif
    dependency_chains();
    auto ui=finding(false,Array{
        call(0,-1,"H:UIVsyncTask[timestamp:0][vsyncID:4][instanceID:6]",0,100),
        call(1,0,"H:FlushLayoutTask",10,70),
        call(2,1,"H:Measure[Text][self:7][parent:2]",20,30),
        call(3,1,"H:Measure[Text][self:7][parent:2]",35,40),
        call(4,1,"H:Layout[Text][self:7][parent:2]",45,65),
        call(5,0,"H:FlushRenderTask 90",70,90),
        call(6,5,"H:FrameNode[Text][id:7][parentId:2]::RenderTask",75,85)});
    const auto before=ui.json();const auto u=diagnose_oh_frame(ui,{});
    assert(ui.json()==before);partition(u.detail);
    assert(phase(u.detail,"oh_ui_layout_execution").at("exclusive_states_ns").at("running").integer()==60);
    assert(phase(u.detail,"oh_ui_render_task_execution").at("exclusive_states_ns").at("running").integer()==20);
    assert(u.detail.at("queue_observations").items().front().at("queued_roots").text()=="90");
    bool repeated=false;for(const auto& node:u.detail.at("node_observations").items())
        if(node.at("kind").text()=="measure")repeated=node.at("visits").integer()==2;
    assert(repeated);
    auto rs=finding(true,Array{call(0,-1,"RSMainThread::DoComposition",0,100),
        call(1,0,"RSMainThread::ProcessCommandUni [100,1] [200,2]",10,70),
        call(2,1,"H:[pid:100, index:1]|I00",20,40),call(3,1,"H:[pid:200, index:2]",50,60),
        call(4,0,"QuickPrepareSurfaceRenderNode nodeId[429496729601]",75,95)});
    auto r=diagnose_oh_frame(rs,{});partition(r.detail);
    assert(r.detail.at("application_contributions").items().size()==2);
    assert(r.detail.at("application_contributions").items()[0].at("states_ns").at("running").integer()==20);
    assert(r.detail.at("application_contributions").items()[1].at("states_ns").at("running").integer()==10);
    assert(r.detail.at("shared_states_ns").at("running").integer()==50);
    auto constrained=rs;
    constrained["constraints"]=Object{{"allowed_thread_ids",Array{I(999)}}};
    assert(diagnose_oh_frame(constrained,{}).explanations.items().empty());
    constrained=rs;constrained["constraints"]=Object{{"exclude_mechanisms",Array{"oh_rs_transaction_handling"}}};
    const auto constrained_result=diagnose_oh_frame(constrained,{});
    for(const auto& cause:constrained_result.explanations.items())
        assert(cause.at("root_cause_id").text()!="oh_rs_transaction_handling");
    auto bad=rs;bad["native_frame_work_facts"]["functions"].items()[2]["name"]="[pid:100, index:4294967297]";
    auto b=diagnose_oh_frame(bad,{});partition(b.detail);
    assert(b.detail.at("application_contributions").items().size()==1);
    assert(b.detail.at("unattributed_states_ns").at("running").integer()==40);
    bad=rs;bad["native_frame_work_facts"]["functions"].items()[2]["name"]="[pid:100, index:3]";
    assert(diagnose_oh_frame(bad,{}).detail.at("application_contributions").items().size()==1);
    bad=rs;bad["native_frame_work_facts"]["functions"].items()[1]["name"]="RSMainThread::ProcessCommandUni cache[100,1] skip to[200,2]";
    assert(diagnose_oh_frame(bad,{}).detail.at("application_contributions").items().empty());
    auto wait=finding(true,Array{call(0,-1,"RenderFrame",0,100),call(1,0,"Sync",0,60),
        call(2,0,"Render vsyncId: 7",60,100)});
    wait["native_frame_work_facts"]["target_state_intervals_ns"]=Array{0,20,0,20,50,2,50,100,0};
    sync_states(wait);
    auto w=diagnose_oh_frame(wait,{});partition(w.detail);
    assert(phase(w.detail,"oh_rs_sync_execution").at("exclusive_states_ns").at("sleep").integer()==30);
    bool blocked=false;for(const auto& cause:w.explanations.items())
        if(cause.at("root_cause_id").text()=="oh_rs_sync_execution_wait")blocked=true;
    assert(blocked);
    wait["native_frame_work_facts"]["target_state_intervals_ns"]=Array{0,20,0,50,100,0};
    sync_states(wait);
    w=diagnose_oh_frame(wait,{});partition(w.detail);assert(w.detail.at("status").text()=="partial");assert(w.explanations.items().empty());
    auto skip=finding(true,Array{call(0,-1,"Render vsyncId: 7",0,100),
        call(1,0,"RSSurfaceRenderNodeDrawable::OnDraw[app](0, 0, 2, 2) occlusion skip, id:1",10,90)});
    auto s=diagnose_oh_frame(skip,{});partition(s.detail);
    assert(phase(s.detail,"oh_rs_skip_execution").at("exclusive_states_ns").at("running").integer()==80);
    assert(phase(s.detail,"oh_rs_draw_execution").at("exclusive_states_ns").at("running").integer()==20);
    skip["native_frame_work_facts"]["functions"].items()[1]["is_async"]=true;
    assert(phase(diagnose_oh_frame(skip,{}).detail,"oh_rs_draw_execution").at("exclusive_states_ns").at("running").integer()==100);
    auto legacy=ui;legacy["native_frame_work_facts"]=Object{};
    assert(diagnose_oh_frame(legacy,{}).detail.at("status").text()=="facts_not_recorded");
    legacy=ui;legacy["scope"]["platform"]="aosp";assert(diagnose_oh_frame(legacy,{}).detail.null());
    std::uint32_t stop=1;ControlView c;c.cancelled=&stop;
    try {diagnose_oh_frame(ui,c);assert(false);}catch(const std::runtime_error&) {}
    std::cout<<"OH UI/RS stage, node, sender, partition, wait, skip, unknown and cancellation tests passed\n";
}
