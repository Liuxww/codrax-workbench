#include "analysis_unit_contract.h"
#include "state_source.h"
#include "trace_engine.h"
#include "unit_investigation.h"

#include <array>
#include <cstdint>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>

namespace {
using I=std::int64_t;
void require(bool condition,const char* detail){
    if(!condition)throw std::runtime_error(detail);
}
struct Handle {
    void* value=nullptr;
    void (*release)(void*);
    explicit Handle(void (*callback)(void*)):release(callback){}
    ~Handle(){if(value)release(value);}
};
void registration_contract(){
    I calls[]={0,100,1,0,0,0,2,1};
    const I states[]={0,100,0};const I tid=10,position=-1;
    const I* rows=states;const std::size_t count=1;
    Handle source(perfsage_state_source_free);
    require(perfsage_state_source_update(nullptr,&tid,&rows,&count,&position,1,&source.value)==0,
        "state source registration failed");
    for(const bool shared:{false,true}){
        const auto create=[&](I* input,std::size_t size,void** result){
            return shared?perfsage_trace_thread_from_source(input,size,source.value,0,result):
                perfsage_trace_thread_register(input,size,states,1,result);
        };
        for(I work=0;work<=2;++work){
            calls[6]=work;Handle thread(perfsage_trace_thread_free);
            require(create(calls,1,&thread.value)==0,"valid work kind was rejected");
            const I scopes[]={0,100,0};Handle result(perfsage_trace_result_free);
            require(perfsage_source_scope_query(thread.value,nullptr,-1,scopes,1,&result.value)==0,
                "registered thread query failed");
            const I* packet=nullptr;std::size_t size=0;
            require(perfsage_trace_result_view(result.value,2,&packet,&size)==0&&size==9,
                "function query packet is missing");
            require(packet[7]==work&&packet[2]==100,"work kind or Running duration changed in query");
        }
        for(const I invalid:{I(-1),I(3)}){
            calls[6]=invalid;Handle thread(perfsage_trace_thread_free);
            require(create(calls,1,&thread.value)==2&&thread.value==nullptr,
                "invalid work kind must remain rejected without publishing an owner");
        }
        calls[6]=2;calls[7]=2;Handle invalid(perfsage_trace_thread_free);
        require(create(calls,1,&invalid.value)==2&&invalid.value==nullptr,
            "invalid marker completeness must remain rejected");calls[7]=1;
        Handle empty(perfsage_trace_thread_free);
        require(create(nullptr,0,&empty.value)==0,"state-only thread was rejected");
    }
}
void native_adapter_contract(){
    using namespace perfsage;
    using namespace perfsage::unit;
    auto store=std::make_shared<facts::Store>();
    store->names[10]="main";store->states[10]={{0,100,1,2,0,1}};
    store->functions[10]={
        facts::Function{0,100,1,2,10,-1,10,-1,"binder transaction",{},false,true},
        facts::Function{20,70,3,4,10,-1,10,0,"decode reply",{},false,true}};
    SourceSet sources;SourceEntry source;source.owner=store;source.store=store.get();
    source.descriptor=facts::Object{{"source_id","binder-work-regression"}};
    sources.entries.push_back(std::move(source));
    std::uint32_t cancelled=0;ControlView control{&cancelled};
    facts::Value policy=facts::Value::object(),budget=facts::Value::object();
    auto query=make_scope_queries(sources,policy,budget,control);
    ScopeRequest request;request.source_index=0;request.tid=10;request.profile="all";
    request.ranges={{10,0,100}};
    const auto evidence=query->query(request);
    require(evidence&&evidence->calls.size==18,"native adapter did not retain both functions");
    require(evidence->calls.data[7]==2&&evidence->calls.data[16]==1,
        "native adapter did not preserve Binder/ordinary work kinds");
    require(evidence->states_ns[0]==100&&evidence->unknown_ns==0,
        "scheduler coverage changed while registering Binder work");
    bool wrapper=false,child=false;
    for(std::size_t i=0;i<evidence->names.size;++i){
        const auto* measurement=evidence->function_loads.data+i*6;
        if(evidence->names.data[i]=="binder transaction"){
            wrapper=true;require(measurement[2]==100&&measurement[3]==0&&measurement[5]==0,
                "Binder wrapper must retain inclusive time without exclusive work attribution");
        }else if(evidence->names.data[i]=="decode reply"){
            child=true;require(measurement[2]==50&&measurement[3]==50&&measurement[5]==1,
                "ordinary child work must remain attributable");
        }
    }
    require(wrapper&&child,"native adapter lost source names");
}
}
int main(){
    try{registration_contract();native_adapter_contract();
        std::cout<<"native Binder work registration tests passed\n";return 0;
    }catch(const std::exception& error){std::cerr<<error.what()<<'\n';return 1;}
}
