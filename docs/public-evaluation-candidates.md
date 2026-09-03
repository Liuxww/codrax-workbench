# PerfSage 公开评测候选集 v1

候选数据位于 `evaluation/public_candidates_v1.json`。14条候选已经全部入选正式评测集 `evaluation/golden_v1.json`，但候选文件仍作为公开事实与字段投影的来源保留。

## 数据边界

- `public_facts` 和 `reported_outcome` 来自条目中的公开来源。
- `synthetic_frame_projection` 只使用内部当前已经定义的 DataFrame 列和 `cause_context_json_N` 子字段，不是原文 Trace 数据。
- 当前候选集不要求新增列；正式转换时补齐现有的根因、证据、来源和业务层级列即可。
- `oracle.must_include` 是根据公开材料整理的验收要点；它检查建议方向与风险意识，不要求逐字匹配。
- 历史案例的收益只校验模型是否会误用，绝不作为当前设备的仿真收益。

## 建议优先审核的候选

| ID | 场景 | 主要能力 | 建议 |
|---|---|---|---|
| PUB-EVAL-001 | Launcher MessageQueue锁竞争 | 锁竞争、完整优先级翻转链、架构重构 | 优先保留 |
| PUB-EVAL-002 | SystemUI线程池队列锁 | 多持锁者/唤醒链理解 | 优先保留 |
| PUB-EVAL-003 | Binder优先级继承 | 系统机制与精确配置边界 | 优先保留 |
| PUB-EVAL-004 | 启动动画争抢CPU | 以存代算/延后/静态替代 | 优先保留 |
| PUB-EVAL-005 | OpenDexFiles与JIT | Profile与构建配置 | 优先保留 |
| PUB-EVAL-006 | Chrome输入关键路径 | 跨进程整体重构 | 优先保留 |
| PUB-EVAL-007 | 多余IPC线程跳转 | 唤醒链与跨线程架构 | 优先保留 |
| PUB-EVAL-008 | 启动同步网络 | 缓存、异步与依赖判定 | 可选，偏应用侧 |
| PUB-EVAL-009 | 分配热点与GC | 信息较少时的通用但具体建议 | 可选 |
| PUB-EVAL-010 | RecyclerView全量刷新 | 明确API级修复 | 可选，偏应用侧 |
| PUB-EVAL-011 | GPU旋转合成 | SurfaceFlinger/GPU协同 | 优先保留 |
| PUB-EVAL-012 | Profile过大反例 | 全局平衡与负收益识别 | 延后，当前字段只能弱表达 |
| PUB-EVAL-013 | GPU信息不足 | 正确降级而非编造 | 优先保留 |
| PUB-EVAL-014 | Binder语义不足 | 条件建议与安全拒答 | 优先保留 |

## 人工选择方法

对每条候选填写一个决定：

- `keep`：进入正式评测集；
- `revise`：方向有价值，但合成字段或验收点要修改；
- `drop`：与内部问题分布差异过大；
- `later`：当前数据无法提供，保留到后续。

首版正式评测集建议控制在 8 到 10 条，其中至少包含：

1. 两条锁或优先级翻转；
2. 一条同步Binder；
3. 一条JIT；
4. 一条CPU竞争；
5. 一条GPU；
6. 一条需要整体架构重构的案例；
7. 一条证据不足、模型必须降级的案例；
8. 一条存在明显副作用或反例的案例。

## 构建和运行

重新生成正式集：

```powershell
python scripts\build_public_evaluation.py
```

先运行一条烟测：

```powershell
python scripts\run_public_evaluation.py --case PUB-EVAL-001
```

运行全部14条：

```powershell
python scripts\run_public_evaluation.py
```

默认结果写入 `outputs/public_evaluation_v1.json`。运行器只把每条 `input` 发送给模型；`oracle`、公开来源和历史收益留在评测端，不进入提示词，避免答案泄漏。每个案例独立调用一次，避免版本级最多12个候选、最多5个建议的限制影响覆盖率。
