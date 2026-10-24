# codrax 更新后的原生库加载修复

本轮修复部署组合，不修改 C++、原生 ABI、分析规则、输出或缓存版本。

## 复现及边界

旧 prepare_release 会清除构建环境的原生库覆盖变量，但 release_unit 只设置
Environment=PYTHONPATH，保留的 EnvironmentFile 可以覆盖该值及原生库选择。
候选探针与最终服务没有固定相同选择。受控更新测试先失败：更新报告成功，但生成的
服务环境仍为 /old/src 和旧库。现有原生启动门禁能够拒绝选择不匹配；没有服务器
unit、环境和日志，因此不将此部署缺口认定为该现场唯一原因。

## 修复

每代 native-runtime.env 固定源码、主库及兼容库变量、原生启用和禁止字节码写入。
文件纳入已有 release.json 完整性清单；服务最后加载它，模型配置不改写。
候选构建与服务账号探针使用相同绑定，子 worker 继承；连续更新替换旧环境文件引用。
原生门禁记录实际库路径、源码根、SHA-256 和 stream64 ABI，仍拒绝缺失接口。

## 验证

部署、发布失败回退、门禁、stream64 执行/归约/owned checkpoint、取消和写入失败
组合回归 142 项通过；新增真实父子进程环境文件继承及流式调用另 1 项通过。
测试包含带空格路径、私有配置保留、连续更新和环境文件篡改拒绝。
使用服务 Python 3.12.14 和现有匹配源码的 DLL，未重新构建 C++。
DLL SHA-256：8cf30198e941346e8ad6b88a8713314cfd2ecd2df5d1f365b79cdf873e6690f3。
证据：G:/codrax_test/outputs/deploy-stream64-fix-20261024/final.xml、final.log、worker.xml、worker.log。
首轮旧 workbench Python 环境出现原生访问冲突；保留 pytest.xml，未将其计为通过。
另一轮受限执行遇到 G 盘临时目录权限错误；最终通过使用服务解释器及获准的 G 盘目录。

## 部署及回退

将本轮 deploy/workbench-linux 配套修复更新到服务器，再从项目根目录以 root 执行
python3 update.py。无需手动拷贝 .so，Python 源码与新库发布到同一固定代次。
日志应显示该代次的 native_validation。候选失败不切换，切换失败沿现有完整代次
回退；人工回退先停服、恢复更新目录 perfsage.service.before，核实原代次完整后
daemon-reload 并启动。不要单独回退原生库，不重置共享工作树。
本机未部署或重启；Linux systemd、服务账号和现场存储行为仍须服务器验收。
