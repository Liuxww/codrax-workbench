#pragma once
#include "fact_store.h"
#include <functional>

namespace perfsage::unit::detail {
// Precondition: finite, valid JSON Values admitted by parse_json / the native
// fact encoding boundary. This is not a validator for fabricated NaN/Infinity
// trees; equality may stop at the first mismatch, as ordinary comparison does.
// Equality is the existing canonical Value::json equality, not variant or
// numeric-value equality. In particular 1 and 1.0 remain distinct, while an
// IdentityInteger and an int64 with the same decimal encoding remain equal.
// Only numeric leaves need the serializer's versioned spelling; strings and
// containers are compared/hashed directly without materializing full JSON.
inline bool canonical_value_equal(const facts::Value& left,const facts::Value& right) {
    using V=facts::Value;
    if(const auto* a=std::get_if<V::Array>(&left.data)) {
        const auto* b=std::get_if<V::Array>(&right.data);
        if(!b||a->size()!=b->size())return false;
        for(std::size_t i=0;i<a->size();++i)if(!canonical_value_equal((*a)[i],(*b)[i]))return false;
        return true;
    }
    if(const auto* a=std::get_if<V::Object>(&left.data)) {
        const auto* b=std::get_if<V::Object>(&right.data);
        if(!b||a->size()!=b->size())return false;
        auto j=b->begin();
        for(const auto& i:*a) {
            if(i.first!=j->first||!canonical_value_equal(i.second,j->second))return false;
            ++j;
        }
        return true;
    }
    if(const auto* a=std::get_if<std::string>(&left.data)) {
        const auto* b=std::get_if<std::string>(&right.data);return b&&*a==*b;
    }
    if(const auto* a=std::get_if<bool>(&left.data)) {
        const auto* b=std::get_if<bool>(&right.data);return b&&*a==*b;
    }
    if(left.null())return right.null();
    if(const auto* a=std::get_if<std::int64_t>(&left.data))
        if(const auto* b=std::get_if<std::int64_t>(&right.data))return *a==*b;
    // Container/type mismatch is cheap. Number spellings are small and use the
    // SAME formatter as persistence (including double -0 and wide identities).
    if(std::holds_alternative<V::Array>(right.data)||std::holds_alternative<V::Object>(right.data)||
       std::holds_alternative<std::string>(right.data)||std::holds_alternative<bool>(right.data)||right.null())return false;
    return left.json()==right.json();
}
inline std::size_t canonical_value_hash(const facts::Value& value) {
    using V=facts::Value;
    const auto mix=[](std::size_t seed,std::size_t part) {
        return seed^(part+std::size_t(0x9e3779b9)+(seed<<6)+(seed>>2));
    };
    if(value.null())return 0x101;
    if(const auto* p=std::get_if<bool>(&value.data))return *p?0x103:0x102;
    if(const auto* p=std::get_if<std::string>(&value.data))return mix(0x104,std::hash<std::string>{}(*p));
    if(const auto* p=std::get_if<V::Array>(&value.data)) {
        auto hash=mix(0x105,p->size());
        for(const auto& child:*p)hash=mix(hash,canonical_value_hash(child));
        return hash;
    }
    if(const auto* p=std::get_if<V::Object>(&value.data)) {
        auto hash=mix(0x106,p->size());
        for(const auto& child:*p) {
            hash=mix(hash,std::hash<std::string>{}(child.first));
            hash=mix(hash,canonical_value_hash(child.second));
        }
        return hash;
    }
    return mix(0x107,std::hash<std::string>{}(value.json()));
}
}
