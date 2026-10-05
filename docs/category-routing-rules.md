# 根因类别路由约定

> 以下规则仅说明外部已确认类别进入共享兼容结构时的语义，不是 vnext 的根因决策流程。vnext 由 `src/perfsage/analysis` 根据事实确定根因，报告投影保留结果；当前入口见 [vnext 使用说明](perfsage-vnext-usage.md)。

`perfsage_category`由Codax Engineering在最终裁决阶段写入。PerfSage只能消费，不能根据根因文字重新分类。

当前固化规则：

| 最终来源 | 根因格式或条件 | `perfsage_category` | PerfSage解释 |
|---|---|---|---|
| `rule_confirmed` | `xxx函数被阻塞，xxx线程锁阻塞` | `sleep_blocking` | 主线程执行该函数时，被该线程直接或间接阻塞贡献最大；关键线程D状态最长 |
| `rule_confirmed` | `xxx线程被锁阻塞` | `sleep_blocking` | 命名线程D状态锁等待最长 |
| `codrax_validated` | `xxx锁阻塞` | `lock_contention` | Codrax给出的锁竞争结论，需从证据和源码恢复锁对象与锁域 |

共同约束：

- 线程状态枚举为`running/runnable/sleep/d/io`。
- 上述规则锁阻塞均以当前关键线程`d`时长最长为状态依据，但D状态本身不决定类别。
- 每个正式根因必须传`perfsage_category`；缺失直接违反`perfsage-context 2.1`契约。
- PerfSage输出会保留`cause_source`、输入类别、识别到的模板和D状态是否占主导，便于排查错传。
- 根因措辞与类别冲突时，PerfSage不静默改类；走输入类别对应的保守分支并暴露契约偏差。
