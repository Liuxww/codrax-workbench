# 内部源码全量与增量研究

真实模型验收可运行`python3 scripts/verify_source_workspace_live.py --root /源码之外/全新验证目录`，复用当前项目`config/perfsage.local.json`模型配置。该脚本使用本地已缓存的Bionic和Ark镜像，选取三个完整真实文件构造隔离Git／repo布局，校验上游blob，实际调用模型验证暂停、恢复、重命名／正文增量及任务交付；不代表全上游仓覆盖。需要当前工程中对应outputs镜像存在，公开资料／Token和模型费用由操作者授权；不用于直接上线。首次实际验收23次调用、23份任务包、65004报告Token，源码与线上服务均未修改。

在项目根目录执行。源码支持普通Git工作区和带.repo的多仓工作区；需要本地Git及已安装PerfSage依赖的Python。不会同步或修改源码。

把配置放到源码目录之外，例如`/data/codrax-research/config.json`：

```json
{
  "source_root": "/data/system-source",
  "llm": {
    "endpoint": "https://内部模型服务/chat/completions",
    "model": "实际模型名",
    "api_key_env": "CODRAX_RESEARCH_API_KEY"
  }
}
```

密钥不写入配置，先在当前终端安全设置环境变量：

```bash
read -rsp '研究 API Key: ' CODRAX_RESEARCH_API_KEY
export CODRAX_RESEARCH_API_KEY
echo
python3 scripts/research_source_workspace.py --config /data/codrax-research/config.json
```

调用你部署使用的Python环境替代python3。endpoint需要完整`/chat/completions`地址；仅HTTP的内网服务需要额外显式`allow_http: true`。默认每日次数／Token不设上限，但单次请求和输出、超时仍受限，首次全量可能消耗大量Token。建议先加`--limit 4`确认服务和交付正常；退出码2表示还有未完成内容，不一定是错误。

下次运行同一命令续跑；首次基线未完成，即使HEAD更新也继续原commit。完成后下次指定自动研究Git差异。失败不会自动重试：排除原因后用`--retry-failed`明确授权新尝试，原失败和用量记录保留。模型、端点或源码版本变化不会自动抹掉失败。

默认产物在配置同级`research-state`，可用workspace和private_workspace覆盖，均应与外部程序发行目录、被研究源码分离：

- `evolution.sqlite`：组件版本、文件排除／失败、研究分片及任务路径。
- `source-proposals/`：经原文与行号核验的提案。
- `private/agent-tasks/`：交给内部代码Agent的任务包。
- `source-handoffs/`：代次总交接，含删除文件／组件及账本位置。
- `source-progress/`：持久进度收据。

把本次总交接文件和相关Agent任务包交给DeepSeek Agent，允许其读取对应固定源码，代码只写private_workspace。Agent需要核查提案因果、补足跨文件依赖、实现C++和测试，不能修改主程序或冻结答案；缺少主程序接口时提交接口需求。

全量覆盖源码与相关构建文本／文档，不包括构建产物、缓存、二进制和链接；具体策略见source_workspace.py的SOURCE_SUFFIXES和EXCLUDED_DIRS，排除项均入账。非UTF8和大于2MiB的选中文本会阻止完成，须补解码／分片支持，不能当作成功。未提交修改只报告存在及状态摘要，正文不研究；要研究须先由源码维护者提交。

提案通过源码门禁不等于机制因果成立。研究完成不等于Agent已实现，更不等于上线；私有在线SDK／loader尚未完成，不得把.so直接放进目录宣称生效。本脚本不部署、不审批、不重启控制台。
