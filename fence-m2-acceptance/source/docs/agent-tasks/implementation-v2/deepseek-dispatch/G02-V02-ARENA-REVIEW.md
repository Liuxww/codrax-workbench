# G02-V02-ARENA-REVIEW：保义arena子集独立复验

先完整读本目录README。你不是子集作者；只定点复验，不重做V02全包或实现lazy IO。

## 固定输入

- `outputs/sprint-20261018-a01/v02-arena-subset/delivery.json`：
  `82850be3ccbc5944a1f938d0a6c7d049c13ec7979e89630b2d8c3eb5be56d4ba`。
- 子集CPP后像：`f9de0ccf4a21618406e5e7a4ada69e6bd6b11244eab4ff321447de1affaa8883`，路径按delivery读取。
- 原独审 `outputs/sprint-20261018-a16/v02-prep-review/delivery.json`：
  `78f3cfc9912d7d6731cb9a8cb2569e7ebb09f1905ad28cf9f6a160cf6acc5e0f`。
- 原外部V02 delivery3c6c5f9d…及独占handoff只作历史输入；原source前像为
  `356c397e2d416001e8243b9c4c5e69808ddb68769624ea2b2f945814bd05dc4b`。

## 独占输出与检查

只写 `outputs/external-cooperation/G02-V02-ARENA-REVIEW/` 及
`docs/agent-tasks/sprint-20261018/A16-V02-ARENA-review-handoff.md`。
不写作者/产品/公共头/架构/台账，不构建或加载原生库。

1. 核密封制品/前后像/精确patch/作者stop双SHA；仅构造器arena改动，原eager IoSourceIndex、
   原三个消费者和构造器外代码应保持，不接受坏filemap延迟报错混入。
2. 核真实StateAxes在注册时已复制、arena之后释放不悬空；空列nullptr、行保真/溢出/
   半开区间/取消/拥有关系；原24B/行临时量未被冒称常驻收益。
3. runner严格`native == '1'`，值'0'/缺省不调用compiler；真实TU必须匹配固定sealed SHA，
   产品目录存在同名但内容不符须拒绝。不能只改注释或调用自己写的模拟resolver。
4. 原作者A/B/C及CHECK文本保留；lazy专用用例对该子集不适用须如实标记，不冒称通过。
   派生的eager坏行、真实注册/查询、空线程/坏行/取消正反例需确实接生产原生函数，仍未运行。
5. 可执行只写本目录的独立纯IO/固定函数入口检查；不得因环境失败改ACL或断言。
   12个作者无构建检查不等C++等价，原native smoke/USS/耗时均待V01/RS2及新候选。

交accepted_staged/revise/needs_evidence逐项、真实检查及余项，密封后停写。
本任务不批准lazy/流式注册，不宣称V02整体完成或实测提速。
