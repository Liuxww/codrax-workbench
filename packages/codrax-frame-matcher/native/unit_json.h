#pragma once
#include "fact_store.h"
#include <string_view>
#include <functional>

namespace perfsage::unit {
struct ControlView;
// Boundary documents only. Never serialize native facts between compute stages.
// file_identity/local_copy_identity preserve arbitrary precision integer tokens
// exactly. Computational numbers retain the signed int64 validation boundary.
facts::Value parse_json(std::string_view);
// Previously verified private snapshot bytes; still poll during JSON parsing.
facts::Value parse_verified_json(std::string_view,const ControlView&);
facts::Value parse_verified_checkpoint(std::string_view,const ControlView&);
// Lossless storage aliases only; logical results and mutable read ownership stay intact.
facts::Value compact_checkpoint_subtrees(facts::Value&,const ControlView&,const facts::Array& prefix={});
void restore_checkpoint_subtrees(facts::Value&,const facts::Value&,const ControlView&,
    const facts::Array& prefix={},bool selected=false);
std::string sha256_bytes(std::string_view);
std::string stable_identity(std::string_view prefix,const facts::Value&);
// Python stable_id compatibility for identities made from strings, integers,
// booleans, nulls and containers. Floating measurements are deliberately
// rejected: they require the producer's versioned number normalization.
std::string stable_integer_identity(std::string_view prefix,const facts::Value&);
// Read, hash and parse the SAME immutable derived-result bytes. No reopen after
// integrity verification and no Trace parsing. Used by the native reducer.
facts::Value read_verified_receipt(const facts::Value& reference);
facts::Value read_verified_receipt(const facts::Value& reference,const ControlView&);
facts::Value read_verified_receipt(const facts::Value& reference,const ControlView&,
    const std::function<void(std::string_view)>& snapshot);
}
