# 内部 Agent 当前适配入口

## 已完成接入后的并发提速检查

如果本次任务是检查最新批量查询、多进程与 Trace 并发兼容性，先执行 [并发兼容性检查提示词](docs/internal-provider-performance-check-prompt.md)。这是对已适配接口的增量检查，不重新跑下方 V1～V4 全套适配；需要改动的接口仍逐项与用户确认，真实对账通过前不得扩大运行范围。

## 首次接入：只执行 Provider v2 适配

1. 阅读 [Provider v2 分阶段接入与验收](docs/internal-provider-v2-onboarding.md)。
2. 字段、单位和返回结构以 [Provider v2 接口契约](docs/provider-contract-v2-draft.md) 为准；唤醒树样例见 [完整树结构](examples/provider_wakeup_forest_example.json)。
3. 唯一正式入口为 `scripts/run_live_case_analysis.py`，适配模块提供零参数工厂 `create_provider()`。需要只分析一个用例时追加 `--test-case-name "用例名称"`，按 `test_case_name` 精确匹配；省略时保留全部用例，未命中时报错，不回退全量。
4. 按 V1 → V4 验收，但每次只适配一个接口：先定位真实实现，与用户确认调用方式和字段来源，再编码和真实数据验证。用户确认完成后才能进入下一个接口。
5. 禁止修改 PerfSage 源码、契约、测试、阈值或构造数据绕过验收；来源不明必须询问用户，提取失败不得返回空数据冒充成功。

新入口不要求实现旧的两个 Provider 工厂，不重做 `perfsage_context`，第一版不接 Codrax。旧生产流程保持不变。
格式测试通过不代表真实数据验收通过，也不代表根因或优化收益准确。

## 部署与配置

PerfSage 与既有工程平级放置；模板和静态资源留在 PerfSage，不复制第二份。
模型/API Key、源码路径、索引、缓存等 PerfSage 配置由项目自身管理，不要求适配工程保存并转传第二份。
数据范围由适配 Provider 读取内部配置确定，不作为 PerfSage 的版本、日期、设备参数传入。
可选用例筛选由 PerfSage 入口完成：仍枚举应用和操作全目录，然后只加载所选用例的帧及后续数据，保留该用例全部执行和目标/基线数据。不改 Provider 签名，内部无需新增适配。
运行命令、阶段选择、历史回查和日志排障均在上述分阶段接入文档中。

## 既有生产链路维护（仅在用户明确要求时读取）

以下材料保留是为了维护已部署功能，不是本轮任务，不得据此追加或重跑适配：

| 维护内容 | 文档 |
| --- | --- |
| 既有逐帧数据与报告调用 | [R1](docs/internal-r1-adaptation.md)、[报告入口](docs/internal-report-entry-adaptation.md) |
| 操作批次数据与旧 Provider | [操作数据接入](docs/internal-operation-pattern-mining-adaptation.md) |
| 旧跨帧树事实 Provider | [跨帧接入](docs/internal-progressive-cross-frame-adaptation.md) |
| 已有主动分析与分阶段报告 | [主动分析](docs/internal-active-diagnosis-adaptation.md)、[分阶段报告](docs/internal-staged-active-report-adaptation.md) |
| 校验失败隔离与局部补交 | [报告恢复](docs/internal-report-recovery-adaptation.md) |

旧 I 阶段任务、旧黑盒阶段验收、旧完整集成提示词和被替代的事实接口草案已清理。
需要追溯旧设计时查看 Git 历史，不从旧提交复制接口要求用于当前接入。
