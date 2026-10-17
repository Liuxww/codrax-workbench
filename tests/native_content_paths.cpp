#include "unit_content_paths.h"
#include "transaction_identity.h"
#include "unit_presentation.h"
#include <algorithm>
#include <iostream>
#include <stdexcept>
using namespace perfsage;
using namespace perfsage::unit;
using facts::Array;using facts::Object;
namespace {
void require(bool test,const char* message){if(!test)throw std::runtime_error(message);}
void call(facts::Store& s,I tid,I a,I b,const char* name,bool async=false) {
    facts::Function f;f.tid=tid;f.start=a;f.end=b;f.closed=true;f.asynchronous=async;
    f.pid=s.processes.at(tid);f.name=name;f.line=a;s.functions[tid].push_back(std::move(f));
}
Value pair(I a,I b,I sender,I receiver,bool reply=false){return Object{{"start_ns",a},{"end_ns",b},
    {"sender_tid",sender},{"receiver_tid",receiver},{"reply",reply?1:0}};}
facts::Store fixture() {
    facts::Store s;s.names={{100,"com.example.app"},{101,"RenderThread"},{102,"VOutle2-V15"},
        {200,"bridge"},{300,"OS_IPC"},{301,"render_service"},{302,"CompThread_0"},{303,"PresentFence_0"}};
    s.processes={{100,100},{101,100},{102,100},{200,200},{300,300},{301,300},{302,300},{303,300}};
    call(s,100,90,150,"Choreographer#doFrame 42");
    call(s,101,100,148,"DrawFrames 42");
    call(s,101,110,145,"ProducerSurfaceDelegator::QueueBuffer mWindowId: 1");
    call(s,102,151,180,"onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)");
    call(s,102,153,178,"ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2");
    call(s,300,128,131,"H:FlushBuffer name: ShellAssistantAnco_1Surface queueId: 123 sequence: 7");
    call(s,300,168,171,"H:FlushBuffer name: ShellAssistantAnco_2_SurfaceViewSurface queueId: 124 sequence: 8");
    call(s,301,182,183,"H:ReceiveVsync name:rs now:999 vsyncId:44");
    call(s,301,184,185,"H:AcquireBuffer name: first queueId: 123");
    call(s,301,186,187,"H:RsDebug surfaceHandler(id: 1) AcquireBuffer success, acquireTimeStamp = 999, seq = 7.");
    call(s,301,188,189,"H:AcquireBuffer name: second queueId: 124");
    call(s,301,190,191,"H:RsDebug surfaceHandler(id: 2) AcquireBuffer success, acquireTimeStamp = 999, seq = 8.");
    call(s,302,200,240,"H:ProcessComposerFrame screenId:0");
    call(s,302,201,202,"H:CommitLayers rate:90,now:999,vsyncId:44,size:2,Names:ShellAssistantAnco_1Surface,zorder: 1,ShellAssistantAnco_2_SurfaceViewSurface,zorder: 0,");
    call(s,302,220,221,"H:PresentFence_0 5",true);
    call(s,303,222,250,"H:Waiting for PresentFence_0 5");
    s.metadata["binder_pairs"]=Object{{"pairs",Array{
        pair(112,114,101,200),pair(120,122,200,300),pair(132,134,300,200,true),pair(140,142,200,101,true),
        pair(155,157,102,200),pair(160,162,200,300),pair(172,174,300,200,true),pair(176,177,200,102,true)}}};
    for(auto& group:s.functions)std::stable_sort(group.second.begin(),group.second.end(),
        [](const auto& a,const auto& b){return a.start<b.start;});
    return s;
}
void reverse_paths() {
    auto s=fixture();ContentPathIndex index(s,{});
    const auto paths=index.reverse_fence(210,251,150,"com.example.app",{});
    require(paths.size()==2,"mixed batch must retain both producers");
    require(paths[0].application_tid==100&&paths[0].tid==101,"UI must link exact DrawFrames identity back to main");
    require(paths[1].tid==102&&paths[1].application_tid==0,"independent producer must not manufacture main or RenderThread");
    require(paths[1].evidence.at("path").text()=="surfaceview_blast","BLAST path must be explicit");
    require(paths[1].evidence.at("buffer_sequence").integer()==8,"buffer identity must be retained");
    require(paths[1].evidence.at("edges").items().size()==2,"guest bridge must retain both Binder requests");
    require(index.reverse_fence(210,251,150,"unrelated.app",{}).empty(),"another window must not clear this target");
    require(index.reverse_fence(210,251,150,"应用显示名",{},nullptr,{100}).size()==2,"unique selected-frame process resolves a display-name alias");
    require(index.reverse_fence(210,251,150,"应用显示名",{},nullptr,{999}).empty(),"foreign process is not an alias");
    require(index.reverse_fence(210,251,150,"应用显示名",{},nullptr,{100,999}).empty(),"ambiguous selected processes cannot bypass ownership");
    require(index.reverse_fence(210,251,150,"unrelated.app",{},nullptr,{100}).empty(),"an explicit foreign package cannot be treated as a display alias");
    require(index.reverse_fence(210,251,20,"com.example.app",{}).empty(),"bounded context must not reach earlier work");
    require(index.reverse_fence(250,251,150,"com.example.app",{}).empty(),"fence end is exclusive");
    // One task can submit multiple targets. Preserve both associations while
    // the scope composer reuses the one producer investigation.
    auto multi=fixture();
    multi.functions[300][0].start=165;multi.functions[300][0].end=166;
    ContentPathIndex multi_index(multi,{});
    const auto targets=multi_index.reverse_fence(210,251,150,"com.example.app",{});
    require(targets.size()==2&&targets[0].tid==102&&targets[1].tid==102,
        "one task's distinct target buffers must not be discarded");
}
void missing_and_reused_evidence() {
    auto s=fixture();auto& pairs=s.metadata["binder_pairs"]["pairs"].items();pairs.pop_back();
    ContentPathIndex missing_reply(s,{});
    require(missing_reply.reverse_fence(210,251,150,"com.example.app",{}).size()==1,"missing service end cannot become a deterministic bridge");
    s=fixture();s.functions[301].back().name="H:AcquireBuffer success acquireTimeStamp = 999, seq = 999.";
    ContentPathIndex wrong_sequence(s,{});
    require(wrong_sequence.reverse_fence(210,251,150,"com.example.app",{}).size()==1,"wrong seq cannot use a nearest Flush");
    s=fixture();s.functions[301].back().name="H:AcquireBuffer success acquireTimeStamp = 1000, seq = 8.";
    ContentPathIndex wrong_cycle(s,{});
    require(wrong_cycle.reverse_fence(210,251,150,"com.example.app",{}).size()==1,"next cycle must not leak into prior batch");
    s=fixture();s.functions[100][0].name="Choreographer#doFrame 43";
    ContentPathIndex wrong_frame(s,{});
    require(wrong_frame.reverse_fence(210,251,150,"com.example.app",{})[0].application_tid==0,"missing main identity must stay unresolved");
}
void radar_and_cancellation() {
    TargetSupplyEvidence missing;
    require(!application_supply_missing(missing),"missing facts are not negative supply evidence");
    missing={true,true,true,100,201,200,0};
    require(application_supply_missing(missing),"complete target demand, producer coverage and opportunity allow supply absence");
    missing.target_resolved=false;
    require(!application_supply_missing(missing),"unresolved target cannot imply application-wide supply loss");
    missing.target_resolved=true;missing.producer_coverage_complete=false;
    require(!application_supply_missing(missing),"unobserved producer branches cannot be counted as zero supply");
    missing.producer_coverage_complete=true;
    missing.target_submissions_before_deadline=1;
    require(!application_supply_missing(missing),"submitted content belongs to downstream investigation");
    missing.target_submissions_before_deadline=-1;
    require(!application_supply_missing(missing),"unknown is not zero submissions");
    missing.target_submissions_before_deadline=0;missing.update_required=false;
    require(!application_supply_missing(missing),"static or paused content does not imply supply loss");
    missing.update_required=true;missing.observed_end_ns=200;
    require(!application_supply_missing(missing),"half-open observation must cover deadline endpoint");
    auto s=fixture();ContentPathIndex index(s,{});auto observed=index.observe(100,90,200,{});
    require(observed.at("classification_id").text()==content_presented_id,"platforms must share classification ID");
    require(observed.at("paths").items().size()==1,"ordinary RenderThread work must not be independent");
    require(observed.at("visual_jank_disposition").text()=="unresolved","Queue cannot prove visible timely content");
    require(index.observe(999,90,200,{}).at("paths").items().empty(),"same time in another process is not ownership");
    require(index.observe(100,153,153,{}).at("paths").items().empty(),"empty half-open interval");
    auto main_callback=fixture();main_callback.functions[100].clear();
    call(main_callback,100,151,180,"onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)");
    call(main_callback,100,153,178,"queueBuffer");
    ContentPathIndex main_index(main_callback,{});
    require(main_index.observe(100,151,180,{}).at("paths").items().size()==1,
        "main-thread SurfaceView is not another independent path");
    std::uint32_t cancelled=1;bool rejected=false;
    try{index.observe(100,90,200,{&cancelled,1});}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"query cancellation must propagate");rejected=false;
    try{ContentPathIndex cancelled_build(s,{&cancelled,1});}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"build cancellation must propagate");
}
void native_window_and_envelopes() {
    auto s=fixture();
    s.functions[100].clear();s.functions[101][0].name="unrelatedWork";
    s.functions[101][1].name="H:[a,b,c]#NativeWindowFlushBuffer|I62|custom=value";
    // Real synchronous IPC provides the identity. No OH UI task or Android
    // DrawFrames/doFrame is invented when only a NativeWindow submit is known.
    for(auto& thread:s.functions)for(auto& row:thread.second)
        if(row.name.rfind("H:",0)==0&&row.name.find("H:[")!=0)
            row.name="H:[a,b,c]#"+row.name.substr(2)+"|I62|custom=hello";
    ContentPathIndex index(s,{});
    const auto paths=index.reverse_fence(210,251,150,"com.example.app",{});
    require(paths.size()==2,"HiTrace envelopes must retain queue/cycle/Binder associations");
    require(paths[0].evidence.at("path").text()=="oh_native_window","NativeWindow endpoint must reach common producer investigation");
    require(paths[0].application_tid==0&&paths[0].start_ns==110,"no fake OH UI frame");
    require(paths[0].evidence.at("submission_witness").text()=="consumer_acquired","positive submission witness is actual consumption");
    require(!std::get<bool>(paths[0].evidence.at("presentation_claim").data),"consumption is not presentation");
    require(index.observe(100,90,200,{}).at("paths").items().size()==1,
        "NativeWindow call alone does not prove successful independent submission");
    s.functions[101][1].name="H:[a,b,c]#ordinary|I62|custom=NativeWindowFlushBuffer";
    ContentPathIndex custom(s,{});
    require(custom.reverse_fence(210,251,150,"com.example.app",{}).size()==1,"custom metadata cannot fabricate a producer");
    s.functions[101][1].name="H:[broken]#NativeWindowFlushBuffer|I62";
    ContentPathIndex corrupt(s,{});
    require(corrupt.reverse_fence(210,251,150,"com.example.app",{}).size()==1,"invalid envelope is unknown");
}
void egl_submission_not_nearest_draw() {
    auto s=fixture();s.functions[102].clear();
    call(s,102,145,150,"onDrawFrame");
    call(s,102,151,180,"eglSwapBuffers");
    call(s,102,153,178,"queueBuffer");
    ContentPathIndex index(s,{});const auto paths=index.observe(100,90,200,{}).at("paths").items();
    require(paths.size()==1&&paths[0].at("path").text()=="native_egl","EGL subtree selects real non-main producer");
    require(paths[0].at("task").at("start_ns").integer()==151,"preceding onDrawFrame is not an enclosing task");
    require(paths[0].at("description").text().find("GLSurfaceView")==std::string::npos,"generic EGL cannot prove GLSurfaceView");
    s.functions[102][1].name="ordinaryWork";
    ContentPathIndex unrelated(s,{});
    require(unrelated.observe(100,90,200,{}).at("paths").items().empty(),"nearby draw alone is insufficient");
    s=fixture();s.functions[101][1].name="eglSwapBuffers";
    call(s,101,120,130,"queueBuffer");
    ContentPathIndex hwui(s,{});
    require(hwui.observe(100,90,200,{}).at("paths").items().size()==1,"HWUI enclosing DrawFrames must not become independent EGL");
}
void rs_transaction_dispositions() {
    RsTransactionSelection result;
    require(rs_transaction_selection("H:[a,b,c]#RSMainThread::ProcessCommandUni [100,18446744073709551615] cache (100,2) cache [200,3] skip to[100,4]|I62|custom=[999,8]",result),
        "source grammar must handle native/emulator cache and full unsigned index");
    require(result.selected.size()==1&&result.selected[0].second==UINT64_MAX,"selected index must not narrow to int64");
    require(result.deferred.size()==2&&result.index_skip.size()==1,"cache/skip must remain separate evidence");
    for(const auto* suffix:{" [100,1] [100,1]"," [100,1] cache [100,1]"," [100,1] [bad]",
        " [100,1] ignored"," [100,18446744073709551616]"," [2147483648,1]"," cache (100,2]"}) {
        RsTransactionSelection untouched;untouched.selected.push_back({9,9});
        require(!rs_transaction_selection(std::string("RSMainThread::ProcessCommandUni")+suffix,untouched),"malformed batches must fail atomically");
        require(untouched.selected.size()==1&&untouched.selected[0].first==9,"failed parse must not partially publish identities");
    }
    RsTransactionSelection invalid;
    require(!rs_transaction_selection("H:[bad]#RSMainThread::ProcessCommandUni [100,1]",invalid),"bad chain cannot supply identities");
    auto s=fixture();ContentPathIndex index(s,{});
    require(index.reverse_fence(210,251,150,"com.example",{}).empty(),"application prefix is not exact package ownership");
}
void node_and_display_evidence() {
    auto s=fixture();
    s.functions[301][2].name="H:RsDebug surfaceHandler(id: 18446744073709551615) AcquireBuffer success, parentNodeId=1, acquireTimeStamp = 999, seq = 7.";
    s.names[304]="RSUniRenderThre";s.processes[304]=300;
    call(s,304,191,199,"H:Render vsyncId:44");
    call(s,304,192,198,"H:RSSurfaceRenderNodeDrawable::OnDraw[ShellAssistantAnco_1Surface](0, 0, 1, 1), id:18446744073709551615, alpha:[1.0]");
    ContentPathIndex index(s,{});const auto paths=index.reverse_fence(210,251,150,"com.example.app",{});
    require(paths[0].evidence.at("consumer_node").at("node_id").text()=="18446744073709551615","node identity must not truncate to signed 64 bits");
    require(paths[0].evidence.at("consumer_node").at("render_work").items().size()==1,"same node and RS cycle select render work");
    s.functions[304][0].name="H:Render vsyncId:45";
    ContentPathIndex next(s,{});
    require(next.reverse_fence(210,251,150,"com.example.app",{})[0].evidence.at("consumer_node").at("render_work").null(),"other cycle is not node work for this buffer");
    facts::Store timeline;timeline.first=0;timeline.last=100;
    timeline.metadata["process_names"]=Object{{"300","/system/bin/surfaceflinger"}};
    timeline.metadata["frame_timeline_clock"]="perfetto_trace_time";
    timeline.metadata["frame_timeline"]=Array{};
    timeline.append_event("frame_timeline",Object{{"id",1},{"actual",true},{"pid",100},{"upid",1},
        {"surface_token",42},{"display_token",99},{"start_ns",10},{"end_ns",30},{"layer_name","target"},
        {"present_type","On-time Present"},{"prediction_type","Valid Prediction"}});
    timeline.append_event("frame_timeline",Object{{"id",2},{"actual",true},{"pid",300},{"upid",2},
        {"surface_token",0},{"display_token",99},{"start_ns",25},{"end_ns",50},{"layer_name",""},
        {"present_type","Late Present"},{"prediction_type","Valid Prediction"}});
    FramePresentationIndex display(timeline,{});const auto row=display.validate(100,42,10,20,{}).at("layers").items()[0];
    require(row.at("present_ns").integer()==50&&row.at("app_ready_ns").integer()==30,"application completion is not physical presentation");
    require(row.at("timeliness").text()=="late"&&row.at("visual_jank_disposition").text()=="unresolved","upstream lateness does not invent operation target visibility");
    std::uint32_t cancelled=1;bool stopped=false;
    try{display.validate(100,42,10,20,{&cancelled,1});}catch(const std::runtime_error&){stopped=true;}
    require(stopped,"presentation cancellation must propagate");
}
}
void submission_summaries() {
    auto s=fixture();
    // Two QueueBuffer calls in ONE enclosing callback are two submissions.
    s.functions[102][1].end=160;
    call(s,102,170,175,"ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2");
    ContentPathIndex index(s,{});
    const auto observed=index.observe(100,153,175,{});
    const auto& summaries=observed.at("submission_summaries").items();
    require(summaries.size()==1,"one producer/path must produce one range conclusion");
    require(summaries[0].at("submitted_frame_count").integer()==2,"count submissions, not callback tasks");
    require(summaries[0].at("root_cause").text().find("未丢帧")==std::string::npos,"submission alone is not no-drop proof");
    Array aliases=observed.at("paths").items();
    auto linked=aliases[0];linked["present_fence"]=Object{{"thread_id",303},{"start_ns",222},{"end_ns",250}};
    aliases.push_back(linked);
    const auto merged=summarize_content_submissions(Value(aliases),153,175,{});
    require(merged.items()[0].at("submitted_frame_count").integer()==2,"forward/reverse aliases must not double count");
    require(merged.items()[0].at("fence_linked_frame_count").integer()==1,"retain Fence association separately");
    require(!std::get<bool>(merged.items()[0].at("presentation_claim").data),"Fence batch is not timely per-buffer presentation");
    require(summarize_content_submissions(Value(aliases),154,170,{}).items().empty(),"half-open bounds exclude earlier and end-point submissions");
    auto other=aliases[0];other["producer"]["thread_id"]=103;other["producer_tid"]=103;
    aliases.push_back(other);
    require(summarize_content_submissions(Value(aliases),153,175,{}).items().size()==2,"different producer threads cannot be merged");
    std::uint32_t cancelled=1;ControlView control;control.cancelled=&cancelled;bool rejected=false;
    try{summarize_content_submissions(Value(aliases),153,175,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"summary must honor cancellation");
}
int main(){reverse_paths();missing_and_reused_evidence();radar_and_cancellation();native_window_and_envelopes();egl_submission_not_nearest_draw();rs_transaction_dispositions();node_and_display_evidence();submission_summaries();
    std::cout<<"content paths: dual producer, Binder, identity, bounds, missing evidence and cancellation passed\n";}
