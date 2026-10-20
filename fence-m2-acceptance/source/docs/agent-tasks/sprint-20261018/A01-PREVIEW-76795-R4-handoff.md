# A01 PREVIEW-R4

修复R3真实复验发现的展示回退：图按DFS顺序进入64关系限额，深层上下文抢走主线程直接
唤醒，76795原31条Cookie→main只显示7条。R3源码、产物、失败现象和封版交接全部保留。

唯一源码变化：`native/unit_investigation.cpp::frame_preview` 在既有证明边集合上收集const
指针并稳定按已知非负depth升序排列；缺失／非法depth后置，同级保持原输入顺序。
然后委托原有实际wake核验、64限额和180状态锚点逻辑。没有改变原图、求解优先级、
取证范围、根因、计数、预算、取消、恢复、ABI或schema；不新增Trace查询／遍历。

前像：`8cc93acbec800b429cb3820b3a16a2b9777ca697605d42d067ca0d343b04aa6c`。
后像：`67d8067af0952860586bcf8fd48c930b6234211355b04389299c7eb3f1302bb9`。
只有一处窄diff hunk，其余142原生源与R3逐SHA相同。143源快照：
`52d0e7f47f4dc8e02e18fbd7cc5d1182b1abb50961094330245c8808e990ec9f`。

产物在 `outputs/preview-76795-20261019/author-native-r4/`：

- 新隔离候选 `candidate/perfsage-preview-76795.dll`：
  `067adaed522fc671c30ab3638588f84d0886ebc6ac3c2e72e3251c0cce36ac8e`。
- 同名build sidecar：
  `d9082eca61ab72bd9e48e6c783b5aedbe74286704502ee738213f04e855eb107`。
- A00核准固定源码后实际O3/Wall/Wextra/Werror增量构建；73生产TU中1编译／72命中缓存，
  原16项smoke全部通过。内部166.251s，外层168.116s，采样进程树峰值559,431,680B。
  不使用旧DLL冒充新实现，源／头／编译器／对象缓存provenance保留。
- `boundary-run1`实际包含新生产TU并链接本候选其余72个已核生产对象，5组行为通过。
  新反例先放缺depth有效边，再将9个root各自9条深DFS边放在后续root前面，最后共34条
  depth1 root；实际前34个入选关系全部是这34个root、同级source_lines顺序保持，缺depth
  边不能抢配额。旧4组真实时间／状态／Unknown不可锚定／180状态pins／截断／取消断言保留。
- 同一局部输入（1000主线程状态、10000无关线程）100次预览含JSON为1,250,979us，
  29,523B。仅记录本轮单次局部成本；与R3单轮存在系统并行差异，不以此声称提速或把差值
  归因于排序，不作真实4000份验收。
- `unit-run1`完整新DLL CABI、实际facts恢复、预取消通过：2次native调用0.305s。
  原128ms帧／Sleep98.057ms／Java57us、首根因与调度状态、未知、10%门槛断言保持；
  所有选择的关系仍绑定真实wake时刻和已保存blocked末端，依赖状态保持真实。

实际生产调用仍为深调查→既有图→frame_preview；浅入口仍为空图，不新增调查。
所有作者进程结束，源码／候选固定后停写。真实76795新控制器重放、独立A16、报告展示和
部署由A00接续；作者反例通过不等于真实31条关系已经验收。本任务未改默认库、重启服务、
修改旧报告或复制真实Trace；本机Windows候选不表示Linux .so已通过。
