"""Only project the saved native title; never infer a function in Python."""
from perfsage.analysis.results import _hypothesis_title


def _cause(**changes):
    row = dict(mechanism="function_load", status="supported", function="HTTP2",
               root_cause_display=dict(schema="native-root-cause-display/1",
                                       mechanism="function_load", title="NativeFunction高负载"))
    row.update(changes)
    return row


def test_saved_native_title_is_used_without_changing_raw_name():
    row = _cause()
    assert _hypothesis_title(row) == "NativeFunction高负载"
    assert row["function"] == "HTTP2"


def test_unrecognized_or_mismatched_native_display_does_not_override():
    row = _cause(root_cause_display=dict(schema="unknown", mechanism="function_load", title="wrong"))
    assert _hypothesis_title(row) == "HTTP2高负载"
    row["root_cause_display"]["schema"] = "native-root-cause-display/1"
    row["root_cause_display"]["mechanism"] = "io_blocking"
    assert _hypothesis_title(row) == "HTTP2高负载"


def test_native_display_keeps_admission_guard_and_precedes_raw_source_titles():
    for admission in ("below_threshold", "not_quantified"):
        assert _hypothesis_title(_cause(impact_admission=admission)) == "原因待确认"
    # Display-only normalization intentionally precedes the raw source summary.
    # The raw hypothesis and admission result remain unchanged.
    for source, summary in (("window_observation", "Observed"), ("codrax", "Candidate")):
        row = _cause(source=source, summary=summary)
        assert _hypothesis_title(row) == "NativeFunction高负载"
        assert row['summary'] == summary
        row.pop('root_cause_display')
        assert _hypothesis_title(row) == summary


def test_malformed_native_display_is_not_a_report_failure():
    for value in ("bad", ["bad"], 7):
        assert _hypothesis_title(_cause(root_cause_display=value)) == "HTTP2\u9ad8\u8d1f\u8f7d"
