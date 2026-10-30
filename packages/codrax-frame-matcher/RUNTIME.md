# codrax 工具运行目录

本目录整体交付、整体替换。使用者不需要安装本工具或编译 C++。
需要 Python >=3.10，以及与构建机器兼容的 Linux 架构和系统运行库。
openpyxl 和 et_xmlfile 已随目录携带。

将现有 scope_catalog.py 及其配套依赖放在 local_tools/；若构建前已放入，
产出时会一并复制。操作解析工具的其他依赖须由提供方配齐。

业务代码使用绝对路径引入（路径按实际位置修改）：

```python
import sys
sys.path.insert(0, '/opt/codrax-frame-matcher/src')
from codrax_frame_matcher import match_versions, export_trace_text

matches = match_versions(
    input_excel='/data/janks.xlsx',
    target_root='/mnt/share/target',
    baseline_root='/mnt/share/baseline',
)
```

命令行也可直接执行 `python3 run.py --help`。
Excel、Trace 和业务配置存放在工具目录外。
更新：停止使用该工具的进程，保留旧目录备份，用新版完整目录替换，重新运行。
调用接口和目录位置保持一致，不需要重新安装；回退时换回旧目录。
