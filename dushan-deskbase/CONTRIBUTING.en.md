# Contributing to Dushan DeskBase

[中文](CONTRIBUTING.md)

Dushan DeskBase is the desktop client for `dushan-ai-native` (under `dushan-deskbase/`). General contribution workflows, code of conduct, sensitive-data restrictions, and contributor licensing terms are governed by the repository root [CONTRIBUTING.md](../CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md). Do not report security issues in public issues; see [SECURITY.en.md](SECURITY.en.md) and the repository root [SECURITY.md](../SECURITY.md).

This document covers only development, verification, and code rules specific to `dushan-deskbase/`.

## Feedback notes

- Submit bugs and suggestions using the `dushan-ai-native` repository issue forms and select `dushan-deskbase` as the module.
- When reporting a bug, include your Windows version, reproduction steps, and the redacted text from "Settings → About → Copy diagnostic information" (no local paths or accounts; never paste unredacted logs or credentials).

## Running locally and common commands

See [Development and build in the README](README.en.md#development-and-build) for prerequisites (Windows 10 / 11 with WebView2, C++ Build Tools, Node.js `24.x`, `pnpm` `11.16.0`, Rust stable `>=1.98`). Inside `dushan-deskbase/`, run (use `pnpm.cmd` in PowerShell):

```powershell
pnpm.cmd install --frozen-lockfile
pnpm.cmd dev
```

`pnpm.cmd dev` stores local runtime state in `Temp/dev-state` and does not write to user directories.

### Checks and builds before opening a PR

```powershell
pnpm.cmd check
pnpm.cmd test
```

- `pnpm check` runs rustfmt, Clippy, TypeScript type checks, layering and naming checks, IPC contract verification, UI kit, assembly, showcase, product identity, release configuration, dependency licenses, and Biome.
- `pnpm test` runs Rust, frontend, and script unit tests; for small changes you can run targeted subsets (such as `pnpm test scripts`, `pnpm test web:src/modules/notify`, or `pnpm test rust:ipc_tests`) before running the full suite.
- To fix formatting, run `cargo fmt --all` and `pnpm exec biome check --write .`.
- Other common commands: `pnpm generate` (regenerate frontend contracts after changing command manifests or contract types), `pnpm build` (build the desktop executable), and `pnpm bundle` (build the Windows installer; see [docs/release.md](docs/release.md), Chinese).
- Root repository CI runs `pnpm run check` and `pnpm run test` on changes under `dushan-deskbase/`; make sure both pass locally before opening a pull request.

## Commit scope and code rules

- Follow the Conventional Commits format in the root [CONTRIBUTING.md](../CONTRIBUTING.md) and use `deskbase` as the scope (for example, `feat(deskbase): improve server connection status`). Commit under your own author identity only, with no AI co-author trailers.
- Full architectural and engineering rules are in [AGENTS.md](AGENTS.md) and [docs/](docs/) (Chinese). Key rules:
  - Frontend dependencies point one way: `lib → kit → core → visual / shell / modules → app`, and modules never import each other (see [docs/architecture.md](docs/architecture.md)).
  - On the Rust side, only the `src-tauri` host depends on Tauri, and modules never import each other.
  - New dependencies must have a permissive license and have been published for at least 14 days; discuss their purpose in an issue first, and pin direct npm dependencies to exact versions.
  - Credentials, runtime data, and private keys must never enter source code, commits, or logs.

## Contributor licensing

By submitting a contribution, you agree to provide it under the [MIT License](../LICENSE). See the [contribution guide](../CONTRIBUTING.md#贡献的授权). Check the contributor licensing confirmation box in the pull request template when submitting a pull request.
