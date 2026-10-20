# 原生补充判定的报告接线

C++ 的每帧 `hypotheses` 已包含主判定和补充判定。共用帧报告投影现在直接将其中
`status=supported` 的后续判定/显式 supplementary 判定追加到 `analysis_results`，
保留 native_decision_id、机制身份、线程、原生实测影响及点位证据。

Python 仅格式化已有判定：名称复用机制标签、FUNCTION_RULES 与公开机制登记表；
次数和影响时长放在详情，不新增点位识别、阈值判断或因果调查。证据不足、未检查、
反证、不适用及模型候选均不作为确定性补充原因显示。原始结果不修改。

追加发生在现有主结论和概览口径装配之后，不替换、重排已有槽位，不将新显示的补充
项叠加到原主根因的影响统计。去重复用共享结论规范化接口；重复投影不重复追加。
普通帧、保存报告、Fence 窗口的共用帧投影都经过该入口，不依赖旧补充调查恰好再次命中。

此为展示修复，不改变 C++ ABI、根因规则、取证范围、预算、分析缓存版本或类关系。
已写出的 HTML 不自动重写；重新生成报告可显示其原始结果中已保存的补充判定。
原始结果本就没有对应判定时，本修复不会补造。

验收：`tests/test_native_supplementary_projection.py` 覆盖原生 ABI→直接报告→解释资产→
保存报告链路、旧解释为空、主结论/概览不变、原始结果不变、重复运行去重、
GC/JSON/公开机制标签、非支持状态及模型候选隔离。测试日志位于
`outputs/supplementary-display-20261016/`，不更新冻结输出。

本机使用已构建的生产 ABI 库 outputs/build-speed-20261016/accepted/perfsage.dll，
运行新增套件及 test_frame_explanation_assets：21 passed / 3.82 s，日志
verified-tests.log。本次只修改 Python 报告格式，不构建或替换主线程正在开发的 C++ 库，
不重启服务；部署更新后新报告生效。
