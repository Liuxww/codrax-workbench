#include "unit_source_lanes.h"
#include <algorithm>
#include <atomic>
#include <cassert>
#include <condition_variable>
#include <iostream>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>

using namespace std::chrono_literals;
struct Resource {std::string read,write;std::uintmax_t bytes=1;bool independent=true;};
Resource resource(std::size_t index) {return {std::to_string(index),"",1,true};}
struct Active {
    std::atomic<int>& count;
    explicit Active(std::atomic<int>& value):count(value){++count;}
    ~Active(){--count;}
};

void refill() {
    std::mutex mutex;std::condition_variable ready;bool tail=false;
    std::atomic<int> active{0};std::vector<std::size_t> output;
    auto load=[&](std::size_t index) {
        Active owned(active);assert(active<=2);
        if(index==0) {
            std::unique_lock<std::mutex> lock(mutex);
            if(!ready.wait_for(lock,2s,[&]{return tail;}))throw std::runtime_error("batch barrier blocked refill");
        } else if(index==2) {
            {std::lock_guard<std::mutex> lock(mutex);tail=true;}ready.notify_all();
        } else std::this_thread::sleep_for(5ms);
        return index;
    };
    perfsage::unit::load_source_lanes(8,2,8,resource,load,
        [&](std::size_t index,std::size_t value){assert(index==value);output.push_back(value);},[]{});
    assert(active==0&&tail&&output.size()==8);
    for(std::size_t index=0;index<output.size();++index)assert(output[index]==index);
}

void admission() {
    std::atomic<int> bytes{0},active{0};std::atomic<bool> first{false};std::vector<std::size_t> output;
    auto resources=[](std::size_t index) {
        if(index==0)return Resource{"a","shared",2,true};
        if(index==1)return Resource{"shared","",1,true};
        if(index==3)return Resource{"serial","",8,false};
        return Resource{std::to_string(index),"",2,true};
    };
    auto load=[&](std::size_t index) {
        Active owned(active);const auto weight=resources(index).bytes;
        const auto used=bytes.fetch_add(int(weight))+int(weight);
        if(index==3)assert(active==1&&used==8);else assert(used<=3&&active<=3);
        if(index==1)assert(first);
        std::this_thread::sleep_for(3ms);
        if(index==0)first=true;
        bytes-=int(weight);return index;
    };
    perfsage::unit::load_source_lanes(9,3,3,resources,load,
        [&](std::size_t index,std::size_t value){assert(index==value);output.push_back(value);},[]{});
    assert(active==0&&bytes==0&&output.size()==9);
}

void cleanup() {
    std::atomic<int> active{0};int checks=0;
    auto slow=[&](std::size_t index){Active owned(active);std::this_thread::sleep_for(30ms);return index;};
    try {
        perfsage::unit::load_source_lanes(9,2,2,resource,slow,[](auto,auto){},
            [&]{if(++checks==2)throw std::runtime_error("cancel");});
        assert(false);
    } catch(const std::runtime_error& error) {assert(std::string(error.what())=="cancel");}
    assert(active==0);
    auto fail=[&](std::size_t index)->std::size_t {
        Active owned(active);std::this_thread::sleep_for(index==0?30ms:1ms);
        throw std::runtime_error(index==0?"earlier":"later");
    };
    try {perfsage::unit::load_source_lanes(9,2,2,resource,fail,[](auto,auto){},[]{});assert(false);}
    catch(const std::runtime_error& error) {assert(std::string(error.what())=="earlier");}
    assert(active==0);
    try {
        perfsage::unit::load_source_lanes(2,2,2,resource,slow,
            [](auto,auto){throw std::runtime_error("publish");},[]{});assert(false);
    } catch(const std::runtime_error& error) {assert(std::string(error.what())=="publish");}
    assert(active==0);
    int validations=0;
    perfsage::unit::load_source_lanes(3,1,1,[&](std::size_t index){++validations;return resource(index);},
        [](auto index){return index;},[](auto index,auto value){assert(index==value);},[]{});
    assert(validations==0);
}

void completed_path_is_retained_until_publication() {
    std::atomic<bool> published{false};
    auto resources=[](std::size_t index) {
        if(index==1)return Resource{"input","cache",1,true};
        if(index==2)return Resource{"cache","",1,true};
        return resource(index);
    };
    auto load=[&](std::size_t index) {
        if(index==0)std::this_thread::sleep_for(30ms);
        if(index==2)assert(published);
        return index;
    };
    perfsage::unit::load_source_lanes(3,2,2,resources,load,
        [&](auto index,auto value){assert(index==value);if(index==1)published=true;},[]{});
    assert(published);
}

void completed_results_are_bounded() {
    std::mutex mutex;std::condition_variable changed;
    bool release_head=false;std::size_t started=0,published=0;
    std::atomic<int> live{0},peak{0};
    struct Payload {
        std::atomic<int>& live;
        Payload(std::atomic<int>& count,std::atomic<int>& maximum):live(count) {
            const auto current=++live;auto previous=maximum.load();
            while(previous<current&&!maximum.compare_exchange_weak(previous,current)){}
        }
        ~Payload(){--live;}
    };
    auto load=[&](std::size_t index) {
        {std::unique_lock<std::mutex> lock(mutex);++started;changed.notify_all();
            if(index==0)changed.wait(lock,[&]{return release_head;});}
        return std::make_unique<Payload>(live,peak);
    };
    auto work=std::async(std::launch::async,[&]{
        perfsage::unit::load_source_lanes(20,2,20,resource,load,
            [&](auto index,auto owner){assert(index==published++);assert(owner);},[]{});
    });
    {
        std::unique_lock<std::mutex> lock(mutex);
        assert(changed.wait_for(lock,2s,[&]{return started>=4;}));
        // With the first source held, a fifth start would violate the window.
        assert(!changed.wait_for(lock,30ms,[&]{return started>4;}));
        assert(started==4&&live<=3);release_head=true;
    }
    changed.notify_all();work.get();
    assert(published==20&&live==0&&peak<=4);
}

void compact_results_do_not_block_refill() {
    std::mutex mutex;std::condition_variable changed;bool tail=false;
    std::atomic<int> active{0};std::size_t published=0;
    auto load=[&](std::size_t index) {
        Active owner(active);assert(active<=2);
        if(index==0) {
            std::unique_lock<std::mutex> lock(mutex);
            if(!changed.wait_for(lock,2s,[&]{return tail;}))
                throw std::runtime_error("compact planning results blocked the source frontier");
        } else if(index==11) {
            {std::lock_guard<std::mutex> lock(mutex);tail=true;}changed.notify_all();
        }
        return index;
    };
    perfsage::unit::load_source_lanes(12,2,12,resource,load,
        [&](auto index,auto value){assert(index==published++&&index==value);},[]{},12);
    assert(tail&&published==12&&active==0);
}

int main() {
    refill();admission();cleanup();completed_path_is_retained_until_publication();
    completed_results_are_bounded();
    compact_results_do_not_block_refill();
    auto load=[](std::size_t index){std::this_thread::sleep_for(index%5==0?60ms:5ms);return index;};
    const auto start=std::chrono::steady_clock::now();
    // Controlled reference of the prior four-source join barrier, not a Trace benchmark.
    for(std::size_t begin=0;begin<20;begin+=4) {
        std::vector<std::thread> group;
        for(std::size_t offset=1;offset<4;++offset)group.emplace_back([&,offset]{load(begin+offset);});
        load(begin);for(auto& worker:group)worker.join();
    }
    const auto middle=std::chrono::steady_clock::now();
    perfsage::unit::load_source_lanes(20,4,20,resource,load,[](auto index,auto value){assert(index==value);},[]{});
    const auto end=std::chrono::steady_clock::now();
    std::cout<<"{\"baseline_ms\":"<<std::chrono::duration<double,std::milli>(middle-start).count()
             <<",\"continuous_ms\":"<<std::chrono::duration<double,std::milli>(end-middle).count()<<"}\n";
}
