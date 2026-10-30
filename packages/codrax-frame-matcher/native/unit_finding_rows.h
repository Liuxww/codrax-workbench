#pragma once
#include "analysis_unit_contract.h"
#include <functional>

namespace perfsage::unit {
using FindingFields=std::vector<std::vector<std::string>>;
// Select owned field values, retaining present parent containers/scalars. This
// preserves missing/null/fallback behavior without copying unrelated evidence.
inline Value select_finding_fields(const Value& row,const FindingFields& paths){
    if(paths.empty())return row;
    Value selected=facts::Object{};
    for(const auto& path:paths){
        if(path.empty())throw std::invalid_argument("empty finding field path");
        const Value* source=&row;Value* target=&selected;
        for(std::size_t i=0;i<path.size();++i){
            const auto* fields=std::get_if<facts::Object>(&source->data);
            if(!fields)break;
            const auto found=fields->find(path[i]);if(found==fields->end())break;
            const auto& child=found->second;
            if(i+1==path.size()||!std::holds_alternative<facts::Object>(child.data)){
                (*target)[path[i]]=child;break;
            }
            auto& next=(*target)[path[i]];
            if(!std::holds_alternative<facts::Object>(next.data))next=facts::Object{};
            source=&child;target=&next;
        }
    }
    return selected;
}
// A synchronous population view. Disk iterators own only their current row;
// array adapters borrow the caller's immutable row for the same lifetime.
class FindingRowReader {
public:
    virtual ~FindingRowReader()=default;
    virtual std::size_t size()const=0;
    virtual std::shared_ptr<const Value> read(std::size_t)const=0;
    virtual std::shared_ptr<const Value> read_fields(std::size_t at,const FindingFields& fields)const{
        return std::make_shared<const Value>(select_finding_fields(*read(at),fields));
    }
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
class ProjectedFindingReader final:public FindingRowReader {
    const FindingRowReader& source_;FindingFields fields_;
public:
    ProjectedFindingReader(const FindingRowReader& source,FindingFields fields):source_(source),fields_(std::move(fields)){}
    std::size_t size()const override{return source_.size();}
    std::shared_ptr<const Value> read(std::size_t at)const override{return source_.read_fields(at,fields_);}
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
    std::shared_ptr<const Value> read_fields(std::size_t at,const FindingFields& fields)const override{return source_.read_fields(positions_.at(at),fields);}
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
