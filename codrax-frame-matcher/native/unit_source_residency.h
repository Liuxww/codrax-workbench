#pragma once
#include "fact_store.h"
#include <functional>
#include <memory>
#include <mutex>
#include <vector>
#include <map>

namespace perfsage::unit {
// Invocation-owned cache of verified fact assets. Store addresses are stable;
// a live source lease protects every borrowed row until its consumer returns.
// No source, matching population or durable identity is removed by eviction.
class SourceResidency : public std::enable_shared_from_this<SourceResidency> {
    struct Slot {
        std::shared_ptr<facts::Store> store;
        std::function<facts::Store()> reopen;
        std::size_t users=0,used=0;
        bool loaded=false;
    };
    std::vector<Slot> slots_;
    std::size_t capacity_,clock_=0,loaded_count_=0;
    std::mutex mutex_;
    std::map<const void*,std::function<void(std::size_t)>> observers_;
    void trim() {
        while(loaded_count_>capacity_) {
            std::size_t oldest=slots_.size();
            for(std::size_t i=0;i<slots_.size();++i) {
                const auto& slot=slots_[i];
                if(!slot.loaded)continue;
                if(!slot.users&&slot.reopen&&(oldest==slots_.size()||slot.used<slots_[oldest].used))oldest=i;
            }
            if(oldest==slots_.size())return;
            // Borrowing query indexes are discarded before the backing rows.
            for(const auto& observer:observers_)observer.second(oldest);
            auto& slot=slots_[oldest];
            *slot.store=facts::Store();slot.loaded=false;--loaded_count_;
        }
    }
    void release(std::size_t index) noexcept {
        std::lock_guard<std::mutex> lock(mutex_);
        --slots_[index].users;
        // Eviction runs at the next admission, where errors can propagate.
    }
public:
    SourceResidency(std::size_t count,std::size_t capacity):slots_(count),capacity_(capacity){}
    void add(std::size_t index,std::shared_ptr<facts::Store> store,std::function<facts::Store()> reopen) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto& slot=slots_.at(index);slot.store=std::move(store);slot.reopen=std::move(reopen);
        if(!slot.loaded)++loaded_count_;
        slot.loaded=true;slot.used=++clock_;trim();
    }
    std::shared_ptr<void> pin(std::size_t index) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto& slot=slots_.at(index);
        if(!slot.store)return {};
        if(!slot.loaded) {
            // Reopen performs the original integrity and source/parser checks.
            // Errors propagate; there is no reparse or silent fallback.
            auto restored=slot.reopen();
            *slot.store=std::move(restored);slot.loaded=true;++loaded_count_;
        }
        ++slot.users;slot.used=++clock_;
        try {
            trim();
            auto self=shared_from_this();
            return std::shared_ptr<void>(this,[self,index](void*){self->release(index);});
        } catch(...) {--slot.users;throw;}
    }
    // The token unregisters before the borrowing component's members die.
    std::shared_ptr<void> observe(const void* identity,std::function<void(std::size_t)> callback) {
        std::lock_guard<std::mutex> lock(mutex_);
        observers_.emplace(identity,std::move(callback));
        auto self=shared_from_this();
        return std::shared_ptr<void>(const_cast<void*>(identity),[self,identity](void*) {
            std::lock_guard<std::mutex> guard(self->mutex_);self->observers_.erase(identity);
        });
    }
};
}
