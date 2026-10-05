from array import array

import pytest

from perfsage.native_trace import StateIndex, STATES, TraceExtractionError


def test_packed_prefixes_match_independent_sums_in_sorted_row_order():
    rows=[(30,40,'io',4,5), (0,5,'running',1,2), (5,5,'sleep',2,2),
          (7,12,'runnable',2,3), (15,19,'d',3,4), (22,23,'unknown',4,4)]
    index=StateIndex(rows)
    for state,prefix in index.prefix.items():
        assert isinstance(prefix,array) and prefix.typecode=='q'
        assert list(prefix)==[sum(row[1]-row[0] for row in index.rows[:end]
                                 if row[2]==state)
                              for end in range(len(rows)+1)]
    empty=StateIndex([])
    assert list(empty.prefix)==list(STATES)
    assert all(list(values)==[0] for values in empty.prefix.values())


@pytest.mark.parametrize('rows,error', [
    ([(0,2)],ValueError),
    ([(0,3,'sleep'),(2,4,'running')],TraceExtractionError),
    ([(-(1<<63),(1<<63)-1,'running')],OverflowError),
    ([(0,1<<63,'running')],OverflowError),
])
def test_construction_retains_eager_shape_overlap_and_integer_validation(rows,error):
    with pytest.raises(error):StateIndex(rows)
