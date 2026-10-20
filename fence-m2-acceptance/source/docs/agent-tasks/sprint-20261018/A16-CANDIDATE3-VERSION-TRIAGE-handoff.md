# A16 G02-CANDIDATE3-VERSION-TRIAGE 只读交接

2026-10-18，已明确从密封O05独审切换到本任务；不续写旧sealed/handoff、不开发模块。
只写`outputs/sprint-20261018-a16/candidate3-version-triage/`和本文。不修改产品、公共头、原工具、断言、台账、冻结基线或实际业务应用，不执行新native、编译或测试，不干扰主验证platform/console守卫。

## 绑定与真实检查

最终source manifest `outputs/sprint-20261018-a01/final-integration/delivery-attempt3.json` SHA
`6612914c8053d7f1e94e4a14a3ffd3a162148e6bdbb29578171ee30787cf6315`，55项核符。
候选`1070a2758d7cb9d8de8180befb23f071b61264fe19216e24adb89b1a48ddf080`、build
`b273c7d9dda1b92adaa62fd2c398250bd7d5d6d1405da9b81b5471f805292394`只读核SHA，没有加载。
143 native源/头、310 Python/report源、16执行工具与当前execution snapshot核符；工具seal
`e8eb198171f780861281629dda9a98618d41ff91e714fa964f24331fd64022f6`的93项及stop双SHA核符。
binding=`4de1969031cbaaa33a8bb4460d067bd1156815586c36bfe35bb519dd85807e22`；原运行log核符。
chain旧source_guard有8项漂移，是工具明确保留的历史冻结字典；本次已另核当前build/snapshot，不误判旧DLL。

只读执行`runtime/venv/Scripts/python.exe -B .../read_evidence.py`，提取原始合成帧边界、既有JSON、源码与路径长度/注册表读取，无产品模块导入、无native调用或旧测试执行。
首轮检查脚本把`.ftrace`后缀缓存目录当文件，已记为枚举设置错误，增加is_file后完成；未改ACL或产品。
输入原路径到平铺快照映射及SHA在`evidence.json`，避免再次叠加深目录。

## 四项归类与最小职责

| ID | 分类 | 已有证据及处理 |
| --- | --- | --- |
| VT01 operation | 确认期望分母错误 | raw target51在操作内、53恰在右端点外；baseline901也在操作内。全局3帧=2 assigned+1 unassigned，原expected1+1只算target。原版本作者交新修订的逐侧账本/全局期望，不能改产品分母或旧冻结断言；V03N本轮未到达。 |
| VT02 correspondence | needs_evidence，夹具歧义前提不足 | baseline906/907虽有同BusinessPaint，但时间、时长和前序context不同；两个同名候选不证明近分/等价。直接调用未落盘真实matching/audit，不能定产品丢歧义，也不能宣告正确。原工具作者补精确request/outcome/audit与制品身份或提交已有保存证据；保留failed，不改assert凑绿。 |
| VT03 failed_cycle | 确认C++全局投影缺陷，P1 | 同run3份unit收据5条alignment均有clock_status=wall_clock_anchor_missing，sources也有；global只重建3计数等字段，clock/catalog/bound/eligible/reasons消失。原全局C++ owner/对应原DeepSeek给staged窄补丁，A01后续应用/构建。只补clock仍会在后续eligible/bound断言失败，必须保存既有完整诊断并核一致/冲突，不补正常或物理offset。 |
| VT04 recovery | 高置信环境/验收输出路径限制，未走到恢复检查 | 临时262字符，LongPathsEnabled=0；父目录存在；239字符outcome成功而249字符reference未提交。异常文本未带完整栈，本次未写探针，具体Win32调用仍推断。原工具owner/A00可另行短路径原样复验；当前不跑、不改注册表/ACL或产品。duplicate/resume/reorder未验，不能归为C++恢复失败。 |

精确函数/字段/源码行、证据边界与复验要求见`review.md`、`findings.json`。核心位置：
`unit_operations.cpp::build_operation_inventory`；`unit_population.cpp::reduce_receipts`的4269–4274/5285–5294行；
`unit_frame_matching.cpp::enrich/similarity/match_frame_population_impl/plan_frame_matches`；
Python `native_checkpoints._save_outcome → report_recovery._atomic_write → tempfile.mkstemp`只负责持久化。
原inventory/observations均/1，未更改接口、ABI或缓存版本。C++真实缺陷仍需新源码绑定候选复验，当前候选冻结不解除。

## 状态、边界和收口

原版本6组2pass/4fail保留，不据只读归类改绿；VT02与VT04有明确待证/未到达项。
本次源码核对是当前项目实现与保存事实，不是新公开机制研究或独立native执行；没有新性能/USS/规模/真实Trace收益或上线验收结论。
唯一生产修复建议交原owner，不在本会话实施，不以unknown变normal、改断言或更新baseline消除失败。

交付`delivery.json`为完整files字典，最后writer-status双SHA密封停写；不自派后续或发送额外跨会话消息。
