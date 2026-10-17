"""Saved-result labels and presentation only; analysis decisions belong to C++."""

_BLOCKER_LABEL={
    'shader_compile':'Shader 编译', 'gc_pause':'GC 停顿',
    'jit_compile':'JIT 编译', 'image_decode':'图片解码',
    'image_encode':'图片编码',
    'texture_upload':'纹理上传', 'memory_reclaim':'内存回收/缺页',
    'android_repeated_traversal':'重复布局遍历',
    'binder_wait':'同步 Binder 等待', 'compose_recomposition':'Compose 重组',
    'class_loading':'类加载', 'bufferqueue_wait':'BufferQueue 等待',
    'harmony_dirty_layout':'脏节点刷新及布局',
    'harmony_text_measure':'文本测量', 'harmony_lazy_build':'列表项构建/测量',
    'harmony_custom_build':'自定义组件构建',
    'harmony_rs_marshal':'渲染指令打包/发送',
    'harmony_animation':'动画计算', 'harmony_buffer_wait':'Buffer/Fence 等待',
    'harmony_ffrt_wait':'FFRT 任务等待', 'harmony_ipc_wait':'IPC 请求等待',
    'android_monitor_wait':'Java Monitor 锁等待',
    'android_rv_bind':'RecyclerView 列表项绑定',
    'android_rv_create':'视图创建/布局膨胀',
    'harmony_page_load':'页面路由/代码加载',
}



def mechanism_label(identity):
    """Stable presentation label for an already identified mechanism."""
    return _BLOCKER_LABEL.get(identity)

import re

_SHADER=re.compile(r'(?:^|[.#: ])(?:glCompileShader|compileShader|shader_compile|Shader\.CreateGPUProgram|'
                   r'CompileShader|compileProgram|createGraphicsPipeline|vkCreateGraphicsPipelines|'
                   r'compilePipeline)(?:\b|[ (])',re.I)


def identified_mechanism(identity,function_name=''):
    """Canonicalize existing IDs or an evidenced function, never prose titles."""
    from .conclusion_merge import canonical_identity
    if identity=='function_load' and _SHADER.search(str(function_name or '')):
        return 'shader_compile'
    return canonical_identity(identity)[0]

