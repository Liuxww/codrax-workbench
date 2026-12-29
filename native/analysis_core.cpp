#include "analysis_core.h"
#include "priority_rank.h"
#include "running_api_family.h"
#include "interval_sets.h"
#include <algorithm>
#include <cmath>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#include <memory>
#include <array>
#include <string>
#include <string_view>
#include <limits>
#include <regex>
#include <charconv>
#include <stdexcept>

extern "C" int perfsage_exclusive_projection(const int64_t*,const int64_t*,size_t,
    const int64_t*,const int64_t*,const int64_t*,const int64_t*,size_t,
    const int64_t*,size_t,int64_t*);
extern "C" int perfsage_select_function(const double*,size_t,int64_t,int64_t,int64_t*);
extern "C" int perfsage_running_supply(const int64_t*,const int64_t*,size_t,
    const int64_t*,const int64_t*,const double*,size_t,double,double*,int64_t*);
extern "C" int perfsage_running_branch(int64_t,int64_t,int64_t,int64_t,int64_t,int64_t*);

PERFSAGE_KERNEL int perfsage_lock_markers(const char* const* names,const size_t* sizes,
        size_t count,int64_t* output) {
    if (count && (!names || !sizes || !output)) return 2;
    static const std::regex internal(R"(\bLock contention on (.+?)\s*\(owner tid:)",std::regex::icase);
    static const std::regex monitor(R"(\bmonitor contention\b)",std::regex::icase);
    static const std::regex explicit_owner(R"(\bowner tid:\s*([0-9]+)\b)",std::regex::icase);
    static const std::regex reported_owner(R"(\bwith owner (.*?) \(([0-9]+)\))",std::regex::icase);
    static const std::regex location(R"(\bat (.*?)\s+waiters=)");
    static const std::regex caller(R"(\bblocking from (.*)$)");
    for (size_t i=0;i<count;++i) {
        if (!names[i] || sizes[i]>static_cast<size_t>(INT64_MAX)) return 2;
        auto* row=output+i*14;
        std::fill(row,row+14,0);
        const std::string value(names[i],sizes[i]);
        if (value.find('\0')!=std::string::npos) return 2;
        std::smatch match;
        const auto capture=[&](size_t slot,size_t group) {
            row[slot]=static_cast<int64_t>(match.position(group));
            row[slot+1]=static_cast<int64_t>(match.length(group));
        };
        if (std::regex_search(value,match,internal)) { row[0]=1;capture(2,1); }
        else if (std::regex_search(value,match,monitor)) row[0]=2;
        if (std::regex_search(value,match,explicit_owner)) {
            capture(4,1);
            const auto number=match.str(1);
            int64_t tid=0;
            const auto parsed=std::from_chars(number.data(),number.data()+number.size(),tid);
            if (parsed.ec==std::errc() && parsed.ptr==number.data()+number.size() && tid>0 && tid<=INT32_MAX)
                row[1]=tid;
        }
        if (row[0]==0) continue;
        if (std::regex_search(value,match,reported_owner)) { capture(6,1);capture(8,2); }
        if (std::regex_search(value,match,location)) capture(10,1);
        if (std::regex_search(value,match,caller)) capture(12,1);
    }
    return 0;
}

namespace {
struct NativeClue {std::string_view token;int64_t family;bool prefix=false;};
// Semantics/provenance: docs/code-maintainability-review.md, sparse Running.
// Match API/trace identifiers, not arbitrary occurrences of "gpu"/"native".
constexpr NativeClue native_clues[]={
    {"mediacodec",1},{"acodec",1},{"ccodec",1},{"omxcodec",1},
    {"omxnodeinstance",1},{"c2soft",1,true},{"c2.android.",1,true},
    {"oh_videodecoder_",1,true},{"oh_videoencoder_",1,true},
    {"oh_audiodecoder_",1,true},{"oh_audioencoder_",1,true},
    {"eglswapbuffers",2},{"eglswapbufferswithdamagekhr",2},
    {"eglcreatecontext",2},{"eglmakecurrent",2},{"glfinish",2},{"glflush",2},
    {"gldrawarrays",2},{"gldrawelements",2},
    {"vkqueuesubmit",2},{"vkqueuesubmit2",2},{"vkqueuepresentkhr",2},
    {"vkwaitforfences",2},{"vkdevicewaitidle",2},
    {"glteximage2d",7},{"gltexsubimage2d",7},{"teximage",7},{"texsubimage",7},
    {"texture upload",7},{"textrue upload",7},{"texture_upload",7},{"hardwarebitmapuploader",7},
    {"dequeuebuffer",3},{"queuebuffer",3},{"requestbuffer",3},{"flushbuffer",3},
    {"graphicbuffer",3},{"gralloc",3},{"ahardwarebuffer_",3,true},
    {"oh_nativewindow_",3,true},
    {"dodecode",4},{"bitmapfactory",4},{"skcodec",4},{"skandroidcodec",4},
    {"oh_imagedecoder_",4,true},
    {"audiotrack",5},{"audiorecord",5},{"audiomixer",5},
    {"aaudiostream_",5,true},{"oh_audiostreambuilder_",5,true},
    {"oh_audiorenderer_",5,true},{"oh_audiocapturer_",5,true}
};
bool identifier(unsigned char c) {
    return (c>='a'&&c<='z') || (c>='0'&&c<='9') || c=='_' || c=='$' || c>=128;
}
}
static int lowered_api_family(std::string_view lowered) {
    const auto arguments=lowered.find_first_of("([{");
    for(const auto& clue:native_clues) {
        size_t position=0;
        while((position=lowered.find(clue.token,position))!=std::string::npos) {
            const auto end=position+clue.token.size();
            // An upload name inside an argument does not identify an upload call.
            if(clue.family==7&&arguments!=std::string::npos&&end>arguments)break;
            if((position==0||!identifier(static_cast<unsigned char>(lowered[position-1])))&&
               (clue.prefix||end==lowered.size()||!identifier(static_cast<unsigned char>(lowered[end]))))
                return int(clue.family);
            ++position;
        }
    }
    return 0;
}
int perfsage::analysis::running_api_family(std::string_view name) {
    std::string lowered(name);
    for(auto& c:lowered)if(c>='A'&&c<='Z')c=static_cast<char>(c-'A'+'a');
    return lowered_api_family(lowered);
}
PERFSAGE_KERNEL int perfsage_sparse_running_clue(const int64_t* running,size_t count,
        int64_t duration,int64_t explanatory,int64_t minimum,const char* name,size_t length,
        int64_t* output) try {
    if (!output || (count&&!running) || (length&&!name) || duration<0 ||
            duration>9007199254740991LL || explanatory<0 || minimum<0) return 2;
    std::fill(output,output+3,0);
    int64_t covered=0;
    for (size_t i=0;i<count;++i) {
        if (running[i]<0 || running[i]>9007199254740991LL-covered) return 2;
        covered+=running[i];
    }
    output[1]=covered;output[2]=std::max<int64_t>(0,duration-covered);
    if (duration<1000000 || covered==0 || covered>duration ||
            explanatory==0 || explanatory>=minimum) return 0;
    std::string lowered(name?name:"",length);
    for (auto& c:lowered) if (c>='A'&&c<='Z') c=static_cast<char>(c-'A'+'a');
    output[0]=lowered_api_family(lowered);
    if(output[0])return 0;
    // Below-threshold execution is a marker lead, never a function-load root.
    // Generic frame wrappers do not identify a special operation.
    const auto begins=[&lowered](std::string_view prefix) {
        return lowered.compare(0,prefix.size(),prefix)==0;
    };
    if (lowered.empty() || lowered=="measure" || lowered=="layout" || lowered=="traversal" ||
        lowered=="draw" || lowered=="doframe" || begins("doframe ") ||
        begins("choreographer#doframe") || begins("binder transaction") ||
        begins("h:receivevsync") || begins("h:onvsyncevent")) return 0;
    output[0]=6;
    return 0;
} catch (...) {return 4;}

// Aggregate all measured exclusive leaves by known API mechanism. A generic
// label (family 6) can never become a root. Unknown Running is never allocated.
PERFSAGE_KERNEL int perfsage_running_mechanism(const int64_t* amounts,const char* const* names,
    const size_t* sizes,size_t count,int64_t observed,int64_t minimum,int64_t* output) try {
    if (!output || (count&&(!amounts||!names||!sizes)) || observed<0 || minimum<1) return 2;
    std::fill(output,output+4+count,0);
    std::array<int64_t,8> totals{};
    std::vector<int64_t> families(count,0);
    for(size_t i=0;i<count;++i) {
        if(amounts[i]<-9007199254740991LL || amounts[i]>9007199254740991LL) return 2;
        if(amounts[i]<=0) continue;
        int64_t clue[3]{};
        if(perfsage_sparse_running_clue(amounts+i,1,std::max<int64_t>(1000000,std::max(observed,amounts[i])),
            amounts[i],std::numeric_limits<int64_t>::max(),names[i],sizes[i],clue)) return 2;
        const auto family=clue[0];
        if(family<1 || family>7 || family==6) continue;
        if(totals[family]>9007199254740991LL-amounts[i]) return 2;
        totals[family]+=amounts[i];families[i]=family;
    }
    int64_t best=0;
    for(int64_t family=1;family<=7;++family)
        if(family!=6 && totals[family]>=minimum && totals[family]>totals[best]) best=family;
    if(!best) return 0;
    output[0]=best;output[1]=totals[best];output[3]=-1;
    for(size_t i=0;i<count;++i) if(families[i]==best) {
        output[4+output[2]++]=static_cast<int64_t>(i);
        if(output[3]<0 || amounts[i]>amounts[static_cast<size_t>(output[3])]) output[3]=static_cast<int64_t>(i);
    }
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_thread_business(const char* thread,size_t nt,
        const char* process,size_t np,int64_t trusted,int64_t* output) try {
    if (!output || (nt&&!thread) || (np&&!process) || (trusted!=0&&trusted!=1)) return 2;
    output[0]=0;output[1]=0;
    auto lower=[](const char* s,size_t n) {
        std::string value(s?s:"",n);
        for (auto& c:value) if (c>='A'&&c<='Z') c=static_cast<char>(c-'A'+'a');
        return value;
    };
    const auto name=lower(thread,nt);
    auto begins=[&name](std::string_view prefix){return name.compare(0,prefix.size(),prefix)==0;};
    if (name=="binder" || begins("binder:") || begins("binder_")) output[0]=1;
    else if (name=="hwbinder" || begins("hwbinder:") || begins("hwbinder_")) output[0]=2;
    else if (name=="vndbinder" || begins("vndbinder:") || begins("vndbinder_")) output[0]=3;
    else if (begins("os_ipc_") || begins("ipc_thread_") || begins("ipcthread_")) output[0]=4;
    else if (name=="ffrt" || begins("ffrt_") || begins("ffrt-") || begins("ffrt:")) output[0]=5;
    else if (begins("uv-worker") || begins("uv_worker") || name=="libuv" || name=="uvloop") output[0]=6;
    else if (begins("threadpool") || begins("pool-") || begins("asynctask #") ||
             name=="taskpool" || name=="taskexecutor") output[0]=7;
    else if (begins("kworker/") || begins("kworker/u") || begins("ksoftirqd/") ||
             begins("kswapd") || begins("migration/") || begins("rcu_")) output[0]=8;
    else if (begins("os_rpc_") || begins("rpcthread") || begins("rpc_thread")) output[0]=9;
    if (!output[0] || output[0]==8 || !trusted || !np) return 0;
    auto owner=lower(process,np);const auto slash=owner.find_last_of("/\\");
    if (slash!=std::string::npos) owner=owner.substr(slash+1);
    if (owner=="media.codec" || owner=="media.swcodec" || owner=="mediacodec" ||
        owner=="codec_service" || owner=="av_codec_service" ||
        owner.compare(0,23,"android.hardware.media.")==0) output[1]=1;
    else if (owner=="surfaceflinger" || owner=="render_service" || owner=="renderservice") output[1]=2;
    else if (owner=="audioserver" || owner=="audio_server" || owner=="audio_service") output[1]=3;
    else if (owner=="cameraserver" || owner=="camera_service" || owner=="camera_host") output[1]=4;
    else if (owner=="mediaserver" || owner=="media_service") output[1]=5;
    else if (owner=="foundation") output[1]=6;
    else if (owner=="system_server") output[1]=7;
    else if (owner=="appspawn" || owner=="nwebspawn" || owner=="zygote" || owner=="zygote64") output[1]=8;
    else if (owner=="samgr" || owner=="servicemanager" || owner=="hwservicemanager") output[1]=9;
    else if (owner=="accesstoken_service" || owner=="accesstoken_ser" || owner=="access_token") output[1]=10;
    else if (owner=="hdf_devmgr" || owner=="hdf_host") output[1]=11;
    return 0;
} catch (...) {return 4;}

// Domain composition stays in C++: prepare ancestry, measure exclusive work,
// project counts, rank and select a contribution in one call. Numeric modules
// remain reusable; this entry owns neither application scheduling nor report text.
static int measure_function_scope(
    const PerfsageFunctionScope* input, PerfsageFunctionResult* result,
    std::vector<int64_t>* call_output=nullptr,perfsage::FunctionCompute* compute=nullptr) try {
    if (!input || !result || (input->abi_version!=1 && input->abi_version!=2 && input->abi_version!=3) || !result->groups ||
        !result->order || !result->selection || (!input->calls && input->call_count) ||
        (!input->scheduler && input->scheduler_count) ||
        (!input->name_ranks && input->name_count) || (!input->deltas && input->name_count) ||
        input->duration<0 || input->duration>9007199254740991LL ||
        !std::isfinite(input->minimum_ms) || !std::isfinite(input->minimum_ratio)) return 2;
    const auto names=input->name_count, count=input->call_count;
    if(call_output) {
        if(input->abi_version!=1)return 2;
        call_output->assign(count*2,-1);
    }
    for (size_t i=0;i<names;++i) {
        if (input->name_ranks[i]<0 || !std::isfinite(input->deltas[i*2]) ||
            !std::isfinite(input->deltas[i*2+1]) || std::abs(input->deltas[i*2])>9007199254740992.0 ||
            std::abs(input->deltas[i*2+1])>9007199254740992.0) return 2;
    }
    std::fill(result->groups,result->groups+names*6,int64_t(0));
    std::fill(result->order,result->order+names,int64_t(-1));
    std::fill(result->selection,result->selection+8,int64_t(-1));
    const double minimum=std::max(std::trunc(input->minimum_ms*1000000.0),
                                  std::trunc(input->duration*input->minimum_ratio));
    if (!std::isfinite(minimum) || std::abs(minimum)>9007199254740991.0) return 2;
    // Binder transport scopes retain facts but cannot become causal leaves.
    // Legacy premeasurements included their load: recompute attribution here.
    if (input->abi_version==3) {
        bool wrappers=false;
        for (size_t i=0;i<count;++i) if (input->calls[i*9+7]==2) {wrappers=true;break;}
        if (wrappers) {
            auto scope=*input;
            scope.abi_version=input->call_threads?2:1;
            scope.measured_loads=nullptr;
            return measure_function_scope(&scope,result);
        }
    }
    if (input->abi_version==3) {
        if (names&&!input->measured_loads) return 2;
        for (size_t i=0;i<names*6;++i) if (input->measured_loads[i]<0) return 2;
        if (names) std::copy(input->measured_loads,input->measured_loads+names*6,result->groups);
        return 0;
    }
    if (input->abi_version==2) {
        if ((count&&!input->call_threads) || (input->scheduler_count&&!input->scheduler_threads)) return 2;
        std::unordered_map<int64_t,std::vector<size_t>> participants;
        std::vector<int64_t> threads;
        for (size_t i=0;i<count;++i) {
            const auto tid=input->call_threads[i];
            if (tid<0) return 2;
            if (participants.find(tid)==participants.end()) threads.push_back(tid);
            participants[tid].push_back(i);
        }
        for (auto tid:threads) {
            std::vector<int64_t> calls,scheduler,groups(names*6),order(names),selection(8);
            for (auto i:participants.at(tid)) calls.insert(calls.end(),input->calls+i*9,input->calls+(i+1)*9);
            for (size_t i=0;i<input->scheduler_count;++i) {
                if (input->scheduler_threads[i]<0) return 2;
                if (input->scheduler_threads[i]==tid)
                    scheduler.insert(scheduler.end(),input->scheduler+i*2,input->scheduler+(i+1)*2);
            }
            auto scope=*input;scope.abi_version=1;
            scope.calls=calls.data();scope.call_count=calls.size()/9;
            scope.scheduler=scheduler.data();scope.scheduler_count=scheduler.size()/2;
            PerfsageFunctionResult part{groups.data(),order.data(),selection.data()};
            const auto code=measure_function_scope(&scope,&part);
            if (code) return code;
            for (size_t i=0;i<groups.size();++i) {
                if (groups[i]>9007199254740991LL-result->groups[i]) return 2;
                result->groups[i]+=groups[i];
            }
        }
    } else {
    std::unordered_map<int64_t,int64_t> markers;
    std::unordered_map<int64_t,std::vector<size_t>> children;
    for (size_t i=0;i<count;++i) {
        const auto* row=input->calls+i*9;
        if (row[0]<0 || row[1]<0 || row[2]<0 || row[3]<0 || row[4]<0 || row[5]<0 ||
            row[6]<0 || static_cast<size_t>(row[6])>=names || row[7]<0 || row[7]>2 || row[8]<0 || row[8]>1) return 2;
        if (row[7]!=1 && row[3]) markers[row[3]]=row[4];
    }
    for (size_t i=0;i<count;++i) {
        const auto* row=input->calls+i*9;
        if (row[7]!=1) continue;
        auto parent=row[4]; std::unordered_set<int64_t> seen;
        while (markers.find(parent)!=markers.end() && seen.insert(parent).second) parent=markers.at(parent);
        children[parent].push_back(i);
    }
    std::vector<int64_t> bounds,running,offsets{0},child_bounds,child_running,identities;
    std::vector<size_t> positions;
    for (size_t i=0;i<count;++i) {
        const auto* row=input->calls+i*9;
        // Scope assembly supplies marker closure here; scheduler Unknown is
        // retained in coverage/call_states and never disqualifies known work.
        if (row[7]!=1 || !row[8]) continue;
        if(call_output)positions.push_back(i);
        bounds.insert(bounds.end(),row,row+2);running.push_back(row[2]);
        identities.insert(identities.end(),{row[6],row[5]});
        const auto found=children.find(row[3]);
        if (found!=children.end()) for (auto j:found->second) {
            const auto* child=input->calls+j*9;
            child_bounds.insert(child_bounds.end(),child,child+2);child_running.push_back(child[2]);
        }
        offsets.push_back(static_cast<int64_t>(child_running.size()));
    }
    if (!running.empty()) {
        std::vector<int64_t> numeric(call_output?running.size()*2:0);
        const auto status=perfsage::project_exclusive_calls(bounds.data(),running.data(),running.size(),
            offsets.data(),child_bounds.data(),child_running.data(),input->scheduler,input->scheduler_count,
            identities.data(),names,result->groups,call_output?numeric.data():nullptr,compute);
        if (status) return status;
        if(call_output)for(size_t i=0;i<positions.size();++i) {
            (*call_output)[positions[i]*2]=numeric[i*2];
            (*call_output)[positions[i]*2+1]=numeric[i*2+1];
        }
    }
    }
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_analyze_function_scope(
    const PerfsageFunctionScope* input, PerfsageFunctionResult* result) try {
    const auto code=measure_function_scope(input,result);
    if (code) return code;
    const auto names=input->name_count;
    const double minimum=std::max(std::trunc(input->minimum_ms*1000000.0),
                                  std::trunc(input->duration*input->minimum_ratio));
    std::vector<size_t> order;
    for (size_t i=0;i<names;++i) if (result->groups[i*6]) order.push_back(i);
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b){
        const auto* x=result->groups+a*6;const auto* y=result->groups+b*6;
        if (x[1]!=y[1]) return x[1]>y[1];
        if (x[2]!=y[2]) return x[2]>y[2];
        return input->name_ranks[a]<input->name_ranks[b];
    });
    std::vector<double> candidates;
    for (size_t i=0;i<order.size();++i) {
        const auto group=order[i];result->order[i]=static_cast<int64_t>(group);
        const auto* values=result->groups+group*6;
        if (values[1]>9007199254740991LL || values[0]>9007199254740991LL) return 2;
        candidates.insert(candidates.end(),{static_cast<double>(values[1]),input->deltas[group*2],
            input->deltas[group*2+1],static_cast<double>(values[0]),static_cast<double>(input->name_ranks[group])});
    }
    return perfsage_select_function(candidates.data(),order.size(),input->paired,
                                   static_cast<int64_t>(minimum),result->selection);
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_function_scope_abi() {return 3;}
PERFSAGE_KERNEL int perfsage_function_wrapper_abi() {return 1;}
PERFSAGE_KERNEL int perfsage_function_measurement_abi() {return 3;}
static int measure_function_scopes(const PerfsageFunctionMeasurement* requests,size_t count,
    std::vector<int64_t>* call_output=nullptr,perfsage::FunctionCompute* compute=nullptr) try {
    if (count&&!requests) return 2;
    if(call_output&&count!=1)return 2;
    std::vector<std::vector<int64_t>> measurements;
    std::vector<std::vector<int64_t>> loads;
    measurements.reserve(count);
    loads.reserve(count);
    for (size_t k=0;k<count;++k) {
        const auto& q=requests[k];
        if (!q.scope || !q.groups || !q.loads) return 2;
        const auto names=q.scope->name_count;
        std::vector<int64_t> exclusive(names*6),order(names),selection(8),totals(names*6);
        PerfsageFunctionResult result{exclusive.data(),order.data(),selection.data()};
        const auto code=measure_function_scope(q.scope,&result,call_output,compute);
        if (code) return code;
        for (size_t i=0;i<names;++i) {
            totals[i*6+3]=exclusive[i*6+1];totals[i*6+4]=exclusive[i*6+2];totals[i*6+5]=exclusive[i*6];
        }
        for (size_t i=0;i<q.scope->call_count;++i) {
            const auto* row=q.scope->calls+i*9;
            if (row[6]<0 || static_cast<size_t>(row[6])>=names) return 2;
            auto* total=totals.data()+static_cast<size_t>(row[6])*6;
            const int64_t values[]={1,std::max(int64_t(0),row[1]-row[0]),row[2]};
            for (size_t j=0;j<3;++j) {
                if (values[j]<0 || values[j]>INT64_MAX-total[j]) return 2;
                total[j]+=values[j];
            }
        }
        measurements.push_back(std::move(totals));
        loads.push_back(std::move(exclusive));
    }
    for (size_t k=0;k<count;++k) {
        std::copy(measurements[k].begin(),measurements[k].end(),requests[k].groups);
        std::copy(loads[k].begin(),loads[k].end(),requests[k].loads);
    }
    return 0;
} catch (...) {return 4;}

int perfsage::measure_function_calls(const PerfsageFunctionMeasurement& request,
        std::vector<int64_t>* output,FunctionCompute& compute) {
    return measure_function_scopes(&request,1,output,&compute);
}

PERFSAGE_KERNEL int perfsage_analysis_measurement_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_measure_analysis_scopes(const PerfsageAnalysisMeasurement* request) try {
    if (!request) return 2;
    std::vector<int64_t> indices,totals;
    const auto* resource=request->resources;
    if (resource) {
        if ((resource->axis_count&&!resource->indices) ||
            resource->axis_count>std::numeric_limits<size_t>::max()/3) return 2;
        indices.resize(resource->axis_count*2);
        const auto code=perfsage_frequency_summaries(resource->values,resource->weights,resource->value_count,
            resource->axes,resource->axis_count,indices.data());
        if (code) return code;
        if ((resource->aggregate_count&&!resource->aggregate_rows) ||
                (resource->aggregate_slots&&!resource->aggregate_totals) || resource->aggregate_count>SIZE_MAX/4) return 2;
        totals.assign(resource->aggregate_slots,0);
        for (size_t i=0;i<resource->aggregate_count;++i) {
            const auto* row=resource->aggregate_rows+i*4;
            if (row[0]<0 || static_cast<size_t>(row[0])>=totals.size() || row[3]<0 || row[3]>2) return 2;
            auto& total=totals[static_cast<size_t>(row[0])];int64_t value=row[1];
            if (row[3]==2) {
                if (row[2]<=row[1]) value=0;
                else {
                    if (row[1]<0 && row[2]>std::numeric_limits<int64_t>::max()+row[1]) return 2;
                    value=row[2]-row[1];
                }
            }
            if (row[3]==1) total=value;
            else {
                if ((value>0 && total>std::numeric_limits<int64_t>::max()-value) ||
                        (value<0 && total<std::numeric_limits<int64_t>::min()-value)) return 2;
                total+=value;
            }
        }
    }
    // Resource indices remain private until all function scopes succeed;
    // the function implementation itself also commits only a complete batch.
    const auto code=measure_function_scopes(request->functions,request->function_count);
    if (code) return code;
    if (resource && !indices.empty()) std::copy(indices.begin(),indices.end(),resource->indices);
    if (resource && !totals.empty()) std::copy(totals.begin(),totals.end(),resource->aggregate_totals);
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_pair_decision_abi() {return 2;}
PERFSAGE_KERNEL int perfsage_decide_pairs(const PerfsagePairRequest* requests,size_t count) try {
    constexpr int64_t limit=9007199254740991LL;
    if (count&&!requests) return 2;
    // Validate the complete batch before writing outputs.
    for (size_t k=0;k<count;++k) {
        const auto& q=requests[k];
        if (!q.states || !q.flags || !q.plan || !q.witnesses || !q.final ||
            (q.candidate_count&&(!q.candidates||!q.candidate_amounts)) || q.target<0 || q.baseline<0 ||
            q.target>limit || q.baseline>limit || q.threshold<1 || q.threshold>limit) return 2;
        for (size_t i=0;i<10;++i) if (q.states[i]<0 || q.states[i]>limit) return 2;
        for (size_t i=0;i<q.candidate_count;++i) {
            const auto* row=q.candidates+i*4;
            if (row[0]<0 || row[0]>=5 || row[1]<0) return 2;
            // Subtraction is only required for positive differences. Reject
            // overflow before publishing any batch output, including amounts.
            if (row[2]>row[3] && row[3]<0 && row[2]>std::numeric_limits<int64_t>::max()+row[3]) return 2;
        }
    }
    for (size_t k=0;k<count;++k) {
        const auto& q=requests[k];
        for (size_t i=0;i<q.candidate_count;++i) {
            const auto* row=q.candidates+i*4;
            q.candidate_amounts[i]=row[2]>row[3]?row[2]-row[3]:0;
        }
        std::array<int64_t,5> increases{},order{},best{},amounts{};
        best.fill(-1);
        const auto delta=q.target-q.baseline;
        for (size_t i=0;i<5;++i) {increases[i]=q.states[i]-q.states[i+5];order[i]=static_cast<int64_t>(i);}
        std::stable_sort(order.begin(),order.end(),[&](int64_t a,int64_t b){return increases[static_cast<size_t>(a)]>increases[static_cast<size_t>(b)];});
        const int64_t status=q.flags[0]?1:q.flags[1]?2:delta<q.threshold?(delta<=0?3:4):(!q.flags[2]||!q.flags[3])?5:0;
        std::fill(q.plan,q.plan+12,int64_t(-1));q.plan[0]=status;q.plan[1]=0;
        std::copy(order.begin(),order.end(),q.plan+2);
        for (auto state:order) if (increases[static_cast<size_t>(state)]>=q.threshold) q.plan[7+q.plan[1]++]=state;
        for (size_t i=0;i<5;++i) {q.witnesses[i*3]=-1;q.witnesses[i*3+1]=0;q.witnesses[i*3+2]=0;}
        if (!status) for (size_t i=0;i<q.candidate_count;++i) {
            const auto* row=q.candidates+i*4;const auto s=static_cast<size_t>(row[0]);
            const auto amount=q.candidate_amounts[i];
            if (amount>=q.threshold && (best[s]<0 || amount>amounts[s])) {best[s]=row[1];amounts[s]=amount;}
        }
        int64_t explained=0;std::vector<int64_t> impacts;
        if (!status) for (int64_t i=0;i<q.plan[1];++i) {
            const auto s=static_cast<size_t>(q.plan[7+i]);auto* out=q.witnesses+s*3;
            out[0]=best[s];
            if (best[s]<0) continue;
            out[1]=std::min({amounts[s],increases[s],std::max(int64_t(0),delta-explained)});
            out[2]=out[1]>=q.threshold?1:0;
            if (out[2]) {explained+=out[1];impacts.push_back(out[1]);}
        }
        std::fill(q.final,q.final+9,int64_t(-1));
        q.final[0]=status;q.final[1]=explained;q.final[2]=std::max(int64_t(0),delta-explained);
        if (!status && !impacts.empty()) q.final[0]=q.final[2]>=1000000?6:7;
        q.final[3]=static_cast<int64_t>(impacts.size());
        std::vector<size_t> ranking(impacts.size());
        for (size_t i=0;i<ranking.size();++i) ranking[i]=i;
        std::stable_sort(ranking.begin(),ranking.end(),[&](size_t x,size_t y){return impacts[x]>impacts[y];});
        for (size_t i=0;i<ranking.size();++i) q.final[4+i]=static_cast<int64_t>(ranking[i]);
    }
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_sleep_investigation_plan(const int64_t* facts,const int64_t* path,
        size_t count,int64_t maximum,int64_t* output) {
    if (!facts || !output || (count&&!path)) return 2;
    const bool java=facts[0] && !(facts[5] && facts[3]<facts[4]);
    output[0]=java?1:facts[1]?2:facts[2]?3:4;output[1]=0;
    if (output[0]==2) {
        for (size_t i=0;i<count;++i) if (path[i]==facts[6]) {output[1]=1;return 0;}
        if (maximum<0 || count>static_cast<size_t>(maximum)) output[1]=2;
    }
    return 0;
}
PERFSAGE_KERNEL int perfsage_blocker_priority(const int64_t* states,int64_t duration,double waiting,
        double blocker,const int64_t* flags,int64_t* output) {
    if (!states || !flags || !output || !std::isfinite(waiting) || !std::isfinite(blocker)) return 2;
    int64_t other=0;for (size_t i=0;i<5;++i) if (i!=1) other=std::max(other,states[i]);
    const bool dominant=states[1]>other;
    const auto waiting_rank=perfsage::analysis::priority_rank(flags[3],waiting);
    const auto blocker_rank=perfsage::analysis::priority_rank(flags[3],blocker);
    const bool lower=flags[0] && flags[1] && flags[2] && waiting_rank>=0 && blocker_rank>waiting_rank;
    const bool has_runnable=states[1]>0;
    output[0]=flags[2] && has_runnable && duration>0 && lower?1:has_runnable && !flags[4]?2:0;
    output[1]=lower?1:0;output[2]=dominant?1:0;
    output[3]=!flags[0]?1:!flags[1]?2:!flags[2] || !flags[3]?3:4;return 0;
}

PERFSAGE_KERNEL int perfsage_blocked_leaves_many(const int64_t* rows,size_t n,const int64_t* lexical,size_t names,
        const int64_t* named,const int64_t* binder,const int64_t* windows,size_t count,int64_t* output) try {
    if ((count&&(!output||!windows)) || (n&&(!rows||!named)) || (names&&(!lexical||!binder)) ||
            n>SIZE_MAX/9 || count>SIZE_MAX/2) return 2;
    for(size_t i=0;i<count;++i) if(windows[i*2]<0||windows[i*2+1]<windows[i*2]) return 2;
    std::unordered_map<int64_t,size_t> nodes;
    std::unordered_map<int64_t,std::vector<perfsage::Span>> children;
    for (size_t i=0;i<n;++i) nodes[rows[i*9+3]]=i;
    for (size_t i=0;i<n;++i) {
        const auto* row=rows+i*9;
        if (!row[7]) continue;
        auto parent=row[4];std::unordered_set<int64_t> seen;
        while (nodes.count(parent) && !rows[nodes.at(parent)*9+7] && seen.insert(parent).second)
            parent=rows[nodes.at(parent)*9+4];
        if (parent) children[parent].emplace_back(row[0],row[1]);
    }
    for(auto& entry:children) entry.second=perfsage::interval_union(std::move(entry.second));
    std::vector<int64_t> depths(n),parents(n,-1),projected(count*2,-1);
    for(size_t i=0;i<n;++i) if(named[i]&&rows[i*9+7] &&
        (rows[i*9+6]<0||static_cast<size_t>(rows[i*9+6])>=names)) return 2;
    for (size_t i=0;i<n;++i) {
        const auto* row=rows+i*9;
        if (!named[i] || !row[7]) continue;
        auto parent=row[4],depth=int64_t(0);std::unordered_set<int64_t> seen;
        while (parent && seen.insert(parent).second) {++depth;parent=nodes.count(parent)?rows[nodes.at(parent)*9+4]:0;}
        depths[i]=depth;parents[i]=static_cast<int64_t>(i);
        if (binder[static_cast<size_t>(row[6])]) {
            parents[i]=-1;parent=row[4];seen.clear();
            while (parent && nodes.count(parent) && seen.insert(parent).second) {
                const auto index=nodes.at(parent);const auto* ancestor=rows+index*9;
                if (ancestor[7] && named[index] && !binder[static_cast<size_t>(ancestor[6])]) {parents[i]=static_cast<int64_t>(index);break;}
                parent=ancestor[4];
            }
        }
    }
    for(size_t window=0;window<count;++window) {
        const auto a=windows[window*2],b=windows[window*2+1];
        std::tuple<int64_t,int64_t,int64_t,int64_t> best{-1,0,0,0};
        for(size_t i=0;i<n;++i) {
            const auto* row=rows+i*9;
            if(!named[i]||!row[7]) continue;
            const auto left=std::max(a,row[0]),right=std::min(b,row[1]);if(right<=left) continue;
            int64_t covered=0;
            const auto found=children.find(row[3]);
            if(found!=children.end()) {
                const auto& spans=found->second;
                auto child=std::lower_bound(spans.begin(),spans.end(),left,[](const perfsage::Span& span,int64_t stamp){return span.second<=stamp;});
                for(;child!=spans.end()&&child->first<right;++child)
                    covered+=std::max<int64_t>(0,std::min(right,child->second)-std::max(left,child->first));
            }
            const auto overlap=right-left-covered;if(!overlap) continue;
            const auto score=std::make_tuple(overlap,depths[i],row[0],lexical[static_cast<size_t>(row[6])]);
            if(score>best) {best=score;projected[window*2]=static_cast<int64_t>(i);projected[window*2+1]=parents[i];}
        }
    }
    if(count) std::copy(projected.begin(),projected.end(),output);
    return 0;
} catch (...) {return 4;}

PERFSAGE_KERNEL int perfsage_multithread_function_abi() {return 2;}

PERFSAGE_KERNEL int perfsage_analyze_running_scope(
    const PerfsageRunningScope* input, PerfsageRunningResult* result) try {
    if (!input || !result || input->abi_version!=1 || !input->functions || !result->functions ||
        !result->integers || !result->ratios || (!input->runs && input->run_count) ||
        (!input->run_cpus && input->run_count) || (!input->frequencies && input->frequency_count) ||
        (!input->frequency_cpus && input->frequency_count) || (!input->frequency_values && input->frequency_count) ||
        (!input->interrupts && input->interrupt_count) || (!input->interrupt_deltas && input->interrupt_delta_count) ||
        input->observed_duration<0 || input->observed_duration>9007199254740991LL ||
        input->observed_running<0 || input->observed_running>9007199254740991LL ||
        !std::isfinite(input->reference_frequency) || input->reference_frequency<0 ||
        !std::isfinite(input->threshold_ms) || !std::isfinite(input->blocker_ratio)) return 2;
    auto* out=result->integers;int64_t total=0,covered=0,interrupt=0,interrupt_delta=0,interrupt_index=-1;
    for (size_t i=0;i<input->run_count;++i) {
        const auto a=input->runs[i*2],b=input->runs[i*2+1];
        if (a<0 || b<a || b-a>9007199254740991LL-total) return 2;
        total+=b-a;
    }
    double optimized=0;
    if (input->reference_frequency>0) {
        const auto status=perfsage_running_supply(input->runs,input->run_cpus,input->run_count,
            input->frequencies,input->frequency_cpus,input->frequency_values,input->frequency_count,
            input->reference_frequency,&optimized,&covered);
        if (status) return status;
    }
    const double coverage=total?static_cast<double>(covered)/total:0;
    optimized+=std::max(int64_t(0),input->observed_running-covered);
    const double estimated=std::max(int64_t(0),input->observed_duration-input->observed_running)+optimized;
    const double threshold=std::trunc(input->threshold_ms*1000.0)*1000.0;
    if (!std::isfinite(estimated) || std::abs(estimated)>9007199254740991.0 ||
        (input->threshold_known && (!std::isfinite(threshold) || std::abs(threshold)>9007199254740991.0))) return 2;
    const auto estimate=static_cast<int64_t>(estimated),impact=std::max(int64_t(0),input->observed_duration-estimate);
    const double ratio=input->observed_running?optimized/input->observed_running:-1;
    const bool insufficient=input->blocker_scope?
        coverage>=.8 && input->observed_running && ratio<input->blocker_ratio && impact>0:
        input->threshold_known && coverage>=.8 && input->reference_frequency>0 && impact>0 &&
        input->observed_duration>=threshold && estimated<threshold;
    for (size_t i=0;i<input->interrupt_count;++i) {
        const auto value=input->interrupts[i];
        if (value<0 || value>9007199254740991LL-interrupt) return 2;
        interrupt+=value;
        if (interrupt_index<0 || value>input->interrupts[static_cast<size_t>(interrupt_index)]) interrupt_index=static_cast<int64_t>(i);
    }
    for (size_t i=0;i<input->interrupt_delta_count;++i) interrupt_delta=std::max(interrupt_delta,input->interrupt_deltas[i]);
    const auto code=perfsage_running_branch(insufficient?1:0,input->functions->paired,
        input->functions->duration,interrupt,interrupt_delta,out);
    if (code) return code;
    out[1]=interrupt_index;out[2]=total;out[3]=covered;out[4]=impact;out[5]=estimate;
    out[6]=input->threshold_known?static_cast<int64_t>(threshold):0;out[7]=insufficient?1:0;
    result->ratios[0]=coverage;result->ratios[1]=ratio;
    // A deadline-crossing supply estimate must not erase independently
    // measured workload. Both can participate in the saved impact ranking.
    if (out[0]==3 || (out[0]==1&&result->functions->groups&&
            result->functions->order&&result->functions->selection))
        return perfsage_analyze_function_scope(input->functions,result->functions);
    return 0;
} catch (...) {return 4;}

int perfsage::running_supply_output_rule(const PerfsageRunningScope& scope,const PerfsageRunningResult& result,int64_t impact_minimum) {
    if(!scope.functions||scope.functions->paired||!result.integers||!result.ratios||
            impact_minimum<0||scope.reference_frequency<=0||result.integers[2]<=0||result.integers[4]<=0||
            !std::isfinite(result.ratios[0])||result.ratios[0]<.8)return 0;
    if(!scope.blocker_scope&&scope.threshold_known&&result.integers[6]>0&&
        scope.observed_duration>=result.integers[6]&&result.integers[5]<result.integers[6])return 2;
    return result.integers[4]>=impact_minimum?1:0;
}

perfsage::RunningWitness perfsage::select_running_witness(const PerfsageRunningScope& scope,
        const PerfsageRunningResult& running,int64_t impact_minimum,const int64_t* excluded) {
    RunningWitness selected;
    if(!running.integers)return selected;
    const auto allowed=[&](int64_t code){return !excluded||!excluded[code];};
    const auto choose=[&](int64_t code,int64_t impact) {
        if(!allowed(code)) {
            // Retain the rejected identity for the existing exclusion receipt.
            if(selected.mechanism<0){selected.mechanism=code;selected.impact=impact;}
            return;
        }
        if(!selected.supported||impact>selected.impact) {
            selected.mechanism=code;selected.impact=impact;selected.supported=true;
        }
    };
    const auto branch=running.integers[0];
    if(branch==1)choose(1,running.integers[4]);
    else if(branch==2)choose(8,0);
    if((branch==1||branch==3)&&running.functions) {
        const auto& functions=*running.functions;
        if(functions.selection&&functions.order&&functions.groups&&functions.selection[0]>=0&&functions.selection[1]) {
            const auto position=functions.selection[0];
            if(scope.functions&&static_cast<size_t>(position)<scope.functions->name_count) {
                const auto name=functions.order[position];
                if(name>=0&&static_cast<size_t>(name)<scope.functions->name_count)choose(0,scope.functions->paired?static_cast<int64_t>(scope.functions->deltas[name*2]):functions.groups[name*6+1]);
            }
        }
    }
    selected.supply_rule=allowed(1)?running_supply_output_rule(scope,running,impact_minimum):0;
    if(selected.supply_rule)choose(1,running.integers[4]);
    return selected;
}

perfsage::FrameSupplyMeasurement perfsage::sum_frame_supply(const std::vector<FrameSupplyMeasurement>& parts) {
    FrameSupplyMeasurement total;
    const auto add=[](int64_t& to,int64_t value) {
        if(value<0||value>9007199254740991LL-to)throw std::invalid_argument("invalid frame supply measurement");
        to+=value;
    };
    for(const auto& part:parts) {
        if(part.covered>part.running||part.compute>part.covered||part.frequency>part.compute||
                part.limit>part.frequency||part.ramp>part.frequency-part.limit||part.cluster>part.compute)
            throw std::invalid_argument("frame supply source exceeds its measured parent");
        add(total.running,part.running);add(total.covered,part.covered);
        add(total.compute,part.compute);add(total.frequency,part.frequency);
        add(total.limit,part.limit);add(total.ramp,part.ramp);add(total.cluster,part.cluster);
    }
    return total;
}
