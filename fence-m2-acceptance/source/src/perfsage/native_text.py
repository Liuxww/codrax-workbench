"""Owned immutable literal index; exact sequential replacements in bounded batches."""
import ctypes
import weakref

_VP=ctypes.c_void_p
_CP=ctypes.c_char_p
_SP=ctypes.POINTER(ctypes.c_size_t)


def _bind(library,name,signature):
    function=getattr(library,name);function.argtypes=signature;function.restype=ctypes.c_int
    return function


def _strings(values):
    encoded=[value.encode('utf8','surrogatepass') for value in values]
    return encoded,(_CP*len(encoded))(*encoded),(ctypes.c_size_t*len(encoded))(*(len(value) for value in encoded))


class LiteralReplacements:
    """Rules retain their original priority, overlaps, duplicates and chaining."""
    def __init__(self,rules):
        self.rules=tuple(rules);self.handle=None;self.library=None;self._release=None
        from .interval_ops import native_library
        library=native_library()
        if (library is None or not hasattr(library,'perfsage_text_replacements_abi') or
                _bind(library,'perfsage_text_replacements_abi',())()!=1 or
                any(not pattern for pattern,_ in self.rules)):return
        names,name_pointers,name_sizes=_strings(pattern for pattern,_ in self.rules)
        tokens,token_pointers,token_sizes=_strings(token for _,token in self.rules)
        handle=_VP()
        function=_bind(library,'perfsage_text_replacements_register',
            (ctypes.POINTER(_CP),_SP,ctypes.POINTER(_CP),_SP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        if function(name_pointers,name_sizes,token_pointers,token_sizes,len(names),ctypes.byref(handle)):
            raise RuntimeError('literal replacement index registration failed')
        release=_bind(library,'perfsage_text_replacements_free',(_VP,));release.restype=None
        self.library,self.handle=library,handle
        self._release=weakref.finalize(self,release,handle)

    def close(self):
        if self._release is not None:self._release();self.handle=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()

    def apply(self,texts):
        texts=list(texts)
        if any(not isinstance(text,str) for text in texts):raise TypeError('literal replacement inputs must be strings')
        if not texts:return []
        if self.handle is None:
            output=[]
            for text in texts:
                for pattern,token in self.rules:text=text.replace(pattern,token)
                output.append(text)
            return output
        values,pointers,sizes=_strings(texts);handle=_VP()
        apply=_bind(self.library,'perfsage_text_replacements_apply',
            (_VP,ctypes.POINTER(_CP),_SP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        if apply(self.handle,pointers,sizes,len(values),ctypes.byref(handle)):
            raise RuntimeError('literal replacement batch failed')
        release=_bind(self.library,'perfsage_text_replacements_result_free',(_VP,));release.restype=None
        view=_bind(self.library,'perfsage_text_replacements_view',
            (_VP,ctypes.c_size_t,ctypes.POINTER(_VP),ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_int)))
        try:
            output=[]
            for position,text in enumerate(texts):
                pointer=_VP();size=ctypes.c_size_t();changed=ctypes.c_int()
                if view(handle,position,ctypes.byref(pointer),ctypes.byref(size),ctypes.byref(changed)):
                    raise RuntimeError('invalid literal replacement result')
                output.append(ctypes.string_at(pointer,size.value).decode('utf8','surrogatepass') if changed.value else text)
            return output
        finally:release(handle)
