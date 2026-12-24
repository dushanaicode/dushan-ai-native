# Dushan DeskBase Security Policy

[中文](SECURITY.md)

Dushan DeskBase is the desktop client for `dushan-ai-native` (under `dushan-deskbase/`). `v0.1.0` is a supported release. The repository root [SECURITY.md](../SECURITY.md) defines the supported versions, disclosure policy, and handling process.

## Reporting and DeskBase-specific details

- **Do not open a public issue.** Use GitHub Private Vulnerability Reporting on the `dushan-ai-native` repository Security page (<https://github.com/dushanaicode/dushan-ai-native/security/advisories/new>, available once the repository is public and Private vulnerability reporting is enabled), and note that the report concerns `dushan-deskbase`.
- Include the affected commit or version, Windows version, and minimal reproduction steps or verification method.
- If diagnostic output helps reproduce the issue, attach only the redacted text from "Settings → About → Copy diagnostic information". **Never attach real secrets, access tokens, private keys, personal data, or raw local databases or logs.**

## Scope

- Covers the host (`src-tauri/`), Rust workspace crates (`crates/`), frontend (`src/`), and scripts (`scripts/`) under `dushan-deskbase/`.
- Report vulnerabilities in third-party dependencies (including vendored components under `vendor/`) to their upstream maintainers first; if one directly affects Dushan DeskBase, also notify us via private vulnerability reporting.
- Independent projects derived from Dushan DeskBase should have vulnerabilities reported to their own maintainers.
