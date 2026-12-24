# 构建 Windows 安装包

先在 [config.toml](../config.toml) 里把 `[server]` 下的 `url` 改成正式 HTTPS 服务根地址，不要加 `/app-api`。检查模块开关，关闭后端没有提供的功能。配置会编译进安装包，环境变量不能代替这一步。只在本机试用可运行 `pnpm build`。

在 Windows x64 上安装 [README](../README.md#环境要求) 所列工具和项目依赖。运行 `pnpm check` 和相关定向测试，再执行打包命令。

```powershell
$isolated = node scripts/environment.mjs | ConvertFrom-Json
foreach ($item in $isolated.PSObject.Properties) { Set-Item -Path "env:$($item.Name)" -Value $item.Value }
pnpm.cmd bundle
```

如需保留多轮产物或指定本轮独立输出目录，可传入 `--out`（必须位于 `Temp/release/` 下且尚不存在）：

```powershell
pnpm.cmd bundle --out Temp/release/out-v0.1.0
```

自动化代理须先在 `Temp/temp-registry.json` 将 `release` 登记为 `retain`（保存发布产物），用途与保留原因填写清楚。首次构建需要联网下载 NSIS 工具链；`useLocalToolsDir` 将其缓存在 `Temp/release/target/.tauri/`。

`pnpm bundle` 在启动 Tauri 构建前依次完成以下预检，任一未齐即立即中止且不写出半成品：

1. 核对 Windows x64 环境和产品配置。启用 `server` 时，`pnpm bundle` 会拒绝缺失、无法解析或指向本机的 `server.url`。停用时请在 `[modules.server]` 下写 `enabled = false`，并关掉[依赖模块](modules.md#预设与运行时禁用)。此时可以省略地址。随后检查 workspace、npm、Tauri 版本与 `src-tauri/release.json` 是否一致。
2. 核对安装与更新目标一致：当 `src-tauri/release.json` 非 `null` 时，本打包入口仅接受 `target = "windows-x86_64-nsis"`，要求发行端点符合 GitHub Releases `latest/download/latest.json` 约定、下载主机已列在 `downloadHosts`，并已设置 `TAURI_SIGNING_PRIVATE_KEY`。
3. 核对输出目录归属与干净性：输出目录必须位于 `Temp/release/` 子目录内，不得与 `Temp/release/target/` 或控制文件重叠，路径链路不得包含符号链接或联接点，且输出目录尚不存在；检测到已有目录时直接中止，不递归删除旧输出。
4. 核对打包声明的全部静态资源（仓库根目录 `LICENSE` 与 `THIRD-PARTY-NOTICES`、本目录 `THIRD_PARTY_NOTICES.md`）与 `tauri.conf.json` 中的应用图标均为存在的非空普通文件。
5. 检查依赖许可并生成 `Temp/release/THIRD_PARTY_LICENSES.md`，写入安装标记与合并配置，再次核齐全部随包资源后，构建当前用户安装的 NSIS 包。许可违规或缺许可正文会中止流程。

安装语言按系统语言选择简体中文或英文，不显示语言选择器；WebView2 使用 Tauri 默认安装方式。

安装目录中包含应用可执行文件、`deskbase-installed.marker`、`THIRD_PARTY_LICENSES.md`、`THIRD_PARTY_NOTICES.md`、`THIRD-PARTY-NOTICES` 和 `LICENSE`。标记内容为一行 `installed`，宿主通过 exe 同级的该文件识别安装范围，自启还会结合开发模式和显式数据根判断是否可用。

打包专用合并配置位于 `Temp/release/tauri.bundle.json`，cargo 目标目录为 `Temp/release/target/`，避免把安装标记遗留到普通 `pnpm build` 使用的 `Temp/cargo-target/` 中。

构建完成后，脚本核对 `Temp/release/target/release/bundle/nsis/` 中存在唯一的当前产品与版本 x64 NSIS 安装包（PE 格式）；若启用了自动更新，还会在发布前用 `release.json` 中的 `pubkey` 校验 `.sig` 的 minisign 签名与签名内版本注释是否与安装包字节及当前版本完全一致。随后全部产物先写入同级独立暂存目录并生成 `SHA256SUMS.txt`，核对完整文件集合无多余旧件后再原子改名发布到最终输出目录（默认 `Temp/release/out/`）；任何失败都会清理本次暂存目录，不残留半成品。

最终产物在 `Temp/release/out/`（或 `--out` 指定目录）：

- `dushan-deskbase-<版本>-x64-setup.exe`
- `THIRD_PARTY_LICENSES.md`
- `SHA256SUMS.txt`（本轮全部产物的 SHA-256，采用 `sha256sum` 格式）
- 仅在 `src-tauri/release.json` 非 `null` 时额外包含：`dushan-deskbase-<版本>-x64-setup.exe.sig` 与 `latest.json`（仅声明 `windows-x86_64-nsis` 目标）

脚本会打印产物路径、字节数和 SHA-256。安装包未进行代码签名，Windows SmartScreen 可能显示未识别应用提示；发布时应说明并提供校验和。若 NSIS 不接受预发布版本号，应停止并报告，不自行改号。

## 自动更新与分发

DeskBase 不配置自动更新密钥，也不走 GitHub Releases：`src-tauri/release.json` 保持为 `null`，打包只产出安装包、第三方许可清单与校验和，不生成 `.sig` 签名和 `latest.json`，应用启动后也不会联网检查更新。设置里不显示启动检查、更新区和只用于更新的网络代理分节。

派生产品如需启用自动更新，除满足 `pnpm check` 发行配置检查外，宿主在启动时还会按运行平台核对操作系统、CPU 架构与安装包类型（Windows 校验实际打包类型 `nsis` / `msi` 与架构，未打包的发布二进制在启用自动更新时直接拒绝；macOS 校验 `app`，Linux 校验 `appimage`），并在下载与安装前再次校验 Windows 安装包载荷格式与配置目标一致。

安装包按上面的 `pnpm bundle` 流程在本地构建；是否分发及分发渠道由维护者决定。
