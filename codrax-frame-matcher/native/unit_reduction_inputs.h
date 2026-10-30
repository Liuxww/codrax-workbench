#pragma once
#include "analysis_unit_contract.h"
#include "unit_finding_rows.h"
#include <initializer_list>
#include <memory>
#include <vector>
#include <optional>

namespace perfsage::unit {
// Global row payloads are immutable private spill records. Only sorted keys
// and offsets survive between passes; an iterator owns one decoded row.
// Writes use the existing 64 KiB JSON stream and checked 64-bit offsets; a
// failed write never replaces the prior committed key. clear/destruction close
// the OS-managed private file, including during exception unwinding.
class ReductionRowMap {
    struct Impl;
    std::unique_ptr<Impl> impl_;
public:
    ReductionRowMap(const ControlView&,std::string_view workspace,bool spill);
    ~ReductionRowMap();
    std::optional<Value> get(const std::string&)const;
    std::optional<Value> get_fields(const std::string&,const FindingFields&)const;
    void put(const std::string&,const Value&);
    void clear();
    struct Iterator {
        const ReductionRowMap* source;std::size_t position;
        mutable std::optional<std::pair<std::string,Value>> current;
        const std::pair<std::string,Value>& operator*()const;
        Iterator& operator++(){current.reset();++position;return *this;}
        bool operator!=(const Iterator& other)const{return position!=other.position;}
    };
    Iterator begin()const;
    Iterator end()const;
};
// Complete, ordered findings remain in the existing private row store. Only
// canonical hashes and ordinals are resident; hash collisions read full rows.
class ReductionFindings final:public FindingRowEditor {
    struct Impl;std::unique_ptr<Impl> impl_;
public:
    ReductionFindings(const ControlView&,std::string_view workspace);
    ~ReductionFindings();
    std::size_t size()const override;
    std::shared_ptr<const Value> read(std::size_t)const override;
    std::shared_ptr<const Value> read_fields(std::size_t,const FindingFields&)const override;
    bool append(const Value&,bool deduplicate);
    void transform(const std::function<void(Value&)>&)override;
};
// Private immutable byte snapshots, not facts or a new checkpoint format.
// The verification barrier captures the exact verified bytes before releasing
// a parsed input. Later passes cannot observe changes to the public checkpoint.
class ReductionInputStore {
    struct Impl;
    std::unique_ptr<Impl> impl_;
public:
    ReductionInputStore(std::size_t,const ControlView&,std::string_view workspace={});
    ~ReductionInputStore();
    ReductionInputStore(const ReductionInputStore&)=delete;
    ReductionInputStore& operator=(const ReductionInputStore&)=delete;
    void capture(std::size_t,std::string_view,std::string_view verified_digest);
    Value load(std::size_t)const;
    // Main reducer consumes receipt metadata/payload and the matching contract;
    // full analysis and recovery budgets remain in the verified snapshot.
    Value reduction_input(std::size_t)const;
    bool identical_bytes(std::size_t,std::size_t)const;
    Value analysis(std::size_t,const std::vector<std::string>& fields={})const;
};

// A synchronous read view: each iterator owns only its current document.
// In-memory inputs retain the existing explicit embedded/legacy contract.
class ReductionAnalyses {
    const ReductionInputStore* store_;
    struct Entry {const Value* value;std::size_t position;};
    std::vector<Entry> entries_;
public:
    explicit ReductionAnalyses(const ReductionInputStore* store=nullptr):store_(store){}
    void push_back(const Value* value,std::size_t position){entries_.push_back({store_?nullptr:value,position});}
    std::size_t size()const noexcept{return entries_.size();}
    bool empty()const noexcept{return entries_.empty();}
    std::shared_ptr<const Value> read(std::size_t,const std::vector<std::string>& fields={})const;
    struct Range {
        const ReductionAnalyses* source;
        std::vector<std::string> fields;
        struct Iterator {
            const Range* range;std::size_t position;
            mutable std::shared_ptr<const Value> current;
            const Value* operator*()const;
            Iterator& operator++(){current.reset();++position;return *this;}
            bool operator!=(const Iterator& other)const{return position!=other.position;}
        };
        Iterator begin()const{return {this,0,{}};}
        Iterator end()const{return {this,source->size(),{}};}
    };
    Range select(std::initializer_list<const char*> fields={})const;
};
// Runtime IO location only; not part of frozen analysis/cache identity.
Value reduce_receipts_in_workspace(const Value&,const Value&,const ControlView&,std::string_view,
    ReductionFindings* findings=nullptr);
}
