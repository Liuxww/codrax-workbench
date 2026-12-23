#include "../native/oh_trace_semantics.h"
#include "../native/analysis_core.h"
#include "../native/unit_json.h"
#include <cassert>
#include <fstream>
#include <iostream>
#include <numeric>
#include <iterator>
using namespace perfsage::unit;
using perfsage::facts::Array;
using perfsage::facts::Object;
#undef assert
#define assert(value) do { if(!(value))throw std::runtime_error(std::string("check failed at line ")+std::to_string(__LINE__)+": "+#value); } while(false)

namespace {
const char* kind(OhObjectKind k) {
    static const char* names[]={"build","recycle","update","measure","layout","render"};
    return names[int(k)];
}
Value diagnostic(const ScopeEvidence& evidence) {
    if(!evidence.oh_objects)return Object{{"status","not_applicable"}};
    const auto& b=*evidence.oh_objects;Array objects,calls;
    for(const auto& o:b.objects)objects.emplace_back(Object{
        {"kind",kind(o.identity.kind)},{"node_id",o.identity.node_id},
        {"parent_id",o.identity.parent_id},{"page_id",o.identity.page_id},
        {"frame_round",o.identity.frame_round},{"reuse_id",o.identity.reuse_id},
        {"component",o.identity.component},{"source_call",o.source_call},
        {"start_ns",o.start_ns},{"end_ns",o.end_ns}});
    for(const auto& c:b.calls)calls.emplace_back(Object{
        {"source_call",c.source_call},{"query_index",c.query_index},
        {"start_ns",c.start_ns},{"end_ns",c.end_ns},
        {"exclusive_running_ns",c.exclusive_running_ns},{"object",I(c.object)}});
    return Object{{"status",b.status==OhObjectBindings::Status::complete?"complete":"limited"},
        {"source_index",I(b.source_index)},{"thread_id",b.tid},
        {"start_ns",b.start_ns},{"end_ns",b.end_ns},{"bound_running_ns",b.bound_running_ns},
        {"objects",std::move(objects)},{"calls",std::move(calls)}};
}
std::shared_ptr<perfsage::facts::Store> example() {
    auto s=std::make_shared<perfsage::facts::Store>();s->names[10]="ohos.app";s->processes[10]=10;
    s->states[10]={{0,100,1,2,0,1}};
    const auto add=[&](I a,I b,I parent,std::string name) {
        perfsage::facts::Function f;f.set_start(a);f.set_end(b);f.parent=parent;f.tid=10;f.pid=10;
        f.set_name(std::move(name));f.closed=true;s->functions[10].push_back(std::move(f));
    };
    add(0,100,-1,"H:CustomNodeUpdate name:Card,id:1113");
    add(1,90,0,"H:JSView: ExecuteRerender");
    add(2,70,1,"H:GC::Mark");
    add(91,99,0,"H:CustomNode:BuildItem [Card][self:1114][parent:1113][frameRound:0][reuseId:pool]");
    return s;
}
std::shared_ptr<const ScopeEvidence> query(const std::shared_ptr<perfsage::facts::Store>& store,
        std::vector<ThreadRange> ranges,SourceSet& sources,std::unique_ptr<ScopeQueryPort>& port) {
    SourceEntry entry;entry.owner=store;entry.store=store.get();entry.descriptor=Object{{"source_id","test"}};
    sources.entries={entry};Value policy=Object{},budget=Object{};
    port=make_scope_queries(sources,policy,budget,{});
    ScopeRequest r;r.tid=ranges.front().tid;r.source_index=0;r.profile="calls";r.ranges=std::move(ranges);
    return port->query(r);
}
void checks() {
    OhObjectIdentity o;
    assert(decode_oh_object("H:CustomNode:BuildItem [Card][self:1][parent:0][frameRound:2][reuseId:-1]",o)==OhParseStatus::object);
    assert(o.node_id==1&&o.frame_round==2&&o.reuse_id=="-1");
    assert(decode_oh_object("H:CustomNode:BuildRecycle [Card][self:1][parent:0][reuseId:pool]",o)==OhParseStatus::object);
    assert(o.kind==OhObjectKind::recycle&&o.reuse_id=="pool");
    assert(decode_oh_object("H:FrameNode[Text][id:2][parentId:-1]::RenderTask",o)==OhParseStatus::object);
    assert(o.kind==OhObjectKind::render&&o.node_id==2&&o.parent_id==-1);
    assert(decode_oh_object("H:[a,b,c]#CustomNodeUpdate name:卡片,id:9|I01",o)==OhParseStatus::object);
    assert(o.component=="卡片"&&o.node_id==9);
    for(const auto& n:{"H:CustomNodeUpdate name:A,id:1,id:2","H:CustomNodeUpdate name:A,id:-1",
        "H:CustomNodeUpdate name:A,id:2147483648","H:CustomNode:BuildItem [A][self:1][self:2]",
        "H:CreateTaskMeasure[Text][self:1][pageId:x]"})
        assert(decode_oh_object(n,o)==OhParseStatus::invalid);
    assert(decode_oh_object("H:CustomNodeUpdateLike name:A,id:1",o)==OhParseStatus::unrelated);
    assert(decode_oh_object("H:CreateTaskMeasure[Text][self:1][parent:0][layoutConstraint:[[a][b]]][pageId:3]",o)==OhParseStatus::object);
    assert(o.kind==OhObjectKind::measure&&o.page_id==3);
    assert(decode_oh_object("H:CreateTaskLayout[Text][self:2][pageId:-1]",o)==OhParseStatus::object);
    auto store=example();SourceSet sources;std::unique_ptr<ScopeQueryPort> port;
    auto e=query(store,{{10,0,100}},sources,port);assert(e&&e->oh_objects);
    const auto& bound=*e->oh_objects;assert(bound.status==OhObjectBindings::Status::complete);
    assert(bound.matches(*e));auto altered=*e;altered.scope.tid=20;assert(!bound.matches(altered));
    altered=*e;altered.calls={};assert(!bound.matches(altered));
    assert(bound.objects.size()==2&&bound.calls.size()==4&&bound.bound_running_ns==100);
    assert(bound.calls[2].exclusive_running_ns==68); // GC stays an independent measured call.
    assert(bound.objects[bound.calls[2].object].identity.node_id==1113);
    assert(bound.objects[bound.calls[3].object].identity.node_id==1114);
    const auto value=diagnostic(*e).json();
    store.reset();sources.entries.clear();port.reset(); // Labels do not borrow/pin a Store.
    assert(diagnostic(*e).json()==value);
    store=example();e=query(store,{{10,0,40},{10,60,100}},sources,port);
    assert(e->oh_objects->bound_running_ns==80);
    I work=0;for(const auto& row:e->oh_objects->calls)work+=row.exclusive_running_ns;
    assert(work==80); // Same source call in disjoint fragments is not deduped away.
    store=example();
    store->functions[10][3].set_name(store->functions[10][0].name());
    e=query(store,{{10,0,100}},sources,port);
    assert(e->oh_objects->objects.size()==2);
    assert(e->oh_objects->objects[0].identity.node_id==e->oh_objects->objects[1].identity.node_id);
    assert(e->oh_objects->objects[0].source_call!=e->oh_objects->objects[1].source_call);
    assert(e->oh_objects->calls[0].object!=e->oh_objects->calls[3].object);
    // Equal raw labels and node IDs never merge separate recorded marker calls.
    store=example();store->functions[10][0].set_name("H:CustomNodeUpdate name:Card,id:bad");
    e=query(store,{{10,0,100}},sources,port);assert(e->oh_objects);
    assert(e->oh_objects->calls.size()==1&&e->oh_objects->objects[0].identity.node_id==1114);
    store=example();store->functions[10][0].asynchronous=true;
    e=query(store,{{10,0,100}},sources,port);
    assert(e->oh_objects->calls.size()==1); // No async-to-sync inheritance.
    store=example();store->states[10]={{0,10,1,2,0,1},{30,100,3,4,0,1}};
    e=query(store,{{10,0,100}},sources,port);assert(e->oh_objects->bound_running_ns==80);
    store=example();store->functions[10][0].set_name("business");store->functions[10][3].set_name("more business");
    e=query(store,{{10,0,100}},sources,port);assert(!e->oh_objects);
    store=example();store->functions[10][1].parent=1;
    bool invalid_parent=false;
    try{e=query(store,{{10,0,100}},sources,port);}catch(const std::runtime_error&){invalid_parent=true;}
    assert(invalid_parent); // Existing source registration rejects self-parent cycles first.
    // Budget and cancellation are explicit, never partial confident bindings.
    ScopeEvidence limited;limited.scope.tid=10;std::vector<I> keys((OhObjectBindings::max_calls+1)*2),cs((OhObjectBindings::max_calls+1)*9);
    std::string name="H:CustomNodeUpdate name:A,id:1";limited.names={&name,1};
    limited.calls={cs.data(),cs.size()};limited.source_calls={keys.data(),keys.size()};
    assert(bind_oh_objects(*store,limited,{},{})->status==OhObjectBindings::Status::budget_limited);
    store=example();store->functions[10].clear();store->states[10]={{0,2000,1,2,0,1}};
    for(I i=0;i<I(OhObjectBindings::max_objects)+1;++i) {
        perfsage::facts::Function f;f.set_start(i);f.set_end(i+1);f.tid=10;f.pid=10;f.closed=true;
        f.set_name("H:CustomNodeUpdate name:Card,id:"+std::to_string(i));store->functions[10].push_back(std::move(f));
    }
    e=query(store,{{10,0,2000}},sources,port);
    assert(e->oh_objects->status==OhObjectBindings::Status::budget_limited);
    assert(e->oh_objects->objects.empty()&&e->oh_objects->calls.empty());
    std::uint32_t cancelled=1;bool caught=false;
    try{bind_oh_objects(*store,limited,{},ControlView{&cancelled});}catch(const std::runtime_error&){caught=true;}
    assert(caught);
}
}
int main(int argc,char** argv) try {
    if(argc==4) {
        auto store=std::make_shared<perfsage::facts::Store>(perfsage::facts::Store::load(argv[1]));
        std::ifstream input(argv[2]);
        auto requests=parse_json(std::string(std::istreambuf_iterator<char>(input),{}));Array rows;
        for(const auto& r:requests.items()) {
            SourceSet sources;std::unique_ptr<ScopeQueryPort> port;
            auto e=query(store,{{r.at("thread_id").integer(),r.at("start_ns").integer(),r.at("end_ns").integer()}},sources,port);
            rows.push_back(Object{{"vsync_id",r.at("vsync_id")},{"bindings",diagnostic(*e)}});
        }
        std::ofstream(argv[3])<<Value(std::move(rows)).json();return 0;
    }
    checks();std::cout<<"OH exact-object binding, exclusive-work conservation, ownership, bounds and cancellation passed\n";
} catch(const std::exception& error) {
    std::cerr<<error.what()<<std::endl;return 1;
}
