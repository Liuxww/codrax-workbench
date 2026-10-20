#include "unit_json.h"

#include <cstdint>
#include <cstring>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>

// Optional input: IEEE-754 binary64 bits in hexadecimal, then the frozen Python
// json.dumps/sha256 identity. Run against both normal and integer-only charconv
// builds; no Python callback participates in the native identity calculation.
int main(){
    using perfsage::facts::Value;
    using perfsage::unit::stable_identity;
    const struct {std::uint64_t bits;const char* identity;} cases[]={
        {0x0000000000000000ULL,"float-8aed642bf5118b9d"},
        {0x8000000000000000ULL,"float-c26617c7ccbcaa66"},
        {0x3ff0000000000000ULL,"float-d0ff5974b6aa52cf"},
        {0xbff0000000000000ULL,"float-f006c4915bce75dd"},
        {0x3fb999999999999aULL,"float-14be4b45f18e0d8c"},
        {0xbfb999999999999aULL,"float-ffe616e28103a848"},
        {0x0000000000000001ULL,"float-c46e7ca1be4c8734"},
        {0x0000000000000002ULL,"float-5aab72c34bfe5b10"},
        {0x000fffffffffffffULL,"float-e702bc3dff32cd2d"},
        {0x0010000000000000ULL,"float-8d51a73768cb59d1"},
        {0x0010000000000001ULL,"float-d196cad015c972ce"},
        {0x7fefffffffffffffULL,"float-c2784e1abd631745"},
        {0xffefffffffffffffULL,"float-f0347276b171ff0c"},
        {0x4376345785d89fffULL,"float-d88494bb71489690"},
        {0x4376345785d8a000ULL,"float-2dfb9f8462800666"},
        {0x4376345785d8a001ULL,"float-210de2716be2bd61"},
        {0x3f1a36e2eb1c432cULL,"float-839ed603a51826cf"},
        {0x3f1a36e2eb1c432dULL,"float-e539aebac7fd2ed8"},
        {0x3f1a36e2eb1c432eULL,"float-d9c99ec05866e32b"},
        {0x44b52d02c7e14af5ULL,"float-143eadc1fc2fe10a"},
        {0x3ff3c0ca428c59fbULL,"float-05c9e796f4a020a2"}
    };
    std::size_t count=0;
    const auto verify=[&](std::uint64_t bits,const std::string& expected){
        double number=0;static_assert(sizeof(number)==sizeof(bits));
        std::memcpy(&number,&bits,sizeof(number));
        const auto actual=stable_identity("float",Value(number));
        if(actual!=expected){
            std::cerr<<"identity mismatch for bits "<<std::hex<<bits<<": "
                <<actual<<" != "<<expected<<'\n';return false;
        }
        ++count;return true;
    };
    for(const auto& item:cases)if(!verify(item.bits,item.identity))return 1;
    std::uint64_t bits=0;std::string expected;
    while(std::cin>>std::hex>>bits>>expected)if(!verify(bits,expected))return 1;
    if(!std::cin.eof())return 2;
    for(const double number:{std::numeric_limits<double>::infinity(),
            -std::numeric_limits<double>::infinity(),std::numeric_limits<double>::quiet_NaN()}){
        bool rejected=false;
        try{(void)stable_identity("float",Value(number));}
        catch(const std::invalid_argument&){rejected=true;}
        if(!rejected)return 3;
    }
    bool rejected=false;
    try{(void)perfsage::unit::stable_integer_identity("float",Value(1.0));}
    catch(const std::invalid_argument&){rejected=true;}
    if(!rejected)return 4;
    std::cout<<"verified "<<std::dec<<count<<" float identities\n";
}
