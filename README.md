# codrax workbench

codrax workbench 是集中式 Trace 分析工作台。用户通过浏览器接入数据、提交任务、查看进度和下载报告。正式入口只有控制台；独立 `perfsage`、`perfsage-vnext` 和 `run_trace_vnext.py` 已退役。

- [Linux 安装、启动和更新](deploy/workbench-linux/README.md)
- [控制台使用手册](docs/codrax-console-user-guide.md)
- [常用运维命令](docs/workbench-common-commands.md)
- [当前实现架构](docs/architecture-implementation.md)
- [版本数据工具适配](docs/workbench-internal-version-adapter-guide.md)
- [P5/P6 架构与知识自演进](docs/architecture-v1/README.md)
- [文档导航](docs/README.md)

Python 负责数据接入、任务调度、受控工具调用、恢复和报告发布；C++ 单元负责解析、事实构建、索引、帧与操作匹配、根因和比较计算。`perfsage-workbench` 用于服务管理，`perfsage-vnext-build-native` 用于原生构建。

配置、数据及恢复记录留在项目的 runtime 目录，更新代码不会要求重新上传已有数据。不要将真实 Trace、个人配置或凭据提交到仓库。
