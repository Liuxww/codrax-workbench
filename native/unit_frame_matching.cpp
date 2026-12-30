#include "unit_frame_matching.h"
#include "unit_frame_matching_counts.h"
#include "operation_name.h"
#include "unit_operation_timeline.h"
#include "unit_finding_source_lanes.h"
#include "unit_execution_progress.h"
#ifdef near
#undef near // Legacy Windows macro from the diagnostic clock headers.
#endif
#include "frame_embedding.h"
#include "unit_trace_context.h"
#include "ordered_pairs.h"
#include "unit_jank_features.h"
#include "unit_frame_explanations.h"
#include "unit_json.h"
#include "oh_frame_events.h"
#include "harmony_frame_marker.h"
#include "package_identity.h"
#include "aosp_markers.h"
#include <array>
#include <charconv>
#include <numeric>
#include <deque>
#include <iomanip>
#include <iterator>
#include <sstream>
#include <locale>
#include <filesystem>
#include <regex>
#include <unordered_map>
#include <string_view>

PERFSAGE_KERNEL int perfsage_weighted_lcs(const std::int64_t*,std::size_t,
    const std::int64_t*,std::size_t,const double*,double*);
PERFSAGE_KERNEL int perfsage_ordered_pairs(const double*,const double*,std::size_t,
    std::size_t,double,std::int64_t*,std::size_t*);

namespace perfsage::unit::operation_analysis {
namespace {
using Token=std::pair<std::string,std::string>;
using TokenIds=std::map<std::pair<std::string_view,std::string_view>,std::int64_t>;
using Weights=std::map<Token,double>;
using Components=std::map<std::string,double>;
// The directory frame remains the correspondence identity. Each side supplies
// its own evidence window, including reports below the anomaly threshold.
void apply_baseline_jank_window(ScopeRequest& request,const V& frame) {
    const auto status=str(request.identity,"match_status");
    if(status!="baseline_jank"&&status!="baseline_normal")return;
    auto& scope=request.identity["scope"];
    if(str(frame,"_frame_platform")=="harmony") {
        if(!has(frame,"_harmony_start_ns")&&!has(scope,"harmony_radar_hits"))return;
        for(const auto* field:{"harmony_radar_hits","radar_events","skipped_frame_time_ms","filter_type",
                "app_vsync_timestamp_ns","window_name","page_name","severity_window_ns","render_tid",
                "rs_render_start_ns","rs_render_end_ns"})
            std::get<O>(scope.data).erase(field);
        const I callback=*int_at(frame,"_vnext_start_ns"),close=*int_at(frame,"_vnext_end_ns");
        const I start=int_at(frame,"_harmony_start_ns").value_or(callback);
        const I end=int_at(frame,"_frame_window_end_ns").value_or(close);
        scope["receive_vsync_start_ns"]=callback;scope["receive_vsync_end_ns"]=close;
        scope["actual_frame_ns"]=end-callback;
        scope["analysis_start_ns"]=start;scope["analysis_end_ns"]=end;
        scope["frame_association"]=has(frame,"_harmony_render_tid")?"rs_render_vsync":"harmony_callback";
        if(has(frame,"_harmony_render_tid")) {
            scope["render_tid"]=frame.at("_harmony_render_tid");
            scope["rs_render_start_ns"]=frame.at("_rs_render_start_ns");
            scope["rs_render_end_ns"]=frame.at("_rs_render_end_ns");
        }
        if(has(frame,"_harmony_start_ns"))scope["severity_window_ns"]=frame.at("_matching_severity_ns");
        scope["analysis_window_basis"]=has(frame,"_harmony_start_ns")?"harmony_radar_frame":"harmony_callback";
        request.identity["analysis_window_basis"]=scope.at("analysis_window_basis");
        request.identity["start_ns"]=start;request.identity["end_ns"]=end;
        request.ranges={{request.tid,start,end}};
        return;
    }
    if(str(frame,"_frame_platform")!="aosp")return;
    // This scope was seeded from the target's operation metadata. Its frame
    // evidence bounds and markers must come from the baseline itself.
    for(const auto* field:{"analysis_window_basis","on_vsync_start_ns","do_frame_start_ns",
            "do_frame_end_ns","severity_window_ns","declared_jank_frames","jank_frame_period_ms",
            "marker_start_ns","marker_end_ns","frame_association","appid","frame_window_status",
            "frame_window_reason","previous_do_frame_end_ns"})
        std::get<O>(scope.data).erase(field);
    const auto duration=int_at(frame,"_matching_duration_ns");
    const auto start=int_at(frame,"_frame_window_start_ns");
    const auto do_frame_end=*int_at(frame,"_vnext_end_ns");
    const auto end=int_at(frame,"_frame_window_end_ns").value_or(do_frame_end);
    scope["do_frame_start_ns"]=frame.at("_vnext_start_ns");
    scope["do_frame_end_ns"]=do_frame_end;
    scope["analysis_start_ns"]=start?V(*start):V();scope["analysis_end_ns"]=start?V(end):V();
    scope["frame_window_status"]=start?"available":"unavailable";
    if(!start) {
        scope["analysis_window_basis"]="unavailable";
        scope["frame_window_reason"]="counter_callback_and_previous_frame_unavailable";
        request.identity["frame_window_status"]="unavailable";
        return;
    }
    const auto basis=str(frame,"_frame_window_basis");
    scope["analysis_end_basis"]=aosp_analysis_end_basis(basis);
    if(jank_marker_window(basis)) {
        if(!object(&frame.at("_matching_jank_marker")))throw std::runtime_error("baseline jank marker missing: basis="+basis+" source="+str(frame,"_vnext_source_id"));
        scope["declared_jank_frames"]=frame.at("_matching_jank_frames");
        scope["jank_frame_period_ms"]=frame.at("_matching_jank_frame_period_ms");
        for(const auto* field:{"marker_start_ns","marker_end_ns","frame_association"})
            scope[field]=frame.at("_matching_jank_marker").at(field);
        scope["severity_window_ns"]=frame.at("_matching_severity_ns").null()?V(*duration):frame.at("_matching_severity_ns");
    } else scope[basis=="on_vsync_to_do_frame_end"?"on_vsync_start_ns":"previous_do_frame_end_ns"]=*start;
    scope["analysis_window_basis"]=basis;
    request.identity["analysis_window_basis"]=basis;
    request.identity["start_ns"]=*start;request.identity["end_ns"]=end;
    request.ranges={{request.tid,*start,end}};
}
const std::map<std::string,double> priors{{"main",.2},{"render",.3},{"main_context",.15},
    {"render_context",.1},{"sequence",.15},{"event_sequence",.15},{"position",.2},
    {"interaction",.15},{"lifecycle",.05},{"time",.1},{"animation_context",.05}};
double value(const V& r,const char* key,double fallback=0.) {return num_at(r,key).value_or(fallback);}
std::string key(const V& r) {return str(r,"trace_path_id")+"::"+str(r,"function_name");}
V matching_thread_identity(const V& frame) {
    O result;
    for(const auto* field:{"process_id","process_name","thread_id","thread_name","thread_role"})
        result[field]=copy(get(frame,field));
    result["source_id"]=copy(get(frame,"_vnext_source_id"));
    return result;
}
std::string matching_application(const V& frame) {
    for(const auto* field:{"_matching_application","_frame_application"}) {
        if(const auto* v=get(frame,field))
            if(const auto* name=std::get_if<std::string>(&v->data);name&&!name->empty())return *name;
    }
    const auto process=str(frame,"process_name");
    if(facts::package_label(process))return process;
    const auto name=str(frame,"thread_name");
    return facts::package_label(name)?name:std::string{};
}
// Shared by light candidate discovery, sequence assignment and report diagnostics.
const char* matching_thread_rejection(const V& target,const V& baseline,bool reverse=false) {
    for(const auto* frame:{&target,&baseline}) {
        if(truthy(get(*frame,"_matching_owner_conflict")))return "应用归属证据冲突";
        if(truthy(get(*frame,"_matching_comm_ambiguous")))return "截断名称不能唯一对应两侧产帧线程";
    }
    const auto a=matching_application(target),b=matching_application(baseline);
    const bool attributed=!str(target,"_frame_application").empty()||!str(baseline,"_frame_application").empty();
    if(a.empty()&&b.empty()&&truthy(get(target,"_unresolved_producer"))&&truthy(get(baseline,"_unresolved_producer")))
        return "两侧应用归属均未确定";
    if(attributed||!a.empty()||!b.empty()) {
        if(a.empty()||b.empty())return a.empty()&&b.empty()?"两侧应用归属均未确定":
            (a.empty()!=reverse)?"目标应用归属未确定":"基线应用归属未确定";
        if(!facts::same_application(a,b))
            return "两侧匹配使用的应用名不一致，且不符合包名截断规则";
        if(str(target,"thread_role")=="main"&&str(baseline,"thread_role")=="main")return nullptr;
        if(attributed)return (str(target,"thread_role")!="main")!=reverse?
            "使用应用归属时要求双方为主线程，目标未确认为主线程":
            "使用应用归属时要求双方为主线程，基线未确认为主线程";
    }
    const auto name=str(target,"thread_name");
    if(!name.empty()&&name==str(baseline,"thread_name"))return nullptr;
    const auto process=str(target,"process_name"),role=str(target,"thread_role");
    if(process.empty()||str(baseline,"process_name").empty())
        return "线程名未能对应，且缺少可核对的进程名";
    if(process!=str(baseline,"process_name"))return "线程名和进程名均不一致";
    if(role.empty()||role=="unknown")return reverse?"线程名未能对应，且基线线程角色未确定":"线程名未能对应，且目标线程角色未确定";
    if(role!=str(baseline,"thread_role"))return "线程名未能对应，且线程角色不一致";
    return nullptr;
}
bool matching_thread_compatible(const V& target,const V& baseline) {
    return !matching_thread_rejection(target,baseline);
}
std::string fixed(double number,int precision){std::ostringstream out;out.imbue(std::locale::classic());out<<std::fixed<<std::setprecision(precision)<<number;return out.str();}
std::string python_tuple(const V& value){const auto* items=array(&value);if(!items)return value.json();std::string out="(";for(std::size_t i=0;i<items->size();++i){if(i)out+=", ";const auto& v=(*items)[i];if(const auto* text=std::get_if<std::string>(&v.data)){const char quote=text->find(char(39))!=std::string::npos&&text->find(char(34))==std::string::npos?char(34):char(39);out+=quote;for(const auto c:*text){if(c==quote||c==char(92))out+=char(92);out+=c;}out+=quote;}else out+=v.json();}if(items->size()==1)out+=',';return out+")";}
std::string join(const std::vector<std::string>& names){std::string result;for(const auto& n:names){if(!result.empty())result+="、";result+=n;}return result;}
std::string tuple_key(const V* r) {return r&&!r->null()?r->json():std::string();}
double median(std::vector<double> a) {if(a.empty())return 0.;std::sort(a.begin(),a.end());const auto n=a.size();return n%2?a[n/2]:(a[n/2-1]+a[n/2])/2.;}
double quantile(std::vector<double> a,double p) {if(a.empty())return 0.;std::sort(a.begin(),a.end());const double location=(a.size()-1)*p;const auto i=std::size_t(location);return a[i]+(a[std::min(i+1,a.size()-1)]-a[i])*(location-i);}
// Internal rows keep the score and its audit span together, in marker order.
// Standalone matching still accepts separate anchor pairs and evidence objects.
enum AnchorColumn : std::size_t { AnchorName, AnchorDistance, AnchorStart, AnchorEnd, AnchorRelation, PrecedingDuration };
const V* behavior_anchors(const V& frame,bool render=false) {
    if(const auto* rows=get(frame,render?"_render_behavior_anchor_rows":"_behavior_anchor_rows"))return rows;
    return get(frame,render?"_render_behavior_anchors":"_behavior_anchors");
}
std::map<std::string,double> pairs(const V* rows) {
    std::map<std::string,double> result;if(const auto* a=array(rows))for(const auto& row:*a)
        if(const auto* item=array(&row);item&&item->size()>=2)if(const auto n=number(&(*item)[1]))result[string(&(*item)[0])]=*n;
    return result;
}
struct BehaviorBurst {
    I start_ns=0,end_ns=0;
    std::vector<std::string> names;
};
constexpr I burst_span_ns=20000000;
struct PrecedingCall {
    std::string_view name;
    I duration;
    double strength;
};
constexpr std::array<const char*,4> vector_roles{"main","render","main_context","render_context"};
using PackedPoints=std::vector<std::pair<I,double>>;
struct PackedVector {
    PackedPoints points;
    double squared=0.;
    void measure() {
        squared=0.;
        for(const auto& p:points)squared+=p.second*p.second;
    }
};
struct Prepared {
    // The caller owns the two immutable frame arrays throughout scoring.
    explicit Prepared(const V& row):frame(row),shared_anchors(truthy(get(row,"_matching_has_shared_anchors"))) {}
    const V& frame;
    bool shared_anchors;
    double matching_offset=0.;
    std::vector<Token> sequence;
    std::array<PackedVector,vector_roles.size()> channels;
    PackedPoints anchor_distances;
    bool draws=false;
    std::vector<I> window_points;
    std::vector<std::pair<I,I>> repeated_points;
    double window_mass=0.;
    std::vector<std::int64_t> sequence_ids,event_sequence;
    std::vector<BehaviorBurst> preceding_bursts;
    std::vector<PrecedingCall> preceding_calls;
    std::vector<std::string> prior_frames;bool truncated=false;double coverage=0.;
};
using PointEpisode = std::map<std::string_view,I>;
std::optional<I> behavior_start(const V& frame) {
    if(const auto start=int_at(frame,"_harmony_start_ns"))return start;
    return int_at(frame,"_vnext_start_ns");
}
double behavior_offset(const V& frame) {
    const auto offset=value(frame,"_operation_offset_us");
    if(const auto start=int_at(frame,"_harmony_start_ns"))
        return offset-double(*int_at(frame,"_vnext_start_ns")-*start)/1000.;
    return offset;
}
PointEpisode point_episode(const std::vector<Prepared>& frames,std::size_t index) {
    const auto& center=frames[index].frame;
    const auto stamp=behavior_start(center);
    if(!stamp)return {};
    const auto tid=int_at(center,"thread_id");
    const auto source=str(center,"_vnext_source_id");
    PointEpisode result;
    for(auto j=index>4?index-4:0;j<std::min(index+5,frames.size());++j) {
        const auto& neighbor=frames[j];
        if(int_at(neighbor.frame,"thread_id")!=tid||str(neighbor.frame,"_vnext_source_id")!=source)continue;
        PointEpisode points;
        for(const auto& burst:neighbor.preceding_bursts)
            for(const auto& name:burst.names)points[name]=burst.start_ns-*stamp;
        for(const auto& [name,offset]:points) {
            if(offset< -160000000||offset>85000000)continue;
            const auto [at,inserted]=result.try_emplace(name,offset);
            if(!inserted&&std::abs(offset)<std::abs(at->second))at->second=offset;
        }
    }
    return result;
}
double point_episode_similarity(const PointEpisode& a,const PointEpisode& b,std::vector<I>& offsets) {
    offsets.clear();
    auto x=a.begin(),y=b.begin();
    while(x!=a.end()&&y!=b.end()) {
        if(x->first<y->first)++x;
        else if(y->first<x->first)++y;
        else {offsets.push_back(x->second-y->second);++x;++y;}
    }
    if(offsets.size()<3)return 0.;
    const auto middle=offsets.begin()+offsets.size()/2;
    std::nth_element(offsets.begin(),middle,offsets.end());
    const double shift=offsets.size()%2?double(*middle):
        .5*(double(*middle)+double(*std::max_element(offsets.begin(),middle)));
    const auto coherent=std::count_if(offsets.begin(),offsets.end(),[&](I delta){return std::abs(delta-shift)<=20000000.;});
    return coherent<3?0.:2.*coherent/(a.size()+b.size())/(1.+std::abs(shift)/50000000.);
}

using EmbeddingToken=std::tuple<char,int,int,std::string_view>;
using EmbeddingVocabulary=std::map<EmbeddingToken,std::size_t>;

struct LocalTrajectory {
    std::optional<int> start,end;
    std::optional<double> slope;
};
using LocalTrajectories=std::map<std::string_view,LocalTrajectory>;

LocalTrajectories frame_trajectories(const std::vector<Prepared>& frames,std::size_t center) {
    constexpr int radius=4;
    const auto& focal=frames[center].frame;
    const auto tid=int_at(focal,"thread_id");
    const auto source=str(focal,"_vnext_source_id");
    std::array<const V*,2*radius+1> window{};
    const auto begin=center>=radius?center-radius:0;
    for(auto j=begin;j<std::min(center+radius+1,frames.size());++j) {
        const auto& row=frames[j].frame;
        if(int_at(row,"thread_id")==tid&&str(row,"_vnext_source_id")==source)
            window[j+radius-center]=get(row,"_behavior_profile");
    }
    LocalTrajectories result;
    const auto* middle=object(window[radius]);
    if(!middle)return result;
    for(const auto& marker:*middle) {
        const auto observed=[&](int i){return object(window[i])!=nullptr;};
        const auto marker_at=[&](int i){return window[i]?get(*window[i],marker.first):nullptr;};
        auto left=radius,right=radius+1;
        while(left>0&&marker_at(left-1))--left;
        while(right<=2*radius&&marker_at(right))++right;
        if(right-left<2)continue;
        LocalTrajectory run;
        if(left>0&&observed(left-1))run.start=left-radius;
        if(right<=2*radius&&observed(right))run.end=right-radius;
        if(!run.start&&!run.end)continue;
        std::vector<std::pair<int,double>> durations;
        for(int i=left;i<right;++i)
            if(const auto duration=num_at(*marker_at(i),"duration_ms");duration&&*duration>0.)
                durations.emplace_back(i,std::log1p(*duration));
        if(durations.size()>=3) {
            std::vector<double> slopes;
            for(std::size_t i=1;i<durations.size();++i)for(std::size_t j=0;j<i;++j)
                slopes.push_back((durations[i].second-durations[j].second)/
                                 (durations[i].first-durations[j].first));
            run.slope=median(std::move(slopes));
        }
        result.emplace(marker.first,run);
    }
    return result;
}

std::optional<double> local_trajectory_similarity(const LocalTrajectories& target,
                                                  const LocalTrajectories& candidate) {
    double best=0.,next=0.;
    const auto boundary=[](const auto& x,const auto& y) {
        return x&&y?std::max(0.,1.-std::abs(*x-*y)/3.):0.;
    };
    for(const auto& [name,a]:target) {
        const auto it=candidate.find(name);
        if(it==candidate.end())continue;
        const auto& b=it->second;
        const auto start=boundary(a.start,b.start),end=boundary(a.end,b.end);
        const auto strongest=std::max(start,end);
        double score=.65*strongest+.20*std::min(start,end);
        if(a.slope&&b.slope&&(*a.slope)*(*b.slope)>0.)
            score+=.15*strongest/(1.+std::abs(*a.slope-*b.slope)/.20);
        if(score>best){next=best;best=score;}
        else next=std::max(next,score);
    }
    if(best==0.)return {};
    return best+.15*(1.-best)*next;
}

constexpr double local_trajectory_weight=.06;

std::vector<std::vector<std::string_view>> embedding_behavior(const std::vector<Prepared>& frames) {
    constexpr std::array<std::string_view,8> aosp{
        "measure","layout","draw","traversal","TextureView#draw","MSG_INVALIDATE","relayoutWindow","animation"};
    std::vector<std::vector<std::string_view>> result(frames.size());
    for(std::size_t i=0;i<frames.size();++i) {
        const auto& frame=frames[i].frame;
        const auto* behavior=object(get(frame,"_behavior_profile"));
        if(!behavior)continue;
        auto& names=result[i];
        if(str(frame,"_frame_platform")=="harmony") {
            for(const auto& item:*behavior)names.push_back(item.first);
        } else {
            for(const auto family:aosp)
                if(std::any_of(behavior->begin(),behavior->end(),[&](const auto& item) {
                    return item.first.find(family)!=std::string::npos;
                }))names.push_back(family);
        }
        std::sort(names.begin(),names.end());
    }
    return result;
}

FrameDocument embedding_document(const std::vector<Prepared>& frames,
        const std::vector<std::vector<std::string_view>>& behavior,std::size_t index,
        const PointEpisode& episode,EmbeddingVocabulary& vocabulary,bool fit) {
    FrameDocument result;
    const auto push=[&](EmbeddingToken key) {
        if(fit)result.push_back(vocabulary.try_emplace(key,vocabulary.size()).first->second);
        else if(const auto it=vocabulary.find(key);it!=vocabulary.end())result.push_back(it->second);
    };
    for(const auto& [name,offset]:episode) {
        push({'p',0,0,name});
        for(const int shift:{0,20}) {
            const auto offset_ms=double(offset)/1e6;
            push({'b',shift,int(std::floor((offset_ms+shift)/40.)),name});
        }
    }
    const auto& center=frames[index].frame;
    const auto tid=int_at(center,"thread_id");
    const auto source=str(center,"_vnext_source_id");
    std::vector<std::pair<int,const std::vector<std::string_view>*>> window;
    for(auto j=index>4?index-4:0;j<std::min(index+5,frames.size());++j) {
        const auto& frame=frames[j].frame;
        if(int_at(frame,"thread_id")!=tid||str(frame,"_vnext_source_id")!=source)continue;
        const auto offset=int(j)-int(index);
        for(const auto name:behavior[j])push({'w',offset,0,name});
        window.emplace_back(offset,&behavior[j]);
    }
    if(window.size()>=6)for(std::size_t i=1;i<window.size();++i) {
        const auto& [offset,previous]=window[i-1];
        const auto& current=*window[i].second;
        for(const auto name:*previous)
            if(!std::binary_search(current.begin(),current.end(),name))push({'t',(offset+4)/2,-1,name});
        for(const auto name:current)
            if(!std::binary_search(previous->begin(),previous->end(),name))push({'t',(offset+4)/2,1,name});
    }
    std::sort(result.begin(),result.end());
    result.erase(std::unique(result.begin(),result.end()),result.end());
    return result;
}
V normalized_trace_context(V,bool);
constexpr double weak_frame_similarity=.25,strong_frame_similarity=.60,near_behavior_margin=.03;
struct Similarity {
    bool aligned_operation=false,service_drift=false;
    bool valid=false,window_phase_supported=false,crosses_paired_event=false,early_ordinal_match=false;Components components;double score=0.;A reasons;
    double key_event_weight=0.,key_event_similarity=0.;
    double ordinal_weight=0.,behavior_rank=0.;
    double local_score()const {
        const auto it=components.find("local_identity_score");
        return it==components.end()?score:it->second;
    }
    bool event_adjacent()const {
        for(const auto* name:{"same_ordinal_before","same_ordinal_after"}) {
            const auto it=components.find(name);
            if(it!=components.end()&&it->second==1.)return true;
        }
        return false;
    }
};
struct Boundary {std::string name,basis,kind;V identity;bool semantic=false;double target=0.,baseline=0.;int explicit_weight=0;std::string meaning;};
struct Segments {std::vector<Boundary> boundaries;std::vector<std::size_t> target,baseline;};
// Compare arrival shapes, not absolute throughput or callback durations.
// A flat train of callbacks supplies no landmark even if both sides agree.
std::array<double,8> drawing_neighborhood(const std::vector<Prepared>& rows,std::size_t index) {
    const auto start=I(value(rows[index].frame,"_operation_offset_us"))-1000000;
    std::array<double,8> bins{};
    auto it=std::lower_bound(rows.begin(),rows.end(),start,[](const Prepared& row,I t){
        return value(row.frame,"_operation_offset_us")<t;
    });
    for(;it!=rows.end();++it) {
        const auto offset=I(value(it->frame,"_operation_offset_us"))-start;
        if(offset>=2000000)break;
        ++bins[offset/250000];
    }
    const auto peak=*std::max_element(bins.begin(),bins.end());
    for(auto& bin:bins)bin/=peak;
    return bins;
}
// IDs were assigned in (role, name) order. Intersect in the same name
// order as the original map traversal, including for the masked samples.
void cosine_components(const Prepared& a,const Prepared& b,Components& out) {
    for(std::size_t k=0;k<vector_roles.size();++k) {
        const auto& x=a.channels[k];
        const auto& y=b.channels[k];
        if(!x.squared||!y.squared)continue;
        auto right=y.points.begin();
        double dot=0.;
        for(const auto& p:x.points) {
            while(right!=y.points.end()&&right->first<p.first)++right;
            if(right==y.points.end())break;
            if(right->first==p.first)dot+=p.second*right->second;
        }
        out[vector_roles[k]]=dot/std::sqrt(x.squared*y.squared);
    }
}
struct FeatureScore {double observed=0.,coverage=0.,score=0.;};
FeatureScore feature_score(const Components& features,const Components& coefficients) {
    double numerator=0.,observed=0.,total=0.;
    for(const auto& coefficient:coefficients) {
        if(coefficient.second<=0.)continue;
        total+=coefficient.second;
        const auto found=features.find(coefficient.first);
        if(found==features.end())continue;
        observed+=coefficient.second;numerator+=found->second*coefficient.second;
    }
    // Missing evidence is not a measured zero similarity. Keep its coverage
    // separate, and never reward a candidate by shrinking its denominator.
    return {observed?numerator/observed:0.,total?observed/total:0.,total?numerator/total:0.};
}
double aggregate(const Components& features,const Components& coefficients) {return feature_score(features,coefficients).score;}
constexpr double preceding_burst_weight=.25;
FeatureScore aligned_feature_score(const Components& features,const Components& coefficients) {
    auto local=feature_score(features,coefficients);
    const auto blend=[&](double weight,double similarity) {
        local.score=(1.-weight)*local.score+weight*similarity;
        local.coverage=(1.-weight)*local.coverage+weight;
        local.observed=local.score/local.coverage;
    };
    if(const auto burst=features.find("preceding_burst");burst!=features.end())
        blend(preceding_burst_weight,burst->second);
    if(const auto call=features.find("preceding_call_support");call!=features.end())
        blend(.5*call->second,1.);
    return local;
}
struct BurstMatch {double similarity=0.;std::size_t shared=0;const BehaviorBurst* target=nullptr;const BehaviorBurst* baseline=nullptr;};
BurstMatch preceding_burst_similarity(const Prepared& a,const Prepared& b) {
    BurstMatch best;
    const auto left=int_at(a.frame,"_local_context_start_ns").value_or(0);
    const auto right=int_at(b.frame,"_local_context_start_ns").value_or(0);
    for(const auto& x:a.preceding_bursts)for(const auto& y:b.preceding_bursts) {
        // Existing local components already account for two in-window groups.
        if(x.start_ns>=left&&y.start_ns>=right)continue;
        std::size_t shared=0;
        auto xi=x.names.begin(),yi=y.names.begin();
        while(xi!=x.names.end()&&yi!=y.names.end()) {
            if(*xi<*yi)++xi;
            else if(*yi<*xi)++yi;
            else {++shared;++xi;++yi;}
        }
        const double score=2.*shared/(x.names.size()+y.names.size());
        if(shared>=3&&score>=.5&&std::tie(score,shared)>std::tie(best.similarity,best.shared))
            best={score,shared,&x,&y};
    }
    return best;
}
std::optional<double> sequence_similarity(const std::vector<std::int64_t>& left,
        const std::vector<std::int64_t>& right,const std::vector<double>& packed_weights) {
    double total=0.;
    std::uint64_t left_bits=0,right_bits=0;
    for(auto n:left){total+=packed_weights[n];left_bits|=std::uint64_t{1}<<(n&63);}
    for(auto n:right){total+=packed_weights[n];right_bits|=std::uint64_t{1}<<(n&63);}
    if(!total)return {};
    // A common ID necessarily sets a common bit. Collisions only send
    // additional pairs to the exact kernel. Measured zero is still evidence.
    if(!(left_bits&right_bits))return 0.;
    double measured=0.;if(perfsage_weighted_lcs(left.data(),left.size(),right.data(),right.size(),packed_weights.data(),&measured))throw std::runtime_error("frame weighted LCS kernel rejected valid population");
    return 2*measured/total;
}
bool drawing(const V& row) {
    const auto* p=object(get(row,"_behavior_profile"));
    return p&&(p->count("draw")||p->count("layout")||p->count("measure")||p->count("traversal")||p->count("RV OnLayout"));
}
bool render(const V& row) {return truthy(get(row,"_render_behavior_profile"));}
bool semantic_compatible(const V& a,const V& b) {
    const auto latest=[](const V& f){std::map<std::string,std::pair<double,std::string>> out;if(const auto* rows=array(get(f,"_semantic_events")))for(const auto& row:*rows){const auto* id=array(get(row,"identity"));if(!id||id->empty())continue;const auto k=string(&id->front());const auto t=value(row,"offset_us");if(!out.count(k)||out[k].first<=t)out[k]={t,row.at("identity").json()};}return out;};
    const auto left=latest(a),right=latest(b);for(const auto& p:left){const auto i=right.find(p.first);if(i!=right.end()&&p.second.second!=i->second.second)return false;}return true;
}
bool phase_compatible(const V& a,const V& b) {
    const auto* aa=array(get(a,"_lifecycle_anchor"));const auto* bb=array(get(b,"_lifecycle_anchor"));
    return !aa||!bb||aa->empty()||bb->empty()||aa->front().json()==bb->front().json();
}
std::string interaction_key(const V& interaction) {
    const auto* anchor=get(interaction,"anchor");const auto* items=array(anchor);
    if(!items||items->size()!=2)return tuple_key(anchor);
    const auto kind=string(&items->front());
    // InputDispatcher calls a MOVE gesture generic "gesture"; application
    // ACTION_MOVE calls it "swipe". Keep their ordinal, not the spelling.
    return V(A{kind=="gesture"?"swipe":kind,(*items)[1]}).json();
}
bool interaction_compatible(const V& a,const V& b) {
    const auto* aa=get(a,"_interaction_v2");const auto* bb=get(b,"_interaction_v2");if(!aa||!bb)return true;
    const auto* ai=array(get(*aa,"anchor"));const auto* bi=array(get(*bb,"anchor"));
    if(!ai||!bi||ai->empty()||bi->empty())return true;
    return interaction_key(*aa)==interaction_key(*bb);
}
Weights prepare(std::vector<Prepared>& rows,const V& history,std::vector<double>& packed_weights,
        const ControlView& control) {
    Weights weights;
    for(const auto* role:{"main","render"}) {
        const bool render_role=std::string_view(role)=="render";
        // Frames arrive in population order. Repeats in the profile and the
        // anchor list contribute exactly one occurrence to this signature.
        std::map<std::string,std::vector<std::size_t>> signatures;
        std::size_t population=0;
        for(std::size_t i=0;i<rows.size();++i) {
            check_cancelled(control);
            const auto& f=rows[i].frame;
            const auto* profile=get(f,render_role?"_render_behavior_profile":"_behavior_profile");
            const auto observe=[&](const std::string& name) {
                auto& frames=signatures[name];
                if(frames.empty()||frames.back()!=i)frames.push_back(i);
            };
            if(const auto* names=object(profile))for(const auto& p:*names)observe(p.first);
            bool seen=false;
            if(const auto* anchors=array(behavior_anchors(f,render_role)))for(const auto& row:*anchors)
                if(const auto* item=array(&row);item&&item->size()>=2&&number(&(*item)[1])) {
                    observe(string(&(*item)[0]));
                    seen=true;
                }
            if(profile||seen)++population;
        }
        std::map<std::vector<std::size_t>,std::size_t> multiplicity;
        for(const auto& p:signatures)++multiplicity[p.second];
        const V* historical=nullptr;if(!rows.empty()){const auto app=first_string(rows.front().frame,{"app_name","process_name"});if(const auto* h=get(history,app))historical=get(*h,role);}
        for(const auto& p:signatures){double local=std::log(double(population+1)/double(p.second.size()+1));if(population<8)local=std::max(local,std::log(2.)/std::sqrt(double(std::max<std::size_t>(1,population))));double old=local;if(historical&&value(*historical,"")>=32)old=std::log((value(*historical,"")+1)/(value(*historical,p.first.c_str())+1));weights[{role,p.first}]=std::max(0.,std::min(local,old))/std::sqrt(double(multiplicity[p.second]));}
    }
    bool exact=!rows.empty();std::set<std::string> entries;for(const auto& p:rows){exact=exact&&truthy(get(p.frame,"_exact_operation_population"));if(const auto* a=array(get(p.frame,"_frame_entry_templates")))for(const auto& n:*a)entries.insert(string(&n));}
    if(exact){std::vector<double> in,out;std::vector<std::int64_t> flags;for(const auto& p:weights){in.push_back(p.second);flags.push_back(p.first.first=="main"&&entries.count(p.first.second)?1:0);}out.resize(in.size());if(perfsage_operation_marker_weights(in.data(),flags.data(),in.size(),out.data()))throw std::runtime_error("frame marker weight kernel rejected population");std::size_t i=0;for(auto& p:weights)p.second=out[i++];}
    // IDs have the same role/name order as the old channel maps. Borrow
    // their names only while the immutable weight table is in scope.
    TokenIds ids;
    std::vector<const Token*> tokens;
    tokens.reserve(weights.size());
    packed_weights.reserve(weights.size());
    for(const auto& [token,weight]:weights) {
        ids.emplace_hint(ids.end(),TokenIds::key_type{token.first,token.second},I(tokens.size()));
        tokens.push_back(&token);
        packed_weights.push_back(weight);
    }
    struct RankedAnchor { I id; double start; };
    for(auto& p:rows) {
        check_cancelled(control);
        p.draws=drawing(p.frame);
        if(const auto* bursts=array(get(p.frame,"_preceding_bursts")))for(const auto& burst:*bursts) {
            BehaviorBurst points{int_at(burst,"start_ns").value(),int_at(burst,"end_ns").value(),{}};
            for(const auto& name:*array(get(burst,"names")))points.names.push_back(string(&name));
            p.preceding_bursts.push_back(std::move(points));
        }
        std::vector<RankedAnchor> sequence;
        for(std::size_t k=0;k<2;++k) {
            const auto* role=vector_roles[k];
            auto& own=p.channels[k];
            auto& context=p.channels[k+2];
            if(const auto* names=object(get(p.frame,k?"_render_behavior_profile":"_behavior_profile"))) {
                own.points.reserve(names->size());
                for(const auto& item:*names) {
                    const auto id=ids.at({role,item.first});
                    if(packed_weights[id]>0.) {
                        own.points.emplace_back(id,packed_weights[id]);
                        if(const auto count=int_at(item.second,"count");count&&*count>1)
                            p.repeated_points.emplace_back(id,*count);
                    }
                }
            }
            own.measure();
            // Last distance per name, independent of the ordered sequence.
            // These same points feed time scale, position and context cosine.
            const auto anchors=pairs(behavior_anchors(p.frame,k!=0));
            context.points.reserve(anchors.size());
            if(!k)p.anchor_distances.reserve(anchors.size());
            for(const auto& [name,distance]:anchors) {
                const auto id=ids.at({role,name});
                if(!k)p.anchor_distances.emplace_back(id,distance);
                const double weight=packed_weights[id];
                if(weight<=0.)continue;
                context.points.emplace_back(id,weight*std::exp(-std::abs(distance)/100000.));
                if(name.find("jank_event_sync")!=std::string::npos||
                   name.find("JANK_FRAME_UNFILTERED")!=std::string::npos||
                   name.find("RSJankStats::SetRSJankStats")!=std::string::npos)continue;
                p.window_points.push_back(id);
                p.window_mass+=weight;
            }
            std::vector<RankedAnchor> ordered;
            if(const auto* compact=array(get(p.frame,k?"_render_behavior_anchor_rows":"_behavior_anchor_rows"))) {
                ordered.reserve(compact->size());
                for(const auto& row:*compact) {
                    const auto& fields=row.items();
                    const auto& name=std::get<std::string>(fields[AnchorName].data);
                    const auto id=ids.at({role,name});
                    ordered.push_back({id,double(fields.at(AnchorStart).integer())});
                    if(fields.size()<=PrecedingDuration||packed_weights[id]<=0.)continue;
                    const auto duration=fields[PrecedingDuration].integer();
                    const double gap_us=*number(&fields[AnchorDistance])-duration/1000.;
                    const double proximity=std::exp(-gap_us/100000.);
                    const auto point=std::lower_bound(context.points.begin(),context.points.end(),id,
                        [](const auto& point,I key){return point.first<key;});
                    point->second=packed_weights[id]*proximity;
                    if(!k&&duration>burst_span_ns)
                        p.preceding_calls.push_back({name,duration,std::min(1.,packed_weights[id])*
                            std::min(1.,duration/100000000.)*proximity});
                }
            } else if(const auto* evidence=array(get(p.frame,k?"_render_behavior_anchor_evidence":"_behavior_anchor_evidence"));
                    evidence&&!evidence->empty()) {
                // Standalone evidence can contain unweighted names. They never
                // enter the positive top 48 and must not trigger the fallback.
                for(const auto& r:*evidence) {
                    const auto it=ids.find({role,str(r,"name")});
                    if(it!=ids.end())ordered.push_back({it->second,value(r,"start_ns")});
                }
            } else for(const auto& [name,distance]:anchors)
                ordered.push_back({ids.at({role,name}),-distance});
            context.measure();
            std::stable_sort(ordered.begin(),ordered.end(),[&](const auto& x,const auto& y) {
                return std::make_pair(-packed_weights[x.id],x.start)<std::make_pair(-packed_weights[y.id],y.start);
            });
            if(ordered.size()>48)ordered.resize(48);
            for(const auto& item:ordered)if(packed_weights[item.id]>0.)sequence.push_back(item);
        }
        std::stable_sort(sequence.begin(),sequence.end(),[](const auto& x,const auto& y){return x.start<y.start;});
        p.sequence.reserve(sequence.size());
        p.sequence_ids.reserve(sequence.size());
        for(const auto& item:sequence) {
            p.sequence.push_back(*tokens[item.id]);
            p.sequence_ids.push_back(item.id);
        }
    }return weights;
}
void append_similarity_reasons(A& reasons,const Prepared& a,const Prepared& b,const Weights& weights,const Components& components) {
    const std::set<Token> right(b.sequence.begin(),b.sequence.end());
    const std::set<Token> left(a.sequence.begin(),a.sequence.end());
    std::vector<std::pair<double,std::string>> shared;
    for(const auto& token:left)if(right.count(token))shared.emplace_back(weights.at(token),token.second);
    std::sort(shared.rbegin(),shared.rend());
    std::vector<std::string> names;
    for(std::size_t i=0;i<std::min<std::size_t>(4,shared.size());++i)names.push_back(shared[i].second);
    if(!names.empty())reasons.emplace_back("双侧局部共有点位："+join(names));
    if(const auto it=components.find("interaction");it!=components.end())
        reasons.emplace_back("同类型同序号交互：相对事件时间高斯相似度 "+fixed(it->second,3));
    if(components.count("lifecycle"))reasons.emplace_back("生命周期阶段及顺序一致，操作相对时间辅助定位");
    if(const auto it=components.find("animation_context");it!=components.end())
        reasons.emplace_back("双侧同场景、包、页面及次序的 S/F 动效区间：相位相似度 "+fixed(it->second,3)+"，仅辅助，不确认同一业务动效");
}
Similarity similarity(const Prepared& a,const Prepared& b,const Weights& weights,
        const std::vector<double>& packed_weights,double sigma,bool aligned_operation=false,bool fitting=false) {
    Similarity out;const auto& af=a.frame;const auto& bf=b.frame;
    if(!aligned_operation&&!phase_compatible(af,bf))return out;
    if(!aligned_operation&&a.draws&&truthy(get(bf,"_behavior_profile"))&&!b.draws)return out;
    const double delta=std::abs(a.matching_offset-b.matching_offset);
    if(!aligned_operation&&delta>std::max(300000.,3*sigma)&&!a.shared_anchors)return out;
    auto& c=out.components;
    std::map<std::string,double> animation_a,animation_b;
    for(const auto* frames:{&af,&bf})if(const auto* rows=array(get(*frames,"_animation_context")))for(const auto& row:*rows){
        const auto identity=tuple_key(get(row,"identity"))+"/"+str(row,"ordinal");
        (frames==&af?animation_a:animation_b)[identity]=value(row,"phase");
    }
    std::optional<double> animation;for(const auto& entry:animation_a){const auto found=animation_b.find(entry.first);if(found!=animation_b.end())animation=std::max(animation.value_or(0.),std::max(0.,1.-std::abs(entry.second-found->second)));}
    if(animation)c["animation_context"]=*animation;
    if(const auto* la=get(af,"_lifecycle_anchor");la&&tuple_key(la)==tuple_key(get(bf,"_lifecycle_anchor")))c["lifecycle"]=1.;
    const auto* ia=get(af,"_interaction_v2");const auto* ib=get(bf,"_interaction_v2");if(ia&&ib){if(tuple_key(get(*ia,"anchor"))==tuple_key(get(*ib,"anchor"))){const auto gap=value(*ia,"offset_us")-value(*ib,"offset_us");c["interaction"]=std::exp(-gap*gap/(2*sigma*sigma));}else if(!aligned_operation)return out;}
    cosine_components(a,b,c);
    if(const auto n=sequence_similarity(a.sequence_ids,b.sequence_ids,packed_weights))c["sequence"]=*n;
    if(!aligned_operation&&!a.event_sequence.empty()&&!b.event_sequence.empty())if(const auto n=sequence_similarity(a.event_sequence,b.event_sequence,packed_weights))c["event_sequence"]=*n;
    double numerator=0.,denominator=0.;
    auto right=b.anchor_distances.begin();
    for(const auto& p:a.anchor_distances) {
        while(right!=b.anchor_distances.end()&&right->first<p.first)++right;
        if(right==b.anchor_distances.end())break;
        if(right->first!=p.first)continue;
        const auto gap=p.second-right->second;
        const auto weight=packed_weights[p.first];
        denominator+=weight;
        numerator+=weight*std::exp(-gap*gap/(2*16667.*16667.));
    }
    if(denominator)c["position"]=numerator/denominator;
    if(c.empty()||(c.size()==1&&c.count("animation_context")))return out;c["time"]=std::exp(-delta*delta/(2*sigma*sigma));out.valid=true;out.score=aggregate(c,priors);
    if(!aligned_operation&&!fitting)append_similarity_reasons(out.reasons,a,b,weights,c);
    return out;
}
double time_scale(const std::vector<Prepared>& a,const std::vector<Prepared>& b,const std::vector<double>& weights) {
    struct Occurrence { double offset=0.; bool seen=false,ambiguous=false; };
    const auto occurrences=[&](const auto& rows) {
        std::vector<Occurrence> out(weights.size());
        for(const auto& row:rows) {
            const double origin=behavior_offset(row.frame);
            for(const auto& [id,distance]:row.anchor_distances)if(weights[id]>0.) {
                auto& point=out[id];
                const double offset=std::nearbyint(origin-distance);
                if(point.seen&&point.offset!=offset)point.ambiguous=true;
                point.offset=offset;point.seen=true;
            }
        }
        return out;
    };
    const auto aa=occurrences(a),bb=occurrences(b);
    std::vector<double> differences;
    for(std::size_t i=0;i<aa.size();++i)
        if(aa[i].seen&&!aa[i].ambiguous&&bb[i].seen&&!bb[i].ambiguous)
            differences.push_back(aa[i].offset-bb[i].offset);
    if(differences.size()<3)return 100000.;
    const auto center=median(differences);
    for(auto& v:differences)v=std::abs(v-center);
    return std::max(16667.,std::min(150000.,1.4826*median(differences)));
}
template<class Row>
double decay(const std::vector<Row>& a,const std::vector<Row>& b) {
    std::map<std::pair<std::string,std::int64_t>,std::vector<double>> grouped;for(const auto* rows:{&a,&b})for(const auto& r:*rows)grouped[{str(r.frame,"trace_path_id"),int_at(r.frame,"thread_id").value_or(0)}].push_back(value(r.frame,"kernel_time"));std::vector<double> intervals;for(auto& p:grouped){auto& v=p.second;std::sort(v.begin(),v.end());for(std::size_t i=1;i<v.size();++i)if(v[i]-v[i-1]>0&&v[i]-v[i-1]<=100000)intervals.push_back(v[i]-v[i-1]);}return intervals.empty()?133336.:std::max(16667.,std::min(200000.,8*median(intervals)));
}
using Anchors=std::map<std::string,std::pair<double,double>>;
template<class Row>
Anchors paired_roots(const std::vector<Row>& a,const std::vector<Row>& b) {
    const auto catalog=[](const auto& rows){std::map<std::string,std::set<double>> out;for(const auto& r:rows)for(const auto& p:pairs(get(r.frame,"_event_anchors")))out[p.first].insert(std::nearbyint(behavior_offset(r.frame)-p.second));return out;};const auto aa=catalog(a),bb=catalog(b);Anchors result;for(const auto& p:aa){const auto i=bb.find(p.first);if(p.second.size()==1&&i!=bb.end()&&i->second.size()==1)result[p.first]={*p.second.begin(),*i->second.begin()};}return result;
}
template<class Row>
Segments segments(const std::vector<Row>& a,const std::vector<Row>& b,double cadence,const Anchors& roots) {
    using Identity=std::pair<std::string,std::string>;
    struct Event {std::set<double> times;V identity;std::string meaning;};
    const auto catalog=[](const auto& rows){std::map<Identity,Event> out;for(const auto& r:rows){if(const auto* events=array(get(r.frame,"_semantic_events")))for(const auto& e:*events){const auto* id=array(get(e,"identity"));if(!id||id->size()!=3)continue;const auto kind=string(&id->front());const auto event_kind=kind=="click"||kind=="swipe"||kind=="gesture"?"input":kind=="resume"||kind=="start"||kind=="bind"||kind=="pause"||kind=="stop"?"lifecycle":kind;auto& item=out[{event_kind,e.at("identity").json()}];item.times.insert(std::nearbyint(value(e,"offset_us")));item.identity=A{(*id)[0],(*id)[2]};item.meaning=string(&(*id)[1]);}
        const auto* phase=get(r.frame,"_lifecycle_anchor");if(phase&&get(r.frame,"_lifecycle_offset_us")){auto& e=out[{"lifecycle",phase->json()}];e.times.insert(std::nearbyint(value(r.frame,"_operation_offset_us")-value(r.frame,"_lifecycle_offset_us")));e.identity=*phase;e.meaning=str(r.frame,"_lifecycle_semantic_identity");}}
        return out;};
    const auto aa=catalog(a),bb=catalog(b);std::vector<Boundary> all;
    for(const auto& p:aa){const auto it=bb.find(p.first);if(it==bb.end()||p.second.times.size()!=1||it->second.times.size()!=1||p.second.meaning.empty()||p.second.meaning!=it->second.meaning)continue;all.push_back({"semantic:"+python_tuple(parse_json(p.first.second)),"paired_explicit_event",p.first.first,p.second.identity,true,*p.second.times.begin(),*it->second.times.begin(),1,p.second.meaning});}
    std::vector<std::pair<std::string,std::pair<double,double>>> ordered(roots.begin(),roots.end());std::sort(ordered.begin(),ordered.end(),[](const auto& x,const auto& y){return x.second<y.second;});
    for(std::size_t i=0;i<ordered.size();++i){bool supported=false;for(const int d:{-1,1}){const auto j=std::int64_t(i)+d;if(j<0||std::size_t(j)>=ordered.size())continue;const auto dt=ordered[std::size_t(j)].second.first-ordered[i].second.first,db=ordered[std::size_t(j)].second.second-ordered[i].second.second;if(dt*db>0&&std::max(std::abs(dt),std::abs(db))<=cadence)supported=true;}if(supported)all.push_back({ordered[i].first,"paired_event_neighbourhood",{},V(),false,ordered[i].second.first,ordered[i].second.second,0,{}});}
    std::sort(all.begin(),all.end(),[](const auto& x,const auto& y){return std::make_tuple(x.target,x.baseline,-x.explicit_weight,x.name)<std::make_tuple(y.target,y.baseline,-y.explicit_weight,y.name);});std::vector<Boundary> rows;for(const auto& r:all)if(rows.empty()||r.target!=rows.back().target||r.baseline!=rows.back().baseline)rows.push_back(r);
    std::vector<std::pair<int,int>> scores;std::vector<std::int64_t> previous;for(std::size_t i=0;i<rows.size();++i){std::int64_t parent=-1;for(std::size_t j=0;j<i;++j)if(rows[j].target<rows[i].target&&rows[j].baseline<rows[i].baseline&&(parent<0||scores[j]>scores[std::size_t(parent)]))parent=std::int64_t(j);auto prior=parent<0?std::make_pair(0,0):scores[std::size_t(parent)];scores.push_back({prior.first+rows[i].explicit_weight,prior.second+(1-rows[i].explicit_weight)});previous.push_back(parent);}
    Segments result;if(!rows.empty()){auto i=std::int64_t(std::max_element(scores.begin(),scores.end())-scores.begin());while(i>=0){result.boundaries.push_back(rows[std::size_t(i)]);i=previous[std::size_t(i)];}std::reverse(result.boundaries.begin(),result.boundaries.end());}
    for(const auto* population:{&a,&b}){auto& locations=population==&a?result.target:result.baseline;for(const auto& r:*population){const auto t=value(r.frame,"_operation_offset_us");std::size_t segment=0;for(const auto& boundary:result.boundaries)if((population==&a?boundary.target:boundary.baseline)<=t)++segment;locations.push_back(segment);}}return result;
}
void event_sequences(std::vector<Prepared>& rows,const std::vector<std::size_t>& segments,
        const std::vector<double>& packed_weights) {
    // A frame contributes the same ordered top four tokens to every later
    // window in its segment. Rank it once, preserving stable ties.
    std::vector<std::vector<std::size_t>> contributions(rows.size());
    std::size_t start=0;
    for(std::size_t i=0;i<rows.size();++i) {
        if(!i||segments[i]!=segments[i-1])start=i;
        const auto lo=std::max(start,i>32?i-32:0);
        const auto& sequence=rows[i].sequence_ids;
        auto& tokens=rows[i].event_sequence;
        for(auto j=lo;j<i;++j) {
            for(auto index:contributions[j])tokens.push_back(rows[j].sequence_ids[index]);
            rows[i].prior_frames.push_back(str(rows[j].frame,"function_name"));
        }
        rows[i].truncated=lo>start||tokens.size()>64;
        rows[i].coverage=(i>start?double(i-lo)/(i-start):0.)*
            std::min(1.,64./std::max<std::size_t>(1,tokens.size()));
        if(tokens.size()>64)tokens.erase(tokens.begin(),tokens.end()-64);
        if(i+1==rows.size()||segments[i+1]!=segments[i])continue;
        auto& ranked=contributions[i];
        for(std::size_t index=0;index<sequence.size();++index) {
            const auto& own=rows[i].channels[rows[i].sequence[index].first=="main"?0:1].points;
            const auto point=std::lower_bound(own.begin(),own.end(),sequence[index],
                [](const auto& item,I id){return item.first<id;});
            if(point!=own.end()&&point->first==sequence[index])ranked.push_back(index);
        }
        if(ranked.size()>4) {
            std::stable_sort(ranked.begin(),ranked.end(),[&](auto x,auto y){
                return packed_weights[sequence[x]]>packed_weights[sequence[y]];
            });
            ranked.resize(4);
            std::sort(ranked.begin(),ranked.end());
        }
    }
}
struct Model {Components coefficients=priors;double minimum=.45;V diagnostics=V::object();};
Components applicable_features(const std::vector<Prepared>& a,const std::vector<Prepared>& b) {
    std::set<std::string> active;
    for(const auto* rows:{&a,&b})for(const auto& row:*rows) {
        for(std::size_t k=0;k<vector_roles.size();++k)
            if(!row.channels[k].points.empty())active.insert(vector_roles[k]);
        if(!row.sequence.empty())active.insert("sequence");
        if(!row.event_sequence.empty())active.insert("event_sequence");
        if(!row.channels[2].points.empty())active.insert("position");
        if(truthy(get(row.frame,"_interaction_v2")))active.insert("interaction");
        if(truthy(get(row.frame,"_lifecycle_anchor")))active.insert("lifecycle");
        if(truthy(get(row.frame,"_animation_context")))active.insert("animation_context");
    }
    Components result;for(const auto& feature:priors)
        if(active.count(feature.first))result.insert(feature);
    return result;
}
Model fit(const std::vector<Prepared>& a,const std::vector<Prepared>& b,const Weights& weights,
        const std::vector<double>& packed_weights,double sigma,const ControlView& control) {
    std::vector<Components> positive,background;
    for(const auto* rows:{&a,&b}) {
        const auto stride=std::max<std::size_t>(1,rows->size()/64);
        std::vector<double> times;
        for(const auto& r:*rows)times.push_back(value(r.frame,"_operation_offset_us"));
        struct Sample {Components positive;std::vector<Components> background;};
        std::vector<Sample> samples(std::min<std::size_t>(64,(rows->size()+stride-1)/stride));
        const auto lanes=std::min<std::size_t>(8,control.workers);
        for_finding_sources(samples.size(),control,[&](std::size_t n){return std::to_string(n%lanes);},
                [&](std::size_t n) {
            const auto i=n*stride;
            auto masked=(*rows)[i];
            const auto mask=[](auto& v) {
                std::size_t k=0;
                v.erase(std::remove_if(v.begin(),v.end(),[&](const auto&){return k++%7==0;}),v.end());
            };
            for(auto& channel:masked.channels) {
                mask(channel.points);
                channel.measure();
            }
            mask(masked.sequence_ids);mask(masked.event_sequence);
            auto result=similarity((*rows)[i],masked,weights,packed_weights,sigma,false,true);
            if(result.valid)samples[n].positive=std::move(result.components);
            for(const auto delta:{-2*sigma,-sigma,sigma,2*sigma}) {
                const auto j=std::size_t(std::lower_bound(times.begin(),times.end(),times[i]+delta)-times.begin());
                if(j>=rows->size()||j==i)continue;
                result=similarity((*rows)[i],(*rows)[j],weights,packed_weights,sigma,false,true);
                if(result.valid)samples[n].background.push_back(std::move(result.components));
            }
        });
        // Keep the original reduction order, independent of worker completion.
        for(auto& sample:samples) {
            if(!sample.positive.empty())positive.push_back(std::move(sample.positive));
            for(auto& point:sample.background)background.push_back(std::move(point));
        }
    }
    Model result;result.coefficients=applicable_features(a,b);result.coefficients["time"]=0.;result.coefficients["event_sequence"]=0.;result.coefficients["animation_context"]=0.;O features;
    for(const auto& feature:priors){if(!result.coefficients.count(feature.first)||feature.first=="time"||feature.first=="event_sequence"||feature.first=="animation_context")continue;std::vector<double> p,b;for(const auto& r:positive)if(r.count(feature.first))p.push_back(r.at(feature.first));for(const auto& r:background)if(r.count(feature.first))b.push_back(r.at(feature.first));if(p.size()<16||b.size()<32)continue;const auto pm=std::accumulate(p.begin(),p.end(),0.)/p.size(),bm=std::accumulate(b.begin(),b.end(),0.)/b.size();double variance=0.;for(const auto v:p)variance+=(v-pm)*(v-pm)/p.size()/2;for(const auto v:b)variance+=(v-bm)*(v-bm)/b.size()/2;const auto effect=std::max(0.,(pm-bm)/std::sqrt(variance+1e-6));result.coefficients[feature.first]=feature.second*(.1+.9*effect/(1+effect));features[feature.first]=O{{"augmentation_count",std::int64_t(p.size())},{"background_count",std::int64_t(b.size())},{"augmentation_mean",pm},{"background_mean",bm},{"effect_size",effect},{"background_p50",quantile(b,.5)},{"background_p95",quantile(b,.95)}};}
    std::vector<double> ps,bs;for(const auto& r:positive)ps.push_back(aggregate(r,result.coefficients));for(const auto& r:background)bs.push_back(aggregate(r,result.coefficients));const bool separable=!ps.empty()&&!bs.empty()&&quantile(ps,.1)>quantile(bs,.95);if(background.size()>=64&&separable)result.minimum=std::max(.45,quantile(bs,.95));result.diagnostics=O{{"training_basis","within_trace_masking_and_unlabelled_background"},{"supervised_pair_count",0},{"augmentation_count",std::int64_t(positive.size())},{"background_count",std::int64_t(background.size())},{"features",std::move(features)},{"separable",separable},{"threshold_basis",background.size()>=64&&separable?"separated_proxy_background_p95":"uncalibrated_prior"}};return result;
}
struct Proposal {std::size_t baseline=0;V evidence=V::object();};
std::map<std::size_t,Proposal> positions(const std::vector<Prepared>& a,const std::vector<Prepared>& b,const Segments& segments,const std::set<std::size_t>& selected,const Components& coefficients,double sigma,double cadence) {
    Components context_coefficients;
    for(const auto* role:vector_roles) {
        const auto found=coefficients.find(role);
        if(found!=coefficients.end())context_coefficients.insert(*found);
    }
    const auto context=[&](const Prepared& x,const Prepared& y)->std::optional<double>{
        if(std::abs(x.matching_offset-y.matching_offset)>std::max(300000.,3*sigma)||
                !phase_compatible(x.frame,y.frame)||!semantic_compatible(x.frame,y.frame))return {};
        Components features;
        cosine_components(x,y,features);
        return features.empty()?std::optional<double>():aggregate(features,context_coefficients);
    };
    std::map<std::size_t,std::optional<std::size_t>> cache;
    const auto anchor=[&](std::size_t index)->std::optional<std::size_t>{if(cache.count(index))return cache.at(index);std::vector<std::pair<double,std::size_t>> ranked;for(std::size_t j=0;j<b.size();++j)if(segments.target[index]==segments.baseline[j])if(const auto s=context(a[index],b[j]))ranked.emplace_back(*s,j);std::sort(ranked.rbegin(),ranked.rend());std::optional<std::size_t> found;if(!ranked.empty()&&ranked[0].first>=.8&&(ranked.size()==1||ranked[0].first-ranked[1].first>=.08))found=ranked[0].second;if(found)for(std::size_t k=0;k<a.size();++k)if(k!=index&&segments.target[k]==segments.baseline[*found])if(const auto s=context(a[k],b[*found]);s&&*s>ranked[0].first-.08){found.reset();break;}cache[index]=found;return found;};
    std::map<std::size_t,Proposal> out;
    for(const auto index:selected){const auto segment=segments.target[index];if(segment){const auto& boundary=segments.boundaries[segment-1];const auto* identity=array(&boundary.identity);const bool semantic=boundary.semantic&&(boundary.kind=="input"||(boundary.kind=="lifecycle"&&identity&&!identity->empty()&&string(&identity->front())=="resume"));
        if(semantic)for(const bool draw:{false,true}){const auto first=[&](const auto& rows,const auto& locations)->std::optional<std::size_t>{for(std::size_t k=0;k<rows.size();++k)if(locations[k]==segment&&(!draw||render(rows[k].frame)||drawing(rows[k].frame)))return k;return {};};const auto ta=first(a,segments.target),bj=first(b,segments.baseline);if(ta&&*ta==index&&bj){const auto unique=[&](const auto& rows,const auto& locations,auto location){std::size_t n=0;for(std::size_t k=0;k<rows.size();++k)if(locations[k]==segment&&(!draw||render(rows[k].frame)||drawing(rows[k].frame))&&value(rows[k].frame,"_operation_offset_us")==value(rows[location].frame,"_operation_offset_us"))++n;return n==1;};if(unique(a,segments.target,*ta)&&unique(b,segments.baseline,*bj)){out[index]={*bj,O{{"basis",draw?"first_drawing_frame":"first_main_frame"},{"event",boundary.name}}};break;}}}
        if(out.count(index))continue;const auto distance=value(a[index].frame,"_operation_offset_us")-boundary.target;if((boundary.semantic||boundary.basis=="paired_event_neighbourhood")&&distance>=0&&distance<=cadence){std::vector<std::pair<double,std::size_t>> near;for(std::size_t j=0;j<b.size();++j){const auto delta=value(b[j].frame,"_operation_offset_us")-boundary.baseline;if(segments.baseline[j]==segment&&delta>=0&&delta<=cadence)near.emplace_back(std::abs(delta-distance),j);}std::sort(near.begin(),near.end());if(!near.empty()&&near[0].first<=cadence/4&&(near.size()==1||near[1].first-near[0].first>=cadence/2)){out[index]={near[0].second,O{{"basis","near_paired_event"},{"event",boundary.name}}};continue;}}}
        std::optional<std::pair<std::size_t,std::size_t>> before,after;for(const int d:{-1,1})for(int distance=1;distance<=32;++distance){const auto k=std::int64_t(index)+d*distance;if(k<0||std::size_t(k)>=a.size()||segments.target[std::size_t(k)]!=segment)break;if(selected.count(std::size_t(k)))continue;if(const auto j=anchor(std::size_t(k))){(d<0?before:after)=std::make_pair(std::size_t(k),*j);break;}}
        if(!before||!after||before->second>=after->second)continue;const auto left=value(a[before->first].frame,"_operation_offset_us"),right=value(a[after->first].frame,"_operation_offset_us");if(right<=left)continue;const auto predicted=value(b[before->second].frame,"_operation_offset_us")+(value(a[index].frame,"_operation_offset_us")-left)/(right-left)*(value(b[after->second].frame,"_operation_offset_us")-value(b[before->second].frame,"_operation_offset_us"));std::vector<std::pair<double,std::size_t>> candidates;for(auto j=before->second+1;j<after->second;++j)if(segments.baseline[j]==segment)candidates.emplace_back(std::abs(value(b[j].frame,"_operation_offset_us")-predicted),j);std::sort(candidates.begin(),candidates.end());if(!candidates.empty()&&candidates[0].first<=cadence/2&&(candidates.size()==1||candidates[1].first-candidates[0].first>=cadence/2))out[index]={candidates[0].second,O{{"basis","bracketed_distinctive_frames"},{"before_target",std::int64_t(before->first)},{"before_baseline",std::int64_t(before->second)},{"after_target",std::int64_t(after->first)},{"after_baseline",std::int64_t(after->second)},{"predicted_baseline_us",predicted}}};
    }return out;
}
constexpr double key_event_window_us=1000000.,key_event_tolerance_us=250000.,event_jitter_us=60000.;
int key_event_priority(const V& a,const V& b) {
    const auto* left=array(get(a,"_key_event_positions"));const auto* right=array(get(b,"_key_event_positions"));
    int priority=0;if(!left||!right)return priority;
    for(const auto& x:*left)for(const auto& y:*right) {
        if(str(x,"identity")!=str(y,"identity"))continue;
        const auto dx=value(x,"offset_us"),dy=value(y,"offset_us");
        if(dx<=300000.&&dy<=300000.&&truthy(get(x,"first_after"))&&truthy(get(y,"first_after")))priority=3;
        if(std::abs(dx)<=key_event_window_us&&std::abs(dy)<=key_event_window_us&&dx*dy>=0&&std::abs(dx-dy)<=key_event_tolerance_us)priority=std::max(priority,2);
    }
    return priority;
}
double event_offset_similarity(double gap) {
    return std::exp(-.5*std::pow(gap/60000.,2));
}
struct KeyEventSignal {double weight=0.,similarity=0.;bool distance_conflict=false,service_drift=false;};
bool ui_event_clock(const V& position,bool previous) {
    return !truthy(get(position,previous?"before_ambiguous":"after_ambiguous"));
}
KeyEventSignal key_event_signal(const V& a,const V& b,const Similarity& candidate) {
    KeyEventSignal result;
    // Service drift or reordered delivery can weaken a status-only preference, but
    // never contributes to the UI clock, ordinal, or distance veto.
    const auto* sa=get(a,"_service_context");
    const auto* sb=get(b,"_service_context");
    if(sa&&sb&&str(*sa,"meaning")==str(*sb,"meaning")) {
        const auto x=value(*sa,"offset_us"),y=value(*sb,"offset_us");
        const auto nearest=std::min(std::abs(x),std::abs(y)),gap=std::abs(x-y);
        result.service_drift=(nearest<=250000.&&gap>200000.&&gap>=2.*nearest)||
            (nearest<=key_event_window_us&&((x<0.)!=(y<0.)||gap>key_event_tolerance_us));
    }
    const auto* left=get(a,"_operation_event_position");const auto* right=get(b,"_operation_event_position");
    if(!left||!right)return result;
    double total=0.,weighted=0.,absent=1.;
    for(const auto side:{true,false}) {
        const auto* id=side?"before_id":"after_id";const auto* distance=side?"elapsed_us":"remaining_us";
        const auto a_id=int_at(*left,id),b_id=int_at(*right,id);
        if(!a_id||*a_id<=0)continue;
        const bool opposite=a_id!=b_id;
        if(opposite&&a_id!=int_at(*right,side?"after_id":"before_id"))continue;
        const bool previous=side!=opposite;
        if(truthy(get(*left,side?"before_ambiguous":"after_ambiguous"))||
           truthy(get(*right,previous?"before_ambiguous":"after_ambiguous")))continue;
        const auto dx=num_at(*left,distance),dy=num_at(*right,previous?"elapsed_us":"remaining_us");
        if(!dx||!dy||*dx<0||*dy<0)continue;
        // Either frame near a paired event makes its offset informative.
        // Reject only a large absolute gap with a clear near/far split.
        const double nearest=std::min(*dx,*dy),gap=std::abs(*dx-*dy);
        const bool near_far=nearest<=250000.&&gap>200000.&&gap>=2.*nearest;
        if(near_far) {
            if(!opposite&&candidate.components.count("operation_offset_gap_us"))continue;
            // The other end of this same event interval can be a stronger
            // landmark. Both callbacks must be adjacent to it and closer to
            // it on their own clocks. Never bypass a crossing or input gap.
            const auto adjacent=candidate.components.find(side?"same_ordinal_before":"same_ordinal_after");
            const auto other=side?"remaining_us":"elapsed_us";
            if(!opposite&&candidate.aligned_operation&&adjacent!=candidate.components.end()&&adjacent->second==1.&&
               value(*left,other)<*dx&&value(*right,other)<*dy&&
               !get(a,"_input_sequence_gap")&&!get(b,"_input_sequence_gap"))continue;
            return {0.,0.,true};
        }
        if(opposite)continue;
        const double weight=std::exp(-.5*std::pow(nearest/125000.,2));
        const double similarity=event_offset_similarity(gap);
        absent*=1.-weight;total+=weight;weighted+=weight*similarity;
    }
    result.weight=.8*(1.-absent);
    if(total>0.)result.similarity=weighted/total;
    return result;
}
std::optional<double> event_relative_distance(const V& a,const V& b) {
    const auto* x=get(a,"_interaction_v2");const auto* y=get(b,"_interaction_v2");
    if(!x||!y||!truthy(get(*x,"operation_event_paired"))||!truthy(get(*y,"operation_event_paired"))||
       interaction_key(*x)!=interaction_key(*y))return {};
    return std::abs(value(*x,"offset_us")-value(*y,"offset_us"));
}
constexpr double input_ambiguity_us=16667.;
struct DrawingProgress {double target,baseline,span;};
std::optional<DrawingProgress> drawing_progress(const V& a,const V& b) {
    const auto* x=get(a,"_drawing_clock");const auto* y=get(b,"_drawing_clock");
    if(!x||!y||int_at(*x,"pair")!=int_at(*y,"pair"))return {};
    return DrawingProgress{value(*x,"progress"),value(*y,"progress"),
        std::min(value(*x,"duration_us"),value(*y,"duration_us"))};
}
struct EventPositionCost {
    double baseline_shift_us=0.;
    double cost=0.,time_weight=0.,residual=0.;std::optional<double> progress,left,right,anchor_distance;
};
std::optional<EventPositionCost> event_position_cost(const V& a,const V& b,double sigma,double tau,bool trusted_only=false) {
    const auto* x=get(a,"_operation_event_position");const auto* y=get(b,"_operation_event_position");
    if(!x||!y)return {};
    const auto shared=[&](const char* id,const char* ambiguous) {
        return get(*x,id)&&get(*y,id)&&x->at(id).json()==y->at(id).json()&&
            (!trusted_only||(!truthy(get(*x,ambiguous))&&!truthy(get(*y,ambiguous))));
    };
    const bool left=shared("before_id","before_ambiguous")&&value(*x,"before_id")>0;
    const bool right=shared("after_id","after_ambiguous")&&value(*x,"after_id")>0;
    // The operation bounds and inferred drawing cuts are not paired events.
    if(!left&&!right)return {};
    EventPositionCost result;double wl=0.,wr=0.,error=0.;
    const auto record_anchor_distance=[&](const char* distance) {
        const auto d=std::max(value(*x,distance),value(*y,distance));
        result.anchor_distance=result.anchor_distance?std::min(*result.anchor_distance,d):d;
    };
    if(left&&value(*x,"before_id")>0)record_anchor_distance("elapsed_us");
    if(right&&value(*x,"after_id")>0)record_anchor_distance("remaining_us");
    sigma=std::max(1.,sigma);tau=std::max(sigma,tau);
    const auto weight=[&](double distance){return std::exp(-.5*std::pow(distance/tau,2));};
    const auto loss=[&](double distance){return 1.-std::exp(-.5*std::pow(distance/sigma,2));};
    if(left){result.left=std::abs(value(*x,"elapsed_us")-value(*y,"elapsed_us"));wl=weight(value(*x,"elapsed_us"));error+=wl*loss(*result.left);}
    if(right){result.right=std::abs(value(*x,"remaining_us")-value(*y,"remaining_us"));wr=weight(value(*x,"remaining_us"));error+=wr*loss(*result.right);}
    result.time_weight=1.-(1.-wl)*(1.-wr);
    double time_error=wl+wr>1e-12?error/(wl+wr):
        ((left?loss(*result.left):0.)+(right?loss(*result.right):0.))/double(left+right);
    if(left&&right) {
        const auto dx=value(*x,"elapsed_us")+value(*x,"remaining_us"),dy=value(*y,"elapsed_us")+value(*y,"remaining_us");
        if(dx>0&&dy>0)result.progress=std::abs(value(*x,"elapsed_us")/dx-value(*y,"elapsed_us")/dy);
    }
    result.cost=result.progress?result.time_weight*time_error+(1.-result.time_weight)* *result.progress:time_error;
    const double raw_time=left&&right?(wl+wr>1e-12?(wl* *result.left+wr* *result.right)/(wl+wr):std::min(*result.left,*result.right)):
        (left?*result.left:*result.right);
    const double span=std::min(value(*x,"elapsed_us")+value(*x,"remaining_us"),value(*y,"elapsed_us")+value(*y,"remaining_us"));
    result.residual=result.progress?result.time_weight*raw_time+(1.-result.time_weight)* *result.progress*span:raw_time;
    // Project onto the baseline clock, independently of its capture origin.
    if(result.progress&&std::min(*result.left,*result.right)>event_jitter_us)
        result.baseline_shift_us=value(*x,"elapsed_us")*(value(*y,"elapsed_us")+value(*y,"remaining_us"))/
            (value(*x,"elapsed_us")+value(*x,"remaining_us"))-value(*y,"elapsed_us");
    else result.baseline_shift_us=left&&(!right||*result.left<=*result.right)?value(*x,"elapsed_us")-value(*y,"elapsed_us"):
        value(*y,"remaining_us")-value(*x,"remaining_us");
    return result;
}
std::optional<double> operation_progress_residual(const V& a,const V& b) {
    const auto x=num_at(a,"_matching_operation_duration_us"),y=num_at(b,"_matching_operation_duration_us");
    if(!x||!y||*x<=0||*y<=0||
       (get(a,"_matching_operation_bounds_trusted")&&!truthy(get(a,"_matching_operation_bounds_trusted")))||
       (get(b,"_matching_operation_bounds_trusted")&&!truthy(get(b,"_matching_operation_bounds_trusted"))))return {};
    return std::abs(value(a,"_operation_offset_us")/ *x-value(b,"_operation_offset_us")/ *y)*std::min(*x,*y);
}
V difference(const V& target,const V& baseline) {
    O out;for(const auto* role:{"main","render"}){const auto* field=std::string(role)=="main"?"_behavior_profile":"_render_behavior_profile";const auto* a=object(get(target,field));const auto* b=object(get(baseline,field));if(!a||!b){out[role]=O{{"status","unavailable"}};continue;}std::set<std::string> names;for(const auto& n:*a)names.insert(n.first);for(const auto& n:*b)names.insert(n.first);A rows;for(const auto& name:names){const auto ai=a->find(name),bi=b->find(name);const V av=ai==a->end()?V::object():ai->second,bv=bi==b->end()?V::object():bi->second;const auto ad=num_at(av,"duration_ms"),bd=num_at(bv,"duration_ms");rows.emplace_back(O{{"name",name},{"presence",ai!=a->end()&&bi!=b->end()?"shared":ai!=a->end()?"target_added":"baseline_only"},{"target_count",get(av,"count")?copy(get(av,"count")):V(0)},{"baseline_count",get(bv,"count")?copy(get(bv,"count")):V(0)},{"target_duration_ms",copy(get(av,"duration_ms"))},{"baseline_duration_ms",copy(get(bv,"duration_ms"))},{"delta_ms",ad&&bd?V(*ad-*bd):V()}});}std::stable_sort(rows.begin(),rows.end(),[](const V& x,const V& y){return std::make_pair(-value(x,"target_duration_ms"),str(x,"name"))<std::make_pair(-value(y,"target_duration_ms"),str(y,"name"));});const auto count=rows.size();if(rows.size()>32)rows.resize(32);out[role]=O{{"status","observed"},{"markers",std::move(rows)},{"total_marker_count",std::int64_t(count)},{"duration_semantics","inclusive_union_per_marker_not_additive"},{"causal_claim",false}};}return out;
}

// Only optional M02 fields are charged here. Existing matching matrices, facts,
// formal pair rows and immutable receipt inputs retain their current owners.
constexpr std::size_t audit_scalar_limit=256,audit_anchors_limit=8,audit_records_limit=1024;
constexpr std::size_t audit_memory_limit=512*1024,audit_string_bytes=64*1024;
struct AuditCost {
    std::size_t memory=0,strings=0,wire=0,nodes=0;bool valid=true;
    void add(const AuditCost& b) {
        if(!b.valid||b.memory>SIZE_MAX-memory||b.strings>SIZE_MAX-strings||b.wire>SIZE_MAX-wire){valid=false;return;}
        memory+=b.memory;strings+=b.strings;wire+=b.wire;nodes+=b.nodes;
    }
};
AuditCost audit_string_cost(std::string_view text) {
    if(text.size()>audit_scalar_limit)return {0,0,0,0,false};
    // The node already owns its inline std::string. Long strings additionally
    // prepay a conservative growth capacity and allocator header.
    const auto heap=text.size()>15?2*(text.size()+1)+32:0;
    return {heap,text.size(),6*text.size()+2,0,true};
}
AuditCost audit_scalar_cost(){return {0,0,32,0,true};}
AuditCost audit_field_cost(std::string_view name,AuditCost child) {
    AuditCost out{sizeof(O::value_type)+4*sizeof(void*)+32,0,4,1,true};
    out.add(audit_string_cost(name));out.add(child);return out;
}
AuditCost audit_object_cost(std::initializer_list<const char*> names) {
    AuditCost out{sizeof(V),0,2,0,true};
    for(const auto* name:names)out.add(audit_field_cost(name,audit_scalar_cost()));
    return out;
}
AuditCost audit_value_cost(const V& value,std::size_t depth=0) {
    if(depth>16)return {0,0,0,0,false};
    if(const auto* s=std::get_if<std::string>(&value.data))return audit_string_cost(*s);
    if(const auto* rows=std::get_if<A>(&value.data)) {
        if(rows->size()>2048)return {0,0,0,0,false};
        AuditCost out{2*rows->size()*sizeof(V)+32,0,2,0,true};
        for(const auto& row:*rows)out.add(audit_value_cost(row,depth+1));return out;
    }
    if(const auto* fields=std::get_if<O>(&value.data)) {
        if(fields->size()>2048)return {0,0,0,0,false};
        AuditCost out{sizeof(V),0,2,0,true};
        for(const auto& field:*fields)out.add(audit_field_cost(field.first,audit_value_cost(field.second,depth+1)));
        return out;
    }
    return audit_scalar_cost();
}
struct AuditBudget {
    // Header/status counters, fixed stack index views and two serialization
    // buffers are prepaid before the first optional Value is constructed.
    std::size_t memory=32*1024,strings=8*1024,omitted=0;
    void release(const AuditCost& cost,std::size_t copies=6) {
        memory-=cost.memory*copies+cost.wire*4;strings-=cost.strings*copies;
    }
    bool admit(const AuditCost& cost,std::size_t copies=6,std::size_t local_memory=SIZE_MAX) {
        if(!cost.valid||!copies||cost.memory>SIZE_MAX/copies||cost.strings>SIZE_MAX/copies||cost.wire>SIZE_MAX/2){++omitted;return false;}
        if(cost.wire>SIZE_MAX/4){++omitted;return false;}
        const auto product=cost.memory*copies,scratch=cost.wire*4;
        if(product>SIZE_MAX-scratch){++omitted;return false;}
        const auto mem=product+scratch,txt=cost.strings*copies;
        if(mem>local_memory||memory>audit_memory_limit||mem>audit_memory_limit-memory||
                strings>audit_string_bytes||txt>audit_string_bytes-strings){++omitted;return false;}
        memory+=mem;strings+=txt;return true;
    }
};
const std::string* audit_borrow_text(const V* value) {
    return value?std::get_if<std::string>(&value->data):nullptr;
}
bool is_matching_audit_row_field(std::string_view field) {
    for(const auto* name:{"target_frame_key","baseline_frame_key","target_frame_ref","baseline_frame_ref",
            "similarity_components","event_segment","segment_basis","position_evidence","position_conflict_baseline_frame_key",
            "anchor_evidence","sequence_coverage","match_audit_group_id","ambiguous","near_candidate_count",
            "near_candidates_omitted","near_candidates_truncated","near_candidate_frame_keys","audit_evidence_status","sub_reason",
            "thread_assignment_ambiguous","equivalent_thread_assignment_count"})
        if(field==name)return true;
    return false;
}
V matching_business_row(const V& row) {
    O result;
    if(const auto* fields=object(&row))for(const auto& field:*fields)
        if(!is_matching_audit_row_field(field.first))result.emplace(field.first,field.second);
    return V(std::move(result));
}
AuditCost audit_frame_cost(const V& frame) {
    auto out=audit_object_cost({"source_id","side","thread_id","process_id","process_name","thread_name","thread_role","source_call","start_ns","end_ns"});
    if(const auto* sid=audit_borrow_text(get(frame,"_vnext_source_id")))out.add(audit_string_cost(*sid));
    out.add(audit_string_cost("baseline"));
    for(const auto* field:{"process_name","thread_name","thread_role"})
        if(const auto* text=audit_borrow_text(get(frame,field)))out.add(audit_string_cost(*text));
    return out;
}
AuditCost audit_anchor_cost(const V& frame) {
    auto out=audit_object_cost({"rows","eligible","omitted","truncated","scope","causal_claim"});
    out.add(audit_string_cost("existing_local_feature_query"));std::size_t count=0;
    for(const auto* role:{"main","render"}) {
        const auto* field=std::string_view(role)=="main"?"_behavior_anchor_rows":"_render_behavior_anchor_rows";
        if(const auto* rows=array(get(frame,field)))for(const auto& row:*rows) {
            const auto* name=audit_borrow_text(&row.items()[AnchorName]);
            if(count>=audit_anchors_limit||!name||name->size()>audit_scalar_limit)continue;
            ++count;out.add(audit_object_cost({"role","name","source_id","thread_id","start_ns","end_ns","relation"}));
            out.add(audit_string_cost(*name));out.add(audit_string_cost(role));
            if(const auto* sid=audit_borrow_text(get(frame,"_vnext_source_id")))out.add(audit_string_cost(*sid));
            if(const auto* relation=audit_borrow_text(&row.items()[AnchorRelation]))out.add(audit_string_cost(*relation));
        }
    }
    out.memory+=2*count*sizeof(V)+32;return out;
}
V audit_inventory(const SourceSet& sources,const ScopePlan& plan,const V& input,
        AuditBudget& budget,const ControlView& control) {
    const auto* counts=array(get(plan.frame_inventory,"source_counts"));A output;
    std::size_t omitted=0,source_memory=0;
    for(std::size_t i=0;i<sources.entries.size();++i) {
        check_cancelled(control);const auto& source=sources.acquire(i);
        const auto* sid=audit_borrow_text(get(source.descriptor,"source_id"));
        const auto* side=audit_borrow_text(get(source.descriptor,"side"));
        const auto* status=audit_borrow_text(get(source.descriptor,"status"));
        const V* count=counts&&i<counts->size()?&(*counts)[i]:nullptr;
        const auto* count_sid=count?audit_borrow_text(get(*count,"source_id")):nullptr;
        const bool observed=plan.frames&&source.store&&(!status||*status=="observed")&&sid&&count_sid&&*count_sid==*sid;
        auto cost=audit_object_cost({"source_id","side","source_status","inventory_status","frame_count",
            "normal_frames","anomaly_frames","unknown_frames","capture_complete","mechanism_examined"});
        if(sid)cost.add(audit_string_cost(*sid));if(side)cost.add(audit_string_cost(*side));cost.add(audit_string_cost(status?std::string_view(*status):std::string_view("not_recorded")));
        cost.add(audit_string_cost(observed?"observed":"unknown"));
        const auto before=budget.memory;
        // Population annotations cannot consume the entire matching audit pool.
        if(output.size()>=audit_records_limit||source_memory>=128*1024||
                !budget.admit(cost,6,128*1024-source_memory)){++omitted;continue;}
        source_memory+=budget.memory-before;
        const auto measure=[&](const char* field){return observed?copy(get(*count,field)):V();};
        output.emplace_back(O{{"source_id",sid?V(*sid):V()},{"side",side?V(*side):V()},
            {"source_status",status?V(*status):V("not_recorded")},{"inventory_status",observed?"observed":"unknown"},
            {"frame_count",measure("frame_count")},{"normal_frames",measure("measured_normal_frame_count")},
            {"anomaly_frames",measure("observed_anomaly_frame_count")},{"unknown_frames",measure("unmeasured_frame_count")},
            {"capture_complete",V()},{"mechanism_examined",V()}});
    }
    const auto* manifest=get(input,"manifest");const auto* config=get(input,"config");
    if(!config&&manifest)config=get(*manifest,"config");const auto* detector=config?get(*config,"jank_detection"):nullptr;
    const auto bounded_selector=[](const V* value){const auto* text=audit_borrow_text(value);return text&&text->size()<=audit_scalar_limit?V(*text):V();};
    return O{{"scope","admitted_frame_directory"},{"sources",std::move(output)},
        {"platform",config?bounded_selector(get(*config,"frame_platform")):V()},{"detector",detector?bounded_selector(get(*detector,"mode")):V()},
        {"eligible_sources",I(sources.entries.size())},{"omitted_sources",I(omitted)},{"truncated",omitted!=0},
        {"complete",V()},{"mechanism_examined",V()},{"cross_capture_physical_link",false}};
}
V audit_text(const V* input) {
    const auto* value=input?std::get_if<std::string>(&input->data):nullptr;
    return value&&value->size()<=audit_scalar_limit?V(*value):V();
}
V audit_frame_ref(const V& frame,const char* side) {
    return O{{"source_id",audit_text(get(frame,"_vnext_source_id"))},{"side",side},
        {"thread_id",copy(get(frame,"thread_id"))},
        {"process_id",copy(get(frame,"process_id"))},{"process_name",audit_text(get(frame,"process_name"))},
        {"thread_name",audit_text(get(frame,"thread_name"))},{"thread_role",copy(get(frame,"thread_role"))},
        {"source_call",copy(get(frame,"_vnext_row_id"))},
        {"start_ns",copy(get(frame,"_vnext_start_ns"))},
        {"end_ns",copy(get(frame,"_vnext_end_ns"))}};
}
V audit_anchors(const V& frame) {
    A rows;std::size_t eligible=0;
    for(const auto* role:{"main","render"}) {
        const auto* field=std::string(role)=="main"?"_behavior_anchor_rows":"_render_behavior_anchor_rows";
        if(const auto* anchors=array(get(frame,field)))for(const auto& anchor:*anchors) {
            ++eligible;
            if(rows.size()>=audit_anchors_limit||audit_text(&anchor.items()[AnchorName]).null())continue;
            const auto* render_frame=get(frame,"render_frame");
            rows.emplace_back(O{{"role",role},{"name",copy(&anchor.items()[AnchorName])},
                {"source_id",audit_text(get(frame,"_vnext_source_id"))},
                {"thread_id",std::string(role)=="main"?copy(get(frame,"thread_id")):
                    render_frame?copy(get(*render_frame,"thread_id")):V()},
                {"start_ns",anchor.items()[AnchorStart]},{"end_ns",anchor.items()[AnchorEnd]},
                {"relation",anchor.items()[AnchorRelation]}});
        }
    }
    const auto omitted=eligible-rows.size();
    return O{{"rows",std::move(rows)},{"eligible",std::int64_t(eligible)},
        {"omitted",std::int64_t(omitted)},{"truncated",omitted!=0},
        {"scope","existing_local_feature_query"},{"causal_claim",false}};
}
V audit_sequence(const Prepared& frame) {
    return O{{"coverage",frame.coverage},{"truncated",frame.truncated},
        {"prior_frame_count",std::int64_t(frame.prior_frames.size())},
        {"event_token_count",std::int64_t(frame.event_sequence.size())}};
}
V audit_boundary(const Segments& segments,std::size_t index) {
    if(!index)return V();
    const auto& boundary=segments.boundaries.at(index-1);
    return O{{"name",boundary.name.size()<=audit_scalar_limit?V(boundary.name):V()},
        {"basis",boundary.basis},{"kind",boundary.kind},
        {"target_offset_us",boundary.target},{"baseline_offset_us",boundary.baseline},
        {"semantic",boundary.semantic},{"cross_capture_physical_link",false}};
}

} // namespace

// Shared candidate ordering; assignment maximizes the whole ordered group.
// Radar and duration never admit an otherwise incompatible pair.
constexpr double full_window_weight=.6;
static double candidate_ranking_score(const Similarity& fact,bool event_priority) {
    double score=fact.score;
    const auto window=fact.components.find("full_window_similarity");
    if(window!=fact.components.end())score=(1.-full_window_weight)*score+full_window_weight*window->second;
    if(!event_priority)return score;
    score+=fact.key_event_weight*(fact.key_event_similarity-score);
    return score+fact.ordinal_weight*(1.-score);
}
enum class BaselinePriority { jank, radar_normal, long_ordinary, ordinary };
static const char* priority_name(BaselinePriority priority) {
    switch(priority) {
        case BaselinePriority::jank:return "jank";
        case BaselinePriority::radar_normal:return "radar_normal";
        case BaselinePriority::long_ordinary:return "long_ordinary";
        case BaselinePriority::ordinary:return "ordinary";
    }
    throw std::logic_error("invalid baseline priority");
}

// After P1 and P2, preserve total coverage before preferring longer ordinary frames.
// Contradictory scenes retain the existing reference fallback, without a bonus.
// Unified cards share the ordered assignment. A strong pair of janks
// outranks coverage gained by matching either endpoint to a normal callback.
using AssignmentScore=std::array<double,19>;
constexpr std::size_t aligned_duration_rank=14;
static AssignmentScore frame_assignment_gain(const Similarity& fact,I duration,BaselinePriority priority,
        bool radar_mode,bool longest,bool event_priority,bool timed,bool unified=false) {
    const auto feature=[&](const char* name,double fallback=0.){const auto it=fact.components.find(name);return it==fact.components.end()?fallback:it->second;};
    const double conflict=feature("scene_conflict");
    const bool compatible=conflict==0.&&!fact.crosses_paired_event;
    // Positive shared behavior can survive a relayout/redraw disagreement.
    // A paired event between the callbacks still separates the scenes.
    const bool prefer_status=!feature("weak_drawing_alignment")&&!feature("weak_service_timing")&&
        !feature("weak_position_reference")&&
        (!fact.components.count("reference_candidate_residual_us")||feature("reference_location_only"));
    const double p1=prefer_status&&priority==BaselinePriority::jank&&!fact.crosses_paired_event&&!feature("ordinal_reference")&&
        (compatible||feature("full_window_similarity")>0.);
    const double p2=prefer_status&&compatible&&priority==BaselinePriority::radar_normal;
    const double p3=prefer_status&&compatible&&priority==BaselinePriority::long_ordinary;
    const bool strong=unified&&p1&&compatible&&fact.score>=strong_frame_similarity&&
        (!fact.aligned_operation||fact.behavior_rank>0.);
    const double strength=strong?(fact.aligned_operation?fact.behavior_rank:fact.score):0.;
    if(unified&&!fact.aligned_operation) {
        const bool high=compatible&&fact.score>=strong_frame_similarity;
        const double ordinal=feature("callback_ordinal_gap",-1.);
        const double residual=feature("paired_event_residual_us",-1.);
        return {double(strong),strength,double(high),high?fact.score:0.,1.,
            ordinal<0.?0.:1./(1.+ordinal),residual<0.?0.:1./(1.+residual/key_event_tolerance_us),
            p1,p2,p3,double(event_priority&&feature("selection_tier")==3.),
            longest&&residual<0.?double(duration):0.,candidate_ranking_score(fact,event_priority),double(duration)};
    }
    if(event_priority) {
        const double tier=feature("selection_tier")==3.&&conflict==0.?1.:0.;
        const double score=candidate_ranking_score(fact,true);
        if(fact.aligned_operation) {
            // Preserve the operation's jank, radar and one-to-one capacity.
            // Within it, behavior precedes ordinal and clock evidence.
            const double distance=feature("animation_error_us",feature("local_position_residual_us",
                feature("reference_position_residual_us",feature("operation_progress_residual_us",-1.))));
            const double proximity=distance<0.?0.:1./(1.+distance/key_event_tolerance_us);
            return {double(strong),strength,p1,p2,1.,p3,-conflict,double(fact.behavior_rank>0.),
                double(fact.early_ordinal_match),fact.behavior_rank,double(fact.window_phase_supported),
                -feature("position_outside_window"),feature("reference_location_only"),
                proximity,feature("duration_similarity"),
                tier,score,feature("drawing_proximity"),double(radar_mode||longest?duration:0)};
        }
        return {double(strong),strength,p1,p2,1.,p3,-conflict,tier,score,-feature("event_position_cost",1.),double(duration)};
    }
    auto time=fact.components.find("event_position_cost");
    if(time==fact.components.end())time=fact.components.find("event_relative_distance_us");
    const bool located=timed&&time!=fact.components.end();
    const double score=double(std::llround(fact.score*1e8));
    return {double(strong),strength,p1,p2,1.,p3,p1||p2?candidate_ranking_score(fact,false):0.,double(located),located?-time->second:0.,-double(longest),
        longest?0.:score,longest?double(duration):0.,longest?score:0.,longest?0.:double(duration)};
}
static std::vector<std::pair<std::size_t,std::size_t>> select_frame_pairs(
    std::vector<std::vector<Similarity>>& facts,const std::vector<I>& durations,
    const std::vector<BaselinePriority>& priorities,bool radar_priority,bool prefer_longer,
    bool event_priority,double fallback_below,const ControlView& control,AssignmentScore& total,bool unified=false) {
    const auto n=facts.size(),m=n?facts.front().size():0;
    std::vector<bool> fallback(n);
    for(std::size_t i=0;i<n;++i) {
        double best=0.;for(const auto& fact:facts[i])if(fact.valid)best=std::max(best,fact.score);
        fallback[i]=best<fallback_below;
    }
    const auto gain=[&](std::size_t i,std::size_t j)->std::optional<AssignmentScore> {
        const auto& fact=facts[i][j];if(!fact.valid)return std::nullopt;
        return frame_assignment_gain(fact,durations[j],priorities[j],radar_priority,
            prefer_longer||(!fact.aligned_operation&&fallback[i]),event_priority,fallback[i]||prefer_longer,unified);
    };
    auto pairs=perfsage::ordered_pairs<std::tuple_size_v<AssignmentScore>>(n,m,gain,[&]{check_cancelled(control);});
    for(const auto& pair:pairs) {
        const auto score=*gain(pair.first,pair.second);
        for(std::size_t k=0;k<total.size();++k)total[k]+=score[k];
        auto& fact=facts[pair.first][pair.second];
        fact.components["duration_fallback"]=fallback[pair.first]&&!fact.aligned_operation?1.:0.;
    }
    return pairs;
}

static V match_frame_population_impl(const A& target,const A& baseline,const V& selected,const V& history,const ControlView& control,AuditBudget& audit_budget,bool prefer_longer=false,bool event_priority=false,bool align_operations=false,bool radar_priority=false,const std::set<std::string>* occupied=nullptr,AssignmentScore* assignment_score=nullptr,bool unified=false,bool split_baseline=false) {
    std::vector<Prepared> all;
    all.reserve(target.size()+baseline.size());
    for(const auto& row:target)all.emplace_back(row);
    for(const auto& row:baseline)all.emplace_back(row);
    std::vector<double> packed_weights;
    const auto weights=prepare(all,history,packed_weights,control);
    // Weighting observes original order. Sort only indices, then transfer
    // the derived features in stable timestamp order without copying frames.
    const auto ordered_features=[&](std::size_t first,std::size_t count) {
        std::vector<std::size_t> order(count);
        std::iota(order.begin(),order.end(),first);
        std::stable_sort(order.begin(),order.end(),[&](auto x,auto y) {
            return value(all[x].frame,"kernel_time")<value(all[y].frame,"kernel_time");
        });
        std::vector<Prepared> rows;rows.reserve(count);
        for(auto i:order)rows.push_back(std::move(all[i]));
        return rows;
    };
    auto a=ordered_features(0,target.size()),b=ordered_features(target.size(),baseline.size());
    std::vector<Prepared>().swap(all); // Release moved-from rows before fitting and scoring.
    const auto sigma=time_scale(a,b,packed_weights),tau=decay(a,b);const auto roots=paired_roots(a,b);const auto partition=segments(a,b,tau/8,roots);
    event_sequences(a,partition.target,packed_weights);
    event_sequences(b,partition.baseline,packed_weights);
    for(const bool left:{true,false}){auto& rows=left?a:b;const auto& locations=left?partition.target:partition.baseline;for(std::size_t i=0;i<rows.size();++i){const auto segment=locations[i];const auto origin=segment?(left?partition.boundaries[segment-1].target:partition.boundaries[segment-1].baseline):0.;rows[i].matching_offset=behavior_offset(rows[i].frame)-origin;}}
    auto model=fit(a,b,weights,packed_weights,sigma,control);std::set<std::string> selected_keys;if(const auto* items=array(&selected))for(const auto& r:*items)selected_keys.insert(string(&r));std::set<std::size_t> indices;for(std::size_t i=0;i<a.size();++i)if(selected_keys.count(key(a[i].frame)))indices.insert(i);const auto proposed=positions(a,b,partition,indices,model.coefficients,sigma,tau/8);
    const bool operation=!a.empty()&&!b.empty()&&std::all_of(a.begin(),a.end(),[](const auto& r){return truthy(get(r.frame,"_exact_operation_population"));})&&std::all_of(b.begin(),b.end(),[](const auto& r){return truthy(get(r.frame,"_exact_operation_population"));});const bool aligned_operation=align_operations&&operation;Anchors operation_anchors=roots;for(const auto& boundary:partition.boundaries)operation_anchors[boundary.name]={boundary.target,boundary.baseline};
    if(operation&&!aligned_operation){const auto input_catalog=[](const auto& rows){std::map<std::string,std::set<double>> out;for(const auto& r:rows)if(const auto* input=get(r.frame,"_interaction_v2"))out[tuple_key(get(*input,"anchor"))].insert(std::nearbyint(value(r.frame,"_operation_offset_us")-value(*input,"offset_us")));return out;};const auto x=input_catalog(a),y=input_catalog(b);for(const auto& p:x){const auto it=y.find(p.first);if(p.second.size()==1&&it!=y.end()&&it->second.size()==1)operation_anchors["input:"+python_tuple(parse_json(p.first))]={*p.second.begin(),*it->second.begin()};}for(auto& r:a)r.shared_anchors=!operation_anchors.empty();for(auto& r:b)r.shared_anchors=!operation_anchors.empty();}
    // Use the detected callback in duration mode. Other detectors keep
    // their matching window, with zero for an unavailable measurement.
    const auto length=[](const V& frame) {
        return value(frame,"_detected_duration_ms",value(frame,"function_cost"));
    };
    constexpr double duration_fallback_below=.45;
    std::vector<I> durations(b.size());
    std::vector<BaselinePriority> priorities(b.size());
    std::set<std::string> baseline_interactions;
    for(std::size_t j=0;j<b.size();++j) {
        const auto& frame=b[j].frame;
        const bool radar=truthy(get(frame,"_radar_observed"))||int_at(frame,"_matching_jank_frames").has_value();
        priorities[j]=int_at(frame,"_detection_state")==1?BaselinePriority::jank:
            radar_priority&&radar?BaselinePriority::radar_normal:
            has(frame,"_long_end_interval_ns")?BaselinePriority::long_ordinary:BaselinePriority::ordinary;
        const auto start=int_at(b[j].frame,"_vnext_start_ns"),end=int_at(b[j].frame,"_vnext_end_ns");
        const auto matching_duration=int_at(b[j].frame,"_matching_duration_ns");
        durations[j]=str(b[j].frame,"_frame_window_basis")=="unavailable"?I(-1):
            matching_duration&&*matching_duration>=0?*matching_duration:
            start&&end&&*end>=*start?*end-*start:I(std::max(0.,value(b[j].frame,"function_cost"))*1000000.);
        if(const auto* interaction=get(b[j].frame,"_interaction_v2"))
            baseline_interactions.insert(interaction_key(*interaction));
    }
    auto identity_coefficients=model.coefficients;
    if(aligned_operation) {
        for(const auto* field:{"position","interaction","lifecycle"})identity_coefficients.erase(field);
    }
    std::vector<std::vector<Similarity>> facts;
    std::vector<std::size_t> first_candidate;
    std::vector<const char*> exclusions;
    std::vector<bool> episode_eligible(a.size());
    A candidates;
    const auto has_paired_semantic_bracket=[&](std::size_t i,std::size_t j) {
        const auto segment=partition.target[i];
        return segment>0&&segment<partition.boundaries.size()&&segment==partition.baseline[j]&&
            partition.boundaries[segment-1].semantic&&partition.boundaries[segment].semantic;
    };
    // Locate by the surrounding paired UI events.
    std::vector<const Boundary*> prior(partition.boundaries.size()+1),next(prior.size());
    if(unified&&!operation) {
        const Boundary* last=nullptr;
        for(std::size_t k=0;k<partition.boundaries.size();++k) {
            const auto& e=partition.boundaries[k];
            if(e.semantic)last=&e;
            prior[k+1]=last;
        }
        for(std::size_t k=partition.boundaries.size();k-->0;)
            next[k]=prior[k]!=prior[k+1]?prior[k+1]:next[k+1];
    }
    const auto first_after=[](const auto& callbacks,double stamp){
        return std::lower_bound(callbacks.begin(),callbacks.end(),stamp,
            [](const Prepared& p,double t){return value(p.frame,"_operation_offset_us")<t;})-callbacks.begin();
    };
    for(const auto i:indices){check_cancelled(control);std::vector<Similarity> row(b.size());std::vector<bool> compatible(b.size()),admitted(b.size());if(!aligned_operation){for(std::size_t j=0;j<b.size();++j){const auto* interaction=get(a[i].frame,"_interaction_v2");
        const bool executed=!interaction||baseline_interactions.empty()||baseline_interactions.count(interaction_key(*interaction));
        compatible[j]=int_at(b[j].frame,"_detection_state").value_or(0)>=0&&executed&&(!occupied||!occupied->count(key(b[j].frame)))&&interaction_compatible(a[i].frame,b[j].frame)&&
            (operation||(partition.target[i]==partition.baseline[j]&&semantic_compatible(a[i].frame,b[j].frame)&&phase_compatible(a[i].frame,b[j].frame)));
        if(!compatible[j])continue;row[j]=similarity(a[i],b[j],weights,packed_weights,sigma);if(!row[j].valid)continue;auto& v=row[j];const auto identity=aggregate(v.components,model.coefficients);v.components["identity_score"]=identity;if(event_priority){v.score=identity;continue;}std::vector<std::tuple<double,std::string,double>> timing;const auto* ia=get(a[i].frame,"_interaction_v2");const auto* ib=get(b[j].frame,"_interaction_v2");if(ia&&ib&&tuple_key(get(*ia,"anchor"))==tuple_key(get(*ib,"anchor")))timing.emplace_back(value(*ia,"offset_us"),"interaction:"+python_tuple(ia->at("anchor")),value(*ib,"offset_us"));if(tuple_key(get(a[i].frame,"_lifecycle_anchor"))==tuple_key(get(b[j].frame,"_lifecycle_anchor"))&&get(a[i].frame,"_lifecycle_offset_us")&&get(b[j].frame,"_lifecycle_offset_us"))timing.emplace_back(value(a[i].frame,"_lifecycle_offset_us"),"lifecycle:"+python_tuple(a[i].frame.at("_lifecycle_anchor")),value(b[j].frame,"_lifecycle_offset_us"));for(const auto& root:roots)timing.emplace_back(value(a[i].frame,"_operation_offset_us")-root.second.first,root.first,value(b[j].frame,"_operation_offset_us")-root.second.second);timing.erase(std::remove_if(timing.begin(),timing.end(),[](const auto& t){return std::get<0>(t)<0;}),timing.end());double confidence=0.,time_similarity=0.;if(!timing.empty()){const auto t=*std::min_element(timing.begin(),timing.end());const auto da=std::get<0>(t),db=std::get<2>(t);confidence=std::exp(-da*da/(2*tau*tau));time_similarity=db>=0?std::exp(-(da-db)*(da-db)/(2*sigma*sigma)):0.;}v.score=(1-.2*confidence)*identity+.2*confidence*time_similarity;if(identity>0&&v.components.count("animation_context"))v.score+=.05*(1-v.score)*v.components.at("animation_context");v.components["anchor_time_similarity"]=time_similarity;v.components["anchor_time_confidence"]=confidence;double path_confidence=0.;if(partition.target[i]&&v.components.count("event_sequence")){path_confidence=std::max(0.,std::min(1.,std::min(a[i].coverage,b[j].coverage)));v.score*=1-path_confidence+path_confidence*v.components["event_sequence"];}v.components["event_path_confidence"]=path_confidence;v.reasons.insert(v.reasons.begin(),V("行为身份 "+fixed(identity,3)+"；时间及事件链融合 "+fixed(v.score,3)+"（非准确率）"));if(!timing.empty()){const auto selected=*std::min_element(timing.begin(),timing.end());v.reasons.emplace_back("时间参照 "+std::get<1>(selected)+"：目标距事件 "+fixed(std::get<0>(selected)/1000.,2)+" ms，基线 "+fixed(std::get<2>(selected)/1000.,2)+" ms，衰减置信度 "+fixed(confidence,3));}if(v.components.count("event_sequence"))v.reasons.emplace_back("事件后前序行为加权LCS "+fixed(v.components.at("event_sequence"),3)+"；序列约束权重 "+fixed(path_confidence,3)+"，允许短帧增删，不按事件后第几帧硬配");}
        const auto position=proposed.find(i);if(position!=proposed.end()&&semantic_compatible(a[i].frame,b[position->second.baseline].frame)){auto& v=row[position->second.baseline];if(!v.valid){v.valid=true;v.components["identity_score"]=0.;v.components["time"]=0.;v.score=.45;}else v.score=std::max(.45,v.score);v.components["position_correspondence"]=1.;const auto basis=str(position->second.evidence,"basis");const auto reason=basis=="near_paired_event"?"紧邻双侧可信事件且事件时间偏移接近、候选明确":basis=="first_main_frame"?"对应同一输入／resume事件后的首个主线程帧（非送显判定）":basis=="first_drawing_frame"?"对应同一输入／resume事件后的首个有绘制证据帧（非送显判定）":"前后独特行为帧夹定位置对应";v.reasons.emplace_back(std::string(reason)+"；允许当前帧新增逻辑，不要求帧内相似");}
        if(operation&&!event_priority){std::vector<std::pair<std::string,std::pair<double,double>>> anchors(operation_anchors.begin(),operation_anchors.end());std::sort(anchors.begin(),anchors.end(),[](const auto& x,const auto& y){return std::make_pair(x.second.first,x.first)<std::make_pair(y.second.first,y.first);});const auto stamp=value(a[i].frame,"_operation_offset_us");const std::pair<std::string,std::pair<double,double>> *before=nullptr,*after=nullptr;for(const auto& anchor:anchors){if(anchor.second.first<=stamp)before=&anchor;if(!after&&anchor.second.first>=stamp)after=&anchor;}std::vector<double> packed,decisions(b.size()*5);for(std::size_t j=0;j<b.size();++j){const auto& v=row[j];packed.insert(packed.end(),{v.valid?v.score:0.,v.valid?v.components.at("identity_score"):0.,double(v.valid&&(v.components.at("identity_score")>=model.minimum||v.components.count("position_correspondence"))),double(compatible[j]),value(a[i].frame,"function_cost"),value(b[j].frame,"function_cost"),truthy(get(b[j].frame,"_observed_jank"))?1.:0.});for(const auto d:{1,-1}){const auto* anchor=d==1?before:after;packed.push_back(anchor?d*(stamp-anchor->second.first):std::numeric_limits<double>::quiet_NaN());packed.push_back(anchor?d*(value(b[j].frame,"_operation_offset_us")-anchor->second.second):std::numeric_limits<double>::quiet_NaN());}packed.push_back(sigma);}if(perfsage_operation_candidates(packed.data(),b.size(),decisions.data()))throw std::runtime_error("operation candidate kernel rejected frame population");for(std::size_t j=0;j<b.size();++j){admitted[j]=decisions[j*5+1]>0;if(!row[j].valid&&!admitted[j])continue;auto& v=row[j];if(!v.valid){v.valid=true;v.components["identity_score"]=0.;v.components["time"]=0.;}v.score=decisions[j*5];v.components["operation_anchor_similarity"]=decisions[j*5+3];v.components["duration_similarity"]=decisions[j*5+2];v.components["baseline_risk_prior"]=decisions[j*5+4];std::vector<std::string> anchor_names;if(before)anchor_names.push_back(before->first);if(after)anchor_names.push_back(after->first);v.reasons.emplace_back("同用例、执行和操作内跨 Trace 汇总；前后锚点："+(anchor_names.empty()?std::string("未提供"):join(anchor_names)));v.reasons.emplace_back("帧长相似度 "+fixed(decisions[j*5+2],3)+"；低分时按最长基线帧兜底");}}
        const auto* anchor=prior[partition.target[i]];
        const auto* end=next[partition.target[i]];
        const auto first_a=anchor?first_after(a,anchor->target):0;
        const auto first_b=anchor?first_after(b,anchor->baseline):0;
        for(std::size_t j=0;j<row.size();++j) {
            admitted[j]=compatible[j];
            auto& v=row[j];
            if(!admitted[j]){v.valid=false;continue;}
            if(!v.valid){v.valid=true;v.score=0.;v.components["identity_score"]=0.;v.components["time"]=0.;}
            if(anchor) {
                const double x=value(a[i].frame,"_operation_offset_us")-anchor->target;
                const double y=value(b[j].frame,"_operation_offset_us")-anchor->baseline;
                const auto u=I(i)-first_a,w=I(j)-first_b;
                if(std::max(x,y)<=300000.&&std::max(u,w)<12)
                    v.components["callback_ordinal_gap"]=double(std::abs(u-w));
                double residual=std::abs(x-y);
                if(end) {
                    const double dx=end->target-anchor->target,dy=end->baseline-anchor->baseline;
                    residual=std::min(residual,std::min(dx,dy)*std::abs(x/dx-y/dy));
                }
                v.components["paired_event_residual_us"]=residual;
            }
            if(event_priority)v.components["selection_tier"]=std::max(v.score>=duration_fallback_below?1:0,key_event_priority(a[i].frame,b[j].frame));
        }
        }
        int reached=0;
        if(aligned_operation)for(std::size_t j=0;j<b.size();++j) {
            if(get(a[i].frame,"_drawing_conflict")||get(b[j].frame,"_drawing_conflict"))continue;
            reached=std::max(reached,1);
            if(int_at(a[i].frame,"_drawing_region")!=int_at(b[j].frame,"_drawing_region"))continue;
            reached=std::max(reached,2);
            if(int_at(a[i].frame,"_event_segment")!=int_at(b[j].frame,"_event_segment"))continue;
            // Ordinary density cuts are estimates. A real event or a measured
            // one-sided gap can separate candidates, a phase number cannot.
            reached=std::max(reached,3);
            if(int_at(b[j].frame,"_detection_state").value_or(0)<0)continue;
            reached=std::max(reached,4);
            if(occupied&&occupied->count(key(b[j].frame)))continue;
            reached=std::max(reached,5);
            // Calibrate on actual paired landmarks, never on synthetic
            // operation endpoints or the density phase's stretched clock.
            const auto* tx=get(a[i].frame,"_operation_event_position");
            const auto* bx=get(b[j].frame,"_operation_event_position");
            double animation_error=-1.,offset_gap=-1.,progress_excess=0.,duration_ratio=0.;
            if(tx&&bx) {
                const auto paired=[&](const char* id,bool previous) {
                    return value(*tx,id)>0&&int_at(*tx,id)==int_at(*bx,id)&&
                        ui_event_clock(*tx,previous)&&ui_event_clock(*bx,previous);
                };
                const bool left=paired("before_id",true),right=paired("after_id",false);
                const double t=value(*tx,"elapsed_us"),q=value(*bx,"elapsed_us");
                const double u=value(*tx,"remaining_us"),r=value(*bx,"remaining_us");
                if(left&&right&&t+u>0&&q+r>0) {
                    const auto span=std::min(t+u,q+r);
                    const auto error=span*std::abs(t/(t+u)-q/(q+r));
                    const auto start=str(*tx,"before_meaning"),end=str(*tx,"after_meaning");
                    const bool animation=start.find("animation_start:")==0&&end=="animation_end:"+start.substr(16);
                    // A normal event interval can stretch unevenly. Preserve
                    // precise proximity to either endpoint in that case.
                    const auto limit=std::clamp(.2*span,event_jitter_us,key_event_tolerance_us);
                    if(error>limit&&(animation||std::min(std::abs(t-q),std::abs(u-r))>event_jitter_us)) {
                        // Only the narrow fringe of a non-animation interval can
                        // be resolved by observed work and comparable lengths.
                        progress_excess=error-limit;
                        if(animation||progress_excess>input_ambiguity_us)continue;
                        const auto first=[](const V& frame,const V& position) {
                            const auto* phase=array(get(frame,"_lifecycle_anchor"));
                            return phase&&phase->size()==2&&string(&phase->front())=="resume"&&
                                phase->back().integer()==*int_at(position,"before_id")&&int_at(position,"frame_ordinal")==1;
                        };
                        if(priorities[j]!=BaselinePriority::jank&&
                           !(first(a[i].frame,*tx)&&first(b[j].frame,*bx)))continue;
                        const double x=length(a[i].frame),y=length(b[j].frame);
                        if(std::min(x,y)<=0.)continue;
                        duration_ratio=std::min(x,y)/std::max(x,y);
                        if(duration_ratio<.8)continue;
                    }
                    if(animation)animation_error=error;
                } else if(left||right) {
                    const double dt=left?t:u,db=left?q:r;
                    if(std::min(dt,db)<=key_event_window_us&&std::abs(dt-db)>key_event_tolerance_us) {
                        if(!truthy(get(a[i].frame,"_matching_operation_bounds_trusted"))||
                           !truthy(get(b[j].frame,"_matching_operation_bounds_trusted")))continue;
                        offset_gap=std::abs(value(a[i].frame,"_operation_offset_us")-value(b[j].frame,"_operation_offset_us"));
                        if(offset_gap>event_jitter_us)continue;
                    }
                }
            }
            auto& v=row[j];
            v=similarity(a[i],b[j],weights,packed_weights,sigma,true);
            v.valid=true;v.aligned_operation=true;
            if(offset_gap>=0.)v.components["operation_offset_gap_us"]=offset_gap;
            if(animation_error>=0.)v.components["animation_error_us"]=animation_error;
            if(const auto burst=preceding_burst_similarity(a[i],b[j]);burst.shared) {
                v.components["local_identity_score"]=aggregate(v.components,identity_coefficients);
                v.components["preceding_burst"]=burst.similarity;
                v.components["preceding_burst_shared_points"]=double(burst.shared);
            }
            // Use only the strongest common call. Nested work must not multiply
            // the bonus, and a short namesake cannot stand in for a long call.
            double support=0.;
            for(const auto& x:a[i].preceding_calls)for(const auto& y:b[j].preceding_calls)
                if(x.name==y.name) {
                    const double ratio=double(std::min(x.duration,y.duration))/std::max(x.duration,y.duration);
                    support=std::max(support,ratio*std::min(x.strength,y.strength));
                }
            if(support>0.) {
                v.components["local_identity_score"]=aggregate(v.components,identity_coefficients);
                v.components["preceding_call_support"]=support;
            }
            v.score=aligned_feature_score(v.components,identity_coefficients).score;
            if(progress_excess>0.) {
                if(v.score<strong_frame_similarity||v.local_score()<strong_frame_similarity) {
                    v.valid=false;
                    continue;
                }
                v.components["progress_excess_us"]=progress_excess;
                v.components["duration_similarity"]=duration_ratio;
            }
            v.components["identity_score"]=v.score;
            v.components["selection_tier"]=key_event_priority(a[i].frame,b[j].frame);
            v.components["duration_fallback"]=0.;
        }
        for(std::size_t j=0;j<b.size();++j)if(const auto distance=event_relative_distance(a[i].frame,b[j].frame))
            row[j].components["event_relative_distance_us"]=*distance;
        for(std::size_t j=0;j<b.size();++j)if(row[j].valid) {
            const auto position=event_position_cost(a[i].frame,b[j].frame,sigma,tau,aligned_operation);
            const auto progress=aligned_operation&&!position?operation_progress_residual(a[i].frame,b[j].frame):std::nullopt;
            if(split_baseline) {
                const auto& x=a[i].frame;
                const auto& y=b[j].frame;
                const auto start=int_at(y,"_matching_trace_start_ns"),end=int_at(y,"_matching_trace_end_ns");
                std::optional<double> shift;
                if(position)shift=position->baseline_shift_us;
                else if(progress)
                    shift=value(x,"_operation_offset_us")/value(x,"_matching_operation_duration_us")*
                        value(y,"_matching_operation_duration_us")-value(y,"_operation_offset_us");
                if(start&&end&&shift) {
                    const auto projected=*int_at(y,"_vnext_start_ns")+I(std::llround(*shift*1000.));
                    if(projected<*start-I(event_jitter_us*1000.)||projected>=*end+I(event_jitter_us*1000.)) {
                        row[j].valid=false;
                        continue;
                    }
                    row[j].components["capture_offset_gap_us"]=std::abs(*shift);
                }
            }
            // A measured drawing onset can locate callbacks even when the
            // two operations have different amounts of idle time.
            if(aligned_operation&&(!position||position->anchor_distance.value_or(0.)>tau)) {
                if(const auto phase=drawing_progress(a[i].frame,b[j].frame)) {
                    row[j].components["drawing_proximity"]=1.-std::abs(phase->target-phase->baseline);
                    const double residual=phase->span*std::abs(phase->target-phase->baseline);
                    const bool onset=phase->target==0.&&phase->baseline==0.&&
                        get(a[i].frame,"_drawing_landmark")&&get(b[j].frame,"_drawing_landmark");
                    if(!position&&residual<=event_jitter_us&&(onset||
                       (int_at(a[i].frame,"_drawing_edge")==1&&int_at(b[j].frame,"_drawing_edge")==1)))
                        row[j].components["local_position_residual_us"]=residual;
                }
            }
            if(!position) {
                if(progress) {
                    row[j].components["operation_progress_residual_us"]=*progress;
                    row[j].components["position_outside_window"]=*progress>std::max(100000.,2.*sigma)?1.:0.;
                    // Unpaired events can locate a reference, never a segment or
                    // a confirmed event. Compare offsets on the same side only.
                    const auto* left=get(a[i].frame,"_unpaired_event");
                    const auto* right=get(b[j].frame,"_unpaired_event");
                    if(left&&right&&*progress<=key_event_tolerance_us&&str(*left,"kind")==str(*right,"kind")) {
                        const double x=value(*left,"offset_us"),y=value(*right,"offset_us");
                        if((x<0.)==(y<0.)&&std::abs(x-y)<=event_jitter_us)
                            row[j].components["event_type_residual_us"]=std::abs(x-y);
                    }
                }
                continue;
            }
            row[j].components["event_position_cost"]=position->cost;
            if(aligned_operation) {
                // Precise endpoint timing can admit a stretched interval.
                // The measured progress still orders its interior candidates.
                if(position->progress&&std::min(*position->left,*position->right)<=event_jitter_us)
                    row[j].components["endpoint_gap_us"]=std::min(*position->left,*position->right);
                row[j].components["reference_position_residual_us"]=position->residual;
                row[j].components["reference_event_time_weight"]=position->time_weight;
                if(position->anchor_distance) {
                    // Tolerate jitter nearby and a twofold local speed change
                    // farther away. The residual already uses available progress.
                    const auto radius=std::max(tau,3.*sigma)+.5* *position->anchor_distance;
                    row[j].components["reference_position_search_radius_us"]=radius;
                    row[j].components["reference_position_in_window"]=position->residual<=radius?1.:0.;
                    row[j].components["position_outside_window"]=position->residual>radius?1.:0.;
                }
            }
        }
        if(event_priority)for(std::size_t j=0;j<b.size();++j)if(row[j].valid) {
            // A common event interval is positive evidence; conflicting paired
            // boundaries remain matchable only as explicitly weak references.
            const auto* left=get(a[i].frame,"_operation_event_position");
            const auto* right=get(b[j].frame,"_operation_event_position");
            double conflicts=0.;
            const auto prior_a=left?int_at(*left,"before_id"):std::nullopt;
            const auto prior_b=right?int_at(*right,"before_id"):std::nullopt;
            const bool same_predecessor=prior_a&&*prior_a>0&&prior_a==prior_b;
            // A shared newer event supersedes prior unmatched lifecycle/input context.
            if(aligned_operation) {
                const auto* phase_a=array(get(a[i].frame,"_lifecycle_anchor"));
                const auto* phase_b=array(get(b[j].frame,"_lifecycle_anchor"));
                if(phase_a&&phase_b&&!phase_a->empty()&&!phase_b->empty()&&
                   string(&phase_a->front())!=string(&phase_b->front())&&
                   (!same_predecessor||
                    value(a[i].frame,"_lifecycle_offset_us")<value(*left,"elapsed_us")||
                    value(b[j].frame,"_lifecycle_offset_us")<value(*right,"elapsed_us")))++conflicts;
            }
            const auto target_phase=str(a[i].frame,"_window_phase"),baseline_phase=str(b[j].frame,"_window_phase");
            const bool known_phase=!target_phase.empty()&&!baseline_phase.empty()&&
                str(a[i].frame,"_window_identity")==str(b[j].frame,"_window_identity");
            row[j].window_phase_supported=known_phase&&target_phase==baseline_phase;
            if(known_phase&&target_phase!=baseline_phase)conflicts+=1.;
            if(left&&right)for(const auto* side:{"before_id","after_id"}) {
                const auto x=int_at(*left,side),y=int_at(*right,side);
                if(x&&y&&*x>0&&*y>0&&*x!=*y)conflicts+=1.;
            }
            // A paired event between the callbacks prevents a priority boost.
            if(left&&right)row[j].crosses_paired_event=
                (prior_a&&*prior_a>0&&prior_a==int_at(*right,"after_id"))||
                (prior_b&&*prior_b>0&&prior_b==int_at(*left,"after_id"));
            row[j].components["scene_conflict"]=conflicts;
            // Identity is prepared once; operation/time mixtures above remain
            // available for legacy consumers but must not be counted again.
            row[j].score=row[j].components.at("identity_score");
            if(left&&right&&!conflicts&&!row[j].crosses_paired_event) {
                for(const bool before:{false,true}) {
                    const auto id=before?"after_id":"before_id";
                    if(value(*left,id)<=0||int_at(*left,id)!=int_at(*right,id))continue;
                    const auto field=before?"reverse_frame_ordinal":"frame_ordinal";
                    const auto x=int_at(*left,field),y=int_at(*right,field);
                    if(!x||!y||!ui_event_clock(*left,!before)||!ui_event_clock(*right,!before))continue;
                    const auto last=std::max(*x,*y),gap=std::abs(*x-*y);
                    const auto distance=before?"remaining_us":"elapsed_us";
                    const double elapsed=std::max(value(*left,distance),value(*right,distance));
                    if(last<=3&&elapsed<=100000.&&!gap) {
                        row[j].early_ordinal_match=true;
                        row[j].components[before?"same_ordinal_before":"same_ordinal_after"]=double(last);
                    } else {
                        const double weight=last<=6&&elapsed<=200000.&&gap<=1?(gap?.10:.25):!gap?.08:0.;
                        // A matching count across a pause is weak evidence.
                        // Use the same offset decay as the paired event itself.
                        const auto support=before?event_offset_similarity(value(*left,distance)-value(*right,distance)):1.;
                        row[j].ordinal_weight=std::max(row[j].ordinal_weight,weight*support);
                    }
                }
            }
            const auto signal=key_event_signal(a[i].frame,b[j].frame,row[j]);
            if(signal.distance_conflict) {
                row[j].valid=false;
                row[j].components["key_event_distance_conflict"]=1.;
                continue;
            }
            row[j].key_event_weight=signal.weight;
            row[j].key_event_similarity=signal.similarity;
            row[j].service_drift=signal.service_drift;
        }
        // Weighted Dice over distinct (thread role, point) pairs. Missing
        // evidence on either side leaves the original score intact.
        for(std::size_t j=0;j<b.size();++j) {
            if(!row[j].valid||(priorities[j]!=BaselinePriority::jank&&priorities[j]!=BaselinePriority::radar_normal)||
               !a[i].window_mass||!b[j].window_mass)continue;
            const auto& x=a[i].window_points;
            const auto& y=b[j].window_points;
            double shared=0.;
            auto l=x.begin(),r=y.begin();
            while(l!=x.end()&&r!=y.end()) {
                if(*l<*r)++l;
                else if(*r<*l)++r;
                else {shared+=packed_weights[*l];++l;++r;}
            }
            row[j].components["full_window_similarity"]=2.*shared/(a[i].window_mass+b[j].window_mass);
            if(priorities[j]==BaselinePriority::jank&&shared==0.) {
                // An adjacent callback at a shared, unambiguous event can
                // locate a reference, but cannot prove shared behavior.
                if(aligned_operation&&row[j].score>0.&&row[j].event_adjacent()&&
                   !get(a[i].frame,"_input_sequence_gap")&&!get(b[j].frame,"_input_sequence_gap")) {
                    row[j].components["ordinal_reference"]=1.;
                    continue;
                }
                row[j].valid=false;
                row[j].components["disjoint_jank_behavior"]=1.;
            }
        }
        // Keep nearby normal frames eligible before optimizing jank count.
        // Preserve the same 60 ms jitter allowance used for interval admission.
        if(aligned_operation) {
            double nearest_animation=key_event_tolerance_us;
            for(const auto& v:row)if(v.valid) {
                const auto it=v.components.find("animation_error_us");
                if(it!=v.components.end())nearest_animation=std::min(nearest_animation,it->second);
            }
            for(auto& v:row)if(v.valid) {
                const auto it=v.components.find("animation_error_us");
                if(it!=v.components.end()&&it->second>std::max(60000.,nearest_animation+2*input_ambiguity_us))v.valid=false;
            }
        }
        // A repeated call alone can be a generic nested marker. Require a
        // combination of names with distinct multiplicities. The overlap
        // coefficient tolerates extra work (e.g. lock waits) on either side.
        if(unified&&a[i].repeated_points.size()>=2)for(std::size_t j=0;j<b.size();++j) {
            auto& v=row[j];
            if(!v.valid||v.crosses_paired_event||v.components.count("ordinal_reference")||
               (v.components.count("scene_conflict")&&v.components.at("scene_conflict")!=0.))continue;
            const auto& x=a[i].repeated_points;
            const auto& y=b[j].repeated_points;
            if(y.size()<2)continue;
            auto l=x.begin(),r=y.begin();
            I shared=0,first=0;bool distinct=false;
            while(l!=x.end()&&r!=y.end()) {
                if(*l<*r)++l;
                else if(*r<*l)++r;
                else {
                    if(!shared)first=l->second;
                    distinct|=l->second!=first;
                    ++shared;++l;++r;
                }
            }
            if(!distinct)continue;
            const double overlap=double(shared)/std::min(x.size(),y.size());
            v.components["repeated_point_matches"]=double(shared);
            v.components["repeated_point_overlap"]=overlap;
            v.components["identity_before_call_counts"]=v.score;
            // Only compare observed neighbors inside the same event segment.
            // A count-only callback has no sequence, not a zero similarity.
            double context=0.;
            int observed=0;
            for(const int d:{-1,1}) {
                const auto u=i+d,w=j+d;
                if(u>=a.size()||w>=b.size()||partition.target[u]!=partition.target[i]||
                   partition.baseline[w]!=partition.baseline[j]||
                   a[u].sequence_ids.empty()||b[w].sequence_ids.empty())continue;
                context+=*sequence_similarity(a[u].sequence_ids,b[w].sequence_ids,packed_weights);
                ++observed;
            }
            double support=overlap;
            if(observed) {
                v.components["neighbor_sequence"]=context/observed;
                support*=1.-preceding_burst_weight*(1.-context/observed);
            }
            v.score+=full_window_weight*support*(1.-v.score);
            v.components["identity_score"]=v.score;
        }
        if(aligned_operation)for(std::size_t j=0;j<row.size();++j) {
            auto& v=row[j];
            if(!v.valid)continue;
            const auto& x=a[i].frame;
            const auto& y=b[j].frame;
            const bool nearby=v.components.count("local_position_residual_us")||
                v.components.count("endpoint_gap_us")||v.components.count("operation_offset_gap_us");
            const auto event=v.components.find("reference_position_residual_us");
            const auto progress=v.components.find("operation_progress_residual_us");
            // A lone, distant event cannot support a weak correspondence
            // just because the adaptive search radius grew to several seconds.
            if(v.score<duration_fallback_below&&event!=v.components.end()&&
               event->second>key_event_tolerance_us&&!nearby) {
                v.valid=false;
                continue;
            }
            // An idle stretch can shift either clock. Reject a sub-strong
            // candidate only when BOTH measured positions disagree.
            if(v.score<strong_frame_similarity&&progress!=v.components.end()&&progress->second>key_event_tolerance_us) {
                const auto phase=drawing_progress(x,y);
                if(phase&&phase->span*std::abs(phase->target-phase->baseline)>key_event_tolerance_us) {
                    v.valid=false;
                    continue;
                }
            }
            const double tx=length(x),by=length(y);
            const double ratio=std::min(tx,by)>0.?std::min(tx,by)/std::max(tx,by):0.;
            if(ratio>0.)v.components["duration_similarity"]=ratio;
            // Duration cannot veto a located callback. For extreme differences
            // require a position just as for weak work, even for repeated paint.
            const bool needs_position=ratio>0.&&ratio<.025&&int_at(x,"_detection_state")==1;
            if(v.score<weak_frame_similarity||needs_position) {
                const auto point=v.components.find("position");
                bool located=point!=v.components.end()&&point->second>=strong_frame_similarity&&
                    v.components.count("preceding_call_support");
                if(event!=v.components.end())located=event->second<=key_event_tolerance_us&&
                    (v.score>=weak_frame_similarity||v.components.at("position_outside_window")==0.);
                else if(progress!=v.components.end())located=progress->second<=key_event_tolerance_us;
                if(!nearby&&!located&&needs_position) {
                    const auto phase=drawing_progress(x,y);
                    located=phase&&phase->span*std::abs(phase->target-phase->baseline)<=event_jitter_us;
                }
                if(!nearby&&!located) {
                    v.valid=false;
                    continue;
                }
                if(nearby)v.components["position_outside_window"]=0.;
                if(v.score<weak_frame_similarity)v.components["weak_position_reference"]=1.;
            }
            reached=6;
        }
        double best_score=0.;
        bool typed_position=false;
        for(const auto& v:row)if(v.valid) {
            best_score=std::max(best_score,v.score);
            typed_position|=v.components.count("event_type_residual_us")!=0;
        }
        if(aligned_operation&&(best_score<weak_frame_similarity||typed_position)) {
            // Resolve equal same-kind offsets by operation progress in the
            // assignment, without treating a local event as a paired anchor.
            for(const auto* locator:{"local_position_residual_us","reference_position_residual_us","event_type_residual_us","operation_progress_residual_us"}) {
                std::optional<double> nearest;
                for(const auto& v:row)if(v.valid)if(const auto it=v.components.find(locator);it!=v.components.end())
                    nearest=nearest?std::min(*nearest,it->second):it->second;
                if(!nearest)continue;
                for(auto& v:row)if(v.valid)if(const auto it=v.components.find(locator);it!=v.components.end()&&it->second==*nearest)
                    v.components["reference_location_only"]=1.;
                break;
            }
        }
        if(aligned_operation&&event_priority&&best_score>=weak_frame_similarity&&!typed_position) {
            // Compare within the leading compatible scene/window preference.
            // A confirmed event or bracket keeps the existing behavior ranking.
            const Similarity* leader=nullptr;
            const auto preference=[](const Similarity& v) {
                const auto outside=v.components.find("position_outside_window");
                return std::make_tuple(v.window_phase_supported,
                    outside==v.components.end()||outside->second==0.);
            };
            bool first_frame=false;
            for(const auto& v:row)if(v.valid&&v.components.at("scene_conflict")==0.) {
                first_frame=first_frame||v.components.at("selection_tier")==3.;
                if(!leader||std::make_pair(preference(v),v.score)>
                            std::make_pair(preference(*leader),leader->score))leader=&v;
            }
            if(leader&&leader->score>0.&&!first_frame) {
                std::vector<std::size_t> near;
                bool calibrated=false;
                for(std::size_t j=0;j<b.size();++j) {
                    const auto& v=row[j];
                    if(!v.valid||v.components.at("scene_conflict")!=0.||preference(v)!=preference(*leader)||
                       leader->score-v.score>near_behavior_margin)continue;
                    near.push_back(j);
                    calibrated=calibrated||key_event_priority(a[i].frame,b[j].frame)>=2||
                        has_paired_semantic_bracket(i,j);
                }
                episode_eligible[i]=!calibrated;
                if(!calibrated&&near.size()>1) {
                    const auto nearest=[&](bool by_event) {
                        std::vector<std::pair<std::size_t,double>> located;
                        for(const auto j:near) {
                            if(by_event) {
                                if(const auto position=event_position_cost(a[i].frame,b[j].frame,sigma,tau,true))
                                    located.emplace_back(j,position->residual);
                            } else if(const auto residual=operation_progress_residual(a[i].frame,b[j].frame)) {
                                located.emplace_back(j,*residual);
                            }
                        }
                        if(located.size()<2)return false;
                        const auto best=std::min_element(located.begin(),located.end(),[](const auto& x,const auto& y){
                            return x.second<y.second;
                        });
                        // A relative winner hundreds of milliseconds away is
                        // still weak position evidence. Keep behavior ranking
                        // when even the nearest comparable location disagrees.
                        if(best->second>sigma)return true;
                        for(const auto& [j,residual]:located) {
                            auto& components=row[j].components;
                            components["reference_candidate_residual_us"]=residual;
                            if(residual!=best->second)continue;
                            components["reference_location_only"]=1.;
                            components["reference_near_behavior_candidates"]=double(near.size());
                            components["reference_location_uses_event"]=by_event?1.:0.;
                            components["reference_location_residual_us"]=residual;
                        }
                        return true;
                    };
                    if(!nearest(true))nearest(false);
                }
            }
        }
        const bool duration_fallback=!aligned_operation&&best_score<duration_fallback_below;
        if(aligned_operation&&event_priority) {
            double peak=0.;
            for(auto& v:row)if(v.valid&&!v.crosses_paired_event&&v.components.at("scene_conflict")==0.&&
                !v.components.count("ordinal_reference")&&v.score>=strong_frame_similarity) {
                // A shared preceding burst alone cannot identify a callback.
                const auto window=v.components.find("full_window_similarity");
                if(v.local_score()<strong_frame_similarity&&
                   (window==v.components.end()||window->second<strong_frame_similarity))continue;
                v.behavior_rank=v.score;
                peak=std::max(peak,v.score);
            }
            // Near-identical redraws cannot be ordered by tiny score differences.
            for(auto& v:row) {
                if(v.behavior_rank>0.&&peak-v.score<=near_behavior_margin)v.behavior_rank=peak;
                // Service drift alone never rejects a candidate. With a strong
                // alternative, do not promote a weak callback on status alone.
                if(v.service_drift&&peak>0.&&v.valid&&!v.behavior_rank&&!v.early_ordinal_match&&
                   v.key_event_weight==0.)
                    v.components["weak_service_timing"]=1.;
            }
            // A different phase or an onset paired to a later burst still
            // competes on its own evidence, without a status-only advantage.
            if(const auto phase=int_at(a[i].frame,"_drawing_pair")) {
                const auto edge=int_at(a[i].frame,"_drawing_edge").value_or(0);
                for(std::size_t j=0;j<row.size();++j) {
                    auto& v=row[j];
                    if(!v.valid||v.behavior_rank>0.||v.early_ordinal_match||
                       v.components.at("selection_tier")>=2.||has_paired_semantic_bracket(i,j))continue;
                    const auto other=int_at(b[j].frame,"_drawing_pair");
                    if(other&&(other!=phase||(edge&&edge*int_at(b[j].frame,"_drawing_edge").value_or(0)<0)))
                        v.components["weak_drawing_alignment"]=1.;
                }
            }
        }
        std::vector<std::size_t> ranked;
        for(std::size_t j=0;j<row.size();++j)
            if(row[j].valid||row[j].components.count("key_event_distance_conflict")||
               row[j].components.count("disjoint_jank_behavior"))ranked.push_back(j);
        const auto score_rank=[&](std::size_t j){return std::llround(candidate_ranking_score(row[j],event_priority)*1e8);};
        if(ranked.size()>1) {
            // Gain is fixed only for this sort. Later stages can change the
            // evidence and must still compute their own assignment gains.
            std::vector<std::pair<AssignmentScore,std::size_t>> gains;
            gains.reserve(ranked.size());
            for(const auto j:ranked)
                gains.emplace_back(frame_assignment_gain(row[j],durations[j],priorities[j],radar_priority,
                    prefer_longer||duration_fallback,event_priority,prefer_longer||duration_fallback,unified),j);
            std::sort(gains.begin(),gains.end(),[](const auto& x,const auto& y){
                return x.first==y.first?x.second<y.second:x.first>y.first;
            });
            for(std::size_t k=0;k<ranked.size();++k)ranked[k]=gains[k].second;
        }
        // A marker may be missing while the callback is still observed.
        // Retain a reference only inside the same measured interval, without
        // taking the first frame of a neighboring input.
        if(aligned_operation)for(const auto j:ranked)
            if(row[j].valid&&(get(a[i].frame,"_input_sequence_gap")||get(b[j].frame,"_input_sequence_gap"))) {
                const auto position=event_position_cost(a[i].frame,b[j].frame,sigma,tau,true);
                const auto& other=get(a[i].frame,"_input_sequence_gap")?b[j].frame:a[i].frame;
                const auto* input=get(other,"_interaction_v2");
                const auto* bounds=get(other,"_operation_event_position");
                row[j].valid=position&&position->left&&position->right&&
                    *position->left<=input_ambiguity_us&&*position->right<=input_ambiguity_us&&
                    value(*bounds,"before_id")>0&&value(*bounds,"after_id")>0&&
                    !(input&&int_at(*input,"frame_gap")==0);
                row[j].components["input_sequence_gap"]=1.;
            }
        // Keep rejected input-gap clues for diagnostics, behind admitted candidates.
        std::stable_partition(ranked.begin(),ranked.end(),[&](auto j){return row[j].valid;});
        first_candidate.push_back(ranked.empty()?b.size():ranked.front());
        const bool ambiguous=ranked.size()>1&&priorities[ranked[0]]==priorities[ranked[1]]&&score_rank(ranked[0])==score_rank(ranked[1]);
        A ranked_rows;for(std::size_t k=0;k<std::min<std::size_t>(5,ranked.size());++k){const auto j=ranked[k];O components;for(const auto& c:row[j].components)components[c.first]=c.second;
            ranked_rows.emplace_back(O{{"baseline_frame_key",key(b[j].frame)},{"baseline_priority",priority_name(priorities[j])},{"score",row[j].score},{"components",std::move(components)}});
            auto candidate_cost=audit_object_cost({"admitted","sub_reason","baseline_frame_ref"});
            candidate_cost.add(audit_frame_cost(b[j].frame));candidate_cost.add(audit_string_cost("insufficient_identity_or_position_evidence"));
            if(audit_budget.admit(candidate_cost,4)) {
                const bool accepted=row[j].valid;
                ranked_rows.back()["admitted"]=accepted;
                ranked_rows.back()["sub_reason"]=accepted?"candidate_admitted":
                    row[j].components.count("disjoint_jank_behavior")?"disjoint_jank_behavior":
                    row[j].components.count("key_event_distance_conflict")?"key_event_distance_conflict":"insufficient_identity_or_position_evidence";
                ranked_rows.back()["baseline_frame_ref"]=audit_frame_ref(b[j].frame,"baseline");
            }}candidates.emplace_back(O{{"target_frame_key",key(a[i].frame)},{"matching_route",aligned_operation?"aligned":"strict"},{"route_reason",aligned_operation?"operation_sequence_alignment":"legacy_frame_comparison"},{"candidates",std::move(ranked_rows)}});
        if(audit_budget.admit(audit_object_cost({"candidate_count","omitted_candidates","truncated","ambiguous"}),4)){
            auto& item=candidates.back();item["candidate_count"]=I(ranked.size());item["omitted_candidates"]=I(ranked.size()-std::min<std::size_t>(5,ranked.size()));
            item["truncated"]=ranked.size()>5;item["ambiguous"]=ambiguous;
        }
        static constexpr const char* reasons[]={"no_comparable_drawing","drawing_region_mismatch",
            "event_segment_mismatch","baseline_state_unavailable",
            "baseline_candidates_occupied","event_position_mismatch","no_compatible_candidates"};
        exclusions.push_back(reasons[aligned_operation?reached:6]);
        facts.push_back(std::move(row));
    }
    // Every frame pair competes for the same ordered one-to-one capacity.
    AssignmentScore total{};
    auto ordered=select_frame_pairs(facts,durations,priorities,radar_priority,prefer_longer,event_priority,duration_fallback_below,control,total,unified);
    if(assignment_score)*assignment_score=total;
    std::sort(ordered.begin(),ordered.end());
    std::vector<std::size_t> selected_indices(indices.begin(),indices.end());A matches,unmatched;std::set<std::size_t> used;
    // Preserve the full scoring background. Only a replacement must stay in
    // the original priority class and on the same side of a paired event.
    const auto same_priority=[&](const auto& row,std::size_t j,std::size_t original) {
        return (!unified||priorities[original]!=BaselinePriority::jank||j==original)&&
               priorities[j]==priorities[original]&&
               row[j].behavior_rank>=row[original].behavior_rank&&
               row[j].crosses_paired_event==row[original].crosses_paired_event;
    };
    if(std::any_of(ordered.begin(),ordered.end(),[&](const auto& pair){return episode_eligible[selected_indices[pair.first]];})) {
        std::vector<PointEpisode> episodes;
        episodes.reserve(b.size());
        for(std::size_t j=0;j<b.size();++j)episodes.emplace_back(point_episode(b,j));
        auto adjusted=ordered;
        std::vector<I> shifts;
        std::vector<double> scores(b.size()),background;
        for(std::size_t p=0;p<ordered.size();++p) {
            const auto [k,original]=ordered[p];
            const auto i=selected_indices[k];
            if(!episode_eligible[i]||key_event_priority(a[i].frame,b[original].frame)>=2||
               has_paired_semantic_bracket(i,original))continue;
            check_cancelled(control);
            const auto target=point_episode(a,i);
            if(target.size()<3)continue;
            auto& row=facts[k];
            const bool original_phase=row[original].window_phase_supported;
            const auto same_scene=[&](std::size_t j) {
                return row[j].valid&&row[j].components.at("scene_conflict")==0.&&
                    row[j].window_phase_supported==original_phase;
            };
            if(!same_scene(original))continue;
            background.clear();
            std::fill(scores.begin(),scores.end(),-1.);
            for(std::size_t j=0;j<b.size();++j)if(same_scene(j)&&episodes[j].size()>=3) {
                scores[j]=point_episode_similarity(target,episodes[j],shifts);
                background.push_back(scores[j]);
            }
            if(background.size()<8)continue;
            const auto [minimum,maximum]=std::minmax_element(background.begin(),background.end());
            if(*maximum-*minimum<=.05)continue;
            const auto middle=background.begin()+(background.size()-1)/2;
            std::nth_element(background.begin(),middle,background.end());
            const double median=*middle;
            for(std::size_t j=0;j<b.size();++j)if(scores[j]>=0.) {
                auto& pair=row[j];
                pair.components["point_episode_identity_before"]=pair.score;
                pair.components["point_episode_similarity"]=scores[j];
                pair.components["point_episode_background"]=median;
                pair.score=std::clamp(pair.score+.82*(scores[j]-median),0.,1.);
                pair.components["identity_score"]=pair.score;
            }
            const auto first=p?ordered[p-1].second+1:0;
            const auto stop=p+1<ordered.size()?ordered[p+1].second:b.size();
            const auto rank=[&](std::size_t j){return candidate_ranking_score(row[j],true);};
            double best=rank(original);
            auto winner=original;
            for(auto j=first;j<stop;++j)if(same_priority(row,j,original)&&same_scene(j)&&rank(j)>best) {
                best=rank(j);
                winner=j;
            }
            constexpr double margin=.03;
            std::vector<std::size_t> near;
            for(auto j=first;j<stop;++j)if(same_priority(row,j,original)&&same_scene(j)&&best-rank(j)<=margin)near.push_back(j);
            if(near.size()==1&&best-rank(original)>margin&&scores[original]>=0.&&
               scores[winner]-scores[original]>=.10&&row[winner].components.at("point_episode_identity_before")>0.) {
                adjusted[p].second=winner;
            } else if(near.size()>1) {
                for(const bool by_event:{true,false}) {
                    std::vector<std::pair<double,std::size_t>> located;
                    for(const auto j:near) {
                        if(by_event) {
                            if(const auto position=event_position_cost(a[i].frame,b[j].frame,sigma,tau,true))
                                located.emplace_back(position->residual,j);
                        } else if(const auto residual=operation_progress_residual(a[i].frame,b[j].frame))
                            located.emplace_back(*residual,j);
                    }
                    if(located.size()<2)continue;
                    std::partial_sort(located.begin(),located.begin()+2,located.end());
                    const auto [residual,j]=located.front();
                    if(residual<=sigma&&residual<located[1].first) {
                        adjusted[p].second=j;
                        auto& fields=row[j].components;
                        fields["reference_location_only"]=1.;
                        fields["reference_near_behavior_candidates"]=double(near.size());
                        fields["reference_location_uses_event"]=by_event?1.:0.;
                        fields["reference_location_residual_us"]=residual;
                    }
                    break;
                }
            }
        }
        for(std::size_t p=1;p<ordered.size();++p)if(adjusted[p-1].second>=adjusted[p].second) {
            adjusted[p-1]=ordered[p-1];
            adjusted[p]=ordered[p];
        }
        for(std::size_t p=0;p<ordered.size();++p)if(adjusted[p]!=ordered[p]) {
            const auto [k,j]=adjusted[p];
            facts[k][j].components["point_episode_reference"]=1.;
            ordered[p]=adjusted[p];
        }

        const auto baseline_behavior=embedding_behavior(b);
        const auto target_behavior=embedding_behavior(a);
        EmbeddingVocabulary vocabulary;
        std::vector<FrameDocument> documents;
        documents.reserve(b.size());
        for(std::size_t j=0;j<b.size();++j)
            documents.push_back(embedding_document(b,baseline_behavior,j,episodes[j],vocabulary,true));
        check_cancelled(control);
        const FrameEmbeddingModel embedding(documents,vocabulary.size());
        std::vector<FrameEmbedding> baseline_embedding;
        baseline_embedding.reserve(b.size());
        for(const auto& document:documents)baseline_embedding.push_back(embedding.project(document));
        const auto present=[](const auto& vector) {
            return std::any_of(vector.begin(),vector.end(),[](double value){return value!=0.;});
        };
        const auto cosine_similarity=[](const FrameEmbedding& x,const FrameEmbedding& y) {
            return std::clamp(std::inner_product(x.begin(),x.end(),y.begin(),0.),0.,1.);
        };
        using CenterGroup=std::tuple<std::string,I,std::string>;
        std::vector<FrameEmbedding> target_embedding;
        target_embedding.reserve(selected_indices.size());
        std::vector<CenterGroup> group_keys;
        group_keys.reserve(selected_indices.size());
        std::map<CenterGroup,std::vector<std::size_t>> centers;
        for(std::size_t k=0;k<selected_indices.size();++k) {
            const auto i=selected_indices[k];
            const auto& target=a[i].frame;
            group_keys.emplace_back(str(target,"_vnext_source_id"),int_at(target,"thread_id").value_or(0),
                                    str(target,"_frame_platform"));
            target_embedding.push_back(embedding.project(embedding_document(
                a,target_behavior,i,point_episode(a,i),vocabulary,false)));
            if(present(target_embedding.back()))centers[group_keys.back()].push_back(k);
        }
        struct BestCenters {std::size_t first=0;double best=0.,second=0.;};
        std::map<CenterGroup,std::vector<BestCenters>> nearest_centers;
        std::vector<double> rivals(b.size());
        constexpr double weight=.24;
        constexpr double margin=.03/(1.+weight);
        enum class ScorePass {cosine,competition,trajectory};
        std::vector<std::optional<LocalTrajectories>> baseline_trajectories(b.size());
        for(const auto pass:{ScorePass::cosine,ScorePass::competition,ScorePass::trajectory}) {
            const bool competition=pass==ScorePass::competition;
            const bool trajectory=pass==ScorePass::trajectory;
            adjusted=ordered;
            for(std::size_t p=0;p<ordered.size();++p) {
                const auto [k,original]=ordered[p];
                const auto i=selected_indices[k];
                if(!episode_eligible[i]||key_event_priority(a[i].frame,b[original].frame)>=2||
                   has_paired_semantic_bracket(i,original))continue;
                check_cancelled(control);
                const auto& target=target_embedding[k];
                if(!trajectory&&!present(target))continue;
                const std::vector<BestCenters>* nearest=nullptr;
                if(competition) {
                    const auto& members=centers.at(group_keys[k]);
                    if(members.size()<2)continue;
                    auto [it,inserted]=nearest_centers.try_emplace(group_keys[k]);
                    nearest=&it->second;
                    if(inserted) {
                        auto& group_scores=it->second;
                        group_scores.resize(b.size());
                        for(const auto center:members) {
                            check_cancelled(control);
                            for(std::size_t j=0;j<b.size();++j) {
                                const auto similarity=cosine_similarity(target_embedding[center],baseline_embedding[j]);
                                auto& best=group_scores[j];
                                if(similarity>best.best)best={center,similarity,best.best};
                                else best.second=std::max(best.second,similarity);
                            }
                        }
                    }
                }
                auto& row=facts[k];
                const bool original_phase=row[original].window_phase_supported;
                const auto same_scene=[&](std::size_t j) {
                    return row[j].valid&&row[j].components.at("scene_conflict")==0.&&
                        row[j].window_phase_supported==original_phase;
                };
                if(!same_scene(original))continue;
                background.clear();
                std::fill(scores.begin(),scores.end(),-1.);
                if(trajectory) {
                    const auto patterns=frame_trajectories(a,i);
                    if(patterns.empty())continue;
                    for(std::size_t j=0;j<b.size();++j)if(same_scene(j)) {
                        if(!baseline_trajectories[j])baseline_trajectories[j]=frame_trajectories(b,j);
                        if(const auto similarity=local_trajectory_similarity(patterns,*baseline_trajectories[j])) {
                            scores[j]=*similarity;
                            background.push_back(*similarity);
                        }
                    }
                } else for(std::size_t j=0;j<b.size();++j)if(same_scene(j)&&present(baseline_embedding[j])) {
                    const auto own=cosine_similarity(target,baseline_embedding[j]);
                    if(nearest) {
                        const auto& best=(*nearest)[j];
                        rivals[j]=best.first==k?best.second:best.best;
                        scores[j]=std::max(0.,own-rivals[j]);
                    } else scores[j]=own;
                    background.push_back(scores[j]);
                }
                if(background.size()<(trajectory?2u:3u))continue;
                const auto [minimum,maximum]=std::minmax_element(background.begin(),background.end());
                if(*maximum-*minimum<=.02)continue;
                const auto neutral=median(background);
                const auto original_score=row[original].score;
                for(std::size_t j=0;j<b.size();++j)if(same_scene(j)) {
                    auto& pair=row[j];
                    if(trajectory) {
                        if(scores[j]<0.)continue;
                        const auto support=std::max(0.,scores[j]-neutral);
                        if(support==0.)continue;
                        pair.components["identity_before_local_trajectory"]=pair.score;
                        pair.components["local_trajectory_support"]=support;
                        pair.score+=(1.-pair.score)*local_trajectory_weight*support;
                    } else if(competition) {
                        pair.components["identity_before_target_competition"]=pair.score;
                        if(scores[j]>=0.) {
                            pair.components["target_competition_affinity"]=scores[j];
                            pair.components["target_competition_rival_cosine"]=rivals[j];
                        }
                    } else {
                        pair.components["identity_before_svd"]=pair.score;
                        if(scores[j]>=0.)pair.components["frame_svd_cosine"]=scores[j];
                    }
                    if(!trajectory)pair.score=(pair.score+weight*(scores[j]>=0.?scores[j]:neutral))/(1.+weight);
                    pair.components["identity_score"]=pair.score;
                }
                const auto first=p?ordered[p-1].second+1:0;
                const auto stop=p+1<ordered.size()?ordered[p+1].second:b.size();
                const auto rank=[&](std::size_t j){return candidate_ranking_score(row[j],true);};
                auto winner=original;
                for(auto j=first;j<stop;++j)if(same_priority(row,j,original)&&same_scene(j)&&rank(j)>rank(winner))winner=j;
                if(winner==original||rank(winner)-rank(original)<=margin||
                   scores[original]<0.||scores[winner]-scores[original]<=.05||original_score<=0.)continue;
                bool unique=true;
                for(auto j=first;j<stop;++j)if(j!=winner&&same_priority(row,j,original)&&same_scene(j)&&rank(winner)-rank(j)<=margin) {
                    unique=false;
                    break;
                }
                if(unique)adjusted[p].second=winner;
            }
            for(std::size_t p=1;p<ordered.size();++p)if(adjusted[p-1].second>=adjusted[p].second) {
                adjusted[p-1]=ordered[p-1];
                adjusted[p]=ordered[p];
            }
            for(std::size_t p=0;p<ordered.size();++p)if(adjusted[p]!=ordered[p]) {
                const auto [k,j]=adjusted[p];
                facts[k][j].components[trajectory?"local_trajectory_reference":
                    competition?"target_competition_reference":"frame_svd_reference"]=1.;
                ordered[p]=adjusted[p];
            }
        }
    }
    const auto ambiguous_anchor=[](const V& frame) {
        const auto* position=get(frame,"_operation_event_position");
        if(!position)return false;
        if(int_at(*position,"before_id").value_or(0)>0) {
            const auto* interaction=get(frame,"_interaction_v2");
            const bool unpaired_since_anchor=interaction&&get(*interaction,"operation_event_paired")&&
                !truthy(get(*interaction,"operation_event_paired"))&&
                value(*interaction,"offset_us")<value(*position,"elapsed_us");
            return truthy(get(*position,"before_ambiguous"))||unpaired_since_anchor;
        }
        return truthy(get(*position,"after_ambiguous"));
    };
    std::set<std::size_t> available;
    const auto emit_match=[&](std::size_t k,std::size_t j,bool reused) {
        const auto i=selected_indices[k];
        const auto& v=facts[k][j];used.insert(i);O components;for(const auto& c:v.components)components[c.first]=c.second;const auto identity_features=aligned_feature_score(v.components,identity_coefficients);components["observed_similarity"]=identity_features.observed;components["feature_coverage"]=identity_features.coverage;if(const auto temporal=event_position_cost(a[i].frame,b[j].frame,sigma,tau)){components["event_time_weight"]=temporal->time_weight;if(temporal->progress)components["event_progress_deviation"]=*temporal->progress;if(temporal->right)components["next_event_distance_us"]=*temporal->right;}const bool position=v.components.count("position_correspondence");const bool timed=(v.components.count("event_position_cost")||v.components.count("event_relative_distance_us"))&&(v.components.at("duration_fallback")>0||prefer_longer||v.components.count("reference_location_only"));const bool located=v.components.count("paired_event_residual_us")&&v.score<strong_frame_similarity;const auto basis=located?"event_relative_time_fallback":timed?"event_relative_time_fallback":v.components.at("duration_fallback")>0?"longest_baseline_fallback":position?(v.components.at("identity_score")>=model.minimum?"position_and_behavior":"position"):operation&&v.components.at("identity_score")<model.minimum?"operation_anchors":"behavior";A reasons=v.reasons;if(reused)reasons.emplace_back("该基线帧同时匹配另一目标帧");else if(located)reasons.emplace_back(v.components.count("callback_ordinal_gap")?"共同事件后按帧序号接近度选择":"共同事件后按相对时间和区间进度选择");else if(prefer_longer||v.components.at("duration_fallback")>0)reasons.emplace_back("同档内按最长基线帧兜底，保持一对一顺序");else reasons.emplace_back("同档内按关键事件、位置和行为择优，基线帧不重复");if(partition.target[i])reasons.emplace_back("同一事件时间片："+partition.boundaries[partition.target[i]-1].name);V match=O{{"target_index",std::int64_t(i)},{"baseline_index",std::int64_t(j)},{"target_frame_key",key(a[i].frame)},{"baseline_frame_key",key(b[j].frame)},{"score",std::nearbyint(v.score*10000)/10000},{"quality",v.components.at("duration_fallback")>0||(value(model.diagnostics,"background_count")>=64&&!truthy(get(model.diagnostics,"separable")))?"low":"medium"},{"reasons",std::move(reasons)},{"similarity_components",std::move(components)},{"event_segment",std::int64_t(partition.target[i])},{"pair_difference",difference(a[i].frame,b[j].frame)},{"match_basis",basis}};if(event_priority) {
            // Numerical handoff only. New optional diagnostics are admitted
            // after every pre-existing audit row has had its budget chance.
            match["_key_event_signal"]=A{v.key_event_weight,v.key_event_similarity,candidate_ranking_score(v,true)};
            match["selection_evidence"]=O{{"identity_score",v.components.at("identity_score")},
                {"scene_conflict",v.components.at("scene_conflict")},
                {"position_cost",v.components.count("event_position_cost")?V(v.components.at("event_position_cost")):V()},
                {"ranking_score",candidate_ranking_score(v,true)}};
            if(const auto before=v.components.find("identity_before_svd");before!=v.components.end()) {
                const auto similarity=v.components.find("frame_svd_cosine");
                match["selection_evidence"]["frame_svd"]=O{{"original_score",before->second},
                    {"cosine_similarity",similarity==v.components.end()?V():V(similarity->second)},
                    {"weight",.24/1.24}};
            }
            if(const auto before=v.components.find("identity_before_target_competition");before!=v.components.end()) {
                const auto affinity=v.components.find("target_competition_affinity");
                const auto rival=v.components.find("target_competition_rival_cosine");
                match["selection_evidence"]["target_competition"]=O{{"original_score",before->second},
                    {"affinity",affinity==v.components.end()?V():V(affinity->second)},
                    {"strongest_other_cosine",rival==v.components.end()?V():V(rival->second)},
                    {"weight",.24/1.24}};
            }
            if(const auto before=v.components.find("identity_before_local_trajectory");before!=v.components.end()) {
                match["selection_evidence"]["local_trajectory"]=O{{"original_score",before->second},
                    {"support",v.components.at("local_trajectory_support")},{"weight",local_trajectory_weight}};
            }
            if(v.components.count("point_episode_similarity")) {
                match["selection_evidence"]["point_episode"]=O{
                    {"original_identity_score",v.components.at("point_episode_identity_before")},
                    {"similarity",v.components.at("point_episode_similarity")},
                    {"candidate_background",v.components.at("point_episode_background")}};
            }
            if(v.components.count("preceding_burst")) {
                const auto evidence=preceding_burst_similarity(a[i],b[j]);
                A shared;
                for(const auto& name:evidence.target->names) {
                    if(shared.size()>=6)break;
                    if(name.size()<=audit_scalar_limit&&std::binary_search(evidence.baseline->names.begin(),evidence.baseline->names.end(),name))
                        shared.emplace_back(name);
                }
                match["selection_evidence"]["preceding_burst"]=O{{"score",evidence.similarity},
                    {"shared_point_count",I(evidence.shared)},{"shared_points",std::move(shared)},
                    {"target_start_ns",evidence.target->start_ns},{"target_end_ns",evidence.target->end_ns},
                    {"baseline_start_ns",evidence.baseline->start_ns},{"baseline_end_ns",evidence.baseline->end_ns},
                    {"local_identity_score",v.components.at("local_identity_score")}};
            }
            auto& explanation=std::get<A>(match["reasons"].data);
            if(aligned_operation)append_similarity_reasons(explanation,a[i],b[j],weights,v.components);
            explanation.erase(std::remove_if(explanation.begin(),explanation.end(),[](const V& reason) {
                const auto text=string(&reason);
                return text.rfind("行为身份 ",0)==0||text.rfind("时间参照 ",0)==0||
                    text.rfind("帧长相似度 ",0)==0||text.rfind("同档内按最长基线帧兜底",0)==0;
            }),explanation.end());
            if(v.components.count("weak_position_reference")||v.components.count("reference_near_behavior_candidates"))
                explanation.emplace_back("行为证据弱或候选得分接近，按可核对的位置和帧长选择");
            else explanation.emplace_back("场景兼容时依次优先基线丢帧、有雷达的正常帧、长帧、普通帧，同档比较行为相似度（非准确率）");
            if(aligned_operation) {
                for(const auto& item:{std::make_pair("target_event_position",get(a[i].frame,"_operation_event_position")),
                                      std::make_pair("baseline_event_position",get(b[j].frame,"_operation_event_position"))})
                    match["selection_evidence"][item.first]=copy(item.second);
                if(const auto it=v.components.find("event_type_residual_us");it!=v.components.end()) {
                    match["selection_evidence"]["position_reference"]=O{
                        {"basis","event_type_and_progress"},{"kind",str(*get(a[i].frame,"_unpaired_event"),"kind")},
                        {"residual_us",it->second},{"operation_progress_residual_us",v.components.at("operation_progress_residual_us")}};
                }
            }
            if(const auto stage=drawing_progress(a[i].frame,b[j].frame))
                match["selection_evidence"]["drawing_progress"]=O{{"target",stage->target},{"baseline",stage->baseline}};
            for(const auto name:{"same_ordinal_before","same_ordinal_after","ordinal_reference"})
                if(v.components.count(name))match["selection_evidence"][name]=v.components.at(name);
            const auto tier=int(v.components.at("selection_tier"));
            match["selection_tier"]=tier==3?"key_event_first_frame":v.key_event_weight>0?"key_event_proximity":timed?"event_time_fallback":(aligned_operation||tier==1)?"score_preferred":"longest_fallback";
            if(tier==3&&v.components.at("scene_conflict")==0.)match["quality"]="high";
            match["selection_evidence"]["target_window_phase"]=copy(get(a[i].frame,"_window_phase"));
            match["selection_evidence"]["baseline_window_phase"]=copy(get(b[j].frame,"_window_phase"));
            match["selection_evidence"]["window_phase_support"]=v.window_phase_supported?1.:0.;
            match["selection_evidence"]["reference_position_band"]=V();
            match["selection_evidence"]["reference_event_time_weight"]=v.components.count("reference_event_time_weight")?V(v.components.at("reference_event_time_weight")):V();
            match["selection_evidence"]["reference_position_search_radius_us"]=v.components.count("reference_position_search_radius_us")?V(v.components.at("reference_position_search_radius_us")):V();
            match["selection_evidence"]["reference_position_in_window"]=v.components.count("reference_position_in_window")?V(v.components.at("reference_position_in_window")>0.):V();
            match["selection_evidence"]["reference_position_residual_us"]=v.components.count("reference_position_residual_us")?V(v.components.at("reference_position_residual_us")):V();
        }
        if(const auto proposal=proposed.find(i);proposal!=proposed.end()&&(!event_priority||v.components.at("selection_tier")<2||proposal->second.baseline==j)){match["position_evidence"]=proposal->second.evidence;if(proposal->second.baseline!=j){match["position_conflict_baseline_frame_key"]=key(b[proposal->second.baseline].frame);match["quality"]="low";std::get<A>(match["reasons"].data).emplace_back("位置路径与行为路径存在分歧，保留候选供核对，不声称唯一对应");}}A alternatives;for(std::size_t c=0;c<b.size();++c)if(facts[k][c].valid&&priorities[c]==priorities[j]&&std::abs(facts[k][c].score-v.score)<=.03&&(render(b[c].frame)||str(b[c].frame,"_frame_platform")=="harmony"))alternatives.emplace_back(key(b[c].frame));if(alternatives.size()>1){match["equivalent_baseline_frame_keys"]=std::move(alternatives);std::get<A>(match["reasons"].data).emplace_back("存在近似绘制候选，不声称唯一对应帧");}
        std::size_t near_count=0;std::array<std::size_t,5> near{};std::size_t retained=0;
        auto near_cost=audit_object_cost({"near_candidate_count","near_candidates_omitted","near_candidates_truncated","ambiguous","near_candidate_frame_keys"});
        for(std::size_t c=0;c<b.size();++c)if(facts[k][c].valid&&priorities[c]==priorities[j]&&std::abs(facts[k][c].score-v.score)<=.03) {
            ++near_count;
            if(retained<near.size()) {const auto* sid=audit_borrow_text(get(b[c].frame,"trace_path_id"));const auto* fn=audit_borrow_text(get(b[c].frame,"function_name"));
                if(sid&&fn&&sid->size()+fn->size()+2<=audit_scalar_limit){near[retained++]=c;const auto length=sid->size()+fn->size()+2;
                    near_cost.add({length>15?2*(length+1)+32:0,length,6*length+2,0,true});}}
        }
        if(near_count>1&&(!event_priority||v.components.at("selection_tier")<2))match["quality"]="low";
        near_cost.memory+=2*retained*sizeof(V)+128;
        if(audit_budget.admit(near_cost,4)) {
            match["near_candidate_count"]=I(near_count);match["near_candidates_omitted"]=I(near_count-retained);
            match["near_candidates_truncated"]=near_count!=retained;match["ambiguous"]=near_count>1;
            A near_keys;near_keys.reserve(retained);for(std::size_t p=0;p<retained;++p)near_keys.emplace_back(key(b[near[p]].frame));
            match["near_candidate_frame_keys"]=std::move(near_keys);
        }
        const auto* position_evidence=get(match,"position_evidence");const bool conflict=has(match,"position_conflict_baseline_frame_key");std::string event=position_evidence?str(*position_evidence,"event"):std::string();if(partition.target[i]){const auto& boundary=partition.boundaries[partition.target[i]-1];event=boundary.name;if(boundary.semantic){const auto* identity=array(&boundary.identity);if(identity&&!identity->empty())event=string(&identity->front())+"（"+(boundary.meaning.empty()?"同一事件":boundary.meaning)+"）";}}
        const auto position_basis=position_evidence?str(*position_evidence,"basis"):std::string();std::string summary;if(!conflict&&(position_basis=="first_main_frame"||position_basis=="first_drawing_frame"))summary="相同"+(event.empty()?std::string("输入／resume事件"):event)+"后的"+(position_basis=="first_drawing_frame"?"首个绘制帧":"首帧");else if(!conflict&&position_basis=="near_paired_event")summary="基于共同"+(event.empty()?std::string("关键"):event)+"事件附近的位置";else{std::string shared;bool lifecycle=false;for(const auto& r:std::get<A>(match["reasons"].data)){const auto text=string(&r);const std::string prefix="双侧局部共有点位：";if(shared.empty()&&text.compare(0,prefix.size(),prefix)==0)shared=text.substr(prefix.size());if(text.find("生命周期阶段及顺序一致")!=std::string::npos)lifecycle=true;}if(!shared.empty()){const auto first=shared.find("、");const auto second=first==std::string::npos?std::string::npos:shared.find("、",first+std::string("、").size());if(second!=std::string::npos)shared.resize(second);summary="基于共同"+shared+"点位";}else if(!event.empty())summary="同一"+event+"事件区间内的行为对应";else if(lifecycle)summary="生命周期阶段及顺序一致，绘制行为对应";else summary="绘制行为与前后事件顺序对应";if(conflict||has(match,"equivalent_baseline_frame_keys"))summary+="（存在近似候选）";}if(timed)summary="双向事件时间与区间进度兜底";else if(v.components.at("duration_fallback")>0)summary="同操作内低分候选按最长基线帧兜底";match["reason_summary"]=summary;
        if(event_priority) {
            const auto tier=int(v.components.at("selection_tier"));
            if(tier==3)match["reason_summary"]="Same key event: first subsequent frame";
            else if(v.key_event_weight>0)match["reason_summary"]="Paired key events: continuous proximity and behavior preference";
        }
        if(v.components.count("repeated_point_matches")) {
            std::get<A>(match["reasons"].data).emplace_back("共同重复调用点位及次数一致："+std::to_string(I(v.components.at("repeated_point_matches")))+" 项");
        }
        if(located)match["reason_summary"]=v.components.count("callback_ordinal_gap")?
            "共同事件后的帧序号接近":"共同事件后的相对时间或进度接近";
        if(event_priority&&v.components.count("scene_conflict")&&v.components.at("scene_conflict")>0) {
            match["quality"]="low";
        }
        const bool selected_calibrated=!event_priority||v.event_adjacent()||key_event_priority(a[i].frame,b[j].frame)>=2||
            has_paired_semantic_bracket(i,j);
        if(aligned_operation) {
            match["matching_route"]="aligned";
            match["route_reason"]="operation_sequence_alignment";
            const bool anchor_ambiguous=v.components.count("input_sequence_gap")||
                ambiguous_anchor(a[i].frame)||ambiguous_anchor(b[j].frame);
            const auto local_score=v.local_score();
            const bool located_ambiguity=v.components.count("reference_near_behavior_candidates");
            const bool episode_reference=v.components.count("point_episode_reference");
            const bool svd_reference=v.components.count("frame_svd_reference");
            const bool competition_reference=v.components.count("target_competition_reference");
            const bool trajectory_reference=v.components.count("local_trajectory_reference");
            const auto window=v.components.find("full_window_similarity");
            bool weak_ordinal=v.event_adjacent()&&local_score<duration_fallback_below&&
                (window==v.components.end()||window->second<duration_fallback_below);
            if(weak_ordinal) {
                // Partial coverage can depress every absolute score. A measured
                // lead over the other callbacks provides independent support.
                std::optional<double> rival;
                for(const auto& other:facts[k])if(&other!=&v&&other.valid&&!other.crosses_paired_event&&
                    other.components.at("scene_conflict")==0.)
                    rival=std::max(rival.value_or(0.),other.local_score());
                if(rival&&local_score>*rival+near_behavior_margin)weak_ordinal=false;
            }
            const bool eligible=!weak_ordinal&&!v.components.count("ordinal_reference")&&!v.components.count("weak_position_reference")&&
                !v.components.count("event_type_residual_us")&&
                !episode_reference&&!svd_reference&&!competition_reference&&!trajectory_reference&&
                !located_ambiguity&&!truthy(get(a[i].frame,"_reference_only_population"))&&
                v.components.at("scene_conflict")==0.&&!anchor_ambiguous&&
                (local_score>0.||key_event_priority(a[i].frame,b[j].frame)==3);
            bool confirmed=eligible&&selected_calibrated;
            std::string drawing_reason;
            const auto phase=int_at(a[i].frame,"_drawing_landmark");
            if(eligible&&!selected_calibrated&&phase&&phase==int_at(b[j].frame,"_drawing_landmark")&&
                v.window_phase_supported&&!v.crosses_paired_event&&local_score>=strong_frame_similarity) {
                const auto left_transition=int_at(a[i].frame,"_drawing_transition_us");
                const auto right_transition=int_at(b[j].frame,"_drawing_transition_us");
                const bool transition=left_transition&&right_transition;
                const auto delta=transition?double(std::abs(*left_transition-*right_transition)):
                    std::abs(value(a[i].frame,"_drawing_elapsed_us")-value(b[j].frame,"_drawing_elapsed_us"));
                const auto x=drawing_neighborhood(a,i),y=drawing_neighborhood(b,j);
                double error=0.;
                for(std::size_t n=0;n<x.size();++n)error+=std::abs(x[n]-y[n]);
                error/=x.size();
                // Require a common change around the selected frame. One
                // isolated gap before it cannot establish an event by itself.
                const auto change=[](const auto& bins) {
                    const double outer=(bins[0]+bins[1]+bins[2]+bins[5]+bins[6]+bins[7])/6.;
                    const double before=bins[3]-outer,after=bins[4]-outer;
                    if(before*after<=0.||std::min(std::abs(before),std::abs(after))<.15)return 0.;
                    return (before+after)*.5;
                };
                const auto dx=change(x),dy=change(y);
                double rival=0.;
                for(std::size_t c=0;c<b.size();++c) {
                    const auto& other=facts[k][c];
                    if(c==j||!other.valid||!other.window_phase_supported||other.components.at("scene_conflict")!=0.)continue;
                    rival=std::max(rival,other.components.at("identity_score"));
                }
                // One stage bin of drift; independent evidence must win
                // over other same-scene choices, regardless of jank priority.
                const std::string location=transition?"距绘制负荷转折点的时间相差 ":"阶段内位置相差 ";
                if(delta>500000)drawing_reason=location+fixed(delta/1000.,0)+" ms，超过 500 ms";
                else if(error>.18)drawing_reason="选帧前后绘制节奏差异 "+fixed(error*100,1)+"%，超过 18%";
                else if(dx*dy<=0||std::min(std::abs(dx),std::abs(dy))<.25)
                    drawing_reason="选帧前后没有共同的持续绘制节奏变化";
                else if(v.components.at("identity_score")-rival<.05)drawing_reason="与同窗口其他候选的行为分数差距不足";
                else confirmed=true;
                match["selection_evidence"]["drawing_neighborhood"]=O{{"stage",*phase},{"stage_delta_us",delta},
                    {"shape_error",error},{"target_change",dx},{"baseline_change",dy},{"alternative_identity",rival},
                    {"position_basis",transition?"load_transition":"stage_progress"},{"confirmed",confirmed}};
                if(confirmed) {
                    match["reason_summary"]="同一绘制阶段，"+location+fixed(delta/1000.,0)+
                        " ms，窗口行为一致，选帧前后绘制节奏差异 "+fixed(error*100,1)+"%";
                    match["selection_tier"]="drawing_neighborhood";
                }
            }
            if(confirmed&&v.event_adjacent()) {
                const bool before=v.components.count("same_ordinal_before")&&v.components.at("same_ordinal_before")==1.;
                const auto distance=before?"remaining_us":"elapsed_us";
                match["reason_summary"]=std::string(before?"同一对齐事件前的最后一帧":"同一对齐事件后的第一帧")+
                    "，目标距事件 "+fixed(value(*get(a[i].frame,"_operation_event_position"),distance)/1000.,1)+
                    " ms，基线 "+fixed(value(*get(b[j].frame,"_operation_event_position"),distance)/1000.,1)+" ms";
            }
            if(confirmed&&v.behavior_rank>0.&&!v.event_adjacent()&&selected_calibrated)
                match["reason_summary"]="同一事件区间内，优先选择绘制行为高度相似的帧";
            else if(confirmed&&v.early_ordinal_match&&!v.event_adjacent())
                match["reason_summary"]="靠近同一对齐事件，按事件前后的绘制帧序号对应";
            else if(confirmed&&selected_calibrated&&!v.event_adjacent()&&!v.behavior_rank)
                match["reason_summary"]="按对齐事件的相对时间或区间进度选择";
            if(confirmed&&!reused&&(!unified||priorities[j]!=BaselinePriority::jank)&&
               str(match,"selection_tier")!="longest_fallback")available.insert(j);
            if(!confirmed) {
                match["quality"]="low";
                if(v.components.count("reference_location_only"))match["match_basis"]="same_operation_position";
                match["reason_summary"]=v.components.count("event_type_residual_us")?"事件标识不同，按同类事件的相对时间和操作进度选取参考帧":
                    v.components.count("ordinal_reference")?"紧邻同一对齐事件，但两侧丢帧窗口无共同点位":
                    located_ambiguity?"多个候选的行为接近，按时间或进度选择基线帧":
                    trajectory_reference?"同位置附近的连续点位变化更相似":
                    competition_reference?"相对于同一操作的其他目标帧更接近":
                    svd_reference?"帧前点位和跨帧变化的低维行为模式更接近":
                    episode_reference?"帧前后共同行为组的相对时序更接近":
                    v.components.count("input_sequence_gap")?"输入事件不齐，同一区间仍有实测帧":
                    anchor_ambiguous?"相邻事件存在多种对齐":
                    v.event_adjacent()?"紧邻同一对齐事件，帧行为证据不足":
                    v.components.count("reference_location_only")?"同操作位置接近，行为证据不足":
                    "按同一操作内的候选得分选择";
                if(eligible&&!selected_calibrated) {
                    if(drawing_reason.empty()) {
                        if(!phase||phase!=int_at(b[j].frame,"_drawing_landmark"))
                            drawing_reason="没有对应的绘制阶段或选帧前后不足 1 秒";
                        else if(!v.window_phase_supported||v.crosses_paired_event)
                            drawing_reason="缺少同一窗口行为或跨越了配对事件";
                        else drawing_reason="帧内行为相似度不足";
                    }
                    match["reason_summary"]=drawing_reason;
                }
                if(located_ambiguity) {
                    const bool by_event=v.components.at("reference_location_uses_event")>0.;
                    O location{{"basis",by_event?"paired_event_time_or_progress":"trusted_operation_progress"},
                        {"residual_us",v.components.at("reference_location_residual_us")},
                        {"near_behavior_candidates",v.components.at("reference_near_behavior_candidates")}};
                    if(by_event) {
                        const auto position=event_position_cost(a[i].frame,b[j].frame,sigma,tau,true);
                        if(position->progress)location["progress_difference"]=*position->progress;
                        location["event_time_weight"]=position->time_weight;
                    } else {
                        for(const auto& item:{std::make_pair("target_progress",&a[i].frame),
                                              std::make_pair("baseline_progress",&b[j].frame)})
                            location[item.first]=value(*item.second,"_operation_offset_us")/
                                value(*item.second,"_matching_operation_duration_us");
                    }
                    std::vector<std::pair<double,std::size_t>> located_alternatives;
                    for(std::size_t c=0;c<b.size();++c)if(c!=j) {
                        const auto& candidate=facts[k][c];
                        const auto residual=candidate.components.find("reference_candidate_residual_us");
                        if(residual!=candidate.components.end())located_alternatives.emplace_back(residual->second,c);
                    }
                    const auto limit=std::min<std::size_t>(5,located_alternatives.size());
                    std::partial_sort(located_alternatives.begin(),located_alternatives.begin()+limit,located_alternatives.end());
                    A alternatives;
                    for(std::size_t p=0;p<limit;++p) {
                        const auto [residual,c]=located_alternatives[p];
                        const auto frame_key=key(b[c].frame);
                        auto cost=audit_object_cost({"baseline_frame_key","behavior_score","residual_us"});
                        cost.add(audit_string_cost(frame_key));
                        if(audit_budget.admit(cost,4))alternatives.emplace_back(O{{"baseline_frame_key",frame_key},
                            {"behavior_score",facts[k][c].score},{"residual_us",residual}});
                    }
                    location["alternatives"]=std::move(alternatives);
                    match["selection_evidence"]["position_reference"]=std::move(location);
                }
            }
        }
        match["baseline_priority"]=priority_name(priorities[j]);
        if(v.crosses_paired_event)match["selection_evidence"]["crosses_paired_event"]=true;
        std::get<A>(match["reasons"].data).emplace_back(
            priorities[j]==BaselinePriority::jank?"基线丢帧":
            priorities[j]==BaselinePriority::radar_normal?"基线有雷达点位且未达到丢帧条件":
            priorities[j]==BaselinePriority::long_ordinary?
                "基线较长普通帧，相邻帧结束间隔 "+fixed(value(b[j].frame,"_long_end_interval_ns")/1e6,3)+" ms":
            "基线普通帧");
        auto event_cost=audit_object_cost({"segment_basis","sequence_coverage","target","baseline"});
        event_cost.add(audit_object_cost({"coverage","truncated","prior_frame_count","event_token_count"}));
        event_cost.add(audit_object_cost({"coverage","truncated","prior_frame_count","event_token_count"}));
        if(partition.target[i]){const auto& boundary=partition.boundaries[partition.target[i]-1];
            event_cost.add(audit_object_cost({"name","basis","kind","target_offset_us","baseline_offset_us","semantic","cross_capture_physical_link"}));
            event_cost.add(audit_string_cost(boundary.name));event_cost.add(audit_string_cost(boundary.basis));event_cost.add(audit_string_cost(boundary.kind));}
        if(audit_budget.admit(event_cost,4)){match["segment_basis"]=audit_boundary(partition,partition.target[i]);
            match["sequence_coverage"]=O{{"target",audit_sequence(a[i])},{"baseline",audit_sequence(b[j])}};}
        if(reused) {
            match["quality"]="low";
            match["route_reason"]="confirmed_baseline_reused";
            match["selection_tier"]="reuse_reference";
            match["reason_summary"]=v.early_ordinal_match?
                "同一对齐事件附近绘制帧序号一致，基线帧同时匹配其他目标帧":
                "帧行为高度相似，基线帧同时匹配其他目标帧";
        }
        if(align_operations)match["_sequence_score"]=v.score;
        match["correspondence_use"]="matched";
        {auto context=normalized_trace_context(aligned_trace_context(a[i].frame,&b[j].frame),true);if(!context.null())match["codrax_context"]=std::move(context);}
        matches.push_back(std::move(match));
    };
    for(const auto& [k,j]:ordered)emit_match(k,j,false);

    // Only strong one-to-one anchors can lend a baseline once. This affects selection only.
    if(aligned_operation&&event_priority&&!ordered.empty()&&ordered.size()<selected_indices.size()) {
        std::map<std::size_t,std::size_t> sequence(ordered.begin(),ordered.end());
        std::vector<std::size_t> requests;
        for(std::size_t k=0;k<selected_indices.size();++k) {
            const auto i=selected_indices[k],j=first_candidate[k];
            if(used.count(i)||!available.count(j))continue;
            const auto& v=facts[k][j];
            if(!v.valid||(!v.early_ordinal_match&&!v.behavior_rank)||v.crosses_paired_event||
               v.components.at("scene_conflict")!=0.||v.components.count("input_sequence_gap")||
               v.components.count("ordinal_reference"))continue;
            // Repeated work alone cannot extend the baseline beyond its
            // first or last observed callback, even for identical redraws.
            if(!v.early_ordinal_match&&((j==0&&k<ordered.front().first)||
               (j+1==b.size()&&k>ordered.back().first)))continue;
            const auto& x=a[i].frame;
            const auto& y=b[j].frame;
            if(truthy(get(x,"_reference_only_population"))||ambiguous_anchor(x)||ambiguous_anchor(y))continue;
            requests.push_back(k);
        }
        // Competing requests are decided by evidence, not iteration order.
        const auto rank=[&](std::size_t k) {
            const auto& v=facts[k][first_candidate[k]];
            return std::make_tuple(v.early_ordinal_match,v.score,candidate_ranking_score(v,true));
        };
        std::stable_sort(requests.begin(),requests.end(),[&](auto x,auto y){return rank(x)>rank(y);});
        for(const auto k:requests) {
            const auto j=first_candidate[k];
            const auto next=sequence.lower_bound(k);
            if((next!=sequence.end()&&next->second<j)||
               (next!=sequence.begin()&&std::prev(next)->second>j)||!available.erase(j))continue;
            sequence.emplace_hint(next,k,j);
            emit_match(k,j,true);
        }
    }
    for(std::size_t k=0;k<selected_indices.size();++k){const auto i=selected_indices[k];if(used.count(i))continue;const auto* ranked=array(get(candidates[k],"candidates"));bool admitted=false;for(std::size_t j=0;j<b.size();++j)if(facts[k][j].valid)admitted=true;unmatched.emplace_back(O{{"target_frame_key",key(a[i].frame)},{"reason",b.empty()?"baseline_population_empty":!ranked||ranked->empty()?exclusions[k]:admitted?"order_or_candidate_ambiguity":"insufficient_identity_or_position_evidence"},{"candidates",ranked?V(*ranked):V::array()}});
        if(const auto* conflict=get(a[i].frame,"_drawing_conflict")) {
            unmatched.back()["reason"]="operation_behavior_mismatch";
            unmatched.back()["operation_behavior"]=*conflict;
            candidates[k]["matching_route"]="blocked";
            candidates[k]["route_reason"]="operation_behavior_mismatch";
        } else if(align_operations) {
            const V* material=nullptr;double best=std::numeric_limits<double>::infinity();
            for(const auto& baseline:b) {
                if(get(baseline.frame,"_drawing_conflict"))continue;
                if(int_at(a[i].frame,"_drawing_region")!=int_at(baseline.frame,"_drawing_region"))continue;
                if(int_at(a[i].frame,"_event_segment")!=int_at(baseline.frame,"_event_segment"))continue;
                const auto position=event_position_cost(a[i].frame,baseline.frame,sigma,tau);
                const auto cost=position?position->cost:std::abs(value(a[i].frame,"_operation_offset_us")-value(baseline.frame,"_operation_offset_us"));
                if(cost<best){best=cost;material=&baseline.frame;}
            }
            auto context=normalized_trace_context(aligned_trace_context(a[i].frame,material),false);
            if(!context.null())unmatched.back()["codrax_context"]=std::move(context);
        }
        if(audit_budget.admit(audit_object_cost({"candidate_count","omitted_candidates","truncated","ambiguous"}),4))
            for(const auto* field:{"candidate_count","omitted_candidates","truncated","ambiguous"})unmatched.back()[field]=copy(get(candidates[k],field));}
    V result=O{{"matches",std::move(matches)},{"candidates",std::move(candidates)},{"unmatched_evidence",std::move(unmatched)},{"target_frame_count",std::int64_t(a.size())},{"baseline_frame_count",std::int64_t(b.size())},{"algorithm",O{{"name",prefer_longer?"dual_route_frame_correspondence/5-longer-no-gate":"dual_route_frame_correspondence/5-no-gate"},{"time_sigma_us",sigma},{"time_decay_us",tau},{"minimum_similarity",0.},{"duration_fallback_below",duration_fallback_below},{"assignment_policy",unified?"strong_jank_then_behavior_then_event_position":"compatible_jank_then_radar_normal_then_long_ordinary_then_ordinary_then_evidence"},{"population_model",model.diagnostics}}}};
    if(prefer_longer)result["algorithm"]["baseline_frame_preference"]="longer";
    if(radar_priority)result["algorithm"]["candidate_preference"]="jank_then_radar_normal_then_long_ordinary_then_ordinary_then_event_position_score";
    return result;
}
V match_frame_population(const V& target,const V& baseline,const V& selected,const V& history,const ControlView& control) {
    const auto* a=array(&target);const auto* b=array(&baseline);
    if(!a||!b)throw std::invalid_argument("frame populations must be arrays");
    AuditBudget budget;return match_frame_population_impl(*a,*b,selected,history,control,budget);
}
namespace {
std::string canonical(std::string text) {return frame_marker_template(std::move(text));}

// Keep physical keys and non-overlapping populations for one-to-one scoring.
// The drawing projection can join additional runs after assignment.
using ThreadSequence=std::tuple<I,I,I>;
using ThreadRuns=std::map<ThreadSequence,A>;
auto thread_owner(const V& row,const std::string& app) {
    const bool main=str(row,"thread_role")=="main"&&facts::process_label(app);
    const auto name=[&](const char* field) {
        const auto raw=str(row,field);
        return facts::same_application(raw,app)||(main&&(raw.empty()||raw=="main"))?app:raw;
    };
    return std::make_tuple(app,name("process_name"),name("thread_name"));
}
ThreadRuns logical_threads(A rows) {
    using Identity=std::tuple<I,I,std::string,std::string,std::string,bool,I,std::string>;
    std::map<Identity,std::map<I,A>> captures;
    for(auto& row:rows) {
        const auto source=int_at(row,"_matching_source_index").value_or(-1);
        const auto pid=int_at(row,"process_id").value_or(-1),tid=int_at(row,"thread_id").value_or(-1);
        const bool bound=truthy(get(row,"_matching_operation_time_bound"))&&pid>0;
        // Without a shared operation clock or PID, retain capture isolation.
        // Each occurrence keeps its own event sequence even when names repeat.
        const auto [app,process,thread]=thread_owner(row,matching_application(row));
        captures[{pid,tid,process,thread,app,bound,bound?I(0):source,
            str(row,"_matching_occurrence")}][source].push_back(std::move(row));
    }
    std::map<ThreadSequence,A> result;I lane_id=0;
    for(auto& logical:captures) {
        struct Capture {A rows;double start,end;};std::vector<Capture> ordered;
        for(auto& capture:logical.second) {
            auto& frames=capture.second;
            std::stable_sort(frames.begin(),frames.end(),[](const auto& x,const auto& y){return value(x,"kernel_time")<value(y,"kernel_time");});
            double end=value(frames.back(),"kernel_time");
            if(const auto left=int_at(frames.back(),"_vnext_start_ns"),right=int_at(frames.back(),"_vnext_end_ns");left&&right)
                end+=double(*right-*left)/1000.;
            const auto start=value(frames.front(),"kernel_time");ordered.push_back({std::move(frames),start,end});
        }
        std::stable_sort(ordered.begin(),ordered.end(),[](const auto& x,const auto& y){return x.start<y.start;});
        std::vector<std::pair<double,ThreadSequence>> lanes;
        for(auto& capture:ordered) {
            auto lane=std::find_if(lanes.begin(),lanes.end(),[&](const auto& x){return x.first<=capture.start;});
            if(lane==lanes.end()) {
                lanes.push_back({capture.end,ThreadSequence{lane_id++,std::get<0>(logical.first),std::get<1>(logical.first)}});
                lane=std::prev(lanes.end());
            } else lane->first=capture.end;
            auto& sequence=result[lane->second];
            sequence.insert(sequence.end(),std::make_move_iterator(capture.rows.begin()),std::make_move_iterator(capture.rows.end()));
        }
    }
    return result;
}

// A drawing track is scoped to one side of the current execution, operation
// and platform. Resolve a truncated comm only with a unique full name on the
// same PID/TID and occurrence. Never rewrite the identity of a scored row.
using DrawingRuns=std::vector<const A*>;
DrawingRuns drawing_runs(const A& selected,const ThreadRuns& scored,const ThreadRuns& additional) {
    const auto& head=selected.front();
    const auto pid=int_at(head,"process_id").value_or(-1),tid=int_at(head,"thread_id").value_or(-1);
    if(pid<=0||!truthy(get(head,"_matching_operation_time_bound")))return {&selected};
    const auto occurrence=str(head,"_matching_occurrence");
    facts::PackageIndex names;
    DrawingRuns runs;
    for(const auto* population:{&scored,&additional})for(const auto& [id,rows]:*population) {
        const auto& first=rows.front();
        if(std::get<1>(id)!=pid||std::get<2>(id)!=tid||str(first,"_matching_occurrence")!=occurrence||
           !truthy(get(first,"_matching_operation_time_bound")))continue;
        runs.push_back(&rows);
        const auto app=matching_application(first);
        if(app.size()>facts::package_comm_length)names.add(app);
    }
    if(runs.size()==1)return runs;
    const auto owner=[&](const V& row) {
        return thread_owner(row,names.resolve(matching_application(row)));
    };
    const auto expected=owner(head);
    // A known suffix collision cannot identify a producer. Threads without
    // an application label can still match by their exact raw identities.
    if(std::get<0>(expected).empty()&&(!str(head,"_frame_application").empty()||!matching_application(head).empty()))
        return {&selected};
    runs.erase(std::remove_if(runs.begin(),runs.end(),[&](const A* rows){
        const auto& row=rows->front();
        return owner(row)!=expected||(std::get<0>(expected).empty()&&!str(row,"_frame_application").empty());
    }),runs.end());
    return runs;
}

template<class Row> struct DrawingPoint { I at,vsync,source;const Row* row; };
template<class Row,class Rank>
void unique_drawing_points(std::vector<DrawingPoint<Row>>& points,Rank rank) {
    std::stable_sort(points.begin(),points.end(),[](const auto& a,const auto& b){
        return std::tie(a.at,a.vsync)<std::tie(b.at,b.vsync);
    });
    std::size_t count=0;
    for(std::size_t i=0;i<points.size();) {
        const auto& first=points[i++];
        auto chosen=first;
        while(i<points.size()&&points[i].at==first.at&&points[i].vsync==first.vsync&&points[i].source!=first.source) {
            const auto& next=points[i++];
            if(rank(*next.row)>rank(*chosen.row))chosen=next;
        }
        points[count++]=chosen;
    }
    points.resize(count);
}

// Keep every physical origin, even when the entire capture is duplicated.
using DrawingOrigins=std::map<I,const V*>;
A drawing_callbacks(const DrawingRuns& runs,DrawingOrigins& origins) {
    std::vector<DrawingPoint<V>> points;
    for(const auto* rows:runs)for(const auto& row:*rows) {
        const I source=*int_at(row,"_matching_source_index");
        origins.try_emplace(source,&row);
        points.push_back({*int_at(row,"_vnext_start_ns")-*int_at(row,"_matching_operation_start_ns"),
                          *int_at(row,"_vnext_vsync_id"),source,&row});
    }
    unique_drawing_points(points,[](const V& row){
        return std::make_pair(int_at(row,"_detection_state")==1,str(row,"_frame_window_basis")!="unavailable");
    });
    A result;
    result.reserve(points.size());
    for(const auto& point:points)result.push_back(*point.row);
    return result;
}

struct OperationEvent {
    std::string kind,meaning;
    double stamp;
    I pair=0;
    bool ambiguous=false,timing_gap=false,work_aligned=false;
    const V* first_callback=nullptr; // Borrowed only during pair_operation_events.
    const V* callback=nullptr; // Source of the event on the operation clock.
    std::string touch_label{}; // Report evidence only, never an event identity.
};
std::string event_kind(std::string kind) {return kind=="swipe"?"gesture":kind;}
using EventKey=std::pair<std::string,I>;
std::vector<OperationEvent> light_events(const A& rows) {
    std::map<EventKey,OperationEvent> events;
    const V* callback=nullptr;
    const auto add=[&](std::string kind,double stamp,const std::string& meaning)->OperationEvent& {
        kind=event_kind(std::move(kind));const EventKey key{kind,I(std::llround(stamp))};
        auto& event=events[key];event.callback=callback;event.kind=kind;event.stamp=stamp;if(!meaning.empty())event.meaning=meaning;
        return event;
    };
    for(const auto& row:rows) {
        callback=&row;
        const auto stamp=value(row,"_operation_offset_us");
        if(const auto* input=get(row,"_interaction_v2"))if(const auto* anchor=array(get(*input,"anchor"));anchor&&anchor->size()>=2) {
            auto& event=add(string(&anchor->front()),stamp-value(*input,"offset_us"),{});
            event.touch_label=str(*input,"touch_label");
            if(int_at(*input,"frame_gap")==0)event.first_callback=&row;
        }
        if(const auto* anchor=array(get(row,"_lifecycle_anchor"));anchor&&!anchor->empty())
            add(string(&anchor->front()),stamp-value(row,"_lifecycle_offset_us"),str(row,"_lifecycle_semantic_identity"));
        if(const auto* positions=array(get(row,"_key_event_positions")))for(const auto& position:*positions) {
            const auto identity=parse_json(str(position,"identity"));const auto* anchor=array(&identity);
            if(anchor&&anchor->size()>=3)add(string(&(*anchor)[0]),stamp-value(position,"offset_us"),string(&(*anchor)[2]));
        }
        if(const auto* semantic=array(get(row,"_semantic_events")))for(const auto& event:*semantic) {
            const auto* anchor=array(get(event,"identity"));
            if(anchor&&anchor->size()>=2)add(string(&(*anchor)[0]),value(event,"offset_us"),string(&(*anchor)[1]));
        }
    }
    std::vector<OperationEvent> result;for(auto& event:events)result.push_back(std::move(event.second));
    std::stable_sort(result.begin(),result.end(),[](const auto& x,const auto& y){return std::tie(x.stamp,x.kind)<std::tie(y.stamp,y.kind);});return result;
}
void apply_operation_events(A& rows,const std::vector<OperationEvent>& events) {
    std::map<EventKey,const OperationEvent*> index;
    std::vector<const OperationEvent*> paired;
    for(const auto& event:events)index[{event.kind,I(std::llround(event.stamp))}]=&event;
    for(const auto& event:events)if(event.pair>0)paired.push_back(&event);
    const auto find=[&](const std::string& kind,double stamp)->const OperationEvent* {
        const auto found=index.find({event_kind(kind),I(std::llround(stamp))});return found==index.end()?nullptr:found->second;
    };
    // Logical thread rows are chronological and include non-jank callbacks.
    // A new, even unpaired, event ends the previous counting interval.
    auto upcoming=events.begin();
    int ordinal=0;
    I segment=0;
    auto after_callback=rows.begin();
    for(auto current=rows.begin();current!=rows.end();++current) {
        auto& row=*current;
        const auto stamp=value(row,"_operation_offset_us");
        while(upcoming!=events.end()&&upcoming->stamp<=stamp) {
            if(upcoming->pair>0&&!upcoming->ambiguous)++segment;
            ++upcoming;
            ordinal=0;
        }
        // Count every trusted pair, including events outside either callback
        // extent. Drawing cuts below deliberately use a narrower set.
        row["_event_segment"]=segment;
        const OperationEvent* nearest=upcoming==events.end()?nullptr:&*upcoming;
        if(upcoming!=events.begin()&&(!nearest||stamp-std::prev(upcoming)->stamp<=nearest->stamp-stamp))
            nearest=&*std::prev(upcoming);
        if(nearest&&nearest->pair<0&&!nearest->timing_gap&&std::abs(stamp-nearest->stamp)<=key_event_window_us)
            row["_unpaired_event"]=O{{"kind",nearest->kind},{"offset_us",stamp-nearest->stamp}};
        const bool trusted_bounds=!get(row,"_matching_operation_bounds_trusted")||truthy(get(row,"_matching_operation_bounds_trusted"));
        O position;
        const auto next=std::upper_bound(paired.begin(),paired.end(),stamp,[](double t,const auto* event){return t<event->stamp;});
        if(next!=paired.begin()) {
            const auto* event=*std::prev(next);position["before_id"]=event->pair;position["elapsed_us"]=stamp-event->stamp;
            position["before_meaning"]=event->meaning;
            if(event->work_aligned)position["before_work_aligned"]=true;
            if(event->ambiguous)position["before_ambiguous"]=true;
            if(!event->ambiguous&&event==&*std::prev(upcoming)&&stamp>event->stamp&&
               stamp-event->stamp<=300000.&&ordinal<12)
                position["frame_ordinal"]=++ordinal;
        } else if(truthy(get(row,"_matching_operation_time_bound"))&&trusted_bounds&&stamp>=0) {
            position["before_id"]=0;position["elapsed_us"]=stamp;
        }
        if(next!=paired.end()) {
            const auto* event=*next;position["after_id"]=event->pair;position["remaining_us"]=event->stamp-stamp;
            position["after_meaning"]=event->meaning;
            if(event->ambiguous)position["after_ambiguous"]=true;
            // The callback at the event belongs to its right side. Count
            // all observed callbacks, including those without a jank marker.
            if(!event->ambiguous&&event==&*upcoming&&event->stamp-stamp<=300000.) {
                while(after_callback!=rows.end()&&value(*after_callback,"_operation_offset_us")<event->stamp)
                    ++after_callback;
                const auto reverse=after_callback-current;
                if(reverse<=12)position["reverse_frame_ordinal"]=I(reverse);
            }
        } else if(const auto span=num_at(row,"_matching_operation_duration_us");truthy(get(row,"_matching_operation_time_bound"))&&trusted_bounds&&span&&*span>=stamp) {
            position["after_id"]=0;position["remaining_us"]=*span-stamp;
        }
        if(!position.empty())row["_operation_event_position"]=std::move(position);
        else std::get<O>(row.data).erase("_operation_event_position");
        if(auto* input=get(row,"_interaction_v2"))if(const auto* anchor=array(get(*input,"anchor"));anchor&&!anchor->empty())
            if(const auto* event=find(string(&anchor->front()),stamp-value(*input,"offset_us"))) {
                (*input)["anchor"]=A{event->kind,event->pair};(*input)["operation_event_paired"]=event->pair>0;
                if(event->timing_gap&&int_at(*input,"frame_gap")==0&&
                   (next==paired.begin()||(*(next-1))->stamp<event->stamp))
                    row["_input_sequence_gap"]=true;
            }
        if(const auto* anchor=array(get(row,"_lifecycle_anchor"));anchor&&!anchor->empty())
            if(const auto* event=find(string(&anchor->front()),stamp-value(row,"_lifecycle_offset_us")))row["_lifecycle_anchor"]=A{event->kind,event->pair};
        if(auto* field=get(row,"_key_event_positions"))if(auto* positions=std::get_if<A>(&field->data))for(auto& position:*positions) {
            const auto identity=parse_json(str(position,"identity"));const auto* anchor=array(&identity);
            if(anchor&&!anchor->empty())if(const auto* event=find(string(&anchor->front()),stamp-value(position,"offset_us")))
                position["identity"]=V(A{event->kind,event->pair,event->meaning}).json();
        }
        if(auto* field=get(row,"_semantic_events"))if(auto* semantic=std::get_if<A>(&field->data))for(auto& item:*semantic) {
            const auto* anchor=array(get(item,"identity"));
            if(anchor&&!anchor->empty())if(const auto* event=find(string(&anchor->front()),value(item,"offset_us")))
                item["identity"]=A{event->kind,event->meaning,event->pair};
        }
    }
}
// Support an edge trim only when distinct first callbacks agree.
// A stack of nested calls on one input supplies just one observation.
std::optional<std::size_t> callback_work_shift(const OperationEvent* longer,std::size_t size,
                                               const OperationEvent* shorter,std::size_t count) {
    const auto occurrences=[](const OperationEvent* events,std::size_t n) {
        std::map<std::string,std::pair<std::size_t,std::string>> positions;
        for(std::size_t i=0;i<n;++i) {
            const auto* frame=events[i].first_callback;
            if(!frame)continue;
            const auto* rows=array(get(*frame,"_behavior_anchor_rows"));
            if(!rows)continue;
            const double elapsed=value(*frame,"_operation_offset_us")-events[i].stamp;
            for(const auto& row:*rows) {
                const auto& fields=row.items();
                if(*number(&fields[AnchorDistance])>=elapsed)continue;
                const auto [it,inserted]=positions.try_emplace(fields[AnchorName].text(),i,fields[AnchorRelation].text());
                if(!inserted)it->second.first=n;
            }
        }
        return positions;
    };
    const auto a=occurrences(longer,size),b=occurrences(shorter,count);
    std::optional<std::size_t> shift,first;
    bool distinct=false;
    for(const auto& [name,at]:a) {
        const auto it=b.find(name);
        if(at.first==size||it==b.end()||it->second.first==count)continue;
        const auto& [j,relation]=it->second;
        if(at.second!=relation||at.first<j||at.first-j>size-count)return {};
        if(shift&&*shift!=at.first-j)return {};
        shift=at.first-j;
        if(!first)first=j;
        else if(*first!=j)distinct=true;
    }
    return distinct?shift:std::nullopt;
}
// A missing input may be at either edge or in the middle. Match successive
// intervals, so a capture offset or gradual clock drift does not shift the run.
std::vector<std::size_t> unique_input_timing(const OperationEvent* longer,std::size_t size,
        const OperationEvent* shorter,std::size_t count,double tolerance,
        const std::optional<std::pair<double,double>>& boundary_offsets,
        std::optional<std::size_t>& work_start) {
    std::vector<std::size_t> path,unique;
    std::optional<std::size_t> proposed;
    for(std::size_t start=0;start<=size-count;++start) {
        path.clear();path.push_back(start);
        for(std::size_t j=1;j<count;++j) {
            const auto previous=path.back();
            const auto expected=longer[previous].stamp+(shorter[j].stamp-shorter[j-1].stamp);
            const auto end=longer+size-(count-j-1);
            const auto next=std::lower_bound(longer+previous+1,end,expected-tolerance,
                [](const OperationEvent& e,double stamp){return e.stamp<stamp;});
            if(next==end||next->stamp>expected+tolerance)break;
            if(next+1!=end&&(next+1)->stamp<=expected+tolerance)return {};
            path.push_back(std::size_t(next-longer));
        }
        if(path.size()!=count)continue;
        if(unique.empty()){unique=path;continue;}
        if(!proposed) {
            if(!boundary_offsets||count<4)return {};
            proposed=callback_work_shift(longer,size,shorter,count);
            if(!proposed)return {};
        }
        if(unique.front()==*proposed)break;
        if(start==*proposed){unique=path;break;}
        if(start>*proposed)return {};
    }
    if(unique.empty())return {};
    if(proposed) {
        if(unique.front()!=*proposed||unique.back()-unique.front()+1!=count)return {};
        work_start=proposed;
    }
    // A gap alone cannot identify periodic repetitions. Require two intact
    // intervals whose timing bands do not overlap on either side.
    double low=std::numeric_limits<double>::max(),high=0.;
    for(std::size_t j=1;j<count;++j)if(unique[j]==unique[j-1]+1) {
        const double x=longer[unique[j]].stamp-longer[unique[j-1]].stamp;
        const double y=shorter[j].stamp-shorter[j-1].stamp;
        low=std::min(low,std::max(x,y));high=std::max(high,std::min(x,y));
    }
    if(!work_start&&high-low>2*tolerance)return unique;
    // Several small interval changes can add up to a distinctive rhythm.
    // The two endpoints set the clock scale; the interior inputs must verify it.
    if(!boundary_offsets||count<4)return {};
    // An edge trim needs an independent position check even for a single
    // weak path. Prefer both stage offsets, otherwise require callback work.
    if(!work_start&&unique.back()-unique.front()+1==count&&
       (std::abs(longer[unique.front()].stamp-shorter[0].stamp-boundary_offsets->first)>tolerance||
        std::abs(longer[unique.back()].stamp-shorter[count-1].stamp-boundary_offsets->second)>tolerance)) {
        if(callback_work_shift(longer,size,shorter,count)!=unique.front())return {};
        work_start=unique.front();
    }
    const double start=longer[unique.front()].stamp;
    const double span=longer[unique.back()].stamp-start;
    const double other_span=shorter[count-1].stamp-shorter[0].stamp;
    if(span<=0.||other_span<=0.)return {};
    double early=0.,late=0.,variation_x=0.,variation_y=0.,error=0.;
    double previous_x=0.,previous_y=0.;
    for(std::size_t j=1;j<count;++j) {
        const double x=longer[unique[j]].stamp-start,y=shorter[j].stamp-shorter[0].stamp;
        if(std::abs(x/span-y/other_span)*std::max(span,other_span)>tolerance)return {};
        // Compare against uniform spacing using only the observed longer
        // sequence, including the positions skipped by this path.
        const double fraction=double(unique[j]-unique.front())/double(unique.back()-unique.front());
        const double dx=x-fraction*span,dy=y-fraction*other_span;
        early=std::min(early,std::max(dx,dy));
        late=std::max(late,std::min(dx,dy));
        // Check individual intervals too. Unrelated rhythms can accumulate
        // similar offsets even when the local changes disagree.
        const double u=(dx-previous_x)/span,v=(dy-previous_y)/other_span;
        variation_x+=u*u;variation_y+=v*v;error+=(u-v)*(u-v);
        previous_x=dx;previous_y=dy;
    }
    // On each side the variation explained by the other capture must exceed
    // the unexplained part, relative to the uniform-interval prediction.
    if(late-early<=tolerance||2*error>=std::min(variation_x,variation_y))return {};
    return unique;
}
// A full subsequence cannot represent losses on both sides. Within a bounded
// run, intersect the observed input times relative to BOTH ends. A displaced
// observation that is too close to be a distinct input invalidates the fit.
using InputPair=std::pair<std::size_t,std::size_t>;
std::vector<InputPair> shared_input_timing(const OperationEvent* a,std::size_t n,
        const OperationEvent* b,std::size_t m,double tolerance) {
    const double start=a[0].stamp-b[0].stamp,finish=a[n-1].stamp-b[m-1].stamp;
    if(std::abs(start-finish)>tolerance)return {};
    double spacing=std::numeric_limits<double>::max();
    for(std::size_t i=1;i<n;++i)spacing=std::min(spacing,a[i].stamp-a[i-1].stamp);
    for(std::size_t j=1;j<m;++j)spacing=std::min(spacing,b[j].stamp-b[j-1].stamp);
    if(spacing<=2*tolerance)return {};
    std::vector<InputPair> path;
    bool split=false;
    std::size_t i=0,j=0;
    while(i<n&&j<m) {
        const double offset=a[i].stamp-b[j].stamp;
        const auto left=std::abs(offset-start),right=std::abs(offset-finish);
        if(std::max(left,right)<=tolerance) {
            if(!path.empty()) {
                const auto [x,y]=path.back();
                if(std::abs(offset-(a[x].stamp-b[y].stamp))>tolerance)return {};
                // At least one shared interval must be split by extra observed
                // input on just one side. Two different pauses do not suffice.
                if((i==x+1)!=(j==y+1))split=true;
            }
            path.emplace_back(i++,j++);
        } else {
            if(std::min(left,right)<spacing-tolerance)return {};
            if(offset<start)++i;else ++j;
        }
    }
    if(!split||path.size()<4||path.size()==std::min(n,m)||
       path[1]!=InputPair{1,1}||path[path.size()-2]!=InputPair{n-2,m-2})return {};
    return path;
}
void pair_operation_events(std::vector<OperationEvent>& a,std::vector<OperationEvent>& b,const ControlView& control) {
    I pair=0;
    const auto compatible=[](const auto& x,const auto& y){return x.kind==y.kind&&(x.meaning.empty()||y.meaning.empty()||x.meaning==y.meaning);};
    // Small event lists use the existing ordered-pair kernel: maximum count,
    // then minimum operation-relative time error. No per-frame fact queries.
    const bool compact=!a.empty()&&!b.empty()&&a.size()<=16384/b.size();
    if(compact) {
        std::vector<double> scores(a.size()*b.size()),distance(scores.size());
        for(std::size_t i=0;i<a.size();++i){check_cancelled(control);for(std::size_t j=0;j<b.size();++j) {
            scores[i*b.size()+j]=compatible(a[i],b[j])?1.:-1.;distance[i*b.size()+j]=-std::abs(a[i].stamp-b[j].stamp);
        }}
        std::vector<I> pairs(2*std::min(a.size(),b.size()));std::size_t count=0;
        if(perfsage_ordered_pairs(scores.data(),distance.data(),a.size(),b.size(),0.,pairs.data(),&count))
            throw std::runtime_error("operation event alignment rejected compact sequence");
        for(std::size_t k=0;k<count;++k){a[std::size_t(pairs[2*k])].pair=b[std::size_t(pairs[2*k+1])].pair=++pair;}
    } else {
        // Bound exceptional event populations; retain gaps instead of a large
        // dense matrix. Lookahead affects event evidence, not frame admission.
        std::size_t next=0;for(auto& event:a) {
            check_cancelled(control);std::optional<std::size_t> best;
            for(auto j=next;j<b.size()&&j-next<32;++j)if(compatible(event,b[j])&&
                (!best||std::abs(event.stamp-b[j].stamp)<std::abs(event.stamp-b[*best].stamp)))best=j;
            if(best){event.pair=b[*best].pair=++pair;next=*best+1;}
        }
    }
    // Record locally interchangeable repeats without propagating ambiguity to
    // the next independently aligned event.
    const auto paired_indices=[](const auto& events) {
        std::vector<std::size_t> result;
        for(std::size_t i=0;i<events.size();++i)if(events[i].pair>0)result.push_back(i);
        return result;
    };
    auto ap=paired_indices(a),bp=paired_indices(b);
    constexpr double ambiguity_us=input_ambiguity_us;
    const auto has_alternative=[&](const auto& events,const auto& indices,std::size_t k,const auto& other) {
        const auto begin=k?indices[k-1]+1:0;
        const auto end=k+1<indices.size()?indices[k+1]:events.size();
        const auto selected_error=std::abs(events[indices[k]].stamp-other.stamp);
        // A gap identified by the sequence cannot also compete by raw time proximity.
        for(auto j=begin;j<end;++j)if(!events[j].pair&&!events[j].timing_gap&&compatible(events[j],other)&&
            std::abs(events[j].stamp-other.stamp)<=selected_error+ambiguity_us)return true;
        return false;
    };
    // Only consider complete, isolated runs within the existing assignment.
    const auto repeated_range=[](const auto& events,std::size_t i) {
        const auto same=[&](const auto& e){return e.kind==events[i].kind&&e.meaning==events[i].meaning;};
        auto first=i,last=i+1;
        while(first&&same(events[first-1]))--first;
        while(last<events.size()&&same(events[last]))++last;
        return std::pair{first,last};
    };
    bool bilateral_gaps=false;
    for(std::size_t k=0;k<ap.size();) {
        const auto& event=a[ap[k]];
        if(event.kind!="gesture"&&event.kind!="click"&&event.kind!="swipe"){++k;continue;}
        const auto [al,ar]=repeated_range(a,ap[k]);
        const auto [bl,br]=repeated_range(b,bp[k]);
        const auto first=k;
        while(k<ap.size()&&ap[k]<ar&&bp[k]<br)++k;
        if(k<ap.size()&&(ap[k]<ar||bp[k]<br)) {
            while(k<ap.size()&&(ap[k]<ar||bp[k]<br))++k;
            continue;
        }
        if(first&&(ap[first-1]>=al||bp[first-1]>=bl))continue;
        const auto count=k-first;
        if(count<2||std::min(ar-al,br-bl)!=count)continue;
        const bool extra_target=ar-al>br-bl;
        auto* longer=(extra_target?a.data()+al:b.data()+bl);
        auto* shorter=(extra_target?b.data()+bl:a.data()+al);
        const auto size=std::max(ar-al,br-bl);
        const auto paired_boundary=[](const OperationEvent& x,const OperationEvent& y) {
            return x.pair>0&&x.pair==y.pair&&x.meaning==y.meaning;
        };
        const bool bounded=al&&bl&&ar<a.size()&&br<b.size()&&a[al].meaning==b[bl].meaning&&
            paired_boundary(a[al-1],b[bl-1])&&paired_boundary(a[ar],b[br]);
        if(compact&&size!=count) {
            std::optional<std::pair<double,double>> offsets;
            if(bounded) {
                const double sign=extra_target?1.:-1.;
                offsets.emplace(sign*(a[al-1].stamp-b[bl-1].stamp),sign*(a[ar].stamp-b[br].stamp));
            }
            std::optional<std::size_t> work_start;
            const auto timing=unique_input_timing(longer,size,shorter,count,ambiguity_us,offsets,work_start);
            if(!timing.empty()) {
                auto& indices=extra_target?ap:bp;
                for(std::size_t i=0;i<size;++i)longer[i].pair=0;
                for(std::size_t j=0;j<count;++j) {
                    longer[timing[j]].pair=shorter[j].pair;
                    if(work_start)longer[timing[j]].work_aligned=shorter[j].work_aligned=true;
                    indices[first+j]=(extra_target?al:bl)+timing[j];
                }
                for(std::size_t i=0;i<size;++i)longer[i].timing_gap=!longer[i].pair;
                continue;
            }
            // Work alone cannot confirm an alignment on a periodic sequence.
            // Downgrade only the pairs disputed by a feasible alternative.
            if(work_start)for(std::size_t j=0;j<count;++j)
                if(longer[*work_start+j].pair!=shorter[j].pair)
                    a[ap[first+j]].ambiguous=b[bp[first+j]].ambiguous=true;
        }
        if(compact&&count>=5&&bounded) {
            const auto shared=shared_input_timing(a.data()+al,ar-al,b.data()+bl,br-bl,ambiguity_us);
            if(!shared.empty()) {
                for(auto i=al;i<ar;++i)a[i].pair=0;
                for(auto j=bl;j<br;++j)b[j].pair=0;
                I id=I(first);
                for(const auto& [i,j]:shared)a[al+i].pair=b[bl+j].pair=++id;
                for(auto i=al;i<ar;++i)a[i].timing_gap=!a[i].pair;
                for(auto j=bl;j<br;++j)b[j].timing_gap=!b[j].pair;
                bilateral_gaps=true;
                continue;
            }
        }
        if(size==count)continue;
        // Without an independently identifiable rhythm, a conflicting gap
        // can only weaken the original assignment.
        const auto offset=longer[0].stamp-shorter[0].stamp;
        if(std::abs(longer[size-1].stamp-shorter[count-1].stamp-offset)>ambiguity_us)continue;
        // Both endpoints must agree and every intermediate event must have
        // exactly one distinct witness. Do not extrapolate through a drift.
        std::vector<std::size_t> conflicts;
        std::size_t i=0,j=0;
        for(;j<count;++j) {
            const auto stamp=shorter[j].stamp+offset;
            while(i<size&&longer[i].stamp<stamp-ambiguity_us)++i;
            if(i==size||longer[i].stamp>stamp+ambiguity_us||
               (i+1<size&&longer[i+1].stamp<=stamp+ambiguity_us)||
               (i&&longer[i-1].stamp>=stamp-ambiguity_us))break;
            if(longer[i].pair!=shorter[j].pair)conflicts.push_back(first+j);
            ++i;
        }
        if(j==count)for(auto index:conflicts)
            a[ap[index]].ambiguous=b[bp[index]].ambiguous=true;
    }
    if(bilateral_gaps){ap=paired_indices(a);bp=paired_indices(b);}
    for(std::size_t k=0;k<ap.size();++k)if(has_alternative(a,ap,k,b[bp[k]])||has_alternative(b,bp,k,a[ap[k]]))
        a[ap[k]].ambiguous=b[bp[k]].ambiguous=true;
    I missing=0;for(auto& event:a)if(!event.pair)event.pair=--missing;
    for(auto& event:b)if(!event.pair)event.pair=--missing;
}
struct DrawingStage {
    I begin,end,level; // operation-relative us, -1 low, 0 uncertain, 1 active
    I pair=0;
    bool blocked=false;
    I sustained=0;
    double aligned_duration=0.;
};

// Use whole 100 ms samples. Rounding down would create a spurious
// partial bin at the observation end, even for a constant frame rate.
static I drawing_resolution(I duration) {
    return std::clamp<I>((duration+799999)/800000,1,5)*100000;
}

std::vector<DrawingStage> drawing_stages(const A& frames,I start,I end,bool density,const ControlView& control) {
    // A single stall cannot dominate a window. Use five subwindows, clipping
    // each callback's contribution, and compare with this lane's sustained peak.
    const I width=drawing_resolution(end-start);
    std::map<I,std::array<I,5>> bins;
    auto it=std::lower_bound(frames.begin(),frames.end(),start,[](const V& f,I t){
        return value(f,"_operation_offset_us")<t;
    });
    for(;it!=frames.end();++it) {
        check_cancelled(control);
        const auto offset=I(value(*it,"_operation_offset_us"))-start;
        if(offset>=end-start)break;
        const auto us=(*int_at(*it,"_vnext_end_ns")-*int_at(*it,"_vnext_start_ns"))/1000;
        auto& bin=bins[offset/width];
        if(density)++bin[2];
        else bin[(offset%width)*5/width]+=std::clamp<I>(us,0,16000);
    }
    I peak=0,previous=0,last=-2;
    for(auto& [index,slots]:bins) {
        if(!density)std::sort(slots.begin(),slots.end());
        if(index==last+1&&start+(index+1)*width<=end)peak=std::max(peak,std::min(previous,slots[2]));
        previous=slots[2];last=index;
    }
    std::vector<DrawingStage> runs;
    const auto append=[&](I l,I r,I level) {
        if(l>=r)return;
        if(!runs.empty()&&runs.back().level==level)runs.back().end=r;
        else runs.push_back({l,r,level});
    };
    I cursor=start;
    for(const auto& [index,slots]:bins) {
        const auto left=start+index*width;
        append(cursor,left,-1);
        cursor=std::min(left+width,end);
        append(left,cursor,slots[2]*4<=peak?-1:slots[2]*2>=peak?1:0);
    }
    append(cursor,end,-1);
    std::vector<DrawingStage> result;
    for(const auto& run:runs) {
        // A single transitional bin between dense windows often contains
        // the long opening callback. Keep its following burst on this side.
        if(density&&run.level>0&&!result.empty()&&result.back().level>0&&
           run.begin-result.back().end<=width) {
            result.back().end=run.end;
            continue;
        }
        // A final partial bin can complete a two-bin run. It cannot
        // by itself establish a new phase or count as a full second.
        if(!run.level||peak<(density?5:5000)||run.end-run.begin<=width)continue;
        if(!result.empty()&&run.level==result.back().level&&run.begin-result.back().end<=width)
            result.back().end=run.end;
        else result.push_back(run);
    }
    if(result.empty())return {{start,end,0}};
    // Absorb transition noise only within one bin; keep longer gaps uncertain.
    std::vector<DrawingStage> stages;
    cursor=start;
    for(auto run:result) {
        if(density&&run.level<0&&!stages.empty()&&run.begin-cursor<=width)
            stages.back().end=run.begin;
        else if(run.begin-cursor>width)stages.push_back({cursor,run.begin,0});
        else run.begin=cursor;
        stages.push_back(run);cursor=run.end;
    }
    if(end-cursor>width)stages.push_back({cursor,end,0});
    else stages.back().end=end;
    // Uncertain shoulders are transitions, not independent phases. Let
    // low activity absorb both shoulders first, then bridge like phases.
    // Never turn the extra time into evidence of a sustained conflict.
    for(auto& s:stages)s.sustained=s.end-s.begin;
    for(const I level:{-1,1}) {
        std::vector<DrawingStage> coarse;
        for(std::size_t i=0;i<stages.size();++i) {
            auto s=stages[i];
            if(!s.level&&i+2<stages.size()&&stages[i+1].level==level&&!stages[i+2].level) {
                s.level=level;
                s.sustained=stages[i+1].sustained;
                s.end=stages[i+2].end;
                i+=2;
            }
            if(s.level==level&&coarse.size()>=2&&!coarse.back().level&&coarse[coarse.size()-2].level==level)
                coarse.pop_back();
            if(!coarse.empty()&&s.level==level&&coarse.back().level==level) {
                coarse.back().end=s.end;
                coarse.back().sustained=std::max(coarse.back().sustained,s.sustained);
            } else coarse.push_back(s);
        }
        stages=std::move(coarse);
    }
    // A half-second bin can straddle the last burst before a pause.
    // Locate the onset inside the observed gap, keeping the last callbacks
    // together even when the two devices fall on different bin edges.
    if(density)for(std::size_t i=1;i<stages.size();++i) {
        auto& prev=stages[i-1];
        auto& low=stages[i];
        if(prev.level<=0||low.level>=0)continue;
        auto it=std::lower_bound(frames.begin(),frames.end(),low.begin-width,
            [](const V& f,I t){return value(f,"_operation_offset_us")<t;});
        for(;it!=frames.end()&&std::next(it)!=frames.end();++it) {
            const I at=I(value(*it,"_operation_offset_us"));
            if(at>=low.begin+width)break;
            const I next=I(value(*std::next(it),"_operation_offset_us"));
            if(next>=low.end||next-at<width)continue;
            const I boundary=at+width/2;
            if(boundary-prev.begin<width||low.end-boundary<width)continue;
            prev.end=low.begin=boundary;
            prev.sustained=std::min(prev.sustained,prev.end-prev.begin);
            low.sustained=std::min(low.sustained,low.end-low.begin);
            break;
        }
    }
    return stages;
}

// A synchronized event supplies a common clock even when it is too
// close to an edge to delimit a phase. Compare changes in arrival rate
// across overlapping gaps on that clock before binning either lane.
static std::array<std::vector<DrawingStage>,2> joint_drawing_stages(
        const A& target,const A& baseline,const std::array<std::vector<I>,2>& anchors,
        std::array<I,2> begin,std::array<I,2> end,const ControlView& control) {
    constexpr I window=1000000;
    struct Gap { I left,right,mid,level; };
    const auto changes=[&](const A& rows,const std::vector<I>& times,I start,I stop) {
        std::vector<Gap> gaps;
        if(anchors[0].empty()||stop-start<2*window)return gaps;
        const auto lower=[&](I stamp) {
            return std::lower_bound(rows.begin(),rows.end(),stamp,
                [](const V& row,I t){return value(row,"_operation_offset_us")<t;});
        };
        const auto last=lower(stop);
        for(auto it=lower(start);it!=last&&std::next(it)!=last;++it) {
            check_cancelled(control);
            const I left=I(value(*it,"_operation_offset_us"));
            const I right=I(value(*std::next(it),"_operation_offset_us"));
            const I mid=left+(right-left)/2;
            if(mid<start+window||mid>stop-window)continue;
            auto event=std::lower_bound(times.begin(),times.end(),mid-window);
            if(event==times.end()||*event>mid+window)continue;
            const auto split=std::next(it);
            const auto before=split-lower(mid-window),after=lower(mid+window)-split;
            const auto high=std::max(before,after),low=std::min(before,after);
            // A break must exceed twice the local dense cadence. A lone
            // callback or an empty window cannot establish a transition.
            if(!low||high<10||high<=2*low||(right-left)*high<2*window)continue;
            if(before>after?left<mid-window/2:right>=mid+window/2)continue;
            gaps.push_back({left,right,mid,before>after?-1:1});
        }
        return gaps;
    };
    const auto x=changes(target,anchors[0],begin[0],end[0]);
    const auto y=changes(baseline,anchors[1],begin[1],end[1]);
    // Keep the original bin origin. A joint cut supersedes nearby
    // estimates, but must not swallow a separate, sustained phase.
    std::array<std::vector<DrawingStage>,2> local{
        drawing_stages(target,begin[0],end[0],true,control),
        drawing_stages(baseline,begin[1],end[1],true,control)};
    if(x.empty()||y.empty())return local;
    std::array<std::vector<DrawingStage>,2> stages;
    std::array<std::size_t,2> cursor{};
    const auto append=[&](std::array<I,2> to,I level) {
        for(int side=0;side<2;++side) {
            auto& lane=stages[side];
            const auto& coarse=local[side];
            auto& pos=cursor[side];
            I start=begin[side];
            while(pos+1<coarse.size()&&coarse[pos].end<to[side]) {
                const auto& s=coarse[pos++];
                if(s.end-start<window||to[side]-s.end<window)continue;
                lane.push_back({start,s.end,s.level,0,false,std::min(s.sustained,s.end-start)});
                start=s.end;
            }
            const I last_level=start==begin[side]||to[side]!=end[side]?level:coarse[pos].level;
            lane.push_back({start,to[side],last_level,0,false,
                std::min(coarse[pos].sustained,to[side]-start)});
        }
        begin=to;
    };
    I level=0;
    // Search the same event interval in order. Gaps within each lane
    // are disjoint, so a merge scan suffices even on long operations.
    std::size_t i=0,j=0;
    while(i<x.size()&&j<y.size()) {
        const auto& a=x[i];const auto& b=y[j];
        const auto interval=[&](int side,const Gap& gap) {
            const auto& events=anchors[side];
            return std::upper_bound(events.begin(),events.end(),gap.left)-events.begin();
        };
        const auto p=interval(0,a),q=interval(1,b);
        if(p<q){++i;continue;}
        if(q<p){++j;continue;}
        const auto n=std::size_t(p);
        const bool after=n&&(n==anchors[0].size()||
            (a.mid-anchors[0][n-1])+(b.mid-anchors[1][n-1])<=(anchors[0][n]-a.mid)+(anchors[1][n]-b.mid));
        const auto event=after?n-1:n;
        const auto u=anchors[0][event],v=anchors[1][event];
        const auto left=std::max(a.left-u,b.left-v),right=std::min(a.right-u,b.right-v);
        if(a.level==b.level&&a.level!=level&&left<right&&
           (n==anchors[0].size()||(a.right<=anchors[0][n]&&b.right<=anchors[1][n]))&&
           std::max(std::abs(a.mid-u),std::abs(b.mid-v))<=window&&
           std::abs((a.mid-u)-(b.mid-v))<=key_event_tolerance_us&&
           a.mid-begin[0]>=window&&b.mid-begin[1]>=window) {
            append({a.mid,b.mid},-a.level);
            level=a.level;
            ++i;++j;
        } else if(a.right-u<b.right-v)++i;
        else ++j;
    }
    if(!level)return local;
    append(end,level);
    return stages;
}

// Align repeated cadence changes inside a continuous drawing phase, then
// estimate common coverage. A single gap or a steady rate cannot anchor it.
// Compare on a 100 ms clock, coarsening long spans. Keep the warp local:
// skipping an entire burst belongs to ordered phase alignment, not DTW.
using DrawingShape=std::vector<std::array<double,4>>;
static DrawingShape drawing_shape(const A& frames,I start,I end) {
    const I count=std::min<I>(128,(end-start+99999)/100000);
    DrawingShape shape(count);
    auto it=std::lower_bound(frames.begin(),frames.end(),start,
        [](const V& f,I t){return value(f,"_operation_offset_us")<t;});
    double peak=0;
    I previous=-1;
    for(;it!=frames.end();++it) {
        const I t=I(value(*it,"_operation_offset_us"));
        if(t>=end)break;
        auto& bin=shape[(t-start)*count/(end-start)];
        peak=std::max(peak,++bin[0]);
        // Bound the contribution of stalls and short callbacks independently.
        if(previous>=0)bin[1]=std::max(bin[1],std::min(1.,(t-previous)/100000.));
        previous=t;
        const auto ns=int_at(*it,"_matching_duration_ns").value_or(
            *int_at(*it,"_vnext_end_ns")-*int_at(*it,"_vnext_start_ns"));
        bin[2]+=ns<=1000000;
    }
    if(!peak)return {};
    double last=0;
    for(auto& bin:shape) {
        if(bin[0])bin[2]/=bin[0];
        bin[0]/=peak;
        bin[3]=bin[0]-last;
        last=bin[0];
    }
    return shape;
}

static double drawing_distance(const DrawingShape& a,const DrawingShape& b) {
    if(a.empty()||b.empty())return a.empty()==b.empty()?0.:1.;
    if(a.size()>b.size())return drawing_distance(b,a);
    const int n=int(a.size()),m=int(b.size());
    std::array<double,129> prev,cur;
    prev.fill(1e9);prev[0]=0;
    for(int i=1;i<=n;++i) {
        cur.fill(1e9);
        const int band=std::max(2,m/8);
        for(int j=std::max(1,(i-1)*m/n-band);j<=std::min(m,i*m/n+band);++j) {
            const auto& x=a[i-1];const auto& y=b[j-1];
            const double cost=.5*std::abs(x[0]-y[0])+.2*std::abs(x[1]-y[1])+
                .1*std::abs(x[2]-y[2])+.1*std::abs(x[3]-y[3]);
            cur[j]=cost+std::min({prev[j-1],prev[j]+.05,cur[j-1]+.05});
        }
        prev=cur;
    }
    return prev[m]/m;
}

struct DrawingAlignment {
    I covered_until;
    std::vector<std::pair<I,I>> changes;
    std::array<std::vector<I>,2> local;
    std::array<I,2> short_break{};
    std::array<std::vector<I>,2> interior{};
};
struct DrawingChange { I at; double gap; };
std::vector<DrawingChange> drawing_breaks(A::const_iterator first,A::const_iterator last_frame,I start) {
    std::vector<double> gaps;
    for(auto it=first;it!=last_frame;++it)if(it!=first)
        gaps.push_back(value(*it,"_operation_offset_us")-value(*std::prev(it),"_operation_offset_us"));
    const auto period=median(gaps);
    std::vector<DrawingChange> out;
    if(period<=0)return out;
    I last=start;
    for(std::size_t i=0;i<gaps.size();++i) {
        if(gaps[i]<=2*period)continue;
        const I t=I(value(first[i+1],"_operation_offset_us"));
        if(t-start<1000000)continue;
        // Start a burst at its first strong break, not at a later stall.
        const DrawingChange change{t,gaps[i]/period};
        if(out.empty()||(t-last>500000&&t-out.back().at>=1000000))out.push_back(change);
        else if(out.back().gap<4&&change.gap>out.back().gap)out.back()=change;
        last=t;
    }
    return out;
}
DrawingAlignment align_drawing_changes(const A& longer,const DrawingStage& own,
        const A& shorter,const DrawingStage& peer,I scale,const ControlView& control) {
    DrawingAlignment result{own.end,{},{}};
    const auto changes=[&](const A& frames,const DrawingStage& stage,int side) {
        auto& local=result.local[side];
        auto& short_break=result.short_break[side];
        auto first=std::lower_bound(frames.begin(),frames.end(),stage.begin,[](const V& f,I t){
            return value(f,"_operation_offset_us")<t;
        });
        auto out=drawing_breaks(first,frames.end(),stage.begin);
        for(const auto& change:out)if(change.gap>=4&&stage.end-change.at>500000)local.push_back(change.at);
        const auto anchors=local;
        // A brief, isolated stall is useful if corroborated by a peer, but
        // cannot split continuous drawing on its own. Keep sustained changes
        // in short-frame share independent of this cadence check.
        const auto lower=[&](I t){return std::lower_bound(first,frames.end(),t,
            [](const V& f,I stamp){return value(f,"_operation_offset_us")<stamp;});};
        local.erase(std::remove_if(local.begin(),local.end(),[&](I at){
            const auto edge=lower(at);
            const I gap_start=I(value(*std::prev(edge),"_operation_offset_us"))+1;
            if(at-gap_start>=500000)return false;
            // Compare equally long shoulders, excluding the empty gap itself.
            // Otherwise a single pause creates its own apparent density change.
            const auto prior=lower(gap_start-500000),later=lower(at+500000);
            const auto rates=std::array{
                prior-lower(gap_start-1000000),edge-prior,later-edge,lower(at+1000000)-later};
            const auto [low,high]=std::minmax_element(rates.begin(),rates.end());
            if(*high>=2*(*low))return false;
            result.interior[side].push_back(at);
            return true;
        }),local.end());
        // A continuous short-frame tail can keep exactly the same arrival
        // rate. Compare consecutive half-second medians in the card window.
        constexpr I bin=500000;
        std::map<I,std::vector<double>> samples;
        for(auto it=first;it!=frames.end();++it) {
            if(str(*it,"_frame_window_basis")=="unavailable")continue;
            const auto ns=int_at(*it,"_matching_duration_ns").value_or(
                *int_at(*it,"_vnext_end_ns")-*int_at(*it,"_vnext_start_ns"));
            if(ns>0)samples[I(value(*it,"_operation_offset_us"))/bin].push_back(double(ns));
        }
        std::map<I,double> typical;
        for(auto& [index,values]:samples)if(values.size()>=5)
            typical[index]=median(std::move(values));
        for(const auto& [index,cost]:typical) {
            const I at=index*bin;
            if(at-stage.begin<2*bin||stage.end-at<4*bin)continue;
            if(!typical.count(index-1)||!typical.count(index-2))continue;
            const double before=std::min(typical.at(index-1),typical.at(index-2));
            if(cost*2.5>before)continue;
            bool sustained=true;
            for(I j=1;j<4;++j)if(!typical.count(index+j)||typical.at(index+j)*2.5>before)sustained=false;
            if(!sustained)continue;
            I edge=at;
            for(const auto& change:out)if(std::abs(change.at-at)<=bin) {
                edge=change.at;
                // A duration change alone is not a timing boundary. Require a
                // cadence break and persistence through the last complete bin.
                bool tail=true;
                for(I j=index+4;j<stage.end/bin;++j)
                    if(!typical.count(j)||typical.at(j)*2.5>before)tail=false;
                if(tail)short_break=edge;
                break;
            }
            if(std::none_of(local.begin(),local.end(),[&](I t){return std::abs(t-edge)<1000000;}))
                local.push_back(edge);
        }
        std::sort(local.begin(),local.end());
        return anchors;
    };
    const auto a=changes(longer,own,0);
    const auto b=changes(shorter,peer,1);
    // Match ordered changes with skips on either side. Only supported
    // breaks can establish coverage, never an isolated weak final gap.
    const auto matched=perfsage::ordered_pairs<2>(a.size(),b.size(),[&](std::size_t i,std::size_t j)
        ->std::optional<std::array<double,2>> {
        const I x=a[i]-own.begin,y=b[j]-peer.begin;
        if(std::abs(x-y)>std::max<I>(1000000,std::min(x,y)/2))return std::nullopt;
        return std::array<double,2>{1.,-double(std::abs(x-y))};
    },[&]{check_cancelled(control);});
    // With no corroborating change, require agreement within one bin.
    if(matched.size()==1) {
        const auto [i,j]=matched.front();
        // Do not promote an isolated gap if neither recording
        // establishes a full observation window afterwards.
        if(std::max(own.end-a[i],peer.end-b[j])<1000000||
           std::abs((a[i]-own.begin)-(b[j]-peer.begin))>scale)return result;
    }
    for(const auto& [i,j]:matched)result.changes.emplace_back(a[i],b[j]);
    // A single landmark locates a frame but cannot establish a clock rate.
    // Internal skipped changes are fine if the last peer landmark is covered.
    if(matched.size()<2||matched.back().second+1!=b.size())return result;
    const auto [t,u]=result.changes.back();
    const I remaining=peer.end-u,cut=t+remaining;
    // A sustained change inside the proposed overlap takes precedence
    // over extrapolating the end of that overlap.
    if((result.short_break[0]>t&&result.short_break[0]<cut)||
       (result.short_break[1]>u&&result.short_break[1]<peer.end))return result;
    if(remaining<scale||own.end-cut<2*scale)return result;
    const auto observed=drawing_shape(shorter,u,peer.end);
    const auto overlap=drawing_shape(longer,t,cut);
    if(observed.empty()||overlap.empty())return result;
    // A normalized DTW path alone can stretch a stationary burst over an
    // arbitrarily long unobserved suffix. Charge the uncovered fraction
    // when comparing that hypothesis with a common-clock prefix.
    const auto whole=drawing_shape(longer,t,own.end);
    const double uncovered=double(own.end-cut)/(own.end-t);
    if(drawing_distance(overlap,observed)>drawing_distance(whole,observed)+uncovered)return result;
    // Extrapolate only through continuous drawing, never across a pause.
    I last=cut;
    for(const auto& frame:longer) {
        const I at=I(value(frame,"_operation_offset_us"));
        if(at<cut)continue;
        if(at-last>scale)return result;
        last=at;
    }
    if(last-cut>=2*scale)result.covered_until=cut;
    return result;
}

struct DrawingEvidence {
    A intervals;
    std::array<std::vector<OperationEvent>,2> events;
};
// Align proposed boundaries independently of the order of density classes.
// A shared event fixes a clock. A missing cut on either side can then be
// recovered from corresponding changes inside that clock interval.
static void align_drawing_boundaries(const A& target,const A& baseline,
        const std::array<std::vector<I>,2>& anchors,std::vector<DrawingStage>& x,
        std::vector<DrawingStage>& y,I scale,const ControlView& control) {
    if(x.size()==1&&y.size()==1)return;
    const auto rank=[](const auto& events,I t){
        return std::lower_bound(events.begin(),events.end(),t)-events.begin();
    };
    const auto common_event=[&](I a,I b){
        const auto n=rank(anchors[0],a);
        std::ptrdiff_t chosen=-1;
        I best=scale*2;
        for(auto k=std::max<std::ptrdiff_t>(0,n-1);k<=n&&k<std::ptrdiff_t(anchors[0].size());++k) {
            const I dx=std::abs(anchors[0][k]-a),dy=std::abs(anchors[1][k]-b);
            if(dx+dy<best&&std::max(dx,dy)<=scale){chosen=k;best=dx+dy;}
        }
        return chosen;
    };
    // Boundaries already in the same event interval can be used directly.
    // Otherwise snap both estimates to a common observed event.
    const auto links=perfsage::ordered_pairs<2>(x.size()-1,y.size()-1,[&](std::size_t i,std::size_t j)
            ->std::optional<std::array<double,2>> {
        const auto a=x[i].end,b=y[j].end;
        const auto same=rank(anchors[0],a)==rank(anchors[1],b);
        const auto delta=std::abs((a-x.front().begin)-(b-y.front().begin));
        if(common_event(a,b)<0&&(!same||delta>scale*2))return std::nullopt;
        return std::array<double,2>{1.,-double(delta)};
    },[&]{check_cancelled(control);});
    for(auto [i,j]:links) {
        const auto at=x[i].end,other=y[j].end;
        if(x.size()==y.size()&&rank(anchors[0],at)==rank(anchors[1],other))continue;
        const auto k=common_event(at,other);
        if(k<0)continue;
        const I a=anchors[0][k],b=anchors[1][k];
        if(std::min({a-x[i].begin,x[i+1].end-a,b-y[j].begin,y[j+1].end-b})<scale)continue;
        x[i].end=x[i+1].begin=a;
        y[j].end=y[j+1].begin=b;
    }
    // Compare within-lane changes with the cross-lane shape error. A single
    // isolated gap, or an unmatched interval without evidence, cannot win.
    const auto edge=[&](const A& rows,I proposal,I start,I stop) {
        const auto lower=[&](I t){return std::lower_bound(rows.begin(),rows.end(),t,
            [](const V& f,I stamp){return value(f,"_operation_offset_us")<stamp;});};
        const auto begin=lower(std::max(start,proposal-scale));
        const auto end=lower(std::min(stop,proposal+scale));
        if(begin>=end)return I(0);
        I best=0,gap=0;
        std::vector<double> gaps;
        for(auto it=begin;it!=end;++it) {
            const I t=I(value(*it,"_operation_offset_us"));
            if(it==rows.begin()||value(*std::prev(it),"_operation_offset_us")<start)continue;
            const I delta=t-I(value(*std::prev(it),"_operation_offset_us"));
            gaps.push_back(double(delta));
            if(delta>gap&&std::min(t-start,stop-t)>=scale){gap=delta;best=t;}
        }
        return !gaps.empty()&&gap>2*median(gaps)?best:I(0);
    };
    // A bin edge can put the first callback after a shared gap on
    // opposite sides. Keep event boundaries exact and align the restart
    // only when both observations support it in the same event interval.
    for(auto [i,j]:links) {
        const I a=x[i].end,b=y[j].end;
        // A slowdown and a restart are opposite transitions even if
        // their sampling windows contain equally long gaps.
        if(x[i].level>=x[i+1].level||y[j].level>=y[j+1].level)continue;
        if(std::binary_search(anchors[0].begin(),anchors[0].end(),a)||
           std::binary_search(anchors[1].begin(),anchors[1].end(),b))continue;
        const I left=edge(target,a,x[i].begin,x[i+1].end);
        const I right=edge(baseline,b,y[j].begin,y[j+1].end);
        if(!left||!right||(left<a)==(right<b))continue;
        if(rank(anchors[0],left)!=rank(anchors[1],right)||
           rank(anchors[0],a)!=rank(anchors[0],left)||
           rank(anchors[1],b)!=rank(anchors[1],right))continue;
        x[i].end=x[i+1].begin=left;
        y[j].end=y[j+1].begin=right;
    }
    for(int side=0;side<2;++side) {
        auto& own=side?y:x;auto& peer=side?x:y;
        const auto& a=side?baseline:target;const auto& b=side?target:baseline;
        for(std::size_t i=1;i<own.size();++i) {
            check_cancelled(control);
            auto& before=own[i-1];auto& after=own[i];
            const auto start=before.begin;
            const auto event=rank(anchors[side],start);
            const bool anchored=event<std::ptrdiff_t(anchors[side].size())&&anchors[side][event]==start;
            // Without a shared clock, a restart cannot turn a known
            // incompatible density interval into a comparable one.
            if(!anchored)continue;
            const I other=anchors[1-side][event];
            auto next=std::lower_bound(peer.begin(),peer.end(),other,
                [](const auto& stage,I t){return stage.begin<t;});
            if(next==peer.end()||next->begin!=other)continue;
            const I projected=other+(before.end-start);
            if(projected+scale>=next->end)continue;
            const I left=edge(a,before.end,start,after.end);
            const I right=edge(b,projected,other,next->end);
            if(!left||!right||rank(anchors[side],left)!=rank(anchors[1-side],right))continue;
            const auto first=drawing_shape(a,start,left),second=drawing_shape(b,other,right);
            const auto tail=drawing_shape(a,left,after.end),rest=drawing_shape(b,right,next->end);
            if(first.empty()||second.empty()||tail.empty()||rest.empty())continue;
            if(drawing_distance(first,second)+drawing_distance(tail,rest)>=
               drawing_distance(first,tail)+drawing_distance(second,rest))continue;
            before.end=after.begin=left;
            next->begin=right;
            // Never manufacture a peer density class from a projected cut.
            peer.insert(next,DrawingStage{other,right,0});
        }
    }
}

void align_operation_events(A& target,A& baseline,const ControlView& control,DrawingEvidence& evidence) {
    auto a=light_events(target),b=light_events(baseline);
    // Keep operation coordinates for reporting. Empty time has no cadence
    // and must not shift the bins or compete for a drawing phase.
    const auto onset=[](const A& rows) {
        const I first=I(value(rows.front(),"_operation_offset_us"));
        return first>=1000000?first:I(0);
    };
    const I start_a=onset(target),start_b=onset(baseline);
    pair_operation_events(a,b,control);
    apply_operation_events(target,a);apply_operation_events(baseline,b);
    const auto limit=[](A& rows){
        for(auto& row:rows) {
            auto& fields=std::get<O>(row.data);
            fields.erase("_drawing_conflict");
            fields.erase("_drawing_pair");
            fields.erase("_drawing_edge");
            fields.erase("_drawing_region");
            fields.erase("_drawing_clock");
            fields.erase("_drawing_landmark");fields.erase("_drawing_elapsed_us");
            fields.erase("_drawing_transition_us");
        }
        const auto& last=rows.back();
        return I(value(last,"_operation_offset_us"))+std::max<I>(1,
            (*int_at(last,"_vnext_end_ns")-*int_at(last,"_vnext_start_ns"))/1000);
    };
    const auto ta=limit(target),tb=limit(baseline);
    std::map<I,I> paired_times;
    for(const auto& e:b)if(e.pair>0&&!e.ambiguous)paired_times[e.pair]=I(std::llround(e.stamp));
    struct Boundary {I first,second;bool click=false;std::string lifecycle{};};
    std::vector<Boundary> bounds{{start_a,start_b}};
    // A paired event can locate a sustained change seen on just one
    // clock. Require drawing on both sides, never split empty time.
    const auto change=[](const A& rows,I at)->std::optional<int> {
        auto first=std::lower_bound(rows.begin(),rows.end(),at-1000000,
            [](const V& f,I t){return value(f,"_operation_offset_us")<t;});
        std::array<std::vector<double>,4> bins;
        for(auto it=first;it!=rows.end();++it) {
            const I offset=I(value(*it,"_operation_offset_us"))-at+1000000;
            if(offset>=2000000)break;
            bins[offset/500000].push_back(double(*int_at(*it,"_vnext_end_ns")-*int_at(*it,"_vnext_start_ns")));
        }
        if((bins[0].empty()&&bins[1].empty())||(bins[2].empty()&&bins[3].empty()))return std::nullopt;
        const auto direction=[](double a,double b,double c,double d) {
            if(std::min(a,b)>2*std::max(c,d))return -1;
            if(std::min(c,d)>2*std::max(a,b))return 1;
            return 0;
        };
        const int cadence=direction(bins[0].size(),bins[1].size(),bins[2].size(),bins[3].size());
        if(cadence)return cadence;
        for(const auto& bin:bins)if(bin.size()<5)return 0;
        return 2*direction(median(bins[0]),median(bins[1]),median(bins[2]),median(bins[3]));
    };
    // A named transition belongs to the drawing clock, not to the candidate
    // gate. Only use one unambiguous occurrence on each physical lane.
    using Times=std::map<std::string,std::vector<I>>;
    const auto transitions=[](const A& rows) {
        Times times;
        const auto& source=rows.front().at("_vnext_source_id");
        for(const auto& row:rows) {
            if(row.at("_vnext_source_id").text()!=source.text())return Times{};
            if(const auto* marks=array(get(row,"_phase_callbacks")))
                for(const auto& mark:*marks)times[str(mark,"key")].push_back(mark.at("us").integer());
        }
        return times;
    };
    const auto left_marks=transitions(target),right_marks=transitions(baseline);
    std::vector<Boundary> candidates;
    for(const auto& [name,times]:left_marks) {
        auto peer=right_marks.find(name);
        if(times.size()!=1||peer==right_marks.end()||peer->second.size()!=1)continue;
        const auto x=times.front(),y=peer->second.front();
        if(x<=value(target.front(),"_operation_offset_us")||x>value(target.back(),"_operation_offset_us")||
           y<=value(baseline.front(),"_operation_offset_us")||y>value(baseline.back(),"_operation_offset_us"))continue;
        candidates.push_back({x,y,false,name});
    }
    std::sort(candidates.begin(),candidates.end(),[](const auto& x,const auto& y){return x.first<y.first;});
    for(const auto& c:candidates) {
        if(std::min({c.first-bounds.back().first,c.second-bounds.back().second,ta-c.first,tb-c.second})<1000000)continue;
        const auto crosses=[&](I x,I y){return (x<c.first)!=(y<c.second)||(x==c.first)!=(y==c.second);};
        if(std::any_of(candidates.begin(),candidates.end(),[&](const auto& d){return crosses(d.first,d.second);}))continue;
        if(std::any_of(a.begin(),a.end(),[&](const auto& e){
            return e.pair>0&&!e.ambiguous&&paired_times.count(e.pair)&&crosses(I(std::llround(e.stamp)),paired_times.at(e.pair));
        }))continue;
        bounds.push_back(c);
    }
    std::array<std::vector<I>,2> anchors;
    for(const auto& e:a)if(e.pair>0&&!e.ambiguous&&paired_times.count(e.pair)) {
        const auto x=I(std::llround(e.stamp)),y=paired_times.at(e.pair);
        // Preserve order across observed events even when there is no
        // sustained change to draw. A marker outside the callbacks on
        // either side is context only, not an exclusion.
        if(x>value(target.front(),"_operation_offset_us")&&y>value(baseline.front(),"_operation_offset_us")&&
           x<=value(target.back(),"_operation_offset_us")&&y<=value(baseline.back(),"_operation_offset_us")&&
           (anchors[0].empty()||(x>anchors[0].back()&&y>anchors[1].back()))) {
            anchors[0].push_back(x);
            anchors[1].push_back(y);
        }
        const auto next=std::upper_bound(bounds.begin(),bounds.end(),x,[](I t,const auto& edge){return t<edge.first;});
        if(next==bounds.begin()||std::min({x-(next-1)->first,y-(next-1)->second,
            (next==bounds.end()?ta:next->first)-x,(next==bounds.end()?tb:next->second)-y})<1000000)continue;
        const auto left=change(target,x),right=change(baseline,y);
        if(left&&right&&(*left||*right)&&(!*left||!*right||*left==*right))
            bounds.insert(next,{x,y,e.kind=="click"});
    }
    // A short window can still show its callbacks without claiming a phase match.
    const bool short_window=bounds.size()==1&&std::max(ta-start_a,tb-start_b)<1000000;
    if(short_window&&!truthy(get(target.front(),"_matching_operation_time_bound")))return;
    bounds.push_back({ta,tb});
    I pair=0;
    for(std::size_t k=1;k<bounds.size();++k) {
        const I l=bounds[k-1].first,r=bounds[k-1].second,u=bounds[k].first,v=bounds[k].second;
        // Use the shorter observed span to set the common resolution.
        const I scale=drawing_resolution(std::min(u-l,v-r));
        const bool refine=!short_window&&(bounds.size()==2||std::max(u-l,v-r)>=8*scale);
        std::vector<DrawingStage> x{{l,u,0}},y{{r,v,0}};
        if(refine) {
            auto joint=joint_drawing_stages(target,baseline,anchors,{l,r},{u,v},control);
            x=std::move(joint[0]);y=std::move(joint[1]);
        }
        // Compare like signals. A slow callback cannot conceal sparse arrivals.
        // With no sustained sparse interval, retain the short-work detector.
        const auto sparse=[](const auto& stages){
            const I width=drawing_resolution(stages.back().end-stages.front().begin);
            return std::any_of(stages.begin(),stages.end(),[width](const DrawingStage& s){
                return s.level<0&&s.end-s.begin>=2*width;
            });
        };
        bool density=true;
        std::array<I,2> transition{-1,-1};
        if(refine&&!sparse(x)&&!sparse(y)) {
            // Short callbacks can form a real valley without a cadence change.
            // Do not replace density with every fluctuation in drawing cost.
            auto p=drawing_stages(target,l,u,false,control),q=drawing_stages(baseline,r,v,false,control);
            const auto valley=[](const auto& stages){
                for(std::size_t i=1;i+1<stages.size();++i)
                    if(stages[i].level<0&&stages[i].sustained>=2000000&&
                       stages[i-1].level>0&&stages[i+1].level>0)return true;
                return false;
            };
            if(valley(p)||valley(q)) {
                density=false;x=std::move(p);y=std::move(q);
            } else {
                // A transitional prefix/suffix cannot establish a different
                // drawing phase in a window with no sustained sparse run.
                for(auto* stages:{&x,&y}) {
                    if(std::any_of(stages->begin(),stages->end(),[](const auto& s){return s.level>0;}))
                        *stages={{stages->front().begin,stages->back().end,1}};
                }
                // An independently observed change in work can locate nearby
                // frames, but is not a second density phase or a rejection.
                const auto onset=[](const auto& stages)->I {
                    return stages.size()==2&&stages[0].level<0&&stages[1].level>0?
                        stages[1].begin:I(-1);
                };
                transition={onset(p),onset(q)};
            }
        }
        if(refine)align_drawing_boundaries(target,baseline,anchors,x,y,scale,control);
        // Reconcile observed boundaries first. Only an unresolved peer
        // can justify discarding a unilateral density cut. Two distinct
        // runs require two bins each within the shared event interval.
        if(refine&&density&&((x.size()==1&&!x.front().level&&y.size()>1)||
                            (y.size()==1&&!y.front().level&&x.size()>1))) {
            const int side=x.size()>1?0:1;
            auto& lane=side?y:x;
            const auto& times=anchors[side];
            const auto continuous=[&](I cut) {
                const auto next=std::lower_bound(times.begin(),times.end(),cut);
                if(next==times.begin()||next==times.end()||*next==cut)return false;
                const auto n=std::size_t(next-times.begin());
                for(int k=0;k<2;++k) {
                    const I start=anchors[k][n-1],stop=anchors[k][n];
                    if(start<(k?r:l)||stop>(k?v:u)||stop-start>=4*scale)return false;
                    const I at=start+(cut-times[n-1])*(stop-start)/(*next-times[n-1]);
                    const auto& rows=k?baseline:target;
                    auto it=std::lower_bound(rows.begin(),rows.end(),start,
                        [](const V& row,I t){return value(row,"_operation_offset_us")<t;});
                    if(it==rows.end()||value(*it,"_operation_offset_us")>=at)return false;
                    I last=start;
                    for(;it!=rows.end();++it) {
                        const I t=I(value(*it,"_operation_offset_us"));
                        if(t>=stop)break;
                        if(t-last>=scale)return false;
                        last=t;
                    }
                    if(last<at||stop-last>=scale)return false;
                }
                return true;
            };
            std::size_t kept=0;
            for(std::size_t i=1;i<lane.size();++i) {
                if(continuous(lane[i].begin))lane[kept]={lane[kept].begin,lane[i].end,0};
                else lane[++kept]=lane[i];
            }
            lane.resize(kept+1);
        }
        const auto profile=[](const A& frames,const auto& stages) {
            std::vector<DrawingShape> shapes;
            for(const auto& s:stages)shapes.push_back(drawing_shape(frames,s.begin,s.end));
            return shapes;
        };
        const auto left_shapes=profile(target,x),right_shapes=profile(baseline,y);
        // Equal ranges contain the same aligned events, or lie in the
        // same gap. A density match cannot cross an observed event.
        const auto event_range=[](const auto& times,const DrawingStage& stage) {
            const auto index=[&](I t){return std::lower_bound(times.begin(),times.end(),t)-times.begin();};
            return std::make_pair(index(stage.begin),index(stage.end));
        };
        auto pairs=perfsage::ordered_pairs<3>(x.size(),y.size(),[&](std::size_t i,std::size_t j)->std::optional<std::array<double,3>>{
            // A single unsegmented lane can span several peer phases.
            // Its opening event cannot consume the entire later burst.
            if((x.size()>1)==(y.size()>1)) {
                const auto range=event_range(anchors[0],x[i]);
                if(range!=event_range(anchors[1],y[j]))return std::nullopt;
                if(range.first!=range.second&&(left_shapes[i].empty()||right_shapes[j].empty()))return std::nullopt;
                // A single phase between two landmarks or beginning at a
                // shared lifecycle transition has an observed correspondence.
                const bool lifecycle_start=!bounds[k-1].lifecycle.empty()&&
                    !left_shapes[i].empty()&&!right_shapes[j].empty();
                if(range.first!=range.second||(x.size()==1&&(k+1<bounds.size()||lifecycle_start)))
                    return std::array<double,3>{1.,1.,-drawing_distance(left_shapes[i],right_shapes[j])};
            }
            if(!x[i].level||x[i].level!=y[j].level)return std::nullopt;
            // An idle prefix or suffix cannot explain a valley between two
            // bursts. Preserve the order of the surrounding active phases.
            if(x[i].level<0&&((i==0)!=(j==0)||(i+1==x.size())!=(j+1==y.size())))
                return std::nullopt;
            const bool preceding=i&&j?x[i-1].level==y[j-1].level:!i&&!j;
            const bool following=i+1<x.size()&&j+1<y.size()?x[i+1].level==y[j+1].level:
                i+1==x.size()&&j+1==y.size();
            const double error=drawing_distance(left_shapes[i],right_shapes[j]);
            // Opening edges have an observed operation/click anchor. A trace
            // ending during continuous drawing does not anchor the last burst.
            return std::array<double,3>{1.,double(preceding+following+(!i&&!j))-error,
                -std::abs(double(x[i].begin-l)/(u-l)-double(y[j].begin-r)/(v-r))};
        },[&]{check_cancelled(control);});
        for(const auto& [i,j]:pairs) {
            x[i].pair=y[j].pair=++pair;
            // Stretch only between observed boundaries, not a truncated tail.
            if((i+1<x.size()&&j+1<y.size())||k+1<bounds.size())
                x[i].aligned_duration=y[j].aligned_duration=.5*((x[i].end-x[i].begin)+(y[j].end-y[j].begin));
        }
        const bool complete=pairs.size()==x.size()&&pairs.size()==y.size();
        std::array<std::vector<I>,2> interior;
        std::array<std::vector<I>,2> cuts;
        A missing;
        // A different opening does not erase later observed landmarks.
        // Only refine a final burst independently paired on both sides.
        const bool shared_tail=x.back().pair&&x.back().pair==y.back().pair;
        if(k+1==bounds.size()&&density&&shared_tail&&x.back().level>0&&y.back().level>0) {
            const bool base=v-y.back().begin>u-x.back().begin;
            auto& own=base?y:x;
            auto& peer=base?x:y;
            auto alignment=align_drawing_changes(base?baseline:target,own.back(),
                                                       base?target:baseline,peer.back(),scale,control);
            interior=std::move(alignment.interior);
            if(base)std::swap(interior[0],interior[1]);
            if(!alignment.changes.empty()||!alignment.local[0].empty()||!alignment.local[1].empty()) {
                const I end=own.back().end,other_end=peer.back().end;
                const I cut=alignment.covered_until;
                for(const auto& [at,other]:alignment.changes) {
                    own.back().end=at;peer.back().end=other;
                    own.back().aligned_duration=peer.back().aligned_duration=
                        .5*((at-own.back().begin)+(other-peer.back().begin));
                    ++pair;
                    own.push_back({at,cut,1,pair});
                    peer.push_back({other,other_end,1,pair});
                }
                if(cut<end) {
                    own.push_back({cut,end,1,0,true});
                    missing.emplace_back(O{{"side",base?"baseline":"target"},{"signal","coverage"},
                        {"start_us",cut},{"end_us",end},{"anchor_us",alignment.changes.back().first},
                        {"context_start_us",peer.back().begin},{"context_end_us",other_end}});
                }
                // Keep independent boundaries even if the other lane has no
                // corresponding change. They share the enclosing candidate set.
                const auto refine_local=[](auto& stages,const auto& local) {
                    for(I at:local) {
                        auto it=std::find_if(stages.begin(),stages.end(),[&](const auto& s){
                            return !s.blocked&&s.begin<at&&at<s.end;
                        });
                        if(it==stages.end()||at-it->begin<1000000||it->end-at<=500000)continue;
                        DrawingStage next=*it;
                        next.begin=at;
                        it->end=at;
                        stages.insert(std::next(it),next);
                    }
                };
                refine_local(own,alignment.local[0]);
                refine_local(peer,alignment.local[1]);
                // A unilateral sustained change ends the shared prefix. Keep
                // the continuous peer's stage intact and exclude only its suffix.
                if(cut==end&&!alignment.changes.empty()) {
                    for(int side=0;side<2;++side) {
                        auto& split=side?peer:own;
                        auto& steady=side?own:peer;
                        const auto& anchor=alignment.changes.back();
                        const I start=side?anchor.second:anchor.first,other=side?anchor.first:anchor.second;
                        const I edge=alignment.short_break[side],at=other+(edge-start);
                        if(edge-start<2*scale||split.back().begin!=edge||steady.back().begin!=other||
                           std::min(split.back().end-edge,steady.back().end-at)<2*scale)continue;
                        split.back().blocked=true;
                        split.back().pair=0;
                        const bool baseline=base!=(side!=0);
                        missing.emplace_back(O{{"side",baseline?"baseline":"target"},{"signal","short_tail"},
                            {"start_us",edge},{"end_us",split.back().end},{"anchor_us",start},
                            {"context_start_us",at},{"context_end_us",steady.back().end}});
                        missing.emplace_back(O{{"side",baseline?"target":"baseline"},{"signal","continued_tail"},
                            {"start_us",at},{"end_us",steady.back().end},{"anchor_us",other},
                            {"context_start_us",edge},{"context_end_us",split.back().end}});
                    }
                }
            }
        }
        const auto find_valleys=[&](auto& own,const auto& other,int side) {
            for(std::size_t i=1;i+1<own.size();++i) {
                auto& s=own[i];
                // A missing valley has no counterpart. The entire continuing
                // burst is context, never an inferred peer conflict interval.
                I from=0,to=0;
                if(s.level<0&&!s.pair&&s.sustained>=2*scale&&
                   s.sustained>(s.end-s.begin)-s.sustained&&
                   own[i-1].level>0&&own[i+1].level>0&&
                   std::min(own[i-1].sustained,own[i+1].sustained)>=2*scale) {
                    const auto& before=own[i-1];const auto& after=own[i+1];
                    for(const auto& peer:other) {
                        if(peer.level<=0||!peer.pair||peer.sustained!=peer.end-peer.begin)continue;
                        if((before.pair&&peer.pair!=before.pair)||(after.pair&&peer.pair!=after.pair)||
                           (!before.pair&&!after.pair))continue;
                        const auto leading=before.end-before.begin,trailing=after.end-after.begin;
                        // A shorter recording does not prove a missing interval.
                        // Check support on each side of the projected cut.
                        if(peer.sustained+scale<leading+trailing)continue;
                        const auto seam=I(double(peer.end-peer.begin)*leading/(leading+trailing));
                        if(std::min(seam,peer.end-peer.begin-seam)<2*scale)continue;
                        from=peer.begin;to=peer.end;
                        s.blocked=true;
                        // Split candidate order at one seam, excluding the
                        // missing phase from the progress calculation.
                        cuts[side].push_back(s.end);
                        cuts[1-side].push_back(from+seam);
                        missing.emplace_back(O{{"side",side?"baseline":"target"},{"start_us",s.begin},
                            {"end_us",s.end},{"context_start_us",from},{"context_end_us",to}});
                        break;
                    }
                }
            }
        };
        find_valleys(x,y,0);find_valleys(y,x,1);
        // Align bursts around any observed valley. Snap the projected
        // seam to a nearby restart, then pair internal breaks in order.
        for(int side=0;side<2;++side) {
            auto& split=side?y:x;
            auto& steady=side?x:y;
            const auto& rows=side?baseline:target;
            const auto& peers=side?target:baseline;
            const auto breaks=[](const A& frames,const DrawingStage& s) {
                const auto at=[&](I t){return std::lower_bound(frames.begin(),frames.end(),t,
                    [](const V& f,I time){return value(f,"_operation_offset_us")<time;});};
                std::vector<I> points;
                for(auto change:drawing_breaks(at(s.begin),at(s.end),s.begin))
                    if(change.gap>=4&&s.end-change.at>=1000000)points.push_back(change.at);
                return points;
            };
            for(std::size_t i=1;i+1<split.size();++i) {
                if(!split[i].blocked||split[i].level>=0)continue;
                const auto& before=split[i-1];
                const auto& after=split[i+1];
                auto peer=std::find_if(steady.begin(),steady.end(),[&](const auto& s){
                    return s.pair&&(s.pair==before.pair||s.pair==after.pair);
                });
                if(peer==steady.end())continue;
                auto seam=std::find(cuts[side].begin(),cuts[side].end(),split[i].end);
                if(seam==cuts[side].end())continue;
                auto& projected=cuts[1-side][seam-cuts[side].begin()];
                const auto a=breaks(rows,before),b=breaks(peers,*peer);
                if(b.empty())continue;
                const auto restart=std::min_element(b.begin(),b.end(),[&](I t,I u){
                    return std::abs(t-projected)<std::abs(u-projected);
                });
                if(std::abs(*restart-projected)>1000000)continue;
                projected=*restart;
                const auto matches=perfsage::ordered_pairs<2>(a.size(),restart-b.begin(),
                    [&](std::size_t n,std::size_t m)->std::optional<std::array<double,2>>{
                        const auto delta=std::abs((a[n]-before.begin)-(b[m]-peer->begin));
                        if(delta>1000000)return std::nullopt;
                        return std::array<double,2>{1.,-double(delta)};
                    },[&]{check_cancelled(control);});
                const auto divide=[&](auto& stages,std::size_t pos,I at,I next) {
                    auto part=stages[pos];
                    stages[pos].end=at;
                    part.begin=at;part.pair=next;
                    stages.insert(stages.begin()+pos+1,part);
                };
                auto j=std::size_t(peer-steady.begin());
                steady[j].pair=split[i-1].pair=++pair;
                for(const auto& [n,m]:matches) {
                    divide(split,i-1,a[n],++pair);++i;
                    divide(steady,j,b[m],pair);++j;
                }
                divide(steady,j,projected,++pair);
                split[i+1].pair=pair;
            }
        }
        // An aligned event gives both lanes a local clock. Once both have
        // responded, distinguish a unilateral restart from a delayed restart
        // on BOTH sides. Never infer missing drawing from a truncated window.
        const bool paired_onset=anchors[0].empty()&&shared_tail&&x.back().level>0&&y.back().level>0;
        if(k+1==bounds.size()&&(!anchors[0].empty()||paired_onset)&&missing.empty()&&!short_window) {
            std::array<std::vector<I>,2> restarts;
            std::array<I,2> last{},observed{},origin{},previous_end{};
            bool shared_response=true;
            for(int side=0;side<2;++side) {
                const auto& rows=side?baseline:target;
                const auto at=origin[side]=paired_onset?(side?y:x).back().begin:anchors[side].back();
                const auto first=std::lower_bound(rows.begin(),rows.end(),at,
                    [](const V& f,I t){return value(f,"_operation_offset_us")<t;});
                if(first==rows.end()||value(*first,"_operation_offset_us")-at>key_event_tolerance_us||
                   int_at(rows.front(),"_matching_source_index")!=int_at(rows.back(),"_matching_source_index")) {
                    shared_response=false;
                    break;
                }
                observed[side]=I(value(rows.front(),"_matching_operation_duration_us"))-at;
                for(auto it=first;it!=rows.end();++it) {
                    const I offset=I(value(*it,"_operation_offset_us"))-at;
                    // A sustained burst on a shared drawing clock needs a
                    // gap beyond the response tolerance. Isolated callbacks
                    // on an event clock keep the original restart criterion.
                    if(it!=first&&offset-last[side]>=(paired_onset?key_event_tolerance_us:500000.)) {
                        previous_end[side]=last[side];
                        restarts[side].push_back(offset);
                    }
                    last[side]=offset+std::max<I>(1,(*int_at(*it,"_vnext_end_ns")-*int_at(*it,"_vnext_start_ns"))/1000);
                }
            }
            if(shared_response) {
                // A delayed response is still a response. Only an unmatched
                // suffix after an ordered common prefix can be excluded.
                std::size_t n=0;
                while(n<restarts[0].size()&&n<restarts[1].size()&&
                      std::abs(restarts[0][n]-restarts[1][n])<=key_event_tolerance_us)++n;
                for(int side=0;side<2;++side) {
                    const int peer=1-side;
                    if(n!=restarts[peer].size()||n==restarts[side].size())continue;
                    const I delay=restarts[side][n];
                    if(delay<=last[peer]+key_event_tolerance_us||delay>=observed[peer])continue;
                    // In the absence of an event clock, require both bursts
                    // to have stopped together and an observed sustained restart.
                    if(paired_onset&&(n+1!=restarts[side].size()||
                       std::abs(previous_end[side]-last[peer])>key_event_tolerance_us||
                       std::min(last[side],observed[peer])-delay<2*scale))continue;
                    const I at=origin[side],other=origin[peer];
                    missing.emplace_back(O{{"side",side?"baseline":"target"},{"signal","event_tail"},
                        {"start_us",at+delay},{"end_us",side?v:u},{"anchor_us",at},
                        {"context_start_us",other},{"context_end_us",other+last[peer]}});
                }
            }
        }
        const auto mark=[&](A& rows,std::vector<DrawingStage>& own,int side) {
            A spans;
            auto frame=std::lower_bound(rows.begin(),rows.end(),own.front().begin,[](const V& f,I t){
                return value(f,"_operation_offset_us")<t;
            });
            I group_start=0,group_end=0,first_draw=0,last_draw=0,interior_start=0;
            for(std::size_t i=0;i<own.size();++i) {
                auto& s=own[i];
                if(i==0||own[i-1].pair!=s.pair) {
                    group_start=s.begin;group_end=s.end;
                    for(auto j=i+1;j<own.size()&&own[j].pair==s.pair;++j)group_end=own[j].end;
                    const auto& pauses=interior[side];
                    const auto mid=std::lower_bound(pauses.begin(),pauses.end(),group_start+1000000);
                    interior_start=mid==pauses.end()?group_end:*mid;
                    // The logical pair can span several display subdivisions.
                    // Bound its local clock by actual comparable callbacks.
                    auto end=group_end;
                    for(const auto& m:missing)if(str(m,"side")==(side?"baseline":"target")&&value(m,"start_us")>=group_start)
                        end=std::min(end,I(value(m,"start_us")));
                    auto last=std::lower_bound(frame,rows.end(),end,[](const V& f,I t){return value(f,"_operation_offset_us")<t;});
                    first_draw=last_draw=0;
                    if(frame!=last) {
                        first_draw=I(value(*frame,"_operation_offset_us"));
                        last_draw=I(value(*std::prev(last),"_operation_offset_us"));
                    }
                }
                const auto range=std::find_if(missing.begin(),missing.end(),[&](const V& m){
                    const auto start=int_at(m,"start_us");
                    return str(m,"side")==(side?"baseline":"target")&&start<s.end&&
                        (start>=s.begin||str(m,"signal")=="event_tail");
                });
                V conflict;
                I stop=s.end;
                if(range!=missing.end()) {
                    conflict=*range;
                    stop=*int_at(conflict,"start_us");
                    if(!complete&&str(conflict,"signal")!="event_tail")conflict["signal"]=density?"density":"load";
                }
                for(;frame!=rows.end()&&value(*frame,"_operation_offset_us")<s.end;++frame) {
                    const auto t=I(value(*frame,"_operation_offset_us"));
                    // An event can identify a phase without establishing a
                    // drawing rate. In that case keep event-relative timing.
                    if(s.pair&&s.level&&last_draw>first_draw&&t<=last_draw)
                        (*frame)["_drawing_clock"]=O{{"pair",s.pair},{"progress",double(t-first_draw)/(last_draw-first_draw)},
                            {"duration_us",last_draw-first_draw}};
                    if(t>=stop)(*frame)["_drawing_conflict"]=conflict;
                    else if(s.pair) {
                        (*frame)["_drawing_pair"]=s.pair;
                        if(complete&&group_start>own.front().begin) {
                            if(s.begin>group_start||t>=interior_start)(*frame)["_drawing_edge"]=I(-1);
                            else if(t-group_start<500000)(*frame)["_drawing_edge"]=I(1);
                        }
                    }
                    if(s.pair&&t-own.front().begin>=1000000&&own.back().end-t>=1000000) {
                        (*frame)["_drawing_landmark"]=s.pair;
                        if(transition[side]>=0&&std::abs(t-transition[side])<=500000)
                            (*frame)["_drawing_transition_us"]=t-transition[side];
                        (*frame)["_drawing_elapsed_us"]=s.aligned_duration?
                            (t-group_start)*s.aligned_duration/(group_end-group_start):double(t-group_start);
                    }
                }
                if(range!=missing.end()&&str(conflict,"signal")=="event_tail"&&stop<=s.begin)
                    spans.emplace_back(A{s.begin,s.end,s.level,0,true});
                else spans.emplace_back(A{s.begin,s.end,s.level,s.pair,s.blocked});
            }
            return spans;
        };
        // Clang 10 treats A{A{...}} as a flat vector. Keep one row per stage.
        auto left=short_window?A{V(A{l,u,0,0,false})}:mark(target,x,0);
        auto right=short_window?A{V(A{r,v,0,0,false})}:mark(baseline,y,1);
        if(k==1&&l>0)left.insert(left.begin(),V(A{0,l,-1,0,false}));
        if(k==1&&r>0)right.insert(right.begin(),V(A{0,r,-1,0,false}));
        if(!cuts[0].empty()) {
            const auto regions=[&](A& rows,I start,I end,std::vector<I>& edges) {
                std::sort(edges.begin(),edges.end());
                auto next=edges.begin();
                auto frame=std::lower_bound(rows.begin(),rows.end(),start,[](const V& f,I t){
                    return value(f,"_operation_offset_us")<t;
                });
                for(;frame!=rows.end()&&value(*frame,"_operation_offset_us")<end;++frame) {
                    const auto time=value(*frame,"_operation_offset_us");
                    while(next!=edges.end()&&*next<=time)++next;
                    (*frame)["_drawing_region"]=I(next-edges.begin());
                }
            };
            regions(target,l,u,cuts[0]);regions(baseline,r,v,cuts[1]);
        }
        V item=O{
            {"click",bounds[k-1].click},{"signal",short_window?"window":!refine?"event":density?"density":"load"},
            {"target",std::move(left)},{"baseline",std::move(right)}};
        if(!bounds[k-1].lifecycle.empty())item["lifecycle_boundary"]=bounds[k-1].lifecycle;
        if(!missing.empty())item["missing"]=std::move(missing);
        evidence.intervals.push_back(std::move(item));
    }
    evidence.events={std::move(a),std::move(b)};
}

// Assignment uses the entire logical thread. Only after it is fixed can
// we identify the physical capture pair for each selected callback.
void publish_drawing_lanes(const A& target,const A& baseline,const A& requested,
        const V& result,const DrawingEvidence& evidence,A& stages,A& joined,
        const std::array<DrawingOrigins,2>* projection=nullptr) {
    if(evidence.intervals.empty())return;
    struct Capture {
        const V* first=nullptr;
        I origin=0,end=0,begin=0,draw_end=0;
        A events;
    };
    const auto source=[](const V& row){return int_at(row,"_matching_source_index").value_or(-1);};
    std::array<std::map<I,Capture>,2> captures;
    const bool split=projection||source(target.front())!=source(target.back())||source(baseline.front())!=source(baseline.back());
    std::array<std::string,2> points;
    std::array<A,2> marks;
    std::map<std::string,const V*> selected;
    if(split)for(const auto& name:requested)selected.emplace(string(&name),nullptr);
    std::map<std::string,std::string> matched;
    std::map<std::string,I> peers;
    if(split&&!projection)for(const auto& match:*array(get(result,"matches"))) {
        const auto base=str(match,"baseline_frame_key");
        matched.emplace(str(match,"target_frame_key"),base);
        peers.emplace(base,-1);
    }
    for(int side=0;side<2;++side) {
        auto& lanes=captures[side];
        if(projection)for(const auto& [id,first]:(*projection)[side]) {
            auto& lane=lanes[id];
            lane.first=first;
            lane.origin=*int_at(*first,"_matching_operation_start_ns");
            lane.begin=(*int_at(*first,"_vnext_start_ns")-lane.origin)/1000;
            lane.end=I(value(*first,"_matching_operation_duration_us"));
        }
        for(const auto& frame:side?baseline:target) {
            const auto id=source(frame);
            auto& lane=lanes[id];
            const auto stamp=*int_at(frame,"_vnext_start_ns");
            if(!lane.first) {
                lane.first=&frame;
                lane.begin=I(value(frame,"_operation_offset_us"));
                lane.origin=stamp-I(std::llround(value(frame,"_operation_offset_us")*1000.));
            }
            const auto callback=*int_at(frame,"_vnext_end_ns")-stamp;
            const I duration=str(frame,"_frame_window_basis")=="unavailable"?-1000:
                int_at(frame,"_matching_duration_ns").value_or(callback);
            const I at=(stamp-lane.origin)/1000;
            points[side]+=std::to_string(at)+","+std::to_string(duration/1000)+
                (int_at(frame,"_detection_state")==1?",1;":";");
            lane.draw_end=at+std::max<I>(1,callback/1000);
            lane.end=I(num_at(frame,"_matching_operation_duration_us").value_or(lane.draw_end));
            if(!split||projection)continue;
            if(side) {
                if(auto it=peers.find(key(frame));it!=peers.end())it->second=id;
            } else if(auto it=selected.find(key(frame));it!=selected.end())it->second=&frame;
        }
        for(const auto& event:evidence.events[side]) {
            auto& lane=lanes.at(source(*event.callback));
            if(event.stamp<0||event.stamp>=lane.end)continue;
            V mark=A{I(std::llround(event.stamp)),event.kind,
                event.touch_label.empty()?event.meaning:event.touch_label,
                event.pair>0&&!event.ambiguous?event.pair:I(0)};
            if(split)marks[side].push_back(std::move(mark));
            else lane.events.push_back(std::move(mark));
        }
    }
    // Keep the operation clock from logical_threads. Coverage comes from
    // Trace bounds, never from the distance between consecutive callbacks.
    if(split) {
        const auto first=joined.size();
        joined.insert(joined.end(),evidence.intervals.begin(),evidence.intervals.end());
        auto& head=joined[first];
        V segments=V::object(),events=V::object();
        A durations;
        for(int side=0;side<2;++side) {
            const std::string label=side?"baseline":"target";
            A parts;
            I end=0;
            std::vector<const Capture*> ordered;
            for(const auto& entry:captures[side])ordered.push_back(&entry.second);
            std::stable_sort(ordered.begin(),ordered.end(),[](const auto* a,const auto* b){return a->begin<b->begin;});
            for(const auto* capture:ordered) {
                const auto& lane=*capture;
                const auto& frame=*lane.first;
                const auto id=str(frame,"_vnext_source_id");
                if(parts.empty()) {
                    head[label+"_source"]=id;
                    head[label+"_tid"]=frame.at("thread_id");
                    head[label+"_origin_ns"]=lane.origin;
                    if(const auto* window=get(frame,"_matching_window"))head[label+"_window"]=*window;
                }
                V part=O{{"source_id",id},{"origin_ns",lane.origin},{"first_us",lane.begin}};
                const auto start=int_at(frame,"_matching_trace_start_ns"),stop=int_at(frame,"_matching_trace_end_ns");
                if(start&&stop) {
                    part["start_us"]=std::max<I>(0,(*start-lane.origin)/1000);
                    part["end_us"]=std::min<I>(lane.end,(*stop-lane.origin)/1000);
                }
                parts.push_back(std::move(part));
                end=std::max(end,lane.end);
            }
            for(auto i=first+1;i<joined.size();++i) {
                for(const auto* suffix:{"_source","_tid","_origin_ns"})
                    joined[i][label+suffix]=head.at(label+suffix);
            }
            head[label+"_points"]=std::move(points[side]);
            segments[label]=std::move(parts);
            events[label]=std::move(marks[side]);
            durations.emplace_back(end);
        }
        head["captures"]=std::move(segments);
        head["events"]=std::move(events);
        head["operation_duration_us"]=std::move(durations);
        if(projection)return;
    }
    std::set<std::pair<I,I>> bindings;
    if(!split)bindings.emplace(source(target.front()),source(baseline.front()));
    for(const auto& [name,frame]:selected) {
        const auto id=source(*frame);
        I peer;
        if(auto it=matched.find(name);it!=matched.end())peer=peers.at(it->second);
        else {
            // Unmatched cards retain context, never a selected baseline frame.
            const auto at=value(*frame,"_operation_offset_us");
            auto next=std::lower_bound(baseline.begin(),baseline.end(),at,
                [](const V& row,double time){return value(row,"_operation_offset_us")<time;});
            if(next==baseline.end()||(next!=baseline.begin()&&
                    at-value(*std::prev(next),"_operation_offset_us")<=value(*next,"_operation_offset_us")-at))--next;
            peer=source(*next);
        }
        bindings.emplace(id,peer);
    }
    for(const auto& pair:bindings) {
        const auto& left=captures[0].at(pair.first);
        const auto& right=captures[1].at(pair.second);
        for(const auto& interval:evidence.intervals) {
            // Retain the chosen physical pairs for per-source queries. The
            // merged spans are counted and clipped once in operation_alignment.
            auto item=split?V::object():interval;
            item["target_source"]=str(*left.first,"_vnext_source_id");
            item["baseline_source"]=str(*right.first,"_vnext_source_id");
            item["target_tid"]=copy(get(*left.first,"thread_id"));
            item["baseline_tid"]=copy(get(*right.first,"thread_id"));
            item["target_origin_ns"]=left.origin;
            item["baseline_origin_ns"]=right.origin;
            if(split) {
                item["_alignment_only"]=true;
                stages.push_back(std::move(item));
                break;
            }
            if(&interval==&evidence.intervals.front()) {
                item["target_points"]=std::move(points[0]);
                item["baseline_points"]=std::move(points[1]);
                item["operation_duration_us"]=A{left.end,right.end};
                item["events"]=O{{"target",left.events},{"baseline",right.events}};
            }
            stages.push_back(std::move(item));
        }
    }
}

using PublishedDrawings=std::set<std::pair<std::string,std::string>>;
// Each scoring invocation owns one logical process/thread sequence per side.
// Capture provenance is preserved; never join different execution identities.
V match_thread_populations(A target,A baseline,std::array<A,2> display_only,PublishedDrawings& published,const V& selected,const V& history,
    const ControlView& control,AuditBudget& budget,bool longer,bool events,bool radar,const std::set<std::string>& occupied,A& stages,A& joined,bool unified) {
    const auto nt=target.size(),nb=baseline.size();
    const auto single_capture=[](const A& rows){return rows.empty()||std::all_of(rows.begin(),rows.end(),[&](const auto& row){return int_at(row,"_matching_source_index")==int_at(rows.front(),"_matching_source_index");});};
    const bool split_baseline=!single_capture(baseline);
    const bool single_capture_pair=single_capture(target)&&!split_baseline;
    auto targets=logical_threads(std::move(target)),baselines=logical_threads(std::move(baseline));
    const auto extra_target=logical_threads(std::move(display_only[0]));
    const auto extra_baseline=logical_threads(std::move(display_only[1]));
    std::set<std::string> wanted,assigned=occupied;
    for(const auto& row:*array(&selected))wanted.insert(string(&row));
    A matches,candidates,rejected;V algorithm=V::object();
    const bool repeated=std::any_of(baselines.begin(),baselines.end(),[&](const auto& sequence){
        return str(sequence.second.front(),"_matching_occurrence")!=str(baselines.begin()->second.front(),"_matching_occurrence");
    });
    for(auto& target_sequence:targets) {
        check_cancelled(control);A requested;
        for(const auto& frame:target_sequence.second)if(wanted.count(key(frame)))requested.emplace_back(key(frame));
        if(requested.empty())continue;
        const auto publish=[&](const A& peer,const V& result,const DrawingEvidence& evidence) {
            const auto& scored=target_sequence.second;
            const auto physical=stages.size(),logical=joined.size();
            publish_drawing_lanes(scored,peer,requested,result,evidence,stages,joined);
            if((single_capture_pair&&extra_target.empty()&&extra_baseline.empty())||evidence.intervals.empty())return;
            // Preserve the physical selection when adding display-only captures.
            const auto left=drawing_runs(scored,targets,extra_target);
            const auto right=drawing_runs(peer,baselines,extra_baseline);
            if(left.size()==1&&right.size()==1)return;
            for(auto i=physical;i<stages.size();++i)stages[i]["_alignment_only"]=true;
            joined.resize(logical);
            // Several physical pairs can resolve to this same drawing pair.
            const auto first_key=[](const DrawingRuns& runs){
                const auto first=std::min_element(runs.begin(),runs.end(),[](const A* a,const A* b){
                    return int_at(a->front(),"_matching_source_index")<int_at(b->front(),"_matching_source_index");
                });
                return key((*first)->front());
            };
            if(!published.emplace(first_key(left),first_key(right)).second)return;
            std::array<DrawingOrigins,2> origins;
            auto full=drawing_callbacks(left,origins[0]);
            auto opposite=drawing_callbacks(right,origins[1]);
            DrawingEvidence drawing;
            align_operation_events(full,opposite,control,drawing);
            publish_drawing_lanes(full,opposite,{},result,drawing,stages,joined,&origins);
        };
        DrawingEvidence best_stages;
        const A* best_baseline=nullptr;
        bool occupied_sequence=false;
        using GroupRank=std::tuple<int,int,AssignmentScore,I,double>;
        std::map<std::string,std::multimap<GroupRank,V,std::greater<GroupRank>>> ranked_windows;
        std::optional<GroupRank> best_rank;V best;
        bool best_truncated=false;std::size_t equivalents=0;
        std::map<std::string,A> near_keys;
        std::map<std::string,std::size_t> near_counts;
        for(auto& baseline_sequence:baselines) {
            check_cancelled(control);
            if(!matching_thread_compatible(target_sequence.second.front(),baseline_sequence.second.front()))continue;
            if(!assigned.empty()&&std::all_of(baseline_sequence.second.begin(),baseline_sequence.second.end(),
                    [&](const auto& frame){return assigned.count(key(frame));})) {
                occupied_sequence=true;
                continue;
            }
            DrawingEvidence trial_stages;
            align_operation_events(target_sequence.second,baseline_sequence.second,control,trial_stages);
            if(single_capture_pair&&targets.size()==1&&baselines.size()==1) {
                auto result=match_frame_population_impl(target_sequence.second,baseline_sequence.second,
                    selected,history,control,budget,longer,events,true,radar,&occupied,nullptr,unified);
                publish(baseline_sequence.second,result,trial_stages);
                result["algorithm"]["sequence_policy"]="logical-operation-process-thread/3-fixed-baseline";
                result["algorithm"]["target_sequence_count"]=1;result["algorithm"]["baseline_sequence_count"]=1;
                return result;
            }
            AuditBudget trial_budget;AssignmentScore score{};
            auto trial=match_frame_population_impl(target_sequence.second,baseline_sequence.second,
                requested,history,control,trial_budget,longer,events,true,radar,&assigned,&score,unified,split_baseline);
            const auto& t=target_sequence.second.front();const auto& b=baseline_sequence.second.front();
            const auto process=str(t,"process_name"),other=str(b,"process_name");
            // Equivalent main-thread application identities have equal standing,
            // including when only one side needed inference.
            const bool app_pair=str(t,"thread_role")=="main"&&str(b,"thread_role")=="main"&&
                !matching_application(t).empty();
            const int process_rank=app_pair?2:process.empty()||other.empty()?1:process==other?2:0;
            const auto role=str(t,"thread_role");const int role_rank=role!="unknown"&&role==str(b,"thread_role")?1:0;
            double distance=0.;
            for(const auto& match:*array(get(trial,"matches"))) {
                if(events)continue; // Operation time is only a candidate locator.
                const auto ti=std::size_t(int_at(match,"target_index").value());
                const auto bi=std::size_t(int_at(match,"baseline_index").value());
                distance+=std::abs(value(target_sequence.second.at(ti),"_operation_offset_us")-
                    value(baseline_sequence.second.at(bi),"_operation_offset_us"));
            }
            // Duration orders callbacks within a lane, not the identity of
            // otherwise equivalent logical threads.
            score[aligned_duration_rank]=0.;
            const GroupRank rank{process_rank,trial.at("matches").items().empty()?0:role_rank,score,I(baseline_sequence.second.size()),-distance};
            // Preserve sequence rank, then native frame rank within each occurrence.
            if(repeated)for(const auto& detail:*array(get(trial,"candidates"))) {
                auto& top=ranked_windows[str(detail,"target_frame_key")];
                for(const auto& candidate:*array(get(detail,"candidates"))) {
                    top.emplace(rank,O{{"baseline_frame_key",candidate.at("baseline_frame_key")},
                        {"baseline_priority",candidate.at("baseline_priority")},{"score",candidate.at("score")}});
                    if(top.size()>5)top.erase(std::prev(top.end()));
                }
            }
            const bool better=!best_rank||rank>*best_rank,equal=best_rank&&rank==*best_rank;
            if(!better&&!equal)continue;
            if(better){equivalents=0;near_keys.clear();near_counts.clear();}
            ++equivalents;
            // Cross-thread near-frame diagnostics are meaningful for a single
            // requested frame. A multi-frame tie is a whole-assignment tie.
            if(requested.size()==1)for(const auto& match:*array(get(trial,"matches"))) {
                const auto name=str(match,"target_frame_key");
                near_counts[name]+=std::size_t(std::max<I>(1,int_at(match,"near_candidate_count").value_or(1)));
                auto& keys=near_keys[name];
                if(const auto* own=array(get(match,"near_candidate_frame_keys"))) {
                    for(const auto& candidate:*own)if(keys.size()<5)keys.push_back(candidate);
                }else if(keys.size()<5)keys.emplace_back(str(match,"baseline_frame_key"));
            }
            if(better){best_baseline=&baseline_sequence.second;best_stages=std::move(trial_stages);best_rank=rank;best=std::move(trial);best_truncated=trial_budget.omitted!=0;}
        }
        if(!best_rank) {
            const auto reason=occupied_sequence?"baseline_candidates_occupied":"compatible_thread_sequence_unavailable";
            for(const auto& name:requested) {
                candidates.emplace_back(O{{"target_frame_key",name},{"matching_route","blocked"},
                    {"route_reason",reason},{"candidates",A{}}});
                rejected.emplace_back(O{{"target_frame_key",name},{"reason",reason},{"candidates",A{}}});
            }
            continue;
        }
        publish(*best_baseline,best,best_stages);
        if(!truthy(&algorithm))algorithm=copy(get(best,"algorithm"));
        if(best_truncated)++budget.omitted;
        // A repeated operation can contribute candidates from several windows.
        // Detailed score components remain in the trial audit only.
        for(const auto& detail:*array(get(best,"candidates"))) {
            A shortlist;
            if(repeated) {
                for(auto& item:ranked_windows.at(str(detail,"target_frame_key")))shortlist.push_back(std::move(item.second));
            } else if(const auto* ranked=array(get(detail,"candidates")))for(const auto& candidate:*ranked)
                shortlist.emplace_back(O{{"baseline_frame_key",copy(get(candidate,"baseline_frame_key"))},
                    {"baseline_priority",copy(get(candidate,"baseline_priority"))},{"score",copy(get(candidate,"score"))}});
            candidates.emplace_back(O{{"target_frame_key",copy(get(detail,"target_frame_key"))},
                {"matching_route",copy(get(detail,"matching_route"))},{"route_reason",copy(get(detail,"route_reason"))},
                {"candidates",std::move(shortlist)}});
        }
        for(auto& match:std::get<A>(best["matches"].data)) {
            const auto name=str(match,"target_frame_key");
            if(equivalents>1) {
                match["thread_assignment_ambiguous"]=true;
                match["equivalent_thread_assignment_count"]=I(equivalents);
                if(requested.size()==1) {
                    match["quality"]="low";match["ambiguous"]=true;
                    match["near_candidate_count"]=I(near_counts[name]);
                    match["near_candidate_frame_keys"]=std::move(near_keys[name]);
                    const auto retained=array(get(match,"near_candidate_frame_keys"))->size();
                    match["near_candidates_omitted"]=I(near_counts[name]-retained);
                    match["near_candidates_truncated"]=near_counts[name]>retained;
                }
            }
            AuditCost cost;
            for(const auto& field:*object(&match))if(is_matching_audit_row_field(field.first)&&
                field.first!="target_frame_key"&&field.first!="baseline_frame_key")
                cost.add(audit_field_cost(field.first,audit_value_cost(field.second)));
            if(!budget.admit(cost,6)) {
                auto& fields=std::get<O>(match.data);
                for(auto it=fields.begin();it!=fields.end();) {
                    if(is_matching_audit_row_field(it->first)&&it->first!="target_frame_key"&&it->first!="baseline_frame_key")it=fields.erase(it);
                    else ++it;
                }
            }
            assigned.insert(str(match,"baseline_frame_key"));matches.push_back(std::move(match));
        }
        for(const auto& failure:*array(get(best,"unmatched_evidence"))) {
            rejected.emplace_back(O{
                {"target_frame_key",copy(get(failure,"target_frame_key"))},{"reason",copy(get(failure,"reason"))},
                {"candidates",A{}},{"truncated",true},{"candidate_count",copy(get(failure,"candidate_count"))},{"codrax_context",copy(get(failure,"codrax_context"))}});
            if(const auto* evidence=get(failure,"operation_behavior"))rejected.back()["operation_behavior"]=*evidence;
        }
    }
    algorithm["sequence_policy"]="logical-operation-process-thread/3-fixed-baseline";
    algorithm["target_sequence_count"]=I(targets.size());algorithm["baseline_sequence_count"]=I(baselines.size());
    return O{{"matches",std::move(matches)},{"candidates",std::move(candidates)},
        {"unmatched_evidence",std::move(rejected)},{"algorithm",std::move(algorithm)},
        {"target_frame_count",I(nt)},{"baseline_frame_count",I(nb)}};
}

using Function=facts::Function;
struct ThreadIndex {
    std::vector<const Function*> rows;
    std::vector<std::int64_t> identities;
    std::vector<std::size_t> labels;
    std::vector<std::string> names;
    std::map<std::string,std::size_t> roots;
    const std::string& name(std::size_t i) const {return names[labels[i]];}
};
ThreadIndex index_thread(const facts::Store& store,std::int64_t tid,const ControlView& control) {
    ThreadIndex index;
    const auto& calls=store.function_rows(tid);
    index.rows.reserve(calls.size());
    for(const auto& row:calls)index.rows.push_back(&row);
    const auto earlier=[](const auto* a,const auto* b){return a->start()<b->start();};
    if(!std::is_sorted(index.rows.begin(),index.rows.end(),earlier))
        std::stable_sort(index.rows.begin(),index.rows.end(),earlier);
    // Normalize a raw label once per thread. The dictionary borrows the
    // pinned Store only while building the index. Physical calls and root
    // counts remain distinct even when several labels share a template.
    std::unordered_map<std::string_view,std::size_t> labels;
    index.identities.reserve(calls.size());
    index.labels.reserve(calls.size());
    for(const auto* row:index.rows) {
        if((index.labels.size()&4095u)==0)check_cancelled(control);
        index.identities.push_back(std::int64_t(row-calls.data()));
        const auto [it,inserted]=labels.try_emplace(row->name(),index.names.size());
        if(inserted)index.names.push_back(canonical(row->name()));
        index.labels.push_back(it->second);
        if(row->parent<0)++index.roots[index.names[it->second]];
    }
    return index;
}
constexpr I burst_lookback_ns=500000000,burst_gap_ns=8000000;
constexpr std::size_t burst_name_limit=32,burst_frame_limit=6;
void attach_preceding_bursts(const std::vector<V*>& frames,const ThreadIndex& index,
    const std::map<const V*,I>& operation_starts,const ControlView& control) {
    std::vector<std::pair<I,I>> windows;
    std::set<std::string> frame_templates;
    for(const auto* frame:frames) {
        frame_templates.insert(str(*frame,"_frame_entry_template"));
        const auto bound=operation_starts.find(frame);
        if(bound==operation_starts.end())continue;
        const auto right=behavior_start(*frame).value();
        const auto left=std::max(bound->second,right-burst_lookback_ns);
        if(left>=right)continue;
        windows.emplace_back(left,right);
    }
    std::sort(windows.begin(),windows.end());
    std::size_t merged=0;
    for(const auto& window:windows) {
        if(merged&&window.first<=windows[merged-1].second)
            windows[merged-1].second=std::max(windows[merged-1].second,window.second);
        else windows[merged++]=window;
    }
    windows.resize(merged);
    const auto lower=[&](I stamp){return std::lower_bound(index.rows.begin(),index.rows.end(),stamp,
        [](const auto* row,I t){return row->start()<t;})-index.rows.begin();};
    std::vector<BehaviorBurst> bursts;
    for(const auto& [left,right]:windows) {
        const auto first=lower(left),last=lower(right);
        std::unordered_map<std::string_view,std::size_t> occurrence;
        const auto eligible=[&](std::size_t i) {
            const auto* row=index.rows[i];
            return row->closed&&!row->asynchronous&&row->end()>row->start()&&
                row->end()-row->start()<=burst_span_ns&&!index.name(i).empty()&&!frame_templates.count(index.name(i));
        };
        for(auto i=first;i<last;++i) {
            if(((i-first)&4095)==0)check_cancelled(control);
            if(eligible(i))++occurrence[index.name(i)];
        }
        std::set<std::string_view> names;
        I start=0,last_start=0,end=0;
        const auto flush=[&] {
            if(names.size()>=3) {
                std::vector<std::string_view> ranked(names.begin(),names.end());
                std::sort(ranked.begin(),ranked.end(),[&](const auto x,const auto y){
                    return std::make_pair(occurrence.at(x),x)<std::make_pair(occurrence.at(y),y);
                });
                if(ranked.size()>burst_name_limit)ranked.resize(burst_name_limit);
                std::sort(ranked.begin(),ranked.end());
                BehaviorBurst group{start,end,{}};
                for(const auto name:ranked)group.names.emplace_back(name);
                bursts.push_back(std::move(group));
            }
            names.clear();
        };
        for(auto i=first;i<last;++i) {
            if(((i-first)&4095)==0)check_cancelled(control);
            if(!eligible(i)||occurrence.at(index.name(i))>3)continue;
            const auto* row=index.rows[i];
            if(!names.empty()&&(row->start()-last_start>burst_gap_ns||row->end()-start>burst_span_ns))flush();
            if(names.empty()){start=row->start();end=row->end();}
            last_start=row->start();
            end=std::max(end,row->end());
            names.insert(index.name(i));
        }
        flush();
    }
    for(auto* frame:frames) {
        const auto bound=operation_starts.find(frame);
        if(bound==operation_starts.end())continue;
        const auto right=behavior_start(*frame).value();
        const auto left=std::max(bound->second,right-burst_lookback_ns);
        std::vector<const BehaviorBurst*> preceding;
        for(auto group=std::lower_bound(bursts.begin(),bursts.end(),left,
                [](const auto& item,I t){return item.start_ns<t;});group!=bursts.end()&&group->start_ns<right;++group)
            if(group->end_ns<=right)preceding.push_back(&*group);
        std::stable_sort(preceding.begin(),preceding.end(),[](const auto* x,const auto* y){
            return std::make_pair(x->names.size(),x->start_ns)>std::make_pair(y->names.size(),y->start_ns);
        });
        if(preceding.empty())continue;
        A evidence;
        for(std::size_t i=0;i<std::min(preceding.size(),burst_frame_limit);++i) {
            const auto& burst=*preceding[i];
            A names;
            for(const auto& name:burst.names)names.emplace_back(name);
            evidence.emplace_back(O{{"start_ns",burst.start_ns},{"end_ns",burst.end_ns},{"names",std::move(names)}});
        }
        (*frame)["_preceding_bursts"]=std::move(evidence);
    }
}
void enrich(std::vector<V*>& frames,const ThreadIndex& index,const ControlView& control,
            const std::map<const V*,I>* previous_gap_starts=nullptr) {
    std::stable_sort(frames.begin(),frames.end(),[](const auto* a,const auto* b){return value(*a,"_vnext_start_ns")<value(*b,"_vnext_start_ns");});std::vector<std::int64_t> starts;for(const auto* f:frames)starts.push_back(int_at(*f,"_vnext_start_ns").value_or(0));if(frames.empty())return;
    const auto lower=[&](std::int64_t stamp){return std::size_t(std::lower_bound(index.rows.begin(),index.rows.end(),stamp,[](const auto* r,auto t){return r->start()<t;})-index.rows.begin());};
    // Locate calls crossing either the ordinary or extended left boundary.
    std::vector<I> prefix_end;
    prefix_end.reserve(index.rows.size());
    I maximum=-1;
    for(std::size_t k=0;k<index.rows.size();++k) {
        if((k&4095u)==0)check_cancelled(control);
        const auto* row=index.rows[k];
        if(row->closed&&!row->asynchronous)maximum=std::max(maximum,row->end());
        prefix_end.push_back(maximum);
    }
    for(std::size_t frame=0;frame<frames.size();++frame) {
        auto& f=*frames[frame];
        const auto left=behavior_start(f).value_or(0),right=int_at(f,"_vnext_end_ns").value_or(0);
        const auto id=int_at(f,"_vnext_row_id").value_or(-1);
        const auto lo=lower(left),hi=lower(right);
        // Start order is stable across each name, so fold the inclusive
        // union directly without allocating a list of intervals per marker.
        struct Coverage { I end=-1,total=0,count=0; };
        std::map<std::string,Coverage> spans;
        for(auto i=lo;i<hi;++i) {
            const auto* row=index.rows[i];
            if(row->end()<=row->start()||index.identities[i]==id)continue;
            auto& span=spans[index.name(i)];
            const I stop=std::min(right,row->end());
            span.total+=std::max<I>(0,stop-std::max(row->start(),span.end));
            span.end=std::max(span.end,stop);
            ++span.count;
        }
        O behavior;
        for(const auto& [name,span]:spans)
            behavior[name]=O{{"count",span.count},{"duration_ms",double(span.total)/1000000.}};
        // Reuse the already accumulated marker map; no additional fact query.
        std::set<std::string> windows;bool first_layout=false,relayout=false,draw_window=false;
        for(const auto& marker:spans) {const auto begin=marker.first.find("VRI[");if(begin==std::string::npos)continue;
            const auto end=marker.first.find(']',begin+4);if(end==std::string::npos)continue;
            windows.insert(marker.first.substr(begin+4,end-begin-4));
            first_layout=first_layout||marker.first.find("first=true",end)!=std::string::npos;
            relayout=relayout||(marker.first.find("relayoutWindow",end)!=std::string::npos&&marker.first.find("first=false",end)!=std::string::npos);
            draw_window=draw_window||marker.first.find("draw",0)!=std::string::npos;
        }
        if(windows.size()==1&&(first_layout||relayout||draw_window)){f["_window_identity"]=*windows.begin();f["_window_phase"]=first_layout?"first_layout":relayout?"relayout":"redraw";}
        f["_behavior_profile"]=std::move(behavior);
        constexpr I ordinary_lookback_ns=200000000;
        const auto ordinary_start=std::max(left-ordinary_lookback_ns,frame>=3?std::min(left,starts[frame-3]):left-ordinary_lookback_ns);
        const auto ordinary_begin=lower(ordinary_start);
        auto context_start=ordinary_start;
        if(previous_gap_starts)if(const auto gap=previous_gap_starts->find(&f);
            gap!=previous_gap_starts->end()&&gap->second<ordinary_start) {
            context_start=gap->second;
        }
        if(jank_marker_window(str(f,"_frame_window_basis")))
            context_start=std::min(context_start,f.at("_frame_window_start_ns").integer());
        context_start=std::min(left,std::max(context_start,int_at(f,"_matching_operation_start_ns").value_or(context_start)));
        const auto begin=std::size_t(std::upper_bound(prefix_end.begin(),prefix_end.end(),context_start)-prefix_end.begin());
        std::map<std::string,std::pair<double,const Function*>> nearest;
        std::vector<std::string> insertion;
        const auto record=[&](std::size_t i) {
            const auto* row=index.rows[i];
            const auto& name=index.name(i);
            if(name.empty()||index.identities[i]==id)return;
            if(row->start()<std::max(ordinary_start,context_start)&&(row->end()<=context_start||row->end()<=row->start()||
                row->asynchronous||!row->closed))return;
            const double distance=double(left-std::max(row->start(),context_start))/1000.;
            if(const auto found=nearest.find(name);found==nearest.end()) {
                nearest.emplace(name,std::make_pair(distance,row));
                insertion.push_back(name);
            } else if(std::abs(distance)<std::abs(found->second.first))found->second={distance,row};
        };
        // Keep the usual point order in the bounded audit before appending new evidence.
        for(auto i=ordinary_begin;i<hi;++i)record(i);
        for(auto i=begin;i<ordinary_begin;++i) {
            if(((i-begin)&4095u)==0)check_cancelled(control);
            record(i);
        }
        A anchors;anchors.reserve(insertion.size());
        for(const auto& name:insertion) {
            const auto& p=nearest.at(name);
            const auto start=std::max(p.second->start(),context_start);
            A anchor{V(name),V(p.first),V(start),V(p.second->end()),V(p.second->start()>=left?"in_frame":"preceding")};
            if(p.second->closed&&!p.second->asynchronous&&p.second->end()<=left&&p.second->end()>start)
                anchor.emplace_back(p.second->end()-start);
            anchors.emplace_back(std::move(anchor));
        }
        f["_behavior_anchor_rows"]=std::move(anchors);
        if(previous_gap_starts)f["_local_context_start_ns"]=context_start;
        A events;
        for(auto i=lower(left-ordinary_lookback_ns);i<lo;++i)
            if(index.rows[i]->parent<0&&index.roots.at(index.name(i))==1&&
               index.name(i).rfind("serviceCreate:",0)!=0)
                events.emplace_back(A{V(index.name(i)),V(double(left-index.rows[i]->start())/1000.)});
        f["_event_anchors"]=std::move(events);
    }
}
struct MatchingDemand {
    std::vector<std::uint8_t> candidates;
    std::vector<std::size_t> display_only;
    std::map<std::tuple<std::size_t,std::uint8_t,I>,V> identities;
    std::set<std::pair<std::size_t,I>> threads;
};
MatchingDemand matching_demand(const SourceSet& sources,const ScopePlan& plan,
    const OperationBindings& operations,const ControlView& control,bool reverse) {
    MatchingDemand demand;if(!plan.frames)return demand;
    demand.candidates.resize(plan.frames->rows.size());
    const auto side=[&](std::size_t source){return first_string(sources.entries.at(source).descriptor,{"side","role"});};
    using Location=std::tuple<std::size_t,I,I,I>;std::set<Location> requested;
    for(const auto& scope:plan.scopes)if(scope.source_index<sources.entries.size()&&side(scope.source_index)==(reverse?"baseline":"target")&&
        observation_metric_kind(scope.observation,scope.purpose)=="jank") {
        requested.emplace(scope.source_index,scope.tid,scope.start_ns,scope.end_ns);
        for(const auto& frame:scope.frame_links)if(frame.tid==scope.tid)
            requested.emplace(scope.source_index,frame.tid,frame.start_ns,frame.end_ns);
    }
    const auto identity=[&](std::size_t i)->const V& {
        const auto& frame=plan.frames->rows[i];
        const auto op=operations.frame_operation_keys.at(i);
        const auto key=std::make_tuple(op,frame.frame_platform,frame.tid);auto found=demand.identities.find(key);
        if(found==demand.identities.end()) {
            const auto source=sources.acquire(frame.source_index);
            const auto* name=source.store?source.store->thread_name(frame.tid):nullptr;
            const auto* pid=source.store?source.store->process_id(frame.tid):nullptr;
            const auto process=pid&&source.store?copy(get(source.store->metadata.at("process_names"),std::to_string(*pid))):V();
            const auto thread_name=name&&*name!="<...>"?*name:std::string();
            found=demand.identities.emplace(key,O{{"thread_id",frame.tid},{"thread_name",thread_name},
                {"process_id",pid&&*pid>0?V(*pid):V()},
                {"process_name",process},
                {"thread_role",pid&&*pid>0?(frame.tid==*pid?"main":"worker"):"unknown"}}).first;
            const auto& record=operations.operations[op];
            const auto& owners=record.frame_owners;
            const auto owner=owners.find({frame.frame_platform,frame.tid});
            if(owner!=owners.end())found->second["_frame_application"]=owner->second.at("application");
            const auto alias=record.matching_aliases.find({frame.frame_platform,frame.tid});
            if(alias!=record.matching_aliases.end())found->second["_matching_application"]=alias->second;
            if(owner!=owners.end()) {
                const auto status=str(owner->second,"status");
                if(status=="ambiguous_suffix")found->second["_matching_owner_conflict"]=true;
                if(status=="unknown"&&alias==record.matching_aliases.end()) {
                    if(str(owner->second,"recorded_name").size()==facts::package_comm_length)
                        found->second["_matching_comm_ambiguous"]=true;
                    else found->second["_unresolved_producer"]=true;
                }
            }
        }
        return found->second;
    };
    using Role=std::pair<std::string,std::uint8_t>;
    std::map<Role,std::map<std::pair<std::size_t,I>,const V*>> roles;
    std::set<std::string> wanted_operations;
    std::set<std::tuple<std::size_t,I,std::uint8_t>> target_threads;
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        check_cancelled(control);const auto& frame=plan.frames->rows[i];
        if(!requested.count({frame.source_index,frame.tid,frame.start_ns,frame.end_ns}))continue;
        const auto operation=operations.match_key(i);if(operation.empty())continue;
        wanted_operations.insert(operation);roles[{operation,frame.frame_platform}][{frame.source_index,frame.tid}]=&identity(i);
        target_threads.emplace(frame.source_index,frame.tid,frame.frame_platform);
    }
    using BaselineRole=std::tuple<std::size_t,std::string,std::uint8_t,std::string>;
    std::map<BaselineRole,std::set<I>> baseline_threads;
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        check_cancelled(control);const auto& frame=plan.frames->rows[i];const auto operation=operations.match_key(i);
        if(side(frame.source_index)!=(reverse?"target":"baseline")||!wanted_operations.count(operation))continue;
        const auto wanted=roles.find({operation,frame.frame_platform});if(wanted==roles.end())continue;
        const auto& own=identity(i);
        if(!std::any_of(wanted->second.begin(),wanted->second.end(),[&](const auto& role){return matching_thread_compatible(*role.second,own);}))continue;
        baseline_threads[{frame.source_index,str(own,"thread_name"),frame.frame_platform,operation}].insert(frame.tid);
    }
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        check_cancelled(control);const auto& frame=plan.frames->rows[i];const auto operation=operations.match_key(i);
        if(!wanted_operations.count(operation))continue;
        if(side(frame.source_index)==(reverse?"baseline":"target")) {
            demand.candidates[i]=target_threads.count({frame.source_index,frame.tid,frame.frame_platform})!=0;
            if(!demand.candidates[i]) {
                const auto wanted=roles.find({operation,frame.frame_platform});
                if(wanted!=roles.end())for(const auto& [owner,thread]:wanted->second) {
                    if(owner.second!=frame.tid||int_at(*thread,"process_id")!=int_at(identity(i),"process_id"))continue;
                    demand.display_only.push_back(i);
                    break;
                }
            }
        }
        else {
            const auto found=baseline_threads.find({frame.source_index,str(identity(i),"thread_name"),frame.frame_platform,operation});
            demand.candidates[i]=found!=baseline_threads.end()&&found->second.count(frame.tid)!=0;
        }
        if(demand.candidates[i])demand.threads.emplace(frame.source_index,frame.tid);
    }
    return demand;
}

bool maybe_render_draw(std::string_view name) {
    constexpr std::string_view token="drawframe";
    // Necessary token only. The original regex still decides separators,
    // required whitespace and numeric boundaries. Non-ASCII stays conservative.
    return std::search(name.begin(),name.end(),token.begin(),token.end(),
        [](unsigned char c,char expected) {
            return c>=128||c==expected||(c>='A'&&c<='Z'&&c+('a'-'A')==expected);
        })!=name.end();
}

void attach_context_source(V& row,const SourceLease& source) {
    row["_vnext_source_id"]=first_string(source.descriptor,{"source_id","id"});
    if(source.store&&source.store->first>=0&&source.store->last>=source.store->first) {
        row["_matching_trace_start_ns"]=source.store->first;
        row["_matching_trace_end_ns"]=source.store->last<=std::numeric_limits<I>::max()-1000?source.store->last+1000:source.store->last;
    }
    for(const auto* name:{"test_case_execution_id","execution_id"})if(const auto* execution=get(source.descriptor,name)) {
        if(!scalar_key(execution).empty()){row["_matching_execution_id"]=*execution;break;}
    }
}
void attach_context_operation(V& row,const OperationRecord& operation) {
    row["_matching_operation_key"]=operation.match_identity;
    row["_matching_occurrence"]=scalar_key(get(operation.scope,"operation_index"));
    row["_matching_operation_bounds_trusted"]=str(operation.scope,"operation_window_basis")!="capture_envelope";
    if(operation.start_ns)row["_matching_operation_start_ns"]=*operation.start_ns;
    if(operation.end_ns)row["_matching_operation_end_ns"]=*operation.end_ns;
    for(const auto* name:{"test_case_execution_id","execution_id"})if(const auto* execution=get(operation.scope,name)) {
        if(!scalar_key(execution).empty()){row["_matching_execution_id"]=*execution;break;}
    }
}
V context_scope_seed(const SourceSet& sources,const ScopeDescriptor& scope,const FrameDirectory* frames,
        const OperationBindings& operations,std::optional<std::size_t> frame_index={}) {
    const auto source=sources.acquire(scope.source_index);
    V row=O{{"thread_id",scope.tid},{"_vnext_start_ns",scope.start_ns},{"_vnext_end_ns",scope.end_ns}};
    if(frames&&frame_index) {
        const auto& frame=frames->rows.at(*frame_index);
        row["_vnext_start_ns"]=frame.start_ns;row["_vnext_end_ns"]=frame.end_ns;
        const auto found=operations.frame_operation_keys.find(*frame_index);
        if(found!=operations.frame_operation_keys.end())attach_context_operation(row,operations.operations.at(found->second));
    }
    attach_context_source(row,source);return row;
}
V context_source_seed(const SourceSet& sources,std::size_t source_index,const OperationRecord* operation=nullptr) {
    V row=O{{"_matching_context_only_source",true}};
    const auto source=sources.acquire(source_index);attach_context_source(row,source);
    if(operation)attach_context_operation(row,*operation);
    return row;
}
V normalized_trace_context(V context,bool confirmed) {
    if(!context.null()) {
        if(!has(context,"baseline"))context["baseline"]=V();
        context["baseline_frame_confirmed"]=confirmed&&!context.at("baseline").null();
    }
    return context;
}
std::vector<V> prepare_frames(const SourceSet& sources,const ScopePlan& plan) {
    std::vector<V> result;if(!plan.frames)return result;result.reserve(plan.frames->rows.size());
    std::map<std::pair<std::size_t,std::string>,std::size_t> names;
    for(const auto& frame:plan.frames->rows){if(frame.source_index>=sources.entries.size())throw std::invalid_argument("frame source outside source set");const auto& source=sources.acquire(frame.source_index);std::string name="frame";if(source.store){const auto& calls=source.store->function_rows(frame.tid);if(frame.source_call>=0&&std::size_t(frame.source_call)<calls.size())name=calls[std::size_t(frame.source_call)].name();else for(const auto& call:calls)if(call.start()==frame.start_ns&&call.end()==frame.end_ns){name=call.name();break;}}++names[{frame.source_index,name}];result.emplace_back(O{{"trace_path_id",first_string(source.descriptor,{"source_id","id"})},{"function_name",name},{"_frame_entry_template",canonical(name)},{"thread_id",frame.tid},{"kernel_time",double(frame.start_ns)/1000.},{"function_cost",double(frame.end_ns-frame.start_ns)/1000000.},{"_vnext_start_ns",frame.start_ns},{"_vnext_end_ns",frame.end_ns},{"_vnext_vsync_id",frame.frame_identity},{"_vnext_row_id",frame.source_call},{"_vnext_source_id",first_string(source.descriptor,{"source_id","id"})},{"_frame_platform",name.find("ReceiveVsync")!=std::string::npos||name.find("OnVsyncEvent")!=std::string::npos?"harmony":"aosp"},{"_detection_state",frame.detection_state},{"_observed_jank",frame.detection_state==1}});attach_context_source(result.back(),source);}
    for(std::size_t i=0;i<result.size();++i) {
        const auto& physical=plan.frames->rows[i];
        if(physical.radar_observed)result[i]["_radar_observed"]=true;
        if(physical.frame_platform==2&&physical.radar_observed) {
            const auto& radar=plan.frames->harmony_windows[physical.source_index].at({physical.tid,physical.source_call});
            const auto start=std::min(physical.start_ns,radar.end_ns-radar.reported_ns);
            auto& frame=result[i];
            frame["_harmony_start_ns"]=start;
            frame["_frame_window_end_ns"]=radar.end_ns;
            frame["_frame_window_basis"]="harmony_radar_frame";
            frame["_matching_duration_ns"]=radar.end_ns-start;
            frame["_matching_severity_ns"]=radar.reported_ns;
            frame["function_cost"]=double(radar.end_ns-start)/1000000.;
            if(radar.render_tid>=0) {
                frame["_harmony_render_tid"]=radar.render_tid;
                frame["_rs_render_start_ns"]=radar.render_start_ns;
                frame["_rs_render_end_ns"]=radar.render_end_ns;
            }
        }
        if(physical.frame_platform!=1)continue;
        auto& frame=result[i];const auto window=plan.frames->aosp_windows.find(i);
        frame["_frame_window_basis"]="unavailable";
        frame["function_cost"]=0.; // No observed duration: neutral numeric input, never raw doFrame cost.
        if(window==plan.frames->aosp_windows.end()||window->second.start_ns<0)continue;
        frame["_frame_window_start_ns"]=window->second.start_ns;
        const I analysis_end=window->second.end_ns;
        frame["_frame_window_end_ns"]=analysis_end;
        frame["_frame_window_basis"]=aosp_frame_window_basis(window->second.basis);
        const auto duration=analysis_end-window->second.start_ns;
        frame["_matching_duration_ns"]=duration;
        frame["function_cost"]=double(duration)/1000000.;
    }
    for(std::size_t i=0;i<result.size();++i){const auto& frame=plan.frames->rows[i];auto& f=result[i];const auto name=str(f,"function_name");if(names.at({frame.source_index,name})>1)f["function_name"]=name+" @"+std::to_string(frame.tid)+":"+std::to_string(frame.start_ns);}
    return result;
}

void enrich_frames(std::vector<V>& result,const SourceSet& sources,const ScopePlan& plan,
    const OperationBindings& operations,const ControlView& control,double refresh_hz,
    const std::vector<std::uint8_t>& needed,bool operation_scoped) {
    std::map<std::pair<std::size_t,I>,std::vector<V*>> threads;
    for(std::size_t i=0;i<result.size();++i)if(needed[i]) {
        const auto& frame=plan.frames->rows[i];
        threads[{frame.source_index,frame.tid}].push_back(&result[i]);
    }
    // Include count-only frames when finding the actual preceding frame.
    using Lane=std::tuple<std::size_t,I,int>;
    std::map<Lane,std::vector<std::size_t>> lanes;
    for(std::size_t i=0;i<result.size();++i) {
        if((i&4095u)==0)check_cancelled(control);
        const auto& frame=plan.frames->rows[i];
        if(threads.count({frame.source_index,frame.tid}))
            lanes[{frame.source_index,frame.tid,frame.frame_platform}].push_back(i);
    }
    std::map<const V*,I> previous_gap_starts;
    for(auto& [lane,indices]:lanes) {
        check_cancelled(control);
        const auto& rows=plan.frames->rows;
        std::sort(indices.begin(),indices.end(),[&](auto a,auto b){return rows[a].start_ns<rows[b].start_ns;});
        std::optional<I> covered_end,previous_end;
        for(std::size_t first=0;first<indices.size();) {
            if((first&4095u)==0)check_cancelled(control);
            const auto left=rows[indices[first]].start_ns;
            auto next=first+1;
            while(next<indices.size()&&rows[indices[next]].start_ns==left)++next;
            if(covered_end&&left-*covered_end>200000000)for(auto j=first;j<next;++j) {
                const auto i=indices[j];
                if(!needed[i])continue;
                const auto binding=operations.frame_operation_keys.find(i);
                if(binding==operations.frame_operation_keys.end())continue;
                const auto start=operations.operations.at(binding->second).start_ns;
                const auto capture_start=int_at(result[i],"_matching_trace_start_ns");
                if(start&&capture_start)
                    previous_gap_starts.emplace(&result[i],std::max({*covered_end,*start,*capture_start}));
            }
            // Compare adjacent physical callbacks, including count-only frames.
            // Radar lookback and render extension are not callback end times.
            std::optional<I> current_end;
            for(auto j=first;j<next;++j) {
                const auto end=rows[indices[j]].end_ns;
                if(end<=left)continue;
                if(previous_end&&(end-*previous_end)*refresh_hz>2e9)
                    result[indices[j]]["_long_end_interval_ns"]=end-*previous_end;
                if(!current_end||end>*current_end)current_end=end;
                if(!covered_end||end>*covered_end)covered_end=end;
            }
            previous_end=current_end;
            first=next;
        }
    }
    std::map<const V*,I> operation_starts;
    if(operation_scoped)for(const auto& [index,operation]:operations.frame_operation_keys) {
        if(!needed[index])continue;
        const auto start=operations.operations.at(operation).start_ns;
        if(start)operation_starts.emplace(&result[index],*start);
    }
    std::optional<SubstageTimings> timing;
    if(performance_diagnostics_enabled()) {
        timing.emplace(control.execution_progress,"matching_features");
        timing->next("thread_features");
    }
    // Each frame belongs to one (source, tid). Keep the source pinned while
    // indexing its calls, and join before collecting cross-frame render links.
    std::vector<decltype(threads)::iterator> groups;
    for(auto it=threads.begin();it!=threads.end();++it)groups.push_back(it);
    std::vector<std::pair<std::size_t,std::size_t>> counts(timing?groups.size():0);
    auto worker_control=control;
    worker_control.execution_progress=nullptr;
    const auto prepare_group=[&](std::size_t i) {
        check_cancelled(control);
        auto& group=*groups[i];
        const auto& source=sources.acquire(group.first.first);
        if(!source.store)return;
        const auto thread=index_thread(*source.store,group.first.second,worker_control);
        if(timing)counts[i]={thread.rows.size(),thread.names.size()};
        enrich(group.second,thread,worker_control,&previous_gap_starts);
        if(!operation_starts.empty())attach_preceding_bursts(group.second,thread,operation_starts,worker_control);
        A templates;std::set<std::string> entries;
        for(const auto* frame:group.second)entries.insert(str(*frame,"_frame_entry_template"));
        for(const auto& name:entries)templates.emplace_back(name);
        for(auto* frame:group.second)(*frame)["_frame_entry_templates"]=templates;
    };
    if(sources.residency||control.workers==1) {
        for(std::size_t i=0;i<groups.size();++i)prepare_group(i);
    } else {
        for_finding_sources(groups.size(),control,
            [&](std::size_t i){return std::to_string(groups[i]->first.first);},prepare_group);
    }
    if(timing) {
        for(const auto& [calls,templates]:counts) {
            timing->functions+=calls;
            timing->frame_regex_calls+=templates;
        }
        timing->next("render_links");
    }
    static const std::regex draw("(?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)\\s+([0-9]+)\\b",std::regex::icase);
    std::map<std::pair<std::size_t,std::int64_t>,std::vector<std::pair<std::int64_t,const Function*>>> draws;
    std::deque<Function> owned_draws;
    std::map<const Function*,std::int64_t> draw_identities;
    // Mirror the consumers below: Harmony frames never request an AOSP render
    // link. Keep every thread in a required source, including unnamed workers.
    std::set<std::size_t> render_sources;
    for(std::size_t i=0;i<result.size();++i)
        if(needed[i]&&
           str(result[i],"_frame_platform")!="harmony")
            render_sources.insert(plan.frames->rows[i].source_index);
    std::size_t visited=0;
    for(std::size_t s=0;s<sources.entries.size();++s) {
        if(!render_sources.count(s))continue;
        check_cancelled(control);
        const auto source=sources.acquire(s);if(!source.store)continue;
        for(const auto& thread:source.store->function_threads())for(const auto& call:thread.second) {
            if((visited++&4095u)==0)check_cancelled(control);
            if(!maybe_render_draw(call.name()))continue;
            std::smatch match;if(!std::regex_search(call.name(),match,draw))continue;
            try {
                const auto identity=std::stoll(match[1].str());
                owned_draws.push_back(call);const auto* retained=&owned_draws.back();
                draw_identities.emplace(retained,std::int64_t(&call-thread.second.data()));
                draws[{s,identity}].push_back({thread.first,retained});
            } catch(const std::out_of_range&) {}
        }
    }
    struct RenderLink {std::size_t frame;std::int64_t tid;const Function* call;bool proven;};std::vector<RenderLink> links;std::map<std::tuple<std::size_t,std::int64_t,std::int64_t>,std::set<std::int64_t>> votes;
    for(std::size_t i=0;i<result.size();++i){auto& f=result[i];if(!needed[i]||str(f,"_frame_platform")=="harmony")continue;const auto& frame=plan.frames->rows[i];const auto store_lease=sources.acquire(frame.source_index);const auto* store=store_lease.store;if(!store)continue;const auto* pid=store->process_id(frame.tid);const auto found=draws.find({frame.source_index,frame.frame_identity});if(found==draws.end())continue;std::vector<std::pair<std::int64_t,const Function*>> candidates;for(const auto& p:found->second){const auto* other=store->process_id(p.first);if(pid&&other&&*pid!=*other)continue;if(p.second->end()>frame.start_ns&&p.second->start()<frame.end_ns+50000000)candidates.push_back(p);}if(candidates.size()!=1)continue;const auto& chosen=candidates.front();const auto* other=store->process_id(chosen.first);links.push_back({i,chosen.first,chosen.second,pid&&other&&*pid==*other});votes[{frame.source_index,frame.tid,chosen.first}].insert(frame.frame_identity);}
    std::vector<V> render_frames;std::vector<std::size_t> owners;render_frames.reserve(links.size());for(const auto& link:links){const auto& frame=plan.frames->rows[link.frame];if(!link.proven&&votes[{frame.source_index,frame.tid,link.tid}].size()<2)continue;render_frames.emplace_back(O{{"thread_id",link.tid},{"function_name",link.call->name()},{"kernel_time",double(link.call->start())/1000.},{"_vnext_start_ns",link.call->start()},{"_vnext_end_ns",link.call->end()},{"_vnext_row_id",draw_identities.at(link.call)}});owners.push_back(link.frame);result[link.frame]["render_frame"]=O{{"thread_id",link.tid},{"name",link.call->name()},{"start_ns",link.call->start()},{"end_ns",link.call->end()}};}
    threads.clear();
    for(std::size_t i=0;i<render_frames.size();++i)
        threads[{plan.frames->rows[owners[i]].source_index,int_at(render_frames[i],"thread_id").value_or(0)}].push_back(&render_frames[i]);
    for(auto& p:threads) {
        const auto source=sources.acquire(p.first.first);
        const auto thread=index_thread(*source.store,p.first.second,control);
        if(timing) {
            timing->functions+=thread.rows.size();
            timing->frame_regex_calls+=thread.names.size();
        }
        enrich(p.second,thread,control);
    }
    for(std::size_t i=0;i<render_frames.size();++i)for(const auto* field:{"behavior_profile","behavior_anchor_rows"})
        result[owners[i]][std::string("_render_")+field]=std::move(render_frames[i][std::string("_")+field]);
}
V provider_for(const V& input,const std::string& source_id,const std::string& side,const V& scope) {
    if(const auto* by_source=get(input,"events_by_source");by_source&&object(by_source))return copy(get(*by_source,source_id));
    const auto* provider=get(input,"provider_events");if(!provider)return V::array();if(object(provider))return copy(get(*provider,source_id));A result;
    if(const auto* rows=array(provider)){for(const auto& row:*rows){if(truthy(get(row,"_unresolved_source"))||(has(row,"source_id")&&str(row,"source_id")!=source_id)||str(row,"side")!=side)continue;
        const auto mismatch=[&](std::initializer_list<const char*> scope_fields,std::initializer_list<const char*> event_fields){const auto expected=first_string(scope,scope_fields),actual=first_string(row,event_fields);return !expected.empty()&&!actual.empty()&&expected!=actual;};
        if(mismatch({"test_case","test_case_name","test_scene_name"},{"test_case_name"})||mismatch({"test_case_execution_id","execution","execution_id","test_case_id","test_scene_trial_id","trial_id"},{"test_case_execution_id"})||mismatch({"operation_ordinal","operation_index"},{"operation_ordinal","operation_index"}))continue;
        const auto expected=normalized_operation_name(first_string(scope,{"operation","operation_name","atom_scene_operation"}));
        const auto actual=normalized_operation_name(str(row,"operation_name"));
        if(!expected.empty()&&!actual.empty()&&expected!=actual)continue;
        result.push_back(row);
    }}
    return result;
}
A observed_events(const V& source_events,const facts::Store& store,const std::string& app,const std::set<std::int64_t>& frame_threads,double origin,bool operation,const A* extracted=nullptr,bool retain_markers=false) {
    A events;if(const auto* rows=array(&source_events))for(const auto& row:*rows){auto kind=first_string(row,{"event_type","type","status"});if(kind=="lifecycle"||kind=="interaction"||kind=="input")kind=first_string(row,{"status","type"});if(kind!="click"&&kind!="swipe"&&kind!="gesture"&&kind!="bind"&&kind!="start"&&kind!="resume"&&kind!="pause"&&kind!="stop"&&kind!="navigation"&&kind!="window_focus")continue;const auto t=num_at(row,"event_start_time_us").value_or(value(row,"timestamp",std::numeric_limits<double>::quiet_NaN()));if(!std::isfinite(t)||str(row,"thread_name")!=app)continue;events.emplace_back(O{{"kind",kind},{"timestamp",t-(operation?origin:0.)},{"meaning",first_string(row,{"semantic_identity","activity_name","component_name"})}});}
    const auto interaction=[](const std::string& kind){return kind=="click"||kind=="swipe"||kind=="gesture";};
    std::int64_t event_owner_tid=0;bool explicit_channel=false;
    const auto append_extracted=[&](const std::string& kind,double stamp,const std::string& meaning=std::string(),const std::string& marker=std::string()){for(const auto& previous:events)if(((interaction(kind)&&interaction(str(previous,"kind")))||kind==str(previous,"kind"))&&str(previous,"meaning")==meaning&&std::abs(value(previous,"timestamp")-stamp)<=1000.)return;events.emplace_back(O{{"kind",kind},{"timestamp",stamp},{"meaning",meaning},{"owner_tid",event_owner_tid},{"owner_pid",store.process_id(event_owner_tid)?V(*store.process_id(event_owner_tid)):V()},{"recipient_basis",explicit_channel?"explicit_app_channel":"participant_process"}});if(retain_markers&&!marker.empty()&&!interaction(kind))events.back()["trace_point"]=marker;
        if(interaction(kind)&&!marker.empty())events.back()["touch_label"]=marker;};
    if(extracted) {
        for(const auto& event:*extracted)append_extracted(str(event,"kind"),value(event,"timestamp"));
        std::stable_sort(events.begin(),events.end(),[](const V& a,const V& b){return value(a,"timestamp")<value(b,"timestamp");});
        return events;
    }
    std::set<std::int64_t> selected=frame_threads,participant_processes;
    for(const auto tid:frame_threads)if(const auto* pid=store.process_id(tid))participant_processes.insert(*pid);
    bool app_recipient=false;
    for(const auto& p:store.thread_names())if(facts::same_application(p.second,app)) {
        const auto* pid=store.process_id(p.first);
        if(frame_threads.count(p.first)||(pid&&participant_processes.count(*pid))){selected.insert(p.first);app_recipient=true;}
    }
    // Provider app events and dispatcher channels cannot calibrate an unrelated
    // process such as SystemUI's splash worker.
    if(!app_recipient)events.clear();
    static const std::regex lifecycle("^Activity(Start|Resume|Pause|Pasue|Stop)$",std::regex::icase),action("ACTION_(DOWN|MOVE|UP|CANCEL)",std::regex::icase);
    for(const auto tid:selected) {
        event_owner_tid=tid;
        int moves=-1;
        // Never join Android/OH streams, different threads or pointer IDs.
        struct Contact {
            std::optional<std::pair<double,double>> start;
            bool moves=false,displaced=false,complete=true;
        };
        std::map<std::string,Contact> contacts;
        for(const auto& call:store.function_rows(tid)) {
            std::string kind,touch_label;std::smatch match;
            if(std::regex_match(call.name(),match,lifecycle)) {
                kind=match[1].str();std::transform(kind.begin(),kind.end(),kind.begin(),[](unsigned char c){return char(std::tolower(c));});
                if(kind=="pasue")kind="pause";
            } else if(call.name()=="bindApplication")kind="bind";
            else if(std::regex_search(call.name(),match,action)) {
                auto act=match[1].str();std::transform(act.begin(),act.end(),act.begin(),[](unsigned char c){return char(std::toupper(c));});
                if(act=="DOWN")moves=0;else if(act=="MOVE"&&moves>=0)++moves;
                else if(act=="CANCEL")moves=-1;else if(act=="UP"&&moves>=0){kind=moves?"swipe":"click";moves=-1;}
            } else if(call.closed&&!call.asynchronous&&call.start()>=0&&call.end()>=call.start()) {
                static const std::string virtual_ability_prefix="H:virtual ";
                // Native Harmony captures can carry the full C++ signature.
                // Normalize the qualifier only for the operation event query.
                const auto marker=retain_markers&&call.name().rfind(virtual_ability_prefix,0)==0?
                    oh_frame_events::parse("H:"+call.name().substr(virtual_ability_prefix.size())):
                    oh_frame_events::parse(call.name());
                kind=marker.phase;
                using Touch=oh_frame_events::Touch;
                if(marker.touch==Touch::cancel)contacts.erase(marker.pointer);
                else if(marker.touch!=Touch::none) {
                    // MOVE can be delivered repeatedly at the same location.
                    // Report net displacement, never infer a recognized swipe.
                    const auto point=oh_frame_events::coordinates(call.name());
                    if(marker.touch==Touch::down)contacts[marker.pointer]=Contact{point};
                    else if(auto found=contacts.find(marker.pointer);found!=contacts.end()) {
                        auto& track=found->second;
                        track.complete&=point.has_value();
                        track.displaced|=point!=track.start;
                        if(marker.touch==Touch::move)track.moves=true;
                        else if(marker.touch==Touch::up) {
                            kind=track.moves?"swipe":"click";
                            if(track.start&&track.complete) {
                                const double dx=point->first-track.start->first,dy=point->second-track.start->second;
                                touch_label="DispatchTouchEvent:";
                                if(!dx&&!dy)touch_label+=track.displaced?"return":"stationary";
                                else if(std::abs(dx)>std::abs(dy))touch_label+=dx>0?"right":"left";
                                else touch_label+=dy>0?"down":"up";
                            }
                            contacts.erase(found);
                        }
                    }
                }
            }
            if(!kind.empty())append_extracted(kind,double(call.start())/1000.-(operation?origin:0.),{},
                interaction(kind)?touch_label:call.name());
            else if(call.closed&&!call.asynchronous) {
                if(call.name()=="MSG_WINDOW_FOCUS_CHANGED"||call.name()=="MSG_DISPATCH_APP_VISIBILITY")
                    append_extracted("navigation",double(call.start())/1000.-(operation?origin:0.),call.name());
                else if(call.name().rfind("serviceCreate:",0)==0) {
                    // Keep the app-owned component for asynchronous context.
                    const auto field=[&](const std::string& name) {
                        const auto begin=call.name().find(name+"=");
                        if(begin==std::string::npos)return std::string();
                        const auto start=begin+name.size()+1;
                        return call.name().substr(start,call.name().find_first_of(" }",start)-start);
                    };
                    const auto component=field("className"),package=field("packageName");
                    if(!package.empty()&&component.rfind(package+".",0)==0)
                        append_extracted("navigation",double(call.start())/1000.-(operation?origin:0.),"serviceCreate:"+component);
                }
            }
        }
    }
    static const std::regex publish("^publishMotionEvent\\(inputChannel=(.*?),\\s*action=([0-9]+)\\)",std::regex::icase);
    struct Motion {double stamp;std::int64_t tid;std::string channel;int action;};std::vector<Motion> numeric;
    std::string app_lower=app;std::transform(app_lower.begin(),app_lower.end(),app_lower.begin(),[](unsigned char c){return char(std::tolower(c));});
    for(const auto& thread:store.function_threads()){const auto* name=store.thread_name(thread.first);if(!name||name->find("InputDispatcher")==std::string::npos)continue;for(const auto& call:thread.second){std::smatch match;if(!std::regex_search(call.name(),match,publish))continue;auto channel=match[1].str();auto lower=channel;std::transform(lower.begin(),lower.end(),lower.begin(),[](unsigned char c){return char(std::tolower(c));});if(!app_recipient||lower.find(app_lower)==std::string::npos)continue;try{numeric.push_back({double(call.start())/1000.-(operation?origin:0.),thread.first,channel,std::stoi(match[2].str())});}catch(const std::out_of_range&){}}}
    std::sort(numeric.begin(),numeric.end(),[](const auto& x,const auto& y){return std::tie(x.stamp,x.tid,x.channel,x.action)<std::tie(y.stamp,y.tid,y.channel,y.action);});std::map<std::pair<std::int64_t,std::string>,int> gestures;
    for(const auto& m:numeric){explicit_channel=true;event_owner_tid=m.tid;const auto id=std::make_pair(m.tid,m.channel);if(m.action==0)gestures[id]=0;else if(m.action==2&&gestures.count(id))++gestures[id];else if(m.action==1||m.action==3){const auto previous=gestures.find(id);if(previous==gestures.end())continue;if(m.action==1)append_extracted(previous->second?"gesture":"click",m.stamp);gestures.erase(previous);}}
    std::stable_sort(events.begin(),events.end(),[](const V& a,const V& b){return value(a,"timestamp")<value(b,"timestamp");});
    return events;
}
void annotate_events(A& frames,const V& source_events,const facts::Store& store,const std::string& app,
        const std::set<std::int64_t>& frame_threads,double origin,bool operation,
        const FrameDirectory::HarmonyAnimations& animations) {
    auto events=observed_events(source_events,store,app,frame_threads,origin,operation);
    // Split before duplicate detection, ordinal counting and ordered pairing.
    // A service must not hide a simultaneous focus/input event or cut a segment.
    std::vector<std::pair<double,std::string>> services;
    events.erase(std::remove_if(events.begin(),events.end(),[&](const V& event) {
        const auto meaning=str(event,"meaning");
        if(meaning.rfind("serviceCreate:",0)!=0)return false;
        services.emplace_back(value(event,"timestamp"),meaning);
        return true;
    }),events.end());
    if(!services.empty())for(auto& frame:frames) {
        const double stamp=value(frame,"kernel_time");
        auto nearest=std::lower_bound(services.begin(),services.end(),stamp,
            [](const auto& event,double t){return event.first<t;});
        if(nearest!=services.begin()&&(nearest==services.end()||
            stamp-std::prev(nearest)->first<=nearest->first-stamp))--nearest;
        frame["_service_context"]=O{{"meaning",nearest->second},{"offset_us",stamp-nearest->first}};
    }
    if(operation&&!frames.empty()&&frame_threads.size()==1&&
       str(store.metadata.at("trace_integrity"),"status")!="loss_observed") {
        const auto tid=*frame_threads.begin();
        const auto& calls=store.function_rows(tid);
        const auto duration=value(frames.front(),"_matching_operation_duration_us");
        const auto start=I(std::llround(origin*1000.));
        const bool harmony=str(frames.front(),"_frame_platform")=="harmony";
        A marks;
        std::string resumed;
        auto it=std::lower_bound(calls.begin(),calls.end(),start,[](const auto& f,I t){return f.start()<t;});
        for(;it!=calls.end()&&it->start()-start<duration*1000.;++it) {
            if(!it->closed||it->asynchronous)continue;
            std::string_view raw=it->name();
            if(raw.substr(0,2)=="H:") {
                if(!harmony)continue;
                raw.remove_prefix(2);
            }
            if(harmony) {
                if(raw.find("JsUIAbility::On")==raw.npos&&raw.find("onPage")!=0)continue;
            } else if(raw.find("perform")!=0&&raw.find("MSG_WINDOW_FOCUS_CHANGED")!=0&&
                      raw.find("onWindowFocusChanged")!=0&&raw.find("windowFocusChanged")!=0&&
                      raw.find(" visibilityChanged oldVisibility=")==raw.npos)continue;
            timeline::Point point{it->start(),tid,it->pid,it->line,it->end(),{},{},{}};
            if(!timeline::describe(point,it->name()))continue;
            const auto name=timeline::phase_identity(point,resumed);
            if(name.empty())continue;
            marks.emplace_back(O{{"us",(it->start()-start)/1000},{"key",name}});
        }
        if(!marks.empty())frames.front()["_phase_callbacks"]=std::move(marks);
    }
    const auto interaction=[](const std::string& kind){return kind=="click"||kind=="swipe"||kind=="gesture";};
    std::map<double,std::size_t> duplicates;for(const auto& e:events)++duplicates[value(e,"timestamp")];std::map<std::string,int> ordinal;A annotated;for(auto& e:events){const auto kind=str(e,"kind");e["ordinal"]=++ordinal[kind];annotated.push_back(e);}
    std::map<double,std::size_t> input_duplicates,lifecycle_duplicates;for(const auto& e:events)++(interaction(str(e,"kind"))?input_duplicates:lifecycle_duplicates)[value(e,"timestamp")];
    const bool ambiguous_input=std::any_of(input_duplicates.begin(),input_duplicates.end(),[](const auto& p){return p.second>1;});
    // Keep both endpoints on the same event clock as input/lifecycle. Use the
    // owning UI thread or the RS process, never the opposite side's interval.
    struct EventPosition {std::string identity;double stamp,first;bool unique;};
    std::vector<EventPosition> key_events;
    const bool priority=!frames.empty()&&truthy(get(frames.front(),"_event_priority_matching"));
    std::vector<double> starts;
    if(priority||(!ambiguous_input&&!input_duplicates.empty())) {
        starts.reserve(frames.size());
        for(const auto& frame:frames)starts.push_back(value(frame,"kernel_time"));
        std::sort(starts.begin(),starts.end());
    }
    const auto add_event=[&](const std::string& identity,double stamp) {
        const auto first=std::upper_bound(starts.begin(),starts.end(),stamp);
        const auto time=first==starts.end()?std::numeric_limits<double>::infinity():*first;
        const bool unique=first!=starts.end()&&std::upper_bound(first,starts.end(),*first)-first==1;
        key_events.push_back({identity,stamp,time,unique});
    };
    if(!frames.empty()&&str(frames.front(),"_frame_platform")=="harmony"&&!animations.intervals.empty()) {
        const auto tid=*frame_threads.begin();
        const auto* pid=store.process_id(tid);
        const bool rs=pid&&perfsage::unit::render_service_name(store.thread_name(*pid));
        using Span=FrameDirectory::HarmonyAnimation;
        std::map<std::string,std::vector<const Span*>> scenes;
        const auto duration=num_at(frames.front(),"_matching_operation_duration_us");
        for(const auto& span:animations.intervals) {
            if(span.rs!=rs||!pid||span.pid!=*pid||(!rs&&span.tid!=tid))continue;
            if(operation&&(span.end/1000.<=origin||(duration&&span.start/1000.>=origin+*duration)))continue;
            // The OH uniqueId identifies one capture only. Preserve simultaneous
            // scenes as distinct keys even if their timestamps coincide.
            const auto identity=V(A{rs?"rs":"ui",span.scene,span.bundle,span.page,span.type}).json();
            scenes[identity].push_back(&span);
        }
        for(auto& [identity,spans]:scenes) {
            std::sort(spans.begin(),spans.end(),[](auto* x,auto* y){return std::tie(x->start,x->end)<std::tie(y->start,y->end);});
            for(std::size_t i=0;i<spans.size();++i) {
                const auto& span=*spans[i];
                if(priority) {
                    for(bool begin:{true,false}) {
                        const auto stamp=double(begin?span.start:span.end)/1000.-(operation?origin:0.);
                        const std::string edge=begin?"animation_start":"animation_end";
                        add_event(V(A{edge+identity,I(i+1),edge+":"+span.scene}).json(),stamp);
                    }
                } else {
                    for(auto& frame:frames) {
                        const auto t=int_at(frame,"_vnext_start_ns").value_or(0);
                        if(t<span.start||t>=span.end)continue;
                        if(!get(frame,"_animation_context"))frame["_animation_context"]=A{};
                        std::get<A>(frame["_animation_context"].data).emplace_back(O{
                            {"identity",A{span.scene,span.bundle,span.page,span.type}},{"ordinal",I(i)},
                            {"phase",double(t-span.start)/double(span.end-span.start)}});
                    }
                }
            }
        }
    }
    if(priority) {
        for(const auto& event:annotated) {
            const auto stamp=value(event,"timestamp");if(duplicates[stamp]!=1)continue;
            add_event(V(A{str(event,"kind"),copy(get(event,"ordinal")),str(event,"meaning")}).json(),stamp);
        }
        for(auto& frame:frames) {
            const auto stamp=value(frame,"kernel_time");A positions;
            const EventPosition *far_before=nullptr,*far_after=nullptr;
            for(const auto& event:key_events) {
                const bool first=event.unique&&stamp==event.first;const auto offset=stamp-event.stamp;
                if(!first&&std::abs(offset)>1000000.) {
                    if(offset>=0&&(!far_before||event.stamp>far_before->stamp))far_before=&event;
                    if(offset<0&&(!far_after||event.stamp<far_after->stamp))far_after=&event;
                    continue;
                }
                positions.emplace_back(O{{"identity",event.identity},{"offset_us",offset},{"first_after",first}});
            }
            // Bounded extension of existing annotations: at most two distant
            // neighbors, not every event for every frame. No additional scan.
            for(const auto* event:{far_before,far_after})if(event)
                positions.emplace_back(O{{"identity",event->identity},{"offset_us",stamp-event->stamp},{"first_after",false}});
            frame["_key_event_positions"]=std::move(positions);
        }
    }
    std::map<std::string,int> semantic_ordinals;A semantic;for(const auto& e:annotated)if(!str(e,"meaning").empty()&&duplicates[value(e,"timestamp")]==1){const auto kind=str(e,"kind"),meaning=str(e,"meaning");semantic.emplace_back(O{{"identity",A{kind,meaning,++semantic_ordinals[kind+"\n"+meaning]}},{"offset_us",operation?value(e,"timestamp"):value(e,"timestamp")-origin}});}
    for(auto& f:frames){const auto stamp=value(f,"kernel_time");const V* input=nullptr,*phase=nullptr;for(const auto& e:annotated){const auto t=value(e,"timestamp");const auto kind=str(e,"kind");if((kind=="click"||kind=="swipe"||kind=="gesture")&&t<stamp)input=&e;if((kind=="bind"||kind=="start"||kind=="resume"||kind=="pause"||kind=="stop")&&t<=stamp)phase=&e;}
        if(input&&!ambiguous_input){
            // Count starts strictly between the input and this callback without
            // rescanning the complete capture for every frame in the operation.
            const auto at=value(*input,"timestamp");
            const auto first=std::upper_bound(starts.begin(),starts.end(),at);
            const auto frame_gap=std::lower_bound(first,starts.end(),stamp)-first;
            f["_interaction_v2"]=O{{"anchor",A{str(*input,"kind"),copy(get(*input,"ordinal"))}},{"offset_us",stamp-at},{"frame_gap",I(frame_gap)}};
            if(const auto* label=get(*input,"touch_label"))f["_interaction_v2"]["touch_label"]=*label;
        }if(phase&&lifecycle_duplicates[value(*phase,"timestamp")]==1){f["_lifecycle_anchor"]=A{str(*phase,"kind"),copy(get(*phase,"ordinal"))};f["_lifecycle_offset_us"]=stamp-value(*phase,"timestamp");if(!str(*phase,"meaning").empty())f["_lifecycle_semantic_identity"]=str(*phase,"meaning");}A active;std::map<std::string,V> latest;for(const auto& e:semantic)if(value(e,"offset_us")<=value(f,"_operation_offset_us")){const auto* id=array(get(e,"identity"));latest[string(&(*id)[0])+"\n"+string(&(*id)[1])]=e;}for(const auto& p:latest)active.push_back(p.second);std::stable_sort(active.begin(),active.end(),[](const V& x,const V& y){return value(x,"offset_us")<value(y,"offset_us");});if(active.size()>16)active.erase(active.begin(),active.end()-16);f["_semantic_events"]=std::move(active);}
}
}

// Summary-only. Observe the same operation window while walking behavior markers.
// Keep these system callbacks out of the application frame directory and alignment.
struct StartupWindow {
    const facts::Function* frame=nullptr;
    const facts::Function* surface=nullptr;
    std::string package;
    I frame_id=0;
    O phases;
    bool ambiguous=false;

    void observe(const facts::Function& call,I end) {
        if(!call.closed||call.asynchronous||call.start()>=call.end()||call.end()>end)return;
        const auto name=aosp::name(call.name());
        if(name.find("doFrame")!=std::string_view::npos) {
            static const std::regex marker(aosp::do_frame_pattern,std::regex::icase);
            std::match_results<std::string_view::const_iterator> match;
            if(std::regex_search(name.begin(),name.end(),match,marker)) {
                const auto* first=name.data()+match.position(1);
                const auto parsed=std::from_chars(first,first+match.length(1),frame_id);
                frame=parsed.ec==std::errc{}?&call:nullptr;
                return;
            }
        }
        if(!frame||frame->tid!=call.tid||call.start()>=frame->end()||call.end()>frame->end())return;
        constexpr std::string_view prefix="DrawFrames setSurfaceName Splash Screen ";
        if(aosp::prefix(name,prefix)) {
            const auto app=name.substr(prefix.size());
            if(!surface){package=app;surface=&call;}
            else if(package!=app||surface->tid!=call.tid)ambiguous=true;
            return;
        }
        if(!aosp::prefix(name,"VRI["))return;
        const auto split=name.find("]-relayoutWindow#");
        if(split==std::string_view::npos||split<=4)return;
        const bool first=name.find("first=true",split)!=std::string_view::npos;
        if(!first&&(name.find("first=false",split)==std::string_view::npos||
                    name.find("vis=true",split)==std::string_view::npos))return;
        const auto phase=first?"first_layout":"visibility_change";
        if(phases.count(phase)){ambiguous=true;return;}
        phases.emplace(phase,O{{"thread_id",call.tid},{"frame_id",frame_id},{"start_ns",frame->start()},
            {"end_ns",frame->end()},{"line",frame->line},{"update_line",call.line},
            {"timestamp_ns",call.start()},{"window",std::string(name.substr(4,split-4))},
            {"trace_point",std::string(name)}});
    }
};

A single_drawing_stages(const A& callbacks,I duration_us,const ControlView& control) {
    A spans;
    if(!callbacks.empty())for(const auto& s:drawing_stages(callbacks,0,duration_us,true,control))
        spans.emplace_back(A{s.begin,s.end,s.level,0,false});
    return spans;
}

V operation_behavior(const facts::Store& store,const std::string& platform,I start,I end,
                     const ControlView& control) {
    const bool guest=platform=="guest";
    const auto& lifetimes=store.metadata.at("thread_lifecycles");
    const auto& process_names=store.metadata.at("process_names");
    const auto first_in=[&](const auto& calls) {
        return std::lower_bound(calls.begin(),calls.end(),start,
            [](const auto& call,I time){return call.start()<time;});
    };
    static const std::regex activity(R"(^(activity(Start|Resume|Pause|Pasue|Stop)|perform(Start|Resume|Pause|Stop):([^ ]+))$)",std::regex::icase);
    static const std::regex ability(R"((?:^|\s|:)JsUIAbility::On(Start|Foreground|Background|Stop|SceneCreated|SceneDestroyed)\b)");
    static const std::regex stage(R"((?:^|[^\w])(onWindowStageCreate|onWindowStageWillDestroy|onWindowStageDestroy)\b)");
    static const std::regex dispatch(R"(^publishMotionEvent\(inputChannel=(.*?),\s*action=([0-3])\))");
    static const std::regex channel_package(R"(([a-zA-Z][\w]*(?:\.[\w]+)+)/([\w.$]+))");
    static const std::regex action(R"(\bACTION_(DOWN|MOVE|UP|CANCEL)\b)");
    static const std::regex page(R"((NavDestination(?:Change|OnShown|OnHidden)|loadContent)(?:[: ]+([^ ,|]+))?)");
    static const std::regex focus(R"((?:windowFocusChanged|onWindowFocusChanged|MSG_WINDOW_FOCUS_CHANGED)(?:[: =]+(true|false|0|1)\b)?)",std::regex::icase);
    static const std::regex gesture(R"((ClickGesture|PanGesture)::(?:OnAction|SendCallbackMsg)(?:\b|\())");
    static const std::regex pointer(R"(\b(?:pointerId|pointer_id|windowId|window_id)[:= ]+([0-9]+))");
    static const std::regex host_launch(R"(\[Window\]startSceneFromIcon bundleName:\s*([\w.]+))");
    std::map<std::string,const facts::Function*> packages;
    std::multimap<I,std::string_view> callers;
    const bool oh=platform=="harmony"||platform=="openharmony";
    for(const auto& thread:store.function_threads()) {
        check_cancelled(control);
        for(auto it=first_in(thread.second);it!=thread.second.end()&&it->start()<end;++it) {
            if(!oh&&it->asynchronous&&!it->name().empty()&&it->name().front()=='B'){
                std::int64_t subject=0;
                const auto caller=facts::broadcast_process(it->name(),subject);
                if(!caller.empty()&&subject!=it->pid)callers.emplace(subject,caller);
            }
            const auto package=oh?facts::icon_package(it->name()):facts::launch_package(it->name());
            if(!package.empty())packages.emplace(std::string(package),&*it);
        }
    }
    const auto ref=[](const facts::Function& call) {
        return O{{"trace_point",call.name()},{"timestamp_ns",call.start()},{"end_ns",call.end()},
            {"line",call.line},{"end_line",call.end_line},{"thread_id",call.tid},{"marker_pid",call.pid}};
    };
    facts::PackageIndex package_index;
    for(const auto& item:packages)package_index.add(item.first);
    struct Owner {std::string app,comm;I pid;const facts::Function* package_marker;};
    std::map<I,Owner> owners;
    for(const auto& [tid,comm]:store.thread_names()) {
        const auto* pid=store.process_id(tid);
        if(!pid||*pid!=tid||comm.empty())continue;
        auto name=str(process_names,std::to_string(tid));
        if(name.empty())name=comm;
        if(facts::private_comm(name)){
            facts::PackageIndex witnesses;
            for(const auto& item:packages)witnesses.witness(name,item.first);
            const auto range=callers.equal_range(tid);
            for(auto it=range.first;it!=range.second;++it)witnesses.witness(name,it->second);
            const auto resolved=witnesses.resolve(name);
            if(resolved==name)continue;
            name=resolved;
        }else name=package_index.resolve(name);
        if(name.empty())continue;
        const auto found=packages.find(name);
        const auto* witness=found==packages.end()?nullptr:found->second;
        owners.emplace(tid,Owner{name,comm,tid,witness});
    }
    struct Signal {const facts::Function* call;std::string app,layer,category,phase,kind,object,stream;
                   I pid;bool activation;};
    std::vector<Signal> signals;
    const auto classify=[&](const facts::Function* it,const auto owner) {
        const auto tid=it->tid;
        const auto& name=it->name();
        if(name.empty())return;
        std::smatch m,component;
        if(guest&&name.find("startSceneFromIcon")!=std::string::npos&&std::regex_search(name,m,host_launch)) {
            signals.push_back({it,m[1].str(),"host","window","request","launch_from_icon",{}, {},0,false});
            return;
        }
        if(name.rfind("publishMotionEvent",0)==0&&std::regex_search(name,m,dispatch)&&
                std::regex_search(m[1].first,m[1].second,component,channel_package)) {
            const auto app=component[1].str();
            signals.push_back({it,app,guest?"guest":"android","input","dispatch",
                std::string(1,"DUMC"[m[2].str()[0]-'0']),component[2].str(),m[1].str(),0,false});
            return;
        }
        if(owner==owners.end()||tid!=owner->second.pid)return;
        const bool harmony=name.rfind("H:",0)==0;
        const std::string layer=harmony?(guest?"host":"harmony"):(guest?"guest":"android");
        if(!harmony&&(platform=="harmony"||platform=="openharmony"))return;
        const auto& app=owner->second.app;
        const auto append=[&](std::string category,std::string phase,std::string kind,
                              std::string object={},bool activation=false,std::string stream={}) {
            signals.push_back({it,app,layer,std::move(category),std::move(phase),std::move(kind),
                std::move(object),std::move(stream),owner->second.pid,activation});
        };
        if(!harmony&&(name.rfind("activity",0)==0||name.rfind("perform",0)==0||
                name.rfind("Activity",0)==0)&&std::regex_match(name,m,activity)) {
            auto kind=(m[2].matched?m[2]:m[3]).str();
            std::transform(kind.begin(),kind.end(),kind.begin(),[](unsigned char c){return char(std::tolower(c));});
            if(kind=="pasue")kind="pause";
            append("lifecycle","callback",kind,m[4].str(),kind=="resume");
        } else if(harmony&&name.find("JsUIAbility::On")!=std::string::npos&&std::regex_search(name,m,ability)) {
            const auto action=m[1].str();
            if(action=="SceneCreated"||action=="SceneDestroyed")
                append("window","callback",action);
            else append("lifecycle","callback",action=="Foreground"?"resume":action=="Background"?"pause":
                action=="Start"?"start":"stop",{},action=="Foreground");
        } else if(!harmony&&name=="bindApplication") {
            append("lifecycle","callback","bind");
        } else if(harmony&&name.find("WindowStage")!=std::string::npos&&std::regex_search(name,m,stage)) {
            append("window","callback",m[1].str());
        } else if((name.find("Focus")!=std::string::npos||name.find("FOCUS_CHANGED")!=std::string::npos)&&
                   std::regex_search(name,m,focus)) {
            const auto state=m[1].str();
            append("window","callback",state.empty()?"focus_change":state=="true"||state=="1"?"focus_gain":"focus_loss",
                {},state=="true"||state=="1");
        } else if(!harmony&&name=="MSG_DISPATCH_APP_VISIBILITY") {
            append("window","callback","visibility_change");
        } else if(harmony&&(name.find("NavDestination")!=std::string::npos||
                   name.find("loadContent")!=std::string::npos)&&std::regex_search(name,m,page)) {
            append("page",m[1].str()=="loadContent"?"request":"callback",m[1].str(),m[2].str());
        } else if(harmony&&name.find("Gesture::")!=std::string::npos&&std::regex_search(name,m,gesture)) {
            append("input","recognition",m[1].str()=="ClickGesture"?"click":"pan",{},true);
        } else if(!harmony&&name.find("ACTION_")!=std::string::npos&&std::regex_search(name,m,action)) {
            std::string stream;
            for(std::sregex_iterator id(name.begin(),name.end(),pointer),last;id!=last;++id)
                stream+=id->str()+"\n";
            append("input","receive",m[1].str().substr(0,1),{},false,stream);
        } else if(harmony) {
            using Touch=oh_frame_events::Touch;
            const auto parsed=oh_frame_events::parse(name);
            if(parsed.touch!=Touch::none)
                append("input","receive",parsed.touch==Touch::down?"D":parsed.touch==Touch::move?"M":
                    parsed.touch==Touch::up?"U":"C",{},false,parsed.pointer);
        }
    };
    StartupWindow startup;
    for(const auto& [tid,calls]:store.function_threads()) {
        check_cancelled(control);
        const auto* pid=store.process_id(tid);
        const auto owner=owners.find(pid?*pid:tid);
        const auto* comm=store.thread_name(tid);
        const bool splash=(guest||platform=="aosp"||platform=="android")&&comm&&aosp::splashscreen_comm(*comm);
        std::size_t visited=0;
        for(auto it=first_in(calls);it!=calls.end()&&it->start()<end;++it) {
            if((visited++&4095u)==0)check_cancelled(control);
            if(splash)startup.observe(*it,end);
            classify(&*it,owner);
        }
    }
    // Instant markers carry ordering and ownership, with no measured duration.
    std::deque<facts::Function> point_refs;
    for(const auto point:store.event_rows("instant_markers")) {
        check_cancelled(control);
        const I stamp=point.at("timestamp_ns").integer();
        if(stamp<start||stamp>=end)continue;
        const I tid=point.at("emitter_tid").integer(),pid=point.at("process_id").integer();
        const auto* owner=store.process_id(tid);
        if(owner&&pid>0&&*owner!=pid)continue;
        auto& row=point_refs.emplace_back();
        row.set_start(stamp);row.set_end(stamp);row.line=row.end_line=point.at("source_line").integer();
        row.tid=tid;row.pid=pid;row.set_name(point.at("name").text());
        const auto count=signals.size();
        classify(&row,owners.find(owner?*owner:tid));
        if(signals.size()==count)point_refs.pop_back();
    }
    std::stable_sort(signals.begin(),signals.end(),[](const auto& a,const auto& b) {
        return std::make_tuple(a.call->start(),a.call->line)<std::make_tuple(b.call->start(),b.call->line);
    });
    using Scope=std::tuple<std::string,std::string,I>;
    std::set<Scope> active,focus_observed;
    for(const auto& s:signals) {
        if(s.activation)active.emplace(s.layer,s.app,s.pid);
        if(s.kind=="focus_change")focus_observed.emplace(s.layer,s.app,s.pid);
    }
    A events,applications,unattributed;
    std::map<std::tuple<Scope,std::string,std::string>,A> touches;
    std::map<std::tuple<Scope,std::string,std::string,std::string>,std::size_t> latest;
    std::set<std::pair<std::string,std::string>> seen_categories;
    std::map<Scope,std::size_t> identities;
    for(const auto& s:signals) {
        const Scope scope{s.layer,s.app,s.pid};
        const auto stamp=s.call->start();
        auto supporting=ref(*s.call);
        const auto* life=array(get(lifetimes,std::to_string(s.pid)));
        const V* incarnation=nullptr;
        if(life)for(const auto& row:*life)
            if(row.at("start_ns").integer()<=stamp&&
                    (row.at("end_ns").null()||stamp<row.at("end_ns").integer()))incarnation=&row;
        if(life&&life->size()>1&&(!incarnation||incarnation!=&life->back())) {
            unattributed.emplace_back(std::move(supporting));
            continue;
        }
        A evidence{supporting};
        auto kind=s.kind;
        if(s.category=="input"&&(s.phase=="receive"||s.phase=="dispatch")) {
            auto key=std::make_tuple(scope,s.phase,s.stream);
            if(kind=="D") {
                auto& previous=touches[key];
                for(auto& point:previous)unattributed.emplace_back(std::move(point));
                previous=std::move(evidence);
                continue;
            }
            const auto found=touches.find(key);
            if(found==touches.end()) {unattributed.emplace_back(std::move(supporting));continue;}
            found->second.emplace_back(std::move(supporting));
            if(kind=="M")continue;
            evidence=std::move(found->second);
            touches.erase(found);
            kind=kind=="C"?"touch_cancelled":"touch";
            if(s.phase=="receive")active.insert(scope);
        }
        if(identities.emplace(scope,applications.size()).second) {
            const auto owner=owners.find(s.pid);
            O identity{{"application",s.app},{"layer",s.layer},{"pid",s.pid},
                {"role",s.phase=="dispatch"?"dispatch_recipient":"observed_activity"},
                {"evidence",evidence.front()}};
            if(owner!=owners.end()) {
                identity["main_thread"]=O{{"thread_id",s.pid},{"name",owner->second.comm},{"basis","tid_equals_process_id"}};
                if(owner->second.package_marker)identity["package_evidence"]=ref(*owner->second.package_marker);
            }
            if(incarnation) {
                identity["process_lifetime"]=*incarnation;
                const auto birth=incarnation->at("start_ns").integer();
                const auto authority=incarnation->at("start_authority").text();
                if(birth>=start&&birth<=stamp&&(authority=="sched_process_fork"||authority=="task_newtask")
                        &&active.count(scope)) {
                    const auto line=incarnation->at("start_line").integer();
                    events.emplace_back(O{{"kind","process_start"},{"category","lifecycle"},{"name",""},
                        {"phase","process"},{"layer",s.layer},{"application",s.app},{"pid",s.pid},
                        {"trace_point",authority},{"timestamp_ns",birth},{"activation",false},
                        {"evidence",A{O{{"trace_point",authority},{"timestamp_ns",birth},{"end_ns",birth},
                            {"line",line},{"end_line",line},{"thread_id",s.pid},{"marker_pid",s.pid}}}}});
                }
            }
            applications.emplace_back(std::move(identity));
        }
        if(!active.count(scope)&&!focus_observed.count(scope)&&s.phase!="dispatch"&&s.layer!="host")continue;
        seen_categories.emplace(s.layer,s.category);
        const auto key=std::make_tuple(scope,s.category,s.phase,kind);
        const auto previous=latest.find(key);
        if(previous!=latest.end()) {
            auto& event=events[previous->second];
            const auto old=event.at("name").text();
            const auto& raw=event.at("evidence").items().front();
            const auto raw_end=raw.at("end_ns").integer();
            const bool nested=stamp>=raw.at("timestamp_ns").integer()&&
                stamp<=raw_end&&s.call->closed&&s.call->end()<=raw_end;
            // Android's coarse callback can return immediately before its
            // named perform callback, as seen in the guest start sequence.
            const bool same_activity=s.category=="lifecycle"&&(old.empty()!=s.object.empty())&&
                (nested||(old.empty()&&!s.object.empty()&&stamp>raw_end&&
                          stamp-raw_end<=1000000&&s.call->name().rfind("perform",0)==0));
            const bool nested_alias=(s.category=="window"||s.phase=="recognition")&&nested&&
                old==s.object&&raw.at("trace_point").text()!=s.call->name();
            if(same_activity||nested_alias) {
                if(!s.object.empty())event["name"]=s.object;
                std::get<A>(event["evidence"].data).emplace_back(evidence.front());
                continue;
            }
        }
        latest[key]=events.size();
        events.emplace_back(O{{"kind",kind},{"category",s.category},{"name",s.object},{"phase",s.phase},
            {"layer",s.layer},{"application",s.app},{"pid",s.pid},{"trace_point",s.call->name()},
            {"timestamp_ns",stamp},{"activation",s.activation||(s.category=="input"&&s.phase=="receive")},
            {"evidence",std::move(evidence)}});
    }
    for(const auto& [scope,index]:identities)
        if(active.count(scope))applications[index]["role"]="foreground_candidate";
    for(auto& [_,evidence]:touches)for(auto& point:evidence)unattributed.emplace_back(std::move(point));
    std::stable_sort(events.begin(),events.end(),[](const auto& a,const auto& b) {
        return a.at("timestamp_ns").integer()<b.at("timestamp_ns").integer();
    });
    A coverage;
    const auto& integrity=store.metadata.at("trace_integrity");
    const auto truncated=str(integrity,"status")=="loss_observed";
    const std::vector<std::string> layers=guest?std::vector<std::string>{"host","guest"}:
        std::vector<std::string>{platform=="harmony"||platform=="openharmony"?"harmony":"android"};
    for(const auto& layer:layers)for(const auto* category:{"input","lifecycle","window","page"})
        coverage.emplace_back(O{{"layer",layer},{"category",category},{"start_ns",start},{"end_ns",end},
            {"status",truncated?"trace_loss":seen_categories.count({layer,category})?"partial":"unknown"},
            {"basis","event_observations"}});
    O result{{"events",std::move(events)},{"applications",std::move(applications)},{"coverage",std::move(coverage)},
        {"unattributed",std::move(unattributed)},{"start_ns",start},{"end_ns",end},{"platform",platform},
        {"host_guest_association",guest?"unverified":"not_applicable"},{"trace_integrity",integrity}};
    if(startup.surface&&!startup.package.empty()&&!startup.phases.empty()&&!startup.ambiguous&&!truncated) {
        result["system_startup"]=O{{"application",startup.package},{"surface",ref(*startup.surface)},
            {"phases",std::move(startup.phases)}};
    }
    return result;
}

V operation_landmarks(const facts::Store& store,const std::string& app,I start,I end) {
    std::set<I> app_threads;
    bool observed=false;
    for(const auto& [tid,name]:store.thread_names()) {
        if(facts::same_application(name,app))
            app_threads.insert(tid);
    }
    for(const auto tid:app_threads) {
        const auto& calls=store.function_rows(tid);
        const auto first=std::lower_bound(calls.begin(),calls.end(),start,
            [](const auto& call,I point){return call.start()<point;});
        if(first!=calls.end()&&first->start()<end){observed=true;break;}
    }
    A result;
    for(const auto& event:observed_events(V(),store,app,app_threads,0.,false,nullptr,true)) {
        const auto stamp=I(std::llround(value(event,"timestamp")*1000.));
        if(start<=stamp&&stamp<end)
            result.emplace_back(O{{"kind",event_kind(str(event,"kind"))},{"name",str(event,"meaning")},
                                  {"trace_point",str(event,"trace_point")},{"timestamp_ns",stamp}});
    }
    return O{{"landmarks",std::move(result)},{"application_observed",observed}};
}

V compare_operation_landmarks(const A& captures,const ControlView& control) {
    if(captures.size()!=2)throw std::invalid_argument("operation alignment requires two event lists");
    std::vector<OperationEvent> events[2];
    for(std::size_t side=0;side<2;++side) {
        const auto& input=captures[side].items();
        const I origin=input.empty()?0:input.front().at("timestamp_ns").integer();
        for(const auto& event:input)
            events[side].push_back({event.at("kind").text(),event.at("name").text(),
                                    double(event.at("timestamp_ns").integer()-origin)/1000.});
    }
    auto& a=events[0];auto& b=events[1];
    pair_operation_events(a,b,control);
    struct Counts {A target,baseline;};
    std::map<std::pair<std::string,std::string>,Counts> counts;
    for(std::size_t side=0;side<2;++side)for(const auto& event:captures[side].items()) {
        auto& row=counts[{event.at("kind").text(),event.at("name").text()}];
        (side==0?row.target:row.baseline).push_back(event);
    }
    A differences;
    for(auto& [identity,counts_by_side]:counts)
        if(counts_by_side.target.size()!=counts_by_side.baseline.size())
            differences.emplace_back(O{{"kind",identity.first},{"name",identity.second},
                {"target",std::move(counts_by_side.target)},{"baseline",std::move(counts_by_side.baseline)}});

    std::size_t i=0,j=0,run=0,best=0,first_a=0,first_b=0;
    A matched;
    while(i<a.size()&&j<b.size()) {
        if(a[i].pair>0&&a[i].pair==b[j].pair&&!a[i].ambiguous) {
            matched.emplace_back(O{{"target",captures[0].items()[i]},{"baseline",captures[1].items()[j]}});
            if(++run>best&&a[i].stamp>a[i+1-run].stamp&&b[j].stamp>b[j+1-run].stamp) {
                best=run;first_a=i+1-run;first_b=j+1-run;
            }
            ++i;++j;
        } else {
            run=0;
            if(a[i].pair<=0||(b[j].pair>0&&a[i].pair<b[j].pair))++i;
            else if(b[j].pair<=0||b[j].pair<a[i].pair)++j;
            else {++i;++j;}
        }
    }
    A anchors;
    for(std::size_t k=0;k<best;++k)
        anchors.emplace_back(O{{"target",captures[0].items()[first_a+k]},
                               {"baseline",captures[1].items()[first_b+k]}});
    return O{{"anchors",std::move(anchors)},{"matched_events",std::move(matched)},
             {"event_differences",std::move(differences)}};
}

namespace {
using BehaviorRows=std::array<std::vector<const V*>,2>;

bool same_behavior_application(std::string_view lhs,std::string_view rhs) {
    return facts::same_application(lhs,rhs);
}

// Keep the physical capture and thread clocks. A scoring group can include
// several occurrences, but a summary must never borrow another occurrence.
A operation_alignment(const SourceSet& sources,const ScopePlan& plan,const OperationBindings& ops,
                      const V& input,A& audit,const ControlView& control) {
    using Clock=std::tuple<std::string,I,I>;
    using Point=DrawingPoint<FrameDirectoryRow>;
    struct Lane {
        const OperationRecord* op=nullptr;
        std::string app,platform;
        I tid=0;
        bool main=false;
        const OperationRecord::Primary* preference=nullptr;
        std::vector<Point> frames;
    };
    std::map<Clock,Lane> lanes;
    std::set<const OperationRecord*> populated;
    std::size_t visited=0;
    for(const auto& [i,index]:ops.frame_operation_keys) {
        if((visited++&4095u)==0)check_cancelled(control);
        const auto& op=ops.operations[index];
        if(op.match_identity.empty()||!op.start_ns||!op.end_ns||op.status!="observed")continue;
        const auto& f=plan.frames->rows[i];
        if(!f.frame_platform||f.start_ns<*op.start_ns||f.start_ns>=*op.end_ns)continue;
        auto& lane=lanes[{op.source_id,*op.start_ns,f.tid}];
        if(!lane.op) {
            lane.op=&op;lane.tid=f.tid;lane.main=f.application_main;
            if(!lane.main) {
                const auto lease=sources.acquire(op.source_index);
                const auto* pid=lease.store?lease.store->process_id(f.tid):nullptr;
                lane.main=pid&&*pid==f.tid&&!perfsage::unit::render_service_name(lease.store->thread_name(f.tid));
            }
            const auto& desc=sources.entries[op.source_index].descriptor;
            lane.platform=f.frame_platform==2?"harmony":
                (str(desc,"frame_platform")=="aosp"||str(desc,"platform")=="aosp")?"aosp":"guest";
            const auto preferred=op.primary.find(f.frame_platform);
            if(preferred!=op.primary.end())lane.preference=&preferred->second;
            const auto owner=op.frame_owners.find({f.frame_platform,f.tid});
            const auto alias=op.matching_aliases.find({f.frame_platform,f.tid});
            if(alias!=op.matching_aliases.end())lane.app=alias->second;
            else if(owner!=op.frame_owners.end())lane.app=str(owner->second,"application");
            else if(f.application_code>=0)lane.app=plan.frames->applications.at(f.application_code);
            const auto declared=first_string(op.scope,{"application","application_name","app_name"});
            if(lane.main&&(declared.empty()||declared=="main"||facts::declared_owner(declared,lane.app)))populated.insert(&op);
        }
        lane.frames.push_back({f.start_ns-*op.start_ns,f.frame_identity,I(f.source_index),&f});
    }
    for(const auto& op:ops.operations)if(!op.match_identity.empty()&&op.status=="observed"&&
            op.start_ns&&op.end_ns&&!populated.count(&op)) {
        auto& lane=lanes[{op.source_id,*op.start_ns,0}];
        lane.op=&op;
        lane.platform=first_string(sources.entries[op.source_index].descriptor,{"frame_platform","platform"});
    }
    using Pair=std::pair<Lane*,Lane*>;
    using Sides=std::array<std::vector<Lane*>,2>;
    std::map<Pair,std::vector<std::size_t>> aligned;
    std::map<Pair,Sides> members;
    std::set<Pair> selected_pairs;
    std::set<std::pair<std::string,std::string>> idle_captures;
    std::set<Lane*> used;
    for(std::size_t i=0;i<audit.size();++i) {
        const auto& span=audit[i];
        const auto find=[&](std::string side)->Lane* {
            auto it=lanes.find({str(span,side+"_source"),span.at(side+"_origin_ns").integer(),
                                span.at(side+"_tid").integer()});
            return it==lanes.end()?nullptr:&it->second;
        };
        auto* t=find("target");auto* b=find("baseline");
        if(!t||!b||t->op->match_identity!=b->op->match_identity)continue;
        const auto declared=first_string(t->op->scope,{"application","application_name","app_name"});
        if(!declared.empty()&&declared!="main"&&t->main&&b->main&&
           (!facts::declared_owner(declared,t->app)||!facts::declared_owner(declared,b->app)))continue;
        if(has(span,"_alignment_only")) {
            selected_pairs.emplace(t,b);
            continue;
        }
        // Only the first span of a logical pair contains the capture list.
        // Subsequent spans carry the same two head clocks.
        if(const auto* captures=get(span,"captures")) {
            auto& parts=members[{t,b}];
            for(int side=0;side<2;++side) {
                const auto* head=side?b:t;
                for(const auto& part:captures->at(side?"baseline":"target").items()) {
                    const auto origin=int_at(part,"origin_ns");
                    if(!origin) {
                        // The span already accounts for this capture's coverage.
                        // Suppress only its empty placeholder, never another thread.
                        idle_captures.emplace(str(part,"source_id"),head->op->identity);
                        continue;
                    }
                    auto it=lanes.find({str(part,"source_id"),*origin,head->tid});
                    if(it==lanes.end())continue;
                    parts[side].push_back(&it->second);
                    used.insert(&it->second);
                }
            }
        }
        aligned[{t,b}].push_back(i);
        used.insert(t);used.insert(b);
    }
    using Group=std::pair<std::string,std::string>;
    std::map<Group,Sides> pending;
    for(auto& [clock,lane]:lanes) {
        check_cancelled(control);
        std::sort(lane.frames.begin(),lane.frames.end(),[](const Point& x,const Point& y){return x.at<y.at;});
        if(!lane.main||lane.app.empty())continue;
        if(lane.preference&&lane.preference->tid!=lane.tid&&
           std::string_view(lane.preference->basis)!="volume")continue;
        const auto declared=first_string(lane.op->scope,{"application","application_name","app_name"});
        if(!declared.empty()&&declared!="main"&&!facts::declared_owner(declared,lane.app))continue;
        pending[{lane.op->match_identity,lane.platform}][lane.op->side=="baseline"].push_back(&lane);
    }
    // No requested jank: build only the timing/event rows, never candidate
    // profiles, similarity scores, assignments or synthetic observations.
    const auto align_unique=[&](Sides sides) {
        if(sides[0].empty()||sides[1].empty())return;
        const bool split=sides[0].size()>1||sides[1].size()>1;
        for(auto& parts:sides) {
            const auto* head=parts.front();
            std::set<std::size_t> sources_seen;
            for(auto* lane:parts)
                if(used.count(lane)||lane->tid!=head->tid||lane->app!=head->app||
                   lane->op->identity!=head->op->identity||!sources_seen.insert(lane->op->source_index).second)return;
            std::stable_sort(parts.begin(),parts.end(),[](const auto* x,const auto* y){
                return x->frames.front().at<y->frames.front().at;
            });
        }
        auto* t=sides[0].front();auto* b=sides[1].front();
        if(!same_behavior_application(t->app,b->app))return;
        std::array<A,2> rows;
        std::array<std::vector<A>,2> physical;
        std::array<DrawingOrigins,2> origins;
        for(int side=0;side<2;++side) {
            auto& runs=physical[side];
            for(const auto* lane:sides[side]) {
                const auto& op=*lane->op;
                const auto origin=*op.start_ns;
                auto& seq=runs.emplace_back();
                for(const auto& point:lane->frames) {
                    const auto* f=point.row;
                    const auto at=double(point.at)/1000.;
                    seq.emplace_back(O{{"_vnext_start_ns",f->start_ns},{"_vnext_end_ns",f->end_ns},
                        {"_vnext_vsync_id",f->frame_identity},{"_matching_operation_start_ns",origin},
                        {"_matching_source_index",I(op.source_index)},{"_vnext_source_id",op.source_id},
                        {"_frame_platform",lane->platform=="harmony"?"harmony":"aosp"},{"thread_id",lane->tid},
                        {"_detection_state",f->detection_state},{"_operation_offset_us",at},{"kernel_time",at},
                        {"_matching_operation_duration_us",double(*op.end_ns-origin)/1000.},
                        {"_matching_operation_time_bound",true},{"_event_priority_matching",true}});
                }
                auto lease=sources.acquire(op.source_index);
                if(lease.store)annotate_events(seq,provider_for(input,op.source_id,op.side,op.scope),*lease.store,
                    lane->app,{lane->tid},double(origin)/1000.,true,plan.frames->harmony_animations.at(op.source_index));
            }
            if(split) {
                DrawingRuns captures;
                for(const auto& run:runs)captures.push_back(&run);
                rows[side]=drawing_callbacks(captures,origins[side]);
            } else rows[side]=std::move(runs.front());
        }
        DrawingEvidence evidence;
        align_operation_events(rows[0],rows[1],control,evidence);
        const auto start=audit.size();
        A joined;
        publish_drawing_lanes(rows[0],rows[1],{},V(),evidence,audit,joined,split?&origins:nullptr);
        if(split) {
            members[{t,b}]=sides;
            audit.insert(audit.end(),std::make_move_iterator(joined.begin()),std::make_move_iterator(joined.end()));
        }
        for(auto i=start;i<audit.size();++i)aligned[{t,b}].push_back(i);
        for(const auto& parts:sides)used.insert(parts.begin(),parts.end());
    };
    for(const auto& [group,sides]:pending) {
        if(sides[0].empty()||sides[1].empty())continue;
        if(sides[0].size()==1&&sides[1].size()==1) {
            align_unique(sides);
            continue;
        }
        // Keep the pooled frame search intact. For repeated names only an
        // explicit, unique step on both sides can align remaining timelines.
        // Include occupied steps in the ambiguity check, never reassign them.
        std::map<std::string,Sides> by_step;
        for(int side=0;side<2;++side)for(auto* lane:sides[side]) {
            const auto& scope=lane->op->scope;
            const auto ordinal=scalar_key(get(scope,scope.at("operation_index").null()?
                                               "operation_ordinal":"operation_index"));
            if(!ordinal.empty())by_step[ordinal][side].push_back(lane);
        }
        for(const auto& [ordinal,steps]:by_step)align_unique(steps);
    }
    for(auto& [clock,lane]:lanes)if(!used.count(&lane)) {
        if(!lane.tid&&idle_captures.count({lane.op->source_id,lane.op->identity}))continue;
        const auto declared=first_string(lane.op->scope,{"application","application_name","app_name"});
        if(lane.tid&&(!lane.main||(!declared.empty()&&declared!="main"&&!facts::declared_owner(declared,lane.app))))continue;
        aligned[lane.op->side=="target"?Pair{&lane,nullptr}:Pair{nullptr,&lane}]={};
    }
    A result;
    for(const auto& item:aligned) {
        const auto& pair=item.first;
        const auto& indices=item.second;
        const auto& first=*(pair.first?pair.first:pair.second);
        const auto& scope=first.op->scope;
        V record=O{{"app_name",first_string(scope,{"application","application_name","app_name"})},
            {"test_scene_name",first_string(scope,{"test_case_name","test_case","test_scene_name"})},
            {"atom_scene_operation",first_string(scope,{"operation_name","atom_scene_operation","operation"})},
            {"execution_id",scalar_key(get(scope,"test_case_execution_id"))},{"platform",first.platform},
            {"operation_ordinal",scope.at("operation_index").null()?scope.at("operation_ordinal"):scope.at("operation_index")}};
        if(str(record,"app_name").empty())record["app_name"]=first.app;
        // All offsets are relative to each source's own operation start.
        // The head clock anchors the aggregate, never the other sources.
        const auto project=[&](const Lane& lane,const char* label,const std::vector<Point>& points,
                               I duration,bool clip) {
            const auto& op=*lane.op;
            V info=O{{"source_id",op.source_id},{"start_ns",*op.start_ns},{"end_ns",*op.start_ns+duration},
                {"thread_id",lane.tid},{"main",lane.main},{"application",lane.app},
                {"frames",I(points.size())}};
            if(lane.preference&&lane.preference->tid==lane.tid)
                info["producer_basis"]=lane.preference->basis;
            I begin_us=0,end_us=0;
            if(!points.empty()) {
                const auto& last=points.back();
                const I end=last.at+last.row->end_ns-last.row->start_ns;
                info["first_ns"]=*op.start_ns+points.front().at;
                info["last_end_ns"]=*op.start_ns+end;
                info["before_first_ns"]=points.front().at;
                info["after_last_ns"]=std::max<I>(0,duration-end);
                begin_us=points.front().at/1000;
                end_us=(end+999)/1000;
            }
            A stages,missing,boundaries;
            for(auto i:indices) {
                const auto& span=audit[i];
                const auto& spans=span.at(label).items();
                if(!spans.empty()&&has(span,"lifecycle_boundary")&&(!clip||
                   (spans.front().items()[0].integer()>=begin_us&&spans.front().items()[0].integer()<end_us)))
                    boundaries.emplace_back(A{spans.front().items()[0],span.at("lifecycle_boundary")});
                for(const auto& s:spans) {
                    const auto& fields=s.items();
                    const auto from=clip?std::max(begin_us,fields[0].integer()):fields[0].integer();
                    const auto until=clip?std::min(end_us,fields[1].integer()):fields[1].integer();
                    if(from>=until)continue;
                    const auto lower=[](const Point& p,I stamp){return p.at<stamp;};
                    auto begin=std::lower_bound(points.begin(),points.end(),from*1000,lower);
                    auto end=std::lower_bound(begin,points.end(),until*1000,lower);
                    auto stage=s;
                    stage.items()[0]=from;stage.items()[1]=until;
                    stage.items().emplace_back(I(end-begin));
                    stage.items().emplace_back(I(std::count_if(begin,end,[](const Point& p){return p.row->detection_state==1;})));
                    stages.push_back(std::move(stage));
                }
                if(const auto* gaps=array(get(span,"missing")))for(const auto& gap:*gaps)
                    if(str(gap,"side")==label) {
                        auto lo=gap.at("start_us").integer(),hi=gap.at("end_us").integer();
                        if(clip){lo=std::max(lo,begin_us);hi=std::min(hi,end_us);}
                        if(lo<hi)missing.emplace_back(A{lo,hi});
                    }
                if(!clip)if(const auto* ev=get(span,"events"))info["events"]=ev->at(label);
            }
            if(!boundaries.empty())info["behavior_boundaries"]=std::move(boundaries);
            info["stages"]=std::move(stages);
            info["missing"]=std::move(missing);
            return info;
        };
        const auto joined=members.find(pair);
        for(int side=0;side<2;++side) {
            const auto* lane=side?pair.second:pair.first;
            if(!lane)continue;
            const auto* label=side?"baseline":"target";
            I duration=*lane->op->end_ns-*lane->op->start_ns;
            if(joined==members.end()) {
                record[label]=project(*lane,label,lane->frames,duration,false);
                continue;
            }
            std::vector<Point> points;
            A parts;
            for(const auto* part:joined->second[side]) {
                const I span=*part->op->end_ns-*part->op->start_ns;
                duration=std::max(duration,span);
                parts.push_back(project(*part,label,part->frames,span,true));
                points.insert(points.end(),part->frames.begin(),part->frames.end());
            }
            unique_drawing_points(points,[](const FrameDirectoryRow& f){return f.detection_state==1;});
            record[label]=project(*lane,label,points,duration,false);
            record[label]["captures"]=std::move(parts);
        }
        if(joined!=members.end()) {
            A pairs;
            for(auto* a:joined->second[0])for(auto* b:joined->second[1])
                if(selected_pairs.count({a,b}))pairs.emplace_back(A{a->op->source_id,b->op->source_id});
            record["capture_pairs"]=std::move(pairs);
        }
        if(pair.first&&pair.second)record["onset_delta_ns"]=record.at("target").at("before_first_ns").integer()-
            record.at("baseline").at("before_first_ns").integer();
        result.push_back(std::move(record));
    }
    const auto position=[](const V& row) {
        const auto& t=row.at("target");const auto& b=row.at("baseline");
        return std::make_tuple(t.null(),str(t,"source_id"),int_at(t,"start_ns"),int_at(t,"thread_id"),
                               str(b,"source_id"),int_at(b,"start_ns"),int_at(b,"thread_id"));
    };
    std::sort(result.begin(),result.end(),[&](const V& a,const V& b){return position(a)<position(b);});
    return result;
}

}

// A pair ID can cover several adjacent display spans. Only the common
// prefix preceding a recorded conflict is available for paired investigation.
A drawing_windows(const V& lane,const std::string& application,std::size_t columns) {
    using Span=std::pair<I,I>;
    std::map<I,std::array<Span,2>> windows;
    for(int side=0;side<2;++side) {
        const auto& clock=lane.at(side?"baseline":"target");
        const auto origin=clock.at("start_ns").integer();
        for(const auto& stage:clock.at("stages").items()) {
            const auto& parts=stage.items();
            if(parts.size()!=columns)throw std::invalid_argument("invalid operation drawing stage");
            const auto pair=parts[3].integer();
            if(pair<=0||truthy(&parts[4]))continue;
            auto begin=parts[0].integer(),end=parts[1].integer();
            for(const auto& gap:clock.at("missing").items()) {
                if(gap.items().size()!=2)throw std::invalid_argument("invalid operation drawing gap");
                if(gap.items()[1].integer()>begin)end=std::min(end,gap.items()[0].integer());
            }
            if(end<=begin)continue;
            auto& span=windows[pair][side];
            const auto lo=std::max(origin+begin*1000,clock.at("first_ns").integer());
            const auto hi=std::min(origin+end*1000,clock.at("end_ns").integer());
            if(hi<=lo)continue;
            if(span.first==span.second)span={lo,hi};
            else if(span.second==lo)span.second=hi;
        }
    }
    A segments;
    for(const auto& entry:windows) {
        const auto id=entry.first;
        const auto& pair=entry.second;
        const auto [a,b]=pair[0];const auto [c,d]=pair[1];
        if(a>=b||c>=d)continue;
        const auto edge=[&](bool start) {
            O ends;
            for(int side=0;side<2;++side) {
                const auto label=side?"baseline":"target";
                ends[label]=O{{"kind","drawing_boundary"},{"name","绘制阶段 "+std::to_string(id)+(start?" 开始":" 结束")},
                    {"timestamp_ns",start?pair[side].first:pair[side].second},
                    {"thread_id",lane.at(label).at("thread_id")},{"application",application},{"evidence",A{}}};
            }
            return ends;
        };
        segments.emplace_back(O{{"start",edge(true)},{"end",edge(false)},{"drawing_pair",id},
            {"application",application},{"layer",lane.at("platform")},{"target",A{a,b}},{"baseline",A{c,d}},
            {"target_ns",b-a},{"baseline_ns",d-c},{"delta_ns",(b-a)-(d-c)}});
    }
    return segments;
}

namespace {
V align_behavior_rows(const A& captures,const BehaviorRows& rows,const std::string& application,
                      const A& replacements,bool operation_boundaries,const ControlView& control,
                      const V* drawing=nullptr) {
    std::vector<OperationEvent> events[2];
    std::set<std::string> apps[2];
    std::set<std::string> observed_names;
    if(!application.empty())observed_names.insert(application);
    for(const auto& side:rows)for(const auto* event:side)
        observed_names.insert(event->at("application").text());
    facts::PackageIndex names;
    for(const auto& package:observed_names)if(package.size()>facts::package_comm_length)names.add(package);
    const auto canonical=[&](const V& event) {
        const auto name=event.at("application").text();
        const auto resolved=names.resolve(name);
        return resolved.empty()?name:resolved;
    };
    const auto key=[&](const V& event) {
        return event.at("layer").text()+"\n"+(application.empty()?canonical(event):application)+"\n"+
            event.at("phase").text()+"\n"+event.at("kind").text();
    };
    bool loss=false;
    for(std::size_t side=0;side<2;++side) {
        const auto& capture=captures[side];
        const I origin=capture.at("start_ns").integer();
        loss|=str(capture.at("trace_integrity"),"status")=="loss_observed";
        for(const auto* row:rows[side]) {
            const auto& event=*row;
            if(truthy(get(event,"activation"))||event.at("phase").text()=="dispatch")
                apps[side].insert(canonical(event));
            events[side].push_back({key(event),event.at("name").text(),
                double(event.at("timestamp_ns").integer()-origin)/1000.});
        }
    }
    pair_operation_events(events[0],events[1],control);
    A segments,matched,gaps,milestones,references;
    std::vector<std::pair<std::size_t,std::size_t>> confirmed;
    std::size_t j=0;
    for(std::size_t i=0;i<events[0].size();++i) {
        const auto& a=events[0][i];
        if(a.pair<=0||a.ambiguous)continue;
        while(j<events[1].size()&&events[1][j].pair!=a.pair)++j;
        confirmed.emplace_back(i,j);
        matched.emplace_back(O{{"target",*rows[0][i]},{"baseline",*rows[1][j]}});
    }
    std::array<std::size_t,2> cursor{};
    std::optional<std::size_t> run;
    const auto stamp=[&](std::size_t side,std::size_t index) {
        return rows[side][index]->at("timestamp_ns").integer();
    };
    const auto boundary=[&](std::size_t first,std::size_t last) {
        const auto [a,b]=confirmed[first];
        const auto [c,d]=confirmed[last];
        const auto target=stamp(0,c)-stamp(0,a),baseline=stamp(1,d)-stamp(1,b);
        const auto& left=*rows[0][a];
        return O{{"start",matched[first]},{"end",matched[last]},
            {"application",application.empty()?left.at("application"):V(application)},{"layer",left.at("layer")},
            {"target",A{stamp(0,a),stamp(0,c)}},{"baseline",A{stamp(1,b),stamp(1,d)}},
            {"target_ns",target},{"baseline_ns",baseline},{"delta_ns",target-baseline}};
    };
    const auto close=[&](std::size_t last) {
        if(!run)return;
        auto span=boundary(*run,last);
        if(!drawing&&!loss&&span.at("target_ns").integer()>0&&span.at("baseline_ns").integer()>0)
            segments.emplace_back(std::move(span));
        run.reset();
    };
    const auto ordered_keys=[&](const auto& side) {
        std::vector<std::string> result;
        for(const auto* row:side)result.push_back(key(*row)+"\n"+row->at("name").text());
        return result;
    };
    const auto distinct_apps=[](const auto& lhs,const auto& rhs) {
        return lhs.size()==1&&rhs.size()==1&&!same_behavior_application(*lhs.begin(),*rhs.begin());
    };
    for(std::size_t k=0;k<=confirmed.size();++k) {
        check_cancelled(control);
        const auto [a,b]=k<confirmed.size()?confirmed[k]:
            std::make_pair(rows[0].size(),rows[1].size());
        const bool gap=a!=cursor[0]||b!=cursor[1];
        if(gap) {
            A left,right;
            bool ambiguous=false;
            for(std::size_t i=cursor[0];i<a;++i) {
                left.push_back(*rows[0][i]);ambiguous|=events[0][i].ambiguous;
            }
            for(std::size_t i=cursor[1];i<b;++i) {
                right.push_back(*rows[1][i]);ambiguous|=events[1][i].ambiguous;
            }
            O difference{{"position",confirmed.empty()?"whole":k==0?"opening":k==confirmed.size()?"closing":"between"},
                {"status",ambiguous?"ambiguous_alignment":"coverage_unverified"},
                {"target",std::move(left)},{"baseline",std::move(right)}};
            std::set<std::string> observed[2];
            for(std::size_t side=0;side<2;++side)
                for(const auto& row:difference.at(side==0?"target":"baseline").items())
                    if(truthy(get(row,"activation")))observed[side].insert(canonical(row));
            if(!loss&&distinct_apps(observed[0],observed[1]))
                difference["actual_applications"]=O{{"target",*observed[0].begin()},{"baseline",*observed[1].begin()}};
            struct Frequency {const V* event=nullptr;std::array<I,2> count{};};
            std::map<std::string,Frequency> frequencies;
            for(std::size_t side=0;side<2;++side)
                for(const auto& row:difference.at(side==0?"target":"baseline").items()) {
                    auto& fact=frequencies[key(row)+"\n"+row.at("name").text()];
                    fact.event=&row;
                    ++fact.count[side];
                }
            A counts;
            for(const auto& [_,fact]:frequencies) {
                if(fact.count[0]==fact.count[1])continue;
                const auto& event=*fact.event;
                const auto layer=event.at("layer").text(),category=event.at("category").text();
                O observation_count{{"event",event},{"target",fact.count[0]},{"baseline",fact.count[1]}};
                for(std::size_t side=0;side<2;++side) {
                    const auto& capture=captures[side];
                    const auto name=side==0?"target":"baseline";
                    const auto lo=k?stamp(side,side==0?confirmed[k-1].first:confirmed[k-1].second):
                        capture.at("start_ns").integer();
                    const auto hi=k<confirmed.size()?stamp(side,side==0?a:b):capture.at("end_ns").integer();
                    const auto* coverage=array(get(capture,"coverage"));
                    const bool complete=!loss&&coverage&&std::any_of(coverage->begin(),coverage->end(),[&](const auto& row) {
                        return row.at("layer").text()==layer&&row.at("category").text()==category&&
                            row.at("status").text()=="complete"&&row.at("start_ns").integer()<=lo&&
                            row.at("end_ns").integer()>=hi;
                    });
                    observation_count[std::string(name)+"_coverage_complete"]=complete;
                }
                counts.emplace_back(std::move(observation_count));
            }
            difference["counts"]=std::move(counts);
            if(k)difference["previous"]=matched[k-1];
            if(k<matched.size())difference["next"]=matched[k];
            gaps.emplace_back(std::move(difference));
        }
        if(k==confirmed.size()) {
            if(k)close(k-1);
            break;
        }
        const auto& current=*rows[0][a];
        const auto& baseline_event=*rows[1][b];
        const auto timing_phase=[](const V& event) {
            const auto point=event.at("trace_point").text();
            if(point.rfind("perform",0)==0)return std::string("named_activity_callback");
            if(point.rfind("activity",0)==0||point.rfind("Activity",0)==0)
                return std::string("activity_dispatch_callback");
            return event.at("phase").text();
        };
        const bool same_observation=current.at("name").text().empty()==baseline_event.at("name").text().empty()&&
            timing_phase(current)==timing_phase(baseline_event);
        const auto* previous=k?rows[0][confirmed[k-1].first]:nullptr;
        const auto same_process=[](const V& older,const V& newer) {
            const auto a=older.at("pid").integer(),b=newer.at("pid").integer();
            return !a||!b||a==b;
        };
        const bool same_app=previous&&(!application.empty()||
            canonical(*previous)==canonical(current))&&
            previous->at("layer").text()==current.at("layer").text()&&same_process(*previous,current)&&
            same_process(*rows[1][confirmed[k-1].second],baseline_event);
        const bool replacement=previous&&std::any_of(replacements.begin(),replacements.end(),[&](const V& finding) {
            for(std::size_t side=0;side<2;++side) {
                const auto label=side?"baseline":"target";
                const auto lo=stamp(side,side?confirmed[k-1].second:confirmed[k-1].first);
                const auto hi=stamp(side,side?confirmed[k].second:confirmed[k].first);
                for(const auto& row:finding.at(label).items()) {
                    const auto time=row.at("timestamp_ns").integer();
                    if(truthy(get(row,"activation"))&&time>=lo&&time<hi)return true;
                }
            }
            return false;
        });
        // Established boundaries of the same app still bracket a useful
        // comparison when the app receives extra input or window callbacks.
        // Lifecycle and page divergences can change the scope itself.
        const auto local_callbacks=[&](std::size_t side,std::size_t end) {
            return std::all_of(rows[side].begin()+cursor[side],rows[side].begin()+end,[](const V* event) {
                const auto category=event->at("category").text();
                return category=="input"||category=="window";
            });
        };
        const bool divergent_scope=gap&&(application.empty()||!local_callbacks(0,a)||!local_callbacks(1,b));
        if(divergent_scope||!same_app||!same_observation||replacement) {
            if(k)close(k-1);
        }
        if(same_observation) {
            if(!run)run=k;
            else {
                auto interval=boundary(k-1,k);
                if(!loss&&interval.at("target_ns").integer()>0&&interval.at("baseline_ns").integer()>0)
                    milestones.emplace_back(std::move(interval));
                if(operation_boundaries) {
                    const auto kind=current.at("kind").text();
                    const bool foreground_boundary=kind=="resume"&&
                        rows[0][confirmed[*run].first]->at("kind").text()=="operation_start";
                    if(foreground_boundary||kind=="focus_change"||kind=="focus_gain") {
                        close(k);
                        run=k;
                    }
                }
            }
        }
        cursor={a+1,b+1};
    }
    const auto target_order=ordered_keys(rows[0]),baseline_order=ordered_keys(rows[1]);
    struct Occurrence {std::array<std::size_t,2> count{},index{};};
    std::map<std::string,Occurrence> occurrences;
    for(std::size_t side=0;side<2;++side) {
        const auto& keys=side==0?target_order:baseline_order;
        for(std::size_t i=0;i<keys.size();++i) {
            auto& entry=occurrences[keys[i]];
            ++entry.count[side];
            entry.index[side]=i;
        }
    }
    std::vector<std::pair<std::size_t,std::size_t>> unique_endpoints;
    for(const auto& [_,positions]:occurrences)
        if(positions.count[0]==1&&positions.count[1]==1)
            unique_endpoints.emplace_back(positions.index[0],positions.index[1]);
    std::sort(unique_endpoints.begin(),unique_endpoints.end());
    A order_changes;
    if(!loss&&!unique_endpoints.empty()) {
        auto latest=unique_endpoints.front();
        for(const auto& entry:unique_endpoints) {
            if(entry.second<latest.second)
                order_changes.emplace_back(O{{"target",A{*rows[0][latest.first],*rows[0][entry.first]}},
                    {"baseline",A{*rows[1][entry.second],*rows[1][latest.second]}}});
            else latest=entry;
        }
    }
    const bool order_difference=!order_changes.empty()||(!loss&&target_order!=baseline_order&&
        std::all_of(occurrences.begin(),occurrences.end(),[](const auto& entry) {
            return entry.second.count[0]==entry.second.count[1];
        }));
    const bool different_apps=!loss&&distinct_apps(apps[0],apps[1]);
    if(drawing&&!loss)segments=drawing_windows(*drawing,application);
    return O{{"segments",std::move(segments)},{"matched_events",std::move(matched)},
        {"event_differences",std::move(gaps)},{"milestones",std::move(milestones)},
        {"application_difference",different_apps},{"order_difference",order_difference},
        {"order_changes",std::move(order_changes)}};
}
}

V compare_operation_behavior(A captures,const std::string& application,const ControlView& control) {
    if(captures.size()!=2)throw std::invalid_argument("operation behavior requires two captures");
    // Saved behavior receipts can predate the distinction between focus changes and gains.
    for(auto& capture:captures) {
        auto& events=std::get<A>(capture["events"].data);
        using Owner=std::tuple<std::string,std::string,I>;
        const auto owner=[](const V& row) -> Owner {
            return {row.at("layer").text(),row.at("application").text(),row.at("pid").integer()};
        };
        std::set<Owner> corrected;
        for(auto& row:events)if(row.at("kind").text()=="focus_change"&&truthy(get(row,"activation"))) {
            row["activation"]=false;
            corrected.insert(owner(row));
        }
        if(corrected.empty())continue;
        for(auto& app:std::get<A>(capture["applications"].data)) {
            if(app.at("role").text()!="foreground_candidate"||!corrected.count(owner(app)))continue;
            if(std::none_of(events.begin(),events.end(),[&](const V& row) {
                return truthy(get(row,"activation"))&&owner(row)==owner(app);
            }))app["role"]="observed_activity";
        }
    }
    BehaviorRows observed;
    for(std::size_t side=0;side<2;++side)
        for(const auto& row:captures[side].at("events").items())
            // Host and application clocks and identities remain independent.
            if(row.at("layer").text()!="host")observed[side].push_back(&row);
    auto context=align_behavior_rows(captures,observed,{}, {},false,control);
    if(!application.empty()) {
        std::array<const V*,2> selected{};
        std::array<std::string,2> names;
        O scope;
        for(std::size_t side=0;side<2;++side) {
            std::vector<const V*> candidates;
            for(const auto& app:captures[side].at("applications").items()) {
                if(app.at("layer").text()=="host"||app.at("main_thread").null())continue;
                const auto name=app.at("application").text();
                if(same_behavior_application(name,application))
                    candidates.push_back(&app);
            }
            const auto label=side?"baseline":"target";
            const bool verified=candidates.size()==1&&
                (candidates.front()->at("role").text()=="foreground_candidate"||
                 std::any_of(observed[side].begin(),observed[side].end(),[&](const V* event) {
                    if(event->at("layer").text()!=candidates.front()->at("layer").text()||
                            event->at("phase").text()!="dispatch")return false;
                    const auto recipient=event->at("application").text();
                    const auto name=candidates.front()->at("application").text();
                    return recipient==name||
                        (recipient==application&&same_behavior_application(name,recipient));
                }));
            if(verified) {
                selected[side]=candidates.front();
                names[side]=selected[side]->at("application").text();
                scope[label]=O{{"status","confirmed"},{"application",names[side]},
                    {"layer",selected[side]->at("layer")},{"main_thread",selected[side]->at("main_thread")}};
            } else scope[label]=O{{"status",candidates.size()>1?"ambiguous":"unverified"}};
        }
        const bool verified_pair=selected[0]&&selected[1];
        const bool same_scope=verified_pair&&
            selected[0]->at("layer").text()==selected[1]->at("layer").text()&&
            same_behavior_application(names[0],names[1]);
        const bool no_loss=std::none_of(captures.begin(),captures.end(),[](const V& capture) {
            return str(capture.at("trace_integrity"),"status")=="loss_observed";
        });
        const bool different_apps=truthy(get(context,"application_difference"))||(no_loss&&verified_pair&&!same_scope);
        const bool related=same_scope&&!different_apps;
        scope["status"]=different_apps?"different_identity":related?"confirmed":"unverified";
        const auto& longest=names[0].size()>names[1].size()?names[0]:names[1];
        const auto& canonical=application.size()>longest.size()?application:longest;
        BehaviorRows scoped;
        const bool operation_boundaries=related&&no_loss&&std::all_of(captures.begin(),captures.end(),[](const V& capture) {
            return str(capture.at("operation_boundaries"),"status")=="verified";
        });
        std::array<std::array<V,2>,2> anchors;
        if(related)for(std::size_t side=0;side<2;++side) {
            const auto pid=selected[side]->at("pid").integer();
            const auto layer=selected[side]->at("layer").text();
            if(operation_boundaries) {
                const auto& capture=captures[side];
                const auto& bounds=capture.at("operation_boundaries");
                for(std::size_t edge=0;edge<2;++edge) {
                    const auto* kind=edge?"operation_end":"operation_start";
                    const auto& timestamp=bounds.at(edge?"end_ns":"start_ns");
                    anchors[side][edge]=O{{"kind",kind},{"category","operation_boundary"},{"phase","operation"},
                        {"name",""},{"application",names[side]},{"layer",layer},{"pid",pid},
                        {"timestamp_ns",timestamp},{"trace_point",kind},{"activation",false},
                        {"evidence",A{O{{"trace_point",kind},{"timestamp_ns",timestamp},
                            {"source_id",capture.at("source_id")},{"boundary",bounds}}}}};
                }
                scoped[side].push_back(&anchors[side][0]);
            }
            for(const auto* row:observed[side]) {
                if(row->at("layer").text()!=layer)continue;
                const auto name=row->at("application").text();
                if((row->at("pid").integer()==pid&&name==names[side])||
                        (row->at("phase").text()=="dispatch"&&name==canonical))
                    scoped[side].push_back(row);
            }
            if(operation_boundaries)scoped[side].push_back(&anchors[side][1]);
        }
        A replacements;
        for(const auto& gap:context.at("event_differences").items())
            if(!gap.at("actual_applications").null())replacements.push_back(gap);
        // Only use the original pair on its own two Trace clocks. Lifecycle
        // observations still describe application changes and milestone costs.
        const V* drawing=nullptr;
        if(const auto* lanes=array(get(captures[0],"operation_alignment"));lanes&&no_loss&&!different_apps) {
            for(const auto& lane:*lanes) {
                bool eligible=true;
                for(int side=0;side<2;++side) {
                    const auto& clock=lane.at(side?"baseline":"target");
                    const auto& capture=captures[side];
                    const auto platform=str(capture,"platform");
                    const auto& bounds=capture.at("operation_boundaries");
                    const auto& window=bounds.at("start_ns").null()?capture:bounds;
                    if(!truthy(get(clock,"main"))||str(clock,"source_id")!=str(capture,"source_id")||
                       int_at(clock,"start_ns")!=int_at(window,"start_ns")||int_at(clock,"end_ns")!=int_at(window,"end_ns")||
                       int_at(clock,"first_ns")<int_at(capture,"start_ns")||int_at(clock,"last_end_ns")>int_at(capture,"end_ns")||
                       (platform!="all"&&!platform.empty()&&str(lane,"platform")!=(platform=="openharmony"?"harmony":platform))||
                       !same_behavior_application(str(clock,"application"),application)||
                       (selected[side]&&int_at(clock,"thread_id")!=int_at(selected[side]->at("main_thread"),"thread_id"))) {
                        eligible=false;break;
                    }
                }
                if(!eligible)continue;
                if(drawing){drawing=nullptr;break;}
                drawing=&lane;
            }
        }
        auto comparison=align_behavior_rows(captures,scoped,canonical,replacements,operation_boundaries,control,drawing);
        if(drawing)comparison["alignment_basis"]="drawing";
        std::get<O>(captures[0].data).erase("operation_alignment");
        for(auto& gap:replacements) {
            gap["counts"]=A{};
            std::get<A>(comparison["event_differences"].data).push_back(std::move(gap));
        }
        comparison["application_difference"]=different_apps;
        comparison["application_scope"]=std::move(scope);
        context=std::move(comparison);
    }
    // The execution pair is bound by the operation caller. The package comes
    // from the worker's submitted surface, never from a host launch request.
    const auto& left=captures[0].at("system_startup");
    const auto& right=captures[1].at("system_startup");
    if(!left.null()&&!right.null()&&str(captures[0],"platform")==str(captures[1],"platform")&&
       str(left,"application")==str(right,"application")&&
       (application.empty()||same_behavior_application(str(left,"application"),application))&&
       !truthy(get(context,"application_difference"))) {
        A references;
        for(const auto* phase:{"first_layout","visibility_change"}) {
            const auto& t=left.at("phases").at(phase);
            const auto& b=right.at("phases").at(phase);
            if(t.null()||b.null()||str(t,"trace_point")!=str(b,"trace_point"))continue;
            if(int_at(t,"thread_id")!=int_at(left.at("surface"),"thread_id")||
               int_at(b,"thread_id")!=int_at(right.at("surface"),"thread_id"))continue;
            V item=O{{"phase",phase},{"application",str(left,"application")},{"status","reference_only"},
                {"platform",str(captures[0],"platform")},{"target",t},{"baseline",b}};
            item["target"]["source_id"]=copy(get(captures[0],"source_id"));
            item["baseline"]["source_id"]=copy(get(captures[1],"source_id"));
            references.push_back(std::move(item));
        }
        if(!references.empty())context["system_startup_references"]=std::move(references);
    }
    context["schema"]="native-operation-behavior-comparison/1";
    context["captures"]=std::move(captures);
    return context;
}

FrameMatchPlan plan_frame_matches(const SourceSet& sources,const ScopePlan& plan,const OperationBindings& operations,const V& input,const ControlView& control) {
    const char* step="audit_inventory";
    const ScopeDescriptor* current=nullptr;
    try {
    FrameMatchPlan output;A rows,references,marker_profiles,group_audits,rejected_audits;std::set<std::string> occupied_baseline;
    struct PriorityDiagnostic {std::size_t row;double weight,time,ranking;};
    std::vector<PriorityDiagnostic> priority_diagnostics;
    AuditBudget audit_budget;I omitted_groups=0,omitted_rejections=0,omitted_rows=0;bool nested_audit_truncated=false;
    V population_audit=audit_inventory(sources,plan,input,audit_budget,control);
    const bool source_audit_truncated=truthy(get(population_audit,"truncated"));
    const bool unified_cards=truthy(get(input,"_reverse_frame_cards"));
    const std::size_t baseline_janks=unified_cards?
        std::count_if(plan.scopes.begin(),plan.scopes.end(),[&](const auto& scope){
            return observation_metric_kind(scope.observation,scope.purpose)=="jank"&&
                first_string(sources.entries.at(scope.source_index).descriptor,{"side","role"})=="baseline";
        }):0;
    const bool reverse_cards=baseline_janks>0;
    const bool cleanup_policy=(str(input,"kind").empty()||str(input,"kind")=="trace")&&
        std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source){return first_string(source.descriptor,{"side","role"})=="baseline";})&&
        std::any_of(operations.operations.begin(),operations.operations.end(),[](const auto& operation){return operation.status=="observed";})&&
        std::any_of(plan.scopes.begin(),plan.scopes.end(),[&](const auto& scope){return scope.source_index<sources.entries.size()&&
            (reverse_cards||first_string(sources.entries[scope.source_index].descriptor,{"side","role"})=="target")&&observation_metric_kind(scope.observation,scope.purpose)=="jank";});
    const bool prefer_longer=str(input,"baseline_frame_preference")=="longer";
    const bool event_priority=cleanup_policy||truthy(get(input,"_event_priority_longest_fallback"));
    A drawing_audit,joined;
    const auto finish_drawings=[&](bool reverse) {
        if(!joined.empty()) {
            // An operation may be captured while this particular thread is
            // idle. Include that coverage without borrowing another thread's
            // frames, events or selected callbacks.
            for(auto& span:joined)if(has(span,"captures"))for(const std::string side:{"target","baseline"}) {
                const auto& own=operations.operations.at(span.at(side+"_window").integer());
                std::get<O>(span.data).erase(side+"_window");
                auto& parts=span["captures"][side].items();
                const auto platform=[&](const auto& op) {
                    return first_string(sources.entries[op.source_index].descriptor,{"frame_platform","platform"});
                };
                for(const auto& op:operations.operations) {
                    if(op.side!=own.side||op.match_identity!=own.match_identity||op.status!="observed"||
                       !op.start_ns||!op.end_ns||platform(op)!=platform(own)||
                       scalar_key(get(op.scope,"operation_index"))!=scalar_key(get(own.scope,"operation_index")))continue;
                    if(std::any_of(parts.begin(),parts.end(),[&](const V& p){return str(p,"source_id")==op.source_id;}))continue;
                    const auto source=sources.acquire(op.source_index);
                    if(!source.store)continue;
                    const I start=std::max<I>(0,(source.store->first-*op.start_ns)/1000);
                    const I end=(std::min<I>(source.store->last+1000,*op.end_ns)-*op.start_ns)/1000;
                    if(end>start)parts.emplace_back(O{{"source_id",op.source_id},{"start_us",start},{"end_us",end}});
                }
                std::stable_sort(parts.begin(),parts.end(),[](const V& a,const V& b){
                    return int_at(a,"start_us").value_or(value(a,"first_us"))<int_at(b,"start_us").value_or(value(b,"first_us"));
                });
            }
            drawing_audit.insert(drawing_audit.end(),std::make_move_iterator(joined.begin()),std::make_move_iterator(joined.end()));
        }
        // Only forward evidence contributes to operation statistics.
        if(!reverse&&plan.frames&&!operations.operations.empty()&&std::any_of(operations.operations.begin(),
                operations.operations.end(),[](const auto& op){return !op.match_identity.empty();})) {
            output.document["operation_alignment"]=operation_alignment(sources,plan,operations,input,drawing_audit,control);
        }
        if(!joined.empty())drawing_audit.erase(std::remove_if(drawing_audit.begin(),drawing_audit.end(),
            [](const V& row){return get(row,"_alignment_only")!=nullptr;}),drawing_audit.end());
        if(!drawing_audit.empty()||(!reverse&&cleanup_policy))
            output.document[reverse?"reverse_drawing_stages":"drawing_stages"]=std::move(drawing_audit);
        drawing_audit.clear();
        joined.clear();
    };
    const auto finish_audit=[&](){
        current=nullptr;
        step="operation_alignment";
        summarize_frame_routes(output.document);
        if(prefer_longer) {
            output.document["algorithm"]="exact_operation_frame_correspondence/5-longer-no-gate";
            output.document["baseline_frame_preference"]="longer";
        }
        finish_drawings(false);
        if(cleanup_policy) {
            output.document["algorithm"]="exact_operation_frame_correspondence/9-harmony-radar-window";
            output.document["routing_policy"]="logical-event-aligned-frame-matching/3";
            output.document["matching_priority_policy"]="compatible_jank_then_radar_normal_then_long_ordinary_then_ordinary_then_evidence/15";output.document["score_policy"]="observed_similarity_times_feature_coverage/1";
            output.document["frame_duration_policy"]="trace_jank_or_actual_duration/2";
            output.document["thread_policy"]="target_tid_baseline_exact_name_and_type/1";
        }
        output.audit_reservation={audit_budget.memory,audit_budget.strings};
        output.document["matching_audit"]=O{{"revision","frame-matching-audit/1"},{"causal_claim",false},
            {"score_semantics","uncalibrated_similarity_not_accuracy"},{"population",std::move(population_audit)},
            {"groups",std::move(group_audits)},{"unmatched_evidence",std::move(rejected_audits)},
            {"omitted_groups",omitted_groups},{"omitted_unmatched_evidence",omitted_rejections},{"omitted_row_details",omitted_rows},
            {"reserved_derived_bytes",I(audit_budget.memory)},{"reserved_string_bytes",I(audit_budget.strings)},
            {"truncated",audit_budget.omitted!=0||omitted_groups!=0||omitted_rejections!=0||omitted_rows!=0||source_audit_truncated||nested_audit_truncated},
            {"mechanism_check_complete",V()}};
    };O counts{{"baseline_jank",0},{"baseline_normal",0},{"unmatched",0}};
    const bool has_target_jank=std::any_of(plan.scopes.begin(),plan.scopes.end(),[&](const auto& scope) {
        return scope.source_index<sources.entries.size()&&
            observation_metric_kind(scope.observation,scope.purpose)=="jank"&&
            first_string(sources.entries.at(scope.source_index).descriptor,{"side","role"})=="target";
    });
    // Normal frames are still retained in the shared directory for operation
    // statistics. Without a selected target jank they cannot be correspondence
    // candidates, so do not build profiles or per-frame Value objects at all.
    if(!plan.frames||(!has_target_jank&&!reverse_cards)) {
        output.document=O{{"schema","perfsage-vnext-frame-matching/1"},
            {"marker_profiles",A{}},{"algorithm","exact_operation_frame_correspondence/5-no-gate"},
            {"rows",A{}},{"baseline_references",A{}},{"counts",std::move(counts)},
            {"target_jank_frames",0},{"all_target_janks_attempted",true},{"aligned_groups",0},
            {"limitations",A{V("candidate_population_is_exact_operation_or_explicit_source_pair")}}};
        output.document["empty_correspondence_reason"]=!plan.frames?"frame_directory_unavailable":"no_target_jank_frames";
        finish_audit();output.document["matching_audit"]["empty_correspondence_reason"]=output.document.at("empty_correspondence_reason");
        return output;
    }
    const bool has_baseline=std::any_of(sources.entries.begin(),sources.entries.end(),[](const auto& source){return first_string(source.descriptor,{"side","role"})=="baseline";});
    if(!has_baseline) {
        using Location=std::tuple<std::size_t,I,I,I>;std::map<Location,std::size_t> directory;
        if(plan.frames)for(std::size_t i=0;i<plan.frames->rows.size();++i) {
            if((i&4095u)==0)check_cancelled(control);const auto& f=plan.frames->rows[i];
            directory[{f.source_index,f.tid,f.start_ns,f.end_ns}]=i;
        }
        for(std::size_t index=0;index<plan.scopes.size();++index) {
            const auto& scope=plan.scopes[index];
            if(observation_metric_kind(scope.observation,scope.purpose)!="jank"||first_string(sources.entries.at(scope.source_index).descriptor,{"side","role"})!="target")continue;
            std::optional<std::size_t> frame;
            for(const auto& link:scope.frame_links)if(link.tid==scope.tid) {
                const auto found=directory.find({scope.source_index,link.tid,link.start_ns,link.end_ns});
                if(found!=directory.end()){frame=found->second;break;}
            }
            if(!frame){const auto found=directory.find({scope.source_index,scope.tid,scope.start_ns,scope.end_ns});if(found!=directory.end())frame=found->second;}
            auto seed=context_scope_seed(sources,scope,plan.frames.get(),operations,frame);
            auto context=normalized_trace_context(aligned_trace_context(seed),false);
            V row=O{{"target_observation_id",observation_id(scope.observation)},{"status","unmatched"},{"reason","trusted_execution_pair_unavailable"}};
            if(truthy(get(input,"unpaired_execution"))) {
                row["comparison_exclusion"]="missing_execution";
                row["reason_summary"]="基线缺少对应执行，无法逐帧对比";
            }
            if(!context.null())row["codrax_context"]=std::move(context);
            rows.push_back(row);output.by_target_scope[index]=std::move(row);
        }
        counts["unmatched"]=I(rows.size());output.document=O{{"schema","perfsage-vnext-frame-matching/1"},{"algorithm","exact_operation_frame_correspondence/5-no-gate"},{"rows",std::move(rows)},{"counts",std::move(counts)},{"target_jank_frames",I(output.by_target_scope.size())},{"all_target_janks_attempted",true},{"aligned_groups",0},{"baseline_references",A{}}};finish_audit();return output;
    }
    step="matching_demand";
    auto forward=cleanup_policy?matching_demand(sources,plan,operations,control,false):MatchingDemand{};
    auto backward=cleanup_policy&&reverse_cards?matching_demand(sources,plan,operations,control,true):MatchingDemand{};
    // Preserve the forward neighbourhood and marker profile exactly. Only
    // after assignment may count-only target callbacks acquire rich features.
    step="prepare_frames";
    auto prepared=prepare_frames(sources,plan);
    const auto refresh=value(input.at("config").at("jank_detection"),"refresh_hz",60.);
    std::vector<std::uint8_t> features_needed(prepared.size());
    for(std::size_t i=0;i<prepared.size();++i)
        features_needed[i]=plan.comparison_detail_required(i)&&(!cleanup_policy||forward.candidates[i]);
    enrich_frames(prepared,sources,plan,operations,control,refresh,features_needed,cleanup_policy);
    if(cleanup_policy&&reverse_cards) {
        forward.identities.merge(backward.identities);
        forward.threads.insert(backward.threads.begin(),backward.threads.end());
    }
    if(cleanup_policy)for(std::size_t i=0;i<prepared.size();++i) {
        const auto& frame=plan.frames->rows[i];
        const auto op=operations.frame_operation_keys.find(i);
        if(op==operations.frame_operation_keys.end())continue;
        const auto identity=forward.identities.find({op->second,frame.frame_platform,frame.tid});
        prepared[i]["_matching_source_index"]=I(frame.source_index);
        if(identity!=forward.identities.end())for(const auto& field:*object(&identity->second))prepared[i][field.first]=field.second;
    }
    if(cleanup_policy)population_audit["matching_feature_scope"]=O{{"directory_frames",I(features_needed.size())},
        {"candidate_frames",I(std::count(forward.candidates.begin(),forward.candidates.end(),std::uint8_t(1)))},
        {"threads",I(forward.threads.size())},{"anomaly_discovery_preserved",true}};
    V projected_features;
    const auto* supplied_features=array(get(input,"_trace_jank_duration_features"));
    const A* features=supplied_features;
    if(cleanup_policy) {
        projected_features=trace_frame_jank_features(sources,input.at("config").at("jank_detection"),control,&forward.threads);
        features=array(&projected_features);
    } else if(!supplied_features) {
        // With no operation catalogue either side can supply a reference.
        // Retain the exact marker of each observed counter on those threads.
        std::set<std::pair<std::size_t,I>> threads;
        for(const auto& window:plan.frames->aosp_windows)if(window.second.jank_frames>=0) {
            const auto& frame=plan.frames->rows.at(window.first);
            if(reverse_cards||first_string(sources.entries.at(frame.source_index).descriptor,{"side","role"})=="baseline")
                threads.emplace(frame.source_index,frame.tid);
        }
        if(!threads.empty()) {
            projected_features=trace_frame_jank_features(sources,input.at("config").at("jank_detection"),control,&threads);
            features=array(&projected_features);
        }
    }
    // Standalone supplies only native-projected Trace features. Normal analysis
    // has no override; correspondence, ordering and admission remain shared.
    if(features) {
        using FeatureKey=std::tuple<std::string,I,I,I,I>;
        std::map<FeatureKey,const V*> index;
        for(const auto& feature:*features)index.emplace(FeatureKey{str(feature,"source_id"),
            *int_at(feature,"thread_id"),*int_at(feature,"frame_id"),
            *int_at(feature,"frame_start_ns"),*int_at(feature,"frame_end_ns")},&feature);
        for(auto& frame:prepared)if(str(frame,"_frame_platform")=="aosp") {
            const auto feature=index.find({str(frame,"_vnext_source_id"),*int_at(frame,"thread_id"),
                *int_at(frame,"_vnext_vsync_id"),*int_at(frame,"_vnext_start_ns"),*int_at(frame,"_vnext_end_ns")});
            if(feature==index.end())continue;
            const auto start=int_at(frame,"_frame_window_start_ns"),end=int_at(frame,"_frame_window_end_ns");
            const auto duration=start&&end?*end-*start:*int_at(*feature->second,"matching_duration_ns");
            frame["_matching_duration_ns"]=duration;frame["function_cost"]=double(duration)/1000000.;
            frame["_matching_severity_ns"]=feature->second->at("severity_window_ns");
            frame["_matching_jank_frames"]=feature->second->at("jank_frames");
            frame["_matching_jank_frame_period_ms"]=feature->second->at("jank_frame_period_ms");
            frame["_matching_jank_marker"]=O{{"marker_start_ns",feature->second->at("marker_start_ns")},
                {"marker_end_ns",feature->second->at("marker_end_ns")},
                {"frame_association",feature->second->at("frame_association")}};
            const bool jank=truthy(get(*feature->second,"is_jank"));
            // Only the explicit standalone override may reclassify a frame.
            // Native counter projection must retain duration-mode detection.
            if(!cleanup_policy&&supplied_features){frame["_observed_jank"]=jank;frame["_detection_state"]=I(jank?1:0);}
            else if(!jank&&int_at(frame,"_detection_state").value_or(-1)<0&&
                str(input.at("config").at("jank_detection"),"mode")=="jank_event_sync") {
                // A recorded valid count below the configured threshold proves
                // this reference is normal. Refine only matching metadata;
                // do not rewrite the immutable detection directory/population.
                frame["_detection_state"]=I(0);
                frame["_matching_state_origin"]="valid_counter_below_threshold";
            }
        }
    }
    // Locate physical callbacks once. Reverse cards use the original target
    // observation, never its generated comparison reference.
    std::map<std::tuple<std::size_t,I,I,I>,std::size_t> locator;
    for(std::size_t i=0;i<plan.frames->rows.size();++i) {
        const auto& f=plan.frames->rows[i];
        locator[{f.source_index,f.tid,f.start_ns,f.end_ns}]=i;
    }
    std::map<std::size_t,std::size_t> baseline_scopes;
    FrameMatchPlan backward_plan;
    std::map<std::size_t,std::size_t> target_frames;
    for(std::size_t s=0;s<plan.scopes.size();++s) {
        const auto& scope=plan.scopes[s];
        if(observation_metric_kind(scope.observation,scope.purpose)!="jank")continue;
        std::vector<std::size_t> found;
        for(const auto& link:scope.frame_links) {
            const auto it=locator.find({scope.source_index,link.tid,link.start_ns,link.end_ns});
            if(it!=locator.end()&&link.tid==scope.tid)found.push_back(it->second);
        }
        if(found.empty())for(std::size_t i=0;i<plan.frames->rows.size();++i) {
            const auto& f=plan.frames->rows[i];
            if(f.source_index==scope.source_index&&f.tid==scope.tid&&f.start_ns==scope.start_ns&&f.end_ns==scope.end_ns)
                found.push_back(i);
        }
        const auto* identity_scope=observation_scope(scope.observation);
        const auto wanted=identity_scope?int_at(*identity_scope,"do_frame_vsync_id"):std::optional<I>{};
        if(wanted&&*wanted>=0)found.erase(std::remove_if(found.begin(),found.end(),[&](std::size_t i){return plan.frames->rows[i].frame_identity!=*wanted;}),found.end());
        std::sort(found.begin(),found.end());found.erase(std::unique(found.begin(),found.end()),found.end());
        if(found.size()!=1)continue;
        const auto f=found.front();
        target_frames[s]=f;
        if(reverse_cards&&first_string(sources.entries.at(scope.source_index).descriptor,{"side","role"})=="baseline")
            baseline_scopes.emplace(f,s);
    }
    if(reverse_cards)for(std::size_t i=0;i<prepared.size();++i)
        if(int_at(prepared[i],"_detection_state")==1&&!baseline_scopes.count(i)&&
           first_string(sources.entries.at(plan.frames->rows[i].source_index).descriptor,{"side","role"})=="baseline")
            occupied_baseline.insert(key(prepared[i]));
    const auto run_direction=[&](bool reverse,const MatchingDemand& demand,FrameMatchPlan& result) {
    const auto owner=reverse?"baseline":"target";
    const auto peer=reverse?"target":"baseline";
    using Group=std::tuple<std::string,std::string,std::string,int>;struct Members {std::set<std::size_t> targets,baselines,display_only;std::vector<std::size_t> scopes;bool operation=false;bool reference=false;};std::map<Group,Members> groups;std::vector<Group> group_order;std::set<Group> scheduled_groups;
    std::vector<std::string> identities(prepared.size());std::map<std::pair<std::size_t,std::string>,const OperationRecord*> records;for(const auto& record:operations.operations)records[{record.source_index,record.identity}]=&record;
    std::map<std::pair<std::size_t,std::int64_t>,std::set<std::string>> scope_applications;for(const auto& scope:plan.scopes){const auto app=first_string(*observation_scope(scope.observation),{"application","application_name","app_name"});if(!app.empty())scope_applications[{scope.source_index,scope.tid}].insert(app);}
    const auto application_for=[&](std::size_t i){
        const auto& frame=plan.frames->rows[i];
        const auto binding=operations.frame_operation_keys.find(i);
        if(binding!=operations.frame_operation_keys.end()){
            const auto& record=operations.operations[binding->second];
            const auto app=first_string(record.scope,{"application","application_name","app_name"});
            if(app.empty()||app=="main"||app.size()==facts::package_comm_length){
                const auto& owners=record.frame_owners;
                const auto owner=owners.find({frame.frame_platform,frame.tid});
                if(owner!=owners.end()&&str(owner->second,"status")=="resolved_process"){
                    const auto process=str(owner->second,"application");
                    if(app.empty()||facts::private_comm(app)||app=="main"||
                       facts::same_application(app,process))return process;
                }
                const auto recorded=matching_application(prepared[i]);
                if(recorded.size()>facts::package_comm_length&&
                   (app.empty()||app=="main"||facts::same_application(app,recorded)))return recorded;
            }
            if(!app.empty())return app;
        }
        const auto observed=scope_applications.find({frame.source_index,frame.tid});if(observed!=scope_applications.end()&&observed->second.size()==1)return *observed->second.begin();
        const auto recorded=frame.application_code>=0?plan.frames->applications.at(frame.application_code):std::string();
        if(facts::package_label(recorded)||perfsage::unit::render_service_name(&recorded))return recorded;
        return matching_application(prepared[i]);
    };
    const auto* radar_config=get(input,"config");
    const auto* detection=radar_config?get(*radar_config,"jank_detection"):nullptr;
    const auto detection_mode=detection?str(*detection,"mode"):std::string();
    const bool radar_mode=detection_mode=="jank_event_sync";
    const auto frame_family=[&](std::size_t index) {
        const auto& row=plan.frames->rows[index];
        if(radar_mode&&row.frame_platform==2&&row.application_code>=0&&
           plan.frames->applications[std::size_t(row.application_code)]=="render_service")return 3;
        return (radar_mode||sources.entries[row.source_index].descriptor.at("auto_frame_groups").integer())?int(row.frame_platform):0;
    };
    const auto thread_for=[&](std::size_t i) {
        if(!cleanup_policy&&!truthy(get(input,"frame_thread_name_matching")))return std::string();
        const auto& frame=plan.frames->rows[i];const auto source=sources.acquire(frame.source_index);
        if(cleanup_policy)return std::to_string(frame.frame_platform);
        const auto* name=source.store?source.store->thread_name(frame.tid):nullptr;
        return name&&!name->empty()&&*name!="<...>"?*name+"\x1f"+std::to_string(frame.frame_platform):"unavailable:"+std::to_string(frame.source_index)+":"+std::to_string(frame.tid);
    };
    for(std::size_t i=0;i<prepared.size();++i){const auto& frame=plan.frames->rows[i];identities[i]=operations.match_key(i);if(const auto binding=operations.frame_operation_keys.find(i);binding!=operations.frame_operation_keys.end())attach_context_operation(prepared[i],operations.operations.at(binding->second));if(identities[i].empty()||(cleanup_policy&&!demand.candidates[i]))continue;const auto app=application_for(i);if(app.empty())continue;auto& group=groups[{app,identities[i],thread_for(i),frame_family(i)}];group.operation=true;const auto side=first_string(sources.entries.at(frame.source_index).descriptor,{"side","role"});if(side==owner)group.targets.insert(i);else if(side==peer)group.baselines.insert(i);}
    for(const auto i:demand.display_only) {
        groups[{application_for(i),identities[i],thread_for(i),frame_family(i)}].display_only.insert(i);
    }
    // The operation key includes the declared application. A window may
    // resolve a short name or "main" in just one capture. Keep scoring
    // groups exact and let drawing_runs check actual owners per side.
    using DrawingGroup=std::tuple<std::string_view,std::string_view,int>;
    std::map<DrawingGroup,std::vector<const Members*>> drawing_groups;
    const auto drawing_bucket=[](const Group& group) {
        return DrawingGroup{std::get<1>(group),std::get<2>(group),std::get<3>(group)};
    };
    if(cleanup_policy)for(const auto& [group,members]:groups)
        drawing_groups[drawing_bucket(group)].push_back(&members);
    PublishedDrawings published;
    std::vector<std::size_t> target_sources,baseline_sources;for(std::size_t i=0;i<sources.entries.size();++i){const auto side=first_string(sources.entries.at(i).descriptor,{"side","role"});if(side==owner)target_sources.push_back(i);if(side==peer)baseline_sources.push_back(i);}
    // The legacy explicit two-source fallback is a run-level contract. One
    // business-scoped metric/catalog row forbids inventing an unscoped pair
    // for another metric in the same run.
    const auto has_business=[](const V& scope){
        for(const auto* field:{"test_case","test_case_name","test_scene_name","operation","operation_name",
                "atom_scene_operation","execution_id","test_case_execution_id","test_scene_trial_id"})
            if(!scalar_key(get(scope,field)).empty())return true;
        return false;
    };
    bool run_business_scoped=false;
    for(const auto& metric:plan.metrics.items())run_business_scoped|=has_business(copy(get(metric,"scope")));
    const V* local=get(input,"local_scopes");
    if(!array(local))if(const auto* manifest=get(input,"manifest"))local=get(*manifest,"local_scopes");
    if(const auto* scopes=array(local))for(const auto& scope:*scopes)run_business_scoped|=has_business(scope);
    for(const auto& [s,f]:target_frames) {
        const auto& scope=plan.scopes[s];
        if(first_string(sources.entries.at(scope.source_index).descriptor,{"side","role"})!=owner)continue;
        if(reverse&&result.by_target_scope.count(s))continue;
        if(!str(*observation_scope(scope.observation),"frame_comparison_basis").empty())continue;
        if(cleanup_policy&&identities[f].empty())continue;const auto app=application_for(f);if(app.empty())continue;if(!identities[f].empty()){const Group group_key{app,identities[f],thread_for(f),frame_family(f)};groups[group_key].scopes.push_back(s);if(scheduled_groups.insert(group_key).second)group_order.push_back(group_key);continue;}
        std::vector<std::size_t> paired_scopes;
        if(!reverse)paired_scopes=matching_baseline_scopes(plan,s,input);
        else for(std::size_t t=0;t<plan.scopes.size();++t) {
            if(first_string(sources.entries.at(plan.scopes[t].source_index).descriptor,{"side","role"})!=peer)continue;
            const auto pairs=matching_baseline_scopes(plan,t,input);
            if(std::find(pairs.begin(),pairs.end(),s)!=pairs.end())paired_scopes.push_back(t);
        }
        if(!paired_scopes.empty()){
            for(const auto baseline_scope:paired_scopes){if(baseline_scope>=plan.scopes.size())continue;const auto& base=plan.scopes[baseline_scope];const auto* target_business=observation_scope(scope.observation);const auto* base_business=observation_scope(base.observation);A dimensions;
                const auto dimension=[&](std::initializer_list<const char*> fields){auto value=first_string(*target_business,fields);if(value.empty())value=first_string(*base_business,fields);dimensions.emplace_back(value);};dimension({"application","application_name","app_name"});dimension({"test_case","test_case_name","test_scene_name"});dimension({"test_case_execution_id","execution","execution_id","test_case_id","test_scene_trial_id","trial_id"});dimension({"operation_index","operation_ordinal","operation_id","operation","operation_name"});
                const Group group_key{app,"metric:"+std::to_string(scope.source_index)+":"+std::to_string(base.source_index)+":"+V(dimensions).json(),thread_for(f),frame_family(f)};auto& group=groups[group_key];group.scopes.push_back(s);if(scheduled_groups.insert(group_key).second)group_order.push_back(group_key);
                for(std::size_t i=0;i<prepared.size();++i){const auto& row=plan.frames->rows[i];if(frame_family(i)!=frame_family(f))continue;if(row.source_index==scope.source_index&&row.tid==scope.tid)group.targets.insert(i);if(row.source_index==base.source_index&&row.tid==base.tid)group.baselines.insert(i);}
            }
            continue;
        }
        if(!run_business_scoped&&target_sources.size()==1&&baseline_sources.size()==1){const Group group_key{app,"explicit_source_pair",thread_for(f),frame_family(f)};auto& group=groups[group_key];group.scopes.push_back(s);if(scheduled_groups.insert(group_key).second)group_order.push_back(group_key);for(std::size_t i=0;i<prepared.size();++i){const auto& other=plan.frames->rows[i];if(frame_family(i)!=frame_family(f))continue;const auto recorded=application_for(i);if(recorded!=app&&!(recorded.size()==15&&app.size()>=15&&app.compare(app.size()-15,15,recorded)==0))continue;if(other.source_index==target_sources.front())group.targets.insert(i);if(other.source_index==baseline_sources.front())group.baselines.insert(i);}}
    }
    V history=copy(get(input,"frame_marker_history"));if(!object(&history))history=V::object();std::set<std::string> seen_batches;if(const auto* prior=array(get(input,"frame_marker_batches")))for(const auto& digest:*prior)seen_batches.insert(string(&digest));
    // Missing execution IDs never borrow another execution, including references.
    std::stable_partition(group_order.begin(),group_order.end(),[&](const auto& group){return !groups.at(group).reference;});
    step="populate_frame_groups";
    std::map<std::size_t,std::pair<std::string,std::string>> routes_by_scope;
    std::map<std::size_t,V> contexts_by_scope;
    std::map<std::size_t,V> failures_by_scope;
    std::map<std::size_t,V> ranked_candidates_by_scope;
    std::set<std::size_t> completed;std::size_t aligned=0;for(const auto& ordered_key:group_order){auto& entry=*groups.find(ordered_key);auto& members=entry.second;if(members.scopes.empty()||members.targets.empty()||members.baselines.empty())continue;A a,b;std::map<std::string,std::size_t> by_key;const auto populate=[&](const auto& indices,A& population){std::map<std::size_t,double> origins,operation_spans;bool aligned_clocks=true;double wall_origin=std::numeric_limits<double>::infinity();for(const auto i:indices){const auto& frame=plan.frames->rows[i];if(!members.operation)continue;const auto window=operations.frame_operation_keys.at(i);const auto found=records.find({frame.source_index,operations.operation_key(i)});if(found==records.end()||!found->second->start_ns)continue;origins[window]=double(*found->second->start_ns)/1000.;if(found->second->end_ns&&*found->second->end_ns>*found->second->start_ns)operation_spans[window]=double(*found->second->end_ns-*found->second->start_ns)/1000.;const auto& clock=sources.entries.at(frame.source_index).descriptor.at("clock_alignment");aligned_clocks=aligned_clocks&&str(clock,"status")=="aligned"&&int_at(clock,"uncertainty_ns").value_or(-1)==0;wall_origin=std::min(wall_origin,origins[window]+value(clock,"offset_ns")/1000.);}if(members.operation&&!aligned_clocks){wall_origin=std::numeric_limits<double>::infinity();for(const auto& o:origins)wall_origin=std::min(wall_origin,o.second);}if(!cleanup_policy)for(auto& o:origins)o.second=wall_origin-(aligned_clocks?value(sources.entries.at(operations.operations.at(o.first).source_index).descriptor.at("clock_alignment"),"offset_ns")/1000.:0.);
        for(const auto i:indices){auto row=prepared[i];if(!run_business_scoped&&target_sources.size()==1&&baseline_sources.size()==1)row["_matching_explicit_source_pair"]=true;if(event_priority)row["_event_priority_matching"]=true;row["app_name"]=std::get<0>(entry.first);if(!cleanup_policy)row["process_name"]=std::get<0>(entry.first);row["_exact_operation_population"]=members.operation;if(members.reference)row["_reference_only_population"]=true;if(members.operation){const auto window=operations.frame_operation_keys.at(i);const auto origin=origins.find(window);row["_matching_window"]=I(window);if(origin==origins.end())continue;row["kernel_time"]=value(row,"kernel_time")-origin->second;row["_operation_offset_us"]=value(row,"kernel_time");row["_matching_operation_time_bound"]=true;if(const auto span=operation_spans.find(window);span!=operation_spans.end())row["_matching_operation_duration_us"]=span->second;}by_key[key(row)]=i;population.push_back(std::move(row));}
        std::stable_sort(population.begin(),population.end(),[](const V& x,const V& y){return std::make_tuple(value(x,"kernel_time"),str(x,"_vnext_source_id"),int_at(x,"thread_id").value_or(0))<std::make_tuple(value(y,"kernel_time"),str(y,"_vnext_source_id"),int_at(y,"thread_id").value_or(0));});std::map<std::tuple<std::size_t,I,I>,A> per_source;
        for(auto& row:population) {
            const auto& physical=plan.frames->rows[by_key.at(key(row))];
            if(members.operation&&detection_mode=="frame_duration")
                row["_detected_duration_ms"]=double(physical.end_ns-physical.start_ns)/1e6;
            per_source[{physical.source_index,*int_at(row,"thread_id"),int_at(row,"_matching_window").value_or(-1)}].push_back(std::move(row));
        }
        population.clear();
        for(auto& group:per_source) {
            const auto [source_index,tid,window]=group.first;
            // Detailed and count-only callbacks are enriched in different passes.
            // Use the complete physical lane for both frames and event offsets.
            const auto origin=members.operation?origins.at(window):value(group.second.front(),"kernel_time");
            if(!members.operation)for(auto& callback:group.second)
                callback["_operation_offset_us"]=value(callback,"kernel_time")-origin;
            const auto store_lease=sources.acquire(source_index);
            if(store_lease.store&&!members.reference) {
                const auto& descriptor=sources.entries.at(source_index).descriptor;
                const V business=members.operation?operations.operations.at(window).scope:
                    copy(observation_scope(plan.scopes[members.scopes.front()].observation));
                const auto events=provider_for(input,first_string(descriptor,{"source_id","id"}),
                    first_string(descriptor,{"side","role"}),business);
                annotate_events(group.second,events,*store_lease.store,std::get<0>(entry.first),
                    {tid},origin,members.operation,plan.frames->harmony_animations.at(source_index));
            }
            for(auto& row:group.second)population.push_back(std::move(row));
        }
        std::stable_sort(population.begin(),population.end(),[](const V& x,const V& y){return value(x,"kernel_time")<value(y,"kernel_time");});};populate(members.targets,a);populate(members.baselines,b);if(a.empty()||b.empty())continue;A selected;std::map<std::string,std::size_t> scopes_by_key;for(const auto s:members.scopes){if(reverse_cards&&completed.count(s))continue;const auto i=target_frames.at(s);selected.emplace_back(key(prepared[i]));scopes_by_key[key(prepared[i])]=s;}
        if(selected.empty())continue;
        current=&plan.scopes.at(members.scopes.front());
        step="match_thread_populations";
        const auto profile_begin=marker_profiles.size();
        for(const auto* population:{&a,&b})for(const auto* role:{"main","render"}){
            const auto* field=std::string(role)=="main"?"_behavior_profile":"_render_behavior_profile";A profile_rows;
            for(const auto& f:*population){const auto* own=object(get(f,field));if(!own)continue;A names;for(const auto& pair:*own)names.emplace_back(pair.first);profile_rows.emplace_back(O{{"trace_path_id",copy(get(f,"trace_path_id"))},{"thread_id",copy(get(f,"thread_id"))},{"_vnext_start_ns",copy(get(f,"_vnext_start_ns"))},{"kernel_time",copy(get(f,"kernel_time"))},{"names",std::move(names)}});}
            if(!profile_rows.empty())marker_profiles.emplace_back(O{{"app",std::get<0>(entry.first)},{"role",role},{"frames",std::move(profile_rows)}});
        }
        const bool radar_priority=str(input.at("config").at("jank_detection"),"mode")=="jank_event_sync";
        std::array<A,2> display_only;
        const auto siblings=drawing_groups.find(drawing_bucket(entry.first));
        if(siblings!=drawing_groups.end()&&siblings->second.size()>1) {
            auto extra=members.display_only;
            std::set<std::size_t> peers;
            for(const auto* sibling:siblings->second) {
                if(sibling==&members)continue;
                extra.insert(sibling->targets.begin(),sibling->targets.end());
                extra.insert(sibling->display_only.begin(),sibling->display_only.end());
                peers.insert(sibling->baselines.begin(),sibling->baselines.end());
            }
            populate(extra,display_only[0]);
            populate(peers,display_only[1]);
        } else if(!members.display_only.empty())populate(members.display_only,display_only[0]);
        const auto contract=cleanup_policy?
            match_thread_populations(std::move(a),std::move(b),std::move(display_only),published,selected,history,control,audit_budget,prefer_longer,event_priority,radar_priority,occupied_baseline,drawing_audit,joined,unified_cards):
            match_frame_population_impl(a,b,selected,history,control,audit_budget,prefer_longer,event_priority,false,radar_priority,&occupied_baseline,nullptr,unified_cards);
        // Explicit Trace pairs and metric groups also produce ranked frames without an operation catalogue.
        step="project_frame_matches";
        if(const auto* lists=array(get(contract,"candidates")))for(const auto& list:*lists) {
            const auto target=scopes_by_key.find(str(list,"target_frame_key"));
            const auto* ranked=array(get(list,"candidates"));
            if(target==scopes_by_key.end()||!ranked||ranked->empty())continue;
            A candidates;
            for(std::size_t rank=0;rank<ranked->size();++rank) {
                const auto& candidate=ranked->at(rank);
                const auto index=by_key.find(str(candidate,"baseline_frame_key"));
                if(index==by_key.end())continue;
                const auto& frame=plan.frames->rows[index->second];
                const auto& descriptor=sources.entries.at(frame.source_index).descriptor;
                const auto operation=records.find({frame.source_index,operations.operation_key(index->second)});
                const auto execution=operation==records.end()?first_string(descriptor,{"test_case_execution_id","execution_id"}):
                    first_string(operation->second->scope,{"test_case_execution_id","execution_id"});
                candidates.emplace_back(O{{"source_id",first_string(descriptor,{"source_id","id"})},
                    {"side",peer},{"execution_id",execution},
                    {"thread_id",frame.tid},{"frame_id",frame.frame_identity},
                    {"start_ns",frame.start_ns},{"end_ns",frame.end_ns},
                    {"rank",I(rank+1)},{"baseline_priority",candidate.at("baseline_priority")},{"score",copy(get(candidate,"score"))},
                    {"state",int_at(prepared[index->second],"_detection_state").value_or(frame.detection_state)}});
            }
            if(!candidates.empty())ranked_candidates_by_scope.try_emplace(target->second,std::move(candidates));
        }
        if(const auto* failures=array(get(contract,"unmatched_evidence")))for(const auto& failure:*failures) {
            const auto found=scopes_by_key.find(str(failure,"target_frame_key"));
            if(found==scopes_by_key.end())continue;
            auto& saved=failures_by_scope[found->second];
            saved=O{{"reason",failure.at("reason")}};
            if(const auto* behavior=get(failure,"operation_behavior"))saved["operation_behavior"]=*behavior;
            if(const auto* context=get(failure,"codrax_context");context&&!context->null())contexts_by_scope[found->second]=*context;
        }
        if(cleanup_policy)if(const auto* candidates=array(get(contract,"candidates")))for(const auto& candidate:*candidates) {
            const auto scope=scopes_by_key.find(str(candidate,"target_frame_key"));
            if(scope!=scopes_by_key.end())routes_by_scope[scope->second]={str(candidate,"matching_route"),str(candidate,"route_reason")};
        }
        std::string audit_group_id;
        if(!reverse) {
        auto group_cost=audit_object_cost({"group_id","application","operation_identity","population_model","target_frame_count","baseline_frame_count","selected_target_count","algorithm_detail","mechanism_examined"});
        group_cost.add(audit_value_cost(contract.at("algorithm")));group_cost.add(audit_string_cost(std::get<0>(entry.first)));
        group_cost.add(audit_string_cost("0000000000000000000000000000000000000000000000000000000000000000"));
        group_cost.add(audit_string_cost(members.operation?"exact_operation":"metric_or_explicit_source_pair"));
        group_cost.add(audit_string_cost(std::get<1>(entry.first)));
        // Hash inputs are copied only after their temporary capacity is prepaid.
        auto hash_cost=audit_value_cost(V());for(const auto& key:selected)hash_cost.add(audit_value_cost(key));
        if(selected.size()>audit_records_limit)hash_cost.valid=false;
        else hash_cost.memory+=2*(selected.size()+3)*sizeof(V);
        hash_cost.add(audit_string_cost(std::get<0>(entry.first)));hash_cost.add(audit_string_cost(std::get<1>(entry.first)));
        if(group_audits.size()<audit_records_limit&&audit_budget.admit(group_cost,6)&&audit_budget.admit(hash_cost,1)) {
            audit_group_id=stable_integer_identity("frame-matching-audit-group",A{std::get<0>(entry.first),std::get<1>(entry.first),selected});
            group_audits.emplace_back(O{{"group_id",audit_group_id},{"application",std::get<0>(entry.first)},{"operation_identity",std::get<1>(entry.first)},
                {"population_model",members.operation?"exact_operation":"metric_or_explicit_source_pair"},
                {"target_frame_count",copy(get(contract,"target_frame_count"))},{"baseline_frame_count",copy(get(contract,"baseline_frame_count"))},
                {"selected_target_count",I(selected.size())},{"algorithm_detail",copy(get(contract,"algorithm"))},{"mechanism_examined",V()}});
        }else ++omitted_groups;
        if(const auto* rejected=array(get(contract,"unmatched_evidence")))for(const auto& item:*rejected){
            const auto scope=scopes_by_key.find(str(item,"target_frame_key"));if(scope==scopes_by_key.end())continue;
            V audit_item=O{};for(const auto& field:*object(&item))if(field.first!="codrax_context")audit_item[field.first]=field.second;auto cost=audit_value_cost(audit_item);cost.add(audit_object_cost({"target_observation_id","group_id"}));
            if(const auto* identity=get(plan.scopes[scope->second].observation,"observation_id"))cost.add(audit_value_cost(*identity));
            else cost.add(audit_string_cost("0000000000000000000000000000000000000000000000000000000000000000"));
            cost.add(audit_string_cost(audit_group_id));
            if(rejected_audits.size()>=audit_records_limit||!audit_budget.admit(cost,6)){++omitted_rejections;continue;}
            auto detail=std::move(audit_item);detail["target_observation_id"]=observation_id(plan.scopes[scope->second].observation);detail["group_id"]=audit_group_id.empty()?V():V(audit_group_id);
            nested_audit_truncated|=truthy(get(detail,"truncated"));
            rejected_audits.push_back(std::move(detail));
        }
        }
        A prior_batches,new_profiles;for(const auto& digest:seen_batches)prior_batches.emplace_back(digest);
        for(std::size_t profile_index=profile_begin;profile_index<marker_profiles.size();++profile_index) {
            auto& batch=marker_profiles[profile_index];const auto digest=frame_marker_profile_digest(batch);
            batch["digest"]=digest;new_profiles.push_back(batch);seen_batches.insert(digest);
        }
        history=effective_frame_marker_history(std::move(history),prior_batches,new_profiles);
        ++aligned;if(const auto* matches=array(get(contract,"matches")))for(const auto& match:*matches){const auto target=scopes_by_key.find(str(match,"target_frame_key"));const auto base=by_key.find(str(match,"baseline_frame_key"));if(target==scopes_by_key.end()||base==by_key.end())continue;const auto& frame=plan.frames->rows[base->second];const auto detection_state=int_at(prepared[base->second],"_detection_state").value_or(frame.detection_state);const auto& source=sources.acquire(frame.source_index);if(detection_state<0)continue;
            auto capture_extension=std::filesystem::u8path(str(source.descriptor,"path")).extension().u8string();std::transform(capture_extension.begin(),capture_extension.end(),capture_extension.begin(),[](unsigned char c){return char(std::tolower(c));});if(!members.operation&&(capture_extension==".ftrace"||capture_extension==".systrace"||capture_extension==".trace")){const auto target_index=target_frames.at(target->second);const auto& tf=plan.frames->rows[target_index];const auto ts_lease=sources.acquire(tf.source_index);const auto* ts=ts_lease.store;const auto* bs=source.store;bool capture_missing=false;if(ts&&bs&&bs->last>0)for(const auto* marker:{"ActivityResume","ActivityStart","bindApplication"}){std::optional<std::int64_t> ta,ba;for(const auto& call:ts->function_rows(tf.tid))if(call.name()==marker&&call.start()<=tf.start_ns)ta=std::max(ta.value_or(call.start()),call.start());for(const auto& call:bs->function_rows(frame.tid))if(call.name()==marker&&call.start()<=bs->last)ba=std::max(ba.value_or(call.start()),call.start());if(ta&&ba){capture_missing=tf.start_ns-*ta>bs->last-*ba+100000000;break;}}if(capture_missing&&!event_priority){V missing=O{{"target_observation_id",observation_id(plan.scopes[target->second].observation)},{"status","unmatched"},{"reason","baseline_capture_not_covered"}};rows.push_back(missing);result.by_target_scope[target->second]=missing;completed.insert(target->second);counts["unmatched"]=counts.at("unmatched").integer()+1;continue;}}
            const auto sid=first_string(source.descriptor,{"source_id","id"});
            const auto reference_id=stable_integer_identity(reverse?"target-frame-reference":"baseline-frame-reference",A{sid,frame.tid,frame.source_call,frame.start_ns,frame.end_ns});const auto status=detection_state==1?"baseline_jank":"baseline_normal";V row=O{};for(const auto* field:{"score","quality","reasons","reason_summary","pair_difference","match_basis","codrax_context","baseline_priority"})row[field]=copy(get(match,field));
            if(const auto candidates=ranked_candidates_by_scope.find(target->second);candidates!=ranked_candidates_by_scope.end())
                row["preanalysis_candidates"]=candidates->second;
            if(has(match,"selection_evidence"))row["selection_evidence"]=match.at("selection_evidence");
            if(has(match,"matching_route"))for(const auto* field:{"matching_route","route_reason"})row[field]=match.at(field);
            row["correspondence_use"]="matched";
            if(cleanup_policy) {
                row["target_thread_identity"]=matching_thread_identity(prepared[target_frames.at(target->second)]);
                row["baseline_thread_identity"]=matching_thread_identity(prepared[base->second]);
            }
            row["reference_scope"]=members.reference?"cross_execution":"same_execution";
            if(members.reference){row["route_reason"]="same_execution_baseline_unavailable";
                row["reason_summary"]="对应执行基线缺失，匹配其他执行的同操作基线帧";}
            if(reverse)row["direction"]="baseline_to_target";
            if(has(match,"selection_tier"))row["selection_tier"]=match.at("selection_tier");
            if(cleanup_policy) {
                const auto feature=[](const V& frame) {
                    const auto actual=*int_at(frame,"_vnext_end_ns")-*int_at(frame,"_vnext_start_ns");
                    const auto basis=str(frame,"_frame_window_basis");
                    const auto duration=int_at(frame,"_matching_duration_ns");
                    if(basis=="harmony_radar_frame")return O{{"actual_duration_ns",actual},
                        {"matching_duration_ns",*duration},{"duration_source","harmony_radar"},
                        {"matching_start_ns",frame.at("_harmony_start_ns")},{"matching_end_ns",frame.at("_frame_window_end_ns")},
                        {"reported_duration_ns",frame.at("_matching_severity_ns")},{"jank_frames",V()},
                        {"detection_state_origin","catalogue"}};
                    return O{{"actual_duration_ns",actual},{"matching_duration_ns",basis=="unavailable"?V():duration?V(*duration):V(actual)},
                        {"duration_source",basis=="unavailable"?"unavailable":jank_marker_window(basis)?"jank_frames":basis=="on_vsync_to_do_frame_end"?"on_vsync":basis=="previous_do_frame_end_to_do_frame_end"?"previous_do_frame_end":"actual_frame"},
                        {"jank_frames",copy(get(frame,"_matching_jank_frames"))},
                        {"detection_state_origin",has(frame,"_matching_state_origin")?frame.at("_matching_state_origin"):V("catalogue")}};
                };
                row["frame_duration_features"]=O{{"target",feature(prepared[target_frames.at(target->second)])},{"baseline",feature(prepared[base->second])}};
            }
            if(!reverse) {
            static const std::array<const char*,13> borrowed_fields{{"target_frame_key","baseline_frame_key","similarity_components","event_segment","position_evidence","position_conflict_baseline_frame_key","ambiguous","near_candidate_count","near_candidates_omitted","near_candidates_truncated","near_candidate_frame_keys","segment_basis","sequence_coverage"}};
            AuditCost row_cost=audit_object_cost({"target_frame_ref","baseline_frame_ref","anchor_evidence","sequence_coverage","match_audit_group_id","audit_evidence_status"});
            for(const auto* field:borrowed_fields)row_cost.add(audit_field_cost(field,get(match,field)?audit_value_cost(*get(match,field)):audit_scalar_cost()));
            row_cost.add(audit_frame_cost(prepared[target_frames.at(target->second)]));row_cost.add(audit_frame_cost(prepared[base->second]));
            row_cost.add(audit_object_cost({"target","baseline"}));
            row_cost.add(audit_string_cost(audit_group_id));row_cost.add(audit_string_cost("recorded"));
            // Anchor emitters borrow existing local evidence; no extra query.
            const auto& target_view=prepared[target_frames.at(target->second)];
            const auto& baseline_view=prepared[base->second];
            row_cost.add(audit_anchor_cost(target_view));row_cost.add(audit_anchor_cost(baseline_view));
            if(audit_budget.admit(row_cost,6)) {
                for(const auto* field:borrowed_fields)row[field]=copy(get(match,field));
                row["target_frame_ref"]=audit_frame_ref(target_view,"target");row["baseline_frame_ref"]=audit_frame_ref(baseline_view,"baseline");
                row["anchor_evidence"]=O{{"target",audit_anchors(target_view)},{"baseline",audit_anchors(baseline_view)}};
                for(const auto* side:{"target","baseline"})nested_audit_truncated|=truthy(get(row.at("anchor_evidence").at(side),"truncated"));
                nested_audit_truncated|=truthy(get(row,"near_candidates_truncated"));
                row["match_audit_group_id"]=audit_group_id.empty()?V():V(audit_group_id);row["audit_evidence_status"]="recorded";
                if(const auto* signal=array(get(match,"_key_event_signal"));signal&&signal->size()==3) {
                    const auto weight=number(&(*signal)[0]),time=number(&(*signal)[1]);
                    if(weight&&time&&object(get(row,"similarity_components"))) {
                        const auto score=value(match,"_sequence_score",value(match,"score"));
                        priority_diagnostics.push_back({rows.size(),*weight,*time,value(match,"_ranking_score",number(&(*signal)[2]).value_or(score))});
                    }
                }
            } else {
                ++omitted_rows;
                auto identity_cost=audit_object_cost({"target_frame_ref","baseline_frame_ref","audit_evidence_status"});
                for(const auto* field:{"target_frame_key","baseline_frame_key"})
                    if(const auto* key=get(match,field))identity_cost.add(audit_field_cost(field,audit_value_cost(*key)));
                identity_cost.add(audit_frame_cost(target_view));identity_cost.add(audit_frame_cost(baseline_view));
                identity_cost.add(audit_string_cost("identity_only"));
                if(audit_budget.admit(identity_cost,6)) {
                    for(const auto* field:{"target_frame_key","baseline_frame_key"})row[field]=copy(get(match,field));
                    row["target_frame_ref"]=audit_frame_ref(target_view,"target");
                    row["baseline_frame_ref"]=audit_frame_ref(baseline_view,"baseline");
                    row["audit_evidence_status"]="identity_only";
                }
            }
            }
            row["equivalent_baseline_frame_keys"]=get(match,"equivalent_baseline_frame_keys")?copy(get(match,"equivalent_baseline_frame_keys")):V(A{});row["target_observation_id"]=observation_id(plan.scopes[target->second].observation);row["baseline_observation_id"]=reference_id;row["status"]=status;rows.push_back(row);result.by_target_scope[target->second]=matching_business_row(row);completed.insert(target->second);counts[status]=counts.at(status).integer()+1;
            if(reverse_cards&&detection_state==1) {
                const auto counterpart=baseline_scopes.at(base->second);
                occupied_baseline.insert(key(prepared[base->second]));
                // Share identity evidence, but never invert a directional
                // explanation, context window, or candidate list as a fact.
                V mirror=O{{"direction","baseline_to_target"},
                    {"target_observation_id",observation_id(plan.scopes[counterpart].observation)},
                    {"baseline_observation_id",row.at("target_observation_id")},
                    {"status","baseline_jank"},{"correspondence_use","matched"},
                    {"reason_summary","双方丢帧统一配对"}};
                for(const auto* field:{"score","quality","baseline_priority","selection_tier","reference_scope","match_basis"})
                    if(has(row,field))mirror[field]=row.at(field);
                if(cleanup_policy) {
                    mirror["target_thread_identity"]=row.at("baseline_thread_identity");
                    mirror["baseline_thread_identity"]=row.at("target_thread_identity");
                    const auto& duration=row.at("frame_duration_features");
                    mirror["frame_duration_features"]=O{{"target",duration.at("baseline")},{"baseline",duration.at("target")}};
                }
                backward_plan.by_target_scope.emplace(counterpart,std::move(mirror));
            }
            V reference_scope=copy(observation_scope(plan.scopes[target->second].observation));
            if(!source.descriptor.at("application_platform_detection").null()&&frame.frame_platform==1)
                reference_scope["application_environment"]=source.descriptor.at("application_platform_detection").at("android_application_environment");
            if(auto* fields=std::get_if<O>(&reference_scope.data)) {
                fields->erase("frame_application");
                fields->erase("rs_attribution_cycle");
            }
            if(auto it=plan.frames->rs_cycles.find(base->second);it!=plan.frames->rs_cycles.end())
                reference_scope["rs_attribution_cycle"]=it->second.metadata(frame.frame_identity);
            if(members.operation){const auto baseline_record=records.find({frame.source_index,operations.operation_key(base->second)});if(baseline_record!=records.end()) {
                const auto& record=*baseline_record->second;
                if(const auto* fields=object(&record.scope))for(const auto& field:*fields)reference_scope[field.first]=field.second;
                const auto owner=record.frame_owners.find({frame.frame_platform,frame.tid});
                if(owner!=record.frame_owners.end()) {
                    reference_scope["frame_application"]=owner->second;
                    reference_scope["application_identity_source"]="operation_catalog";
                }
            }}
            if(!has(reference_scope,"application"))reference_scope["application"]=std::get<0>(entry.first);auto& object=std::get<O>(reference_scope.data);for(const auto* field:{"do_frame_vsync_id","vsync_id","frame_vsync_id","frame_ids"})object.erase(field);reference_scope["platform"]=prepared[base->second].at("_frame_platform");reference_scope[str(prepared[base->second],"_frame_platform")=="harmony"?"vsync_id":"do_frame_vsync_id"]=frame.frame_identity;V identity=O{{"observation_id",reference_id},{"metric_id",stable_integer_identity("frame-reference-metric",V(reference_id))},{"trace_id",std::filesystem::u8path(str(source.descriptor,"path")).stem().u8string()},{"sample_id",copy(get(metric_payload(plan.scopes[target->second].observation),"sample_id"))},{"metric_definition_id",copy(get(metric_payload(plan.scopes[target->second].observation),"metric_definition_id"))},{"source_id",sid},{"side",peer},{"purpose","baseline_frame_reference"},{"metric_kind","jank_reference"},{"count",detection_state==1?1:0},{"is_anomalous",detection_state==1},{"thread_id",frame.tid},{"frame_identity",frame.frame_identity},{"start_ns",frame.start_ns},{"end_ns",frame.end_ns},{"scope",reference_scope},{"match_status",status},{"analysis_depth","shallow"},{"top_function",str(prepared[base->second],"function_name")}};identity["operation_alignment"]=O{{"status",operations.operation_key(base->second).empty()?"unmatched":"matched"},{"reason",operations.alignment_reason(base->second)}};if(cleanup_policy){identity["selection_tier"]=copy(get(match,"selection_tier"));
                identity["correspondence_use"]="matched";}ScopeRequest request;request.source_index=frame.source_index;request.tid=frame.tid;request.ranges={{frame.tid,frame.start_ns,frame.end_ns}};request.profile="shallow";request.identity=identity;apply_baseline_jank_window(request,prepared[base->second]);identity=request.identity;bool duplicate=false;for(const auto& prior:result.references)if(str(prior.identity,"observation_id")==reference_id)duplicate=true;if(!duplicate){result.references.push_back(std::move(request));references.push_back(std::move(identity));}}
        current=nullptr;
        step="populate_frame_groups";
    }
    step="unmatched_frames";
    bool baseline_observed=false,baseline_frames_observed=false;
    const auto* source_counts=array(get(plan.frame_inventory,"source_counts"));
    for(const auto source:baseline_sources){
        const auto& entry=sources.entries.at(source);
        const auto* status=audit_borrow_text(get(entry.descriptor,"status"));
        if(!entry.store||(status&&*status!="observed"))continue;
        baseline_observed=true;if(source_counts&&source<source_counts->size())
            baseline_frames_observed|=int_at((*source_counts)[source],"frame_count").value_or(0)>0;
    }
    // Retain one directory row per distinct baseline producer, not every
    // callback. Rejected threads need no additional Trace or feature queries.
    using Producer=std::tuple<std::size_t,std::uint8_t,I,I>;
    std::map<std::string,std::map<Producer,std::size_t>> baseline_producers;
    if(cleanup_policy)for(std::size_t i=0;i<prepared.size();++i) {
        if(identities[i].empty())continue;
        const auto& frame=plan.frames->rows[i];
        if(first_string(sources.entries[frame.source_index].descriptor,{"side","role"})!=peer)continue;
        baseline_producers[identities[i]].emplace(Producer{operations.frame_operation_keys.at(i),
            frame.frame_platform,frame.tid,frame.application_code},i);
    }
    const auto producer_info=[&](std::size_t i) {
        const auto& frame=plan.frames->rows[i];
        const auto& descriptor=sources.entries[frame.source_index].descriptor;
        const auto& data=prepared[i];
        const auto platform=frame.frame_platform==2?"harmony":frame.frame_platform==1?
            (str(descriptor,"frame_platform")=="guest"?"guest":"aosp"):"unknown";
        return V(O{{"source_id",first_string(descriptor,{"source_id","id"})},
            {"recorded_application",frame.application_code>=0?V(plan.frames->applications.at(frame.application_code)):V()},
            {"inferred_application",copy(get(data,"_frame_application"))},
            {"thread_id",frame.tid},{"thread_name",copy(get(data,"thread_name"))},
            {"thread_role",copy(get(data,"thread_role"))},{"process_name",copy(get(data,"process_name"))},
            {"platform",platform},{"frame_type",frame_family(i)==3?"RS":frame.frame_platform==2?"ReceiveVsync":
                frame.frame_platform==1?"doFrame":"unknown"}});
    };
    const std::string own_name=reverse?"基线":"目标",peer_name=reverse?"目标":"基线";
    const std::map<std::string,std::string> labels={
        {"target_frame_not_located","无法在"+own_name+" Trace 中唯一定位该帧"},
        {"baseline_population_unavailable","缺少可用的"+peer_name+" Trace"},
        {"baseline_population_empty",peer_name+" Trace 未检测到帧"},
        {"target_thread_name_unavailable","缺少"+own_name+"线程名，无法确认线程对应关系"},
        {"baseline_thread_or_frame_type_unavailable_or_ambiguous",peer_name+"同次操作中没有平台、帧类型和线程均兼容的帧"},
        {"compatible_thread_sequence_unavailable",peer_name+"同次操作中没有兼容的线程序列"},
        {"no_comparable_drawing",peer_name+"绘制区间均与"+own_name+"行为不符"},
        {"drawing_region_mismatch",peer_name+"可比帧均位于绘制间断的另一侧"},
        {"event_position_mismatch","同一事件区间内没有满足位置和采集覆盖要求的可用"+peer_name+"帧"},
        {"event_segment_mismatch",peer_name+"可比帧均不在"+own_name+"帧对应的关键事件区间内"},
        {"baseline_state_unavailable","对应阶段内的"+peer_name+"帧检测状态均不可用"},
        {"baseline_candidates_occupied",reverse?"目标丢帧已参与统一配对，且没有可分配的目标正常帧":"符合条件的基线帧已全部分配给其他目标帧，不能重复使用"},
        {"order_or_candidate_ambiguity","候选帧未满足序列顺序和一对一分配要求"},
        {"insufficient_identity_or_position_evidence","候选帧的行为身份或事件位置证据不足"}};
    for(std::size_t s=0;s<plan.scopes.size();++s) {
        const auto& scope=plan.scopes[s];
        if(observation_metric_kind(scope.observation,scope.purpose)!="jank"||
           first_string(sources.entries.at(scope.source_index).descriptor,{"side","role"})!=owner||
           result.by_target_scope.count(s))continue;
        V row=O{{"target_observation_id",observation_id(scope.observation)},{"status","unmatched"},{"reason",target_frames.count(s)?"frame_matcher_no_reliable_pair":"target_frame_not_located"}};auto rejection_cost=audit_object_cost({"sub_reason"});rejection_cost.add(audit_string_cost("insufficient_identity_or_position_evidence"));
        current=&scope;
        std::string diagnostic=!target_frames.count(s)?"target_frame_not_located":!baseline_observed?"baseline_population_unavailable":
            !baseline_frames_observed?"baseline_population_empty":"no_compatible_candidates";
        if(target_frames.count(s)){const auto f=target_frames.at(s);if(baseline_frames_observed&&!identities[f].empty()){
            const auto g=groups.find({application_for(f),identities[f],thread_for(f),frame_family(f)});if(g==groups.end()||g->second.baselines.empty()) {
                diagnostic="no_same_operation_baseline";
                if(cleanup_policy) {
                    const auto& frame=plan.frames->rows[f];const auto source=sources.acquire(frame.source_index);
                    const auto* name=source.store?source.store->thread_name(frame.tid):nullptr;
                    if(!name||name->empty()||*name=="<...>")diagnostic="target_thread_name_unavailable";
                    else if(baseline_producers.count(identities[f]))
                        diagnostic="baseline_thread_or_frame_type_unavailable_or_ambiguous";
                }
            }
        }}
        const auto failure=failures_by_scope.find(s);
        if(failure!=failures_by_scope.end()){
            diagnostic=str(failure->second,"reason");
            if(reverse)row["reason"]=diagnostic;
        }
        if(cleanup_policy||audit_budget.admit(rejection_cost,6))row["sub_reason"]=diagnostic;else ++omitted_rows;
        auto basis=str(*observation_scope(scope.observation),"frame_comparison_basis");
        // A guest lane for a different app cannot supply a Harmony counterpart.
        if(basis.empty()&&target_frames.count(s)) {
            const auto f=target_frames.at(s);
            const auto peers=baseline_producers.find(identities[f]);
            if(peers!=baseline_producers.end()) {
                const auto app=matching_application(prepared[f]);
                bool same=false,other=false;
                for(const auto& [producer,i]:peers->second) {
                    if(app.empty()||!facts::same_application(app,matching_application(prepared[i])))continue;
                    if(plan.frames->rows[i].frame_platform==plan.frames->rows[f].frame_platform)same=true;
                    else other=true;
                }
                if(other&&!same)basis="business_step_only";
            }
        }
        if(!basis.empty()) {
            row["comparison_exclusion"]=basis;
            row["reason_summary"]=basis=="business_step_only"?"目标与基线帧平台不同":
                "两侧未确认对应应用，无法逐帧对比";
        } else if(diagnostic=="operation_behavior_mismatch") {
            const auto& evidence=failure->second.at("operation_behavior");
            row["operation_behavior"]=evidence;
            if(str(evidence,"signal")=="coverage")row["comparison_exclusion"]="no_frame_coverage";
            if(str(evidence,"signal")=="short_tail"||str(evidence,"signal")=="continued_tail")
                row["reason_summary"]=own_name+" "+fixed(value(evidence,"start_us")/1e6,2)+"–"+
                    fixed(value(evidence,"end_us")/1e6,2)+" 秒与"+peer_name+"绘制行为分离，"+
                    (str(evidence,"signal")=="short_tail"?own_name:peer_name)+"出现节奏转折并持续绘制极短帧，另一侧未出现对应转折。";
            else if(str(evidence,"signal")=="event_tail")
                row["reason_summary"]="同一对齐事件后，"+peer_name+"绘制到 "+fixed((value(evidence,"context_end_us")-
                    value(evidence,"context_start_us"))/1000.,1)+" ms，"+own_name+"停顿后在事件后 "+
                    fixed((value(evidence,"start_us")-value(evidence,"anchor_us"))/1000.,1)+" ms 重新绘制，"+peer_name+"无对应帧";
            else if(str(evidence,"signal")=="coverage")
                row["reason_summary"]=own_name+" "+fixed(value(evidence,"start_us")/1e6,2)+"–"+
                    fixed(value(evidence,"end_us")/1e6,2)+" 秒仍在绘制，按绘制节奏对齐后已超出"+peer_name+"观测范围，无法匹配。";
            else row["reason_summary"]=own_name+"在操作内 "+fixed(value(evidence,"start_us")/1e6,2)+"–"+
                fixed(value(evidence,"end_us")/1e6,2)+" 秒出现持续低绘制阶段（"+
                (str(evidence,"signal")=="density"?"绘制稀疏":"绘制负荷低")+"），"+peer_name+" "+
                fixed(value(evidence,"context_start_us")/1e6,2)+"–"+fixed(value(evidence,"context_end_us")/1e6,2)+
                " 秒持续绘制，无对应阶段。";
        } else if(cleanup_policy&&(diagnostic=="no_same_operation_baseline"||
                  (diagnostic=="baseline_population_empty"&&target_frames.count(s)&&
                   !identities[target_frames.at(s)].empty()))) {
            const auto f=target_frames.at(s);
            const auto& target=operations.operations.at(operations.frame_operation_keys.at(f));
            const auto& scope=target.scope;
            const auto execution=first_string(scope,{"test_case_execution_id","execution_id"});
            const auto name=first_string(scope,{"operation_name","atom_scene_operation","operation"});
            const auto action=operation_action_name(name);
            int level=0;
            for(const auto& base:operations.operations)if(base.side==peer) {
                if(first_string(base.scope,{"test_case_name","test_case","test_scene_name"})!=
                   first_string(scope,{"test_case_name","test_case","test_scene_name"}))continue;
                level=std::max(level,1);
                if(first_string(base.scope,{"test_case_execution_id","execution_id"})!=execution)continue;
                level=std::max(level,2);
                if(operation_action_name(first_string(base.scope,{"operation_name","atom_scene_operation","operation"}))!=action)continue;
                level=std::max(level,3);
                if(base.match_identity!=target.match_identity)continue;
                if(base.status=="observed"){level=5;break;}
                level=4;
            }
            if(level==0)row["comparison_exclusion"]="missing_case";
            else if(level==1)row["comparison_exclusion"]="missing_execution";
            else if(level==2)row["comparison_exclusion"]="missing_operation";
            else if(level==4)row["comparison_exclusion"]="operation_unbound";
            else if(level==5)row["comparison_exclusion"]="no_frame_coverage";
            if(level==0)row["reason_summary"]=peer_name+"缺少相同测试用例";
            else if(level==1)row["reason_summary"]=peer_name+"同用例下缺少相同执行 ID（"+execution+"）";
            else if(level==2)row["reason_summary"]=peer_name+"同执行 ID 下缺少同名操作“"+name+"”";
            else if(level==3)row["reason_summary"]="同次执行的应用或操作身份不一致";
            else if(level==4)row["reason_summary"]=peer_name+"操作“"+name+"”未绑定到有效 Trace 窗口，无法确认覆盖";
            else row["reason_summary"]=peer_name+"同次操作窗口内没有可用帧";
        } else {
            const auto label=labels.find(diagnostic);
            if(diagnostic=="baseline_population_empty")row["comparison_exclusion"]="no_frame_coverage";
            else if(diagnostic=="baseline_population_unavailable")row["comparison_exclusion"]="missing_trace";
            if(label!=labels.end())row["reason_summary"]=label->second;
            else if(cleanup_policy&&target_frames.count(s)&&identities[target_frames.at(s)].empty())
                row["reason_summary"]=own_name+"帧未能唯一归属到有效操作窗口";
            else row["reason_summary"]="没有同时满足帧状态可用、未占用和事件对应条件的"+peer_name+"帧";
        }
        if(cleanup_policy&&target_frames.count(s)) {
            const auto f=target_frames.at(s);
            const auto peers=baseline_producers.find(identities[f]);
            A details;
            std::vector<std::string> reasons;
            if(peers!=baseline_producers.end())for(const auto& entry:peers->second) {
                const auto i=entry.second;
                auto info=producer_info(i);
                const char* reason=nullptr;
                if(plan.frames->rows[f].frame_platform!=plan.frames->rows[i].frame_platform)
                    reason="目标与基线帧平台不同";
                else if(frame_family(f)!=frame_family(i))reason="目标与基线帧类型不同";
                else if(!facts::same_application(application_for(f),application_for(i)))reason="两侧操作的应用分组不同";
                else if(application_for(f).empty())reason="缺少操作应用分组";
                else reason=matching_thread_rejection(prepared[f],prepared[i],reverse);
                if(reason) {
                    info["rejection"]=reason;
                    if(std::find(reasons.begin(),reasons.end(),reason)==reasons.end())reasons.emplace_back(reason);
                }
                details.push_back(std::move(info));
            }
            if(basis.empty()&&(diagnostic=="baseline_thread_or_frame_type_unavailable_or_ambiguous"||
               diagnostic=="compatible_thread_sequence_unavailable")) {
                if(!reasons.empty())row["reason_summary"]=join(reasons);
            }
            row["matching_conditions"]=O{{"target",producer_info(f)},{"baselines",std::move(details)}};
        }
        if(cleanup_policy) {
            const auto route=routes_by_scope.find(s);
            row["matching_route"]=route==routes_by_scope.end()?"blocked":route->second.first;
            row["route_reason"]=route==routes_by_scope.end()?"same_operation_candidates_unavailable":route->second.second;
        }
        if(const auto context_entry=contexts_by_scope.find(s);context_entry!=contexts_by_scope.end())row["codrax_context"]=context_entry->second;
        else {
            const auto found=target_frames.find(s);
            auto seed=found==target_frames.end()?context_scope_seed(sources,scope,plan.frames.get(),operations):prepared.at(found->second);
            V baseline_seed;const V* material=nullptr;
            const auto operation=str(seed,"_matching_operation_key");
            const OperationRecord* candidate=nullptr;bool multiple=false;
            if(diagnostic!="operation_behavior_mismatch"&&!operation.empty())for(const auto& record:operations.operations)if(record.side==peer&&record.match_identity==operation) {
                if(candidate)multiple=true;
                candidate=&record;
            }
            if(candidate&&!multiple){baseline_seed=context_source_seed(sources,candidate->source_index,candidate);material=&baseline_seed;}
            else if(!run_business_scoped&&target_sources.size()==1&&baseline_sources.size()==1) {
                seed["_matching_explicit_source_pair"]=true;
                baseline_seed=context_source_seed(sources,baseline_sources.front());baseline_seed["_matching_explicit_source_pair"]=true;material=&baseline_seed;
            }
            auto context=normalized_trace_context(aligned_trace_context(seed,material),false);
            if(!context.null())row["codrax_context"]=std::move(context);
        }
        if(const auto candidates=ranked_candidates_by_scope.find(s);candidates!=ranked_candidates_by_scope.end())
            row["preanalysis_candidates"]=candidates->second;
        result.by_target_scope[s]=matching_business_row(row);
        if(!reverse){rows.push_back(std::move(row));counts["unmatched"]=counts.at("unmatched").integer()+1;}
    }
    current=nullptr;
    if(reverse) {
        finish_drawings(true);
        return;
    }
    step="priority_diagnostics";
    // Preserve existing frame keys, references and evidence before spending
    // any remaining audit capacity on the new continuous-priority diagnostics.
    // A new field may be omitted; it must never evict an older row's evidence.
    for(const auto& diagnostic:priority_diagnostics) {
        AuditCost extra;
        for(const auto* name:{"key_event_priority_weight","key_event_time_similarity","ranking_similarity"})
            extra.add(audit_field_cost(name,audit_scalar_cost()));
        if(!audit_budget.admit(extra,6)){nested_audit_truncated=true;continue;}
        auto& components=rows.at(diagnostic.row)["similarity_components"];
        components["key_event_priority_weight"]=diagnostic.weight;
        components["key_event_time_similarity"]=diagnostic.time;
        components["ranking_similarity"]=diagnostic.ranking;
    }
    output.document=O{{"schema","perfsage-vnext-frame-matching/1"},{"marker_profiles",std::move(marker_profiles)},{"algorithm","exact_operation_frame_correspondence/5-no-gate"},{"rows",std::move(rows)},{"baseline_references",std::move(references)},{"counts",std::move(counts)},{"target_jank_frames",std::int64_t(output.by_target_scope.size())},{"all_target_janks_attempted",true},{"aligned_groups",std::int64_t(aligned)},{"limitations",A{V("candidate_population_is_exact_operation_or_explicit_source_pair")}}};finish_audit();
    };
    run_direction(false,forward,output);
    if(unified_cards)output.document["matching_priority_policy"]="unified_behavior_then_event_position/17";
    if(reverse_cards) {
        if(backward_plan.by_target_scope.size()<baseline_janks) {
            step="reverse_frame_features";
            for(std::size_t i=0;i<prepared.size();++i)
                features_needed[i]=!features_needed[i]&&(cleanup_policy?backward.candidates[i]:
                    first_string(sources.entries[plan.frames->rows[i].source_index].descriptor,{"side","role"})=="target");
            enrich_frames(prepared,sources,plan,operations,control,refresh,features_needed,cleanup_policy);
            // Only normal target frames are eligible for the remaining baselines.
            occupied_baseline.clear();
            for(std::size_t i=0;i<prepared.size();++i)
                if(int_at(prepared[i],"_detection_state")==1)occupied_baseline.insert(key(prepared[i]));
            counts=O{{"baseline_jank",0},{"baseline_normal",0},{"unmatched",0}};
            run_direction(true,backward,backward_plan);
        }
        auto& matches=output.document["reverse_by_observation"];
        matches=O{};
        for(auto& [index,row]:backward_plan.by_target_scope)
            matches[observation_id(plan.scopes[index].observation)]=std::move(row);
        for(auto& request:backward_plan.references)output.references.push_back(std::move(request));
    }
    return output;
    } catch(const std::bad_variant_access& error) {
        std::string detail=std::string("value type mismatch: step=")+step;
        if(current)detail+=" target_source_id="+observation_source_id(current->observation)+
            " target_tid="+std::to_string(current->tid)+" first_target_ns="+std::to_string(current->start_ns);
        throw std::runtime_error(detail+" reason="+error.what());
    }
}
}
