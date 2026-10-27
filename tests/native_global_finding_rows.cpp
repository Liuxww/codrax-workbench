#include "unit_reduction_inputs.h"
#include "unit_business.h"
#include "unit_frame_explanations.h"
#include "unit_grouping.h"
#include "unit_json.h"
#include "native_result_transport.h"
#include <algorithm>
#include <cassert>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>

using namespace perfsage::unit;
using V=perfsage::facts::Value;using O=perfsage::facts::Object;using A=perfsage::facts::Array;
namespace {
V finding(std::string id,std::string side="target") {
    auto row=parse_json(R"({"observation_id":"frame","source_id":"source","side":"target","metric_kind":"jank",
      "count":1,"thread_id":10,"start_ns":0,"end_ns":100000000,"scope":{"platform":"openharmony","application":"demo"},
      "selection":{"selected":true},"hypotheses":[{"mechanism":"unknown","status":"insufficient"}],
      "native_frame_work_facts":{"functions":[
        {"name":"FlushDirtyNodeUpdate","start_ns":0,"end_ns":1000000,"thread_id":10},
        {"name":"CustomNodeUpdate name:Widget","start_ns":100000,"end_ns":900000,"thread_id":10},
        {"name":"FlushLayoutTask","start_ns":1000000,"end_ns":91000000,"thread_id":10}],
        "resource_context":{"target_running_intervals":[{"start_ns":1000000,"end_ns":21000000,"thread_id":10}]}}})");
    row["observation_id"]=std::move(id);row["side"]=std::move(side);
    row["unknown_extension"]=O{{"text",std::string(140000,'x')+"中文"},{"nested",O{{"findings",A{1,2}}}}};
    row["hypotheses"].items()[0]["unknown_evidence"]=std::string(100000,'y');
    row["hypotheses"].items()[0]["_reduction_features"]=O{{"untrusted_saved_extension",true}};
    row["hypotheses"].items()[0]["_reduction_history_identity"]=O{{"untrusted_saved_extension",true}};
    row["file_identity"]=O{{"inode",perfsage::facts::IdentityInteger{"18446744073709551617"}}};
    row["negative_zero"]=-0.0;
    return row;
}
V materialize(const FindingRowReader& rows){A values;for(const auto& row:rows)values.push_back(row);return values;}
class ReferenceReadObserver final:public ArrayFindingReader {
public:
    using ArrayFindingReader::ArrayFindingReader;
    mutable std::vector<std::size_t> function_reads;
    std::shared_ptr<const V> read_fields(std::size_t at,const FindingFields& fields)const override {
        for(const auto& field:fields)if(field==std::vector<std::string>{"native_frame_work_facts","functions"})
            function_reads.push_back(at);
        return ArrayFindingReader::read_fields(at,fields);
    }
};
void stream_equal(const FindingRowReader& rows) {
    const V header=O{{"findings",A{}},{"nested",O{{"findings",A{"untouched"}}}}};
    auto expected=header;expected["findings"]=materialize(rows);
    std::weak_ptr<const V> previous;std::size_t reads=0,largest=0;
    perfsage::facts::ResultArrayView view{rows.size(),[&](std::size_t at){
        assert(previous.expired());auto row=rows.read(at);previous=row;++reads;return row;
    }};
    std::string bytes;
    const auto count=perfsage::facts::stream_result_json(header,[&](const char* data,std::size_t size){
        largest=std::max(largest,size);bytes.append(data,size);
    },nullptr,perfsage::facts::result_stream_limit,&view);
    assert(reads==rows.size()&&previous.expired()&&largest<=65536&&count==bytes.size());
    assert(bytes==expected.json());
    bool failed=false;
    try{perfsage::facts::stream_result_json(header,[](const char*,std::size_t){throw std::runtime_error("writer failed");},
        nullptr,perfsage::facts::result_stream_limit,&view);}
    catch(const std::runtime_error& error){failed=std::string(error.what())=="writer failed";}
    assert(failed&&previous.expired());
}
void abi_equal(const char* path,bool lifecycle=true) {
    std::ifstream file(path,std::ios::binary);assert(file);
    const std::string request((std::istreambuf_iterator<char>(file)),{});
    std::uint32_t cancelled=0;PerfsageAnalysisUnitResult before{nullptr,0,nullptr},after{nullptr,0,nullptr};
    const auto old_code=perfsage_reduce_analysis_units(request.data(),request.size(),&cancelled,&before);
    const std::string expected(before.data,before.size);perfsage_analysis_unit_result_free(before.owner);
    std::string actual;
    const auto writer=[](void* raw,const char* data,std::size_t size)->int{static_cast<std::string*>(raw)->append(data,size);return 0;};
    const auto code=perfsage_reduce_analysis_units_stream64(request.data(),request.size(),&cancelled,&after,writer,&actual,nullptr,nullptr);
    if(old_code) {
        assert(!lifecycle); // The formal success fixture may never pass as an error comparison.
        assert(code==old_code&&parse_json(std::string_view(after.data,after.size)).json()==parse_json(expected).json());
        perfsage_analysis_unit_result_free(after.owner);
        const auto workspace=std::filesystem::u8path(parse_json(request).at("reduction_workspace").text());
        if(workspace.is_absolute()&&std::filesystem::is_directory(workspace))assert(std::filesystem::is_empty(workspace));return;
    }
    if(code)std::cerr<<std::string(after.data,after.size)<<'\n';
    assert(code==0);const auto header=parse_json(std::string_view(after.data,after.size));
    assert(header.at("streamed_bytes").integer()==std::int64_t(actual.size()));perfsage_analysis_unit_result_free(after.owner);
    assert(parse_json(actual).json()==parse_json(expected).json());
    const auto workspace=std::filesystem::u8path(parse_json(request).at("reduction_workspace").text());
    assert(std::filesystem::is_empty(workspace));
    if(!lifecycle)return;
    const auto fail_writer=[](void*,const char*,std::size_t)->int{return 1;};
    assert(perfsage_reduce_analysis_units_stream64(request.data(),request.size(),&cancelled,&after,fail_writer,nullptr,nullptr,nullptr)!=0);
    perfsage_analysis_unit_result_free(after.owner);assert(std::filesystem::is_empty(workspace));
    for(const auto* phase:{"business_row_merge","explanation_common","explanation_work","explanation_merge","output_encoding"}) {
        struct State {std::uint32_t* flag;const char* phase;};State state{&cancelled,phase};
        const auto observe=[](void* raw,const char* current,std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t,std::uint64_t)noexcept{
            const auto& state=*static_cast<State*>(raw);if(std::string_view(current)==state.phase)*state.flag=1;
        };
        actual.clear();cancelled=0;
        const auto rejected=perfsage_reduce_analysis_units_stream64(request.data(),request.size(),&cancelled,&after,writer,&actual,observe,&state);
        assert(rejected!=0&&cancelled==1);perfsage_analysis_unit_result_free(after.owner);
        assert(std::filesystem::is_empty(workspace));
    }
    cancelled=0;actual.clear();
    assert(perfsage_reduce_analysis_units_stream64(request.data(),request.size(),&cancelled,&after,writer,&actual,nullptr,nullptr)==0);
    perfsage_analysis_unit_result_free(after.owner);assert(parse_json(actual).json()==parse_json(expected).json());
    assert(std::filesystem::is_empty(workspace));
}
}
int main(int argc,char** argv) {
    if(argc==4&&std::string(argv[1])=="--reduce-residency") {
        const bool disk=std::string(argv[2])=="disk";
        std::ifstream file(argv[3],std::ios::binary);assert(file);
        const std::string request((std::istreambuf_iterator<char>(file)),{});
        bool ready=false;
        const auto observe=[](void* state,const char* phase,std::uint64_t,std::uint64_t,std::uint64_t total,std::uint64_t,std::uint64_t)noexcept{
            if(std::string_view(phase)=="output_encoding") {
                *static_cast<bool*>(state)=true;std::cout<<"READY "<<total<<std::endl;std::cin.get();
            }
        };
        std::size_t bytes=0;
        const auto discard=[](void* state,const char*,std::size_t size)->int{*static_cast<std::size_t*>(state)+=size;return 0;};
        std::uint32_t flag=0;PerfsageAnalysisUnitResult result{nullptr,0,nullptr};
        const auto code=disk?perfsage_reduce_analysis_units_stream64(request.data(),request.size(),&flag,&result,discard,&bytes,observe,&ready):
            perfsage_reduce_analysis_units_observed(request.data(),request.size(),&flag,&result,observe,&ready);
        if(code)std::cerr<<std::string(result.data,result.size)<<'\n';
        assert(code==0&&ready);
        if(disk)assert(parse_json(std::string_view(result.data,result.size)).at("streamed_bytes").integer()==std::int64_t(bytes));
        else bytes=result.size;
        // Keep the returned owner alive while the parent records the native
        // process high-water mark; the streaming sink retains no whole JSON.
        std::cout<<"COMPLETE "<<bytes<<std::endl;std::cin.get();
        perfsage_analysis_unit_result_free(result.owner);return 0;
    }
    if(argc==3&&std::string(argv[1])=="--shape-parity") {abi_equal(argv[2],false);return 0;}
    if(argc==5&&std::string(argv[1])=="--residency") {
        const bool disk=std::string(argv[2])=="disk";const auto count=std::stoull(argv[3]);
        A memory,metadata;std::unique_ptr<ReductionFindings> rows;
        if(disk)rows=std::make_unique<ReductionFindings>(ControlView{},argv[4]);
        for(std::size_t i=0;i<count;++i) {
            auto row=finding(std::to_string(i));
            if(disk){rows->append(row,false);metadata.push_back(perfsage::unit::grouping::business_finding_projection(row));}
            else memory.push_back(std::move(row));
        }
        std::cout<<"READY "<<count<<std::endl;std::cin.get();
        assert((disk?rows->size():memory.size())==count);
        if(count)assert((disk?rows->read(count-1)->at("observation_id"):memory.back().at("observation_id")).text()==std::to_string(count-1));
        return 0;
    }
    const auto workspace=std::filesystem::temp_directory_path()/
        ("native-global-findings-"+std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    std::filesystem::create_directory(workspace);
    struct Cleanup {std::filesystem::path path;~Cleanup(){std::error_code error;std::filesystem::remove(path,error);}} cleanup{workspace};
    std::uint32_t stop=0;ControlView control{&stop};
    {
        ReductionFindings rows(control,workspace.u8string());
        auto first=finding("same"),different=first;different["unknown_extension"]["text"]="different proof";
        const auto projection=perfsage::unit::grouping::business_finding_projection(first);
        assert(projection.json().size()<20000&&projection.json().find("unknown_evidence")==std::string::npos);
        assert(rows.append(first,false)&&rows.append(first,false));
        assert(!rows.append(first,true)&&rows.append(different,true)&&!rows.append(different,true));
        assert(rows.size()==3&&rows.read(0)->json()==rows.read(1)->json()&&rows.read(2)->json()==different.json());
        const FindingFields fields{{"observation_id"},{"native_frame_work_facts","functions"},
            {"unknown_extension","nested"},{"missing"},{"negative_zero"}};
        assert(rows.read_fields(0,fields)->json()==select_finding_fields(first,fields).json());
        assert(rows.read_fields(0,fields)->json().find(std::string(1000,'x'))==std::string::npos);
        rows.transform([](V& row){row["extra"]=V();std::get<O>(row.data).erase("negative_zero");});
        rows.transform([](V& row){row["negative_zero"]=-0.0;row["extra"]=O{{"present",true}};});
        assert(rows.read(0)->at("negative_zero").json()=="-0.0"&&rows.read(0)->at("extra").at("present").json()=="true");
        const FindingFields patched{{"extra","present"},{"extra","absent"},{"negative_zero"},
            {"native_frame_work_facts","functions"},{"file_identity","inode"}};
        assert(rows.read_fields(0,patched)->json()==select_finding_fields(*rows.read(0),patched).json());
        rows.transform([](V& row){row["extra"]=V();row["native_frame_work_facts"]=O{};});
        assert(rows.read_fields(0,patched)->json()==select_finding_fields(*rows.read(0),patched).json());
        const auto saved=rows.read(0)->json();bool failed=false;
        try{rows.transform([](V& row){row["extra"]="must not commit";throw std::runtime_error("stop edit");});}
        catch(const std::runtime_error& error){failed=std::string(error.what())=="stop edit";}
        assert(failed&&rows.read(0)->json()==saved);stream_equal(rows);
        stop=1;bool cancelled=false;
        try{rows.read_fields(0,fields);}catch(const std::runtime_error&){cancelled=true;}
        assert(cancelled);stop=0;
    }
    assert(std::filesystem::is_empty(workspace));
    {
        auto target=finding("target"),baseline=finding("baseline","baseline"),duplicate=target;
        baseline["count"]=0;target["comparison"]=O{{"baseline_observation_id","baseline"}};
        duplicate["unknown_extension"]["text"]="last target with the same observation ID";
        const V population=A{target,baseline,duplicate};
        ReferenceReadObserver reference_rows(population);
        frame_work_explanations_to(reference_rows,O{},O{},control,[](const std::string&,V){});
        assert(reference_rows.function_reads==std::vector<std::size_t>{1});
        V memory=O{{"findings",population}},disk=O{{"findings",A{}}};
        ReductionFindings rows(control,workspace.u8string());
        for(const auto& row:population.items())rows.append(row,false);
        project_native_frame_explanations(memory,O{},control);
        project_native_frame_explanations(disk,O{},control,workspace.u8string(),rows);
        disk["findings"]=materialize(rows);assert(disk.json()==memory.json());stream_equal(rows);
        stop=1;bool cancelled=false;
        try{rows.read(0);}catch(const std::runtime_error&){cancelled=true;}
        assert(cancelled);stop=0;
    }
    assert(std::filesystem::is_empty(workspace));
    if(argc==2)abi_equal(argv[1]);
    std::cout<<"global finding rows: full-content merge, copy-on-write edits, shared producers, streamed parity and cleanup passed\n";
}
