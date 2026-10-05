# vnext 共享交互帧匹配实现

vnext 通过 `src/perfsage/vnext/legacy_frame_matching.py` 将观测转换后委托 `InteractionFrameMatcher`，匹配规则不复制到入口中。下文说明共享算法及其独立测试，不要求新接入实现旧用例 Provider。正式输入以 [vnext 使用说明](perfsage-vnext-usage.md)中的指标和事件契约为准。

## 数据输入

直接入口为 `InteractionFrameMatcher().align_operations(target_frames, baseline_frames, target_events, baseline_events)`。
四个输入都支持 DataFrame 或 list[dict]；无需内部计算事件序号、距离或相似度。
以下是共享匹配器独立调用的数据示例，不是 vnext 新增的 Provider 接口要求：

```python
load_interaction_events(*, side, app_name, test_scene_name, test_scene_trial_id) -> pandas.DataFrame
```

此函数由数据提供方实现；side 为 target 或 baseline，绑定本次比较的数据集。返回该用例该次执行各操作的事件，PerfSage按操作分组。不要把本接口接到旧生产路径，先独立核对真实数据。

公共归属字段：app_name、test_scene_name、test_scene_trial_id、operation_ordinal。
操作顺序用于跨版本对应，不用两侧不同的操作实例ID。

帧字段：trace_path_id、function_name、kernel_time（微秒）、process_name；可沿用 function_cost（毫秒）、调度状态和 is_display。
必须提供普通帧在内的全量帧基础数据，才能计算事件后的间隔帧数，不能只传丢帧。

事件字段：timestamp（微秒）、thread_name、status，以及类型字段。
当前支持 status=click/swipe，或 status=input 且 type=click/swipe。
实际取值尚待用户确认，未知类型不猜测；中文或其他类型值通过显式映射扩展。
事件应为已经合并的交互记录，不能把滑动的每条原始input都算成一次滑动。

## 规则

- 同应用、同用例、同trial、同操作才参与匹配。
- 帧 process_name 精确匹配事件 thread_name，不做模糊名称匹配。
- 点击/滑动在每操作、每关联线程范围内分别计数；最近事件必须严格早于帧开始。
- 双方都有锚点时，类型/序号不同禁止配对，即便已有匹配先验指向该帧。
- 两侧都小于200ms时，按间隔帧数比较；事件后第一帧记0，计入中间所有帧。
- 其余双方不超过1s的候选按时间距离比较。跨200ms边界比较时间，是首版明确选择，不声称复刻内部算法。
- 任一侧超过1s不给交互加分；已有类型/序号约束仍有效。
- 缺少process_name或锚点时不构造事件对应关系，仅保留其他匹配证据，并打印统计日志。
- 同线程同操作事件时间戳重复时无法确认顺序，该组禁用事件加分并记录歧义。
- 相似度为工程启发式：近距离1/(1+帧差)，远距离max(0,1-时间差/1秒)，交互贡献最多4分；不是概率，参数需黄金样本调优。
- 复用带状单调序列对齐保证一对一和顺序，不是每帧独立贪心挑最高分。带宽可能限制极端插帧场景的覆盖率，后续真实数据评测再调整。
- 耗时和调度状态只作弱证据，不能因劣化就偏向匹配另一个耗时相近但语义不同的帧。

## 运行与验收

```bash
python scripts/run_interaction_matching.py
python scripts/run_interaction_matching.py --input real_batch.json --output outputs/real_matching.json
python -m pytest tests/test_interaction_alignment.py tests/test_frame_alignment.py -q
```

JSON 包含 target/baseline，每侧有 frames/events 两个记录数组。数据库接口正式使用时直接传 DataFrame，不要求导出涉密JSON。
正式 vnext 运行不需要构造 `ActiveDiagnosisOrchestrator`；独立脚本只用于算法调试。
模拟用例生成的是原始帧和事件，结果经真实匹配产生；不能用模拟通过替代内部实际准确率验收。
必须核对错误线程排除、点击滑动独立计数、trial/操作隔离、200ms/1s边界、无锚点与未匹配帧保留。
