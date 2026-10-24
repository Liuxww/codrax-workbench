# 全局解释中间结果外排：2026-10-24

后续完整 findings 与 Candidate 已接入外排，最新实现及实际原生验证见 [完整 findings 外排](native-full-findings-20261024.md)。下文是前一阶段的实现与验收记录，其中“仍驻留/下一步”的描述保留历史范围。

本次接入 C++ 正式归约调用链，减少完整 findings 与 common/work/audit 三组解释中间结果的驻留重叠。**完整 findings 和 supplementary Candidate 缓存仍驻留；不是整个全局归约有界内存完成，也不是 4000 份容量验收。**

## 复用方案

参考 [DuckDB 内存管理](https://duckdb.org/2024/07/09/memory-management) 的流式执行与必要时落盘，以及 [Arrow C++ IPC](https://arrow.apache.org/docs/dev/cpp/ipc.html) 的分批读取边界。本次无需关系查询或列式计算，已有 `ReductionRowMap` 提供私有临时文件、键索引、单行读取和 RAII 关闭，因此直接复用，而未新增 DuckDB/Arrow 部署依赖。缺口是既有解释生产者只能返回完整人口，补窄的同步输出 sink 即可。

`supplementary_frame_explanations_to` 和 `frame_work_explanations_to` 按完成行转移所有权；原返回对象/字典的 API 通过同一实现收集，避免维护两套业务规则。有运行工作目录的归约将 common/work/audit 写入现有行存储，每次只读当前 ID 的结果；没有工作目录的原入口保留内存存储。不是失败后静默回退，文件或编码失败直接中止。

完整人口的 recurrence、baseline 关联、正常帧 phase reference 仍先统一计算。重复 observation ID 沿用原字典的最后一次写入；跳过某项不隐式清除先前已生成值。首因、附加解释顺序、统计、预算、缓存版本与最终 JSON 结构不变。

行存储写入复用已有 64 KiB JSON 编码器，取消整行 JSON 字符串副本；读写共用显式 64 位 append offset，避免 Windows `fseek` 的 32 位边界。写入完成前不提交键；异常后旧键仍可读，后续写入覆盖未提交尾部。取消、异常、成功退出均由现有 OS 临时文件生命周期清理，不改公共回执。

新增 `explanation_common`、`explanation_work`、`explanation_merge` 观测阶段，均沿用现有进度及取消接口。

## 验证和未完成项

产物统一在 `G:/codrax_test/outputs/global-reduce-20261024/explanation-spill/`。新增真实 C++ 断言覆盖 sink 与收集接口完整相等、跨帧/基线/重复 ID、磁盘与内存发布相等、多块 Unicode 和大整数、读后追加、替换、失败写入后旧键保留、继续写入、clear 后复用及取消。归约回归补三个解释阶段的取消/清理/恢复断言。

语法检查、聚焦原生行为和完整构建的结果分别记录，不以语法或 Python 检查冒充原生验收。完整当前源码副本已固定在 G 盘后台构建，与继续编辑的工作树隔离；本轮不等待完整构建，不部署、不重启。后续必须完成新库正式归约、保存报告等价性及内存/耗时对照，再给服务器容量结论。

本轮已完成的检查：

- `syntax.json`：4 个本轮修改的生产翻译单元和 2 个 C++ 测试，Clang `-Wall -Wextra -Werror` 语法检查全部通过。
- `focused/results-final.json`：两个真实 C++ 专项程序通过。使用构建前已校验的 81 个原生对象，替换 5 个涉及本轮解释/存储及流编码的生产对象，再重新编译、链接最新测试；这验证本轮实际 C++ 函数，不代表最新整库/安装态验收。
- `static.xml`：20 项架构契约通过；04 内核图由权威模型重新导出，模型验证通过。
- 首次行存储用例异常退出的原因是测试把 `IdentityInteger` 放在普通数值字段，触发既有解析契约；已改为正确的 `file_identity.inode`，未改解析规则。首次失败保存在 `focused/results.json`，修复后结果另存。
- 后台整库构建包含已有 smoke tests，尚未作为通过项。生产源码副本不再变化；测试字段修正及额外取消断言在 smoke 编译前同步，并在 `test-snapshot-correction.json` 记录前后哈希。

下一处主要驻留边界仍是 compose 阶段完整 finding 证据和 Candidate 缓存。要继续外排，必须给 grouping、应用资源汇总、基线解释和最终序列化接入共同的按行读取契约；不能删字段、逐条独立求解或在发送前重新整体加载。

## 发布与回退

沿用既有原生源码身份与发布门禁，配套 Python/原生库部署；不修改数据库、已保存结果或冻结输入。回退只撤销本轮 sink/行存储接入并恢复配套原生库，不能 reset 共享工作树或覆盖其他未提交修改。增加磁盘 I/O 的代价尚需实测，不能承诺速度提升。
