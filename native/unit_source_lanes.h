#pragma once

#include <chrono>
#include <cstdint>
#include <exception>
#include <future>
#include <map>
#include <optional>
#include <string>
#include <system_error>
#include <type_traits>
#include <utility>
#include <vector>

namespace perfsage::unit {

// Scheduling only: resource_for owns path/byte admission, load owns parsing,
// and publish receives results in input order. Async futures join on unwind.
template<class ResourceFor,class Load,class Publish,class Check>
void load_source_lanes(std::size_t count,std::size_t workers,std::uintmax_t limit,
                       ResourceFor resource_for,Load load,Publish publish,Check check,
                       std::size_t result_window=0) {
    if(workers<=1) {
        for(std::size_t index=0;index<count;++index) {check();publish(index,load(index));}
        return;
    }
    using Resource=std::invoke_result_t<ResourceFor,std::size_t>;
    using Loaded=std::invoke_result_t<Load,std::size_t>;
    struct Slot {std::size_t index;Resource resource;std::future<Loaded> future;};
    std::vector<std::optional<Loaded>> values(count);
    std::vector<std::exception_ptr> errors(count);
    std::vector<bool> done(count,false);
    std::vector<std::optional<Resource>> held(count);
    std::map<std::string,std::size_t> readers,writers;
    // Destroy active futures before the result buffers and caller's loaders.
    std::vector<Slot> active;active.reserve(workers);
    std::optional<Resource> candidate;
    std::size_t next=0,published=0;
    // A slow head must not let finished later Stores accumulate without
    // bound. One extra wave preserves refill while bounding unpublished
    // owners, independently of the active parser byte allowance.
    // Compact planning results may use the full input frontier; parser callers
    // retain the bounded Store lookahead unless explicitly overridden.
    const auto lookahead=result_window?result_window:(workers>count/2?count:workers*2);
    std::uintmax_t bytes=0;
    bool failed=false;
    auto hold=[&](std::size_t index,const Resource& resource) {
        held[index]=resource;++readers[resource.read];
        if(!resource.write.empty())++writers[resource.write];
    };
    auto release=[&](std::size_t index) {
        if(!held[index])return;
        const auto& resource=*held[index];
        if(--readers.at(resource.read)==0)readers.erase(resource.read);
        if(!resource.write.empty()&&--writers.at(resource.write)==0)writers.erase(resource.write);
        held[index].reset();
    };
    auto receive=[&](Slot& slot) {
        try {values[slot.index].emplace(slot.future.get());}
        catch(...) {errors[slot.index]=std::current_exception();failed=true;}
        done[slot.index]=true;bytes-=slot.resource.bytes;
    };
    auto synchronous=[&](std::size_t index) {
        try {values[index].emplace(load(index));}
        catch(...) {errors[index]=std::current_exception();failed=true;}
        done[index]=true;
    };
    while(published<count) {
        for(auto it=active.begin();it!=active.end();) {
            if(it->future.wait_for(std::chrono::milliseconds(0))==std::future_status::ready) {
                receive(*it);it=active.erase(it);
            } else ++it;
        }
        while(published<count&&done[published]) {
            if(errors[published])std::rethrow_exception(errors[published]);
            publish(published,std::move(*values[published]));values[published].reset();
            release(published++);
        }
        if(published==count)break;
        try {check();}
        catch(...) {
            const auto control_error=std::current_exception();
            // Cancellation must drain every borrowed loader. Preserve the
            // earliest source failure, as the previous joined batches did.
            for(auto& slot:active)receive(slot);
            active.clear();
            for(auto index=published;index<next;++index)
                if(errors[index])std::rethrow_exception(errors[index]);
            std::rethrow_exception(control_error);
        }
        while(!failed&&next<count&&active.size()<workers&&next-published<lookahead) {
            if(!candidate)candidate.emplace(resource_for(next));
            const auto& resource=*candidate;
            if(!resource.independent||resource.bytes>limit) {
                if(!active.empty())break;
                synchronous(next++);candidate.reset();break;
            }
            if(resource.bytes>limit-bytes)break;
            // Retain path ownership through ordered publication, including
            // completed Stores waiting for an earlier source. Byte allowance
            // tracks parser temporaries only and returns at compute completion.
            const bool conflict=writers.count(resource.read)||(!resource.write.empty()&&
                (writers.count(resource.write)||readers.count(resource.write)));
            if(conflict)break;
            const auto index=next;
            hold(index,resource);
            try {
                auto future=std::async(std::launch::async,[&,index]{return load(index);});
                active.push_back(Slot{index,resource,std::move(future)});bytes+=resource.bytes;
            } catch(const std::system_error&) {
                // A failed launch owns no parser: execute that slot once on
                // the caller, within the already available resource budget.
                synchronous(index);++next;candidate.reset();break;
            }
            ++next;candidate.reset();
        }
        if(!active.empty())active.front().future.wait_for(std::chrono::milliseconds(1));
    }
}

} // namespace perfsage::unit
