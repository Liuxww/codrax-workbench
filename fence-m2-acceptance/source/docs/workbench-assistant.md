# 悬浮操作助手

右下角“Codrax 助手”支持展开、收起和 Escape。自然语言请求通过登录会话与 CSRF 校验后的 `POST /api/workbench/v1/assistant/plan` 提交，消息上限 256 字符。对话只在当前页面内存保存，退出登录清除；不保存私人对话到历史报告。

助手优先使用服务启动配置文件 `deployment.json` 的 `assistant_model`；未设置该项时兼容旧版本当前分析 profile 的 `config.llm`。文件中显式设置 enabled=false 时只使用内置指令，不回退到 profile 模型。助手不运行 Codrax Trace CLI 来伪装通用对话。服务端复用已有模型配置校验；密钥直接写配置文件，不返回浏览器。不自动读取 Trace 正文或私人配置。模型接收当前输入、最多6条成功对话、限定的工作台公开元数据和动作契约，最多两个并发请求。timeout_seconds允许1至120秒，实际使用配置值；回复最多64 KiB、1024输出token，不自动跨端点重试。

在已有部署文件中添加以下字段，保留其 allowed_hosts、allowed_origins 等访问设置：

```json
{"assistant_model":{"enabled":true,"timeout_seconds":60,"endpoints":[{"id":"internal","url":"http://MODEL-HOST/v1/chat/completions","model":"MODEL-NAME","api_key":"替换为实际密钥，无鉴权时留空字符串"}]}}
```

接口为 HTTP 或 HTTPS 的 OpenAI Chat Completions 兼容接口，密钥直接放在上述配置文件。助手模型与 Trace 执行器分别登记。未登记对话模型时，页面明确提示并使用有限的内置导航指令，不宣称模型已经理解。普通对话输出 `action=chat` 与纯文本 `reply`；操作输出既有结构化动作，不能用聊天回复替代执行结果。

无需 add-profile，也不写数据库。Linux 服务通过 --deployment 指定项目内 runtime/config/deployment.json；修改后重启服务。enabled=true时只允许一个端点，校验字段与超时，不合法时启动失败。未配置assistant_model的旧部署文件继续可用。模板deploy/workbench-linux/deployment-assistant.example.json默认关闭，内网只合入assistant_model字段，保留实际IP访问配置。

本机使用模板的启动示例：

```powershell
.\outputs\workbench-local\venv\Scripts\perfsage-workbench.exe --workspace outputs/workbench-local/service serve --port 8765 --deployment deploy/workbench-linux/deployment-assistant.example.json
```

先处理活动任务并停止已有服务，避免同一工作区调度锁冲突。密钥只写部署配置文件，不需要环境变量；不把密钥放入浏览器。部署配置不影响 Trace 分析的 profile、预算或已有任务请求。Linux 配置位于项目 `runtime/config/deployment.json`；以启动参数指定的文件为准。

动作限定为查询任务及状态筛选、查看指定完整 job ID、Agent 状态、上传/共享目录/版本入口、新建分析入口、取消/恢复/重新分析建议及帮助。模型不执行动作，只返回结构化意图。没有明确完整 job ID 不提供任务变更按钮；完整 ID 必须出现在用户输入中。程序拒绝未知动作、代码、URL、额外字段、无效状态与过长查询。任务操作读取真实任务的 `allowed_actions`，展示对应按钮；点击后仍走既有任务 API 的状态校验、审计和幂等键。新分析只打开表单，数据、范围、历史选择及提交由用户完成；报告只展示已有下载入口，不自动打开报告。内置指令不会提供任务变更按钮，服务失败不默默代替模型作决策。

默认参考速度为 1.0 次/分钟，仅在缺少有效测量时展示并标记“默认参考”。实测 0 保留为 0；读取状态失败仍标记状态未知。默认值不进入服务端指标、影响统计或预计完成时间。助手模型请求不计入 Trace 分析速度。

验证命令：

```powershell
.\outputs\workbench-local\venv\Scripts\python.exe -m pytest tests/test_workbench_assistant.py tests/test_workbench_web.py tests/test_workbench_app.py -q --junitxml=outputs/workbench-local/assistant-final.xml
```

2026-10-08：49 passed。覆盖模型结构校验、明确目标、模型缺失与失败、消息预算、HTTP 会话/CSRF、规划不创建任务、实际前端查询路径、修改任务仅展示按钮，以及默认值与实测 0 区别。首次回归 46 passed/2 failed：静态断言受代码形式改变影响，旧速度预期与新需求不同；Node 输出使用系统 GBK 时错误读取中文。保留 assistant-regression.xml，代码保持原有动作读取形式，按明确需求修正非冻结 UI 行为预期并指定 UTF-8。中间追加测试在槽位重复检查前替换模拟路由导致 48 passed/1 failed，调整测试顺序后最终通过；保留 assistant-followup.xml。未修改冻结分析基线。

源码、安装态资源与 wheel 已同步，本地无活动任务时重启服务。浏览器实际输入“查看失败的任务”返回 1 条历史失败任务，未启动分析；截图 `outputs/workbench-local/assistant-query.png`。悬浮框与参考速度截图 `outputs/workbench-local/assistant-floating.png`。构建日志 `assistant-build.log`；Linux HTTP ZIP SHA256=779303d1cf7eb8ce9247037eb9d6fb83af5395a44e1dc9bce0a4b0bd1cdc1773。真实模型行为、公司 Linux 部署仍待实际环境验收。
