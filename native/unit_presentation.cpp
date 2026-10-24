#include "unit_presentation.h"
#include "trace_source_metadata.h"
#include <algorithm>
#include <functional>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace perfsage::unit {
namespace {
using facts::Object;using facts::Array;
void check(const ControlView& c){if(c.cancelled&&*c.cancelled)throw std::runtime_error("presentation validation cancelled");}
bool flag(const Value& value){const auto* p=std::get_if<bool>(&value.data);return p&&*p;}
bool presented(const std::string& type){return type=="On-time Present"||type=="Early Present"||type=="Late Present";}
Value composition(const Value& app,const Value& display) {
    const I gpu=app.at("gpu_composition").integer(-1),buffer=app.at("is_buffer").integer(-1);
    const I output=display.null()?-1:display.at("gpu_composition").integer(-1);
    return Object{{"schema","aosp-composition-observation/1"},
        {"layer_client_composition",gpu==0||gpu==1?Value(gpu==1):Value()},
        {"display_gpu_composition",output==0||output==1?Value(output==1):Value()},
        {"application_update_kind",buffer==1?"buffer":buffer==0?"bufferless":"unknown"},
        {"layer_jank_type",app.at("jank_type")},
        {"display_jank_type",display.null()?Value():display.at("jank_type")},
        {"physical_display_identity","unavailable"},{"per_application_cpu_ns",Value()},
        {"per_application_gpu_ns",Value()},{"normal_classification",false},
        {"attribution_boundary","SurfaceFrame client-composition flag may cover any output; DisplayFrame token is not a physical display ID. Shared composition time is not divided among applications."},
        {"optimization_direction",gpu==1?
            "核对目标图层的 client composition 策略及实际特效变化；按同图层同内容验证，取得同 Fence 执行证据后再判断 GPU 成本":
            "保留上游合成分类；缺少每层工作和输出身份时，不推定 device composition、正常呈现或应用贡献时长"}};
}
}
FramePresentationIndex::FramePresentationIndex(const facts::Store& store,const ControlView& control):
    store_(&store),rows_(store.event_rows("frame_timeline")) {
    check(control);
    if(store.metadata.at("frame_timeline_clock").text()!="perfetto_trace_time")return;
    for(std::size_t i=0;i<rows_.size();++i) {
        if((i&1023u)==0)check(control);
        const auto row=rows_[i];const auto pid=row.at("pid").integer(-1),surface=row.at("surface_token").integer(-1),display=row.at("display_token").integer(-1);
        if(pid<=0||surface<0)continue;
        if(!flag(row.at("actual")))expected_[{row.at("upid").integer(-1),surface,display,row.at("layer_name").text()}].push_back(i);
        else if(surface>0)surfaces_[{pid,surface}].push_back(i);
        else if(display>0) {
            const auto& names=store.metadata.at("process_names");
            const auto* fields=std::get_if<Object>(&names.data);if(!fields)continue;
            const auto name=fields->find(std::to_string(pid));if(name==fields->end())continue;
            const auto text=name->second.text();
            if(text=="surfaceflinger"||text=="/system/bin/surfaceflinger")displays_[display].push_back(i);
        }
    }
    check(control);
}
Value FramePresentationIndex::validate(I pid,I token,I start,I end,const ControlView& control) const {
    check(control);Array layers;
    const auto found=surfaces_.find({pid,token});
    if(found!=surfaces_.end()&&start>=0&&end>start)for(const auto index:found->second) {
        check(control);const auto app=rows_[index];const I a=app.at("start_ns").integer(-1),b=app.at("end_ns").integer(-1);
        if(a>=end||(b>=0&&b<=start))continue;
        Value row=Object{{"surface_frame",app.project()},{"layer_name",app.at("layer_name")},
            {"surface_token",token},{"display_token",app.at("display_token")},
            {"presentation_status","unresolved"},{"presentation_claim",false},
            {"target_validation","operation_target_visibility_unresolved"},
            {"visual_jank_disposition","unresolved"}};
        row["composition_observation"]=composition(row.at("surface_frame"),Value());
        const auto type=app.at("present_type").text();
        if(type=="Dropped Frame") {row["presentation_status"]="dropped";layers.push_back(std::move(row));continue;}
        if(!facts::trace_integrity_complete(*store_)) {
            row["reason"]="trace_capture_integrity_incomplete";
            row["trace_integrity"]=store_->metadata.at("trace_integrity");
            layers.push_back(std::move(row));continue;
        }
        const auto display=displays_.find(app.at("display_token").integer(-1));
        // No nearest-timestamp fallback: token fan-out/reuse is ambiguous.
        if(display==displays_.end()||display->second.size()!=1||b<0||!presented(type)) {
            row["reason"]="missing_or_ambiguous_display_frame";layers.push_back(std::move(row));continue;
        }
        const auto output=rows_[display->second[0]];row["display_frame"]=output.project();
        row["composition_observation"]=composition(row.at("surface_frame"),row.at("display_frame"));
        const I signal=output.at("end_ns").integer(-1);
        const auto output_type=output.at("present_type").text();
        if(signal<b||signal<output.at("start_ns").integer()||signal>store_->last||!presented(output_type)) {
            row["reason"]="incomplete_or_invalid_display_presentation";layers.push_back(std::move(row));continue;
        }
        // Reject multiple app instances with the same token/layer, instead of
        // treating repeated cookies or reused PID values as the same content.
        std::size_t same_layer=0;
        for(const auto other:found->second)if(rows_[other].at("layer_name").text()==app.at("layer_name").text())++same_layer;
        if(same_layer!=1||app.at("layer_name").text().empty()) {
            row["reason"]="ambiguous_surface_instance";layers.push_back(std::move(row));continue;
        }
        row["presentation_status"]="presented";row["presentation_claim"]=true;
        row["present_ns"]=signal;row["timestamp_source"]="frame_timeline_display_actual_end";
        row["app_ready_ns"]=b;row["upstream_present_type"]=output_type;
        row["timeliness"]=app.at("prediction_type").text()=="Valid Prediction"&&
            output.at("prediction_type").text()=="Valid Prediction"?
            (type=="Late Present"||output_type=="Late Present"?"late":"on_time_or_early"):"unresolved_prediction";
        const auto expected=expected_.find({app.at("upid").integer(),token,app.at("display_token").integer(),app.at("layer_name").text()});
        if(expected!=expected_.end()&&expected->second.size()==1)
            row["expected_application_frame"]=rows_[expected->second[0]].project();
        const auto expected_display=expected_.find({output.at("upid").integer(),I(0),app.at("display_token").integer(),std::string()});
        if(expected_display!=expected_.end()&&expected_display->second.size()==1)
            row["expected_display_frame"]=rows_[expected_display->second[0]].project();
        // Expected slice end is a work deadline, not a physical present time.
        layers.push_back(std::move(row));
    }
    return Object{{"schema","frame-presentation/1"},{"status",layers.empty()?"unresolved":"observed"},
        {"layers",std::move(layers)},{"visual_jank_disposition","unresolved"},
        {"normal_classification",false},{"clock","perfetto_trace_time"}};
}
struct FramePresentationIndex::WindowIndex {
    std::vector<std::size_t> rows; // row indices sorted by (start, id)
    std::vector<I> starts,ends,tree; // tree: max end per segment
};
std::shared_ptr<const FramePresentationIndex::WindowIndex>
FramePresentationIndex::window_index(const ControlView& control) const {
    std::lock_guard<std::mutex> lock(window_mutex_);
    if(window_cache_)return window_cache_;
    auto index=std::make_shared<WindowIndex>();
    for(std::size_t i=0;i<rows_.size();++i) {
        if((i&1023u)==0)check(control);
        if(rows_[i].at("start_ns").integer(-1)<0)continue;
        index->rows.push_back(i);
    }
    std::stable_sort(index->rows.begin(),index->rows.end(),[&](std::size_t a,std::size_t b){
        const auto start_a=rows_[a].at("start_ns").integer(-1);
        const auto start_b=rows_[b].at("start_ns").integer(-1);
        if(start_a!=start_b)return start_a<start_b;
        return rows_[a].at("id").integer(-1)<rows_[b].at("id").integer(-1);
    });
    check(control);
    index->starts.resize(index->rows.size());
    index->ends.resize(index->rows.size());
    for(std::size_t i=0;i<index->rows.size();++i) {
        if((i&1023u)==0)check(control);
        index->starts[i]=rows_[index->rows[i]].at("start_ns").integer(-1);
        const I end=rows_[index->rows[i]].at("end_ns").integer(-1);
        index->ends[i]=end<0?(std::numeric_limits<I>::max)():end;
    }
    // Perfect binary max-end tree for ordered recursive interval retrieval.
    std::size_t leaf=1;while(leaf<index->rows.size())leaf<<=1;
    index->tree.assign(leaf*2,(std::numeric_limits<I>::min)());
    for(std::size_t i=0;i<index->ends.size();++i)index->tree[leaf+i]=index->ends[i];
    for(std::size_t i=leaf;i>1;--i) {
        if((i&255u)==0)check(control); // publish only a complete, uncancelled index
        index->tree[i-1]=std::max(index->tree[(i-1)*2],index->tree[(i-1)*2+1]);
    }
    check(control);
    window_cache_=index;
    return index;
}
Value FramePresentationIndex::window_facts(I start,I end,const std::string& source,
        std::size_t limit,const ControlView& control) const {
    check(control);
    const auto& capabilities=store_->metadata.at("fact_capabilities");
    const std::string capability=capabilities.null()?std::string():capabilities.at("frame_timeline").text();
    const auto clock=store_->metadata.at("frame_timeline_clock").text();
    std::string status="observed",reason="frame_timeline_rows_recorded";
    if(clock!="perfetto_trace_time") {
        status="unavailable";
        reason=clock.empty()?"frame_timeline_clock_not_recorded":"frame_timeline_clock_"+clock;
    } else if(capability.rfind("unavailable",0)==0) {
        status="unavailable";reason=capability;
    } else if(capability.rfind("invalid",0)==0||capability.rfind("not_exported",0)==0) {
        status="unavailable";reason=capability;
    } else if(rows_.size()==0&&capability.empty()) {
        status="unavailable";reason="frame_timeline_family_not_recorded";
    }
    std::vector<std::size_t> selected;
    bool truncated=false;
    std::size_t examined=0;
    if(status=="observed"&&start<end) {
        const auto index=window_index(control);
        const auto& order=index->rows;
        const auto& starts=index->starts;
        const std::size_t count=order.size();
        const std::size_t first=static_cast<std::size_t>(
            std::lower_bound(starts.begin(),starts.end(),start)-starts.begin());
        const std::size_t cap=limit+1;
        std::size_t nodes=0;
        // Rows starting before the window can still overlap it (long/open spans).
        // Segments whose max end is not after the window start are pruned.
        std::function<void(std::size_t,std::size_t,std::size_t)> collect_backward;
        collect_backward=[&](std::size_t node,std::size_t left,std::size_t right) {
            if((++nodes&255u)==0)check(control);
            if(left>=first||selected.size()>=cap||index->tree[node]<=start)return;
            if(right-left==1) {
                ++examined;
                if(left<count)selected.push_back(order[left]);
                return;
            }
            const auto middle=(left+right)/2;
            collect_backward(node*2,left,middle);
            collect_backward(node*2+1,middle,right);
        };
        if(count)collect_backward(1,0,(index->tree.size())/2);
        for(std::size_t position=first;position<count&&selected.size()<cap;++position) {
            if((position&255u)==0)check(control);
            if(starts[position]>=end)break;
            ++examined;
            if(index->ends[position]<=start)continue;
            selected.push_back(order[position]);
        }
        if(selected.size()>limit) {
            truncated=true;
            selected.resize(limit);
        }
    }
    check(control);
    std::vector<facts::Object> projected;
    for(const auto& position:selected) {
        check(control);
        const auto row=rows_[position];
        const I a=row.at("start_ns").integer(-1),b=row.at("end_ns").integer(-1);
        const I id=row.at("id").integer(-1),pid=row.at("pid").integer(-1),
            surface=row.at("surface_token").integer(0),display=row.at("display_token").integer(-1),
            upid=row.at("upid").integer(-1);
        const std::string layer=row.at("layer_name").text(),type=row.at("present_type").text();
        const bool actual=flag(row.at("actual"));
        const std::string presentation=!actual?"unresolved":type=="Dropped Frame"?"dropped":
            presented(type)?"presented":"unresolved";
        const std::string family=actual?"actual":"expected";
        const std::string identity=id>=0?"frame_timeline/"+source+"/"+family+"/"+std::to_string(id):
            "frame_timeline/"+source+"/"+family+"/"+std::to_string(upid)+"/"+
            std::to_string(surface)+"/"+std::to_string(display)+"/"+std::to_string(a);
        facts::Object out{{"actual",actual},{"surface_token",surface>=0?Value(surface):Value()},
            {"display_token",display>=0?Value(display):Value()},
            {"upid",upid>=0?Value(upid):Value()},{"pid",pid>=0?Value(pid):Value()},
            {"layer_name",layer.empty()?Value():Value(layer)},
            {"start_ns",a},{"end_ns",b>=0?Value(b):Value()},
            {"present_type",type.empty()?Value():Value(type)},
            {"prediction_type",row.at("prediction_type")},
            {"jank_type",row.at("jank_type")},
            {"gpu_composition",row.at("gpu_composition")},
            {"is_buffer",row.at("is_buffer")},
            {"source","frame_timeline"},{"clock_kind","trace"},{"time_domain","unknown"},
            {"timestamp_semantics",actual&&display>0?"frame_timeline_display_actual":"unknown"},
            {"presentation_status",presentation},{"presentation_claim",false},
            {"delivery_eligible",false},{"frame_timeline_ref",identity},
            {"layer_association_status","unresolved"}};
        projected.push_back(std::move(out));
    }
    // Token/layer fan-out is ambiguous, not a nearest-row match.
    std::map<std::tuple<I,I,std::string>,std::size_t> occurrences;
    for(const auto& row:projected)if(flag(row.at("actual"))) {
        const I surface=row.at("surface_token").integer(0);
        if(surface<=0)continue;
        ++occurrences[{row.at("pid").integer(-1),surface,row.at("layer_name").text()}];
    }
    for(auto& row:projected) {
        const I surface=row.at("surface_token").integer(0);
        const auto found=occurrences.find({row.at("pid").integer(-1),surface,row.at("layer_name").text()});
        if(flag(row.at("actual"))&&surface>0&&found!=occurrences.end())
            row["layer_association_status"]=found->second==1?"candidate":"ambiguous";
    }
    Array rows;
    for(auto& row:projected)rows.push_back(Value(std::move(row)));
    check(control);
    return Object{{"schema","frame-timeline-facts/1"},{"status",status},{"reason",reason},
        {"clock",clock.empty()?Value():Value(clock)},
        {"capability",capability.empty()?Value():Value(capability)},
        {"row_count",static_cast<I>(rows_.size())},{"rows",std::move(rows)},
        {"truncated",truncated},
        {"scan",Object{{"strategy","start_sorted_max_end_tree"},
            {"index_rows",static_cast<I>(rows_.size())},
            {"rows_examined",static_cast<I>(examined)}}}};
}
}
