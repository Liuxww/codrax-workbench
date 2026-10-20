# I01-CANDIDATE-SOURCE-BINDING-R2

针对A16真实Python3.8.3复现的工具兼容问题，仅把诊断标签中的`code.co_qualname`改为`getattr(code, 'co_qualname', code.co_name)`。不改变匹配、拒绝、源码/套件绑定或任何业务期望。

后像及窄patch在`outputs/sprint-20261018-a01/binding-rev2/`；delivery登记原helper前像/新后像。原`ec43114f...`交付及其目录完全不变。

**只在新的运行工具副本应用override，不能覆盖原密封目录。** 新运行副本内helper/runner完整bytes仍须进入显式执行快照。

A16独立复验Python3.8；本修复未声称全版本通过，没有构建、加载库或改变语料。完成后停写；本修复不阻塞已授权的正式源码构建准备。
