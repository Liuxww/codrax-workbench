# I5-1：配置Android源码根与持久化索引

前置：I2-1已验收。

唯一目标：在内部配置中提供允许访问的Android源码根目录和独立的SQLite索引路径，并验证索引可复用。

必须：只配置有权限目录；使用`index-code`首次建立、后续增量刷新；默认排除tests/benchmark/sample/demo/mock/fuzz/out/prebuilts；源码不得发送公网。

禁止：把整个内部工程复制到PerfSage、每次报告重建索引。

验收：两次索引结果显示第二次大部分文件unchanged；报告只向PerfSage传本地路径；提交配置位置和统计结果，不提交源码正文。
