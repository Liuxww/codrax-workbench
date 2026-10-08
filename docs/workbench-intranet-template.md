# 工作台内网部署模板

**当前交付：** 用户已确定Linux内网、无域名、先用HTTP，部署时提供IP并由公司执行。可运行的配置生成、安装和服务模板见 [Linux HTTP部署说明](../deploy/workbench-linux/README.md)。下方HTTPS模板保留供后续确认改造时参考，不再是当前唯一受支持的部署方式。

此模板不开放监听地址或修改防火墙。默认保持 `127.0.0.1`，本机验收通过后，另行授权配置 HTTPS 反向代理与网络入口。

部署设置必须明确固定实际 Host 与 Origin 白名单，代理只来自可信回环地址，不能无条件信任外部 `X-Forwarded-*`。内网会话 Cookie 使用 Secure、HttpOnly 和 SameSite，修改请求继续检查 CSRF 与 Origin。仅改变监听为 `0.0.0.0` 不属于受支持的团队部署。

建议代理模板（证书及域名为占位符，使用前替换并检查）：

```nginx
server {
    listen 443 ssl;
    server_name perfsage.example.internal;
    ssl_certificate /controlled/certificate.pem;
    ssl_certificate_key /controlled/private-key.pem;
    client_max_body_size 1024m;
    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host perfsage.example.internal;
        proxy_set_header Origin $http_origin;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

服务配置的 allowed_hosts 固定为实际域名；allowed_origins 固定为 `https://perfsage.example.internal`。代理不覆盖浏览器 Origin，不通过宽泛通配符放行。当前运行时必须具备经过验收的内网 HTTPS Cookie 支持，否则维持回环模式，不能直接上线该模板。

运维配置示例（另存于受控目录；不含账号或密钥）：

```json
{
  "schema": "workbench-deployment/1",
  "allowed_hosts": ["perfsage.example.internal"],
  "allowed_origins": ["https://perfsage.example.internal"],
  "secure_cookies": true,
  "limits": {"max_tasks": 1, "workers": 2}
}
```

实际容量键以 `workbench.contracts.LIMITS` 为准；配置只接受已知键和正整数。启动命令为 `perfsage-workbench --workspace <受控工作区> serve --deployment <配置文件>`。此参数不会改变回环监听或打开防火墙。HTTPS Cookie、Host/Origin 拒绝及配置负例已通过 HTTP/单元测试；真实代理、证书和第二台客户端尚未部署验收。

使用独立服务身份和受控本机磁盘。初始容量以当前配置为准：单文件 1 GiB、项目输入 2 GiB、文件数 10000、分析并行 1、任务内部 workers 2；上线前按机器实测调整，不承诺真实 Trace 吞吐。运维需监控剩余磁盘、完整进程树 RSS、队列、错误与待恢复任务。账号由交互初始化建立，禁止固定默认密码；所有登录用户共享全部项目、报告和原始 Trace，当前访问合同见 workbench-shared-access.md。

备份由本机 CLI 操作，不能作为接受任意路径的 HTTP API。元数据备份只保留记录；恢复时资产与报告标记不可用。完整备份先停止调度与活动任务，保存 SQLite 一致性快照及受管项目文件，跳过未完成上传与 WAL 临时文件。归档含账号密码摘要和项目内容，应放在受控目录并按组织要求加密。当前归档校验 SHA-256，但没有内建归档加密。

恢复必须指定全新工作区，清空会话，禁用外部授权目录，原目录不会删除或覆盖。外部引用文件没有包含在完整备份中，恢复后须重新审批来源并重新接入。运行中与排队任务转为待恢复，保留取消意图；跨位置恢复的引擎检查点可能仍引用原引擎路径，需核对现有任务协议的输入身份和配置，不能承诺自动继续执行。报告中的离线嵌入路径也不保证随归档迁移，可使用新工作台登记的产物访问。

团队开放前应从第二台客户端验收登录、共享项目、跨账号报告与原始下载、证书、取消、服务重启与备份恢复；真实模型、内部工具、商用 Trace 和真实规模仍需独立验收。
