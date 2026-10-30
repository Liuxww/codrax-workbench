#include "unit_fragments.h"
#include "unit_operations.h"
#include "unit_json.h"
#include <atomic>
#include <charconv>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <list>
#include <queue>
#include <type_traits>

namespace perfsage::unit {
namespace {
using namespace operation_analysis;
namespace fs=std::filesystem;
constexpr std::size_t kSortRecords=65536,kMergeFiles=32;
struct Record {I source=0,tid=0,row=0,duration=0;double pressure=0;};
static_assert(std::is_trivially_copyable<Record>::value,"temporary records must be compact values");
bool read_record(std::istream& stream,Record& record) {
    stream.read(reinterpret_cast<char*>(&record),sizeof record);
    if(stream.gcount()==0&&stream.eof())return false;
    if(stream.gcount()!=std::streamsize(sizeof record))throw std::runtime_error("fragment sort input is truncated");
    return true;
}
void write_record(std::ostream& stream,const Record& record) {
    stream.write(reinterpret_cast<const char*>(&record),sizeof record);
    if(!stream)throw std::runtime_error("fragment sort write failed");
}
std::string key(const Record& record) {return std::to_string(record.tid)+":"+std::to_string(record.row);}
int key_compare(const Record& a,const Record& b) {
    std::array<char,64> x{},y{};
    const auto make=[](const Record& record,auto& buffer) {
        auto* p=std::to_chars(buffer.data(),buffer.data()+buffer.size(),record.tid).ptr;*p++=':';
        return std::to_chars(p,buffer.data()+buffer.size(),record.row).ptr;
    };
    const auto xe=make(a,x),ye=make(b,y);
    if(std::lexicographical_compare(x.data(),xe,y.data(),ye))return -1;
    if(std::lexicographical_compare(y.data(),ye,x.data(),xe))return 1;
    return 0;
}
V numeric(double n) {return std::trunc(n)==n&&n<double((std::numeric_limits<I>::max)())&&n>=double((std::numeric_limits<I>::min)())?V(I(n)):V(n);}
const V& field(const V& value,const char* name) {static const V missing;const auto* p=get(value,name);return p?*p:missing;}
const A& rows(const V& value) {static const A empty;const auto* p=array(&value);return p?*p:empty;}
struct Work {
    fs::path path;
    explicit Work(const V& request) {
        const auto configured=str(request,"work_directory");if(configured.empty())throw std::invalid_argument("fragment plan requires a work_directory");
        const auto root=fs::absolute(fs::u8path(configured)).lexically_normal();fs::create_directories(root);
        static std::atomic<std::uint64_t> serial{0};
        const auto stamp=std::chrono::steady_clock::now().time_since_epoch().count();
        path=root/fs::u8path("fragment-sort-"+std::to_string(stamp)+"-"+std::to_string(serial.fetch_add(1)));
        if(!fs::create_directory(path))throw std::runtime_error("fragment planner work directory already exists");
    }
    ~Work() {std::error_code ignored;fs::remove_all(path,ignored);}
};
struct WriterPool {
    struct Writer {
        std::unique_ptr<std::ofstream> stream;
        std::list<fs::path>::iterator recent;
    };
    std::map<fs::path,Writer> streams;
    std::list<fs::path> recent;
    void append(const fs::path& path,const Record& record) {
        auto found=streams.find(path);
        if(found==streams.end()) {
            if(streams.size()>=kMergeFiles) {
                // Reuse hot cohort handles within the SAME 32-file budget.
                // Lexical eviction repeatedly closed active small-name files.
                const auto victim=streams.find(recent.back());
                victim->second.stream->flush();
                if(!*victim->second.stream)throw std::runtime_error("fragment spool flush failed");
                streams.erase(victim);recent.pop_back();
            }
            auto stream=std::make_unique<std::ofstream>(path,std::ios::binary|std::ios::app);
            if(!*stream)throw std::runtime_error("cannot create fragment spool");
            recent.push_front(path);
            found=streams.emplace(path,Writer{std::move(stream),recent.begin()}).first;
        } else recent.splice(recent.begin(),recent,found->second.recent);
        write_record(*found->second.stream,record);
    }
    void close() {for(auto& row:streams){row.second.stream->flush();if(!*row.second.stream)throw std::runtime_error("fragment spool flush failed");}streams.clear();recent.clear();}
};
template<class Less>
fs::path external_sort(const fs::path& input,const fs::path& directory,const std::string& prefix,
        Less less,const ControlView& control) {
    std::ifstream stream(input,std::ios::binary);if(!stream)throw std::runtime_error("fragment sort input is missing");
    std::vector<fs::path> runs;std::vector<Record> records;records.reserve(kSortRecords);
    Record record;std::size_t serial=0;
    const auto flush=[&] {
        std::sort(records.begin(),records.end(),less);
        const auto path=directory/fs::u8path(prefix+"-run-"+std::to_string(serial++));
        std::ofstream output(path,std::ios::binary);if(!output)throw std::runtime_error("cannot create fragment sort run");
        for(const auto& item:records)write_record(output,item);
        output.flush();if(!output)throw std::runtime_error("cannot flush fragment sort run");
        runs.push_back(path);records.clear();
    };
    while(read_record(stream,record)) {
        records.push_back(record);if(records.size()==kSortRecords){check_cancelled(control);flush();}
    }
    if(!records.empty())flush();
    if(runs.empty())throw std::runtime_error("fragment cohort has no sorted rows");
    while(runs.size()>1) {
        std::vector<fs::path> merged;
        for(std::size_t first=0;first<runs.size();first+=kMergeFiles) {
            check_cancelled(control);const auto last=std::min(runs.size(),first+kMergeFiles);
            struct Item {Record row;std::size_t stream;};
            const auto greater=[&](const Item& a,const Item& b){return less(b.row,a.row);};
            std::priority_queue<Item,std::vector<Item>,decltype(greater)> heap(greater);
            std::vector<std::ifstream> readers;readers.reserve(last-first);
            for(std::size_t index=first;index<last;++index) {
                readers.emplace_back(runs[index],std::ios::binary);if(!readers.back())throw std::runtime_error("fragment sort run is missing");
                Record item;if(read_record(readers.back(),item))heap.push({item,index-first});
            }
            const auto path=directory/fs::u8path(prefix+"-merge-"+std::to_string(serial++));
            std::ofstream output(path,std::ios::binary);if(!output)throw std::runtime_error("cannot create merged fragment run");
            std::size_t count=0;
            while(!heap.empty()) {
                if((count++&4095u)==0)check_cancelled(control);
                const auto item=heap.top();heap.pop();write_record(output,item.row);
                Record next;if(read_record(readers[item.stream],next))heap.push({next,item.stream});
            }
            output.flush();if(!output)throw std::runtime_error("cannot flush merged fragment run");
            readers.clear();for(std::size_t index=first;index<last;++index)fs::remove(runs[index]);
            merged.push_back(path);
        }
        runs=std::move(merged);
    }
    return runs.front();
}
struct Source {V identity;std::string id,side;bool candidates=false,wanted=false;Record fallback;std::string fallback_cohort;};
struct Cohort {std::string name;fs::path path;I target=0,baseline=0;double target_median=0,baseline_median=0,threshold=0;
    I anomalies=0;bool sufficient=false;std::string mode;};
struct Chosen {Record row;int priority=0,reason=0;const Cohort* cohort=nullptr;};
struct Planner {
    const ControlView& control;
    Work work;
    std::vector<Source> sources;std::map<std::string,I> source_index;
    std::map<std::pair<I,I>,V> signals;
    std::map<std::string,Cohort> cohorts;
    I candidates=0,planned=0,anomalies=0;
    explicit Planner(const V& request,const ControlView& view):control(view),work(request){}
    bool identity_less(const Record& a,const Record& b) const {
        if(sources[std::size_t(a.source)].id!=sources[std::size_t(b.source)].id)return sources[std::size_t(a.source)].id<sources[std::size_t(b.source)].id;
        return key_compare(a,b)<0;
    }
    bool better(const Chosen& a,const Chosen& b) const {
        if(a.priority!=b.priority)return a.priority<b.priority;
        if(a.row.duration!=b.row.duration)return a.row.duration>b.row.duration;
        if(a.row.pressure!=b.row.pressure)return a.row.pressure>b.row.pressure;
        return identity_less(a.row,b.row);
    }
    void load(const V& request) {
        WriterPool writers;
        const auto* refs=array(get(request,"catalog_refs"));if(!refs)throw std::invalid_argument("fragment catalog_refs must be an array");
        for(const auto& ref:*refs) {
            check_cancelled(control);
            // Hash and parse the very same immutable bytes; never reopen a
            // checked path, and never pass Trace event sets across this API.
            const auto document=read_verified_receipt(ref);
            const auto& catalog=field(field(document,"analysis"),"fragment_candidates");
            if(str(catalog,"schema")!="native-fragment-candidates/1")throw std::invalid_argument("unsupported fragment candidate catalogue");
            std::set<std::string> local_sources;
            for(const auto& identity:rows(field(catalog,"source_identities"))) {
                const auto id=str(identity,"source_id"),side=str(identity,"side");
                if(id.empty()||(side!="target"&&side!="baseline")||source_index.count(id))throw std::invalid_argument("invalid or duplicate fragment source identity");
                source_index.emplace(id,I(sources.size()));sources.push_back({identity,id,side,false,false,{},std::string()});
                local_sources.insert(id);
            }
            for(const auto& signal:rows(field(catalog,"thread_signals"))) {
                const auto found=source_index.find(str(signal,"source_id"));const auto tid=int_at(signal,"thread_id");
                if(found==source_index.end()||!local_sources.count(str(signal,"source_id"))||!tid||!object(get(signal,"signal")))throw std::invalid_argument("fragment thread signal has no source identity");
                const auto [entry,inserted]=signals.emplace(std::make_pair(found->second,*tid),field(signal,"signal"));
                if(!inserted&&entry->second.json()!=field(signal,"signal").json())throw std::invalid_argument("conflicting fragment thread signal");
            }
            std::set<std::pair<I,std::string>> seen;
            for(const auto& row:rows(field(catalog,"rows"))) {
                const auto source=source_index.find(str(row,"source_id"));const auto tid=int_at(row,"thread_id"),id=int_at(row,"row_id"),duration=int_at(row,"duration_ns");
                if(source==source_index.end()||!local_sources.count(str(row,"source_id"))||!tid||!id||!duration||*duration<0)throw std::invalid_argument("fragment candidate identity or duration is missing");
                Record record;record.source=source->second;record.tid=*tid;record.row=*id;record.duration=*duration;
                auto& owner=sources[std::size_t(record.source)];
                if(str(row,"side")!=owner.side||str(row,"key")!=key(record)||!seen.emplace(record.source,key(record)).second)
                    throw std::invalid_argument("fragment candidate source/key is inconsistent or duplicated");
                const auto signal=signals.find({record.source,record.tid});
                if(signal!=signals.end())record.pressure=num_at(signal->second,"pressure_time_ms").value_or(0);
                const auto name=normalize_anomaly_name(str(row,"name"));auto& cohort=cohorts[name];
                if(cohort.path.empty()){cohort.name=name;cohort.path=work.path/fs::u8path(stable_identity("cohort",V(name))+".rows");}
                if(owner.side=="target")++cohort.target;else ++cohort.baseline;
                writers.append(cohort.path,record);
                if(!owner.candidates||record.duration>owner.fallback.duration||
                    (record.duration==owner.fallback.duration&&key_compare(record,owner.fallback)>0)) {
                    owner.fallback=record;owner.fallback_cohort=name;
                }
                owner.candidates=true;if(candidates==(std::numeric_limits<I>::max)())throw std::overflow_error("fragment population overflow");++candidates;
            }
        }
        writers.close();
    }
    template<class ValueOf>
    double median(const fs::path& path,const std::string& side,I count,ValueOf value) const {
        if(count==0)return 0;
        std::ifstream stream(path,std::ios::binary);if(!stream)throw std::runtime_error("sorted fragment population is missing");
        I index=0;double lower=0,upper=0;Record row;std::size_t scanned=0;
        const auto lo=(count-1)/2,hi=count/2;
        while(read_record(stream,row)) {
            if((scanned++&4095u)==0)check_cancelled(control);
            if(sources[std::size_t(row.source)].side!=side)continue;
            if(index==lo)lower=value(row);if(index==hi){upper=value(row);break;}++index;
        }
        return (lower+upper)/2;
    }
    V run(const V& request) {
        const auto maximum=int_at(field(request,"budgets"),"max_unlabelled_observations");
        if(!maximum||*maximum<1)throw std::invalid_argument("max_unlabelled_observations must be a positive integer");
        load(request);
        const auto compare=[&](const Chosen& a,const Chosen& b){return better(a,b);};
        std::priority_queue<Chosen,std::vector<Chosen>,decltype(compare)> selected(compare);
        const auto remember=[&](const Record& record,int priority,int reason,const Cohort* cohort) {
            ++planned;sources[std::size_t(record.source)].wanted=true;Chosen item{record,priority,reason,cohort};
            if(selected.size()<std::size_t(*maximum))selected.push(item);
            else if(better(item,selected.top())){selected.pop();selected.push(item);}
        };
        A summaries;std::size_t sequence=0;
        for(auto& [name,cohort]:cohorts) {
            check_cancelled(control);const auto prefix=std::to_string(sequence++);
            const auto duration_less=[&](const Record& a,const Record& b){return a.duration==b.duration?identity_less(a,b):a.duration<b.duration;};
            const auto sorted=external_sort(cohort.path,work.path,prefix+"-duration",duration_less,control);
            cohort.target_median=median(sorted,"target",cohort.target,[](const Record& row){return double(row.duration);});
            cohort.baseline_median=median(sorted,"baseline",cohort.baseline,[](const Record& row){return double(row.duration);});
            cohort.sufficient=cohort.baseline>0||cohort.target>=5;
            cohort.mode=cohort.baseline>0?"baseline_robust":cohort.sufficient?"single_side_robust":"insufficient_reference";
            const auto reference_count=cohort.baseline>0?cohort.baseline:cohort.sufficient?cohort.target:0;
            const auto center=cohort.baseline>0?cohort.baseline_median:cohort.target_median;
            if(cohort.sufficient) {
                const auto deviation=[&](const Record& row){return std::abs(double(row.duration)-center);};
                const auto deviation_less=[&](const Record& a,const Record& b){const auto x=deviation(a),y=deviation(b);return x==y?identity_less(a,b):x<y;};
                const auto deviations=external_sort(cohort.path,work.path,prefix+"-mad",deviation_less,control);
                const auto mad=median(deviations,cohort.baseline>0?"baseline":"target",reference_count,deviation);
                cohort.threshold=center+std::max({3*1.4826*mad,std::abs(center)*.10,1000.});fs::remove(deviations);
            }
            std::optional<Record> target_rep,baseline_rep;
            std::ifstream stream(sorted,std::ios::binary);Record row;std::size_t count=0;
            while(read_record(stream,row)) {
                if((count++&4095u)==0)check_cancelled(control);
                const bool target=sources[std::size_t(row.source)].side=="target";
                auto& representative=target?target_rep:baseline_rep;
                const auto own_center=target?cohort.target_median:cohort.baseline_median;
                if(!representative||std::abs(double(row.duration)-own_center)<std::abs(double(representative->duration)-own_center)||
                   (std::abs(double(row.duration)-own_center)==std::abs(double(representative->duration)-own_center)&&identity_less(row,*representative)))representative=row;
                if(target&&cohort.sufficient&&double(row.duration)>cohort.threshold){++cohort.anomalies;++anomalies;remember(row,0,0,&cohort);}
            }
            if(target_rep&&!(cohort.sufficient&&double(target_rep->duration)>cohort.threshold))remember(*target_rep,1,1,&cohort);
            if(baseline_rep)remember(*baseline_rep,1,2,&cohort);
            stream.close();fs::remove(sorted);fs::remove(cohort.path);
            summaries.emplace_back(O{{"normalized_function",name},{"target_count",cohort.target},{"baseline_count",cohort.baseline},
                {"reference_count",reference_count},{"selection_kind",cohort.mode},{"threshold_ns",cohort.sufficient?numeric(cohort.threshold):V()},
                {"target_anomaly_count",cohort.anomalies},{"target_duration_median_ns",cohort.target?numeric(cohort.target_median):V()},
                {"baseline_duration_median_ns",cohort.baseline?numeric(cohort.baseline_median):V()}});
        }
        I candidate_sources=0;
        for(auto& source:sources)if(source.candidates) {++candidate_sources;if(!source.wanted)remember(source.fallback,2,3,&cohorts.at(source.fallback_cohort));}
        std::vector<Chosen> chosen;while(!selected.empty()){chosen.push_back(selected.top());selected.pop();}
        std::sort(chosen.begin(),chosen.end(),compare);
        O by_source;std::set<I> selected_sources;I selected_anomalies=0;
        static const std::array<const char*,4> reasons{{"robust_anomaly","normal_target_representative","baseline_representative","source_representative"}};
        for(const auto& item:chosen) {
            const auto& cohort=*item.cohort;const auto& source=sources[std::size_t(item.row.source)];
            const bool sufficient=item.reason!=3&&cohort.sufficient;const auto reference_count=item.reason==3?0:cohort.baseline>0?cohort.baseline:cohort.sufficient?cohort.target:0;
            V selection=O{{"selected",item.reason==0},{"kind",item.reason==3?"insufficient_reference":cohort.mode},
                {"threshold_ns",sufficient?numeric(cohort.threshold):V()},
                {"delta_over_threshold_ns",sufficient?numeric(double(item.row.duration)-cohort.threshold):V()},
                {"reference_count",reference_count},{"normalized_function",cohort.name},
                {"reason",item.reason==0?"duration_above_robust_threshold":reasons[std::size_t(item.reason)]},
                {"materialization_reason",reasons[std::size_t(item.reason)]},{"population_duration_ns",item.row.duration}};
            const auto signal=signals.find({item.row.source,item.row.tid});if(signal!=signals.end())selection["aggregate_signal"]=signal->second;
            auto found=by_source.find(source.id);if(found==by_source.end())found=by_source.emplace(source.id,V::object()).first;
            found->second[key(item.row)]=std::move(selection);selected_sources.insert(item.row.source);selected_anomalies+=item.reason==0?1:0;
        }
        const I count=I(chosen.size());
        V inventory=O{{"status",candidates==0?"not_applicable":planned>count?"budget_exhausted":"complete"},
            {"candidate_fragments",candidates},{"candidate_sources",candidate_sources},{"cohorts",V(std::move(summaries))},
            {"planned_fragments",planned},{"materialized_fragments",count},{"summarized_only_fragments",candidates-count},
            {"normal_fragments_not_planned",std::max<I>(0,candidates-planned)},{"omitted_planned_fragments",planned-count},
            {"selected_anomaly_fragments",anomalies},{"materialized_anomaly_fragments",selected_anomalies},
            {"omitted_anomaly_fragments",anomalies-selected_anomalies},{"materialized_sources",I(selected_sources.size())},
            {"omitted_sources",candidate_sources-I(selected_sources.size())},{"budget",*maximum}};
        A identities;for(const auto& source:sources)identities.push_back(source.identity);
        const auto identity=stable_integer_identity("fragment-plan",A{V("robust-anomaly/3"),V(identities),V(*maximum),field(request,"catalog_refs")});
        return O{{"schema","native-fragment-plan/1"},{"plan_identity",identity},{"source_identities",V(std::move(identities))},
            {"by_source",V(std::move(by_source))},{"inventory",std::move(inventory)},
            {"planning_resources",O{{"sort_buffer_records",I(kSortRecords)},{"merge_fan_in",I(kMergeFiles)},
                {"retained_selections",count},{"trace_facts_retained",0}}}};
    }
};
} // namespace
Value plan_fragment_catalogues(const Value& request,const ControlView& control) {
    Planner planner(request,control);return planner.run(request);
}
} // namespace perfsage::unit
