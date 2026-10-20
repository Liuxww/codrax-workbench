# G02-PLATFORM-R2：平台验收用例局部返修

先完整读本目录README。本任务只修平台/窗口/启动验收代码，不改产品投影或根因规则。
内部A13已no_changes停写；不要重做版本组或原R13附件审查。

## 固定输入

- `outputs/external-cooperation/G02-PLATFORM-CASES/delivery.json`：
  `ff8dbbabfa32f5f2db011b3553727dba7a0b39476672ef4d87cacb38c8f73423`。
- 独审 `outputs/sprint-20261018-a16/external-cases-review/delivery.json`：
  `d03ee993243eafe0541d032d6fc1031acf8a7d5acbf1d0c839b5b7a679e0b4f1`；读review.md/json的PLATFORM部分。
- 实际旧代码/输入 `tests/g02_external_platform/`，全只读；原24场景、15harness、5入口和19待原生项保留。
- A13停写输入同VERSION-R2任务书的partial-handoff，不包含已批准binding或实施代码。

## 独占边界

只写 `outputs/external-cooperation/G02-PLATFORM-R2/` 及
`docs/agent-tasks/sprint-20261018/A16-PLATFORM-R2-handoff.md`。
staged仅必要的 `tests/g02_external_platform/` 镜像/精确patch；原作者目录/freeze/产品全不改。
不写版本组、公共conftest、公共绑定实现，不增加响应慢场景。

## 实施要求

1. 修PLATFORM-R1：native_unit.execute返回完整结果封套，当前run_native_trace/mode_result却将其
   当analysis，多个正式validator会在到达目标行为前拒绝。按实际返回合同解包，保留原封套身份、
   收据/analysis一致性检查；禁止对任意dict静默当analysis，也不能绕validator使测试继续。
2. 修R2：Fence view缺present_fence_gap的三个预期字段、某边界将6203整数与bool混比、focus view缺
   resolution_statuses。逐项从原始合成输入和正式权威字段核取，保留半开边界及未知语义；
   不删断言，不在view内推根因、制造字段/正常状态或改产品来迎合测试。
   若某字段是原用例误命名/错误取层，明确给合同及旧新映射；真缺产品能力另列，不谎称修好。
3. 修R3的本地部分：列全实际调用的Python装配/报告源、原生源及版本，保留来源变更拒绝。
   公共新候选binding由领航/A01提供，不发明批准标志/跳过开关；无真实绑定时19项原生仍未运行。
4. AOSP/guest/OH同Trace、概览/应用/帧人口、计数不依赖根因、Fence长帧/多短帧、postAndWait责任、
   多次OH启动及缺事实场景继续独立。原始Trace与直接事实注入分别标记，不把后者算解析器验收。

## 检查与交付

运行不会触发native的15harness/5入口及新增封套/字段取值/错误封套反例，所有temp/output落自己目录。
必须实际经过原正式请求验证/装配函数，不能只做文本匹配。保留旧环境失败，未跑项明确。
新候选19项native/保存/报告投影仍prepared_not_run，不能以组装了请求算通过。
交实际调用/版本/旧新hash/精确patch、字段映射与未解决产品接口、可复验命令。
只修本地接线并保留独立期望，不重生冻结业务输出。按公共协议密封并停写，由原独审者复验。
