#include "unit_source_residency.h"
#include <cassert>
#include <chrono>
#include <iostream>

using perfsage::facts::Store;
using perfsage::unit::SourceResidency;

int main() {
    auto cache=std::make_shared<SourceResidency>(8,2);
    std::vector<std::shared_ptr<Store>> stores;
    std::vector<std::size_t> evicted;
    unsigned reopened=0;
    const auto watching=cache->observe(&evicted,[&](std::size_t index){evicted.push_back(index);});
    for(std::size_t i=0;i<3;++i) {
        auto store=std::make_shared<Store>();store->event_count=100+i;stores.push_back(store);
        cache->add(i,store,[&,i]{++reopened;Store s;s.event_count=100+i;return s;});
    }
    assert(stores[0]->event_count==0&&evicted==std::vector<std::size_t>{0});
    const auto* identity=stores[0].get();
    auto held=cache->pin(0);
    assert(reopened==1&&stores[0]->event_count==100&&stores[0].get()==identity);
    for(std::size_t i=3;i<8;++i) {
        auto store=std::make_shared<Store>();store->event_count=100+i;stores.push_back(store);
        cache->add(i,store,[&,i]{++reopened;Store s;s.event_count=100+i;return s;});
        assert(stores[0]->event_count==100); // Active borrowed rows cannot be evicted.
        std::size_t resident=0;for(const auto& s:stores)resident+=s->event_count!=0;
        assert(resident==2);
    }
    held.reset();
    {const auto pin=cache->pin(1);assert(stores[1]->event_count==101);}
    assert(stores[0]->event_count==0);
    // Active borrowers may temporarily exceed capacity. A subsequent hot pin
    // must trim the released excess without invalidating the remaining row.
    auto one=cache->pin(1),seven=cache->pin(7),zero=cache->pin(0);
    one.reset();seven.reset();
    {
        const auto repeated=cache->pin(0);
        std::size_t resident=0;for(const auto& s:stores)resident+=s->event_count!=0;
        assert(resident==2&&stores[0]->event_count==100);
    }
    // Failed verified reopening must propagate and leave no active lease.
    auto failing=std::make_shared<SourceResidency>(2,1);
    auto first=std::make_shared<Store>();first->event_count=1;
    failing->add(0,first,[]()->Store{throw std::runtime_error("fact asset integrity changed");});
    failing->add(1,std::make_shared<Store>(),[]{return Store();});
    try {failing->pin(0);assert(false);}catch(const std::runtime_error& error) {
        assert(std::string(error.what())=="fact asset integrity changed");
    }
    // A cancelled reopen must not count an unloaded slot as resident or leak
    // a lease. Retrying the same slot must restore and evict normally.
    auto retry=std::make_shared<SourceResidency>(3,1);
    auto restored=std::make_shared<Store>();restored->event_count=7;
    bool cancelled=true;
    unsigned attempts=0,notifications=0;
    retry->add(0,restored,[&]{
        ++attempts;
        if(cancelled)throw std::runtime_error("cancelled during reopen");
        Store result;result.event_count=7;return result;
    });
    auto other=std::make_shared<Store>();other->event_count=8;
    auto observer=retry->observe(&notifications,[&](std::size_t index){
        assert(index==0?restored->event_count==7:other->event_count==8);
        ++notifications;
    });
    retry->add(1,other,[]{Store result;result.event_count=8;return result;});
    try {retry->pin(0);assert(false);}catch(const std::runtime_error& error) {
        assert(std::string(error.what())=="cancelled during reopen");
    }
    assert(attempts==1&&restored->event_count==0&&other->event_count==8);
    cancelled=false;
    {const auto lease=retry->pin(0);assert(restored->event_count==7&&other->event_count==0);}
    assert(attempts==2&&notifications==2);
    observer.reset();
    {const auto lease=retry->pin(1);assert(restored->event_count==0&&other->event_count==8);}
    assert(notifications==2);
    // Re-registering an already loaded slot cannot inflate resident accounting.
    retry->add(1,other,[]{Store result;result.event_count=8;return result;});
    assert(other->event_count==8);
    auto many=std::make_shared<SourceResidency>(4000,4000);
    for(std::size_t index=0;index<4000;++index) {
        auto store=std::make_shared<Store>();store->event_count=1;
        many->add(index,store,[]{Store result;result.event_count=1;return result;});
    }
    const auto start=std::chrono::steady_clock::now();
    for(std::size_t index=0;index<50000;++index) {
        const auto lease=many->pin(index%4000);assert(lease);
    }
    std::cout<<"source_residency_hot_pin sources=4000 pins=50000 elapsed_us="
             <<std::chrono::duration_cast<std::chrono::microseconds>(
                 std::chrono::steady_clock::now()-start).count()<<'\n';
}
