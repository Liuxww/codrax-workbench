# G02-R12-UIRT-REVIEW 独立审查

只审另一作者UIRT固定增量，不自验WAIT或最终公共合并。UIRT delivery固定为
3593f08e1d4f45c679879f90f6fe65096821e3df776b342094acee0ec1f3ed56。
审查范围：实际责任/来源/生命周期、阶段准入、截断/预算优先级、真实hook、保存及用例。
本次只写独占审查目录及本文，不改作者、产品、台账或WAIT封存。
只执行纯IO/AST/补丁/标量反例；所有C++、新DLL与原生行为检查prepared_not_run。

## 独立裁决：revise

固定作者39制品和46输入逐项核SHA，11份patch独立反向恢复前像，作者stop/交接绑定
有效；检查后作者39制品仍未变。未执行作者会写入自身目录的校验器。

返修项（精确位置/触发/最小建议见独占review.md/review.json）：

1. UIRT-R1 / P1：analysis_unit.cpp第703-711行把UIRT预约加在原U02之前。
   当前M02/M03各64KiB string子cap、128个合法长身份描述下，独立原公式标量检查
   得到U02保留source由81降至48；serialized未先触限。只满足总预算不够，旧U02
   优先级和内容会改变。应先固定原U02结果/typed占用，新UIRT只用余额；窄接口由
   A01/原owner对齐。原生collector/生产者集成反例已准备，未编译/运行。
2. UIRT-R2 / P1：typed smoke第56行对缺失的native_frame_work_facts执行二级下标；
   finding()没有先建Object，真实Value默认monostate且operator[]用std::get<Object>，
   按源码必然bad_variant_access。已注册进正式smoke，必须显式初始化夹具Object，
   不改公共Value/吞异常。尚未实际执行C++。
3. UIRT-R3 / P2：validation-plan.json第8行缺--incremental，固定builder强制要求。
   只执行真实builder AST中compiler检测前的纯参数解析前缀，实际退出码2；
   无编译器检测、编译、builder整模块导入或DLL加载。计划需补必需参数。

可保留暂存边界：postAndWait impact恒null且UI/RT不相加；阶段消费唯一baseline
匹配/覆盖/10%门槛的既有witness；local payload不是对象代次或成功；3/256/8上限
及prefix完整度显式；trigger/Flutter/呈现缺口不假装实现；精确build/install/保存
hook和global首unit清理存在。以上不是native accepted或最终共享合并通过。

实际独立检查11项通过、0检查失败/跳过，其中通过的缺陷检查揭示上述问题，不能
当产品全绿。独立真实opaque checkpoint IO保留partial/null/int32最小值、拒绝篡改、
取消不落盘，DLL尝试0；合成结果只证明codec。作者的5+5通过未直接算入独立计数。

所有新C++、原生UI/RT/阶段/normal/预算/取消/窗口/启动/冻结输出/驻留成本仍
prepared_not_run；RP03.P02 packet上下文假说、真实设备版本及收益仍needs_evidence。
原生重点反例位于prepared/native_u02_priority_counterexample.cpp，统一窗口GO后
由领航用同一候选对象链接执行，不能拿旧DLL或Python标量当原生通过。

详细报告、固定输入、原公式标量、参数解析反例、实际IO收据和日志均在
outputs/external-cooperation/G02-R12-UIRT-REVIEW/。delivery的files仅本独占目录及
本文，作者固定输入列inputs；最后writer-status绑定delivery/本文SHA并停写。
未改作者、公共源码、台账或WAIT，未自动联系其他会话或自派下项。
