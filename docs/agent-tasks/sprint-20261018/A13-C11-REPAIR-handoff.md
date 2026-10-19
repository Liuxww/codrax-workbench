# A13 C11 R1/R2 定点返工交接

任务：C11-R1-R2。只修A16明确的路由误截和Python3.8兼容问题，不接管外部C12/P01，不改公共生产、原封版、台账、pyproject、C++或冻结基线。

不可变输入：原C11 delivery SHA `23242f5e78d9509813ddfbd3df286fedb6877100323c40b3ac09ffb427a1d0da`；A16审查 SHA `69a0bc0b2af79cf33e7e68bcc4410f63ed6c4ca8eee33dabc7fd0aefc5a5bb78`。原R1四条实际失败、R2原3.8 TypeError、作者原26及独审结果全部保留，不改称修复后通过。

## 产物与精确覆盖

`outputs/sprint-20261018-a13/c11/rev2/delivery.json` SHA256：
`1036131398da6a2cd195cabc4d08874fc9031dc4313d058a635a1f5b109fba33`。
同目录 `exact-overrides.patch` 仅覆盖两模块并新增一个独占测试，旧新SHA及生产前像在delivery/input-bindings登记；其余原C11 target继续继承原封版，不覆盖重写。

1. `knowledge_queries.py::intent`：改为全句匹配明确的知识读取/状态问法；不再见到“候选”便查询，也不继续堆业务动词首词排除。裸词、混合指令、否定和业务词序不满足知识语法时返回None，交既有分派与确认，不在C11执行动作。
2. `assistant.py::knowledge_plan`：任何知识query/保存前实际调用现有`assistant_intents.command_plan`；既有业务或澄清计划优先，返回None保留原路径，不复制业务执行规则。实际Agent/CPU既有意图优先检查已通过。
3. `knowledge_queries.py::_public_page`：使用兼容字典构造、reference_id赋值替换dict|dict；字段allowlist、覆盖顺序、输入不变和schema保持原样。Python最低版本仍为>=3.8。
4. 新增独占`tests/test_workbench_c11_repair.py`，私有候选与正式源码加载模式分开；未修改旧26项或A16测试。

## 实际调用与检查

仅30项修复相关场景实际执行：原4条业务指令通过真实knowledge_plan返回None；10个混合/模糊输入不进入query；12个明确知识问法保留；2个真实既有业务意图优先；一次真实Store/configure→knowledge_plan→query→保存→重开reference读取；公共投影allowlist/输入不变。结果`repair-results.xml`/`repair-pytest.txt`：30 passed，0 failed/error/skipped，36.54秒。没有再次运行无变化广套件，也不拼称原26项为本次最终同源验收。

`make_compat_probe.py`从修复源码AST原样提取_public_page，既有`E:\Anaconda3\python.exe -B`实际版本3.8.3执行成功。当前查询模块SHA `52386a5b5a639a19649ea5361431bc11524dd50b9696d7bd104e5a695f5aa2be`；精确函数/探针摘要、行号、解释器及输出在`compat-bindings.json`/`py38-probe.txt`。仅证明该精确函数兼容，未声称整包3.8安装态通过。

本次为路由与元数据IO/响应职责，保留Python；没有根因计算变更。没有native/model/network调用、构建、部署、默认库或服务操作；测试原生/模型/网络调用硬禁止。已结束所有自身测试/探针/密封进程，不启动后台任务。

## 剩余与移交

原C11及公共生产未覆盖；修复候选尚未生产接线。交回同一A16按最终后像独立复验，A00/A01负责原C11+本覆盖包的唯一公共CAS及安装态验证。当前接口/schema不变，无新增权限、配置、表或端点。真实业务效果仍由用户验证。此返工完成后密封停写，不自动开始其他任务。
