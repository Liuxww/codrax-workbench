# PerfSage

PerfSage 是面向大型 Android 系统代码仓的轻量性能方案专家。第一版以单个 `IssueCard` 为工作单元，使用确定性规则检查证据、按需构建局部代码上下文，再调用内网 Qwen 生成候选优化方案。

## v0.1 范围

- 支持启动/主线程阻塞、Binder、锁与线程池、重复计算/缓存/I/O 场景。
- 输出性能因果链、最多三个候选方案、风险、待确认项和验证计划。
- 所有重要结论要求关联证据；证据不足时返回 `NEED_MORE_EVIDENCE`。
- 核心 CLI 只依赖 Python 标准库，兼容 Python 3.8。
- 提供 OpenAI-compatible Qwen HTTP 适配器和离线 mock 模型。

完整架构见 `docs/architecture-v0.1.md`。

## 快速运行

无需安装：

```powershell
$env:PYTHONPATH='src'
python -m perfsage.cli analyze examples/issue_card.json --mock --pretty
python -m unittest discover -s tests -v
```

接入 OpenAI-compatible 的内网 Qwen：

```powershell
$env:PERFSAGE_MODEL_ENDPOINT='http://qwen.internal/v1/chat/completions'
$env:PERFSAGE_MODEL_NAME='qwen'
$env:PERFSAGE_MODEL_API_KEY='optional-key'
$env:PYTHONPATH='src'
python -m perfsage.cli analyze examples/issue_card.json --pretty
```

## 接入点

生产接入主要替换两个边界：

1. 实现 `perfsage.tools.ToolProvider`，连接代码搜索、调用图、配置和历史案例服务。
2. 如内部模型协议不是 OpenAI-compatible，实现 `perfsage.model.ModelClient`。

Agent 不直接读取整个仓库；默认只围绕最多 5 个代码锚点构建局部上下文，并限制源码与调用关系查询数量。

