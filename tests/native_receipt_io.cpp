#include "analysis_unit_contract.h"
#include "unit_json.h"
#include "native_result_transport.h"
#include "unit_reduction_inputs.h"
#include <algorithm>
#include <cassert>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>

using perfsage::facts::Value;
using perfsage::facts::Object;

int main() {
    // Exercise the actual checked counter across INT_MAX without allocating
    // a multi-gigabyte Value or writing a multi-gigabyte test artifact.
    const auto legacy=perfsage::facts::result_transport_limit;
    const auto large=perfsage::facts::result_stream_limit;
    assert(sizeof(std::size_t)>=8&&large>legacy);
    perfsage::facts::check_result_append(legacy,65536,large);
    try {perfsage::facts::check_result_append(legacy,1,legacy);assert(false);}
    catch(const perfsage::facts::ResultTooLarge&){}
    try {perfsage::facts::check_result_append(large,1,large);assert(false);}
    catch(const perfsage::facts::ResultTooLarge&){}
    try {perfsage::facts::check_result_append(large-1,2,large);assert(false);}
    catch(const perfsage::facts::ResultTooLarge&){}
    const Value streamed=Object{{"data",std::string(140000,'x')},{"negative",-0.0}};
    std::string replay;std::size_t largest_chunk=0;
    const auto count=perfsage::facts::stream_result_json(streamed,[&](const char* bytes,std::size_t size){
        largest_chunk=std::max(largest_chunk,size);replay.append(bytes,size);
    },nullptr,large);
    assert(count==replay.size()&&largest_chunk<=65536&&replay==streamed.json());
    const auto path=std::filesystem::temp_directory_path()/
        ("native-receipt-io-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count())+".json");
    struct Cleanup {std::filesystem::path path;~Cleanup(){std::error_code error;std::filesystem::remove(path,error);}} cleanup{path};
    std::uint32_t flag=0;perfsage::unit::ControlView control{&flag,4};
    {
        perfsage::unit::ReductionRowMap disk(control,path.parent_path().u8string(),true);
        const Value large_row=Object{{"unicode",std::string(150000,'x')+"中文🙂"},
            {"file_identity",Object{{"inode",perfsage::facts::IdentityInteger{"18446744073709551617"}}}}};
        disk.put("second",large_row);disk.put("first",Object{{"kept",1}});
        assert(disk.get("second")->json()==large_row.json());
        // Appends after reads and replacements must retain exact row offsets.
        disk.put("third",large_row);disk.put("second",Object{{"replaced",true}});
        assert(disk.get("third")->json()==large_row.json());
        assert(disk.get("second")->at("replaced").json()=="true");
        try {disk.put("second",Object{{"a_blob",std::string(150000,'y')},
            {"z_bad",(std::numeric_limits<double>::infinity)()}});assert(false);}
        catch(const std::runtime_error& error){assert(std::string(error.what()).find("non-finite")!=std::string::npos);}
        assert(disk.get("second")->json()==Value(Object{{"replaced",true}}).json());
        disk.put("fourth",large_row);assert(disk.get("fourth")->json()==large_row.json());
        std::string ordered;for(const auto& row:disk)ordered+=row.first+",";
        assert(ordered=="first,fourth,second,third,");
        disk.clear();assert(!disk.get("third"));
        disk.put("again",large_row);assert(disk.get("again")->json()==large_row.json());
        flag=1;try{disk.put("cancelled",large_row);assert(false);}catch(const std::runtime_error&){}
        flag=0;assert(!disk.get("cancelled"));
    }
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
