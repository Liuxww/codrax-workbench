#include "analysis_unit_contract.h"
#include "unit_json.h"
#include <cassert>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>

using perfsage::facts::Value;
using perfsage::facts::Object;

int main() {
    const auto path=std::filesystem::temp_directory_path()/
        ("native-receipt-io-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count())+".json");
    struct Cleanup {std::filesystem::path path;~Cleanup(){std::error_code error;std::filesystem::remove(path,error);}} cleanup{path};
    std::uint32_t flag=0;perfsage::unit::ControlView control{&flag,4};
    const auto check=[&](const std::string& raw) {
        {std::ofstream stream(path,std::ios::binary);stream.write(raw.data(),std::streamsize(raw.size()));assert(stream.good());}
        Value reference=Object{{"path",path.string()},{"bytes",std::int64_t(raw.size())},
            {"sha256",perfsage::unit::sha256_bytes(raw)}};
        const auto original=perfsage::unit::read_verified_receipt(reference);
        const auto controlled=perfsage::unit::read_verified_receipt(reference,control);
        assert(original.json()==controlled.json());
    };
    for(std::size_t offset=65520;offset<65540;++offset) {
        const Value document=Object{{"text",std::string(offset,'x')+"汉字🙂"},
            {"file_identity",Object{{"inode",perfsage::facts::IdentityInteger{"18446744073709551617"}}}}};
        check(document.json());
    }
    const std::string bad_utf8="{\"s\":\""+std::string(65529,'x')+char(0x80)+"\"}";
    {std::ofstream stream(path,std::ios::binary);stream.write(bad_utf8.data(),std::streamsize(bad_utf8.size()));}
    Value reference=Object{{"path",path.string()},{"bytes",std::int64_t(bad_utf8.size())},
        {"sha256",perfsage::unit::sha256_bytes(bad_utf8)}};
    try {perfsage::unit::read_verified_receipt(reference,control);assert(false);}
    catch(const std::invalid_argument& error){assert(std::string(error.what())=="native unit JSON must be UTF-8");}
    flag=1;
    try {perfsage::unit::read_verified_receipt(reference,control);assert(false);}
    catch(const std::runtime_error& error){assert(std::string(error.what())=="native receipt loading cancelled");}
    std::cout<<"native receipt controlled IO: UTF-8 boundaries, exact identity and cancellation passed\n";
}
