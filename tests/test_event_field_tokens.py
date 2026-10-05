from collections import defaultdict
import random

import pytest

from perfsage.native_trace import parsed_fields


def legacy_tokens(body):
    """Frozen token grammar oracle, independent of the regex extractor."""
    values=defaultdict(list)
    for token in body.split():
        name,separator,value=token.partition('=')
        if (separator and value and name and name.isascii() and
                (name[0].isalpha() or name[0]=='_') and
                name.replace('_','a').isalnum()):
            values[name].append(value)
    return values


@pytest.mark.parametrize('body', [
    '', 'pid=0 pid=1 caller=0x1234', 'pid= pid=42 =empty 1bad=7',
    'prefix-pid=42 tail text', 'na\u00efve=1 _pid=42',
    'name=hello\u00a0pid=42\u2003caller=0xff',
    'pid==42 flags=0x1=extra value=\u0661',
    'comm=hello world pid=42 name=worker',
    '\x1cpid=42\x1fio_wait=1', 'bad/name=1 good_name=2 _=3',
])
def test_field_values_duplicates_and_insertion_order_follow_legacy_grammar(body):
    expected=legacy_tokens(body)
    actual=parsed_fields(body)
    assert actual==expected and list(actual)==list(expected)
    assert actual.default_factory is list


def test_random_malformed_tokens_and_unicode_whitespace_match_legacy_grammar():
    rng=random.Random(904)
    alphabet='abcXYZ019_-=/|#:\t \n\r\u00a0\u2003\u00e9\u0661'
    for _ in range(5000):
        fragments=[''.join(rng.choice(alphabet) for _ in range(rng.randrange(0,65)))
                   for _ in range(rng.randrange(1,8))]
        fragments.insert(rng.randrange(len(fragments)+1),'pid=42 io_wait=1 caller=0x1234')
        body=' '.join(fragments)
        expected=legacy_tokens(body)
        actual=parsed_fields(body)
        assert actual==expected and list(actual)==list(expected)
