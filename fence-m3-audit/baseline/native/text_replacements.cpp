#include "kernel_api.h"
#include <algorithm>
#include <deque>
#include <memory>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace {
struct Node {
    std::unordered_map<unsigned char,size_t> edges;
    size_t failure=0;
    std::vector<size_t> ranks;
};
struct Replacements {
    std::vector<Node> nodes{1};
    std::vector<std::string> patterns,tokens;
    size_t next_rank(std::string_view text,size_t floor) const {
        size_t state=0,best=patterns.size();
        for (unsigned char byte:text) {
            while (state && !nodes[state].edges.count(byte)) state=nodes[state].failure;
            const auto edge=nodes[state].edges.find(byte);
            state=edge==nodes[state].edges.end()?0:edge->second;
            const auto& ranks=nodes[state].ranks;
            const auto found=std::lower_bound(ranks.begin(),ranks.end(),floor);
            if (found!=ranks.end()) best=std::min(best,*found);
            if (best==floor) break;
        }
        return best;
    }
};
struct Row {std::string value;bool changed=false;};
struct Result {std::vector<Row> rows;};

std::string replace_all(std::string_view text,const std::string& pattern,const std::string& token) {
    std::string output;size_t position=0;
    while (position<text.size()) {
        const auto found=text.find(pattern,position);
        if (found==std::string_view::npos) break;
        output.append(text.substr(position,found-position));output.append(token);
        position=found+pattern.size();
    }
    output.append(text.substr(position));return output;
}
}

PERFSAGE_KERNEL int perfsage_text_replacements_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_text_replacements_register(const char* const* patterns,const size_t* lengths,
        const char* const* tokens,const size_t* token_lengths,size_t count,void** output) try {
    if (!output || (count&&(!patterns||!lengths||!tokens||!token_lengths))) return 2;
    *output=nullptr;auto index=std::make_unique<Replacements>();
    for (size_t i=0;i<count;++i) {
        if (!lengths[i] || !patterns[i] || (token_lengths[i]&&!tokens[i])) return 2;
        index->patterns.emplace_back(patterns[i],lengths[i]);
        index->tokens.emplace_back(tokens[i]?tokens[i]:"",token_lengths[i]);
        size_t state=0;
        for (unsigned char byte:index->patterns.back()) {
            const auto edge=index->nodes[state].edges.find(byte);
            if (edge!=index->nodes[state].edges.end()) {state=edge->second;continue;}
            const auto next=index->nodes.size();index->nodes.emplace_back();
            index->nodes[state].edges.emplace(byte,next);state=next;
        }
        index->nodes[state].ranks.push_back(i);
    }
    std::deque<size_t> pending;
    for (const auto& edge:index->nodes[0].edges) pending.push_back(edge.second);
    while (!pending.empty()) {
        const auto state=pending.front();pending.pop_front();
        auto& node=index->nodes[state];
        for (const auto& edge:node.edges) {
            auto failure=node.failure;
            while (failure && !index->nodes[failure].edges.count(edge.first)) failure=index->nodes[failure].failure;
            const auto found=index->nodes[failure].edges.find(edge.first);
            if (found!=index->nodes[failure].edges.end()) failure=found->second;
            auto& child=index->nodes[edge.second];child.failure=failure;
            child.ranks.insert(child.ranks.end(),index->nodes[failure].ranks.begin(),index->nodes[failure].ranks.end());
            std::sort(child.ranks.begin(),child.ranks.end());pending.push_back(edge.second);
        }
    }
    *output=index.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL void perfsage_text_replacements_free(void* handle) {delete static_cast<Replacements*>(handle);}
PERFSAGE_KERNEL int perfsage_text_replacements_apply(const void* handle,const char* const* texts,
        const size_t* lengths,size_t count,void** output) try {
    if (!handle || !output || (count&&(!texts||!lengths))) return 2;
    *output=nullptr;const auto& index=*static_cast<const Replacements*>(handle);
    auto result=std::make_unique<Result>();result->rows.resize(count);
    for (size_t i=0;i<count;++i) {
        if (lengths[i]&&!texts[i]) return 2;
        std::string_view text(texts[i]?texts[i]:"",lengths[i]);
        size_t floor=0;
        while (floor<index.patterns.size()) {
            const auto rank=index.next_rank(text,floor);
            if (rank==index.patterns.size()) break;
            auto value=replace_all(text,index.patterns[rank],index.tokens[rank]);
            auto& row=result->rows[i];row.value=std::move(value);row.changed=true;
            text=row.value;floor=rank+1;
        }
    }
    *output=result.release();return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_text_replacements_view(const void* handle,size_t position,
        const char** output,size_t* length,int* changed) {
    if (!handle || !output || !length || !changed) return 2;
    const auto& rows=static_cast<const Result*>(handle)->rows;
    if (position>=rows.size()) return 2;
    const auto& row=rows[position];*changed=row.changed?1:0;
    *output=row.value.data();*length=row.value.size();return 0;
}
PERFSAGE_KERNEL void perfsage_text_replacements_result_free(void* handle) {delete static_cast<Result*>(handle);}
