#pragma once
#include "hitrace_name.h"
#include <string_view>

namespace perfsage::aosp {
inline constexpr char do_frame_pattern[]=R"(^\s*(?:H:)?(?:Choreographer[#.]doFrame|doFrame)\s+([0-9]+)\b)";
inline bool splashscreen_comm(std::string_view name) {
    return name=="ll.splashscreen"||name=="wmshell.splashscreen";
}
enum class Phase { unknown, traversal, measure, layout, draw, record,
                   compose_recompose, compose_animation, rv_bind, rv_create, inflate };
inline std::string_view name(std::string_view raw) {
    while(!raw.empty()&&(raw.front()==' '||raw.front()=='\t'))raw.remove_prefix(1);
    return hitrace_name(raw);
}
inline bool prefix(std::string_view text,std::string_view value) {
    return text.size()>=value.size()&&text.substr(0,value.size())==value;
}
// A right boundary matters: Recomposer:animation is not a recompose marker.
inline bool label(std::string_view text,std::string_view value) {
    return prefix(text,value)&&(text.size()==value.size()||text[value.size()]==' '||
        text[value.size()]=='('||text[value.size()]=='[');
}
inline Phase phase(std::string_view raw) {
    const auto text=name(raw);
    if(text=="traversal"||text=="performTraversals"||text=="ViewRootImpl#performTraversals"||
       text=="ViewRootImpl.performTraversals")return Phase::traversal;
    if(text=="measure"||text=="performMeasure"||label(text,"onMeasure")||label(text,"onMeasureBeforeLayout"))return Phase::measure;
    if(text=="layout"||text=="performLayout"||label(text,"onLayout"))return Phase::layout;
    if(text=="draw"||prefix(text,"draw-VRI["))return Phase::draw;
    if(text=="Record View#draw()")return Phase::record;
    if(label(text,"Recomposer:recompose")||label(text,"Compose:recompose")||
       label(text,"Compose recompose")||label(text,"recompose")||
       label(text,"Recomposer.runRecompose"))return Phase::compose_recompose;
    if(label(text,"Recomposer:animation"))return Phase::compose_animation;
    if(label(text,"RV onBindViewHolder")||label(text,"RV OnBindView"))return Phase::rv_bind;
    if(label(text,"RV onCreateViewHolder")||label(text,"RV CreateView"))return Phase::rv_create;
    if(text=="inflate"||label(text,"LayoutInflater#inflate")||label(text,"LayoutInflater.inflate"))return Phase::inflate;
    return Phase::unknown;
}

// Pinned emitters, not method names guessed from Java/C++ APIs. A name only
// selects a witness; measured scheduler intersections and role/context gates
// belong to the shared supplementary producer.
enum class Work { none, image_decode, bitmap_transfer, readback, readback_fence,
                  gpu_completion, text_layout, rv_prefetch, compose_layout,
                  context_creation, skia_capture, input_handler, shader_cache };
inline bool input_delivery(std::string_view text) {
    constexpr std::string_view start="deliverInputEvent src=0x";
    if(!prefix(text,start))return false;
    text.remove_prefix(start.size());
    const auto number=[&](bool hex,std::size_t maximum) {
        std::size_t n=0;
        while(n<text.size()&&((text[n]>='0'&&text[n]<='9')||
            (hex&&text[n]>='a'&&text[n]<='f')))++n;
        if(!n||n>maximum)return false;
        text.remove_prefix(n);return true;
    };
    if(!number(true,8)||!prefix(text," eventTimeNano="))return false;
    text.remove_prefix(15);
    if(!number(false,19)||!prefix(text," id=0x"))return false;
    text.remove_prefix(6);return number(true,8)&&text.empty();
}
inline bool dimensions(std::string_view text,std::string_view first,std::string_view last) {
    if(!prefix(text,first))return false;
    text.remove_prefix(first.size());
    const auto number=[&]() {
        std::size_t n=0;while(n<text.size()&&text[n]>='0'&&text[n]<='9')++n;
        if(!n)return false;
        text.remove_prefix(n);return true;
    };
    if(!number()||text.empty()||text.front()!='x')return false;
    text.remove_prefix(1);return number()&&text==last;
}
inline Work work(std::string_view raw) {
    const auto text=name(raw);
    if(text=="ImageDecoder_nDecodeBitmap"||dimensions(text,"Decoding "," bitmap"))return Work::image_decode;
    if(dimensions(text,"CPU -> gralloc transfer (",")"))return Work::bitmap_transfer;
    if(text=="RenderProxy#copyLayerInto readback"||text=="RenderProxy#copyHWBitmapInto readback"||
       text=="RenderProxy#copyImageInto readback"||text=="copySurfaceInto"||
       text=="copyLayerInto"||text=="copyImageInto")return Work::readback;
    if(text=="sync_wait")return Work::readback_fence;
    if(text=="Finishing GPU work")return Work::gpu_completion;
    if(text=="Constructing StaticLayout"||text=="Generating StaticLayout For DynamicLayout")return Work::text_layout;
    if(text=="RV Prefetch"||text=="RV Prefetch forced - needed next frame"||
       text=="RV Nested Prefetch"||text=="RV Nested Prefetch forced - needed next frame")return Work::rv_prefetch;
    if(text=="AndroidOwner:measureAndLayout"||text=="AndroidOwner:onMeasure")return Work::compose_layout;
    if(text=="Creating EGLContext")return Work::context_creation;
    if(text=="endCapture")return Work::skia_capture;
    if(input_delivery(text))return Work::input_handler;
    if(text=="initShaderDiskCache"||text=="ShaderCache::load"||text=="ShaderCache::store"||
       text=="ShaderCache::saveToDiskLocked")return Work::shader_cache;
    return Work::none;
}
}
