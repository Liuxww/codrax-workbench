#include "unit_window_submission.h"
#include <cassert>
#include <iostream>
using namespace perfsage;using namespace perfsage::unit;
using facts::Array;using facts::Object;
facts::Function call(I a,I b,const char* name) {
    facts::Function value;value.set_start(a);value.set_end(b);value.set_name(name);
    value.tid=10;value.pid=100;value.closed=true;return value;
}
int main() {
    std::uint32_t cancelled=0;ControlView control{&cancelled};facts::Store store;
    store.first=100000000;store.last=155000000;
    store.names[10]="com.demo.app";store.processes[10]=100;
    store.functions[10]={call(100000000,110000000,"Choreographer#doFrame 1"),
        call(110000000,130000000,"BeforeFrameWork"),call(150000000,155000000,"Choreographer#doFrame 2")};
    store.states[10]={{100000000,130000000,1,1,0,1},
        {130000000,140000000,1,1,0,3},{140000000,155000000,1,1,0,1}};
    Value frame=Object{{"thread_id",I(10)},{"process_id",I(100)},
        {"start_ns",I(150000000)},{"end_ns",I(155000000)}};
    WindowSubmissionIndex index(store,control);auto scope=index.pre_frame_scope(frame,control);
    assert(std::get<bool>(scope.at("complete").data));
    assert(scope.at("included_start_ns").integer()==110000000);
    assert(scope.at("pre_frame_included_ns").integer()==30000000);
    assert(scope.at("accounted_duration_ns").integer()==35000000);
    assert(scope.at("unattributed_sleep_ns").integer()==10000000);
    auto gap_store=store;
    gap_store.states[10][0].set_end(120000000);
    WindowSubmissionIndex gap_index(gap_store,control);
    const auto gap_scope=gap_index.pre_frame_scope(frame,control);
    assert(!std::get<bool>(gap_scope.at("complete").data));
    assert(gap_scope.at("status").text()=="incomplete");
    assert(gap_scope.at("coverage_gaps").items().size()==1);
    assert(gap_scope.at("coverage_gaps").items()[0].text()=="scheduler_coverage_incomplete");
    assert(gap_scope.at("unknown_ns").integer()==10000000);
    assert(gap_scope.at("accounted_duration_ns").integer()==25000000);
    store.functions[10].erase(store.functions[10].begin());
    WindowSubmissionIndex partial(store,control);scope=partial.pre_frame_scope(frame,control);
    assert(scope.at("status").text()=="incomplete");
    assert(scope.at("accounted_duration_ns").integer()==45000000);
    store.functions[10].insert(store.functions[10].begin(),call(100000000,110000000,"Choreographer#doFrame 1"));
    store.states[10]={{100000000,110000000,1,1,0,1},
        {110000000,150000000,1,1,0,3},{150000000,155000000,1,1,0,1}};
    WindowSubmissionIndex idle(store,control);scope=idle.pre_frame_scope(frame,control);
    assert(scope.at("included_start_ns").integer()==150000000);
    assert(scope.at("accounted_duration_ns").integer()==5000000);
    store.functions[10].push_back(call(110000000,150000000,"monitor contention with owner 200"));
    WindowSubmissionIndex blocked(store,control);scope=blocked.pre_frame_scope(frame,control);
    assert(scope.at("accounted_duration_ns").integer()==45000000);
    assert(scope.at("blocking_ns").integer()==40000000);
    store.functions[10][0].pid=200;
    WindowSubmissionIndex reused(store,control);scope=reused.pre_frame_scope(frame,control);
    assert(scope.at("reason").text()=="previous_frame_process_mismatch");
    assert(scope.at("accounted_duration_ns").integer()==5000000);
    // Thread owner and individual function pid need not be identical. Name
    // classification reuse must keep both existing process associations.
    facts::Store render_store;
    render_store.names[20]="RenderThread";render_store.processes[20]=100;
    auto render_call=call(100000000,110000000,"ordinary");
    render_call.tid=20;render_call.pid=200;
    render_store.functions[20]={render_call};
    WindowSubmissionIndex render_index(render_store,control);
    for(const I pid:{100,200}) {
        frame["process_id"]=pid;
        const auto projected=render_index.project(Array{frame},100000000,155000000,control);
        const auto& ids=projected.at("renderthread_submission").at("thread_ids").items();
        assert(ids.size()==1&&ids[0].integer()==20);
    }
    cancelled=1;bool rejected=false;
    try {blocked.pre_frame_scope(frame,control);}catch(const std::runtime_error&){rejected=true;}
    assert(rejected);std::cout<<"unified frame work, partial boundary, idle, blocking and cancellation passed\n";
}
