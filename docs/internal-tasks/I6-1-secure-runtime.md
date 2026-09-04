# I6-1：配置内网安全运行模式

前置：I2-1已验收。

唯一目标：创建内部专用PerfSage配置，使用`runtime.mode=internal`和内网模型主机白名单。

必须：内网模型端点位于`runtime.internal_model_hosts`；禁止`model.external=true`；生产关闭或按需开启模型精炼；密钥只在本地受控配置中。

禁止：使用公网地址、在日志中输出密钥、把external_validation标记当作内部调用开关。

验收：内网端点配置能加载；公网DeepSeek端点在internal模式被拒绝；Mock模式和关闭模型精炼仍能生成报告。
