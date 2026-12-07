#pragma once

// Calling-thread stderr telemetry only: no monitor thread, locks, callbacks,
// facts or persisted result fields. Counted loops emit only real advancement.
#include <chrono>
#include <cstdio>
#include <exception>
#include <string>
#include <cstring>
#include <cstdint>
#include <utility>
#include <array>
#include "unit_memory_observation.h"

namespace perfsage::unit {
class ExecutionProgress {
    using Clock=std::chrono::steady_clock;
public:
    struct Items {
        const char* step="unknown";
        const char* kind="unknown";
        std::uint64_t finished=0,total=0;
        bool known=false;
        Clock::time_point started{},last_emit{};
    };
private:
    std::string unit_="null";
    const char* phase_="request_validation";
    Clock::time_point started_=Clock::now(),last_advance_=started_;
    const bool diagnostics_=performance_diagnostics_enabled();
    ThreadWorkSnapshot work_started_=diagnostics_?thread_work_snapshot():ThreadWorkSnapshot{};
    std::chrono::milliseconds interval_;
    bool planning_=false;
    Items items_;
    int exceptions_=std::uncaught_exceptions();
    unsigned index() const noexcept {
        const auto is=[this](const char* name){return std::strcmp(phase_,name)==0;};
        if(is("request_validation"))return 1;
        if(is("configuration"))return 2;
        if(is("load_sources"))return 3;
        if(is("plan_scopes")||is("bind_observation_identities")||is("source_probe")||is("fragment_catalogue"))return 4;
        if(is("frame_detail_demand"))return 5;
        if(is("make_scope_queries"))return 6;
        if(is("measure_scopes"))return 7;
        if(is("plan_comparisons")||is("comparison_contract")||is("comparison_evidence")||is("comparison_measurements"))return 8;
        if(is("investigation_policy")||is("investigate_scopes")||is("window_pre_frame_analysis")||is("window_raw_preview")||is("finding_projection"))return 9;
        if(is("investigate_requested_scopes")||is("frame_difference_investigation")||is("validate_population")||is("additional_evidence")||is("finalize_population"))return 10;
        if(is("result_projection"))return 11;
        return 12;
    }
    void emit(const char* status) const noexcept {
        const auto now=Clock::now();
        const auto ms=std::chrono::duration<double,std::milli>(now-started_).count();
        const auto stalled=std::chrono::duration<double>(now-last_advance_).count();
        if(items_.known)
            std::fprintf(stderr,"[native_phase] unit=%s phase=%s status=%s elapsed_ms=%.3f phase_scope=unit phase_index=%u phase_total=%u step=%s finished=%llu total=%llu count_unit=%s progress_known=true last_advance_s=%.3f\n",
                unit_.c_str(),phase_,status,ms,index(),planning_?4u:12u,items_.step,
                static_cast<unsigned long long>(items_.finished),static_cast<unsigned long long>(items_.total),items_.kind,stalled);
        else
            std::fprintf(stderr,"[native_phase] unit=%s phase=%s status=%s elapsed_ms=%.3f phase_scope=unit phase_index=%u phase_total=%u step=%s finished=unknown total=unknown progress_known=false last_advance_s=%.3f\n",
                unit_.c_str(),phase_,status,ms,index(),planning_?4u:12u,items_.step,stalled);
        if(diagnostics_) {
            const auto work=thread_work_snapshot();
            std::fprintf(stderr,"[native_thread_work] unit=%s phase=%s status=%s wall_ms=%.3f calling_thread_cpu_ms=%.3f major_faults=%lld block_reads=%lld scope=calling_thread\n",
                unit_.c_str(),phase_,status,ms,work.cpu_ms<0||work_started_.cpu_ms<0?-1:work.cpu_ms-work_started_.cpu_ms,
                static_cast<long long>(work.major_faults<0||work_started_.major_faults<0?-1:work.major_faults-work_started_.major_faults),
                static_cast<long long>(work.block_reads<0||work_started_.block_reads<0?-1:work.block_reads-work_started_.block_reads));
        }
        std::fflush(stderr);
    }
public:
    explicit ExecutionProgress(std::chrono::milliseconds interval=std::chrono::seconds(5)):interval_(interval) {}
    const char* unit() const noexcept {return unit_.c_str();}
    ExecutionProgress(const ExecutionProgress&)=delete;
    ExecutionProgress& operator=(const ExecutionProgress&)=delete;
    void context(std::string unit,bool planning=false) {unit_=std::move(unit);planning_=planning;emit("started");}
    void enter(const char* phase) {
        emit("completed");phase_=phase;items_=Items{};
        started_=last_advance_=Clock::now();
        if(diagnostics_)work_started_=thread_work_snapshot();
        emit("started");
    }
    Items items(Items next) {
        const auto previous=items_;
        next.started=next.last_emit=last_advance_=Clock::now();
        items_=next;
        if(diagnostics_)emit("running");
        return previous;
    }
    void advance(std::uint64_t finished) {
        if(finished==items_.finished)return;
        last_advance_=Clock::now();
        items_.finished=finished;
        if(last_advance_-items_.last_emit>=interval_) {
            emit("running");items_.last_emit=last_advance_;
        }
    }
    void restore(Items previous,bool failed) {
        // A counted step is distinct from completion of its containing phase.
        const auto now=Clock::now();
        if(failed||diagnostics_||now-items_.started>=interval_)
            emit(failed?"step_failed":"step_completed");
        items_=previous;last_advance_=now;
    }
    ~ExecutionProgress() {
        emit(std::uncaught_exceptions()>exceptions_?"failed":"completed");
    }
};

// One bounded stderr summary per planning call. No timer callbacks, monitor
// threads, per-function logging, result fields or additional artifact files.
class SubstageTimings {
    using Clock=std::chrono::steady_clock;
    struct Entry {const char* name=nullptr;double ms=0;};
    std::array<Entry,12> entries_{};
    std::size_t size_=0,current_=0;
    Clock::time_point started_=Clock::now();
    const ExecutionProgress* progress_;
    const char* group_;
    int exceptions_=std::uncaught_exceptions();
    void finish() noexcept {
        if(current_<size_)entries_[current_].ms+=std::chrono::duration<double,std::milli>(Clock::now()-started_).count();
    }
public:
    std::uint64_t functions=0,receive_candidates=0,frame_regex_calls=0,marker_checks=0;
    SubstageTimings(const ExecutionProgress* progress,const char* group):progress_(progress),group_(group) {}
    SubstageTimings(const SubstageTimings&)=delete;
    SubstageTimings& operator=(const SubstageTimings&)=delete;
    void next(const char* name) noexcept {
        finish();current_=0;
        while(current_<size_&&std::strcmp(entries_[current_].name,name)!=0)++current_;
        if(current_==size_&&size_<entries_.size())entries_[size_++]={name,0};
        started_=Clock::now();
    }
    ~SubstageTimings() {
        finish();char line[2048];
        auto used=std::snprintf(line,sizeof(line),"[native_subphases] unit=%s group=%s status=%s",
            progress_?progress_->unit():"null",group_,std::uncaught_exceptions()>exceptions_?"failed":"completed");
        if(used<0)return;
        for(std::size_t i=0;i<size_&&std::size_t(used)<sizeof(line);++i) {
            const auto n=std::snprintf(line+used,sizeof(line)-std::size_t(used)," %s_ms=%.3f",entries_[i].name,entries_[i].ms);
            if(n<0)return;used+=n;
        }
        if(std::size_t(used)<sizeof(line))std::snprintf(line+used,sizeof(line)-std::size_t(used),
            " functions=%llu receive_candidates=%llu frame_regex_calls=%llu marker_checks=%llu",
            static_cast<unsigned long long>(functions),static_cast<unsigned long long>(receive_candidates),
            static_cast<unsigned long long>(frame_regex_calls),static_cast<unsigned long long>(marker_checks));
        // Single stdio call keeps summaries from concurrent units intact.
        std::fprintf(stderr,"%s\n",line);std::fflush(stderr);
    }
};

// Nested investigations restore the parent's counters. A failed item never
// advances completion; skipped items count as processed, not successful facts.
class ProgressItems {
    ExecutionProgress* progress_;
    ExecutionProgress::Items previous_;
    int exceptions_=std::uncaught_exceptions();
public:
    ProgressItems(ExecutionProgress* progress,const char* step,const char* kind,std::uint64_t total):progress_(progress) {
        if(progress_)previous_=progress_->items({step,kind,0,total,true});
    }
    ~ProgressItems(){if(progress_)progress_->restore(previous_,std::uncaught_exceptions()>exceptions_);}
    void advance(std::uint64_t finished){if(progress_)progress_->advance(finished);}
    void reset(const char* step,const char* kind,std::uint64_t total) {
        if(progress_) {
            progress_->restore(previous_,false);
            previous_=progress_->items({step,kind,0,total,true});
        }
    }
    class Item {
        ProgressItems& owner_;
        std::uint64_t finished_;
        int exceptions_=std::uncaught_exceptions();
    public:
        Item(ProgressItems& owner,std::uint64_t finished):owner_(owner),finished_(finished){}
        ~Item(){if(std::uncaught_exceptions()==exceptions_)owner_.advance(finished_);}
    };
};
}
