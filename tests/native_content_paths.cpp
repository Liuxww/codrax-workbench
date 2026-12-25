#include "unit_content_paths.h"
#include "transaction_identity.h"
#include "unit_presentation.h"
#include "unit_presentation_ledger.h"
#include <algorithm>
#include <iostream>
#include <stdexcept>
using namespace perfsage;
using namespace perfsage::unit;
using facts::Array;using facts::Object;
namespace {
constexpr I us=1000; // Fixture call and Binder pair inputs are in microseconds.
void require(bool test,const char* message){if(!test)throw std::runtime_error(message);}
void call(facts::Store& s,I tid,I a_us,I b_us,const char* name,bool async=false) {
    facts::Function f;f.tid=tid;f.set_start(a_us*us);f.set_end(b_us*us);f.closed=true;f.asynchronous=async;
    f.pid=s.processes.at(tid);f.set_name(name);f.line=a_us;s.functions[tid].push_back(std::move(f));
}
Value pair(I a_us,I b_us,I sender,I receiver,bool reply=false){return Object{{"start_ns",a_us*us},{"end_ns",b_us*us},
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
        [](const auto& a,const auto& b){return a.start()<b.start();});
    return s;
}
void request_vsync_candidates() {
    const std::vector<std::pair<std::string,bool>> rows={
        {"RequestNextVSync",true},{"requestnextvsync",true},{"REQUESTNEXTVSYNC(42)",true},
        {"H:RS::RequestNextVSync 42",true},{"x#ReQuEsTnExTvSyNc",true},
        {"x RequestNextVSync",true},{"x\tRequestNextVSync",true},
        {"XRequestNextVSync",false},{"RequestNextVSyncExtra",false},
        {"RequestNextVSync_",false},{"RequestNextVSync42",false},
        {"ordinaryFunction",false},{"",false},{std::string("\xFF")+"#RequestNextVSync",true}};
    for(const auto& row:rows) {
        auto s=fixture();s.functions[300][0].set_name(row.first);
        ContentPathIndex index(s,{});
        const auto paths=index.request_vsync_paths(90*us,180*us,{});
        require(!paths.items().empty()==row.second,"request candidate guard must preserve regex boundaries and case");
        if(row.second)require(paths.items()[0].at("presentation_claim").integer()==0,
            "request recognition cannot establish presentation");
        std::uint32_t cancelled=1;bool stopped=false;
        try{index.request_vsync_paths(90*us,180*us,{&cancelled,1});}catch(const std::runtime_error&){stopped=true;}
        // A nonempty request walk must retain its original cancellation check.
        if(row.second)require(stopped,"request query must honor cancellation");
    }
}
void reverse_paths() {
    auto s=fixture();ContentPathIndex index(s,{});
    const auto paths=index.reverse_fence(210*us,251*us,150*us,"com.example.app",{});
    require(paths.size()==2,"mixed batch must retain both producers");
    require(paths[0].application_tid==100&&paths[0].tid==101,"UI must link exact DrawFrames identity back to main");
    require(paths[1].tid==102&&paths[1].application_tid==0,"independent producer must not manufacture main or RenderThread");
    require(paths[1].evidence.at("path").text()=="surfaceview_blast","BLAST path must be explicit");
    require(paths[1].evidence.at("buffer_sequence").integer()==8,"buffer identity must be retained");
    require(paths[1].evidence.at("edges").items().size()==2,"guest bridge must retain both Binder requests");
    require(index.reverse_fence(210*us,251*us,150*us,"unrelated.app",{}).empty(),"another window must not clear this target");
    require(index.reverse_fence(210*us,251*us,150*us,"应用显示名",{},nullptr,{100}).size()==2,"unique selected-frame process resolves a display-name alias");
    require(index.reverse_fence(210*us,251*us,150*us,"应用显示名",{},nullptr,{999}).empty(),"foreign process is not an alias");
    require(index.reverse_fence(210*us,251*us,150*us,"应用显示名",{},nullptr,{100,999}).empty(),"ambiguous selected processes cannot bypass ownership");
    require(index.reverse_fence(210*us,251*us,150*us,"unrelated.app",{},nullptr,{100}).empty(),"an explicit foreign package cannot be treated as a display alias");
    require(index.reverse_fence(210*us,251*us,20*us,"com.example.app",{}).empty(),"bounded context must not reach earlier work");
    require(index.reverse_fence(250*us,251*us,150*us,"com.example.app",{}).empty(),"fence end is exclusive");
    // One task can submit multiple targets. Preserve both associations while
    // the scope composer reuses the one producer investigation.
    auto multi=fixture();
    multi.functions[300][0].set_start(165*us);multi.functions[300][0].set_end(166*us);
    ContentPathIndex multi_index(multi,{});
    const auto targets=multi_index.reverse_fence(210*us,251*us,150*us,"com.example.app",{});
    require(targets.size()==2&&targets[0].tid==102&&targets[1].tid==102,
        "one task's distinct target buffers must not be discarded");
}
void missing_and_reused_evidence() {
    auto s=fixture();auto& pairs=s.metadata["binder_pairs"]["pairs"].items();pairs.pop_back();
    ContentPathIndex missing_reply(s,{});
    require(missing_reply.reverse_fence(210*us,251*us,150*us,"com.example.app",{}).size()==1,"missing service end cannot become a deterministic bridge");
    s=fixture();s.functions[301].back().set_name("H:AcquireBuffer success acquireTimeStamp = 999, seq = 999.");
    ContentPathIndex wrong_sequence(s,{});
    require(wrong_sequence.reverse_fence(210*us,251*us,150*us,"com.example.app",{}).size()==1,"wrong seq cannot use a nearest Flush");
    s=fixture();s.functions[301].back().set_name("H:AcquireBuffer success acquireTimeStamp = 1000, seq = 8.");
    ContentPathIndex wrong_cycle(s,{});
    require(wrong_cycle.reverse_fence(210*us,251*us,150*us,"com.example.app",{}).size()==1,"next cycle must not leak into prior batch");
    s=fixture();s.functions[100][0].set_name("Choreographer#doFrame 43");
    ContentPathIndex wrong_frame(s,{});
    require(wrong_frame.reverse_fence(210*us,251*us,150*us,"com.example.app",{})[0].application_tid==0,"missing main identity must stay unresolved");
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
    auto s=fixture();ContentPathIndex index(s,{});auto observed=index.observe(100,90*us,200*us,{});
    require(observed.at("classification_id").text()==content_presented_id,"platforms must share classification ID");
    require(observed.at("paths").items().size()==1,"ordinary RenderThread work must not be independent");
    require(observed.at("visual_jank_disposition").text()=="unresolved","Queue cannot prove visible timely content");
    require(index.observe(999,90*us,200*us,{}).at("paths").items().empty(),"same time in another process is not ownership");
    require(index.observe(100,153*us,153*us,{}).at("paths").items().empty(),"empty half-open interval");
    auto main_callback=fixture();main_callback.functions[100].clear();
    call(main_callback,100,151,180,"onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)");
    call(main_callback,100,153,178,"queueBuffer");
    ContentPathIndex main_index(main_callback,{});
    require(main_index.observe(100,151*us,180*us,{}).at("paths").items().size()==1,
        "main-thread SurfaceView is not another independent path");
    std::uint32_t cancelled=1;bool rejected=false;
    try{index.observe(100,90*us,200*us,{&cancelled,1});}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"query cancellation must propagate");rejected=false;
    try{ContentPathIndex cancelled_build(s,{&cancelled,1});}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"build cancellation must propagate");
}
void native_window_and_envelopes() {
    auto s=fixture();
    s.functions[100].clear();s.functions[101][0].set_name("unrelatedWork");
    s.functions[101][1].set_name("H:[a,b,c]#NativeWindowFlushBuffer|I62|custom=value");
    // Real synchronous IPC provides the identity. No OH UI task or Android
    // DrawFrames/doFrame is invented when only a NativeWindow submit is known.
    for(auto& thread:s.functions)for(auto& row:thread.second)
        if(row.name().rfind("H:",0)==0&&row.name().find("H:[")!=0)
            row.set_name("H:[a,b,c]#"+row.name().substr(2)+"|I62|custom=hello");
    ContentPathIndex index(s,{});
    const auto paths=index.reverse_fence(210*us,251*us,150*us,"com.example.app",{});
    require(paths.size()==2,"HiTrace envelopes must retain queue/cycle/Binder associations");
    require(paths[0].evidence.at("path").text()=="oh_native_window","NativeWindow endpoint must reach common producer investigation");
    require(paths[0].application_tid==0&&paths[0].start_ns==110*us,"no fake OH UI frame");
    require(paths[0].evidence.at("submission_witness").text()=="consumer_acquired","positive submission witness is actual consumption");
    require(!std::get<bool>(paths[0].evidence.at("presentation_claim").data),"consumption is not presentation");
    require(index.observe(100,90*us,200*us,{}).at("paths").items().size()==1,
        "NativeWindow call alone does not prove successful independent submission");
    s.functions[101][1].set_name("H:[a,b,c]#ordinary|I62|custom=NativeWindowFlushBuffer");
    ContentPathIndex custom(s,{});
    require(custom.reverse_fence(210*us,251*us,150*us,"com.example.app",{}).size()==1,"custom metadata cannot fabricate a producer");
    s.functions[101][1].set_name("H:[broken]#NativeWindowFlushBuffer|I62");
    ContentPathIndex corrupt(s,{});
    require(corrupt.reverse_fence(210*us,251*us,150*us,"com.example.app",{}).size()==1,"invalid envelope is unknown");
}
void egl_submission_not_nearest_draw() {
    auto s=fixture();s.functions[102].clear();
    call(s,102,145,150,"onDrawFrame");
    call(s,102,151,180,"eglSwapBuffers");
    call(s,102,153,178,"queueBuffer");
    ContentPathIndex index(s,{});const auto paths=index.observe(100,90*us,200*us,{}).at("paths").items();
    require(paths.size()==1&&paths[0].at("path").text()=="native_egl","EGL subtree selects real non-main producer");
    require(paths[0].at("task").at("start_ns").integer()==151*us,"preceding onDrawFrame is not an enclosing task");
    require(paths[0].at("description").text().find("GLSurfaceView")==std::string::npos,"generic EGL cannot prove GLSurfaceView");
    s.functions[102][1].set_name("ordinaryWork");
    ContentPathIndex unrelated(s,{});
    require(unrelated.observe(100,90*us,200*us,{}).at("paths").items().empty(),"nearby draw alone is insufficient");
    s=fixture();s.functions[101][1].set_name("eglSwapBuffers");
    call(s,101,120,130,"queueBuffer");
    ContentPathIndex hwui(s,{});
    require(hwui.observe(100,90*us,200*us,{}).at("paths").items().size()==1,"HWUI enclosing DrawFrames must not become independent EGL");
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
    require(index.reverse_fence(210*us,251*us,150*us,"com.example",{}).empty(),"application prefix is not exact package ownership");
}
void node_and_display_evidence() {
    auto s=fixture();
    s.functions[301][2].set_name("H:RsDebug surfaceHandler(id: 18446744073709551615) AcquireBuffer success, parentNodeId=1, acquireTimeStamp = 999, seq = 7.");
    s.names[304]="RSUniRenderThre";s.processes[304]=300;
    call(s,304,191,199,"H:Render vsyncId:44");
    call(s,304,192,198,"H:RSSurfaceRenderNodeDrawable::OnDraw[ShellAssistantAnco_1Surface](0, 0, 1, 1), id:18446744073709551615, alpha:[1.0]");
    ContentPathIndex index(s,{});const auto paths=index.reverse_fence(210*us,251*us,150*us,"com.example.app",{});
    require(paths[0].evidence.at("consumer_node").at("node_id").text()=="18446744073709551615","node identity must not truncate to signed 64 bits");
    require(paths[0].evidence.at("consumer_node").at("render_work").items().size()==1,"same node and RS cycle select render work");
    s.functions[304][0].set_name("H:Render vsyncId:45");
    ContentPathIndex next(s,{});
    require(next.reverse_fence(210*us,251*us,150*us,"com.example.app",{})[0].evidence.at("consumer_node").at("render_work").null(),"other cycle is not node work for this buffer");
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
    s.functions[102][1].set_end(160*us);
    call(s,102,170,175,"ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2");
    ContentPathIndex index(s,{});
    const auto observed=index.observe(100,153*us,175*us,{});
    const auto& summaries=observed.at("submission_summaries").items();
    require(summaries.size()==1,"one producer/path must produce one range conclusion");
    require(summaries[0].at("submitted_frame_count").integer()==2,"count submissions, not callback tasks");
    require(summaries[0].at("root_cause").text().find("未丢帧")==std::string::npos,"submission alone is not no-drop proof");
    Array aliases=observed.at("paths").items();
    auto linked=aliases[0];linked["present_fence"]=Object{{"thread_id",303},{"start_ns",222*us},{"end_ns",250*us}};
    aliases.push_back(linked);
    const auto merged=summarize_content_submissions(Value(aliases),153*us,175*us,{});
    require(merged.items()[0].at("submitted_frame_count").integer()==2,"forward/reverse aliases must not double count");
    require(merged.items()[0].at("fence_linked_frame_count").integer()==1,"retain Fence association separately");
    require(!std::get<bool>(merged.items()[0].at("presentation_claim").data),"Fence batch is not timely per-buffer presentation");
    require(summarize_content_submissions(Value(aliases),154*us,170*us,{}).items().empty(),"half-open bounds exclude earlier and end-point submissions");
    const Value pipeline=Object{{"association","fence_frame_pipeline"},
        {"application_frame",Object{{"thread_id",100},{"start_ns",150*us},{"end_ns",180*us}}},
        {"render",Object{{"thread_id",101},{"start_ns",153*us},{"end_ns",175*us}}}};
    auto mixed=aliases;mixed.push_back(pipeline);mixed.push_back(Value());mixed.push_back(42);
    mixed.push_back(Object{{"producer",Array{}},{"description","not a producer"}});
    const Value mixed_input=mixed;const auto before=mixed_input.json();
    require(summarize_content_submissions(mixed_input,153*us,175*us,{}).json()==merged.json(),
        "normal pipeline context and unavailable producers cannot change independent submission counts");
    require(mixed_input.json()==before,"submission projection cannot mutate or delete original pipeline facts");
    require(summarize_content_submissions(Array{pipeline},153*us,175*us,{}).items().empty(),
        "pipeline-only context is not a zero-submission/no-draw conclusion");
    auto other=aliases[0];other["producer"]["thread_id"]=103;other["producer_tid"]=103;
    aliases.push_back(other);
    require(summarize_content_submissions(Value(aliases),153*us,175*us,{}).items().size()==2,"different producer threads cannot be merged");
    std::uint32_t cancelled=1;ControlView control;control.cancelled=&cancelled;bool rejected=false;
    try{summarize_content_submissions(Value(aliases),153*us,175*us,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"summary must honor cancellation");
}
void presentation_interval_limits_and_cancellation() {
    facts::Store timeline;timeline.first=0;timeline.last=100;
    timeline.metadata["frame_timeline_clock"]="perfetto_trace_time";
    timeline.metadata["fact_capabilities"]=Object{{"frame_timeline","imported_from_perfetto_sqlite"}};
    timeline.metadata["frame_timeline"]=Array{};
    const auto add=[&](I id,bool actual,I start,I end,I surface) {
        timeline.append_event("frame_timeline",Object{{"id",id},{"actual",actual},{"start_ns",start},
            {"end_ns",end},{"upid",1},{"pid",100},{"surface_token",surface},{"display_token",99},
            {"layer_name","layer"},{"present_type","On-time Present"},
            {"prediction_type","Valid Prediction"},{"jank_type","None"},
            {"gpu_composition",Value()},{"is_buffer",Value()}});
    };
    add(1,true,10,20,42);add(2,true,10,30,43);add(3,false,5,-1,0);
    add(4,true,40,50,44);add(5,true,30,40,45);add(6,true,25,35,46);add(7,true,25,35,47);
    FramePresentationIndex display(timeline,{});
    const auto wide=display.window_facts(0,100,"source",32,{});
    const auto& wide_rows=wide.at("rows").items();
    require(wide_rows.size()==7,"wide window must expose all actual/expected rows");
    const auto selected=display.window_facts(20,40,"source",8,{});
    const auto& rows=selected.at("rows").items();
    require(rows.size()==5,"half-open window must keep long/open and drop end==start rows");
    require(rows[0].at("start_ns").integer()==5&&!std::get<bool>(rows[0].at("actual").data),
        "open-span expected row starting before the window must be kept first");
    require(rows[1].at("start_ns").integer()==10&&rows[2].at("start_ns").integer()==25&&
        rows[3].at("start_ns").integer()==25,"same-start rows must be ordered stably by id");
    require(rows[2].at("frame_timeline_ref").text().find("/actual/6")!=std::string::npos&&
        rows[3].at("frame_timeline_ref").text().find("/actual/7")!=std::string::npos,
        "same-time order must follow id, not hash order");
    require(rows[4].at("start_ns").integer()==30,"row starting at window start is included");
    require(display.window_facts(20,40,"source",4,{}).at("rows").items().size()==4,
        "limit below overlap size must truncate");
    require(std::get<bool>(display.window_facts(20,40,"source",4,{}).at("truncated").data),
        "limit truncation must be reported");
    require(display.window_facts(20,40,"source",5,{}).at("rows").items().size()==5&&
        !std::get<bool>(display.window_facts(20,40,"source",5,{}).at("truncated").data),
        "limit equal to overlap must not claim truncation");
    require(display.window_facts(20,40,"source",0,{}).at("rows").items().empty()&&
        std::get<bool>(display.window_facts(20,40,"source",0,{}).at("truncated").data),
        "limit 0 returns no rows but reports the cap");
    require(display.window_facts(20,40,"source",1,{}).at("rows").items().size()==1&&
        std::get<bool>(display.window_facts(20,40,"source",1,{}).at("truncated").data),
        "limit 1 returns the first ordered row and reports the cap");
    const auto empty=display.window_facts(30,30,"source",8,{});
    require(empty.at("rows").items().empty(),"empty half-open window must not use the backward prefix");
    require(empty.at("scan").at("rows_examined").integer()==0,"empty window must not examine rows");
    // A cached query and a fresh build both honor cancellation and recover to the same rows.
    std::uint32_t cancelled=1;ControlView control;control.cancelled=&cancelled;
    bool rejected=false;
    try{display.window_facts(0,100,"source",32,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"built FrameTimeline cache query must honor cancellation");
    FramePresentationIndex fresh(timeline,{});
    rejected=false;
    try{fresh.window_facts(0,100,"source",32,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"cancelled FrameTimeline index build must not return a result");
    cancelled=0;
    require(fresh.window_facts(0,100,"source",32,{}).json()==wide.json(),
        "recovery after cancelled build must equal an uncancelled index");
}
void commit_interval_limits_and_cancellation() {
    auto s=fixture();
    call(s,302,210,211,"H:CommitLayers rate:90,now:999,vsyncId:45,size:1,Names:A,zorder: 0,");
    call(s,303,210,211,"H:CommitLayers rate:90,now:999,vsyncId:46,size:1,Names:B,zorder: 0,");
    ContentPathIndex index(s,{});
    const auto all=index.commit_facts(200*us,220*us,32,{});
    const auto& commits=all.at("rows").items();
    require(commits.size()==3,"commit window must expose only overlapping commits");
    require(commits[0].at("vsync_id").integer()==44&&commits[1].at("vsync_id").integer()==45&&
        commits[2].at("vsync_id").integer()==46,"same-start commits must be ordered by tid/line");
    require(index.commit_facts(202*us,210*us,32,{}).at("rows").items().empty(),
        "half-open commit window excludes end==start and start==end");
    require(index.commit_facts(201*us,202*us,32,{}).at("rows").items().size()==1,
        "half-open commit window includes its start and excludes its end");
    require(index.commit_facts(200*us,220*us,0,{}).at("rows").items().empty()&&
        std::get<bool>(index.commit_facts(200*us,220*us,0,{}).at("truncated").data),
        "commit limit 0 returns no rows but reports the cap");
    require(index.commit_facts(200*us,220*us,1,{}).at("rows").items().size()==1&&
        std::get<bool>(index.commit_facts(200*us,220*us,1,{}).at("truncated").data),
        "commit limit 1 returns one row and reports the cap");
    require(index.commit_facts(200*us,220*us,2,{}).at("rows").items().size()==2&&
        std::get<bool>(index.commit_facts(200*us,220*us,2,{}).at("truncated").data),
        "commit limit 2 returns two rows and reports the cap");
    require(index.commit_facts(200*us,220*us,3,{}).at("rows").items().size()==3&&
        !std::get<bool>(index.commit_facts(200*us,220*us,3,{}).at("truncated").data),
        "commit limit equal to overlap must not claim truncation");
    std::uint32_t cancelled=1;ControlView control;control.cancelled=&cancelled;
    bool rejected=false;
    try{index.commit_facts(200*us,220*us,32,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"built commit cache query must honor cancellation");
    ContentPathIndex fresh(s,{});
    rejected=false;
    try{fresh.commit_facts(200*us,220*us,32,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"cancelled commit index build must not return a result");
    cancelled=0;
    require(fresh.commit_facts(200*us,220*us,32,{}).json()==all.json(),
        "recovery after cancelled commit build must equal an uncancelled index");
}
void present_signal_loader_cancellation_and_order() {
    facts::Store signals;
    signals.metadata["present_signals"]=Array{};
    const auto add=[&](I time,const char* display,const char* name) {
        signals.append_event("present_signals",Object{{"signal_ns",time},{"display_id",display},
            {"event_name",name},{"layer_id","layer"},{"sequence_id","1"},{"slot_index",0},
            {"virtual_display",false},{"active_range_known",true},
            {"refresh_hz",60.0},{"evidence_ref",Object{{"source_line",time}}}});
    };
    add(30,"d2","b");add(10,"d1","a");
    std::uint32_t cancelled=0;ControlView control;control.cancelled=&cancelled;
    const auto facts=load_present_signals(signals,control);
    require(facts->size()==2&&(*facts)[0].time_ns==10&&(*facts)[1].time_ns==30,
        "present-signal locator must sort by Trace event time");
    cancelled=1;bool rejected=false;
    try{load_present_signals(signals,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"present-signal locator must honor cancellation");
    cancelled=0;
    const auto recovered=load_present_signals(signals,control);
    require(recovered->size()==2&&(*recovered)[0].time_ns==10,"recovery must rebuild the sorted locator");
}
void bounded_preview_seed_identity_and_cancellation() {
    auto s=fixture();ContentPathIndex index(s,{});
    const Value decision=Object{{"fence_markers",Array{Object{{"thread_id",302}}}}};
    WindowPreviewSeeds seeds;index.window_preview_seeds(100,decision,95*us,241*us,80,seeds,{});
    require(seeds.calls_by_thread.count(101)==1,"same-process DrawFrames must be observed independent of Fence matching");
    require(seeds.calls_by_thread.count(302)==1,"proven boundary composition thread must retain original call positions");
    for(const auto& group:seeds.calls_by_thread)for(const I call:group.second)
        require(call>=0&&std::size_t(call)<s.function_rows(group.first).size(),"preview seed must be a real thread-local Store position");
    WindowPreviewSeeds capped;index.window_preview_seeds(100,decision,95*us,241*us,1,capped,{});
    require(capped.calls_by_thread.at(302).size()==1&&capped.calls_truncated.at(302),"key-call cap must be explicit");
    std::uint32_t cancelled=1;ControlView control;control.cancelled=&cancelled;WindowPreviewSeeds stopped;
    bool rejected=false;try{index.window_preview_seeds(100,decision,95*us,241*us,80,stopped,control);}catch(const std::runtime_error&){rejected=true;}
    require(rejected&&stopped.calls_by_thread.empty(),"pre-cancelled preview must not publish seed rows");
    cancelled=0;index.window_preview_seeds(100,decision,95*us,241*us,80,stopped,control);
    require(stopped.calls_by_thread==seeds.calls_by_thread,"cancel recovery must retain exact seed identity");
}
void verify_content_rebinding() {
    facts::Store s;s.processes[102]=100;
    call(s,102,150,180,"callback");
    call(s,102,153,178,"submit");
    auto& calls=s.functions[102];
    calls[1].parent=0;calls[1].line=153;calls[1].end_line=179;
    Value proof=Object{{"source_context","containing_native_source"},{"refkind","thread_function_index"},
        {"thread_id",102},{"source_call_index",19},{"source_line",153},{"source_end_line",179},
        {"start_ns",153000},{"end_ns",178000},{"closed",true}};
    rebind_content_references(proof,s,"A",{});
    require(proof.at("source_call_index").integer(-1)==1&&proof.at("original_parent_call_index").integer(-1)==0,
        "a unique original record recovers local positions");
    auto reject=[&](Value ref) {
        rebind_content_references(ref,s,"A",{});
        require(ref.at("source_call_index").null()&&ref.at("original_parent_call_index").null()&&
            ref.at("identity_status").text()=="call_position_unavailable","never retain a stale catalogue position");
    };
    auto foreign=proof;foreign["source_id"]="B";reject(foreign);
    auto bad_end=proof;bad_end["source_end_line"]=180;reject(bad_end);
    auto open=proof;open["closed"]=false;reject(open);
    auto moved=proof;moved["start_ns"]=154000;reject(moved);
    calls.push_back(calls.back());reject(proof);
    calls.pop_back();s.metadata["source_ref_kind"]="sqlite_row_id";reject(proof);
    proof["refkind"]="sqlite_row_id";proof["source_row_id"]=1;reject(proof);
    proof["source_row_id"]=153;
    rebind_content_references(proof,s,"A",{});
    require(proof.at("source_call_index").integer(-1)==1&&proof.at("source_row_id").integer(-1)==153,
        "SQLite row and local position must remain distinct");
}
void content_preview_refs_are_source_owned_and_bounded() {
    auto s=fixture();s.functions[102][1].parent=0;
    ContentPathIndex index(s,{});const auto validation=index.observe(100,150*us,180*us,{});
    const auto& paths=validation.at("paths");require(paths.items().size()==1,"one real producer in half-open scope");
    const auto& producer=paths.items()[0].at("producer");
    require(producer.at("source_call_index").integer(-1)==1&&producer.at("source_line").integer()==153,
        "thread Store position must not become the ftrace source line");
    WindowPreviewSeeds seeds;seeds.roles_by_thread[100]="main";
    const auto audit=collect_content_preview_seeds(s,paths,"A",150*us,180*us,80,seeds,{});
    require(seeds.calls_by_thread.at(102)==std::vector<I>({1,0}),"producer and actual callback are pinned by original identity");
    require(seeds.roles_by_thread.at(100)=="main"&&audit.at("unavailable_proof_count").integer()==0,
        "existing core roles remain intact");
    WindowPreviewSeeds outside;collect_content_preview_seeds(s,paths,"A",154*us,180*us,80,outside,{});
    require(outside.calls_by_thread.empty(),"earlier producer must not count merely because callback overlaps window");
    auto foreign=paths;foreign.items()[0]["source_id"]="B";
    WindowPreviewSeeds rejected;const auto mismatch=collect_content_preview_seeds(s,foreign,"A",150*us,180*us,80,rejected,{});
    require(rejected.calls_by_thread.empty()&&mismatch.at("unavailable_proof_count").integer()==1,
        "same thread and call index from another source cannot bind");
    WindowPreviewSeeds capped;for(I tid=1;tid<=8;++tid)capped.roles_by_thread[tid]="core";
    const auto cap=collect_content_preview_seeds(s,paths,"A",150*us,180*us,80,capped,{});
    require(capped.threads_truncated&&capped.calls_by_thread.empty()&&cap.at("omitted_proof_count").integer()>0,
        "eight-thread cap is explicit without silently adding another producer");
    WindowPreviewSeeds one;collect_content_preview_seeds(s,paths,"A",150*us,180*us,1,one,{});
    require(one.calls_by_thread.at(102).size()==1&&one.calls_truncated.at(102),"per-thread pin cap is explicit");
    s.metadata["source_ref_kind"]="sqlite_row_id";ContentPathIndex sql(s,{});
    const auto sqlpaths=sql.observe(100,150*us,180*us,{}).at("paths");
    require(sqlpaths.items()[0].at("producer").at("source_row_id").integer()==153&&
        sqlpaths.items()[0].at("producer").at("source_call_index").integer()==1,"SQLite rowid and Store index remain distinct");
    WindowPreviewSeeds sqlseeds;collect_content_preview_seeds(s,sqlpaths,"SQL",150*us,180*us,80,sqlseeds,{});
    require(sqlseeds.calls_by_thread.at(102).size()==2,"SQLite proof resolves through exact saved position");
    std::uint32_t cancelled=1;ControlView control;control.cancelled=&cancelled;WindowPreviewSeeds stopped;
    bool cancelled_seen=false;try{collect_content_preview_seeds(s,sqlpaths,"SQL",150*us,180*us,80,stopped,control);}
    catch(const std::runtime_error&){cancelled_seen=true;}
    require(cancelled_seen&&stopped.calls_by_thread.empty(),"pre-cancel does not publish partial pins");
    cancelled=0;collect_content_preview_seeds(s,sqlpaths,"SQL",150*us,180*us,80,stopped,control);
    require(stopped.calls_by_thread==sqlseeds.calls_by_thread,"cancel recovery preserves exact seed identities");
    auto prior_store=fixture();prior_store.first=90*us;
    ContentPathIndex prior_index(prior_store,{});
    const auto links=prior_index.reverse_fence(210*us,251*us,150*us,"com.example.app",{});
    const Value prior_paths=Array{links.back().evidence};
    WindowPreviewSeeds strict,prior;
    collect_content_preview_seeds(prior_store,prior_paths,"A",210*us,251*us,80,strict,{});
    require(strict.calls_by_thread.empty(),"window counts/default seeds cannot include a prior submission");
    collect_content_preview_seeds(prior_store,prior_paths,"A",210*us,251*us,80,prior,{},150*us);
    require(prior.calls_by_thread.count(102)==1,"proven in-window Fence batch can seed bounded prior callback/producer context");
    auto incomplete=prior_paths;std::get<Object>(incomplete.items()[0].data).erase("buffer_sequence");
    WindowPreviewSeeds unknown;collect_content_preview_seeds(prior_store,incomplete,"A",210*us,251*us,80,unknown,{},150*us);
    require(unknown.calls_by_thread.empty(),"missing queue/sequence cannot authorize prior preview context");
    require(bounded_window_preview_lower(prior_store,1000000000,100000000)==900000000,
        "preview prefix shares the existing 100ms hard bound");
}
int main(){verify_content_rebinding();reverse_paths();missing_and_reused_evidence();radar_and_cancellation();native_window_and_envelopes();egl_submission_not_nearest_draw();rs_transaction_dispositions();node_and_display_evidence();submission_summaries();presentation_interval_limits_and_cancellation();commit_interval_limits_and_cancellation();present_signal_loader_cancellation_and_order();bounded_preview_seed_identity_and_cancellation();content_preview_refs_are_source_owned_and_bounded();
    request_vsync_candidates();
    std::cout<<"content paths: dual producer, Binder, identity, bounds, missing evidence, interval limits and cancellation passed\n";}
