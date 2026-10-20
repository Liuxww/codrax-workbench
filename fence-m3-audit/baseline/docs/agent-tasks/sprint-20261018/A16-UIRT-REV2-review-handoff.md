# A16 — R12-UIRT rev2 定点独审

## 裁决与固定输入

**accepted_staged**，限定为本地R2源码修复、R3参数命令修正、R1接口交接；**公共R1仍revise/待A01接线**，不登记原生或整体R12完成。

作者rev2 delivery SHA `07f298b3b3d3f9e74ce51ad2b9f17d85d834f19b77915e60ae2eeb8ddff9e83d`，writer stopped对delivery和新A10 handoff双绑定精确相符。13新artifacts、2override、15输入快照核对通过；旧39中38原路径稳定，旧handoff由精确快照核SHA且当前文档完整以前者为前缀，授权追加的新SHA与rev2绑定。不误判为旧交付篡改，不重封原3593…或原独审74413…。

## 逐项证据和实际接线

- **UIRT-R2 accepted_staged/source-only**：新typed夹具仅增加 `native_frame_work_facts=Object{}` 初始化一行；删除该行恢复旧字节，旧断言全部保留。未改通用Value或吞异常。修正typed SHA `76a70ac1f8980c5038b6b6390af38294b7b2a4603098886b98395a34cb5b9a35`；实际编译/typed执行仍未做。
- **UIRT-R3 accepted_staged/CLI-only**：修正命令 `--incremental --smoke-tests --jobs 4` 与独占rev2候选路径，在固定原builder、作者staged builder、当前生产builder三个真实main参数前缀实际执行准入，均严格停在compiler检测前。不是完整builder导入/构建/烟测，不以语法通过冒充原生通过。
- **UIRT-R1 accepted_staged/接口交接；公共实现revise待A01**：旧analysis_unit hook精确撤回，不合入旧UIRT→U02抢额度顺序。现有prepaid签名复用，必须由A01/原U02 owner提供原链路运行一次后全部真实live typed已提交占用（含同时存活副本）；缺真实占用不准零授权，不读预算JSON造授权。只用原U02固定后的剩余量，少于2048 string header时省略新附加。独立核1426<2048及边界，仅header不等式，不复刻U02或重跑旧81/48反例。原两summary完整等价/人口/预算/取消/保存成本实际验证均待新候选。

实际执行 `review_checks.py` exit0，约0.406秒；固定SHA/差异/前缀与新旧状态分离检查通过。输入前后相等。原独审IO及其余未变边界复用，不重跑，不以作者7项自报作为本轮独审。源码/原生/业务效果分别记录。

## 产物及等待

独占 `outputs/sprint-20261018-a16/uirt-rev2-review/`；delivery提供path→SHA map，writer-status最后以stopped同时绑定delivery和本handoff。没有产品/作者/公共台账/原密封修改，没有编译、DLL、原生、模型、服务、部署或重启动作。

A01接公共宿主余额producer和hook，确保不采用撤回的旧patch；之后A00协调fresh build、typed/raw/保存恢复、原U02两个完整summary等价与成本及独立验收。用户验证真实业务效果。任务结束停写，不自派后续。
