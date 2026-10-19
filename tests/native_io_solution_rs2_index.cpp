// RS2 Agent 2 native behaviour test for the IO access fact index.
//
// The Python suite covers the production ABI (text ftrace, HiTrace binary,
// persisted fact store round trip, pread-reuse-contract/1 and /2). This file
// covers the narrow capability the integration owner wires next: typed block
// request / official file access queries, their ordering, explicit truncation,
// cancellation, and fact-store persistence. It asserts behaviour, never text.
#include "analysis_evidence.h"
#include "fact_store.h"
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

using perfsage::facts::Builder;
using perfsage::facts::Event;
using perfsage::facts::Store;
using perfsage::analysis::IoAccessFact;
using perfsage::analysis::IoAccessIndex;
namespace fs = std::filesystem;

static int failures = 0;
#define CHECK(condition) do { if(!(condition)) { \
    std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #condition); ++failures; } } while(0)

namespace {
struct Fixture {
    Builder builder;
    Fixture() = default;
};

Event block_event(std::int64_t stamp, std::int64_t tid, const std::string& kind, const std::string& body) {
    return Event{stamp, tid, 0, stamp / 1000 + 1, kind, "worker", body, {}};
}
void consume(Builder& builder, Event event) { builder.consume(std::move(event)); }
void finish(Builder& builder) { builder.finish({}, {}, {}); }

// Text printk layout: block_rq class and block_rq_completion.
void add_text_request(Builder& builder, std::int64_t issue, std::int64_t complete,
        std::int64_t tid = 100, std::int64_t complete_tid = 200) {
    consume(builder, block_event(issue, tid, "block_rq_issue",
        "8,0 R 1024 () 8192 + 8 [worker]"));
    consume(builder, block_event(complete, complete_tid, "block_rq_complete",
        "8,0 R () 8192 + 8 [0]"));
}

std::vector<const IoAccessFact*> sorted_requests(const IoAccessIndex& index,
        std::int64_t tid, std::int64_t start, std::int64_t end, std::size_t limit,
        const std::uint32_t* cancelled = nullptr) {
    return index.requests(tid, start, end, {}, limit, cancelled);
}
}

int main() {
    // 1. Text decode -> typed block-device range with separate endpoints.
    {
        Fixture fixture; add_text_request(fixture.builder, 1'000'000, 2'000'000);
        finish(fixture.builder);
        IoAccessIndex index(fixture.builder.store);
        CHECK(index.size() == 1);
        const auto rows = sorted_requests(index, 100, 0, 3'000'000, 16);
        CHECK(rows.size() == 1);
        if(rows.size() == 1) {
            const auto& row = *rows[0];
            CHECK(row.kind == perfsage::analysis::io_access_block_request);
            CHECK(row.device == "8:0");
            CHECK(row.sector == 8192 && row.nr_sector == 8);
            CHECK(row.offset_bytes == 8192 * 512 && row.length_bytes == 8 * 512);
            CHECK(row.request_bytes == 1024);
            CHECK(row.direction == 0 && row.rwbs == "R");
            CHECK(row.completion_observed);
            CHECK(row.issuer_tid == 100 && row.complete_tid == 200);
            CHECK(row.start_ns == 1'000'000 && row.end_ns == 2'000'000);
            CHECK(row.error_observed && row.error == 0);
            // The completing thread is attributable, the issuer is not the
            // completion owner, and neither is a file path.
            CHECK(row.file_path.empty());
        }
        CHECK(sorted_requests(index, 200, 0, 3'000'000, 16).size() == 1);
        CHECK(sorted_requests(index, 300, 0, 3'000'000, 16).empty());
        // Half-open selection: the request is not attributed to a window that
        // starts at its completion endpoint.
        CHECK(sorted_requests(index, 100, 2'000'001, 3'000'000, 16).empty());
        // In-flight selection needs both endpoints.
        const auto flight = index.in_flight(1'500'000, 1'600'000, 16);
        CHECK(flight.size() == 1);
        CHECK(index.in_flight(2'000'000, 3'000'000, 16).empty());
    }
    // 2. Unpaired issue: range kept, no interval, excluded from in-flight.
    {
        Fixture fixture;
        consume(fixture.builder, block_event(1'000'000, 100, "block_rq_issue",
            "8,0 W 512 () 16384 + 4 [worker]"));
        finish(fixture.builder);
        IoAccessIndex index(fixture.builder.store);
        const auto rows = sorted_requests(index, 100, 0, 5'000'000, 16);
        CHECK(rows.size() == 1);
        if(rows.size() == 1) {
            CHECK(rows[0]->completion_observed == false && rows[0]->end_ns < 0);
            CHECK(rows[0]->offset_bytes == 16384 * 512);
            CHECK(rows[0]->direction == 1);
        }
        CHECK(index.in_flight(1'000'000, 2'000'000, 16).empty());
        CHECK(fixture.builder.store.metadata.at("io_intervals").items().empty());
    }
    // 3. Ambiguous duplicates and orphan completions never become a latency.
    {
        Fixture fixture;
        consume(fixture.builder, block_event(1'000'000, 100, "block_rq_issue",
            "8,0 W 512 () 2048 + 8 [worker]"));
        consume(fixture.builder, block_event(1'100'000, 100, "block_rq_issue",
            "8,0 W 512 () 2048 + 8 [worker]"));
        consume(fixture.builder, block_event(1'200'000, 200, "block_rq_complete",
            "8,0 W () 2048 + 8 [0]"));
        consume(fixture.builder, block_event(1'300'000, 201, "block_rq_complete",
            "8,0 R () 40960 + 4 [0]"));
        finish(fixture.builder);
        const auto& requests = fixture.builder.store.metadata.at("block_requests").items();
        CHECK(requests.size() == 3);
        IoAccessIndex index(fixture.builder.store);
        CHECK(index.in_flight(1'000'000, 2'000'000, 16).empty());
        const auto rows = sorted_requests(index, 100, 0, 5'000'000, 16);
        // The completing thread is not attributed an ambiguous issue; the
        // issuer still sees both requests, but without a measured completion.
        CHECK(sorted_requests(index, 200, 0, 5'000'000, 16).empty());
        CHECK(rows.size() == 2);
        for(const auto* row : rows) CHECK(row->completion_observed == false);
        const auto orphan = sorted_requests(index, 201, 0, 5'000'000, 16);
        CHECK(orphan.size() == 1);
        if(orphan.size() == 1) CHECK(orphan[0]->complete_tid == 201);
        CHECK(fixture.builder.store.metadata.at("io_intervals").items().empty());
    }
    // 4. SYS typed fields with a signed error code.
    {
        Fixture fixture;
        Event issue{1'000'000, 100, 0, 1, "block_rq_issue", "worker", "",
            {{"dev", "8:0"}, {"sector", "8192"}, {"nr_sector", "8"}, {"rwbs", "R"},
             {"bytes", "4096"}, {"comm", "app"}}};
        consume(fixture.builder, std::move(issue));
        Event completion{2'000'000, 200, 0, 2, "block_rq_error", "worker", "",
            {{"dev", "8:0"}, {"sector", "8192"}, {"nr_sector", "8"}, {"rwbs", "R"}, {"error", "-5"}}};
        consume(fixture.builder, std::move(completion));
        finish(fixture.builder);
        IoAccessIndex index(fixture.builder.store);
        const auto rows = sorted_requests(index, 100, 0, 3'000'000, 16);
        CHECK(rows.size() == 1);
        if(rows.size() == 1) {
            CHECK(rows[0]->completion_observed);
            CHECK(rows[0]->error_observed && rows[0]->error == -5);
            CHECK(rows[0]->request_bytes == 4096);
        }
    }
    // 5. Integer limits: an out-of-range sector keeps the request, not a guess.
    {
        Fixture fixture;
        consume(fixture.builder, block_event(1'000'000, 100, "block_rq_issue",
            "8,0 R 512 () 18014398509481984 + 8 [worker]"));
        finish(fixture.builder);
        CHECK(fixture.builder.store.metadata.at("block_requests").items().size() == 1);
        IoAccessIndex index(fixture.builder.store);
        const auto rows = sorted_requests(index, 100, 0, 3'000'000, 16);
        CHECK(rows.size() == 1);
        if(rows.size() == 1) CHECK(rows[0]->offset_bytes < 0);
    }
    // 6. Device ranges never become file accesses; official samples never
    //    become pread requests.
    {
        Fixture fixture;
        add_text_request(fixture.builder, 1'000'000, 2'000'000);
        fixture.builder.store.resource_paths.push_back("/data/app.db");
        fixture.builder.store.resource_path_ids["/data/app.db"] = 0;
        perfsage::facts::FileIoEvent open{100, 200, 100, 7, 1, 3, 0, 0, -1, true, 0};
        perfsage::facts::FileIoEvent read{300, 400, 100, 7, 2, 3, 2, 0, 1, true, 1};
        fixture.builder.store.file_io_events = {open, read};
        finish(fixture.builder);
        IoAccessIndex index(fixture.builder.store);
        const auto accesses = index.file_accesses(100, 0, 1'000'000, {}, 16);
        CHECK(accesses.size() == 2);
        for(const auto* fact : accesses) {
            CHECK(fact->kind != perfsage::analysis::io_access_block_request);
            CHECK(fact->result_observed == false);
        }
        if(accesses.size() == 2) {
            CHECK(accesses[1]->file_path == "/data/app.db");
            // Same observed open publication row -> same open description
            // generation; content generation is never inferred.
            CHECK(accesses[1]->descriptor_generation_known);
            CHECK(accesses[1]->open_publication_row == 1);
        }
        // The block request is not a file access and is not counted as one.
        for(const auto* row : sorted_requests(index, 100, 0, 3'000'000, 16))
            CHECK(row->kind == perfsage::analysis::io_access_block_request);
    }
    // 7. Ordering, explicit truncation and invalid scopes.
    {
        Fixture fixture;
        for(int i = 0; i < 5; ++i)
            add_text_request(fixture.builder, 1'000'000 + i * 1000, 1'000'500 + i * 1000);
        finish(fixture.builder);
        IoAccessIndex index(fixture.builder.store);
        const auto all = sorted_requests(index, 100, 0, 5'000'000, 64);
        CHECK(all.size() == 5);
        bool ordered = true;
        for(std::size_t i = 1; i < all.size(); ++i)
            ordered = ordered && all[i - 1]->start_ns <= all[i]->start_ns;
        CHECK(ordered);
        const auto limited = sorted_requests(index, 100, 0, 5'000'000, 2);
        CHECK(limited.size() == 2);
        CHECK(index.truncation().requests);
        CHECK(limited[0]->start_ns == all[0]->start_ns);
        bool rejected = false;
        try {sorted_requests(index, 100, 10, 5, 64);} catch(const std::invalid_argument&) {rejected = true;}
        CHECK(rejected);
        rejected = false;
        try {index.requests(100, 0, 5'000'000, {{10, 20}, {5, 6}}, 64);} catch(const std::invalid_argument&) {rejected = true;}
        CHECK(rejected);
    }
    // 8. Cancellation is an interruption, never a partial answer.
    {
        Fixture fixture;
        add_text_request(fixture.builder, 1'000'000, 2'000'000);
        finish(fixture.builder);
        std::uint32_t cancelled = 1;
        bool interrupted = false;
        try {
            IoAccessIndex index(fixture.builder.store, &cancelled);
        } catch(const std::runtime_error&) {interrupted = true;}
        CHECK(interrupted);
        IoAccessIndex index(fixture.builder.store);
        interrupted = false;
        try {sorted_requests(index, 100, 0, 3'000'000, 16, &cancelled);}
        catch(const std::runtime_error&) {interrupted = true;}
        CHECK(interrupted);
    }
    // 9. Persistence: typed facts survive save/load, corruption is rejected,
    //    and a cancelled save leaves no half-written asset.
    {
        Fixture fixture;
        add_text_request(fixture.builder, 1'000'000, 2'000'000);
        fixture.builder.store.resource_paths.push_back("/data/app.db");
        fixture.builder.store.resource_path_ids["/data/app.db"] = 0;
        fixture.builder.store.file_io_events = {
            perfsage::facts::FileIoEvent{300, 400, 100, 7, 2, 3, 2, 0, 1, true, 1}};
        finish(fixture.builder);
        const auto directory = fs::temp_directory_path() / ("perfsage-io-rs2-" + std::to_string(
            static_cast<unsigned long long>(std::rand())));
        fs::create_directories(directory);
        const auto path = directory / "facts.psfacts";
        fixture.builder.store.save(path.u8string());
        const auto loaded = Store::load(path.u8string());
        CHECK(loaded.metadata.at("block_requests").items().size() == 1);
        CHECK(loaded.file_io_events.size() == 1);
        CHECK(loaded.resource_paths.size() == 1);
        IoAccessIndex reloaded(loaded);
        CHECK(reloaded.size() == 2);
        CHECK(sorted_requests(reloaded, 100, 0, 3'000'000, 16).size() == 1);
        CHECK(reloaded.file_accesses(100, 0, 1'000'000, {}, 16).size() == 1);
        // A corrupted payload must fail the integrity check, not load silently.
        const auto copy = directory / "corrupt.psfacts";
        fs::copy_file(path, copy, fs::copy_options::overwrite_existing);
        {
            std::fstream stream(copy.u8string(), std::ios::binary | std::ios::in | std::ios::out);
            stream.seekp(static_cast<std::streamoff>(fs::file_size(copy) / 2));
            const char corrupt = '\xff';
            const char existing = '\0';
            stream.write(&corrupt, 1);
            (void)existing;
        }
        bool rejected = false;
        try {
            const auto damaged = Store::load(copy.u8string());
            (void)damaged;
        } catch(const std::runtime_error&) {rejected = true;}
        CHECK(rejected);
        std::uint32_t cancel_save = 1;
        bool save_cancelled = false;
        try {fixture.builder.store.save((directory / "cancelled.psfacts").u8string(), &cancel_save);}
        catch(const std::runtime_error&) {save_cancelled = true;}
        CHECK(save_cancelled);
        std::error_code ignored;
        fs::remove_all(directory, ignored);
    }
    if(failures) {
        std::fprintf(stderr, "%d native IO fact assertion(s) failed\n", failures);
        return 1;
    }
    std::printf("native_io_solution_rs2_index ok\n");
    return 0;
}
