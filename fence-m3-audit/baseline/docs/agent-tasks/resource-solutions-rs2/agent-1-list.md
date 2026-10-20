# Agent 1：列表更新机制与差量方案

你是RS2 Agent 1，直接完成本任务，不再启动其他Agent。
项目：`F:\Pythonproject\PerfSage`。

先读AGENTS.md，docs/architecture-v1的README.md、contracts.md、migration.md，以及
本目录README.md、contracts.md和docs/native-resource-solutions.md。遵循SOLID和共同约束。

## 目标和现有边界

现有rv_incremental只支持相同数量、唯一item身份/相同顺序、一个连续局部内容变化区间。
一级已有android_rv_bind/create，但FullInvalidate也可能是首次布局；点位本身没有Adapter
身份、新旧数据、绑定内容或观察者副作用。先解释原因，再推进二级，不能先写通知模板。

## 按优先级实现

1. 固定公开AndroidX源码，追清数据发布/Adapter观察者→AdapterHelper→更新消费→
   布局/复用→create/bind。逐个核对Trace名字、发射条件、是否只包主线程、是否完整
   包含业务工作、父子/重复调用如何计量。区分首次布局、全量失效、内容更新、结构更新。
2. 核对当前共有一级机制能解释哪些情况，尤其RV create/bind之外的inflate和泛化负载，
   以及RT角色限制。提出必要的共享规则增量，写handoff，交Agent 4接入；不另维护根因表。
3. 优先补相同顺序的多段局部内容变化：C++计算精确区间，不把分散更新扩大为一个大区间；
   复用完整绑定语义，区分payload可丢弃/合并和完整绑定，验证发布顺序及观察者副作用。
4. 再补有充分身份/不可变快照时的插删移动方案。研究DiffUtil/ListAdapter/AsyncListDiffer
   的旧新位置、提交代次和回调语义；输出真实调用点可审阅的代码变换。没有足够数据
   就保留一级，不能凭同名绑定点位猜item变化或盲目搬后台。

不要求实现Compose/Lazy全体系；可以核对共用边界并列为剩余项，不扩大为新框架。
公开源码解释不了本次业务变化时，明确需要什么采集/源码事实及其最小获取办法。

## 文件与协作

独占native/unit_list_solution.h/.cpp、tests/test_native_list_solution_rs2.py及需要的同前缀
C++测试；本目录research-1.md、handoff-1.md。先确认新文件不存在或已经由Agent 4交出。
按contracts.md的prepare_list_change签名实现；复用集成负责人提取的窄辅助函数。

Agent 4先将现有list_change移动到此模块，原入口委托。你不覆盖这一步已有实现，不
复制一份独立演进；开始时可先完成研究和测试设计。公共规则、构建、源码验证器和UML
不要直接改，将所需函数/字段/验证规则写到handoff-1.md。

## 测试与交付

实现全部完成后交集成负责人集中验证。自己的新测试覆盖：普通帧/Fence/启动、首次
布局、局部/多段/全量/零变化、插删移动、重复/不稳定身份、旧列表被修改、过期提交、
payload/观察者副作用、绑定工作不在失效子树、碎片调用并集及贡献不足、取消。

不能降低既有门槛，不把RT只有function_load改成“方案已具备”；只有共享一级机制
新增且证据充分后，才新增对应正例。保留原首根因和统计，新增解释另列。

交付：源码commit/文件/符号/点位发射行，一级机制链和反例；实际变换与正确性条件；
修改文件/接口、共享接入要求、未运行测试和未知/未完成项。没有生产接线和集中验收
前不宣称端到端完成。实在解决不了的证据/实现问题写清交接，不制造模板代替。
