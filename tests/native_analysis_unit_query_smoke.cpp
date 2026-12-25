#include "analysis_unit_contract.h"
#include "analysis_core.h"
#include <cstring>
#include "analysis_evidence.h"
#include "unit_investigation.h"
#include "trace_engine.h"
#include "native_result_transport.h"
#include <limits>

#include <cassert>
#include <cstdint>
#include <iostream>
#include <memory>
#include <stdexcept>

#undef assert
#define assert(condition) do { if(!(condition)) { \
    std::cerr<<"assertion failed at "<<__FILE__<<":"<<__LINE__<<" : "#condition<<std::endl; \
    std::abort(); \
} } while(false)

using namespace perfsage;
using namespace perfsage::unit;
using I=std::int64_t;
constexpr I us=1000;

// Frozen pre-guard regexes exercise the production EvidencePacket path.
#include <regex>
#include <random>
namespace {
int original_network_kind(const std::string& name) {
    // Order is the existing mechanism ABI, not a new list of root names.
    static const std::array<std::pair<int,std::regex>,5> patterns{{
        {1,std::regex(R"((?:^|[ :.#])(?:getaddrinfo|android_getaddrinfofornet|InetAddress[.#]getAllByName)(?:\b|[ (]))")},
        {0,std::regex(R"((?:tcp_v[46]_connect|Socket[.#]connect)(?:\b|[ (]))")},
        {4,std::regex(R"((?:SSL_connect|SSL_do_handshake|ConscryptEngine[.#]beginHandshake)(?:\b|[ (]))")},
        {3,std::regex(R"((?:tcp_recvmsg|SocketInputStream[.#](?:read|socketRead0)|SSL_read)(?:\b|[ (]))")},
        {2,std::regex(R"(HttpExec::(?:BuildRequestCallback|RequestCallback)(?:\b|[ (]))")}}};
    for(const auto& pattern:patterns)if(std::regex_search(name,pattern.second))return pattern.first;return -1;
}
I original_supplementary_mask(const std::string& name) {
    static const std::array<std::regex,13> patterns{{
        std::regex(R"((?:sqlite3_step|SQLiteConnection[.#]execute(?:For\w+)?|RdbStore::(?:Query|ExecuteSql))\b)"),
        std::regex(R"((?:SQLiteConnectionPool[.#]waitForConnection(?:Locked)?|sqlite3_blocking_step)\b)"),
        std::regex(R"((?:^|[ :.#])(?:fsync|fdatasync|FileChannel[.#]force)\b)"),
        std::regex(R"((?:SQLiteSession[.#]endTransaction|sqlite3BtreeCommitPhase(?:One|Two))\b)"),
        std::regex(R"((?:JSON[.:#]+(?:parse|Parse)|cJSON_Parse(?:WithOpts)?|nlohmann::.*\bparse)\b)"),
        std::regex(R"((?:JSON[.:#]+(?:stringify|Stringify)|cJSON_Print(?:Unformatted)?|ObjectOutputStream[.#]writeObject)\b)"),
        std::regex(R"((?:zlib::(?:inflate|deflate)|Brotli(?:DecoderDecompress|EncoderCompress)|ZSTD_(?:decompress|compress)|LZ4_(?:decompress_safe|compress_default))\b)"),
        std::regex(R"((?:EVP_(?:Encrypt|Decrypt)(?:Update|Final_ex)|AES_(?:encrypt|decrypt)|Cipher[.#]doFinal)\b)"),
        std::regex(R"((?:std::(?:stable_sort|sort)|Arrays[.#]sort|Collections[.#]sort)\b)"),
        std::regex(R"((?:art::gc::Heap::AllocObject\w*|ObjectFactory::New\w+)\b)"),
        std::regex(R"((?:WaitForGcToComplete|WaitForGC|SuspendAll|StopTheWorld|SafepointSynchronize::begin)\b)"),
        std::regex(R"((?:handle_mm_fault|do_swap_page|major_page_fault)\b)"),
        std::regex(R"((?:try_to_free_pages|do_try_to_free_pages|direct[ _]reclaim)\b)")}};
    I mask=0;for(std::size_t i=0;i<patterns.size();++i)if(std::regex_search(name,patterns[i]))mask|=I(1)<<i;return mask;
}

void test_mechanism_guards_preserve_evidence() {
    // Exercise the real EvidencePacket path against frozen pre-guard regexes.
    const std::vector<std::string> tokens={
        "getaddrinfo","android_getaddrinfofornet","InetAddress.getAllByName","tcp_v4_connect",
        "tcp_v6_connect","Socket#connect","SSL_connect","SSL_do_handshake",
        "ConscryptEngine.beginHandshake","tcp_recvmsg","SocketInputStream.read",
        "SocketInputStream#socketRead0","SSL_read","HttpExec::BuildRequestCallback","HttpExec::RequestCallback",
        "sqlite3_step","SQLiteConnection.executeForLong","SQLiteConnection#execute","RdbStore::Query",
        "RdbStore::ExecuteSql","SQLiteConnectionPool.waitForConnectionLocked","sqlite3_blocking_step",
        "fsync","fdatasync","FileChannel.force","SQLiteSession.endTransaction",
        "sqlite3BtreeCommitPhaseOne","sqlite3BtreeCommitPhaseTwo","JSON.parse","JSON::Parse",
        "cJSON_ParseWithOpts","nlohmann::json parse","JSON#stringify","JSON.Stringify","cJSON_PrintUnformatted",
        "ObjectOutputStream.writeObject","zlib::inflate","zlib::deflate","BrotliDecoderDecompress",
        "BrotliEncoderCompress","ZSTD_decompress","ZSTD_compress","LZ4_decompress_safe","LZ4_compress_default",
        "EVP_EncryptUpdate","EVP_DecryptFinal_ex","AES_encrypt","AES_decrypt","Cipher.doFinal",
        "std::stable_sort","std::sort","Arrays.sort","Collections#sort","art::gc::Heap::AllocObjectFoo",
        "ObjectFactory::NewArray","WaitForGcToComplete","WaitForGC","SuspendAll","StopTheWorld",
        "SafepointSynchronize::begin","handle_mm_fault","do_swap_page","major_page_fault",
        "try_to_free_pages","do_try_to_free_pages","direct reclaim","direct_reclaim",
        "Work.function","H:ordinary","SSL_connect SSL_read getaddrinfo","sqlite3_step fsync JSON.parse"};
    std::vector<std::string> names;
    for(const auto& token:tokens)for(const auto& prefix:std::vector<std::string>{"","H:","x","foo#"})
        for(const auto& suffix:std::vector<std::string>{"","(","x","_"," ",std::string("\0tail",5)})
            names.push_back(prefix+token+suffix);
    std::mt19937 random(6519);
    for(int i=0;i<2000;++i) {
        std::string name;
        for(unsigned int j=0,n=random()%40;j<n;++j)name+=static_cast<char>(random()%256);
        names.push_back(std::move(name));
    }
    facts::Store store;store.states[31]={{100*us,200*us,1,1,0,3}};
    std::vector<I> calls,states;std::vector<std::pair<I,I>> expected_network,expected_supplementary;
    for(std::size_t i=0;i<names.size();++i) {
        store.functions[31].push_back(facts::Function{100*us,200*us,I(i+1),I(i+1),31,0,300,-1,names[i],{},false,true});
        calls.insert(calls.end(),{100*us,200*us,0,1,0,I(i),I(i),1,1});
        states.insert(states.end(),{0,100*us,0,0,0,0});
        const auto kind=original_network_kind(names[i]);
        const auto mask=original_supplementary_mask(names[i]);
        if(kind>=0)expected_network.emplace_back(I(i),kind);
        if(mask)expected_supplementary.emplace_back(I(i),mask);
    }
    analysis::EvidencePacket packet(store,31,100*us,200*us,calls,names,states,0,
        std::vector<std::pair<I,I>>{{100*us,200*us}},true);
    assert(packet.network_functions.size()==expected_network.size()*9);
    assert(packet.supplementary_functions.size()==expected_supplementary.size()*6);
    for(std::size_t i=0;i<expected_network.size();++i) {
        assert(packet.network_source_calls[i]==expected_network[i].first);
        assert(packet.network_functions[i*9]==expected_network[i].second);
        assert(packet.network_markers[i]==names[std::size_t(expected_network[i].first)]);
    }
    for(std::size_t i=0;i<expected_supplementary.size();++i) {
        assert(packet.supplementary_source_calls[i]==expected_supplementary[i].first);
        assert(packet.supplementary_functions[i*6+3]==expected_supplementary[i].second);
        assert(packet.supplementary_markers[i]==names[std::size_t(expected_supplementary[i].first)]);
    }
    std::cout<<"mechanism guard evidence oracle passed names="<<names.size()<<"\n";
}
}


namespace {
void test_runnable_origins_and_same_cpu_witnesses() {
    auto store=std::make_shared<facts::Store>();
    store->names[10]="target";store->names[20]="worker";store->names[21]="other_cpu";
    store->states[10]={{0,10*us,1,2,0,1},{10*us,30*us,2,3,0,2},{30*us,40*us,3,4,0,1},
        {40*us,50*us,4,5,-1,3},{50*us,70*us,5,6,0,2},{70*us,90*us,6,7,0,1}};
    store->states[20]={{10*us,30*us,8,9,0,1},{50*us,70*us,12,13,0,1}};
    store->states[21]={{0,90*us,10,11,1,1}};
    // Match Store's parser contract: sched_wakeup=1, wakeup_new=2, waking=3.
    // Kind 0 is not a recorded ready endpoint and must not confirm a wakeup.
    store->wakes[10]={{50*us,20,10,40*us,4,5,3,1,false}};
    SourceSet sources;SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=Value::object();source.descriptor["source_id"]="runnable-observations";
    sources.entries.push_back(source);Value policy=Value::object(),budget=Value::object();
    std::uint32_t cancelled=0;ControlView control{&cancelled};
    auto query=make_scope_queries(sources,policy,budget,control);
    ScopeRequest request;request.source_index=0;request.tid=10;request.profile="all";
    request.ranges={{10,0,90*us}};
    auto result=query->query(request);assert(result);
    const auto& detail=result->metadata.at("runnable_observations");
    assert(detail.at("measured_runnable_ns").integer()==40*us);
    assert(detail.at("same_cpu_running_union_ns").integer()==40*us);
    assert(!std::get<bool>(detail.at("causal_claim").data));
    const auto& episodes=detail.at("episodes").items();assert(episodes.size()==2);
    assert(episodes[0].at("ready_origin").text()=="switch_out_runnable");
    assert(episodes[1].at("ready_origin").text()=="wakeup");
    assert(episodes[1].at("waker_tid").integer()==20);
    for(const auto& episode:episodes) {
        assert(episode.at("ready_to_run_ns").integer()==20*us);
        assert(episode.at("preemption_status").text()=="unresolved");
        for(const auto& witness:episode.at("same_cpu_running").items())
            assert(witness.at("thread_id").integer()==20);
    }
    request.ranges={{10,55*us,70*us}};
    const auto clipped=query->query(request);
    const auto& partial=clipped->metadata.at("runnable_observations").at("episodes").items();
    assert(partial.size()==1&&partial[0].at("ready_to_run_ns").null());
    assert(partial[0].at("ready_origin").text()=="scope_started_after_ready");
    request.ranges={{10,0,20*us},{10,20*us,90*us}};
    const auto divided=query->query(request);
    assert(divided->metadata.at("runnable_observations").json()==detail.json());
    request.profile="none";
    assert(query->query(request)->metadata.at("runnable_observations").null());
    for(const bool duplicate:{false,true}) {
        auto changed=std::make_shared<facts::Store>(*store);
        if(duplicate)changed->wakes[10].push_back(changed->wakes[10].front());
        else changed->wakes[10].front().kind=3; // sched_waking is not a ready endpoint.
        SourceSet altered;auto entry=source;entry.owner=changed;entry.store=changed.get();
        altered.entries.push_back(entry);auto altered_query=make_scope_queries(altered,policy,budget,control);
        request.profile="all";request.ranges={{10,50*us,90*us}};
        const auto result=altered_query->query(request);
        const auto& episode=result->metadata.at("runnable_observations").at("episodes").items().front();
        assert(episode.at("ready_origin").text()==(duplicate?"ambiguous_wakeup":"waking_only"));
        assert(episode.at("ready_to_run_ns").null());
    }
    auto limited=std::make_shared<facts::Store>(*store);limited->states.clear();limited->wakes.clear();
    for(I i=0;i<66;++i) {
        limited->states[10].push_back({(3*i)*us,(3*i+1)*us,1,1,0,1});
        limited->states[10].push_back({(3*i+1)*us,(3*i+2)*us,2,2,0,2});
        limited->states[10].push_back({(3*i+2)*us,(3*i+3)*us,3,3,0,1});
    }
    SourceSet limited_sources;auto entry=source;entry.owner=limited;entry.store=limited.get();
    limited_sources.entries.push_back(entry);
    auto limited_query=make_scope_queries(limited_sources,policy,budget,control);
    request.ranges={{10,0,198*us}};const auto capped=limited_query->query(request);
    const auto& cap=capped->metadata.at("runnable_observations");
    assert(cap.at("episodes").items().size()==64&&std::get<bool>(cap.at("truncated").data));

    // Small waits retain the original witnesses without an additional query.
    assert(result->metadata.at("resource_measurements").at("runnable_contention").at("status").text()=="below_threshold");
    auto busy=std::make_shared<facts::Store>();busy->names[10]="target";
    busy->states[10]={{0,2000000,1,2,0,2},{2000000,3000000,2,3,0,1}};
    for(I i=0;i<21;++i) {
        busy->names[100+i]="other-cpu";
        busy->states[100+i]={{0,2000000,3,4,i+1,1}};
    }
    busy->names[200]="same-cpu";
    busy->states[200]={{1500000,2000000,5,6,0,1}};
    SourceSet busy_sources;auto busy_entry=source;busy_entry.owner=busy;busy_entry.store=busy.get();
    busy_sources.entries.push_back(busy_entry);
    auto busy_query=make_scope_queries(busy_sources,policy,budget,control);
    request.profile="all";request.ranges={{10,0,3000000}};
    const auto busy_result=busy_query->query(request);
    const auto& resource=busy_result->metadata.at("resource_measurements");
    assert(resource.at("runnable_contention").at("evidence_source").text()=="supplemented");
    assert(!std::get<bool>(resource.at("runnable_contention").at("causal_claim").data));
    assert(resource.at("summary").at("runnable_same_cpu_running_ns").at("same-cpu (TID 200)").integer()==500000);
    assert(resource.at("runnable_contention").at("occupant_count").integer()==1);
    auto simple=std::make_shared<facts::Store>(*busy);
    for(I i=0;i<21;++i)simple->states.erase(100+i);
    SourceSet simple_sources;auto simple_entry=source;simple_entry.owner=simple;simple_entry.store=simple.get();
    simple_sources.entries.push_back(simple_entry);
    auto simple_query=make_scope_queries(simple_sources,policy,budget,control);
    const auto reused=simple_query->query(request);
    assert(reused->metadata.at("resource_measurements").at("runnable_contention").at("evidence_source").text()=="reused");
    assert(reused->metadata.at("resource_measurements").at("summary").at("runnable_same_cpu_running_ns").at("same-cpu (TID 200)").integer()==500000);
    auto switched=std::make_shared<facts::Store>(*simple);
    switched->states[10]={{0,1000000,1,2,0,1},{1000000,2000000,2,3,-1,2},{2000000,3000000,3,4,0,1}};
    SourceSet switched_sources;auto switched_entry=source;switched_entry.owner=switched;switched_entry.store=switched.get();
    switched_sources.entries.push_back(switched_entry);
    auto switched_query=make_scope_queries(switched_sources,policy,budget,control);
    const auto recovered=switched_query->query(request);
    assert(recovered->metadata.at("runnable_observations").at("episodes").items().front().at("last_cpu").null());
    assert(recovered->metadata.at("resource_measurements").at("runnable_contention").at("recovered_last_cpu_episodes").integer()==1);
    assert(recovered->metadata.at("resource_measurements").at("summary").at("runnable_same_cpu_running_ns").at("same-cpu (TID 200)").integer()==500000);
    request.ranges={{10,2000000,3000000}};
    const auto no_wait=busy_query->query(request);
    assert(no_wait->metadata.at("resource_measurements").at("runnable_contention").at("status").text()=="below_threshold");
    // Cancellation is still checked before querying or reusing evidence.
    cancelled=1;bool stopped=false;
    try{(void)busy_query->query(request);}catch(const std::runtime_error&){stopped=true;}
    assert(stopped);cancelled=0;
}
void test_complete_drawing_directory_is_independent_of_preview_cap() {
    using namespace perfsage::facts;
    auto store=std::make_shared<facts::Store>();
    store->first=1000000000;store->last=1600000000;
    store->names[100]="com.demo.app";store->processes[100]=100;
    const Value family=Object{{"status","available"},{"complete",true},
        {"coverage_start_ns",I(1000000000)},{"coverage_end_ns",I(1600000000)}};
    store->metadata=Object{{"fact_family_coverage",Object{{"families",Object{{"functions",family}}}}}};
    // Construct only original source calls. The production collect_frames and
    // planner build the directory, selected scopes and preview seeds themselves.
    for(I n=0;n<81;++n) {
        const I start=1010000000+n*6000000;
        store->functions[100].push_back(facts::Function{start,start+5000000,n*2+1,n*2+2,
            100,0,100,-1,"Choreographer#doFrame "+std::to_string(n+1),{},false,true});
    }
    SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=Object{{"source_id","drawing-cap-source"},{"side","target"},{"platform","guest"}};
    SourceSet sources;sources.entries.push_back(source);
    const Value row=Object{{"row",2},{"source_id","drawing-cap-source"},{"thread_id",100},
        {"platform","guest"},{"start_ns",I(1010000000)},{"end_ns",I(1495000000)}};
    const auto plan=plan_scopes(sources,Object{{"kind","fence-gap"},{"rows",Array{row}}},
        Object{{"jank_detection",Object{{"mode","external"},{"refresh_hz",60}}}},ControlView{});
    assert(plan.frames&&plan.frames->rows.size()==81);
    const auto seeds=plan.window_preview_seeds.find({0,2});
    assert(seeds!=plan.window_preview_seeds.end());
    assert(seeds->second.application_frames.size()==80&&seeds->second.frames_truncated);
    bool found=false;
    for(const auto& resolution:plan.external_frame_resolution.items()) {
        const auto& decision=resolution.at("frame_decision");
        if(!std::holds_alternative<Object>(decision.data))continue;
        const auto& observed=decision.at("application_drawing_observation");
        assert(std::get<bool>(observed.at("complete").data));
        assert(observed.at("frame_count").integer()==81);
        assert(observed.at("max_gap_ns").integer()==1000000);
        assert(observed.at("max_gap_ns").integer()<=observed.at("threshold_ns").integer());
        found=true;
    }
    assert(found);
    std::cout<<"drawing cap planner: directory=81 preview=80 truncated=true max_gap_ns=1000000 scopes="
        <<plan.scopes.size()<<" (no measure/investigate/reduce)\n";
}

void result_transport_codec_cases() {
    using namespace perfsage::facts;
    // Frozen pre-change encoding: ordering, escaping, UTF-8, integer and float forms.
    const Value sample=Object{{"bytes",std::string("A\0\t\n\\\"",6)},
        {"numbers",Array{Value(),true,false,I(-123),1.0,-0.0,1e30,
            IdentityInteger{"18446744073709551615"}}},
        {"utf8",std::string("\xe4\xb8\xad\xe6\x96\x87")}};
    const std::string oracle=R"json({"bytes":"A\u0000\u0009\u000a\\\"","numbers":[null,true,false,-123,1.0,-0.0,1e+30,18446744073709551615],"utf8":"中文"})json";
    assert(sample.json()==oracle);
    assert(bounded_result_json(sample)==oracle);
    assert(bounded_result_json(sample,nullptr,oracle.size())==oracle);
    for(const std::size_t cap:{std::size_t(0),std::size_t(1),oracle.size()-1}) {
        bool rejected=false;try{(void)bounded_result_json(sample,nullptr,cap);}
        catch(const ResultTooLarge&){rejected=true;}assert(rejected);
    }
    std::string controls;for(int c=0;c<32;++c)controls.push_back(char(c));
    Value escaped=controls;
    assert(bounded_result_json(escaped,nullptr,escaped.json().size())==escaped.json());
    bool escaped_rejected=false;
    try{(void)bounded_result_json(escaped,nullptr,controls.size()+2);}
    catch(const ResultTooLarge&){escaped_rejected=true;}assert(escaped_rejected);
    // Arithmetic-only counterexample never reads a giant span or allocates GiB.
    bool oversized_span=false;
    try{check_result_append(0,result_transport_limit+1,result_transport_limit);}
    catch(const ResultTooLarge&){oversized_span=true;}assert(oversized_span);
    bool wrapped_span=false;
    try{check_result_append(1,std::numeric_limits<std::size_t>::max(),result_transport_limit);}
    catch(const ResultTooLarge&){wrapped_span=true;}assert(wrapped_span);
    check_result_append(result_transport_limit,0,result_transport_limit);
    std::uint32_t cancelled=1;bool stopped=false;
    try{(void)bounded_result_json(sample,&cancelled,1);}
    catch(const ResultEncodingCancelled&){stopped=true;}assert(stopped);
    cancelled=0;assert(bounded_result_json(sample,&cancelled)==oracle);
    for(const double value:{std::numeric_limits<double>::infinity(),
            -std::numeric_limits<double>::infinity(),std::numeric_limits<double>::quiet_NaN()}) {
        bool rejected=false;try{(void)bounded_result_json(Value(value));}
        catch(const std::runtime_error&){rejected=true;}assert(rejected);
    }
    Value nested=Array{sample,Object{{"escaped-key\n",Array{sample,sample}}}};
    assert(bounded_result_json(nested)==nested.json());
}
}

int main() {
    try {
    test_mechanism_guards_preserve_evidence();
    test_runnable_origins_and_same_cpu_witnesses();
    test_complete_drawing_directory_is_independent_of_preview_cap();
    result_transport_codec_cases();
    auto store=std::make_shared<facts::Store>();
    store->names[10]="app.main";store->processes[10]=100;
    store->states[10]={{100*us,160*us,1,1,0,1},{160*us,200*us,2,2,0,2},{200*us,300*us,3,3,0,5}};
    store->functions[10]={
        facts::Function{100*us,150*us,1,1,10,0,100,-1,"doFrame",{},false,true},
        facts::Function{170*us,250*us,2,2,10,0,100,0,"Render",{},false,true}
    };
    SourceSet sources;SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=Value::object();source.descriptor["platform"]="aosp";
    source.descriptor["source_id"]="query-smoke-source";
    source.descriptor["sha256"]=std::string(64,'a');source.descriptor["trace_id"]="query-smoke-trace";
    source.descriptor["side"]="target";source.descriptor["status"]="available";
    sources.entries.push_back(source);

    std::uint32_t cancelled=0;ControlView control{&cancelled};Value policy=Value::object(),budget=Value::object();
    auto query=make_scope_queries(sources,policy,budget,control);
    const auto observation=[&](const char* id) {
        return facts::Value(facts::Object{{"id",id},{"observation_id",id},
            {"trace_id","query-smoke-trace"},{"investigation_plan",facts::Object{}}});
    };
    ScopeRequest request;request.source_index=0;request.tid=10;request.profile="all";
    request.ranges={{10,100*us,150*us},{10,180*us,300*us}};
    auto measured=query->query(request);assert(measured);
    assert((measured->states_ns==std::array<I,5>{{50*us,20*us,0,0,100*us}}));
    assert(measured->unknown_ns==0);
    assert(measured->calls.size%9==0);
    assert(measured->call_states.size==measured->calls.size/9*6);
    assert(measured->source_calls.size==measured->calls.size/9*2);
    assert(measured->running.size%3==0);
    assert(measured->function_loads.size==measured->names.size*6);
    assert(std::get<bool>(measured->metadata.at("coverage").at("complete").data));
    ScopeRequest shallow_request=request;shallow_request.profile="shallow";
    auto shallow_evidence=query->query(shallow_request);assert(shallow_evidence);
    assert(shallow_evidence->metadata.at("profile").text()=="shallow");
    ScopeRequest no_detail_request=request;no_detail_request.profile="none";
    auto no_detail_evidence=query->query(no_detail_request);assert(no_detail_evidence);
    assert(no_detail_evidence->states_ns==measured->states_ns);
    assert(no_detail_evidence->calls.size==0&&no_detail_evidence->running.size==0);
    assert(no_detail_evidence->metadata.at("fact_families").items().size()==1);

    auto priority_store=std::make_shared<facts::Store>();
    priority_store->names[40]="app.main";priority_store->names[41]="BusyWorker";
    priority_store->processes[40]=400;priority_store->processes[41]=400;
    priority_store->states[40]={{0,50*us,1,1,0,1},{50*us,100*us,2,2,0,2}};
    priority_store->states[41]={{0,100*us,3,3,0,1}};
    priority_store->timelines["priorities"][41]={{0,123,0,0,0}};
    SourceSet priority_sources;SourceEntry priority_source;priority_source.owner=priority_store;
    priority_source.store=priority_store.get();priority_sources.entries.push_back(priority_source);
    auto priority_query=make_scope_queries(priority_sources,policy,budget,control);
    ScopeRequest priority_request;priority_request.source_index=0;priority_request.tid=40;
    priority_request.profile="all";priority_request.ranges={{40,0,100*us}};
    auto priority_evidence=priority_query->query(priority_request);assert(priority_evidence);
    const auto& competitors=priority_evidence->metadata.at("runnable_running_threads").items();
    assert(competitors.size()==1);
    assert(competitors[0].at("thread_id").integer()==41);
    assert(competitors[0].at("thread_name").text()=="BusyWorker");
    assert(competitors[0].at("running_ns").integer()==50*us);
    assert(competitors[0].at("scheduler_priority").integer()==123);
    const auto& priority_families=priority_evidence->metadata.at("fact_family_status");
    assert(priority_families.at("competing_running").text()=="queried");
    assert(priority_families.at("priority_samples").text()=="queried");

    ScopeRequest invalid=request;invalid.ranges={{10,100*us,210*us},{10,200*us,300*us}};
    bool overlap_rejected=false;try{(void)query->query(invalid);}catch(const std::invalid_argument&){overlap_rejected=true;}
    assert(overlap_rejected);

    cancelled=1;bool cancellation_observed=false;
    try{(void)query->query(request);}catch(const std::runtime_error&){cancellation_observed=true;}
    assert(cancellation_observed);

    cancelled=0;ScopePlan plan;ScopeDescriptor scope;scope.ordinal=0;scope.source_index=0;
    scope.tid=10;scope.start_ns=100*us;scope.end_ns=300*us;scope.observation=observation("synthetic");
    plan.scopes.push_back(scope);
    auto measured_scopes=measure_scopes(plan,*query,control);
    assert(measured_scopes.scopes.size()==1&&measured_scopes.scopes[0]);
    assert(std::get<bool>(measured_scopes.scopes[0]->metadata.at("coverage").at("complete").data));

    ComparisonPlan comparisons;Value analysis_policy=facts::Object{{"function_load_min_duration_ms",1.0},
        {"function_load_min_running_ratio",.10},{"mechanism_min_impact_ms",1.0},
        {"mechanism_min_impact_ratio",.10},{"explanation_minimum_ms",1.0},
        {"explanation_min_duration_ms",1.0},{"network_min_duration_ms",1.0},
        {"supply_threshold_ms",1.0},{"sleep_supply_ratio_threshold",.60},
        {"low_priority_min_duration_ms",1.0},{"low_priority_min_runnable_ratio",.5},
        {"_constraints",facts::Object{{"allowed_thread_ids",Value()},{"exclude_mechanisms",facts::Array{}}}},
        {"_query_budget",facts::Object{{"max_investigation_nodes",I(16)},
            {"max_wakeup_depth",I(4)},{"sleep_wakeup_min_duration_us",0.0}}},
        {"_native_execution",facts::Object{{"unit_identity","query-smoke"},
            {"continuation",facts::Object{}},{"continuation_request",Value()}}}};
    auto investigated=investigate_scopes(sources,plan,measured_scopes,comparisons,*query,analysis_policy,budget,control);
    assert(investigated.findings.items().size()==1);
    assert(std::holds_alternative<facts::Object>(investigated.findings.items()[0].data));
    assert(investigated.decisions.items().size()>=1);
    assert(investigated.diagnostics.at("status").text()=="complete");
    assert(!investigated.explanation_receipts.items().empty());
    for(const auto& receipt:investigated.explanation_receipts.items()) {
        const auto& coverage=receipt.at("coverage");
        assert(coverage.at("requested_ns").integer()==200*us);
        assert(coverage.at("known_ns").integer()==200*us);
        assert(coverage.at("unknown_ns").integer()==0);
        assert(std::holds_alternative<facts::Object>(receipt.at("budget").data));
    }
    assert(std::holds_alternative<facts::Array>(investigated.continuation.at("eligible_observation_ids").data));

    ComparisonPlan incomplete_comparison;ComparisonItem incomplete_item;
    incomplete_item.target_scope=0;incomplete_item.baseline_scopes={0};
    incomplete_item.comparison=Value::object();incomplete_item.comparison["status"]="paired";
    incomplete_item.comparison["baseline_observation_ids"]=facts::Array{"synthetic"};
    incomplete_item.comparison["state_delta_ns"]=facts::Object{{"running",I(1)},
        {"runnable",I(0)},{"sleep",I(0)},{"d",I(0)},{"io",I(0)}};
    incomplete_comparison.items.push_back(incomplete_item);
    auto rejected_pair=investigate_scopes(sources,plan,measured_scopes,incomplete_comparison,
        *query,analysis_policy,budget,control);
    bool paired_measurement_gap=false;
    for(const auto& item:rejected_pair.diagnostics.at("items").items())
        paired_measurement_gap|=item.at("reason").text()=="comparison_measurement_or_state_deltas_incomplete";
    assert(paired_measurement_gap);

    auto partial_store=std::make_shared<facts::Store>(*store);
    partial_store->states[10]={{100*us,150*us,1,1,0,1}};
    SourceSet partial_sources;SourceEntry partial_source;partial_source.owner=partial_store;
    partial_source.store=partial_store.get();partial_source.descriptor=Value::object();
    partial_source.descriptor["platform"]="aosp";partial_sources.entries.push_back(partial_source);
    auto partial_query=make_scope_queries(partial_sources,policy,budget,control);
    auto partial_evidence=measure_scopes(plan,*partial_query,control);
    assert(partial_evidence.scopes[0]);
    assert(!std::get<bool>(partial_evidence.scopes[0]->metadata.at("coverage").at("complete").data));
    ComparisonPlan partial_comparisons;
    auto partial_investigated=investigate_scopes(partial_sources,plan,partial_evidence,
        partial_comparisons,*partial_query,analysis_policy,budget,control);
    assert(partial_investigated.findings.items().size()==1);
    assert(partial_investigated.diagnostics.at("status").text()=="complete");
    for(const auto& decision:partial_investigated.findings.items()[0].at("hypotheses").items())
        assert(decision.at("status").text()!="supported");
    for(const auto& receipt:partial_investigated.explanation_receipts.items()) {
        const auto status=receipt.at("status").text();
        assert(status!="supported");
        assert(status!="candidate");
        assert(status=="insufficient"||status=="not_applicable"||status=="not_checked");
        assert(receipt.at("coverage").at("known_ns").integer()==50*us);
        assert(receipt.at("coverage").at("unknown_ns").integer()==150*us);
    }

    auto dependency_store=std::make_shared<facts::Store>(*store);
    dependency_store->states[10]={{100*us,150*us,1,1,0,3},{150*us,200*us,2,2,0,1}};
    dependency_store->states[11]={{100*us,150*us,3,3,0,2}};
    dependency_store->names[11]="blocker";dependency_store->processes[11]=100;
    dependency_store->wakes[10]={{150*us,11,10,100*us,1,2,3,3,false}};
    SourceSet dependency_sources;SourceEntry dependency_source;
    dependency_source.owner=dependency_store;dependency_source.store=dependency_store.get();
    dependency_source.descriptor=Value::object();dependency_source.descriptor["platform"]="aosp";
    dependency_source.descriptor["source_id"]="dependency-smoke-source";
    dependency_source.descriptor["sha256"]=std::string(64,'b');
    dependency_source.descriptor["trace_id"]="dependency-smoke-trace";
    dependency_source.descriptor["side"]="target";dependency_source.descriptor["status"]="available";
    dependency_sources.entries.push_back(dependency_source);
    auto dependency_query=make_scope_queries(dependency_sources,policy,budget,control);
    ScopePlan dependency_plan;ScopeDescriptor dependency_scope;dependency_scope.ordinal=0;
    dependency_scope.source_index=0;dependency_scope.tid=10;dependency_scope.start_ns=100*us;
    dependency_scope.end_ns=200*us;dependency_scope.observation=observation("dependency-smoke");
    dependency_plan.scopes.push_back(dependency_scope);
    auto dependency_evidence=measure_scopes(dependency_plan,*dependency_query,control);
    Value dependency_policy=Value::object();dependency_policy["wake_minimum_ns"]=I(0);
    dependency_policy["max_wakeup_depth"]=I(4);dependency_policy["max_wakeup_nodes"]=I(16);
    dependency_policy["_query_budget"]=facts::Object{{"max_investigation_nodes",I(16)},
        {"max_wakeup_depth",I(4)},{"sleep_wakeup_min_duration_us",0.0}};
    dependency_policy["_native_execution"]=facts::Object{{"unit_identity","dependency-smoke"},
        {"analysis_fingerprint","dependency-smoke-analysis"},{"continuation",facts::Object{}},
        {"continuation_request",Value()}};
    auto dependency_findings=investigate_scopes(dependency_sources,dependency_plan,
        dependency_evidence,comparisons,*dependency_query,dependency_policy,budget,control);
    assert(dependency_findings.findings.items().size()==1);
    assert(dependency_findings.findings.items()[0].at("states_ns").at("sleep").integer()>0);
    assert(!dependency_findings.findings.items()[0].at("dependency_remaining_nodes").null());
    assert(std::holds_alternative<facts::Object>(
        dependency_findings.findings.items()[0].at("sleep_investigation").data));

    auto running_store=std::make_shared<facts::Store>();
    running_store->names[20]="app.main";running_store->processes[20]=300;
    running_store->states[20]={{0,100000000,1,1,0,1}};
    running_store->functions[20]={
        facts::Function{10000000,12000000,2,2,20,0,300,-1,"SkCodec::getPixels",{},false,true}};
    SourceSet running_sources;SourceEntry running_source;running_source.owner=running_store;
    running_source.store=running_store.get();running_source.descriptor=Value::object();
    running_source.descriptor["platform"]="aosp";running_source.descriptor["source_id"]="running-clue";
    running_sources.entries.push_back(running_source);
    auto running_query=make_scope_queries(running_sources,policy,budget,control);
    ScopePlan running_plan;ScopeDescriptor running_scope;running_scope.ordinal=0;
    running_scope.source_index=0;running_scope.tid=20;running_scope.start_ns=0;
    running_scope.end_ns=100000000;running_scope.observation=observation("running-special");
    running_plan.scopes.push_back(running_scope);
    auto running_evidence=measure_scopes(running_plan,*running_query,control);
    Value running_policy=Value::object();running_policy["explanation_minimum_ms"]=1.0;
    running_policy["function_load_min_duration_ms"]=1.0;
    running_policy["function_load_min_running_ratio"]=.10;
    auto running_result=investigate_scopes(running_sources,running_plan,running_evidence,
        comparisons,*running_query,running_policy,budget,control);
    assert(running_result.findings.items().size()==1);
    const auto& running_finding=running_result.findings.items()[0];
    assert(running_finding.at("primary_conclusion").at("mechanism").text()=="unknown");
    assert(running_finding.at("primary_conclusion").at("root_cause_id").text()=="unknown");
    assert(running_finding.at("primary_conclusion").at("running_mechanism").at("root_cause_id").text()=="image_decode");
    bool image_decode_supported=false;
    for(const auto& decision:running_finding.at("hypotheses").items())
        image_decode_supported|=decision.at("root_cause_id").text()=="image_decode"&&
            decision.at("status").text()=="supported";
    // The 2ms witness is retained, but is below 10% of the 100ms scope.
    assert(!image_decode_supported);
    assert(running_finding.at("primary_conclusion").at("running_mechanism").at("impact_duration_ns").integer()==2000000);


    // Real query/investigation projection of a sparse texture witness. Its
    // measured 2ms does not upgrade the unchanged unknown whole-frame root.
    auto texture_store=std::make_shared<facts::Store>(*running_store);
    texture_store->functions[20][0].set_name("Texture upload(98)");
    SourceSet texture_sources;auto texture_source=running_source;
    texture_source.owner=texture_store;texture_source.store=texture_store.get();
    texture_source.descriptor["source_id"]="texture-clue";
    texture_sources.entries.push_back(texture_source);
    auto texture_query=make_scope_queries(texture_sources,policy,budget,control);
    auto texture_evidence=measure_scopes(running_plan,*texture_query,control);
    const auto texture_result=investigate_scopes(texture_sources,running_plan,texture_evidence,
        comparisons,*texture_query,running_policy,budget,control);
    const auto& texture_primary=texture_result.findings.items()[0].at("primary_conclusion");
    assert(texture_primary.at("root_cause_id").text()=="unknown");
    assert(texture_primary.at("running_clue").at("family").text()=="texture_upload");
    assert(texture_primary.at("running_mechanism").at("root_cause_id").text()=="texture_upload");
    assert(texture_primary.at("running_mechanism").at("impact_duration_ns").integer()==2000000);
    const I amounts[]={2000000,9000000};
    const char* markers[]={"glTexImage2D","inflate"};
    const std::size_t lengths[]={std::strlen(markers[0]),std::strlen(markers[1])};
    I texture_aggregate[6]{};
    assert(perfsage_running_mechanism(amounts,markers,lengths,2,100000000,1000000,texture_aggregate)==0);
    assert(texture_aggregate[0]==7&&texture_aggregate[1]==2000000&&texture_aggregate[2]==1&&texture_aggregate[4]==0);
    for(const char* marker:{"UnknownApi(texture_upload)","UnknownApi[Texture upload(98)]"}) {
        const I amount=2000000;I clue[3]{};
        assert(perfsage_sparse_running_clue(&amount,1,100000000,amount,8000000,
            marker,std::strlen(marker),clue)==0);
        assert(clue[0]==6);
    }

    auto supplementary_store=std::make_shared<facts::Store>();
    supplementary_store->names[25]="app.main";supplementary_store->processes[25]=300;
    supplementary_store->states[25]={{0,50000000,1,1,0,1}};
    supplementary_store->functions[25]={
        facts::Function{0,50000000,2,2,25,0,300,-1,"sqlite3_step",{},false,true}};
    SourceSet supplementary_sources;SourceEntry supplementary_source;
    supplementary_source.owner=supplementary_store;supplementary_source.store=supplementary_store.get();
    supplementary_source.descriptor=Value::object();supplementary_source.descriptor["platform"]="aosp";
    supplementary_sources.entries.push_back(supplementary_source);
    auto supplementary_query=make_scope_queries(supplementary_sources,policy,budget,control);
    ScopePlan supplementary_plan;ScopeDescriptor supplementary_scope;supplementary_scope.ordinal=0;
    supplementary_scope.source_index=0;supplementary_scope.tid=25;
    supplementary_scope.start_ns=0;supplementary_scope.end_ns=50000000;
    supplementary_plan.scopes.push_back(supplementary_scope);
    auto supplementary_evidence=measure_scopes(supplementary_plan,*supplementary_query,control);
    auto supplementary_result=investigate_scopes(supplementary_sources,supplementary_plan,
        supplementary_evidence,comparisons,*supplementary_query,analysis_policy,budget,control);
    bool database_query_decision=false,database_query_receipt=false;
    for(const auto& decision:supplementary_result.decisions.items()) {
        if(decision.at("root_cause_id").text()!="database_query")continue;
        const auto& signature=decision.at("signature_key").items();
        assert(signature.size()==2&&signature[0].text()=="database_query");
        assert(signature[1].text()=="sqlite3_step");
        assert(decision.at("trace_markers").items().size()==1);
        database_query_decision=true;
    }
    for(const auto& receipt:supplementary_result.explanation_receipts.items()) {
        if(receipt.at("mechanism").text()!="database_query")continue;
        assert(receipt.at("status").text()=="supported");
        assert(receipt.at("signature_key").items().size()==2);
        assert(receipt.at("signature_key").items()[1].text()=="sqlite3_step");
        database_query_receipt=true;
    }
    assert(database_query_decision&&database_query_receipt);

    facts::Store gc_store;gc_store.states[31]={{100*us,200*us,1,1,0,3}};
    gc_store.functions[31]={facts::Function{100*us,200*us,77,77,31,0,300,-1,"WaitForGC",{},false,true}};
    std::vector<I> gc_calls{100*us,200*us,0,1,0,0,0,1,1};
    std::vector<I> gc_call_states{0,100*us,0,0,0,0};
    analysis::EvidencePacket gc_packet(gc_store,31,100*us,200*us,gc_calls,{"WaitForGC"},gc_call_states,0,
        std::vector<std::pair<I,I>>{{100*us,200*us}},true);
    std::array<I,3> gc_intervals{{0,110*us,190*us}};
    std::array<I,3> gc_selected_markers{{0,0,0}};
    PerfsageFrameOutput gc_output{};gc_output.java_index=-1;gc_output.mechanism_columns[0]=gc_intervals.data();
    gc_output.mechanism_sizes[0]=gc_intervals.size();gc_output.mechanism_columns[1]=gc_selected_markers.data();
    gc_output.mechanism_sizes[1]=gc_selected_markers.size();
    const auto gc_projection=gc_packet.project(gc_output);
    assert(gc_projection.at("gc").items().size()==1);
    const auto& gc_marker=gc_projection.at("gc").items()[0].at("markers").items()[0];
    assert(gc_marker.at("name").text()=="WaitForGC");
    assert(gc_marker.at("thread_id").integer()==31);
    assert(gc_marker.at("source_call_id").integer()==0);
    assert(gc_marker.at("evidence_refs").items()[0].text()=="trace-line:77");

    auto sqlite_gc_store=gc_store;sqlite_gc_store.metadata["source_ref_kind"]="sqlite_row_id";
    analysis::EvidencePacket sqlite_gc_packet(sqlite_gc_store,31,100*us,200*us,gc_calls,{"WaitForGC"},
        gc_call_states,0,std::vector<std::pair<I,I>>{{100*us,200*us}},true);
    const auto sqlite_gc_projection=sqlite_gc_packet.project(gc_output);
    assert(sqlite_gc_projection.at("gc").items()[0].at("markers").items()[0]
        .at("evidence_refs").items()[0].text()=="trace-event:77");

    auto gc_shared=std::make_shared<facts::Store>(gc_store);
    gc_shared->names[31]="app.main";gc_shared->processes[31]=300;
    SourceSet gc_sources;SourceEntry gc_source;gc_source.owner=gc_shared;
    gc_source.store=gc_shared.get();gc_source.descriptor["platform"]="aosp";
    gc_source.descriptor["source_id"]="gc-smoke-source";
    gc_source.descriptor["sha256"]=std::string(64,'c');gc_source.descriptor["trace_id"]="gc-smoke-trace";
    gc_source.descriptor["side"]="target";gc_source.descriptor["status"]="available";
    gc_sources.entries.push_back(gc_source);
    auto gc_query=make_scope_queries(gc_sources,policy,budget,control);
    ScopePlan gc_plan;ScopeDescriptor gc_scope;gc_scope.ordinal=0;gc_scope.source_index=0;
    gc_scope.tid=31;gc_scope.start_ns=100*us;gc_scope.end_ns=200*us;gc_scope.observation=observation("gc-smoke");
    gc_plan.scopes.push_back(gc_scope);
    auto gc_measurement=measure_scopes(gc_plan,*gc_query,control);
    auto gc_result=investigate_scopes(gc_sources,gc_plan,gc_measurement,comparisons,
        *gc_query,analysis_policy,budget,control);
    bool gc_decision=false,gc_receipt=false;
    for(const auto& decision:gc_result.decisions.items()) {
        if(decision.at("root_cause_id").text()!="gc_completion_wait")continue;
        assert(decision.at("signature_key").items().size()==2);
        assert(decision.at("signature_key").items()[1].text()=="WaitForGC");
        assert(decision.at("trace_markers").items()[0].at("evidence_refs").items()[0].text()=="trace-line:77");
        gc_decision=true;
    }
    for(const auto& receipt:gc_result.explanation_receipts.items()) {
        if(receipt.at("mechanism").text()!="gc_completion_wait")continue;
        assert(receipt.at("signature_key").items()[1].text()=="WaitForGC");
        gc_receipt=true;
    }
    assert(gc_decision&&gc_receipt);

    facts::Store io_store;io_store.states[30]={{100*us,200*us,1,1,0,5}};
    io_store.metadata["filemap_events"]=facts::Array{facts::Value(facts::Object{
        {"timestamp_ns",I(150*us)},{"issuer_tid",I(30)},{"dev","123:456"},
        {"ino",Value()},{"ino_text","0xfedcba9876543210"},{"page_count",I(1)}})};
    analysis::IoSourceIndex io_index(io_store);
    assert(io_index.query(30,100*us,200*us,{{100*us,150*us}}).empty()); // Filemap timestamps use half-open scopes.
    const auto in_scope_filemap=io_index.query(30,100*us,200*us,{{150*us,160*us}});
    assert(in_scope_filemap.size()==1&&in_scope_filemap[0]->timestamp==150*us);
    facts::Store unsorted_io_store;unsorted_io_store.metadata["filemap_events"]=facts::Array{
        facts::Value(facts::Object{{"timestamp_ns",I(160*us)},{"issuer_tid",I(30)}}),
        facts::Value(facts::Object{{"timestamp_ns",I(150*us)},{"issuer_tid",I(30)}})};
    analysis::IoSourceIndex unsorted_io_index(unsorted_io_store);
    const auto ordered_filemaps=unsorted_io_index.query(30,100*us,200*us,{{150*us,170*us}});
    assert(ordered_filemaps.size()==2&&ordered_filemaps[0]->timestamp==150*us&&
        ordered_filemaps[1]->timestamp==160*us);
    analysis::EvidencePacket io_packet(io_store,30,100*us,200*us,{}, {}, {},100*us,
        std::vector<std::pair<I,I>>{{100*us,200*us}},true,nullptr,&io_index);
    std::array<I,4> io_rows{{0,1,500000,0}};
    PerfsageFrameOutput io_output{};io_output.java_index=-1;
    io_output.auxiliary_columns[3]=io_rows.data();io_output.auxiliary_sizes[3]=io_rows.size();
    const auto io_projection=io_packet.project(io_output);
    assert(io_projection.at("io_files").items().size()==1);
    assert(io_projection.at("io_files").items()[0].at("file").text()=="dev 123:456 ino 0xfedcba9876543210");
    assert(io_projection.at("io_files").items()[0].at("file_identity_kind").text()=="device_inode");
    assert(io_projection.at("io_files").items()[0].at("estimation_method").text()==
        "io_interval_equal_share_by_filemap_event");

    cancelled=1;bool evidence_cancelled=false;
    try {
        analysis::EvidencePacket cancelled_packet(io_store,30,100*us,200*us,{}, {}, {},100*us,
            std::vector<std::pair<I,I>>{{100*us,200*us}},true,&cancelled);
    } catch(const std::runtime_error&) {evidence_cancelled=true;}
    assert(evidence_cancelled);cancelled=0;

    auto joint_store=std::make_shared<facts::Store>();
    joint_store->names[10]="app.main";joint_store->names[11]="RenderThread";
    joint_store->processes[10]=200;joint_store->processes[11]=200;
    joint_store->states[10]={{100*us,150*us,1,1,0,1},{150*us,220*us,2,2,0,3},{220*us,330*us,3,3,0,1},
        {330*us,350*us,6,6,0,3},{350*us,400*us,7,7,0,1}};
    joint_store->states[11]={{100*us,400*us,8,8,0,1}};
    joint_store->functions[10]={
        facts::Function{100*us,300*us,1,1,10,0,200,-1,"Choreographer#doFrame 7",{},false,true},
        facts::Function{150*us,220*us,2,2,10,0,200,0,"postAndWait",{},false,true},
        facts::Function{300*us,400*us,3,3,10,0,200,-1,"Choreographer#doFrame 8",{},false,true},
        facts::Function{330*us,350*us,6,6,10,0,200,2,"postAndWait",{},false,true}};
    joint_store->functions[11]={
        facts::Function{100*us,300*us,4,4,11,0,200,-1,"syncAndDrawFrame 7",{},false,true},
        facts::Function{155*us,210*us,5,5,11,0,200,0,"RenderWork",{},false,true},
        facts::Function{300*us,400*us,8,8,11,0,200,-1,"syncAndDrawFrame 8",{},false,true},
        facts::Function{335*us,348*us,9,9,11,0,200,2,"RenderWork",{},false,true}};
    SourceSet joint_sources;SourceEntry joint_source;joint_source.owner=joint_store;
    joint_source.store=joint_store.get();joint_source.descriptor["platform"]="aosp";
    joint_source.descriptor["source_id"]="joint";joint_source.descriptor["sha256"]=std::string(64,'d');
    joint_source.descriptor["trace_id"]="joint-trace";joint_source.descriptor["side"]="target";
    joint_source.descriptor["status"]="available";joint_sources.entries.push_back(joint_source);
    auto joint_query=make_scope_queries(joint_sources,policy,budget,control);
    ScopePlan joint_plan;ScopeDescriptor joint_scope;joint_scope.ordinal=0;joint_scope.source_index=0;
    joint_scope.tid=10;joint_scope.start_ns=100*us;joint_scope.end_ns=300*us;
    joint_scope.observation=observation("joint-smoke");
    joint_scope.frame_links.push_back({10,7,100*us,300*us,"observed_window_overlap_candidate"});
    joint_scope.end_ns=400*us;
    joint_scope.frame_links.push_back({10,8,300*us,400*us,"observed_window_overlap_candidate"});
    joint_plan.scopes.push_back(joint_scope);
    auto joint_measurement=measure_scopes(joint_plan,*joint_query,control);
    ComparisonPlan joint_comparison;
    auto joint_result=investigate_scopes(joint_sources,joint_plan,joint_measurement,
        joint_comparison,*joint_query,analysis_policy,budget,control);
    assert(joint_result.findings.items().size()==1);
    const auto& joint_finding=joint_result.findings.items()[0];
    assert(joint_finding.at("frame_responsibility_status").text()=="linked");
    assert(joint_finding.at("frame_responsibility").at("main_owned_ns").integer()==210*us);
    assert(joint_finding.at("frame_responsibility").at("render_owned_ns").integer()==90*us);
    // Display states retain the main thread; responsibility accounting uses
    // the existing separate analysis_states_ns field.
    assert(joint_finding.at("states_ns").at("sleep").integer()==90*us);
    assert(joint_finding.at("analysis_states_ns").at("sleep").integer()==0);
    assert(joint_finding.at("frame_components").items().size()==1);
    assert(joint_finding.at("frame_components").items()[0].at("thread_id").integer()==11);
    assert(joint_finding.at("frame_components").items()[0].at("frame_identities").items().size()==2);

    // Display-only interval selection is bounded before allocating query facts.
    std::vector<I> preview_calls;
    for(I index=0;index<1000;++index)
        preview_calls.insert(preview_calls.end(),{index*10*us,(index*10+5)*us,index,I(0),index,I(0),I(1),I(1)});
    void* preview_handle=nullptr;
    assert(perfsage_trace_thread_register(preview_calls.data(),1000,nullptr,0,&preview_handle)==0);
    const auto selected_preview=trace_preview_calls(preview_handle,10*us,5000*us,81,nullptr);
    assert(selected_preview.size()==81&&selected_preview.front()==1&&selected_preview.back()==81);
    std::uint32_t preview_cancelled=1;bool preview_stopped=false;
    try { (void)trace_preview_calls(preview_handle,10*us,5000*us,81,&preview_cancelled); }
    catch(const std::runtime_error&) {preview_stopped=true;}
    assert(preview_stopped);preview_cancelled=0;
    assert(trace_preview_calls(preview_handle,10*us,20*us,81,&preview_cancelled)==std::vector<I>{1});
    assert(trace_preview_calls(preview_handle,5*us,10*us,81,nullptr).empty());
    perfsage_trace_thread_free(preview_handle);

    std::cout<<"native analysis unit query smoke tests passed\n";
    return 0;
    } catch(const std::exception& error) {
        std::cerr<<"uncaught smoke exception: "<<error.what()<<std::endl;
        return 2;
    } catch(...) {
        std::cerr<<"uncaught non-standard smoke exception"<<std::endl;
        return 3;
    }
}
