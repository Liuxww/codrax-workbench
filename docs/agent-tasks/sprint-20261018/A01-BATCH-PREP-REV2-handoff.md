# A01-BATCH-PREP-REV2：真实R13宿主准入与公共接点候选

本交付仅修改 `outputs/sprint-20261018-a01/batch-integration-prep/rev2/` 和本独占交接。
旧A01密封、正式源码、台账、公共文档及RS2均未修改；未CAS、编译、加载DLL、部署或重启。
全部写者停写后才统一集成／构建。本任务不是原生验收或发布。

## 输入与密封

- 旧批量准备 `5a76aa5ff64b97ac3ddea3fe33c305e3d39f1935b8183cb51d9b8de16116293f`，原52项逐字节核验。
- R13四项返修 `197e8e183055304534419ce68f2313b825d2bcaad38e4aba26e7009c36738ab5`；A11模块cpp/h保持作者原字节。
- O04 rev3 override `2cc7690342a2f63d7fdae9de49557d9c5225e0d14f1d732bf748cac01de5535f`；仅用该清单的cpp `3395bbc20235f7d4b72b0fa43f2829246e7b27e08d36d574cc6d5b01963db9f3` 和原固定测试／新增测试，**没有读取漂移旧cpp来生成候选**。
- R12UIRT `3593f08e1d4f45c679879f90f6fe65096821e3df776b342094acee0ec1f3ed56`、WAIT `b7bff3af2a9c3852ed26cee58991f2517452b5167d5594a41309620d8fd828c5`，只做接点预检／pending补丁，不修改独占模块或代独审批准。

精确文件／前后像patch及检查见 `checks.json`。A06原cpp漂移只读确认：本任务旧密封副本始终
`471d81635c6b6ba4af1d15dd930d0966766cd918f7909d6efbbed0966b43c243`，未归因／回滚／覆盖A06目录。

## 真实接线与签名

`native/unit_population.cpp`内仅增加私有宿主helper，不增加C ABI／JSON schema或公共业务接口：

`startup_capture_host_prior(unique_unit_upper_bound, actual_work_ref_capacity, history_header, out_prior) -> bool`。

源于真实旧计算上界及实际C++ `sizeof`，不是请求／saved JSON字节或布尔证明：

`D_old = H02_header + 512KiB(M02) + 512KiB(M03) + 16384 + refs.capacity()*sizeof(WorkEvidenceSummaryRef) + 2*min(8192,uniqueN)*sizeof(Value) + 6*(1MiB-4096)`。

最后一项来自原U02每次准入的真实比率：完整行12288派生／至少2048序列化≤6，
missing行1024／256=4，normal字符成本2×chars≤6×escaped；外层Value向量、引用表和固定头另计。
字符串保守预缴旧共享256KiB，指针表新增字符串0。旧M02/M03/U02上限／公式由源码形状和SHA固定。
**不假设所有输入有64KiB余量**：helper及capture实际sizeof均允许拒绝新附件，主分析继续。

准入在原seen首见、完整原字段校验后发生。`collector.capture`收到真实typed旧义务预付，
内部仍按实际 `sizeof(Table)+sizeof(collector)+96`先登记own，再make_unique；不是仅翻enum。
其8192表只借 `resolved_value` 原元素，后者活到函数结束，collector先销毁，无第二去重表、
Value复制、asset读或SavedUnit／WorkEvidenceSummaryRef布局变化。

M02私有consume增一个默认零host_prior参数；每次自己的原512KiB／64KiB准入前也检查H02头+实际活跃表own，
不改变原子限和投影字段。后续M03 prior预付活引用表，U02自己的旧meter承担该表一次；
最终prior只含H02头+实际M02+实际M03+R13指针表，再依次加U02/O04自身own，R13从collector.view合并，
完成prior交外层H02。表仍活着，直到返回均保守计一次，不以释放引用表为由重新获得额度。

旧阶段可用输出不因表挤占：只有 `D_old + actual_table_size <=8MiB` 才分配，
因此旧M02/M03/U02各自全部既有可准入派生成本仍可容纳；字符串未新耗。
预算非法、原输入错误、bad_alloc与取消继续原拒绝／传播，不把optional不足变整单元失败。

## 正式／旧入口及8193重放

正式file分支原校验非空source_identities等于已核验receipt并逐个属于冻结manifest，
原source_unit_owner后续拒绝不同unit共享source。因此成功正式归并唯一unit≤授权source数；
这个上界仅来自实际resolve分支host状态，不读客户端同名bool。原source冲突检查不前移。

合法embedded/legacy也可能带R13，不能用rawN使1次完整而8193次同输入丢附件。
在R13结构确已记录且原保守界不足时，按A00核准复用**同一既有seen**做非验证性预扫：

- 原字符串借const引用，其他类型完全复用原 `first_string` 的int64／finite double／bool规范化；
  原接口不是固定SHA64，也没有256长度上限，本实现未增加任意键长门槛。
- 未出现未来key以默认空fingerprint的SavedUnit占位，不修改布局、不建第二表。
  空占位绝不是已验证／重复；原字段／内容校验在原位置成功后原位填满，再capture。
- 只预置最多8192不同新附件key，超过只不授权新附件，原主reducer仍处理全部有效unit。
  空key／异常shape不在预扫抛原本后到的校验错误；不授予事实和source权威。
- 每32输入检查取消；主循环最后核查所有占位已在原位置填满。`seen-consumer-audit.json`
  列出同作用域全部seen消费者，原无人口／进度遍历消费者，未把占位当已完成人口。
- 未来节点就是原主业务seen最终节点，记录实际推进节点数／key总字节和保守node/key成本；
  不建立第二份key，不erase重建，不把填满说成物理释放，也不把原主业务节点重复扣进8MiB optional。
  对成功输入，提前的空节点最终只填充原字符串，原seen最终常驻集合不增加；错误路径提前
  驻留仅有有界主map节点，原bad_alloc仍传播。额外规范文本仅用于既有数字／bool key。

旧无R13没有预扫、没有指针表、没有新字段或审计。主seen布局／业务clone／冲突顺序保持。
这部分是待独立复核和实际新原生验证的实现声明，不能用机械检查冒充已证输出一致。

## R12待核公共接点

`r12-hook-review.md`和`pending-hooks/`给原精确补丁及UIRT后置controller候选。
UIRT原先在U02前耗512KiB／64KiB会侵占旧U02，建议移到U02/O04/R13后；全局clone前还需
剔除新render字段，涉及R13自有receipt helper，由A11/A00对齐，本轮未改独占源码。
WAIT的8×16KiB局部detail预算早于shared host prior形成，仍需A10/A00明确shared预缴／归还接口，
不能拿局部128KiB当已闭合8MiB预算。这两项未接入本轮主组合，不算已接受或原生运行。

## 实际检查与准备验收

实际仅独占prepare_rev2.py：逐seal／文件SHA、旧52项未变、Python AST、source cap绑定、
精确patch、source guards、同seen规范化／消费者检查；当前236项通过，37个暂存目标。
无pytest collection，无C++编译／链接／执行，无旧DLL证据，无性能／USS实测。

保留作者新5个CABI及14个typed准备；新增A01 8个CABI场景覆盖正式file／合法embedded的1与8193重放、
4096字符合法旧key、尾部坏payload／同key异内容／错source的旧拒绝顺序、8193不同unit主人口、取消。
长key原R13 ownership本就要求small identity，断言其原unknown元数据重放不变，不将未知改正常。
预算typed探针必须编译**真实组合unit_population.cpp**，链接时排除单独的unit_population对象，
打印当前ABI实际sizeof、prior、表own及三组人口边界，不导出私有helper或重写预算算法。
所有上述原生检查均prepared_not_run；取消当前预备例是pre-call，内层预扫取消仍需统一执行验证。

## 剩余与停写

等A00统一集成前独审R13真实host／同seen占位及O04新后像；R12预算／clone合同尚未核准。
全部写者停写后，统一新候选构建、作者与独立原生正反例、旧输出／统计／恢复对照和局部成本。
不得因这份候选提前宣称业务效果、启用服务或发布。密封delivery及writer-status后本任务停止。

## 新独审只读收件

已读取WAIT独审 `1ba924a1b53055dd42f8bfdb31ee33ceaf07c77b9d3b80f556db04bab385247d` 的真实host字节准入返修；
UIRT独审 `74413cc3e1ca03268eb07a4c96d5e305b11b407ca12eab17ef0d4a712df270b2` 的预算抢占、typed Value初始化、smoke命令三项。
A01只交预算顺序pending候选，不改后两项或WAIT独占模块，不重复原作者返工。
O04 rev3已由独立审查 `e911e1e72f16aa04ca8b7f3952e28ad7024c5d675064ef7ae5914dada4ca0a87` 接受staged范围，
仍无原生验收。复用严格恢复的旧公共文件：population `939271...`、work `021de7...`，固定副本和绑定在fixed-inputs；
project own段与本组合逐字节一致。没有采用当前漂移旧路径。

## 最终机械封口

最终240项纯文件／AST／源形状检查全部通过，37个暂存目标；旧52项密封和正式源guard均未变。
新R13原生5+8场景、作者typed14、A01真实TU预算探针均未运行。UIRT后置精确patch为pending，
WAIT与UIRT未加入当前编译清单，O04只采用rev3及独审固定共享重构件。此后停止写入。
