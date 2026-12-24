<p align="center">
  <img src="public/brand/logo.svg" width="88" alt="Dushan DeskBase logo">
</p>

<h1 align="center">Dushan DeskBase</h1>

<p align="center">Desktop client for <a href="https://github.com/dushanaicode/dushan-ai-native">dushan-ai-native</a> · Rust + Tauri 2 + React / TypeScript</p>

<p align="center"><a href="README.md">中文</a> | English</p>

DeskBase (product name `Dushan DeskBase`) is the desktop client for [`dushan-ai-native`](https://github.com/dushanaicode/dushan-ai-native), located at `dushan-deskbase/` in the repository.

Each user installs DeskBase on their own machine and signs in to an ai-native server as a member. Member accounts and server-side access policies stay on the ai-native backend; DeskBase handles daily personal workflows along with local settings, notifications, tray, local files, background jobs, and optional local owner protection with app lock.

> **Current status**: First-version features are ready: ai-native server connection (member mobile sign-in), personal center (profile editing, avatar upload, SMS password change, and online device management), inbox, announcements, and the backend module socket (`deskbase-backend` plus server-auth-based module visibility). The codebase is cross-platform with desktop-only features gated behind platform checks and the mobile library entry point in place. For this release, we built the development version on Windows 10 x64 (build 19044) and reran all 10 scenarios in real WebView2 windows. All 10 passed. Windows 11 x64 is a target platform and remains untested. We did not build the Windows installer (NSIS) for this release. The macOS and Linux adaptations have had static checks only. iOS remains untested. See [Platform support](docs/native.md#平台) (in Chinese). Auto-updater signing keys are not configured (`src-tauri/release.json` is `null`).

## Screenshots

After signing in to `dushan-ai-native`, the main window lists the available modules based on your server sign-in state on the left, with command search (`Ctrl K`), the inbox shortcut, theme toggle, and user menu in the top bar.

![Dushan DeskBase main window](docs/images/main-en.png)

The remaining screenshots below show the Chinese UI; switching between English and Chinese takes effect immediately under Settings → General.

On first launch or after signing out, sign in with your member mobile number and a password or SMS code. You can reset your password by SMS. DeskBase fills in your mobile number next time. It does not save passwords or SMS codes.

![Member sign-in](docs/images/connect-zh.png)

Personal Center provides member profile viewing and editing, avatar upload and clearing, SMS-verified password changes against the server's policy, and online device listing and kickout.

![Personal Center](docs/images/profile-zh.png)

## What is ready

DeskBase includes 12 modules. If you disable `server`, also disable its six dependents (`profile`, `inbox`, `announcement`, `customerservice`, `pay` and `trade`).

- **Member sign-in and business modules**
  - `server` handles member sign-in and automatic renewal. Refresh tokens stay in the OS credential store. Open Settings → Member account to check the account and read-only server address or to sign out.
  - `profile`: Personal Center lets members view and edit their profile, upload or remove their avatar, check their membership level and points history, check in daily, change their password with SMS verification under the server’s password policy, view online devices, sign out other devices, and request account deletion;
  - `inbox`: member inbox supporting paginated filtering, message details, mark-read and mark-all-read, top-bar unread badge polling, and desktop notifications for new messages;
  - `announcement`: member announcements supporting title search, pagination, and detail viewing, while demonstrating server-auth visibility gating (`requiresServerAuth`).
  - `customerservice` lets signed-in members start a chat from the top bar, leave a message, and view past conversations.
  - `pay` lets members view unpaid orders, submit payments, sync order status and close orders.
  - `trade` lets members browse products, place orders and manage their orders.
- **Local and developer modules** include `account` (optional local owner protection and app lock), `notify` (local and desktop notifications), `files` (local files and previews), `devtools` (job and schedule inspection) and `demo` (samples and the Showcase). The last three are off in the product configuration.
- **Appearance**: Standard theme (light and dark modes), accent colors, compact density, and motion controls.
- **Desktop infrastructure**: Settings center, command palette (Ctrl K), tray and close-window prompt, launch at login (installed builds), global shortcut, single instance, HTTP proxy for app updates, local database and cache, backup and restore, redacted diagnostics export, and Chinese/English UI.

## Connecting to an ai-native server

For new Docker deployments, `docker/prepare.py` allows both DeskBase origins below by default. If you write the backend configuration yourself, add the origin for each supported platform to `system.allowed_origins`. Without it, DeskBase cannot restore a session after restart or refresh an expired access token.

- **Windows** (and Linux): `http://tauri.localhost`
- **macOS and iOS**: `tauri://localhost`

CAPTCHA is disabled by default. When `block_puzzle` is enabled, a slider puzzle appears when users sign in with a password or request an SMS code. See [Connecting to an ai-native server](docs/server.md) (Chinese) for YAML examples, reverse-proxy notes, and troubleshooting.

## Development and build

Run these commands inside `dushan-deskbase/`. In PowerShell, use `pnpm.cmd`.

Before packaging, set `server.url` in [config.toml](config.toml) to the service root, such as `https://api.example.com`. Leave off `/app-api`. The build embeds this file, including the module switches. Restart `pnpm dev` after editing it and rebuild any installers. To override the address temporarily, set `DESKBASE__SERVER__URL` before starting the app.

To see the Showcase and troubleshooting pages, run `pnpm preset full` for a fresh development state directory, then run `pnpm dev` and turn on Developer mode under Settings → Advanced. Presets leave existing files alone. Without an update channel, update and network settings are hidden. The HTTP proxy only applies to app updates. Sign-in and business requests go directly to the server.

### Requirements

- Windows 10 / 11 with the WebView2 runtime
- Microsoft C++ Build Tools ("Desktop development with C++"); see [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/)
- Node.js 24 and pnpm 11.16.0 (pinned in `package.json`)
- Rust stable 1.98 or later

### Verify and build

```powershell
pnpm.cmd install
pnpm.cmd check
pnpm.cmd build
```

To open the local development window, run `pnpm.cmd dev` (state lives in `Temp/dev-state` rather than user directories; delete that folder to start fresh).

### Common commands

| Command | Description |
|---|---|
| `pnpm dev` | Start the development window (state in `Temp/dev-state`) |
| `pnpm check` | Run all checks: rustfmt, Clippy, TypeScript, structure, IPC contracts, UI kit, assembly, showcase, identity, release config, licenses, Biome |
| `pnpm test` | Run unit tests; supports targets like `pnpm test scripts` or `pnpm test web:src/app` (`pnpm test --help`) |
| `pnpm build` | Build the desktop executable without bundling an installer |
| `pnpm bundle` | Build the Windows installer; see [Building the Windows installer](docs/release.md) (Chinese) |
| `pnpm generate` | Regenerate frontend contracts after changing commands or contract types |
| `pnpm preset` | Create a dev config from `minimal`, `tool`, or `full` presets |
| `pnpm db` | Database CLI: migration status, upgrade, SQL export; see [Data, jobs and recovery](docs/data.md#数据库与迁移) (Chinese) |

## Modules and extension

Business features plug in as independent modules wired explicitly by the host; modules never import one another.

- See [Modules and assembly](docs/modules.md) (Chinese) for module declarations, permissions, toggling, and pruning.
- To wire your own ai-native backend module into DeskBase, follow [Connecting an ai-native backend module](docs/backend-module.md) (Chinese) using `deskbase-backend` and `ModuleManifest.requiresServerAuth` (see `profile` for mutations and uploads, and `announcement` for a minimal remote query module).
- To rename and derive your own standalone desktop app from DeskBase, see [Derivation guide](docs/derive.md) (Chinese).

## Design documents

All documents under `docs/` are written in Chinese.

| Document | Topic |
|---|---|
| [Connecting to an ai-native server](docs/server.md) | Admin setup for `system.allowed_origins`, captcha limits, and common errors |
| [Connecting a backend module](docs/backend-module.md) | Step-by-step guide to adding an ai-native member backend module via `deskbase-backend` |
| [Architecture and layering](docs/architecture.md) | Positioning, naming, layout, frontend/backend dependency rules, check overview |
| [Modules and assembly](docs/modules.md) | 12 built-in modules, backend declarations, frontend manifests, presets, pruning |
| [Commands and IPC](docs/ipc.md) | Command list, admission and permissions, streams and jobs, `backend.*.*` errors |
| [Configuration and settings](docs/settings.md) | State directory, config sources and precedence, keys, credential store, settings sections |
| [Data, jobs and recovery](docs/data.md) | Local database migrations, cache, files, jobs, backup/restore, diagnostics |
| [Native capabilities and platforms](docs/native.md) | Window closing, single instance, autostart, global shortcut, notifications, proxy for app updates, platforms |
| [Frontend contracts and extension](docs/frontend.md) | Layer boundaries, kit, core, shell, module pages, Showcase, composition root |
| [Building the Windows installer](docs/release.md) | Building the Windows installer with `pnpm bundle` |
| [Derivation guide](docs/derive.md) | Steps to rename, add, or remove modules |

When an AI coding agent works inside `dushan-deskbase/`, have it read [AGENTS.md](AGENTS.md) first.

## Contributing, security, and license

- File issues, suggestions, and contributions on [`dushan-ai-native`](https://github.com/dushanaicode/dushan-ai-native/issues) (mention `deskbase` in the title; for bugs, include your Windows version, reproduction steps, and the redacted text from "Settings → About → Copy diagnostic information").
- Read the [contributing guide](CONTRIBUTING.en.md) before sending code. Report security vulnerabilities privately per the [security policy](SECURITY.en.md).
- Follows the license of `dushan-ai-native`. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party dependencies and vendored code notices.
