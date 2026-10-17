#pragma once
#include <charconv>
#include <cstdint>
#include <limits>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>
#include "hitrace_name.h"

namespace perfsage {
using TransactionIdentity=std::pair<int32_t,uint64_t>;
// Parse the complete device-format tuple list atomically. A partial prefix
// must never create a sender->RS edge; uint64 indices are not signed IDs.
inline bool transaction_identities(std::string_view text,std::vector<TransactionIdentity>& output) {
    std::vector<TransactionIdentity> rows;std::set<TransactionIdentity> seen;
    auto whitespace=[](char c){return c==' '||c=='\t';};
    size_t cursor=0;
    while(cursor<text.size()) {
        auto open=text.find_first_of("[]",cursor);
        if(open==std::string_view::npos)break;
        if(text[open]!= '[')return false;
        auto close=text.find(']',open+1);
        if(close==std::string_view::npos)return false;
        auto tuple=text.substr(open+1,close-open-1);auto comma=tuple.find(',');
        if(comma==std::string_view::npos || tuple.find(',',comma+1)!=std::string_view::npos)return false;
        auto trim=[&](std::string_view value){
            while(!value.empty()&&whitespace(value.front()))value.remove_prefix(1);
            while(!value.empty()&&whitespace(value.back()))value.remove_suffix(1);
            return value;
        };
        auto pid=trim(tuple.substr(0,comma)),index=trim(tuple.substr(comma+1));
        if(pid.empty()||index.empty())return false;
        uint64_t p=0,n=0;
        auto a=std::from_chars(pid.data(),pid.data()+pid.size(),p);
        auto b=std::from_chars(index.data(),index.data()+index.size(),n);
        if(a.ec!=std::errc{}||a.ptr!=pid.data()+pid.size()||b.ec!=std::errc{}||b.ptr!=index.data()+index.size()
            ||p==0||p>static_cast<uint64_t>(std::numeric_limits<int32_t>::max()))return false;
        TransactionIdentity row{static_cast<int32_t>(p),n};
        if(!seen.insert(row).second)return false;
        rows.push_back(row);cursor=close+1;
    }
    output=std::move(rows);return true;
}

struct RsTransactionSelection {
    std::vector<TransactionIdentity> selected,deferred,index_skip;
};
// Source grammar of CheckAndUpdateTransactionIndex, not a search for arbitrary
// bracket pairs. Cache is deferred. Skip advances the cursor and may enter the
// effective batch, but does not by itself witness ordinary ordered consumption
// or immediate execution (sync transactions can be held again).
inline bool rs_transaction_selection(std::string_view raw,RsTransactionSelection& output) {
    auto text=hitrace_name(raw);
    constexpr std::string_view uni="RSMainThread::ProcessCommandUni";
    constexpr std::string_view divided="RSMainThread::ProcessCommand";
    if(text.substr(0,uni.size())==uni)text.remove_prefix(uni.size());
    else if(text.substr(0,divided.size())==divided)text.remove_prefix(divided.size());
    else return false;
    RsTransactionSelection result;std::set<TransactionIdentity> seen;
    auto trim=[&]{while(!text.empty()&&(text.front()==' '||text.front()=='\t'))text.remove_prefix(1);};
    while(!text.empty()) {
        trim();if(text.empty())break;
        auto* target=&result.selected;char close=']';
        if(text.substr(0,5)=="cache") {
            target=&result.deferred;text.remove_prefix(5);trim();
            if(text.empty()||(text.front()!='['&&text.front()!='('))return false;
            close=text.front()=='('?')':']';
        } else if(text.substr(0,7)=="skip to") {
            target=&result.index_skip;text.remove_prefix(7);trim();
        }
        if(text.empty()||text.front()!=(close==')'?'(':'['))return false;
        const auto end=text.find(close);if(end==std::string_view::npos)return false;
        // Reuse integer range/tuple validation, including the full uint64 index.
        std::string tuple(text.substr(0,end+1));tuple.front()='[';tuple.back()=']';
        std::vector<TransactionIdentity> identities;
        if(!transaction_identities(tuple,identities)||identities.size()!=1||!seen.insert(identities[0]).second)return false;
        target->push_back(identities[0]);text.remove_prefix(end+1);
    }
    output=std::move(result);return true;
}
}
