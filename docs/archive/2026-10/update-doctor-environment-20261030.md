# 更新 doctor 的 sudo 环境修复

更新流程在停服后执行候选版本 doctor，但只把候选 PYTHONPATH 放在父进程环境里。
sudo 默认会清理该变量，导致 `python -m perfsage.workbench.cli` 无法找到源码包，
报 `ModuleNotFoundError: No module named perfsage`，随后更新失败。

doctor 现在与已有 backup 共用 `native_environment(release)`，在 sudo 后的 env
参数中显式传递候选源码路径、配套原生库及 Python 环境。没有引入全局 pip 安装、
sudo 保留全部环境或更改服务注册策略。公开接口、数据库与分析行为保持不变。

回归先复现 doctor 命令缺失发布环境，再验证含备份与 --no-backup 两种路径。Windows
验证覆盖命令装配、失败回退和启动流程；不代表已经在现场 Linux 执行 sudo。

现场拉取修复后，从原部署项目目录重新执行原来的 update 命令，保留原有参数。
失败候选目录和原服务注册由既有流程保留；不要通过全局安装 perfsage 绕过发布身份。
完成以 Updated 与健康检查通过为准。回退使用 git revert 本提交；回退后 doctor
仍存在原先的环境缺失问题。
