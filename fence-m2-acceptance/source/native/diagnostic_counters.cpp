#include "kernel_api.h"
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <locale>
#include <sstream>
#include <string>
#include <string_view>
#include <vector>

namespace {
std::string magnitude(const std::string& a,const std::string& b,bool subtract) {
    std::string out;int carry=0;
    size_t i=a.size(),j=b.size();
    while(i||j) {
        const int x=i?a[--i]-'0':0,y=j?b[--j]-'0':0;
        int value=subtract?x-y-carry:x+y+carry;
        if(subtract){carry=value<0; if(carry)value+=10;}else{carry=value/10;value%=10;}
        out.push_back(static_cast<char>('0'+value));
    }
    if(!subtract&&carry)out.push_back('1');
    while(out.size()>1&&out.back()=='0')out.pop_back();
    std::reverse(out.begin(),out.end());return out;
}
std::string add(const std::string& left,const std::string& right) {
    const bool a=left[0]=='-',b=right[0]=='-';
    const auto x=left.substr(a?1:0),y=right.substr(b?1:0);
    if(a==b){auto value=magnitude(x,y,false);return a&&value!="0"?"-"+value:value;}
    const bool first=x.size()!=y.size()?x.size()>y.size():x>=y;
    auto value=first?magnitude(x,y,true):magnitude(y,x,true);
    return value!="0"&&(first?a:b)?"-"+value:value;
}
bool integer(const std::string& value) {
    const size_t start=!value.empty()&&value[0]=='-'?1:0;
    if(start==value.size())return false;
    for(size_t i=start;i<value.size();++i)if(value[i]<'0'||value[i]>'9')return false;
    return value.size()-start==1||value[start]!='0';
}
bool real(const std::string& value,double& out) {
    std::istringstream stream(value);stream.imbue(std::locale::classic());stream>>out;
    return stream&&!stream.rdbuf()->in_avail()&&std::isfinite(out);
}
struct Counter {std::string number="0";double value=0;bool floating=false;};
struct Duration {std::string whole="0";double fraction=0;bool infinite=false;};
int compare(const Duration& a,const Duration& b) {
    if(a.infinite!=b.infinite)return a.infinite?1:-1;
    if(a.whole.size()!=b.whole.size())return a.whole.size()>b.whole.size()?1:-1;
    if(a.whole!=b.whole)return a.whole>b.whole?1:-1;
    if(a.fraction!=b.fraction)return a.fraction>b.fraction?1:-1;
    return 0;
}
}

PERFSAGE_KERNEL int perfsage_diagnostic_counters_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_delegation_budget_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_delegation_order_abi(){return 1;}
PERFSAGE_KERNEL int perfsage_delegation_order_i64(const double* counts,const int64_t* starts,const int64_t* ends,
        const char* text,size_t bytes,const size_t* offsets,const size_t* sizes,size_t n,int64_t* output) try {
    if(n&&(!counts||!starts||!ends||!text||!offsets||!sizes||!output))return 2;
    std::vector<uint64_t> spans(n);std::vector<std::string_view> names(n);std::vector<size_t> order(n);
    for(size_t i=0;i<n;++i) {
        if(std::isnan(counts[i])||offsets[i]>bytes||sizes[i]>bytes-offsets[i])return 2;
        spans[i]=ends[i]>starts[i]?static_cast<uint64_t>(ends[i])-static_cast<uint64_t>(starts[i]):0;
        names[i]=std::string_view(text+offsets[i],sizes[i]);order[i]=i;
    }
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b) {
        if(counts[a]!=counts[b])return counts[a]>counts[b];
        if(spans[a]!=spans[b])return spans[a]>spans[b];
        return names[a]<names[b];
    });
    for(size_t i=0;i<n;++i)output[i]=static_cast<int64_t>(order[i]);return 0;
}catch(...){return 4;}
PERFSAGE_KERNEL int perfsage_delegation_order(const double* counts,const int64_t* floating,
        const char* const* starts,const size_t* start_sizes,const char* const* ends,const size_t* end_sizes,
        const char* const* ids,const size_t* id_sizes,size_t n,int64_t* output) try {
    if(n&&(!counts||!floating||!starts||!start_sizes||!ends||!end_sizes||!ids||!id_sizes||!output))return 2;
    std::vector<Duration> durations(n);std::vector<std::string> names(n);std::vector<size_t> order(n);
    for(size_t i=0;i<n;++i) {
        if(std::isnan(counts[i])||!starts[i]||!ends[i]||!ids[i])return 2;
        const std::string a(starts[i],start_sizes[i]),b(ends[i],end_sizes[i]);auto& duration=durations[i];
        if(floating[i]) {
            double left=0,right=0;
            if(!real(a,left)||!real(b,right))return 6;
            const double span=std::max(0.0,right-left);duration.infinite=std::isinf(span);
            if(!duration.infinite) {
                const double whole=std::floor(span);duration.fraction=span-whole;
                std::ostringstream stream;stream.imbue(std::locale::classic());stream<<std::fixed<<std::setprecision(0)<<whole;
                duration.whole=stream.str();
            }
        } else {
            if(!integer(a)||!integer(b))return 2;
            duration.whole=add(b,a[0]=='-'?a.substr(1):"-"+a);
            if(duration.whole[0]=='-')duration.whole="0";
        }
        names[i]=std::string(ids[i],id_sizes[i]);order[i]=i;
    }
    std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b) {
        if(counts[a]!=counts[b])return counts[a]>counts[b];
        const int span=compare(durations[a],durations[b]);
        if(span)return span>0;
        return names[a]<names[b];
    });
    for(size_t i=0;i<n;++i)output[i]=static_cast<int64_t>(order[i]);
    return 0;
}catch(...){return 4;}
PERFSAGE_KERNEL int perfsage_delegation_ceiling(double population,double ratio,
        char* output,size_t capacity,size_t* length) try {
    if(!output||!length)return 2;
    const double product=population*ratio;
    if(std::isnan(product))return 5;
    if(!std::isfinite(product))return 6;
    const double ceiling=std::ceil(product);
    std::ostringstream stream;stream.imbue(std::locale::classic());
    stream<<std::fixed<<std::setprecision(0)<<(ceiling==0?0:ceiling);
    const auto text=stream.str();
    if(text.size()>capacity)return 3;
    std::copy(text.begin(),text.end(),output);*length=text.size();return 0;
}catch(...){return 4;}
PERFSAGE_KERNEL int perfsage_counter_positive_difference(const char* a,size_t an,
        const char* b,size_t bn,char* out,size_t capacity,size_t* length) try {
    if(!a||!b||!out||!length)return 2;
    const std::string left(a,an),right(b,bn);
    if(!integer(left)||!integer(right))return 2;
    auto value=add(left,right[0]=='-'?right.substr(1):"-"+right);
    if(value[0]=='-')value="0";
    if(value.size()>capacity)return 3;
    std::copy(value.begin(),value.end(),out);*length=value.size();return 0;
}catch(...){return 4;}
// Metadata only. Arbitrary-size decimal integers preserve Python counter
// semantics; mixed float operations retain the original ordered additions.
PERFSAGE_KERNEL int perfsage_diagnostic_counters(const int64_t* groups,
    const int64_t* kinds,const char* const* values,const size_t* sizes,size_t n,size_t count,
    char* text,size_t capacity,size_t* offsets,size_t* lengths,double* doubles,int64_t* output_kinds) try {
    if((n&&(!groups||!kinds||!values||!sizes))||(count&&(!text||!offsets||!lengths||!doubles||!output_kinds)))return 2;
    std::vector<Counter> counters(count);
    for(size_t i=0;i<n;++i) {
        if(groups[i]<0||static_cast<size_t>(groups[i])>=count||!values[i]||kinds[i]<0||kinds[i]>1)return 2;
        const std::string value(values[i],sizes[i]);auto& counter=counters[groups[i]];
        if(kinds[i]==0&&!integer(value))return 2;
        if(!counter.floating&&kinds[i]==0){counter.number=add(counter.number,value);continue;}
        double next=0;if(!real(value,next))return 2;
        if(!counter.floating){if(!real(counter.number,counter.value))return 2;counter.floating=true;}
        counter.value+=next;if(!std::isfinite(counter.value))return 2;
    }
    size_t used=0;
    for(size_t i=0;i<count;++i) {
        auto& counter=counters[i];offsets[i]=used;lengths[i]=0;
        output_kinds[i]=counter.floating?1:0;doubles[i]=counter.value;
        if(!counter.floating){if(counter.number.size()>capacity-used)return 3;
            lengths[i]=counter.number.size();std::copy(counter.number.begin(),counter.number.end(),text+used);used+=lengths[i];}
    }
    return 0;
}catch(...){return 4;}
