#pragma once
#include "fact_store.h"
#include <algorithm>
#include <array>
#include <limits>
#include <memory>
#include <stdexcept>

namespace perfsage::analysis {
// A source-local time index, built lazily for the same families the resource
// query actually consumes. Positions preserve the original event order.
class ResourceMeasurementIndex {
public:
    enum Family {interrupts,idle,io,file_io,bio,binder,filemap,block_requests,family_count};
    struct Selection {
        std::vector<std::size_t> positions;
        std::size_t count=0;
        bool indexed=false;
        struct Iterator {
            const Selection* selection;std::size_t position;
            std::size_t operator*()const{return selection->indexed?selection->positions[position]:position;}
            Iterator& operator++(){++position;return *this;}
            bool operator!=(const Iterator& other)const{return position!=other.position;}
        };
        Iterator begin()const{return {this,0};}
        Iterator end()const{return {this,count};}
    };
private:
    using I=std::int64_t;
    struct Row {I start,end;std::size_t position;};
    struct Axis {std::vector<Row> rows;std::vector<I> maximum_end;std::size_t leaves=1;};
    // Only internal pruning needs maximum ends. A leaf covers a short run
    // of sorted rows; its exact half-open matches are read from the rows.
    static constexpr std::size_t rows_per_leaf=16;
    const facts::Store* store_;
    mutable std::array<std::unique_ptr<Axis>,family_count> axes_;
    mutable std::map<I,Axis> function_axes_;
    static void poll(const std::uint32_t* stop,std::size_t position=0) {
        const volatile std::uint32_t* flag=stop;
        if((position&4095u)==0u&&flag&&*flag)throw std::runtime_error("native resource index cancelled");
    }
    const Axis& axis(Family family,const std::uint32_t* stop)const {
        auto& saved=axes_.at(family);if(saved)return *saved;
        auto next=std::make_unique<Axis>();
        const auto append=[&](I start,I end,std::size_t position) {
            poll(stop,position);
            if(start>=0&&end>start)next->rows.push_back({start,end,position});
        };
        if(family==file_io) {
            const auto& rows=store_->file_io_rows();
            for(std::size_t i=0;i<rows.size();++i)append(rows[i].start,rows[i].end,i);
        } else if(family==bio) {
            const auto& rows=store_->bio_latency_rows();
            for(std::size_t i=0;i<rows.size();++i)append(rows[i].start,rows[i].end,i);
        } else if(family==binder) {
            const auto rows=store_->event_rows("binder_pairs");
            for(std::size_t i=0;i<rows.size();++i)
                append(rows[i].at("start_ns").integer(-1),rows[i].at("end_ns").integer(-1),i);
        } else if(family==filemap||family==block_requests) {
            const auto rows=store_->event_rows(family==filemap?"filemap_events":"block_requests");
            for(std::size_t i=0;i<rows.size();++i) {
                const auto row=rows[i];
                if(family==filemap) {
                    const auto stamp=row.at("timestamp_ns").integer(-1);
                    if(stamp<(std::numeric_limits<I>::max)())append(stamp,stamp+1,i);
                } else if(row.at("status").text()=="complete"&&row.at("error").integer(-1)==0) {
                    append(row.at("start_ns").integer(-1),row.at("end_ns").integer(-1),i);
                }
            }
        } else {
            const auto rows=store_->event_rows(family==interrupts?"interrupt_intervals":family==idle?"cpu_idle_intervals":"io_intervals");
            for(std::size_t i=0;i<rows.size();++i)
                append(rows[i].at("start_ns").integer(-1),rows[i].at("end_ns").integer(-1),i);
        }
        build(*next,stop);
        poll(stop);saved=std::move(next);return *saved;
    }
    static void build(Axis& axis,const std::uint32_t* stop) {
        std::size_t comparisons=0;
        const auto less=[&](const Row& a,const Row& b) {
            poll(stop,comparisons++);return a.start!=b.start?a.start<b.start:a.position<b.position;
        };
        if(!std::is_sorted(axis.rows.begin(),axis.rows.end(),less))std::sort(axis.rows.begin(),axis.rows.end(),less);
        const auto blocks=(axis.rows.size()+rows_per_leaf-1)/rows_per_leaf;
        while(axis.leaves<blocks)axis.leaves*=2;
        axis.maximum_end.assign(axis.leaves*2,-1);
        for(std::size_t i=0;i<axis.rows.size();++i) {
            poll(stop,i);
            auto& maximum=axis.maximum_end[axis.leaves+i/rows_per_leaf];
            maximum=std::max(maximum,axis.rows[i].end);
        }
        for(std::size_t i=axis.leaves;i-->1;) {
            poll(stop,i);axis.maximum_end[i]=std::max(axis.maximum_end[i*2],axis.maximum_end[i*2+1]);
        }
    }
    static void visit(const Axis& axis,std::size_t node,std::size_t left,std::size_t right,
            std::size_t upper,I start,Selection& result,std::size_t& visited,const std::uint32_t* stop) {
        poll(stop,visited++);
        if(left*rows_per_leaf>=upper||axis.maximum_end[node]<=start)return;
        if(right-left==1){
            const auto limit=std::min(upper,right*rows_per_leaf);
            for(auto i=left*rows_per_leaf;i<limit;++i){
                poll(stop,visited++);
                if(axis.rows[i].end>start)result.positions.push_back(axis.rows[i].position);
            }
            return;
        }
        const auto middle=left+(right-left)/2;
        visit(axis,node*2,left,middle,upper,start,result,visited,stop);
        visit(axis,node*2+1,middle,right,upper,start,result,visited,stop);
    }
    template<class Scopes>
    static Selection select(const Axis& indexed,const Scopes& scopes,const std::uint32_t* stop) {
        poll(stop);Selection result;result.indexed=true;
        std::size_t visited=0;
        for(const auto& scope:scopes) {
            const auto end=std::lower_bound(indexed.rows.begin(),indexed.rows.end(),scope.second,
                [](const Row& row,I stamp){return row.start<stamp;});
            const auto stop_at=std::size_t(end-indexed.rows.begin());
            visit(indexed,1,0,indexed.leaves,stop_at,scope.first,result,visited,stop);
        }
        std::sort(result.positions.begin(),result.positions.end(),[&](auto a,auto b){poll(stop,visited++);return a<b;});
        result.positions.erase(std::unique(result.positions.begin(),result.positions.end()),result.positions.end());
        result.count=result.positions.size();return result;
    }
public:
    explicit ResourceMeasurementIndex(const facts::Store& store):store_(&store){}
    bool bound(const facts::Store& store)const noexcept{return store_==&store;}
    static Selection all(std::size_t count){return {{},count,false};}
    Selection select(Family family,const std::vector<std::pair<I,I>>& scopes,const std::uint32_t* stop)const {
        return select(axis(family,stop),scopes,stop);
    }
    Selection select_functions(I tid,I start,I end,const std::uint32_t* stop)const {
        auto saved=function_axes_.find(tid);
        if(saved==function_axes_.end()) {
            Axis next;
            const auto& functions=store_->function_rows(tid);
            for(std::size_t i=0;i<functions.size();++i) {
                poll(stop,i);
                const auto& row=functions[i];
                if(row.closed&&!row.asynchronous&&row.end()>row.start())next.rows.push_back({row.start(),row.end(),i});
            }
            build(next,stop);
            saved=function_axes_.emplace(tid,std::move(next)).first;
        }
        return select(saved->second,std::array{std::pair{start,end}},stop);
    }
};
}
