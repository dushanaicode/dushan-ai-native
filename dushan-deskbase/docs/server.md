# 连接 ai-native 服务器

打包前，先设置客户端的后端地址和模块，再检查后端是否放行桌面端来源。

## 设置产品配置

在 [config.toml](../config.toml) 里写一次，所有安装包都用这份配置。把 `[server]` 下的 `url` 改成正式服务根地址，例如 `https://api.example.com`。有部署前缀就保留前缀，不要加 `/app-api`。只有本机开发可以用 HTTP。地址编译进程序，修改后重新运行 `pnpm dev` 或重新打包。临时调试可设置 `DESKBASE__SERVER__URL`。

按后端启用的业务调整同一文件里的模块开关。没开交易就把 `[modules.trade]` 的 `enabled` 设为 `false`。没开支付要同时关闭 `trade` 和 `pay`。没开 `im` 就关闭 `customerservice`。关闭 `server` 时，要同时关闭依赖它的 6 个模块，见[模块开关](modules.md#预设与运行时禁用)。

会员在登录页只需填写手机号和密码或短信验证码。“设置 → 会员账号”可以查看当前地址和退出登录。产品换域名后，客户端会删除旧地址的刷新凭据，关闭自动登录，保留手机号。它不会联系旧地址。会员重新登录一次，就会改用新地址。

## 放行 DeskBase 来源

DeskBase 支持会员密码登录与短信登录。访问令牌只存在本地内存，刷新令牌 Cookie 存在系统凭据库。程序重启或访问令牌过期时，客户端会带着当前平台的 `Origin` 请求头调用 `/app-api/member/auth/refresh-token` 续期（退出登录也会带 `Origin` 调用 `/app-api/member/auth/logout`）。

`dushan-ai-native` 后端按 `system.allowed_origins` 精确校验 `Origin`。没加白名单时，续期会直接返回业务码 `1004008`，界面会提示来源被拒并退回登录页。

`docker/prepare.py` 为新部署生成的 Docker 配置默认放行以下两个来源。手写后端配置时，请在 `application.yaml` 的 `config.models.system.allowed_origins` 中加入对应平台的来源。保留原有的网页管理后台来源，不要加末尾 `/`。

- **Windows**（及 Linux）：`http://tauri.localhost`
- **macOS、iOS**：`tauri://localhost`

```yaml
config:
  models:
    system:
      allowed_origins:
        - "https://admin.example.com"
        - "http://tauri.localhost"
        - "tauri://localhost"
```

也可以通过环境变量 `SYSTEM_ALLOWED_ORIGINS` 覆盖这一项；修改后重启后端生效。

## 部署注意事项

- **会员模块与安全域**：后端 `application.yaml` 需启用 `member` 模块（`modules.enabled` 含 `member`，`config.models.security.domains` 含 `member`）。
- **模块开关**由打包者在产品配置里确定。客户端不会自动探测后端启用了哪些业务。
- **滑块验证**：默认 `captcha.enabled: false`。启用时需开启 `cache`，设置 `captcha.provider: block_puzzle`，并放行同一部署的公开接口 `POST /admin-api/system/captcha/get` 和 `POST /admin-api/system/captcha/check`。密码登录和登录短信使用 `login`，忘记密码短信使用 `password_reset`。其他验证码类型不在支持范围内。
- **服务器地址与反向代理**。正式地址必须用 `https://`。只有 `localhost`、`127.0.0.0/8` 和 `[::1]` 可以用 `http://`。地址不能带账号、查询参数或锚点，规范化后不能超过 512 个字符。客户端不跟随重定向，产品配置要写最终地址。
- 反代放行 `/app-api/*`，包括头像上传接口 `/app-api/infra/file/avatar-upload`。非 S3 存储还要放行公开头像读取路径 `/admin-api/infra/file/{config_id}/get/{path:path}`。原样透传 `Set-Cookie`、`Cookie`、`Origin` 和 `Authorization`。对 `/app-api/*` 还要透传 `terminal` 请求头，DeskBase 发送 `40`。
- 启用**客服实时连接**时，反代须放行服务根地址下 `/api/ws` 的 WebSocket 升级。子路径部署时保留部署前缀。原样透传 `Origin` 请求头和查询参数 `ticket`、`audience=im-member`。`im-member` 是会员客服的受众标识，当前 DeskBase 不请求 WebSocket 子协议，请勿让代理添加 `Sec-WebSocket-Protocol`。
- **头像地址**：头像地址与服务器不同源时，只允许公网地址；内网对象存储请经后端同源地址提供。
- **登录与密码策略**：登录页不做登录前探测。密码登录使用 `POST /app-api/member/auth/login`。短信登录使用 `POST /app-api/member/auth/sms-login`，未注册的手机号会由服务端自动建号。个人中心改密仍走已登录接口。
- **匿名短信与忘记密码**：配置短信渠道及模板 `user-sms-login`（场景 1）、`user-reset-password`（场景 4）。两者通过 `POST /app-api/member/auth/send-sms-code` 发送，客户端重发倒计时为 60 秒，实际频率受服务端限制。忘记密码使用 `PUT /app-api/member/user/reset-password`，成功后用新密码重新登录。为保护账号隐私，服务端对未注册或停用的手机号不投递重置短信。
- **注销短信**需在部署时单独配置模板 `user-delete-account`（场景 5），模板参数为 `code`。请选择已启用的短信渠道，填写对应的供应商模板编号并启用模板。七种数据库的初始化脚本均不预置此模板。
- **刷新 Cookie 名称**：DeskBase 按 `Path=/app-api/member/auth` 动态提取会员刷新令牌 Cookie，修改 `config.models.member_auth.refresh_cookie_name` 不影响桌面端；不要在反代中改写该 Cookie 的 `Path`。
- **网络直连**。登录和业务请求直连后端。设置里的 HTTP 代理只用于应用更新。

## 常见报错排查

| 现象或错误码 | 常见原因 | 处理方式 |
|---|---|---|
| `app.config.invalid` | 地址缺失、地址无效或模块开关配错 | 启动弹窗会指出出错的项。`server.url` 要填写服务根地址。若只关闭了 `pay`，弹窗会指出 `modules.trade.enabled`，请同时关闭交易或启用支付。终端可看详细原因 |
| `backend.url.invalid` | 后端地址格式或长度不符合要求 | 检查打包时写入的地址。非本机必须用 HTTPS，去掉账号、查询参数和锚点 |
| `backend.auth.origin_denied`（后端 `1004008`） | `system.allowed_origins` 未放行桌面端来源 | 按平台加入 `http://tauri.localhost` 或 `tauri://localhost`，重启后端 |
| `backend.auth.captcha_required`（后端 `1003003002`） | 需要滑块验证 | 拖动滑块完成拼图。图片无法加载时检查公开验证码路径、缓存和验证码类型 |
| `backend.network.unreachable` / `backend.network.timeout` | 地址不可达、端口/防火墙阻断或 TLS 证书不被系统信任 | 检查连通性与系统信任链中的 HTTPS 证书 |
| `backend.protocol.invalid` | 地址指到了网页首页、触发 3xx 重定向、反代未返回含 `{ code, data, message }` 的 JSON、登录响应缺少有效刷新 Cookie，或响应主体不一致 | 用浏览器或 `curl` 确认 `<地址>/app-api/member/auth/password-policy` 无重定向且返回约定 JSON（该端点允许显式 404）；确认反代透传 `Path=/app-api/member/auth` 的 `Set-Cookie` |
| `backend.auth.account_locked`（后端 `1003003003`） | 连续输错密码触发服务端 `login_lock` | 等待锁定时长结束，或由管理员在后台解除锁定 |
| `backend.auth.session_expired` | 刷新令牌已过期或失效（如修改密码后） | 重新登录 |
| `backend.auth.user_disabled`（后端 `1003003001` / `1004005`） | 会员账号已停用 | 联系管理员确认账号状态，恢复启用后再登录 |
| 续期被限流或未能建立连接 | 服务端确认未执行续期，或请求尚未发出 | 恢复后可以再试。客服消息若已被登录校验拒绝，先刷新登录状态，再点「重试发送」沿用原请求号 |
| 续期收到 5xx 或发出后等待响应超时 | 无法确认服务器是否已轮换凭据 | 保留当前窗口，HTTP 和实时连接都停止用该代凭据续期。若登录无法恢复，请重新登录。聊天提示「发送结果待核对」时先核对结果，避免重复发送 |
| `backend.auth.permission_denied`（403 / `1004007`） | 当前会员会话无权访问目标后端接口 | 确认请求的接口属于会员端 `/app-api/*` 路由且符合服务端访问策略 |

涉及前端错误码映射和请求头约定的细节，见[命令与 IPC](ipc.md#ai-native-后端接入与错误码)；要给 DeskBase 接新的后端业务模块，见[接入一个 ai-native 后端模块](backend-module.md)。
