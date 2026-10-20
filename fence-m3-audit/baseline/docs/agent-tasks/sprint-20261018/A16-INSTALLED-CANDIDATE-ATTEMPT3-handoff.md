# A16 候选3干净包安装态独立验收

任务 I01-INSTALLED-CANDIDATE-ATTEMPT3，结论 passed_clean_installed_subset。
唯一验收wheel为package-clean/2ec3cedc…，DLL1070a275…、sidecar b273c7d9…、源manifest6612914c…；完整身份及末次物理哈希复核见acceptance-summary.json。
实际官方pip --python --no-deps --no-index安装至新独占venv；-I、非仓库src路径运行。按当前src与pyproject独立推导287个Python、40包数据、165注册data，492个载荷在wheel和实际安装处逐字节一致；旧污染wheel的210个退役.py均不存在。console_scripts与当前pyproject一致，未恢复旧独立分析CLI。
一次真实当前原生分析：原始12事件混合平台合成Trace→execute→正式_save_outcome/_load_outcome→trace_result→结果/解释资产保存→已安装新报告页→实际artifact_response。4个报告帧、4个原生finding，原候选1首根因身份/顺序/范围/计数一致；unknown/insufficient保持，4partial/0supported。
hosted报告实际SQLite缺optional settings表仍HTTP200+E01 unavailable、CSP sandbox；缺事实未变正常。非法E01状态unknown。每个最终已导入perfsage模块路径均核在新venv，legacy_report_adapter实际9fbff0ae…；模板/static均来自新sys.prefix。
安装态report.js实际node --check通过。进程树完整USS采样及阶段耗时见run/cost-cold.json/acceptance-summary.json；不重复原12轮成本，不外推真实规模。
首个准备命令PowerShell引号解析失败保留为本地验证器准备问题，改独占Python脚本后执行；无产品改动/冻结基线更新。正常用户执行复用先前已证实的sandbox tempfile权限边界，无ACL修改。
原候选1所有密封产物未修改；其旧包含退役模块，所以只能证明已调用路径/成本，不能作为干净包通过。
未完成：真实用户业务效果、浏览器DOM/商用系统及Linux安装由后续真实环境验证；全量VERSION/PLATFORM由主A16另项验收。本任务未接管产品修复、发布、服务或默认DLL。
本独占目录与交接已密封，明确停止写入。
