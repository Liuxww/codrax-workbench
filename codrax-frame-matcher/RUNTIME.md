# codrax 工具运行目录

本目录整体交付、整体替换。使用者不需要安装本工具或编译 C++。
需要 Python >=3.10，以及与构建机器兼容的 Linux 架构和系统运行库。
直接使用现有 Python 环境，不创建新环境。在该环境安装依赖一次：

```bash
python3 -m pip install -r requirements.txt
```

将现有 scope_catalog.py 及其配套依赖放在 local_tools/；若构建前已放入，
产出时会一并复制。操作解析工具的其他依赖须由提供方配齐。

业务代码使用绝对路径引入（路径按实际位置修改）：

```python
import sys
sys.path.insert(0, '/opt/codrax-frame-matcher/src')
from codrax_frame_matcher import match_versions, export_trace_text

matches = match_versions(
    target_frames=[dict(trace_path='/mnt/share/target/case_A/hitrace/target.sys',
                        frame_id=41, thread_id=100,
                        start_ns=1000000000, end_ns=1080000000)],
    target_root='/mnt/share/target',
    baseline_root='/mnt/share/baseline',
    workers=4,
)
```

命令行也可直接执行 `python3 run.py --help`。
Excel、Trace 和业务配置存放在工具目录外。
更新：停止使用该工具的进程，保留旧目录备份，用新版完整目录替换，重新运行。
本版 Python 入口将 input_excel 改为 target_frames；Excel 调试仍使用 run.py。
无需安装本工具；若新版 requirements.txt 有变化，
在现有环境重新执行依赖安装命令。回退时换回旧目录。

正式接口一次接收全部 Trace 的目标帧，workers 为并发的用例/执行组数（1..64，默认 1）。
返回 Python dict，不生成匹配结果文件；诊断通过 on_diagnostics 回调返回。
run.py 保留 --input-excel、--target-root、--baseline-root，可加 --workers 4。
操作工具交换文件仅在临时目录中存在，成功、失败、取消后清理。
