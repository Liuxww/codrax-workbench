import io
import random
import pytest


def expected(data,patterns):
    return [line for line in io.BytesIO(data) if any(pattern in line for pattern in patterns)]








