# A16-FINAL-CANDIDATE-ACCEPTANCE

状态：source-binding窄审完成，真实新候选待领航提供明确身份；不是原生验收通过。仅本独占输出与交接可写。

固定原包delivery `ec43114f5d5d148982edadee77cac1429cc9af302ecbaff2f7a04e0d2bae1807`。独立实核85文件、stopped/handoff双绑、4个逐hunk精确patch重建、业务非身份函数AST、两套原语料/预期/非端口逐字节不变；共14项必要IO/入口检查通过，0 DLL加载、0 CABI。初次独立脚本误将已为仓库相对的patch路径再加包目录，FileNotFoundError；只修本独立脚本，未动输入，之后14项完成。

真实问题：`execution_binding.py:188` 无条件求值 `code.co_qualname`；本机Python3.8.3在正常已载函数匹配时抛AttributeError。工程合同为Python>=3.8。证据 `python38-compat.json`；已交A01修，不自行改作者。对3.12原生验收不构成相同运行时阻塞，不能将原绑定包宣称全版本通过。

实际身份链已读取：ExecutionBinding.verify_runtime → native_unit.implementation_identity → available_library → interval_ops.native_library → 实际ctypes.CDLL加载/装载前SHA及前后stat校验 → 缓存lib上的SHA；不是仅按请求填写身份。每组/case前与finally后校验来源、实际加载身份和Python已载函数；异常不留成功退出。候选缺文件明确prepared_not_run，错SHA/默认路径/旧104/来源漂移仍拒绝。

最小后续命令保存在 `prepared-commands.json`。运行目录全部在本独占runtime。领航提供最终manifest、DLL、build侧车和固定helper修订后执行，不猜路径/HEAD/默认库。VERSION保持原8组不变，V07 count3不冒充零基线；另实际执行正式H02 (0,20)/(0,0)/(None,20)、startup0并Indexed ResultReader复读区分unknown与0。私有安装态与同输入成本明确另计；没有真实运行前不宣称通过。

本轮未改产品/作者/ledger/冻结预期；未构建、未部署或服务重启。当前waiting_candidate，最终验收与密封在实际新候选执行后记录。

## binding-R2定点复验

固定修订delivery `47becbbb45392a2ceb96627fafb0902d894a2c655856f99aae184b0ddfe03f1f`，helper `84c926dab7a9b547ec458864dd8fd5a65f6d127a3c465a150c3248f925bc9bc8`。三制品与stop/handoff匹配。原helper为LF，修订为CRLF；归一化后严格仅一条getattr诊断表达式，runtime副本保留物理原SHA。第一次独立物理单表达式断言因行尾变化失败，未覆盖该证据；随后显式核清行尾差异并逐字节复制新helper及原staged镜像，不重写作者。

Python3.8.3真实原失败入口正常通过，陈旧同路径函数仍拒绝。两个实际runner均从本独占runtime/tools加载固定helper，错binding SHA真实拒绝且不创建输出，0 native。共4项R2窄检查；不重计作者28或声称原生通过。原14源审与3.8旧失败均保留。当前source-review完成、candidate验收等待领航提供固定候选，所有自有进程已退出。
