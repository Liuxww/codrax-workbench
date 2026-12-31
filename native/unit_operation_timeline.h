#pragma once
#include "unit_frame_matching.h"
#include "unit_json.h"
#include "preceding_work.h"
#include "art_load.h"
#include "package_identity.h"
#include "window_markers.h"
#include "oh_frame_events.h"
#include "ordered_pairs.h"
#include <charconv>
#include <cmath>
#include <locale>
#include <optional>
#include <regex>
#include <set>
#include <sstream>

namespace perfsage::unit::timeline {
using facts::Array;
using facts::Object;

// Values are selected from the marker grammar. Never export the raw payload
// (image URIs, input channels and window titles can contain private data).
struct Point {
    I stamp,tid,pid,line,end;
    std::string layer,kind;
    Object params;
    bool anchor=false;
};

// A CUJ tag can
// contain private application data, so retain only known interaction names.
inline bool system_interaction(Point& p,std::string_view s,std::string_view app,bool owner,I selected,
                               std::set<std::string>* focus_nodes=nullptr) {
    if(s.substr(0,2)=="H:")s.remove_prefix(2);
    s=s.substr(0,s.find('|'));
    const auto scene=[&](const char* key) {
        p.kind="system_interaction";
        p.params["scene"]=key;
        if(p.end>p.stamp)p.params["duration_us"]=(p.end-p.stamp)/1000;
        return true;
    };
    if(p.layer=="android"||p.layer=="guest") {
        // InsetsController request, animation and CUJ are distinct observations.
        if(owner){
            // The FromApi marker is also emitted for non-IME inset types.
            if(s=="IC.showRequestFromIme")return scene("IME_REQUEST_SHOW");
            if(s=="IC.hideRequestFromIme")return scene("IME_REQUEST_HIDE");
            if(s=="InsetsAnimation: ime")return scene("IME_ANIMATION");
        }
        if(s.substr(0,2)!="J<"||s.back()!='>')return false;
        s.remove_prefix(2);
        s.remove_suffix(1);
        s=s.substr(0,s.find("::"));
        // AOSP Cuj.getNameOfCuj, excluding UNKNOWN.
        static const std::set<std::string_view> known{
            "NOTIFICATION_SHADE_EXPAND_COLLAPSE","NOTIFICATION_SHADE_SCROLL_FLING",
            "NOTIFICATION_SHADE_ROW_EXPAND","NOTIFICATION_SHADE_ROW_SWIPE",
            "NOTIFICATION_SHADE_QS_EXPAND_COLLAPSE","NOTIFICATION_SHADE_QS_SCROLL_SWIPE",
            "LAUNCHER_APP_LAUNCH_FROM_RECENTS","LAUNCHER_APP_LAUNCH_FROM_ICON",
            "LAUNCHER_APP_CLOSE_TO_HOME","LAUNCHER_APP_CLOSE_TO_PIP",
            "LAUNCHER_QUICK_SWITCH","NOTIFICATION_HEADS_UP_APPEAR",
            "NOTIFICATION_HEADS_UP_DISAPPEAR","NOTIFICATION_ADD",
            "NOTIFICATION_REMOVE","NOTIFICATION_APP_START",
            "LOCKSCREEN_PASSWORD_APPEAR","LOCKSCREEN_PATTERN_APPEAR",
            "LOCKSCREEN_PIN_APPEAR","LOCKSCREEN_PASSWORD_DISAPPEAR",
            "LOCKSCREEN_PATTERN_DISAPPEAR","LOCKSCREEN_PIN_DISAPPEAR",
            "LOCKSCREEN_TRANSITION_FROM_AOD","LOCKSCREEN_TRANSITION_TO_AOD",
            "LAUNCHER_OPEN_ALL_APPS","LAUNCHER_ALL_APPS_SCROLL",
            "LAUNCHER_APP_LAUNCH_FROM_WIDGET","SETTINGS_PAGE_SCROLL",
            "LOCKSCREEN_UNLOCK_ANIMATION","SHADE_APP_LAUNCH_FROM_HISTORY_BUTTON",
            "SHADE_APP_LAUNCH_FROM_MEDIA_PLAYER","SHADE_APP_LAUNCH_FROM_QS_TILE",
            "SHADE_APP_LAUNCH_FROM_SETTINGS_BUTTON","STATUS_BAR_APP_LAUNCH_FROM_CALL_CHIP",
            "PIP_TRANSITION","WALLPAPER_TRANSITION",
            "USER_SWITCH","SPLASHSCREEN_AVD",
            "SPLASHSCREEN_EXIT_ANIM","SCREEN_OFF",
            "SCREEN_OFF_SHOW_AOD","ONE_HANDED_ENTER_TRANSITION",
            "ONE_HANDED_EXIT_TRANSITION","UNFOLD_ANIM",
            "SUW_LOADING_TO_SHOW_INFO_WITH_ACTIONS","SUW_SHOW_FUNCTION_SCREEN_WITH_ACTIONS",
            "SUW_LOADING_TO_NEXT_FLOW","SUW_LOADING_SCREEN_FOR_STATUS",
            "SPLIT_SCREEN_ENTER","SPLIT_SCREEN_EXIT",
            "LOCKSCREEN_LAUNCH_CAMERA","SPLIT_SCREEN_RESIZE",
            "SETTINGS_SLIDER","TAKE_SCREENSHOT",
            "VOLUME_CONTROL","BIOMETRIC_PROMPT_TRANSITION",
            "SETTINGS_TOGGLE","SHADE_DIALOG_OPEN",
            "USER_DIALOG_OPEN","TASKBAR_EXPAND",
            "TASKBAR_COLLAPSE","SHADE_CLEAR_ALL",
            "LAUNCHER_UNLOCK_ENTRANCE_ANIMATION","LOCKSCREEN_OCCLUSION",
            "RECENTS_SCROLLING","LAUNCHER_APP_SWIPE_TO_RECENTS",
            "LAUNCHER_CLOSE_ALL_APPS_SWIPE","LAUNCHER_CLOSE_ALL_APPS_TO_HOME",
            "LOCKSCREEN_CLOCK_MOVE_ANIMATION","LAUNCHER_OPEN_SEARCH_RESULT",
            "LAUNCHER_APP_CLOSE_TO_HOME_FALLBACK","IME_INSETS_SHOW_ANIMATION",
            "IME_INSETS_HIDE_ANIMATION","SPLIT_SCREEN_DOUBLE_TAP_DIVIDER",
            "LAUNCHER_UNFOLD_ANIM","PREDICTIVE_BACK_CROSS_ACTIVITY",
            "PREDICTIVE_BACK_CROSS_TASK","PREDICTIVE_BACK_HOME",
            "BACK_PANEL_ARROW","LAUNCHER_CLOSE_ALL_APPS_BACK",
            "LAUNCHER_SEARCH_QSB_WEB_SEARCH","LAUNCHER_LAUNCH_APP_PAIR_FROM_WORKSPACE",
            "LAUNCHER_LAUNCH_APP_PAIR_FROM_TASKBAR","LAUNCHER_SAVE_APP_PAIR",
            "LAUNCHER_ALL_APPS_SEARCH_BACK","LAUNCHER_TASKBAR_ALL_APPS_CLOSE_BACK",
            "LAUNCHER_TASKBAR_ALL_APPS_SEARCH_BACK","LAUNCHER_WIDGET_PICKER_CLOSE_BACK",
            "LAUNCHER_WIDGET_PICKER_SEARCH_BACK","LAUNCHER_WIDGET_BOTTOM_SHEET_CLOSE_BACK",
            "LAUNCHER_WIDGET_EDU_SHEET_CLOSE_BACK","LAUNCHER_PRIVATE_SPACE_LOCK",
            "LAUNCHER_PRIVATE_SPACE_UNLOCK","DESKTOP_MODE_MAXIMIZE_WINDOW",
            "FOLD_ANIM","DESKTOP_MODE_RESIZE_WINDOW",
            "DESKTOP_MODE_ENTER_APP_HANDLE_DRAG_HOLD","DESKTOP_MODE_ENTER_MODE_APP_HANDLE_MENU",
            "DESKTOP_MODE_EXIT_MODE","DESKTOP_MODE_MINIMIZE_WINDOW",
            "DESKTOP_MODE_DRAG_WINDOW","STATUS_BAR_LAUNCH_DIALOG_FROM_CHIP",
            "LAUNCHER_KEYBOARD_QUICK_SWITCH_OPEN","LAUNCHER_KEYBOARD_QUICK_SWITCH_CLOSE",
            "LAUNCHER_KEYBOARD_QUICK_SWITCH_APP_LAUNCH","DESKTOP_MODE_ENTER_APP_HANDLE_DRAG_RELEASE",
            "DESKTOP_MODE_EXIT_MODE_ON_LAST_WINDOW_CLOSE","DESKTOP_MODE_SNAP_RESIZE",
            "DESKTOP_MODE_UNMAXIMIZE_WINDOW",
        };
        if(!known.count(s))return false;
    } else {
        const auto take=[&](std::string_view prefix) {
            if(s.substr(0,prefix.size())!=prefix)return false;
            s.remove_prefix(prefix.size());
            return true;
        };
        const auto number=[&](I& v,std::string_view delimiter) {
            const auto r=std::from_chars(s.data(),s.data()+s.size(),v);
            if(r.ec!=std::errc{})return false;
            s.remove_prefix(r.ptr-s.data());
            return take(delimiter);
        };
        if(owner&&take("UserEvent InputTime:")){
            I input,accept;
            if(!number(input," AcceptTime:")||!number(accept," InputType:"))return false;
            if(s=="ClickGesture")return scene("ACE_CLICK");
            if(s=="LongPressGesture")return scene("ACE_LONG_PRESS");
            if(s=="PanGesture")return scene("ACE_PAN");
            if(s=="SwipeGesture")return scene("ACE_SWIPE");
            if(s=="PinchGesture")return scene("ACE_PINCH");
            if(s=="RotationGesture")return scene("ACE_ROTATE");
            return false;
        }
        if(owner&&take("RequestKeyboard[id:")){
            I field,window;
            return number(field,"][WId:")&&number(window,"]")&&s.empty()&&scene("IME_REQUEST_SHOW");
        }
        if(owner&&take("RequestCustomKeyboard[id:")){
            I field;
            return number(field,"]")&&s.empty()&&scene("IME_REQUEST_SHOW");
        }
        if(owner&&take("Scrollable ")){
            if(take("friction animation start, start:"))return scene("ACE_FLING");
            if(take("spring animation start, start:"))return scene("ACE_SPRING");
            return false;
        }
        // WindowMode, not WindowModeType or the supported-mode bitmask.
        if(owner&&take("WMS::WindowModeUpdate::ClientRecv::UpdateWindowMode id=")){
            I id,mode,style,index;
            if(!number(id," mode=")||!number(mode," splitStyle=")||!number(style," splitIndex=")||
               !number(index,"")||!s.empty()||id<=0)return false;
            p.params["window_id"]=id;
            switch(mode){
                case 1:return scene("WMS_FULLSCREEN");
                case 100:case 101:case 105:return scene("WMS_SPLIT");
                case 102:return scene("WMS_FLOATING");
                case 103:return scene("WMS_PIP");
                default:return scene("WMS_OTHER_MODE");
            }
        }
        // Service-side rectangles use persistent session ids, not RS node ids.
        const bool keyboard=take("KeyboardSession::SetSurfaceBounds id:");
        if(keyboard||take("SceneSession::OnNextVsyncReceivedWhenDrag id:")||
           take("SceneSession::OnMoveDragCallback id:")){
            I id,x,y,w,h,reason;
            if(!number(id," [")||!number(x,", ")||!number(y,", ")||!number(w,", ")||
               !number(h,"] reason:")||!number(reason,"")||!s.empty()||id<=0||w<=0||h<=0)return false;
            p.params["window_id"]=id;
            p.params["rect"]=Array{x,y,w,h};
            return scene(keyboard?"WMS_KEYBOARD_BOUNDS":"WMS_DRAG_BOUNDS");
        }
        static constexpr std::string_view consume="[SCB]consumeEvent ";
        // Only the app's own OH surface can corroborate focus. A host node
        // cannot identify an Android guest. Keep the numeric instance locally.
        const auto instance=[&](std::string_view node)->std::string_view {
            if(p.layer!="harmony"||selected<=0||app.find('.')==app.npos)return {};
            return window_markers::instance(app,node);
        };
        constexpr auto draw=window_markers::draw;
        if(s.substr(0,draw.size())==draw) {
            // RS absDrawRect is left, top, width, height. Occlusion skips,
            // dirty rectangles and child buffers are not window observations.
            s.remove_prefix(draw.size());
            const auto end=s.find("](");
            if(end==s.npos)return false;
            const auto node=s.substr(0,end);
            const bool window=node.substr(0,12)=="WindowScene_";
            const bool wallpaper=node.substr(0,12)=="SCBWallpaper";
            const auto slot=instance(node);
            if(!window&&!wallpaper&&node!="ArkTSCardNode"&&slot.empty())return false;
            s.remove_prefix(end+2);
            window_markers::Surface rect;
            if(!rect.read(s))return false;
            const auto& [x,y,w,h,id,alpha]=rect;
            if(!slot.empty()){
                // ExtractPid(nodeId) is the producer. RS itself emits the trace.
                if(!rect.visible()||I(id>>32)!=selected)return false;
                p.kind="_app_draw";
                p.params["slot"]=std::string(slot);
                p.params["node"]=std::to_string(id);
                return true;
            }
            if(wallpaper&&(x||y))return false;
            auto role=window?"window":wallpaper?"display":"card";
            if(window&&p.layer=="harmony"&&!app.empty()){
                const auto tail=app.substr(app.rfind('.')+1);
                const auto key=node.substr(12);
                if(!tail.empty()&&key.size()>tail.size()&&key.substr(0,tail.size())==tail&&
                   key.find_first_not_of("0123456789",tail.size())==key.npos)role="candidate";
            }
            p.kind="rs_draw";
            p.params["node"]=std::to_string(id);
            p.params["role"]=role;
            p.params["rect"]=Array{x,y,w,h,I(alpha*1000+0.5)};
            return true;
        }
        constexpr auto surface=window_markers::surface;
        if(s.substr(0,surface.size())==surface) {
            // Surface focus is an observation, not proof of a swipe.
            s.remove_prefix(surface.size());
            const auto end=s.find(']');
            if(end==s.npos)return false;
            const auto slot=instance(s.substr(0,end));
            const auto field=s.substr(end,13);
            // Private prefilter for other bound producers. An RS name by itself
            // is never exported or accepted as proof of the owner.
            if(focus_nodes&&field=="] isFocus:[1]")focus_nodes->emplace(s.substr(0,end));
            if(!slot.empty()&&(field=="] isFocus:[1]"||field=="] isFocus:[0]")){
                p.kind=field=="] isFocus:[1]"?"_app_focus":"_app_blur";
                p.params["slot"]=std::string(slot);
                return true;
            }
            if(field!="] isFocus:[1]")return false;
            s=s.substr(0,end);
            while(!s.empty()&&s.back()>='0'&&s.back()<='9')s.remove_suffix(1);
            if(s!="SCBNegativeScreen"&&s!="SCBGlobalSearch"&&s!="SCBControlCenter"&&
               s!="SCBNotificationPanel"&&s!="status_bar_control_center"&&
               s!="status_bar_notification_panel"&&s!="SCBDesktop")return false;
            p.kind="surface_focus";
            p.params["scene"]=std::string(s);
            return true;
        } else if(s.substr(0,consume.size())==consume) {
            s.remove_prefix(consume.size());
            if(s!="ENTER_RECENT"&&s!="EXIT_RECENT"&&s!="CLOSE_DESKTOP_FOLDER"&&
               s!="CLOSE_APP"&&s!="OPEN_APP")return false;
        } else if(s.substr(0,8)=="[Recent]") {
            if(s!="[Recent]startRecentFollowing"&&s!="[Recent]IntoRecent")return false;
        } else if(s.substr(0,7)=="L:Trace"||s.substr(0,14)=="Systemui:Trace") {
            static const std::set<std::string_view> methods{
                "L:TracestartAppCenter","L:TracestartRecents","L:TracestartSettings",
                "L:TraceopenFolder","L:TraceopenFolderDialog","L:TraceclearAllMissions",
                "L:TracestartAppAnimation","L:TracecloseAppAnimation",
                "Systemui:TracestartDropdownPanel","Systemui:TraceclickCapsuleEvent",
                "Systemui:TraceclickNotificationEvent","Systemui:TracestartVolumePanel"
            };
            if(!methods.count(s))return false;
        } else return false;
    }
    p.kind="system_interaction";
    p.params["scene"]=std::string(s);
    if(p.end>p.stamp)p.params["duration_us"]=(p.end-p.stamp)/1000;
    return true;
}

// Retain a structural identifier, never route parameters,
// arbitrary navigation names, View text or resource payloads.
inline bool page_point(Point& p,std::string_view s,bool inflating=false) {
    const auto identifier=[](std::string_view value) {
        return !value.empty()&&value.size()<=100&&value!="NA"&&
            value.find_first_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")==0&&
            value.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$")==value.npos;
    };
    if(p.layer=="harmony"||p.layer=="host") {
        if(s.substr(0,2)=="H:")s.remove_prefix(2);
        s=s.substr(0,s.find('|'));
        // OverlayManager reports completion after OnAppear / removal. A
        // will-appear request or a layout pass alone cannot open a modal.
        if(s=="PlayDefaultModalIn Finished"||s=="PlayDefaultModalOut Finished"){
            p.kind=s=="PlayDefaultModalIn Finished"?"modal_visible":"modal_removed";
            return true;
        }
        constexpr std::string_view field="[TextField:",close="CloseKeyboard[targetId:";
        constexpr std::string_view click="TextPattern::ActTextOnClick id:";
        const bool textClick=s.substr(0,click.size())==click;
        if(textClick||s.substr(0,field.size())==field||s.substr(0,close.size())==close){
            const bool focus=s.front()=='[';
            s.remove_prefix(textClick?click.size():s.find(':')+1);
            I node=0;
            const auto result=std::from_chars(s.data(),s.data()+s.size(),node);
            if(result.ec!=std::errc{}||node<0||
               s.substr(result.ptr-s.data())!=(textClick?"":focus?"] on focus":"]"))return false;
            p.kind=textClick?"text_click":focus?"field_focus":"custom_keyboard_close";
            p.params["node_id"]=node;
            return true;
        }
        static constexpr std::string_view router="Router Page from ",nav="NavDestination Page from ",
            main="Router Main Page: ",navigation="Navigation Main Page: ",load="load page: ";
        const auto leaf=[&](std::string_view path,const char* identity) {
            path=path.substr(0,path.find_first_of("?#,;(|"));
            const auto key=path.substr(path.rfind('/')+1);
            if(!identifier(key)||key=="null"||key=="undefined"||key=="NULL")return std::string{};
            // A basename alone cannot distinguish modules. Never retain URL
            // parameters, navigation labels or paths in the projected event.
            if(key.size()!=path.size())p.params[identity]=stable_identity("route",std::string(path));
            return std::string(key);
        };
        if(s.substr(0,router.size())==router||s.substr(0,nav.size())==nav) {
            const bool destination=s.substr(0,nav.size())==nav;
            s.remove_prefix(destination?nav.size():router.size());
            const auto sep=s.find(" to ");
            if(sep==s.npos)return false;
            const auto to=leaf(s.substr(sep+4),"route_key");
            if(to.empty()){p.kind="unnamed_route";return true;}
            const auto from=leaf(s.substr(0,sep),"from_key");
            p.kind=destination?"nav_destination":"router_page";
            if(!from.empty())p.params["from"]=from;
            p.params["component"]=to;
        } else if(s.substr(0,main.size())==main||s.substr(0,navigation.size())==navigation||s.substr(0,load.size())==load) {
            const bool loading=s.substr(0,load.size())==load;
            const bool nested=s.substr(0,navigation.size())==navigation;
            const auto key=leaf(s.substr(loading?load.size():nested?navigation.size():main.size()),"route_key");
            if(key.empty()){p.kind=loading?"unnamed_load":"unnamed_route";return true;}
            p.kind=loading?"route_load":nested?"navigation_main":"router_main";
            p.params["component"]=key;
        } else {
            // Ark emits both the outer callback and its nested JS invocation.
            // Preserve each source record for the behavior projection to merge.
            constexpr std::string_view invoke="CallObjectMethod:";
            if(s.substr(0,invoke.size())==invoke)s.remove_prefix(invoke.size());
            const auto sep=s.find_first_of(": ");
            const auto method=s.substr(0,sep);
            if(method=="onWindowStageCreate"||method=="onWindowStageWillDestroy"||method=="onWindowStageDestroy")
                p.kind=std::string(method);
            else if(method=="NavDestinationOnShown")p.kind="destination_shown";
            else if(method=="NavDestinationOnHidden")p.kind="destination_hidden";
            else if(method=="NavDestinationChange")p.kind="navigation";
            else if(method=="loadContent")p.kind="content_request";
            else if(method=="onPageShow"||method=="onPageHide")p.kind=method=="onPageShow"?"page_show":"page_hide";
            else return false;
            if(sep!=s.npos){
                const auto begin=s.find_first_not_of(": ",sep);
                if(begin!=s.npos){
                    const auto key=leaf(s.substr(begin),"route_key");
                    if(!key.empty())p.params["component"]=key;
                }
            }
        }
        return true;
    }
    if(s.empty()||s.substr(0,2)=="H:")return false;
    // An ART class name can contain the exact spelling of a listener.
    // Keep page-related descriptors only. The full ART catalogue remains
    // available through the original scoped trace queries.
    if(s.back()==';'){
        const auto name=s.substr(0,s.size()-1);
        const auto key=name.substr(name.rfind('/')+1);
        if(key.size()>160||!art_load(s).descriptor)return false;
        constexpr std::string_view tokens[]={"Fragment","ViewPager","onPageSelected","onTabSelected",
            "onDestinationChanged","onHiddenChanged","PreloadComponent"};
        if(std::none_of(std::begin(tokens),std::end(tokens),[&](auto token){return key.find(token)!=key.npos;}))
            return false;
        p.kind="class_descriptor";
        if(key.find("$on")!=key.npos)p.params["listener_name"]=true;
        p.params["component"]=std::string(key);
        return true;
    }
    // Explicit instrumented calls only. No substring matches in JIT,
    // stack, transaction arguments or synthetic class names.
    const auto split=s.find_first_of("#:");
    if(split!=s.npos&&s.size()<=300&&s.substr(0,7)!="perform"&&s.substr(0,8)!="activity"&&
       s.substr(0,5)!="View."){
        auto owner=s.substr(0,split);
        const auto type=owner.substr(owner.rfind('.')+1);
        const auto tail=s.substr(split+1);
        const auto pos=tail.find_first_of(":(");
        const auto method=tail.substr(0,pos);
        const auto ends=[&](std::string_view suffix){
            return type.size()>=suffix.size()&&type.substr(type.size()-suffix.size())==suffix;
        };
        if(identifier(type)&&owner.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$")==s.npos){
            auto arg=pos==tail.npos?std::string_view():tail.substr(pos+1);
            if(pos!=tail.npos&&tail[pos]=='('){
                if(arg.empty()||arg.back()!=')')return false;
                arg.remove_suffix(1);
            }
            if(ends("Fragment")&&(method=="onCreate"||method=="onCreateView"||method=="onStart"||
               method=="onResume"||method=="onPause"||method=="onStop"||method=="onDestroyView"||
               method=="onDestroy")&&arg.empty())p.kind="fragment_"+std::string(method);
            else if(ends("Fragment")&&(method=="onHiddenChanged"||method=="setUserVisibleHint")&&
                    (arg=="true"||arg=="false")){
                p.kind=method=="onHiddenChanged"?"fragment_hidden_changed":"fragment_visible_hint";
                p.params["state"]=std::string(arg);
            }else if((ends("ViewPager")||ends("ViewPager2")||ends("TabLayout")||ends("TabHost"))&&
                     (method=="onPageSelected"||method=="onTabSelected"||method=="setCurrentItem"||method=="selectTab")){
                I index=0;
                if(arg.empty())return false;
                auto parsed=std::from_chars(arg.data(),arg.data()+arg.size(),index);
                if(parsed.ec!=std::errc{}||parsed.ptr!=arg.data()+arg.size()||index<0)return false;
                p.kind=method=="onPageSelected"?"page_selected":method=="onTabSelected"?"tab_selected":"selection_request";
                p.params["position"]=index;
            }else if((ends("NavController")&&method=="onDestinationChanged")||
                     (ends("FragmentTransaction")&&(method=="replace"||method=="add"||method=="show"||method=="hide"))){
                if(!identifier(arg))return false;
                p.kind=method=="onDestinationChanged"?"destination_changed":"fragment_request";
                p.params["action"]=std::string(method);
                p.params["component"]=std::string(arg);
                return true;
            }else if(method=="preload"&&arg.empty())p.kind="preload_call";
            else return false;
            p.params["component"]=std::string(owner);
            return true;
        }
    }
    constexpr std::string_view listener="View.onTouchListener#onTouch - ",event=", eventId - ";
    if(s.substr(0,listener.size())==listener){
        s.remove_prefix(listener.size());
        const auto pos=s.find(event);
        if(pos==s.npos||!identifier(s.substr(0,pos)))return false;
        I id=0;
        const auto parsed=std::from_chars(s.data()+pos+event.size(),s.data()+s.size(),id);
        if(parsed.ec!=std::errc{}||parsed.ptr!=s.data()+s.size())return false;
        // Dispatch to a listener does not imply it consumed the event.
        p.kind="touch_listener";
        p.params["component"]=std::string(s.substr(0,pos));
        p.params["event_id"]=id;
        return true;
    }
    // Android and guest traces may identify the same class as either
    // package/.Activity or package.Activity. Keep the complete class name
    // through create, resume and destroy, even for two equal simple names.
    const bool perform=s.substr(0,7)=="perform";
    if(perform||s.substr(0,8)=="activity"){
        const auto colon=s.find(':');
        const auto method=s.substr(0,colon);
        const auto callback=method.substr(perform?7:8);
        const auto kind=callback=="Create"?"activity_create":callback=="Destroy"?"activity_destroy":
            callback=="NewIntent"?"activity_intent":callback=="Restart"?"activity_restart":nullptr;
        if(colon==s.npos){
            if(!kind)return false;
            p.kind=kind;
            return true;
        }
        const auto value=s.substr(colon+1);
        const auto slash=value.find('/');
        // Leave ordinary Start/Resume/Pause/Stop on the shared phase parser.
        if(!kind&&(slash==value.npos||(callback!="Start"&&callback!="Resume"&&
                   callback!="Pause"&&callback!="Stop")))return false;
        const auto component=value.substr(slash+1);
        if(component.size()>255||!identifier(component.substr(component.rfind('.')+1))||
           component.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$")!=s.npos)return false;
        const auto package=value.substr(0,slash);
        if(slash!=value.npos){
            if(!facts::process_label(package)||package.find(':')!=package.npos)return false;
            p.params["package"]=std::string(package);
        }
        p.kind=kind?std::string(kind):std::string(method);
        p.params["component"]=slash!=value.npos&&component.front()=='.'
            ?std::string(package)+std::string(component):std::string(component);
        return true;
    }
    if(!inflating&&(s.find('.')==s.npos||s.size()>255))return false;
    if(s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$")!=s.npos)return false;
    const auto key=s.substr(s.rfind('.')+1);
    if(!identifier(key))return false;
    static constexpr std::string_view suffixes[]={"View","Layout","Button","Bar","Text","List","Pager",
        "Image","Grid","Group","Panel","Widget","Spinner","CheckBox","Recycler","Switch","ViewPager2",
        "Player","Drawer","Container","Card","Holder","SeekBar","RadioGroup","Space","Tabs","TabHost",
        "Indicator","Toolbar","Scroll","Tab","Item","Icon","Fragment","Component"};
    if(std::none_of(std::begin(suffixes),std::end(suffixes),[&](auto suffix){
        return key.size()>=suffix.size()&&key.substr(key.size()-suffix.size())==suffix;
    }))return false;
    p.kind=inflating?"view_type":"component_type";
    p.params["component"]=std::string(key);
    return true;
}

inline bool page_observation(const std::string& k) {
    static const std::set<std::string,std::less<>> kinds{
        "class_descriptor","component_type","view_type","selection_request","page_selected","tab_selected",
        "destination_changed","preload_call","destination_shown","destination_hidden","navigation",
        "content_request","unnamed_route","unnamed_load","page_show","page_hide","route_load",
        "router_page","router_main","navigation_main","nav_destination","node_update","render_task",
        "focus_change","visibility","draw","modal_visible","modal_removed","bind","window_visibility"
    };
    return k.rfind("fragment_",0)==0||k.rfind("activity",0)==0||k.rfind("perform",0)==0||
           k.rfind("ability_",0)==0||k.rfind("onWindowStage",0)==0||kinds.count(k);
}

struct ExternalInput {
    std::string app,layer,category,phase,kind,object,channel;
};

inline bool numeric_motion(const std::string& name,std::smatch& fields){
    static const std::regex publish(R"(^publishMotionEvent\(inputChannel=(.*?),\s*action=([0-9]+)\))",std::regex::icase);
    return std::regex_search(name,fields,publish);
}

inline std::optional<ExternalInput> external_input(const std::string& name,bool guest){
    static const std::regex channel_package(R"(([a-zA-Z][\w]*(?:\.[\w]+)+)/([\w.$]+))");
    static const std::regex host_launch(R"(\[Window\]startSceneFromIcon bundleName:\s*([\w.]+))");
    std::smatch m,component;
    if(guest&&name.find("startSceneFromIcon")!=std::string::npos&&std::regex_search(name,m,host_launch)) {
        return ExternalInput{m[1].str(),"host","window","request","launch_from_icon",{}, {}};
    }
    if(name.rfind("publishMotionEvent",0)==0&&numeric_motion(name,m)&&m[2].length()==1&&*m[2].first<='3'&&
            std::regex_search(m[1].first,m[1].second,component,channel_package)) {
        const auto app=component[1].str();
        return ExternalInput{app,guest?"guest":"android","input","dispatch",
            std::string(1,"DUMC"[m[2].str()[0]-'0']),component[2].str(),m[1].str()};
    }
    return {};
}

template<class Append>
inline void behavior_marker(const std::string& name,bool harmony,Append append){
    static const std::regex activity(R"(^(activity(Start|Resume|Pause|Pasue|Stop)|perform(Start|Resume|Pause|Stop):([^ ]+))$)",std::regex::icase);
    static const std::regex ability(R"((?:^|\s|:)JsUIAbility::On(Start|Foreground|Background|Stop|SceneCreated|SceneDestroyed)\b)");
    static const std::regex action(R"(\bACTION_(DOWN|MOVE|UP|CANCEL)\b)");
    static const std::regex focus(R"((?:windowFocusChanged|onWindowFocusChanged|MSG_WINDOW_FOCUS_CHANGED)(?:[: =]+(true|false|0|1)\b)?)",std::regex::icase);
    static const std::regex gesture(R"((ClickGesture|PanGesture)::(?:OnAction|SendCallbackMsg)(?:\b|\())");
    static const std::regex pointer(R"(\b(?:pointerId|pointer_id|windowId|window_id)[:= ]+([0-9]+))");
    std::smatch m;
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
    } else if(harmony&&(name.find("WindowStage")!=name.npos||name.find("NavDestination")!=name.npos||
                        name.find("loadContent")!=name.npos)) {
        Point point{};
        point.layer="harmony";
        if(!page_point(point,name))return;
        if(point.kind.rfind("onWindowStage",0)==0)append("window","callback",point.kind);
        else if(point.kind=="navigation"||point.kind=="destination_shown"||
                point.kind=="destination_hidden"||point.kind=="content_request"){
            append("page",point.kind=="content_request"?"request":"callback",
                point.kind=="content_request"?"loadContent":point.kind=="navigation"?"NavDestinationChange":
                point.kind=="destination_shown"?"NavDestinationOnShown":"NavDestinationOnHidden",
                point.params["component"].text());
        }
    } else if((name.find("Focus")!=std::string::npos||name.find("FOCUS_CHANGED")!=std::string::npos)&&
               std::regex_search(name,m,focus)) {
        const auto state=m[1].str();
        append("window","callback",state.empty()?"focus_change":state=="true"||state=="1"?"focus_gain":"focus_loss",
            {},state=="true"||state=="1");
    } else if(!harmony&&name=="MSG_DISPATCH_APP_VISIBILITY") {
        append("window","callback","visibility_change");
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
}

inline bool describe(Point& p,const std::string& name) {
    std::string_view s(name);
    if(s.substr(0,2)=="H:")s.remove_prefix(2);
    s=s.substr(0,s.find('|'));
    const auto starts=[&](std::string_view prefix){return s.substr(0,prefix.size())==prefix;};
    const auto token=[&](std::string_view field) {
        auto pos=s.find(field);
        if(pos==s.npos)return std::string{};
        pos=s.find_first_not_of(" :=[",pos+field.size());
        if(pos==s.npos)return std::string{};
        const auto stop=s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.$-",pos);
        return std::string(s.substr(pos,stop-pos));
    };
    const auto number=[&](const char* field,std::string_view label) {
        auto text=token(label);
        I value=0;
        const auto end=text.data()+text.size();
        const auto parsed=std::from_chars(text.data(),end,value);
        if(parsed.ec==std::errc{}&&(parsed.ptr==end||*parsed.ptr=='.'||*parsed.ptr=='-'))
            p.params[field]=value;
    };
    auto& k=p.kind;
    auto& a=p.params;
    if(starts("DispatchTouchEvent ")) {
        const auto touch=oh_frame_events::parse(name);
        using T=oh_frame_events::Touch;
        if(touch.touch==T::none)return false;
        k="touch";
        a["pointer"]=touch.pointer;
        a["action"]=touch.touch==T::down?"down":touch.touch==T::up?"up":touch.touch==T::cancel?"cancel":"move";
        if(auto xy=oh_frame_events::coordinates(name)) {
            a["x"]=xy->first;a["y"]=xy->second;
        }
        number("window_id","windowId");
    } else if(starts("publishMotionEvent")||starts("notifyMotion")||starts("deliverInputEvent")) {
        k=starts("notifyMotion")?"input_notify":starts("publishMotionEvent")?"input_dispatch":"input_delivery";
        auto action=token("action=");
        if(action.empty()&&s.find("ACTION_")!=s.npos)action=token("ACTION_");
        if(!action.empty())a["action"]=action;
        if(starts("notifyMotion(id="))a["event_id"]=token("id=");
        else number("event_id","eventId");
    } else if(s.find("startSceneFromIcon bundleName:")!=s.npos) {
        const auto package=token("bundleName:");
        if(package.empty()||s.find(package+":",s.find("bundleName:")+11)!=s.npos)return false;
        k="launch_from_icon";a["package"]=package;p.anchor=true;
    } else if(s.find("JsUIAbility::On")!=s.npos) {
        auto marker=oh_frame_events::parse(starts("virtual ")?"H:"+std::string(s.substr(8)):"H:"+std::string(s));
        if(!*marker.phase)return false;
        k=std::string("ability_")+marker.phase;p.anchor=true;
    } else if(s=="MSG_DISPATCH_APP_VISIBILITY"){
        k="window_visibility";
    } else if(starts("bindApplication")) {
        k="bind";p.anchor=true;
    } else if(starts("perform")||starts("activity")) {
        static const std::regex life(R"(^(perform|activity)(Start|Resume|Pause|Stop)(?::([\w.$]+))?(?:[ |]|$))");
        std::smatch m;
        if(!std::regex_search(name,m,life))return false;
        k=m[1].str()+m[2].str();
        // Coarse activity callbacks and named perform callbacks often wrap
        // the same transition. Keep both facts and only cut at the named one.
        p.anchor=m[1].str()=="perform";
        if(m[3].matched)a["component"]=m[3].str();
    } else if(s.find("ReportEventFirstFrame app pid ")!=s.npos) {
        k="first_frame_report";number("subject_pid","app pid ");
    } else if(starts("ReceiveVsync ")) {
        k="receive_vsync";number("frame_id","vsyncId:");
    } else if(starts("Choreographer#doFrame ")||starts("Choreographer::doFrame ")) {
        k="do_frame";number("frame_id","doFrame ");
    } else if(starts("DrawFrames setSurfaceName ")) {
        k="render_surface";
    } else if(starts("DrawFrames ")||starts("DrawFrame ")||s=="DrawFrame") {
        k="render_frame";number("frame_id",starts("DrawFrames ")?"DrawFrames ":"DrawFrame ");
    } else if(starts("MSG_WINDOW_FOCUS_CHANGED")||starts("onWindowFocusChanged")||starts("windowFocusChanged")) {
        k="focus_change";a["state"]=token(s.substr(0,s.find_first_of(": =(")));
    } else if(s.find(" visibilityChanged oldVisibility=")!=s.npos) {
        k="visibility";a["before"]=token("oldVisibility=");a["after"]=token("newVisibility=");
    } else if(starts("OnBoundsSizeChanged")) {
        k="bounds";number("node_id","node:");number("width","width:");number("height","height:");
    } else if(starts("WindowScene::")&&s.find("StartingWindow")!=s.npos) {
        if(starts("WindowScene::AddChild"))k="starting_window_add";
        else if(starts("WindowScene::RemoveChild"))k="starting_window_remove";
        else return false;
    } else if(starts("INTERACTION_APP_JANK:")) {
        k="scene_jank";a["scene"]=token("sceneId");number("max_frame_ms","maxFrameTime=");
        number("reported_start_ms","startTime=");
        const auto pos=s.find("jankCount=[");
        if(pos!=s.npos) {
            Array counts;auto cursor=s.data()+pos+11,last=s.data()+s.size();
            while(cursor<last) {
                I n=0;const auto parsed=std::from_chars(cursor,last,n);
                if(parsed.ec!=std::errc{})break;
                counts.emplace_back(n);cursor=parsed.ptr;
                if(cursor==last||*cursor!=',')break;
                ++cursor;
            }
            if(cursor<last&&*cursor==']')a["buckets"]=std::move(counts);
        }
    } else if(starts("scale from (")||starts("translate from (")) {
        static const std::regex transform(R"(from \((-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?)\) to \((-?\d+(?:\.\d+)?), (-?\d+(?:\.\d+)?)\))");
        std::smatch m;
        if(!std::regex_search(name,m,transform))return false;
        k=starts("scale")?"scale":"translate";
        a["from"]=Array{std::stod(m[1]),std::stod(m[2])};a["to"]=Array{std::stod(m[3]),std::stod(m[4])};
        number("node_id","id:");a["tag"]=token("tag:");
    } else if(starts("Animation start and current sceneId=")||starts("Animation end and current sceneId=")) {
        k=starts("Animation start")?"animation_start":"animation_end";a["scene"]=token("sceneId=");
    } else if(starts("CustomNodeUpdate name:")) {
        k="node_update";a["component"]=token("name:");number("node_id","id:");
    } else if(starts("LazyForEach active range")) {
        k="active_range";number("parent_id","parentId");number("first","start");number("last","end");
        number("cache_first","cacheStart");number("cache_last","cacheEnd");
    } else if(starts("OnImageLoadSuccess [")) {
        k="image_loaded";number("node_id","Success [");a["media"]=s.find("file://media/")!=s.npos;
    } else if(starts("FrameNode[")&&s.find("::RenderTask")!=s.npos) {
        k="render_task";number("node_id","[id:");number("parent_id","[parentId:");a["component"]=token("FrameNode[");
    } else {
        static constexpr std::pair<std::string_view,const char*> prefix[]={
            {"onPageShow","page_show"},{"onPageHide","page_hide"},{"NavDestinationChange","navigation"},
            {"draw-VRI[","draw"},{"drawLayer","draw_layer"},
            {"onFrameAvailable","buffer_available"},{"queueBuffer","queue_buffer"},
            {"layout","layout"},{"inflate","inflate"},{"RV Scroll","scroll"},{"RV CreateView","create_view"},
            {"RV onCreate","create_view"},{"RV OnLayout","list_layout"},{"RV Prefetch","prefetch"},
            {"androidx.compose.ui.platform.ComposeView","compose"},{"QueryThumbnail ","thumbnail_query"},
            {"StartDecoding","decode_start"},{"OnReachEnd","reach_end"},{"ScrollBy","scroll_by"}};
        for(auto [pattern,label]:prefix)if(starts(pattern)){k=label;break;}
        if(k.empty()&&(s.find("Gesture::")!=s.npos||s.find("ACTION_")!=s.npos)){
            behavior_marker(name,p.layer=="harmony"||p.layer=="host",
                [&](std::string category,std::string stage,std::string action,std::string={},bool=false,std::string={}){
                    if(category!="input")return;
                    k=stage=="recognition"?action+"_gesture":"input_receive";
                    a["action"]=action;
                });
        }
        if(k.empty())return false;
    }
    return true;
}

// Stable callback semantics only. A focus message without a state is
// evidence of a transition, never evidence of gaining or losing focus.
inline std::string phase_identity(const Point& p,std::string& resumed) {
    if(p.end<p.stamp)return {};
    const auto param=[&](const char* key){
        const auto it=p.params.find(key);
        return it==p.params.end()?std::string():it->second.text();
    };
    if(p.kind.rfind("ability_",0)==0||p.kind=="page_show"||p.kind=="page_hide")return p.kind;
    if(p.kind.rfind("perform",0)==0) {
        const auto name=param("component");
        resumed=p.kind=="performResume"?name:std::string();
        return name.empty()?std::string():p.kind+":"+name;
    }
    if(p.kind=="focus_change") {
        const auto state=param("state");
        // A bare dispatcher message carries no focus state. Only pair it
        // in the context of the same observed foreground component.
        if(state.empty())return resumed.empty()?std::string():"focus_change:after:"+resumed;
        if(state=="true"||state=="1")return "focus_change:gain";
        if(state=="false"||state=="0")return "focus_change:loss";
    }
    if(p.kind=="visibility") {
        const auto from=param("before"),to=param("after");
        if(!from.empty()&&!to.empty()&&from!=to)return "visibility:"+from+":"+to;
    }
    return {};
}

inline std::string matching_phase(Point& p,const std::string& name,bool harmony,std::string& resumed) {
    std::string_view raw=name;
    if(raw.substr(0,2)=="H:"){
        if(!harmony)return {};
        raw.remove_prefix(2);
    }
    p.layer=harmony?"harmony":"android";
    // Only page notifications can be phase callbacks. Avoid materializing
    // high-volume class and component observations during frame matching.
    if(harmony&&raw.substr(0,6)=="onPage"&&page_point(p,name)){
        if(p.kind=="page_show"||p.kind=="page_hide")return phase_identity(p,resumed);
        return {};
    }
    if(harmony){
        if(raw.find("JsUIAbility::On")==raw.npos&&raw.find("onPage")!=0)return {};
    }else if(raw.find("perform")!=0&&raw.find("MSG_WINDOW_FOCUS_CHANGED")!=0&&
             raw.find("onWindowFocusChanged")!=0&&raw.find("windowFocusChanged")!=0&&
             raw.find(" visibilityChanged oldVisibility=")==raw.npos)return {};
    return describe(p,name)?phase_identity(p,resumed):std::string{};
}

inline void check(const ControlView& control) {
    if(control.cancelled&&*control.cancelled)throw std::runtime_error("operation timeline cancelled");
}

// Output hints belong to the operation owner, including its worker threads.
// Never copy Surface names, web addresses, codec payloads or player metadata.
using OutputStreams=std::map<std::pair<std::string,I>,Array>;
inline const char* output_kind(std::string_view s,std::string_view worker,bool harmony) {
    if(harmony&&s.substr(0,2)=="H:")s.remove_prefix(2);
    const auto starts=[&](std::string_view prefix){return s.substr(0,prefix.size())==prefix;};
    const auto named=[&](std::string_view part){return worker.find(part)!=worker.npos;};
    if(harmony){
        if(starts("AudioRenderer::Write|"))return "audio_write";
        constexpr std::string_view enqueue="AudioRenderer::Enqueue dataLength:";
        if(s=="AudioRenderer::Write"||(starts(enqueue)&&s.size()>enqueue.size()&&
           s[enqueue.size()]>='1'&&s[enqueue.size()]<='9'))return "audio_write";
        if(starts("KeyAction AudioRenderer::Start "))return "audio_start";
        if(starts("KeyAction AudioRenderer::Pause")||starts("KeyAction AudioRenderer::Stop ")||
           starts("KeyAction AudioRenderer::Release "))return "audio_stop";
        if(starts("WebPattern::OnVisibleAreaChange,")){
            if(s.find("isVisible: 1")!=s.npos)return "web_visible";
            if(s.find("isVisible: 0")!=s.npos)return "web_hidden";
        }
        if(starts("WebPattern::OnDirtyLayoutWrapperSwap,"))return "web_layout";
        if((starts("int")||starts("void")||starts("OHOS::")||starts("PreviewOutput"))&&s.find("PreviewOutputListenerManager::OnFrame")!=s.npos){
            if(s.find("::OnFrameStarted(")!=s.npos||s.find("::OnFrameResumed(")!=s.npos)return "preview_start";
            if(s.find("::OnFrameEnded(")!=s.npos||s.find("::OnFramePaused(")!=s.npos||
               s.find("::OnFrameError(")!=s.npos)return "preview_end";
        }
        if(starts("HiPlayerImpl::Play")||starts("HiPlayerImpl::Resume"))return "player_start";
        if(starts("HiPlayerImpl::Stop")||starts("HiPlayerImpl::Reset")||starts("HiPlayerImpl::Pause|")||s=="HiPlayerImpl::Pause"||
           starts("HiPlayerImpl::Freeze"))return "player_stop";
    }else{
        if(s=="AwContents.onDraw"||s=="HardwareRenderer::DrawAndSwap")return "web_draw";
        if(s=="MediaCodec::renderOutputBufferAndRelease#native")return "video_render";
        if(s=="aaWrNow")return "audio_write";
    }
    const bool flush=harmony?starts("NativeWindowFlushBuffer"):
        s=="eglSwapBuffers"||s=="eglSwapBuffersWithDamageKHR";
    const bool surface=!harmony&&starts("onFrameAvailable - ")&&s.find("SurfaceView[")!=s.npos;
    if(flush||surface){
        if((surface||harmony)&&(named("VOut")||named("VideoOut")||named("VideoRender")||named("VideoSink")))return "video_output";
        if(named("CameraPreview")||named("CameraRender"))return "preview_output";
        if(named("Map-GL")||named("MapGL")||named("MapRender"))return "map_output";
    }
    return nullptr;
}

// Read structured bundle fields, never arbitrary dotted text
// (paths, classes, window titles). A PID-bearing record must name this producer.
inline std::string_view harmony_package(std::string_view s,I producer,bool owner) {
    if(s.substr(0,2)=="H:")s.remove_prefix(2);
    if(s.empty())return {};
    if(s.front()=='['){
        const auto tag=s.find("]#");
        if(tag!=s.npos)s.remove_prefix(tag+2);
    }
    s=s.substr(0,s.find('|'));
    const auto take=[&](std::string_view prefix){
        if(s.substr(0,prefix.size())!=prefix)return false;
        s.remove_prefix(prefix.size());
        return true;
    };
    const auto matches=[&](std::string_view field){
        I pid=0;
        const auto r=std::from_chars(field.data(),field.data()+field.size(),pid);
        return r.ec==std::errc{}&&pid==producer&&r.ptr==field.data()+field.size();
    };
    if(take("HandleStateTransition, ")||take("SetApplicationStatus: ")){
        const auto end=s.find("_[");
        const auto close=s.find(']',end);
        if(close==s.npos||!matches(s.substr(end+2,close-end-2)))return {};
        s=s.substr(0,end);
        const auto uid=s.find_first_not_of("0123456789");
        return uid!=s.npos&&uid>0&&s[uid]=='_'?s.substr(uid+1):s;
    }
    if(take("OnProcessCreated: ")){
        const auto split=s.rfind('_');
        if(split!=s.npos&&matches(s.substr(split+1)))return s.substr(0,split);
        return {};
    }
    if(take("ProcessQosChangeLocked")||take("ThreadQosChangeLocked")){
        const auto at=s.find("pid["),pkg=s.find("processName[");
        if(at==s.npos||pkg==s.npos||!matches(s.substr(at+4,s.find(']',at)-at-4)))return {};
        s.remove_prefix(pkg+12);
        return s.substr(0,s.find(']'));
    }
    if(take("Create[WindowScene][self:")){
        const auto field=s.find("][");
        if(field==s.npos||s.back()!=']')return {};
        return s.substr(field+2,s.size()-field-3);
    }
    if(take("OnAttachToFrameNode[")||take("OnAttachToMainTree[")){
        const auto field=s.find("][name:");
        if(field==s.npos||s.back()!=']')return {};
        return s.substr(field+7,s.size()-field-8);
    }
    if(take("RSJankStats::")){
        const auto first=s.find(", ");
        if(first==s.npos||s.find(": ")>=first)return {};
        s.remove_prefix(first+2);
        return s.substr(0,s.find(','));
    }
    if(owner&&take("SourceTextModule::Evaluate, entryPoint:"))return s.substr(0,s.find('/'));
    if(take("IconStart ")||take("NotifyAppStartFromIcon"))return s;
    if(take("EXACT_PREREAD:")||take("[Window]")||take("WindowScene::")||take("AbilityManagerService::")){
        const auto field=s.find("bundleName:");
        if(field==s.npos)return {};
        s.remove_prefix(field+11);
        while(!s.empty()&&s.front()==' ')s.remove_prefix(1);
        const auto pid=s.find(", pid:");
        if(pid!=s.npos&&pid+6<s.size()&&!matches(s.substr(pid+6)))return {};
        return s.substr(0,s.find_first_of(" ,"));
    }
    return {};
}

inline Value scan(const facts::Store& store,const Value& source,const Value& query,
                  I start,I end,const ControlView& control,const Value* aligned=nullptr,
                  std::set<std::string>* focus_nodes=nullptr) {
    auto platform=source.at("analysis_platform").text();
    if(platform.empty())platform=source.at("platform").text();
    const bool mixed=platform=="guest",oh=platform=="harmony"||platform=="openharmony";
    const I origin=query.at("origin_ns").integer(-1),stop=query.at("operation_end_ns").integer(-1);
    const auto side=query.at("side").text(),app=query.at("application").text();
    const auto& owners=query.at("marker_pids");
    const auto& lane=query.at("drawing");
    const I thread=query.at("drawing_tid").integer();
    if((!mixed&&!oh&&platform!="android"&&platform!="aosp")||
       source.at("source_id").text().empty()||!std::holds_alternative<Object>(owners.data)||
       start>origin||stop<=origin||stop>end||(side!="target"&&side!="baseline"&&side!="single"))
        throw std::invalid_argument("invalid operation timeline source, scope or bounds");
    std::vector<Point> points;
    const bool replay=query.at("replay_interactions").integer()!=0;
    OutputStreams streams;
    facts::PackageIndex packages;
    const bool truncated=app.size()==facts::package_comm_length;
    const bool private_name=facts::private_comm(app);
    if(truncated){
        packages.witness(app,query.at("framework_package").text());
        if(oh&&!private_name){
            for(const auto key:{"application","application_name","bundle_name"}){
                const auto value=source.at(key).text();
                if(value.size()>facts::package_comm_length||std::string_view(key)=="bundle_name")
                    packages.witness(app,value);
            }
        }
        if((private_name||(oh))&&thread>0){
            const auto* pid=store.process_id(thread);
            const auto& names=store.metadata.at("process_names");
            if(pid&&*pid==thread&&*pid==owners.at(mixed?"guest":oh?"harmony":"android").integer()&&!names.null()){
                const auto name=names.at(std::to_string(*pid)).text();
                if(name!=app)packages.witness(app,name);
            }
        }
    }
    // Legacy Android compositor slots and camera service calls are context only.
    // Match an exact package boundary and a camera component before correlating.
    const auto surfacePrefix="SurfaceView - "+app+"/";
    std::vector<std::pair<I,I>> requests;
    std::vector<std::tuple<I,I,I>> cameraSlots;
    // AOSP publishes focus and motion to the same input channel. Keep
    // operation-local ordinals only, never the token, title or component.
    std::map<std::string,I,std::less<>> windows;
    const auto window_key=[&](std::string_view channel) {
        if(channel.size()>=9&&channel.substr(channel.size()-9)==" (server)")channel.remove_suffix(9);
        const auto found=windows.find(channel);
        if(found!=windows.end())return found->second;
        const auto key=I(windows.size()+1);
        windows.emplace(channel,key);
        return key;
    };
    const auto observe=[&](const std::string& name,I stamp,I finish,I tid,I pid,I line,bool inflating=false,bool synchronous=true) {
        const bool host=name.compare(0,2,"H:")==0;
        if(truncated&&!oh&&!host&&stamp>=origin&&stamp<stop&&
           !name.empty()&&(name.front()=='s'||name.front()=='l'))packages.witness(app,facts::launch_package(name));
        const std::string layer=mixed?(host?"host":"guest"):oh?"harmony":"android";
        const auto selected=owners.at(layer).integer();
        const bool owner=selected>0&&selected==pid;
        if(oh&&truncated&&!private_name&&selected>0&&stamp<stop&&
           name.find(app)!=std::string::npos){
            const auto bundle=harmony_package(name,selected,owner);
            if(bundle==app||facts::matches_package_comm_suffix(app,bundle))packages.add(bundle);
        }
        const bool cuj=!name.compare(0,2,"J<");
        // InputTransport publishes focus from the dispatcher, not the app.
        // Accept only a window token plus a structural package/component.
        // The raw channel, title and component never enter the replay.
        if(!oh&&!host&&stamp<stop&&name.compare(0,17,"publishFocusEvent")==0){
            const auto focus=window_markers::input_focus(name);
            if(stamp>=start&&truncated&&!private_name&&focus.gained&&focus.package==app)packages.add(focus.package);
            if(!focus.package.empty())points.push_back(Point{stamp,tid,pid,line,finish,layer,"input_focus",
                {{"package",std::string(focus.package)},{"state",focus.gained?"true":"false"},
                 {"window_key",window_key(focus.channel)}}});
            return;
        }
        if(!cuj&&query.at("context").text()!="all"&&!owner&&!host&&!oh&&name.compare(0,12,"notifyMotion")&&name.compare(0,18,"publishMotionEvent"))return;
        Point p{stamp,tid,pid,line,finish,layer,{},{}};
        if(owner&&synchronous&&(!host||oh||mixed)&&(stamp>=origin||oh||name.compare(0,7,"perform")==0||
           name.compare(0,8,"activity")==0)&&page_point(p,name,inflating)){
            // Background inflation/type records remain local to the worker.
            // Never turn a worker route or lifecycle marker into a UI callback.
            if(thread>0&&tid!=thread&&layer!="host"&&p.kind!="view_type"&&p.kind!="component_type"&&
               p.kind!="class_descriptor"&&p.kind!="preload_call")return;
            // An inflated class can also carry an existing UI marker (ComposeView).
            if(inflating||p.kind=="component_type"){
                Point marker{stamp,tid,pid,line,finish,layer,{},{}};
                if(describe(marker,name))points.push_back(std::move(marker));
            }
            points.push_back(std::move(p));
            return;
        }
        if((cuj||host||oh||owner)&&system_interaction(p,name,app,owner,selected,stamp>=origin?focus_nodes:nullptr)){
            points.push_back(std::move(p));
            return;
        }
        if(owner&&!oh&&tid==thread&&name=="Choreographer#doFrame")p.kind="do_frame";
        else if(!describe(p,name))return;
        if((p.kind=="scroll_by"||p.kind=="input_dispatch"||p.kind=="input_notify"||p.kind=="input_delivery")){
            // Keep fractional offsets. A missing coordinate is not zero.
            const auto scalar=[&](std::string_view key,const char* field){
                auto pos=name.find(key);
                while(pos!=name.npos&&pos>0&&std::string_view(" (,").find(name[pos-1])==name.npos)
                    pos=name.find(key,pos+1);
                if(pos==name.npos)return;
                std::istringstream input(name.substr(pos+key.size()));
                input.imbue(std::locale::classic());
                double value;
                if(input>>value&&std::isfinite(value)&&
                   (input.eof()||std::string_view(",)| ").find(char(input.peek()))!=name.npos))p.params[field]=value;
            };
            if(p.kind=="scroll_by"){
                scalar("offset:","offset");
                const auto id=name.find(", id:");
                if(id!=name.npos){
                    I node=0;
                    if(std::from_chars(name.data()+id+5,name.data()+name.size(),node).ec==std::errc{})p.params["node_id"]=node;
                }
            }else{
                scalar("x=","x");
                scalar("y=","y");
            }
        }
        // VRI tags are title suffixes. Compare privately with the resumed
        // Activity below, never publish an arbitrary window title as a route.
        if(owner&&tid==thread&&(layer=="android"||layer=="guest")&&p.kind=="draw"&&
           name.size()>10&&name.size()<=110&&name.compare(0,9,"draw-VRI[")==0&&name.back()==']')
            p.params["_vri"]=name.substr(9,name.size()-10);
        // AOSP InputTransport publishes the same action to monitor channels.
        // Keep only the structural package until identity resolution below.
        if((layer=="android"||layer=="guest")&&p.kind=="input_dispatch"){
            constexpr std::string_view prefix="publishMotionEvent(inputChannel=";
            std::string_view channel=name;
            if(channel.substr(0,prefix.size())==prefix){
                channel.remove_prefix(prefix.size());
                const auto slash=channel.find('/'),space=channel.find(' '),field=channel.find(", action=");
                if(space>0&&space<slash&&slash<field&&field!=channel.npos&&
                   channel.substr(0,space).find_first_not_of("0123456789ABCDEFabcdef")==channel.npos){
                    const auto pkg=channel.substr(space+1,slash-space-1);
                    if(facts::package_label(pkg)){
                        p.params["channel_package"]=std::string(pkg);
                        p.params["window_key"]=window_key(channel.substr(0,field));
                    }
                }
            }
        }
        const auto& k=p.kind;
        if(!owner&&k!="touch"&&k!="input_notify"&&k!="input_dispatch"&&k!="launch_from_icon"&&
           k!="first_frame_report"&&k!="scene_jank"&&k!="bounds"&&k!="starting_window_add"&&
           k!="starting_window_remove"&&k!="scale"&&k!="translate"&&k!="animation_start"&&k!="animation_end"&&
           query.at("context").text()!="all")return;
        points.push_back(std::move(p));
    };
    // Earlier gap markers can seed focus, never expand the operation clock.
    const I focus_start=replay?query.at("focus_start_ns").integer(start):start;
    const auto focus_marker=[&](std::string_view s){
        if(!oh&&s.substr(0,17)=="publishFocusEvent")return true;
        if(!oh&&!mixed)return false;
        if(s.substr(0,2)=="H:")s.remove_prefix(2);
        return s.substr(0,window_markers::surface.size())==window_markers::surface||
            (oh&&s.substr(0,window_markers::draw.size())==window_markers::draw&&
             !window_markers::instance(app,s.substr(window_markers::draw.size(),s.find(']')-window_markers::draw.size())).empty())||
            s.substr(0,18)=="[SCB]consumeEvent ";
    };
    for(const auto& [tid,calls]:store.function_threads()) {
        check(control);
        const auto* worker=store.thread_name(tid);
        const auto ownerPid=owners.at(mixed?"guest":oh?"harmony":"android").integer();
        const bool views=!oh;
        I inflateEnd=-1;
        auto it=std::lower_bound(calls.begin(),calls.end(),focus_start,[](const auto& f,I at){return f.start()<at;});
        for(;it!=calls.end()&&it->start()<end;++it) {
            if((it->line&4095)==0)check(control);
            if(it->start()<start){
                if(focus_marker(it->name()))
                    observe(it->name(),it->start(),it->end(),tid,it->pid,it->line);
                continue;
            }
            if(!oh&&!mixed&&ownerPid>0&&!app.empty()&&it->start()>=origin&&it->start()<stop&&it->closed){
                const std::string_view s=it->name();
                if(s=="camera3->process_capture_request")requests.emplace_back(it->start(),it->line);
                else if(s.substr(0,surfacePrefix.size())==surfacePrefix){
                    const auto suffix=s.substr(surfacePrefix.size());
                    const auto colon=suffix.find(": ");
                    const auto component=suffix.substr(0,colon);
                    if(colon!=s.npos&&component.substr(component.rfind('.')+1).find("Camera")!=s.npos&&
                       suffix.size()>colon+2&&suffix.find_first_not_of("0123456789",colon+2)==s.npos)
                        cameraSlots.emplace_back(it->start(),tid,it->line);
                }
            }
            if(ownerPid>0&&it->pid==ownerPid&&it->start()>=origin&&it->start()<stop&&
               (!mixed||it->name().compare(0,2,"H:")!=0)){
                if(const auto* kind=output_kind(it->name(),worker?std::string_view(*worker):std::string_view{},oh)){
                    auto& samples=streams[{kind,tid}];
                    const auto us=(it->start()-origin)/1000;
                    // Audio activity drives an indicator, not a waveform or a sample count.
                    if(std::string_view(kind)!="audio_write"||samples.empty()||us-samples.back().items()[0].integer()>=50000)
                        samples.emplace_back(Array{us,it->line});
                }
            }
            if(private_name&&!oh&&it->asynchronous&&it->start()>=origin&&it->start()<stop&&
               !it->name().empty()&&it->name().front()=='B'&&thread==owners.at(mixed?"guest":"android").integer()){
                std::int64_t subject=0;
                const auto caller=facts::broadcast_process(it->name(),subject);
                if(subject==thread&&subject!=it->pid)packages.witness(app,caller);
            }
            const bool synchronous=views&&it->closed&&!it->asynchronous;
            if(synchronous&&it->name()=="inflate"&&it->pid==owners.at(mixed?"guest":"android").integer())
                inflateEnd=std::max<I>(inflateEnd,it->end());
            observe(it->name(),it->start(),it->closed?it->end():-1,tid,it->pid,it->line,
                    synchronous&&it->start()<inflateEnd&&it->end()<=inflateEnd,!it->asynchronous);
        }
    }
    for(const auto row:store.event_rows("instant_markers")) {
        const I t=row.at("timestamp_ns").integer();
        if(t>=focus_start&&t<end&&(t>=start||focus_marker(row.at("name").text())))observe(row.at("name").text(),t,t,row.at("emitter_tid").integer(),
                                   row.at("process_id").integer(),row.at("source_line").integer());
    }
    std::stable_sort(points.begin(),points.end(),[](const Point& x,const Point& y) {
        return std::tie(x.stamp,x.line,x.tid)<std::tie(y.stamp,y.line,y.tid);
    });
    // A host icon may corroborate an exact guest package for animation,
    // but cannot expand a guest comm or supply its frame owner.
    if(truncated&&oh)for(const auto& p:points)
        if(p.kind=="launch_from_icon"&&p.stamp<stop&&(!private_name||p.stamp>=origin))
            packages.witness(app,p.params.at("package").text());
    const auto resolved=packages.resolve(app);
    // An exact-length name is ambiguous only without a complete witness.
    // These known full bundle IDs also occur as bare main-thread comms.
    const bool exact=truncated&&resolved==app&&!private_name&&
        (packages.suffixes.count(app)||app=="com.tencent.mqq"||app=="com.immomo.momo"||app=="homs.vassistant");
    Array events,gestures,frames,callbacks,anchors,intervals,observations;
    std::map<std::tuple<std::string,I,I,std::string,I>,std::size_t> contacts;
    std::map<std::pair<std::string,I>,I> previous;
    std::map<std::tuple<std::string,I,I>,I> images;
    std::map<std::string,I> counts;
    I incomplete=0,coordinate_points=0;
    std::map<std::string,std::string> resumed;
    std::map<std::pair<I,std::string>,I> focusedSurfaces;
    std::optional<std::pair<I,std::string>> focusedWindow;
    std::string awaitingActivityDraw;
    I namedResumeEnd=-1;
    for(auto& p:points) {
        check(control);
        if(p.kind=="_app_focus"||p.kind=="_app_blur"||p.kind=="_app_draw"){
            const auto key=std::make_pair(p.pid,p.params.at("slot").text());
            if(p.kind=="_app_focus"){focusedSurfaces[key]=p.line;continue;}
            if(p.kind=="_app_blur"){
                focusedSurfaces.erase(key);
                if(!focusedWindow||*focusedWindow!=key)continue;
                focusedWindow.reset();
                p.params=Object{{"scene","AppBlur"}};
            }else{
                const auto hit=focusedSurfaces.find(key);
                if(hit==focusedSurfaces.end())continue;
                p.params.erase("slot");
                p.params["scene"]="AppWindow";
                p.params["focus_line"]=hit->second;
                focusedWindow=key;
                focusedSurfaces.erase(hit);
            }
            p.kind="surface_focus";
        }else if(p.kind=="surface_focus"){
            focusedSurfaces.clear();
            focusedWindow.reset();
        }
        const auto& k=p.kind;
        const auto id=I(events.size());
        const auto* process=store.process_id(p.tid);
        const auto selected=owners.at(p.layer).integer();
        const bool owner=selected>0&&selected==p.pid;
        const bool subject=k=="first_frame_report"&&selected>0&&p.params["subject_pid"].integer()==selected;
        const bool launch=k=="launch_from_icon"&&!resolved.empty()&&p.params["package"].text()==resolved;
        if(k=="input_dispatch"){
            const auto it=p.params.find("channel_package");
            if(it!=p.params.end()){
                const auto pkg=it->second.text();
                p.params.erase(it);
                if(!resolved.empty()&&pkg==resolved.substr(0,resolved.find(':'))&&pkg.find('.')!=std::string::npos&&
                   (resolved!=app||!truncated||exact))p.params["app_channel"]=1;
                else if(mixed&&query.at("project_channels").integer())p.params["_guest_channel"]=pkg;
                else p.params.erase("window_key");
            }
        }
        const bool inside=p.stamp>=origin&&p.stamp<stop;
        const auto phase=inside&&owner&&p.tid==thread?phase_identity(p,resumed[p.layer]):std::string();
        if(owner&&p.tid==thread&&(p.layer=="android"||p.layer=="guest")){
            // The old Activity may stop after the new one resumes. Track
            // pending first draw independently of frame phase matching.
            if(inside&&(k=="performResume"||k=="activityResume"||k=="performPause"||k=="activityPause"||
                        k=="performStop"||k=="activityStop"||k=="activity_destroy")){
                const auto component=p.params.find("component");
                if(k=="activityResume")namedResumeEnd=component==p.params.end()?-1:p.end;
                if(k=="activityResume"||(k=="performResume"&&(component!=p.params.end()||p.stamp>=namedResumeEnd)))
                    awaitingActivityDraw=component!=p.params.end()&&p.end>=p.stamp?component->second.text():std::string{};
                else if(component!=p.params.end()&&component->second.text()==awaitingActivityDraw)
                    awaitingActivityDraw.clear();
            }
            if(k=="draw"&&!p.params.empty()){
                const auto tag=p.params.find("_vri");
                if(tag!=p.params.end()){
                    if(inside&&!awaitingActivityDraw.empty()&&
                       tag->second.text()==awaitingActivityDraw.substr(awaitingActivityDraw.rfind('.')+1)){
                        p.params["activity_draw"]=1;
                        awaitingActivityDraw.clear();
                    }
                    p.params.erase(tag);
                }
            }
        }
        Value params=std::move(p.params);
        // Preserve the original clock independently of playback coalescing.
        if(inside&&owner&&page_observation(k)){
            auto fields=params;
            std::get<Object>(fields.data).erase("component");
            observations.emplace_back(Array{p.stamp-origin,k,params.at("component").text(),p.line,p.layer,
                p.pid,process?Value(*process):Value(),p.tid,
                p.tid==thread?"drawing":thread>0?"other":"unknown",
                p.end>=p.stamp?Value(p.end-origin):Value(),std::move(fields)});
        }
        ++counts[k];
        bool contact=false;
        if(k=="touch") {
            const auto pointer=params.at("pointer").text(),action=params.at("action").text();
            if(!params.at("x").null())++coordinate_points;
            auto key=std::make_tuple(p.layer,p.pid,p.tid,pointer,params.at("window_id").integer(-1));
            if(pointer.empty())++incomplete;
            else if(action=="down") {
                contacts[key]=gestures.size();
                gestures.emplace_back(Object{{"start_ns",p.stamp},{"state","incomplete"},{"event_ids",Array{id}}});
            } else if(auto it=contacts.find(key);it!=contacts.end()) {
                auto& group=gestures[it->second];
                group["event_ids"].push(id);
                if(action=="up"||action=="cancel") {
                    contact=action=="up";
                    group["state"]=contact?"complete":"cancelled";
                    group["end_ns"]=p.stamp;
                    contacts.erase(it);
                }
            } else ++incomplete;
        }
        // Semantic intervals are per layer. Context is observable but never
        // expands operation time or supplies an analysis frame.
        if(!phase.empty()||(owner&&p.anchor&&k!="launch_from_icon")||launch||subject||
           (owner&&(k=="focus_change"||k=="page_show"||k=="page_hide"||k=="navigation"||
                     k.rfind("activity",0)==0||contact))) {
            const auto semantic=params.at("component").text();
            anchors.emplace_back(Object{{"event_id",id},{"timestamp_ns",p.stamp},{"kind",k},
                {"layer",p.layer},{"component",semantic},{"phase",phase},{"inside",inside},
                {"strength",!phase.empty()||(p.anchor&&p.end>=p.stamp)?"lifecycle":"reference"}});
            if(inside&&(p.anchor||!phase.empty())) {
                const auto key=std::make_pair(p.layer,selected);
                if(auto last=previous.find(key);last!=previous.end())intervals[last->second]["end_ns"]=p.stamp;
                previous[key]=I(intervals.size());
                intervals.emplace_back(Object{{"kind",k},{"start_ns",p.stamp},{"end_ns",stop},
                    {"layer",p.layer},{"event_id",id},{"basis","until_next_callback_or_operation_end"}});
            }
        }
        if(k=="image_loaded"||k=="render_task") {
            const I node=params.at("node_id").integer(-1);
            if(node>=0) {
                const auto key=std::make_tuple(p.layer,p.pid,node);
                if(k=="image_loaded")images[key]=id;
                else if(auto it=images.find(key);it!=images.end()&&params.at("component").text()=="Image") {
                    params["preceding_load_ref"]=it->second;
                    images.erase(it);
                }
            }
        }
        if(k=="do_frame"||k=="receive_vsync") {
            Value frame=Object{{"event_id",id},{"frame_id",params.at("frame_id")},{"callback_ns",p.stamp}};
            if(owner&&inside&&thread==p.tid&&p.end>=p.stamp) {
                if(auto it=previous.find({p.layer,selected});it!=previous.end())frame["behavior_index"]=it->second;
                callbacks.emplace_back(Object{{"_vnext_start_ns",p.stamp},{"_vnext_end_ns",p.end},
                    {"_operation_offset_us",(p.stamp-origin)/1000}});
                frame["offset_us"]=(p.stamp-origin)/1000;
            }
            frames.push_back(std::move(frame));
        }
        events.emplace_back(Object{{"timestamp_ns",p.stamp},{"offset_ns",p.stamp-origin},
            {"end_ns",p.end<0?Value():Value(p.end)},{"layer",p.layer},{"marker_pid",p.pid},
            {"thread_id",p.tid},{"process_id",process?Value(*process):Value()},{"source_line",p.line},
            {"scope",owner?"owner":subject?"subject":launch?"package":"context"},
            {"kind",k},{"params",std::move(params)}});
    }
    Array stages;
    std::map<I,std::pair<I,bool>> measurements;
    if(!lane.null()) {
        if(thread<=0||lane.at("source_id").text()!=source.at("source_id").text()||
           lane.at("origin_ns").integer(-1)!=origin||lane.at("thread_id").integer()!=thread||
           lane.at("duration_us").integer(-1)!=(stop-origin)/1000||lane.at("side").text()!=side)
            throw std::invalid_argument("drawing source, side, thread or operation clock mismatch");
        I cursor=0;
        for(const auto& span:lane.at("stages").items()) {
            const auto& cells=span.items();
            if(cells.size()!=5||cells[0].integer(-1)<cursor||cells[1].integer()<=cells[0].integer())
                throw std::invalid_argument("invalid drawing stage order");
            cursor=cells[1].integer();
            stages.push_back(span);
        }
        const auto points_text=lane.at("points").text();
        auto pos=points_text.data(),last=pos+points_text.size();
        while(pos<last) {
            I at=0,duration=0;
            auto field=std::from_chars(pos,last,at);
            if(field.ec!=std::errc{}||field.ptr==last||*field.ptr!=',')throw std::invalid_argument("invalid drawing timestamp");
            field=std::from_chars(field.ptr+1,last,duration);
            if(field.ec!=std::errc{}||field.ptr==last)throw std::invalid_argument("invalid drawing duration");
            pos=field.ptr;
            const bool jank=last-pos>=2&&pos[0]==','&&pos[1]=='1';
            if(jank)pos+=2;
            if(pos==last||*pos++!=';')throw std::invalid_argument("invalid drawing point");
            if(!measurements.emplace(at,std::make_pair(duration,jank)).second)
                throw std::invalid_argument("non-unique callback time in drawing lane");
        }
    } else if(aligned) {
        for(const auto& stage:aligned->at("stages").items()) {
            const auto& fields=stage.items();
            stages.emplace_back(Array(fields.begin(),fields.begin()+5));
        }
    } else stages=operation_analysis::single_drawing_stages(callbacks,(stop-origin+999)/1000,control);
    std::size_t stage=0;
    for(auto& f:frames) {
        const auto at=f.at("offset_us").integer(-1);
        if(at<0)continue;
        if(!lane.null()) {
            auto m=measurements.find(at);
            if(m==measurements.end())continue;
            f["duration_us"]=m->second.first;f["jank"]=m->second.second;
            measurements.erase(m);
        }
        while(stage<stages.size()&&stages[stage].items()[1].integer()<=at)++stage;
        if(stage<stages.size()&&stages[stage].items()[0].integer()<=at)f["stage_index"]=I(stage);
    }
    Object coverage;
    for(const auto& [kind,n]:counts)coverage[kind]=n;
    Value clock;
    if(!lane.null()&&measurements.empty()&&!callbacks.empty())
        clock=Object{{"source_id",source.at("source_id")},{"peer",lane.at("peer")},
            {"thread_id",thread},{"start_ns",origin},{"end_ns",stop},
            {"first_ns",callbacks.front().at("_vnext_start_ns")},{"missing",lane.at("missing")}};
    Value result=Object{{"schema","operation-timeline/1"},{"source_id",source.at("source_id")},{"platform",platform},
        {"drawing_clock",std::move(clock)},
        {"side",side},{"application",app},{"resolved_application",resolved},{"execution_id",query.at("execution_id")},{"operation",query.at("operation")},{"marker_pids",owners},
        {"trace_integrity",store.metadata.at("trace_integrity")},{"clock","trace_ns"},{"origin_ns",origin},{"operation_end_ns",stop},{"duration_ns",stop-origin},
        {"requested_ns",Array{start,end}},{"trace_bounds_ns",Array{store.first,store.last}},
        {"events",std::move(events)},{"gestures",std::move(gestures)},{"frames",std::move(frames)},
        {"anchors",std::move(anchors)},{"behavior_intervals",std::move(intervals)},{"drawing_tid",thread},
        {"drawing_stages",std::move(stages)},{"drawing_basis",!lane.null()?"frame_matching":callbacks.empty()?"unknown":"single_density"},
        {"coverage",Object{{"counts",std::move(coverage)},{"unbound_lane_points",I(measurements.size())},
            {"touch_coordinates",coordinate_points?"observed":"not_observed"},{"orphan_contacts",incomplete},
            {"presentation","not_evaluated"},{"host_guest_frame_link",mixed?"unknown":"not_applicable"}}}};
    if(query.at("preceding_work").integer()&&thread>0&&side!="baseline")
        result["preceding_work"]=preceding_work(store,thread,owners.at(mixed?"guest":oh?"harmony":"android").integer(),
                                              origin,mixed,oh,callbacks,control);
    if(!observations.empty())result["page_observations"]=std::move(observations);
    if(exact)result["verified_package"]=1;
    if(!requests.empty()&&!cameraSlots.empty()){
        std::sort(requests.begin(),requests.end());
        std::sort(cameraSlots.begin(),cameraSlots.end());
        std::size_t next=0,used=0;
        Array samples;
        for(auto [stamp,worker,line]:cameraSlots){
            while(next<requests.size()&&requests[next].first<=stamp)++next;
            if(next<2||next==used||stamp-requests[next-2].first>150000000)continue;
            used=next;
            samples.emplace_back(Array{(stamp-origin)/1000,line,requests[next-1].second,worker});
        }
        if(!samples.empty())streams[{"preview_candidate",0}]=std::move(samples);
    }
    if(!streams.empty()){
        Array media;
        for(auto& [key,samples]:streams)media.emplace_back(Array{key.first,key.second,std::move(samples)});
        result["media_tracks"]=std::move(media);
    }
    return result;
}

// Compact projections only. Neither raw Trace events nor replay annotations
// participate in pair selection. Repeated landmarks stay reference-only.
inline Value compare(const Value& timelines,const ControlView& control) {
    const auto& t=timelines.at("target");
    const auto& b=timelines.at("baseline");
    for(const auto* side:{"target","baseline"}) {
        const auto& row=timelines.at(side);
        if(row.at("schema").text()!="operation-timeline/1"||row.at("side").text()!=side||
           !std::holds_alternative<Array>(row.at("anchors").data))throw std::invalid_argument("invalid operation timeline pair");
    }
    const auto& x=t.at("anchors").items();
    const auto& y=b.at("anchors").items();
    const auto key=[](const Value& a) {
        return std::make_tuple(a.at("layer").text(),a.at("kind").text(),a.at("component").text(),a.at("phase").text());
    };
    std::map<decltype(key(t)),std::array<int,2>> frequency;
    for(const auto& a:x)++frequency[key(a)][0];
    for(const auto& a:y)++frequency[key(a)][1];
    const auto identity=[](const Value& row){
        return row.at("resolved_application").null()?row.at("application").text():row.at("resolved_application").text();
    };
    const bool scope=!identity(t).empty()&&identity(t)==identity(b)&&
        t.at("platform").text()==b.at("platform").text()&&!t.at("execution_id").text().empty()&&
        t.at("execution_id").text()==b.at("execution_id").text()&&!t.at("operation").text().empty()&&
        t.at("operation").text()==b.at("operation").text();
    const auto loss=[](const Value& row) {
        return !row.at("trace_integrity").null()&&row.at("trace_integrity").at("status").text()=="loss_observed";
    };
    const bool partial=loss(t)||loss(b);
    const auto unique=[&](const Value& a){const auto& n=frequency.at(key(a));return n[0]==1&&n[1]==1;};
    const auto strong=[&](const Value& a,const Value& b) {
        return unique(a)&&a.at("strength").text()=="lifecycle"&&b.at("strength").text()=="lifecycle";
    };
    const auto gain=[&](std::size_t i,std::size_t j)->std::optional<std::array<double,2>> {
        if(key(x[i])!=key(y[j]))return std::nullopt;
        return std::array<double,2>{strong(x[i],y[j])?1.:0.,1.};
    };
    const auto matches=ordered_pairs<2>(x.size(),y.size(),gain,[&]{check(control);});
    Array pairs,ranges,unknown;
    std::vector<bool> left(x.size()),right(y.size());
    std::size_t next_x=0,next_y=0;
    bool previous=false;
    for(auto [i,j]:matches) {
        const auto& a=x[i];const auto& c=y[j];
        left[i]=true;right[j]=true;
        const bool inside=std::get<bool>(a.at("inside").data)&&std::get<bool>(c.at("inside").data);
        const bool confirmed=scope&&!partial&&strong(a,c);
        pairs.emplace_back(Object{{"target",a.at("event_id")},{"baseline",c.at("event_id")},
            {"kind",a.at("kind")},{"layer",a.at("layer")},{"in_operation",inside},
            {"status",confirmed?"confirmed":"reference"},
            {"reason",!scope?"scope_unverified":partial?"trace_loss":!unique(a)?"repeated":
                confirmed?"unique_ordered_lifecycle":"auxiliary_observation"}});
        if(confirmed&&inside&&previous&&i==next_x&&j==next_y&&a.at("layer").text()==x[i-1].at("layer").text()) {
            const auto l=x[i-1].at("timestamp_ns").integer(),r=a.at("timestamp_ns").integer();
            const auto u=y[j-1].at("timestamp_ns").integer(),v=c.at("timestamp_ns").integer();
            if(l<r&&u<v)ranges.emplace_back(Object{{"target_ns",Array{l,r}},{"baseline_ns",Array{u,v}},
                {"start_pair",I(pairs.size()-2)},{"end_pair",I(pairs.size()-1)},{"status","confirmed"}});
        }
        previous=confirmed&&inside;next_x=i+1;next_y=j+1;
    }
    for(int side=0;side<2;++side) {
        const auto& sequence=side?y:x;
        for(std::size_t i=0;i<sequence.size();++i)if(!(side?right:left)[i]) {
            const auto& a=sequence[i];
            unknown.emplace_back(Object{{"side",side?"baseline":"target"},{"event_id",a.at("event_id")},
                {"status","unknown"},{"reason",frequency.at(key(a))[1-side]?"order_or_count_conflict":"missing_counterpart"}});
        }
    }
    Array drawing;
    const auto peer=[](const Value& a,const Value& b) {
        const auto& clock=a.at("drawing_clock");
        if(clock.null()||clock.at("peer").null()||b.at("drawing_clock").null())return false;
        const auto& other=clock.at("peer");
        return other.at("source_id").text()==b.at("source_id").text()&&
            other.at("origin_ns").integer()==b.at("drawing_clock").at("start_ns").integer()&&
            other.at("thread_id").integer()==b.at("drawing_clock").at("thread_id").integer();
    };
    if(scope&&peer(t,b)&&peer(b,t)) {
        Value lane=Object{{"platform",t.at("platform")}};
        for(auto side:{"target","baseline"}) {
            lane[side]=timelines.at(side).at("drawing_clock");
            lane[side]["stages"]=timelines.at(side).at("drawing_stages");
        }
        drawing=operation_analysis::drawing_windows(lane,t.at("application").text(),5);
    }
    return Object{{"schema","operation-timeline-pair/1"},{"target_source",t.at("source_id")},
        {"drawing_ranges",std::move(drawing)},
        {"baseline_source",b.at("source_id")},{"target_duration_ns",t.at("duration_ns")},
        {"baseline_duration_ns",b.at("duration_ns")},{"event_pairs",std::move(pairs)},
        {"unpaired",std::move(unknown)},{"behavior_ranges",std::move(ranges)},
        {"outside_ranges","unknown"}};
}
}
