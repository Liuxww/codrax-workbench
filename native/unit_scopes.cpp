#include "trace_time.h"
#include "unit_scope_identity.h"
#include "package_identity.h"
#include "window_markers.h"
#include "aosp_markers.h"
#include "oh_frame_events.h"
#include "frame_marker_prefix.h"
#include "harmony_frame_marker.h"
#include "unit_execution_progress.h"
#include "unit_source_lanes.h"
#include "analysis_dependencies.h"
#include "unit_jank_features.h"
#include "analysis_unit_contract.h"
#include <filesystem>
#include "marker_semantics.h"
#include "unit_json.h"
#include "unit_fragments.h"
#include "unit_window_submission.h"
#include "unit_frame_experience.h"
#include "unit_content_paths.h"
#include "unit_source_probe.h"
#include "unit_buffer_dependencies.h"
#include "transaction_identity.h"
#include "unit_presentation.h"
#include "unit_presentation_ledger.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <deque>
#include <iomanip>
#include <iterator>
#include <limits>
#include <map>
#include <optional>
#include <regex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>
#include <utility>
#include <vector>

namespace {
using perfsage::facts::Array;
using perfsage::facts::Function;
using perfsage::facts::Object;
using perfsage::facts::Store;
using perfsage::facts::Value;
using perfsage::unit::FrameDirectoryRow;
using perfsage::unit::FrameLink;
using perfsage::unit::ScopeDescriptor;
using perfsage::unit::SourceEntry;
using perfsage::unit::SourceSet;
using perfsage::unit::SourceLease;
using I=std::int64_t;

struct FenceMarker {
    I start,end,tid,pid,id,parent;
    const char* name;
    const char* thread;
};
extern "C" int perfsage_fence_application_range(const FenceMarker*,std::size_t,
    const I*,std::size_t,I,I,I,I*,std::size_t);
extern "C" int perfsage_select_application_window(const I*,std::size_t,I,I,I,I*);
extern "C" int perfsage_busy_frame_scope(const I*,const I*,std::size_t,const FenceMarker*,std::size_t,I*);

const Object* object(const Value& value){return std::get_if<Object>(&value.data);}
const Array* array(const Value& value){return std::get_if<Array>(&value.data);}
const std::string* string(const Value& value){return std::get_if<std::string>(&value.data);}
const I* integer(const Value& value){return std::get_if<I>(&value.data);}
const double* real(const Value& value){return std::get_if<double>(&value.data);}
std::string text(const Value& value){const auto* p=string(value);return p?*p:std::string();}
std::string process_package(const Value& metadata,I pid) {
    const auto& names=metadata.at("process_names");
    if(!object(names))return {};
    const auto name=text(names.at(std::to_string(pid)));
    return perfsage::facts::package_label(name)?name:std::string();
}
std::string trim_space(std::string value) {
    const auto first=value.find_first_not_of(" \t\r\n"),last=value.find_last_not_of(" \t\r\n");
    return first==std::string::npos?std::string():value.substr(first,last-first+1);
}
const Array* optional_array(const Value& parent,const char* key) {
    const auto& value=parent.at(key);if(value.null())return nullptr;
    const auto* result=array(value);
    if(!result)throw std::invalid_argument(std::string("range_input.")+key+" must be an array");
    return result;
}
bool cancelled(const perfsage::unit::ControlView& control){return control.cancelled&&*control.cancelled!=0;}
void check_cancelled(const perfsage::unit::ControlView& control){if(cancelled(control))throw std::runtime_error("scope planning cancelled");}

// Source work borrows the existing unit slots. Only the caller
// publishes ordered results; workers never update shared progress or plans.
template<class Work,class Publish>
void plan_source_lanes(std::size_t count,const perfsage::unit::ControlView& control,Work work,Publish publish) {
    struct Resource {std::string read,write;std::uintmax_t bytes=0;bool independent=true;};
    const auto workers=std::max(std::size_t(1),std::min(count,control.workers));
    perfsage::unit::load_source_lanes(count,workers,0,
        [](std::size_t index){return Resource{std::to_string(index),{},0,true};},
        work,publish,[&]{check_cancelled(control);},count);
}

bool numeric_ns(const Value& value,I& output,const std::string& unit) {
    I scale=1;
    if(unit=="us"||unit=="microseconds")scale=1000;
    else if(unit=="ms"||unit=="milliseconds")scale=1000000;
    else if(unit=="s"||unit=="seconds")scale=1000000000;
    else if(unit!="ns"&&!unit.empty())return false;
    if(const auto* n=integer(value)) {
        if(*n<0||*n>(std::numeric_limits<I>::max)()/scale)return false;
        output=perfsage::microsecond_ns(*n*scale);return true;
    }
    const auto* n=real(value);if(!n||!std::isfinite(*n)||*n<0)return false;
    const double scaled=*n*static_cast<double>(scale);
    if(!std::isfinite(scaled)||scaled>=9223372036854775808.0)return false;
    if(scale==1&&std::floor(scaled)!=scaled)return false;
    // A decimal boundary such as 1.001 ms can multiply to 1000999.9999999999 ns.
    const auto ns=scale==1||std::floor(scaled)==scaled?scaled:std::nextafter(scaled,std::numeric_limits<double>::infinity());
    output=perfsage::microsecond_ns(static_cast<I>(ns));
    return true;
}

// A metric can carry multiple locations, all copied into each observation.
// Keep their original units and use the same endpoints as the native scope.
void normalize_coordinate(Value& row,const char* key,const std::string& unit) {
    const auto& raw=row.at(key);
    if(raw.null())return;
    I stamp=0;
    if(!numeric_ns(raw,stamp,unit))return;
    if(unit=="s"||unit=="seconds")row[key]=double(stamp)/1e9;
    else if(unit=="ms"||unit=="milliseconds")row[key]=double(stamp)/1e6;
    else if(unit=="us"||unit=="microseconds")row[key]=stamp/1000;
    else row[key]=stamp;
}

bool get_time(const Value& row,const char* ns_key,const char* us_key,const char* ms_key,I& output) {
    const auto& ns=row.at(ns_key);if(!ns.null())return numeric_ns(ns,output,"ns");
    const auto& us=row.at(us_key);if(!us.null())return numeric_ns(us,output,"us");
    const auto& ms=row.at(ms_key);if(!ms.null())return numeric_ns(ms,output,"ms");
    const std::string ns_name=ns_key,us_name=us_key,ms_name=ms_key;
    auto bare=[](std::string value){const auto pos=value.rfind('_');return pos==std::string::npos?value:value.substr(0,pos);};
    const auto unit=text(row.at("unit"));
    if(!unit.empty()) {
        const auto prefix=bare(ns_name);
        const auto& value=row.at(prefix);
        if(!value.null())return numeric_ns(value,output,unit);
    }
    static_cast<void>(us_name);static_cast<void>(ms_name);
    return false;
}
bool get_location_time(const Value& row,const char* key,I& output) {
    const auto& value=row.at(key);if(value.null())return false;
    const auto unit=text(row.at("unit"));
    return numeric_ns(value,output,unit.empty()?"ns":unit);
}
bool get_int_any(const Value& row,std::initializer_list<const char*> keys,I& output) {
    for(const auto* key:keys)if(!row.at(key).null()) {
        const auto* n=integer(row.at(key));if(!n)return false;output=*n;return true;
    }
    return false;
}
std::string selected_platform(const Value& descriptor,const Value& row) {
    const auto& by_side=row.at("frame_platform_by_side");
    auto value=object(by_side)?text(by_side.at(text(descriptor.at("side")))):std::string();
    if(value.empty())value=text(row.at("frame_platform"));if(value.empty())value=text(row.at("platform"));
    if(value.empty()||value=="auto"||(value=="guest"&&!descriptor.at("application_platform_detection").null()))
        value=text(descriptor.at("frame_platform"));
    if(value.empty())value=text(descriptor.at("platform"));
    if(value.empty())value=text(descriptor.at("analysis_platform"));
    std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return char(std::tolower(c));});
    return value;
}
std::string normalize_platform(const Value& descriptor,const Value& row) {
    if(descriptor.at("auto_frame_groups").integer())return "all";
    auto value=selected_platform(descriptor,row);
    if(value=="android")return "aosp";
    if(value=="openharmony")return "harmony";
    if(value=="guest")return "aosp";
    return value;
}
bool aosp_platform(const std::string& value){return value.empty()||value=="all"||value=="aosp";}
bool harmony_platform(const std::string& value){return value.empty()||value=="all"||value=="harmony";}
bool system_application_name(std::string name) {
    std::transform(name.begin(),name.end(),name.begin(),[](unsigned char c){return char(std::tolower(c));});
    static const std::set<std::string> names={"anim","android.anim","android.ui","android.display",
        "android.fg","android.bg","android.io","android.hft","surfaceflinger","system_server","render_service"};
    return names.count(name)||name.rfind("android.anim.",0)==0;
}
bool splashscreen_thread(const Store& store,I tid) {
    const auto* name=store.thread_name(tid);
    return name&&perfsage::aosp::splashscreen_comm(*name);
}
bool app_thread(const Store& store,I tid) {
    const auto* name=store.thread_name(tid);if(!name)return true;
    if(*name=="android.anim"||splashscreen_thread(store,tid))return false;
    // Keep abbreviated/unknown comms for the existing recovery pass. Only a
    // known non-package worker is excluded from the application frame roster.
    return name->empty()||*name=="<...>"||name->find('.')!=std::string::npos;
}
bool application_frame_thread(const Store& store,I tid) {
    const auto* name=store.thread_name(tid);
    if(perfsage::unit::render_service_name(name))return true;
    if(app_thread(store,tid))return true;
    if(name&&system_application_name(*name))return false;
    const auto* pid=store.process_id(tid);
    return pid&&*pid==tid&&tid>0&&!splashscreen_thread(store,tid);
}

bool parse_decimal(const std::string& input,I& output) {
    if(input.empty())return false;
    const auto* first=input.data();const auto* last=first+input.size();
    const auto parsed=std::from_chars(first,last,output);
    return parsed.ec==std::errc()&&parsed.ptr==last&&output>=0;
}
double round_half_even(double value) {
    if(!std::isfinite(value))throw std::runtime_error("cannot round a non-finite measurement");
    const double lower=std::floor(value),fraction=value-lower;
    if(fraction<0.5)return lower;
    if(fraction>0.5)return lower+1.0;
    return std::fmod(std::abs(lower),2.0)==0.0?lower:lower+1.0;
}
I round_nonnegative_i64(double value) {
    if(value<0||!std::isfinite(value))throw std::runtime_error("rounded measurement must be nonnegative and finite");
    const auto rounded=round_half_even(value);
    if(rounded>=static_cast<double>((std::numeric_limits<I>::max)()))return (std::numeric_limits<I>::max)();
    return static_cast<I>(rounded);
}
std::optional<I> capture(const std::regex& pattern,std::string_view name,std::size_t group=1) {
    name=perfsage::hitrace_name(name);
    std::match_results<std::string_view::const_iterator> match;
    if(!std::regex_search(name.begin(),name.end(),match,pattern)||group>=match.size())return {};
    const auto* first=name.data()+match.position(group);const auto* last=first+match.length(group);I value=0;
    const auto parsed=std::from_chars(first,last,value);
    if(parsed.ec!=std::errc{}||parsed.ptr!=last||value<0)return {};return value;
}

struct FrameRef {
    std::size_t row=0;
    I tid=0,identity=-1,start=0,end=0,source_call=-1,process=-1;
    std::string name,platform;
};
struct ContainingFrame {std::size_t index=0;std::string association;};
std::optional<ContainingFrame> containing_frame(const std::vector<Function>&,const Function&);
std::optional<I> aosp_jank_count(const Function&);
constexpr double marker_period_ms=16.6;
void validate_jank_period_ms(const Value&);
I jank_severity_ns(I,double);

// Fence application inference is Trace-owned, rather than a side effect of
// whichever callback happens to be nearest the observation window.
bool requested_application_thread(const Store&,I,const std::string&);
bool fence_application_thread(const Store& store,I tid,bool harmony,const std::string& requested={}) {
    if(splashscreen_thread(store,tid))return false;
    const auto* pid=store.process_id(tid);
    const auto* name=store.thread_name(tid);
    if(pid&&*pid>0&&*pid!=tid)return false;
    if(name&&system_application_name(*name))return false;
    // A recorded main thread can have a package comm truncated to 15 bytes,
    // including a suffix without dots. Its observed frame must not appear
    // only when the caller supplies a matching application preference.
    const bool truncated_main=pid&&*pid==tid&&name&&name->size()==15;
    return harmony||app_thread(store,tid)||truncated_main||
        (!requested.empty()&&requested_application_thread(store,tid,requested));
}
Value fence_application_selection(const Store& store,const std::vector<FrameRef>& frames,
    const std::string& platform,const perfsage::unit::ControlView& control,const std::string& requested={}) {
    std::set<I> tids,observed;
    const bool harmony=platform=="harmony";
    for(const auto& frame:frames)if(frame.platform==(harmony?"harmony":"aosp"))observed.insert(frame.tid);
    // Include native content clients without UI callbacks as well as apps
    // with missing frame markers. Both still have a Trace-owned main thread.
    for(const auto& thread:store.thread_names()) {
        const auto* pid=store.process_id(thread.first);
        if(pid&&*pid==thread.first&&(thread.second.find('.')!=std::string::npos||
           (!requested.empty()&&requested_application_thread(store,thread.first,requested))))observed.insert(thread.first);
    }
    for(const auto tid:observed) {
        if(!fence_application_thread(store,tid,harmony,requested))continue;
        tids.insert(tid);
    }
    std::vector<std::pair<I,I>> ranked;
    for(const auto tid:tids) {
        check_cancelled(control);I running=0;
        // Scheduler rows are disjoint. Sum CPU Running only, across the entire
        // source; doFrame duration and blocked time are not CPU load.
        for(const auto& state:store.state_rows(tid))if(state.kind==1&&state.end()>state.start())
            running+=state.end()-state.start();
        ranked.emplace_back(tid,running);
    }
    std::sort(ranked.begin(),ranked.end(),[](const auto& a,const auto& b){
        return a.second!=b.second?a.second>b.second:a.first<b.first;
    });
    Array candidates;
    for(const auto& candidate:ranked) {
        const auto* name=store.thread_name(candidate.first);const auto* pid=store.process_id(candidate.first);
        candidates.emplace_back(Object{{"thread_id",candidate.first},{"thread_name",name?Value(*name):Value()},
            {"process_id",pid?Value(*pid):Value()},{"running_ns",candidate.second},
            {"scheduler_observed",!store.state_rows(candidate.first).empty()}});
    }
    return Object{{"method","trace_application_running_load"},{"load_scope","whole_trace"},
        {"tie_break","thread_id_ascending"},{"selected_thread_id",ranked.empty()?Value():Value(ranked.front().first)},
        {"candidates",std::move(candidates)}};
}
struct FenceWindowIndex {
    std::vector<I> frame_prefix_end;
    struct Focus {std::vector<const Function*> rows;std::vector<I> prefix_end;};
    std::map<I,Focus> focus;
};
struct FenceApplicationCache {
    std::map<std::pair<std::size_t,std::string>,Value> explicit_candidates;
    std::map<std::size_t,FenceWindowIndex> windows;
};
struct FenceTemporalCandidates {std::vector<const FrameRef*> frames;bool truncated=false;};
// Immutable interval index per source. Prefix maxima answer membership in any
// chronologically earlier window without copying ranges for every input row.
struct FenceWindowEndHistory {
    std::vector<I> starts,prefix_ends;
    std::map<std::size_t,std::size_t> ranks;
    bool excludes(I end,std::size_t rank) const {
        const auto stop=starts.begin()+static_cast<std::ptrdiff_t>(rank);
        const auto found=std::upper_bound(starts.begin(),stop,end);
        return found!=starts.begin()&&prefix_ends[std::size_t(found-starts.begin()-1)]>end;
    }
};
FenceTemporalCandidates relevant_fence_frames(const std::vector<FrameRef>& frames,FenceWindowIndex& index,
    I start,I end,I period,const std::string& platform,const perfsage::unit::ControlView& control,
    std::optional<I> explicit_tid={},const FenceWindowEndHistory* history=nullptr,std::size_t rank=0) {
    if(index.frame_prefix_end.size()!=frames.size()) {
        index.frame_prefix_end.clear();index.frame_prefix_end.reserve(frames.size());I maximum=-1;
        for(std::size_t i=0;i<frames.size();++i) {
            if((i&1023)==0)check_cancelled(control);
            maximum=std::max(maximum,frames[i].end);index.frame_prefix_end.push_back(maximum);
        }
    }
    const I lookback=period>(std::numeric_limits<I>::max)()/3?(std::numeric_limits<I>::max)():3*period;
    const I lower=start>lookback?start-lookback:0;
    const auto first=std::upper_bound(index.frame_prefix_end.begin(),index.frame_prefix_end.end(),lower);
    std::deque<const FrameRef*> prior;std::vector<const FrameRef*> overlap;const FrameRef* longest=nullptr;
    std::size_t observed=0,prior_count=0;bool truncated=false;
    for(std::size_t i=std::size_t(first-index.frame_prefix_end.begin());i<frames.size()&&frames[i].start<end;++i) {
        if((i&1023)==0)check_cancelled(control);const auto& frame=frames[i];
        if(frame.end<=lower||(history&&history->excludes(frame.end,rank))||(explicit_tid&&frame.tid!=*explicit_tid)||
           !((frame.platform=="aosp"&&aosp_platform(platform))||(frame.platform=="harmony"&&harmony_platform(platform))))continue;
        // FrameDirectory contains closed, complete calls. Crossing the user's
        // right boundary does not make an overlapping call incomplete.
        // The historical discovery pass is chronological and bounded to 1M.
        if(observed++>=1000000){truncated=true;break;}
        if(frame.end<=start) {
            ++prior_count;prior.push_back(&frame);if(prior.size()>256)prior.pop_front();
        }
        else {
            if(!longest||frame.end-frame.start>longest->end-longest->start)longest=&frame;
            if(overlap.size()<256)overlap.push_back(&frame);else truncated=true;
        }
    }
    if(longest&&std::find(overlap.begin(),overlap.end(),longest)==overlap.end()) {
        overlap.back()=longest;
        std::stable_sort(overlap.begin(),overlap.end(),[](const auto* a,const auto* b){
            return std::tie(a->start,a->tid)<std::tie(b->start,b->tid);});
    }
    const auto remaining=256-overlap.size();const auto kept=std::min(remaining,prior.size());
    FenceTemporalCandidates result;result.truncated=truncated||prior_count>kept;
    result.frames.reserve(kept+overlap.size());
    // Unlike Python prior[-0:], an exhausted budget admits no prior frames.
    result.frames.insert(result.frames.end(),prior.end()-static_cast<std::ptrdiff_t>(kept),prior.end());
    result.frames.insert(result.frames.end(),overlap.begin(),overlap.end());return result;
}
bool startup_shell_assistant(const std::string&);
bool startup_desktop_name(const std::string&,const std::vector<std::string>&);
bool startup_binder_worker(const std::string&);
bool excluded_auto_frame_owner(const Store& store,I tid,bool by_frame) {
    const auto pid=store.process_id(tid);
    const auto* owner=store.thread_name(pid?*pid:tid);
    // Frame producers and foreground application candidates have different admission rules.
    return owner&&!perfsage::unit::render_service_name(owner)&&!(by_frame&&perfsage::unit::sceneboard_name(owner))&&
        (system_application_name(*owner)||startup_shell_assistant(*owner)||startup_desktop_name(*owner,{}));
}
Value window_application_selection(const Store& store,const std::vector<const FrameRef*>& frames,
    I start,I end,FenceWindowIndex& index,const perfsage::unit::ControlView& control) {
    std::map<I,std::vector<const FrameRef*>> grouped;
    for(const auto* frame:frames)
        if(fence_application_thread(store,frame->tid,frame->platform=="harmony"))
            grouped[frame->tid].push_back(frame);
    const auto count=grouped.size();
    static const std::regex system(R"(^(?:android\.anim|system_server|surfaceflinger|render_service|rsmainthread|sceneboard|.*launcher.*)$)",std::regex::icase);
    if(count>=2)for(auto it=grouped.begin();it!=grouped.end();) {
        const auto* name=store.thread_name(it->first);const auto value=name?*name:std::string();
        if(std::regex_search(value,system)||startup_binder_worker(value)||startup_shell_assistant(value)||
           startup_desktop_name(value,{}))it=grouped.erase(it);else ++it;
    }
    Array candidates;
    auto finish=[&](I chosen,const char* method,const char* reason) {
        return Value(Object{{"status",chosen>0?"selected":"unresolved"},{"method",method},{"reason",reason},
            {"load_scope","window_frame_intersection_union"},{"candidate_count",I(count)},
            {"selected_thread_id",chosen>0?Value(chosen):Value()},{"candidates",std::move(candidates)}});
    };
    auto candidate=[&](I tid,I running,I frame_count,bool focused) {
        const auto* name=store.thread_name(tid);const auto* pid=store.process_id(tid);
        candidates.emplace_back(Object{{"thread_id",tid},{"thread_name",name?Value(*name):Value()},
            {"process_id",pid?Value(*pid):Value()},{"running_ns",running},{"window_frame_count",frame_count},
            {"focused",focused},{"scheduler_observed",!store.state_rows(tid).empty()}});
    };
    if(grouped.empty())return finish(0,"unresolved",count?"no_application_candidate":"no_frame_candidate");
    if(grouped.size()==1) {
        const I tid=grouped.begin()->first;candidate(tid,0,I(grouped.begin()->second.size()),false);
        return finish(tid,"single_application_candidate","");
    }
    static const std::regex focus_marker(R"(MSG_WINDOW_FOCUS_CHANGED|(?:on)?WindowFocusChanged)",std::regex::icase);
    static const std::regex lost(R"((?:hasFocus|focused|focus)\s*[=:]\s*(?:false|0)\b)",std::regex::icase);
    std::set<I> focused;
    for(const auto& entry:grouped) {
        check_cancelled(control);const I tid=entry.first;
        auto found=index.focus.find(tid);
        if(found==index.focus.end()) {
            FenceWindowIndex::Focus focus;I maximum=-1;
            const auto& functions=store.function_rows(tid);
            for(std::size_t i=0;i<functions.size();++i) {
                if((i&1023)==0)check_cancelled(control);
                if(std::regex_search(functions[i].name(),focus_marker))focus.rows.push_back(&functions[i]);
            }
            std::stable_sort(focus.rows.begin(),focus.rows.end(),[](const auto* a,const auto* b){return a->start()<b->start();});
            for(const auto* row:focus.rows){maximum=std::max(maximum,row->end());focus.prefix_end.push_back(maximum);}
            found=index.focus.emplace(tid,std::move(focus)).first;
        }
        const auto& focus=found->second;const Function* latest=nullptr;
        const auto first=std::upper_bound(focus.prefix_end.begin(),focus.prefix_end.end(),start);
        for(std::size_t i=std::size_t(first-focus.prefix_end.begin());i<focus.rows.size()&&focus.rows[i]->start()<end;++i)
            if(focus.rows[i]->end()>start&&(!latest||focus.rows[i]->start()>latest->start()))latest=focus.rows[i];
        if(latest&&!std::regex_search(latest->name(),lost))focused.insert(tid);
    }
    if(focused.size()==1) {
        for(const auto& entry:grouped)candidate(entry.first,0,I(entry.second.size()),focused.count(entry.first)!=0);
        return finish(*focused.begin(),"window_focus","");
    }
    std::map<I,std::tuple<bool,I,I>> ranks;bool any_running=false;
    for(const auto& entry:grouped) {
        check_cancelled(control);const I tid=entry.first;std::set<std::pair<I,I>> clipped;
        for(const auto* frame:entry.second)if(frame->start<end&&frame->end>start)
            clipped.emplace(std::max(start,frame->start),std::min(end,frame->end));
        std::vector<std::pair<I,I>> merged;
        for(const auto& interval:clipped) {
            if(!merged.empty()&&interval.first<=merged.back().second)merged.back().second=std::max(merged.back().second,interval.second);
            else merged.push_back(interval);
        }
        I running=0;const auto& states=store.state_rows(tid);
        for(const auto& interval:merged) {
            const I a=(interval.first/1000)*1000;
            const I b=interval.second>(std::numeric_limits<I>::max)()-999?(std::numeric_limits<I>::max)():
                std::max(a+1000,((interval.second+999)/1000)*1000);
            auto state=std::lower_bound(states.begin(),states.end(),a,[](const auto& row,I stamp){return row.end()<=stamp;});
            for(;state!=states.end()&&state->start()<b;++state)if(state->kind==1)
                running+=std::max<I>(0,std::min(b,state->end())-std::max(a,state->start()));
        }
        any_running|=running>0;ranks[tid]={focused.count(tid)!=0,running,I(clipped.size())};
        candidate(tid,running,I(clipped.size()),focused.count(tid)!=0);
    }
    if(!any_running)return finish(0,"unresolved","application_running_evidence_missing");
    std::tuple<bool,I,I> best{false,-1,-1};I chosen=0;bool tie=false;
    for(const auto& rank:ranks) {
        if(rank.second>best){best=rank.second;chosen=rank.first;tie=false;}
        else if(rank.second==best)tie=true;
    }
    return tie?finish(0,"unresolved","equal_application_candidates"):finish(chosen,"draw_running","");
}

std::string requested_application_key(std::string value) {
    value=trim_space(std::move(value));
    std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return char(std::tolower(c));});
    if(value=="微信"||value=="wechat")return "com.tencent.mm";
    return value;
}
const Value& application_field(const Value& value,const char* key) {
    static const Value missing;return object(value)?value.at(key):missing;
}
std::optional<std::size_t> source_by_identity(const SourceSet&,const Value&);
using perfsage::facts::matches_package_comm_suffix;
bool requested_application_name(const std::string& name,const std::string& requested) {
    if(system_application_name(name))return false;
    const auto value=requested_application_key(name),key=requested_application_key(requested);
    return value==key||(!key.empty()&&value.rfind(key+":",0)==0)||
        matches_package_comm_suffix(value,key);
}
bool requested_application_thread(const Store& store,I tid,const std::string& requested) {
    if(const auto* name=store.thread_name(tid);name&&requested_application_name(*name,requested))return true;
    const auto* pid=store.process_id(tid);
    const auto* name=pid?store.thread_name(*pid):nullptr;
    return name&&requested_application_name(*name,requested);
}

// Selection consumes the existing detector/startup plan. A negative check
// keeps that plan intact; it is not permission to manufacture app findings.
void select_requested_application(perfsage::unit::ScopePlan& plan,const SourceSet& sources,
    std::vector<std::vector<FrameRef>>& frames,perfsage::unit::FrameDirectory& directory,
    const std::string& kind,const std::string& requested,const perfsage::unit::ControlView& control) {
    const bool fence=kind=="fence-gap"||kind=="fence-window";
    if(requested.empty()||(!fence&&kind!="trace"&&kind!="startup"&&kind!="auto-startup"&& !kind.empty()))return;
    std::vector<bool> selected(sources.entries.size(),false);
    std::vector<I> problem_counts(sources.entries.size(),0);
    const bool startup=kind=="startup"||kind=="auto-startup";
    const auto belongs=[&](const ScopeDescriptor& scope) {
        const auto& entry=sources.acquire(scope.source_index);if(!entry.store)return false;
        // Window input labels are user intent, not an observed application
        // identity. Work-based startup discovery saves the actual comm here.
        if(!scope.observation.at("observed_application_name").null())
            return requested_application_name(text(scope.observation.at("observed_application_name")),requested)||
                requested_application_thread(*entry.store,scope.tid,requested);
        if(fence) {
            if(const auto* candidates=array(application_field(planned_frame_decision(scope),"candidate_frames")))
                for(const auto& frame:*candidates)if(requested_application_thread(*entry.store,frame.at("thread_id").integer(),requested))return true;
            return requested_application_thread(*entry.store,scope.tid,requested);
        }
        for(const auto* value:{&scope.observation,&scope.observation.at("scope"),
                &application_field(scope.observation.at("metric"),"scope")})
            for(const auto* key:{"application_name","application","app_name"})
                if(requested_application_name(text(application_field(*value,key)),requested))return true;
        return requested_application_thread(*entry.store,scope.tid,requested);
    };
    for(const auto& scope:plan.scopes)if(belongs(scope)&&
        (startup?scope.purpose=="startup":fence?scope.purpose.rfind("fence_",0)==0:scope.purpose=="jank"||scope.purpose=="frame_interval"))
        ++problem_counts[scope.source_index];
    Array checks;
    for(std::size_t source=0;source<sources.entries.size();++source) {
        check_cancelled(control);const auto& entry=sources.acquire(source);
        bool observed=problem_counts[source]>0,incomplete_startup=false,exact_identity=false;I frame_count=0,measured_count=0;
        std::set<I> suffix_processes;
        if(entry.store) {
            for(const auto& thread:entry.store->thread_names())
                if(requested_application_name(thread.second,requested)) {
                    observed=true;
                    const auto name=requested_application_key(thread.second),key=requested_application_key(requested);
                    if(name==key||name.rfind(key+":",0)==0)exact_identity=true;
                    else {const auto* pid=entry.store->process_id(thread.first);suffix_processes.insert(pid?*pid:thread.first);}
                }
            for(const auto& frame:frames[source])if(requested_application_thread(*entry.store,frame.tid,requested)) {
                ++frame_count;if(directory.rows[frame.row].detection_state>=0)++measured_count;
            }
            if(startup&&!problem_counts[source])for(const auto& thread:entry.store->function_threads()) {
                if(!requested_application_thread(*entry.store,thread.first,requested))continue;
                for(const auto& call:thread.second)
                    if(call.name().find("bindApplication")!=std::string::npos||call.name().find("LaunchAbility")!=std::string::npos||
                       call.name().find("launching:")!=std::string::npos||call.name().find("activityStart")!=std::string::npos)
                        incomplete_startup=true;
            }
        }
        const bool ambiguous=!exact_identity&&suffix_processes.size()>1;
        selected[source]=problem_counts[source]>0&&!ambiguous;
        const char* status=ambiguous?"application_identity_ambiguous":selected[source]?"observed":!entry.store?"source_unavailable":
            entry.store->quality_count>0?"insufficient_evidence":!observed?"application_not_observed":
            startup?(incomplete_startup?"startup_evidence_incomplete":"no_startup_observed"):
            fence?"no_application_frame_in_window":
            measured_count>0?"no_jank_observed":"insufficient_evidence";
        checks.emplace_back(Object{{"source_id",entry.descriptor.at("source_id")},
            {"requested_application",requested},{"application_key",requested_application_key(requested)},
            {"analysis_kind",startup?"startup":fence?"fence-gap":"trace"},{"status",status},
            {"selection",selected[source]?"requested_application":"default_analysis"},
            {"identity_match","full_name_or_package_comm_suffix15"},
            {"application_observed",observed},{"requested_frame_count",frame_count},
            {"requested_problem_count",problem_counts[source]},{"evidence_scope","captured_trace"}});
    }
    // Each window has already selected its app or kept that row's defaults.
    if(fence){plan.frame_inventory["application_checks"]=std::move(checks);return;}
    std::set<std::string> metric_ids;
    std::map<I,I> scope_indices,metric_indices;
    plan.scopes.erase(std::remove_if(plan.scopes.begin(),plan.scopes.end(),[&](const auto& scope){
        return selected[scope.source_index]&&!belongs(scope);
    }),plan.scopes.end());
    for(std::size_t index=0;index<plan.scopes.size();++index) {
        auto& scope=plan.scopes[index];scope_indices[static_cast<I>(scope.ordinal)]=static_cast<I>(index);scope.ordinal=index;
        const auto& id=application_field(scope.observation.at("metric"),"metric_id");if(!id.null())metric_ids.insert(id.json());
    }
    auto& metrics=plan.metrics.items();
    I old_metric=0,next_metric=0;
    metrics.erase(std::remove_if(metrics.begin(),metrics.end(),[&](const Value& metric){
        const auto source=source_by_identity(sources,metric);const auto source_lease=source?sources.acquire(*source):SourceLease();
        const bool drop=source&&selected[*source]&&!metric_ids.count(metric.at("metric_id").json());
        if(!drop)metric_indices[old_metric]=next_metric++;
        ++old_metric;return drop;
    }),metrics.end());
    auto& associations=plan.metric_associations.items();
    associations.erase(std::remove_if(associations.begin(),associations.end(),[&](Value& row){
        const auto* index=integer(row.at("metric_index"));
        if(!index)return false;
        const auto found=metric_indices.find(*index);if(found==metric_indices.end())return true;
        row["metric_index"]=found->second;return false;
    }),associations.end());
    const auto remap_scope=[&](Value& row) {
        const auto* index=integer(row.at("scope_ordinal"));if(!index)return;
        const I begin=*index,count=std::max<I>(1,row.at("thread_count").integer(1));I first=-1,kept=0;
        for(I offset=0;offset<count;++offset)if(const auto found=scope_indices.find(begin+offset);found!=scope_indices.end()) {
            if(first<0)first=found->second;
            ++kept;
        }
        if(first<0){std::get<Object>(row.data).erase("scope_ordinal");row["status"]="outside_requested_application";}
        else row["scope_ordinal"]=first;
        if(!row.at("thread_count").null())row["thread_count"]=kept;
    };
    for(auto& row:associations)remap_scope(row);
    for(auto& row:plan.external_frame_resolution.items())remap_scope(row);
    // Selected RS animations belong to the reported bundle while their
    // callbacks remain owned by render_service in the frame directory.
    std::set<std::tuple<std::size_t,I,I>> animation_frames;
    for(const auto& scope:plan.scopes) {
        const auto& metadata=application_field(scope.observation.at("metric"),"scope");
        if(text(application_field(metadata,"application_identity_source"))=="harmony_animation_bundle")
            animation_frames.emplace(scope.source_index,scope.tid,metadata.at("receive_vsync_start_ns").integer());
    }
    std::vector<std::size_t> remap(directory.rows.size(),directory.rows.size());
    std::vector<FrameDirectoryRow> retained;retained.reserve(directory.rows.size());
    for(std::size_t index=0;index<directory.rows.size();++index) {
        const auto& row=directory.rows[index];
        if(selected[row.source_index]&&!animation_frames.count({row.source_index,row.tid,row.start_ns})&&
           !requested_application_thread(*sources.acquire(row.source_index).store,row.tid,requested))continue;
        remap[index]=retained.size();retained.push_back(row);
    }
    for(auto& source:frames) {
        source.erase(std::remove_if(source.begin(),source.end(),[&](const auto& frame){return remap[frame.row]>=retained.size();}),source.end());
        for(auto& frame:source)frame.row=remap[frame.row];
    }
    std::map<std::size_t,perfsage::unit::AospFrameWindow> retained_windows;
    for(auto& [index,window]:directory.aosp_windows)
        if(remap[index]<retained.size())retained_windows.emplace(remap[index],std::move(window));
    directory.aosp_windows=std::move(retained_windows);
    decltype(directory.rs_cycles) retained_cycles;
    for(const auto& [index,cycle]:directory.rs_cycles)
        if(remap[index]<retained.size())retained_cycles.emplace(remap[index],cycle);
    directory.rs_cycles=std::move(retained_cycles);
    auto& samples=plan.threshold_samples;
    samples.erase(std::remove_if(samples.begin(),samples.end(),[&](const auto& sample) {
        const auto& frame=sample.frame;
        return selected[frame.source_index]&&
            !requested_application_thread(*sources.acquire(frame.source_index).store,frame.tid,requested);
    }),samples.end());
    directory.rows=std::move(retained);
    auto remap_frame_index=[&](Value& row) {
        const auto* index=integer(row.at("frame_index"));
        if(!index||*index<0||std::size_t(*index)>=remap.size())return;
        const auto mapped=remap[std::size_t(*index)];
        if(mapped<directory.rows.size())row["frame_index"]=static_cast<I>(mapped);
        else std::get<Object>(row.data).erase("frame_index");
    };
    for(auto& scope:plan.scopes) {
        remap_frame_index(scope.observation);
        if(scope.radar_operation_frame)
            scope.observation["metric_index"]=metric_indices.at(scope.observation.at("metric_index").integer());
        if(scope.radar_operation_frame&&scope.radar_operation_frame->directory_row) {
            auto& row=scope.radar_operation_frame->directory_row;
            const auto mapped=remap[*row];
            if(mapped<directory.rows.size())row=mapped;
            else row.reset();
        }
    }
    for(auto& row:associations)remap_frame_index(row);
    for(auto& row:plan.external_frame_resolution.items())remap_frame_index(row);
    plan.frame_inventory["application_checks"]=std::move(checks);
}

I function_identity(const Store& store,std::size_t index,const Function& row) {
    return text(store.metadata.at("source_ref_kind"))=="sqlite_row_id"?row.line:static_cast<I>(index);
}
std::string python_string(const Value& value) {
    if(value.null())return "None";
    if(const auto* item=string(value))return *item;
    if(const auto* item=integer(value))return std::to_string(*item);
    if(const auto* item=std::get_if<bool>(&value.data))return *item?"True":"False";
    if(const auto* item=real(value)) {
        std::ostringstream output;output<<std::setprecision(std::numeric_limits<double>::max_digits10)<<*item;
        auto result=output.str();if(result.find_first_of(".eE")==std::string::npos)result+=".0";return result;
    }
    return value.json();
}

struct FrameScanStats {
    std::uint64_t functions=0,receive_candidates=0,frame_regex_calls=0,marker_checks=0;
};

// The frame directory owns callback identity. RS completion can be on another
// thread, after the main thread has already accepted a different VSync.
struct HarmonyRadarIndex {
    using Key=std::pair<std::string,I>; // scene, uniqueId within this Trace
    struct Report {const Function* marker=nullptr;I ms=0;};
    struct Interval {I start=0,end=0;};
    struct Animation {
        const Function* window=nullptr;
        Interval app_bounds;
        Report rs{},ui{};
        std::string bundle,page,type;
        const Function* response=nullptr;
    };
    std::map<Key,Animation> animations;
    std::vector<std::tuple<const Function*,std::string,I>> completed_ui;
    std::map<std::pair<I,std::string>,std::vector<const Function*>> ui_windows;
    std::map<std::pair<I,std::string>,Interval> app_bounds;
    std::map<std::pair<I,std::string>,Report> ui_reports;
    std::map<std::pair<I,I>,const Function*> render_cycles;
    std::map<const Function*,Report> stalls;

    void observe_animation(const Function& f,bool rs) {
        if(!f.closed||f.end()<f.start())return;
        const auto name=perfsage::hitrace_name(f.name());
        if(!rs) {
            if(f.asynchronous) {
                if(f.cookie=="0"||f.cookie.rfind("0|",0)==0)
                    ui_windows[{f.pid,std::string(name)}].push_back(&f);
                return;
            }
            constexpr std::string_view begin="Animation start and current sceneId=";
            constexpr std::string_view end="Animation end and current sceneId=";
            if(name.rfind(begin,0)==0) {
                const auto key=std::make_pair(f.tid,std::string(name.substr(begin.size())));
                app_bounds[key]={f.start(),0};
                ui_reports.erase(key);
                return;
            }
            if(name.rfind(end,0)==0) {
                const auto it=app_bounds.find({f.tid,std::string(name.substr(end.size()))});
                if(it!=app_bounds.end()) {
                    it->second.end=f.start();
                    completed_ui.emplace_back(&f,it->first.second,it->second.start);
                }
                return;
            }
            const bool summary=name.rfind("INTERACTION_APP_JANK:",0)==0;
            const bool response=name.rfind("EVENT_REPORT_RESPONSE_RS ",0)==0;
            if(!summary&&!response&&name.rfind("EVENT_REPORT_JANK_RS ",0)!=0)return;
            static const std::regex scene(R"(\bsceneId\s*=\s*([^,]+),)");
            std::match_results<std::string_view::const_iterator> m;
            if(!std::regex_search(name.begin(),name.end(),m,scene))return;
            const auto id=trim_space(m[1].str());
            const auto key=std::make_pair(f.tid,id);
            if(summary) {
                static const std::regex duration(R"(\bmaxFrameTime\s*=\s*(\d+)\s*\(ms\))");
                ui_reports.erase(key);
                if(const auto ms=capture(duration,name))ui_reports[key]={&f,*ms};
            } else {
                static const std::regex unique(R"(\buniqueId\s*=\s*(\d+)\b)");
                if(response) {
                    if(const auto uid=capture(unique,name))animations[{id,*uid}].response=&f;
                    return;
                }
                const auto report=ui_reports.find(key);
                if(report==ui_reports.end())return;
                if(const auto uid=capture(unique,name)) {
                    auto& animation=animations[{id,*uid}];
                    animation.ui=report->second;
                    const auto bounds=app_bounds.find(key);
                    if(bounds!=app_bounds.end()) {
                        animation.app_bounds=bounds->second;
                        app_bounds.erase(bounds);
                    }
                }
                ui_reports.erase(report);
            }
            return;
        }
        const bool summary=name.rfind("RSJankStats::ReportEventJankFrame maxFrameTime",0)==0;
        if(!summary&&!f.asynchronous&&name.rfind("RSJankStats::SetReportEventResponse ",0)!=0)return;
        static const std::regex descriptor(R"(^\s*([^,]+),\s*([^,]*),\s*(.*),\s*\d+,\s*(EXPLICIT_ANIMATOR|IMPLICIT_ANIMATOR|DISPLAY_ANIMATOR),\s*uid(\d+)\b)");
        auto description=name;
        if(!f.asynchronous) {
            const auto colon=name.find(": ");
            if(colon==name.npos)return;
            description.remove_prefix(colon+2);
        }
        std::match_results<std::string_view::const_iterator> match;
        I uid=0;
        if(!std::regex_search(description.begin(),description.end(),match,descriptor)||
           !parse_decimal(match[5].str(),uid))return;
        auto& animation=animations[{trim_space(match[1].str()),uid}];
        animation.type=match[4].str();
        animation.page=trim_space(match[3].str());
        animation.bundle=trim_space(match[2].str());
        if(f.asynchronous)animation.window=&f;
        if(summary) {
            static const std::regex time(R"(\bmaxFrameTime is\s+(\d+)\s*ms\b)");
            if(const auto ms=capture(time,name);ms&&(!animation.rs.marker||*ms>animation.rs.ms))animation.rs={&f,*ms};
        }
    }

    void observe_render(const Function& f,const std::vector<Function>& calls) {
        if(!f.closed||f.end()<f.start())return;
        const auto name=perfsage::hitrace_name(f.name());
        if(!f.asynchronous&&name.rfind("Render vsyncId:",0)==0) {
            static const std::regex vsync(R"(^Render vsyncId:\s*(\d+)\b)");
            if(const auto id=capture(vsync,name)) {
                const Function* cycle=&f;
                for(I p=f.parent;p>=0;p=calls[p].parent) {
                    if(perfsage::hitrace_name(calls[p].name())=="RenderFrame") {cycle=&calls[p];break;}
                }
                if(cycle->closed) {
                    auto [it,inserted]=render_cycles.emplace(std::make_pair(f.pid,*id),cycle);
                    if(!inserted&&it->second!=cycle)it->second=nullptr;
                }
            }
            return;
        }
        if(name.rfind("RSJankStats::SetRSJankStats missedVsync ",0)==0) {
            static const std::regex time(R"(\bframeTime\s+(\d+)\b)");
            const auto ms=capture(time,name);
            if(!ms)return;
            const Function* anchor=nullptr;
            for(I p=f.parent;p>=0;p=calls[p].parent) {
                const auto parent=perfsage::hitrace_name(calls[p].name());
                if(parent.rfind("Render vsyncId:",0)==0)anchor=&calls[p];
                if(parent=="RenderFrame"||parent.rfind("ReceiveVsync name:rs ",0)==0) {
                    anchor=&calls[p];break;
                }
            }
            if(anchor&&(!stalls[anchor].marker||*ms>stalls[anchor].ms))stalls[anchor]={&f,*ms};
            return;
        }
    }

    void finish(const Store& store,perfsage::unit::FrameDirectory::HarmonyAnimations& output) const {
        output.missing_ui_id=I(ui_reports.size());
        std::set<std::tuple<I,std::string,I>> linked;
        for(const auto& [id,animation]:animations) {
            for(bool rs:{false,true}) {
                const auto& report=rs?animation.rs:animation.ui;
                const auto* owner=rs?animation.window:(report.marker?report.marker:animation.response);
                Interval window;
                if(rs) {
                    if(owner&&(!report.marker||owner->pid==report.marker->pid))window={owner->start(),owner->end()};
                } else if(owner) {
                    window=animation.app_bounds;
                    const auto it=ui_windows.find({owner->pid,id.first});
                    bool found=false;
                    if(it!=ui_windows.end())for(const auto* span:it->second)
                        if(span->start()<=owner->start()&&owner->start()<span->end()) {
                            if(found) {window={};break;}
                            window={span->start(),span->end()};found=true;
                        }
                }
                if(!owner||window.end<=window.start) {
                    if(report.marker)++output.missing_interval;
                    continue;
                }
                if(!rs)linked.emplace(owner->tid,id.first,window.start);
                auto& span=output.intervals.emplace_back();
                span.scene=id.first;span.uid=id.second;span.bundle=animation.bundle;
                span.page=animation.page;span.type=animation.type;
                span.rs=rs;span.pid=owner->pid;span.tid=owner->tid;
                span.start=window.start;span.end=window.end;
                if(report.marker) {
                    span.report_tid=report.marker->tid;
                    span.report_call=report.marker-store.function_rows(span.report_tid).data();
                    span.reported_ms=report.ms;
                }
            }
        }
        // Closed application scenes can lack both a summary and an RS notification.
        for(const auto& [end,scene,begin]:completed_ui) {
            if(end->start()<=begin)continue;
            const auto* span=end;
            const auto it=ui_windows.find({end->pid,scene});
            if(it!=ui_windows.end())for(const auto* candidate:it->second)
                if(candidate->start()<=end->start()&&end->start()<candidate->end()) {span=candidate;break;}
            const auto start=span==end?begin:span->start();
            if(linked.count({end->tid,scene,start}))continue;
            auto& entry=output.intervals.emplace_back();
            entry.scene=scene;entry.pid=end->pid;entry.tid=end->tid;
            entry.start=start;entry.end=span==end?end->start():span->end();
        }
    }
};

// InputConsumer and content capture run in the client. The dispatcher
// mentions other apps, so only accept client-side component fields.
struct WindowPackage {
    // Keep changes on the client main thread in timestamp order. Render
    // threads may draw embedded content and only corroborate an exact name.
    std::vector<perfsage::unit::FrameDirectory::WindowClaim> changes;
    std::map<std::string,I,std::less<>> first_draw;
    bool last_input=false;
    void observe(std::string_view s,bool main,I stamp,bool private_main) {
        constexpr std::string_view message="receiveMessage(inputChannel=",
            capture="notifyContentCapture(START) for {",surface="DrawFrames setSurfaceName ";
        const bool rx=main&&s.substr(0,message.size())==message;
        const bool page=main&&s.substr(0,capture.size())==capture;
        if(rx){
            s.remove_prefix(message.size());
            const auto space=s.find(' ');
            if(space==s.npos||!space||s.find_first_not_of("0123456789abcdefABCDEF")!=space)return;
            s.remove_prefix(space+1);
            const auto comma=s.find(", seq=");
            if(comma==s.npos)return;
            s=s.substr(0,comma);
        }else if(page){
            if(s.back()!='}')return;
            s.remove_prefix(capture.size());s.remove_suffix(1);
        }else if(s.substr(0,surface.size())==surface)s.remove_prefix(surface.size());
        else return;
        const auto slash=s.find('/');
        if(slash==s.npos||slash+1==s.size())return;
        const auto package=s.substr(0,slash);
        if(package.find(':')!=package.npos||!perfsage::facts::process_label(package)||
           s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$",slash+1)!=s.npos)return;
        if(!rx&&!page){
            const auto it=first_draw.find(package);
            if(it==first_draw.end())first_draw.emplace(package,stamp);
            else it->second=std::min(it->second,stamp);
            return;
        }
        // Private process witnesses must be present in the operation itself.
        if(private_main||changes.empty()||changes.back().package!=package)
            changes.push_back({stamp,std::string(package),false});
        else if(last_input!=rx&&!changes.back().confirmed)
            changes.push_back({stamp,std::string(package),true});
        last_input=rx;
    }
};

std::vector<FrameRef> collect_frames(const SourceSet& sources,std::size_t source_index,
    const std::string& platform,std::vector<std::string>& applications,
    std::vector<FrameDirectoryRow>& output,std::map<std::size_t,perfsage::unit::AospFrameWindow>& windows,
    FrameScanStats& timing,
    const perfsage::unit::ControlView& control,
    const std::string& requested,Value* completeness,const std::string& kind,
    perfsage::unit::FrameDirectory::InputTimes& input_times,
    perfsage::unit::FrameDirectory::ProcessLaunches& launches,
    perfsage::unit::FrameDirectory::WindowOwners& window_owners,
    perfsage::unit::FrameDirectory::HarmonyAnimations& animations) {
    const bool fence=kind=="fence-gap"||kind=="fence-window";
    std::vector<FrameRef> found;
    const auto& source=sources.acquire(source_index);if(!source.store)return found;
    static const std::regex do_frame(perfsage::aosp::do_frame_pattern,std::regex::icase);
    static const std::regex aosp_frame_marker(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\b)",std::regex::icase);
    static const std::regex harmony_frame(R"(^\s*(?:H:)?OnVsyncEvent\b)",std::regex::icase);
    static const std::regex receive_now(R"(\bnow:([0-9]+))",std::regex::icase);
    static const std::regex receive_vsync_id(R"(\bvsyncId:([0-9]+))",std::regex::icase);
    static const std::regex on_vsync(R"(^\s*(?:H:)?(?:Choreographer[#.]onVsync|onVsync)\s+([0-9]+)\b)",std::regex::icase);
    std::map<std::tuple<I,I,I>,std::vector<I>> callbacks;
    struct CountedMarker {I count,start;};
    std::map<std::pair<I,I>,CountedMarker> counted_frames;
    const auto aosp_prefix=[](std::string_view name) {
        name=perfsage::hitrace_name(name);
        while(!name.empty()&&std::isspace(static_cast<unsigned char>(name.front())))name.remove_prefix(1);
        for(const std::string_view prefix:{"doframe","choreographer#doframe","choreographer.doframe"}) {
            if(name.size()<prefix.size())continue;
            bool same=true;
            for(std::size_t i=0;i<prefix.size();++i)
                if(std::tolower(static_cast<unsigned char>(name[i]))!=prefix[i]){same=false;break;}
            if(same)return true;
        }
        return false;
    };
    struct ReceiveIdentity {I vsync=-1;bool conflict=false;};
    std::map<std::pair<I,I>,ReceiveIdentity> receive_ids;
    std::set<I> receive_threads;
    const auto& store=*source.store;
    const auto receive_pattern=[&](const I* pid)->const std::regex& {
        return perfsage::unit::harmony_receive_frame(kind=="trace"&&pid&&
            perfsage::unit::render_service_name(store.thread_name(*pid)));
    };
    const auto captured=[&](const std::regex& pattern,std::string_view name) {
        ++timing.frame_regex_calls;return capture(pattern,name);
    };
    const auto matches=[&](const std::regex& pattern,std::string_view name) {
        ++timing.frame_regex_calls;return std::regex_search(name.begin(),name.end(),pattern);
    };
    const auto non_stack=[&](const Function& fn) {
        ++timing.marker_checks;return perfsage::non_stack_marker(fn.name(),fn.asynchronous);
    };
    using perfsage::unit::maybe_aosp_frame;
    using perfsage::unit::maybe_frame_marker;
    std::map<std::pair<I,I>,std::vector<perfsage::analysis::FrameFunctionRef>> render_frames;
    std::map<I,std::vector<std::uint8_t>> stack_by_thread;
    HarmonyRadarIndex oh;
    const bool guest=source.descriptor.at("frame_platform").text()=="guest";
    const auto& thread_names=store.thread_names();
    const bool private_names=std::any_of(thread_names.begin(),thread_names.end(),[&](const auto& item){
        if(!perfsage::facts::private_comm(item.second))return false;
        const auto* pid=store.process_id(item.first);
        return pid&&*pid==item.first;
    });
    // Kernel TGID and guest marker PID live in separate namespaces.
    // This index dies with the source scan, never following a PID to another recording.
    std::map<std::pair<I,I>,WindowPackage> clients;
    const bool android_windows=aosp_platform(platform);
    const bool collect_animation=(harmony_platform(platform)||guest)&&(kind.empty()||kind=="trace");
    for(const auto& thread:store.function_threads()) {
        const auto pid=store.process_id(thread.first);if(!pid)continue;
        const auto* comm=private_names&&thread.first==*pid?store.thread_name(thread.first):nullptr;
        const bool private_main=comm&&perfsage::facts::private_comm(*comm);
        const bool renderer=collect_animation&&perfsage::unit::render_service_name(store.thread_name(*pid));
        std::set<std::string_view> pending_focus;
        const auto& harmony_receive=receive_pattern(pid);
        auto& stack_flags=stack_by_thread[thread.first];stack_flags.reserve(thread.second.size());
        for(const auto& fn:thread.second) {
            if((++timing.functions&4095u)==0)check_cancelled(control);
            if(android_windows&&fn.pid>0&&!fn.asynchronous&&!fn.name().empty()){
                const std::string_view marker=fn.name();
                const bool main=thread.first==*pid;
                if((main&&((marker.front()=='r'&&marker.substr(0,15)=="receiveMessage(")||
                           (marker.front()=='n'&&marker.substr(0,20)=="notifyContentCapture")))||
                   (marker.front()=='D'&&marker.substr(0,25)=="DrawFrames setSurfaceName"))
                    clients[{*pid,fn.pid}].observe(marker,main,fn.start(),private_main);
                else if(marker.front()=='p'){
                    const auto focus=perfsage::window_markers::input_focus(marker);
                    if(focus.gained)window_owners.focus.push_back({fn.start(),0,std::string(focus.package)});
                }
            }
            if(renderer&&!guest&&!fn.asynchronous){
                // Only a focused RS node followed by a visible draw on the
                // same RS thread can identify a candidate. Validate its PID.
                namespace wm=perfsage::window_markers;
                auto marker=perfsage::hitrace_name(fn.name());
                if(marker.substr(0,wm::surface.size())==wm::surface){
                    marker.remove_prefix(wm::surface.size());
                    const auto end=marker.find(']');
                    if(end!=marker.npos){
                        const auto node=marker.substr(0,end);
                        if(marker.substr(end,13)=="] isFocus:[1]")pending_focus.insert(node);
                        else pending_focus.erase(node);
                    }
                }else if(!pending_focus.empty()&&marker.substr(0,wm::draw.size())==wm::draw){
                    marker.remove_prefix(wm::draw.size());
                    const auto end=marker.find("](");
                    const auto node=marker.substr(0,end);
                    wm::Surface rect;
                    if(end!=marker.npos&&pending_focus.count(node)&&rect.read(marker.substr(end+2))&&rect.visible()){
                        const auto tid=I(rect.id>>32);
                        const auto* app=store.thread_name(tid);
                        if(app&&!wm::instance(*app,node).empty())
                            window_owners.focus.push_back({fn.start(),tid,{}});
                        pending_focus.erase(node);
                    }
                }
            }
            if(private_names&&!fn.name().empty()){
                const std::string_view marker=fn.name();
                std::string_view name;
                std::int64_t subject=0;
                const bool oh_marker=marker.front()=='H';
                if(marker.front()=='s'||marker.front()=='l')name=perfsage::facts::launch_package(marker);
                else if(oh_marker&&!guest)name=perfsage::facts::icon_package(marker);
                else if(marker.front()=='B'&&fn.asynchronous)name=perfsage::facts::broadcast_process(marker,subject);
                if(!name.empty()&&(!subject||subject!=fn.pid))
                    launches.emplace(fn.start(),perfsage::unit::FrameDirectory::ProcessLaunch{
                        std::uint8_t(oh_marker?2:1),subject,std::string(name)});
            }
            if(collect_animation&&(!guest||renderer)&&(fn.asynchronous||fn.name().find("JANK")!=std::string::npos||
               fn.name().find("Animation ")!=std::string::npos||fn.name().find("EVENT_REPORT_RESPONSE_RS ")!=std::string::npos||
               (renderer&&fn.name().find("RSJankStats::")!=std::string::npos)))
                oh.observe_animation(fn,renderer);
            if(fn.closed&&fn.end()>fn.start()&&!fn.asynchronous) {
                const I identity=perfsage::analysis::render_frame_identity(fn.name());
                if(identity>=0)render_frames[{*pid,identity}].push_back({thread.first,&fn});
            }
            // Reuse the existing marker walk. No scheduler decoding or extra
            // Trace pass is needed for exact same-thread/process/frame-ID links.
            const bool stack=fn.closed&&fn.end()>fn.start()&&!fn.asynchronous&&!non_stack(fn);
            stack_flags.push_back(static_cast<std::uint8_t>(stack));
            if(stack) {
                if(fn.pid>0&&(fn.name().find("Vsync")!=std::string::npos||fn.name().find("vsync")!=std::string::npos))
                    if(const auto id=captured(on_vsync,fn.name()))callbacks[{thread.first,fn.pid,*id}].push_back(fn.start());
            }
            if(const auto count=aosp_jank_count(fn))if(const auto frame=containing_frame(thread.second,fn)) {
                auto [record,inserted]=counted_frames.emplace(std::make_pair(thread.first,I(frame->index)),CountedMarker{*count,fn.start()});
                if(!inserted&&*count>0) {
                    if(record->second.count>0)record->second.start=-1;
                    else record->second={*count,fn.start()};
                }
            }
            if(stack&&maybe_frame_marker(fn.name(),"receivevsync")&&captured(harmony_receive,fn.name()))
                receive_threads.insert(thread.first);
            // Keep the exact existing spelling/contains condition and admit
            // the same incomplete rows; only move the expensive captures.
            if(fn.name().find("ReceiveVsync")!=std::string::npos) {
                ++timing.receive_candidates;
                const auto now=captured(receive_now,fn.name());
                const auto vsync=captured(receive_vsync_id,fn.name());
                if(now&&vsync) {
                    auto& identity=receive_ids[{*pid,*now}];
                    if(identity.vsync<0)identity.vsync=*vsync;
                    else if(identity.vsync!=*vsync)identity.conflict=true;
                }
            }
        }
    }
    if(collect_animation)oh.finish(store,animations);
    std::uint64_t visited=0;
    for(const auto& thread:store.function_threads()) {
        if(splashscreen_thread(store,thread.first))continue;
        if(!source.descriptor.at("application_platform_detection").null()&&
           excluded_auto_frame_owner(store,thread.first,source.descriptor.at("auto_frame_groups").integer()!=0))continue;
        const auto pid=store.process_id(thread.first);
        const auto& harmony_receive=receive_pattern(pid);
        const bool aosp_candidate=application_frame_thread(store,thread.first)||(fence&&fence_application_thread(store,thread.first,false))||(!requested.empty()&&pid&&*pid==thread.first&&
            requested_application_thread(store,thread.first,requested));
        const auto* thread_name=store.thread_name(thread.first);
        const bool application_main=pid&&*pid==thread.first&&*pid>0&&
            !perfsage::unit::render_service_name(thread_name)&&!excluded_auto_frame_owner(store,thread.first,false);
        auto app=thread_name?*thread_name:std::string();
        if(app=="main") {
            app=pid?process_package(store.metadata,*pid):std::string();
        }
        I app_code=-1;
        if(!app.empty()) {
            auto found=std::find(applications.begin(),applications.end(),app);
            app_code=static_cast<I>(found-applications.begin());
            if(found==applications.end())applications.push_back(app);
        }
        const bool has_receive=receive_threads.count(thread.first)!=0;
        const auto cached_stack=stack_by_thread.find(thread.first);
        I previous_frame_end=-1;
        I previous_process=-1;
        I marker_pid=0;
        for(std::size_t index=0;index<thread.second.size();++index) {
            if((++visited&4095u)==0)check_cancelled(control);
            const auto& fn=thread.second[index];
            // Threads without a process were not visited by the first pass.
            const bool stack=cached_stack!=stack_by_thread.end()?cached_stack->second[index]!=0:
                fn.closed&&fn.end()>fn.start()&&!fn.asynchronous&&!non_stack(fn);
            if(!stack) {
                // Only the otherwise skipped rows need an additional marker
                // check. Valid rows reuse the established captures below.
                const bool aosp_marker=completeness&&aosp_candidate&&aosp_platform(platform)&&
                    perfsage::unit::maybe_raw_aosp_frame(fn.name())&&matches(aosp_frame_marker,fn.name());
                if(aosp_marker&&!fn.closed){previous_frame_end=-1;previous_process=-1;}
                const bool oh_marker=completeness&&pid&&harmony_platform(platform)&&
                    ((maybe_frame_marker(fn.name(),"receivevsync")&&captured(harmony_receive,fn.name()))||
                     (maybe_frame_marker(fn.name(),"onvsyncevent")&&matches(harmony_frame,perfsage::hitrace_name(fn.name()))));
                if(aosp_marker||oh_marker)(*completeness)["incomplete_threads"][std::to_string(thread.first)]=true;
                continue;
            }
            if(application_main&&!fn.name().empty()) {
                if(fn.name().front()=='d'&&perfsage::aosp::input_delivery(fn.name()))
                    input_times[{1,thread.first}].push_back(fn.start());
                else if((fn.name().front()=='H'||fn.name().front()=='D')&&
                        fn.name().find("DispatchTouchEvent")!=std::string::npos&&
                        perfsage::oh_frame_events::parse(fn.name()).touch!=perfsage::oh_frame_events::Touch::none)
                    input_times[{2,thread.first}].push_back(fn.start());
            }
            I identity=-1;std::string kind;
            if(aosp_candidate&&aosp_platform(platform)&&maybe_aosp_frame(fn.name())) {
                const auto id=captured(do_frame,fn.name());if(id){identity=*id;kind="aosp";}
            }
            // Harmony app callbacks need a proven thread-to-process identity.
            // System-service callbacks with the same marker spelling must not
            // leak into the application frame directory.
            if(kind.empty()&&pid&&harmony_platform(platform)) {
                const auto receive=maybe_frame_marker(fn.name(),"receivevsync")?captured(harmony_receive,fn.name()):std::optional<I>{};
                if(receive) {kind="harmony";identity=*receive;}
                else if(!has_receive&&maybe_frame_marker(fn.name(),"onvsyncevent")&&matches(harmony_frame,perfsage::hitrace_name(fn.name()))) {
                    kind="harmony";
                    const auto now=captured(receive_now,fn.name());
                    if(now) {
                        const auto match=receive_ids.find({*pid,*now});
                        if(match!=receive_ids.end()&&!match->second.conflict)identity=match->second.vsync;
                    }
                }
            }
            if(kind.empty()) {
                if(completeness&&aosp_candidate&&aosp_platform(platform)&&aosp_prefix(fn.name())&&
                        matches(aosp_frame_marker,fn.name()))
                    (*completeness)["incomplete_threads"][std::to_string(thread.first)]=true;
                continue;
            }
            if(completeness&&identity<0)(*completeness)["incomplete_threads"][std::to_string(thread.first)]=true;
            const auto row_index=output.size();
            bool linked_render=false;
            if(kind=="aosp") {
                if(!marker_pid)marker_pid=fn.pid;
                else if(marker_pid!=fn.pid)marker_pid=-1;
                using Basis=perfsage::unit::AospFrameWindowBasis;
                std::optional<I> callback_start;
                const auto callback=callbacks.find({thread.first,fn.pid,identity});
                if(callback!=callbacks.end()) {
                    const auto first=std::upper_bound(callback->second.begin(),callback->second.end(),previous_frame_end);
                    const auto last=std::upper_bound(first,callback->second.end(),fn.start());
                    if(last-first==1)callback_start=*first;
                }
                const auto count=counted_frames.find({thread.first,I(index)});
                const bool positive=count!=counted_frames.end()&&count->second.count>0;
                if(positive) {
                    windows.emplace(row_index,perfsage::unit::AospFrameWindow{-1,count->second.count,Basis::jank_marker_render_end});
                }
                else if(callback_start)windows.emplace(row_index,perfsage::unit::AospFrameWindow{*callback_start,-1,Basis::on_vsync});
                else if(fn.pid>0&&previous_process==fn.pid&&previous_frame_end>=0&&previous_frame_end<=fn.start())
                    windows.emplace(row_index,perfsage::unit::AospFrameWindow{previous_frame_end,-1,Basis::previous_do_frame_end});
                else if(count!=counted_frames.end())windows.emplace(row_index,perfsage::unit::AospFrameWindow{});
                const auto window=windows.find(row_index);
                if(window!=windows.end()) {
                    if(count!=counted_frames.end())window->second.jank_frames=count->second.count;
                    window->second.common_end_ns=fn.end();
                    const auto renders=render_frames.find({fn.pid,identity});
                    if(renders!=render_frames.end()) {
                        auto render=perfsage::analysis::find_render_thread(store,thread.first,identity,fn.start(),fn.end(),renders->second);
                        // An exact unique same-process/frame ID may start after
                        // doFrame returns. Do not use proximity or another frame.
                        std::size_t render_count=0;I render_end=fn.end();
                        for(const auto& row:renders->second)if(row.thread_id!=thread.first) {
                            ++render_count;render_end=std::max(render_end,row.function->end());
                        }
                        if(render.status!="linked"&&render_count==1) {
                            const I end=render_end;
                            render=perfsage::analysis::find_render_thread(store,thread.first,identity,fn.start(),end,renders->second);
                        }
                        linked_render=render.status=="linked";
                        if(linked_render)window->second.common_end_ns=std::max(fn.end(),render.task_end_ns);
                    }
                    if(!positive)window->second.end_ns=window->second.common_end_ns;
                    else if(count->second.start>=0&&pid) {
                        // Android guest marker payload PIDs can differ from the physical ftrace TGID.
                        const auto physical=render_frames.find({*pid,identity});
                        const auto draws=physical==render_frames.end()?perfsage::analysis::RenderThreadAssociation{}:
                            perfsage::analysis::marker_draws(store,thread.first,fn.start(),physical->second);
                        const I start=count->second.start-jank_severity_ns(count->second.count,marker_period_ms);
                        const bool rendered=draws.status=="linked";
                        const I end=rendered?draws.task_end_ns:fn.end();
                        if(draws.status!="render_thread_ambiguous"&&start>=0&&end>start) {
                            linked_render=rendered;
                            if(!rendered)window->second.basis=Basis::jank_marker_do_frame_end;
                            window->second.start_ns=start;
                            window->second.end_ns=end;
                        }
                    }
                }
            }
            if(kind=="aosp"){previous_frame_end=fn.end();previous_process=fn.pid;}
            output.push_back({source_index,thread.first,identity,std::int64_t(index),fn.start(),fn.end(),app_code,-1,
                std::uint8_t(kind=="aosp"?1:2),application_main,linked_render});
            found.push_back({row_index,thread.first,identity,fn.start(),fn.end(),std::int64_t(index),pid?*pid:-1,fn.name(),kind});
        }
        if(!application_main||marker_pid<=0||
           (app.size()!=perfsage::facts::package_comm_length&&
            (app.find(':')!=app.npos||perfsage::facts::package_label(app))))continue;
        const auto client=clients.find({thread.first,marker_pid});
        if(client==clients.end())continue;
        auto& w=client->second;
        if(perfsage::facts::private_comm(app)){
            // A client package can corroborate the host. It cannot replace
            // the child process or override conflicting launch evidence.
            for(auto& e:w.changes)
                launches.emplace(e.stamp,perfsage::unit::FrameDirectory::ProcessLaunch{
                    1,thread.first,std::move(e.package)});
            continue;
        }
        if(w.changes.empty())continue;
        auto& history=window_owners.clients[thread.first];
        const bool anonymous=app.empty()||app=="main"||app=="<...>";
        for(std::size_t i=0;i<w.changes.size();++i){
            const auto& e=w.changes[i];
            const bool confirmed=anonymous?e.confirmed:perfsage::facts::matches_package_comm_suffix(app,e.package);
            if(!history.empty()&&history.back().package==e.package&&history.back().confirmed)continue;
            history.push_back({e.stamp,e.package,confirmed});
            if(!anonymous||confirmed)continue;
            const auto it=w.first_draw.find(e.package);
            if(it==w.first_draw.end())continue;
            if(it->second<=e.stamp)history.back().confirmed=true;
            else if(i+1==w.changes.size()||it->second<w.changes[i+1].stamp)
                history.push_back({it->second,e.package,true});
        }
    }
    std::stable_sort(window_owners.focus.begin(),window_owners.focus.end(),
        [](const auto& a,const auto& b){return a.stamp<b.stamp;});
    std::stable_sort(found.begin(),found.end(),[](const auto& a,const auto& b){
        return std::tie(a.start,a.tid,a.end,a.source_call)<std::tie(b.start,b.tid,b.end,b.source_call);
    });
    return found;
}

std::optional<std::size_t> source_by_identity(const SourceSet& sources,const Value& row) {
    if(!object(row))return {};
    I index=0;
    if(get_int_any(row,{"source_index","source"},index)) {
        if(index<0||std::uint64_t(index)>=sources.entries.size())return {};
        return std::size_t(index);
    }
    auto identity=text(row.at("source_id"));
    if(identity.empty())identity=text(row.at("source_identity"));
    if(identity.empty())identity=text(row.at("trace_id"));
    if(identity.empty())return {};
    const bool trace_alias=!text(row.at("trace_id")).empty()&&text(row.at("source_id")).empty();
    const auto side=text(row.at("side"));
    std::optional<std::size_t> selected;
    for(std::size_t i=0;i<sources.entries.size();++i) {
        // Identity metadata survives eviction; resolving it must not reload
        // every event store for each metric in a multi-source case.
        const auto& descriptor=sources.entries.at(i).descriptor;
        if(!side.empty()&&text(descriptor.at("side"))!=side)continue;
        bool match=false;
        for(const auto* key:{"source_id","source_identity","id"}) {
            const auto value=text(descriptor.at(key));if(!value.empty()&&value==identity){match=true;break;}
        }
        if(!match&&trace_alias)for(const auto* key:{"path","original_path","capture_name"}) {
            const auto value=text(descriptor.at(key));if(value.empty())continue;
            const auto path=std::filesystem::u8path(value);
            if(value==identity||path.filename().u8string()==identity||path.stem().u8string()==identity){match=true;break;}
        }
        if(match){if(selected)return {};selected=i;}
    }
    return selected;
}

std::optional<std::size_t> exact_frame(const std::vector<FrameRef>& frames,I tid,I identity,
    I start,I end) {
    std::vector<std::size_t> matches;
    for(std::size_t i=0;i<frames.size();++i) {
        const auto& frame=frames[i];if(tid>0&&frame.tid!=tid)continue;
        if(identity>=0) {if(frame.identity==identity)matches.push_back(i);continue;}
        if(frame.start==start&&frame.end==end)matches.push_back(i);
    }
    if(matches.size()<=1)return matches.empty()?std::optional<std::size_t>{}:matches.front();
    if(identity<0)return {};
    // Frame IDs can repeat after a process/thread lifetime boundary. Use the
    // supplied interval only to disambiguate an exact identity, never to pick
    // a time-nearest frame when the ID itself is absent.
    std::optional<std::size_t> selected;
    for(const auto index:matches)if(frames[index].start<end&&frames[index].end>start) {
        if(selected)return {};selected=index;
    }
    return selected;
}

void add_scope(perfsage::unit::ScopePlan& plan,std::size_t source_index,I tid,I start,I end,
    const Value& observation,const std::string& purpose,const std::vector<FrameRef>& frames,
    const std::set<I>& owned_tids={}) {
    ScopeDescriptor scope;scope.ordinal=plan.scopes.size();scope.source_index=source_index;
    scope.tid=tid;scope.start_ns=start;scope.end_ns=end;scope.observation=observation;scope.purpose=purpose;
    I expected=-1;get_int_any(observation,{"frame_identity","frame_number","do_frame_vsync_id","vsync_id"},expected);
    for(const auto& frame:frames) {
        if(frame.tid!=tid&&!owned_tids.count(frame.tid))continue;
        if(frame.start>=end||frame.end<=start)continue;
        scope.frame_links.push_back({frame.tid,frame.identity,frame.start,frame.end,
            expected>=0&&expected==frame.identity?"exact_frame_identity":
                owned_tids.count(frame.tid)?"explicit_owned_thread_overlap_candidate":"observed_window_overlap_candidate"});
    }
    plan.scopes.push_back(std::move(scope));
}

Value range_record(I start,I end,const std::string& status,const std::string& source) {
    return Object{{"start_ns",start},{"end_ns",end},{"status",status},{"source",source}};
}

long double refresh_rate(const Value& row,const Value& policy) {
    const Value& rate_value=!row.at("refresh_hz").null()?row.at("refresh_hz"):
        !policy.at("fence_refresh_hz").null()?policy.at("fence_refresh_hz"):policy.at("refresh_hz");
    long double rate=60;
    if(const auto* n=integer(rate_value))rate=*n;
    else if(const auto* n=real(rate_value))rate=*n;
    else if(!rate_value.null())throw std::runtime_error("refresh_hz must be numeric");
    if(!std::isfinite(static_cast<double>(rate))||rate<=0||rate>1000)throw std::runtime_error("refresh_hz is outside supported range");
    return rate;
}
I refresh_period_ns(const Value& row,const Value& policy) {
    return static_cast<I>(1000000.0L/refresh_rate(row,policy))*1000;
}
I threshold_from_rate(const Value& row,const Value& policy,bool harmony) {
    return refresh_period_ns(row,policy)*(harmony?1:2);
}

Value metric_record(const SourceEntry& source,const FrameRef& frame,const std::string& detector,
    I start,I end,I threshold,double threshold_ms=33.3,double refresh_hz=60.0) {
    static_cast<void>(threshold);
    auto id=text(source.descriptor.at("source_id"));if(id.empty())id="source-"+std::to_string(frame.row);
    const bool harmony=frame.platform=="harmony";
    const auto period=std::floor(1000000.0/refresh_hz)*1000.0;
    Value record_id;
    if(detector=="frame_duration") {
        I app_timestamp=-1;
        if(harmony) {
            app_timestamp=capture(perfsage::unit::harmony_frame_timestamp(),frame.name).value_or(-1);
        }
        record_id=perfsage::unit::stable_identity(harmony?"harmony-frame-duration":"frame-duration",
            Array{Value(id),harmony?Value(frame.tid):Value(std::to_string(frame.tid)),Value(frame.start),Value(frame.end),
                harmony?(app_timestamp>=0?Value(app_timestamp):Value()):
                    (frame.identity>=0?Value(frame.identity):Value()),Value(threshold_ms),Value(refresh_hz)});
    } else {
        record_id=perfsage::unit::stable_identity(detector,
            Array{Value(id),Value(frame.tid),Value(start),Value(end),Value(frame.identity),
                Value(threshold_ms),Value(refresh_hz)});
    }
    const auto record=record_id.text();
    const Value platform_value=detector=="frame_interval"?
        (harmony?Value("openharmony"):Value()):Value(harmony?"openharmony":(frame.platform.empty()?"aosp":frame.platform));
    Object scope{{"detector",detector},{"platform",platform_value}};
    if(source.descriptor.at("auto_frame_groups").integer())scope["report_platform"]=harmony?"harmony":"guest";
    const auto& platform_detection=source.descriptor.at("application_platform_detection");
    if(!platform_detection.null())scope["application_environment"]=harmony?Value("harmony"):
        platform_detection.at("android_application_environment");
    if(detector=="frame_duration") {
        scope["threshold_ms"]=threshold_ms;scope["refresh_hz"]=refresh_hz;
        scope["missed_refresh_opportunities"]=std::max<I>(1,static_cast<I>(std::ceil((end-start)/period))-1);
        scope["equivalent_refresh_periods"]=static_cast<double>((end-start)/period);
    }
    Object location{{"trace_id",id},{"unit","ns"},{"clock_domain","trace-local"},
        {"thread_id",frame.tid},{"start",start},{"end",end},
        {"phase",detector=="frame_duration"&&!harmony?"do_frame":
            detector=="frame_interval"?"submitted_frame_interval":"application_frame_production"}};
    return Object{{"source_id",id},{"snapshot_id","trace-derived"},
        {"side",text(source.descriptor.at("side")).empty()?"target":text(source.descriptor.at("side"))},
        {"record_id",record},{"metric_id",perfsage::unit::stable_identity("metric",
            Array{Value(id),Value("trace-derived"),Value(record),Value()})},{"metric_kind","jank"},
        {"metric_definition_id",detector},{"definition_revision","1"},
        {"count",1},{"count_unit","affected_frames"},{"is_anomalous",true},
        {"locations",Array{Value(std::move(location))}},{"scope",Value(std::move(scope))},
        {"calculation",detector=="frame_interval"?"one_detected_frame; interval_is_severity":
            detector=="jank_event_sync"?"one_detected_frame; declared_jank_frames_is_severity":
            "one_detected_frame; duration_is_severity"},
        {"quality_status","observed"}};
}

void set_metric_identity(Value& metric,const std::string& record_id,const std::string& revision="1") {
    auto& row=std::get<Object>(metric.data);
    const auto source_id=text(metric.at("source_id"));
    row["record_id"]=record_id;
    row["metric_id"]=perfsage::unit::stable_identity("metric",
        Array{Value(source_id),Value("trace-derived"),Value(record_id),Value()});
    row["definition_revision"]=revision;
}

Value interval_metric(const SourceEntry& source,const std::string& detector,const std::string& record_id,
    I tid,I start,I end,Value scope,const std::string& phase,const std::string& count_unit="affected_frames",
    const std::string& definition_revision="1") {
    const auto source_id=text(source.descriptor.at("source_id"));
    Object location{{"trace_id",source_id},{"unit","ns"},{"clock_domain","trace-local"},
        {"start",start},{"end",end},{"phase",phase}};
    if(tid>0)location.emplace("thread_id",tid);
    return Object{{"source_id",source_id},{"snapshot_id","trace-derived"},
        {"side",text(source.descriptor.at("side")).empty()?"target":text(source.descriptor.at("side"))},
        {"record_id",record_id},{"metric_id",perfsage::unit::stable_identity("metric",
            Array{Value(source_id),Value("trace-derived"),Value(record_id),Value()})},{"metric_kind","jank"},
        {"metric_definition_id",detector},{"definition_revision",definition_revision},
        {"count",1},{"count_unit",count_unit},{"is_anomalous",true},
        {"locations",Array{Value(std::move(location))}},{"scope",std::move(scope)},
        {"calculation","one observed detector interval; association remains explicit"},
        {"quality_status","observed"}};
}

std::optional<std::string> field_value(const std::string& input,const std::string& key) {
    const std::regex pattern("(?:^|[\\s,])"+key+R"(\s*=\s*([^,\s]+))",std::regex::icase);
    std::optional<std::string> result;
    for(std::sregex_iterator it(input.begin(),input.end(),pattern),end;it!=end;++it)
        result=(*it)[1].str();
    return result;
}
std::optional<std::string> harmony_field_value(const std::string& input,const std::string& key) {
    // Match jank_detection.py's HM_JANK_FIELD: Harmony values extend to the
    // next comma (not the next whitespace), and duplicate fields are
    // last-value-wins through dict(FIELD.findall(...)).
    const std::regex pattern("(?:^|[\\s,])"+key+R"(\s*=\s*([^,]+))");
    std::optional<std::string> result;
    for(std::sregex_iterator it(input.begin(),input.end(),pattern),end;it!=end;++it)
        result=trim_space((*it)[1].str());
    return result;
}
bool parse_finite_number(const std::string& input,long double& output) {
    try {
        std::size_t used=0;const auto value=std::stold(input,&used);
        if(used!=input.size()||!std::isfinite(static_cast<double>(value)))return false;
        output=value;return true;
    }catch(const std::exception&){return false;}
}
bool excluded_jank_thread(const Store& store,I tid) {
    if(splashscreen_thread(store,tid))return true;
    const auto* name=store.thread_name(tid);if(!name)return false;
    auto normalized=*name;std::transform(normalized.begin(),normalized.end(),normalized.begin(),
        [](unsigned char c){return char(std::tolower(c));});
    return normalized=="android.anim";
}
std::optional<ContainingFrame> containing_frame(const std::vector<Function>& rows,const Function& marker) {
    std::optional<std::size_t> ancestor;
    auto parent=marker.parent;std::set<I> visited;
    static const std::regex do_frame(perfsage::aosp::do_frame_pattern,std::regex::icase);
    while(parent>=0&&std::uint64_t(parent)<rows.size()&&visited.insert(parent).second) {
        const auto index=std::size_t(parent);const auto& candidate=rows[index];
        if(candidate.closed&&!candidate.asynchronous&&!perfsage::non_stack_marker(candidate.name(),candidate.asynchronous)&&
           candidate.start()<=marker.start()&&marker.start()<candidate.end()&&
           std::regex_search(candidate.name(),do_frame))return ContainingFrame{index,"do_frame_ancestor"};
        parent=candidate.parent;
    }
    for(std::size_t i=0;i<rows.size();++i) {
        const auto& candidate=rows[i];
        if(!candidate.closed||candidate.asynchronous||perfsage::non_stack_marker(candidate.name(),candidate.asynchronous)||
           candidate.end()<=candidate.start()||candidate.start()>marker.start()||marker.start()>=candidate.end()||
           !std::regex_search(candidate.name(),do_frame))continue;
        if(ancestor)return {};
        ancestor=i;
    }
    return ancestor?std::optional<ContainingFrame>(ContainingFrame{*ancestor,"unique_same_thread_containing_do_frame"}):
        std::optional<ContainingFrame>{};
}

void add_external_metric(perfsage::unit::ScopePlan& plan,perfsage::unit::FrameDirectory& directory,const SourceSet& sources,
    const Value& metric,std::size_t metric_index,const std::vector<std::vector<FrameRef>>& frame_refs,
    const perfsage::unit::ControlView& control,
    std::optional<perfsage::unit::RadarOperationFrame> radar_frame=std::nullopt) {
    check_cancelled(control);
    if(!object(metric)) {
        plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},
            {"status","invalid_metric_not_an_object"}});return;
    }
    Value resolved_metric=metric;
    if(array(resolved_metric.at("locations"))) {
        for(auto& location:resolved_metric["locations"].items()) {
            if(!object(location))continue;
            const auto unit=text(location.at("unit"));
            normalize_coordinate(location,"start",unit);
            normalize_coordinate(location,"end",unit);
        }
    }
    const auto metric_source=source_by_identity(sources,metric);
    // Local metric import uses source_id="external" for the metric provider;
    // its locations carry the actual Trace identities. It is not a Trace ID.
    const bool explicit_source=bool(metric_source)||
        (!metric.at("source_id").null()&&text(metric.at("source_id"))!="external")||!metric.at("source_identity").null()||
        !metric.at("trace_id").null()||!metric.at("source_index").null();
    const auto* locations=array(resolved_metric.at("locations"));
    Array singleton;
    if(!locations) {
        I start=0,end=0;
        if(get_time(metric,"start_ns","start_us","start_ms",start)&&get_time(metric,"end_ns","end_us","end_ms",end)) {
            singleton.push_back(metric);locations=&singleton;
        }
    }
    const auto detector=text(metric.at("metric_kind"));
    const auto splashscreen_location=[&](const Value& location) {
        I tid=0;
        if(!get_int_any(location,{"thread_id","tid"},tid))get_int_any(metric,{"thread_id","tid"},tid);
        if(tid<=0||!object(location))return false;
        auto identity=location;
        if(identity.at("side").null())identity["side"]=metric.at("side");
        const auto located=source_by_identity(sources,identity);
        const auto source=explicit_source?metric_source:located;
        if(!source||(metric_source&&located&&*metric_source!=*located))return false;
        const auto lease=sources.acquire(*source);
        return lease.store&&splashscreen_thread(*lease.store,tid);
    };
    if(detector=="jank"&&locations&&!locations->empty()&&
       std::all_of(locations->begin(),locations->end(),splashscreen_location))return;
    // Preserve the observed count for unresolved inputs and aggregate metrics.
    plan.metrics.push(resolved_metric);
    if(!locations||locations->empty()) {
        plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},{"status","no_locations"}});return;
    }
    const auto purpose=detector.empty()?"metric":detector;
    for(std::size_t location_index=0;location_index<locations->size();++location_index) {
        auto location=(*locations)[location_index];I start=0,end=0,tid=0;
        if(!object(location)) {
            plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},
                {"location_index",std::int64_t(location_index)},{"status","invalid_metric_location"}});continue;
        }
        Value location_identity=location;
        if(location_identity.at("side").null())location_identity["side"]=metric.at("side");
        const auto located_source=source_by_identity(sources,location_identity);
        const auto source=explicit_source?metric_source:located_source;
        if(!source||!sources.acquire(*source).store||
                (metric_source&&located_source&&*metric_source!=*located_source)) {
            plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},
                {"location_index",std::int64_t(location_index)},
                {"status",source?"source_unavailable_or_conflicting":"source_identity_missing_or_ambiguous"}});continue;
        }
        if(location.at("start").null()||location.at("end").null()) {
            const auto& scope=metric.at("scope");
            std::string requested_kind=text(location.at("frame_id_kind"));
            if(requested_kind.empty())requested_kind=text(scope.at("frame_id_kind"));
            std::string requested;
            const auto scalar=[](const Value& value){return integer(value)?std::to_string(*integer(value)):text(value);};
            const auto choose=[&](const char* kind,std::initializer_list<const char*> fields) {
                if(!requested.empty()||(!requested_kind.empty()&&requested_kind!=kind))return;
                for(const auto* field:fields){const auto& raw=location.at(field).null()?scope.at(field):location.at(field);
                    if(!raw.null()&&!scalar(raw).empty()){requested=scalar(raw);requested_kind=kind;break;}}
            };
            choose("vsync_id",{"vsync_id","do_frame_vsync_id","frame_vsync_id"});
            choose("frame_number",{"frame_number"});
            choose("external_frame_id",{"frame_id","external_frame_id"});
            I hint_ns=0,hint_tid=0;
            const auto& hint=location.at("provider_frame_start_time_us").null()?
                scope.at("provider_frame_start_time_us"):location.at("provider_frame_start_time_us");
            const bool has_hint=numeric_ns(hint,hint_ns,"us");
            const auto& declared_tid=location.at("provider_thread_id").null()?
                scope.at("provider_thread_id"):location.at("provider_thread_id");
            if(const auto* value=integer(declared_tid))hint_tid=*value;
            struct ExternalFrame {I tid,start,end;std::string phase;};
            std::vector<ExternalFrame> matches,all;
            std::set<std::tuple<I,I,I>> seen;
            static const std::regex do_frame(R"(^Choreographer#doFrame\s+(\d+)\s*$)");
            static const std::regex timeline(R"(^frameTimelineInfo\(frameNumber=(\d+),\s*vsyncId=(\d+))",std::regex::icase);
            for(const auto& thread:sources.acquire(*source).store->function_threads())for(const auto& call:thread.second) {
                std::smatch frame_match,timeline_match;
                const bool application=std::regex_match(call.name(),frame_match,do_frame);
                const bool frame_timeline=std::regex_search(call.name(),timeline_match,timeline);
                if(!application&&!frame_timeline)continue;
                const ExternalFrame candidate{thread.first,call.start(),call.end(),application?"do_frame":"frame_timeline"};
                if(seen.insert({candidate.tid,candidate.start,candidate.end}).second)all.push_back(candidate);
                const bool exact=application?(requested_kind=="vsync_id"||requested_kind=="external_frame_id")&&frame_match[1].str()==requested:
                    (requested_kind=="vsync_id"?timeline_match[2].str():timeline_match[1].str())==requested;
                if(exact)matches.push_back(candidate);
            }
            bool fallback=false;
            if(matches.empty()&&has_hint) {
                if(hint_tid>0&&std::any_of(all.begin(),all.end(),[&](const auto& row){return row.tid==hint_tid;}))
                    all.erase(std::remove_if(all.begin(),all.end(),[&](const auto& row){return row.tid!=hint_tid;}),all.end());
                std::sort(all.begin(),all.end(),[&](const auto& a,const auto& b){return
                    std::make_tuple(std::llabs(a.start-hint_ns),a.start,a.tid)<
                    std::make_tuple(std::llabs(b.start-hint_ns),b.start,b.tid);});
                if(!all.empty()&&std::llabs(all.front().start-hint_ns)<=1000000000LL){matches.push_back(all.front());fallback=true;}
            } else std::stable_sort(matches.begin(),matches.end(),[&](const auto& a,const auto& b){return
                std::make_tuple(has_hint?std::llabs(a.start-hint_ns):0LL,has_hint&&hint_tid>0&&a.tid!=hint_tid,a.start,a.tid)<
                std::make_tuple(has_hint?std::llabs(b.start-hint_ns):0LL,has_hint&&hint_tid>0&&b.tid!=hint_tid,b.start,b.tid);});
            if(!matches.empty()) {
                const auto& selected=matches.front();location["start"]=selected.start;location["end"]=selected.end;
                location["unit"]="ns";location["thread_id"]=selected.tid;location["phase"]=selected.phase;
                location["resolved_by"]=fallback?"provider_time_nearest_within_1s":"perfsage_trace_frame_index";
                if(!resolved_metric.at("locations").null())
                    std::get<Array>(resolved_metric["locations"].data)[location_index]=location;
                plan.metrics.items().back()=resolved_metric;
            }
            plan.external_frame_resolution.push(Object{{"metric_id",metric.at("metric_id")},
                {"trace_id",location.at("trace_id")},{"frame_id_kind",requested_kind},{"frame_id",requested},
                {"status",matches.empty()?"unresolved":"resolved"},{"match_count",std::int64_t(matches.size())}});
        }
        if(!get_location_time(location,"start",start)||!get_location_time(location,"end",end)||end<=start) {
            plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},
                {"location_index",std::int64_t(location_index)},{"status","invalid_or_nonpositive_interval"}});continue;
        }
        if(!get_int_any(location,{"thread_id","tid"},tid))get_int_any(metric,{"thread_id","tid"},tid);
        if(detector=="jank"&&tid>0&&splashscreen_thread(*sources.acquire(*source).store,tid))continue;
        Value frame_identity=metric.at("scope").at("do_frame_vsync_id");
        if(frame_identity.null())frame_identity=metric.at("scope").at("frame_identity");
        I identity=-1;if(const auto* n=integer(frame_identity))identity=*n;
        const auto& candidates=frame_refs[*source];std::optional<std::size_t> matched;
        Object observation{{"metric",resolved_metric},{"location",location},
            {"metric_index",std::int64_t(metric_index)},{"location_index",std::int64_t(location_index)}};
        if(tid<=0) {
            std::set<I> tids;
            for(const auto& frame:candidates)if(frame.start<end&&frame.end>start)tids.insert(frame.tid);
            if(tids.empty()) {
                plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},
                    {"location_index",std::int64_t(location_index)},{"status","thread_identity_missing_no_frame_candidate"}});
                continue;
            }
            for(const auto candidate_tid:tids)add_scope(plan,*source,candidate_tid,start,end,
                Value(observation),purpose,candidates);
            plan.metric_associations.push(Object{{"metric_index",std::int64_t(metric_index)},
                {"location_index",std::int64_t(location_index)},
                {"thread_count",std::int64_t(tids.size())},{"scope_ordinal",std::int64_t(plan.scopes.size()-tids.size())},
                {"status","range_split_by_observed_application_threads"}});
            continue;
        }
        const auto& metadata=metric.at("scope");
        const bool harmony_delay=!metadata.at("harmony_radar_hits").null()||
            text(metadata.at("analysis_window_basis"))=="skipped_time_or_actual_start_to_receive_end";
        const bool marker_window=perfsage::unit::jank_marker_window(text(metadata.at("analysis_window_basis")));
        I frame_start=start,frame_end=end;
        if(radar_frame||marker_window) {
            frame_start=metadata.at("do_frame_start_ns").integer();
            frame_end=metadata.at("do_frame_end_ns").integer();
            if(!radar_frame)matched=exact_frame(candidates,tid,-1,frame_start,frame_end);
        } else if(harmony_delay) {
            frame_start=metadata.at("receive_vsync_start_ns").integer();
            frame_end=metadata.at("receive_vsync_end_ns").integer();
            // Match the recorded callback, never another frame in the wider evidence window.
            matched=exact_frame(candidates,tid,-1,frame_start,frame_end);
        } else {
            if(identity>=0)matched=exact_frame(candidates,tid,identity,start,end);
            if(!matched)matched=exact_frame(candidates,tid,-1,start,end);
        }
        const auto begin=plan.scopes.size();
        add_scope(plan,*source,tid,start,end,Value(std::move(observation)),purpose,candidates);
        plan.scopes.back().radar_operation_frame=radar_frame;
        if(harmony_delay||marker_window) {
            const auto* vsync=integer(metadata.at(harmony_delay?"vsync_id":"do_frame_vsync_id"));
            plan.scopes.back().frame_links={{tid,vsync?*vsync:-1,frame_start,frame_end,"main"}};
        }
        const auto row=radar_frame?radar_frame->directory_row:
            matched?std::optional<std::size_t>{candidates[*matched].row}:std::nullopt;
        Value association=Object{{"metric_index",std::int64_t(metric_index)},
            {"location_index",std::int64_t(location_index)},
            {"scope_ordinal",std::int64_t(begin)},
            {"status",row?"exact_identity_or_exact_interval":"scope_only_unassociated"}};
        if(row) {
            auto& frame_row=directory.rows[*row];
            if(detector=="jank")frame_row.detection_state=1;
            association["frame_index"]=std::int64_t(*row);
            association["frame_identity"]=frame_row.frame_identity;
        }
        plan.metric_associations.push(std::move(association));
    }
}

struct DetectedMetric {
    Value metric;
    Value association;
    struct Interval {std::size_t source;I tid,start,end;};
    std::optional<Interval> interval;
    std::optional<perfsage::unit::RadarOperationFrame> radar_operation_frame;
    std::string fence_association;
    bool after_sources=false;
    explicit DetectedMetric(Value value):metric(std::move(value)){}
};

void emit_detected_metric(perfsage::unit::ScopePlan& plan,perfsage::unit::FrameDirectory& directory,
    const SourceSet& sources,const std::vector<std::vector<FrameRef>>& frame_refs,
    const perfsage::unit::ControlView& control,DetectedMetric candidate,std::vector<DetectedMetric>* pending) {
    if(pending) {pending->push_back(std::move(candidate));return;}
    const auto metric_index=plan.metrics.items().size(),before=plan.scopes.size();
    add_external_metric(plan,directory,sources,candidate.metric,metric_index,frame_refs,control,
        candidate.radar_operation_frame);
    if(!candidate.association.null()) {
        candidate.association["metric_index"]=static_cast<I>(metric_index);
        plan.metric_associations.push(std::move(candidate.association));
    }
    if(candidate.interval&&plan.scopes.size()==before) {
        const auto& span=*candidate.interval;
        add_scope(plan,span.source,span.tid,span.start,span.end,
            Object{{"metric",candidate.metric},{"frame_interval",true}},"frame_interval",frame_refs[span.source]);
        plan.metric_associations.push(Object{{"metric_index",static_cast<I>(metric_index)},
            {"status","interval_scope_without_exact_directory_frame_identity"}});
    }
    if(!candidate.fence_association.empty()&&plan.scopes.size()>before)
        plan.metric_associations.items().back()["frame_association"]=std::move(candidate.fence_association);
}

struct HarmonyFrameDetails {
    I vsync_id=-1,vsync_timestamp_ns=-1,transaction_start_ns=-1,rs_command_start_ns=-1;
    I rs_frame_start_ns=-1,rs_frame_end_ns=-1;
    std::optional<perfsage::TransactionIdentity> transaction_flag;
    Array transaction_associations;
};
struct HarmonyPointRef {I tid=0;std::size_t index=0;const Function* row=nullptr;};

template<class Predicate>
std::optional<HarmonyPointRef> harmony_find_ancestor(const Store& store,const HarmonyPointRef& child,
    Predicate predicate) {
    const auto& rows=store.function_rows(child.tid);if(child.index>=rows.size())return {};
    I parent=rows[child.index].parent;std::set<I> visited;
    while(parent>=0&&std::uint64_t(parent)<rows.size()&&visited.insert(parent).second) {
        const auto index=std::size_t(parent);const auto& candidate=rows[index];
        if(!candidate.closed||candidate.start()>child.row->start()||candidate.end()<child.row->end())break;
        if(predicate(candidate))return HarmonyPointRef{child.tid,index,&candidate};
        parent=candidate.parent;
    }
    return {};
}

struct HarmonyPresentationResult {I timestamp_ns=-1;Value evidence=Value::object();};

HarmonyPresentationResult harmony_first_application_presentation(const Store& store,I process_id,I start,I upper,
    const HarmonyPointRef* response_cycle=nullptr) {
    static const std::regex owner_re(R"(QuickPrepare:.*?nodeId\[([^\]]+)\].*?pid\[([0-9]+)\])");
    static const std::regex draw_re(R"(RSSurfaceRenderNodeDrawable::OnDraw\[.*?\].*?\bid:([^\s,\]]+))");
    // These emitted OnDraw records precede an early return, not a redraw.
    // Match the suffix outside the surface name so a name containing "skip"
    // cannot disqualify an otherwise ordinary draw.
    static const std::regex draw_skip_re(R"(RSSurfaceRenderNodeDrawable::OnDraw\[.*?\]\([^)]*\)\s+(?:filterCache\s+)?occlusion skip,\s*id:)");
    static const std::regex render_re(R"(\bRender vsyncId:([0-9]+))");
    static const std::regex commit_re(R"(CommitLayers\b.*?vsyncId:([0-9]+))");
    static const std::regex fence_re(R"((?:^|:)PresentFence_([0-9]+)\s+([0-9]+)\b)");
    static const std::regex wait_re(R"(Waiting for PresentFence_([0-9]+)\s+([0-9]+)\b)");
    using FenceKey=std::pair<std::string,std::string>;
    std::set<std::string> owned_nodes;
    std::map<std::string,std::vector<HarmonyPointRef>> draws,commits;
    std::map<FenceKey,std::vector<HarmonyPointRef>> fences,waits;
    for(const auto& thread:store.function_threads()) {
        const auto& rows=thread.second;
        for(std::size_t index=0;index<rows.size();++index) {
            const auto& row=rows[index];std::smatch match;
            if(std::regex_search(row.name(),match,owner_re)) {
                I owner=0;if(parse_decimal(match[2].str(),owner)&&owner==process_id)
                    owned_nodes.insert(match[1].str());
            }
            const HarmonyPointRef point{thread.first,index,&row};
            if(std::regex_search(row.name(),match,draw_re)&&
               (row.name().find("occlusion skip,")==std::string::npos||
                !std::regex_search(row.name(),draw_skip_re)))draws[match[1].str()].push_back(point);
            if(response_cycle&&std::regex_search(row.name(),render_re))draws[""].push_back(point);
            if(std::regex_search(row.name(),match,commit_re))commits[match[1].str()].push_back(point);
            if(std::regex_search(row.name(),match,fence_re))fences[{match[1].str(),match[2].str()}].push_back(point);
            if(std::regex_search(row.name(),match,wait_re))waits[{match[1].str(),match[2].str()}].push_back(point);
        }
    }
    std::map<std::pair<I,std::size_t>,std::vector<std::pair<FenceKey,HarmonyPointRef>>> commit_fences;
    for(const auto& group:fences)for(const auto& fence:group.second) {
        const auto commit=harmony_find_ancestor(store,fence,[&](const Function& row){
            return std::regex_search(row.name(),commit_re);
        });
        if(!commit)continue;
        std::smatch match;if(!std::regex_search(commit->row->name(),match,commit_re))continue;
        commit_fences[{commit->tid,commit->index}].push_back({group.first,fence});
    }
    struct Candidate {
        I timestamp=0,draw_start=0,draw_tid=0,draw_index=0;
        std::string node,vsync,display,serial;
        HarmonyPointRef draw,render,commit,fence,wait;
    };
    std::optional<Candidate> selected;
    auto better=[](const Candidate& left,const Candidate& right) {
        return std::tie(left.timestamp,left.draw_start,left.draw_tid,left.draw_index,left.node)<
               std::tie(right.timestamp,right.draw_start,right.draw_tid,right.draw_index,right.node);
    };
    // An exact desktop transaction consumed by this RS cycle is the response
    // witness. It does not require an unrelated surface-name/QuickPrepare gate.
    if(response_cycle){owned_nodes.clear();owned_nodes.insert("");}
    for(const auto& node:owned_nodes) {
        const auto found=draws.find(node);if(found==draws.end())continue;
        for(const auto& draw:found->second) {
            if(!draw.row->closed||draw.row->end()<=draw.row->start()||
               draw.row->start()<start||draw.row->start()>=upper)continue;
            const auto render=response_cycle?std::optional<HarmonyPointRef>(draw):harmony_find_ancestor(store,draw,[&](const Function& row){
                return std::regex_search(row.name(),render_re);
            });
            if(!render)continue;
            std::smatch render_match;if(!std::regex_search(render->row->name(),render_match,render_re))continue;
            if(response_cycle) {
                static const std::regex cycle_id(R"(\bvsyncId:([0-9]+)\b)");
                std::smatch cycle_match;
                const auto* cycle_pid=store.process_id(response_cycle->tid);
                const auto* render_pid=store.process_id(render->tid);
                if(!cycle_pid||!render_pid||*cycle_pid!=*render_pid||render->row->start()<response_cycle->row->start()||
                   !std::regex_search(response_cycle->row->name(),cycle_match,cycle_id)||
                   cycle_match[1].str()!=render_match[1].str())continue;
            }
            const auto commit_group=commits.find(render_match[1].str());if(commit_group==commits.end())continue;
            for(const auto& commit:commit_group->second) {
                if(response_cycle) {
                    const auto* render_pid=store.process_id(render->tid);
                    const auto* commit_pid=store.process_id(commit.tid);
                    if(!render_pid||!commit_pid||*render_pid!=*commit_pid)continue;
                }
                if(!commit.row->closed||commit.row->end()<=commit.row->start()||
                   commit.row->start()<render->row->start()||commit.row->start()>=upper)continue;
                const auto fence_group=commit_fences.find({commit.tid,commit.index});
                if(fence_group==commit_fences.end())continue;
                for(const auto& fence_entry:fence_group->second) {
                    const auto& fence_key=fence_entry.first;const auto& fence=fence_entry.second;
                    const auto waiting=waits.find(fence_key);if(waiting==waits.end())continue;
                    if(!fence.row->closed||fence.row->end()<=fence.row->start())continue;
                    for(const auto& wait:waiting->second) {
                        if(!wait.row->closed||wait.row->end()<=wait.row->start()||
                           fence.row->start()>wait.row->start()||wait.row->end()>upper)continue;
                        std::smatch fence_match;
                        if(!std::regex_search(fence.row->name(),fence_match,fence_re))continue;
                        Candidate candidate{wait.row->end(),draw.row->start(),draw.tid,
                            static_cast<I>(draw.index),node,render_match[1].str(),
                            fence_match[1].str(),fence_match[2].str(),draw,*render,commit,fence,wait};
                        if(!selected||better(candidate,*selected))selected=std::move(candidate);
                    }
                }
            }
        }
    }
    if(!selected)return {};
    auto point_value=[](const HarmonyPointRef& point){return Value(Object{
        {"thread_id",point.tid},{"source_call",static_cast<I>(point.index)},
        {"source_line",point.row->line},{"start_ns",point.row->start()},{"end_ns",point.row->end()}});};
    Object proof{{"status","observed"},{"presentation_ns",selected->timestamp},
        {"timestamp_source","present_fence_wait_end"},{"application_process_id",process_id},
        {"node_id",selected->node},{"vsync_id",selected->vsync},
        {"fence_display",selected->display},{"fence_serial",selected->serial},
        {"draw",point_value(selected->draw)},{"render",point_value(selected->render)},
        {"commit",point_value(selected->commit)},{"present_fence",point_value(selected->fence)},
        {"wait",point_value(selected->wait)},{"presentation_claim",false}};
    if(response_cycle){proof.erase("draw");proof.erase("node_id");}
    return {selected->timestamp,Value(std::move(proof))};
}

std::map<std::pair<I,std::size_t>,HarmonyFrameDetails> harmony_frame_details(
    const Store& store,const std::vector<FrameRef>& frames,I minimum_duration_ns,
    const perfsage::unit::ControlView& control,HarmonyRadarIndex* selected_rs=nullptr) {
    // Normal RS callbacks can be selected as baseline references too.
    std::set<I> rs_processes;
    if(selected_rs)for(const auto& frame:frames)
        if(frame.platform=="harmony"&&perfsage::unit::render_service_name(store.thread_name(frame.process)))
            rs_processes.insert(frame.process);
    if(rs_processes.empty()&&std::none_of(frames.begin(),frames.end(),[&](const auto& frame){
        return frame.platform=="harmony"&&frame.end-frame.start>minimum_duration_ns;}))return {};
    const auto& app_frame=perfsage::unit::harmony_frame_timestamp();
    static const std::regex receive_vsync(R"(^(?:H:)?ReceiveVsync\b.*?\bnow:([0-9]+)\b.*?\bvsyncId:([0-9]+)\b)",std::regex::icase);
    static const std::regex transaction(R"(^(?:H:)?MarshRSTransactionData\b.*?\btransactionFlag:\[([0-9]+),([0-9]+)\].*?\btimestamp:([0-9]+)\b)",std::regex::icase);
    static const std::regex rs_composition(R"(^(?:H:)?RSMainThread::DoComposition\b)",std::regex::icase);
    struct Receive {I vsync=-1;bool conflict=false;};
    struct Submission {HarmonyPointRef point;perfsage::TransactionIdentity identity;};
    std::map<std::pair<I,I>,Receive> receives;
    std::map<std::pair<I,I>,std::vector<Submission>> transactions;
    std::map<perfsage::TransactionIdentity,std::vector<HarmonyPointRef>> commands,deferred,skipped,generations;
    std::map<I,std::vector<HarmonyPointRef>> compositions;
    std::size_t visited=0;
    for(const auto& thread:store.function_threads()) {
        const auto* process=store.process_id(thread.first);
        for(std::size_t index=0;index<thread.second.size();++index) {
            if((visited++&1023u)==0)check_cancelled(control);
            const auto& row=thread.second[index];
            if(!row.closed||row.end()<=row.start()||row.asynchronous||perfsage::non_stack_marker(row.name(),row.asynchronous))continue;
            const auto view=perfsage::hitrace_name(row.name());
            if(selected_rs&&rs_processes.count(row.pid)&&view.rfind("Render vsyncId:",0)==0)
                selected_rs->observe_render(row,thread.second);
            // Inspect only relevant emitters; ordinary function names never
            // need a copy or a transaction regex pass.
            if(view.find("ReceiveVsync")==std::string_view::npos&&view.find("MarshRSTransactionData")==std::string_view::npos&&
               view.find("RSMainThread::")==std::string_view::npos)continue;
            const std::string name(view);std::smatch match;
            if(process&&std::regex_search(name,match,receive_vsync)) {
                I now=0,vsync=0;
                if(parse_decimal(match[1].str(),now)&&parse_decimal(match[2].str(),vsync)) {
                    auto& entry=receives[{*process,now}];
                    if(entry.vsync<0)entry.vsync=vsync;else if(entry.vsync!=vsync)entry.conflict=true;
                }
            }
            if(process&&std::regex_search(name,match,transaction)) {
                I owner=0,stamp=0;std::vector<perfsage::TransactionIdentity> identities;
                if(parse_decimal(match[1].str(),owner)&&parse_decimal(match[3].str(),stamp)&&owner==*process&&stamp>0&&
                   perfsage::transaction_identities(name,identities)&&identities.size()==1) {
                    const HarmonyPointRef point{thread.first,index,&row};
                    transactions[{owner,stamp}].push_back({point,identities[0]});
                    generations[identities[0]].push_back(point);
                }
            }
            perfsage::RsTransactionSelection selection;
            if(perfsage::rs_transaction_selection(name,selection)) {
                for(const auto& id:selection.selected)commands[id].push_back({thread.first,index,&row});
                for(const auto& id:selection.deferred)deferred[id].push_back({thread.first,index,&row});
                for(const auto& id:selection.index_skip)skipped[id].push_back({thread.first,index,&row});
            }
            if(std::regex_search(name,rs_composition))
                compositions[thread.first].push_back({thread.first,index,&row});
        }
    }
    auto point_order=[](const HarmonyPointRef& left,const HarmonyPointRef& right) {
        return std::make_tuple(left.row->start(),left.tid,left.index)<std::make_tuple(right.row->start(),right.tid,right.index);
    };
    for(auto& group:transactions)std::stable_sort(group.second.begin(),group.second.end(),
        [&](const auto& a,const auto& b){return point_order(a.point,b.point);});
    for(auto* groups:{&commands,&deferred,&skipped,&generations})
        for(auto& group:*groups)std::stable_sort(group.second.begin(),group.second.end(),point_order);
    for(auto& group:compositions)std::stable_sort(group.second.begin(),group.second.end(),point_order);

    std::map<std::pair<I,std::size_t>,HarmonyFrameDetails> output;
    for(const auto& frame:frames) {
        check_cancelled(control);
        if(frame.platform!="harmony"||frame.source_call<0||frame.end-frame.start<=minimum_duration_ns)continue;
        const auto* process=store.process_id(frame.tid);if(!process)continue;
        const auto& rows=store.function_rows(frame.tid);
        if(std::uint64_t(frame.source_call)>=rows.size())continue;
        std::smatch match;const auto& app=rows[std::size_t(frame.source_call)];
        const std::string app_name(perfsage::hitrace_name(app.name()));
        if(!app.closed||!std::regex_search(app_name,match,app_frame))continue;
        I now=0;if(!parse_decimal(match[1].str(),now))continue;
        HarmonyFrameDetails details;details.vsync_timestamp_ns=perfsage::microsecond_ns(now);
        const auto received=receives.find({*process,now});
        if(received!=receives.end()&&!received->second.conflict)details.vsync_id=received->second.vsync;
        const auto tx=transactions.find({*process,now});
        if(tx!=transactions.end()) {
            for(const auto& submitted:tx->second) {
                const auto& candidate=submitted.point;
                if(candidate.row->start()<app.start()||candidate.row->start()>=app.end())continue;
                check_cancelled(control);
                const bool first=!details.transaction_flag;
                if(first){details.transaction_flag=submitted.identity;details.transaction_start_ns=candidate.row->start();}
                const auto& instances=generations.at(submitted.identity);
                const auto next=std::upper_bound(instances.begin(),instances.end(),candidate.row->start(),
                    [](I stamp,const auto& point){return stamp<point.row->start();});
                const auto first_instance=std::lower_bound(instances.begin(),instances.end(),candidate.row->start(),
                    [](const auto& point,I stamp){return point.row->start()<stamp;});
                const I limit=next==instances.end()?(std::numeric_limits<I>::max)():next->row->start();
                const bool duplicate=std::distance(first_instance,next)!=1;
                const HarmonyPointRef* command=nullptr;bool conflict=false;
                auto find_points=[&](const auto& groups,auto accept) {
                    const auto found=groups.find(submitted.identity);if(found==groups.end())return;
                    auto point=std::lower_bound(found->second.begin(),found->second.end(),candidate.row->end(),
                        [](const auto& row,I stamp){return row.row->start()<stamp;});
                    for(;point!=found->second.end()&&point->row->start()<limit;++point)accept(*point);
                };
                if(!duplicate)find_points(commands,[&](const auto& point){if(command)conflict=true;else command=&point;});
                if(conflict)command=nullptr;
                std::string status=duplicate||conflict?"selection_ambiguous":"selection_unresolved";
                if(command)status="ordered_selection_observed";
                else if(!duplicate&&!conflict) {
                    find_points(deferred,[&](const auto&){status="deferred_selection_observed";});
                    find_points(skipped,[&](const auto&){status="index_skip_observed";});
                }
                const auto index_value=submitted.identity.second<=std::uint64_t((std::numeric_limits<I>::max)())?
                    Value(I(submitted.identity.second)):Value(perfsage::facts::IdentityInteger{std::to_string(submitted.identity.second)});
                Value association=Object{{"transaction_flag",Array{Value(I(submitted.identity.first)),index_value}},
                    {"transaction_start_ns",candidate.row->start()},{"source_line",candidate.row->line},
                    {"selection_status",status},{"execution_claim",false},{"presentation_claim",false},
                    {"node_binding_status","unresolved"},{"required_evidence","transaction_to_node_identity"}};
                if(command) {
                    association["rs_command_start_ns"]=command->row->start();association["rs_thread_id"]=command->tid;
                    association["rs_command_end_ns"]=command->row->end();
                    if(first) {
                        details.rs_command_start_ns=command->row->start();
                        const auto compositions_for_thread=compositions.find(command->tid);
                        if(compositions_for_thread!=compositions.end()) {
                            const HarmonyPointRef* selected=nullptr;
                            for(const auto& composition:compositions_for_thread->second) {
                                if(composition.row->start()<=command->row->start()&&command->row->end()<=composition.row->end()&&
                                   (!selected||composition.row->end()-composition.row->start()<
                                               selected->row->end()-selected->row->start()))selected=&composition;
                            }
                            if(selected) {
                                details.rs_frame_start_ns=selected->row->start();
                                details.rs_frame_end_ns=selected->row->end();
                            }
                        }
                    }
                }
                details.transaction_associations.push_back(std::move(association));
            }
        }
        output.emplace(std::make_pair(frame.tid,std::size_t(frame.source_call)),details);
    }
    return output;
}

void add_explicit_row_impl(perfsage::unit::ScopePlan& plan,const SourceSet& sources,const Value& row,
    const std::vector<std::vector<FrameRef>>& frame_refs,const Value& range_policy,const std::string& requested_kind,
    const perfsage::unit::ControlView& control,std::optional<I> fence_application_tid={},const Value& fence_match=Value(),
    const std::vector<const FrameRef*>* admitted_frames=nullptr) {
    check_cancelled(control);
    if(!object(row)) {
        plan.external_frame_resolution.push(Object{{"status","invalid_scope_row_not_an_object"},
            {"requested_kind",requested_kind}});return;
    }
    const auto source=source_by_identity(sources,row);const auto source_lease=source?sources.acquire(*source):SourceLease();
    if(!source||!sources.acquire(*source).store) {
        plan.external_frame_resolution.push(Object{{"status",source?"source_unavailable":"source_identity_missing_or_ambiguous"},
            {"observation",row}});return;
    }
    I start=0,end=0;
    const auto& interval=row.at("analysis_interval");
    const Value& time_row=object(interval)?interval:row;
    const bool startup=requested_kind=="startup"||text(row.at("kind"))=="startup"||
        (!row.at("start_us").null()&&!row.at("first_frame_us").null());
    bool has_start=false,has_end=false;
    if(startup) {
        has_start=get_time(time_row,"start_ns","start_us","start_ms",start);
        if(!time_row.at("end_ns").null()||!time_row.at("end_us").null()||!time_row.at("end_ms").null())
            has_end=get_time(time_row,"end_ns","end_us","end_ms",end);
        else if(!row.at("complete_us").null())has_end=numeric_ns(row.at("complete_us"),end,"us");
        else if(!row.at("first_frame_us").null())has_end=numeric_ns(row.at("first_frame_us"),end,"us");
        else if(!row.at("evidence_end_us").null())has_end=numeric_ns(row.at("evidence_end_us"),end,"us");
    } else {
        has_start=get_time(time_row,"start_ns","start_us","start_ms",start);
        has_end=get_time(time_row,"end_ns","end_us","end_ms",end);
    }
    if(!has_start||!has_end||start<0||end<=start) {
        plan.external_frame_resolution.push(Object{{"status","invalid_or_missing_half_open_range"},
            {"source_index",std::int64_t(*source)},{"observation",row}});return;
    }
    I tid=0;bool has_tid=get_int_any(row,{"thread_id","tid","main_thread_id"},tid)&&tid>0;
    // A present but empty inference intentionally admits no application frames.
    if(fence_application_tid){tid=*fence_application_tid;has_tid=true;}
    std::set<I> owned_tids;
    if(const auto* renders=array(row.at("render_thread_ids")))for(const auto& value:*renders) {
        const auto* render_tid=integer(value);if(render_tid&&*render_tid>0)owned_tids.insert(*render_tid);
    }
    std::string purpose=startup?"startup":(requested_kind=="fence-window"||requested_kind=="fence-gap"||
        text(row.at("kind"))=="fence-gap"?"fence_window":"explicit_window");
    const auto& frames=frame_refs[*source];
    // A Fence window is an observation interval. An explicit application TID
    // constrains frame discovery; it does not make that interval an application
    // work scope (the submitted frame may have completed before the Fence).
    if(has_tid&&purpose!="fence_window") {
        add_scope(plan,*source,tid,start,end,row,purpose,frames,owned_tids);
        plan.external_frame_resolution.push(Object{{"status","explicit_range"},
            {"source_index",std::int64_t(*source)},{"scope_ordinal",std::int64_t(plan.scopes.size()-1)},
            {"start_ns",start},{"end_ns",end}});
        return;
    }
    if(purpose=="fence_window") {
        const auto platform=normalize_platform(sources.entries.at(*source).descriptor,row);
        const bool harmony=platform=="harmony"||platform=="openharmony";
        const auto& detection=range_policy.at("jank_detection");
        const auto threshold=threshold_from_rate(row,detection,harmony);
        const auto store_lease=sources.acquire(*source);const auto& store=*store_lease.store;
        // Frame existence and Fence association are separate observations.
        // Unavailable-boundary and bounded matches reuse the same temporal
        // policy; a partial pipeline must not hide another observed frame.
        const auto scope_begin=plan.scopes.size();
        auto frame_proof=[&](const FrameRef& frame) {
            const auto* name=store.thread_name(frame.tid);const auto* pid=store.process_id(frame.tid);
            return Value(Object{{"thread_id",frame.tid},{"thread_name",name?Value(*name):Value()},
                {"process_id",pid?Value(*pid):Value()},{"frame_identity",frame.identity>=0?Value(frame.identity):Value()},
                {"source_call",frame.source_call},{"source_line",frame.source_call>=0&&
                    std::uint64_t(frame.source_call)<store.function_rows(frame.tid).size()?
                    Value(store.function_rows(frame.tid)[std::size_t(frame.source_call)].line):Value()},
                {"start_ns",frame.start},{"end_ns",frame.end},{"name",frame.name}});
        };
        const auto add_temporal_candidates=[&](Value& quality,const char* reason,bool keep_match=false) {
            const I lookback=3*refresh_period_ns(row,detection);
            const auto fallback_start=std::max<I>(0,start-lookback);
            std::size_t linked=0;Array fallback_frames;
            std::set<std::tuple<std::size_t,I,I,I>> existing;
            for(std::size_t i=scope_begin;i<plan.scopes.size();++i) {
                const auto& scope=plan.scopes[i];
                existing.emplace(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
            }
            const auto append=[&](const FrameRef& frame) {
                check_cancelled(control);
                // The bounded candidate directory already admits complete
                // overlapping frames, including those ending after the window.
                fallback_frames.emplace_back(frame_proof(frame));
                Value observation=Object{{"window",row},{"frame_scope",range_record(fallback_start,end,"fallback","fixed_lookback")},
                    {"frame_index",std::int64_t(frame.row)},{"frame_identity",frame.identity}};
                if(existing.emplace(*source,frame.tid,frame.start,frame.end).second)
                    add_scope(plan,*source,frame.tid,frame.start,frame.end,
                    observation,"fence_window_fallback_frame",frames);
                ++linked;
            };
            if(admitted_frames)for(const auto* frame:*admitted_frames)append(*frame);
            else for(const auto& frame:frames)if((!has_tid||frame.tid==tid)&&frame.start<end&&frame.end>fallback_start&&
                ((harmony&&frame.platform=="harmony")||(!harmony&&frame.platform=="aosp")))append(frame);
            quality["fallback_start_ns"]=fallback_start;quality["fallback_end_ns"]=end;
            quality["application_frame_count"]=std::int64_t(plan.scopes.size()-scope_begin);
            quality["selection_method"]="fixed_lookback";
            Value temporal=Object{{"status","association_unresolved"},{"reason",reason},
                {"method","fixed_lookback_fallback"},{"half_open_window",range_record(start,end,"observed","user_window")},
                {"fallback_range",range_record(fallback_start,end,"fallback","fixed_lookback")},
                {"candidate_frame_count",static_cast<I>(linked)},{"candidate_frames",Value(std::move(fallback_frames))}};
            if(keep_match)quality["temporal_candidate_proof"]=std::move(temporal);
            else quality["application_match_proof"]=std::move(temporal);
            return linked;
        };
        if(!fence_match.null()&&text(fence_match.at("status"))!="unavailable") {
            I left=-1,right=-1;std::size_t count=0;
            for(const auto& path:fence_match.at("paths").items()) {
                const auto& frame=path.at("application_frame");const I a=frame.at("start_ns").integer(),b=frame.at("end_ns").integer();
                if(left<0||a<left)left=a;right=std::max(right,b);
                Value observation=Object{{"window",row},{"frame_identity",frame.at("frame_identity")},
                    {"frame_scope",range_record(a,b,"resolved","fence_frame_pipeline")}};
                add_scope(plan,*source,frame.at("thread_id").integer(),a,b,observation,"fence_application_frame",frames);++count;
            }
            const auto& boundary=fence_match.at("boundary");
            const auto& facts=fence_match.at("endpoint_facts");
            // Contract: frame_decision carries present_fence_gap only for a
            // proven adjacent wait-return endpoint pair in the same display
            // stream. fence_boundary keeps [first.start, last.end) and is not
            // changed here; a multi-period or unproven pair keeps the boundary
            // and the frame investigation but emits no single gap.
            const auto* adjacent_flag=std::get_if<bool>(&facts.at("adjacent").data);
            const auto* continuous_flag=std::get_if<bool>(&facts.at("continuous").data);
            const bool adjacent=adjacent_flag&&*adjacent_flag,continuous=continuous_flag&&*continuous_flag;
            const I first_serial=facts.at("first_serial").integer(-1),last_serial=facts.at("last_serial").integer(-1);
            const bool same_endpoint=first_serial>=0&&first_serial==last_serial;
            // The absence diagnostic exists only when the bounded match produced
            // a usable boundary pair. An ambiguous or unavailable match keeps the
            // pre-existing fallback and gains no new field.
            const bool match_usable=object(boundary)&&object(boundary.at("start_fence"))&&object(facts);
            const I raw_start=match_usable?boundary.at("start_fence").at("end_ns").integer(-1):-1;
            const I raw_end=object(boundary)?boundary.at("end_ns").integer(-1):-1;
            const bool endpoints_proven=match_usable&&adjacent&&continuous&&
                raw_start>=0&&raw_end>raw_start;
            const I gap_start=endpoints_proven?raw_start:-1;
            const I gap_end=endpoints_proven?raw_end:-1;
            const std::string gap_absent=!match_usable?std::string():
                endpoints_proven?std::string():
                same_endpoint?std::string("single_endpoint"):
                !adjacent?std::string("endpoints_not_adjacent"):
                !continuous?std::string("serial_not_continuous"):
                std::string("endpoint_range_invalid");
            Value quality=Object{{"source_index",I(*source)},{"observed_start_ns",start},{"observed_end_ns",end},
                {"status",count?0:3},{"threshold_ns",threshold},{"range_start_ns",left},{"range_end_ns",right},
                {"gap_start_ns",gap_start},{"gap_end_ns",gap_end},
                {"gap_basis",endpoints_proven?Value("wait_return_endpoint_delta"):Value()},
                {"gap_adjacency",endpoints_proven?Value("proven"):Value()},
                {"gap_timestamp_semantics",endpoints_proven?Value("wait_return_upper_bound"):Value()},
                {"gap_absent_reason",gap_absent.empty()?Value():Value(gap_absent)},
                {"application_frame_count",I(count)},{"selection_method","fence_frame_pipeline"},{"application_match_proof",fence_match}};
            const auto temporal_count=add_temporal_candidates(quality,text(fence_match.at("reason")).c_str(),true);
            plan.fence_quality.push(std::move(quality));
            plan.external_frame_resolution.push(Object{{"status",count?"fence_frame_pipeline_resolved":temporal_count?"fence_bounded_time_window_resolved":"fence_frame_not_found"},
                {"source_index",I(*source)},{"reason",fence_match.at("reason")}});return;
        }
        const auto search_start=std::max<I>(0,start-1000000000LL);
        std::vector<std::int64_t> frame_columns;
        std::vector<std::size_t> source_frames;
        const auto append_column=[&](const FrameRef& frame) {
            if((!has_tid||frame.tid==tid)&&frame.start<end&&frame.end>search_start&&
               ((harmony&&frame.platform=="harmony")||(!harmony&&frame.platform=="aosp"))) {
                frame_columns.insert(frame_columns.end(),{frame.tid,frame.start,frame.end,1});
                source_frames.push_back(frame.row);
            }
        };
        if(admitted_frames)for(const auto* frame:*admitted_frames)append_column(*frame);
        else for(const auto& frame:frames)append_column(frame);
        std::vector<std::string> marker_names,thread_names;
        std::vector<const Function*> marker_rows;
        static const std::regex marker_filter(R"((ReceiveVsync|OnVsyncEvent|MarshRSTransactionData|ProcessCommand|CommitLayers|PresentFence|Waiting for PresentFence|SwapBuffers|swapBuffers|DoComposition|Render vsyncId|doFrame|DrawFrame|drawFrame|present))",std::regex::icase);
        for(const auto& thread:store.function_threads())for(const auto& function:thread.second)
            if(function.closed&&function.end()>=function.start()&&function.start()<end&&function.end()>search_start&&
               std::regex_search(function.name(),marker_filter))marker_rows.push_back(&function);
        marker_names.reserve(marker_rows.size());thread_names.reserve(marker_rows.size());
        for(const auto* function:marker_rows) {
            marker_names.push_back(function->name());
            const auto* name=store.thread_name(function->tid);
            thread_names.push_back(name?*name:std::string());
        }
        std::vector<FenceMarker> markers;markers.reserve(marker_rows.size());
        for(std::size_t i=0;i<marker_rows.size();++i) {
            const auto& function=*marker_rows[i];const auto* pid=store.process_id(function.tid);
            markers.push_back({function.start(),function.end(),function.tid,pid?*pid:-1,
                static_cast<I>(i),function.parent,marker_names[i].c_str(),thread_names[i].c_str()});
        }
        auto marker_proof=[&](I marker_index) {
            if(marker_index<0||std::uint64_t(marker_index)>=marker_rows.size())return Value();
            const auto& function=*marker_rows[std::size_t(marker_index)];
            const auto* pid=store.process_id(function.tid);const auto* name=store.thread_name(function.tid);
            return Value(Object{{"marker_index",marker_index},{"thread_id",function.tid},
                {"thread_name",name?Value(*name):Value()},{"process_id",pid?Value(*pid):Value()},
                {"source_call",function_identity(store,static_cast<std::size_t>(
                    &function-store.function_rows(function.tid).data()),function)},
                {"source_line",function.line},{"start_ns",function.start()},{"end_ns",function.end()},
                {"name",function.name()}});
        };
        auto frame_at_candidate=[&](I candidate_index) -> Value {
            if(candidate_index<0||std::uint64_t(candidate_index)>=source_frames.size())return Value();
            const auto directory_row=source_frames[std::size_t(candidate_index)];
            const auto found=std::find_if(frames.begin(),frames.end(),[&](const FrameRef& frame){return frame.row==directory_row;});
            return found==frames.end()?Value():frame_proof(*found);
        };
        std::array<I,12> output{};
        const auto rc=perfsage_fence_application_range(markers.data(),markers.size(),
            frame_columns.data(),frame_columns.size()/4,start,end,threshold,output.data(),output.size());
        if(rc!=0)throw std::runtime_error("native fence range kernel rejected source facts");
        Value quality=Object{{"source_index",std::int64_t(*source)},{"observed_start_ns",start},
            {"observed_end_ns",end},{"status",output[0]},{"threshold_ns",threshold},
            {"search_start_ns",search_start},{"search_end_ns",end}};
        bool reverse_frames_available=false;
        if(output[0]==0) {
            const auto begin=output[3],finish=output[4];
            I selected_tid=0;
            if(output[2]>=0&&std::size_t(output[2])<source_frames.size()) {
                const auto source_row=source_frames[std::size_t(output[2])];
                for(const auto& frame:frames)if(frame.row==source_row){selected_tid=frame.tid;break;}
            }
            std::size_t linked=0;
            const auto append_reverse=[&](const FrameRef& frame) {
                if(!((!has_tid||frame.tid==tid)&&frame.start<finish&&frame.end>begin&&
                     (selected_tid<=0||frame.tid==selected_tid)&&
                     ((harmony&&frame.platform=="harmony")||(!harmony&&frame.platform=="aosp"))))return;
                Value observation=Object{{"window",row},{"frame_scope",range_record(begin,finish,"resolved","fence_reverse")},
                    {"frame_index",std::int64_t(frame.row)},{"frame_identity",frame.identity}};
                add_scope(plan,*source,frame.tid,frame.start,frame.end,observation,"fence_application_frame",frames);
                ++linked;
            };
            if(admitted_frames)for(const auto* frame:*admitted_frames)append_reverse(*frame);
            else for(const auto& frame:frames)append_reverse(frame);
            quality["range_start_ns"]=begin;quality["range_end_ns"]=finish;
            // Reverse path keeps its original projection shape (basis only):
            // the kernel already selected an adjacent, serial-continuous pair.
            quality["gap_start_ns"]=output[9];quality["gap_end_ns"]=output[10];
            quality["gap_basis"]="observed_consecutive_fence_endpoints";
            quality["application_frame_count"]=std::int64_t(linked);
            reverse_frames_available=linked>0;
            if(reverse_frames_available)quality["selection_method"]="fence_reverse";
            const char* status=linked?"resolved":"resolved_without_queryable_frame";
            quality["application_match_proof"]=Object{{"status",status},
                {"method","reverse_rs_compthread_vsync_fence_to_application_frame"},
                {"half_open_window",range_record(start,end,"observed","user_window")},
                {"selected_frame",frame_at_candidate(output[2])},
                {"predecessor_frame",frame_at_candidate(output[1])},
                {"anchor_present_fence",marker_proof(output[5])},
                {"selected_present_fence",marker_proof(output[6])},
                {"anchor_composition",marker_proof(output[7])},
                {"selected_composition",marker_proof(output[8])},
                {"selected_present_gap",Object{{"start_ns",output[9]},{"end_ns",output[10]}}},
                {"boundary_present_fence",marker_proof(output[11])},
                {"application_frame_count_in_resolved_range",static_cast<I>(linked)},
                {"frame_identity_authority","doframe_vsync_id_or_harmony_receive_vsync_id"}};
            plan.external_frame_resolution.push(Object{{"status",linked?"fence_reverse_range_resolved":"fence_range_without_queryable_frame"},
                {"source_index",std::int64_t(*source)},{"range_start_ns",begin},{"range_end_ns",finish}});
        }
        {
            const char* reason="no_qualifying_composition_gap";
            switch(output[0]) {
                case 0:reason="reverse_range_without_queryable_frame";break;
                case 2:reason="no_presentation_anchor_before_window_endpoint";break;
                case 3:reason="no_preceding_application_frame";break;
                case 4:reason="ambiguous_presentation_anchor";break;
                case 5:reason="presentation_gap_breaks_serial_fence_continuity";break;
                case 6:reason="no_composition_markers";break;
                default:break;
            }
            const auto linked=add_temporal_candidates(quality,reason,reverse_frames_available);
            if(!reverse_frames_available)quality["application_match_proof"]["presentation_chain_evidence_available"]=!marker_rows.empty();
            plan.external_frame_resolution.push(Object{{"status",linked?"fence_fixed_lookback_fallback":"fence_frame_not_found"},
                {"source_index",std::int64_t(*source)},{"range_start_ns",quality.at("fallback_start_ns")},{"range_end_ns",end}});
        }
        plan.fence_quality.push(std::move(quality));return;
    }
    std::set<I> frame_tids;
    for(const auto& frame:frames)if(frame.start<end&&frame.end>start)frame_tids.insert(frame.tid);
    if(frame_tids.empty()) {
        plan.external_frame_resolution.push(Object{{"status","thread_identity_missing_no_frame_candidate"},
            {"source_index",std::int64_t(*source)},{"observation",row}});return;
    }
    for(const auto frame_tid:frame_tids)add_scope(plan,*source,frame_tid,start,end,row,purpose,frames);
    plan.external_frame_resolution.push(Object{{"status","range_split_by_observed_application_threads"},
        {"source_index",std::int64_t(*source)},{"thread_count",std::int64_t(frame_tids.size())}});
}

struct WindowStartupSourceIndex;
using WindowStartupIndexCache=std::map<std::size_t,std::shared_ptr<const WindowStartupSourceIndex>>;
using WindowSubmissionIndexCache=std::map<std::size_t,std::shared_ptr<const perfsage::unit::WindowSubmissionIndex>>;
using ContentPathIndexCache=std::map<std::size_t,std::shared_ptr<const perfsage::unit::ContentPathIndex>>;
// One shared read-only Buffer lifecycle index per source for this planning
// call. It is owned by plan_scopes and destroyed with the local cache; ledgers
// keep copies of facts, never pointers. off never constructs or queries it.
using BufferDependencyIndexCache=std::map<std::size_t,std::shared_ptr<const perfsage::unit::BufferDependencyIndex>>;
// One FrameTimeline index per source for this planning call; it reads the
// compact imported rows once and is never rebuilt per window.
using FramePresentationIndexCache=std::map<std::size_t,std::shared_ptr<const perfsage::unit::FramePresentationIndex>>;
// One time-sorted present-signal scan per source for this planning call; later
// windows use lower_bound instead of rescanning the family.
using PresentSignalCache=std::map<std::size_t,
    std::shared_ptr<const perfsage::unit::PresentSignalFacts>>;
using HarmonyFrameDetailCache=std::map<std::size_t,std::map<std::pair<I,std::size_t>,HarmonyFrameDetails>>;
void window_startup_candidates(perfsage::unit::ScopePlan&,const SourceSet&,std::size_t,
    const Value&,const std::vector<FrameRef>&,const Value&,
    const perfsage::unit::ControlView&,WindowStartupIndexCache&);

// Input time coordinates are resolved once, after SourceSet has loaded its
// Store. No decoder/probe or frame query is needed to obtain the Trace origin.
Value resolve_window_time_basis(const SourceSet& sources,const Value& requested) {
    const auto basis=text(requested.at("time_basis"));
    if(basis!="trace-relative"&&basis!="trace-local"&&basis!="trace-auto")
        throw std::invalid_argument("window_time_basis_invalid");
    const auto source=source_by_identity(sources,requested);const auto source_lease=source?sources.acquire(*source):SourceLease();
    if(!source||!sources.acquire(*source).store)
        throw std::invalid_argument("window_time_source_identity_unavailable");
    const auto store_lease=sources.acquire(*source);const auto& store=*store_lease.store;
    if(store.first<0||store.last<store.first)
        throw std::invalid_argument("window_time_trace_bounds_unavailable");
    const auto exact_ns=[](const Value& value,I& output) {
        if(const auto* digits=string(value)) {
            if(digits->empty()||digits->size()>19)return false;
            I result=0;
            for(const char c:*digits) {
                if(c<'0'||c>'9'||result>((std::numeric_limits<I>::max)()-(c-'0'))/10)return false;
                result=result*10+(c-'0');
            }
            output=perfsage::microsecond_ns(result);return true;
        }
        return numeric_ns(value,output,"ns");
    };
    I start=0,end=0;
    const auto bound=[&](const char* ns,const char* us,const char* ms,I& value) {
        return requested.at(ns).null()?get_time(requested,ns,us,ms,value):exact_ns(requested.at(ns),value);
    };
    if(!bound("start_ns","start_us","start_ms",start)||
       !bound("end_ns","end_us","end_ms",end)||start<0||end<=start)
        throw std::invalid_argument("window_time_invalid_half_open_range");
    const I duration=store.last-store.first;
    const bool local=start>=store.first&&end<=store.last;
    const bool relative=end<=duration&&end<=(std::numeric_limits<I>::max)()-store.first;
    std::string resolved=basis;
    if(basis=="trace-auto") {
        if(local&&relative&&store.first!=0)
            throw std::invalid_argument("window_time_basis_ambiguous: both Trace-local and Trace-relative ranges are valid; specify time_basis");
        if(!local&&!relative)throw std::invalid_argument("window_time_outside_trace");
        resolved=local?"trace-local":"trace-relative";
    }
    if((resolved=="trace-local"&&!local)||(resolved=="trace-relative"&&!relative))
        throw std::invalid_argument("window_time_outside_trace");
    Value result=requested;
    result["requested_time_range"]=Object{{"time_basis",basis},
        {"start_ns",std::to_string(start)},{"end_ns",std::to_string(end)},
        {"start_ms",requested.at("start_ms").null()?Value():Value(double(start)/1e6)},
        {"end_ms",requested.at("end_ms").null()?Value():Value(double(end)/1e6)}};
    const I first=resolved=="trace-relative"?store.first+start:start;
    const I last=resolved=="trace-relative"?store.first+end:end;
    result["start_ns"]=first;result["end_ns"]=last;
    result["start_ms"]=static_cast<double>(first)/1000000.0;
    result["end_ms"]=static_cast<double>(last)/1000000.0;
    result["time_range_resolution"]=Object{{"requested_time_basis",basis},{"resolved_time_basis",resolved},
        {"trace_origin_ns",std::to_string(store.first)},
        {"trace_last_ns",std::to_string(store.last)},
        {"start_ns",std::to_string(first)},{"end_ns",std::to_string(last)}};
    return result;
}

void add_explicit_row(perfsage::unit::ScopePlan& plan,const SourceSet& sources,const Value& requested_row,
    const std::vector<std::vector<FrameRef>>& frame_refs,const Value& policy,const std::string& kind,
    const perfsage::unit::ControlView& control,const perfsage::unit::ScopePlan* discovered_startups=nullptr,
    WindowStartupIndexCache* window_indices=nullptr,WindowSubmissionIndexCache* submission_indices=nullptr,
    ContentPathIndexCache* content_indices=nullptr,HarmonyFrameDetailCache* harmony_indices=nullptr,
    FenceApplicationCache* application_selections=nullptr,BufferDependencyIndexCache* buffer_indices=nullptr,
    FramePresentationIndexCache* ledger_frames=nullptr,PresentSignalCache* signal_facts=nullptr,
    const FenceWindowEndHistory* history=nullptr,std::size_t history_rank=0) {
    Value resolved_row;
    if(!requested_row.at("time_basis").null())resolved_row=resolve_window_time_basis(sources,requested_row);
    else if(object(requested_row)&&(kind=="fence-gap"||kind=="fence-window"||kind=="startup")) {
        resolved_row=requested_row;
        for(const auto* key:{"start_ns","end_ns","start_us","end_us","start_ms","end_ms"})
            normalize_coordinate(resolved_row,key,std::string(key).substr(std::string_view(key).size()-2));
    }
    const Value& input_row=resolved_row.null()?requested_row:resolved_row;
    const auto resolutions=plan.external_frame_resolution.items().size(),qualities=plan.fence_quality.items().size(),begin=plan.scopes.size();
    check_cancelled(control);
    // M2 mode gate: off builds nothing, diagnose appends facts, on is rejected
    // until M5. Invalid values fail loudly instead of falling back.
    const std::string ledger_mode=plan.presentation_ledger_mode;
    // A user window is an observation, including when it cannot be analysed.
    // Validate its physical event bounds before explicit-thread or startup
    // dispatch, so an out-of-Trace window cannot manufacture unknown facts.
    if(object(input_row)&&(kind=="fence-gap"||kind=="fence-window"||kind=="startup")) {
        const auto& row=input_row;
        const auto source=source_by_identity(sources,row);const auto source_lease=source?sources.acquire(*source):SourceLease();
        if(source) {
            const auto& entry=sources.acquire(*source);
            Value unavailable;
            if(const auto* skipped=std::get_if<bool>(&entry.descriptor.at("skipped_invalid").data);skipped&&*skipped)
                unavailable=Object{{"status","skipped_invalid_source"},{"skipped_invalid",true}};
            I start=0,end=0;
            const auto& interval=row.at("analysis_interval");
            const auto& time_row=object(interval)?interval:row;
            if(entry.store&&get_time(time_row,"start_ns","start_us","start_ms",start)&&
                get_time(time_row,"end_ns","end_us","end_ms",end)&&end>start&&
                entry.store->first>=0&&(end<=entry.store->first||start>entry.store->last))
                unavailable=Object{{"status","outside_trace"},{"trace_bounds_ms",Array{
                    Value(static_cast<double>(entry.store->first)/1000000.0),
                    Value(static_cast<double>(entry.store->last)/1000000.0)}}};
            if(!unavailable.null()) {
                unavailable["source_index"]=static_cast<I>(*source);
                unavailable["window"]=row;unavailable["observation"]=row;
                if(!row.at("row").null())unavailable["row"]=row.at("row");
                plan.external_frame_resolution.push(std::move(unavailable));return;
            }
        }
    }
    if((kind=="fence-gap"||kind=="fence-window")&&application_selections) {
        const auto source=source_by_identity(sources,input_row);
        I start=0,end=0,tid=0;
        if(source&&normalize_platform(sources.entries[*source].descriptor,input_row)=="all"&&
           !sources.entries[*source].descriptor.at("application_platform_detection").null()&&
           get_time(input_row,"start_ns","start_us","start_ms",start)&&
           get_time(input_row,"end_ns","end_us","end_ms",end)&&end>start) {
            const auto lease=sources.acquire(*source);
            if(lease.store) {
                const auto explicit_thread=get_int_any(input_row,{"thread_id","tid","main_thread_id"},tid)&&tid>0;
                auto app=text(policy.at("application_name"));
                if(app.empty())app=text(input_row.at("application_name"));
                const auto period=refresh_period_ns(input_row,policy.at("jank_detection"));
                const auto nearby=relevant_fence_frames(frame_refs[*source],application_selections->windows[*source],
                    start,end,period,"all",control,explicit_thread?std::optional<I>{tid}:std::optional<I>{},history,history_rank);
                std::set<std::string> platforms;
                for(const auto* frame:nearby.frames)
                    if(fence_application_thread(*lease.store,frame->tid,frame->platform=="harmony",app)&&
                       (explicit_thread||app.empty()||requested_application_thread(*lease.store,frame->tid,app)))
                        platforms.insert(frame->platform);
                if(platforms.size()!=1||nearby.truncated) {
                    plan.external_frame_resolution.push(Object{{"status","application_unresolved"},
                        {"reason",platforms.size()>1?"ambiguous_application_platform":"application_platform_not_confirmed"},
                        {"source_index",static_cast<I>(*source)},{"row",input_row.at("row")},{"window",input_row},
                        {"observation",input_row}});
                    return;
                }
                resolved_row=input_row;
                resolved_row["platform"]=*platforms.begin();
            }
        }
    }
    const Value& row=resolved_row.null()?requested_row:resolved_row;
    Value application_selection;I application_tid=0;
    bool default_application=text(policy.at("application_name")).empty();
    std::vector<const FrameRef*> admitted_frames;bool admitted_truncated=false;
    if((kind=="fence-gap"||kind=="fence-window")&&object(row)) {
        const auto source=source_by_identity(sources,row);const auto source_lease=source?sources.acquire(*source):SourceLease();I start=0,end=0,explicit_tid=0;
        const bool explicit_thread=get_int_any(row,{"thread_id","tid","main_thread_id"},explicit_tid)&&explicit_tid>0;
        if(source&&sources.acquire(*source).store&&application_selections&&
           get_time(row,"start_ns","start_us","start_ms",start)&&get_time(row,"end_ns","end_us","end_ms",end)&&end>start) {
            const auto platform=normalize_platform(sources.entries.at(*source).descriptor,row);
            auto& window_index=application_selections->windows[*source];const auto store_lease=sources.acquire(*source);const auto& store=*store_lease.store;
            const auto period=refresh_period_ns(row,policy.at("jank_detection"));
            if(explicit_thread||text(policy.at("application_name")).empty()) {
                auto temporal=relevant_fence_frames(frame_refs[*source],window_index,start,end,period,platform,control,
                    explicit_thread?std::optional<I>{explicit_tid}:std::optional<I>{},history,history_rank);
                admitted_truncated=temporal.truncated;admitted_frames=std::move(temporal.frames);
            }
            if(explicit_thread) {
                application_tid=explicit_tid;
                application_selection=Object{{"method","explicit_thread"},{"selected_thread_id",application_tid}};
            } else if(const auto requested=text(policy.at("application_name"));!requested.empty()) {
                const auto key=std::make_pair(*source,platform+"|"+requested_application_key(requested));
                auto found=application_selections->explicit_candidates.find(key);
                if(found==application_selections->explicit_candidates.end())found=application_selections->explicit_candidates.emplace(key,
                    fence_application_selection(store,frame_refs[*source],platform,control,requested)).first;
                I chosen=0;bool full=false;std::set<I> owners;
                for(const auto& candidate:found->second.at("candidates").items()) {
                    const I tid=candidate.at("thread_id").integer();if(!requested_application_thread(store,tid,requested))continue;
                    if(!chosen)chosen=tid;
                    const auto* name=store.thread_name(tid);const auto requested_key=requested_application_key(requested);
                    const auto actual=name?requested_application_key(*name):std::string();
                    full|=actual==requested_key||actual.rfind(requested_key+":",0)==0;
                    const auto* pid=store.process_id(tid);owners.insert(pid?*pid:tid);
                }
                application_tid=chosen&&(full||owners.size()==1)?chosen:0;
                application_selection=found->second;application_selection["method"]="explicit_application";
                application_selection["selected_thread_id"]=application_tid>0?Value(application_tid):Value();
                if(application_tid>0) {
                    auto temporal=relevant_fence_frames(frame_refs[*source],window_index,start,end,period,platform,control,application_tid,history,history_rank);
                    admitted_truncated=temporal.truncated;admitted_frames=std::move(temporal.frames);
                }
                // An application preference only narrows a window when it has
                // analyzable frames. Otherwise use the same bounded candidates
                // and ranking as a request without an application preference.
                if(admitted_frames.empty()) {
                    default_application=true;
                    auto temporal=relevant_fence_frames(frame_refs[*source],window_index,start,end,period,platform,control,{},history,history_rank);
                    admitted_truncated=temporal.truncated;admitted_frames=std::move(temporal.frames);
                    application_selection=window_application_selection(store,admitted_frames,start,end,window_index,control);
                    application_tid=application_selection.at("selected_thread_id").integer();
                }
            } else {
                application_selection=window_application_selection(store,admitted_frames,start,end,window_index,control);
                application_tid=application_selection.at("selected_thread_id").integer();
            }
            admitted_frames.erase(std::remove_if(admitted_frames.begin(),admitted_frames.end(),
                [&](const auto* frame){return frame->tid!=application_tid;}),admitted_frames.end());
        } else if(explicit_thread) {
            application_tid=explicit_tid;
            application_selection=Object{{"method","explicit_thread"},{"selected_thread_id",application_tid}};
        }
    }
    Value fence_match;
    if((kind=="fence-gap"||kind=="fence-window")&&content_indices&&object(row)) {
        const auto source=source_by_identity(sources,row);const auto source_lease=source?sources.acquire(*source):SourceLease();I start=0,end=0;
        if(source&&sources.acquire(*source).store&&get_time(row,"start_ns","start_us","start_ms",start)&&
           get_time(row,"end_ns","end_us","end_ms",end)&&end>start) {
            auto& index=(*content_indices)[*source];if(!index)index=std::make_shared<perfsage::unit::ContentPathIndex>(*sources.acquire(*source).store,control);
            const auto platform=normalize_platform(sources.entries.at(*source).descriptor,row);Array frames;
            const I preview_row=row.at("row").integer(-1);
            auto& preview_seeds=plan.window_preview_seeds[{*source,preview_row}];preview_seeds={};
            for(const auto* admitted:admitted_frames) {
                const auto& frame=*admitted;
                frames.emplace_back(Object{{"thread_id",frame.tid},{"start_ns",frame.start},{"end_ns",frame.end},
                    {"frame_identity",frame.identity},{"name",frame.name},{"frame_index",I(frame.row)}});
                if(frame.end>start&&frame.source_call>=0&&preview_row>=0) {
                    if(preview_seeds.application_frames.size()<80) {
                        preview_seeds.application_frames.push_back({*source,frame.tid,frame.identity,frame.source_call,
                            frame.start,frame.end,-1,-1,std::uint8_t(frame.platform=="aosp"?1:2)});
                        preview_seeds.calls_by_thread[frame.tid].push_back(frame.source_call);
                        preview_seeds.roles_by_thread[frame.tid]="main";
                    } else preview_seeds.frames_truncated=true;
                }
            }
            fence_match=index->match_fence_window(Value(frames),start,end,platform=="harmony"||platform=="openharmony",control);
            // M2 diagnose: append read-only facts for this window. off is a true
            // no-op; the ledger borrows the cached content and buffer indexes and
            // never rescans. One ledger per source+window: later windows must
            // not overwrite it.
            if(ledger_mode=="diagnose"&&!fence_match.null()&&buffer_indices&&ledger_frames&&signal_facts) {
                const auto& entry=sources.acquire(*source);
                auto& buffer=(*buffer_indices)[*source];
                if(!buffer)buffer=std::make_shared<perfsage::unit::BufferDependencyIndex>(*entry.store,
                    control,entry.descriptor.at("source_id").text());
                auto& frames=(*ledger_frames)[*source];
                if(!frames)frames=std::make_shared<perfsage::unit::FramePresentationIndex>(*entry.store,control);
                auto& signals=(*signal_facts)[*source];
                if(!signals)signals=perfsage::unit::load_present_signals(*entry.store,control);
                plan.presentation_ledgers.push(perfsage::unit::build_presentation_ledger(fence_match,*index,
                    *buffer,*frames,*entry.store,*signals,row,*source,entry.descriptor,start,end,policy,control));
            }
        }
    }
    const bool bounded_fence=!fence_match.null()&&text(fence_match.at("status"))!="unavailable";
    const bool matched_fence_pipeline=bounded_fence&&!fence_match.at("paths").items().empty();
    const bool startup_window=kind=="startup"&&object(row)&&integer(row.at("row"))&&!row.at("start_ms").null();
    I window_start=0,window_end=0;
    if(startup_window&&discovered_startups&&get_time(row,"start_ns","start_us","start_ms",window_start)&&
       get_time(row,"end_ns","end_us","end_ms",window_end)&&window_start>=0&&window_end>window_start) {
        const auto source=source_by_identity(sources,row);const auto source_lease=source?sources.acquire(*source):SourceLease();
        std::vector<const ScopeDescriptor*> candidates;
        auto application=text(row.at("application_name"));
        auto lower=[](std::string value){std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return char(std::tolower(c));});return value;};
        application=lower(application);
        const auto requested=text(policy.at("application_name"));
        if(!requested.empty()&&(requested_application_key(application)==requested_application_key(requested)||
           application=="自动识别"||application=="自动识别应用"))application.clear();
        const auto collect=[&](bool preferred,bool overlap) {
            if(!source)return;
            for(const auto& candidate:discovered_startups->scopes) {
                if(candidate.source_index!=*source)continue;
                const auto& observation=candidate.observation;
                const I activation=!observation.at("activation_ns").null()?observation.at("activation_ns").integer():
                    !observation.at("lifecycle_seed_ns").null()?observation.at("lifecycle_seed_ns").integer():candidate.start_ns;
                if(overlap?(candidate.end_ns<=window_start||candidate.start_ns>=window_end):
                   (activation<window_start||activation>=window_end))continue;
                const auto name=text(observation.at("application_name"));
                if(preferred?!requested_application_name(name,requested)&&
                        !requested_application_thread(*sources.acquire(*source).store,candidate.tid,requested):
                    !application.empty()&&lower(name).find(application)==std::string::npos)continue;
                candidates.push_back(&candidate);
            }
        };
        if(!requested.empty()) {
            collect(true,false);
            if(candidates.empty())collect(true,true);
            if(candidates.size()!=1)candidates.clear();
        }
        if(candidates.empty())collect(false,false);
        perfsage::unit::ScopePlan window_candidates;
        // A clipped window can start after lifecycle activation. Keep the
        // already associated startup when its owned interval still overlaps.
        if(candidates.empty())collect(false,true);
        if(candidates.empty()&&source&&sources.acquire(*source).store&&window_indices) {
            window_startup_candidates(window_candidates,sources,*source,row,frame_refs[*source],policy,control,*window_indices);
            for(const auto& candidate:window_candidates.scopes)candidates.push_back(&candidate);
        }
        Value resolution=Object{{"status",candidates.size()==1?"matched":"application_unresolved"},
            {"candidate_count",static_cast<I>(candidates.size())},{"reason",candidates.empty()?
                "no_owned_application_startup_in_window":candidates.size()>1?"ambiguous_startups_in_window":"unique_owned_startup"}};
        if(candidates.size()==1) {
            auto scope=*candidates.front();scope.ordinal=plan.scopes.size();
            scope.start_ns=window_start;scope.end_ns=window_end;
            std::set<I> owned_threads{scope.tid};
            if(const auto* tids=array(scope.observation.at("owned_render_thread_ids")))
                for(const auto& tid:*tids)if(const auto* value=integer(tid))owned_threads.insert(*value);
            scope.frame_links.clear();
            for(const auto& frame:frame_refs[*source])if(owned_threads.count(frame.tid)&&
                frame.start<scope.end_ns&&frame.end>scope.start_ns)
                scope.frame_links.push_back({frame.tid,frame.identity,frame.start,frame.end,"owned_startup_window_overlap"});
            scope.observation["window"]=row;scope.observation["start_ns"]=scope.start_ns;scope.observation["end_ns"]=window_end;
            scope.observation["start_evidence"]="external_Excel_interval_start";
            scope.observation["observation_end_evidence"]="user_window_end";
            if(scope.observation.at("first_frame_ns").integer(-1)>window_end) {
                scope.observation["first_frame_ns"]=Value();
                scope.observation["first_frame_endpoint"]=Object{{"status","not_observed"},{"reason","outside_user_window"},{"presentation_claim",false}};
            }
            resolution["scope_ordinal"]=static_cast<I>(scope.ordinal);resolution["source_index"]=static_cast<I>(*source);
            plan.scopes.push_back(std::move(scope));
        }
        plan.external_frame_resolution.push(std::move(resolution));
    } else add_explicit_row_impl(plan,sources,row,frame_refs,policy,kind,control,
        application_selection.null()?std::optional<I>{}:std::optional<I>{application_tid},fence_match,
        kind=="fence-gap"||kind=="fence-window"?&admitted_frames:nullptr);
    if(!object(row))return;
    // Keep the frozen input row separate from derived frame decisions and
    // observation/query identities, including explicit-thread windows.
    for(std::size_t i=begin;i<plan.scopes.size();++i)
        if(plan.scopes[i].observation.at("window").null())plan.scopes[i].observation["window"]=row;
    for(std::size_t i=resolutions;i<plan.external_frame_resolution.items().size();++i) {
        auto& resolution=plan.external_frame_resolution.items()[i];
        resolution["window"]=row;resolution["observation"]=row;
        if(!row.at("row").null())resolution["row"]=row.at("row");
    }
    for(std::size_t i=qualities;i<plan.fence_quality.items().size();++i) {
        auto& quality=plan.fence_quality.items()[i];quality["window"]=row;
        if(!row.at("row").null())quality["row"]=row.at("row");
    }
    if(kind!="fence-gap"&&kind!="fence-window")return;
    const auto source=source_by_identity(sources,row);const auto source_lease=source?sources.acquire(*source):SourceLease();if(!source||!sources.acquire(*source).store)return;
    I start=0,end=0;if(!get_time(row,"start_ns","start_us","start_ms",start)||
        !get_time(row,"end_ns","end_us","end_ms",end)||end<=start)return;
    const auto store_lease=sources.acquire(*source);const auto& store=*store_lease.store;
    const auto platform=normalize_platform(sources.entries.at(*source).descriptor,row);
    const auto threshold=threshold_from_rate(row,policy.at("jank_detection"),platform=="harmony"||platform=="openharmony");
    Array content_paths;Value content_link_diagnostics;
    if(bounded_fence)content_paths=fence_match.at("paths").items();
    std::set<I> confirmed_application_pids;
    if(application_tid>0)if(const auto* pid=store.process_id(application_tid);pid&&*pid>0)
        confirmed_application_pids.insert(*pid);
    for(std::size_t i=begin;i<plan.scopes.size();++i)
        if(plan.scopes[i].source_index==*source)
            if(const auto* pid=store.process_id(plan.scopes[i].tid);pid&&*pid>0)confirmed_application_pids.insert(*pid);
    if(content_indices&&!bounded_fence) {
        auto& index=(*content_indices)[*source];
        if(!index)index=std::make_shared<perfsage::unit::ContentPathIndex>(store,control);
        const I lookback=3*refresh_period_ns(row,policy.at("jank_detection"));
        const auto application_filter=default_application?text(row.at("application_name")):std::string();
        for(const auto& producer:index->reverse_fence(start,end,lookback,application_filter,control,&content_link_diagnostics,confirmed_application_pids)) {
            // No frame candidate is not a conflicting application selection.
            // reverse_fence has already verified the requested recorded package
            // and the producer's Binder/queue/sequence/cycle ownership chain.
            const bool content_only_selection=application_tid<=0&&!application_filter.empty()&&
                text(application_selection.at("reason"))=="no_frame_candidate";
            if(!application_selection.null()&&!content_only_selection&&
               (application_tid<=0||!confirmed_application_pids.count(producer.pid)))continue;
            content_paths.push_back(producer.evidence);
            const bool main=producer.application_tid>0;
            if(main&&std::none_of(admitted_frames.begin(),admitted_frames.end(),[&](const auto* frame){
                return frame->tid==producer.application_tid&&frame->start==producer.application_start_ns&&
                    frame->end==producer.application_end_ns;
            })) {content_paths.pop_back();continue;}
            const I tid=main?producer.application_tid:producer.tid;
            const I a=main?producer.application_start_ns:producer.start_ns;
            const I b=main?producer.application_end_ns:producer.end_ns;
            auto existing=std::find_if(plan.scopes.begin()+static_cast<std::ptrdiff_t>(begin),plan.scopes.end(),
                [&](const auto& scope){return scope.tid==tid&&scope.start_ns==a&&scope.end_ns==b;});
            if(existing!=plan.scopes.end()) {
                if(existing->observation.at("content_paths").null())existing->observation["content_paths"]=Array{};
                existing->observation["content_paths"].push(producer.evidence);
                if(main&&existing->purpose=="fence_window_fallback_frame")
                    existing->purpose="fence_application_frame";
            } else {
                Value observation=Object{{"window",row},{"content_paths",Array{producer.evidence}},
                    {"frame_scope",range_record(a,b,"resolved","buffer_producer_reverse")}};
                add_scope(plan,*source,tid,a,b,observation,main?"fence_application_frame":"fence_content_producer",frame_refs[*source]);
            }
        }
        if(!content_paths.empty())plan.external_frame_resolution.push(Object{{"status","buffer_producers_resolved"},
            {"source_index",I(*source)},{"content_paths",Value(content_paths)}});
    }
    const bool content_frame_linked=std::any_of(plan.scopes.begin()+static_cast<std::ptrdiff_t>(begin),plan.scopes.end(),
        [](const auto& scope){const auto* paths=array(scope.observation.at("content_paths"));
            return scope.purpose=="fence_application_frame"&&paths&&!paths->empty()&&!scope.frame_links.empty();});
    // Proven content paths upgrade the same frame only; independently
    // observed temporal frames remain candidates for the main selector.
    std::vector<I> columns;Array frames;
    // This observation uses the source-owned directory, before scope/Fence
    // selection. Display caps and selected candidate arrays cannot prove absence.
    const auto drawing_field=[](const Value& parent,const std::string& key)->const Value& {
        static const Value missing;
        const auto* fields=object(parent);if(!fields)return missing;
        const auto found=fields->find(key);return found==fields->end()?missing:found->second;
    };
    const auto& family=drawing_field(drawing_field(drawing_field(store.metadata,"fact_family_coverage"),"families"),"functions");
    const auto* complete=std::get_if<bool>(&drawing_field(family,"complete").data);
    const Value missing_directory;
    const auto& directory_scan=drawing_field(drawing_field(plan.frames?plan.frames->diagnostics:missing_directory,
        "source_frame_completeness"),std::to_string(*source));
    const auto* scanned=std::get_if<bool>(&drawing_field(directory_scan,"scan_complete").data);
    const auto* main_process=application_tid>0?store.process_id(application_tid):nullptr;
    const auto source_id=text(sources.entries.at(*source).descriptor.at("source_id"));
    bool drawing_complete=(kind=="fence-gap"||kind=="fence-window")&&application_tid>0&&
        main_process&&*main_process>0&&!source_id.empty()&&
        (text(row.at("source_id")).empty()||text(row.at("source_id"))==source_id)&&
        complete&&*complete&&(text(drawing_field(family,"status"))=="available"||
            text(drawing_field(family,"status"))=="available_empty")&&scanned&&*scanned&&
        drawing_field(family,"coverage_start_ns").integer(-1)>=0&&drawing_field(family,"coverage_start_ns").integer(-1)<=start&&
        drawing_field(family,"coverage_end_ns").integer(-1)>=end&&
        drawing_field(drawing_field(directory_scan,"incomplete_threads"),std::to_string(application_tid)).null();
    I drawing_cursor=start,drawing_gap_start=start,drawing_gap_end=start,drawing_frame_count=0,drawing_scanned_count=0;
    const FrameRef* drawing_cursor_frame=nullptr;const FrameRef* drawing_left=nullptr;const FrameRef* drawing_right=nullptr;
    const auto record_gap=[&](I a,I b,const FrameRef* right=nullptr) {
        if(b-a>drawing_gap_end-drawing_gap_start) {
            drawing_gap_start=a;drawing_gap_end=b;drawing_left=drawing_cursor_frame;drawing_right=right;
        }
    };
    std::set<std::tuple<I,I,I>> selected,admitted_keys;
    for(const auto* frame:admitted_frames)admitted_keys.emplace(frame->tid,frame->start,frame->end);
    for(std::size_t i=begin;i<plan.scopes.size();++i)for(const auto& link:plan.scopes[i].frame_links)
        if(admitted_keys.count({link.tid,link.start_ns,link.end_ns}))selected.emplace(link.tid,link.start_ns,link.end_ns);
    // collect_frames stable-sorts by (start,tid,end,source_call). Any selected
    // main-thread subsequence therefore has nondecreasing original start times.
    for(const auto& frame:frame_refs[*source]) {
        if((drawing_scanned_count++&1023)==0)check_cancelled(control);
        if(drawing_complete&&frame.tid==application_tid&&frame.start<end&&frame.end>start&&
                ((frame.platform=="aosp"&&aosp_platform(platform))||(frame.platform=="harmony"&&harmony_platform(platform)))) {
            if(frame.process!=*main_process||frame.identity<0) drawing_complete=false;
            else {
                ++drawing_frame_count;
                const I a=std::max(start,frame.start),b=std::min(end,frame.end);
                record_gap(drawing_cursor,a,&frame);
                if(b>drawing_cursor){drawing_cursor=b;drawing_cursor_frame=&frame;}
            }
        }
        if(!selected.count({frame.tid,frame.start,frame.end}))continue;
        const I overlap=std::max<I>(0,std::min(end,frame.end)-std::max(start,frame.start));
        columns.insert(columns.end(),{frame.tid,frame.start,frame.end,frame.end<=start?1:0,1,overlap});
        const auto* name=store.thread_name(frame.tid);
        I process=frame.process;
        if(frame.source_call>=0&&std::uint64_t(frame.source_call)<store.function_rows(frame.tid).size()) {
            const auto owner=store.function_rows(frame.tid)[std::size_t(frame.source_call)].pid;
            if(owner>0)process=owner;
        }
        frames.emplace_back(Object{{"thread_id",frame.tid},{"thread_name",name?Value(*name):Value()},
            {"process_id",process>0?Value(process):Value()},{"platform",frame.platform},
            {"start_ns",frame.start},{"end_ns",frame.end},{"duration_ns",frame.end-frame.start},
            {"frame_identity",frame.identity},{"name",frame.name},{"marker_complete",true},
            {"relation",frame.end<=start?"prior":"overlap"},{"overlap_ns",overlap}});
    }
    Array pipeline_paths=content_paths;Value fence_pipeline;
    const bool harmony=platform=="harmony"||platform=="openharmony";
    if(bounded_fence)fence_pipeline=Object{{"status",fence_match.at("status")},
        {"application_association",matched_fence_pipeline?"fence_frame_pipeline":"unresolved"},{"boundary",fence_match.at("boundary")},{"gaps",fence_match.at("gaps")}};
    if(content_indices&&!bounded_fence) {
        auto& index=(*content_indices)[*source];
        if(!index)index=std::make_shared<perfsage::unit::ContentPathIndex>(store,control);
        const I lookback=3*refresh_period_ns(row,policy.at("jank_detection"));
        fence_pipeline=index->fence_stages(start,end,lookback,harmony,control);
        if(!harmony) {
            const auto requests=index->request_vsync_paths(std::max<I>(0,start-lookback),end,control);
            for(const auto& path:requests.items())pipeline_paths.push_back(path);
        }
        if(harmony&&harmony_indices&&!frames.empty()) {
            auto cached=harmony_indices->find(*source);
            if(cached==harmony_indices->end())cached=harmony_indices->emplace(*source,
                harmony_frame_details(store,frame_refs[*source],0,control)).first;
            for(const auto& frame:frame_refs[*source]) {
                if(!selected.count({frame.tid,frame.start,frame.end}))continue;
                const auto detail=cached->second.find({frame.tid,std::size_t(frame.source_call)});
                if(detail==cached->second.end())continue;
                bool linked=false;
                for(const auto& association:detail->second.transaction_associations)
                    for(const auto& stage:fence_pipeline.at("stages").items()) {
                        if(text(stage.at("role"))!="rs_main"||text(association.at("selection_status"))!="ordered_selection_observed")continue;
                        linked|=association.at("rs_thread_id").integer(-1)==stage.at("thread_id").integer()&&
                            association.at("rs_command_start_ns").integer(-1)>=stage.at("start_ns").integer()&&
                            association.at("rs_command_end_ns").integer(-1)<=stage.at("end_ns").integer();
                    }
                if(linked) {
                    fence_pipeline["application_association"]="transaction_selection_in_rs_cycle";
                    pipeline_paths.emplace_back(Object{{"association","rs_transaction_cycle"},
                    {"application_frame",Object{{"thread_id",frame.tid},{"start_ns",frame.start},{"end_ns",frame.end}}},
                    {"pipeline_stages",fence_pipeline.at("stages")},{"presentation_claim",false}});
                }
            }
        }
        if(!harmony&&content_frame_linked)fence_pipeline["application_association"]="buffer_queue_sequence_cycle_batch";
    }
    Array pre_frame_scopes;I pre_frame_selected=-1;
    if(submission_indices&&!frames.empty()) {
        auto& index=(*submission_indices)[*source];
        if(!index)index=std::make_shared<perfsage::unit::WindowSubmissionIndex>(store,control);
        for(const auto& frame:frames) {
            check_cancelled(control);
            auto assessment=index->pre_frame_scope(frame,control);
            const I a=frame.at("start_ns").integer(),b=frame.at("end_ns").integer();
            const I left=assessment.at("included_start_ns").integer();
            // Admission uses observed work, not unknown or unattributed Sleep.
            // Investigation uses one real enclosing interval for this frame.
            const I active=assessment.at("pre_frame_included_ns").integer();
            const I measured_start=a-active;I bounds[]={measured_start,a,b,threshold,0,measured_start},admission[4]={};
            if(perfsage_busy_frame_scope(bounds,&active,1,nullptr,0,admission))
                throw std::runtime_error("native pre-frame admission rejected scope");
            const auto& gaps=assessment.at("coverage_gaps").items();
            const bool unclosed=std::any_of(gaps.begin(),gaps.end(),[](const Value& gap){return gap.text()=="previous_frame_unclosed";});
            const bool promoted=!unclosed&&(admission[0]||
                (b-a>threshold&&active>0&&!assessment.at("previous_frame").null()))&&
                frame.at("overlap_ns").integer()>0;
            assessment["frame"]=frame;assessment["promoted"]=promoted;
            if(promoted&&(pre_frame_selected<0||b-left>
                    pre_frame_scopes[std::size_t(pre_frame_selected)].at("combined_duration_ns").integer()))
                pre_frame_selected=I(pre_frame_scopes.size());
            pre_frame_scopes.push_back(std::move(assessment));
        }
    }
    I indices[4]={-1,-1,-1,-1};
    if(perfsage_select_application_window(columns.data(),frames.size(),start,end,threshold,indices))
        throw std::runtime_error("native application window selector rejected frame directory");
    if(indices[0]<0&&pre_frame_selected>=0)indices[0]=pre_frame_selected;
    // Keep main-frame priority; a single long linked render/composition task
    // also admits the owning frame. A sum of short stages is not a long task.
    Value pipeline_selection;perfsage::unit::FramePipelineWork selected_pipeline;
    std::vector<perfsage::unit::FramePipelineWork> costs;
    if(submission_indices&&!frames.empty()) {
        auto& index=(*submission_indices)[*source];
        if(!index)index=std::make_shared<perfsage::unit::WindowSubmissionIndex>(store,control);
        costs.reserve(frames.size());
        for(const auto& frame:frames)costs.push_back(index->pipeline_work(frame,Value(pipeline_paths),control));
    }
    const auto same_frame=[](const Value& left,const Value& right) {
        return object(left)&&object(right)&&left.at("thread_id").integer(-1)>0&&
            left.at("thread_id").integer(-1)==right.at("thread_id").integer(-2)&&
            left.at("start_ns").integer(-1)==right.at("start_ns").integer(-2)&&
            left.at("end_ns").integer(-1)==right.at("end_ns").integer(-2);
    };
    const auto pipeline_role=[&](const Value& frame,const perfsage::unit::ThreadRange& range) {
        std::string role=range.tid==frame.at("thread_id").integer(-1)?"application":"render";bool composition=false;
        for(const auto& path:pipeline_paths) {
            if(!same_frame(path.at("application_frame"),frame))continue;
            if(const auto* stages=array(path.at("pipeline_stages")))for(const auto& stage:*stages)
                if(stage.at("thread_id").integer(-1)==range.tid&&!text(stage.at("role")).empty()) {
                    role=text(stage.at("role"));
                    composition|=role=="composition"||role=="aosp_composition"||role=="rs_composition"||role=="commit";
                }
            // The existing proven role identity, including commit nested in
            // composition, owns this thread. Never infer it from a name.
            for(const auto* field:{"composition","commit"})
                if(object(path.at(field))&&path.at(field).at("thread_id").integer(-1)==range.tid)composition=true;
        }
        return composition?std::string("composition"):role;
    };
    const auto comp_role=[](const std::string& role) {
        return role=="composition"||role=="aosp_composition"||role=="rs_composition"||role=="commit";
    };
    const auto render_role=[](const std::string& role) {
        return role=="render"||role=="render_thread"||role=="rs_render";
    };
    // Compare only one exact parent frame's linked wall ranges. Cache lazily
    // so short/context-only compositions do not add work to the common path.
    struct FrameWallCost {
        bool computed=false,valid=true;
        std::map<I,I> threads;
        I render_max=0;
    };
    std::vector<FrameWallCost> frame_wall(costs.size());
    const auto composition_is_longest=[&](std::size_t index,I tid) {
        if(index>=costs.size()||index>=frames.size())return false;
        auto& wall=frame_wall[index];const auto& frame=frames[index];
        if(!wall.computed) {
            wall.computed=true;
            // pipeline_work has already unioned nested/overlapping intervals
            // on each physical thread; never add nested commit twice.
            for(const auto& range:costs[index].ranges) {
                check_cancelled(control);
                if(range.tid<=0||range.start_ns<0||range.end_ns<=range.start_ns){wall.valid=false;break;}
                const I duration=range.end_ns-range.start_ns;
                auto& total=wall.threads[range.tid];
                if(duration>(std::numeric_limits<I>::max)()-total){wall.valid=false;break;}
                total+=duration;
            }
            if(wall.valid)for(const auto& range:costs[index].ranges) {
                check_cancelled(control);
                const auto role=pipeline_role(frame,range);
                bool renderer=render_role(role);
                // A dual-role physical thread must retain its render comparator.
                for(const auto& path:pipeline_paths)if(same_frame(path.at("application_frame"),frame)) {
                    if(object(path.at("render"))&&path.at("render").at("thread_id").integer(-1)==range.tid)renderer=true;
                    if(const auto* stages=array(path.at("pipeline_stages")))for(const auto& stage:*stages) {
                        const auto saved_role=text(stage.at("role"));
                        if(stage.at("thread_id").integer(-1)==range.tid&&
                            render_role(saved_role))renderer=true;
                    }
                }
                if(renderer)wall.render_max=std::max(wall.render_max,wall.threads.at(range.tid));
            }
        }
        const I a=frame.at("start_ns").integer(-1),b=frame.at("end_ns").integer(-1);
        const auto found=wall.threads.find(tid);
        return wall.valid&&a>=0&&b>a&&found!=wall.threads.end()&&
            found->second>b-a&&found->second>wall.render_max;
    };
    const auto admit_pipeline_stage=[&](const std::string& role,const Value& parent,I tid) {
        if(!comp_role(role))return true;
        if(indices[0]<0||std::size_t(indices[0])>=frames.size())return false;
        return same_frame(parent,frames[std::size_t(indices[0])])&&
            composition_is_longest(std::size_t(indices[0]),tid);
    };
    bool stage_promoted=false;
    I selected_stage_duration=0,selected_stage_threshold=threshold;
    const I composition_threshold=threshold_from_rate(row,policy.at("jank_detection"),true);
    if(indices[0]<0) {
        std::tuple<bool,I,I,I> best{false,-1,-1,-1};
        for(std::size_t i=0;i<costs.size();++i)for(const auto& range:costs[i].ranges) {
            check_cancelled(control);
            const auto role=pipeline_role(frames[i],range);
            if(!render_role(role)&&!comp_role(role))continue;
            // Preserve real complete bounds, including equality at window end.
            // A neighbouring or unfinished stage cannot classify this window.
            if(range.start_ns>=end||range.end_ns<=start||range.end_ns>end)continue;
            const I duration=range.end_ns-range.start_ns;
            const bool composition=comp_role(role);
            const I stage_threshold=composition?composition_threshold:threshold;
            if(duration<=stage_threshold||(composition&&!composition_is_longest(i,range.tid)))continue;
            const auto key=std::make_tuple(columns[i*6+3]==0,columns[i*6+5],duration,range.end_ns);
            if(!stage_promoted||key>best) {
                best=key;indices[0]=I(i);selected_stage_duration=duration;
                selected_stage_threshold=stage_threshold;stage_promoted=true;
            }
        }
        if(stage_promoted)for(std::size_t i=0;i<frames.size();++i) {
            const auto* r=columns.data()+i*6;const auto* q=columns.data()+indices[0]*6;
            if(r[0]!=q[0]||!r[4]||r[2]>q[1])continue;
            if(indices[3]<0||std::make_pair(r[1],r[2])>
                    std::make_pair(columns[indices[3]*6+1],columns[indices[3]*6+2]))indices[3]=I(i);
        }
    }
    std::set<std::tuple<I,I,I>> associated_frames;
    if(matched_fence_pipeline)for(const auto& path:fence_match.at("paths").items()) {
        const auto& app=path.at("application_frame");
        associated_frames.emplace(app.at("thread_id").integer(),app.at("start_ns").integer(),app.at("end_ns").integer());
    }
    std::set<std::tuple<I,I,I>> content_associated_frames;
    if(content_frame_linked)for(std::size_t i=begin;i<plan.scopes.size();++i) {
        const auto& scope=plan.scopes[i];const auto* paths=array(scope.observation.at("content_paths"));
        if(scope.source_index!=*source||scope.purpose!="fence_application_frame"||!paths||paths->empty())continue;
        for(const auto& link:scope.frame_links)
            content_associated_frames.emplace(link.tid,link.start_ns,link.end_ns);
    }
    const auto has_content_association=[&](const Value& frame) {
        return content_associated_frames.count({frame.at("thread_id").integer(),frame.at("start_ns").integer(),
            frame.at("end_ns").integer()})!=0;
    };
    const auto has_frame_pipeline=[&](const Value& frame) {
        return associated_frames.count({frame.at("thread_id").integer(),frame.at("start_ns").integer(),
            frame.at("end_ns").integer()})!=0;
    };
    if(indices[0]>=0&&std::size_t(indices[0])<costs.size()&&
            (stage_promoted||has_frame_pipeline(frames[std::size_t(indices[0])]))) {
        selected_pipeline=costs[std::size_t(indices[0])];
        pipeline_selection=Object{{"basis",stage_promoted?"pipeline_stage_duration":"matched_frame_pipeline"},{"duration_ns",selected_pipeline.duration_ns},
            {"stage_mask",I(selected_pipeline.stages)},{"threshold_ns",stage_promoted?selected_stage_threshold:threshold},{"accounting","stage_wall_interval_union"},{"presentation_claim",false}};
        if(stage_promoted)pipeline_selection["trigger_duration_ns"]=selected_stage_duration;
    }
    const bool selected_pipeline_association=indices[0]>=0?
        has_frame_pipeline(frames[std::size_t(indices[0])]):
        !frames.empty()&&std::all_of(frames.begin(),frames.end(),has_frame_pipeline);
    const bool selected_content_association=indices[0]>=0?
        has_content_association(frames[std::size_t(indices[0])]):
        !frames.empty()&&std::all_of(frames.begin(),frames.end(),has_content_association);
    if(!selected_content_association&&text(application_field(fence_pipeline,"application_association"))=="buffer_queue_sequence_cycle_batch")
        fence_pipeline["application_association"]="unresolved";
    const bool pre_frame_promoted=indices[0]>=0&&std::size_t(indices[0])<pre_frame_scopes.size()&&
        std::get<bool>(pre_frame_scopes[std::size_t(indices[0])].at("promoted").data);
    Value decision=Object{{"kind",frames.empty()?(content_paths.empty()?"no_frame":"content_producer"):indices[0]>=0?"long_frame":"short_frames"},
        {"representative",Value()},{"threshold_ns",threshold},{"candidate_frames",Value(frames)},
        {"refresh_period_ns",refresh_period_ns(row,policy.at("jank_detection"))},
        {"frame_search_status",frames.empty()?"not_found":"found"},
        {"frame_search_source",selected_content_association?"buffer_producer_reverse":
            qualities<plan.fence_quality.items().size()?
                text(plan.fence_quality.items()[qualities].at("selection_method")):"explicit_thread_window"}};
    decision["frame_platform"]=platform;
    const auto& platform_detection=sources.entries[*source].descriptor.at("application_platform_detection");
    if(!platform_detection.null())decision["application_environment"]=platform=="harmony"?Value("harmony"):
        platform_detection.at("android_application_environment");
    decision["pre_frame_scopes"]=pre_frame_scopes;
    if(indices[0]>=0&&std::size_t(indices[0])<pre_frame_scopes.size())
        decision["pre_frame_scope"]=pre_frame_scopes[std::size_t(indices[0])];
    else if(!pre_frame_scopes.empty())decision["pre_frame_scope"]=pre_frame_scopes.back();
    decision["candidate_frames_truncated"]=admitted_truncated;
    if(!application_selection.null())decision["application_selection"]=application_selection;
    record_gap(drawing_cursor,end);
    drawing_complete=drawing_complete&&drawing_frame_count>0;
    const auto drawing_ref=[&](const FrameRef* frame)->Value {
        if(!drawing_complete||!frame)return Value();
        return Object{{"source_id",source_id},{"thread_id",frame->tid},{"frame_identity",frame->identity},
            {"source_call_index",frame->source_call},{"refkind","store_function_index"},
            {"start_ns",frame->start},{"end_ns",frame->end}};
    };
    decision["application_drawing_observation"]=Object{
        {"schema","window-application-drawing/1"},{"status",drawing_complete?"observed":"insufficient"},
        {"complete",drawing_complete},{"basis","complete_source_main_frame_directory_interval_union"},
        {"source_id",source_id},{"thread_id",application_tid},{"process_id",main_process?Value(*main_process):Value()},
        {"start_ns",start},{"end_ns",end},{"threshold_ns",threshold},
        {"frame_count",drawing_frame_count},{"directory_rows_visited",drawing_scanned_count},
        {"function_coverage",Object{{"status",drawing_field(family,"status")},
            {"complete",complete?Value(*complete):Value()},
            {"start_ns",drawing_field(family,"coverage_start_ns")},{"end_ns",drawing_field(family,"coverage_end_ns")}}},
        {"left_frame_ref",drawing_ref(drawing_left)},{"right_frame_ref",drawing_ref(drawing_right)},
        {"max_gap_start_ns",drawing_complete?Value(drawing_gap_start):Value()},
        {"max_gap_end_ns",drawing_complete?Value(drawing_gap_end):Value()},
        {"max_gap_ns",drawing_complete?Value(drawing_gap_end-drawing_gap_start):Value()},
        {"causal_claim",false},{"presentation_claim",false}};
    const bool time_fallback=text(decision.at("frame_search_source"))=="fixed_lookback"&&
        !selected_pipeline_association;
    decision["matching_method"]=time_fallback?"time_window":selected_content_association?"buffer_association":
        text(decision.at("frame_search_source"))=="fence_reverse"?"fence_association":"explicit_thread_window";
    decision["time_fallback_used"]=time_fallback;
    if(bounded_fence) {
        if(selected_pipeline_association) {
            decision["frame_search_source"]="fence_frame_pipeline";decision["matching_method"]="fence_frame_pipeline";
        }
        decision["analysis_scope_policy"]="matched_frame_bounds_only";decision["fence_boundary"]=fence_match.at("boundary");
        decision["frame_match_paths"]=fence_match.at("paths");
    }
    if(!pipeline_selection.null())decision["pipeline_selection"]=pipeline_selection;
    if(time_fallback) {
        decision["association_status"]="unresolved";
        decision["fallback_reason"]=plan.fence_quality.items()[qualities].at("application_match_proof").at("reason");
        decision["matching_note"]="未命中可分析的应用帧关联，按时间窗口（含前三个刷新周期）回退找帧；时间匹配不证明 Fence 到应用的因果关系或实际送显。";
    }
    if(indices[0]>=0) {
        const auto& frame=frames.at(static_cast<std::size_t>(indices[0]));
        const I left=indices[3]>=0?frames.at(static_cast<std::size_t>(indices[3])).at("end_ns").integer():frame.at("start_ns").integer();
        decision["representative"]=frame;decision["basis"]=stage_promoted?"pipeline_stage_duration":"frame_duration";
        decision["interval"]=Object{{"start_ns",frame.at("start_ns")},{"end_ns",frame.at("end_ns")},
            {"interval_ns",frame.at("end_ns").integer()-frame.at("start_ns").integer()}};
        decision["analysis_interval"]=Object{{"start_ns",left},{"end_ns",frame.at("end_ns")},
            {"interval_ns",frame.at("end_ns").integer()-left},
            {"basis",indices[3]>=0?"previous_frame_end_to_current_frame_end":"frame_duration"}};
        if(pre_frame_promoted) {
            const I included=decision.at("pre_frame_scope").at("included_start_ns").integer();
            decision["basis"]="frame_interval";decision["gap_scope"]=true;
            decision["drawing_duration_ns"]=frame.at("duration_ns");
            decision["analysis_interval"]=Object{{"start_ns",included},{"end_ns",frame.at("end_ns")},
                {"interval_ns",frame.at("end_ns").integer()-included},{"basis","observed_frame_work"}};
        }
        if(!pipeline_selection.null()) {
            // Keep the original main-frame identity/display bounds. Add only
            // proven stage work not already enclosed by the main scope so a
            // long renderer tail reaches the common root engine in full.
            Array ranges;
            for(const auto& range:selected_pipeline.ranges) {
                ranges.emplace_back(Object{{"thread_id",range.tid},{"start_ns",range.start_ns},{"end_ns",range.end_ns}});
                bool composition_stage=false;
                for(const auto& path:content_paths) {
                    const auto& app=path.at("application_frame");
                    if(!object(app)||text(path.at("association"))!="binder_queue_sequence_cycle_batch"||
                        app.at("thread_id").integer(-1)!=frame.at("thread_id").integer()||
                        app.at("start_ns").integer(-1)!=frame.at("start_ns").integer()||
                        app.at("end_ns").integer(-1)!=frame.at("end_ns").integer())continue;
                    for(const auto* role:{"composition","commit"}) {
                        const auto& point=path.at(role);
                        if(object(point))composition_stage|=point.at("thread_id").integer(-1)==range.tid;
                    }
                }
                const auto role=pipeline_role(frame,range);
                if(!admit_pipeline_stage(role,frame,range.tid))continue;
                if(range.tid==frame.at("thread_id").integer()||
                    (!composition_stage&&range.start_ns>=frame.at("start_ns").integer()&&range.end_ns<=frame.at("end_ns").integer()))continue;
                const bool existing=std::any_of(plan.scopes.begin()+static_cast<std::ptrdiff_t>(begin),plan.scopes.end(),[&](const auto& scope){
                    return scope.tid==range.tid&&scope.start_ns==range.start_ns&&scope.end_ns==range.end_ns;});
                if(!existing) {
                    Value observation=Object{{"window",row},{"pipeline_parent_frame",frame},{"pipeline_selection",pipeline_selection}};
                    add_scope(plan,*source,range.tid,range.start_ns,range.end_ns,observation,"fence_pipeline_stage",frame_refs[*source]);
                }
            }
            decision["pipeline_selection"]["ranges"]=std::move(ranges);
        }
    }
    Array pipeline_stages;
    std::set<std::tuple<I,I,I>> stage_keys;
    const auto append_stage=[&](Value stage,const Value& parent,bool covered) {
        check_cancelled(control);
        const I tid=stage.at("thread_id").integer(-1),a=stage.at("start_ns").integer(-1),b=stage.at("end_ns").integer(-1);
        if(tid<=0||a<0||b<=a||!stage_keys.emplace(tid,a,b).second)return;
        stage["presentation_claim"]=false;
        auto existing=std::find_if(plan.scopes.begin()+static_cast<std::ptrdiff_t>(begin),plan.scopes.end(),
            [&](const auto& scope){return scope.tid==tid&&scope.start_ns==a&&scope.end_ns==b;});
        if(existing==plan.scopes.end()&&!covered&&admit_pipeline_stage(text(stage.at("role")),parent,tid)) {
            Value observation=Object{{"window",row},{"pipeline_stage",stage}};
            if(!parent.null())observation["pipeline_parent_frame"]=parent;
            add_scope(plan,*source,tid,a,b,observation,"fence_pipeline_stage",frame_refs[*source]);
        } else if(existing!=plan.scopes.end()) {
            existing->observation["pipeline_stage"]=stage;
            if(!parent.null())existing->observation["pipeline_parent_frame"]=parent;
        }
        stage["covered_by_application_scope"]=covered;
        pipeline_stages.push_back(std::move(stage));
    };
    for(std::size_t i=0;i<costs.size();++i)for(const auto& range:costs[i].ranges) {
        if(indices[0]>=0&&i!=std::size_t(indices[0]))continue;
        const auto& frame=frames[i];const auto role=pipeline_role(frame,range);
        const bool covered=!bounded_fence&&role=="render"&&range.start_ns>=frame.at("start_ns").integer()&&range.end_ns<=frame.at("end_ns").integer();
        append_stage(Object{{"role",role},{"thread_id",range.tid},{"start_ns",range.start_ns},{"end_ns",range.end_ns},
            {"association",role=="render"?"same_process_exact_frame_identity":role=="application"?"selected_application_frame":"linked_application_pipeline"}},frame,covered);
    }
    if(!bounded_fence&&indices[0]<0)if(const auto* stages=array(fence_pipeline.at("stages")))
        for(const auto& stage:*stages)append_stage(stage,Value(),false);
    if(!pipeline_stages.empty())decision["pipeline_stages"]=std::move(pipeline_stages);
    Array request_paths;
    for(const auto& path:pipeline_paths)if(text(path.at("association"))=="renderthread_ipc_request_next_vsync")
        request_paths.push_back(path);
    if(!request_paths.empty())decision["request_vsync_paths"]=std::move(request_paths);
    if(!fence_pipeline.null())decision["pipeline_stage_resolution"]=fence_pipeline;
    Array markers;
    if(qualities<plan.fence_quality.items().size()) {
        const auto& quality=plan.fence_quality.items()[qualities];
        const auto& proof=quality.at("application_match_proof");
        const I gap_start=quality.at("gap_start_ns").integer(-1),gap_end=quality.at("gap_end_ns").integer(-1);
        const auto gap_basis=text(quality.at("gap_basis"));
        // The shared projection never upgrades an unproven source: a gap is
        // emitted only with an explicit basis, and adjacency/timestamp
        // semantics are copied only when the producing path declared them.
        if(gap_start>=0&&gap_end>gap_start&&!gap_basis.empty()) {
            Object gap{{"start_ns",gap_start},{"end_ns",gap_end},{"duration_ns",gap_end-gap_start},
                {"basis",gap_basis}};
            const auto adjacency=text(quality.at("gap_adjacency"));
            const auto semantics=text(quality.at("gap_timestamp_semantics"));
            if(!adjacency.empty())gap["adjacency"]=adjacency;
            if(!semantics.empty())gap["timestamp_semantics"]=semantics;
            decision["present_fence_gap"]=Value(std::move(gap));
        } else {
            const auto reason=text(quality.at("gap_absent_reason"));
            if(!reason.empty())decision["present_fence_gap_absent"]=Object{{"reason",reason}};
        }
        if(object(proof))for(const auto* key:{"anchor_present_fence","selected_present_fence","anchor_composition","selected_composition"})
            if(!proof.at(key).null())markers.push_back(proof.at(key));
    }
    if(bounded_fence)markers=fence_match.at("markers").items();
    decision["fence_markers"]=Value(markers);
    if(!content_link_diagnostics.null())decision["content_link_diagnostics"]=content_link_diagnostics;
    if(!content_paths.empty())decision["content_paths"]=Value(content_paths);
    std::map<I,Value> observed_content_by_pid;
    if(content_indices) {
        auto& index=(*content_indices)[*source];
        if(!index)index=std::make_shared<perfsage::unit::ContentPathIndex>(store,control);
        std::set<I> pids;
        if(application_tid>0)if(const auto* owner=store.process_id(application_tid)) {
            pids.insert(*owner);
            if(*owner>0)decision["content_observation_context"]=Object{
                {"source_id",sources.entries.at(*source).descriptor.at("source_id")},
                {"application_thread_id",application_tid},{"application_process_id",*owner},
                {"start_ns",start},{"end_ns",end},{"basis","native_selected_application_process"}};
        }
        for(const auto& frame:frames)if(const auto* owner=store.process_id(frame.at("thread_id").integer(-1)))pids.insert(*owner);
        for(const auto& path:content_paths)if(path.at("process_id").integer(-1)>0)pids.insert(path.at("process_id").integer());
        Array submissions=content_paths;
        for(const auto pid:pids) {
            auto& observed=observed_content_by_pid[pid];observed=index->observe(pid,start,end,control);
            for(const auto& path:observed.at("paths").items())submissions.push_back(path);
        }
        decision["content_submission_summaries"]=perfsage::unit::summarize_content_submissions(Value(submissions),start,end,control);
        decision["observed_content_paths"]=Value(std::move(submissions));
    }
    Value submission;
    if(text(decision.at("kind"))=="short_frames"&&submission_indices) {
        auto& index=(*submission_indices)[*source];
        if(!index)index=std::make_shared<perfsage::unit::WindowSubmissionIndex>(store,control);
        submission=index->project(Value(frames),start,end,control);
        if(content_indices) {
            auto& paths=(*content_indices)[*source];
            if(!paths)paths=std::make_shared<perfsage::unit::ContentPathIndex>(store,control);
            std::set<I> pids;for(const auto& frame:frames)
                if(const auto* owner=store.process_id(frame.at("thread_id").integer(-1)))pids.insert(*owner);
            bool independent=false;
            for(const auto pid:pids) {
                const auto cached=observed_content_by_pid.find(pid);
                const auto observed=cached!=observed_content_by_pid.end()?cached->second:paths->observe(pid,start,end,control);
                independent|=!observed.at("paths").items().empty();
                if(!observed.at("paths").items().empty())decision["content_path_validation"]=observed;
            }
            if(independent)submission["independent_content_observed"]=true;
        }
        decision["submission_classification"]=submission.at("submission_classification");
    }
    if(indices[0]>=0) {
        const auto& frame=decision.at("representative");
        plan.scopes.erase(std::remove_if(plan.scopes.begin()+static_cast<std::ptrdiff_t>(begin),plan.scopes.end(),
            [&](const auto& scope) {
                const bool main=scope.tid==frame.at("thread_id").integer()&&scope.start_ns==frame.at("start_ns").integer()&&scope.end_ns==frame.at("end_ns").integer();
                return !main&&scope.observation.at("pipeline_parent_frame").json()!=frame.json();
            }),plan.scopes.end());
        for(std::size_t i=begin;i<plan.scopes.size();++i)plan.scopes[i].ordinal=i;
        decision["conclusion_scope"]="selected_frame_and_linked_pipeline";
        if(pre_frame_promoted)for(std::size_t i=begin;i<plan.scopes.size();++i) {
            auto& scope=plan.scopes[i];
            if(scope.tid==frame.at("thread_id").integer()&&scope.start_ns==frame.at("start_ns").integer()&&
                    scope.end_ns==frame.at("end_ns").integer()) {
                scope.start_ns=decision.at("analysis_interval").at("start_ns").integer();
                scope.observation["start_ns"]=scope.start_ns;
                scope.observation["pipeline_parent_frame"]=frame;
                scope.observation["pre_frame_scope"]=decision.at("pre_frame_scope");
            }
        }
    }
    if((kind=="fence-gap"||kind=="fence-window")&&content_indices) {
        const auto key=std::make_pair(*source,row.at("row").integer(-1));
        const auto seeds=plan.window_preview_seeds.find(key);
        const auto index=content_indices->find(*source);
        if(seeds!=plan.window_preview_seeds.end()&&index!=content_indices->end()&&index->second) {
            index->second->window_preview_seeds(application_tid,decision,start,end,80,seeds->second,control);
            decision["content_preview_audit"]=collect_content_preview_seeds(store,decision.at("observed_content_paths"),
                text(sources.entries.at(*source).descriptor.at("source_id")),start,end,80,seeds->second,control,
                perfsage::unit::bounded_window_preview_lower(store,start,decision.at("refresh_period_ns").integer(0)));
        }
    }
    check_cancelled(control);
    const auto decision_identity=(kind=="fence-gap"||kind=="fence-window")&&begin<plan.scopes.size()?
        perfsage::unit::fingerprint_frame_decision(decision):nullptr;
    check_cancelled(control);
    for(std::size_t i=begin;i<plan.scopes.size();++i) {
        if(decision_identity)assign_scope_frame_decision(plan.scopes[i],decision_identity);
        else plan.scopes[i].observation["frame_decision"]=decision;
    }
    if(!submission.null())for(std::size_t i=begin;i<plan.scopes.size();++i)
        plan.scopes[i].observation["window_submission"]=submission;
    for(std::size_t i=qualities;i<plan.fence_quality.items().size();++i) {
        plan.fence_quality.items()[i]["frame_decision"]=decision;
        plan.fence_quality.items()[i]["fence_markers"]=Value(markers);
    }
    for(std::size_t i=resolutions;i<plan.external_frame_resolution.items().size();++i) {
        plan.external_frame_resolution.items()[i]["frame_decision"]=decision;
        if(!submission.null())plan.external_frame_resolution.items()[i]["window_submission"]=submission;
    }

}

void auto_duration_scopes(perfsage::unit::ScopePlan& plan,perfsage::unit::FrameDirectory& directory,
    decltype(directory.rs_cycles)& cycles,const SourceSet& sources,
    const std::vector<std::vector<FrameRef>>& frame_refs,const Value& policy,
    const perfsage::unit::ControlView& control,
    std::optional<std::size_t> only_source={},std::vector<DetectedMetric>* pending=nullptr) {
    const auto mode=text(policy.at("mode"));if(mode!="frame_duration")return;
    long double threshold_ms=33.3L;
    if(const auto* n=real(policy.at("frame_duration_ms")))threshold_ms=*n;
    else if(const auto* n=integer(policy.at("frame_duration_ms")))threshold_ms=*n;
    if(!policy.at("frame_duration_ms").null()&&(!std::isfinite(static_cast<double>(threshold_ms))||threshold_ms<=0))
        throw std::runtime_error("jank_detection.frame_duration_ms must be positive and finite");
    const I threshold=perfsage::milliseconds_ns(double(threshold_ms));
    threshold_ms=double(threshold)/1e6;
    plan.frame_duration_threshold_ns=threshold;
    const auto refresh=refresh_rate(Value::object(),policy);
    const auto period_ns=std::floor(1000000.0/static_cast<double>(refresh))*1000.0;
    const bool collect=sources.entries.size()==1&&policy.at("_summary_detector_facts").integer()==1;
    for(std::size_t source=only_source.value_or(0);source<frame_refs.size()&&(!only_source||source==*only_source);++source) {
        check_cancelled(control);const auto source_lease=sources.acquire(source);if(!source_lease.store)continue;
        HarmonyRadarIndex selected_rs;
        const auto harmony_details=harmony_frame_details(*source_lease.store,frame_refs[source],threshold,control,&selected_rs);
        if(collect)directory.diagnostics["operation_detector_facts"]=Object{};
        for(const auto& frame:frame_refs[source]) {
            if(collect)directory.diagnostics["operation_detector_facts"][std::to_string(frame.tid)+":"+
                std::to_string(frame.start)+":"+std::to_string(frame.end)]=
                Object{{"detector","frame_duration"},{"unit","ns"},{"value",frame.end-frame.start},
                    {"threshold",threshold},{"anomalous",frame.end-frame.start>threshold}};
            if(frame.platform=="harmony"&&frame.identity>=0&&frame.tid==frame.process&&
               perfsage::hitrace_name(frame.name).rfind("ReceiveVsync name:rs",0)==0) {
                const auto cycle=selected_rs.render_cycles.find({frame.process,frame.identity});
                if(cycle!=selected_rs.render_cycles.end()&&cycle->second) {
                    const auto& task=*cycle->second;
                    const auto* name=source_lease.store->thread_name(task.tid);
                    if(name&&name->rfind("RSUniRenderThre",0)==0&&task.start()>=frame.start&&
                       task.start()<frame.end&&task.end()>task.start())
                        cycles[frame.row]={task.tid,task.start(),std::min(task.end(),frame.end)};
                }
            }
            if(frame.end-frame.start<=threshold)continue;
            directory.rows[frame.row].detection_state=1;
            auto metric=metric_record(sources.acquire(source),frame,"frame_duration",frame.start,frame.end,
                threshold,static_cast<double>(threshold_ms),static_cast<double>(refresh));
            auto& record=std::get<Object>(metric.data);
            record["duration_ns"]=frame.end-frame.start;record["threshold_ns"]=threshold;
            record["period_ns"]=static_cast<double>(period_ns);record["authority"]="configured_threshold";
            auto& scope=std::get<Object>(std::get<Object>(metric.data).at("scope").data);
            if(frame.platform=="harmony") {
                const auto detail=harmony_details.find({frame.tid,std::size_t(frame.source_call)});
                const HarmonyFrameDetails* linked=detail==harmony_details.end()?nullptr:&detail->second;
                scope["vsync_id"]=linked&&linked->vsync_id>=0?Value(linked->vsync_id):
                    frame.identity>=0?Value(frame.identity):Value();
                if(linked&&linked->vsync_timestamp_ns>=0)scope["app_vsync_timestamp_ns"]=linked->vsync_timestamp_ns;
                if(auto it=cycles.find(frame.row);it!=cycles.end())
                    scope["rs_attribution_cycle"]=it->second.metadata(frame.identity);
                scope["rs_association"]=linked&&linked->rs_command_start_ns>=0?"transaction_flag_exact":
                    linked&&linked->transaction_flag?"transaction_submitted_rs_unconfirmed":"no_matching_drawing_transaction";
                if(linked&&linked->transaction_flag) {
                    const auto index=linked->transaction_flag->second;
                    scope["transaction_flag"]=Array{Value(I(linked->transaction_flag->first)),
                        index<=std::uint64_t((std::numeric_limits<I>::max)())?Value(I(index)):
                        Value(perfsage::facts::IdentityInteger{std::to_string(index)})};
                    scope["transaction_start_ns"]=linked->transaction_start_ns;
                }
                if(linked&&!linked->transaction_associations.empty())scope["transaction_associations"]=linked->transaction_associations;
                if(linked&&linked->rs_command_start_ns>=0)scope["rs_command_start_ns"]=linked->rs_command_start_ns;
                if(linked&&linked->rs_frame_start_ns>=0) {
                    scope["rs_frame_start_ns"]=linked->rs_frame_start_ns;
                    scope["rs_frame_end_ns"]=linked->rs_frame_end_ns;
                }
            } else scope["do_frame_vsync_id"]=frame.identity;
            DetectedMetric candidate(std::move(metric));
            candidate.association=Object{{"status","native_frame_duration"},{"frame_index",std::int64_t(frame.row)}};
            emit_detected_metric(plan,directory,sources,frame_refs,control,std::move(candidate),pending);
        }
        for(auto& frame:frame_refs[source])if(directory.rows[frame.row].detection_state<0)
            directory.rows[frame.row].detection_state=0;
    }
}

void auto_interval_scopes(perfsage::unit::ScopePlan& plan,perfsage::unit::FrameDirectory& directory,const SourceSet& sources,
    const Value& range_policy,const std::vector<std::vector<FrameRef>>& frame_refs,const perfsage::unit::ControlView& control,
    std::optional<std::size_t> only_source={},std::vector<DetectedMetric>* pending=nullptr) {
    const auto& detection=range_policy.at("jank_detection");
    if(text(detection.at("mode"))!="frame_interval")return;
    long double refresh=60,threshold_ms=0;
    if(const auto* n=integer(detection.at("refresh_hz")))refresh=*n;
    else if(const auto* n=real(detection.at("refresh_hz")))refresh=*n;
    if(refresh<=0||refresh>1000||!std::isfinite(static_cast<double>(refresh)))throw std::runtime_error("invalid frame interval refresh_hz");
    if(const auto* n=integer(detection.at("frame_interval_ms")))threshold_ms=*n;
    else if(const auto* n=real(detection.at("frame_interval_ms")))threshold_ms=*n;
    if(!detection.at("frame_interval_ms").null()&&threshold_ms<=0)
        throw std::runtime_error("frame_interval_ms must be positive");
    if(threshold_ms<=0)threshold_ms=1000.0L/refresh;
    const auto threshold=perfsage::milliseconds_ns(double(threshold_ms));
    threshold_ms=double(threshold)/1e6;
    struct IntervalPoint {FrameRef frame;I frame_number=-1,vsync_id=-1;};
    for(std::size_t source=only_source.value_or(0);source<sources.entries.size()&&(!only_source||source==*only_source);++source) {
        check_cancelled(control);const auto source_lease=sources.acquire(source);if(!source_lease.store)continue;
        static const std::regex frame_timeline(R"(^frameTimelineInfo\(frameNumber=([0-9]+),\s*vsyncId=([0-9]+))",std::regex::icase);
        std::map<std::pair<I,bool>,std::vector<IntervalPoint>> by_tid;
        const bool threshold_samples=detection.at("_operation_threshold_counts").integer()!=0;
        const bool count_aosp=aosp_platform(normalize_platform(source_lease.descriptor,range_policy));
        const bool by_frame=source_lease.descriptor.at("auto_frame_groups").integer()!=0;
        const bool check_parent=by_frame||source_lease.descriptor.at("frame_platform").text()=="guest";
        for(const auto& thread:source_lease.store->function_threads()) {
            if(!application_frame_thread(*source_lease.store,thread.first)||
               (by_frame&&excluded_auto_frame_owner(*source_lease.store,thread.first,by_frame)))continue;
            for(std::size_t i=0;i<thread.second.size();++i) {
            if((i&4095u)==0)check_cancelled(control);
            const auto& fn=thread.second[i];if(!fn.closed||fn.end()<=fn.start())continue;
            std::smatch match;if(!std::regex_search(fn.name(),match,frame_timeline))continue;
            if(check_parent) {
                // A timeline annotation inside ReceiveVsync belongs to that
                // callback. Do not also count it as an Android submission.
                auto parent=fn.parent;
                while(parent>=0) {
                    const auto& call=thread.second[parent];
                    if(perfsage::unit::maybe_raw_aosp_frame(call.name()))break;
                    if(perfsage::unit::maybe_frame_marker(call.name(),"receivevsync"))break;
                    parent=call.parent;
                }
                if(parent>=0&&perfsage::unit::maybe_frame_marker(thread.second[parent].name(),"receivevsync"))continue;
            }
            I frame_number=0,vsync=0;if(!parse_decimal(match[1].str(),frame_number)||!parse_decimal(match[2].str(),vsync))continue;
            by_tid[{thread.first,false}].push_back({FrameRef{0,thread.first,frame_number,fn.start(),fn.end(),
                std::int64_t(i),-1,fn.name(),"aosp"},frame_number,vsync});
            }
        }
        for(const auto& frame:frame_refs[source])if(frame.platform=="harmony") {
            by_tid[{frame.tid,by_frame}].push_back({frame,-1,frame.identity});
        }
        for(auto& group:by_tid) {
            auto& frames=group.second;std::stable_sort(frames.begin(),frames.end(),[](const auto& a,const auto& b){
                const I left_number=a.frame_number==0?-1:a.frame_number;
                const I right_number=b.frame_number==0?-1:b.frame_number;
                return std::tie(a.frame.start,left_number)<std::tie(b.frame.start,right_number);});
            for(std::size_t i=1;i<frames.size();++i) {
                const auto& left=frames[i-1];const auto& right=frames[i];
                const auto gap=right.frame.start-left.frame.start;
                if(threshold_samples&&gap>0&&(right.frame.platform=="harmony"||count_aosp))
                    plan.threshold_samples.push_back({
                        {source,right.frame.tid,right.frame.identity,right.frame.source_call,left.frame.start,
                         right.frame.start,-1,I(gap>threshold),std::uint8_t(right.frame.platform=="harmony"?2:1)},
                        gap,threshold});
                if(gap<=threshold)continue;
                const auto period=std::floor(1000000.0/static_cast<double>(refresh))*1000.0;
                const auto missed=std::max<I>(1,static_cast<I>(std::ceil(static_cast<double>(gap)/period))-1);
                auto metric=metric_record(sources.acquire(source),right.frame,"frame_interval",
                    left.frame.start,right.frame.start,threshold,static_cast<double>(threshold_ms),static_cast<double>(refresh));
                auto& record=std::get<Object>(metric.data);
                const Value previous_number=left.frame_number>=0?Value(left.frame_number):Value();
                const Value current_number=right.frame_number>=0?Value(right.frame_number):Value();
                set_metric_identity(metric,perfsage::unit::stable_identity("frame-interval",
                    Array{Value(text(sources.entries.at(source).descriptor.at("source_id"))),previous_number,current_number,
                        Value(left.frame.start),Value(right.frame.start),Value(static_cast<double>(threshold_ms)),
                        Value(static_cast<double>(refresh))}));
                record["interval_ns"]=gap;record["threshold_ns"]=threshold;
                record["period_ns"]=period;
                record["authority"]="configured_threshold";
                auto& locations=std::get<Array>(record.at("locations").data);
                auto& location=std::get<Object>(locations.front().data);
                location["phase"]="submitted_frame_interval";
                auto& scope=std::get<Object>(record.at("scope").data);
                scope["previous_frame_number"]=left.frame_number;
                if(right.frame_number>=0)scope["frame_number"]=right.frame_number;
                if(right.vsync_id>=0)scope["vsync_id"]=right.vsync_id;
                if(right.frame.platform=="harmony") {
                    scope["platform"]="openharmony";
                    if(right.frame.identity>=0)scope["vsync_id"]=right.frame.identity;
                    const auto& harmony_now=perfsage::unit::harmony_frame_timestamp();
                    if(const auto timestamp=capture(harmony_now,right.frame.name))scope["app_vsync_timestamp_ns"]=perfsage::microsecond_ns(*timestamp);
                }
                scope["threshold_ms"]=static_cast<double>(threshold_ms);
                scope["refresh_hz"]=static_cast<double>(refresh);
                scope["missed_refresh_opportunities"]=missed;
                scope["equivalent_refresh_periods"]=static_cast<double>(gap)/period;
                scope["interval_ns"]=gap;
                DetectedMetric candidate(std::move(metric));
                candidate.interval=DetectedMetric::Interval{source,right.frame.tid,left.frame.start,right.frame.start};
                emit_detected_metric(plan,directory,sources,frame_refs,control,std::move(candidate),pending);
            }
        }
    }
}

void validate_jank_period_ms(const Value& detection) {
    const auto& configured=detection.at("jank_frame_period_ms");double period=marker_period_ms;
    if(const auto* number=integer(configured))period=static_cast<double>(*number);
    else if(const auto* number=real(configured))period=*number;
    if(!std::isfinite(period)||period<=0)throw std::runtime_error("jank_frame_period_ms must be positive and finite");
}
bool jank_prefix(const std::string& name) {
    constexpr char prefix[]="jank_event_sync:";
    return name.size()>=sizeof(prefix)-1&&std::equal(prefix,prefix+sizeof(prefix)-1,name.begin(),
        [](char expected,unsigned char actual){return expected==char(std::tolower(actual));});
}
std::optional<I> aosp_frame_vsync(const std::string& name) {
    static const std::regex pattern(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+([0-9]+)\b)",std::regex::icase);
    std::smatch match;I id=0;
    return std::regex_search(name,match,pattern)&&parse_decimal(match[1].str(),id)?std::optional<I>(id):std::nullopt;
}
std::optional<I> aosp_jank_count(const Function& marker) {
    static const std::regex event(R"(^jank_event_sync:\s*(.*)$)",std::regex::icase);
    if(!jank_prefix(marker.name())||!marker.closed||marker.end()<marker.start()||marker.asynchronous||
       perfsage::non_stack_marker(marker.name(),marker.asynchronous)||!std::regex_match(marker.name(),event))return {};
    const auto raw=field_value(marker.name(),"jank_frames");I count=0;
    return raw&&parse_decimal(*raw,count)?std::optional<I>(count):std::nullopt;
}
I jank_severity_ns(I count,double period) {
    return round_nonnegative_i64(static_cast<double>(count)*period*1000000.0);
}


void auto_marker_scopes(perfsage::unit::ScopePlan& plan,perfsage::unit::FrameDirectory& directory,
    const SourceSet& sources,const Value& detection,const std::vector<std::vector<FrameRef>>& frame_refs,
    const perfsage::unit::ControlView& control,
    std::optional<std::size_t> only_source={},std::vector<DetectedMetric>* pending=nullptr) {
    const auto mode=text(detection.at("mode"));
    if(mode!="jank_event_sync"&&mode!="trace_marker")return;
    const bool collect=sources.entries.size()==1&&detection.at("_summary_detector_facts").integer()==1;
    const bool collect_threshold=detection.at("_operation_threshold_counts").integer()!=0;
    const auto detector_fact=[&](const char* detector,const char* unit,I tid,const Function& frame,
            Value value,I threshold,bool anomalous,bool take_max,const Function& marker) {
        auto& facts=directory.diagnostics["operation_detector_facts"];
        if(facts.null())facts=Object{};
        const auto key=std::to_string(tid)+":"+std::to_string(frame.start())+":"+std::to_string(frame.end());
        const auto& current=facts.at(key);
        Value observed_window;
        if(std::string_view(detector)=="aosp_radar") {
            const auto left=field_value(marker.name(),"start_ts"),right=field_value(marker.name(),"end_ts");
            I a=0,b=0;
            if(left&&right&&parse_decimal(*left,a)&&parse_decimal(*right,b)) {
                a=perfsage::microsecond_ns(a);b=perfsage::microsecond_ns(b);
                if(a>0&&a<b&&a<=frame.start()&&frame.start()<b&&b<=frame.end())
                    observed_window=Object{{"start_ns",a},{"end_ns",b},{"basis","jank_event_sync"}};
            }
            if(!current.null()&&current.at("observed_window").json()!=observed_window.json())
                facts[key]["observed_window"]=Value();
        } else if(std::string_view(detector)=="harmony_radar") {
            const I delay=round_nonnegative_i64(*real(value)*1000000.0);
            if(delay>0&&frame.end()>=delay&&frame.end()-delay<frame.start())
                observed_window=Object{{"start_ns",frame.end()-delay},{"end_ns",frame.end()},
                    {"basis","harmony_radar_skipped_time"}};
        }
        if(!current.null()) {
            if(current.at("status").text()=="ambiguous")return;
            if(current.at("unit").text()!=unit||(!take_max&&current.at("value").integer()!=value.integer())) {
                facts[key]=Object{{"status","ambiguous"}};return;
            }
            if(!take_max||*real(current.at("value"))>=*real(value))return;
        }
        facts[key]=Object{{"detector",detector},{"unit",unit},{"value",std::move(value)},
            {"threshold",threshold},{"anomalous",anomalous},{"marker_start_ns",marker.start()},
            {"source_line",marker.line},{"observed_window",std::move(observed_window)}};
    };
    Value threshold_identity=detection.at("jank_frames_gt").null()?Value(6):detection.at("jank_frames_gt");

    I event_threshold=6;
    if(!detection.at("jank_frames_gt").null()) {
        const auto* value=integer(detection.at("jank_frames_gt"));
        if(!value||*value<0)throw std::runtime_error("jank_frames_gt must be a nonnegative integer");
        event_threshold=*value;
    }
    validate_jank_period_ms(detection);
    std::optional<I> radar_override;
    if(!detection.at("radar_frames_gt").null()) {
        const auto* value=integer(detection.at("radar_frames_gt"));
        if(mode!="jank_event_sync"||!value||*value<0)
            throw std::runtime_error("radar_frames_gt requires jank_event_sync and a nonnegative integer");
        if(!detection.at("jank_frames_gt").null()&&event_threshold!=*value)
            throw std::runtime_error("radar_frames_gt conflicts with jank_frames_gt");
        radar_override=*value;event_threshold=*value;threshold_identity=*value;
    }
    // Count overrides belong to Android/guest markers. OH has fixed time rules.
    const auto event_revision=perfsage::unit::stable_identity("event-sync-rule",Object{
        {"jank_frames_gt",threshold_identity},{"jank_frame_period_ms",marker_period_ms},
        {"detector_version","jank-detection/12-jank-marker-render-window"}});
    const auto& marker_value=detection.at("marker");
    const Value empty_marker=Value::object();
    Object marker_fields=object(marker_value)?*object(marker_value):*object(empty_marker);
    const auto marker_name=trim_space(text(marker_fields["name"]));
    const auto marker_match=text(marker_fields["match"]).empty()?"exact":text(marker_fields["match"]);
    const auto marker_rule=text(marker_fields["rule"]).empty()?"occurrence":text(marker_fields["rule"]);
    marker_fields["name"]=marker_name;marker_fields["match"]=marker_match;marker_fields["rule"]=marker_rule;
    const Value normalized_marker(std::move(marker_fields));
    const Value& marker=normalized_marker;
    const auto marker_rule_id=perfsage::unit::stable_identity("marker-rule",marker);
    long double marker_threshold_ms=0;
    if(mode=="trace_marker") {
        if(marker_name.empty())throw std::runtime_error("trace_marker mode requires marker.name");
        if(marker_match!="exact"&&marker_match!="prefix")throw std::runtime_error("invalid trace_marker match mode");
        if(marker_rule!="occurrence"&&marker_rule!="positive_field"&&marker_rule!="duration")
            throw std::runtime_error("invalid trace_marker rule");
        if(marker_rule=="positive_field"&&text(marker.at("field")).empty())
            throw std::runtime_error("trace_marker positive_field rule requires marker.field");
        if(marker_rule=="duration") {
            if(const auto* value=integer(marker.at("threshold_ms")))marker_threshold_ms=*value;
            else if(const auto* value=real(marker.at("threshold_ms")))marker_threshold_ms=*value;
            if(!std::isfinite(static_cast<double>(marker_threshold_ms))||marker_threshold_ms<=0)
                throw std::runtime_error("trace_marker duration rule requires a positive threshold_ms");
        }
    }

    static const std::regex jank_event(R"(^jank_event_sync:\s*(.*)$)",std::regex::icase);
    static const std::regex do_frame_id(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+([0-9]+)\b)",std::regex::icase);
    // Legacy HM_JANK_EVENT is intentionally case-sensitive; preserve that
    // detector contract while leaving ReceiveVsync parsing case-insensitive.
    static const std::regex radar_event(R"(^(?:H:)?JANK_FRAME_UNFILTERED:\s*(.*)$)");
    static const std::regex receive_envelope(R"(^(?:H:)?ReceiveVsync\b)",std::regex::icase);
    static const std::regex rs_receiver(R"(^(?:H:)?ReceiveVsync\s+name:rs(?:\s|$))",std::regex::icase);
    static const std::regex receive_now(R"(\bnow:\s*([0-9]+)\b)",std::regex::icase);
    static const std::regex receive_id(R"(\bvsyncId:\s*([0-9]+)\b)",std::regex::icase);
    static const std::regex radar_duration(R"(skipppedFrameTime\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*\(ms\))",std::regex::icase);

    using RadarKey=std::tuple<std::size_t,I,std::size_t>;
    struct RadarBucket {I vsync=-1,now=-1,render_end=-1,render_tid=-1,cycle_start=-1,cycle_end=-1;Array events,hits;};
    std::map<RadarKey,RadarBucket> radar;
    Array detector_diagnostics;

    for(std::size_t source=only_source.value_or(0);source<sources.entries.size()&&(!only_source||source==*only_source);++source) {
        check_cancelled(control);const auto store_lease=sources.acquire(source);const auto* store=store_lease.store;
        Object counters{{"source_index",static_cast<I>(source)},
            {"source_id",sources.entries.at(source).descriptor.at("source_id")},
            {"matched_markers",0},{"invalid_fields",0},{"below_threshold",0},
            {"incomplete_markers",0},{"unassociated_markers",0},{"qualifying_markers",0},
            {"harmony_matched_markers",0},{"harmony_invalid_fields",0},
            {"harmony_below_threshold",0},{"harmony_unassociated_markers",0},
            {"harmony_qualifying_frames",0},{"harmony_page_counts",Object{}}};
        if(!store) {
            counters["status"]="source_unavailable";
            detector_diagnostics.emplace_back(Value(std::move(counters)));continue;
        }
        counters["status"]="observed";
        HarmonyRadarIndex oh;
        const auto selected_platform=normalize_platform(sources.entries.at(source).descriptor,Value::object());
        const bool oh_radar=mode=="jank_event_sync"&&harmony_platform(selected_platform);
        const bool by_frame=sources.entries[source].descriptor.at("auto_frame_groups").integer()!=0;
        std::set<std::string> seen_jank,seen_markers;
        std::map<std::pair<I,std::size_t>,std::size_t> threshold_callbacks;
        auto& windows=directory.harmony_windows[source];
        for(const auto& thread:store->function_threads()) {
            check_cancelled(control);
            if(excluded_jank_thread(*store,thread.first)||(by_frame&&excluded_auto_frame_owner(*store,thread.first,by_frame)))continue;
            const bool aosp_candidate=!by_frame||application_frame_thread(*store,thread.first);
            const auto* owner=store->process_id(thread.first);
            const bool renderer=owner&&perfsage::unit::render_service_name(store->thread_name(*owner));
            const auto& functions=thread.second;
            for(std::size_t index=0;index<functions.size();++index) {
                if((index&4095u)==0)check_cancelled(control);
                if(mode=="trace_marker") {
                    const auto& function=functions[index];
                    const bool matches=marker_match=="exact"?function.name()==marker_name:
                        function.name().rfind(marker_name,0)==0;
                    if(!matches)continue;
                    ++std::get<I>(counters["matched_markers"].data);
                    if(!function.closed||function.end()<=function.start()) {
                        ++std::get<I>(counters["incomplete_markers"].data);continue;
                    }
                    std::optional<long double> severity;
                    if(marker_rule=="positive_field") {
                        const auto value=field_value(function.name(),text(marker.at("field")));
                        long double parsed=0;
                        if(!value||!parse_finite_number(*value,parsed)) {
                            ++std::get<I>(counters["invalid_fields"].data);continue;
                        }
                        if(parsed<=0)continue;
                        severity=parsed;
                    } else if(marker_rule=="duration"&&static_cast<double>(function.end()-function.start())<=
                        static_cast<double>(marker_threshold_ms)*1000000.0) {
                        ++std::get<I>(counters["below_threshold"].data);continue;
                    }
                    const auto source_id=text(sources.entries.at(source).descriptor.at("source_id"));
                    const I source_call=function_identity(*store,index,function);
                    const Value identity=Array{Value(thread.first),Value(source_call),Value(function.start()),
                        Value(function.end()),Value(function.name())};
                    if(!seen_markers.insert(identity.json()).second)continue;
                    Object scope{{"detector","trace_marker"},{"marker_name",function.name()},
                        {"marker_rule",marker},{"severity",severity?Value(static_cast<double>(*severity)):Value()},
                        {"analysis_window_basis","marker_interval"}};
                    const auto id=perfsage::unit::stable_identity("trace-marker",
                        Array{Value(source_id),identity,Value(marker_rule_id)});
                    auto metric=interval_metric(sources.acquire(source),"trace_marker",id,thread.first,
                        function.start(),function.end(),std::move(scope),"user_trace_marker");
                    auto& record=std::get<Object>(metric.data);
                    record["calculation"]="one_qualifying_marker_record; field_value_is_severity";
                    record["authority"]="user_marker_rule";record["duration_ns"]=function.end()-function.start();
                    set_metric_identity(metric,id,marker_rule_id);
                    emit_detected_metric(plan,directory,sources,frame_refs,control,DetectedMetric(std::move(metric)),pending);
                    ++std::get<I>(counters["qualifying_markers"].data);
                    continue;
                }
                const auto& function=functions[index];
                if(oh_radar&&renderer&&(function.name().find("RSJankStats::SetRSJankStats")!=std::string::npos||
                                       function.name().find("Render vsyncId:")!=std::string::npos))
                    oh.observe_render(function,functions);
                const bool is_jank=jank_prefix(function.name());
                const bool radar_prefix=function.name().rfind("JANK_FRAME_UNFILTERED:",0)==0||
                    function.name().rfind("H:JANK_FRAME_UNFILTERED:",0)==0;
                if(!is_jank&&!radar_prefix)continue;
                const bool is_harmony_radar=radar_prefix&&std::regex_search(function.name(),radar_event);
                if(!function.closed||function.end()<function.start()||(!is_jank&&function.end()==function.start())||
                    (!is_harmony_radar&&(function.asynchronous||
                     perfsage::non_stack_marker(function.name(),function.asynchronous))))continue;
                if(is_jank&&std::regex_match(function.name(),jank_event)) {
                    if(!aosp_candidate||!aosp_platform(selected_platform))continue;
                    ++std::get<I>(counters["matched_markers"].data);
                    const auto parsed_count=aosp_jank_count(function);I count=parsed_count.value_or(0);
                    if(!parsed_count) {
                        ++std::get<I>(counters["invalid_fields"].data);continue;
                    }
                    if(collect)if(const auto selected=containing_frame(functions,function)) {
                        const auto& frame=functions[selected->index];
                        if(aosp_frame_vsync(frame.name()))detector_fact("aosp_radar","count",thread.first,
                            frame,Value(count),event_threshold,count>event_threshold,false,function);
                    }
                    if(count<=event_threshold) {
                        ++std::get<I>(counters["below_threshold"].data);continue;
                    }
                    const auto selected=containing_frame(functions,function);
                    if(!selected) {++std::get<I>(counters["unassociated_markers"].data);continue;}
                    const auto& frame=functions[selected->index];const auto parsed_vsync=aosp_frame_vsync(frame.name());
                    if(!parsed_vsync){++std::get<I>(counters["unassociated_markers"].data);continue;}
                    const I vsync=*parsed_vsync;
                    const I frame_identity=function_identity(*store,selected->index,frame);
                    const Value identity=Array{Value(thread.first),Value(frame_identity),Value(frame.start()),
                        Value(frame.end()),Value(vsync)};
                    if(!seen_jank.insert(identity.json()).second)continue;
                    const auto severity=jank_severity_ns(count,marker_period_ms);
                    const auto& catalogue=frame_refs[source]; // Sorted by physical start in collect_frames.
                    auto found=std::lower_bound(catalogue.begin(),catalogue.end(),frame.start(),[](const FrameRef& row,I stamp){return row.start<stamp;});
                    while(found!=catalogue.end()&&found->start==frame.start()&&
                            (found->tid!=thread.first||found->source_call!=static_cast<I>(selected->index)))++found;
                    const bool catalogued=found!=catalogue.end()&&found->start==frame.start();
                    const auto wide=catalogued?
                        directory.aosp_windows.find(found->row):directory.aosp_windows.end();
                    const bool measured=wide!=directory.aosp_windows.end()&&wide->second.start_ns>=0;
                    FrameRef frame_ref{0,thread.first,vsync,frame.start(),frame.end(),
                        static_cast<I>(selected->index),frame.pid,frame.name(),"aosp"};
                    auto metric=metric_record(sources.acquire(source),frame_ref,"jank_event_sync",measured?wide->second.start_ns:frame.start(),measured?wide->second.end_ns:frame.end(),0);
                    const auto source_id=text(sources.entries.at(source).descriptor.at("source_id"));
                    const auto record_id=perfsage::unit::stable_identity("jank-event-sync",
                        Array{Value(source_id),identity,Value(count),Value(event_revision)});
                    set_metric_identity(metric,record_id,event_revision);
                    auto& scope=std::get<Object>(std::get<Object>(metric.data).at("scope").data);
                    scope["detector"]="jank_event_sync";scope["platform"]="aosp";
                    scope["do_frame_vsync_id"]=vsync;scope["declared_jank_frames"]=count;
                    const auto appid=field_value(function.name(),"appid");
                    scope["appid"]=appid?Value(*appid):Value();
                    scope["jank_frames_gt"]=event_threshold;scope["jank_frame_period_ms"]=marker_period_ms;
                    if(radar_override)scope["radar_frames_gt"]=*radar_override;
                    scope["frame_association"]=selected->association;
                    scope["frame_window_status"]=measured?"available":"unavailable";
                    scope["analysis_window_basis"]=measured?perfsage::unit::aosp_frame_window_basis(wide->second.basis):"unavailable";
                    if(measured) {
                        scope["analysis_start_ns"]=wide->second.start_ns;scope["analysis_end_ns"]=wide->second.end_ns;
                        scope["analysis_end_basis"]=perfsage::unit::aosp_analysis_end_basis(text(scope.at("analysis_window_basis")));
                    } else scope["frame_window_reason"]="jank_marker_or_unique_same_frame_render_end_unavailable";
                    scope["severity_window_ns"]=severity;scope["do_frame_start_ns"]=frame.start();
                    scope["do_frame_end_ns"]=frame.end();scope["marker_start_ns"]=function.start();
                    scope["marker_end_ns"]=function.end();
                    auto& record=std::get<Object>(metric.data);record["duration_ns"]=severity;
                    record["authority"]="trace_marker";record["definition_revision"]=event_revision;
                    DetectedMetric candidate(std::move(metric));
                    candidate.radar_operation_frame=perfsage::unit::RadarOperationFrame{frame.start(),
                        catalogued?std::optional<std::size_t>{found->row}:std::nullopt};
                    emit_detected_metric(plan,directory,sources,frame_refs,control,std::move(candidate),pending);
                    ++std::get<I>(counters["qualifying_markers"].data);
                    continue;
                }
                if(!radar_prefix||!std::regex_match(function.name(),radar_event))continue;
                if(!harmony_platform(selected_platform))continue;
                ++std::get<I>(counters["harmony_matched_markers"].data);
                const auto filter=harmony_field_value(function.name(),"filterType");
                const auto page=harmony_field_value(function.name(),"pageName");
                const auto window=harmony_field_value(function.name(),"windowName");
                I filter_type=0;long double skipped=0;std::smatch duration_match;
                if(!filter||!parse_decimal(*filter,filter_type)||!std::regex_search(function.name(),duration_match,radar_duration)||
                    !parse_finite_number(duration_match[1].str(),skipped)) {
                    ++std::get<I>(counters["harmony_invalid_fields"].data);continue;
                }
                const auto skipped_ns=skipped*1000000.0L;
                if(!std::isfinite(skipped_ns)||skipped_ns>=static_cast<long double>((std::numeric_limits<I>::max)())) {
                    ++std::get<I>(counters["harmony_invalid_fields"].data);continue;
                }
                const I reported_ns=perfsage::microsecond_ns(static_cast<I>(skipped_ns));
                skipped=double(reported_ns)/1e6;
                const bool accepted_filter=filter_type==0||filter_type==1024||filter_type==2048||filter_type==4096;
                const bool qualifies=accepted_filter&&reported_ns>100000000;
                if(!qualifies) {
                    ++std::get<I>(counters["harmony_below_threshold"].data);
                    if(!accepted_filter)continue;
                }
                I parent=function.parent;std::optional<std::size_t> receive;
                std::set<I> visited;
                while(parent>=0&&std::uint64_t(parent)<functions.size()&&visited.insert(parent).second) {
                    const auto candidate=std::size_t(parent);const auto& ancestor=functions[candidate];
                    // The recorded stack ancestry identifies the frame even
                    // when this producer omits optional VSync metadata. Never
                    // replace missing identity with a nearby frame or a count.
                    if(ancestor.closed&&!ancestor.asynchronous&&
                       ancestor.start()<=function.start()&&function.start()<ancestor.end()&&
                       std::regex_search(ancestor.name(),receive_envelope)) {
                        receive=candidate;break;
                    }
                    parent=ancestor.parent;
                }
                if(!receive) {
                    if(qualifies)++std::get<I>(counters["harmony_unassociated_markers"].data);
                    continue;
                }
                const auto& frame=functions[*receive];
                if(by_frame&&std::regex_search(frame.name(),rs_receiver)) {
                    const auto* pid=store->process_id(thread.first);
                    if(!pid||!perfsage::unit::render_service_name(store->thread_name(*pid)))continue;
                }
                auto& receipt=windows[{thread.first,I(*receive)}];
                receipt.reported_ns=std::max(receipt.reported_ns,reported_ns);
                receipt.end_ns=frame.end();
                if(collect)detector_fact("harmony_radar","ms",thread.first,frame,
                    Value(double(skipped)),100,qualifies,true,function);
                if(collect_threshold) {
                    const I value=reported_ns;
                    const auto [index,inserted]=threshold_callbacks.emplace(
                        std::make_pair(thread.first,*receive),plan.threshold_samples.size());
                    if(inserted)plan.threshold_samples.push_back({
                        {source,thread.first,-1,static_cast<I>(*receive),frame.start(),frame.end(),-1,I(qualifies),2},
                        value,100000000});
                    else {
                        auto& sample=plan.threshold_samples[index->second];
                        sample.value=std::max(sample.value,value);
                        if(qualifies)sample.frame.detection_state=1;
                    }
                }
                if(!qualifies)continue;
                const I now=capture(receive_now,frame.name()).value_or(-1);
                const I vsync=capture(receive_id,frame.name()).value_or(-1);
                auto& bucket=radar[{source,thread.first,*receive}];bucket.vsync=vsync;bucket.now=now;
                Object event{{"name",function.name()},{"start_ns",function.start()},{"end_ns",function.end()},
                    {"filter_type",filter_type},
                    {"skipped_frame_time_ms",static_cast<double>(skipped)},
                    {"skipped_frame_time_ns",reported_ns},
                    {"page_name",page&&!trim_space(*page).empty()?Value(trim_space(*page)):Value()},
                    {"window_name",window?Value(trim_space(*window)):Value()}};
                static const std::regex ns_value(R"(^\s*([0-9]+)\s*\(ns\)\s*$)",std::regex::icase);
                for(const auto& key:{std::string("vsyncTime"),std::string("timestamp")}) {
                    const auto field=harmony_field_value(function.name(),key);if(!field)continue;
                    std::smatch value_match;I ns=0;
                    if(std::regex_match(*field,value_match,ns_value)&&parse_decimal(value_match[1].str(),ns))
                        event[key+"_ns"]=perfsage::microsecond_ns(ns);
                }
                bucket.events.push_back(std::move(event));
            }
        }
        const auto& catalogue=directory.harmony_animations[source];
        if(oh_radar&&(!catalogue.intervals.empty()||!oh.stalls.empty()||catalogue.missing_ui_id||catalogue.missing_interval)) {
            struct Choice {const FrameRef* ref;const Function* cycle;I end;};
            const auto record_window=[&](const Choice& choice,I ms) {
                auto& window=windows[{choice.ref->tid,choice.ref->source_call}];
                window.reported_ns=std::max(window.reported_ns,round_nonnegative_i64(double(ms)*1000000.));
                window.end_ns=choice.end;
                if(choice.cycle) {
                    window.render_tid=choice.cycle->tid;
                    window.render_start_ns=choice.cycle->start();
                    window.render_end_ns=choice.cycle->end();
                }
            };
            std::map<std::pair<bool,I>,std::vector<Choice>> frames;
            Object counts;
            if(catalogue.missing_ui_id)counts["missing_ui_unique_id"]=catalogue.missing_ui_id;
            if(catalogue.missing_interval)counts["missing_interval"]=catalogue.missing_interval;
            auto count=[&](const char* key) {counts[key]=counts[key].integer()+1;};
            auto select=[&](const Choice& choice,const char* type,const HarmonyRadarIndex::Report& report,
                    Object hit) {
                const auto& frame=*choice.ref;
                const auto index=std::size_t(frame.source_call);
                auto& bucket=radar[{source,frame.tid,index}];
                bucket.vsync=frame.identity;
                bucket.now=capture(receive_now,frame.name).value_or(-1);
                bucket.render_end=choice.end;
                if(choice.cycle) {
                    bucket.render_tid=choice.cycle->tid;
                    bucket.cycle_start=choice.cycle->start();
                    bucket.cycle_end=choice.cycle->end();
                }
                hit["kind"]=type;hit["reported_ms"]=report.ms;hit["count"]=1;
                hit["marker_ns"]=report.marker->start();hit["source_line"]=report.marker->line;
                hit["marker"]=report.marker->name();
                bucket.hits.emplace_back(std::move(hit));
                count(type);
                if(collect) {
                    const auto key=std::to_string(frame.tid)+":"+std::to_string(frame.start)+":"+std::to_string(frame.end);
                    auto& facts=directory.diagnostics["operation_detector_facts"];
                    if(facts.null())facts=Object{};
                    auto& fact=facts[key];
                    if(fact.null()||!std::get<bool>(fact.at("anomalous").data)) {
                        const bool stall=std::string_view(type)=="rs_stall";
                        fact=Object{{"detector",type},{"unit","ms"},{"value",report.ms},
                            {"threshold",stall?100:33},{"anomalous",true},{"marker_start_ns",report.marker->start()},
                            {"source_line",report.marker->line},{"observed_window",Object{
                                {"start_ns",frame.start},{"end_ns",choice.end},{"basis","harmony_radar_frame"}}}};
                    }
                }
            };
            for(const auto& frame:frame_refs[source]) {
                if(frame.platform!="harmony"||frame.source_call<0)continue;
                const auto& callback=store->function_rows(frame.tid)[std::size_t(frame.source_call)];
                const bool rs=perfsage::unit::render_service_name(store->thread_name(frame.process));
                if(rs&&!std::regex_search(frame.name,rs_receiver))continue;
                Choice choice{&frame,nullptr,frame.end};
                if(rs) {
                    const auto render=oh.render_cycles.find({frame.process,frame.identity});
                    if(render!=oh.render_cycles.end()&&render->second&&render->second->start()>=frame.start) {
                        choice.cycle=render->second;choice.end=std::max(frame.end,choice.cycle->end());
                    }
                    auto stall=oh.stalls.find(&callback);
                    if(choice.cycle&&(stall==oh.stalls.end()||stall->second.ms<=100)) {
                        const auto render=oh.stalls.find(choice.cycle);
                        if(render!=oh.stalls.end())stall=render;
                    }
                    if(stall!=oh.stalls.end()) {
                        record_window(choice,stall->second.ms);
                        if(stall->second.ms>100)select(choice,"rs_stall",stall->second,{});
                    }
                }
                frames[{rs,frame.process}].push_back(choice);
            }
            for(const auto& animation:catalogue.intervals) {
                check_cancelled(control);
                if(animation.report_call<0)continue;
                const auto rs=animation.rs;
                if(!rs&&animation.type!="EXPLICIT_ANIMATOR") {count("ui_not_explicit");continue;}
                const auto& candidates=frames[{rs,animation.pid}];
                auto it=std::lower_bound(candidates.begin(),candidates.end(),animation.start,
                    [](const Choice& choice,I start){return choice.ref->start<start;});
                const Choice* best=nullptr;
                for(;it!=candidates.end()&&it->ref->start<animation.end;++it) {
                    if(!rs&&it->ref->tid!=animation.tid)continue;
                    if(!best||it->end-it->ref->start>best->end-best->ref->start)best=&*it;
                }
                if(!best) {count("missing_frame");continue;}
                record_window(*best,animation.reported_ms);
                if(animation.reported_ms<=33)continue;
                if(best->end-best->ref->start<=33000000) {count("short_frame");continue;}
                const auto& marker=store->function_rows(animation.report_tid)[animation.report_call];
                select(*best,rs?"rs_animation":"ui_animation",{&marker,animation.reported_ms},
                    {{"scene_id",animation.scene},{"unique_id",animation.uid},{"bundle_name",animation.bundle},
                     {"animator_type",animation.type},{"start_ns",animation.start},{"end_ns",animation.end}});
            }
            if(!counts.empty())counters["harmony_radar"]=std::move(counts);
        }
        if(oh_radar)for(const auto& frame:frame_refs[source]) {
            if(frame.platform!="harmony"||excluded_jank_thread(*store,frame.tid))continue;
            auto& row=directory.rows[frame.row];
            row.radar_observed=windows.count({frame.tid,frame.source_call})!=0;
            // The subsequent emission of a qualifying report promotes its callback to jank.
            if(row.detection_state<0)row.detection_state=0;
        }
        detector_diagnostics.emplace_back(Value(std::move(counters)));
    }
    // The Trace index is part of the key; identical TID/function IDs in two
    // sources are unrelated observations.
    if(mode=="jank_event_sync")for(const auto& bucket:radar) {
        check_cancelled(control);const auto source=std::get<0>(bucket.first);
        const auto tid=std::get<1>(bucket.first);const auto index=std::get<2>(bucket.first);
        if(source<sources.entries.size()&&sources.acquire(source).store) {
            const auto found=sources.acquire(source).store->functions.find(tid);
            if(found==sources.acquire(source).store->functions.end()||index>=found->second.size())continue;
            const auto& frame=found->second[index];FrameRef frame_ref{0,tid,bucket.second.vsync,
                frame.start(),frame.end(),static_cast<I>(index),frame.pid,frame.name(),"harmony"};
            const auto longest=std::max_element(bucket.second.events.begin(),bucket.second.events.end(),[](const Value& a,const Value& b){
                return a.at("skipped_frame_time_ns").integer()<b.at("skipped_frame_time_ns").integer();});
            const bool ui_stall=longest!=bucket.second.events.end();
            const I delay=ui_stall?longest->at("skipped_frame_time_ns").integer():0;
            if(frame.end()<(std::numeric_limits<I>::min)()+delay)
                throw std::runtime_error("Harmony radar skipped-time window start overflows int64");
            const I analysis_start=std::min(frame.start(),frame.end()-delay);
            const I analysis_end=std::max(frame.end(),bucket.second.render_end);
            auto metric=metric_record(sources.acquire(source),frame_ref,"jank_event_sync",analysis_start,analysis_end,0);
            const I source_call=function_identity(*sources.acquire(source).store,index,frame);
            const Value frame_identity=Array{Value(tid),Value(source_call),Value(frame.start()),Value(frame.end())};
            const auto source_id=text(sources.entries.at(source).descriptor.at("source_id"));
            const auto record_id=perfsage::unit::stable_identity("harmony-radar",
                Array{Value(source_id),frame_identity});
            const std::string radar_revision=ui_stall?
                "harmony-radar/ui-stall-skipped-gt100/4":"harmony-radar/ui-rs-stall-animation/3";
            set_metric_identity(metric,record_id,radar_revision);
            auto& scope=std::get<Object>(std::get<Object>(metric.data).at("scope").data);
            scope["detector"]="jank_event_sync";scope["platform"]="openharmony";
            scope["vsync_id"]=bucket.second.vsync>=0?Value(bucket.second.vsync):Value();
            scope["app_vsync_timestamp_ns"]=bucket.second.now>=0?Value(perfsage::microsecond_ns(bucket.second.now)):Value();
            scope["receive_vsync_start_ns"]=frame.start();scope["receive_vsync_end_ns"]=frame.end();
            scope["analysis_start_ns"]=analysis_start;scope["analysis_end_ns"]=analysis_end;
            scope["actual_frame_ns"]=analysis_end-frame.start();
            scope["analysis_window_basis"]="harmony_radar_frame";
            scope["frame_association"]=bucket.second.render_tid>=0?"rs_render_vsync":"harmony_callback";
            if(bucket.second.render_tid>=0) {
                scope["render_tid"]=bucket.second.render_tid;
                scope["rs_render_start_ns"]=bucket.second.cycle_start;
                scope["rs_render_end_ns"]=bucket.second.cycle_end;
            }
            Array hits=bucket.second.hits;
            I severity=0;
            std::set<std::string> bundles;
            for(const auto& hit:hits) {
                severity=std::max<I>(severity,hit.at("reported_ms").integer()*1000000);
                const auto bundle=text(hit.at("bundle_name"));
                if(!bundle.empty())bundles.insert(bundle);
            }
            if(bundles.size()==1) {
                scope["application"]=*bundles.begin();
                scope["application_identity_source"]="harmony_animation_bundle";
            }
            if(ui_stall) {
                scope["filter_type"]=longest->at("filter_type");
                scope["skipped_frame_time_ms"]=longest->at("skipped_frame_time_ms");
                scope["window_name"]=bucket.second.events.front().at("window_name");
                scope["page_name"]=bucket.second.events.front().at("page_name");
                scope["frame_association"]="receive_vsync_ancestor";
                scope["analysis_window_basis"]="skipped_time_or_actual_start_to_receive_end";
                scope["radar_events"]=bucket.second.events;
                hits.emplace_back(Object{{"kind","ui_stall"},{"count",1},{"reported_ms",longest->at("skipped_frame_time_ms")},
                    {"filter_type",longest->at("filter_type")},{"marker_ns",longest->at("start_ns")}});
                severity=delay;
            }
            scope["harmony_radar_hits"]=std::move(hits);
            scope["severity_window_ns"]=severity;
            auto& record=std::get<Object>(metric.data);
            record["calculation"]="one_reported_receive_vsync_frame; severity_is_not_frame_count";
            record["definition_revision"]=radar_revision;
            record["authority"]="trace_marker";
            record["duration_ns"]=ui_stall?frame.end()-analysis_start:severity;
            DetectedMetric candidate(std::move(metric));candidate.after_sources=true;
            emit_detected_metric(plan,directory,sources,frame_refs,control,std::move(candidate),pending);
            const auto diagnostic_index=source-only_source.value_or(0);
            if(diagnostic_index<detector_diagnostics.size()) {
                auto& diag=std::get<Object>(detector_diagnostics[diagnostic_index].data);
                ++std::get<I>(diag["harmony_qualifying_frames"].data);
                auto& page_counts=std::get<Object>(diag["harmony_page_counts"].data);
                const auto page=ui_stall?bucket.second.events.front().at("page_name"):Value();
                const auto page_key=page.null()||trim_space(text(page)).empty()?"页面未提供":trim_space(text(page));
                auto& count=page_counts[page_key];
                const I old=integer(count)?*integer(count):0;count=old+1;
            }
        }
    }
    // In AOSP/guest radar mode only a qualifying radar record is anomalous.
    // Absence, invalid counts and below-threshold records are normal frames;
    // classify once here so matching and operation statistics share the fact.
    if(mode=="jank_event_sync")for(std::size_t source=only_source.value_or(0);source<frame_refs.size()&&(!only_source||source==*only_source);++source) {
        check_cancelled(control);
        std::size_t visited=0;
        for(const auto& frame:frame_refs[source]) {
            if((visited++&4095)==0)check_cancelled(control);
            if(frame.platform!="aosp")continue;
            auto& row=directory.rows[frame.row];
            const auto window=directory.aosp_windows.find(frame.row);
            row.radar_observed=window!=directory.aosp_windows.end()&&window->second.jank_frames>=0;
            if(row.detection_state<0)row.detection_state=0;
        }
    }
    plan.diagnostics["jank_detection"]=Object{{"schema","native-jank-diagnostics/1"},
        {"mode",mode},{"sources",Value(std::move(detector_diagnostics))}};
}

void auto_present_fence_scopes(perfsage::unit::ScopePlan& plan,perfsage::unit::FrameDirectory& directory,
    const SourceSet& sources,const Value& range_input,const Value& detection,
    const std::vector<std::vector<FrameRef>>& frame_refs,const perfsage::unit::ControlView& control,
    std::optional<std::size_t> only_source={},std::vector<DetectedMetric>* pending=nullptr) {
    if(text(detection.at("mode"))!="present_fence")return;
    struct Signal {I id=0,time=0,tid=-1;double rate=0;bool active_known=true,virtual_display=false,idle=false,limited=false;std::string semantics;Value evidence=Value::object();};
    const auto* imported=optional_array(range_input,"present_fences");
    const Value& configured_rate=detection.at("fence_refresh_hz");
    double explicit_rate=0,tolerance=.20;
    if(const auto* n=integer(configured_rate))explicit_rate=*n;
    else if(const auto* n=real(configured_rate))explicit_rate=*n;
    else if(!configured_rate.null())throw std::runtime_error("fence_refresh_hz must be numeric");
    if((!configured_rate.null()&&explicit_rate<=0)||explicit_rate<0||explicit_rate>1000||!std::isfinite(explicit_rate))
        throw std::runtime_error("fence_refresh_hz is outside supported range");
    if(const auto* n=integer(detection.at("fence_period_tolerance")))tolerance=*n;
    else if(const auto* n=real(detection.at("fence_period_tolerance")))tolerance=*n;
    if(tolerance<0||tolerance>.5||!std::isfinite(tolerance))
        throw std::runtime_error("fence_period_tolerance must be between 0 and 0.5");
    auto parse_sequence=[](const Value& value,I& output) {
        if(const auto* n=integer(value)){output=*n;return output>=0;}
        if(const auto* s=string(value))return parse_decimal(*s,output);
        return false;
    };
    auto numeric_rate=[](const Value& value,double& output) {
        if(const auto* n=integer(value))output=*n;
        else if(const auto* n=real(value))output=*n;
        else return false;
        return std::isfinite(output)&&output>0&&output<=1000;
    };
    Array diagnostics;
    for(std::size_t source=only_source.value_or(0);source<sources.entries.size()&&(!only_source||source==*only_source);++source) {
        check_cancelled(control);const auto source_lease=sources.acquire(source);if(!source_lease.store)continue;
        std::map<std::string,std::vector<Signal>> waits,explicit_signals;
        static const std::regex wait_pattern(R"(^H:Waiting for PresentFence_([0-9]+)\s+([0-9]+)(?:\|.*)?$)",std::regex::icase);
        std::size_t visited=0;
        I invalid_wait_markers=0,invalid_signals=0,refresh_switch_pairs=0,
            activity_coverage_unproven_pairs=0,non_anomalous_policy_pairs=0,no_period_displays=0;
        for(const auto& thread:sources.acquire(source).store->function_threads())for(const auto& function:thread.second) {
            if((++visited&4095u)==0)check_cancelled(control);
            if(!function.closed||function.end()<=function.start())continue;
            std::smatch match;if(!std::regex_match(function.name(),match,wait_pattern))continue;
            I sequence=0,fence=0;if(!parse_decimal(match[2].str(),sequence)||!parse_decimal(match[1].str(),fence)) {
                ++invalid_wait_markers;continue;
            }
            waits[std::to_string(fence)].push_back({sequence,function.end(),thread.first,0,true,false,false,false,
                "wait_return_upper_bound",Value(Object{{"wait_start_ns",function.start()},{"wait_end_ns",function.end()}})});
        }
        if(const auto* stored=sources.acquire(source).store->metadata_family("present_signals"))if(const auto* rows=array(*stored))
            for(const auto& row:*rows) {
                const auto kind=text(row.at("fence_kind"));if(!kind.empty()&&kind!="present")continue;
                if(const auto* flag=std::get_if<bool>(&row.at("virtual_display").data);flag&&*flag)continue;
                I sequence=0,time=0;if(!parse_sequence(row.at("sequence_id"),sequence)||
                    !get_location_time(row,"signal_ns",time)){++invalid_signals;continue;}
                const auto display=python_string(row.at("display_id"));
                double rate=0;numeric_rate(row.at("refresh_hz"),rate);
                const auto active=row.at("active_range_known");const auto active_flag=std::get_if<bool>(&active.data);
                explicit_signals[display].push_back({sequence,time,-1,rate,active_flag?*active_flag:true,false,
                    std::get_if<bool>(&row.at("idle").data)&&*std::get_if<bool>(&row.at("idle").data),
                    std::get_if<bool>(&row.at("intentional_frame_limit").data)&&*std::get_if<bool>(&row.at("intentional_frame_limit").data),
                    "explicit_fence_signal",row});
            }
        if(imported)for(const auto& row:*imported) {
            const auto selected=source_by_identity(sources,row);if(!selected||*selected!=source)continue;
            if(text(row.at("fence_kind"))!="present")continue;
            if(const auto* flag=std::get_if<bool>(&row.at("virtual_display").data);flag&&*flag)continue;
            I sequence=0,time=0;if(!parse_sequence(row.at("sequence_id"),sequence)||
                !get_location_time(row,"signal_ns",time)){++invalid_signals;continue;}
            I tid=-1;get_int_any(row,{"thread_id","tid"},tid);
            const auto display=python_string(row.at("display_id"));
            double rate=0;numeric_rate(row.at("refresh_hz"),rate);
            const auto active=row.at("active_range_known");const auto active_flag=std::get_if<bool>(&active.data);
            Value evidence=row;
            if(row.at("unit").null()||text(row.at("unit"))=="ns")evidence["signal_ns"]=time;
            explicit_signals[display].push_back({sequence,time,tid,rate,active_flag?*active_flag:true,false,
                std::get_if<bool>(&row.at("idle").data)&&*std::get_if<bool>(&row.at("idle").data),
                std::get_if<bool>(&row.at("intentional_frame_limit").data)&&*std::get_if<bool>(&row.at("intentional_frame_limit").data),
                "explicit_fence_signal",std::move(evidence)});
        }
        std::set<std::string> displays;
        for(const auto& group:waits)displays.insert(group.first);
        for(const auto& group:explicit_signals)displays.insert(group.first);
        I signal_count=0,continuous_pairs=0,qualifying=0,associated=0,unattributed=0,ambiguous=0;
        for(const auto& display:displays) {
            check_cancelled(control);
            auto signals=explicit_signals.count(display)?explicit_signals[display]:waits[display];
            signal_count+=static_cast<I>(signals.size());
            std::stable_sort(signals.begin(),signals.end(),[](const auto& a,const auto& b){return a.time<b.time;});
            std::vector<I> gaps;
            for(std::size_t i=1;i<signals.size();++i)if(signals[i].id==signals[i-1].id+1&&signals[i].time>signals[i-1].time)gaps.push_back(signals[i].time-signals[i-1].time);
            continuous_pairs+=static_cast<I>(gaps.size());
            double period_ns=0;std::string period_source;
            if(explicit_rate>0){period_ns=std::floor(1000000.0/explicit_rate)*1000.0;period_source="configured_refresh_hz";}
            else if(gaps.size()>=4) {
                std::sort(gaps.begin(),gaps.end());const auto keep=std::max<std::size_t>(2,gaps.size()/3);
                if(keep%2)period_ns=gaps[keep/2];
                else period_ns=((gaps[keep/2-1]/1000+gaps[keep/2]/1000)/2)*1000;
                period_source="observed_short_present_intervals";
            } else {
                const auto rate=std::find_if(signals.begin(),signals.end(),[](const auto& signal){return signal.rate>0;});
                if(rate==signals.end()){++no_period_displays;continue;}
                period_ns=std::floor(1000000.0/rate->rate)*1000.0;period_source="explicit_signal_refresh_hz";
            }
            for(std::size_t i=1;i<signals.size();++i) {
                const auto& left=signals[i-1];const auto& right=signals[i];
                if(right.id!=left.id+1||right.time<=left.time)continue;
                if(left.rate>0&&right.rate>0&&left.rate!=right.rate){++refresh_switch_pairs;continue;}
                if(!left.active_known||!right.active_known){++activity_coverage_unproven_pairs;continue;}
                if(left.idle||right.idle||left.limited||right.limited){++non_anomalous_policy_pairs;continue;}
                const auto local_period=right.rate>0?std::floor(1000000.0/right.rate)*1000.0:period_ns;
                if(local_period<=0)continue;
                const auto gap=right.time-left.time;
                const auto slots=round_nonnegative_i64(static_cast<double>(gap)/local_period);
                if(slots<4||std::abs(static_cast<double>(gap)/local_period-static_cast<double>(slots))>tolerance)continue;
                ++qualifying;
                std::vector<const FrameRef*> candidates;
                for(const auto& frame:frame_refs[source])
                    if(frame.platform=="aosp"&&left.time<frame.end&&frame.end<=right.time)candidates.push_back(&frame);
                std::stable_sort(candidates.begin(),candidates.end(),[](const auto* a,const auto* b){
                    return std::tie(a->end,a->start,a->tid,a->identity,a->source_call)<
                           std::tie(b->end,b->start,b->tid,b->identity,b->source_call);
                });
                std::string association;I start=left.time,end=right.time,tid=right.tid>0?right.tid:left.tid;
                I vsync=-1;
                if(candidates.empty()){association="unattributed";++unattributed;}
                else if(candidates.size()!=1){association="ambiguous";++ambiguous;}
                else {association="unique_do_frame_ending_in_present_gap";start=candidates.front()->start;
                    end=candidates.front()->end;tid=candidates.front()->tid;vsync=candidates.front()->identity;++associated;}
                const auto source_id=text(sources.entries.at(source).descriptor.at("source_id"));
                const auto record=perfsage::unit::stable_identity("present-fence-jank",Array{
                    Value(source_id),Value(display),Value(left.id),Value(right.id),
                    tid>=0?Value(tid):Value(),vsync>=0?Value(vsync):Value()});
                Array candidate_proof;Value selected_frame;
                for(const auto* candidate:candidates)candidate_proof.emplace_back(Object{
                    {"thread_id",candidate->tid},{"frame_identity",candidate->identity>=0?Value(candidate->identity):Value()},
                    {"source_call",candidate->source_call},{"start_ns",candidate->start},{"end_ns",candidate->end},
                    {"name",candidate->name},{"process_id",candidate->process>=0?Value(candidate->process):Value()}});
                if(association=="unique_do_frame_ending_in_present_gap"&&!candidates.empty())
                    selected_frame=candidate_proof.front();
                auto signal_proof=[](const Signal& signal,const std::string& display_id){return Value(Object{
                    {"display_id",display_id},{"sequence_id",signal.id},{"timestamp_ns",signal.time},
                    {"thread_id",signal.tid>=0?Value(signal.tid):Value()},{"timestamp_semantics",signal.semantics},
                    {"refresh_hz",signal.rate>0?Value(signal.rate):Value()},{"evidence",signal.evidence}});};
                Object match_proof{{"status",association=="unique_do_frame_ending_in_present_gap"?"uniquely_associated":
                        association=="ambiguous"?"ambiguous":"unattributed"},
                    {"basis","aosp_do_frame_end_in_half_open_present_gap"},
                    {"candidate_count",static_cast<I>(candidates.size())},{"candidate_frames",Value(std::move(candidate_proof))},
                    {"selected_frame",selected_frame},
                    {"previous_signal",signal_proof(left,display)},{"next_signal",signal_proof(right,display)}};
                Object scope{{"detector","present_fence"},{"do_frame_vsync_id",vsync>=0?Value(vsync):Value()},
                    {"display_id",display},{"previous_fence_id",left.id},{"next_fence_id",right.id},
                    {"previous_fence_signal_ns",left.time},{"next_fence_signal_ns",right.time},
                    {"present_gap_ns",gap},{"estimated_period_ns",round_nonnegative_i64(local_period)},
                    {"period_source",period_source},{"missed_refresh_opportunities",static_cast<I>(slots)-1},
                    {"frame_association",association},{"timestamp_semantics",right.semantics},
                    {"presentation_status",right.semantics=="explicit_fence_signal"?"observed":"candidate"},
                    {"frame_association_quality","temporal_candidate_not_buffer_confirmed"},
                    {"application_match_proof",Value(std::move(match_proof))}};
                if(association!="unique_do_frame_ending_in_present_gap")
                    scope["fence_thread_id"]=tid>0?Value(tid):Value();
                auto metric=interval_metric(sources.acquire(source),"present_fence",record,
                    association=="unique_do_frame_ending_in_present_gap"?tid:0,start,end,
                    std::move(scope),association=="unique_do_frame_ending_in_present_gap"?"do_frame":"presentation_gap",
                    association=="unique_do_frame_ending_in_present_gap"?"affected_frames":"presentation_intervals");
                auto& metric_object=std::get<Object>(metric.data);
                metric_object["calculation"]=association=="unique_do_frame_ending_in_present_gap"?
                    "one_temporally_associated_application_frame_per_qualifying_present_gap":
                    "one_observed_presentation_interval; application_frame_unconfirmed";
                metric_object["authority"]=right.semantics;
                metric_object["period_ns"]=round_nonnegative_i64(local_period);
                metric_object["gap_ns"]=gap;
                if(association=="unique_do_frame_ending_in_present_gap") {
                    auto& metric_scope=std::get<Object>(metric_object.at("scope").data);
                    metric_scope["frame_identity"]=vsync;
                }
                DetectedMetric candidate(std::move(metric));candidate.fence_association=association;
                emit_detected_metric(plan,directory,sources,frame_refs,control,std::move(candidate),pending);
            }
        }
        plan.fence_quality.push(Object{{"source_index",std::int64_t(source)},
            {"signal_count",signal_count},{"continuous_pairs",continuous_pairs},
            {"qualifying_gaps",qualifying},{"associated_frames",associated},
            {"unattributed_gaps",unattributed},{"ambiguous_gaps",ambiguous},
            {"invalid_wait_markers",invalid_wait_markers},{"invalid_signals",invalid_signals},
            {"refresh_switch_pairs",refresh_switch_pairs},
            {"activity_coverage_unproven_pairs",activity_coverage_unproven_pairs},
            {"non_anomalous_policy_pairs",non_anomalous_policy_pairs},
            {"no_period_displays",no_period_displays}});
        diagnostics.emplace_back(Object{{"source_index",static_cast<I>(source)},
            {"source_id",sources.entries.at(source).descriptor.at("source_id")},
            {"signal_count",signal_count},{"continuous_pairs",continuous_pairs},
            {"qualifying_gaps",qualifying},{"associated_frames",associated},
            {"unattributed_gaps",unattributed},{"ambiguous_gaps",ambiguous},
            {"invalid_wait_markers",invalid_wait_markers},{"invalid_signals",invalid_signals},
            {"refresh_switch_pairs",refresh_switch_pairs},
            {"activity_coverage_unproven_pairs",activity_coverage_unproven_pairs},
            {"non_anomalous_policy_pairs",non_anomalous_policy_pairs},
            {"no_period_displays",no_period_displays}});
    }
    plan.diagnostics["present_fence_detection"]=Object{{"schema","native-present-fence-diagnostics/1"},
        {"sources",Value(std::move(diagnostics))}};
}

std::string lifecycle_name(const std::string& name,const std::string& token) {
    if(name==token)return token;
    // Trace marker wrappers can add a category prefix, but the lifecycle token
    // itself must remain an exact component of the marker name.
    const auto pos=name.find(token);
    if(pos==std::string::npos)return {};
    const auto before=pos==0?' ':name[pos-1];
    const auto after=pos+token.size()==name.size()?' ':name[pos+token.size()];
    if((std::isalnum(static_cast<unsigned char>(before))||before=='_')||
       (std::isalnum(static_cast<unsigned char>(after))||after=='_'))return {};
    return token;
}

std::string lowercase(std::string value) {
    std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return char(std::tolower(c));});
    return value;
}

bool startup_application_matches(const std::string& name,const std::string& filter) {
    return filter.empty()||lowercase(name).find(lowercase(filter))!=std::string::npos;
}

bool startup_shell_assistant(const std::string& value) {
    static const std::regex pattern(R"((^|[.\s#])shell_assistan(t)?($|[:\s]))",std::regex::icase);
    return std::regex_search(value,pattern);
}

bool startup_desktop_name(const std::string& value,const std::vector<std::string>& exclusions) {
    const auto normalized=lowercase(value);
    for(const auto& excluded:exclusions)if(normalized==lowercase(excluded))return true;
    static const std::regex pattern(R"((^|[.\s_])(launcher[0-9]*|desktop|sceneboard)($|[.\s_:]))",std::regex::icase);
    return std::regex_search(value,pattern);
}

bool startup_binder_worker(const std::string& value) {
    static const std::regex pattern(R"(^(binder|hwbinder)([:_\s]|$))",std::regex::icase);
    return std::regex_search(value,pattern);
}

struct StartupClick {
    I time=0,tid=0,pid=0,line=0,function_index=-1;
    std::string package,desktop_package;
    bool harmony=false;
};
struct GuestLaunch {
    I tid=0,pid=-1,activation=0,origin=0,upper=0,first=-1,stop=0;
    std::string application;
    bool focus_only=false;
    const Function* completion_focus=nullptr;
    Array lifecycle;
    std::set<I> owned_threads;
};

struct DesktopClickMatch {std::vector<std::size_t> choices;bool matched=false,explicit_package=false;};
std::vector<DesktopClickMatch> match_desktop_clicks(const std::vector<StartupClick>& clicks,
    const std::vector<GuestLaunch>& launches,I delay,const perfsage::unit::ControlView& control) {
    std::vector<std::vector<std::size_t>> edges(clicks.size());
    for(std::size_t i=0;i<clicks.size();++i) {
        check_cancelled(control);
        const auto& package=clicks[i].package;
        bool has_full_match=false;
        for(std::size_t j=0;j<launches.size();++j) {
            const auto& launch=launches[j];
            if(clicks[i].time>launch.activation||launch.activation-clicks[i].time>delay||
                (launch.first>=0&&clicks[i].time>=launch.first))continue;
            const bool full_match=!package.empty()&&package==launch.application;
            const bool truncated_match=matches_package_comm_suffix(launch.application,package);
            if(!package.empty()&&!full_match&&!truncated_match)continue;
            has_full_match|=full_match;
            edges[i].push_back(j);
        }
        if(has_full_match)edges[i].erase(std::remove_if(edges[i].begin(),edges[i].end(),[&](std::size_t j){
            return launches[j].application!=package;
        }),edges[i].end());
    }
    std::vector<DesktopClickMatch> output(launches.size());
    for(std::size_t i=0;i<edges.size();++i)for(const auto j:edges[i])output[j].choices.push_back(i);
    for(std::size_t j=0;j<output.size();++j) {
        auto& result=output[j];
        const auto priority=[&](std::size_t i) {
            const auto& package=clicks[i].package;
            return package.empty()?0:package==launches[j].application?2:1;
        };
        int best=0;
        for(const auto i:result.choices)best=std::max(best,priority(i));
        result.choices.erase(std::remove_if(result.choices.begin(),result.choices.end(),
            [&](std::size_t i){return priority(i)<best;}),result.choices.end());
        result.matched=result.choices.size()==1&&edges[result.choices[0]].size()==1;
        result.explicit_package=result.matched&&!clicks[result.choices[0]].package.empty();
    }
    return output;
}

I startup_click_delay(const Value& policy) {
    I result=5000000000LL;const auto& options=policy.at("startup_association");
    if(options.null())return result;
    const auto& value=options.at("max_click_to_launch_ms");
    if(value.null())return result;
    if(!numeric_ns(value,result,"ms")||result<=0||result>60000000000LL)
        throw std::invalid_argument("startup_association.max_click_to_launch_ms must be in (0, 60000]");
    return result;
}

std::vector<StartupClick> startup_desktop_clicks(const Store& store) {
    std::vector<std::pair<I,const Function*>> icons;
    std::set<I> desktop_pids;
    for(const auto& thread:store.function_threads())for(const auto& function:thread.second) {
        if(!function.closed||function.end()<function.start()||function.name().find("startSceneFromIcon")==std::string::npos)continue;
        const auto* process=store.process_id(thread.first);
        desktop_pids.insert(process?*process:thread.first);icons.emplace_back(thread.first,&function);
    }
    static const std::regex up_type(R"(\btype\s*[=:]\s*1\b)",std::regex::icase);
    static const std::regex package_re(R"(bundleName:\s*([^\s,]+))",std::regex::icase);
    using ClickKey=std::tuple<I,I,I>;
    std::map<ClickKey,StartupClick> unique;
    for(const auto& thread:store.function_threads()) {
        const auto* name=store.thread_name(thread.first);
        const auto* process=store.process_id(thread.first);
        const I pid=process?*process:thread.first;
        const bool scene_board=name&&lowercase(*name).find("sceneboard")!=std::string::npos;
        if(!desktop_pids.count(pid)&&!scene_board)continue;
        for(std::size_t index=0;index<thread.second.size();++index) {
            const auto& function=thread.second[index];
            if(!function.closed||function.end()<function.start()||
               function.name().find("DispatchTouchEvent")==std::string::npos||
               !std::regex_search(function.name(),up_type))continue;
            std::set<std::string> packages;
            for(const auto& icon:icons)if(icon.first==thread.first&&function.start()<=icon.second->start()&&
                icon.second->end()<=function.end()) {
                std::smatch match;if(std::regex_search(icon.second->name(),match,package_re))packages.insert(match[1].str());
            }
            StartupClick click;click.time=function.start();click.tid=thread.first;click.pid=pid;
            click.line=function.line;click.function_index=static_cast<I>(index);click.harmony=true;
            if(packages.size()==1)click.package=click.desktop_package=*packages.begin();
            unique[ClickKey{click.time,click.pid,click.tid}]=std::move(click);
        }
    }
    std::vector<StartupClick> output;output.reserve(unique.size());
    for(auto& item:unique)output.push_back(std::move(item.second));
    return output;
}

std::optional<I> aosp_render_frame_identity(const std::string& name) {
    static const std::regex render_frame_re(R"((?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)\s+([0-9]+)\b)",std::regex::icase);
    return capture(render_frame_re,name);
}

std::set<I> aosp_owned_render_threads(const Store& store,I main_tid,I process_id) {
    std::set<I> output;
    if(process_id<=0)return output;
    for(const auto& thread:store.thread_names())if(thread.first!=main_tid&&thread.second=="RenderThread") {
        const auto* owner=store.process_id(thread.first);
        if(owner&&*owner==process_id)output.insert(thread.first);
    }
    for(const auto& thread:store.function_threads()) {
        if(thread.first==main_tid)continue;
        const auto* owner=store.process_id(thread.first);
        if(!owner||*owner!=process_id)continue;
        bool has_render_frame=false;
        for(const auto& function:thread.second)
            if(function.closed&&aosp_render_frame_identity(function.name())) {has_render_frame=true;break;}
        if(has_render_frame)output.insert(thread.first);
    }
    return output;
}

Value aosp_first_completed_draw(const Store& store,I main_tid,I process_id,I anchor,I upper) {
    static const std::regex main_frame_re(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+([0-9]+)\b)",std::regex::icase);
    static const std::regex main_draw_re(R"(^\s*(?:H:)?(?:draw|performDraw)(?:\b|#))");
    struct Candidate {int rank=0;I start=0,end=0,tid=0,identity=-1,source_call=-1,source_line=-1;
        std::string name,association;};
    std::vector<Candidate> candidates;
    std::vector<std::pair<I,I>> main_frames;
    const auto& main_functions=store.function_rows(main_tid);
    for(const auto& function:main_functions) {
        if(!function.closed||function.end()<=function.start()||function.asynchronous||
           perfsage::non_stack_marker(function.name(),function.asynchronous)||
           function.start()<anchor||function.start()>=upper)continue;
        std::smatch match;I identity=-1;
        if(std::regex_search(function.name(),match,main_frame_re)&&parse_decimal(match[1].str(),identity))
            main_frames.emplace_back(identity,function.start());
        if(function.end()<=upper&&std::regex_search(function.name(),main_draw_re)) {
            const auto index=std::int64_t(&function-main_functions.data());
            candidates.push_back({1,function.start(),function.end(),main_tid,-1,index,function.line,function.name(),
                "application_main_thread_draw_fallback"});
        }
    }
    if(process_id>0)for(const auto& thread:store.function_threads()) {
        if(thread.first==main_tid)continue;
        const auto* owner=store.process_id(thread.first);
        if(!owner||*owner!=process_id)continue;
        const auto& name=thread.second;
        for(std::size_t index=0;index<name.size();++index) {
            const auto& function=name[index];if(!function.closed||function.end()<=function.start()||
               function.asynchronous||function.start()<anchor||function.start()>=upper||function.end()>upper||
               perfsage::non_stack_marker(function.name(),function.asynchronous))continue;
            const auto identity_value=aosp_render_frame_identity(function.name());
            if(!identity_value)continue;
            const I identity=*identity_value;
            std::size_t matching_main=0;
            for(const auto& frame:main_frames)
                if(frame.first==identity&&frame.second<=function.start())++matching_main;
            if(matching_main!=1)continue;
            candidates.push_back({0,function.start(),function.end(),thread.first,identity,
                static_cast<I>(index),function.line,function.name(),"unique_same_frame_id_doFrame_to_DrawFrames"});
        }
    }
    if(candidates.empty())return Object{{"status","not_observed"},
        {"reason","no_complete_linked_aosp_draw_in_observation"},
        {"presentation_claim",false}};
    const auto rank=std::min_element(candidates.begin(),candidates.end(),[](const auto& a,const auto& b){
        return a.rank<b.rank;
    })->rank;
    const Candidate* selected=nullptr;
    for(const auto& candidate:candidates)if(candidate.rank==rank&&(!selected||
        candidate.start<selected->start||
        (candidate.start==selected->start&&candidate.end>selected->end)||
        (candidate.start==selected->start&&candidate.end==selected->end&&
         std::tie(candidate.tid,candidate.source_call)<std::tie(selected->tid,selected->source_call))))
        selected=&candidate;
    if(!selected)return Object{{"status","not_observed"},{"presentation_claim",false}};
    return Object{{"status","observed"},{"thread_id",selected->tid},
        {"process_id",process_id>0?Value(process_id):Value()},
        {"frame_identity",selected->identity},{"source_call",selected->source_call},
        {"source_line",selected->source_line},{"start_ns",selected->start},{"end_ns",selected->end},
        {"name",selected->name},
        {"association",selected->association},{"timestamp_source","trace_function_end"},
        {"presentation_claim",false}};
}

Value aosp_first_frame_endpoint(const Store& store,const Value& draw,I main_tid,I process_id,
    I submission_ns,I lower,I upper) {
    static const std::regex swap_re(R"(\bswapBuffers\b|eglSwapBuffers)",std::regex::icase);
    if(text(draw.at("status"))=="observed") {
        const I source_call=draw.at("source_call").integer(-1);
        const I draw_end=draw.at("end_ns").integer(-1);
        if(text(draw.at("association"))=="unique_same_frame_id_doFrame_to_DrawFrames"&&process_id>0) {
            static const std::regex main_frame_re(R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+([0-9]+)\b)",std::regex::icase);
            std::map<I,std::vector<I>> main_frames;
            for(const auto& function:store.function_rows(main_tid)) {
                if(!function.closed||function.end()<=function.start()||function.asynchronous||
                   function.start()<lower||function.start()>=upper||
                   perfsage::non_stack_marker(function.name(),function.asynchronous))continue;
                std::smatch match;I identity=0;
                if(std::regex_search(function.name(),match,main_frame_re)&&parse_decimal(match[1].str(),identity))
                    main_frames[identity].push_back(function.start());
            }
            const Function* selected=nullptr;I selected_tid=-1,selected_index=-1;
            for(const auto& thread:store.function_threads()) {
                if(thread.first==main_tid)continue;
                const auto* owner=store.process_id(thread.first);if(!owner||*owner!=process_id)continue;
                const auto& render_rows=thread.second;
                for(std::size_t render_index=0;render_index<render_rows.size();++render_index) {
                    const auto& render=render_rows[render_index];
                    if(!render.closed||render.end()<=render.start()||render.asynchronous||
                       render.start()<lower||render.start()>=upper||render.end()>upper||
                       perfsage::non_stack_marker(render.name(),render.asynchronous))continue;
                    const auto identity=aosp_render_frame_identity(render.name());if(!identity)continue;
                    const auto main=main_frames.find(*identity);if(main==main_frames.end())continue;
                    const auto matches=std::count_if(main->second.begin(),main->second.end(),[&](I start){
                        return start<=render.start();
                    });
                    if(matches!=1)continue;
                    for(std::size_t index=0;index<render_rows.size();++index) {
                        const auto& row=render_rows[index];
                        if(!row.closed||row.end()<=row.start()||row.start()<render.start()||row.end()>render.end()||
                           row.start()<lower||row.end()>upper||row.asynchronous||
                           perfsage::non_stack_marker(row.name(),row.asynchronous)||!std::regex_search(row.name(),swap_re))continue;
                        const auto candidate_index=static_cast<I>(index);
                        if(!selected||row.end()<selected->end()||
                           (row.end()==selected->end()&&(row.start()<selected->start()||
                            (row.start()==selected->start()&&(thread.first<selected_tid||
                             (thread.first==selected_tid&&candidate_index<selected_index)))))) {
                            selected=&row;selected_tid=thread.first;selected_index=static_cast<I>(index);
                        }
                    }
                }
            }
            if(selected)return Object{{"status","observed"},{"kind","application_swapBuffers_fallback"},
                {"timestamp_ns",selected->end()},{"timestamp_source","AOSP_swapBuffers_end_RS_link_unavailable"},
                {"thread_id",selected_tid},{"source_call",selected_index},{"source_line",selected->line},
                {"draw_source_call",source_call},
                {"start_ns",selected->start()},{"end_ns",selected->end()},{"presentation_claim",false}};
        }
        if(draw_end>=lower&&draw_end<=upper)return Object{{"status","observed"},
            {"kind","application_draw_completed_fallback"},{"timestamp_ns",draw_end},
            {"timestamp_source","AOSP_draw_end_presentation_not_observed"},
            {"draw",draw},{"presentation_claim",false}};
        return Object{{"status","not_observed"},{"reason","draw_endpoint_outside_observation"},
            {"presentation_claim",false}};
    }
    if(submission_ns>=lower&&submission_ns<=upper)return Object{{"status","observed"},
        {"kind","application_QueuedBuffer_not_present_fence"},{"timestamp_ns",submission_ns},
        {"timestamp_source","application_buffer_submission"},{"presentation_claim",false}};
    return Object{{"status","not_observed"},{"reason","no_observed_application_frame_endpoint"},
        {"presentation_claim",false}};
}

// Desktop response is a separate witness from the application's first frame.
// A dispatcher PID is never a desktop owner and a nearby Fence is not a link.
void append_desktop_response(const Store& store,const StartupClick& click,I upper,Value& observation,
    const perfsage::unit::ControlView& control) {
    if(upper<=click.time)return;
    const auto point_value=[](const HarmonyPointRef& p){return Value(Object{{"thread_id",p.tid},
        {"source_call",static_cast<I>(p.index)},{"source_line",p.row->line},
        {"start_ns",p.row->start()},{"end_ns",p.row->end()},{"name",p.row->name()}});};
    HarmonyPresentationResult result;
    if(click.harmony) {
        // UP can flush several transactions synchronously before the next vsync.
        // Bind the first one to this dispatch, never substitute a later good frame.
        std::optional<HarmonyPointRef> receive;
        const auto& rows=store.function_rows(click.tid);
        const auto& dispatch=rows[click.function_index];
        std::vector<std::pair<perfsage::TransactionIdentity,HarmonyPointRef>> transactions;
        for(std::size_t i=0;i<rows.size();++i) {
            check_cancelled(control);
            const auto& fn=rows[i];
            if(!fn.closed||fn.asynchronous||fn.start()<click.time||fn.end()>upper)continue;
            const HarmonyPointRef point{click.tid,i,&fn};
            if(fn.name().find("ReceiveVsync")!=std::string::npos&&
               (!receive||fn.start()<receive->row->start()))receive=point;
            if(fn.end()>dispatch.end()||fn.name().find("MarshRSTransactionData")==std::string::npos)continue;
            const auto parent=harmony_find_ancestor(store,point,[](const Function& f){
                return f.name().find("DispatchTouchEvent")!=std::string::npos;});
            if(!parent||parent->row!=&dispatch)continue;
            std::vector<perfsage::TransactionIdentity> ids;
            if(!perfsage::transaction_identities(fn.name(),ids)||ids.size()!=1)return;
            if(ids[0].first==click.pid&&
               (transactions.empty()||fn.start()<transactions.front().second.row->start()))
                transactions.assign(1,{ids[0],point});
        }
        const bool direct=!transactions.empty();
        if(!direct&&!receive)return;
        if(!direct)for(std::size_t i=0;i<rows.size();++i) {
            const auto& fn=rows[i];
            if(!fn.closed||fn.asynchronous||fn.start()<receive->row->start()||fn.end()>receive->row->end()||
               fn.name().find("MarshRSTransactionData")==std::string::npos)continue;
            const HarmonyPointRef point{receive->tid,i,&fn};
            const auto parent=harmony_find_ancestor(store,point,[](const Function& f){
                return f.name().find("ReceiveVsync")!=std::string::npos;});
            std::vector<perfsage::TransactionIdentity> ids;
            if(parent&&parent->index==receive->index&&perfsage::transaction_identities(fn.name(),ids)&&ids.size()==1&&
               ids[0].first==click.pid)transactions.emplace_back(ids[0],point);
        }
        std::optional<HarmonyPointRef> cycle;
        Value submitted,consumed;
        for(const auto& tx:transactions) {
            std::vector<HarmonyPointRef> matches;
            std::size_t generations=0;
            for(const auto& thread:store.function_threads()) {
                check_cancelled(control);
                for(std::size_t i=0;i<thread.second.size();++i) {
                    const auto& fn=thread.second[i];
                    if(!fn.closed||fn.asynchronous||fn.start()<(direct?click.time:receive->row->start())||fn.start()>=upper)continue;
                    if(fn.name().find("MarshRSTransactionData")!=std::string::npos) {
                        std::vector<perfsage::TransactionIdentity> ids;
                        if(perfsage::transaction_identities(fn.name(),ids)&&
                           std::find(ids.begin(),ids.end(),tx.first)!=ids.end())++generations;
                    }
                    perfsage::RsTransactionSelection selection;
                    if(fn.start()>=tx.second.row->start()&&perfsage::rs_transaction_selection(fn.name(),selection)&&
                       std::find(selection.selected.begin(),selection.selected.end(),tx.first)!=selection.selected.end())
                        matches.push_back({thread.first,i,&fn});
                }
            }
            if(generations!=1||matches.size()!=1)continue;
            const auto rs=harmony_find_ancestor(store,matches[0],[](const Function& fn){
                return fn.name().find("ReceiveVsync")!=std::string::npos;});
            if(!rs)continue;
            if(cycle&&(cycle->tid!=rs->tid||cycle->index!=rs->index))return;
            cycle=rs;submitted=point_value(tx.second);consumed=point_value(matches[0]);
        }
        if(!cycle)return;
        result=harmony_first_application_presentation(store,click.pid,click.time,upper,&*cycle);
        if(result.timestamp_ns<0)return;
        if(!direct)result.evidence["desktop_receive"]=point_value(*receive);
        result.evidence["desktop_transaction"]=submitted;
        result.evidence["rs_command"]=consumed;
        result.evidence["rs_receive"]=point_value(*cycle);
        observation["response_evidence"]="desktop_receive_transaction_rs_fence_wait_end";
    } else {
        if(click.desktop_package.empty())return;
        std::set<I> owners;
        const std::string prefix="QueuedBuffer - "+click.desktop_package+"/";
        for(const auto marker:store.event_rows("instant_markers")) {
            check_cancelled(control);
            const I stamp=marker.at("timestamp_ns").integer(-1),pid=marker.at("process_id").integer(-1);
            if(pid>0&&stamp>=click.time&&stamp<upper&&text(marker.at("name")).rfind(prefix,0)==0)
                owners.insert(pid);
        }
        for(const auto& thread:store.function_threads()) {
            check_cancelled(control);const auto* pid=store.process_id(thread.first);
            if(!pid)continue;
            if(const auto* name=store.thread_name(thread.first);thread.first==*pid&&name&&*name==click.desktop_package)
                owners.insert(*pid);
            for(const auto& fn:thread.second)if(fn.start()>=click.time&&fn.start()<upper&&fn.name().rfind(prefix,0)==0)
                owners.insert(*pid);
        }
        if(owners.size()!=1)return;
        const I pid=*owners.begin();std::optional<HarmonyPointRef> selected;bool ambiguous=false;
        for(const auto& thread:store.function_threads()) {
            check_cancelled(control);const auto* owner=store.process_id(thread.first);
            if(!owner||*owner!=pid)continue;
            for(std::size_t i=0;i<thread.second.size();++i) {
                const auto& fn=thread.second[i];
                if(!fn.closed||fn.asynchronous||fn.end()<=fn.start()||fn.start()<click.time||fn.end()>upper||
                   lowercase(fn.name()).find("swapbuffers")==std::string::npos)continue;
                if(!selected||fn.end()<selected->row->end()) {selected=HarmonyPointRef{thread.first,i,&fn};ambiguous=false;}
                else if(fn.end()==selected->row->end()&&thread.first!=selected->tid)ambiguous=true;
            }
        }
        if(!selected||ambiguous)return;
        result={selected->row->end(),point_value(*selected)};
        result.evidence["status"]="observed";
        result.evidence["timestamp_source"]="desktop_owned_swapBuffers_end_fallback";
        result.evidence["presentation_claim"]=false;
        observation["desktop_application_process_id"]=pid;
        observation["response_evidence"]="desktop_owned_swapBuffers_fallback";
    }
    observation["response_ns"]=result.timestamp_ns;
    observation["response_endpoint"]=result.evidence;
}

Value startup_flow_from_milestones(const Value& milestones,I start,I end,const std::string& start_label) {
    struct Boundary {I time=0;std::string label;std::int64_t order=0;};
    std::vector<Boundary> boundaries{{start,start_label,-1}};
    if(const auto* rows=array(milestones))for(std::size_t index=0;index<rows->size();++index) {
        const I time=(*rows)[index].at("timestamp_ns").integer(-1);
        if(time<start||time>end||time<0)continue;
        const auto label=text((*rows)[index].at("name"));if(label.empty())continue;
        boundaries.push_back({time,label,static_cast<std::int64_t>(index)});
    }
    std::stable_sort(boundaries.begin(),boundaries.end(),[](const auto& a,const auto& b){
        return std::tie(a.time,a.order,a.label)<std::tie(b.time,b.order,b.label);
    });
    Array intervals;
    for(std::size_t index=1;index<boundaries.size();++index) {
        const auto& previous=boundaries[index-1];const auto& next=boundaries[index];
        if(next.time<=previous.time)continue;
        intervals.emplace_back(Object{{"start_ns",previous.time},{"end_ns",next.time},
            {"duration_ns",next.time-previous.time},{"start_boundary",previous.label},
            {"end_boundary",next.label},{"basis","observed_startup_milestone_boundaries"}});
    }
    return intervals;
}

bool startup_submission_owned(const Store& store,const perfsage::facts::MetadataRow& marker,I process) {
    if(process<=0)return false;
    if(marker.at("process_id").integer(-1)==process)return true;
    const I emitter=marker.at("emitter_tid").integer(-1);
    const auto* emitter_process=emitter>0?store.process_id(emitter):nullptr;
    return emitter_process&&*emitter_process==process;
}

void auto_guest_startup_scopes(perfsage::unit::ScopePlan& plan,const SourceSet& sources,
    std::size_t source_index,const std::vector<FrameRef>& frames,const std::string& application_filter,
    const std::vector<std::string>& desktop_exclusions,I click_delay_ns,bool stop_at_first_frame,
    bool complete_on_focus,const perfsage::unit::ControlView& control) {
    const auto store_lease=sources.acquire(source_index);const auto& store=*store_lease.store;
    const auto instant_markers=store.event_rows("instant_markers");
    const auto scopes_before=plan.scopes.size();
    std::vector<GuestLaunch> launches;
    std::map<I,std::vector<I>> render_threads_by_process;
    for(const auto& thread:store.thread_names())if(thread.second=="RenderThread") {
        const auto* process=store.process_id(thread.first);
        if(process)render_threads_by_process[*process].push_back(thread.first);
    }
    for(const auto& thread:store.function_threads()) {
        const auto* process=store.process_id(thread.first);if(!process)continue;
        if(std::any_of(thread.second.begin(),thread.second.end(),[](const auto& function){
            return function.closed&&aosp_render_frame_identity(function.name()).has_value();
        }))render_threads_by_process[*process].push_back(thread.first);
    }
    for(auto& row:render_threads_by_process) {
        auto& tids=row.second;std::sort(tids.begin(),tids.end());tids.erase(std::unique(tids.begin(),tids.end()),tids.end());
    }
    static const std::regex no_focus(R"((?:hasFocus|focused|focus)\s*[=:]\s*(?:false|0)\b)",std::regex::icase);
    for(const auto& thread:store.function_threads()) {
        check_cancelled(control);
        const I tid=thread.first;const auto* process=store.process_id(tid);
        const auto* name=store.thread_name(tid);const auto* process_name=process?store.thread_name(*process):nullptr;
        if((name&&(startup_shell_assistant(*name)||startup_binder_worker(*name)||startup_desktop_name(*name,desktop_exclusions)))||
           (process_name&&(startup_shell_assistant(*process_name)||startup_binder_worker(*process_name)||
                           startup_desktop_name(*process_name,desktop_exclusions))))continue;
        const auto& functions=thread.second;
        std::vector<const Function*> stages,focus,starts;
        for(const auto& function:functions)if(function.closed&&function.end()>=function.start()) {
            if(function.name()=="bindApplication"||function.name()=="activityStart"||function.name()=="activityResume")
                stages.push_back(&function);
            if(function.name().find("MSG_WINDOW_FOCUS_CHANGED")!=std::string::npos&&
               !std::regex_search(function.name(),no_focus))focus.push_back(&function);
        }
        auto order=[](const auto* a,const auto* b){return std::make_tuple(a->start(),a->end(),a->line)<std::make_tuple(b->start(),b->end(),b->line);};
        std::stable_sort(stages.begin(),stages.end(),order);std::stable_sort(focus.begin(),focus.end(),order);
        for(const auto* stage:stages)if(stage->name()=="activityStart")starts.push_back(stage);
        if(starts.empty())for(const auto* stage:stages)if(stage->name()=="activityResume")starts.push_back(stage);
        const bool focus_only=starts.empty();if(focus_only)starts=focus;
        for(std::size_t index=0,next=0;index<starts.size();index=next) {
            check_cancelled(control);const auto* started=starts[index];
            const I cap=started->start()>(std::numeric_limits<I>::max)()-10000000000LL?
                (std::numeric_limits<I>::max)():started->start()+10000000000LL;
            next=index+1;
            I upper=next<starts.size()?starts[next]->start():store.last;
            const auto active_focus=std::lower_bound(focus.begin(),focus.end(),started->start(),
                [](const Function* row,I stamp){return row->start()<stamp;});
            const Function* completion=nullptr;
            if(complete_on_focus) {
                upper=std::min(store.last,cap);
                if(active_focus!=focus.end()&&(*active_focus)->start()<=upper) {
                    completion=*active_focus;
                    upper=completion->start();
                }
                if(!focus_only)while(next<starts.size()&&starts[next]->start()<=upper)++next;
            }
            if(upper<started->start()||(!completion&&upper==started->start()))continue;
            const auto resume=std::find_if(stages.begin(),stages.end(),[&](const auto* row){
                return row->name()=="activityResume"&&started->start()<=row->start()&&row->start()<upper;});
            const bool has_focus=active_focus!=focus.end()&&(*active_focus)->start()<upper;
            if(resume==stages.end()&&!has_focus&&!completion)continue;
            I origin=started->start();
            if(index==0)for(const auto* row:stages)if(row->name()=="bindApplication"&&row->start()<=started->start())
                origin=row->start();
            const std::string application=name?*name:std::string();
            if(startup_shell_assistant(application)||startup_binder_worker(application)||
               startup_desktop_name(application,desktop_exclusions))continue;
            GuestLaunch launch;launch.tid=tid;launch.pid=process?*process:-1;
            launch.activation=started->start();launch.origin=origin;launch.upper=upper;
            launch.completion_focus=completion;
            if(complete_on_focus) {
                auto stage=std::lower_bound(stages.begin(),stages.end(),origin,
                    [](const Function* row,I stamp){return row->start()<stamp;});
                for(;stage!=stages.end()&&(*stage)->start()<upper;++stage)
                    launch.lifecycle.emplace_back(Object{{"name",(*stage)->name()},{"timestamp_ns",(*stage)->start()},
                        {"source_line",(*stage)->line},{"evidence_kind","application_lifecycle"}});
                if(completion)launch.lifecycle.emplace_back(Object{{"name",completion->name()},
                    {"timestamp_ns",completion->start()},{"source_line",completion->line},
                    {"evidence_kind","application_window_focus"}});
            }
            launch.application=application;launch.focus_only=focus_only;launch.owned_threads.insert(tid);
            if(process)if(const auto owners=render_threads_by_process.find(*process);owners!=render_threads_by_process.end())
                launch.owned_threads.insert(owners->second.begin(),owners->second.end());
            const I after=resume!=stages.end()?(*resume)->start():
                has_focus?(*active_focus)->start():started->start();
            for(const I owned_tid:launch.owned_threads)for(const auto& fn:store.function_rows(owned_tid)) {
                if(!fn.closed||fn.end()<fn.start()||fn.start()<after||fn.end()>upper)continue;
                const auto lower=lowercase(fn.name());
                if(fn.name().rfind("QueuedBuffer - ",0)!=0&&lower.find("swapbuffers")==std::string::npos)continue;
                if(launch.first<0||fn.end()<launch.first)launch.first=fn.end();
            }
            if(process)for(const auto marker:instant_markers) {
                const I stamp=marker.at("timestamp_ns").integer(-1);
                if(stamp<after||(complete_on_focus?stamp>upper:(next<starts.size()?stamp>=upper:stamp>upper))||
                   (launch.first>=0&&stamp>=launch.first)||
                   text(marker.at("name")).rfind("QueuedBuffer - ",0)!=0||
                   !startup_submission_owned(store,marker,*process))continue;
                launch.first=stamp;
            }
            launch.stop=!complete_on_focus&&launch.first>=0?launch.first:std::min(upper,cap);
            if(launch.stop>origin||(focus_only&&completion))launches.push_back(std::move(launch));
        }
    }
    const auto clicks=startup_desktop_clicks(store);
    const auto matches=match_desktop_clicks(clicks,launches,click_delay_ns,control);
    for(std::size_t j=0;j<launches.size();++j) {
        check_cancelled(control);const auto& launch=launches[j];const auto& choices=matches[j].choices;
        const bool matched=matches[j].matched;
        const std::string association_status=matched?"matched":choices.empty()?"unmatched":"ambiguous";
        if(launch.focus_only&&!matched) {
            plan.external_frame_resolution.push(Object{{"status","guest_focus_candidate_requires_unique_desktop_association"},
                {"source_index",std::int64_t(source_index)},{"main_thread_id",launch.tid},
                {"activation_ns",launch.activation},{"association_status",association_status}});
            continue;
        }
        if(!startup_application_matches(launch.application,application_filter))continue;
        Array candidate_times;for(const auto i:choices)candidate_times.emplace_back(clicks[i].time);
        Object association{{"status",association_status},{"candidate_clicks",std::int64_t(choices.size())},
            {"desktop_clicks_observed",I(clicks.size())},
            {"method",matched?(matches[j].explicit_package?"explicit_package":"unique_temporal_candidate"):"none"},
            {"max_click_to_launch_ns",click_delay_ns},{"clock_basis","same_source_trace"},
            {"candidate_times_ns",Value(std::move(candidate_times))}};
        I start=launch.origin;std::string start_evidence="application_lifecycle_start_not_input_up";
        if(matched) {
            const auto& click=clicks[choices[0]];start=click.time;start_evidence="harmony_desktop_UP_to_AOSP_launch";
            association["evidence_ref"]=Object{{"thread_id",click.tid},{"process_id",click.pid},
                {"source_line",click.line},{"function_index",click.function_index}};
        }
        const I draw_limit=launch.first>=0&&launch.first>(std::numeric_limits<I>::max)()-2000000000LL?
            (std::numeric_limits<I>::max)():launch.first>=0?launch.first+2000000000LL:launch.stop;
        const I endpoint_upper=complete_on_focus?launch.stop:std::min(store.last,draw_limit);
        const auto first_draw=aosp_first_completed_draw(store,launch.tid,launch.pid,launch.activation,endpoint_upper);
        const auto harmony_presentation=launch.pid>0?
            harmony_first_application_presentation(store,launch.pid,launch.activation,endpoint_upper):
            HarmonyPresentationResult{};
        Value first_frame_endpoint;
        if(complete_on_focus) {
            first_frame_endpoint=Object{{"status","not_observed"},{"reason","application_window_focus_not_observed"}};
            if(const auto* focus=launch.completion_focus)first_frame_endpoint=Object{
                {"status","observed"},{"kind","application_window_focus"},
                {"timestamp_ns",focus->start()},{"timestamp_source","window_focus_changed_start"},
                {"thread_id",launch.tid},{"source_line",focus->line},{"presentation_claim",false}};
        } else first_frame_endpoint=harmony_presentation.timestamp_ns>=0?
            Value(Object{{"status","observed"},{"kind","application_correlated_present_fence_wait_end"},
                {"timestamp_ns",harmony_presentation.timestamp_ns},{"timestamp_source","present_fence_wait_end"},
                {"presentation_claim",false}}):
            aosp_first_frame_endpoint(store,first_draw,launch.tid,launch.pid,launch.first,
                launch.activation,endpoint_upper);
        const I scope_end=first_frame_endpoint.at("status").text()=="observed"?
            first_frame_endpoint.at("timestamp_ns").integer():launch.stop;
        Array owned_render_ids;for(const auto owned_tid:launch.owned_threads)
            if(owned_tid!=launch.tid)owned_render_ids.emplace_back(owned_tid);
        Object presentation_links;
        if(harmony_presentation.timestamp_ns>=0)presentation_links.emplace("application",harmony_presentation.evidence);
        const auto& platform_detection=sources.entries[source_index].descriptor.at("application_platform_detection");
        Object observation{{"source_index",std::int64_t(source_index)},{"startup_platform","aosp"},
            {"application_environment",matched||(!platform_detection.null()&&
                platform_detection.at("android_application_environment").text()=="guest")?
                "guest":"unknown"},{"main_thread_id",launch.tid},
            {"owned_render_thread_ids",Value(std::move(owned_render_ids))},
            {"application_process_id",launch.pid>=0?Value(launch.pid):Value()},{"application_name",launch.application},
            {"start_ns",start},{"application_start_ns",launch.origin},{"activation_ns",launch.activation},
            {"response_ns",Value()},{"first_frame_ns",first_frame_endpoint.at("status").text()=="observed"?
                first_frame_endpoint.at("timestamp_ns"):Value()},
            {"first_frame_endpoint",first_frame_endpoint},{"presentation_links",Value(std::move(presentation_links))},
            {"end_ns",scope_end},{"start_evidence",start_evidence},{"desktop_association",Value(std::move(association))},
            {"first_draw_evidence",first_draw},
            {"first_draw_ns",first_draw.at("status").text()=="observed"?first_draw.at("end_ns"):Value()},
            {"first_frame_evidence",first_frame_endpoint.at("status").text()=="observed"?
                first_frame_endpoint.at("kind"):Value("not_observed")},
            {"response_evidence","desktop_presentation_not_observed"},
            {"completion_evidence",first_frame_endpoint.at("status").text()=="observed"?
                "not_observed":"startup_observation_end"},
            {"stop_at_first_frame_requested",stop_at_first_frame},
            {"presentation_endpoint_status",stop_at_first_frame&&harmony_presentation.timestamp_ns>=0?
                "observed_correlated_present_fence_wait_end":stop_at_first_frame&&
                (complete_on_focus?(launch.first>=0||first_draw.at("status").text()=="observed"):
                    first_frame_endpoint.at("status").text()=="observed")?
                "requires_correlated_presentation_evidence":stop_at_first_frame?
                "first_application_submission_not_observed":"not_requested"}};
        Value observed(std::move(observation));
        if(complete_on_focus) {
            observed["startup_milestones"]=Value(launch.lifecycle);
            if(launch.first>=0)observed["first_application_submission_ns"]=launch.first;
        }
        if(matched)append_desktop_response(store,clicks[choices[0]],scope_end,observed,control);
        std::set<I> owned=launch.owned_threads;owned.erase(launch.tid);
        add_scope(plan,source_index,launch.tid,start,scope_end,std::move(observed),
            "startup",frames,owned);
        plan.external_frame_resolution.push(Object{{"status",matched?"automatic_guest_startup_uniquely_associated":
                "automatic_guest_startup_association_unresolved"},{"source_index",std::int64_t(source_index)},
            {"scope_ordinal",std::int64_t(plan.scopes.size()-1)},{"main_thread_id",launch.tid},
            {"start_ns",start},{"end_ns",scope_end},{"desktop_association",association_status},
            {"first_application_submission_ns",launch.first>=0?Value(launch.first):Value()},
            {"first_draw_evidence",first_draw},
            {"first_frame_endpoint",first_frame_endpoint},
            {"presentation",harmony_presentation.timestamp_ns>=0?"correlated_present_fence_wait_end":"not_observed"}});
    }
    if(launches.empty()&&plan.scopes.size()==scopes_before)
        plan.external_frame_resolution.push(Object{{"status","guest_startup_candidate_not_observed"},
            {"source_index",std::int64_t(source_index)},
            {"reason","no_qualifying_aosp_lifecycle_or_focus_and_owned_submission_evidence"}});
}


// The automatic launch detector and a user-supplied startup window have
// different evidence contracts. This compact index borrows immutable facts;
// multiple windows reuse it instead of rescanning/recreating the Trace.
struct WindowStartupSourceIndex {
    struct Work {const Function* call;unsigned flags;};
    struct Submission {I end,tid,line;std::string name;};
    const Store* store;
    std::map<I,std::vector<Work>> work;
    std::map<I,std::vector<Submission>> submissions;
    explicit WindowStartupSourceIndex(const Store& input,const perfsage::unit::ControlView& control):store(&input) {
        static const std::regex life(R"(bindApplication|activityStart|activityResume|HandleLaunchApplication|JsAbilityStage::(?:LoadModule|OnCreate)|JsUIAbility::(?:Init|OnStart|OnSceneCreated|OnForeground))",std::regex::icase);
        static const std::regex frame(R"(Choreographer[#.]doFrame|OnVsyncEvent)",std::regex::icase);
        static const std::regex submit(R"((?:egl)?swapBuffers|QueuedBuffer|MarshRSTransactionData)",std::regex::icase);
        static const std::regex android(R"(bindApplication|activityStart|activityResume|Choreographer[#.]doFrame)",std::regex::icase);
        static const std::regex no_focus(R"((?:hasFocus|focused|focus)\s*[=:]\s*(?:false|0)\b)",std::regex::icase);
        std::size_t visited=0;
        for(const auto& thread:input.function_threads()) {
            const auto* pid=input.process_id(thread.first);if(!pid)continue;
            for(const auto& call:thread.second) {
                if((visited++&4095u)==0)check_cancelled(control);
                if(!call.closed||call.end()<call.start()||call.asynchronous||perfsage::non_stack_marker(call.name(),call.asynchronous))continue;
                unsigned flags=0;
                if(std::regex_search(call.name(),life))flags|=1;
                if(std::regex_search(call.name(),frame))flags|=2;
                if(call.name().find("MSG_WINDOW_FOCUS_CHANGED")!=std::string::npos&&!std::regex_search(call.name(),no_focus))flags|=4;
                if((flags&4)||std::regex_search(call.name(),android))flags|=8;
                if(flags&7)work[thread.first].push_back({&call,flags});
                if(std::regex_search(call.name(),submit))submissions[*pid].push_back({call.end(),thread.first,call.end_line,call.name()});
            }
        }
        for(const auto marker:input.event_rows("instant_markers")) {
            if((visited++&4095u)==0)check_cancelled(control);
            auto name=marker.at("name").text();
            if(!std::regex_search(name,submit))continue;
            const auto time=marker.at("timestamp_ns"),process=marker.at("process_id"),thread=marker.at("thread_id");
            const auto* stamp=integer(time);const auto* pid=integer(process);const auto* tid=integer(thread);
            if(!stamp||!pid||!tid)continue;
            const auto* owner=input.process_id(*tid);if(owner&&*owner!=*pid)continue;
            submissions[*pid].push_back({*stamp,*tid,marker.at("source_line").integer(-1),std::move(name)});
        }
        for(auto& item:work)std::stable_sort(item.second.begin(),item.second.end(),[](const auto& a,const auto& b){
            return std::make_tuple(a.call->start(),a.call->line)<std::make_tuple(b.call->start(),b.call->line);});
        for(auto& item:submissions)std::stable_sort(item.second.begin(),item.second.end(),[](const auto& a,const auto& b){
            return std::tie(a.end,a.tid,a.line)<std::tie(b.end,b.tid,b.line);});
    }
};

void window_startup_candidates(perfsage::unit::ScopePlan& output,const SourceSet& sources,
    std::size_t source,const Value& row,const std::vector<FrameRef>& frames,const Value& policy,
    const perfsage::unit::ControlView& control,WindowStartupIndexCache& cache) {
    const auto store_lease=sources.acquire(source);const auto& store=*store_lease.store;I begin=0,end=0;
    if(!get_time(row,"start_ns","start_us","start_ms",begin)||!get_time(row,"end_ns","end_us","end_ms",end)||end<=begin)return;
    auto& owned=cache[source];if(!owned)owned=std::make_shared<WindowStartupSourceIndex>(store,control);
    const auto platform=normalize_platform(sources.entries.at(source).descriptor,policy);
    static const std::regex system(R"(^(?:system_server|surfaceflinger|launcher|render_service|rsmain|(?:hw)?binder[:_]))",std::regex::icase);
    struct Candidate {I tid,pid,start;bool android;std::array<I,5> score;std::vector<WindowStartupSourceIndex::Work> work;
        std::vector<WindowStartupSourceIndex::Submission> submissions;};
    std::vector<Candidate> candidates;
    for(const auto& thread:owned->work) {
        check_cancelled(control);const auto* pid=store.process_id(thread.first);if(!pid)continue;
        const auto* name=store.thread_name(thread.first);const auto comm=name?*name:std::string();
        if(std::regex_search(comm,system)||startup_shell_assistant(comm)||startup_desktop_name(comm,{}))continue;
        Candidate candidate{thread.first,*pid,0,false,{}, {},{}};I lifecycle=0,frame_count=0,focus=0,first=(std::numeric_limits<I>::max)(),first_lifecycle=first;
        const auto first_work=std::lower_bound(thread.second.begin(),thread.second.end(),begin,
            [](const auto& item,I stamp){return item.call->start()<stamp;});
        for(auto position=first_work;position!=thread.second.end()&&position->call->start()<end;++position) {
            const auto& item=*position;candidate.work.push_back(item);first=std::min(first,item.call->start());
            if(item.flags&1){++lifecycle;first_lifecycle=std::min(first_lifecycle,item.call->start());}
            frame_count+=(item.flags&2)!=0;focus+=(item.flags&4)!=0;candidate.android|=(item.flags&8)!=0;
        }
        if(candidate.work.empty()||((platform=="harmony"||platform=="openharmony")&&candidate.android)||
            ((platform=="aosp"||platform=="guest")&&!candidate.android))continue;
        candidate.start=lifecycle?first_lifecycle:first;
        const auto submits=owned->submissions.find(*pid);
        if(submits!=owned->submissions.end()) {
            const auto first_submit=std::lower_bound(submits->second.begin(),submits->second.end(),candidate.start,
                [](const auto& item,I stamp){return item.end<stamp;});
            for(auto position=first_submit;position!=submits->second.end()&&position->end<=end;++position)
                candidate.submissions.push_back(*position);
        }
        candidate.score={focus>0,lifecycle>0,lifecycle,frame_count>0&&!candidate.submissions.empty(),frame_count};
        candidates.push_back(std::move(candidate));
    }
    if(candidates.empty())return;
    const auto requested=text(policy.at("application_name"));
    if(!requested.empty()&&std::any_of(candidates.begin(),candidates.end(),[&](const auto& candidate) {
        return requested_application_thread(store,candidate.tid,requested);
    }))candidates.erase(std::remove_if(candidates.begin(),candidates.end(),[&](const auto& candidate) {
        return !requested_application_thread(store,candidate.tid,requested);
    }),candidates.end());
    std::stable_sort(candidates.begin(),candidates.end(),[](const auto& a,const auto& b){
        if(a.score!=b.score)return a.score>b.score;return std::tie(a.start,a.tid)<std::tie(b.start,b.tid);});
    const auto top=candidates.front().score;
    for(const auto& candidate:candidates) {
        if(candidate.score!=top)break;
        Array milestones,render_threads;std::set<I> render_ids;
        for(const auto& item:candidate.work)if(item.call->start()>=candidate.start)
            milestones.emplace_back(Object{{"name",item.call->name()},{"timestamp_ns",item.call->start()},
                {"source_thread_id",candidate.tid},{"source_line",item.call->line},{"evidence_kind","window_application_work"}});
        Value endpoint=Object{{"status","not_observed"},{"reason","application_submission_not_observed_in_window"},{"presentation_claim",false}};
        for(const auto& submit:candidate.submissions)if(submit.tid!=candidate.tid)render_ids.insert(submit.tid);
        for(const auto tid:render_ids)render_threads.emplace_back(tid);
        if(!candidate.submissions.empty()) {
            const auto& submission=candidate.submissions.front();
            endpoint=Object{{"status","observed"},{"kind",candidate.android?"application_buffer_submission_not_present_fence":"application_RS_transaction_not_present_fence"},
                {"timestamp_ns",submission.end},{"thread_id",submission.tid},{"source_line",submission.line},
                {"name",submission.name},{"presentation_claim",false}};
            milestones.emplace_back(Object{{"name",submission.name},{"timestamp_ns",submission.end},
                {"source_thread_id",submission.tid},{"source_line",submission.line},{"evidence_kind","application_submission_not_presentation"}});
        }
        milestones.emplace_back(Object{{"name","window_end"},{"timestamp_ns",end},{"presentation_claim",false}});
        Value observation=row;
        observation["source_index"]=I(source);observation["startup_platform"]=candidate.android?"aosp":"harmony";
        const auto& platform_detection=sources.entries[source].descriptor.at("application_platform_detection");
        if(!platform_detection.null())observation["application_environment"]=candidate.android?
            platform_detection.at("android_application_environment"):Value("harmony");
        observation["main_thread_id"]=candidate.tid;observation["process_id"]=candidate.pid;
        observation["application_start_ns"]=candidate.start;observation["activation_ns"]=candidate.start;
        observation["start_ns"]=begin;observation["end_ns"]=end;
        observation["start_evidence"]="external_Excel_interval_start";observation["startup_discovery_basis"]="window_owned_work";
        observation["observed_application_name"]=store.thread_name(candidate.tid)?Value(*store.thread_name(candidate.tid)):Value();
        if(!text(policy.at("application_name")).empty())
            observation["application_name"]=observation.at("observed_application_name");
        observation["owned_render_thread_ids"]=std::move(render_threads);observation["startup_milestones"]=milestones;
        observation["first_frame_endpoint"]=endpoint;observation["first_frame_ns"]=endpoint.at("timestamp_ns");
        observation["response_evidence"]="not_observed";observation["completion_evidence"]="external_Excel_interval_end";
        observation["observation_end_evidence"]="user_window_end";
        observation["startup_flow"]=startup_flow_from_milestones(milestones,begin,end,"external_Excel_interval_start");
        add_scope(output,source,candidate.tid,begin,end,std::move(observation),"startup",frames);
    }
}

void bind_window_desktop_associations(perfsage::unit::ScopePlan& plan,const SourceSet& sources,
    const perfsage::unit::ScopePlan& discovered,const Value& policy,
    const perfsage::unit::ControlView& control,WindowStartupIndexCache& indices) {
    std::map<std::size_t,std::vector<std::size_t>> missing;
    for(std::size_t i=0;i<plan.scopes.size();++i) {
        const auto& scope=plan.scopes[i];
        if(scope.purpose=="startup"&&scope.observation.at("desktop_association").null())
            missing[scope.source_index].push_back(i);
    }
    for(const auto& group:missing) {
        check_cancelled(control);const auto store_lease=sources.acquire(group.first);const auto& store=*store_lease.store;
        auto& index=indices[group.first];if(!index)index=std::make_shared<WindowStartupSourceIndex>(store,control);
        std::vector<GuestLaunch> launches;std::map<std::pair<I,I>,std::size_t> identities;
        const auto add=[&](const perfsage::unit::ScopeDescriptor& scope) {
            I activation=scope.observation.at("activation_ns").integer(-1);
            if(activation<0)activation=scope.observation.at("lifecycle_seed_ns").integer(-1);
            if(activation<0) {
                std::set<I> known_activations;
                for(const auto& known:discovered.scopes)if(known.source_index==scope.source_index&&
                    known.tid==scope.tid&&known.end_ns>scope.start_ns&&known.start_ns<scope.end_ns)
                    known_activations.insert(known.observation.at("activation_ns").integer(known.start_ns));
                if(known_activations.size()==1)activation=*known_activations.begin();
            }
            if(activation<0) {
                const auto found=index->work.find(scope.tid);
                if(found!=index->work.end())for(const auto& item:found->second)
                    if(item.call->start()>=scope.start_ns&&item.call->start()<scope.end_ns) {activation=item.call->start();break;}
            }
            if(activation<0)activation=scope.start_ns;
            const auto key=std::make_pair(scope.tid,activation);const auto prior=identities.find(key);
            if(prior!=identities.end())return prior->second;
            GuestLaunch launch;launch.tid=scope.tid;launch.activation=activation;
            const auto* pid=store.process_id(scope.tid);launch.pid=pid?*pid:-1;
            launch.application=text(scope.observation.at("observed_application_name"));
            if(launch.application.empty())launch.application=text(scope.observation.at("application_name"));
            if(launch.application.empty())if(const auto* name=store.thread_name(scope.tid))launch.application=*name;
            launch.first=scope.observation.at("first_frame_ns").integer(-1);
            const auto ordinal=launches.size();identities.emplace(key,ordinal);launches.push_back(std::move(launch));return ordinal;
        };
        for(const auto& scope:discovered.scopes)if(scope.source_index==group.first)add(scope);
        for(const auto& scope:plan.scopes)if(scope.source_index==group.first&&scope.purpose=="startup")add(scope);
        const auto clicks=startup_desktop_clicks(store);const I delay=startup_click_delay(policy);
        const auto matches=match_desktop_clicks(clicks,launches,delay,control);
        for(const auto ordinal:group.second) {
            auto& scope=plan.scopes[ordinal];auto& observation=scope.observation;
            const auto& match=matches[add(scope)];Array times;
            for(const auto choice:match.choices)times.emplace_back(clicks[choice].time);
            Object association{{"status",match.matched?"matched":match.choices.empty()?"unmatched":"ambiguous"},
                {"candidate_clicks",I(match.choices.size())},{"desktop_clicks_observed",I(clicks.size())},
                {"method",match.matched?(match.explicit_package?"explicit_package":"unique_temporal_candidate"):"none"},
                {"clock_basis","same_source_trace"},{"max_click_to_launch_ns",delay},
                {"candidate_times_ns",std::move(times)},{"basis","window_owned_application_work"}};
            observation["response_ns"]=Value();observation["response_evidence"]="desktop_presentation_not_observed";
            if(match.matched) {
                const auto& click=clicks[match.choices[0]];
                association["evidence_ref"]=Object{{"thread_id",click.tid},{"process_id",click.pid},
                    {"source_line",click.line},{"function_index",click.function_index}};
                observation["desktop_click_thread_id"]=click.tid;observation["desktop_click_process_id"]=click.pid;
                if(click.harmony)observation["desktop_application_process_id"]=click.pid;
                if(click.harmony&&text(observation.at("startup_platform"))=="aosp")observation["application_environment"]="guest";
                append_desktop_response(store,click,scope.end_ns,observation,control);
            }
            observation["desktop_association"]=Value(std::move(association));
        }
    }
}

void auto_startup_scopes(perfsage::unit::ScopePlan& plan,const SourceSet& sources,
    const std::vector<std::vector<FrameRef>>& frame_refs,const Value& range_policy,
    const perfsage::unit::ControlView& control) {
    const auto& startup_config=range_policy.at("_native_startup_execution");
    const auto* startup_options=object(startup_config);
    std::string application_filter;
    if(startup_options&&!startup_config.at("application").null()) {
        const auto* filter=string(startup_config.at("application"));
        if(!filter)throw std::invalid_argument("_native_startup_execution.application must be a string or null");
        application_filter=*filter;
    }
    // Public application selection needs all default startup candidates.
    if(!text(range_policy.at("application_name")).empty())application_filter.clear();
    std::vector<std::string> desktop_exclusions;
    const auto& association_config=range_policy.at("startup_association");
    const auto* association=object(association_config);
    if(!association_config.null()&&!association)
        throw std::invalid_argument("startup_association must be an object");
    if(association&&!association_config.at("guest_desktop_names").null()) {
        const auto* exclusions=array(association_config.at("guest_desktop_names"));
        if(!exclusions)throw std::invalid_argument("startup_association.guest_desktop_names must be an array");
        for(const auto& item:*exclusions) {
            const auto* name=string(item);
            if(!name)throw std::invalid_argument("startup_association.guest_desktop_names entries must be strings");
            desktop_exclusions.push_back(*name);
        }
    }
    const I click_delay_ns=startup_click_delay(range_policy);
    bool stop_at_first_frame=false;
    if(startup_options&&!startup_config.at("stop_at_first_frame").null()) {
        const auto* enabled=std::get_if<bool>(&startup_config.at("stop_at_first_frame").data);
        if(!enabled)throw std::invalid_argument("_native_startup_execution.stop_at_first_frame must be a boolean");
        stop_at_first_frame=*enabled;
    }
    for(std::size_t source_index=0;source_index<sources.entries.size();++source_index) {
        check_cancelled(control);
        const auto& source=sources.acquire(source_index);if(!source.store)continue;
        const auto& store=*source.store;
        const auto platform=normalize_platform(source.descriptor,range_policy);
        auto declared_platform=text(source.descriptor.at("platform"));
        std::transform(declared_platform.begin(),declared_platform.end(),declared_platform.begin(),
            [](unsigned char c){return char(std::tolower(c));});
        const auto& platform_detection=source.descriptor.at("application_platform_detection");
        const bool guest=selected_platform(source.descriptor,range_policy)=="guest"||
            (declared_platform=="guest"&&platform_detection.null());
        const bool auto_guest=!platform_detection.null()&&
            platform_detection.at("android_application_environment").text()=="guest"&&platform!="harmony";
        if(guest||auto_guest||platform=="harmony"||platform=="openharmony")
            auto_guest_startup_scopes(plan,sources,source_index,frame_refs[source_index],application_filter,
                desktop_exclusions,click_delay_ns,stop_at_first_frame,guest||auto_guest,control);
        if(guest) {
            continue;
        }
        if(aosp_platform(platform)&&!auto_guest) {
            struct Lifecycle {I start,line;std::string name;};
            std::map<I,std::vector<Lifecycle>> by_thread;
            for(const auto& thread:store.function_threads()) {
                const auto* process=store.process_id(thread.first);
                // The AOSP automatic scanner uses application main-thread
                // lifecycle markers. Without the process identity, do not
                // equate a worker's same-named marker with an app launch.
                if(!process||*process!=thread.first||!app_thread(store,thread.first))continue;
                for(const auto& fn:thread.second)if(fn.closed&&fn.end()>=fn.start()) {
                    if(lifecycle_name(fn.name(),"activityStart")=="activityStart"||
                       lifecycle_name(fn.name(),"activityResume")=="activityResume"||
                       lifecycle_name(fn.name(),"bindApplication")=="bindApplication")
                        by_thread[thread.first].push_back({fn.start(),fn.line,fn.name()});
                }
            }
            const auto markers=store.event_rows("instant_markers");
            struct AospStartup {I tid,start,end,activation,first_buffer;std::set<I> owned_render_threads;Value first_draw,observation;};
            std::vector<AospStartup> aosp_startups;
            for(auto& item:by_thread) {
                auto& lifecycle=item.second;
                std::stable_sort(lifecycle.begin(),lifecycle.end(),[](const auto& a,const auto& b){
                    return std::tie(a.start,a.line,a.name)<std::tie(b.start,b.line,b.name);});
                for(std::size_t index=0;index<lifecycle.size();++index) {
                    if(lifecycle_name(lifecycle[index].name,"activityStart")!="activityStart")continue;
                    const auto tid=item.first;const auto* process=store.process_id(tid);if(!process)continue;
                    I upper=store.last;bool next_launch=false;
                    for(std::size_t next=index+1;next<lifecycle.size();++next)
                        if(lifecycle_name(lifecycle[next].name,"activityStart")=="activityStart") {
                            upper=lifecycle[next].start;next_launch=true;break;
                        }
                    const auto resume=std::find_if(lifecycle.begin()+std::ptrdiff_t(index+1),lifecycle.end(),[&](const auto& row){
                        return row.start<upper&&lifecycle_name(row.name,"activityResume")=="activityResume";
                    });
                    if(resume==lifecycle.end())continue;
                    I first_buffer=-1;std::string package;
                    for(const auto marker:markers) {
                        if(!startup_submission_owned(store,marker,*process))continue;
                        const auto timestamp=marker.at("timestamp_ns").integer(-1);
                        const auto marker_name=text(marker.at("name"));
                        static const std::string prefix="QueuedBuffer - ";
                        if(timestamp<resume->start||timestamp<0||
                           (next_launch?timestamp>=upper:timestamp>upper)||marker_name.rfind(prefix,0)!=0)continue;
                        auto candidate=marker_name.substr(prefix.size());
                        const auto suffix=candidate.find_first_of("/|#");
                        if(suffix!=std::string::npos)candidate.resize(suffix);
                        if(candidate.empty())continue;
                        if(first_buffer<0||timestamp<first_buffer){first_buffer=timestamp;package=candidate;}
                    }
                    // Existing AOSP startup semantics require an app-owned
                    // QueuedBuffer milestone; a lifecycle marker alone is not
                    // promoted to a complete startup candidate.
                    if(first_buffer<=lifecycle[index].start)continue;
                    if(startup_shell_assistant(package)||startup_desktop_name(package,desktop_exclusions))continue;
                    const auto started=lifecycle[index].start;
                    I start=started;
                    for(std::size_t prior=index;prior>0;--prior) {
                        if(lifecycle_name(lifecycle[prior-1].name,"bindApplication")=="bindApplication") {
                            start=lifecycle[prior-1].start;break;
                        }
                    }
                    const auto submission_end=first_buffer;
                    const I request_floor=started<(std::numeric_limits<I>::min)()+click_delay_ns?
                        (std::numeric_limits<I>::min)():started-click_delay_ns;
                    I startup_request=-1,request_line=-1;
                    for(const auto& thread:store.function_threads())for(const auto& fn:thread.second)
                        if(fn.closed&&lifecycle_name(fn.name(),"startActivityInner")=="startActivityInner"&&
                           request_floor<=fn.start()&&fn.start()<=started&&
                           fn.start()>startup_request){startup_request=fn.start();request_line=fn.line;}
                    const I response_anchor=startup_request>=0?startup_request:start;
                    I process_start=-1,process_start_line=-1;
                    static const std::regex process_start_re(R"(^(?:startProcess|Start proc):\s*([^\s|]+))");
                    for(const auto marker:markers) {
                        const auto timestamp=marker.at("timestamp_ns").integer(-1);
                        std::smatch match;const auto name=text(marker.at("name"));
                        if(timestamp<response_anchor||timestamp>start||!std::regex_search(name,match,process_start_re)||
                           match[1].str()!=package)continue;
                        if(process_start<0||timestamp<process_start) {
                            process_start=timestamp;process_start_line=marker.at("source_line").integer(-1);
                        }
                    }
                    Array startup_milestones;
                    for(const auto& event:lifecycle)if(start<=event.start&&event.start<=submission_end)
                        startup_milestones.emplace_back(Object{{"name",event.name},{"timestamp_ns",event.start},
                            {"source_thread_id",tid},{"source_line",event.line},
                            {"evidence_kind","application_lifecycle_marker"}});
                    if(startup_request>=0)startup_milestones.emplace_back(Object{{"name","startActivityInner"},
                        {"timestamp_ns",startup_request},{"source_line",request_line},
                        {"evidence_kind","system_start_request_marker"}});
                    if(process_start>=0)startup_milestones.emplace_back(Object{{"name","process_start"},
                        {"timestamp_ns",process_start},{"source_line",process_start_line},
                        {"evidence_kind","matching_package_process_marker"}});
                    startup_milestones.emplace_back(Object{{"name","QueuedBuffer"},
                        {"timestamp_ns",first_buffer},{"evidence_kind","application_buffer_submission"}});
                    const I draw_limit=first_buffer>(std::numeric_limits<I>::max)()-2000000000LL?
                        (std::numeric_limits<I>::max)():first_buffer+2000000000LL;
                    const I endpoint_upper=std::min(store.last,draw_limit);
                    const auto first_draw=aosp_first_completed_draw(store,tid,*process,started,endpoint_upper);
                    const auto first_frame_endpoint=aosp_first_frame_endpoint(store,first_draw,tid,*process,
                        first_buffer,started,endpoint_upper);
                    const I actual_end=first_frame_endpoint.at("status").text()=="observed"?
                        first_frame_endpoint.at("timestamp_ns").integer():first_buffer;
                    const auto owned_render_threads=aosp_owned_render_threads(store,tid,*process);
                    Array owned_render_ids;for(const auto owned_tid:owned_render_threads)owned_render_ids.emplace_back(owned_tid);
                    if(first_draw.at("status").text()=="observed")
                        startup_milestones.emplace_back(Object{{"name",first_draw.at("name")},
                            {"timestamp_ns",first_draw.at("end_ns")},
                            {"thread_id",first_draw.at("thread_id")},
                            {"frame_identity",first_draw.at("frame_identity")},
                            {"evidence_kind","completed_application_draw_not_presentation"}});
                    startup_milestones.erase(std::remove_if(startup_milestones.begin(),startup_milestones.end(),[&](const Value& item){
                        return item.at("timestamp_ns").integer(-1)>actual_end;
                    }),startup_milestones.end());
                    std::stable_sort(startup_milestones.begin(),startup_milestones.end(),[](const Value& a,const Value& b){
                        return a.at("timestamp_ns").integer()<b.at("timestamp_ns").integer();});
                    Object observation{{"source_index",std::int64_t(source_index)},
                        {"startup_platform","aosp"},{"main_thread_id",tid},{"process_id",*process},
                        {"start_ns",start},{"activation_ns",started},{"first_application_buffer_ns",first_buffer},
                        {"end_ns",actual_end},
                        {"application_name",package},{"start_evidence",start<started?"bindApplication":"activityStart"},
                        {"application_start_ns",start},
                        {"startup_request_ns",startup_request>=0?Value(startup_request):Value()},
                        {"process_start_ns",process_start>=0?Value(process_start):Value()},
                        {"startup_milestones",Value(std::move(startup_milestones))},
                        {"owned_render_thread_ids",Value(std::move(owned_render_ids))},
                        {"first_draw_evidence",first_draw},
                        {"first_draw_ns",first_draw.at("status").text()=="observed"?
                            first_draw.at("end_ns"):Value()},
                        {"first_frame_endpoint",first_frame_endpoint},
                        {"first_frame_ns",first_frame_endpoint.at("status").text()=="observed"?
                            first_frame_endpoint.at("timestamp_ns"):Value()},
                        {"first_frame_evidence",first_frame_endpoint.at("status").text()=="observed"?
                            first_frame_endpoint.at("kind"):Value("not_observed")},
                        {"response_evidence","not_observed"},{"completion_evidence","not_observed"},
                        {"stop_at_first_frame_requested",stop_at_first_frame},
                        {"presentation_endpoint_status",stop_at_first_frame?
                            "requires_correlated_presentation_evidence":"not_requested"}};
                    aosp_startups.push_back({tid,start,actual_end,started,first_buffer,owned_render_threads,first_draw,
                        Value(std::move(observation))});
                }
            }
            auto clicks=startup_desktop_clicks(store);
            if(clicks.empty()) {
                static const std::regex publish_action(R"(publishMotionEvent\(inputChannel=(.*?),\s*action=1\))",std::regex::icase);
                static const std::regex desktop_package_re(R"(([A-Za-z0-9_.]+)/)");
                using ClickKey=std::tuple<I,I,I>;
                std::map<ClickKey,StartupClick> unique_clicks;
                for(const auto& thread:store.function_threads())for(std::size_t index=0;index<thread.second.size();++index) {
                    const auto& function=thread.second[index];std::smatch match;
                    if(!function.closed||function.end()<function.start()||
                       !std::regex_search(function.name(),match,publish_action)||
                       lowercase(match[1].str()).find("launcher")==std::string::npos)continue;
                    StartupClick click;click.time=function.start();click.tid=thread.first;
                    const auto* process=store.process_id(thread.first);click.pid=process?*process:thread.first;
                    click.line=function.line;click.function_index=static_cast<I>(index);
                    std::smatch package_match;
                    const auto input_channel=match[1].str();
                    if(std::regex_search(input_channel,package_match,desktop_package_re))
                        click.desktop_package=package_match[1].str();
                    unique_clicks[ClickKey{click.time,click.pid,click.tid}]=std::move(click);
                }
                for(auto& item:unique_clicks)clicks.push_back(std::move(item.second));
                std::stable_sort(clicks.begin(),clicks.end(),[](const auto& a,const auto& b){
                    return std::tie(a.time,a.pid,a.tid,a.line,a.function_index)<
                           std::tie(b.time,b.pid,b.tid,b.line,b.function_index);});
            }
            std::vector<std::vector<std::size_t>> edges(clicks.size());
            std::vector<bool> explicit_package(clicks.size(),false);
            for(std::size_t click=0;click<clicks.size();++click) {
                for(std::size_t candidate=0;candidate<aosp_startups.size();++candidate) {
                    const auto& launch=aosp_startups[candidate];
                    if(clicks[click].time>launch.activation||launch.activation-clicks[click].time>click_delay_ns||
                       clicks[click].time>=launch.first_buffer)continue;
                    edges[click].push_back(candidate);
                }
                std::vector<std::size_t> exact;
                for(const auto candidate:edges[click])if(!clicks[click].package.empty()&&
                    clicks[click].package==text(aosp_startups[candidate].observation.at("application_name")))
                    exact.push_back(candidate);
                if(!exact.empty()){edges[click]=std::move(exact);explicit_package[click]=true;}
            }
            std::vector<std::vector<std::size_t>> reverse(aosp_startups.size());
            for(std::size_t click=0;click<edges.size();++click)for(const auto candidate:edges[click])
                reverse[candidate].push_back(click);
            for(std::size_t candidate=0;candidate<aosp_startups.size();++candidate) {
                check_cancelled(control);auto& launch=aosp_startups[candidate];auto choices=reverse[candidate];
                std::vector<std::size_t> exact;
                for(const auto click:choices)if(explicit_package[click])exact.push_back(click);
                if(!exact.empty())choices=std::move(exact);
                const bool matched=choices.size()==1&&edges[choices[0]].size()==1;
                const std::string association_status=matched?"matched":choices.empty()?"unmatched":"ambiguous";
                Array candidate_times;for(const auto click:choices)candidate_times.emplace_back(clicks[click].time);
                Object association{{"status",association_status},{"candidate_clicks",std::int64_t(choices.size())},
                    {"method",matched?(explicit_package[choices[0]]?"explicit_package":"unique_temporal_candidate"):"none"},
                    {"max_click_to_launch_ns",click_delay_ns},{"clock_basis","same_source_trace"},
                    {"candidate_times_ns",Value(std::move(candidate_times))}};
                I scope_start=launch.start;
                if(matched) {
                    const auto& click=clicks[choices[0]];
                    scope_start=click.time;
                    association["evidence_ref"]=Object{{"thread_id",click.tid},{"process_id",click.pid},
                        {"source_line",click.line},{"function_index",click.function_index},
                        {"source",click.harmony?"harmony_desktop_UP":"launcher_publishMotionEvent_ACTION_UP"}};
                    launch.observation["startup_milestones"].push(Object{{"name","launcher_UP"},
                        {"timestamp_ns",click.time},{"source_thread_id",click.tid},
                        {"source_line",click.line},{"evidence_kind",click.harmony?
                            "harmony_desktop_input_UP":"android_launcher_input_UP"}});
                    auto& milestones=launch.observation["startup_milestones"].items();
                    std::stable_sort(milestones.begin(),milestones.end(),[](const Value& a,const Value& b){
                        return a.at("timestamp_ns").integer()<b.at("timestamp_ns").integer();
                    });
                    if(click.harmony) {
                        launch.observation["desktop_platform"]="harmony";
                        launch.observation["application_environment"]="guest";
                        launch.observation["desktop_application_process_id"]=click.pid;
                        if(!click.desktop_package.empty())launch.observation["desktop_application_name"]=click.desktop_package;
                        launch.observation["start_evidence"]="harmony_desktop_UP_to_AOSP_launch";
                    } else {
                        if(!click.desktop_package.empty())launch.observation["desktop_application_name"]=click.desktop_package;
                        launch.observation["start_evidence"]="launcher_publishMotionEvent_ACTION_UP";
                    }
                    launch.observation["desktop_click_thread_id"]=click.tid;
                    launch.observation["desktop_click_process_id"]=click.pid;
                }
                launch.observation["start_ns"]=scope_start;
                launch.observation["desktop_association"]=Value(std::move(association));
                if(!platform_detection.null()&&launch.observation.at("application_environment").null())
                    launch.observation["application_environment"]=platform_detection.at("android_application_environment");
                if(matched)append_desktop_response(store,clicks[choices[0]],launch.end,launch.observation,control);
                launch.observation["startup_flow"]=startup_flow_from_milestones(
                    launch.observation.at("startup_milestones"),scope_start,launch.end,
                    matched?"launcher_UP":"application_work_start");
                // Filter only after association. Hiding another application
                // first could turn an ambiguous launcher gesture into a false
                // unique match.
                if(!startup_application_matches(text(launch.observation.at("application_name")),application_filter))
                    continue;
                add_scope(plan,source_index,launch.tid,scope_start,launch.end,launch.observation,
                    "startup",frame_refs[source_index],launch.owned_render_threads);
                plan.external_frame_resolution.push(Object{{"status",matched?
                        "automatic_aosp_startup_uniquely_associated":"automatic_aosp_startup_submission_scope"},
                    {"source_index",std::int64_t(source_index)},
                    {"scope_ordinal",std::int64_t(plan.scopes.size()-1)},
                    {"start_ns",scope_start},{"application_start_ns",launch.start},
                    {"first_application_buffer_ns",launch.first_buffer},
                    {"first_draw_evidence",launch.first_draw},
                    {"first_frame_endpoint",launch.observation.at("first_frame_endpoint")},
                    {"desktop_association",association_status},
                    {"presentation","not_observed"},{"completion","not_observed"}});
            }
        }
        if(harmony_platform(platform)) {
            std::map<I,std::vector<const Function*>> by_thread;
            struct HarmonyStartup {I tid,pid,start,activation,end,first_submit;std::string application;Value observation;};
            std::vector<HarmonyStartup> harmony_startups;
            for(const auto& thread:store.function_threads()) {
                const auto* process=store.process_id(thread.first);
                if(process&&*process!=thread.first)continue;
                const auto* thread_name=store.thread_name(thread.first);
                if(thread_name&&(startup_shell_assistant(*thread_name)||startup_binder_worker(*thread_name)))continue;
                for(const auto& fn:thread.second)if(fn.closed&&fn.end()>=fn.start()&&
                    (fn.name().find("JsUIAbility::OnStart")!=std::string::npos||
                     fn.name().find("JsUIAbility::OnForeground")!=std::string::npos))
                    by_thread[thread.first].push_back(&fn);
            }
            for(auto& item:by_thread) {
                auto& seeds=item.second;
                std::stable_sort(seeds.begin(),seeds.end(),[](const auto* a,const auto* b){return a->start()<b->start();});
                // A process/thread is not a launch occurrence. Keep foreground-only
                // launches unless an actual synchronous call ancestry proves that
                // this callback belongs to a uniquely observed OnStart invocation.
                const auto& functions=store.function_rows(item.first);
                struct StartupOwnership {
                    I launch=-1,transaction=-1;
                    bool under_start=false;
                    I occurrence() const {return launch>=0?launch:transaction;}
                };
                const auto ownership=[&](const Function& seed) {
                    StartupOwnership result;
                    I parent=seed.parent;std::size_t hops=0;
                    while(parent>=0&&std::uint64_t(parent)<functions.size()) {
                        check_cancelled(control);
                        if(++hops>functions.size())return StartupOwnership{};
                        const auto& ancestor=functions[std::size_t(parent)];
                        if(!ancestor.closed||ancestor.asynchronous||ancestor.tid!=seed.tid||
                           ancestor.start()>seed.start()||ancestor.end()<seed.end())
                            return StartupOwnership{};
                        if(ancestor.name().find("JsUIAbility::OnStart")!=std::string::npos)
                            result.under_start=true;
                        const auto split=ancestor.name().rfind("##");
                        if(split!=std::string::npos&&split+2<ancestor.name().size()) {
                            if(result.launch<0&&ancestor.name().find("HandleLaunchAbility")!=std::string::npos)
                                result.launch=parent;
                            if(result.transaction<0&&ancestor.name().find("UIAbilityThread::HandleAbilityTransaction")!=std::string::npos)
                                result.transaction=parent;
                        }
                        parent=ancestor.parent;
                    }
                    return result;
                };
                std::map<I,std::pair<std::size_t,I>> owning_starts;
                for(const auto* seed:seeds)if(seed->name().find("JsUIAbility::OnStart")!=std::string::npos) {
                    const auto owner=ownership(*seed);
                    if(owner.occurrence()>=0) {
                        auto& entry=owning_starts[owner.occurrence()];++entry.first;entry.second=seed->start();
                    }
                }
                seeds.erase(std::remove_if(seeds.begin(),seeds.end(),[&](const auto* seed){
                    if(seed->name().find("JsUIAbility::OnStart")!=std::string::npos)return false;
                    const auto owner=ownership(*seed);
                    if(owner.under_start)return true;
                    const auto started=owning_starts.find(owner.occurrence());
                    return owner.occurrence()>=0&&started!=owning_starts.end()&&started->second.first==1&&
                        started->second.second<=seed->start();
                }),seeds.end());
                for(std::size_t index=0;index<seeds.size();++index) {
                    check_cancelled(control);
                    const auto* seed=seeds[index];const auto tid=item.first;
                    const auto upper=index+1<seeds.size()?seeds[index+1]->start():store.last;
                    const auto* process=store.process_id(tid);
                    I startup_start=seed->start();
                    const I prior_floor=seed->start()<(std::numeric_limits<I>::min)()+3000000000LL?
                        (std::numeric_limits<I>::min)():seed->start()-3000000000LL;
                    for(const auto& lifecycle:store.function_rows(tid))if(lifecycle.closed&&
                        lifecycle.start()>=prior_floor&&lifecycle.start()<=seed->start()&&
                        (lifecycle.name().find("HandleLaunchApplication")!=std::string::npos||
                         lifecycle.name().find("JsAbilityStage::OnCreate")!=std::string::npos))
                        startup_start=std::min(startup_start,lifecycle.start());
                    std::string application_name;I launch_ability_start=(std::numeric_limits<I>::max)();
                    for(const auto& lifecycle:store.function_rows(tid))if(lifecycle.closed&&
                        lifecycle.start()>=startup_start&&lifecycle.start()<=seed->end()&&
                        lifecycle.name().find("HandleLaunchAbility")!=std::string::npos) {
                        if(const auto split=lifecycle.name().rfind("##");split!=std::string::npos&&
                           (application_name.empty()||lifecycle.start()<launch_ability_start)) {
                            launch_ability_start=lifecycle.start();
                            application_name=lifecycle.name().substr(split+2);
                            const auto end=application_name.find_first_of(" \t\r\n");
                            if(end!=std::string::npos)application_name.resize(end);
                        }
                    }
                    if(application_name.empty()) {
                        // Naming evidence may precede the measured OnStart scope.
                        // Keep its range unchanged: only reuse an owned ancestor
                        // or one unique completed launch in this lifecycle segment.
                        const Function* named_launch=nullptr;
                        const auto owner=ownership(*seed);
                        if(owner.launch>=0)named_launch=&functions[std::size_t(owner.launch)];
                        else if(seed->name().find("JsUIAbility::OnStart")!=std::string::npos) {
                            I naming_floor=prior_floor;
                            for(const auto& lifecycle:functions) {
                                check_cancelled(control);
                                if(!lifecycle.closed||lifecycle.asynchronous||lifecycle.tid!=tid||
                                   lifecycle.pid!=seed->pid||lifecycle.end()>seed->start())continue;
                                if(lifecycle.name().find("JsUIAbility::OnStart")!=std::string::npos||
                                   lifecycle.name().find("JsUIAbility::OnForeground")!=std::string::npos||
                                   lifecycle.name().find("JsUIAbility::OnStop")!=std::string::npos||
                                   lifecycle.name().find("JsUIAbility::OnDestroy")!=std::string::npos)
                                    naming_floor=std::max(naming_floor,lifecycle.end());
                            }
                            bool ambiguous=false;
                            for(const auto& lifecycle:functions) {
                                check_cancelled(control);
                                if(!lifecycle.closed||lifecycle.asynchronous||lifecycle.tid!=tid||
                                   lifecycle.pid!=seed->pid||lifecycle.end()<lifecycle.start()||
                                   lifecycle.start()<naming_floor||lifecycle.end()>seed->start()||
                                   lifecycle.name().find("HandleLaunchAbility")==std::string::npos)continue;
                                const auto split=lifecycle.name().rfind("##");
                                if(split==std::string::npos||split+2>=lifecycle.name().size())continue;
                                if(named_launch){ambiguous=true;break;}
                                named_launch=&lifecycle;
                            }
                            if(ambiguous)named_launch=nullptr;
                        }
                        // Explicit thread-incarnation boundaries must also
                        // separate naming, even when the numeric TID/PID is reused.
                        if(named_launch) {
                            const auto* lifetimes=std::get_if<Object>(&store.metadata.at("thread_lifecycles").data);
                            if(lifetimes) {
                                const auto life=lifetimes->find(std::to_string(tid));
                                const auto* rows=life==lifetimes->end()?nullptr:std::get_if<Array>(&life->second.data);
                                if(rows)for(const auto& row:*rows) {
                                    check_cancelled(control);
                                    if(!std::holds_alternative<Object>(row.data))continue;
                                    for(const auto* key:{"start_ns","end_ns"}) {
                                        const auto* boundary=std::get_if<I>(&row.at(key).data);
                                        if(named_launch&&boundary&&*boundary>named_launch->start()&&*boundary<=seed->start())
                                            named_launch=nullptr;
                                    }
                                }
                            }
                        }
                        if(named_launch&&named_launch->tid==tid&&named_launch->pid==seed->pid) {
                            application_name=named_launch->name().substr(named_launch->name().rfind("##")+2);
                            const auto end=application_name.find_first_of(" \t\r\n");
                            if(end!=std::string::npos)application_name.resize(end);
                        }
                        if(application_name.empty()) {
                            const auto* name=store.thread_name(tid);
                            application_name=name?*name:std::string();
                        }
                    }
                    if(startup_shell_assistant(application_name)||
                       startup_desktop_name(application_name,desktop_exclusions)||
                       !startup_application_matches(application_name,application_filter))continue;
                    I first_submit=-1;
                    for(const auto& thread:store.function_threads()) {
                        const auto* owner=store.process_id(thread.first);
                        if(thread.first!=tid&&(!process||!owner||*owner!=tid))continue;
                        for(const auto& fn:thread.second)if(fn.closed&&fn.end()>=fn.start()&&
                            fn.start()>=seed->start()&&fn.end()<=upper&&
                            (fn.name().find("MarshRSTransactionData")!=std::string::npos||
                             fn.name().find("FlushMessages")!=std::string::npos)&&
                            (first_submit<0||fn.end()<first_submit))first_submit=fn.end();
                    }
                    // Keep an incomplete startup scope only when its lifecycle
                    // interval has a real observed upper boundary. This records
                    // measured startup work without inventing a first frame.
                    const I ten_seconds=10000000000LL;
                    const I observation_cap=startup_start>(std::numeric_limits<I>::max)()-ten_seconds?
                        (std::numeric_limits<I>::max)():startup_start+ten_seconds;
                    const auto presentation=process?
                        harmony_first_application_presentation(store,*process,seed->start(),upper):
                        HarmonyPresentationResult{};
                    const auto end=presentation.timestamp_ns>=0?presentation.timestamp_ns:
                        first_submit>=0?first_submit:std::min(upper,observation_cap);
                    if(end<=startup_start)continue;
                    const bool presented=presentation.timestamp_ns>=0;
                    const I first_frame_ns=presented?presentation.timestamp_ns:first_submit;
                    const Value first_frame_endpoint=presented?Value(Object{
                        {"status","observed"},{"kind","application_correlated_present_fence_wait_end"},
                        {"timestamp_ns",presentation.timestamp_ns},{"timestamp_source","present_fence_wait_end"},
                        {"presentation_claim",false}}):first_submit>=0?Value(Object{
                        {"status","observed"},{"kind","application_RS_transaction_not_present_fence"},
                        {"timestamp_ns",first_submit},{"timestamp_source","application_RS_transaction_end"},
                        {"presentation_claim",false}}):Value(Object{{"status","not_observed"},
                        {"reason","no_application_submission_or_correlated_present_fence"},
                        {"presentation_claim",false}});
                    Object observation{{"source_index",std::int64_t(source_index)},
                        {"startup_platform","harmony"},{"main_thread_id",tid},
                        {"application_name",application_name},
                        {"start_ns",startup_start},{"application_start_ns",startup_start},
                        {"lifecycle_seed_ns",seed->start()},{"end_ns",end},
                        {"start_evidence",seed->name().find("JsUIAbility::OnStart")!=std::string::npos?
                            "JsUIAbility::OnStart":"JsUIAbility::OnForeground"},
                        {"first_frame_evidence",presented?"application_correlated_present_fence_wait_end":
                            first_submit>=0?"application_RS_transaction_not_present_fence":"not_observed"},
                        {"first_application_submission_ns",first_submit>=0?Value(first_submit):Value()},
                        {"first_frame_ns",first_frame_ns>=0?Value(first_frame_ns):Value()},
                        {"first_frame_endpoint",first_frame_endpoint},
                        {"presentation_links",presented?Value(Object{{"application",presentation.evidence}}):Value(Object{})},
                        {"response_evidence","not_observed"},{"completion_evidence","not_observed"},
                        {"stop_at_first_frame_requested",stop_at_first_frame},
                        {"presentation_endpoint_status",stop_at_first_frame&&presented?
                            "observed_correlated_present_fence_wait_end":stop_at_first_frame&&first_submit>=0?
                            "requires_correlated_presentation_evidence":stop_at_first_frame?
                            "first_application_submission_not_observed":"not_requested"}};
                    harmony_startups.push_back({tid,process?*process:-1,startup_start,seed->start(),end,
                        first_submit,application_name,Value(std::move(observation))});
                }
            }
            const auto clicks=startup_desktop_clicks(store);
            std::vector<std::vector<std::size_t>> click_edges(clicks.size());
            std::vector<std::vector<std::size_t>> launch_edges(harmony_startups.size());
            std::vector<bool> has_unidentified_click(harmony_startups.size(),false);
            constexpr I harmony_click_window_ns=3000000000LL;
            for(std::size_t click=0;click<clicks.size();++click) {
                if(!clicks[click].harmony)continue;
                for(std::size_t launch=0;launch<harmony_startups.size();++launch) {
                    const auto& candidate=harmony_startups[launch];
                    const I lower=candidate.start<(std::numeric_limits<I>::min)()+harmony_click_window_ns?
                        (std::numeric_limits<I>::min)():candidate.start-harmony_click_window_ns;
                    if(clicks[click].time<lower||clicks[click].time>candidate.activation)continue;
                    if(clicks[click].package.empty())has_unidentified_click[launch]=true;
                    else if(clicks[click].package==candidate.application) {
                        click_edges[click].push_back(launch);launch_edges[launch].push_back(click);
                    }
                }
            }
            for(std::size_t launch=0;launch<harmony_startups.size();++launch) {
                check_cancelled(control);auto& candidate=harmony_startups[launch];
                const auto& choices=launch_edges[launch];
                const bool matched=choices.size()==1&&click_edges[choices[0]].size()==1;
                const std::string association_status=matched?"matched":choices.empty()?
                    (has_unidentified_click[launch]?"unresolved_bundle_identity":"unmatched"):"ambiguous";
                Array candidate_times;for(const auto click:choices)candidate_times.emplace_back(clicks[click].time);
                Object association{{"status",association_status},{"candidate_clicks",std::int64_t(choices.size())},
                    {"method",matched?"explicit_bundle":"none"},
                    {"association_window_ns",harmony_click_window_ns},{"clock_basis","same_source_trace"},
                    {"candidate_times_ns",Value(std::move(candidate_times))}};
                I scope_start=candidate.start;
                if(matched) {
                    const auto& click=clicks[choices[0]];scope_start=click.time;
                    association["evidence_ref"]=Object{{"thread_id",click.tid},{"process_id",click.pid},
                        {"source_line",click.line},{"function_index",click.function_index}};
                    candidate.observation["desktop_platform"]="harmony";
                    candidate.observation["desktop_application_process_id"]=click.pid;
                    candidate.observation["desktop_application_name"]=click.desktop_package;
                    candidate.observation["desktop_click_thread_id"]=click.tid;
                    candidate.observation["desktop_click_process_id"]=click.pid;
                    candidate.observation["start_evidence"]="launcher_DispatchTouchEvent_UP_bundle_link";
                }
                candidate.observation["start_ns"]=scope_start;
                candidate.observation["desktop_association"]=Value(std::move(association));
                if(matched)append_desktop_response(store,clicks[choices[0]],candidate.end,candidate.observation,control);
                add_scope(plan,source_index,candidate.tid,scope_start,candidate.end,candidate.observation,
                    "startup",frame_refs[source_index]);
                plan.external_frame_resolution.push(Object{{"status",candidate.first_submit>=0?
                        "automatic_harmony_startup_submission_scope":"automatic_harmony_startup_without_submission"},
                    {"source_index",std::int64_t(source_index)},
                    {"scope_ordinal",std::int64_t(plan.scopes.size()-1)},
                    {"start_ns",scope_start},{"application_start_ns",candidate.start},
                    {"end_ns",candidate.end},
                    {"first_application_submission_ns",candidate.first_submit>=0?Value(candidate.first_submit):Value()},
                    {"first_frame_ns",candidate.observation.at("first_frame_ns")},
                    {"desktop_association",association_status},
                    {"presentation",candidate.observation.at("first_frame_evidence")},
                    {"completion","not_observed"}});
            }
        }
    }
}

} // namespace

namespace perfsage::unit {

Value operation_harmony_render_receipts(const Store& store,const std::vector<const FrameDirectoryRow*>& rows,
        const ControlView& control) {
    std::vector<FrameRef> refs;
    for(const auto* frame:rows)refs.push_back(FrameRef{0,frame->tid,frame->frame_identity,
        frame->start_ns,frame->end_ns,frame->source_call,-1,"","harmony"});
    Value result=Object{};
    for(const auto& [identity,detail]:harmony_frame_details(store,refs,0,control))
        if(!detail.transaction_associations.empty())
            result[std::to_string(identity.first)+":"+std::to_string(identity.second)]=detail.transaction_associations;
    return result;
}
Value locate_probe_metrics(const SourceSet& catalogue,const Value& metrics,const ControlView& control) {
    Array result;const auto* records=std::get_if<Array>(&metrics.data);if(!records)return result;
    for(const auto& metric:*records) {
        check_cancelled(control);Array locations;std::size_t matched=0;
        const auto* input=optional_array(metric,"locations");
        if(input)for(const auto& location:*input) {
            check_cancelled(control);Value identity=location;
            if(identity.at("side").null())identity["side"]=metric.at("side");
            const auto source=source_by_identity(catalogue,identity);I start=0,end=0;
            const bool readable=source&&text(catalogue.entries[*source].descriptor.at("status"))=="observed";
            const char* status=!source?"missing_trace_or_ambiguous":!readable?"source_unavailable":
                !get_location_time(location,"start",start)||!get_location_time(location,"end",end)||end<=start?
                "missing_range":"matched";
            if(std::string(status)=="matched")++matched;
            locations.emplace_back(Object{{"trace_id",location.at("trace_id")},{"status",status},
                {"source_id",source?catalogue.entries[*source].descriptor.at("source_id"):Value()}});
        }
        const char* status=locations.empty()?"unlocalized_aggregate":matched==locations.size()?"matched":matched?"partial":nullptr;
        result.emplace_back(Object{{"metric_id",metric.at("metric_id")},{"side",metric.at("side")},
            {"status",status?Value(status):locations.front().at("status")},{"locations",std::move(locations)}});
    }
    return result;
}


Value trace_frame_jank_features(const SourceSet& sources,const Value& detection,const ControlView& control,
    const std::set<std::pair<std::size_t,I>>* selected_threads) {
    validate_jank_period_ms(detection);constexpr auto period=marker_period_ms;Array output;std::set<std::tuple<std::size_t,I,I,I,I>> seen;
    I threshold=6;
    if(const auto* value=integer(detection.at("jank_frames_gt")))threshold=*value;
    if(const auto* value=integer(detection.at("radar_frames_gt")))threshold=*value;
    for(std::size_t source_index=0;source_index<sources.entries.size();++source_index) {
        check_cancelled(control);
        if(selected_threads) {
            const auto first=selected_threads->lower_bound({source_index,std::numeric_limits<I>::min()});
            if(first==selected_threads->end()||first->first!=source_index)continue;
        }
        const auto source=sources.acquire(source_index);
        if(!source.store)continue;
        for(const auto& thread:source.store->function_threads()) {
            const auto tid=thread.first;
            if(selected_threads&&!selected_threads->count({source_index,tid}))continue;
            if(excluded_jank_thread(*source.store,tid))continue;
            if(source.descriptor.at("auto_frame_groups").integer()&&
               (excluded_auto_frame_owner(*source.store,tid,true)||!application_frame_thread(*source.store,tid)))continue;
            const auto& rows=source.store->function_rows(tid);
            for(const auto& marker:rows) {
                check_cancelled(control);const auto count=aosp_jank_count(marker);
                if(!count)continue;
                const auto selected=containing_frame(rows,marker);if(!selected)continue;
                const auto& frame=rows[selected->index];const auto vsync=aosp_frame_vsync(frame.name());
                if(!vsync)continue;
                if(!seen.emplace(source_index,tid,frame.start(),frame.end(),*vsync).second)continue;
                const auto severity=jank_severity_ns(*count,period);
                output.emplace_back(Object{{"source_id",source.descriptor.at("source_id")},{"thread_id",tid},
                    {"frame_start_ns",frame.start()},{"frame_end_ns",frame.end()},{"frame_id",*vsync},{"jank_frames",*count},
                    {"jank_frame_period_ms",period},{"severity_window_ns",severity},
                    {"matching_duration_ns",severity},{"duration_source","jank_frames"},{"is_jank",*count>threshold},
                    {"severity_start_ns",marker.start()-severity},{"severity_end_ns",marker.start()},
                    {"marker_start_ns",marker.start()},{"marker_end_ns",marker.end()},
                    {"frame_association",selected->association}});
            }
        }
    }
    return output;
}

ScopePlan plan_scopes(const SourceSet& sources,const Value& range_input,
    const Value& range_policy,const ControlView& control) {
    if(!object(range_input))throw std::runtime_error("range_input must be an object");
    if(!object(range_policy))throw std::runtime_error("range_policy must be an object");
    const auto& jank=range_policy.at("jank_detection");
    if(!object(jank))throw std::runtime_error("range_policy.jank_detection must be an object");
    // M2 mode gate at the single native planning entry: it runs for every
    // request, including empty/invalid windows, so an unsupported mode is
    // rejected before any ledger or business work happens.
    std::string ledger_mode;
    if(const auto* analysis=object(range_policy.at("analysis_policy"))) {
        const auto ledger=analysis->find("presentation_ledger");
        if(ledger!=analysis->end())if(const auto* config=object(ledger->second)) {
            const auto mode=config->find("mode");
            if(mode!=config->end())ledger_mode=text(mode->second);
        }
    }
    if(ledger_mode.empty())ledger_mode="off";
    if(ledger_mode=="on")
        throw std::runtime_error("presentation_ledger mode=on is not supported before M5");
    if(ledger_mode!="off"&&ledger_mode!="diagnose")
        throw std::runtime_error("invalid presentation_ledger mode");
    SubstageTimings timing(control.execution_progress,"scope_plan");
    timing.next("scope_source_inventory");
    ScopePlan plan;plan.presentation_ledger_mode=ledger_mode;auto directory=std::make_shared<FrameDirectory>();plan.frames=directory;
    directory->diagnostics=Object{{"source_frame_completeness",Object{}}};
    plan.metrics=Value::array();plan.frame_inventory=Object{};plan.metric_associations=Value::array();
    plan.fence_quality=Value::array();plan.external_frame_resolution=Value::array();
    plan.fragment_inventory=Object{{"sources",Value::array()}};
    plan.diagnostics=Object{{"source_count",std::int64_t(sources.entries.size())},
        {"source_failures",Value::array()},{"scope_count",0},{"unresolved_count",0}};
    std::vector<std::vector<FrameRef>> frame_refs(sources.entries.size());
    std::vector<std::size_t> function_counts(sources.entries.size(),0),frame_counts(sources.entries.size(),0);
    std::vector<bool> has_frame_timeline(sources.entries.size(),false);
    directory->input_times.resize(sources.entries.size());
    directory->process_launches.resize(sources.entries.size());
    directory->window_owners.resize(sources.entries.size());
    directory->harmony_animations.resize(sources.entries.size());
    directory->harmony_windows.resize(sources.entries.size());
    struct SourceFrames {
        FrameDirectory::InputTimes input_times;
        std::vector<std::string> applications;
        std::vector<FrameDirectoryRow> rows;
        std::map<std::size_t,AospFrameWindow> windows;
        std::vector<FrameRef> refs;
        FrameScanStats stats;
        Value completeness=Object{{"scan_complete",false},{"incomplete_threads",Object{}}};
    };
    timing.next("scope_collect_frames");
    plan_source_lanes(sources.entries.size(),control,[&](std::size_t source) {
        SourceFrames result;
        const auto entry=sources.acquire(source);
        if(entry.store) {
            auto worker_control=control;worker_control.execution_progress=nullptr;
            result.refs=collect_frames(sources,source,normalize_platform(entry.descriptor,range_policy),
                result.applications,result.rows,result.windows,result.stats,worker_control,
                text(range_policy.at("application_name")),&result.completeness,
                text(range_input.at("kind")),result.input_times,directory->process_launches[source],
                directory->window_owners[source],directory->harmony_animations[source]);
            result.completeness["scan_complete"]=true;
        }
        return result;
    },[&](std::size_t source,SourceFrames result) {
        check_cancelled(control);
        const auto offset=directory->rows.size();
        directory->input_times[source]=std::move(result.input_times);
        std::vector<I> applications;
        for(auto& app:result.applications) {
            auto found=std::find(directory->applications.begin(),directory->applications.end(),app);
            if(found==directory->applications.end()) {
                applications.push_back(static_cast<I>(directory->applications.size()));
                directory->applications.push_back(std::move(app));
            } else applications.push_back(static_cast<I>(found-directory->applications.begin()));
        }
        for(auto& row:result.rows) {
            if(row.application_code>=0)row.application_code=applications.at(static_cast<std::size_t>(row.application_code));
            directory->rows.push_back(std::move(row));
        }
        for(auto& window:result.windows)directory->aosp_windows.emplace(offset+window.first,std::move(window.second));
        for(auto& ref:result.refs)ref.row+=offset;
        frame_refs[source]=std::move(result.refs);
        if(sources.entries[source].store)
            directory->diagnostics["source_frame_completeness"][std::to_string(source)]=std::move(result.completeness);
        timing.functions+=result.stats.functions;timing.receive_candidates+=result.stats.receive_candidates;
        timing.frame_regex_calls+=result.stats.frame_regex_calls;timing.marker_checks+=result.stats.marker_checks;
    });
    for(std::size_t source=0;source<sources.entries.size();++source) {
        timing.next("scope_source_acquire");
        check_cancelled(control);const auto& entry=sources.acquire(source);
        timing.next("scope_source_inventory");
        Object source_identity;
        for(const auto* key:{"source_id","sha256","side","clock_alignment","test_case_name","test_case_execution_id"})
            if(!entry.descriptor.at(key).null())source_identity.emplace(key,entry.descriptor.at(key));
        Object metadata{{"source_index",static_cast<I>(source)},
            {"identity",Value(std::move(source_identity))},
            {"status",entry.descriptor.at("status")},{"format",entry.descriptor.at("format")}};
        if(!entry.store) {
            auto& failures=std::get<Array>(plan.diagnostics["source_failures"].data);
            failures.push_back(Object{{"source_index",std::int64_t(source)},{"diagnostics",entry.diagnostics}});
            metadata["source_diagnostics"]=entry.diagnostics;
            metadata["fact_family_coverage"]=entry.diagnostics.at("fact_family_coverage");
            plan.fragment_inventory["sources"].push(Value(std::move(metadata)));continue;
        }
        for(const auto& thread:entry.store->function_threads())function_counts[source]+=thread.second.size();
        frame_counts[source]=frame_refs[source].size();
        // Record the capability while this source is already leased. A later
        // inapplicable presentation branch must not reopen the entire Store.
        has_frame_timeline[source]=!entry.store->event_rows("frame_timeline").empty();
        metadata["event_count"]=static_cast<I>(std::min<std::uint64_t>(entry.store->event_count,
            std::uint64_t((std::numeric_limits<I>::max)())));
        metadata["function_fragment_count"]=static_cast<I>(function_counts[source]);
        metadata["application_frame_count"]=static_cast<I>(frame_counts[source]);
        metadata["first_ns"]=entry.store->first;metadata["last_ns"]=entry.store->last;
        metadata["quality_count"]=static_cast<I>(std::min<std::uint64_t>(entry.store->quality_count,
            std::uint64_t((std::numeric_limits<I>::max)())));
        metadata["fact_family_coverage"]=entry.store->metadata.at("fact_family_coverage");
        if(text(entry.store->metadata.at("source_format"))=="perfetto_sqlite_export") {
            metadata["frame_timeline_import_status"]=entry.store->metadata.at("fact_capabilities").at("frame_timeline");
            if(!entry.store->metadata.at("frame_timeline_import_error").null())
                metadata["frame_timeline_import_error"]=entry.store->metadata.at("frame_timeline_import_error");
        }
        metadata["callstack_parent_diagnostics"]=entry.store->metadata.at("callstack_parent_diagnostics");
        if(!entry.diagnostics.null())metadata["source_diagnostics"]=entry.diagnostics;
        plan.fragment_inventory["sources"].push(Value(std::move(metadata)));
    }

    timing.next("scope_external_metrics");
    const auto* input=object(range_input);
    const auto* metrics=optional_array(range_input,"metrics");
    const auto kind=text(range_input.at("kind"));
    const auto detection_mode=text(jank.at("mode"));
    const bool configured_detector=!detection_mode.empty()&&detection_mode!="external";
    if(metrics)for(std::size_t i=0;i<metrics->size();++i) {
        check_cancelled(control);
        if(configured_detector&&object((*metrics)[i])&&text((*metrics)[i].at("metric_kind"))=="jank") {
            plan.metric_associations.push(Object{{"input_metric_index",std::int64_t(i)},
                {"status","superseded_by_configured_jank_detection"}});
            continue;
        }
        add_external_metric(plan,*directory,sources,(*metrics)[i],plan.metrics.items().size(),frame_refs,control);
    }
    // An explicit workbook authorizes its rows, including invalid/outside rows;
    // the configured ordinary detector must not create unrelated Trace scopes.
    timing.next("scope_auto_detectors");
    if(kind.empty()||kind=="trace") {
        const bool parallel_detection=control.workers>1&&sources.entries.size()>1&&
            (detection_mode=="frame_duration"||detection_mode=="frame_interval"||
             detection_mode=="jank_event_sync"||detection_mode=="trace_marker"||detection_mode=="present_fence");
        if(parallel_detection) {
            struct SourceDetection {
                decltype(directory->rs_cycles) rs_cycles;
                std::vector<DetectedMetric> metrics;
                std::vector<perfsage::unit::FrameThresholdSample> threshold_samples;
                std::optional<I> frame_duration_threshold_ns;
                Value diagnostics,fence_quality;
            };
            std::vector<SourceDetection> detected(sources.entries.size());
            plan_source_lanes(sources.entries.size(),control,[&](std::size_t source) {
                SourceDetection result;ScopePlan local;
                local.diagnostics=Object{};local.fence_quality=Array{};
                auto worker_control=control;worker_control.execution_progress=nullptr;
                // Directory storage is fixed for this phase. A detector only
                // updates detection_state on its own source's rows; all plan
                // appends and metric-to-frame associations happen after join.
                auto_duration_scopes(local,*directory,result.rs_cycles,sources,frame_refs,jank,worker_control,source,&result.metrics);
                auto_interval_scopes(local,*directory,sources,range_policy,frame_refs,worker_control,source,&result.metrics);
                auto_marker_scopes(local,*directory,sources,jank,frame_refs,worker_control,source,&result.metrics);
                auto_present_fence_scopes(local,*directory,sources,range_input,jank,frame_refs,worker_control,source,&result.metrics);
                result.threshold_samples=std::move(local.threshold_samples);
                result.frame_duration_threshold_ns=local.frame_duration_threshold_ns;
                result.diagnostics=std::move(local.diagnostics);result.fence_quality=std::move(local.fence_quality);
                return result;
            },[&](std::size_t source,SourceDetection result){detected[source]=std::move(result);});
            // The marker contract emits all immediate AOSP metrics before the
            // source/TID/call-ordered Harmony radar metrics. Preserve it even
            // when source completion arrives out of order.
            for(bool delayed:{false,true})for(auto& source:detected)for(auto& metric:source.metrics)
                if(metric.after_sources==delayed)
                    emit_detected_metric(plan,*directory,sources,frame_refs,control,std::move(metric),nullptr);
            for(auto& source:detected) {
                directory->rs_cycles.merge(source.rs_cycles);
                if(source.frame_duration_threshold_ns)
                    plan.frame_duration_threshold_ns=source.frame_duration_threshold_ns;
                plan.threshold_samples.insert(plan.threshold_samples.end(),
                    std::make_move_iterator(source.threshold_samples.begin()),
                    std::make_move_iterator(source.threshold_samples.end()));
                for(auto& row:source.fence_quality.items())plan.fence_quality.push(std::move(row));
                for(auto& diagnostic:std::get<Object>(source.diagnostics.data)) {
                    auto& target=plan.diagnostics[diagnostic.first];
                    if(target.null()) {target=std::move(diagnostic.second);continue;}
                    for(auto& row:diagnostic.second["sources"].items())target["sources"].push(std::move(row));
                }
            }
        } else {
            auto_duration_scopes(plan,*directory,directory->rs_cycles,sources,frame_refs,jank,control);
            auto_interval_scopes(plan,*directory,sources,range_policy,frame_refs,control);
            auto_marker_scopes(plan,*directory,sources,jank,frame_refs,control);
            auto_present_fence_scopes(plan,*directory,sources,range_input,jank,frame_refs,control);
        }
    }

    const auto* rows=optional_array(range_input,"rows");
    if(!rows)rows=optional_array(range_input,"windows");
    const auto* local_scopes=optional_array(range_input,"local_scopes");
    const bool has_startup_row=(rows&&std::any_of(rows->begin(),rows->end(),[](const Value& row){
        if(!object(row))return false;
        return text(row.at("kind"))=="startup"||!row.at("first_frame_us").null();
    }))||(local_scopes&&std::any_of(local_scopes->begin(),local_scopes->end(),[](const Value& row){
        if(!object(row))return false;
        return text(row.at("kind"))=="startup"||!row.at("first_frame_us").null();
    }));
    if((kind=="startup"||kind=="auto-startup")&&!has_startup_row&&(!rows||rows->empty()))
        auto_startup_scopes(plan,sources,frame_refs,range_policy,control);
    perfsage::unit::ScopePlan discovered_startups;
    const bool startup_windows=kind=="startup"&&rows&&!rows->empty();
    if(startup_windows) {
        Value discovery_policy=range_policy;
        if(!object(discovery_policy.at("_native_startup_execution")))discovery_policy["_native_startup_execution"]=Object{};
        discovery_policy["_native_startup_execution"]["application"]=Value();
        auto_startup_scopes(discovered_startups,sources,frame_refs,discovery_policy,control);
    }
    timing.next("scope_explicit_rows");
    WindowStartupIndexCache window_indices;
    WindowSubmissionIndexCache submission_indices;
    ContentPathIndexCache content_indices;
    std::map<std::size_t,std::map<I,std::shared_ptr<const perfsage::unit::ContentPathIndex>>> application_content_indices;
    HarmonyFrameDetailCache harmony_indices;
    FenceApplicationCache application_selections;
    BufferDependencyIndexCache buffer_indices;
    FramePresentationIndexCache ledger_frames;
    PresentSignalCache signal_facts;
    auto planning_residency=sources.residency?sources.residency->observe(&window_indices,[&](std::size_t index) {
        window_indices.erase(index);submission_indices.erase(index);content_indices.erase(index);
        application_content_indices.erase(index);
        buffer_indices.erase(index);ledger_frames.erase(index);signal_facts.erase(index);
    }):std::shared_ptr<void>();
    std::map<std::size_t,FenceWindowEndHistory> fence_history;
    std::map<std::size_t,std::size_t> row_sources;
    if(rows&&(kind=="fence-gap"||kind=="fence-window")) {
        std::map<std::size_t,std::vector<std::tuple<I,std::size_t,I>>> ordered;
        for(std::size_t n=0;n<rows->size();++n) {
            check_cancelled(control);const auto& requested=(*rows)[n];if(!object(requested))continue;
            const auto resolved=requested.at("time_basis").null()?requested:resolve_window_time_basis(sources,requested);
            const auto source=source_by_identity(sources,resolved);I a=0,b=0;
            if(!source||!get_time(resolved,"start_ns","start_us","start_ms",a)||
                !get_time(resolved,"end_ns","end_us","end_ms",b)||b<=a)continue;
            ordered[*source].emplace_back(a,n,b);row_sources.emplace(n,*source);
        }
        for(auto& entry:ordered) {
            check_cancelled(control);auto& values=entry.second;
            std::sort(values.begin(),values.end());auto& history=fence_history[entry.first];
            I maximum=(std::numeric_limits<I>::min)();
            for(const auto& value:values) {
                history.ranks.emplace(std::get<1>(value),history.starts.size());
                history.starts.push_back(std::get<0>(value));maximum=std::max(maximum,std::get<2>(value));
                history.prefix_ends.push_back(maximum);
            }
        }
    }
    if(rows)for(std::size_t n=0;n<rows->size();++n) {
        const auto found=row_sources.find(n);
        const auto* history=found==row_sources.end()?nullptr:&fence_history.at(found->second);
        add_explicit_row(plan,sources,(*rows)[n],frame_refs,range_policy,kind,control,
            startup_windows?&discovered_startups:nullptr,startup_windows?&window_indices:nullptr,&submission_indices,&content_indices,&harmony_indices,&application_selections,&buffer_indices,&ledger_frames,&signal_facts,
            history,history?history->ranks.at(n):0);
    }
    I catalogue_rows=0;
    if(local_scopes)for(const auto& row:*local_scopes) {
        // scope_catalog rows label observed frames; their business intervals
        // do not authorize a new root query. Keep explicit analysis intervals
        // and typed startup/window rows on their existing dispatch path.
        const bool explicit_range=object(row)&&(object(row.at("analysis_interval"))||!text(row.at("kind")).empty()||
            !row.at("first_frame_us").null());
        const bool business_catalogue=object(row)&&!explicit_range&&
            (!text(row.at("operation_name")).empty()||!text(row.at("operation_id")).empty()||
             !text(row.at("test_case_name")).empty()||!text(row.at("test_case_execution_id")).empty());
        if(business_catalogue){++catalogue_rows;continue;}
        add_explicit_row(plan,sources,row,frame_refs,range_policy,"trace",control);
    }
    plan.diagnostics["operation_catalogue_binding_only_rows"]=catalogue_rows;

    timing.next("scope_unlabelled");
    perfsage::unit::plan_unlabelled_scopes(plan,sources,range_input,range_policy,control);
    timing.next("scope_application_select");
    const auto& requested_application=range_policy.at("application_name");
    if(!requested_application.null()) {
        const auto* name=string(requested_application);
        if(!name||trim_space(*name).empty()||name->size()>512)
            throw std::invalid_argument("application_name must be a nonempty string up to 512 bytes");
        select_requested_application(plan,sources,frame_refs,*directory,kind,trim_space(*name),control);
    }

    timing.next("scope_finalize");
    std::optional<SubstageTimings> detail;
    if(performance_diagnostics_enabled()) {
        detail.emplace(control.execution_progress,"scope_finalize");
        detail->next("inventory_and_identity");
    }
    bind_window_desktop_associations(plan,sources,discovered_startups,range_policy,control,window_indices);
    // Preserve observed milestone boundaries on all startup platforms.
    for(auto& scope:plan.scopes)if(scope.purpose=="startup") {
        auto& observation=scope.observation;
        if(!observation.at("window").null()&&observation.at("response_ns").integer(-1)>=0&&
            observation.at("response_ns").integer()<scope.start_ns) {
            observation["response_ns"]=Value();observation["response_evidence"]="desktop_response_before_user_window";
        }
        Array milestones;if(const auto* existing=array(observation.at("startup_milestones")))milestones=*existing;
        const std::pair<const char*,const char*> fields[]={
            {"application_start_ns","application_start"},{"activation_ns","application_activation"},
            {"lifecycle_seed_ns","application_lifecycle"},{"first_application_submission_ns","application_submission"},
            {"first_draw_ns","application_draw"},{"first_frame_ns","application_frame_endpoint"}};
        for(const auto& field:fields)if(const auto* time=integer(observation.at(field.first));time&&
            *time>=scope.start_ns&&*time<=scope.end_ns) {
            if(std::none_of(milestones.begin(),milestones.end(),[&](const Value& item){return item.at("timestamp_ns").integer(-1)==*time;}))
                milestones.emplace_back(Object{{"name",field.second},{"timestamp_ns",*time},{"presentation_claim",false}});
        }
        milestones.erase(std::remove_if(milestones.begin(),milestones.end(),[&](const Value& item){
            const auto* time=integer(item.at("timestamp_ns"));return !time||*time<scope.start_ns||*time>scope.end_ns;
        }),milestones.end());
        if(!observation.at("window").null())milestones.emplace_back(Object{{"name","window_end"},{"timestamp_ns",scope.end_ns},{"presentation_claim",false}});
        if(observation.at("startup_flow").null()||!observation.at("window").null())
            observation["startup_flow"]=startup_flow_from_milestones(Value(milestones),scope.start_ns,scope.end_ns,
                text(observation.at("start_evidence")).empty()?"observed_startup_start":text(observation.at("start_evidence")));
        observation["startup_milestones"]=Value(std::move(milestones));
    }

    // An automatic Fence observation remains the original observed interval;
    // only the separately recorded actual frame work scope can reach earlier.
    if(const auto* quality=optional_array(range_input,"fence_quality"))for(const auto& row:*quality)plan.fence_quality.push(row);
    if(!input->empty()) {
        for(const auto& item:*input) {
            if(item.first=="kind"||item.first=="rows"||item.first=="windows"||item.first=="metrics"||item.first=="local_scopes"||item.first=="fence_quality")continue;
            if(item.first=="present_fences")plan.frame_inventory["present_fences"]=item.second;
        }
    }
    plan.frame_inventory["frame_count"]=std::int64_t(directory->rows.size());
    plan.frame_inventory["application_count"]=std::int64_t(directory->applications.size());
    plan.frame_inventory["unmeasured_frame_count"]=std::int64_t(std::count_if(directory->rows.begin(),directory->rows.end(),
        [](const FrameDirectoryRow& row){return row.detection_state<0;}));
    plan.frame_inventory["measured_normal_frame_count"]=std::int64_t(std::count_if(directory->rows.begin(),directory->rows.end(),
        [](const FrameDirectoryRow& row){return row.detection_state==0;}));
    plan.frame_inventory["observed_anomaly_frame_count"]=std::int64_t(std::count_if(directory->rows.begin(),directory->rows.end(),
        [](const FrameDirectoryRow& row){return row.detection_state==1;}));
    Array source_counts;std::vector<std::array<I,4>> counts(sources.entries.size());
    std::vector<std::set<std::string>> applications(sources.entries.size());
    const bool count_platforms=range_policy.at("_auto_frame_groups").integer()&&
        (detection_mode=="frame_duration"||detection_mode=="frame_interval"||detection_mode=="jank_event_sync");
    std::array<I,3> platform_frames{};
    for(const auto& frame:directory->rows) {
        auto& values=counts.at(frame.source_index);++values[0];
        if(count_platforms&&frame.source_call>=0)++platform_frames.at(frame.frame_platform);
        ++values[frame.detection_state<0?1:frame.detection_state==0?2:3];
        if(frame.application_code>=0&&std::size_t(frame.application_code)<directory->applications.size())
            applications[frame.source_index].insert(directory->applications[std::size_t(frame.application_code)]);
    }
    for(std::size_t source=0;source<sources.entries.size();++source) {
        Array names;for(const auto& name:applications[source])names.emplace_back(name);
        source_counts.emplace_back(Object{{"source_id",sources.entries.at(source).descriptor.at("source_id")},
            {"frame_count",counts[source][0]},{"unmeasured_frame_count",counts[source][1]},
            {"measured_normal_frame_count",counts[source][2]},{"observed_anomaly_frame_count",counts[source][3]},
            {"applications",std::move(names)}});
        if(const auto* checks=array(plan.frame_inventory.at("application_checks"));checks&&source<checks->size())
            source_counts.back()["application_check"]=(*checks)[source];
    }
    plan.frame_inventory["source_counts"]=std::move(source_counts);
    if(count_platforms)plan.frame_inventory["detected_frame_counts_by_platform"]=Object{
        {"guest",platform_frames[1]},{"harmony",platform_frames[2]}};
    Array application_names;for(const auto& name:directory->applications)application_names.emplace_back(name);
    plan.frame_inventory["applications"]=std::move(application_names);
    // Preserve the old Trace-owned application inference before comparison and
    // population planning. A missing business label must not discard the
    // recorded frame emitter; a placeholder is not an application identity.
    using CaseKey=std::tuple<std::string,std::string,std::string,std::string>;
    std::map<CaseKey,std::set<std::string>> jank_names;
    std::vector<std::pair<CaseKey,ScopeDescriptor*>> unnamed;
    for(auto& scope:plan.scopes) {
        if(scope.source_index>=sources.entries.size()||!sources.acquire(scope.source_index).store)continue;
        const auto store_lease=sources.acquire(scope.source_index);const auto& store=*store_lease.store;
        const auto valid=[](const Value& value){const auto name=text(value);return !name.empty()&&name!="<...>";};
        const auto* name=store.thread_name(scope.tid);
        if(!name||name->empty()||*name=="<...>")continue;
        scope.observation["thread_name"]=*name;
        std::string process;
        if(const auto* pid=store.process_id(scope.tid)) {
            const auto* process_name=store.thread_name(*pid);
            if(*name=="main"||(process_name&&*process_name=="main")) {
                process=process_package(store.metadata,*pid);
                if(!process.empty()) {
                    scope.observation["process_name"]=process;
                    if(*name=="main")name=&process;
                }
            } else if(process_name&&!process_name->empty()&&*process_name!="<...>")scope.observation["process_name"]=*process_name;
        }
        Value* metric=&scope.observation;
        if(object(scope.observation.at("metric")))metric=&scope.observation["metric"];
        if(!object(metric->at("scope")))(*metric)["scope"]=Object{};
        auto& business_scope=(*metric)["scope"];
        const auto& desc=sources.entries[scope.source_index].descriptor;
        const auto case_name=text(desc.at("test_case_name"));
        if(scope.purpose=="jank"&&!case_name.empty()&&(*name=="main"||facts::package_label(*name))&&
           !excluded_jank_thread(store,scope.tid)&&!excluded_auto_frame_owner(store,scope.tid,false)) {
            const auto platform=text(business_scope.at("platform"));
            CaseKey key{text(desc.at("side")),case_name,platform=="openharmony"?"harmony":"aosp",
                        text(business_scope.at("application_environment"))};
            if(*name=="main")unnamed.emplace_back(key,&scope);
            else jank_names[key].insert(*name);
        }
        if(valid(business_scope.at("application"))||valid(business_scope.at("app"))||valid(business_scope.at("app_name")))continue;
        if(kind=="trace"&&scope.purpose=="jank"&&!facts::package_label(*name)&&
           !render_service_name(name)&&!sceneboard_name(name)) {
            business_scope["frame_application"]=Object{{"status","unknown"},{"recorded_name",*name}};
            continue;
        }
        business_scope["application"]=*name;
        business_scope["application_identity_source"]=name==&process?"trace_process_name":"trace_main_thread_name";
    }
    for(const auto& [key,scope]:unnamed) {
        auto peers=jank_names.find(key);
        const char* source="same_case_jank";
        if(peers==jank_names.end()&&std::get<0>(key)=="target") {
            auto baseline=key;
            std::get<0>(baseline)="baseline";
            peers=jank_names.find(baseline);
            source="baseline_case_jank";
        }
        if(peers==jank_names.end()||peers->second.size()!=1)continue;
        const auto& name=*peers->second.begin();
        auto& observation=scope->observation;
        auto& metric=object(observation.at("metric"))?observation["metric"]:observation;
        metric["scope"]["frame_application"]=Object{{"status","inferred"},{"application",name},
            {"recorded_name","main"},{"name_source",source}};
        // Keep the recorded thread name. The operation can resolve a different owner.
    }
    // A residency callback can evict an index when its lease ends. Only
    // prebuild for fixed stores, where cache entries live through the join.
    const bool prebuild=control.workers>1&&!sources.residency&&sources.entries.size()>1;
    using IndexPtr=ContentPathIndexCache::mapped_type;
    std::map<std::size_t,std::map<I,IndexPtr*>> missing;
    struct ContentCheck {ScopeDescriptor* scope;const IndexPtr* index;I pid;bool application_only;};
    std::vector<ContentCheck> checks;
    const auto validate_content=[&](const ContentCheck& item) {
        auto& scope=*item.scope;
        const auto& index=*item.index;
        auto validation=item.application_only?
            index->observe_presented(item.pid,scope.start_ns,scope.end_ns,control):
            index->observe(item.pid,scope.start_ns,scope.end_ns,control);
        if(!validation.at("paths").items().empty()) {
            scope.observation["content_submission_summaries"]=validation.at("submission_summaries");
            scope.observation["content_path_validation"]=std::move(validation);
        }
    };
    if(detail)detail->next("content_validation");
    for(auto& scope:plan.scopes) {
        if(scope.purpose!="jank"||scope.source_index>=sources.entries.size())continue;
        const auto& wrapped=scope.observation.at("metric");
        if(!object(wrapped)||!object(wrapped.at("scope")))continue;
        const auto& source=sources.acquire(scope.source_index);if(!source.store)continue;
        const auto* pid=source.store->process_id(scope.tid);
        const bool application_only=kind!="fence-gap"&&kind!="fence-window"&&
            normalize_platform(source.descriptor,wrapped.at("scope"))=="aosp";
        if(application_only&&(!pid||*pid<=0))continue;
        auto& index=application_only?application_content_indices[scope.source_index][*pid]:content_indices[scope.source_index];
        const ContentCheck item{&scope,&index,pid?*pid:-1,application_only};
        if(prebuild) {
            if(!index)missing[scope.source_index][application_only?*pid:-1]=&index;
            checks.push_back(item);
            continue;
        }
        if(!index) {
            if(detail)detail->next("content_index");
            index=std::make_shared<perfsage::unit::ContentPathIndex>(*source.store,control,application_only?*pid:-1);
            if(detail)detail->next("content_validation");
        }
        validate_content(item);
    }
    if(!missing.empty()) {
        if(detail)detail->next("content_index");
        std::vector<decltype(missing)::const_iterator> lanes;
        for(auto it=missing.cbegin();it!=missing.cend();++it)lanes.push_back(it);
        plan_source_lanes(lanes.size(),control,[&](std::size_t lane) {
            const auto& [source,indices]=*lanes[lane];
            const auto lease=sources.acquire(source);
            auto worker=control;worker.execution_progress=nullptr;
            for(const auto& [pid,slot]:indices)
                *slot=std::make_shared<ContentPathIndex>(*lease.store,worker,pid);
            return true;
        },[](std::size_t,bool){});
        if(detail)detail->next("content_validation");
    }
    for(const auto& item:checks)validate_content(item);
    if(detail)detail->next("shader_work");
    // The app callback and the RS callback have independent VSync identities.
    // Look up the application's exact transaction in the owning RS cycle.
    for(const auto& association:plan.metric_associations.items()) {
        const auto* ordinal=integer(association.at("scope_ordinal"));
        const auto* index=integer(association.at("frame_index"));
        if(!ordinal||!index||*ordinal<0||*index<0||std::uint64_t(*ordinal)>=plan.scopes.size()||
           std::uint64_t(*index)>=directory->rows.size())continue;
        auto& scope=plan.scopes[std::size_t(*ordinal)];
        const auto& frame=directory->rows[std::size_t(*index)];
        if(scope.purpose!="jank"||frame.frame_platform!=2)continue;
        const auto source=sources.acquire(scope.source_index);
        if(!source.store)continue;
        const auto& metadata=scope.observation.at("metric").at("scope");
        const auto* transactions=array(metadata.at("transaction_associations"));
        if(!transactions&&metadata.at("detector").text()!="frame_duration") {
            // Radar selects a callback before projecting transaction details.
            auto found=harmony_indices.find(scope.source_index);
            if(found==harmony_indices.end())found=harmony_indices.emplace(scope.source_index,
                harmony_frame_details(*source.store,frame_refs[scope.source_index],0,control)).first;
            const auto detail=found->second.find({frame.tid,std::size_t(frame.source_call)});
            if(detail!=found->second.end())transactions=&detail->second.transaction_associations;
        }
        if(!transactions||transactions->empty())continue;
        auto& paths=content_indices[scope.source_index];
        if(!paths)paths=std::make_shared<perfsage::unit::ContentPathIndex>(*source.store,control);
        auto work=paths->rs_shader_cache_work(*transactions,control);
        if(!work.items().empty())scope.observation["rs_shader_cache"]=Object{
            {"thread_id",frame.tid},{"start_ns",frame.start_ns},{"end_ns",frame.end_ns},{"work",std::move(work)}};
    }
    std::map<std::size_t,std::shared_ptr<perfsage::unit::FramePresentationIndex>> presentation_indices;
    if(detail)detail->next("presentation_and_finish");
    auto presentation_residency=sources.residency?sources.residency->observe(&presentation_indices,
        [&](std::size_t index){presentation_indices.erase(index);}):std::shared_ptr<void>();
    for(auto& scope:plan.scopes) {
        if(!has_frame_timeline.at(scope.source_index))continue;
        const auto& source=sources.acquire(scope.source_index);if(!source.store||source.store->event_rows("frame_timeline").empty())continue;
        auto& index=presentation_indices[scope.source_index];
        if(!index)index=std::make_shared<perfsage::unit::FramePresentationIndex>(*source.store,control);
        Array frames;std::set<std::tuple<I,I,I,I>> seen;
        for(const auto& frame:scope.frame_links) {
            const auto* pid=source.store->process_id(frame.tid);if(!pid||frame.frame_identity<0)continue;
            if(!seen.emplace(*pid,frame.frame_identity,frame.start_ns,frame.end_ns).second)continue;
            const auto validation=index->validate(*pid,frame.frame_identity,frame.start_ns,frame.end_ns,control);
            if(!validation.at("layers").items().empty())frames.push_back(validation);
        }
        if(!frames.empty())scope.observation["presentation_validation"]=Object{{"schema","frame-presentation/1"},
            {"frames",std::move(frames)},{"visual_jank_disposition","unresolved"},{"normal_classification",false}};
    }
    if(kind=="fence-gap") {
        std::map<std::size_t,std::shared_ptr<FrameExperienceIndex>> experience_indices;
        auto experience_residency=sources.residency?sources.residency->observe(&experience_indices,
            [&](std::size_t index){experience_indices.erase(index);}):std::shared_ptr<void>();
        for(auto& resolution:plan.external_frame_resolution.items()) {
            check_cancelled(control);
            const auto& window=resolution.at("observation");
            const auto& decision=resolution.at("frame_decision");
            if(!object(window)||!object(decision))continue;
            const auto source=source_by_identity(sources,window);const auto source_lease=source?sources.acquire(*source):SourceLease();
            if(!source||!sources.acquire(*source).store)continue;
            Value selected=decision.at("candidate_frames");
            if(text(decision.at("kind"))=="long_frame"&&object(decision.at("representative")))
                selected=Array{decision.at("representative")};
            const auto* frames=array(selected);if(!frames||frames->empty())continue;
            const Value* first=nullptr;
            for(const auto& frame:*frames)if(!first||frame.at("start_ns").integer()<first->at("start_ns").integer())first=&frame;
            const I start=first->at("start_ns").integer(-1),end=first->at("end_ns").integer(-1);
            if(start<0||end<=start)continue;
            auto& index=experience_indices[*source];
            if(!index)index=std::make_shared<FrameExperienceIndex>(*sources.acquire(*source).store,control);
            resolution["experience_impact"]=index->classify(selected,start,end,control);
        }
    }
    // Detection metrics and directory states are already frozen. Change only
    // the ordinary frame's evidence scope, never its anomaly admission/count.
    if(kind.empty()||kind=="trace")for(const auto& association:plan.metric_associations.items()) {
        const auto* ordinal=integer(association.at("scope_ordinal"));
        const auto* frame_index=integer(association.at("frame_index"));
        if(!ordinal||!frame_index||*ordinal<0||*frame_index<0||
           std::uint64_t(*ordinal)>=plan.scopes.size()||std::uint64_t(*frame_index)>=directory->rows.size())continue;
        auto& scope=plan.scopes[std::size_t(*ordinal)];
        const auto& frame=directory->rows[std::size_t(*frame_index)];
        if(scope.purpose!="jank"||frame.frame_platform!=1)continue;
        const auto window=directory->aosp_windows.find(std::size_t(*frame_index));
        const bool available=window!=directory->aosp_windows.end()&&window->second.start_ns>=0;
        auto& metric=object(scope.observation.at("metric"))?scope.observation["metric"]:scope.observation;
        if(!object(metric.at("scope")))metric["scope"]=Object{};
        auto& metadata=metric["scope"];
        metadata["frame_window_status"]=available?"available":"unavailable";
        metadata["analysis_window_basis"]=available?aosp_frame_window_basis(window->second.basis):"unavailable";
        metadata["do_frame_start_ns"]=frame.start_ns;metadata["do_frame_end_ns"]=frame.end_ns;
        scope.observation["frame_window_status"]=metadata.at("frame_window_status");
        if(available) {
            scope.start_ns=window->second.start_ns;
            scope.end_ns=window->second.end_ns;
            metadata["analysis_start_ns"]=scope.start_ns;metadata["analysis_end_ns"]=scope.end_ns;
            metadata["analysis_end_basis"]=aosp_analysis_end_basis(text(metadata.at("analysis_window_basis")));
            if(window->second.jank_frames>=0) {
                metadata["declared_jank_frames"]=window->second.jank_frames;
                metadata["jank_frame_period_ms"]=marker_period_ms;
            }
            if(window->second.basis==AospFrameWindowBasis::on_vsync)metadata["on_vsync_start_ns"]=scope.start_ns;
            if(window->second.basis==AospFrameWindowBasis::previous_do_frame_end)metadata["previous_do_frame_end_ns"]=scope.start_ns;
        } else metadata["frame_window_reason"]=window!=directory->aosp_windows.end()&&window->second.basis==AospFrameWindowBasis::jank_marker_render_end?
            "jank_marker_or_unique_same_frame_render_end_unavailable":"counter_callback_and_previous_frame_unavailable";
    }
    plan.diagnostics["scope_count"]=std::int64_t(plan.scopes.size());
    plan.diagnostics["unresolved_count"]=std::int64_t(plan.external_frame_resolution.items().size());
    check_cancelled(control);return plan;
}

} // namespace perfsage::unit
