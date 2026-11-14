#include "marker_semantics.h"
#include <cassert>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <random>
#include <vector>

// Frozen pre-optimization matcher: guard changes must preserve every result.
bool original(const std::string& name,bool asynchronous) {
    if(asynchronous)return true;
    static const std::regex counters(R"(^\s*(?:H:\s*)?(?:print\s*:?\s*C\b|C\s*\|))");
    static const std::regex endpoints(R"(^\s*(?:H:\s*)?(?:print\s*:?\s*[SF]\b|[SF]\s*\|))");
    return std::regex_search(name,counters)||std::regex_search(name,endpoints);
}

int main() {
    std::size_t checked=0;
    const auto check=[&](const std::string& name) {
        for(const bool async:{false,true}) {
            assert(original(name,async)==perfsage::non_stack_marker(name,async));
            ++checked;
        }
    };
    const std::vector<std::string> heads={"","H:","h:"," H: \t","\t\n\v\f\r "};
    const std::vector<std::string> tags={"C","S","F","c","s","f","printC","print S",
        "print:F","print : C","print\t:\nS","printC_","printC0","printC!",
        "Choreographer#doFrame 1","Sync","Futex","print","H:C|","C\t|"};
    const std::vector<std::string> tails={"","|1|value","  |2|",":","_","0","!","\n"};
    for(const auto& head:heads)for(const auto& tag:tags)for(const auto& tail:tails)
        check(head+tag+tail);
    for(unsigned int c=0;c<256;++c)for(const auto& head:heads)for(const auto& tag:tags) {
        const std::string byte(1,static_cast<char>(c));
        check(byte+head+tag+"|1");check(head+tag+byte+"|1");
    }
    std::mt19937 random(41213);
    for(int i=0;i<20000;++i) {
        std::string name;
        for(unsigned int j=0,n=random()%64;j<n;++j)name+=static_cast<char>(random()%256);
        check(name);
    }
    std::vector<std::string> ordinary;
    for(int i=0;i<100000;++i)ordinary.push_back("Work.function_"+std::to_string(i));
    const auto measure=[&](auto matcher) {
        const auto begin=std::chrono::steady_clock::now();
        std::uint64_t matched=0;
        for(const auto& name:ordinary)matched+=matcher(name,false);
        assert(matched==0);
        return std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
    };
    const auto before=measure(original);
    const auto after=measure(perfsage::non_stack_marker);
    std::cout<<"{\"checked\":"<<checked<<",\"ordinary_names\":"<<ordinary.size()
        <<",\"original_ms\":"<<before<<",\"guarded_ms\":"<<after<<"}\n";
}
