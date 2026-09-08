# Android 机制与干预知识包

PerfSage 不以 AOSP 文件名或根因类别直接生成修改建议。运行时先使用已确认的根因与事实选择 Android 机制，再选择与该机制匹配的干预卡：`modify` 表示事实已足以支持具体改动；`inspect` 表示对象或语义仍不唯一，输出明确的核查对象与命中后的分流改法；`abstain` 表示当前是正常机制，不能包装为性能优化点。

知识包位于 `src/perfsage/knowledge/android16_interventions.json`，契约为 `contracts/android-intervention-card.schema.json`。每张卡都必须包含：根因类别、机制标识、硬事实门槛、可选的区分性证据、输出模式、正向动作和风险。硬事实不满足时卡不参与选择；存在区分性证据的卡在该证据缺失时也不会被选择。反证或正常机制优先于弱关键词累计。

Android 16 机制地图仍由 `android16_aosp_mechanisms.json` 和 `android16_aosp_expansion.json` 提供。它们记录上游调用边、控制点与证据边界；AOSP 仅是机制依据，除非 Trace 与可访问源码共同证明责任位置，否则不能把它写成产品修改点。

当前首批卡覆盖 Measure/BufferQueue、IO 读写语义、同步 Binder、sleep/条件等待、Shader 编译、JIT Profile 与显式 GC。它们不是分类全集：新增卡前应先补齐一个真实机制的支持证据、反证和副作用。

## 发布与验收

新增或调整卡必须至少通过以下成组测试：

1. 支持证据充分时选择具体改动；
2. 删除关键证据后降为核查或不选择；
3. 加入正常机制/反证后不输出伪优化；
4. 同一根因类别、不同机制时选择不同动作；
5. 输出动作不含禁止语、生成约束或虚构对象。

`tests/test_mechanism_interventions.py` 固化了首批回归用例。实际设备收益仍需单独验证；知识卡只保证建议的机制选择可追溯、可审查。
