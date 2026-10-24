#pragma once
#include "analysis_unit_contract.h"
#include <functional>

namespace perfsage::unit {
// A synchronous population view. Disk iterators own only their current row;
// array adapters borrow the caller's immutable row for the same lifetime.
class FindingRowReader {
public:
    virtual ~FindingRowReader()=default;
    virtual std::size_t size()const=0;
    virtual std::shared_ptr<const Value> read(std::size_t)const=0;
    struct Iterator {
        const FindingRowReader* source;std::size_t position;
        mutable std::shared_ptr<const Value> current;
        const Value& operator*()const{if(!current)current=source->read(position);return *current;}
        Iterator& operator++(){current.reset();++position;return *this;}
        bool operator!=(const Iterator& other)const{return position!=other.position;}
    };
    Iterator begin()const{return {this,0,{}};}
    Iterator end()const{return {this,size(),{}};}
};
class ArrayFindingReader:public FindingRowReader {
protected:
    const facts::Array* rows_;
public:
    explicit ArrayFindingReader(const Value& value):rows_(std::get_if<facts::Array>(&value.data)){}
    std::size_t size()const override{return rows_?rows_->size():0;}
    std::shared_ptr<const Value> read(std::size_t at)const override{
        if(!rows_)throw std::out_of_range("finding row outside array");
        return std::shared_ptr<const Value>(&rows_->at(at),[](const Value*){});
    }
};
class FindingRowEditor:public FindingRowReader {
public:
    virtual void transform(const std::function<void(Value&)>&)=0;
};
class SelectedFindingReader final:public FindingRowReader {
    const FindingRowReader& source_;const std::vector<std::size_t>& positions_;
public:
    SelectedFindingReader(const FindingRowReader& source,const std::vector<std::size_t>& positions):source_(source),positions_(positions){}
    std::size_t size()const override{return positions_.size();}
    std::shared_ptr<const Value> read(std::size_t at)const override{return source_.read(positions_.at(at));}
};
class ArrayFindingEditor final:public FindingRowEditor {
    Value& value_;
public:
    explicit ArrayFindingEditor(Value& value):value_(value){}
    std::size_t size()const override{return ArrayFindingReader(value_).size();}
    std::shared_ptr<const Value> read(std::size_t at)const override{return ArrayFindingReader(value_).read(at);}
    void transform(const std::function<void(Value&)>& edit)override{
        if(auto* rows=std::get_if<facts::Array>(&value_.data))for(auto& row:*rows)edit(row);
    }
};
}
