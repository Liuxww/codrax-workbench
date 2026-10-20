# A10 RG8 F03 R3 独占交接

任务：`A10-RG8-F03-R3`；接领航A00的G02-RG8-A10-R2-REVIEW定点返修。
输入delivery SHA-256：`f4707ee50b4d3642d43fe89ee9d21b2d53345a42ff388f75344ab9a12d787fd3`。

实施设计：只在新rg8-f03-r3目录生成最小文字/机器差分和纯静态验证、双SHA停写件；
旧revision/costs/handoff/RG8与固定正文只读。函数范围为AHBUploader::uploadHardwareBitmap(79)、
GL/Vulkan发射控制流，以及ImageDecoder gainmap 504/508与Final_ex来源标签。
无生产字段、异常/返回约定、ABI2、缓存/预算或公共接口修订；不编译、不运行旧probe、不调用设备。

产物：[最小返修说明](../../../outputs/sprint-20261018-a10/rg8-f03-r3/revision.md)、
[机器差分](../../../outputs/sprint-20261018-a10/rg8-f03-r3/revision.json)、
[检查](../../../outputs/sprint-20261018-a10/rg8-f03-r3/check.json)、
[delivery](../../../outputs/sprint-20261018-a10/rg8-f03-r3/delivery.json)、
[stopped双SHA](../../../outputs/sprint-20261018-a10/rg8-f03-r3/writer-status.json)。

F03补齐443→79→171(GL caller)／248(Vulkan worker)共有边界；GL worker 189–214没有marker。
188含runSync/Fence等待，不能测worker独占CPU；79只包begin/on/end，不补请求/代次身份。
名称严格分源码字面/固定宏静态推导/旧同名合成TU编译证据/尚无设备实捕；
旧合成TU没有编译原AOSP TU或AHBUploader方法，本次也不补编译，不冒称真实构建名称已验证。

F01文字补gainmap：504宏推导extractGainmap、508字面getGainmapAndroidCodec；子轴单列，
父inclusive并集计一次，不加成第二次主图执行；缺完整父栈/codec成功证据保留unknown。
R05用差分纠正EVP_DigestFinal_ex.origin为review_added_alias，原JSON候选为EVP_Digest(Update|Final)；
canonical_scope相应补复审别名，42行身份与旧符号/语义均保留，正文沿外部固定路径引用。

本轮检查为定点静态断言、来源标签正反例、文件/链接/JSON和原密封前后SHA保全，
详细结果以check.json和delivery为准；不是原生工程验收。32源码/42符号原审查与成本实测只复用，未重跑。
本次无新的产品运行路径；没有正式Trace→原生→读回验收、设备采集、build/capture映射或收益证明。

交回领航A00，由独立审查者续审F03及两条来源文字；本件不自行改裁决。
原F01/R02/R03的限定accepted由A17另登记；R05/P05仍needs_evidence。
A05待确认尺寸三轴/动作门；A17待设备compiler/build-id/provider/采集映射，均不虚报已对齐。
RS2文件所有权、原首根因/统计/预算/取消恢复/冻结基线保留；无在线准入，不恢复R14。

密封协议：delivery.files列本轮非循环产物及本handoff的完整repo相对路径/SHA；
writer-status保存最终delivery_sha256与本handoff_sha256，state=stopped；不将自身哈希嵌入自身。
无跨会话工具，本路径即实际交接渠道，无发送/确认回执。完成即停写，不自行开展后续。
