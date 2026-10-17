from collections import defaultdict
from copy import deepcopy
import random
from perfsage.analysis import mechanisms


def test_unit_count_empty_and_first_seen_order():
    from perfsage.analysis.statistical_projection import count_groups
    assert count_groups(iter(())) == []
    assert count_groups(iter(['second', 'first', 'second'])) == [('second', 2), ('first', 1)]
