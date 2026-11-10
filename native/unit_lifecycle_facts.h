#pragma once
#include "analysis_unit_contract.h"

namespace perfsage::unit {
// One immutable public-lifecycle producer per native source generation.
// Caller serializes queries with the existing generation lock.
class LifecycleFactsSource {
public:
    LifecycleFactsSource(const facts::Store&,const Value& explanation_policy,const ControlView&,
        I scheduler_priority_direction=-1,I minimum_lock_wait_ns=0);
    ~LifecycleFactsSource();
    LifecycleFactsSource(const LifecycleFactsSource&)=delete;
    LifecycleFactsSource& operator=(const LifecycleFactsSource&)=delete;
    Value query(I tid,const std::vector<ThreadRange>&,const ControlView&) const;
private:
    Value query_bounded(I,const std::vector<ThreadRange>&,const ControlView&,
        std::size_t&,const std::vector<I>&,const std::vector<std::string>&) const;
    struct Data;
    std::unique_ptr<Data> data_;
};
}
