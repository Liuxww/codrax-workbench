# 数据库函数统计与Trace调用树：分离接口

## 推荐直接返回DataFrame（无需转JSON）

数据库两个统计方法均可直接`return df`。当前PerfSage每次传入一个frame_key，返回DataFrame只需包含该帧的统计行，无需额外封装frame_key/status。函数统计列沿用function_name、cnt、running_time、total_time等；阻塞统计沿用thread_name、cost及已有状态列。这里函数统计行的function_name是被统计函数名，请求frame_key中的function_name是帧身份，两者不要覆盖。

DataFrame空表表示查询执行成功但无记录；未提取、不支持、查询失败不能伪装成空表，使用下文保留的状态返回结构，或查询失败直接抛异常。PerfSage负责内存转换、缺失值归一化、验证与缓存；内部不调用to_json/json.dumps，不写中间JSON文件。现有列表结构仍兼容，后续不得为了这次调整重做已完成适配。当前直接DataFrame模式仅用于单帧请求，未来批量多帧需要保留明确归属，不能按顺序猜测。

阻塞数据也必须分离：数据库`load_frame_blocking_stats`返回累计阻塞线程统计；Trace `query_batch`的`frame_wakeup_tree`返回原始唤醒关系树。两者不能互相转换。

## 数据库阻塞线程统计（增量）

同一个操作数据Provider额外提供独立方法，无需另建工厂：

```python
def load_frame_blocking_stats(self, *, side, frame_keys):
    ...
```

参数含义、返回状态、版本/测试范围绑定规则与函数统计接口相同。返回每个请求帧一项：

```python
[{
    "frame_key": {"trace_path_id": "目标trace标识", "function_name": "帧标识"},
    "status": "available",
    "blocking_threads": [
        {"thread_name": "业务线程", "cost": 12.0, "running_time": 3.0,
         "runnable_time": 7.0, "sleep_time": 2.0, "priority": 0,
         "mean_supply": 0.6, "caller": "真实caller"}
    ]
}]
```

沿用blocking_threads，不增加wakeup_blocking_threads别名。cost为该线程累计阻塞时长，其他时长为ms，mean_supply是运行期间供给，不是毫秒。d_time、io_time、io_file、waiting_lock等现有字段可保留；未知值省略或null，不补0。cnt没有时不要求适配。多个阻塞线程可能存在重叠，不能相加作为帧收益；累计统计不能重建谁唤醒谁、依赖方向或原始时序。

日志stage=blocking_statistics，与function_statistics及fact_access独立；缓存空间也独立。新入口按需请求唤醒树前独立读取阻塞统计，保存到analysis.json的blocking_statistics，不把它传给唤醒树解析器。统计接口失败仍允许真实树查询。当前不根据统计自动裁剪/取消唤醒树请求。

真实接口来源仍需用户确认。验收增加：`python -m pytest tests/test_blocking_statistics.py tests/test_function_statistics.py -q`，并选真实帧分别核对数据库累计线程统计与Trace树来源；禁止把统计构造成树通过验收。

本文件是现有Provider的增量适配说明，不重做perfsage_context。新增数据库方法需用户确认真实函数来源后实现；这不是声称内网已经有同名函数。

## 数据库函数统计

由`create_operation_context_provider()`返回的对象额外提供：

```python
def load_frame_function_stats(self, *, side, frame_keys):
    ...
```

side为target或baseline。frame_keys是列表，每项包含trace_path_id、function_name。版本、测试时间、测试模型和SN范围由Provider创建时绑定的内部配置负责，不从帧名猜测；不能运行中切换配置。每个请求帧返回一项，顺序无需依赖：当前调用方每次请求一帧，未来可批量。

```python
[{
    "frame_key": {"trace_path_id": "目标trace标识", "function_name": "帧标识"},
    "status": "available",
    "frame_func_info": [
        {"function_name": "UI_Measure", "cnt": 4, "running_time": 3.2, "total_time": 8.0}
    ]
}]
```

样例仅用于说明格式。时长为ms，cnt为计次；没有的测量省略或null，不补0。不要求生成父子关系、调用顺序或单次区间。原有func_tag等附加信息可保留。已聚合值不能伪造成原始树。

status：available有真实统计；empty表示真实查询为空；not_extracted表示尚未提取；unsupported表示接口不支持；error表示失败。非available返回frame_func_info空列表；错误同时提供error_code/message。不返回结果项是协议错误，不等于查询为空。

## Trace原始树

保持独立`create_trace_context_provider()`，调用`capabilities()`和`query_batch(queries)`。fact_type仍为frame_call_tree/frame_wakeup_tree，返回值沿用既有树契约。数据库只有函数统计不代表支持frame_call_tree；严禁将统计列表包装成树节点。

已保存的真实树可以复用；`saved_fact_provider`只表示相同树事实的读取源，不是函数统计接口，不把此数据库方法挂到saved_fact_provider。

## 当前外部行为与验收

新CLI自动检测数据库方法，存在则接入；不存在打印unsupported，保持原树分析兼容。准备查询函数树时，先独立读取该帧函数统计，并单独缓存、记录在analysis.json的function_statistics中。统计错误有独立日志，不冒充树提取成功，也不阻止原有树查询。

本次只落实分离接口、读取、缓存和结构校验。尚未实现根据数据库统计裁剪取证范围，不承诺减少Trace读取量；统计数据不用于证明父子关系、单次时序或根因。

执行`python -m pytest tests/test_function_statistics.py tests/test_analysis_fact_access.py -q`。真实验收必须由用户指定一帧，核对数据库统计数值与调用树分别来自两条真实函数路径。保留两条调用日志并确认名称、计次与单位。两类数据数值不必完全相同，若口径不同先解释，不修改数据强行对齐。
