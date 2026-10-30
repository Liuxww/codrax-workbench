#include "unit_comparison_frame_work.h"
#include <algorithm>
#include <functional>
#include <limits>
#include <stdexcept>
#include <tuple>
namespace perfsage::unit {
namespace {
void poll(const ControlView& c) {if(c.cancelled&&*c.cancelled)throw std::runtime_error("native analysis cancelled");}
struct Lease {
    ComparisonFrameWorkIndexBudget* budget=nullptr;std::size_t bytes=0;
    Lease(ComparisonFrameWorkIndexBudget& b,std::size_t n):budget(&b),bytes(n) {
        if(b.live_bytes>b.limit_bytes||n>b.limit_bytes-b.live_bytes)throw ComparisonIndexCapacityExceeded();
        b.live_bytes+=n;b.peak_bytes=std::max(b.peak_bytes,b.live_bytes);
    }
    ~Lease(){if(budget)budget->live_bytes-=bytes;}
    Lease(const Lease&)=delete;Lease& operator=(const Lease&)=delete;
};
using Ref=perfsage::analysis::FrameFunctionRef;
}
class ComparisonFrameWorkIndex {
public:
    struct Entry {I pid,identity,tid,source_call,start,end;};
    const facts::Store* store=nullptr;
    std::shared_ptr<void> lifetime;
    ComparisonFrameWorkIndexBudget* budget=nullptr;
    std::unique_ptr<Lease> permanent;
    std::vector<Entry> rows;std::vector<I> maxima;std::size_t tree_size=1;
    std::size_t source_rows_scanned=0,marker_rows=0;
    mutable std::size_t tree_nodes_visited=0,selected_rows=0,main_rows_borrowed=0;
    bool available=false;
    std::string status="source_facts_unavailable";
    ComparisonFrameWorkIndex(const SourceEntry& source,ComparisonFrameWorkIndexBudget& b,const ControlView& c)
        :store(source.store),lifetime(source.owner),budget(&b) {
        if(!store)return;
        std::size_t count=0;
        // One source index construction uses two streaming passes over immutable
        // Function rows: size/prepay first, then fill. No Trace or names copy.
        for(const auto& [tid,functions]:store->function_threads()) {
            (void)tid;
            for(const auto& row:functions) {
                if((source_rows_scanned++&4095u)==0u)poll(c);
                if(row.start==row.end)++count;
                if(row.closed&&perfsage::analysis::render_frame_identity(row.name)>=0)++count;
            }
        }
        marker_rows=count;
        while(tree_size<count) {
            if(tree_size>ComparisonFrameWorkIndexBudget::limit_bytes/2){status="index_capacity_unavailable";return;}
            tree_size*=2;
        }
        const auto fixed=sizeof(ComparisonFrameWorkIndex)+sizeof(Lease)+4096u;
        if(count>(ComparisonFrameWorkIndexBudget::limit_bytes-fixed)/sizeof(Entry)||
                tree_size>(ComparisonFrameWorkIndexBudget::limit_bytes-fixed-count*sizeof(Entry))/(2*sizeof(I))) {
            status="index_capacity_unavailable";return;
        }
        const auto bytes=fixed+count*sizeof(Entry)+2*tree_size*sizeof(I);
        try {permanent=std::make_unique<Lease>(b,bytes);}catch(const ComparisonIndexCapacityExceeded&){status="index_capacity_unavailable";return;}
        rows.reserve(count);maxima.assign(2*tree_size,-1);
        for(const auto& [tid,functions]:store->function_threads())for(std::size_t n=0;n<functions.size();++n) {
            if((source_rows_scanned++&4095u)==0u)poll(c);
            const auto& row=functions[n];
            // The ordinary source query omits zero-duration rows, whereas the
            // legacy overlap candidate grammar retains interior point rows.
            if(row.start==row.end)rows.push_back({tid,I(-2),tid,I(n),row.start,row.end});
            if(!row.closed)continue;
            const I identity=perfsage::analysis::render_frame_identity(row.name);if(identity<0)continue;
            const auto* pid=store->process_id(tid);
            rows.push_back({pid?*pid:I(-1),identity,tid,I(n),row.start,row.end});
        }
        if(rows.size()!=count||rows.capacity()!=count||maxima.capacity()!=2*tree_size)
            throw std::runtime_error("comparison marker index allocation/content mismatch");
        poll(c);
        std::sort(rows.begin(),rows.end(),[](const auto& a,const auto& z){return
            std::tie(a.pid,a.identity,a.start,a.tid,a.source_call)<std::tie(z.pid,z.identity,z.start,z.tid,z.source_call);});
        for(std::size_t n=0;n<rows.size();++n){if((n&4095u)==0u)poll(c);maxima[tree_size+n]=rows[n].end;}
        for(std::size_t n=tree_size;n-->1;)maxima[n]=std::max(maxima[n*2],maxima[n*2+1]);
        available=true;status="available";
    }
    void select(std::size_t node,std::size_t left,std::size_t right,std::size_t lo,std::size_t hi,I start,
            const std::function<void(std::size_t)>& add,const ControlView& c)const {
        if((tree_nodes_visited++&4095u)==0u)poll(c);
        if(right<=lo||left>=hi||maxima[node]<=start)return;
        if(right-left==1){if(left<rows.size())add(left);return;}
        const auto mid=left+(right-left)/2;
        select(node*2,left,mid,lo,hi,start,add,c);select(node*2+1,mid,right,lo,hi,start,add,c);
    }
    template<class Consumer> auto with_key_rows(I process,I identity,I start,I end,
            const ControlView& c,Consumer consume)const {
        if(!available)throw ComparisonIndexCapacityExceeded();
        auto lower=std::lower_bound(rows.begin(),rows.end(),std::make_pair(process,identity),
            [](const Entry& r,const auto& k){return std::tie(r.pid,r.identity)<std::tie(k.first,k.second);});
        auto upper=std::upper_bound(lower,rows.end(),std::make_pair(process,identity),
            [](const auto& k,const Entry& r){return std::tie(k.first,k.second)<std::tie(r.pid,r.identity);});
        auto stop=std::lower_bound(lower,upper,end,[](const Entry& r,I stamp){return r.start<stamp;});
        const auto lo=std::size_t(lower-rows.begin()),hi=std::size_t(stop-rows.begin());std::size_t count=0;
        select(1,0,tree_size,lo,hi,start,[&](std::size_t){++count;},c);
        if(count>ComparisonFrameWorkIndexBudget::limit_bytes/sizeof(Ref))throw ComparisonIndexCapacityExceeded();
        Lease temporary(*budget,count*sizeof(Ref));std::vector<Ref> candidates;candidates.reserve(count);
        select(1,0,tree_size,lo,hi,start,[&](std::size_t n){const auto& row=rows[n];
            candidates.push_back({row.tid,&store->function_rows(row.tid)[std::size_t(row.source_call)]});},c);
        std::sort(candidates.begin(),candidates.end(),[](const Ref& a,const Ref& z){return
            a.thread_id!=z.thread_id?a.thread_id<z.thread_id:std::less<const facts::Function*>{}(a.function,z.function);});
        selected_rows+=candidates.size();return consume(candidates);
    }
    template<class Consumer> auto with_render_rows(I main_tid,I identity,I start,I end,
            const ControlView& c,Consumer consume)const {
        const auto* pid=store->process_id(main_tid);
        return with_key_rows(pid?*pid:I(-1),identity,start,end,c,consume);
    }
    template<class Consumer> auto with_main_rows(const ScopeEvidence& evidence,I tid,
            const ControlView& c,Consumer consume)const {
        if(!available)throw ComparisonIndexCapacityExceeded();
        if((evidence.source_calls.size&&!evidence.source_calls.data)||(evidence.calls.size&&!evidence.calls.data)||
                evidence.source_calls.size%2||evidence.calls.size%9||
                evidence.source_calls.size/2!=evidence.calls.size/9||
                evidence.metadata.at("fact_family_status").at("function_calls").text()!="queried")
            throw std::invalid_argument("comparison source-call identity coverage unavailable");
        return with_key_rows(tid,I(-2),evidence.scope.start_ns,evidence.scope.end_ns,c,[&](const auto& zeros){
            const auto count=evidence.source_calls.size/2;
            if(count>ComparisonFrameWorkIndexBudget::limit_bytes/sizeof(const facts::Function*)||
                    zeros.size()>ComparisonFrameWorkIndexBudget::limit_bytes/sizeof(const facts::Function*)-count)
                throw ComparisonIndexCapacityExceeded();
            Lease temporary(*budget,(count+zeros.size())*sizeof(const facts::Function*));
            std::vector<const facts::Function*> candidates;candidates.reserve(count+zeros.size());I previous=-1;
            const auto& functions=store->function_rows(tid);
            for(std::size_t n=0;n<count;++n) {
                if((n&4095u)==0u)poll(c);
                const I q=evidence.source_calls.data[n*2],identity=evidence.source_calls.data[n*2+1];
                if(q!=0||identity<=previous||identity<0||std::size_t(identity)>=functions.size()||
                        functions[std::size_t(identity)].end<=functions[std::size_t(identity)].start)
                    throw std::invalid_argument("comparison source-call identity is not an exact ordered request");
                previous=identity;candidates.push_back(&functions[std::size_t(identity)]);
            }
            for(const auto& row:zeros)candidates.push_back(row.function);
            std::sort(candidates.begin(),candidates.end(),std::less<const facts::Function*>{});
            main_rows_borrowed+=candidates.size();return consume(candidates);
        });
    }
};
std::shared_ptr<const ComparisonFrameWorkIndex> make_comparison_frame_work_index(
        const SourceEntry& source,ComparisonFrameWorkIndexBudget& budget,const ControlView& control) {
    poll(control);return std::make_shared<ComparisonFrameWorkIndex>(source,budget,control);
}
bool comparison_frame_work_index_bound(const ComparisonFrameWorkIndex& i,const facts::Store* store){return i.store==store;}
bool comparison_frame_work_index_available(const ComparisonFrameWorkIndex& i){return i.available;}
Value comparison_frame_work_index_diagnostics(const ComparisonFrameWorkIndex& i) {
    return facts::Object{{"schema","comparison-frame-index/1"},{"status",i.status},
        {"source_rows_scanned",I(i.source_rows_scanned)},{"marker_rows",I(i.marker_rows)},
        {"resident_bytes",I(i.permanent?i.permanent->bytes:0)},{"shared_live_bytes",I(i.budget->live_bytes)},
        {"shared_peak_bytes",I(i.budget->peak_bytes)},{"aggregate_limit_bytes",I(i.budget->limit_bytes)},
        {"tree_nodes_visited",I(i.tree_nodes_visited)},{"selected_rows",I(i.selected_rows)},
        {"main_rows_borrowed",I(i.main_rows_borrowed)},{"scope","source_index_not_optional_summary"}};
}
perfsage::analysis::RenderThreadAssociation indexed_comparison_render_frame(
        const ComparisonFrameWorkIndex& i,I main_tid,I identity,I start,I end,const ControlView& c) {
    return i.with_render_rows(main_tid,identity,start,end,c,[&](const auto& rows){
        return perfsage::analysis::find_render_thread(*i.store,main_tid,identity,start,end,rows);});
}
void visit_comparison_frame_main_functions(const ComparisonFrameWorkIndex& i,const ScopeEvidence& original,
        I tid,const ControlView& c,const std::function<void(const std::vector<const facts::Function*>&)>& visit) {
    i.with_main_rows(original,tid,c,[&](const auto& rows){visit(rows);return 0;});
}
perfsage::analysis::FrameResponsibilityPlan indexed_comparison_post_and_wait(
        const ComparisonFrameWorkIndex& i,const ScopeEvidence& original,I main_tid,I render_tid,
        I start,I end,I identity,const ControlView& c) {
    perfsage::analysis::FrameResponsibilityPlan result;
    visit_comparison_frame_main_functions(i,original,main_tid,c,[&](const auto& main){
        result=i.with_render_rows(main_tid,identity,start,end,c,[&](const auto& render){
            Lease render_projection(*i.budget,render.size()*sizeof(const facts::Function*));
            std::vector<const facts::Function*> selected;selected.reserve(render.size());
            for(const auto& candidate:render)if(candidate.thread_id==render_tid)selected.push_back(candidate.function);
            // The shared planner owns ambiguity and missing-row status.
            return perfsage::analysis::plan_post_and_wait(*i.store,main_tid,render_tid,start,end,identity,
                perfsage::analysis::FramePlatform::android,main,selected);
        });
    });
    return result;
}
bool indexed_comparison_post_wait_seen(const ComparisonFrameWorkIndex& i,const ScopeEvidence& original,
        I main_tid,I start,I end,const ControlView& c) {
    bool seen=false;
    visit_comparison_frame_main_functions(i,original,main_tid,c,[&](const auto& rows){
        for(const auto* row:rows)if(row->closed&&row->start<end&&row->end>start&&
            row->name.find("postAndWait")!=std::string::npos){seen=true;break;}
    });
    return seen;
}
}
