# 卓易通、OH 与 AOSP 内容入口：下一批提案与落地

日期：2026-10-17。本轮先补已证实提交的实际工作入口，复用现有 C++ 根因引擎。
下述源码来自已固定本地公开镜像；在线固定链接本轮部分访问失败，没有据搜索摘要补造源码。
不能把 OpenHarmony 的公开实现自动当成商业 HarmonyOS／卓易通适配层的实现。

## 源码核对与实施选择

| 优先级 | 公开控制流与真实点位 | 本轮实现 | 保留边界 |
| --- | --- | --- | --- |
| P0，OH 自绘 Surface | NativeWindowFlushBuffer 先发 scoped Trace，再校验参数，调用 ProducerSurface::FlushBuffer；后者传 GetSeqNum 经 producer 接口提交 | NativeWindow 客户端作为 Fence 反查终点，以同步 IPC、同次 queue／seq 消费和目标批次连接；Harmony 与 OpenHarmony 均交公共调查 | 函数调用可以失败，不能单靠 B/E 判提交成功；不凭空关联 UI 事务或渲染线程 |
| P0，卓易通 | 既有 QueueBuffer→两跳 service→Flush→Acquire→CommitLayers／Fence 批次 | 保持已有入口，所有相关字段识别使用共用 HiTrace 名称视图 | 缺回复、实例冲突仍未知；商业桥源码未获得，硬件逐 Buffer 呈现未证实 |
| P1，AOSP 原生 EGL | eglSwapBuffers／eglSwapBuffersWithDamageKHR 的 ATRACE_CALL 包住平台调用；GLSurfaceView 的 onDrawFrame scoped Trace 在 mEglHelper.swap 之前结束 | radar 仅将实际嵌套 queueBuffer 的非主线程 EGL swap 识别为 native_egl；已有 HWUI／BLAST 分类优先 | 不用前方 onDrawFrame 猜任务，不称其必为 GLSurfaceView，不把交换调用或提交等同呈现 |
| 后续，OH 命令路径 | UIVsyncTask→MarshRSTransactionData→RS 实际消费→渲染／直合成 | 保留现有实现，尚未在本轮补齐事务集合／目标绑定 | 单次 UI 帧可对应多事务，cache／skip 和实际消费必须分开 |
| 后续，真正呈现验证 | 操作目标、需求、全生产者覆盖、实际显示截止机会及逐内容呈现 | 本轮未放宽准入，继续 unresolved | 不能以其他 SurfaceView／EGL 提交抹掉当前 UI 卡顿 |

固定源码：

- [graphic_surface native_window.cpp](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/native_window.cpp)，228–265。
- [同版 producer_surface.cpp](https://github.com/openharmony/graphic_graphic_surface/blob/173b05e1bd01657f1743e97bf24427a3855e7e15/surface/src/producer_surface.cpp)，311–333。
- [AOSP eglApi.cpp](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/opengl/libs/EGL/eglApi.cpp)，eglSwapBuffers 与 eglSwapBuffersWithDamageKHR。
- [AOSP GLSurfaceView.java](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/opengl/java/android/opengl/GLSurfaceView.java)，1564–1590。

## 分析后如何提出可执行修改

本轮打通调查入口，不凭提交函数名直接追加“高负载”或通用改代码建议。
NativeWindow／EGL 内部实际 Running、IO、锁、调度或服务依赖交给现有同一套规则；
没有生产前任务身份时，仅能解释提交工作，不能宣称覆盖整帧生产过程。

| 已证实问题 | 有依据的优化落点 | 必须补足的条件与验证 |
| --- | --- | --- |
| 客户端等待同步队列服务 | 沿此次 service 继续找服务端具体负载、锁或调度；在真实占用函数处减少重复工作／缩短临界区 | 不能仅因 NativeWindowFlushBuffer 长就增加队列深度或删除同步；比较依赖区间并集与端到端延迟 |
| EGL 内生产者回压 | 区分消费者慢、输入 Fence 未 ready、生产节奏过量，再定位对应消费或生产代码 | 需队列及生命周期、等待端点、消费者责任；提交多不自动等于应减少帧率 |
| 只有先前 onDrawFrame 长 | 单独调查其真实执行与业务调用栈，取得 callback→swap 实例桥后再合并影响 | 不用最近事件或线程名推断同一次内容；保证生命周期、渲染模式与目标内容未变 |

这些是条件性取证和修复方向，不是任意 Trace 已满足的修改建议。跨操作／用例／版本的
统计仍走原生既有归约器，不能把路径名称相同当共同业务调用点或收益证明。

## 接口与验证

生产修改仅在 native/unit_content_paths.h/.cpp 与 unit_scopes.cpp。
共享 ContentProducer、observe、reverse_fence 接口不变，新增 path=oh_native_window／native_egl
及 reverse_fence 的可选 submission_witness=consumer_acquired。没有新增根因 ID 或 Python 决策。
不改变原始雷达指标、原第一条根因或缺证据未知语义。

新增原生测试覆盖名称封套／custom 假身份、NativeWindow 无伪 UI 帧、提交与呈现分离、
EGL 真实嵌套／前方 onDrawFrame 不关联、普通 HWUI 不误判；生产 ABI 测试覆盖两种 OH 平台
Fence 与 AOSP／guest radar，集中构建后补充实际结果。未取得 OH 真机 NativeWindow 样本，
该路径的实际设备验收仍待完成；不得用合成数据通过代替真机证明。

集中验证结果：

- 使用当前工作区实际原生源码、Clang C++17 原优化／Werror 参数构建成功，10 组 smoke 全通过。
  产物 outputs/content-entry-followup-20261017/perfsage_vnext.dll，构建清单带源码摘要；
  validation-scope.json 核对构建后源码未变化，UML JSON 有效，新文件无尾部空白。
- 7 个生产 ABI／窗口／报告相关测试文件共 **89 passed（20.19 s）**；没有通过 Python 回退验收。
  pytest 退出码为 0，但退出时清理旧系统临时目录 pytest-3278 遇 WinError 5，
  该环境清理警告保留在 pytest.log，未隐藏或当作业务测试失败。
- 只读 donghu.ftrace，原 UI 与独立 SurfaceView 两个窗口均保持原 producer_tid、queue／seq，
  继续保留 presentation_claim=false。前版／本版每窗口各执行 3 次、每次使用独立事实缓存目录：
  UI 中位耗时 1.041／1.128 s，SurfaceView 0.819／0.778 s。首个前版 UI 样本为 4.850 s，
  环境存在首轮波动；样本很小且前后库还含工作区其他既有变更，不据此推断优化收益或显著回退。
  这不是大型 Trace／多并发吞吐验收，也不证明 OH 真机路径。原始结果为 previous-real.json／current-real.json。

没有替换正在运行的服务库、自动打开报告、提交真实 Trace 或更新冻结输出基线。
