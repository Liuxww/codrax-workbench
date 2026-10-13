"""Bounded byte-stream line selection; marker meaning remains caller-owned."""
import ctypes


class LineFilter:
    def __init__(self,library,handle):
        self.library=library;self.handle=handle

    def close(self):
        if self.handle:
            self.library.perfsage_line_filter_free(self.handle);self.handle=None

    def __del__(self):self.close()

    def lines(self,block):
        pointer=ctypes.POINTER(ctypes.c_int64)();count=ctypes.c_size_t()
        code=self.library.perfsage_line_filter_query(self.handle,block,len(block),
                                                   ctypes.byref(pointer),ctypes.byref(count))
        if code==4:raise MemoryError('native line selection allocation failed')
        if code:raise RuntimeError('native line selection rejected byte block: '+str(code))
        try:
            for i in range(count.value):yield block[pointer[i*2]:pointer[i*2+1]]
        finally:
            if pointer:self.library.perfsage_line_filter_result_free(pointer)


def build(patterns):
    from .interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    symbols=('perfsage_line_filter_create','perfsage_line_filter_query',
             'perfsage_line_filter_free','perfsage_line_filter_result_free')
    if not all(hasattr(library,name) for name in symbols):return None
    ip=ctypes.POINTER(ctypes.c_int64);vp=ctypes.c_void_p;size=ctypes.c_size_t
    library.perfsage_line_filter_create.argtypes=[ctypes.POINTER(ctypes.c_char_p),ctypes.POINTER(size),size,ctypes.POINTER(vp)]
    library.perfsage_line_filter_create.restype=ctypes.c_int
    library.perfsage_line_filter_query.argtypes=[vp,ctypes.c_char_p,size,ctypes.POINTER(ip),ctypes.POINTER(size)]
    library.perfsage_line_filter_query.restype=ctypes.c_int
    library.perfsage_line_filter_free.argtypes=[vp];library.perfsage_line_filter_free.restype=None
    library.perfsage_line_filter_result_free.argtypes=[ip];library.perfsage_line_filter_result_free.restype=None
    patterns=tuple(patterns)
    values=(ctypes.c_char_p*len(patterns))(*patterns)
    lengths=(size*len(patterns))(*(len(pattern) for pattern in patterns))
    handle=vp();code=library.perfsage_line_filter_create(values,lengths,len(patterns),ctypes.byref(handle))
    if code==4:raise MemoryError('native byte-pattern compilation allocation failed')
    if code:raise RuntimeError('native byte-pattern compilation rejected input: '+str(code))
    return LineFilter(library,handle)


def matching_lines(stream,patterns,block_size=1024*1024):
    patterns=tuple(patterns)
    if block_size<1:raise ValueError('block_size must be positive')
    index=build(patterns)
    if index is None:
        for line in stream:
            if any(pattern in line for pattern in patterns):yield line
        return
    # Keep an unfinished physical line between blocks. There is no line-size
    # cutoff or evidence limit; final non-newline bytes have the same semantics.
    carry=[]
    try:
        while True:
            block=stream.read(block_size)
            if not block:
                if carry:yield from index.lines(b''.join(carry))
                break
            boundary=block.rfind(b'\n')+1
            if not boundary:carry.append(block);continue
            complete=block[:boundary]
            if carry:
                carry.append(complete);complete=b''.join(carry)
            carry=[block[boundary:]] if boundary<len(block) else []
            yield from index.lines(complete)
    finally:index.close()
