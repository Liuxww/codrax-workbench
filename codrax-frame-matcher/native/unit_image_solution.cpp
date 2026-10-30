#include "unit_image_solution.h"
#include "unit_resource_solution_support.h"
#include "aosp_markers.h"
#include <string_view>

// Image preparation: three reviewed shapes only.
//  * BitmapFactory inSampleSize (RS1 bitmap-sampling-contract/1, unchanged).
//  * ImageDecoder target size, where the currently decoded output pixels and the
//    requested target pixels are both checked against the bound native call.
//  * Same-generation duplicate decode reuse, only with a complete reviewed key.
// No image cache, no image-loading framework, no new Trace query and no
// root-cause or statistic change. A contract constrains a prepared
// transformation; it can never supply a missing first-level mechanism.
namespace perfsage::unit {
namespace {
using namespace resource_solution_support;

// ATRACE_CALL in libs/hwui/jni/ImageDecoder.cpp (the synchronous JNI call behind
// ImageDecoder.decodeBitmap). BitmapFactory emits other names.
constexpr std::string_view decoder_jni_call="ImageDecoder_nDecodeBitmap";
// ATRACE_FORMAT around the concrete codec decode step in the same source file:
// its payload reports the pixels actually being decoded into.
constexpr std::string_view decoded_prefix="Decoding ";
constexpr std::string_view decoded_suffix=" bitmap";

bool digits(std::string_view& text,I& value) {
    std::size_t count=0;I result=0;
    while(count<text.size()&&text[count]>='0'&&text[count]<='9') {
        const I digit=static_cast<I>(text[count]-'0');
        // Measured dimensions stay inside a positive signed 32-bit range.
        if(result>(2147483647-digit)/10)return false;
        result=result*10+digit;++count;
    }
    if(!count)return false;
    text.remove_prefix(count);value=result;return true;
}
bool decoded_dimensions(std::string_view text,I& width,I& height) {
    if(text.size()<decoded_prefix.size()+decoded_suffix.size()+3)return false;
    if(text.substr(0,decoded_prefix.size())!=decoded_prefix)return false;
    text.remove_prefix(decoded_prefix.size());
    if(text.size()<decoded_suffix.size()||
       text.substr(text.size()-decoded_suffix.size())!=decoded_suffix)return false;
    text.remove_suffix(decoded_suffix.size());
    if(!digits(text,width)||text.empty()||text.front()!='x')return false;
    text.remove_prefix(1);
    if(!digits(text,height)||!text.empty())return false;
    return width>0&&height>0;
}

// The measured output size of one bound decode call. The marker must be a
// complete synchronous call of the same thread nested inside the bound JNI call.
// Component projections may repeat or clip the identical call, so identical
// pixel sizes are accepted while a different size is ambiguous.
struct OutputSize {
    bool found=false,ambiguous=false;
    I start=-1,end=-1,width=0,height=0;
};
void scan_output_size(const Value& f,I tid,I bound_start,I bound_end,OutputSize& out,const ControlView& c) {
    for(const auto& row:rows(at(at(f,"native_frame_work_facts"),"functions"))) {
        poll(c);
        if(at(row,"thread_id").integer(-1)!=tid)continue;
        const auto raw=at(row,"name").text();
        I width=0,height=0;
        if(!decoded_dimensions(perfsage::aosp::name(raw),width,height))continue;
        if(!yes(at(row,"marker_complete"))||!yes(at(row,"scheduler_coverage_complete"))||
           yes(at(row,"is_async"))||non_stack_marker(raw,yes(at(row,"async_marker"))))continue;
        const I start=at(row,"start_ns").integer(-1),end=at(row,"end_ns").integer(-1);
        if(start<bound_start||end>bound_end||end<=start)continue;
        if(out.found) {
            if(width!=out.width||height!=out.height)out.ambiguous=true;
            continue;
        }
        out.found=true;out.start=start;out.end=end;out.width=width;out.height=height;
    }
    for(const char* family:{"frame_components","aosp_frame_context_components"})
        for(const auto& part:rows(at(f,family)))
            scan_output_size(at(part,"finding"),tid,bound_start,bound_end,out,c);
}

// One complete ImageDecoder.decodeBitmap call plus its measured output pixels.
struct DecoderCall {
    const Value* call=nullptr;
    I width=0,height=0;
    I running=0;
};
bool bind_decode(const Value& f,I tid,const Value& binding,const ControlView& c,
                 DecoderCall& out,const char*& missing) {
    const auto* witness=call(f,tid,binding,c);
    if(!witness) {missing="image_decoder_decode_binding_missing";return false;}
    if(hitrace_name(at(*witness,"name").text())!=decoder_jni_call) {
        missing="image_decoder_wrong_api_binding";return false;
    }
    if(at(at(*witness,"states_ns"),"running").integer()<=0) {
        missing="image_decoder_decode_binding_missing";return false;
    }
    OutputSize size;
    scan_output_size(f,tid,at(*witness,"start_ns").integer(-1),at(*witness,"end_ns").integer(-1),size,c);
    if(!size.found||size.ambiguous) {missing="image_decoder_measured_output_size_missing";return false;}
    out.call=witness;out.width=size.width;out.height=size.height;
    out.running=at(at(*witness,"states_ns"),"running").integer();
    return true;
}

// Optional declaration text in front of the assigned identifier, e.g.
// "Bitmap " or "final Bitmap ". It is reviewed text, never computed here.
bool declaration_prefix(const Value& v) {
    const auto& value=at(v,"declaration_prefix");
    if(value.null())return true;
    const auto* text=std::get_if<std::string>(&value.data);
    if(!text||text->empty()||text->size()>64||text->back()!=' ')return false;
    bool start=true;
    for(const char x:*text) {
        if(x==' ') {
            if(start)return false;
            start=true;continue;
        }
        if(!start&&x>='0'&&x<='9') {start=false;continue;}
        if(!((x>='a'&&x<='z')||(x>='A'&&x<='Z')||x=='_'))return false;
        start=false;
    }
    return true;
}

// The declared target preserves the measured aspect ratio within half a pixel of
// independent rounding in both axes. Integer cross multiplication, no drift.
bool same_aspect(I width,I height,I measured_width,I measured_height) {
    const long double left=static_cast<long double>(width)*measured_height;
    const long double right=static_cast<long double>(height)*measured_width;
    const long double delta=left>right?left-right:right-left;
    return delta*2.0L<=static_cast<long double>(measured_width)+measured_height;
}

bool pixel_count(I width,I height,I& pixels) {
    if(width<=0||height<=0)return false;
    pixels=width*height;return true;
}

// ImageDecoder target size. Contract fields are semantic attestations; the
// measured pixels come from the trace. The change site is the single reviewed
// Java statement that calls ImageDecoder.decodeBitmap.
SolutionEvidence decoder_target(const Value& f,I tid,const Value& v,const ControlView& c) {
    if(at(v,"schema").text()!="image-decoder-target-size-contract/1"||!ref(at(v,"evidence_ref")))
        return failure("image_decoder_sampling_contract_missing");
    DecoderCall decode;const char* missing="image_decoder_decode_binding_missing";
    if(!bind_decode(f,tid,at(v,"decode"),c,decode,missing))return failure(missing);
    if(decode.running<threshold(f))return failure("bound_image_decode_not_core_work");
    const bool use=at(v,"pixel_use").text()=="display_only_no_zoom_or_pixel_consumers"&&
        at(v,"geometry").text()=="framework_orientation_no_crop_used_pixels"&&
        at(v,"density").text()=="target_pixels_include_density_no_intrinsic_density_consumer";
    if(!use)return failure("image_decoder_use_or_geometry_unknown");
    const bool boundaries=at(v,"animation").text()=="decode_bitmap_single_frame_api"&&
        at(v,"color").text()=="no_color_space_or_gainmap_override"&&
        at(v,"allocation").text()=="framework_default_allocator_unchanged";
    if(!boundaries)return failure("image_decoder_frame_color_or_allocation_unknown");
    if(at(v,"decode_options").text()!="default_options_no_override_no_post_process"||
       at(v,"quality").text()!="reviewed_subsampling_and_linear_scale_allowed")
        return failure("image_decoder_options_or_quality_unknown");
    const I width=at(v,"target_width").integer(0),height=at(v,"target_height").integer(0);
    if(width<=0||height<=0||width>2147483647||height>2147483647)
        return failure("image_decoder_target_dimensions_invalid");
    if(width>decode.width||height>decode.height||(width==decode.width&&height==decode.height))
        return failure("image_decoder_target_not_a_downscale");
    if(!same_aspect(width,height,decode.width,decode.height))
        return failure("image_decoder_target_aspect_changed");
    // A used-target more than 64x smaller in either axis cannot be explained by
    // "actually drawn pixels" and makes the rounding aspect tolerance meaningless.
    if(width*64<decode.width||height*64<decode.height)
        return failure("image_decoder_target_scale_implausible");
    I measured_pixels=0,target_pixels=0;
    if(!pixel_count(decode.width,decode.height,measured_pixels)||
       !pixel_count(width,height,target_pixels))
        return failure("image_decoder_target_dimensions_invalid");
    const auto form=at(v,"template").text();
    if(!form.empty()&&form!="add_target_size_listener"&&form!="rewrite_literal_target_size")
        return failure("image_decoder_change_template_unsupported");
    const auto bitmap=at(v,"bitmap_expression").text(),source=at(v,"source_expression").text();
    if(!word(bitmap)||!word(source)||bitmap==source)
        return failure("image_decoder_change_expression_unsupported");
    if(!declaration_prefix(v))return failure("image_decoder_change_expression_unsupported");
    const std::string declaration=at(v,"declaration_prefix").text(),lhs=declaration+bitmap;
    // The Java overload requires a non-null listener; a block-bodied lambda keeps
    // the reviewed statement single-line and applies the size before decoding.
    const std::string listener="(decoder, info, src) -> { decoder.setTargetSize(";
    std::string before,after;
    if(form.empty()||form=="add_target_size_listener") {
        before=lhs+" = ImageDecoder.decodeBitmap("+source+");";
        after=lhs+" = ImageDecoder.decodeBitmap("+source+", "+listener+
            std::to_string(width)+", "+std::to_string(height)+"); });";
    } else {
        // The literal arguments must be the values the trace measured; otherwise
        // the reviewed statement is not the call that was observed.
        before=lhs+" = ImageDecoder.decodeBitmap("+source+", "+listener+
            std::to_string(decode.width)+", "+std::to_string(decode.height)+"); });";
        after=lhs+" = ImageDecoder.decodeBitmap("+source+", "+listener+
            std::to_string(width)+", "+std::to_string(height)+"); });";
    }
    auto out=ready("native_image_decoder_target_size_computed",v,*decode.call,before,after,
        "在已核验的 ImageDecoder.decodeBitmap 调用中加入目标像素尺寸；图片内容、目标像素、方向或配置变化时重新计算并复测。验证实际解码尺寸、清晰度、旋转、色彩/增益图、动画帧、硬件分配、首次呈现、CPU 与峰值内存；失败恢复原尺寸。");
    out.change["template"]=form.empty()?"add_target_size_listener":form;
    out.change["measured_output_width"]=decode.width;
    out.change["measured_output_height"]=decode.height;
    out.change["measured_pixels"]=measured_pixels;
    out.change["target_width"]=width;
    out.change["target_height"]=height;
    out.change["target_pixels"]=target_pixels;
    out.change["measured_output_source"]="bound_decoding_marker_of_same_thread";
    out.change["decode_surface"]="default_ImageDecoder_decodeBitmap_options";
    out.change["animation_frames_affected"]=false;
    out.change["allocator_changed"]=false;
    out.change["cache_reuse_claim"]=false;
    return out;
}

// Two adjacent complete decodes of the same reviewed source and target
// generation. The reuse key must be fully attested; an inferred cache from a
// shared function name is never accepted.
SolutionEvidence decoder_reuse(const Value& f,I tid,const Value& v,const ControlView& c) {
    if(at(v,"schema").text()!="image-decode-reuse-contract/1"||!ref(at(v,"evidence_ref")))
        return failure("image_decode_reuse_contract_missing");
    DecoderCall first,second;const char* missing="image_decoder_decode_binding_missing";
    if(!bind_decode(f,tid,at(v,"first_decode"),c,first,missing)||
       !bind_decode(f,tid,at(v,"second_decode"),c,second,missing))return failure(missing);
    if(first.call==second.call)return failure("image_decode_reuse_single_call");
    const I first_start=at(*first.call,"start_ns").integer(-1),first_end=at(*first.call,"end_ns").integer(-1);
    const I second_start=at(*second.call,"start_ns").integer(-1),second_end=at(*second.call,"end_ns").integer(-1);
    if(first_start<0||second_start<0||second_end<=second_start||
       first_end<=first_start||second_start<first_end)
        return failure("image_decode_reuse_calls_not_sequential");
    if(second.running<threshold(f))return failure("duplicate_image_decode_not_core_work");
    if(first.width!=second.width||first.height!=second.height)
        return failure("image_decode_reuse_geometry_differs");
    const bool key=at(v,"resource_semantics").text()=="identical_resource_and_content_generation"&&
        at(v,"geometry_semantics").text()=="identical_size_orientation_crop_transform"&&
        at(v,"decode_mode_semantics").text()=="identical_default_decode_mode_and_object_reusable"&&
        at(v,"lifetime_semantics").text()=="first_result_outlives_second_use"&&
        at(v,"invalidation_semantics").text()=="no_invalidation_between_bound_calls"&&
        at(v,"request_generation_semantics").text()=="same_target_request_generation";
    if(!key)return failure("image_decode_reuse_key_incomplete");
    if(!digest(at(v,"content_sha256"))||!ref(at(v,"resource_generation"))||
       !ref(at(v,"configuration_generation")))
        return failure("image_decode_reuse_content_generation_unknown");
    const auto bitmap=at(v,"bitmap_expression").text(),duplicate=at(v,"duplicate_expression").text(),
        source=at(v,"source_expression").text();
    if(!word(bitmap)||!word(duplicate)||!word(source)||
       bitmap==duplicate||bitmap==source||duplicate==source)
        return failure("image_decode_reuse_expression_unsupported");
    if(!declaration_prefix(v))return failure("image_decode_reuse_expression_unsupported");
    const std::string prefix=at(v,"declaration_prefix").text();
    const std::string statement=prefix+bitmap+" = ImageDecoder.decodeBitmap("+source+");";
    const std::string duplicate_statement=prefix+duplicate+" = ImageDecoder.decodeBitmap("+source+");";
    auto out=ready("native_duplicate_image_decode_reuse_prepared",v,*first.call,
        statement+"\n"+duplicate_statement,
        statement+"\n"+prefix+duplicate+" = "+bitmap+";",
        "在已核验的相邻解码调用处复用第一次结果，不新增缓存；资源内容/代次、尺寸/方向/裁剪、解码模式、生命周期、失效或目标请求代次任一变化都恢复独立解码。验证像素一致、颜色/增益图、可变性与写入路径、内存驻留、首次与后续呈现及解码 CPU；不改动其他调用。");
    out.refs.items().emplace_back(Object{{"kind","native_duplicate_decode_binding"},{"call",*second.call}});
    out.change["reuse_scope"]="same_thread_adjacent_calls_only";
    out.change["content_sha256"]=at(v,"content_sha256");
    out.change["resource_generation"]=at(v,"resource_generation");
    out.change["configuration_generation"]=at(v,"configuration_generation");
    out.change["measured_output_width"]=second.width;
    out.change["measured_output_height"]=second.height;
    out.change["duplicate_decode_running_ns"]=second.running;
    out.change["introduced_cache"]=false;
    out.change["cache_reuse_claim"]=false;
    return out;
}

// RS1 BitmapFactory sampling. Behaviour, reasons and result fields are frozen by
// the existing /1 contract baseline and must not change.
SolutionEvidence bitmap_factory_sampling(const Value& f,I tid,const Value& v,const ControlView& c) {
    if(at(v,"schema").text()!="bitmap-sampling-contract/1"||!ref(at(v,"evidence_ref")))return failure("bitmap_sampling_contract_missing");
    const auto* witness=call(f,tid,at(v,"decode"),c);
    if(!witness||hitrace_name(at(*witness,"name").text())!="decodeBitmap"||at(at(*witness,"states_ns"),"running").integer()<=0)
        return failure("bitmap_factory_decode_binding_missing");
    if(at(at(*witness,"states_ns"),"running").integer()<threshold(f))return failure("bound_bitmap_decode_not_core_work");
    if(at(v,"pixel_use").text()!="display_only_no_zoom_or_pixel_consumers"||
       at(v,"decode_options").text()!="fresh_unshared_no_inBitmap_no_density_scaling"||
       at(v,"geometry").text()!="unrotated_no_crop_full_image_target_pixels"||
       at(v,"quality").text()!="reviewed_subsampling_allowed"||!digest(at(v,"content_sha256"))||!ref(at(v,"configuration_generation")))
        return failure("bitmap_content_geometry_quality_or_options_unknown");
    const I w=at(v,"source_width").integer(),h=at(v,"source_height").integer(),tw=at(v,"target_width").integer(),th=at(v,"target_height").integer();
    for(const I n:{w,h,tw,th})if(n<=0||n>2147483647)return failure("bitmap_dimensions_invalid");
    I sample=1;while(sample<=1073741823&&w/(sample*2)>=tw&&h/(sample*2)>=th){poll(c);sample*=2;}
    if(sample==1)return failure("bitmap_no_safe_downsample");
    const auto options=at(v,"options_expression").text(),bitmap=at(v,"bitmap_expression").text(),path=at(v,"path_expression").text();
    if(!word(options)||!word(bitmap)||!word(path)||options==bitmap||options==path||bitmap==path)return failure("bitmap_change_expression_unsupported");
    const auto prefix=options+".inScaled = false;\n",suffix="\n"+bitmap+" = BitmapFactory.decodeFile("+path+", "+options+");";
    auto out=ready("native_bitmap_decode_and_target_pixel_sampling_computed",v,*witness,
        prefix+options+".inSampleSize = 1;"+suffix,prefix+options+".inSampleSize = "+std::to_string(sample)+";"+suffix,
        "在已核验的BitmapFactory请求位置设置采样；目标像素、内容或配置变化时重新计算。验证实际解码尺寸、清晰度、旋转、色彩、首次呈现、CPU和峰值内存；失败恢复采样值。");
    out.change["sample_size"]=sample;out.change["minimum_decoded_width"]=w/sample;out.change["minimum_decoded_height"]=h/sample;
    out.change["content_sha256"]=at(v,"content_sha256");out.change["configuration_generation"]=at(v,"configuration_generation");
    out.change["cache_reuse_claim"]=false;return out;
}
}
SolutionEvidence prepare_image_change(const Value& finding, I tid, const Value& context, const ControlView& c) {
    resource_solution_support::poll(c);
    // Fixed priority, no silent fallback: a present but unsupported contract never
    // degrades into applying a different API's parameters.
    const auto& target=resource_solution_support::at(context,"image_decoder_target");
    if(!target.null())return decoder_target(finding,tid,target,c);
    resource_solution_support::poll(c);
    const auto& reuse=resource_solution_support::at(context,"image_decoder_reuse");
    if(!reuse.null())return decoder_reuse(finding,tid,reuse,c);
    return bitmap_factory_sampling(finding,tid,resource_solution_support::at(context,"bitmap_sampling"),c);
}
}
