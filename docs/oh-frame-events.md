# OH 生命周期与触摸帧关联

本次是显式新增业务识别，职责在已迁移的 C++ 内核。`native/oh_frame_events.h`
仅解析点位；`observed_events` 仍负责应用及线程范围、输入序列和 provider 优先级，
`FrameExperienceIndex` 仍负责同线程首帧查询。Python 只保存和展示结果。

支持 `JsUIAbility::OnStart / OnForeground / OnBackground / OnStop`，包括 H: 前缀、
无参数函数名及 `void OHOS::AbilityRuntime::...(...)` 完整签名；分别归入既有
start / resume / pause / stop 阶段，不推断具体 Ability 实例身份。

ArkUI 应用侧 `DispatchTouchEvent` 接受 type= 或 type:，TouchType
0/1/2/3 分别为 DOWN/UP/MOVE/CANCEL；不套用 MMI PointerAction。
匹配侧同线程、同触点 ID（缺省 ID 仅与缺省配对）内 DOWN→UP 归 click，
有 MOVE 归 swipe，CANCEL 清理序列，缺少 DOWN 不产生点击锚点。
只接纳完整同步调用；不识别 PostEventDispatchTouchEvent、相似方法名或未知数值。
Android 与 OH 序列分别跟踪，不跨应用或来源借用事件。

首帧说明接纳同线程 OH 生命周期结束或抬手后的 500ms 内第一帧，
期间不得出现其他帧；初始 DOWN/MOVE 的 200ms、1～3次约束继续保留，
OH 额外检查触点一致及 CANCEL。它是事件上下文，不证明呈现、无感或根因。
既有首因名称、顺序、统计、查询预算、解析缓存版本、provider 语义身份优先级不变。
OH 事件有意参与原有生命周期/交互评分和分段，可能改变双侧帧对应；
分析身份追加 `oh_frame_events=arkui-touch-ability/1`，旧已保存结果不回写。
操作事件展示继续复用同一识别入口和既有半开范围、256条保存上限。

公开源码核对：

- [ArkUI EventManager::DispatchTouchEvent](https://github.com/openharmony/arkui_ace_engine/blob/master/frameworks/core/common/event_manager.cpp)：应用侧 Trace 发射含 id、坐标及 TouchType。
- [JsUIAbility 生命周期](https://github.com/openharmony/ability_ability_runtime/blob/master/frameworks/native/ability/native/ability_runtime/js_ui_ability.cpp)：生命周期方法及完整函数名 Trace 发射。

新增行为测试 `tests/test_native_oh_frame_events.py` 直接走 ftrace→生产 native ABI，
验证帧匹配分量、事件保存、恢复、取消/触点隔离、名称边界和首帧上下文。
构建、回归及性能结果在完成后记录于维护台账；合成测试不代表真实设备全点位覆盖。
