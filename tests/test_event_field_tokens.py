from collections import defaultdict
import random

import pytest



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




