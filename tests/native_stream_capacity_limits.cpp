#include "native_result_transport.h"
#include "fact_store.h"

#include <cassert>
#include <algorithm>
#include <iostream>

int main(int argc,char** argv){
    using namespace perfsage::facts;
    const auto legacy=result_transport_limit;
    bool rejected=false;
    try{check_result_append(legacy,1,legacy);}catch(const ResultTooLarge&){rejected=true;}
    assert(rejected);
    if(sizeof(std::size_t)>=8){
        check_result_append(legacy,1,result_stream_limit);
        check_result_append(result_stream_limit-8,8,result_stream_limit);
        rejected=false;
        try{check_result_append(result_stream_limit-8,9,result_stream_limit);}
        catch(const ResultTooLarge&){rejected=true;}
        assert(rejected);
    }
    const Value small(std::string(131072,'x'));
    std::string encoded;
    const auto small_bytes=stream_result_json(small,[&](const char* data,std::size_t size){
        assert(size>0&&size<=65536);encoded.append(data,size);
    },nullptr,result_stream_limit);
    assert(small_bytes==encoded.size()&&encoded==bounded_result_json(small));
    std::uint32_t stopped=0;std::size_t callbacks=0;
    rejected=false;
    try{stream_result_json(small,[&](const char*,std::size_t){++callbacks;stopped=1;},
                           &stopped,result_stream_limit);}
    catch(const ResultEncodingCancelled&){rejected=true;}
    assert(rejected&&callbacks==1);
    rejected=false;
    try{stream_result_json(small,[](const char*,std::size_t){throw std::runtime_error("disk full");},
                           nullptr,result_stream_limit);}
    catch(const std::runtime_error& error){rejected=std::string(error.what())=="disk full";}
    assert(rejected);
    if(argc>1&&std::string(argv[1])=="--large"&&sizeof(std::size_t)>=8){
        // JSON escaping expands ~342 MiB of synthetic NULs past 2 GiB.
        // Exercise the production serializer without retaining its output.
        const auto raw=legacy/6+1;
        const Value large(std::string(raw,'\0'));
        std::size_t legacy_written=0;
        rejected=false;
        try{stream_result_json(large,[&](const char*,std::size_t size){legacy_written+=size;});}
        catch(const ResultTooLarge&){rejected=true;}
        assert(rejected&&legacy_written<=legacy);
        std::size_t written=0,largest=0;char first=0,last=0;
        const auto bytes=stream_result_json(large,[&](const char* data,std::size_t size){
            assert(size>0&&size<=65536);
            if(!written)first=data[0];
            last=data[size-1];
            written+=size;largest=std::max(largest,size);
        },nullptr,result_stream_limit);
        assert(bytes==raw*6+2&&bytes==written&&bytes>legacy);
        assert(first=='"'&&last=='"');
        std::cout<<"native_stream_capacity bytes="<<bytes<<" raw_bytes="<<raw
                 <<" max_chunk_bytes="<<largest<<" legacy_rejected=1\n";
    }
}
