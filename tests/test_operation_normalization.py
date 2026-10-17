

def row(name, ident, start, execution='one', case='case'):
    return dict(operation_name=name, operation_id=ident, operation_index=99,
                operation_start_time_us=start, operation_duration_s=1,
                test_case_name=case, test_case_execution_id=execution)










