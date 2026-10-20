# V02-ARENA-SUBSET：成熟子集暂存交接

仅执行领航分配的V02局部返工，不重做V02大包。依据独审SHA
`78f3cfc9912d7d6731cb9a8cb2569e7ebb09f1905ad28cf9f6a160cf6acc5e0f`，
原作者delivery `3c6c5f9dc3fc9e34c5987b324ddcce1dc092dc8e15b810f4fceb34d20a661c8e`。
完整原外部/独审保留未改；只写`outputs/sprint-20261018-a01/v02-arena-subset/`与本文件。

唯一产品候选为SourceQueryGeneration构造单arena紧凑打包，eager IoSourceIndex及原3消费者、
公共头/ABI/事实缓存/预算/根因不动。前像356c397e…，后像
`f9de0ccf4a21618406e5e7a4ada69e6bd6b11244eab4ff321447de1affaa8883`。
真实接点仍UnitQueryPort→SourceQueryGeneration→原注册state_source_update→Running源；
真实owned StateAxes同步复制后释放arena。原行/顺序/状态/越界校验保持；空长度用nullptr，避免null+0。
取消原每线程/每4096行poll保留，新增计数预扫描有界poll；SourceSet/Store/control生命期约定不变。

runner仅显式原测试开关==1可构建，编译前核密封SHA及最终作者绑定；同名product TU不符拒绝，
实际TU固定c8587d63…，flags保持O3/Werror。原A/B/C及全部原断言字节保存在reference；派生native
明确仅lazy-A/fresh-B不适用且仍保留原CHECK文本；原C与B有效投影/重用执行，另备eager坏filemap、
空/无线程、坏scheduler行、constructor取消与注册查询正反例。未改断言来掩盖旧输出回归。

实际检查：首轮pytest因私有mode700临时目录WinError5 setup/cleanup失败，不计通过，未修ACL；
有界normal-user重跑仅无构建11 pass/1 native deselected；新增密封绑定case单跑1 pass/12 deselected。
合12个不同纯IO/函数case，XML在目录内。git apply --check whitespace=error-all实际exit0。
没有C++ syntax/编译/链接/native调用，所有native测试prepared_not_run，不用旧DLL/回退冒充。

24B/row只是原构造暂存，并未删除驻留事实/axes；减少的是打包向量backing allocations，
不是整个构造O(1)。新预扫描O(thread)，真实USS/时间未测。lazy filemap与begin/append/finish
只保留needs_contract，不能称V02/filemap优化完成。

完整逐文件SHA、前后像/patch、检查、依赖/未验项在本目录delivery.json和README。
交root/A01公共集成，原a16_o04_staged_review独审复核；仍需来源稳定/RS2/V01和实际新原生等价/成本。
本轮未改产品/公共头/台账/默认库，未构建/部署/重启/修改冻结基线。最终stop双SHA仅证明本子集停写。
交付后停止，不自派下一项。
