from perfsage.vnext.report_conclusions import finalize_conclusions

def test_frame_conclusions_restore_five_row_limit_and_omitted_count():
    rows = [dict(root_cause='cause-'+str(index), evidence='saved', status='supported') for index in range(9)]
    result, _, omitted = finalize_conclusions(rows)
    assert len(result) == 5 and omitted == 4
