#pragma once
#include "hitrace_name.h"
#include <charconv>
#include <cstdint>
#include <initializer_list>
#include <string_view>

namespace perfsage::aosp {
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
inline std::int64_t frame_id(std::string_view raw,bool render=false) {
    auto text=name(raw);std::string_view matched;
    if(render) {
        for(auto p:{"DrawFrames ","DrawFrame ","drawFrames ","drawFrame ","syncAndDrawFrame "})
            if(prefix(text,p)){matched=p;break;}
    } else {
        for(auto p:{"Choreographer#doFrame ","Choreographer.doFrame ","doFrame "})
            if(prefix(text,p)){matched=p;break;}
    }
    if(matched.empty())return -1;
    text.remove_prefix(matched.size());
    std::int64_t value=-1;
    const auto result=std::from_chars(text.data(),text.data()+text.size(),value);
    if(result.ec!=std::errc{}||value<0||result.ptr!=text.data()+text.size())return -1;
    return value;
}
}
