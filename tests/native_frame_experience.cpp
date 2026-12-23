#include "unit_frame_experience.h"
#include <cassert>
#include <iostream>

using namespace perfsage;
using namespace perfsage::unit;
using facts::Array;using facts::Object;

facts::Function marker(I start,I end,const char* name,I tid=10) {
    facts::Function call;call.set_start(start);call.set_end(end);call.set_name(name);call.tid=tid;call.closed=true;
    return call;
}

int main() {
    std::uint32_t cancelled=0;ControlView control{&cancelled};
    const Value frames=Array{Object{{"thread_id",I(10)},{"start_ns",I(122000000)},{"end_ns",I(127000000)}}};
    facts::Store store;
    store.functions[10]={marker(100000000,101000000,"ACTION_DOWN"),
        marker(110000000,111000000,"ACTION_MOVE"),marker(120000000,121000000,"ACTION_MOVE"),
        marker(140000000,141000000,"ACTION_MOVE"),marker(150000000,151000000,"ACTION_MOVE")};
    FrameExperienceIndex click(store,control);
    assert(click.classify(frames,122000000,127000000,control).at("code").text()=="click_first_frame");
    auto later=frames;later.items()[0]["start_ns"]=I(152000000);
    assert(click.classify(later,152000000,157000000,control).at("code").text()=="visibility_unverified");
    store.functions[10].insert(store.functions[10].begin()+3,marker(121000000,122000000,"ACTION_UP"));
    FrameExperienceIndex up(store,control);
    assert(up.classify(frames,122000000,127000000,control).at("code").text()=="first_frame_after_event");
    store.functions[10].insert(store.functions[10].begin()+4,marker(123000000,124000000,"FIRST_DRAW_FRAME"));
    FrameExperienceIndex first(store,control);
    assert(first.classify(frames,122000000,127000000,control).at("code").text()=="first_window_draw");
    auto other=frames;other.items()[0]["thread_id"]=I(20);
    assert(first.classify(other,122000000,127000000,control).at("code").text()!="first_window_draw");
    cancelled=1;bool rejected=false;
    try {first.classify(frames,122000000,127000000,control);}catch(const std::runtime_error&){rejected=true;}
    assert(rejected);
    std::cout<<"frame experience same-source/thread priority and cancellation passed\n";
}
