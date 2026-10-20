# A16：A01-BATCH-PREP-REV3 定点复核

## 输入与范围

只复核此前独审 `8bc789d2fbdaee5ba9d592e19928ae763e037fd5966ba4674a34221f7b947218`
指出的 REV2-R1：8193 个合法嵌入单元测试缺 population schema。
REV2 审查与 revise 历史原样保留，不重审其240项机械检查或37个C++/Python目标。

REV3 delivery 固定 SHA256：
`d1752627ddc164c43435237ac9dd6050307cc548d35a21b9a79e2215637767a8`。
唯一 override 为 `tests/test_native_startup_host_replay_a01.py`：

- 前像 `4c8de433b51468c93afda13e50f4221ef70b3c45366f08e5576638188797143d`。
- 后像 `d6f8d2c6791a8df39b0c2278610e83c09e5453abe5b6402e48ff6ed4498d8f3c`。
- 作者停写文件 `3cc5e032ca1464efd02589f4773e087176e524b7471b7e87a15dde32bf89fedc`
  实际绑定本次 delivery 和作者 handoff，status=stopped。

## 裁决：accepted_staged；R1关闭，原生未跑

唯一变化是 population payload 构造增加正式生产者已有的
`schema="native-analysis-unit-population-receipt/1"`、`analysis_status="partial"`、
`complete=False`。缺 depth/work 仍保持缺失，没有生成正常/已检查证据。
REV3 可以作为不可变 REV2 的一项替换进入后续统一构建；不是产品或原生通过声明。

## 独立执行与检查

独占 `check_fixture.py` 实际运行 exit 0，生成 `fixture-check.json`。

1. 原 REV2 delivery 的 **121项产物逐一物理摘要未变**；REV3 的6项产物、唯一
   override前后像、作者 delivery/handoff 停写双绑定均一致。
2. 独立比较 AST：其它顶层定义完全相同；目标函数的原3条断言、实际
   `native_unit.reduce(...)` 调用和 frozen_input 完全相同；循环只改 payload 初始值。
3. 仅执行作者的 `refs=[]` 和8193次构造循环这两条 AST，不导入测试模块、不调用
   native_unit、不执行测试断言或模拟 reducer。实际得到8193份 receipt、8193个不同短身份、
   仅首份带R13记录、全部 population schema/status/complete 正确，source_identities=[]，
   无伪造的 depth/work 摘要。
4. 沿固定 REV2 正式源码核准入：嵌入入口是原 focused native fixture 支持形式，
   不伪造 file path/hash/implementation/manifest 来源授权。unit-0…unit-8192 和 fingerprint
   非空且不冲突；startup kind 一致；空 source 列表不触发跨单元 source 复用冲突。
   原 `population receipt payload has an unsupported schema` 分支现在满足。
   其余历史/计划/操作/scope 字段均未提供，不触发对应条件校验；未绕过验证。
5. 主循环不因8192附件上限退出，seen最终计数仍完整。预扫描未验证占位随后按原主循环
   填实；原 payload schema 拒绝顺序和正式源校验不改。8192仅限制 WorkEvidence 引用表，
   超出设 limited。U02在缺 depth/work 和 limited 时 complete=false、counts=null，原3条
   断言继续验证8193与未知；无manifest沿原 reduction返回，不冒充生产文件引用验收。

上述第4/5项是正式源码的控制流检查，尚非实际原生返回值证据。原生构建、DLL加载、
原5 C ABI/14 typed及新增8 C ABI/实际TU grant探针、资源/取消/保存端到端仍为
prepared_not_run，由A00统一安排新候选及独立验收。原REV2对这些项目的限制全部保留。

## 交接与停写

本次只写 `outputs/sprint-20261018-a16/batch-rev3-review/` 及本文；无产品、作者、台账、
冻结基线修改。path→SHA256 manifest密封，reviewer writer-status绑定delivery/本文/manifest
后停写，不自动派发后续任务，不把其它外部任务纳入本次复核。
