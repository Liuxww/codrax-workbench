# G02-O04-DELTA-INDEPENDENT-CHECK

独立于写出 `revise-hunks.patch` 的外审者，本次只复核 D07/D11 两处修复及其余九项源码边界。交付：`outputs/sprint-20261018-a16/o04-delta-independent-check/`；详见该目录 review.md、review.json、checks.json、physical-index.json 和最终 delivery.json。未修改作者、业务源码、公共头、共享 handoff、ledger 或冻结基线。

## 输入、设计和裁决

固定外审 delivery SHA256：`40b4e73b61b5297696bde978b7e35aee41cec645038fa1c6e39afec16498be25`。9 个制品、唯一 handoff、stopped 双 SHA 绑定以及六项历史 fixed_inputs 已核。原 accepted A=`3395bbc2…`、外部 B=`e7df9eb3…`、外审自行修复 C=`5ad926eb…` 均按完整 SHA 固定；移动中的 ledger 只记录观测，不判历史输入漂移。

**D07、D11：accepted_staged，独立静态接受，不是 native/integration accepted。**
D07 恢复已审 A 的模式限定：共同 work_instance/queue/task；真实 incoming 双方才比较 predecessor/ready/start，避免借自不同后继的 target/lifetime 导致共享前驱丢失；重复输入/stale 仍保留业务身份冲突。现有 bind_call 规范选择、物理 key/domain、ambiguous task、ready/半开重叠/单受害者/缺执行身份拒绝逻辑未放宽。

D11 仅把 `parent = s` 的合成 parent.required_work 置 unknown，后继真实声明及其他检测器不变；输出 null 不是 false，真实前驱自己的 incoming 声明仍可优先保留。parent execution_start 仍取已核验原生前驱起点。

其他 9 个 accepted 增量保持 B 的原样；两修改之外逐字节不变。无新 schema/预算/根因/计数/人口/缓存/ABI 改动。候选仍只作附加机会，不证明实施条件、已实施或收益。

## 精确文案修正

Q01，外审作者/A00：stale “永远 needs_evidence”应改为“不能 supported_pattern；无显式 counter 时 needs_evidence；有 consumer_present=yes/required_work=yes 等显式 counter 时 refuted”。这是既有 emit 优先级，本两处修复没有引入新缺陷。此文案修正不阻塞 staged 两修复，不为迎合文案改 C++。

`accepted_delta_after_two_precise_revise_hunks` 是条件增量裁决，非整包接受。旧 `3395…` 子集不因本增量或待验被阻塞。

## 实际检查与真实调用

`runtime/venv/Scripts/python.exe -B outputs/sprint-20261018-a16/o04-delta-independent-check/check_independently.py` → exit 0，67 项字节/源码/AST/停写检查通过；9 件制品核验；13-hunk A→B 与 2-hunk B→C 独立精确重放通过。没有运行作者/外审脚本或将自模拟算法当 C++ oracle。

实际读到的候选函数链：snapshot analysis_unit.cpp:713 → discover_cross_frame_opportunities → bind_call/adapter → discover_bound → predecessor_backlog/emit；snapshot unit_population.cpp:5342 → reduce_cross_frame_opportunities。这是固定快照源码接线证据，不等于当前正式库已经接线或执行。

当前 git status 有大量他人未提交成果及四个旧目录权限警告；未修 ACL/未访问外部目录。不存在单独 external-dispatch/G02-O04-DELTA-REVIEW.md，以父任务精确指令、external README、O04 工作项及封版输入为依据。RS2 和 A01 公共所有权均保留。

## 版本、成本和未完成项

cross-frame-opportunities/1、cross-frame-work-attestations/1 不变；新增候选检测器 o04/2 是外部既有有意版本变更，旧 o04/1 归并不能静默重释。8MiB/256KiB 与所有行/成员/预缴额度、取消代码未变；静态不变不能替代重复计费或成本测量。

未编译/链接/加载 DLL/执行原生；未跑 810 组合、7 个准备 native case、44 作者 case、HTTP、保存恢复原生链或耗时/内存。本地原生调用=0。既有外部链接失败和 unit_population 构建失败保持未关闭；不得用旧 DLL 或 Python 回退代替。A01 最终 native 验收须显式绑定合入 CPP 完整 SHA，准备测试的可选 SHA 环境检查本身不证明来源。

N01/N06 A01+A16：稳定合入构建后实际 native/共享预算/成本；N02 A00+A06：业务变更登记；N03 A00+A06：声明语义约定；N04 A06+A16：原冻结与 revision 测试分包；N05 A01：公共文件选择性接线，禁止覆盖 owner/RS2 在途实现。没有本轮新发现的必需 C++ 返工。

最后写 delivery 与 writer-status 双 SHA 后停写；不自动开展下一项，唯一进度仍由 A00 原 ledger 维护。
