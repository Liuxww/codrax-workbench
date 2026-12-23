#include "../native/oh_object_evidence.h"
#include "../native/oh_trace_semantics.h"
#include "../native/unit_supplementary_explanations.h"
#include <iostream>
#include <stdexcept>
using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;
#define check(v) do {if(!(v))throw std::runtime_error("check failed at "+std::to_string(__LINE__)+": " #v);}while(false)

int main() try {
    auto store=std::make_shared<perfsage::facts::Store>();store->names[10]="ohos.app";store->processes[10]=10;
    store->states[10]={{0,100,1,2,0,1}};
    const auto add=[&](I a,I b,I parent,std::string name){
        perfsage::facts::Function f;f.set_start(a);f.set_end(b);f.parent=parent;f.tid=10;f.pid=10;
        f.set_name(std::move(name));f.closed=true;store->functions[10].push_back(std::move(f));
    };
    add(0,100,-1,"H:CustomNodeUpdate name:Card,id:1113");
    add(1,90,0,"H:JSView: ExecuteRerender");add(2,70,1,"H:GC::Mark");
    add(91,99,0,"H:CustomNode:BuildItem [Card][self:1114][parent:1113][reuseId:pool]");
    SourceSet sources;SourceEntry entry;entry.owner=store;entry.store=store.get();entry.descriptor=Object{{"source_id","s"}};
    sources.entries={entry};Value policy=Object{},budget=Object{};
    auto port=make_scope_queries(sources,policy,budget,{});
    ScopeRequest request;request.tid=10;request.source_index=0;request.profile="calls";request.ranges={{10,0,100}};
    auto e=port->query(request);
    const Value detail=Object{{"name","H:JSView: ExecuteRerender"},{"exclusive_running_ns",21}};
    auto text=oh_function_object_evidence(*e,detail);
    check(text.find("节点 1113")!=text.npos&&text.find("1114")==text.npos);
    check(text.find("Card")!=text.npos&&text.find("GC")==text.npos&&text.size()<768);
    check(text.find("复用")==text.npos&&text.find("冗余")==text.npos);
    check(oh_function_object_evidence(*e,Object{{"name","H:JSView: ExecuteRerender"},{"exclusive_running_ns",20}}).empty());
    auto stale=*e;stale.scope.start_ns=2;check(oh_function_object_evidence(stale,detail).empty());
    stale=*e;stale.oh_objects.reset();check(oh_function_object_evidence(stale,detail).empty());
    check(oh_function_object_evidence(*e,Object{{"name","unrelated"},{"exclusive_running_ns",21}}).empty());
    auto limited=std::make_shared<OhObjectBindings>(*e->oh_objects);limited->status=OhObjectBindings::Status::budget_limited;
    stale=*e;stale.oh_objects=limited;check(oh_function_object_evidence(stale,detail).empty());

    Value finding=Object{{"source_id","s"},{"primary_conclusion",Object{{"root_cause_id","unchanged"}}}};
    const Value reference=Object{{"schema","native-work-function-ref/1"},{"field","native_frame_work_facts.functions"},
        {"source_id","s"},{"thread_id",10},{"id",3},{"start_ns",91},{"end_ns",99}};
    const Value specific=Object{{"root_cause_id","harmony_custom_build"},{"root_cause","original specific title"},
        {"measurement_basis","exclusive_running"},{"impact_duration_ns",8},{"rank",2},
        {"trace_markers",Array{Object{{"source_function_ref",reference}}}}};
    const Value generic=Object{{"root_cause_id","oh_ui_build_execution"},{"measurement_basis","exclusive_running"},
        {"thread_id",10},{"impact_duration_ns",8},{"code_provenance",Object{{"commit","pinned"}}},
        {"investigation_detail",Object{{"references",Array{Object{{"call_id",3},{"start_ns",91},{"end_ns",99}}}}}}};
    Value causes=Array{specific,generic};coalesce_oh_build_explanations(causes,finding,{});
    check(causes.items().size()==1&&causes.items()[0].at("root_cause").text()=="original specific title");
    check(causes.items()[0].at("rank").integer()==2&&causes.items()[0].at("impact_duration_ns").integer()==8);
    check(causes.items()[0].at("code_provenance").at("commit").text()=="pinned");
    check(finding.at("primary_conclusion").at("root_cause_id").text()=="unchanged");
    for(const auto* field:{"thread_id","impact_duration_ns"}) {
        auto different=generic;different[field]=9;causes=Array{specific,different};
        coalesce_oh_build_explanations(causes,finding,{});check(causes.items().size()==2);
    }
    for(const auto* field:{"call_id","start_ns","end_ns"}) {
        auto different=generic;different["investigation_detail"]["references"]=Array{Object{{"call_id",3},{"start_ns",91},{"end_ns",99}}};
        std::get<Array>(different["investigation_detail"]["references"].data)[0][field]=90;
        causes=Array{specific,different};coalesce_oh_build_explanations(causes,finding,{});check(causes.items().size()==2);
    }
    finding["source_id"]="other";causes=Array{specific,generic};coalesce_oh_build_explanations(causes,finding,{});check(causes.items().size()==2);
    finding["source_id"]="s";auto different=generic;different["measurement_basis"]="inclusive_running";
    causes=Array{specific,different};coalesce_oh_build_explanations(causes,finding,{});check(causes.items().size()==2);
    different=generic;different["investigation_detail"]["references"].push(Object{{"call_id",4},{"start_ns",92},{"end_ns",98}});
    causes=Array{specific,different};coalesce_oh_build_explanations(causes,finding,{});check(causes.items().size()==2);
    std::uint32_t cancelled=1;bool caught=false;
    try{coalesce_oh_build_explanations(causes,finding,ControlView{&cancelled});}catch(const std::runtime_error&){caught=true;}check(caught);
    std::cout<<"OH function-only object evidence, conservative build merge and negative identities passed\n";
} catch(const std::exception& error) {std::cerr<<error.what()<<'\n';return 1;}
