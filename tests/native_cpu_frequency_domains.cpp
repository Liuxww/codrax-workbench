#include "cpu_frequency_domains.h"
#include "trace_source_metadata.h"
#include "analysis_core.h"
#include "mapped_input.h"
#include <cassert>
#include <chrono>
#include <cmath>
#include <iostream>
#include <memory>
#include <stdexcept>

using I=std::int64_t;
using perfsage::facts::Value;using perfsage::facts::Object;using perfsage::facts::Array;
using perfsage::facts::Store;using perfsage::analysis::CpuFrequencyDomains;
extern "C" int perfsage_sys_facts_build(const unsigned char*,std::uint64_t,std::uint64_t,
    std::uint64_t,std::uint64_t,const std::uint32_t*,const char* const*,std::size_t,
    const char* const*,int,void**);
extern "C" const char* perfsage_sys_facts_error();
extern "C" void perfsage_facts_free(void*);

namespace {
void require(bool ok,const char* message){if(!ok)throw std::runtime_error(message);}
void domain(Store& s,std::vector<I> cpus,I representative,I reference) {
    if(s.metadata["cpu_frequency_domains"].null())s.metadata["cpu_frequency_domains"]=Array{};
    Array members;for(I cpu:cpus)members.emplace_back(cpu);
    s.metadata["cpu_frequency_domains"].push(Object{{"related_cpus",members},{"representative_cpu",representative},
        {"reference_frequency",reference},{"reference_kind","hardware_max"}});
}
void running(Store& s,I cpu,I end=100000000) {s.states[100]={{0,end,1,2,cpu,1}};}
void assert_dynamic_domains() {
    for(I count:{1,2,3,4,9}) {
        Store s;
        for(I i=0;i<count;++i) {
            for(I cpu:{10*i+1,10*i+3})s.timelines["cpu_frequencies"][cpu]=
                {{0,1000+i,0,1,0},{2000000,2000+i,0,2,0},{4000000,3000+i,0,3,0}};
            s.timelines["cpu_frequency_limits"][10*i+3]={{0,100,3000+i,4,0}};
        }
        CpuFrequencyDomains index(s);const auto descriptions=index.describe();
        require(descriptions.items().size()==std::size_t(count),"domain count must be dynamic");
        for(const auto& row:descriptions.items())require(row.at("cpus").items().size()==2,"nonconsecutive members inferred");
    }
    Store same_max;
    same_max.timelines["cpu_frequencies"][0]={{0,1000,0,1,0},{2000000,2000,0,2,0},{4000000,3000,0,3,0}};
    same_max.timelines["cpu_frequencies"][1]={{0,2000,0,1,0},{2000000,1000,0,2,0},{4000000,3000,0,3,0}};
    same_max.timelines["cpu_frequency_limits"][0]={{0,100,3000,4,0}};
    require(CpuFrequencyDomains(same_max).describe().items().size()==2,"same maximum is not membership evidence");
    same_max.timelines["cpu_frequencies"][1]=same_max.timelines["cpu_frequencies"][0];
    same_max.timelines["cpu_frequency_limits"][1]={{0,100,3000,5,0}};
    require(CpuFrequencyDomains(same_max).describe().items().size()==2,"two representatives are ambiguous");
    same_max.timelines["cpu_frequency_limits"].erase(1);
    same_max.timelines["cpu_frequencies"][1][1].stamp+=600000;
    require(CpuFrequencyDomains(same_max).describe().items().size()==2,"unsynchronized timelines cannot merge");
}
void assert_caps_and_half_open() {
    Store s;domain(s,{0,5},0,3000);running(s,5);
    s.timelines["cpu_frequencies"][0]={{0,1000,0,1,0}};
    s.timelines["cpu_frequency_limits"][0]={{0,100,1000,2,0},{20000000,100,1000,3,0},{60000000,100,3000,4,0}};
    CpuFrequencyDomains index(s);const auto result=index.supply(100,{{10000000,60000000}});
    require(result.at("active_limit_overlap_ns").integer()==50000000,"first/repeated cap must carry to sibling CPU");
    require(result.at("limit_saved_ns").integer()==33333000,"cap impact is saved Running, not overlap");
    require(result.at("limit_intervals").items().size()==2,"repeat record retains source boundary");
    const auto after=index.supply(100,{{60000000,80000000}});
    require(after.at("active_limit_overlap_ns").integer()==0,"half-open cap end");
    s.timelines["cpu_frequencies"][0][0]={0,500,0,1,0};
    const auto nonbinding=CpuFrequencyDomains(s).supply(100,{{0,60000000}});
    require(nonbinding.at("active_limit_overlap_ns").integer()==60000000&&nonbinding.at("limit_saved_ns").integer()==0,
        "nonbinding cap proves overlap but not attributable benefit");
    s.timelines["cpu_frequencies"].clear();
    const auto missing=CpuFrequencyDomains(s).supply(100,{{0,60000000}});
    require(missing.at("active_limit_overlap_ns").integer()==60000000&&missing.at("covered_running_ns").integer()==0,
        "known cap without frequency proves overlap, not benefit");
}
std::array<I,8> decision(const Store& s,I wall,I threshold) {
    const auto supply=CpuFrequencyDomains(s).supply(100,{{0,wall}});
    std::vector<I> bounds,cpus;std::vector<double> values;
    perfsage::analysis::normalized_frequency_columns(supply,bounds,cpus,values);
    std::vector<I> runs,run_cpus;
    for(const auto& row:s.state_rows(100))if(row.kind==1){runs.insert(runs.end(),{row.start(),row.end()});run_cpus.push_back(row.cpu());}
    std::array<I,6> groups{};std::array<I,1> order{};std::array<I,8> selected{},out{};std::array<double,2> ratios{};
    PerfsageFunctionScope functions{};functions.abi_version=1;functions.duration=wall;functions.minimum_ms=1;
    PerfsageFunctionResult function_result{groups.data(),order.data(),selected.data()};
    PerfsageRunningScope scope{1,&functions,runs.data(),run_cpus.data(),run_cpus.size(),bounds.data(),cpus.data(),values.data(),values.size(),
        values.empty()?0.:1.,nullptr,0,nullptr,0,wall,supply.at("total_running_ns").integer(),1,double(threshold)/1e6,0,.6};
    PerfsageRunningResult result{&function_result,out.data(),ratios.data()};
    require(perfsage_analyze_running_scope(&scope,&result)==0,"actual native Running decision");return out;
}
void assert_full_frame_and_references() {
    Store s;domain(s,{0},0,3000);running(s,0);
    s.states[100].push_back({100000000,150000000,2,3,-1,3});
    s.timelines["cpu_frequencies"][0]={{0,1000,0,1,0}};
    const auto supported=decision(s,150000000,100000000);
    require(supported[7]==1&&supported[5]==83334000&&supported[4]==66666000,"150ms frame includes 50ms non-Running");
    require(decision(s,150000000,80000000)[7]==0,"cannot drop non-Running to manufacture threshold crossing");
    s.timelines["cpu_frequencies"][0][0].stamp=21000000;
    require(decision(s,150000000,100000000)[7]==0,"frequency coverage below 80 percent is insufficient");
    Store cross;domain(cross,{0},0,3000);domain(cross,{7},7,1000);
    cross.states[100]={{0,50000000,1,2,0,1},{50000000,100000000,2,3,7,1},{100000000,150000000,3,4,-1,3}};
    cross.timelines["cpu_frequencies"][0]={{0,1000,0,1,0}};cross.timelines["cpu_frequencies"][7]={{0,1000,0,2,0}};
    const auto result=decision(cross,150000000,100000000);
    require(result[7]==0&&result[5]==116667000,"each domain uses its own reference");
}
void assert_disjoint_cap_ramp_and_unknown() {
    Store s;domain(s,{0},0,3000);running(s,0);
    s.timelines["cpu_frequencies"][0]={{0,1000,0,1,0},{40000000,3000,0,2,0},{60000000,1000,0,3,0}};
    s.timelines["cpu_frequency_limits"][0]={{0,100,1000,4,0},{20000000,100,3000,5,0}};
    const auto supply=CpuFrequencyDomains(s).supply(100,{{0,100000000}});
    require(supply.at("limit_saved_ns").integer()==13333000,"binding cap portion");
    require(supply.at("ramp_saved_ns").integer()==13333000,"only pre-rise uncapped Running");
    require(supply.at("unexplained_saved_ns").integer()>0,"later persistent low frequency remains unexplained");
    require(supply.at("limit_saved_ns").integer()+supply.at("ramp_saved_ns").integer()+supply.at("unexplained_saved_ns").integer()==supply.at("saved_ns").integer(),"decomposition cannot exceed total");
    for(const auto& a:supply.at("limit_intervals").items())for(const auto& b:supply.at("ramp_intervals").items())
        require(a.at("end_ns").integer()<=b.at("start_ns").integer()||b.at("end_ns").integer()<=a.at("start_ns").integer(),"source intervals are disjoint");
    s.states[100]={{0,10000000,1,2,0,1},{10000000,30000000,2,3,-1,3},{30000000,100000000,3,4,0,1}};
    const auto slept=CpuFrequencyDomains(s).supply(100,{{0,30000000}});
    require(slept.at("ramp_saved_ns").integer()==0,"a later rise after Sleep cannot prove delayed response in earlier Running");
}
void assert_validation_and_cancel() {
    Store s;domain(s,{0,1},0,3000);domain(s,{1,2},1,3000);
    bool rejected=false;try{CpuFrequencyDomains index(s);}catch(const std::invalid_argument&){rejected=true;}
    require(rejected,"overlapping explicit policies must fail");
    Store valid;domain(valid,{0},0,3000);running(valid,0);valid.timelines["cpu_frequencies"][0]={{0,1000,0,1,0}};
    CpuFrequencyDomains index(valid);std::uint32_t cancelled=1;rejected=false;
    try{index.supply(100,{{0,100000000}},&cancelled);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"cancellation must propagate");
    rejected=false;try{index.supply(100,{{0,100000000},{50000000,150000000}});}catch(const std::invalid_argument&){rejected=true;}
    require(rejected,"overlapping scopes cannot double count Running");
}
void assert_partitioned_supply_accounting() {
    Store s;domain(s,{0,1},0,3000);domain(s,{5,6},6,2000);
    s.states[100]={{0,60000000,1,2,1,1},{60000000,100000000,1,2,5,1}};
    s.timelines["cpu_frequencies"][0]={{0,1000,0,1,0},{40000000,3000,0,2,0}};
    s.timelines["cpu_frequencies"][5]={{0,1000,0,3,0}};
    s.timelines["cpu_frequency_limits"][0]={{0,100,1000,4,0},{20000000,100,3000,5,0}};
    s.timelines["cpu_frequency_limits"][6]={{0,100,1000,6,0},{80000000,100,1000,7,0}};
    const CpuFrequencyDomains index(s);
    const auto whole=index.supply(100,{{0,100000000}});
    const auto partitioned=index.supply(100,{{0,10000000},{10000000,30000000},
        {30000000,60000000},{60000000,80000000},{80000000,100000000}});
    for(const auto* field:{"total_running_ns","covered_running_ns","saved_ns","limit_saved_ns",
            "ramp_saved_ns","unexplained_saved_ns","active_limit_overlap_ns"})
        require(whole.at(field).integer()==partitioned.at(field).integer(),
            "adjacent scope partitions must not change frequency attribution");
    require(whole.at("saved_ns").integer()==46666000,"migration uses each domain reference once");
    require(whole.at("limit_saved_ns").integer()==33333000,"repeated representative caps do not duplicate savings");
    require(whole.at("ramp_saved_ns").integer()==13333000,"cap release precedes disjoint ramp benefit");
    require(whole.at("unexplained_saved_ns").integer()==0,"microsecond components conserve total exactly");
    const auto gap=index.supply(100,{{0,10000000},{60000000,100000000}});
    require(gap.at("total_running_ns").integer()==50000000,"scope gaps cannot become Running contribution");
    require(gap.at("ramp_saved_ns").integer()==0,"scope gap cannot supply missing rise evidence");
}
void assert_perf_mcp_compute_coefficients() {
    for(I count:{1,2,3,4,7}) {
        Store s;
        for(I i=0;i<count;++i) {
            // Matching observed ranges form a compute cluster even without
            // synchronized clocks. They must not merge policy identities.
            for(I cpu:{i*10+1,i*10+3})s.timelines["cpu_frequencies"][cpu]=
                {{0,1000+i*100,0,1,0},{20000000+cpu,2000+i*100,0,2,0}};
        }
        running(s,1);const CpuFrequencyDomains index(s);
        const auto supply=index.supply(100,{{0,100000000}});
        const auto& clusters=supply.at("compute_clusters").items();
        require(clusters.size()==std::size_t(count),"compute cluster count follows observed ranges");
        require(index.describe().items().size()==std::size_t(2*count),"compute clusters do not invent frequency policy membership");
        for(std::size_t i=0;i<clusters.size();++i) {
            const double expected=std::round(std::pow(2./3.,double(clusters.size()-1-i))*10000.)/10000.;
            require(std::abs(std::get<double>(clusters[i].at("compute_scale").data)-expected)<1e-10,"perf MCP rounded coefficient");
        }
        const double scale=std::get<double>(clusters.front().at("compute_scale").data);
        require(supply.at("compute_saved_ns").integer()==I(std::nearbyint(100000000.-90000000.*scale)),"frequency and cluster scale combine once");
        require(supply.at("saved_ns").integer()==10000000,"frequency-only attribution remains separate");
        const auto equivalent=index.equivalent_running(100,{{0,100000000}});
        require(equivalent.at("equivalent_running_ns").integer()+supply.at("compute_saved_ns").integer()==100000000,
            "equivalent big-core time and supply savings conserve original Running");
        require(equivalent.at("equivalent_unknown_running_ns").integer()==0,"full frequency coverage");
        require(equivalent.at("intervals").null(),"compact normalization emits no interval receipts");
        require(supply.at("cluster_saved_ns").integer()+supply.at("saved_ns").integer()==supply.at("compute_saved_ns").integer(),"compute contributions conserve total");
        const auto split=index.supply(100,{{0,30000000},{30000000,100000000}});
        require(split.at("compute_saved_ns").integer()==supply.at("compute_saved_ns").integer(),"scope partition keeps compute savings");
        require(supply.at("compute_scale_basis").text()=="heuristic_not_measured","coefficient provenance is explicit");
    }
    Store missing;running(missing,9);
    missing.timelines["cpu_frequencies"][0]={{0,1000,0,1,0}};
    const auto unknown=CpuFrequencyDomains(missing).supply(100,{{0,100000000}});
    require(unknown.at("compute_saved_ns").integer()==0&&unknown.at("covered_running_ns").integer()==0,"no frequency evidence cannot manufacture compute savings");
}
void assert_equivalent_running_coverage() {
    Store partial;running(partial,1);
    partial.timelines["cpu_frequencies"][1]={{50000000,2000,0,1,0},{150000000,4000,0,2,0}};
    CpuFrequencyDomains index(partial);
    const auto equivalent=index.equivalent_running(100,{{0,100000000}});
    require(equivalent.at("equivalent_running_ns").integer()==75000000,"unknown Running is not shortened");
    require(equivalent.at("equivalent_known_running_ns").integer()==25000000,"known half-frequency Running");
    require(equivalent.at("equivalent_unknown_running_ns").integer()==50000000,"unknown coverage remains explicit");
    require(equivalent.at("equivalent_running_status").text()=="partial","partial normalization label");
    Store unknown;running(unknown,1);
    require(CpuFrequencyDomains(unknown).equivalent_running(100,{{0,100000000}}).at("equivalent_running_ns").null(),"missing frequency is not raw Running");
    Store migration;
    migration.timelines["cpu_frequencies"][1]={{0,1000,0,1,0},{150000000,2000,0,2,0}};
    migration.timelines["cpu_frequencies"][3]={{0,20000,0,1,0}};
    migration.states[100]={{0,50000000,1,2,1,1},{50000000,100000000,3,4,3,1}};
    const auto moved=CpuFrequencyDomains(migration).equivalent_running(100,{{0,100000000}});
    // Savings truncate to whole microseconds before subtraction from Running.
    require(moved.at("equivalent_running_ns").integer()==66668000,"migration weights each CPU and frequency segment");
}

void assert_supply_output_rules() {
    PerfsageFunctionScope functions{};functions.abi_version=1;
    PerfsageRunningScope scope{};scope.abi_version=1;scope.functions=&functions;
    scope.observed_duration=128000000;scope.reference_frequency=1.;scope.threshold_known=1;
    std::array<I,8> values{{3,-1,108174000,108139000,25259937,102740063,100000000,0}};
    std::array<double,2> ratios{{.9996764472,.7664879}};
    PerfsageRunningResult result{nullptr,values.data(),ratios.data()};
    require(perfsage::running_supply_output_rule(scope,result,12800000)==1,"positive supply impact ranks even when deadline cannot be met");
    values[4]=1;values[5]=127999999;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"tiny supply impact cannot become a root without crossing deadline");
    values[4]=12799999;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"below 10 percent is rejected");
    values[4]=12800000;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==1,"10 percent boundary is admitted");
    scope.observed_duration=288000000;values[4]=292304;values[5]=287707696;
    require(perfsage::running_supply_output_rule(scope,result,28800000)==0,"5bb006b5 saved 99.8 percent supply is not a root");
    scope.observed_duration=128000000;
    values[4]=7395435;values[5]=120604565;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"5bb006b5 second frame also misses both admission rules");
    values[4]=500000;values[5]=127500000;values[6]=127500000;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"equal deadline does not eliminate jank");
    values[4]=500000;values[5]=127500000;values[6]=127600000;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==2,"deadline-crossing supply has an additional output rule");
    ratios[0]=.79;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"missing frequency evidence cannot become a ranked cause");
    ratios[0]=1.;values[4]=0;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"zero modeled difference is not a supply cause");
    values[4]=500000;functions.paired=1;
    require(perfsage::running_supply_output_rule(scope,result,12800000)==0,"absolute impact must not bypass paired delta admission");
    // Existing supply-only ABI callers did not have to provide function
    // output columns. Optional workload measurement must preserve that use.
    const std::array<I,2> runs{{0,100000000}},frequencies{{0,100000000}};
    const std::array<I,1> cpus{{0}};const std::array<double,1> frequency_values{{.5}};
    functions.paired=0;functions.duration=100000000;
    scope.runs=runs.data();scope.run_cpus=cpus.data();scope.run_count=1;
    scope.frequencies=frequencies.data();scope.frequency_cpus=cpus.data();
    scope.frequency_values=frequency_values.data();scope.frequency_count=1;
    scope.observed_duration=scope.observed_running=100000000;scope.threshold_ms=60;
    PerfsageFunctionResult absent{};result.functions=&absent;
    require(perfsage_analyze_running_scope(&scope,&result)==0&&values[0]==1,
        "legacy supply-only callers may omit unused function output buffers");
}
void assert_shared_running_choice() {
    PerfsageFunctionScope functions{};functions.abi_version=1;functions.name_count=1;
    std::array<I,6> groups{{1,2242000,0,0,0,1}};
    std::array<I,1> order{{0}};std::array<I,8> selection{{0,1,0,0,0,0,0,0}};
    PerfsageFunctionResult work{groups.data(),order.data(),selection.data()};
    std::array<I,8> values{{3,-1,22218000,22218000,7361977,104524023,100000000,0}};
    std::array<double,2> ratios{{1.,.66865}};
    PerfsageRunningResult result{&work,values.data(),ratios.data()};
    PerfsageRunningScope scope{};scope.functions=&functions;scope.reference_frequency=1.;
    scope.observed_duration=111886000;scope.blocker_scope=1;
    std::array<I,17> excluded{};
    auto chosen=perfsage::select_running_witness(scope,result,5950000,excluded.data());
    require(chosen.mechanism==1&&chosen.impact==7361977&&chosen.supply_rule==1,"ranked supply wins over smaller function in shared choice");
    groups[1]=8000000;chosen=perfsage::select_running_witness(scope,result,5950000,excluded.data());
    require(chosen.mechanism==0&&chosen.impact==8000000,"larger function keeps precedence");
    groups[1]=values[4];
    require(perfsage::select_running_witness(scope,result,5950000,excluded.data()).mechanism==0,"function branch keeps equal-impact first choice");
    values[0]=1;
    require(perfsage::select_running_witness(scope,result,5950000,excluded.data()).mechanism==1,"legacy supply branch keeps equal-impact first choice");
    values[0]=3;groups[1]=2242000;excluded[1]=1;
    chosen=perfsage::select_running_witness(scope,result,1,excluded.data());
    require(chosen.mechanism==0&&chosen.supply_rule==0,"excluded supply cannot replace measured function");
    excluded[0]=1;
    chosen=perfsage::select_running_witness(scope,result,1,excluded.data());
    require(chosen.mechanism==0&&!chosen.supported,"rejected function retains identity for exclusion receipt");
    excluded[0]=0;
    excluded[1]=0;ratios[0]=.79;
    require(perfsage::select_running_witness(scope,result,1,excluded.data()).mechanism==0,"missing frequency coverage keeps function");
    const std::array<double,2> deltas{{1200000,0}};
    ratios[0]=1.;functions.paired=1;functions.deltas=deltas.data();
    chosen=perfsage::select_running_witness(scope,result,1,excluded.data());
    require(chosen.supply_rule==0,"paired delta scope cannot acquire absolute supply");
    require(chosen.mechanism==0&&chosen.impact==1200000,"paired function ranks by equivalent Running delta");
}
void assert_captured_metadata_and_integrity() {
    using namespace perfsage::facts;
    Store s;running(s,0);
    source_metadata_line(s,"# /sys/devices/system/cpu/cpufreq/policy9/related_cpus: 0-1",1);
    source_metadata_line(s,"# /sys/devices/system/cpu/cpufreq/policy9/cpuinfo_max_freq: 4000",2);
    source_metadata_line(s,"# /sys/devices/system/cpu/cpufreq/policy9/scaling_max_freq: 1000",3);
    s.timelines["cpu_frequency_limits"][1]={{0,100,1000,4,0}};
    s.timelines["cpu_frequencies"][1]={{0,1000,0,5,0}};
    finish_source_metadata(s);CpuFrequencyDomains index(s);
    const auto row=index.describe().items().front();
    require(row.at("confidence").text()=="confirmed"&&row.at("representative_cpu").integer()==1,
        "policy id is not a CPU representative; resolve observed member");
    require(row.at("reference_frequency").integer()==4000||std::get<double>(row.at("reference_frequency").data)==4000,
        "hardware max must not be replaced by captured scaling cap");
    require(index.supply(100,{{0,100000000}}).at("limit_saved_ns").integer()==75000000,
        "captured membership connects representative cap to running CPU");
    require(trace_integrity_complete(s),"missing loss counters do not fabricate damage");
    source_metadata_line(s,"# CPU: 1 [LOST 4 EVENTS]",6);
    require(!trace_integrity_complete(s),"capture loss is independent of scheduler interval coverage");
    Value finding=Object{{"primary_conclusion",Object{{"status","supported"},{"mechanism","function_load"},{"observed_ns",I(100)}}},
        {"hypotheses",Array{Object{{"status","supported"},{"mechanism","cpu_supply"}}}}};
    gate_trace_finding(finding,s.metadata.at("trace_integrity"));
    require(finding.at("primary_conclusion").at("status").text()=="insufficient"&&
        finding.at("primary_conclusion").at("observed_ns").integer()==100&&
        finding.at("hypotheses").items()[0].at("status").text()=="insufficient",
        "integrity gate retains measurements without supported causes");
    require(std::get<Object>(finding.data).count("supplementary_explanations")==0&&
        std::get<Object>(finding.data).count("frame_local_conclusion")==0,
        "integrity gate must preserve absent optional fields");
    bool rejected=false;try{source_metadata_line(s,"# /sys/devices/system/cpu/cpufreq/policy9/related_cpus: 2-3",7);}
    catch(const std::runtime_error&){rejected=true;}require(rejected,"conflicting policy membership cannot silently overwrite authority");
    Store cap_only;source_metadata_line(cap_only,"# /sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq: 1000",1);
    finish_source_metadata(cap_only);require(cap_only.metadata.at("cpu_frequency_domains").null(),"cap alone cannot establish policy or hardware maximum");
}
void real_trace(const char* path) {
    const auto begin=std::chrono::steady_clock::now();perfsage::MappedInput input(path,1024ULL*1024*1024);
    void* handle=nullptr;
    const auto code=perfsage_sys_facts_build(input.data,input.size,input.size,10000000,10000000,nullptr,nullptr,0,nullptr,0,&handle);
    if(code)throw std::runtime_error(perfsage_sys_facts_error());
    std::unique_ptr<void,decltype(&perfsage_facts_free)> guard(handle,perfsage_facts_free);
    const auto& store=perfsage::facts::view(handle);const auto indexed=std::chrono::steady_clock::now();
    CpuFrequencyDomains domains(store);const auto descriptions=domains.describe();
    require(descriptions.items().size()==3,"local SYS must identify three frequency domains");
    std::map<I,std::size_t> expected{{0,4},{4,6},{10,2}};
    for(const auto& row:descriptions.items())require(expected.at(row.at("representative_cpu").integer())==row.at("cpus").items().size(),"local SYS domain membership");
    I windows=0,cap_savings=0,savings=0,ramp_savings=0;
    const auto prepared=std::chrono::steady_clock::now();
    for(const auto& thread:store.state_threads()) {
        if(thread.second.empty())continue;
        const auto result=domains.supply(thread.first,{{thread.second.front().start(),thread.second.back().end()}});
        require(result.at("limit_saved_ns").integer()+result.at("ramp_saved_ns").integer()<=result.at("saved_ns").integer(),"real SYS source decomposition");
        savings+=result.at("saved_ns").integer();cap_savings+=result.at("limit_saved_ns").integer();ramp_savings+=result.at("ramp_saved_ns").integer();++windows;
    }
    const auto end=std::chrono::steady_clock::now();
    const auto seconds=[](auto a,auto b){return std::chrono::duration<double>(b-a).count();};
    std::cout<<descriptions.json();
    std::cout<<"\n"<<store.metadata.at("trace_integrity").json()<<"\n"<<store.metadata.at("cpu_frequency_metadata_status").json()<<"\n";
    std::cout<<"\n"<<Value(Object{{"thread_windows",windows},{"frequency_saved_ns",savings},{"cap_saved_ns",cap_savings},{"ramp_saved_ns",ramp_savings},
        {"parse_seconds",seconds(begin,indexed)},{"domain_index_seconds",seconds(indexed,prepared)},{"all_thread_query_seconds",seconds(prepared,end)}}).json()<<"\n";
}
}
int main(int argc,char** argv)try {
    assert_dynamic_domains();assert_caps_and_half_open();assert_full_frame_and_references();
    assert_disjoint_cap_ramp_and_unknown();assert_validation_and_cancel();assert_captured_metadata_and_integrity();
    assert_partitioned_supply_accounting();assert_perf_mcp_compute_coefficients();assert_equivalent_running_coverage();assert_supply_output_rules();assert_shared_running_choice();
    std::cout<<"native CPU frequency domain behavior PASS\n";
    for(int i=1;i<argc;++i)real_trace(argv[i]);
    return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
