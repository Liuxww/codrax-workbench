# A16 安装态候选独立验收

任务：I01-INSTALLED-CANDIDATE-ACCEPTANCE。仅丢帧/启动当前候选的安装、保存及报告子集。

候选1独立子集通过：wheel 5b9322f9…，DLL 39684c14…，build 9e7d2650…；全部精确SHA见 input-bindings.json。
真实官方 pip --python 离线安装到独占 venv，-I 在该任务目录启动；35个已导入生产模块逐路径验证来自新venv；模板/静态资源来自新sys.prefix，706个wheel载荷逐字节相等。pip正常重写RECORD单列。
12次成功进程：3次空事实缓存原生解析、3次raw重复计算、3次只读报告、3次真实native_facts恢复；原生成功调用9次。恢复诊断逐次为reused，不能把raw重复称缓存命中。
实际原始合成Trace→C++→正式receipt保存/读回→结果投影/索引保存→explanation保存→安装态离线HTML及新核心证据页→实际artifact_response在线投影。
真实SQLite缺optional settings表时报告HTTP200、E01 unavailable，CSP sandbox保留。非法E01状态降unknown，不泄露路径/凭据形状。
4个丢帧观测保留、4个深度partial、0个supported；每个首根因为unknown/insufficient，不把缺调度事实转为正常/已排除。任务执行succeeded不等于原因已明确。
同输入局部成本见acceptance-summary.json：每模式3次实际阶段时间、进程wall、50ms进程树USS/RSS完整样本。OS缓存未清；主机并行工作波动较大，无旧路对照，不外推4000份或声称提速。
保留全部首失败：沙箱pip/ResultWriter临时目录WinError5；--target资源定位；本验证器两处过严/错层期望；pip RECORD期望。正常用户重试只解决沙箱环境，不改ACL、产品或冻结基线。
已检查node --check新venv/static/report.js exit0。未做真实浏览器DOM、真实业务效果、完整VERSION/PLATFORM（由主A16负责）。
未改正式源码/默认DLL/服务/用户数据；本轮候选1物理产物固定。A01候选2修无基线算法label后，只补最小安装态smoke及新SHA，本轮成本证据保留。

当前停写，等待领航分配候选2精确新产物后另开修订，不覆盖本轮seal。
