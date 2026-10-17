"""One source validation per invocation, without cross-query stale signatures."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pickle
import pytest


class SourceRows(dict):
    def __init__(self,*args):super().__init__(*args);self.reads=0
    def items(self):self.reads+=1;return super().items()










