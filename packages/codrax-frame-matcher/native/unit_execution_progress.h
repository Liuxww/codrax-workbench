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

namespace perfsage::unit {
class ExecutionProgress {
    using Clock=std::chrono::steady_clock;
public:
    struct Items {
        const char* step="unknown";
        const char* kind="unknown";
        std::uint64_t finished=0,total=0;
        bool known=false;
    };
private:
    std::string unit_="null";
    const char* phase_="request_validation";
    Clock::time_point started_=Clock::now(),last_advance_=started_;
    Clock::time_point last_emit_=started_;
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
        std::fflush(stderr);
    }
public:
    explicit ExecutionProgress(std::chrono::milliseconds interval=std::chrono::seconds(5)):interval_(interval) {}
    ExecutionProgress(const ExecutionProgress&)=delete;
    ExecutionProgress& operator=(const ExecutionProgress&)=delete;
    void context(std::string unit,bool planning=false) {unit_=std::move(unit);planning_=planning;emit("started");}
    void enter(const char* phase) {
        emit("completed");phase_=phase;items_=Items{};
        started_=last_advance_=Clock::now();emit("started");
    }
    Items items(Items next) {
        const auto previous=items_;items_=next;last_advance_=Clock::now();emit("running");return previous;
    }
    void advance(std::uint64_t finished) {
        if(finished==items_.finished)return;
        last_advance_=Clock::now();
        items_.finished=finished;
        if(last_advance_-last_emit_>=interval_) {emit("running");last_emit_=last_advance_;}
    }
    void restore(Items previous,bool failed) {
        // A counted step is distinct from completion of its containing phase.
        emit(failed?"step_failed":"step_completed");items_=previous;last_advance_=Clock::now();
    }
    ~ExecutionProgress() {
        emit(std::uncaught_exceptions()>exceptions_?"failed":"completed");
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
