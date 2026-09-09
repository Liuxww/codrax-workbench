# Linux 生产环境准备

正式的代码检索、增量索引和报告生成应在 Linux 上使用系统安装的 `ripgrep`，不要依赖 Windows/Codex 注入到 PATH 的 `rg.exe`。从项目根目录执行：

```bash
bash scripts/setup_linux.sh
```

脚本会：

1. 检测或通过 `apt`、`dnf`、`yum`、`zypper`、`pacman` 安装 `ripgrep`；
2. 创建 `.venv`（可选），安装本地 PerfSage 及 `report`、`dev` 依赖；
3. 用公开演示代码运行一次受限源码检索自检；
4. 运行快速回归测试。

内网无公网时，先由内部软件源或离线 wheel 包准备依赖，再执行：

```bash
bash scripts/setup_linux.sh --offline
```

如果基础镜像已统一安装 `rg`，避免脚本触发系统包管理器：

```bash
bash scripts/setup_linux.sh --skip-system-packages
```

脚本不会下载 Android 源码、读取业务代码、修改模型配置或发送任何数据。建议由实际集成人员在代码仓可访问后预先构建源码索引：

```bash
perfsage index-code --code-root /workspace/android --index /var/lib/perfsage/android-symbols.sqlite
```

同一路径配置为`workflow.code_index_path`后，后续进程直接复用该SQLite文件。若忘记预建，首次报告会自动构建并打印进度；代码版本变化后仍需显式重跑上述命令做增量刷新。

若调用方不使用虚拟环境，可传 `--no-venv`。运行结束后，生产进程应使用脚本输出的虚拟环境 Python 或显式激活 `.venv`。
