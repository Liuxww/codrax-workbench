#include "unit_presentation.h"
#include <algorithm>
#include <stdexcept>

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
}
