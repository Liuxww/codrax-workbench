"""Bounded input IO concurrency; analysis execution belongs to the native unit."""

from collections import OrderedDict

from concurrent.futures import wait, FIRST_COMPLETED

def bounded_results(pool, function, items, limit, check=lambda: None, source_key=None):
    """Refill on completion, yield in input order, serialize same-source borrowers."""
    if limit <= 0:return
    iterator=iter(items);entries=OrderedDict();running={};owners=set()
    exhausted=False;position=0
    def launch(index):
        item,key,_=entries[index]
        if key is not None and key in owners:return False
        check();future=pool.submit(function,item)
        entries[index][2]=future;running[future]=(index,key)
        if key is not None:owners.add(key)
        return True
    def refill():
        nonlocal exhausted,position
        for index in list(entries):
            if len(running)>=limit:break
            if entries[index][2] is None:launch(index)
        while not exhausted and len(running)<limit:
            check()
            try:item=next(iterator)
            except StopIteration:exhausted=True;break
            entries[position]=[item,source_key(item) if source_key else None,None]
            launch(position);position+=1
    try:
        refill()
        while entries or running or not exhausted:
            check()
            done,_=wait(running,timeout=.1,return_when=FIRST_COMPLETED)
            for future in done:
                _,key=running.pop(future)
                if key is not None:owners.remove(key)
                if source_key is not None:future.result()
            refill()
            while entries:
                index=next(iter(entries));future=entries[index][2]
                if future is None or not future.done():break
                entries.pop(index)
                yield future.result()
    finally:
        for _,_,future in entries.values():
            if future is not None:future.cancel()
