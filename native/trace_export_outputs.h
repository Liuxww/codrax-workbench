#pragma once
#include "mapped_input.h"
#include <algorithm>
#include <array>
#include <fstream>
#include <list>
#include <stdexcept>
#include <string_view>
#include <vector>

namespace perfsage {

// Both formats retain one independent writer/receipt per destination. The
// legacy multi-range API still writes the union to a single destination.
class TraceExportOutputs {
public:
    using Range = std::pair<std::int64_t, std::int64_t>;
    struct Output {
        std::filesystem::path path;
        std::vector<Range> ranges;
        std::array<std::uint64_t, 6> stats{};
        std::string error, first_malformed;
        std::ofstream stream;
        std::list<std::size_t>::iterator active;
        int status = 0;
        bool opened = false;

        void fail(int code, std::string message) {
            if (!status) { status = code; error = std::move(message); }
        }
    };

    TraceExportOutputs(const char* source, const char* const* destinations,
                       const std::int64_t* windows, std::size_t count,
                       std::size_t output_count, std::uint64_t max_output)
        : rows(output_count), max_output_(max_output) {
        if (!source || !destinations || !windows || !count || !output_count ||
            (output_count != 1 && output_count != count))
            throw std::invalid_argument("invalid Trace export arguments");
        const auto input = native_io_path(source);
        for (std::size_t i = 0; i < output_count; ++i) {
            if (!destinations[i]) throw std::invalid_argument("missing Trace export destination");
            auto& row = rows[i];
            row.path = native_io_path(destinations[i]);
            if (input.lexically_normal() == row.path.lexically_normal() ||
                (std::filesystem::exists(row.path) && std::filesystem::equivalent(input, row.path)))
                throw std::invalid_argument("Trace source and destination must differ");
        }
        for (std::size_t i = 0; i < count; ++i) {
            const auto start = windows[2*i], end = windows[2*i+1];
            if (start < 0 || end <= start) throw std::invalid_argument("invalid half-open export window");
            rows[output_count == 1 ? 0 : i].ranges.emplace_back(start, end);
        }
        for (std::size_t i = 0; i < output_count; ++i) {
            auto& ranges = rows[i].ranges;
            std::sort(ranges.begin(), ranges.end());
            std::size_t merged = 0;
            for (const auto& range : ranges) {
                if (merged && range.first <= ranges[merged-1].second)
                    ranges[merged-1].second = std::max(range.second, ranges[merged-1].second);
                else ranges[merged++] = range;
            }
            ranges.resize(merged);
            for (const auto& range : ranges) lookup_.push_back({range, i, range.second});
        }
        std::sort(lookup_.begin(), lookup_.end(), [](const Entry& a, const Entry& b) {
            return a.range < b.range;
        });
        for (std::size_t i = 1; i < lookup_.size(); ++i)
            lookup_[i].max_end = std::max(lookup_[i].max_end, lookup_[i-1].max_end);
    }

    template<class Visit>
    void selected(std::int64_t stamp, Visit visit) {
        if (rows.size() == 1 && lookup_.size() == 1) {
            const auto& range = lookup_.front().range;
            if (!rows.front().status && range.first <= stamp && stamp < range.second) visit(0);
            return;
        }
        auto entry = std::upper_bound(lookup_.begin(), lookup_.end(), stamp,
            [](auto stamp, const Entry& bound) { return stamp < bound.range.first; });
        while (entry != lookup_.begin()) {
            --entry;
            if (entry->max_end <= stamp) break;
            if (stamp < entry->range.second && !rows[entry->output].status) visit(entry->output);
        }
    }

    bool write(std::size_t index, std::string_view text, bool newline = false) {
        auto& row = rows[index];
        const auto bytes = text.size() + newline;
        if (row.status) return false;
        if (max_output_ && bytes > max_output_ - row.stats[4]) {
            row.fail(3, "Trace export output byte budget exceeded");
            return false;
        }
        if (!open(index)) return false;
        row.stream.write(text.data(), static_cast<std::streamsize>(text.size()));
        if (newline) row.stream.put('\n');
        if (!row.stream) { row.fail(6, "Trace export output write failed"); return false; }
        row.stats[4] += bytes;
        return true;
    }

    int finish(std::uint64_t scanned, std::uint64_t* stats, int* statuses, std::string& error) {
        for (std::size_t i = 0; i < rows.size(); ++i) {
            auto& row = rows[i];
            if (!row.status && !row.opened) open(i);
            if (row.stream.is_open()) close(i);
            row.stats[0] = scanned;
            std::copy(row.stats.begin(), row.stats.end(), stats + i*6);
            if (statuses) statuses[i] = row.status;
        }
        if (statuses || !rows.front().status) return 0;
        error = rows.front().error;
        return rows.front().status;
    }

    std::vector<Output> rows;

private:
    struct Entry { Range range; std::size_t output; std::int64_t max_end; };
    std::vector<Entry> lookup_;
    std::list<std::size_t> active_;
    std::uint64_t max_output_;

    bool open(std::size_t index) {
        auto& row = rows[index];
        if (row.stream.is_open()) {
            active_.splice(active_.begin(), active_, row.active);
            return true;
        }
        // Bound the number of OS handles without rescanning the source.
        if (active_.size() == 64) close(active_.back());
        row.stream.open(row.path, std::ios::binary | (row.opened ? std::ios::app : std::ios::trunc));
        if (!row.stream) { row.fail(6, "cannot open Trace export output"); return false; }
        row.opened = true;
        row.active = active_.insert(active_.begin(), index);
        return true;
    }

    void close(std::size_t index) {
        auto& row = rows[index];
        row.stream.close();
        active_.erase(row.active);
        if (row.stream.fail()) row.fail(6, "Trace export output flush failed");
    }
};
}
