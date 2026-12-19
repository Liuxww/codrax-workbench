#include "analysis_evidence.h"
#include <cassert>
#include <chrono>
#include <iostream>

using namespace perfsage::facts;
using I=std::int64_t;

int main() {
    Store store;constexpr I count=300000;
    store.names={{1,"target"},{2,"shared"},{3,"shared"},{4,"sleeping"}};
    for(I tid=2;tid<=4;++tid) {
        auto& states=store.states[tid];states.reserve(count);
        for(I i=0;i<count;++i)states.push_back({i*10,i*10+10,i+1,i+2,0,
            tid==4?3:tid==3?1:i%2==0?1:2});
    }
    const std::vector<std::pair<I,I>> scopes{{count*10-35,count*10-20},{count*10-10,count*10}};
    Object expected;
    for(const auto& thread:store.states)for(const auto& state:thread.second)if(state.kind==1)
        for(const auto& span:scopes) {
            const auto left=std::max(state.start(),span.first),right=std::min(state.end(),span.second);
            if(left<right) {
                auto& value=expected[*store.thread_name(thread.first)];
                value=value.integer()+right-left;
            }
        }
    const auto started=std::chrono::steady_clock::now();
    for(int repeat=0;repeat<30;++repeat) {
        const auto result=perfsage::analysis::resource_measurements(store,1,scopes);
        assert(result.at("summary").at("competing_running_ns").json()==Value(expected).json());
    }
    std::uint32_t cancelled=1;bool rejected=false;
    try{perfsage::analysis::resource_measurements(store,1,scopes,&cancelled);}
    catch(const std::runtime_error&){rejected=true;}
    assert(rejected);
    std::cout<<"resource_queries_ms="<<std::chrono::duration<double,std::milli>(
        std::chrono::steady_clock::now()-started).count()<<'\n';
}
