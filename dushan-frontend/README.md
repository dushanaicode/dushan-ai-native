# dushan-frontend

`dushan-ai-native` 的 Web 管理端工作区，主应用位于 `apps/web-ele/`（Vue 3 + TypeScript + Element Plus）。项目总览、部署与许可请见 [仓库根 README](../README.md)，贡献与安全规范请见 [CONTRIBUTING.md](../CONTRIBUTING.md) 与 [SECURITY.md](../SECURITY.md)。

## 本地启动与检查

要求 Node.js `^22.18.0 || ^24.0.0` 与 `pnpm` `10.33.4`，在本目录下运行：

```bash
pnpm install --frozen-lockfile
pnpm run dev:ele      # 启动 web-ele 开发服务
pnpm run check        # 循环依赖、依赖、类型、拼写与单元测试
pnpm run build:ele    # 构建 web-ele 生产产物
```

管理端登录、会话续期与远端注销要求浏览器提供 Web Locks，不是本机地址时要用 HTTPS。

## 致谢与许可

本目录基于 [Vue Vben Admin](https://github.com/vbenjs/vue-vben-admin)（MIT License）构建。自有代码适用仓库根 [LICENSE](../LICENSE)，上游组件沿用其原许可证。
