#pragma once
#include "package_identity.h"
#include <locale>
#include <sstream>

namespace perfsage::window_markers {
// Borrow the channel only for local pairing, never publish the raw title.
struct InputFocus {std::string_view package,channel;bool gained;};
inline InputFocus input_focus(std::string_view channel) {
    constexpr std::string_view prefix="publishFocusEvent(inputChannel=";
    if(channel.substr(0,prefix.size())!=prefix)return {};
    channel.remove_prefix(prefix.size());
    const auto space=channel.find(' '),slash=channel.find('/'),field=channel.find(", hasFocus=");
    if(!space||space==channel.npos||slash==channel.npos||field==channel.npos||space>=slash||slash>=field||
       channel.substr(0,space).find_first_not_of("0123456789ABCDEFabcdef")!=channel.npos)return {};
    const auto package=channel.substr(space+1,slash-space-1);
    auto component=channel.substr(slash+1,field-slash-1);
    if(component.size()>=9&&component.substr(component.size()-9)==" (server)")component.remove_suffix(9);
    if(!facts::process_label(package)||package.find(':')!=package.npos||component.empty()||
       component.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$")!=component.npos)return {};
    const auto state=channel.substr(field+11);
    if(state!="true)"&&state!="false)"&&state!="true, inTouchMode=true)"&&state!="true, inTouchMode=false)"&&
       state!="false, inTouchMode=true)"&&state!="false, inTouchMode=false)")return {};
    return {package,channel.substr(0,field),state.front()=='t'};
}

inline constexpr std::string_view draw="RSSurfaceRenderNodeDrawable::OnDraw[";
inline constexpr std::string_view surface="RSUniDirtyOcclusionUtil::IsParticipateInOcclusion:[";
inline std::string_view instance(std::string_view app,std::string_view node) {
    if(app.find('.')==app.npos)return {};
    const auto tail=app.substr(app.rfind('.')+1);
    if(tail.empty()||node.substr(0,tail.size())!=tail)return {};
    node.remove_prefix(tail.size());
    return node.find_first_not_of("0123456789")==node.npos?node:std::string_view{};
}

struct Surface {
    std::int64_t x,y,w,h;
    std::uint64_t id;
    double alpha;
    bool visible() const {return alpha>0&&x>-w&&y>-h;}
    bool read(std::string_view s) {
        const auto parse=[&](auto& value,std::string_view next) {
            const auto result=std::from_chars(s.data(),s.data()+s.size(),value);
            if(result.ec!=std::errc{})return false;
            s.remove_prefix(result.ptr-s.data());
            if(s.substr(0,next.size())!=next)return false;
            s.remove_prefix(next.size());
            return true;
        };
        if(!parse(x,", ")||!parse(y,", ")||!parse(w,", ")||!parse(h,"), id:")||
           !parse(id,", alpha:[")||w<=0||h<=0)return false;
        // Older libstdc++ only provides integer from_chars.
        const auto close=s.find(']');
        if(close==s.npos||!close||s.front()=='+')return false;
        std::istringstream input{std::string(s.substr(0,close))};
        input.imbue(std::locale::classic());
        if(!(input>>std::noskipws>>alpha)||!input.eof()||!(alpha>=0&&alpha<=1))return false;
        return true;
    }
};
}
