# G02-R12-WAIT-HOST-R2 独立复验交接

结论：**3 accepted / 3 revise / 2 needs_evidence；不可正式合入**。本次只有独立验证，模块修复仍交原 DeepSeek 作者。原 WAIT-HOST 独审和所有作者封版未修改。

## 固定输入与实际检查

- 作者 R2 delivery：`75fdc1dec4e005053c8e9a3f529bb39103bee99a028b46b845b00daa497a853a`；handoff：`c8d6fddac7fafd450ef37449abc54c48bf53504ebfce95e61ed183fb338b8b8b`；35清单文件及 stopped 双绑定重新实核通过，结束时仍匹配。
- 读取 AGENTS、R2 任务及 A00 interface-review；原独审 `8adbd8f9…` 的3项已通过边界保持，没有把旧完整范围或作者自测视为新库通过。
- 新后像私有 TU 实际 `clang++ -std=c++17 -O3 -Wall -Wextra -Werror` 编译执行；编译器 SHA `6692256b824551ab2cae62d4b8351b2357ec79fe5ddd6129b5f6d95616140383`。命令/编译运行日志、24组最终观测在本独占目录。
- 13组原反例复验；11组新增接口/预算/截断/生命周期观测；512个独立 bad_alloc 窗口实际195次失败均 rollback、317次成功。5公共patch独立逐hunk回放，后像逐字节一致，正式前像当时全部相符。

## 已接受的增量

1. 原十万无命中输入现在最多检查4096条，heap0，实测3030us；原封存同输入的11040248B浪费已消除。100/1000/10000/长ID路径也0分配。输入构造不在计量内，不把它外推真实Trace吞吐。
2. 错owner不附加、原首因不变；foreign token/重复release、partial非因果、预取消、晚引用冲突rollback保持。global缺unit lineage标 unavailable，不拿global fingerprint冒充unit。
3. 精确生产公开重载、末尾附加块、归并包装、CABI boundary/exports、Value::json 序列化体都真实编译执行。空输出槽合法附加，旧无槽入口deny，Output保留ledger到文本销毁之后；2435字节真实序列化文本先释放，ledger后释放。

**接缝证明限制**：上项旧重计算、旧归并与parse_json是显式测试替身，因此只能证明这些真实包装/附加/输出体的局部行为，不能说产品CABI端到端、实际旧消费者授权、保存/恢复已通过。没有加载旧DLL或默认库。

## 必须由原作者返工

### R01 活owner被覆盖

`analysis_unit.cpp:854` 无条件 `wait_owner.reset()`；精确公开函数调用在旧计算抛错前就销毁原57108B retained owner。`unit_population.cpp:5634` 也将活unit owner替换成reduce owner。旧结果树/引用/文本可能尚在保持期，违反A00窄核准。两入口必须在执行前明确拒绝非空owner或实现已核准安全幂等，不能reset后重试。由原作者交精确补丁，A01统一合入。

### R02 工厂预付仍缺

`unit_render_wait_host.cpp:634/645` 先 make_unique；`248-252` 构造器先复制身份。满8MiB/256KiB的真实工厂仍产生2336B对象+624B长身份串，共2960B、4次堆分配，发生于任何工作集reserve之前。纯短SSO栈构造heap0不足以证明实际调用。工作集事后包含sizeof(host)不能追溯预付。需在分配host/身份之前通过现有共享预算预核并扣款，满额/缺许可路径0分配；不新增预算体系或抬额度。

### R03 容器截断伪装complete

`unit_render_wait_host.cpp:518-526/615-616` 只访问前64窗；独立65窗样例的首窗与65窗各有合法同类记录，实际attached1、尾窗未访问，仍capacity_limited=false、collection_complete=true。应沿既有两标志表达实际可选截断，尾窗保持未知；原人口/首因/范围不删改。也请原作者核各固定上限的同一语义。

## 接线、成本与等待项

- `execute_unit`原2参→impl无slot；新增3参unique_ptr输出槽→真实末尾project；ABI1 boundary走3参，Output字段先ledger后text；reduce wrapper走同owner策略。签名可沿A00核准复用，未要求新JSON授权。
- 5patch现前像 `67d9a54e…/ec3105b9…/e6ca08ac…/efe850f3…/2bbf857d…`；与O05/N01/JIT等公共边界只能由A01精确组合，不得覆盖整文件。
- 局部requested-heap与微秒结果见observations，非整个进程RSS/USS；未做4000份或真实业务性能验收。
- 未做全库/实际消费者→完整export→保存读回→reduce/resume→报告/安装态。先返工上述3项，再由A01新隔离候选和独立验证收口；作者自测/旧DLL/默认拒绝都不算完成。
- 首次新增CABI字符串检查误用`render_wait_chain_context`，实际JSON字段为`render_wait_chain`；原始false观测保留，后续纠正为正式字段并核text-before-host真实释放次序，不归咎产品。
- 当前独审已停写，不自行开发下一任务、不改产品/台账/冻结输出/权限/服务。

复现（仅独占目录；不启动服务）：

```powershell
runtime/venv/Scripts/python.exe outputs/external-cooperation/G02-R12-WAIT-HOST-R2-REVIEW/prepare.py
runtime/venv/Scripts/python.exe outputs/external-cooperation/G02-R12-WAIT-HOST-R2-REVIEW/run.py
runtime/venv/Scripts/python.exe outputs/external-cooperation/G02-R12-WAIT-HOST-R2-REVIEW/run_entry_r2.py
runtime/venv/Scripts/python.exe outputs/external-cooperation/G02-R12-WAIT-HOST-R2-REVIEW/check_patches.py
```
