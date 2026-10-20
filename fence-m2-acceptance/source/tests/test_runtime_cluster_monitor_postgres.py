from test_runtime_postgres import repository
from test_runtime_cluster_monitor import exercise_node_status


def test_cluster_monitor_postgres(repository,tmp_path):exercise_node_status(repository,tmp_path)


def test_cluster_throughput_postgres(repository,tmp_path):
    from test_cluster_performance import exercise_unit_throughput
    exercise_unit_throughput(repository,tmp_path)
