# R12-IMAGE-IDENTITY-R2：原作者定点返修

请交原 DeepSeek 图像身份实现会话接续，不另开相同实现。模块内部设计由原作者完成。
只服务丢帧/应用启动，原首根因、顺序、统计、RS2/L2旧准入及全部冻结输出不变。
这是已完成独立原生反例后的返修，不是扩大研究或重做图像方案。

## 固定证据与写边界

- 原作者 `outputs/external-cooperation/R12-IMAGE-IDENTITY/delivery.json` SHA
  `37a05c8034df6d66deeec5d92d5d5fe9c85b0af77333f557c448a46f9b970dc9`，保留56项密封原字节。
- 独立裁决 `outputs/external-cooperation/G02-IMAGE-IDENTITY-REVIEW/review.json` SHA
  `0a13500d39886c64c2dec3f4f7a22875a32ad42fdf8119c588546697d2b843c6`；
  同目录 `review.md` SHA
  `dd9adb8fffc7a3aa35eee227646706af2911f18e832469e82f94d30c4e53e273`。
  完整独立交接 `docs/agent-tasks/sprint-20261018/A05-IMAGE-IDENTITY-review-handoff.md`。
  独立四个 O3/Werror 最小 TU 已实际运行，59通过/7失败，旧消费者24组原字段一致；
  不将作者原自测或“研究accepted”用作返修验收。

新独占 `outputs/external-cooperation/R12-IMAGE-IDENTITY/rev2/`，新独占交接
`docs/agent-tasks/sprint-20261018/A10-R12-IMAGE-IDENTITY-R2-handoff.md`。
以原固定后像为基底，只交本轮模块/测试 delta、公共接线精确 patch 与前后 SHA。
原sealed、独审目录、正式产品、公共头、RS2、ledger和架构全部只读。
新文件仍属原作者的 image identity 范围，不接 IO-UNION/WAIT-HOST/ART-JIT 等其他任务。

## 必须关闭的四项

1. **IMG-R1 完整链**：`identity.cpp:393–438` 过早置 bound。
   outer 未包围真实区间，或 measured 不是 JNI 直接孩子时不能声称完整阶段链。
   区分局部观测与完整绑定；缺事实保留未知；不得改变旧 L2 的 ready/reason 来掩盖附加证据错误。
2. **IMG-R2 歧义**：`identity.cpp:313–325/424–431` 重复投影只比部分字段。
   完整性冲突、outer同名异区间等不能任选一条。补相应身份/完整性字段和排列反例，
   明确 source-local/thread/lifecycle 前置来自何生产者，已有门复用而非重复决策。
3. **IMG-R3 成本/host**：独立热 bind 实测13次堆分配；4096行输入扫描8192行。
   纠正零分配/全次4096上限声明，按真实全次扫描、容器/字符串、同时存活和摘要副本核算。
   模块作者提出可落实的窄 typed host 合同交领航/A01；无可信授权保守拒绝新增附加，
   不从 JSON 授权、不抬预算、不丢旧结果。不能只改文档绕过实际预算缺口。
4. **IMG-R4 原始夹具**：待验产品测试 extra 链与默认 JNI/Decoding 叠加，
   实际JNI 1.04→1.17，声明却1.04→1.20，且doFrame未闭合。
   修独占合法 B/E 输入与真实源行绑定，证明 raw→Store/Function→consumer→保存读回接线，
   不用手工Span成功替代该路径；原失败和原输入保留为反例。

## 检查与交付

保留旧 BitmapFactory、相邻复用、无ID#等24组行为；增加上述正/反/缺证/冲突/预算/取消案例。
允许独占副本最小 O3/Werror TU 实际执行，禁止产品整库构建/旧默认DLL/服务变动。
在飞取消、恢复、保存或真实raw路径未实际运行的项如实 `prepared_not_run`，不能冒称闭环完成。
同输入记录真实局部成本；修后仍不宣称商用版本适用或收益验证。
按本目录 README 密封 files 字典、输入SHA、精确patch、前后像、命令日志、handoff、delivery、
stopped双SHA。领航安排原独审者复验，作者不得自验准入；当前候选3不等待本返修。
