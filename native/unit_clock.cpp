#include "unit_clock.h"
#include <algorithm>
#include <cctype>
#include <limits>
#include <optional>
#include <string>

namespace perfsage::unit {
namespace {
using V=facts::Value;using O=facts::Object;using A=facts::Array;using I=std::int64_t;
const V& field(const V& value,const char* key){
    static const V empty;const auto* object=std::get_if<O>(&value.data);
    if(!object)return empty;const auto item=object->find(key);return item==object->end()?empty:item->second;
}
bool add(I a,I b,I& result){
    if((b>0&&a>(std::numeric_limits<I>::max)()-b)||(b<0&&a<(std::numeric_limits<I>::min)()-b))return false;
    result=a+b;return true;
}
bool subtract(I a,I b,I& result){
    if((b>0&&a<(std::numeric_limits<I>::min)()+b)||(b<0&&a>(std::numeric_limits<I>::max)()+b))return false;
    result=a-b;return true;
}
bool digit(char c){return c>='0'&&c<='9';}
// Gregorian civil date to days since 1970-01-01; independent of process TZ.
I civil_days(int year,unsigned month,unsigned day){
    year-=month<=2;const int era=(year>=0?year:year-399)/400;
    const unsigned yoe=static_cast<unsigned>(year-era*400);
    const unsigned doy=(153*(month>2?month-3:month+9)+2)/5+day-1;
    return static_cast<I>(era)*146097+yoe*365+yoe/4-yoe/100+doy-719468;
}
V capture_time(std::string path){
    const auto slash=path.find_last_of("/\\");if(slash!=std::string::npos)path.erase(0,slash+1);
    const auto at=path.find('@');const bool underscore=at==std::string::npos;
    if(underscore){
        const auto dot=path.find_last_of('.');if(dot==std::string::npos)return {};
        auto extension=path.substr(dot);
        std::transform(extension.begin(),extension.end(),extension.begin(),[](unsigned char c){return char(std::tolower(c));});
        if(extension!=".ftrace")return {};
        path.resize(dot);
    }else path.resize(at);
    std::string date;
    for(std::size_t i=0;i<path.size();){
        if(!digit(path[i])){++i;continue;}const auto begin=i;while(i<path.size()&&digit(path[i]))++i;
        if(i-begin==14){if(!date.empty())return {};date=path.substr(begin,14);}
    }
    if(date.empty())return {};
    if(underscore&&path.find("_"+date+"_")==std::string::npos)return {};
    auto n=[&](std::size_t at,std::size_t count){int value=0;for(std::size_t i=at;i<at+count;++i)value=value*10+date[i]-'0';return value;};
    const int year=n(0,4),month=n(4,2),day=n(6,2),hour=n(8,2),minute=n(10,2),second=n(12,2);
    if(year<1||month<1||month>12||hour>23||minute>59||second>59)return {};
    const int lengths[]={31,28,31,30,31,30,31,31,30,31,30,31};
    const bool leap=year%4==0&&(year%100!=0||year%400==0);
    if(day<1||day>lengths[month-1]+(month==2&&leap?1:0))return {};
    const I seconds=civil_days(year,static_cast<unsigned>(month),static_cast<unsigned>(day))*86400+hour*3600+minute*60+second-8*3600;
    return O{{"capture_start_unix_us",seconds*1000000},{"timezone","Asia/Shanghai"},
        {"precision_us",1000000},{"origin",underscore?"filename_underscore":"filename_before_at"}};
}
}

V source_clock_alignment(const V& descriptor,const facts::Store& store){
    auto name=field(descriptor,"capture_name").text();if(name.empty())name=field(descriptor,"path").text();
    const V capture=capture_time(name);
    const auto* observed=std::get_if<I>(&field(store.metadata,"first_observed_event_ns").data);
    const I first=observed?*observed:store.first;
    auto unavailable=[&](const char* status){return V(O{{"status",status},{"capture",capture},{"first_observed_ns",first>=0?V(first):V()}});};
    if(const auto* points=std::get_if<A>(&field(store.metadata,"clock_sync_points").data);points&&!points->empty()){
        I lower=(std::numeric_limits<I>::min)(),upper=(std::numeric_limits<I>::max)();
        for(const auto& point:*points){
            const auto* unix_ns=std::get_if<I>(&field(point,"unix_ns").data);
            const auto* trace_ns=std::get_if<I>(&field(point,"trace_ns").data);
            const auto& u=field(point,"uncertainty_ns");const auto* uncertainty=std::get_if<I>(&u.data);
            I offset=0,end=0;
            if(!unix_ns||!trace_ns||(!u.null()&&!uncertainty)||(uncertainty&&*uncertainty<0)||
               !subtract(*unix_ns,*trace_ns,offset)||!add(offset,uncertainty?*uncertainty:0,end))return unavailable("invalid_sync_points");
            lower=std::max(lower,offset);upper=std::min(upper,end);
        }
        I uncertainty=0;if(upper<lower||!subtract(upper,lower,uncertainty))return O{{"status","conflicting_sync_points"},{"capture",capture}};
        return O{{"status","aligned"},{"origin","trace_event_clock_sync"},{"offset_ns",lower},{"uncertainty_ns",uncertainty},{"capture",capture}};
    }
    if(!capture.null()){
        const auto micros=field(capture,"capture_start_unix_us").integer();
        if(micros>(std::numeric_limits<I>::max)()/1000||micros<(std::numeric_limits<I>::min)()/1000)
            return unavailable("wall_clock_anchor_out_of_range");
        const auto* start=std::get_if<I>(&field(store.metadata,"capture_start_ns").data);
        const I origin=start&&*start>=0?*start:first;I offset=0;
        if(origin>=0&&subtract(micros*1000,origin,offset)){
            if(start&&*start>=0)return O{{"status","aligned"},{"origin","filename_and_capture_start"},
                {"offset_ns",offset},{"uncertainty_ns",999999999},{"capture_start_ns",*start},{"capture",capture}};
            return O{{"status","aligned"},{"origin","filename_and_first_observed_event"},{"offset_ns",offset},
                {"uncertainty_ns",0},{"contract","filename-first-event/3"},{"capture",capture},{"first_observed_ns",first}};
        }
    }
    return unavailable(capture.null()?"wall_clock_anchor_missing":"capture_start_clock_missing");
}
}
