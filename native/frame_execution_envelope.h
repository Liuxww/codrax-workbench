#pragma once
#include "marker_semantics.h"
#include "frame_marker_prefix.h"
#include "harmony_frame_marker.h"

namespace perfsage::unit {
// Entry scopes are still measured. Their own CPU time has no business label.
inline bool frame_execution_envelope(const std::string& raw) {
    const auto n=perfsage::hitrace_name(raw);
    if(n=="RenderFrame"||n=="UIVsyncTask"||n.rfind("UIVsyncTask[",0)==0||
       n.rfind("Render vsyncId:",0)==0||n=="ReceiveVsync"||n.rfind("ReceiveVsync name:",0)==0)return true;
    // Keep the frame catalogue's callback and ID forms, including resync.
    // A DrawFrames setSurfaceName operation is not a frame envelope.
    if(maybe_raw_aosp_frame(n)||maybe_marker_prefix(n,"drawframe")||
       maybe_marker_prefix(n,"syncanddrawframe")||maybe_marker_prefix(n,"choreographer#onvsync")||
       maybe_marker_prefix(n,"choreographer.onvsync")||maybe_marker_prefix(n,"onvsync")) {
        static const std::regex callback(
            R"(^\s*(?:(?:Choreographer[.#])?(?:onVsync|doFrame)|DrawFrames?|syncAndDrawFrame)\s+(?:- resynced to )?[0-9]+\b)",
            std::regex::icase);
        if(std::regex_search(n.begin(),n.end(),callback)||perfsage::frame_envelope_wrapper(std::string(n)))return true;
    }
    return (maybe_marker_prefix(n,"receivevsync")&&std::regex_search(n.begin(),n.end(),harmony_receive_frame(true)))||
        (maybe_marker_prefix(n,"onvsyncevent")&&std::regex_search(n.begin(),n.end(),harmony_frame_timestamp()))||
        (maybe_marker_prefix(n,"onvsynccallback ")&&n.find_first_of("0123456789")!=std::string_view::npos);
}
}
