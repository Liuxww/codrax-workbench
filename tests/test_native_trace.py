from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import zipfile
import pytest


def line(t,event,body,tid=10,cpu=0):
    return f'main-{tid} ( 100) [{cpu:03}] .... {t}: {event}: {body}\n'


def switch(t,prev,nxt,state='S'):
    return line(t,'sched_switch',f'prev_pid={prev} prev_state={state} ==> next_pid={nxt}')


def sample(tmp_path):
    path=tmp_path/'sample.trace'
    path.write_text(switch('1.000000',20,10,'R')+line('1.001000','tracing_mark_write','B|100|waitForWork')+
        switch('1.002000',10,20)+line('1.006000','sched_wakeup','pid=10 success=1',tid=20)+
        switch('1.007000',20,10,'R')+line('1.009000','tracing_mark_write','E|100')+
        switch('1.010000',10,20),encoding='utf-8')
    return path










































































































