import json
import re
import unittest
from pathlib import Path

from jsonschema import validate



def context(**blocker):
    return {"top_blocking_thread": {"thread_name": "worker", "cost": 9.0, **blocker}}




if __name__ == "__main__":
    unittest.main()
